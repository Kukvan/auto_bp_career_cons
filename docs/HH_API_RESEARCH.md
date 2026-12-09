# HH API: исследование подключения

Проверено 2026-12-08. Официальные источники:
[документация](https://api.hh.ru/openapi/en/redoc),
[регистрация приложения](https://dev.hh.ru/),
[условия API](https://dev.hh.ru/admin/developer_agreement).

В актуальной документации поиска указано: без токена после первого запроса
может потребоваться CAPTCHA. Нужны зарегистрированное приложение, доступный
ему токен и корректный User-Agent с названием приложения и контактом разработчика.
Доступ зависит от разрешений HH; гарантировать отсутствие блокировок нельзя.
Токен задаётся локально и не передаётся браузеру/LLM или в Git.

Используем GET /vacancies и GET /vacancies/{id}. Поисковая выдача не заменяет
полную карточку. Современные поля: salary_range, employment_form, work_format,
work_schedule_by_days, working_hours, accept_labor_contract, civil_law_contracts.
Устаревшие salary/employment/schedule читаются только как fallback при отсутствии
новых полей. Регион + удалёнка в одном запросе — пересечение; для цели
«Санкт-Петербург ИЛИ удалённо» нужны две выборки с дедупликацией.

## Проверенные свежие репозитории

Даты получены через GitHub REST API: последний коммит default branch,
а не дата индексации поиска или обновления репозитория.

| Проект | Последний коммит | Лицензия GitHub | Оценка |
|---|---|---|---|
| [Popugtop/hhru-parser](https://github.com/Popugtop/hhru-parser) | [2026-10-21](https://github.com/Popugtop/hhru-parser/commit/35b95f95ea9f106df5bd1b46f7ef38299e5bfb49) | Не указана | Свежий API-режим, токен, кэш, остановка 401/403; код не копируем |
| [Zoomish/go-hhru-api](https://github.com/Zoomish/go-hhru-api) | [2026-06-07](https://github.com/Zoomish/go-hhru-api/commit/c2b075f40d5c0fe234aa7e479b372de5e09aa8cf) | MIT | OAuth-ready клиент, Retry-After; другой язык (Go) |
| [HollowWonder/hh-job-tracker](https://github.com/HollowWonder/hh-job-tracker) | [2026-04-01](https://github.com/HollowWonder/hh-job-tracker/commit/ea8b7566120244f357912e99fb8c483351d2f289) | MIT | Python/API/SQLite; нужна проверка новых полей и текущей авторизации |
| [Kj9516/hh_parser](https://github.com/Kj9516/hh_parser) | [2026-01-28](https://github.com/Kj9516/hh_parser/commit/435e4c8c6c8a25e0464e685660cf6d61da951c43) | Не указана | API → детали, интервалы/лимиты; код не копируем |

Свежесть коммита не подтверждает работоспособность. Чужой код не запускался,
его тесты и поведение под нагрузкой не проверялись. Выбор для нашего Python
сервиса — небольшой собственный адаптер к официальному API, с нашим CaseState,
ограничениями и тестами. Прокси/ротация IP/маскировка браузера и автоматическое
переключение на сайт после запрета доступа не используются.
