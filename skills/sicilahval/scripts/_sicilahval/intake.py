"""Preserve native file hashes and stable text segments without OCR."""
from __future__ import annotations

import json
import math
import re
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .util import digest_bytes, json_text, new_directory, schema_path, write_json
from .formats import html_segments, odt_segments, rtf_segments, utf8

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _paragraph_text(paragraph: ET.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == W + "t":
            parts.append(node.text or "")
        elif node.tag == W + "tab":
            parts.append("\t")
        elif node.tag in (W + "br", W + "cr"):
            parts.append("\n")
        elif node.tag in (W + "footnoteReference", W + "endnoteReference"):
            kind = "footnote" if node.tag == W + "footnoteReference" else "endnote"
            parts.append(f"[{kind}:{node.attrib.get(W + 'id', '?')}]")
    return "".join(parts)


def _docx_segments(path: Path) -> tuple[list[dict], list[str]]:
    segments: list[dict] = []
    warnings: list[str] = []
    with zipfile.ZipFile(path) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("DOCX has no word/document.xml")
        root = ET.fromstring(archive.read("word/document.xml"))
        body = root.find(W + "body")
        if body is None:
            raise ValueError("DOCX has no document body")
        paragraph_no = 0
        table_no = 0
        for block in body:
            if block.tag == W + "p":
                paragraph_no += 1
                text = _paragraph_text(block)
                if text.strip():
                    segments.append({"text": text, "locator": {"part": "document", "paragraph": paragraph_no}})
            elif block.tag == W + "tbl":
                table_no += 1
                for row_no, row in enumerate(block.findall(W + "tr"), 1):
                    for cell_no, cell in enumerate(row.findall(W + "tc"), 1):
                        for para_no, paragraph in enumerate(cell.iter(W + "p"), 1):
                            text = _paragraph_text(paragraph)
                            if text.strip():
                                segments.append({"text": text, "locator": {"part": "document", "table": table_no,
                                    "row": row_no, "cell": cell_no, "paragraph": para_no}})
            else:
                paragraphs = list(block.iter(W + "p"))
                for para_no, paragraph in enumerate(paragraphs, 1):
                    text = _paragraph_text(paragraph)
                    if text.strip():
                        segments.append({"text": text, "locator": {"part": "document",
                            "container": block.tag.rsplit("}", 1)[-1], "paragraph": para_no}})
                if paragraphs:
                    warnings.append("Text in a document container was preserved; review its order and boundaries.")
        for kind, part in (("footnote", "word/footnotes.xml"), ("endnote", "word/endnotes.xml")):
            if part not in archive.namelist():
                continue
            notes = ET.fromstring(archive.read(part))
            for note in notes:
                note_id = note.attrib.get(W + "id", "")
                if note.attrib.get(W + "type") in ("separator", "continuationSeparator"):
                    continue
                for para_no, paragraph in enumerate(note.iter(W + "p"), 1):
                    text = _paragraph_text(paragraph)
                    if text.strip():
                        segments.append({"text": text, "locator": {"part": kind, "note_id": note_id, "paragraph": para_no}})
        # Comments and tracked deletions may be editorial evidence; expose their presence.
        if "word/comments.xml" in archive.namelist():
            comments = ET.fromstring(archive.read("word/comments.xml"))
            for comment in comments:
                for para_no, paragraph in enumerate(comment.iter(W + "p"), 1):
                    text = _paragraph_text(paragraph)
                    if text.strip():
                        segments.append({"text": text, "locator": {"part": "comment",
                            "comment_id": comment.attrib.get(W + "id", ""), "paragraph": para_no}})
            warnings.append("Editorial comments are included separately; review whether they are source evidence.")
        for part in sorted(archive.namelist()):
            if not re.fullmatch(r"word/(?:header|footer)\d+\.xml", part):
                continue
            editorial = ET.fromstring(archive.read(part))
            for para_no, paragraph in enumerate(editorial.iter(W + "p"), 1):
                text = _paragraph_text(paragraph)
                if text.strip():
                    segments.append({"text": text, "locator": {"part": "header" if "header" in part else "footer",
                        "xml_part": part, "paragraph": para_no}})
        # Deleted text is evidence of an editorial state, not silently accepted text.
        revision_parts = [part for part in archive.namelist() if re.fullmatch(
            r"word/(?:document|footnotes|endnotes|comments|header\d+|footer\d+)\.xml", part)]
        deleted = inserted = False
        for part in revision_parts:
            revision_root = ET.fromstring(archive.read(part))
            inserted = inserted or revision_root.find(".//" + W + "ins") is not None
            for number, deletion in enumerate(revision_root.iter(W + "del"), 1):
                text = "".join(node.text or "" for node in deletion.iter() if node.tag in (W + "delText", W + "t"))
                if text.strip():
                    deleted = True
                    segments.append({"text": text, "locator": {"part": "tracked_deletion", "xml_part": part,
                        "deletion": number, "revision_id": deletion.attrib.get(W + "id", "")}})
        if root.find(".//" + W + "drawing") is not None or any(n.startswith("word/media/") for n in archive.namelist()):
            warnings.append("DOCX contains embedded images; image text is not extracted or OCR-checked.")
        if deleted:
            warnings.append("Tracked deletions are preserved as separate editorial segments; review revisions in the original document.")
        if inserted:
            warnings.append("Tracked insertions are present in running text; review revisions before choosing a reading.")
        warnings.append("DOCX locators describe XML order, not printed page numbers; headers and footers are separate editorial segments.")
    return segments, warnings


def _pdf_segments(path: Path) -> tuple[list[dict], list[str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF input requires pypdf; install pypdf or the optional pdf extra from the project repository.") from exc
    reader = PdfReader(path)
    segments: list[dict] = []
    empty_pages: list[int] = []
    for page_no, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if not text.strip():
            empty_pages.append(page_no)
        for line_no, line in enumerate(text.splitlines(), 1):
            if line.strip():
                segments.append({"text": line, "locator": {"part": "pdf", "page": page_no, "line": line_no}})
    warnings = ["PDF text order and page boundaries require visual review; no OCR is performed."]
    if empty_pages:
        warnings.append("Pages with no extracted text: " + ", ".join(map(str, empty_pages)))
    return segments, warnings


def _katip_jsonl_segments(raw: bytes) -> tuple[list[dict], list[dict], list[str]]:
    """Read Katip-Ahval JSONL page transcripts with immutable page locators."""
    text_body = utf8(raw)
    segments: list[dict] = []
    pages: list[dict] = []
    warnings: list[str] = [
        "Katip JSONL transcripts are machine-generated; page-level agreement_Ai is a triage signal, not field-level accuracy."
    ]
    seen_pages: set[tuple[str, str]] = set()
    last_order_by_reg: dict[str, int] = {}
    empty_pages: list[str] = []
    flagged_pages: list[str] = []
    non_monotonic = False
    page_index = 0
    for line_num, raw_line in enumerate(text_body.splitlines(), 1):
        if not raw_line.strip():
            continue
        page_index += 1
        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSONL on line {line_num}: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"JSONL line {line_num} must be a JSON object")
        page_text = obj.get("text")
        if not isinstance(page_text, str):
            raise ValueError(f"JSONL line {line_num} requires a string 'text' field")
        register_id = str(obj.get("register_id") or "unknown")
        page_id = str(obj.get("page_id") or f"p{page_index:04d}")
        if (register_id, page_id) in seen_pages:
            raise ValueError(f"Duplicate page entry in JSONL: {register_id}/{page_id}")
        seen_pages.add((register_id, page_id))
        page_order = obj.get("page_order", page_index)
        if isinstance(page_order, bool) or not isinstance(page_order, int):
            raise ValueError(f"JSONL line {line_num} page_order must be an integer")
        if register_id in last_order_by_reg and page_order < last_order_by_reg[register_id]:
            non_monotonic = True
        last_order_by_reg[register_id] = page_order
        agreement = obj.get("agreement_Ai")
        if agreement is not None:
            if isinstance(agreement, bool) or not isinstance(agreement, (int, float)) or not math.isfinite(agreement):
                raise ValueError(f"JSONL line {line_num} agreement_Ai must be a finite number or null")
            agreement = float(agreement)
            if not (0.0 <= agreement <= 1.0):
                raise ValueError(f"JSONL line {line_num} agreement_Ai must lie in [0, 1]")
        review_flag = obj.get("review_flag")
        if review_flag is not None and not isinstance(review_flag, bool):
            raise ValueError(f"JSONL line {line_num} review_flag must be a boolean or null")
        if review_flag is True:
            flagged_pages.append(f"{register_id}/{page_id}")
        model = obj.get("model")
        if model is not None and not isinstance(model, str):
            raise ValueError(f"JSONL line {line_num} model must be a string or null")
        known_keys = {"register_id", "page_id", "page_order", "text", "agreement_Ai", "review_flag", "model"}
        extra = {k: v for k, v in obj.items() if k not in known_keys}
        page_line_indices: list[int] = []
        cursor = 0
        line_no = 0
        for chunk in page_text.splitlines(keepends=True):
            line_no += 1
            stripped_nl = chunk.rstrip("\r\n")
            char_start = cursor
            char_end = cursor + len(stripped_nl)
            cursor += len(chunk)
            if stripped_nl.strip():
                page_line_indices.append(len(segments))
                segments.append({
                    "text": stripped_nl,
                    "locator": {
                        "part": "katip_page",
                        "register_id": register_id,
                        "page_id": page_id,
                        "page_order": page_order,
                        "line": line_no,
                        "char_start": char_start,
                        "char_end": char_end,
                        "agreement_Ai": agreement,
                        "review_flag": review_flag,
                        "model": model,
                    },
                })
        if not page_line_indices:
            empty_pages.append(f"{register_id}/{page_id}")
        pages.append({
            "register_id": register_id,
            "page_id": page_id,
            "page_order": page_order,
            "agreement_Ai": agreement,
            "review_flag": review_flag,
            "model": model,
            "line_count": len(page_line_indices),
            "char_count": len(page_text),
            "_segment_indices": page_line_indices,
            "extra": extra,
        })
    if non_monotonic:
        warnings.append("JSONL page_order is non-monotonic within a register; review biography boundaries carefully.")
    if empty_pages:
        warnings.append("Katip JSONL pages with no text: " + ", ".join(empty_pages))
    if flagged_pages:
        warnings.append("Katip pages flagged for human verification: " + ", ".join(flagged_pages))
    return segments, pages, warnings


def prepare_source(input_path: str | Path, out: str | Path, language: str = "en", *,
                   title: str | None = None, author: str | None = None,
                   citation: str | None = None, url: str | None = None) -> dict:
    """Prepare a new workspace. Does not identify or extract biographies."""
    if language not in ("en", "tr"):
        raise ValueError("language must be en or tr")
    path = Path(input_path)
    if not path.is_file():
        raise ValueError(f"Input file does not exist: {path}")
    suffix = path.suffix.lower()
    raw = path.read_bytes()
    warnings: list[str] = []
    pages: list[dict] | None = None
    if suffix in (".txt", ".md", ".markdown"):
        text = utf8(raw)
        segments = [{"text": line, "locator": {"part": "text", "line": number}}
                    for number, line in enumerate(text.splitlines(), 1) if line.strip()]
    elif suffix == ".jsonl":
        segments, pages, warnings = _katip_jsonl_segments(raw)
    elif suffix == ".docx":
        segments, warnings = _docx_segments(path)
    elif suffix == ".pdf":
        segments, warnings = _pdf_segments(path)
    elif suffix in (".html", ".htm"):
        segments, warnings = html_segments(raw)
    elif suffix == ".odt":
        segments, warnings = odt_segments(path)
    elif suffix == ".rtf":
        segments, warnings = rtf_segments(raw)
    else:
        raise ValueError("Supported inputs: .txt, .md, .jsonl, .docx, text-based .pdf, .html/.htm, .odt, common .rtf")
    if not segments:
        raise ValueError("No text was extracted. Supply a transcription or separately reviewed OCR text.")
    sha256 = digest_bytes(raw)
    source_id = "src-" + sha256[:16]
    for number, segment in enumerate(segments, 1):
        segment["segment_id"] = f"s{number:06d}"
    source: dict = {"schema_version": "1.0", "source_id": source_id, "sha256": sha256,
              "file_name": path.name, "format": suffix.lstrip("."), "language": language,
              "metadata": {"title": title, "author": author, "citation": citation, "url": url},
              "warnings": warnings, "segments": segments,
              "text_sha256": digest_bytes(json_text(segments).encode("utf-8"))}
    if pages is not None:
        for page in pages:
            indices = page.pop("_segment_indices")
            page["segment_ids"] = [segments[idx]["segment_id"] for idx in indices]
        source["pages"] = pages
    target = new_directory(out)
    write_json(target / "source.json", source)
    write_json(target / "records.template.json", {"schema_version": "1.0", "source_id": source_id,
        "language": language, "records": [], "excluded_segments": []})
    (target / "source.txt").write_text("\n\n".join(
        f"[{s['segment_id']}] {s['text']}" for s in segments) + "\n", encoding="utf-8")
    shutil.copyfile(schema_path(), target / "schema.json")
    return {"source_id": source_id, "sha256": sha256, "segments": len(segments),
            "workspace": str(target), "language": language, "warnings": warnings,
            "next": "Read the complete source and use the sicilahval skill to create records.json."}
