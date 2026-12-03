# EPR declaration summary – Finland (FI), sales year 2027

Producer: Nordvik Living Oy (fictional). Rules: FICTIONAL draft for hackathon use – real national rules are still being developed. Valid from 2028-04-01.
This is a draft for human approval, not a filed declaration.

## Totals by fee category

| Category | Products | Units | Weight (kg) | Fee (EUR) |
|---|---:|---:|---:|---:|
| clothing | 18 | 44471 | 20,609.80 | 5,961.88 |
| footwear | 4 | 8921 | 5,760.56 | 2,378.08 |
| home_textile | 13 | 28718 | 27,033.60 | 6,655.96 |
| **Total** | **35** | **82110** | **53,403.96** | **14,995.92** |

- Of the total, 1,831.86 EUR (2 products) is provisional: it rests on a low-confidence value that is waiting for human review.
- Optional extension, packaging fees by material for all products: 1,664.02 EUR.

## Not included in the total

- NL-1015 Children's fleece jacket, 122 cm: fee not calculated (weight or fibre composition missing); 1407 units sold.
- NL-1018 Leather belt, brown, 95 cm: out of scope. CN reference: 4203 30 00 'Leather belt'
- NL-1019 Canvas tote bag: out of scope. CN reference: 4202 22 90 'Canvas tote bag'
- NL-1036 Rag rug 70x200: out of scope. CN reference: 5705 00 80 'Rag rug 70x200'
- NL-1037 Plush toy bear 30 cm: out of scope. CN reference: 9503 00 41 'Plush toy bear 30 cm'

## Open review items

- NL-1010 · fibre_composition: multi-component item (shell / lining / padding): confirm the item-level fibre composition used for fee modulation
- NL-1015 · weight_per_item_g: weight missing in all sources; fee cannot be calculated
- NL-1021 · weight_per_item_g: ERP weight 490 g equals the supplier's per-shoe weight; a pair weighs 980 g. Confirm that fees are due per pair
- NL-1023 · customs_code: customs code conflict: ERP 6402 91 00 vs spec sheet 6401 92 10; chose 6401 92 10 because the CN reference describes it as 'Rubber rain boots'
- NL-1027 · weight_per_item_g: no measured item weight in any source; value is an estimate from areal weight x dimensions

## Sources

Each value is traceable in `output/products.json`: ERP export, webshop catalogue, supplier spec sheet (file and page, with the quoted line), care-label photo, CN reference and the fee rules file `epr_fee_rules_FI_EE.json`.
