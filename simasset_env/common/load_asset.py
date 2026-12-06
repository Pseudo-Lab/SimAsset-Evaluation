"""에셋 불러오기 (공통규약 v1, 4장)

규칙
- 질량과 관성은 파일에 적힌 <inertial> 값을 그대로 씁니다 [결정].
  <inertial> 이 없는 body 가 하나라도 있으면 MissingInertialError 를 냅니다.
  (실행하지 않고 status=missing_inertial 로 기록)
- 충돌 geom 에는 priority=1 을 주어 바닥 값이 아니라 에셋 값이 적용되게 합니다 [제안].
- visual geom 은 group 1, collision geom 은 group 3 에 넣습니다 [제안].

에셋 파일 형식 (현재 가정)
- MJCF(.xml) 파일 하나. worldbody 아래 첫 번째 body 를 에셋으로 봅니다.
- contype=0, conaffinity=0 인 geom 은 visual, 나머지는 collision 으로 봅니다.
- 메시 파일 경로는 에셋 xml 위치 기준입니다.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import mujoco
import numpy as np

from .config import COMMON_DIR

VISUAL_GROUP = 1
COLLISION_GROUP = 3
ASSET_PREFIX = "a_"


class MissingInertialError(RuntimeError):
    pass


@dataclass
class AssetInfo:
    asset_id: str
    path: str
    sha256: str
    body_id: int = -1
    free_qpos: int = -1
    free_dof: int = -1
    col_geoms: list = field(default_factory=list)
    vis_geoms: list = field(default_factory=list)
    mu: list = field(default_factory=list)          # 충돌 geom 별 적용 미끄럼 마찰
    solref: list = field(default_factory=list)       # 적용된 값 (공통값)
    solimp: list = field(default_factory=list)
    friction: list = field(default_factory=list)     # 적용된 friction 3개 (geom 별)
    file_contact: list = field(default_factory=list) # 파일에 적혀 있던 원래 값 (기록용)
    mass: float = 0.0
    material: str = "file"
    material_is_assumption: bool = False

    @property
    def mu_applied(self) -> float | None:
        """충돌 geom 의 마찰이 모두 같으면 그 값, 다르면 None."""
        if not self.mu:
            return None
        return float(self.mu[0]) if np.ptp(self.mu) < 1e-9 else None


def sha256_of(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_bodies(body):
    yield body
    for child in body.bodies:
        yield from _iter_bodies(child)



SAMPLES_DIR = COMMON_DIR.parent / "assets" / "samples"


def asset_id_of(asset_path: str | Path) -> str:
    """결과에 붙일 asset_id 를 정합니다.

    버킷 구조 assets/{asset_id}/ 아래 에셋은 그 폴더 이름을 씁니다. Palatial 은 XML 이
    모두 model.xml 이라 파일 이름을 쓰면 결과가 겹칩니다(이슈 #22).
    단, 파일 이름이 폴더 이름으로 시작하면(변환 도구가 만든 {asset_id}.xml, {asset_id}_sim.xml)
    파일 이름을 씁니다. 그래야 원본 폴더 안의 _sim 변형본이 원본과 다른 이름이 됩니다.
    하네스 샘플(assets/samples/*.xml)과 그 밖의 파일은 지금처럼 XML 파일 이름을 씁니다.
    """
    p = Path(asset_path).resolve()
    if p.parent == SAMPLES_DIR.resolve():
        return p.stem
    for d in p.parents:
        if d.parent.name == "assets":
            return p.stem if p.stem.startswith(d.name) else d.name
    return p.stem


def build_model(asset_path: str | Path, cfg: dict, material: str = "file",
                materials: dict | None = None,
                scene_path: str | Path | None = None, scene_hook=None):
    """공통 scene.xml 에 에셋을 붙여 MjModel 을 만듭니다.

    scene_hook: 컴파일 전에 scene spec 을 받아 검사 전용 고정물(예: 빗면)을 추가하는 함수.
    Returns (model, AssetInfo, scene_xml_sha256)
    """
    asset_path = Path(asset_path).resolve()
    scene_path = Path(scene_path or COMMON_DIR / "scene.xml")
    info = AssetInfo(asset_id=asset_id_of(asset_path), path=str(asset_path),
                     sha256=sha256_of(asset_path), material=material)

    scene = mujoco.MjSpec.from_file(str(scene_path))
    scene.option.timestep = float(cfg["timestep"])
    scene.option.integrator = getattr(mujoco.mjtIntegrator, "mjINT_" + cfg["integrator"].upper())
    scene.option.cone = getattr(mujoco.mjtCone, "mjCONE_" + cfg["cone"].upper())
    scene.option.gravity = list(cfg["gravity"])

    child = mujoco.MjSpec.from_file(str(asset_path))
    child.compiler.inertiafromgeom = mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_FALSE
    # 메시 경로를 에셋 파일 기준 절대경로로 고정 (붙인 뒤에도 찾을 수 있게)
    child.meshdir = str((asset_path.parent / (child.meshdir or "")).resolve())
    child.texturedir = str((asset_path.parent / (child.texturedir or "")).resolve())

    top = child.worldbody.bodies
    if not top:
        raise ValueError(f"{asset_path.name}: worldbody 아래 body 가 없습니다")
    root = top[0]
    if not root.name:
        root.name = "asset"

    missing = [b.name or "(이름 없음)" for b in _iter_bodies(root) if not b.explicitinertial]
    if missing:
        raise MissingInertialError(f"<inertial> 없는 body: {missing}")

    if not root.joints:
        root.add_freejoint()

    contact = cfg["contact"]
    mat = None
    if material != "file":
        if not materials or material not in materials:
            raise KeyError(f"materials.yaml 에 '{material}' 이 없습니다")
        mat = materials[material]
        info.material_is_assumption = bool(mat.get("is_assumption", True))

    for b in _iter_bodies(root):
        for g in b.geoms:
            is_visual = (g.contype == 0 and g.conaffinity == 0)
            if is_visual:
                g.group = VISUAL_GROUP
            else:
                g.group = COLLISION_GROUP
                g.priority = 1                      # 에셋 우선 [결정]
                info.file_contact.append({"friction": [float(x) for x in g.friction],
                                          "solref": [float(x) for x in g.solref],
                                          "solimp": [float(x) for x in g.solimp]})
                if mat is not None:
                    g.friction = list(mat["friction"])
                # solref, solimp 는 파일 값이 아니라 공통값을 씁니다 [결정]
                g.solref = list(contact["solref"])
                g.solimp = list(contact["solimp"])
    for g in scene.worldbody.geoms:                 # 바닥도 같은 값 (기록용)
        if g.name == "floor":
            g.solref = list(contact["solref"])
            g.solimp = list(contact["solimp"])

    root_name = root.name
    frame = scene.worldbody.add_frame()
    frame.attach_body(root, ASSET_PREFIX, "")
    if scene_hook is not None:
        scene_hook(scene)
    model = scene.compile()

    info.body_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, ASSET_PREFIX + root_name)
    jid = model.body_jntadr[info.body_id]
    if model.jnt_type[jid] != mujoco.mjtJoint.mjJNT_FREE:
        raise ValueError("에셋 최상위 body 에 free joint 가 필요합니다")
    info.free_qpos = int(model.jnt_qposadr[jid])
    info.free_dof = int(model.jnt_dofadr[jid])

    asset_bodies = {i for i in range(model.nbody) if model.body_rootid[i] == info.body_id}
    for gid in range(model.ngeom):
        if model.geom_bodyid[gid] not in asset_bodies:
            continue
        if model.geom_group[gid] == COLLISION_GROUP:
            info.col_geoms.append(gid)
            info.mu.append(float(model.geom_friction[gid, 0]))
            info.solref.append([float(x) for x in model.geom_solref[gid]])
            info.solimp.append([float(x) for x in model.geom_solimp[gid]])
            info.friction.append([float(x) for x in model.geom_friction[gid]])
        else:
            info.vis_geoms.append(gid)
    if not info.col_geoms:
        raise ValueError("충돌 geom 이 없습니다")
    info.mass = float(sum(model.body_mass[b] for b in asset_bodies))

    scene_sha = sha256_of(scene_path)
    return model, info, scene_sha


# ---------------------------------------------------------------- 배치 도우미

def collision_points_world(model, data, info: AssetInfo, lowest_dir=None) -> np.ndarray:
    """충돌 geom 의 꼭짓점(메시) 또는 AABB 모서리(기본 도형)를 world 좌표로 돌려줍니다.

    lowest_dir 를 주면 구(sphere)는 그 방향의 최저점(center - r*dir)도 넣습니다.
    """
    pts = []
    for gid in info.col_geoms:
        R = data.geom_xmat[gid].reshape(3, 3)
        p = data.geom_xpos[gid]
        gtype = model.geom_type[gid]
        if gtype == mujoco.mjtGeom.mjGEOM_MESH:
            mid = model.geom_dataid[gid]
            a, n = model.mesh_vertadr[mid], model.mesh_vertnum[mid]
            local = model.mesh_vert[a:a + n]
        elif gtype == mujoco.mjtGeom.mjGEOM_SPHERE:
            r = model.geom_size[gid, 0]
            # 구는 어느 방향으로 돌려도 최저점이 중심-r 이므로 축 방향 6점이면 충분
            local = np.array([[r, 0, 0], [-r, 0, 0], [0, r, 0], [0, -r, 0], [0, 0, r], [0, 0, -r]])
            pts.append(p + local)  # 회전 무관
            if lowest_dir is not None:
                pts.append((p - r * np.asarray(lowest_dir))[None, :])
            continue
        else:
            c, h = model.geom_aabb[gid, :3], model.geom_aabb[gid, 3:]
            signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
            local = c + signs * h
        pts.append(p + local @ R.T)
    return np.vstack(pts)


def bbox_diag(model, data, info: AssetInfo) -> float:
    pts = collision_points_world(model, data, info)
    return float(np.linalg.norm(pts.max(0) - pts.min(0)))


def place_asset(model, data, info: AssetInfo, quat, xy, height_m: float) -> None:
    """에셋 원점이 아니라 충돌 형상 최저점이 바닥에서 height_m 위에 오도록 놓습니다."""
    q = info.free_qpos
    data.qpos[q:q + 3] = [xy[0], xy[1], 0.0]
    data.qpos[q + 3:q + 7] = quat
    data.qvel[info.free_dof:info.free_dof + 6] = 0.0
    mujoco.mj_forward(model, data)
    zmin = collision_points_world(model, data, info)[:, 2].min()
    data.qpos[q + 2] += height_m - zmin
    mujoco.mj_forward(model, data)
