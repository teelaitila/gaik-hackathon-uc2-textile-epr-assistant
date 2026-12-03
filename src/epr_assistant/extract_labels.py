"""Care-label photos -> fibre composition per SKU, with GAIK's VisionExtractor."""
from __future__ import annotations

import contextlib
import io

import hashlib
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .cache import cached
from .config import LABEL_DIR, MODEL, llm_config

SCHEMA_VERSION = "label-v1"

TASK = (
    "The image is a photo of a garment care label. Read only what is printed on the label. "
    "If a part is unreadable, return null for it rather than guessing."
)


class CareLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku_on_label: str | None = Field(description="Article number printed on the label, e.g. NL-1003")
    fibre_text: str | None = Field(
        description="Fibre composition lines exactly as printed, joined with ', '"
    )
    fibre_composition_en: str | None = Field(
        description=(
            "The same composition with material names in lowercase English, "
            "e.g. '95% cotton, 5% elastane'"
        )
    )
    made_in: str | None = Field(description="Country in the 'Made in' line")
    wash_temperature: str | None = Field(description="Wash temperature symbol text, e.g. '40°'")
    legibility: str = Field(description="'clear', 'partly_unreadable' or 'unreadable'")


def _requirements():
    from gaik.software_components.extractor.schema import ExtractionRequirements, FieldSpec

    return ExtractionRequirements(
        use_case_name="care_label",
        fields=[
            FieldSpec(
                field_name=name,
                field_type="str",
                description=info.description or name,
                nullable=name != "legibility",
            )
            for name, info in CareLabel.model_fields.items()
        ],
    )


def _extract_label(image: Path) -> dict:
    from gaik.software_components.vision_extractor import VisionExtractor

    extractor = VisionExtractor(api_config=llm_config(), model_provider="openai", model=MODEL, use_azure=False)
    with contextlib.redirect_stdout(io.StringIO()):
        result = extractor.extract(
            file_paths=[image],
            user_requirements=TASK,
            extraction_model=CareLabel,
            requirements=_requirements(),
        )
    data = result.data
    return data[0] if isinstance(data, list) else data


def sku_from_filename(image: Path) -> str | None:
    match = re.search(r"(NL-\d{4})", image.name)
    return match.group(1) if match else None


def extract_labels(limit: int | None = None) -> list[dict]:
    """All label photos as {sku, file, record}. LLM results are cached on disk."""
    out: list[dict] = []
    for image in sorted(LABEL_DIR.glob("*.jpg")):
        if limit is not None and len(out) >= limit:
            break
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        record = cached("labels", f"{SCHEMA_VERSION}|{MODEL}|{digest}", lambda i=image: _extract_label(i))
        out.append({"sku": sku_from_filename(image), "file": image.name, "record": record})
    return out
