"""Technology mention comparison, not a proficiency or employability score."""
from copy import deepcopy

from .candidate import TAXONOMY_VERSION, normalize_skill, _literal_skill_quote
from .conditions import compare_conditions, extract_conditions
from .market import summarize_market
from .repository import RevisionConflict
from .rules import summarize_vacancy
from .state import Competency, Coverage, Evidence, Gap, Match, VacancyComparison


def compare_case(state):
    if not state.resume_analysis or not state.intake or not state.goal.approved_at:
        raise ValueError('Сначала подтвердите цель и выполните анализ резюме.')
    if not state.vacancies:
        raise ValueError('Добавьте хотя бы одну вакансию.')
    if not any(v.import_method != 'hh_rss' for v in state.vacancies):
        raise ValueError('Добавьте полный текст хотя бы одной RSS-вакансии перед сравнением.')
    skills = {}
    for existing in state.competencies:
        skill = deepcopy(existing)
        skill.skill_id = normalize_skill(skill.label or skill.skill_id)
        if skill.skill_id in skills:
            skills[skill.skill_id].evidence.extend(skill.evidence)
        else:
            skills[skill.skill_id] = skill
    state.matches, state.gaps, state.comparisons = [], [], []
    gaps = {}
    for vacancy in state.vacancies:
        if vacancy.import_method == 'hh_rss':
            continue
        source_type = 'trudvsem_api_rendered' if vacancy.import_method == 'trudvsem_api' else 'hh_api_rendered' if vacancy.import_method == 'hh_api' else 'manual_vacancy'
        vacancy.conditions = extract_conditions(vacancy.source_text,
            'https://api.hh.ru/vacancies/' + vacancy.provider_vacancy_id if vacancy.import_method == 'hh_api'
                and vacancy.provider_vacancy_id else vacancy.source_url or vacancy.vacancy_id,
            source_type=source_type)
        for requirement in vacancy.requirements:
            if (requirement.match_basis != 'mention' or not requirement.source_text
                    or not requirement.source_url or requirement.source_status != 'observed'):
                raise ValueError('Сравнение требует упоминаний технологий с исходным текстом и ссылкой.')
            skill = skills.get(requirement.skill_id)
            if skill and skill.explicit_absence:
                continue
            quote = _literal_skill_quote(state.intake.resume_text, requirement.skill_id,
                                         requirement.label or requirement.skill_id)
            if quote:
                # The LLM may omit a technology that appears in the source.
                skill = skills.setdefault(requirement.skill_id,
                    Competency(requirement.skill_id, label=requirement.label))
                proof = Evidence(source_id=state.intake.source_id, source_type='resume',
                                 quote_or_span=quote, source_status='observed')
                if not any(e.quote_or_span == quote for e in skill.evidence):
                    skill.evidence.append(proof)
                skill.assessment_status = 'observed'
                skill.level = None
        candidate = [{'skill_id': s.skill_id, 'level': None, 'explicit_absence': s.explicit_absence,
                      'evidence': [{'source': e.source_id} for e in s.evidence]
                      if s.assessment_status in ('observed', 'expert_verified') or s.explicit_absence else []}
                     for s in skills.values()]
        result = summarize_vacancy(candidate, {'vacancy_id': vacancy.vacancy_id,
            'requirements': [{'skill_id': r.skill_id, 'required': r.must_have, 'match_basis': 'mention'}
                             for r in vacancy.requirements]})
        by_id = {r.skill_id: r for r in vacancy.requirements}
        for row in result['matches']:
            requirement = by_id[row['skill_id']]
            state.matches.append(Match(vacancy.vacancy_id, row['skill_id'], status=row['status'],
                must_have=requirement.must_have, justification=row['reason'],
                sources=list(dict.fromkeys(row['sources'] + [requirement.source_url])),
                formula_version=f'mention-1/{TAXONOMY_VERSION}', match_basis='mention'))
            if row['status'] != 'full':
                gap = gaps.setdefault(row['skill_id'], Gap(row['skill_id']))
                gap_type = 'missing_skill' if row['status'] == 'missing' else 'not_verified'
                if gap_type not in gap.types:
                    gap.types.append(gap_type)
                gap.affected_vacancies.append(vacancy.vacancy_id)
                gap.evidence.append(Evidence(source_id=vacancy.vacancy_id,
                    source_type=source_type,
                    quote_or_span=requirement.source_text, source_status='observed'))
        def coverage(data):
            return Coverage(data['numerator'], data['denominator'], data['unknown_count'])
        state.comparisons.append(VacancyComparison(vacancy.vacancy_id,
            coverage(result['coverage_all']), coverage(result['coverage_must_have']),
            condition_checks=compare_conditions(vacancy, state.goal)))
    state.competencies = list(skills.values())
    state.gaps = list(gaps.values())
    state.market_summary = summarize_market(state.vacancies)
    state.comparison_source_revision = state.revision
    state.stage = 3
    return state


class MatchingService:
    def __init__(self, repository):
        self.repo = repository

    def compare(self, case_id, revision):
        state = self.repo.get(case_id)
        if state.revision != revision:
            raise RevisionConflict('Кейс изменился. Обновите страницу.')
        if not state.consent.processing or state.stage not in (1, 2, 3):
            raise ValueError('Сравнение доступно до этапа проверки качества.')
        compare_case(state)
        return self.repo.save(state, revision, f'technology-comparison-{revision}')
