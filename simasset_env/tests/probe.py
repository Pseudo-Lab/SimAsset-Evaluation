"""홈 검사 (probe)  (검사환경 공통규약 v4 기준)

강민경 홈 검사 키트(probe_kit, 2026-11-17, 규약 v3)를 v4 공통 코드로 옮긴 것입니다.

하는 일
  작은 공을 에셋의 위로 열린 구멍(컵 안쪽, 그릇 안쪽) 입구 위에서 떨어뜨려,
  충돌 형상이 구멍을 살려 두었는지 봅니다. condition 2개 (규약 v4 5장 [제안] 이름)
    decomposed   에셋 파일에 들어 있는 충돌 형상을 그대로 씀 (분해본)
    single_hull  에셋의 충돌 꼭짓점 전체로 볼록 껍질 하나를 만들어 바꿔 끼움 (구멍이 막힌 비교 기준)
  키트는 visual.obj 에서 CoACD 분해본과 단일 껍질을 미리 만들었지만(prepare_asset.py),
  v4 에서는 원본 MJCF 를 그대로 넣으므로 단일 껍질은 실행할 때 만듭니다.

순서
  1. 구멍 찾기: 에셋을 똑바로 세운 자세에서 visual geom(group 1)에 위에서 아래로 광선을 쏩니다
     (규약 v4 5장, 미결 21). 처음 닿는 높이가 윗면보다 높이의 30% 이상 낮은 점들 중 가장 큰
     연결 영역을 구멍으로 봅니다. 키트 detect_cavity() 와 같은 규칙에, 그 영역 가장자리의 대부분이
     벽(광선이 맞는 칸)으로 둘러싸여 있어야 한다는 조건을 더했습니다 (눕힌 망치 손잡이 같은 곳 제외).
     visual geom 이 없으면 충돌 geom 으로 찾고 meta.json 의 cavity.source 에 적습니다.
     구멍이 없으면 실행하지 않고 status=not_applicable (규약 v4 7장).
  2. 에셋을 최저점이 바닥 1 mm 위가 되게 놓고(seed 별 기울기 ±2°, 위치 ±1 mm) 먼저 안착시킵니다.
  3. 입구 중심(에셋 좌표)을 지금 자세로 바꿔 테두리 + 공 반지름 + 2 cm 위에서 공을 놓습니다.
  4. 공이 안착하거나 8 s 가 지나면 끝내고, 공 위치를 에셋 좌표계로 바꿔 지표를 냅니다.

검사 도구 geom (규약 v4 3-1장): 공은 load_asset.py 로 불러오지 않고 scene_hook 으로 장면에 넣습니다.
  condim=6, priority=2 (에셋 1보다 우선이라 공-에셋 접촉에는 공의 friction 이 쓰입니다),
  solref, solimp 는 공통값. 구름 마찰이 없으면 공이 구멍 바닥에서 계속 굴러 안착 판정이 나지 않습니다.

지표 (summary.csv, 이름은 키트와 review 도구 PROBE_METRICS 와 같음. 규약 미결 30)
  probe_pass           1/0   공 중심이 (테두리 − r) 보다 낮고 입구 내접원 안에 있음
  probe_depth          mm    테두리에서 공 아래끝까지 내려간 깊이 (끝났을 때)
  probe_depth_ratio    %     probe_depth / 구멍 깊이. ~100% 면 바닥까지 도달
  probe_floor_gap      mm    공 아래끝 − visual 기준 구멍 바닥. 0 근처면 정상, 크면 안쪽이 메워짐
  probe_max_depth      mm    실행 중 입구 안쪽에서 가장 깊이 들어간 값 (unsettled 여도 남음)
  probe_center_offset  mm    공과 입구 중심 사이 수평 거리
  ball_settle_time     s     공을 놓은 뒤 안착까지
  asset_presettle_time_s s   에셋 사전 안착에 걸린 시간 (상한 안에 못 하면 빈칸)
  asset_moved          mm    공을 놓은 뒤 에셋이 밀린 수평 거리
  asset_tilt_end       deg   끝났을 때 에셋 기울기
  peak_pen             mm    실행 중 에셋 접촉 최대 관통 (공 충돌 순간 포함)
  ball_radius          mm    공 반지름 = 입구 내접 반지름 x 0.3 (3~20 mm)
  *_pct_diag           %     mm 지표의 바운딩박스 대각선 대비 % (규약 6장)
"""
from __future__ import annotations

import traceback
from pathlib import Path

import mujoco
import numpy as np

from common.load_asset import (ASSET_PREFIX, COLLISION_GROUP, VISUAL_GROUP, bbox_diag,
                               collision_points_world, place_asset)
from common.metrics import TS_COLS, StateSampler, enable_energy, has_nan, total_energy
from common.settle import SettleDetector
from common.writer import write_meta, write_summary, write_timeseries
from tests._base import (RunResult, asset_meta, load_or_record, pct_diag, perturb, start_run)

TEST = "probe"
# 홈 검사 고유 열 (규약 v4 7장 timeseries_{test}.csv, 첫 열 t 공통). 키트와 같은 열
PROBE_COLS = ["t", "ball_x_mm", "ball_y_mm", "ball_z_mm",
              "ball_local_x_mm", "ball_local_y_mm", "ball_local_z_mm",
              "depth_mm", "inside_opening", "ball_speed_mm_s"]
HIDDEN_GROUP = 4          # single_hull 에서 끈 원래 충돌 geom (영상에도 안 보이게)
BALL = "probe_ball"

# 에셋별로 한 번만 계산 (seed, condition 과 무관): {(경로, 파일 해시): (cavity, hull_verts_body, n_col)}
_ASSET_CACHE: dict = {}


def run(asset_path, cfg: dict, seed: int, material: str = "file", materials: dict | None = None,
        out_root="results", video: bool = False, plot: bool = True) -> list[RunResult]:
    """condition 마다(decomposed, single_hull) 한 번씩 돌리고 RunResult 목록을 돌려줍니다."""
    return [run_one(asset_path, cfg, seed, c, material, materials, out_root, video, plot)
            for c in cfg["conditions"]]


# ------------------------------------------------------------------ 에셋 준비

class _Geoms:  # collision_points_world() 에 visual geom 목록을 넘기기 위한 껍데기
    def __init__(self, gids):
        self.col_geoms = list(gids)


def _upright(model, info):
    """에셋을 원점에 똑바로(qpos 회전 없음) 놓은 data. 몸체 좌표 = world − 몸체 원점."""
    data = mujoco.MjData(model)
    place_asset(model, data, info, np.array([1.0, 0, 0, 0]), np.zeros(2), 0.0)
    return data


def detect_cavity(model, info, pcfg) -> dict | None:
    """위에서 아래로 광선을 쏴서 위로 열린 구멍을 찾습니다 (키트 detect_cavity 와 같은 규칙).

    반환값은 에셋 몸체 좌표계 기준 dict, 구멍이 없으면 None.
    """
    data = _upright(model, info)
    org = data.xpos[info.body_id].copy()
    src = "visual" if info.vis_geoms else "collision"
    gids = info.vis_geoms if info.vis_geoms else info.col_geoms
    group = VISUAL_GROUP if info.vis_geoms else COLLISION_GROUP
    ggroup = np.zeros(6, np.uint8)
    ggroup[group] = 1
    pts = collision_points_world(model, data, _Geoms(gids))
    lo, hi = pts.min(0), pts.max(0)
    height = hi[2] - lo[2]
    span = max(hi[0] - lo[0], hi[1] - lo[1])
    # 격자 1 mm. 큰 에셋은 한 변 max_grid_n 칸이 넘지 않게 키웁니다 (광선 수 제한)
    step = max(pcfg["grid_mm"] / 1000.0, span / pcfg["max_grid_n"])
    xs = np.arange(lo[0] + step / 2, hi[0], step)
    ys = np.arange(lo[1] + step / 2, hi[1], step)
    gx, gy = np.meshgrid(xs, ys)
    z0 = hi[2] + 0.01
    down = np.array([0.0, 0.0, -1.0])
    gid = np.zeros(1, np.int32)
    first_z = np.full(gx.size, np.nan)
    for k, (x, y) in enumerate(zip(gx.ravel(), gy.ravel())):
        d = mujoco.mj_ray(model, data, np.array([x, y, z0]), down, ggroup, 1, -1, gid)
        if d >= 0:
            first_z[k] = z0 - d
    if np.all(np.isnan(first_z)):
        return None
    top = np.nanmax(first_z)
    deep = (~np.isnan(first_z)) & (first_z < top - pcfg["min_depth_ratio"] * height)
    if deep.sum() < pcfg["min_cells"]:
        return None

    grid = deep.reshape(gx.shape)                    # 가장 큰 연결 영역 (4-이웃)
    labels = np.zeros(grid.shape, int)
    best, best_n, cur = 0, 0, 0
    for (r, c) in zip(*np.nonzero(grid)):
        if labels[r, c]:
            continue
        cur += 1
        stack, n = [(r, c)], 0
        labels[r, c] = cur
        while stack:
            a, b = stack.pop()
            n += 1
            for da, db in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                na, nb = a + da, b + db
                if (0 <= na < grid.shape[0] and 0 <= nb < grid.shape[1] and grid[na, nb]
                        and not labels[na, nb]):
                    labels[na, nb] = cur
                    stack.append((na, nb))
        if n > best_n:
            best, best_n = cur, n
    if best_n < pcfg["min_cells"]:
        return None
    # 둘러싸임 확인: 영역 가장자리 바로 바깥 칸이 광선에 안 맞거나(물체 밖) 격자 끝이면 옆이 트인 곳입니다.
    # 눕힌 망치 손잡이처럼 윗면보다 낮기만 한 곳을 구멍으로 잡지 않도록, 트인 비율이 기준을 넘으면 구멍이 아닙니다.
    reg2 = labels == best
    hit2 = ~np.isnan(first_z).reshape(gx.shape)
    n_edge, n_open = 0, 0
    for (r, c) in zip(*np.nonzero(reg2)):
        for da, db in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            na, nb = r + da, c + db
            if 0 <= na < grid.shape[0] and 0 <= nb < grid.shape[1]:
                if reg2[na, nb]:
                    continue
                n_edge += 1
                n_open += int(not hit2[na, nb])
            else:
                n_edge += 1
                n_open += 1
    open_ratio = n_open / max(1, n_edge)
    if open_ratio > pcfg["max_open_ratio"]:
        return None
    region = reg2.ravel()
    xy = np.stack([gx.ravel(), gy.ravel()], 1)
    inside, outside = xy[region], xy[~region]
    # 입구 중심 = 영역 안에서 가장자리로부터 가장 먼 점 (내접원 중심)
    dist = _nearest(inside, outside)
    k = int(np.argmax(dist))
    center, r_in = inside[k], float(dist[k])
    floor_z = float(first_z[region][k])              # 입구 중심 바로 아래 바닥 높이
    near = (np.linalg.norm(xy - center, axis=1) < 1.5 * r_in) & ~np.isnan(first_z)
    rim_z = float(np.max(first_z[near])) if near.any() else float(top)
    if rim_z - floor_z <= 0:
        return None
    c_local = np.array([center[0], center[1], rim_z]) - org
    return {
        "opening_center_xyz_m": [float(x) for x in c_local],
        "opening_inscribed_radius_m": r_in,
        "opening_area_m2": float(region.sum() * step * step),
        "floor_z_m": floor_z - org[2],
        "rim_z_m": rim_z - org[2],
        "depth_m": rim_z - floor_z,
        "source": src,
        "open_edge_ratio": open_ratio,
        "method": (f"raycast_top_down grid={step * 1000:.2f}mm min_depth_ratio={pcfg['min_depth_ratio']} "
                   f"max_open_ratio={pcfg['max_open_ratio']}"),
    }


def _nearest(a, b):
    """a 의 각 점에서 b 의 가장 가까운 점까지 거리. 메모리를 아끼려고 나눠서 계산합니다 (한 번에 약 80 MB)."""
    out = np.empty(len(a))
    chunk = max(1, int(5e6 // max(1, len(b))))
    for i in range(0, len(a), chunk):
        d = ((a[i:i + chunk, None, :] - b[None, :, :]) ** 2).sum(-1)
        out[i:i + chunk] = np.sqrt(d.min(1))
    return out


def hull_vertices(model, info) -> np.ndarray:
    """충돌 꼭짓점 전체(몸체 좌표). single_hull 메시의 꼭짓점으로 쓰면 MuJoCo 가 볼록 껍질을 만듭니다."""
    data = _upright(model, info)
    pts = collision_points_world(model, data, info)
    return pts - data.xpos[info.body_id]


def _prepare(asset_path, cfg, material, materials, out, base, meta, seed, condition):
    """에셋을 한 번 불러와 구멍, 껍질 꼭짓점을 구합니다. 실패하면 (None, RunResult)."""
    model, info, _ = load_or_record(asset_path, cfg, material, materials, out, base, meta,
                                    TEST, seed, condition)
    if model is None:
        return None, info
    key = (str(Path(asset_path).resolve()), base["asset_sha256"])
    if key not in _ASSET_CACHE:
        _ASSET_CACHE[key] = (detect_cavity(model, info, cfg["cavity"]), hull_vertices(model, info),
                             len(info.col_geoms))
    return _ASSET_CACHE[key], None


# ------------------------------------------------------------------ 장면 고리 (검사 도구 geom)

def _scene_hook(cfg, r, hull_verts=None):
    b = cfg["ball"]
    contact = cfg["contact"]
    mass = b["density"] * 4.0 / 3.0 * np.pi * r ** 3
    inertia = 0.4 * mass * r * r

    def hook(scene):
        if hull_verts is not None:
            root = next(bd for bd in scene.bodies if bd.name.startswith(ASSET_PREFIX))
            friction = None
            for bd in scene.bodies:
                if not bd.name.startswith(ASSET_PREFIX):
                    continue
                for g in bd.geoms:
                    if g.group == COLLISION_GROUP:
                        friction = friction or list(g.friction)
                        g.contype, g.conaffinity, g.group = 0, 0, HIDDEN_GROUP
            scene.add_mesh(name="probe_single_hull", uservert=hull_verts.reshape(-1).tolist())
            hg = root.add_geom(name="probe_single_hull", type=mujoco.mjtGeom.mjGEOM_MESH,
                               meshname="probe_single_hull", group=COLLISION_GROUP, priority=1,
                               contype=1, conaffinity=1, density=0, rgba=[0.55, 0.62, 0.75, 1])
            hg.friction = friction or [1.0, 0.005, 0.0001]
            hg.solref = list(contact["solref"])
            hg.solimp = list(contact["solimp"])
        # 공은 바닥 멀리(5, 5) 에 두었다가 에셋이 안착하면 옮깁니다
        body = scene.worldbody.add_body(name=BALL, pos=[5.0, 5.0, r])
        body.add_freejoint(name="ball_free")
        body.mass = mass
        body.ipos = [0.0, 0.0, 0.0]               # 명시하지 않으면 질량 중심이 공 중심과 어긋납니다
        body.iquat = [1.0, 0.0, 0.0, 0.0]
        body.inertia = [inertia] * 3
        body.explicitinertial = True
        g = body.add_geom(name=BALL, type=mujoco.mjtGeom.mjGEOM_SPHERE, size=[r, 0, 0], group=0,
                          priority=b["priority"], condim=b["condim"], rgba=[0.85, 0.35, 0.2, 1])
        g.friction = list(b["friction"])
        g.solref = list(contact["solref"])
        g.solimp = list(contact["solimp"])
    return hook, mass


# ------------------------------------------------------------------ 실행

def run_one(asset_path, cfg: dict, seed: int, condition: str, material: str = "file",
            materials: dict | None = None, out_root="results", video: bool = False,
            plot: bool = True) -> RunResult:
    asset_id, run_id, out, base, meta = start_run(TEST, asset_path, cfg, seed, material, out_root,
                                                  condition)
    b = cfg["ball"]
    meta.update(place_height_m=cfg["place_height_m"], presettle_max_s=cfg["presettle_max_s"],
                condition_desc={"decomposed": "에셋 파일의 충돌 형상 그대로",
                                "single_hull": "충돌 꼭짓점 전체의 볼록 껍질 하나"}.get(condition, ""))
    prep, fail = _prepare(asset_path, cfg, material, materials, out, base, meta, seed, condition)
    if prep is None:
        return fail
    cav, hull_verts, n_col_file = prep
    meta.update(cavity=cav, n_collision_geoms_file=n_col_file)
    if cav is None:
        note = "위로 열린 구멍을 찾지 못함 (visual 광선 기준)"
        write_summary(out / "summary.csv", base, "not_applicable", [("note", note, "")])
        write_meta(out / "meta.json", {**meta, "reason": note})
        return RunResult(run_id, asset_id, condition, seed, "not_applicable", str(out))

    r = float(np.clip(b["radius_ratio"] * cav["opening_inscribed_radius_m"],
                      b["radius_min_m"], b["radius_max_m"]))
    hook, ball_mass = _scene_hook(cfg, r, hull_verts if condition == "single_hull" else None)
    model, info, scene_sha = load_or_record(asset_path, cfg, material, materials, out, base, meta,
                                            TEST, seed, condition, scene_hook=hook)
    if model is None:
        return info
    try:
        return _simulate(model, info, scene_sha, cfg, cav, r, ball_mass, asset_id, run_id, out,
                         base, meta, seed, condition, material, video, plot)
    except Exception as e:
        write_summary(out / "summary.csv", base, "error", [("note", repr(e), "")])
        write_meta(out / "meta.json", {**meta, "error": traceback.format_exc()})
        return RunResult(run_id, asset_id, condition, seed, "error", str(out), error=repr(e))


def _simulate(model, info, scene_sha, cfg, cav, r, ball_mass, asset_id, run_id, out, base, meta,
              seed, condition, material, video, plot):
    b = cfg["ball"]
    data = mujoco.MjData(model)
    jb = model.joint("ball_free")
    qb, vb = int(jb.qposadr[0]), int(jb.dofadr[0])
    bid_a, bid_b = info.body_id, model.body(BALL).id
    c_local = np.array(cav["opening_center_xyz_m"])
    r_open = cav["opening_inscribed_radius_m"]

    # 1) 에셋 배치 (seed 별 흔들기, 최저점 1 mm 위)
    rng = np.random.default_rng(seed)
    q_pert, dpos, pert = perturb(rng, cfg)
    place_asset(model, data, info, q_pert, dpos, cfg["place_height_m"])
    diag = bbox_diag(model, data, info)
    floor_meta, a_meta = asset_meta(model, info, material)
    a_meta["collision_shape"] = condition
    meta.update(scene_xml_sha256=scene_sha, perturb=pert, floor=floor_meta, asset=a_meta,
                bbox_diag_mm=diag * 1000,
                probe_tool={"condim": b["condim"], "friction": list(b["friction"]),
                            "priority": b["priority"], "radius_m": r, "mass_kg": ball_mass,
                            "density": b["density"], "radius_ratio": b["radius_ratio"]})

    sampler = StateSampler(model, info)
    warn0 = sampler.warnings(data)
    rows, extra = [], []
    released = False
    max_pen = 0.0

    def log():
        nonlocal max_pen
        s = sampler.sample(data)
        rows.append(StateSampler.ts_row(s))
        max_pen = max(max_pen, s["max_pen"] * 1000)
        if not released:                              # 공을 놓기 전은 빈칸 (review 도구 규칙)
            extra.append([""] * 9)
            return
        pl = data.xmat[bid_a].reshape(3, 3).T @ (data.xpos[bid_b] - data.xpos[bid_a])
        inside = int(np.linalg.norm(pl[:2] - c_local[:2]) < r_open)
        extra.append([*(data.xpos[bid_b] * 1000), *(pl * 1000),
                      (cav["rim_z_m"] - (pl[2] - r)) * 1000, inside,
                      float(np.linalg.norm(data.qvel[vb:vb + 3])) * 1000])

    def diverged():
        return has_nan(data) or sampler.warnings(data) > warn0

    recs = []
    status = "ok"
    try:
        # 2) 에셋 사전 안착
        det_a = SettleDetector.from_cfg(cfg)
        t_pre = None
        while data.time < cfg["presettle_max_s"] - 1e-9:
            log()
            mujoco.mj_step(model, data)
            if diverged():
                status = "diverged"
                break
            s = sampler.sample(data)
            t_pre = det_a.update(data.time, np.linalg.norm(s["v"]), np.linalg.norm(s["w"]))
            if t_pre is not None:
                break

        if status == "ok":
            # 3) 공 배치: 입구 중심(에셋 좌표) → world
            xa = data.xpos[bid_a].copy()
            Ra = data.xmat[bid_a].reshape(3, 3).copy()
            c_world = xa + Ra @ c_local
            bxy = rng.uniform(-1, 1, 2) * cfg["perturb"]["pos_mm"] / 1000.0
            release = [c_world[0] + bxy[0], c_world[1] + bxy[1], c_world[2] + r + b["drop_clearance_m"]]
            data.qpos[qb:qb + 3] = release
            data.qpos[qb + 3:qb + 7] = [1, 0, 0, 0]
            data.qvel[vb:vb + 6] = 0
            mujoco.mj_forward(model, data)
            t_release = data.time
            released = True
            asset_xy0 = xa[:2].copy()
            pert["ball_dx_mm"], pert["ball_dy_mm"] = float(bxy[0] * 1000), float(bxy[1] * 1000)
            meta.update(ball_release_xyz_m=[float(x) for x in release], t_release_s=t_release)

            if video:
                from common.recorder import ClipRecorder
                vc = cfg["video"]
                # 2026-12-03 합의 (홍주영): collision 영상은 옆에서 거의 수평으로 찍어 공 높이가 보이게,
                # visual 영상은 불투명해서 옆에서는 공이 안 보이므로 위에서 45° 로 찍습니다.
                # 화면만 바꾸는 값이라 측정값과 common_hash 에 영향이 없습니다.
                col_ids = list(info.col_geoms)
                # 반투명 단색: 안쪽 공이 보이게. 재질(material)이 있으면 그 색이 우선이라 재질을 뗍니다 (화면 전용)
                model.geom_matid[col_ids] = -1
                model.geom_rgba[col_ids] = [*vc["collision_rgb"], vc["collision_alpha"]]
                for kind in ("visual", "collision"):
                    rc = ClipRecorder(model, cfg, out / f"clip_{kind}.mp4", kind,
                                      overlay=kind in vc.get("overlay_on", []))
                    rc.elev = np.radians(vc[f"cam_elevation_deg_{kind}"])
                    rc.next_t = data.time
                    recs.append(rc)
            vcfg = cfg["video"]
            cam_dist = max(diag * vcfg["cam_dist_factor"], vcfg["cam_min_dist_m"])
            cam_target = np.array([c_world[0], c_world[1], 0.5 * c_world[2]])

            enable_energy(model)
            mujoco.mj_forward(model, data)
            e0 = total_energy(data)
            e_max = e0
            det_b = SettleDetector.from_cfg(cfg)
            t_ball = None
            min_z_in = np.inf
            t_end = t_release + cfg["max_time_s"]
            while data.time < t_end - 1e-9:
                log()
                for rc in recs:
                    rc.maybe_capture(data, text=f"{asset_id} | {TEST} {condition} | seed {seed}\n"
                                                f"t={data.time - t_release:5.2f}s",
                                     target=cam_target, dist=cam_dist)
                mujoco.mj_step(model, data)
                if diverged():
                    status = "diverged"
                    break
                e_max = max(e_max, total_energy(data))
                if e_max - e0 > cfg["diverge_energy_pct"] / 100.0 * abs(e0):
                    status = "diverged"
                    break
                pl = data.xmat[bid_a].reshape(3, 3).T @ (data.xpos[bid_b] - data.xpos[bid_a])
                if np.linalg.norm(pl[:2] - c_local[:2]) < r_open:
                    min_z_in = min(min_z_in, pl[2])
                w_ball = data.qvel[vb + 3:vb + 6]
                t_ball = det_b.update(data.time, np.linalg.norm(data.qvel[vb:vb + 3]),
                                      np.linalg.norm(w_ball))
                if t_ball is not None:
                    break
            if status == "ok" and t_ball is None:
                status = "unsettled"
            # 지표용 상태를 먼저 읽고 영상 꼬리 0.5 s 를 돌립니다 (영상 유무와 결과가 같게)
            xa_end = data.xpos[bid_a].copy()
            Ra_end = data.xmat[bid_a].reshape(3, 3).copy()
            pb_local = Ra_end.T @ (data.xpos[bid_b] - xa_end)
            if recs:
                t_tail = data.time + 0.5
                while data.time < t_tail and not has_nan(data):
                    for rc in recs:
                        rc.maybe_capture(data, text=f"{asset_id} | {TEST} {condition} | seed {seed}\n"
                                                    f"t={data.time - t_release:5.2f}s",
                                         target=cam_target, dist=cam_dist)
                    mujoco.mj_step(model, data)
    finally:
        for rc in recs:
            rc.close()

    metrics = [("mass_kg", info.mass, "kg"), ("bbox_diag_mm", diag * 1000, "mm"),
               ("ball_radius", r * 1000, "mm"),
               ("asset_presettle_time_s", float(t_pre) if t_pre is not None else float("nan"), "s")]
    if released and status != "diverged":
        rim, floor_z = cav["rim_z_m"], cav["floor_z_m"]
        horiz = float(np.linalg.norm(pb_local[:2] - c_local[:2]))
        passed = int(pb_local[2] < rim - r and horiz < r_open * cfg["pass"]["inside_radius_scale"])
        depth = rim - (pb_local[2] - r)
        tilt_end = float(np.degrees(np.arccos(np.clip(Ra_end[2, 2], -1, 1))))
        metrics += [
            ("probe_pass", passed, "bool"),
            ("probe_depth", depth * 1000, "mm"),
            ("probe_depth_ratio", 100.0 * depth / cav["depth_m"], "%"),
            ("probe_floor_gap", ((pb_local[2] - r) - floor_z) * 1000, "mm"),
            ("probe_center_offset", horiz * 1000, "mm"),
            ("probe_max_depth", (rim - (min_z_in - r)) * 1000 if np.isfinite(min_z_in) else 0.0, "mm"),
            ("ball_settle_time", float(t_ball - t_release) if t_ball is not None else float("nan"), "s"),
            ("asset_moved", float(np.linalg.norm(xa_end[:2] - asset_xy0)) * 1000, "mm"),
            ("asset_tilt_end", tilt_end, "deg"),
            ("peak_pen", max_pen, "mm"),
        ]
        metrics += pct_diag(metrics, ("probe_depth", "probe_floor_gap", "probe_max_depth",
                                      "probe_center_offset", "asset_moved", "peak_pen"), diag)

    write_summary(out / "summary.csv", base, status, metrics)
    write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    write_timeseries(out / f"timeseries_{TEST}.csv", PROBE_COLS,
                     [[row[0]] + e for row, e in zip(rows, extra)])
    write_meta(out / "meta.json", meta)
    mdict = {k: v for k, v, _ in metrics}
    if plot and released:
        try:
            plot_run(out, rows, extra, mdict, asset_id, seed, condition, cav)
        except Exception:
            traceback.print_exc()
    return RunResult(run_id, asset_id, condition, seed, status, str(out), mdict)


# ------------------------------------------------------------------ 그래프

def plot_run(out, rows, extra, mdict, asset_id, seed, condition, cav):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = np.array([r[0] for r in rows])
    ok = np.array([e[0] != "" for e in extra])
    depth = np.array([float(e[6]) if e[0] != "" else np.nan for e in extra])
    fig, ax = plt.subplots(figsize=(7.0, 3.2))
    ax.plot(t[ok], depth[ok], color="#2a78d6", lw=1.2)
    ax.axhline(cav["depth_m"] * 1000, color="#52514e", ls="--", lw=1)
    ax.text(t[ok][0], cav["depth_m"] * 1000, " hole floor", va="bottom", fontsize=8, color="#52514e")
    ax.axhline(0, color="#e4e3df", lw=1)
    ax.set_xlabel("t [s]")
    ax.set_ylabel("ball depth below rim [mm]")
    ax.set_title(f"{asset_id} | {condition} | seed {seed} | pass={mdict.get('probe_pass', '-')}",
                 fontsize=9)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "plot.png", dpi=110)
    plt.close(fig)
