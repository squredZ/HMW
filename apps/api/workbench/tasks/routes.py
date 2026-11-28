"""Guest task submission with immutable configuration snapshots."""
from datetime import datetime, timezone
import logging
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from workbench.audit import record_audit
from workbench.jobs.models import Job
from workbench.logging_utils import log_event
from workbench.projects.models import Project
from workbench.task_definitions import TaskDefinition, serialize
from workbench.tool_catalog import effective_tools
from workbench.tasks.skills import selected_skills
from workbench.tasks.models import TaskEvent
from workbench.questions.agent import AgentError

logger = logging.getLogger('workbench.tasks')


class TaskSubmission(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str = Field(min_length=1, max_length=64)
    task_type_id: str = Field(min_length=1, max_length=64)
    inputs: dict[str, str] = Field(max_length=20)


def supported(db, row):
    # Unsupported resources are hidden until their access and upload lifecycle is implemented.
    if row.code_repository_ids or any(item.get('kind') != 'text' for item in row.inputs):
        return False
    try:
        selected_skills(db, row.project_id, row.skill_ids)
    except AgentError:
        return False
    return True


def install_task_routes(app, engine, require_guest, owner_id):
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

    @app.post('/api/guest/tasks', status_code=202)
    def submit_task(payload: TaskSubmission, request: Request):
        visitor = require_guest(request)
        with Session(engine) as db, db.begin():
            row = db.scalar(select(TaskDefinition).join(Project, Project.id == TaskDefinition.project_id)
                            .where(TaskDefinition.id == payload.task_type_id, Project.id == payload.project_id,
                                   Project.owner == owner_id, TaskDefinition.enabled.is_(True)).with_for_update())
            if row is None:
                raise HTTPException(404, 'Not found')
            _, allowed_tools = effective_tools(db, payload.project_id)
            if not supported(db, row) or not set(row.tools).issubset(allowed_tools):
                raise HTTPException(409, 'Task type is not available yet')
            fields = {item['key']:item for item in row.inputs}
            if (set(payload.inputs) - set(fields) or
                    any(item['required'] and not payload.inputs.get(key, '').strip() for key, item in fields.items()) or
                    any(len(value) > 10000 for value in payload.inputs.values()) or
                    sum(len(value.encode('utf-8')) for value in payload.inputs.values()) > 40000):
                raise HTTPException(422, 'Invalid task input')
            task_id = str(uuid4())
            snapshot = serialize(row)
            db.add(Job(id=task_id, kind='diy_task', state='queued', created_at=datetime.now(timezone.utc).timestamp(),
                       token=0, payload={'project_id':payload.project_id, 'owner_id':owner_id,
                                         'definition':snapshot, 'inputs':payload.inputs,
                                         'request_id':request.state.request_id}))
            record_audit(db, actor_id=visitor, action='task.requested', resource_id=task_id,
                         request_id=request.state.request_id, details={'project_id':payload.project_id, 'task_type_id':row.id})
        log_event(logger, logging.INFO, 'tasks', 'task_queued', task_id=task_id, project_id=payload.project_id,
                  request_id=request.state.request_id, task_type_id=payload.task_type_id)
        return {'id':task_id, 'state':'queued'}

    def task_view(job):
        result = job.result or {}
        return {'id':job.id, 'project_id':job.payload['project_id'], 'name':job.payload['definition']['name'],
                'state':job.state, 'created_at':job.created_at, 'report':result.get('report'), 'reason':result.get('reason')}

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
