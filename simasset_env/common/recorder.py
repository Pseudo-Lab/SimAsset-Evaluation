"""영상 저장 (공통규약 v1, 8장 [제안])

- mp4, H.264, yuv420p, 640x480, 30 fps
- 프레임은 시뮬레이션 시간 기준 1/30 s 마다 찍습니다 (step 개수로 세지 않음)
- visual 영상(group 1)과 collision 영상(group 3) 두 벌
- 카메라: 바운딩박스 대각선 x 상수 거리의 측면 카메라.
  tilt_deg 를 주면 카메라를 같은 각도로 굴려서(roll) 중력이 화면 아래쪽을 향하게 합니다.
  빗면 검사는 바닥 대신 중력을 기울이므로, 이렇게 해야 화면에 빗면으로 보입니다.

화면 없는 Linux 서버: MUJOCO_GL=egl (GPU 있을 때) 또는 MUJOCO_GL=osmesa (CPU)
"""
from __future__ import annotations

from pathlib import Path

import imageio.v2 as imageio
import mujoco
import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # 오버레이 없이도 동작
    Image = None

from .load_asset import COLLISION_GROUP, VISUAL_GROUP


def _cam_quat(forward, up):
    z = -forward / np.linalg.norm(forward)
    x = np.cross(up, z); x /= np.linalg.norm(x)
    y = np.cross(z, x)
    mat = np.column_stack([x, y, z]).reshape(-1)
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, mat)
    return q


class ClipRecorder:
    def __init__(self, model, cfg: dict, out_path: str | Path, kind: str = "visual",
                 overlay: bool = False):
        v = cfg["video"]
        self.m, self.kind, self.overlay = model, kind, overlay
        self.fps = v["fps"]
        self.dt_frame = 1.0 / self.fps
        self.next_t = 0.0
        self.elev = np.radians(v.get("cam_elevation_deg", 18))
        self.renderer = mujoco.Renderer(model, v["height"], v["width"])
        self.cam_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, "side")
        self.opt = mujoco.MjvOption()
        self.opt.geomgroup[:] = 0
        self.opt.geomgroup[0] = 1                                   # 바닥
        self.opt.geomgroup[VISUAL_GROUP if kind == "visual" else COLLISION_GROUP] = 1
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        self.writer = imageio.get_writer(
            str(out_path), fps=self.fps, codec="libx264", pixelformat="yuv420p",
            macro_block_size=8, ffmpeg_params=["-preset", "veryfast", "-crf", "23"])
        self.font = None
        if overlay and Image is not None:
            try:
                self.font = ImageFont.load_default(size=16)
            except TypeError:
                self.font = ImageFont.load_default()

    def set_camera(self, data, target, dist, tilt_rad=0.0):
        """target 을 옆(-y 쪽)에서 내려다봅니다. tilt_rad 만큼 카메라를 굴립니다."""
        up = np.array([-np.sin(tilt_rad), 0.0, np.cos(tilt_rad)])     # 중력 반대 방향
        fwd = np.cos(self.elev) * np.array([0.0, 1.0, 0.0]) - np.sin(self.elev) * up
        self.m.cam_pos[self.cam_id] = np.asarray(target) - dist * fwd
        self.m.cam_quat[self.cam_id] = _cam_quat(fwd, up)
        mujoco.mj_camlight(self.m, data)

    def maybe_capture(self, data, text: str | None = None, **cam):
        """시뮬레이션 시각이 다음 프레임 시각을 지났으면 한 장 찍습니다."""
        if data.time + 1e-9 < self.next_t:
            return
        self.set_camera(data, **cam)
        self.renderer.update_scene(data, camera=self.cam_id, scene_option=self.opt)
        img = self.renderer.render()
        if self.overlay and text and self.font is not None:
            pil = Image.fromarray(img)
            dr = ImageDraw.Draw(pil)
            for k, line in enumerate(text.split("\n")):
                dr.text((10, 8 + 20 * k), line, fill=(20, 20, 20), font=self.font,
                        stroke_width=2, stroke_fill=(255, 255, 255))
            img = np.asarray(pil)
        self.writer.append_data(img)
        self.next_t += self.dt_frame

    def close(self):
        self.writer.close()
        self.renderer.close()
