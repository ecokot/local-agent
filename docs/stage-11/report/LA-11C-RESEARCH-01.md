# Отчёт исследования Stage 11.C

## 1. Идентификация

- **Проект:** local-agent
- **Этап / подэтап:** 11.C — подготовка сквозного испытания Action Approval Recovery
- **ID задачи:** LA-11C-RESEARCH-01
- **Название задачи:** Исследование интерфейсов и проектирование сценария сквозного испытания 11.C
- **Постановка / её версия:** [LA-11C-RESEARCH-01.md, v1](https://github.com/ecokot/local-agent/blob/1f2b731213ff1969d08cdfb1dfa2722db8e962e7/docs/stage-11/task/LA-11C-RESEARCH-01.md); одобрение зафиксировано commit `1f2b731213ff1969d08cdfb1dfa2722db8e962e7`, точный одобренный текст — `7962d114655e1e923f153a7941d08db3f981ac04`
- **Базовая ветка и полный commit:** `main`, `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **Проверенный итоговый HEAD исходного кода:** `3288faa9e1f2981df5351ffd69e2737fa0632959`
- **Среда выполнения:** чтение удалённого репозитория GitHub; локальная рабочая копия Windows не использовалась. Python/uv и локальная модель не запускались.
- **Рабочая ветка:** `stage-11c-research-task`
- **Итоговый commit / PR:** отчёт добавляется отдельным commit в указанную рабочую ветку; PR не создавался. SHA commit отчёта передаётся вместе с результатом работы.

## 2. Краткий результат

Исходники, тесты и контракты изучены на точном baseline `3288faa9e1f2981df5351ffd69e2737fa0632959`. Постановка v1 и её одобрение проверены отдельно: commit `7962d114655e1e923f153a7941d08db3f981ac04` содержит исходный текст, а следующий commit `1f2b731213ff1969d08cdfb1dfa2722db8e962e7` изменяет только поля фиксации одобрения в разделе 12.

**Главный результат исследования — полный заявленный сценарий с реальной локальной моделью нельзя провести через штатный composition root текущего baseline без дополнительной интеграции или отдельного временного bootstrap-кода.**

Причины:

1. `ModelClient` реализован как самостоятельный OpenAI-compatible клиент, но `Orchestrator` его не вызывает. В `main()` подключены `StubPlanner`, `StubExecutor` и `StubReviewer` через `get_stub_agents()`.
2. Штатный `main()` не подключает `ToolExecutor` и `ToolExecutorAdapter`. Поэтому штатный запуск не создаёт Action Approval для `create_file` и не проверяет восстановление реального исполнительного контура.
3. Штатный `main()` жёстко выбирает `data/agent.db`, `data/traces` и корень репозитория как Workspace. Параметров CLI или конфигурации для отдельной БД и Workspace в проверенном entry point нет.

При этом компоненты, необходимые для изолированного испытания исполнительного контура, существуют и имеют подходящие конструкторы. `ToolExecutorAdapter` сохраняет прогресс и invocation identity в SQLite; `RecoveryManager` классифицирует состояние при старте, но не запускает инструмент; `UserInterface` предоставляет явное продолжение задачи и подтверждение действия. Тесты уже проверяют восстановление ожидающего подтверждения после пересоздания Adapter и SQLite-соединений, но используют подменные инструменты, а не полный реальный стек с локальной моделью.

Итог: подготовлен достоверный технический план и доказательная модель для исполнительной части, но сценарий «реальная модель → штатный Orchestrator → реальный ToolExecutorAdapter» имеет блокер интеграции. Никакие production-код, тесты, конфигурация или пользовательские данные не менялись; модель и инструмент не запускались.

## 3. Выполнение требований

| ID | Статус: выполнено / частично / не выполнено | Реализация и доказательство | Комментарий |
|---|---|---|---|
| REQ-01 | выполнено | Все выводы привязаны к файлам и тестам baseline `3288faa9e1f2981df5351ffd69e2737fa0632959`; ссылки приведены в разделах 6–8. | Текст постановки и факт одобрения проверены по отдельным commit рабочей ветки. |
| REQ-02 | частично | Описана последовательность остановки на Action Approval, восстановления, явного решения, продолжения и повторного запуска; механизмы подтверждаются `RecoveryManager`, `Orchestrator`, `ToolExecutorAdapter` и тестами. | Сквозное прохождение с реальной локальной моделью не может быть запущено штатным приложением: ModelClient не интегрирован, а main использует заглушки. |
| REQ-03 | частично | Фактические методы и CLI-пункты подтверждены исходниками: `main()`, `UserInterface.run()`, `_continue_task()`, `Orchestrator.get_continuation_context()`, `execute_approved_plan()`. | Нельзя дать достоверную штатную команду запуска изолированного сценария с реальной моделью и Adapter: текущий entry point не принимает изолированные пути и не подключает эти компоненты. Неизвестные команды не предлагаются. |
| REQ-04 | частично | Подтверждены безопасный контракт `create_file`, ограничения Workspace, durable progress и invocation identity, а также таблицы SQLite и методы ExecutionRecorder. | Тесты Adapter используют FakeTool; реальное создание файла через полный связанный стек в рамках исследования не выполнялось. |
| REQ-05 | частично | Изучены `ModelClient`, `ModelRouter`, `ContextManager` и `check_model.py`; указаны endpoint и пример model ID. | Есть отдельная проверка подключения к модели, но нет действующего Model-backed Planner, передающего модельный Plan в Orchestrator. |
| REQ-06 | выполнено | Все обнаруженные ограничения и минимальные варианты решения описаны в разделах 6 и 9. | Никакие изменения не выполнялись. |
| REQ-07 | частично | Отчёт содержит карту компонентов, сценарную таблицу, схему изоляции, доказательства, SQL-запросы и список данных для пользователя. | Полностью исполнимый сквозной сценарий с реальной моделью не может быть предложен без выхода за текущие ограничения/изменения интеграции. |

## 4. Критерии приёмки

| ID | Результат: пройден / не пройден / не проверен | Доказательство | Комментарий |
|---|---|---|---|
| AC-01 | пройден | Ссылки на исходники, тесты и контракты baseline приведены в разделах 6–8. | Выводы ограничены фактически изученным кодом. |
| AC-02 | не пройден | Логика восстановления и продолжения существует, но штатный entry point использует заглушки и не подключает ToolExecutorAdapter. | Полный цикл с реальной моделью не может быть выполнен через текущее приложение. |
| AC-03 | частично | Подтверждённые методы, CLI-меню и поля SQLite указаны в таблице сценария и разделе 8. | Штатная команда для запуска изолированного полного сценария отсутствует; она не выдумывается. |
| AC-04 | частично | `Workspace.resolve_path`, `CreateFileTool.execute`, `ToolExecutor.execute`, `ExecutionRecorder.get_invocation` и тесты Adapter подтверждают безопасную схему. | Наблюдение реального выполнения не проводилось; интеграционные тесты используют FakeTool. |
| AC-05 | частично | Endpoint `http://localhost:1235/v1`, timeout и пример модели указаны в `model_client.py` и `check_model.py`. | Реальная модель не подключена к Planner/Orchestrator. |
| AC-06 | пройден | В исследовании не изменялись production-код, тесты, конфигурация, БД или Workspace; запуск модели и инструментов не производился. | Блокеры и варианты решения указаны явно. |
| AC-07 | не пройден | Отчёт подготовлен по требуемому пути и содержит план, таблицу и список доказательств. | Критерий требует готовую исполнимую последовательность полного испытания, а она заблокирована отсутствием интеграции ModelClient и штатного подключения Adapter. |

## 5. Изменённые файлы

| Файл | Вид изменения | Назначение |
|---|---|---|
| `docs/stage-11/report/LA-11C-RESEARCH-01.md` | добавлен | Исследовательский отчёт и предложение сценария Stage 11.C. |

Другие файлы не изменялись. Production-код, тесты, конфигурация, план, история разработки, пользовательские БД и Workspace не затрагивались.

## 6. Технические решения и отклонения

### 6.1 Карта фактических компонентов

| Компонент | Фактический интерфейс / назначение | Вывод для Stage 11.C |
|---|---|---|
| Composition root | [`src/local_agent/__init__.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/__init__.py), `main()` | Фиксирует пути `data/agent.db`, `data/traces`, Workspace=project_root; вызывает RecoveryManager, затем создаёт stub agents. |
| ModelClient | [`src/local_agent/model_client.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/model_client.py), `ModelClient.complete()`, `close()` | Самостоятельный OpenAI-compatible клиент. Не реализует Planner и не преобразует текст модели в Plan. |
| ModelRouter | [`src/local_agent/model_router.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/model_router.py), `get_model(role)` | Только сопоставляет роль и model ID; сам модель не вызывает. |
| ContextManager | [`src/local_agent/context_manager.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/context_manager.py) | Хранит сообщения, но автоматически не подключён к Orchestrator или ModelClient. |
| Planner / Executor / Reviewer | [`src/local_agent/agents/protocols.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/agents/protocols.py), [`agents/stubs.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/agents/stubs.py) | Orchestrator получает реализации через конструктор. main передаёт StubPlanner, StubExecutor, StubReviewer. |
| Orchestrator | [`src/local_agent/orchestrator.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/orchestrator.py) | `prepare_task(description)`, `execute_approved_plan(approval_id)`, `get_continuation_context(task_id)`, `reject_plan(approval_id)`, `clear_execution_progress(task_id)`. |
| RecoveryManager | [`src/local_agent/recovery_manager.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/recovery_manager.py), `recover()` | Проверяет task/approval/progress/invocation и классифицирует состояние; не диспетчеризует инструменты. |
| UserInterface | [`src/local_agent/user_interface.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/user_interface.py), `run()` | Меню: 1 — новая задача, 2 — список, 3 — просмотр, 4 — продолжить задачу, 5 — выход. Продолжение требует UUID задачи и явного ответа. |
| ToolExecutorAdapter | [`src/local_agent/agents/tool_executor_adapter.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/agents/tool_executor_adapter.py), `execute()`, `validate_pending_invocation()`, `clear_progress()` | Реализация Executor с durable progress в StateManager и устойчивым invocation ID. В main не подключён. |
| ToolExecutor | [`src/local_agent/execution/tool_executor.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/execution/tool_executor.py), `execute()`, `get_invocation()` | Проверяет параметры и approval; для `create_file` требует Action Approval до начала execution и вызова инструмента. |
| ApprovalManager | [`src/local_agent/approval_manager.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/approval_manager.py) | Хранит PLAN_APPROVAL и отдельное подтверждение действия; `approve()`, `get_pending_approvals()`, `get_approval()`. |
| StateManager | [`src/local_agent/state_manager.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/state_manager.py) | SQLite: tasks, review_history, execution_progress. Конструктор принимает отдельный database_path или готовое connection. |
| ExecutionRecorder | [`src/local_agent/execution/recorder.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/execution/recorder.py) | Отдельное соединение с тем же SQLite-файлом; таблицы executions, execution_events, tool_invocations; JSONL — проекция событий. |
| Workspace / CreateFileTool | [`workspace.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/execution/workspace.py), [`create_file.py`](https://github.com/ecokot/local-agent/blob/3288faa9e1f2981df5351ffd69e2737fa0632959/src/local_agent/execution/tools/create_file.py) | Workspace требует существующий абсолютный каталог и запрещает абсолютные пути, `..`, symlink/junction. create_file создаёт новый UTF-8 файл, не перезаписывает существующий. |

### 6.2 Подтверждённые технические решения

- `Orchestrator.prepare_task()` создаёт задачу и запрашивает `PLAN_APPROVAL`; после явного одобрения `execute_approved_plan()` вызывает переданного Executor.
- Если Executor возвращает `ExecutionResult(waiting_for_approval=True)`, Orchestrator оставляет выполнение приостановленным и не передаёт частичный результат Reviewer.
- `ToolExecutorAdapter` генерирует стабильный invocation ID через UUID5 из task ID, source plan approval ID, revision и step index. Для того же плана/задачи после перезапуска ID должен совпасть.
- Перед dispatch Adapter сохраняет progress со статусом `IN_PROGRESS`; при ответе ToolExecutor `WAITING_FOR_APPROVAL` сохраняет `WAITING_FOR_APPROVAL`, `pending_approval_id` и исходный `invocation_id`.
- Для `create_file` ToolExecutor сначала создаёт/получает Action Approval. Пока он PENDING, ToolExecutor возвращает ожидание до `start_execution()` и до вызова CreateFileTool.
- После явного approve повторный вызов Orchestrator с тем же одобренным планом приводит Adapter к восстановлению ожидающего шага. ToolExecutor повторно проверяет сохранённый invocation и одобрение, после чего выполняет инструмент.
- `ToolExecutor.execute(..., replay_only=True)` не запускает новый инструмент: при отсутствии доказанного SUCCEEDED invocation replay блокируется. DISPATCHING/UNCERTAIN также блокируют автоматический повтор.
- `RecoveryManager.recover()` не запускает инструменты. Для состояния ожидания действия он проверяет совпадение pending approval и prepared invocation.
- `UserInterface._continue_task()` использует `get_continuation_context()`, показывает параметры ожидающего действия и принимает `y/n/c`. При `y` вызывает ApprovalManager.approve(); после этого вызывает `_continue_approved_plan()`.

### 6.3 Безопасное действие

Предпочтительный тестовый шаг — один вызов:

- action: `create_file`
- parameters: `{"path": "stage-11c-proof.txt", "content": "stage-11c action approval recovery proof"}`
- ожидаемый файл: `<isolated-workspace>/stage-11c-proof.txt`

Это безопаснее `write_file`: CreateFileTool требует, чтобы файл ещё не существовал, открывает его в режиме exclusive create и не перезаписывает существующий файл. Ограничение размера — 1 MiB. Workspace блокирует выход за пределы корня. Перед будущим испытанием оператор должен убедиться, что каталог временный, пустой и не содержит symlink/junction; имя файла должно быть уникальным для этого запуска.

`ToolExecutor` объявляет действие `create_file` как требующее approval с action type `CREATE_FILE`. До approve ожидается отсутствие execution record и отсутствие вызова CreateFileTool.

### 6.4 Ограничения изоляции

- `StateManager(database_path)` создаёт родительский каталог и отдельную SQLite DB.
- `ApprovalManager(connection=state_manager.connection, state_manager=state_manager)` должен использовать то же соединение, что и StateManager.
- `ExecutionRecorder(database_path, trace_directory)` открывает отдельное соединение к тому же файлу DB и создаёт каталог trace.
- Этот паттерн подтверждён fixtures в `test/test_recovery_manager.py`.
- `Workspace(root)` требует существующий абсолютный каталог. Каталог должен быть отдельным временным путём вне рабочей директории проекта.
- Реальный `GitTool` при конструировании требует, чтобы Workspace был корнем Git-репозитория, и проверяет это через git. Поэтому при полном ToolExecutor wiring изолированный Workspace нужно предварительно инициализировать как отдельный временный Git-репозиторий либо отдельно согласовать подмену только неиспользуемой Git-зависимости. Никаких Git-операций инструмента в этом сценарии не требуется.
- Для критерия `file_exists` VerificationExecutor проверяет путь непосредственно через Workspace; Docker-команды и RunTestsTool не вызываются. Но конструктор текущего VerificationExecutor всё равно требует передать RunCommandTool и RunTestsTool.

### 6.5 Принятые решения / отклонения

- Не предлагается менять production-код в рамках исследовательской задачи.
- Не предлагается использовать штатный `uv run local-agent` для теста: он направит работу в фиксированные `data/` и Workspace проекта.
- `uv run python check_model.py` подтверждает только доступность endpoint и получение текста от модели; он не доказывает интеграцию ModelClient с Planner/Orchestrator.
- Никакой полный сквозной запуск не выполнялся.

## 7. Тесты и проверки

| Проверка | Команда / сценарий | Кто запускал | Среда | Результат | Подробности / commit |
|---|---|---|---|---|---|
| Анализ исходников | Чтение файлов на commit `3288faa9e1f2981df5351ffd69e2737fa0632959` | Developer | GitHub repository content API | выполнено | Исходники и тесты изучены без запуска кода. |
| Проверка одобрения | Сравнение commit `7962d114655e1e923f153a7941d08db3f981ac04` → `1f2b731213ff1969d08cdfb1dfa2722db8e962e7` | Developer | GitHub commit API | выполнено | Diff фиксирует только заполнение статуса, одобрившего лица, даты и SHA одобренного текста в разделе 12. |
| Тесты ModelClient | Не запускались | — | — | не запускались | По постановке локальная модель не запускается. Прочитан `test/test_model_client.py`. |
| Тесты RecoveryManager | Не запускались | — | — | не запускались | Прочитаны `test/test_recovery_manager.py` и реализация RecoveryManager. |
| Тесты ToolExecutorAdapter | Не запускались | — | — | не запускались | Прочитан `test/test_tool_executor_adapter.py`; сценарии используют FakeTool. |
| Полный pytest | Не запускался | — | — | не запускался | Исследовательская задача не требует тестового прогона; код не менялся. |
| Ruff / lint | Не запускался | — | — | не запускался | Локальная рабочая копия не использовалась. |
| Diff check | Не запускался | — | — | не запускался | Проверка должна быть выполнена в локальной рабочей копии после получения ветки. |
| Реальная локальная модель | Не запускалась | — | — | не запускалась | Прямой запрет постановки. |
| Реальное действие create_file | Не запускалось | — | — | не запускалось | Прямой запрет постановки. |

### 7.1 Существующие тесты, относящиеся к сценарию

- `test/test_recovery_manager.py::test_pending_approval_survives_restart` — показывает, что pending approval и состояние задачи сохраняются между пересозданием SQLite-соединений и RecoveryManager. Этот тест сам по себе не проверяет invocation ToolExecutorAdapter.
- `test/test_tool_executor_adapter.py::test_waiting_approval_survives_adapter_recreation` — показывает восстановление ожидающего шага после пересоздания Adapter; проверяет, что read-only шаг не повторяется, а create_file FakeTool вызывается один раз после approve.
- `test/test_tool_executor_adapter.py::test_completed_steps_survive_adapter_recreation_without_replay` — подтверждает отсутствие повторного вызова завершённых read-only шагов после пересоздания Adapter.
- `test/test_tool_executor_adapter.py::test_completed_plan_progress_survives_sqlite_connection_restart` — проверяет сохранённый COMPLETED progress после закрытия и повторного открытия SQLite соединений; новые FakeTool вызовы не происходят.
- `test/test_tool_executor.py::test_risky_tool_waits_for_approval` и `test_approved_tool_executes` — проверяют границу Action Approval в ToolExecutor; используемые в тестах инструменты являются FakeTool.
- `test/test_create_file.py` — отдельно проверяет реальное создание файла в Workspace, запрет перезаписи, traversal и абсолютных путей.

Эти тесты подтверждают отдельные механизмы, но не являются доказательством полного E2E с локальной моделью и реальным файловым инструментом.

## 8. Предлагаемый сценарий будущего испытания

**Статус сценария:** проект исполнительной части основан на существующих интерфейсах; полный сценарий с локальной моделью заблокирован текущей интеграцией.

### 8.1 Предусловия

1. Windows, Python `>=3.12`, установленное окружение проекта и доступный `uv`; зависимости не обновлять специально для испытания.
2. Локальный OpenAI-compatible сервер LM Studio доступен на `http://localhost:1235/v1`.
3. Имя модели в сервере совпадает с выбранным model ID. В `check_model.py` приведён пример `qwen2.5-coder-7b-instruct`; это не гарантия, что именно эта модель загружена сейчас.
4. Отдельные пути, не вложенные в репозиторий:
   - `<temp-root>/agent.db`
   - `<temp-root>/traces/`
   - `<temp-root>/workspace/`
5. Workspace существует, является абсолютным путём и изолирован от пользовательских данных. Для реального GitTool он должен быть отдельным Git-репозиторием.
6. В Workspace до запуска отсутствует `stage-11c-proof.txt`.
7. До испытания зафиксированы пустые таблицы/состояния для тестовой БД; пользовательская БД не используется.

### 8.2 Проверка доступности модели (не является интеграционным тестом)

Подтверждённая команда отдельной проверки:

```powershell
uv run python check_model.py
```

Скрипт использует ModelClient с endpoint по умолчанию и model ID `qwen2.5-coder-7b-instruct`, печатает полученный текст и закрывает клиент. Успех доказывает только соединение и получение ответа Chat Completions. Он не доказывает, что Orchestrator использует эту модель.

### 8.3 Целевой порядок исполнительного испытания после решения блокера

| Шаг / запуск | Действие оператора | Фактический интерфейс / метод | Ожидаемое состояние | Доказательство |
|---|---|---|---|---|
| Подготовка | Создать отдельные temp DB, traces и Workspace; проверить, что файл назначения отсутствует. Для настоящего GitTool — инициализировать отдельный временный Git-репозиторий. | Конструкторы `StateManager(database_path)`, `ApprovalManager(connection=..., state_manager=...)`, `ExecutionRecorder(database_path, trace_directory)`, `Workspace(root)`; GitTool проверяет корень репозитория. | Пустое изолированное окружение. | Абсолютные пути, отсутствие файла, отдельная БД. |
| Предварительный запуск | Проверить локальный endpoint модели отдельно. | `uv run python check_model.py`. | Получен непустой текст ответа. | Вывод check_model.py; не сохранять ключи/секреты. |
| Запуск 1 | Создать задачу и одобрить план, который содержит ровно один шаг `create_file` и критерий `file_exists`. | В существующем API: `Orchestrator.prepare_task(description)`, затем `ApprovalManager.approve(plan_approval_id)`, затем `Orchestrator.execute_approved_plan(plan_approval_id)`. | Сначала PLAN_APPROVAL APPROVED; затем Adapter сохраняет progress WAITING_FOR_APPROVAL и возвращает pending action approval. | `tasks.status=WAITING_FOR_APPROVAL`; `execution_progress.status=WAITING_FOR_APPROVAL`; `pending_approval_id`; `steps_json[0].invocation_id`; `approvals.action_type=CREATE_FILE,status=PENDING`; invocation PREPARED. Файл отсутствует. |
| Остановка 1 | Завершить процесс после появления Action Approval, не отвечая на запрос подтверждения. | Штатный UI обрабатывает Ctrl+C/EOF как выход без принятия решения; при программном bootstrap закрыть все SQLite соединения штатно. | Нет решения по action approval; инструмент не вызван. | В БД approval остаётся PENDING; файл отсутствует; до approve нет execution row для этого invocation. |
| Запуск 2 — восстановление | Открыть ту же изолированную БД и traces; выполнить startup recovery; открыть меню продолжения и выбрать задачу. | `RecoveryManager(...).recover()`; `UserInterface.run()`; пункт меню 4; `Orchestrator.get_continuation_context(task_id)`. | Task остаётся WAITING_FOR_APPROVAL; continuation context возвращает kind=`action`; исходные plan approval и action approval совпадают с первым запуском. | Тот же task ID, plan approval ID, action approval ID, invocation ID; статус invocation PREPARED; файл отсутствует. |
| Запуск 2 — явное решение | Просмотреть тип/параметры действия и ввести `y`. | `UserInterface._continue_task()` вызывает `ApprovalManager.approve(action_approval_id)`, затем `_continue_approved_plan(plan_approval_id)`. | Action Approval становится APPROVED; задача возвращается в RUNNING; Adapter восстанавливает прежний invocation и вызывает ToolExecutor. | Тот же action approval ID и invocation ID; в invocation записан approval provenance; инструмент создаёт один файл. |
| Запуск 2 — завершение | Дождаться окончания шага и верификации. | `ToolExecutor.execute()`, `ExecutionRecorder.finish_invocation()`, `ToolExecutorAdapter.execute()`, `VerificationExecutor.execute()`. | Invocation SUCCEEDED; progress COMPLETED; файл существует с ожидаемым содержимым; Orchestrator может завершить задачу SUCCEEDED при успешном Reviewer. | Один invocation ID; один execution ID; `tool_invocations.status=SUCCEEDED`; execution status SUCCEEDED; событие EXECUTION_FINISHED; файл и содержимое. |
| Запуск 3 | Повторно открыть ту же БД и traces, выполнить startup recovery, просмотреть задачу и состояние. Не запускать новую задачу и не изменять файл. | `RecoveryManager.recover()`; UI пункт 3 (просмотр); при необходимости пункт 4 должен отказать для терминальной задачи через `get_continuation_context()`. | Терминальная задача не запускается повторно; завершённый invocation остаётся SUCCEEDED. | Счётчик execution rows и invocation ID не увеличился; файл не изменился; повторного EXECUTION_STARTED/dispatch нет. |

**Ограничение:** приведённые методы являются реальными, но собрать их в единый изолированный штатный запуск на baseline нельзя без отдельного bootstrap-кода. Штатный `main()` не предоставляет такой конфигурации и использует StubPlanner/StubExecutor/StubReviewer. Кроме того, не существует готового Model-backed Planner, который использует ModelClient и возвращает Plan. Поэтому таблица описывает целевую последовательность интерфейсов, а не подтверждённую готовую команду запуска.

### 8.4 Доказательства в SQLite

Все запросы выполнять только к отдельной тестовой БД. Подставить task ID и invocation ID, полученные во время теста.

```sql
SELECT task_id, description, status
FROM tasks
WHERE task_id = ?;

SELECT approval_id, task_id, action_type, status, parameters_hash
FROM approvals
WHERE task_id = ?
ORDER BY created_at, rowid;

SELECT task_id, approval_id, revision, next_step, status,
       pending_approval_id, steps_json
FROM execution_progress
WHERE task_id = ?;

SELECT invocation_id, task_id, action, status, execution_id,
       approval_id, approval_action_type, error
FROM tool_invocations
WHERE task_id = ?;

SELECT execution_id, task_id, status, started_at, finished_at
FROM executions
WHERE task_id = ?
ORDER BY rowid;

SELECT event_type, timestamp, data
FROM execution_events
WHERE execution_id = ?
ORDER BY rowid;
```

Ожидаемая картина:

- До явного approve: один Action Approval со статусом PENDING, progress WAITING_FOR_APPROVAL, invocation PREPARED, файл отсутствует. ToolExecutor возвращает ожидание до `start_execution()`; следовательно, для ожидающего вызова ещё нет execution record.
- После approve и успешного исполнения: тот же Action Approval APPROVED; тот же invocation ID SUCCEEDED; у него один execution_id; execution SUCCEEDED; событие завершения содержит tool_name и invocation_id; файл существует.
- После третьего запуска: идентификатор invocation и число связанных execution не изменились; повторного вызова инструмента не произошло.

JSONL в `traces/` — проекция execution_events. Для доказательства предпочтительно использовать SQLite как источник истины, а JSONL — как дополнительное читаемое свидетельство.

### 8.5 Идентификаторы, которые пользователь должен сохранить

- task_id;
- исходный PLAN_APPROVAL approval_id;
- action approval_id (CREATE_FILE);
- invocation_id из `execution_progress.steps_json`;
- execution_id из `tool_invocations`;
- task status и progress status до/после каждого перезапуска;
- invocation status и approval provenance;
- число строк executions для task_id;
- содержимое файла и его путь;
- соответствующие execution_events.

Не публиковать секреты, API keys и содержимое любых пользовательских данных.

## 9. Блокеры и минимальные варианты решения

### BLOCKER-01 — ModelClient не интегрирован с Planner/Orchestrator

**Факт:** `ModelClient.complete()` возвращает текст. Orchestrator принимает объект Planner через конструктор и вызывает `planner.create_plan(task)`; в `main()` передаётся StubPlanner. ModelRouter лишь возвращает model ID. Это прямо отражено в MODULE_CONTRACTS.md: ModelClient и ModelRouter не вызываются Orchestrator.

**Влияние:** невозможно выполнить утверждённое требование «локальная модель формирует план» штатным приложением без создания Model-backed Planner или отдельного временного адаптера.

**Минимальные варианты:**
1. Отдельная согласованная задача на интеграцию ModelClient с Planner/Orchestrator и конфигурируемый выбор модели.
2. Изменить цель будущего испытания: использовать StubPlanner для проверки Action Approval Recovery, а `check_model.py` оставить только отдельной проверкой доступности модели. Это не будет доказательством модельного E2E.
3. Отдельно разрешить временный внешний bootstrap/adapter без изменения production-кода. Это выходит за запрет текущей постановки на создание адаптеров/вспомогательных скриптов и требует отдельного решения.

### BLOCKER-02 — штатный main не использует ToolExecutorAdapter и фиксирует пути данных

**Факт:** `main()` вызывает `get_stub_agents()`; ToolExecutor и ToolExecutorAdapter не создаются. Путь БД и trace directory фиксированы относительно project_root; Workspace также равен project_root.

**Влияние:** штатный CLI не может провести action approval через реальный ToolExecutorAdapter и не может быть безопасно перенаправлен на отдельную БД/Workspace текущими параметрами запуска.

**Минимальные варианты:**
1. Отдельная согласованная задача на конфигурируемую композицию приложения (database path, trace directory, workspace) и подключение ToolExecutorAdapter.
2. Разрешить временный bootstrap, который вручную собирает существующие объекты с изолированными путями. Такой bootstrap не должен попадать в репозиторий без отдельного согласования.

### BLOCKER-03 — существующие тесты не доказывают полный реальный стек

**Факт:** тесты Adapter и ToolExecutor используют FakeTool для проверки количества вызовов и восстановления. CreateFileTool отдельно тестируется на реальной временной файловой системе, но полного теста ModelClient + Orchestrator + RecoveryManager + UserInterface + реальный ToolExecutorAdapter + реальный CreateFileTool на baseline не обнаружено.

**Влияние:** имеющиеся тесты подтверждают отдельные компоненты и контракты, но не заменяют требуемое сквозное испытание.

**Минимальный вариант:** после решения BLOCKER-01/02 провести отдельный ручной тест с изолированными DB/Workspace и вернуть пользователем перечисленные в разделе 8.5 доказательства. Не заявлять универсальную exactly-once гарантию для произвольных внешних эффектов; проверяемая гарантия ограничена данным invocation и сохранённым SUCCEEDED результатом.

## 10. Самопроверка Project Developer

- **REQ-ID:** REQ-01 и REQ-06 выполнены; REQ-02, REQ-03, REQ-04, REQ-05 и REQ-07 выполнены частично по причинам, указанным в разделе 3.
- **AC-ID:** AC-01 и AC-06 пройдены; AC-03, AC-04 и AC-05 частично выполнены; AC-02 и AC-07 не пройдены из-за интеграционных блокеров.
- **Блокеры:** BLOCKER-01, BLOCKER-02, BLOCKER-03.
- **Рекомендуемое состояние:** требуется решение Planner по блокерам; исследовательский отчёт готов к независимой проверке как описание фактических интерфейсов и ограничений. Полный сценарий пока не готов к локальному запуску.

## 11. Передача на независимую проверку

В первую очередь проверить:

1. `src/local_agent/__init__.py`: реальные пути хранения и вызов `get_stub_agents()`.
2. `src/local_agent/orchestrator.py` и `MODULE_CONTRACTS.md`: отсутствие вызовов ModelClient и инъекцию Planner/Executor.
3. `src/local_agent/agents/tool_executor_adapter.py`, `src/local_agent/execution/tool_executor.py` и `src/local_agent/execution/recorder.py`: устойчивость invocation identity, approval flow и правила replay.
4. `src/local_agent/recovery_manager.py` и `src/local_agent/user_interface.py`: startup recovery и явное решение пользователя.
5. Тесты `test/test_tool_executor_adapter.py`, `test/test_tool_executor.py`, `test/test_recovery_manager.py`, `test/test_model_client.py`, `test/test_create_file.py`.

- **Точная версия постановки:** v1, одобрена; исходный текст `7962d114655e1e923f153a7941d08db3f981ac04`, запись одобрения `1f2b731213ff1969d08cdfb1dfa2722db8e962e7`.
- **Отчёт соответствует PR head:** PR не создавался; отчёт добавляется в ветку `stage-11c-research-task`.
- **Непроверенные требования/критерии:** сквозное исполнение с реальной локальной моделью и реальным CreateFileTool; локальная модель и инструмент не запускались по прямому запрету постановки.
- **Отклонения, требующие решения Planner:** BLOCKER-01 и BLOCKER-02 — выбрать вариант, который позволит выполнить модельное E2E, не нарушая границы исследования.
- **Обязательные документы в PR:** постановка и отчёт; PR не создавался.

---

**Важно:** это исследовательский отчёт, а не заявление о приёмке Stage 11.C. Решение о дальнейшей работе и о достаточности альтернативного сценария принимает Planner после независимой проверки.
