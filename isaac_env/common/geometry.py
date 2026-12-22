"""자세·속도 계산 (numpy만 씀, Isaac 없이 시험 가능)

쿼터니언은 모두 (w, x, y, z) 순서입니다. MuJoCo 와 Isaac(USD) 이 같은 순서를 씁니다.
"""
from __future__ import annotations

import numpy as np


def qnorm(q) -> np.ndarray:
    q = np.asarray(q, dtype=float).reshape(4)
    return q / np.linalg.norm(q)


def qmul(a, b) -> np.ndarray:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
                     w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                     w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def qconj(q) -> np.ndarray:
    return np.array([q[0], -q[1], -q[2], -q[3]], dtype=float)


def rotate(q, v) -> np.ndarray:
    """쿼터니언 q 로 벡터 v 를 돌립니다 (body → world)."""
    q = qnorm(q)
    u = q[1:]
    t = 2.0 * np.cross(u, v)
    return np.asarray(v, float) + q[0] * t + np.cross(u, t)


def quat_angle_deg(q0, q1) -> float:
    """두 자세 사이의 회전각 [deg]. MuJoCo common/metrics.py 와 같은 식."""
    d = abs(float(np.dot(qnorm(q0), qnorm(q1))))
    return float(np.degrees(2.0 * np.arccos(min(1.0, d))))


def com_world(origin, q, com_local) -> np.ndarray:
    """body 원점 위치 + 자세 + 질량 중심(body 좌표) → 질량 중심 world 위치."""
    return np.asarray(origin, float) + rotate(q, com_local)


def origin_from_com(com_w, q, com_local) -> np.ndarray:
    """MuJoCo 기록(질량 중심 world 위치)으로 Isaac body 원점 위치를 구합니다."""
    return np.asarray(com_w, float) - rotate(q, com_local)


def angvel_from_quats(q_prev, q_next, dt) -> np.ndarray:
    """두 자세 차이로 world 각속도 [rad/s] 를 구합니다.

    Isaac API 의 각속도 단위(rad/s, deg/s)에 기대지 않으려고 자세에서 직접 계산합니다.
    """
    q_prev, q_next = qnorm(q_prev), qnorm(q_next)
    dq = qmul(q_next, qconj(q_prev))
    if dq[0] < 0:                       # 같은 회전의 짧은 쪽
        dq = -dq
    s = np.linalg.norm(dq[1:])
    if s < 1e-12:
        return np.zeros(3)
    angle = 2.0 * np.arctan2(s, dq[0])
    return dq[1:] / s * angle / dt


def ts_row(t, com_m, q, v_m_s, w_rad_s, ncon, max_pen_mm) -> list:
    """timeseries.csv 공통 16열 한 줄. 단위는 MuJoCo 와 같음 (mm, mm/s, deg/s)."""
    return [float(t), *(np.asarray(com_m) * 1000.0), *qnorm(q),
            *(np.asarray(v_m_s) * 1000.0), *np.degrees(np.asarray(w_rad_s)),
            int(ncon), float(max_pen_mm)]
