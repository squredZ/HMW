from fastapi.testclient import TestClient

from workbench.app import create_app


def test_owner_manages_project_repositories_with_version_checks(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers, json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/code-repositories'
        assert guest.get(url).status_code == 401
        created = owner.post(url, headers=headers, json={'name':'工程','path':str(tmp_path),'enabled':True})
        assert created.status_code == 201
        repo = created.json()
        assert owner.get(url, headers=headers).json()['items'][0]['id'] == repo['id']
        assert owner.get(f'{url}/{repo["id"]}', headers=headers).json()['path'] == str(tmp_path)
        updated = owner.put(f'{url}/{repo["id"]}', headers=headers,
                            json={'name':'工程二','path':str(tmp_path),'enabled':False,'expected_version':1})
        assert updated.status_code == 200 and updated.json()['version'] == 2
        assert owner.delete(f'{url}/{repo["id"]}?expected_version=1', headers=headers).status_code == 409
        assert owner.delete(f'{url}/{repo["id"]}?expected_version=2', headers=headers).status_code == 204
        assert owner.get(f'{url}/{repo["id"]}', headers=headers).status_code == 404


def test_repositories_reject_relative_and_missing_paths(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as owner:
        project = owner.post('/api/projects', headers=headers, json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/code-repositories'
        for path in ('relative/path', str(tmp_path / 'missing')):
            assert owner.post(url, headers=headers, json={'name':'工程','path':path,'enabled':True}).status_code == 422


def test_diy_agent_reads_only_selected_project_repositories(tmp_path, monkeypatch):
    from workbench.tasks import worker
    root = tmp_path / 'objects'
    code = tmp_path / 'code'; code.mkdir(); (code / 'app.py').write_text('def run(): pass')
    config = tmp_path / 'config.toml'; config.write_text('')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            assert tools.list_resources('code', '', 0)['entries'] == [{'name':repo_id, 'type':'directory'}]
            assert 'def run' in tools.read_resource('code', f'{repo_id}/app.py', 0)['text']
            assert 'app.py' in tools.run_command('rg', ['def', repo_id])['output']
            return {'answer':'报告','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers, json={'name':'项目'}).json()['id']
        repo_id = owner.post(f'/api/projects/{project}/code-repositories', headers=headers,
                             json={'name':'工程','path':str(code),'enabled':True}).json()['id']
        definition = {'name':'检视','prompt':'分析','enabled':True,'inputs':[], 'tools':['list_resources','read_resource','run_command'],
                      'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[repo_id]}
        type_id = owner.post(f'/api/projects/{project}/task-definitions', headers=headers, json=definition).json()['id']
        guest.post('/api/guest/session')
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'][0]['id'] == type_id
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).json()['id']
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        assert guest.get('/api/guest/tasks/' + task_id).json()['state'] == 'completed'


def test_diy_does_not_publish_when_repository_is_disabled_during_run(tmp_path, monkeypatch):
    from workbench.tasks import worker
    root = tmp_path / 'objects'; config = tmp_path / 'config.toml'; config.write_text('')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers, json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/code-repositories'
        repo_id = owner.post(url, headers=headers, json={'name':'工程','path':str(tmp_path),'enabled':True}).json()['id']
        definition = {'name':'检视','prompt':'分析','enabled':True,'inputs':[], 'tools':['list_resources','read_resource'],
                      'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[repo_id]}
        type_id = owner.post(f'/api/projects/{project}/task-definitions', headers=headers, json=definition).json()['id']
        guest.post('/api/guest/session')
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).json()['id']
        class Agent:
            def run_task(self, question, tools, *, prompt, tool_names):
                assert owner.put(f'{url}/{repo_id}', headers=headers,
                                 json={'name':'工程','path':str(tmp_path),'enabled':False,'expected_version':1}).status_code == 200
                return {'answer':'不应发布','citations':[]}
        monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        result = guest.get('/api/guest/tasks/' + task_id).json()
        assert result['state'] == 'failed' and result['reason'] == 'code_repository_changed' and result['report'] is None


def test_diy_rejects_other_project_repository_and_path_traversal(tmp_path):
    import pytest
    from workbench.tasks.files import TaskReadTools
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    headers = {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}
    with TestClient(app) as owner, TestClient(app) as guest:
        first = owner.post('/api/projects', headers=headers, json={'name':'项目一'}).json()['id']
        other = owner.post('/api/projects', headers=headers, json={'name':'项目二'}).json()['id']
        repo_id = owner.post(f'/api/projects/{other}/code-repositories', headers=headers,
                             json={'name':'工程','path':str(tmp_path),'enabled':True}).json()['id']
        definition = {'name':'检视','prompt':'分析','enabled':True,'inputs':[], 'tools':['list_resources','read_resource'],
                      'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[repo_id]}
        type_id = owner.post(f'/api/projects/{first}/task-definitions', headers=headers, json=definition).json()['id']
        guest.post('/api/guest/session')
        assert guest.get(f'/api/guest/projects/{first}/task-types').json()['items'] == []
        assert guest.post('/api/guest/tasks', json={'project_id':first,'task_type_id':type_id,'inputs':{}}).status_code == 409
    tools = TaskReadTools(files={}, storage_root=tmp_path, repositories=[(repo_id,'工程',str(tmp_path),1)])
    with pytest.raises(ValueError):
        tools.read_resource('code', f'{repo_id}/../other', 0)
    with pytest.raises(ValueError):
        tools.read_resource('code', 'another-repo/file', 0)
