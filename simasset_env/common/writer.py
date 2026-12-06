"""summary.csv / timeseries.csv / meta.json 저장 (공통규약 v4, 7장)"""
from __future__ import annotations

import csv
import json
import platform
import subprocess
import sys
from pathlib import Path

import mujoco

from common.version import stamp

# 공통규약 v4 7장 [결정] 2026-11-23: common_version, common_hash 도장 열 2개 포함 13열
SUMMARY_COLS = ["run_id", "common_version", "common_hash", "asset_id", "asset_sha256", "test",
                "material", "condition", "seed", "status", "metric", "value", "unit"]


# 공통규약 v4 7장 [결정] 2026-11-17
STATUSES = ("ok", "unsettled", "diverged", "missing_inertial", "not_applicable", "error")


def run_dir(root, test, asset_id, material, seed, condition="base") -> Path:
    # 공통규약 v4 7장 [결정]: results/{test}/{asset_id}/{material}_{condition}_seed{n}/
    # 조건이 하나뿐인 검사는 condition 에 "base" 를 씁니다.
    return Path(root) / test / asset_id / f"{material}_{condition}_seed{seed}"


def write_summary(path, base: dict, status: str, metrics: list[tuple]):
    """metrics: [(metric, value, unit), ...] 값 하나가 줄 하나 (세로 형식)."""
    if status not in STATUSES:
        raise ValueError(f"알 수 없는 status: {status}")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(SUMMARY_COLS)
        if not metrics:
            metrics = [("none", "", "")]
        st = stamp()
        for metric, value, unit in metrics:
            if isinstance(value, float):
                value = f"{value:.6g}"
            w.writerow([base["run_id"], st["common_version"], st["common_hash"],
                        base["asset_id"], base["asset_sha256"], base["test"],
                        base["material"], base["condition"], base["seed"], status,
                        metric, value, unit])


def write_timeseries(path, cols: list[str], rows: list[list]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([f"{x:.6g}" if isinstance(x, float) else x for x in r])


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        return ""


def git_dirty():
    """커밋하지 않은 수정이 있으면 True (공통규약 v4 7장). git 저장소가 아니면 None."""
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"],
                                      stderr=subprocess.DEVNULL, text=True)
        return bool(out.strip())
    except Exception:
        return None


def env_meta() -> dict:
    return {**stamp(), "mujoco": mujoco.__version__,
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "os": f"{platform.system()} {platform.release()}",
            "git_commit": git_commit(), "git_dirty": git_dirty()}


def write_meta(path, meta: dict):
    Path(path).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
