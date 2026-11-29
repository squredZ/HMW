from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from uuid import UUID

from workbench.app import create_app
from workbench.issues import analysis_worker
from workbench.issues.models import Issue


def test_owner_can_attach_log_and_analysis_reads_it(tmp_path, monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO)
    root = tmp_path / 'objects'
    config = tmp_path / 'config.toml'; config.write_text(f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    class Agent:
        def analyze(self, question, tools):
            assert 'connection refused' in tools.read_resource('log','failure.txt',0)['text']
            return {'answer':'分析完成', 'citations':[]}
    monkeypatch.setattr(analysis_worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        data = {'project_id':project,'module':'通信','description':'连接失败'}
        assert owner.post('/api/issues/with-log',data=data,files={'log':('failure.txt',b'connection refused','text/plain')}).status_code == 403
        assert guest.post('/api/issues/with-log',data=data,files={'log':('failure.txt',b'connection refused','text/plain')}).status_code == 401
        response = owner.post('/api/issues/with-log',headers=csrf,data=data,files={'log':('failure.txt',b'connection refused','text/plain')})
        assert response.status_code == 201
        issue = response.json()['id']
        assert owner.get('/api/issues').json()['items'][0]['log_filename'] == 'failure.txt'
        assert owner.post(f'/api/issues/{issue}/analyze',headers=csrf).status_code == 202
        assert analysis_worker.process_analysis_one(app.state.engine,root,config)
        guest.post('/api/guest/session')
        assert guest.get('/api/guest/issues').json()['items'][0]['analysis']['report'] == '分析完成'
        assert 'connection refused' not in caplog.text


def test_owner_log_rejects_invalid_or_unauthorized_uploads_without_leaks(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=root)
    owner = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    outsider = {'X-User-ID':'other','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as client:
        project = client.post('/api/projects',headers=owner,json={'name':'项目'}).json()['id']
        data = {'project_id':project,'module':'通信','description':'连接失败'}
        def submit(headers, name, content):
            return client.post('/api/issues/with-log',headers=headers,data=data,files={'log':(name,content,'text/plain')})
        assert submit(outsider,'failure.txt',b'data').status_code == 404
        assert submit(owner,'../failure.txt',b'data').status_code == 422
        assert submit(owner,'failure.txt',b'').status_code == 422
        assert submit(owner,'failure.txt',b'x' * (10 * 1024 * 1024 + 1)).status_code == 413
        assert not root.exists() or list(root.iterdir()) == []
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(Issue)) == 0


def test_owner_log_cleans_up_when_transaction_fails(tmp_path, monkeypatch):
    from workbench.issues import owner_intake

    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=root)
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as client:
        project = client.post('/api/projects',headers=headers,json={'name':'项目'}).json()['id']
        def fail_audit(*args, **kwargs):
            raise RuntimeError('audit unavailable')
        monkeypatch.setattr(owner_intake, 'record_audit', fail_audit)
        response = client.post('/api/issues/with-log',headers=headers,data={'project_id':project,'module':'模块','description':'故障'},
                               files={'log':('failure.txt',b'secret log','text/plain')})
        assert response.status_code == 500
        assert list(root.iterdir()) == []
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(Issue)) == 0


def test_owner_log_does_not_delete_existing_object_on_collision(tmp_path, monkeypatch):
    from workbench.issues import owner_intake

    root = tmp_path / 'objects'; root.mkdir()
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=root)
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as client:
        project = client.post('/api/projects',headers=headers,json={'name':'项目'}).json()['id']
        existing = root / ('a' * 32); existing.write_bytes(b'keep')
        monkeypatch.setattr(owner_intake, 'uuid4', lambda:UUID(hex='a' * 32))
        response = client.post('/api/issues/with-log',headers=headers,data={'project_id':project,'module':'模块','description':'故障'},
                               files={'log':('failure.txt',b'data','text/plain')})
        assert response.status_code == 500
        assert existing.read_bytes() == b'keep'
