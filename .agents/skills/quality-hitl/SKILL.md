---
name: quality-hitl
description: "Design quality validation, uncertainty scoring, risk-based human review, technical expert escalation and bounded reprocessing. Use for TO-BE stage 4, E1-E11."
---

# Контроль качества и Human-in-the-loop

**Область:** E1–E11. Human-in-the-loop только по исключениям; не возвращай 10 обязательных проверок консультанта.

1. Два независимых канала QA: deterministic invariants и content consistency (AI + evidence).
2. Единый ReviewIssue: type/severity/related_ids/provenance/reason/owner/status/decision.
3. Правила эскалации: конфликт цели, необоснованный must-have вывод, спорная техническая компетенция, дефект выборки, невозможный IDP, содержательное возражение.
4. Автоматически исправлять лишь структурные и расчетные ошибки. Никогда не «исправлять» доказательства путем выдумывания.
5. Пересчитывать зависимые данные по изменению версии. Циклы ограничены retry budget, stale responses игнорировать по revision.
6. При недоступном эксперте — `needs_review` / `blocked`, не `completed`.

**Критерии приёмки:** review-gating, отказ от auto-approval рисковых выводов, максимальное число повторов, audit trail, повторный запуск после решения.
