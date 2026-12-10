"""Read-only public Работа России API. No credentials or browser scraping."""
import copy
import json
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request

from .conditions import extract_conditions
from .hh import HHError, PlainDescription
from .hh_rss import RSSClient, RSSCollectionService
from .market import extract_requirements
from .state import Vacancy, utc_now


@dataclass
class TrudFilters:
    text: str
    scope: str = 'russia'
    limit: int = 20

    def validate(self):
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 300:
            raise ValueError('Укажите поисковый запрос до 300 символов.')
        if self.scope not in ('spb', 'russia') or type(self.limit) is not int or not 1 <= self.limit <= 20:
            raise ValueError('Выберите регион и размер выборки 1–20.')

    def url(self):
        self.validate()
        base = 'https://opendata.trudvsem.ru/api/v1/vacancies'
        if self.scope == 'spb':
            base += '/region/7800000000000'
        return base + '?' + urlencode({'text': self.text.strip(), 'limit': self.limit, 'offset': 0})


def plain(value):
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ''
    parser = PlainDescription()
    parser.feed(str(value))
    return '\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())


def addresses_text(value):
    if not isinstance(value, dict):
        return ''
    addresses = value.get('address', [])
    if isinstance(addresses, dict):
        addresses = [addresses]
    if not isinstance(addresses, list):
        return ''
    result = []
    for address in addresses[:10]:
        if isinstance(address, dict):
            text = plain(address.get('location'))
            if text and text not in result:
                result.append(text)
    return '; '.join(result)


def map_vacancy(data, observed):
    if not isinstance(data, dict):
        raise ValueError('Vacancy must be an object')
    identifier, title, url = data.get('id'), data.get('job-name'), data.get('vac_url')
    if not all(isinstance(x, str) and x.strip() for x in (identifier, title, url)) or len(title) > 300:
        raise ValueError('Vacancy requires id, title and URL')
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.hostname not in ('trudvsem.ru', 'www.trudvsem.ru')
            or parts.username or parts.password or parts.port or not parts.path.startswith('/vacancy/')):
        raise ValueError('Invalid vacancy URL')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', identifier):
        raise ValueError('Invalid vacancy identifier')
    company, region, requirement = (data.get('company') or {}, data.get('region') or {}, data.get('requirement') or {})
    if not all(isinstance(x, dict) for x in (company, region, requirement)):
        raise ValueError('Invalid structured fields')
    address = addresses_text(data.get('addresses'))
    region_name = plain(region.get('name'))
    location = address if address and region_name.casefold() in address.casefold() else ', '.join(
        part for part in (region_name, address) if part)
    workplace = data.get('workPlaceType') or {}
    workplace_label = ''
    if isinstance(workplace, dict):
        workplace_label = ', '.join(label for key, label in (
            ('workPlaceOrdinary', 'Обычное'), ('workPlaceQuota', 'Квотируемое'),
            ('workPlaceSpecial', 'Специальное')) if workplace.get(key) is True)
    category = data.get('category') or {}
    rows = [('Уровень дохода', plain(data.get('salary')) + (' ' + plain(data.get('currency')) if data.get('currency') else '')),
        ('Место работы', location), ('Опыт работы', plain(requirement.get('experience'))),
        ('Тип занятости', plain(data.get('employment'))), ('График', plain(data.get('schedule'))),
        ('Квалификация', plain(data.get('qualification'))), ('Профессия', plain(data.get('typicalPosition'))),
        ('Сфера деятельности', plain(category.get('specialisation')) if isinstance(category, dict) else plain(category)),
        ('Специальность по образованию', plain(requirement.get('speciality') or requirement.get('specialty'))),
        ('Образование', plain(requirement.get('education'))),
        ('Тип рабочего места', workplace_label)]
    duties = plain(data.get('duty'))
    requirement_parts = [plain(requirement.get('qualification')), plain(data.get('requirements'))]
    requirements_text = '\n'.join(part for part in requirement_parts if part)
    text = '\n'.join(label + ': ' + value for label, value in rows if value.strip())
    skills = data.get('skills')
    if isinstance(skills, list):
        skill_names = list(dict.fromkeys(plain(skill) for skill in skills if isinstance(skill, str)))
        if skill_names:
            text += '\nСправочные навыки источника: ' + ', '.join(skill_names)
    if duties:
        text += '\n\nОбязанности:\n' + duties
    if requirements_text:
        text += '\n\nТребования:\n' + requirements_text
    conditions = plain(data.get('conditions'))
    if conditions:
        text += '\n\nУсловия:\n' + conditions
    if len(text) > 100_000:
        raise ValueError('Vacancy description exceeds limit')
    requirements, warnings = extract_requirements(text, url)
    if not requirements_text:
        warnings.append('В API нет текста требований; обязанности не превращаются автоматически в обязательные навыки.')
    # Retain source fields used in rendering; omit recruiter contacts and company identifiers for individuals.
    selected = {key: data[key] for key in ('id', 'job-name', 'vac_url', 'region', 'salary', 'salary_min',
        'salary_max', 'currency', 'employment', 'schedule', 'qualification', 'requirement', 'addresses',
        'typicalPosition', 'category', 'workPlaceType',
        'requirements', 'duty', 'conditions', 'skills', 'creation-date', 'date_modify') if key in data}
    selected['company'] = {'name': company.get('name'), 'companycode': company.get('companycode')}
    return Vacancy('trud-' + identifier, title=title.strip(), employer_name=plain(company.get('name')),
        employer_id='trud-company-' + str(company['companycode']) if company.get('companycode') else None,
        source_url=url, source_text=text, collected_at=observed, source_status='observed',
        import_method='trudvsem_api', provider_vacancy_id='trud-' + identifier,
        requirements=requirements, extraction_warnings=warnings,
        source_payload_json=json.dumps(selected, ensure_ascii=False, allow_nan=False),
        conditions=extract_conditions(text, url, source_type='trudvsem_api_rendered'))


class TrudClient(RSSClient):
    def fetch(self, filters):
        url, now = filters.url(), self.clock()
        if url in self.cache and now - self.cache[url][0] < 300:
            return (*copy.deepcopy(self.cache[url][1:]), 0)
        if now < self.blocked_until:
            raise HHError('cooldown', 'Работа России временно недоступна. Повторите позднее.')
        self.blocked_until = now + 2
        try:
            request = Request(url, headers={'User-Agent': 'CareerDevelopmentAgent/0.1 (public open data reader)',
                                           'Accept': 'application/json'})
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise HHError('invalid_response', 'Ответ Работа России превышает локальный лимит.')
            data = json.loads(raw)
            if not isinstance(data, dict) or str(data.get('status')) != '200':
                raise HHError('source_unavailable', 'Работа России сообщила об ошибке обработки запроса.')
            results = data.get('results') or {}
            if not isinstance(results, dict) or not isinstance(results.get('vacancies'), list):
                # An explicit zero total permits an absent collection, but not an arbitrary malformed response.
                if isinstance(data.get('meta'), dict) and str(data['meta'].get('total')) == '0':
                    results = {'vacancies': []}
                else:
                    raise HHError('invalid_response', 'Неизвестная структура ответа Работа России.')
            vacancies, skipped, observed = [], 0, utc_now()
            for entry in results['vacancies'][:filters.limit]:
                try:
                    vacancies.append(map_vacancy(entry['vacancy'], observed))
                except (ValueError, TypeError, KeyError, AttributeError):
                    skipped += 1
        except HTTPError as exc:
            delay = 300
            retry = exc.headers.get('Retry-After', '') if exc.headers else ''
            if exc.code == 429 and retry.isdigit():
                delay = max(delay, int(retry))
            self.blocked_until = now + delay
            raise HHError('source_unavailable', f'Работа России вернула HTTP {exc.code}. Повтор не выполнялся.') from None
        except (URLError, TimeoutError, OSError):
            self.blocked_until = now + 60
            raise HHError('source_unavailable', 'Работа России не ответила за отведённое время. Это ошибка источника, а не отсутствие вакансий.') from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HHError('invalid_response', 'Работа России вернула некорректный JSON.') from None
        if len(self.cache) >= 20:
            self.cache.pop(next(iter(self.cache)))
        self.cache[url] = (now, copy.deepcopy(vacancies), skipped)
        return vacancies, skipped, 1


class TrudCollectionService(RSSCollectionService):
    provider = 'trudvsem_api'
    label = 'Работа России'
    success_reason = 'Вакансии Работа России сохранены с доступными описаниями. Сравнение находится на отдельной вкладке.'
    limitations = ['Источник: портал Работа России, trudvsem.ru, открытые данные Роструда.',
        'Получена одна ограниченная страница; полнота рынка, грейд и релевантность не подтверждены.',
        'Передаётся только запрос и регион. Удалёнка не выводится из графика работы.',
        'Требования извлекаются из текста требований; список skills и обязанности не означают обязательные навыки.',
        'Кеш 5 минут; повторный поиск не перезаписывает сохранённые карточки.']

    def replacement(self, old, new):
        if old.import_method != 'trudvsem_api':
            return None
        if old.source_text == new.source_text and old.source_payload_json == new.source_payload_json:
            return None
        new.vacancy_id = old.vacancy_id
        return new
