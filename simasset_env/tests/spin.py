"""스핀 검사 (spin)  (검사환경 공통규약 v4 기준)

하는 일
  중력 0 (규약 2장) 에서 에셋을 바닥 1 m 위에 띄우고 한 축으로 돌립니다. 바닥에 닿지 않습니다.
  회전축은 파일에 적힌 관성이 아니라 "형상"으로 정합니다. 충돌 geom 을 균일 밀도로 보고 MuJoCo 가
  계산한 주축(관성이 가장 작은 축, 가운데 축, 가장 큰 축) 3개를 각각 condition 으로 돌립니다.

    condition       회전축
    geom_axis_min   형상 기준 관성이 가장 작은 축 (예: 길쭉한 막대의 긴 축)
    geom_axis_mid   가운데 축
    geom_axis_max   가장 큰 축

  파일의 관성이 형상과 맞으면 min, max 축 회전은 유지되고 mid 축 회전은 뒤집힙니다
  (중간축 정리. 정상 에셋도 그렇습니다). 관성이 형상과 어긋나면 min, max 축에서도 축이 벗어납니다.
  seed 마다 회전축 방향을 ±2° 흔듭니다 (규약 5장의 기울기 범위).

지표
  axis_dev_max_deg      처음 회전축(몸체에 고정된 축)이 처음 방향에서 벌어진 최대 각도 (0~180°, 뒤집히면 180°)
  axis_dev_final_deg    마지막 1 s 평균 벌어진 각도
  t_dev_10deg_s         10° 를 처음 넘은 시각 (안 넘으면 빈칸)
  expected_stable       형상 기준으로 이 축 회전이 유지되어야 하면 1 (min, max 축), 아니면 0 (mid 축).
                        관성이 같은 축이 둘이면(정사각 단면 막대 등) undefined: 정상 에셋도 축이 돌아가 비교 불가
  energy_increase_pct   운동에너지 최대 증가 (중력 0 이라 위치에너지 없음). 5% 초과면 diverged
  momentum_drift_pct    각운동량 벡터의 최대 변화율. 외력이 없으므로 0 이어야 함 (적분 오차 확인용).
                        implicitfast 2 ms 에서는 회전축이 크게 움직일 때 수 %~20% 줄어듭니다 (rk4 는 0.01% 미만).
                        축 이탈 각도 자체는 적분기를 바꿔도 1° 안팎으로 같았습니다 (2026-11-17 확인)

  원인 설명용 입력값 (참고, 결과 판정에 쓰지 않음)
  decl_vs_geom_axis_deg 같은 순위의 선언 주축과 형상 주축 사이 각도
  inertia_ratio         이 축에 대한 선언 관성 / 형상 관성 (형상 관성은 선언 질량으로 맞춘 값)
  com_offset_mm         선언 질량 중심과 형상 질량 중심 사이 거리

에셋 body 가 2개 이상(관절이 있는 에셋)이면 status=not_applicable 입니다.
"""
from __future__ import annotations

import traceback
from pathlib import Path

import mujoco
import numpy as np

from common.load_asset import COLLISION_GROUP, VISUAL_GROUP, bbox_diag
from common.metrics import TS_COLS, StateSampler, enable_energy, has_nan, total_energy
from common.writer import write_meta, write_summary, write_timeseries
from tests._base import RunResult, asset_meta, load_or_record, start_run

TEST = "spin"
CONDITIONS = ("geom_axis_min", "geom_axis_mid", "geom_axis_max")
EXTRA_COLS = ["axis_dev_deg", "omega_deg_s", "energy_rel_pct", "angmom_rel_pct"]


# ------------------------------------------------------------------ 형상 기준 관성

def _quat_to_mat(q):
    R = np.zeros(9)
    mujoco.mju_quat2Mat(R, np.asarray(q, dtype=float))
    return R.reshape(3, 3)


def geometric_inertia(asset_path):
    """충돌 geom 을 균일 밀도로 보고 계산한 질량 중심, 주관성, 주축(body 좌표).

    Returns dict(com, moments(오름차순), axes(열 = 주축, 오름차순), mass)
    """
    spec = mujoco.MjSpec.from_file(str(asset_path))
    spec.meshdir = str((Path(asset_path).resolve().parent / (spec.meshdir or "")).resolve())
    root = spec.worldbody.bodies[0]
    for g in root.geoms:
        g.group = VISUAL_GROUP if (g.contype == 0 and g.conaffinity == 0) else COLLISION_GROUP
    root.explicitinertial = False
    spec.compiler.inertiafromgeom = mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_TRUE
    spec.compiler.inertiagrouprange = [COLLISION_GROUP, COLLISION_GROUP]
    m = spec.compile()
    b = 1
    R = _quat_to_mat(m.body_iquat[b])
    order = np.argsort(m.body_inertia[b])
    return dict(com=m.body_ipos[b].copy(), moments=m.body_inertia[b][order].copy(),
                axes=R[:, order], mass=float(m.body_mass[b]))


def declared_inertia(model, body_id):
    R = _quat_to_mat(model.body_iquat[body_id])
    order = np.argsort(model.body_inertia[body_id])
    I_full = R @ np.diag(model.body_inertia[body_id]) @ R.T
    return dict(com=model.body_ipos[body_id].copy(), moments=model.body_inertia[body_id][order].copy(),
                axes=R[:, order], full=I_full)


def _axis_angle_deg(a, b):
    """두 축 사이 각도 (방향 무시, 0~90°)."""
    c = abs(float(np.dot(a, b)) / (np.linalg.norm(a) * np.linalg.norm(b)))
    return float(np.degrees(np.arccos(min(1.0, c))))


def _role_and_expectation(moments, k, degenerate_pct):
    """k 번째(0,1,2) 주축의 이름과, 형상 기준으로 회전이 유지되어야 하는지."""
    I = moments
    near = lambda a, b: abs(a - b) / max(a, b, 1e-30) * 100 < degenerate_pct
    if near(I[0], I[1]) and near(I[1], I[2]):
        return "isotropic", 1                         # 구, 정육면체: 어느 축이든 유지
    role = ("min", "mid", "max")[k]
    twins = [("min", "mid", "max")[j] for j in range(3) if j != k and near(I[k], I[j])]
    if twins:
        # 예: 단면이 정사각형인 막대의 mid 와 max. 두 축의 관성이 같으면 그 평면 안의 어느 방향이든
        # 주축이라, 정상 에셋도 몸체에 고정된 축이 천천히 돌아갑니다. 이 축 이탈은 비교에 쓰지 않습니다
        return f"{role}={twins[0]}", "undefined"
    return role, (0 if k == 1 else 1)


# ------------------------------------------------------------------ 실행

def run(asset_path, cfg: dict, seed: int, material: str = "file", materials: dict | None = None,
        out_root="results", video: bool = False, plot: bool = True) -> list[RunResult]:
    """condition 3개(형상 주축 3개)를 차례로 돌리고 RunResult 3개를 돌려줍니다."""
    return [run_one(asset_path, cfg, seed, k, material, materials, out_root, video, plot)
            for k in range(3)]


def run_one(asset_path, cfg, seed, k, material, materials, out_root, video, plot) -> RunResult:
    condition = CONDITIONS[k]
    asset_id, run_id, out, base, meta = start_run(TEST, asset_path, cfg, seed, material, out_root,
                                                  condition)
    meta.update(omega_rev_s=cfg["omega_rev_s"], start_height_m=cfg["start_height_m"],
                axis_rule="geometric principal axes of collision geoms, uniform density")
    model, info, scene_sha = load_or_record(asset_path, cfg, material, materials, out, base,
                                            meta, TEST, seed, condition)
    if model is None:
        return info

    asset_bodies = [i for i in range(model.nbody) if model.body_rootid[i] == info.body_id]
    if len(asset_bodies) > 1:
        note = f"asset has {len(asset_bodies)} bodies; spin test covers single rigid bodies only"
        write_summary(out / "summary.csv", base, "not_applicable", [("note", note, "")])
        write_meta(out / "meta.json", {**meta, "note": note})
        return RunResult(run_id, asset_id, condition, seed, "not_applicable", str(out), error=note)

    try:
        geo = geometric_inertia(asset_path)
    except Exception as e:
        write_summary(out / "summary.csv", base, "error", [("note", f"geometric inertia: {e!r}", "")])
        write_meta(out / "meta.json", {**meta, "error": traceback.format_exc()})
        return RunResult(run_id, asset_id, condition, seed, "error", str(out), error=repr(e))
    dec = declared_inertia(model, info.body_id)
    a_b = geo["axes"][:, k]                                   # 회전축 (body 좌표)
    role, expected = _role_and_expectation(geo["moments"], k, cfg["degenerate_pct"])
    I_geo_scaled = geo["moments"][k] * info.mass / geo["mass"]
    inertia_ratio = float(a_b @ dec["full"] @ a_b) / I_geo_scaled

    data = mujoco.MjData(model)
    rng = np.random.default_rng(seed)
    # 회전축 방향을 ±tilt 흔들기: 축에 수직인 무작위 방향으로 기울임
    tilt = np.radians(cfg["perturb"]["tilt_deg"])
    ang, phi = rng.uniform(-tilt, tilt), rng.uniform(0, 2 * np.pi)
    e1 = np.cross(a_b, [1.0, 0, 0] if abs(a_b[0]) < 0.9 else [0, 1.0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(a_b, e1)
    perp = np.cos(phi) * e1 + np.sin(phi) * e2
    w_dir = np.cos(ang) * a_b + np.sin(ang) * perp
    w0 = 2 * np.pi * cfg["omega_rev_s"] * w_dir
    pos_mm = cfg["perturb"]["pos_mm"] / 1000.0
    dxy = rng.uniform(-pos_mm, pos_mm, size=2)
    pert = dict(axis_tilt_deg=float(np.degrees(ang)), axis_phi_deg=float(np.degrees(phi)),
                dx_mm=float(dxy[0] * 1000), dy_mm=float(dxy[1] * 1000))

    q = info.free_qpos
    data.qpos[q:q + 3] = [dxy[0], dxy[1], cfg["start_height_m"]]
    data.qpos[q + 3:q + 7] = [1.0, 0, 0, 0]                   # body 좌표 = world 좌표로 시작
    v = info.free_dof
    data.qvel[v + 3:v + 6] = w0                               # free joint 각속도는 body 좌표
    data.qvel[v:v + 3] = -np.cross(w0, dec["com"])            # 질량 중심이 제자리에 있도록 원점 속도 보정
    mujoco.mj_forward(model, data)
    # 안전 확인 (2026-11-24): 어느 방향으로 돌아도 바닥과 min_floor_clearance_m 이상 떨어지도록.
    # 질량 중심에서 가장 먼 충돌 점까지 거리(r_max)로 판단하고, 모자라면 시작 높이만 올립니다.
    # 대각선 약 1.8 m 미만 에셋은 1 m 에서 이미 만족하므로 결과가 바뀌지 않습니다.
    from common.load_asset import collision_points_world
    com_w = data.xipos[info.body_id].copy()
    r_max = float(np.linalg.norm(collision_points_world(model, data, info) - com_w, axis=1).max())
    need = r_max + cfg.get("min_floor_clearance_m", 0.1)
    raised_m = 0.0
    if com_w[2] < need:
        raised_m = float(need - com_w[2])
        data.qpos[q + 2] += raised_m
        mujoco.mj_forward(model, data)
    pert.update(start_height_raised_m=raised_m, r_max_from_com_m=r_max)
    diag = bbox_diag(model, data, info)

    floor_meta, a_meta = asset_meta(model, info, material)
    meta.update(scene_xml_sha256=scene_sha, perturb=pert, floor=floor_meta, asset=a_meta,
                bbox_diag_mm=diag * 1000, axis_role=role, expected_stable=expected,
                spin_axis_body=a_b.tolist(), omega0_rad_s=w0.tolist(),
                geometric_inertia={"moments_scaled_to_declared_mass":
                                   (geo["moments"] * info.mass / geo["mass"]).tolist(),
                                   "axes_body_columns": geo["axes"].tolist(),
                                   "com_m": geo["com"].tolist()},
                declared_inertia={"moments": dec["moments"].tolist(),
                                  "axes_body_columns": dec["axes"].tolist(), "com_m": dec["com"].tolist()})

    sampler = StateSampler(model, info)
    warn0 = sampler.warnings(data)
    b = info.body_id
    recs = []
    if video:
        from common.recorder import ClipRecorder
        for kind in ("visual", "collision"):
            recs.append(ClipRecorder(model, cfg, out / f"clip_{kind}.mp4", kind,
                                     overlay=kind in cfg["video"].get("overlay_on", [])))
    cam_dist = max(diag * cfg["video"]["cam_dist_factor"], cfg["video"]["cam_min_dist_m"])
    cam_target = data.xipos[b].copy()

    enable_energy(model)
    mujoco.mj_forward(model, data)
    e0 = total_energy(data)
    e_max = e0
    e_limit = e0 + cfg["diverge_energy_pct"] / 100.0 * abs(e0)
    L0 = _angmom(model, data, b)

    rows, extra = [], []
    status = "ok"
    dmax = 0.0
    try:
        while data.time < cfg["max_time_s"] - 1e-9:
            s = sampler.sample(data)
            R = data.xmat[b].reshape(3, 3)
            # 0~180°. 회전축이 완전히 뒤집히면 180° 입니다
            c = float(np.clip((R @ a_b) @ a_b, -1, 1))
            dev = float(np.degrees(np.arccos(c)))
            dmax = max(dmax, dev)
            L = _angmom(model, data, b)
            rows.append(StateSampler.ts_row(s))
            extra.append([dev, float(np.degrees(np.linalg.norm(s["w"]))),
                          (total_energy(data) - e0) / abs(e0) * 100 if e0 else np.nan,
                          float(np.linalg.norm(L - L0) / np.linalg.norm(L0) * 100)])
            for r in recs:
                r.maybe_capture(data, text=f"{asset_id} | {TEST} {condition} | seed {seed}\n"
                                           f"t={data.time:5.2f}s  axis dev {dev:5.1f} deg",
                                target=cam_target, dist=cam_dist)
            mujoco.mj_step(model, data)
            if has_nan(data) or sampler.warnings(data) > warn0:
                status = "diverged"
                break
            e_max = max(e_max, total_energy(data))
            if e_max > e_limit:
                status = "diverged"
                break
    finally:
        for r in recs:
            r.close()

    E = np.asarray(extra, dtype=float)
    t = np.asarray([r[0] for r in rows])
    metrics = [("mass_kg", info.mass, "kg"), ("bbox_diag_mm", diag * 1000, "mm"),
               ("omega_rev_s", float(cfg["omega_rev_s"]), "rev/s"),
               ("axis_role", role, ""), ("expected_stable", expected, "bool"),
               ("energy_increase_pct", (e_max - e0) / abs(e0) * 100 if e0 else np.nan, "%"),
               ("decl_vs_geom_axis_deg", _axis_angle_deg(dec["axes"][:, k], a_b), "deg"),
               ("inertia_ratio", inertia_ratio, ""),
               ("com_offset_mm", float(np.linalg.norm(dec["com"] - geo["com"])) * 1000, "mm")]
    if status != "diverged" and len(E):
        last = t >= t[-1] - 1.0
        over = np.where(E[:, 0] > cfg["axis_dev_flag_deg"])[0]
        metrics += [("axis_dev_max_deg", float(E[:, 0].max()), "deg"),
                    ("axis_dev_final_deg", float(E[last, 0].mean()), "deg"),
                    ("t_dev_10deg_s", float(t[over[0]]) if len(over) else np.nan, "s"),
                    ("momentum_drift_pct", float(E[:, 3].max()), "%")]

    write_summary(out / "summary.csv", base, status, metrics)
    write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    write_timeseries(out / f"timeseries_{TEST}.csv", ["t"] + EXTRA_COLS,
                     [[r[0]] + e for r, e in zip(rows, extra)])
    write_meta(out / "meta.json", meta)
    mdict = {kk: vv for kk, vv, _ in metrics}
    if plot and rows:
        try:
            plot_run(out, t, E, mdict, asset_id, condition, seed, cfg)
        except Exception:
            traceback.print_exc()
    return RunResult(run_id, asset_id, condition, seed, status, str(out), mdict)


def _angmom(model, data, b):
    """질량 중심에 대한 각운동량 (world). 단일 body 기준."""
    Rx = data.ximat[b].reshape(3, 3)
    v = np.zeros(6)
    mujoco.mj_objectVelocity(model, data, mujoco.mjtObj.mjOBJ_BODY, b, v, 0)   # [ω, v] world
    w = v[:3]
    return Rx @ (model.body_inertia[b] * (Rx.T @ w))


# ------------------------------------------------------------------ 그래프

def plot_run(out, t, E, mdict, asset_id, condition, seed, cfg):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 1, figsize=(7.0, 4.6), sharex=True)
    c, muted, grid = "#2a78d6", "#52514e", "#e4e3df"
    axes[0].plot(t, E[:, 0], color=c, lw=1.2)
    axes[0].axhline(cfg["axis_dev_flag_deg"], color="#eb6834", ls="--", lw=1)
    axes[0].set_ylabel("spin-axis deviation [deg]", color=muted, fontsize=9)
    axes[0].set_ylim(0, 180)
    axes[1].plot(t, E[:, 2], color=c, lw=1.2, label="energy")
    axes[1].plot(t, E[:, 3], color="#8a8a86", lw=1.0, label="angular momentum")
    axes[1].set_ylabel("change from start [%]", color=muted, fontsize=9)
    axes[1].legend(fontsize=8, frameon=False)
    for ax in axes:
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.grid(True, color=grid, lw=0.6)
        ax.tick_params(labelsize=8, colors=muted)
    axes[-1].set_xlabel("t [s]   (dashed = 10 deg)", color=muted, fontsize=9)
    fmt = lambda v: f"{v:.3g}" if isinstance(v, float) else str(v)
    fig.suptitle(f"{asset_id} spin {condition} seed{seed}   expected_stable={mdict.get('expected_stable')}   "
                 f"max dev={fmt(mdict.get('axis_dev_max_deg', '-'))} deg", x=0.02, ha="left", fontsize=9)
    fig.tight_layout()
    fig.savefig(Path(out) / "plot.png", dpi=100, facecolor="#fcfcfb")
    plt.close(fig)
