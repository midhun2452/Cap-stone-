taskman.py - a single-file command-line task manager.

Usage:
    python taskman.py add "Write report" --due 2026-01-05
    python taskman.py add "Buy milk"
    python taskman.py list
    python taskman.py list --status todo
    python taskman.py list --due 2026-01-05
    python taskman.py list --before 2026-02-01
    python taskman.py list --overdue
    python taskman.py done 1
    python taskman.py edit 2 --title "Buy oat milk" --due 2026-01-03
    python taskman.py edit 2 --clear-due
    python taskman.py delete 2

Tasks are stored in ~/.taskman/tasks.json
(override with the TASKMAN_FILE env var or the --file option).

Run the tests:
    pip install pytest
    pytest taskman.py
"""

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Optional

_version_ = "0.1.0"

TODO = "todo"
DONE = "done"


# ---------------------------------------------------------------- storage
class StorageError(Exception):
    """Raised when the task file can't be read or written."""


def default_path() -> Path:
    env = os.environ.get("TASKMAN_FILE")
    if env:
        return Path(env)
    return Path.home() / ".taskman" / "tasks.json"


def load(path: Path) -> list:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise StorageError(
            f"{path} is not valid JSON. Fix or move it; it was not modified."
        )
    except OSError as e:
        raise StorageError(f"Cannot read {path}: {e}")
    if not isinstance(data, list):
        raise StorageError(f"{path} has unexpected contents (expected a list).")
    return [t for t in data if isinstance(t, dict)]


def save(path: Path, tasks: list) -> None:
    """Atomic write: a crash can't leave a half-written file."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        raise StorageError(f"Cannot write {path}: {e}")


# ------------------------------------------------------------------- core
def add_task(tasks: list, title: str, due: Optional[date] = None) -> dict:
    title = title.strip()
    if not title:
        raise ValueError("Title cannot be empty.")
    next_id = max((t["id"] for t in tasks), default=0) + 1
    task = {
        "id": next_id,
        "title": title,
        "status": TODO,
        "due": due.isoformat() if due else None,
        "created": date.today().isoformat(),
    }
    tasks.append(task)
    return task


def find_task(tasks: list, task_id: int) -> dict:
    for t in tasks:
        if t["id"] == task_id:
            return t
    raise KeyError(f"No task with id {task_id}.")


def mark_done(tasks: list, task_id: int) -> dict:
    task = find_task(tasks, task_id)
    task["status"] = DONE
    return task


def delete_task(tasks: list, task_id: int) -> dict:
    task = find_task(tasks, task_id)
    tasks.remove(task)
    return task


def edit_task(tasks, task_id, title=None, due=None, clear_due=False) -> dict:
    task = find_task(tasks, task_id)
    if title is not None:
        if not title.strip():
            raise ValueError("Title cannot be empty.")
        task["title"] = title.strip()
    if clear_due:
        task["due"] = None
    elif due is not None:
        task["due"] = due.isoformat()
    return task


def filter_tasks(
    tasks: list,
    status: Optional[str] = None,
    due: Optional[date] = None,
    before: Optional[date] = None,
    overdue: bool = False,
    today: Optional[date] = None,
) -> list:
    """Return tasks matching ALL given filters, sorted by due date then id."""
    today = today or date.today()
    result = []
    for t in tasks:
        due_str = t.get("due")
        due_date = date.fromisoformat(due_str) if due_str else None

        if status and t.get("status") != status:
            continue
        if due and due_date != due:
            continue
        if before and (due_date is None or due_date >= before):
            continue
        if overdue and (
            due_date is None or due_date >= today or t.get("status") == DONE
        ):
            continue
        result.append(t)

    # Tasks without a due date go last
    result.sort(key=lambda t: (t.get("due") is None, t.get("due") or "", t["id"]))
    return result


# -------------------------------------------------------------------- cli
def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"'{value}' is not a valid date. Use YYYY-MM-DD."
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="task", description="A small command-line task manager."
    )
    parser.add_argument("--version", action="version", version=_version_)
    parser.add_argument(
        "--file",
        type=Path,
        help="path to the task file (default: ~/.taskman/tasks.json "
        "or $TASKMAN_FILE)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="add a new task")
    p.add_argument("title")
    p.add_argument("--due", type=parse_date, help="due date, YYYY-MM-DD")

    p = sub.add_parser("list", help="list tasks (with optional filters)")
    p.add_argument("--status", choices=[TODO, DONE])
    p.add_argument("--due", type=parse_date, help="only tasks due on this date")
    p.add_argument(
        "--before", type=parse_date, help="only tasks due before this date"
    )
    p.add_argument(
        "--overdue", action="store_true", help="only unfinished, past-due tasks"
    )

    p = sub.add_parser("done", help="mark a task as done")
    p.add_argument("id", type=int)

    p = sub.add_parser("edit", help="change a task's title or due date")
    p.add_argument("id", type=int)
    p.add_argument("--title")
    p.add_argument("--due", type=parse_date)
    p.add_argument("--clear-due", action="store_true", help="remove the due date")

    p = sub.add_parser("delete", help="delete a task")
    p.add_argument("id", type=int)

    return parser


def format_task(t: dict) -> str:
    mark = "x" if t["status"] == DONE else " "
    due = t["due"] or "-"
    return f"[{mark}] {t['id']:>3}  {due:<10}  {t['title']}"


def run(args, tasks: list) -> bool:
    """Execute a command. Returns True if tasks changed and need saving."""
    if args.command == "add":
        t = add_task(tasks, args.title, args.due)
        print(f"Added task {t['id']}: {t['title']}")
        return True

    if args.command == "list":
        shown = filter_tasks(
            tasks,
            status=args.status,
            due=args.due,
            before=args.before,
            overdue=args.overdue,
        )
        if not shown:
            print("No tasks found.")
        for t in shown:
            print(format_task(t))
        return False

    if args.command == "done":
        t = mark_done(tasks, args.id)
        print(f"Completed task {t['id']}: {t['title']}")
        return True

    if args.command == "edit":
        if args.title is None and args.due is None and not args.clear_due:
            raise ValueError("Nothing to change. Use --title, --due or --clear-due.")
        t = edit_task(tasks, args.id, args.title, args.due, args.clear_due)
        print(f"Updated task {t['id']}: {t['title']}")
        return True

    if args.command == "delete":
        t = delete_task(tasks, args.id)
        print(f"Deleted task {t['id']}: {t['title']}")
        return True

    return False


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    path = args.file or default_path()
    try:
        tasks = load(path)
        if run(args, tasks):
            save(path, tasks)
    except (StorageError, ValueError, KeyError) as e:
        msg = e.args[0] if isinstance(e, KeyError) else str(e)
        print(f"Error: {msg}", file=sys.stderr)
        return 1
    return 0


# ------------------------------------------------------------------ tests
# Run with:  pytest taskman.py
def _run(db, *args):
    return main(["--file", str(db), *args])


def test_add_and_list(tmp_path, capsys):
    db = tmp_path / "tasks.json"
    assert _run(db, "add", "Write report", "--due", "2026-01-05") == 0
    assert _run(db, "add", "Buy milk") == 0
    capsys.readouterr()

    assert _run(db, "list") == 0
    out = capsys.readouterr().out
    assert "Write report" in out and "2026-01-05" in out
    assert "Buy milk" in out
    # dated tasks come before undated ones
    assert out.index("Write report") < out.index("Buy milk")


def test_filter_by_status(tmp_path, capsys):
    db = tmp_path / "tasks.json"
    _run(db, "add", "A")
    _run(db, "add", "B")
    _run(db, "done", "1")
    capsys.readouterr()

    _run(db, "list", "--status", "done")
    out = capsys.readouterr().out
    assert "A" in out and "B" not in out

    _run(db, "list", "--status", "todo")
    out = capsys.readouterr().out
    assert "B" in out and "A" not in out


def test_filter_by_due_date():
    tasks = []
    add_task(tasks, "early", date(2026, 1, 1))
    add_task(tasks, "mid", date(2026, 1, 5))
    add_task(tasks, "none")

    on = filter_tasks(tasks, due=date(2026, 1, 5))
    assert [t["title"] for t in on] == ["mid"]

    before = filter_tasks(tasks, before=date(2026, 1, 5))
    assert [t["title"] for t in before] == ["early"]


def test_overdue_ignores_done_tasks():
