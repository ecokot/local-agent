import json
import re
import sqlite3
import uuid
from typing import Any

from local_agent.approval_manager import ApprovalManager
from local_agent.execution.recorder import ExecutionRecorder
from local_agent.execution.verification import VerificationReport
from local_agent.models.agent import ExecutionResult, ReviewResult
from local_agent.models.approval import Approval
from local_agent.models.plan import Plan
from local_agent.orchestrator import Orchestrator
from local_agent.state_manager import TaskStatus


class UserInterface:
    _SECRET_KEY = re.compile(
        r"(password|token|secret|api[_-]?key)",
        re.IGNORECASE,
    )

    def __init__(
        self,
        orchestrator: Orchestrator,
        approval_manager: ApprovalManager,
        execution_recorder: ExecutionRecorder | None = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.approval_manager = approval_manager
        self.execution_recorder = execution_recorder

    def run(self) -> None:
        print("Local Agent")
        while True:
            try:
                print(
                    "\nГлавное меню:"
                    "\n1. Новая задача"
                    "\n2. Список задач"
                    "\n3. Просмотр задачи по ID"
                    "\n4. Продолжить задачу"
                    "\n5. Выход"
                )
                choice = input("Выберите пункт: ").strip()
                if choice == "1":
                    self._create_task()
                elif choice == "2":
                    self._show_tasks()
                elif choice == "3":
                    self._open_task()
                elif choice == "4":
                    self._continue_task()
                elif choice == "5":
                    print("Выход.")
                    return
                else:
                    print("Неизвестная команда. Введите число от 1 до 5.")
            except (EOFError, KeyboardInterrupt):
                print("\nВвод прерван. Выход без принятия решений.")
                return

    def _create_task(self) -> None:
        description = input("Описание задачи: ").strip()
        if not description:
            print("Задача не может быть пустой.")
            return
        self._run_task(description)

    def _show_tasks(self) -> None:
        try:
            tasks = self.orchestrator.state_manager.get_tasks()
        except sqlite3.Error as exc:
            print(f"Не удалось получить список задач: {exc}")
            return

        if not tasks:
            print("Список задач пуст.")
            return

        print("\nСписок задач:")
        for task in tasks:
            print(
                f"- ID: {task.task_id} | "
                f"Статус: {task.status.value} | "
                f"Описание: {task.description}"
            )

    def _open_task(self) -> None:
        task_id = input("ID задачи (Enter — назад): ").strip()
        if not task_id:
            return
        try:
            uuid.UUID(task_id)
        except ValueError:
            print("Некорректный ID задачи. Ожидается UUID.")
            return
        self._show_task_details(task_id)

    def _show_task_details(self, task_id: str) -> None:
        state_manager = self.orchestrator.state_manager
        try:
            task = state_manager.get_task(task_id)
        except ValueError:
            print(f"Задача с ID {task_id} не найдена.")
            return
        except sqlite3.Error as exc:
            print(f"Не удалось прочитать задачу: {exc}")
            return

        print("\nДетали задачи:")
        print(f"ID: {task.task_id}")
        print(f"Описание: {task.description}")
        print(f"Статус: {task.status.value}")

        reviews = state_manager.get_review_history(task_id)
        print("\nИстория ревью:")
        if not reviews:
            print("Записей ревью нет.")
        else:
            for review in reviews:
                decision = "одобрено" if review["approved"] else "не одобрено"
                print(
                    f"- Пересмотр {review['revision']}: {decision}; "
                    f"дата: {review['created_at']}"
                )
                if review["feedback"]:
                    print(f"  Комментарий: {review['feedback']}")

        progress = state_manager.get_execution_progress(task_id)
        print("\nПрогресс:")
        if progress is None:
            print("Сохранённый прогресс отсутствует.")
        else:
            print(f"- Статус: {progress['status']}")
            print(f"- Ревизия плана: {progress['revision']}")
            print(f"- Следующий шаг: {progress['next_step']}")
            print(f"- Обновлено: {progress['updated_at']}")

        print("\nОжидающие подтверждения:")
        approvals = self.approval_manager.get_pending_approvals(task_id)
        pending = approvals
        if not pending:
            print("Ожидающих подтверждений нет.")
        else:
            for approval in pending:
                print(
                    f"- ID: {approval.approval_id}; "
                    f"тип: {approval.action_type}; "
                    f"создано: {approval.created_at.isoformat()}"
                )
                if approval.action_type == "PLAN_APPROVAL":
                    print(
                        "  Ожидает решения по плану "
                        f"(ревизия {approval.parameters.get('revision', 0)})."
                    )
                else:
                    print(
                        "  Параметры: "
                        f"{self._format_safe_value(approval.parameters)}"
                    )
        print("Просмотр не изменяет состояние задачи и не запускает выполнение.")

        print("\nИстория выполнений:")
        if self.execution_recorder is None:
            print("ExecutionRecorder не подключён; история недоступна.")
            return
        executions = self.execution_recorder.get_executions_for_task(task_id)
        if not executions:
            print("Выполнений нет.")
            return
        for execution in executions:
            print(
                f"- ID: {execution.execution_id}; "
                f"статус: {execution.status.value}; "
                f"начато: {execution.started_at}; "
                f"завершено: {execution.finished_at or '—'}"
            )
            events = self.execution_recorder.get_events(
                execution.execution_id
            )
            for event in events:
                if "FAIL" in str(event.event_type).upper():
                    print(
                        f"  Ошибка зафиксирована: {event.event_type} "
                        f"({event.timestamp})"
                    )

    @classmethod
    def _mask_sensitive(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: (
                    "***REDACTED***"
                    if cls._SECRET_KEY.search(str(key))
                    else cls._mask_sensitive(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [cls._mask_sensitive(item) for item in value]
        return value

    @classmethod
    def _format_safe_value(cls, value: Any) -> str:
        return json.dumps(
            cls._mask_sensitive(value),
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )

    def _continue_task(self) -> None:
        task_id = input("ID задачи для продолжения (Enter — назад): ").strip()
        if not task_id:
            return
        try:
            uuid.UUID(task_id)
        except ValueError:
            print("Некорректный ID задачи. Ожидается UUID.")
            return

        try:
            context = self.orchestrator.get_continuation_context(task_id)
        except (ValueError, KeyError, sqlite3.Error) as exc:
            print(f"Не удалось проверить возможность продолжения: {exc}")
            return

        if not context.get("available"):
            print("Продолжение недоступно:")
            print(f"  {context.get('reason', 'Состояние задачи не подтверждено.')}")
            return

        kind = context["kind"]
        plan_approval = context["plan_approval"]

        if kind == "plan":
            self._show_plan(plan_approval)
            decision = self._read_decision(
                "\nПродолжить с этим планом? [y/n]: ", {"y", "n"},
                "Введите y или n.",
            )
            if decision == "n":
                try:
                    self.orchestrator.reject_plan(plan_approval.approval_id)
                except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                    print(
                        "Не удалось отклонить план; "
                        "состояние задачи не подтверждено."
                    )
                    return
                print("План отклонён. Задача отменена.")
                return
            try:
                self.approval_manager.approve(plan_approval.approval_id)
            except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                print(
                    "Не удалось применить решение по плану; "
                    "выполнение не запускалось."
                )
                return

        elif kind == "action":
            action = context["action_approval"]
            print("\nТребуется подтверждение действия:")
            print(f"   Тип: {action.action_type}")
            print(f"   Параметры: {self._format_safe_value(action.parameters)}")
            decision = self._read_decision(
                "Разрешить действие? [y/n/c]: ", {"y", "n", "c"},
                "Введите y, n или c.",
            )
            if decision == "n":
                try:
                    self.approval_manager.reject(action.approval_id)
                    self.orchestrator.clear_execution_progress(task_id)
                except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                    print(
                        "Не удалось отклонить действие; "
                        "состояние задачи не подтверждено."
                    )
                    return
                print("Действие отклонено. Задача завершена с ошибкой.")
                return
            if decision == "c":
                try:
                    self.approval_manager.cancel(action.approval_id)
                    self.orchestrator.clear_execution_progress(task_id)
                except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                    print(
                        "Не удалось отменить действие; "
                        "состояние задачи не подтверждено."
                    )
                    return
                print("Действие отменено. Задача отменена.")
                return
            try:
                self.approval_manager.approve(action.approval_id)
            except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                print(
                    "Не удалось применить решение по действию; "
                    "выполнение не запускалось."
                )
                return

        else:
            print("\nСохранённый одобренный план:")
            self._show_plan(plan_approval)
            decision = self._read_decision(
                "\nЯвно продолжить выполнение этого плана? [y/n]: ",
                {"y", "n"}, "Введите y или n.",
            )
            if decision == "n":
                print("Продолжение не запущено.")
                return

        self._continue_approved_plan(plan_approval.approval_id)

    @staticmethod
    def _read_decision(prompt: str, allowed: set[str], error: str) -> str:
        while True:
            decision = input(prompt).strip().lower()
            if decision in allowed:
                return decision
            print(error)

    def _continue_approved_plan(self, approval_id: str) -> None:
        # External executor/planner/reviewer implementations may raise
        # domain-specific exceptions; contain them at the CLI boundary.
        while True:
            try:
                result = self.orchestrator.execute_approved_plan(approval_id)
            except Exception:  # noqa: BLE001
                print(
                    "Продолжение завершилось ошибкой. "
                    "Задача не объявляется успешно завершённой."
                )
                return

            while (
                isinstance(result, ExecutionResult)
                and result.waiting_for_approval
            ):
                try:
                    pending = self.approval_manager.get_approval(
                        result.pending_approval_id
                    )
                except (KeyError, ValueError):
                    print("Не удалось проверить ожидающее подтверждение.")
                    return

                print("\nТребуется подтверждение действия:")
                print(f"   Тип: {pending.action_type}")
                print(f"   Параметры: {self._format_safe_value(pending.parameters)}")
                decision = self._read_decision(
                    "Разрешить действие? [y/n/c]: ", {"y", "n", "c"},
                    "Введите y, n или c.",
                )
                if decision == "n":
                    try:
                        self.approval_manager.reject(pending.approval_id)
                        self.orchestrator.clear_execution_progress(pending.task_id)
                    except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                        print(
                            "Не удалось отклонить действие; "
                            "состояние задачи не подтверждено."
                        )
                        return
                    print("Действие отклонено. Задача завершена с ошибкой.")
                    return
                if decision == "c":
                    try:
                        self.approval_manager.cancel(pending.approval_id)
                        self.orchestrator.clear_execution_progress(pending.task_id)
                    except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                        print(
                            "Не удалось отменить действие; "
                            "состояние задачи не подтверждено."
                        )
                        return
                    print("Действие отменено. Задача отменена.")
                    return
                try:
                    self.approval_manager.approve(pending.approval_id)
                except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                    print(
                        "Не удалось применить решение по действию; "
                        "выполнение не запускалось."
                    )
                    return
                try:
                    result = self.orchestrator.execute_approved_plan(approval_id)
                except Exception:  # noqa: BLE001
                    print(
                        "Продолжение завершилось ошибкой. "
                        "Задача не объявляется успешно завершённой."
                    )
                    return

            if isinstance(result, Approval):
                approval_id = result.approval_id
                self._show_plan(result)
                decision = self._read_decision(
                    "\nВыполнить изменённый план? [y/n]: ",
                    {"y", "n"}, "Введите y или n.",
                )
                if decision == "n":
                    try:
                        self.orchestrator.reject_plan(approval_id)
                    except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                        print(
                            "Не удалось отклонить план; "
                            "состояние задачи не подтверждено."
                        )
                        return
                    print("Изменённый план отклонён. Задача отменена.")
                    return
                try:
                    self.approval_manager.approve(approval_id)
                except (KeyError, ValueError, RuntimeError, sqlite3.Error):
                    print(
                        "Не удалось применить решение по плану; "
                        "выполнение не запускалось."
                    )
                    return
                continue

            if isinstance(result, ReviewResult):
                task_id = self.approval_manager.get_approval(
                    approval_id
                ).task_id
                task_status = self.orchestrator.state_manager.get_state(task_id)
                print(
                    "\nРешение Reviewer: "
                    f"{'одобрено' if result.approved else 'не одобрено'}"
                )
                print(f"Статус задачи: {task_status.value}")
                print(f"Комментарий Reviewer: {result.feedback}")
                if result.verification_report is not None:
                    self._show_verification_report(result.verification_report)
                if task_status is TaskStatus.SUCCEEDED:
                    print("\nЗадача успешно завершена.")
                elif task_status is TaskStatus.FAILED:
                    print("\nЗадача завершилась с ошибкой.")
                return

            print("\nПродолжение не завершилось успешно.")
            if isinstance(result, ExecutionResult):
                print(f"Зафиксировано ошибок: {len(result.errors)}")
            return

    def _run_task(self, description: str) -> None:
        plan_approval = self.orchestrator.prepare_task(description)

        while True:
            self._show_plan(plan_approval)

            while True:
                answer = input(
                    "\nВыполнить этот план? [y/n]: "
                ).strip().lower()
                if answer in {"y", "n"}:
                    break
                print("Введите y для одобрения или n для отклонения.")

            if answer == "n":
                self.orchestrator.reject_plan(plan_approval.approval_id)
                print("\nПлан отклонён. Задача отменена.")
                return

            self.approval_manager.approve(plan_approval.approval_id)
            result = self.orchestrator.execute_approved_plan(
                plan_approval.approval_id
            )

            while (
                isinstance(result, ExecutionResult)
                and result.waiting_for_approval
            ):
                pending = self.approval_manager.get_approval(
                    result.pending_approval_id
                )

                print("\nТребуется подтверждение действия:")
                print(f"   Тип: {pending.action_type}")
                print(
                    "   Параметры: "
                    f"{self._format_safe_value(pending.parameters)}"
                )

                while True:
                    decision = input(
                        "Разрешить действие? [y/n/c]: "
                    ).strip().lower()
                    if decision in {"y", "n", "c"}:
                        break
                    print("Введите y, n или c.")

                if decision == "y":
                    self.approval_manager.approve(pending.approval_id)
                elif decision == "n":
                    self.approval_manager.reject(pending.approval_id)
                    self.orchestrator.clear_execution_progress(pending.task_id)
                    print(
                        "\nДействие отклонено. "
                        "Задача завершена с ошибкой."
                    )
                    return
                else:
                    self.approval_manager.cancel(pending.approval_id)
                    self.orchestrator.clear_execution_progress(pending.task_id)
                    print("\nДействие отменено. Задача отменена.")
                    return

                result = self.orchestrator.execute_approved_plan(
                    plan_approval.approval_id
                )

            if isinstance(result, Approval):
                plan_approval = result
                print(
                    "\nReviewer вернул замечания. "
                    "Planner подготовил изменённый план."
                )
                continue

            if isinstance(result, ReviewResult):
                task_status = self.orchestrator.state_manager.get_state(
                    plan_approval.task_id
                )
                print(
                    "\nРешение Reviewer: "
                    f"{'одобрено' if result.approved else 'не одобрено'}"
                )
                print(f"Статус задачи: {task_status.value}")
                print(f"Комментарий Reviewer: {result.feedback}")

                if result.verification_report is not None:
                    self._show_verification_report(
                        result.verification_report
                    )

                if task_status is TaskStatus.FAILED:
                    report = result.verification_report
                    if (
                        result.approved
                        and report is not None
                        and not report.all_required_passed
                    ):
                        print(
                            "\nОшибка выполнения: Reviewer одобрил результат, "
                            "но обязательные объективные проверки не пройдены."
                        )
                    else:
                        print("\nЗадача завершилась с ошибкой.")
                elif task_status is TaskStatus.SUCCEEDED:
                    print("\nЗадача успешно завершена.")
                return

            print("\nВыполнение не завершено успешно.")
            print(f"Зафиксировано ошибок: {len(result.errors)}")
            return

    @staticmethod
    def _show_verification_report(report: VerificationReport) -> None:
        print("\nРезультаты объективных проверок:")
        for check in report.results:
            requirement = (
                "обязательный" if check.required else "необязательный"
            )
            print(
                f"   [{check.criterion_id}] "
                f"Тип: {check.criterion_type}; "
                f"обязательность: {requirement}; "
                f"статус: {check.status.value}"
            )
            if check.diagnostic:
                print(f"      Диагностика: {check.diagnostic}")

        print(
            "Обязательные проверки: "
            f"{'пройдены' if report.all_required_passed else 'не пройдены'}"
        )

    @classmethod
    def _show_plan(cls, plan_approval: Approval) -> None:
        plan = Plan.model_validate(plan_approval.parameters["plan"])

        revision = plan_approval.parameters.get("revision", 0)
        if revision:
            print(
                f"\nИзменённый план (пересмотр {revision}): "
                f"{plan.summary}"
            )
        else:
            print(f"\nПлан: {plan.summary}")

        for index, step in enumerate(plan.steps, start=1):
            print(f"\n{index}. {step.description}")
            print(f"   Действие: {step.action}")

        print("\nКритерии проверки:")
        for index, criterion in enumerate(
            plan.verification_criteria, start=1
        ):
            requirement = (
                "обязательный" if criterion.required else "необязательный"
            )
            print(
                f"   {index}. [{criterion.id}] {criterion.description} "
                f"({criterion.type}; {requirement})"
            )
