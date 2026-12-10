import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from career_agent.hh import HHClient, HHCollectionService, HHError, HHFilters, NoRedirect, map_vacancy, obtain_application_token
from career_agent.intake import IntakeService
from career_agent.market import ManualVacancyService
from career_agent.repository import CaseRepository, RevisionConflict
from career_agent.state import CareerGoal, decode_case, utc_now


def detail(identifier='1'):
    return {'id': identifier, 'name': 'Synthetic NLP Engineer', 'alternate_url': 'https://hh.ru/vacancy/'+identifier,
        'description': '<h2>Требования:</h2><p>Python</p><p>Recall@5 88%, F1 0.71–0.86</p><script>do not keep</script>',
        'employer': {'id': '100', 'name': 'Synthetic Employer', 'url': 'https://example.invalid/private'},
        'salary_range': {'from': 200000, 'to': 250000, 'currency': 'RUR', 'gross': False, 'mode': {'id':'MONTH'}},
        'experience': {'id':'between1And3','name':'От 1 года до 3 лет'},
        'employment_form': {'id':'FULL','name':'Полная занятость'},
        'work_schedule_by_days': [{'id':'FIVE_ON_TWO_OFF','name':'5/2'}],
        'working_hours': [{'id':'HOURS_8','name':'8 часов'}],
        'work_format': [{'id':'REMOTE','name':'Удалённо'}], 'area': {'id':'2','name':'Санкт-Петербург'},
        'accept_labor_contract': True, 'contacts': {'email':'unused@example.invalid'},
        'key_skills': [{'name':'Docker'}], 'published_at': '2026-01-01T10:00:00+0300'}


class Clock:
    def __init__(self):
        self.value=0.0
        self.waits=[]
    def now(self):
        return self.value
    def sleep(self, seconds):
        self.waits.append(seconds)
        self.value+=seconds


class Opener:
    def __init__(self, respond):
        self.respond=respond
        self.requests=[]
    def open(self, request, timeout):
        self.requests.append(request)
        result=self.respond(request)
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(result if isinstance(result, bytes) else json.dumps(result,ensure_ascii=False).encode())


def client(respond):
    clock=Clock()
    opener=Opener(respond)
    return HHClient('synthetic-secret', 'SyntheticTest/1.0 (test@example.invalid)',
                    opener=opener,clock=clock.now,sleep=clock.sleep),clock,opener


class HHTransportTests(unittest.TestCase):
    def test_application_token_saved_privately_without_overwriting_other_settings(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ',{},clear=True):
            path=Path(folder)/'.env'
            path.write_text('HH_CLIENT_ID=synthetic-id\nHH_CLIENT_SECRET=synthetic-secret\n'
                'HH_USER_AGENT=Test/1.0 (test@example.invalid)\nOTHER_SETTING=keep\n',encoding='utf-8')
            opener=Opener(lambda _: {'access_token':'synthetic-returned-token'})
            obtain_application_token(path,opener=opener)
            self.assertIn('HH_ACCESS_TOKEN=synthetic-returned-token',path.read_text())
            self.assertIn('OTHER_SETTING=keep',path.read_text())
            self.assertEqual(opener.requests[0].method,'POST')
            self.assertEqual(opener.requests[0].full_url,'https://api.hh.ru/token')
            self.assertIn('grant_type=client_credentials',opener.requests[0].data.decode())
            with self.assertRaises(HHError):
                obtain_application_token(path,opener=opener)
            self.assertEqual(len(opener.requests),1)

    def test_token_not_requested_with_missing_registration_credentials(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ',{},clear=True):
            opener=Opener(lambda _: {})
            with self.assertRaises(HHError):
                obtain_application_token(Path(folder)/'.env',opener=opener)
            self.assertEqual(opener.requests,[])

    def test_missing_credentials_do_not_send_requests(self):
        hh=HHClient(opener=Opener(lambda _: {}))
        with self.assertRaises(HHError) as error:
            hh.get_json('/vacancies', {}, {'requests':0,'deadline':90})
        self.assertEqual(error.exception.code, 'not_configured')
        self.assertEqual(hh.opener.requests, [])

    def test_auth_headers_throttle_cache_and_expiry(self):
        hh,clock,opener=client(lambda _: {'items':[],'pages':0})
        budget={'requests':0,'deadline':1000}
        first,observed=hh.get_json('/vacancies', {'text':'NLP'},budget)
        first['items'].append('mutation')
        cached,cached_time=hh.get_json('/vacancies', {'text':'NLP'},budget)
        self.assertEqual(cached['items'],[])
        self.assertEqual(observed,cached_time)
        self.assertEqual(len(opener.requests),1)
        self.assertEqual(opener.requests[0].get_header('Authorization'),'Bearer synthetic-secret')
        self.assertIn('SyntheticTest',opener.requests[0].get_header('Hh-user-agent'))
        hh.get_json('/vacancies', {'text':'AI'},budget)
        self.assertEqual(clock.waits,[1.0])
        clock.value=301
        hh.get_json('/vacancies', {'text':'NLP'},budget)
        self.assertEqual(budget['requests'],3)

    def test_rate_limit_stops_and_respects_retry_after_without_retry_storm(self):
        calls=[]
        def respond(request):
            calls.append(1)
            return HTTPError(request.full_url,429,'limited',{'Retry-After':'120'},io.BytesIO()) if len(calls)==1 else {}
        hh,clock,opener=client(respond)
        budget={'requests':0,'deadline':500}
        for _ in range(2):
            with self.assertRaises(HHError) as error:
                hh.get_json('/vacancies',{},budget)
            self.assertEqual(error.exception.code,'rate_limited')
        self.assertEqual(len(opener.requests),1)
        clock.value=120
        hh.get_json('/vacancies',{},budget)
        self.assertEqual(len(opener.requests),2)

    def test_401_403_stop_until_reconfiguration_and_never_switch_to_html(self):
        for status in (401,403):
            hh,_,opener=client(lambda request: HTTPError(request.full_url,status,'denied',{},io.BytesIO()))
            for _ in range(2):
                with self.assertRaises(HHError) as error:
                    hh.get_json('/vacancies',{}, {'requests':0,'deadline':500})
                self.assertEqual(error.exception.code,'access_denied')
            self.assertEqual(len(opener.requests),1)

    def test_redirects_invalid_json_and_request_budget_fail_closed(self):
        with self.assertRaises(HHError):
            NoRedirect().redirect_request(None,None,None,None,None,None)
        hh,_,opener=client(lambda _: b'<html>not JSON</html>')
        with self.assertRaises(HHError) as error:
            hh.get_json('/vacancies',{}, {'requests':0,'deadline':90})
        self.assertEqual(error.exception.code,'invalid_response')
        with self.assertRaises(HHError) as error:
            hh.get_json('/vacancies',{}, {'requests':28,'deadline':90})
        self.assertEqual(error.exception.code,'budget_reached')
        self.assertEqual(len(opener.requests),1)

    def test_latest_structured_fields_and_metrics_preserved_without_contacts(self):
        vacancy=map_vacancy(detail(),utc_now())
        self.assertEqual(vacancy.conditions.schedule.value,'5/2')
        self.assertEqual(vacancy.conditions.working_hours.value,'8 часов')
        self.assertEqual(vacancy.conditions.contract_type.value,'Трудовой договор')
        self.assertIn('в месяц на руки',vacancy.conditions.income.value)
        self.assertIn('Recall@5 88%, F1 0.71–0.86',vacancy.source_text)
        self.assertNotIn('do not keep',vacancy.source_text)
        self.assertNotIn('unused@example.invalid',vacancy.source_payload_json)
        # Structured key_skills alone do not prove a mandatory requirement.
        self.assertNotIn('docker',[r.skill_id for r in vacancy.requirements])
        self.assertEqual(vacancy.conditions.schedule.evidence[0].source_type,'hh_api_rendered')

    def test_new_salary_null_does_not_fall_back_to_deprecated_salary(self):
        payload=detail()
        payload['salary_range']=None
        payload['salary']={'from':999999,'currency':'RUR','gross':False}
        self.assertEqual(map_vacancy(payload,utc_now()).conditions.income.status,'unspecified')


class HHCollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.repo=CaseRepository(Path(self.temp.name)/'cases.sqlite3')
        intake=IntakeService(self.repo)
        state=intake.create('synthetic','Resume text must never reach HH',
            CareerGoal(role='NLP Engineer',seniority='middle',location='remote'),processing_consent=True,synthetic=True)
        self.state=intake.approve(state.case_id,state.revision,confirmed=True)
    def tearDown(self):
        self.temp.cleanup()
    def collect(self,respond,filters=None):
        hh,clock,opener=client(respond)
        saved=HHCollectionService(self.repo,hh).collect(self.state.case_id,self.state.revision,
            filters or HHFilters('NLP',limit=10),consent=True)
        return saved,hh,clock,opener

    def test_two_geographies_are_unioned_deduplicated_and_persisted(self):
        def respond(request):
            url=urlsplit(request.full_url)
            if url.path=='/vacancies':
                query=parse_qs(url.query)
                ids=['1','2'] if query['area']==['2'] else ['2','3']
                return {'pages':1,'items':[{'id':i} for i in ids]}
            return detail(url.path.rsplit('/',1)[1])
        saved,_,_,opener=self.collect(respond)
        self.assertEqual(len(saved.vacancies),3)
        self.assertEqual(saved.market_summary.known_unique_employers,1)
        self.assertEqual(saved.vacancy_search_report.imported_count,3)
        self.assertEqual(saved.vacancy_search_report.duplicate_count,1)
        self.assertTrue(saved.consent.vacancy_search)
        self.assertEqual(len(opener.requests),5)
        self.assertEqual(saved.vacancy_search_report.status,'complete')
        serialized=json.dumps(saved.to_dict())
        self.assertNotIn('synthetic-secret',serialized)
        self.assertTrue(all('Resume+text' not in request.full_url for request in opener.requests))
        self.assertEqual(decode_case(saved.to_dict()).vacancies[0].import_method,'hh_api')

    def test_partial_results_survive_access_denied(self):
        def respond(request):
            path=urlsplit(request.full_url).path
            if path=='/vacancies':
                return {'pages':1,'items':[{'id':'1'},{'id':'2'}]}
            if path.endswith('/2'):
                return HTTPError(request.full_url,403,'denied',{},io.BytesIO())
            return detail()
        saved,_,_,opener=self.collect(respond,HHFilters('NLP',scope='spb'))
        self.assertEqual(len(saved.vacancies),1)
        self.assertEqual(saved.vacancy_search_report.status,'partial')
        self.assertEqual(len(opener.requests),3)

    def test_no_consent_or_configuration_never_changes_case_or_calls_network(self):
        hh=HHClient(opener=Opener(lambda _: {}))
        service=HHCollectionService(self.repo,hh)
        with self.assertRaises(ValueError):
            service.collect('synthetic',self.state.revision,HHFilters('NLP'),consent=False)
        with self.assertRaises(HHError):
            service.collect('synthetic',self.state.revision,HHFilters('NLP'),consent=True)
        self.assertEqual(self.repo.get('synthetic').revision,self.state.revision)
        self.assertEqual(hh.opener.requests,[])

    def test_existing_manual_url_is_enriched_in_place_not_duplicated(self):
        self.state=ManualVacancyService(self.repo).add('synthetic',self.state.revision,title='Manual title',
            url='https://spb.hh.ru/vacancy/1?from=search',employer='Synthetic Employer',text='Requirements: Python')
        old_id=self.state.vacancies[0].vacancy_id
        saved,_,_,_=self.collect(lambda request: {'pages':1,'items':[{'id':'1'}]}
            if urlsplit(request.full_url).path=='/vacancies' else detail(),HHFilters('NLP',scope='spb'))
        self.assertEqual(len(saved.vacancies),1)
        self.assertEqual(saved.vacancies[0].vacancy_id,old_id)
        self.assertEqual(saved.vacancies[0].conditions.schedule.value,'5/2')
        self.assertEqual(saved.vacancy_search_report.updated_count,1)

    def test_stale_case_never_overwritten_after_network(self):
        def respond(request):
            current=self.repo.get('synthetic')
            self.repo.save(current,current.revision,'concurrent-save')
            return {'pages':0,'items':[]}
        with self.assertRaises(RevisionConflict):
            self.collect(respond,HHFilters('NLP',scope='spb'))
        self.assertEqual(self.repo.get('synthetic').vacancies,[])

    def test_filters_are_bounded_and_do_not_map_middle_to_years(self):
        for kwargs in ({'limit':21},{'period':31},{'scope':'https://example.invalid'},{'limit':True}):
            with self.assertRaises(ValueError):
                HHFilters('NLP',**kwargs)
        self.assertNotIn('experience',HHFilters('NLP').segments()[0])
