"""집어 옮기기 검사 (pick)  (검사환경 공통규약 v4 기준)

채병기님 구현(2026-11-20, SimAsset-Eval_team_v3.1)을 v4 공통 코드 위로 옮긴 판입니다 (2026-12-01).

그리퍼
  팔 없이 '떠 있는' 2지 평행 그리퍼입니다. 팔 역기구학(IK) 오류가 결과에 섞이지 않도록
  손목은 mocap 목표를 weld 로 따라가고, 손가락 두 개는 한 모터로 묶여 힘 제한이 걸린 위치 제어로 닫힙니다.
  그리퍼는 condition 2개입니다 (config tests.pick.grippers):
    rhp12_106   ROBOTIS RH-P12-RN, 벌림 0~106 mm
    rg6_160     OnRobot RG6,       벌림 0~160 mm
  두 그리퍼는 최대 벌림, 그리퍼 무게, 손가락 길이만 다르고 파지력·패드·속도는 같습니다 (비교를 위해).

  2026-12-01 수정: 손바닥(palm)과 손가락 몸통도 충돌 형상입니다.
    전에는 손바닥이 보이기만 하고 충돌하지 않아서, 키 큰 에셋(와인병 등)을 질량중심 높이에서 잡으면
    손바닥이 에셋을 뚫고 지나간 것처럼 보였습니다. 이제 손바닥이 에셋에 막히므로,
    잡는 높이를 "손바닥 아래가 에셋 꼭대기보다 palm_clearance_m 위"가 되는 높이 이상으로 올립니다.
  접촉값: 그리퍼 geom 은 모두 priority 2 (> 에셋 1) 이라 그리퍼 쪽 값을 씁니다.
    패드는 condim 4 (비틀림 마찰), μ 1.0 [제안]. solref, solimp 는 공통값 그대로입니다.

잡는 방식 (모든 에셋에 같게)
  1. 에셋을 파일 자세로 바닥에 놓고 안착시킵니다.
  2. 위에서 봤을 때 가장 좁은 수평 방향(5° 간격으로 찾음)을 잡는 축으로 정합니다.
  3. 질량중심 위에서 수직으로 내려와 그 축으로 집습니다.
     높이는 아래 조건을 모두 만족하는 높이 중 질량중심에 가장 가까운 곳입니다 (choose_grasp).
       - 패드 아래가 바닥에서 pad_floor_clearance_m 이상 뜸
       - 패드가 에셋 높이 범위 안에 걸침
       - 손바닥 아래가 에셋 꼭대기보다 palm_clearance_m 위 (손가락 길이 안에서만 잡을 수 있음)
       - 패드보다 위쪽(손가락 몸통 높이)에 더 넓은 부분이 없음 (손가락 몸통이 먼저 닿지 않게)
  4. 손가락은 finger_speed_m_s 로 천천히 닫고, 닿으면 힘 제한(force_n)에 걸려 멈춥니다.

사전 판정 (돌리기 전에 계산, 걸리면 status=not_applicable, 불량 아님. 규약 v4 7장)
  폭 > 최대 벌림 - 2 x 여유   → too_wide
  질량 > 그리퍼 가반하중      → too_heavy
  필요 마찰 μ = m g / (2 F) x 안전계수 > 패드 μ → needs_more_friction

단계와 실패 코드 (처음 생긴 실패에서 멈춥니다)
  F0 검사 오류   그리퍼 배치 실패 등 (에셋 탓 아님, status=error)
  F1 접근        손가락이 닿기 전에 에셋이 밀리거나 기울어짐   approach_push_mm, approach_tilt_deg
  F2 닫기        패드가 에셋을 깊게 뚫거나 에셋이 튕겨 나감      close_peak_pen_mm, grip_pen_mm, close_peak_speed_mm_s
  F3 닫기        두 패드가 모두 닿지 못함 (허공 파지, 한쪽만)    pads_in_contact
  F4 들기        들어 올리는 동안 미끄러지거나 떨어뜨림          lift_slip_mm
  F5 옮기기      옮기는 동안 손 안에서 돌거나 떨어뜨림           inhand_rot_deg, transport_slip_mm
  F6 놓기        내려놓은 뒤 넘어지거나 멈추지 않음              place_tilt_deg, place_err_mm
  성공이면 fail_code = "-" , success = 1

발산 판정 (규약 v4 6장: pick 은 NaN·경고만)
  NaN, MuJoCo 경고 카운터 증가. 여기에 더해 에셋 속도가 5 m/s 를 넘으면 diverged 로 봅니다
  (채병기님 구현의 추가 조건. 규약에는 아직 없음, 미결 26).

참고 지표
  visual_gap_mm    손가락이 멈춘 벌림 - 패드 높이에서 잰 보이는 메시(visual) 폭. 음수면 손가락이 보이는 표면 안으로 들어간 것
  palm_limited     잡는 높이가 손바닥 조건 때문에 질량중심보다 높아졌으면 1
  grasp_band_ok    위 높이 조건을 모두 만족하는 높이를 찾았으면 1 (0 이면 손가락 몸통이 먼저 닿을 수 있음)
  palm_touch       실행 중 손바닥이나 손가락 몸통이 에셋에 닿은 적이 있으면 1
"""
from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

import mujoco
import numpy as np

from common.load_asset import bbox_diag, collision_points_world, place_asset
from common.metrics import TS_COLS, StateSampler, has_nan, quat_angle_deg
from common.settle import SettleDetector
from common.writer import run_dir, write_meta, write_summary, write_timeseries
from tests._base import RunResult, asset_id_of, asset_meta, load_or_record, perturb, start_run

TEST = "pick"
EXTRA_COLS = ["phase", "grip_x_mm", "grip_y_mm", "grip_z_mm", "q_l_mm", "q_r_mm",
              "pad_contacts", "pad_pen_mm", "palm_contact"]
PHASES = ["settle", "approach", "close", "lift", "transport", "place", "release", "retreat", "rest"]
PALM_H = 0.024          # 손바닥 판 두께 [m] (모양만, 결과에 영향 없음)


# ------------------------------------------------------------------ 그리퍼

def gripper_cfg(cfg, condition):
    """공통 그리퍼 값(gripper_common)에 condition 별 값을 덮어쓴 dict."""
    g = dict(cfg["gripper_common"])
    g.update(cfg["grippers"][condition])
    return g


def gripper_hook(cfg, gp):
    half_open = gp["max_open_m"] / 2
    pw, pt, ph = gp["pad_size_m"]                         # 패드 폭(x), 두께(y), 높이(z)
    fl = gp["finger_length_m"]                            # 손가락 끝(패드 아래) ~ 손바닥 아래
    palm_z = fl - ph / 2 + PALM_H / 2                     # grip_base 원점 = 패드 중심 높이
    link_len = fl - ph                                    # 패드 위 ~ 손바닥 아래
    solref, solimp = list(cfg["contact"]["solref"]), list(cfg["contact"]["solimp"])
    prio = gp["pad_priority"]

    def hook(spec):
        # mocap(grip_target) 은 목표 위치만 정하고, 실제 그리퍼(grip_base)는 질량이 있는 body 로
        # weld 구속에 끌려갑니다. mocap 을 직접 손가락 부모로 쓰면 속도가 0 으로 계산되어
        # 마찰이 에셋을 끌어올리지 못합니다.
        spec.worldbody.add_body(name="grip_target", mocap=True, pos=[0.5, 0.0, 0.6])
        base = spec.worldbody.add_body(name="grip_base", pos=[0.5, 0.0, 0.6])
        base.add_freejoint(name="grip_free")
        base.explicitinertial = True
        base.mass = gp["base_mass_kg"]
        base.inertia = [gp["base_inertia"]] * 3
        # 2026-12-01: 중력 보상. 실제 그리퍼는 로봇 팔이 들고 있어서 처지지 않습니다.
        # 보상이 없으면 weld 가 부드러워(solref 0.03) 그리퍼가 목표보다 수십 mm 처져
        # 바닥이나 에셋 윗면에 얹힌 채로 닫혔습니다 (와인병: 목표 55 mm, 실제 17 mm).
        base.gravcomp = 1.0
        # 손바닥: 충돌 형상 (2026-12-01). group 0 이라 visual·collision 영상 모두에 보입니다
        base.add_geom(name="palm", type=mujoco.mjtGeom.mjGEOM_BOX,
                      size=[pw / 2 + 0.005, half_open + pt + 0.005, PALM_H / 2], pos=[0, 0, palm_z],
                      priority=prio, solref=solref, solimp=solimp, group=0,
                      rgba=[0.25, 0.25, 0.28, 1])
        for side, s in (("l", 1), ("r", -1)):
            f = base.add_body(name=f"finger_{side}", pos=[0, 0, 0])
            f.explicitinertial = True
            f.mass = gp["finger_mass_kg"]
            f.inertia = [1e-5, 1e-5, 1e-5]
            f.gravcomp = 1.0
            f.add_joint(name=f"finger_{side}_j", type=mujoco.mjtJoint.mjJNT_SLIDE,
                        axis=[0, s, 0], range=[0, half_open], damping=gp["finger_damping"],
                        armature=0.001)
            f.add_geom(name=f"pad_{side}", type=mujoco.mjtGeom.mjGEOM_BOX,
                       size=[pw / 2, pt / 2, ph / 2], pos=[0, s * pt / 2, 0],
                       friction=list(gp["pad_friction"]), condim=gp["pad_condim"],
                       priority=prio, solref=solref, solimp=solimp, group=0,
                       rgba=[0.12, 0.12, 0.12, 1])
            # 손가락 몸통: 패드 위 ~ 손바닥 아래. 패드보다 1 mm 바깥으로 물려서 패드만 에셋을 누르게 함
            f.add_geom(name=f"link_{side}", type=mujoco.mjtGeom.mjGEOM_BOX,
                       size=[pw / 2, pt / 2, link_len / 2],
                       pos=[0, s * (pt / 2 + 0.001), ph / 2 + link_len / 2],
                       priority=prio, solref=solref, solimp=solimp, group=0,
                       rgba=[0.35, 0.35, 0.38, 1])
        # 두 손가락은 한 모터로 묶여 같이 움직임 (q_r = q_l).
        cpl = spec.add_equality(type=mujoco.mjtEq.mjEQ_JOINT, name1="finger_r_j", name2="finger_l_j",
                                objtype=mujoco.mjtObj.mjOBJ_JOINT)
        cpl.data[:5] = [0, 1, 0, 0, 0]
        a = spec.add_actuator(name="finger_act", target="finger_l_j", trntype=mujoco.mjtTrn.mjTRN_JOINT)
        a.set_to_position(kp=gp["finger_kp"])
        a.forcelimited = mujoco.mjtLimited.mjLIMITED_TRUE
        # 모터 힘이 두 손가락에 나뉘므로, 패드 하나가 누르는 힘 = force_n 이 되게 2배
        a.forcerange = [-2 * gp["force_n"], 2 * gp["force_n"]]
        a.ctrllimited = mujoco.mjtLimited.mjLIMITED_TRUE
        a.ctrlrange = [0, half_open]
        spec.add_exclude(bodyname1="finger_l", bodyname2="finger_r")
        eq = spec.add_equality(type=mujoco.mjtEq.mjEQ_WELD, name1="grip_base", name2="grip_target",
                               objtype=mujoco.mjtObj.mjOBJ_BODY)
        eq.solref = list(gp["weld_solref"])
    return hook


def _yaw_quat(psi):
    return np.array([np.cos(psi / 2), 0.0, 0.0, np.sin(psi / 2)])


def dense_collision_points(model, data, info, n=9) -> np.ndarray:
    """충돌 geom 을 촘촘한 점으로 바꿉니다 (잡는 높이를 고를 때 단면 폭을 재기 위해).

    상자·원통 등은 AABB 안을 n x n x n 격자로, 메시는 꼭짓점을 씁니다.
    (collision_points_world 는 상자 꼭짓점 8개뿐이라 중간 높이의 폭을 알 수 없음)
    """
    g = np.linspace(-1, 1, n)
    grid = np.array([[x, y, z] for x in g for y in g for z in g])
    pts = []
    for gid in info.col_geoms:
        R = data.geom_xmat[gid].reshape(3, 3)
        p = data.geom_xpos[gid]
        if model.geom_type[gid] == mujoco.mjtGeom.mjGEOM_MESH:
            mid = model.geom_dataid[gid]
            a, k = model.mesh_vertadr[mid], model.mesh_vertnum[mid]
            loc = model.mesh_vert[a:a + k]
        elif model.geom_type[gid] == mujoco.mjtGeom.mjGEOM_SPHERE:
            loc = grid / np.maximum(np.linalg.norm(grid, axis=1, keepdims=True), 1e-9) * model.geom_size[gid, 0]
        else:
            c, h = model.geom_aabb[gid, :3], model.geom_aabb[gid, 3:]
            loc = c + grid * h
        pts.append(p + loc @ R.T)
    return np.vstack(pts)


def choose_grasp(pts, com, cfg, gp, dense=None, spheres=()):
    """잡는 방향, 폭, 잡는 지점(x, y, z)을 고릅니다.

    방향: 위에서 본 가장 좁은 수평 방향 (5° 간격).
    높이 (2026-12-01): 아래 조건을 모두 만족하는 높이 중 질량중심에 가장 가까운 곳.
      - 패드 아래가 바닥에서 pad_floor_clearance_m 이상 뜸, 패드가 에셋 높이 안에 걸침
      - 손바닥 아래가 에셋 꼭대기 + palm_clearance_m 이상 (손가락 길이 안에서만 잡음)
      - 패드 위쪽 손가락 몸통 높이에 패드 높이보다 더 넓은 부분이 없음
        (그릇·머그처럼 위가 넓으면 손가락 몸통이 먼저 닿아 패드가 에셋에 닿지 못하기 때문)
    조건을 다 만족하는 높이가 없으면 손바닥 조건만 지킨 높이로 잡고 grasp_band_ok=0 으로 남깁니다.
    """
    xy = pts[:, :2]
    best = None
    for a in np.radians(np.arange(0, 180, 5)):
        u = np.array([np.cos(a), np.sin(a)])
        proj = xy @ u
        lo, hi = float(proj.min()), float(proj.max())
        for c, r in spheres:                              # 구는 꼭짓점 6개로는 폭이 작게 나옴
            lo, hi = min(lo, float(c[:2] @ u) - r), max(hi, float(c[:2] @ u) + r)
        w = hi - lo
        if best is None or w < best[1]:
            best = (a, w, (hi + lo) / 2)
    a, width, mid_u = best
    u = np.array([np.cos(a), np.sin(a)])
    v = np.array([-np.sin(a), np.cos(a)])
    cv = float(com[:2] @ v)
    center_xy = mid_u * u + cv * v
    z_min, z_max = float(pts[:, 2].min()), float(pts[:, 2].max())
    for c, r in spheres:
        z_max = max(z_max, float(c[2]) + r)
    pw, _, ph = gp["pad_size_m"]
    fl = gp["finger_length_m"]
    z_lo = z_min + ph / 2 + cfg["pad_floor_clearance_m"]
    z_hi = max(z_lo, z_max - ph / 2)                      # 패드가 에셋 높이 안에 걸치게
    z_palm = z_max + cfg["palm_clearance_m"] - (fl - ph / 2)
    z_com = float(np.clip(com[2], z_lo, z_hi))

    band_ok, z_g = 0, max(z_com, z_palm)
    if dense is not None and len(dense):
        P = dense
        lat = np.abs(P[:, :2] @ v - cv) <= pw / 2 + 0.002      # 손가락이 지나가는 띠 안의 점만
        r = np.abs(P[:, :2] @ u - mid_u)                       # 그리퍼 중심에서 잡는 방향 거리
        zs = np.arange(max(z_lo, z_palm), z_hi + 1e-9, 0.001)
        ok = []
        for z in zs:
            band = lat & (np.abs(P[:, 2] - z) <= ph / 2)
            if not band.any():
                continue
            r_pad = float(r[band].max())
            upper = lat & (P[:, 2] > z + ph / 2) & (P[:, 2] <= z + fl - ph / 2)
            r_up = float(r[upper].max()) if upper.any() else 0.0
            if r_up <= r_pad + 0.001:                         # 손가락 몸통은 패드보다 1 mm 바깥
                ok.append(z)
        if ok:
            band_ok = 1
            z_g = float(min(ok, key=lambda z: abs(z - com[2])))
    return dict(angle=a, width=width, xy=center_xy, z=z_g, v=v, cv=cv, z_min=z_min, z_max=z_max, u=u,
                palm_limited=int(z_palm > z_com + 1e-9), unreachable=int(z_palm > z_hi + 1e-9),
                band_ok=band_ok)


def _visual_width(model, data, info, u, v=None, cv=0.0, z=None, half_h=None, half_w=None):
    """보이는 메시(visual)의 잡는 방향 폭.

    2026-12-01: z, half_h 를 주면 패드 높이 띠(z ± half_h) 안의 꼭짓점만 씁니다 (20개 미만이면 빈칸). 전에는 에셋 전체 폭을 써서, 병목처럼 좁은 곳을 잡으면 visual_gap 이 크게 음수로 나왔습니다.
    """
    pts = []
    for gid in info.vis_geoms:
        R = data.geom_xmat[gid].reshape(3, 3)
        p = data.geom_xpos[gid]
        if model.geom_type[gid] == mujoco.mjtGeom.mjGEOM_MESH:
            mid = model.geom_dataid[gid]
            a, n = model.mesh_vertadr[mid], model.mesh_vertnum[mid]
            loc = model.mesh_vert[a:a + n]
        else:
            c, h = model.geom_aabb[gid, :3], model.geom_aabb[gid, 3:]
            loc = c + np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * h
        pts.append(p + loc @ R.T)
    if not pts:
        return None
    P = np.vstack(pts)
    if z is not None:
        sel = np.abs(P[:, 2] - z) <= half_h
        if sel.sum() < 20:                                # 꼭짓점이 너무 적으면 폭을 믿을 수 없음
            return None
        P = P[sel]
    return float(np.ptp(P[:, :2] @ u))


# ------------------------------------------------------------------ 실행

def run(asset_path, cfg: dict, seed: int, material: str = "file", materials: dict | None = None,
        out_root="results", video: bool = False, plot: bool = False, *, side_root=None) -> list[RunResult]:
    """그리퍼(condition)마다 한 번씩 돌리고 RunResult 목록을 돌려줍니다."""
    return [run_one(asset_path, cfg, seed, c, material, materials, out_root, video, side_root=side_root)
            for c in cfg["grippers"]]


def run_one(asset_path, cfg, seed, condition, material="file", materials=None, out_root="results",
            video=False, *, side_root=None) -> RunResult:
    with ExitStack() as recorders:
        return _run_one(asset_path, cfg, seed, condition, material, materials, out_root, video,
                        side_root, recorders)


def _run_one(asset_path, cfg, seed, condition, material, materials, out_root, video,
             side_root, recorders) -> RunResult:
    gp = gripper_cfg(cfg, condition)
    side_out = None
    if side_root is not None:
        if not video:
            raise ValueError("측면 영상은 표준 영상과 함께 기록해야 합니다.")
        if Path(material).name != material:
            raise ValueError("material은 경로 대신 재질 이름이어야 합니다.")
        standard_root, side_root = Path(out_root).resolve(), Path(side_root).resolve()
        if standard_root.is_relative_to(side_root) or side_root.is_relative_to(standard_root):
            raise ValueError("표준 결과와 측면 영상은 서로 다른 폴더를 사용하세요.")
        asset_id = asset_id_of(asset_path)
        standard_out = run_dir(standard_root, TEST, asset_id, material, seed, condition)
        side_out = run_dir(side_root, TEST, asset_id, material, seed, condition)
        # 파일을 열기 전에 두 경로를 확보합니다. 기존 실행은 덮어쓰지 않습니다.
        if side_out.exists():
            raise FileExistsError(side_out)
        standard_out.mkdir(parents=True, exist_ok=False)
        side_out.mkdir(parents=True, exist_ok=False)
    asset_id, run_id, out, base, meta = start_run(TEST, asset_path, cfg, seed, material, out_root,
                                                  condition)
    meta.update(gripper=gp, gripper_condition=condition,
                pick_cfg={k: cfg[k] for k in ("gap_m", "pre_settle_s", "approach_height_m", "speed_m_s",
                                              "close_s", "lift_m", "transport_m", "hold_s", "place_gap_m",
                                              "release_s", "rest_s", "pad_floor_clearance_m",
                                              "palm_clearance_m", "precheck", "fail")})
    model, info, scene_sha = load_or_record(asset_path, cfg, material, materials, out, base, meta,
                                            TEST, seed, condition, scene_hook=gripper_hook(cfg, gp))
    if model is None:
        return info
    m, d = model, mujoco.MjData(model)
    rng = np.random.default_rng(seed)
    q0, dxy, pert = perturb(rng, cfg)
    place_asset(m, d, info, q0, dxy, cfg["gap_m"])
    diag = bbox_diag(m, d, info)
    floor_meta, a_meta = asset_meta(m, info, material)
    meta.update(scene_xml_sha256=scene_sha, perturb=pert, floor=floor_meta, asset=a_meta,
                bbox_diag_mm=diag * 1000)

    mocap = m.body_mocapid[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "grip_target")]
    base_id = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "grip_base")
    bj = m.body_jntadr[base_id]
    bq, bv = m.jnt_qposadr[bj], m.jnt_dofadr[bj]
    gid = lambda n: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, n)
    pads = {gid("pad_l"), gid("pad_r")}
    hard = {gid("palm"), gid("link_l"), gid("link_r")}
    jl, jr = (m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"finger_{s}_j")] for s in ("l", "r"))
    act = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, "finger_act")
    floor_id = gid("floor")
    col = set(info.col_geoms)
    half_open = gp["max_open_m"] / 2
    sampler = StateSampler(m, info)
    warn0 = sampler.warnings(d)
    rows, extra = [], []
    recs = []
    if video:
        from common.recorder import ClipRecorder
        for kind in ("visual", "collision"):
            recorder = ClipRecorder(m, cfg, out / f"clip_{kind}.mp4", kind,
                                    overlay=kind in cfg["video"].get("overlay_on", []))
            recorders.callback(recorder.close)
            recs.append(recorder)
    side_recorder = None
    if side_out is not None:
        from tests._pick_side import PickSideRecorder
        side_recorder = PickSideRecorder(m, d, cfg, side_out, info, diag, gp)
        recorders.callback(side_recorder.close)
    cam_dist = max(cfg["video"]["cam_min_dist_m"], diag * cfg["video"]["cam_dist_factor"], 0.45)

    def teleport(pos, quat=None):
        """목표와 실제 그리퍼를 함께 옮김 (에셋에서 먼 곳에서만 씀)."""
        d.mocap_pos[mocap] = pos
        if quat is not None:
            d.mocap_quat[mocap] = quat
        d.qpos[bq:bq + 3] = pos
        d.qpos[bq + 3:bq + 7] = d.mocap_quat[mocap]
        d.qvel[bv:bv + 6] = 0.0
        mujoco.mj_forward(m, d)

    park = np.array([0.5, 0.0, 0.6])
    d.ctrl[act] = half_open
    d.qpos[jl] = d.qpos[jr] = half_open
    teleport(park, np.array([1.0, 0, 0, 0]))

    def contacts():
        n_pad, pen, on_floor, palm = set(), 0.0, False, False
        for k in range(d.ncon):
            c = d.contact[k]
            g1, g2 = c.geom1, c.geom2
            if g1 in col or g2 in col:
                o = g2 if g1 in col else g1
                if o in pads:
                    n_pad.add(o)
                    pen = max(pen, -float(c.dist))
                elif o in hard:
                    palm = True
                elif o == floor_id:
                    on_floor = True
        return len(n_pad), pen, on_floor, palm

    state = dict(status="ok", fail=None, fail_phase=None, palm_touch=0)

    def step(phase_name):
        s = sampler.sample(d)
        npad, pen, _, palm = contacts()
        state["palm_touch"] |= int(palm)
        rows.append(StateSampler.ts_row(s))
        gpos = d.xpos[base_id]
        extra.append([PHASES.index(phase_name), *(gpos * 1000), d.qpos[jl] * 1000, d.qpos[jr] * 1000,
                      npad, pen * 1000, int(palm)])
        if recs:
            label = f"{asset_id} | pick {condition} | seed {seed}\n{phase_name}  t={d.time:4.2f}s"
            for r in recs:
                r.maybe_capture(d, text=label,
                                target=np.array([gpos[0] * 0.5 + s["com"][0] * 0.5, 0.0, 0.12]),
                                dist=cam_dist, tilt_rad=0.0)
            if side_recorder is not None:
                side_recorder.capture(d, label, None if phase_name in ("settle", "rest") else gpos)
        mujoco.mj_step(m, d)
        if (has_nan(d) or sampler.warnings(d) > warn0
                or np.linalg.norm(d.qvel[info.free_dof:info.free_dof + 3]) > 5.0):
            state["status"] = "diverged"
            return False
        return True

    def run_phase(name, dur, mocap_fn=None, ctrl=None):
        t0 = d.time
        if ctrl is not None:
            d.ctrl[act] = ctrl
        while d.time - t0 < dur:
            if mocap_fn is not None:
                d.mocap_pos[mocap] = mocap_fn(min(1.0, (d.time - t0) / dur))
            if not step(name):
                return False
        return True

    com = lambda: d.xipos[info.body_id].copy()
    quat = lambda: d.qpos[info.free_qpos + 3:info.free_qpos + 7].copy()
    grip_pos = lambda: d.xpos[base_id].copy()

    def lerp(a, b):
        a, b = np.asarray(a, float), np.asarray(b, float)
        return lambda f: a + (b - a) * (0.5 - 0.5 * np.cos(np.pi * f))      # 부드럽게 출발·정지

    met = [("mass_kg", info.mass, "kg"), ("bbox_diag_mm", diag * 1000, "mm"),
           ("gripper_max_open_mm", gp["max_open_m"] * 1000, "mm"),
           ("finger_length_mm", gp["finger_length_m"] * 1000, "mm")]

    def done(status=None):
        recorders.close()
        st = status or state["status"]
        fc = state["fail"] or "-"
        met.extend([("fail_code", fc, ""), ("fail_phase", state["fail_phase"] or "-", ""),
                    ("palm_touch", state["palm_touch"], "bool"),
                    ("success", int(st == "ok" and fc == "-"), "bool")])
        write_summary(out / "summary.csv", base, st, met)
        write_timeseries(out / "timeseries.csv", TS_COLS, rows)
        write_timeseries(out / f"timeseries_{TEST}.csv", ["t"] + EXTRA_COLS,
                         [[r[0]] + list(e) for r, e in zip(rows, extra)])
        write_meta(out / "meta.json", meta)
        if side_recorder is not None and side_recorder.next_t > 0:
            side_recorder.publish(out, base, meta, st)
        return RunResult(run_id, asset_id, condition, seed, st, str(out), {k: v for k, v, _ in met})

    def failed(code, phase):
        if state["fail"] is None:
            state["fail"], state["fail_phase"] = code, phase

    # ---- 0. 안착
    t0 = d.time
    while d.time - t0 < cfg["pre_settle_s"]:
        if not step("settle"):
            return done()
    c_rest, q_rest = com(), quat()
    pts = collision_points_world(m, d, info)
    spheres = [(d.geom_xpos[gi].copy(), float(m.geom_size[gi, 0])) for gi in info.col_geoms
               if m.geom_type[gi] == mujoco.mjtGeom.mjGEOM_SPHERE]
    gsp = choose_grasp(pts, c_rest, cfg, gp, dense_collision_points(m, d, info), spheres)
    if side_recorder is not None:
        side_recorder.set_grasp_direction(gsp["u"])
    pw_, _, ph_ = gp["pad_size_m"]
    vis_w = _visual_width(m, d, info, gsp["u"], gsp["v"], gsp["cv"], gsp["z"], ph_ / 2, pw_ / 2 + 0.002)
    g = float(np.linalg.norm(cfg["gravity"]))
    mu_need = info.mass * g / (2 * gp["force_n"]) * cfg["precheck"]["safety_factor"]
    max_w = gp["max_open_m"] - 2 * cfg["precheck"]["width_margin_m"]
    met += [("grasp_width_mm", gsp["width"] * 1000, "mm"), ("grasp_axis_deg", np.degrees(gsp["angle"]), "deg"),
            ("grasp_height_mm", gsp["z"] * 1000, "mm"), ("com_height_mm", c_rest[2] * 1000, "mm"),
            ("asset_top_mm", gsp["z_max"] * 1000, "mm"), ("palm_limited", gsp["palm_limited"], "bool"),
            ("grasp_band_ok", gsp["band_ok"], "bool"),
            ("required_mu", mu_need, ""),
            ("visual_width_mm", vis_w * 1000 if vis_w is not None else np.nan, "mm")]
    reasons = []
    if gsp["width"] > max_w:
        reasons.append("too_wide")
    if info.mass > gp["payload_kg"]:
        reasons.append("too_heavy")
    if mu_need > gp["pad_friction"][0]:
        reasons.append("needs_more_friction")
    met.append(("precheck", "ok" if not reasons else " ".join(reasons), ""))
    if reasons:
        state["fail_phase"] = "precheck"
        return done("not_applicable")

    # ---- 1. 접근: 잡을 지점 위로 옮긴 뒤 수직으로 내려옴
    psi = gsp["angle"] - np.pi / 2
    target = np.array([gsp["xy"][0], gsp["xy"][1], gsp["z"]])
    above = target + np.array([0, 0, cfg["approach_height_m"]])
    teleport(above, _yaw_quat(psi))
    npad0, _, _, palm0 = contacts()
    if npad0 or palm0:
        failed("F0", "approach")
        met.append(("note", "그리퍼를 에셋 위에 놓자마자 닿음", ""))
        return done("error")
    c_a, q_a = com(), quat()
    if not run_phase("approach", cfg["approach_height_m"] / cfg["speed_m_s"], lerp(above, target)):
        return done()
    push = float(np.linalg.norm(com()[:2] - c_a[:2]))
    tilt = quat_angle_deg(q_a, quat())
    met += [("approach_push_mm", push * 1000, "mm"), ("approach_tilt_deg", tilt, "deg")]
    if push > cfg["fail"]["push_m"] or tilt > cfg["fail"]["tilt_deg"]:
        failed("F1", "approach")
        return done()

    # ---- 2. 닫기: finger_speed_m_s 로 천천히 닫음. 닿으면 힘 제한(force_n)에 걸려 멈춤
    i0 = len(rows)
    t_close = half_open / gp["finger_speed_m_s"]
    t0 = d.time
    while d.time - t0 < t_close + cfg["close_s"]:
        d.ctrl[act] = max(0.0, half_open - gp["finger_speed_m_s"] * (d.time - t0))
        if not step("close"):
            return done()
    E = np.asarray(extra[i0:], dtype=float)
    A = np.asarray(rows[i0:], dtype=float)
    peak_pen = float(E[:, 7].max())
    grip_pen = float(E[-max(1, int(0.1 / cfg["timestep"])):, 7].mean())
    peak_v = float(np.linalg.norm(A[:, 8:11], axis=1).max())
    npad, _, _, _ = contacts()
    opening = float(d.qpos[jl] + d.qpos[jr])
    met += [("close_peak_pen_mm", peak_pen, "mm"), ("grip_pen_mm", grip_pen, "mm"),
            ("close_peak_speed_mm_s", peak_v, "mm/s"),
            ("pads_in_contact", npad, "count"), ("closed_opening_mm", opening * 1000, "mm"),
            ("visual_gap_mm", (opening - vis_w) * 1000 if vis_w is not None else np.nan, "mm")]
    if peak_pen > cfg["fail"]["pad_pen_mm"] or peak_v > cfg["fail"]["close_speed_mm_s"]:
        failed("F2", "close")
        return done()
    if npad < 2:
        failed("F3", "close")
        return done()

    # ---- 3. 들기
    g_start = d.mocap_pos[mocap].copy()
    rel0 = com() - grip_pos()
    q_grasp = quat()
    up = g_start + np.array([0, 0, cfg["lift_m"]])
    if not run_phase("lift", cfg["lift_m"] / cfg["speed_m_s"], lerp(g_start, up)):
        return done()
    if not run_phase("lift", cfg["hold_s"]):
        return done()
    slip = float(np.linalg.norm(com() - grip_pos() - rel0))
    npad, _, on_floor, _ = contacts()
    met.append(("lift_slip_mm", slip * 1000, "mm"))
    if npad < 2 or on_floor or slip > cfg["fail"]["slip_m"]:
        failed("F4", "lift")
        return done()

    # ---- 4. 옮기기
    tv = np.array([cfg["transport_m"], 0.0, 0.0])
    side = up + tv
    i0 = len(rows)
    if not run_phase("transport", cfg["transport_m"] / cfg["speed_m_s"], lerp(up, side)):
        return done()
    if not run_phase("transport", cfg["hold_s"]):
        return done()
    A = np.asarray(rows[i0:], dtype=float)
    G = np.asarray(extra[i0:], dtype=float)
    relx = A[:, 1:4] - G[:, 1:4]
    jit = float(np.linalg.norm(relx - relx.mean(0), axis=1).max())
    tslip = float(np.linalg.norm(com() - grip_pos() - rel0))
    rot = quat_angle_deg(q_grasp, quat())
    npad, _, on_floor, _ = contacts()
    met += [("inhand_rot_deg", rot, "deg"), ("transport_slip_mm", tslip * 1000, "mm"),
            ("transport_jitter_mm", jit, "mm")]
    if npad < 2 or on_floor or rot > cfg["fail"]["inhand_rot_deg"] or tslip > cfg["fail"]["slip_m"]:
        failed("F5", "transport")
        return done()

    # ---- 5. 놓기: 들기 전 높이까지 내린 뒤 벌리고 물러남
    down = side - np.array([0, 0, cfg["lift_m"] - cfg["place_gap_m"]])
    if not run_phase("place", (cfg["lift_m"] - cfg["place_gap_m"]) / cfg["speed_m_s"], lerp(side, down)):
        return done()
    if not run_phase("release", cfg["release_s"], ctrl=half_open):
        return done()
    if not run_phase("retreat", cfg["approach_height_m"] / cfg["speed_m_s"],
                     lerp(down, down + np.array([0, 0, cfg["approach_height_m"]]))):
        return done()
    det = SettleDetector.from_cfg(cfg)
    t0 = d.time
    t_set = None
    while d.time - t0 < cfg["rest_s"]:
        if not step("rest"):
            return done()
        s = sampler.sample(d)
        t_set = det.update(d.time, np.linalg.norm(s["v"]), np.linalg.norm(s["w"]))
        if t_set is not None and d.time - t_set > 0.5:
            break
    goal = c_rest[:2] + tv[:2]
    perr = float(np.linalg.norm(com()[:2] - goal))
    ptilt = quat_angle_deg(q_rest, quat())
    met += [("place_err_mm", perr * 1000, "mm"), ("place_tilt_deg", ptilt, "deg"),
            ("place_settle_time_s", (t_set - t0) if t_set is not None else np.nan, "s")]
    if t_set is None or ptilt > cfg["fail"]["place_tilt_deg"]:
        failed("F6", "place")
    return done()
