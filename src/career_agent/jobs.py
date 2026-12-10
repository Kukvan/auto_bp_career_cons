"""Persistent single-worker jobs; no automatic replay of external calls."""
import json
import threading
from uuid import uuid4
from .repository import RevisionConflict
from .state import utc_now
from .experience_matching import validate_saved_comparison
from .vacancy_understanding import UnderstandingError

ACTIVE = ('running', 'stopping')
ERRORS = {
    'workflow_error': 'n8n завершил workflow с ошибкой. Откройте execution и проверьте красный узел.',
    'webhook_not_found': 'Webhook не найден. Проверьте публикацию workflow и production URL.',
    'access_denied': 'n8n отклонил доступ. Проверьте авторизацию webhook.',
    'rate_limit': 'Достигнут лимит запросов. Повторите вручную позднее.',
    'http_error': 'n8n вернул ошибку HTTP. Проверьте журнал workflow.',
    'timeout': 'Нет ответа за 120 секунд. Workflow может ещё выполняться: проверьте n8n перед повтором.',
    'connection_error': 'Соединение с n8n потеряно. Проверьте доступность и execution перед повтором.',
    'invalid_json': 'Получен некорректный JSON. Проверьте ответ модели и узел ответа n8n.',
    'invalid_response': 'Ответ не прошёл проверку структуры, полноты или цитат. Проверьте workflow.',
    'case_changed': 'Кейс изменён; обновите данные перед продолжением.',
    'internal_error': 'Шаг не завершён из-за внутренней ошибки. Проверьте сервер.'}


class BackgroundJobs:
    def __init__(self, repo, analysis, comparison):
        self.repo, self.analysis, self.comparison = repo, analysis, comparison
        self.lock = threading.Lock()
        self.thread = None
        # A previous process may have died after sending a request. Never replay it silently.
        with repo._connection() as db:
            for job_id, payload in db.execute("SELECT job_id,payload FROM jobs WHERE status IN ('running','stopping')").fetchall():
                job = json.loads(payload)
                job.update(status='interrupted', error='Сервер перезапущен во время задания. Проверьте execution n8n перед новым запуском.', updated_at=utc_now())
                db.execute('UPDATE jobs SET status=?,payload=? WHERE job_id=?', ('interrupted', json.dumps(job, ensure_ascii=False), job_id))

    def latest(self, case_id):
        with self.repo._connection() as db:
            row = db.execute('SELECT payload FROM jobs WHERE case_id=? ORDER BY rowid DESC LIMIT 1', (case_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def update(self, job):
        job['updated_at'] = utc_now()
        with self.repo._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute('SELECT status FROM jobs WHERE job_id=?', (job['job_id'],)).fetchone()
            if current and current[0] == 'stopping' and job['status'] == 'running':
                job['status'] = 'stopping'
            return bool(db.execute('UPDATE jobs SET status=?,payload=? WHERE job_id=?',
                (job['status'], json.dumps(job, ensure_ascii=False), job['job_id'])).rowcount)

    def start(self, case_id, revision, *, consent, force=False, retry_job_id=None):
        if consent is not True:
            raise ValueError('Подтвердите внешнюю обработку резюме и вакансий.')
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise RevisionConflict('Другое задание ещё выполняется.')
            s = self.repo.get(case_id)
            if s.revision != revision:
                raise RevisionConflict('Кейс изменился. Обновите страницу.')
            if not s.goal.approved_at or not s.consent.processing or not s.resume_analysis or s.stage not in (1, 2, 3):
                raise ValueError('Подтвердите цель и выполните анализ резюме.')
            if not self.analysis.client.configured or not self.comparison.client.configured:
                raise ValueError('AI-анализ не настроен.')
            ids = [v.vacancy_id for v in s.vacancies if v.import_method != 'hh_rss']
            steps = ['analyze', 'compare']
            attempt = 1
            if retry_job_id is not None:
                previous = self.latest(case_id)
                if (not previous or previous['job_id'] != retry_job_id or previous['status'] != 'failed'
                        or previous.get('step') not in steps or previous.get('current_vacancy') not in ids):
                    raise ValueError('Нет подходящего неудачного шага для повтора.')
                attempt = previous.get('attempt', 1) + 1
                if attempt > 3:
                    raise ValueError('Достигнут предел: три попытки. Исправьте причину ошибки перед новым подбором.')
                ids = [previous['current_vacancy']]
                steps = ['compare'] if previous['step'] == 'compare' else steps
                force = True
            if not 0 < len(ids) <= 50:
                raise ValueError('Требуется от 1 до 50 полных описаний вакансий.')
            job = dict(job_id=uuid4().hex, case_id=case_id, status='running', revision=revision,
                vacancy_ids=ids, completed=0, total=len(ids), current_vacancy=None, step=None,
                steps=[], planned_steps=steps, attempt=attempt, retry_of=retry_job_id,
                force=force, consent=True, error=None, error_code=None, created_at=utc_now(), updated_at=utc_now())
            with self.repo._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','stopping')").fetchone():
                    raise RevisionConflict('Другое задание ещё выполняется.')
                db.execute('INSERT INTO jobs VALUES (?,?,?,?)', (job['job_id'], case_id, 'running', json.dumps(job, ensure_ascii=False)))
            self.thread = threading.Thread(target=self.run, args=(job,), daemon=True)
            self.thread.start()
            return dict(job)

    def stop(self, case_id, job_id):
        with self.repo._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT payload,status FROM jobs WHERE case_id=? AND job_id=?', (case_id, job_id)).fetchone()
            if not row:
                raise KeyError(job_id)
            job = json.loads(row[0])
            if row[1] in ACTIVE:
                job.update(status='stopping', updated_at=utc_now())
                db.execute('UPDATE jobs SET status=?,payload=? WHERE job_id=?', ('stopping', json.dumps(job, ensure_ascii=False), job_id))
        return job

    def stopping(self, job):
        with self.repo._connection() as db:
            row = db.execute('SELECT status FROM jobs WHERE job_id=?', (job['job_id'],)).fetchone()
        return not row or row[0] == 'stopping'

    def run(self, job):
        try:
            for vacancy_id in job['vacancy_ids']:
                if self.stopping(job):
                    job['status'] = 'stopped'
                    self.update(job)
                    return
                job['current_vacancy'] = vacancy_id
                for step in job.get('planned_steps', ['analyze', 'compare']):
                    job['step'] = step
                    if self.stopping(job):
                        job['status'] = 'stopped'
                        self.update(job)
                        return
                    state = self.repo.get(job['case_id'])
                    if state.revision != job['revision']:
                        raise RevisionConflict('Данные кейса изменились во время задания. Обработка остановлена.')
                    v = next((v for v in state.vacancies if v.vacancy_id == vacancy_id), None)
                    if v is None:
                        raise ValueError('Вакансия удалена.')
                    needed = job['force'] or not (v.understanding if step == 'analyze' else v.experience_comparison)
                    if step == 'compare':
                        if not v.understanding or not any(c.kind in ('task', 'requirement') for c in v.understanding.claims):
                            job['steps'].append(dict(vacancy_id=vacancy_id, step=step, status='not_applicable'))
                            continue
                        if not needed:
                            try:
                                validate_saved_comparison(v, state.intake.resume_text)
                            except ValueError:
                                needed = True
                    job['step'] = step
                    if not self.update(job):
                        return
                    if self.stopping(job):
                        job['status'] = 'stopped'
                        self.update(job)
                        return
                    if needed:
                        service = self.analysis if step == 'analyze' else self.comparison
                        saved = (service.analyze if step == 'analyze' else service.compare)(state.case_id, state.revision, vacancy_id, consent=True)
                        job['revision'] = saved.revision
                    job['steps'].append(dict(vacancy_id=vacancy_id, step=step, status='saved' if needed else 'reused'))
                    # Preserve a stop requested while the external request was running.
                    if self.stopping(job):
                        job['status'] = 'stopped'
                        self.update(job)
                        return
                    if not self.update(job):
                        return
                job['completed'] += 1
                if not self.update(job):
                    return
            job.update(status='stopped' if self.stopping(job) else 'completed', step=None, current_vacancy=None)
        except Exception as exc:
            job['status'] = 'failed'
            # Never persist arbitrary exception text which may include resume or provider data.
            code = 'case_changed' if isinstance(exc, RevisionConflict) else getattr(exc, 'code', 'invalid_response') if isinstance(exc, UnderstandingError) else 'internal_error'
            job['error_code'] = code if code in ERRORS else 'internal_error'
            job['error'] = ERRORS[job['error_code']] + ' Успешные результаты сохранены; автоматического повтора нет.'
        self.update(job)
