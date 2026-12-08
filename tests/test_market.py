import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from career_agent.intake import IntakeService
from career_agent.market import ManualVacancyService, extract_requirements
from career_agent.matching import MatchingService
from career_agent.repository import CaseRepository, RevisionConflict
from career_agent.state import CareerGoal, Competency, Evidence, ResumeAnalysis, decode_case


class MarketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = CaseRepository(Path(self.temp.name) / 'cases.sqlite3')
        self.intake = IntakeService(self.repo)
        state = self.intake.create('synthetic', 'Python and SQL. Used Docker.',
            CareerGoal(role='NLP', seniority='middle', location='remote'),
            processing_consent=True, synthetic=True)
        state = self.intake.approve(state.case_id, state.revision, confirmed=True)
        state.resume_analysis = ResumeAnalysis('Synthetic profile')
        state.stage = 2
        self.state = self.repo.save(state, state.revision, 'synthetic-profile')
        self.service = ManualVacancyService(self.repo)
        self.matching = MatchingService(self.repo)

    def tearDown(self):
        self.temp.cleanup()

    def add(self, url='https://example.invalid/job/1', employer='Synthetic Employer', text=None):
        state = self.repo.get('synthetic')
        return self.service.add(state.case_id, state.revision, title='Synthetic NLP', url=url,
            employer=employer, text=text or 'Требования:\nPython\nPostgreSQL\nБудет плюсом:\nDocker')

    def test_requirements_sources_must_nice_and_unknown_lines(self):
        text = 'Требования:\nPython и Postgres\nОпыт исследований\nDocker будет плюсом\nУсловия:\nKubernetes'
        requirements, warnings = extract_requirements(text, 'https://example.invalid/1')
        self.assertEqual([(r.skill_id, r.must_have) for r in requirements],
                         [('python', True), ('postgresql', True), ('docker', False)])
        self.assertTrue(warnings)
        self.assertTrue(all(r.source_text in text and r.source_url for r in requirements))
        self.assertTrue(all(r.min_level is None and r.match_basis == 'mention' for r in requirements))

    def test_alternatives_negations_and_unclassified_mentions_not_invented(self):
        requirements, warnings = extract_requirements(
            'Python\nТребования:\nPython или Java\nDocker не требуется\nNice to have: Kubernetes',
            'https://example.invalid/1')
        self.assertEqual([(r.skill_id, r.must_have) for r in requirements], [('kubernetes', False)])
        self.assertEqual(len(warnings), 3)

    def test_mixed_must_have_and_optional_clauses_do_not_share_a_flag(self):
        requirements, warnings = extract_requirements('Python обязателен, Docker будет плюсом',
                                                       'https://example.invalid/1')
        self.assertEqual([(r.skill_id, r.must_have) for r in requirements], [('python', True), ('docker', False)])
        self.assertEqual(warnings, [])

    def test_duplicate_url_is_idempotent_and_changed_duplicate_rejected(self):
        state = self.add('https://EXAMPLE.invalid/job/1#first')
        repeated = self.add('https://example.invalid/job/1#second')
        self.assertEqual(state.revision, repeated.revision)
        self.assertEqual(len(repeated.vacancies), 1)
        with self.assertRaises(ValueError):
            self.add('https://example.invalid/job/1', text='Requirements: Java')

    def test_employer_frequency_distinct_from_vacancy_frequency(self):
        self.add()
        state = self.add('https://example.invalid/job/2', employer='  SYNTHETIC   EMPLOYER ')
        self.assertEqual(state.market_summary.unique_vacancies, 2)
        self.assertEqual(state.market_summary.known_unique_employers, 1)
        demand = next(s for s in state.market_summary.skill_demand if s.skill_id == 'python')
        self.assertEqual((demand.vacancy_count, demand.employer_count), (2, 1))
        self.assertTrue(state.market_summary.limitations)
        self.assertEqual(self.repo.get(state.case_id).vacancies[0].source_text, state.vacancies[0].source_text)

    def test_no_employer_is_invented_and_manual_intake_is_local(self):
        with patch('urllib.request.urlopen') as network:
            state = self.add(employer='')
            network.assert_not_called()
        self.assertIsNone(state.vacancies[0].employer_id)
        self.assertEqual(state.market_summary.known_unique_employers, 0)
        self.assertFalse(state.consent.external_calls)

    def test_invalid_urls_stale_write_and_limit_do_not_change_state(self):
        for url in ('file:///secret', 'javascript:alert(1)', 'https://name:password@example.invalid/1'):
            with self.assertRaises(ValueError):
                self.add(url)
        self.assertEqual(self.repo.get('synthetic').revision, self.state.revision)
        self.add()
        with self.assertRaises(RevisionConflict):
            self.service.remove('synthetic', self.state.revision, 'unknown')
        with patch('career_agent.market.MAX_VACANCIES', 1), self.assertRaises(ValueError):
            self.add('https://example.invalid/job/2')

    def test_mention_comparison_without_levels_unknown_is_not_missing(self):
        self.add()
        state = self.repo.get('synthetic')
        result = self.matching.compare(state.case_id, state.revision)
        self.assertEqual({m.skill_id: m.status for m in result.matches},
                         {'python': 'full', 'postgresql': 'unknown', 'docker': 'full'})
        self.assertTrue(all(m.candidate_level is None and m.required_level is None for m in result.matches))
        self.assertTrue(all(s.level is None for s in result.competencies))
        comparison = result.comparisons[0]
        self.assertEqual((comparison.all_requirements.numerator, comparison.all_requirements.denominator), (2, 3))
        self.assertEqual((comparison.must_have.numerator, comparison.must_have.denominator,
                          comparison.must_have.unknown_count), (1, 2, 1))
        self.assertEqual(result.gaps[0].types, ['not_verified'])
        self.assertTrue(result.gaps[0].evidence[0].quote_or_span)
        self.assertEqual(result.comparison_source_revision, state.revision)
        self.assertEqual(decode_case(result.to_dict()).stage, 3)

    def test_explicit_absence_requires_evidence(self):
        state = self.repo.get('synthetic')
        state.competencies.append(Competency('postgresql', label='PostgreSQL', explicit_absence=True,
            evidence=[Evidence('candidate-confirmation', 'candidate_input', 'No PostgreSQL experience')]))
        self.repo.save(state, state.revision, 'absence-confirmed')
        state = self.add()
        result = self.matching.compare(state.case_id, state.revision)
        self.assertEqual(next(m.status for m in result.matches if m.skill_id == 'postgresql'), 'missing')
        self.assertEqual(result.gaps[0].types, ['missing_skill'])

    def test_empty_requirements_have_zero_denominator_not_full_coverage(self):
        state = self.add(text='Unstructured text outside supported requirements.')
        result = self.matching.compare(state.case_id, state.revision)
        self.assertEqual(result.comparisons[0].all_requirements.denominator, 0)
        self.assertEqual(result.matches, [])
        self.assertTrue(result.vacancies[0].extraction_warnings)

    def test_changes_invalidate_comparison_and_preserve_history(self):
        state = self.add()
        compared = self.matching.compare(state.case_id, state.revision)
        added = self.add('https://example.invalid/job/2')
        self.assertEqual(added.comparisons, [])
        self.assertIsNone(added.comparison_source_revision)
        self.assertTrue(self.repo.get('synthetic', compared.revision).matches)
        compared = self.matching.compare(added.case_id, added.revision)
        revised = self.intake.revise(compared.case_id, compared.revision,
                                     CareerGoal(role='AI', seniority='senior', location='remote'))
        self.assertEqual(revised.stage, 1)
        self.assertEqual(revised.comparisons, [])
        self.assertIsNone(revised.market_summary)

    def test_remove_resets_comparison_and_recomputes_frequencies(self):
        state = self.add()
        state = self.matching.compare(state.case_id, state.revision)
        removed = self.service.remove(state.case_id, state.revision, state.vacancies[0].vacancy_id)
        self.assertEqual(removed.vacancies, [])
        self.assertEqual(removed.market_summary.skill_demand, [])
        self.assertEqual(removed.matches, [])

    def test_persistence_rejects_fabricated_coverage_source_and_technology_levels(self):
        state = self.add()
        result = self.matching.compare(state.case_id, state.revision)
        data = result.to_dict()
        data['comparisons'][0]['all_requirements']['numerator'] = 0
        with self.assertRaises(ValueError):
            decode_case(data)
        data = result.to_dict()
        data['vacancies'][0]['requirements'][0]['source_text'] = 'Invented requirement'
        with self.assertRaises(ValueError):
            decode_case(data)
        data = result.to_dict()
        data['matches'][0]['candidate_level'] = 3
        with self.assertRaises(ValueError):
            decode_case(data)

    def test_preference_update_keeps_sources_but_requires_approval_and_recomparison(self):
        from copy import deepcopy
        state = self.add()
        compared = self.matching.compare(state.case_id, state.revision)
        goal = deepcopy(compared.goal)
        goal.schedule = '5/2'
        revised = self.intake.revise(compared.case_id, compared.revision, goal)
        self.assertIsNotNone(revised.resume_analysis)
        self.assertEqual(len(revised.vacancies), 1)
        self.assertEqual(revised.matches, [])
        self.assertEqual(revised.comparisons, [])
        self.assertIsNone(revised.goal.approved_at)
        self.assertTrue(any('schedule: 5/2' == e.quote_or_span for e in revised.intake.goal_evidence))
        with self.assertRaises(ValueError):
            self.matching.compare(revised.case_id, revised.revision)
        approved = self.intake.approve(revised.case_id, revised.revision, confirmed=True)
        self.assertTrue(self.matching.compare(approved.case_id, approved.revision).comparisons)

    def test_updating_source_text_keeps_identity_and_history_and_resets_results(self):
        state = self.add()
        compared = self.matching.compare(state.case_id, state.revision)
        vacancy = compared.vacancies[0]
        text = 'Формат работы: Удалённо\nГрафик: 5/2\n' + vacancy.source_text
        updated = self.service.update_text(compared.case_id, compared.revision, vacancy.vacancy_id, text)
        self.assertEqual(updated.vacancies[0].vacancy_id, vacancy.vacancy_id)
        self.assertEqual(updated.vacancies[0].source_url, vacancy.source_url)
        self.assertEqual(updated.vacancies[0].conditions.schedule.value, '5/2')
        self.assertEqual(updated.comparisons, [])
        self.assertNotEqual(self.repo.get(compared.case_id, compared.revision).vacancies[0].source_text, text)
        with self.assertRaises(RevisionConflict):
            self.service.update_text(compared.case_id, compared.revision, vacancy.vacancy_id, text)
