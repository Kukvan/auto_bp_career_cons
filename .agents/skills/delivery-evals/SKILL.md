---
name: delivery-evals
description: "Implement opt-in candidate report delivery, feedback classification, archival, metrics, privacy and end-to-end agent evaluations. Use for TO-BE stage 6, F11-F14 and project evaluation."
---

# Выдача, обратная связь и тестирование

**Область:** F11–F14 и acceptance/Eval.

1. Только с consent и настроенным NotificationProvider передавать реальные документы кандидату.
2. Повторная отправка идемпотентна: один idempotency key = одна отправка.
3. Классификация жалоб на formal/content/clarification; content вызывает HITL и возможный пересчет IDP.
4. Указывать актуальную версию, не оставлять устаревшие документы без маркировки.
5. В архиве: case revision, финальные данные, approvals, delivery events, KPI definitions. ПII не выводить в логи.
6. Проверять unittest, integration tests с fake providers, regression golden dataset и метрики extraction/matching; показывать реальные результаты, не фиктивные.

**Критерии приёмки:** отсутствие consent, повторная отправка, содержательный спор, контроль финальной версии, PII safe logs, completed только после разрешенных шагов.
