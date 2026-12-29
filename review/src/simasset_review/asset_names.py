"""Shared Korean labels for reporting. Raw IDs remain the identity of a run."""
import json
from pathlib import Path
import re

_LABELS = json.loads((Path(__file__).parent / "static/meeting/asset-names.json").read_text(encoding="utf-8"))
_CODE = re.compile(r"(?:palatial_([nd]?\d+)-.+|([nd]?\d+))(?:_sim(?:_json)?)?", re.I)


def korean_name(asset: str) -> str:
    exact = _LABELS["names"].get(asset)
    if exact:
        return exact
    match = _CODE.fullmatch(asset)
    if not match:
        return ""
    return _LABELS["kr"].get((match[1] or match[2]).lower(), "")
