import base64
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from career_agent.web import make_server


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = make_server(Path(self.temp.name) / 'cases.sqlite3', 0)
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
