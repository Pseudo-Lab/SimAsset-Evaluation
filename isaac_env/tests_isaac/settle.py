"""가만히 두기 (settle) Isaac 판

MuJoCo simasset_env/tests/settle.py 의 analyse() 를 그대로 옮겼습니다. 지표 이름과 계산식이 같습니다.
다른 점
  - 시작 자세는 MuJoCo 기록(최저점 1 mm 위, 흔들기 포함)을 그대로 씁니다 (runner.py)
  - peak_pen, rest_pen 은 PhysX 에서 관통 깊이를 아직 읽지 않아 기록하지 않습니다 (nan)
  - 8 s 고정 실행 (run_full_time)
"""
from __future__ import annotations

import numpy as np

from common.geometry import quat_angle_deg
from common.jitter_metric import class_ko, classify, settle_jitter
from tests_isaac._common import TestSpec, pct_diag

Q_UPRIGHT = np.array([1.0, 0.0, 0.0, 0.0])


class Settle(TestSpec):
    TEST = "settle"
    EXTRA_COLS = ["speed_mm_s", "ang_speed_deg_s", "tilt_deg", "on_floor"]

    def extra_row(self, s):
        return [float(np.linalg.norm(s["v"])) * 1000, float(np.degrees(np.linalg.norm(s["w"]))),
                quat_angle_deg(Q_UPRIGHT, s["quat"]), s["on_floor"]]

    def should_stop(self, t, t_contact, t_settled):
        return False                                     # 8 s 끝까지

    def analyse(self, rows, extra, diag_m, t_contact, t_settled, com_start):
        cfg = self.tcfg
        A = np.asarray(rows, dtype=float)
        E = np.asarray(extra, dtype=float)
        t = A[:, 0]
        com_mm = A[:, 1:4]
        v_mm_s = A[:, 8:11]
        w_rad_s = np.radians(A[:, 11:14])
        r_mm = diag_m * 1000 / 2
        m: list[tuple] = []
        jd = settle_jitter(t, com_mm, v_mm_s, w_rad_s, r_mm, cfg["jitter_windows_s"])
        cls = classify(jd, cfg["baseline_mm_s"], cfg["amp_split_mm"])
        m += [("jitter", jd["jitter"], "mm/s"), ("drift", jd["drift"], "mm/s"),
              ("jitter_prev", jd["jitter_prev"], "mm/s"), ("drift_prev", jd["drift_prev"], "mm/s"),
              ("amplitude", jd["amplitude"], "mm"),
              ("settle_class", cls, ""), ("settle_class_ko", class_ko(cls), "")]
        if t_settled is not None:
            m += [("settle_time_s", float(t_settled), "s")]
        disp = float(np.linalg.norm(com_mm[-1, :2] - np.asarray(com_start)[:2] * 1000))
        m += [("horizontal_disp_mm", disp, "mm"),
              ("tilt_final_deg", float(E[-1, 2]), "deg")]
        m += pct_diag(m, ("horizontal_disp_mm", "amplitude"), diag_m)
        return m
