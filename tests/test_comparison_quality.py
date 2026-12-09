import unittest

from career_agent.state import Vacancy, VacancyClaim, VacancyUnderstanding, ExperienceComparison, ExperienceAssessment
from career_agent.comparison_quality import review_comparison, QUALITY_VERSION
from career_agent.experience_matching import digest, claims_digest, validate_comparison
from career_agent.vacancy_understanding import UnderstandingError


def reviewed(requirement, quote, status='full', explanation='В резюме описано применение технологии.'):
    v = Vacancy('quality-test', source_text=requirement)
    v.understanding = VacancyUnderstanding(digest(requirement), [VacancyClaim('requirement', requirement, requirement, 'must')])
    v.experience_comparison = ExperienceComparison(digest(requirement), digest(quote), claims_digest(v),
        [ExperienceAssessment(0, status, explanation, [quote] if quote else [])])
    review_comparison(v)
    return v


class ComparisonQualityTests(unittest.TestCase):
    def test_python_without_required_version_never_remains_unqualified_full(self):
        v = reviewed('Уверенное владение Python 3.10+', 'Разработал сервис на Python.')
        self.assertTrue(any('версия Python 3.10+' in x for x in v.experience_comparison.assessments[0].quality_flags))
        self.assertEqual(v.experience_comparison.assessments[0].status, 'full')  # Original is retained.
        self.assertEqual(v.experience_comparison.quality_version, QUALITY_VERSION)

    def test_compatible_version_and_project_pass_but_old_or_unspecific_version_flags(self):
        for quote, expected in [('Разработал API на Python 3.11.', False),
                                ('Разработал API на Python 3.9.', True), ('Разработал API на Python 3.', True)]:
            v = reviewed('Опыт Python 3.10+', quote)
            self.assertEqual(any('версия' in x for x in v.experience_comparison.assessments[0].quality_flags), expected)

    def test_pytorch_listing_and_framework_inference_need_review(self):
        v = reviewed('Уверенное владение PyTorch', 'Python PyTorch TensorFlow')
        self.assertTrue(any('упоминание' in x for x in v.experience_comparison.assessments[0].quality_flags))
        v = reviewed('Опыт PyTorch', 'Дообучил классификатор с Transformers.')
        self.assertTrue(v.experience_comparison.assessments[0].quality_flags)

    def test_docker_does_not_confirm_linux_or_unmentioned_library_list(self):
        for claim, quote in [('Опыт работы в OS Linux', 'Развернул сервисы в Docker/Kubernetes.'),
                             ('Pandas, NumPy, sklearn', 'Python PyTorch TensorFlow')]:
            v = reviewed(claim, quote, status='partial')
            self.assertTrue(v.experience_comparison.assessments[0].quality_flags)

    def test_full_with_explicit_limitation_flagged_and_unknown_not_treated_as_missing(self):
        v = reviewed('Опыт Python', 'Разработал API на Python.', explanation='Версия отдельно не указана.')
        self.assertTrue(any('противоречит' in x for x in v.experience_comparison.assessments[0].quality_flags))
        v = reviewed('Опыт Kubernetes', '', status='unknown', explanation='Данных недостаточно.')
        self.assertEqual(v.experience_comparison.assessments[0].quality_flags, [])
        self.assertEqual(v.experience_comparison.assessments[0].status, 'unknown')

    def test_full_tenure_without_duration_or_dates_flagged(self):
        v = reviewed('Опыт работы в NLP от 1 года', 'Работал NLP-инженером.')
        self.assertTrue(any('стажа' in x for x in v.experience_comparison.assessments[0].quality_flags))

    def test_reviewer_does_not_override_rules_and_untrusted_quality_fields_rejected(self):
        v = reviewed('Опыт Python 3.10+', 'Разработал API на Python.')
        comparison = v.experience_comparison
        data = {'vacancy_id': v.vacancy_id, 'source_sha256': comparison.source_sha256,
            'resume_sha256': comparison.resume_sha256, 'claims_sha256': comparison.claims_sha256,
            'assessments': [{'claim_index': 0, 'status': 'full', 'explanation': 'Есть опыт Python.',
                             'resume_quotes': ['Разработал API на Python.']}],
            'reviews': [{'claim_index': 0, 'verdict': 'supported', 'reasons': []}]}
        result = validate_comparison(data, v, 'Разработал API на Python.')
        self.assertTrue(result.content_reviewed)
        self.assertTrue(result.assessments[0].quality_flags)
        data['reviews'][0] = {'claim_index': 0, 'verdict': 'needs_review', 'reasons': ['Версия не подтверждена.']}
        self.assertEqual(validate_comparison(data, v, 'Разработал API на Python.').assessments[0].review_reasons, ['Версия не подтверждена.'])
        data['reviews'][0]['claim_index'] = 999
        with self.assertRaises(UnderstandingError):
            validate_comparison(data, v, 'Разработал API на Python.')
        del data['reviews']
        data['assessments'][0]['quality_flags'] = []
        with self.assertRaises(UnderstandingError):
            validate_comparison(data, v, 'Разработал API на Python.')
