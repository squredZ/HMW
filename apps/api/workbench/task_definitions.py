"""Project-scoped task configuration; definitions do not grant tool authority."""
import logging
from typing import Literal
from uuid import uuid4

from fastapi import Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, Boolean, Integer, String, Text, delete, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from workbench.audit import record_audit
from workbench.db import Base
from workbench.logging_utils import log_event
from workbench.knowledge.modules import module_name
from workbench.projects.models import ProjectMember
from workbench.tasks.availability import unavailable_reason

logger = logging.getLogger('workbench.task_definitions')
ToolName = Literal['list_resources', 'read_resource', 'run_command', 'list_knowledge', 'read_knowledge']


class TaskDefinition(Base):
    __tablename__ = 'task_definitions'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    inputs: Mapped[list] = mapped_column(JSON, nullable=False)
    tools: Mapped[list] = mapped_column(JSON, nullable=False)
    knowledge_modules: Mapped[list] = mapped_column(JSON, nullable=False)
    skill_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    code_repository_ids: Mapped[list] = mapped_column(JSON, nullable=False)


class TaskInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    key: str = Field(min_length=1, max_length=64, pattern=r'^[a-zA-Z][a-zA-Z0-9_]*$')
    label: str = Field(min_length=1, max_length=200)
    kind: Literal['text', 'file']
    required: bool


class DefinitionInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=8000)
    enabled: bool = False
    inputs: list[TaskInput] = Field(default_factory=list, max_length=20)
    tools: list[ToolName] = Field(default_factory=list, max_length=5)
    knowledge_modules: list[str] = Field(default_factory=list, max_length=50)
    skill_ids: list[str] = Field(default_factory=list, max_length=10)
    code_repository_ids: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode='after')
    def validate_items(self):
        keys = [item.key for item in self.inputs]
        if len(keys) != len(set(keys)) or len(self.tools) != len(set(self.tools)):
            raise ValueError('Duplicate input key or tool')
        if len(self.skill_ids) != len(set(self.skill_ids)):
            raise ValueError('Duplicate skill')
        if len(self.code_repository_ids) != len(set(self.code_repository_ids)):
            raise ValueError('Duplicate code repository')
        self.knowledge_modules = [module_name(module) for module in self.knowledge_modules]
        if len(self.knowledge_modules) != len(set(self.knowledge_modules)):
            raise ValueError('Duplicate knowledge module')
        if any(not item.strip() or len(item) > 64 for item in self.skill_ids + self.code_repository_ids):
            raise ValueError('Invalid resource identifier')
        return self


class DefinitionUpdate(DefinitionInput):
    expected_version: int = Field(ge=1)


def serialize(row: TaskDefinition) -> dict:
    return {key: getattr(row, key) for key in ('id', 'version', 'name', 'prompt', 'enabled', 'inputs', 'tools', 'knowledge_modules', 'skill_ids', 'code_repository_ids')}


def install_task_definition_routes(app, engine, actor):
    def authorize(db, project_id, user):
        member = db.get(ProjectMember, (project_id, user))
        if member is None or member.role not in ('owner', 'maintainer'):
            raise HTTPException(404, 'Not found')

    def audit(db, user, request, project_id, task_id, action, version):
        record_audit(db, actor_id=user, action=action, resource_id=task_id,
                     resource_version=version, request_id=request.state.request_id,
                     details={'project_id': project_id})
    def log_change(request, project_id, task_id, action, version):
        log_event(logger, logging.INFO, 'task_definitions', action, request_id=request.state.request_id,
                  project_id=project_id, task_definition_id=task_id, version=version)

    @app.get('/api/projects/{project_id}/task-definitions')
    def list_definitions(project_id: str, request: Request, limit: int = Query(default=50, ge=1, le=100),
                         offset: int = Query(default=0, ge=0, le=10000), x_user_id: str | None = Header(default=None),
                         x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            authorize(db, project_id, user)
            rows = db.scalars(select(TaskDefinition).where(TaskDefinition.project_id == project_id)
                              .order_by(TaskDefinition.name, TaskDefinition.id).offset(offset).limit(limit + 1)).all()
            return {'items': [serialize(row) for row in rows[:limit]], 'has_more': len(rows) > limit}

    @app.get('/api/projects/{project_id}/task-definitions/{task_id}')
    def get_definition(project_id: str, task_id: str, request: Request,
                       x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            authorize(db, project_id, user)
            row = db.get(TaskDefinition, task_id)
            if row is None or row.project_id != project_id:
                raise HTTPException(404, 'Not found')
            return serialize(row)

    @app.get('/api/projects/{project_id}/task-definitions/{task_id}/availability')
    def task_availability(project_id: str, task_id: str, request: Request, response: Response,
                          x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None)):
        # Imported here because the tool registry uses TaskDefinition's ToolName type.
        from workbench.tool_catalog import effective_tools
        user = actor(request, x_user_id, x_principal_type, None)
        response.headers['Cache-Control'] = 'no-store'
        with Session(engine) as db:
            authorize(db, project_id, user)
            row = db.get(TaskDefinition, task_id)
            if row is None or row.project_id != project_id:
                raise HTTPException(404, 'Not found')
            _, allowed_tools = effective_tools(db, project_id)
            reason = unavailable_reason(db, row, allowed_tools)
            return {'available':reason is None, 'reason':reason}

    @app.post('/api/projects/{project_id}/task-definitions', status_code=201)
    def create_definition(project_id: str, payload: DefinitionInput, request: Request,
                          x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None),
                          x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user)
            row = TaskDefinition(id=str(uuid4()), project_id=project_id, version=1, **payload.model_dump())
            db.add(row)
            audit(db, user, request, project_id, row.id, 'task_definition.created', 1)
            result = serialize(row)
        log_change(request, project_id, result['id'], 'task_definition.created', 1)
        return result

    @app.put('/api/projects/{project_id}/task-definitions/{task_id}')
    def update_definition(project_id: str, task_id: str, payload: DefinitionUpdate, request: Request,
                          x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None),
                          x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user)
            values = payload.model_dump(exclude={'expected_version'})
            values['version'] = payload.expected_version + 1
            changed = db.execute(update(TaskDefinition).where(TaskDefinition.id == task_id,
                                 TaskDefinition.project_id == project_id, TaskDefinition.version == payload.expected_version)
                                 .values(**values)).rowcount
            if not changed:
                row = db.get(TaskDefinition, task_id)
                raise HTTPException(409 if row and row.project_id == project_id else 404, 'Version conflict or not found')
            audit(db, user, request, project_id, task_id, 'task_definition.updated', values['version'])
            result = serialize(db.get(TaskDefinition, task_id))
        log_change(request, project_id, task_id, 'task_definition.updated', values['version'])
        return result

    @app.delete('/api/projects/{project_id}/task-definitions/{task_id}', status_code=204)
    def delete_definition(project_id: str, task_id: str, request: Request, expected_version: int = Query(ge=1),
                          x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None),
                          x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user)
            changed = db.execute(delete(TaskDefinition).where(TaskDefinition.id == task_id,
                                 TaskDefinition.project_id == project_id, TaskDefinition.version == expected_version)).rowcount
            if not changed:
                row = db.get(TaskDefinition, task_id)
                raise HTTPException(409 if row and row.project_id == project_id else 404, 'Version conflict or not found')
            audit(db, user, request, project_id, task_id, 'task_definition.deleted', expected_version)
        log_change(request, project_id, task_id, 'task_definition.deleted', expected_version)
        return Response(status_code=204)
