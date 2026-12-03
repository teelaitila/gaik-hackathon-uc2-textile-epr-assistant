"""Disk cache for LLM results, so reruns and demos cost no API calls."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from .config import CACHE


def cached(namespace: str, key_material: str, compute: Callable[[], Any]) -> Any:
    """Return the cached JSON value for (namespace, key_material), computing it once."""
    digest = hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:16]
    path: Path = CACHE / namespace / f"{digest}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    value = compute()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return value
