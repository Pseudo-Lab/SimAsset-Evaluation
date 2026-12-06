"""빗면 검사 실행 1회의 그래프 (plot.png)

세 칸, 칸마다 축 하나.
  1) 속도. 빗면 구간은 빗면 방향 속도, 바닥 구간은 수평 속도. 점선은 파일 μ 로 계산한 예측
  2) 수평 위치 x. 0 = 빗면 아래 끝(foot). 점선은 바닥에서 멈출 것으로 예측한 위치
  3) 기울어짐 (넘어짐/구름 확인)
배경 음영은 바닥에 닿은 뒤 구간입니다.
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

C_MEAS, C_PRED = "#2a78d6", "#eb6834"
C_TEXT, C_MUTED, C_GRID, C_SHADE = "#0b0b0b", "#52514e", "#e4e3df", "#f1f0ec"


def _style(ax):
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(C_GRID)
    ax.tick_params(colors=C_MUTED, labelsize=8)
    ax.grid(True, color=C_GRID, linewidth=0.6)
    ax.yaxis.label.set_color(C_MUTED)
    ax.xaxis.label.set_color(C_MUTED)


def plot_run(out, rows, extra, pred, m, asset_id, condition, seed, mu, g, th, t_land, t_settled):
    A = np.asarray(rows, dtype=float)
    E = np.asarray(extra, dtype=float)
    t = A[:, 0]
    v = A[:, 8:11]
    d = np.array([np.cos(th), 0, -np.sin(th)])
    v_s = v @ d
    speed_xy = np.linalg.norm(v[:, :2], axis=1)
    on_floor = t >= t_land if t_land is not None else np.zeros_like(t, dtype=bool)
    sp = np.where(on_floor, speed_xy, v_s)
    t_end = t[-1]

    fig, axes = plt.subplots(3, 1, figsize=(7.2, 7.4), sharex=True,
                             gridspec_kw=dict(height_ratios=[1.3, 1, 0.8]))
    fig.suptitle(f"{asset_id}  |  incline {condition}  |  seed {seed}", x=0.06, ha="left",
                 fontsize=11, color=C_TEXT)
    sub = f"pred: {pred['mode_pred']}   obs: {m.get('motion_mode', '?')}"
    if "mu_k_eff" in m:
        sub += f"   ramp mu_k {m['mu_k_eff']:.4g} ({m['mu_k_err_pct']:+.2f}%)"
    if "mu_floor_eff" in m:
        sub += f"   floor mu {m['mu_floor_eff']:.4g} ({m['mu_floor_err_pct']:+.2f}%)"
    fig.text(0.06, 0.94, sub + f"   declared mu {mu:.3g}" if mu else sub, fontsize=8.5, color=C_MUTED)

    for ax in axes:
        if t_land is not None:
            ax.axvspan(t_land, t_end, color=C_SHADE, zorder=0)

    ax = axes[0]
    ax.plot(t, sp, color=C_MEAS, lw=2, label="measured speed", zorder=3)
    if "accel_m_s2" in m:
        ramp = (E[:, 4] == 1) & (E[:, 5] == 0)
        tr = t[ramp]
        i0 = np.where(ramp)[0][0]
        ax.plot(tr, sp[i0] + m["accel_pred_m_s2"] * 1000 * (tr - tr[0]), color=C_PRED, lw=1.5,
                ls="--", label="predicted (file mu)", zorder=4)
    if "floor_decel_m_s2" in m and mu:
        v0 = m["floor_speed_after_landing_mm_s"]
        i0 = int(np.argmin(np.abs(sp - v0) + (~on_floor) * 1e12))
        tt = np.linspace(t[i0], t[i0] + v0 / 1000 / (mu * g), 50)
        ax.plot(tt, v0 - mu * g * 1000 * (tt - tt[0]), color=C_PRED, lw=1.5, ls="--", zorder=4,
                label=None if "accel_m_s2" in m else "predicted (file mu)")
    ax.set_ylabel("speed [mm/s]")
    ax.legend(loc="upper right", fontsize=8, frameon=False, labelcolor=C_TEXT)
    if t_land is not None:
        ax.text(t_land, ax.get_ylim()[1] * 0.97, "  on floor", fontsize=8, color=C_MUTED, va="top")

    ax = axes[1]
    ax.plot(t, A[:, 1], color=C_MEAS, lw=2, label="x of center of mass", zorder=3)
    ax.axhline(0, color=C_MUTED, lw=0.8, ls=":")
    ax.text(t[0], 0, " ramp foot", fontsize=7.5, color=C_MUTED, va="bottom")
    if "runout_pred_mm" in m:
        ax.axhline(m["runout_pred_mm"], color=C_PRED, lw=1.5, ls="--",
                   label=f"predicted stop ({m.get('runout_err_pct', np.nan):+.1f}% err)")
    ax.set_ylabel("x [mm]")
    ax.legend(loc="lower right", fontsize=8, frameon=False, labelcolor=C_TEXT)

    ax = axes[2]
    ax.plot(t, E[:, 2], color=C_MEAS, lw=2, label="tilt (vs ramp, then vs floor)")
    ax.set_ylabel("tilt [deg]")
    ax.set_xlabel("time [s]")
    ax.legend(loc="upper right", fontsize=8, frameon=False, labelcolor=C_TEXT)

    for ax in axes:
        _style(ax)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(out / "plot.png", dpi=110, facecolor="#fcfcfb")
    plt.close(fig)
