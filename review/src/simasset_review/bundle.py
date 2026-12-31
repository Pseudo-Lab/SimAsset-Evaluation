"""Read versioned shared outputs without altering units, IDs or source files."""
from __future__ import annotations

from bisect import bisect_left
import csv
import hashlib
import json
import math
import mimetypes
import re
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID, uuid5

from .artifacts import video_timing

NAMESPACE = UUID('10b114b1-2aa4-4bcf-bd6e-424c54878f69')
PROFILE = 'incline-env-v3-adapter-1'
PROBE_PROFILE = 'probe-env-v3-adapter-1'
STATUSES = {'ok': 'completed', 'unsettled': 'completed', 'diverged': 'completed',
            'missing_inertial': 'error', 'missing_inertia': 'error', 'error': 'error',
            'not_applicable': 'skipped'}
FIELDS = ['run_id', 'asset_id', 'asset_sha256', 'test', 'material', 'condition',
          'seed', 'status', 'metric', 'value', 'unit']
COMMON_STAMP_FIELDS = ('common_version', 'common_hash')
STAMPED_SUMMARY_FIELDS = [FIELDS[0], *COMMON_STAMP_FIELDS, *FIELDS[1:]]
TS_FIELDS = ['t', 'x', 'y', 'z', 'qw', 'qx', 'qy', 'qz', 'vx', 'vy', 'vz',
             'wx', 'wy', 'wz', 'ncon', 'max_pen']
TS_UNITS = {'t': 's', 'x': 'mm', 'y': 'mm', 'z': 'mm', 'q*': 'unit quaternion (world)',
            'v*': 'mm/s (center of mass, world)', 'w*': 'deg/s (world)',
            'ncon': 'count (asset contacts)', 'max_pen': 'mm (max penetration depth)'}
# Source output units are checked per metric, then numeric values are stored in SI.
METRICS = {
 'rest_settle_time_s': 's', 'mass_kg': 'kg', 'mu_applied': '', 'bbox_diag_mm': 'mm',
 'theta_slide_pred_deg': 'deg', 'theta_tip_pred_deg': 'deg', 'mode_pred': '',
 'energy_increase_pct': '%', 'motion_mode': '', 'slip_ratio': '', 'mode_match': 'bool',
 'left_ramp': 'bool', 'accel_m_s2': 'm/s2', 'accel_fit_r2': '', 'accel_pred_m_s2': 'm/s2',
 'accel_err_pct': '%', 'mu_k_eff': '', 'mu_k_err_pct': '%', 'max_lift_mm': 'mm',
 'ramp_fit_duration_s': 's', 'ramp_exit_speed_mm_s': 'mm/s', 'runout_mm': 'mm',
 'floor_motion_mode': '', 'floor_slip_ratio': '', 'floor_speed_after_landing_mm_s': 'mm/s',
 'landing_speed_loss_pct': '%', 'settle_time_s': 's', 'rest_pen': 'mm',
 'lateral_drift_mm': 'mm', 'lateral_drift_pct_diag': '%', 'max_tilt_on_ramp_deg': 'deg',
 'peak_pen': 'mm', 'runout_pct_diag': '%', 'max_lift_pct_diag': '%',
 'peak_pen_pct_diag': '%', 'rest_pen_pct_diag': '%', 'note': '', 'none': '',
}
TEXT_METRICS = {'mode_pred', 'motion_mode', 'floor_motion_mode', 'note'}
PROBE_METRICS = {
 'bbox_diag_mm': 'mm', 'mass_kg': 'kg', 'ball_radius': 'mm',
 'asset_presettle_time_s': 's', 'probe_pass': 'bool', 'probe_depth': 'mm',
 'probe_depth_ratio': '%', 'probe_floor_gap': 'mm', 'probe_max_depth': 'mm',
 'probe_center_offset': 'mm', 'ball_settle_time': 's', 'asset_moved': 'mm',
 'asset_tilt_end': 'deg', 'peak_pen': 'mm', 'note': '', 'none': '',
 **{name + '_pct_diag': '%' for name in (
     'probe_depth', 'probe_floor_gap', 'probe_max_depth', 'probe_center_offset',
     'asset_moved', 'peak_pen')},
}
PROBE_FIELDS = ['t', 'ball_x_mm', 'ball_y_mm', 'ball_z_mm', 'ball_local_x_mm',
                'ball_local_y_mm', 'ball_local_z_mm', 'depth_mm', 'inside_opening',
                'ball_speed_mm_s']
PROFILES = {'incline': (PROFILE, METRICS), 'probe': (PROBE_PROFILE, PROBE_METRICS)}

# Shared harness v4 (simasset_env v4.x, common rules v4 section 7). meta.json always carries
# git_dirty from v4 on, which separates it from the v3 incline output with the same test name.
V4_MARKER = 'git_dirty'
INCLINE_V4_PROFILE = 'incline-env-v4-adapter-1'
SETTLE_PROFILE = 'settle-env-v4-adapter-1'
DROP_PROFILE = 'drop-env-v4-adapter-1'
SPIN_PROFILE = 'spin-env-v4-adapter-1'
PICK_PROFILE = 'pick-env-v4-adapter-1'
PROBE_V4_PROFILE = 'probe-env-v4-adapter-1'
_V4_COMMON = {'mass_kg': 'kg', 'bbox_diag_mm': 'mm', 'energy_increase_pct': '%',
              'note': '', 'none': ''}
INCLINE_V4_METRICS = {
 **METRICS, 'yaw_deg': 'deg', 'travel_m': 'm', 'body_len_slope_mm': 'mm',
 'travel_body_lengths': '', 'travel_clamped': 'bool', 'runout_body_lengths': '',
}
SETTLE_METRICS = {
 **_V4_COMMON, 'jitter': 'mm/s', 'drift': 'mm/s', 'jitter_prev': 'mm/s', 'drift_prev': 'mm/s',
 'amplitude': 'mm', 'settle_class': '', 'settle_class_ko': '', 'settle_time_s': 's',
 'rest_pen': 'mm', 'horizontal_disp_mm': 'mm', 'tilt_final_deg': 'deg', 'peak_pen': 'mm',
 **{name + '_pct_diag': '%' for name in ('horizontal_disp', 'amplitude', 'peak_pen', 'rest_pen')},
}
DROP_METRICS = {
 **_V4_COMMON, 'drop_height_mm': 'mm', 'first_contact_s': 's', 'n_impacts': 'count',
 'bounce_height_mm': 'mm', 'tilt_final_deg': 'deg', 'toppled': 'bool', 'peak_pen': 'mm',
 'settle_time_s': 's', 'rest_pen': 'mm', 'slide_mm': 'mm',
 **{name + '_pct_diag': '%' for name in ('slide', 'peak_pen', 'rest_pen', 'bounce_height')},
}
SPIN_METRICS = {
 **_V4_COMMON, 'omega_rev_s': 'rev/s', 'axis_role': '', 'expected_stable': 'bool',
 'decl_vs_geom_axis_deg': 'deg', 'inertia_ratio': '', 'com_offset_mm': 'mm',
 'axis_dev_max_deg': 'deg', 'axis_dev_final_deg': 'deg', 't_dev_10deg_s': 's',
 'momentum_drift_pct': '%',
}
# simasset_env/tests/pick.py writes one result per gripper. Later phases may never run.
PICK_METRICS = {
 'mass_kg': 'kg', 'bbox_diag_mm': 'mm', 'note': '', 'gripper_max_open_mm': 'mm',
 'finger_length_mm': 'mm', 'grasp_width_mm': 'mm', 'grasp_axis_deg': 'deg',
 'grasp_height_mm': 'mm', 'com_height_mm': 'mm', 'asset_top_mm': 'mm',
 'palm_limited': 'bool', 'grasp_band_ok': 'bool', 'required_mu': '', 'visual_width_mm': 'mm',
 'precheck': '', 'approach_push_mm': 'mm', 'approach_tilt_deg': 'deg',
 'close_peak_pen_mm': 'mm', 'grip_pen_mm': 'mm', 'close_peak_speed_mm_s': 'mm/s',
 'pads_in_contact': 'count', 'closed_opening_mm': 'mm', 'visual_gap_mm': 'mm',
 'lift_slip_mm': 'mm', 'inhand_rot_deg': 'deg', 'transport_slip_mm': 'mm',
 'transport_jitter_mm': 'mm', 'place_err_mm': 'mm', 'place_tilt_deg': 'deg',
 'place_settle_time_s': 's', 'fail_code': '', 'fail_phase': '', 'palm_touch': 'bool',
 'success': 'bool',
}
PICK_FIELDS = ['t', 'phase', 'grip_x_mm', 'grip_y_mm', 'grip_z_mm', 'q_l_mm', 'q_r_mm',
               'pad_contacts', 'pad_pen_mm', 'palm_contact']
TEXT_METRICS |= {'settle_class', 'settle_class_ko', 'axis_role', 'precheck', 'fail_code', 'fail_phase'}
V4_PROFILES = {'incline': (INCLINE_V4_PROFILE, INCLINE_V4_METRICS),
               'settle': (SETTLE_PROFILE, SETTLE_METRICS),
               'drop': (DROP_PROFILE, DROP_METRICS),
               'spin': (SPIN_PROFILE, SPIN_METRICS),
               'pick': (PICK_PROFILE, PICK_METRICS),
               # simasset_env/tests/probe.py (#35) keeps the probe kit's metric names and
               # timeseries_probe.csv columns, so the v3 probe metric set applies unchanged.
               'probe': (PROBE_V4_PROFILE, PROBE_METRICS)}
ISAAC_ENGINE = 'isaac_sim'
ISAAC_PROFILES = {'incline': ('isaac-sim-incline-v4-adapter-1', INCLINE_V4_METRICS),
                  'settle': ('isaac-sim-settle-v4-adapter-1', SETTLE_METRICS),
                  'drop': ('isaac-sim-drop-v4-adapter-1', DROP_METRICS),
                  'spin': ('isaac-sim-spin-v4-adapter-1', SPIN_METRICS)}
ISAAC_VARIANTS = ('native', 'r0', 'f1', 'f1r0')
ISAAC_EXTRA_FIELDS = {
    'settle': ['t', 'speed_mm_s', 'ang_speed_deg_s', 'tilt_deg', 'on_floor'],
    'drop': ['t', 'speed_mm_s', 'tilt_deg', 'on_floor', 'height_mm'],
    'incline': ['t', 's_along_mm', 'h_normal_mm', 'tilt_deg', 'v_contact_mm_s', 'on_ramp', 'on_floor'],
    'spin': ['t', 'axis_dev_deg', 'omega_deg_s', 'energy_rel_pct', 'angmom_rel_pct'],
}
# Blank or nan means unavailable: no contact, or a spin asset whose file has no inertia.
ISAAC_OPTIONAL_FIELDS = {'v_contact_mm_s', 'energy_rel_pct', 'angmom_rel_pct'}
# v4 spin writes expected_stable=undefined when two principal moments are equal.
V4_UNDEFINED = {'undefined'}
UNITS = {'mm': ('m', .001), 'mm/s': ('m/s', .001), 'deg': ('rad', math.pi/180),
         '%': ('1', .01), 'bool': ('bool', 1), '': ('1', 1),
         's': ('s', 1), 'kg': ('kg', 1), 'm/s2': ('m/s2', 1),
         'm': ('m', 1), 'count': ('count', 1), 'rev/s': ('rad/s', 2*math.pi)}


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def uid(*parts) -> UUID:
    return uuid5(NAMESPACE, canonical([str(x) if isinstance(x, UUID) else x for x in parts]))


class InvalidBundle(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def fail(code, message):
    raise InvalidBundle(code, message)


def finite(value, field):
    try:
        v = float(value)
    except (TypeError, ValueError):
        fail('invalid_number', f'{field}: 수치가 필요합니다.')
    if not math.isfinite(v):
        fail('invalid_number', f'{field}: 유한한 수치가 필요합니다.')
    return v


def integer(value, field):
    if isinstance(value, bool) or not re.fullmatch(r'-?\d+', str(value)):
        fail('invalid_integer', f'{field}: 정수가 필요합니다.')
    v = int(value)
    if not -(2**63) <= v < 2**63:
        fail('invalid_integer', f'{field}: bigint 범위를 벗어났습니다.')
    return v


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'),
                          parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    except (ValueError, UnicodeError, OSError) as e:
        fail('invalid_json', f'{path.name}: {e}')
    if not isinstance(data, dict):
        fail('invalid_json', f'{path.name}: 객체가 필요합니다.')
    return data


def csv_rows(path, required, *alternate_headers, allow_empty=False):
    if path.stat().st_size > 32 * 1024 * 1024:
        fail('file_too_large', f'{path.name}: CSV 32 MiB 제한을 넘었습니다.')
    headers = (required, *alternate_headers)
    try:
        with path.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if reader.fieldnames not in headers:
                expected = ' 또는 '.join('[' + ', '.join(header) + ']' for header in headers)
                fail('csv_columns', f'{path.name}: 지원되는 열 순서는 {expected}입니다.')
            rows = list(reader)
    except (UnicodeError, csv.Error) as e:
        fail('invalid_csv', f'{path.name}: {e}')
    if not rows and not allow_empty:
        fail('empty_csv', f'{path.name}: 데이터가 없습니다.')
    if any(None in r or any(v is None for v in r.values()) for r in rows):
        fail('csv_columns', f'{path.name}: 행마다 열 수가 다릅니다.')
    return rows


def snapshot(source: Path, store: Path) -> tuple[Path, str, list]:
    """Copy once, hash the copied bytes, and validate only that immutable snapshot."""
    if source.is_symlink() or not source.is_dir():
        fail('invalid_path', '일반 결과 폴더를 지정해주세요. 심볼릭 링크는 받지 않습니다.')
    store.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix='.incoming-', dir=store))
    manifest = []
    total = 0
    try:
        for p in sorted(source.rglob('*')):
            if p.is_symlink():
                fail('symlink', f'심볼릭 링크가 포함되어 있습니다: {p.name}')
            if not p.is_file():
                continue
            original_rel = p.relative_to(source).as_posix()
            rel = unicodedata.normalize('NFC', original_rel)
            if p.name == '.DS_Store':
                continue
            total += p.stat().st_size
            if len(manifest) >= 100 or total > 256 * 1024 * 1024:
                fail('bundle_too_large', '한 결과는 최대 100개 파일, 256 MiB까지 받습니다.')
            if any(item['path'] == rel for item in manifest):
                fail('filename_collision', 'NFC로 정규화하면 같은 이름이 되는 파일이 있습니다.')
            target = temp / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            size = 0
            with p.open('rb') as src, target.open('xb') as dst:
                while chunk := src.read(1024 * 1024):
                    size += len(chunk)
                    if size > 256 * 1024 * 1024:
                        fail('bundle_too_large', '복사 중 파일이 크기 제한을 넘었습니다.')
                    h.update(chunk)
                    dst.write(chunk)
            item = {'path': rel, 'sha256': h.hexdigest(), 'bytes': size}
            if original_rel != rel:
                item['original_path'] = original_rel
            manifest.append(item)
        if sum(x['bytes'] for x in manifest) > 256 * 1024 * 1024:
            fail('bundle_too_large', '파일 합계가 256 MiB를 넘었습니다.')
        key = digest(manifest)
        destination = store / key
        # The digest directory is append-only. Concurrent identical imports reuse it.
        try:
            temp.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            for item in manifest:
                existing = destination / item['path']
                if not existing.is_file() or hashlib.sha256(existing.read_bytes()).hexdigest() != item['sha256']:
                    fail('store_corrupt', '보관본 해시가 다릅니다. 덮어쓰지 않았습니다.')
        return destination, key, manifest
    finally:
        if temp.exists():
            shutil.rmtree(temp)


@dataclass
class Bundle:
    path: Path
    sha256: str
    manifest: list
    source_id: str
    asset_id: str
    asset_hash: str | None
    seed: int
    test: str
    status: str
    meta: dict
    config: dict
    metrics: list
    warnings: list
    condition: str
    profile: str
    metric_rules: dict
    summary_stamp: dict
    simulator: str
    engine_version: str
    repeat_index: int | None


def validate_isaac_meta(meta: dict, summary: dict, stamp: dict) -> int:
    if not stamp or any(meta.get(key) != value for key, value in stamp.items()):
        fail('invalid_common_stamp', 'Isaac Sim 결과에는 summary.csv와 meta.json의 같은 공통규약 도장이 필요합니다.')
    for key in ('run_id', 'test', 'condition'):
        if not summary[key].strip() or meta.get(key) != summary[key]:
            fail('metadata_mismatch', f'Isaac Sim meta.json의 {key}가 없거나 summary.csv와 다릅니다.')
    if V4_MARKER not in meta or (meta[V4_MARKER] is not None and not isinstance(meta[V4_MARKER], bool)):
        fail('invalid_metadata', 'Isaac Sim git_dirty는 true, false 또는 null이어야 합니다.')
    version = meta.get('engine_version')
    image = meta.get('engine_image')
    if not isinstance(version, str) or not version.strip() or not isinstance(image, str):
        fail('missing_environment', 'Isaac Sim 버전과 태그·다이제스트가 있는 컨테이너 이미지가 필요합니다.')
    image_pin = re.fullmatch(r'[^\s@]+:([\w][\w.-]*)@sha256:[0-9a-fA-F]{64}', image, re.ASCII)
    if not image_pin:
        fail('missing_environment', 'Isaac Sim 컨테이너 이미지에 태그와 SHA-256 다이제스트가 필요합니다.')
    if image_pin[1] != version:
        fail('metadata_mismatch', 'Isaac Sim 컨테이너 이미지 태그와 engine_version이 다릅니다.')
    if 'mujoco' in meta:
        fail('metadata_mismatch', 'Isaac Sim 메타데이터에 MuJoCo 버전이 함께 기록되어 있습니다.')
    dt = finite(meta.get('physics_dt'), 'meta.physics_dt')
    if dt <= 0 or isinstance(meta['physics_dt'], bool):
        fail('missing_environment', '양수 physics_dt가 필요합니다.')
    if 'timestep' in meta and (isinstance(meta['timestep'], bool) or finite(meta['timestep'], 'meta.timestep') != dt):
        fail('metadata_mismatch', 'Isaac Sim physics_dt와 timestep이 다릅니다.')
    variant = meta.get('variant')
    if variant not in ISAAC_VARIANTS:
        fail('invalid_metadata', 'Isaac Sim variant는 native, r0, f1, f1r0 중 하나여야 합니다.')
    repeat = integer(meta.get('repeat'), 'meta.repeat')
    if repeat not in (1, 2):
        fail('invalid_metadata', 'Isaac Sim repeat는 1 또는 2여야 합니다.')
    batch = meta.get('batch')
    batch_name = re.fullmatch(rf'isaac_sim-{re.escape(version)}-{variant}-r{repeat}-([0-9]{{8}})',
                              batch) if isinstance(batch, str) else None
    if not batch_name:
        fail('invalid_batch', 'Isaac Sim batch 이름의 버전, 변형, 반복 번호, 날짜를 확인해주세요.')
    try:
        date.fromisoformat(batch_name[1])
    except ValueError:
        fail('invalid_batch', 'Isaac Sim batch 이름에 올바른 날짜가 필요합니다.')
    for field in ('asset_id', 'material', 'condition'):
        value = summary[field]
        if not value.strip() or value in ('.', '..') or any(c in value for c in ('/', '\\', '\x00')):
            fail('identity_or_status', f'Isaac Sim {field}에 경로 구분자를 넣을 수 없습니다.')
        if field in meta and meta[field] != value:
            fail('metadata_mismatch', f'meta.json의 {field}가 summary.csv와 다릅니다.')
    identity = (summary['test'], summary['asset_id'], summary['material'], summary['condition'])
    run_id = 'isaac-' + '-'.join(identity) + f"-s{summary['seed']}-{variant}-r{repeat}"
    if summary['run_id'] != run_id:
        fail('metadata_mismatch', 'Isaac Sim 실행 ID가 검사, 에셋, 조건, 시드, 변형 또는 반복과 다릅니다.')
    if 'status' in meta and meta['status'] != summary['status']:
        fail('metadata_mismatch', 'meta.json의 status가 summary.csv와 다릅니다.')
    if 'conditions_sha256' in meta:
        conditions_hash = meta['conditions_sha256']
        if not isinstance(conditions_hash, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', conditions_hash):
            fail('invalid_metadata', 'conditions_sha256은 64자리 16진수여야 합니다.')
    if 'variant_overrides' in meta and not isinstance(meta['variant_overrides'], dict):
        fail('invalid_metadata', 'Isaac Sim variant_overrides는 객체여야 합니다.')
    for key in ('git_commit', 'error'):
        if meta.get(key) is not None and not isinstance(meta[key], str):
            fail('invalid_metadata', f'Isaac Sim {key}는 문자열이어야 합니다.')
    return repeat


def validate_isaac_series(path: Path, test: str, common_rows: list):
    extra = path/f'timeseries_{test}.csv'
    if not extra.is_file():
        return
    fields = ISAAC_EXTRA_FIELDS[test]
    rows = csv_rows(extra, fields, allow_empty=True)
    if len(rows) != len(common_rows):
        fail('timeseries_alignment', '공통 시계열과 검사별 시계열의 관측 개수가 다릅니다.')
    for i, (row, common_row) in enumerate(zip(rows, common_rows)):
        if finite(row['t'], f'{extra.name}.t[{i}]') != float(common_row['t']):
            fail('timeseries_alignment', f'{i}번 관측에서 공통 시계열과 검사별 시계열의 시각이 다릅니다.')
        for field in fields[1:]:
            raw = row[field]
            if field in ISAAC_OPTIONAL_FIELDS and raw.strip().lower() in ('', 'nan'):
                continue
            value = finite(raw, f'{extra.name}.{field}[{i}]')
            if field in ('on_floor', 'on_ramp') and value not in (0, 1):
                fail('invalid_boolean', f'{extra.name}.{field}[{i}]: 0 또는 1이어야 합니다.')


def validate_probe_series(path: Path, common_rows: list):
    """Pre-release blanks are unavailable observations, never zero depth."""
    if not path.is_file():
        fail('missing_file', '홈 검사에 timeseries_probe.csv가 없습니다.')
    rows = csv_rows(path, PROBE_FIELDS)
    if len(rows) != len(common_rows):
        fail('probe_alignment', '공과 에셋 시계열의 관측 개수가 다릅니다.')
    released = False
    for i, (row, common) in enumerate(zip(rows, common_rows)):
        if finite(row['t'], f'probe.t[{i}]') != finite(common['t'], f'timeseries.t[{i}]'):
            fail('probe_alignment', '공과 에셋 시계열의 시각이 다릅니다.')
        blanks = [row[k].strip() == '' for k in PROBE_FIELDS[1:]]
        if all(blanks) and not released:
            continue
        if any(blanks):
            fail('probe_observation', '공을 놓기 전의 연속된 빈 구간 이외에는 관측값이 필요합니다.')
        released = True
        values = {k: finite(row[k], f'probe.{k}[{i}]') for k in PROBE_FIELDS[1:]}
        if values['inside_opening'] not in (0, 1) or values['ball_speed_mm_s'] < 0:
            fail('probe_observation', '입구 포함 여부는 0/1, 공 속력은 0 이상이어야 합니다.')
    return released


def validate_pick_series(path: Path, common_rows: list, settle_only: bool):
    if not path.is_file():
        fail('missing_file', '집어 옮기기 검사에 timeseries_pick.csv가 없습니다.')
    rows = csv_rows(path, PICK_FIELDS)
    if len(rows) != len(common_rows):
        fail('pick_alignment', '그리퍼와 에셋의 관측 개수가 다릅니다.')
    previous = 0
    for i, (row, common) in enumerate(zip(rows, common_rows)):
        values = {k: finite(row[k], f'pick.{k}[{i}]') for k in PICK_FIELDS}
        if values['t'] != float(common['t']):
            fail('pick_alignment', f'{i}번 관측에서 그리퍼와 에셋의 시각이 다릅니다.')
        phase = values['phase']
        if (phase not in range(9) or phase < previous or values['pad_contacts'] not in (0, 1, 2)
                or values['pad_pen_mm'] < 0 or values['palm_contact'] not in (0, 1)):
            fail('pick_observation', f'{i}번 관측의 파지 단계 또는 접촉값을 확인해주세요.')
        if settle_only and phase != 0:
            fail('unexpected_trajectory', '파지 시작 전 중단된 결과에 안착 이후의 관측이 있습니다.')
        previous = phase


def derived_pose_replay(manifest):
    names = {item['path'] for item in manifest}
    return ({'replay_provenance.json', 'replay.json', 'body_poses.npz', 'clip_visual.mp4'} <= names
            or {'result.json', 'poses.npz', 'replay.usdc', 'clip_visual.mp4'} <= names)


def validate_pose_replay(path, meta, status, rows, manifest):
    """Check the replay against the physical run in the same immutable snapshot."""
    files = {item['path']: item['sha256'] for item in manifest}
    videos = {name for name in files if Path(name).suffix.lower() in ('.mp4', '.webm')}
    replay_files = {'replay.json', 'replay_provenance.json'}
    unmarked_clip = (meta.get('engine') == ISAAC_ENGINE and videos and meta.get('video_frames') == 0
                     and ('body_poses' in meta or 'body_poses.npz' in files))
    if not replay_files.intersection(files) and not unmarked_clip:
        return

    def invalid(message):
        fail('invalid_pose_replay', message)

    required = {'meta.json', 'summary.csv', 'timeseries.csv', 'body_poses.npz',
                'replay.json', 'replay_provenance.json', 'clip_visual.mp4'}
    if (meta.get('engine') != ISAAC_ENGINE or status not in ('ok', 'unsettled')
            or not required <= files.keys() or videos != {'clip_visual.mp4'}
            or type(meta.get('video_frames')) is not int or meta['video_frames'] != 0
            or any(name.startswith('frames_visual/') for name in files)):
        invalid('완료된 무영상 Isaac Sim 실행, 자세 기록, 재생 정보와 외형 영상 한 개가 필요합니다.')
    replay = read_json(path/'replay.json')
    proof = read_json(path/'replay_provenance.json')
    poses = meta.get('body_poses')
    body = meta.get('body_prim')
    if (not isinstance(poses, dict) or poses.get('file') != 'body_poses.npz'
            or not isinstance(body, str) or not body.strip()
            or replay.get('kind') != 'derived_pose_replay'
            or replay.get('source_run_id') != meta['run_id']
            or replay.get('source_body_prim') != body
            or replay.get('source_pose_sha256') != poses.get('sha256')
            or poses.get('sha256') != files['body_poses.npz']):
        invalid('재생 원본의 실행 ID, 강체 경로 또는 자세 SHA-256이 다릅니다.')
    if (proof.get('source_batch') != meta['batch']
            or proof.get('files_sha256') != {k: v for k, v in files.items() if k != 'replay_provenance.json'}
            or any(not re.fullmatch(r'[0-9a-f]{64}', str(proof.get(key)))
                   for key in ('backup_manifest_sha256', 'frame_sequence_sha256'))):
        invalid('재생 출처 또는 물리 기록·영상의 SHA-256이 다릅니다.')
    times = [float(row['t']) for row in rows]
    fps, frames = replay.get('fps'), replay.get('frames')
    if (type(fps) is not int or not 1 <= fps <= 1000 or not isinstance(frames, list)
            or not times or type(meta.get('n_steps')) is not int or meta['n_steps'] != len(times)
            or type(replay.get('video_frames')) is not int or replay['video_frames'] != len(frames)
            or len(frames) != math.floor(times[-1] * fps + 1e-9) + 1
            or video_timing(path, path/'clip_visual.mp4') != (len(frames), fps)):
        invalid('시계열 표본 수, 재생 프레임 수 또는 영상 FPS가 다릅니다.')
    for index, frame in enumerate(frames):
        sample = bisect_left(times, index / fps - 1e-9)
        if (not isinstance(frame, dict) or type(frame.get('frame')) is not int or frame['frame'] != index
                or type(frame.get('sample')) is not int or frame['sample'] != sample or sample >= len(times)
                or not math.isclose(finite(frame.get('t_s'), 'replay.t_s'), times[sample],
                                    rel_tol=0, abs_tol=1e-8)):
            invalid(f'재생 프레임 {index}의 물리 표본 및 시각이 다릅니다.')
    return True


def parse(path: Path, sha256: str, manifest: list) -> Bundle:
    if (path/'result.json').is_file():
        from .extra_bundle import parse_extra
        return parse_extra(path, sha256, manifest)
    if (path/'error.txt').is_file() and not (path/'meta.json').is_file():
        fail('physics_error', '실행 오류 기록(error.txt)만 있고 결과가 없습니다.')
    for name in ('meta.json', 'summary.csv'):
        if not (path/name).is_file():
            fail('missing_file', f'{name}이 없습니다. 해당 실행의 파일을 다시 받아주세요.')
    meta = read_json(path/'meta.json')
    engine = meta.get('engine')
    if engine not in (None, 'mujoco', 'MuJoCo', ISAAC_ENGINE):
        fail('unsupported_engine', '지원하는 엔진은 MuJoCo와 Isaac Sim입니다.')
    isaac = engine == ISAAC_ENGINE
    if isaac:
        rows = csv_rows(path/'summary.csv', STAMPED_SUMMARY_FIELDS)
    else:
        rows = csv_rows(path/'summary.csv', FIELDS, STAMPED_SUMMARY_FIELDS)
    base = rows[0]
    if any(any(r[k] != base[k] for k in FIELDS[:8]) for r in rows):
        fail('mixed_run', '하나의 summary.csv에 다른 실행·에셋·조건·상태가 섞였습니다.')
    stamp = {}
    if 'common_version' in base:
        stamp = {key: base[key] for key in COMMON_STAMP_FIELDS}
        if not stamp['common_version'].strip() or not re.fullmatch('[0-9a-fA-F]{8}', stamp['common_hash']):
            fail('invalid_common_stamp', 'summary.csv에 공통규약 버전과 8자리 16진수 해시가 필요합니다.')
        if any(row[key] != value for row in rows[1:] for key, value in stamp.items()):
            fail('mixed_run', '하나의 summary.csv에 다른 공통규약 버전 또는 해시가 섞였습니다.')
        for key, value in stamp.items():
            if key in meta and meta[key] != value:
                fail('metadata_mismatch', f'meta.json의 {key}가 summary.csv와 다릅니다.')
    v4 = V4_MARKER in meta
    profiles = ISAAC_PROFILES if isaac else (V4_PROFILES if v4 else PROFILES)
    if base['test'] not in profiles:
        if isaac:
            fail('unsupported_profile', f"{base['test']}: Isaac Sim은 incline·settle·drop·spin을 지원합니다.")
        fail('unsupported_profile', f"{base['test']}: 검사별 지표 명세가 필요한 출력입니다. 현재 검증 프로필은 "
             "v3 incline·probe, v4 incline·settle·drop·spin·pick입니다.")
    profile, metric_rules = profiles[base['test']]
    if not base['asset_id'] or base['status'] not in STATUSES:
        fail('identity_or_status', '에셋 ID가 비었거나 알 수 없는 실행 상태입니다.')
    seed = integer(base['seed'], 'summary.seed')
    pick = profile == PICK_PROFILE
    if pick and (not base['condition'].strip() or meta.get('gripper_condition', base['condition']) != base['condition']):
        fail('metadata_mismatch', '그리퍼 식별자와 summary.csv의 condition을 확인해주세요.')
    for key in ('run_id', 'test', 'condition'):
        if key in meta and str(meta[key]) != base[key]:
            fail('metadata_mismatch', f'meta.json의 {key}가 summary.csv와 다릅니다.')
    if integer(meta.get('seed'), 'meta.seed') != seed:
        fail('metadata_mismatch', 'meta.seed가 다릅니다.')
    repeat = None
    source_id = base['run_id'] or 'import:'+sha256
    if isaac:
        repeat = validate_isaac_meta(meta, base, stamp)
        simulator, engine_version = 'Isaac Sim', meta['engine_version']
        source_id = f"{meta['batch']}/{source_id}"
    else:
        dt = finite(meta.get('timestep'), 'meta.timestep')
        if dt <= 0 or not isinstance(meta.get('mujoco'), str) or not meta['mujoco']:
            fail('missing_environment', '양수 timestep과 MuJoCo 버전이 필요합니다.')
        simulator, engine_version = 'MuJoCo', meta['mujoco']
        # Same-seed MuJoCo reruns use the Isaac Sim key: repeat 1, 2, ...
        if meta.get('repeat') is not None:
            repeat = integer(meta['repeat'], 'meta.repeat')
            if not 1 <= repeat < 2**31:
                fail('invalid_metadata', 'repeat는 1 이상의 정수여야 합니다.')
    ah = base['asset_sha256']
    # The shared probe writer exits before hashing when there is no cavity or
    # the source cannot be loaded. Preserve that fact; do not invent an asset hash.
    # v4 hashes the asset before loading it, so only an unreadable file leaves the hash blank.
    missing_hash_allowed = (base['test'] == 'probe' or v4) and STATUSES[base['status']] in ('skipped', 'error')
    if not re.fullmatch('[0-9a-fA-F]{64}', ah) and not (missing_hash_allowed and ah == ''):
        fail('asset_hash', '에셋 SHA-256이 없거나 잘못되었습니다.')
    warnings = []
    if not ah:
        warnings.append('원본 에셋 해시가 미기록되어 있습니다. 이 결과는 동일 에셋 버전으로 합치지 않습니다.')
    if not base['run_id']:
        warnings.append('원본 실행 ID가 없어 가져오기 ID를 부여했습니다. 같은 실행의 수정본 여부는 별도 확인해야 합니다.')
    if not meta.get('git_commit'):
        warnings.append('하네스 commit이 없습니다. 보관된 출력과 어댑터 버전으로 추적합니다.')
    if v4 and meta[V4_MARKER] is True:
        warnings.append('하네스에 commit하지 않은 수정이 있는 상태로 실행했습니다. commit만으로는 코드를 재현할 수 없습니다.')
    if not all(stamp.get(key) or meta.get(key) for key in COMMON_STAMP_FIELDS):
        warnings.append('원본의 공통규약 버전 또는 해시가 미기록입니다.')
    if isaac:
        if meta[V4_MARKER] is None:
            warnings.append('하네스의 Git 작업 상태를 확인할 수 없습니다.')
        warnings.append('실행 시작·종료 시각은 미확인으로 표시합니다.')
    else:
        warnings.append('실행 시작·종료 시각은 미확인으로 표시합니다.' if repeat is not None
                        else '실행 반복 번호와 시작·종료 시각은 미확인으로 표시합니다.')
    metrics, seen = [], set()
    for row in rows:
        name, raw, unit = row['metric'], row['value'], row['unit']
        if name in seen:
            fail('duplicate_metric', f'{name}: 같은 실행에서 같은 지표가 두 번 나옵니다.')
        seen.add(name)
        if name not in metric_rules or metric_rules[name] != unit:
            fail('metric_or_unit', f'{name}: 단위 {unit!r}를 승인된 지표 명세와 대조해주세요.')
        si_unit, factor = UNITS[unit]
        value, text, valid, reason = None, None, True, None
        if raw.strip().lower() in ('nan', '') or name == 'none' or (v4 and raw.strip().lower() in V4_UNDEFINED):
            valid, reason = False, 'source_missing_or_undefined'
        elif name in TEXT_METRICS or (name == 'mu_applied' and raw == 'mixed'):
            text = raw
        else:
            value = finite(raw, name) * factor
            if unit == 'bool' and value not in (0, 1):
                fail('invalid_boolean', f'{name}: 0 또는 1이어야 합니다.')
            if pick and name == 'pads_in_contact' and value not in (0, 1, 2):
                fail('pick_observation', '접촉한 패드 수는 0, 1, 2 중 하나여야 합니다.')
            if pick and name == 'success' and base['status'] != 'ok':
                # done() writes zero even when a grasp was never attempted. Keep
                # the raw field, but exclude it from Grafana's numeric success rate.
                value, valid, reason = None, False, 'pick_not_evaluated'
        metrics.append({'name': name, 'unit': si_unit, 'value': value, 'text': text,
                        'valid': valid, 'reason': reason, 'raw_value': raw, 'raw_unit': unit})
    # A precheck rejection and an F0 placement error happen *after* settling.
    # Load errors, in contrast, must not inherit a previous run's trajectories.
    settle_only = False
    if pick:
        raw_metrics = {r['metric']: r['value'] for r in rows}
        settle_only = ((base['status'] == 'not_applicable' and raw_metrics.get('fail_phase') == 'precheck')
                       or (base['status'] == 'error' and raw_metrics.get('fail_code') == 'F0'
                           and raw_metrics.get('fail_phase') == 'approach'))
    ts = []
    if base['status'] in ('ok', 'unsettled', 'diverged') or settle_only:
        if not (path/'timeseries.csv').is_file():
            fail('missing_file', '시뮬레이션 결과에 timeseries.csv가 없습니다.')
        ts = csv_rows(path/'timeseries.csv', TS_FIELDS)
        if meta.get('timeseries_units') != TS_UNITS:
            fail('timeseries_units', '시계열의 단위 또는 좌표계가 현재 출력 프로필과 다릅니다.')
        prev = -math.inf
        for i, row in enumerate(ts):
            values = [finite(row[k], f'timeseries.{k}[{i}]') for k in TS_FIELDS]
            if values[0] < 0 or values[0] <= prev:
                fail('time_order', '시계열 시간은 0 이상이며 엄격히 증가해야 합니다.')
            prev = values[0]
        if not any(x['path'].endswith('.mp4') for x in manifest):
            warnings.append('영상이 없는 수치 결과입니다. 화면 관찰이 필요한 판정에는 추가 근거가 필요합니다.')
        if base['test'] == 'probe':
            released = validate_probe_series(path/'timeseries_probe.csv', ts)
            if not released:
                warnings.append('공을 놓은 이후의 관측값이 없습니다. 홈 통과 여부를 확인할 수 없습니다.')
        if pick:
            validate_pick_series(path/'timeseries_pick.csv', ts, settle_only)
        if isaac:
            try:
                validate_isaac_series(path, base['test'], ts)
            except InvalidBundle as error:
                if error.code != 'timeseries_alignment':
                    raise
                warnings.append(f"timeseries_{base['test']}.csv 동기화 검증 제외 ({error.code}). {error}")
    elif isaac:
        for name, fields in (('timeseries.csv', TS_FIELDS),
                             (f"timeseries_{base['test']}.csv", ISAAC_EXTRA_FIELDS[base['test']])):
            if (path/name).is_file() and csv_rows(path/name, fields, allow_empty=True):
                fail('unexpected_trajectory', '실행 전 중단된 Isaac Sim 검사에 시계열 관측값이 있습니다.')
    elif base['test'] == 'probe' and any((path/name).exists() for name in ('timeseries.csv', 'timeseries_probe.csv')):
        fail('unexpected_trajectory', '실행 전 중단된 홈 검사에 시계열이 있습니다. 이전 실행 파일이 섞였는지 확인해주세요.')
    elif v4 and any((path/name).exists() for name in ('timeseries.csv', f"timeseries_{base['test']}.csv")):
        # v4 reuses the run folder, so a stale trajectory would otherwise attach to a skipped run.
        fail('unexpected_trajectory', '실행 전 중단된 검사에 시계열이 있습니다. 이전 실행 파일이 섞였는지 확인해주세요.')
    if validate_pose_replay(path, meta, base['status'], ts, manifest):
        warnings.append('강체 자세 재생 영상입니다. 물리 실행 중 촬영한 영상이 아닙니다.')
    asset = meta.get('asset', {})
    if not isinstance(asset, dict):
        fail('invalid_metadata', 'asset은 객체여야 합니다.')
    if isaac:
        for source, field in ((meta, 'asset_sha256'), (asset, 'sha256'), (asset, 'asset_sha256')):
            if field in source and (not isinstance(source[field], str) or source[field].lower() != ah.lower()):
                fail('metadata_mismatch', 'meta.json의 에셋 SHA-256이 summary.csv와 다릅니다.')
    # The perturbation specification identifies the case; realized poses and predictions
    # belong to the run. Preserve both in raw_meta, never substitute import time for run time.
    excluded = {'run_id', 'seed', 'mujoco', 'repeat', 'python', 'os', 'git_commit', V4_MARKER, 'error',
                'perturb', 'rest_pose_quat', 'rest_settled', 'prediction'}
    if isaac:
        excluded.update(('batch', 'repeat', 'conditions_sha256', 'start_pose', 'status', 'timestep'))
    config = {k: v for k, v in meta.items() if k not in excluded}
    config.update(stamp)
    if isaac:
        config.update(condition=base['condition'], material=base['material'], physics_dt=float(meta['physics_dt']))
    config['asset'] = {k:v for k,v in asset.items() if k != 'path'}
    return Bundle(path, sha256, manifest, source_id,
                  base['asset_id'], ah.lower() or None, seed, base['test'], base['status'],
                  meta, config, metrics, warnings, base['condition'], profile, metric_rules, stamp,
                  simulator, engine_version, repeat)


def media_type(name):
    if name in ('poses.npz', 'nodes.npz', 'replay.usdc'):
        kind = {'poses.npz': 'poses', 'nodes.npz': 'nodes', 'replay.usdc': 'replay_scene'}[name]
        return kind, 'application/octet-stream'
    suffix = Path(name).suffix.lower()
    kind = {'.mp4':'video', '.webm':'video', '.png':'screenshot', '.jpg':'screenshot',
            '.csv':'trajectory', '.json':'config_snapshot'}.get(suffix, 'log')
    return kind, mimetypes.guess_type(name)[0] or 'application/octet-stream'
