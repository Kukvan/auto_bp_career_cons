"""Run: python -m career_agent demo --input examples/demo_case.json --out demo-output"""
import argparse
import json
from pathlib import Path

from .pipeline import run_demo
from .intake import IntakeService, intake_summary, read_resume
from .repository import CaseRepository
from .state import CareerGoal


def main() -> None:
    parser = argparse.ArgumentParser(description="Career agent OFFLINE starter")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Run only deterministic local demo; no network/AI")
    demo.add_argument("--input", type=Path, default=Path("examples/demo_case.json"))
    demo.add_argument("--out", type=Path, default=Path("demo-output"))
    web = sub.add_parser('web', help='Local browser interface on 127.0.0.1')
    web.add_argument('--db', type=Path, default=Path('data/web/cases.sqlite3'))
    web.add_argument('--port', type=int, default=8765)
    metrics = sub.add_parser('metrics-export', help='Export anonymized monitoring dashboard; no external calls')
    metrics.add_argument('--db',type=Path,required=True)
    metrics.add_argument('--out',type=Path,required=True)
    metrics.add_argument('--include-synthetic',action='store_true')
    for name in ('intake', 'show-case', 'revise-goal', 'approve-goal'):
        command = sub.add_parser(name, help='Local synthetic candidate intake')
        command.add_argument('--db', type=Path, required=True)
        command.add_argument('--case-id', required=True)
        if name in ('intake', 'revise-goal'):
            command.add_argument('--resume', type=Path, required=name == 'intake')
            command.add_argument('--role', default='')
            command.add_argument('--seniority')
            command.add_argument('--location')
            command.add_argument('--constraint', action='append', default=[])
        if name == 'intake':
            command.add_argument('--consent-processing', action='store_true', required=True)
            mode = command.add_mutually_exclusive_group(required=True)
            mode.add_argument('--synthetic', action='store_true')
            mode.add_argument('--local-real', action='store_true', help='Explicit opt-in to local real-data storage (unencrypted)')
        if name in ('revise-goal', 'approve-goal'):
            command.add_argument('--revision', type=int, required=True)
        if name == 'approve-goal':
            command.add_argument('--confirm', action='store_true', required=True)
    args = parser.parse_args()
    if args.command == "demo":
        state_path, report_path = run_demo(args.input, args.out)
        print("OFFLINE DEMO (not a completed TO-BE agent)")
        print(f"State: {state_path}")
        print(f"Draft report: {report_path}")
    elif args.command == 'web':
        from .web import serve
        serve(args.db, args.port)
    elif args.command == 'metrics-export':
        from .metrics_export import build_dashboard
        try:
            build_dashboard(args.db,args.out,include_synthetic=args.include_synthetic)
            print('Anonymized dashboard exported to '+str(args.out))
        except (ValueError,OSError) as exc:
            parser.exit(2,'Metrics export failed: '+str(exc)+'\n')
    else:
        try:
            args.db.parent.mkdir(parents=True, exist_ok=True)
            repository = CaseRepository(args.db)
            service = IntakeService(repository)
            if args.command in ('intake', 'revise-goal'):
                goal = CareerGoal(role=args.role, seniority=args.seniority,
                                  location=args.location, constraints=args.constraint)
                resume = read_resume(args.resume) if args.resume else None
                if args.command == 'intake':
                    state = service.create(args.case_id, resume, goal,
                                           processing_consent=args.consent_processing, synthetic=args.synthetic,
                                           allow_local_real=args.local_real)
                else:
                    state = service.revise(args.case_id, args.revision, goal, resume)
            elif args.command == 'approve-goal':
                state = service.approve(args.case_id, args.revision, confirmed=args.confirm)
            else:
                state = repository.get(args.case_id)
            print(json.dumps(intake_summary(state), ensure_ascii=False, indent=2))
        except (ValueError, KeyError, OSError) as exc:
            parser.exit(2, f'Intake error: {exc}\n')


if __name__ == "__main__":
    main()
