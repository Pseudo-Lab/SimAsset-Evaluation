"""공통 상태 기록과 지표 계산 (공통규약 v1, 6장)

시뮬레이션 안은 m, kg, rad. 출력(timeseries.csv, summary.csv)은 mm, s, deg 로 바꿉니다.
"""
from __future__ import annotations

import mujoco
import numpy as np

# timeseries.csv 공통 열 (공통규약 7장). 단위는 meta.json 의 timeseries_units 에 적습니다.
TS_COLS = ["t", "x", "y", "z", "qw", "qx", "qy", "qz",
           "vx", "vy", "vz", "wx", "wy", "wz", "ncon", "max_pen"]
TS_UNITS = {"t": "s", "x": "mm", "y": "mm", "z": "mm", "q*": "unit quaternion (world)",
            "v*": "mm/s (center of mass, world)", "w*": "deg/s (world)",
            "ncon": "count (asset contacts)", "max_pen": "mm (max penetration depth)"}


def quat_angle_deg(q0, q1) -> float:
    """두 자세 사이의 회전각 [deg]."""
    d = abs(float(np.dot(q0, q1)))
    return float(np.degrees(2.0 * np.arccos(min(1.0, d))))


class StateSampler:
    """매 step 에셋 상태를 읽습니다."""

    def __init__(self, model, info):
        self.m, self.info = model, info
        self.col = set(info.col_geoms)
        self._warn0 = None

    def warnings(self, data) -> int:
        return int(sum(w.number for w in data.warning))

    def sample(self, data) -> dict:
        m, i = self.m, self.info
        b = i.body_id
        q = data.qpos[i.free_qpos + 3:i.free_qpos + 7]
        v_org = data.qvel[i.free_dof:i.free_dof + 3]
        R = data.xmat[b].reshape(3, 3)
        w_world = R @ data.qvel[i.free_dof + 3:i.free_dof + 6]
        com = data.xipos[b].copy()
        v_com = v_org + np.cross(w_world, com - data.xpos[b])

        ncon, max_pen, cpts = 0, 0.0, []
        for k in range(data.ncon):
            c = data.contact[k]
            if c.geom1 in self.col or c.geom2 in self.col:
                ncon += 1
                max_pen = max(max_pen, -float(c.dist))
                cpts.append(c.pos.copy())
        # 접촉점의 속도 (미끄러짐 / 구름 구분용)
        if cpts:
            p = np.mean(cpts, axis=0)
            v_cp = v_org + np.cross(w_world, p - data.xpos[b])
        else:
            p, v_cp = None, None
        return dict(t=float(data.time), com=com, quat=q.copy(), v=v_com.copy(), w=w_world.copy(),
                    ncon=ncon, max_pen=max_pen, contact_pts=np.array(cpts) if cpts else None,
                    v_contact=v_cp)

    @staticmethod
    def ts_row(s: dict) -> list:
        return [s["t"], *(s["com"] * 1000), *s["quat"], *(s["v"] * 1000),
                *np.degrees(s["w"]), s["ncon"], s["max_pen"] * 1000]


def enable_energy(model) -> None:
    """data.energy (위치, 운동) 를 계산하게 합니다. 위치에너지 기준은 z=0 입니다."""
    model.opt.enableflags |= mujoco.mjtEnableBit.mjENBL_ENERGY


def total_energy(data) -> float:
    return float(data.energy[0] + data.energy[1])


def has_nan(data) -> bool:
    return not (np.all(np.isfinite(data.qpos)) and np.all(np.isfinite(data.qvel)))


def linear_fit_slope(t, y) -> tuple[float, float]:
    """y = a t + b 최소제곱. (a, R^2)"""
    t, y = np.asarray(t), np.asarray(y)
    if len(t) < 3:
        return float("nan"), float("nan")
    A = np.vstack([t, np.ones_like(t)]).T
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ coef
    ss_res = float(np.sum((y - pred) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2)) or 1e-30
    return float(coef[0]), 1.0 - ss_res / ss_tot
