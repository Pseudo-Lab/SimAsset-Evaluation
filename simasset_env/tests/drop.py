"""떨어뜨리기 검사 (drop)  (검사환경 공통규약 v4 기준)

하는 일
  에셋을 똑바로 선 자세로, 충돌 형상 최저점이 바닥에서 drop_height_m 위가 되게 놓고 떨어뜨립니다.
  2026-11-24: 높이 1 m (tests.drop override), condition 2개
    base    똑바로 선 자세
    tilt30  world y 축 둘레로 30° 기울인 자세 (모서리부터 닿게). 질량 중심 오류가 넘어짐 방향·최종 자세로 드러나는지 봄
  seed 마다 기울기 ±2°, 위치 ±1 mm 를 흔듭니다. 안착 판정 뒤 after_settle_s(1.5 s) 더 기록하고 끝냅니다.
  2026-12-10: 최소 기록 시간 min_time_s 를 5 s 에서 0 으로 줄임 (착지 후 정지 구간 축소). 상한 8 s.

지표 (규약 6장)
  peak_pen          실행 중 최대 관통 깊이 [mm]. 충돌 순간 침하
  rest_pen          안착 판정 시각부터 0.5 s 평균 관통 깊이 [mm]. 안착 못하면 빈칸
  slide_mm          떨어뜨린 지점에서 안착 지점까지 질량 중심의 수평 거리 [mm]
  settle_time_s     첫 접촉부터 안착 판정까지 [s]
  bounce_height_mm  첫 접촉 이후 질량 중심이 가장 높이 올라간 높이 − 마지막 질량 중심 높이 [mm] (참고값)
  n_impacts         바닥에서 떨어졌다 다시 닿은 횟수 + 1 (참고값)
  tilt_final_deg    처음(흔들기 전, 똑바로 선) 자세 대비 마지막 자세의 회전각 [deg]
  toppled           tilt_final_deg > topple_deg(20°) 이면 1
  energy_increase_pct  놓은 순간 대비 에너지 최대 증가. 5% 초과면 diverged

반발(dampratio)을 재질별로 바꾸는 조건은 아직 넣지 않았습니다.
tilt_final_deg, toppled 는 두 condition 모두 "똑바로 선 자세" 대비입니다 (tilt30 이 똑바로 서서 끝나면 toppled=0).
"""
from __future__ import annotations

import traceback
from pathlib import Path

import mujoco
import numpy as np

from common.load_asset import bbox_diag, place_asset
from common.metrics import (TS_COLS, StateSampler, enable_energy, has_nan, quat_angle_deg,
                            total_energy)
from common.settle import SettleDetector
from common.writer import write_meta, write_summary, write_timeseries
from tests._base import (RunResult, asset_contacts, asset_meta, load_or_record, pct_diag,
                         perturb, start_run)

TEST = "drop"
EXTRA_COLS = ["speed_mm_s", "tilt_deg", "on_floor", "height_mm"]


def run(asset_path, cfg: dict, seed: int, material: str = "file", materials: dict | None = None,
        out_root="results", video: bool = False, plot: bool = True) -> list[RunResult]:
    """condition 마다(base, tilt30) 한 번씩 돌리고 RunResult 목록을 돌려줍니다."""
    conds = cfg.get("tilt_conditions") or {"base": 0.0}
    return [run_one(asset_path, cfg, seed, c, float(t), material, materials, out_root, video, plot)
            for c, t in conds.items()]


def run_one(asset_path, cfg: dict, seed: int, condition: str, tilt0_deg: float, material: str = "file",
            materials: dict | None = None, out_root="results", video: bool = False,
            plot: bool = True) -> RunResult:
    asset_id, run_id, out, base, meta = start_run(TEST, asset_path, cfg, seed, material, out_root,
                                                  condition)
    meta.update(drop_height_m=cfg["drop_height_m"], topple_deg=cfg["topple_deg"],
                after_settle_s=cfg["after_settle_s"], min_time_s=cfg["min_time_s"],
                initial_tilt_deg=tilt0_deg, initial_tilt_axis="world y")
    model, info, scene_sha = load_or_record(asset_path, cfg, material, materials, out, base,
                                            meta, TEST, seed, condition)
    if model is None:
        return info

    data = mujoco.MjData(model)
    rng = np.random.default_rng(seed)
    q_pert, dpos, pert = perturb(rng, cfg)
    t0 = np.radians(tilt0_deg)
    q_tilt = np.array([np.cos(t0 / 2), 0.0, np.sin(t0 / 2), 0.0])
    q_start = np.zeros(4)
    mujoco.mju_mulQuat(q_start, q_pert, q_tilt)
    place_asset(model, data, info, q_start, dpos, cfg["drop_height_m"])
    diag = bbox_diag(model, data, info)
    floor_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "floor")
    col = set(info.col_geoms)
    floor_meta, a_meta = asset_meta(model, info, material)
    meta.update(scene_xml_sha256=scene_sha, perturb=pert, floor=floor_meta, asset=a_meta,
                bbox_diag_mm=diag * 1000)

    sampler = StateSampler(model, info)
    warn0 = sampler.warnings(data)
    com_start = data.xipos[info.body_id].copy()
    recs = []
    if video:
        from common.recorder import ClipRecorder
        for kind in ("visual", "collision"):
            recs.append(ClipRecorder(model, cfg, out / f"clip_{kind}.mp4", kind,
                                     overlay=kind in cfg["video"].get("overlay_on", [])))
    # 착지 지점을 보는 고정 카메라 (2026-11-24). 높이 1 m 전체를 넣으면 작은 에셋이 너무 작아지므로
    # 바닥 근처를 크기에 맞춰 보고, 떨어지는 에셋은 화면 위쪽에서 들어옵니다.
    vcfg = cfg["video"]
    cam_dist = max(diag * vcfg.get("cam_landing_dist_factor", vcfg["cam_dist_factor"]), vcfg["cam_min_dist_m"])
    cam_target = np.array([com_start[0], com_start[1], 0.35 * cam_dist * np.tan(np.radians(22.5))])

    enable_energy(model)
    mujoco.mj_forward(model, data)
    e0 = total_energy(data)
    e_max = e0
    e_limit = e0 + cfg["diverge_energy_pct"] / 100.0 * abs(e0)
    q_upright = np.array([1.0, 0, 0, 0])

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
            rows.append(StateSampler.ts_row(s))
            extra.append([float(np.linalg.norm(s["v"])) * 1000, quat_angle_deg(q_upright, s["quat"]),
                          hit["floor"], float(s["com"][2]) * 1000])
            for r in recs:
                r.maybe_capture(data, text=f"{asset_id} | {TEST} {condition} | seed {seed}\nt={data.time:5.2f}s",
                                target=cam_target, dist=cam_dist)
            mujoco.mj_step(model, data)
            if has_nan(data) or sampler.warnings(data) > warn0:
                status = "diverged"
                break
            e_max = max(e_max, total_energy(data))
            if e_max > e_limit:
                status = "diverged"
                break
            if t_contact is not None:                    # 떨어지는 중(접촉 전)은 안착으로 보지 않음
                s2 = sampler.sample(data)
                t_settled = det.update(data.time, np.linalg.norm(s2["v"]), np.linalg.norm(s2["w"]))
                if (t_settled is not None and data.time - t_settled >= cfg["after_settle_s"]
                        and data.time >= cfg["min_time_s"]):
                    break
    finally:
        for r in recs:
            r.close()
    if status == "ok" and t_settled is None:
        status = "unsettled"

    metrics = [("mass_kg", info.mass, "kg"), ("bbox_diag_mm", diag * 1000, "mm"),
               ("drop_height_mm", cfg["drop_height_m"] * 1000, "mm"),
               ("energy_increase_pct", (e_max - e0) / abs(e0) * 100 if e0 else np.nan, "%")]
    if status != "diverged":
        metrics += analyse(rows, extra, cfg, diag, t_contact, t_settled, com_start)

    write_summary(out / "summary.csv", base, status, metrics)
    write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    write_timeseries(out / f"timeseries_{TEST}.csv", ["t"] + EXTRA_COLS,
                     [[r[0]] + e for r, e in zip(rows, extra)])
    write_meta(out / "meta.json", meta)
    mdict = {k: v for k, v, _ in metrics}
    if plot and rows:
        try:
            plot_run(out, rows, extra, mdict, asset_id, seed, t_contact, t_settled, condition)
        except Exception:
            traceback.print_exc()
    return RunResult(run_id, asset_id, condition, seed, status, str(out), mdict)


def analyse(rows, extra, cfg, diag, t_contact, t_settled, com_start):
    A = np.asarray(rows, dtype=float)
    E = np.asarray(extra, dtype=float)
    t = A[:, 0]
    m: list[tuple] = []
    if t_contact is None:                                # 8 s 안에 바닥에 닿지 않음 (정상이면 일어나지 않음)
        m.append(("note", "no floor contact", ""))
        return m
    on = E[:, 2].astype(int)
    n_impacts = int(on[0] == 1) + int(np.sum((on[1:] == 1) & (on[:-1] == 0)))
    after = t >= t_contact
    z = E[:, 3]
    tilt_final = float(E[-1, 1])
    m += [("first_contact_s", float(t_contact), "s"),
          ("n_impacts", float(n_impacts), "count"),
          ("bounce_height_mm", float(z[after].max() - z[-1]), "mm"),
          ("tilt_final_deg", tilt_final, "deg"),
          ("toppled", int(tilt_final > cfg["topple_deg"]), "bool"),
          ("peak_pen", float(A[:, 15].max()), "mm")]
    if t_settled is not None:
        m += [("settle_time_s", float(t_settled - t_contact), "s")]
        rest = (t >= t_settled) & (t <= t_settled + 0.5)
        if rest.sum() > 10:
            m += [("rest_pen", float(A[rest, 15].mean()), "mm")]
        i_set = int(np.searchsorted(t, t_settled))
        slide = float(np.linalg.norm(A[i_set, 1:3] - com_start[:2] * 1000))
        m += [("slide_mm", slide, "mm")]
    m += pct_diag(m, ("slide_mm", "peak_pen", "rest_pen", "bounce_height_mm"), diag)
    return m


# ------------------------------------------------------------------ 그래프

def plot_run(out, rows, extra, mdict, asset_id, seed, t_contact, t_settled, condition="base"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    A = np.asarray(rows, dtype=float)
    E = np.asarray(extra, dtype=float)
    t = A[:, 0]
    fig, axes = plt.subplots(3, 1, figsize=(7.0, 6.4), sharex=True)
    c, muted, grid = "#2a78d6", "#52514e", "#e4e3df"
    panels = [(E[:, 3], "COM height [mm]"), (A[:, 15], "max penetration [mm]"),
              (E[:, 1], "tilt from upright [deg]")]
    for ax, (y, lab) in zip(axes, panels):
        ax.plot(t, y, color=c, lw=1.2)
        ax.set_ylabel(lab, color=muted, fontsize=9)
        for tt in (t_contact, t_settled):
            if tt is not None:
                ax.axvline(tt, color="#eb6834", ls="--", lw=1)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.grid(True, color=grid, lw=0.6)
        ax.tick_params(labelsize=8, colors=muted)
    axes[-1].set_xlabel("t [s]   (dashed = first contact, settled)", color=muted, fontsize=9)
    fmt = lambda v: f"{v:.3g}" if isinstance(v, float) else str(v)
    fig.suptitle(f"{asset_id} drop {condition} seed{seed}   peak_pen={fmt(mdict.get('peak_pen', '-'))} mm   "
                 f"slide={fmt(mdict.get('slide_mm', '-'))} mm   toppled={mdict.get('toppled', '-')}",
                 x=0.02, ha="left", fontsize=9)
    fig.tight_layout()
    fig.savefig(Path(out) / "plot.png", dpi=100, facecolor="#fcfcfb")
    plt.close(fig)
