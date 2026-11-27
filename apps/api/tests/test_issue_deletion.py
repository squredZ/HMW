from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from workbench.app import create_app
from workbench.audit import AuditEvent
from workbench.issues.analysis_models import IssueAnalysis, IssueAnalysisEvent


def setup_issue(app, owner, guest):
    headers = {'X-User-Id':'owner', 'X-Principal-Type':'human_session', 'X-CSRF-Token':'test'}
    project = owner.post('/api/projects', headers=headers, json={'name':'项目'}).json()['id']
    guest.post('/api/guest/session')
    issue = guest.post('/api/guest/issues', files={'project_id':(None,project),'module':(None,'通信'),'description':(None,'故障')}).json()['id']
    return headers, issue


def test_deleted_issue_is_hidden_from_guests_and_keeps_audit(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(app, owner, guest)
        url = f'/api/issues/{issue}?expected_version=1'
        assert owner.delete(url, headers={**headers, 'X-User-Id':'other'}).status_code == 404
        assert guest.delete(url).status_code == 401
        assert owner.delete(f'/api/issues/{issue}?expected_version=2', headers=headers).status_code == 409
        assert owner.delete(url, headers=headers).status_code == 204
        assert owner.get('/api/issues', headers=headers).json()['items'] == []
        assert guest.get('/api/guest/issues').json()['items'] == []
        assert guest.get(f'/api/guest/issues/{issue}/analyses').status_code == 404
        assert guest.post(f'/api/guest/issues/{issue}/analyze').status_code == 404
        with Session(app.state.engine) as db:
            assert db.scalar(select(AuditEvent).where(AuditEvent.action == 'issue.deleted', AuditEvent.resource_id == issue))


def test_cannot_delete_a_queued_analysis(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(app, owner, guest)
        assert guest.post(f'/api/guest/issues/{issue}/analyze').status_code == 202
        assert owner.delete(f'/api/issues/{issue}?expected_version=1', headers=headers).status_code == 409
        assert len(guest.get('/api/guest/issues').json()['items']) == 1


def test_deleted_issue_keeps_but_does_not_expose_past_analysis(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(app, owner, guest)
        with Session(app.state.engine) as db, db.begin():
            db.add(IssueAnalysis(id='past', issue_id=issue, state='completed', created_at=1, report='旧报告'))
            db.add(IssueAnalysisEvent(analysis_id='past', type='completed', created_at=2, details={}))
        assert owner.delete(f'/api/issues/{issue}?expected_version=1', headers=headers).status_code == 204
        assert guest.get(f'/api/guest/issues/{issue}/analyses/past/events').status_code == 404
        with Session(app.state.engine) as db:
            assert db.get(IssueAnalysis, 'past').report == '旧报告'


def test_delete_and_queue_cannot_both_succeed(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(app, owner, guest)
        with ThreadPoolExecutor(max_workers=2) as pool:
            delete = pool.submit(owner.delete, f'/api/issues/{issue}?expected_version=1', headers=headers)
            queue = pool.submit(guest.post, f'/api/guest/issues/{issue}/analyze')
            results = (delete.result().status_code, queue.result().status_code)
        assert results in ((204, 404), (409, 202))
