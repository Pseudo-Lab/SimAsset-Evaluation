"""Send local run folders to the review server, which imports them into its database.

    import PATH [--namespace N] [--origin O] [--dry-run]

PATH is relative to the results folder (review/evidence). Every folder below it that holds
summary.csv, meta.json, result.json or an extra run error is one run.
Under results/<harness>/ the namespace defaults to <harness>. For isaac_extra-* it
must match. Verify MinIO bytes before sending only the result, clip and manifest.
"""
from __future__ import annotations

import argparse
import base64
from functools import lru_cache
import hashlib
from io import BytesIO
import json
import os
import re
import sys
import tarfile
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DATA = Path(os.environ.get('STORAGE_DATA', '/data'))
SETTINGS = Path(os.environ.get('STORAGE_SETTINGS', '/config/project-settings'))
KEYS = ('PUBLIC_HOST', 'PUBLIC_REVIEW_PORT', 'REVIEW_AUTH_USER', 'REVIEW_AUTH_PASSWORD')
MARKERS = {'summary.csv', 'meta.json', 'result.json', 'error.txt', 'soft_steps.csv', 'poses.npz', 'nodes.npz'}


EXTRA_PREFIX = 'isaac_extra-'
EXTRA_MARKERS = {'result.json', 'extra_manifest.json', 'poses.npz', 'nodes.npz', 'soft_steps.csv'}
EXTRA_FILES = (EXTRA_MARKERS - {'extra_manifest.json'}) | {
    'clip_visual.mp4', 'replay.usdc', 'scene.usda', 'video_error.txt'}
UPLOAD_LIMIT = 256 * 1024 * 1024
BATCH_WARNING = 26_000_000_000


def read_settings(path: Path) -> dict:
    """Same KEY=VALUE rules as setup_minio.read_minio_settings, for the review login only."""
    found = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = (part.strip() for part in line.split('=', 1))
        if name not in KEYS:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        else:
            value = value.split(' #', 1)[0].strip()
        found[name] = value
    missing = [k for k in KEYS if not found.get(k)]
    if missing:
        sys.exit(f'설정에 값이 없습니다: {", ".join(missing)}')
    return found


def run_folders(root: Path) -> list[Path]:
    return sorted({p.parent for p in root.rglob('*') if p.name in MARKERS and p.is_file()})


def namespace_for(rel: str) -> str | None:
    parts = rel.split('/')
    return parts[1] if len(parts) > 1 and parts[0] == 'results' else None


@lru_cache(maxsize=1)
def minio_reader():
    # storage.sh runs python -I. Use the same mounted helpers and SDK as sync.py.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from setup_minio import endpoint, read_minio_settings
    from minio import Minio

    settings = read_minio_settings(SETTINGS)
    os.environ['MINIO_ENDPOINT'] = settings['MINIO_ENDPOINT']
    host, secure = endpoint()
    return (Minio(host, settings['MINIO_ACCESS_KEY'], settings['MINIO_SECRET_KEY'], secure=secure),
            settings['MINIO_BUCKET'])


def is_extra(folder, rel, namespace):
    return (namespace.startswith(EXTRA_PREFIX) or (namespace_for(rel) or '').startswith(EXTRA_PREFIX)
            or any((folder/name).exists() for name in EXTRA_MARKERS))


def manifest_bytes(plan):
    return json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def tar_size(sizes):
    # USTAR: one header and padded payload per member, then two end blocks.
    blocks = 2 + sum(1 + (n + 511) // 512 for n in sizes)
    return ((blocks * 512 + tarfile.RECORDSIZE - 1) // tarfile.RECORDSIZE) * tarfile.RECORDSIZE


def extra_plan(folder, rel, namespace):
    """Offline estimate with fixed-width SHA placeholders. Never sent as-is."""
    parts = rel.split('/')
    if (len(parts) not in (5, 6) or namespace_for(rel) != namespace
            or not re.fullmatch(r'isaac_extra-[A-Za-z0-9][A-Za-z0-9_.-]*', namespace)
            or any(p in ('', '.', '..') or '\\' in p for p in parts)
            or (len(parts) == 6 and parts[2] != parts[-2])):
        raise ValueError('추가 검사는 results/isaac_extra-<묶음>/ 아래에서 묶음과 같은 namespace로 등록합니다.')
    if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob('*')):
        raise ValueError('추가 검사 폴더에 심볼릭 링크가 있습니다.')
    names = {p.name for p in folder.iterdir() if p.is_file()}
    if 'result.json' not in names or names & {'meta.json', 'summary.csv', 'error.txt', 'extra_manifest.json'}:
        raise ValueError('원본 result.json이 누락되거나 다른 실행·기존 명세와 섞였습니다.')
    files = [{'path': f'{rel}/{name}', 'bytes': (folder/name).stat().st_size, 'sha256': '0'*64}
             for name in sorted(names & EXTRA_FILES)]
    plan = dict(schema_version=1, source=rel, files=files)
    manifest_size = len(manifest_bytes(plan))
    if any(item['bytes'] <= 0 for item in files):
        raise ValueError('크기가 0인 추가 검사 파일이 있습니다.')
    if manifest_size > 32 * 1024 or (folder/'result.json').stat().st_size > 8 * 1024 * 1024:
        raise ValueError('추가 검사 명세 또는 요약이 너무 큽니다.')
    size = tar_size([manifest_size] + [item['bytes'] for item in files
                                      if item['path'].endswith(('/result.json', '/clip_visual.mp4'))])
    if size > UPLOAD_LIMIT:
        raise ValueError(f'실행 한 건의 전송 크기가 256 MiB를 초과했습니다 ({size} bytes).')
    raw = (folder/'result.json').read_bytes()
    doc = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(doc, dict) or doc.get('engine') not in ('isaac_sim', 'ovphysx-cpu'):
        raise ValueError('추가 검사 result.json과 실행 엔진을 확인해주세요.')
    kind = doc.get('kind')
    if doc['engine'] == 'ovphysx-cpu' and (kind != 'parts' or doc.get('video_status') not in ('not_requested', 'bake_failed')):
        raise ValueError('CPU 예비 실행은 촬영하지 않은 복수 강체만 지원합니다.')
    expected = f"{doc.get('test')}/{doc.get('asset_id')}/{doc.get('condition')}_seed{doc.get('seed')}"
    tests = ('joint', 'settle', 'drop', 'incline', 'spin') if kind == 'parts' else ('settle', 'drop')
    if (doc.get('test') not in tests or type(doc.get('seed')) is not int
            or '/'.join(parts[-3:]) != unicodedata.normalize('NFC', expected)):
        raise ValueError('검사·에셋·조건·시드와 MinIO 경로가 다릅니다.')
    if kind == 'parts':
        if 'poses.npz' not in names or names & {'nodes.npz', 'soft_steps.csv'}:
            raise ValueError('부품 자세 파일 구성이 다릅니다.')
    elif kind in ('surface', 'volume'):
        if ('poses.npz' in names or ('nodes.npz' not in names and doc.get('video_status') != 'bake_failed')
                or ('soft_diagnostics' in doc) != ('soft_steps.csv' in names)):
            raise ValueError('연체 절점·진단 파일 구성이 다릅니다.')
    else:
        raise ValueError('지원하지 않는 추가 검사 종류입니다.')
    if doc.get('video_status') == 'frames_ready':
        if not {'clip_visual.mp4', 'replay.usdc'} <= names:
            raise ValueError('프레임 생성 후 인코딩한 MP4와 재생 장면이 필요합니다.')
    elif ('clip_visual.mp4' in names or doc.get('video_status') not in
          ('not_requested', 'pending', 'bake_failed', 'render_failed')):
        raise ValueError('영상 파일과 생성 상태가 일치하지 않습니다.')
    return plan, raw, size


def verify_object(client, bucket, record, local_hash, copy_to=None):
    """GET and hash the actual bytes. Object metadata and ETags are not proof."""
    key = record['path']
    digest = hashlib.sha256()
    size = 0
    try:
        response = client.get_object(bucket, key)
        try:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > record['bytes']:
                    break
                digest.update(chunk)
                if copy_to is not None:
                    copy_to.write(chunk)
        finally:
            response.close()
            response.release_conn()
    except Exception as exc:
        # Avoid echoing signed URLs or connection settings from SDK errors.
        raise ValueError(f'MinIO 원본을 읽지 못했습니다 ({type(exc).__name__}): {key}') from None
    if size != record['bytes'] or digest.hexdigest() != local_hash:
        raise ValueError(f'MinIO 원본의 크기 또는 SHA-256이 다릅니다: {key}')
    record['sha256'] = local_hash


def add_bytes(tar, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, BytesIO(data))


def extra_archive(f, folder, rel, namespace):
    plan, raw, expected_size = extra_plan(folder, rel, namespace)
    client, bucket = minio_reader()
    with tempfile.TemporaryFile() as clip:
        for record in plan['files']:
            name = record['path'].rsplit('/', 1)[1]
            if name == 'result.json':
                local_hash = hashlib.sha256(raw).hexdigest()
            else:
                with (folder/name).open('rb') as src:
                    local_hash = hashlib.file_digest(src, 'sha256').hexdigest()
            verify_object(client, bucket, record, local_hash, clip if name == 'clip_visual.mp4' else None)
        # Only immutable bytes from the completed checks enter this allowlisted tar.
        with tarfile.open(fileobj=f, mode='w', format=tarfile.USTAR_FORMAT) as tar:
            add_bytes(tar, 'result.json', raw)
            add_bytes(tar, 'extra_manifest.json', manifest_bytes(plan))
            if clip.tell():
                info = tarfile.TarInfo('clip_visual.mp4')
                info.size = clip.tell()
                clip.seek(0)
                tar.addfile(info, clip)
    if f.tell() != expected_size or f.tell() > UPLOAD_LIMIT:
        raise ValueError('전송 묶음의 크기가 사전 점검과 다릅니다.')


def send(base: str, auth: str, folder: Path, rel: str, namespace: str, origin: str) -> dict:
    extra = is_extra(folder, rel, namespace)
    with tempfile.TemporaryFile() as f:
        if extra:
            try:
                extra_archive(f, folder, rel, namespace)
            except (OSError, ValueError) as error:
                return {'status': 'rejected', 'message': str(error)}
        else:
            with tarfile.open(fileobj=f, mode='w') as tar:
                for p in sorted(folder.rglob('*')):
                    if p.is_symlink():
                        return {'status': 'rejected', 'message': f'심볼릭 링크가 있습니다: {p.name}'}
                    if p.name in EXTRA_MARKERS:
                        return {'status': 'rejected', 'message': '다른 검사 하위에 추가 검사 파일이 있습니다.'}
                    if p.is_file() and p.name != '.DS_Store':
                        tar.add(p, arcname=p.relative_to(folder).as_posix(), recursive=False)
        size = f.tell()
        f.seek(0)
        query = urllib.parse.urlencode({'source': rel, 'namespace': namespace, 'origin': origin})
        request = urllib.request.Request(f'{base}/api/imports?{query}', data=f, method='POST', headers={
            'Authorization': auth, 'Content-Type': 'application/x-tar', 'Content-Length': str(size)})
        try:
            with urllib.request.urlopen(request, timeout=120 if extra else 300) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sys.exit('로그인에 실패했습니다. REVIEW_AUTH_USER와 REVIEW_AUTH_PASSWORD를 확인해주세요.')
            detail = e.read(2000).decode('utf-8', 'replace')
            return {'status': 'rejected', 'message': f'HTTP {e.code} {detail}'}


def main():
    parser = argparse.ArgumentParser(prog='storage.sh import', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('path', help='결과 폴더 (review/evidence 기준). 예: results/simasset_env_v4.2/drop')
    parser.add_argument('--namespace', help='results/<하네스>/ 아래가 아니면 필요합니다')
    parser.add_argument('--origin', default='team_shared', choices=['team_shared', 'local_reproduction'])
    parser.add_argument('--dry-run', action='store_true', help='전송 없이 실행 수와 추가 검사 전송량을 확인합니다')
    args = parser.parse_args()
    data = DATA.resolve()
    root = (DATA / args.path).resolve()
    if not root.is_relative_to(data) or not root.is_dir():
        sys.exit(f'결과 폴더가 없습니다: {args.path}')
    rel_root = unicodedata.normalize('NFC', root.relative_to(data).as_posix())
    namespace = args.namespace or namespace_for(rel_root)
    if not namespace:
        sys.exit('results/<하네스>/ 아래 폴더를 지정하거나 --namespace를 적어주세요.')
    folders = run_folders(root)
    print(f'실행 {len(folders)}건 · namespace {namespace} · origin {args.origin}', flush=True)
    if not folders:
        sys.exit(2)
    if args.dry_run:
        total = rejected = 0
        for folder in folders:
            rel = unicodedata.normalize('NFC', folder.relative_to(data).as_posix())
            if is_extra(folder, rel, namespace):
                try:
                    _, _, size = extra_plan(folder, rel, namespace)
                except (ValueError, OSError) as error:
                    rejected += 1
                    print(f'  rejected: {rel} ({error})')
                    continue
                print(f'  {rel}: {size:,} bytes')
                total += size
        if total or rejected:
            print(f'추가 검사 전송 예정 합계 {total:,} bytes · 제외 {rejected}건 · MinIO 미검증')
            if total >= BATCH_WARNING:
                print('경고: 추가 검사 전송량이 26 GB 이상입니다.')
        if rejected:
            sys.exit(2)
        return
    settings = read_settings(SETTINGS)
    base = f"http://{settings['PUBLIC_HOST']}:{settings['PUBLIC_REVIEW_PORT']}"
    login = f"{settings['REVIEW_AUTH_USER']}:{settings['REVIEW_AUTH_PASSWORD']}"
    auth = 'Basic ' + base64.b64encode(login.encode()).decode()
    counts: dict[str, int] = {}
    for i, folder in enumerate(folders, 1):
        rel = unicodedata.normalize('NFC', folder.relative_to(data).as_posix())
        try:
            result = send(base, auth, folder, rel, namespace, args.origin)
        except OSError as e:
            sys.exit(f'{rel}에서 서버 연결이 끊겼습니다 ({getattr(e, "reason", e)}). 앞의 {i - 1}건은 '
                     '보냈습니다. 다시 실행하면 이미 등록한 실행은 duplicate로 나옵니다.')
        status = result['status']
        counts[status] = counts.get(status, 0) + 1
        if status not in ('imported', 'duplicate'):
            print(f"  {status}: {rel} ({result.get('message', '')})", flush=True)
        if i % 50 == 0 or i == len(folders):
            print(f'  {i}/{len(folders)}', flush=True)
    print('결과:', ', '.join(f'{k} {v}' for k, v in sorted(counts.items())))
    sys.exit(0 if set(counts) <= {'imported', 'duplicate'} else 2)


if __name__ == '__main__':
    main()
