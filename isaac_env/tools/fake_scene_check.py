"""runner.py 실행 흐름 점검: Isaac 장면 대신 MuJoCo 로 만든 가짜 장면을 끼웁니다 (GPU 불필요)

    python3 tools/fake_scene_check.py <simasset_env 경로> <MuJoCo 결과 폴더> <에셋 MJCF> <결과 폴더>

가짜 장면은 isaac_scene.Scene 과 같은 함수(reset, place, step, sample, energy ...)를 갖습니다.
속도는 Isaac 판처럼 자세 차이로 계산합니다. 그래서 MuJoCo 원래 결과와 비교하면
"runner.py 의 흐름(시작 자세 넣기, 종료 조건, 안착 판정 순서, 지표, 저장)이 맞는가"를 볼 수 있습니다.
엔진 차이는 없으므로 지표가 거의 같아야 합니다.
"""
from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))


if __name__ == "__main__":
    # simasset_env 의 common 패키지와 이름이 겹치므로 별도 프로세스 경로로 불러옵니다
    import importlib.util

    sim_env, mj_root, asset_xml, out_root = sys.argv[1:5]

    def load_pkg_module(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    # MuJoCo 쪽 모듈은 'mjenv' 라는 이름 아래로 불러 isaac_env 의 common 과 섞이지 않게 함
    import types
    mjenv = types.ModuleType("mjenv")
    sys.modules["mjenv"] = mjenv
    saved = sys.path[:]
    sys.path.insert(0, sim_env)
    for k in [k for k in sys.modules if k == "common" or k.startswith("common.")]:
        del sys.modules[k]
    import common.config as mj_config  # noqa: E402  (simasset_env/common)
    import common.load_asset as mj_load  # noqa: E402
    import mujoco  # noqa: E402
    for k in [k for k in sys.modules if k == "common" or k.startswith("common.")]:
        sys.modules["mjenv." + k] = sys.modules.pop(k)
    sys.path[:] = saved
    sys.path.insert(0, str(HERE))

    import runner  # noqa: E402  (isaac_env)
    from common.geometry import angvel_from_quats, qnorm  # noqa: E402
    from result_writer import Writer  # noqa: E402

    class FakeScene:
        """isaac_scene.Scene 과 같은 모양. 내부는 MuJoCo."""

        def __init__(self, test):
            self.cfg = mj_config.load_config(test)
            self.model, self.info, _ = mj_load.build_model(asset_xml, self.cfg)
            self.data = mujoco.MjData(self.model)
            self.dt = self.model.opt.timestep
            self.body_path = "/World/Asset/fake"
            self.materials = {"fake": {"static_friction": self.info.mu_applied}}
            self.surface_combine = {"friction_combine_mode": "min", "restitution_combine_mode": "max"}
            self.colliders = self.info.col_geoms
            self.colliders_without_material = 0
            self.inertia = np.diag(self.model.body_inertia[self.info.body_id])
            self.mass = float(self.model.body_mass[self.info.body_id])
            self.com_local = self.model.body_ipos[self.info.body_id].copy()
            self.floor = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_GEOM, "floor")
            self.model.opt.enableflags |= mujoco.mjtEnableBit.mjENBL_ENERGY

        def bbox_diag_m(self):
            mujoco.mj_forward(self.model, self.data)
            return mj_load.bbox_diag(self.model, self.data, self.info)

        def exact_collider_points_body(self):
            self.place(np.zeros(3), np.array([1.0, 0.0, 0.0, 0.0]))
            return mj_load.collision_points_world(self.model, self.data, self.info)

        def lowest_z(self, origin, q):
            raise NotImplementedError

        def reset(self):
            mujoco.mj_resetData(self.model, self.data)

        def place(self, origin, q):
            i = self.info
            self.data.qpos[i.free_qpos:i.free_qpos + 3] = origin
            self.data.qpos[i.free_qpos + 3:i.free_qpos + 7] = qnorm(q)
            self.data.qvel[:] = 0
            mujoco.mj_forward(self.model, self.data)
            self._prev = None
            self.steps = 0

        def step(self):
            mujoco.mj_step(self.model, self.data)
            self.steps += 1

        def sample(self):
            i = self.info
            q = qnorm(self.data.qpos[i.free_qpos + 3:i.free_qpos + 7].copy())
            com = self.data.xipos[i.body_id].copy()
            t = self.steps * self.dt
            if self._prev is None:
                v, w = np.zeros(3), np.zeros(3)
            else:
                v = (com - self._prev["com"]) / self.dt
                w = angvel_from_quats(self._prev["quat"], q, self.dt)
            on = 0
            for k in range(self.data.ncon):
                c = self.data.contact[k]
                if self.floor in (c.geom1, c.geom2):
                    on = 1
            if self._prev is None:
                on = 0                                   # Isaac 판과 같게 첫 줄 접촉은 0
            s = dict(t=t, origin=self.data.qpos[i.free_qpos:i.free_qpos + 3].copy(), com=com, quat=q, v=v, w=w, contact_N=float(on), on_floor=on, ncon=on, max_pen_mm=0.0)
            self._prev = s
            return s

        def energy(self, s):
            return float(self.data.energy[0] + self.data.energy[1])

        def start_camera(self, *a):
            pass

        def stop_camera(self):
            pass

    cond = Writer(HERE / "conditions.yaml").cond
    writer = Writer(HERE / "conditions.yaml", root=out_root, date="20261222")
    aid = Path(asset_xml).stem
    asset = dict(asset_id=aid, usd_path=asset_xml, mujoco_asset_id=aid, mujoco_material="file")

    class A:
        pass
    args = A()
    args.seeds, args.mujoco_root = "0-2", mj_root
    worst = {}
    n, diff_status = 0, 0
    for test in ("settle", "drop"):
        args.tests = [test]
        jobs, missing = runner.plan_jobs(args, cond, asset)
        assert not missing, missing
        scene = FakeScene(test)
        for j in jobs:
            spec = runner.SPECS[test](cond["tests"][test], cond["common"])
            st, out = runner.run_job(scene, spec, j, writer, asset, "0" * 64, cond, out_video=False)
            ref = {}
            with open(j["ref"].folder / "summary.csv", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    ref[r["metric"]] = r["value"]
                    ref_status = r["status"]
            mine = {}
            with open(out / "summary.csv", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    mine[r["metric"]] = r["value"]
                    my_status = r["status"]
            n += 1
            diff_status += my_status != ref_status
            for k, v in mine.items():
                if k not in ref:
                    continue
                try:
                    a, b = float(v), float(ref[k])
                except ValueError:
                    if v != ref[k]:
                        worst[(test, k)] = ("다름", v, ref[k])
                    continue
                if math.isnan(a) and math.isnan(b):
                    continue
                d = abs(a - b)
                if d > worst.get((test, k), (0,))[0]:
                    worst[(test, k)] = (d, v, ref[k])
    print(f"실행 {n}개, status 다른 실행 {diff_status}개")
    for (test, k), (d, v, r) in sorted(worst.items()):
        print(f"  {test:6s} {k:24s} 최대 차이 {d if isinstance(d, str) else f'{d:.4g}'}  (Isaac흐름 {v} / MuJoCo {r})")
