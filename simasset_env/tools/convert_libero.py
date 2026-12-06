"""LIBERO 물체 XML 을 검사용 에셋 파일로 바꿉니다.

왜 필요한가
  LIBERO 원본 XML 에는 <inertial> 이 없습니다. 밀도(density)만 적혀 있고, LIBERO 로더가 불러올 때
  MuJoCo 가 충돌 geom(group 0)으로 질량과 관성을 계산합니다. 공통규약 4장은 파일의 <inertial> 만
  쓰므로, 원본을 그대로 넣으면 status=missing_inertial 이 됩니다.
  이 스크립트는 로더와 같은 방식(충돌 geom 만, 원본 밀도)으로 계산한 질량·관성을 <inertial> 로 적은
  변형본을 만듭니다. 팀 엑셀의 "Loader-computed" 질량과 같은지 함께 확인합니다.

바꾸는 것
  - 바깥 body + 안쪽 body "object" 두 단 구조를 body 하나("asset")로 합칩니다.
    (안쪽 body 는 관절 없이 고정이라 하나의 강체입니다. object 의 pos 는 geom 위치에 더합니다)
  - <inertial> 추가: 충돌 geom 만으로 계산 (MuJoCo inertiagrouprange 0~0)
  - site(로봇 작업용 표시점)는 뺍니다
바꾸지 않는 것
  - geom 형상, friction, 메시, 텍스처. solref/solimp 는 그대로 두지만 검사 때 공통값으로 덮어씁니다

실행
  python tools/convert_libero.py <LIBERO 저장소 assets 폴더> <출력 폴더> akita_black_bowl moka_pot ...
  python tools/convert_libero.py <버킷 assets 폴더> <출력 폴더> libero_akita_black_bowl ...
    버킷 구조(assets/libero_{name}/{name}.xml)는 이슈 #6 규칙대로 <출력 폴더>/libero_{name}_sim/ 에
    {name}_sim.xml 과 provenance.json(원본 asset_id·해시, 바꾼 내용)을 만듭니다.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import mujoco
import numpy as np


BUCKET_PREFIX = "libero_"


def find_xml(assets_root: Path, name: str) -> Path:
    if name.startswith(BUCKET_PREFIX):                     # 버킷 assets/libero_{name}/{name}.xml
        short = name[len(BUCKET_PREFIX):]
        p = assets_root / name / f"{short}.xml"
        if p.is_file():
            return p
        raise FileNotFoundError(f"{name}/{short}.xml 을 찾을 수 없습니다 ({assets_root})")
    hits = [p for p in assets_root.rglob(f"{name}.xml") if p.parent.name == name]
    if not hits:
        raise FileNotFoundError(f"{name}.xml 을 찾을 수 없습니다 ({assets_root})")
    return hits[0]


def loader_inertia(xml_path: Path):
    spec = mujoco.MjSpec.from_file(str(xml_path))
    spec.compiler.inertiagrouprange = [0, 0]          # LIBERO 로더처럼 충돌 geom(group 0)만
    m = spec.compile()
    bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "object")
    total = float(m.body_mass[1:].sum())
    return dict(mass=float(m.body_mass[bid]), total=total, ipos=m.body_ipos[bid].copy(),
                iquat=m.body_iquat[bid].copy(), inertia=m.body_inertia[bid].copy())


def convert(src_xml: Path, out_dir: Path) -> dict:
    name = src_xml.stem
    bucket = src_xml.parent.name == BUCKET_PREFIX + name   # 버킷 구조면 asset_id 규칙을 따름
    dst = out_dir / (f"{BUCKET_PREFIX}{name}_sim" if bucket else name)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src_xml.parent, dst)                 # 메시, 텍스처를 같은 상대 경로로
    tree = ET.parse(src_xml)
    root = tree.getroot()
    wb = root.find("worldbody")
    outer = wb.find("body")
    obj = outer.find("body[@name='object']")
    if obj is None or obj.get("quat") or obj.get("euler") or obj.get("axisangle"):
        raise ValueError(f"{name}: 예상과 다른 body 구조")
    off = np.array([float(x) for x in obj.get("pos", "0 0 0").split()])
    if outer.get("pos") or outer.get("quat"):
        raise ValueError(f"{name}: 바깥 body 에 위치/회전이 있음")

    inn = loader_inertia(src_xml)
    new_body = ET.Element("body", {"name": "asset"})
    q, I = inn["iquat"], inn["inertia"]
    p = inn["ipos"] + off
    ET.SubElement(new_body, "inertial", {
        "pos": " ".join(f"{x:.8g}" for x in p), "quat": " ".join(f"{x:.8g}" for x in q),
        "mass": f"{inn['mass']:.8g}", "diaginertia": " ".join(f"{x:.8g}" for x in I)})
    for g in obj.findall("geom"):
        gp = np.array([float(x) for x in g.get("pos", "0 0 0").split()]) + off
        g.set("pos", " ".join(f"{x:.6g}" for x in gp))
        new_body.append(g)
    wb.remove(outer)
    wb.append(new_body)
    root.set("model", name)
    root.insert(0, ET.Comment(
        f" converted from LIBERO {src_xml.name}: <inertial> added = MuJoCo-computed from collision geoms "
        f"(group 0) with source density, as the LIBERO loader does. object body pos folded into geoms. "))
    out_xml = dst / f"{name}_sim.xml"
    tree.write(out_xml, encoding="utf-8")
    # 확인: 변형본이 그대로 불러와지고 같은 질량인지
    m2 = mujoco.MjModel.from_xml_path(str(out_xml))
    info = dict(name=name, out=str(out_xml), mass_kg=inn["mass"], mass_check_kg=float(m2.body_mass[1]),
                com_m=p.tolist(), inertia=I.tolist(), file_friction=obj.find("geom").get("friction"),
                file_solref=obj.find("geom").get("solref"), file_density=obj.find("geom").get("density"))
    if bucket:
        (dst / f"{name}.xml").unlink()                    # 원본은 버킷 원본 폴더에 있으므로 _sim 폴더에는 변형본만
        prov = {
            "asset_id": dst.name,
            "source_asset_id": src_xml.parent.name,
            "source_mjcf": src_xml.name,
            "source_sha256": hashlib.sha256(src_xml.read_bytes()).hexdigest(),
            "mjcf": out_xml.name,
            "sha256": hashlib.sha256(out_xml.read_bytes()).hexdigest(),
            "tool": "simasset_env/tools/convert_libero.py",
            "mujoco": mujoco.__version__,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mass_source": "충돌 geom(group 0) 부피 x 원본 밀도 (LIBERO 로더와 같은 계산)",
            "mass_kg": inn["mass"],
            "com_m": p.tolist(),
            "diaginertia": I.tolist(),
            "changes": ["바깥 body + 안쪽 body 'object' 를 body 하나('asset')로 합침 (object 의 pos 는 geom 위치에 더함)",
                        "<inertial> 추가: 충돌 geom(group 0)만으로 원본 밀도로 MuJoCo 계산",
                        "site(로봇 작업용 표시점) 제거"],
            "unchanged": "geom 형상, friction, solref/solimp, 메시, 텍스처",
        }
        (dst / "provenance.json").write_text(json.dumps(prov, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


def main():
    assets_root, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    report = [convert(find_xml(assets_root, n), out_dir) for n in sys.argv[3:]]
    (out_dir / "conversion_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for r in report:
        print(f"{r['name']:20s} mass {r['mass_kg']*1000:8.3f} g (reload {r['mass_check_kg']*1000:8.3f} g) -> {r['out']}")


if __name__ == "__main__":
    main()
