"""MuJoCo 결과에서 시작 자세와 기준값을 읽습니다 (numpy만 씀).

[결정] 2026-12-18: Isaac 은 평평한 바닥 안착이나 흔들기를 다시 하지 않고,
같은 asset·test·condition·seed 의 MuJoCo 가 실제로 놓은 자세를 그대로 씁니다.

MuJoCo 결과 폴더 (공통규약 v4 7장)
    {mujoco_root}/{test}/{mujoco_asset_id}/{material}_{condition}_seed{n}/
        timeseries.csv  첫 줄 = 놓은 직후(첫 step 전) 자세. x,y,z 는 질량 중심 [mm], qw~qz 는 body 자세
        summary.csv     mass_kg, bbox_diag_mm 등
        meta.json
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


MIN_QUAT_NORM = 1e-3            # 정상 회전값의 크기는 1


@dataclass
class MujocoStart:
    folder: Path
    com_m: np.ndarray           # 질량 중심 world 위치 [m]
    quat: np.ndarray            # body 자세 (w, x, y, z)
    mass_kg: float | None
    bbox_diag_mm: float | None
    status: str | None
    run_id: str | None
    summary: dict = field(default_factory=dict)


def run_folder(mujoco_root, test, asset_id, material, condition, seed) -> Path:
    return Path(mujoco_root) / test / asset_id / f"{material}_{condition}_seed{seed}"


def read_start(mujoco_root, test, asset_id, material, condition, seed) -> MujocoStart:
    d = run_folder(mujoco_root, test, asset_id, material, condition, seed)
    ts = d / "timeseries.csv"
    if not ts.is_file():
        raise FileNotFoundError(f"MuJoCo 기록이 없습니다: {ts}")
    with ts.open(encoding="utf-8") as f:
        r = csv.DictReader(f)
        row = next(r, {})
    names = ("t", "x", "y", "z", "qw", "qx", "qy", "qz")
    try:
        t0, *pose = (float(row[k]) for k in names)
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"시작 자세를 숫자로 읽지 못했습니다: {ts}") from None
    if not np.all(np.isfinite([t0, *pose])):
        raise ValueError(f"시작 시간·위치·회전값에 유한하지 않은 값이 있습니다: {ts}")
    if abs(t0) > 1e-9:
        raise ValueError(f"MuJoCo timeseries 첫 줄이 t=0 이 아닙니다 ({t0}): {ts}")
    com_m, quat = np.array(pose[:3]) / 1000.0, np.array(pose[3:])
    with np.errstate(over="ignore"):
        size = np.linalg.norm(quat)
    if not np.isfinite(size):                            # 각 성분은 유한해도 제곱합이 넘칠 수 있음
        raise ValueError(f"시작 회전값이 너무 커서 크기를 계산할 수 없습니다: {ts}")
    if size < MIN_QUAT_NORM:
        raise ValueError(f"시작 회전값의 크기가 0에 가깝습니다 ({size:.3g}): {ts}")
    quat /= size

    summ, status, run_id = {}, None, None
    sp = d / "summary.csv"
    if sp.is_file():
        with sp.open(encoding="utf-8") as f:
            for rr in csv.DictReader(f):
                status, run_id = rr.get("status"), rr.get("run_id")
                summ[rr["metric"]] = rr["value"]

    def num(k):
        try:
            return float(summ[k])
        except (KeyError, ValueError):
            return None

    return MujocoStart(d, com_m, quat, num("mass_kg"), num("bbox_diag_mm"), status, run_id, summ)


def read_meta(folder) -> dict:
    p = Path(folder) / "meta.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
