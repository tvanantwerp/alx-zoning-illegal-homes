"""The review lists that can be built, by name."""
from collections.abc import Callable

from . import heights

BUILDERS: dict[str, Callable[[], dict]] = {"heights": heights.build}
