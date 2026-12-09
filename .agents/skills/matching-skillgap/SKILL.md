---
name: matching-skillgap
description: "Implement deterministic requirement matching, missing-vs-unknown logic, coverage, Skill Gap classification and auditable prioritization. Use for TO-BE stage 3, D1-D7."
---

# Matching и Skill Gap

**Область:** D1–D7. Прочитай `docs/CASE_DATA_CONTRACT.md`.

1. На входе структурированные требования и компетенции, а не freeform копии из Excel.
2. Семантическая связка skill_id может быть интеллектуальной, но сравнение подтвержденных уровней — детерминированное.
3. Статусы `full`, `partial`, `missing`, `unknown`. Неупомянутый навык = `unknown`. `missing` требует **явного основания** отсутствия.
4. Расчет `coverage = full/total` публикуй вместе со знаменателем, unknown_count и правилами учета; must-have отдельно.
5. Skill gaps: `missing_skill`, `insufficient_level`, `not_verified`; severity отдельно от типа gap.
6. Ранжирование — configurable weights, версия формулы и traceable evidence. Не выдавай вес за рыночный факт.

**Критерии приёмки:** тесты unknown, explicit absent, разные уровни, must-have weighting, пустой знаменатель, отсутствующий provenance.
