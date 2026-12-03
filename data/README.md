# UC2 – Textile EPR Compliance Assistant · synthetic input data

A fictional retailer, **Nordvik Living Oy**, sells clothing, footwear and home textiles in Finland and Estonia. All companies and products are invented, and the EPR fee rules are fictional because the real Finnish and Estonian rules are still being drafted.

| File | Content |
|---|---|
| 01_product_export/erp_product_export_2027.csv | ERP product export (`;`-separated, UTF-8 with BOM), 40 products, with units sold in FI and EE |
| 01_product_export/webshop_catalog_export.json | Webshop catalogue export. `shipping_weight_g` is the parcel weight including packaging. |
| 02_supplier_spec_sheets/*.pdf | Supplier specification sheets from 8 suppliers, in English, Finnish, Estonian and German |
| 03_care_label_photos/*.jpg | Photos of care labels; the file name contains the SKU |
| 04_epr_rules/epr_fee_rules_FI_EE.json | Country-specific EPR fee rules, including optional packaging fees |
| 04_epr_rules/cn_code_reference.csv | Customs (CN) code reference with EPR scope |

**Expected output per product:** EPR scope, customs code, fibre composition, weight per item, the source and a confidence level for each value, review flags, FI and EE fee estimates, and optionally a declaration summary.

All data is synthetic and created for the GAIK hackathon.
