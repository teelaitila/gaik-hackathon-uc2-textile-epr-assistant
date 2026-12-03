"""Supplier spec sheets (PDF, four languages) -> one verified record per page.

GAIK components used:
- PyMuPDFParser: local text extraction (the PDFs have a text layer, no OCR needed)
- DataExtractor: schema-based extraction with a hand-written Pydantic model
- SourceTracing: every value comes with a verbatim quote that is checked
  against the page text without an LLM, giving a verified / check verdict
"""
from __future__ import annotations

import contextlib
import io

import re
import warnings
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .cache import cached
from .config import MODEL, SPEC_DIR, llm_config

SCHEMA_VERSION = "spec-v1"

TASK = (
    "The text is one page of a textile supplier's product specification sheet. It can be "
    "in English, Finnish, Estonian or German. Extract the fields for the single product on "
    "the page. Copy *_text fields verbatim from the page, including units and any "
    "qualifiers such as '/ pair', '/ shoe', '/ 5 kpl pakkaus' or 'g/m²'. Use null when "
    "the page gives no value (for example a dash)."
)


class SpecSheet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(description="Retailer article number, e.g. NL-1004")
    description: str | None = Field(description="Product description, verbatim")
    fibre_composition_text: str | None = Field(
        description="Fibre / material composition exactly as written, all components"
    )
    fibre_composition_en: str | None = Field(
        description=(
            "The same composition with material names translated to lowercase English "
            "(cotton, wool, linen, polyester, polyamide, acrylic, elastane, viscose, silk, "
            "leather, rubber, polyurethane foam, EVA). Keep percentages and component "
            "labels, e.g. '70% wool, 30% polyamide' or 'Shell: 100% polyamide; Padding: "
            "100% polyester, padding 180 g'"
        )
    )
    net_weight_text: str | None = Field(
        description="Net weight exactly as written, with unit and any per-pack/per-pair/per-m² qualifier"
    )
    customs_code_text: str | None = Field(description="HS / CN customs code exactly as written")
    country_of_origin: str | None = Field(description="Country of origin")
    durability_text: str | None = Field(description="Durability test line exactly as written")
    packaging_text: str | None = Field(description="Packaging line exactly as written")
    note: str | None = Field(description="Any additional note or remark on the page, verbatim")


def _requirements():
    from gaik.software_components.extractor.schema import ExtractionRequirements, FieldSpec

    return ExtractionRequirements(
        use_case_name="supplier_spec_sheet",
        fields=[
            FieldSpec(
                field_name=name,
                field_type="str",
                description=info.description or name,
                nullable=name != "sku",
            )
            for name, info in SpecSheet.model_fields.items()
        ],
    )


def pdf_pages(pdf: Path) -> list[str]:
    """Text of each page, via GAIK's PyMuPDFParser."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from gaik.software_components.parsers import PyMuPDFParser

        text = PyMuPDFParser().parse_pdf(str(pdf), page_markers=True)
    parts = re.split(r"^\[Page (\d+)\]\s*$", text, flags=re.M)
    pages = [parts[i + 1].strip() for i in range(1, len(parts), 2)]
    return [p for p in pages if p]


def _extract_page(page_text: str) -> dict:
    from gaik.software_components.extractor import DataExtractor
    from gaik.software_components.source_tracing import SourceTracing

    tracing = SourceTracing()
    task = tracing.augment(SpecSheet, TASK, source="text")
    extractor = DataExtractor(config=llm_config(), model=MODEL)
    with contextlib.redirect_stdout(io.StringIO()):  # the extractor prints progress banners
        results = extractor.extract(
            extraction_model=task.model,
            requirements=_requirements(),
            user_requirements=task.prompt,
            documents=[page_text],
        )
    clean, report = tracing.check_text(results, [page_text])
    return {"record": clean[0], "trace": report.to_dict()}


def extract_spec_sheets(limit: int | None = None) -> list[dict]:
    """All spec pages as {record, trace, file, page, text}. LLM results are cached on disk."""
    out: list[dict] = []
    for pdf in sorted(SPEC_DIR.glob("*.pdf")):
        for page_no, text in enumerate(pdf_pages(pdf), start=1):
            if limit is not None and len(out) >= limit:
                return out
            result = cached("specs", f"{SCHEMA_VERSION}|{MODEL}|{text}", lambda t=text: _extract_page(t))
            out.append({**result, "file": pdf.name, "page": page_no, "text": text})
    return out
