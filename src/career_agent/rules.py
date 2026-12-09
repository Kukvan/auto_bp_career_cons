"""Deterministic, audited matching rules. Unmentioned skills MUST remain unknown."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

VALID_MATCHES = {"full", "partial", "missing", "unknown"}


def canonical_skill_id(value: str) -> str:
    """Only deterministic normalization; semantic mapping belongs to a verified adapter."""
    return " ".join(value.strip().casefold().replace("_", " ").split())


def deduplicate_vacancies(vacancies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Exact dedup only. Semantic similarity must be evaluated separately."""
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for vacancy in vacancies:
        key = str(vacancy.get("source_id") or vacancy.get("url") or vacancy["vacancy_id"])
        if key in seen:
            continue
        seen.add(key)
        result.append(vacancy)
    return result


def match_one(candidate_skills: dict[str, dict[str, Any]], requirement: dict[str, Any]) -> dict[str, Any]:
    """Match confirmed candidate skill evidence with a structured requirement.

    This is not a semantic/LLM classifier; aliases must be resolved upstream.
    """
    skill_id = canonical_skill_id(requirement["skill_id"])
    min_level = requirement.get("min_level")
    profile = candidate_skills.get(skill_id)
    proof = (profile or {}).get("evidence") or []
    explicit_absence = bool((profile or {}).get("explicit_absence", False))
    level = (profile or {}).get("level")

    if explicit_absence and level is not None:
        raise ValueError(f"Conflicting evidence for {skill_id}: absence + level")
    if explicit_absence:
        status, reason = "missing", "explicitly_confirmed_absence"
    elif requirement.get('match_basis') == 'mention':
        status, reason = ('full', 'literal_technology_mention') if proof else ('unknown', 'insufficient_confirmed_evidence')
    elif profile is None or level is None or not proof:
        status, reason = "unknown", "insufficient_confirmed_evidence"
    elif min_level is None:
        status, reason = "unknown", "requirement_level_unspecified"
    elif int(level) >= int(min_level):
        status, reason = "full", "confirmed_level_meets_requirement"
    else:
        status, reason = "partial", "confirmed_level_below_requirement"
    assert status in VALID_MATCHES
    return {
        "skill_id": skill_id,
        "required": bool(requirement.get("required", True)),
        "required_level": min_level,
        "candidate_level": level,
        "status": status,
        "reason": reason,
        "sources": [e.get("source", "unknown_source") for e in proof],
    }


def summarize_vacancy(candidate_skills: list[dict[str, Any]], vacancy: dict[str, Any]) -> dict[str, Any]:
    by_id = {canonical_skill_id(s["skill_id"]): s for s in candidate_skills}
    matches = [match_one(by_id, req) for req in vacancy.get("requirements", [])]
    must = [m for m in matches if m["required"]]
    def coverage(items: list[dict[str, Any]]) -> dict[str, Any]:
        full = sum(m["status"] == "full" for m in items)
        unknown = sum(m["status"] == "unknown" for m in items)
        return {
            "numerator": full, "denominator": len(items),
            "full_fraction": round(full / len(items), 4) if items else None,
            "unknown_count": unknown,
        }
    return {
        "vacancy_id": vacancy["vacancy_id"],
        "matches": matches,
        "coverage_all": coverage(matches),
        "coverage_must_have": coverage(must),
    }


def aggregate_gaps(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    gaps: dict[str, dict[str, Any]] = {}
    for result in results:
        for match in result["matches"]:
            if match["status"] == "full":
                continue
            sid = match["skill_id"]
            if sid not in gaps:
                gaps[sid] = {
                    "skill_id": sid,
                    "types": set(),
                    "vacancy_ids": set(),
                    "required_in": 0,
                    "verification_required": False,
                }
            gap = gaps[sid]
            gap["types"].add({"unknown":"not_verified", "missing":"missing_skill", "partial":"insufficient_level"}[match["status"]])
            gap["vacancy_ids"].add(result["vacancy_id"])
            if match["required"]:
                gap["required_in"] += 1
            if match["status"] == "unknown":
                gap["verification_required"] = True
    return [
        {**g, "types": sorted(g["types"]), "vacancy_ids": sorted(g["vacancy_ids"])}
        for g in sorted(gaps.values(), key=lambda x: (-x["required_in"], x["skill_id"]))
    ]


def market_skill_frequencies(vacancies: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Frequency counts distinct vacancies and distinct employers; missing employer is not invented."""
    vacancies_by_skill: dict[str, set[str]] = defaultdict(set)
    employers_by_skill: dict[str, set[str]] = defaultdict(set)
    for vacancy in vacancies:
        for req in vacancy.get("requirements", []):
            sid = canonical_skill_id(req["skill_id"])
            vacancies_by_skill[sid].add(vacancy["vacancy_id"])
            if vacancy.get("employer_id"):
                employers_by_skill[sid].add(vacancy["employer_id"])
    return {
        sid: {"unique_vacancies": len(vacancies_by_skill[sid]),
              "known_unique_employers": len(employers_by_skill[sid])}
        for sid in sorted(vacancies_by_skill)
    }
