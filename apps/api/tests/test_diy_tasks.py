from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from workbench.app import create_app
from workbench.tasks import worker


def test_task_usage_is_saved_per_attempt_and_shared(tmp_path, monkeypatch):
    from sqlalchemy import update
    from sqlalchemy.orm import Session
    from workbench.jobs.models import Job
    from workbench.questions.agent import AgentError

    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    usage = {'input':10, 'output':5, 'cache_read':2, 'cache_write':0, 'total':17, 'partial':False}
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            tools.token_usage = usage
            if fail[0]:
                raise AgentError('provider_unavailable')
            return {'answer':'报告', 'citations':[]}
    fail = [False]
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as other:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'检视','prompt':'分析','enabled':True,'inputs':[],'tools':[],
                      'knowledge_modules':[],'skill_ids':[],'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session'); other.post('/api/guest/session')
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type,'inputs':{}}).json()['id']
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        assert other.get('/api/guest/tasks/' + task_id).json()['usage'] == usage
        with Session(app.state.engine) as db, db.begin():
            db.execute(update(Job).where(Job.id == task_id).values(state='queued', expires_at=None))
        fail[0] = True
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        assert other.get('/api/guest/tasks/' + task_id).json()['usage'] == {**usage, 'partial':True}
        events = other.get(f'/api/guest/tasks/{task_id}/events').json()['items']
        terminals = [event for event in events if event['type'] in ('completed','failed')]
        assert [(event['attempt'], event['details']['usage']) for event in terminals] == [(1, usage), (2, {**usage, 'partial':True})]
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


def test_task_replay_is_shared_paginated_and_fenced(tmp_path, monkeypatch):
    from sqlalchemy import update
    from sqlalchemy.orm import Session
    from workbench.jobs.models import Job

    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            tools.emit_event({'tool':'read_knowledge', 'resource_type':'knowledge', 'result':'completed',
                              'duration_ms':3, 'command':None, 'reason':None})
            return {'answer':'报告','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as other, TestClient(app) as anonymous:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'任务','prompt':'秘密提示词','enabled':True,'inputs':[], 'tools':[], 'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session'); other.post('/api/guest/session')
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type,'inputs':{}}).json()['id']
        url = f'/api/guest/tasks/{task_id}/events'
        assert anonymous.get(url).status_code == 401
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        first = other.get(url, params={'limit':2}).json()
        assert [event['type'] for event in first['items']] == ['started','tool'] and first['has_more']
        last = other.get(url, params={'after':first['items'][-1]['id']}).json()
        assert [event['type'] for event in last['items']] == ['completed'] and not last['has_more']
        assert all(event['attempt'] == 1 for event in first['items'] + last['items'])
        assert '秘密提示词' not in str(first)
        assert other.get(url, params={'limit':0}).status_code == 422
        assert other.get('/api/guest/tasks/missing/events').status_code == 404
        with Session(app.state.engine) as db, db.begin():
            db.execute(update(Job).where(Job.id == task_id).values(state='queued', expires_at=None))
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        all_events = other.get(url).json()['items']
        assert [event['attempt'] for event in all_events] == [1,1,1,2,2,2]


def test_stale_task_worker_cannot_append_replay_or_complete(tmp_path, monkeypatch):
    from sqlalchemy import update
    from sqlalchemy.orm import Session
    from workbench.jobs.models import Job

    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            tools.token_usage = {'input':10,'output':5,'cache_read':0,'cache_write':0,'total':15,'partial':False}
            with Session(app.state.engine) as db, db.begin():
                db.execute(update(Job).where(Job.id == task_id).values(token=Job.token + 1))
            tools.emit_event({'tool':'read_knowledge', 'result':'completed'})
            return {'answer':'过期报告','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':[], 'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session')
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type,'inputs':{}}).json()['id']
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        events = guest.get(f'/api/guest/tasks/{task_id}/events').json()['items']
        assert [event['type'] for event in events] == ['started']
        task = guest.get(f'/api/guest/tasks/{task_id}').json()
        assert task['state'] == 'running' and task['report'] is None and task['usage'] is None


def test_task_replay_retains_only_latest_thousand_events(tmp_path, monkeypatch):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session
    from workbench.tasks.models import TaskEvent

    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            return {'answer':'报告','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':[], 'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session')
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':task_type,'inputs':{}}).json()['id']
        with Session(app.state.engine) as db, db.begin():
            db.add_all([TaskEvent(task_id=task_id, attempt=1, type='tool', created_at=1, details={}) for _ in range(1000)])
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.task_id == task_id)) == 1000
            assert db.scalar(select(TaskEvent.type).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id.desc()).limit(1)) == 'completed'
