"""Lossless JSON, normalized CSV and SQLite exports of supplied readings."""
from __future__ import annotations

import csv
from contextlib import closing
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from .util import json_text, new_directory, read_json, schema_path, write_json
from .validation import validate_records

TABLES = {
    "sources": ["source_id", "sha256", "text_sha256", "file_name", "format", "language", "metadata_json", "warnings_json"],
    "source_segments": ["source_id", "segment_id", "locator_json", "text"],
    "records": ["source_id", "record_id", "name_raw", "boundary_status", "citation_raw", "segment_ids_json", "notes_json", "details_json", "payload_json"],
    "facts": ["record_id", "fact_id", "category", "key", "value_raw", "value_json", "certainty", "note", "alternatives_json", "details_json", "payload_json"],
    "events": ["record_id", "event_id", "event_type", "description_raw", "certainty", "note", "alternatives_json", "details_json", "payload_json"],
    "event_facts": ["record_id", "event_id", "fact_id"],
    "dates": ["record_id", "owner_type", "owner_id", "date_id", "role", "raw", "calendar", "year", "month", "day", "precision", "certainty", "note", "alternatives_json", "details_json", "payload_json"],
    "payments": ["record_id", "event_id", "payment_id", "component", "amount_raw", "amount", "currency_raw", "period_raw", "amount_role", "certainty", "note", "alternatives_json", "details_json", "payload_json"],
    "evidence": ["record_id", "item_type", "item_id", "citation_index", "segment_id", "quote"],
    "coverage": ["record_id", "segment_id", "status", "item_ids_json", "note"],
    "excluded_segments": ["source_id", "segment_id", "reason"],
}

PAGE_TABLES = {
    "pages": [
        "source_id", "register_id", "page_id", "page_order", "agreement_Ai",
        "review_flag", "model", "line_count", "char_count", "segment_ids_json", "extra_json",
    ],
    "record_pages": [
        "source_id", "record_id", "register_id", "page_id", "page_order",
        "segment_count", "agreement_Ai", "review_flag",
    ],
}


def _scalar(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json_text(value)


def collect_tables(data: dict, source: dict) -> dict[str, list[dict]]:
    tables: dict[str, list[dict]] = {name: [] for name in TABLES}
    tables["sources"].append({key: source.get(key) for key in TABLES["sources"] if not key.endswith("_json")})
    tables["sources"][0].update(metadata_json=json_text(source.get("metadata", {})), warnings_json=json_text(source.get("warnings", [])))
    tables["source_segments"] = [{"source_id": source["source_id"], "segment_id": s["segment_id"],
        "locator_json": json_text(s["locator"]), "text": s["text"]} for s in source["segments"]]
    for record in data["records"]:
        rid = record["record_id"]
        tables["records"].append({"source_id": source["source_id"], "record_id": rid,
            "name_raw": record["name_raw"], "boundary_status": record.get("boundary_status"),
            "citation_raw": record.get("citation_raw"), "segment_ids_json": json_text(record["segment_ids"]),
            "notes_json": json_text(record["notes"]), "details_json": json_text(record.get("details", {})),
            "payload_json": json_text(record)})

        def evidence(obj: dict, kind: str) -> None:
            for index, citation in enumerate(obj["evidence"], 1):
                tables["evidence"].append({"record_id": rid, "item_type": kind, "item_id": obj[kind + "_id"],
                    "citation_index": index, "segment_id": citation["segment_id"], "quote": citation["quote"]})

        def date_rows(dates: list[dict], owner_type: str, owner_id: str) -> None:
            for date in dates:
                row = {key: date.get(key) for key in TABLES["dates"] if key in date}
                row.update(record_id=rid, owner_type=owner_type, owner_id=owner_id,
                    alternatives_json=json_text(date.get("alternatives", [])),
                    details_json=json_text(date.get("details", {})), payload_json=json_text(date))
                tables["dates"].append(row)
                evidence(date, "date")

        for fact in record["facts"]:
            row = {key: fact.get(key) for key in TABLES["facts"] if key in fact}
            row.update(record_id=rid, value_json=json_text(fact["value"]),
                alternatives_json=json_text(fact.get("alternatives", [])),
                details_json=json_text(fact.get("details", {})), payload_json=json_text(fact))
            tables["facts"].append(row)
            evidence(fact, "fact")
            date_rows(fact.get("dates", []), "fact", fact["fact_id"])
        for event in record["events"]:
            row = {key: event.get(key) for key in TABLES["events"] if key in event}
            row.update(record_id=rid, alternatives_json=json_text(event.get("alternatives", [])),
                details_json=json_text(event.get("details", {})), payload_json=json_text(event))
            tables["events"].append(row)
            evidence(event, "event")
            for fact_id in event["fact_ids"]:
                tables["event_facts"].append({"record_id": rid, "event_id": event["event_id"], "fact_id": fact_id})
            date_rows(event["dates"], "event", event["event_id"])
            for payment in event["payments"]:
                row = {key: payment.get(key) for key in TABLES["payments"] if key in payment}
                row.update(record_id=rid, event_id=event["event_id"], alternatives_json=json_text(payment.get("alternatives", [])),
                    details_json=json_text(payment.get("details", {})), payload_json=json_text(payment))
                tables["payments"].append(row)
                evidence(payment, "payment")
        for decision in record["coverage"]:
            tables["coverage"].append({"record_id": rid, "segment_id": decision["segment_id"],
                "status": decision["status"], "item_ids_json": json_text(decision["item_ids"]), "note": decision["note"]})
    tables["excluded_segments"] = [{"source_id": source["source_id"], **decision} for decision in data["excluded_segments"]]
    if source.get("pages"):
        page_index: dict[str, dict] = {}
        tables["pages"] = []
        tables["record_pages"] = []
        for page in source["pages"]:
            row = {
                "source_id": source["source_id"],
                "register_id": page.get("register_id"),
                "page_id": page.get("page_id"),
                "page_order": page.get("page_order"),
                "agreement_Ai": page.get("agreement_Ai"),
                "review_flag": page.get("review_flag"),
                "model": page.get("model"),
                "line_count": page.get("line_count"),
                "char_count": page.get("char_count"),
                "segment_ids_json": json_text(page.get("segment_ids", [])),
                "extra_json": json_text(page.get("extra", {})),
            }
            tables["pages"].append(row)
            for sid in page.get("segment_ids", []):
                page_index[sid] = page
        for record in data["records"]:
            rid = record["record_id"]
            counts_by_page: dict[tuple[str, str], int] = {}
            page_meta: dict[tuple[str, str], dict] = {}
            for sid in record["segment_ids"]:
                page = page_index.get(sid)
                if page is None:
                    continue
                pkey = (str(page["register_id"]), str(page["page_id"]))
                counts_by_page[pkey] = counts_by_page.get(pkey, 0) + 1
                page_meta[pkey] = page
            for pkey, seg_count in sorted(counts_by_page.items(), key=lambda kv: (kv[0][0], page_meta[kv[0]]["page_order"], kv[0][1])):
                page = page_meta[pkey]
                tables["record_pages"].append({
                    "source_id": source["source_id"],
                    "record_id": rid,
                    "register_id": page["register_id"],
                    "page_id": page["page_id"],
                    "page_order": page["page_order"],
                    "segment_count": seg_count,
                    "agreement_Ai": page.get("agreement_Ai"),
                    "review_flag": page.get("review_flag"),
                })
    return tables


def export_records(records: dict | str | Path, source: dict | str | Path, out: str | Path) -> dict:
    """Validate first; export to a new directory, preserving all supplied detail."""
    data = read_json(records) if isinstance(records, (str, Path)) else records
    prepared = read_json(source) if isinstance(source, (str, Path)) else source
    report = validate_records(data, prepared)
    if not report["valid"]:
        raise ValueError("Validation failed: " + "; ".join(report["errors"][:8]))
    tables = collect_tables(data, prepared)
    target = new_directory(out)
    write_json(target / "records.json", data)
    write_json(target / "source.json", prepared)
    write_json(target / "validation.json", report)
    shutil.copyfile(schema_path(), target / "schema.json")
    database = target / "sicilahval.sqlite"
    table_schemas = dict(TABLES)
    if "pages" in tables:
        table_schemas.update(PAGE_TABLES)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for table, columns in table_schemas.items():
            constraints = {
                "sources": ["PRIMARY KEY(source_id)"],
                "source_segments": ["PRIMARY KEY(source_id,segment_id)", "FOREIGN KEY(source_id) REFERENCES sources(source_id)"],
                "records": ["PRIMARY KEY(record_id)", "FOREIGN KEY(source_id) REFERENCES sources(source_id)"],
                "facts": ["PRIMARY KEY(record_id,fact_id)", "FOREIGN KEY(record_id) REFERENCES records(record_id)"],
                "events": ["PRIMARY KEY(record_id,event_id)", "FOREIGN KEY(record_id) REFERENCES records(record_id)"],
                "event_facts": ["PRIMARY KEY(record_id,event_id,fact_id)", "FOREIGN KEY(record_id,event_id) REFERENCES events(record_id,event_id)", "FOREIGN KEY(record_id,fact_id) REFERENCES facts(record_id,fact_id)"],
                "dates": ["PRIMARY KEY(record_id,date_id)", "FOREIGN KEY(record_id) REFERENCES records(record_id)"],
                "payments": ["PRIMARY KEY(record_id,payment_id)", "FOREIGN KEY(record_id,event_id) REFERENCES events(record_id,event_id)"],
                "evidence": ["PRIMARY KEY(record_id,item_id,citation_index)", "FOREIGN KEY(record_id) REFERENCES records(record_id)"],
                "coverage": ["PRIMARY KEY(record_id,segment_id)", "FOREIGN KEY(record_id) REFERENCES records(record_id)"],
                "excluded_segments": ["PRIMARY KEY(source_id,segment_id)", "FOREIGN KEY(source_id,segment_id) REFERENCES source_segments(source_id,segment_id)"],
                "pages": ["PRIMARY KEY(source_id,register_id,page_id)", "FOREIGN KEY(source_id) REFERENCES sources(source_id)"],
                "record_pages": [
                    "PRIMARY KEY(source_id,record_id,register_id,page_id)",
                    "FOREIGN KEY(record_id) REFERENCES records(record_id)",
                    "FOREIGN KEY(source_id,register_id,page_id) REFERENCES pages(source_id,register_id,page_id)",
                ],
            }.get(table, [])
            definitions = [f'"{column}" TEXT' for column in columns] + constraints
            connection.execute(f'CREATE TABLE "{table}" (' + ",".join(definitions) + ")")
            rows = [[_scalar(row.get(column)) for column in columns] for row in tables[table]]
            connection.executemany(f'INSERT INTO "{table}" VALUES (' + ",".join("?" for _ in columns) + ")", rows)
            with (target / f"{table}.csv").open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(columns)
                writer.writerows(rows)
            saved = connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
            if saved != [tuple(row) for row in rows]:
                raise RuntimeError(f"SQLite round-trip mismatch in {table}")
            # A complete biography payload can exceed csv's 128 KiB default.
            # Raise the limit only for this verification and restore the caller's
            # process setting even when parsing fails.
            previous_limit = csv.field_size_limit()
            largest_field = max((len(value) for row in rows for value in row
                                 if isinstance(value, str)), default=0)
            try:
                csv.field_size_limit(max(previous_limit, largest_field))
                with (target / f"{table}.csv").open(encoding="utf-8-sig", newline="") as handle:
                    saved_csv = list(csv.reader(handle))
            finally:
                csv.field_size_limit(previous_limit)
            if saved_csv != [columns] + [["" if value is None else value for value in row] for row in rows]:
                raise RuntimeError(f"CSV round-trip mismatch in {table}")
        # Typed analytical views keep all base tables lossless TEXT while
        # preventing lexicographic sorting pitfalls on numeric queries.
        connection.execute(
            "CREATE VIEW v_payments_numeric AS "
            "SELECT *, CASE WHEN amount IS NOT NULL AND amount <> '' THEN CAST(amount AS REAL) ELSE NULL END AS amount_num "
            "FROM payments"
        )
        connection.execute(
            "CREATE VIEW v_dates_numeric AS "
            "SELECT *, "
            "CASE WHEN year IS NOT NULL AND year <> '' THEN CAST(year AS INTEGER) ELSE NULL END AS year_num, "
            "CASE WHEN month IS NOT NULL AND month <> '' THEN CAST(month AS INTEGER) ELSE NULL END AS month_num, "
            "CASE WHEN day IS NOT NULL AND day <> '' THEN CAST(day AS INTEGER) ELSE NULL END AS day_num "
            "FROM dates"
        )
        connection.execute(
            "CREATE VIEW v_segment_locators AS "
            "SELECT source_id, segment_id, "
            "json_extract(locator_json, '$.part') AS part, "
            "json_extract(locator_json, '$.register_id') AS register_id, "
            "json_extract(locator_json, '$.page_id') AS page_id, "
            "CAST(json_extract(locator_json, '$.page_order') AS INTEGER) AS page_order, "
            "CAST(json_extract(locator_json, '$.line') AS INTEGER) AS line_no, "
            "CAST(json_extract(locator_json, '$.agreement_Ai') AS REAL) AS agreement_Ai, "
            "json_extract(locator_json, '$.review_flag') AS review_flag, "
            "json_extract(locator_json, '$.model') AS model, "
            "text "
            "FROM source_segments"
        )
        connection.execute("CREATE TABLE extraction_document (payload_json TEXT NOT NULL)")
        connection.execute("INSERT INTO extraction_document VALUES (?)", (json_text(data),))
        connection.execute("CREATE TABLE prepared_source_document (payload_json TEXT NOT NULL)")
        connection.execute("INSERT INTO prepared_source_document VALUES (?)", (json_text(prepared),))
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("SQLite foreign-key check failed")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite integrity check failed")
        connection.commit()
    summary = {"output": str(target), "database": str(database), "counts": report["counts"],
        "tables": {name: len(rows) for name, rows in tables.items()}, "csv_sqlite_cells_match": True,
        "semantic_completeness_proven": False}
    write_json(target / "export_summary.json", summary)
    return summary
