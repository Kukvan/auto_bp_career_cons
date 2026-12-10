"""Bounded manual vacancy intake and literal requirement extraction. No network."""
import re
from dataclasses import asdict
from hashlib import sha256
from urllib.parse import urlsplit, urlunsplit

from .candidate import ALIASES
from .conditions import extract_conditions, is_condition_line
from .repository import RevisionConflict
from .rules import market_skill_frequencies
from .state import MarketSummary, Requirement, SkillDemand, Vacancy, utc_now

MAX_VACANCIES = 50
MAX_TEXT = 100_000
REQUIRED = ('требования', 'обязательные требования', 'что ожидаем', 'мы ожидаем',
            'requirements', 'required', 'must have', 'must-have')
OPTIONAL = ('будет плюсом', 'желательно', 'преимуществом будет', 'nice to have', 'nice-to-have', 'preferred')
STOP = ('обязанности', 'задачи', 'условия', 'мы предлагаем', 'responsibilities', 'benefits', 'about us')


def canonical_url(value):
    parts = urlsplit(value.strip())
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('Укажите HTTP(S)-ссылку на исходную вакансию без логина и пароля.')
    _ = parts.port  # Validate malformed ports without making a network request.
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or '/', parts.query, ''))


def _heading(line, headings):
    for heading in sorted(headings, key=len, reverse=True):
        match = re.match(r'^' + re.escape(heading) + r'\s*(?::\s*(.*)|$)', line, re.IGNORECASE)
        if match:
            return True, match.group(1) or ''
    return False, ''


def extract_requirements(text: str, url: str):
    requirements, warnings = {}, []
    section = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip().lstrip('•*- ').strip()
        if not line:
            continue
        if is_condition_line(line):
            continue
        found, content = _heading(line, REQUIRED)
        if found:
            section, line = True, content
        else:
            found, content = _heading(line, OPTIONAL)
            if found:
                section, line = False, content
            elif _heading(line, STOP)[0]:
                section = None
                continue
        if not line:
            continue
        if re.search(r'\bили\b|\bor\b|не требуется|не обязател|not required|без опыта', line, re.IGNORECASE):
            warnings.append(f'Строка {number}: альтернатива или отрицание требуют ручного уточнения; требования из строки не приняты.')
            continue
        optional_pattern = r'будет плюсом|желательно|preferred|nice.to.have|optional'
        required_pattern = r'обязател\w*|требуется|must\b|required\b'
        # Scope mixed mandatory/optional clauses independently. With no clear
        # clause boundary, mark the phrase ambiguous instead of guessing.
        mixed = re.search(optional_pattern, line, re.IGNORECASE) and re.search(required_pattern, line, re.IGNORECASE)
        clauses = re.split(r'[;,]', line) if mixed else [line]
        for clause in clauses:
            skills = [(key, names[0]) for key, names in ALIASES.items() if any(
                re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', clause, re.IGNORECASE) for name in names)]
            optional = re.search(optional_pattern, clause, re.IGNORECASE)
            required = re.search(required_pattern, clause, re.IGNORECASE)
            if optional and required:
                warnings.append(f'Строка {number}: смешанная обязательность в одной фразе; требуется уточнение.')
                continue
            basis = False if optional else True if required else section
            if basis is None:
                if skills:
                    warnings.append(f'Строка {number}: упоминание технологии вне явно обозначенных требований; обязательность не определена.')
                continue
            if not skills:
                warnings.append(f'Строка {number}: требование вне поддерживаемого словаря; исходный текст сохранён.')
            for key, label in skills:
                # A repeated optional mention must not erase a separate mandatory one.
                if key not in requirements or (basis and not requirements[key].must_have):
                    requirements[key] = Requirement(skill_id=key, label=label, match_basis='mention',
                        must_have=basis, source_text=raw.strip(), source_url=url, source_status='observed')
    if not requirements:
        warnings.append('Требования не извлечены. Используйте явные разделы «Требования:» и «Будет плюсом:».')
    if len(warnings) > 100:
        warnings = warnings[:99] + [f'Ещё {len(warnings) - 99} строк требуют проверки в исходном тексте.']
    return list(requirements.values()), warnings


def summarize_market(vacancies):
    limitations = [
        'Разбор словарный: обязанности, альтернативы и неизвестные формулировки не оцениваются семантически.',
        'Статистика относится только к добавленным вакансиям и не представляет весь рынок.']
    if any(v.import_method in ('manual', 'hh_rss_manual') for v in vacancies):
        limitations.append('Есть вакансии ручного ввода: их URL и актуальность страниц не проверены.')
    if any(v.import_method == 'hh_api' for v in vacancies):
        limitations.append('Есть вакансии официального HH API; актуальность относится к collected_at, выборка ограничена фильтрами и лимитами сбора.')
    if any(v.import_method == 'hh_rss' for v in vacancies):
        limitations.append('Есть краткие RSS-карточки без полного описания: они исключены из сравнения требований.')
    if any(v.import_method == 'trudvsem_api' for v in vacancies):
        limitations.append('Источник: портал Работа России, trudvsem.ru. Получены опубликованные API-поля; выборка ограничена поисковым запросом и лимитом.')
    employers = {v.employer_id for v in vacancies if v.employer_id}
    if len(vacancies) < 5:
        limitations.append('Малая выборка: менее 5 вакансий (эвристический порог, не статистическая гарантия).')
    if len(employers) < 2:
        limitations.append('Недостаточно разнообразия известных работодателей для обобщения спроса.')
    if any(v.extraction_warnings for v in vacancies):
        limitations.append('Есть неразобранные или неоднозначные требования; покрытие считается только по извлечённым технологиям.')
    frequencies = market_skill_frequencies([asdict(v) for v in vacancies])
    return MarketSummary(len(vacancies), len(employers), limitations,
        [SkillDemand(key, counts['unique_vacancies'], counts['known_unique_employers'])
         for key, counts in frequencies.items()])


def invalidate_comparison(state):
    state.matches = []
    state.gaps = []
    state.comparisons = []
    state.comparison_source_revision = None


class ManualVacancyService:
    def __init__(self, repository):
        self.repo = repository

    def _case(self, case_id, revision):
        state = self.repo.get(case_id)
        if state.revision != revision:
            raise RevisionConflict('Кейс изменился. Обновите страницу.')
        if not state.goal.approved_at or not state.consent.processing or state.stage not in (1, 2, 3):
            raise ValueError('Сначала подтвердите цель; импорт доступен до этапа проверки качества.')
        return state

    def add(self, case_id, revision, *, title, url, employer, text):
        if not all(isinstance(value, str) for value in (title, url, employer, text)):
            raise ValueError('Поля вакансии должны быть текстом.')
        if not title.strip() or not text.strip() or len(text) > MAX_TEXT or len(title) > 300 or len(employer) > 300 or len(url) > 2000:
            raise ValueError('Укажите название и текст вакансии до 100 000 символов.')
        state = self._case(case_id, revision)
        url = canonical_url(url)
        for old in state.vacancies:
            if old.source_url == url:
                if old.source_text == text and old.title == title.strip() and old.employer_name == employer.strip():
                    return state
                raise ValueError('Эта ссылка уже добавлена с другими данными. Используйте «Дополнить текст» у сохранённой вакансии.')
        if len(state.vacancies) >= MAX_VACANCIES:
            raise ValueError('Достигнут лимит 50 вакансий на кейс.')
        requirements, warnings = extract_requirements(text, url)
        employer_key = ' '.join(employer.casefold().split())
        state.vacancies.append(Vacancy(vacancy_id='manual-' + sha256(url.encode()).hexdigest()[:20],
            title=title.strip(), employer_name=employer.strip(), source_text=text,
            source_url=url, employer_id=('manual-' + sha256(employer_key.encode()).hexdigest()[:20]) if employer_key else None,
            collected_at=utc_now(), source_status='unverified', requirements=requirements,
            extraction_warnings=warnings, import_method='manual', conditions=extract_conditions(text, url)))
        state.market_summary = summarize_market(state.vacancies)
        invalidate_comparison(state)
        state.stage = 2
        return self.repo.save(state, revision, f'vacancy-added-{revision}')

    def remove(self, case_id, revision, vacancy_id):
        state = self._case(case_id, revision)
        if not any(v.vacancy_id == vacancy_id for v in state.vacancies):
            raise ValueError('Вакансия не найдена.')
        state.vacancies = [v for v in state.vacancies if v.vacancy_id != vacancy_id]
        state.market_summary = summarize_market(state.vacancies)
        invalidate_comparison(state)
        state.stage = 2
        return self.repo.save(state, revision, f'vacancy-removed-{revision}')

    def update_text(self, case_id, revision, vacancy_id, text):
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise ValueError('Укажите полный текст вакансии до 100 000 символов.')
        state = self._case(case_id, revision)
        vacancy = next((v for v in state.vacancies if v.vacancy_id == vacancy_id and v.import_method in ('manual', 'hh_rss', 'hh_rss_manual')), None)
        if vacancy is None:
            raise ValueError('Ручная вакансия не найдена.')
        if vacancy.source_text == text:
            return state
        if vacancy.import_method in ('hh_rss', 'hh_rss_manual'):
            vacancy.import_method = 'hh_rss_manual'
            vacancy.source_status = 'unverified'
        vacancy.source_text = text
        vacancy.understanding = None
        vacancy.experience_comparison = None
        vacancy.collected_at = utc_now()
        vacancy.requirements, vacancy.extraction_warnings = extract_requirements(text, vacancy.source_url)
        vacancy.conditions = extract_conditions(text, vacancy.source_url)
        state.market_summary = summarize_market(state.vacancies)
        invalidate_comparison(state)
        state.stage = 2
        return self.repo.save(state, revision, f'vacancy-text-updated-{revision}')
