import tempfile
import unittest
from pathlib import Path

from career_agent.intake import IntakeService, intake_summary, read_resume
from career_agent.repository import CaseRepository, RevisionConflict
from career_agent.state import CareerGoal, ReviewIssue, decode_case, CaseState


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.repo = CaseRepository(self.path / 'cases.sqlite3')
        self.service = IntakeService(self.repo)

    def create(self, goal=None, resume='SYNTHETIC RESUME'):
        return self.service.create('test', resume, goal or CareerGoal('Engineer', 'middle', 'remote'),
                                   processing_consent=True, synthetic=True)

    def test_consent_and_synthetic_gate_no_case_saved(self):
        for consent, synthetic in [(False, True), (True, False)]:
            with self.assertRaises(ValueError):
                self.service.create('test', 'resume', CareerGoal(),
                                    processing_consent=consent, synthetic=synthetic)
            with self.assertRaises(KeyError):
                self.repo.get('test')

    def test_missing_fields_and_completion(self):
        state = self.create(CareerGoal(), resume=' ')
        self.assertEqual(state.status, 'awaiting_input')
        self.assertEqual(state.intake.missing_fields,
                         ['resume_text', 'goal.role', 'goal.seniority', 'goal.location'])
        with self.assertRaises(ValueError):
            self.service.approve('test', state.revision, confirmed=True)
        revised = self.service.revise('test', state.revision, CareerGoal('Engineer', 'junior', 'remote'), 'synthetic')
        self.assertEqual(revised.status, 'awaiting_goal_approval')

    def test_approval_is_explicit_and_idempotent(self):
        state = self.create()
        self.assertIsNone(state.goal.approved_at)
        with self.assertRaises(ValueError):
            self.service.approve('test', state.revision, confirmed=False)
        approved = self.service.approve('test', state.revision, confirmed=True)
        self.assertEqual(self.service.approve('test', state.revision, confirmed=True), approved)
        self.assertTrue(intake_summary(approved)['ready_for_analysis'])
        self.assertFalse(intake_summary(approved)['analysis_started'])
        self.assertEqual(approved.stage, 1)

    def test_revised_goal_cannot_use_old_approval(self):
        state = self.create()
        approved = self.service.approve('test', state.revision, confirmed=True)
        revised = self.service.revise('test', approved.revision, CareerGoal('Analyst', 'junior', 'remote'))
        self.assertIsNone(revised.goal.approved_at)
        with self.assertRaises(RevisionConflict):
            self.service.approve('test', state.revision, confirmed=True)
        self.assertFalse(intake_summary(revised)['ready_for_analysis'])

    def test_review_blocks_approval(self):
        state = self.create()
        state.issues.append(ReviewIssue('goal-conflict', 'goal_conflict', 'high', 'Needs clarification'))
        state = self.repo.save(state, state.revision, 'review-added')
        with self.assertRaises(ValueError):
            self.service.approve('test', state.revision, confirmed=True)

    def test_resume_adapters_and_limit(self):
        file = self.path / 'resume.txt'
        file.write_text('synthetic', encoding='utf-8-sig')
        self.assertEqual(read_resume(file), 'synthetic')
        with self.assertRaises(ValueError):
            read_resume(self.path / 'resume.pdf')
        file.write_bytes(b'a' * 1_000_001)
        with self.assertRaises(ValueError):
            read_resume(file)

    def test_restart_evidence_and_private_summary(self):
        state = self.create()
        loaded = CaseRepository(self.path / 'cases.sqlite3').get('test')
        self.assertEqual(state, loaded)
        self.assertEqual(loaded.intake.goal_input_method, 'manual')
        self.assertIn('role: Engineer', [e.quote_or_span for e in loaded.intake.goal_evidence])
        self.assertNotIn('SYNTHETIC RESUME', str(intake_summary(loaded)))
        self.assertFalse(loaded.consent.external_calls)
        self.assertFalse(loaded.consent.delivery)

    def test_legacy_schema_without_intake_loads(self):
        data = CaseState('old').to_dict()
        del data['intake']
        self.assertIsNone(decode_case(data).intake)

    def test_real_data_requires_opt_in_and_is_not_synthetic(self):
        state = self.service.create('real-test', 'Test text, no actual PII', CareerGoal(),
            processing_consent=True, synthetic=False, allow_local_real=True)
        self.assertEqual(state.mode, 'local')
        self.assertEqual(state.intake.source_id, 'local-resume')
        self.assertFalse(state.consent.external_calls)
        self.assertFalse(state.consent.delivery)
        self.assertIsNone(state.goal.approved_at)
        with self.assertRaises(ValueError):
            self.service.create('ambiguous', 'text', CareerGoal(), processing_consent=True,
                                synthetic=True, allow_local_real=True)

    def test_docx_preserves_paragraphs_and_table_text(self):
        import zipfile
        file = self.path / 'resume.docx'
        xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:p><w:r><w:t>Python</w:t><w:tab/><w:t>project</w:t></w:r></w:p>'
               '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Table skill</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
               '</w:body></w:document>')
        with zipfile.ZipFile(file, 'w') as archive:
            archive.writestr('word/document.xml', xml)
        self.assertEqual(read_resume(file), 'Python\tproject\nTable skill')
        normalized = self.path / 'normalized.txt'
        normalized.write_text(read_resume(file), encoding='utf-8', newline='\n')
        self.assertEqual(read_resume(normalized), read_resume(file))
        file.write_bytes(b'not a zip')
        with self.assertRaises(ValueError):
            read_resume(file)

    def test_docx_rejects_empty_and_entities(self):
        import zipfile
        file = self.path / 'resume.docx'
        for xml in ('<document/>', '<!DOCTYPE document><document/>'):
            with zipfile.ZipFile(file, 'w') as archive:
                archive.writestr('word/document.xml', xml)
            with self.assertRaises(ValueError):
                read_resume(file)
