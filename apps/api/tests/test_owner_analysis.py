from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from workbench.app import create_app
from workbench.audit import AuditEvent
from workbench.issues.analysis_models import IssueAnalysis
from workbench.issues import analysis_worker


def test_owner_can_queue_analysis_with_csrf_and_shared_conflict_handling(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=tmp_path / 'objects')
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as outsider:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        issue = owner.post('/api/issues',headers=csrf,json={'project_id':project,'module':'模块','description':'故障'}).json()['id']
        guest.post('/api/guest/session')
        url = f'/api/issues/{issue}/analyze'
        assert owner.post(url).status_code == 403
        assert guest.post(url).status_code == 401
        assert outsider.post(url,headers={'X-User-ID':'outsider','X-Principal-Type':'human_session','X-CSRF-Token':'test'}).status_code == 404
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(owner.post,url,headers=csrf)
            second = pool.submit(guest.post,f'/api/guest/issues/{issue}/analyze')
            assert sorted([first.result().status_code,second.result().status_code]) == [202,409]
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(IssueAnalysis).where(IssueAnalysis.issue_id == issue)) == 1
            assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == 'issue.analysis.requested')) == 1


def test_owner_cannot_analyze_deleted_or_foreign_issue(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=tmp_path / 'objects')
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    other = {'X-User-ID':'other','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as client:
        project = client.post('/api/projects',headers=headers,json={'name':'项目'}).json()['id']
        issue = client.post('/api/issues',headers=headers,json={'project_id':project,'module':'模块','description':'故障'}).json()['id']
        assert client.post(f'/api/issues/{issue}/analyze',headers=other).status_code == 404
        assert client.delete(f'/api/issues/{issue}?expected_version=1',headers=headers).status_code == 204
        assert client.post(f'/api/issues/{issue}/analyze',headers=headers).status_code == 404


def test_owner_queued_analysis_is_executed_and_shared_with_guests(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    config = tmp_path / 'config.toml'
    config.write_text(f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    class Agent:
        def analyze(self, question, tools):
            return {'answer':'问题分析报告','citations':[]}
    monkeypatch.setattr(analysis_worker,'load_agent',lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        issue = owner.post('/api/issues',headers=csrf,json={'project_id':project,'module':'模块','description':'故障'}).json()['id']
        response = owner.post(f'/api/issues/{issue}/analyze',headers=csrf)
        assert response.status_code == 202
        assert analysis_worker.process_analysis_one(app.state.engine,root,config)
        guest.post('/api/guest/session')
        assert guest.get('/api/guest/issues').json()['items'][0]['analysis']['report'] == '问题分析报告'
        assert owner.get(f'/api/issues/{issue}/analyses').json()['items'][0]['id'] == response.json()['id']
