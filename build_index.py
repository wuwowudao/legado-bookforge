"""Rebuild the local classification reference from a matching Legado export."""

import argparse
import json
from pathlib import Path

from categories import INDEX, build_index

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    data = build_index(json.loads(args.source.read_text(encoding="utf-8-sig")))
    INDEX.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    print(data["size"], data["counts"])
