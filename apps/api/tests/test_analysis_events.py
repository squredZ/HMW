import json
import os
import sys

from fastapi.testclient import TestClient

from workbench.app import create_app
from workbench.issues import analysis_worker
from workbench.questions.agent import run_tool_process


def test_tool_event_contains_only_safe_metadata():
    class Evidence:
        evidence = []
    class Tools:
        library = Evidence()
        def __init__(self):
            self.events = []
        def read_resource(self, kind, path, offset):
            return {'text': 'private content'}
        def list_resources(self, kind, path, offset):
            return {}
        def emit_event(self, event):
            self.events.append(event)
    script = '''
import json, sys
sys.stdin.readline()
print(json.dumps({'type':'tool','name':'read_resource','args':{'kind':'code','path':'private-path','offset':0}}),flush=True)
sys.stdin.readline()
print(json.dumps({'type':'answer','answer':{'answer':'ok','citations':[]}}),flush=True)
'''
    tools = Tools()
    run_tool_process([sys.executable, '-u', '-c', script], {'settings':{}}, dict(os.environ), tools, timeout=5)
    assert len(tools.events) == 1
    assert tools.events[0]['tool'] == 'read_resource'
    assert tools.events[0]['resource_type'] == 'code'
    assert tools.events[0]['result'] == 'completed'
    assert 'private' not in json.dumps(tools.events)


def test_analysis_events_are_persistent_and_available_to_guests(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, dev_users={'owner':'password'}, storage_root=root)
    config = tmp_path / 'config.toml'
    config.write_text(f'[analysis]\ncode_root="{tmp_path.as_posix()}"\n')
    class Agent:
        def analyze(self, question, tools):
            tools.emit_event({'tool':'read_resource', 'resource_type':'code', 'result':'completed', 'duration_ms':2})
            return {'answer':'分析报告', 'citations':[]}
    monkeypatch.setattr(analysis_worker, 'load_agent', lambda _: Agent())
    with TestClient(app) as owner, TestClient(app) as guest, TestClient(app) as other:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        guest.post('/api/guest/session')
        other.post('/api/guest/session')
        issue = guest.post('/api/guest/issues', files={'project_id':(None,project),'module':(None,'模块'),'description':(None,'故障')}).json()['id']
        run = guest.post(f'/api/guest/issues/{issue}/analyze').json()['id']
        assert analysis_worker.process_analysis_one(app.state.engine, root, config)
        url = f'/api/guest/issues/{issue}/analyses/{run}/events'
        response = other.get(url)
        assert response.status_code == 200
        assert [event['type'] for event in response.json()['items']] == ['started','tool','completed']
        assert response.json()['items'][1]['details']['tool'] == 'read_resource'
        assert guest.get(f'/api/guest/issues/{issue}/analyses/missing/events').status_code == 404
        assert owner.get(url).status_code == 401
        history = owner.get(f'/api/issues/{issue}/analyses')
        assert history.status_code == 200 and history.headers['cache-control'] == 'no-store'
        assert history.json()['items'][0]['id'] == run
        owner_events = owner.get(f'/api/issues/{issue}/analyses/{run}/events')
        assert owner_events.status_code == 200 and owner_events.json() == response.json()
        assert guest.get(f'/api/issues/{issue}/analyses').status_code == 401
        assert owner.get(f'/api/issues/{issue}/analyses/missing/events').status_code == 404
        outsider = {'X-User-ID':'outsider', 'X-Principal-Type':'human_session'}
        assert other.get(f'/api/issues/{issue}/analyses', headers=outsider).status_code == 404
        assert other.get(f'/api/issues/{issue}/analyses/{run}/events', headers=outsider).status_code == 404
        assert owner.get(f'/api/issues/{issue}/analyses?limit=101').status_code == 422
        assert owner.delete(f'/api/issues/{issue}?expected_version=1', headers=csrf).status_code == 204
        assert owner.get(f'/api/issues/{issue}/analyses').status_code == 404
        assert owner.get(f'/api/issues/{issue}/analyses/{run}/events').status_code == 404
