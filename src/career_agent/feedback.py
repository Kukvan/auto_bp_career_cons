"""Candidate objections are evidence of feedback, never proof of competence."""
import json
from uuid import uuid4
from .experience_matching import digest
from .market import ManualVacancyService
from .state import Evidence, ReviewIssue, ReviewDecision, utc_now


def assessment_key(vacancy, row):
    c = vacancy.experience_comparison
    return 'comparison:' + digest(json.dumps([c.source_sha256, c.resume_sha256,
        c.claims_sha256, c.generated_at, row.claim_index, row.status, row.explanation,
        row.resume_quotes], ensure_ascii=False))


def active_feedback(state, vacancy, row):
    key = assessment_key(vacancy, row)
    return [i for i in state.issues if i.type == 'candidate_assessment_feedback'
            and i.status == 'open' and vacancy.vacancy_id in i.related_ids and key in i.related_ids]


def feedback_rows(state):
    return [dict(vacancy_id=v.vacancy_id, claim_index=row.claim_index,
                 issue_id=issue.issue_id, reason=issue.reason)
            for v in state.vacancies if v.experience_comparison
            for row in v.experience_comparison.assessments
            for issue in active_feedback(state, v, row)]


class FeedbackService:
    def __init__(self, repo):
        self.repo = repo

    def submit(self, case_id, revision, vacancy_id, claim_index, comment):
        state = ManualVacancyService(self.repo)._case(case_id, revision)
        if type(claim_index) is not int or not isinstance(comment, str) or not 3 <= len(comment.strip()) <= 4000:
            raise ValueError('Укажите пункт и замечание длиной от 3 до 4000 символов.')
        v = next((v for v in state.vacancies if v.vacancy_id == vacancy_id), None)
        row = next((r for r in v.experience_comparison.assessments if r.claim_index == claim_index), None) if v and v.experience_comparison else None
        if row is None:
            raise ValueError('Нет сохранённой оценки для этого пункта.')
        if active_feedback(state, v, row):
            raise ValueError('У пункта уже есть открытое замечание. Сначала отзовите его для замены.')
        state.issues.append(ReviewIssue(uuid4().hex, 'candidate_assessment_feedback', 'medium',
            comment.strip(), related_ids=[vacancy_id, 'claim:'+str(claim_index), assessment_key(v, row)],
            provenance=[Evidence(source_id='local-candidate-feedback', source_type='candidate_input',
                quote_or_span=comment.strip(), source_status='observed')]))
        return self.repo.save(state, revision, 'candidate-feedback-'+str(revision), kind='review_recorded')

    def withdraw(self, case_id, revision, issue_id):
        state = ManualVacancyService(self.repo)._case(case_id, revision)
        issue = next((i for i in state.issues if i.issue_id == issue_id and i.type == 'candidate_assessment_feedback'), None)
        if not issue or issue.status != 'open':
            raise ValueError('Открытое замечание не найдено.')
        issue.status = 'resolved'
        issue.decision = ReviewDecision('local-candidate', utc_now(),
            'Кандидат отозвал замечание. Это не экспертное подтверждение навыка.',
            issue.related_ids, 'needs_evidence')
        return self.repo.save(state, revision, 'candidate-feedback-withdraw-'+str(revision), kind='review_recorded')
