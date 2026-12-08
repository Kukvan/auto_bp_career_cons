"""Obtain HH application token once, save locally, never print its value."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from career_agent.hh import HHError, obtain_application_token


def main():
    parser = argparse.ArgumentParser(description='Obtain HH application token and store it in local .env')
    parser.add_argument('--env-file',type=Path,default=ROOT/'.env')
    parser.add_argument('--replace',action='store_true',help='Explicitly request a replacement token')
    args = parser.parse_args()
    try:
        obtain_application_token(args.env_file,replace=args.replace)
    except HHError as exc:
        print(str(exc),file=sys.stderr)
        return 1
    print('HH_ACCESS_TOKEN saved to local .env. Restart the web server. Token value is not displayed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
