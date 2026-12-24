# SPDX-License-Identifier: GPL-3.0-or-later
"""The file ledger: which files Pack wrote, and which of them Revert may take away.

Pure Python (no bpy), so the rules that decide whether a file on disk gets moved or
deleted can be tested anywhere (tests/test_ledger.py).

A file is only ever taken away when all of these hold:
  - Pack recorded it, with its size and modified time,
  - it is still exactly that size and time (not repainted, re-exported or replaced),
  - it is a texture file,
  - the caller doesn't list it as still in use.
"""
import json
import os
from dataclasses import dataclass, field

REVERTED_DIR = "_reverted"          # take_away() moves files here unless told to delete
TEXTURE_EXTS = (".tga", ".png")

# Why a file was left where it is.
IN_USE = "IN_USE"                   # the caller still uses it
CHANGED = "CHANGED"                 # size or modified time differs from what Pack wrote
NOT_TEXTURE = "NOT_TEXTURE"         # not a file type Pack writes


def _norm(path):
    return os.path.normpath(os.path.abspath(path))


def _key(path):
    return os.path.normcase(_norm(path))


def _reverted_path(path, number):
    """Where a file goes in "_reverted": under its own name, or with _2, _3... at the end."""
    stem, ext = os.path.splitext(os.path.basename(path))
    end = f"_{number}" if number > 1 else ""
    return os.path.join(os.path.dirname(path), REVERTED_DIR, stem + end + ext)


@dataclass
class Result:
    taken: int = 0                              # files moved or deleted
    kept: list = field(default_factory=list)    # [(file name, reason)]
    failed: list = field(default_factory=list)  # file names the system refused to move or delete


class Ledger:
    def __init__(self):
        self._records = []                      # [{"p": path, "size": int, "mtime": int}]

    @classmethod
    def from_text(cls, text, path_from=str):
        """A ledger from to_text() output. Anything that isn't a complete record is dropped,
        so damaged or hand-written text can never get a file removed.
        path_from: turns a stored path back into a full one, the reverse of path_to."""
        led = cls()
        try:
            raw = json.loads(text)
        except (TypeError, ValueError):
            return led
        for r in raw if isinstance(raw, list) else []:
            if (isinstance(r, dict) and isinstance(r.get("p"), str)
                    and isinstance(r.get("size"), int) and isinstance(r.get("mtime"), int)):
                led._records.append({"p": path_from(r["p"]), "size": r["size"], "mtime": r["mtime"]})
        return led

    def to_text(self, path_to=str):
        return json.dumps([dict(r, p=path_to(r["p"])) for r in self._records])

    def record(self, path):
        """Remember a file that was just written, with its size and modified time."""
        path = _norm(path)
        try:
            st = os.stat(path)
        except OSError:
            return
        self._records = [r for r in self._records if _key(r["p"]) != _key(path)]
        self._records.append({"p": path, "size": st.st_size, "mtime": st.st_mtime_ns})

    def add(self, other):
        """Take over the records of another ledger. A file that is in both keeps its newest one."""
        newest = {_key(r["p"]): r for r in sorted(self._records + other._records, key=lambda r: r["mtime"])}
        self._records = list(newest.values())

    def files(self):
        """Recorded files that are still on disk."""
        return [r["p"] for r in self._records if os.path.isfile(r["p"])]

    def take_away(self, in_use=(), permanent=False):
        """Move every recorded file that is still untouched into a "_reverted" folder next
        to it, or delete it when permanent is True. The ledger is empty afterwards: files
        that stayed are no longer ours to touch. Returns a Result.
        Nothing in "_reverted" is ever replaced: files from a later Revert get a number, the
        same one for all of them so a set of textures stays together."""
        using = {_key(p) for p in in_use}
        out = Result()
        number = 1
        while any(os.path.exists(_reverted_path(r["p"], number)) for r in self._records):
            number += 1
        for rec in self._records:
            path = rec["p"]
            if not os.path.isfile(path):
                continue
            name = os.path.basename(path)
            if _key(path) in using:
                out.kept.append((name, IN_USE))
            elif os.path.splitext(path)[1].lower() not in TEXTURE_EXTS:
                out.kept.append((name, NOT_TEXTURE))
            elif not self._unchanged(rec):
                out.kept.append((name, CHANGED))
            else:
                try:
                    if permanent:
                        os.remove(path)
                    else:
                        target = _reverted_path(path, number)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        os.rename(path, target)
                    out.taken += 1
                except OSError:
                    out.failed.append(name)
        self._records = []
        return out

    @staticmethod
    def _unchanged(rec):
        try:
            st = os.stat(rec["p"])
        except OSError:
            return False
        return st.st_size == rec["size"] and st.st_mtime_ns == rec["mtime"]
