import pytest

from epr_assistant.fees import item_fee, material_rule, packaging_fee, total_fee
from epr_assistant.reconcile import load_rules

RULES = load_rules()


def test_material_rule_order():
    assert material_rule({"polyester": 55, "rubber": 30, "eva": 15}) == "mixed_hard_to_recycle"
    assert material_rule({"polyester": 60, "cotton": 40}) == "synthetic_majority_blend"
    assert material_rule({"polyester": 100}) == "mono_material"  # mono wins over synthetic majority
    assert material_rule({"cotton": 95, "elastane": 5}) == "mono_material"
    assert material_rule({"cotton": 94, "elastane": 3, "viscose": 3}) == "elastane_blend"  # otherwise mono
    assert material_rule({"cotton": 80, "polyamide": 18, "elastane": 2}) is None  # not otherwise mono
    assert material_rule({"cotton": 80, "polyester": 20}) is None


def test_fi_cotton_tshirt_worked_example():
    # 0.165 kg x 0.32 EUR/kg x 0.9 (mono) x 1.0 (standard) = 0.04752 -> 0.0475
    fee = item_fee(RULES["FI"], "clothing", 165, {"cotton": 100}, "standard")
    assert fee["fee_per_item_eur"] == 0.0475
    assert total_fee(fee["fee_per_item_eur"], 2644) == 125.59


def test_ee_adds_admin_fee():
    # 0.165 x 0.29 x 0.92 + 0.002 = 0.046022 -> 0.0460
    assert item_fee(RULES["EE"], "clothing", 165, {"cotton": 100}, "standard")["fee_per_item_eur"] == 0.046


def test_durability_factor():
    high = item_fee(RULES["FI"], "clothing", 640, {"cotton": 98, "elastane": 2}, "high")
    assert high["fee_per_item_eur"] == pytest.approx(0.64 * 0.32 * 0.9 * 0.85, abs=5e-5)


def test_fi_minimum_fee_per_item():
    fee = item_fee(RULES["FI"], "clothing", 10, {"cotton": 100}, "standard")
    assert fee["minimum_applied"] and fee["fee_per_item_eur"] == 0.005


def test_packaging_fee():
    result = packaging_fee(RULES["FI"], {"plastic_LDPE": 11, "paper_label": 2}, 1000)
    assert result["lines"]["plastic_LDPE"]["fee_eur"] == 10.45 and result["total_eur"] == 10.67
