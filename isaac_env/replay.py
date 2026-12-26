"""저장한 강체 자세를 별도 정적 USD 장면에서 그립니다. 물리 계산을 다시 실행하지 않습니다."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np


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


def static_body(scene):
    from pxr import Gf, UsdGeom, UsdPhysics

    stage = scene.stage
    body = stage.GetPrimAtPath(scene.body_path)
    UsdPhysics.RigidBodyAPI(body).CreateRigidBodyEnabledAttr(False)
    for collider in scene.colliders:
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
    trace = []
    try:
        place(poses[0])
        scene._setup_camera(position, center, video["width"], video["height"])
        for frame, index, pose in frame_samples(poses, video["fps"]):
            place(pose)
            verify(pose)
            image = scene._read_frame()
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
        for target, meta, poses in recordings:
            if scene.body_path != meta["body_prim"]:
                raise ValueError("강체 경로가 기록과 다릅니다.")
            render_run(scene, target, meta, poses, video, place, verify)
        print("RESULTS", json.dumps({"derived_pose_replay": len(recordings)}), flush=True)
        exit_code = 0
    finally:
        isaac_scene.close_app(wait_for_replicator=False, exit_code=exit_code)
    return exit_code
