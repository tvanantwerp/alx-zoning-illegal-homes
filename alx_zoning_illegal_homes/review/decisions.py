"""Put the owner's review answers into the map.

Each review with answers on file gives a switch, applied to the city's
buildings before the map's analysis runs. A review without an answers file
changes nothing.
"""
import json
from collections.abc import Callable
from pathlib import Path

from .answers import load_answers
from .build import REVIEWS_DIR
from .lists import heights

APPLIERS = {"heights": heights.decided}


def load(folder: Path = REVIEWS_DIR) -> Callable | None:
    """One switch for every review's answers, or None when no review has any."""
    switches = []
    for name, decide in APPLIERS.items():
        answers_file = folder / name / "answers.json"
        if not answers_file.exists():
            continue
        review = json.loads((folder / name / "items.json").read_text(encoding="utf-8"))
        switch, report = decide(review, load_answers(answers_file))
        print(f"Owner's answers from the {name} review: "
              + ", ".join(f"{len(found)} {what}" for what, found in report.items()))
        for what, found in report.items():
            if what != "switched" and found:
                print(f"  {what}: {', '.join(found)}")
        switches.append(switch)
    if not switches:
        return None

    def switch_all(buildings):
        for switch in switches:
            buildings = switch(buildings)
        return buildings
    return switch_all
