"""Isaac Sim extra runs. The producer's result.json is not a v4 summary."""
from __future__ import annotations

import json
import math
import re
import unicodedata
import zipfile
import zlib

import numpy as np

from .artifacts import video_timing
from .bundle import Bundle, UNITS, csv_rows, fail, finite, integer, read_json

SOFT_FIELDS = ['time_s', 'node_speed_rms_mm_s', 'lowest_node_z_mm', 'below_limit_s']
TEXT = {'joint', 'side', 'unit', 'start_jump_part', 'spin_body', 'axis_role'}
EXTRA_UNITS = {**UNITS, 'rad/s': ('rad/s', 1)}
RAMP = dict(travel_m='m', body_len_slope_mm='mm', travel_clamped='bool', root_slide_mm='mm',
            root_max_tilt_on_ramp_deg='deg', root_reached_floor='bool', floor_time_s='s',
            max_ramp_penetration_mm='mm')
SPIN = dict(duration_s='s', spin_body='', axis_role='', expected_stable='bool', inertia_authored='bool',
            omega_rev_s='rev/s', omega_measured_rad_s='rad/s', axis_tilt_deg='deg',
            decl_vs_geom_axis_deg='deg', inertia_ratio='', com_offset_mm='mm',
            axis_dev_max_deg='deg', axis_dev_final_deg='deg', t_dev_10deg_s='s')
NULLABLE = {'settle_time_s', 'over_limit', 'miss_pct', 'floor_time_s', 't_dev_10deg_s',
            'decl_vs_geom_axis_deg', 'inertia_ratio'}


def require(condition, message, code='invalid_metadata'):
    if not condition:
        fail(code, message)


def number(value, name):
    require(type(value) in (float, int), f'{name}: 수치가 필요합니다.', 'invalid_number')
    try:
        return finite(value, name)
    except OverflowError:
        fail('invalid_number', f'{name}: 수치 범위를 확인해주세요.')


def rules_for(test, kind, unit):
    if test == 'joint':
        return dict(joint='', side='', contact='bool', unit='', limited='bool', goal=unit, start=unit,
                    final=unit, miss=unit, miss_pct='%', over_limit=unit, max_gap_mm='mm', max_twist_deg='deg')
    if test == 'spin':
        return SPIN
    common = dict(duration_s='s', settle_time_s='s', max_floor_penetration_mm='mm',
                  final_floor_penetration_mm='mm')
    if kind == 'parts':
        if test == 'incline':
            common.update(RAMP)
        return dict(common, root_tilt_deg='deg', start_jump_part='', start_jump_mm='mm')
    size = 'area' if kind == 'surface' else 'volume'
    return {**common, 'nodes': 'count', 'elements': 'count', 'max_stretch_p99_pct': '%',
            'max_stretch_pct': '%', 'max_compress_pct': '%', 'final_stretch_p99_pct': '%',
            f'{size}_min_change_pct': '%', f'{size}_max_change_pct': '%', f'final_{size}_change_pct': '%',
            'start_height_mm': 'mm', 'final_height_mm': 'mm',
            **({'max_inverted_elements': 'count'} if kind == 'volume' else {})}


def metric_rows(meta, rules):
    raw = meta['metrics'].copy()
    if meta['test'] == 'spin':
        raw.pop('hidden_parts', None)  # Validated and kept as a list in config and raw_meta.
    elif meta['kind'] == 'parts' and meta['test'] != 'joint':
        # Per-part maps have no single scalar value. Keep them in raw_meta.
        shifts = raw.pop('loose_part_shift_mm', {})
        require(isinstance(shifts, dict), '부품별 상대 이동량이 필요합니다.')
        for key, value in shifts.items():
            number(value, key)
    require(raw.keys() <= rules.keys(), '검사 종류와 지표가 맞지 않습니다.', 'metric_or_unit')
    for name, unit in rules.items():
        if (name not in raw and meta['status'] == 'diverged' and meta['test'] != 'joint'
                and name not in ('duration_s', 'nodes', 'elements', 'travel_m', 'body_len_slope_mm', 'travel_clamped')
                and (meta['test'] != 'spin' or name in ('omega_measured_rad_s', 'axis_dev_max_deg',
                                                       'axis_dev_final_deg', 't_dev_10deg_s'))):
            continue
        require(name in raw, f'{name}: 지표가 없습니다.', 'missing_metric')
        source = raw[name]
        si, factor = EXTRA_UNITS[unit]
        value = text = reason = None
        if name == 'expected_stable':
            # spin_math serializes the expectation as a string, including degenerate axes.
            require(source in ('1', 'undefined'), '안정 예상은 1 또는 undefined입니다.', 'invalid_boolean')
            if source == 'undefined':
                reason = 'source_missing_or_undefined'
            else:
                value = int(source)
        elif source is None:
            require(name in NULLABLE, f'{name}: 미측정 값입니다.')
            reason = 'source_missing_or_undefined'
        elif name in TEXT:
            require(isinstance(source, str) and source.strip(), f'{name}: 문자열이 필요합니다.')
            text = source
        elif unit == 'bool':
            require(type(source) is bool, f'{name}: 참/거짓이 필요합니다.', 'invalid_boolean')
            value = int(source)
        else:
            value = number(source, name) * factor
            require(math.isfinite(value), f'{name}: 단위 변환 범위를 확인해주세요.', 'invalid_number')
            if unit == 'count':
                require(type(source) is int and source >= 0, f'{name}: 음수가 아닌 정수가 필요합니다.')
        yield dict(name=name, unit=si, value=value, text=text, valid=reason is None, reason=reason,
                   raw_value='' if source is None else str(int(source)) if type(source) is bool else str(source),
                   raw_unit=unit)


def read_arrays(path, keys):
    """Bound expansion and check NPY headers before allocating. Never load pickled data."""
    try:
        with zipfile.ZipFile(path) as archive:
            if (len(archive.namelist()) != len(keys)
                    or set(archive.namelist()) != {key + '.npy' for key in keys}
                    or sum(i.file_size for i in archive.infolist()) > 256 * 1024 * 1024):
                raise ValueError('예상 배열 이름 또는 압축 해제 크기(256 MiB)를 확인해주세요.')
            arrays = {}
            for item in archive.infolist():
                with archive.open(item) as f:
                    version = np.lib.format.read_magic(f)
                    if version not in ((1, 0), (2, 0)):
                        raise ValueError('지원하지 않는 NPY 버전입니다.')
                    header = (np.lib.format.read_array_header_1_0 if version == (1, 0)
                              else np.lib.format.read_array_header_2_0)
                    shape, fortran, dtype = header(f)
                    if (dtype.kind not in 'fiuU' or dtype.itemsize < 1 or len(shape) > 3
                            or any(n <= 0 for n in shape)
                            or math.prod(shape) * dtype.itemsize != item.file_size - f.tell()):
                        raise ValueError('배열 자료형·크기와 파일 길이가 맞지 않습니다.')
                    data = np.frombuffer(f.read(), dtype=dtype)
                    arrays[item.filename[:-4]] = data.reshape(shape, order='F' if fortran else 'C')
            return arrays
    except (zipfile.BadZipFile, ValueError, TypeError, RuntimeError, EOFError, OverflowError, zlib.error) as error:
        fail('invalid_npz', f'{path.name}: {error}')


def validate_parts(path, meta, config):
    data = read_arrays(path/'poses.npz', {'t', 'poses', 'bodies'})
    t, poses, bodies = data['t'], data['poses'], data['bodies']
    require(t.ndim == 1 and t.dtype.kind == 'f' and np.isfinite(t).all() and t[0] >= 0
            and (np.diff(t) > 0).all(), '자세 시각은 0 이상이며 증가해야 합니다.', 'time_order')
    require(bodies.ndim == 1 and bodies.dtype.kind == 'U'
            and (len(bodies) == 1 if meta['test'] == 'spin' else len(bodies) >= 2)
            and isinstance(meta.get('root_part'), str) and len(set(bodies)) == len(bodies)
            and all(name.strip() and '\x00' not in name for name in bodies) and meta.get('root_part') in bodies,
            '부품 목록 또는 기준 부품 경로가 다릅니다.', 'invalid_npz')
    require(poses.shape == (len(t), len(bodies), 7) and poses.dtype.kind == 'f',
            '모든 부품의 위치·회전이 필요합니다.', 'invalid_npz')
    end = len(t)
    if meta['status'] == 'diverged' and not np.isfinite(poses[-1]).all():
        end -= 1  # The writer retains a divergent final sample but excludes it from replay.
    require(np.isfinite(poses[:end]).all() and np.allclose(
        np.linalg.norm(poses[:end, :, 3:], axis=2), 1, atol=1e-3),
        '자세의 유한값 또는 단위 쿼터니언을 확인해주세요.', 'invalid_npz')
    if 'duration_s' in meta['metrics']:
        require(math.isclose(t[-1], meta['metrics']['duration_s']), '자세 기록 종료 시각이 다릅니다.', 'timeseries_alignment')
    config['bodies'] = bodies.tolist()
    return frame_count(t[end - 1], meta['video_fps']) if end else 0


def validate_part_metadata(meta, config):
    require(isinstance(meta.get('root_part'), str) and meta['root_part'].strip(), '기준 부품 경로가 필요합니다.')
    config['root_part'] = meta['root_part']
    for key in ('released_world_joints', 'joint_state_added'):
        v = meta.get(key)
        require(isinstance(v, list) and all(isinstance(s, str) for s in v), f'{key} 목록이 필요합니다.')
        config[key] = v
    for joint in meta['joints']:
        require(isinstance(joint, dict) and isinstance(joint.get('name'), str), '관절 이름이 필요합니다.')
        units = {'prismatic': 'mm', 'revolute': 'deg', 'ball': 'deg', 'fixed': None}
        require(isinstance(joint.get('type'), str) and joint['type'] in units
                and joint.get('unit') == units[joint['type']], '관절 종류와 단위가 다릅니다.', 'metric_or_unit')
        for key, value in joint.items():
            if key not in ('name', 'type', 'unit') and value is not None:
                number(value, key)


def validate_motion(meta, config, warnings):
    m = meta['metrics']
    condition = meta['condition']
    if meta['test'] == 'incline':
        require(condition in ('base', 'yaw90'), '빗면 방향을 확인해주세요.', 'metadata_mismatch')
        require((m.get('root_reached_floor') is True) == (m.get('floor_time_s') is not None),
                '기준 부품의 바닥 도달 여부와 시각이 다릅니다.', 'metadata_mismatch')
        require(m['travel_m'] > 0 and m['body_len_slope_mm'] >= 0, '빗면 시작 거리와 길이를 확인해주세요.')
        config['measurement_scope'] = 'root_on_ramp'
        warnings.append('여러 부품을 함께 놓고 기준 부품의 빗면 이동과 바닥 도달을 측정했습니다.')
    else:
        body = m['spin_body']
        hidden = m.get('hidden_parts')
        require(meta['status'] != 'unsettled' and not meta['joints'] and not config['released_world_joints']
                and not config['joint_state_added'] and config['root_part'].rsplit('/', 1)[-1] == body
                and isinstance(hidden, list) and hidden
                and all(isinstance(b, str) and b.strip() and b != body and '/' not in b for b in hidden),
                '회전 본체와 제외 부품·관절 기록을 확인해주세요.', 'metadata_mismatch')
        role = m['axis_role']
        axis = condition.removeprefix('geom_axis_')
        require(condition in ('geom_axis_min', 'geom_axis_max')
                and role in (axis, 'isotropic', axis+'=mid')
                and (m['expected_stable'] == 'undefined') == ('=' in role),
                '회전축 조건과 안정 예상이 다릅니다.', 'metadata_mismatch')
        require(m['inertia_authored'] or (m['inertia_ratio'] is None and m['decl_vs_geom_axis_deg'] is None),
                '관성 미기재 시 선언 관성 비교값을 쓸 수 없습니다.', 'metadata_mismatch')
        require(m['omega_rev_s'] > 0 and ('omega_measured_rad_s' not in m or m['omega_measured_rad_s'] > 0),
                '회전 속도를 확인해주세요.')
        config.update(measurement_scope='body_only', spin_body=body, hidden_parts=hidden)
        warnings.append('본체만 회전했습니다. 제외 부품과 에셋 전체의 관성은 확인하지 않았습니다.')
        if not m['inertia_authored']:
            warnings.append('원본에 관성이 없어 엔진이 충돌 형상에서 계산했습니다.')
    for key in ('floor_time_s', 't_dev_10deg_s'):
        if m.get(key) is not None:
            require(0 <= m[key] <= m['duration_s'], f'{key}: 관측 시각이 실행 범위 밖입니다.', 'timeseries_alignment')


def frame_count(duration, fps):
    span = float(duration) * fps
    require(math.isfinite(span) and span >= 0, '재생 길이를 확인해주세요.', 'timeseries_alignment')
    return int(span) + 1


def validate_soft_steps(path, meta):
    diag = meta.get('soft_diagnostics')
    require(isinstance(diag, dict) and diag.get('file') == 'soft_steps.csv' and path.is_file(),
            'soft_diagnostics와 soft_steps.csv를 함께 확인해주세요.', 'missing_file')
    rows = csv_rows(path, SOFT_FIELDS)
    dt = number(diag.get('physics_dt_s'), 'physics_dt_s')
    limit = number(diag.get('limit_mm_s'), 'limit_mm_s')
    require(dt > 0 and limit > 0 and number(diag.get('hold_s'), 'hold_s') > 0
            and type(diag.get('samples')) is int and len(rows) == diag['samples'],
            '연체 물리 간격·속도 기준·표본 수를 확인해주세요.', 'timeseries_alignment')
    last = start = low = None
    longest = 0.
    for i, row in enumerate(rows):
        t = finite(row['time_s'], 'time_s')
        require(t >= 0 and (last is None or (t > last and math.isclose(t - last, dt, abs_tol=1e-10))),
                '물리 간격과 관측 시각이 다릅니다.', 'time_order')
        last = t
        missing = not row['lowest_node_z_mm'].strip()
        require(not missing or (i == len(rows)-1 and meta['status'] == 'diverged'), '절점 높이가 없습니다.')
        height = None if missing else finite(row['lowest_node_z_mm'], 'lowest_node_z_mm')
        if height is not None:
            low = height if low is None else min(low, height)
        raw = row['node_speed_rms_mm_s'].strip()
        require(bool(raw) == (i > 0 and not missing), '첫 표본 및 발산 표본의 속도 공란을 확인해주세요.')
        speed = finite(raw, 'node_speed_rms_mm_s') if raw else None
        require(speed is None or speed >= 0, '절점 RMS 속력은 음수일 수 없습니다.')
        if speed is None or speed >= limit:
            start = None
        elif start is None:
            start = t
        duration = t - start if start is not None else 0.
        require(math.isclose(finite(row['below_limit_s'], 'below_limit_s'), duration, abs_tol=1e-9),
                '속도 기준 미만 연속 시간이 다릅니다.', 'timeseries_alignment')
        longest = max(longest, duration)
    require(math.isclose(last, meta['metrics']['duration_s']), '연체 종료 시각이 다릅니다.', 'timeseries_alignment')
    for key, actual in dict(longest_below_limit_s=longest, final_below_limit_s=duration,
                            min_node_z_mm=low, final_min_node_z_mm=height).items():
        require(key in diag and (diag[key] is None if actual is None else
                                 math.isclose(number(diag[key], key), actual, abs_tol=1e-9)),
                f'{key}: 진단 요약과 시계열이 다릅니다.', 'timeseries_alignment')


def validate_soft(path, meta, config, warnings):
    m = meta['metrics']
    material = meta.get('material')
    require(isinstance(material, dict), '연체 물성이 없습니다.')
    for key in ['youngs_pa', 'poisson', 'density', 'friction'] + (['thickness_m'] if meta['kind'] == 'surface' else []):
        number(material.get(key), key)
    config.update(material=material, nodes=m['nodes'], elements=m['elements'])
    if 'extra_manifest' in config:
        if 'soft_diagnostics' in meta:
            diag = meta['soft_diagnostics']
            require(isinstance(diag, dict) and diag.get('file') == 'soft_steps.csv'
                    and type(diag.get('samples')) is int and diag['samples'] > 0, '연체 진단 요약이 잘못됐습니다.')
            for key in ('physics_dt_s', 'limit_mm_s', 'hold_s'):
                require(number(diag.get(key), key) > 0, '연체 진단 기준을 확인해주세요.')
                config[key] = diag[key]
        return meta['video_frames']
    if 'soft_diagnostics' in meta or (path/'soft_steps.csv').exists():
        validate_soft_steps(path/'soft_steps.csv', meta)
        config.update({k: meta['soft_diagnostics'][k] for k in ('physics_dt_s', 'limit_mm_s', 'hold_s')})
    else:
        warnings.append('물리 단계별 절점 진단 기록이 없습니다.')
    if not (path/'nodes.npz').is_file() and meta['video_status'] == 'bake_failed':
        warnings.append('장면 변환 실패로 절점 재생 기록이 없습니다.')
        return None
    data = read_arrays(path/'nodes.npz', {'nodes', 'rest', 'elements', 'fps'})
    nodes, rest, elements, fps = data['nodes'], data['rest'], data['elements'], data['fps']
    require(fps.shape == () and fps.dtype.kind in 'iu' and fps.item() == meta['video_fps']
            and nodes.ndim == 3 and nodes.shape[1:] == rest.shape == (m['nodes'], 3)
            and nodes.dtype.kind == rest.dtype.kind == 'f' and np.isfinite(nodes).all() and np.isfinite(rest).all()
            and elements.shape == (m['elements'], 3 if meta['kind'] == 'surface' else 4)
            and elements.dtype.kind in 'iu' and elements.min() >= 0 and elements.max() < m['nodes'],
            '절점 수·형상·요소 인덱스·FPS를 확인해주세요.', 'invalid_npz')
    if meta['status'] != 'diverged':
        require(len(nodes) == frame_count(m['duration_s'], fps.item()), '절점 재생 길이가 다릅니다.', 'timeseries_alignment')
    return len(nodes)


def validate_video(path, meta, files, frames, warnings, referenced=False):
    status = meta['video_status']
    clip = 'clip_visual.mp4'
    videos = {name for name in files if name.lower().endswith(('.mp4', '.webm'))}
    require(type(meta.get('video_frames')) is int and videos <= {clip}, '영상 목록이 다릅니다.', 'invalid_video')
    failed = status in ('bake_failed', 'render_failed')
    require(failed or not ({'video_error.txt'} & files or 'video_error' in meta),
            '영상 오류와 완료 상태가 섞여 있습니다.', 'invalid_video')
    if status == 'frames_ready':
        require(frames == meta['video_frames'] and frames > 0, '영상 프레임 수가 기록과 다릅니다.', 'invalid_video')
        if not videos:
            warnings.append('이미지 생성 후 MP4가 없습니다. 인코딩 결과를 확인해주세요.')
        else:
            require('replay.usdc' in files and (referenced or (path/'replay.usdc').stat().st_size > 0) and
                    video_timing(path, path/clip) == (frames, meta['video_fps']),
                    '재생 장면·MP4 프레임 수·FPS를 확인해주세요.', 'invalid_video')
            warnings.append('재생 영상의 프레임 수와 FPS만 확인했습니다. 장면 내용 일치는 미확인입니다.')
    else:
        require(not videos and meta['video_frames'] == 0, '영상 상태와 파일이 다릅니다.', 'invalid_video')
        if failed:
            warnings.append(f'영상 생성 실패({status}). 물리 결과와 분리해 확인해주세요.')
        elif status == 'pending':
            warnings.append('영상 생성 종료 기록이 없습니다.')


def parse_extra(path, sha256, manifest, extra_source=None):
    files = {item['path'] for item in manifest}
    require(not files.intersection({'meta.json', 'summary.csv', 'error.txt', 'replay.json', 'replay_provenance.json',
                                    'body_poses.npz'}) and not any(f.startswith('timeseries') for f in files),
            '다른 검사 형식·실행 오류와 추가 검사 결과가 섞였습니다.', 'mixed_run')
    try:
        meta = read_json(path/'result.json')
        # PostgreSQL JSONB cannot represent NUL or non-finite JSON numbers.
        encoded = json.dumps(meta, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError, OverflowError) as error:
        fail('invalid_json', f'result.json: {error}')
    require(b'\\u0000' not in encoded, 'result.json: NUL 문자가 포함되어 있습니다.', 'invalid_json')
    for key in ('git_commit', 'error', 'video_error'):
        require(meta.get(key) is None or isinstance(meta[key], str), f'{key}: 문자열이 필요합니다.')
    engine = meta.get('engine')
    require(engine == 'isaac_sim' or (engine == 'ovphysx-cpu' and meta.get('kind') == 'parts'),
            '추가 검사는 Isaac Sim 또는 복수 강체 CPU PhysX 출력만 지원합니다.', 'unsupported_engine')
    version = meta.get('engine_version')
    require(isinstance(version, str) and version.strip(), '엔진 버전이 없습니다.', 'missing_environment')
    test, kind, status = meta.get('test'), meta.get('kind'), meta.get('status')
    require(kind in ('parts', 'surface', 'volume') and (test in ('settle', 'drop') or
            (test in ('joint', 'incline', 'spin') and kind == 'parts')), '검사와 에셋 유형을 확인해주세요.', 'unsupported_profile')
    require(status in ('ok', 'unsettled', 'diverged'), '지원하지 않는 물리 상태입니다.', 'identity_or_status')
    for key in ('asset_id', 'condition'):
        s = meta.get(key)
        require(isinstance(s, str) and s.strip() and s not in ('.', '..') and not re.search(r'[/\\\x00]', s),
                f'{key}가 비었거나 잘못된 경로입니다.', 'identity_or_status')
    require(type(meta.get('seed')) is int, 'seed는 정수여야 합니다.')
    seed = integer(meta['seed'], 'seed')
    ah = meta.get('usd_sha256')
    require(isinstance(ah, str) and re.fullmatch('[a-fA-F0-9]{64}', ah), 'USD SHA-256을 확인해주세요.', 'asset_hash')
    require(type(meta.get('video_fps')) is int and 1 <= meta['video_fps'] <= 1000
            and meta.get('video_status') in ('not_requested', 'pending', 'bake_failed', 'render_failed', 'frames_ready'),
            '영상 상태 또는 FPS가 잘못됐습니다.', 'invalid_video')
    m = meta.get('metrics')
    require(isinstance(m, dict) and isinstance(meta.get('joints'), list), '지표·관절 목록을 확인해주세요.')
    config = dict(kind=kind, condition=meta['condition'])
    unit = 'none'
    if test == 'joint':
        unit = m.get('unit')
        require(unit in ('mm', 'deg'), '관절 단위는 mm 또는 deg입니다.', 'metric_or_unit')
        require(m.get('side') in ('low', 'high') and seed == 0 and not meta['joints']
                and meta['condition'] == f"{m.get('joint')}_{m['side']}" + ('_contact' if m.get('contact') else ''),
                '관절·방향·접촉 조건 또는 시드가 다릅니다.', 'metadata_mismatch')
    rules = rules_for(test, kind, unit)
    metrics = list(metric_rows(meta, rules))
    if test != 'joint':
        require(m['duration_s'] >= 0 and (m.get('settle_time_s') is None
                or 0 <= m['settle_time_s'] <= m['duration_s']), '정지 시각이 실행 범위 밖입니다.')
    if test == 'joint':
        config.update({key: m[key] for key in ('joint', 'side', 'contact', 'unit', 'goal', 'start', 'limited')})
    warnings = ['공통규약 해시·반복 번호·엔진 이미지 지문 미확인. 배치는 namespace로 구분합니다.']
    if engine == 'ovphysx-cpu':
        require(meta['video_status'] in ('not_requested', 'bake_failed'), 'CPU 실행은 촬영하지 않습니다.', 'invalid_video')
        warnings.append('CPU PhysX 예비 실행입니다. Isaac Sim 실행과 별도로 검토해주세요.')
    if extra_source:
        from .extra_transfer import check_references
        config['extra_manifest'], files = check_references(path, manifest, extra_source, meta)
        warnings.append('MinIO 참조 원본은 전송 도구에서 대조합니다. 서버 검증은 전송 파일과 명세에 한정합니다.')
    else:
        require('extra_manifest.json' not in files, 'MinIO 명세는 전송 도구에서 생성합니다.')
    if kind == 'parts':
        require('poses.npz' in files, 'poses.npz가 없습니다.', 'missing_file')
        require(not files.intersection({'nodes.npz', 'soft_steps.csv'}) and 'soft_diagnostics' not in meta,
                '강체와 연체 파일이 섞였습니다.', 'mixed_run')
        validate_part_metadata(meta, config)
        if test in ('incline', 'spin'):
            validate_motion(meta, config, warnings)
        frames = meta['video_frames'] if extra_source else validate_parts(path, meta, config)
    else:
        require('poses.npz' not in files and not meta['joints'], '연체와 강체 기록이 섞였습니다.', 'mixed_run')
        require('nodes.npz' in files or meta['video_status'] == 'bake_failed', 'nodes.npz가 없습니다.', 'missing_file')
        frames = validate_soft(path, meta, config, warnings)
    validate_video(path, meta, files, frames, warnings, referenced=bool(extra_source))
    source = unicodedata.normalize('NFC', f"{test}/{meta['asset_id']}/{meta['condition']}_seed{seed}")
    scope = config.get('measurement_scope', unit)
    simulator = 'ovphysx-cpu' if engine == 'ovphysx-cpu' else 'Isaac Sim'
    return Bundle(path, sha256, manifest, source, meta['asset_id'], ah.lower(), seed, test, status,
                  meta, config, metrics, warnings, meta['condition'], f'isaac-extra-v1-{kind}-{scope}',
                  rules, {}, simulator, version, None)
