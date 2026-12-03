# Textile EPR compliance assistant

GAIK hackathon (AAIF Community Helsinki #12, 3 Dec 2026) · **UC2 · Textile EPR compliance assistant** · use case from Rag & Ledger.

The assistant reads a retailer's scattered product data, builds one clean record per product with a source and a confidence level for every value, sends uncertain values to a person, and estimates Finnish and Estonian EPR fees.

On the hackathon dataset (fictional retailer Nordvik Living Oy, 40 products) one run gives:

| | |
|---|---|
| Products processed | 40 |
| In EPR scope | 36 (35 in both countries, the mattress in Finland only) |
| Data issues found and resolved automatically | 6 |
| Products sent to human review | 5 |
| Fee estimate, Finland | 14,995.92 EUR |
| Fee estimate, Estonia | 2,024.27 EUR |

**Live demo:** https://gaik-uc2-textile-epr.tumppi-laitila.workers.dev

The demo is an interactive review screen. It shows the fee from the raw ERP data next to the fee from the reconciled records, lets a reviewer answer the open questions (fees recalculate at once, decisions export as `review_decisions.csv` for the pipeline), and shows the supplier spec page and care-label photo behind each value. It is a static page built from this repo's results: it never calls an LLM, and decisions stay in the visitor's browser.

A plain, non-interactive version of the same results is in `output/review_report.html`.

## Use case specification (GenAI Product Canvas)

| | |
|---|---|
| **Problem** | From April 2028, EPR fees are expected for companies selling clothing, footwear and home textiles. Fees depend on weight, material and durability. That data sits in several systems and is often missing, in the wrong unit or contradictory. Today it is fixed by hand, product by product. |
| **Users** | Compliance, sustainability and product data teams at a retailer. |
| **Input** | ERP product export (CSV), webshop catalogue (JSON), supplier spec sheets (PDF; English, Finnish, Estonian, German), care-label photos (JPG), country fee rules (JSON), customs code reference (CSV). |
| **Output** | Per product: EPR scope, customs code, fibre composition, weight per sold unit, each with sources and a confidence level; review flags; FI and EE fee estimates; a declaration summary per country; optional packaging fees. |
| **Knowledge processes** | Capture (extract from documents and photos), access (rules and customs reference), synthesis (combine sources, standardise, find inconsistencies). |
| **Human role** | A reviewer answers the open questions in the review queue. Nothing uncertain goes into a declaration without a person. |
| **Value** | Less manual work, better product data, faster fee calculation, traceable compliance. |
| **How benefit is measured** | Share of products needing no manual work (here 35 of 40), minutes per product before and after, number of ERP errors found, fee difference between raw ERP data and reconciled data. |

## Workflow

```
 ERP csv ─────────────┐
 Webshop json ────────┤
 Spec sheets (PDF) ───┤→ 1 EXTRACT ─→ 2 RECONCILE ─→ 3 HUMAN REVIEW ─→ 4 FEES ─→ 5 OUTPUTS
 Care-label photos ───┘   (GAIK + LLM)  (rules, no LLM)  (decisions csv)  (rules, no LLM)
```

1. **Extract.** Spec sheet pages and label photos become structured records. This is the only step that calls an LLM.
2. **Reconcile.** Per product and per value, all sources are normalised (units, languages, code formats) and compared. Each value gets a confidence level and, where needed, a review flag.
3. **Human review.** Open questions are listed in `output/review_queue.csv`. The reviewer answers by adding a row to `review/review_decisions.csv`; on the next run the decision is used, recorded as a source, and the flag is cleared.
4. **Fees.** Plain Python applies the rules file in the rule order it defines. Every factor is shown in the output.
5. **Outputs.** JSON, CSV, review queue, declaration summaries, HTML report.

Decision points: in or out of scope (per country), which source wins a conflict, and whether a fee is `estimated`, `provisional` (rests on a low-confidence value) or `blocked` (an input is missing).

## GAIK components used

| Step | GAIK component | Role |
|---|---|---|
| Read spec PDFs | `parsers.PyMuPDFParser` | Local text extraction, page by page. The PDFs have a text layer, so no OCR or vision model is needed. |
| Spec text → fields | `extractor.DataExtractor` with `ExtractionRequirements` and a hand-written Pydantic model | Reads the four languages and layouts. Returns the lines verbatim plus the fibre names in English. |
| Evidence check | `source_tracing.SourceTracing` | Each extracted value comes with a quote. The quote is checked against the page text without an LLM. Result on this dataset: all 359 verbatim values verified against their page. |
| Care-label photos | `vision_extractor.VisionExtractor` | Photo → label record (article number, fibre lines, country, legibility). |
| Provider | `llm.get_llm_config("openai")` | One config for all calls, pinned to `gpt-6-luna`. |

Not used on purpose: `SchemaGenerator` (a hand-written schema is cheaper and more predictable), the Docling / OCR parsers (not needed), search and report-writing modules (not relevant to this task).

A full run makes 66 LLM calls (40 spec pages, 26 photos). Results are cached in `cache/`, which is committed, so the pipeline, the tests and the demo run without an API key and without cost.

## How confidence is decided

Confidence comes from evidence, not from the model's own score:

- **high** – two or more independent sources agree after normalisation
- **medium** – one source only, or a conflict settled by a documented rule
- **low** – unresolved conflict, an estimate, or missing. Always raises a review flag.

Examples from the dataset:

| Product | What the sources said | What the assistant did |
|---|---|---|
| NL-1002 T-shirt | ERP weight `178 kg` | Read as 178 g (unit error), confirmed by spec sheet `0.178 kg`. High confidence. |
| NL-1006 Hoodie | ERP `19.0 oz`, spec `540 g` | Converted ounces, values agree. |
| NL-1003 Stretch T-shirt | ERP `100% cotton`; webshop, spec and label `95% cotton, 5% elastane` | Used spec and label, logged the ERP error. |
| NL-1008 Mom jeans | ERP 720 g, spec 590 g, shipping weight 650 g incl. packaging | ERP value is impossible; spec used. |
| NL-1016 Socks 5-pack | ERP 52 g per pair, spec `260 g / 5 kpl pakkaus` | Sold unit is the pack: 260 g. |
| NL-1021 Ankle boots | ERP 490 g, spec `490 g / shoe` | A pair is 980 g. **Flagged** for confirmation. |
| NL-1023 Rain boots | ERP code `6402 91 00`, spec `6401.92` | Completed to `6401 92 10` from the reference, chosen by product name. **Flagged.** |
| NL-1027 Bath towel | Only `500 g/m²` and 70 x 140 cm | Estimated 490 g. **Flagged** as an estimate. |
| NL-1010 Padded jacket | Shell, lining and padding listed separately | Weighted by padding weight. **Flagged.** |
| NL-1015 Fleece jacket | No weight anywhere | Fee **blocked**, flagged. |
| NL-1038 Mattress | — | In scope in Finland, not in Estonia. |

## Run it

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest          # 30 tests, no API key needed
.venv/bin/python -m epr_assistant   # writes output/ and demo/data.js, uses cache/
node tests/check_demo_parity.js     # browser fee engine gives the same 80 fees as Python
python3 -m http.server 8765 --directory demo   # open http://localhost:8765
```

To extract again from scratch, copy `.env.example` to `.env`, add an `OPENAI_API_KEY`, and delete `cache/`.

To record a review decision, add a row to `review/review_decisions.csv` and run again:

```csv
sku,field,value,reviewer,note
NL-1015,weight_per_item_g,310,QA,weighed in warehouse
```

Fields that accept a decision: `customs_code`, `weight_per_item_g`, `fibre_composition` (for example `86.7% polyamide, 13.3% polyester`), `durability`.

## Repository layout

```
data/                    hackathon input data (unchanged)
src/epr_assistant/
  config.py              paths and the model name
  cache.py               disk cache for LLM results
  extract_specs.py       PyMuPDFParser + DataExtractor + SourceTracing
  extract_labels.py      VisionExtractor
  normalize.py           weights, fibres, customs codes, durability (no LLM)
  reconcile.py           source comparison, confidence, review flags
  fees.py                fee calculation from the rules file
  report.py              JSON, CSV, review queue, declaration summaries, HTML
  __main__.py            the pipeline
  demo.py                builds data and evidence images for demo/
demo/                    interactive review demo (static: index.html, app.js, engine.js, data.js, evidence/)
tests/                   unit tests; check_demo_parity.js compares browser fees with Python
review/                  human review decisions
cache/                   cached LLM results (66 calls)
output/                  sample outputs from the committed cache
```

## What works, what is simulated, what is not built

**Works end to end:** extraction from all 40 spec pages and 26 photos, reconciliation, review decisions, fee calculation for both countries, packaging fees, declaration summaries, HTML report.

**Simulated or simplified:**
- Human review in the pipeline is a CSV file. The demo has a review screen, but it keeps decisions in the browser and exports that CSV; it does not write back to the pipeline or an ERP.
- The "ERP data at face value" figure in the demo applies the fee rules to the ERP export with no corrections. Most of its 380,412 EUR for Finland comes from two unit errors; it illustrates the data problem and is not a forecast of what a retailer would pay.
- The declaration summary is a draft document, not a filing in an authority's format.
- The fee rules are the fictional hackathon rules.

**Not done:**
- **No accuracy measurement.** The dataset description mentions an answer key, but it was not in the data package. The results above were checked by reading the sources, not against a key. GAIK's `ExtractionEvaluator` is the intended tool once the key is available.
- Label photos in this set are all clearly legible. Behaviour on blurred or damaged labels is untested.
- No automatic customs classification: a missing code is only proposed when the product name matches the reference table.

## Assumptions

- **Weight basis.** Fees use the net weight of one sold unit. A pack or a pair of shoes is one unit, and `units_sold` counts sold units. ERP weights are per piece and are multiplied by `units_per_sales_pack`.
- **Durability "low".** The rules define "high" (at least 50 wash cycles or pilling grade 4) and say "standard" without a document. They do not define "low". A documented test below 25 wash cycles and below grade 3 is treated as "low" (3 products).
- **Material rule order** follows `_rule_order` in the rules file. `elastane_blend` is checked last and only when the item is otherwise mono-material. Polyurethane foam, rubber, leather and EVA are not counted as synthetic fibres, because the rule lists polyester, polyamide, acrylic and elastane.
- **Mattress:** fee category `home_textile`.
- **Tolerance:** weights within 2 % are treated as agreeing.

## Responsible AI

- **Human oversight.** The assistant proposes; a person decides every uncertain value. Fees built on low-confidence values are marked provisional and reported separately.
- **Traceability.** Every value lists its sources, the text as written, and for spec sheets the quoted line with a verification verdict.
- **Limited LLM role.** The LLM only reads documents. Scope, conflict resolution and fees are deterministic code with tests, so the same input gives the same fee.
- **Data privacy.** The dataset has no personal data. Spec sheets and label photos are sent to the OpenAI API; with real supplier documents this needs a data processing agreement, or a model hosted in the EU (GAIK supports CSC Aitta with the same code).
- **EU AI Act.** This is a back-office tool that supports data preparation. It does not make decisions about people and is not in a high-risk category of Annex III. Transparency toward users is covered by showing sources and confidence.
- **Risks.** A wrong value that two sources share would be marked high confidence. Spot checks of high-confidence records are still needed.

## Adoption

The assistant fits before the yearly or quarterly EPR declaration: run it on the product master, work through the review queue, write the confirmed values back to the ERP, then file. The lasting benefit is cleaner master data, since every confirmed correction (units, compositions, codes) removes a recurring error.
