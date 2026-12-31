"""Validate an authenticated storage client's MinIO references without fetching user URLs."""
from pathlib import PurePosixPath
import re

from .bundle import fail, read_json

TRANSFER = {'result.json', 'extra_manifest.json', 'clip_visual.mp4'}
REFERENCED = {'result.json', 'clip_visual.mp4', 'nodes.npz', 'poses.npz', 'replay.usdc',
              'scene.usda', 'soft_steps.csv', 'video_error.txt'}


def check(condition, message):
    if not condition:
        fail('invalid_extra_manifest', message)


def upload_source(folder, label, namespace):
    """Do not persist raw replay arrays even as rejected uploads."""
    files = [f for f in folder.rglob('*') if f.is_file()]
    reserved = namespace.startswith('isaac_extra-') or label.startswith('upload:results/isaac_extra-')
    if not reserved and not any(f.name in {'result.json', 'extra_manifest.json', 'poses.npz', 'nodes.npz'}
                                for f in files):
        return None
    names = {p.relative_to(folder).as_posix() for p in files}
    check({'result.json', 'extra_manifest.json'} <= names <= TRANSFER,
          '추가 검사는 결과 요약, MinIO 명세와 영상만 전송합니다.')
    check((folder/'extra_manifest.json').stat().st_size <= 32 * 1024 and
          (folder/'result.json').stat().st_size <= 8 * 1024 * 1024, '추가 검사 명세 또는 요약이 너무 큽니다.')
    source = label.removeprefix('upload:')
    parts = source.split('/')
    check(re.fullmatch(r'isaac_extra-[A-Za-z0-9][A-Za-z0-9_.-]*', namespace)
          and len(parts) in (5, 6) and parts[:2] == ['results', namespace]
          and (len(parts) == 5 or parts[2] == parts[-2])
          and all(p and p not in ('.', '..') and '\\' not in p for p in parts),
          'MinIO 경로와 실행 묶음 이름을 확인해주세요.')
    return source


def check_references(path, manifest, source, meta):
    index = read_json(path/'extra_manifest.json')
    check(set(index) == {'schema_version', 'source', 'files'} and type(index['schema_version']) is int
          and index['schema_version'] == 1 and index['source'] == source, '전송 경로와 명세가 다릅니다.')
    entries = index['files']
    check(isinstance(entries, list) and 0 < len(entries) <= len(REFERENCED), '원격 파일 목록이 잘못됐습니다.')
    files = {}
    for f in entries:
        check(isinstance(f, dict) and set(f) == {'path', 'bytes', 'sha256'} and isinstance(f['path'], str),
              '원격 파일 명세 필드를 확인해주세요.')
        name = PurePosixPath(f['path']).name
        check(name in REFERENCED and f['path'] == source + '/' + name and name not in files
              and type(f['bytes']) is int and 0 < f['bytes'] <= 2**63-1 and isinstance(f['sha256'], str)
              and re.fullmatch('[0-9a-f]{64}', f['sha256']), '원격 파일 경로, 크기 또는 해시가 잘못됐습니다.')
        files[name] = f
    local = {entry['path']: entry for entry in manifest if entry['path'] != 'extra_manifest.json'}
    check(set(local) == files.keys() & TRANSFER, '전송된 결과와 영상 목록이 다릅니다.')
    for name, item in local.items():
        check(all(files[name][k] == item[k] for k in ('bytes', 'sha256')), '전송 파일의 크기 또는 해시가 다릅니다.')
    check(('soft_steps.csv' in files) == ('soft_diagnostics' in meta), '연체 진단과 시계열 명세가 다릅니다.')
    if meta['video_status'] == 'frames_ready':
        check({'clip_visual.mp4', 'replay.usdc'} <= files.keys(), '프레임 생성 후 인코딩과 재생 파일을 확인해주세요.')
    return index, set(files)
