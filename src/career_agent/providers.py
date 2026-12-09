"""Async integration ports. Implementations must not imply success on failure."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, Literal, Protocol, TypeVar, runtime_checkable

from .state import CaseState, CareerGoal, Competency, Evidence, Requirement, ReviewDecision, ReviewIssue, Vacancy

T = TypeVar('T')
ProviderStatus = Literal['ok', 'not_configured', 'temporarily_unavailable', 'not_found',
                         'pending', 'consent_required', 'conflict']


@dataclass(frozen=True)
class ProviderResult(Generic[T]):
    status: ProviderStatus
    data: T | None = None
    simulated: bool = False

    def __post_init__(self):
        if self.status not in ('ok', 'not_configured', 'temporarily_unavailable', 'not_found',
                               'pending', 'consent_required', 'conflict'):
            raise ValueError('Invalid provider status')
        if (self.status == 'ok') != (self.data is not None):
            raise ValueError('Only successful results must contain data')


@dataclass
class SourceDocument:
    source_id: str
    text: str


@dataclass
class GoalExtraction:
    goal: CareerGoal
    evidence: list[Evidence]
    confidence: float | None = None


@dataclass
class FeedbackClassification:
    category: Literal['formal', 'content', 'clarification']
    related_ids: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Recommendation:
    text: str
    evidence: list[Evidence]


@dataclass
class VacancyQuery:
    goal: CareerGoal
    limit: int = 20


@dataclass
class VacancyPage:
    items: list[Vacancy]
    next_cursor: str | None = None


@dataclass
class ProviderCapabilities:
    supports_search: bool
    supports_get: bool
    supports_pagination: bool


@dataclass
class EducationResource:
    resource_id: str
    skill_ids: list[str]
    title: str
    source_url: str | None = None
    price: float | None = None
    currency: str | None = None
    locale: str | None = None


@dataclass
class RenderedDocument:
    case_id: str
    source_revision: int
    kind: Literal['report', 'idp', 'gap']
    content: str
    media_type: str = 'text/markdown'


@dataclass
class NotificationRequest:
    case_id: str
    source_revision: int
    idempotency_key: str
    content: str


@dataclass
class NotificationReceipt:
    receipt_id: str
    source_revision: int


@runtime_checkable
class LLMProvider(Protocol):
    async def extract_goal(self, document: SourceDocument) -> ProviderResult[GoalExtraction]: ...
    async def extract_profile(self, document: SourceDocument) -> ProviderResult[list[Competency]]: ...
    async def extract_requirements(self, document: SourceDocument) -> ProviderResult[list[Requirement]]: ...
    async def classify_feedback(self, document: SourceDocument) -> ProviderResult[FeedbackClassification]: ...
    async def generate_recommendations(self, state: CaseState) -> ProviderResult[list[Recommendation]]: ...


@runtime_checkable
class VacancyProvider(Protocol):
    async def search(self, filters: VacancyQuery, cursor: str | None = None) -> ProviderResult[VacancyPage]: ...
    async def get(self, vacancy_id: str) -> ProviderResult[Vacancy]: ...
    async def provider_capabilities(self) -> ProviderResult[ProviderCapabilities]: ...


@runtime_checkable
class EducationProvider(Protocol):
    async def search(self, skills: list[str], budget: float | None, locale: str) -> ProviderResult[list[EducationResource]]: ...
    async def get(self, resource_id: str) -> ProviderResult[EducationResource]: ...


@runtime_checkable
class NotificationProvider(Protocol):
    async def request_missing_info(self, state: CaseState, request: NotificationRequest) -> ProviderResult[NotificationReceipt]: ...
    async def request_goal_approval(self, state: CaseState, request: NotificationRequest) -> ProviderResult[NotificationReceipt]: ...
    async def send_report(self, state: CaseState, request: NotificationRequest) -> ProviderResult[NotificationReceipt]: ...
    async def collect_feedback(self, case_id: str) -> ProviderResult[str]: ...


@runtime_checkable
class HumanReviewGateway(Protocol):
    async def open_review(self, case_id: str, revision: int, issue: ReviewIssue) -> ProviderResult[str]: ...
    async def get_decision(self, review_id: str) -> ProviderResult[ReviewDecision]: ...


@runtime_checkable
class DocumentRenderer(Protocol):
    async def render_report(self, state: CaseState) -> ProviderResult[RenderedDocument]: ...
    async def render_idp(self, state: CaseState) -> ProviderResult[RenderedDocument]: ...
    async def render_gap(self, state: CaseState) -> ProviderResult[RenderedDocument]: ...
