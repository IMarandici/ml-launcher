"""Фоновые задачи с прогрессом (установка версий, загрузки, импорт и т.д.)."""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Task:
    id: str
    kind: str
    title: str
    status: str = "queued"  # queued | running | done | error | cancelled
    percent: float = 0.0
    stage: str = ""
    detail: str = ""
    result: Any = None
    error: str = ""
    logs: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancelled: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def progress(self, percent: float | None = None, *, stage: str | None = None,
                 detail: str | None = None) -> None:
        if percent is not None:
            self.percent = max(0.0, min(100.0, float(percent)))
        if stage is not None:
            self.stage = str(stage)
        if detail is not None:
            self.detail = str(detail)
        self.updated_at = time.time()

    def advance(self, percent: float, stage: str | None = None, detail: str | None = None) -> None:
        self.progress(percent, stage=stage, detail=detail)

    def log(self, message: str) -> None:
        self.logs.append(str(message))
        if len(self.logs) > 400:
            del self.logs[:-400]
        self.updated_at = time.time()

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise TaskCancelled()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "status": self.status,
            "percent": round(self.percent, 1),
            "stage": self.stage,
            "detail": self.detail,
            "result": self.result,
            "error": self.error,
            "logs": self.logs[-60:],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskCancelled(Exception):
    pass


class TaskSlice:
    """Прокси задачи: сжимает проценты в диапазон [low, high].

    Нужен, когда внутри одной задачи несколько этапов (скачать сборку,
    распаковать, установить версию): каждый этап сообщает 0–100 %, а
    пользователь видит общий прогресс без скачков назад.
    """

    def __init__(self, task: "Task", low: float, high: float):
        object.__setattr__(self, "_task", task)
        object.__setattr__(self, "_low", float(low))
        object.__setattr__(self, "_high", float(high))
        object.__setattr__(self, "_last", -1.0)

    def progress(self, percent: float | None = None, *, stage: str | None = None,
                 detail: str | None = None) -> None:
        mapped = None
        if percent is not None:
            value = max(0.0, min(100.0, float(percent)))
            mapped = self._low + (self._high - self._low) * value / 100
            # Внутри этапа проценты иногда идут с шагом назад (разные фазы
            # установки) — наружу отдаём только рост.
            mapped = max(mapped, self._last)
            object.__setattr__(self, "_last", mapped)
        self._task.progress(mapped, stage=stage, detail=detail)

    def log(self, message: str) -> None:
        self._task.log(message)

    def check_cancelled(self) -> None:
        self._task.check_cancelled()

    @property
    def cancelled(self) -> bool:
        return self._task.cancelled

    def __getattr__(self, name: str) -> Any:
        return getattr(self._task, name)


class TaskManager:
    def __init__(self, max_tasks: int = 80):
        self._tasks: dict[str, Task] = {}
        self._lock = threading.RLock()
        self.max_tasks = max_tasks

    def submit(
        self,
        kind: str,
        title: str,
        fn: Callable[[Task], Any],
        *,
        meta: dict[str, Any] | None = None,
    ) -> Task:
        task = Task(id=uuid.uuid4().hex[:16], kind=kind, title=title, meta=dict(meta or {}))
        with self._lock:
            self._tasks[task.id] = task
            self._trim()
        thread = threading.Thread(target=self._run, args=(task, fn), daemon=True,
                                  name=f"task-{kind}-{task.id[:6]}")
        thread.start()
        return task

    def find_active(self, kind: str, match: Callable[[Task], bool] | None = None) -> Task | None:
        """Первая незавершённая задача нужного вида (для защиты от дублей)."""
        with self._lock:
            for task in self._tasks.values():
                if task.kind != kind or task.status not in ("queued", "running"):
                    continue
                if match is None or match(task):
                    return task
        return None

    def _run(self, task: Task, fn: Callable[[Task], Any]) -> None:
        task.status = "running"
        task.updated_at = time.time()
        try:
            task.result = fn(task)
            task.status = "done" if not task.cancelled else "cancelled"
            task.percent = 100.0 if task.status == "done" else task.percent
        except TaskCancelled:
            task.status = "cancelled"
        except Exception as exc:  # noqa: BLE001
            task.status = "error"
            task.error = str(exc) or exc.__class__.__name__
            task.log(traceback.format_exc())
        finally:
            task.updated_at = time.time()

    def _trim(self) -> None:
        if len(self._tasks) <= self.max_tasks:
            return
        finished = sorted(
            (t for t in self._tasks.values() if t.status in ("done", "error", "cancelled")),
            key=lambda t: t.created_at,
        )
        for task in finished[: max(0, len(self._tasks) - self.max_tasks)]:
            self._tasks.pop(task.id, None)

    def get(self, task_id: str) -> Task | None:
        with self._lock:
            return self._tasks.get(task_id)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            tasks = sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)
        return [t.to_dict() for t in tasks]

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or task.status not in ("queued", "running"):
                return False
            task.cancelled = True
            return True
