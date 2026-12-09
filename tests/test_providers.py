import unittest
from copy import deepcopy

from career_agent.fakes import (
    FixtureBook, FakeLLMProvider, FakeVacancyProvider, FakeEducationProvider,
    FakeNotificationProvider, FakeHumanReviewGateway, FakeDocumentRenderer,
)
from career_agent.providers import (
    LLMProvider, VacancyProvider, EducationProvider, NotificationProvider,
    HumanReviewGateway, DocumentRenderer, ProviderResult, SourceDocument,
    VacancyQuery, VacancyPage, NotificationRequest, RenderedDocument, EducationResource,
)
from career_agent.state import (
    CaseState, CareerGoal, Competency, Consent, Vacancy, ReviewIssue, utc_now,
)


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def test_protocols_and_result_invariants(self):
        for fake, protocol in [(FakeLLMProvider(), LLMProvider),
                               (FakeVacancyProvider(), VacancyProvider),
                               (FakeEducationProvider(), EducationProvider),
                               (FakeNotificationProvider(), NotificationProvider),
                               (FakeHumanReviewGateway(), HumanReviewGateway),
                               (FakeDocumentRenderer(), DocumentRenderer)]:
            self.assertIsInstance(fake, protocol)
        for status, data in [('ok', None), ('pending', []), ('invented', None)]:
            with self.assertRaises(ValueError):
                ProviderResult(status, data)

    async def test_unconfigured_never_returns_success(self):
        document, state = SourceDocument('resume', 'synthetic'), CaseState('test')
        llm = FakeLLMProvider()
        calls = [llm.extract_goal(document), llm.extract_profile(document),
                 llm.extract_requirements(document), llm.classify_feedback(document),
                 llm.generate_recommendations(state), FakeVacancyProvider().get('v1'),
                 FakeVacancyProvider().provider_capabilities(), FakeEducationProvider().get('e1'),
                 FakeDocumentRenderer().render_report(state), FakeDocumentRenderer().render_idp(state),
                 FakeDocumentRenderer().render_gap(state), FakeHumanReviewGateway().get_decision('r1'),
                 FakeNotificationProvider().collect_feedback('test')]
        for call in calls:
            result = await call
            self.assertEqual(result.status, 'not_configured')
            self.assertIsNone(result.data)
            self.assertTrue(result.simulated)

    async def test_fixture_isolation_and_exact_input(self):
        book = FixtureBook()
        document = SourceDocument('s1', 'synthetic resume')
        fixture = [Competency('docker')]
        book.add('extract_profile', document, ProviderResult('ok', fixture))
        fixture[0].skill_id = 'modified'
        provider = FakeLLMProvider(book)
        first = await provider.extract_profile(document)
        self.assertEqual(first.data[0].skill_id, 'docker')
        first.data.clear()
        self.assertEqual(len((await provider.extract_profile(document)).data), 1)
        self.assertEqual((await provider.extract_profile(SourceDocument('s1', 'changed'))).status, 'not_found')

    async def test_malformed_fixture_and_temporary_failure(self):
        book = FixtureBook()
        document = SourceDocument('s1', 'synthetic')
        book.add('extract_profile', document, ProviderResult('ok', [{'skill_id': 'docker', 'level': 'expert'}]))
        with self.assertRaises(ValueError):
            await FakeLLMProvider(book).extract_profile(document)
        book.add('extract_requirements', document, ProviderResult('temporarily_unavailable'))
        result = await FakeLLMProvider(book).extract_requirements(document)
        self.assertEqual(result.status, 'temporarily_unavailable')
        self.assertIsNone(result.data)

    async def test_market_approval_cursor_and_filters(self):
        book = FixtureBook()
        provider = FakeVacancyProvider(book)
        query = VacancyQuery(CareerGoal(role='Engineer'))
        self.assertEqual((await provider.search(query)).status, 'pending')
        query.goal.approved_at = utc_now()
        book.add('vacancy.search', (query, None), ProviderResult('ok', VacancyPage([Vacancy('v1')], 'next')))
        book.add('vacancy.search', (query, 'next'), ProviderResult('ok', VacancyPage([])))
        first = await provider.search(query)
        self.assertEqual(first.data.items[0].vacancy_id, 'v1')
        self.assertEqual((await provider.search(query, first.data.next_cursor)).data.items, [])
        query.limit = 10
        self.assertEqual((await provider.search(query)).status, 'not_found')

    async def test_education_uses_budget_locale_and_skills(self):
        book = FixtureBook()
        book.add('education.search', (['python'], 0, 'ru'), ProviderResult('ok', [
            EducationResource('fixture-only', ['python'], 'Synthetic exercise')]))
        provider = FakeEducationProvider(book)
        self.assertIsNone((await provider.search(['python'], 0, 'ru')).data[0].price)
        self.assertEqual((await provider.search(['python'], 100, 'ru')).status, 'not_found')

    async def test_notifications_consent_revision_and_idempotency(self):
        state = CaseState('test', revision=1)
        request = NotificationRequest('test', 1, 'approval-1', 'Synthetic goal')
        provider = FakeNotificationProvider(configured=True)
        self.assertEqual((await provider.request_goal_approval(state, request)).status, 'consent_required')
        self.assertEqual(provider.outbox, [])
        state.consent = Consent(processing=True, delivery=True, recorded_at=utc_now())
        first = await provider.request_goal_approval(state, request)
        self.assertTrue(first.simulated)
        self.assertEqual(await provider.request_goal_approval(state, request), first)
        self.assertEqual(len(provider.outbox), 1)
        request.content = 'Changed goal'
        self.assertEqual((await provider.request_goal_approval(state, request)).status, 'conflict')
        request.source_revision = 0
        self.assertEqual((await provider.request_missing_info(state, request)).status, 'conflict')
        self.assertEqual((await provider.collect_feedback('test')).status, 'pending')

    async def test_report_gate_and_offline_delivery(self):
        state = CaseState('test', revision=1, consent=Consent(processing=True, delivery=True, recorded_at=utc_now()))
        request = NotificationRequest('test', 1, 'report-1', 'Synthetic draft')
        sender = FakeNotificationProvider(configured=True)
        self.assertEqual((await sender.send_report(state, request)).status, 'pending')
        state.status = 'awaiting_candidate_feedback'
        state.issues = [ReviewIssue('i1', 'evidence', 'high', 'Missing proof')]
        self.assertEqual((await sender.send_report(state, request)).status, 'pending')
        state.issues.clear()
        self.assertEqual((await sender.send_report(state, request)).status, 'ok')
        self.assertEqual(len(sender.outbox), 1)

    async def test_review_never_auto_approves_and_scopes_revision(self):
        gateway = FakeHumanReviewGateway(configured=True)
        issue = ReviewIssue('i1', 'evidence', 'high', 'Missing proof')
        opened = await gateway.open_review('test', 1, issue)
        self.assertEqual((await gateway.get_decision(opened.data)).status, 'pending')
        self.assertEqual(await gateway.open_review('test', 1, issue), opened)
        revised = await gateway.open_review('test', 2, issue)
        self.assertNotEqual(opened.data, revised.data)
        issue.reason = 'Different issue'
        self.assertEqual((await gateway.open_review('test', 1, issue)).status, 'conflict')

    async def test_render_then_notify_same_revision(self):
        state = CaseState('test', revision=3, status='awaiting_candidate_feedback',
                          consent=Consent(processing=True, delivery=True, recorded_at=utc_now()))
        book = FixtureBook()
        book.add('render_report', state, ProviderResult('ok', RenderedDocument('test', 3, 'report', 'SYNTHETIC')))
        renderer = FakeDocumentRenderer(book)
        document = (await renderer.render_report(state)).data
        sender = FakeNotificationProvider(configured=True)
        result = await sender.send_report(state, NotificationRequest(document.case_id, document.source_revision,
                                                                     'report-v3', document.content))
        self.assertEqual(result.status, 'ok')
        self.assertTrue(result.simulated)
        stale = FixtureBook()
        stale.add('render_report', state, ProviderResult('ok', RenderedDocument('test', 2, 'report', 'STALE')))
        self.assertEqual((await FakeDocumentRenderer(stale).render_report(state)).status, 'conflict')


if __name__ == '__main__':
    unittest.main()
