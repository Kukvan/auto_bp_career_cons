import io
import json
import tempfile
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from career_agent.intake import IntakeService
from career_agent.market import ManualVacancyService
from career_agent.repository import CaseRepository, RevisionConflict
from career_agent.state import CareerGoal, decode_case
from career_agent.vacancy_understanding import (
    VacancyUnderstandingClient, VacancyUnderstandingService, UnderstandingError, validate_understanding)


def result(vacancy):
    return {'vacancy_id': vacancy.vacancy_id,
        'source_sha256': sha256(vacancy.source_text.encode('utf-8')).hexdigest(),
        'claims': [{'kind': 'requirement', 'text': 'Python обязателен',
                    'quote': 'Требования:\nPython', 'importance': 'must'}], 'questions': ['Каков формат работы?']}


class Client:
    configured = True
    def __init__(self):
        self.calls = 0
        self.callback = None
    def analyze(self, vacancy):
        self.calls += 1
        if self.callback:
            self.callback()
        return result(vacancy)


class VacancyUnderstandingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = CaseRepository(Path(self.folder.name) / 'cases.sqlite3')
        intake = IntakeService(self.repo)
        s = intake.create('understanding-test', 'Private resume content',
            CareerGoal(role='NLP', seniority='middle', location='remote'),
            processing_consent=True, synthetic=True)
        s = intake.approve(s.case_id, s.revision, confirmed=True)
        self.state = ManualVacancyService(self.repo).add(s.case_id, s.revision, title='NLP role',
            employer='Synthetic Lab', url='https://example.invalid/job',
            text='Обязанности:\nRAG с latency 1–2 секунды\nТребования:\nPython')
        self.client = Client()
        self.service = VacancyUnderstandingService(self.repo, self.client)

    def tearDown(self):
        self.folder.cleanup()

    def analyze(self, consent=True):
        return self.service.analyze(self.state.case_id, self.state.revision,
            self.state.vacancies[0].vacancy_id, consent=consent)

    def test_analysis_roundtrip_and_manual_edit_invalidates_draft(self):
        previous_requirements = deepcopy(self.state.vacancies[0].requirements)
        saved = self.analyze()
        self.assertEqual(saved.vacancies[0].understanding.status, 'draft')
        self.assertEqual(saved.vacancies[0].requirements, previous_requirements)
        self.assertTrue(saved.consent.external_calls)
        self.assertEqual(decode_case(saved.to_dict()).vacancies[0].understanding.claims[0].importance, 'must')
        edited = ManualVacancyService(self.repo).update_text(saved.case_id, saved.revision,
            saved.vacancies[0].vacancy_id, saved.vacancies[0].source_text + '\nБудет плюсом:\nDocker')
        self.assertIsNone(edited.vacancies[0].understanding)

    def test_consent_configuration_and_stale_revision_prevent_calls(self):
        with self.assertRaises(ValueError):
            self.analyze(consent=False)
        self.client.configured = False
        with self.assertRaises(UnderstandingError):
            self.analyze()
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(self.repo.get(self.state.case_id).revision, self.state.revision)
        self.client.configured = True
        self.analyze()
        with self.assertRaises(RevisionConflict):
            self.analyze()
        self.assertEqual(self.client.calls, 1)

    def test_invalid_claims_and_wrong_source_are_rejected(self):
        v = self.state.vacancies[0]
        for field, value in [('source_sha256', 'other'), ('vacancy_id', 'other'), ('claims', []), ('questions', [42])]:
            data = result(v); data[field] = value
            with self.assertRaises(UnderstandingError):
                validate_understanding(data, v)
        for field, value in [('quote', 'Invented evidence'), ('quote', ''), ('kind', 'inferred'), ('importance', 'optional')]:
            data = result(v); data['claims'][0][field] = value
            with self.assertRaises(UnderstandingError):
                validate_understanding(data, v)

    def test_concurrent_edit_not_overwritten(self):
        def mutate():
            latest = self.repo.get(self.state.case_id)
            ManualVacancyService(self.repo).update_text(latest.case_id, latest.revision,
                latest.vacancies[0].vacancy_id, 'Требования:\nDocker')
        self.client.callback = mutate
        with self.assertRaises(RevisionConflict):
            self.analyze()
        latest = self.repo.get(self.state.case_id)
        self.assertIsNone(latest.vacancies[0].understanding)
        self.assertIn('Docker', latest.vacancies[0].source_text)

    def test_transport_sends_only_vacancy_and_explicit_consent(self):
        v = self.state.vacancies[0]
        class Opener:
            def open(inner, request, timeout):
                payload = json.loads(request.data)
                self.assertEqual(payload['vacancy_text'], v.source_text)
                self.assertTrue(payload['consent_external_llm'])
                self.assertNotIn('Private resume', request.data.decode())
                self.assertNotIn('resume_text', payload)
                self.assertEqual(timeout, 120)
                return io.BytesIO(json.dumps(result(v)).encode())
        client = VacancyUnderstandingClient('https://example.invalid/webhook', opener=Opener())
        self.assertEqual(validate_understanding(client.analyze(v), v).source_sha256,
                         sha256(v.source_text.encode('utf-8')).hexdigest())

    def test_transport_reports_workflow_error_separately_from_timeout(self):
        from urllib.error import HTTPError
        v = self.state.vacancies[0]
        class Opener:
            failure = HTTPError('https://example.invalid/webhook', 500, 'Error in workflow', {}, None)
            def open(inner, request, timeout):
                raise inner.failure
        opener = Opener()
        client = VacancyUnderstandingClient('https://example.invalid/webhook', opener=opener)
        with self.assertRaisesRegex(UnderstandingError, 'HTTP 500'):
            client.analyze(v)
        opener.failure = TimeoutError()
        with self.assertRaisesRegex(UnderstandingError, '120 секунд'):
            client.analyze(v)

    def test_http_action_persists_analysis_and_exposes_connection_status(self):
        import threading
        from urllib.request import Request, urlopen
        from career_agent.web import make_server
        server = make_server(Path(self.folder.name) / 'cases.sqlite3', port=0, vacancy_client=self.client)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        try:
            with urlopen(base + '/api/session') as response:
                token = json.load(response)['token']
            headers = {'X-Local-Token': token, 'Content-Type': 'application/json'}
            body = {'case_id': self.state.case_id, 'revision': self.state.revision,
                'vacancy_id': self.state.vacancies[0].vacancy_id, 'consent_external_llm': True}
            with urlopen(Request(base + '/api/vacancy/analyze', data=json.dumps(body).encode(), headers=headers)) as response:
                self.assertEqual(response.status, 200)
            with urlopen(Request(base + '/api/case?id=' + self.state.case_id, headers=headers)) as response:
                saved = json.load(response)
            self.assertTrue(saved['vacancy_analysis_configured'])
            self.assertEqual(saved['vacancies'][0]['understanding']['claims'][0]['quote'], 'Требования:\nPython')
        finally:
            server.shutdown(); server.server_close(); thread.join()
