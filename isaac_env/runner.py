"""Isaac Sim 공통 실행 코드 (runner.py)

에셋 하나를 받아, 고른 검사(settle, drop, incline, spin)의 모든 condition × seed 를 Isaac Sim 한 번 켠 상태에서 돌립니다.
결과 형식은 MuJoCo 와 같습니다 (result_writer.py, 공통규약 v4 7장).

출발점: 김건동님 낙하 kit(matrix.py, 2026-12-16 Brev L4 실행 확인)를 여러 에셋·검사용으로 일반화
작성: 2026-12-22 (KST) 홍주영 + Claude / 상태: 초안. GPU에서 아직 한 번도 실행하지 않았습니다

컨테이너 안에서 (run.sh 가 대신 실행)
    ./python.sh /work/runner.py --asset D00048 --tests settle,drop

GPU 없이 계획만 확인 (Isaac 없이 실행됨, 노트북에서도 가능)
    python3 runner.py --asset D00048 --tests settle,drop --dry-run \
        --assets-csv assets.csv --assets-root ./assets --mujoco-root ./mujoco_results --out-root ./results

흐름
  1. conditions.yaml, assets.csv 읽기 → 실행 목록(검사 × condition × seed) 만들기
  2. 시작 자세: MuJoCo 기록 timeseries.csv 첫 줄 (Isaac 단독 에셋은 MuJoCo 와 같은 방식으로 직접 만듦)
  3. Isaac 시작 → 바닥(결합 방식 min/max) → 에셋 → 변형(variant) 적용 → 검사별 반복
  4. 실행마다 summary.csv / timeseries.csv / timeseries_{test}.csv / meta.json, 시드 0은 영상 프레임
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from common.geometry import origin_from_com, qmul, qnorm, rotate, ts_row  # noqa: E402
from common.mujoco_ref import read_spin, read_start  # noqa: E402
from common.settle_detect import SettleDetector  # noqa: E402
from common.spin_math import (CHECK_STEPS, CONDITIONS, check_start, compare_declared,  # noqa: E402
                              role_and_expectation, spin_start)
from result_writer import EXTRA_COLS, TS_COLS, Writer  # noqa: E402
from tests_isaac._common import pct_diag  # noqa: E402
from tests_isaac.drop import Drop  # noqa: E402
from tests_isaac.incline import (FLAT_SPOT, START_DEFAULTS, Incline, ramp_pose, slope_axes,  # noqa: E402
                                 start_on_ramp)
from tests_isaac.settle import Settle  # noqa: E402
from tests_isaac.spin import Spin  # noqa: E402

SPECS = {"settle": Settle, "drop": Drop, "incline": Incline, "spin": Spin}
ALONE = {"incline": "빗면은", "spin": "회전은"}   # 장면이나 중력이 달라 다른 검사와 함께 돌리지 않음


# ---------------------------------------------------------------- 입력

def read_assets(path) -> dict:
    with open(path, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("asset_id") and not r["asset_id"].startswith("#")]
    return {r["asset_id"]: r for r in rows}


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def parse_seeds(s: str | None, n: int) -> list[int]:
    if not s:
        return list(range(n))
    out = []
    for part in s.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def synthetic_start(seed, test, tcfg, ccfg, cond_common):
    """Isaac 단독 에셋: MuJoCo 와 같은 규칙으로 시작 자세를 만듭니다 (흔들기 ±2°, ±1 mm, 높이).

    MuJoCo 와 난수 생성 방식이 달라 같은 seed 라도 값은 같지 않습니다. 비교용이 아닙니다.
    반환: (q, dxy_m, height_m, perturb_info). 실제 원점은 Isaac 에서 바운딩박스로 계산합니다.
    """
    rng = np.random.default_rng(seed)
    p = cond_common.get("perturb", {"tilt_deg": 2.0, "pos_mm": 1.0})
    tilt = np.radians(p["tilt_deg"])
    phi = rng.uniform(0, 2 * np.pi)
    ang = rng.uniform(-tilt, tilt)
    axis = np.array([np.cos(phi), np.sin(phi), 0.0])
    q_pert = np.array([np.cos(ang / 2), *(axis * np.sin(ang / 2))])
    dxy = rng.uniform(-p["pos_mm"] / 1000, p["pos_mm"] / 1000, size=2)
    q = q_pert
    if test == "drop":
        t0 = np.radians(ccfg.get("tilt_deg", 0.0))
        q = qmul(q_pert, np.array([np.cos(t0 / 2), 0.0, np.sin(t0 / 2), 0.0]))
        h = tcfg["drop_height_m"]
    else:
        h = tcfg["place_height_m"]
    info = dict(tilt_deg=float(np.degrees(ang)), axis_phi_deg=float(np.degrees(phi)),
                dx_mm=float(dxy[0] * 1000), dy_mm=float(dxy[1] * 1000), source="isaac_synthetic")
    return qnorm(q), dxy, float(h), info


def perturb_sample(seed, p):
    """시작 자세 흔들기. synthetic_start 와 같은 규칙 (MuJoCo 와 난수 순서가 달라 값은 다름)."""
    rng = np.random.default_rng(seed)
    phi, ang = rng.uniform(0, 2 * np.pi), rng.uniform(-1, 1) * np.radians(p["tilt_deg"])
    q = np.array([np.cos(ang / 2), np.cos(phi) * np.sin(ang / 2), np.sin(phi) * np.sin(ang / 2), 0.0])
    dpos = rng.uniform(-1, 1, size=2) * p["pos_mm"] / 1000
    return q, dpos, dict(tilt_deg=float(np.degrees(ang)), axis_phi_deg=float(np.degrees(phi)),
                         d_along_mm=float(dpos[0] * 1000), d_lateral_mm=float(dpos[1] * 1000), source="isaac_synthetic")


def incline_start_isaac_only(scene, tcfg, ccfg, common, seed):
    """[미검증] Isaac 단독 에셋의 빗면 시작 자세. 평평한 바닥에서 안착시킨 자세를 빗면에 올립니다 (MuJoCo 와 같은 순서)."""
    c = {**START_DEFAULTS, **tcfg.get("start", {})}
    q0 = np.array([1.0, 0.0, 0.0, 0.0])
    points = scene.collider_points_body()
    scene.place(np.array([*FLAT_SPOT, c["start_gap_m"] - points[:, 2].min()]), q0)
    det = SettleDetector.from_cfg(common)
    s, settled = scene.sample(), None
    while s["t"] < c["pre_settle_max_s"] and settled is None:
        scene.step()
        s = scene.sample()
        settled = det.update(s["t"], float(np.linalg.norm(s["v"])), float(np.linalg.norm(s["w"])))
    q_rest = s["quat"].copy()
    scene.reset()
    q_pert, dpos, info = perturb_sample(seed, common["perturb"])
    origin, q, start = start_on_ramp(tcfg, points, q_rest, q_pert, dpos, ccfg.get("yaw_deg", 0.0))
    return origin, q, start, dict(perturb=info, rest_pose_quat=q_rest.tolist(), rest_settled=settled is not None)


START_GAP_TOL_M = 0.0005             # [제안] 이보다 크게 어긋날 때만 높이를 맞춤


def match_start_height(scene, test, tcfg, origin, q):
    """MuJoCo 와 같은 높이(충돌 형상 최저점 기준)에서 시작하게 맞춥니다.

    MuJoCo 기록에는 질량 중심 위치만 있습니다. 두 파일의 질량 중심이 다르면(예: 질량이 다른 Palatial _sim) 질량
    중심만 맞췄을 때 에셋이 바닥에 박히거나 떠서 시작합니다. 자세와 수평 위치는 그대로 두고 높이만 옮깁니다.
    반환: (body 원점, 옮긴 벡터, meta 에 남길 값)
    """
    get = getattr(scene, "exact_collider_points_body", None)
    points = get() if get else None
    none = np.zeros(3)
    if points is None:
        return origin, none, dict(checked=False, note="충돌 형상이 메시가 아니라 확인하지 않음")
    if test == "incline":
        normal = slope_axes(np.radians(tcfg["angle_deg"]))[1]
        want = {**START_DEFAULTS, **tcfg.get("start", {})}["start_gap_m"]
    else:
        normal, want = np.array([0.0, 0.0, 1.0]), tcfg["drop_height_m" if test == "drop" else "place_height_m"]
    R = np.column_stack([rotate(q, e) for e in np.eye(3)])
    gap = float(((points @ R.T + origin) @ normal).min())
    move = want - gap if abs(want - gap) > START_GAP_TOL_M else 0.0
    return origin + move * normal, move * normal, dict(checked=True, want_mm=want * 1000, com_matched_gap_mm=gap * 1000,
                                                       moved_mm=move * 1000)


def plan_jobs(args, cond, asset):
    """실행 목록. MuJoCo 기록이 필요한 에셋인데 기록이 없으면 여기서 바로 멈춥니다 (GPU 켜기 전에)."""
    isaac_only = str(asset.get("isaac_only", "0")).strip() in ("1", "true", "yes")
    seeds = parse_seeds(args.seeds, int(cond["common"]["n_seeds"]))
    jobs, missing = [], []
    for test in args.tests:
        tcfg = cond["tests"][test]
        selected = getattr(args, "condition", None)
        if selected is not None and selected not in tcfg["conditions"]:
            raise SystemExit(f"{test} 검사에 없는 조건입니다: {selected}")
        for condition, ccfg in tcfg["conditions"].items():
            if selected is not None and condition != selected:
                continue
            if selected is None and (ccfg or {}).get("default", True) is False:
                continue                                 # 설정 확인용 조건은 --condition 으로 고를 때만
            for seed in seeds:
                job = dict(test=test, condition=condition, ccfg=ccfg or {}, seed=seed, isaac_only=isaac_only)
                if not isaac_only:
                    try:
                        job["ref"] = read_start(args.mujoco_root, test, asset["mujoco_asset_id"] or asset["asset_id"],
                                                asset.get("mujoco_material") or "file", condition, seed)
                    except FileNotFoundError as e:
                        missing.append(str(e))
                        continue
                jobs.append(job)
    return jobs, missing


# ---------------------------------------------------------------- 실행 한 번

def run_job(scene, spec, job, writer, asset, asset_sha, cond, out_video: bool):
    test, condition, seed = job["test"], job["condition"], job["seed"]
    out = writer.run_dir(test, asset["asset_id"], condition, seed)
    base = writer.base(asset["asset_id"], asset_sha, test, condition, seed)
    meta_extra = dict(asset_usd=asset["usd_path"], body_prim=scene.body_path,
                      asset_materials=scene.materials, surface_combine=scene.surface_combine,
                      colliders=len(scene.colliders),
                      colliders_without_material=scene.colliders_without_material,
                      isaac_only=job["isaac_only"], condition_settings=job["ccfg"],
                      velocity_source="finite difference of COM position and orientation",
                      contact_source="net contact force > 1e-4 N")
    t_wall = time.monotonic()
    scene.reset()
    diag = scene.bbox_diag_m()

    # 시작 자세
    start_info, moved = {}, np.zeros(3)
    if job["isaac_only"] and test == "incline":
        origin, q, start_info, pre = incline_start_isaac_only(scene, cond["tests"][test], job["ccfg"],
                                                              cond["common"], seed)
        meta_extra.update(start_pose_source="isaac_synthetic", **pre)
    elif job["isaac_only"]:
        q, dxy, h, pert = synthetic_start(seed, test, cond["tests"][test], job["ccfg"], cond["common"])
        origin = np.array([dxy[0], dxy[1], 0.0])         # body 원점 수평 위치 = 흔들기만큼
        origin[2] = h - scene.lowest_z(np.zeros(3), q)   # 충돌 형상 최저점이 높이 h
        meta_extra.update(start_pose_source="isaac_synthetic", perturb=pert)
    else:
        ref = job["ref"]
        q = ref.quat
        start_info = ref.summary
        origin = origin_from_com(ref.com_m, q, scene.com_local)
        origin, moved, height = match_start_height(scene, test, cond["tests"][test], origin, q)
        meta_extra["start_height"] = height
        if moved.any():
            print("START_HEIGHT", json.dumps(dict(test=test, condition=condition, seed=seed, **height)), flush=True)
        meta_extra.update(start_pose_source="mujoco", mujoco_run_folder=str(ref.folder),
                          mujoco_run_id=ref.run_id, mujoco_status=ref.status,
                          mujoco_mass_kg=ref.mass_kg, mujoco_bbox_diag_mm=ref.bbox_diag_mm)
    scene.place(origin, q)
    s = scene.sample()
    com_start = s["com"].copy()
    spec.begin(scene, s, start_info)
    if not job["isaac_only"]:
        err_mm = float(np.linalg.norm(com_start - job["ref"].com_m - moved) * 1000)
        meta_extra["start_com_error_mm"] = err_mm
        if err_mm > 0.01:
            raise RuntimeError(f"시작 질량 중심이 MuJoCo 기록과 {err_mm:.4f} mm 다릅니다")
    # 크기 대비 % 와 jitter 반지름에 쓰는 대각선: MuJoCo 기록값이 있으면 그 값을 씀 (MuJoCo 는 놓인 자세의
    # 충돌 형상 world 바운딩박스라 자세마다 다름). Isaac 단독은 충돌 형상 바운딩박스(body 좌표)로 계산
    isaac_diag = diag
    if not job["isaac_only"] and job["ref"].bbox_diag_mm:
        diag = job["ref"].bbox_diag_mm / 1000
    meta_extra.update(bbox_diag_source="mujoco" if diag != isaac_diag else "isaac")
    meta_extra.update(start_origin_m=origin.tolist(), start_quat_wxyz=qnorm(q).tolist(),
                      isaac_mass_kg=scene.mass, isaac_com_local_m=scene.com_local.tolist(),
                      isaac_bbox_diag_mm=isaac_diag * 1000, energy_rotation_included=scene.inertia is not None)

    # 영상 (시드 0, conditions.yaml video 설정)
    vcfg = cond["video"]
    want_video = out_video and seed in vcfg["seeds"] and test in vcfg["tests"]
    frames_dir = out / "frames_visual"
    if want_video:
        frames_dir.mkdir()
        cam = vcfg["cameras"][test]
        dist = max(diag * cam["dist_factor"], cam.get("min_dist_m", 0.6))
        if test == "drop":                               # 착지 지점 (MuJoCo drop 카메라와 같은 생각)
            target = np.array([com_start[0], com_start[1], 0.35 * dist * np.tan(np.radians(22.5))])
        else:
            target = com_start.copy()
        el = np.radians(cam.get("elevation_deg", 10))
        pos = target + dist * np.array([0.0, -np.cos(el), np.sin(el)])   # -y 쪽에서 봄
        meta_extra["camera"] = dict(position=pos.tolist(), look_at=target.tolist(), note="임시 카메라. camera.py 로 교체 예정")
    print("START_POSE", json.dumps(dict(test=test, condition=condition, seed=seed,
          com_m=com_start.tolist(), quat_wxyz=qnorm(q).tolist(), video=want_video)), flush=True)
    next_frame, frame_i = 0.0, 0

    det = SettleDetector.from_cfg(cond["common"])
    e0 = scene.energy(s)
    e_max = e0
    e_limit = e0 + cond["common"]["diverge_energy_pct"] / 100.0 * abs(e0)
    rows, extra, poses = [], [], []
    status, t_contact, t_settled = "ok", None, None
    max_t = spec.max_time_s()
    try:
        if want_video:
            scene.start_camera(pos, target, vcfg["width"], vcfg["height"])
        while s["t"] < max_t - 1e-9:
            rows.append(ts_row(s["t"], s["com"], s["quat"], s["v"], s["w"], s.get("ncon", s["on_floor"]),
                               s["max_pen_mm"]))
            extra.append(spec.extra_row(s))
            poses.append([s["t"], *s["origin"].copy(), *s["quat"].copy()])
            if s["on_floor"] and t_contact is None:
                t_contact = s["t"]
            if want_video and s["t"] >= next_frame - 1e-9:   # 시뮬레이션 시간 1/fps 마다
                scene.capture(frames_dir / f"{frame_i:05d}.png")
                frame_i += 1
                next_frame = frame_i / vcfg["fps"]
            scene.step()
            s = scene.sample()
            if s["t"] == cond["common"]["physics_dt"]:
                print("FIRST_STEP", json.dumps(dict(t=s["t"], com_m=s["com"].tolist(),
                      contact_N=s["contact_N"])), flush=True)
            if not (np.all(np.isfinite(s["com"])) and np.all(np.isfinite(s["quat"]))):
                status = "diverged"
                break
            e_max = max(e_max, scene.energy(s))
            if e_max > e_limit:
                status = "diverged"
                break
            if t_contact is not None and s["t"] > spec.settle_from_s:
                t_settled = det.update(s["t"], float(np.linalg.norm(s["v"])), float(np.linalg.norm(s["w"])))
                if spec.should_stop(s["t"], t_contact, t_settled):
                    break
    finally:
        if want_video:
            scene.stop_camera()
    if status == "ok" and t_settled is None:
        status = "unsettled"

    contact = scene.contact_diagnostics() if hasattr(scene, "contact_diagnostics") else {"source": "unavailable"}
    print("CONTACT_DIAGNOSTICS", json.dumps(dict(test=test, condition=condition, seed=seed, **contact),
                                               ensure_ascii=False), flush=True)
    metrics = [("mass_kg", scene.mass, "kg"), ("bbox_diag_mm", diag * 1000, "mm"),
               ("energy_increase_pct", (e_max - e0) / abs(e0) * 100 if e0 else float("nan"), "%")]
    if test == "drop":
        metrics.insert(2, ("drop_height_mm", cond["tests"]["drop"]["drop_height_m"] * 1000, "mm"))
    metrics += spec.start_metrics()
    meta_extra.update(spec.meta())
    if status != "diverged" and rows:
        metrics += spec.analyse(rows, extra, diag, t_contact, t_settled, com_start)
        if contact["source"] == "contact_force_data":   # 관통 깊이를 실제로 읽었을 때만
            pen = np.asarray(rows, float)[:, 15]
            metrics += [("peak_pen", float(pen.max()), "mm")]
            if t_settled is not None:
                tt = np.asarray(rows, float)[:, 0]
                rest = (tt >= t_settled) & (tt <= t_settled + 0.5)
                if rest.sum() > 10:
                    metrics += [("rest_pen", float(pen[rest].mean()), "mm")]
            metrics += pct_diag(metrics, ("peak_pen", "rest_pen"), diag)
    elif status == "diverged" and test == "settle":
        metrics += [("settle_class", "diverged", ""), ("settle_class_ko", "발산", "")]

    meta_extra.update(n_steps=len(rows), video_frames=frame_i, wall_s=time.monotonic() - t_wall,
                      penetration_source=contact["source"], penetration_diagnostics=contact)
    writer.write_summary(out / "summary.csv", base, status, metrics)
    writer.write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    writer.write_timeseries(out / f"timeseries_{test}.csv", ["t", *EXTRA_COLS[test]],
                            [[r[0], *e] for r, e in zip(rows, extra)])
    # Store the actual rigid-body frame alongside, not derived from the rounded COM CSV.
    pose_file = out / "body_poses.npz"
    np.savez(pose_file, poses=np.asarray(poses, dtype=np.float64))
    meta_extra["body_poses"] = dict(file=pose_file.name, sha256=sha256_file(pose_file),
                                    columns=["t_s", "origin_x_m", "origin_y_m", "origin_z_m",
                                             "qw", "qx", "qy", "qz"])
    writer.write_meta(out / "meta.json", base, extra=meta_extra)
    return status, out


def spin_job_start(scene, job, tcfg, common):
    """회전 검사의 시작 값. 반환: (body 원점, 자세, spec.begin 에 넘길 값, meta 에 남길 값)."""
    k = CONDITIONS.index(job["condition"])
    declared = scene.authored_inertia()
    q = np.array([1.0, 0.0, 0.0, 0.0])
    if job["isaac_only"]:
        geo = scene.geometric_inertia()
        axis = geo["axes"][:, k]
        role, expected = role_and_expectation(geo["moments"], k, tcfg["degenerate_pct"])
        omega, dxy, pert = spin_start(axis, job["seed"], tcfg, common["perturb"])
        origin = np.array([*dxy, tcfg["start_height_m"]])
        com = origin + scene.com_local
        r_max = float(np.linalg.norm(scene.collider_points_body() - scene.com_local, axis=1).max())
        raised = max(0.0, r_max + tcfg["min_floor_clearance_m"] - com[2])
        origin[2] += raised
        pert.update(start_height_raised_m=raised, r_max_from_com_m=r_max)
        meta = dict(start_pose_source="isaac_synthetic", perturb=pert, axis_source="usd_colliders")
    else:
        ref = job["ref"]
        mj = read_spin(ref.folder)
        g = mj["geometric_inertia"]
        mass = ref.mass_kg or scene.mass
        geo = dict(com=np.array(g["com_m"], float), axes=np.array(g["axes_body_columns"], float),
                   moments=np.array(g["moments_scaled_to_declared_mass"], float), volume=mass)
        axis, omega = np.array(mj["spin_axis_body"], float), np.array(mj["omega0_rad_s"], float)
        role, expected = mj["axis_role"], mj["expected_stable"]
        q = ref.quat
        origin = origin_from_com(ref.com_m, q, scene.com_local)
        meta = dict(start_pose_source="mujoco", mujoco_run_folder=str(ref.folder), mujoco_run_id=ref.run_id,
                    mujoco_status=ref.status, mujoco_mass_kg=ref.mass_kg, mujoco_bbox_diag_mm=ref.bbox_diag_mm,
                    axis_source="mujoco")
    decl_vs_geom, ratio = compare_declared(geo, declared, k, scene.mass)
    start = dict(axis=axis, omega0=omega, role=role, expected=expected, decl_vs_geom=decl_vs_geom, inertia_ratio=ratio,
                 com_offset_mm=float(np.linalg.norm(scene.com_local - geo["com"])) * 1000, authored=declared is not None,
                 inertia=declared if declared is not None else scene.inertia)
    meta.update(spin_axis_body=axis.tolist(), omega0_rad_s=omega.tolist(), axis_role=role, expected_stable=expected,
                axis_rule="geometric principal axes of collision geoms, uniform density",
                inertia_authored=declared is not None,
                declared_inertia_body=None if declared is None else declared.tolist(),
                geometric_inertia=dict(moments_scaled_to_isaac_mass=(geo["moments"] * scene.mass / geo["volume"]).tolist(),
                                       axes_body_columns=geo["axes"].tolist(), com_m=geo["com"].tolist()))
    return origin, q, start, meta


def run_spin_job(scene, spec, job, writer, asset, asset_sha, cond):
    """회전 검사 한 번. 중력, 접촉, 안착이 없어 run_job 과 따로 둡니다. 영상은 --replay-from 으로 만듭니다."""
    test, condition, seed = job["test"], job["condition"], job["seed"]
    tcfg, common = cond["tests"][test], cond["common"]
    out = writer.run_dir(test, asset["asset_id"], condition, seed)
    base = writer.base(asset["asset_id"], asset_sha, test, condition, seed)
    t_wall = time.monotonic()
    scene.reset()
    origin, q, start, meta = spin_job_start(scene, job, tcfg, common)
    diag = scene.bbox_diag_m()
    ref_diag = None if job["isaac_only"] else job["ref"].bbox_diag_mm
    meta.update(asset_usd=asset["usd_path"], body_prim=scene.body_path, asset_materials=scene.materials,
                colliders=len(scene.colliders), isaac_only=job["isaac_only"], condition_settings=job["ccfg"],
                rigid_body_settings=scene.spin_settings, isaac_mass_kg=scene.mass,
                isaac_com_local_m=scene.com_local.tolist(), isaac_bbox_diag_mm=diag * 1000,
                bbox_diag_source="mujoco" if ref_diag else "isaac",
                start_origin_m=origin.tolist(), start_quat_wxyz=qnorm(q).tolist(),
                velocity_source="finite difference of COM position and orientation; first row is the commanded spin")
    diag_mm = ref_diag or diag * 1000
    omega_world = rotate(q, start["omega0"])
    scene.place(origin, q)
    scene.set_spin(omega_world)
    s = first = scene.sample()
    s["w"] = omega_world.copy()
    spec.begin(scene, s, start)
    com_start = s["com"].copy()
    rows, extra, poses = [], [], []
    status, energy_max = "ok", 0.0
    steps = round(spec.max_time_s() / common["physics_dt"])
    for i in range(steps):
        rows.append(ts_row(s["t"], s["com"], s["quat"], s["v"], s["w"], s["ncon"], s["max_pen_mm"]))
        extra.append(spec.extra_row(s))
        poses.append([s["t"], *s["origin"].copy(), *s["quat"].copy()])
        if np.isfinite(extra[-1][2]):
            energy_max = max(energy_max, extra[-1][2])
        if energy_max > common["diverge_energy_pct"]:
            status = "diverged"
            break
        if i == steps - 1:
            break
        scene.step()
        s = scene.sample()
        if not (np.all(np.isfinite(s["com"])) and np.all(np.isfinite(s["quat"]))):
            status = "diverged"
            break
        if i + 1 == CHECK_STEPS:
            meta["start_check"] = check_start(first, s, omega_world)
            print("SPIN_START", json.dumps(dict(condition=condition, seed=seed, inertia_authored=start["authored"],
                                                **meta["start_check"])), flush=True)
        if s["on_floor"]:
            raise RuntimeError("회전 중 바닥에 닿았습니다")

    metrics = [("mass_kg", scene.mass, "kg"), ("bbox_diag_mm", diag_mm, "mm"),
               ("energy_increase_pct", energy_max if start["inertia"] is not None else float("nan"), "%"),
               *spec.start_metrics()]
    if status != "diverged":
        metrics += spec.analyse(rows, extra)
    meta.update(n_steps=len(rows), video_frames=0, wall_s=time.monotonic() - t_wall,
                com_drift_mm=float(np.linalg.norm(np.array(poses[-1][1:4]) + rotate(poses[-1][4:], scene.com_local)
                                                  - com_start) * 1000))
    writer.write_summary(out / "summary.csv", base, status, metrics)
    writer.write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    writer.write_timeseries(out / f"timeseries_{test}.csv", ["t", *EXTRA_COLS[test]],
                            [[r[0], *e] for r, e in zip(rows, extra)])
    pose_file = out / "body_poses.npz"
    np.savez(pose_file, poses=np.asarray(poses, dtype=np.float64))
    meta["body_poses"] = dict(file=pose_file.name, sha256=sha256_file(pose_file),
                              columns=["t_s", "origin_x_m", "origin_y_m", "origin_z_m", "qw", "qx", "qy", "qz"])
    writer.write_meta(out / "meta.json", base, extra=meta)
    return status, out


# ---------------------------------------------------------------- 진입점

def main(argv=None):
    ap = argparse.ArgumentParser(description="Isaac Sim 공통 실행 (settle, drop, incline, spin)")
    ap.add_argument("--asset", required=True, help="assets.csv 의 asset_id")
    ap.add_argument("--tests", default="settle,drop")
    ap.add_argument("--variant", default=None, help="conditions.yaml variants (기본 native)")
    ap.add_argument("--repeat", type=int, default=None)
    ap.add_argument("--date", default=None, help="묶음 이름의 날짜 YYYYMMDD (같은 묶음에 모으려면 고정)")
    ap.add_argument("--seeds", default=None, help="예: 0-9 또는 0,3")
    ap.add_argument("--condition", help="선택한 검사에서 이 조건만 실행합니다. 기본값은 전체 조건입니다.")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--replay-from", type=Path, help="이전 물리 결과 루트에서 강체 자세만 읽어 별도 영상 생성")
    ap.add_argument("--dry-run", action="store_true", help="Isaac 없이 실행 목록과 입력만 확인")
    ap.add_argument("--conditions", default=str(HERE / "conditions.yaml"))
    ap.add_argument("--assets-csv", default="/work/assets.csv")
    ap.add_argument("--assets-root", default="/assets")
    ap.add_argument("--mujoco-root", default="/mujoco")
    ap.add_argument("--out-root", default="/results")
    args = ap.parse_args(argv)
    args.tests = [t.strip() for t in args.tests.split(",") if t.strip()]
    for t in args.tests:
        if t not in SPECS:
            raise SystemExit(f"지원하지 않는 검사: {t} (가능: {list(SPECS)})")
    alone = [t for t in args.tests if t in ALONE]
    if alone:
        if len(args.tests) > 1:
            raise SystemExit(f"{ALONE[alone[0]]} 장면이 달라 따로 돌립니다: --tests {alone[0]}")
        if not (args.no_video or args.replay_from):
            raise SystemExit(f"{ALONE[alone[0]]} --no-video 로 계산한 뒤 --replay-from 으로 영상을 만듭니다")

    writer = Writer(args.conditions, variant=args.variant, repeat=args.repeat, date=args.date, root=args.out_root)
    cond = writer.cond
    assets = read_assets(args.assets_csv)
    if args.asset not in assets:
        raise SystemExit(f"assets.csv 에 없는 asset_id: {args.asset}")
    asset = assets[args.asset]
    usd = Path(args.assets_root) / asset["usd_path"]
    if not usd.is_file():
        raise SystemExit(f"USD 파일이 없습니다: {usd}")
    asset_sha = sha256_file(usd)
    if asset.get("usd_sha256") and asset["usd_sha256"] != asset_sha:
        raise SystemExit(f"USD 해시가 assets.csv 와 다릅니다: {usd}")

    jobs, missing = plan_jobs(args, cond, asset)
    print(f"PLAN asset={args.asset} batch={writer.batch_name()} jobs={len(jobs)} missing_mujoco={len(missing)}", flush=True)
    for m in missing[:5]:
        print("MISSING", m, flush=True)
    if missing:
        raise SystemExit("MuJoCo 기록이 빠진 실행이 있어 멈춥니다. GPU 를 켜기 전에 --mujoco-root 를 확인해 주세요")
    if args.replay_from:
        if args.no_video:
            raise SystemExit("--replay-from 과 --no-video 는 함께 쓸 수 없습니다.")
        from replay import read_recording, render_recordings
        recordings = [read_recording(args.replay_from, writer, job, asset, asset_sha) for job in jobs]
        if args.dry_run:
            print("REPLAY_PLAN", len(recordings), flush=True)
            return 0
        return render_recordings(recordings, writer, asset, usd)
    if args.dry_run:
        for j in jobs:
            print("JOB", j["test"], j["condition"], j["seed"],
                  "mujoco" if not j["isaac_only"] else "synthetic", flush=True)
        return 0

    for job in jobs:
        output = writer.run_dir(job["test"], args.asset, job["condition"], job["seed"], mkdir=False)
        if output.exists():
            raise SystemExit(f"이미 있는 결과는 덮어쓰지 않습니다. 새 --out 경로를 지정하세요: {output}")

    from common import isaac_scene
    isaac_scene.start_app(cond["video"]["width"], cond["video"]["height"])
    summary = {}
    exit_code = 1
    try:
        scene = isaac_scene.Scene(cond)
        if "incline" in args.tests:
            scene.add_floor(size_m=40.0)                 # 바닥에서 멀리 미끄러지는 에셋이 떨어지지 않게
            scene.add_ramp(*ramp_pose(cond["tests"]["incline"]))
        else:
            scene.add_floor()
        scene.load_asset(usd, asset.get("body_prim") or None)
        scene.apply_variant(cond["variants"][writer.variant])
        if "spin" in args.tests:
            print("SPIN_SETTINGS", json.dumps(scene.prepare_spin(cond["tests"]["spin"])), flush=True)
        scene.add_rigid()
        print("MATERIALS", json.dumps(scene.materials, ensure_ascii=False), flush=True)
        print("SURFACE", scene.surface_combine, flush=True)
        for j in jobs:
            spec = SPECS[j["test"]](cond["tests"][j["test"]], cond["common"])
            try:
                if j["test"] == "spin":
                    st, out = run_spin_job(scene, spec, j, writer, asset, asset_sha, cond)
                else:
                    st, out = run_job(scene, spec, j, writer, asset, asset_sha, cond, not args.no_video)
            except Exception:
                traceback.print_exc()
                st = "error"
                out = writer.run_dir(j["test"], asset["asset_id"], j["condition"], j["seed"])
                (out / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                writer.write_summary(out / "summary.csv",
                                     writer.base(asset["asset_id"], asset_sha, j["test"], j["condition"], j["seed"]),
                                     "error", [])
            summary[st] = summary.get(st, 0) + 1
            print("RUN", j["test"], j["condition"], j["seed"], st, flush=True)
        # Kit의 빠른 종료는 close() 이후의 Python 코드를 실행하지 않을 수 있습니다.
        exit_code = int("error" in summary or "diverged" in summary)
        print("RESULTS", json.dumps(summary), flush=True)
    except Exception:
        traceback.print_exc()
        raise
    finally:
        isaac_scene.close_app(wait_for_replicator=not args.no_video, exit_code=exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
