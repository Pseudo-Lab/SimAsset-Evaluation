from pathlib import Path
import sys
from urllib.error import HTTPError
from uuid import uuid4

import pytest

from simasset_review import run_preflight as pre

PLAN = Path(__file__).resolve().parents[1] / 'examples/run-preflight.csv'


@pytest.fixture
def data():
    row, = pre.read_plan(PLAN)
    row['videos'] = ['sample.mp4']
    video = dict(filename='sample.mp4', artifact_id=str(uuid4()), artifact_type='video', size_bytes=12, sha256='a'*64)
    detail = dict(row, run_id=str(uuid4()), config={'condition': 'base'}, source_status='ok',
                  execution_status='completed', artifacts=[video], variant_id=str(uuid4()))
    return row, detail


def inspect(row, detail, video=(12, 'a'*64)):
    def get(path):
        if path == '/api/runs?asset=guide-cube&offset=0':
            return [detail]
        if path == '/api/runs/' + detail['run_id']:
            return detail
        assert path == '/api/artifacts/' + detail['artifacts'][0]['artifact_id']
        if video is None:
            raise HTTPError(path, 404, 'gone', {}, None)
        return video
    return pre.check([row], get)


def test_success_and_distinct_conditions(data):
    row, detail = data
    assert inspect(row, detail)['verified_videos'] == 1
    assert inspect(row, detail)['passed'] == 1
    for key, value in [('seed', 1), ('condition', 'yaw90'), ('engine', 'isaac_sim'), ('repeat', 1),
                       ('source_namespace', 'alternate'), ('engine_variant', 'native'), ('test_type', 'drop')]:
        assert inspect(row, dict(detail, **{key: value}))['problems'] == {'missing': 1}


def test_duplicate_never_selects_one_arbitrarily(data):
    row, detail = data
    report = pre.check([row], lambda path: [detail, dict(detail, run_id=str(uuid4()))])
    assert report['problems'] == {'duplicate': 1}
    assert report['verified_videos'] == 0


def test_mismatches_and_errors(data):
    row, detail = data
    detail.update(asset_version='other', origin='other', execution_status='failed', artifacts=[])
    detail['config']['common_hash'] = 'different'
    assert inspect(row, detail)['problems'] == {
        'missing_video:sample.mp4': 1, 'protocol_mismatch': 1, 'execution_failed': 1,
        'asset_hash_mismatch': 1, 'origin_mismatch': 1}
    detail['config']['condition'] = 'other'
    assert inspect(row, detail)['problems'] == {'detail_mismatch': 1}


@pytest.mark.parametrize('video', [None, (12, 'b'*64), (0, 'a'*64)])
def test_video_issues(data, video):
    issue = 'unreadable_video' if video is None else 'video_mismatch'
    assert inspect(*data, video)['problems'] == {issue + ':sample.mp4': 1}


def test_duplicate_plan(tmp_path):
    path = tmp_path / 'plan.csv'
    path.write_text(PLAN.read_text() + PLAN.read_text().splitlines(True)[1])
    with pytest.raises(ValueError):
        pre.read_plan(path)


@pytest.mark.parametrize('url', ['http://example.org', 'https://user:pass@example.org', 'https://example.org/path'])
def test_no_plaintext_or_embedded_auth(url):
    with pytest.raises(ValueError):
        pre.client(url, False)


def test_redirect_and_error_output(monkeypatch, capsys):
    assert pre.NoRedirect().redirect_request(None) is None
    monkeypatch.setenv('REVIEW_AUTH_PASSWORD', 'sensitive')
    monkeypatch.delenv('REVIEW_AUTH_USER', raising=False)
    monkeypatch.setattr(sys, 'argv', ['tool', str(PLAN), '--url', 'https://example.org', '--auth'])
    assert pre.main() == 2
    output = capsys.readouterr()
    assert not output.out and 'sensitive' not in output.err and 'example.org' not in output.err
