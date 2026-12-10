"""Local opt-in intake. Goal fields are candidate input, not LLM inference."""
from copy import deepcopy
from pathlib import Path

from .repository import CaseRepository, RevisionConflict
from .state import CaseState, CareerGoal, Consent, Evidence, IntakeData, utc_now

MAX_RESUME_BYTES = 1_000_000


def read_resume(path: Path) -> str:
    if path.suffix.lower() == '.docx':
        return _read_docx(path)
    if path.suffix.lower() not in ('.txt', '.md'):
        raise ValueError('Only DOCX and UTF-8 TXT/MD resumes are supported')
    with path.open('rb') as stream:
        content = stream.read(MAX_RESUME_BYTES + 1)
    if len(content) > MAX_RESUME_BYTES:
        raise ValueError('Resume exceeds 1 MB limit')
    return content.decode('utf-8-sig')


def _read_docx(path: Path) -> str:
    """Read main document paragraphs/tables only, without extracting ZIP files."""
    import zipfile
    import xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo('word/document.xml')
            if info.file_size > 10 * MAX_RESUME_BYTES:
                raise ValueError('DOCX document XML exceeds size limit')
            xml = archive.read(info)
        if b'<!DOCTYPE' in xml or b'<!ENTITY' in xml:
            raise ValueError('DOCX XML entities are not supported')
        root = ET.fromstring(xml)
        ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        paragraphs = []
        for paragraph in root.iter(ns + 'p'):
            parts = []
            for node in paragraph.iter():
                if node.tag == ns + 't':
                    parts.append(node.text or '')
                elif node.tag == ns + 'tab':
                    parts.append('\t')
                elif node.tag in (ns + 'br', ns + 'cr'):
                    parts.append('\n')
            if ''.join(parts).strip():
                paragraphs.append(''.join(parts))
        text = '\n'.join(paragraphs)
        if not text.strip():
            raise ValueError('DOCX has no readable text; OCR is not implemented')
        if len(text.encode('utf-8')) > MAX_RESUME_BYTES:
            raise ValueError('Resume exceeds 1 MB limit')
        return text
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError('Invalid DOCX main document') from exc


def _validate_intake(state: CaseState) -> None:
    missing = []
    if not state.intake.resume_text.strip():
        missing.append('resume_text')
    for field in ('role', 'seniority', 'location'):
        value = getattr(state.goal, field)
        if not value or not value.strip():
            missing.append('goal.' + field)
    state.intake.missing_fields = missing
    state.status = 'awaiting_input' if missing else 'awaiting_goal_approval'
    if any(issue.status == 'open' for issue in state.issues):
        state.status = 'needs_review'


def _manual_goal(state: CaseState, goal: CareerGoal) -> None:
    goal = deepcopy(goal)
    goal.approved_at = None
    state.goal = goal
    state.intake.goal_input_method = 'manual'
    state.intake.goal_evidence = [Evidence(
        source_id='candidate-goal-input', source_type=(
            'synthetic_candidate_input' if state.mode == 'offline_demo' else 'candidate_input'),
        quote_or_span=f'{field}: {getattr(goal, field)}', source_status='observed',
    ) for field in ('role', 'seniority', 'location', 'remote_preference', 'salary_min', 'constraints',
                    'employment_type', 'contract_type', 'schedule', 'working_hours',
                    'salary_currency', 'salary_period', 'salary_tax_basis')
        if getattr(goal, field) not in (None, '', [])]
    _validate_intake(state)


class IntakeService:
    def __init__(self, repository: CaseRepository):
        self.repository = repository

    def create(self, case_id: str, resume_text: str, goal: CareerGoal, *,
               processing_consent: bool, synthetic: bool, allow_local_real: bool = False) -> CaseState:
        if processing_consent is not True:
            raise ValueError('Explicit processing consent required; no case saved')
        if synthetic is not True and allow_local_real is not True:
            raise ValueError('Real data requires explicit local-real opt-in')
        if synthetic and allow_local_real:
            raise ValueError('Choose synthetic or local-real, not both')
        if len(resume_text.encode('utf-8')) > MAX_RESUME_BYTES:
            raise ValueError('Resume exceeds 1 MB limit')
        state = CaseState(case_id, mode='offline_demo' if synthetic else 'local', consent=Consent(
            processing=True, recorded_at=utc_now()), intake=IntakeData(
                resume_text=resume_text, source_id='synthetic-resume' if synthetic else 'local-resume'))
        if not synthetic:
            state.limitations.append('Local real-data opt-in; SQLite is not encrypted. No external calls or delivery.')
        _manual_goal(state, goal)
        return self.repository.save(state, 0, 'intake-created')

    def revise(self, case_id: str, expected_revision: int, goal: CareerGoal,
               resume_text: str | None = None) -> CaseState:
        state = self.repository.get(case_id)
        if state.revision != expected_revision:
            raise RevisionConflict('Case changed; read current goal before editing')
        if state.intake is None or state.stage not in (1, 2, 3):
            raise ValueError('Only intake-stage cases can be revised here')
        core = ('role', 'seniority', 'constraints')
        preferences = ('location', 'remote_preference', 'salary_min', 'salary_currency',
                       'salary_period', 'salary_tax_basis', 'employment_type', 'contract_type',
                       'schedule', 'working_hours')
        keep_sources = (resume_text is None
            and all(getattr(state.goal, name) == getattr(goal, name) for name in core)
            and any(getattr(state.goal, name) != getattr(goal, name) for name in preferences))
        if resume_text is not None:
            if len(resume_text.encode('utf-8')) > MAX_RESUME_BYTES:
                raise ValueError('Resume exceeds 1 MB limit')
            state.intake.resume_text = resume_text
        state.stage = 1
        if not keep_sources:
            state.resume_analysis = None
            state.competencies = []
            state.vacancies = []
            state.market_summary = None
        state.matches = []
        state.gaps = []
        state.comparisons = []
        state.comparison_source_revision = None
        state.vacancy_search_report = None
        _manual_goal(state, goal)
        return self.repository.save(state, expected_revision, f'intake-revised-{expected_revision}')

    def approve(self, case_id: str, expected_revision: int, *, confirmed: bool) -> CaseState:
        if confirmed is not True:
            raise ValueError('Explicit candidate confirmation required')
        state = self.repository.get(case_id)
        event_id = f'goal-approved-{expected_revision}'
        if (state.revision == expected_revision + 1 and state.goal.approved_at
                and state.events[-1].event_id == event_id):
            return state
        if state.revision != expected_revision:
            raise RevisionConflict('Goal changed; inspect and confirm the current revision')
        if state.intake is None or state.stage != 1:
            raise ValueError('Case is not at intake stage')
        _validate_intake(state)
        if state.status != 'awaiting_goal_approval' or not state.consent.processing:
            raise ValueError('Complete missing fields and resolve review issues before approval')
        if state.goal.approved_at:
            raise ValueError('Goal already approved')
        state.goal.approved_at = utc_now()
        state.status = 'draft'  # Approved input; analysis has not run.
        return self.repository.save(state, expected_revision, event_id)


def intake_summary(state: CaseState) -> dict:
    """Display requested goal, never resume text or contact details in CLI output."""
    from dataclasses import asdict
    return {'case_id': state.case_id, 'revision': state.revision, 'status': state.status,
            'mode': state.mode, 'goal': asdict(state.goal),
            'missing_fields': state.intake.missing_fields if state.intake else [],
            'ready_for_analysis': bool(state.goal.approved_at and state.consent.processing
                                       and state.intake and not state.intake.missing_fields
                                       and not any(i.status == 'open' for i in state.issues)),
            'analysis_started': state.resume_analysis is not None}
