#!/usr/bin/env python3
"""Anonymised copies of a cycle archive for sharing with the owner: stable pseudonyms for user_id / login /
deal_id from one id-mapping file (the same one the golden fixtures use), identifying columns dropped
(email, name, phone), ids embedded in payout keys and notes mapped too, nothing else changed. New real ids get the
next free pseudonym and the mapping is saved, so every cycle's copy speaks of the same client by the same number.

    python3 anon.py --src ~/lot-rewards/archive/cycle-1 --dst ~/lot-rewards/archive/cycle-1-anon --mapping ~/lot-rewards/id-mapping.json

Nothing produced here goes to the repository; the mapping itself is the secret and stays beside the ops folder."""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import shutil

ID_COLUMNS = ("user_id", "login", "deal_id")
DROP_COLUMNS = frozenset({"email", "name", "first_name", "last_name", "full_name", "phone", "user_email", "client_name", "user_name"})
ARCHIVE_FILES = ("results.md", "finance.csv", "lever_impact.csv", "clients.csv", "deals.csv", "inputs.md", "rules-published.md")

_ID_IN_TEXT = re.compile(r"\b(user|user_id|client|login|account)\s+#?(\d+)\b", re.IGNORECASE)
_KEY_ID = re.compile(r"(lotreward:(?:cycle\d+:)?)(\d+)(:|$)")  # payout / idempotency keys carry the user id


class Mapping:
    """{kind: {real: pseudonym}} with sequential pseudonyms per kind; stable across runs through the file."""

    def __init__(self, path: pathlib.Path | None):
        self.path = pathlib.Path(path) if path else None
        self.m: dict[str, dict[str, str]] = {k: {} for k in ID_COLUMNS}
        if self.path and self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for k in ID_COLUMNS:
                self.m[k] = {str(a): str(b) for a, b in (raw.get(k) or {}).items()}
        self.added = 0

    def pseudo(self, kind: str, real: str) -> str:
        real = str(real).strip()
        if real == "":
            return ""
        table = self.m[kind]
        if real not in table:
            nxt = max((int(v) for v in table.values() if v.isdigit()), default=0) + 1
            table[real] = str(nxt)
            self.added += 1
        return table[real]

    def save(self) -> None:
        if self.path and self.added:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.m, indent=1) + "\n", encoding="utf-8")

    def reals(self, kind: str) -> set[str]:
        return set(self.m[kind])


def anonymise_value(value: str, mapping: Mapping) -> str:
    """Ids embedded in other values: payout keys (growth:lotreward:<user>:<date>) and "user 42" / "login 100123"
    in notes. Bare numbers are counts and amounts and stay."""
    value = _KEY_ID.sub(lambda m: f"{m.group(1)}{mapping.pseudo('user_id', m.group(2))}{m.group(3)}", value)
    return _ID_IN_TEXT.sub(lambda m: f"{m.group(1)} {mapping.pseudo('login' if m.group(1).lower() in ('login', 'account') else 'user_id', m.group(2))}", value)


def anonymise_csv(src: pathlib.Path, dst: pathlib.Path, mapping: Mapping) -> None:
    with open(src, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = [c for c in (reader.fieldnames or []) if c.lower() not in DROP_COLUMNS]
        rows = []
        for r in reader:
            out = {}
            for c in fields:
                v = r.get(c, "") or ""
                out[c] = mapping.pseudo(c.lower(), v) if c.lower() in ID_COLUMNS else anonymise_value(v, mapping)
            rows.append(out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def anonymise_text(src: pathlib.Path, dst: pathlib.Path, mapping: Mapping) -> None:
    """Markdown / log copies: ids where the text names them as such and inside payout keys; the real-ids note
    becomes the anonymised note."""
    text = anonymise_value(src.read_text(encoding="utf-8"), mapping)
    text = text.replace("Real IDs; anonymise before sharing.", "Anonymised copy: stable pseudonyms, no real ids.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


def anonymise_dir(src: pathlib.Path, dst: pathlib.Path, mapping_path: pathlib.Path | None, files: tuple[str, ...] = ARCHIVE_FILES) -> list[str]:
    """Copy the named files of `src` into `dst`, anonymised. Returns the files written."""
    src, dst = pathlib.Path(src), pathlib.Path(dst)
    mapping = Mapping(mapping_path)
    done = []
    for name in files:
        f = src / name
        if not f.exists():
            continue
        if f.suffix == ".csv":
            anonymise_csv(f, dst / name, mapping)
        elif f.suffix in (".md", ".log", ".txt"):
            anonymise_text(f, dst / name, mapping)
        else:
            dst.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, dst / name)
        done.append(name)
    mapping.save()
    return done


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--src", required=True)
    p.add_argument("--dst", required=True)
    p.add_argument("--mapping", help="id-mapping.json (created / extended); without it a fresh, unaligned mapping is used and not saved")
    p.add_argument("--files", nargs="*", help="file names to copy (default: the archive set)")
    a = p.parse_args(argv)
    done = anonymise_dir(pathlib.Path(a.src), pathlib.Path(a.dst), pathlib.Path(a.mapping) if a.mapping else None, tuple(a.files) if a.files else ARCHIVE_FILES)
    print(json.dumps({"written": done, "dst": a.dst}))


if __name__ == "__main__":
    main()
