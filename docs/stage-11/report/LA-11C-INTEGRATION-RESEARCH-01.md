# Отчёт исследования интеграции локальной LLM — Stage 11.C

## 1. Идентификация

- **Проект:** local-agent
- **Этап / подэтап:** Stage 11.C — архитектурно-техническое исследование интеграции локальной LLM
- **ID задачи:** LA-11C-INTEGRATION-RESEARCH-01
- **Название задачи:** Исследование минимальной архитектуры интеграции ModelClient, ModelRouter и реальных Planner/Reviewer
- **Постановка / её версия:** текст LA-11C-INTEGRATION-RESEARCH-01 предоставлен пользователем в чате и явно одобрен пользователем 08.12.2026. Отдельный файл/commit постановки в репозитории не указан.
- **Базовая ветка и полный commit:** `main`, `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **Проверенный итоговый HEAD исходного кода:** `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **Среда выполнения:** исследование GitHub-репозитория; файлы читались по фиксированному commit. Локальная Windows-среда, Python, pytest, Ruff и локальная LLM не запускались.
- **Рабочая ветка:** `stage-11c-integration-research`, создана от указанного `main`.
- **Итоговый commit / PR:** отчёт добавлен отдельным commit в рабочую ветку; PR не создавался.

## 2. Краткий результат

На актуальном `main` подтверждено, что текущие Protocol-контракты уже позволяют интегрировать реальные модельные Planner и Reviewer без изменения публичных сигнатур. Минимальная архитектура — две реализации существующих Protocol, использующие общий `ModelClient`, `ModelRouter` и раздельные экземпляры `ContextManager`.

Executor не должен становиться LLM-агентом. Его роль уже может выполнять `ToolExecutorAdapter`, который передаёт шаги в Python-контролируемый `ToolExecutor`. ApprovalManager, StateManager, ExecutionRecorder, VerificationExecutor и RecoveryManager остаются authoritative Python-компонентами. Модель не получает прямого доступа к инструментам и не может самостоятельно подтвердить план или действие.

Главный недостающий элемент — composition root: `main()` создаёт только stub agents, не создаёт ModelClient/ModelRouter и не подключает ToolExecutorAdapter/ToolExecutor. Дополнительно отсутствует конфигурация model IDs и endpoint для штатного приложения. ContextManager реализован как простой временный контейнер сообщений, но не используется агентами или Orchestrator.

**Рекомендация:** первая интеграция должна включать ModelPlanner и ModelReviewer, общий локальный ModelClient, маршрутизацию ролей и штатную сборку существующего ToolExecutorAdapter. Не менять Protocol и основные модели без необходимости. Роль Coder отложить. Существующий ContextManager использовать для короткого, явно собранного контекста каждого вызова, не вводя долговременную память.

Обнаружено одно важное состояние, требующее отдельного решения при реализации: при ошибке Reviewer/Planner.revise_plan Orchestrator сейчас переводит задачу в FAILED и очищает durable progress Adapter. После успешного исполнения инструментов это может удалить сохранённый плановый прогресс, хотя записи фактических вызовов остаются в ExecutionRecorder. Для модельных ошибок после исполнения следует сохранить доказательства и не запускать инструменты повторно; полноценное возобновление только стадии ревью потребует отдельного решения по состояниям и persistence и не должно добавляться неявно в эту интеграцию.

Никакие исходники, тесты, конфигурация или документы проекта не менялись. Модель и инструменты не запускались.

## 3. Выполнение требований

В постановке не были назначены формальные REQ-ID. Для трассировки использованы ссылки на исходные разделы постановки; идентификаторы требований не переименовывались и не выдумывались.

| Раздел постановки | Статус: выполнено / частично / не выполнено | Реализация и доказательство | Комментарий |
|---|---|---|---|
| §3.1 Подключение модели | выполнено | Изучены `ModelClient`, `ModelRouter`, `main()`, `pyproject.toml`; предложены создание клиента в composition root и env-конфигурация. | Код не изменялся. |
| §3.2 Роль Planner | выполнено | Существующий `Planner` Protocol и строгая Pydantic-модель `Plan` позволяют создать ModelPlanner без изменения контракта. | Описаны сериализация, валидация, ошибки и сохранение PLAN_APPROVAL. |
| §3.3 Роль Reviewer | выполнено | Существующий `Reviewer` Protocol и `ReviewResult` позволяют создать ModelReviewer без изменения контракта. | Python VerificationReport остаётся авторитетным. |
| §3.4 Executor и исполнительный контур | выполнено | Изучены Orchestrator, ToolExecutorAdapter, ToolExecutor, ApprovalManager, StateManager и ExecutionRecorder. | Рекомендуется использовать ToolExecutorAdapter как Executor; LLM-исполнитель не нужен. |
| §3.5 Роль Coder | выполнено | Проверены Protocol, agents directory, ModelRouter и тесты. | Coder Protocol/реализация отсутствуют; рекомендация — отложить. |
| §3.6 Контекст модели | выполнено | Изучен ContextManager и его тесты. | Достаточно ограниченного контекста на каждый вызов; долговременная память не нужна. |
| §3.7 Надёжность и безопасность | выполнено | Изучены исключения ModelClient, валидация Plan/ReviewResult и fail-closed исполнительный контур. | Определены безопасные правила ошибок, retry и лимитов для реализации. |
| §3.8 Конфигурация и запуск | выполнено | Проверены текущие defaults ModelClient, ModelRouter и composition root. | Предложены локальные env-параметры и отсутствие тихого fallback на заглушки. |
| §4.1–4.10 Ожидаемый результат | выполнено | Разделы 6–10 этого отчёта. | Предложены архитектура, ответственность ролей, composition root, тесты и этапы реализации. |

## 4. Критерии завершения

В постановке критерии перечислены без AC-ID. Ниже каждый критерий отражён отдельно в исходном порядке.

| Критерий | Результат: пройден / не пройден / не проверен | Доказательство | Комментарий |
|---|---|---|---|
| Выводы подтверждены актуальным кодом и тестами | пройден | Зафиксирован `main` SHA; ключевые исходники и тесты прочитаны по нему. | Тесты не запускались, так как код не менялся и запуск не требовался; их фактическое покрытие проанализировано. |
| Определено, как реальная модель попадёт в штатный цикл приложения | пройден | Схема ModelPlanner/ModelReviewer через Orchestrator приведена в разделе 6. | Текущий main этого не делает. |
| Определены обязанности ролей и границы Executor | пройден | Раздел 7. | Executor остаётся ToolExecutorAdapter. |
| Определено использование ModelRouter | пройден | Раздел 8. | Роли planner/reviewer; одна модель допустима для обеих ролей. |
| Рассмотрены необходимые изменения ContextManager | пройден | Раздел 9. | Для первого цикла достаточно текущего простого контейнера сообщений. |
| Учтены approval и recovery-контракты | пройден | Раздел 10. | Выделен риск очистки durable progress при model failure после исполнения. |
| Предложен минимальный план последующей реализации | пройден | Раздел 11. | Этапы реализации отделены от настоящего исследования. |
| Неподтверждённые предположения и ограничения явно обозначены | пройден | Разделы 5, 10–12. | Реальная совместимость конкретного локального сервера с ограничением output tokens требует отдельной проверки на пользовательской машине. |

## 5. Изменённые файлы

| Файл | Вид изменения | Назначение |
|---|---|---|
| `docs/stage-11/report/LA-11C-INTEGRATION-RESEARCH-01.md` | добавлен | Архитектурно-технический отчёт исследования. |

Другие файлы не изменялись. Production-код, тесты, конфигурация, `plan.MD`, `MODULE_CONTRACTS.md`, `PROJECT_STRUCTURE.txt`, БД и Workspace не затрагивались.

## 6. Текущая архитектура и предлагаемая цепочка

### 6.1 Фактическое состояние на baseline

Проверенная ветка `main` указывает на `3288faa9e1f2981df5351ffd69e2737fa0632959`. Содержимое ключевых файлов сверено по этому commit. Основные file blob SHA:

| Файл | Blob SHA |
|---|---|
| `src/local_agent/__init__.py` | `2f52d56a92c7c8df5128b43b48e21adeb9293855` |
| `src/local_agent/model_client.py` | `52782e9e0efeb75bb726415ff95c5a5c948c5887` |
| `src/local_agent/model_router.py` | `7d174d92c55529f9651fcf0f27d073cbcf02e72d` |
| `src/local_agent/context_manager.py` | `21b238fb7dbd7be20079d606aa435ea1518dc1c1` |
| `src/local_agent/orchestrator.py` | `1e96ca11ff49ffc37c8c49d6303357c2449b1ac0` |
| `src/local_agent/agents/protocols.py` | `dee432324dff99155c0dc676084bd66111c5eb1d` |
| `src/local_agent/models/plan.py` | `589e4dd67337210acaf02688b8a65e263c97533e` |
| `src/local_agent/models/agent.py` | `58c3b20e1e550c004a40e39c3a79616a4c712d4f` |

Основные фактические связи:

- `main()` открывает StateManager, ApprovalManager и ExecutionRecorder, выполняет RecoveryManager до UI, затем вызывает `get_stub_agents()`.
- Orchestrator получает Planner, Executor, Reviewer и VerificationExecutor через конструктор. Он не создаёт модельные клиенты и не выбирает модели.
- ModelClient и ModelRouter не импортируются и не вызываются в composition root/Orchestrator.
- ContextManager не вызывается ни Orchestrator, ни ModelClient автоматически.
- ToolExecutorAdapter существует как реализация Executor, но main его не создаёт.
- ToolExecutor и его фиксированный реестр инструментов существуют, но main не создаёт ToolExecutor.
- В `agents/` находятся Protocol, заглушки и ToolExecutorAdapter; модельных реализаций Planner/Reviewer и Coder нет.

### 6.2 Предлагаемая цепочка

```text
Новая задача
UserInterface
    |
    v
Orchestrator.prepare_task()
    |
    v
ModelPlanner.create_plan(Task)
    |  собирает ограниченный prompt через ContextManager
    v
ModelRouter.get_model("planner")
    |
    v
ModelClient.complete(model_id, messages)
    |
    v
Plan.model_validate_json(...)
    |
    v
ApprovalManager.request_approval(PLAN_APPROVAL)
    |
    v
UserInterface показывает Plan и получает явное решение пользователя
    |
    +---- отказ/отмена: исполнение не начинается
    |
    v
Orchestrator.execute_approved_plan()
    |
    v
ToolExecutorAdapter.execute()
    |
    v
ToolExecutor.execute() ----> ApprovalManager (ACTION_APPROVAL)
    |                                  |
    |                                  +--> ожидание решения UI
    |                                  |
    |                                  +--> после approve Python dispatch
    v
Фиксированный Python-инструмент
    |
    v
ExecutionRecorder + durable progress в StateManager
    |
    v
ExecutionResult
    |
    v
VerificationExecutor (объективные проверки Python)
    |
    v
ModelReviewer.review(Plan, ExecutionResult)
    |
    +--> ModelRouter.get_model("reviewer")
    +--> ModelClient.complete(...)
    +--> строгая валидация ReviewResult
    |
    v
Orchestrator записывает ReviewResult
    |
    +--> approved + обязательные проверки прошли: SUCCEEDED
    |
    +--> rejected: Planner.revise_plan() -> новый PLAN_APPROVAL
    |
    +--> ошибки/лимит ревизий: безопасное завершение без автозапуска инструментов
```

Отдельный путь восстановления:

```text
main() -> RecoveryManager.recover() -> UserInterface
                                      |
                                      v
                           явный выбор пользователя
                                      |
                                      v
                           Orchestrator continuation
                                      |
                                      v
                           ToolExecutorAdapter
                           (тот же approved Plan,
                            исходный invocation identity)
```

RecoveryManager не должен обращаться к модели и не должен автоматически вызывать инструменты. Продолжение после перезапуска опирается на сохранённый Plan и approval provenance, а не на повторную генерацию плана моделью.

### 6.3 Выявленные пробелы

1. Нет реализации Planner/Reviewer на базе ModelClient.
2. Нет общей конфигурации endpoint и model IDs для приложения.
3. Нет ModelRouter в composition root.
4. ContextManager существует отдельно и не наполняется контекстом задачи.
5. main использует StubPlanner/StubExecutor/StubReviewer.
6. main не подключает ToolExecutorAdapter/ToolExecutor.
7. ModelClient не ограничивает число output tokens и не ограничивает длину полученного текста.
8. Нет прикладной валидации/адаптации ответа LLM к Plan и ReviewResult.
9. В текущем UI ошибка создания плана может выйти из обработчика новой задачи без понятного сообщения; ошибка continuation скрывается за общим сообщением. Нужна безопасная обработка ModelClientError на UI-границе.
10. В Orchestrator ошибка Reviewer/revise_plan переводит задачу в FAILED и очищает execution progress. Это требует аккуратного поведения при ошибке модели после фактического исполнения.

## 7. Ответственность ролей

### Planner — модельный агент планирования

Предлагаемая реализация: `ModelPlanner`, реализующая существующий `Planner` Protocol.

- `create_plan(task)`: отправляет модели описание задачи и минимальные сведения о доступных возможностях; получает только JSON Plan; валидирует его через Pydantic `Plan`.
- `revise_plan(task, previous_plan, feedback)`: получает исходный план и замечания Reviewer; возвращает новый Plan.
- Не вызывает инструменты, не читает файлы напрямую и не меняет состояние.
- Не подтверждает собственный план.
- Не изменяет сохранённый Plan после PLAN_APPROVAL. Любая ревизия проходит через новый запрос одобрения.

Существующие сигнатуры `Planner.create_plan(Task) -> Plan` и `Planner.revise_plan(Task, Plan, str) -> Plan` достаточны. Изменение Protocol не требуется.

### Reviewer — модельный агент оценки

Предлагаемая реализация: `ModelReviewer`, реализующая существующий `Reviewer` Protocol.

- Получает одобренный Plan, итоговый ExecutionResult, результаты шагов и Python VerificationReport.
- Возвращает только решение `approved` и текст `feedback`.
- Не запускает тесты и не устанавливает факт существования файлов.
- Не может изменить VerificationReport: Orchestrator уже заменяет `review.verification_report` на результат VerificationExecutor, сохраняя Python-результат авторитетным.
- При отказе даёт конкретные замечания, которые Planner использует для новой версии плана; новый план снова требует PLAN_APPROVAL.

Существующий `Reviewer.review(Plan, ExecutionResult) -> ReviewResult` достаточен. Для парсинга модельного ответа рекомендуется отдельная внутренняя строгая response-модель только с полями `approved: bool` и `feedback: str`, после чего создаётся публичный `ReviewResult`. Это не изменение публичного контракта.

### Executor — Python-контролируемое исполнение

Рекомендуемая реализация — существующий `ToolExecutorAdapter`, без LLM.

- Принимает одобренный Plan.
- Восстанавливает durable progress.
- Передаёт action и parameters в ToolExecutor.
- Не меняет параметры после одобрения.
- Возвращает ExecutionResult с результатами и invocation identity.

ToolExecutor остаётся единственной точкой запуска фиксированного набора инструментов. Он валидирует имя инструмента и параметры, проверяет action approval, пишет ExecutionRecorder и только затем запускает конкретный Python-инструмент.

Не добавлять LLM Executor: он дублировал бы Planner и размывал бы границу между предложением действия и его исполнением.

### Coder — отложить

В текущем репозитории нет Coder Protocol или реализации. Тест ModelRouter содержит произвольный ключ `coder`, но это подтверждает только возможность хранить такую строку в mapping, а не наличие роли.

Для первой интеграции Coder не нужен:

- Planner может описать шаги и параметры действий в Plan.
- ToolExecutorAdapter исполняет эти шаги через существующие create_file/write_file/run_tests и другие фиксированные инструменты.
- Любые действия, требующие подтверждения, проходят через ApprovalManager.
- Reviewer оценивает результат.

Выделение Coder сейчас потребовало бы нового контракта, новой модели входных/выходных данных, отдельного цикла и правил approval. Это неоправданно до первого успешного модельного цикла. Вернуться к Coder можно после Stage 12, если выяснится, что Planner не должен генерировать крупные содержательные артефакты и их нужно отдельно производить/проверять.

## 8. ModelClient, ModelRouter и конфигурация

### 8.1 ModelClient

Текущая реализация:

- OpenAI-compatible Chat Completions API.
- Endpoint по умолчанию: `http://localhost:1235/v1`.
- API key по умолчанию: `lm-studio` (локальный placeholder).
- Timeout по умолчанию: 120 секунд.
- `max_retries=0`: скрытых повторов SDK нет.
- `DefaultHttpx2Client(trust_env=False)`: не наследует proxy-настройки окружения.
- `complete(model, messages, temperature=0.2) -> str`.
- Ошибки разделены на ModelConnectionError, ModelRequestError и ModelResponseError.
- `close()` закрывает клиент.

ModelClient — транспортный клиент, а не агент. Он не должен знать про Plan, ReviewResult, task ID, approval или tools.

### 8.2 ModelRouter

Использовать существующий `ModelRouter` как единственный выбор model ID по роли:

- `planner` → model ID Planner;
- `reviewer` → model ID Reviewer.

На первом этапе один model ID может быть указан для обеих ролей. Это всё равно проверяет маршрутизацию, если агенты запрашивают модель через разные role keys.

ModelRouter сейчас:
- проверяет, что mapping не пустой и role/model ID не пустые;
- копирует mapping;
- `get_model(role)` возвращает model ID;
- неизвестная роль вызывает `ValueError`.

Router не выбирает endpoint и не создаёт ModelClient. Один ModelClient может отправлять запросы к одному локальному OpenAI-compatible endpoint с разными model IDs. Поддержка нескольких независимых endpoint на роль в первую интеграцию не нужна.

### 8.3 Предлагаемые параметры окружения

Не добавлять библиотеку конфигурации. Достаточно стандартного `os.environ` в composition root или небольшого конфигурационного helper:

| Переменная | Назначение | Рекомендация |
|---|---|---|
| `LOCAL_AGENT_MODEL_BASE_URL` | OpenAI-compatible API base URL | По умолчанию `http://localhost:1235/v1`. |
| `LOCAL_AGENT_MODEL_API_KEY` | API key для локального сервера | По умолчанию существующий placeholder `lm-studio`; реальный секрет не хранить в репозитории. |
| `LOCAL_AGENT_MODEL_TIMEOUT` | Timeout запроса в секундах | По умолчанию 120; проверять положительное конечное число. |
| `LOCAL_AGENT_MODEL_ID` | Общий model ID для простого локального запуска | Не задавать жёстко в коде; использовать как fallback для обеих ролей. |
| `LOCAL_AGENT_MODEL_PLANNER` | Model ID Planner | При наличии переопределяет общий ID. |
| `LOCAL_AGENT_MODEL_REVIEWER` | Model ID Reviewer | При наличии переопределяет общий ID. |
| `LOCAL_AGENT_MODEL_MAX_TOKENS` | Ограничение генерации | Добавить в ModelClient после проверки совместимости параметра на выбранном локальном сервере. |

Правила конфигурации:
- Для каждой используемой роли должен быть получен непустой model ID.
- При отсутствии общего и ролевых model IDs приложение должно завершать конфигурацию с понятной ошибкой до создания задачи, а не незаметно возвращаться к заглушкам.
- Stub agents оставить для unit-тестов и явного тестового режима, но не как автоматический fallback при недоступности модели.
- Не логировать API key и не включать его в контекст модели.
- По умолчанию использовать loopback endpoint; облачный сервис для работы не требуется.

### 8.4 Ограничения текущего ModelClient

Сейчас `complete()` не передаёт max_tokens/max_completion_tokens, не ограничивает длину messages и не ограничивает длину возвращённого текста. Для первой реализации нужно:
1. добавить контролируемый output token limit (параметр SDK проверить на используемом OpenAI-compatible сервере);
2. добавить post-response character limit как защиту от чрезмерно большого ответа;
3. ограничивать размер контекста до отправки;
4. не полагаться на token limit как на замену Pydantic-валидации.

Нельзя считать поддержку JSON Schema/response_format гарантированной для любого OpenAI-compatible сервера. Минимальный переносимый вариант — попросить JSON-only ответ, проверить его локальным Pydantic и отклонить всё, что не соответствует схеме.

## 9. ContextManager и сборка контекста

Текущий ContextManager:
- принимает только system/user/assistant;
- требует system message первым;
- не допускает пустое сообщение;
- возвращает копии сообщений;
- умеет очищать список;
- не хранит данные в SQLite, не загружает файлы и не имеет лимитов размера.

Для первой интеграции этого достаточно как контейнера сообщений. Не превращать его в память или менеджер истории.

Рекомендованный подход:
- отдельный экземпляр ContextManager для ModelPlanner и ModelReviewer;
- перед каждым вызовом очистить контекст и собрать только нужные сообщения;
- не переносить переписку между задачами и ролями;
- данные задачи/плана/результата передавать отдельным user payload (JSON), а не конкатенировать их в system-инструкцию;
- system message содержит только стабильные инструкции роли и требуемую схему ответа;
- для Planner create_plan: Task ID (если нужен для корреляции), описание задачи и краткое описание разрешённых действий/критериев;
- для Planner revise_plan: Task, previous Plan и feedback Reviewer;
- для Reviewer: Plan, ExecutionResult.step_results, errors/output и Python VerificationReport;
- не включать секреты, API key, необработанные логи целиком или неограниченные tool outputs.

Не требуется загружать историю SQLite в ContextManager: Orchestrator уже передаёт актуальные Task/Plan/ExecutionResult через Protocol. При resume исходный Plan берётся из одобренной записи и durable progress, а не генерируется заново. Это сохраняет согласованность plan hash, approval provenance и invocation identity.

Контекст ограничивать по размеру до вызова модели. Для больших outputs передавать безопасную сводку и ограниченные фрагменты с явным указанием усечения. Точные лимиты определить в реализации и покрыть тестами.

## 10. Надёжность, approval и recovery

### 10.1 Проверка ответа модели

Planner:
1. Запросить JSON строго по схеме `Plan`.
2. Ограничить размер ответа.
3. Выполнить `Plan.model_validate_json(...)` в strict-режиме.
4. Отклонить неизвестные поля, неправильные типы, пустые шаги/критерии, повторяющиеся criterion IDs и отсутствие обязательного критерия.
5. Передать только валидный Plan в Orchestrator.
6. Не пытаться самостоятельно исправлять опасные параметры и не запускать инструменты для проверки модели.

Важно: `PlanStep.action` сейчас является произвольной непустой строкой, а `parameters` — `dict[str, Any]`. Это не разрешает произвольное исполнение: финальная allowlist/parameter validation находится в ToolExecutor. Неизвестный action должен завершиться безопасной ошибкой без dispatch. В будущем можно добавить отдельную preflight-валидацию допустимых действий до показа плана, но не следует дублировать реестр инструментов в Planner.

Reviewer:
1. Запросить JSON только с `approved` и `feedback`.
2. Разобрать в отдельную strict response-модель с `extra="forbid"`.
3. Создать публичный ReviewResult из проверенных полей.
4. Не принимать от модели VerificationReport или статус задачи.
5. Ошибка/пустой/невалидный ответ не считается одобрением.

### 10.2 Ошибки и повторные запросы

Текущий ModelClient уже разделяет ошибки соединения, API и ответа и отключает автоматические retry SDK. Сохранить предсказуемое поведение:

- недоступность endpoint / timeout: ограниченный запрос, ошибка возвращается агенту; никаких инструментов не запускается;
- API error / неизвестная модель: показать безопасную диагностическую ошибку, не повторять бесконечно;
- пустой ответ / невалидный JSON / схема не совпала: fail closed; не создавать approval;
- неизвестная роль / отсутствующий model ID: ошибка конфигурации до начала задачи;
- слишком большой prompt/ответ: отклонить до передачи следующему слою;
- повторные ошибки: не более одной дополнительной попытки для временной connection/timeout ошибки на уровне агента; ошибки конфигурации, auth, schema и пустой ответ автоматически не повторять. При повторном отказе остановить текущий model call.

В первой реализации допустимо ещё проще: ноль автоматических retry и явный повтор пользователем после устранения причины. Главное — отсутствие бесконечного цикла и скрытых повторов. Не добавлять общий retry manager.

### 10.3 Сохранение состояния при ошибке Reviewer

Текущая логика Orchestrator:
- при исключении Executor/Verification/Reviewer переводит задачу в FAILED и вызывает `clear_execution_progress()`;
- при исключении Planner.revise_plan также очищает progress;
- при этом фактические записи ExecutionRecorder остаются, но durable plan progress Adapter может быть удалён.

Для Planner.create_plan это приемлемо: действий ещё не было. Для Reviewer или Planner.revise_plan после завершённого исполнения это может удалить полезное состояние, хотя инструменты уже отработали.

Минимальное безопасное требование для интеграции:
- модельная ошибка никогда не должна вызывать повторный ToolExecutor dispatch;
- сохранить ExecutionRecorder как источник факта выполненных вызовов;
- не удалять durable progress только из-за временной ошибки ModelClient после полного исполнения;
- не объявлять задачу SUCCEEDED, если Reviewer не вернул валидный результат;
- не принимать отсутствие ответа Reviewer за approval.

Текущая модель TaskStatus не содержит REVIEW_PENDING/MODEL_ERROR. Если нужен retry только стадии ревью после перезапуска, потребуется отдельное проектирование сохранённого review input и состояния задачи. Не добавлять это молча в минимальную интеграцию. Вариант MVP — fail closed с TaskStatus.FAILED, но с сохранёнными execution evidence/progress и без автоматического повторного выполнения; возможность повторить только Reviewer оформить отдельной задачей.

### 10.4 Сохранение границ безопасности

- PLAN_APPROVAL остаётся отдельным от ACTION_APPROVAL.
- Модель возвращает только Plan/ReviewResult, а не approval decision.
- Orchestrator сохраняет Plan через ApprovalManager до исполнения.
- ToolExecutorAdapter получает исходные plan approval ID/revision через `set_plan_approval_context`.
- ToolExecutor проверяет allowlist, параметры и approval конкретного действия.
- ApprovalManager связывает approval с task, action type и hash параметров.
- ExecutionRecorder фиксирует invocation ID и approval provenance.
- RecoveryManager только классифицирует состояние; он не вызывает модель и не запускает инструменты.
- Продолжение после перезапуска требует явного выбора пользователя и проверки сохранённого approval/progress.
- Завершённый invocation можно переиспользовать только при доказанном SUCCEEDED; отсутствующие/UNCERTAIN/DISPATCHING/повреждённые записи остаются fail-closed.

## 11. Composition root и минимальный план реализации

### 11.1 Предлагаемые изменения composition root

В `src/local_agent/__init__.py:main()`:

1. Прочитать и проверить локальную конфигурацию endpoint, timeout и model IDs.
2. Создать один ModelClient.
3. Создать ModelRouter с ключами `planner` и `reviewer`.
4. Создать ModelPlanner и ModelReviewer; каждому передать собственный ContextManager.
5. Создать Workspace и существующие Python-инструменты.
6. Создать ToolExecutor со всеми обязательными зависимостями: ListDirectoryTool, ReadFileTool, CreateFileTool, WriteFileTool, GetDiffTool, RunCommandTool, RunTestsTool, GitTool и ExecutionRecorder.
7. Создать ToolExecutorAdapter с тем же StateManager, который используется Orchestrator.
8. Создать VerificationExecutor с теми же Workspace/RunCommandTool/RunTestsTool.
9. Сохранить текущий порядок: RecoveryManager.recover() до запуска UserInterface.
10. Создать Orchestrator с ModelPlanner, ToolExecutorAdapter, ModelReviewer и VerificationExecutor.
11. В `finally` закрыть ModelClient; текущие context managers закрывают SQLite/ExecutionRecorder.

ModelClient/ModelRouter не должны создаваться внутри Orchestrator или агентов по отдельности: один общий клиент проще закрывать и тестировать. Агенты получают зависимости через конструкторы.

Для изолированных тестов предпочтительна тестируемая функция сборки зависимостей с явными аргументами (paths, client/router/tool factories), но не новый универсальный ApplicationManager/Container. Если для будущего E2E потребуется конфигурировать DB/Workspace из CLI, это отдельное небольшое расширение конфигурации; текущий main жёстко использует `data/agent.db`, `data/traces` и `project_root`.

ToolExecutor требует GitTool, а GitTool проверяет, что Workspace является корнем Git-репозитория. Поэтому временный Workspace для интеграционного теста должен быть отдельным Git-репозиторием либо тестовая композиция должна безопасно подменить только GitTool, если Git-операции не являются предметом сценария. Для штатного Workspace=project_root это условие уже выполняется.

### 11.2 Минимальный план последующей реализации

| Подэтап | Содержание | Критерий приёмки |
|---|---|---|
| I-1. Model agents | Добавить ModelPlanner и ModelReviewer на существующих Protocol; JSON parsing и Pydantic validation. | Planner создаёт валидный Plan; Reviewer — валидный ReviewResult; malformed/empty/extra fields fail closed; прямых tool calls нет. |
| I-2. Model config/router | Подключить env-настройки; создать один ModelClient и ModelRouter с planner/reviewer; корректно закрывать client. | Одна модель может использоваться обеими ролями; разные IDs корректно маршрутизируются; неизвестная роль/пустая конфигурация даёт понятную ошибку. |
| I-3. Composition root | Подключить ModelPlanner, ToolExecutorAdapter и ModelReviewer; собрать ToolExecutor и существующие инструменты; сохранить startup recovery before UI. | Тест main подтверждает реальную wiring-структуру, единые StateManager/ApprovalManager/Recorder и закрытие ресурсов. |
| I-4. Safety/error regression | Обработать model errors, лимиты контекста/ответа и сохранение execution evidence при Reviewer failure. | Ни одна ошибка модели не создаёт approval или tool dispatch; невалидный ответ не одобряет план/ревью; completed invocation не запускается повторно. |
| I-5. Integration tests | Тестировать ModelPlanner/Reviewer с fake ModelClient, Orchestrator и ToolExecutorAdapter с тестовыми инструментами; реальные локальные model tests оставить отдельным ручным этапом. | Полный fake-backed flow проходит PLAN_APPROVAL → ACTION_APPROVAL → execution → verification → Reviewer; resume не меняет approval/invocation identity и не повторяет завершённые действия. |

### 11.3 Затрагиваемые модули и тесты

| Модуль / тест | Предполагаемое изменение |
|---|---|
| `src/local_agent/agents/model_planner.py` (новый) | Реализация Planner на ModelClient/ModelRouter/ContextManager. |
| `src/local_agent/agents/model_reviewer.py` (новый) | Реализация Reviewer и строгая response-модель. |
| `src/local_agent/__init__.py` | Composition root, конфигурация и ресурсный lifecycle ModelClient; подключение ToolExecutorAdapter. |
| `src/local_agent/model_client.py` | Ограничение output tokens/response size и, при необходимости, более точная нормализация ошибок. |
| `src/local_agent/model_router.py` | Вероятно, без изменений; покрыть конфигурацию ролей. |
| `src/local_agent/context_manager.py` | Вероятно, без изменений; использовать как ephemeral message container. |
| `src/local_agent/orchestrator.py` | Минимальная обработка ошибок модели и сохранение durable progress после исполненного плана; не менять approval flow. |
| `src/local_agent/models/plan.py`, `models/agent.py` | Публичные модели оставить без изменений, если тесты не выявят конкретную необходимость. |
| `test/test_model_client.py` | Таймауты/ошибки/лимиты/закрытие клиента. |
| `test/test_model_router.py` | Роли planner/reviewer, одинаковый и разный model ID, неизвестная роль. |
| `test/test_context_manager.py` | Изоляция контекстов и очистка между вызовами. |
| `test/test_agent_protocols.py`, `test/test_agent_models.py` | Совместимость и строгая валидация новых агентов. |
| `test/test_orchestrator.py` | PLAN_APPROVAL, reviewer/revise flow и безопасные model failures. |
| `test/test_application_startup.py` | Composition wiring, recovery до UI, конфигурация и закрытие ModelClient. |
| `test/test_tool_executor_adapter.py`, `test/test_tool_executor.py`, `test/test_approval_manager.py`, `test/test_recovery_manager.py` | Регрессия approval/progress/invocation/recovery контрактов. |
| Новый `test/integration/test_model_agent_orchestration.py` | Fake ModelClient + реальные model agents + ToolExecutorAdapter/ToolExecutor с тестовыми инструментами; без реальной LLM в pytest. |

`pyproject.toml` не требует новой зависимости: OpenAI client и Pydantic уже присутствуют.

## 12. Ограничения, допущения и самопроверка

### Ограничения и допущения

- Исследование подтверждает состояние только на `3288faa9e1f2981df5351ffd69e2737fa0632959`; если main продвинется до реализации, её нужно повторно сверить.
- Никакой реальный локальный endpoint не вызывался; параметры совместимости output token limit/JSON mode должны быть проверены пользователем на своём сервере во время реализации/испытания.
- `check_model.py` жёстко указывает пример model ID `qwen2.5-coder-7b-instruct`; это не следует превращать в default архитектуры.
- `MODULE_CONTRACTS.md` в header ссылается на более старый code commit `f9fcd401fa3fad02057914d8808b6dcf08fc2dcb`, а `PROJECT_STRUCTURE.txt` содержит snapshot commit `00b2bd9`. Эти документы использованы как карта, но фактические связи сверены с исходниками baseline.
- В MODULE_CONTRACTS есть отдельные устаревшие описания: например, документация ModelRouter говорит о KeyError для неизвестной роли, тогда как текущий код выбрасывает ValueError; раздел Plan не полностью отражает актуальную схему verification criteria.
- В тесте ModelRouter используется строка role `coder`, но реализации Coder нет.
- Исследование не доказывает качество ответов какой-либо модели; оно описывает программную архитектуру и тестируемые границы.

### Самопроверка Project Developer

- **REQ-ID:** формальные REQ-ID в постановке отсутствуют; все восемь направлений §3 и десять пунктов §4 отражены в разделе 3 отчёта.
- **AC-ID:** формальные AC-ID отсутствуют; все критерии раздела 6 постановки отражены отдельно в разделе 4 отчёта.
- **Блокеры:** нет блокера для архитектурного предложения. Для реализации требуется согласовать поведение Orchestrator при ошибке модели после успешного исполнения и определить конкретные env names/лимиты.
- **Рекомендуемое состояние:** готово к независимой проверке Planner; это исследование, не разрешение на реализацию.

## 13. Передача на независимую проверку

В первую очередь проверить:

1. `src/local_agent/__init__.py`: текущий composition root, вызов get_stub_agents и порядок startup recovery.
2. `src/local_agent/agents/protocols.py`, `models/plan.py`, `models/agent.py`: достаточность существующих контрактов и строгих схем.
3. `model_client.py`, `model_router.py`, `context_manager.py`: фактические интерфейсы, defaults и отсутствие интеграции.
4. `orchestrator.py`: порядок Planner → PLAN_APPROVAL → Executor → VerificationExecutor → Reviewer, revise flow и очистка progress на исключениях.
5. `tool_executor_adapter.py`, `tool_executor.py`, `approval_manager.py`, `state_manager.py`, `execution/recorder.py`, `recovery_manager.py`: Python-контроль исполнения, approval provenance и восстановление.
6. Тесты `test_model_client.py`, `test_model_router.py`, `test_context_manager.py`, `test_agent_protocols.py`, `test_agent_models.py`, `test_orchestrator.py`, `test_application_startup.py`, `test_tool_executor_adapter.py`, `test_recovery_manager.py`.

- **Точная версия постановки:** LA-11C-INTEGRATION-RESEARCH-01, текст из текущего чата, одобрен пользователем 08.12.2026.
- **Отчёт соответствует PR head:** PR не создавался.
- **Непроверенные требования/критерии:** реальные вызовы локальной LLM и runtime-совместимость output token limits; запрещены рамками исследования.
- **Отклонения, требующие решения Planner:** решить, достаточно ли fail-closed TaskStatus.FAILED с сохранением execution progress при Reviewer model error или нужен отдельный retry/review-pending lifecycle.
- **Обязательные документы в PR:** для этой исследовательской задачи постановка была предоставлена в чате; отчёт находится в `docs/stage-11/report/`. Production-контракты и план не менялись.

---

**Важно:** это архитектурное исследование и предложение минимального объёма реализации. Оно не является разрешением на реализацию и не означает приёмку Stage 11.C. Следующая постановка на реализацию должна быть подготовлена Planner и отдельно одобрена пользователем.
