import base64
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from career_agent.web import make_server
from career_agent.repository import CaseRepository
from career_agent.hh import HHClient


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'cases.sqlite3'
        self.client = Mock(configured=True)
        self.client.analyze.return_value = {'status': 'draft_profile', 'profile': {
            'summary': 'Synthetic profile', 'skills': [{'skill_id': 'resume', 'label': 'résumé',
                                                       'evidence_quote': 'Synthetic résumé'}]}}
        self.hh = HHClient()
        self.server = make_server(self.db, 0, profile_client=self.client, hh_client=self.hh)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        _, response = self.request('GET', '/api/session')
        self.token = response['token']

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        request_headers = {'X-Local-Token': getattr(self, 'token', ''), 'Content-Type': 'application/json'}
        request_headers.update(headers or {})
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=request_headers)
        response = conn.getresponse()
        data = response.read()
        mime = response.getheader('Content-Type', '')
        status = response.status
        self.assertEqual(response.getheader('Cache-Control'), 'no-store')
        conn.close()
        return status, json.loads(data) if mime.startswith('application/json') else data.decode()

    def payload(self):
        return {'filename': 'resume.txt', 'file_base64': base64.b64encode('Synthetic résumé'.encode()).decode(),
                'consent': True, 'synthetic': True,
                'goal': {'role': 'NLP Engineer', 'seniority': 'middle', 'location': 'remote'}}

    def test_create_read_revise_approve_and_stale_write(self):
        status, created = self.request('POST', '/api/create', self.payload())
        self.assertEqual(status, 200)
        self.assertEqual(created['status'], 'awaiting_goal_approval')
        case_id = created['case_id']
        status, loaded = self.request('GET', '/api/case?id=' + case_id)
        self.assertEqual(loaded['resume_text'], 'Synthetic résumé')
        status, approved = self.request('POST', '/api/approve', {'case_id': case_id, 'revision': 1, 'confirmed': True})
        self.assertEqual(status, 200)
        self.assertTrue(approved['ready_for_analysis'])
        edit = {'case_id': case_id, 'revision': 1, 'goal': self.payload()['goal']}
        self.assertEqual(self.request('POST', '/api/revise', edit)[0], 409)
        edit['revision'] = 2
        status, revised = self.request('POST', '/api/revise', edit)
        self.assertEqual(status, 200)
        self.assertIsNone(revised['goal']['approved_at'])
        self.assertEqual(len(self.request('GET', '/api/cases')[1]), 1)

    def test_delete_requires_confirmation_and_revision_and_removes_history(self):
        import sqlite3
        from contextlib import closing
        _, created = self.request('POST', '/api/create', self.payload())
        _, other = self.request('POST', '/api/create', self.payload())
        body = {'case_id': created['case_id'], 'revision': created['revision']}
        self.assertEqual(self.request('POST', '/api/case/delete', body)[0], 400)
        body['confirmed'] = True
        body['revision'] = 999
        self.assertEqual(self.request('POST', '/api/case/delete', body)[0], 409)
        body['revision'] = created['revision']
        self.assertEqual(self.request('POST', '/api/case/delete', body)[0], 200)
        self.assertEqual(self.request('GET', '/api/case?id=' + created['case_id'])[0], 404)
        self.assertEqual([s['case_id'] for s in self.request('GET', '/api/cases')[1]], [other['case_id']])
        with closing(sqlite3.connect(self.db)) as db:
            for table in ('cases', 'revisions', 'operations'):
                self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table} WHERE case_id=?',
                                            (created['case_id'],)).fetchone()[0], 0)

    def test_consent_upload_and_validation(self):
        body = self.payload()
        body['consent'] = False
        self.assertEqual(self.request('POST', '/api/create', body)[0], 400)
        body = self.payload()
        body['filename'] = 'file.exe'
        self.assertEqual(self.request('POST', '/api/create', body)[0], 400)
        body = self.payload()
        body['goal']['seniority'] = 123
        self.assertEqual(self.request('POST', '/api/create', body)[0], 400)
        self.assertEqual(self.request('GET', '/api/cases')[1], [])

    def test_background_job_requires_explicit_consents(self):
        _, created = self.request('POST', '/api/create', self.payload())
        body = dict(case_id=created['case_id'], revision=created['revision'])
        self.assertEqual(self.request('POST', '/api/ranking/start', body)[0], 400)
        self.assertEqual(self.request('GET', '/api/case?id='+created['case_id'])[1]['ranking_job'], None)

    def test_metrics_dashboard_read_only_endpoints_and_public_document(self):
        status, page = self.request('GET','/metrics')
        self.assertEqual(status,200)
        self.assertIn('Мониторинг процесса',page)
        status, data = self.request('GET','/api/metrics?days=30')
        self.assertEqual(status,200)
        self.assertEqual(data['current']['cohort_size'],0)
        self.assertIsNone(next(m for m in data['current']['metrics'] if m['id']=='failure_rate')['value'])
        self.assertEqual(self.request('GET','/api/metrics?days=0')[0],400)
        self.assertEqual(self.request('GET','/api/metrics',headers={'X-Local-Token':'wrong'})[0],403)
        self.assertEqual(self.request('GET','/business-metrics.html',headers={'X-Local-Token':''})[0],200)
        status, raw = self.request('GET','/metrics-data.json',headers={'X-Local-Token':''})
        self.assertEqual(status,200)
        self.assertNotIn('resume_text',json.dumps(raw))
        status, bundle = self.request('GET','/api/metrics/export')
        self.assertEqual(status,200)
        from career_agent.metrics import dashboard_data
        self.assertEqual(dashboard_data(bundle['snapshot']),bundle['views']['30'])

    def test_host_origin_and_token_guards(self):
        self.assertEqual(self.request('GET', '/api/session', headers={'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/api/cases', headers={'X-Local-Token': 'wrong'})[0], 403)
        self.assertEqual(self.request('POST', '/api/create', self.payload(),
                                     headers={'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/api/cases')[1], [])

    def test_assets_and_no_file_server(self):
        for path, snippet in [('/', 'Ваш следующий шаг'), ('/app.js', 'textContent'), ('/style.css', '@media')]:
            status, body = self.request('GET', path)
            self.assertEqual(status, 200)
            self.assertIn(snippet, body)
        self.assertEqual(self.request('GET', '/../../data/cases.sqlite3')[0], 404)

    def test_missing_fields_and_no_implicit_confirmation(self):
        body = self.payload()
        body['goal'] = {'role': 'NLP Engineer'}
        _, state = self.request('POST', '/api/create', body)
        self.assertIn('goal.location', state['missing_fields'])
        self.assertEqual(self.request('POST', '/api/approve', {
            'case_id': state['case_id'], 'revision': 1, 'confirmed': True})[0], 400)

    def approved_case(self):
        _, state = self.request('POST', '/api/create', self.payload())
        return self.request('POST', '/api/approve', {
            'case_id': state['case_id'], 'revision': 1, 'confirmed': True})[1]

    def test_analysis_consent_configuration_and_stale_request_block_network(self):
        state = self.approved_case()
        body = {'case_id': state['case_id'], 'revision': state['revision']}
        self.assertEqual(self.request('POST', '/api/analyze', body)[0], 400)
        body['consent_external_llm'] = True
        self.client.configured = False
        self.assertEqual(self.request('POST', '/api/analyze', body)[0], 503)
        self.client.configured = True
        body['revision'] = 1
        self.assertEqual(self.request('POST', '/api/analyze', body)[0], 409)
        self.client.analyze.assert_not_called()
        self.assertFalse(CaseRepository(self.db).get(state['case_id']).consent.external_calls)

    def test_analysis_persists_profile_evidence_and_goal_edit_invalidates_it(self):
        state = self.approved_case()
        status, analyzed = self.request('POST', '/api/analyze', {
            'case_id': state['case_id'], 'revision': state['revision'], 'consent_external_llm': True})
        self.assertEqual(status, 200)
        self.assertTrue(analyzed['analysis_started'])
        saved = CaseRepository(self.db).get(state['case_id'])
        self.assertEqual(saved.stage, 2)
        self.assertEqual(saved.competencies[0].skill_id, 'résumé')
        self.assertEqual(saved.competencies[0].evidence[0].source_id, saved.intake.source_id)
        self.assertIsNone(saved.competencies[0].level)
        self.assertEqual(saved.resume_analysis.source_revision, state['revision'])
        self.assertEqual(self.request('GET', '/api/case?id=' + saved.case_id)[1]['resume_analysis']['summary'],
                         'Synthetic profile')
        status, revised = self.request('POST', '/api/revise', {
            'case_id': saved.case_id, 'revision': saved.revision, 'goal': self.payload()['goal']})
        self.assertEqual(status, 200)
        self.assertFalse(revised['analysis_started'])
        changed = CaseRepository(self.db).get(saved.case_id)
        self.assertIsNone(changed.resume_analysis)
        self.assertEqual(changed.competencies, [])
        self.assertEqual(changed.stage, 1)

    def test_analysis_invalid_response_or_outage_does_not_save_profile(self):
        for result in ([], {'status': 'draft_profile', 'profile': {'summary': 123}}):
            state = self.approved_case()
            self.client.analyze.return_value = result
            status, _ = self.request('POST', '/api/analyze', {
                'case_id': state['case_id'], 'revision': state['revision'], 'consent_external_llm': True})
            self.assertEqual(status, 502)
            saved = CaseRepository(self.db).get(state['case_id'])
            self.assertTrue(saved.consent.external_calls)
            self.assertIsNone(saved.resume_analysis)
        self.client.analyze.side_effect = TimeoutError
        state = self.approved_case()
        self.assertEqual(self.request('POST', '/api/analyze', {
            'case_id': state['case_id'], 'revision': state['revision'], 'consent_external_llm': True})[0], 502)

    def test_analysis_partial_result_saves_valid_evidence_and_visible_warnings(self):
        state = self.approved_case()
        self.client.analyze.return_value['profile']['skills'].append(
            {'skill_id': 'python', 'label': 'Python', 'evidence_quote': 'Invented Python'})
        status, result = self.request('POST', '/api/analyze', {
            'case_id': state['case_id'], 'revision': state['revision'], 'consent_external_llm': True})
        self.assertEqual(status, 200)
        self.assertTrue(result['resume_analysis']['validation_warnings'])
        saved = CaseRepository(self.db).get(state['case_id'])
        self.assertEqual(saved.competencies[1].evidence, [])
        self.assertIsNone(saved.competencies[1].level)
        self.assertTrue(saved.competencies[0].evidence)

    def test_analysis_concurrent_edit_never_overwrites_new_goal(self):
        state = self.approved_case()
        result = self.client.analyze.return_value
        def edit_during_call(*args):
            repo = CaseRepository(self.db)
            from career_agent.intake import IntakeService
            from career_agent.state import CareerGoal
            latest = repo.get(state['case_id'])
            IntakeService(repo).revise(latest.case_id, latest.revision,
                                      CareerGoal(role='New role', seniority='middle', location='remote'))
            return result
        self.client.analyze.side_effect = edit_during_call
        self.assertEqual(self.request('POST', '/api/analyze', {
            'case_id': state['case_id'], 'revision': state['revision'], 'consent_external_llm': True})[0], 409)
        saved = CaseRepository(self.db).get(state['case_id'])
        self.assertEqual(saved.goal.role, 'New role')
        self.assertIsNone(saved.resume_analysis)

    def test_vacancy_http_import_compare_remove_and_no_external_calls(self):
        state = self.approved_case()
        payload = {'case_id': state['case_id'], 'revision': state['revision'],
                   'title': 'Synthetic NLP', 'url': 'https://example.invalid/job/1',
                   'employer': 'Synthetic Employer', 'text': 'Requirements:\nPython\nPostgres\nNice to have:\nDocker'}
        status, added = self.request('POST', '/api/vacancy/add', payload)
        self.assertEqual(status, 200)
        self.assertEqual(self.request('POST', '/api/vacancy/add', payload)[0], 409)
        # Import is independent of candidate analysis, comparison needs both.
        self.assertEqual(self.request('POST', '/api/compare', {
            'case_id': state['case_id'], 'revision': added['revision']})[0], 400)
        status, analyzed = self.request('POST', '/api/analyze', {
            'case_id': state['case_id'], 'revision': added['revision'], 'consent_external_llm': True})
        self.assertEqual(status, 200)
        status, compared = self.request('POST', '/api/compare', {
            'case_id': state['case_id'], 'revision': analyzed['revision']})
        self.assertEqual(status, 200)
        _, loaded = self.request('GET', '/api/case?id=' + state['case_id'])
        self.assertEqual(loaded['comparisons'][0]['all_requirements']['unknown_count'], 3)
        self.assertEqual(len(loaded['vacancies']), 1)
        self.assertEqual(len(loaded['gaps']), 3)
        self.assertTrue(all(g['types'] == ['not_verified'] for g in loaded['gaps']))
        self.client.analyze.assert_called_once()  # No LLM is used by market or matching.
        status, _ = self.request('POST', '/api/vacancy/remove', {
            'case_id': state['case_id'], 'revision': compared['revision'],
            'vacancy_id': loaded['vacancies'][0]['vacancy_id']})
        self.assertEqual(status, 200)
        self.assertEqual(self.request('GET', '/api/case?id=' + state['case_id'])[1]['comparisons'], [])

    def test_vacancy_validation_cannot_save_before_goal_approval(self):
        _, state = self.request('POST', '/api/create', self.payload())
        payload = {'case_id': state['case_id'], 'revision': state['revision'],
                   'title': 'Synthetic NLP', 'url': 'https://example.invalid/job/1', 'text': 'Requirements: Python'}
        self.assertEqual(self.request('POST', '/api/vacancy/add', payload)[0], 400)
        self.assertEqual(self.request('GET', '/api/case?id=' + state['case_id'])[1]['vacancies'], [])

    def test_vacancy_conditions_persist_and_compare_separately_from_technologies(self):
        state = self.approved_case()
        _, analyzed = self.request('POST', '/api/analyze', {
            'case_id': state['case_id'], 'revision': state['revision'], 'consent_external_llm': True})
        _, added = self.request('POST', '/api/vacancy/add', {
            'case_id': state['case_id'], 'revision': analyzed['revision'], 'title': 'Synthetic NLP',
            'url': 'https://example.invalid/conditions', 'text': 'Уровень дохода не указан\nОпыт работы: 1–3 года\n'
                'Тип занятости\nПолная занятость\nОформление: Трудовой договор\nГрафик: 5/2\n'
                'Рабочие часы: 8\nФормат работы: на месте работодателя\nТребования:\nPython'})
        status, _ = self.request('POST', '/api/compare', {'case_id': state['case_id'], 'revision': added['revision']})
        self.assertEqual(status, 200)
        loaded = self.request('GET', '/api/case?id=' + state['case_id'])[1]
        self.assertEqual(loaded['vacancies'][0]['conditions']['schedule']['value'], '5/2')
        checks = {c['field']: c for c in loaded['comparisons'][0]['condition_checks']}
        self.assertEqual(len(checks), 8)
        self.assertEqual(checks['income']['status'], 'unknown')
        self.assertEqual(checks['work_format']['status'], 'conflict')
        self.assertEqual(loaded['comparisons'][0]['all_requirements']['denominator'], 1)

    def test_vacancy_text_update_http_preserves_source_url_and_recovers_metadata(self):
        state = self.approved_case()
        _, added = self.request('POST', '/api/vacancy/add', {
            'case_id': state['case_id'], 'revision': state['revision'], 'title': 'Synthetic NLP',
            'url': 'https://example.invalid/update', 'text': 'Требования:\nPython'})
        before = self.request('GET', '/api/case?id=' + state['case_id'])[1]
        vacancy = before['vacancies'][0]
        status, _ = self.request('POST', '/api/vacancy/update', {
            'case_id': state['case_id'], 'revision': added['revision'], 'vacancy_id': vacancy['vacancy_id'],
            'text': 'График: 5/2\nРабочие часы: 8\n' + vacancy['source_text']})
        self.assertEqual(status, 200)
        after = self.request('GET', '/api/case?id=' + state['case_id'])[1]
        self.assertEqual(after['vacancies'][0]['source_url'], vacancy['source_url'])
        self.assertEqual(after['vacancies'][0]['conditions']['working_hours']['value'], '8')
        self.client.analyze.assert_not_called()

    def test_hh_search_without_configuration_never_imports_fake_vacancies(self):
        state = self.approved_case()
        payload = {'case_id': state['case_id'], 'revision': state['revision'],
                   'consent_external_search': True, 'filters': {'text':'NLP','scope':'spb','limit':2}}
        status, response = self.request('POST','/api/hh/search',payload)
        self.assertEqual(status,503)
        self.assertEqual(response['code'],'not_configured')
        loaded = self.request('GET','/api/case?id='+state['case_id'])[1]
        self.assertFalse(loaded['hh_api_configured'])
        self.assertEqual(loaded['vacancies'],[])
        self.assertEqual(loaded['revision'],state['revision'])

    def test_hh_search_http_configured_adapter_persists_structured_metadata(self):
        state = self.approved_case()
        self.hh.token, self.hh.user_agent = 'synthetic-only','Test/1.0 (test@example.invalid)'
        calls=[]
        def fake_json(path, params, budget):
            calls.append((path,params))
            budget['requests']+=1
            data = {'items':[{'id':'1001'}],'pages':1} if path=='/vacancies' else {
                'id':'1001','name':'Synthetic NLP','description':'<p>Требования:</p><p>Python</p>',
                'work_format':[{'id':'REMOTE','name':'Удалённо'}],
                'working_hours':[{'id':'HOURS_8','name':'8 часов'}]}
            return data,'2026-01-01T10:00:00+00:00'
        self.hh.get_json=Mock(side_effect=fake_json)
        payload = {'case_id':state['case_id'],'revision':state['revision'],
                   'filters':{'text':'NLP','scope':'spb','limit':2}}
        self.assertEqual(self.request('POST','/api/hh/search',payload)[0],400)
        self.assertEqual(calls,[])
        payload['consent_external_search']=True
        status,result=self.request('POST','/api/hh/search',payload)
        self.assertEqual(status,200)
        self.assertEqual(result['vacancy_search_report']['imported_count'],1)
        loaded=self.request('GET','/api/case?id='+state['case_id'])[1]
        self.assertEqual(loaded['vacancies'][0]['conditions']['working_hours']['value'],'8 часов')
        self.assertNotIn('synthetic-only',json.dumps(loaded))
        self.assertNotIn('Synthetic résumé',json.dumps(calls))
