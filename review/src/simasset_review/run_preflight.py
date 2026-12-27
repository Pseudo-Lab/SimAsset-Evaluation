"""Check selected run slots and saved videos against a read-only review API."""
import argparse
import base64
from collections import Counter, defaultdict
import csv
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from uuid import UUID


KEY = ('engine', 'asset', 'source_namespace', 'test_type', 'condition', 'seed', 'engine_variant', 'repeat')
FIELDS = [*KEY, 'asset_version', 'common_version', 'common_hash', 'videos', 'origin']


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def client(url, auth):
    parts = urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.path not in ('', '/')
            or parts.query or parts.fragment or parts.port == 0
            or not (parts.scheme == 'https' or
                    (parts.scheme == 'http' and parts.hostname in ('127.0.0.1', '::1')))):
        raise ValueError('review URL')
    headers = {}
    if auth:
        user, password = (os.getenv('REVIEW_AUTH_' + key) for key in ('USER', 'PASSWORD'))
        if not user or not password or ':' in user:
            raise ValueError('credentials')
        token = base64.b64encode(f'{user}:{password}'.encode()).decode()
        headers['Authorization'] = 'Basic ' + token
    opener = build_opener(ProxyHandler({}), NoRedirect())

    def get(path):
        request = Request(url.rstrip('/') + path, headers=headers, method='GET')
        with opener.open(request, timeout=30) as response:
            if response.status != 200:
                raise ValueError('HTTP status')
            if not path.startswith('/api/artifacts/'):
                return json.load(response)
            digest = hashlib.sha256()
            size = 0
            while chunk := response.read(256 * 1024):
                size += len(chunk)
                digest.update(chunk)
            return size, digest.hexdigest()
    return get


def slot(row):
    return tuple(row[k] for k in KEY)


def read_plan(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIELDS:
            raise ValueError('columns')
        plan = list(reader)
    if not plan:
        raise ValueError('empty plan')
    seen = set()
    for row in plan:
        if None in row or any(v is None or v.strip() != v for v in row.values()):
            raise ValueError('fields')
        if not all(row[k] for k in (*KEY[:6], 'origin')) or row['engine'] not in ('isaac_sim', 'mujoco'):
            raise ValueError('required fields')
        row['seed'] = int(row['seed'])
        row['repeat'] = int(row['repeat']) if row['repeat'] else None
        row['engine_variant'] = row['engine_variant'] or None
        row['videos'] = row['videos'].split('|') if row['videos'] else []
        if (any(not name.endswith('.mp4') for name in row['videos'])
                or len(set(row['videos'])) != len(row['videos'])
                or slot(row) in seen):
            raise ValueError('duplicate slot or invalid videos')
        seen.add(slot(row))
    return plan


def inspect(plan, matches, get):
    issues, verified = [], []
    ids = [str(UUID(row['run_id'])) for row in matches]
    out = {'expected': plan, 'run_ids': ids, 'issues': issues, 'verified_videos': verified}
    if len(ids) != 1:
        issues.append('duplicate' if ids else 'missing')
        return out
    detail = get('/api/runs/' + ids[0])
    config = detail['config']
    if detail['run_id'] != ids[0] or slot(dict(detail, condition=config.get('condition'))) != slot(plan):
        issues.append('detail_mismatch')
        return out
    if detail['execution_status'] != 'completed':
        issues.append('execution_' + detail['execution_status'])
    if detail['origin'] != plan['origin']:
        issues.append('origin_mismatch')
    if not detail['asset_version'] or (plan['asset_version'] and plan['asset_version'] != detail['asset_version']):
        issues.append('asset_hash_mismatch')
    if any((config.get(k) or '') != plan[k] for k in ('common_version', 'common_hash')):
        issues.append('protocol_mismatch')
    out.update(asset_hash=detail['asset_version'], variant_id=detail['variant_id'],
               source_status=detail['source_status'], pose_replay=detail.get('derived_pose_replay'))
    videos = [a for a in detail['artifacts'] if a['artifact_type'] == 'video']
    names = {a['filename'] for a in videos}
    issues.extend('missing_video:' + name for name in sorted(set(plan['videos']) - names))
    if len(names) != len(videos):
        issues.append('duplicate_video')
    for video in videos:
        name = video['filename']
        try:
            size, digest = get('/api/artifacts/' + str(UUID(video['artifact_id'])))
        except HTTPError as exc:
            if exc.code not in (404, 409, 410):
                raise
            issues.append('unreadable_video:' + name)
            continue
        if not size or size != video['size_bytes'] or digest != video['sha256']:
            issues.append('video_mismatch:' + name)
        else:
            verified.append(name)
    return out


def check(plan, get):
    slots = defaultdict(list)
    for name in sorted({row['asset'] for row in plan}):
        offset = 0
        seen = set()
        while True:
            page = get('/api/runs?' + urlencode({'asset': name, 'offset': offset}))
            for row in page:
                if row['asset'] != name or row['run_id'] in seen:
                    raise ValueError('inconsistent listing')
                seen.add(row['run_id'])
                slots[slot(row)].append(row)
            if len(page) < 1000:
                break
            offset += len(page)
    rows = [inspect(p, slots[slot(p)], get) for p in plan]
    return {'expected': len(plan), 'passed': sum(not r['issues'] for r in rows),
            'verified_videos': sum(len(r['verified_videos']) for r in rows),
            'problems': dict(Counter(i for r in rows for i in r['issues'])), 'results': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('--url', required=True, help='HTTPS origin or HTTP loopback')
    parser.add_argument('--auth', action='store_true', help='Use REVIEW_AUTH_USER and REVIEW_AUTH_PASSWORD')
    args = parser.parse_args()
    try:
        report = check(read_plan(args.plan), client(args.url, args.auth))
    except HTTPError as exc:
        print(f'검토 API 응답 오류 HTTP {exc.code}', file=sys.stderr)
        return 2
    except (ValueError, TypeError, KeyError, OSError, HTTPException, URLError, csv.Error, AttributeError) as exc:
        print(f'계획, 연결 또는 응답 형식을 확인하세요 ({type(exc).__name__}).', file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report['passed'] != report['expected'])


if __name__ == '__main__':
    raise SystemExit(main())
