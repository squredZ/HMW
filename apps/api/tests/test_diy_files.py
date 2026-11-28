from fastapi.testclient import TestClient

from workbench.app import create_app
from workbench.tasks import worker


def test_guest_submits_file_and_agent_reads_it(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            entries = tools.list_resources('input', '', 0)['entries']
            assert [entry['name'] for entry in entries] == ['patch.txt']
            assert tools.read_resource('input', 'patch.txt', 0)['text'] == '变更内容'
            return {'answer':'已检视','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'文件检视','prompt':'分析','enabled':True,
                      'inputs':[{'key':'patch','label':'补丁','kind':'file','required':True}],
                      'tools':['list_resources','read_resource'], 'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session')
        assert guest.get(f'/api/guest/projects/{project}/task-types').json()['items'][0]['id'] == task_type
        bad = guest.post('/api/guest/tasks/with-files', data={'project_id':project,'task_type_id':task_type,'inputs':'{}'},
                         files={'file:other':('other.txt',b'data','text/plain')})
        assert bad.status_code == 422 and not list(root.iterdir())
        too_large = guest.post('/api/guest/tasks/with-files', data={'project_id':project,'task_type_id':task_type,'inputs':'{}'},
                               files={'file:patch':('large.txt',b'x' * (10 * 1024 * 1024 + 1),'text/plain')})
        assert too_large.status_code == 413 and not list(root.iterdir())
        response = guest.post('/api/guest/tasks/with-files', data={'project_id':project,'task_type_id':task_type,'inputs':'{}'},
                              files={'file:patch':('change.txt','变更内容'.encode(),'text/plain')})
        assert response.status_code == 202
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        task = guest.get('/api/guest/tasks/' + response.json()['id']).json()
        assert task['state'] == 'completed' and task['report'] == '已检视'


def test_modified_task_file_prevents_report(tmp_path, monkeypatch):
    from sqlalchemy.orm import Session
    from workbench.jobs.models import Job

    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'; config.write_text('')
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            with Session(app.state.engine) as db:
                key = db.get(Job, task_id).payload['files']['file']['object_key']
            (root / key).write_text('篡改')
            return {'answer':'不能发布','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        definition = {'name':'文件检视','prompt':'分析','enabled':True,
                      'inputs':[{'key':'file','label':'文件','kind':'file','required':True}],
                      'tools':['list_resources','read_resource'], 'knowledge_modules':[], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition).json()['id']
        guest.post('/api/guest/session')
        response = guest.post('/api/guest/tasks/with-files', data={'project_id':project,'task_type_id':task_type,'inputs':'{}'},
                              files={'file:file':('a.txt',b'original','text/plain')})
        task_id = response.json()['id']
        assert worker.process_task_one(app.state.engine, root, config, 'worker')
        result = guest.get('/api/guest/tasks/' + task_id).json()
        assert result['state'] == 'failed' and result['reason'] == 'input_file_changed' and result['report'] is None


def test_task_file_tools_isolate_files_and_read_archives(tmp_path):
    import hashlib
    import io
    import zipfile
    import pytest
    from workbench.tasks.files import TaskReadTools

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('folder/data.txt', '压缩内容')
    data = buffer.getvalue()
    (tmp_path / 'object').write_bytes(data)
    files = {'bundle':{'name':'bundle.zip','object_key':'object','sha256':hashlib.sha256(data).hexdigest()}}
    tools = TaskReadTools(files=files, storage_root=tmp_path)
    tools.verify_files()
    assert tools.list_resources('input', 'bundle.zip!/', 0)['entries'][0]['name'] == 'folder'
    assert tools.read_resource('input', 'bundle.zip!/folder/data.txt', 0)['text'] == '压缩内容'
    with pytest.raises(ValueError):
        tools.read_resource('input', '../object', 0)
