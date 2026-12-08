"""Read-only official HH API adapter. Bounded collection, no protection bypass."""
import copy
import math
import json
import os
import re
import ssl
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from .conditions import extract_conditions
from .market import canonical_url, extract_requirements, invalidate_comparison, summarize_market
from .repository import RevisionConflict
from .state import Vacancy, VacancySearchReport, utc_now

BASE = 'https://api.hh.ru'


def read_hh_config(path=None):
    from pathlib import Path
    keys = ('HH_ACCESS_TOKEN', 'HH_USER_AGENT', 'HH_CLIENT_ID', 'HH_CLIENT_SECRET')
    values = {}
    path = Path('.env') if path is None else Path(path)
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            key, separator, value = line.partition('=')
            if separator and key.strip() in keys:
                values[key.strip()] = value.strip().strip('\"\'')
    return {key: os.getenv(key, values.get(key, '')).strip() for key in keys}


def obtain_application_token(path, *, replace=False, opener=None):
    """Explicit, one-shot client_credentials request. Never prints credentials."""
    from pathlib import Path
    import tempfile
    path = Path(path)
    config = read_hh_config(path)
    if config['HH_ACCESS_TOKEN'] and not replace:
        raise HHError('already_configured', 'Токен уже настроен. Для явного перевыпуска используйте --replace.')
    if not config['HH_CLIENT_ID'] or not config['HH_CLIENT_SECRET'] or not HHClient('check', config['HH_USER_AGENT']).configured:
        raise HHError('not_configured', 'Заполните HH_CLIENT_ID, HH_CLIENT_SECRET и HH_USER_AGENT в локальном .env после регистрации приложения.')
    if opener is None:
        context = ssl.create_default_context()
        context.load_default_certs()
        opener = build_opener(HTTPSHandler(context=context), NoRedirect())
    body = urlencode({'grant_type':'client_credentials', 'client_id':config['HH_CLIENT_ID'],
                      'client_secret':config['HH_CLIENT_SECRET']}).encode('utf-8')
    request = Request(BASE+'/token', data=body, headers={'User-Agent':config['HH_USER_AGENT'],
        'HH-User-Agent':config['HH_USER_AGENT'], 'Content-Type':'application/x-www-form-urlencoded'}, method='POST')
    try:
        with opener.open(request,timeout=15) as response:
            raw = response.read(64_001)
        if len(raw) > 64_000:
            raise ValueError('Response too large')
        result = json.loads(raw.decode('utf-8'))
        token = result.get('access_token')
        if not isinstance(token,str) or not token or any(char.isspace() for char in token):
            raise ValueError('Invalid token response')
    except HTTPError as exc:
        raise HHError('access_denied', f'HH отклонил получение токена (HTTP {exc.code}). Проверьте регистрацию приложения и его разрешения; автоматических повторов нет.') from None
    except (ValueError, UnicodeError, AttributeError):
        raise HHError('invalid_response', 'HH не вернул корректный токен приложения.') from None
    except (URLError, OSError):
        raise HHError('network_error', 'Не удалось получить токен: проверьте сеть и системные сертификаты.') from None
    content = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
    lines = content.splitlines()
    if any(re.match(r'^\s*HH_ACCESS_TOKEN\s*=',line) for line in lines):
        lines = ['HH_ACCESS_TOKEN='+token if re.match(r'^\s*HH_ACCESS_TOKEN\s*=',line) else line for line in lines]
    else:
        lines.append('HH_ACCESS_TOKEN='+token)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,
                                         prefix='.env.',suffix='.tmp',delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write('\n'.join(lines)+'\n')
        temp_path.replace(path)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


class HHError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise HHError('redirect_rejected', 'HH вернул перенаправление. Запрос остановлен без передачи токена другому адресу.')


@dataclass(frozen=True)
class HHFilters:
    text: str
    scope: str = 'spb_or_remote'
    experience: str = ''
    period: int = 30
    limit: int = 10

    def __post_init__(self):
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 300:
            raise ValueError('Укажите поисковый запрос до 300 символов.')
        if self.scope not in ('spb', 'remote', 'spb_or_remote', 'russia'):
            raise ValueError('Неизвестный регион/формат поиска.')
        if self.experience not in ('', 'noExperience', 'between1And3', 'between3And6', 'moreThan6'):
            raise ValueError('Неизвестный фильтр опыта.')
        if type(self.period) is not int or not 1 <= self.period <= 30 or type(self.limit) is not int or not 1 <= self.limit <= 20:
            raise ValueError('Период: 1–30 дней, размер выборки: 1–20 вакансий.')

    def segments(self):
        common = {'text': self.text.strip(), 'search_field': 'name', 'period': self.period,
                  'per_page': min(self.limit, 20), 'order_by': 'relevance', 'no_magic': 'true', 'locale': 'RU'}
        if self.experience:
            common['experience'] = self.experience
        scopes = ('spb', 'remote') if self.scope == 'spb_or_remote' else (self.scope,)
        return [{**common, 'area': '2' if scope == 'spb' else '113',
                 **({'work_format': 'REMOTE'} if scope == 'remote' else {})} for scope in scopes]


class HHClient:
    def __init__(self, token='', user_agent='', *, opener=None, clock=time.monotonic, sleep=time.sleep):
        self.token, self.user_agent = token, user_agent
        self.clock, self.sleep = clock, sleep
        self.lock = threading.Lock()
        self.collect_lock = threading.Lock()
        self.cache = {}
        self.next_request = 0.0
        self.blocked = None
        self.opener = opener

    @classmethod
    def from_env(cls):
        # Credentials stay server-side; never include them in state or API output.
        values = read_hh_config()
        return cls(values['HH_ACCESS_TOKEN'], values['HH_USER_AGENT'])

    @property
    def configured(self):
        return bool(self.token.strip() and re.search(r'[^\s()]+@[^\s()]+\.[^\s()]+', self.user_agent)
                    and (self.token + self.user_agent).isascii()
                    and '\n' not in self.token + self.user_agent and '\r' not in self.token + self.user_agent)

    def get_json(self, path, params, budget):
        if not self.configured:
            raise HHError('not_configured', 'Настройте HH_ACCESS_TOKEN и HH_USER_AGENT с названием приложения и контактным email.')
        if not re.fullmatch(r'/vacancies(?:/\d+)?', path):
            raise ValueError('Only HH vacancy endpoints are permitted')
        url = BASE + path + ('?' + urlencode(sorted(params.items())) if params else '')
        with self.lock:
            if self.blocked:
                raise self.blocked
            now = self.clock()
            cached = self.cache.get(url)
            if cached and cached[0] > now:
                return copy.deepcopy(cached[1]), cached[2]
            if self.next_request > now + 2.1:
                raise HHError('rate_limited', 'Действует пауза после ответа HH. Повторите поиск позже.')
            wait = max(0, self.next_request - now)
            if budget['requests'] >= 28 or self.clock() + wait >= budget['deadline']:
                raise HHError('budget_reached', 'Достигнут лимит запросов или времени сбора.')
            if wait:
                self.sleep(wait)
            budget['requests'] += 1
            self.next_request = self.clock() + 1.0  # Local policy, not a claimed HH quota.
            request = Request(url, headers={'Authorization': 'Bearer ' + self.token,
                'HH-User-Agent': self.user_agent, 'User-Agent': self.user_agent, 'Accept': 'application/json'})
            try:
                if self.opener is None:
                    context = ssl.create_default_context()
                    context.load_default_certs()
                    self.opener = build_opener(HTTPSHandler(context=context), NoRedirect())
                with self.opener.open(request, timeout=10) as response:
                    raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise HHError('invalid_response', 'Ответ HH превышает локальный лимит размера.')
                data = json.loads(raw.decode('utf-8'))
                if not isinstance(data, dict):
                    raise ValueError('Expected JSON object')
            except HTTPError as exc:
                if exc.code in (401, 403):
                    self.blocked = HHError('access_denied', 'HH отклонил авторизацию или запросил CAPTCHA. Сбор остановлен; проверьте доступ приложения.')
                    self.cache.clear()
                    raise self.blocked from None
                if exc.code == 429:
                    retry = exc.headers.get('Retry-After', '60')
                    try:
                        delay = float(retry)
                    except ValueError:
                        try:
                            delay = (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds()
                        except (ValueError, TypeError, OverflowError):
                            delay = 60.0
                    if not math.isfinite(delay):
                        delay = 60.0
                    self.next_request = self.clock() + max(60.0, delay)
                    raise HHError('rate_limited', 'HH ограничил частоту запросов. Сбор остановлен; выдерживается Retry-After (не менее 60 секунд).') from None
                if exc.code == 404:
                    raise HHError('not_found', 'Вакансия удалена или недоступна.') from None
                raise HHError('upstream_error', f'HH вернул HTTP {exc.code}. Сбор остановлен без автоматических повторов.') from None
            except (URLError, TimeoutError, OSError):
                raise HHError('network_error', 'Не удалось соединиться с HH API. Проверьте сеть и системные сертификаты.') from None
            except (ValueError, UnicodeError):
                raise HHError('invalid_response', 'HH вернул некорректный JSON.') from None
            observed = utc_now()
            self.cache[url] = (self.clock() + (300 if path == '/vacancies' else 1800), copy.deepcopy(data), observed)
            if len(self.cache) > 500:
                del self.cache[next(iter(self.cache))]
            return data, observed


class PlainDescription(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.ignored = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.ignored += 1
        if not self.ignored and tag in ('p', 'div', 'li', 'br', 'h1', 'h2', 'h3', 'ul', 'ol'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.ignored = max(0, self.ignored - 1)
        if not self.ignored and tag in ('p', 'div', 'li', 'h1', 'h2', 'h3'):
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def _names(value):
    if isinstance(value, dict):
        value = [value]
    return ' / '.join(v['name'] for v in (value or []) if isinstance(v, dict) and isinstance(v.get('name'), str))


def map_vacancy(data, observed):
    if not isinstance(data.get('id'), str) or not data['id'].isdigit() or not isinstance(data.get('name'), str) or not isinstance(data.get('description'), str):
        raise HHError('invalid_response', 'Полная карточка HH не содержит ID, названия или описания.')
    if data.get('archived') is True or data.get('closed_for_applicants') is True:
        raise HHError('not_found', 'Вакансия архивирована или закрыта для соискателей.')
    source_url = canonical_url(data.get('alternate_url') or 'https://hh.ru/vacancy/' + data['id'])
    if urlsplit(source_url).hostname not in ('hh.ru', 'spb.hh.ru', 'www.hh.ru'):
        source_url = 'https://hh.ru/vacancy/' + data['id']
    salary = data.get('salary_range') if 'salary_range' in data else data.get('salary')
    income = 'не указан'
    if isinstance(salary, dict) and (salary.get('from') is not None or salary.get('to') is not None):
        def money(value):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise HHError('invalid_response', 'Некорректная сумма дохода в HH API.')
            return str(value)
        low, high = salary.get('from'), salary.get('to')
        income = (money(low) + '–' + money(high) if low is not None and high is not None
                  else 'от ' + money(low) if low is not None else 'до ' + money(high))
        income += ' ' + ('RUB' if salary.get('currency') == 'RUR' else str(salary.get('currency') or ''))
        mode = (salary.get('mode') or {}).get('id')
        income += {'MONTH': ' в месяц', 'YEAR': ' в год', 'HOUR': ' в час'}.get(mode, '')
        income += ' до вычета налогов' if salary.get('gross') is True else ' на руки' if salary.get('gross') is False else ''
    rows = [('Уровень дохода', income), ('Опыт работы', _names(data.get('experience'))),
        ('Тип занятости', _names(data.get('employment_form') if 'employment_form' in data else data.get('employment'))),
        ('График', _names(data.get('work_schedule_by_days'))), ('Рабочие часы', _names(data.get('working_hours'))),
        ('Формат работы', _names(data.get('work_format'))), ('Город', _names(data.get('area')))]
    contracts = (['Трудовой договор'] if data.get('accept_labor_contract') is True else [])
    contracts += [v['name'] for v in data.get('civil_law_contracts') or [] if isinstance(v, dict) and isinstance(v.get('name'), str)]
    if contracts:
        rows.append(('Оформление', ' / '.join(contracts)))
    parser = PlainDescription()
    parser.feed(data['description'])
    description = '\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())
    text = '\n'.join(f'{label}: {value}' for label, value in rows if value) + '\n\n' + description
    if len(text) > 100_000:
        raise HHError('invalid_response', 'Полный текст вакансии превышает локальный лимит; обрезка не выполняется.')
    requirements, warnings = extract_requirements(description, source_url)
    employer = data.get('employer') or {}
    selected = {key: data[key] for key in ('id', 'name', 'description', 'area', 'salary_range', 'salary',
        'experience', 'employment_form', 'employment', 'work_schedule_by_days', 'working_hours', 'work_format',
        'accept_labor_contract', 'civil_law_contracts', 'key_skills', 'published_at', 'archived') if key in data}
    selected['employer'] = {key: employer[key] for key in ('id', 'name') if key in employer}
    vacancy = Vacancy('hh-' + data['id'], title=data['name'], employer_name=employer.get('name') or '',
        employer_id='hh-' + str(employer['id']) if employer.get('id') else None,
        source_url=source_url, source_text=text, source_status='observed', collected_at=observed,
        requirements=requirements, extraction_warnings=warnings, import_method='hh_api',
        provider_vacancy_id=data['id'], source_payload_json=json.dumps(selected, ensure_ascii=False, allow_nan=False),
        conditions=extract_conditions(text, BASE + '/vacancies/' + data['id'], source_type='hh_api_rendered'))
    return vacancy


class HHCollectionService:
    def __init__(self, repo, client):
        self.repo, self.client = repo, client

    def collect(self, case_id, revision, filters, *, consent):
        if consent is not True:
            raise ValueError('Подтвердите отправку поисковых фильтров в HH API.')
        state = self.repo.get(case_id)
        if state.revision != revision:
            raise RevisionConflict('Кейс изменился. Обновите страницу.')
        if not state.goal.approved_at or not state.consent.processing or state.stage not in (1, 2, 3):
            raise ValueError('Сначала подтвердите цель.')
        if len(state.vacancies) >= 50:
            raise ValueError('Достигнут лимит 50 вакансий на кейс.')
        if not self.client.configured:
            raise HHError('not_configured', 'Для сбора зарегистрируйте приложение HH и задайте HH_ACCESS_TOKEN / HH_USER_AGENT локально.')
        if not self.client.collect_lock.acquire(blocking=False):
            raise HHError('busy', 'Другой сбор HH уже выполняется. Дождитесь его завершения.')
        started = utc_now()
        budget = {'requests': 0, 'deadline': self.client.clock() + 90}
        added, seen, updates = [], set(), {}
        duplicates = skipped = 0
        processed = 0
        stop, message = 'complete', 'Все просмотренные страницы обработаны.'
        truncated = False
        try:
            state.consent.vacancy_search = True
            state.consent.external_calls = True
            state.consent.recorded_at = utc_now()
            state = self.repo.save(state, revision, f'hh-search-consent-{revision}')
            expected_revision = state.revision
            try:
                segments = filters.segments()
                # Round-robin pages prevents the first geography from consuming
                # the entire sample before the remote branch is even searched.
                exhausted = set()
                for page in range(2):
                    batches = []
                    for segment_index, segment in enumerate(segments):
                        if segment_index in exhausted:
                            continue
                        result, _ = self.client.get_json('/vacancies', {**segment, 'page': page}, budget)
                        if not isinstance(result.get('items'), list) or type(result.get('pages')) is not int:
                            raise HHError('invalid_response', 'Поисковая выдача HH имеет неизвестную структуру.')
                        if page + 1 >= result['pages']:
                            exhausted.add(segment_index)
                        batches.append(result['items'])
                    from itertools import zip_longest
                    for batch_items in zip_longest(*batches):
                        for item in batch_items:
                            if item is None:
                                continue
                            identifier = item.get('id') if isinstance(item, dict) else None
                            if not isinstance(identifier, str) or not identifier.isdigit():
                                skipped += 1
                                continue
                            if identifier in seen:
                                duplicates += 1
                                continue
                            seen.add(identifier)
                            existing = next((v for v in state.vacancies if v.provider_vacancy_id == identifier
                                or (v.source_url and urlsplit(v.source_url).hostname in ('hh.ru', 'spb.hh.ru', 'www.hh.ru')
                                    and urlsplit(v.source_url).path.rstrip('/') == '/vacancy/' + identifier)), None)
                            if processed >= filters.limit:
                                truncated = True
                                break
                            processed += 1
                            try:
                                detail, observed = self.client.get_json('/vacancies/' + identifier, {}, budget)
                                if detail.get('id') != identifier:
                                    raise HHError('invalid_response', 'ID полной карточки HH не совпадает с результатом поиска.')
                                try:
                                    parsed = map_vacancy(detail, observed)
                                    if existing:
                                        parsed.vacancy_id = existing.vacancy_id
                                        if asdict(parsed) != asdict(existing):
                                            updates[existing.vacancy_id] = parsed
                                        else:
                                            duplicates += 1
                                    else:
                                        added.append(parsed)
                                except (ValueError, TypeError, KeyError, AttributeError):
                                    raise HHError('invalid_response', 'Поля полной карточки HH не прошли проверку структуры.') from None
                            except HHError as exc:
                                if exc.code == 'not_found':
                                    skipped += 1
                                    continue
                                raise
                            if processed >= filters.limit or len(state.vacancies) + len(added) >= 50:
                                truncated = True
                                break
                        if truncated:
                            break
                    if truncated:
                        break
                if truncated or len(exhausted) != len(segments):
                    stop, message = 'partial', 'Сбор ограничен размером выборки или двумя страницами на сегмент; весь рынок не просмотрен.'
            except HHError as exc:
                stop, message = ('partial' if added or updates else exc.code), str(exc)
            latest = self.repo.get(case_id)
            if latest.revision != expected_revision:
                raise RevisionConflict('Кейс изменился во время поиска. Результат не перезаписывает новые данные; повторный запуск использует кэш.')
            latest.vacancies = [updates.get(v.vacancy_id, v) for v in latest.vacancies] + added
            if added or updates:
                invalidate_comparison(latest)
                latest.stage = 2
            latest.market_summary = summarize_market(latest.vacancies)
            latest.vacancy_search_report = VacancySearchReport(stop,
                json.dumps(asdict(filters), ensure_ascii=False), revision, started, utc_now(),
                len(added), duplicates, skipped, budget['requests'], message,
                ['Поиск по названию и заданным фильтрам; грейд и семантическая релевантность не подтверждены.',
                 'Сбор ограничен 20 вакансиями, двумя страницами на сегмент, 28 запросами и 90 секундами.',
                 'Санкт-Петербург ИЛИ удалённо собираются отдельными сегментами; при достижении лимита возможен перекос.',
                 'Кэш: выдача 5 минут, карточки 30 минут. collected_at отражает время исходного получения.',
                 'Сохранённые вакансии не удаляются автоматически, если исчезли из выдачи.'], updated_count=len(updates))
            return self.repo.save(latest, expected_revision, f'hh-search-{revision}')
        finally:
            self.client.collect_lock.release()
