"""Single-user loopback UI. Not an internet-facing deployment server."""
import base64
import binascii
import json
import secrets
import tempfile
import os
from datetime import datetime
from urllib.request import Request, urlopen
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from uuid import uuid4

from .intake import IntakeService, intake_summary, read_resume
from .repository import CaseRepository, RevisionConflict, EventConflict
from .state import CareerGoal, ResumeAnalysis, _decode, utc_now

MAX_BODY = 15_000_000
STATIC = Path(__file__).parent / 'static'
DEFAULT_ANALYSIS_WEBHOOK = ''


def make_server(db_path: Path, port: int = 8765):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    repo = CaseRepository(db_path)
    service = IntakeService(repo)
    analysis_webhook = os.environ.get('CAREER_N8N_WEBHOOK_URL', DEFAULT_ANALYSIS_WEBHOOK)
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
            assets = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
                      '/style.css': ('style.css', 'text/css')}
            if url.path in assets:
                filename, mime = assets[url.path]
                return self.reply(200, (STATIC / filename).read_bytes(), mime + '; charset=utf-8')
            if url.path == '/api/session':
                return self.reply(200, {'token': token})
            if not self.authenticated():
                return
            try:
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
                        'resume_analysis': asdict(state.resume_analysis) if state.resume_analysis else None,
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
                if self.path not in ('/api/create', '/api/revise', '/api/approve', '/api/analyze'):
                    return self.reply(404, {'error': 'Операция не найдена.'})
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
                    if not state.goal.approved_at:
                        raise ValueError('Сначала подтвердите карьерную цель.')
                    if not state.consent.processing or not state.intake or not state.intake.resume_text.strip():
                        raise ValueError('Нет сохранённого резюме или согласия на локальную обработку.')
                    if not analysis_webhook.startswith('https://'):
                        raise ValueError('Задайте CAREER_N8N_WEBHOOK_URL для опубликованного HTTPS webhook n8n.')
                    # Record the separate external-AI consent before the network call.
                    state.consent.external_calls = True
                    state.consent.recorded_at = utc_now()
                    consent_state = repo.save(state, revision, f'external-ai-consent-{revision}')
                    request_body = json.dumps({
                        'resume_text': consent_state.intake.resume_text,
                        'consent_external_llm': True,
                        'case_id': consent_state.case_id,
                    }, ensure_ascii=False).encode('utf-8')
                    request = Request(analysis_webhook, data=request_body,
                        headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')
                    try:
                        with urlopen(request, timeout=120) as response:
                            result = json.loads(response.read().decode('utf-8'))
                    except Exception:
                        return self.reply(502, {'error': 'n8n не вернул результат. Согласие на внешнюю обработку записано; проверьте опубликованный workflow и его журнал.'})
                    if result.get('status') != 'draft_profile' or not isinstance(result.get('profile'), dict):
                        return self.reply(502, {'error': 'n8n вернул неожиданный ответ. Черновик профиля не сохранён.'})
                    # Re-read after the network round trip to avoid overwriting concurrent edits.
                    latest = repo.get(case_id)
                    if latest.revision != consent_state.revision:
                        return self.reply(409, {'error': 'Кейс изменился во время анализа. Ответ модели не сохранён; обновите страницу.'})
                    profile = _decode(ResumeAnalysis, {
                        **result['profile'], 'source_revision': revision,
                        'provider': 'n8n_openai_gateway', 'analyzed_at': utc_now(),
                    }, 'resume_analysis')
                    latest.resume_analysis = profile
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

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def serve(db_path: Path, port: int):
    server = make_server(db_path, port)
    print(f'Local career workspace: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
