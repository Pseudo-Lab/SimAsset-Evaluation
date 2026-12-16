"""Optional side footage from the same states as the standard pick clips."""
from __future__ import annotations

import mujoco
import numpy as np

from common.load_asset import collision_points_world, sha256_of
from common.recorder import ClipRecorder, _cam_quat
from common.writer import write_meta


class PickSideRecorder(ClipRecorder):
    def __init__(self, model, data, cfg, out, info, diag, gripper):
        self.out = out
        self.body_id = info.body_id
        points = collision_points_world(model, data, info)
        center = (points.min(axis=0) + points.max(axis=0)) * 0.5
        rotation = data.xmat[self.body_id].reshape(3, 3)
        self.local_center = rotation.T @ (center - data.xpos[self.body_id])
        self.look = np.array([0., 1., 0.])
        self.min_dist = max(0.28, diag * 2.4)
        self.finger_length = gripper["finger_length_m"]
        super().__init__(model, cfg, out / "clip_side.partial.mp4", overlay=True)
        self.elev = np.radians(5)

    def set_grasp_direction(self, axis):
        # Look across the closing axis, so both pads are visible in profile.
        self.look = np.array([-axis[1], axis[0], 0.])

    def set_camera(self, data, target, dist):
        up = np.array([0., 0., 1.])
        forward = np.cos(self.elev) * self.look - np.sin(self.elev) * up
        self.m.cam_pos[self.cam_id] = target - dist * forward
        self.m.cam_quat[self.cam_id] = _cam_quat(forward, up)
        mujoco.mj_camlight(self.m, data)

    def capture(self, data, text, gripper_pos):
        if data.time + 1e-9 < self.next_t:
            return
        rotation = data.xmat[self.body_id].reshape(3, 3)
        target = data.xpos[self.body_id] + rotation @ self.local_center
        dist = self.min_dist
        if gripper_pos is not None:
            # The object stays centered. Widen the shot when the gripper rises above it.
            above = gripper_pos[2] - target[2] + self.finger_length + 0.025
            dist = max(dist, 2.8 * above)
        pos = self.m.cam_pos[self.cam_id].copy()
        quat = self.m.cam_quat[self.cam_id].copy()
        try:
            self.maybe_capture(data, text=text, target=target, dist=dist)
        finally:
            self.m.cam_pos[self.cam_id] = pos
            self.m.cam_quat[self.cam_id] = quat
            mujoco.mj_camlight(self.m, data)

    def publish(self, standard_out, base, meta, status):
        side_path = self.out / "clip_side.mp4"
        (self.out / "clip_side.partial.mp4").rename(side_path)
        files = [standard_out / name for name in ("timeseries.csv", "timeseries_pick.csv", "clip_visual.mp4")]
        manifest = {
            "schema_version": 1,
            **{key: base[key] for key in ("run_id", "asset_id", "asset_sha256", "test", "material", "condition", "seed")},
            **{key: meta[key] for key in ("common_version", "common_hash", "scene_xml_sha256", "mujoco")},
            "status": status,
            "fps": self.fps,
            "files": {path.name: {"sha256": sha256_of(path)} for path in (*files, side_path)},
        }
        pending = self.out / "manifest.partial.json"
        write_meta(pending, manifest)
        pending.rename(self.out / "manifest.json")
