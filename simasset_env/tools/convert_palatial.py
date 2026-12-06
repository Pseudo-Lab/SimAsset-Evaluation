"""Palatial MJCF 에셋 중 <inertial> 이 없는 것을 검사용 _sim 변형본으로 바꿉니다.

왜 필요한가
  Palatial 이 배포한 model.xml 중 일부에는 <inertial> 이 없습니다. 공통규약 4장은 파일의
  <inertial> 만 쓰므로 그대로 넣으면 status=missing_inertial 이 되고, body 가 아예 없는 파일은
  검사가 오류로 끝납니다 (이슈 #22 문제 2).
  이 스크립트는 convert_libero.py 와 같은 방식으로, 충돌 geom 만으로 MuJoCo 가 계산한 질량·관성을
  <inertial> 로 적은 변형본을 만듭니다.

질량을 정하는 방법 (--mass)
  json     (기본) 모양·무게중심·관성의 비율은 충돌 geom 으로 계산하고, 총질량은 같은 폴더의
           physics_*.json total_mass (Palatial 추정값) 에 맞춥니다. <inertial> 이 있는 Palatial
           원본도 이 추정 질량을 쓰므로 같은 기준이 됩니다. json 이 없으면 density 로 바꿉니다.
  density  밀도가 적혀 있지 않으면 MuJoCo 기본 밀도 1000 kg/m^3 로 계산한 값을 그대로 씁니다.

바꾸는 것
  - body 하나("object", free joint)로 맞춥니다.
      object 안에 위치·회전·관절 없는 body 가 있으면 그 geom 을 object 로 옮깁니다.
      worldbody 에 geom 만 있고 body 가 없으면 그 geom 들을 object 로 감쌉니다.
  - <inertial> 추가: 충돌 geom(contype 또는 conaffinity 가 0 이 아닌 geom)만으로 계산합니다.
    보이기 전용 geom(contype=conaffinity=0)은 질량에 넣지 않습니다.
  - compiler 의 boundmass / boundinertia 를 뺍니다 (있으면 질량이 약 1e-6 kg 로 바뀝니다).
바꾸지 않는 것
  - geom 형상·위치, friction, 메시, 텍스처. 원본 model.xml 은 그대로 두고 새 폴더에 만듭니다.

출력 (이슈 #6 규칙)
  <출력 폴더>/<asset_id>_sim/   원본 에셋 폴더 전체 복사 + model.xml 만 변형본으로 바꿈
  <출력 폴더>/<asset_id>_sim/provenance.json   원본 asset_id·해시, 바꾼 내용, 질량 계산 방법

실행
  python tools/convert_palatial.py <출력 폴더> <버킷 assets/{asset_id} 폴더> [...] [--mass json|density]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import mujoco
import numpy as np

DEFAULT_DENSITY = 1000.0
VIS_GROUP = 5            # 계산할 때만 보이기 전용 geom 을 이 그룹으로 옮겨 질량에서 뺍니다


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_visual(g: ET.Element) -> bool:
    return g.get("contype", "1") == "0" and g.get("conaffinity", "1") == "0"


def find_model_xml(asset_dir: Path) -> Path:
    hits = sorted(asset_dir.rglob("articulation/mjcf/model.xml"))
    if len(hits) != 1:
        raise FileNotFoundError(f"{asset_dir.name}: articulation/mjcf/model.xml 이 {len(hits)}개")
    return hits[0]


def read_json_mass(asset_dir: Path) -> tuple[float | None, str | None]:
    hits = sorted(asset_dir.rglob("physics_*.json"))
    if not hits:
        return None, None
    data = json.loads(hits[0].read_text(encoding="utf-8"))
    mass = data.get("total_mass")
    if not mass:
        mass = sum(float(p.get("mass") or 0) for p in data.get("parts", [])) or None
    return (float(mass) if mass else None), hits[0].relative_to(asset_dir).as_posix()


def single_body(root: ET.Element) -> tuple[ET.Element, list[str]]:
    """worldbody 를 body 하나("object", free joint)로 맞춥니다. 바꾼 내용을 함께 돌려줍니다."""
    changes = []
    wb = root.find("worldbody")
    bodies = [c for c in wb if c.tag == "body"]
    loose = [c for c in wb if c.tag == "geom"]
    others = [c for c in wb if c.tag not in ("body", "geom")]
    if others:
        raise ValueError(f"worldbody 에 예상하지 못한 요소: {[c.tag for c in others]}")
    if bodies and loose:
        raise ValueError("worldbody 에 body 와 geom 이 함께 있음")
    if not bodies:
        if not loose:
            raise ValueError("worldbody 가 비어 있음")
        obj = ET.Element("body", {"name": "object"})
        ET.SubElement(obj, "freejoint")
        for g in loose:
            wb.remove(g)
            obj.append(g)
        wb.append(obj)
        changes.append(f"worldbody 에 있던 geom {len(loose)}개를 body 'object'(free joint)로 감쌈")
        return obj, changes
    if len(bodies) != 1:
        raise ValueError(f"worldbody 의 body 가 {len(bodies)}개")
    obj = bodies[0]
    if obj.get("pos") or obj.get("quat") or obj.get("euler") or obj.get("axisangle"):
        raise ValueError("최상위 body 에 위치/회전이 있음")
    if obj.find("freejoint") is None and obj.find("joint") is None:
        obj.insert(0, ET.Element("freejoint"))
        changes.append("최상위 body 에 free joint 추가")
    for child in [c for c in obj if c.tag == "body"]:
        if any(child.get(k) for k in ("pos", "quat", "euler", "axisangle", "xyaxes", "zaxis")):
            raise ValueError(f"안쪽 body '{child.get('name')}' 에 위치/회전이 있음")
        if any(c.tag in ("body", "joint", "freejoint", "inertial", "site") for c in child):
            raise ValueError(f"안쪽 body '{child.get('name')}' 에 body/joint/inertial/site 가 있음")
        geoms = [c for c in child if c.tag == "geom"]
        for g in geoms:
            child.remove(g)
            obj.append(g)
        obj.remove(child)
        changes.append(f"안쪽 body '{child.get('name')}'(고정, 위치·회전 없음)의 geom {len(geoms)}개를 object 로 옮김")
    if obj.find("inertial") is not None:
        raise ValueError("이미 <inertial> 이 있음 (변환 대상 아님)")
    if obj.get("name") != "object":
        changes.append(f"최상위 body 이름 '{obj.get('name')}' -> 'object'")
        obj.set("name", "object")
    return obj, changes


def collision_inertia(xml_text: str, base_dir: Path) -> dict:
    """충돌 geom 만으로, 파일 밀도(없으면 1000 kg/m^3)로 계산한 질량·관성."""
    with tempfile.NamedTemporaryFile("w", suffix=".xml", dir=base_dir, delete=False,
                                     encoding="utf-8") as f:
        f.write(xml_text)
        tmp = Path(f.name)
    try:
        spec = mujoco.MjSpec.from_file(str(tmp))
    finally:
        tmp.unlink()
    spec.compiler.inertiafromgeom = mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_TRUE
    spec.compiler.inertiagrouprange = [0, VIS_GROUP - 1]
    for g in spec.geoms:
        if g.contype == 0 and g.conaffinity == 0:
            g.group = VIS_GROUP
        elif g.group >= VIS_GROUP:
            raise ValueError(f"충돌 geom 의 group 이 {g.group} (계산용 group {VIS_GROUP} 과 겹침)")
    m = spec.compile()
    bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "object")
    return dict(mass=float(m.body_mass[bid]), ipos=m.body_ipos[bid].copy(),
                iquat=m.body_iquat[bid].copy(), inertia=m.body_inertia[bid].copy())


def convert(asset_dir: Path, out_root: Path, mass_mode: str) -> dict:
    asset_dir = asset_dir.resolve()
    asset_id = asset_dir.name
    src_xml = find_model_xml(asset_dir)
    rel_xml = src_xml.relative_to(asset_dir)

    tree = ET.parse(src_xml)
    root = tree.getroot()
    obj, changes = single_body(root)
    comp = root.find("compiler")
    if comp is not None:
        dropped = [k for k in ("boundmass", "boundinertia") if k in comp.attrib]
        for k in dropped:
            del comp.attrib[k]
        if dropped:
            changes.append(f"compiler 의 {', '.join(dropped)} 제거")

    raw = collision_inertia(ET.tostring(root, encoding="unicode"), src_xml.parent)
    if raw["mass"] <= 0:
        raise ValueError("충돌 geom 으로 계산한 질량이 0")
    json_mass, json_path = read_json_mass(asset_dir)
    if mass_mode == "json" and json_mass:
        scale = json_mass / raw["mass"]
        mass_source = f"physics json total_mass ({json_path})"
    else:
        scale = 1.0
        mass_source = f"충돌 geom 부피 x 밀도 (파일 밀도, 없으면 {DEFAULT_DENSITY:g} kg/m^3)"
    mass, inertia = raw["mass"] * scale, raw["inertia"] * scale

    inertial = ET.Element("inertial", {
        "pos": " ".join(f"{x:.8g}" for x in raw["ipos"]),
        "quat": " ".join(f"{x:.8g}" for x in raw["iquat"]),
        "mass": f"{mass:.8g}",
        "diaginertia": " ".join(f"{x:.8g}" for x in inertia)})
    joint_idx = [i for i, c in enumerate(obj) if c.tag in ("freejoint", "joint")]
    obj.insert(joint_idx[-1] + 1 if joint_idx else 0, inertial)
    changes.append("<inertial> 추가: 충돌 geom 만으로 MuJoCo 계산 (보이기 전용 geom 제외)"
                   + (f", 총질량을 json 추정값 {json_mass:g} kg 에 맞춤" if scale != 1.0 else ""))
    root.insert(0, ET.Comment(
        f" _sim variant of {asset_id}: <inertial> = MuJoCo-computed from collision geoms only; "
        f"mass source: {mass_source}. See provenance.json. "))

    dst = out_root / f"{asset_id}_sim"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(asset_dir, dst)
    out_xml = dst / rel_xml
    ET.indent(tree, space="  ")
    tree.write(out_xml, encoding="utf-8", xml_declaration=True)

    # 확인: 변형본을 <inertial> 그대로(inertiafromgeom=false) 불러와 질량이 같은지
    spec = mujoco.MjSpec.from_file(str(out_xml))
    spec.compiler.inertiafromgeom = mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_FALSE
    m2 = spec.compile()
    check = float(m2.body_mass[mujoco.mj_name2id(m2, mujoco.mjtObj.mjOBJ_BODY, "object")])
    if not np.isclose(check, mass, rtol=1e-6):
        raise ValueError(f"다시 불러온 질량 {check} != {mass}")

    prov = {
        "asset_id": f"{asset_id}_sim",
        "source_asset_id": asset_id,
        "source_mjcf": rel_xml.as_posix(),
        "source_sha256": sha256_of(src_xml),
        "mjcf": rel_xml.as_posix(),
        "sha256": sha256_of(out_xml),
        "tool": "simasset_env/tools/convert_palatial.py",
        "mujoco": mujoco.__version__,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mass_mode": mass_mode if scale != 1.0 or mass_mode == "density" else "density (json 없음)",
        "mass_source": mass_source,
        "mass_kg": mass,
        "mass_at_density_kg": raw["mass"],
        "json_total_mass_kg": json_mass,
        "effective_density_kg_m3": DEFAULT_DENSITY * scale,
        "com_m": [float(x) for x in raw["ipos"]],
        "diaginertia": [float(x) for x in inertia],
        "changes": changes,
        "unchanged": "geom 형상·위치, friction, 메시, 텍스처. 같은 폴더의 URDF·GLB·physics json 은 원본 그대로",
    }
    (dst / "provenance.json").write_text(json.dumps(prov, ensure_ascii=False, indent=1), encoding="utf-8")
    return prov


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("assets", nargs="+", help="버킷 assets/{asset_id} 폴더")
    ap.add_argument("--mass", choices=["json", "density"], default="json")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report, failed = [], []
    for a in args.assets:
        try:
            p = convert(Path(a), out, args.mass)
        except Exception as e:  # noqa: BLE001 - 나머지는 계속 변환
            failed.append((Path(a).name, f"{type(e).__name__}: {e}"))
            continue
        report.append(p)
        print(f"{p['asset_id']:60s} {p['mass_kg']*1000:10.2f} g  (밀도 기준 {p['mass_at_density_kg']*1000:10.2f} g)")
    (out / "conversion_report_palatial.json").write_text(
        json.dumps({"converted": report, "failed": failed}, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, err in failed:
        print(f"  실패: {name} ({err})", file=sys.stderr)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
