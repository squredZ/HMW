"""Guest task submission with immutable configuration snapshots."""
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from workbench.audit import record_audit
from workbench.code_repositories import selected_repositories
from workbench.jobs.models import Job
from workbench.issues.read_tools import AnalysisReadTools
from workbench.logging_utils import log_event
from workbench.projects.models import Project
from workbench.task_definitions import TaskDefinition, serialize
from workbench.tool_catalog import effective_tools
from workbench.tasks.skills import selected_skills
from workbench.tasks.models import TaskEvent, TaskSubmissionKey
from workbench.questions.agent import AgentError

logger = logging.getLogger('workbench.tasks')


class TaskSubmission(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str = Field(min_length=1, max_length=64)
    task_type_id: str = Field(min_length=1, max_length=64)
    inputs: dict[str, str] = Field(max_length=20)


def supported(db, row):
    # Unsupported resources are hidden until their access and upload lifecycle is implemented.
    if any(item.get('kind') not in ('text', 'file') for item in row.inputs):
        return False
    if (row.code_repository_ids or any(item['kind'] == 'file' for item in row.inputs)) and not {'list_resources', 'read_resource'}.issubset(row.tools):
        return False
    try:
        selected_skills(db, row.project_id, row.skill_ids)
        selected_repositories(db, row.project_id, row.code_repository_ids)
    except AgentError:
        return False
    return True


def install_task_routes(app, engine, require_guest, owner_id, object_root: Path):
    def retry_digest(request):
        value = request.headers.get('idempotency-key')
        if value is None:
            return None
        try:
            if len(value) > 36:
                raise ValueError('key too long')
            return hashlib.sha256(str(UUID(value)).encode('ascii')).hexdigest()
        except (ValueError, AttributeError) as exc:
            raise HTTPException(422, 'Invalid idempotency key') from exc

    def replay(db, visitor, key, digest):
        if key is None:
            return None
        previous = db.get(TaskSubmissionKey, (visitor, key))
        if previous is None:
            return None
        if previous.payload_digest != digest:
            raise HTTPException(409, 'Idempotency key already used for a different task')
        return {'id':previous.task_id, 'state':'queued'}

    @app.get('/api/guest/projects/{project_id}/task-types')
    def list_types(project_id: str, request: Request):
        require_guest(request)
        with Session(engine) as db:
            if not db.scalar(select(Project.id).where(Project.id == project_id, Project.owner == owner_id)):
                raise HTTPException(404, 'Not found')
            rows = db.scalars(select(TaskDefinition).where(TaskDefinition.project_id == project_id,
                              TaskDefinition.enabled.is_(True)).order_by(TaskDefinition.name, TaskDefinition.id).limit(100)).all()
            _, allowed_tools = effective_tools(db, project_id)
            return {'items':[{'id':row.id, 'name':row.name, 'inputs':row.inputs} for row in rows
                             if supported(db, row) and set(row.tools).issubset(allowed_tools)]}

    def enqueue(payload: TaskSubmission, request: Request, visitor: str, files: dict, key: str | None, file_identity: dict):
        fingerprint = {'project_id':payload.project_id, 'task_type_id':payload.task_type_id,
                       'inputs':payload.inputs, 'files':file_identity}
        digest = hashlib.sha256(json.dumps(fingerprint, ensure_ascii=False, sort_keys=True,
                                           separators=(',', ':')).encode('utf-8')).hexdigest()
        with Session(engine) as db:
            previous = replay(db, visitor, key, digest)
        if previous:
            log_event(logger, logging.INFO, 'tasks', 'task_submission_replayed', task_id=previous['id'],
                      project_id=payload.project_id, request_id=request.state.request_id)
            return previous, False
        try:
            return create_task(payload, request, visitor, files, key, digest)
        except IntegrityError:
            if key is None:
                raise
            with Session(engine) as db:
                previous = replay(db, visitor, key, digest)
            if previous is None:
                raise
            log_event(logger, logging.INFO, 'tasks', 'task_submission_replayed', task_id=previous['id'],
                      project_id=payload.project_id, request_id=request.state.request_id)
            return previous, False

    def create_task(payload, request, visitor, files, key, digest):
        with Session(engine) as db, db.begin():
            # Serialize with another submission and with edits to this definition.
            locked = db.execute(update(TaskDefinition).where(TaskDefinition.id == payload.task_type_id,
                                TaskDefinition.project_id == payload.project_id,
                                TaskDefinition.project_id.in_(select(Project.id).where(Project.owner == owner_id)),
                                TaskDefinition.enabled.is_(True)).values(version=TaskDefinition.version)).rowcount
            if key is not None:
                previous = replay(db, visitor, key, digest)
                if previous:
                    log_event(logger, logging.INFO, 'tasks', 'task_submission_replayed', task_id=previous['id'],
                              project_id=payload.project_id, request_id=request.state.request_id)
                    return previous, False
            if not locked:
                raise HTTPException(404, 'Not found')
            row = db.scalar(select(TaskDefinition).join(Project, Project.id == TaskDefinition.project_id)
                            .where(TaskDefinition.id == payload.task_type_id, Project.id == payload.project_id,
                                   Project.owner == owner_id, TaskDefinition.enabled.is_(True)).with_for_update())
            if row is None:
                raise HTTPException(404, 'Not found')
            _, allowed_tools = effective_tools(db, payload.project_id)
            if not supported(db, row) or not set(row.tools).issubset(allowed_tools):
                raise HTTPException(409, 'Task type is not available yet')
            fields = {item['key']:item for item in row.inputs}
            text_fields = {key:item for key, item in fields.items() if item['kind'] == 'text'}
            file_fields = {key:item for key, item in fields.items() if item['kind'] == 'file'}
            if (set(payload.inputs) - set(text_fields) or set(files) - set(file_fields) or
                    any(item['required'] and not payload.inputs.get(key, '').strip() for key, item in text_fields.items()) or
                    any(item['required'] and key not in files for key, item in file_fields.items()) or
                    any(len(value) > 10000 for value in payload.inputs.values()) or
                    sum(len(value.encode('utf-8')) for value in payload.inputs.values()) > 40000):
                raise HTTPException(422, 'Invalid task input')
            task_id = str(uuid4())
            snapshot = serialize(row)
            db.add(Job(id=task_id, kind='diy_task', state='queued', created_at=datetime.now(timezone.utc).timestamp(),
                       token=0, payload={'project_id':payload.project_id, 'owner_id':owner_id,
                                         'definition':snapshot, 'inputs':payload.inputs, 'files':files,
                                         'request_id':request.state.request_id}))
            if key is not None:
                db.add(TaskSubmissionKey(visitor_id=visitor, key_digest=key, payload_digest=digest, task_id=task_id))
            record_audit(db, actor_id=visitor, action='task.requested', resource_id=task_id,
                         request_id=request.state.request_id, details={'project_id':payload.project_id, 'task_type_id':row.id})
        log_event(logger, logging.INFO, 'tasks', 'task_queued', task_id=task_id, project_id=payload.project_id,
                  request_id=request.state.request_id, task_type_id=payload.task_type_id)
        return {'id':task_id, 'state':'queued'}, True

    @app.post('/api/guest/tasks', status_code=202)
    def submit_task(payload: TaskSubmission, request: Request):
        visitor = require_guest(request)
        result, _ = enqueue(payload, request, visitor, {}, retry_digest(request), {})
        return result

    @app.post('/api/guest/tasks/with-files', status_code=202)
    async def submit_task_files(request: Request):
        visitor = require_guest(request)
        key_digest = retry_digest(request)
        paths = []
        committed = False
        try:
            async with request.form(max_files=20, max_fields=3) as form:
                items = list(form.multi_items())
                metadata = {key:value for key, value in items if key in ('project_id', 'task_type_id', 'inputs')}
                if any(sum(key == name for key, _ in items) != 1 for name in ('project_id', 'task_type_id', 'inputs')):
                    raise HTTPException(422, 'Invalid task metadata')
                try:
                    payload = TaskSubmission.model_validate({**metadata, 'inputs':json.loads(metadata['inputs'])})
                except (ValueError, TypeError) as exc:
                    raise HTTPException(422, 'Invalid task metadata') from exc
                files = {}
                file_identity = {}
                total_size = 0
                for key, upload in items:
                    if key in metadata:
                        continue
                    if not key.startswith('file:'):
                        raise HTTPException(422, 'Invalid task file')
                    key = key[5:]
                    if not isinstance(upload, UploadFile) or not key or key in files:
                        raise HTTPException(422, 'Invalid task file')
                    name = upload.filename or ''
                    if not name or len(name) > 255 or name != Path(name).name or '\\' in name:
                        raise HTTPException(422, 'Invalid task filename')
                    suffix = next((ext for ext in ('.tar.gz', '.tgz', '.zip', '.tar', '.rar') if name.lower().endswith(ext)), Path(name).suffix.lower())
                    if len(suffix) > 16 or any(c not in '.abcdefghijklmnopqrstuvwxyz0123456789' for c in suffix):
                        suffix = ''
                    if AnalysisReadTools._sensitive('file' + suffix):
                        raise HTTPException(422, 'Unsupported task filename')
                    object_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                    object_key = uuid4().hex
                    path = object_root / object_key
                    digest, size = hashlib.sha256(), 0
                    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as output:
                        paths.append(path)
                        while chunk := await upload.read(1024 * 1024):
                            size += len(chunk)
                            total_size += len(chunk)
                            if total_size > 10 * 1024 * 1024:
                                raise HTTPException(413, 'Task file exceeds size limit')
                            digest.update(chunk)
                            output.write(chunk)
                    if not size:
                        raise HTTPException(422, 'Task file is empty')
                    virtual_name = key + suffix
                    if AnalysisReadTools._sensitive(virtual_name) or virtual_name in {item['name'] for item in files.values()}:
                        virtual_name = 'file_' + uuid4().hex + suffix
                    files[key] = {'object_key':object_key, 'sha256':digest.hexdigest(), 'name':virtual_name}
                    file_identity[key] = {'filename':name, 'sha256':digest.hexdigest()}
                result, committed = enqueue(payload, request, visitor, files, key_digest, file_identity)
                return result
        finally:
            if not committed:
                for path in paths:
                    path.unlink(missing_ok=True)

    def task_view(job):
        result = job.result or {}
        return {'id':job.id, 'project_id':job.payload['project_id'], 'name':job.payload['definition']['name'],
                'state':job.state, 'created_at':job.created_at, 'report':result.get('report'), 'reason':result.get('reason'),
                'usage':result.get('usage')}

    @app.get('/api/guest/tasks')
    def list_tasks(request: Request, limit: int = 50, offset: int = 0):
        require_guest(request)
        if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
            raise HTTPException(422, 'Invalid pagination')
        with Session(engine) as db:
            rows = db.scalars(select(Job).where(Job.kind == 'diy_task', Job.payload['owner_id'].as_string() == owner_id)
                              .order_by(Job.created_at.desc(), Job.id.desc()).offset(offset).limit(limit + 1)).all()
            return {'items':[task_view(row) for row in rows[:limit]], 'has_more':len(rows) > limit}

    @app.get('/api/guest/tasks/{task_id}')
    def get_task(task_id: str, request: Request):
        require_guest(request)
        with Session(engine) as db:
            row = db.get(Job, task_id)
            if row is None or row.kind != 'diy_task' or row.payload.get('owner_id') != owner_id:
                raise HTTPException(404, 'Not found')
            return task_view(row)

    @app.get('/api/guest/tasks/{task_id}/events')
    def task_events(task_id: str, request: Request, after: int = 0, limit: int = 100):
        require_guest(request)
        if after < 0 or not 1 <= limit <= 100:
            raise HTTPException(422, 'Invalid pagination')
        with Session(engine) as db:
            job = db.get(Job, task_id)
            if job is None or job.kind != 'diy_task' or job.payload.get('owner_id') != owner_id:
                raise HTTPException(404, 'Not found')
            rows = db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.id > after)
                              .order_by(TaskEvent.id).limit(limit + 1)).all()
            return {'items':[{'id':row.id, 'attempt':row.attempt, 'type':row.type,
                              'created_at':row.created_at, 'details':row.details} for row in rows[:limit]],
                    'has_more':len(rows) > limit}
