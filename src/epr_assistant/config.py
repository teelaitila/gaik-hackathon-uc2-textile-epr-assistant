"""Paths and model settings. The only place where the LLM model is chosen."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
ERP_CSV = DATA / "01_product_export" / "erp_product_export_2027.csv"
WEBSHOP_JSON = DATA / "01_product_export" / "webshop_catalog_export.json"
SPEC_DIR = DATA / "02_supplier_spec_sheets"
LABEL_DIR = DATA / "03_care_label_photos"
RULES_JSON = DATA / "04_epr_rules" / "epr_fee_rules_FI_EE.json"
CN_CSV = DATA / "04_epr_rules" / "cn_code_reference.csv"
CACHE = ROOT / "cache"
OUTPUT = ROOT / "output"

# One cheap model for everything; the shared hackathon key must not be abused.
MODEL = os.environ.get("EPR_MODEL", "gpt-6-luna")


def llm_config() -> dict:
    """GAIK provider config for OpenAI, pinned to MODEL. Reads OPENAI_API_KEY from .env."""
    from dotenv import load_dotenv
    from gaik.software_components.llm import get_llm_config

    load_dotenv(ROOT / ".env")
    return get_llm_config("openai", model=MODEL)
