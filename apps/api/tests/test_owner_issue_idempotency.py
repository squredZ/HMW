from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from workbench.app import create_app
from workbench.audit import AuditEvent
from workbench.issues.models import Issue


@pytest.mark.parametrize('with_log', [False, True])
def test_owner_issue_retry_is_deduplicated_concurrently(tmp_path, with_log):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as second:
        csrf = owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']
        second.cookies.set('hmw_session',owner.cookies.get('hmw_session'))
        headers = {'X-CSRF-Token':csrf, 'Idempotency-Key':str(uuid4())}
        project = owner.post('/api/projects',headers=headers,json={'name':'项目'}).json()['id']
        data = {'project_id':project,'module':'通信','description':'连接失败'}
        def submit(client, fields=data, file_data=b'log'):
            if with_log:
                return client.post('/api/issues/with-log',headers=headers,data=fields,files={'log':('log.txt',file_data,'text/plain')})
            return client.post('/api/issues',headers=headers,json=fields)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, retry = list(pool.map(submit,(owner, second)))
        assert first.status_code == retry.status_code == 201
        assert first.json() == retry.json()
        assert submit(owner,{**data,'description':'其他问题'}).status_code == 409
        if with_log:
            assert submit(owner,file_data=b'other').status_code == 409
            assert len(list(root.iterdir())) == 1
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(Issue)) == 1
            assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == 'issue.created_by_owner')) == 1


def test_owner_issue_idempotency_key_must_be_uuid(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=tmp_path / 'objects')
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test','Idempotency-Key':'bad'}
    with TestClient(app) as client:
        project = client.post('/api/projects',headers=headers,json={'name':'项目'}).json()['id']
        response = client.post('/api/issues',headers=headers,json={'project_id':project,'module':'模块','description':'故障'})
        assert response.status_code == 422


def test_owner_retry_keys_are_scoped_to_owner_and_bind_file_presence(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=tmp_path / 'objects')
    key = str(uuid4())
    with TestClient(app) as client:
        first = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test','Idempotency-Key':key}
        second = {**first, 'X-User-ID':'other'}
        first_project = client.post('/api/projects',headers=first,json={'name':'甲'}).json()['id']
        second_project = client.post('/api/projects',headers=second,json={'name':'乙'}).json()['id']
        fields = {'project_id':first_project,'module':'模块','description':'故障'}
        result = client.post('/api/issues',headers=first,json=fields)
        assert result.status_code == 201
        assert client.post('/api/issues/with-log',headers=first,data=fields,files={'log':('a.txt',b'log','text/plain')}).status_code == 409
        assert client.post('/api/issues',headers=second,json={**fields,'project_id':second_project}).status_code == 201
        assert list((tmp_path / 'objects').iterdir()) == []
