"""GPU 없이 하는 자체 점검 (Isaac 불필요)

    python3 tools/selfcheck.py <MuJoCo 결과 폴더>

1. 지표 이식 대조: MuJoCo 결과의 시계열을 Isaac 판 analyse() 에 넣어 MuJoCo summary.csv 와 같은 값이 나오는지
2. 속도 계산 대조: Isaac 판은 속도·각속도를 자세 차이로 구함. MuJoCo 가 기록한 속도와 얼마나 다른지,
   그 차이로 안착 시각(settle_time_s)이 바뀌는지
3. 자세 변환: 질량 중심 ↔ body 원점 변환이 왕복해서 맞는지
"""
from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from common.geometry import angvel_from_quats, com_world, origin_from_com, qnorm  # noqa: E402
from common.settle_detect import SettleDetector  # noqa: E402
from result_writer import load_conditions  # noqa: E402
from tests_isaac.drop import Drop  # noqa: E402
from tests_isaac.settle import Settle  # noqa: E402

SKIP = {"peak_pen", "rest_pen", "peak_pen_pct_diag", "rest_pen_pct_diag", "mass_kg", "bbox_diag_mm",
        "energy_increase_pct", "drop_height_mm", "settle_time_s", "first_contact_s"}


def read_csv(p):
    with open(p, encoding="utf-8") as f:
        r = list(csv.reader(f))
    return r[0], [[float(x) for x in row] for row in r[1:]]


def summary(p):
    out = {}
    with open(p, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out[r["metric"]] = r["value"]
    return out


def same(a, b):
    try:
        fa, fb = float(a), float(b)
    except ValueError:
        return str(a) == str(b)
    if math.isnan(fa) and math.isnan(fb):
        return True
    # MuJoCo 는 6자리로 저장하므로, 시계열을 다시 읽어 계산한 값은 0.001 단위까지 어긋날 수 있음
    return math.isclose(fa, fb, rel_tol=1e-4, abs_tol=1e-3)


def check_parity(root, cond):
    specs = {"settle": Settle, "drop": Drop}
    n_runs, n_vals, bad = 0, 0, []
    for test, Spec in specs.items():
        spec = Spec(cond["tests"][test], cond["common"])
        for d in sorted((Path(root) / test).glob("*/*_seed*")):
            _, rows = read_csv(d / "timeseries.csv")
            _, ext = read_csv(d / f"timeseries_{test}.csv")
            extra = [e[1:] for e in ext]
            s = summary(d / "summary.csv")
            diag = float(s["bbox_diag_mm"]) / 1000
            on_col = Spec.EXTRA_COLS.index("on_floor")
            t_contact = next((r[0] for r, e in zip(rows, extra) if e[on_col] == 1), None)
            t_set = None
            if "settle_time_s" in s:
                t_set = float(s["settle_time_s"]) + (t_contact if test == "drop" else 0.0)
            com_start = np.array(rows[0][1:4]) / 1000
            mine = {k: v for k, v, _ in spec.analyse(rows, extra, diag, t_contact, t_set, com_start)}
            n_runs += 1
            for k, v in mine.items():
                if k in SKIP or k not in s:
                    continue
                n_vals += 1
                if not same(v, s[k]):
                    bad.append((d.name, test, k, v, s[k]))
    return n_runs, n_vals, bad


def check_velocity(root, cond):
    """자세 차이로 구한 속도 vs MuJoCo 기록 속도, 그리고 안착 시각 차이"""
    dt = cond["common"]["physics_dt"]
    worst_v, worst_w, shift = 0.0, 0.0, []
    for d in sorted(Path(root).glob("*/*/*_seed*")):
        _, A = read_csv(d / "timeseries.csv")
        A = np.array(A)
        com = A[:, 1:4] / 1000
        q = A[:, 4:8]
        v_fd = np.vstack([np.zeros(3), np.diff(com, axis=0) / dt])
        w_fd = np.vstack([np.zeros(3)] + [angvel_from_quats(q[i - 1], q[i], dt) for i in range(1, len(q))])
        v_mj, w_mj = A[:, 8:11] / 1000, np.radians(A[:, 11:14])
        # 충돌 순간에는 차분 속도와 순간 속도가 크게 다르므로 중앙값으로 봄 [mm/s, deg/s]
        worst_v = max(worst_v, float(np.median(np.linalg.norm(v_fd[2:] - v_mj[2:], axis=1)) * 1000))
        worst_w = max(worst_w, float(np.degrees(np.median(np.linalg.norm(w_fd[2:] - w_mj[2:], axis=1)))))
        s = summary(d / "summary.csv")
        if "settle_time_s" not in s:
            continue
        test = d.parts[-3]
        Spec = Settle if test == "settle" else Drop
        on_col = Spec.EXTRA_COLS.index("on_floor")
        _, ext = read_csv(d / f"timeseries_{test}.csv")
        t_contact = next((e[0] for e in ext if e[1 + on_col] == 1), None)
        det = SettleDetector.from_cfg(cond["common"])
        t_set = None
        for i in range(1, len(A)):
            if t_contact is not None and A[i - 1, 0] >= t_contact - 1e-12:
                t_set = det.update(A[i, 0], np.linalg.norm(v_fd[i]), np.linalg.norm(w_fd[i]))
        ref = float(s["settle_time_s"]) + (t_contact if test == "drop" else 0.0)
        if t_set is not None:
            shift.append(abs(t_set - ref))
    return worst_v, worst_w, shift


def check_pose():
    rng = np.random.default_rng(0)
    worst = 0.0
    for _ in range(1000):
        q = qnorm(rng.normal(size=4))
        cl = rng.normal(size=3) * 0.1
        o = rng.normal(size=3)
        c = com_world(o, q, cl)
        worst = max(worst, float(np.abs(origin_from_com(c, q, cl) - o).max()))
    return worst


def main():
    root = sys.argv[1]
    cond = load_conditions(HERE / "conditions.yaml")
    n_runs, n_vals, bad = check_parity(root, cond)
    print(f"[1] 지표 이식: 실행 {n_runs}개, 값 {n_vals}개 비교, 다른 값 {len(bad)}개")
    for b in bad[:20]:
        print("    다름", b)
    wv, ww, shift = check_velocity(root, cond)
    print(f"[2] 속도: 차분 속도와 MuJoCo 속도 차이 중앙값 최대 {wv:.2e} mm/s, 각속도 {ww:.2e} deg/s; "
          f"안착 시각 차이 최대 {max(shift) if shift else float('nan'):.4f} s ({len(shift)}개 실행)")
    print(f"[3] 자세 변환 왕복 최대 오차 {check_pose():.2e} m")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
