"""회전 (spin) Isaac 판

무중력에서 에셋을 바닥 1 m 위에 띄우고 충돌 형상의 주축으로 2회전/s 돌립니다. 바닥에 닿지 않습니다.
파일의 관성이 형상과 맞으면 최소축과 최대축 회전은 유지되고, 어긋나면 축이 벗어납니다.
  - MuJoCo 기록이 있는 에셋: 회전축, 흔든 각속도, 놓는 위치를 MuJoCo 기록(meta.json, 시계열 첫 줄)에서 그대로 가져옵니다.
  - Isaac 단독 에셋: USD 충돌 형상으로 같은 규칙의 축을 계산합니다 (common/spin_math.py).
다른 점
  - 접촉이 없는 검사라 두 엔진의 결과가 다르면 엔진보다 USD 와 MJCF 의 관성 값 차이를 먼저 봅니다.
  - USD 에 관성이 없으면 PhysX 가 충돌 형상으로 계산하므로 거의 항상 통과합니다. meta.json 의 inertia_authored 와
    summary 의 note 에 남깁니다. 통과가 "관성이 맞다"는 뜻이 아닙니다.
  - 각속도와 각운동량은 자세 차이로 계산합니다. 첫 줄은 넣은 각속도를 적습니다.
"""
from __future__ import annotations

import numpy as np

from common.geometry import qconj, rotate
from common.spin_math import NOT_AUTHORED, deviation_metrics
from tests_isaac._common import TestSpec


class Spin(TestSpec):
    TEST = "spin"
    EXTRA_COLS = ["axis_dev_deg", "omega_deg_s", "energy_rel_pct", "angmom_rel_pct"]

    def begin(self, scene, s, start):
        """start: axis(body), omega0(body, rad/s), role, expected, decl_vs_geom, inertia_ratio, com_offset_mm, inertia, authored."""
        self.start = start
        self.axis = np.asarray(start["axis"], float)
        self.axis0 = rotate(s["quat"], self.axis)
        self.inertia = start["inertia"]
        self.e0 = self.l0 = None

    def motion(self, s):
        """(운동에너지, 각운동량 world). 관성을 모르면 None."""
        if self.inertia is None:
            return None
        w = rotate(qconj(s["quat"]), s["w"])
        body = self.inertia @ w
        return 0.5 * float(w @ body), rotate(s["quat"], body)

    def extra_row(self, s):
        # 0~180°. 회전축이 완전히 뒤집히면 180°
        dev = float(np.degrees(np.arccos(np.clip(rotate(s["quat"], self.axis) @ self.axis0, -1, 1))))
        energy = momentum = float("nan")
        m = self.motion(s)
        if m is not None:
            if self.e0 is None:
                self.e0, self.l0 = m
            energy = (m[0] - self.e0) / self.e0 * 100
            momentum = float(np.linalg.norm(m[1] - self.l0) / np.linalg.norm(self.l0)) * 100
        return [dev, float(np.degrees(np.linalg.norm(s["w"]))), energy, momentum]

    def start_metrics(self):
        st = self.start
        out = [("omega_rev_s", float(self.tcfg["omega_rev_s"]), "rev/s"), ("axis_role", st["role"], ""),
               ("expected_stable", st["expected"], "bool"),
               ("decl_vs_geom_axis_deg", st["decl_vs_geom"], "deg"), ("inertia_ratio", st["inertia_ratio"], ""),
               ("com_offset_mm", st["com_offset_mm"], "mm")]
        return out if st["authored"] else out + [("note", NOT_AUTHORED, "")]

    def analyse(self, rows, extra, *_):
        e = np.asarray(extra, float)
        drift = e[:, 3][np.isfinite(e[:, 3])]
        return [*deviation_metrics([r[0] for r in rows], e[:, 0], self.tcfg["axis_dev_flag_deg"]),
                ("momentum_drift_pct", float(drift.max()) if len(drift) else float("nan"), "%")]
