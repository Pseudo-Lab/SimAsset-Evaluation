"""기록한 자세와 절점에서 수치를 계산합니다 (numpy 만 씀). 통과·불통과는 판정하지 않습니다."""
from __future__ import annotations

import numpy as np

from parts import lowest_z, quat_to_mat

MAX_SPEED = 50.0                     # [제안] m/s. 1 m 낙하는 4.4 m/s 라서 이보다 빠르면 계산이 터진 것으로 봄


def unpack(row, bodies):
    return {b: (row[i, :3], quat_to_mat(row[i, 3:])) for i, b in enumerate(bodies)}


def finite(row):
    return bool(np.isfinite(row).all() and np.abs(row).max() < 1e4)


def speeds(prev, cur, dt):
    """강체마다 원점 속력(m/s)과 각속도(rad/s)."""
    v = np.linalg.norm(cur[:, :3] - prev[:, :3], axis=1) / dt
    d = np.clip(np.abs((cur[:, 3:] * prev[:, 3:]).sum(1)) / np.linalg.norm(cur[:, 3:], axis=1)
                / np.linalg.norm(prev[:, 3:], axis=1), 0, 1)
    # 1e-4 rad 이하의 회전은 float32 반올림과 구분되지 않아 쿼터니언 차이로 계산
    s = np.where((cur[:, 3:] * prev[:, 3:]).sum(1) < 0, -1.0, 1.0)[:, None]
    w = np.minimum(2 * np.arccos(d), 2 * np.linalg.norm(cur[:, 3:] - s * prev[:, 3:], axis=1)) / dt
    return v, w


def parts_metrics(scene, t, rows, settled_at, status):
    """관절체 낙하·가만히 두기. rows: [시간, 강체, 7]."""
    ok = [r for r in rows if finite(r)]
    out = dict(duration_s=float(t[-1]), settle_time_s=settled_at)
    if not ok:
        return out, []
    poses = [unpack(r, scene.bodies) for r in ok]
    low = [lowest_z(scene.colliders, p) for p in poses[:: max(1, len(ok) // 800)] + [poses[-1]]]
    first, last = scene.start, poses[-1]
    r0, r1 = first[scene.root][1], last[scene.root][1]
    out["root_tilt_deg"] = float(np.degrees(np.arccos(np.clip((r1 @ scene.upright.T)[2, 2], -1, 1))))
    out["max_floor_penetration_mm"] = float(max(0.0, -min(low)) * 1000)
    out["final_floor_penetration_mm"] = float(max(0.0, -low[-1]) * 1000)
    # 첫 step 에 부품이 튄 거리. 0 에 가까워야 정상이고, 크면 부품끼리 겹친 채 시작했거나 관절 시작 위치가 어긋난 것
    jump = {b.rsplit("/", 1)[-1]: float(np.linalg.norm(poses[0][b][0] - first[b][0]) * 1000) for b in scene.bodies}
    out["start_jump_part"] = max(jump, key=jump.get)
    out["start_jump_mm"] = jump[out["start_jump_part"]]
    js = []
    for j in scene.joints:
        s = [j.state(p) for p in poses]
        pos = np.array([x["position"] for x in s])
        if j.type == "revolute":
            pos = np.degrees(np.unwrap(np.radians(pos)))
        js.append(dict(name=j.name, type=j.type, unit=j.unit if j.type != "fixed" else None, low=j.low, high=j.high,
                       start=float(j.state(first)["position"]), final=float(pos[-1]), min=float(pos.min()),
                       start_gap_mm=float(j.state(first)["gap_mm"]), max=float(pos.max()), over_limit=over(pos, j), max_gap_mm=float(max(x["gap_mm"] for x in s)),
                       final_gap_mm=float(s[-1]["gap_mm"]), max_twist_deg=float(max(x["twist_deg"] for x in s))))
    linked = {b for j in scene.joints for b in j.body}
    loose = {}
    for b in scene.bodies:                               # 관절 없이 얹힌 부품이 밑판에서 얼마나 벗어났나
        if b in linked or b == scene.root:
            continue
        d0 = r0.T @ (first[b][0] - first[scene.root][0])
        d1 = r1.T @ (last[b][0] - last[scene.root][0])
        loose[b.rsplit("/", 1)[-1]] = float(np.linalg.norm(d1 - d0) * 1000)
    if loose:
        out["loose_part_shift_mm"] = loose
    return out, js


def ramp_metrics(scene, t, rows):
    """빗면. 접촉 없이 자세만 보고 잽니다. 밑판(가장 무거운 부품 등)의 충돌 형상이 기준입니다."""
    from tests_isaac.incline import slope_axes
    d, n = slope_axes(np.radians(scene.ramp["angle_deg"]))
    cs, root = scene.colliders[scene.root] or [(np.zeros((1, 3)), 0.0)], scene.root
    along, tilt, low, deep = [], [], [], 0.0
    first = scene.start[root]
    up = first[1].T @ n
    length = scene.ramp["ramp"]["length_m"]
    for row in rows:
        if not finite(row):
            continue
        p, r = unpack(row, scene.bodies)[root]
        w = [(p + pts @ r.T, rad) for pts, rad in cs]
        along.append(float((p - first[0]) @ d))
        tilt.append(float(np.degrees(np.arccos(np.clip((r @ up) @ n, -1, 1)))))
        low.append(min(float(x[:, 2].min()) - rad for x, rad in w))
        for x, rad in w:                                 # 빗면 판 위에 있는 점만
            on = (x @ d < 0) & (x @ d > -length)
            if on.any():
                deep = max(deep, rad - float((x[on] @ n).min()))
    if not along:
        return dict(scene.ramp_start)
    landed = next((i for i, z in enumerate(low) if z <= 0.002), None)
    end = len(along) if landed is None else max(landed, 1)
    return dict(scene.ramp_start, root_slide_mm=max(along[:end]) * 1000, root_max_tilt_on_ramp_deg=max(tilt[:end]),
                root_reached_floor=landed is not None, floor_time_s=None if landed is None else float(t[landed]),
                max_ramp_penetration_mm=max(0.0, deep) * 1000)


def spin_metrics(scene, t, rows, flag_deg):
    """본체 회전. 지표 이름과 정의는 isaac_env 의 회전 검사와 같습니다."""
    from common.spin_math import deviation_metrics
    axis0 = scene.start[scene.root][1] @ scene.axis
    dev = [float(np.degrees(np.arccos(np.clip(quat_to_mat(r[0, 3:]) @ scene.axis @ axis0, -1, 1)))) for r in rows if finite(r)]
    out = dict(scene.info, duration_s=float(t[-1]))
    if dev:
        out.update({k: v if np.isfinite(v) else None for k, v, _ in deviation_metrics(t[:len(dev)], dev, flag_deg)})
    return out


def over(pos, j):
    if j.low is None:
        return None
    return float(max(0.0, j.low - pos.min(), pos.max() - j.high))


def sweep_metrics(scene, rows):
    """관절 검사: 끝까지 밀었을 때 도달했는지."""
    tg = scene.target
    j = next(x for x in scene.joints if x.name == tg["joint"])
    ok = [r for r in rows if finite(r)]
    s = [j.state(unpack(r, scene.bodies)) for r in ok]
    pos = np.array([x["position"] for x in s])
    if j.type == "revolute":
        pos = np.degrees(np.unwrap(np.radians(np.concatenate([[tg["start"]], pos]))))[1:]
    span = (j.high - j.low) if j.low is not None else abs(tg["goal"] - tg["start"])
    miss = float(abs(pos[-1] - tg["goal"]))
    return dict(**tg, limited=j.low is not None, final=float(pos[-1]), miss=miss,
                miss_pct=100 * miss / span if span else None, over_limit=over(pos, j),
                max_gap_mm=float(max(x["gap_mm"] for x in s)), max_twist_deg=float(max(x["twist_deg"] for x in s)))


# ---------------------------------------------------------------- 연체

def edges(elements):
    k = elements.shape[1]
    e = np.concatenate([elements[:, [a, b]] for a in range(k) for b in range(a + 1, k)])
    return np.unique(np.sort(e, axis=1), axis=0)


def tet_volumes(x, tets):
    a, b, c, d = (x[tets[:, i]] for i in range(4))
    return np.einsum("ij,ij->i", b - a, np.cross(c - a, d - a)) / 6


def tri_areas(x, tris):
    a, b, c = (x[tris[:, i]] for i in range(3))
    return np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2


def surface(tets, x):
    """사면체 메시의 겉면 삼각형 (바깥쪽이 앞면)."""
    flip = tet_volumes(x, tets) < 0
    t = tets.copy()
    t[flip] = t[flip][:, [0, 2, 1, 3]]
    f = np.concatenate([t[:, [0, 2, 1]], t[:, [0, 1, 3]], t[:, [0, 3, 2]], t[:, [1, 2, 3]]])
    _, idx, n = np.unique(np.sort(f, axis=1), axis=0, return_index=True, return_counts=True)
    return f[idx[n == 1]]


def soft_metrics(rest, elements, t, nodes, settled_at):
    """nodes: [시간, 절점, 3]. 원래 모양(rest) 대비 늘어남, 부피·넓이 변화, 뒤집힌 요소, 바닥 관통."""
    e = edges(elements)
    l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
    keep = l0 > 1e-9
    e, l0 = e[keep], l0[keep]
    volume = elements.shape[1] == 4
    size = tet_volumes if volume else tri_areas
    s0 = size(rest, elements)
    good = [x for x in nodes if np.isfinite(x).all() and np.abs(x).max() < 1e4]
    out = dict(duration_s=float(t[-1]), settle_time_s=settled_at, nodes=int(len(rest)), elements=int(len(elements)))
    if not good:
        return out
    sample = good[:: max(1, len(good) // 400)] + [good[-1]]
    stretch, change, bad, low = [], [], [], []
    for x in sample:
        r = np.linalg.norm(x[e[:, 0]] - x[e[:, 1]], axis=1) / l0 - 1
        s = size(x, elements)
        stretch.append((np.percentile(r, 99), r.max(), r.min()))
        change.append(s.sum() / s0.sum() - 1)
        bad.append(int((s * np.sign(s0) <= 0).sum()) if volume else 0)
        low.append(float(x[:, 2].min()))
    st = np.array(stretch) * 100
    name = "volume" if volume else "area"
    h0, h1 = np.ptp(sample[0][:, 2]), np.ptp(sample[-1][:, 2])
    out.update(max_stretch_p99_pct=float(st[:, 0].max()), max_stretch_pct=float(st[:, 1].max()),
               max_compress_pct=float(-st[:, 2].min()), final_stretch_p99_pct=float(st[-1, 0]),
               **{f"{name}_min_change_pct": float(min(change) * 100), f"{name}_max_change_pct": float(max(change) * 100),
                  f"final_{name}_change_pct": float(change[-1] * 100)},
               start_height_mm=float(h0 * 1000), final_height_mm=float(h1 * 1000),
               max_floor_penetration_mm=float(max(0.0, -min(low)) * 1000),
               final_floor_penetration_mm=float(max(0.0, -low[-1]) * 1000))
    if volume:
        out["max_inverted_elements"] = max(bad)
    return out


def soft_diagnostics(ts, nodes, common):
    """영상으로 줄이기 전 모든 물리 단계. 바닥 상면은 z=0이며 절점 높이는 접촉력과 다릅니다."""
    cfg = common["settle"]
    dt = common["physics_dt"]
    limit = cfg["lin_vel_mm_s"] / 1000
    rows = []
    start = prev = None
    longest = 0.0
    for t, x in zip(ts, nodes, strict=True):
        valid = np.isfinite(x).all()
        low = float(x[:, 2].min()) * 1000 if valid else None
        rms = None
        if valid and prev is not None:
            speeds = np.linalg.norm(x - prev, axis=1) / dt
            rms = float(np.sqrt((speeds ** 2).mean()))
        # 안착 판정 이후에도 구간이 끊기면 다시 셉니다. 첫 절점 표본은 속도 미측정입니다.
        if rms is None or rms >= limit:
            start = None
        elif start is None:
            start = t
        duration = t - start if start is not None else 0.0
        longest = max(longest, duration)
        rows.append(dict(time_s=t, node_speed_rms_mm_s=None if rms is None else rms * 1000,
                         lowest_node_z_mm=low, below_limit_s=duration))
        prev = x if valid else None
    heights = [r["lowest_node_z_mm"] for r in rows if r["lowest_node_z_mm"] is not None]
    return rows, dict(physics_dt_s=dt, samples=len(rows), limit_mm_s=cfg["lin_vel_mm_s"],
                      hold_s=cfg["hold_s"], longest_below_limit_s=longest,
                      final_below_limit_s=rows[-1]["below_limit_s"],
                      min_node_z_mm=min(heights, default=None), final_min_node_z_mm=rows[-1]["lowest_node_z_mm"])
