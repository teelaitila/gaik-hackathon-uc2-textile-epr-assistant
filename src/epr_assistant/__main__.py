"""Run the whole workflow:  python -m epr_assistant

1. extract   spec sheets (PyMuPDFParser + DataExtractor + SourceTracing) and care labels (VisionExtractor)
2. reconcile sources per product, with confidence levels and review flags
3. apply     human decisions from review/review_decisions.csv
4. calculate FI and EE fees, write records, review queue, declaration summaries and the HTML report
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from importlib.metadata import version

from . import config
from .reconcile import load_rules, reconcile_all
from .report import declaration_summary, write_csv, write_html, write_json, write_review_queue


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--decisions", default=str(config.ROOT / "review" / "review_decisions.csv"), help="CSV with human review decisions")
    parser.add_argument("--output", default=str(config.OUTPUT), help="output directory")
    args = parser.parse_args(argv)

    from .extract_labels import extract_labels
    from .extract_specs import extract_spec_sheets

    specs = extract_spec_sheets()
    labels = extract_labels()
    records = reconcile_all(specs, labels, Path(args.decisions))

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    rules = load_rules()
    write_json(records, out / "products.json")
    write_csv(records, out / "products.csv")
    write_review_queue(records, out / "review_queue.csv")
    for country in ("FI", "EE"):
        (out / f"declaration_summary_{country}.md").write_text(declaration_summary(records, country, rules), encoding="utf-8")
    write_html(records, out / "review_report.html", {"model": config.MODEL, "gaik_version": version("gaik")})

    from .demo import build_demo

    build_demo(records, specs, labels)

    review = sum(r["needs_review"] for r in records)
    print(f"{len(records)} products · {len(specs)} spec pages · {len(labels)} care labels · {review} need review", file=sys.stderr)
    print(f"outputs written to {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
