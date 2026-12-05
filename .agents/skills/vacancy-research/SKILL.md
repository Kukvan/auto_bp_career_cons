---
name: vacancy-research
description: "Implement vacancy search provider interfaces, bounded iteration, deduplication, sampling checks, requirement extraction and market demand metrics. Use for market branch of TO-BE stage 2, C1-C10."
---

# Исследование рынка труда

**Область:** C1–C10. Прочитай `docs/DOMAIN_EXPERTISE.md` и `docs/CASE_DATA_CONTRACT.md`.

1. Сначала интерфейс VacancyProvider и offline fake, потом реальный разрешённый API.
2. Не обходи антибот-защиту и не подменяй реальные результаты придуманными объявлениями.
3. Собирай URL, timestamps, исходные descriptions, employer id, salary/geo/level если доступны.
4. Точные дубликаты — deterministic ID/URL; семантические похожие записи не сливай без confidence и review при риске.
5. Извлекай requirements с source snippets, классифицируй must/nice. Не считай `preferred` must-have.
6. Повторный поиск: max attempts и stop reason. При малой/смещённой выборке сохраняй uncertainty и предупреждение.
7. Статистика — знаменатели, отдельные unique vacancies и employers; все рассчитывается кодом.

**Критерии приёмки:** дубликаты, несколько объявлений одного работодателя, недоступность платформы, лимит поиска, источник каждого requirement.
