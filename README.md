# Career Development AI Agent — проект для Codex

Комплект контекста и стартового кода для разработки агентной системы по **TO-BE карьерного консультирования без CRM**.

## Что входит

## Локальный веб-интерфейс

Из корня проекта в PowerShell:

```powershell
$env:PYTHONPATH=(Resolve-Path .\src).Path
python -m career_agent web --db data/local-resume-test-02/cases.sqlite3 --port 8765
```

Перед запуском интеграции с n8n задайте Production URL локально в PowerShell:
`$env:CAREER_N8N_WEBHOOK_URL='https://your-instance.n8n.cloud/webhook/your-path'`.
Не добавляйте личный webhook URL в исходники или публичный репозиторий.

Откройте http://127.0.0.1:8765. Указанная база содержит ранее созданный локальный
кейс; для новой базы используйте `--db data/web/cases.sqlite3`. Завершение — Ctrl+C.
Доступны загрузка TXT/MD/DOCX, список кейсов, просмотр резюме, редактирование и
подтверждение цели, недостающие поля, сохранённые результаты и история ревизий.
Анализ резюме подключён к опубликованному n8n Production webhook. Для каждого
запуска требуется отдельное согласие на передачу текста внешней AI-модели;
черновой профиль сохраняется в ревизиях кейса. Поиск вакансий ещё не подключён.
Сервер только для одного пользователя
на этом компьютере; не публикуйте его в интернете. SQLite остаётся незашифрованной.

## Состав проекта

- `AGENTS.md` — обязательные правила Codex на уровне репозитория.
- `.agents/skills/*/SKILL.md` — **7 реально распознаваемых Codex Skills**, а не обычная имитация скиллов.
- `references/architecture/TO_BE_sequence.mmd` — 6-этапная TO-BE в Mermaid sequenceDiagram.
- `references/architecture/SKILL_GRAPH.mmd` — граф **55** функциональных навыков.
- `references/architecture/SKILL_CATALOG_55.md` — точные назначения, входы, выходы, механизмы.
- `references/source/AS_IS_no_CRM.md` — актуальная AS-IS.
- `references/source/automation_analysis_51.md` — проверенный пользовательский анализ 51 точки.
- `docs/DOMAIN_EXPERTISE.md` и `docs/EXPERT_PLAYBOOK.md` — профессиональные компетенции, типовые ситуации и правила экспертной оценки.
- `docs/CASE_DATA_CONTRACT.md` — формат единого состояния кейса и контрактов.
- `docs/IMPLEMENTATION_PLAN.md` — roadmap и тестовые критерии.
- `src/`, `tests/`, `examples/` — **тестируемый offline-скелет**, не production-агент.

## Как перенести в рабочую папку Codex (Windows 11)

**Рекомендуется новая пустая папка**, чтобы не перезаписывать существующий `AGENTS.md`.

1. Распакуйте ZIP в `C:\Projects\career-development-agent` (или другую удобную папку).
2. Откройте **именно эту папку** через VS Code / Codex (File → Open Folder).
3. Начните новый диалог Codex, чтобы он прочитал `AGENTS.md` и увидел `.agents/skills/`.
4. В терминале из корня проекта:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = (Resolve-Path .\src).Path
python -m unittest discover -s tests -v
python -m career_agent demo --input examples/demo_case.json --out demo-output
```

Если PowerShell блокирует активацию, используйте напрямую `.\.venv\Scripts\python.exe` вместо `python` в командах; установка зависимостей для offline-демо не нужна. Опционально для установки пакета используйте `python -m pip install -e .` при доступном setuptools и сети.

**Если у вас уже есть проект Codex:** можно запустить `scripts\Install-IntoCodexProject.ps1 -TargetPath "C:\путь\к\репозиторию"`; он не перезаписывает существующие файлы и оставляет отдельный проектный `AGENTS.md` для объединения. Либо перенесите папки `references/`, `docs/`, `.agents/skills/` и `src/` вручную; объедините инструкции `AGENTS.md` с существующими, вместо перезаписи. Другие файлы могут иметь совпадающие имена.

## Что реально умеет starter

- В offline-демо: загрузить синтетический кейс, проверить входные поля, сопоставить готовые структурированные навыки, вычислить покрытие/разрывы, вынести неопределенности в review queue, сформировать черновик отчёта и сохранить case state.
- Поддерживает локальное чтение TXT/MD/DOCX и явное подтверждение цели через CLI/веб-интерфейс.
- Пока не поддерживает PDF/OCR, извлечение данных LLM, реальные вакансии/курсы, AI-оценки, рассылку документов и удалённую аутентификацию кандидата.
- Пример содержит только вымышленные данные и URL `example.invalid`.

## Стартовый запрос Codex

Скопируйте содержимое `CODEX_START_PROMPT.md` в новый диалог Codex. Работайте по итерациям, начиная с полноценного состояния кейса и интерфейсов адаптеров.

## Разница между skills

`SKILL_GRAPH.mmd`: бизнес-функции будущего **продуктового агента** (55 штук).  `.agents/skills`: инструкции **инструменту Codex**, как реализовывать соответствующие части проекта (7 тематических файлов). Это разные уровни и они не должны смешиваться.
