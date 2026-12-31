"""Exercise the isolated storage client with in-memory MinIO and HTTP stand-ins."""
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile
from urllib.parse import parse_qs, urlsplit

import pytest

from simasset_review.api import unpack_run
from simasset_review.bundle import snapshot
from simasset_review.extra_bundle import parse_extra
from simasset_review.extra_transfer import upload_source
from simasset_review.run_context import check_batch_path
from test_extra_bundle import make_run
from test_video_fps import mp4


NAMESPACE = 'isaac_extra-test'
SOURCE = f'results/{NAMESPACE}/drop/sample/base_seed0'


@pytest.fixture
def storage(monkeypatch, tmp_path):
    script = Path(__file__).parents[2]/'.devcontainer/docker/storage/import_remote.py'
    spec = spec_from_file_location('storage_import', script)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DATA = tmp_path
    module.SETTINGS = tmp_path/'no-settings'
    module.minio_reader = lambda: pytest.fail('Unexpected storage access')
    monkeypatch.setattr(module.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('Unexpected HTTP call'))
    return module


class Object(BytesIO):
    released = False

    def release_conn(self):
        self.released = True


class Reader:
    def __init__(self, folder):
        self.objects = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
        self.read = {}

    def get_object(self, bucket, key):
        assert bucket == 'test'
        self.read[key] = Object(self.objects[key.rsplit('/', 1)[1]])
        return self.read[key]


def request(storage, folder, source=SOURCE, namespace=NAMESPACE):
    return storage.send('http://offline.invalid', 'test', folder, source, namespace, 'team_shared')


@pytest.mark.parametrize('kind,video', [('parts', 'frames_ready'), ('surface', 'frames_ready'),
                                         ('volume', 'render_failed'), ('parts', 'not_requested')])
def test_upload_sends_only_verified_bytes(tmp_path, monkeypatch, storage, kind, video):
    root = tmp_path/'results'/NAMESPACE
    folder = make_run(root/'sample' if kind == 'parts' else root, kind, video=video)
    rel = folder.relative_to(tmp_path).as_posix()
    (folder/'scene.usda').write_bytes(b'used for simulation')
    (folder/'replay.usdc').write_bytes(b'used for rendering')
    if video == 'frames_ready':
        (folder/'clip_visual.mp4').write_bytes(mp4(60, 1, 1))
    (folder/'unrelated.log').write_bytes(b'large log')
    (folder/'frames_visual').mkdir()
    (folder/'frames_visual'/'00000.png').write_bytes(b'image')
    client = Reader(folder)
    storage.minio_reader = lambda: (client, 'test')
    _, _, expected = storage.extra_plan(folder, rel, NAMESPACE)
    sent = []

    def post(req, timeout):
        assert timeout == 120
        query = parse_qs(urlsplit(req.full_url).query)
        assert query == dict(namespace=[NAMESPACE], source=[rel], origin=['team_shared'])
        data = req.data.read()
        assert len(data) == int(req.get_header('Content-length')) == expected
        with tarfile.open(fileobj=BytesIO(data)) as archive:
            names = {'result.json', 'extra_manifest.json'}
            if video == 'frames_ready':
                names.add('clip_visual.mp4')
            assert set(archive.getnames()) == names
            for name in names - {'extra_manifest.json'}:
                assert archive.extractfile(name).read() == client.objects[name]
            refs = json.load(archive.extractfile('extra_manifest.json'))
        keys = [f'{rel}/{name}' for name in sorted(client.objects) if name != 'unrelated.log']
        assert refs == dict(schema_version=1, source=rel, files=[
            dict(path=key, sha256=hashlib.sha256(body).hexdigest(), bytes=len(body))
            for key in keys for body in [client.objects[key.rsplit('/', 1)[1]]]])
        assert list(client.read) == keys
        assert all(o.closed and o.released for o in client.read.values())
        sent.append(data)
        return BytesIO(b'{"status":"imported"}')

    monkeypatch.setattr(storage.urllib.request, 'urlopen', post)
    for _ in range(2):
        assert request(storage, folder, rel)['status'] == 'imported'
    assert sent[0] == sent[1]

    # Exercise exactly the receiver's validation path, without any database or network.
    received, wire = tmp_path/'received', tmp_path/'wire.tar'
    received.mkdir()
    wire.write_bytes(sent[0])
    unpack_run(wire, received)
    label = 'upload:' + rel
    source = upload_source(received, label, NAMESPACE)
    result = parse_extra(*snapshot(received, tmp_path/'objects'), extra_source=source)
    check_batch_path(result, label)
    assert result.meta == json.loads(client.objects['result.json'])
    assert result.config['extra_manifest']['source'] == rel
    assert result.status == 'unsettled'


@pytest.mark.parametrize('file,change', [('nodes.npz', 'same_size'), ('scene.usda', 'missing'),
                                         ('soft_steps.csv', 'short'), ('replay.usdc', 'long'),
                                         ('clip_visual.mp4', 'same_size'), ('result.json', 'same_size')])
def test_changed_or_missing_object_blocks_post(tmp_path, storage, file, change):
    folder = make_run(tmp_path, 'surface', video='frames_ready')
    for name in ('scene.usda', 'replay.usdc', 'clip_visual.mp4'):
        (folder/name).write_bytes(b'test')
    client = Reader(folder)
    storage.minio_reader = lambda: (client, 'test')
    original = client.objects.pop(file)
    if change != 'missing':
        client.objects[file] = {'short': original[:-1], 'long': original+b'!',
                                'same_size': bytes(len(original))}[change]
    result = request(storage, folder)
    assert result['status'] == 'rejected' and file in result['message']
    assert all(o.closed and o.released for o in client.read.values())


def test_extra_cannot_fall_back_to_full_upload(tmp_path, storage):
    folder = make_run(tmp_path)
    for source, namespace in [('results/other/drop/sample/base_seed0', 'other'), (SOURCE, 'other'),
                              (SOURCE.replace('/drop/', '/other/drop/'), NAMESPACE),
                              (SOURCE.replace('seed0', 'seed1'), NAMESPACE)]:
        assert request(storage, folder, source, namespace)['status'] == 'rejected'
    (folder/'extra_manifest.json').write_text('{}')
    assert request(storage, folder)['status'] == 'rejected'


def test_dry_run_counts_only_wire_bytes_and_warns(tmp_path, storage, monkeypatch, capsys):
    folder = make_run(tmp_path/'results'/NAMESPACE, video='frames_ready')
    (folder/'replay.usdc').write_bytes(b'replay')
    (folder/'clip_visual.mp4').write_bytes(b'clip')
    _, _, size = storage.extra_plan(folder, SOURCE, NAMESPACE)
    monkeypatch.setattr(sys, 'argv', ['import', f'results/{NAMESPACE}', '--dry-run'])
    storage.BATCH_WARNING = size
    storage.main()
    out = capsys.readouterr().out
    assert f'{SOURCE}: {size:,} bytes' in out and f'합계 {size:,} bytes' in out and '26 GB' in out
    storage.UPLOAD_LIMIT = size - 1
    with pytest.raises(SystemExit) as error:
        storage.main()
    assert error.value.code == 2
    assert request(storage, folder)['status'] == 'rejected'


def test_legacy_import_keeps_payload_without_contacting_storage(bundle, monkeypatch, storage):
    def post(req, timeout):
        with tarfile.open(fileobj=req.data) as archive:
            assert set(archive.getnames()) == {p.name for p in bundle.iterdir()}
        return BytesIO(b'{"status":"imported"}')

    monkeypatch.setattr(storage.urllib.request, 'urlopen', post)
    assert request(storage, bundle, 'results/legacy/incline/sample/test', 'legacy')['status'] == 'imported'


@pytest.mark.parametrize('test,engine', [('incline', 'isaac_sim'), ('spin', 'ovphysx-cpu')])
def test_motion_storage_plan(tmp_path, storage, test, engine):
    from test_extra_motion import motion

    folder = motion(tmp_path/'results'/NAMESPACE, test, engine)
    rel = folder.relative_to(tmp_path).as_posix()
    plan, _, _ = storage.extra_plan(folder, rel, NAMESPACE)
    assert {f['path'] for f in plan['files']} == {rel+'/result.json', rel+'/poses.npz'}
