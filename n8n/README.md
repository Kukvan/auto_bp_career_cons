# Local n8n orchestration

Local starter only. `workflows/resume-profile-extraction.json` is an inactive
real-model workflow. It accepts plain-text resumes and requires
`consent_external_llm: true` before calling the selected provider. It returns an
unapproved draft profile; it does not persist to Python case state or search jobs.
Do not submit resume content unless you agree the selected external provider
will process it.

Copy `.env.example` to `.env`, set a private random encryption key, then run
`docker compose up -d` from this directory. Open http://127.0.0.1:5678, create
the local owner account, and import `workflows/intake-validation.json`.

The inactive-by-default workflow validates JSON metadata only. Once imported
and activated, endpoints are `/webhook-test/career-intake` and
`/webhook/career-intake`. Never send resume text/files: send a local reference
only. This starter webhook has no authentication; keep it on loopback and do
not expose it through a tunnel or reverse proxy.

n8n stores data in Docker volume `n8n_data`. Protect local account and back up
the volume. Removing it deletes workflow data and credentials.
# Разбор содержания вакансий

Новый отдельный workflow: [vacancy-understanding.json](workflows/vacancy-understanding.json).
Выделяет задачи, требования и условия, проверяет точные цитаты. Для подключения
выберите OpenAI credentials, опубликуйте workflow и укажите Production URL в
локальном CAREER_N8N_VACANCY_WEBHOOK_URL. Резюме в этот вызов не отправляется.
Подробная инструкция: [VACANCY_UNDERSTANDING.md](../docs/VACANCY_UNDERSTANDING.md).
