"""검사 실행기 (settle, drop, spin, incline, pick, probe 공통)

예)
  python run_test.py settle assets/samples/*.xml                  # 모든 샘플, seed 0~9
  python run_test.py drop my_mug.xml --seeds 3 --no-video          # 빠르게 확인
  python run_test.py spin my_mug.xml --material glass              # materials.yaml 값으로 friction 덮어쓰기
  python run_test.py probe assets/*/model.xml --seeds 1             # 홈 검사 (decomposed, single_hull)

끝나면 results/{검사}/ 아래에 실행별 폴더와 results/{검사}/index.html 이 생깁니다.
"""
from __future__ import annotations

import argparse
import importlib
import os
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# MUJOCO_GL 은 mujoco 를 import 하기 전에 정해야 합니다.
if platform.system() == "Linux" and "MUJOCO_GL" not in os.environ and "DISPLAY" not in os.environ:
    os.environ["MUJOCO_GL"] = "osmesa"
    os.environ.setdefault("PYOPENGL_PLATFORM", "osmesa")

from common.config import load_config, load_materials  # noqa: E402

TESTS = ("settle", "drop", "spin", "incline", "pick", "probe")
SHOW = {"settle": ["settle_class", "jitter", "drift", "settle_time_s"],
        "drop": ["peak_pen", "slide_mm", "settle_time_s", "tilt_final_deg"],
        "spin": ["axis_dev_max_deg", "axis_dev_final_deg", "energy_increase_pct"],
        "incline": ["motion_mode", "mu_k_eff", "runout_mm"],
        "pick": ["precheck", "fail_code", "grasp_width_mm", "grasp_height_mm", "palm_limited"],
        "probe": ["probe_pass", "probe_depth", "probe_floor_gap", "ball_radius"]}


def main():
    ap = argparse.ArgumentParser(description="MuJoCo 에셋 검사")
    ap.add_argument("test", choices=TESTS)
    ap.add_argument("assets", nargs="+")
    ap.add_argument("--seeds", type=int, default=None, help="seed 개수 (기본 config n_seeds)")
    ap.add_argument("--material", default="file")
    ap.add_argument("--out", default=str(ROOT / "results"))
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--video-seeds", type=int, nargs="*", default=None)
    ap.add_argument("--allow-version-mismatch", action="store_true",
                    help="config 의 mujoco_version 과 다른 버전으로 일부러 돌릴 때")
    args = ap.parse_args()

    cfg = load_config(args.test)
    # 2026-12-01: 설치된 MuJoCo 가 config 의 mujoco_version 과 다르면 멈춥니다.
    # 버전이 섞인 결과는 서로 비교할 수 없기 때문입니다 (규약 2장). 일부러 다른 버전으로 돌릴 때만 --allow-version-mismatch
    import mujoco as _mj
    if _mj.__version__ != str(cfg.get("mujoco_version")) and not args.allow_version_mismatch:
        sys.exit(f"MuJoCo {_mj.__version__} 이 설치돼 있지만 config 는 {cfg.get('mujoco_version')} 입니다. "
                 f"requirements.txt 대로 설치하세요 (pip install -r requirements.txt)")
    materials = load_materials()
    n_seeds = args.seeds or cfg["n_seeds"]
    vseeds = set(args.video_seeds if args.video_seeds is not None else cfg["video"]["seeds"])
    run = importlib.import_module(f"tests.{args.test}").run

    t_all = time.time()
    n = 0
    for asset in args.assets:
        for seed in range(n_seeds):
            t0 = time.time()
            res = run(asset, cfg, seed, material=args.material, materials=materials,
                      out_root=args.out, video=(not args.no_video and seed in vseeds))
            for r in (res if isinstance(res, list) else [res]):
                n += 1
                cells = []
                for k in SHOW[args.test]:
                    v = r.metrics.get(k, "-")
                    cells.append(f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}")
                print(f"{r.asset_id:16s} {r.condition:10s} s{seed} {r.status:16s} "
                      f"{'  '.join(cells)} ({time.time() - t0:.1f}s)", flush=True)

    from report import build_report  # noqa: E402
    html = build_report(Path(args.out) / args.test, args.test)
    print(f"\n{n} runs, {time.time() - t_all:.0f}s. 리포트: {html}")


if __name__ == "__main__":
    main()
