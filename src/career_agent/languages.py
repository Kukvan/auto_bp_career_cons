"""Natural-language proficiency explicitly declared in a resume, not inferred."""
import re

from .state import Evidence, ResumeLanguage

LANGUAGES = {
    'english': ('Английский', 'English'), 'russian': ('Русский', 'Russian'),
    'german': ('Немецкий', 'German', 'Deutsch'), 'french': ('Французский', 'French'),
    'spanish': ('Испанский', 'Spanish'), 'chinese': ('Китайский', 'Chinese', 'Mandarin'),
    'japanese': ('Японский', 'Japanese'), 'italian': ('Итальянский', 'Italian'),
    'korean': ('Корейский', 'Korean'), 'portuguese': ('Португальский', 'Portuguese'),
    'arabic': ('Арабский', 'Arabic'),
}
PROFICIENCY = re.compile(
    r'(?<!\w)(?:[ABC][12]\+?|родной|свободное владение|базовый|разговорный|'
    r'начальный|средний|продвинутый|native|fluent|upper[- ]intermediate|'
    r'pre[- ]intermediate|intermediate|advanced|beginner|elementary)(?!\w)', re.IGNORECASE)


def language_id(label: str) -> str | None:
    value = ' '.join(label.casefold().split()).removesuffix(' язык')
    return next((key for key, names in LANGUAGES.items()
                 if value in (key, *(name.casefold() for name in names))), None)


def extract_languages(resume: str, source_id: str):
    result = {}
    levels = {}
    for raw in resume.splitlines():
        line = raw.strip()
        for key, names in LANGUAGES.items():
            aliases = '|'.join(re.escape(name) for name in names)
            match = re.match(r'^(?:[-•]\s*)?(?:' + aliases + r')(?:\s+язык)?(?=$|[\s:—–()/-])',
                             line, re.IGNORECASE)
            if not match:
                continue
            level = PROFICIENCY.search(line[match.end():])
            entry = result.setdefault(key, ResumeLanguage(key, names[0]))
            if level:
                value = level.group()
                value = value.upper() if re.fullmatch(r'[ABC][12]\+?', value, re.IGNORECASE) else value
                levels.setdefault(key, {})[value.casefold()] = value
            if not any(e.quote_or_span == line for e in entry.evidence):
                entry.evidence.append(Evidence(source_id=source_id, source_type='resume',
                                              quote_or_span=line, source_status='observed'))
    warnings = []
    for key, entry in result.items():
        values = levels.get(key, {})
        if len(values) == 1:
            entry.proficiency = next(iter(values.values()))
        elif len(values) > 1:
            warnings.append(f'{entry.label}: в резюме указаны разные уровни; требуется уточнение.')
    return list(result.values()), warnings
