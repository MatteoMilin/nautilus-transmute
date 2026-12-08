"""Which entries the right-click menu shows for a selection.

Kept apart from the Nautilus extension file so it can be tested without Nautilus. An entry
only appears when the programs it needs are installed.
"""
from dataclasses import dataclass

from . import tools
from .formats import (COMBINE_KINDS, LEVELS, SHRINK_ENGINES, TARGETS, convert_engine, ext_of,
                      kind_for_mime, shrink_type)


@dataclass
class Action:
    id: str
    label: str
    args: list  # for `python3 -m nautilus_transmute`


@dataclass
class Submenu:
    id: str
    label: str
    entries: list


def build(selection):
    """Menu entries for `selection`, a list of (path, MIME type) of regular files."""
    if not selection:
        return []
    paths = [path for path, _ in selection]
    kinds = [kind_for_mime(mime or "") for _, mime in selection]
    exts = [ext_of(path) for path in paths]
    entries = []

    convert = [
        Action(f"convert-{ext}", label, ["convert", ext, *paths])
        for ext, label in common_targets(kinds)
        if set(exts) != {ext}  # already in that format
        and all(tools.ready(convert_engine(kind, ext)) for kind in set(kinds))
    ]
    if convert:
        entries.append(Submenu("convert", "Convert to", convert))

    types = {shrink_type(kind, ext) for kind, ext in zip(kinds, exts)}
    if None not in types and all(tools.ready(SHRINK_ENGINES[t]) for t in types):
        levels = [Action(f"shrink-{level}", label, ["shrink", level, *paths]) for level, label in LEVELS.items()]
        entries.append(Submenu("shrink", "Reduce size", levels))

    if len(paths) > 1 and set(kinds) <= COMBINE_KINDS and tools.ready("poppler") \
            and (set(kinds) == {"pdf"} or tools.ready("magick")):
        entries.append(Action("combine", "Combine into one PDF", ["combine", *paths]))
    return entries


def common_targets(kinds):
    """(extension, label) of the formats every selected file can be converted to."""
    common = None
    for kind in kinds:
        targets = TARGETS.get(kind, [])
        exts = {ext for ext, _ in targets}
        common = targets if common is None else [t for t in common if t[0] in exts]
    return common or []
