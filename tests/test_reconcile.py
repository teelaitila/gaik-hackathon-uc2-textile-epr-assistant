"""Reconciliation rules, tested on hand-built evidence (no API calls)."""
from epr_assistant.reconcile import (
    build_record, load_cn_reference, load_rules, resolve_customs, resolve_fibres, resolve_weight,
)

CN, RULES = load_cn_reference(), load_rules()


def spec(**record):
    base = {"sku": "NL-0001", "fibre_composition_en": None, "net_weight_text": None, "customs_code_text": None,
            "durability_text": None, "packaging_text": None, "country_of_origin": None}
    return {"record": {**base, **record}, "trace": {"sources": []}, "file": "spec.pdf", "page": 1}


def erp(**row):
    base = {"sku": "NL-0001", "product_name": "Test", "supplier_id": "S", "supplier_name": "S", "country_of_origin": "",
            "customs_code": "", "material_text": "", "net_weight": "", "weight_unit": "", "units_per_sales_pack": "1",
            "units_sold_FI_2027": "100", "units_sold_EE_2027": "10"}
    return {**base, **row}


def test_weight_agreement_after_unit_fix_is_high_confidence():
    w = resolve_weight(erp(net_weight="178", weight_unit="kg"), {}, spec(net_weight_text="0.178 kg"), None)
    assert (w["value"], w["confidence"]) == (178, "high") and w["issues"]


def test_weight_erp_per_piece_times_pack_matches_spec_pack_weight():
    w = resolve_weight(erp(net_weight="0.052", weight_unit="kg", units_per_sales_pack="5"), {}, spec(net_weight_text="260 g / 5 kpl pakkaus"), None)
    assert (w["value"], w["confidence"]) == (260, "high")


def test_weight_conflict_resolved_by_shipping_weight_bound():
    web = {"attributes": {"shipping_weight_g": 650}}
    w = resolve_weight(erp(net_weight="0.720", weight_unit="kg"), web, spec(net_weight_text="590 g"), None)
    assert (w["value"], w["confidence"]) == (590, "medium") and not w["flags"]


def test_weight_per_shoe_is_doubled_and_flagged():
    w = resolve_weight(erp(net_weight="0.490", weight_unit="kg"), {}, spec(net_weight_text="490 g / shoe (size 38)"), None)
    assert w["value"] == 980 and w["flags"]


def test_weight_missing_everywhere_is_flagged():
    w = resolve_weight(erp(), {}, spec(net_weight_text="—"), None)
    assert w["value"] is None and w["confidence"] == "low" and w["flags"]


def test_customs_short_code_completed_and_conflict_resolved_by_reference_name():
    c = resolve_customs(erp(customs_code="64029100"), {"title": "Rubber rain boots, kids 30"}, spec(customs_code_text="6401.92"), CN, None)
    assert c["value"] == "6401 92 10" and c["confidence"] == "medium" and c["flags"]


def test_fibre_erp_outlier_against_spec_and_label():
    label = {"file": "l.jpg", "record": {"fibre_composition_en": "95% cotton, 5% elastane", "fibre_text": "95% puuvilla, 5% elastaani"}}
    f = resolve_fibres(erp(material_text="100% cotton"), {}, spec(fibre_composition_en="95% cotton, 5% elastane"), label, 142, None)
    assert f["value"] == {"cotton": 95, "elastane": 5} and f["confidence"] == "high" and f["issues"] and not f["flags"]


def test_fibre_two_way_conflict_without_label_needs_review():
    f = resolve_fibres(erp(material_text="65% polyester, 35% cotton"), {}, spec(fibre_composition_en="60% polyester, 40% cotton"), None, 780, None)
    assert f["confidence"] == "low" and f["flags"]


def test_mattress_in_scope_in_fi_only():
    r = build_record(erp(customs_code="94042110", material_text="100% polyester", net_weight="9.8", weight_unit="kg"),
                     {"title": "Foam mattress 80x200"}, None, None, CN, RULES, {})
    assert r["epr_scope"]["value"] == {"FI": True, "EE": False, "category": "home_textile"}
    assert r["fees"]["EE"]["status"] == "out_of_scope" and r["fees"]["FI"]["total_eur"] > 0


def test_out_of_scope_product_has_zero_fee():
    r = build_record(erp(customs_code="42033000", material_text="100% leather", net_weight="0.16", weight_unit="kg"), {"title": "Leather belt"}, None, None, CN, RULES, {})
    assert r["fees"]["FI"]["status"] == "out_of_scope" and r["fees"]["FI"]["total_eur"] == 0


def test_human_decision_overrides_and_clears_the_flag():
    decisions = {("NL-0001", "weight_per_item_g"): {"value": "310", "reviewer": "QA", "note": "weighed"}}
    r = build_record(erp(customs_code="61023010", material_text="100% polyester"), {"title": "Children's fleece jacket"}, None, None, CN, RULES, decisions)
    assert r["weight_per_item_g"]["value"] == 310 and r["weight_per_item_g"]["confidence"] == "high"
    assert not [f for f in r["review_flags"] if f["field"] == "weight_per_item_g"]
    assert r["fees"]["FI"]["status"] == "estimated"
