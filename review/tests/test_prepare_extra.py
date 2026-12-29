"""Staging never alters a producer backup or raises the per-run upload limit."""
import pytest

from simasset_review.bundle import InvalidBundle
from simasset_review.prepare_extra import prepare_extra
from test_extra_bundle import make_run
from test_video_fps import mp4


def test_frames_are_excluded_only_from_a_new_validated_copy(tmp_path):
    root, dest = tmp_path/'source', tmp_path/'batch'
    run = make_run(root, video='frames_ready')
    (run/'replay.usdc').write_bytes(b'replay')
    (run/'clip_visual.mp4').write_bytes(mp4(60, 1, 1))
    frames = run/'frames_visual'
    frames.mkdir()
    (frames/'00000.png').write_bytes(b'frame')
    (run/'review.png').write_bytes(b'evidence')
    report = prepare_extra(root, dest)
    assert report['valid_count'] == 1 and report['skipped_png'] == 1
    assert (frames/'00000.png').read_bytes() == b'frame'
    staged = dest/run.relative_to(root)
    assert not (staged/'frames_visual').exists()
    for file in run.iterdir():
        if file.is_file():
            assert (staged/file.name).read_bytes() == file.read_bytes()
    with pytest.raises(InvalidBundle):
        prepare_extra(root, dest)
    with pytest.raises(InvalidBundle):
        prepare_extra(root, root/'child')


def test_missing_or_mistimed_clip_leaves_no_staged_directory(tmp_path):
    root, dest = tmp_path/'source', tmp_path/'batch'
    run = make_run(root, video='frames_ready')
    (run/'frames_visual').mkdir()
    (run/'frames_visual'/'00000.png').touch()
    with pytest.raises(InvalidBundle, match='MP4'):
        prepare_extra(root, dest)
    (run/'replay.usdc').write_bytes(b'replay')
    (run/'clip_visual.mp4').write_bytes(mp4(30, 1, 1))
    assert not prepare_extra(root, dest)['ready_for_import']
    assert not dest.exists()


def test_never_omit_failed_run_or_follow_a_link(tmp_path):
    root, dest = tmp_path/'source', tmp_path/'batch'
    run = make_run(root)
    (root/'failed').mkdir()
    (root/'failed'/'error.txt').touch()
    with pytest.raises(InvalidBundle, match='result.json'):
        prepare_extra(root, dest)
    link = run/'frames_visual'
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(InvalidBundle):
        prepare_extra(run, dest)
    assert not dest.exists()


def test_render_failure_keeps_error_and_physics_without_partial_frames(tmp_path):
    source, dest = tmp_path/'source', tmp_path/'batch'
    run = make_run(source, 'volume', video='render_failed')
    (run/'frames_visual').mkdir()
    (run/'frames_visual'/'00000.png').write_bytes(b'partial')
    report = prepare_extra(source, dest)
    assert report['ready_for_import'] and report['skipped_png'] == 1
    assert report['records'][0]['video_status'] == 'render_failed'
    staged = dest/run.relative_to(source)
    assert (staged/'video_error.txt').read_text() == 'test failure'
    assert (staged/'soft_steps.csv').read_bytes() == (run/'soft_steps.csv').read_bytes()
    assert not (staged/'frames_visual').exists()
