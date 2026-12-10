"""One-vacancy LLM extraction with exact citations; never changes matching scores."""
import json
import os
from hashlib import sha256
from pathlib import Path
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from urllib.error import HTTPError, URLError
import ssl

from .market import ManualVacancyService
from .repository import RevisionConflict
from .state import VacancyUnderstanding, _decode, utc_now

PROMPT_VERSION = 'vacancy-understanding-1'


class UnderstandingError(ValueError):
    def __init__(self, message, code='invalid_response'):
        super().__init__(message)
        self.code = code


def configured_webhook():
    key = 'CAREER_N8N_VACANCY_WEBHOOK_URL'
    if key in os.environ:
        return os.environ[key].strip()
    path = Path('.env')
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            name, sep, value = line.partition('=')
            if sep and name.strip() == key:
                return value.strip().strip('\"\'')
    return ''


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise UnderstandingError('Перенаправление webhook отклонено; проверьте опубликованный адрес.')


class VacancyUnderstandingClient:
    def __init__(self, webhook=None, *, opener=None):
        self.webhook = configured_webhook() if webhook is None else webhook
        context = ssl.create_default_context()
        context.load_default_certs()
        self.opener = opener or build_opener(NoRedirect(), HTTPSHandler(context=context))

    @property
    def configured(self):
        from urllib.parse import urlsplit
        parts = urlsplit(self.webhook)
        return parts.scheme == 'https' and bool(parts.hostname) and not parts.username and not parts.password

    def analyze(self, vacancy):
        if not self.configured:
            raise UnderstandingError('AI-анализ вакансий пока не подключён.')
        payload = {'vacancy_id': vacancy.vacancy_id, 'vacancy_text': vacancy.source_text,
                   'source_sha256': sha256(vacancy.source_text.encode('utf-8')).hexdigest(),
                   'prompt_version': PROMPT_VERSION, 'consent_external_llm': True}
        return self.request(payload)

    def request(self, payload):
        if not self.configured:
            raise UnderstandingError('AI webhook is not configured')
        request = Request(self.webhook, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                          headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')
        try:
            with self.opener.open(request, timeout=120) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise UnderstandingError('Ответ анализа превышает допустимый размер.')
            return json.loads(raw.decode('utf-8'))
        except HTTPError as exc:
            if exc.code == 500:
                message = 'n8n завершил workflow с ошибкой (HTTP 500). Откройте последний запуск в Executions и проверьте красный узел. Разбор не сохранён.'
            elif exc.code == 404:
                message = 'Webhook n8n не найден (HTTP 404). Проверьте публикацию workflow и Production URL.'
            elif exc.code in (401, 403):
                message = 'n8n отклонил доступ к webhook. Проверьте настройки авторизации workflow.'
            else:
                message = f'n8n вернул HTTP {exc.code}. Разбор не сохранён; повтор не выполнялся.'
            code = 'workflow_error' if exc.code == 500 else 'webhook_not_found' if exc.code == 404 else 'access_denied' if exc.code in (401, 403) else 'rate_limit' if exc.code == 429 else 'http_error'
            raise UnderstandingError(message, code) from None
        except TimeoutError:
            raise UnderstandingError('n8n не вернул результат за 120 секунд. Проверьте выполнение в n8n перед повтором, чтобы не запустить анализ дважды.', 'timeout') from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise UnderstandingError('n8n вернул некорректный JSON. Проверьте узел ответа workflow.', 'invalid_json') from None
        except (URLError, OSError):
            raise UnderstandingError('Не удалось установить соединение с n8n. Разбор не сохранён; повтор не выполнялся.', 'connection_error') from None


def validate_understanding(result, vacancy):
    digest = sha256(vacancy.source_text.encode('utf-8')).hexdigest()
    if (not isinstance(result, dict) or result.get('vacancy_id') != vacancy.vacancy_id
            or result.get('source_sha256') != digest):
        raise UnderstandingError('Ответ относится к другой вакансии или версии текста.')
    claims, questions = result.get('claims'), result.get('questions')
    if not isinstance(claims, list) or not 1 <= len(claims) <= 100:
        raise UnderstandingError('Ожидалось от 1 до 100 утверждений с цитатами.')
    if not isinstance(questions, list) or len(questions) > 20:
        raise UnderstandingError('Некорректный список уточнений.')
    if any(not isinstance(q, str) or not q.strip() or len(q) > 1000 for q in questions):
        raise UnderstandingError('Некорректный текст уточнения.')
    try:
        analysis = _decode(VacancyUnderstanding, {'source_sha256': digest, 'claims': claims,
            'questions': questions, 'generated_at': utc_now(), 'prompt_version': PROMPT_VERSION}, 'vacancy_understanding')
    except (ValueError, TypeError):
        raise UnderstandingError('Ответ модели не соответствует структуре разбора.') from None
    for claim in analysis.claims:
        if (not claim.text.strip() or len(claim.text) > 2000 or not claim.quote.strip()
                or len(claim.quote) > 10000 or claim.quote not in vacancy.source_text):
            raise UnderstandingError('Утверждение не имеет точной цитаты из сохранённой вакансии.')
        if claim.kind != 'requirement' and claim.importance != 'unclear':
            raise UnderstandingError('Обязательность допускается только для требований.')
    # Exact quotes prove the source exists, not that the interpretation is correct.
    # All interpretations remain drafts, without changing Requirement/matching.
    return analysis


class VacancyUnderstandingService:
    def __init__(self, repo, client):
        self.repo, self.client = repo, client

    def analyze(self, case_id, revision, vacancy_id, *, consent):
        state = ManualVacancyService(self.repo)._case(case_id, revision)
        vacancy = next((v for v in state.vacancies if v.vacancy_id == vacancy_id), None)
        if not vacancy or vacancy.import_method == 'hh_rss' or not vacancy.source_text.strip():
            raise ValueError('Для анализа выберите вакансию с полным текстом.')
        if consent is not True:
            raise ValueError('Подтвердите передачу текста вакансии внешней модели.')
        if not self.client.configured:
            raise UnderstandingError('AI-анализ вакансий пока не подключён.')
        state.consent.external_calls = True
        state.consent.recorded_at = utc_now()
        saved = self.repo.save(state, revision, f'vacancy-ai-consent-{vacancy_id}-{revision}')
        analysis = validate_understanding(self.client.analyze(vacancy), vacancy)
        latest = self.repo.get(case_id)
        if latest.revision != saved.revision:
            raise RevisionConflict('Кейс изменился во время анализа. Ответ не сохранён; обновите страницу.')
        target = next(v for v in latest.vacancies if v.vacancy_id == vacancy_id)
        target.understanding = analysis
        target.experience_comparison = None
        return self.repo.save(latest, latest.revision, f'vacancy-ai-analysis-{vacancy_id}-{revision}')
