"""빗면 검사 (incline) v3 (검사환경 공통규약 v3 기준)  담당: 홍주영

방식 B (고정 각도에서 가속도 재기, 운동 마찰 확인)
  45° 빗면에 에셋을 놓고 놓아 줍니다. 빗면 방향 속도에 직선을 맞춰 가속도 a 를 구하고
      μ_k = (g sinθ − a) / (g cosθ)
  로 역산해 파일의 μ 와 비교합니다. 빗면을 내려온 뒤에는 바닥(z=0)에서 멈출 때까지 기록합니다.
  바닥에서는 감속도로 μ 를 한 번 더 역산하고 (μ = −a/g), 미끄러져 간 거리(run-out)를 잽니다.

장면
  바닥 plane 은 공통 scene.xml 그대로 (z=0). 빗면은 이 검사만 쓰는 고정 box 입니다.
  빗면 표면의 아래 끝(foot)이 원점에서 바닥과 만나고, 내리막은 +x 방향입니다.
      d = (cosθ, 0, −sinθ)   빗면 방향 (내리막)
      n = (sinθ, 0,  cosθ)   빗면 법선

예측 (파일 값만으로)
  미끄러짐: tanθ > μ 이면 미끄러짐. 예측 가속도 a = g(sinθ − μ cosθ)
  넘어짐  : 놓은 자세에서 질량중심과 아래쪽 받침 모서리로 넘어짐 각도를 계산. 45° 보다 작고
            미끄러짐 각도(atan μ)보다 작으면 toppling, 1° 미만이면 rolling 으로 예측
"""
from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from pathlib import Path

import mujoco
import numpy as np

from common.load_asset import (MissingInertialError, bbox_diag, build_model,
                               collision_points_world, sha256_of)
from common.metrics import (TS_COLS, TS_UNITS, StateSampler, enable_energy, has_nan,
                            linear_fit_slope, total_energy)
from common.settle import SettleDetector
from common.writer import env_meta, run_dir, write_meta, write_summary, write_timeseries
from tests._base import asset_id_of

TEST = "incline"
EXTRA_COLS = ["s_along_mm", "h_normal_mm", "tilt_deg", "v_contact_mm_s", "on_ramp", "on_floor"]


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


# ------------------------------------------------------------------ 장면

def slope_axes(theta):
    d = np.array([np.cos(theta), 0.0, -np.sin(theta)])
    n = np.array([np.sin(theta), 0.0, np.cos(theta)])
    return d, n


def ramp_hook(cfg):
    """scene spec 에 빗면 box 를 추가하는 함수를 돌려줍니다."""
    th = np.radians(cfg["angle_deg"])
    r = cfg["ramp"]
    L, W, T = r["length_m"], r["width_m"], r["thickness_m"]
    d, n = slope_axes(th)
    center = -(L / 2) * d - (T / 2) * n          # 표면 아래 끝이 원점

    def hook(spec):
        tex = r.get("texture")
        if tex:   # 빗면 무늬: 바닥과 구분되는 푸른색 저대비 체커. 한 칸 = cell_m (texuniform 에서 texrepeat = 1/칸)
            spec.add_texture(name="ramp_tex", type=mujoco.mjtTexture.mjTEXTURE_2D,
                             builtin=mujoco.mjtBuiltin.mjBUILTIN_CHECKER,
                             rgb1=tex["rgb1"], rgb2=tex["rgb2"], width=256, height=256)
            mat = spec.add_material(name="ramp_mat", texuniform=True,
                                    texrepeat=[1.0 / tex["cell_m"]] * 2)
            mat.textures[mujoco.mjtTextureRole.mjTEXROLE_RGB] = "ramp_tex"
        else:
            spec.add_material(name="ramp_mat", rgba=[0.55, 0.60, 0.68, 1.0])
        spec.worldbody.add_geom(
            name="ramp", type=mujoco.mjtGeom.mjGEOM_BOX, size=[L / 2, W / 2, T / 2],
            pos=center.tolist(), quat=[np.cos(th / 2), 0.0, np.sin(th / 2), 0.0],
            friction=list(r["friction"]), solref=list(cfg["contact"]["solref"]),
            solimp=list(cfg["contact"]["solimp"]),
            material="ramp_mat", group=0, priority=0, condim=3)
    return hook


def _perturb(rng, cfg):
    tilt = np.radians(cfg["perturb"]["tilt_deg"])
    pos = cfg["perturb"]["pos_mm"] / 1000.0
    phi = rng.uniform(0, 2 * np.pi)
    ang = rng.uniform(-tilt, tilt)
    q = np.zeros(4)
    mujoco.mju_axisAngle2Quat(q, np.array([np.cos(phi), np.sin(phi), 0.0]), ang)
    dpos = rng.uniform(-pos, pos, size=2)
    return q, dpos, dict(tilt_deg=float(np.degrees(ang)), axis_phi_deg=float(np.degrees(phi)),
                         d_along_mm=float(dpos[0] * 1000), d_lateral_mm=float(dpos[1] * 1000))


FLAT_SPOT = np.array([3.0, 0.0])                     # 빗면에서 먼 평평한 자리 (내리막 쪽 바닥)


def settle_flat(model, data, info, cfg):
    """평평한 바닥에서 먼저 안착시켜 에셋이 스스로 고르는 자세(rest pose)를 얻습니다.

    Returns (q_rest, support_body, t_settle). support_body 는 바닥 접촉점의 body 좌표.
    """
    from common.load_asset import place_asset
    place_asset(model, data, info, [1, 0, 0, 0], FLAT_SPOT, cfg["start_gap_m"])
    sampler = StateSampler(model, info)
    det = SettleDetector.from_cfg(cfg)
    t_set = None
    while data.time < cfg["pre_settle_max_s"] and t_set is None:
        mujoco.mj_step(model, data)
        x = sampler.sample(data)
        t_set = det.update(data.time, np.linalg.norm(x["v"]), np.linalg.norm(x["w"]))
    x = sampler.sample(data)
    b = info.body_id
    R, p = data.xmat[b].reshape(3, 3), data.xpos[b]
    pts = x["contact_pts"] if x["contact_pts"] is not None else np.zeros((0, 3))
    support_body = (pts - p) @ R                     # world → body
    q_rest = data.qpos[info.free_qpos + 3:info.free_qpos + 7].copy()
    mujoco.mj_resetData(model, data)
    return q_rest, support_body, t_set


def place_on_ramp(model, data, info, cfg, q_rest, q_pert, dpos, yaw_deg=0.0):
    """rest pose 를 빗면 법선 둘레로 yaw_deg 돌리고, 빗면 각도만큼 기울여 표면에서 gap 위에 놓습니다.

    출발 위치 (2026-11-24): 에셋의 가장 아래쪽 점이 빗면 아래 끝에서 경사 방향으로 travel 만큼 떨어진 곳.
        travel = clamp(travel_body_mult x 경사 방향 몸길이, travel_min_m, 빗면 길이 - 몸길이 - 여유)
    Returns dict(travel_m, body_len_m, travel_clamped)
    """
    th = np.radians(cfg["angle_deg"])
    d, n = slope_axes(th)
    q_slope = np.array([np.cos(th / 2), 0.0, np.sin(th / 2), 0.0])
    yaw = np.radians(yaw_deg)
    q_yaw = np.array([np.cos(yaw / 2), 0.0, 0.0, np.sin(yaw / 2)])   # 평평한 바닥에서 z 축 둘레 = 빗면 법선 둘레
    q0, q1, q = np.zeros(4), np.zeros(4), np.zeros(4)
    mujoco.mju_mulQuat(q0, q_pert, q_rest)
    mujoco.mju_mulQuat(q1, q_yaw, q0)
    mujoco.mju_mulQuat(q, q_slope, q1)
    a = info.free_qpos
    data.qpos[a:a + 3] = 0.0
    data.qpos[a + 3:a + 7] = q
    data.qvel[info.free_dof:info.free_dof + 6] = 0.0
    mujoco.mj_forward(model, data)
    pts = collision_points_world(model, data, info, lowest_dir=n)
    u = -(pts @ d)                                  # foot 에서 위쪽으로 잰 빗면 방향 거리
    h = pts @ n                                     # 빗면 표면에서의 높이
    r = cfg["ramp"]
    L = r["length_m"]
    body_len = float(u.max() - u.min())
    travel_max = L - body_len - cfg["start_margin_m"]
    if travel_max <= 0:
        raise ValueError("에셋이 빗면보다 깁니다. ramp.length_m 을 늘리세요")
    want = max(r.get("travel_min_m", 0.3), r.get("travel_body_mult", 5.0) * body_len)
    travel = min(want, travel_max)
    shift = (-(travel - u.min()) + dpos[0]) * d \
        + (cfg["start_gap_m"] - h.min()) * n + np.array([0, dpos[1], 0])
    data.qpos[a:a + 3] += shift
    mujoco.mj_forward(model, data)
    return dict(travel_m=float(travel), body_len_m=body_len, travel_clamped=bool(want > travel_max))


def predict(model, data, info, mu, cfg, support_body):
    """놓은 자세에서 파일 값만으로 운동을 예측합니다.

    받침점은 평평한 바닥 안착 때의 접촉점을 빗면 위 자세로 옮긴 것입니다.
    """
    th = np.radians(cfg["angle_deg"])
    d, n = slope_axes(th)
    g = float(np.linalg.norm(cfg["gravity"]))
    b = info.body_id
    R, p = data.xmat[b].reshape(3, 3), data.xpos[b]
    support = support_body @ R.T + p
    com = data.xipos[b]
    if len(support) == 0:
        th_tip, lever, com_h = np.nan, np.nan, np.nan
    else:
        lever = float((support @ d).max() - com @ d)     # 질량중심에서 내리막쪽 받침 모서리까지
        com_h = float(com @ n - (support @ n).mean())
        th_tip = float(np.degrees(np.arctan2(max(lever, 0.0), com_h)))
    th_slide = float(np.degrees(np.arctan(mu))) if mu is not None else np.nan
    # 고정 각도에서 갑자기 놓을 때의 판정
    #   미끄러지는 경우 (tanθ > μ): 바닥 마찰력 μN 이 질량중심 아래에서 앞으로 넘기는 힘을 만듦
    #                              → μ > lever/높이 이면 미끄러지면서 앞으로 넘어짐
    #   멈춰 있는 경우 (tanθ ≤ μ): tanθ > lever/높이 이면 넘어짐
    tan_th = np.tan(th)
    tip_ratio = np.tan(np.radians(th_tip)) if not np.isnan(th_tip) else np.nan
    if np.isnan(th_tip):
        mode = "unknown"
    elif th_tip < 1.0:
        mode = "rolling"
    elif mu is not None and tan_th > mu:
        mode = "toppling" if mu > tip_ratio else "sliding"
    else:
        mode = "toppling" if tan_th > tip_ratio else "static"
    a_pred = g * (np.sin(th) - mu * np.cos(th)) if mu is not None else np.nan
    return dict(theta_slide=th_slide, theta_tip=th_tip, lever_mm=lever * 1000, com_h_mm=com_h * 1000,
                mode_pred=mode, accel_pred=float(a_pred))


# 예측 가속도가 이 값(m/s²)보다 작으면 accel_err_pct 를 nan 으로 둡니다 (이슈 #30).
# tanθ = μ (예: 45°, μ = 1.0) 이면 예측 가속도가 0 이고, 부동소수점에 따라 정확히 0(나누기 오류)이나
# 1e-15 수준(수십조 % 의 의미 없는 값)이 됩니다.
ACCEL_PRED_EPS = 1e-6


def _classify(win: dict, rules: dict) -> tuple[str, float]:
    """빗면 위 구간의 운동 모드 (경험적 기준, [제안]).

    slip_ratio = 접촉점 속도 / 질량중심 속도. 미끄러지면 1 근처, 구르거나 넘어지면 0 근처.
    구름과 넘어짐은 빗면 법선 방향 질량중심 높이로 나눕니다 (구르면 그대로, 넘어지면 올라감).
    """
    ok = (win["speed"] > 1e-3) & ~np.isnan(win["v_contact"])
    slip = float(np.mean(win["v_contact"][ok]) / np.mean(win["speed"][ok])) if ok.sum() > 3 else np.nan
    slipping = np.isnan(slip) or slip >= rules["slip_ratio_min"]
    if slipping and win["max_tilt"] < rules["slide_max_rot_deg"]:
        return "sliding", slip
    if not slipping and win["h_range_mm"] < max(1.0, rules["roll_max_com_rise_pct"] / 100 * win["diag_mm"]):
        return "rolling", slip
    if win["max_tilt"] >= rules["topple_min_tilt_deg"]:
        return "toppling", slip
    if slipping:
        return "sliding", slip
    return "toppling", slip


# ------------------------------------------------------------------ 실행 1회

def run(asset_path, cfg: dict, seed: int, material: str = "file", materials: dict | None = None,
        out_root="results", video: bool = False, plot: bool = True) -> list[RunResult]:
    """condition 마다(base, yaw90) 한 번씩 돌리고 RunResult 목록을 돌려줍니다."""
    conds = cfg.get("yaw_conditions") or {"base": 0.0}
    return [run_one(asset_path, cfg, seed, c, float(y), material, materials, out_root, video, plot)
            for c, y in conds.items()]


def run_one(asset_path, cfg: dict, seed: int, condition: str, yaw_deg: float, material: str = "file",
            materials: dict | None = None, out_root="results", video: bool = False,
            plot: bool = True) -> RunResult:
    asset_path = Path(asset_path)
    asset_id = asset_id_of(asset_path)
    run_id = f"{TEST}-{asset_id}-{material}-{condition}-s{seed}"
    out = run_dir(out_root, TEST, asset_id, material, seed, condition)
    out.mkdir(parents=True, exist_ok=True)
    base = dict(run_id=run_id, asset_id=asset_id, asset_sha256="", test=TEST,
                material=material, condition=condition, seed=seed)
    meta = dict(run_id=run_id, test=TEST, **env_meta(), timestep=cfg["timestep"],
                integrator=cfg["integrator"], cone=cfg["cone"], gravity=cfg["gravity"], seed=seed,
                contact_rule=cfg["contact"]["rule"], diverge_energy_pct=cfg["diverge_energy_pct"],
                condition=condition, yaw_deg=yaw_deg, angle_deg=cfg["angle_deg"], ramp=cfg["ramp"],
                start_gap_m=cfg["start_gap_m"], perturb_cfg=cfg["perturb"], timeseries_units=TS_UNITS)

    try:
        base["asset_sha256"] = sha256_of(asset_path)
        model, info, scene_sha = build_model(asset_path, cfg, material, materials,
                                             scene_hook=ramp_hook(cfg))
    except MissingInertialError as e:
        write_summary(out / "summary.csv", base, "missing_inertial", [("note", str(e), "")])
        write_meta(out / "meta.json", {**meta, "error": str(e)})
        return RunResult(run_id, asset_id, condition, seed, "missing_inertial", str(out), error=str(e))
    except Exception as e:
        write_summary(out / "summary.csv", base, "error", [("note", repr(e), "")])
        write_meta(out / "meta.json", {**meta, "error": traceback.format_exc()})
        return RunResult(run_id, asset_id, condition, seed, "error", str(out), error=repr(e))

    data = mujoco.MjData(model)
    g = float(np.linalg.norm(cfg["gravity"]))
    th = np.radians(cfg["angle_deg"])
    d, n = slope_axes(th)
    rng = np.random.default_rng(seed)
    q_pert, dpos, pert = _perturb(rng, cfg)
    q_rest, support_body, t_rest = settle_flat(model, data, info, cfg)
    mu = info.mu_applied
    try:
        # 예측은 파일의 성질이므로 흔들지 않은 자세로 계산하고, 실행은 흔든 자세로 합니다
        place_on_ramp(model, data, info, cfg, q_rest, np.array([1.0, 0, 0, 0]), np.zeros(2), yaw_deg)
        pred = predict(model, data, info, mu, cfg, support_body)
        start = place_on_ramp(model, data, info, cfg, q_rest, q_pert, dpos, yaw_deg)
    except ValueError as e:
        write_summary(out / "summary.csv", base, "error", [("note", str(e), "")])
        return RunResult(run_id, asset_id, condition, seed, "error", str(out), error=str(e))
    diag = bbox_diag(model, data, info)
    ramp_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "ramp")
    floor_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "floor")
    col = set(info.col_geoms)

    meta.update(scene_xml_sha256=scene_sha, perturb=pert,
                floor={"friction": model.geom_friction[floor_id].tolist(),
                       "solref": model.geom_solref[floor_id].tolist(),
                       "solimp": model.geom_solimp[floor_id].tolist()},
                asset={"path": info.path, "material": material, "mass_kg": info.mass,
                       "n_collision_geoms": len(info.col_geoms),
                       "friction": info.friction[0] if info.mu_applied is not None else info.friction,
                       "friction_from": "materials.yaml" if material != "file" else "asset file",
                       "friction_is_assumption": info.material_is_assumption if material != "file" else None,
                       "solref": info.solref[0], "solimp": info.solimp[0],
                       "dampratio_is_assumption": True,
                       "file_contact_values_ignored": info.file_contact,
                       "decomposition": None},
                prediction=pred, rest_pose_quat=q_rest.tolist(), start=start,
                rest_settled=t_rest is not None)

    sampler = StateSampler(model, info)
    warn0 = sampler.warnings(data)
    recs = []
    if video:
        from common.recorder import ClipRecorder
        for kind in ("visual", "collision"):
            recs.append(ClipRecorder(model, cfg, out / f"clip_{kind}.mp4", kind,
                                     overlay=kind in cfg["video"].get("overlay_on", [])))
    vcfg = cfg["video"]
    if vcfg.get("cam_follow"):
        # 에셋을 옆에서 따라가는 카메라. 거리는 에셋 크기에 비례 (영상마다 에셋이 비슷한 크기로 보임)
        cam_dist = max(diag * vcfg["cam_follow_dist_factor"], vcfg["cam_min_dist_m"])
        # 질량 중심이 아니라 충돌 형상의 바운딩박스 가운데를 따라갑니다. 질량 중심을 잘못 적은 에셋은
        # 질량 중심이 형상 밖(바닥 아래 등)에 있을 수 있어서, 화면에 보이는 형상을 기준으로 합니다.
        _b = info.body_id
        _pts = collision_points_world(model, data, info)
        _R0 = data.xmat[_b].reshape(3, 3)
        geo_off_body = _R0.T @ ((_pts.max(0) + _pts.min(0)) / 2 - data.xpos[_b])
        geo_center = lambda: data.xpos[_b] + data.xmat[_b].reshape(3, 3) @ geo_off_body
        cam_target = geo_center().copy()
    else:
        cam_target = np.array(vcfg["cam_fixed_target"], dtype=float)
        cam_dist = float(vcfg["cam_fixed_dist_m"])
    enable_energy(model)
    mujoco.mj_forward(model, data)
    e0 = total_energy(data)                          # 빗면 위에 놓은 순간, 위치에너지 기준 z=0
    e_max = e0
    e_limit = e0 + cfg["diverge_energy_pct"] / 100.0 * abs(e0)

    a = info.free_qpos
    R0 = data.xmat[info.body_id].reshape(3, 3).copy()
    up_body = R0.T @ n                               # 처음에 빗면 법선이던 몸체 축
    com0 = data.xipos[info.body_id].copy()
    rows, extra = [], []
    status = "ok"
    det = SettleDetector.from_cfg(cfg)
    t_settled = None
    t_land = None
    t_first_ramp = None

    while data.time < cfg["max_time_s"]:
        s = sampler.sample(data)
        on_ramp = on_floor = 0
        for k in range(data.ncon):
            c = data.contact[k]
            if c.geom1 in col or c.geom2 in col:
                other = c.geom2 if c.geom1 in col else c.geom1
                on_ramp |= int(other == ramp_id)
                on_floor |= int(other == floor_id)
        if on_ramp and t_first_ramp is None:
            t_first_ramp = data.time
        if on_floor and t_land is None:
            t_land = data.time
        up_now = data.xmat[info.body_id].reshape(3, 3) @ up_body
        ref = n if t_land is None else np.array([0, 0, 1.0])
        tilt = float(np.degrees(np.arccos(np.clip(up_now @ ref, -1, 1))))
        # 접촉점 속도에서 접촉면 법선 성분을 뺀 값 (미끄럼 속도)
        surf_n = n if (on_ramp and not on_floor) else np.array([0.0, 0.0, 1.0])
        if s["v_contact"] is not None:
            vc = s["v_contact"] - (s["v_contact"] @ surf_n) * surf_n
            vcp = float(np.linalg.norm(vc)) * 1000
        else:
            vcp = np.nan
        rows.append(StateSampler.ts_row(s))
        extra.append([float((s["com"] - com0) @ d) * 1000, float(s["com"] @ n) * 1000, tilt, vcp,
                      on_ramp, on_floor])
        if recs:
            txt = (f"{asset_id} | {TEST} {condition} | seed {seed}\n"
                   f"t={data.time:5.2f}s")
            if vcfg.get("cam_follow"):
                cam_target += vcfg["cam_follow_gain"] * (geo_center() - cam_target)
            for r in recs:
                r.maybe_capture(data, text=txt, target=cam_target.copy(), dist=cam_dist, tilt_rad=0.0)

        mujoco.mj_step(model, data)
        if has_nan(data) or sampler.warnings(data) > warn0:
            status = "diverged"
            break
        e_max = max(e_max, total_energy(data))
        if e_max > e_limit:
            status = "diverged"
            break
        s2 = sampler.sample(data)
        if data.time > 0.2:                          # 놓자마자의 정지 상태를 안착으로 보지 않음
            t_settled = det.update(data.time, np.linalg.norm(s2["v"]), np.linalg.norm(s2["w"]))
            if t_settled is not None and data.time - t_settled > 1.0:   # 안착 후 1 s 더 기록 (rest_pen 용)
                break
    for r in recs:
        r.close()
    if status == "ok" and t_settled is None:
        status = "unsettled"

    metrics = [("rest_settle_time_s", t_rest if t_rest is not None else np.nan, "s"),
               ("yaw_deg", yaw_deg, "deg"), ("travel_m", start["travel_m"], "m"),
               ("body_len_slope_mm", start["body_len_m"] * 1000, "mm"),
               ("travel_body_lengths", start["travel_m"] / start["body_len_m"] if start["body_len_m"] else np.nan, ""),
               ("travel_clamped", int(start["travel_clamped"]), "bool"),
               ("mass_kg", info.mass, "kg"), ("mu_applied", mu if mu is not None else "mixed", ""),
               ("bbox_diag_mm", diag * 1000, "mm"),
               ("theta_slide_pred_deg", pred["theta_slide"], "deg"),
               ("theta_tip_pred_deg", pred["theta_tip"], "deg"),
               ("mode_pred", pred["mode_pred"], ""),
               ("energy_increase_pct", (e_max - e0) / abs(e0) * 100 if e0 else np.nan, "%")]
    if status != "diverged":
        metrics += analyse(rows, extra, cfg, pred, mu, g, th, diag, t_first_ramp, t_land, t_settled,
                           start["body_len_m"])
    write_summary(out / "summary.csv", base, status, metrics)
    write_timeseries(out / "timeseries.csv", TS_COLS, rows)                      # 공통 16열
    write_timeseries(out / f"timeseries_{TEST}.csv", ["t"] + EXTRA_COLS,           # 빗면 전용 열
                     [[r[0]] + e for r, e in zip(rows, extra)])
    write_meta(out / "meta.json", meta)
    mdict = {k: v for k, v, _ in metrics}
    if plot and rows:
        try:
            from tests.incline_plot import plot_run
            plot_run(out, rows, extra, pred, mdict, asset_id, condition, seed, mu, g, th,
                     t_land, t_settled)
        except Exception:
            traceback.print_exc()
    return RunResult(run_id, asset_id, condition, seed, status, str(out), mdict)


# ------------------------------------------------------------------ 지표

def analyse(rows, extra, cfg, pred, mu, g, th, diag, t_first_ramp, t_land, t_settled, body_len=None):
    A = np.asarray(rows, dtype=float)
    E = np.asarray(extra, dtype=float)
    t = A[:, 0]
    v = A[:, 8:11] / 1000.0
    d, n = slope_axes(th)
    v_s = v @ d                                       # 빗면 방향 속도
    speed_xy = np.linalg.norm(v[:, :2], axis=1)
    fit = cfg["fit"]
    m: list[tuple] = []

    # ---- 빗면 구간
    end_ramp = t_land if t_land is not None else t[-1] + 1
    t_r0 = t_first_ramp if t_first_ramp is not None else t[-1] + 1
    # 빗면 구간 = 처음 빗면에 닿은 뒤부터 바닥에 처음 닿기 전까지 (잠깐 뜬 순간도 포함)
    on_ramp_only = (t >= t_r0) & (t < end_ramp)
    moved_idx = np.where(on_ramp_only & (np.abs(v_s) * 1000 > cfg["static_speed_mm_s"]))[0]
    moved = len(moved_idx) * cfg["timestep"] > 0.1 or t_land is not None
    if moved and on_ramp_only.any():
        sl = on_ramp_only & (t >= (t_first_ramp or 0) + fit["skip_after_contact_s"])
        win = dict(speed=np.linalg.norm(v[sl], axis=1), v_contact=E[sl, 3] / 1000.0,
                   max_tilt=float(E[sl, 2].max()), h_range_mm=float(np.ptp(E[sl, 1])),
                   diag_mm=diag * 1000)
        mode, slip = _classify(win, cfg["mode_rules"])
    else:
        mode, slip = ("static" if not moved else "unknown"), np.nan
    m += [("motion_mode", mode, ""), ("slip_ratio", slip, ""),
          ("mode_match", int(mode == pred["mode_pred"]), "bool"),
          ("left_ramp", int(t_land is not None), "bool")]

    if mode == "sliding" and t_first_ramp is not None:
        w = on_ramp_only & (t >= t_first_ramp + fit["skip_after_contact_s"])
        if w.sum() >= fit["min_points"]:
            a_fit, r2 = linear_fit_slope(t[w], v_s[w])
            mu_k = (g * np.sin(th) - a_fit) / (g * np.cos(th))
            lift = E[w, 1] - E[w, 1][0]
            m += [("accel_m_s2", a_fit, "m/s2"), ("accel_fit_r2", r2, ""),
                  ("accel_pred_m_s2", pred["accel_pred"], "m/s2"),
                  ("accel_err_pct", (a_fit - pred["accel_pred"]) / pred["accel_pred"] * 100
                   if abs(pred["accel_pred"]) > ACCEL_PRED_EPS else np.nan, "%"),
                  ("mu_k_eff", mu_k, ""),
                  ("mu_k_err_pct", (mu_k - mu) / mu * 100 if mu else np.nan, "%"),
                  ("max_lift_mm", float(lift.max()), "mm"),
                  ("ramp_fit_duration_s", float(t[w][-1] - t[w][0]), "s")]
    if t_land is not None:
        i_land = int(np.searchsorted(t, t_land))
        m += [("ramp_exit_speed_mm_s", float(np.linalg.norm(v[max(i_land - 1, 0)]) * 1000), "mm/s")]

    # ---- 바닥 구간
    if t_land is not None:
        floor_only = (E[:, 5] == 1) & (E[:, 4] == 0) & (t >= t_land + fit["floor_skip_after_landing_s"])
        if t_settled is not None:
            floor_only &= t <= t_settled
        w = floor_only & (speed_xy * 1000 > fit["floor_min_speed_mm_s"])
        x_foot = 0.0
        x_end = A[-1, 1] / 1000.0
        m += [("runout_mm", (x_end - x_foot) * 1000, "mm"),
              ("runout_body_lengths", (x_end - x_foot) / body_len if body_len else np.nan, "")]
        if w.sum() >= fit["min_points"]:
            fwin = dict(speed=np.linalg.norm(v[w], axis=1), v_contact=E[w, 3] / 1000.0,
                        max_tilt=float(np.ptp(E[w, 2])), h_range_mm=float(np.ptp(A[w, 3])),
                        diag_mm=diag * 1000)
            floor_mode, floor_slip = _classify(fwin, cfg["mode_rules"])
            m += [("floor_motion_mode", floor_mode, ""), ("floor_slip_ratio", floor_slip, "")]
            v0 = float(speed_xy[w][0])
            m += [("floor_speed_after_landing_mm_s", v0 * 1000, "mm/s")]
            i_land = int(np.searchsorted(t, t_land))
            v_exit = float(np.linalg.norm(v[max(i_land - 1, 0)]))
            if v_exit > 0:
                m += [("landing_speed_loss_pct", (1 - v0 / v_exit) * 100, "%")]
    if t_settled is not None:
        m += [("settle_time_s", float(t_settled), "s")]
        rest = (t >= t_settled) & (t <= t_settled + 0.5)
        if rest.sum() > 10:
            m += [("rest_pen", float(A[rest, 15].mean()), "mm")]

    drift = float(abs(A[-1, 2] - A[0, 2]))
    m += [("lateral_drift_mm", drift, "mm"),
          ("lateral_drift_pct_diag", drift / (diag * 1000) * 100, "%"),
          ("max_tilt_on_ramp_deg", float(E[on_ramp_only, 2].max()) if on_ramp_only.any() else 0.0, "deg"),
          ("peak_pen", float(A[:, 15].max()), "mm")]
    # 크기 대비 % (규약 6장): mm 지표마다 바운딩박스 대각선 대비 값을 함께 기록
    have = {k: v for k, v, _ in m}
    for k in ("runout_mm", "max_lift_mm", "peak_pen", "rest_pen"):
        if isinstance(have.get(k), float) and np.isfinite(have[k]):
            m.append((k.replace("_mm", "") + "_pct_diag", have[k] / (diag * 1000) * 100, "%"))
    return m
