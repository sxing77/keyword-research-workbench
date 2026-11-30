"""Persistent runs, atomic writes and an exclusive cross-process run lock."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid


class WorkflowError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def read_json(path):
    def invalid(value):
        raise WorkflowError("JSON 不允许 NaN/Infinity: " + value)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=invalid)


class RunStore:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.path = self.root / "run.json"

    def load(self):
        if not self.path.exists():
            raise WorkflowError("没有找到 run.json，请先执行 expand。")
        data = read_json(self.path)
        if data.get("schema_version") != "1.0":
            raise WorkflowError("不支持的运行记录版本。")
        return data

    def save(self, data):
        data["updated_at"] = now()
        write_json(self.path, data)

    @contextmanager
    def lock(self):
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / ".run.lock"
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise WorkflowError("该轮正在执行或留有中断锁；先确认原进程已退出，再移除 .run.lock。") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps({"pid": os.getpid(), "started_at": now()}))
            yield
        finally:
            path.unlink(missing_ok=True)

    def artifact(self, name, value):
        relative = Path("evidence") / (uuid.uuid4().hex[:12] + "-" + name + ".json")
        write_json(self.root / relative, value)
        return relative.as_posix()

    def local_file(self, relative):
        if not isinstance(relative, str) or not relative:
            raise WorkflowError("证据文件定位不能为空。")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise WorkflowError("证据文件必须存在于本轮目录内。")
        return path


def selected_keywords(data):
    chosen = set(data["selection"]["group_ids"])
    return [k for k in data["keywords"] if k["relevant"] and chosen.intersection(k["group_ids"])]


def require_selection(data):
    if not data.get("selection") or not data["selection"].get("user_message", "").strip():
        raise WorkflowError("第一轮已结束，须先记录用户第二轮的选词消息，再开始验证。")


def event(data, action, **details):
    data.setdefault("events", []).append({"at": now(), "action": action, **details})
