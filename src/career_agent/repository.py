"""Local SQLite snapshots with atomic audit history and compare-and-swap writes.

Database contains sensitive case data. Use a protected local directory; SQLite
does not provide encryption or multi-user authorization in this implementation.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .state import AuditEvent, CaseState, decode_case, utc_now


class RevisionConflict(ValueError):
    pass


class EventConflict(ValueError):
    pass


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class CaseRepository:
    def __init__(self, path: Path):
        self.path = Path(path)
        with self._connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS cases (
                    case_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions (
                    case_id TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL,
                    PRIMARY KEY (case_id, revision));
                CREATE TABLE IF NOT EXISTS operations (
                    case_id TEXT NOT NULL, event_id TEXT NOT NULL,
                    request TEXT NOT NULL, revision INTEGER NOT NULL,
                    PRIMARY KEY (case_id, event_id));
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, status TEXT NOT NULL,
                    payload TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS single_active_job ON jobs((1))
                    WHERE status IN ('running','stopping');
            ''')

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute('PRAGMA synchronous=FULL')
            with db:
                yield db
        finally:
            db.close()

    def get(self, case_id: str, revision: int | None = None) -> CaseState:
        with self._connection() as db:
            if revision is None:
                row = db.execute('SELECT state FROM cases WHERE case_id=?', (case_id,)).fetchone()
            else:
                row = db.execute('SELECT state FROM revisions WHERE case_id=? AND revision=?',
                                 (case_id, revision)).fetchone()
        if row is None:
            raise KeyError(case_id)
        return decode_case(json.loads(row[0]))

    def save(self, state: CaseState, expected_revision: int, event_id: str,
             kind: str = 'case_saved') -> CaseState:
        """Return committed copy. Retry identical request+event_id for idempotency.

        expected_revision=0 creates a case (including an imported legacy state).
        Revision numbers thereafter are owned by this repository.
        """
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError('Invalid expected_revision')
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError('Missing event_id')
        data = state.to_dict()
        request = _json({'state': data, 'expected_revision': expected_revision, 'kind': kind})
        with self._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            previous = db.execute('SELECT request, revision FROM operations WHERE case_id=? AND event_id=?',
                                  (state.case_id, event_id)).fetchone()
            if previous:
                if previous[0] != request:
                    raise EventConflict('Event ID already used for a different request')
                row = db.execute('SELECT state FROM revisions WHERE case_id=? AND revision=?',
                                 (state.case_id, previous[1])).fetchone()
                return decode_case(json.loads(row[0]))
            current = db.execute('SELECT revision, state FROM cases WHERE case_id=?', (state.case_id,)).fetchone()
            if (current[0] if current else 0) != expected_revision:
                raise RevisionConflict('Case changed since read')
            if current:
                old = decode_case(json.loads(current[1]))
                if state.revision != expected_revision:
                    raise RevisionConflict('State revision does not match expected_revision')
                if state.created_at != old.created_at or state.events != old.events:
                    raise ValueError('Creation timestamp and audit history are immutable')
            if any(e.event_id == event_id for e in state.events):
                raise EventConflict('Event ID conflicts with existing history')
            saved = decode_case(data)
            saved.revision = max(expected_revision, state.revision) + 1
            saved.updated_at = utc_now()
            saved.events.append(AuditEvent(event_id, kind, saved.updated_at, saved.revision))
            encoded = _json(saved.to_dict())
            db.execute('INSERT INTO revisions VALUES (?, ?, ?)', (saved.case_id, saved.revision, encoded))
            db.execute('INSERT INTO cases VALUES (?, ?, ?) ON CONFLICT(case_id) DO UPDATE '
                       'SET revision=excluded.revision, state=excluded.state',
                       (saved.case_id, saved.revision, encoded))
            db.execute('INSERT INTO operations VALUES (?, ?, ?, ?)',
                       (saved.case_id, event_id, request, saved.revision))
        return saved

    def delete(self, case_id: str, expected_revision: int):
        """Delete the case and all local snapshots atomically, guarding stale requests."""
        with self._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT revision FROM cases WHERE case_id=?', (case_id,)).fetchone()
            if row is None:
                raise KeyError(case_id)
            if row[0] != expected_revision:
                raise RevisionConflict('Case changed since read')
            for table in ('jobs', 'operations', 'revisions', 'cases'):
                db.execute(f'DELETE FROM {table} WHERE case_id=?', (case_id,))

    def append_event(self, case_id: str, expected_revision: int, event_id: str,
                     kind: str = 'case_saved') -> CaseState:
        # Read the expected snapshot so a retry remains identical after later writes.
        return self.save(self.get(case_id, expected_revision), expected_revision, event_id, kind)

    def list_issues(self, case_id: str):
        return self.get(case_id).issues

    def list_cases(self) -> list[CaseState]:
        with self._connection() as db:
            rows = db.execute('SELECT state FROM cases ORDER BY case_id').fetchall()
        return [decode_case(json.loads(row[0])) for row in rows]
