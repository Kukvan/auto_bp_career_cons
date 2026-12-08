import unittest

from career_agent.conditions import compare_conditions, extract_conditions
from career_agent.market import extract_requirements
from career_agent.state import CareerGoal, CaseState, Vacancy, decode_case

TEXT = '''Уровень дохода не указан
Опыт работы: 1–3 года
Тип занятости
Полная занятость
Оформление: Трудовой договор
График: 5/2
Рабочие часы: 8
Формат работы: на месте работодателя
Город: Санкт-Петербург
Требования:
Python
'''


class ConditionsTests(unittest.TestCase):
    def vacancy(self, text=TEXT):
        return Vacancy('synthetic', source_text=text, conditions=extract_conditions(text, 'synthetic-source'))

    def checks(self, goal, text=TEXT):
        return {c.field: c for c in compare_conditions(self.vacancy(text), goal)}

    def test_all_metadata_values_and_exact_multiline_sources(self):
        vacancy = self.vacancy(TEXT.replace('\n', '\r\n'))
        c = vacancy.conditions
        self.assertEqual(c.income.status, 'unspecified')
        self.assertEqual(c.experience.value, '1–3 года')
        self.assertEqual(c.employment_type.value, 'Полная занятость')
        self.assertEqual(c.contract_type.value, 'Трудовой договор')
        self.assertEqual(c.schedule.value, '5/2')
        self.assertEqual(c.working_hours.value, '8')
        self.assertEqual(c.work_format.value, 'на месте работодателя')
        self.assertEqual(c.location.value, 'Санкт-Петербург')
        for field in ('income', 'experience', 'employment_type', 'contract_type', 'schedule',
                      'working_hours', 'work_format', 'location'):
            for evidence in getattr(c, field).evidence:
                self.assertIn(evidence.quote_or_span, vacancy.source_text)
        self.assertIn('Тип занятости\r\nПолная занятость', c.employment_type.evidence[0].quote_or_span)

    def test_missing_and_explicitly_unspecified_income_never_become_zero(self):
        for text in ('Salary: not disclosed', 'Требования:\nPython'):
            c = self.checks(CareerGoal(salary_min=100000), text)
            self.assertEqual(c['income'].status, 'unknown')
            self.assertNotEqual(c['income'].vacancy_value, '0')
        self.assertEqual(self.vacancy('Опыт работы:\nТребования:\nPython').conditions.experience.status, 'not_stated')

    def test_conflicting_values_are_not_silently_overwritten(self):
        vacancy = self.vacancy('Формат работы: Удалённо\nФормат работы: Офис')
        self.assertEqual(vacancy.conditions.work_format.status, 'conflicting')
        self.assertIsNone(vacancy.conditions.work_format.value)
        check = next(c for c in compare_conditions(vacancy, CareerGoal(remote_preference='Удалённо')) if c.field == 'work_format')
        self.assertEqual(check.status, 'unknown')

    def test_remote_preference_conflicts_with_onsite_without_changing_skill_score(self):
        c = self.checks(CareerGoal(remote_preference='Удалённо', location='Санкт-Петербург'))
        self.assertEqual(c['work_format'].status, 'conflict')
        self.assertEqual(c['location'].status, 'compatible')

    def test_city_or_remote_preference_is_not_treated_as_remote_only(self):
        goal = CareerGoal(location='Санкт-Петербург или удалённо')
        self.assertEqual(self.checks(goal)['work_format'].status, 'compatible')
        text = TEXT.replace('Город: Санкт-Петербург', 'Город: Москва')
        self.assertEqual(self.checks(goal, text)['work_format'].status, 'conflict')
        text = text.replace('на месте работодателя', 'Удалённо')
        checks = self.checks(goal, text)
        self.assertEqual(checks['work_format'].status, 'compatible')
        self.assertEqual(checks['location'].status, 'unknown')

    def test_experience_is_not_inferred_from_seniority_and_unset_preferences_are_visible(self):
        checks = self.checks(CareerGoal(seniority='Senior'))
        self.assertEqual(checks['experience'].status, 'unknown')
        self.assertEqual(checks['experience'].vacancy_value, '1–3 года')
        self.assertEqual(checks['employment_type'].status, 'no_preference')
        self.assertEqual(checks['contract_type'].status, 'no_preference')

    def test_explicit_preferences_compared_without_guessing_freeform_values(self):
        goal = CareerGoal(employment_type='полная', contract_type='Трудовой договор', schedule='5/2', working_hours='8 часов')
        checks = self.checks(goal)
        self.assertTrue(all(checks[f].status == 'compatible' for f in ('employment_type','contract_type','schedule','working_hours')))
        goal.schedule, goal.working_hours = '2/2', '6'
        checks = self.checks(goal)
        self.assertEqual(checks['schedule'].status, 'conflict')
        self.assertEqual(checks['working_hours'].status, 'conflict')
        goal.schedule = 'по договорённости'
        self.assertEqual(self.checks(goal)['schedule'].status, 'unknown')

    def test_income_requires_consistent_explicit_currency_period_and_tax_basis(self):
        goal = CareerGoal(salary_min=180000, salary_currency='RUB', salary_period='month', salary_tax_basis='net')
        for salary, expected in (
            ('от 200 000 RUB в месяц на руки', 'compatible'),
            ('до 170 000 RUB в месяц на руки', 'conflict'),
            ('150 000–200 000 RUB в месяц на руки', 'unknown'),
            ('200 000 USD в год gross', 'unknown'),
            ('200 000 RUB в месяц', 'unknown'),
            ('150,000 RUB в месяц на руки', 'unknown'),
            ('1.5 млн RUB в месяц на руки', 'unknown'),
        ):
            with self.subTest(salary=salary):
                self.assertEqual(self.checks(goal, 'Зарплата: '+salary)['income'].status, expected)
        self.assertEqual(self.checks(CareerGoal(salary_min=180000), 'Зарплата: 200000 RUB в месяц на руки')['income'].status, 'unknown')

    def test_metadata_is_not_a_technology_requirement(self):
        requirements, _ = extract_requirements('Требования:\nОпыт работы: 1–3 года\nPython\nГрафик: 5/2', 'https://example.invalid/1')
        self.assertEqual([r.skill_id for r in requirements], ['python'])

    def test_conditions_roundtrip_and_fabricated_evidence_rejected(self):
        state = CaseState('synthetic', vacancies=[self.vacancy()])
        restored = decode_case(state.to_dict())
        self.assertEqual(restored.vacancies[0].conditions.schedule.value, '5/2')
        data = state.to_dict()
        data['vacancies'][0]['conditions']['schedule']['evidence'][0]['quote_or_span'] = 'Invented schedule'
        with self.assertRaises(ValueError):
            decode_case(data)
