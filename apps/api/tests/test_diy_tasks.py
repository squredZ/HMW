from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from workbench.app import create_app
from workbench.tasks import worker


def test_guest_task_executes_snapshot_and_shares_report(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'
    config.write_text('')
    captured = []
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            captured.append((question, prompt, tool_names))
            return {'answer':'# 检视报告\n没有发现问题。', 'citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _: Agent())
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as other:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'代码检视','prompt':'检查修改','enabled':True,
                      'inputs':[{'key':'change','label':'修改说明','kind':'text','required':True}],
                      'tools':['list_knowledge'],'knowledge_modules':['公共知识'], 'skill_ids':[], 'code_repository_ids':[]}
        task_url = f'/api/projects/{project}/task-definitions'
        task_type = owner.post(task_url, headers=csrf, json=definition).json()
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type['id'],'inputs':{}}).status_code == 401
        guest.post('/api/guest/session')
        other.post('/api/guest/session')
        types = guest.get(f'/api/guest/projects/{project}/task-types').json()['items']
        assert types[0]['name'] == '代码检视' and 'prompt' not in types[0]
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type['id'],'inputs':{}}).status_code == 422
        task = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type['id'],'inputs':{'change':'增加重试'}})
        assert task.status_code == 202
        task_id = task.json()['id']
        assert owner.put(f'{task_url}/{task_type["id"]}', headers=csrf,
                         json={**definition,'prompt':'新提示词','expected_version':1}).status_code == 200
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        result = other.get(f'/api/guest/tasks/{task_id}')
        assert result.status_code == 200 and result.json()['state'] == 'completed'
        assert result.json()['report'].startswith('# 检视报告')
        assert captured == [('修改说明：\n增加重试', '检查修改', ['list_knowledge'])]
        assert other.get('/api/guest/tasks').json()['items'][0]['id'] == task_id


def test_guest_cannot_run_unavailable_or_unsupported_definitions(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=tmp_path / 'objects')
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'附件','prompt':'分析','enabled':True,
                      'inputs':[{'key':'file','label':'附件','kind':'file','required':True}],
                      'tools':[],'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session')
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'] == []
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type,'inputs':{}}).status_code == 409


def test_task_submission_rejects_oversized_body_before_parsing(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'})
    with TestClient(app) as client:
        response = client.post('/api/guest/tasks', content=b'x' * (128 * 1024 + 1), headers={'Content-Type':'application/json'})
        assert response.status_code == 413


def test_workers_do_not_run_two_tasks_at_once(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    started, finish = Event(), Event()
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            started.set()
            assert finish.wait(5)
            return {'answer':'完成','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':[], 'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session')
        for _ in range(2):
            assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type,'inputs':{}}).status_code == 202
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(worker.process_task_one, app.state.engine, root, config, 'first')
            try:
                assert started.wait(5)
                assert pool.submit(worker.process_task_one, app.state.engine, root, config, 'second').result(timeout=5) is False
            finally:
                finish.set()
            assert first.result(timeout=5) is True
        assert worker.process_task_one(app.state.engine, root, config, 'second') is True
