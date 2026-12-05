---
name: idp-reporting
description: "Create evidence-backed personalized development plans, educational resource constraints and reports generated from one case state. Use for TO-BE stage 5, F1-F10."
---

# IDP и отчёт

**Область:** F1–F10, этап 5 TO-BE.

1. Выбирать активности только для подтвержденных приоритетных gaps; для `unknown` прежде предложить проверку навыка, а не курс «с нуля».
2. EducationProvider даёт ресурс, URL, цену, статус доступности, дату проверки. Не выдумывать курсы и цены.
3. IDPItem: skill_id, activity, expected outcome, success_criteria, duration, cost, prerequisites, source.
4. Валидировать бюджет, время, зависимости кодом. Цикл альтернатив bounded, после лимита — исключение.
5. Генерировать отчёт и экспорт из CaseState, а не между агентами передавать таблицы.
6. Проверить источники, согласованность рекомендаций с данными, историю правок, версии файлов.

**Критерии приёмки:** невозможный бюджет, нет ресурсов, unknown gap, idp coverage, отчёт с source links, обновление после изменения case revision.
