---
name: career-intake
description: "Design and implement candidate intake, career goal normalization, mandatory field validation, confirmation and exception-only review. Use for stage 1 and capabilities A1-A8."
---

# Intake и согласование цели

**Область:** A1–A8, этап 1 TO-BE. Прочитай `references/architecture/TO_BE_sequence.mmd` и `docs/CASE_DATA_CONTRACT.md`.

1. Определи структуру входа: резюме/цель/ограничения/consent. Пустое не заменяй предположениями.
2. Сформируй нормализованный CareerGoal. Извлечение из произвольного текста — через типизированный LLMProvider, с полями `value`, `source_span`, `confidence`.
3. Проверка обязательных полей — кодом. Список missing fields и причина должны быть машиночитаемыми.
4. Реализуй цикл уточнений только через настроенный уведомительный канал; если канала нет, состояние `awaiting_input`.
5. При конфликте целевой роли/уровня/ограничений — ReviewIssue консультанту. При однозначности — самостоятельное согласование кандидатом.
6. Ни при каких условиях не запускать сбор вакансий до подтверждения критериев.

**Критерии приёмки:** тесты missing fields, противоречивой цели, подтверждения/изменения версии, отсутствующего коннектора, идемпотентности уведомлений.
