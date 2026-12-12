"""Reproducible process metrics from a read-only SQLite snapshot. No PII export."""
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

from .jobs import ERRORS
from .ranking import rank_vacancies
from .feedback import feedback_rows
from .state import decode_case

SCHEMA_VERSION = 'process-metrics-1'
TERMINAL = {'completed', 'failed', 'stopped', 'interrupted'}
STATUSES = TERMINAL | {'running', 'stopping'}


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except ValueError:
        return None


def percentile(values, fraction):
    """Linear interpolation: position=(n-1)*fraction, identical for every run."""
    if not values:
        return None
    values = sorted(values)
    position = (len(values)-1)*fraction
    lo, hi = math.floor(position), math.ceil(position)
    return round(values[lo] + (values[hi]-values[lo])*(position-lo), 3)


def _ref(prefix, value):
    return prefix + sha256(str(value).encode()).hexdigest()[:10]


def read_snapshot(db_path, *, include_synthetic=False, now=None):
    path = Path(db_path).resolve()
    if not path.is_file():
        raise FileNotFoundError('Metrics database does not exist')
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('Timezone is required')
    now = now.astimezone(timezone.utc)
    quality = Counter()
    cases, jobs = {}, []
    # One transaction prevents jobs and case states being read from different moments.
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        for case_id, raw in db.execute('SELECT case_id,state FROM cases ORDER BY case_id'):
            try:
                state = decode_case(json.loads(raw))
                if state.case_id != case_id:
                    raise ValueError('Mismatched case')
            except (ValueError, TypeError, KeyError, json.JSONDecodeError):
                quality['invalid_cases'] += 1
                continue
            if state.mode == 'offline_demo' and not include_synthetic:
                quality['synthetic_cases_excluded'] += 1
                continue
            cases[case_id] = state
        has_jobs = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone()
        if not has_jobs:
            quality['missing_jobs_table'] += 1
        for job_id, case_id, status, raw in db.execute('SELECT job_id,case_id,status,payload FROM jobs ORDER BY rowid') if has_jobs else []:
            if case_id not in cases:
                quality['jobs_outside_selected_cases'] += 1
                continue
            try:
                job = json.loads(raw)
                started = timestamp(job.get('created_at'))
                ended = timestamp(job.get('updated_at'))
                total, completed = job['total'], job['completed']
                if (job['job_id'] != job_id or job['case_id'] != case_id or job['status'] != status
                        or status not in STATUSES or not started or started > now
                        or type(total) is not int or type(completed) is not int
                        or not 1 <= total <= 50 or not 0 <= completed <= total):
                    raise ValueError('Invalid job')
            except (ValueError, TypeError, KeyError, AttributeError):
                quality['invalid_jobs'] += 1
                continue
            duration = None
            if status in TERMINAL and status != 'interrupted':
                if ended and started <= ended <= now:
                    duration = round((ended-started).total_seconds(), 3)
                else:
                    quality['missing_or_invalid_duration'] += 1
            steps = []
            if not isinstance(job.get('steps', []),list):
                quality['invalid_steps'] += 1
            for step in job.get('steps', []) if isinstance(job.get('steps', []), list) else []:
                if (isinstance(step, dict) and step.get('step') in ('analyze', 'compare')
                        and step.get('status') in ('saved', 'reused', 'not_applicable')):
                    steps.append({'step': step['step'], 'status': step['status']})
                else:
                    quality['invalid_steps'] += 1
            code = job.get('error_code')
            code = code if isinstance(code,str) and code in ERRORS else 'interrupted' if status == 'interrupted' else 'unknown'
            jobs.append(dict(job_ref=_ref('J-', job_id), case_ref=_ref('C-', case_id),
                status=status, started_at=started.isoformat(), ended_at=ended.isoformat() if ended else None,
                duration_s=duration, total=total, completed=completed, steps=steps,
                error_code=code if status in ('failed', 'interrupted') else None,
                step=job.get('step') if job.get('step') in ('analyze', 'compare') else None,
                vacancy_ref=_ref('V-', job['current_vacancy']) if job.get('current_vacancy') else None,
                retry_of=_ref('J-', job['retry_of']) if job.get('retry_of') else None))
    stock = Counter(cases=len(cases), full_vacancies=0, analyzed_vacancies=0,
                    assessed_vacancies=0, assessment_items=0, unknown_items=0,
                    review_items=0, open_feedback=0)
    stock_sources = {'cases':[], 'vacancies':[]}
    for state in cases.values():
        full = [v for v in state.vacancies if v.import_method != 'hh_rss']
        stock['full_vacancies'] += len(full)
        stock['analyzed_vacancies'] += sum(v.understanding is not None for v in full)
        ranking = rank_vacancies(state)
        by_id = {row['vacancy_id']:row for row in ranking}
        for vacancy in full:
            row = by_id[vacancy.vacancy_id]
            assessed = row['score'] is not None
            stock_sources['vacancies'].append(dict(case_ref=_ref('C-',state.case_id),
                vacancy_ref=_ref('V-',vacancy.vacancy_id),analyzed=vacancy.understanding is not None,
                assessed=assessed,items=row['total'] if assessed else 0,
                unknown=row['unknown'] if assessed else 0,review=row['review'] if assessed else 0))
        for row in ranking:
            if row['score'] is not None:
                stock['assessed_vacancies'] += 1
                stock['assessment_items'] += row['total']
                stock['unknown_items'] += row['unknown']
                stock['review_items'] += row['review']
        open_feedback = len(feedback_rows(state))
        stock['open_feedback'] += open_feedback
        stock_sources['cases'].append(dict(case_ref=_ref('C-',state.case_id),open_feedback=open_feedback))
    return dict(schema_version=SCHEMA_VERSION, generated_at=now.isoformat(),
                source='local_sqlite_anonymized', synthetic_included=include_synthetic,
                quality=dict(quality), stock=dict(stock), stock_sources=stock_sources, attempts=jobs)


def _metric(key, title, value, unit, numerator=None, denominator=None, direction='neutral', group='flow'):
    return dict(id=key, title=title, value=value, unit=unit, numerator=numerator,
                denominator=denominator, direction=direction, group=group,
                target={'success_rate':95,'failure_rate':5,'analysis_coverage':90,
                        'assessment_coverage':90,'uncertainty_rate':20,'open_feedback':0}.get(key))


def summarize(snapshot, start, end):
    start, end = timestamp(start), timestamp(end)
    generated = timestamp(snapshot.get('generated_at'))
    if not start or not end or start >= end or not generated or end > generated:
        raise ValueError('Use an aware, nonempty interval ending no later than snapshot time')
    cohort = [j for j in snapshot['attempts'] if start <= timestamp(j['started_at']) < end]
    counts = Counter(j['status'] for j in cohort)
    # Stopped jobs are user cancellation, not model failure. Active jobs are not outcomes.
    outcomes = counts['completed']+counts['failed']+counts['interrupted']
    errors = counts['failed']+counts['interrupted']
    durations = [j['duration_s'] for j in cohort if j['duration_s'] is not None]
    steps = Counter(s['status'] for j in cohort for s in j['steps'])
    reusable = steps['saved']+steps['reused']
    pct = lambda n,d: round(100*n/d, 2) if d else None
    metrics = [
        _metric('completed', 'Успешные пакетные задания', counts['completed'], 'заданий', direction='up'),
        _metric('success_rate', 'Доля успешных исходов', pct(counts['completed'], outcomes), '%', counts['completed'], outcomes, 'up'),
        _metric('failure_rate', 'Доля неуспешных исходов', pct(errors, outcomes), '%', errors, outcomes, 'down'),
        _metric('duration_p50', 'Время до завершения попытки · p50', percentile(durations, .5), 'с', denominator=len(durations), direction='down'),
        _metric('duration_p95', 'Время до завершения попытки · p95', percentile(durations, .95), 'с', denominator=len(durations), direction='down'),
        _metric('reuse_rate', 'Повторное использование шагов', pct(steps['reused'], reusable), '%', steps['reused'], reusable, 'up')]
    stock = snapshot['stock']
    metrics += [
        _metric('analysis_coverage', 'Полнота AI-разбора вакансий', pct(stock['analyzed_vacancies'],stock['full_vacancies']), '%', stock['analyzed_vacancies'],stock['full_vacancies'],'up','stock'),
        _metric('assessment_coverage', 'Полнота сопоставления опыта', pct(stock['assessed_vacancies'],stock['full_vacancies']), '%', stock['assessed_vacancies'],stock['full_vacancies'],'up','stock'),
        _metric('uncertainty_rate', 'Неизвестные и спорные оценки', pct(stock['unknown_items']+stock['review_items'],stock['assessment_items']), '%', stock['unknown_items']+stock['review_items'],stock['assessment_items'],'down','stock'),
        _metric('open_feedback', 'Актуальные замечания кандидатов', stock['open_feedback'], 'замечаний', direction='down',group='stock')]
    daily = {}
    for j in cohort:
        day = j['started_at'][:10]
        daily.setdefault(day, Counter())[j['status']] += 1
    error_groups = Counter((j['error_code'],j['step'] or 'unknown') for j in cohort if j['status'] in ('failed','interrupted'))
    return dict(period=dict(start=start.isoformat(),end=end.isoformat(),timezone='UTC'),
        cohort_size=len(cohort), outcomes=outcomes, counts=dict(counts), metrics=metrics,
        daily=[dict(day=day,counts=dict(values)) for day,values in sorted(daily.items())],
        error_groups=[dict(code=key[0],step=key[1],count=count) for key,count in error_groups.most_common()],
        journal=sorted(cohort,key=lambda j:j['started_at'],reverse=True))


def dashboard_data(snapshot, *, days=30):
    if type(days) is not int or not 1 <= days <= 90:
        raise ValueError('days must be between 1 and 90')
    end = timestamp(snapshot['generated_at'])
    start = end-timedelta(days=days)
    current = summarize(snapshot,start.isoformat(),end.isoformat())
    previous = summarize(snapshot,(start-timedelta(days=days)).isoformat(),start.isoformat())
    # Stock is a current state, not a reconstruction of past states.
    previous['metrics'] = [m for m in previous['metrics'] if m['group']=='flow']
    return dict(schema_version=SCHEMA_VERSION, generated_at=snapshot['generated_at'],
                source=snapshot['source'], synthetic_included=snapshot['synthetic_included'],
                quality=snapshot['quality'], stock=snapshot['stock'], current=current,previous=previous)


def export_snapshot(db_path, output, *, include_synthetic=False):
    data = read_snapshot(db_path, include_synthetic=include_synthetic)
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    Path(output).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return data
