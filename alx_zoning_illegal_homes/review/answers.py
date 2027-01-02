"""The owner's answers to a review, kept in `answers.json` beside its list.

Each answer is keyed by its item's id and keeps a copy of the values the
owner was shown, so a rebuilt list can tell when the data under an answer has
changed. Answers whose item has left the list are kept.
"""
import json
import os
from datetime import datetime
from pathlib import Path

# Always offered, after the list's own sources.
EXTRA_CHOICES = ("Too close to call", "Neither is right")


def load_answers(path: Path) -> dict:
    """The saved answers, or none when nothing has been answered yet."""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, saved: dict) -> None:
    """Write the whole file to a temporary one, then put it in place, so a crash can't
    leave half a file."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)


def save_answer(path: Path, review: dict, item_id: str, answer: str | None,
                note: str = "") -> dict | None:
    """Save, replace or (with no answer) clear one item's answer, and return what was saved.

    Raises ValueError for an item that isn't in the list, or a choice it doesn't offer.
    """
    items = {item["id"]: item for item in review["items"]}
    if item_id not in items:
        raise ValueError(f"There is no item {item_id!r} in this review.")
    choices = list(review["sources"]) + list(EXTRA_CHOICES)
    if answer is not None and answer not in choices:
        raise ValueError(f"{answer!r} isn't one of the choices: {', '.join(choices)}.")
    saved = load_answers(path)
    if answer is None:
        saved.pop(item_id, None)
        record = None
    else:
        record = {"answer": answer, "note": note,
                  "answered": datetime.now().isoformat(timespec="seconds"),
                  "values": items[item_id]["values"]}
        saved[item_id] = record
    _write(path, saved)
    return record
