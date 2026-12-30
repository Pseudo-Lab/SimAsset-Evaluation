"""저장한 강체 자세를 별도 정적 USD 장면에서 그립니다. 물리 계산을 다시 실행하지 않습니다."""
import csv
import hashlib
import json
import traceback
from pathlib import Path

import numpy as np

from common.geometry import rotate


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_recording(root, writer, job, asset, asset_sha):
    target = writer.run_dir(job["test"], asset["asset_id"], job["condition"], job["seed"], mkdir=False)
    source = root / target.relative_to(writer.root)
    if target.exists() or root.resolve() == writer.root.resolve():
        raise ValueError("재생 결과는 별도의 새 경로에 저장하세요.")
    meta = json.loads((source / "meta.json").read_text(encoding="utf-8"))
    expected = writer.base(asset["asset_id"], asset_sha, job["test"], job["condition"], job["seed"])
    if (meta["run_id"] != expected["run_id"] or meta["conditions_sha256"] != digest(writer.cond_path)
            or meta["batch"] != writer.batch_name() or meta["asset_usd"] != asset["usd_path"]):
        raise ValueError("재생할 실행 또는 조건이 다릅니다.")
    with (source / "summary.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if not rows or any(row["run_id"] != expected["run_id"] or row["asset_sha256"] != asset_sha
                       or row["status"] not in ("ok", "unsettled") for row in rows):
        raise ValueError("완료된 동일 에셋의 물리 결과만 재생할 수 있습니다.")
    pose_path = source / "body_poses.npz"
    if meta["body_poses"]["sha256"] != digest(pose_path):
        raise ValueError("강체 자세의 SHA-256이 다릅니다.")
    with np.load(pose_path, allow_pickle=False) as data:
        poses = data["poses"]
    if (poses.shape != (meta["n_steps"], 8) or not len(poses) or not np.all(np.isfinite(poses))
            or not np.allclose(np.linalg.norm(poses[:, 4:], axis=1), 1, atol=1e-6)
            or not np.allclose(poses[:, 0], np.arange(len(poses)) * meta["physics_dt"], atol=1e-9)):
        raise ValueError("강체 자세의 표본·시간·회전이 올바르지 않습니다.")
    with (source / "timeseries.csv").open(encoding="utf-8") as stream:
        times = [float(row["t"]) for row in csv.DictReader(stream)]
    if len(times) != len(poses) or not np.allclose(poses[:, 0], times, atol=1e-8):
        raise ValueError("시계열과 자세의 시간이 다릅니다.")
    return target, meta, poses


def frame_samples(poses, fps):
    """기존 촬영과 동일하게 각 목표 시각 이상인 첫 저장 표본을 선택합니다."""
    for frame in range(int(np.floor(poses[-1, 0] * fps + 1e-9)) + 1):
        index = np.searchsorted(poses[:, 0], frame / fps - 1e-9)
        yield frame, int(index), poses[index]


def static_ramp(stage, tcfg):
    """영상용 빗면. 움직임이 보이도록 두 색 체커를 메시 두 개로 그립니다 (칸 크기와 색은 conditions.yaml)."""
    from pxr import Gf, UsdGeom, Vt

    from tests_isaac.incline import ramp_pose, slope_axes

    center, quat, (length, width, thick) = ramp_pose(tcfg)
    box = UsdGeom.Cube.Define(stage, "/World/ReplayRamp")
    box.CreateSizeAttr(1.0)
    box.AddTranslateOp().Set(Gf.Vec3d(*map(float, center)))
    box.AddOrientOp().Set(Gf.Quatf(float(quat[0]), Gf.Vec3f(*map(float, quat[1:]))))
    box.AddScaleOp().Set(Gf.Vec3f(float(length), float(width), float(thick)))
    tex = tcfg["ramp"]["texture"]
    box.CreateDisplayColorAttr([Gf.Vec3f(*tex["rgb1"])])
    d, n = slope_axes(np.radians(tcfg["angle_deg"]))
    y, cell, lift = np.array([0.0, 1.0, 0.0]), tex["cell_m"], 0.0002
    points = []
    for i in range(round(length / cell)):
        for j in range(round(width / cell)):
            if (i + j) % 2:
                for a, b in ((i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)):
                    points.append(-a * cell * d + (b * cell - width / 2) * y + lift * n)
    mesh = UsdGeom.Mesh.Define(stage, "/World/ReplayRampChecker")
    mesh.CreatePointsAttr([Gf.Vec3f(*map(float, p)) for p in points])
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray([4] * (len(points) // 4)))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(list(range(len(points)))))
    mesh.CreateSubdivisionSchemeAttr("none")
    mesh.CreateDoubleSidedAttr(True)
    mesh.CreateDisplayColorAttr([Gf.Vec3f(*tex["rgb2"])])


def follow_targets(poses, center_body, gain):
    """따라가는 카메라의 목표점. MuJoCo incline 처럼 물리 표본마다 gain 만큼 다가갑니다."""
    centers = np.array([p[1:4] + rotate(p[4:], center_body) for p in poses])
    out = centers.copy()
    for i in range(1, len(out)):
        out[i] = out[i - 1] + gain * (centers[i] - out[i - 1])
    return out


def follow_camera(stage, path="/World/ReplayCamera"):
    from pxr import Gf, UsdGeom

    camera = UsdGeom.Camera.Define(stage, path)
    camera.CreateFocalLengthAttr(25.0)
    camera.CreateClippingRangeAttr(Gf.Vec2f(0.005, 50.0))
    matrix = UsdGeom.Xformable(camera).MakeMatrixXform()

    def aim(position, target):
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(*map(float, position)), Gf.Vec3d(*map(float, target)),
                                       Gf.Vec3d(0, 0, 1))
        matrix.Set(view.GetInverse())
    return path, aim


def static_body(scene):
    from pxr import Gf, UsdGeom, UsdPhysics

    stage = scene.stage
    body = stage.GetPrimAtPath(scene.body_path)
    UsdPhysics.RigidBodyAPI(body).CreateRigidBodyEnabledAttr(False)
    for collider in scene.colliders:
        if collider.IsInstanceProxy():
            continue
        UsdPhysics.CollisionAPI(collider).CreateCollisionEnabledAttr(False)
    transform = UsdGeom.Xformable(body)
    scale = Gf.Transform(transform.GetLocalTransformation()).GetScale()
    matrix = transform.MakeMatrixXform()
    transform.SetResetXformStack(True)
    floor = UsdGeom.Cube.Define(stage, "/World/ReplayFloor")
    floor.CreateSizeAttr(1.0)
    floor.AddTranslateOp().Set(Gf.Vec3d(0, 0, -0.025))
    floor.AddScaleOp().Set(Gf.Vec3f(20, 20, 0.05))
    floor.CreateDisplayColorAttr([Gf.Vec3f(0.32, 0.36, 0.39)])

    def place(pose):
        xyz, quat = pose[1:4], pose[4:]
        value = Gf.Transform()
        value.SetTranslation(Gf.Vec3d(*map(float, xyz)))
        value.SetRotation(Gf.Rotation(Gf.Quatd(float(quat[0]), Gf.Vec3d(*map(float, quat[1:])))))
        value.SetScale(scale)
        if not matrix.Set(value.GetMatrix()):
            raise RuntimeError("재생 자세를 적용하지 못했습니다.")

    def verify(pose):
        world = Gf.Transform(UsdGeom.XformCache().GetLocalToWorldTransform(body))
        quat = world.GetRotation().GetQuat()
        actual = np.array([quat.GetReal(), *quat.GetImaginary()])
        if (not np.allclose(world.GetTranslation(), pose[1:4], atol=1e-6, rtol=0)
                or abs(actual @ pose[4:]) < 1 - 1e-6):
            raise RuntimeError("재생 장면의 강체 원점이나 자세가 기록과 다릅니다.")
    return place, verify


def render_run(scene, target, meta, poses, video, place, verify):
    from PIL import Image

    target.mkdir(parents=True, exist_ok=False)
    frames = target / "frames_visual"
    frames.mkdir()
    origins = poses[:, 1:4]
    center = (origins.min(axis=0) + origins.max(axis=0)) / 2
    radius = np.linalg.norm(origins - center, axis=1).max() + np.linalg.norm(scene.corners_body, axis=1).max()
    position = center + max(4.5 * radius, 0.6) * np.array([0., -0.985, 0.174])
    follow = video["cameras"][meta["test"]] if meta.get("test") == "incline" else None
    camera_path = aim = None
    if follow:
        corners = scene.corners_body
        targets = follow_targets(poses, (corners.min(axis=0) + corners.max(axis=0)) / 2, follow["follow_gain"])
        el = np.radians(follow["elevation_deg"])
        diag = float(np.linalg.norm(np.ptp(corners, axis=0)))
        offset = max(diag * follow["dist_factor"], follow["min_dist_m"]) * np.array([0., -np.cos(el), np.sin(el)])
        camera_path, aim = follow_camera(scene.stage)
        aim(targets[0] + offset, targets[0])
    trace = []
    try:
        place(poses[0])
        scene._setup_camera(position, center, video["width"], video["height"],
                            camera_path=camera_path, replay=True)
        for frame, index, pose in frame_samples(poses, video["fps"]):
            place(pose)
            if aim:
                aim(targets[index] + offset, targets[index])
            verify(pose)
            # 첫 프레임은 캐시 준비 시간을 허용합니다. 다음 자세로 넘어가기 전에 다시 검증합니다.
            image = scene._read_frame(wait_s=180 if frame == 0 else 5)
            verify(pose)
            Image.fromarray(image).save(frames / f"{frame:05d}.png")
            trace.append(dict(frame=frame, sample=index, t_s=float(pose[0])))
    finally:
        scene.stop_camera()
    report = dict(kind="derived_pose_replay", source_run_id=meta["run_id"],
                  source_pose_sha256=meta["body_poses"]["sha256"], source_body_prim=meta["body_prim"],
                  fps=video["fps"], video_frames=len(trace), frames=trace)
    (target / "replay.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("REPLAY", meta["run_id"], len(trace), flush=True)


def render_recordings(recordings, writer, asset, usd):
    from common import isaac_scene

    video = writer.cond["video"]
    isaac_scene.start_app(video["width"], video["height"])
    exit_code = 1
    try:
        import omni.timeline
        timeline = omni.timeline.get_timeline_interface()
        timeline.pause()
        scene = isaac_scene.Scene(writer.cond)
        scene.load_asset(usd, asset.get("body_prim") or None)
        place, verify = static_body(scene)
        if recordings and recordings[0][1].get("test") == "incline":
            static_ramp(scene.stage, writer.cond["tests"]["incline"])
        for target, meta, poses in recordings:
            if scene.body_path != meta["body_prim"]:
                raise ValueError("강체 경로가 기록과 다릅니다.")
            render_run(scene, target, meta, poses, video, place, verify)
        print("RESULTS", json.dumps({"derived_pose_replay": len(recordings)}), flush=True)
        exit_code = 0
    except Exception:
        # 앱 종료 시 Python 예외가 사라지기 전에 원인을 기록합니다.
        traceback.print_exc()
        raise
    finally:
        isaac_scene.close_app(wait_for_replicator=False, exit_code=exit_code)
    return exit_code
