"""Regression tests for Astra audit fixes, Katip-Ahval JSONL bridge and pure-Python EDA."""
from __future__ import annotations

import copy
import csv
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from sicilahval.cli import main as cli_main
from sicilahval.demo import TEXTS, build_example, write_demo
from sicilahval.eda import run_eda
from sicilahval.intake import prepare_source
from sicilahval.katip_bridge import run_katip_pipeline
from sicilahval.numbers import day_values, month_values
from sicilahval.util import read_json, schema_path
from sicilahval.validation import validate_records


class KatipBridgeAndAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def _prepare_appointment(self, text_override: str | None = None):
        original = self.base / "appt.txt"
        original.write_text(text_override if text_override is not None else TEXTS["appointment"], encoding="utf-8")
        workspace = self.base / f"work-{abs(hash(text_override or 'default')) % 100000}"
        prepare_source(original, workspace, "en")
        source = read_json(workspace / "source.json")
        return original, source, build_example("appointment", source, "en")

    # --- Bug 1: Cropped numeric quotes against full source segment ---
    def test_cropped_digit_quote_rejected_against_full_segment(self):
        _, source, records = self._prepare_appointment(TEXTS["appointment"].replace("150 kuruş", "1150 kuruş"))
        payment = records["records"][0]["events"][0]["payments"][0]
        payment["amount_raw"] = "150 kuruş"
        payment["amount"] = 150
        payment["evidence"] = [{"segment_id": "s000004", "quote": "150 kuruş"}]
        report = validate_records(records, source)
        self.assertFalse(report["valid"])
        self.assertIn("amount_raw does not occur", " ".join(report["errors"]))

    def test_cropped_written_turkish_quote_rejected_on_manuk(self):
        resource = schema_path().with_name("examples") / "manuk"
        source = read_json(resource / "source.json")
        records = copy.deepcopy(read_json(resource / "records.json"))
        # manuk-r1-p006 sits in the segment containing "altı yüz yetmiş beş kuruşa"
        target_pay = next(
            p for e in records["records"][0]["events"] for p in e["payments"]
            if p["payment_id"] == "manuk-r1-p006"
        )
        sid = target_pay["evidence"][0]["segment_id"]
        target_pay["amount_raw"] = "altı yüz"
        target_pay["amount"] = 600
        target_pay["evidence"] = [{"segment_id": sid, "quote": "altı yüz"}]
        report = validate_records(records, source)
        self.assertFalse(report["valid"])
        self.assertIn("amount_raw does not occur", " ".join(report["errors"]))

    # --- Bug 2: Month-name consistency & non-empty raw for direct numerics ---
    def test_month_names_and_empty_direct_raw_validated(self):
        self.assertEqual(month_values("bin üç yüz altı senesi Rebiülevvelinin dördünde"), ({3}, set()))
        self.assertEqual(month_values("28 Teşrinievvel sene 1304"), (set(), {10}))
        self.assertEqual(month_values("7Kânunusani sene 1299"), (set(), {1}))
        self.assertEqual(month_values("27 Zilhicce1299"), ({12}, set()))

        raw_rebi = "bin üç yüz altı senesi Rebiülevvelinin dördünde"
        _, source, records = self._prepare_appointment(TEXTS["appointment"].replace("Hicrî 1285", raw_rebi))
        date = records["records"][0]["events"][0]["dates"][0]
        date.update(raw=raw_rebi, calendar="hijri", year=1306, month=12, day=4, precision="day")
        report = validate_records(records, source)
        self.assertFalse(report["valid"])
        self.assertIn("direct month conflicts with recognizable Hijri month name", " ".join(report["errors"]))

        date["month"] = 3
        self.assertTrue(validate_records(records, source)["valid"])

        date["calendar"] = "rumi"
        report_cal = validate_records(records, source)
        self.assertFalse(report_cal["valid"])
        self.assertIn("rumi calendar conflicts with recognizable Hijri month name", " ".join(report_cal["errors"]))

        # Empty raw on direct numeric date & payment rejected
        _, source2, records2 = self._prepare_appointment()
        records2["records"][0]["events"][0]["dates"][0]["raw"] = ""
        records2["records"][0]["events"][0]["payments"][0]["amount_raw"] = ""
        rep_empty = validate_records(records2, source2)
        self.assertFalse(rep_empty["valid"])
        joined = " ".join(rep_empty["errors"])
        self.assertIn("direct numeric date requires non-empty raw text", joined)
        self.assertIn("direct numeric payment requires non-empty amount_raw text", joined)

    # --- Bug 3: Mild HTR punctuation inside compound Turkish day phrases ---
    def test_compound_turkish_day_tolerates_htr_punctuation(self):
        self.assertEqual(day_values("bin üç yüz iki senesi Muharreminin yirmi, beşine"), {25})
        self.assertEqual(day_values("bin üç yüz on bir senesi Cemaziyelahiresinin on. sekizinden"), {18})
        self.assertEqual(day_values("bin üç yüz beş senesi Zilkadesinin yirmi-dokuzunda"), {29})

    # --- Bug 4: Reversed segment order & exact duplicate biography ---
    def test_reversed_segments_and_duplicate_biography_rejected(self):
        _, source, records = self._prepare_appointment()
        bad_order = copy.deepcopy(records)
        bad_order["records"][0]["segment_ids"] = list(reversed(bad_order["records"][0]["segment_ids"]))
        rep_order = validate_records(bad_order, source)
        self.assertFalse(rep_order["valid"])
        self.assertIn("segment_ids must follow prepared source order", " ".join(rep_order["errors"]))

        dup = copy.deepcopy(records)
        clone = copy.deepcopy(dup["records"][0])
        clone["record_id"] = "r0002"
        dup["records"].append(clone)
        rep_dup = validate_records(dup, source)
        self.assertFalse(rep_dup["valid"])
        self.assertIn("duplicate biography", " ".join(rep_dup["errors"]))

    # --- Bug 5: Typed SQLite analytical views fix lexicographic MIN(amount) ---
    def test_sqlite_numeric_views_on_manuk(self):
        out = self.base / "manuk-demo"
        summary = write_demo(out, "en")
        with closing(sqlite3.connect(summary["database"])) as con:
            self.assertEqual(
                con.execute("SELECT MIN(amount_num), MAX(amount_num) FROM v_payments_numeric").fetchone(),
                (75.0, 750.0),
            )
            self.assertEqual(
                con.execute("SELECT MIN(year_num), MAX(year_num) FROM v_dates_numeric WHERE calendar='hijri'").fetchone(),
                (1259, 1306),
            )

    # --- Katip JSONL intake, full pipeline & pure-Python EDA ---
    def test_katip_synthetic_two_page_pipeline_offline(self):
        with patch.object(socket, "socket", side_effect=AssertionError("network forbidden")):
            out = self.base / "katip-synth"
            manifest = run_katip_pipeline(None, out, language="en", synthetic_demo=True)

        self.assertEqual(manifest["stage"], "complete")
        self.assertEqual(manifest["pages"], 2)
        self.assertEqual(manifest["counts"], {"records": 1, "facts": 15, "events": 6, "dates": 7, "payments": 5})

        # Verify pages.csv & record_pages.csv provenance
        with (out / "data/pages.csv").open(encoding="utf-8-sig", newline="") as handle:
            pages = list(csv.DictReader(handle))
        self.assertEqual([p["page_id"] for p in pages], ["P001", "P002"])
        self.assertEqual([p["agreement_Ai"] for p in pages], ["", ""])

        with (out / "data/record_pages.csv").open(encoding="utf-8-sig", newline="") as handle:
            rpages = list(csv.DictReader(handle))
        self.assertEqual([(r["record_id"], r["page_id"]) for r in rpages], [("r0001", "P001"), ("r0001", "P002")])

        # Verify cross-page inferred 175 kuruş links BOTH pages in flat panel CSV
        with (out / "eda/career_payments_panel.csv").open(encoding="utf-8-sig", newline="") as handle:
            panel = {row["payment_id"]: row for row in csv.DictReader(handle)}
        self.assertEqual(panel["p01"]["amount"], "150.0")
        self.assertEqual(panel["p01"]["page_ids"], "SYNTHETIC_DEMO:P001")
        self.assertEqual(panel["p02"]["amount"], "25.0")
        self.assertEqual(panel["p02"]["amount_role"], "increment")
        self.assertEqual(panel["p02"]["page_ids"], "SYNTHETIC_DEMO:P002")
        self.assertEqual(panel["p03"]["amount"], "175.0")
        self.assertEqual(panel["p03"]["certainty"], "inferred")
        self.assertEqual(panel["p03"]["page_ids"], "SYNTHETIC_DEMO:P001;SYNTHETIC_DEMO:P002")

        # Verify both generated SVGs are valid XML
        for svg_name in ("fig_eda_salaries.svg", "fig_eda_diagnostics.svg"):
            root = ET.fromstring((out / "eda" / svg_name).read_text(encoding="utf-8"))
            self.assertTrue(root.tag.endswith("svg"))

    def test_katip_pluggable_reader_and_agreement_diagnostics(self):
        lines = [line for line in TEXTS["appointment"].splitlines() if line.strip()]
        jsonl_path = self.base / "measured_batch.jsonl"
        pages = [
            {
                "register_id": "D008",
                "page_id": "P086",
                "page_order": 86,
                "text": "\n".join(lines[:4]),
                "agreement_Ai": 0.94,
                "review_flag": False,
                "model": "Katip-Ahval",
            },
            {
                "register_id": "D008",
                "page_id": "P087",
                "page_order": 87,
                "text": "\n".join(lines[4:]),
                "agreement_Ai": 0.78,
                "review_flag": True,
                "model": "Katip-Ahval",
            },
        ]
        jsonl_path.write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in pages) + "\n", encoding="utf-8")

        reader_script = self.base / "mock_reader.py"
        src_root = Path(__file__).resolve().parents[1] / "src"
        reader_script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(src_root)!r})\n"
            "from sicilahval.demo import build_example\n"
            "from sicilahval.util import read_json, write_json\n"
            "source = read_json(sys.argv[1])\n"
            "write_json(__import__('pathlib').Path(sys.argv[2]), build_example('appointment', source, 'en'))\n",
            encoding="utf-8",
        )

        out = self.base / "katip-reader-run"
        manifest = run_katip_pipeline(
            jsonl_path,
            out,
            language="en",
            reader_cmd=f"{sys.executable} {reader_script}",
        )
        self.assertEqual(manifest["extraction_mode"], "pluggable_reader")
        pd = manifest["eda"]["page_diagnostics"]
        self.assertEqual(pd["n_pages"], 2)
        self.assertEqual(pd["flagged_pages"], 1)
        self.assertAlmostEqual(pd["review_rate"], 0.5)
        self.assertAlmostEqual(pd["agreement_Ai_median"], 0.86)
        self.assertAlmostEqual(pd["agreement_Ai_min"], 0.78)

        with (out / "eda/officials_summary.csv").open(encoding="utf-8-sig", newline="") as handle:
            official = next(csv.DictReader(handle))
        self.assertEqual(official["n_pages"], "2")
        self.assertEqual(official["min_agreement_Ai"], "0.78")
        self.assertEqual(official["any_review_flag"], "True")

    def test_eda_on_real_manuk_and_zenop_and_cli_commands(self):
        manuk_out = self.base / "real-manuk"
        write_demo(manuk_out, "en")
        eda_manuk = run_eda(manuk_out / "data", self.base / "eda-manuk")
        self.assertEqual(eda_manuk["counts"]["payments"], 6)
        eda_json = read_json(self.base / "eda-manuk/eda_summary.json")
        # Direct levels and increments must stay separated
        groups = {(g["currency_raw"], g["amount_role"], g["certainty"]): g for g in eda_json["payment_statistics_by_group"]}
        self.assertEqual(groups[("kuruş", "level", "direct")]["n"], 5)
        self.assertEqual(groups[("kuruş", "increment", "direct")]["n"], 1)
        self.assertEqual(groups[("kuruş", "increment", "direct")]["median"], 75.0)

        # Verify CLI invocations return exit code 0
        cli_out = self.base / "cli-katip-demo"
        rc = cli_main(["katip", "--demo-synthetic", "--out", str(cli_out)])
        self.assertEqual(rc, 0)
        self.assertTrue((cli_out / "eda/fig_eda_salaries.svg").is_file())


if __name__ == "__main__":
    unittest.main()
