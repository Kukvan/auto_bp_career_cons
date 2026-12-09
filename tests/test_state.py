import copy
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from career_agent.pipeline import build_demo_state, run_demo
from career_agent.repository import CaseRepository, EventConflict, RevisionConflict
from career_agent.state import (
    CaseState, Competency, Evidence, ReviewDecision, ReviewIssue, decode_case, migrate_case, utc_now,
)

ROOT = Path(__file__).resolve().parents[1]


class StateTests(unittest.TestCase):
    def test_roundtrip_and_strict_validation(self):
        state = CaseState('test')
        self.assertEqual(decode_case(state.to_dict()), state)
        for field, value in [('revision', True), ('revision', -1), ('stage', 7),
                             ('status', 'invented'), ('schema_version', 'future'),
                             ('consent', {'processing': 'true'}), ('created_at', 'yesterday')]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                decode_case({**state.to_dict(), field: value})
        with self.assertRaises(ValueError):
            decode_case({**state.to_dict(), 'surprise': 'discard me'})

    def test_evidence_and_uncertainty(self):
        state = CaseState('test', competencies=[Competency('docker')])
        self.assertFalse(decode_case(state.to_dict()).competencies[0].explicit_absence)
        state.competencies[0].explicit_absence = True
        with self.assertRaises(ValueError):
            state.to_dict()
        state.competencies[0].evidence = [Evidence('confirmation', 'candidate', 'No experience')]
        state.to_dict()
        for confidence in (-.1, 1.1, float('nan')):
            state.competencies[0].confidence = confidence
            with self.assertRaises(ValueError):
                state.to_dict()

    def test_human_decision_required(self):
        issue = ReviewIssue('i1', 'evidence', 'high', 'Missing proof', status='resolved')
        state = CaseState('test', issues=[issue])
        with self.assertRaises(ValueError):
            state.to_dict()
        issue.decision = ReviewDecision('expert-1', utc_now(), 'Examined project', ['competencies'], 'approved')
        self.assertEqual(decode_case(state.to_dict()).issues[0].decision.actor_id, 'expert-1')
        issue.status = 'open'
        state.status = 'completed'
        with self.assertRaises(ValueError):
            state.to_dict()

    def test_migration_lossless_repeatable_and_no_invented_consent(self):
        payload = json.loads((ROOT / 'examples/demo_case.json').read_text(encoding='utf-8'))
        legacy = build_demo_state(payload)
        original = copy.deepcopy(legacy)
        state = migrate_case(legacy)
        self.assertEqual(legacy, original)
        self.assertEqual(json.loads(state.legacy_snapshot_json), original)
        self.assertEqual(migrate_case(state.to_dict()), state)
        self.assertEqual(migrate_case(legacy), state)
        self.assertFalse(state.consent.processing)
        self.assertIsNone(state.goal.approved_at)
        statuses = {m.skill_id: m.status for m in state.matches}
        self.assertEqual(statuses['docker'], 'unknown')
        self.assertEqual(statuses['kubernetes'], 'missing')
        corrupted = state.to_dict()
        for match in corrupted['matches']:
            if match['skill_id'] == 'docker':
                match['status'] = 'missing'
        with self.assertRaises(ValueError):
            decode_case(corrupted)
        self.assertIsNone(state.vacancies[0].requirements[0].source_text)
        with self.assertRaises(ValueError):
            migrate_case({**legacy, 'schema_version': 'demo-99'})


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'cases.sqlite3'
        self.repo = CaseRepository(self.path)

    def test_restart_history_and_retry(self):
        initial = CaseState('test')
        saved = self.repo.save(initial, 0, 'create')
        self.assertEqual(initial.revision, 0)
        self.assertEqual(saved.revision, 1)
        updated = copy.deepcopy(saved)
        updated.status = 'analyzing'
        latest = self.repo.save(updated, 1, 'analyze')
        restarted = CaseRepository(self.path)
        self.assertEqual(restarted.get('test'), latest)
        self.assertEqual(restarted.get('test', 1), saved)
        self.assertEqual(restarted.save(initial, 0, 'create'), saved)
        self.assertEqual(restarted.get('test').revision, 2)
        with self.assertRaises(RevisionConflict):
            restarted.save(saved, 1, 'stale')
        with self.assertRaises(EventConflict):
            restarted.save(updated, 1, 'create')

    def test_two_writers_only_one_commits(self):
        state = self.repo.save(CaseState('test'), 0, 'create')

        def write(n):
            try:
                CaseRepository(self.path).save(state, 1, f'writer-{n}')
                return 'saved'
            except RevisionConflict:
                return 'conflict'

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(write, (1, 2)), ['saved', 'conflict'])
        self.assertEqual(len(self.repo.get('test').events), 2)

    def test_append_event_retry_and_immutable_history(self):
        state = self.repo.save(CaseState('test'), 0, 'create')
        result = self.repo.append_event('test', 1, 'audit')
        self.assertEqual(self.repo.append_event('test', 1, 'audit'), result)
        result.events.clear()
        with self.assertRaises(ValueError):
            self.repo.save(result, 2, 'erase')
        self.assertEqual(self.repo.get('test', 1), state)

    def test_failed_transaction_leaves_no_partial_revision(self):
        state = self.repo.save(CaseState('test'), 0, 'create')
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TRIGGER fail_write BEFORE INSERT ON operations "
                       "BEGIN SELECT RAISE(ABORT, 'injected failure'); END")
            db.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.save(state, 1, 'failure')
        self.assertEqual(self.repo.get('test'), state)
        with self.assertRaises(KeyError):
            self.repo.get('test', 2)

    def test_audit_metadata_does_not_copy_quotes(self):
        state = CaseState('test', competencies=[Competency('python', evidence=[
            Evidence('resume-ref', 'resume', 'PRIVATE RESUME TEXT')])])
        saved = self.repo.save(state, 0, 'create')
        self.assertNotIn('PRIVATE RESUME TEXT', json.dumps(saved.to_dict()['events']))

    def test_demo_persists_typed_state(self):
        state_path, report_path = run_demo(ROOT / 'examples/demo_case.json', Path(self.temp.name))
        state = decode_case(json.loads(state_path.read_text(encoding='utf-8')))
        self.assertEqual(self.repo.get(state.case_id), state)
        self.assertIn('OFFLINE DEMO', report_path.read_text(encoding='utf-8'))
