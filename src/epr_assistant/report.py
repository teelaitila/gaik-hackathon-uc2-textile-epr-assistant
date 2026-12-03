"""Write the outputs: JSON records, flat CSV, review queue, declaration summaries, HTML report."""
from __future__ import annotations

import csv
import html
import json
from pathlib import Path

from .fees import _round

FIELDS = ["epr_scope", "customs_code", "fibre_composition", "weight_per_item_g"]


def _scope_text(record: dict) -> str:
    scope = record["epr_scope"]["value"]
    if scope is None:
        return "undecided"
    if scope["FI"] and scope["EE"]:
        return f"in scope ({scope['category']})"
    if scope["FI"] or scope["EE"]:
        return f"in scope {'FI' if scope['FI'] else 'EE'} only ({scope['category']})"
    return "out of scope"


def _main_source(field: dict) -> str:
    refs = [s["ref"] for s in field.get("sources", []) if s.get("value") is not None and s.get("role") != "upper bound only"]
    return "; ".join(dict.fromkeys(refs))


def write_json(records: list[dict], path: Path) -> None:
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(records: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([
            "sku", "product_name", "epr_scope", "scope_confidence", "fee_category", "customs_code", "customs_confidence", "customs_sources",
            "fibre_composition", "fibre_confidence", "fibre_sources", "weight_per_item_g", "weight_confidence", "weight_sources",
            "durability", "fee_FI_per_item_eur", "fee_FI_total_eur", "fee_FI_status", "fee_EE_per_item_eur", "fee_EE_total_eur", "fee_EE_status",
            "packaging_fee_FI_eur", "packaging_fee_EE_eur", "needs_review", "review_flags", "data_quality_issues",
        ])
        for r in records:
            scope = r["epr_scope"]["value"] or {}
            w.writerow([
                r["sku"], r["product_name"], _scope_text(r), r["epr_scope"]["confidence"], scope.get("category") or "",
                r["customs_code"]["value"] or "", r["customs_code"]["confidence"], _main_source(r["customs_code"]),
                r["fibre_composition"].get("display") or "", r["fibre_composition"]["confidence"], _main_source(r["fibre_composition"]),
                r["weight_per_item_g"]["value"] if r["weight_per_item_g"]["value"] is not None else "", r["weight_per_item_g"]["confidence"], _main_source(r["weight_per_item_g"]),
                r["durability"]["value"],
                r["fees"]["FI"].get("fee_per_item_eur", ""), r["fees"]["FI"].get("total_eur", ""), r["fees"]["FI"]["status"],
                r["fees"]["EE"].get("fee_per_item_eur", ""), r["fees"]["EE"].get("total_eur", ""), r["fees"]["EE"]["status"],
                r["packaging"]["FI"]["total_eur"], r["packaging"]["EE"]["total_eur"],
                "yes" if r["needs_review"] else "no",
                " | ".join(f"{f['field']}: {f['reason']}" for f in r["review_flags"]),
                " | ".join(f"{i['field']}: {i['issue']}" for i in r["data_quality_issues"]),
            ])


def write_review_queue(records: list[dict], path: Path) -> None:
    """One row per open question. A reviewer answers by adding rows to review/review_decisions.csv."""
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sku", "product_name", "field", "proposed_value", "confidence", "question", "evidence"])
        for r in records:
            for flag in r["review_flags"]:
                field = r.get(flag["field"], {})
                proposed = field.get("display") or field.get("value") if isinstance(field, dict) else ""
                evidence = "; ".join(f"{s['source']}={s.get('raw')!s}" for s in field.get("sources", [])) if isinstance(field, dict) else ""
                w.writerow([r["sku"], r["product_name"], flag["field"], proposed if not isinstance(proposed, dict) else json.dumps(proposed), field.get("confidence", "") if isinstance(field, dict) else "", flag["reason"], evidence])


def declaration_summary(records: list[dict], country: str, rules: dict) -> str:
    """Short declaration summary per country, built from the records (no LLM, every number traceable)."""
    cr = rules[country]
    counted = [r for r in records if r["fees"][country]["status"] in ("estimated", "provisional")]
    blocked = [r for r in records if r["fees"][country]["status"] == "blocked"]
    out_scope = [r for r in records if r["fees"][country]["status"] == "out_of_scope"]
    lines = [
        f"# EPR declaration summary – {cr['country']} ({country}), sales year 2027",
        "",
        f"Producer: Nordvik Living Oy (fictional). Rules: {cr['status']}. Valid from {cr['valid_from']}.",
        "This is a draft for human approval, not a filed declaration.",
        "",
        "## Totals by fee category",
        "",
        "| Category | Products | Units | Weight (kg) | Fee (EUR) |",
        "|---|---:|---:|---:|---:|",
    ]
    grand_kg = grand_fee = 0.0
    for category in cr["base_fee_eur_per_kg"]:
        rows = [r for r in counted if r["fees"][country]["category"] == category]
        kg = sum(r["fees"][country]["total_weight_kg"] for r in rows)
        fee = sum(r["fees"][country]["total_eur"] for r in rows)
        grand_kg, grand_fee = grand_kg + kg, grand_fee + fee
        lines.append(f"| {category} | {len(rows)} | {sum(r['fees'][country]['units'] for r in rows)} | {kg:,.2f} | {fee:,.2f} |")
    lines.append(f"| **Total** | **{len(counted)}** | **{sum(r['fees'][country]['units'] for r in counted)}** | **{grand_kg:,.2f}** | **{_round(grand_fee, 2):,.2f}** |")
    provisional = [r for r in counted if r["fees"][country]["status"] == "provisional"]
    provisional_eur = sum(r["fees"][country]["total_eur"] for r in provisional)
    packaging = _round(sum(r["packaging"][country]["total_eur"] for r in records), 2)
    lines += [
        "",
        f"- Of the total, {_round(provisional_eur, 2):,.2f} EUR ({len(provisional)} products) is provisional: it rests on a low-confidence value that is waiting for human review.",
        f"- Optional extension, packaging fees by material for all products: {packaging:,.2f} EUR.",
        "",
        "## Not included in the total",
        "",
    ]
    for r in blocked:
        lines.append(f"- {r['sku']} {r['product_name']}: fee not calculated ({r['fees'][country]['reason']}); {r['fees'][country].get('units', 0)} units sold.")
    for r in out_scope:
        lines.append(f"- {r['sku']} {r['product_name']}: out of scope. {r['epr_scope'].get('basis', '')}")
    lines += ["", "## Open review items", ""]
    open_items = [r for r in records if r["needs_review"]]
    for r in open_items:
        for flag in r["review_flags"]:
            lines.append(f"- {r['sku']} · {flag['field']}: {flag['reason']}")
    if not open_items:
        lines.append("- none")
    lines += [
        "",
        "## Sources",
        "",
        "Each value is traceable in `output/products.json`: ERP export, webshop catalogue, supplier spec sheet (file and page, with the quoted line), care-label photo, CN reference and the fee rules file `epr_fee_rules_FI_EE.json`.",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- HTML review report

_CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#1d1f1e;--muted:#667069;--line:#dedcd3;--high:#1f7a4d;--medium:#9a6a00;--low:#b3261e;--accent:#23443a}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;background:var(--bg);color:var(--ink)}
header{background:var(--accent);color:#fff;padding:22px 28px}header h1{margin:0 0 4px;font-size:21px}header p{margin:0;opacity:.85}
main{padding:20px 28px;max-width:1280px;margin:0 auto}
.kpis{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:18px}.kpi{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;min-width:150px}
.kpi b{display:block;font-size:20px}.kpi span{color:var(--muted);font-size:12px}
.filters{margin:0 0 10px}.filters button{border:1px solid var(--line);background:var(--card);border-radius:16px;padding:5px 12px;margin-right:6px;cursor:pointer}
.filters button.on{background:var(--accent);color:#fff;border-color:var(--accent)}
details{background:var(--card);border:1px solid var(--line);border-radius:8px;margin-bottom:6px}
details.review{border-left:4px solid var(--low)}
summary{display:grid;grid-template-columns:78px 1.6fr 1fr 1.5fr 80px 90px 90px;gap:10px;padding:9px 12px;cursor:pointer;align-items:center;list-style:none}
summary::-webkit-details-marker{display:none}.head{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);padding:4px 13px;display:grid;grid-template-columns:78px 1.6fr 1fr 1.5fr 80px 90px 90px;gap:10px}
.num{text-align:right;font-variant-numeric:tabular-nums}.sku{font-weight:600}
.chip{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px;vertical-align:middle}.high{background:var(--high)}.medium{background:var(--medium)}.low{background:var(--low)}
.body{padding:4px 14px 14px;border-top:1px solid var(--line)}.flag{background:#fdecea;border-radius:6px;padding:6px 10px;margin:6px 0;color:#7a1b15}
.issue{background:#fff6e0;border-radius:6px;padding:6px 10px;margin:6px 0;color:#6b4a00}
table{border-collapse:collapse;width:100%;margin:6px 0 12px}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--line);vertical-align:top;font-size:13px}
th{font-size:11px;text-transform:uppercase;color:var(--muted)}h3{margin:14px 0 2px;font-size:13px}.muted{color:var(--muted)}code{background:#eeece4;padding:1px 4px;border-radius:3px}
"""


def _e(value) -> str:
    return html.escape("" if value is None else str(value))


def _chip(level: str) -> str:
    return f'<span class="chip {level}" title="{level} confidence"></span>'


def _field_block(title: str, field: dict, shown) -> str:
    rows = "".join(
        f"<tr><td>{_e(s['source'])}</td><td>{_e(s['ref'])}</td><td>{_e(s.get('raw'))}</td><td>{_e(s.get('value'))}</td>"
        f"<td>{_e(s.get('trace_verdict') or s.get('role') or s.get('legibility') or '')}</td></tr>"
        for s in field.get("sources", [])
    )
    notes = "".join(f'<div class="muted">· {_e(n)}</div>' for n in field.get("notes", []))
    basis = f'<div class="muted">· {_e(field["basis"])}</div>' if field.get("basis") else ""
    table = f"<table><tr><th>Source</th><th>Reference</th><th>As written</th><th>Normalised</th><th>Check</th></tr>{rows}</table>" if rows else ""
    return f"<h3>{_chip(field['confidence'])}{_e(title)}: {_e(shown)} <span class='muted'>({field['confidence']} confidence)</span></h3>{basis}{notes}{table}"


def _fee_block(record: dict) -> str:
    rows = ""
    for country in ("FI", "EE"):
        f = record["fees"][country]
        if f["status"] in ("estimated", "provisional"):
            calc = (f"{f['weight_kg']} kg × {f['base_fee_eur_per_kg']} €/kg ({f['category']}) × {f['material_factor']} "
                    f"({f['material_rule'] or 'no material rule'}) × {f['durability_factor']} ({f['durability']} durability)"
                    + (f" + {f['admin_fee_eur']} admin" if f["admin_fee_eur"] else "") + (" → minimum applied" if f["minimum_applied"] else ""))
            rows += f"<tr><td>{country}</td><td>{f['status']}</td><td>{_e(calc)}</td><td class='num'>{f['fee_per_item_eur']:.4f}</td><td class='num'>{f['units']}</td><td class='num'>{f['total_eur']:.2f}</td></tr>"
        else:
            rows += f"<tr><td>{country}</td><td>{f['status']}</td><td>{_e(f.get('reason', ''))}</td><td></td><td class='num'>{f.get('units', '')}</td><td></td></tr>"
    return f"<h3>Fee estimate</h3><table><tr><th>Country</th><th>Status</th><th>Calculation</th><th>€/item</th><th>Units</th><th>Total €</th></tr>{rows}</table>"


def write_html(records: list[dict], path: Path, meta: dict) -> None:
    def total(country: str) -> float:
        return _round(sum(r["fees"][country].get("total_eur", 0) for r in records), 2)

    review = [r for r in records if r["needs_review"]]
    kpis = [
        (len(records), "products processed"),
        (sum(1 for r in records if r["epr_scope"]["value"] and (r["epr_scope"]["value"]["FI"] or r["epr_scope"]["value"]["EE"])), "in EPR scope"),
        (len(review), "need human review"),
        (sum(len(r["data_quality_issues"]) for r in records), "data issues auto-resolved"),
        (f"{total('FI'):,.2f} €", "FI fee estimate"),
        (f"{total('EE'):,.2f} €", "EE fee estimate"),
    ]
    items = []
    for r in records:
        w = r["weight_per_item_g"]
        fee = lambda c: f"{r['fees'][c]['total_eur']:,.2f}" if "total_eur" in r["fees"][c] else "—"
        summary = (
            f"<summary><span class='sku'>{_e(r['sku'])}</span><span>{_e(r['product_name'])}</span>"
            f"<span>{_chip(r['epr_scope']['confidence'])}{_e(_scope_text(r))}</span>"
            f"<span>{_chip(r['fibre_composition']['confidence'])}{_e(r['fibre_composition'].get('display') or 'missing')}</span>"
            f"<span class='num'>{_chip(w['confidence'])}{_e(f'{w['value']:g} g' if w['value'] is not None else 'missing')}</span>"
            f"<span class='num'>{fee('FI')}</span><span class='num'>{fee('EE')}</span></summary>"
        )
        flags = "".join(f"<div class='flag'><b>Review · {_e(f['field'])}:</b> {_e(f['reason'])}</div>" for f in r["review_flags"])
        issues = "".join(f"<div class='issue'><b>Auto-resolved · {_e(i['field'])}:</b> {_e(i['issue'])}</div>" for i in r["data_quality_issues"])
        body = (
            flags + issues
            + _field_block("EPR scope", r["epr_scope"], _scope_text(r))
            + _field_block("Customs code", r["customs_code"], r["customs_code"]["value"] or "missing")
            + _field_block("Fibre composition", r["fibre_composition"], r["fibre_composition"].get("display") or "missing")
            + _field_block("Weight per sold unit", w, f"{w['value']:g} g" if w["value"] is not None else "missing")
            + f"<h3>Durability: {_e(r['durability']['value'])}</h3><div class='muted'>· {_e(r['durability']['reason'])}</div>"
            + _fee_block(r)
        )
        items.append(f"<details class='{'review' if r['needs_review'] else 'ok'}'>{summary}<div class='body'>{body}</div></details>")
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Textile EPR compliance assistant – review report</title><style>{_CSS}</style>
<header><h1>Textile EPR compliance assistant</h1><p>Nordvik Living Oy (fictional) · sales year 2027 · fictional FI / EE fee rules · {_e(meta.get('model'))} via GAIK toolkit {_e(meta.get('gaik_version'))}</p></header>
<main><div class="kpis">{''.join(f'<div class="kpi"><b>{v}</b><span>{_e(l)}</span></div>' for v, l in kpis)}</div>
<div class="filters"><button class="on" data-f="all">All</button><button data-f="review">Needs review</button><button data-f="ok">No open questions</button>
<span class="muted">Dots: <span class="chip high"></span>high <span class="chip medium"></span>medium <span class="chip low"></span>low confidence. Click a row for sources.</span></div>
<div class="head"><span>SKU</span><span>Product</span><span>EPR scope</span><span>Fibre composition</span><span class="num">Weight</span><span class="num">FI fee €</span><span class="num">EE fee €</span></div>
{''.join(items)}</main>
<script>document.querySelectorAll('.filters button').forEach(b=>b.onclick=()=>{{document.querySelectorAll('.filters button').forEach(x=>x.classList.remove('on'));b.classList.add('on');
document.querySelectorAll('details').forEach(d=>d.style.display=(b.dataset.f==='all'||d.classList.contains(b.dataset.f))?'':'none')}})</script></html>"""
    path.write_text(page, encoding="utf-8")
