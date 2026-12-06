"""빗면 검사 실행기

예)
  python run_incline.py assets/samples/*.xml                    # 모든 샘플, seed 0~9, 45° 빗면
  python run_incline.py my_mug.xml --seeds 3                    # seed 0~2
  python run_incline.py my_mug.xml --material glass             # materials.yaml 값으로 덮어쓰기
  python run_incline.py my_mug.xml --no-video                   # 영상 없이 (빠름)

끝나면 results/incline/ 아래에 실행별 폴더와 results/incline/index.html 이 생깁니다.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# MUJOCO_GL 은 mujoco 를 import 하기 전에 정해야 합니다.
# Linux 서버(화면 없음)는 osmesa(CPU) 를 기본으로 씁니다. GPU 가 있으면 MUJOCO_GL=egl 로 실행하세요.
import os  # noqa: E402
import platform  # noqa: E402
if platform.system() == "Linux" and "MUJOCO_GL" not in os.environ and "DISPLAY" not in os.environ:
    os.environ["MUJOCO_GL"] = "osmesa"
    os.environ.setdefault("PYOPENGL_PLATFORM", "osmesa")

from common.config import load_config, load_materials  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="MuJoCo 빗면 검사")
    ap.add_argument("assets", nargs="+")
    ap.add_argument("--seeds", type=int, default=None, help="seed 개수 (기본 config n_seeds)")
    ap.add_argument("--material", default="file")
    ap.add_argument("--out", default=str(ROOT / "results"))
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--video-seeds", type=int, nargs="*", default=None)
    ap.add_argument("--allow-version-mismatch", action="store_true",
                    help="config 의 mujoco_version 과 다른 버전으로 일부러 돌릴 때")
    args = ap.parse_args()

    cfg = load_config("incline")
    # 2026-12-01: 설치된 MuJoCo 가 config 의 mujoco_version 과 다르면 멈춥니다.
    # 버전이 섞인 결과는 서로 비교할 수 없기 때문입니다 (규약 2장). 일부러 다른 버전으로 돌릴 때만 --allow-version-mismatch
    import mujoco as _mj
    if _mj.__version__ != str(cfg.get("mujoco_version")) and not args.allow_version_mismatch:
        sys.exit(f"MuJoCo {_mj.__version__} 이 설치돼 있지만 config 는 {cfg.get('mujoco_version')} 입니다. "
                 f"requirements.txt 대로 설치하세요 (pip install -r requirements.txt)")
    materials = load_materials()
    n_seeds = args.seeds or cfg["n_seeds"]
    vseeds = set(args.video_seeds if args.video_seeds is not None else cfg["video"]["seeds"])

    from tests.incline import run  # noqa: E402

    t_all = time.time()
    results = []
    for asset in args.assets:
        for seed in range(n_seeds):
            t0 = time.time()
            res = run(asset, cfg, seed, material=args.material, materials=materials,
                      out_root=args.out, video=(not args.no_video and seed in vseeds))
            for r in (res if isinstance(res, list) else [res]):   # condition 마다 하나 (base, yaw90)
                results.append(r)
                mm = r.metrics
                def f(k):
                    v = mm.get(k, "-")
                    return f"{v:.4g}" if isinstance(v, float) else str(v)
                print(f"{r.asset_id:14s} {r.condition:6s} s{seed} {r.status:16s} mode={f('motion_mode'):9s} "
                      f"mu_k={f('mu_k_eff'):7s} "
                      f"runout={f('runout_mm'):7s}mm ({time.time() - t0:.1f}s)", flush=True)

    from report import build_report  # noqa: E402
    html = build_report(Path(args.out) / "incline")
    print(f"\n{len(results)} runs, {time.time() - t_all:.0f}s. 리포트: {html}")


if __name__ == "__main__":
    main()
