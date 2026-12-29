"""빗면 실행 흐름 점검: Isaac 장면 대신 MuJoCo 장면을 runner.run_job 에 끼웁니다 (GPU 불필요)

    python3 isaac_env/tools/incline_check.py simasset_env <결과를 둘 빈 폴더>

MuJoCo 원본 검사로 샘플 4종 × 시드 10개를 두 방향(base, yaw90)으로 먼저 돌리고, 그 기록에서 시작 자세를 읽어 Isaac 판 코드로 다시 돌립니다.
물리는 같으므로 두 결과가 거의 같아야 합니다. PhysX 자체는 확인하지 못합니다.
"""
import csv
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]


def main(sim_env, out_root):
    sim_env, out_root = Path(sim_env).resolve(), Path(out_root).resolve()

    def drop_common():
        for k in [k for k in sys.modules if k == "common" or k.startswith("common.")]:
            del sys.modules[k]

    sys.path.insert(0, str(sim_env))
    import mujoco
    from common.config import load_config
    from common.load_asset import bbox_diag, build_model
    from common.metrics import enable_energy
    from tests import incline as mj
    cfg = load_config("incline")
    names = ("block_mu03", "block_mu05", "block_badcom", "sphere")
    xmls = {k: sim_env / "assets" / "samples" / f"{k}.xml" for k in names}
    yaws = {"base": 0.0, "yaw90": 90.0}
    refs = {(k, c): {s: mj.run_one(x, cfg, s, c, yaw, out_root=out_root / "mujoco", plot=False) for s in range(10)}
            for k, x in xmls.items() for c, yaw in yaws.items()}
    drop_common()                                        # 두 폴더의 common 패키지 이름이 겹쳐서 갈아 끼움
    sys.path[0] = str(HERE)
    from runner import plan_jobs, run_job
    from result_writer import Writer
    from common.geometry import angvel_from_quats, qnorm
    from tests_isaac.incline import Incline

    class FakeScene:
        has_ramp = True

        def __init__(self, xml, surface):
            self.model, self.info, _ = build_model(xml, cfg, scene_hook=mj.ramp_hook(cfg))
            self.data, self.dt = mujoco.MjData(self.model), self.model.opt.timestep
            enable_energy(self.model)
            i = self.info
            mu = i.mu_applied
            self.body_path, self.surface_combine, self.surface_values = "/World/Asset/fake", {}, surface
            self.materials = {"fake": dict(static_friction=mu, dynamic_friction=mu, friction_combine_mode=None)}
            self.colliders, self.colliders_without_material = i.col_geoms, 0
            self.mass, self.inertia = float(self.model.body_mass[i.body_id]), 1
            self.com_local = self.model.body_ipos[i.body_id].copy()
            self.ids = {mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_GEOM, k): k for k in ("ramp", "floor")}

        def bbox_diag_m(self):
            mujoco.mj_forward(self.model, self.data)
            return bbox_diag(self.model, self.data, self.info)

        def collider_points_body(self):
            mujoco.mj_forward(self.model, self.data)
            b = self.info.body_id
            rng = np.random.default_rng(0).normal(size=(4000, 3))      # 공처럼 둥근 형상도 여러 방향의 최저점으로 채움
            dirs = [[0, 0, 1.0], [0, 1.0, 0], [1.0, 0, 0], *rng[:400]]
            pts = np.concatenate([mj.collision_points_world(self.model, self.data, self.info, lowest_dir=np.array(v) / np.linalg.norm(v))
                                  for v in dirs])
            return (pts - self.data.xpos[b]) @ self.data.xmat[b].reshape(3, 3)

        def reset(self):
            mujoco.mj_resetData(self.model, self.data)

        def place(self, origin, q):
            a = self.info.free_qpos
            self.data.qpos[a:a + 3], self.data.qpos[a + 3:a + 7], self.data.qvel[:] = origin, qnorm(q), 0
            mujoco.mj_forward(self.model, self.data)
            self._prev, self.steps = None, 0

        def step(self):
            mujoco.mj_step(self.model, self.data)
            self.steps += 1

        def sample(self):
            a, dat = self.info.free_qpos, self.data
            q, com = qnorm(dat.qpos[a + 3:a + 7].copy()), dat.xipos[self.info.body_id].copy()
            first = self._prev is None
            v = np.zeros(3) if first else (com - self._prev["com"]) / self.dt
            w = np.zeros(3) if first else angvel_from_quats(self._prev["quat"], q, self.dt)
            on, pts, f = dict(ramp=0, floor=0), [], np.zeros(6)
            for k in range(0 if first else dat.ncon):
                c = dat.contact[k]
                mujoco.mj_contactForce(self.model, dat, k, f)
                name = self.ids.get(c.geom1) or self.ids.get(c.geom2)
                if name and f[0] > 0:
                    on[name] = 1
                    pts.append(c.pos.copy())
            touch = int(on["ramp"] or on["floor"])
            self._prev = dict(t=self.steps * self.dt, origin=dat.qpos[a:a + 3].copy(), com=com, quat=q, v=v, w=w,
                              contact_N=float(touch), on_floor=touch, ncon=len(pts), max_pen_mm=0.0,
                              on_ramp=on["ramp"], on_ground=on["floor"],
                              v_contact=v + np.cross(w, np.mean(pts, axis=0) - com) if pts else None)
            return self._prev

        def energy(self, s):
            return float(self.data.energy[0] + self.data.energy[1])

    writer = Writer(HERE / "conditions.yaml", root=out_root / "isaac_style", date="20261228")
    cond = writer.cond
    bad = 0
    for name, condition in refs:
        args = type("A", (), dict(seeds="0-9", tests=["incline"], mujoco_root=out_root / "mujoco", condition=condition))()
        xml, ref = xmls[name], refs[name, condition]
        asset = dict(asset_id=name, usd_path=str(xml), mujoco_asset_id=ref[0].asset_id, mujoco_material="file")
        jobs, missing = plan_jobs(args, cond, asset)
        assert not missing and len(jobs) == 10, missing
        scene, modes, worst = FakeScene(xml, cond["surface_material"]), [], {}
        for j in jobs:
            r = ref[j["seed"]]
            st, out = run_job(scene, Incline(cond["tests"]["incline"], cond["common"]), j, writer, asset, "0" * 64,
                              cond, False)
            got = {x["metric"]: x["value"] for x in csv.DictReader((out / "summary.csv").open(encoding="utf-8"))}
            same = st == r.status and all(str(got[k]) == str(r.metrics[k]) for k in ("motion_mode", "left_ramp"))
            bad += not same
            modes.append(got["motion_mode"])
            for k in ("mu_k_eff", "slip_ratio", "ramp_exit_speed_mm_s", "runout_mm", "settle_time_s"):
                if k in got and k in r.metrics and not math.isnan(float(r.metrics[k])):
                    worst[k] = max(worst.get(k, 0), abs(float(got[k]) - float(r.metrics[k])))
        # Isaac 단독 에셋 경로: MuJoCo 기록 없이 안착부터 다시 함. 난수가 달라 값은 비교하지 않고 모드와 출발 거리만 봄
        solo = dict(test="incline", condition=condition, ccfg={"yaw_deg": yaws[condition]}, seed=0, isaac_only=True)
        st, out = run_job(scene, Incline(cond["tests"]["incline"], cond["common"]), solo, writer,
                          {**asset, "asset_id": name + "_solo"}, "0" * 64, cond, False)
        got = {x["metric"]: x["value"] for x in csv.DictReader((out / "summary.csv").open(encoding="utf-8"))}
        same = got["motion_mode"] == modes[0] and abs(float(got["travel_m"]) - ref[0].metrics["travel_m"]) < 0.02
        bad += not same
        print(f"  Isaac 단독 경로: {st} {got['motion_mode']} travel {float(got['travel_m']):.4f} (MuJoCo {ref[0].metrics['travel_m']:.4f})")
        print(f"{name:13s} {condition:5s} {sorted(set(modes))} 최대 차이", {k: round(v, 4) for k, v in worst.items()})
    print("status·motion_mode·left_ramp 불일치:", bad, "/ 88 (MuJoCo 짝 80 + 단독 경로 8)")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main(*sys.argv[1:3]) else 0)
