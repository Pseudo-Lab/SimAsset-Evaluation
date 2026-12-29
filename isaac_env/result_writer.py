"""Isaac Sim 결과 저장: summary.csv / timeseries.csv / timeseries_{test}.csv / meta.json

초안 v0.1, 2026-12-18, 작성: 홍주영
기준: MuJoCo simasset_env/common/writer.py (공통규약 v4 7장). 출력 형식과 열 이름은 MuJoCo 와 같습니다.

MuJoCo writer.py 와 다른 점
  1. mujoco 를 import 하지 않습니다. Isaac 컨테이너(python.sh)에는 mujoco 가 없습니다.
  2. 도장(common_version, common_hash)을 conditions.yaml 에서 만듭니다.
     common_version = conditions.yaml 의 version, common_hash = engine + common + surface_material 의 지문 8자리
  3. meta.json 에 engine, engine_version, engine_image, variant, repeat 를 넣습니다. [제안, 건동님·세욱님 확인 중]
  4. 결과는 묶음 폴더(batch) 아래에 저장합니다. 예: results/isaac_sim-6.2.0-native-r1-20261222/incline/...
  5. run_id 에 엔진·변형·반복을 넣어 MuJoCo run_id 와 겹치지 않게 합니다.

필요한 것: Python 3.10 이상, PyYAML (Isaac 컨테이너에 기본 포함인지 확인 필요. 없으면 conditions.json 으로 바꿔 쓸 수 있음)

쓰는 예 (검사 코드 안에서)
    from result_writer import Writer
    w = Writer("conditions.yaml", variant="native", repeat=1)
    out = w.run_dir("incline", asset_id, "yaw90", seed)
    base = w.base(asset_id, asset_sha256, "incline", "yaw90", seed)
    w.write_timeseries(out / "timeseries.csv", TS_COLS, rows)
    w.write_timeseries(out / "timeseries_incline.csv", ["t", *EXTRA_COLS["incline"]], extra_rows)
    w.write_summary(out / "summary.csv", base, "ok", [("mu_k_eff", 0.301, ""), ...])
    w.write_meta(out / "meta.json", base, extra={"yaw_deg": 90.0, "physx": {...}})
"""
from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from pathlib import Path

try:
    import yaml
except ImportError:                     # Isaac 컨테이너에 PyYAML 이 없을 수 있음
    yaml = None

# ---------------------------------------------------------------- MuJoCo 와 같은 상수 (바꾸지 마세요)

# 공통규약 v4 7장 [결정] 2026-11-23: 도장 열 2개 포함 13열
SUMMARY_COLS = ["run_id", "common_version", "common_hash", "asset_id", "asset_sha256", "test",
                "material", "condition", "seed", "status", "metric", "value", "unit"]

# 공통규약 v4 7장 [결정] 2026-11-17
STATUSES = ("ok", "unsettled", "diverged", "missing_inertial", "not_applicable", "error")

# timeseries.csv 공통 16열 (MuJoCo common/metrics.py 와 같음)
TS_COLS = ["t", "x", "y", "z", "qw", "qx", "qy", "qz",
           "vx", "vy", "vz", "wx", "wy", "wz", "ncon", "max_pen"]
TS_UNITS = {"t": "s", "x": "mm", "y": "mm", "z": "mm", "q*": "unit quaternion (world)",
            "v*": "mm/s (center of mass, world)", "w*": "deg/s (world)",
            "ncon": "count (asset contacts)", "max_pen": "mm (max penetration depth)"}

# timeseries_{test}.csv 검사 고유 열 (첫 열 t 는 따로 붙임). MuJoCo tests/*.py 의 EXTRA_COLS 와 같음
EXTRA_COLS = {
    "settle": ["speed_mm_s", "ang_speed_deg_s", "tilt_deg", "on_floor"],
    "drop": ["speed_mm_s", "tilt_deg", "on_floor", "height_mm"],
    "incline": ["s_along_mm", "h_normal_mm", "tilt_deg", "v_contact_mm_s", "on_ramp", "on_floor"],
    "spin": ["axis_dev_deg", "omega_deg_s", "energy_rel_pct", "angmom_rel_pct"],
}

# common_hash 에 넣는 conditions.yaml 부분
_HASH_KEYS = ("engine", "common", "surface_material")


# ---------------------------------------------------------------- 조건 파일

def load_conditions(path) -> dict:
    """conditions.yaml 을 읽습니다. PyYAML 이 없는 환경(Isaac 컨테이너일 수 있음)에서는
    run.sh 가 만들어 둔 같은 이름의 .json 을 읽습니다."""
    path = Path(path)
    if yaml is not None:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    j = path.with_suffix(".json")
    if not j.is_file():
        raise RuntimeError("PyYAML 이 없고 conditions.json 도 없습니다. run.sh 로 실행해 주세요")
    return json.loads(j.read_text(encoding="utf-8"))


def stamp(cond: dict) -> dict:
    """common_version, common_hash. tests.<검사> 나 video, output 을 고쳐도 지문은 그대로입니다."""
    h = hashlib.sha256()
    part = {k: cond.get(k) for k in _HASH_KEYS}
    h.update(json.dumps(part, sort_keys=True, ensure_ascii=False).encode())
    h.update(str(cond["version"]).encode())
    return {"common_version": str(cond["version"]), "common_hash": h.hexdigest()[:8]}


# ---------------------------------------------------------------- 실행 환경

def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        return ""


def git_dirty():
    """커밋하지 않은 수정이 있으면 True. git 저장소 밖이면 None (컨테이너 안에서는 보통 None)."""
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"],
                                      stderr=subprocess.DEVNULL, text=True)
        return bool(out.strip())
    except Exception:
        return None


def _env_bool(name, default):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return v.lower() in ("1", "true", "yes")


def _fmt(x):
    """MuJoCo writer 와 같은 숫자 형식. nan/inf 는 빈칸 대신 'nan' 문자열로 남깁니다 (MuJoCo 와 같음)."""
    if isinstance(x, bool):
        return int(x)
    if isinstance(x, float):
        return f"{x:.6g}"
    return x


# ---------------------------------------------------------------- 저장기

class Writer:
    def __init__(self, conditions_path, variant: str | None = None, repeat: int | None = None,
                 date: str | None = None, root: str | None = None):
        self.cond_path = Path(conditions_path)
        self.cond = load_conditions(self.cond_path)
        c = self.cond
        self.variant = variant or c.get("default_variant", "native")
        if self.variant not in c.get("variants", {}):
            raise ValueError(f"conditions.yaml 의 variants 에 없는 이름: {self.variant}")
        self.repeat = int(repeat or c.get("default_repeat", 1))
        self.date = date or _dt.date.today().strftime("%Y%m%d")
        self.out_cfg = c["output"]
        self.material = self.out_cfg.get("material", "file")
        self.stamp = stamp(c)
        self.root = Path(root or self.out_cfg.get("root", "results"))

    # 폴더와 이름 ------------------------------------------------------------
    def batch_name(self) -> str:
        return self.out_cfg["batch_name"].format(engine_version=self.cond["engine"]["version"],
                                                 variant=self.variant, repeat=self.repeat,
                                                 date=self.date)

    def batch_dir(self) -> Path:
        return self.root / self.batch_name()

    def run_dir(self, test: str, asset_id: str, condition: str, seed: int, mkdir: bool = True) -> Path:
        self._check_condition(test, condition)
        rel = self.out_cfg["run_dir"].format(test=test, asset_id=asset_id, material=self.material,
                                             condition=condition, seed=seed)
        p = self.batch_dir() / rel
        if mkdir:
            p.mkdir(parents=True, exist_ok=True)
        return p

    def run_id(self, test: str, asset_id: str, condition: str, seed: int) -> str:
        return self.out_cfg["run_id"].format(test=test, asset_id=asset_id, material=self.material,
                                             condition=condition, seed=seed, variant=self.variant,
                                             repeat=self.repeat)

    def base(self, asset_id: str, asset_sha256: str, test: str, condition: str, seed: int) -> dict:
        return dict(run_id=self.run_id(test, asset_id, condition, seed), asset_id=asset_id,
                    asset_sha256=asset_sha256, test=test, material=self.material,
                    condition=condition, seed=seed)

    def _check_condition(self, test, condition):
        conds = self.cond["tests"].get(test, {}).get("conditions", {})
        if condition not in conds:
            raise ValueError(f"conditions.yaml 의 tests.{test}.conditions 에 없는 condition: {condition} "
                             f"(있는 것: {list(conds)})")

    # 파일 쓰기 --------------------------------------------------------------
    def write_summary(self, path, base: dict, status: str, metrics: list[tuple]):
        """metrics: [(metric, value, unit), ...]. 값 하나가 줄 하나 (세로 형식, 13열)."""
        if status not in STATUSES:
            raise ValueError(f"알 수 없는 status: {status}")
        if not metrics:
            metrics = [("none", "", "")]
        st = self.stamp
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(SUMMARY_COLS)
            for metric, value, unit in metrics:
                w.writerow([base["run_id"], st["common_version"], st["common_hash"],
                            base["asset_id"], base["asset_sha256"], base["test"],
                            base["material"], base["condition"], base["seed"], status,
                            metric, _fmt(value), unit])

    def write_timeseries(self, path, cols: list[str], rows: list[list]):
        """공통 16열이면 cols=TS_COLS, 검사 고유 열이면 cols=['t', *EXTRA_COLS[test]]."""
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(cols)
            for r in rows:
                if len(r) != len(cols):
                    raise ValueError(f"열 수가 다릅니다: 헤더 {len(cols)}개, 행 {len(r)}개")
                w.writerow([_fmt(x) for x in r])

    def env_meta(self) -> dict:
        e = self.cond["engine"]
        return {**self.stamp, "engine": e["name"], "engine_version": e["version"],
                "engine_image": e["image"], "variant": self.variant,
                "variant_overrides": self.cond["variants"][self.variant], "repeat": self.repeat,
                "batch": self.batch_name(),
                "python": f"{sys.version_info.major}.{sys.version_info.minor}",
                "os": f"{platform.system()} {platform.release()}",
                # 컨테이너 안에는 .git 이 없어서 run.sh 가 바깥에서 읽어 환경변수로 넘깁니다
                "git_commit": os.environ.get("HARNESS_COMMIT") or git_commit(),
                "git_dirty": _env_bool("HARNESS_DIRTY", git_dirty()),
                "conditions_sha256": hashlib.sha256(self.cond_path.read_bytes()).hexdigest()}

    def write_meta(self, path, base: dict, extra: dict | None = None):
        """meta.json. extra 에 검사별 값(yaw_deg, start_pose, physx 실제값 등)을 넣습니다."""
        c = self.cond
        meta = {"run_id": base["run_id"], "test": base["test"], "condition": base["condition"],
                "seed": base["seed"], **self.env_meta(),
                "physics_dt": c["common"]["physics_dt"],
                "gravity": c["tests"].get(base["test"], {}).get("gravity", c["common"]["gravity"]),
                "surface_material": c["surface_material"],
                "test_settings": c["tests"].get(base["test"], {}),
                "timeseries_units": TS_UNITS,
                "start_pose_source": c["common"].get("start_pose_source")}
        if extra:
            meta.update(extra)
        Path(path).write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str),
                              encoding="utf-8")


if __name__ == "__main__":
    # 동작 확인: python result_writer.py conditions.yaml  → 가짜 값으로 결과 폴더 하나를 만듭니다 (Isaac 불필요)
    cpath = sys.argv[1] if len(sys.argv) > 1 else "conditions.yaml"
    w = Writer(cpath, root="results_selftest", date="20261219")
    out = w.run_dir("incline", "sample_block", "yaw90", 0)
    b = w.base("sample_block", "0" * 64, "incline", "yaw90", 0)
    w.write_timeseries(out / "timeseries.csv", TS_COLS, [[0.0] + [0.0] * 15, [0.002] + [1.0] * 15])
    w.write_timeseries(out / "timeseries_incline.csv", ["t", *EXTRA_COLS["incline"]],
                       [[0.0, 0.0, 0.0, 0.0, math.nan, 1, 0]])
    w.write_summary(out / "summary.csv", b, "ok", [("mu_k_eff", 0.3012345, ""), ("motion_mode", "sliding", "")])
    w.write_meta(out / "meta.json", b, extra={"yaw_deg": 90.0})
    print(out)
    print(w.stamp)
