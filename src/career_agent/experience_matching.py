"""Draft semantic comparisons with exact resume evidence and immutable input identity."""
import json
from dataclasses import asdict
from hashlib import sha256

from .market import ManualVacancyService
from .repository import RevisionConflict
from .state import ExperienceComparison, _decode, utc_now
from .vacancy_understanding import VacancyUnderstandingClient, UnderstandingError


def digest(text):
    return sha256(text.encode('utf-8')).hexdigest()


def comparison_claims(vacancy):
    if not vacancy.understanding:
        return []
    return [{'claim_index': index, **asdict(claim)} for index, claim in enumerate(vacancy.understanding.claims)
            if claim.kind in ('task', 'requirement')]


def claims_digest(vacancy):
    return digest(json.dumps(comparison_claims(vacancy), ensure_ascii=False, sort_keys=True))


def validate_saved_comparison(vacancy, resume):
    result = vacancy.experience_comparison
    if (not vacancy.understanding or result.source_sha256 != digest(vacancy.source_text)
            or result.resume_sha256 != digest(resume) or result.claims_sha256 != claims_digest(vacancy)):
        raise ValueError('Experience comparison has stale source')
    indices = [row.claim_index for row in result.assessments]
    expected = [claim['claim_index'] for claim in comparison_claims(vacancy)]
    if sorted(indices) != sorted(expected) or not indices:
        raise ValueError('Comparison must cover every task and requirement exactly once')
    for row in result.assessments:
        if not row.explanation.strip() or len(row.explanation) > 2500 or len(row.resume_quotes) > 5:
            raise ValueError('Invalid assessment explanation or evidence count')
        if row.status in ('full', 'partial') and not row.resume_quotes:
            raise ValueError('Supported comparison needs resume evidence')
        if any(not quote.strip() or len(quote) > 10000 or quote not in resume for quote in row.resume_quotes):
            raise ValueError('Resume evidence must be an exact source quote')


def validate_comparison(response, vacancy, resume):
    if not isinstance(response, dict) or response.get('vacancy_id') != vacancy.vacancy_id:
        raise UnderstandingError('Ответ относится к другой вакансии. Обновите workflow n8n для сопоставления.')
    hashes = {'source_sha256': digest(vacancy.source_text), 'resume_sha256': digest(resume),
              'claims_sha256': claims_digest(vacancy)}
    if any(response.get(key) != value for key, value in hashes.items()):
        raise UnderstandingError('Ответ не соответствует версии резюме или AI-разбора. Проверьте обновление workflow n8n.')
    rows = response.get('assessments')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise UnderstandingError('Ожидались оценки задач и требований вакансии.')
    try:
        result = _decode(ExperienceComparison, {**hashes, 'assessments': rows, 'generated_at': utc_now()}, 'experience_comparison')
        from copy import copy
        candidate = copy(vacancy)
        candidate.experience_comparison = result
        validate_saved_comparison(candidate, resume)
    except (ValueError, TypeError):
        raise UnderstandingError('Сопоставление не прошло проверку полноты, структуры или цитат резюме.') from None
    return result


class ExperienceMatchingClient(VacancyUnderstandingClient):
    def compare(self, vacancy, resume):
        return self.request({'mode': 'compare', 'vacancy_id': vacancy.vacancy_id,
            'vacancy_text': vacancy.source_text, 'resume_text': resume,
            'claims': comparison_claims(vacancy), 'source_sha256': digest(vacancy.source_text),
            'resume_sha256': digest(resume), 'claims_sha256': claims_digest(vacancy),
            'prompt_version': 'experience-comparison-1', 'consent_external_llm': True,
            'consent_resume_matching': True})


class ExperienceMatchingService:
    def __init__(self, repo, client):
        self.repo, self.client = repo, client

    def compare(self, case_id, revision, vacancy_id, *, consent):
        state = ManualVacancyService(self.repo)._case(case_id, revision)
        if consent is not True:
            raise ValueError('Подтвердите передачу резюме и вакансии внешней модели для сопоставления.')
        if not state.intake or not state.resume_analysis or not state.intake.resume_text.strip():
            raise ValueError('Сначала выполните анализ резюме.')
        vacancy = next((v for v in state.vacancies if v.vacancy_id == vacancy_id), None)
        if not vacancy or not comparison_claims(vacancy):
            raise ValueError('Сначала выполните AI-разбор вакансии с задачами и требованиями.')
        if not self.client.configured:
            raise UnderstandingError('Сопоставление с опытом пока не подключено.')
        state.consent.external_calls = state.consent.semantic_matching = True
        state.consent.recorded_at = utc_now()
        saved = self.repo.save(state, revision, f'experience-matching-consent-{vacancy_id}-{revision}')
        result = validate_comparison(self.client.compare(vacancy, state.intake.resume_text), vacancy, state.intake.resume_text)
        latest = self.repo.get(case_id)
        if latest.revision != saved.revision:
            raise RevisionConflict('Кейс изменился во время сопоставления. Ответ не сохранён.')
        next(v for v in latest.vacancies if v.vacancy_id == vacancy_id).experience_comparison = result
        return self.repo.save(latest, latest.revision, f'experience-matching-{vacancy_id}-{revision}')
