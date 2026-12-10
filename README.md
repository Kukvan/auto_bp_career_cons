# Career Development AI Agent

Веб-приложение карьерного консультирования: резюме, вакансии и сопоставление опыта.

## Запуск

Из корня проекта в PowerShell:

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path
python -m career_agent web --db data/web/cases.sqlite3 --port 8765
```

Откройте http://127.0.0.1:8765. Остановка сервера — `Ctrl+C`.

## Настройка n8n

1. Импортируйте workflow из `n8n/workflows/`, подключите модель и опубликуйте workflow.
2. Перед запуском приложения задайте URL анализа резюме:

   ```powershell
   $env:CAREER_N8N_WEBHOOK_URL = 'https://your-instance.n8n.cloud/webhook/career-resume-profile'
   ```

3. В локальном `.env` задайте `CAREER_N8N_VACANCY_WEBHOOK_URL` для workflow вакансий.

Подробности: [резюме](docs/LOCAL_INTAKE.md), [вакансии](docs/VACANCY_UNDERSTANDING.md),
[подбор](docs/VACANCY_RANKING.md). Личные данные и настройки храните вне Git.

## Состав проекта

| Папка | Содержимое |
|---|---|
| `src/career_agent/` | Backend и веб-интерфейс |
| `n8n/` | Workflow и инструкции подключения |
| `tests/` | Проверки Python и JavaScript |
| `examples/` | Синтетические примеры |
| `docs/` | Документация и инструкции |
| `references/` | Схемы TO-BE и исходные материалы |
| `.agents/skills/` | Инструкции для разработки в Codex |

## Проверки

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path
python -m unittest discover -s tests -v
node tests/test_web_ui.cjs
node tests/test_n8n_vacancy.cjs
```
