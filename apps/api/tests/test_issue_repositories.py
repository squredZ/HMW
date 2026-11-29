from fastapi.testclient import TestClient
import pytest

from workbench.app import create_app
from workbench.issues import analysis_worker


def setup_issue(tmp_path, config_text=''):
    root = tmp_path / 'objects'
    config = tmp_path / 'config.toml'; config.write_text(config_text)
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    return app, root, config


def test_issue_analysis_uses_registered_project_code(tmp_path, monkeypatch):
    code = tmp_path / 'code'; code.mkdir(); (code / 'app.py').write_text('connection = "broken"')
    app, root, config = setup_issue(tmp_path)
    class Agent:
        def analyze(self, question, tools):
            assert repo_id in question
            assert tools.list_resources('code', '', 0)['entries'] == [{'name':repo_id,'type':'directory'}]
            assert 'broken' in tools.read_resource('code', f'{repo_id}/app.py', 0)['text']
            return {'answer':'项目代码显示连接异常','citations':[]}
    monkeypatch.setattr(analysis_worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        repo_id = owner.post(f'/api/projects/{project}/code-repositories',headers=csrf,
                             json={'name':'工程','path':str(code),'enabled':True}).json()['id']
        guest.post('/api/guest/session')
        issue = guest.post('/api/guest/issues',data={'project_id':project,'module':'通信','description':'连接失败'}, files={'log':('error.log',b'failed','text/plain')}).json()['id']
        guest.post(f'/api/guest/issues/{issue}/analyze')
        assert analysis_worker.process_analysis_one(app.state.engine, root, config)
        result = guest.get('/api/guest/issues').json()['items'][0]['analysis']
        assert result['state'] == 'completed' and result['report'] == '项目代码显示连接异常'


@pytest.mark.parametrize('legacy_record', [False, True])
@pytest.mark.parametrize('remove', [False, True])
def test_unavailable_repository_does_not_reenable_legacy_code_root(tmp_path, monkeypatch, legacy_record, remove):
    app, root, config = setup_issue(tmp_path, f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    class Agent:
        def analyze(self, *args):
            raise AssertionError('no code repository may be accessed')
    monkeypatch.setattr(analysis_worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/code-repositories'
        repo = owner.post(url,headers=csrf,json={'name':'工程','path':str(tmp_path),'enabled':True}).json()
        if remove:
            assert owner.delete(f'{url}/{repo["id"]}?expected_version=1',headers=csrf).status_code == 204
        else:
            assert owner.put(f'{url}/{repo["id"]}',headers=csrf,
                             json={'name':'工程','path':str(tmp_path),'enabled':False,'expected_version':1}).status_code == 200
        if legacy_record:
            from sqlalchemy import delete
            from sqlalchemy.orm import Session
            from workbench.code_repositories import ProjectCodePolicy
            with Session(app.state.engine) as db, db.begin():
                db.execute(delete(ProjectCodePolicy).where(ProjectCodePolicy.project_id == project))
        guest.post('/api/guest/session')
        issue = guest.post('/api/guest/issues',data={'project_id':project,'module':'通信','description':'失败'}, files={'log':('error.log',b'failed','text/plain')}).json()['id']
        guest.post(f'/api/guest/issues/{issue}/analyze')
        assert analysis_worker.process_analysis_one(app.state.engine,root,config)
        result = guest.get('/api/guest/issues').json()['items'][0]['analysis']
        assert result['state'] == 'failed' and result['reason'] == 'code_repository_unavailable'


def test_issue_report_is_not_published_if_project_repository_changes(tmp_path, monkeypatch):
    app, root, config = setup_issue(tmp_path, f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/code-repositories'
        repo = owner.post(url,headers=csrf,json={'name':'工程','path':str(tmp_path),'enabled':True}).json()
        guest.post('/api/guest/session')
        issue = guest.post('/api/guest/issues',data={'project_id':project,'module':'通信','description':'失败'}, files={'log':('error.log',b'failed','text/plain')}).json()['id']
        guest.post(f'/api/guest/issues/{issue}/analyze')
        class Agent:
            def analyze(self, question, tools):
                assert owner.put(f'{url}/{repo["id"]}',headers=csrf,
                                 json={'name':'工程','path':str(tmp_path),'enabled':False,'expected_version':1}).status_code == 200
                return {'answer':'不可发布','citations':[]}
        monkeypatch.setattr(analysis_worker,'load_agent',lambda _:Agent())
        assert analysis_worker.process_analysis_one(app.state.engine,root,config)
        result = guest.get('/api/guest/issues').json()['items'][0]['analysis']
        assert result['state'] == 'failed' and result['reason'] == 'code_repository_changed' and result['report'] is None


def test_transient_project_repository_change_invalidates_legacy_analysis(tmp_path, monkeypatch):
    app, root, config = setup_issue(tmp_path, f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/code-repositories'
        guest.post('/api/guest/session')
        issue = guest.post('/api/guest/issues',data={'project_id':project,'module':'通信','description':'失败'}, files={'log':('error.log',b'failed','text/plain')}).json()['id']
        guest.post(f'/api/guest/issues/{issue}/analyze')
        class Agent:
            def analyze(self, question, tools):
                repo = owner.post(url,headers=csrf,json={'name':'工程','path':str(tmp_path),'enabled':True}).json()
                assert owner.delete(f'{url}/{repo["id"]}?expected_version=1',headers=csrf).status_code == 204
                return {'answer':'不可发布','citations':[]}
        monkeypatch.setattr(analysis_worker,'load_agent',lambda _:Agent())
        assert analysis_worker.process_analysis_one(app.state.engine,root,config)
        result = guest.get('/api/guest/issues').json()['items'][0]['analysis']
        assert result['state'] == 'failed' and result['reason'] == 'code_repository_changed'
