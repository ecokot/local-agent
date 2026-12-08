# Отчёт исследования — LA-11C-INTEGRATION-RESEARCH-01

## 1. Идентификация

- **Проект:** local-agent
- **Этап / подэтап:** Stage 11.C — архитектурно-техническое исследование интеграции локальной LLM
- **ID задачи:** LA-11C-INTEGRATION-RESEARCH-01
- **Название задачи:** Исследование минимальной архитектуры интеграции ModelClient, ModelRouter и реальных Planner/Reviewer
- **Постановка / её версия:** текст LA-11C-INTEGRATION-RESEARCH-01 предоставлен пользователем в чате и явно одобрен пользователем 08.12.2026. Отдельный файл/commit постановки в репозитории не указан.
- **Базовая ветка и полный commit:** `main`, `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **Проверенный итоговый HEAD исходного кода:** `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **Среда выполнения:** исследование GitHub-репозитория; файлы читались по фиксированному commit. Локальная Windows-среда, Python, pytest, Ruff и локальная LLM не запускались.
- **Рабочая ветка:** `stage-11c-integration-research`
- **Итоговый commit / PR:** актуальный HEAD ветки `stage-11c-integration-research` (точный SHA приведён в handoff); PR не создавался.

## 2. Краткий результат

На актуальном `main` подтверждено, что текущие Protocol-контракты позволяют интегрировать реальные модельные Planner и Reviewer без изменения публичных сигнатур. Минимальная архитектура — две реализации существующих Protocol, использующие общий `ModelClient`, `ModelRouter` и раздельные экземпляры `ContextManager`.

Executor не должен становиться LLM-агентом. Его роль уже может выполнять `ToolExecutorAdapter`, который передаёт шаги в Python-контролируемый `ToolExecutor`. ApprovalManager, StateManager, ExecutionRecorder, VerificationExecutor и RecoveryManager остаются authoritative Python-компонентами. Модель не получает прямого доступа к инструментам и не может самостоятельно подтвердить план или действие.

Главный недостающий элемент — composition root: `main()` создаёт только stub agents, не создаёт ModelClient/ModelRouter и не подключает ToolExecutorAdapter/ToolExecutor. Дополнительно отсутствует конфигурация model IDs и endpoint для штатного приложения. ContextManager реализован как простой временный контейнер сообщений, но не используется агентами или Orchestrator.

**Рекомендация:** первая интеграция должна включать ModelPlanner и ModelReviewer, общий локальный ModelClient, маршрутизацию ролей и штатную сборку существующего ToolExecutorAdapter. Не менять Protocol и основные модели без необходимости. Роль Coder отложить. Существующий ContextManager использовать для короткого, явно собранного контекста каждого вызова, не вводя долговременную память.

Обнаружено важное состояние, требующее решения при реализации: при ошибке Reviewer/Planner.revise_plan Orchestrator сейчас переводит задачу в FAILED и очищает durable progress Adapter. После успешного исполнения инструментов это может удалить сохранённый плановый прогресс, хотя записи фактических вызовов остаются в ExecutionRecorder. Для модельных ошибок после исполнения следует сохранить доказательства и не запускать инструменты повторно. Полноценное возобновление только стадии ревью потребует отдельного решения по состояниям и persistence и не должно добавляться неявно в эту интеграцию.

Никакие исходники, тесты, конфигурация или документы проекта не менялись. Модель и инструменты не запускались.

## 3. Выполнение требований

В постановке не были назначены формальные REQ-ID. Для трассировки использованы ссылки на исходные разделы постановки; идентификаторы требований не выдумывались.

| ID / раздел | Статус: выполнено / частично / не выполнено | Реализация и доказательство | Комментарий |
|---|---|---|---|
| §3.1 Подключение модели | выполнено | Изучены ModelClient, ModelRouter, main(), pyproject.toml; предложены создание клиента в composition root и env-конфигурация. | Код не изменялся. |
| §3.2 Роль Planner | выполнено | Planner Protocol и строгая Pydantic-модель Plan позволяют создать ModelPlanner без изменения контракта. | Описаны сериализация, валидация, ошибки и сохранение PLAN_APPROVAL. |
| §3.3 Роль Reviewer | выполнено | Reviewer Protocol и ReviewResult позволяют создать ModelReviewer без изменения контракта. | Python VerificationReport остаётся авторитетным. |
| §3.4 Executor и исполнительный контур | выполнено | Изучены Orchestrator, ToolExecutorAdapter, ToolExecutor, ApprovalManager, StateManager и ExecutionRecorder. | Рекомендуется ToolExecutorAdapter как Executor; LLM-исполнитель не нужен. |
| §3.5 Роль Coder | выполнено | Проверены Protocol, agents directory, ModelRouter и тесты. | Coder Protocol/реализация отсутствуют; рекомендация — отложить. |
| §3.6 Контекст модели | выполнено | Изучен ContextManager и его тесты. | Достаточно ограниченного контекста на каждый вызов; долговременная память не нужна. |
| §3.7 Надёжность и безопасность | выполнено | Изучены исключения ModelClient, валидация Plan/ReviewResult и fail-closed исполнительный контур. | Определены безопасные правила ошибок, retry и лимитов для реализации. |
| §3.8 Конфигурация и запуск | выполнено | Проверены defaults ModelClient, ModelRouter и composition root. | Предложены локальные env-параметры и отсутствие тихого fallback на заглушки. |
| §4 Ожидаемый результат, пункты 1–10 | выполнено | Раздел 6 этого отчёта. | Предложены архитектура, ответственность ролей, composition root, тесты и этапы реализации. |

## 4. Критерии приёмки

В постановке критерии перечислены без AC-ID. Ниже каждый критерий отражён отдельно в исходном порядке.

| ID / критерий | Результат: пройден / не пройден / не проверен | Доказательство | Комментарий |
|---|---|---|---|
| Выводы подтверждены актуальным кодом и тестами | пройден | Зафиксирован main SHA; ключевые исходники и тесты прочитаны по нему. | Тесты не запускались, поскольку код не менялся; их фактическое покрытие проанализировано. |
| Определено, как реальная модель попадёт в штатный цикл приложения | пройден | Схема ModelPlanner/ModelReviewer через Orchestrator приведена в §6. | Текущий main этого не делает. |
| Определены обязанности ролей и границы Executor | пройден | Раздел «Роли» в §6. | Executor остаётся ToolExecutorAdapter. |
| Определено использование ModelRouter | пройден | Раздел «ModelClient и ModelRouter» в §6. | Роли planner/reviewer; одна модель допустима для обеих ролей. |
| Рассмотрены необходимые изменения ContextManager | пройден | Раздел «Контекст» в §6. | Для первого цикла достаточно текущего простого контейнера сообщений. |
| Учтены approval и recovery-контракты | пройден | Раздел «Безопасность и восстановление» в §6. | Выделен риск очистки durable progress при model failure после исполнения. |
| Предложен минимальный план последующей реализации | пройден | План реализации в §6. | Этапы реализации отделены от настоящего исследования. |
| Неподтверждённые предположения и ограничения явно обозначены | пройден | Разделы §6, §7 и §11. | Runtime-совместимость конкретного локального сервера требует отдельной проверки. |

## 5. Изменённые файлы

| Файл | Вид изменения | Назначение |
|---|---|---|
| `docs/stage-11/report/LA-11C-INTEGRATION-RESEARCH-01.md` | добавлен | Архитектурно-технический отчёт исследования. |

Другие файлы не изменялись. Production-код, тесты, конфигурация, `plan.MD`, `MODULE_CONTRACTS.md`, `PROJECT_STRUCTURE.txt`, БД и Workspace не затрагивались.

## 6. Технические решения и отклонения

### Текущая архитектура и фактические связи

Проверенная ветка `main` указывает на `3288faa9e1f2981df5351ffd69e2737fa0632959`. Содержимое ключевых файлов сверено по этому commit.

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

Фактические связи и пробелы:

- `main()` открывает StateManager, ApprovalManager и ExecutionRecorder, выполняет RecoveryManager до UI, затем вызывает `get_stub_agents()`.
- Orchestrator получает Planner, Executor, Reviewer и VerificationExecutor через конструктор. Он не создаёт модельные клиенты и не выбирает модели.
- ModelClient и ModelRouter не импортируются и не вызываются в composition root/Orchestrator.
- ContextManager не вызывается ни Orchestrator, ни ModelClient автоматически.
- ToolExecutorAdapter существует как реализация Executor, но main его не создаёт.
- ToolExecutor и его фиксированный реестр инструментов существуют, но main не создаёт ToolExecutor.
- В `agents/` находятся Protocol, заглушки и ToolExecutorAdapter; модельных реализаций Planner/Reviewer и Coder нет.
- ModelClient не ограничивает число output tokens и длину полученного текста; прикладной адаптации ответа LLM к Plan/ReviewResult нет.

### Предлагаемая схема взаимодействия

```text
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
    +--> ошибка/лимит ревизий: безопасное завершение без автозапуска инструментов
```

Отдельный путь восстановления: `main() → RecoveryManager.recover() → UserInterface → явное решение пользователя → Orchestrator continuation → ToolExecutorAdapter`. RecoveryManager не обращается к модели и не запускает инструменты. При продолжении используется сохранённый Plan и исходные approval/invocation provenance, а не новая генерация плана.

### Planner и Reviewer

Рекомендуется добавить две реализации существующих Protocol:

**ModelPlanner**
- `create_plan(task)`: отправляет модели описание задачи и минимальные сведения о доступных возможностях; получает JSON Plan и валидирует его через Pydantic.
- `revise_plan(task, previous_plan, feedback)`: получает исходный план и замечания Reviewer; возвращает новый Plan.
- Не вызывает инструменты, не читает файлы напрямую, не меняет состояние и не подтверждает собственный план.
- Любая ревизия проходит через новый PLAN_APPROVAL.

Существующие сигнатуры `Planner.create_plan(Task) -> Plan` и `Planner.revise_plan(Task, Plan, str) -> Plan` достаточны. Изменение Protocol не требуется.

**ModelReviewer**
- Получает одобренный Plan, итоговый ExecutionResult, результаты шагов и Python VerificationReport.
- Возвращает только решение `approved` и текст `feedback`.
- Не запускает тесты и не устанавливает факт существования файлов.
- Не может изменить VerificationReport: Orchestrator уже заменяет `review.verification_report` результатом VerificationExecutor.
- При отказе даёт конкретные замечания, которые Planner использует для новой версии плана; новый план снова требует PLAN_APPROVAL.

Существующей сигнатуры `Reviewer.review(Plan, ExecutionResult) -> ReviewResult` достаточно. Для ответа модели рекомендуется отдельная внутренняя strict response-модель только с `approved: bool` и `feedback: str`, после чего создаётся публичный ReviewResult.

### Executor и Coder

**Executor:** использовать существующий `ToolExecutorAdapter`, без LLM. Он принимает одобренный Plan, восстанавливает durable progress, передаёт action/parameters в ToolExecutor и возвращает ExecutionResult. ToolExecutor остаётся единственной точкой запуска фиксированного набора инструментов: проверяет имя и параметры, approval конкретного действия, записывает ExecutionRecorder и только затем запускает инструмент.

Не добавлять LLM Executor: он дублировал бы Planner и размывал бы границу между предложением действия и исполнением.

**Coder:** отложить. В репозитории нет Coder Protocol или реализации. Тест ModelRouter содержит произвольный ключ `coder`, но это подтверждает только возможность хранить такую строку в mapping. Для первой интеграции Planner может сформировать шаги и параметры действий, а ToolExecutorAdapter выполнит их через существующие create_file/write_file/run_tests и другие фиксированные инструменты. Выделение Coder сейчас потребовало бы нового контракта и отдельного цикла. Вернуться к роли после первого рабочего цикла/Stage 12, если появится подтверждённая необходимость отделить генерацию крупных артефактов от планирования.

### ModelClient и ModelRouter

Текущий ModelClient использует OpenAI-compatible Chat Completions API:
- endpoint по умолчанию `http://localhost:1235/v1`;
- API key по умолчанию `lm-studio` (локальный placeholder);
- timeout 120 секунд;
- `max_retries=0`;
- `DefaultHttpx2Client(trust_env=False)`;
- `complete(model, messages, temperature=0.2) -> str`;
- ошибки разделены на ModelConnectionError, ModelRequestError и ModelResponseError;
- `close()` закрывает клиент.

ModelClient — транспортный клиент, а не агент. Он не должен знать про Plan, ReviewResult, task ID, approval или tools.

ModelRouter должен выбираться по role keys:
- `planner` → model ID Planner;
- `reviewer` → model ID Reviewer.

Одна модель допустима для обеих ролей, если обе записи указывают на один model ID. ModelRouter сейчас проверяет непустой mapping и значения, возвращает model ID, неизвестная роль вызывает `ValueError`. Он не выбирает endpoint и не создаёт ModelClient. Один ModelClient может отправлять запросы к одному локальному endpoint с разными model IDs. Несколько независимых endpoint на роль для первой интеграции не нужны.

Предлагаемые переменные окружения без новой зависимости:
- `LOCAL_AGENT_MODEL_BASE_URL` — по умолчанию `http://localhost:1235/v1`;
- `LOCAL_AGENT_MODEL_API_KEY` — по умолчанию существующий placeholder `lm-studio`;
- `LOCAL_AGENT_MODEL_TIMEOUT` — по умолчанию 120 секунд, проверять положительное конечное число;
- `LOCAL_AGENT_MODEL_ID` — общий model ID;
- `LOCAL_AGENT_MODEL_PLANNER` и `LOCAL_AGENT_MODEL_REVIEWER` — необязательные переопределения общего ID;
- `LOCAL_AGENT_MODEL_MAX_TOKENS` — добавить после проверки поддержки параметра конкретным локальным OpenAI-compatible сервером.

Если общий и ролевые model IDs отсутствуют, приложение должно сообщить ошибку конфигурации до создания задачи, а не незаметно возвращаться к заглушкам. Stub agents оставить для unit-тестов и явного тестового режима. API key не логировать и не передавать в контекст. По умолчанию использовать loopback endpoint; облачный сервис для работы не требуется.

Сейчас `complete()` не передаёт max_tokens/max_completion_tokens, не ограничивает длину messages и не ограничивает длину возвращённого текста. Для реализации добавить контролируемый output token limit (проверив совместимость SDK-параметра на локальном сервере), post-response character limit и лимит контекста до отправки. Не считать JSON Schema/response_format гарантированным для любого OpenAI-compatible сервера: переносимый минимум — JSON-only prompt и локальная Pydantic-валидация.

### ContextManager

Текущий ContextManager:
- принимает только system/user/assistant;
- требует system message первым;
- не допускает пустое сообщение;
- возвращает копии сообщений;
- умеет очищать список;
- не хранит данные в SQLite, не загружает файлы и не имеет лимитов размера.

Для первой интеграции этого достаточно как контейнера сообщений. Не превращать его в память или менеджер истории. Использовать отдельный экземпляр для ModelPlanner и ModelReviewer; перед каждым вызовом очищать контекст и собирать только нужные сообщения. Стабильные инструкции роли помещать в system message, данные Task/Plan/ExecutionResult передавать отдельным user payload (JSON). Не переносить переписку между задачами и ролями.

Контекст:
- Planner create_plan: Task ID при необходимости, описание задачи и краткое описание разрешённых возможностей;
- Planner revise_plan: Task, previous Plan и feedback Reviewer;
- Reviewer: Plan, ExecutionResult.step_results, errors/output и Python VerificationReport.

Не включать секреты, API key, необработанные логи целиком или неограниченные tool outputs. Ограничивать размер до вызова модели; большие outputs заменять безопасной сводкой/ограниченными фрагментами с явной отметкой усечения. Историю SQLite в ContextManager загружать не требуется: актуальные объекты передаются через Protocol, а при resume используется сохранённый approved Plan.

### Валидация, ошибки и безопасность

Planner должен получать JSON по схеме Plan, затем ограниченный по размеру ответ проходит `Plan.model_validate_json(...)` в strict-режиме. Отклоняются лишние поля, неправильные типы, пустые шаги/критерии, повторяющиеся criterion IDs и отсутствие обязательного критерия. Ответ, не прошедший проверку, не передаётся в Orchestrator и не создаёт approval.

Важно: `PlanStep.action` сейчас является произвольной непустой строкой, а `parameters` — `dict[str, Any]`. Это не разрешает произвольное исполнение: финальная allowlist/parameter validation находится в ToolExecutor. Неизвестный action должен завершиться безопасной ошибкой без dispatch. В будущем можно добавить preflight-валидацию допустимых действий до показа плана, но не дублировать реестр инструментов в Planner.

Reviewer должен возвращать JSON только с `approved` и `feedback`, валидировать его отдельной strict response-моделью с `extra="forbid"`, затем создавать ReviewResult. Не принимать от модели VerificationReport или статус задачи. Ошибка/пустой/невалидный ответ не считается одобрением.

Правила ошибок:
- недоступность endpoint/timeout: ограниченный запрос, ошибка возвращается агенту; инструменты не запускаются;
- API error/неизвестная модель: безопасная диагностика, без бесконечных повторов;
- пустой ответ/невалидный JSON/несовпадение схемы: fail closed; approval не создаётся;
- неизвестная роль/отсутствующий model ID: ошибка конфигурации до начала задачи;
- слишком большой prompt/ответ: отклонить до передачи следующему слою;
- повторные ошибки: максимум одна дополнительная попытка для временной connection/timeout ошибки на уровне агента; ошибки конфигурации, auth, schema и пустой ответ автоматически не повторять. Допустим ещё более простой MVP с нулём retry и явным повтором пользователем. Общий retry manager не нужен.

**Риск сохранения состояния:** Orchestrator сейчас при исключении Executor/Verification/Reviewer переводит задачу в FAILED и вызывает `clear_execution_progress()`; при исключении Planner.revise_plan также очищает progress. Для ошибки Planner.create_plan это приемлемо, так как действий ещё не было. Для ошибки Reviewer или revise_plan после полного исполнения это может удалить durable plan progress, хотя записи фактических вызовов остаются в ExecutionRecorder. Минимальное требование интеграции: model failure не вызывает повторный ToolExecutor dispatch; execution evidence сохраняется; задача не становится SUCCEEDED без валидного Reviewer; отсутствие ответа не считается approval. Возможность retry только стадии ревью потребует отдельного проектирования состояния REVIEW_PENDING/сохранённого review input. Не добавлять её неявно. MVP может завершать задачу FAILED, но должен сохранить evidence/progress и не выполнять инструменты повторно.

Существующие гарантии:
- PLAN_APPROVAL отдельно от ACTION_APPROVAL;
- модель возвращает Plan, а не approval decision;
- Plan сохраняется ApprovalManager до исполнения;
- ToolExecutorAdapter получает исходные plan approval ID/revision через `set_plan_approval_context`;
- ToolExecutor проверяет allowlist, параметры и approval конкретного действия;
- ApprovalManager связывает approval с task, action type и hash параметров;
- ExecutionRecorder фиксирует invocation ID и approval provenance;
- RecoveryManager только классифицирует состояние, не вызывает модель и не запускает инструменты;
- продолжение после перезапуска требует явного выбора пользователя и проверки сохранённого approval/progress;
- отсутствующие/UNCERTAIN/DISPATCHING/повреждённые invocation остаются fail-closed.

### Изменения composition root

В `src/local_agent/__init__.py:main()` предлагается:

1. Прочитать и проверить endpoint, timeout и model IDs.
2. Создать один ModelClient.
3. Создать ModelRouter с ключами planner/reviewer.
4. Создать ModelPlanner и ModelReviewer; каждому передать собственный ContextManager.
5. Создать Workspace и существующие Python-инструменты.
6. Создать ToolExecutor со всеми обязательными зависимостями: ListDirectoryTool, ReadFileTool, CreateFileTool, WriteFileTool, GetDiffTool, RunCommandTool, RunTestsTool, GitTool и ExecutionRecorder.
7. Создать ToolExecutorAdapter с тем же StateManager, который используется Orchestrator.
8. Создать VerificationExecutor с теми же Workspace/RunCommandTool/RunTestsTool.
9. Сохранить текущий порядок: RecoveryManager.recover() до запуска UserInterface.
10. Создать Orchestrator с ModelPlanner, ToolExecutorAdapter, ModelReviewer и VerificationExecutor.
11. В `finally` закрыть ModelClient; текущие context managers закрывают SQLite/ExecutionRecorder.

ModelClient/ModelRouter не создавать внутри Orchestrator или агентов по отдельности. Агенты получают зависимости через конструкторы.

Для изолированных тестов предпочтительна тестируемая функция сборки зависимостей с явными аргументами (paths/client/router/tool factories), но не новый универсальный ApplicationManager/Container. Если для будущего E2E потребуется конфигурировать DB/Workspace из CLI, это отдельное небольшое расширение: текущий main жёстко использует `data/agent.db`, `data/traces` и `project_root`.

ToolExecutor требует GitTool, а GitTool проверяет, что Workspace является корнем Git-репозитория. Поэтому временный Workspace для интеграционного теста должен быть отдельным Git-репозиторием либо тестовая композиция должна безопасно подменить только GitTool, если Git-операции не являются предметом сценария.

### Минимальный план последующей реализации

| Подэтап | Содержание | Критерий приёмки |
|---|---|---|
| I-1 Model agents | Добавить ModelPlanner и ModelReviewer на существующих Protocol; JSON parsing и Pydantic validation. | Валидные Plan/ReviewResult; malformed/empty/extra fields fail closed; прямых tool calls нет. |
| I-2 Model config/router | Подключить env-настройки; создать один ModelClient и ModelRouter с planner/reviewer; корректно закрывать client. | Одна модель работает для обеих ролей; разные IDs маршрутизируются; неизвестная роль/пустая конфигурация даёт понятную ошибку. |
| I-3 Composition root | Подключить ModelPlanner, ToolExecutorAdapter и ModelReviewer; собрать ToolExecutor и инструменты; сохранить recovery before UI. | Тест main подтверждает wiring, общие StateManager/ApprovalManager/Recorder и закрытие ресурсов. |
| I-4 Safety/error regression | Обработать model errors, лимиты контекста/ответа и сохранение execution evidence при Reviewer failure. | Ошибка модели не создаёт approval/tool dispatch; completed invocation не запускается повторно. |
| I-5 Integration tests | Fake ModelClient + реальные model agents + ToolExecutorAdapter/ToolExecutor с тестовыми инструментами; без реальной LLM в pytest. | Полный fake-backed flow PLAN_APPROVAL → ACTION_APPROVAL → execution → verification → Reviewer; resume сохраняет IDs и не повторяет завершённые действия. |

Предполагаемые затрагиваемые модули и тесты:
- новые `src/local_agent/agents/model_planner.py`, `model_reviewer.py`;
- `src/local_agent/__init__.py` — composition root и lifecycle ModelClient;
- `src/local_agent/model_client.py` — output token/response limits и нормализация ошибок;
- `src/local_agent/model_router.py` — вероятно, без изменений;
- `src/local_agent/context_manager.py` — вероятно, без изменений;
- `src/local_agent/orchestrator.py` — минимальная обработка ошибок модели и сохранение durable progress после исполнения;
- `models/plan.py`, `models/agent.py` — оставить без изменений, если тесты не выявят конкретную необходимость;
- тесты: `test_model_client.py`, `test_model_router.py`, `test_context_manager.py`, `test_agent_protocols.py`, `test_agent_models.py`, `test_orchestrator.py`, `test_application_startup.py`, `test_tool_executor_adapter.py`, `test_tool_executor.py`, `test_approval_manager.py`, `test_recovery_manager.py`;
- новый `test/integration/test_model_agent_orchestration.py`.

Новая зависимость не требуется: OpenAI client и Pydantic уже присутствуют в pyproject.toml.

### Отклонения от постановки

- Нет. Исследование выполнено по всем направлениям §3.1–§3.8 и ожидаемым результатам §4.
- Никакие production-контракты не менялись.
- Не запускались модель, инструменты и пользовательские испытания — это прямое ограничение задачи.

### Известные ограничения и риски

- Runtime-совместимость параметра output token limit и JSON поведения должна быть проверена на фактическом OpenAI-compatible сервере.
- Текущий Orchestrator очищает durable progress при некоторых исключениях после исполнения; это требует решения перед модельной интеграцией.
- Полноценный retry только стадии ревью потребует отдельного lifecycle/persistence решения.
- Не заявляется качество ответов конкретной модели; исследована только программная архитектура.

## 7. Тесты и проверки

| Проверка | Команда / сценарий | Кто запускал | Среда | Результат | Подробности / commit |
|---|---|---|---|---|---|
| Проверка baseline | Получение branch main и commit metadata; чтение файлов по SHA | Developer | GitHub | выполнено | main = `3288faa9e1f2981df5351ffd69e2737fa0632959`. |
| Анализ исходников | Чтение source files по фиксированному commit | Developer | GitHub | выполнено | ModelClient, ModelRouter, ContextManager, Protocol, модели, Orchestrator, composition root и execution chain. |
| Анализ тестов | Чтение связанных unit/integration tests | Developer | GitHub | выполнено | Существующие тесты не запускаются в рамках архитектурного исследования. |
| pytest | Не запускался | — | — | не запускался | Код и тесты не менялись; запуск не требуется для чтения архитектуры. |
| Ruff / lint | Не запускался | — | — | не запускался | Локальная рабочая копия не использовалась. |
| Diff check | Не запускался | — | — | не запускался | GitHub compare подтверждает один добавленный отчёт; локальный diff check не выполнялся. |
| Реальная локальная LLM | Не запускалась | — | — | не запускалась | Прямой запрет постановки. |
| Реальные инструменты | Не запускались | — | — | не запускались | Прямой запрет постановки. |

### Изученные тесты и фактическое покрытие

- `test/test_model_client.py`: проверяет возврат текста и пустой choices response; не проверяет model agent parsing, output limits и integration.
- `test/test_model_router.py`: проверяет выбор model ID, неизвестную роль и пустой mapping.
- `test/test_context_manager.py`: проверяет сообщения, system-first, запрет пустого сообщения, clear и возврат копии.
- `test/test_agent_protocols.py`: проверяет структурную совместимость fake Planner/Executor/Reviewer с Protocol.
- `test/test_agent_models.py`: проверяет strict/extra-forbid поведение ExecutionResult и ReviewResult.
- `test/test_plan_models.py`: проверяет Plan/PlanStep и verification criteria.
- `test/test_orchestrator.py`: проверяет жизненный цикл на заглушках/fakes, approval, execution, verification, reviewer и revise flow.
- `test/test_application_startup.py`: проверяет startup recovery до UI и закрытие recorder.
- `test/test_tool_executor_adapter.py`, `test/test_tool_executor.py`, `test/test_approval_manager.py`, `test/test_recovery_manager.py`: покрывают durable progress, approval, invocation identity, replay protection и recovery.
- `test/integration/`: содержит execution backend и Git adapter integration; интеграции ModelClient с Planner/Reviewer нет.

## 8. Git-состояние

- **Ветка:** `stage-11c-integration-research`
- **Базовый commit:** `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **HEAD при передаче на ревизию:** актуальный HEAD ветки `stage-11c-integration-research`; точный SHA приведён в handoff.
- **Итоговый commit:** актуальный HEAD ветки `stage-11c-integration-research`; точный SHA приведён в handoff.
- **PR head SHA:** не создавался.
- **PR:** нет.
- **git status:** локальный git status не запускался; рабочая ветка создана от точного main SHA, commit добавляет только отчёт.
- **git diff --stat:** GitHub compare `3288faa9...` → текущий HEAD ветки: 1 file changed, 411 insertions, 0 deletions.
- **git diff --check:** не запускался.
- **Пользовательские изменения до начала работы:** не проверялись, так как локальная рабочая копия не использовалась.
- **Незакоммиченные изменения после работы:** локальное состояние не проверялось; в GitHub ветке итоговый commit зафиксирован.

main остался на `3288faa9e1f2981df5351ffd69e2737fa0632959`; изменений main не выполнялось.

## 9. Подтверждения и разрешения

- Пользователь явно подтвердил проведение исследования в текущем чате.
- Разрешение относится только к исследованию и созданию отчёта.
- Разрешение на реализацию интеграции, изменение публичных контрактов или запуск модели не выдавалось.
- Не требовались подтверждения на действия с инструментами приложения: такие действия не выполнялись.

## 10. Самопроверка Project Developer

- **REQ-ID:** формальные REQ-ID в постановке отсутствуют; все восемь направлений §3 и десять пунктов §4 отражены в разделе 3 отчёта.
- **AC-ID:** формальные AC-ID отсутствуют; все критерии раздела 6 постановки отражены отдельно в разделе 4 отчёта.
- **Блокеры:** нет блокера для архитектурного предложения. Для реализации требуется решить поведение Orchestrator при ошибке модели после успешного исполнения и определить конкретные env names/лимиты.
- **Рекомендуемое состояние:** готово к независимой проверке Planner; это исследование, не разрешение на реализацию.

## 11. Передача на независимую проверку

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

**Важно:** Project Developer предоставляет факты и самопроверку. Это архитектурное исследование, не разрешение на реализацию и не заявление о приёмке Stage 11.C. Следующая постановка на реализацию должна быть подготовлена Planner и отдельно одобрена пользователем.
