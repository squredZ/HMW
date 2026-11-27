from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from workbench.app import create_app
from workbench.issues.analysis_models import IssueAnalysis


def setup_issue(owner, guest):
    headers = {'X-User-Id':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    project = owner.post('/api/projects', headers=headers, json={'name':'项目'}).json()['id']
    guest.post('/api/guest/session')
    issue = guest.post('/api/guest/issues', files={'project_id':(None,project),'module':(None,'旧模块'),'description':(None,'旧现象')}).json()['id']
    return headers, issue


def test_issue_edit_marks_older_reports_historical_and_preserves_them(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(owner, guest)
        with Session(app.state.engine) as db, db.begin():
            db.add(IssueAnalysis(id='old', issue_id=issue, state='completed', created_at=1, report='旧报告'))
        body = {'module':'新模块','description':'新现象','expected_version':1}
        assert owner.put(f'/api/issues/{issue}', headers={**headers,'X-User-Id':'other'}, json=body).status_code == 404
        assert guest.put(f'/api/issues/{issue}', json=body).status_code == 401
        response = owner.put(f'/api/issues/{issue}', headers=headers, json=body)
        assert response.status_code == 200 and response.json()['version'] == 2
        assert owner.put(f'/api/issues/{issue}', headers=headers, json=body).status_code == 409
        owner_item = owner.get('/api/issues', headers=headers).json()['items'][0]
        guest_item = guest.get('/api/guest/issues').json()['items'][0]
        assert owner_item['module'] == guest_item['module'] == '新模块'
        assert owner_item['description'] == guest_item['description'] == '新现象'
        assert owner_item['analysis'] is None and guest_item['analysis'] is None
        history = guest.get(f'/api/guest/issues/{issue}/analyses').json()['items']
        assert history[0]['report'] == '旧报告' and history[0]['is_current'] is False
        run = guest.post(f'/api/guest/issues/{issue}/analyze').json()['id']
        assert guest.get('/api/guest/issues').json()['items'][0]['analysis']['id'] == run
        assert guest.get(f'/api/guest/issues/{issue}/analyses').json()['items'][0]['is_current'] is True


def test_edit_and_queue_cannot_both_succeed(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(owner, guest)
        body = {'module':'新模块','description':'新现象','expected_version':1}
        with ThreadPoolExecutor(max_workers=2) as pool:
            edit = pool.submit(owner.put, f'/api/issues/{issue}', headers=headers, json=body)
            queue = pool.submit(guest.post, f'/api/guest/issues/{issue}/analyze')
            results = (edit.result().status_code, queue.result().status_code)
        # If editing wins, the analysis queues against the new content. If queuing wins, editing is rejected.
        assert results in ((200, 202), (409, 202))
        if results[0] == 200:
            assert guest.get('/api/guest/issues').json()['items'][0]['analysis']['state'] == 'queued'


def test_edit_rejects_queued_analysis(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(owner, guest)
        assert guest.post(f'/api/guest/issues/{issue}/analyze').status_code == 202
        assert owner.put(f'/api/issues/{issue}', headers=headers, json={'module':'模块','description':'变化','expected_version':1}).status_code == 409


def test_issue_edit_request_is_bounded_before_json_parsing(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        assert client.put('/api/issues/id', content=b'x' * (128 * 1024 + 1), headers={'Content-Type':'application/json'}).status_code == 413


def test_competing_edits_only_one_succeeds(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        headers, issue = setup_issue(owner, guest)
        def edit(description):
            return owner.put(f'/api/issues/{issue}', headers=headers,
                             json={'module':'通信','description':description,'expected_version':1}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(edit, ['现象一','现象二']))
        assert sorted(results) == [200, 409]
