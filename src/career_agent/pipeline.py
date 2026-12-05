"""A deterministic offline demonstration of the six-stage TO-BE structure.

This does NOT run real resume parsing, vacancy search, AI inference, notifications,
consent collection, human-review workflow or educational recommendations.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .rules import aggregate_gaps, deduplicate_vacancies, market_skill_frequencies, summarize_vacancy
from .repository import CaseRepository
from .state import migrate_case


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _event(state: dict[str, Any], stage: int, code: str, detail: str) -> None:
    state["events"].append({"time": utc_now(), "stage": stage, "code": code, "detail": detail})


def build_demo_state(payload: dict[str, Any]) -> dict[str, Any]:
    """Local-only demo; not a production agent pipeline."""
    if not payload.get("case_id"):
        raise ValueError("Missing case_id")
    goal = payload.get("goal", {})
    if not goal.get("target_role"):
        raise ValueError("Missing goal.target_role")
    if goal.get("approved") is not True:
        raise ValueError("Goal must be explicitly approved for analysis")

    state: dict[str, Any] = {
        "schema_version": "demo-1", "case_id": payload["case_id"],
        "revision": 1, "created_at": utc_now(),
        "status": "analyzing", "mode": "offline_demo",
        "goal": copy.deepcopy(goal), "events": [], "issues": [],
    }
    _event(state, 1, "intake", "Goal was pre-approved in synthetic fixture; no real user consent")

    # Stage 2: in real implementation candidate and market run concurrently.
    # Here input has pre-structured skills/requirements: NO LLM inference or web calls.
    skills = copy.deepcopy(payload.get("candidate", {}).get("skills", []))
    vacancies = deduplicate_vacancies(copy.deepcopy(payload.get("vacancies", [])))
    state["candidate_profile"] = {"skills": skills}
    state["market"] = {
        "vacancies": vacancies, "frequencies": market_skill_frequencies(vacancies),
        "sampling_warning": "Synthetic selection; not a representative labor-market sample",
    }
    _event(state, 2, "parallel_placeholder", "Pre-structured demo input: live parallel providers NOT implemented")

    # Stage 3: deterministic calculations that are valid for pre-structured inputs.
    matches = [summarize_vacancy(skills, vacancy) for vacancy in vacancies]
    gaps = aggregate_gaps(matches)
    state["matching"] = {"by_vacancy": matches}
    state["skill_gaps"] = gaps
    _event(state, 3, "matching", "Deterministic coverage and gap classification")

    # Stage 4: no invented human decision; unresolved evidence creates an open issue.
    for gap in gaps:
        if gap["verification_required"]:
            state["issues"].append({
                "type": "insufficient_evidence", "severity": "medium",
                "skill_id": gap["skill_id"], "status": "open",
                "reason": "Skill not verified: do not infer missing competency",
            })
    if not vacancies:
        state["issues"].append({"type":"vacancy_data_missing", "severity":"high", "status":"open"})
    _event(state, 4, "quality_gate", f"{len(state['issues'])} unresolved issues")

    # Stage 5: only an auditably limited report draft. No fabricated course links.
    state["idp"] = {"status": "not_generated", "reason": "EducationProvider not configured"}
    state["report"] = {"status": "draft", "requires_review": bool(state["issues"])}
    _event(state, 5, "report_draft", "Generated transparent offline demonstration draft")

    # Stage 6: no notification or final approval is simulated.
    state["status"] = "needs_review" if state["issues"] else "draft_ready"
    _event(state, 6, "no_delivery", "No sending, archiving or candidate confirmation in demo")
    return state


def render_markdown(state: dict[str, Any]) -> str:
    lines = [
        f"# Демонстрационный отчёт: {state['case_id']}", "",
        "**Режим: OFFLINE DEMO. Реальные вакансии, LLM-оценки, выдача кандидату и IDP не выполнялись.**", "",
        f"Целевая роль: **{state['goal']['target_role']}**", "",
        "## Соответствие по синтетическим вакансиям", "",
        "| ID | Полное покрытие | Must-have покрытие | Неопределенные требования |",
        "|---|---:|---:|---:|",
    ]
    for result in state["matching"]["by_vacancy"]:
        ca = result["coverage_all"]
        cm = result["coverage_must_have"]
        lines.append(f"| {result['vacancy_id']} | {ca['numerator']}/{ca['denominator']} | {cm['numerator']}/{cm['denominator']} | {ca['unknown_count']} |")
    lines += ["", "## Skill gaps и неопределенности", ""]
    for gap in state["skill_gaps"]:
        lines.append(f"- **{gap['skill_id']}**: {', '.join(gap['types'])}; вакансии {', '.join(gap['vacancy_ids'])}; требуется проверка: {'да' if gap['verification_required'] else 'нет'}")
    if not state["skill_gaps"]:
        lines.append("В демонстрационной выборке пробелов не обнаружено; это не подтверждает полное соответствие рынку.")
    lines += ["", "## Открытые вопросы", ""]
    for issue in state["issues"]:
        lines.append(f"- {issue['type']}: {issue.get('skill_id','общий')} ({issue['status']})")
    if not state["issues"]:
        lines.append("Нет открытых вопросов по демо-правилам; экспертная проверка не выполнялась.")
    lines += ["", "## Ограничения", "", "- Данные синтетические и заранее структурированы.", "- Выборка не репрезентативна для всего рынка.", "- План обучения не формировался: EducationProvider не подключен.", "- Это черновик, не завершённая карьерная консультация.", ""]
    return "\n".join(lines)


def run_demo(input_path: Path, out_dir: Path) -> tuple[Path, Path]:
    import re
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    state = build_demo_state(payload)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', state['case_id']):
        raise ValueError('Demo case_id must be a safe filename identifier')
    out_dir.mkdir(parents=True, exist_ok=True)
    repository = CaseRepository(out_dir / 'cases.sqlite3')
    typed = migrate_case(state)
    # A demo invocation creates a case; existing cases require an explicit revision.
    saved = repository.save(typed, expected_revision=0, event_id='demo-import')
    state_path = out_dir / f"{state['case_id']}_case_state.json"
    report_path = out_dir / f"{state['case_id']}_draft_report.md"
    state_path.write_text(json.dumps(saved.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.write_text(render_markdown(json.loads(saved.legacy_snapshot_json)), encoding="utf-8")
    return state_path, report_path
