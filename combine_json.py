#!/usr/bin/env python3
"""
Combine the project's JSON files into one auditable master JSON.

This is a lossless packaging/staging step:
- Reads every *.json file in an input directory, or every *.json member in a ZIP.
- Preserves each JSON document under its original filename (without extension).
- Does NOT merge similarly named fields, resolve conflicts, fill nulls, deduplicate,
  recalculate totals, or change source values.
- Writes a source inventory and a master JSON file.

Usage:
    python combine_json.py --input ./json_files --output ./combined_dataset.json
    python combine_json.py --input ./2026-11-25_DATABASE_SNAPSHOT.zip --output ./combined_dataset.json

The output is intentionally source-preserving. Build analytical tables from it only
after approving the data-handling decisions in the audit document.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any


def safe_key(filename: str) -> str:
    """Create a stable section key while retaining the original filename separately."""
    stem = Path(filename).stem
    key = re.sub(r"[^a-zA-Z0-9_]+", "_", stem).strip("_").lower()
    return key or "unnamed_json"


def load_from_directory(folder: Path) -> list[tuple[str, Any]]:
    files = sorted(folder.rglob("*.json"))
    if not files:
        raise FileNotFoundError(f"No .json files found under: {folder}")
    loaded = []
    for path in files:
        relative_name = path.relative_to(folder).as_posix()
        with path.open("r", encoding="utf-8") as f:
            loaded.append((relative_name, json.load(f)))
    return loaded


def load_from_zip(archive_path: Path) -> list[tuple[str, Any]]:
    loaded = []
    with zipfile.ZipFile(archive_path, "r") as archive:
        members = sorted(
            name for name in archive.namelist()
            if name.lower().endswith(".json") and not name.endswith("/")
        )
        if not members:
            raise FileNotFoundError(f"No .json files found inside: {archive_path}")
        for name in members:
            with archive.open(name, "r") as f:
                # utf-8-sig tolerates a UTF-8 BOM if one exists.
                content = f.read().decode("utf-8-sig")
                loaded.append((name, json.loads(content)))
    return loaded


def summarize(value: Any) -> dict[str, Any]:
    """Small structural summary; does not interpret or alter the source document."""
    if isinstance(value, dict):
        list_fields = {
            key: len(item)
            for key, item in value.items()
            if isinstance(item, list)
        }
        return {
            "top_level_type": "object",
            "top_level_keys": list(value.keys()),
            "top_level_list_lengths": list_fields,
        }
    if isinstance(value, list):
        return {
            "top_level_type": "array",
            "record_count": len(value),
        }
    return {
        "top_level_type": type(value).__name__,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Combine project JSON files into one source-preserving master JSON."
    )
    parser.add_argument(
        "--input", required=True,
        help="Folder containing JSON files, or a .zip archive containing JSON files."
    )
    parser.add_argument(
        "--output", default="combined_dataset.json",
        help="Output master JSON path (default: combined_dataset.json)."
    )
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()

    if not input_path.exists():
        parser.error(f"Input path does not exist: {input_path}")

    if input_path.is_dir():
        documents = load_from_directory(input_path)
        input_kind = "directory"
    elif input_path.is_file() and input_path.suffix.lower() == ".zip":
        documents = load_from_zip(input_path)
        input_kind = "zip"
    elif input_path.is_file() and input_path.suffix.lower() == ".json":
        with input_path.open("r", encoding="utf-8") as f:
            documents = [(input_path.name, json.load(f))]
        input_kind = "single_json"
    else:
        parser.error("Input must be a directory, .zip archive, or .json file.")

    sections: dict[str, Any] = {}
    inventory = []
    duplicate_keys: dict[str, int] = {}

    for original_name, document in documents:
        base_key = safe_key(original_name)
        duplicate_keys[base_key] = duplicate_keys.get(base_key, 0) + 1
        section_key = (
            base_key if duplicate_keys[base_key] == 1
            else f"{base_key}__{duplicate_keys[base_key]}"
        )

        sections[section_key] = document
        inventory.append({
            "section_key": section_key,
            "original_filename": original_name,
            **summarize(document),
        })

    output = {
        "metadata": {
            "created_at_utc": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
            "input_path_name": input_path.name,
            "input_kind": input_kind,
            "json_file_count": len(documents),
            "preservation_policy": (
                "Source JSON documents are preserved as separate sections. "
                "No values were cleaned, reconciled, deduplicated, imputed, "
                "recalculated, or removed."
            ),
        },
        "inventory": inventory,
        "sources": sections,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2, allow_nan=False)

    print(f"Combined {len(documents)} JSON file(s).")
    print(f"Output: {output_path}")
    print("Source values were preserved; no analytical reconciliation was performed.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
