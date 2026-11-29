"""Verify that the sample evidence is consistent with its runnable code."""

from pathlib import Path
import runpy

from fastapi.testclient import TestClient

from workbench.app import create_app
from workbench.issues import analysis_worker
from workbench.jobs.worker import process_one
from workbench.tasks import worker as task_worker


DEMO = Path(__file__).resolve().parents[3] / 'examples' / 'order-demo'


def test_checkout_demo_reproduces_the_reported_amount():
    checkout = runpy.run_path(str(DEMO / 'code' / 'checkout.py'))
    actual = checkout['payable_cents'](2500, 2, 500)
    assert actual == -45000
    assert f'payable_cents={actual}' in (DEMO / 'logs' / 'checkout.txt').read_text()
    assert '应付 4500 分' in (DEMO / 'knowledge' / 'checkout.md').read_text()


def test_demo_materials_work_through_issue_and_diy_tasks(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    config = tmp_path / 'config.toml'
    config.write_text('')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    observations = []

    class DemoAgent:
        def explore(self, question, history, library):
            documents = library.list_documents()['documents']
            observations.append(('question_knowledge', '应付 4500 分' in library.read_document(documents[0]['id'])['text']))
            if history:
                observations.append(('question_history', history[0]['question'] == '订单应付多少？'))
            return {'answer':'按结算规则应付 4500 分 [1]。', 'citations':[1]}

        def analyze(self, question, tools):
            observations.append(('issue_skill', '读取问题日志' in question))
            observations.append(('issue_log', 'payable_cents=-45000' in tools.read_resource('log', 'checkout.txt', 0)['text']))
            observations.append(('issue_code', 'discount_cents * 100' in tools.read_resource('code', f'{repo_id}/checkout.py', 0)['text']))
            documents = tools.library.list_documents()['documents']
            observations.append(('issue_knowledge', '应付 4500 分' in tools.library.read_document(documents[0]['id'])['text']))
            return {'answer':'示例问题分析报告', 'citations':[]}

        def run_task(self, question, tools, *, prompt, tool_names):
            observations.append(('task_skill', '读取问题日志' in question))
            observations.append(('task_file', 'discount_cents * 100' in tools.read_resource('input', 'change.diff', 0)['text']))
            observations.append(('task_code', 'discount_cents * 100' in tools.read_resource('code', f'{repo_id}/checkout.py', 0)['text']))
            documents = tools.library.list_documents()['documents']
            observations.append(('task_knowledge', '应付 4500 分' in tools.library.read_document(documents[0]['id'])['text']))
            return {'answer':'# 示例代码检视报告', 'citations':[]}

    monkeypatch.setattr(analysis_worker, 'load_agent', lambda _:DemoAgent())
    monkeypatch.setattr(task_worker, 'load_agent', lambda _:DemoAgent())
    app.state.answer_agent = DemoAgent()
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner', 'password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'订单结算示例'}).json()['id']
        imported = owner.post(f'/api/projects/{project}/imports', headers=csrf, data={'module':'订单结算'},
                              files={'files':('checkout.md', (DEMO / 'knowledge' / 'checkout.md').read_bytes(), 'text/markdown')})
        assert imported.status_code == 202
        assert process_one(app.state.engine, root, 'import-worker')
        knowledge_id = owner.get('/api/imports/' + imported.json()['jobs'][0], headers=csrf).json()['result']['knowledge_id']
        assert owner.post('/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[knowledge_id]}).status_code == 200
        skill = owner.post(f'/api/projects/{project}/skills', headers=csrf,
                           json={'name':'订单结算排查', 'module':'订单结算', 'content':(DEMO / 'skills' / 'checkout-investigation.md').read_text()})
        assert skill.status_code == 201
        repository = owner.post(f'/api/projects/{project}/code-repositories', headers=csrf,
                                json={'name':'示例工程', 'path':str(DEMO / 'code'), 'enabled':True})
        assert repository.status_code == 201
        repo_id = repository.json()['id']
        definition = {'name':'订单代码检视', 'prompt':'检视变更', 'enabled':True,
                      'inputs':[{'key':'description', 'label':'检视说明', 'kind':'text', 'required':True},
                                {'key':'change', 'label':'代码变更', 'kind':'file', 'required':True}],
                      'tools':['list_knowledge','read_knowledge','list_resources','read_resource'],
                      'knowledge_modules':['订单结算'], 'skill_ids':[skill.json()['id']], 'code_repository_ids':[repo_id]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions', headers=csrf, json=definition)
        assert task_type.status_code == 201
        assert guest.post('/api/guest/session').status_code == 200
        conversation = 'd61d38a4-2512-43b0-9fd8-e1d10c9b272b'
        first = guest.post('/api/guest/questions', json={'project_id':project,'question':'订单应付多少？','conversation_id':conversation})
        assert first.status_code == 200 and first.json()['kind'] == 'generated'
        followup = guest.post('/api/guest/questions', json={'project_id':project,'question':'优惠超出总价呢？','conversation_id':conversation})
        assert followup.status_code == 200 and followup.json()['citations'] == [1]
        issue = guest.post('/api/guest/issues', data={'project_id':project,'module':'订单结算','description':'订单应付金额异常为负数'},
                           files={'log':('checkout.txt', (DEMO / 'logs' / 'checkout.txt').read_bytes(), 'text/plain')})
        assert issue.status_code == 201
        assert guest.post(f'/api/guest/issues/{issue.json()["id"]}/analyze').status_code == 202
        assert analysis_worker.process_analysis_one(app.state.engine, root, config)
        assert guest.get('/api/guest/issues').json()['items'][0]['analysis']['report'] == '示例问题分析报告'
        task = guest.post('/api/guest/tasks/with-files',
                          data={'project_id':project,'task_type_id':task_type.json()['id'], 'inputs':'{"description":"检查优惠计算"}'},
                          files={'file:change':('checkout-review.diff', (DEMO / 'changes' / 'checkout-review.diff').read_bytes(), 'text/plain')})
        assert task.status_code == 202
        assert task_worker.process_task_one(app.state.engine, root, config, 'task-worker')
        result = guest.get('/api/guest/tasks/' + task.json()['id']).json()
        assert result['state'] == 'completed' and result['report'] == '# 示例代码检视报告'
        events = guest.get('/api/guest/tasks/' + task.json()['id'] + '/events').json()['items']
        assert [event['type'] for event in events] == ['started', 'completed']
        assert len(observations) == 11 and all(value for _, value in observations), observations
