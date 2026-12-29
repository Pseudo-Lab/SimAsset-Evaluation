"""관절체·여러 부품 에셋과 연체 에셋 검사 (기존 isaac_env 와 따로 돕니다)

  1) 파일 점검 (물리 없음)      python3 run_extra.py --assets-csv assets_extra.csv --assets-root ~/assets --inspect
  2) 관절체를 CPU 로 미리 돌리기   python3 run_extra.py ... --engine cpu --out ~/extra_cpu
  3) Isaac Sim (GPU 인스턴스)   run.sh 를 쓰세요

검사
  settle, drop  바닥 1 mm / 1 m 위에서 놓기. 조건은 isaac_env/conditions.yaml 을 그대로 읽습니다
  joint         관절체만. 밑판을 고정하고 중력 없이 관절을 하나씩 양 끝까지 밀어 봅니다.
                파일 설정 그대로 한 번, 이어진 부품끼리 충돌을 켜고(_contact) 한 번
  incline       45° 빗면에 0°(base)와 90°(yaw90)로 놓기. 기본 실행에는 없고 --tests 로 고릅니다
  spin          본체 하나만 무중력에서 최소축·최대축으로 돌리기. assets_extra.csv 의 spin_body 를 적은 에셋만
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parent / "isaac_env"):
    sys.path.insert(0, str(p))

from common.settle_detect import SettleDetector  # noqa: E402

JOINT_TIME_S = 3.0                   # [제안] 관절 하나를 한쪽 끝까지 미는 시간


def load_conditions(path):
    text = Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".json"):
        return json.loads(text)
    import yaml
    return yaml.safe_load(text)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def seeds_of(text):
    out = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        out += range(int(a), int(b or a) + 1)
    return out


def start_pose(seed, common, tilt_deg):
    """기존 runner.py 의 Isaac 단독 에셋과 같은 규칙 (기울기 ±2°, 위치 ±1 mm)."""
    import parts
    rng = np.random.default_rng(seed)
    p = common["perturb"]
    phi, ang = rng.uniform(0, 2 * np.pi), rng.uniform(-1, 1) * np.radians(p["tilt_deg"])
    d = rng.uniform(-1, 1, 2) * p["pos_mm"] / 1000
    t0 = np.radians(tilt_deg) / 2
    a = parts.quat_to_mat([np.cos(ang / 2), np.cos(phi) * np.sin(ang / 2), np.sin(phi) * np.sin(ang / 2), 0])
    return a @ parts.quat_to_mat([np.cos(t0), 0, np.sin(t0), 0]), d


def material_of(row):
    try:
        mat = {k: float(row[k]) for k in ("youngs_pa", "poisson", "density", "friction")}
        if row["kind"] == "surface":
            mat["thickness_m"] = float(row["thickness_m"])
    except (KeyError, ValueError, TypeError) as e:
        raise SystemExit(f"{row['asset_id']}: 연체는 assets_extra.csv 에 물성값이 필요합니다 ({e})")
    return mat


def run_loop(stream, dt, common, stop_after, speed_of, settle_from=0.0):
    """안착과 발산을 보면서 상태를 모읍니다. 반환: 시간, 상태, 안착 시각, status."""
    import measure
    det = SettleDetector.from_cfg(common)
    ts, xs, settled, status, prev = [], [], None, "ok", None
    for t, x in stream:
        ts.append(t)
        xs.append(x)
        if not np.isfinite(x).all():
            status = "diverged"
            break
        if prev is not None:
            v, w = speed_of(prev, x)
            if v > measure.MAX_SPEED:
                status = "diverged"
                break
            if t > settle_from:
                settled = det.update(t, v, w)
        prev = x
        if stop_after is not None and settled is not None and t - settled >= stop_after:
            break
    return ts, xs, settled, status


def run_parts(engine, usd, cond, test, ccfg, seed, target, scene_file):
    import measure
    from scenes import PartsScene
    from tests_isaac.incline import AFTER_SETTLE_S, SETTLE_FROM_S
    dt, wait = cond["common"]["physics_dt"], 0.0
    if test == "joint":
        scene = PartsScene(scene_file, usd, cond, np.eye(3), (0, 0), 1.0, target)
        steps, stop = round(JOINT_TIME_S / dt), None
    else:
        rot, d = start_pose(seed, cond["common"], ccfg.get("tilt_deg", 0.0))
        tcfg = cond["tests"][test]
        steps = round(cond["common"]["max_time_s"] / dt)
        if test == "incline":
            scene = PartsScene(scene_file, usd, cond, rot, d, 0.0, yaw=ccfg["yaw_deg"])
            stop, wait = AFTER_SETTLE_S, SETTLE_FROM_S
        else:
            height = tcfg["drop_height_m"] if test == "drop" else tcfg["place_height_m"]
            scene = PartsScene(scene_file, usd, cond, rot, d, height)
            stop = tcfg.get("after_settle_s") if test == "drop" else None

    def speed(a, b):
        v, w = measure.speeds(a, b, dt)
        return float(v.max()), float(w.max())
    ts, xs, settled, status = run_loop(engine.run_parts(scene_file, scene.bodies, dt, steps), dt, cond["common"], stop, speed, wait)
    if test == "joint":
        result, js = measure.sweep_metrics(scene, xs), []
    else:
        result, js = measure.parts_metrics(scene, ts, xs, settled, status)
        if test == "incline":
            result.update(measure.ramp_metrics(scene, ts, xs))
        status = "unsettled" if status == "ok" and settled is None else status
    return scene, ts, xs, status, result, js


def run_spin(engine, usd, cond, condition, seed, body_name, scene_file):
    import measure
    from common.spin_math import CHECK_STEPS, check_start
    from scenes import SpinScene
    dt, tcfg = cond["common"]["physics_dt"], cond["tests"]["spin"]
    scene = SpinScene(scene_file, usd, cond, body_name, condition, seed)
    p0, r0 = scene.start[scene.root]
    first = dict(t=0.0, com=p0 + r0 @ scene.com_local, quat=np.array([1.0, 0, 0, 0]))
    ts, xs, status = [], [], "ok"
    for t, x in engine.run_parts(scene_file, scene.bodies, dt, round(tcfg["max_time_s"] / dt)):
        ts.append(t)
        xs.append(x)
        if not measure.finite(x):
            status = "diverged"
            break
        if len(ts) == CHECK_STEPS:                       # 중력, 속도 단위, 기준 좌표가 틀리면 여기서 멈춤
            q = x[0, 3:]
            now = dict(t=t, com=x[0, :3] + measure.quat_to_mat(q) @ scene.com_local, quat=q)
            scene.info["omega_measured_rad_s"] = check_start(first, now, r0 @ scene.omega)["omega_measured_rad_s"]
    return scene, ts, xs, status, measure.spin_metrics(scene, ts, xs, tcfg["axis_dev_flag_deg"]), []


def run_soft(engine, usd, cond, test, ccfg, seed, row, scene_file):
    import measure
    from scenes import SOFT, SoftScene
    dt = cond["common"]["physics_dt"]
    rot, d = start_pose(seed, cond["common"], ccfg.get("tilt_deg", 0.0))
    tcfg = cond["tests"][test]
    height = tcfg["drop_height_m"] if test == "drop" else tcfg["place_height_m"]
    scene = SoftScene(scene_file, usd, cond, rot, d, height, row.get("mesh_prim") or None)
    if row["kind"] == "volume" and scene.open_edges:
        raise ValueError(f"속이 찬 연체(volume)는 닫힌 메시여야 합니다. 열린 모서리 {scene.open_edges}개")
    stream = engine.run_soft(scene_file, SOFT, row["kind"], material_of(row), dt, round(cond["common"]["max_time_s"] / dt))
    shape = next(stream)

    def speed(a, b):                                     # 연체는 절점 속력의 제곱평균. 회전은 따로 보지 않음
        v = np.linalg.norm(b - a, axis=1) / dt
        return float(np.sqrt((v ** 2).mean())) if v.max() <= measure.MAX_SPEED else float(v.max()), 0.0
    stop = tcfg.get("after_settle_s") if test == "drop" else None
    ts, xs, settled, status = run_loop(stream, dt, cond["common"], stop, speed)
    result = measure.soft_metrics(shape["rest"], shape["elements"], ts, xs, settled)
    status = "unsettled" if status == "ok" and settled is None else status
    return scene, shape, ts, xs, status, result


def frames_of(ts, xs, fps):
    ts, n = np.array(ts), int(ts[-1] * fps) + 1
    return [xs[int(np.argmin(np.abs(ts - f / fps)))] for f in range(n)]


def save_run(engine, out, args, cond, usd, base, scene, ts, xs, status, result, js, shape=None):
    import measure
    import scenes
    fps = cond["video"]["fps"]
    requested = engine.name == "isaac_sim" and not args.no_video and base["seed"] in cond["video"]["seeds"]
    doc = dict(**base, status=status, engine=engine.name, engine_version=engine.version,
               video_frames=0, video_fps=fps, video_status="pending" if requested else "not_requested",
               metrics=result, joints=js)
    if shape is not None:
        steps, summary = measure.soft_diagnostics(ts, xs, cond["common"])
        with (out / "soft_steps.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(steps[0]))
            writer.writeheader()
            writer.writerows(steps)
        doc["soft_diagnostics"] = dict(file="soft_steps.csv", **summary)
    else:
        doc.update(root_part=scene.root, released_world_joints=list(scene.released),
                   joint_state_added=list(scene.joint_state_added))
        np.savez_compressed(out / "poses.npz", t=np.array(ts), poses=np.array(xs), bodies=np.array(scene.bodies))

    def persist():
        tmp = out / "result.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(out / "result.json")

    persist()
    stage = "bake"
    try:
        # run_loop stops at the first non-finite state. Never replay that sample.
        end = next((i for i, x in enumerate(xs) if not np.isfinite(x).all()), len(xs))
        if not end:
            raise ValueError("재생 가능한 유한 상태가 없습니다")
        frames = frames_of(ts[:end], xs[:end], fps)
        replay = out / "replay.usdc"
        if shape is None:
            scenes.bake_parts(replay, usd, scene, frames, fps)
        else:
            np.savez_compressed(out / "nodes.npz", fps=fps, nodes=np.array(frames, np.float32),
                                rest=shape["rest"], elements=shape["elements"])
            tris = measure.surface(shape["elements"], shape["rest"]) if shape["elements"].shape[1] == 4 else shape["elements"]
            scenes.bake_soft(replay, frames, tris, fps)
        if requested:
            stage = "render"
            if shape is None:
                spread = np.concatenate([f[:, :3] for f in frames])
                size = max((np.linalg.norm(p, axis=1).max() + r for cs in scene.colliders.values() for p, r in cs), default=0.1)
            else:
                spread, size = np.concatenate(frames[:: max(1, len(frames) // 60)]), 0.0
            center = (spread.min(0) + spread.max(0)) / 2
            n = engine.render(replay, out / "frames_visual", center, float(np.linalg.norm(np.ptp(spread, axis=0)) / 2 + size))
            if n != len(frames):
                raise ValueError(f"프레임 수 불일치: {n}/{len(frames)}")
            doc.update(video_frames=n, video_status="frames_ready")
    except Exception as exc:
        traceback.print_exc()
        (out / "video_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        doc.update(video_status=stage + "_failed", video_error=str(exc))
    persist()
    return doc


def plan(row, info, cond, tests, seeds):
    kind = row["kind"]
    jobs = []
    for test in tests:
        if test == "joint":
            if kind == "parts":
                jobs += [("joint", f"{j['name']}_{side}{'_contact' if hit else ''}", {}, 0, (j["name"], side, hit))
                         for j in info["joints"] if j["type"] in ("revolute", "prismatic") and None not in j["bodies"]
                         for hit in (False, True) for side in ("low", "high")]
        else:
            if test in ("incline", "spin") and kind != "parts" or test == "spin" and not (row.get("spin_body") or "").strip():
                print(f"  해당 없음: {row['asset_id']} {test} ({'연체' if kind != 'parts' else 'spin_body 가 비어 있음'})")
                continue
            jobs += [(test, c, ccfg or {}, s, None) for c, ccfg in cond["tests"][test]["conditions"].items()
                     if (ccfg or {}).get("default", True) is not False for s in seeds]
    return jobs


def flat(doc):
    """summary.csv 한 줄. 관절별 값은 가장 큰 것만 뽑습니다."""
    m = {k: v for k, v in doc["metrics"].items() if not isinstance(v, dict)}
    for k, v in (doc["metrics"].get("loose_part_shift_mm") or {}).items():
        m[f"loose_{k}_shift_mm"] = v
    for k in ("max_gap_mm", "max_twist_deg", "over_limit"):
        v = [j[k] for j in doc["joints"] if j[k] is not None]
        if v:
            m["joint_" + k] = max(v)
    return m


def prepare_jobs(args, rows, tests, cond):
    import parts
    todo = []
    for r in rows:
        usd = args.assets_root / r["usd_path"]
        if not usd.is_file():
            raise SystemExit(f"USD 파일이 없습니다: {usd}")
        expected = (r.get("usd_sha256") or "").strip()
        if expected and sha256(usd) != expected:
            raise SystemExit(f"USD 해시가 실행 목록과 다릅니다: {usd}")
        info = parts.inspect(usd)
        r["kind"] = (r.get("kind") or "").strip() or info["kind"]
        print(f"ASSET {r['asset_id']} 종류={r['kind']} 파일상={info['kind']} 부품={len(info['bodies'])} 관절={len(info['joints'])}")
        for n in info["notes"]:
            print("  확인:", n)
        if r["kind"] not in ("parts", "surface", "volume"):
            if not args.inspect:
                print("  건너뜀:", {"rigid": "강체 하나짜리는 기존 isaac_env 로 돌립니다"}.get(
                    r["kind"], "연체로 돌리려면 kind 에 surface(천) 또는 volume(스펀지)과 물성값을 적어 주세요"))
            continue
        if r["kind"] != "parts":
            if args.engine == "cpu" and not args.inspect:
                print("  건너뜀: 연체는 GPU 에서만 계산됩니다 (--engine isaac)")
                continue
            if not args.inspect:
                material_of(r)
        todo.append((r, usd, info))
    if args.inspect:
        return [], 0
    jobs = [(r, usd, info, *j) for r, usd, info in todo for j in plan(r, info, cond, tests, seeds_of(args.seeds))]
    print("PLAN", len(jobs), flush=True)
    for r, _, _, test, c, _, seed, _ in jobs:
        d = args.out / test / r["asset_id"] / f"{c}_seed{seed}"
        if d.exists():
            raise SystemExit(f"이미 있는 결과는 덮어쓰지 않습니다. 새 --out 경로를 지정하세요: {d}")
    return jobs, len(todo)


def main(argv=None):
    ap = argparse.ArgumentParser(description="관절체·연체 에셋 검사")
    ap.add_argument("--assets-csv", required=True)
    ap.add_argument("--assets-root", required=True, type=Path)
    ap.add_argument("--assets", default="all")
    ap.add_argument("--tests", default="settle,drop,joint")
    ap.add_argument("--seeds", default="0")
    ap.add_argument("--engine", choices=["cpu", "isaac"], default="cpu")
    ap.add_argument("--conditions", default=str(HERE.parent / "isaac_env" / "conditions.yaml"))
    ap.add_argument("--out", type=Path, default=Path("results_extra"))
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--inspect", action="store_true", help="파일만 점검하고 끝냅니다 (물리 없음)")
    args = ap.parse_args(argv)
    cond = load_conditions(args.conditions)
    tests = [t.strip() for t in args.tests.split(",") if t.strip()]
    if set(tests) - {"settle", "drop", "joint", "incline", "spin"}:
        raise SystemExit("검사는 settle, drop, joint, incline, spin 만 됩니다")
    with open(args.assets_csv, encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("asset_id") and not r["asset_id"].startswith("#")]
    if args.assets != "all":
        rows = [r for r in rows if r["asset_id"] in args.assets.split(",")]
    if not rows:
        raise SystemExit("돌릴 에셋이 없습니다. asset_id 를 확인해 주세요")

    # Isaac 컨테이너에서는 SimulationApp이 pxr 로딩 경로를 설정합니다.
    # parts와 이를 참조하는 measure, scenes 모두 앱 시작 이후에 불러옵니다.
    from engines import CpuPhysx, IsaacSim
    count, table, code = {}, [], 1
    media_errors = 0
    engine = None
    try:
        if args.engine == "isaac":
            engine = IsaacSim(cond["video"]["width"], cond["video"]["height"])
        jobs, asset_count = prepare_jobs(args, rows, tests, cond)
        if not jobs:
            code = 0
            return code
        if engine is None:
            engine = CpuPhysx()
        for r, usd, info, test, c, ccfg, seed, target in jobs:
            out = args.out / test / r["asset_id"] / f"{c}_seed{seed}"
            out.mkdir(parents=True)
            t0 = time.monotonic()
            base = dict(asset_id=r["asset_id"], kind=r["kind"], test=test, condition=c, seed=seed, usd_sha256=sha256(usd))
            try:
                if test == "spin":
                    scene, ts, xs, status, result, js = run_spin(engine, usd, cond, c, seed, r["spin_body"].strip(), out / "scene.usda")
                    doc = save_run(engine, out, args, cond, usd, base, scene, ts, xs, status, result, js)
                elif r["kind"] == "parts":
                    scene, ts, xs, status, result, js = run_parts(engine, usd, cond, test, ccfg, seed, target, out / "scene.usda")
                    doc = save_run(engine, out, args, cond, usd, base, scene, ts, xs, status, result, js)
                else:
                    scene, shape, ts, xs, status, result = run_soft(engine, usd, cond, test, ccfg, seed, r, out / "scene.usda")
                    base["material"] = material_of(r)
                    doc = save_run(engine, out, args, cond, usd, base, scene, ts, xs, status, result, [], shape)
            except Exception as e:
                traceback.print_exc()
                (out / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                doc = dict(**base, status="error", engine=engine.name, metrics=dict(error=str(e)), joints=[])
            count[doc["status"]] = count.get(doc["status"], 0) + 1
            media_errors += int("video_error" in doc)
            table.append({k: doc[k] for k in ("asset_id", "kind", "test", "condition", "seed", "status", "engine")} | flat(doc) | {"video_status": doc.get("video_status", "unavailable")})
            print("RUN", r["asset_id"], test, c, seed, doc["status"], f"{time.monotonic() - t0:.1f}s", flush=True)
        cols = list(dict.fromkeys(k for row in table for k in row))
        with open(args.out / f"summary_{r['asset_id'] if asset_count == 1 else 'all'}.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, cols)
            w.writeheader()
            w.writerows(table)
        code = int("error" in count or media_errors > 0)
        print("MEDIA_ERRORS", media_errors, flush=True)
        print("RESULTS", json.dumps(count), flush=True)
    finally:
        if engine is not None:
            engine.close(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
