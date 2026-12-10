"""Palatial MuJoCo export(articulation/mjcf/model.xml)를 검사용 에셋 파일 하나로 바꿉니다.

왜 필요한가
  하네스(common/load_asset.py)는 worldbody 아래 body 하나를 에셋으로 보고, 모든 body 에 <inertial> 을
  요구합니다. Palatial export 는 구조가 여러 가지입니다.
    - body 하나 + freejoint (SimReady 일부)
    - geom 이 worldbody 에 바로 붙음 (SimReady 일부, 바닥에 고정된 구조)
    - 부품 body 여러 개. 받침 부품은 관절 없이 world 에 고정, 뚜껑·숟가락 같은 부품은 각자 freejoint
    - 빈 바깥 body + freejoint 아래 부품 body (Robotics 1K, <inertial> 없음)

바꾸는 것
  - 모든 부품을 export 에 들어 있던 상대 위치 그대로 body 하나("asset")로 합칩니다 (조립 상태 그대로 한 강체).
  - <inertial>
      * 모든 부품에 <inertial> 이 있으면(원본): 부품 질량·관성을 평행축 정리로 합친 값
      * 하나도 없으면(_sim): MuJoCo 가 충돌 geom 만으로 계산한 값 (밀도 1000 kg/m³ 기본값, 파일에 밀도 없음)
      * 하나도 없고 --mass json 이면(_sim_json): 위와 같이 계산한 뒤 질량과 관성을 같은 비율로 늘이거나 줄여
        총질량을 같은 폴더 physics_*.json 의 total_mass(Palatial 추정값)에 맞춥니다. 무게중심과 주축
        방향, 관성 비율은 그대로입니다. 속이 빈 물체가 꽉 찬 것으로 계산되어 수십 배 무거워지는 문제를
        피하려는 것입니다 (PR #20 리뷰, #25 와 같은 계산). <inertial> 이 있는 원본에는 쓰지 않습니다.
  - texture 는 빼고(PNG 는 풀지 않음) material 은 색만 남깁니다. 시각용이라 검사 수치에 영향 없음.
바꾸지 않는 것
  - geom 형상, 메시, 충돌 메시, friction. solref/solimp 는 검사 때 공통값으로 덮어씁니다.

실행
  python tools/convert_palatial.py <압축 푼 에셋 폴더> <asset_id> [--mass density|json]
  → <...>/articulation/mjcf/<asset_id>.xml, <asset_id>_sim.xml 또는 <asset_id>_sim_json.xml 과
    변환 기록(dict)을 돌려줍니다. --mass 기본값은 density 입니다.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco
import numpy as np


def _vec(s, n, default):
    return np.array([float(x) for x in s.split()]) if s else np.array(default, float)


def _quat_mul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
                     w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                     w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2])


def _rot(q):
    m = np.zeros(9)
    mujoco.mju_quat2Mat(m, np.asarray(q, float) / np.linalg.norm(q))
    return m.reshape(3, 3)


def _check_attrs(el):
    for k in ("euler", "axisangle", "xyaxes", "zaxis"):
        if el.get(k):
            raise ValueError(f"{el.tag} 에 {k} 회전이 있음 (지원 안 함)")


def _walk(el, pos, quat, out_geoms, out_parts):
    """body 트리를 따라 내려가며 world 기준 geom 자세와 부품 관성을 모읍니다."""
    for c in el:
        if c.tag == "geom":
            _check_attrs(c)
            gp = pos + _rot(quat) @ _vec(c.get("pos"), 3, [0, 0, 0])
            gq = _quat_mul(quat, _vec(c.get("quat"), 4, [1, 0, 0, 0]))
            out_geoms.append((c, gp, gq))
        elif c.tag == "body":
            _check_attrs(c)
            bp = pos + _rot(quat) @ _vec(c.get("pos"), 3, [0, 0, 0])
            bq = _quat_mul(quat, _vec(c.get("quat"), 4, [1, 0, 0, 0]))
            inn = c.find("inertial")
            out_parts.append(dict(name=c.get("name"), pos=bp, quat=bq, inertial=inn,
                                  free=c.find("freejoint") is not None or any(
                                      j.get("type") == "free" for j in c.findall("joint")),
                                  joints=[j.get("type", "hinge") for j in c.findall("joint")]))
            _walk(c, bp, bq, out_geoms, out_parts)


def _combine(parts):
    """부품 <inertial> 을 world 기준 하나로 합칩니다 (평행축 정리)."""
    M, mc, Is = 0.0, np.zeros(3), []
    for p in parts:
        inn = p["inertial"]
        m = float(inn.get("mass"))
        R_b = _rot(p["quat"])
        c = p["pos"] + R_b @ _vec(inn.get("pos"), 3, [0, 0, 0])
        if inn.get("fullinertia"):
            xx, yy, zz, xy, xz, yz = _vec(inn.get("fullinertia"), 6, None)
            I_loc = np.array([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
            R = R_b
        else:
            R = R_b @ _rot(_vec(inn.get("quat"), 4, [1, 0, 0, 0]))
            I_loc = np.diag(_vec(inn.get("diaginertia"), 3, None))
        Is.append((m, c, R @ I_loc @ R.T))
        M += m
        mc += m * c
    com = mc / M
    I = np.zeros((3, 3))
    for m, c, Iw in Is:
        d = c - com
        I += Iw + m * (np.dot(d, d) * np.eye(3) - np.outer(d, d))
    w, V = np.linalg.eigh(I)
    if np.linalg.det(V) < 0:
        V[:, 0] *= -1
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, V.flatten())
    return M, com, q, w


def read_json_mass(asset_dir: Path) -> float | None:
    pj = sorted(glob.glob(str(asset_dir / "**/physics_*.json"), recursive=True))
    if not pj:
        return None
    try:
        v = json.load(open(pj[0], encoding="utf-8")).get("total_mass")
    except Exception:
        return None
    return float(v) if v else None


def convert(asset_dir: str | Path, asset_id: str, mass: str = "density") -> dict:
    if mass not in ("density", "json"):
        raise ValueError(f"mass 는 density 또는 json 입니다: {mass}")
    asset_dir = Path(asset_dir)
    src = Path(glob.glob(str(asset_dir / "**/mjcf/model.xml"), recursive=True)[0])
    tree = ET.parse(src)
    root = tree.getroot()
    wb = root.find("worldbody")

    geoms, parts = [], []
    _walk(wb, np.zeros(3), np.array([1.0, 0, 0, 0]), geoms, parts)
    has_inn = [p["inertial"] is not None for p in parts]
    massive = [p for p in parts if p["inertial"] is not None]
    if parts and all(has_inn):
        kind = "original"
    elif not any(has_inn):
        kind = "sim"
    else:
        # 빈 바깥 body 만 <inertial> 이 없고 부품에는 있는 경우도 원본으로 봄 (geom 없는 body)
        empty_wo = [p for p in parts if p["inertial"] is None]
        kind = "original" if massive else "sim"
        if kind == "original":
            names = {p["name"] for p in empty_wo}
            for c in wb.iter("body"):
                if c.get("name") in names and c.findall("geom"):
                    kind = "mixed"
                    break
    if kind == "mixed":
        raise ValueError("일부 부품만 <inertial> 이 있음")

    n_free = sum(p["free"] for p in parts)
    n_fixed_top = sum(1 for c in wb.findall("body") if c.find("freejoint") is None
                      and not any(j.get("type") == "free" for j in c.findall("joint")))
    hinge = [j for p in parts for j in p["joints"] if j != "free"]
    if hinge:
        raise ValueError(f"관절(hinge/slide)이 있음: {hinge}")

    # 부품 사이 contact exclude 는 한 강체로 합치면 의미가 없으므로 뺍니다
    n_excl = 0
    for ct in list(root.findall("contact")):
        n_excl += len(ct.findall("exclude"))
        root.remove(ct)

    # texture 제거, material 은 색만
    asset_el = root.find("asset")
    for t in list(asset_el.findall("texture")):
        asset_el.remove(t)
    for m in asset_el.findall("material"):
        m.attrib.pop("texture", None)
        m.attrib.pop("texrepeat", None)

    # 새 body 하나에 모든 geom 을 world 자세로 옮김 (body 원점 = export 의 world 원점)
    body = ET.Element("body", {"name": "asset"})
    n_col = n_vis = 0
    for g, gp, gq in geoms:
        g = ET.fromstring(ET.tostring(g))
        g.set("pos", " ".join(f"{x:.8g}" for x in gp))
        g.set("quat", " ".join(f"{x:.8g}" for x in gq))
        is_vis = g.get("contype") == "0" and g.get("conaffinity") == "0"
        g.set("group", "1" if is_vis else "3")
        n_vis += is_vis
        n_col += not is_vis
        body.append(g)
    # 시각용 geom 이 하나도 없으면(형상 하나가 시각·충돌을 겸하는 export) 충돌 geom 을 복사해 시각용(group 1)으로
    # 붙입니다. 없으면 visual 영상(group 1)에 에셋이 안 보이고, 홈 검사의 구멍 찾기(visual geom 광선)도 비게 됩니다.
    # 복사본은 contype/conaffinity 0 이라 충돌하지 않고, 아래 <inertial> 을 파일에 적으므로 질량·관성도 바뀌지 않습니다.
    n_vis_copy = 0
    if n_vis == 0:
        for g in [c for c in body.findall("geom")]:
            v = ET.fromstring(ET.tostring(g))
            v.set("group", "1")
            v.set("contype", "0")
            v.set("conaffinity", "0")
            v.attrib.pop("name", None)
            body.append(v)
            n_vis_copy += 1
    for c in list(wb):
        wb.remove(c)
    wb.append(body)
    comp = root.find("compiler")
    if comp is None:
        comp = ET.SubElement(root, "compiler")
        root.remove(comp)
        root.insert(0, comp)

    rec = dict(asset_id=asset_id, src=str(src), kind=kind, n_parts=len(parts), n_free_parts=n_free,
               n_fixed_top=n_fixed_top, n_col_geoms=n_col, n_vis_geoms=n_vis,
               collision_from_visual_mesh=(n_vis == 0), visual_copies=n_vis_copy,
               removed_contact_excludes=n_excl)
    if kind == "original":
        M, com, q, w = _combine(massive)
        rec.update(mass_source="file <inertial> (부품 합산)")
    else:
        # 충돌 geom(group 3)만으로 MuJoCo 가 계산
        comp.set("inertiagrouprange", "3 3")
        tmp = src.parent / f"_{asset_id}_tmp.xml"
        tree.write(tmp, encoding="utf-8")
        try:
            m = mujoco.MjModel.from_xml_path(str(tmp))
        finally:
            tmp.unlink(missing_ok=True)
        bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "asset")
        M, com, q, w = (float(m.body_mass[bid]), m.body_ipos[bid].copy(),
                        m.body_iquat[bid].copy(), m.body_inertia[bid].copy())
        del comp.attrib["inertiagrouprange"]
        rec.update(mass_source="MuJoCo 계산 (충돌 geom, 밀도 1000 kg/m³)")
        if mass == "json":
            jm = read_json_mass(asset_dir)
            if jm is None:
                raise ValueError("--mass json: physics_*.json 의 total_mass 가 없음")
            scale = jm / M
            M, w = jm, w * scale
            rec.update(mass_source=f"MuJoCo 계산 (충돌 geom) 후 총질량을 physics json total_mass {jm:g} kg 에 맞춤",
                       density_mass_kg=float(M / scale), mass_scale=float(scale),
                       effective_density_kg_m3=float(1000.0 * scale))
    body.insert(0, ET.Element("inertial", {"pos": " ".join(f"{x:.8g}" for x in com),
                                           "quat": " ".join(f"{x:.8g}" for x in q),
                                           "mass": f"{M:.8g}",
                                           "diaginertia": " ".join(f"{max(x, 1e-12):.8g}" for x in w)}))
    root.insert(0, ET.Comment(
        f" converted for SimAsset harness from {src.name}: all parts merged into one rigid body 'asset' "
        f"at exported relative poses; inertial = {rec['mass_source']}; textures dropped. "))
    suffix = "" if kind == "original" else ("_sim_json" if mass == "json" else "_sim")
    out = src.parent / f"{asset_id}{suffix}.xml"
    tree.write(out, encoding="utf-8")
    m2 = mujoco.MjModel.from_xml_path(str(out))
    rec.update(out=str(out), mass_mode=mass if kind != "original" else "file", mass_kg=M, com_m=list(map(float, com)), inertia=list(map(float, w)),
               mass_check_kg=float(m2.body_mass[1]))
    pj = glob.glob(str(asset_dir / "**/physics_*.json"), recursive=True)
    if pj:
        try:
            rec["palatial_json_mass_kg"] = json.load(open(pj[0])).get("total_mass")
        except Exception:
            pass
    return rec


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Palatial MuJoCo export 를 검사용 에셋 파일 하나로 바꿉니다.")
    ap.add_argument("asset_dir")
    ap.add_argument("asset_id")
    ap.add_argument("--mass", choices=["density", "json"], default="density",
                    help="<inertial> 이 없는 에셋의 총질량: density(밀도 1000) 또는 json(physics json total_mass)")
    a = ap.parse_args()
    print(json.dumps(convert(a.asset_dir, a.asset_id, a.mass), ensure_ascii=False, indent=1))
