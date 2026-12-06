"""빗면 검사를 MuJoCo 창에서 직접 보며 돌려 봅니다 (내 컴퓨터용, 기록 없음).

  macOS:          mjpython view_incline.py assets/samples/block_mu03.xml
  Windows/Linux:  python   view_incline.py assets/samples/block_mu03.xml

  --seed 0        흔들기 seed
  --material glass

순서는 run_incline.py 와 같습니다: 평평한 바닥에서 안착 → 그 자세로 45° 빗면 위에 놓기 → 놓아 줌.
창을 닫으면 끝납니다. 수치 기록이 필요하면 run_incline.py 를 쓰세요.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import mujoco  # noqa: E402
import mujoco.viewer  # noqa: E402
import numpy as np  # noqa: E402

from common.config import load_config, load_materials  # noqa: E402
from common.load_asset import build_model  # noqa: E402
from tests.incline import _perturb, place_on_ramp, ramp_hook, settle_flat  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("asset")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--material", default="file")
    a = ap.parse_args()

    cfg = load_config("incline")
    model, info, _ = build_model(a.asset, cfg, a.material, load_materials(), scene_hook=ramp_hook(cfg))
    data = mujoco.MjData(model)
    q_rest, _, _ = settle_flat(model, data, info, cfg)
    q_pert, dpos, _ = _perturb(np.random.default_rng(a.seed), cfg)
    place_on_ramp(model, data, info, cfg, q_rest, q_pert, dpos)   # yaw 0 (base)
    print(f"{info.asset_id}: mass {info.mass:.3f} kg, mu {info.mu}, 빗면 {cfg['angle_deg']}°")

    with mujoco.viewer.launch_passive(model, data) as v:
        v.cam.lookat[:] = [-0.1, 0, 0.1]
        v.cam.distance = 1.0
        v.cam.azimuth = 90       # 옆에서 봄. 내리막(+x)이 화면 오른쪽
        v.cam.elevation = -12
        v.opt.geomgroup[1] = 1   # visual 메시
        v.opt.geomgroup[3] = 0   # collision 메시 (숫자 키 3 으로 켜고 끄기)
        time.sleep(1.0)          # 창이 뜬 뒤 1초 기다렸다가 놓음
        while v.is_running():
            t0 = time.time()
            mujoco.mj_step(model, data)
            v.sync()
            time.sleep(max(0.0, model.opt.timestep - (time.time() - t0)))


if __name__ == "__main__":
    main()
