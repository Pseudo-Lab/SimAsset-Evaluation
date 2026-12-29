"""자체 시험. python -m unittest test_extra  (관절체 물리 시험은 ovphysx 가 있을 때만 돕니다)"""
from __future__ import annotations

import contextlib
import csv
import subprocess
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np
from pxr import Gf, Usd, UsdGeom, UsdPhysics

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import measure  # noqa: E402
import parts  # noqa: E402
import run_extra  # noqa: E402
import samples  # noqa: E402

TMP = tempfile.TemporaryDirectory()
SAMPLES = samples.make_all(Path(TMP.name) / "samples")


def run(name, *extra, engine="cpu"):
    out = Path(TMP.name) / name
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        code = run_extra.main(["--assets-csv", str(SAMPLES / "assets_extra.csv"), "--assets-root", str(SAMPLES),
                               "--engine", engine, "--out", str(out), *extra])
    docs = {f"{d['asset_id']}/{d['test']}/{d['condition']}": d
            for d in (json.loads(p.read_text(encoding="utf-8")) for p in out.rglob("result.json"))}
    return code, docs, out, text.getvalue()


class Files(unittest.TestCase):
    def test_bootstrap_before_usd(self):
        # 별도 인터프리터에서 검사해야 다른 시험이 먼저 import한 pxr에 가려지지 않습니다.
        script = """
import sys
import run_extra, engines
calls = []
class Engine:
    def __init__(self, *args):
        assert "pxr" not in sys.modules
        calls.append("start")
    def close(self, code):
        assert "pxr" in sys.modules
        calls.append(code)
engines.IsaacSim = Engine
run_extra.main(["--engine", "isaac", "--inspect", "--assets-root", sys.argv[1], "--assets-csv", sys.argv[2]])
assert calls == ["start", 0], calls
"""
        subprocess.run([sys.executable, "-B", "-c", script, str(SAMPLES), str(SAMPLES / "assets_extra.csv")],
                       cwd=HERE, check=True, stdout=subprocess.DEVNULL)

    def notes(self, name):
        return " / ".join(parts.inspect(SAMPLES / f"{name}.usda")["notes"])

    def test_kinds(self):
        got = {n: parts.inspect(SAMPLES / f"{n}.usda")["kind"] for n in ("drawer", "jar", "cloth", "sponge")}
        self.assertEqual(got, dict(drawer="parts", jar="parts", cloth="mesh", sponge="mesh"))

    def test_file_problems(self):
        self.assertIn("30.0 mm", self.notes("drawer_shifted"))
        self.assertNotIn("어긋나", self.notes("drawer"))
        self.assertIn("고정", self.notes("drawer"))
        self.assertIn("충돌 형상이 없습니다", self.notes("bucket"))
        self.assertIn("한계가 없습니다", self.notes("bucket_unlimited"))
        self.assertIn("armature", self.notes("chain"))
        self.assertNotIn("armature", self.notes("drawer"))

    def test_y_up_and_units(self):
        from scenes import PartsScene
        cond = run_extra.load_conditions(HERE.parent / "isaac_env" / "conditions.yaml")
        path = Path(TMP.name) / "yup.usda"
        samples.bucket(path)
        st = Usd.Stage.Open(str(path))
        UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.y)
        st.Save()
        s = PartsScene(Path(TMP.name) / "yup_scene.usda", path, cond, np.eye(3), (0, 0), 0.5)
        self.assertAlmostEqual(parts.lowest_z(s.colliders, s.start), 0.5, places=6)
        np.testing.assert_allclose(s.upright @ [0, 1, 0], [0, 0, 1], atol=1e-9)
        UsdGeom.SetStageMetersPerUnit(st, 0.01)
        st.Save()
        with self.assertRaisesRegex(ValueError, "m 단위"):
            PartsScene(Path(TMP.name) / "cm.usda", path, cond, np.eye(3), (0, 0), 0.5)

    def test_joint_state_known_angle(self):
        st = Usd.Stage.Open(str(SAMPLES / "bucket.usda"))
        b = [str(p.GetPath()) for p in parts.bodies(st)]
        j = parts.joints(st, b)[0]
        a = np.radians(37.0)
        rx = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
        s = j.state({"/Asset/pail": (np.array([0, 0, .1]), np.eye(3)), "/Asset/handle": (np.array([.003, 0, .2]), rx)})
        self.assertAlmostEqual(s["position"], 37.0, places=5)
        self.assertAlmostEqual(s["gap_mm"], 3.0, places=5)


@unittest.skipUnless(importlib.util.find_spec("ovphysx"), "ovphysx 없음")
class Physics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.docs, cls.out, cls.text = run("physics")

    def test_all_ran(self):
        self.assertEqual(self.code, 0)
        self.assertFalse([k for k, d in self.docs.items() if d["status"] in ("error", "diverged")])

    def test_blocked_drawer_stops_at_gap(self):
        free, hit = (self.docs[f"drawer_blocked/joint/rail_low{s}"]["metrics"] for s in ("", "_contact"))
        self.assertAlmostEqual(free["final"], -200, delta=1)      # 파일 설정 그대로면 판을 뚫고 나감
        self.assertAlmostEqual(hit["final"], -60, delta=1)        # 충돌을 켜면 60 mm 에서 걸림
        self.assertAlmostEqual(self.docs["drawer/joint/rail_low_contact"]["metrics"]["final"], -200, delta=1)

    def test_drop_keeps_joint(self):
        for name in ("drawer", "bucket"):
            d = self.docs[f"{name}/drop/base"]
            self.assertLess(d["joints"][0]["over_limit"], 0.01)
            self.assertLess(d["joints"][0]["max_gap_mm"], 1)
        self.assertEqual(self.docs["drawer/drop/base"]["released_world_joints"], ["world_fixed"])

    def test_open_drawer_starts_open(self):
        d = self.docs["drawer_open/settle/base"]
        self.assertAlmostEqual(d["joints"][0]["start"], -50, delta=0.1)
        self.assertLess(d["metrics"]["start_jump_mm"], 0.5)       # 첫 step 에 0 mm 로 튀면 50
        self.assertEqual(d["joint_state_added"], ["rail"])
        self.assertEqual(self.docs["drawer/settle/base"]["joint_state_added"], [])

    def test_joint_friction_does_not_hide_range(self):
        self.assertLess(self.docs["bucket_stiff/joint/hinge_high"]["metrics"]["miss"], 1)

    def test_sunk_lid_is_reported(self):
        m = self.docs["jar_sunk/settle/base"]["metrics"]
        self.assertGreater(m["start_jump_mm"], 0.3)
        self.assertLess(self.docs["jar/settle/base"]["metrics"]["start_jump_mm"], 0.1)

    def test_chain_bends(self):
        d = self.docs["chain/drop/tilt30"]
        self.assertEqual({j["type"] for j in d["joints"]}, {"ball"})
        self.assertGreater(max(j["max"] for j in d["joints"]), 5)
        self.assertLess(max(j["max_gap_mm"] for j in d["joints"]), 1)

    def test_loose_lid_moves(self):
        m = self.docs["jar/drop/tilt30"]["metrics"]["loose_part_shift_mm"]
        self.assertGreater(m["lid"], 20)
        self.assertLess(self.docs["jar/settle/base"]["metrics"]["loose_part_shift_mm"]["lid"], 5)

    def test_replay_matches_recording(self):
        d = self.out / "drop" / "drawer" / "base_seed0"
        z = np.load(d / "poses.npz")
        st = Usd.Stage.Open(str(d / "replay.usdc"))
        f = 30
        k = int(np.argmin(np.abs(z["t"] - f / 60)))
        for i, b in enumerate(z["bodies"]):
            p, r, _ = parts.split(UsdGeom.XformCache(f).GetLocalToWorldTransform(st.GetPrimAtPath(str(b))))
            np.testing.assert_allclose(p, z["poses"][k, i, :3], atol=1e-6)
            np.testing.assert_allclose(r, parts.quat_to_mat(z["poses"][k, i, 3:]), atol=1e-6)
        self.assertFalse([r for r in st.GetRootLayer().GetExternalReferences() if r])

    def test_render_override_beats_time_samples(self):
        """영상용: 위 층에 쓴 값이 재생 시각과 무관하게 보이는지."""
        st = Usd.Stage.Open(str(self.out / "drop" / "drawer" / "base_seed0" / "replay.usdc"))
        a = next(a for p in st.Traverse() for a in p.GetAttributes() if a.GetNumTimeSamples() > 1)
        want = a.Get(40)
        st.SetEditTarget(st.GetSessionLayer())
        a.Set(want)
        self.assertEqual(a.Get(0), want)

    def test_incline_and_body_spin(self):
        code, docs, out, text = run("incline_spin", "--tests", "incline,spin",
                                    "--assets", "jar,bucket,chain,tray,tray_swapped")
        self.assertEqual(code, 0)
        self.assertFalse([k for k, d in docs.items() if d["status"] in ("error", "diverged")])
        self.assertEqual({k.split("/")[2] for k in docs if "/incline/" in k}, {"base", "yaw90"})
        for name in ("jar", "bucket", "tray"):           # 바닥 마찰이 1 보다 작은 기본 재질이라 내려감
            m = docs[f"{name}/incline/base"]["metrics"]
            self.assertGreater(m["root_slide_mm"], 100)
            self.assertLess(m["start_jump_mm"], 0.1)
            self.assertLess(m["max_ramp_penetration_mm"], 2)
        # 토막을 이은 호스는 본체가 없어 회전을 돌리지 않음
        self.assertIn("해당 없음: chain spin", text)
        self.assertFalse([k for k in docs if k.startswith("chain/spin")])
        self.assertEqual({k.split("/")[2] for k in docs if "/spin/" in k}, {"geom_axis_min", "geom_axis_max"})
        good, bad = (docs[f"{n}/spin/geom_axis_min"]["metrics"] for n in ("tray", "tray_swapped"))
        self.assertLess(good["axis_dev_max_deg"], 15)
        self.assertAlmostEqual(good["inertia_ratio"], 1, places=3)
        self.assertGreater(bad["axis_dev_max_deg"], 90)
        self.assertLess(docs["tray_swapped/spin/geom_axis_max"]["metrics"]["axis_dev_max_deg"], 15)
        self.assertEqual((good["spin_body"], good["hidden_parts"], good["inertia_authored"]), ("base", ["lid"], True))
        m = docs["jar/spin/geom_axis_min"]["metrics"]    # 관성이 없는 파일은 통과해도 그 사실을 남김
        self.assertEqual((m["inertia_authored"], m["inertia_ratio"]), (False, None))
        self.assertAlmostEqual(good["omega_measured_rad_s"], 4 * np.pi, delta=0.1)
        d = out / "spin" / "tray" / "geom_axis_min_seed0"
        self.assertEqual(np.load(d / "poses.npz")["poses"].shape[1:], (1, 7))
        st = Usd.Stage.Open(str(d / "replay.usdc"))      # 영상에도 본체만 보임
        self.assertFalse(st.GetPrimAtPath("/World/Asset/Model/lid"))
        self.assertTrue(st.GetPrimAtPath("/World/Asset/Model/base"))
        ramp = Usd.Stage.Open(str(out / "incline" / "tray" / "base_seed0" / "replay.usdc"))
        self.assertTrue(ramp.GetPrimAtPath("/World/ReplayRamp"))

    def test_spin_rejects_unknown_body(self):
        from scenes import SpinScene
        cond = run_extra.load_conditions(HERE.parent / "isaac_env" / "conditions.yaml")
        with self.assertRaisesRegex(ValueError, "있는 부품: base, lid"):
            SpinScene(Path(TMP.name) / "x.usda", SAMPLES / "tray.usda", cond, "wrong", "geom_axis_min", 0)

    def test_no_overwrite(self):
        with self.assertRaisesRegex(SystemExit, "덮어쓰지"):
            run("physics")


class Soft(unittest.TestCase):
    CUBE = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float) * 0.1 + [0, 0, .5]
    TETS = np.array([[0, 4, 6, 7], [0, 6, 2, 7], [0, 2, 3, 7], [0, 3, 1, 7], [0, 1, 5, 7], [0, 5, 4, 7]])

    def test_known_deformation(self):
        x = self.CUBE.copy()
        x[:, 0] *= 1.1
        m = measure.soft_metrics(self.CUBE, self.TETS, [0, 1], [self.CUBE, x], None)
        self.assertAlmostEqual(m["max_stretch_pct"], 10, places=6)
        self.assertAlmostEqual(m["final_volume_change_pct"], 10, places=6)
        self.assertEqual(m["max_inverted_elements"], 0)
        y = self.CUBE.copy()
        y[7] = [-0.1, -0.1, 0.4]
        m = measure.soft_metrics(self.CUBE, self.TETS, [0, 1], [self.CUBE, y], None)
        self.assertGreater(m["max_inverted_elements"], 0)

    def test_surface_is_closed(self):
        from scenes import open_edges
        tris = measure.surface(self.TETS, self.CUBE)
        self.assertEqual((len(tris), open_edges(tris)), (12, 0))
        a, b, c = (self.CUBE[tris[:, i]] for i in range(3))
        out = np.einsum("ij,ij->i", np.cross(b - a, c - a), (a + b + c) / 3 - self.CUBE.mean(0))
        self.assertTrue((out > 0).all())

    def test_mesh_checks(self):
        from scenes import SoftScene
        cond = run_extra.load_conditions(HERE.parent / "isaac_env" / "conditions.yaml")
        s = SoftScene(Path(TMP.name) / "s.usda", SAMPLES / "sponge.usda", cond, np.eye(3), (0, 0), 1.0)
        self.assertEqual(s.open_edges, 0)
        self.assertAlmostEqual(s.points[:, 2].min(), 1.0, places=6)
        p = Path(TMP.name) / "open.usda"
        samples.sponge(p, open_top=True)
        self.assertGreater(SoftScene(Path(TMP.name) / "o.usda", p, cond, np.eye(3), (0, 0), 1.0).open_edges, 0)

    def test_diagnostics_keeps_short_spike_between_video_frames(self):
        cfg = dict(physics_dt=0.002, settle=dict(lin_vel_mm_s=5, hold_s=0.5))
        xs = [np.array([[x, 0, 0.02]]) for x in (0, 0, 0, 0.00002, 0, 0, 0, 0)]
        ts = [i * cfg["physics_dt"] for i in range(len(xs))]
        rows, stats = measure.soft_diagnostics(ts, xs, cfg)
        self.assertIsNone(rows[0]["node_speed_rms_mm_s"])
        self.assertAlmostEqual(rows[3]["node_speed_rms_mm_s"], 10)
        self.assertEqual(rows[4]["below_limit_s"], 0)
        self.assertAlmostEqual(stats["longest_below_limit_s"], 0.004)
        self.assertEqual(stats["min_node_z_mm"], 20)
        xs[-1][0, 2] = np.nan
        rows, stats = measure.soft_diagnostics(ts, xs, cfg)
        self.assertIsNone(stats["final_min_node_z_mm"])
        self.assertEqual(stats["final_below_limit_s"], 0)

    def test_isaac_call_flow(self):
        """가짜 Isaac 으로 부르는 순서와 저장까지 확인. 물리는 단순 자유 낙하라서 연체 계산을 검증하지 않습니다."""
        calls = []
        fake_isaac(calls)
        try:
            code, docs, out, text = run("soft", "--assets", "cloth,sponge", "--tests", "drop", "--no-video", engine="isaac")
        finally:
            for k in [k for k in sys.modules if k.split(".")[0] in ("isaacsim",)]:
                del sys.modules[k]
        self.assertEqual(code, 0, text)
        self.assertEqual({d["status"] for d in docs.values()}, {"ok"})
        self.assertEqual(calls[:7], ["open", "device cuda", "dt 0.002", "body surface", "material surface", "thickness", "bind"])
        for asset in ("cloth", "sponge"):
            info = docs[f"{asset}/drop/base"]["soft_diagnostics"]
            with (out / "drop" / asset / "base_seed0" / info["file"]).open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), info["samples"])
            self.assertEqual(rows[0]["node_speed_rms_mm_s"], "")
            self.assertAlmostEqual(float(rows[1]["time_s"]) - float(rows[0]["time_s"]), 0.002)
            self.assertGreaterEqual(info["longest_below_limit_s"], 0.5 - 1e-9)
        m = docs["sponge/drop/base"]["metrics"]
        self.assertAlmostEqual(m["max_stretch_pct"], 0, places=3)
        self.assertLess(m["max_floor_penetration_mm"], 0.01)
        self.assertEqual(docs["cloth/drop/base"]["material"]["thickness_m"], 0.002)


def fake_isaac(calls):
    """필요한 이름만 있는 가짜 isaacsim 모듈."""
    world = {}

    class Arr:
        def __init__(self, a): self.a = np.asarray(a)
        def numpy(self): return self.a

    class App:
        def __init__(self, cfg): pass
        def update(self): pass
        def close(self, **k): pass

    class Sim:
        invalidate_physics = staticmethod(lambda: None)
        set_device = staticmethod(lambda d: calls.append(f"device {d}"))
        initialize_physics = staticmethod(lambda: (world.update(ready=True), Sim.step(), Sim.step()))

        @staticmethod
        def setup_simulation(dt=None, device=None):
            world.update(dt=dt)
            calls.append(f"dt {dt}")

        @staticmethod
        def step():
            low = world["x"][:, 2].min()
            world["v"] = 0.0 if low <= 1e-9 else world["v"] - 9.81 * world["dt"]
            world["x"][:, 2] += max(world["v"] * world["dt"], -low)

    def open_stage(path):
        calls.append("open")
        st = Usd.Stage.Open(path)
        world.update(stage=st, ready=False, v=0.0)
        return True, st

    class Body:
        def __init__(self, path, *, deformable_type):
            calls.append(f"body {deformable_type}")
            mesh = UsdGeom.Mesh(world["stage"].GetPrimAtPath(path + "/mesh"))
            pts = np.array(mesh.GetPointsAttr().Get(), float)
            tri = np.array(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
            if deformable_type == "volume":              # 가운데 점과 겉면을 이어 사면체로
                pts = np.vstack([pts, pts.mean(0)])
                tri = np.column_stack([tri, np.full(len(tri), len(pts) - 1)])
            world.update(x=pts.copy(), rest=pts, el=tri)

        def apply_physics_materials(self, m): calls.append("bind")
        def is_physics_tensor_entity_valid(self): return world["ready"]
        def get_nodal_positions(self): return tuple(Arr(a[None].copy()) for a in (world["x"], world["x"], world["rest"]))
        def get_element_indices(self): return (Arr(world["el"][None]),) * 3

    def material(kind):
        class M:
            def __init__(self, path, *, static_frictions, dynamic_frictions, youngs_moduli, poissons_ratios, densities):
                calls.append(f"material {kind}")

            def set_surface_thicknesses(self, v): calls.append("thickness")
        return M
    mods = {"isaacsim": dict(SimulationApp=App), "isaacsim.core.experimental.utils.stage": dict(open_stage=open_stage),
            "isaacsim.core.simulation_manager": dict(SimulationManager=Sim),
            "isaacsim.core.experimental.prims": dict(DeformablePrim=Body),
            "isaacsim.core.experimental.materials": dict(SurfaceDeformableMaterial=material("surface"),
                                                         VolumeDeformableMaterial=material("volume"))}
    for name, items in mods.items():
        full = name.split(".")
        for i in range(1, len(full) + 1):
            k = ".".join(full[:i])
            if k not in sys.modules:
                sys.modules[k] = types.ModuleType(k)
                sys.modules[k].__path__ = []
                if i > 1:
                    setattr(sys.modules[".".join(full[:i - 1])], full[i - 1], sys.modules[k])
        sys.modules[name].__dict__.update(items)


if __name__ == "__main__":
    unittest.main()
