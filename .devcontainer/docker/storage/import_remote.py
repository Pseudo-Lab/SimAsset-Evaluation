"""Send local run folders to the review server, which imports them into its database.

    import PATH [--namespace N] [--origin O] [--dry-run]

PATH is relative to the results folder (review/evidence). Every folder below it that holds
summary.csv, meta.json, result.json or an extra run error is one run. The server validates and stores each run, including
videos, so nothing has to be imported from the server computer. Under results/<harness>/
the namespace defaults to <harness>.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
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


def send(base: str, auth: str, folder: Path, rel: str, namespace: str, origin: str) -> dict:
    with tempfile.TemporaryFile() as f:
        with tarfile.open(fileobj=f, mode='w') as tar:
            for p in sorted(folder.rglob('*')):
                if p.is_symlink():
                    return {'status': 'rejected', 'message': f'심볼릭 링크가 있습니다: {p.name}'}
                if p.is_file() and p.name != '.DS_Store':
                    tar.add(p, arcname=p.relative_to(folder).as_posix(), recursive=False)
        size = f.tell()
        f.seek(0)
        query = urllib.parse.urlencode({'source': rel, 'namespace': namespace, 'origin': origin})
        request = urllib.request.Request(f'{base}/api/imports?{query}', data=f, method='POST', headers={
            'Authorization': auth, 'Content-Type': 'application/x-tar', 'Content-Length': str(size)})
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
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
    parser.add_argument('--dry-run', action='store_true', help='보낼 실행을 세기만 합니다')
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
