"""Automated Katip-Ahval JSONL -> sicilahval -> CSV/SQLite -> EDA bridge.

Keeps GPU/HTR inference and semantic extraction strictly modular while
providing a single reproducible command for batch archival processing.
"""
from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

from .demo import TEXTS, build_example
from .eda import run_eda
from .export import export_records
from .intake import prepare_source
from .util import new_directory, read_json, write_json
from .validation import validate_records


def build_synthetic_katip_jsonl(path: str | Path) -> Path:
    """Write the bundled synthetic appointment text as a two-page Katip JSONL batch.

    Page 1 holds lines 1-4 (synthetic notice, identity and initial 150 kuruş
    appointment). Page 2 holds lines 5-9 (the +25 kuruş increment yielding the
    cross-page 175 kuruş inferred level, concurrent teaching, honour, pension
    and death). Page agreement_Ai is left null because synthetic text has no
    measured HTR ensemble run.
    """
    lines = [line for line in TEXTS["appointment"].splitlines() if line.strip()]
    pages = [
        {
            "register_id": "SYNTHETIC_DEMO",
            "page_id": "P001",
            "page_order": 1,
            "text": "\n".join(lines[:4]),
            "agreement_Ai": None,
            "review_flag": False,
            "model": "synthetic_fixture",
            "synthetic": True,
        },
        {
            "register_id": "SYNTHETIC_DEMO",
            "page_id": "P002",
            "page_order": 2,
            "text": "\n".join(lines[4:]),
            "agreement_Ai": None,
            "review_flag": False,
            "model": "synthetic_fixture",
            "synthetic": True,
        },
    ]
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(json.dumps(page, ensure_ascii=False) for page in pages) + "\n", encoding="utf-8")
    return dest


def run_katip_pipeline(
    input_path: str | Path | None,
    out: str | Path,
    *,
    language: str = "en",
    records_path: str | Path | None = None,
    reader_cmd: str | None = None,
    synthetic_demo: bool = False,
    title: str | None = None,
    author: str | None = None,
    citation: str | None = None,
    url: str | None = None,
) -> dict[str, Any]:
    """Run prepare -> [extract] -> validate -> export -> eda on a Katip-Ahval JSONL batch."""
    if sum(bool(x) for x in (records_path, reader_cmd, synthetic_demo)) > 1:
        raise ValueError("Specify at most one of --records, --reader or --demo-synthetic")
    if synthetic_demo and input_path is not None:
        raise ValueError("Do not supply an input JSONL path together with --demo-synthetic")
    if not synthetic_demo and input_path is None:
        raise ValueError("Supply a Katip JSONL input file or pass --demo-synthetic")
    if not synthetic_demo and Path(input_path).suffix.lower() != ".jsonl":
        raise ValueError("Katip pipeline expects a .jsonl page batch")

    target = new_directory(out)
    if synthetic_demo:
        jsonl_file = build_synthetic_katip_jsonl(target / "katip_pages_synthetic.jsonl")
        title = title or "Synthetic two-page Katip-Ahval -> sicilahval demonstration"
        author = author or "Fatih Kansoy"
        citation = citation or "Invented synthetic fixture; not an archival record"
    else:
        jsonl_file = Path(input_path)

    work_dir = target / "work"
    prep = prepare_source(
        jsonl_file,
        work_dir,
        language=language,
        title=title,
        author=author,
        citation=citation,
        url=url,
    )
    source = read_json(work_dir / "source.json")

    # Stage 2: obtain structured records.json
    records_file = work_dir / "records.json"
    extraction_mode = "prepare_only"
    if synthetic_demo:
        records = build_example("appointment", source, language=language)
        write_json(records_file, records)
        extraction_mode = "synthetic_two_page_demo"
    elif records_path is not None:
        records = read_json(records_path)
        write_json(records_file, records)
        extraction_mode = "supplied_records"
    elif reader_cmd is not None:
        args = shlex.split(reader_cmd) + [str(work_dir / "source.json"), str(records_file)]
        completed = subprocess.run(args, text=True, capture_output=True)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()[:400]
            raise ValueError(f"Reader command exited with code {completed.returncode}: {detail}")
        if not records_file.is_file():
            raise ValueError(f"Reader command did not create {records_file}")
        records = read_json(records_file)
        extraction_mode = "pluggable_reader"
    else:
        manifest = {
            "stage": "prepared",
            "output": str(target),
            "source_id": prep["source_id"],
            "pages": len(source.get("pages", [])),
            "segments": prep["segments"],
            "work_dir": str(work_dir),
            "next": (
                f"Create {records_file} with the sicilahval skill or local reader, "
                f"then re-run with --records {records_file} or --reader <cmd>."
            ),
        }
        write_json(target / "pipeline_manifest.json", manifest)
        return manifest

    # Stage 3: hardened validation against immutable JSONL source bytes
    report = validate_records(records, source, original=jsonl_file)
    write_json(work_dir / "validation.json", report)
    if not report["valid"]:
        raise ValueError("Validation failed: " + "; ".join(report["errors"][:8]))

    # Stage 4: lossless export (11 core tables + pages + record_pages + SQLite numeric views)
    data_summary = export_records(records, source, target / "data")

    # Stage 5: pure-Python EDA + flat econometric CSVs + austere SVG figures
    eda_summary = run_eda(target / "data", target / "eda")

    manifest = {
        "stage": "complete",
        "extraction_mode": extraction_mode,
        "synthetic": bool(synthetic_demo),
        "output": str(target),
        "input_jsonl": str(jsonl_file),
        "source_id": prep["source_id"],
        "sha256": prep["sha256"],
        "pages": len(source.get("pages", [])),
        "counts": report["counts"],
        "validation_warnings": report["warnings"],
        "data": data_summary,
        "eda": eda_summary,
    }
    write_json(target / "pipeline_manifest.json", manifest)
    return manifest
