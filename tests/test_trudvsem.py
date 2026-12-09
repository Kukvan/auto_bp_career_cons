import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from career_agent.trudvsem import TrudClient, TrudCollectionService, TrudFilters, map_vacancy
from career_agent.hh import HHError
from career_agent.intake import IntakeService
from career_agent.repository import CaseRepository
from career_agent.state import CareerGoal, decode_case, utc_now


def vacancy():
    return {'id': 'synthetic-123', 'job-name': 'Python Engineer',
        'company': {'name': 'Synthetic Lab', 'companycode': 'synthetic-company', 'email': 'private@example.invalid'},
        'vac_url': 'https://trudvsem.ru/vacancy/card/synthetic-company/synthetic-123',
        'salary': 'от 100000', 'currency': 'руб.', 'region': {'name': 'Санкт-Петербург'},
        'schedule': 'Полный рабочий день', 'requirements': '<p>Python</p><p>PyTorch</p>',
        'duty': 'Разработка моделей, F1 0.87', 'requirement': {'experience': 3},
        'addresses': {'address': [{'location': 'Метро: Проспект Вернадского, Город Москва, Вернадского проспект, 41'}]},
        'typicalPosition': 'Data Scientist', 'category': {'specialisation': 'Информационные технологии'},
        'workPlaceType': {'workPlaceOrdinary': True},
        'contact_person': 'Do not retain', 'skills': ['Docker']}


class Opener:
    def __init__(self):
        self.payload = {'status': '200', 'meta': {'total': 1}, 'results': {'vacancies': [{'vacancy': vacancy()}]}}
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        if isinstance(self.payload, Exception):
            raise self.payload
        return io.BytesIO(json.dumps(self.payload, ensure_ascii=False).encode())


class TrudTests(unittest.TestCase):
    def test_render_preserves_numbers_conditions_and_only_explicit_requirements(self):
        result = map_vacancy(vacancy(), utc_now())
        self.assertIn('F1 0.87', result.source_text)
        self.assertTrue(result.conditions.location.value.startswith('Санкт-Петербург'))
        self.assertIn('Вернадского проспект, 41', result.source_text)
        self.assertIn('Профессия: Data Scientist', result.source_text)
        self.assertIn('Сфера деятельности: Информационные технологии', result.source_text)
        self.assertEqual(result.conditions.location.status, 'stated')
        duplicate_region = vacancy()
        duplicate_region['addresses']['address'][0]['location'] = 'Санкт-Петербург, Невский проспект, 1'
        self.assertEqual(map_vacancy(duplicate_region, utc_now()).conditions.location.value,
                         'Санкт-Петербург, Невский проспект, 1')
        self.assertEqual(result.conditions.income.value, 'от 100000 руб.')
        self.assertEqual({r.skill_id for r in result.requirements}, {'python', 'pytorch'})
        self.assertNotIn('private@example.invalid', result.source_payload_json)
        self.assertNotIn('Do not retain', result.source_payload_json)
        self.assertNotIn('docker', {r.skill_id for r in result.requirements})

    def test_filters_encode_phrase_and_use_separate_region_endpoint(self):
        url = TrudFilters('python разработчик', scope='spb').url()
        self.assertEqual(urlsplit(url).path, '/api/v1/vacancies/region/7800000000000')
        self.assertEqual(parse_qs(urlsplit(url).query)['text'], ['python разработчик'])
        self.assertEqual(parse_qs(urlsplit(url).query)['offset'], ['0'])
        with self.assertRaises(ValueError):
            TrudFilters('Python', limit=100).url()

    def test_collection_cache_consent_dedup_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = CaseRepository(Path(folder) / 'cases.sqlite3')
            intake = IntakeService(repo)
            state = intake.create('trud-test', 'Private resume', CareerGoal(role='NLP', seniority='middle',
                location='remote'), processing_consent=True, synthetic=True)
            state = intake.approve(state.case_id, state.revision, confirmed=True)
            opener = Opener()
            service = TrudCollectionService(repo, TrudClient(opener=opener, clock=lambda: 100))
            with self.assertRaises(ValueError):
                service.collect(state.case_id, state.revision, TrudFilters('Python'), consent=False)
            self.assertFalse(opener.requests)
            state = service.collect(state.case_id, state.revision, TrudFilters('Python'), consent=True)
            self.assertEqual(state.vacancies[0].import_method, 'trudvsem_api')
            self.assertEqual(json.loads(state.vacancy_search_report.filters_json)['provider'], 'trudvsem_api')
            self.assertTrue(state.consent.vacancy_search)
            state = service.collect(state.case_id, state.revision, TrudFilters('Python'), consent=True)
            self.assertEqual(len(state.vacancies), 1)
            self.assertEqual(state.vacancy_search_report.request_count, 0)
            self.assertIn('Новых вакансий нет', state.vacancy_search_report.stop_reason)
            self.assertEqual(len(opener.requests), 1)
            self.assertIsNone(opener.requests[0].get_header('Authorization'))
            self.assertNotIn('Private', opener.requests[0].full_url)
            decode_case(state.to_dict())

    def test_repeat_search_rebuilds_saved_api_card_with_new_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = CaseRepository(Path(folder) / 'cases.sqlite3')
            intake = IntakeService(repo)
            state = intake.create('trud-update', 'Private resume', CareerGoal(role='NLP',
                seniority='middle', location='remote'), processing_consent=True, synthetic=True)
            state = intake.approve(state.case_id, state.revision, confirmed=True)
            opener = Opener()
            service = TrudCollectionService(repo, TrudClient(opener=opener, clock=lambda: 100))
            state = service.collect(state.case_id, state.revision, TrudFilters('Python'), consent=True)
            original_id = state.vacancies[0].vacancy_id
            data = vacancy()
            data['addresses']['address'][0]['location'] = 'Город Москва, Вернадского проспект, 41'
            opener.payload['results']['vacancies'][0]['vacancy'] = data
            service = TrudCollectionService(repo, TrudClient(opener=opener, clock=lambda: 500))
            state = service.collect(state.case_id, state.revision, TrudFilters('Python'), consent=True)
            self.assertEqual(len(state.vacancies), 1)
            self.assertEqual(state.vacancy_search_report.updated_count, 1)
            self.assertEqual(state.vacancies[0].vacancy_id, original_id)
            self.assertIn('Город Москва', state.vacancies[0].conditions.location.value)
            decode_case(state.to_dict())

    def test_timeout_not_misreported_as_empty_results(self):
        opener = Opener()
        opener.payload = TimeoutError()
        client = TrudClient(opener=opener, clock=lambda: 100)
        with self.assertRaises(HHError) as error:
            client.fetch(TrudFilters('Python'))
        self.assertEqual(error.exception.code, 'source_unavailable')
        with self.assertRaises(HHError):
            client.fetch(TrudFilters('Python'))
        self.assertEqual(len(opener.requests), 1)

    def test_empty_success_is_distinct_from_invalid_response(self):
        opener = Opener()
        opener.payload = {'status': '200', 'meta': {'total': 0}}
        self.assertEqual(TrudClient(opener=opener).fetch(TrudFilters('Python'))[0], [])
        opener.payload = {'status': '200', 'results': 'unexpected'}
        with self.assertRaises(HHError):
            TrudClient(opener=opener).fetch(TrudFilters('Python'))
