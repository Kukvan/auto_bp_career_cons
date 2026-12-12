"""Single-user loopback UI. Not an internet-facing deployment server."""
import base64
import binascii
import json
import secrets
import tempfile
import os
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from uuid import uuid4

from .vacancy_understanding import VacancyUnderstandingClient, VacancyUnderstandingService, UnderstandingError
from .experience_matching import ExperienceMatchingClient, ExperienceMatchingService
from .intake import IntakeService, intake_summary, read_resume
from .candidate import N8nProfileClient, ProfileResponseError, validate_profile
from .market import ManualVacancyService, invalidate_comparison
from .matching import MatchingService
from .ranking import rank_vacancies
from .jobs import BackgroundJobs
from .feedback import FeedbackService, feedback_rows
from .metrics import read_snapshot, dashboard_data
from .metrics_export import methodology_html
from .hh import HHClient, HHCollectionService, HHError, HHFilters
from .hh_rss import RSSClient, RSSFilters, RSSCollectionService
from .trudvsem import TrudClient, TrudFilters, TrudCollectionService
from .repository import CaseRepository, RevisionConflict, EventConflict
from .state import CareerGoal, _decode, utc_now

MAX_BODY = 15_000_000
STATIC = Path(__file__).parent / 'static'
DEFAULT_ANALYSIS_WEBHOOK = ''


def make_server(db_path: Path, port: int = 8765, *, profile_client=None, hh_client=None, rss_client=None, trud_client=None, vacancy_client=None, experience_client=None):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    repo = CaseRepository(db_path)
    service = IntakeService(repo)
    market_service = ManualVacancyService(repo)
    matching_service = MatchingService(repo)
    hh = hh_client if hh_client is not None else HHClient.from_env()
    hh_service = HHCollectionService(repo, hh)
    rss_service = RSSCollectionService(repo, rss_client if rss_client is not None else RSSClient())
    trud_service = TrudCollectionService(repo, trud_client if trud_client is not None else TrudClient())
    analysis_webhook = os.environ.get('CAREER_N8N_WEBHOOK_URL', DEFAULT_ANALYSIS_WEBHOOK)
    client = profile_client if profile_client is not None else N8nProfileClient(analysis_webhook)
    vacancy_ai = vacancy_client if vacancy_client is not None else VacancyUnderstandingClient()
    vacancy_ai_service = VacancyUnderstandingService(repo, vacancy_ai)
    experience_ai = experience_client if experience_client is not None else ExperienceMatchingClient()
    experience_service = ExperienceMatchingService(repo, experience_ai)
    feedback_service = FeedbackService(repo)
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # No resume text, identifiers or query strings in access logs.

        def reply(self, status, data, mime='application/json; charset=utf-8'):
            content = json.dumps(data, ensure_ascii=False).encode() if mime.startswith('application/json') else data
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(content)

        def allowed(self):
            host = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') != host or self.headers.get('Origin') not in (None, 'http://' + host):
                self.reply(403, {'error': 'Доступ разрешён только с локальной страницы приложения.'})
                return False
            return True

        def authenticated(self):
            if not secrets.compare_digest(self.headers.get('X-Local-Token', ''), token):
                self.reply(403, {'error': 'Обновите страницу приложения.'})
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            url = urlsplit(self.path)
            assets = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/vacancy-ui.js': ('vacancy-ui.js', 'text/javascript'),
                      '/metrics': ('metrics.html','text/html'),'/metrics.html':('metrics.html','text/html'),
                      '/metrics.css':('metrics.css','text/css'),'/metrics.js':('metrics.js','text/javascript'),
                      '/style.css': ('style.css', 'text/css'), '/vacancy-ui.css': ('vacancy-ui.css', 'text/css')}
            if url.path in assets:
                filename, mime = assets[url.path]
                return self.reply(200, (STATIC / filename).read_bytes(), mime + '; charset=utf-8')
            if url.path == '/api/session':
                return self.reply(200, {'token': token})
            if url.path in ('/business-metrics.html','/metrics-data.json'):
                snapshot=read_snapshot(db_path)
                if url.path=='/metrics-data.json':
                    return self.reply(200,snapshot)
                return self.reply(200,methodology_html(dashboard_data(snapshot)).encode('utf-8'),'text/html; charset=utf-8')
            if not self.authenticated():
                return
            try:
                if url.path in ('/api/metrics','/api/metrics/export','/business-metrics.html','/metrics-data.json'):
                    snapshot=read_snapshot(db_path)
                    if url.path in ('/api/metrics/export','/metrics-data.json'):
                        return self.reply(200,dict(snapshot=snapshot,views={str(d):dashboard_data(snapshot,days=d) for d in (1,7,30,90)}))
                    if url.path=='/business-metrics.html':
                        return self.reply(200,methodology_html(dashboard_data(snapshot)).encode('utf-8'),'text/html; charset=utf-8')
                    try:
                        days=int(parse_qs(url.query).get('days',['30'])[0])
                        result=dashboard_data(snapshot,days=days)
                    except ValueError:
                        return self.reply(400,{'error':'Период должен быть от 1 до 90 дней.'})
                    return self.reply(200,result)
                if url.path == '/api/cases':
                    return self.reply(200, [intake_summary(s) for s in repo.list_cases()])
                if url.path == '/api/case':
                    state = repo.get(parse_qs(url.query).get('id', [''])[0])
                    return self.reply(200, {**intake_summary(state),
                        'resume_text': state.intake.resume_text if state.intake else '',
                        'issues': [asdict(i) for i in state.issues],
                        'competencies': [asdict(s) for s in state.competencies],
                        'matches': [asdict(m) for m in state.matches],
                        'gaps': [asdict(g) for g in state.gaps],
                        'vacancies': [asdict(v) for v in state.vacancies],
                        'comparisons': [asdict(c) for c in state.comparisons],
                        'vacancy_ranking': rank_vacancies(state),
                        'ranking_job': jobs.latest(state.case_id),
                        'assessment_feedback': feedback_rows(state),
                        'market_summary': asdict(state.market_summary) if state.market_summary else None,
                        'comparison_source_revision': state.comparison_source_revision,
                        'hh_api_configured': hh.configured,
                        'vacancy_analysis_configured': vacancy_ai.configured,
                        'experience_matching_configured': experience_ai.configured,
                        'vacancy_search_report': asdict(state.vacancy_search_report) if state.vacancy_search_report else None,
                        'resume_analysis': asdict(state.resume_analysis) if state.resume_analysis else None,
                        'limitations': state.limitations,
                        'events': [asdict(e) for e in state.events]})
                self.reply(404, {'error': 'Страница не найдена.'})
            except KeyError:
                self.reply(404, {'error': 'Кейс не найден.'})

        def do_POST(self):
            if not self.allowed() or not self.authenticated():
                return
            try:
                if self.headers.get('Content-Type') != 'application/json':
                    raise ValueError('Ожидается JSON.')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY:
                    raise ValueError('Слишком большой или пустой запрос.')
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError('Ожидается объект JSON.')
                if self.path in ('/api/feedback/submit', '/api/feedback/withdraw'):
                    if not isinstance(data.get('case_id'), str) or type(data.get('revision')) is not int:
                        raise ValueError('Укажите кейс и версию.')
                    if self.path.endswith('/submit'):
                        saved = feedback_service.submit(data['case_id'], data['revision'], data.get('vacancy_id'), data.get('claim_index'), data.get('comment'))
                    else:
                        saved = feedback_service.withdraw(data['case_id'], data['revision'], data.get('issue_id'))
                    return self.reply(200, intake_summary(saved))
                if self.path in ('/api/ranking/start', '/api/ranking/stop'):
                    if not isinstance(data.get('case_id'), str):
                        raise ValueError('Некорректный кейс.')
                    if self.path.endswith('/stop'):
                        if not isinstance(data.get('job_id'), str):
                            raise ValueError('Некорректное задание.')
                        return self.reply(200, jobs.stop(data['case_id'], data['job_id']))
                    if type(data.get('revision')) is not int or type(data.get('force', False)) is not bool:
                        raise ValueError('Некорректная версия или режим.')
                    if data.get('retry_job_id') is not None and not isinstance(data['retry_job_id'], str):
                        raise ValueError('Некорректное задание для повтора.')
                    return self.reply(202, jobs.start(data['case_id'], data['revision'],
                        consent=data.get('consent_external_llm') is True and data.get('consent_resume_matching') is True,
                        force=data.get('force', False), retry_job_id=data.get('retry_job_id')))
                if self.path == '/api/case/delete':
                    if (not isinstance(data.get('case_id'), str) or type(data.get('revision')) is not int
                            or data.get('confirmed') is not True):
                        raise ValueError('Удаление требует подтверждения и версии запроса.')
                    repo.delete(data['case_id'], data['revision'])
                    return self.reply(200, {'deleted': True})
                if self.path not in ('/api/create', '/api/revise', '/api/approve', '/api/analyze',
                                     '/api/vacancy/add', '/api/vacancy/remove', '/api/vacancy/update', '/api/compare', '/api/hh/search', '/api/hh/rss', '/api/trudvsem/search', '/api/vacancy/analyze', '/api/vacancy/compare-experience', '/api/vacancy/review-experience'):
                    return self.reply(404, {'error': 'Операция не найдена.'})
                if self.path in ('/api/vacancy/analyze', '/api/vacancy/compare-experience', '/api/vacancy/review-experience'):
                    if not isinstance(data.get('case_id'), str) or type(data.get('revision')) is not int or not isinstance(data.get('vacancy_id'), str):
                        raise ValueError('Invalid case, revision or vacancy')
                    try:
                        if self.path == '/api/vacancy/review-experience':
                            saved = experience_service.review(data['case_id'], data['revision'], data['vacancy_id'])
                            return self.reply(200, intake_summary(saved))
                        operation = experience_service.compare if self.path == '/api/vacancy/compare-experience' else vacancy_ai_service.analyze
                        saved = operation(data['case_id'], data['revision'], data['vacancy_id'],
                            consent=data.get('consent_external_llm') is True and (self.path == '/api/vacancy/analyze' or data.get('consent_resume_matching') is True))
                    except UnderstandingError as exc:
                        return self.reply(502, {'error': str(exc)})
                    return self.reply(200, intake_summary(saved))
                if self.path in ('/api/hh/search', '/api/hh/rss', '/api/trudvsem/search'):
                    if not isinstance(data.get('case_id'), str) or type(data.get('revision')) is not int:
                        raise ValueError('Некорректный кейс или версия.')
                    try:
                        is_rss = self.path == '/api/hh/rss'
                        is_trud = self.path == '/api/trudvsem/search'
                        filters = _decode(TrudFilters if is_trud else RSSFilters if is_rss else HHFilters, data.get('filters'), 'hh_filters')
                        saved = (trud_service if is_trud else rss_service if is_rss else hh_service).collect(data['case_id'], data['revision'], filters,
                                                   consent=data.get('consent_external_search') is True)
                    except (RevisionConflict, EventConflict):
                        raise
                    except HHError as exc:
                        return self.reply(503, {'error': str(exc), 'code': exc.code})
                    except ValueError as exc:
                        return self.reply(400, {'error': str(exc)})
                    return self.reply(200, {**intake_summary(saved), 'vacancy_search_report': asdict(saved.vacancy_search_report)})
                if self.path in ('/api/vacancy/add', '/api/vacancy/remove', '/api/vacancy/update', '/api/compare'):
                    if not isinstance(data.get('case_id'), str) or type(data.get('revision')) is not int:
                        raise ValueError('Некорректный кейс или версия.')
                    try:
                        if self.path == '/api/vacancy/add':
                            saved = market_service.add(data['case_id'], data['revision'],
                                title=data.get('title'), url=data.get('url'), employer=data.get('employer', ''),
                                text=data.get('text'))
                        elif self.path == '/api/vacancy/remove':
                            saved = market_service.remove(data['case_id'], data['revision'], data.get('vacancy_id'))
                        elif self.path == '/api/vacancy/update':
                            saved = market_service.update_text(data['case_id'], data['revision'],
                                data.get('vacancy_id'), data.get('text'))
                        else:
                            saved = matching_service.compare(data['case_id'], data['revision'])
                    except (RevisionConflict, EventConflict):
                        raise
                    except ValueError as exc:
                        return self.reply(400, {'error': str(exc)})
                    return self.reply(200, intake_summary(saved))
                if self.path == '/api/analyze':
                    case_id = data.get('case_id')
                    revision = data.get('revision')
                    if not isinstance(case_id, str) or type(revision) is not int:
                        raise ValueError('Некорректный кейс или версия.')
                    if data.get('consent_external_llm') is not True:
                        raise ValueError('Нужно явно согласиться на передачу текста резюме внешней модели.')
                    state = repo.get(case_id)
                    if state.revision != revision:
                        raise RevisionConflict('Кейс изменился; обновите страницу перед анализом.')
                    if not intake_summary(state)['ready_for_analysis']:
                        raise ValueError('Сначала подтвердите карьерную цель.')
                    if not state.consent.processing or not state.intake or not state.intake.resume_text.strip():
                        raise ValueError('Нет сохранённого резюме или согласия на локальную обработку.')
                    if not client.configured:
                        return self.reply(503, {'error': 'Анализ не настроен: задайте CAREER_N8N_WEBHOOK_URL и перезапустите сервер.'})
                    # Record the separate external-AI consent before the network call.
                    state.consent.external_calls = True
                    state.consent.recorded_at = utc_now()
                    consent_state = repo.save(state, revision, f'external-ai-consent-{revision}')
                    try:
                        result = client.analyze(consent_state.case_id, consent_state.intake.resume_text)
                        profile, competencies = validate_profile(result, consent_state.intake.resume_text,
                            consent_state.intake.source_id, revision)
                    except ProfileResponseError:
                        return self.reply(502, {'error': 'Ответ модели не прошёл проверку структуры или цитат по резюме. Новый профиль не сохранён.'})
                    except Exception:
                        return self.reply(502, {'error': 'n8n не вернул результат. Согласие на внешнюю обработку записано; проверьте опубликованный workflow и его журнал.'})
                    # Re-read after the network round trip to avoid overwriting concurrent edits.
                    latest = repo.get(case_id)
                    if latest.revision != consent_state.revision:
                        return self.reply(409, {'error': 'Кейс изменился во время анализа. Ответ модели не сохранён; обновите страницу.'})
                    latest.resume_analysis = profile
                    latest.competencies = competencies
                    invalidate_comparison(latest)
                    latest.stage = 2
                    saved = repo.save(latest, latest.revision, f'resume-analysis-{revision}')
                    return self.reply(200, {**intake_summary(saved),
                        'resume_analysis': asdict(saved.resume_analysis)})
                if self.path == '/api/approve':
                    revision = data.get('revision')
                    if type(revision) is not int or revision < 1:
                        raise ValueError('Некорректная версия кейса.')
                    state = service.approve(data['case_id'], revision, confirmed=data.get('confirmed') is True)
                else:
                    goal = _decode(CareerGoal, data['goal'], 'goal')
                    if goal.approved_at is not None:
                        raise ValueError('Используйте отдельное подтверждение цели.')
                    if self.path == '/api/create':
                        if data.get('consent') is not True:
                            raise ValueError('Подтвердите локальную обработку резюме.')
                        suffix = Path(data['filename']).suffix.lower()
                        if suffix not in ('.txt', '.md', '.docx'):
                            raise ValueError('Поддерживаются TXT, MD и DOCX.')
                        raw = base64.b64decode(data['file_base64'], validate=True)
                        with tempfile.TemporaryDirectory() as folder:
                            path = Path(folder) / ('upload' + suffix)
                            path.write_bytes(raw)
                            resume = read_resume(path)
                        synthetic = data.get('synthetic') is True
                        state = service.create('CASE-' + uuid4().hex[:12], resume, goal,
                            processing_consent=True, synthetic=synthetic, allow_local_real=not synthetic)
                    else:
                        revision = data.get('revision')
                        if type(revision) is not int or revision < 1:
                            raise ValueError('Некорректная версия кейса.')
                        state = service.revise(data['case_id'], revision, goal)
                self.reply(200, intake_summary(state))
            except (RevisionConflict, EventConflict):
                self.reply(409, {'error': 'Кейс изменился. Обновите страницу и проверьте актуальную цель.'})
            except KeyError:
                self.reply(400, {'error': 'Кейс или обязательные поля не найдены.'})
            except (ValueError, TypeError, binascii.Error):
                self.reply(400, {'error': 'Проверьте файл, согласие и поля цели. Подтверждение доступно только для полного запроса без открытых замечаний.'})
            except Exception:
                self.reply(500, {'error': 'Не удалось сохранить данные. Повторите после проверки сервера.'})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    jobs = BackgroundJobs(repo, vacancy_ai_service, experience_service)
    server.background_jobs = jobs
    server.background_jobs = jobs
    return server


def serve(db_path: Path, port: int):
    server = make_server(db_path, port)
    print(f'Local career workspace: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
