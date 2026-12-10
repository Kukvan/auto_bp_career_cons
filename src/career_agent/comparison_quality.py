"""Conservative review flags, not automatic corrections to semantic facts."""
import re

from .candidate import ALIASES
from .state import utc_now

QUALITY_VERSION = 'comparison-quality-1'
ABSTRACT = {'nlp', 'rag', 'llm', 'bm25', 'bert', 'sbert', 'hdbscan'}
LIMITATION = re.compile(
    r'не\s+(?:указан|подтвержд|описан|раскрыт|перечислен)|нет\s+(?:явн|прям|подтвержд)|'
    r'не\s+видно|косвенн|лишь\s+(?:част|упомин)|только\s+(?:част|упомин)|'
    r'not\s+(?:specified|confirmed|stated|documented)|indirect', re.I)
ACTION = re.compile(r'разработ|реализ|дообуч|обучал|обучил|настро|внедр|постро|'
    r'оптимиз|проектир|использ|работал|создал|создавал|развернул|deploy|train|develop|implement|built|fine.tun', re.I)
EXPERIENCE = re.compile(r'опыт|владени|уверенн|эксперт|глубок|продакшен|production|experience|proficien', re.I)


def mentioned_tools(text):
    return {key for key, names in ALIASES.items() if key not in ABSTRACT and any(
        re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', text, re.I) for name in names)}


def tool_versions(text, tool):
    return [(tuple(map(int, match[1].split('.'))), bool(match[2])) for name in ALIASES[tool]
        for match in re.finditer(r'(?<!\w)' + re.escape(name) + r'\s*(\d+(?:\.\d+)*)(\+)?(?!\w|\.\d)', text, re.I)]


def version_compatible(offered, required, at_least):
    if not at_least:
        return offered[:len(required)] == required
    if len(offered) < len(required):
        return False
    length = max(len(offered), len(required))
    return offered + (0,) * (length-len(offered)) >= required + (0,) * (length-len(required))


def review_comparison(vacancy):
    comparison = vacancy.experience_comparison
    if not comparison or not vacancy.understanding:
        return
    for row in comparison.assessments:
        flags = []
        claim = vacancy.understanding.claims[row.claim_index]
        requirement = claim.text + '\n' + claim.quote
        cited = '\n'.join(row.resume_quotes)
        required_tools, cited_tools = mentioned_tools(requirement), mentioned_tools(cited)
        if row.status == 'full' and LIMITATION.search(row.explanation):
            flags.append('Статус «подтверждается» противоречит оговоркам в объяснении модели.')
        if row.status in ('full', 'partial') and required_tools and not required_tools.intersection(cited_tools):
            flags.append('В приведённых цитатах нет ни одного прямо названного инструмента из требования; смежная технология не подтверждает его применение.')
        if row.status == 'full':
            if re.search(r'опыт[^\n]{0,80}\d+\s*(?:год|лет)', requirement, re.I) and not re.search(
                    r'\d+\s*(?:год|лет)|\d{2}[./]\d{4}|\d{4}\s*[–—-]\s*\d{4}', cited, re.I):
                flags.append('Числовое требование стажа не подкреплено длительностью или периодами работы в приведённых цитатах.')
            if required_tools - cited_tools:
                flags.append('Цитаты не подтверждают все явно перечисленные инструменты. Полное подтверждение всего пункта требует проверки.')
            for tool in sorted(required_tools):
                for version, minimum in set(tool_versions(requirement, tool)):
                    available = tool_versions(cited, tool)
                    if not any(version_compatible(other, version, minimum) for other, _ in available):
                        flags.append('Не подтверждена требуемая версия ' + ALIASES[tool][0] + ' ' + '.'.join(map(str, version)) + ('+' if minimum else '') + ' в цитатах резюме.')
            if EXPERIENCE.search(requirement) and required_tools:
                grounded = [quote for quote in row.resume_quotes if mentioned_tools(quote).intersection(required_tools)]
                if grounded and not any(ACTION.search(quote) for quote in grounded):
                    flags.append('Приведено упоминание инструмента без описания его применения. Это не подтверждает уверенное владение или практический опыт.')
        if row.status in ('full', 'partial') and re.search(r'\bили\b|\bor\b', requirement, re.I):
            flags.append('В требовании есть альтернативы. Проверьте, какая из них подтверждена и не объединены ли они в обязательный набор.')
        row.quality_flags = list(dict.fromkeys(flags))
    comparison.quality_version = QUALITY_VERSION
    comparison.quality_checked_at = utc_now()
