import logging
from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor
from typing import get_args

from workbench.app import create_app
from workbench.tasks import worker


def headers(user='owner'):
    return {'X-User-ID':user, 'X-Principal-Type':'human_session', 'X-CSRF-Token':'test'}


def test_project_tool_catalog_crud_and_empty_policy(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/tools'
        initial = client.get(url, headers=headers()).json()
        assert initial['configured'] is False and len(initial['available']) == 5
        assert client.get(url, headers=headers('other')).status_code == 404
        body = {'name':'read_knowledge','label':'阅读知识','description':'查询项目资料','enabled':True}
        assert client.post(url, headers=headers(), json={**body,'name':'shell'}).status_code == 422
        created = client.post(url, headers=headers(), json=body)
        assert created.status_code == 201 and created.json()['version'] == 1
        assert client.post(url, headers=headers(), json=body).status_code == 409
        listing = client.get(url, headers=headers()).json()
        assert listing['configured'] is True and listing['items'][0]['name'] == 'read_knowledge'
        assert client.get(f'{url}/read_knowledge', headers=headers()).json() == listing['items'][0]
        assert client.get(f'{url}/read_knowledge', headers=headers('other')).status_code == 404
        changed = client.put(f'{url}/read_knowledge', headers=headers(),
                             json={'label':'读取资料','description':'更新说明','enabled':False,'expected_version':1})
        assert changed.status_code == 200 and changed.json()['version'] == 2
        assert client.put(f'{url}/read_knowledge', headers=headers(),
                          json={'label':'旧内容','description':'','enabled':True,'expected_version':1}).status_code == 409
        assert client.delete(f'{url}/read_knowledge?expected_version=1', headers=headers()).status_code == 409
        assert client.delete(f'{url}/read_knowledge?expected_version=2', headers=headers()).status_code == 204
        final = client.get(url, headers=headers()).json()
        assert final['configured'] is True and final['items'] == []
        recreated = client.post(url, headers=headers(), json=body)
        assert recreated.status_code == 201 and recreated.json()['version'] > 2
        assert client.delete(f'{url}/read_knowledge?expected_version=1', headers=headers()).status_code == 409


def test_tool_audit_and_logs_exclude_administrator_notes(tmp_path, caplog):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from workbench.audit import AuditEvent
    caplog.set_level(logging.INFO, logger='workbench.tools')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        result = client.post(f'/api/projects/{project}/tools', headers=headers(),
                             json={'name':'read_knowledge','label':'阅读知识','description':'不应出现在日志中的内容'})
        assert result.status_code == 201
        with Session(app.state.engine) as db:
            assert db.scalar(select(AuditEvent).where(AuditEvent.action == 'tool.created', AuditEvent.resource_id == 'read_knowledge'))
        assert 'tool_created' in caplog.text and project in caplog.text
        assert '不应出现在日志中的内容' not in caplog.text


def test_catalog_and_runtime_use_the_same_fixed_capabilities():
    from workbench.questions.agent import TASK_TOOLS
    from workbench.task_definitions import ToolName
    from workbench.tool_catalog import CAPABILITIES
    assert set(CAPABILITIES) == set(TASK_TOOLS) == set(get_args(ToolName))


def test_competing_tool_updates_have_one_winner(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/tools'
        assert client.post(url, headers=headers(), json={'name':'read_knowledge','label':'阅读知识'}).status_code == 201
        def update_tool(label):
            return client.put(f'{url}/read_knowledge', headers=headers(),
                              json={'label':label,'description':'','enabled':True,'expected_version':1}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(update_tool, ['甲','乙'])) == [200,409]


def test_concurrent_initial_registrations_do_not_lose_policy_changes(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/tools'
        def create(name):
            return client.post(url, headers=headers(), json={'name':name,'label':name}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert list(pool.map(create, ['list_knowledge','read_knowledge'])) == [201,201]
        items = client.get(url, headers=headers()).json()['items']
        assert {item['name'] for item in items} == {'list_knowledge','read_knowledge'}
        assert len({item['version'] for item in items}) == 2


def test_tool_configuration_body_is_bounded_before_parsing(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        body = b'x' * (128 * 1024 + 1)
        assert client.post('/api/projects/p/tools', content=body, headers={'Content-Type':'application/json'}).status_code == 413
        assert client.put('/api/projects/p/tools/read_knowledge', content=body, headers={'Content-Type':'application/json'}).status_code == 413


def test_pi_adapter_exposes_only_permitted_tools(tmp_path, monkeypatch):
    from workbench.questions import agent as agent_module
    captured = []
    class Tools:
        allowed_tools = frozenset({'read_knowledge', 'read_resource'})
    def run_process(command, payload, env, library, **kwargs):
        captured.append(payload.get('tool_names'))
        return {'answer':'完成','citations':[]}
    monkeypatch.setattr(agent_module.shutil, 'which', lambda _: 'node')
    monkeypatch.setattr(agent_module, 'run_tool_process', run_process)
    agent = agent_module.ReadonlyPiAgent({'api_key':'key','api_url':'https://example.com','model':'model'}, tmp_path / 'readonly.mjs')
    agent.explore('问题', [], Tools())
    agent.analyze('分析', Tools())
    assert captured == [['read_knowledge'], ['read_resource']]


def test_task_cannot_run_unregistered_or_revoked_tools(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, *args, **kwargs):
            raise AssertionError('revoked tool must never reach agent')
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':['read_knowledge'],
                      'knowledge_modules':['公共知识'],'skill_ids':[], 'code_repository_ids':[]}
        type_id = owner.post(f'/api/projects/{project}/task-definitions', headers=headers(), json=definition).json()['id']
        guest.post('/api/guest/session')
        tool_url = f'/api/projects/{project}/tools'
        tool = {'name':'read_knowledge','label':'阅读知识','description':'','enabled':True}
        assert owner.post(tool_url, headers=headers(), json=tool).status_code == 201
        task = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}})
        assert task.status_code == 202
        assert owner.delete(f'{tool_url}/read_knowledge?expected_version=1', headers=headers()).status_code == 204
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'] == []
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).status_code == 409
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        result = guest.get('/api/guest/tasks/' + task.json()['id']).json()
        assert result['state'] == 'failed' and result['reason'] == 'tool_unavailable'


def test_policy_change_during_task_prevents_report_publication(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        tool_url = f'/api/projects/{project}/tools'
        assert owner.post(tool_url, headers=headers(), json={'name':'read_knowledge','label':'阅读知识','enabled':True}).status_code == 201
        definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':['read_knowledge'],
                      'knowledge_modules':['公共知识'],'skill_ids':[], 'code_repository_ids':[]}
        type_id = owner.post(f'/api/projects/{project}/task-definitions', headers=headers(), json=definition).json()['id']
        guest.post('/api/guest/session')
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).json()['id']
        class Agent:
            def run_task(self, question, tools, *, prompt, tool_names):
                assert owner.delete(f'{tool_url}/read_knowledge?expected_version=1', headers=headers()).status_code == 204
                return {'answer':'不应发布','citations':[]}
        monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        result = guest.get('/api/guest/tasks/' + task_id).json()
        assert result['state'] == 'failed' and result['reason'] == 'tool_policy_changed' and result['report'] is None


def test_question_agent_receives_policy_and_rejects_changes_during_execution(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'})
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/tools'
        assert owner.post(url, headers=headers(), json={'name':'list_knowledge','label':'目录'}).status_code == 201
        class Agent:
            def explore(self, question, history, library):
                assert library.allowed_tools == frozenset({'list_knowledge'})
                assert owner.delete(f'{url}/list_knowledge?expected_version=1', headers=headers()).status_code == 204
                return {'answer':'不应发布','citations':[]}
        app.state.answer_agent = Agent()
        guest.post('/api/guest/session')
        assert guest.post('/api/guest/questions', json={'project_id':project,'question':'你好'}).status_code == 409


def test_question_fallback_does_not_bypass_disabled_knowledge_read_tool(tmp_path):
    from test_guest_questions import submit
    from workbench.questions.agent import AgentError
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        submit(owner, app, root, project, csrf, '隐藏资料：接口版本 V9。', share=False)
        assert owner.post(f'/api/projects/{project}/tools', headers=csrf, json={'name':'list_knowledge','label':'目录'}).status_code == 201
        class Agent:
            def explore(self, question, history, library):
                raise AgentError('timeout')
        app.state.answer_agent = Agent()
        guest.post('/api/guest/session')
        response = guest.post('/api/guest/questions', json={'project_id':project,'question':'接口版本'})
        assert 'V9' not in response.text


def test_issue_analysis_receives_policy_and_rejects_changes_during_execution(tmp_path, monkeypatch):
    from workbench.issues import analysis_worker
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text(f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    with TestClient(app) as owner, TestClient(app) as guest:
        project = owner.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/tools'
        assert owner.post(url, headers=headers(), json={'name':'read_resource','label':'阅读资源'}).status_code == 201
        class Agent:
            def analyze(self, question, tools):
                assert tools.allowed_tools == frozenset({'read_resource'})
                assert owner.delete(f'{url}/read_resource?expected_version=1', headers=headers()).status_code == 204
                return {'answer':'不应发布','citations':[]}
        monkeypatch.setattr(analysis_worker, 'load_agent', lambda _:Agent())
        guest.post('/api/guest/session')
        issue = guest.post('/api/guest/issues', files={'project_id':(None,project),'module':(None,'通信'),'description':(None,'错误')}).json()['id']
        guest.post(f'/api/guest/issues/{issue}/analyze')
        assert analysis_worker.process_analysis_one(app.state.engine, root, config)
        result = guest.get('/api/guest/issues').json()['items'][0]['analysis']
        assert result['state'] == 'failed' and result['reason'] == 'tool_policy_changed' and result['report'] is None
