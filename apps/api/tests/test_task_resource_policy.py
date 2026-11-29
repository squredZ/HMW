import os
import sys

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from test_guest_questions import submit
from workbench.app import create_app
from workbench.knowledge.models import KnowledgeVersion, SourceModule
from workbench.questions.agent import run_tool_process
from workbench.questions.library import ProjectLibrary


def test_knowledge_modules_limit_catalog_direct_reads_and_revalidation(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        public = submit(owner, app, root, project, csrf, '公共知识', share=False)
        selected = submit(owner, app, root, project, csrf, '网络知识', share=False)
        hidden = submit(owner, app, root, project, csrf, '存储知识', share=False)
        with Session(app.state.engine) as db, db.begin():
            db.get(SourceModule, db.get(KnowledgeVersion, selected).source_id).module = '网络'
            db.get(SourceModule, db.get(KnowledgeVersion, hidden).source_id).module = '存储'
        library = ProjectLibrary(app.state.engine, 'owner', project, root, 50 * 1024 * 1024,
                                 allowed_modules=['公共知识', '网络'])
        assert {item['id'] for item in library.list_documents()['documents']} == {public, selected}
        assert library.read_document(selected)['text'] == '网络知识'
        with pytest.raises(ValueError, match='document unavailable'):
            library.read_document(hidden)
        with Session(app.state.engine) as db, db.begin():
            db.get(SourceModule, db.get(KnowledgeVersion, selected).source_id).module = '存储'
        with pytest.raises(HTTPException) as error:
            library.verify_catalog()
        assert error.value.status_code == 409
        with pytest.raises(HTTPException):
            library.verified_evidence()
        empty = ProjectLibrary(app.state.engine, 'owner', project, root, 50 * 1024 * 1024, allowed_modules=[])
        assert empty.list_documents()['documents'] == []
        with pytest.raises(ValueError):
            empty.read_document(public)
        with pytest.raises(ValueError, match='invalid module policy'):
            ProjectLibrary(app.state.engine, 'owner', project, root, 50 * 1024 * 1024, allowed_modules=[None])


def test_normalized_task_module_limits_actual_task_knowledge(tmp_path, monkeypatch):
    from workbench.tasks import worker

    root = tmp_path / 'objects'
    config = tmp_path / 'config.toml'; config.write_text('')
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    seen = []
    class Agent:
        def run_task(self, question, tools, *, prompt, tool_names):
            documents = tools.library.list_documents()['documents']
            seen.extend(item['id'] for item in documents)
            assert tools.library.read_document(documents[0]['id'])['text'] == '网络知识'
            with pytest.raises(ValueError):
                tools.library.read_document(hidden)
            return {'answer':'报告','citations':[]}
    monkeypatch.setattr(worker, 'load_agent', lambda _:Agent())
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session',json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects',headers=csrf,json={'name':'项目'}).json()['id']
        selected = submit(owner,app,root,project,csrf,'网络知识',share=False)
        hidden = submit(owner,app,root,project,csrf,'公共知识',share=False)
        with Session(app.state.engine) as db, db.begin():
            db.get(SourceModule, db.get(KnowledgeVersion, selected).source_id).module = 'NET'
        definition = {'name':'任务','prompt':'分析','enabled':True,'inputs':[], 'tools':['list_knowledge','read_knowledge'],
                      'knowledge_modules':['ＮＥＴ'], 'skill_ids':[], 'code_repository_ids':[]}
        task_type = owner.post(f'/api/projects/{project}/task-definitions',headers=csrf,json=definition).json()['id']
        guest.post('/api/guest/session')
        task = guest.post('/api/guest/tasks',json={'project_id':project,'task_type_id':task_type,'inputs':{}}).json()['id']
        assert worker.process_task_one(app.state.engine,root,config,'worker')
        assert guest.get('/api/guest/tasks/' + task).json()['state'] == 'completed'
        assert seen == [selected]


def test_host_rejects_tools_outside_the_configured_allowlist():
    class Library:
        evidence = []
        allowed_tools = frozenset({'list_knowledge'})
        calls = 0
        def read_document(self, document_id, offset):
            self.calls += 1
            return {'text':'private'}
    script = '''
import json, sys
sys.stdin.readline()
print(json.dumps({'type':'tool','name':'read_knowledge','args':{'id':'doc','offset':0}}),flush=True)
response = json.loads(sys.stdin.readline())
print(json.dumps({'type':'answer','answer':{'answer':'blocked' if 'error' in response else 'leaked','citations':[]}}),flush=True)
'''
    library = Library()
    answer = run_tool_process([sys.executable, '-u', '-c', script], {'settings':{}}, dict(os.environ), library, timeout=5)
    assert answer['answer'] == 'blocked'
    assert library.calls == 0


def test_task_agent_applies_selected_tools_to_model_and_host(tmp_path, monkeypatch):
    from workbench.questions import agent as agent_module
    captured = {}
    class Tools:
        pass
    def run_process(command, payload, env, library, **kwargs):
        captured.update(payload)
        captured['host_tools'] = library.allowed_tools
        return {'answer':'报告', 'citations':[]}
    monkeypatch.setattr(agent_module.shutil, 'which', lambda _: 'node')
    monkeypatch.setattr(agent_module, 'run_tool_process', run_process)
    agent = agent_module.ReadonlyPiAgent({'api_key':'key','api_url':'https://example.com','model':'model'}, tmp_path / 'readonly.mjs')
    assert agent.run_task('输入', Tools(), prompt='检查代码', tool_names=['read_resource'])['answer'] == '报告'
    assert captured['tool_names'] == ['read_resource']
    assert captured['host_tools'] == frozenset({'read_resource'})
    assert '检查代码' in captured['question'] and '输入' in captured['question']
    with pytest.raises(agent_module.AgentError, match='invalid_tool'):
        agent.run_task('输入', Tools(), prompt='检查', tool_names=['shell'])


def test_task_knowledge_tool_uses_project_library_through_resource_bridge():
    from workbench.issues.read_tools import AnalysisReadTools
    from workbench.questions.agent import RestrictedTools
    class Knowledge:
        evidence = []
        def list_documents(self, offset):
            return {'documents':[{'id':'allowed'}], 'next_offset':None}
    script = '''
import json, sys
sys.stdin.readline()
print(json.dumps({'type':'tool','name':'list_knowledge','args':{'offset':0}}),flush=True)
response = json.loads(sys.stdin.readline())
print(json.dumps({'type':'answer','answer':{'answer':response['result']['documents'][0]['id'],'citations':[]}}),flush=True)
'''
    tools = RestrictedTools(AnalysisReadTools(library=Knowledge()), frozenset({'list_knowledge'}))
    answer = run_tool_process([sys.executable, '-u', '-c', script], {'settings':{}}, dict(os.environ), tools, timeout=5)
    assert answer['answer'] == 'allowed'
