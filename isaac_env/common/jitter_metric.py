"""떨림 지표 jitter / drift / jitter_prev / amplitude (공통규약 v3 6장 "떨림 판정", settle 전용)

안착 판정을 쓰지 않습니다. 정해진 시간 구간의 질량 중심 속도와 각속도로 계산합니다.
물체가 완전히 멈춰 있으면 모든 값이 0 입니다.

  jitter    = RMS(v − 평균 v) + r × RMS(ω − 평균 ω)       제자리에서 오락가락하는 성분 [mm/s]
  drift     = |평균 v| + r × |평균 ω|                      한 방향으로 꾸준히 움직이는 성분 [mm/s]
  amplitude = 구간 안에서 질량 중심 위치의 peak-to-peak [mm]
              (x, y, z 축별 최댓값 − 최솟값을 구해 그 벡터의 길이를 씁니다. 규약에 축 처리가 적혀 있지 않아 고른 방식입니다)

  v: 질량 중심 선속도 [mm/s], ω: 각속도 [rad/s, world], r: 바운딩박스 대각선의 절반 [mm]
  RMS(벡터): sqrt(mean(|x|^2))
"""
from __future__ import annotations

import numpy as np


def _rms_norm(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.sum(x * x, axis=1)))) if len(x) else float("nan")


def window_metrics(t, com_mm, v_mm_s, w_rad_s, r_mm, t0, t1) -> dict:
    sel = (t >= t0 - 1e-9) & (t < t1 - 1e-9)
    if sel.sum() < 3:
        return dict(jitter=np.nan, drift=np.nan, amplitude=np.nan)
    v, w, p = v_mm_s[sel], w_rad_s[sel], com_mm[sel]
    vm, wm = v.mean(0), w.mean(0)
    jitter = _rms_norm(v - vm) + r_mm * _rms_norm(w - wm)
    drift = float(np.linalg.norm(vm)) + r_mm * float(np.linalg.norm(wm))
    amplitude = float(np.linalg.norm(np.ptp(p, axis=0)))
    return dict(jitter=jitter, drift=drift, amplitude=amplitude)


def settle_jitter(t, com_mm, v_mm_s, w_rad_s, r_mm, windows) -> dict:
    """windows = {"last": [7, 8], "prev": [6, 7]} (config.yaml tests.settle.jitter_windows_s)"""
    last = window_metrics(t, com_mm, v_mm_s, w_rad_s, r_mm, *windows["last"])
    prev = window_metrics(t, com_mm, v_mm_s, w_rad_s, r_mm, *windows["prev"])
    return dict(jitter=last["jitter"], drift=last["drift"], amplitude=last["amplitude"],
                jitter_prev=prev["jitter"], drift_prev=prev["drift"])


def classify(jd: dict, baseline_mm_s: float, amp_split_mm: float) -> str:
    """UI 표시용 상태 분류 (규약 6장 "상태 분류"). 발산은 호출하는 쪽에서 먼저 거릅니다.

    여러 조건이 같이 걸리면 '+' 로 잇습니다 (예: 흔들림+이동).
    """
    b = baseline_mm_s
    j, d, jp, a = jd["jitter"], jd["drift"], jd["jitter_prev"], jd["amplitude"]
    if any(not np.isfinite(x) for x in (j, d, jp)):
        return "unknown"
    tags = []
    if j > b:
        tags.append("contact_jitter" if a < amp_split_mm else "wobble")
    if d > b:
        tags.append("moving")
    if not tags:
        return "settling_late" if jp > b else "still"
    return "+".join(tags)


CLASS_KO = {"still": "정지", "settling_late": "안착 지연", "moving": "이동",
            "contact_jitter": "접촉 떨림", "wobble": "흔들림", "diverged": "발산", "unknown": "판정 불가"}


def class_ko(c: str) -> str:
    return "+".join(CLASS_KO.get(x, x) for x in c.split("+"))
