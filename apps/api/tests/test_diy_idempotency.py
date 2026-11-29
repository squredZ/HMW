from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from workbench.app import create_app
from workbench.jobs.models import Job


def test_file_task_retry_is_deduplicated_and_discards_replayed_uploads(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as other:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        definition = {'name':'文件检视','prompt':'分析','enabled':True,
                      'inputs':[{'key':'patch','label':'补丁','kind':'file','required':True}],
                      'tools':['list_resources','read_resource'],'knowledge_modules':[],'skill_ids':[],'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions',headers=csrf,json=definition).json()['id']
        guest.post('/api/guest/session'); other.post('/api/guest/session')
        headers = {'Idempotency-Key':str(uuid4())}
        def submit(client, data=b'content'):
            return client.post('/api/guest/tasks/with-files',headers=headers,
                               data={'project_id':project,'task_type_id':task_type,'inputs':'{}'},
                               files={'file:patch':('change.txt',data,'text/plain')})
        first, retry = submit(guest), submit(guest)
        assert first.status_code == retry.status_code == 202 and first.json() == retry.json()
        assert submit(guest,b'different').status_code == 409
        assert submit(other).json()['id'] != first.json()['id']
        assert owner.delete(f'/api/projects/{project}/task-definitions/{task_type}?expected_version=1',headers=csrf).status_code == 204
        assert submit(guest).json() == first.json()
        assert len(list(root.iterdir())) == 2
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(Job).where(Job.kind == 'diy_task')) == 2


def test_concurrent_text_task_retries_create_one_job(tmp_path):
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=tmp_path / 'objects')
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as second:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        definition = {'name':'检视','prompt':'分析','enabled':True,'inputs':[],'tools':[],
                      'knowledge_modules':[],'skill_ids':[],'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions',headers=csrf,json=definition).json()['id']
        guest.post('/api/guest/session'); second.cookies.set('hmw_guest',guest.cookies.get('hmw_guest'))
        headers = {'Idempotency-Key':str(uuid4())}
        payload = {'project_id':project,'task_type_id':task_type,'inputs':{}}
        def submit(client):
            return client.post('/api/guest/tasks',headers=headers,json=payload)
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(submit,(guest,second)))
        assert [response.status_code for response in responses] == [202,202]
        assert responses[0].json() == responses[1].json()
        assert guest.post('/api/guest/tasks',headers={'Idempotency-Key':'invalid'},json=payload).status_code == 422
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(Job).where(Job.kind == 'diy_task')) == 1


def test_concurrent_file_retries_leave_one_upload(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as second:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        definition = {'name':'附件','prompt':'分析','enabled':True,'inputs':[{'key':'file','label':'文件','kind':'file','required':True}],
                      'tools':['list_resources','read_resource'],'knowledge_modules':[],'skill_ids':[],'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions',headers=csrf,json=definition).json()['id']
        guest.post('/api/guest/session'); second.cookies.set('hmw_guest',guest.cookies.get('hmw_guest'))
        headers = {'Idempotency-Key':str(uuid4())}
        def submit(client):
            return client.post('/api/guest/tasks/with-files',headers=headers,
                               data={'project_id':project,'task_type_id':task_type,'inputs':'{}'},
                               files={'file:file':('change.txt',b'content','text/plain')})
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(submit,(guest,second)))
        assert [response.status_code for response in responses] == [202,202]
        assert responses[0].json() == responses[1].json()
        assert len(list(root.iterdir())) == 1
