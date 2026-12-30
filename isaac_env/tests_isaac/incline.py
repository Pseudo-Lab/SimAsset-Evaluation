"""빗면 (incline) Isaac 판

MuJoCo simasset_env/tests/incline.py 의 장면 좌표, 운동 모드 판정, analyse() 를 옮겼습니다.
  장면: 45° 빗면 표면의 아래 끝(foot)이 원점, 내리막 +x.  d = (cosθ, 0, -sinθ), n = (sinθ, 0, cosθ)
  종료: 0.2 s 이후의 안착 판정 + 1 s 더 기록, 상한 8 s
다른 점
  - 시작 자세는 MuJoCo 기록을 그대로 씁니다. Isaac 단독 에셋만 Isaac 에서 안착시켜 만듭니다 (runner.py)
  - 예측과 mu_applied 는 MuJoCo 값이 아니라 에셋 USD 재질 값으로 계산합니다.
    PhysX 는 정지·동마찰이 따로라서 "미끄러지기 시작하는가"는 정지마찰, 가속도는 동마찰을 씁니다
  - 접촉점 속도는 힘이 실린 PhysX 접촉점의 평균 위치에서 v + ω × r 로 구합니다. 접촉이 없으면 nan
"""
from __future__ import annotations

import numpy as np

from common.geometry import qconj, qmul, rotate
from tests_isaac._common import TestSpec, pct_diag

ACCEL_PRED_EPS = 1e-6           # MuJoCo 와 같음 (이슈 #30)
SETTLE_FROM_S = 0.2             # 놓자마자의 정지 상태를 안착으로 보지 않음 (MuJoCo 와 같음)
AFTER_SETTLE_S = 1.0            # 안착 뒤 더 기록 (MuJoCo 와 같음)
FLAT_SPOT = (3.0, 0.0)          # Isaac 단독 에셋을 먼저 안착시키는 자리 (MuJoCo 와 같음)
# Isaac 단독 에셋의 출발 위치 규칙. MuJoCo config.yaml tests.incline 값.
# conditions.yaml 의 tests.incline.start 에 적으면 그 값을 씁니다. 지금 conditions.yaml 을 고치면 파일 해시가
# 바뀌어 이미 끝난 물리 결과의 자세 재생이 거부되므로 기본값을 여기에 둡니다.
START_DEFAULTS = dict(pre_settle_max_s=3.0, start_gap_m=0.002, start_margin_m=0.01,
                      travel_body_mult=5.0, travel_min_m=0.3)

_MODE_RANK = {"average": 0, "min": 1, "multiply": 2, "max": 3}


def slope_axes(theta):
    d = np.array([np.cos(theta), 0.0, -np.sin(theta)])
    n = np.array([np.sin(theta), 0.0, np.cos(theta)])
    return d, n


def ramp_pose(tcfg):
    """(중심 위치, 자세 wxyz, 크기 [L, W, T]). 표면 아래 끝이 원점."""
    th = np.radians(tcfg["angle_deg"])
    r = tcfg["ramp"]
    d, n = slope_axes(th)
    size = np.array([r["length_m"], r["width_m"], r["thickness_m"]], dtype=float)
    return (-(size[0] / 2) * d - (size[2] / 2) * n,
            np.array([np.cos(th / 2), 0.0, np.sin(th / 2), 0.0]), size)


def combined_friction(asset, surface, asset_mode, surface_mode):
    """PhysX 결합 규칙. 두 재질의 방식이 다르면 우선순위가 높은 쪽(average < min < multiply < max)."""
    mode = max((asset_mode or "average", surface_mode), key=_MODE_RANK.__getitem__)
    return float({"average": (asset + surface) / 2, "min": min(asset, surface),
                  "multiply": asset * surface, "max": max(asset, surface)}[mode])


def linear_fit_slope(t, y):
    """MuJoCo common/metrics.py 와 같음."""
    t, y = np.asarray(t), np.asarray(y)
    if len(t) < 3:
        return float("nan"), float("nan")
    A = np.vstack([t, np.ones_like(t)]).T
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    ss_res = float(np.sum((y - A @ coef) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2)) or 1e-30
    return float(coef[0]), 1.0 - ss_res / ss_tot


def classify(win, rules):
    """MuJoCo tests/incline.py 의 _classify 와 같음."""
    ok = (win["speed"] > 1e-3) & ~np.isnan(win["v_contact"])
    slip = float(np.mean(win["v_contact"][ok]) / np.mean(win["speed"][ok])) if ok.sum() > 3 else float("nan")
    slipping = np.isnan(slip) or slip >= rules["slip_ratio_min"]
    if slipping and win["max_tilt"] < rules["slide_max_rot_deg"]:
        return "sliding", slip
    if not slipping and win["h_range_mm"] < max(1.0, rules["roll_max_com_rise_pct"] / 100 * win["diag_mm"]):
        return "rolling", slip
    if win["max_tilt"] >= rules["topple_min_tilt_deg"]:
        return "toppling", slip
    return ("sliding" if slipping else "toppling"), slip


def start_on_ramp(tcfg, points_body, q_rest, q_pert, dpos, yaw_deg):
    """Isaac 단독 에셋용. MuJoCo place_on_ramp 와 같은 규칙으로 (body 원점, 자세, 정보) 를 구합니다."""
    c = {**START_DEFAULTS, **tcfg.get("start", {})}
    th, yaw = np.radians(tcfg["angle_deg"]), np.radians(yaw_deg)
    d, n = slope_axes(th)
    q_slope = np.array([np.cos(th / 2), 0.0, np.sin(th / 2), 0.0])
    q_yaw = np.array([np.cos(yaw / 2), 0.0, 0.0, np.sin(yaw / 2)])
    q = qmul(q_slope, qmul(q_yaw, qmul(q_pert, q_rest)))
    R = np.column_stack([rotate(q, e) for e in np.eye(3)])
    pts = np.asarray(points_body, float) @ R.T
    u, h = -(pts @ d), pts @ n
    body_len = float(np.ptp(u))
    travel_max = tcfg["ramp"]["length_m"] - body_len - c["start_margin_m"]
    if travel_max <= 0:
        raise ValueError("에셋이 빗면보다 깁니다")
    want = max(c["travel_min_m"], c["travel_body_mult"] * body_len)
    travel = min(want, travel_max)
    origin = (-(travel - u.min()) + dpos[0]) * d + (c["start_gap_m"] - h.min()) * n + np.array([0, dpos[1], 0])
    return origin, q, dict(travel_m=float(travel), body_len_slope_mm=body_len * 1000,
                           travel_clamped=int(want > travel_max), yaw_deg=float(yaw_deg))


class Incline(TestSpec):
    TEST = "incline"
    EXTRA_COLS = ["s_along_mm", "h_normal_mm", "tilt_deg", "v_contact_mm_s", "on_ramp", "on_floor"]
    settle_from_s = SETTLE_FROM_S

    def begin(self, scene, s, start: dict):
        """start: MuJoCo summary 값(문자열 가능) 또는 start_on_ramp 의 정보."""
        self.th = np.radians(self.tcfg["angle_deg"])
        self.g = abs(float(self.common["gravity"][2]))
        self.d, self.n = slope_axes(self.th)
        self.com0 = np.array(s["com"], copy=True)
        self.up_body = rotate(qconj(s["quat"]), self.n)
        self.t_ramp = self.t_land = None

        def num(key):
            try:
                return float(start[key])
            except (KeyError, TypeError, ValueError):
                return float("nan")
        self.start = {k: num(k) for k in ("yaw_deg", "travel_m", "body_len_slope_mm", "travel_clamped",
                                          "theta_tip_pred_deg")}
        self.mu_s, self.mu_d = self._friction(scene)
        self.pred = self._predict()

    @staticmethod
    def _friction(scene):
        """(정지, 동) 마찰. 재질마다 다르거나 재질 없는 충돌 형상이 있으면 (None, None)."""
        if scene.colliders_without_material or not scene.materials:
            return None, None
        sm = scene.surface_values
        pairs = {(combined_friction(m["static_friction"], sm["static_friction"],
                                    m.get("friction_combine_mode"), sm["friction_combine_mode"]),
                  combined_friction(m["dynamic_friction"], sm["dynamic_friction"],
                                    m.get("friction_combine_mode"), sm["friction_combine_mode"]))
                 for m in scene.materials.values()}
        return pairs.pop() if len(pairs) == 1 else (None, None)

    def _predict(self):
        tip = self.start["theta_tip_pred_deg"]
        tan_th, tip_ratio = np.tan(self.th), np.tan(np.radians(tip))
        if np.isnan(tip) or self.mu_s is None:
            mode = "unknown"
        elif tip < 1.0:
            mode = "rolling"
        elif tan_th > self.mu_s:
            mode = "toppling" if self.mu_d > tip_ratio else "sliding"
        else:
            mode = "toppling" if tan_th > tip_ratio else "static"
        nan = float("nan")
        return dict(mode_pred=mode,
                    theta_slide=nan if self.mu_s is None else float(np.degrees(np.arctan(self.mu_s))),
                    accel_pred=nan if self.mu_d is None else
                    float(self.g * (np.sin(self.th) - self.mu_d * np.cos(self.th))))

    def start_metrics(self):
        st = self.start
        body = st["body_len_slope_mm"] / 1000
        return [("yaw_deg", st["yaw_deg"], "deg"), ("travel_m", st["travel_m"], "m"),
                ("body_len_slope_mm", st["body_len_slope_mm"], "mm"),
                ("travel_body_lengths", st["travel_m"] / body if body else float("nan"), ""),
                ("travel_clamped", st["travel_clamped"], "bool"),
                ("mu_applied", self.mu_d if self.mu_d is not None else "mixed", ""),
                ("theta_slide_pred_deg", self.pred["theta_slide"], "deg"),
                ("theta_tip_pred_deg", st["theta_tip_pred_deg"], "deg"),
                ("mode_pred", self.pred["mode_pred"], "")]

    def meta(self):
        return dict(friction_applied=dict(static=self.mu_s, dynamic=self.mu_d, note="바닥 재질과 결합한 값. None 이면 혼합 또는 미지정"),
                    v_contact_source="mean position of loaded PhysX contact points, v + w x r")

    def extra_row(self, s):
        on_ramp, on_floor = int(s["on_ramp"]), int(s["on_ground"])
        if on_ramp and self.t_ramp is None:
            self.t_ramp = s["t"]
        if on_floor and self.t_land is None:
            self.t_land = s["t"]
        ref = self.n if self.t_land is None else np.array([0.0, 0.0, 1.0])
        tilt = float(np.degrees(np.arccos(np.clip(rotate(s["quat"], self.up_body) @ ref, -1, 1))))
        surf = self.n if (on_ramp and not on_floor) else np.array([0.0, 0.0, 1.0])
        vc = s["v_contact"]
        vc_mm = float("nan") if vc is None else float(np.linalg.norm(vc - (vc @ surf) * surf)) * 1000
        return [float((s["com"] - self.com0) @ self.d) * 1000, float(s["com"] @ self.n) * 1000,
                tilt, vc_mm, on_ramp, on_floor]

    def should_stop(self, t, t_contact, t_settled):
        return t_settled is not None and t - t_settled > AFTER_SETTLE_S

    def analyse(self, rows, extra, diag_m, t_contact, t_settled, com_start):
        A, E = np.asarray(rows, float), np.asarray(extra, float)
        cfg, fit, rules = self.tcfg, self.tcfg["fit"], self.tcfg["mode_rules"]
        t, v = A[:, 0], A[:, 8:11] / 1000.0
        v_s = v @ self.d
        speed_xy = np.linalg.norm(v[:, :2], axis=1)
        t_ramp, t_land, pred, mu = self.t_ramp, self.t_land, self.pred, self.mu_d
        nan = float("nan")
        m: list[tuple] = []

        # ---- 빗면 구간: 처음 빗면에 닿은 뒤부터 바닥에 닿기 전까지
        end = t_land if t_land is not None else t[-1] + 1
        ramp = (t >= (t_ramp if t_ramp is not None else t[-1] + 1)) & (t < end)
        moved = (ramp & (np.abs(v_s) * 1000 > cfg["static_speed_mm_s"])).sum() * self.common["physics_dt"] > 0.1 \
            or t_land is not None
        w = ramp & (t >= (t_ramp or 0) + fit["skip_after_contact_s"])
        unresolved = t_ramp is None and t_land is None   # 어느 면에 닿았는지 끝까지 모름. 멈춘 것(static)과 구분
        if unresolved:
            mode, slip = "unknown", nan
        elif moved and w.any():
            mode, slip = classify(dict(speed=np.linalg.norm(v[w], axis=1), v_contact=E[w, 3] / 1000.0,
                                       max_tilt=float(E[w, 2].max()), h_range_mm=float(np.ptp(E[w, 1])),
                                       diag_mm=diag_m * 1000), rules)
        else:
            mode, slip = ("static" if not moved else "unknown"), nan
        m += [("motion_mode", mode, ""), ("slip_ratio", slip, "")]
        if "unknown" not in (mode, pred["mode_pred"]):   # 모르는 쪽이 있으면 일치 여부를 집계하지 않음
            m += [("mode_match", int(mode == pred["mode_pred"]), "bool")]
        m += [("left_ramp", "undefined" if unresolved else int(t_land is not None), "bool")]
        if unresolved:
            m += [("note", "contact force observed but contact surface never identified; motion mode excluded"
                   if t_contact is not None else "no contact observed; motion mode excluded", "")]
        if mode == "sliding" and w.sum() >= fit["min_points"]:
            a, r2 = linear_fit_slope(t[w], v_s[w])
            ap = pred["accel_pred"]
            mu_k = (self.g * np.sin(self.th) - a) / (self.g * np.cos(self.th))
            m += [("accel_m_s2", a, "m/s2"), ("accel_fit_r2", r2, ""), ("accel_pred_m_s2", ap, "m/s2"),
                  ("accel_err_pct", (a - ap) / ap * 100 if abs(ap) > ACCEL_PRED_EPS else nan, "%"),
                  ("mu_k_eff", float(mu_k), ""),
                  ("mu_k_err_pct", float((mu_k - mu) / mu * 100) if mu else nan, "%"),
                  ("max_lift_mm", float((E[w, 1] - E[w, 1][0]).max()), "mm"),
                  ("ramp_fit_duration_s", float(t[w][-1] - t[w][0]), "s")]

        # ---- 바닥 구간
        if t_land is not None:
            i_land = int(np.searchsorted(t, t_land))
            v_exit = float(np.linalg.norm(v[max(i_land - 1, 0)]))
            body = self.start["body_len_slope_mm"]
            m += [("ramp_exit_speed_mm_s", v_exit * 1000, "mm/s"), ("runout_mm", float(A[-1, 1]), "mm"),
                  ("runout_body_lengths", float(A[-1, 1]) / body if body else nan, "")]
            w = (E[:, 5] == 1) & (E[:, 4] == 0) & (t >= t_land + fit["floor_skip_after_landing_s"])
            if t_settled is not None:
                w &= t <= t_settled
            w &= speed_xy * 1000 > fit["floor_min_speed_mm_s"]
            if w.sum() >= fit["min_points"]:
                fm, fs = classify(dict(speed=np.linalg.norm(v[w], axis=1), v_contact=E[w, 3] / 1000.0,
                                       max_tilt=float(np.ptp(E[w, 2])), h_range_mm=float(np.ptp(A[w, 3])),
                                       diag_mm=diag_m * 1000), rules)
                v0 = float(speed_xy[w][0])
                m += [("floor_motion_mode", fm, ""), ("floor_slip_ratio", fs, ""),
                      ("floor_speed_after_landing_mm_s", v0 * 1000, "mm/s")]
                if v_exit > 0:
                    m += [("landing_speed_loss_pct", (1 - v0 / v_exit) * 100, "%")]
        if t_settled is not None:
            m += [("settle_time_s", float(t_settled), "s")]
        drift = float(abs(A[-1, 2] - A[0, 2]))
        on = (t >= (t_ramp if t_ramp is not None else t[-1] + 1)) & (t < end)
        m += [("lateral_drift_mm", drift, "mm"), ("lateral_drift_pct_diag", drift / (diag_m * 1000) * 100, "%"),
              ("max_tilt_on_ramp_deg", float(E[on, 2].max()) if on.any() else nan if unresolved else 0.0, "deg")]
        m += pct_diag(m, ("runout_mm", "max_lift_mm"), diag_m)
        return m
