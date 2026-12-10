"""Versioned evidence coverage ranking, never a hiring probability."""
from copy import deepcopy
from .conditions import compare_conditions, extract_conditions
from .experience_matching import validate_saved_comparison
from .comparison_quality import review_comparison
from .feedback import active_feedback

VERSION = 'evidence-ranking-1'
DEFAULT_WEIGHTS = {'must': 3, 'nice': 1, 'unclear': 2, 'task': 2}


def rank_vacancies(state, weights=None):
    weights = DEFAULT_WEIGHTS if weights is None else weights
    if set(weights) != set(DEFAULT_WEIGHTS) or any(type(w) not in (int, float) or not 0 < w < 100 for w in weights.values()):
        raise ValueError('Invalid ranking weights')
    rows = []
    for original in state.vacancies:
        vacancy = deepcopy(original)
        vacancy.conditions = extract_conditions(vacancy.source_text, vacancy.source_url or vacancy.vacancy_id)
        checks = compare_conditions(vacancy, state.goal)
        conflicts = [c.field for c in checks if c.status == 'conflict']
        uncertain = [c.field for c in checks if c.status == 'unknown' and c.candidate_value]
        row = dict(vacancy_id=vacancy.vacancy_id, formula_version=VERSION, weights=dict(weights),
                   score=None, conflicts=conflicts, unknown_conditions=uncertain,
                   full=0, partial=0, unknown=0, review=0, total=0, must_full=0, must_total=0,
                   evidence=[], status='not_analyzed')
        result = vacancy.experience_comparison
        if result and state.intake and state.resume_analysis and state.goal.approved_at:
            try:
                validate_saved_comparison(vacancy, state.intake.resume_text)
            except ValueError:
                row['status'] = 'stale'
            else:
                review_comparison(vacancy)
                earned = denominator = 0
                for assessment in result.assessments:
                    claim = vacancy.understanding.claims[assessment.claim_index]
                    weight = weights['task' if claim.kind == 'task' else claim.importance]
                    status = 'review' if assessment.quality_flags or assessment.review_reasons or active_feedback(state, vacancy, assessment) else assessment.status
                    denominator += weight
                    earned += weight * {'full': 1, 'partial': 0.5}.get(status, 0)
                    row[status] += 1
                    row['total'] += 1
                    if claim.kind == 'requirement' and claim.importance == 'must':
                        row['must_total'] += 1
                        row['must_full'] += status == 'full'
                    row['evidence'].append(dict(claim_index=assessment.claim_index, text=claim.text,
                        status=status, weight=weight, vacancy_quote=claim.quote,
                        resume_quotes=assessment.resume_quotes))
                row['score'] = round(100 * earned / denominator, 1) if denominator else None
                row['status'] = 'conflict' if conflicts else 'provisional'
        rows.append(row)
    return sorted(rows, key=lambda r: (bool(r['conflicts']), r['score'] is None,
                                      -(r['score'] or 0), r['vacancy_id']))
