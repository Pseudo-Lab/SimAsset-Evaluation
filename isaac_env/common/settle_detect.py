"""정지 판정 is_settled() (공통규약 v1, 6장 [제안])

선속도 5 mm/s 미만, 각속도 0.05 rad/s 미만이 0.5 s 연속 유지되는 첫 시점을 안착으로 봅니다.
매 step 마다 update() 를 부르고, 안착 시점이 정해지면 그 시각(조건이 시작된 시각)을 돌려줍니다.
"""
from __future__ import annotations


class SettleDetector:
    def __init__(self, lin_vel_mm_s=5.0, ang_vel_rad_s=0.05, hold_s=0.5):
        self.lin = lin_vel_mm_s / 1000.0
        self.ang = ang_vel_rad_s
        self.hold = hold_s
        self._start = None
        self.settled_at = None

    @classmethod
    def from_cfg(cls, cfg: dict) -> "SettleDetector":
        s = cfg["settle"]
        return cls(s["lin_vel_mm_s"], s["ang_vel_rad_s"], s["hold_s"])

    def reset(self):
        self._start = None
        self.settled_at = None

    def update(self, t: float, lin_speed: float, ang_speed: float):
        """lin_speed [m/s], ang_speed [rad/s]. 안착이 확정되면 안착 시각을, 아니면 None."""
        if self.settled_at is not None:
            return self.settled_at
        if lin_speed < self.lin and ang_speed < self.ang:
            if self._start is None:
                self._start = t
            if t - self._start >= self.hold - 1e-9:
                self.settled_at = self._start
        else:
            self._start = None
        return self.settled_at


def is_settled(lin_speed: float, ang_speed: float, cfg: dict) -> bool:
    """한 순간의 조건만 확인합니다 (연속 유지 여부는 SettleDetector 가 셉니다)."""
    s = cfg["settle"]
    return lin_speed < s["lin_vel_mm_s"] / 1000.0 and ang_speed < s["ang_vel_rad_s"]
