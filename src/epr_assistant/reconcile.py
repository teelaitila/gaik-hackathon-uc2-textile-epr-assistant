"""Combine ERP, webshop, spec-sheet and care-label evidence into one record per product.

Every resolved value carries its candidate sources, a confidence level and, where the
sources disagree or are missing, a review flag for a human.

Confidence is derived from evidence, never from a model's self-reported score:
- high:   two or more independent sources agree (after unit / language normalisation)
- medium: one source only, or a conflict resolved by a documented rule
- low:    unresolved conflict, estimate, or missing -> always raises a review flag
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from . import config
from .fees import item_fee, packaging_fee, total_fee
from .normalize import (
    Composition,
    cn_digits,
    durability_class,
    format_cn,
    format_composition,
    parse_composition,
    parse_erp_weight,
    parse_packaging,
    parse_weight_text,
)

WEIGHT_TOLERANCE = 0.02  # sources within 2 % are treated as agreeing
RANK = {"low": 0, "medium": 1, "high": 2}


def weakest(*levels: str) -> str:
    return min(levels, key=RANK.__getitem__)


# ---------------------------------------------------------------- inputs


def load_erp(path: Path = config.ERP_CSV) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {row["sku"]: row for row in csv.DictReader(fh, delimiter=";")}


def load_webshop(path: Path = config.WEBSHOP_JSON) -> dict[str, dict]:
    return {p["id"]: p for p in json.loads(path.read_text(encoding="utf-8"))}


def load_cn_reference(path: Path = config.CN_CSV) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {
            cn_digits(row["cn_code"]): {"description": row["description"], "in_scope": row["epr_textile_scope"].strip() == "in scope"}
            for row in csv.DictReader(fh)
        }


def load_rules(path: Path = config.RULES_JSON) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_review_decisions(path: Path) -> dict[tuple[str, str], dict]:
    """Human decisions from the review step: (sku, field) -> row. Missing file = no decisions."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {(r["sku"], r["field"]): r for r in csv.DictReader(fh) if r.get("sku") and r.get("value")}


# ---------------------------------------------------------------- helpers


def _spec_source(spec: dict, field: str, value) -> dict:
    """Source entry for a spec-sheet field, with the SourceTracing verdict and quote."""
    trace = next((t for t in spec["trace"].get("sources", []) if t["field"] == field), {})
    return {
        "source": "supplier_spec",
        "ref": f"{spec['file']} p.{spec['page']}",
        "raw": spec["record"].get(field),
        "value": value,
        "quote": trace.get("quote"),
        "trace_verdict": trace.get("verdict", "unchecked"),
    }


def _source(name: str, ref: str, raw, value, **extra) -> dict:
    return {"source": name, "ref": ref, "raw": raw, "value": value, **extra}


def _human(decision: dict) -> dict:
    return _source("human_review", f"review_decisions.csv ({decision.get('reviewer') or 'reviewer'})", decision["value"], decision["value"], note=decision.get("note"))


# ---------------------------------------------------------------- customs code and scope


def resolve_customs(erp: dict, web: dict, spec: dict | None, cn_ref: dict, decision: dict | None) -> dict:
    sources, notes, flags = [], [], []
    title = (web.get("title") or erp["product_name"]).lower()
    by_name = [code for code, ref in cn_ref.items() if ref["description"].lower() in title]

    def expand(digits: str | None, origin: str) -> str | None:
        if digits and len(digits) < 8:
            matches = [c for c in cn_ref if c.startswith(digits)]
            if len(matches) == 1:
                notes.append(f"{origin} gives the short code {digits}; completed to {format_cn(matches[0])} from the CN reference")
                return matches[0]
            notes.append(f"{origin} gives an incomplete code {digits}")
        return digits

    erp_code = expand(cn_digits(erp.get("customs_code")), "ERP")
    if erp_code:
        sources.append(_source("erp", "erp_product_export_2027.csv", erp.get("customs_code"), format_cn(erp_code)))
    spec_code = None
    if spec:
        spec_code = expand(cn_digits(spec["record"].get("customs_code_text")), "Spec sheet")
        if spec_code:
            sources.append(_spec_source(spec, "customs_code_text", format_cn(spec_code)))
    for code in by_name:
        sources.append(_source("cn_reference_name_match", "cn_code_reference.csv", cn_ref[code]["description"], format_cn(code)))

    if decision:
        sources.append(_human(decision))
        return {"value": format_cn(cn_digits(decision["value"])), "confidence": "high", "sources": sources, "notes": notes + ["set by human review"], "flags": []}

    codes = [c for c in (erp_code, spec_code) if c]
    distinct = sorted(set(codes))
    if not distinct:
        if len(by_name) == 1:
            value, confidence = by_name[0], "low"
            flags.append("customs code missing in ERP and spec sheet; proposed from the CN reference by product name")
        else:
            return {"value": None, "confidence": "low", "sources": sources, "notes": notes, "flags": ["customs code missing in all sources"]}
    elif len(distinct) == 1:
        value = distinct[0]
        confidence = "high" if len(codes) == 2 or value in by_name else "medium"
    else:
        named = [c for c in distinct if c in by_name]
        if len(named) == 1:
            value, confidence = named[0], "medium"
            flags.append(f"customs code conflict: ERP {format_cn(erp_code)} vs spec sheet {format_cn(spec_code)}; chose {format_cn(value)} because the CN reference describes it as '{cn_ref[value]['description']}'")
        else:
            value, confidence = spec_code, "low"
            flags.append(f"customs code conflict: ERP {format_cn(erp_code)} vs spec sheet {format_cn(spec_code)}; spec sheet used provisionally")
    if value not in cn_ref:
        flags.append(f"customs code {format_cn(value)} is not in the CN reference table")
        confidence = "low"
    return {"value": format_cn(value), "confidence": confidence, "sources": sources, "notes": notes, "flags": flags, "_alternatives": distinct}


def category_for(code: str | None) -> str | None:
    """Fee category from the CN chapter: 61/62/6505 clothing, 64 footwear, 63/9404 home textile."""
    if not code:
        return None
    if code.startswith(("61", "62", "6505")):
        return "clothing"
    if code.startswith("64"):
        return "footwear"
    if code.startswith(("63", "9404")):
        return "home_textile"
    return None


def scope_for(code: str | None, cn_ref: dict, rules: dict) -> dict | None:
    """In / out of scope per country. The CN reference decides; mattresses follow each country's rule."""
    if not code:
        return None
    if code in cn_ref:
        in_scope, basis = cn_ref[code]["in_scope"], f"CN reference: {format_cn(code)} '{cn_ref[code]['description']}'"
    else:
        in_scope = category_for(code) is not None
        basis = f"CN chapter rule for {format_cn(code)} (code not in reference table)"
    out = {"category": category_for(code) if in_scope else None, "basis": basis}
    for country in ("FI", "EE"):
        mattress_excluded = code.startswith("9404") and not rules[country].get("mattress_included", True)
        out[country] = in_scope and not mattress_excluded
        if mattress_excluded:
            out["basis"] += f"; mattresses are not included in the {country} scheme"
    return out


def resolve_scope(customs: dict, cn_ref: dict, rules: dict) -> dict:
    code = cn_digits(customs["value"])
    scope = scope_for(code, cn_ref, rules)
    if scope is None:
        return {"value": None, "confidence": "low", "notes": [], "flags": ["EPR scope cannot be decided without a customs code"]}
    confidence, notes = customs["confidence"], []
    alternatives = [scope_for(c, cn_ref, rules) for c in customs.get("_alternatives", [])]
    if confidence == "low" and alternatives and all((a["FI"], a["EE"], a["category"]) == (scope["FI"], scope["EE"], scope["category"]) for a in alternatives):
        confidence = "medium"
        notes.append("all candidate customs codes lead to the same scope and fee category")
    return {"value": {k: scope[k] for k in ("FI", "EE", "category")}, "confidence": confidence, "basis": scope["basis"], "notes": notes, "flags": []}


# ---------------------------------------------------------------- weight


def resolve_weight(erp: dict, web: dict, spec: dict | None, decision: dict | None) -> dict:
    """Net weight in grams of one sold unit (a pack or a pair counts as one unit)."""
    sources, notes, flags, issues = [], [], [], []
    pack = int(erp.get("units_per_sales_pack") or 1)
    bound = (web.get("attributes") or {}).get("shipping_weight_g")

    erp_w = parse_erp_weight(erp.get("net_weight"), erp.get("weight_unit"))
    erp_g = None
    if erp_w.grams is not None:
        erp_g = round(erp_w.grams * pack, 1)
        issues += erp_w.notes
        if pack > 1:
            notes.append(f"ERP weight {erp_w.grams:g} g is per piece; sold unit is a pack of {pack} = {erp_g:g} g")
        sources.append(_source("erp", "erp_product_export_2027.csv", erp_w.raw, erp_g))

    spec_g, spec_estimate, per_shoe = None, False, None
    if spec:
        spec_w = parse_weight_text(spec["record"].get("net_weight_text"))
        if spec_w.grams is not None:
            spec_g = spec_w.grams
            if spec_w.basis == "shoe":
                per_shoe, spec_g = spec_w.grams, spec_w.grams * 2
                notes.append(f"spec sheet gives {per_shoe:g} g per shoe; a sold pair = {spec_g:g} g")
            elif spec_w.basis == "per_m2":
                spec_estimate = True
            elif spec_w.basis == "pack" and spec_w.pack_count != pack:
                notes.append(f"spec sheet pack size {spec_w.pack_count} differs from ERP units_per_sales_pack {pack}")
            notes += spec_w.notes
            sources.append(_spec_source(spec, "net_weight_text", spec_g))
    if bound:
        sources.append(_source("webshop_shipping_weight", "webshop_catalog_export.json", f"{bound} g incl. packaging", bound, role="upper bound only"))

    if decision:
        sources.append(_human(decision))
        return {"value": float(decision["value"]), "confidence": "high", "sources": sources, "notes": notes + ["set by human review"], "flags": [], "issues": issues}

    def agree(a: float, b: float) -> bool:
        return abs(a - b) <= WEIGHT_TOLERANCE * max(a, b)

    def over_bound(g: float | None) -> bool:
        return bool(bound and g and g > bound)

    measured_spec = spec_g if spec_g is not None and not spec_estimate else None
    if erp_g is not None and measured_spec is not None:
        if agree(erp_g, measured_spec):
            value, confidence = measured_spec, "high"
        elif per_shoe is not None and agree(erp_g, per_shoe):
            value, confidence = measured_spec, "medium"
            flags.append(f"ERP weight {erp_g:g} g equals the supplier's per-shoe weight; a pair weighs {measured_spec:g} g. Confirm that fees are due per pair")
        elif over_bound(erp_g) and not over_bound(measured_spec):
            value, confidence = measured_spec, "medium"
            issues.append(f"ERP weight {erp_g:g} g exceeds the webshop shipping weight {bound} g (which includes packaging); spec sheet {measured_spec:g} g used")
        elif over_bound(measured_spec) and not over_bound(erp_g):
            value, confidence = erp_g, "medium"
            issues.append(f"spec weight {measured_spec:g} g exceeds the webshop shipping weight {bound} g; ERP {erp_g:g} g used")
        else:
            value, confidence = measured_spec, "low"
            flags.append(f"weight conflict: ERP {erp_g:g} g vs spec sheet {measured_spec:g} g; spec sheet used provisionally")
    elif measured_spec is not None or erp_g is not None:
        value, confidence = (measured_spec if measured_spec is not None else erp_g), "medium"
        if over_bound(value):
            confidence = "low"
            flags.append(f"weight {value:g} g exceeds the webshop shipping weight {bound} g")
    elif spec_estimate:
        value, confidence = spec_g, "low"
        flags.append("no measured item weight in any source; value is an estimate from areal weight x dimensions")
    else:
        value, confidence = None, "low"
        flags.append("weight missing in all sources; fee cannot be calculated")
    return {"value": value, "confidence": confidence, "sources": sources, "notes": notes, "flags": flags, "issues": issues}


# ---------------------------------------------------------------- fibre composition


def resolve_fibres(erp: dict, web: dict, spec: dict | None, label: dict | None, weight_g: float | None, decision: dict | None) -> dict:
    sources, notes, flags, issues = [], [], [], []
    candidates: list[tuple[str, Composition]] = []

    def add(name: str, comp: Composition | None, source: dict) -> None:
        if comp is None:
            source["value"] = None
            source["note"] = "no percentages; not comparable"
        else:
            source["value"] = format_composition(comp.fibres)
            candidates.append((name, comp))
        sources.append(source)

    if erp.get("material_text"):
        add("erp", parse_composition(erp["material_text"]), _source("erp", "erp_product_export_2027.csv", erp["material_text"], None))
    description = web.get("description") or ""
    material = re.search(r"Material:\s*(.+)$", description)
    web_raw = material.group(1).strip() if material else description
    if web_raw:
        add("webshop", parse_composition(web_raw) if material else None, _source("webshop", "webshop_catalog_export.json", web_raw, None))
    spec_comp = None
    if spec and spec["record"].get("fibre_composition_en"):
        spec_comp = parse_composition(spec["record"]["fibre_composition_en"], weight_g)
        add("supplier_spec", spec_comp, _spec_source(spec, "fibre_composition_text", None))
    if label and label["record"].get("fibre_composition_en"):
        src = _source("care_label_photo", label["file"], label["record"].get("fibre_text"), None, legibility=label["record"].get("legibility"))
        add("care_label_photo", parse_composition(label["record"]["fibre_composition_en"]), src)

    if decision:
        comp = parse_composition(decision["value"])
        sources.append(_human(decision))
        return {"value": comp.fibres, "display": format_composition(comp.fibres), "confidence": "high", "sources": sources, "notes": ["set by human review"], "flags": [], "issues": []}
    if not candidates:
        return {"value": None, "display": None, "confidence": "low", "sources": sources, "notes": notes, "flags": ["fibre composition missing in all sources"], "issues": issues}

    if spec_comp is not None and spec_comp.multi_component:
        notes += spec_comp.notes
        flags.append("multi-component item (shell / lining / padding): confirm the item-level fibre composition used for fee modulation")
        return {"value": spec_comp.fibres, "display": format_composition(spec_comp.fibres), "confidence": "low", "sources": sources, "notes": notes, "flags": flags, "issues": issues}

    groups: dict[tuple, list[str]] = {}
    for name, comp in candidates:
        groups.setdefault(comp.key(), []).append(name)
    priority = ["supplier_spec", "care_label_photo", "webshop", "erp"]
    best_key = max(groups, key=lambda k: (len(groups[k]), -min(priority.index(n) for n in groups[k])))
    best = next(comp for _, comp in candidates if comp.key() == best_key)
    supporters = groups[best_key]
    dissent = {name: format_composition(comp.fibres) for name, comp in candidates if comp.key() != best_key}
    primary = {"supplier_spec", "care_label_photo"}

    if not dissent:
        confidence = "high" if len(supporters) >= 2 else "medium"
    elif primary <= set(supporters) and not (primary & set(dissent)):
        confidence = "high"
        issues.append("fibre composition differs in " + ", ".join(f"{n} ({v})" for n, v in dissent.items()) + "; spec sheet and care label agree on " + format_composition(best.fibres))
    elif len(supporters) >= 2:
        confidence = "medium"
        flags.append("fibre composition conflict: " + ", ".join(f"{n} says {v}" for n, v in dissent.items()) + f"; {' + '.join(supporters)} agree on {format_composition(best.fibres)}")
    else:
        confidence = "low"
        every = ", ".join(f"{n}: {format_composition(c.fibres)}" for n, c in candidates)
        flags.append(f"fibre composition conflict with no two sources agreeing ({every}); {supporters[0]} used provisionally")
    for src in sources:
        if src.get("value") is None and src["source"] in ("erp", "webshop") and src.get("raw"):
            notes.append(f"{src['source']} text '{src['raw']}' has no usable percentages")
    notes += best.notes
    if any("sum to" in n for n in best.notes):
        flags.append("fibre percentages do not sum to 100 %")
        confidence = "low"
    return {"value": best.fibres, "display": format_composition(best.fibres), "confidence": confidence, "sources": sources, "notes": notes, "flags": flags, "issues": issues}


# ---------------------------------------------------------------- raw ERP baseline

ERP_GROUP_CATEGORY = {"APPAREL": "clothing", "Vaatteet": "clothing", "Kengät": "footwear", "Kodintekstiilit": "home_textile"}


def erp_baseline(erp: dict, cn_ref: dict, rules: dict, units: dict[str, int]) -> dict:
    """The fee a retailer would get from the ERP export taken at face value.

    No unit fixes, no pack multiplication, no other sources, 'standard' durability.
    Used only to show what the reconciliation changes; it is not a fee estimate.
    """
    from .normalize import _UNIT_FACTOR, to_float

    code = cn_digits(erp.get("customs_code"))
    if code:
        scope = scope_for(code, cn_ref, rules)
    else:
        category = ERP_GROUP_CATEGORY.get(erp.get("product_group", ""))
        scope = {"FI": bool(category), "EE": bool(category), "category": category}
    weight_g = None
    unit = (erp.get("weight_unit") or "").strip().lower()
    if (erp.get("net_weight") or "").strip() and unit in _UNIT_FACTOR:
        weight_g = to_float(erp["net_weight"]) * _UNIT_FACTOR[unit]
    comp = parse_composition(erp.get("material_text"))
    out: dict[str, dict] = {}
    for country in ("FI", "EE"):
        if not scope[country]:
            out[country] = {"status": "out_of_scope", "total_eur": 0.0}
        elif weight_g is None or comp is None:
            missing = " and ".join(n for n, v in (("weight", weight_g), ("material", comp)) if v is None)
            out[country] = {"status": "blocked", "reason": f"ERP has no {missing}"}
        else:
            calc = item_fee(rules[country], scope["category"], weight_g, comp.fibres, "standard")
            out[country] = {"status": "calculated", "fee_per_item_eur": calc["fee_per_item_eur"], "total_eur": total_fee(calc["fee_per_item_eur"], units[country])}
    return out


# ---------------------------------------------------------------- product record


def build_record(erp: dict, web: dict, spec: dict | None, label: dict | None, cn_ref: dict, rules: dict, decisions: dict) -> dict:
    sku = erp["sku"]
    customs = resolve_customs(erp, web, spec, cn_ref, decisions.get((sku, "customs_code")))
    scope = resolve_scope(customs, cn_ref, rules)
    weight = resolve_weight(erp, web, spec, decisions.get((sku, "weight_per_item_g")))
    fibres = resolve_fibres(erp, web, spec, label, weight["value"], decisions.get((sku, "fibre_composition")))

    durability_text = spec["record"].get("durability_text") if spec else None
    durability, durability_reason = durability_class(durability_text)
    decision = decisions.get((sku, "durability"))
    if decision:
        durability, durability_reason = decision["value"], "set by human review"
    durability_field = {
        "value": durability,
        "confidence": "medium" if durability_text else "low",
        "reason": durability_reason,
        "sources": [_spec_source(spec, "durability_text", durability)] if durability_text else [],
    }

    fields = {"customs_code": customs, "epr_scope": scope, "weight_per_item_g": weight, "fibre_composition": fibres}
    review_flags = [{"field": name, "reason": reason} for name, f in fields.items() for reason in f.get("flags", [])]
    issues = [{"field": name, "issue": issue} for name, f in fields.items() for issue in f.get("issues", [])]
    if spec is None:
        review_flags.append({"field": "sources", "reason": "no supplier spec sheet found for this product"})
    if spec and spec["record"].get("country_of_origin") and spec["record"]["country_of_origin"] != erp.get("country_of_origin"):
        issues.append({"field": "country_of_origin", "issue": f"ERP {erp.get('country_of_origin')} vs spec sheet {spec['record']['country_of_origin']}"})

    units = {"FI": int(erp["units_sold_FI_2027"]), "EE": int(erp["units_sold_EE_2027"])}
    input_confidence = weakest(scope["confidence"], weight["confidence"], fibres["confidence"])
    fees: dict[str, dict] = {}
    for country in ("FI", "EE"):
        if scope["value"] is None:
            fees[country] = {"status": "blocked", "reason": "scope undecided"}
        elif not scope["value"][country]:
            fees[country] = {"status": "out_of_scope", "fee_per_item_eur": 0.0, "units": units[country], "total_eur": 0.0}
        elif weight["value"] is None or fibres["value"] is None:
            fees[country] = {"status": "blocked", "reason": "weight or fibre composition missing", "units": units[country]}
        else:
            calc = item_fee(rules[country], scope["value"]["category"], weight["value"], fibres["value"], durability)
            fees[country] = {
                "status": "provisional" if input_confidence == "low" else "estimated",
                **calc,
                "units": units[country],
                "total_weight_kg": round(weight["value"] / 1000 * units[country], 2),
                "total_eur": total_fee(calc["fee_per_item_eur"], units[country]),
                "confidence": input_confidence,
            }

    packaging_g = parse_packaging(spec["record"].get("packaging_text") if spec else None)
    packaging = {
        "per_item_g": packaging_g,
        "source": _spec_source(spec, "packaging_text", packaging_g) if packaging_g else None,
        **{c: packaging_fee(rules[c], packaging_g, units[c]) for c in ("FI", "EE")},
    }

    for f in fields.values():
        f.pop("flags", None), f.pop("issues", None), f.pop("_alternatives", None)
    return {
        "sku": sku,
        "product_name": web.get("title") or erp["product_name"],
        "erp_name": erp["product_name"],
        "supplier": f"{erp['supplier_id']} {erp['supplier_name']}",
        "evidence": {
            "spec": {"file": spec["file"], "page": spec["page"]} if spec else None,
            "label": label["file"] if label else None,
        },
        "units_sold_2027": units,
        **fields,
        "durability": durability_field,
        "fees": fees,
        "erp_baseline": erp_baseline(erp, cn_ref, rules, units),
        "packaging": packaging,
        "review_flags": review_flags,
        "data_quality_issues": issues,
        "needs_review": bool(review_flags),
    }


def reconcile_all(specs: list[dict], labels: list[dict], decisions_path: Path) -> list[dict]:
    erp, web = load_erp(), load_webshop()
    cn_ref, rules = load_cn_reference(), load_rules()
    decisions = load_review_decisions(decisions_path)
    spec_by_sku = {s["record"]["sku"]: s for s in specs}
    label_by_sku = {l["sku"]: l for l in labels}
    return [build_record(row, web.get(sku, {}), spec_by_sku.get(sku), label_by_sku.get(sku), cn_ref, rules, decisions) for sku, row in erp.items()]
