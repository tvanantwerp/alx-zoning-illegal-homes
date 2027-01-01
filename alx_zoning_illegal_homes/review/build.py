"""The ``build-review`` command: build a review list and write it beside its answers."""
import argparse
import json
from pathlib import Path

from .lists import BUILDERS
from .points import write_points

REVIEWS_DIR = Path(__file__).resolve().parent.parent.parent / "reviews"


def write_list(review: dict, folder: Path) -> Path:
    """Write a list to `items.json` in `folder`. Its answers file is never touched."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "items.json"
    path.write_text(json.dumps(review, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(BUILDERS))
    name = parser.parse_args().name
    review = BUILDERS[name]()
    # The list is saved before the scan's points are cut out, so a failure
    # there doesn't lose the analysis runs.
    write_list(review, REVIEWS_DIR / name)
    write_points(review, REVIEWS_DIR / name)
    path = write_list(review, REVIEWS_DIR / name)
    print(f"Wrote {len(review['items'])} items to {path}")
