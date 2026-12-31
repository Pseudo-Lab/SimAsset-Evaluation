from uuid import uuid4
from fastapi.testclient import TestClient
from simasset_review.api import create_app
from simasset_review.db import import_bundle


def test_summary_and_selected_runs_are_scoped(database,namespace,bundle):
    client=TestClient(create_app(database))
    rid=import_bundle(database,bundle,namespace,'fixture')['run_id']
    response=client.get('/api/asset-index',params={'run_id':str(rid)})
    assert response.status_code==200 and response.headers['cache-control']=='no-store'
    data=response.json()
    vid=data['target']['variant_id']
    assert data['target']['source_namespace']==namespace
    group=next(item for item in data['groups'] if item['variant_id']==vid)
    assert group['runs']==1 and 'raw_meta' not in group and 'run_id' not in group
    assert [r['run_id'] for r in client.get('/api/runs',params={'variant_id':vid}).json()]==[str(rid)]
    assert client.get('/api/runs',params={'variant_id':str(uuid4())}).json()==[]
    assert client.get('/api/runs?variant_id=invalid').status_code==422
    assert client.get('/api/asset-index/search',params={'identifier':str(rid)}).json()==[data['target']]
    assert any(r['variant_id']==vid and r['seeds']==[0] for r in client.get('/api/asset-index/search').json())
