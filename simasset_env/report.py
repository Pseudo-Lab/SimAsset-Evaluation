"""검사 결과를 모아 한 장으로 봅니다.

  python report.py results/incline
  python report.py results/settle

만드는 파일 (results/incline/ 아래)
  all_summary.csv   모든 실행의 summary.csv 를 이어 붙인 것 (세로 형식 그대로)
  overview.png      에셋별 예측 시작각 vs 관측 시작각 (seed 별 점)
  index.html        에셋별 표 + 그래프 + 영상. 브라우저로 여세요
"""
from __future__ import annotations

import csv
import html
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

C_MEAS, C_PRED = "#2a78d6", "#eb6834"
C_TEXT, C_MUTED, C_GRID = "#0b0b0b", "#52514e", "#e4e3df"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return v


def load_runs(root: Path):
    runs = []
    for p in sorted(root.glob("*/*/summary.csv")):
        with open(p, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        r0 = rows[0]
        runs.append(dict(dir=p.parent, asset_id=r0["asset_id"], condition=r0["condition"],
                         material=r0["material"], seed=int(r0["seed"]), status=r0["status"],
                         m={r["metric"]: _num(r["value"]) for r in rows}, rows=rows))
    return runs


def write_all_summary(root: Path, runs):
    with open(root / "all_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = None
        for r in runs:
            for row in r["rows"]:
                if w is None:
                    w = csv.DictWriter(f, fieldnames=list(row.keys()))
                    w.writeheader()
                w.writerow(row)


def overview_plot(root: Path, runs):
    """에셋별 seed 점: 왼쪽 빗면 μ_k 오차(%), 오른쪽 바닥에서 간 거리(mm). 칸마다 축 하나."""
    ok = [r for r in runs if r["status"] in ("ok", "unsettled")]
    assets = sorted({r["asset_id"] for r in ok})
    if not assets:
        return None
    fig, axes = plt.subplots(1, 2, figsize=(9.0, 0.6 * len(assets) + 1.6), sharey=True)
    panels = [("mu_k_err_pct", "ramp mu_k error vs file [%]"), ("runout_mm", "run-out on floor [mm]")]
    for ax, (key, label) in zip(axes, panels):
        for i, a in enumerate(assets):
            rs = [r for r in ok if r["asset_id"] == a]
            vals = np.array([r["m"].get(key, np.nan) if isinstance(r["m"].get(key), float) else np.nan
                             for r in rs], dtype=float)
            vals = vals[np.isfinite(vals)]
            if len(vals) == 0:
                ax.text(0.02, i, "n/a", transform=ax.get_yaxis_transform(), va="center",
                        fontsize=8, color=C_MUTED)
                continue
            jit = np.linspace(-0.15, 0.15, len(vals)) if len(vals) > 1 else [0]
            ax.scatter(vals, i + np.asarray(jit), s=36, color=C_MEAS, edgecolor="white",
                       linewidth=1.5, zorder=3)
        if key == "mu_k_err_pct":
            ax.axvline(0, color=C_PRED, lw=1.5, ls="--", zorder=2)
        ax.set_xlabel(label, color=C_MUTED, fontsize=9)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            ax.spines[sp].set_color(C_GRID)
        ax.tick_params(colors=C_MUTED, labelsize=8)
        ax.grid(True, axis="x", color=C_GRID, lw=0.6)
    axes[0].set_yticks(range(len(assets)), assets, fontsize=9, color=C_TEXT)
    axes[0].set_ylim(-0.6, len(assets) - 0.4)
    axes[0].invert_yaxis()
    for i, a in enumerate(assets):
        rs = [r for r in ok if r["asset_id"] == a]
        mo, mp = rs[0]["m"].get("motion_mode", ""), rs[0]["m"].get("mode_pred", "")
        axes[1].text(1.02, i, f"{mo}" + ("" if mo == mp else f" (pred {mp})"),
                     transform=axes[1].get_yaxis_transform(), va="center", fontsize=8,
                     color=C_TEXT if mo == mp else "#c0392b")
    fig.suptitle("each dot = one seed.  dashed line = file value (0% error)", x=0.02, ha="left",
                 fontsize=9, color=C_MUTED)
    fig.tight_layout()
    path = root / "overview.png"
    fig.savefig(path, dpi=110, facecolor="#fcfcfb")
    plt.close(fig)
    return path


def _stat(vals):
    v = np.array([x for x in vals if isinstance(x, float) and np.isfinite(x)])
    if len(v) == 0:
        return "-"
    if len(v) == 1:
        return f"{v[0]:.3g}"
    return f"{v.mean():.4g} <span class=sd>± {v.std(ddof=1):.2g}</span>"


INCLINE_KEYS = [("motion_mode", "관측 모드"), ("mode_pred", "예측 모드"), ("mu_k_eff", "μ_k 역산"),
        ("mu_k_err_pct", "μ_k 오차 %"), ("accel_err_pct", "가속도 오차 %"), ("max_lift_mm", "들뜸 mm"),
        ("max_tilt_on_ramp_deg", "빗면 위 최대 기울기 °"), ("ramp_exit_speed_mm_s", "빗면 끝 속도 mm/s"),
        ("landing_speed_loss_pct", "착지 속도 손실 %"), ("runout_mm", "바닥 이동 mm"),
        ("lateral_drift_mm", "옆으로 샘 mm"), ("settle_time_s", "안착 시각 s"),
        ("peak_pen", "peak_pen mm"), ("rest_pen", "rest_pen mm"),
        ("energy_increase_pct", "에너지 증가 %")]

# 검사별 표 열과 설명. 새 검사를 추가하면 여기에 한 줄을 넣습니다.
VIEWS = {
    "incline": dict(title="빗면 검사 결과 (45°, 방식 B)", keys=INCLINE_KEYS, intro=(
        "45° 빗면에서 놓아 빗면 위 가속도로 운동 마찰 μ_k 를 역산하고, 파일의 μ 와 비교합니다. "
        "빗면을 내려온 뒤 바닥에서 멈출 때까지 간 거리(빗면 아래 끝 기준)도 기록합니다.")),
    "settle": dict(title="가만히 두기 검사 결과 (settle)", keys=[
        ("settle_class_ko", "분류"), ("jitter", "jitter mm/s"), ("drift", "drift mm/s"),
        ("jitter_prev", "jitter_prev mm/s"), ("amplitude", "amplitude mm"),
        ("settle_time_s", "안착 시각 s"), ("horizontal_disp_mm", "수평 이동 mm"),
        ("tilt_final_deg", "최종 기울기 °"), ("peak_pen", "peak_pen mm"), ("rest_pen", "rest_pen mm"),
        ("energy_increase_pct", "에너지 증가 %")], intro=(
        "바닥 1 mm 위에 똑바로 놓고 8 s 동안 둡니다. jitter·drift 는 7~8 s, jitter_prev 는 6~7 s 구간입니다. "
        "분류 기준선은 config 의 baseline_mm_s 입니다.")),
    "drop": dict(title="떨어뜨리기 검사 결과 (drop)", keys=[
        ("peak_pen", "peak_pen mm"), ("rest_pen", "rest_pen mm"), ("slide_mm", "미끄러짐 mm"),
        ("settle_time_s", "안착 시간 s"), ("bounce_height_mm", "튀어오름 mm"),
        ("n_impacts", "충돌 횟수"), ("tilt_final_deg", "최종 기울기 °"),
        ("toppled", "넘어짐"), ("energy_increase_pct", "에너지 증가 %")], intro=(
        "최저점이 바닥 0.1 m 위가 되게 똑바로 놓고 떨어뜨립니다. 안착 시간은 첫 접촉부터 정지 판정까지입니다.")),
    "spin": dict(title="스핀 검사 결과 (spin, 중력 0)", keys=[
        ("axis_role", "축"), ("expected_stable", "안정 예상"), ("decl_vs_geom_axis_deg", "선언 주축 vs 형상 주축 °"),
        ("axis_dev_max_deg", "축 이탈 최대 °"), ("axis_dev_final_deg", "축 이탈 마지막 °"),
        ("t_dev_10deg_s", "10° 넘은 시각 s"), ("energy_increase_pct", "에너지 증가 %"),
        ("momentum_drift_pct", "각운동량 변화 %")], intro=(
        "중력 0 에서 형상으로 계산한 주축 3개 각각을 축으로 돌립니다. 축 이탈은 처음 회전축(몸체에 고정)이 "
        "처음 방향에서 벌어진 각도입니다. 가운데 축(axis2)은 정상 에셋도 뒤집히는 축이라 비교 기준이 다릅니다.")),
    "pick": dict(title="집어 옮기기 검사 결과 (pick)", keys=[
        ("precheck", "사전 판정"), ("success", "성공"), ("fail_code", "실패 코드"),
        ("grasp_width_mm", "잡는 폭 mm"), ("grasp_height_mm", "잡는 높이 mm"), ("palm_limited", "손바닥 때문에 높여 잡음"),
        ("close_peak_pen_mm", "닫을 때 관통 mm"), ("visual_gap_mm", "visual_gap mm"),
        ("lift_slip_mm", "들 때 미끄러짐 mm"), ("inhand_rot_deg", "손 안 회전 °"),
        ("place_tilt_deg", "놓은 뒤 기울기 °"), ("palm_touch", "손바닥 닿음")], intro=(
        "그리퍼 2종(condition: rhp12_106, rg6_160)으로 위에서 가장 좁은 방향을 잡아 10 cm 들고 15 cm 옮겨 놓습니다. "
        "F1 접근 ~ F6 놓기 실패 코드를 남깁니다. 잡는 폭이 그리퍼보다 넓으면 not_applicable (불량 아님).")),
}


def build_report(root, test: str | None = None) -> Path:
    root = Path(root)
    test = test or root.name
    view = VIEWS.get(test, VIEWS["incline"])
    KEYS = view["keys"]
    runs = load_runs(root)
    write_all_summary(root, runs)
    ov = overview_plot(root, runs) if test == "incline" else None
    by_asset = defaultdict(list)
    for r in runs:
        by_asset[r["asset_id"]].append(r)

    parts = [f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>{view["title"]}</title>
<style>
:root {{ --s1:#fcfcfb; --t1:#0b0b0b; --t2:#52514e; --grid:#e4e3df; --bad:#c0392b; }}
body {{ font-family: -apple-system, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif;
       background: var(--s1); color: var(--t1); max-width: 1100px; margin: 24px auto; padding: 0 16px; }}
h1 {{ font-size: 20px; }} h2 {{ font-size: 17px; margin-top: 36px; border-top: 1px solid var(--grid); padding-top: 18px; }}
p, li {{ color: var(--t2); font-size: 14px; line-height: 1.6; }}
table {{ border-collapse: collapse; font-size: 13px; margin: 8px 0; }}
th, td {{ border-bottom: 1px solid var(--grid); padding: 5px 9px; text-align: right; }}
th:first-child, td:first-child {{ text-align: left; }}
th {{ color: var(--t2); font-weight: 500; }}
.sd {{ color: var(--t2); font-size: 11px; }}
.bad {{ color: var(--bad); font-weight: 600; }}
.media {{ display: flex; gap: 12px; flex-wrap: wrap; margin-top: 10px; }}
.media figure {{ margin: 0; }} .media figcaption {{ font-size: 12px; color: var(--t2); }}
video, .media img {{ width: 340px; border: 1px solid var(--grid); border-radius: 4px; }}
</style></head><body>
<h1>{view["title"]}</h1>
<p>{view["intro"]}
표의 값은 seed 평균 ± 표준편차입니다. 표준편차가 노이즈 바닥입니다. 이보다 작은 차이는 주장할 수 없습니다.</p>
"""]
    if ov:
        parts.append(f'<img src="{ov.name}" style="max-width:100%">')

    for asset, rs in sorted(by_asset.items()):
        parts.append(f"<h2>{html.escape(asset)}</h2>")
        st = sorted({r["status"] for r in rs})
        if not set(st) <= {"ok"}:
            parts.append(f'<p class="bad">status: {", ".join(st)} '
                         f'{html.escape(str(rs[0]["m"].get("note", "")))}</p>')
        conds = sorted({r["condition"] for r in rs})
        head = "".join(f"<th>{lbl}</th>" for k, lbl in KEYS)
        parts.append(f"<table><tr><th>조건</th><th>n</th>{head}</tr>")
        for c in conds:
            cr = [r for r in rs if r["condition"] == c and r["status"] in ("ok", "unsettled")]
            if not cr:
                continue
            cells = []
            for k, _ in KEYS:
                vals = [r["m"].get(k) for r in cr]
                if any(isinstance(v, str) for v in vals):
                    uniq = sorted({str(v) for v in vals if v is not None})
                    cls = ""
                    if k == "motion_mode":
                        preds = {str(r["m"].get("mode_pred")) for r in cr}
                        cls = ' class="bad"' if set(uniq) != preds else ""
                    cells.append(f"<td{cls}>{'/'.join(uniq)}</td>")
                else:
                    s = _stat(vals)
                    cells.append(f"<td>{s}</td>")
            parts.append(f"<tr><td>{c}</td><td>{len(cr)}</td>{''.join(cells)}</tr>")
        parts.append("</table>")

        # 그래프와 영상 (seed 가 가장 작은 실행)
        parts.append('<div class="media">')
        for c in conds:
            cr = sorted([r for r in rs if r["condition"] == c], key=lambda r: r["seed"])
            if not cr:
                continue
            d = cr[0]["dir"]
            rel = d.relative_to(root).as_posix()
            if (d / "plot.png").exists():
                parts.append(f'<figure><img src="{rel}/plot.png"><figcaption>{c} seed{cr[0]["seed"]} 그래프</figcaption></figure>')
            for kind in ("visual", "collision"):
                if (d / f"clip_{kind}.mp4").exists():
                    parts.append(f'<figure><video src="{rel}/clip_{kind}.mp4" controls muted loop preload="metadata"></video>'
                                 f'<figcaption>{c} seed{cr[0]["seed"]} {kind}</figcaption></figure>')
        parts.append("</div>")
    parts.append("</body></html>")
    out = root / "index.html"
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build_report(sys.argv[1] if len(sys.argv) > 1 else "results/incline",
                       sys.argv[2] if len(sys.argv) > 2 else None))
