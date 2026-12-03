from epr_assistant.normalize import (
    cn_digits, durability_class, format_cn, parse_composition, parse_erp_weight, parse_packaging, parse_weight_text,
)


def test_weight_plain_units_and_decimal_comma():
    assert parse_weight_text("196 g").grams == 196
    assert parse_weight_text("0.121 kg").grams == 121
    assert parse_weight_text("1,20 kg").grams == 1200


def test_weight_pack_pair_and_shoe_basis():
    pack = parse_weight_text("260 g / 5 kpl pakkaus")
    assert (pack.grams, pack.basis, pack.pack_count) == (260, "pack", 5)
    assert parse_weight_text("610 g / pair (size 42)").basis == "pair"
    assert parse_weight_text("490 g / shoe (size 38)").basis == "shoe"


def test_weight_from_areal_weight_is_an_estimate():
    w = parse_weight_text("500 g/m² (70 x 140 cm, before hemming; finished weight not measured)")
    assert w.basis == "per_m2" and w.grams == 490.0


def test_weight_missing():
    assert parse_weight_text("—").grams is None
    assert parse_erp_weight("", "").grams is None


def test_erp_grams_typed_as_kg_is_corrected_and_noted():
    w = parse_erp_weight("178", "kg")
    assert w.grams == 178 and "unit error" in w.notes[0]


def test_erp_ounces_and_comma():
    assert round(parse_erp_weight("19.0", "oz").grams) == 539
    assert parse_erp_weight("0,48", "kg").grams == 480


def test_composition_simple_and_translated_names():
    assert parse_composition("95% cotton, 5% elastane").fibres == {"cotton": 95, "elastane": 5}
    assert parse_composition("70% vill, 30% polüamiid").fibres == {"wool": 70, "polyamide": 30}
    assert parse_composition("80% Wolle, 20% Polyester").fibres == {"wool": 80, "polyester": 20}


def test_composition_repeated_language_lines_are_not_summed():
    assert parse_composition("100% polyester, 100% polyester, 100% polyester").fibres == {"polyester": 100}


def test_composition_multi_component_weighted_by_padding_weight():
    comp = parse_composition("Shell: 100% polyamide; Lining: 100% polyamide; Padding: 100% polyester (recycled), padding 180 g", 1350)
    assert comp.multi_component and comp.fibres == {"polyester": 13.3, "polyamide": 86.7}


def test_composition_without_percentages():
    assert parse_composition("Durable 50/50 poly-cotton blend") is None


def test_customs_code_formats():
    assert cn_digits("6109 10 00") == cn_digits("61091000") == "61091000"
    assert cn_digits("6401.92") == "640192"
    assert format_cn("61091000") == "6109 10 00"


def test_durability_classes():
    assert durability_class("Pilling ISO 12945-2: grade 4-5; 50 wash cycles passed")[0] == "high"
    assert durability_class("Pilling ISO 12945-2: grade 3-4; 25 wash cycles passed")[0] == "standard"
    assert durability_class("Pilling ISO 12945-2: grade 2-3; 10 wash cycles")[0] == "low"
    assert durability_class(None)[0] == "standard"


def test_packaging():
    assert parse_packaging("plastic LDPE 11 g, paper label 2 g") == {"plastic_LDPE": 11, "paper_label": 2}
