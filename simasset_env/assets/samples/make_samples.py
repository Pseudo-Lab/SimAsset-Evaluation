"""검증용 샘플 에셋을 만듭니다. 실제 에셋(ABO/GSO 등)이 아니라 정답을 아는 기본 도형입니다.

  block_mu03     10x6x2 cm 블록, μ 0.3                → 16.7° 에서 미끄러져야 함 (기준)
  block_mu05     같은 블록, μ 0.5                       → 26.6° 에서 미끄러져야 함
  block_badcom   block_mu05 와 같은데 <inertial pos> 가 블록 위 12 cm 로 잘못 적힘
                 → 파일 오류 예시. 미끄러지기 전에 넘어짐
  tall_box       3x3x12 cm, μ 0.8                       → 14° 에서 넘어져야 함 (정상 거동)
  sphere         반지름 3 cm                             → 바로 굴러야 함
  blob_mesh      불규칙 볼록 메시, μ 0.4                  → 메시 경로 동작 확인용
  sphere_offcom  반지름 3 cm 구, <inertial pos> 가 중심에서 1 cm 옆 → settle 에서 흔들려야 함
  block_rotinertia   block_mu03 과 같은 형상, 관성 주축을 z 축으로 30° 돌려 적음 → spin 에서 축이 벗어나야 함
  block_swapinertia  block_mu03 과 같은 형상, Ixx 와 Iyy 를 바꿔 적음 → spin 에서 긴 축 회전이 뒤집혀야 함
  no_inertial    <inertial> 없는 블록                     → status=missing_inertial 이어야 함

실행: python assets/samples/make_samples.py
"""
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
VIS = 'contype="0" conaffinity="0" rgba="0.80 0.62 0.42 1"'
COL = 'rgba="0.20 0.50 0.85 0.6"'


def box_inertia(m, hx, hy, hz):
    a, b, c = 2 * hx, 2 * hy, 2 * hz
    return m / 12 * (b * b + c * c), m / 12 * (a * a + c * c), m / 12 * (a * a + b * b)


def box_asset(name, half, mass, mu, com=(0, 0, 0), inertial=True, note=""):
    I = box_inertia(mass, *half)
    hs = " ".join(f"{h:g}" for h in half)
    inert = (f'<inertial pos="{com[0]:g} {com[1]:g} {com[2]:g}" mass="{mass:g}" '
             f'diaginertia="{I[0]:.6g} {I[1]:.6g} {I[2]:.6g}"/>') if inertial else ""
    return f"""<mujoco model="{name}">
  <!-- {note} -->
  <worldbody>
    <body name="asset">
      {inert}
      <geom name="visual" type="box" size="{hs}" {VIS}/>
      <geom name="collision" type="box" size="{hs}" friction="{mu:g} 0.005 0.0001" {COL}/>
    </body>
  </worldbody>
</mujoco>
"""


def sphere_asset(r, mass, mu):
    I = 0.4 * mass * r * r
    return f"""<mujoco model="sphere">
  <worldbody>
    <body name="asset">
      <inertial pos="0 0 0" mass="{mass:g}" diaginertia="{I:.6g} {I:.6g} {I:.6g}"/>
      <geom name="visual" type="sphere" size="{r:g}" {VIS}/>
      <geom name="collision" type="sphere" size="{r:g}" friction="{mu:g} 0.005 0.0001" {COL}/>
    </body>
  </worldbody>
</mujoco>
"""


def sphere_offcom_asset(r, mass, mu, off):
    """구, 선언된 질량 중심이 옆으로 off 만큼 어긋남 (settle 흔들림 예시, 규약 부록 B)"""
    I = 0.4 * mass * r * r
    return f"""<mujoco model="sphere_offcom">
  <!-- ERROR ON PURPOSE: declared COM is {off*100:g} cm off the sphere center -->
  <worldbody>
    <body name="asset">
      <inertial pos="{off:g} 0 0" mass="{mass:g}" diaginertia="{I:.6g} {I:.6g} {I:.6g}"/>
      <geom name="visual" type="sphere" size="{r:g}" {VIS}/>
      <geom name="collision" type="sphere" size="{r:g}" friction="{mu:g} 0.005 0.0001" {COL}/>
    </body>
  </worldbody>
</mujoco>
"""


def block_inertia_variant(name, half, mass, mu, kind, note):
    """블록 형상은 그대로 두고 <inertial> 만 잘못 적은 변형본 (spin 검사 예시)

    kind="rot30": 주축을 z 축으로 30° 돌려 적음 (fullinertia)
    kind="swap" : Ixx 와 Iyy 값을 바꿔 적음 (형상의 가장 긴 축이 선언상 가운데 축이 됨)
    """
    I = np.diag(box_inertia(mass, *half))
    if kind == "rot30":
        a = np.radians(30)
        R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        I = R @ I @ R.T
        inert = (f'<inertial pos="0 0 0" mass="{mass:g}" fullinertia="{I[0,0]:.6g} {I[1,1]:.6g} '
                 f'{I[2,2]:.6g} {I[0,1]:.6g} {I[0,2]:.6g} {I[1,2]:.6g}"/>')
    else:
        d = np.diag(I)
        inert = f'<inertial pos="0 0 0" mass="{mass:g}" diaginertia="{d[1]:.6g} {d[0]:.6g} {d[2]:.6g}"/>'
    hs = " ".join(f"{h:g}" for h in half)
    return f"""<mujoco model="{name}">
  <!-- ERROR ON PURPOSE: {note} -->
  <worldbody>
    <body name="asset">
      {inert}
      <geom name="visual" type="box" size="{hs}" {VIS}/>
      <geom name="collision" type="box" size="{hs}" friction="{mu:g} 0.005 0.0001" {COL}/>
    </body>
  </worldbody>
</mujoco>
"""


def blob_asset(mass, mu, seed=3):
    rng = np.random.default_rng(seed)
    pts = rng.normal(size=(60, 3)) * np.array([0.05, 0.035, 0.022])
    vert = " ".join(f"{v:.5f}" for v in pts.ravel())
    # 균질 밀도로 관성을 한 번 계산해서 파일에 <inertial> 로 적어 둡니다
    probe = f"""<mujoco><compiler inertiafromgeom="true"/><asset><mesh name="blob" vertex="{vert}"/></asset>
      <worldbody><body name="b"><freejoint/><geom type="mesh" mesh="blob"/></body></worldbody></mujoco>"""
    m = mujoco.MjModel.from_xml_string(probe)
    scale = mass / m.body_mass[1]
    ipos, iq, I = m.body_ipos[1], m.body_iquat[1], m.body_inertia[1] * scale
    return f"""<mujoco model="blob_mesh">
  <asset><mesh name="blob" vertex="{vert}"/></asset>
  <worldbody>
    <body name="asset">
      <inertial pos="{ipos[0]:.6g} {ipos[1]:.6g} {ipos[2]:.6g}" quat="{iq[0]:.6g} {iq[1]:.6g} {iq[2]:.6g} {iq[3]:.6g}"
                mass="{mass:g}" diaginertia="{I[0]:.6g} {I[1]:.6g} {I[2]:.6g}"/>
      <geom name="visual" type="mesh" mesh="blob" {VIS}/>
      <geom name="collision" type="mesh" mesh="blob" friction="{mu:g} 0.005 0.0001" {COL}/>
    </body>
  </worldbody>
</mujoco>
"""


def main():
    blk = (0.05, 0.03, 0.01)
    files = {
        "block_mu03": box_asset("block_mu03", blk, 0.15, 0.3, note="reference block"),
        "block_mu05": box_asset("block_mu05", blk, 0.15, 0.5),
        "block_badcom": box_asset("block_badcom", blk, 0.15, 0.5, com=(0, 0, 0.12),
                                  note="ERROR ON PURPOSE: declared COM is 12 cm above a 2 cm block"),
        "tall_box": box_asset("tall_box", (0.015, 0.015, 0.06), 0.1, 0.8),
        "sphere": sphere_asset(0.03, 0.1, 0.5),
        "blob_mesh": blob_asset(0.12, 0.4),
        "sphere_offcom": sphere_offcom_asset(0.03, 0.1, 0.5, 0.01),
        "block_rotinertia": block_inertia_variant("block_rotinertia", blk, 0.15, 0.3, "rot30",
                                                  "inertia principal axes rotated 30 deg about z"),
        "block_swapinertia": block_inertia_variant("block_swapinertia", blk, 0.15, 0.3, "swap",
                                                   "Ixx and Iyy swapped"),
        "no_inertial": box_asset("no_inertial", blk, 0.15, 0.5, inertial=False,
                                 note="no <inertial> on purpose"),
    }
    for name, xml in files.items():
        (HERE / f"{name}.xml").write_text(xml, encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()
