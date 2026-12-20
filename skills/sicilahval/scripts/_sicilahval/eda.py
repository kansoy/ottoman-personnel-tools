"""Pure-Python exploratory data analysis and austere publication SVGs for sicilahval exports.

Zero third-party dependencies (standard library only). Keeps currencies,
payment roles, calendars and direct vs. inferred readings strictly separated.
"""
from __future__ import annotations

import csv
import html
import json
import math
import statistics
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .util import new_directory, write_json

_INK = "#111111"
_MUTED = "#6b7280"
_GRID = "#e5e7eb"
_BLUE = "#0F4C81"
_CRIMSON = "#B91C1C"
_FONT = "system-ui, -apple-system, 'Helvetica Neue', Arial, sans-serif"


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    previous_limit = csv.field_size_limit()
    try:
        csv.field_size_limit(max(previous_limit, 10_000_000))
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))
    finally:
        csv.field_size_limit(previous_limit)


def _to_decimal(raw: str | None) -> Decimal | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        val = Decimal(str(raw).strip())
    except InvalidOperation:
        return None
    return val if val.is_finite() else None


def _to_int(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        return None


def _to_float(raw: str | None) -> float | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        val = float(str(raw).strip())
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _to_bool(raw: str | None) -> bool | None:
    if raw is None or not str(raw).strip():
        return None
    lowered = str(raw).strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return None


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        raise ValueError("empty list")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * pct
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    weight = pos - lo
    return sorted_vals[lo] * (1.0 - weight) + sorted_vals[hi] * weight


def _numeric_summary(values: list[float]) -> dict[str, Any]:
    ordered = sorted(values)
    q25 = _percentile(ordered, 0.25)
    med = _percentile(ordered, 0.50)
    q75 = _percentile(ordered, 0.75)
    return {
        "n": len(ordered),
        "min": round(ordered[0], 4),
        "q25": round(q25, 4),
        "median": round(med, 4),
        "q75": round(q75, 4),
        "iqr": round(q75 - q25, 4),
        "max": round(ordered[-1], 4),
        "mean": round(statistics.fmean(ordered), 4),
    }


def _fmt_num(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val)):,}"
    return f"{val:,.2f}"


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "" if row.get(k) is None else row.get(k) for k in fieldnames})


def _svg_salary_figure(panel_rows: list[dict[str, Any]], out_path: Path) -> None:
    """Render an austere pure-white salary trajectory or distribution SVG."""
    width, height = 760, 420
    margin_l, margin_r, margin_t, margin_b = 76, 36, 56, 62
    plot_w = width - margin_l - margin_r
    plot_h = height - margin_t - margin_b

    # Choose dominant currency among dated salary-level observations, falling back to any dated payments.
    dated_levels = [
        r for r in panel_rows
        if r["amount"] is not None and r["year_primary"] is not None and r["amount_role"] == "level"
    ]
    dated_any = [
        r for r in panel_rows
        if r["amount"] is not None and r["year_primary"] is not None
    ]
    pool = dated_levels or dated_any
    currency_counts = Counter(r["currency_raw"] or "(unspecified)" for r in pool)
    target_currency = currency_counts.most_common(1)[0][0] if currency_counts else "kuruş"
    points = [r for r in pool if (r["currency_raw"] or "(unspecified)") == target_currency]

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]

    if not points:
        parts.append(
            f'<text x="{width/2:.1f}" y="{height/2:.1f}" text-anchor="middle" '
            f'font-family="{_FONT}" font-size="13" fill="{_MUTED}">'
            'No dated numeric payment levels available in this export.</text>'
        )
        parts.append("</svg>")
        out_path.write_text("\n".join(parts) + "\n", encoding="utf-8")
        return

    # Group by official
    by_record: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in points:
        by_record[row["record_id"]].append(row)
    for rows in by_record.values():
        rows.sort(key=lambda r: (r["year_primary"], 0 if r["certainty"] == "direct" else 1, r["payment_id"]))

    calendar_counts = Counter(r["calendar_primary"] or "year" for r in points)
    primary_cal = calendar_counts.most_common(1)[0][0]
    cal_label = {"hijri": "Hijri year", "rumi": "Rumi year", "gregorian": "Gregorian year"}.get(primary_cal, "Year")

    title = (
        f"Evidence-linked salary trajectory ({target_currency})"
        if len(by_record) == 1
        else f"Evidence-linked salary trajectories ({len(by_record)} biographies, {target_currency})"
    )
    subtitle = "Filled circles indicate direct source readings; hollow circles indicate linked inferred readings."
    parts.append(
        f'<text x="{margin_l}" y="26" font-family="{_FONT}" font-size="14" font-weight="600" fill="{_INK}">'
        f'{html.escape(title)}</text>'
    )
    parts.append(
        f'<text x="{margin_l}" y="43" font-family="{_FONT}" font-size="11" fill="{_MUTED}">'
        f'{html.escape(subtitle)}</text>'
    )

    years = [int(r["year_primary"]) for r in points]
    amounts = [float(r["amount"]) for r in points]
    x_min, x_max = min(years), max(years)
    if x_min == x_max:
        x_min -= 1
        x_max += 1
    else:
        pad = max(1, int(round((x_max - x_min) * 0.08)))
        x_min -= pad
        x_max += pad

    y_max_raw = max(amounts)
    y_min = 0.0
    if y_max_raw <= 0:
        y_max = 100.0
    else:
        step = 10 ** math.floor(math.log10(y_max_raw))
        for mult in (0.1, 0.2, 0.25, 0.5, 1.0, 2.0):
            cand = step * mult
            if y_max_raw / cand <= 6:
                y_step = cand
                break
        else:
            y_step = step
        y_max = math.ceil((y_max_raw * 1.14) / y_step) * y_step

    def sx(yr: float) -> float:
        return margin_l + (yr - x_min) / (x_max - x_min) * plot_w

    def sy(val: float) -> float:
        return margin_t + plot_h - (val - y_min) / (y_max - y_min) * plot_h

    # Horizontal gridlines and y ticks
    n_ticks = 5
    for idx in range(n_ticks + 1):
        val = y_min + (y_max - y_min) * idx / n_ticks
        yy = sy(val)
        parts.append(
            f'<line x1="{margin_l}" y1="{yy:.1f}" x2="{width - margin_r}" y2="{yy:.1f}" '
            f'stroke="{_GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{margin_l - 10}" y="{yy + 4:.1f}" text-anchor="end" '
            f'font-family="{_FONT}" font-size="11" fill="{_MUTED}">{html.escape(_fmt_num(val))}</text>'
        )

    # Axes
    parts.append(
        f'<line x1="{margin_l}" y1="{margin_t + plot_h}" x2="{width - margin_r}" y2="{margin_t + plot_h}" '
        f'stroke="{_INK}" stroke-width="1.2"/>'
    )
    parts.append(
        f'<line x1="{margin_l}" y1="{margin_t}" x2="{margin_l}" y2="{margin_t + plot_h}" '
        f'stroke="{_INK}" stroke-width="1.2"/>'
    )

    # X ticks (distinct years if <= 10, else evenly spaced integers)
    unique_years = sorted(set(years))
    if len(unique_years) <= 10:
        x_ticks = unique_years
    else:
        span = x_max - x_min
        step_x = max(1, int(round(span / 6)))
        x_ticks = list(range(x_min, x_max + 1, step_x))
    for yr in x_ticks:
        xx = sx(yr)
        parts.append(
            f'<line x1="{xx:.1f}" y1="{margin_t + plot_h}" x2="{xx:.1f}" y2="{margin_t + plot_h + 5}" '
            f'stroke="{_INK}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{xx:.1f}" y="{margin_t + plot_h + 20}" text-anchor="middle" '
            f'font-family="{_FONT}" font-size="11" fill="{_INK}">{yr}</text>'
        )

    parts.append(
        f'<text x="{margin_l + plot_w/2:.1f}" y="{height - 14}" text-anchor="middle" '
        f'font-family="{_FONT}" font-size="12" fill="{_INK}">{html.escape(cal_label)}</text>'
    )
    parts.append(
        f'<text x="20" y="{margin_t + plot_h/2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 20 {margin_t + plot_h/2:.1f})" '
        f'font-family="{_FONT}" font-size="12" fill="{_INK}">Amount ({html.escape(target_currency)})</text>'
    )

    palette = [_BLUE, _INK, _MUTED, _CRIMSON]
    for rec_idx, (rid, rows) in enumerate(sorted(by_record.items())):
        color = palette[rec_idx % len(palette)]
        salary_rows = [r for r in rows if r["component"] == "salary"]
        other_rows = [r for r in rows if r["component"] != "salary"]
        if len(salary_rows) >= 2:
            coords = " ".join(f"{sx(r['year_primary']):.1f},{sy(float(r['amount'])):.1f}" for r in salary_rows)
            parts.append(
                f'<polyline fill="none" stroke="{color}" stroke-width="1.8" points="{coords}"/>'
            )
        for row in rows:
            xx = sx(row["year_primary"])
            yy = sy(float(row["amount"]))
            is_inferred = row["certainty"] != "direct"
            is_pension = row["component"] == "pension"
            point_color = _CRIMSON if is_pension else color
            fill = "#FFFFFF" if is_inferred else point_color
            parts.append(
                f'<circle cx="{xx:.1f}" cy="{yy:.1f}" r="5.2" fill="{fill}" '
                f'stroke="{point_color}" stroke-width="2"/>'
            )
            if len(points) <= 14:
                tag = _fmt_num(float(row["amount"]))
                if is_inferred:
                    tag += " (inf.)"
                elif is_pension:
                    tag += " (pen.)"
                parts.append(
                    f'<text x="{xx:.1f}" y="{yy - 10:.1f}" text-anchor="middle" '
                    f'font-family="{_FONT}" font-size="10.5" font-weight="500" fill="{point_color}">'
                    f'{html.escape(tag)}</text>'
                )
        if len(by_record) > 1 and rows:
            last = rows[-1]
            parts.append(
                f'<text x="{sx(last["year_primary"]) + 8:.1f}" y="{sy(float(last["amount"])) + 4:.1f}" '
                f'font-family="{_FONT}" font-size="10" fill="{color}">{html.escape(last["name_raw"][:22])}</text>'
            )

    # Minimal legend top-right inside plot header
    leg_y = 24
    leg_x = width - margin_r - 225
    parts.append(f'<circle cx="{leg_x}" cy="{leg_y - 4}" r="4.5" fill="{_BLUE}" stroke="{_BLUE}" stroke-width="1.8"/>')
    parts.append(f'<text x="{leg_x + 10}" y="{leg_y}" font-family="{_FONT}" font-size="10.5" fill="{_INK}">Direct level</text>')
    parts.append(f'<circle cx="{leg_x + 92}" cy="{leg_y - 4}" r="4.5" fill="#FFFFFF" stroke="{_BLUE}" stroke-width="1.8"/>')
    parts.append(f'<text x="{leg_x + 102}" y="{leg_y}" font-family="{_FONT}" font-size="10.5" fill="{_INK}">Inferred</text>')
    if any(r["component"] == "pension" for r in points):
        parts.append(f'<circle cx="{leg_x + 162}" cy="{leg_y - 4}" r="4.5" fill="{_CRIMSON}" stroke="{_CRIMSON}" stroke-width="1.8"/>')
        parts.append(f'<text x="{leg_x + 172}" y="{leg_y}" font-family="{_FONT}" font-size="10.5" fill="{_INK}">Pension</text>')

    parts.append("</svg>")
    out_path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def _svg_diagnostics_figure(summary: dict[str, Any], out_path: Path) -> None:
    """Render an austere pure-white two-panel extraction & provenance diagnostic SVG."""
    width, height = 760, 360
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]

    # Panel A (left): Event types
    events = list(summary["event_type_counts"].items())[:8]
    parts.append(
        f'<text x="28" y="28" font-family="{_FONT}" font-size="13" font-weight="600" fill="{_INK}">'
        'A. Extracted career event profile</text>'
    )
    n_rec = summary["counts"]["records"]
    bio_word = "biography" if n_rec == 1 else "biographies"
    parts.append(
        f'<text x="28" y="44" font-family="{_FONT}" font-size="10.5" fill="{_MUTED}">'
        f'{n_rec} {bio_word}, {summary["counts"]["events"]} events, {summary["counts"]["payments"]} payment items</text>'
    )
    if events:
        max_ev = max(v for _, v in events)
        bar_x = 180
        bar_max_w = 155
        row_h = 30
        start_y = 72
        for idx, (etype, cnt) in enumerate(events):
            yy = start_y + idx * row_h
            bw = max(4.0, (cnt / max_ev) * bar_max_w)
            label = etype.replace("_", " ")
            if len(label) > 22:
                label = label[:20] + "…"
            parts.append(
                f'<text x="{bar_x - 8}" y="{yy + 13}" text-anchor="end" '
                f'font-family="{_FONT}" font-size="10.5" fill="{_INK}">{html.escape(label)}</text>'
            )
            parts.append(
                f'<rect x="{bar_x}" y="{yy + 2}" width="{bw:.1f}" height="15" fill="{_BLUE}"/>'
            )
            parts.append(
                f'<text x="{bar_x + bw + 6:.1f}" y="{yy + 13}" '
                f'font-family="{_FONT}" font-size="10.5" font-weight="600" fill="{_INK}">{cnt}</text>'
            )
    else:
        parts.append(
            f'<text x="28" y="96" font-family="{_FONT}" font-size="11" fill="{_MUTED}">No events recorded.</text>'
        )

    # Vertical hairline divider
    parts.append(f'<line x1="382" y1="20" x2="382" y2="{height - 22}" stroke="{_GRID}" stroke-width="1"/>')

    # Panel B (right): Epistemic certainty breakdown across item tables
    parts.append(
        f'<text x="406" y="28" font-family="{_FONT}" font-size="13" font-weight="600" fill="{_INK}">'
        'B. Direct vs. inferred provenance audit</text>'
    )
    page_diag = summary.get("page_diagnostics")
    if page_diag:
        p_word = "page" if page_diag["n_pages"] == 1 else "pages"
        sub_b = f'{page_diag["n_pages"]} source {p_word}, {page_diag["flagged_pages"]} flagged for verification'
    else:
        sub_b = f'{summary["counts"]["source_segments"]} segments, {summary["counts"]["evidence_citations"]} exact citations'
    parts.append(
        f'<text x="406" y="44" font-family="{_FONT}" font-size="10.5" fill="{_MUTED}">'
        f'{html.escape(sub_b)}</text>'
    )

    categories = [
        ("Facts", summary["certainty_counts"]["facts"]),
        ("Events", summary["certainty_counts"]["events"]),
        ("Dates", summary["certainty_counts"]["dates"]),
        ("Payments", summary["certainty_counts"]["payments"]),
    ]
    bx = 478
    bw_total = 220
    by0 = 84
    for idx, (label, counts) in enumerate(categories):
        yy = by0 + idx * 46
        direct = counts.get("direct", 0)
        inferred = counts.get("inferred", 0)
        other = sum(v for k, v in counts.items() if k not in ("direct", "inferred"))
        tot = direct + inferred + other
        parts.append(
            f'<text x="{bx - 10}" y="{yy + 13}" text-anchor="end" '
            f'font-family="{_FONT}" font-size="11" fill="{_INK}">{label}</text>'
        )
        if tot > 0:
            w_dir = (direct / tot) * bw_total
            w_inf = (inferred / tot) * bw_total
            w_oth = (other / tot) * bw_total
            cur_x = bx
            if w_dir > 0:
                parts.append(f'<rect x="{cur_x:.1f}" y="{yy + 1}" width="{w_dir:.1f}" height="16" fill="{_BLUE}"/>')
                cur_x += w_dir
            if w_inf > 0:
                parts.append(
                    f'<rect x="{cur_x:.1f}" y="{yy + 1}" width="{w_inf:.1f}" height="16" '
                    f'fill="#FFFFFF" stroke="{_BLUE}" stroke-width="1.5"/>'
                )
                cur_x += w_inf
            if w_oth > 0:
                parts.append(f'<rect x="{cur_x:.1f}" y="{yy + 1}" width="{w_oth:.1f}" height="16" fill="{_CRIMSON}"/>')
            parts.append(
                f'<text x="{bx + bw_total + 8}" y="{yy + 13}" '
                f'font-family="{_FONT}" font-size="10.5" fill="{_MUTED}">{direct}/{tot}</text>'
            )
        else:
            parts.append(
                f'<rect x="{bx}" y="{yy + 1}" width="{bw_total}" height="16" fill="#FFFFFF" stroke="{_GRID}" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{bx + bw_total + 8}" y="{yy + 13}" font-family="{_FONT}" font-size="10.5" fill="{_MUTED}">0</text>'
            )

    # Legend for Panel B
    ly = 286
    parts.append(f'<rect x="406" y="{ly}" width="11" height="11" fill="{_BLUE}"/>')
    parts.append(f'<text x="422" y="{ly + 10}" font-family="{_FONT}" font-size="10.5" fill="{_INK}">Direct reading</text>')
    parts.append(f'<rect x="518" y="{ly}" width="11" height="11" fill="#FFFFFF" stroke="{_BLUE}" stroke-width="1.5"/>')
    parts.append(f'<text x="534" y="{ly + 10}" font-family="{_FONT}" font-size="10.5" fill="{_INK}">Inferred (linked)</text>')
    parts.append(f'<rect x="646" y="{ly}" width="11" height="11" fill="{_CRIMSON}"/>')
    parts.append(f'<text x="662" y="{ly + 10}" font-family="{_FONT}" font-size="10.5" fill="{_INK}">Uncertain</text>')

    if page_diag and page_diag.get("agreement_Ai_median") is not None:
        parts.append(
            f'<text x="406" y="326" font-family="{_FONT}" font-size="10.5" fill="{_MUTED}">'
            f'Page agreement median A<tspan baseline-shift="sub" font-size="8">i</tspan> = {page_diag["agreement_Ai_median"]:.3f} '
            f'(min {page_diag["agreement_Ai_min"]:.3f}, max {page_diag["agreement_Ai_max"]:.3f})</text>'
        )
    elif page_diag:
        parts.append(
            f'<text x="406" y="326" font-family="{_FONT}" font-size="10.5" fill="{_MUTED}">'
            'Page agreement A<tspan baseline-shift="sub" font-size="8">i</tspan> not supplied (synthetic or unmeasured batch).</text>'
        )

    parts.append("</svg>")
    out_path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def _markdown_report(summary: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Sicilahval Exploratory Data Analysis Summary",
        "",
        "## Corpus Counts",
        "",
        "| Metric | Count |",
        "|---|---:|",
    ]
    for key, val in summary["counts"].items():
        lines.append(f"| {key} | {val} |")
    lines.extend(["", "## Payment Summary by Currency, Role and Certainty", ""])
    if summary["payment_statistics_by_group"]:
        lines.append("| Currency | Role | Certainty | N | Min | Median | IQR | Max |")
        lines.append("|---|---|---|---:|---:|---:|---:|---:|")
        for grp in summary["payment_statistics_by_group"]:
            lines.append(
                f"| {grp['currency_raw'] or '(none)'} | {grp['amount_role']} | {grp['certainty']} "
                f"| {grp['n']} | {_fmt_num(grp['min'])} | {_fmt_num(grp['median'])} "
                f"| {_fmt_num(grp['iqr'])} | {_fmt_num(grp['max'])} |"
            )
    else:
        lines.append("No numeric payment values recorded.")
    if summary.get("page_diagnostics"):
        pd = summary["page_diagnostics"]
        lines.extend([
            "",
            "## Source Page Provenance",
            "",
            f"- Registers: {pd['n_registers']}, Pages: {pd['n_pages']}, Flagged for verification: {pd['flagged_pages']} ({pd['review_rate']*100:.1f}%)",
        ])
        if pd["agreement_Ai_median"] is not None:
            lines.append(
                f"- Page-level agreement $A_i$: median {pd['agreement_Ai_median']:.3f} "
                f"(range {pd['agreement_Ai_min']:.3f} to {pd['agreement_Ai_max']:.3f})"
            )
        lines.append(f"- Note: {pd['note']}")
    lines.extend([
        "",
        "## Generated Files",
        "",
        "- `officials_summary.csv` — one flat row per biography.",
        "- `career_payments_panel.csv` — one flat row per payment item with source pages and quotes.",
        "- `fig_eda_salaries.svg` — pure-white career salary trajectory figure.",
        "- `fig_eda_diagnostics.svg` — pure-white event and epistemic provenance figure.",
        "",
    ])
    return "\n".join(lines)


def run_eda(export_dir: str | Path, out: str | Path) -> dict[str, Any]:
    """Generate econometric CSV panels, summary statistics and SVGs from an export folder."""
    src = Path(export_dir)
    if not (src / "records.csv").is_file():
        raise ValueError(f"Not a sicilahval export directory (missing records.csv): {src}")

    records = _read_csv(src / "records.csv")
    facts = _read_csv(src / "facts.csv")
    events = _read_csv(src / "events.csv")
    dates = _read_csv(src / "dates.csv")
    payments = _read_csv(src / "payments.csv")
    evidence = _read_csv(src / "evidence.csv")
    coverage = _read_csv(src / "coverage.csv")
    segments = _read_csv(src / "source_segments.csv")
    excluded = _read_csv(src / "excluded_segments.csv")
    pages = _read_csv(src / "pages.csv")
    record_pages = _read_csv(src / "record_pages.csv")

    # Segment -> page provenance lookup
    seg_page_info: dict[str, dict[str, Any]] = {}
    for seg in segments:
        loc = json.loads(seg["locator_json"]) if seg.get("locator_json") else {}
        if loc.get("page_id") is not None:
            seg_page_info[seg["segment_id"]] = {
                "register_id": loc.get("register_id"),
                "page_id": loc.get("page_id"),
                "page_order": loc.get("page_order"),
                "agreement_Ai": _to_float(str(loc.get("agreement_Ai"))) if loc.get("agreement_Ai") is not None else None,
                "review_flag": loc.get("review_flag") if isinstance(loc.get("review_flag"), bool) else None,
            }

    # Evidence lookup by (record_id, item_type, item_id)
    ev_by_item: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    for row in evidence:
        ev_by_item[(row["record_id"], row["item_type"], row["item_id"])].append(row)

    # Event dates lookup by (record_id, event_id)
    event_dates: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in dates:
        if row["owner_type"] == "event":
            event_dates[(row["record_id"], row["owner_id"])].append(row)

    event_lookup = {(e["record_id"], e["event_id"]): e for e in events}
    record_lookup = {r["record_id"]: r for r in records}

    # Build flat career_payments_panel rows
    panel_rows: list[dict[str, Any]] = []
    for pay in payments:
        rid = pay["record_id"]
        eid = pay["event_id"]
        pid = pay["payment_id"]
        rec = record_lookup.get(rid, {})
        ev = event_lookup.get((rid, eid), {})
        d_list = event_dates.get((rid, eid), [])

        hijri = next((d for d in d_list if d.get("calendar") == "hijri" and _to_int(d.get("year")) is not None), None)
        rumi = next((d for d in d_list if d.get("calendar") == "rumi" and _to_int(d.get("year")) is not None), None)
        primary_date = hijri or rumi or next((d for d in d_list if _to_int(d.get("year")) is not None), None)

        cites = ev_by_item.get((rid, "payment", pid), [])
        page_ids: list[str] = []
        agreements: list[float] = []
        review_flags: list[bool] = []
        quotes: list[str] = []
        for cite in cites:
            quotes.append(cite["quote"])
            pinfo = seg_page_info.get(cite["segment_id"])
            if pinfo:
                label = f"{pinfo['register_id']}:{pinfo['page_id']}" if pinfo.get("register_id") else str(pinfo["page_id"])
                if label not in page_ids:
                    page_ids.append(label)
                if pinfo["agreement_Ai"] is not None:
                    agreements.append(pinfo["agreement_Ai"])
                if pinfo["review_flag"] is not None:
                    review_flags.append(pinfo["review_flag"])

        amount_dec = _to_decimal(pay.get("amount"))
        panel_rows.append({
            "record_id": rid,
            "name_raw": rec.get("name_raw", ""),
            "event_id": eid,
            "event_type": ev.get("event_type", ""),
            "payment_id": pid,
            "component": pay.get("component", ""),
            "amount": float(amount_dec) if amount_dec is not None else None,
            "amount_raw": pay.get("amount_raw", ""),
            "currency_raw": pay.get("currency_raw", ""),
            "period_raw": pay.get("period_raw", ""),
            "amount_role": pay.get("amount_role", ""),
            "certainty": pay.get("certainty", ""),
            "hijri_year": _to_int(hijri["year"]) if hijri else None,
            "hijri_month": _to_int(hijri["month"]) if hijri else None,
            "hijri_day": _to_int(hijri["day"]) if hijri else None,
            "rumi_year": _to_int(rumi["year"]) if rumi else None,
            "rumi_month": _to_int(rumi["month"]) if rumi else None,
            "rumi_day": _to_int(rumi["day"]) if rumi else None,
            "calendar_primary": primary_date.get("calendar") if primary_date else None,
            "year_primary": _to_int(primary_date["year"]) if primary_date else None,
            "page_ids": ";".join(page_ids),
            "min_agreement_Ai": round(min(agreements), 4) if agreements else None,
            "any_review_flag": any(review_flags) if review_flags else None,
            "evidence_quotes": " | ".join(quotes),
        })

    # Build flat officials_summary rows
    facts_by_rec = Counter(f["record_id"] for f in facts)
    events_by_rec = Counter(e["record_id"] for e in events)
    dates_by_rec: dict[str, list[dict[str, str]]] = defaultdict(list)
    for d in dates:
        dates_by_rec[d["record_id"]].append(d)
    pays_by_rec: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in panel_rows:
        pays_by_rec[p["record_id"]].append(p)
    rpages_by_rec: dict[str, list[dict[str, str]]] = defaultdict(list)
    for rp in record_pages:
        rpages_by_rec[rp["record_id"]].append(rp)

    officials_rows: list[dict[str, Any]] = []
    for rec in records:
        rid = rec["record_id"]
        seg_ids = json.loads(rec["segment_ids_json"]) if rec.get("segment_ids_json") else []
        rps = rpages_by_rec.get(rid, [])
        p_ids = [f"{rp['register_id']}:{rp['page_id']}" for rp in rps]
        p_ais = [val for rp in rps if (val := _to_float(rp.get("agreement_Ai"))) is not None]
        p_flags = [val for rp in rps if (val := _to_bool(rp.get("review_flag"))) is not None]

        r_dates = dates_by_rec.get(rid, [])
        h_years = sorted(y for d in r_dates if d.get("calendar") == "hijri" and (y := _to_int(d.get("year"))) is not None)
        r_years = sorted(y for d in r_dates if d.get("calendar") == "rumi" and (y := _to_int(d.get("year"))) is not None)

        r_pays = pays_by_rec.get(rid, [])
        sal_kurus_levels = [
            p for p in r_pays
            if p["component"] == "salary" and p["amount_role"] == "level"
            and p["amount"] is not None and p["currency_raw"].lower() in ("kuruş", "kurus", "guruş", "gurus")
        ]
        sal_kurus_levels.sort(key=lambda p: (p["year_primary"] if p["year_primary"] is not None else 999999, p["payment_id"]))
        currencies = sorted({p["currency_raw"] for p in r_pays if p["currency_raw"]})

        officials_rows.append({
            "record_id": rid,
            "source_id": rec["source_id"],
            "name_raw": rec["name_raw"],
            "boundary_status": rec["boundary_status"],
            "n_segments": len(seg_ids),
            "n_pages": len(rps),
            "page_ids": ";".join(p_ids),
            "min_agreement_Ai": round(min(p_ais), 4) if p_ais else None,
            "any_review_flag": any(p_flags) if p_flags else None,
            "n_facts": facts_by_rec.get(rid, 0),
            "n_events": events_by_rec.get(rid, 0),
            "n_dates": len(r_dates),
            "n_payments": len(r_pays),
            "direct_salary_levels": sum(1 for p in r_pays if p["component"] == "salary" and p["amount_role"] == "level" and p["certainty"] == "direct"),
            "inferred_salary_levels": sum(1 for p in r_pays if p["component"] == "salary" and p["amount_role"] == "level" and p["certainty"] != "direct"),
            "first_hijri_year": h_years[0] if h_years else None,
            "last_hijri_year": h_years[-1] if h_years else None,
            "first_rumi_year": r_years[0] if r_years else None,
            "last_rumi_year": r_years[-1] if r_years else None,
            "first_salary_kurus": sal_kurus_levels[0]["amount"] if sal_kurus_levels else None,
            "last_salary_kurus": sal_kurus_levels[-1]["amount"] if sal_kurus_levels else None,
            "max_salary_kurus": max(p["amount"] for p in sal_kurus_levels) if sal_kurus_levels else None,
            "currencies_observed": ";".join(currencies),
        })

    # Payment statistics strictly grouped by (currency_raw, amount_role, certainty)
    grouped_amounts: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for p in panel_rows:
        if p["amount"] is not None:
            grouped_amounts[(p["currency_raw"], p["amount_role"], p["certainty"])].append(float(p["amount"]))
    payment_stats = []
    for (curr, role, cert), vals in sorted(grouped_amounts.items()):
        entry = {"currency_raw": curr, "amount_role": role, "certainty": cert}
        entry.update(_numeric_summary(vals))
        payment_stats.append(entry)

    page_diagnostics: dict[str, Any] | None = None
    if pages:
        ais = [val for p in pages if (val := _to_float(p.get("agreement_Ai"))) is not None]
        flagged = sum(1 for p in pages if _to_bool(p.get("review_flag")) is True)
        page_diagnostics = {
            "n_pages": len(pages),
            "n_registers": len({p["register_id"] for p in pages}),
            "flagged_pages": flagged,
            "review_rate": round(flagged / len(pages), 4) if pages else 0.0,
            "agreement_Ai_n": len(ais),
            "agreement_Ai_min": round(min(ais), 4) if ais else None,
            "agreement_Ai_median": round(statistics.median(ais), 4) if ais else None,
            "agreement_Ai_max": round(max(ais), 4) if ais else None,
            "note": "agreement_Ai is a page-level unsupervised HTR agreement signal, not field-level extraction accuracy.",
        }

    summary: dict[str, Any] = {
        "counts": {
            "records": len(records),
            "facts": len(facts),
            "events": len(events),
            "dates": len(dates),
            "payments": len(payments),
            "evidence_citations": len(evidence),
            "source_segments": len(segments),
            "excluded_segments": len(excluded),
            **({"pages": len(pages)} if pages else {}),
        },
        "coverage_breakdown": dict(Counter(c["status"] for c in coverage)),
        "event_type_counts": dict(Counter(e["event_type"] for e in events).most_common()),
        "fact_category_counts": dict(Counter(f["category"] for f in facts).most_common()),
        "certainty_counts": {
            "facts": dict(Counter(f["certainty"] for f in facts)),
            "events": dict(Counter(e["certainty"] for e in events)),
            "dates": dict(Counter(d["certainty"] for d in dates)),
            "payments": dict(Counter(p["certainty"] for p in payments)),
        },
        "payment_statistics_by_group": payment_stats,
        "missingness": {
            "payments_missing_amount": sum(1 for p in payments if _to_decimal(p.get("amount")) is None),
            "payments_missing_currency": sum(1 for p in payments if not (p.get("currency_raw") or "").strip()),
            "payments_missing_period": sum(1 for p in payments if not (p.get("period_raw") or "").strip()),
            "dates_missing_year": sum(1 for d in dates if _to_int(d.get("year")) is None),
            "dates_missing_month": sum(1 for d in dates if _to_int(d.get("month")) is None),
            "dates_missing_day": sum(1 for d in dates if _to_int(d.get("day")) is None),
        },
        "page_diagnostics": page_diagnostics,
    }

    target = new_directory(out)
    _write_csv(
        target / "officials_summary.csv",
        [
            "record_id", "source_id", "name_raw", "boundary_status", "n_segments", "n_pages",
            "page_ids", "min_agreement_Ai", "any_review_flag", "n_facts", "n_events", "n_dates",
            "n_payments", "direct_salary_levels", "inferred_salary_levels", "first_hijri_year",
            "last_hijri_year", "first_rumi_year", "last_rumi_year", "first_salary_kurus",
            "last_salary_kurus", "max_salary_kurus", "currencies_observed",
        ],
        officials_rows,
    )
    _write_csv(
        target / "career_payments_panel.csv",
        [
            "record_id", "name_raw", "event_id", "event_type", "payment_id", "component",
            "amount", "amount_raw", "currency_raw", "period_raw", "amount_role", "certainty",
            "hijri_year", "hijri_month", "hijri_day", "rumi_year", "rumi_month", "rumi_day",
            "calendar_primary", "year_primary", "page_ids", "min_agreement_Ai",
            "any_review_flag", "evidence_quotes",
        ],
        panel_rows,
    )
    _svg_salary_figure(panel_rows, target / "fig_eda_salaries.svg")
    _svg_diagnostics_figure(summary, target / "fig_eda_diagnostics.svg")
    write_json(target / "eda_summary.json", summary)
    (target / "eda_summary.md").write_text(_markdown_report(summary), encoding="utf-8")

    return {
        "output": str(target),
        "files": {
            "officials_summary_csv": str(target / "officials_summary.csv"),
            "career_payments_panel_csv": str(target / "career_payments_panel.csv"),
            "eda_summary_json": str(target / "eda_summary.json"),
            "eda_summary_md": str(target / "eda_summary.md"),
            "fig_eda_salaries_svg": str(target / "fig_eda_salaries.svg"),
            "fig_eda_diagnostics_svg": str(target / "fig_eda_diagnostics.svg"),
        },
        "counts": summary["counts"],
        "payment_groups": len(payment_stats),
        "page_diagnostics": page_diagnostics,
    }
