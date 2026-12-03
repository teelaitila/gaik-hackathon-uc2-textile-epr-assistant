"""Build the data and evidence images for the interactive demo in demo/.

The demo is a static page: it never calls an LLM. It loads the reconciled records,
re-implements the fee rules in JavaScript (checked against the Python results by
tests/check_demo_parity.js) and lets a reviewer answer the open questions in the browser.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import config
from .reconcile import load_cn_reference, load_rules

DEMO = config.ROOT / "demo"
HIGHLIGHT_FIELDS = {
    "fibre_composition_text": "fibre",
    "net_weight_text": "weight",
    "customs_code_text": "customs",
    "durability_text": "durability",
}


def _render_spec_pages(specs: list[dict], out: Path) -> dict[str, dict]:
    """Render each spec page to PNG and locate the quoted values on it (fractions of the page)."""
    import pymupdf

    out.mkdir(parents=True, exist_ok=True)
    result: dict[str, dict] = {}
    docs: dict[str, pymupdf.Document] = {}
    for spec in specs:
        doc = docs.setdefault(spec["file"], pymupdf.open(config.SPEC_DIR / spec["file"]))
        page = doc[spec["page"] - 1]
        name = f"{Path(spec['file']).stem}_p{spec['page']}.png"
        page.get_pixmap(dpi=96).save(out / name)
        width, height = page.rect.width, page.rect.height
        boxes = []
        for field, kind in HIGHLIGHT_FIELDS.items():
            raw = spec["record"].get(field)
            if not raw:
                continue
            first_line = " ".join(raw.split())[:38]
            for rect in page.search_for(first_line)[:1] or page.search_for(first_line[:14])[:1]:
                boxes.append({"kind": kind, "x": rect.x0 / width, "y": rect.y0 / height, "w": rect.width / width, "h": rect.height / height})
        result[f"{spec['file']}#{spec['page']}"] = {"image": f"evidence/specs/{name}", "boxes": boxes, "ratio": height / width}
    return result


def build_demo(records: list[dict], specs: list[dict], labels: list[dict]) -> Path:
    evidence = DEMO / "evidence"
    if evidence.exists():
        shutil.rmtree(evidence)
    spec_images = _render_spec_pages(specs, evidence / "specs")
    (evidence / "labels").mkdir(parents=True)
    for label in labels:
        shutil.copy(config.LABEL_DIR / label["file"], evidence / "labels" / label["file"])

    payload = {
        "records": records,
        "rules": load_rules(),
        "cn_reference": load_cn_reference(),
        "spec_images": spec_images,
        "model": config.MODEL,
    }
    (DEMO / "data.js").write_text("window.EPR_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n", encoding="utf-8")
    return DEMO
