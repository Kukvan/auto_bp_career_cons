# Локальная проверка intake

Обновление: DOCX поддерживается (основной текст и таблицы; без OCR и колонтитулов).
Владелец данных может явно выбрать --local-real вместо --synthetic вместе с
--consent-processing. Это локальный opt-in для незашифрованной SQLite, не
production-защита PII. Внешние вызовы и доставка остаются выключенными.
scripts/test_local_resume.py конвертирует документ в UTF-8 TXT и проверяет
сохранение/чтение кейса без согласования цели и отправок.

Запускайте из корня проекта в PowerShell. Нужен установленный Python 3.10+;
новые зависимости и API-ключи для этого сценария не нужны.
Используйте синтетический пример: хранилище пока не защищено для реальных PII.

```powershell
$env:PYTHONPATH=(Resolve-Path .\src).Path
python -m career_agent intake --db demo-output/my-intake/cases.sqlite3 --case-id MY-001 --resume examples/synthetic_resume.txt --role "NLP Engineer" --seniority middle --location remote --consent-processing --synthetic
python -m career_agent show-case --db demo-output/my-intake/cases.sqlite3 --case-id MY-001
```

Проверьте напечатанную цель. Если она подходит, подтвердите показанную ревизию
(для только что созданного кейса это 1):

```powershell
python -m career_agent approve-goal --db demo-output/my-intake/cases.sqlite3 --case-id MY-001 --revision 1 --confirm
```

После подтверждения ready_for_analysis=true, analysis_started=false. Это
подготовленный запрос: поиск вакансий и анализ резюме пока не запускаются.
Повтор той же команды подтверждения не создаёт лишнюю ревизию.

Для изменения используйте текущую revision и полный набор полей цели:

```powershell
python -m career_agent revise-goal --db demo-output/my-intake/cases.sqlite3 --case-id MY-001 --revision 2 --role "Python Developer" --seniority junior --location remote
```

revise-goal заменяет цель целиком и снимает прежнее согласование. Неуказанные
поля очищаются. Повторите show-case и подтвердите новую ревизию. При missing_fields
дополните цель; для замены резюме добавьте --resume с UTF-8 TXT/MD до 1 МБ.
Создание существующего case_id отклоняется: используйте другой ID или revise-goal.

Ничего настраивать для продолжения offline-разработки не требуется. Для будущего
live-среза потребуется выбрать разрешённые источники вакансий и LLM-провайдера;
секреты будут задаваться локально после реализации адаптеров, не в чате.
