/* Checks that the browser fee engine (demo/engine.js) reproduces the Python pipeline's fees
   for every product and country. Run: node tests/check_demo_parity.js */
const fs = require("fs");
const path = require("path");
const engine = require("../demo/engine.js");

const window = {};
eval(fs.readFileSync(path.join(__dirname, "../demo/data.js"), "utf8"));
const data = window.EPR_DATA;

let checked = 0;
const failures = [];
for (const record of data.records) {
  const result = engine.evaluate(record, {}, data);
  for (const country of ["FI", "EE"]) {
    const py = record.fees[country];
    const js = result.fees[country];
    checked++;
    if (py.status !== js.status || (py.fee_per_item_eur ?? null) !== (js.fee_per_item_eur ?? null) || (py.total_eur ?? null) !== (js.total_eur ?? null)) {
      failures.push(`${record.sku} ${country}: python ${py.status} ${py.fee_per_item_eur} ${py.total_eur} vs js ${js.status} ${js.fee_per_item_eur} ${js.total_eur}`);
    }
  }
}
if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log(`${checked} fee results identical in Python and JavaScript`);
