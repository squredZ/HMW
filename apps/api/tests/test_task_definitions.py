from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor

from workbench.app import create_app


def headers(user='owner'):
    return {'X-User-ID': user, 'X-Principal-Type': 'human_session', 'X-CSRF-Token': 'test'}


def definition():
    return {
        'name': '代码检视', 'prompt': '检查代码变更', 'enabled': True,
        'inputs': [{'key': 'diff', 'label': '变更说明', 'kind': 'text', 'required': True},
                   {'key': 'log', 'label': '附件', 'kind': 'file', 'required': False}],
        'tools': ['list_resources', 'read_resource'], 'knowledge_modules': ['公共知识'],
        'skill_ids': ['skill-1'], 'code_repository_ids': ['repository-1'],
    }


def test_task_definition_crud_and_version_conflict(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name': '项目'}).json()['id']
        url = f'/api/projects/{project}/task-definitions'
        created = client.post(url, headers=headers(), json=definition())
        assert created.status_code == 201
        task = created.json()
        assert task['version'] == 1 and task['inputs'] == definition()['inputs']
        assert client.get(url, headers=headers()).json()['items'] == [task]
        assert client.get(f'{url}/{task["id"]}', headers=headers()).json() == task
        updated = client.put(f'{url}/{task["id"]}', headers=headers(),
                             json={**definition(), 'name': '新名称', 'expected_version': 1})
        assert updated.status_code == 200 and updated.json()['version'] == 2
        assert client.put(f'{url}/{task["id"]}', headers=headers(),
                          json={**definition(), 'expected_version': 1}).status_code == 409
        assert client.delete(f'{url}/{task["id"]}?expected_version=1', headers=headers()).status_code == 409
        assert client.delete(f'{url}/{task["id"]}?expected_version=2', headers=headers()).status_code == 204
        assert client.get(url, headers=headers()).json()['items'] == []


def test_task_definition_rejects_unauthorized_and_invalid_configuration(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name': '项目'}).json()['id']
        url = f'/api/projects/{project}/task-definitions'
        assert client.get(url, headers=headers('other')).status_code == 404
        assert client.post(url, headers=headers('other'), json=definition()).status_code == 404
        assert client.post(url, json=definition()).status_code == 401
        assert client.post(url, headers=headers(), json={**definition(), 'tools': ['shell']}).status_code == 422
        assert client.post(url, headers=headers(), json={**definition(), 'inputs': [definition()['inputs'][0]] * 2}).status_code == 422
        assert client.post(url, headers=headers(), json={**definition(), 'skill_ids':['same','same']}).status_code == 422
        assert client.post(url, headers=headers(), json={**definition(), 'inputs': [{'key': '../bad', 'label': 'bad', 'kind': 'file', 'required': True}]}).status_code == 422


def test_task_definition_normalizes_knowledge_modules_and_rejects_invalid_labels(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects',headers=headers(),json={'name':'项目'}).json()['id']
        url = f'/api/projects/{project}/task-definitions'
        response = client.post(url,headers=headers(),json={**definition(),'knowledge_modules':[' ＮＥＴ ', '公共知识']})
        assert response.status_code == 201 and response.json()['knowledge_modules'] == ['NET','公共知识']
        assert client.post(url,headers=headers(),json={**definition(),'knowledge_modules':['通信\u0000模块']}).status_code == 422
        assert client.post(url,headers=headers(),json={**definition(),'knowledge_modules':['ＮＥＴ','NET']}).status_code == 422


def test_concurrent_task_definition_updates_only_one_version_wins(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True)
    with TestClient(app) as client:
        project = client.post('/api/projects', headers=headers(), json={'name': '项目'}).json()['id']
        url = f'/api/projects/{project}/task-definitions'
        task_id = client.post(url, headers=headers(), json=definition()).json()['id']
        def update_task(name):
            return client.put(f'{url}/{task_id}', headers=headers(),
                              json={**definition(), 'name': name, 'expected_version': 1}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(update_task, ['first', 'second']))
        assert sorted(statuses) == [200, 409]
        assert client.get(f'{url}/{task_id}', headers=headers()).json()['version'] == 2
