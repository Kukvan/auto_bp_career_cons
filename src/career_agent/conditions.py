"""Literal vacancy metadata and comparison with explicit candidate preferences."""
import re

from .state import ConditionCheck, Evidence, VacancyConditions

LABELS = {
    'income': ('уровень дохода', 'предполагаемый уровень месячного дохода', 'заработная плата', 'зарплата', 'доход', 'salary'),
    'experience': ('опыт работы', 'требуемый опыт работы', 'требуемый опыт', 'experience required'),
    'employment_type': ('тип занятости', 'занятость', 'employment type'),
    'contract_type': ('оформление', 'тип договора', 'contract type'),
    'schedule': ('график работы', 'график', 'schedule'),
    'working_hours': ('рабочие часы', 'часов в день', 'working hours'),
    'work_format': ('формат работы', 'формат', 'work format'),
    'location': ('место работы', 'регион', 'город', 'локация', 'адрес', 'location'),
}
UNSPECIFIED = re.compile(r'не указан|не раскрыт|по договор[её]нности|not (?:specified|disclosed)', re.IGNORECASE)
EMPLOYMENT = {'full': ('полная занятость', 'полная', 'full-time'),
              'part': ('частичная занятость', 'частичная', 'part-time'),
              'project': ('проектная работа', 'проектная занятость'),
              'internship': ('стажировка', 'internship')}
CONTRACTS = {'employment': ('трудовой договор',), 'civil': ('гпх', 'гражданско-правовой договор'),
             'self': ('самозанятость', 'самозанятый'), 'ip': ('ип',)}
FORMATS = {'remote': (r'удал[её]н\w*', r'remote'), 'hybrid': (r'гибрид\w*', r'hybrid'),
           'onsite': (r'офис\w*', r'на месте работодателя', r'on.?site')}
CITY_PATTERNS = {'spb': r'санкт[ -]петербург|\bспб\b|saint petersburg',
                 'moscow': r'москва|moscow|московская область', 'novosibirsk': r'новосибирск|novosibirsk'}


def _norm(value):
    return ' '.join((value or '').casefold().replace('ё', 'е').split())


def _metadata_line(line):
    for field, names in LABELS.items():
        for name in sorted(names, key=len, reverse=True):
            match = re.fullmatch(re.escape(name) + r'\s*(?::\s*(.*))?', line, re.IGNORECASE)
            if match:
                return field, (match.group(1) or '').strip()
    return None, None


def extract_conditions(text, source_id, *, source_type='manual_vacancy'):
    result = VacancyConditions(extraction_version='vacancy-conditions-1')
    lines = text.splitlines(keepends=True)
    for index, raw in enumerate(lines):
        line = raw.strip()
        field, value = _metadata_line(line)
        end = index
        if field and not value:
            following = next((j for j in range(index + 1, len(lines)) if lines[j].strip()), None)
            if following is not None:
                candidate = lines[following].strip()
                if not _metadata_line(candidate)[0] and not re.fullmatch(
                    r'требования:?|обязанности:?|условия:?|будет плюсом:?|requirements:?|nice to have:?',
                    candidate, re.IGNORECASE):
                    value, end = candidate, following
        if not field:
            if re.match(r'^(?:уровень дохода|зарплата|доход)\s+не указан', line, re.IGNORECASE):
                field, value = 'income', line
            elif any(_norm(line) == _norm(name) for names in EMPLOYMENT.values() for name in names):
                field, value = 'employment_type', line
            elif re.match(r'^(?:от\s+|до\s+)?\d', line) and re.search(r'₽|\bруб|\bRUB\b|\bUSD\b|€|\bEUR\b', line, re.IGNORECASE):
                field, value = 'income', line
        if not field or not value:
            continue
        fact = getattr(result, field)
        quote = ''.join(lines[index:end + 1]).rstrip('\r\n')
        if any(e.quote_or_span == quote for e in fact.evidence):
            continue
        if fact.status != 'not_stated' and _norm(fact.value) != _norm(value):
            fact.status, fact.value = 'conflicting', None
        elif fact.status != 'conflicting':
            fact.value = value
            fact.status = 'unspecified' if UNSPECIFIED.search(value) else 'stated'
        fact.evidence.append(Evidence(source_id=source_id, source_type=source_type,
                                      quote_or_span=quote, source_status='observed'))
    return result


def is_condition_line(line):
    """Keep job metadata out of the technology requirement matrix."""
    value = line.strip().lstrip('•*- ')
    return bool(_metadata_line(value)[0] or re.match(
        r'^(?:уровень дохода|зарплата|доход)\s+не указан', value, re.IGNORECASE)
        or any(_norm(value) == _norm(name) for names in EMPLOYMENT.values() for name in names))


def _formats(value):
    return {key for key, patterns in FORMATS.items() if any(re.search(p, value or '', re.IGNORECASE) for p in patterns)}


def _cities(value):
    return {key for key, pattern in CITY_PATTERNS.items() if re.search(pattern, value or '', re.IGNORECASE)}


def _categories(value, mapping):
    return {key for key, names in mapping.items() if any(
        re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', value or '', re.IGNORECASE) for name in names)}


def _salary_check(value, goal):
    # Never assume currency, month/year/hour or net/gross, and never convert them.
    currencies = {code for code, pattern in {'RUB': r'₽|\bруб|\bRUB\b', 'USD': r'\bUSD\b',
                                             'EUR': r'€|\bEUR\b'}.items() if re.search(pattern, value, re.IGNORECASE)}
    periods = {code for code, pattern in {'month': r'в месяц|за месяц|/мес|per month|monthly',
        'year': r'в год|за год|per year|annual', 'hour': r'в час|за час|per hour|/час'}.items()
        if re.search(pattern, value, re.IGNORECASE)}
    taxes = {code for code, pattern in {'net': r'на руки|\bnet\b', 'gross': r'до вычета налогов|\bgross\b'}.items()
             if re.search(pattern, value, re.IGNORECASE)}
    if (len(currencies) != 1 or len(periods) != 1 or len(taxes) != 1
            or not goal.salary_currency or not goal.salary_period or not goal.salary_tax_basis):
        return 'unknown', 'Для сравнения дохода нужны явно указанные валюта, период и сумма до/после налогов с обеих сторон.'
    if currencies != {goal.salary_currency.upper()} or periods != {goal.salary_period} or taxes != {goal.salary_tax_basis}:
        return 'unknown', 'Валюта, период или база до/после налогов различаются. Автоматический пересчёт не выполняется.'
    number = r'\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d{1,2})?'
    match = re.match(r'\s*(от|до)?\s*(' + number + r')(?:\s*(?:[–—-]|до)\s*(' + number + r'))?', value, re.IGNORECASE)
    if not match:
        return 'unknown', 'Сумму дохода не удалось однозначно разобрать.'
    if re.search(r'\d|\bтыс|\bмлн|^[kKmM]\b', value[match.end():].strip()):
        return 'unknown', 'В сумме есть неоднозначная запись или дополнительные числовые условия.'
    def amount(raw):
        return float(re.sub(r'[ \u00a0\u202f]', '', raw).replace(',', '.'))
    low = high = amount(match.group(2))
    if match.group(3):
        high = amount(match.group(3))
        if high < low:
            return 'unknown', 'Границы дохода противоречат друг другу.'
    elif (match.group(1) or '').casefold() == 'от':
        high = None
    elif (match.group(1) or '').casefold() == 'до':
        low = None
    if high is not None and high < goal.salary_min:
        return 'conflict', 'Верхняя граница указанного дохода ниже вашего минимума.'
    if low is not None and low >= goal.salary_min:
        return 'compatible', 'Указанный доход или нижняя граница диапазона не ниже вашего минимума.'
    return 'unknown', 'Диапазон допускает суммы ниже вашего минимума; конкретное предложение нужно уточнить.'


def compare_conditions(vacancy, goal):
    conditions = vacancy.conditions
    checks = []
    preferences = {'income': str(goal.salary_min) if goal.salary_min is not None else None,
        'experience': None, 'employment_type': goal.employment_type, 'contract_type': goal.contract_type,
        'schedule': goal.schedule, 'working_hours': goal.working_hours,
        'work_format': goal.remote_preference or goal.location, 'location': goal.location}
    for field in LABELS:
        fact, preferred = getattr(conditions, field), preferences[field]
        status, explanation = 'unknown', 'Характеристика не указана в тексте вакансии.'
        if fact.status == 'conflicting':
            explanation = 'В тексте вакансии указаны противоречащие друг другу значения.'
        elif fact.status == 'unspecified':
            explanation = 'Работодатель явно не указал значение; оно не принимается равным нулю или отказу.'
        elif fact.status == 'stated':
            if field == 'experience':
                explanation = 'Требуемый опыт сохранён. Релевантный стаж кандидата требует отдельной проверки; грейд не заменяет стаж.'
            elif not preferred:
                status, explanation = 'no_preference', 'Соответствующее предпочтение кандидата не задано.'
            elif field == 'income':
                status, explanation = _salary_check(fact.value, goal)
            elif field == 'work_format':
                allowed, offered = _formats(preferred), _formats(fact.value)
                # "City OR remote" permits an office option only in that city.
                city_or_remote = not goal.remote_preference and _cities(goal.location) and 'remote' in allowed
                if city_or_remote and offered and 'remote' not in offered:
                    cities = _cities(conditions.location.value)
                    if not cities:
                        explanation = 'Для офисного/гибридного варианта нужно уточнить город работодателя.'
                    else:
                        status = 'compatible' if cities & _cities(goal.location) else 'conflict'
                        explanation = 'Офисный/гибридный вариант сопоставлен с городом в вашей цели.'
                elif not allowed:
                    status, explanation = 'no_preference', 'Предпочтение по формату работы не задано.'
                elif offered:
                    status = 'compatible' if allowed & offered else 'conflict'
                    explanation = 'Указанный формат сопоставлен с предпочтением кандидата.'
                else:
                    explanation = 'Формат работы не удалось однозначно нормализовать.'
            elif field == 'location':
                wanted, offered = _cities(preferred), _cities(fact.value)
                if 'remote' in _formats(conditions.work_format.value):
                    explanation = 'Для удалённой работы нужно уточнить допустимую географию; адрес офиса не задаёт её автоматически.'
                elif len(wanted) == 1 and len(offered) == 1:
                    status = 'compatible' if wanted == offered else 'conflict'
                    explanation = 'Город в источнике сопоставлен с городом в вашей цели.'
                else:
                    explanation = 'Географию не удалось однозначно сопоставить.'
            else:
                mapping = EMPLOYMENT if field == 'employment_type' else CONTRACTS if field == 'contract_type' else None
                if mapping:
                    a, b = _categories(preferred, mapping), _categories(fact.value, mapping)
                elif field == 'schedule':
                    a, b = ({_norm(v)} if re.fullmatch(r'\d+\s*/\s*\d+', v.strip()) else set() for v in (preferred, fact.value))
                    a, b = {v.replace(' ', '') for v in a}, {v.replace(' ', '') for v in b}
                else:
                    a, b = ({re.sub(r'\s*(?:часов|часа|час|hours?)\s*$', '', _norm(v))}
                            if re.fullmatch(r'\d+(?:[.,]\d+)?\s*(?:часов|часа|час|hours?)?', _norm(v)) else set()
                            for v in (preferred, fact.value))
                    a, b = ({str(float(v.replace(',', '.'))) for v in group} for group in (a, b))
                if _norm(preferred) == _norm(fact.value):
                    status, explanation = 'compatible', 'Явно указанные значения совпадают.'
                elif a and b:
                    status = 'compatible' if a & b else 'conflict'
                    explanation = 'Явно указанные условия сопоставлены с предпочтением кандидата.'
                else:
                    explanation = 'Формулировки различаются; требуется уточнение без предположений.'
        checks.append(ConditionCheck(field, status, explanation, preferred, fact.value))
    return checks
