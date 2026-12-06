"""공통 설정 도장: common_version, common_hash (공통규약 v4 7장 [결정] 2026-11-23)

common_version  사람이 붙이는 번호. common/VERSION 파일 첫 줄
common_hash     common/ 폴더의 코드·설정 파일 내용과 config.yaml 의 common: 부분으로 만든 지문 8자리
                tests/ 나 config.yaml 의 tests.<검사>: 를 고쳐도 바뀌지 않습니다.
비교 규칙: common_hash 가 같은 결과끼리만 비교합니다.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

import yaml

COMMON_DIR = Path(__file__).resolve().parent
_FILES = ("*.py", "*.xml", "materials.yaml")      # config.yaml 은 common: 부분만 따로 넣음


@lru_cache(maxsize=1)
def common_version() -> str:
    return (COMMON_DIR / "VERSION").read_text(encoding="utf-8").strip().splitlines()[0]


@lru_cache(maxsize=1)
def common_hash() -> str:
    h = hashlib.sha256()
    files = sorted({p for pat in _FILES for p in COMMON_DIR.glob(pat)}, key=lambda p: p.name)
    for p in files:
        h.update(p.name.encode())
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))     # 윈도우 줄바꿈 차이는 무시
    raw = yaml.safe_load((COMMON_DIR / "config.yaml").read_text(encoding="utf-8"))
    h.update(json.dumps(raw["common"], sort_keys=True, ensure_ascii=False).encode())
    h.update(common_version().encode())
    return h.hexdigest()[:8]


def stamp() -> dict:
    return {"common_version": common_version(), "common_hash": common_hash()}
