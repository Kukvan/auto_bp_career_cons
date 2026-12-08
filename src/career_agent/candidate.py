"""Candidate extraction boundary and conservative, evidence-based normalization."""
import copy
import json
import re
from urllib.request import Request, urlopen

from .state import Competency, Evidence, ResumeAnalysis, ResumeUncertainty, _decode, _validate_tree, utc_now
from .experience import EXPERIENCE_VERSION, extract_experience_source
from .languages import extract_languages, language_id

TAXONOMY_VERSION = 'candidate-taxonomy-2'
MAX_RESPONSE_BYTES = 2_000_000
# Only equivalent technology names. SQL does not imply PostgreSQL or vice versa.
ALIASES = {
    'python': ('Python',), 'pytorch': ('PyTorch', 'Torch'),
    'scikit-learn': ('scikit-learn', 'sklearn', 'scikit learn'),
    'nlp': ('NLP', 'natural language processing', 'обработка естественного языка'),
    'sql': ('SQL',), 'postgresql': ('PostgreSQL', 'Postgres'),
    'c++': ('C++',), 'c#': ('C#',),
    'tensorflow': ('TensorFlow',), 'transformers': ('Huggingface Transformers', 'Hugging Face Transformers', 'Transformers'),
    'spacy': ('spaCy',), 'faiss': ('Faiss',), 'elasticsearch': ('ElasticSearch', 'Elasticsearch', 'Elastic'),
    'docker': ('Docker',), 'kubernetes': ('Kubernetes', 'K8s'), 'fastapi': ('FastAPI',),
    'airflow': ('Airflow',), 'mlflow': ('MLflow',), 'redis': ('Redis',),
    'rag': ('RAG', 'retrieval augmented generation'), 'bm25': ('BM25',),
    'bert': ('BERT',), 'sbert': ('SBERT', 'Sentence-BERT'), 'hdbscan': ('HDBSCAN',),
    'java': ('Java',), 'javascript': ('JavaScript',), 'git': ('Git',), 'linux': ('Linux',),
    'llm': ('LLM',), 'pandas': ('pandas',), 'numpy': ('NumPy',),
}


class ProfileResponseError(ValueError):
    """Provider output cannot be used as evidence."""


class N8nProfileClient:
    def __init__(self, webhook: str):
        self.webhook = webhook

    @property
    def configured(self):
        return self.webhook.startswith('https://')

    def analyze(self, case_id: str, resume_text: str) -> dict:
        if not self.configured:
            raise ValueError('N8n webhook is not configured')
        body = json.dumps({'case_id': case_id, 'resume_text': resume_text,
                           'consent_external_llm': True}, ensure_ascii=False).encode('utf-8')
        request = Request(self.webhook, data=body,
                          headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')
        with urlopen(request, timeout=120) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProfileResponseError('Provider response exceeds limit')
        return json.loads(raw.decode('utf-8'))


def _text(value):
    return ' '.join(value.split())


def normalize_skill(label: str) -> str:
    key = _text(label).casefold()
    for skill_id, names in ALIASES.items():
        if key in (name.casefold() for name in names):
            return skill_id
    return key


def _mentions(quote: str, skill_id: str, label: str) -> bool:
    return any(re.search(r'(?<!\w)' + re.escape(name.casefold()) + r'(?!\w)', quote.casefold())
               for name in ALIASES.get(skill_id, (label,)))


def _literal_skill_quote(resume: str, skill_id: str, label: str) -> str | None:
    """Recover a literal mention when the model omits evidence, never infer use."""
    for name in ALIASES.get(skill_id, (label,)):
        match = re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', resume, re.IGNORECASE)
        if match:
            start = max(resume.rfind('\n', 0, match.start()) + 1, match.start() - 100)
            line_end = resume.find('\n', match.end())
            end = min(len(resume) if line_end < 0 else line_end, match.end() + 100)
            return resume[start:end]
    return None


def validate_profile(result: dict, resume: str, source_id: str, revision: int):
    """A quote proves a mention, never proficiency. Quarantine invalid citations.

    Skill IDs are derived from labels rather than trusting IDs proposed by LLM.
    Unknown skills stay distinct. Duplicate aliases retain all distinct evidence.
    """
    try:
        if not isinstance(result, dict) or result.get('status') != 'draft_profile':
            raise ValueError('Expected draft_profile')
        profile = _decode(ResumeAnalysis, result['profile'], 'resume_analysis')
        _validate_tree(profile)
        # These warnings describe local checks, never trust model-supplied ones.
        profile.validation_warnings = []
        profile.languages, language_warnings = extract_languages(resume, source_id)
        profile.validation_warnings.extend(language_warnings)
        # Natural languages are a separate category. Technology proficiency is
        # outside this profile contract and must not generate level questions.
        profile.skills = [s for s in profile.skills if language_id(s.label) is None]
        technology_topics = {normalize_skill(s.label) for s in profile.skills}
        technology_topics.update(normalize_skill(s.skill_id) for s in profile.skills)
        profile.uncertainties = [u for u in profile.uncertainties if not (
            u.reason == 'Предложенный моделью уровень не принят: цитата подтверждает упоминание, а не шкалу владения.'
            or (normalize_skill(u.topic) in technology_topics and
                re.search(r'уров|proficiency|skill level', u.question, re.IGNORECASE)))]
        normalized_resume = _text(resume)
        source = extract_experience_source(resume)
        profile.experience_source_text = source.text
        profile.experience_source_start = source.start
        profile.experience_source_end = source.end
        profile.experience_extraction_version = ''
        if source.entries is not None:
            # The source adapter preserves every paragraph, even when the LLM
            # omitted an entire job or quoted only its first achievement.
            profile.experience = source.entries
            profile.experience_extraction_version = EXPERIENCE_VERSION
            profile.uncertainties = [u for u in profile.uncertainties if not (
                u.topic.startswith('experience-') and u.reason ==
                'Модель не предоставила точную цитату. Запись не принята как подтверждённый факт.')]
        else:
            if source.text or profile.experience:
                profile.validation_warnings.append(
                    'Полнота структурированного опыта не подтверждена: формат раздела не распознан. Проверьте исходный текст опыта.')
            for item in profile.experience:
                item.source_text = ''
                item.source_start = item.source_end = None
                item.extraction_method = 'llm'
                item.achievements = [a for a in item.achievements
                    if _text(a.evidence_quote) and _text(a.evidence_quote) in normalized_resume
                    and _text(a.text) == _text(a.evidence_quote)]
                for achievement in item.achievements:
                    achievement.source_start = achievement.source_end = None
        for field, label in (('experience', 'Опыт'), ('projects', 'Проекты')):
            supported = []
            for index, item in enumerate(getattr(profile, field), 1):
                quote = _text(item.evidence_quote)
                if quote and quote in normalized_resume:
                    supported.append(item)
                else:
                    profile.validation_warnings.append(
                        f'{label}, запись {index}: исключена из профиля — точная цитата не найдена в резюме.')
                    profile.uncertainties.append(ResumeUncertainty(f'{field}-{index}',
                        f'Каким фрагментом резюме подтвердить запись {index} ({label.lower()})?',
                        'Модель не предоставила точную цитату. Запись не принята как подтверждённый факт.'))
            setattr(profile, field, supported)
        skills = {}
        for skill in profile.skills:
            if not skill.label.strip():
                raise ValueError('Empty skill label')
            skill.skill_id = normalize_skill(skill.label)
            quote = _text(skill.evidence_quote or '')
            if quote and (quote not in normalized_resume or not _mentions(quote, skill.skill_id, skill.label)):
                profile.validation_warnings.append(
                    f'{skill.label}: цитата модели отклонена. Доказательством может быть только точное упоминание в исходном резюме.')
                profile.uncertainties.append(ResumeUncertainty(skill.skill_id,
                    f'Где в резюме подтверждается навык «{skill.label}»?',
                    'Цитата модели отсутствует в исходном тексте или не содержит упоминания навыка.'))
                skill.evidence_quote = None
                quote = ''
            if not quote:
                # This is a new citation copied from the original resume, not a
                # fuzzy correction or acceptance of the model's discarded quote.
                skill.evidence_quote = _literal_skill_quote(resume, skill.skill_id, skill.label)
                quote = _text(skill.evidence_quote or '')
            skill.level = None
            skill.assessment_status = 'observed' if quote else 'unverified'
            skill.confidence = None  # Model confidence is not a calibrated measurement.
            competency = skills.setdefault(skill.skill_id, Competency(skill.skill_id, label=skill.label))
            if quote:
                evidence = Evidence(source_id=source_id, source_type='resume', quote_or_span=skill.evidence_quote,
                                    observed_at=utc_now(), source_status='observed',
                                    prompt_version='n8n-resume-profile-1')
                if not any(e.quote_or_span == evidence.quote_or_span for e in competency.evidence):
                    competency.evidence.append(evidence)
                competency.assessment_status = 'observed'
        profile.source_revision = revision
        profile.provider = 'n8n_openai_gateway'
        profile.analyzed_at = utc_now()
        profile.normalization_version = TAXONOMY_VERSION
        # Consolidate duplicate skill rows along with their evidence in competencies.
        unique = {}
        for skill in profile.skills:
            if skill.skill_id not in unique or (skill.evidence_quote and not unique[skill.skill_id].evidence_quote):
                unique[skill.skill_id] = copy.deepcopy(skill)
        profile.skills = list(unique.values())
        return profile, list(skills.values())
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ProfileResponseError('Invalid profile or unsupported evidence') from exc
