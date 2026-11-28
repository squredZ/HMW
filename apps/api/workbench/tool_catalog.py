"""Project tool registrations select from host-provided read-only capabilities."""
import logging

from fastapi import Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, ForeignKey, Integer, String, delete, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from workbench.audit import record_audit
from workbench.db import Base
from workbench.logging_utils import log_event
from workbench.projects.models import Project, ProjectMember
from workbench.task_definitions import ToolName

logger = logging.getLogger('workbench.tools')
CAPABILITIES = {'list_knowledge':'查看知识目录', 'read_knowledge':'阅读知识',
                'list_resources':'查看资源目录', 'read_resource':'阅读资源', 'run_command':'运行只读命令'}


class ProjectToolPolicy(Base):
    __tablename__ = 'project_tool_policies'
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class ProjectTool(Base):
    __tablename__ = 'project_tools'
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class ToolInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: ToolName
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default='', max_length=1000)
    enabled: bool = True


class ToolUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default='', max_length=1000)
    enabled: bool
    expected_version: int = Field(ge=1)


def effective_tools(db: Session, project_id: str) -> tuple[int, frozenset[str]]:
    """An absent policy preserves legacy behavior; an empty configured policy denies all."""
    policy = db.get(ProjectToolPolicy, project_id)
    if policy is None:
        return 0, frozenset(CAPABILITIES)
    names = db.scalars(select(ProjectTool.name).where(ProjectTool.project_id == project_id,
                                                      ProjectTool.enabled.is_(True))).all()
    return policy.version, frozenset(name for name in names if name in CAPABILITIES)


def serialize(row: ProjectTool) -> dict:
    return {'name':row.name, 'label':row.label, 'description':row.description,
            'enabled':row.enabled, 'version':row.version}


def install_tool_catalog_routes(app, engine, actor):
    def authorize(db, project_id, user, *, write=False):
        query = select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user)
        member = db.scalar(query.with_for_update() if write else query)
        if member is None or member.role not in ('owner','maintainer'):
            raise HTTPException(404, 'Not found')
        if write:
            # Serialize policy changes across processes, including on SQLite.
            if not db.execute(update(Project).where(Project.id == project_id).values(name=Project.name)).rowcount:
                raise HTTPException(404, 'Not found')

    def changed(db, user, request, project_id, name, action):
        policy = db.get(ProjectToolPolicy, project_id)
        if policy is None:
            version = 1
            db.add(ProjectToolPolicy(project_id=project_id, version=version))
        else:
            policy.version += 1
            version = policy.version
        record_audit(db, actor_id=user, action=action, resource_id=name,
                     request_id=request.state.request_id, details={'project_id':project_id})
        return version

    def log(request, project_id, name, action):
        log_event(logger, logging.INFO, 'tools', action, project_id=project_id,
                  tool=name, request_id=request.state.request_id)

    @app.get('/api/projects/{project_id}/tools')
    def list_tools(project_id: str, request: Request, x_user_id: str | None = Header(default=None),
                   x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            authorize(db, project_id, user)
            policy = db.get(ProjectToolPolicy, project_id)
            rows = db.scalars(select(ProjectTool).where(ProjectTool.project_id == project_id).order_by(ProjectTool.name)).all()
            return {'configured':policy is not None, 'items':[serialize(row) for row in rows],
                    'available':[{'name':name,'label':label} for name, label in CAPABILITIES.items()]}

    @app.post('/api/projects/{project_id}/tools', status_code=201)
    def create_tool(project_id: str, payload: ToolInput, request: Request, x_user_id: str | None = Header(default=None),
                    x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user, write=True)
            if db.get(ProjectTool, (project_id, payload.name)):
                raise HTTPException(409, 'Tool already registered')
            version = changed(db, user, request, project_id, payload.name, 'tool.created')
            row = ProjectTool(project_id=project_id, version=version, **payload.model_dump())
            db.add(row)
            result = serialize(row)
        log(request, project_id, payload.name, 'tool_created')
        return result

    @app.get('/api/projects/{project_id}/tools/{name}')
    def get_tool(project_id: str, name: str, request: Request, x_user_id: str | None = Header(default=None),
                 x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            authorize(db, project_id, user)
            row = db.get(ProjectTool, (project_id, name))
            if row is None:
                raise HTTPException(404, 'Not found')
            return serialize(row)

    @app.put('/api/projects/{project_id}/tools/{name}')
    def update_tool(project_id: str, name: str, payload: ToolUpdate, request: Request, x_user_id: str | None = Header(default=None),
                    x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user, write=True)
            row = db.get(ProjectTool, (project_id, name))
            if row is None:
                raise HTTPException(404, 'Not found')
            if row.version != payload.expected_version:
                raise HTTPException(409, 'Version conflict')
            row.label, row.description, row.enabled = payload.label, payload.description, payload.enabled
            row.version = changed(db, user, request, project_id, name, 'tool.updated')
            result = serialize(row)
        log(request, project_id, name, 'tool_updated')
        return result

    @app.delete('/api/projects/{project_id}/tools/{name}', status_code=204)
    def delete_tool(project_id: str, name: str, request: Request, expected_version: int = Query(ge=1),
                    x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None),
                    x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user, write=True)
            row = db.get(ProjectTool, (project_id, name))
            if row is None:
                raise HTTPException(404, 'Not found')
            if row.version != expected_version:
                raise HTTPException(409, 'Version conflict')
            db.execute(delete(ProjectTool).where(ProjectTool.project_id == project_id, ProjectTool.name == name))
            changed(db, user, request, project_id, name, 'tool.deleted')
        log(request, project_id, name, 'tool_deleted')
        return Response(status_code=204)
