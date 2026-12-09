"""Offline test doubles: exact request fixtures, no network or disk delivery.

No fixture means not_configured. An unmatched request means not_found, never
fabricated data. Temporary outages can be supplied as explicit failure fixtures.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, is_dataclass

from .providers import (
    EducationResource, FeedbackClassification, GoalExtraction, NotificationReceipt,
    ProviderCapabilities, ProviderResult, Recommendation, RenderedDocument, VacancyPage,
)
from .state import Competency, Requirement, ReviewDecision, Vacancy, _decode


def _plain(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


class FixtureBook:
    """Explicit responses selected by operation and exact request equality."""
    def __init__(self):
        self._entries = []

    def add(self, operation: str, request, result: ProviderResult):
        if any(op == operation and req == request for op, req, _ in self._entries):
            raise ValueError('Duplicate fixture request')
        # All responses from these adapters remain visibly simulated.
        self._entries.append((operation, deepcopy(request),
                              ProviderResult(result.status, deepcopy(result.data), simulated=True)))

    def resolve(self, operation: str, request, payload_type):
        for op, req, result in self._entries:
            if op == operation and req == request:
                if result.status == 'ok':
                    data = _decode(payload_type, _plain(result.data), 'fixture')
                    return ProviderResult('ok', data, simulated=True)
                return deepcopy(result)
        status = 'not_found' if any(op == operation for op, _, _ in self._entries) else 'not_configured'
        return ProviderResult(status, simulated=True)


class FakeLLMProvider:
    def __init__(self, fixtures: FixtureBook | None = None):
        self.fixtures = fixtures or FixtureBook()

    async def extract_goal(self, document):
        return self.fixtures.resolve('extract_goal', document, GoalExtraction)

    async def extract_profile(self, document):
        return self.fixtures.resolve('extract_profile', document, list[Competency])

    async def extract_requirements(self, document):
        return self.fixtures.resolve('extract_requirements', document, list[Requirement])

    async def classify_feedback(self, document):
        return self.fixtures.resolve('classify_feedback', document, FeedbackClassification)

    async def generate_recommendations(self, state):
        state.to_dict()
        return self.fixtures.resolve('generate_recommendations', state, list[Recommendation])


class FakeVacancyProvider:
    def __init__(self, fixtures: FixtureBook | None = None):
        self.fixtures = fixtures or FixtureBook()

    async def search(self, filters, cursor=None):
        if filters.goal.approved_at is None:
            return ProviderResult('pending', simulated=True)
        return self.fixtures.resolve('vacancy.search', (filters, cursor), VacancyPage)

    async def get(self, vacancy_id):
        return self.fixtures.resolve('vacancy.get', vacancy_id, Vacancy)

    async def provider_capabilities(self):
        return self.fixtures.resolve('vacancy.capabilities', None, ProviderCapabilities)


class FakeEducationProvider:
    def __init__(self, fixtures: FixtureBook | None = None):
        self.fixtures = fixtures or FixtureBook()

    async def search(self, skills, budget, locale):
        return self.fixtures.resolve('education.search', (skills, budget, locale), list[EducationResource])

    async def get(self, resource_id):
        return self.fixtures.resolve('education.get', resource_id, EducationResource)


class FakeNotificationProvider:
    """In-memory outbox with consent and revision checks, never real sending.

    Keys persist only for this instance's lifetime. Durable delivery deduplication
    and recipient authentication belong to a future live implementation.
    """
    def __init__(self, *, configured: bool = False, feedback: dict[str, str] | None = None):
        self.configured = configured
        self._feedback = deepcopy(feedback or {})
        self._outbox = {}

    @property
    def outbox(self):
        return deepcopy(list(self._outbox.values()))

    def _send(self, operation, state, request):
        state.to_dict()
        if not self.configured:
            return ProviderResult('not_configured', simulated=True)
        if not (state.consent.processing and state.consent.delivery and state.consent.recorded_at):
            return ProviderResult('consent_required', simulated=True)
        if not request.idempotency_key.strip():
            raise ValueError('Missing idempotency key')
        if request.case_id != state.case_id or request.source_revision != state.revision:
            return ProviderResult('conflict', simulated=True)
        if operation == 'send_report' and (state.status not in ('awaiting_candidate_feedback', 'completed')
                                           or any(i.status == 'open' for i in state.issues)):
            return ProviderResult('pending', simulated=True)
        key = (request.case_id, request.idempotency_key)
        previous = self._outbox.get(key)
        if previous:
            if previous[0] != operation or previous[1] != request:
                return ProviderResult('conflict', simulated=True)
            return deepcopy(previous[2])
        receipt = NotificationReceipt(f'offline-{len(self._outbox) + 1}', state.revision)
        result = ProviderResult('ok', receipt, simulated=True)
        self._outbox[key] = (operation, deepcopy(request), deepcopy(result))
        return result

    async def request_missing_info(self, state, request):
        return self._send('request_missing_info', state, request)

    async def request_goal_approval(self, state, request):
        return self._send('request_goal_approval', state, request)

    async def send_report(self, state, request):
        return self._send('send_report', state, request)

    async def collect_feedback(self, case_id):
        if not self.configured:
            return ProviderResult('not_configured', simulated=True)
        if case_id not in self._feedback:
            return ProviderResult('pending', simulated=True)
        return ProviderResult('ok', self._feedback[case_id], simulated=True)


class FakeHumanReviewGateway:
    def __init__(self, *, configured=False, decisions: dict[str, ReviewDecision] | None = None):
        self.configured = configured
        self._decisions = deepcopy(decisions or {})
        self._reviews = {}

    async def open_review(self, case_id, revision, issue):
        if not self.configured:
            return ProviderResult('not_configured', simulated=True)
        # JSON encoding avoids ambiguous IDs when case/issue names contain separators.
        import json
        review_id = json.dumps([case_id, revision, issue.issue_id], separators=(',', ':'))
        if review_id in self._reviews and self._reviews[review_id] != issue:
            return ProviderResult('conflict', simulated=True)
        self._reviews[review_id] = deepcopy(issue)
        return ProviderResult('ok', review_id, simulated=True)

    async def get_decision(self, review_id):
        if not self.configured:
            return ProviderResult('not_configured', simulated=True)
        if review_id not in self._reviews:
            return ProviderResult('not_found', simulated=True)
        decision = self._decisions.get(review_id)
        if decision is None:
            return ProviderResult('pending', simulated=True)
        return ProviderResult('ok', _decode(ReviewDecision, asdict(decision), 'decision'), simulated=True)


class FakeDocumentRenderer:
    def __init__(self, fixtures: FixtureBook | None = None):
        self.fixtures = fixtures or FixtureBook()

    def _render(self, kind, state):
        state.to_dict()
        result = self.fixtures.resolve(f'render_{kind}', state, RenderedDocument)
        if result.status == 'ok' and (result.data.case_id != state.case_id
                                     or result.data.source_revision != state.revision
                                     or result.data.kind != kind):
            return ProviderResult('conflict', simulated=True)
        return result

    async def render_report(self, state):
        return self._render('report', state)

    async def render_idp(self, state):
        return self._render('idp', state)

    async def render_gap(self, state):
        return self._render('gap', state)
