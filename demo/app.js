/* Interactive review demo. All data is static (data.js); fees are recalculated in the browser by engine.js. */
(function () {
  const DATA = window.EPR_DATA;
  const E = window.EPR;
  const STORE = "epr-demo-decisions-v1";
  const state = { country: "FI", filter: "all", search: "", open: new Set(), decisions: load() };

  function load() {
    try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch (e) { return {}; }
  }
  function save() {
    try { localStorage.setItem(STORE, JSON.stringify(state.decisions)); } catch (e) { /* private mode */ }
  }

  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const eur = (v) => v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const countries = () => (state.country === "BOTH" ? ["FI", "EE"] : [state.country]);
  const sum = (items, fn) => items.reduce((a, x) => a + fn(x), 0);
  const dot = (level) => `<span class="dot ${level}" title="${level} confidence"></span>`;
  const FIELD_LABEL = { customs_code: "Customs code", weight_per_item_g: "Weight per sold unit", fibre_composition: "Fibre composition", epr_scope: "EPR scope", sources: "Sources" };

  const results = () => DATA.records.map((r) => ({ r, ev: E.evaluate(r, state.decisions[r.sku], DATA) }));
  const feeTotal = (ev) => sum(countries(), (c) => ev.fees[c].total_eur || 0);
  const baseTotal = (r) => sum(countries(), (c) => r.erp_baseline[c].total_eur || 0);

  function scopeText(scope) {
    if (!scope) return "undecided";
    if (scope.FI && scope.EE) return `in scope (${scope.category.replace("_", " ")})`;
    if (scope.FI || scope.EE) return `in scope ${scope.FI ? "FI" : "EE"} only (${scope.category.replace("_", " ")})`;
    return "out of scope";
  }

  // ------------------------------------------------------------ hero and KPIs

  function renderSummary(all) {
    const before = sum(all, (x) => baseTotal(x.r));
    const after = sum(all, (x) => feeTotal(x.ev));
    const max = Math.max(before, after, 1);
    document.getElementById("bar-before").style.width = (before / max) * 100 + "%";
    document.getElementById("bar-after").style.width = (after / max) * 100 + "%";
    document.getElementById("fee-before").textContent = eur(before) + " €";
    document.getElementById("fee-after").textContent = eur(after) + " €";

    const deltas = all.map((x) => ({ x, delta: baseTotal(x.r) - feeTotal(x.ev) })).filter((d) => Math.abs(d.delta) > 0.005);
    deltas.sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta));
    const blocked = all.filter((x) => countries().some((c) => x.r.erp_baseline[c].status === "blocked"));
    const drivers = deltas.slice(0, 3).map(({ x, delta }) => {
      const why = (x.r.data_quality_issues[0] && x.r.data_quality_issues[0].issue) || (x.r.review_flags[0] && x.r.review_flags[0].reason)
        || (x.r.erp_baseline[countries()[0]].reason ? x.r.erp_baseline[countries()[0]].reason + "; found in other sources" : "values differ from the ERP after reconciliation");
      return `<li><b>${esc(x.r.sku)} · ${esc(x.r.product_name)}</b>${esc(why)}<br><span class="delta ${delta > 0 ? "over" : "under"}">ERP ${delta > 0 ? "overstates" : "understates"} by ${eur(Math.abs(delta))} €</span></li>`;
    });
    drivers.push(`<li><b>${blocked.length} products cannot be priced from the ERP alone</b>Weight or material is missing in the ERP export. The assistant fills them from spec sheets and care labels.</li>`);
    document.getElementById("drivers").innerHTML = drivers.join("");

    const inScope = all.filter((x) => x.ev.scope && countries().some((c) => x.ev.scope[c])).length;
    const issues = sum(all, (x) => x.r.data_quality_issues.length);
    const provisional = sum(all, (x) => sum(countries(), (c) => (x.ev.fees[c].status === "provisional" ? x.ev.fees[c].total_eur : 0)));
    const blockedNow = all.filter((x) => countries().some((c) => x.ev.fees[c].status === "blocked")).length;
    const kpis = [
      [all.length, "products processed"], [inScope, "in EPR scope"], [issues, "data issues resolved automatically"],
      [eur(after) + " €", "fee estimate"], [eur(provisional) + " €", "of which provisional"], [blockedNow, "fees blocked by missing data"],
    ];
    document.getElementById("kpis").innerHTML = kpis.map(([v, l]) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`).join("");

    const flagged = all.filter((x) => x.r.review_flags.length);
    const done = flagged.filter((x) => !x.ev.needsReview).length;
    document.getElementById("review-count").textContent = `Human review: ${done} of ${flagged.length} products decided`;
    document.getElementById("review-note").textContent = done === flagged.length ? "All open questions answered. Fees below are final for this data." : "Open a red product, answer the question, and the fees update.";
    document.getElementById("progress-bar").style.width = (flagged.length ? (done / flagged.length) * 100 : 100) + "%";
    document.getElementById("export").disabled = !Object.keys(state.decisions).length;
    document.getElementById("reset").disabled = !Object.keys(state.decisions).length;
  }

  // ------------------------------------------------------------ review cards

  function optionsFor(record, field) {
    const sources = (record[field] && record[field].sources) || [];
    const seen = new Map();
    for (const s of sources) {
      if (s.value == null || s.role === "upper bound only") continue;
      const key = String(s.value);
      if (!seen.has(key)) seen.set(key, { value: s.value, from: [] });
      seen.get(key).from.push(s.source.replace(/_/g, " "));
    }
    const proposed = field === "fibre_composition" ? record[field].display : record[field].value;
    if (proposed != null && !seen.has(String(proposed))) seen.set(String(proposed), { value: proposed, from: ["assistant's proposal"] });
    return [...seen.values()]
      .filter((o) => typeof o.value === "object" || toDecision(field, o.value) != null) // drop values a reviewer could not submit
      .map((o) => ({ ...o, proposed: String(o.value) === String(proposed) }));
  }

  function toDecision(field, raw) {
    if (field === "weight_per_item_g") {
      const n = parseFloat(String(raw).replace(",", "."));
      return n > 0 && n < 100000 ? n : null;
    }
    if (field === "fibre_composition") {
      const f = E.parseFibres(String(raw));
      const total = f ? Object.values(f).reduce((a, b) => a + b, 0) : 0;
      return f && Math.abs(total - 100) <= 0.5 ? f : null;
    }
    if (field === "customs_code") {
      const d = E.cnDigits(String(raw));
      return d && d.length === 8 ? `${d.slice(0, 4)} ${d.slice(4, 6)} ${d.slice(6, 8)}` : null;
    }
    return null;
  }

  const showValue = (field, v) => (field === "weight_per_item_g" ? `${+(+v).toFixed(1)} g` : field === "fibre_composition" && typeof v === "object" ? E.formatFibres(v) : v);
  const HINT = { weight_per_item_g: "Weight in grams, e.g. 310", fibre_composition: "e.g. 100% polyamide (must sum to 100)", customs_code: "8-digit code, e.g. 6401 92 10" };

  function reviewCards(record, ev) {
    const decisions = state.decisions[record.sku] || {};
    const decidedFields = record.review_flags.map((f) => f.field).filter((f, i, a) => a.indexOf(f) === i && decisions[f] !== undefined);
    const decided = decidedFields.map((field) =>
      `<div class="card decided"><h4>Decided by reviewer · ${esc(FIELD_LABEL[field])}</h4><p><b>${esc(showValue(field, decisions[field]))}</b> · recorded as a source, flag cleared, fees recalculated.
       <button class="btn ghost small" data-undo="${esc(field)}" data-sku="${esc(record.sku)}">Undo</button></p></div>`);
    const open = ev.openFlags.map((flag) => {
      if (!HINT[flag.field]) return `<div class="card flag"><h4>Review · ${esc(FIELD_LABEL[flag.field] || flag.field)}</h4><p>${esc(flag.reason)}</p></div>`;
      const opts = optionsFor(record, flag.field).map((o) =>
        `<button class="opt" data-sku="${esc(record.sku)}" data-field="${esc(flag.field)}" data-value="${esc(typeof o.value === "object" ? JSON.stringify(o.value) : o.value)}">
           <b>${esc(showValue(flag.field, o.value))}</b><small>${esc(o.from.join(" + "))}${o.proposed ? " · proposed" : ""}</small></button>`).join("");
      return `<div class="card flag"><h4>Review needed · ${esc(FIELD_LABEL[flag.field])}</h4><p>${esc(flag.reason)}</p>
        <div class="options">${opts}</div>
        <div class="custom"><input type="text" placeholder="${esc(HINT[flag.field])}" data-sku="${esc(record.sku)}" data-field="${esc(flag.field)}" aria-label="Own value">
        <button class="btn small" data-confirm data-sku="${esc(record.sku)}" data-field="${esc(flag.field)}">Use this value</button><span class="err" hidden>Not a valid value</span></div></div>`;
    });
    const issues = record.data_quality_issues.map((i) => `<div class="card issue"><h4>Resolved automatically · ${esc(FIELD_LABEL[i.field] || i.field)}</h4><p>${esc(i.issue)}</p></div>`);
    return decided.concat(open, issues).join("");
  }

  // ------------------------------------------------------------ detail

  function fieldBlock(title, field, shown, confidence, humanSet) {
    const rows = (field.sources || []).map((s) =>
      `<tr><td>${esc(s.source.replace(/_/g, " "))}</td><td>${esc(s.ref)}</td><td>${esc(s.raw)}</td><td>${esc(typeof s.value === "number" ? s.value + " g" : s.value)}</td><td>${esc(s.trace_verdict || s.role || s.legibility || "")}</td></tr>`).join("");
    const notes = (field.notes || []).map((n) => `<div class="note">· ${esc(n)}</div>`).join("");
    const basis = field.basis ? `<div class="note">· ${esc(field.basis)}</div>` : "";
    const human = humanSet ? `<div class="note">· set by the reviewer in this session</div>` : "";
    const table = rows ? `<table><tr><th>Source</th><th>Reference</th><th>As written</th><th>Normalised</th><th>Check</th></tr>${rows}</table>` : "";
    return `<h3>${dot(confidence)}${esc(title)}: ${esc(shown)} <span class="muted">(${confidence} confidence)</span></h3>${human}${basis}${notes}${table}`;
  }

  function feeBlock(record, ev) {
    const rows = ["FI", "EE"].map((c) => {
      const f = ev.fees[c];
      const base = record.erp_baseline[c];
      const baseCell = base.status === "calculated" ? eur(base.total_eur) : base.status === "blocked" ? "not possible" : "0.00";
      if (f.status === "estimated" || f.status === "provisional") {
        const calc = `${+f.weight_kg.toFixed(4)} kg × ${f.base_fee_eur_per_kg} €/kg (${f.category.replace("_", " ")}) × ${f.material_factor} (${f.material_rule ? f.material_rule.replace(/_/g, " ") : "no material rule"}) × ${f.durability_factor} (${f.durability} durability)${f.admin_fee_eur ? ` + ${f.admin_fee_eur} admin` : ""}${f.minimum_applied ? " → minimum applied" : ""}`;
        return `<tr><td>${c}</td><td>${f.status}</td><td class="calc">${esc(calc)}</td><td class="num">${f.fee_per_item_eur.toFixed(4)}</td><td class="num">${f.units}</td><td class="num"><b>${eur(f.total_eur)}</b></td><td class="num muted">${baseCell}</td></tr>`;
      }
      return `<tr><td>${c}</td><td>${f.status.replace(/_/g, " ")}</td><td class="calc">${esc(f.reason || "")}</td><td></td><td class="num">${f.units}</td><td class="num">${f.status === "out_of_scope" ? "0.00" : "—"}</td><td class="num muted">${baseCell}</td></tr>`;
    }).join("");
    return `<h3>Fee calculation</h3><table><tr><th>Country</th><th>Status</th><th>Calculation per item</th><th class="num">€/item</th><th class="num">Units</th><th class="num">Total €</th><th class="num">ERP face value €</th></tr>${rows}</table>`;
  }

  function evidenceBlock(record) {
    const parts = [];
    const spec = record.evidence.spec && DATA.spec_images[`${record.evidence.spec.file}#${record.evidence.spec.page}`];
    if (spec) {
      const boxes = spec.boxes.map((b) => `<span class="box ${b.kind}" style="left:${b.x * 100 - 0.4}%;top:${b.y * 100 - 0.2}%;width:${b.w * 100 + 0.8}%;height:${b.h * 100 + 0.4}%"></span>`).join("");
      parts.push(`<figure><figcaption>Supplier spec sheet · ${esc(record.evidence.spec.file)} p.${record.evidence.spec.page}<br>
        <span class="swatch" style="background:#ffcd3c;margin-left:0"></span>fibre<span class="swatch" style="background:#5abeff"></span>weight<span class="swatch" style="background:#a0e182"></span>customs code<span class="swatch" style="background:#e6a0e6"></span>durability</figcaption>
        <div class="page" data-zoom="${esc(spec.image)}"><img loading="lazy" src="${esc(spec.image)}" alt="Spec sheet page">${boxes}</div></figure>`);
    }
    if (record.evidence.label) {
      const src = `evidence/labels/${record.evidence.label}`;
      parts.push(`<figure><figcaption>Care-label photo · ${esc(record.evidence.label)}</figcaption><img class="label-photo" loading="lazy" data-zoom="${esc(src)}" src="${esc(src)}" alt="Care label"></figure>`);
    }
    if (!parts.length) parts.push(`<p class="muted">No spec sheet or label photo for this product.</p>`);
    return `<div class="evidence"><h3>Evidence</h3>${parts.join("")}</div>`;
  }

  function detail(record, ev) {
    const d = state.decisions[record.sku] || {};
    const w = ev.values.weight;
    const left = reviewCards(record, ev)
      + fieldBlock("EPR scope", record.epr_scope, scopeText(ev.scope), ev.confidence.scope, d.customs_code !== undefined)
      + fieldBlock("Customs code", record.customs_code, ev.values.customs || "missing", ev.confidence.customs, d.customs_code !== undefined)
      + fieldBlock("Fibre composition", record.fibre_composition, ev.values.fibres ? E.formatFibres(ev.values.fibres) : "missing", ev.confidence.fibres, d.fibre_composition !== undefined)
      + fieldBlock("Weight per sold unit", record.weight_per_item_g, w != null ? `${+w.toFixed(1)} g` : "missing", ev.confidence.weight, d.weight_per_item_g !== undefined)
      + `<h3>Durability: ${esc(ev.values.durability)}</h3><div class="note">· ${esc(record.durability.reason)}</div>`
      + feeBlock(record, ev);
    return `<div class="detail"><div>${left}</div>${evidenceBlock(record)}</div>`;
  }

  // ------------------------------------------------------------ list

  function visible({ r, ev }) {
    const q = state.search.trim().toLowerCase();
    if (q && !(r.sku + " " + r.product_name + " " + r.erp_name).toLowerCase().includes(q)) return false;
    if (state.filter === "review") return r.review_flags.length > 0;
    if (state.filter === "issues") return r.data_quality_issues.length > 0;
    if (state.filter === "out") return ev.scope && !(ev.scope.FI && ev.scope.EE);
    return true;
  }

  function renderList(all) {
    const html = all.filter(visible).map(({ r, ev }) => {
      const flagged = r.review_flags.length > 0;
      const cls = flagged ? (ev.needsReview ? "review" : "done") : "";
      const tag = flagged ? (ev.needsReview ? `<span class="tag review">needs review</span>` : `<span class="tag done">reviewed</span>`) : "";
      const blocked = countries().some((c) => ev.fees[c].status === "blocked");
      const provisional = countries().some((c) => ev.fees[c].status === "provisional");
      const baseBlocked = countries().some((c) => r.erp_baseline[c].status === "blocked");
      const base = baseTotal(r), fee = feeTotal(ev);
      const baseCell = baseBlocked ? `<span class="muted">not possible</span>` : `<span class="${Math.abs(base - fee) > 0.005 ? "strike" : "muted"}">${eur(base)}</span>`;
      const feeCell = blocked ? `<span class="tag review">blocked</span>` : `<b>${eur(fee)}</b>${provisional ? `<span class="tag prov">provisional</span>` : ""}`;
      const w = ev.values.weight;
      return `<div class="item ${cls}" data-sku="${esc(r.sku)}"><div class="row" data-toggle="${esc(r.sku)}">
        <span class="sku">${esc(r.sku)}</span><span>${esc(r.product_name)}${tag}</span>
        <span>${dot(ev.confidence.scope)}${esc(scopeText(ev.scope))}</span>
        <span>${dot(ev.confidence.fibres)}${esc(ev.values.fibres ? E.formatFibres(ev.values.fibres) : "missing")}</span>
        <span class="num">${dot(ev.confidence.weight)}${w != null ? +w.toFixed(1) + " g" : "missing"}</span>
        <span class="num">${baseCell}</span><span class="num">${feeCell}</span></div>
        ${state.open.has(r.sku) ? detail(r, ev) : ""}</div>`;
    }).join("");
    document.getElementById("list").innerHTML = html || `<p class="muted">No products match.</p>`;
  }

  function render() {
    const all = results();
    renderSummary(all);
    renderList(all);
  }

  // ------------------------------------------------------------ events

  function decide(sku, field, value) {
    (state.decisions[sku] = state.decisions[sku] || {})[field] = value;
    state.open.add(sku);
    save();
    render();
  }

  document.getElementById("list").addEventListener("click", (e) => {
    const zoom = e.target.closest("[data-zoom]");
    if (zoom) {
      const box = document.getElementById("lightbox");
      box.querySelector("img").src = zoom.dataset.zoom;
      box.hidden = false;
      return;
    }
    const opt = e.target.closest(".opt");
    if (opt) {
      const raw = opt.dataset.value;
      const value = opt.dataset.field === "fibre_composition" && raw.startsWith("{") ? JSON.parse(raw) : toDecision(opt.dataset.field, raw);
      if (value != null) decide(opt.dataset.sku, opt.dataset.field, value);
      return;
    }
    const confirm = e.target.closest("[data-confirm]");
    if (confirm) {
      const wrap = confirm.closest(".custom");
      const value = toDecision(confirm.dataset.field, wrap.querySelector("input").value);
      if (value == null) wrap.querySelector(".err").hidden = false;
      else decide(confirm.dataset.sku, confirm.dataset.field, value);
      return;
    }
    const undo = e.target.closest("[data-undo]");
    if (undo) {
      delete state.decisions[undo.dataset.sku][undo.dataset.undo];
      if (!Object.keys(state.decisions[undo.dataset.sku]).length) delete state.decisions[undo.dataset.sku];
      save();
      render();
      return;
    }
    const toggle = e.target.closest("[data-toggle]");
    if (toggle) {
      const sku = toggle.dataset.toggle;
      state.open.has(sku) ? state.open.delete(sku) : state.open.add(sku);
      render();
    }
  });
  document.getElementById("list").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches(".custom input")) e.target.closest(".custom").querySelector("[data-confirm]").click();
  });
  document.getElementById("lightbox").addEventListener("click", (e) => { e.currentTarget.hidden = true; });
  document.getElementById("country").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    state.country = b.dataset.c;
    document.querySelectorAll("#country button").forEach((x) => x.classList.toggle("on", x === b));
    render();
  });
  document.getElementById("filters").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    state.filter = b.dataset.f;
    document.querySelectorAll("#filters button").forEach((x) => x.classList.toggle("on", x === b));
    render();
  });
  document.getElementById("search").addEventListener("input", (e) => { state.search = e.target.value; render(); });
  document.getElementById("reset").addEventListener("click", () => { state.decisions = {}; save(); render(); });
  document.getElementById("export").addEventListener("click", () => {
    const q = (s) => `"${String(s).replace(/"/g, '""')}"`;
    const lines = ["sku,field,value,reviewer,note"];
    for (const [sku, fields] of Object.entries(state.decisions))
      for (const [field, value] of Object.entries(fields))
        lines.push([sku, field, q(field === "fibre_composition" ? E.formatFibres(value) : value), "demo reviewer", "decided in the review demo"].join(","));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv" }));
    a.download = "review_decisions.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  });

  render();
})();
