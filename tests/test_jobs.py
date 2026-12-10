import json
import threading
import unittest
from dataclasses import asdict
from types import SimpleNamespace
import test_experience_matching as fixtures
from career_agent.jobs import BackgroundJobs
from career_agent.repository import RevisionConflict
from career_agent.vacancy_understanding import VacancyUnderstandingService, UnderstandingError


class JobTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ExperienceMatchingTests()
        self.f.setUp()
        def analyze(v):
            return dict(vacancy_id=v.vacancy_id, source_sha256=fixtures.digest(v.source_text),
                        claims=[asdict(c) for c in v.understanding.claims], questions=[])
        self.analysis = VacancyUnderstandingService(self.f.repo, SimpleNamespace(configured=True, analyze=analyze))
        self.jobs = BackgroundJobs(self.f.repo, self.analysis, self.f.service)

    def tearDown(self):
        if self.jobs.thread:
            self.jobs.thread.join(3)
        self.f.tearDown()

    def start(self, **kwargs):
        s = self.f.repo.get(self.f.state.case_id)
        return self.jobs.start(s.case_id, s.revision, consent=True, **kwargs)

    def finish(self):
        self.jobs.thread.join(3)
        self.assertFalse(self.jobs.thread.is_alive())
        return self.jobs.latest(self.f.state.case_id)

    def test_persistent_completion_reuses_results_and_force_replaces(self):
        self.start()
        job = self.finish()
        self.assertEqual(job['status'], 'completed')
        self.assertEqual(job['completed'], 1)
        self.assertEqual(self.f.client.calls, 1)
        self.start(); self.finish()
        self.assertEqual(self.f.client.calls, 1)
        self.start(force=True)
        self.assertEqual(self.finish()['status'], 'completed')
        self.assertEqual(self.f.client.calls, 2)
        recovered = BackgroundJobs(self.f.repo, self.analysis, self.f.service)
        self.assertEqual(recovered.latest(self.f.state.case_id)['status'], 'completed')

    def test_failure_is_saved_without_retry_or_sensitive_exception(self):
        def fail():
            raise UnderstandingError('PRIVATE RESUME TEXT')
        self.f.client.callback = fail
        self.start()
        job = self.finish()
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(job['step'], 'compare')
        self.assertNotIn('PRIVATE', json.dumps(job))
        self.assertEqual(self.f.client.calls, 1)
        self.f.client.callback = None
        self.start()
        self.assertEqual(self.finish()['status'], 'completed')

    def test_stop_and_duplicate_start_during_external_call(self):
        entered, release = threading.Event(), threading.Event()
        self.f.client.callback = lambda: (entered.set(), release.wait(2))
        job = self.start()
        self.assertTrue(entered.wait(2))
        try:
            with self.assertRaises(RevisionConflict):
                self.start()
            self.jobs.stop(job['case_id'], job['job_id'])
        finally:
            release.set()
        self.assertEqual(self.finish()['status'], 'stopped')
        self.assertIsNotNone(self.f.repo.get(job['case_id']).vacancies[0].experience_comparison)

    def test_restart_marks_running_interrupted_without_external_call(self):
        self.start(); job = self.finish()
        job['status'] = 'running'; self.jobs.update(job)
        calls = self.f.client.calls
        recovered = BackgroundJobs(self.f.repo, self.analysis, self.f.service)
        self.assertEqual(recovered.latest(job['case_id'])['status'], 'interrupted')
        self.assertEqual(self.f.client.calls, calls)

    def test_edit_during_model_call_rejects_late_result(self):
        def edit():
            state = self.f.repo.get(self.f.state.case_id)
            state.goal.salary_min = 123456
            self.f.repo.save(state, state.revision, 'concurrent-user-edit')
        self.f.client.callback = edit
        self.start()
        job = self.finish()
        self.assertEqual(job['status'], 'failed')
        state = self.f.repo.get(self.f.state.case_id)
        self.assertEqual(state.goal.salary_min, 123456)
        self.assertIsNone(state.vacancies[0].experience_comparison)

    def test_deleted_case_and_job_are_not_resurrected_by_late_response(self):
        entered, release = threading.Event(), threading.Event()
        self.f.client.callback = lambda: (entered.set(), release.wait(2))
        job = self.start(); self.assertTrue(entered.wait(2))
        try:
            s = self.f.repo.get(job['case_id']);self.f.repo.delete(s.case_id, s.revision)
        finally:
            release.set()
        self.jobs.thread.join(3)
        self.assertIsNone(self.jobs.latest(job['case_id']))
        with self.assertRaises(KeyError):self.f.repo.get(job['case_id'])

