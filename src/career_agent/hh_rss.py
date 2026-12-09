"""Public HH RSS discovery only. No full-page scraping or API fallback."""
import copy
import json
import re
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from hashlib import sha256
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPSHandler, Request, build_opener

from .conditions import extract_conditions
from .hh import HHError, NoRedirect, PlainDescription
from .market import ManualVacancyService, invalidate_comparison, summarize_market
from .repository import RevisionConflict
from .state import Vacancy, VacancySearchReport, utc_now

BRIEF_WARNING = 'Краткая карточка HH RSS: полного описания нет. Откройте источник и добавьте полный текст; до этого требования не сравниваются.'


@dataclass
class RSSFilters:
    text: str
    scope: str = 'spb'
    limit: int = 10

    def validate(self):
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 300:
            raise ValueError('Укажите поисковый запрос до 300 символов.')
        if self.scope not in ('spb', 'russia') or type(self.limit) is not int or not 1 <= self.limit <= 20:
            raise ValueError('Выберите Санкт-Петербург или Россию и лимит 1–20.')

    def url(self):
        self.validate()
        return 'https://hh.ru/search/vacancy/rss?' + urlencode({
            'text': self.text.strip(), 'area': '2' if self.scope == 'spb' else '113', 'limit': self.limit})


def parse_feed(raw, observed):
    if len(raw) > 2_000_000 or b'\x00' in raw or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise HHError('invalid_response', 'RSS слишком большой или содержит запрещённую XML-декларацию.')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise HHError('invalid_response', 'HH вернул некорректный RSS вместо списка вакансий.') from None
    if root.tag != 'rss' or root.find('channel') is None:
        raise HHError('invalid_response', 'Ответ не является RSS-лентой HH.')
    vacancies, skipped = [], 0
    for item in root.findall('./channel/item')[:200]:
        title, link = (item.findtext('title') or '').strip(), (item.findtext('link') or '').strip()
        try:
            parts = urlsplit(link)
            port = parts.port
        except ValueError:
            skipped += 1
            continue
        match = re.fullmatch(r'/vacancy/(\d+)/?', parts.path)
        if (not title or len(title) > 300 or parts.scheme != 'https' or parts.hostname not in
                ('hh.ru', 'www.hh.ru', 'spb.hh.ru') or parts.username or parts.password or port or not match):
            skipped += 1
            continue
        identifier = match[1]
        url = 'https://hh.ru/vacancy/' + identifier
        parser = PlainDescription()
        parser.feed(item.findtext('description') or '')
        text = '\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())
        if len(text) > 100_000:
            skipped += 1
            continue
        employer = re.search(r'(?im)^Вакансия компании:\s*(.+)$', text)
        name = employer[1].strip() if employer else ''
        employer_id = 'manual-' + sha256(' '.join(name.casefold().split()).encode()).hexdigest()[:20] if name else None
        vacancies.append(Vacancy('hh-' + identifier, title=title, employer_name=name,
            employer_id=employer_id, source_url=url, source_text=text,
            import_method='hh_rss', source_status='observed', collected_at=observed,
            provider_vacancy_id=identifier, extraction_warnings=[BRIEF_WARNING],
            source_payload_json=json.dumps({'title': title, 'link': link,
                'description': item.findtext('description') or '', 'pubDate': item.findtext('pubDate')}, ensure_ascii=False),
            conditions=extract_conditions(text, url, source_type='hh_rss')))
    return vacancies, skipped


class RSSClient:
    def __init__(self, *, opener=None, clock=time.monotonic):
        context = ssl.create_default_context()
        context.load_default_certs()
        self.opener = opener or build_opener(NoRedirect(), HTTPSHandler(context=context))
        self.clock, self.lock, self.cache = clock, threading.Lock(), {}
        self.blocked_until = 0

    def fetch(self, filters):
        url = filters.url()
        now = self.clock()
        if url in self.cache and now - self.cache[url][0] < 300:
            return (*copy.deepcopy(self.cache[url][1:]), 0)
        if now < self.blocked_until:
            raise HHError('cooldown', 'Источник временно недоступен. Повторите позднее.')
        self.blocked_until = now + 2
        try:
            request = Request(url, headers={'User-Agent': 'CareerDevelopmentAgent/0.1 (public RSS reader)',
                                           'Accept': 'application/rss+xml, application/xml'})
            with self.opener.open(request, timeout=12) as response:
                raw = response.read(2_000_001)
            vacancies, skipped = parse_feed(raw, utc_now())
        except HTTPError as exc:
            delay = 300
            if exc.code == 429:
                retry = exc.headers.get('Retry-After', '') if exc.headers else ''
                if retry.isdigit():
                    delay = max(delay, int(retry))
            self.blocked_until = now + delay
            raise HHError('source_unavailable', f'HH RSS вернул HTTP {exc.code}. Автоматических повторов нет.') from None
        except (URLError, TimeoutError, OSError):
            self.blocked_until = now + 60
            raise HHError('source_unavailable', 'Не удалось получить HH RSS. Повторите позднее.') from None
        if len(self.cache) >= 20:
            self.cache.pop(next(iter(self.cache)))
        self.cache[url] = (now, copy.deepcopy(vacancies), skipped)
        return vacancies, skipped, 1


class RSSCollectionService:
    provider = 'hh_rss'
    label = 'HH RSS'
    success_reason = 'Получены краткие карточки. Добавьте полный текст выбранных вакансий.'
    limitations = ['RSS содержит краткие сведения, а не полный текст требований.',
        'Релевантность, грейд, удалёнка и полнота выдачи не подтверждены. Проверьте карточку на HH.',
        'Один запрос, до 20 карточек; кеш 5 минут. Дополненные вручную вакансии не перезаписываются.']

    def replacement(self, old, new):
        return None

    def __init__(self, repo, client):
        self.repo, self.client = repo, client

    def collect(self, case_id, revision, filters, *, consent):
        filters.validate()
        if consent is not True:
            raise ValueError('Подтвердите отправку поисковых фильтров в ' + self.label + '.')
        state = ManualVacancyService(self.repo)._case(case_id, revision)
        if len(state.vacancies) >= 50:
            raise ValueError('Достигнут лимит 50 вакансий на кейс.')
        if not self.client.lock.acquire(blocking=False):
            raise HHError('busy', 'Другой сбор ' + self.label + ' уже выполняется.')
        started = utc_now()
        try:
            state.consent.vacancy_search = state.consent.external_calls = True
            state.consent.recorded_at = started
            state = self.repo.save(state, revision, f'hh-rss-consent-{revision}')
            expected = state.revision
            added, updates, duplicates, skipped, requests = [], {}, 0, 0, 0
            status, reason = 'partial', self.success_reason
            try:
                items, skipped, requests = self.client.fetch(filters)
                seen = {v.source_url for v in state.vacancies}
                ids = {v.provider_vacancy_id for v in state.vacancies if v.provider_vacancy_id}
                for existing in state.vacancies:
                    parts = urlsplit(existing.source_url or '')
                    match = re.fullmatch(r'/vacancy/(\d+)/?', parts.path)
                    if parts.hostname in ('hh.ru', 'www.hh.ru', 'spb.hh.ru') and match:
                        ids.add(match[1])
                for vacancy in items[:filters.limit]:
                    if vacancy.source_url in seen or vacancy.provider_vacancy_id in ids:
                        old = next((v for v in state.vacancies if v.source_url == vacancy.source_url
                                    or v.provider_vacancy_id == vacancy.provider_vacancy_id), None)
                        replacement = self.replacement(old, vacancy) if old else None
                        if replacement:
                            updates[old.vacancy_id] = replacement
                        else:
                            duplicates += 1
                    elif len(state.vacancies) + len(added) < 50:
                        added.append(vacancy)
                        seen.add(vacancy.source_url)
                        ids.add(vacancy.provider_vacancy_id)
                    else:
                        skipped += 1
                if not items:
                    reason = self.label + ' не вернул пригодных карточек. Попробуйте более короткий запрос или другой регион.'
                elif not added and not updates and duplicates:
                    reason = 'Новых вакансий нет: найденные карточки уже сохранены. Измените запрос или регион.'
            except HHError as exc:
                status, reason = exc.code, str(exc)
                requests = 0 if exc.code == 'cooldown' else 1
            latest = self.repo.get(case_id)
            if latest.revision != expected:
                raise RevisionConflict('Кейс изменился во время поиска. Обновите страницу; новые данные не перезаписаны.')
            latest.vacancies = [updates.get(v.vacancy_id, v) for v in latest.vacancies] + added
            if added or updates:
                invalidate_comparison(latest)
                latest.stage = 2
            latest.market_summary = summarize_market(latest.vacancies)
            latest.vacancy_search_report = VacancySearchReport(status,
                json.dumps({'provider': self.provider, **asdict(filters)}, ensure_ascii=False),
                revision, started, utc_now(), len(added), duplicates, skipped, requests, reason,
                list(self.limitations), updated_count=len(updates))
            return self.repo.save(latest, expected, f'hh-rss-search-{revision}')
        finally:
            self.client.lock.release()
