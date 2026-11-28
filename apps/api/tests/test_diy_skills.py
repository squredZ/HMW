import logging

from fastapi.testclient import TestClient

from workbench.app import create_app
from workbench.tasks import worker


def headers():
    return {'X-User-ID':'owner','X-Principal-Type':'human_session','X-CSRF-Token':'test'}


def setup_task(app, owner, guest, skill_ids):
    project = owner.post('/api/projects', headers=headers(), json={'name':'项目'}).json()['id']
    ids = [owner.post(f'/api/projects/{project}/skills', headers=headers(),
                      json={'name':name,'module':'通信','content':content}).json()['id'] for name, content in skill_ids]
    definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':[], 'knowledge_modules':[],
                  'skill_ids':ids,'code_repository_ids':[]}
    type_id = owner.post(f'/api/projects/{project}/task-definitions', headers=headers(), json=definition).json()['id']
    guest.post('/api/guest/session')
    return project, ids, type_id


def test_diy_loads_selected_project_skills_without_logging_content(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    calls = []
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            calls.append((question,prompt,tool_names))
            return {'answer':'报告','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        project, ids, type_id = setup_task(app, owner, guest, [('排查','不应进入日志的技能内容')])
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'][0]['id'] == type_id
        task = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}})
        assert task.status_code == 202 and worker.process_task_one(app.state.engine, root, config, 'worker')
        assert guest.get('/api/guest/tasks/' + task.json()['id']).json()['state'] == 'completed'
        assert '不应进入日志的技能内容' in calls[0][0] and '排查' in calls[0][0]
        assert '不应进入日志的技能内容' not in caplog.text


def test_changed_or_revoked_skill_prevents_diy_report_publication(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    with TestClient(app) as owner, TestClient(app) as guest:
        project, ids, type_id = setup_task(app, owner, guest, [('排查','旧步骤')])
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).json()['id']
        class Agent:
            def run_task(self, question, tools, *, prompt, tool_names):
                assert owner.delete(f'/api/projects/{project}/skills/{ids[0]}', headers=headers()).status_code == 200
                return {'answer':'不应发布','citations':[]}
        monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        result = guest.get('/api/guest/tasks/' + task_id).json()
        assert result['state'] == 'failed' and result['reason'] == 'skill_changed' and result['report'] is None
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'] == []
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).status_code == 409


def test_diy_rejects_cross_project_or_revoked_skills(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, *args, **kwargs):
            raise AssertionError('revoked skill must not reach the agent')
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        project, ids, type_id = setup_task(app, owner, guest, [('排查','项目步骤')])
        task_id = guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).json()['id']
        assert owner.delete(f'/api/projects/{project}/skills/{ids[0]}', headers=headers()).status_code == 200
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        assert guest.get('/api/guest/tasks/' + task_id).json()['reason'] == 'skill_unavailable'
        other = owner.post('/api/projects', headers=headers(), json={'name':'其他'}).json()['id']
        foreign = owner.post(f'/api/projects/{other}/skills', headers=headers(), json={'name':'外部','module':'通信','content':'跨项目'}).json()['id']
        definition = {'name':'越界','prompt':'分析','enabled':True,'inputs':[], 'tools':[], 'knowledge_modules':[],
                      'skill_ids':[foreign],'code_repository_ids':[]}
        foreign_type = owner.post(f'/api/projects/{project}/task-definitions', headers=headers(), json=definition).json()['id']
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':foreign_type,'inputs':{}}).status_code == 409


def test_diy_rejects_skills_exceeding_combined_byte_limit(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'},
                     storage_root=tmp_path / 'objects')
    with TestClient(app) as owner, TestClient(app) as guest:
        skills = [(f'步骤{index}', '排' * 8000) for index in range(3)]
        project, _, type_id = setup_task(app, owner, guest, skills)
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'] == []
        assert guest.post('/api/guest/tasks', json={'project_id':project,'task_type_id':type_id,'inputs':{}}).status_code == 409
