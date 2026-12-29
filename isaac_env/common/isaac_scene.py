"""Isaac Sim 장면과 상태 기록 (Isaac 컨테이너 안에서만 import 됩니다)

API 사용법은 김건동님 낙하 kit(matrix.py, 2026-12-16 Brev L4에서 Isaac Sim 6.2.0으로 실행 확인)를
그대로 따랐습니다. 그 kit에 없던 부분은 [미검증] 표시를 붙였습니다.

이 모듈이 하는 일
  1. SimulationApp 시작, World(physics_dt) 생성, 중력 설정
  2. 바닥: FixedCuboid + 물리 재질. 결합 방식(combine mode)은 conditions.yaml 의 surface_material 값
  3. 에셋 USD 불러오기, rigid body 와 충돌 형상 찾기, 물리 재질 읽기, 변형(variant) 값 쓰기
  4. 자세 넣기, 한 step 진행, 상태 읽기 (질량 중심, 자세, 접촉 힘)
  5. 영상 프레임 저장 (replicator, 렌더가 물리를 진행시키지 않는지 확인)
"""
from __future__ import annotations

import time
from contextlib import contextmanager

import numpy as np

from common.geometry import angvel_from_quats, com_world, qnorm, rotate

_APP = None


def start_app(width=640, height=480):
    global _APP
    from isaacsim import SimulationApp
    _APP = SimulationApp({"headless": True, "width": width, "height": height, "multi_gpu": False})
    return _APP


def close_app(*, wait_for_replicator=True, exit_code=0):
    if _APP is not None:
        _APP.close(wait_for_replicator=wait_for_replicator, exit_code=exit_code)


class Scene:
    asset_anchor = "/World/Asset"
    contact_prims = ("/World/Floor",)                    # 접촉을 읽을 상대. 빗면은 add_ramp 가 추가
    has_ramp = False

    def __init__(self, cond: dict):
        from isaacsim.core.api import World
        self.cond = cond
        c = cond["common"]
        self.dt = float(c["physics_dt"])
        self.g = float(c["gravity"][2])
        self.world = World(stage_units_in_meters=1.0, physics_dt=self.dt, rendering_dt=self.dt,
                           backend="numpy")
        self.stage = self.world.stage
        self.obj = None
        self.inertia_ok = False
        self._camera = None
        self.surface_values = cond["surface_material"]

    # ------------------------------------------------------------ 바닥
    def add_floor(self, size_m=20.0, thickness_m=0.05):
        from isaacsim.core.api.materials import PhysicsMaterial
        from isaacsim.core.api.objects import FixedCuboid
        sm = self.cond["surface_material"]
        mat = PhysicsMaterial(prim_path="/World/FloorMaterial", static_friction=sm["static_friction"],
                              dynamic_friction=sm["dynamic_friction"], restitution=sm["restitution"])
        self.surface_combine = self.set_combine_modes("/World/FloorMaterial", sm["friction_combine_mode"],
                                                      sm["restitution_combine_mode"])
        self.floor_material = mat
        # 윗면이 z = 0 (MuJoCo 바닥과 같음)
        self.world.scene.add(FixedCuboid(prim_path="/World/Floor", name="ground", size=1.0,
                                         position=np.array([0.0, 0.0, -thickness_m / 2]),
                                         scale=np.array([size_m, size_m, thickness_m]),
                                         physics_material=mat, color=np.array([0.32, 0.36, 0.39])))

    def add_ramp(self, center, quat, size):
        """[미검증] 고정 빗면 box. 바닥과 같은 재질을 씁니다. add_floor 뒤, add_rigid 앞에 부릅니다."""
        from isaacsim.core.api.objects import FixedCuboid
        self.world.scene.add(FixedCuboid(prim_path="/World/Ramp", name="ramp", size=1.0,
                                         position=np.asarray(center, float), orientation=np.asarray(quat, float),
                                         scale=np.asarray(size, float), physics_material=self.floor_material,
                                         color=np.array([0.40, 0.49, 0.64])))
        self.contact_prims = (*self.contact_prims, "/World/Ramp")
        self.has_ramp = True

    def set_combine_modes(self, material_path, friction_mode, restitution_mode) -> dict:
        """[미검증] PhysxSchema 로 결합 방식을 씁니다. 쓴 뒤 다시 읽어 확인합니다."""
        from pxr import PhysxSchema
        prim = self.stage.GetPrimAtPath(material_path)
        if not prim.IsValid():
            raise RuntimeError(f"재질 prim 이 없습니다: {material_path}")
        api = PhysxSchema.PhysxMaterialAPI.Apply(prim)
        api.CreateFrictionCombineModeAttr().Set(friction_mode)
        api.CreateRestitutionCombineModeAttr().Set(restitution_mode)
        got = dict(friction_combine_mode=str(api.GetFrictionCombineModeAttr().Get()),
                   restitution_combine_mode=str(api.GetRestitutionCombineModeAttr().Get()))
        if got != dict(friction_combine_mode=friction_mode, restitution_combine_mode=restitution_mode):
            raise RuntimeError(f"결합 방식 쓰기 실패: {got}")
        return got

    # ------------------------------------------------------------ 에셋
    def load_asset(self, usd_path, body_prim: str | None = None, anchor="/World/Asset"):
        from isaacsim.core.utils.stage import add_reference_to_stage
        from pxr import Usd, UsdPhysics
        add_reference_to_stage(usd_path=str(usd_path), prim_path=anchor)
        st = self.stage
        if body_prim:
            bpath = anchor + "/" + body_prim.strip("/")
        else:
            bodies = [p for p in st.Traverse() if str(p.GetPath()).startswith(anchor + "/")
                      and p.HasAPI(UsdPhysics.RigidBodyAPI)]
            if len(bodies) != 1:
                raise RuntimeError(f"rigid body 가 {len(bodies)}개입니다. assets.csv 의 body_prim 을 적어 주세요: "
                                   f"{[str(b.GetPath()) for b in bodies]}")
            bpath = str(bodies[0].GetPath())
        self.body_path = bpath
        self.colliders = [p for p in Usd.PrimRange.Stage(st, Usd.TraverseInstanceProxies())
                          if (str(p.GetPath()) == bpath or str(p.GetPath()).startswith(bpath + "/"))
                          and p.HasAPI(UsdPhysics.CollisionAPI)]
        if not self.colliders:
            raise RuntimeError("충돌 형상(CollisionAPI)이 없습니다")
        self.materials = self._read_materials()
        self.corners_body = self._collider_corners_body()
        return bpath

    def _read_materials(self) -> dict:
        """충돌 형상에 묶인 물리 재질. 건동님 kit 와 같은 방식으로 material:binding:physics 를 읽습니다."""
        from pxr import PhysxSchema, UsdPhysics
        mats = {}
        missing = 0
        for p in self.colliders:
            rel = p.GetRelationship("material:binding:physics")
            targets = rel.GetTargets() if rel else []
            if len(targets) != 1:
                missing += 1
                continue
            path = str(targets[0])
            if path in mats:
                continue
            prim = self.stage.GetPrimAtPath(targets[0])
            m = UsdPhysics.MaterialAPI(prim)
            px = PhysxSchema.PhysxMaterialAPI(prim)
            fc = px.GetFrictionCombineModeAttr().Get() if px else None
            rc = px.GetRestitutionCombineModeAttr().Get() if px else None
            mats[path] = dict(static_friction=m.GetStaticFrictionAttr().Get(),
                              dynamic_friction=m.GetDynamicFrictionAttr().Get(),
                              restitution=m.GetRestitutionAttr().Get(),
                              friction_combine_mode=str(fc) if fc is not None else None,
                              restitution_combine_mode=str(rc) if rc is not None else None)
        self.colliders_without_material = missing
        return mats

    def apply_variant(self, overrides: dict) -> dict:
        """variants.<이름> 값을 에셋 물리 재질에 씁니다 (건동님 kit 의 그룹 방식). native 는 아무것도 안 씀."""
        from pxr import UsdPhysics
        keymap = {"asset_static_friction": "StaticFriction", "asset_dynamic_friction": "DynamicFriction",
                  "asset_restitution": "Restitution"}
        if not overrides:
            return self.materials
        if not self.materials:
            raise RuntimeError("변형을 쓸 에셋 물리 재질이 없습니다")
        for path in self.materials:
            m = UsdPhysics.MaterialAPI(self.stage.GetPrimAtPath(path))
            for k, v in overrides.items():
                attr = getattr(m, f"Get{keymap[k]}Attr")()
                if attr.Get() != v and not attr.Set(float(v)):
                    raise RuntimeError(f"재질 값 쓰기 실패: {path} {k}")
        self.materials = self._read_materials()
        return self.materials

    def _collider_corners_body(self) -> np.ndarray:
        """[미검증] 충돌 형상 바운딩박스 꼭짓점들 (body 좌표, m). 최저점·대각선 계산용."""
        from pxr import Usd, UsdGeom
        cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(),
                                  [UsdGeom.Tokens.default_, UsdGeom.Tokens.proxy, UsdGeom.Tokens.guide],
                                  useExtentsHint=False)
        body = self.stage.GetPrimAtPath(self.body_path)
        pts = []
        for p in self.colliders:
            r = cache.ComputeRelativeBound(p, body).ComputeAlignedRange()
            if r.IsEmpty():
                continue
            lo, hi = np.array(r.GetMin()), np.array(r.GetMax())
            for i in range(8):
                pts.append([hi[0] if i & 1 else lo[0], hi[1] if i & 2 else lo[1], hi[2] if i & 4 else lo[2]])
        if not pts:
            raise RuntimeError("충돌 형상 바운딩박스를 구하지 못했습니다")
        return np.array(pts, dtype=float)

    def exact_collider_points_body(self):
        """충돌 메시의 꼭짓점 (body 좌표, m). 메시가 아닌 충돌 형상이 섞여 있으면 None."""
        from pxr import UsdGeom
        cache = UsdGeom.XformCache()
        body = self.stage.GetPrimAtPath(self.body_path)
        meshes = [p for p in self.colliders if p.IsA(UsdGeom.Mesh) and UsdGeom.Mesh(p).GetPointsAttr().Get()]
        if len(meshes) != len(self.colliders):
            return None
        out = []
        for p in meshes:
            M = np.array(cache.ComputeRelativeTransform(p, body)[0])       # 행 벡터 규칙
            out.append(np.array(UsdGeom.Mesh(p).GetPointsAttr().Get(), float) @ M[:3, :3] + M[3, :3])
        return np.concatenate(out)

    def collider_points_body(self) -> np.ndarray:
        """충돌 형상의 점들 (body 좌표, m). 메시는 꼭짓점, 기본 도형은 바운딩박스 꼭짓점."""
        points = self.exact_collider_points_body()
        return self.corners_body if points is None else points

    def bbox_diag_m(self) -> float:
        c = self.corners_body
        return float(np.linalg.norm(c.max(0) - c.min(0)))

    def lowest_z(self, origin, q) -> float:
        return float(min(origin[2] + rotate(q, c)[2] for c in self.corners_body))

    # ------------------------------------------------------------ 회전 검사
    def prepare_spin(self, tcfg):
        """[미검증] 회전 검사 설정. add_rigid 앞에 부릅니다. 에셋 파일은 바꾸지 않고 장면에만 덧씁니다."""
        from pxr import Sdf, Usd, UsdPhysics
        self.g = float(tcfg["gravity"][2])
        # 에셋 파일에 딸려 온 물리 장면은 끕니다. 그 장면의 중력이 남아 무중력에서도 떨어집니다 (TRINIX d00048 에서 확인)
        nested = [p for p in Usd.PrimRange(self.stage.GetPrimAtPath(self.asset_anchor)) if p.IsA(UsdPhysics.Scene)]
        for p in nested:
            p.SetActive(False)
        body = self.stage.GetPrimAtPath(self.body_path)
        body.AddAppliedSchema("PhysxRigidBodyAPI")
        want = {"angularDamping": (Sdf.ValueTypeNames.Float, float(tcfg["angular_damping"])),
                "linearDamping": (Sdf.ValueTypeNames.Float, 0.0),
                "sleepThreshold": (Sdf.ValueTypeNames.Float, 0.0),
                "enableGyroscopicForces": (Sdf.ValueTypeNames.Bool, bool(tcfg["gyroscopic_forces"]))}
        got = {}
        for name, (kind, value) in want.items():
            attr = body.CreateAttribute(f"physxRigidBody:{name}", kind)
            attr.Set(value)
            got[name] = attr.Get()
            if got[name] != value:
                raise RuntimeError(f"강체 설정 쓰기 실패: {name}={got[name]}")
        self.spin_settings = {**got, "disabled_physics_scenes": [str(p.GetPath()) for p in nested]}
        return self.spin_settings

    def geometric_inertia(self):
        from common.spin_math import combine, usd_solids
        return combine(usd_solids(self.stage, self.stage.GetPrimAtPath(self.body_path), self.colliders))

    def authored_inertia(self):
        from common.spin_math import authored_inertia
        return authored_inertia(self.stage.GetPrimAtPath(self.body_path))

    def set_spin(self, omega_world):
        """[미검증] 질량 중심은 멈춘 채 각속도(rad/s, world)만 넣습니다. 단위와 기준점은 tests_isaac/spin.py 가 확인합니다."""
        self.obj.set_velocities(np.array([[0.0, 0.0, 0.0, *omega_world]], dtype=np.float32))

    # ------------------------------------------------------------ 물리
    def add_rigid(self):
        from isaacsim.core.prims import RigidPrim
        # 바닥과의 접촉점·관통 깊이를 읽으려고 contact filter 를 겁니다 [미검증].
        # 이 인자가 안 받아지면 건동님 kit 와 같은 방식(접촉 힘만)으로 되돌아갑니다.
        try:
            self.obj = self.world.scene.add(RigidPrim(
                prim_paths_expr=self.body_path, name="asset", track_contact_forces=True,
                reset_xform_properties=False, contact_filter_prim_paths_expr=list(self.contact_prims),
                max_contact_count=1024))
            self._filter_configured = True
        except TypeError:
            self.obj = self.world.scene.add(RigidPrim(prim_paths_expr=self.body_path, name="asset",
                                                      track_contact_forces=True, reset_xform_properties=False))
            self._filter_configured = False
        return self.obj

    def _contacts(self):
        self._pairs = None
        if not self._filter_configured or self._contact["error"] is not None:
            return None
        try:
            forces, points, _, distances, counts, starts = self.obj.get_contact_force_data(dt=self.dt)
            counts = np.asarray(counts).reshape(-1)
            starts = np.asarray(starts).reshape(-1)
            distances = np.asarray(distances, dtype=float).reshape(-1)
            if counts.size == 0 or starts.size != counts.size or np.any(counts < 0):
                raise ValueError("Invalid contact count/index buffers")
            if self.has_ramp:                            # 상대(바닥, 빗면)별로 힘이 실린 접촉점만 모음
                if counts.size != len(self.contact_prims):
                    raise ValueError(f"Contact pair count {counts.size} != {len(self.contact_prims)}")
                f = np.abs(np.asarray(forces, dtype=float).reshape(-1))
                p = np.asarray(points, dtype=float).reshape(-1, 3)
                pairs = {}
                for prim, count, start in zip(self.contact_prims, counts, starts):
                    fi, pi = f[start:start + count], p[start:start + count]
                    pairs[prim] = (float(fi.sum()), pi[fi > 0].copy())
                self._pairs = pairs
            samples = []
            for count, start in zip(counts, starts):
                if count == 0:
                    continue
                if start < 0 or start + count > distances.size:
                    raise ValueError("Contact separation index exceeds buffer")
                samples.append(distances[start:start + count])
            if not samples:
                return 0, None, None
            distances = np.concatenate(samples)
            if not np.all(np.isfinite(distances)):
                raise ValueError("Contact separation is not finite")
            return distances.size, float(distances.min() * 1000), float(distances.max() * 1000)
        except Exception as exc:
            self._contact["error"] = f"{type(exc).__name__}: {exc}"
            return None

    def contact_diagnostics(self):
        data = self._contact
        if not data["filter_configured"]:
            source = "unavailable"
        elif data["error"] or data["force_without_filtered_contacts"]:
            source = "incomplete_contact_force_data"
        elif data["steps_with_filtered_contacts"]:
            source = "contact_force_data"
        else:
            source = "no_contacts_observed"
        return {"source": source, **data}

    def reset(self):
        self._contact = dict(filter_configured=self._filter_configured, filter_prim=",".join(self.contact_prims),
                             steps_with_net_contact_force=0, steps_with_filtered_contacts=0,
                             force_without_filtered_contacts=0, max_points=0,
                             first_filtered_contact=None, deepest_filtered_contact=None, error=None)
        self.world.reset()
        self.world.get_physics_context().set_gravity(self.g)
        if abs(self.world.get_physics_dt() - self.dt) > 1e-9:
            raise RuntimeError("physics_dt 가 conditions.yaml 과 다릅니다")
        self.com_local = np.asarray(self.obj.get_coms()[0], float).reshape(3)
        self.mass = float(np.asarray(self.obj.get_masses()).item())
        self.inertia = None
        try:                                             # [미검증] 회전 에너지용
            I = np.asarray(self.obj.get_inertias(), float).reshape(-1)[:9].reshape(3, 3)
            self.inertia = I if np.all(np.isfinite(I)) and np.trace(I) > 0 else None
        except Exception:
            self.inertia = None

    def place(self, origin, q):
        self.obj.set_world_poses(positions=np.array([origin], dtype=np.float32),
                                 orientations=np.array([qnorm(q)], dtype=np.float32))
        self.obj.set_velocities(np.zeros((1, 6), dtype=np.float32))
        self._prev = None
        self._t_index0 = self.world.current_time_step_index
        self.steps = 0

    def step(self):
        self.world.step(render=False)
        self.steps += 1
        if self.world.current_time_step_index - self._t_index0 != self.steps:
            raise RuntimeError("물리 step 수가 맞지 않습니다")

    def sample(self) -> dict:
        """상태 읽기. 속도와 각속도는 Isaac API 단위에 기대지 않고 앞 sample 과의 차이로 계산합니다."""
        pos, rot = self.obj.get_world_poses()
        origin = np.asarray(pos, float).reshape(3)
        q = qnorm(np.asarray(rot, float).reshape(4))
        com = com_world(origin, q, self.com_local)
        t = self.steps * self.dt
        if self._prev is None:
            v = np.zeros(3)
            w = np.zeros(3)
            force = 0.0                                  # 첫 줄은 접촉 힘이 이전 step 값일 수 있어 0 (건동님 kit 와 같음)
        else:
            v = (com - self._prev["com"]) / self.dt
            w = angvel_from_quats(self._prev["quat"], q, self.dt)
            force = float(np.linalg.norm(self.obj.get_net_contact_forces(dt=self.dt)[0]))
        on = int(force > 1e-4)
        filtered = None if self._prev is None else self._contacts()
        ncon, min_dist, max_dist = filtered or (0, None, None)
        self._contact["steps_with_net_contact_force"] += on
        if ncon:
            row = dict(t=t, net_force_N=force, count=ncon, min_separation_mm=min_dist, max_separation_mm=max_dist)
            self._contact["steps_with_filtered_contacts"] += 1
            self._contact["max_points"] = max(self._contact["max_points"], ncon)
            if self._contact["first_filtered_contact"] is None:
                self._contact["first_filtered_contact"] = row
            deepest = self._contact["deepest_filtered_contact"]
            if deepest is None or min_dist < deepest["min_separation_mm"]:
                self._contact["deepest_filtered_contact"] = row
        elif on:
            self._contact["force_without_filtered_contacts"] += 1
        if filtered is None:
            ncon = on
        # Keep the required finite 16-column format. Meta indicates whether the zero is a placeholder.
        pen = max(0.0, -min_dist) if min_dist is not None else 0.0
        s = dict(t=t, origin=origin, com=com, quat=q, v=v, w=w, contact_N=force,
                 on_floor=on, ncon=ncon, max_pen_mm=pen)
        if self.has_ramp:
            s.update(on_ramp=0, on_ground=0, v_contact=None)
            if self._prev is not None:
                if self._pairs is None:
                    raise RuntimeError(f"빗면 접촉을 읽지 못했습니다: {self._contact['error']}")
                s["on_ground"] = int(self._pairs["/World/Floor"][0] > 1e-4)
                s["on_ramp"] = int(self._pairs["/World/Ramp"][0] > 1e-4)
                pts = np.concatenate([p for _, p in self._pairs.values()])
                if len(pts):
                    s["v_contact"] = v + np.cross(w, pts.mean(axis=0) - com)
        self._prev = s
        return s

    def energy(self, s) -> float:
        """운동 + 위치 에너지 [J]. 위치에너지 기준 z = 0 (MuJoCo 와 같음)."""
        ke = 0.5 * self.mass * float(s["v"] @ s["v"])
        if self.inertia is not None:
            R = _quat_to_mat(s["quat"])
            Iw = R @ self.inertia @ R.T
            ke += 0.5 * float(s["w"] @ Iw @ s["w"])
        return ke + self.mass * (-self.g) * float(s["com"][2])

    # ------------------------------------------------------------ 영상
    def _camera_state(self, timeline):
        pos, quat = self.obj.get_world_poses()
        # 물리 백엔드가 다음 업데이트에서 버퍼를 재사용할 수 있어 복사합니다.
        return (
            self.world.current_time_step_index,
            timeline.get_current_time(),
            np.array(pos, copy=True),
            np.array(quat, copy=True),
            np.array(self.obj.get_velocities(), copy=True),
        )

    @contextmanager
    def _paused_camera_operation(self, operation):
        import omni.timeline

        timeline = omni.timeline.get_timeline_interface()
        was_playing = timeline.is_playing()
        step_before, time_before, pos_before, quat_before, vel_before = self._camera_state(timeline)
        try:
            if was_playing:
                timeline.pause()
            yield
        finally:
            if was_playing:
                timeline.play()
            elif timeline.is_playing():
                timeline.pause()

        step_after, time_after, pos_after, quat_after, vel_after = self._camera_state(timeline)
        same_clock = step_before == step_after and time_before == time_after
        same_position = np.array_equal(pos_before, pos_after)
        same_orientation = np.array_equal(quat_before, quat_after) or np.array_equal(quat_before, -quat_after)
        same_velocity = np.array_equal(vel_before, vel_after)
        if not (same_clock and same_position and same_orientation and same_velocity):
            raise RuntimeError(
                f"{operation} 중 물리 상태가 바뀌었습니다 "
                f"(step {step_before}→{step_after}, 시간 {time_before}→{time_after}, "
                f"위치 일치={same_position}, 자세 일치={same_orientation}, 속도 일치={same_velocity})"
            )

    def start_camera(self, position, look_at, width, height):
        """[미검증 일부] 건동님 kit 의 replicator 방식. 카메라 담당(강민경님 camera.py)이 생기면 바꿉니다."""
        with self._paused_camera_operation("카메라 준비"):
            self._setup_camera(position, look_at, width, height)

    def _setup_camera(self, position, look_at, width, height, camera_path=None, *, replay=False):
        import omni.replicator.core as rep

        rep.orchestrator.set_capture_on_play(False)
        if not getattr(self, "_lights", False):
            rep.create.light(light_type="Dome", intensity=450)
            rep.create.light(light_type="Distant", rotation=(35, -25, 10), intensity=1800)
            self._lights = True
        cam = camera_path or rep.create.camera(
            position=tuple(map(float, position)), look_at=tuple(map(float, look_at)),
            clipping_range=(0.005, 50.0), focal_length=25)
        rgb = rep.annotators.get("rgb")
        product = rep.create.render_product(cam, (width, height))
        self._camera = (product, rgb, (height, width))
        rgb.attach(product)
        if replay:
            # 정적 장면에서만 렌더 제품과 셰이더를 준비합니다.
            for _ in range(12):
                _APP.update()


    def capture(self, path):
        with self._paused_camera_operation("프레임 촬영"):
            img = self._read_frame()
        from PIL import Image
        Image.fromarray(img).save(path)

    def _read_frame(self, *, wait_s=0):
        import omni.replicator.core as rep

        _, rgb, shape = self._camera
        deadline = time.monotonic() + wait_s
        attempts = 0
        while True:
            rep.orchestrator.step(rt_subframes=4, delta_time=0.0, pause_timeline=True)
            raw = rgb.get_data()
            data = np.asarray(raw)
            if raw is not None and data.size:
                if data.ndim != 3 or data.shape[:2] != shape or data.shape[2] not in (3, 4):
                    raise RuntimeError(f"영상 크기가 다릅니다: {data.shape}, 예상 {shape} RGB/RGBA")
                return data[:, :, :3].copy()
            if time.monotonic() >= deadline:
                raise RuntimeError(f"RGB 프레임이 비었습니다. 대기 한도 {wait_s}초, 마지막 크기 {data.shape}")
            if attempts % 50 == 0:
                print("RGB_WAIT", attempts, data.shape, flush=True)
            attempts += 1
            _APP.update()
            time.sleep(0.1)

    def stop_camera(self):
        if self._camera:
            product, rgb, _ = self._camera
            self._camera = None
            try:
                rgb.detach()
            finally:
                product.destroy()


def _quat_to_mat(q):
    w, x, y, z = qnorm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
