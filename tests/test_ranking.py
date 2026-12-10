import unittest
from copy import deepcopy
from career_agent.state import (CaseState, IntakeData, ResumeAnalysis, CareerGoal,
    Vacancy, VacancyClaim, VacancyUnderstanding, ExperienceComparison, ExperienceAssessment)
from career_agent.experience_matching import digest, claims_digest
from career_agent.ranking import rank_vacancies


class RankingTests(unittest.TestCase):
    def state(self):
        resume = 'Разработал RAG.'
        v = Vacancy('v1', source_text='Разработка RAG\nKubernetes')
        v.understanding = VacancyUnderstanding(digest(v.source_text), claims=[
            VacancyClaim('task', 'Разработка RAG', 'Разработка RAG'),
            VacancyClaim('requirement', 'Kubernetes', 'Kubernetes', 'must')])
        v.experience_comparison = ExperienceComparison(digest(v.source_text), digest(resume), claims_digest(v), [
            ExperienceAssessment(0, 'full', 'Реализован RAG.', [resume]),
            ExperienceAssessment(1, 'unknown', 'Недостаточно данных.', [])])
        return CaseState('test', intake=IntakeData(resume), resume_analysis=ResumeAnalysis(summary='Synthetic'),
            goal=CareerGoal(approved_at='2026-12-10',location='Санкт-Петербург',remote_preference='Удалённо или офис'),
            vacancies=[v])

    def test_unknown_stays_unknown_with_must_weight_and_sources(self):
        s = self.state()
        row = rank_vacancies(s)[0]
        self.assertEqual(row['score'],40)
        self.assertEqual((row['full'],row['unknown'],row['must_total']), (1,1,1))
        self.assertEqual(row['evidence'][0]['resume_quotes'], ['Разработал RAG.'])
        self.assertIsNone(s.vacancies[0].experience_comparison.quality_version)

    def test_review_and_stale_results_cannot_raise_score(self):
        s = self.state()
        s.vacancies[0].experience_comparison.assessments[0].review_reasons=['Нужно проверить.']
        self.assertEqual(rank_vacancies(s)[0]['score'],0)
        s.intake.resume_text += ' Новый текст.'
        self.assertIsNone(rank_vacancies(s)[0]['score'])

    def test_condition_conflict_is_separate_and_sorted_last(self):
        s = self.state()
        other = deepcopy(s.vacancies[0]);other.vacancy_id='v2'
        other.source_text += '\nФормат работы: Офис\nГород: Москва'
        other.understanding.source_sha256=digest(other.source_text)
        other.experience_comparison.source_sha256=digest(other.source_text)
        other.experience_comparison.claims_sha256=claims_digest(other)
        s.vacancies.append(other)
        rows=rank_vacancies(s)
        self.assertEqual(rows[-1]['vacancy_id'],'v2')
        self.assertIn('location',rows[-1]['conflicts'])

    def test_empty_claims_no_score_and_configurable_weights(self):
        s=self.state()
        self.assertEqual(rank_vacancies(s,dict(must=2,nice=1,unclear=1,task=2))[0]['score'],50)
        s.vacancies[0].experience_comparison=None
        self.assertIsNone(rank_vacancies(s)[0]['score'])

