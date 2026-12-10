# Единое состояние кейса: проект контракта данных

Не использовать XLS/DOC как механизм связи между агентами. Все компоненты читают/изменяют типизированный state и сохраняют версию/аудит. Таблицы/документы генерируются только для выдачи.

## Минимальные сущности

Замечание кандидата к оценке — ReviewIssue(type=candidate_assessment_feedback).
Provenance содержит candidate_input, а related_ids — вакансию, claim_index и
отпечаток версии источников, даты и исходной оценки. Открытое замечание исключает
пункт из подтверждённого покрытия, не меняет ответ модели и не устанавливает missing.
Отзыв кандидатом фиксирует ReviewDecision с outcome=needs_evidence; это не approval
компетенции. Замечания к старым оценкам сохраняются, но не применяются к новой
оценке автоматически. Внешнему LLM замечания автоматически не передаются.

Фоновое задание подбора хранится в SQLite jobs: job_id, case_id, status и payload
с ожидаемой ревизией, ограниченным списком vacancy_ids, текущим шагом,
числом завершённых карточек, журналом saved/reused/not_applicable, временем и согласием.
Тексты резюме и вакансий в jobs не копируются; результаты остаются в CaseState.
Статусы: running/stopping/completed/stopped/failed/interrupted. Один активный job
на локальный сервер. Перезапуск не воспроизводит внешний запрос автоматически.
Удаление кейса атомарно удаляет его задания; поздний ответ не создаёт кейс заново.

ExperienceAssessment дополнен quality_flags (правила) и review_reasons
(независимый AI-просмотр). Оригинальный status не меняется. Строка с любым
замечанием показывается в «Требует проверки», вне группы подтверждённых.
ExperienceComparison хранит quality_version, quality_checked_at, content_reviewed.
Review от модели содержит все индексы ровно один раз; supported требует пустых
reasons, needs_review — непустых. Входные оценки не могут задавать внутренние
quality-поля. При отсутствии валидного review content_reviewed=false.

Vacancy.experience_comparison: ExperienceComparison с source_sha256,
resume_sha256, claims_sha256, assessments и статусом draft. ExperienceAssessment
содержит индекс исходного claim, full/partial/unknown, объяснение и точные
resume_quotes. Full/partial требуют цитат; отсутствие сведений не означает missing.
Каждая задача/требование разбора покрывается один раз. Consent.semantic_matching
фиксирует отдельное согласие на отправку резюме и вакансии. Hash источников,
списка claims и ревизия защищают от сохранения устаревшего ответа.

Vacancy.understanding: VacancyUnderstanding(source_sha256, claims, questions,
generated_at, prompt_version, status=draft). VacancyClaim содержит kind,
text, quote, importance. Цитата — точная подстрока source_text, hash совпадает
с UTF-8 исходником. Это черновик интерпретации, без автоматического изменения
Requirement/Match/Gap. Правка источника сбрасывает понимание; несовпадение ревизии
после внешнего вызова отклоняет сохранение. У старых снимков understanding=None.

Работа России: import_method=trudvsem_api, provider_vacancy_id с префиксом trud-.
source_text содержит доступные условия, обязанности и текст requirements; поля
skills не становятся обязательными требованиями. source_payload_json сохраняет
использованные исходные API-поля без контактов рекрутера; evidence условий и
сравнения имеет source_type=trudvsem_api_rendered. Согласие и ограниченный отчёт
сохраняются через vacancy_search_report с provider=trudvsem_api в filters_json.

Временный RSS: Vacancy.import_method=hh_rss означает краткую карточку без
requirements; она исключена из matching. source_payload_json сохраняет исходные
RSS-поля title/link/description/pubDate, collected_at — время получения.
После вставки пользователем описания import_method=hh_rss_manual,
source_status=unverified; требования извлекаются из вставленного текста.
Повторный RSS-поиск не перезаписывает существующие вакансии. Отчёт поиска
помечает provider=hh_rss в filters_json. Согласие фиксируется до GET к ленте.

HH API: Vacancy.import_method=hh_api, provider_vacancy_id — ID HH; source_status
observed означает полученный API-ответ. source_text — представление структурированных
условий и HTML-description в текстовом виде, с сохранением чисел/единиц;
source_payload_json — выбранные оригинальные поля ответа без контактов. Evidence
условий помечен hh_api_rendered и ссылается на API-карточку. Известные ручные HH URL
дополняются на месте с прежним vacancy_id, без дублей. Опубликованные key_skills
сохраняются как API-данные, без автоматического must-have.
CaseState.vacancy_search_report хранит фильтры, входную ревизию, время,
imported/updated/duplicate/skipped/request counts, статус и причину остановки,
ограничения. Секреты в него не включаются. consent.vacancy_search записывается
до запроса в HH; отказ/лимит сохраняет честный отчёт и уже полученные карточки.

Vacancy.conditions: VacancyConditions с income/experience/employment_type/
contract_type/schedule/working_hours/work_format/location и extraction_version.
Каждый VacancyFact содержит value, status (stated/not_stated/unspecified/conflicting)
и evidence с дословной цитатой из source_text. Противоречащие значения не заменяют
друг друга: value=None, conflicting, обе цитаты сохранены. Старые снимки получают
defaults; ручные вакансии разбираются повторно при сравнении.
VacancyComparison.condition_checks — независимые от покрытия технологий
ConditionCheck(field,status,explanation,candidate_value,vacancy_value,formula_version).
Статусы compatible/conflict/unknown/no_preference. Отсутствующий доход не нулевой;
неизвестный релевантный стаж не выводится из seniority. CareerGoal дополнен
предпочтениями employment_type/contract_type/schedule/working_hours и единицами
дохода salary_currency/salary_period/salary_tax_basis. Новые поля необязательны,
не приписываются кандидату и входят в goal_evidence при явном вводе.

Ручной рынок: Vacancy содержит title, employer_name, исходный source_text,
import_method=manual и extraction_warnings. URL/collected_at сохраняются,
source_status=unverified: страница не загружалась. Извлечённый Requirement имеет
label, match_basis=mention, min_level=None, must_have, точный source_text и URL.
Observed здесь подтверждает наличие текста в ручном вводе, не проверку сайта.
Неразобранные формулировки остаются в источнике и warnings; не считаются автоматически
необязательными. Дубли по нормализованному URL, без fragment; query сохраняется.
MarketSummary считает только введённую выборку, частоты по вакансиям и известным
работодателям раздельно, с limitations. Имя работодателя нормализуется только
по регистру/пробелам; эквивалентность юрлиц не предполагается.

Mention Match (formula_version=mention-1/candidate-taxonomy-2) сравнивает наличие
технологии с доказательством. Full означает «упомянуто», без вывода об уровне
или готовности к работе. Unknown не является отсутствием; missing возможен
только с explicit_absence и evidence. Оценки по старой числовой шкале имеют
match_basis=level и не смешиваются с этим режимом.
CaseState.comparisons содержит VacancyComparison с Coverage(numerator,denominator,
unknown_count) для всех/must-have требований; comparison_source_revision указывает
входную ревизию. При denominator=0 доля не определяется. Счётчики проверяются
против сохранённых Match. Gaps ссылаются на вакансии и их исходные цитаты.
Изменение данных сбрасывает matches/gaps/comparisons; история ревизий остаётся.

Технологии и естественные языки разделены: resume_analysis.skills и competencies
не получают уровень инструмента/языка программирования; level=None — поле
совместимости, а не повод запросить уровень. ResumeAnalysis.languages содержит
ResumeLanguage(language_id,label,proficiency,evidence). Proficiency берётся
только из явно указанного уровня естественного языка в исходном резюме;
без уровня — None, при конфликте уровней — None с предупреждением.
Видимый список технологий не повторяет цитаты, provenance остаётся в данных.

Опыт без потерь (`experience-source-1`): ResumeExperience дополнен source_text,
source_start/source_end (индексы символов исходного intake.resume_text),
achievements[{text,evidence_quote,source_start,source_end}], extraction_method.
Для распознаваемой структуры role/company/date записи и каждый абзац копируются
из источника целиком; цифры, проценты, диапазоны и единицы не преобразуются.
ResumeAnalysis.experience_source_text/start/end хранит полный раздел, даже
когда его структура не распознана; experience_extraction_version непустая только
при успешном разбиении этого раздела. При неизвестном формате показываются
предупреждение и исходный текст. Старые снимки читаются с defaults; полнота
старых кратких цитат не подразумевается. Summary — отдельный AI-черновик.

P2 candidate: `resume_analysis` содержит AI-черновик summary/experience/projects/
skills/uncertainties, source_revision, provider, analyzed_at и normalization_version.
`validation_warnings` — результаты локальной проверки цитат: записи опыта и
проектов с неподтверждённой цитатой исключены; у skills очищены неподтверждённые
evidence, assessment_status=unverified и level=None. Проверяемая часть результата
сохраняется, вопросы добавляются в uncertainties. Модель не задаёт эти warnings.
При отсутствии пригодного evidence навыка детерминированный поиск может найти
точный label/словарный синоним в резюме: тогда копируется исходный фрагмент,
статус упоминания observed, уровень по-прежнему None. Fuzzy matching не используется.
Пустая normalization_version означает старый профиль без новой проверки цитат.
`candidate.validate_profile` проверяет типы и совпадение цитат с резюме,
нормализует навыки и возвращает competencies с Evidence(source_id исходного
intake, source_type=resume, quote_or_span, observed_at). `observed` подтверждает
только упоминание: level=None, confidence=None, explicit_absence=False.
Уровень требует отдельной процедуры оценки. Проверка не подтверждает истинность
утверждений самого резюме. Summary и описания остаются черновиком модели.
Результат записывается только при неизменной ревизии после внешнего вызова.
Изменение цели на стадии 1/2 сбрасывает текущий анализ и возвращает stage=1;
старые снимки доступны по ревизии. Поля добавлены с defaults для старых снимков.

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
