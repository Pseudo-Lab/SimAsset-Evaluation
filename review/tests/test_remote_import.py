import io
import tarfile

from fastapi.testclient import TestClient
import pytest

from simasset_review.api import create_app
from conftest import edit_meta


def tar_of(entries):
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode='w') as tar:
        for name,data in entries:
            info=tarfile.TarInfo(name)
            if data is None: info.type,info.linkname=tarfile.SYMTYPE,'/etc/passwd'
            else: info.size=len(data)
            tar.addfile(info,io.BytesIO(data) if data is not None else None)
    return out.getvalue()


def run_tar(folder):
    return tar_of([(p.name,p.read_bytes()) for p in sorted(folder.iterdir())])


def params(namespace,**extra):
    return {'source':'results/h/incline/cube/file_ramp45deg_seed0','namespace':namespace,
            'origin':'team_shared',**extra}


def test_uploaded_run_is_stored_on_the_server(database,bundle,namespace):
    # Unique bytes: other tests corrupt the stored copy of the unmodified fixture on purpose.
    edit_meta(bundle/'meta.json',lambda m:m.update(fixture_case=namespace))
    with TestClient(create_app(database)) as client:
        first=client.post('/api/imports',params=params(namespace),content=run_tar(bundle))
        assert first.status_code==200 and first.json()['status']=='imported'
        again=client.post('/api/imports',params=params(namespace),content=run_tar(bundle)).json()
        assert again['status']=='duplicate' and again['run_id']==first.json()['run_id']
        detail=client.get('/api/runs/'+first.json()['run_id']).json()
        assert detail['origin']=='team_shared'
        for item in detail['artifacts']:
            media=client.get('/api/artifacts/'+item['artifact_id'])
            assert media.status_code==200 and media.content==(bundle/item['filename']).read_bytes()
    with database.connect() as conn:
        paths=conn.execute('SELECT DISTINCT source_path FROM import_attempts WHERE source_namespace=%s',
                           (namespace,)).fetchall()
    assert [x['source_path'] for x in paths]==['upload:results/h/incline/cube/file_ramp45deg_seed0']


def test_changed_run_conflicts_and_broken_run_is_invalid(database,bundle,namespace):
    edit_meta(bundle/'meta.json',lambda m:m.update(fixture_case=namespace))
    with TestClient(create_app(database)) as client:
        client.post('/api/imports',params=params(namespace),content=run_tar(bundle))
        (bundle/'plot.png').write_bytes(b'changed')
        assert client.post('/api/imports',params=params(namespace),content=run_tar(bundle)).json()['status']=='conflict'
        (bundle/'summary.csv').unlink()
        result=client.post('/api/imports',params=params(namespace),content=run_tar(bundle)).json()
        assert result['status']=='invalid' and result['code']=='missing_file'


@pytest.mark.parametrize('body',[
    tar_of([('../escape.csv',b'x')]),tar_of([('/abs.csv',b'x')]),tar_of([('a/../../escape.csv',b'x')]),
    tar_of([('link',None)]),tar_of([('same.csv',b'x'),('same.csv',b'y')]),tar_of([]),
    tar_of([(f'{i}.csv',b'x') for i in range(101)]),b'not a tar'])
def test_unsafe_archives_are_rejected(database,namespace,body):
    with TestClient(create_app(database)) as client:
        assert client.post('/api/imports',params=params(namespace),content=body).status_code==422


def test_size_limit_origin_and_cross_site(database,bundle,namespace,monkeypatch):
    with TestClient(create_app(database)) as client:
        body=run_tar(bundle)
        assert client.post('/api/imports',params=params(namespace,origin='fixture'),content=body).status_code==422
        assert client.post('/api/imports',params=params(namespace),content=body,
                           headers={'origin':'https://example.org'}).status_code==403
        monkeypatch.setattr('simasset_review.api.UPLOAD_TAR_BYTES',100)
        assert client.post('/api/imports',params=params(namespace),content=body).status_code==413
    with database.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM test_runs WHERE source_namespace=%s',(namespace,)).fetchone()['n']==0
