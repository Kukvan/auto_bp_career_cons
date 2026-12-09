"""Explicitly authorized local import check; never uses external providers."""
import argparse
import hashlib
import json
from pathlib import Path

from career_agent.intake import IntakeService, intake_summary, read_resume
from career_agent.repository import CaseRepository
from career_agent.state import CareerGoal


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--consent-processing', action='store_true', required=True)
    args = parser.parse_args()
    source_hash = hashlib.sha256(args.input.read_bytes()).hexdigest()
    text = read_resume(args.input)
    args.out.mkdir(parents=True, exist_ok=False)
    text_path = args.out / 'resume.txt'
    text_path.write_text(text, encoding='utf-8', newline='\n')
    repository = CaseRepository(args.out / 'cases.sqlite3')
    state = IntakeService(repository).create('SYNTHETIC-LOCAL-001', text, CareerGoal(),
        processing_consent=args.consent_processing, synthetic=False, allow_local_real=True)
    loaded = CaseRepository(args.out / 'cases.sqlite3').get(state.case_id)
    checks = {
        'source_unchanged': hashlib.sha256(args.input.read_bytes()).hexdigest() == source_hash,
        'text_roundtrip': read_resume(text_path) == text,
        'database_roundtrip': loaded == state,
        'real_data_mode': loaded.mode == 'local',
        'external_calls_disabled': not loaded.consent.external_calls,
        'delivery_disabled': not loaded.consent.delivery,
        'goal_not_auto_approved': loaded.goal.approved_at is None,
    }
    result = {'source_sha256': source_hash, 'characters': len(text),
              'paragraphs': len(text.splitlines()), 'checks': checks,
              'intake': intake_summary(loaded),
              'limitations': ['DOCX body and tables only; no OCR, headers or footers.',
                              'Import/intake test only; no automated skill extraction or market analysis.']}
    (args.out / 'test_result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
