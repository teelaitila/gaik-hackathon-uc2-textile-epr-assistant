"""Deterministic parsing of weights, fibre compositions, customs codes and durability lines.

No LLM here: these functions turn the verbatim strings found in the sources into
comparable values, so that the reconciliation step can detect agreement and conflict.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

OUNCE_G = 28.3495

# Canonical English fibre / material names. The LLM already translates spec sheets and
# labels; this map is the safety net and also normalises ERP and webshop wording.
FIBRE_ALIASES = {
    "cotton": ["cotton", "organic cotton", "puuvilla", "puuvill", "baumwolle"],
    "wool": ["wool", "merino wool", "villa", "vill", "wolle"],
    "linen": ["linen", "flax", "pellava", "lina", "leinen"],
    "polyester": ["polyester", "recycled polyester", "polyesteri", "polüester"],
    "polyamide": ["polyamide", "nylon", "polyamidi", "polüamiid", "polyamid"],
    "acrylic": ["acrylic", "akryyli", "akrüül", "acryl"],
    "elastane": ["elastane", "spandex", "lycra", "elastaani", "elastaan", "elasthan"],
    "viscose": ["viscose", "rayon", "viskoosi", "viskoos", "viskose"],
    "silk": ["silk", "silkki", "siid", "seide"],
    "leather": ["leather", "nahka", "nahk", "leder"],
    "rubber": ["rubber", "kumi", "kumm", "gummi"],
    "polyurethane foam": ["polyurethane foam", "pu foam", "polyurethanschaum", "polyuretaanivaahto"],
    "eva": ["eva"],
}
_ALIAS_TO_CANONICAL = {alias: canon for canon, aliases in FIBRE_ALIASES.items() for alias in aliases}

# Synthetic fibres as listed in the fee rules (polyester, polyamide, acrylic, elastane).
SYNTHETIC_FIBRES = {"polyester", "polyamide", "acrylic", "elastane"}


def canonical_fibre(name: str) -> str:
    cleaned = re.sub(r"\(.*?\)", "", name).strip().lower().rstrip(".")
    return _ALIAS_TO_CANONICAL.get(cleaned, cleaned)


def to_float(number: str) -> float:
    """'0,48' and '0.48' both mean 0.48 (Finnish / German decimal comma)."""
    return float(number.replace(" ", "").replace(",", "."))


# ---------------------------------------------------------------- weight


@dataclass
class Weight:
    """A weight reading. `grams` is always for the unit named in `basis`."""

    grams: float | None
    basis: str = "item"  # item | pack | pair | shoe | per_m2 | missing
    pack_count: int | None = None
    notes: list[str] = field(default_factory=list)
    raw: str | None = None


_UNIT_FACTOR = {"g": 1.0, "kg": 1000.0, "oz": OUNCE_G}


def parse_weight_text(text: str | None) -> Weight:
    """Parse a spec-sheet weight line such as '1,20 kg', '260 g / 5 kpl pakkaus' or '500 g/m² (70 x 140 cm ...)'."""
    if not text or not re.search(r"\d", text):
        return Weight(None, "missing", raw=text)
    compact = " ".join(text.split())
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(kg|g|oz)\b", compact, flags=re.I)
    if not match:
        return Weight(None, "missing", raw=text, notes=["weight text could not be parsed"])
    value = to_float(match.group(1)) * _UNIT_FACTOR[match.group(2).lower()]
    rest = compact[match.end():]

    if re.match(r"\s*/\s*m(²|2)", rest):
        dims = re.search(r"(\d+(?:[.,]\d+)?)\s*x\s*(\d+(?:[.,]\d+)?)\s*cm", compact, flags=re.I)
        if not dims:
            return Weight(None, "per_m2", raw=text, notes=["areal weight given but no dimensions"])
        area_m2 = to_float(dims.group(1)) / 100 * to_float(dims.group(2)) / 100
        return Weight(
            round(value * area_m2, 1),
            "per_m2",
            raw=text,
            notes=[f"estimated from {value:g} g/m² x {area_m2:.3f} m² ({dims.group(1)} x {dims.group(2)} cm); not a measured item weight"],
        )
    pack = re.search(r"/\s*(\d+)\s*(kpl|pcs|pc|pack|tk|stk|st)\b", rest, flags=re.I)
    if pack:
        return Weight(value, "pack", pack_count=int(pack.group(1)), raw=text)
    if re.search(r"/\s*pair\b", rest, flags=re.I):
        return Weight(value, "pair", raw=text)
    if re.search(r"/\s*shoe\b", rest, flags=re.I):
        return Weight(value, "shoe", raw=text)
    return Weight(value, "item", raw=text)


def parse_erp_weight(value: str | None, unit: str | None) -> Weight:
    """ERP net weight per piece. Detects the classic 'grams typed into a kg field' error."""
    if not value or not value.strip():
        return Weight(None, "missing", raw=None)
    raw = f"{value} {unit or ''}".strip()
    number = to_float(value)
    unit_l = (unit or "").strip().lower()
    if unit_l not in _UNIT_FACTOR:
        return Weight(None, "missing", raw=raw, notes=[f"unknown weight unit '{unit}'"])
    notes: list[str] = []
    grams = number * _UNIT_FACTOR[unit_l]
    if unit_l == "kg" and number >= 30:
        # No textile item in this catalogue weighs 30 kg or more; value is in grams.
        grams = number
        notes.append(f"ERP says {raw}: implausible, read as {number:g} g (unit error)")
    elif unit_l == "oz":
        notes.append(f"converted from ounces ({raw} = {grams:.0f} g)")
    return Weight(round(grams, 1), "item", raw=raw, notes=notes)


# ---------------------------------------------------------------- fibres


@dataclass
class Composition:
    fibres: dict[str, float]  # canonical name -> percent of the whole item
    notes: list[str] = field(default_factory=list)
    multi_component: bool = False
    raw: str | None = None

    def key(self) -> tuple:
        return tuple(sorted((name, round(pct, 1)) for name, pct in self.fibres.items()))


_PCT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%\s*([^\d,;:%()]+)")


def _fibres_in(text: str) -> dict[str, float]:
    pairs = [(canonical_fibre(name), to_float(pct)) for pct, name in _PCT.findall(text)]
    pairs = [(name, pct) for name, pct in pairs if name]
    if sum(pct for _, pct in pairs) > 100.5:
        # Multilingual labels repeat the same line per language ('100% polyester, 100% polyesteri').
        pairs = list(dict.fromkeys(pairs))
    out: dict[str, float] = {}
    for name, pct in pairs:
        out[name] = out.get(name, 0.0) + pct
    return out


def parse_composition(text: str | None, total_weight_g: float | None = None) -> Composition | None:
    """Parse '95% cotton, 5% elastane' or a component list such as
    'Shell: 100% polyamide; Lining: 100% polyamide; Padding: 100% polyester, padding 180 g'.

    For component lists the item-level composition is weighted by component weight when
    the text gives enough weights; otherwise the first (outer) component is used and noted.
    """
    if not text or "%" not in text:
        return None
    compact = " ".join(text.split())
    parts = [p.strip() for p in compact.split(";") if "%" in p]
    labelled = [p for p in parts if re.match(r"^[A-Za-zÀ-ÿ ]+:", p)]
    if len(labelled) >= 2:
        components = []
        for part in labelled:
            label, body = part.split(":", 1)
            weight = re.search(r"(\d+(?:[.,]\d+)?)\s*g\b", body)
            components.append((label.strip().lower(), _fibres_in(body), to_float(weight.group(1)) if weight else None))
        weighed = [c for c in components if c[2] is not None]
        unweighed = [c for c in components if c[2] is None]
        same_rest = len({tuple(sorted(c[1].items())) for c in unweighed}) == 1
        if total_weight_g and weighed and unweighed and same_rest:
            known = sum(c[2] for c in weighed)
            mix: dict[str, float] = {}
            for _, fibres, weight in weighed:
                for name, pct in fibres.items():
                    mix[name] = mix.get(name, 0.0) + pct * weight / total_weight_g
            for name, pct in unweighed[0][1].items():
                mix[name] = mix.get(name, 0.0) + pct * (total_weight_g - known) / total_weight_g
            mix = {name: round(pct, 1) for name, pct in mix.items()}
            labels = ", ".join(f"{c[0]} {c[2]:g} g" for c in weighed)
            return Composition(mix, [f"multi-component item; weighted by component weight ({labels} of {total_weight_g:g} g)"], True, text)
        return Composition(components[0][1], [f"multi-component item; only '{components[0][0]}' composition used, component weights unknown"], True, text)
    fibres = _fibres_in(compact)
    if not fibres:
        return None
    notes = []
    total = sum(fibres.values())
    if abs(total - 100) > 0.5:
        notes.append(f"percentages sum to {total:g}%")
    if re.match(r"^(shell|outer|lining|upper)\b", compact, flags=re.I):
        notes.append("text names one component only (e.g. shell)")
    return Composition(fibres, notes, False, text)


def format_composition(fibres: dict[str, float]) -> str:
    return ", ".join(f"{pct:g}% {name}" for name, pct in sorted(fibres.items(), key=lambda kv: -kv[1]))


# ---------------------------------------------------------------- customs code


def cn_digits(text: str | None) -> str | None:
    """'6109 10 00', '61091000' and '6401.92' -> digits only. None if empty."""
    digits = re.sub(r"\D", "", text or "")
    return digits or None


def format_cn(digits: str) -> str:
    return " ".join(p for p in (digits[:4], digits[4:6], digits[6:8]) if p)


# ---------------------------------------------------------------- durability


def durability_class(text: str | None) -> tuple[str, str]:
    """(class, reason). Rule text: high needs a documented test with >= 50 wash cycles
    or pilling grade >= 4; without a document use 'standard'.

    Assumption (the rules do not define 'low'): a documented test that reaches neither
    25 wash cycles nor pilling grade 3 at its lower bound is classed 'low'.
    """
    if not text:
        return "standard", "no durability document"
    grades = re.search(r"grade\s*(\d)(?:\s*-\s*(\d))?", text, flags=re.I)
    cycles = re.search(r"(\d+)\s*wash cycles", text, flags=re.I)
    grade_low = int(grades.group(1)) if grades else None
    n_cycles = int(cycles.group(1)) if cycles else None
    if (n_cycles is not None and n_cycles >= 50) or (grade_low is not None and grade_low >= 4):
        return "high", f"documented test: {text}"
    if (n_cycles is not None and n_cycles < 25) and (grade_low is None or grade_low < 3):
        return "low", f"documented test below standard: {text}"
    return "standard", f"documented test: {text}"


# ---------------------------------------------------------------- packaging


def parse_packaging(text: str | None) -> dict[str, float]:
    """'plastic LDPE 11 g, paper label 2 g' -> {'plastic_LDPE': 11.0, 'paper_label': 2.0} (grams)."""
    out: dict[str, float] = {}
    for name, grams in re.findall(r"([A-Za-z ]+?)\s+(\d+(?:[.,]\d+)?)\s*g\b", text or ""):
        out[name.strip().replace(" ", "_")] = to_float(grams)
    return out
