"""Versioned local case contract. No network calls or implicit consent."""
from __future__ import annotations

import copy
import types
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import datetime, timezone
from typing import Literal, Union, get_args, get_origin, get_type_hints


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SourceStatus = Literal['observed', 'inferred', 'expert_verified', 'unverified']
MatchStatus = Literal['full', 'partial', 'missing', 'unknown']


@dataclass
class Evidence:
    source_id: str
    source_type: str
    quote_or_span: str | None = None
    observed_at: str | None = None
    reviewed_by: str | None = None
    source_status: SourceStatus = 'unverified'
    model_version: str | None = None
    prompt_version: str | None = None


@dataclass
class Consent:
    processing: bool = False
    external_calls: bool = False
    delivery: bool = False
    recorded_at: str | None = None
    vacancy_search: bool = False
    semantic_matching: bool = False


@dataclass
class CareerGoal:
    role: str = ''
    seniority: str | None = None
    location: str | None = None
    remote_preference: str | None = None
    salary_min: float | None = None
    constraints: list[str] = field(default_factory=list)
    approved_at: str | None = None
    employment_type: str | None = None
    contract_type: str | None = None
    schedule: str | None = None
    working_hours: str | None = None
    salary_currency: str | None = None
    salary_period: Literal['month', 'year', 'hour'] | None = None
    salary_tax_basis: Literal['gross', 'net'] | None = None


@dataclass
class Competency:
    skill_id: str
    label: str = ''
    level: int | None = None
    evidence: list[Evidence] = field(default_factory=list)
    assessment_status: SourceStatus = 'unverified'
    confidence: float | None = None
    explicit_absence: bool = False


@dataclass
class Requirement:
    skill_id: str
    label: str = ''
    match_basis: Literal['level', 'mention'] = 'level'
    min_level: int | None = None
    must_have: bool = True
    source_text: str | None = None
    source_url: str | None = None
    source_status: SourceStatus = 'unverified'


@dataclass
class VacancyFact:
    value: str | None = None
    status: Literal['stated', 'not_stated', 'unspecified', 'conflicting'] = 'not_stated'
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class VacancyConditions:
    income: VacancyFact = field(default_factory=VacancyFact)
    experience: VacancyFact = field(default_factory=VacancyFact)
    employment_type: VacancyFact = field(default_factory=VacancyFact)
    contract_type: VacancyFact = field(default_factory=VacancyFact)
    schedule: VacancyFact = field(default_factory=VacancyFact)
    working_hours: VacancyFact = field(default_factory=VacancyFact)
    work_format: VacancyFact = field(default_factory=VacancyFact)
    location: VacancyFact = field(default_factory=VacancyFact)
    extraction_version: str = ''


@dataclass
class VacancyClaim:
    kind: Literal['task', 'requirement', 'condition']
    text: str
    quote: str
    importance: Literal['must', 'nice', 'unclear'] = 'unclear'


@dataclass
class VacancyUnderstanding:
    source_sha256: str
    claims: list[VacancyClaim] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    generated_at: str | None = None
    prompt_version: str = 'vacancy-understanding-1'
    status: Literal['draft'] = 'draft'


@dataclass
class ExperienceAssessment:
    claim_index: int
    status: Literal['full', 'partial', 'unknown']
    explanation: str
    resume_quotes: list[str] = field(default_factory=list)
    quality_flags: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)


@dataclass
class ExperienceComparison:
    source_sha256: str
    resume_sha256: str
    claims_sha256: str
    assessments: list[ExperienceAssessment] = field(default_factory=list)
    generated_at: str | None = None
    status: Literal['draft'] = 'draft'
    prompt_version: str = 'experience-comparison-1'
    quality_version: str | None = None
    quality_checked_at: str | None = None
    content_reviewed: bool = False


@dataclass
class Vacancy:
    vacancy_id: str
    title: str = ''
    employer_name: str = ''
    source_text: str = ''
    extraction_warnings: list[str] = field(default_factory=list)
    import_method: Literal['unknown', 'manual', 'hh_api', 'hh_rss', 'hh_rss_manual', 'trudvsem_api'] = 'unknown'
    source_url: str | None = None
    employer_id: str | None = None
    collected_at: str | None = None
    source_status: SourceStatus = 'unverified'
    requirements: list[Requirement] = field(default_factory=list)
    conditions: VacancyConditions = field(default_factory=VacancyConditions)
    provider_vacancy_id: str | None = None
    source_payload_json: str | None = None
    understanding: VacancyUnderstanding | None = None
    experience_comparison: ExperienceComparison | None = None


@dataclass
class Match:
    vacancy_id: str
    skill_id: str
    status: MatchStatus = 'unknown'
    justification: str = ''
    sources: list[str] = field(default_factory=list)
    required_level: int | None = None
    candidate_level: int | None = None
    must_have: bool = True
    formula_version: str = 'rules-1'
    match_basis: Literal['level', 'mention'] = 'level'


@dataclass
class Coverage:
    numerator: int = 0
    denominator: int = 0
    unknown_count: int = 0


@dataclass
class ConditionCheck:
    field: str
    status: Literal['compatible', 'conflict', 'unknown', 'no_preference']
    explanation: str
    candidate_value: str | None = None
    vacancy_value: str | None = None
    formula_version: str = 'conditions-1'


@dataclass
class VacancyComparison:
    vacancy_id: str
    all_requirements: Coverage = field(default_factory=Coverage)
    must_have: Coverage = field(default_factory=Coverage)
    condition_checks: list[ConditionCheck] = field(default_factory=list)


@dataclass
class SkillDemand:
    skill_id: str
    vacancy_count: int = 0
    employer_count: int = 0


@dataclass
class MarketSummary:
    unique_vacancies: int = 0
    known_unique_employers: int = 0
    limitations: list[str] = field(default_factory=list)
    skill_demand: list[SkillDemand] = field(default_factory=list)


@dataclass
class VacancySearchReport:
    status: str
    filters_json: str
    source_revision: int
    started_at: str
    completed_at: str
    imported_count: int = 0
    duplicate_count: int = 0
    skipped_count: int = 0
    request_count: int = 0
    stop_reason: str = ''
    limitations: list[str] = field(default_factory=list)
    updated_count: int = 0


@dataclass
class Gap:
    skill_id: str
    types: list[Literal['missing_skill', 'insufficient_level', 'not_verified']] = field(default_factory=list)
    severity: Literal['unknown', 'low', 'medium', 'high'] = 'unknown'
    affected_vacancies: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    uncertainty: float | None = None


@dataclass
class ReviewDecision:
    actor_id: str
    decided_at: str
    rationale: str
    affected_fields: list[str]
    outcome: Literal['approved', 'rejected', 'needs_evidence']


@dataclass
class ReviewIssue:
    issue_id: str
    type: str
    severity: Literal['low', 'medium', 'high']
    reason: str
    related_ids: list[str] = field(default_factory=list)
    assignee_type: Literal['consultant', 'technical_expert'] = 'consultant'
    status: Literal['open', 'resolved'] = 'open'
    provenance: list[Evidence] = field(default_factory=list)
    decision: ReviewDecision | None = None


@dataclass
class AuditEvent:
    """Metadata only; quotes, resumes and human rationale belong in case data."""
    event_id: str
    kind: Literal['case_saved', 'schema_migrated', 'review_recorded']
    occurred_at: str
    revision: int


@dataclass
class IntakeData:
    resume_text: str = ''
    source_id: str = ''
    missing_fields: list[str] = field(default_factory=list)
    goal_evidence: list[Evidence] = field(default_factory=list)
    goal_input_method: Literal['manual', 'llm'] = 'manual'


@dataclass
class ResumeAchievement:
    text: str
    evidence_quote: str
    source_start: int | None = None
    source_end: int | None = None


@dataclass
class ResumeExperience:
    role: str | None = None
    organization: str | None = None
    period: str | None = None
    evidence_quote: str = ''
    source_text: str = ''
    source_start: int | None = None
    source_end: int | None = None
    achievements: list[ResumeAchievement] = field(default_factory=list)
    extraction_method: Literal['llm', 'source_layout'] = 'llm'


@dataclass
class ResumeProject:
    name: str | None = None
    description: str = ''
    skills: list[str] = field(default_factory=list)
    evidence_quote: str = ''


@dataclass
class ResumeSkill:
    skill_id: str
    label: str
    level: int | None = None
    assessment_status: Literal['observed', 'unverified'] = 'unverified'
    confidence: float | None = None
    evidence_quote: str | None = None


@dataclass
class ResumeLanguage:
    language_id: str
    label: str
    proficiency: str | None = None
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class ResumeUncertainty:
    topic: str
    question: str
    reason: str


@dataclass
class ResumeAnalysis:
    summary: str
    validation_warnings: list[str] = field(default_factory=list)
    experience: list[ResumeExperience] = field(default_factory=list)
    experience_source_text: str = ''
    experience_source_start: int | None = None
    experience_source_end: int | None = None
    experience_extraction_version: str = ''
    projects: list[ResumeProject] = field(default_factory=list)
    skills: list[ResumeSkill] = field(default_factory=list)
    languages: list[ResumeLanguage] = field(default_factory=list)
    uncertainties: list[ResumeUncertainty] = field(default_factory=list)
    source_revision: int = 0
    provider: str = 'n8n_openai_gateway'
    normalization_version: str = ''
    analyzed_at: str = field(default_factory=utc_now)


@dataclass
class CaseState:
    case_id: str
    schema_version: str = '1'
    revision: int = 0
    status: Literal['draft', 'awaiting_input', 'awaiting_goal_approval', 'analyzing', 'needs_review',
                    'planning', 'awaiting_candidate_feedback', 'completed', 'blocked'] = 'draft'
    stage: int = 1
    mode: Literal['offline_demo', 'local'] = 'local'
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    consent: Consent = field(default_factory=Consent)
    intake: IntakeData | None = None
    resume_analysis: ResumeAnalysis | None = None
    goal: CareerGoal = field(default_factory=CareerGoal)
    competencies: list[Competency] = field(default_factory=list)
    vacancies: list[Vacancy] = field(default_factory=list)
    matches: list[Match] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    comparisons: list[VacancyComparison] = field(default_factory=list)
    comparison_source_revision: int | None = None
    market_summary: MarketSummary | None = None
    vacancy_search_report: VacancySearchReport | None = None
    issues: list[ReviewIssue] = field(default_factory=list)
    events: list[AuditEvent] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    # Exact legacy import for lossless recovery, never used as current domain data.
    legacy_snapshot_json: str | None = None

    def to_dict(self) -> dict:
        result = asdict(self)
        decode_case(result)  # Validate even after in-place mutations.
        return result


def _decode(annotation, value, path):
    origin, args = get_origin(annotation), get_args(annotation)
    if origin in (Union, types.UnionType):
        for option in args:
            try:
                return _decode(option, value, path)
            except ValueError:
                pass
        raise ValueError(f'{path}: invalid optional value')
    if origin is Literal:
        if not any(type(value) is type(v) and value == v for v in args):
            raise ValueError(f'{path}: invalid enum')
        return value
    if origin is list:
        if not isinstance(value, list):
            raise ValueError(f'{path}: expected list')
        return [_decode(args[0], v, f'{path}[]') for v in value]
    if is_dataclass(annotation):
        if not isinstance(value, dict):
            raise ValueError(f'{path}: expected object')
        hints = get_type_hints(annotation)
        if set(value) - hints.keys():
            raise ValueError(f'{path}: unexpected fields')
        try:
            return annotation(**{k: _decode(hints[k], v, f'{path}.{k}') for k, v in value.items()})
        except TypeError as exc:
            raise ValueError(f'{path}: missing required fields') from exc
    if annotation is float and type(value) in (float, int):
        import math
        if not math.isfinite(value):
            raise ValueError(f'{path}: non-finite number')
        return float(value)
    if type(value) is not annotation:
        raise ValueError(f'{path}: invalid type')
    return value


def _timestamp(value: str) -> None:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError
    except ValueError as exc:
        raise ValueError('Timestamp must be ISO-8601 with timezone') from exc


def _validate_tree(obj):
    if not is_dataclass(obj):
        return
    for f in fields(obj):
        value = getattr(obj, f.name)
        if f.name.endswith('_at') and value is not None:
            _timestamp(value)
        if f.name in ('confidence', 'uncertainty') and value is not None and not 0 <= value <= 1:
            raise ValueError(f'{f.name}: expected 0..1')
        if f.name in ('level', 'min_level', 'candidate_level', 'required_level') and value is not None and value < 0:
            raise ValueError('Level must be nonnegative')
        if f.name.endswith('_id') and isinstance(value, str) and not value.strip():
            raise ValueError('Empty identifier')
        for child in value if isinstance(value, list) else [value]:
            _validate_tree(child)


def decode_case(data: dict) -> CaseState:
    state = _decode(CaseState, data, 'case')
    if state.schema_version != '1':
        raise ValueError('Unsupported schema_version; use explicit migration')
    _validate_tree(state)
    if state.revision < 0 or not 1 <= state.stage <= 6:
        raise ValueError('Invalid revision or stage')
    if state.goal.salary_min is not None and state.goal.salary_min < 0:
        raise ValueError('Salary minimum must be nonnegative')
    if datetime.fromisoformat(state.updated_at) < datetime.fromisoformat(state.created_at):
        raise ValueError('updated_at precedes created_at')
    for items, key in [(state.competencies, 'skill_id'), (state.vacancies, 'vacancy_id'),
                       (state.issues, 'issue_id'), (state.events, 'event_id')]:
        if len({getattr(x, key) for x in items}) != len(items):
            raise ValueError(f'Duplicate {key}')
    for skill in state.competencies:
        if skill.explicit_absence and (skill.level is not None or not skill.evidence):
            raise ValueError('Explicit absence needs evidence and no level')
        if skill.assessment_status in ('observed', 'expert_verified') and not skill.evidence:
            raise ValueError('Confirmed assessment needs evidence')
    for vacancy in state.vacancies:
        if vacancy.experience_comparison:
            from .experience_matching import validate_saved_comparison
            validate_saved_comparison(vacancy, state.intake.resume_text if state.intake else '')
        if vacancy.understanding:
            from hashlib import sha256
            analysis = vacancy.understanding
            if analysis.source_sha256 != sha256(vacancy.source_text.encode('utf-8')).hexdigest():
                raise ValueError('Vacancy analysis has stale source')
            if any(not c.quote.strip() or c.quote not in vacancy.source_text for c in analysis.claims):
                raise ValueError('Vacancy analysis needs exact source quotes')
        for definition in fields(VacancyConditions):
            fact = getattr(vacancy.conditions, definition.name)
            if not isinstance(fact, VacancyFact):
                continue
            if fact.status != 'not_stated' and not fact.evidence:
                raise ValueError('Vacancy condition needs evidence')
            if fact.status == 'stated' and not fact.value:
                raise ValueError('Stated condition needs value')
            if any(not e.quote_or_span or e.quote_or_span not in vacancy.source_text for e in fact.evidence):
                raise ValueError('Vacancy condition evidence must exist in original text')
        if len({r.skill_id for r in vacancy.requirements}) != len(vacancy.requirements):
            raise ValueError('Duplicate vacancy requirement')
        if vacancy.import_method in ('manual', 'hh_rss_manual') and any(
            r.match_basis != 'mention' or r.min_level is not None
            or not r.source_text or r.source_text not in vacancy.source_text
            or r.source_url != vacancy.source_url for r in vacancy.requirements
        ):
            raise ValueError('Manual requirements need original text and source, without levels')
    skills = {s.skill_id: s for s in state.competencies}
    requirements = {(v.vacancy_id, r.skill_id): r for v in state.vacancies for r in v.requirements}
    seen_matches = set()
    for match in state.matches:
        key = (match.vacancy_id, match.skill_id)
        if key not in requirements or key in seen_matches:
            raise ValueError('Match needs a unique existing requirement')
        seen_matches.add(key)
        skill = skills.get(match.skill_id)
        if match.status == 'missing' and (skill is None or not skill.explicit_absence):
            raise ValueError('Missing match needs explicit absence evidence')
        if match.status in ('full', 'partial'):
            if skill is None or not skill.evidence or not match.sources:
                raise ValueError('Assessed match needs evidence and sources')
            if match.match_basis == 'level' and skill.level is None:
                raise ValueError('Level match needs skill level')
            if match.match_basis == 'mention' and (
                requirements[key].match_basis != 'mention' or match.status != 'full'
                or skill.assessment_status not in ('observed', 'expert_verified')
                or requirements[key].source_status != 'observed'
                or not requirements[key].source_text or not requirements[key].source_url
                or requirements[key].min_level is not None
                or match.required_level is not None or match.candidate_level is not None
            ):
                raise ValueError('Mention match needs observed requirement and candidate evidence, without levels')
    for comparison in state.comparisons:
        if comparison.vacancy_id not in {v.vacancy_id for v in state.vacancies}:
            raise ValueError('Comparison needs existing vacancy')
        for coverage in (comparison.all_requirements, comparison.must_have):
            if not (0 <= coverage.numerator <= coverage.denominator
                    and 0 <= coverage.unknown_count <= coverage.denominator - coverage.numerator):
                raise ValueError('Invalid coverage counts')
        rows = [m for m in state.matches if m.vacancy_id == comparison.vacancy_id]
        required_rows = [m for m in rows if m.must_have]
        for coverage, matches in ((comparison.all_requirements, rows), (comparison.must_have, required_rows)):
            if (coverage.numerator, coverage.denominator, coverage.unknown_count) != (
                sum(m.status == 'full' for m in matches), len(matches), sum(m.status == 'unknown' for m in matches)
            ):
                raise ValueError('Coverage disagrees with saved matches')
        if len(rows) != sum(len(v.requirements) for v in state.vacancies if v.vacancy_id == comparison.vacancy_id):
            raise ValueError('Comparison must include every extracted requirement')
    if len({c.vacancy_id for c in state.comparisons}) != len(state.comparisons):
        raise ValueError('Duplicate comparison')
    if state.comparisons and (state.comparison_source_revision is None
            or not 0 <= state.comparison_source_revision <= state.revision):
        raise ValueError('Comparison needs a valid source revision')
    if any((state.consent.processing, state.consent.external_calls, state.consent.delivery, state.consent.vacancy_search)) and not state.consent.recorded_at:
        raise ValueError('Granted consent needs recorded_at')
    for issue in state.issues:
        if issue.status == 'resolved' and issue.decision is None:
            raise ValueError('Resolved issue needs a human decision')
        if issue.decision and (not issue.decision.rationale.strip() or not issue.decision.affected_fields):
            raise ValueError('Decision needs rationale and affected fields')
    if state.status == 'completed' and any(i.status == 'open' for i in state.issues):
        raise ValueError('Unresolved review prevents completion')
    if any(e.revision < 0 or e.revision > state.revision for e in state.events):
        raise ValueError('Event revision outside case history')
    return state


def migrate_case(data: dict) -> CaseState:
    """Import demo-1 without inventing timestamps, confirmations or consent."""
    import json
    from hashlib import sha256

    data = copy.deepcopy(data)
    if data.get('schema_version') == '1':
        return decode_case(data)
    if data.get('schema_version') != 'demo-1' or data.get('mode') != 'offline_demo':
        raise ValueError('Unsupported legacy schema or mode')
    goal = data['goal']
    state = CaseState(
        case_id=data['case_id'], revision=data['revision'], mode='offline_demo',
        created_at=data['created_at'], updated_at=data['created_at'], stage=6,
        status='draft' if data['status'] == 'draft_ready' else data['status'],
        goal=CareerGoal(role=goal['target_role'], seniority=goal.get('seniority'), location=goal.get('location')),
        legacy_snapshot_json=json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False),
        limitations=['Imported synthetic demo; consent and approval timestamps unknown.',
                     'Original calculations and input metadata retained in legacy snapshot.'],
    )
    for s in data['candidate_profile']['skills']:
        evidence = [Evidence(source_id=e['source'], source_type='synthetic_fixture',
                             quote_or_span=e.get('quote')) for e in s.get('evidence', [])]
        state.competencies.append(Competency(skill_id=s['skill_id'], level=s.get('level'),
                                             evidence=evidence, explicit_absence=s.get('explicit_absence', False)))
    for v in data['market']['vacancies']:
        state.vacancies.append(Vacancy(vacancy_id=v['vacancy_id'], source_url=v.get('url'),
            employer_id=v.get('employer_id'), requirements=[Requirement(
                skill_id=r['skill_id'], min_level=r.get('min_level'), must_have=r.get('required', True),
                source_url=v.get('url')) for r in v.get('requirements', [])]))
    for result in data['matching']['by_vacancy']:
        for m in result['matches']:
            state.matches.append(Match(vacancy_id=result['vacancy_id'], skill_id=m['skill_id'],
                status=m['status'], justification=m['reason'], sources=m['sources'],
                required_level=m['required_level'], candidate_level=m['candidate_level'], must_have=m['required']))
    state.gaps = [Gap(skill_id=g['skill_id'], types=g['types'], affected_vacancies=g['vacancy_ids'])
                  for g in data['skill_gaps']]
    state.issues = [ReviewIssue(issue_id=f'legacy-{n}', type=i['type'], severity=i['severity'],
                    reason=i.get('reason', 'Legacy issue; reason not recorded'),
                    related_ids=[i['skill_id']] if 'skill_id' in i else [], status=i['status'])
                    for n, i in enumerate(data['issues'])]
    digest = sha256(state.legacy_snapshot_json.encode('utf-8')).hexdigest()
    state.events = [AuditEvent(f'migrate-{digest}', 'schema_migrated', state.created_at, state.revision)]
    return decode_case(asdict(state))
