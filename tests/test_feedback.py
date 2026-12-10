import unittest
import test_experience_matching as fixtures
from career_agent.feedback import FeedbackService, feedback_rows
from career_agent.ranking import rank_vacancies
from career_agent.repository import RevisionConflict
from career_agent.state import decode_case


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ExperienceMatchingTests();self.f.setUp()
        self.state = self.f.compare()
        self.service = FeedbackService(self.f.repo)

    def tearDown(self):
        self.f.tearDown()

    def submit(self, index=0, comment='Оценка не учитывает ограничения моего опыта.'):
        s = self.state
        return self.service.submit(s.case_id, s.revision, s.vacancies[0].vacancy_id, index, comment)

    def test_dispute_changes_rank_without_changing_original_assessment(self):
        before = rank_vacancies(self.state)[0]['score']
        saved = self.submit()
        self.assertLess(rank_vacancies(saved)[0]['score'], before)
        self.assertEqual(saved.vacancies[0].experience_comparison.assessments[0].status, 'full')
        self.assertEqual(rank_vacancies(saved)[0]['review'], 1)
        loaded = self.f.repo.get(saved.case_id)
        self.assertEqual(len(feedback_rows(loaded)), 1)
        self.assertEqual(loaded.events[-1].kind, 'review_recorded')
        self.assertEqual(loaded.issues[-1].provenance[0].source_type, 'candidate_input')
        decode_case(loaded.to_dict())

    def test_withdraw_preserves_history_and_no_skill_is_invented(self):
        saved = self.submit(index=1, comment='У меня есть опыт Kubernetes, хочу уточнить.')
        row = saved.vacancies[0].experience_comparison.assessments[1]
        self.assertEqual(row.status, 'unknown')
        issue = saved.issues[-1]
        saved = self.service.withdraw(saved.case_id, saved.revision, issue.issue_id)
        self.assertEqual(feedback_rows(saved), [])
        self.assertEqual(saved.issues[-1].status, 'resolved')
        self.assertEqual(saved.issues[-1].decision.outcome, 'needs_evidence')
        self.assertEqual(saved.vacancies[0].experience_comparison.assessments[1].status, 'unknown')

    def test_revision_invalid_claim_duplicate_and_empty_feedback_rejected(self):
        for index, text in [(99, 'Проверьте опыт'), (True, 'Проверьте опыт'), (0, ''), (0, 'x'*4001)]:
            with self.assertRaises(ValueError):self.submit(index, text)
        saved = self.submit()
        with self.assertRaises(RevisionConflict):self.submit()
        with self.assertRaises(ValueError):
            self.service.submit(saved.case_id, saved.revision, saved.vacancies[0].vacancy_id, 0, 'Ещё замечание')

    def test_new_assessment_does_not_inherit_old_objection(self):
        saved = self.submit()
        saved.vacancies[0].experience_comparison.assessments[0].explanation = 'Новая оценка опыта.'
        self.assertEqual(feedback_rows(saved), [])
        self.assertEqual(len(saved.issues), 1)

    def test_http_feedback_updates_case_and_rank_then_withdraws(self):
        import http.client
        import json
        import threading
        from career_agent.web import make_server
        server = make_server(self.f.repo.path, 0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(method,path,body=None,token=''):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
            conn.request(method,path,body=json.dumps(body) if body else None,
                headers={'Content-Type':'application/json','X-Local-Token':token})
            response=conn.getresponse();data=json.loads(response.read());status=response.status;conn.close()
            return status,data
        try:
            _,session=request('GET','/api/session');token=session['token']
            s=self.state
            body=dict(case_id=s.case_id,revision=s.revision,vacancy_id=s.vacancies[0].vacancy_id,claim_index=0,comment='Не согласен с полнотой подтверждения.')
            status,_=request('POST','/api/feedback/submit',body,token)
            self.assertEqual(status,200)
            self.assertEqual(request('POST','/api/feedback/submit',body,token)[0],409)
            _,loaded=request('GET','/api/case?id='+s.case_id,token=token)
            self.assertEqual(loaded['vacancy_ranking'][0]['review'],1)
            issue=loaded['assessment_feedback'][0]
            status,_=request('POST','/api/feedback/withdraw',dict(case_id=s.case_id,
                revision=loaded['revision'],issue_id=issue['issue_id']),token)
            self.assertEqual(status,200)
            _,loaded=request('GET','/api/case?id='+s.case_id,token=token)
            self.assertEqual(loaded['assessment_feedback'],[])
        finally:
            server.shutdown();server.server_close();thread.join()

