import json
import tempfile
import unittest
from pathlib import Path
from copy import deepcopy

from career_agent.intake import IntakeService
from career_agent.market import ManualVacancyService
from career_agent.repository import CaseRepository, RevisionConflict
from career_agent.state import CareerGoal, ResumeAnalysis, VacancyClaim, VacancyUnderstanding, decode_case, utc_now
from career_agent.experience_matching import (
    ExperienceMatchingService, validate_comparison, claims_digest, digest)
from career_agent.vacancy_understanding import UnderstandingError


def response(v, resume):
    return {'vacancy_id': v.vacancy_id, 'source_sha256': digest(v.source_text),
        'resume_sha256': digest(resume), 'claims_sha256': claims_digest(v),
        'assessments': [{'claim_index': 0, 'status': 'full',
            'explanation': 'В резюме описана разработка RAG с измеримой задержкой.',
            'resume_quotes': ['Разработал RAG; latency 1–2 секунды.']},
            {'claim_index': 1, 'status': 'unknown', 'explanation': 'Опыт Kubernetes не подтверждён текстом.', 'resume_quotes': []}]}


class Client:
    configured = True
    def __init__(self):
        self.calls = 0
        self.callback = None
    def compare(self, v, resume):
        self.calls += 1
        if self.callback:
            self.callback()
        return response(v, resume)


class ExperienceMatchingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = CaseRepository(Path(self.folder.name) / 'cases.sqlite3')
        intake = IntakeService(self.repo)
        s = intake.create('semantic-test', 'Разработал RAG; latency 1–2 секунды.',
            CareerGoal(role='NLP', seniority='middle', location='remote'),
            processing_consent=True, synthetic=True)
        s = intake.approve(s.case_id, s.revision, confirmed=True)
        s = ManualVacancyService(self.repo).add(s.case_id, s.revision, title='Synthetic role',
            url='https://example.invalid/job', employer='Synthetic Lab',
            text='Обязанности:\nРазработка RAG\nТребования:\nKubernetes')
        s.resume_analysis = ResumeAnalysis(summary='Synthetic profile')
        v = s.vacancies[0]
        v.understanding = VacancyUnderstanding(digest(v.source_text), claims=[
            VacancyClaim('task', 'Разработка RAG', 'Разработка RAG'),
            VacancyClaim('requirement', 'Kubernetes', 'Kubernetes', 'must')])
        self.state = self.repo.save(s, s.revision, 'test-profile')
        self.client = Client()
        self.service = ExperienceMatchingService(self.repo, self.client)

    def tearDown(self):
        self.folder.cleanup()

    def compare(self, consent=True):
        s = self.state
        return self.service.compare(s.case_id, s.revision, s.vacancies[0].vacancy_id, consent=consent)

    def test_roundtrip_unknown_is_not_missing_and_edit_invalidates_result(self):
        saved = self.compare()
        self.assertTrue(saved.consent.semantic_matching)
        v = decode_case(saved.to_dict()).vacancies[0]
        self.assertEqual(v.experience_comparison.assessments[1].status, 'unknown')
        self.assertEqual(v.experience_comparison.status, 'draft')
        self.assertFalse(saved.matches)
        edited = ManualVacancyService(self.repo).update_text(saved.case_id, saved.revision,
            v.vacancy_id, v.source_text + '\nPython')
        self.assertIsNone(edited.vacancies[0].experience_comparison)

    def test_local_quality_review_uses_no_external_calls_and_keeps_model_status(self):
        saved = self.compare()
        row = saved.vacancies[0].experience_comparison.assessments[0]
        row.explanation = 'Есть опыт, но часть необходимых сведений не указана.'
        saved = self.repo.save(saved, saved.revision, 'test-inconsistent-status')
        calls = self.client.calls
        checked = self.service.review(saved.case_id, saved.revision, saved.vacancies[0].vacancy_id)
        row = checked.vacancies[0].experience_comparison.assessments[0]
        self.assertEqual(self.client.calls, calls)
        self.assertEqual(row.status, 'full')
        self.assertTrue(row.quality_flags)
        self.assertIsNotNone(checked.vacancies[0].experience_comparison.quality_checked_at)
        decode_case(checked.to_dict())

    def test_no_consent_or_configuration_means_no_call(self):
        with self.assertRaises(ValueError):
            self.compare(consent=False)
        self.client.configured = False
        with self.assertRaises(UnderstandingError):
            self.compare()
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(self.repo.get(self.state.case_id).revision, self.state.revision)

    def test_fabricated_quotes_silence_as_absence_and_missing_rows_rejected(self):
        s = self.state; v = s.vacancies[0]; resume = s.intake.resume_text
        original = response(v, resume)
        cases = []
        invalid = deepcopy(original); invalid['assessments'][0]['resume_quotes'] = ['Invented experience']; cases.append(invalid)
        invalid = deepcopy(original); invalid['assessments'][0]['resume_quotes'] = []; cases.append(invalid)
        invalid = deepcopy(original); invalid['assessments'][1]['status'] = 'missing'; cases.append(invalid)
        invalid = deepcopy(original); invalid['assessments'].pop(); cases.append(invalid)
        invalid = deepcopy(original); invalid['assessments'][1]['claim_index'] = 0; cases.append(invalid)
        invalid = deepcopy(original); invalid['resume_sha256'] = 'other'; cases.append(invalid)
        for invalid in cases:
            with self.assertRaises(UnderstandingError):
                validate_comparison(invalid, v, resume)

    def test_input_hash_detects_changed_interpretation_even_when_source_same(self):
        s = self.state; v = s.vacancies[0]; old = response(v, s.intake.resume_text)
        v.understanding.claims[0].text = 'Other interpretation'
        with self.assertRaises(UnderstandingError):
            validate_comparison(old, v, s.intake.resume_text)

    def test_concurrent_edit_not_overwritten(self):
        def mutate():
            s = self.repo.get(self.state.case_id)
            ManualVacancyService(self.repo).update_text(s.case_id, s.revision, s.vacancies[0].vacancy_id,
                s.vacancies[0].source_text + '\nDocker')
        self.client.callback = mutate
        with self.assertRaises(RevisionConflict):
            self.compare()
        self.assertIsNone(self.repo.get(self.state.case_id).vacancies[0].experience_comparison)

    def test_http_action_requires_resume_consent_and_persists_result(self):
        import threading
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError
        from career_agent.web import make_server
        server = make_server(Path(self.folder.name) / 'cases.sqlite3', port=0, experience_client=self.client)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        try:
            with urlopen(base + '/api/session') as r:
                token = json.load(r)['token']
            headers = {'Content-Type': 'application/json', 'X-Local-Token': token}
            payload = {'case_id': self.state.case_id, 'revision': self.state.revision,
                'vacancy_id': self.state.vacancies[0].vacancy_id, 'consent_external_llm': True}
            def post():
                return urlopen(Request(base + '/api/vacancy/compare-experience',
                    data=json.dumps(payload).encode(), headers=headers))
            with self.assertRaises(HTTPError) as error:
                post()
            self.assertEqual(error.exception.code, 400)
            self.assertEqual(self.client.calls, 0)
            payload['consent_resume_matching'] = True
            with post() as r:
                self.assertEqual(r.status, 200)
            saved = self.repo.get(self.state.case_id)
            self.assertEqual(saved.vacancies[0].experience_comparison.assessments[0].status, 'full')
        finally:
            server.shutdown(); server.server_close(); thread.join()
