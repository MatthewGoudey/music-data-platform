"""Convert Matt's indie rock top 200 (`rank, artist, album, year, source, returning_artist, note`)
to the shared list shape (QUEUE_SPEC v28).

Ranks 1-100 are Pitchfork's list; ranks 101-200 were picked with Claude to extend it. The note
keeps which half a row came from, and whether its artist already appears higher up.

Usage: uv run python scripts/convert_indie_rock.py seeds/lists/indie_rock_top_200_download.csv \
    seeds/lists/indie_rock_top_200.csv
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

SHARED = ["position", "artist", "album", "year", "priority", "genre", "descriptors", "note"]


def _note(row: dict) -> str:
    parts = [
        "Pitchfork top 100" if row["source"] == "Pitchfork" else "picked with Claude (101-200)"
    ]
    if row.get("returning_artist", "").upper() == "TRUE":
        parts.append("returning artist")
    if row.get("note"):
        parts.append(row["note"].strip())
    return "; ".join(parts)


def convert(src: Path, dst: Path) -> int:
    with src.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with dst.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(SHARED)
        for r in rows:
            w.writerow(
                [r["rank"], r["artist"].strip(), r["album"].strip(), r["year"], "",
                 "Indie Rock", "", _note(r)]
            )  # fmt: skip
    return len(rows)


if __name__ == "__main__":
    print(convert(Path(sys.argv[1]), Path(sys.argv[2])), "rows")
