---
name: candidate-profile
description: "Build evidence-based resume parsing, skill normalization, professional experience extraction and uncertainty-aware skill levels. Use for candidate branch of TO-BE stage 2, B1-B5."
---

# Анализ профиля кандидата

**Область:** B1–B5 и часть A4. Прочитай `docs/DOMAIN_EXPERTISE.md`.

1. Извлекай опыт, проекты, достижения, навыки **с цитатой из входа**. Не сочиняй метрики и длительность.
2. Нормализуй синонимы только с учетом контекста; `C++` не равен `C#`, `SQL` не доказывает уровень PostgreSQL.
3. Каждую компетенцию свяжи с одним или несколькими Evidence. Отделяй `mentioned` от `demonstrated`.
4. Уровень по умолчанию `null/unknown`. LLM может предложить preliminary уровень только с объяснением.
5. Если ключевой навык лишь не упомянут, никогда не ставь `missing`.
6. Сохраняй CandidateProfile напрямую в CaseState; CSV/XLS — исключительно экспорт.

**Критерии приёмки:** тесты упоминания без доказательств, синонимов, конфликтующих названий, повторного импорта, provenance.
