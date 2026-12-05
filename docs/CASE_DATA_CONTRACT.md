# Единое состояние кейса: проект контракта данных

Не использовать XLS/DOC как механизм связи между агентами. Все компоненты читают/изменяют типизированный state и сохраняют версию/аудит. Таблицы/документы генерируются только для выдачи.

## Минимальные сущности

P0 реализует ядро в `src/career_agent/state.py` (schema_version `1`).
`decode_case` строго проверяет JSON; `migrate_case` принимает только `1` и
`demo-1`. Неизвестная версия отклоняется. `CaseState.to_dict()` повторно
валидирует объект перед сохранением. Конструкторы dataclass сами по себе
не являются границей валидации.

`CaseRepository(path).save(state, expected_revision, event_id)` возвращает
новую копию состояния. `expected_revision=0` означает создание, дальнейшие
записи требуют последней ревизии. Повтор с тем же event_id и тем же запросом
возвращает первоначальный результат; другое содержимое даёт EventConflict.
`get(case_id, revision)` читает исторический снимок, `append_event` идемпотентен.
Ошибки записи откатывают и снимок, и событие. Это журнал снимков, не event sourcing:
бизнес-операции не восстанавливаются исполнением audit metadata.

HITL-решение включает actor_id, decided_at, rationale, affected_fields и outcome;
проверка подлинности исполнителя относится к будущему HumanReviewGateway.
Согласие по умолчанию отсутствует. История и legacy snapshot могут содержать PII:
текущий локальный store предназначен для synthetic/offline данных до внедрения
контроля доступа, шифрования и политики удаления. Поля IDP/Artifact из таблицы
ниже остаются целевым контрактом для следующих срезов.

| Сущность | Ключевые поля | Смысл |
|---|---|---|
| `CaseState` | `case_id`, `schema_version`, `status`, `revision`, `created_at`, `updated_at`, `consent`, `stage`, `events` | Состояние/аудит |
| `CareerGoal` | `role`, `seniority`, `location`, `remote_preference`, `salary_min`, `constraints`, `approved_at` | Утвержденная цель |
| `Competency` | `skill_id`, `label`, `level`, `evidence[]`, `assessment_status`, `confidence` | Профиль кандидата |
| `Evidence` | `source_id`, `source_type`, `quote_or_span`, `observed_at`, `reviewed_by` | Проверяемость утверждения |
| `Vacancy` | `vacancy_id`, `source_url`, `employer_id`, `collected_at`, `source_status`, `requirements[]` | Рынок труда |
| `Requirement` | `skill_id`, `min_level`, `must_have`, `source_text`, `source_url` | Требование работодателя |
| `Match` | `vacancy_id`, `skill_id`, `status`, `justification`, `sources[]` | Full/partial/missing/unknown |
| `Gap` | `skill_id`, `type`, `severity`, `affected_vacancies`, `evidence[]`, `uncertainty` | Риск и дефицит |
| `IDPItem` | `skill_id`, `activity`, `source_url`, `price`, `duration`, `success_criteria`, `dependencies[]` | План обучения |
| `ReviewIssue` | `type`, `severity`, `reason`, `related_ids`, `assignee_type`, `decision`, `status` | HITL по исключениям |
| `Artifact` | `type`, `path`, `version`, `source_revision`, `approved_at` | Выходной документ |

## Статусы и честность данных

- Состояния кейса: `draft`, `awaiting_goal_approval`, `analyzing`, `needs_review`, `planning`, `awaiting_candidate_feedback`, `completed`, `blocked`.
- Статусы сопоставления: `full`, `partial`, `missing`, `unknown`.
- `missing` ≠ `unknown`: отсутствие записи о компетенции само по себе **не доказательство отсутствия навыка**.
- `confidence` не заменяет evidence; низкая/неизвестная достоверность генерирует review issue по формализованному порогу.
- Каждый расчёт хранит inputs+formula_version, каждый AI-вывод — ссылки на source spans и модель/промпт/версию, когда доступны.
- При обновлении входных данных пересчитать только зависимые результаты и повысить revision.
- После достижения лимита поиска статус `incomplete` и ограничения статистики, а не утверждение о репрезентативности.
- При конфликте высокого риска без human approval рекомендации не выдавать как окончательные.

## Границы API

Локальное расширение schema_version=1: необязательный IntakeData (resume_text,
source_id, missing_fields, goal_evidence, goal_input_method), статус awaiting_input.
Старые JSON без intake загружаются с intake=None. Обязательные поля локального
intake: непустое резюме, role, seniority, location. Ограничения необязательны;
отсутствие значения не заменяется предположением. Ручной ввод имеет отдельный
provenance synthetic_candidate_input и не считается выводом LLM.
После approval статус draft/stage=1: цель согласована, анализ ещё не выполнялся.
CLI --confirm моделирует локальное подтверждение, не аутентификацию кандидата.

Порты реализованы как async `Protocol` в `src/career_agent/providers.py`.
`ProviderResult[T]` содержит status, data и simulated. Только `ok` содержит
данные; ошибки/ожидание содержат `None`. Дополнительные статусы: `pending`,
`not_found`, `consent_required`, `conflict`. `extract_goal` возвращает цель,
evidence и confidence. Это контракты, не настроенные внешние интеграции.

В `fakes.py` тестовые адаптеры принимают `FixtureBook`: `add(operation, request,
ProviderResult(...))`. Ответы выбираются по точному совпадению запроса, включая
текст/фильтры/cursor/revision. Нет fixtures операции — `not_configured`; нет
совпадения запроса — `not_found`; пустая успешная выборка задаётся явно.
Все ответы fake имеют `simulated=True`. FixtureBook проверяет структуру ответа,
но не заменяет проверку достоверности evidence, источников и расчётов.

Имена fixture-операций: `extract_goal`, `extract_profile`, `extract_requirements`,
`classify_feedback`, `generate_recommendations`; `vacancy.search` (query, cursor),
`vacancy.get`, `vacancy.capabilities`; `education.search` (skills, budget, locale),
`education.get`; `render_report`, `render_idp`, `render_gap`.

FakeNotificationProvider хранит только in-memory outbox, требует configured,
processing+delivery consent с датой и актуальную ревизию. Один case_id/key
повторяет результат; другое содержимое/операция с тем же ключом — conflict.
Отправка отчёта требует awaiting_candidate_feedback/completed и отсутствия
открытых issues. Проверка реального адресата, подлинности согласия и durable
outbox для production пока не реализованы. FakeHumanReviewGateway возвращает
pending до явно заданного fixture-решения и разделяет обращения по ревизии.
FakeDocumentRenderer проверяет case_id/source_revision/kind готового fixture;
реальное формирование документов из текущего типизированного state — задача P5.

`LLMProvider`: extract_profile, extract_requirements, classify_feedback, generate_recommendations.

`VacancyProvider`: search(filters, cursor), get(vacancy_id), provider_capabilities.

`EducationProvider`: search(skills, budget, locale), get(resource_id).

`NotificationProvider`: request_missing_info, request_goal_approval, send_report, collect_feedback. Все отправки требуют явно настроенного канала и согласия.

`ReviewGateway`: open_review(issue), get_decision(review_id).

`CaseRepository`: get/save(expected_revision), append_event, list_issues.

`DocumentRenderer`: render_report(state), render_idp(state), render_gap(state).

Каждый адаптер должен возвращать явный `not_configured` или `temporarily_unavailable`, если интеграции нет. Не подделывать результат.

## Предварительный порог эскалации

Неопределённость для критичных must-have, противоречивое evidence, неполная/перекошенная выборка, невозможный IDP, отсутствие source у ключевого вывода, содержательный спор кандидата — обязательные основания для review. Значения числовых порогов определяются только после evals.
