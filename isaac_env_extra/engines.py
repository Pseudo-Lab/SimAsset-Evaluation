"""물리 엔진 두 가지. 둘 다 scenes.py 가 만든 USD 장면을 열어 시간을 진행시키고 상태만 돌려줍니다.

  isaac  Isaac Sim 6.2.0 컨테이너 안. 관절체는 CPU 물리, 연체는 GPU 물리(필수)
  cpu    ovphysx (Isaac Sim 과 같은 PhysX 엔진의 CPU 용 파이썬 패키지). 관절체만. 리눅스·윈도우, GPU 필요 없음
"""
from __future__ import annotations

import numpy as np


class CpuPhysx:
    name = "ovphysx-cpu"

    def __init__(self):
        import ovphysx
        import ovstage
        from ovphysx.population import physics_population_descs
        from ovphysx.samples.python_samples.schema_support import physx_schema_paths
        ovphysx.PhysX.set_cpu_mode(True)
        ovstage.population.register_usd_schemas([*map(str, physx_schema_paths()), str(ovphysx.newton_schema_root())])
        self._ov, self._descs = ovstage, physics_population_descs
        self.px = ovphysx.PhysX()
        self.version = ovphysx.__version__
        self._n = 0

    def run_parts(self, usd, bodies, dt, steps):
        """step 마다 (t, [강체 수, 7] = x y z qw qx qy qz) 를 내보냅니다."""
        from ovphysx.types import TensorType
        self._n += 1
        stage = self._ov.Stage(f"extra-{self._n}")
        binding = None
        try:
            self._ov.population.open_usd_with_desc(stage, str(usd), ordinal=1, time=self._ov.population.DEFAULT_TIME,
                                                   descs=self._descs(rendering=True))
            stage.advance_write_floor(ordinal=1).wait()
            self.px.wait_task(self.px.attach_ovstage(stage, read_ordinal=1))
            binding = self.px.create_tensor_binding(prim_paths=bodies, tensor_type=TensorType.RIGID_BODY_POSE)
            if binding.count != len(bodies):
                raise RuntimeError(f"엔진이 읽은 강체 수가 다릅니다: {binding.count} / {len(bodies)}")
            order = [binding.prim_paths.index(b) for b in bodies]
            buf = np.zeros(binding.shape, np.float32)
            for i in range(1, steps + 1):
                self.px.step_sync(dt)
                binding.read(buf)
                yield i * dt, buf[order][:, [0, 1, 2, 6, 3, 4, 5]].astype(float)
        finally:
            if binding is not None:
                binding.destroy()
            self.px.wait_task(self.px.detach_ovstage())
            stage.destroy()

    def run_soft(self, *a, **k):
        raise SystemExit("연체는 PhysX 가 GPU 에서만 계산합니다. Isaac 컨테이너(--engine isaac)로 돌려 주세요")

    def close(self, code=0):
        self.px.destroy()


class IsaacSim:
    """[미검증] Isaac Sim 6.2.0 공개 소스의 함수와 순서를 보고 썼습니다. GPU 인스턴스에서 아직 안 돌렸습니다."""
    name = "isaac_sim"
    WARMUP = 2                       # SimulationManager.initialize_physics() 가 시작하면서 2 step 진행합니다

    def __init__(self, width=640, height=480):
        from common import isaac_scene
        # 카메라 준비와 빈 프레임 재시도도 이 앱에서만 진행합니다.
        self.app = isaac_scene.start_app(width, height)
        try:
            import isaacsim.core.experimental.utils.stage as stage_utils
            from isaacsim.core.simulation_manager import SimulationManager
        except Exception:
            self.close(1)
            raise
        self.stage_utils, self.sim = stage_utils, SimulationManager
        self.version = "6.2.0"
        self.size = (width, height)

    def _open(self, usd, device, dt):
        self.sim.invalidate_physics()
        ok, stage = self.stage_utils.open_stage(str(usd))
        if not ok:
            raise RuntimeError(f"장면을 열지 못했습니다: {usd}")
        for _ in range(3):
            self.app.update()
        self.sim.set_device(device)
        self.sim.setup_simulation(dt=dt)
        return stage

    def run_parts(self, usd, bodies, dt, steps):
        from isaacsim.core.experimental.prims import RigidPrim
        self._open(usd, "cpu", dt)
        prims = RigidPrim(bodies, resolve_paths=False)
        self.sim.initialize_physics()
        if not prims.is_physics_tensor_entity_valid():   # 확인하지 않으면 멈춰 있는 USD 자세를 조용히 읽습니다
            raise RuntimeError("부품이 물리 엔진에 올라가지 않았습니다")
        if abs(self.sim.get_physics_dt() - dt) > 1e-9:
            raise RuntimeError(f"물리 시간 간격이 다릅니다: {self.sim.get_physics_dt()} / {dt}")
        for i in range(self.WARMUP, steps + 1):
            if i > self.WARMUP:
                self.sim.step()
            p, q = prims.get_world_poses()
            yield i * dt, np.concatenate([np.array(p.numpy(), float), np.array(q.numpy(), float)], axis=1)
        self.sim.invalidate_physics()

    def run_soft(self, usd, prim_path, kind, mat, dt, steps):
        """step 마다 (t, 절점 위치 [V, 3]). 첫 값은 dict(rest 모양과 요소 번호)."""
        from isaacsim.core.experimental.materials import SurfaceDeformableMaterial, VolumeDeformableMaterial
        from isaacsim.core.experimental.prims import DeformablePrim
        self._open(usd, "cuda", dt)
        body = DeformablePrim(prim_path, deformable_type=kind)
        common = dict(static_frictions=[mat["friction"]], dynamic_frictions=[mat["friction"]],
                      youngs_moduli=[mat["youngs_pa"]], poissons_ratios=[mat["poisson"]], densities=[mat["density"]])
        if kind == "surface":
            m = SurfaceDeformableMaterial("/World/SoftMaterial", **common)
            m.set_surface_thicknesses([mat["thickness_m"]])
        else:
            m = VolumeDeformableMaterial("/World/SoftMaterial", **common)
        body.apply_physics_materials(m)
        self.app.update()                                # 계산용 메시가 채워지려면 한 번 갱신해야 합니다
        self.sim.initialize_physics()
        if not body.is_physics_tensor_entity_valid():
            raise RuntimeError("연체가 물리 엔진에 올라가지 않았습니다. 로그의 cooking 오류를 확인해 주세요")
        read = lambda a: np.array(a.numpy()[0])          # noqa: E731
        sim, _, rest = body.get_nodal_positions()
        elements = read(body.get_element_indices()[0]).astype(int)
        yield dict(rest=read(rest).astype(float), elements=elements[(elements >= 0).all(axis=1)])
        yield self.WARMUP * dt, read(sim).astype(float)
        for i in range(self.WARMUP + 1, steps + 1):
            self.sim.step()
            yield i * dt, read(body.get_nodal_positions()[0]).astype(float)
        self.sim.invalidate_physics()

    def render(self, replay, out_dir, center, radius):
        """재생 파일을 프레임마다 찍습니다. 물리는 켜지 않습니다. 기존 isaac_env 의 카메라 코드를 그대로 씁니다."""
        import omni.timeline
        from common.isaac_scene import Scene
        from PIL import Image
        self.sim.invalidate_physics()
        omni.timeline.get_timeline_interface().pause()
        ok, stage = self.stage_utils.open_stage(str(replay))
        if not ok:
            raise RuntimeError(f"재생 파일을 열지 못했습니다: {replay}")
        for _ in range(3):
            self.app.update()
        moving = [a for p in stage.Traverse() for a in p.GetAttributes() if a.GetNumTimeSamples() > 0]
        if not moving:
            raise RuntimeError("재생할 자세나 절점 기록이 없습니다")
        out_dir.mkdir(parents=True)
        cam = Scene.__new__(Scene)                       # 카메라 함수만 빌려 씀 (World 는 만들지 않음)
        cam._camera = None
        n = int(stage.GetEndTimeCode()) + 1
        values = [[a.Get(f) for a in moving] for f in range(n)]
        stage.SetEditTarget(stage.GetSessionLayer())     # 위 층에 값을 직접 써서 시간 재생에 기대지 않음

        def place(f):
            for a, v in zip(moving, values[f]):
                if not a.Set(v):
                    raise RuntimeError(f"재생값 적용 실패: {f}번 {a.GetPath()}")

        def verify(f):
            for a, v in zip(moving, values[f]):
                if a.Get(f) != v:
                    raise RuntimeError(f"재생값 불일치: {f}번 {a.GetPath()}")

        try:
            place(0)
            position = np.asarray(center) + max(4.0 * radius, 0.6) * np.array([0.35, -0.90, 0.26])
            cam._setup_camera(position, center, *self.size, replay=True)
            for f in range(n):
                place(f)
                verify(f)
                image = cam._read_frame(wait_s=180 if f == 0 else 5)
                verify(f)
                Image.fromarray(image).save(out_dir / f"{f:05d}.png")
        finally:
            cam.stop_camera()
        return n

    def close(self, code=0):
        self.app.close(wait_for_replicator=False, exit_code=code)
