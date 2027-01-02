"""The ``build-review`` command: build a review list and write it beside its answers."""
import argparse
import json
from pathlib import Path

from .lists import BUILDERS
from .answers import load_answers
from .points import write_points
from .suggest import score

REVIEWS_DIR = Path(__file__).resolve().parent.parent.parent / "reviews"


def write_list(review: dict, folder: Path) -> Path:
    """Write a list to `items.json` in `folder`. Its answers file is never touched."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "items.json"
    path.write_text(json.dumps(review, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def refresh_points(folder: Path) -> None:
    """Cut the scan's points out again for a list already built, without rerunning its analysis."""
    review = json.loads((folder / "items.json").read_text(encoding="utf-8"))
    write_points(review, folder)
    write_list(review, folder)
    tally = score(review, load_answers(folder / "answers.json"))
    print("Suggestions against your answers: " + ", ".join(f"{k} {v}" for k, v in tally.items()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(BUILDERS))
    parser.add_argument("--points-only", action="store_true",
                        help="only redo the scan views of the list already built")
    args = parser.parse_args()
    name = args.name
    if args.points_only:
        refresh_points(REVIEWS_DIR / name)
        print(f"Redid the scan views in {REVIEWS_DIR / name}")
        return
    review = BUILDERS[name]()
    # The list is saved before the scan's points are cut out, so a failure
    # there doesn't lose the analysis runs.
    write_list(review, REVIEWS_DIR / name)
    write_points(review, REVIEWS_DIR / name)
    path = write_list(review, REVIEWS_DIR / name)
    print(f"Wrote {len(review['items'])} items to {path}")
