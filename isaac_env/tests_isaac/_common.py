"""검사 모듈 공통 (numpy만 씀)"""
from __future__ import annotations

import numpy as np


def pct_diag(metrics: list, keys, diag_m: float) -> list:
    """mm 지표마다 바운딩박스 대각선 대비 % 를 추가합니다. MuJoCo tests/_base.py 와 같은 식."""
    have = {k: v for k, v, _ in metrics}
    out = []
    for k in keys:
        v = have.get(k)
        if isinstance(v, float) and np.isfinite(v):
            out.append((k.replace("_mm", "") + "_pct_diag", v / (diag_m * 1000) * 100, "%"))
    return out


class TestSpec:
    """runner.py 가 부르는 검사별 정의. 하위 클래스가 아래 세 개를 채웁니다."""
    TEST = ""
    EXTRA_COLS: list[str] = []
    settle_from_s = 0.0          # 이 시각 이후의 상태만 안착 판정에 넣음

    def __init__(self, tcfg: dict, common: dict):
        self.tcfg = tcfg
        self.common = common

    def max_time_s(self) -> float:
        return float(self.tcfg.get("max_time_s", self.common["max_time_s"]))

    def begin(self, scene, s: dict, start: dict) -> None:
        """첫 상태를 읽은 직후 한 번 부릅니다."""

    def start_metrics(self) -> list:
        """발산해도 남길 시작 조건 지표."""
        return []

    def meta(self) -> dict:
        """meta.json 에 더할 검사별 값."""
        return {}

    def extra_row(self, s: dict) -> list:
        raise NotImplementedError

    def should_stop(self, t: float, t_contact, t_settled) -> bool:
        return False

    def analyse(self, rows, extra, diag_m, t_contact, t_settled, com_start) -> list:
        raise NotImplementedError
