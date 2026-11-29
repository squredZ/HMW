from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID


from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy.orm import Session
import pytest

from test_guest_questions import submit
from workbench.app import create_app
from workbench.knowledge.models import GuestPublication, KnowledgeVersion, SourceVersion
from workbench.questions.library import ProjectLibrary


def test_revision_moves_knowledge_module_only_when_published(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '知识内容', share=True)
        body = {'content':'知识内容', 'module':' 通信 '}
        assert guest.post(f'/api/knowledge/{original}/revisions', json=body).status_code == 401
        response = owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json=body)
        assert response.status_code == 201
        revised = response.json()['id']
        assert owner.get(f'/api/knowledge/{revised}').json()['module'] == '通信'
        old_library = ProjectLibrary(app.state.engine, 'owner', project, root, 100000, allowed_modules=['公共知识'])
        new_library = ProjectLibrary(app.state.engine, 'owner', project, root, 100000, allowed_modules=['通信'])
        assert [item['id'] for item in old_library.list_documents()['documents']] == [original]
        assert new_library.list_documents()['documents'] == []
        assert owner.post('/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[revised]}).status_code == 200
        assert old_library.list_documents()['documents'] == []
        assert [item['id'] for item in new_library.list_documents()['documents']] == [revised]
        assert owner.post(f'/api/knowledge/{revised}/revisions', headers=csrf,
                          json={'content':'知识内容','module':'\n'}).status_code == 422


def test_revised_knowledge_is_a_new_draft_and_replaces_original_on_publish(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '旧内容', share=True)
        guest.post('/api/guest/session')
        body = {'content':'新内容\n第二行'}
        assert guest.post(f'/api/knowledge/{original}/revisions', json=body).status_code == 401
        response = owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json=body)
        assert response.status_code == 201
        revised = response.json()['id']
        draft = owner.get(f'/api/knowledge/{revised}').json()
        assert draft['state'] == 'draft' and draft['content'] == body['content']
        assert owner.get('/api/sources/' + draft['source']['id'] + '/download').content == body['content'].encode()
        assert guest.get(f'/api/guest/knowledge/{original}').status_code == 200
        assert guest.get(f'/api/guest/knowledge/{revised}').status_code == 404
        assert owner.post('/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[revised], 'guest_visible':True}).status_code == 200
        assert owner.get(f'/api/knowledge/{original}').json()['state'] == 'retired'
        assert guest.get(f'/api/guest/knowledge/{original}').status_code == 404
        assert guest.get(f'/api/guest/knowledge/{revised}').json()['content'] == body['content']


def test_competing_revisions_only_one_can_replace_the_original(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '旧内容', share=False)
        revisions = [owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json={'content':text}).json()['id'] for text in ('甲','乙')]
        def publish(version):
            return owner.post('/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[version]}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(publish, revisions)) == [200,409]
        with Session(app.state.engine) as db:
            assert sorted(db.get(KnowledgeVersion, item).state for item in revisions) == ['draft','published']


def test_rejected_revision_does_not_leave_a_source_object(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', testing=True, storage_root=root)
    headers = {'X-User-ID':'owner', 'X-Principal-Type':'human_session', 'X-CSRF-Token':'test'}
    with TestClient(app) as owner:
        assert owner.post('/api/knowledge/missing/revisions', headers=headers, json={'content':'内容'}).status_code == 404
        assert not root.exists() or list(root.iterdir()) == []
        with Session(app.state.engine) as db:
            assert db.query(SourceVersion).count() == 0


def test_revision_does_not_delete_existing_file_on_key_collision(tmp_path, monkeypatch):
    from workbench.knowledge import routes
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '旧内容', share=False)
        collision = root / ('a' * 32); collision.write_bytes(b'keep')
        monkeypatch.setattr(routes, 'uuid4', lambda:UUID(hex='a' * 32))
        assert owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json={'content':'新内容'}).status_code == 500
        assert collision.read_bytes() == b'keep'


def test_revision_cleans_up_new_object_if_transaction_fails(tmp_path, monkeypatch):
    from workbench.knowledge import routes
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '旧内容', share=False)
        before = {path.name for path in root.iterdir()}
        def fail_audit(*args, **kwargs):
            raise RuntimeError('simulated transaction failure')
        monkeypatch.setattr(routes, 'record_audit', fail_audit)
        assert owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json={'content':'新内容'}).status_code == 500
        assert {path.name for path in root.iterdir()} == before
        with Session(app.state.engine) as db:
            assert db.query(KnowledgeVersion).count() == 1


def test_retired_or_nested_draft_cannot_be_revised(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '旧内容', share=False)
        draft = owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json={'content':'修订'}).json()['id']
        assert owner.get(f'/api/knowledge/{draft}').json()['can_revise'] is False
        assert owner.post(f'/api/knowledge/{draft}/revisions', headers=csrf, json={'content':'再修订'}).status_code == 409
        assert owner.post(f'/api/knowledge/{original}/retire', headers=csrf).status_code == 200
        assert owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json={'content':'再修订'}).status_code == 409
        assert owner.post('/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[draft]}).status_code == 409


def test_delete_knowledge_hides_draft_and_published_content_but_keeps_source(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner, TestClient(app) as guest:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        published = submit(owner, app, root, project, csrf, '公开内容', share=True)
        draft = submit(owner, app, root, project, csrf, '草稿内容', share=None)
        source = owner.get(f'/api/knowledge/{published}').json()['source']['id']
        guest.post('/api/guest/session')
        assert guest.delete(f'/api/knowledge/{published}').status_code == 401
        assert owner.delete(f'/api/knowledge/{published}', headers=csrf).status_code == 204
        assert owner.delete(f'/api/knowledge/{draft}', headers=csrf).status_code == 204
        assert owner.get(f'/api/projects/{project}/knowledge').json()['items'] == []
        assert owner.get(f'/api/knowledge/{published}').status_code == 404
        assert guest.get(f'/api/guest/knowledge/{published}').status_code == 404
        assert guest.get(f'/api/guest/sources/{source}/download').status_code == 404
        with Session(app.state.engine) as db:
            assert db.get(KnowledgeVersion, published).state == 'deleted'
            assert (root / db.get(SourceVersion, source).object_key).exists()


def test_delete_and_publish_draft_only_one_succeeds(tmp_path):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        draft = submit(owner, app, root, project, csrf, '草稿', share=None)
        with ThreadPoolExecutor(max_workers=2) as pool:
            deleted = pool.submit(owner.delete, f'/api/knowledge/{draft}', headers=csrf)
            published = pool.submit(owner.post, '/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[draft]})
            results = (deleted.result().status_code, published.result().status_code)
        # Publication may finish first, after which deletion is still allowed.
        assert results in ((204,409), (204,200))
        assert owner.get(f'/api/knowledge/{draft}').status_code == 404


def test_delete_and_visibility_change_cannot_reexpose_deleted_knowledge(tmp_path, monkeypatch):
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        version = submit(owner, app, root, project, csrf, '知识内容', share=False)
        visibility_ready, release_visibility = Event(), Event()
        original_scalar = Session.scalar
        def gated_scalar(session, statement, *args, **kwargs):
            result = original_scalar(session, statement, *args, **kwargs)
            if (getattr(statement, '_for_update_arg', None) is not None and
                    any(column.get('entity') is KnowledgeVersion for column in statement.column_descriptions)):
                visibility_ready.set()
                assert release_visibility.wait(5)
            return result
        monkeypatch.setattr(Session, 'scalar', gated_scalar)
        with ThreadPoolExecutor(max_workers=2) as pool:
            visibility = pool.submit(owner.put, f'/api/knowledge/{version}/guest-visibility', headers=csrf, json={'visible':True})
            try:
                assert visibility_ready.wait(5)
                deletion = pool.submit(owner.delete, f'/api/knowledge/{version}', headers=csrf)
                try:
                    deletion.result(timeout=1)
                except TimeoutError:
                    pass
            finally:
                release_visibility.set()
            result = (deletion.result(timeout=5).status_code, visibility.result(timeout=5).status_code)
        assert result in ((204,200), (204,409), (204,404))
        with Session(app.state.engine) as db:
            assert db.get(KnowledgeVersion, version).state == 'deleted'
            assert db.get(GuestPublication, version) is None


def test_replacement_invalidates_an_inflight_agent_evidence(tmp_path):
    from workbench.questions.library import ProjectLibrary
    root = tmp_path / 'objects'
    app = create_app(f'sqlite:///{tmp_path / "db.sqlite"}', dev_users={'owner':'password'}, storage_root=root)
    with TestClient(app) as owner:
        csrf = {'X-CSRF-Token':owner.post('/api/dev/session', json={'username':'owner','password':'password'}).json()['csrf_token']}
        project = owner.post('/api/projects', headers=csrf, json={'name':'项目'}).json()['id']
        original = submit(owner, app, root, project, csrf, '旧内容', share=False)
        library = ProjectLibrary(app.state.engine, 'owner', project, root, 50 * 1024 * 1024)
        library.list_documents()
        assert library.read_document(original)['text'] == '旧内容'
        revision = owner.post(f'/api/knowledge/{original}/revisions', headers=csrf, json={'content':'新内容'}).json()['id']
        assert owner.post('/api/knowledge/publish-batch', headers=csrf, json={'version_ids':[revision]}).status_code == 200
        with pytest.raises(HTTPException) as error:
            library.verified_evidence()
        assert error.value.status_code == 409
