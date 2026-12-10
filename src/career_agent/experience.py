"""Lossless experience source capture; a conservative adapter for dated layouts.

Supported layout: experience heading, then repeating role/company/date/paragraphs.
All data and numeric notation are copied from source, never generated or rounded.
Unrecognized layouts retain the complete source section for human inspection.
"""
import re
from dataclasses import dataclass

from .state import ResumeAchievement, ResumeExperience

EXPERIENCE_VERSION = 'experience-source-1'
START_HEADINGS = {'опыт', 'опыт работы', 'профессиональный опыт', 'experience',
                  'work experience', 'professional experience', 'employment history'}
END_HEADINGS = {'о себе', 'обо мне', 'технологии', 'навыки', 'ключевые навыки',
                'образование', 'проекты', 'портфолио', 'сертификаты', 'языки',
                'about me', 'summary', 'skills', 'technical skills', 'education',
                'projects', 'certifications', 'languages'}
DATE_RANGE = re.compile(
    r'(?<!\d)(?:0?[1-9]|1[0-2])[/.]\d{4}\s*[–—-]\s*'
    r'(?:(?:0?[1-9]|1[0-2])[/.]\d{4}|настоящее время|по настоящее время|н\.?\s*в\.?|present|current)',
    re.IGNORECASE)


@dataclass
class ExperienceSource:
    text: str = ''
    start: int | None = None
    end: int | None = None
    entries: list[ResumeExperience] | None = None


def _heading(line):
    return line.strip().rstrip(':').casefold()


def extract_experience_source(resume: str) -> ExperienceSource:
    lines = []
    offset = 0
    for raw in resume.splitlines(keepends=True):
        if raw.strip():
            # Keep original coordinates, including CRLF and indentation.
            start = offset + len(raw) - len(raw.lstrip())
            text = raw.strip()
            lines.append((text, start, start + len(text)))
        offset += len(raw)
    heading_index = next((i for i, (text, _, _) in enumerate(lines)
                          if _heading(text) in START_HEADINGS), None)
    if heading_index is None:
        return ExperienceSource()
    stop_index = next((i for i in range(heading_index + 1, len(lines))
                       if _heading(lines[i][0]) in END_HEADINGS), len(lines))
    start = lines[heading_index][2]
    end = lines[stop_index][1] if stop_index < len(lines) else len(resume)
    source = ExperienceSource(resume[start:end], start, end)
    content = lines[heading_index + 1:stop_index]
    dated = [(i, DATE_RANGE.search(line[0])) for i, line in enumerate(content)
             if DATE_RANGE.search(line[0])]
    if not dated:
        return source
    headers = []
    for i, match in dated:
        if i < 2 or (headers and i - 2 <= headers[-1][1]):
            return source
        role, company = content[i - 2][0], content[i - 1][0]
        # Reject ambiguous paragraphs masquerading as headers. Do not silently
        # attach achievements from a previous employer to a guessed record.
        if any(len(value) > 120 or value.endswith(('.', '!', '?')) for value in (role, company)):
            return source
        headers.append((i - 2, i, match.group()))
    # A supported layout must account for the start of the entire section.
    if headers[0][0] != 0:
        return source
    entries = []
    for n, (header_index, date_index, period) in enumerate(headers):
        next_header = headers[n + 1][0] if n + 1 < len(headers) else len(content)
        block_start = content[header_index][1]
        block_end = content[next_header][1] if next_header < len(content) else end
        achievements = [ResumeAchievement(text=text, evidence_quote=text,
                            source_start=line_start, source_end=line_end)
                        for text, line_start, line_end in content[date_index + 1:next_header]]
        block = resume[block_start:block_end]
        entries.append(ResumeExperience(role=content[header_index][0],
            organization=content[header_index + 1][0], period=period,
            evidence_quote=block, source_text=block, source_start=block_start,
            source_end=block_end, achievements=achievements, extraction_method='source_layout'))
    source.entries = entries
    return source
