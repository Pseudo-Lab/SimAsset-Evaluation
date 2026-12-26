"""낙하 (drop) Isaac 판

MuJoCo simasset_env/tests/drop.py 의 analyse() 와 종료 조건을 그대로 옮겼습니다.
  종료: 첫 접촉 뒤 안착 판정 + after_settle_s(1.5 s) 더 기록, min_time_s 이상, 상한 8 s
다른 점
  - 시작 자세는 MuJoCo 기록(최저점 1 m, base / tilt30, 흔들기 포함)을 그대로 씁니다 (runner.py)
  - 접촉 여부는 접촉 힘 > 1e-4 N (건동님 kit 와 같은 기준)
  - peak_pen, rest_pen 은 아직 기록하지 않습니다 (nan)
"""
from __future__ import annotations

import numpy as np

from common.geometry import quat_angle_deg
from tests_isaac._common import TestSpec, pct_diag

Q_UPRIGHT = np.array([1.0, 0.0, 0.0, 0.0])


class Drop(TestSpec):
    TEST = "drop"
    EXTRA_COLS = ["speed_mm_s", "tilt_deg", "on_floor", "height_mm"]

    def extra_row(self, s):
        return [float(np.linalg.norm(s["v"])) * 1000, quat_angle_deg(Q_UPRIGHT, s["quat"]),
                s["on_floor"], float(s["com"][2]) * 1000]

    def should_stop(self, t, t_contact, t_settled):
        c = self.tcfg
        return (t_settled is not None and t - t_settled >= c["after_settle_s"]
                and t >= c.get("min_time_s", 0.0))

    def analyse(self, rows, extra, diag_m, t_contact, t_settled, com_start):
        cfg = self.tcfg
        A = np.asarray(rows, dtype=float)
        E = np.asarray(extra, dtype=float)
        t = A[:, 0]
        m: list[tuple] = []
        if t_contact is None:
            m.append(("note", "no floor contact", ""))
            return m
        on = E[:, 2].astype(int)
        n_impacts = int(on[0] == 1) + int(np.sum((on[1:] == 1) & (on[:-1] == 0)))
        after = t >= t_contact
        z = E[:, 3]
        tilt_final = float(E[-1, 1])
        m += [("first_contact_s", float(t_contact), "s"),
              ("n_impacts", float(n_impacts), "count"),
              ("bounce_height_mm", float(z[after].max() - z[-1]), "mm"),
              ("tilt_final_deg", tilt_final, "deg"),
              ("toppled", int(tilt_final > cfg["topple_deg"]), "bool")]
        if t_settled is not None:
            m += [("settle_time_s", float(t_settled - t_contact), "s")]
            i_set = int(np.searchsorted(t, t_settled))
            slide = float(np.linalg.norm(A[i_set, 1:3] - np.asarray(com_start)[:2] * 1000))
            m += [("slide_mm", slide, "mm")]
        m += pct_diag(m, ("slide_mm", "bounce_height_mm"), diag_m)
        return m
