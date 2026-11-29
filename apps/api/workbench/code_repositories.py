"""Administrator-managed project code roots and their configuration versions."""
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, ForeignKey, Integer, String, delete, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from workbench.audit import AuditEvent, record_audit
from workbench.db import Base
from workbench.logging_utils import log_event
from workbench.projects.models import Project, ProjectMember
from workbench.questions.agent import AgentError

logger = logging.getLogger('workbench.code_repositories')


class CodeRepository(Base):
    __tablename__ = 'code_repositories'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    path: Mapped[str] = mapped_column(String(4096), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class ProjectCodePolicy(Base):
    """Persist explicit configuration even after the last repository is removed."""
    __tablename__ = 'project_code_policies'
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class RepositoryInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1, max_length=4096)
    enabled: bool = True


class RepositoryUpdate(RepositoryInput):
    expected_version: int = Field(ge=1)


def serialize(row):
    return {'id':row.id, 'name':row.name, 'path':row.path, 'enabled':row.enabled, 'version':row.version}


def validate_path(path):
    candidate = Path(path)
    if not candidate.is_absolute() or candidate.is_symlink() or not candidate.is_dir():
        raise HTTPException(422, 'Code root must be an existing absolute directory')


def selected_repositories(db: Session, project_id: str, repository_ids: list[str]):
    if (not isinstance(repository_ids, list) or len(repository_ids) > 10 or
            any(not isinstance(item, str) for item in repository_ids) or len(set(repository_ids)) != len(repository_ids)):
        raise AgentError('code_repository_unavailable')
    if not repository_ids:
        return []
    rows = db.execute(select(CodeRepository.id, CodeRepository.name, CodeRepository.path, CodeRepository.version)
                      .where(CodeRepository.project_id == project_id, CodeRepository.enabled.is_(True),
                             CodeRepository.id.in_(repository_ids)).order_by(CodeRepository.id)).all()
    if len(rows) != len(repository_ids):
        raise AgentError('code_repository_unavailable')
    return [tuple(row) for row in rows]


def project_repository_catalog(db: Session, project_id: str):
    policy = db.get(ProjectCodePolicy, project_id)
    exists = db.scalar(select(CodeRepository.id).where(CodeRepository.project_id == project_id).limit(1)) is not None
    # Older versions had no policy row; their audit history preserves explicit removal.
    legacy_configured = False
    if policy is None and not exists:
        legacy_configured = db.scalar(select(AuditEvent.id).where(
            AuditEvent.action.in_(('code_repository.created', 'code_repository.updated', 'code_repository.deleted')),
            AuditEvent.details['project_id'].as_string() == project_id).limit(1)) is not None
    rows = db.execute(select(CodeRepository.id, CodeRepository.name, CodeRepository.path, CodeRepository.version)
                      .where(CodeRepository.project_id == project_id, CodeRepository.enabled.is_(True))
                      .order_by(CodeRepository.id).limit(11)).all()
    if len(rows) > 10:
        raise AgentError('code_repository_unavailable')
    return (policy.version if policy else 0, policy is not None or exists or legacy_configured, [tuple(row) for row in rows])


def install_code_repository_routes(app, engine, actor):
    def authorize(db, project_id, user, write=False):
        member = db.get(ProjectMember, (project_id, user))
        if member is None or member.role not in ('owner', 'maintainer'):
            raise HTTPException(404, 'Not found')
        if write and not db.execute(update(Project).where(Project.id == project_id).values(name=Project.name)).rowcount:
            raise HTTPException(404, 'Not found')

    def changed(db, user, request, project_id, repo_id, action):
        policy = db.get(ProjectCodePolicy, project_id)
        if policy is None:
            db.add(ProjectCodePolicy(project_id=project_id, version=1))
        else:
            policy.version += 1
        record_audit(db, actor_id=user, action=action, resource_id=repo_id,
                     request_id=request.state.request_id, details={'project_id':project_id})

    @app.get('/api/projects/{project_id}/code-repositories')
    def list_repositories(project_id: str, request: Request, limit: int = Query(50, ge=1, le=100),
                          offset: int = Query(0, ge=0, le=10000), x_user_id: str | None = Header(None),
                          x_principal_type: str | None = Header(None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            authorize(db, project_id, user)
            rows = db.scalars(select(CodeRepository).where(CodeRepository.project_id == project_id)
                              .order_by(CodeRepository.name, CodeRepository.id).offset(offset).limit(limit + 1)).all()
            return {'items':[serialize(row) for row in rows[:limit]], 'has_more':len(rows) > limit}

    @app.post('/api/projects/{project_id}/code-repositories', status_code=201)
    def create_repository(project_id: str, payload: RepositoryInput, request: Request,
                          x_user_id: str | None = Header(None), x_principal_type: str | None = Header(None),
                          x_csrf_token: str | None = Header(None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db:
            authorize(db, project_id, user)
        validate_path(payload.path)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user, True)
            row = CodeRepository(id=str(uuid4()), project_id=project_id, version=1, **payload.model_dump())
            db.add(row)
            changed(db, user, request, project_id, row.id, 'code_repository.created')
            result = serialize(row)
        log_event(logger, logging.INFO, 'code_repositories', 'repository_created', project_id=project_id,
                  repository_id=result['id'], request_id=request.state.request_id)
        return result

    @app.get('/api/projects/{project_id}/code-repositories/{repository_id}')
    def get_repository(project_id: str, repository_id: str, request: Request,
                       x_user_id: str | None = Header(None), x_principal_type: str | None = Header(None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            authorize(db, project_id, user)
            row = db.get(CodeRepository, repository_id)
            if row is None or row.project_id != project_id:
                raise HTTPException(404, 'Not found')
            return serialize(row)

    @app.put('/api/projects/{project_id}/code-repositories/{repository_id}')
    def update_repository(project_id: str, repository_id: str, payload: RepositoryUpdate, request: Request,
                          x_user_id: str | None = Header(None), x_principal_type: str | None = Header(None),
                          x_csrf_token: str | None = Header(None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db:
            authorize(db, project_id, user)
        validate_path(payload.path)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user, True)
            values = payload.model_dump(exclude={'expected_version'})
            values['version'] = payload.expected_version + 1
            count = db.execute(update(CodeRepository).where(CodeRepository.id == repository_id,
                               CodeRepository.project_id == project_id, CodeRepository.version == payload.expected_version)
                               .values(**values)).rowcount
            if not count:
                row = db.get(CodeRepository, repository_id)
                raise HTTPException(409 if row and row.project_id == project_id else 404, 'Version conflict or not found')
            changed(db, user, request, project_id, repository_id, 'code_repository.updated')
            result = serialize(db.get(CodeRepository, repository_id))
        log_event(logger, logging.INFO, 'code_repositories', 'repository_updated', project_id=project_id,
                  repository_id=repository_id, request_id=request.state.request_id)
        return result

    @app.delete('/api/projects/{project_id}/code-repositories/{repository_id}', status_code=204)
    def delete_repository(project_id: str, repository_id: str, request: Request, expected_version: int = Query(ge=1),
                          x_user_id: str | None = Header(None), x_principal_type: str | None = Header(None),
                          x_csrf_token: str | None = Header(None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            authorize(db, project_id, user, True)
            count = db.execute(delete(CodeRepository).where(CodeRepository.id == repository_id,
                               CodeRepository.project_id == project_id, CodeRepository.version == expected_version)).rowcount
            if not count:
                row = db.get(CodeRepository, repository_id)
                raise HTTPException(409 if row and row.project_id == project_id else 404, 'Version conflict or not found')
            changed(db, user, request, project_id, repository_id, 'code_repository.deleted')
        log_event(logger, logging.INFO, 'code_repositories', 'repository_deleted', project_id=project_id,
                  repository_id=repository_id, request_id=request.state.request_id)
        return Response(status_code=204)
