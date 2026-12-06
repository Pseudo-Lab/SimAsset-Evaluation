"""settle, drop, spin 이 같이 쓰는 도우미 (검사환경 공통규약 v4 기준)

검사 코드마다 반복되는 부분만 모았습니다.
  - RunResult           : 실행 1회 결과 (공통규약 9장의 run() 반환값)
  - start_run()         : run_id, 결과 폴더, summary 기본 열, meta 공통 항목
  - load_or_record()    : 에셋 불러오기. 실패하면 missing_inertial / error 를 기록하고 None
  - perturb()           : seed 별 기울기 ±2°, 위치 ±1 mm 흔들기 (규약 5장)
  - asset_meta()        : meta.json 의 asset 항목
  - pct_diag()          : mm 지표의 바운딩박스 대각선 대비 % (규약 6장)
"""
from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from pathlib import Path

import mujoco
import numpy as np

from common.load_asset import MissingInertialError, build_model, sha256_of
from common.metrics import TS_UNITS
from common.writer import env_meta, run_dir, write_meta, write_summary


SAMPLES_DIR = Path(__file__).resolve().parents[1] / "assets" / "samples"


def asset_id_of(asset_path: str | Path) -> str:
    """결과에 붙일 asset_id 를 정합니다.

    버킷 구조 assets/{asset_id}/ 아래 에셋은 그 폴더 이름을 씁니다. Palatial 은 XML 이
    모두 model.xml 이라 파일 이름을 쓰면 결과가 겹칩니다(이슈 #22).
    단, 파일 이름이 폴더 이름으로 시작하면(변환 도구가 만든 {asset_id}.xml, {asset_id}_sim.xml)
    파일 이름을 씁니다. 그래야 원본 폴더 안의 _sim 변형본이 원본과 다른 이름이 됩니다.
    하네스 샘플(assets/samples/*.xml)과 그 밖의 파일은 지금처럼 XML 파일 이름을 씁니다.

    common/ 이 아니라 tests/ 에 둡니다. common/ 을 고치면 common_hash 가 바뀌어, 물리 계산이 같은
    기존 결과와도 비교할 수 없게 되기 때문입니다 (공통규약 v4 7장).
    """
    p = Path(asset_path).resolve()
    if p.parent == SAMPLES_DIR.resolve():
        return p.stem
    for d in p.parents:
        if d.parent.name == "assets":
            return p.stem if p.stem.startswith(d.name) else d.name
    return p.stem


@dataclass
class RunResult:
    run_id: str
    asset_id: str
    condition: str
    seed: int
    status: str
    out_dir: str
    metrics: dict = field(default_factory=dict)
    error: str = ""


def start_run(test, asset_path, cfg, seed, material, out_root, condition="base"):
    asset_path = Path(asset_path)
    asset_id = asset_id_of(asset_path)
    run_id = f"{test}-{asset_id}-{material}-{condition}-s{seed}"
    out = run_dir(out_root, test, asset_id, material, seed, condition)
    out.mkdir(parents=True, exist_ok=True)
    base = dict(run_id=run_id, asset_id=asset_id, asset_sha256="", test=test,
                material=material, condition=condition, seed=seed)
    meta = dict(run_id=run_id, test=test, condition=condition, **env_meta(),
                timestep=cfg["timestep"], integrator=cfg["integrator"], cone=cfg["cone"],
                gravity=cfg["gravity"], seed=seed, contact_rule=cfg["contact"]["rule"],
                diverge_energy_pct=cfg["diverge_energy_pct"], perturb_cfg=cfg["perturb"],
                max_time_s=cfg["max_time_s"], settle_rule=cfg["settle"],
                timeseries_units=TS_UNITS)
    return asset_id, run_id, out, base, meta


def load_or_record(asset_path, cfg, material, materials, out, base, meta, test, seed,
                   condition="base", scene_hook=None):
    """(model, info, scene_sha) 또는 실패 시 (None, RunResult, None)."""
    rid, aid = base["run_id"], base["asset_id"]
    try:
        base["asset_sha256"] = sha256_of(asset_path)
        model, info, scene_sha = build_model(asset_path, cfg, material, materials,
                                             scene_hook=scene_hook)
        return model, info, scene_sha
    except MissingInertialError as e:
        write_summary(out / "summary.csv", base, "missing_inertial", [("note", str(e), "")])
        write_meta(out / "meta.json", {**meta, "error": str(e)})
        return None, RunResult(rid, aid, condition, seed, "missing_inertial", str(out), error=str(e)), None
    except Exception as e:
        write_summary(out / "summary.csv", base, "error", [("note", repr(e), "")])
        write_meta(out / "meta.json", {**meta, "error": traceback.format_exc()})
        return None, RunResult(rid, aid, condition, seed, "error", str(out), error=repr(e)), None


def perturb(rng, cfg):
    """기울기 ±tilt_deg (수평축 무작위), 위치 ±pos_mm (x, y). 규약 5장."""
    tilt = np.radians(cfg["perturb"]["tilt_deg"])
    pos = cfg["perturb"]["pos_mm"] / 1000.0
    phi = rng.uniform(0, 2 * np.pi)
    ang = rng.uniform(-tilt, tilt)
    q = np.zeros(4)
    mujoco.mju_axisAngle2Quat(q, np.array([np.cos(phi), np.sin(phi), 0.0]), ang)
    dpos = rng.uniform(-pos, pos, size=2)
    return q, dpos, dict(tilt_deg=float(np.degrees(ang)), axis_phi_deg=float(np.degrees(phi)),
                         dx_mm=float(dpos[0] * 1000), dy_mm=float(dpos[1] * 1000))


def asset_meta(model, info, material):
    floor_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "floor")
    floor = None
    if floor_id >= 0:
        floor = {"friction": model.geom_friction[floor_id].tolist(),
                 "solref": model.geom_solref[floor_id].tolist(),
                 "solimp": model.geom_solimp[floor_id].tolist()}
    return floor, {
        "path": info.path, "material": material, "mass_kg": info.mass,
        "n_collision_geoms": len(info.col_geoms),
        "friction": info.friction[0] if info.mu_applied is not None else info.friction,
        "friction_from": "materials.yaml" if material != "file" else "asset file",
        "friction_is_assumption": info.material_is_assumption if material != "file" else None,
        "solref": info.solref[0], "solimp": info.solimp[0], "dampratio_is_assumption": True,
        "file_contact_values_ignored": info.file_contact,
        # 규약 v4 4장 [제안]: 분해 정보는 분해 담당자가 결과와 함께 넘겨줄 때 채웁니다
        "decomposition": None}


def pct_diag(metrics: list, keys, diag_m: float) -> list:
    """mm 지표마다 바운딩박스 대각선 대비 % 를 추가합니다 (규약 6장)."""
    have = {k: v for k, v, _ in metrics}
    out = []
    for k in keys:
        v = have.get(k)
        if isinstance(v, float) and np.isfinite(v):
            out.append((k.replace("_mm", "") + "_pct_diag", v / (diag_m * 1000) * 100, "%"))
    return out


def asset_contacts(data, col: set, other_ids: dict) -> dict:
    """에셋 충돌 geom 이 다른 geom 과 닿았는지. other_ids = {"floor": gid, ...}"""
    hit = {k: 0 for k in other_ids}
    for k in range(data.ncon):
        c = data.contact[k]
        if c.geom1 in col or c.geom2 in col:
            other = c.geom2 if c.geom1 in col else c.geom1
            for name, gid in other_ids.items():
                if other == gid:
                    hit[name] = 1
    return hit
