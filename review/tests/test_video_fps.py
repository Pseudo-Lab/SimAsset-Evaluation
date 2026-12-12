"""The review screen steps clips by the frame rate stored in each MP4, not a fixed 30 fps."""
import struct

from simasset_review.artifacts import video_fps


def box(kind, payload):
    return struct.pack('>I4s', 8 + len(payload), kind) + payload


def mp4(timescale, delta, frames, *, version=0, handler=b'vide'):
    if version:
        mdhd = bytes([1, 0, 0, 0]) + b'\0' * 16 + struct.pack('>IQ', timescale, delta * frames) + b'\0' * 4
    else:
        mdhd = b'\0' * 12 + struct.pack('>II', timescale, delta * frames) + b'\0' * 4
    stts = b'\0' * 4 + struct.pack('>III', 1, frames, delta)
    hdlr = b'\0' * 8 + handler + b'\0' * 13
    stbl = box(b'stbl', box(b'stts', stts))
    mdia = box(b'mdia', box(b'mdhd', mdhd) + box(b'hdlr', hdlr) + box(b'minf', stbl))
    # The movie box comes after the media data, as ffmpeg writes it by default.
    return box(b'ftyp', b'isom\0\0\0\0') + box(b'mdat', b'\0' * 64) + box(b'moov', box(b'trak', mdia))


def test_frame_rate_comes_from_the_video_track(tmp_path):
    objects = tmp_path / 'objects'
    objects.mkdir()
    cases = {'60.mp4': mp4(15360, 256, 480), '30.mp4': mp4(15360, 512, 151, version=1),
             'audio.mp4': mp4(44100, 1024, 10, handler=b'soun'), 'broken.mp4': b'\0\0\0\x20moov'}
    for name, data in cases.items():
        (objects / name).write_bytes(data)
    assert video_fps(objects, str(objects / '60.mp4')) == 60.0
    assert video_fps(objects, str(objects / '30.mp4')) == 30.0
    assert video_fps(objects, str(objects / 'audio.mp4')) is None
    assert video_fps(objects, str(objects / 'broken.mp4')) is None
    outside = tmp_path / 'outside.mp4'
    outside.write_bytes(cases['60.mp4'])
    assert video_fps(objects, str(outside)) is None
    assert video_fps(objects, str(objects / 'missing.mp4')) is None


def test_run_detail_reports_each_clip_frame_rate_without_its_storage_path(database, bundle, namespace):
    from fastapi.testclient import TestClient
    from simasset_review.api import create_app
    from simasset_review.db import import_bundle
    (bundle / 'clip_visual.mp4').write_bytes(mp4(15360, 256, 480))
    imported = import_bundle(database, bundle, namespace, 'fixture')
    with TestClient(create_app(database)) as api:
        run = api.get('/api/runs/' + imported['run_id']).json()
    clip = next(item for item in run['artifacts'] if item['filename'] == 'clip_visual.mp4')
    assert clip['fps'] == 60.0
    assert all('storage_uri' not in item for item in run['artifacts'])
    assert all('fps' not in item for item in run['artifacts'] if item['mime_type'] != 'video/mp4')
