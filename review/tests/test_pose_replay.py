import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from simasset_review.api import create_app
from simasset_review.batch import audit
from simasset_review.bundle import InvalidBundle, media_type
from simasset_review.cli import main
from simasset_review.db import Settings
from simasset_review.prepare_replay import prepare
from test_isaac_bundle import write_run, change_meta, read_bundle
from test_video_fps import mp4


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checksums(root):
    paths = sorted(p for p in root.rglob('*') if p.is_file() and p.name != 'SHA256SUMS')
    (root/'SHA256SUMS').write_text(''.join(f'{sha(p)}  {p.relative_to(root)}\n' for p in paths))


@pytest.fixture
def pair(tmp_path, monkeypatch):
    root = tmp_path/'backup'
    source = write_run(root/'off')
    replay = root/'on'/source.relative_to(root/'off')
    (replay/'frames_visual').mkdir(parents=True)
    (source/'body_poses.npz').write_bytes(b'fixture pose bytes')
    pose_sha = sha(source/'body_poses.npz')
    change_meta(source, n_steps=2, video_frames=0, body_prim='/World/body',
                body_poses=dict(file='body_poses.npz', sha256=pose_sha))
    run_id = json.loads((source/'meta.json').read_text())['run_id']
    trace = dict(kind='derived_pose_replay', source_run_id=run_id, source_pose_sha256=pose_sha,
                 source_body_prim='/World/body', fps=500, video_frames=2,
                 frames=[dict(frame=0, sample=0, t_s=0), dict(frame=1, sample=1, t_s=.002)])
    (replay/'replay.json').write_text(json.dumps(trace))
    for i in range(2):
        (replay/'frames_visual'/f'{i:05d}.png').write_bytes(bytes([i]))
    checksums(root)
    (replay/'clip_visual.mp4').write_bytes(b'unverified video, not part of the backup')
    monkeypatch.setattr('simasset_review.prepare_replay._encode',
                        lambda frames, fps, video: video.write_bytes(mp4(fps, 1, 2)))
    return root, source.relative_to(root).as_posix(), replay.relative_to(root).as_posix()


def test_prepare_cli_preserves_physics_and_replay_and_adds_only_one_run(pair, tmp_path, monkeypatch, capsys):
    root, physical, replay = pair
    destination = tmp_path/'prepared'
    before = {p: sha(p) for p in root.rglob('*') if p.is_file()}
    monkeypatch.setattr('simasset_review.cli.Settings.load', lambda: pytest.fail('DB access'))
    monkeypatch.setattr(sys, 'argv', ['simasset-review', 'prepare-replay', str(root), str(destination),
                                     '--pair', physical, replay])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result['valid_count'] == 1 and result['records'][0]['derived_pose_replay']
    assert {p: sha(p) for p in root.rglob('*') if p.is_file()} == before
    prepared = destination/Path(physical).relative_to('off')
    original = read_bundle(root/physical, tmp_path/'store')
    copied = read_bundle(prepared, tmp_path/'store')
    assert copied.source_id == original.source_id
    assert (copied.meta, copied.config, copied.metrics) == (original.meta, original.config, original.metrics)
    assert (prepared/'replay.json').read_bytes() == (root/replay/'replay.json').read_bytes()
    assert (prepared/'clip_visual.mp4').read_bytes() == mp4(500, 1, 2)
    assert not (prepared/'frames_visual').exists()
    assert any(row.get('code') == 'conflicting_run' for row in audit(tmp_path)['records'])
    with pytest.raises(InvalidBundle, match='새 출력'):
        prepare(root, destination, [(physical, replay)])


@pytest.mark.parametrize('field, value', [
    ('source_run_id', 'other-run'), ('source_pose_sha256', '0'*64), ('source_body_prim', '/other'),
    ('kind', 'capture'), ('video_frames', 1), ('fps', 60),
    ('frames', [dict(frame=0, sample=0, t_s=0), dict(frame=1, sample=0, t_s=0)]),
    ('frames', [dict(frame=0, sample=0, t_s=0), dict(frame=1, sample=1, t_s=.001)]),
])
def test_inconsistent_replay_rejected_even_with_updated_archive_checksums(pair, tmp_path, field, value):
    root, physical, replay = pair
    path = root/replay/'replay.json'
    path.write_text(json.dumps(json.loads(path.read_text()) | {field: value}))
    checksums(root)
    with pytest.raises(InvalidBundle, match='재생'):
        prepare(root, tmp_path/'prepared', [(physical, replay)])
    assert not (tmp_path/'prepared').exists()


@pytest.mark.parametrize('file', ['body_poses.npz', 'timeseries.csv', 'replay.json', 'frames_visual/00001.png'])
def test_tampered_backup_rejected_before_publishing(pair, tmp_path, file):
    root, physical, replay = pair
    path = root/(physical if file in ('body_poses.npz', 'timeseries.csv') else replay)/file
    path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(InvalidBundle, match='SHA-256'):
        prepare(root, tmp_path/'prepared', [(physical, replay)])
    assert not (tmp_path/'prepared').exists()


@pytest.mark.parametrize('file', ['clip_visual.mp4', 'body_poses.npz', 'replay.json', 'replay_provenance.json'])
def test_normal_audit_rejects_swapped_or_missing_evidence(pair, tmp_path, file):
    root, physical, replay = pair
    dest = tmp_path/'prepared'
    prepare(root, dest, [(physical, replay)])
    run = dest/Path(physical).relative_to('off')
    if file.endswith('.json'):
        (run/file).unlink()
    else:
        (run/file).write_bytes(b'different evidence')
    assert audit(dest)['records'][0]['code'] == 'invalid_pose_replay'


def test_unmarked_copy_of_video_cannot_bypass_provenance(pair):
    root, physical, replay = pair
    (root/physical/'clip_visual.mp4').write_bytes(mp4(500, 1, 2))
    assert audit(root/physical)['records'][0]['code'] == 'invalid_pose_replay'


def test_wrong_frame_count_and_duplicate_pairs_do_not_publish(pair, tmp_path, monkeypatch):
    root, physical, replay = pair
    destination = tmp_path/'prepared'
    with pytest.raises(InvalidBundle, match='두 번'):
        prepare(root, destination, [(physical, replay)]*2)
    assert not destination.exists()
    monkeypatch.setattr('simasset_review.prepare_replay._encode',
                        lambda frames, fps, video: video.write_bytes(mp4(fps, 1, 1)))
    with pytest.raises(InvalidBundle, match='FPS'):
        prepare(root, destination, [(physical, replay)])
    assert not destination.exists()


@pytest.mark.parametrize('derived', [True, False])
def test_run_api_marks_only_derived_video(pair, tmp_path, monkeypatch, derived):
    root, physical, replay = pair
    source = root/physical
    if derived:
        prepare(root, tmp_path/'prepared', [(physical, replay)])
        source = tmp_path/'prepared'/Path(physical).relative_to('off')
    else:
        change_meta(source, video_frames=2)
        (source/'clip_visual.mp4').write_bytes(mp4(500, 1, 2))
    bundle = read_bundle(source, tmp_path/'objects')
    run_id = uuid4()
    run = dict(run_id=run_id, simulator=bundle.simulator, raw_meta=bundle.meta, variant_id=uuid4(),
               repeat_index=bundle.repeat_index, source_manifest=bundle.manifest)
    artifacts = [dict(filename=item['path'], mime_type=media_type(item['path'])[1],
                      storage_uri=str(bundle.path/item['path'])) for item in bundle.manifest]
    settings = Settings(tmp_path, '')
    connection = MagicMock()
    result = connection.__enter__.return_value.execute.return_value
    result.fetchone.return_value = run
    result.fetchall.side_effect = [[], artifacts, []]
    monkeypatch.setattr(settings, 'connect', lambda: connection)
    monkeypatch.setattr('simasset_review.db.asset_review', lambda conn, variant: {'summary': None})
    with TestClient(create_app(settings)) as client:
        detail = client.get(f'/api/runs/{run_id}').json()
    assert detail['derived_pose_replay'] is derived
    assert detail['raw_meta'] == bundle.meta
    clip = next(item for item in detail['artifacts'] if item['filename'] == 'clip_visual.mp4')
    assert clip['derived_pose_replay'] is derived and clip['fps'] == 500
    assert all('storage_uri' not in item for item in detail['artifacts'])
