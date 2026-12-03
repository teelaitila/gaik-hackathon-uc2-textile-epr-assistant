"""EPR fee calculation. Pure functions over the rules JSON; no LLM, fully testable.

Rule order (from the rules file): 1) base fee per kg x weight, 2) FIRST matching
material rule in the order mixed_hard_to_recycle, synthetic_majority_blend,
mono_material, then elastane_blend, 3) durability factor, 4) per-item admin fee (EE),
5) minimum per item (FI). Per-item fee rounded to 4 decimals, totals to 2.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .normalize import SYNTHETIC_FIBRES

MATERIAL_RULE_ORDER = ["mixed_hard_to_recycle", "synthetic_majority_blend", "mono_material", "elastane_blend"]


def _round(value: float | Decimal, places: int) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _otherwise_mono(fibres: dict[str, float]) -> bool:
    """True when one fibre makes up >= 95 % of everything that is not elastane."""
    rest = {name: pct for name, pct in fibres.items() if name != "elastane"}
    return bool(rest) and max(rest.values()) >= 0.95 * sum(rest.values())


def material_rule(fibres: dict[str, float]) -> str | None:
    """Name of the first matching material rule, or None when no rule applies (factor 1.0)."""
    if not fibres:
        return None
    is_mono = max(fibres.values()) >= 95
    synthetic = sum(pct for name, pct in fibres.items() if name in SYNTHETIC_FIBRES)
    elastane = fibres.get("elastane", 0.0)
    matches = {
        "mixed_hard_to_recycle": sum(1 for pct in fibres.values() if pct >= 10) >= 3,
        "synthetic_majority_blend": synthetic >= 50 and not is_mono,
        "mono_material": is_mono,
        "elastane_blend": 0 < elastane < 5 and _otherwise_mono(fibres),
    }
    return next((rule for rule in MATERIAL_RULE_ORDER if matches[rule]), None)


def item_fee(country_rules: dict, category: str, weight_g: float, fibres: dict[str, float], durability: str) -> dict:
    """Fee for one item under one country's rules, with every step of the calculation."""
    base_rate = country_rules["base_fee_eur_per_kg"][category]
    factors = {r["rule"]: r["factor"] for r in country_rules["material_modulation"]}
    rule = material_rule(fibres)
    # A country that does not list the matched rule (EE has no elastane_blend) applies no modulation.
    material_factor = factors.get(rule, 1.0) if rule else 1.0
    durability_factor = country_rules["durability_modulation"][durability]
    admin = country_rules.get("per_item_admin_fee_eur", 0.0)
    minimum = country_rules.get("minimum_fee_per_item_eur", 0.0)

    raw = weight_g / 1000 * base_rate * material_factor * durability_factor + admin
    fee = max(raw, minimum)
    return {
        "weight_kg": round(weight_g / 1000, 4),
        "category": category,
        "base_fee_eur_per_kg": base_rate,
        "material_rule": rule if rule in factors else None,
        "material_factor": material_factor,
        "durability": durability,
        "durability_factor": durability_factor,
        "admin_fee_eur": admin,
        "minimum_applied": raw < minimum,
        "fee_per_item_eur": _round(fee, 4),
    }


def total_fee(fee_per_item: float, units: int) -> float:
    return _round(Decimal(str(fee_per_item)) * units, 2)


def packaging_fee(country_rules: dict, packaging_g: dict[str, float], units: int) -> dict:
    """Optional extension: packaging fee by material for all units placed on the market."""
    rates = country_rules.get("packaging_fees_eur_per_kg", {})
    lines, unknown = {}, []
    for material, grams in packaging_g.items():
        if material in rates:
            lines[material] = {"kg": round(grams * units / 1000, 3), "fee_eur": _round(grams / 1000 * rates[material] * units, 2)}
        else:
            unknown.append(material)
    return {"lines": lines, "total_eur": _round(sum(l["fee_eur"] for l in lines.values()), 2), "unknown_materials": unknown}
