"""가만히 두기 검사 (settle)  (검사환경 공통규약 v4 기준)

하는 일
  에셋을 똑바로 선 자세로 바닥 바로 위(최저점 1 mm 위)에 놓고 8 s 동안 둡니다.
  가만히 두면 멈춰야 할 물체가 멈추지 않는지(굴러감, 미끄러짐), 제자리에서 떠는지를 봅니다.

지표 (규약 6장)
  jitter, drift, jitter_prev, amplitude   7~8 s (prev 는 6~7 s) 구간, 안착 판정 없이 계산
  settle_class                            UI 표시용 분류 (정지 / 안착 지연 / 이동 / 접촉 떨림 / 흔들림)
  settle_time_s, rest_pen                 is_settled() 로 안착을 판정한 시각과 그 뒤 0.5 s 평균 관통 깊이
  peak_pen                                참고값
  tilt_final_deg                          처음 자세(흔들기 전, 똑바로 선 자세) 대비 마지막 자세의 회전각
  energy_increase_pct                     놓은 순간 대비 에너지 최대 증가. 5% 초과면 diverged

status
  ok          8 s 안에 is_settled() 조건을 채움
  unsettled   8 s 안에 채우지 못함 (떨림 지표는 그대로 기록)
  diverged    NaN, MuJoCo 경고, 에너지 5% 초과 증가
"""
from __future__ import annotations

import traceback
from pathlib import Path

import mujoco
import numpy as np

from common.jitter_metric import class_ko, classify, settle_jitter
from common.load_asset import bbox_diag, place_asset
from common.metrics import (TS_COLS, StateSampler, enable_energy, has_nan, quat_angle_deg,
                            total_energy)
from common.settle import SettleDetector
from common.writer import write_meta, write_summary, write_timeseries
from tests._base import (RunResult, asset_contacts, asset_meta, load_or_record, pct_diag,
                         perturb, start_run)

TEST = "settle"
EXTRA_COLS = ["speed_mm_s", "ang_speed_deg_s", "tilt_deg", "on_floor"]


def run(asset_path, cfg: dict, seed: int, material: str = "file", materials: dict | None = None,
        out_root="results", video: bool = False, plot: bool = True) -> RunResult:
    asset_id, run_id, out, base, meta = start_run(TEST, asset_path, cfg, seed, material, out_root)
    meta.update(place_height_m=cfg["place_height_m"], jitter_windows_s=cfg["jitter_windows_s"],
                baseline_mm_s=cfg["baseline_mm_s"], amp_split_mm=cfg["amp_split_mm"])
    model, info, scene_sha = load_or_record(asset_path, cfg, material, materials, out, base,
                                            meta, TEST, seed)
    if model is None:
        return info                                      # 실패 기록이 담긴 RunResult

    data = mujoco.MjData(model)
    rng = np.random.default_rng(seed)
    q_pert, dpos, pert = perturb(rng, cfg)
    place_asset(model, data, info, q_pert, dpos, cfg["place_height_m"])
    diag = bbox_diag(model, data, info)
    r_mm = diag * 1000 / 2                               # 회전 속도를 표면 속도로 바꾸는 반지름
    floor_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "floor")
    col = set(info.col_geoms)
    floor_meta, a_meta = asset_meta(model, info, material)
    meta.update(scene_xml_sha256=scene_sha, perturb=pert, floor=floor_meta, asset=a_meta,
                bbox_diag_mm=diag * 1000, jitter_r_mm=r_mm)

    sampler = StateSampler(model, info)
    warn0 = sampler.warnings(data)
    recs = []
    com_start = data.xipos[info.body_id].copy()
    if video:
        from common.recorder import ClipRecorder
        for kind in ("visual", "collision"):
            recs.append(ClipRecorder(model, cfg, out / f"clip_{kind}.mp4", kind,
                                     overlay=kind in cfg["video"].get("overlay_on", [])))
    cam_dist = max(diag * cfg["video"]["cam_dist_factor"], cfg["video"]["cam_min_dist_m"])
    cam_target = com_start.copy()

    enable_energy(model)
    mujoco.mj_forward(model, data)
    e0 = total_energy(data)
    e_max = e0
    e_limit = e0 + cfg["diverge_energy_pct"] / 100.0 * abs(e0)
    q_upright = np.array([1.0, 0, 0, 0])                 # 흔들기 전 똑바로 선 자세

    rows, extra = [], []
    status = "ok"
    det = SettleDetector.from_cfg(cfg)
    t_settled, t_contact = None, None
    try:
        while data.time < cfg["max_time_s"] - 1e-9:
            s = sampler.sample(data)
            hit = asset_contacts(data, col, {"floor": floor_id})
            if hit["floor"] and t_contact is None:
                t_contact = data.time
            tilt = quat_angle_deg(q_upright, s["quat"])
            rows.append(StateSampler.ts_row(s))
            extra.append([float(np.linalg.norm(s["v"])) * 1000,
                          float(np.degrees(np.linalg.norm(s["w"]))), tilt, hit["floor"]])
            for r in recs:
                r.maybe_capture(data, text=f"{asset_id} | {TEST} | seed {seed}\nt={data.time:5.2f}s",
                                target=cam_target, dist=cam_dist)
            mujoco.mj_step(model, data)
            if has_nan(data) or sampler.warnings(data) > warn0:
                status = "diverged"
                break
            e_max = max(e_max, total_energy(data))
            if e_max > e_limit:
                status = "diverged"
                break
            if t_contact is not None:                    # 닿기 전 1 mm 낙하 구간은 안착으로 보지 않음
                s2 = sampler.sample(data)
                t_settled = det.update(data.time, np.linalg.norm(s2["v"]), np.linalg.norm(s2["w"]))
    finally:
        for r in recs:
            r.close()
    if status == "ok" and t_settled is None:
        status = "unsettled"

    metrics = [("mass_kg", info.mass, "kg"), ("bbox_diag_mm", diag * 1000, "mm"),
               ("energy_increase_pct", (e_max - e0) / abs(e0) * 100 if e0 else np.nan, "%")]
    if status != "diverged":
        metrics += analyse(rows, extra, cfg, diag, r_mm, t_settled, com_start)
    else:
        metrics += [("settle_class", "diverged", ""), ("settle_class_ko", class_ko("diverged"), "")]

    write_summary(out / "summary.csv", base, status, metrics)
    write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    write_timeseries(out / f"timeseries_{TEST}.csv", ["t"] + EXTRA_COLS,
                     [[r[0]] + e for r, e in zip(rows, extra)])
    write_meta(out / "meta.json", meta)
    mdict = {k: v for k, v, _ in metrics}
    if plot and rows:
        try:
            plot_run(out, rows, extra, mdict, asset_id, seed, cfg, t_settled)
        except Exception:
            traceback.print_exc()
    return RunResult(run_id, asset_id, "base", seed, status, str(out), mdict)


def analyse(rows, extra, cfg, diag, r_mm, t_settled, com_start):
    A = np.asarray(rows, dtype=float)
    E = np.asarray(extra, dtype=float)
    t = A[:, 0]
    com_mm = A[:, 1:4]
    v_mm_s = A[:, 8:11]
    w_rad_s = np.radians(A[:, 11:14])
    m: list[tuple] = []

    jd = settle_jitter(t, com_mm, v_mm_s, w_rad_s, r_mm, cfg["jitter_windows_s"])
    cls = classify(jd, cfg["baseline_mm_s"], cfg["amp_split_mm"])
    m += [("jitter", jd["jitter"], "mm/s"), ("drift", jd["drift"], "mm/s"),
          ("jitter_prev", jd["jitter_prev"], "mm/s"), ("drift_prev", jd["drift_prev"], "mm/s"),
          ("amplitude", jd["amplitude"], "mm"),
          ("settle_class", cls, ""), ("settle_class_ko", class_ko(cls), "")]
    if t_settled is not None:
        m += [("settle_time_s", float(t_settled), "s")]
        rest = (t >= t_settled) & (t <= t_settled + 0.5)
        if rest.sum() > 10:
            m += [("rest_pen", float(A[rest, 15].mean()), "mm")]
    disp = float(np.linalg.norm(com_mm[-1, :2] - com_start[:2] * 1000))
    m += [("horizontal_disp_mm", disp, "mm"),
          ("tilt_final_deg", float(E[-1, 2]), "deg"),
          ("peak_pen", float(A[:, 15].max()), "mm")]
    m += pct_diag(m, ("horizontal_disp_mm", "amplitude", "peak_pen", "rest_pen"), diag)
    return m


# ------------------------------------------------------------------ 그래프

def plot_run(out, rows, extra, mdict, asset_id, seed, cfg, t_settled):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    A = np.asarray(rows, dtype=float)
    E = np.asarray(extra, dtype=float)
    t = A[:, 0]
    fig, axes = plt.subplots(3, 1, figsize=(7.0, 6.4), sharex=True)
    c, muted, grid = "#2a78d6", "#52514e", "#e4e3df"
    panels = [(E[:, 0], "COM speed [mm/s]", True), (E[:, 1], "angular speed [deg/s]", True),
              (np.linalg.norm(A[:, 1:3] - A[0, 1:3], axis=1), "horizontal move [mm]", False)]
    for ax, (y, lab, log) in zip(axes, panels):
        ax.plot(t, np.maximum(y, 1e-6) if log else y, color=c, lw=1.2)
        if log:
            ax.set_yscale("log")
        ax.set_ylabel(lab, color=muted, fontsize=9)
        for w in cfg["jitter_windows_s"].values():
            ax.axvspan(w[0], w[1], color="#f1f0ec", zorder=0)
        if t_settled is not None:
            ax.axvline(t_settled, color="#eb6834", ls="--", lw=1)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.grid(True, color=grid, lw=0.6)
        ax.tick_params(labelsize=8, colors=muted)
    axes[-1].set_xlabel("t [s]   (shaded = jitter windows, dashed = settled)", color=muted, fontsize=9)
    j, d = mdict.get("jitter"), mdict.get("drift")
    fmt = lambda v: f"{v:.3g}" if isinstance(v, float) else "-"
    fig.suptitle(f"{asset_id} settle seed{seed}   class={mdict.get('settle_class', '-')}   "
                 f"jitter={fmt(j)} drift={fmt(d)} mm/s", x=0.02, ha="left", fontsize=9)
    fig.tight_layout()
    fig.savefig(Path(out) / "plot.png", dpi=100, facecolor="#fcfcfb")
    plt.close(fig)
