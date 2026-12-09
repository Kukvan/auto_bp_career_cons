"""Draft semantic comparisons with exact resume evidence and immutable input identity."""
import json
from dataclasses import asdict
from hashlib import sha256

from .market import ManualVacancyService
from .repository import RevisionConflict
from .state import ExperienceComparison, _decode, utc_now
from .vacancy_understanding import VacancyUnderstandingClient, UnderstandingError
from .comparison_quality import review_comparison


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
        if len(row.review_reasons) > 5 or any(not reason.strip() or len(reason) > 1000 for reason in row.review_reasons):
            raise ValueError('Invalid content review reasons')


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
    if any(not isinstance(row, dict) or set(row) != {'claim_index','status','explanation','resume_quotes'} for row in rows):
        raise UnderstandingError('Модель вернула неожиданные поля оценки.')
    try:
        result = _decode(ExperienceComparison, {**hashes, 'assessments': rows, 'generated_at': utc_now()}, 'experience_comparison')
        from copy import copy
        candidate = copy(vacancy)
        candidate.experience_comparison = result
        validate_saved_comparison(candidate, resume)
        reviews = response.get('reviews')
        if reviews is not None:
            if not isinstance(reviews, list) or len(reviews) != len(rows):
                raise ValueError('Incomplete content reviews')
            by_index = {row.claim_index: row for row in result.assessments}
            seen = set()
            for review in reviews:
                if (not isinstance(review, dict) or set(review) != {'claim_index','verdict','reasons'}
                        or type(review['claim_index']) is not int or review['claim_index'] not in by_index
                        or review['claim_index'] in seen or review['verdict'] not in ('supported','needs_review')):
                    raise ValueError('Invalid content review')
                reasons = review['reasons']
                if (not isinstance(reasons, list) or len(reasons) > 5
                        or any(not isinstance(reason,str) or not reason.strip() or len(reason)>1000 for reason in reasons)
                        or (review['verdict']=='needs_review') != bool(reasons)):
                    raise ValueError('Invalid review reasons')
                seen.add(review['claim_index'])
                by_index[review['claim_index']].review_reasons = reasons
            result.content_reviewed = True
        review_comparison(candidate)
    except (ValueError, TypeError):
        raise UnderstandingError('Сопоставление не прошло проверку полноты, структуры или цитат резюме.') from None
    return result


class ExperienceMatchingClient(VacancyUnderstandingClient):
    def compare(self, vacancy, resume):
        return self.request({'mode': 'compare', 'vacancy_id': vacancy.vacancy_id,
            'vacancy_text': vacancy.source_text, 'resume_text': resume,
            'claims': comparison_claims(vacancy), 'source_sha256': digest(vacancy.source_text),
            'as_of_date': utc_now()[:10],
            'resume_sha256': digest(resume), 'claims_sha256': claims_digest(vacancy),
            'prompt_version': 'experience-comparison-quality-1', 'consent_external_llm': True,
            'consent_resume_matching': True})


class ExperienceMatchingService:
    def __init__(self, repo, client):
        self.repo, self.client = repo, client

    def review(self, case_id, revision, vacancy_id):
        state = ManualVacancyService(self.repo)._case(case_id, revision)
        vacancy = next((v for v in state.vacancies if v.vacancy_id == vacancy_id), None)
        if not vacancy or not vacancy.experience_comparison or not state.intake:
            raise ValueError('Нет сохранённого сопоставления для проверки.')
        validate_saved_comparison(vacancy, state.intake.resume_text)
        review_comparison(vacancy)
        return self.repo.save(state, revision, f'experience-quality-{vacancy_id}-{revision}')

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
