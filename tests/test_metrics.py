import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import test_experience_matching as fixtures
from career_agent.metrics import read_snapshot, dashboard_data, percentile
from career_agent.metrics_export import build_dashboard

NOW=datetime(2026,12,12,12,tzinfo=timezone.utc)


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExperienceMatchingTests();self.f.setUp()
        self.f.compare()
        self.counter=0

    def tearDown(self):self.f.tearDown()

    def job(self,status,start='2026-12-10T12:00:00+00:00',end='2026-12-10T12:00:10+00:00',**extra):
        self.counter+=1
        job=dict(job_id='job-'+str(self.counter),case_id=self.f.state.case_id,status=status,
            created_at=start,updated_at=end,total=1,completed=1 if status=='completed' else 0,
            step='compare',error_code='invalid_json',error='SECRET-RESUME-AND-EMAIL',
            current_vacancy='private-vacancy-id',steps=[dict(step='analyze',status='reused')])
        job.update(extra)
        with self.f.repo._connection() as db:
            db.execute('INSERT INTO jobs VALUES (?,?,?,?)',(job['job_id'],job['case_id'],status,json.dumps(job)))
        return job

    def snapshot(self):return read_snapshot(self.f.repo.path,include_synthetic=True,now=NOW)
    def metrics(self,snapshot=None):
        view=dashboard_data(snapshot or self.snapshot())
        return {m['id']:m for m in view['current']['metrics']},view

    def test_outcomes_exclude_user_stop_and_active_but_zero_is_observed(self):
        self.job('failed');self.job('stopped');self.job('running')
        metrics,view=self.metrics()
        self.assertEqual(metrics['failure_rate']['value'],100)
        self.assertEqual(metrics['failure_rate']['denominator'],1)
        self.assertEqual(metrics['success_rate']['value'],0)
        self.assertEqual(view['current']['cohort_size'],3)
        self.assertEqual(sum(g['count'] for g in view['current']['error_groups']),metrics['failure_rate']['numerator'])
        self.assertEqual(sum(j['status'] in ('failed','interrupted') for j in view['current']['journal']),metrics['failure_rate']['numerator'])

    def test_duration_quantiles_missing_values_and_stock_are_not_history(self):
        self.job('completed');self.job('failed',end='2026-12-10T12:00:30+00:00')
        self.job('interrupted',end='2026-12-11T12:00:00+00:00')
        metrics,view=self.metrics()
        self.assertEqual(metrics['duration_p50']['value'],20)
        self.assertEqual(metrics['duration_p95']['value'],29)
        self.assertEqual(metrics['duration_p50']['denominator'],2)
        self.assertEqual(metrics['assessment_coverage']['value'],100)
        self.assertEqual(metrics['uncertainty_rate']['value'],50)
        snapshot=self.snapshot()
        self.assertEqual(sum(v['items'] for v in snapshot['stock_sources']['vacancies']),snapshot['stock']['assessment_items'])
        self.assertEqual(sum(v['assessed'] for v in snapshot['stock_sources']['vacancies']),snapshot['stock']['assessed_vacancies'])
        self.assertFalse(any(m['group']=='stock' for m in view['previous']['metrics']))
        self.assertIsNone(percentile([],.5))

    def test_empty_denominators_and_previous_period(self):
        metrics,_=self.metrics()
        self.assertEqual(metrics['completed']['value'],0)
        self.assertIsNone(metrics['success_rate']['value'])
        self.assertIsNone(metrics['reuse_rate']['value'])
        self.job('completed',start='2026-11-01T12:00:00+00:00',end='2026-11-01T12:00:10+00:00')
        _,view=self.metrics()
        self.assertEqual(view['current']['cohort_size'],0)
        self.assertEqual(view['previous']['cohort_size'],1)

    def test_privacy_synthetic_filter_and_bad_data(self):
        self.job('failed',end='2026-12-09T12:00:00+00:00')
        self.job('failed',start='not-a-date')
        snapshot=self.snapshot()
        self.assertEqual(snapshot['quality']['invalid_jobs'],1)
        self.assertEqual(snapshot['quality']['missing_or_invalid_duration'],1)
        serialized=json.dumps(snapshot,ensure_ascii=False)
        for secret in ['SECRET','private-vacancy-id',self.f.state.case_id,self.f.state.intake.resume_text]:
            self.assertNotIn(secret,serialized)
        excluded=read_snapshot(self.f.repo.path,now=NOW)
        self.assertEqual(excluded['stock']['cases'],0)
        self.assertEqual(excluded['attempts'],[])

    def test_reuse_denominator_and_reproducibility(self):
        self.job('completed',steps=[dict(step='analyze',status='saved'),dict(step='compare',status='reused'),dict(step='compare',status='not_applicable')])
        snapshot=self.snapshot();metrics,view=self.metrics(snapshot)
        self.assertEqual(metrics['reuse_rate']['value'],50)
        restored=json.loads(json.dumps(snapshot))
        self.assertEqual(dashboard_data(restored),view)
        with self.assertRaises(ValueError):dashboard_data(snapshot,days=0)

    def test_export_is_portable_and_read_only(self):
        self.job('failed')
        before=self.f.repo.path.read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            bundle=build_dashboard(self.f.repo.path,folder,include_synthetic=True)
            saved=json.loads((Path(folder)/'metrics-data.json').read_text(encoding='utf-8'))
            self.assertEqual(dashboard_data(saved['snapshot']),saved['views']['30'])
            self.assertTrue((Path(folder)/'index.html').exists())
            doc=(Path(folder)/'business-metrics.html').read_text(encoding='utf-8')
            self.assertIn('Проверяемые значения текущего снимка',doc)
            self.assertNotIn('SECRET',json.dumps(saved))
        self.assertEqual(before,self.f.repo.path.read_bytes())
