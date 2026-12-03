/* Fee and scope rules in JavaScript, mirroring src/epr_assistant/fees.py and reconcile.py.
   tests/check_demo_parity.js verifies that this gives the same fees as the Python pipeline. */
(function (root) {
  const SYNTHETIC = new Set(["polyester", "polyamide", "acrylic", "elastane"]);
  const RULE_ORDER = ["mixed_hard_to_recycle", "synthetic_majority_blend", "mono_material", "elastane_blend"];
  const RANK = { low: 0, medium: 1, high: 2 };

  function roundHalfUp(value, places) {
    const f = Math.pow(10, places);
    return Math.round(Number((value * f).toPrecision(12))) / f;
  }

  function materialRule(fibres) {
    const pcts = Object.values(fibres);
    if (!pcts.length) return null;
    const isMono = Math.max(...pcts) >= 95;
    let synthetic = 0;
    for (const [name, pct] of Object.entries(fibres)) if (SYNTHETIC.has(name)) synthetic += pct;
    const elastane = fibres.elastane || 0;
    const rest = Object.entries(fibres).filter(([n]) => n !== "elastane").map(([, p]) => p);
    const restSum = rest.reduce((a, b) => a + b, 0);
    const otherwiseMono = rest.length > 0 && Math.max(...rest) >= 0.95 * restSum;
    const matches = {
      mixed_hard_to_recycle: pcts.filter((p) => p >= 10).length >= 3,
      synthetic_majority_blend: synthetic >= 50 && !isMono,
      mono_material: isMono,
      elastane_blend: elastane > 0 && elastane < 5 && otherwiseMono,
    };
    return RULE_ORDER.find((r) => matches[r]) || null;
  }

  function itemFee(countryRules, category, weightG, fibres, durability) {
    const baseRate = countryRules.base_fee_eur_per_kg[category];
    const factors = {};
    for (const r of countryRules.material_modulation) factors[r.rule] = r.factor;
    const rule = materialRule(fibres);
    const materialFactor = rule && rule in factors ? factors[rule] : 1.0;
    const durabilityFactor = countryRules.durability_modulation[durability];
    const admin = countryRules.per_item_admin_fee_eur || 0;
    const minimum = countryRules.minimum_fee_per_item_eur || 0;
    const raw = (weightG / 1000) * baseRate * materialFactor * durabilityFactor + admin;
    return {
      weight_kg: weightG / 1000,
      category,
      base_fee_eur_per_kg: baseRate,
      material_rule: rule && rule in factors ? rule : null,
      material_factor: materialFactor,
      durability,
      durability_factor: durabilityFactor,
      admin_fee_eur: admin,
      minimum_applied: raw < minimum,
      fee_per_item_eur: roundHalfUp(Math.max(raw, minimum), 4),
    };
  }

  const cnDigits = (text) => (text || "").replace(/\D/g, "") || null;

  function categoryFor(code) {
    if (!code) return null;
    if (/^(61|62|6505)/.test(code)) return "clothing";
    if (/^64/.test(code)) return "footwear";
    if (/^(63|9404)/.test(code)) return "home_textile";
    return null;
  }

  function scopeFor(code, cnRef, rules) {
    if (!code) return null;
    const inScope = code in cnRef ? cnRef[code].in_scope : categoryFor(code) !== null;
    const out = { category: inScope ? categoryFor(code) : null };
    for (const c of ["FI", "EE"]) {
      const mattressExcluded = code.startsWith("9404") && rules[c].mattress_included === false;
      out[c] = inScope && !mattressExcluded;
    }
    return out;
  }

  /* '86.7% polyamide, 13.3% polyester' -> {polyamide: 86.7, polyester: 13.3}; null if not parseable */
  function parseFibres(text) {
    const out = {};
    const re = /(\d+(?:[.,]\d+)?)\s*%\s*([^\d,;:%()]+)/g;
    let m;
    while ((m = re.exec(text || ""))) {
      const name = m[2].trim().toLowerCase().replace(/\.$/, "");
      if (name) out[name] = (out[name] || 0) + parseFloat(m[1].replace(",", "."));
    }
    return Object.keys(out).length ? out : null;
  }

  const formatFibres = (fibres) =>
    Object.entries(fibres).sort((a, b) => b[1] - a[1]).map(([n, p]) => `${+p.toFixed(1)}% ${n}`).join(", ");

  const weakest = (...levels) => levels.reduce((a, b) => (RANK[a] <= RANK[b] ? a : b));

  /* The record as it stands after the reviewer's decisions: values, confidence, open flags, fees. */
  function evaluate(record, decisions, data) {
    const d = decisions || {};
    const v = {
      customs: record.customs_code.value,
      weight: record.weight_per_item_g.value,
      fibres: record.fibre_composition.value,
      durability: record.durability.value,
    };
    const conf = {
      customs: record.customs_code.confidence,
      scope: record.epr_scope.confidence,
      weight: record.weight_per_item_g.confidence,
      fibres: record.fibre_composition.confidence,
    };
    let scope = record.epr_scope.value;
    if (d.customs_code !== undefined) {
      v.customs = d.customs_code;
      conf.customs = conf.scope = "high";
      scope = scopeFor(cnDigits(d.customs_code), data.cn_reference, data.rules);
    }
    if (d.weight_per_item_g !== undefined) { v.weight = d.weight_per_item_g; conf.weight = "high"; }
    if (d.fibre_composition !== undefined) { v.fibres = d.fibre_composition; conf.fibres = "high"; }
    if (d.durability !== undefined) v.durability = d.durability;

    const openFlags = record.review_flags.filter((f) => d[f.field] === undefined);
    const inputConfidence = weakest(conf.scope, conf.weight, conf.fibres);
    const fees = {};
    for (const c of ["FI", "EE"]) {
      const units = record.units_sold_2027[c];
      if (!scope) fees[c] = { status: "blocked", reason: "scope undecided", units };
      else if (!scope[c]) fees[c] = { status: "out_of_scope", fee_per_item_eur: 0, units, total_eur: 0 };
      else if (v.weight == null || !v.fibres) fees[c] = { status: "blocked", reason: "weight or fibre composition missing", units };
      else {
        const calc = itemFee(data.rules[c], scope.category, v.weight, v.fibres, v.durability);
        fees[c] = Object.assign(calc, {
          status: inputConfidence === "low" ? "provisional" : "estimated",
          units,
          total_eur: roundHalfUp(calc.fee_per_item_eur * units, 2),
        });
      }
    }
    return { values: v, confidence: conf, scope, fees, openFlags, needsReview: openFlags.length > 0 };
  }

  const api = { roundHalfUp, materialRule, itemFee, scopeFor, categoryFor, cnDigits, parseFibres, formatFibres, evaluate };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.EPR = api;
})(typeof window !== "undefined" ? window : globalThis);
