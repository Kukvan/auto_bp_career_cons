# Задание для Codex

Ты работаешь над проектом Career Development AI Agent. Сначала прочитай `AGENTS.md`, `references/architecture/TO_BE_sequence.mmd`, `references/architecture/SKILL_GRAPH.mmd`, `references/architecture/SKILL_CATALOG_55.md`, `references/source/automation_analysis_51.md`, `docs/DOMAIN_EXPERTISE.md` и `docs/IMPLEMENTATION_PLAN.md`.

Цель — реализовать **работающего** агента, следующего 6-этапной TO-BE, а не 13 шагам AS-IS. В репозитории уже есть тестируемый offline-скелет с синтетическим примером — проверь его тестами и не выдавай за production.

Начни с первого инженерного этапа: спроектируй и реализуй типизированный единый CaseState (признаки источника, evidence, status, uncertainty, revisions, HITL events); обеспечь устойчивое сохранение, миграцию данных и тесты. Затем выдели протоколы LLMProvider, VacancyProvider, EducationProvider, NotificationProvider, HumanReviewGateway, DocumentRenderer; создай offline fake-адаптеры для тестирования.

После этого последовательно реализуй (1) intake и согласование; (2) независимые concurrent candidate_profile и market_pipeline; (3) deterministic matching/coverage/gaps; (4) quality/HITL, bounded retries; (5) IDP/report; (6) consented issue/feedback/version/archive. Для каждого этапа предоставляй реалистичный working vertical slice, проверяемые контракты, unit/integration тесты и прогресс в IMPLEMENTATION_PLAN.md.

Важно: никаких CRM, никаких таблиц как шины данных, никаких выдуманных источников и уровней; отсутствие навыка в тексте резюме — `unknown`, пока не подтверждено иное; внешние вызовы/отправки только при разрешённых настройках. Не задавай вопросов для деталей, которые уже определены в исходных материалах. Для неизвестных API и правил сделай явный интерфейс и укажи блокер.

Сейчас: покажи короткий план реализации, запусти существующие тесты, устрани обнаруженные дефекты и возьми первую задачу из roadmap. Реализуй и протестируй изменения.
