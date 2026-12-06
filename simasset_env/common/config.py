"""config.yaml 을 읽어 공통값에 검사별 override 를 덮어씁니다."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

COMMON_DIR = Path(__file__).resolve().parent


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(test: str, path: Path | None = None) -> dict:
    """common 값에 tests.<test> 값을 덮어쓴 dict 를 돌려줍니다."""
    path = path or COMMON_DIR / "config.yaml"
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    cfg = _deep_merge(raw["common"], raw.get("tests", {}).get(test, {}))
    cfg["test"] = test
    return cfg


def load_materials(path: Path | None = None) -> dict:
    path = path or COMMON_DIR / "materials.yaml"
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))
