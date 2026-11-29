"""Authorized text imports, knowledge previews, publication and source downloads."""
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from workbench.audit import record_audit
from workbench.logging_utils import log_event
from workbench.jobs.models import Job
from workbench.knowledge.models import GuestPublication, KnowledgeVersion, KnowledgeRevision, SourceVersion, SourceModule, ProjectSkill
from workbench.knowledge.modules import PUBLIC_MODULE, module_name, module_key
from workbench.knowledge.source_access import verified_download
from workbench.projects.models import Project, ProjectMember


logger = logging.getLogger('workbench.knowledge')


class GuestVisibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visible: bool


class PublishBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_ids: list[str] = Field(min_length=1, max_length=100)
    guest_visible: bool = False


class KnowledgeRevisionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    content: str = Field(min_length=1, max_length=100000)
    module: str | None = Field(default=None, max_length=200)


class SkillInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    module: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=8000)


class SkillUpdate(SkillInput):
    expected_revision: str = Field(pattern=r'^[0-9a-f]{64}$')


def skill_revision(name: str, module: str, content: str) -> str:
    values = json.dumps([name, module, content], ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(values.encode('utf-8')).hexdigest()


def install_knowledge_routes(app: FastAPI, engine: Engine, actor, object_root: Path,
                             max_file_bytes: int, max_batch_files: int) -> None:
    def project_access(db: Session, project_id: str, user: str, *, maintain: bool = False) -> None:
        query = select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user)
        membership = db.scalar(query.with_for_update() if maintain else query)
        if membership is None or (maintain and membership.role not in ("owner", "maintainer")):
            raise HTTPException(404, "Not found")

    @app.get('/api/projects/{project_id}/modules')
    def list_modules(project_id: str, request: Request, x_user_id: str | None = Header(default=None),
                     x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            project_access(db, project_id, user, maintain=True)
            knowledge_modules = db.scalars(select(SourceModule.module).join(SourceVersion, SourceVersion.id == SourceModule.source_id)
                                           .where(SourceVersion.project_id == project_id).distinct().order_by(SourceModule.module).limit(500)).all()
            skill_modules = db.scalars(select(ProjectSkill.module).where(ProjectSkill.project_id == project_id,
                                                                           ProjectSkill.active.is_(True)).distinct().order_by(ProjectSkill.module).limit(500)).all()
        return sorted({PUBLIC_MODULE, *knowledge_modules, *skill_modules}, key=lambda item:(item != PUBLIC_MODULE, item))

    @app.get('/api/projects/{project_id}/skills')
    def list_skills(project_id: str, request: Request, limit: int = Query(default=50, ge=1, le=100),
                    offset: int = Query(default=0, ge=0, le=10000), x_user_id: str | None = Header(default=None),
                    x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            project_access(db, project_id, user, maintain=True)
            rows = db.scalars(select(ProjectSkill).where(ProjectSkill.project_id == project_id, ProjectSkill.active.is_(True))
                              .order_by(ProjectSkill.name, ProjectSkill.id).offset(offset).limit(limit + 1)).all()
            return {'items':[{'id':row.id, 'name':row.name, 'module':row.module, 'content':row.content,
                              'revision':skill_revision(row.name, row.module, row.content)} for row in rows[:limit]],
                    'has_more':len(rows) > limit}

    @app.post('/api/projects/{project_id}/skills', status_code=201)
    def create_skill(project_id: str, payload: SkillInput, request: Request, x_user_id: str | None = Header(default=None),
                     x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        try:
            module = module_name(payload.module)
            key = module_key(module)
        except ValueError as exc:
            raise HTTPException(422, 'Invalid module') from exc
        if len(payload.content.encode('utf-8')) > 24000:
            raise HTTPException(422, 'Skill is too large')
        skill_id = str(uuid4())
        with Session(engine) as db, db.begin():
            project_access(db, project_id, user, maintain=True)
            db.scalar(select(Project.id).where(Project.id == project_id).with_for_update())
            db.add(ProjectSkill(id=skill_id, project_id=project_id, module=module, module_key=key,
                                name=payload.name, content=payload.content, active=True))
            record_audit(db, actor_id=user, action='skill.created', resource_id=skill_id,
                         request_id=request.state.request_id, details={'project_id':project_id})
        log_event(logger, logging.INFO, 'skills', 'skill_created', request_id=request.state.request_id,
                  project_id=project_id, skill_id=skill_id)
        return {'id':skill_id, 'module':module, 'name':payload.name}

    @app.put('/api/projects/{project_id}/skills/{skill_id}')
    def update_skill(project_id: str, skill_id: str, payload: SkillUpdate, request: Request,
                     x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None),
                     x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        try:
            module = module_name(payload.module)
            key = module_key(module)
        except ValueError as exc:
            raise HTTPException(422, 'Invalid module') from exc
        if len(payload.content.encode('utf-8')) > 24000:
            raise HTTPException(422, 'Skill is too large')
        with Session(engine) as db, db.begin():
            project_access(db, project_id, user, maintain=True)
            db.scalar(select(Project.id).where(Project.id == project_id).with_for_update())
            row = db.get(ProjectSkill, skill_id)
            if row is None or row.project_id != project_id or not row.active:
                raise HTTPException(404, 'Not found')
            if skill_revision(row.name, row.module, row.content) != payload.expected_revision:
                raise HTTPException(409, 'Skill changed')
            changed = db.execute(update(ProjectSkill).where(ProjectSkill.id == skill_id, ProjectSkill.project_id == project_id,
                                 ProjectSkill.active.is_(True), ProjectSkill.name == row.name,
                                 ProjectSkill.module == row.module, ProjectSkill.content == row.content)
                                 .values(name=payload.name, module=module, module_key=key, content=payload.content)).rowcount
            if changed != 1:
                raise HTTPException(409, 'Skill changed')
            record_audit(db, actor_id=user, action='skill.updated', resource_id=skill_id,
                         request_id=request.state.request_id, details={'project_id':project_id})
        log_event(logger, logging.INFO, 'skills', 'skill_updated', request_id=request.state.request_id,
                  project_id=project_id, skill_id=skill_id)
        return {'id':skill_id, 'name':payload.name, 'module':module, 'content':payload.content,
                'revision':skill_revision(payload.name, module, payload.content)}

    @app.delete('/api/projects/{project_id}/skills/{skill_id}')
    def retire_skill(project_id: str, skill_id: str, request: Request, x_user_id: str | None = Header(default=None),
                     x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            project_access(db, project_id, user, maintain=True)
            db.scalar(select(Project.id).where(Project.id == project_id).with_for_update())
            changed = db.execute(update(ProjectSkill).where(ProjectSkill.id == skill_id, ProjectSkill.project_id == project_id,
                                                            ProjectSkill.active.is_(True)).values(active=False)).rowcount
            if changed != 1:
                raise HTTPException(404, 'Not found')
            record_audit(db, actor_id=user, action='skill.retired', resource_id=skill_id,
                         request_id=request.state.request_id, details={'project_id':project_id})
        log_event(logger, logging.INFO, 'skills', 'skill_retired', request_id=request.state.request_id,
                  project_id=project_id, skill_id=skill_id)
        return {'id':skill_id, 'active':False}

    @app.post("/api/projects/{project_id}/imports", status_code=202)
    async def import_text(project_id: str, request: Request, files: list[UploadFile] = File(...), module: str = Form(default=PUBLIC_MODULE), x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        try:
            module = module_name(module)
        except ValueError as exc:
            raise HTTPException(422, 'Invalid module') from exc
        if len(files) > max_batch_files:
            raise HTTPException(413, "Too many files in batch")
        with Session(engine) as db:
            project_access(db, project_id, user, maintain=True)
        staged: list[tuple[str, str, str, str]] = []
        paths: list[Path] = []
        committed = False
        try:
            object_root.mkdir(parents=True, exist_ok=True, mode=0o700)
            for upload in files:
                name = upload.filename or ""
                if not name or name != Path(name).name or "\\" in name or Path(name).suffix.lower() not in (".md", ".txt", ".docx", ".pptx", ".doc", ".ppt") or len(name) > 255:
                    raise HTTPException(422, "Unsupported document format")
                source_id, key = str(uuid4()), uuid4().hex
                path = object_root / key
                digest = hashlib.sha256()
                size = 0
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                    paths.append(path)
                    while chunk := await upload.read(1024 * 1024):
                        size += len(chunk)
                        if size > max_file_bytes:
                            raise HTTPException(413, "File exceeds configured size limit")
                        digest.update(chunk)
                        out.write(chunk)
                if size == 0:
                    raise HTTPException(422, "Empty files cannot be imported")
                staged.append((source_id, key, name, digest.hexdigest()))
            with Session(engine) as db, db.begin():
                project_access(db, project_id, user, maintain=True)
                jobs = []
                for source_id, key, name, digest in staged:
                    job_id = str(uuid4())
                    db.add(SourceVersion(id=source_id, project_id=project_id, filename=name, object_key=key, sha256=digest))
                    db.add(SourceModule(source_id=source_id, module=module))
                    db.add(Job(id=job_id, kind="import_text", payload={"source_id":source_id,"project_id":project_id,"actor_id":user,"request_id":request.state.request_id}, state="queued", created_at=datetime.now(timezone.utc).timestamp(), token=0))
                    record_audit(db, actor_id=user, action="knowledge.import.submitted", resource_id=source_id, request_id=request.state.request_id, details={"project_id":project_id, "job_id":job_id})
                    jobs.append(job_id)
            committed = True
            log_event(logger, logging.INFO, 'knowledge', 'imports_queued',
                      request_id=request.state.request_id, project_id=project_id, job_ids=jobs,
                      source_ids=[source_id for source_id, _, _, _ in staged], count=len(jobs))
            return {"jobs": jobs}
        finally:
            for upload in files:
                await upload.close()
            if not committed:
                for path in paths:
                    path.unlink(missing_ok=True)

    @app.get("/api/projects/{project_id}/imports")
    def list_imports(project_id: str, request: Request, limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0, le=10000), x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            project_access(db, project_id, user, maintain=True)
            rows = db.execute(
                select(Job, SourceVersion.filename)
                .join(SourceVersion, Job.payload["source_id"].as_string() == SourceVersion.id)
                .where(Job.kind == "import_text", SourceVersion.project_id == project_id,
                       Job.payload["project_id"].as_string() == project_id)
                .order_by(Job.created_at.desc(), Job.id.desc()).offset(offset).limit(limit)
            ).all()
            return {"jobs": [{"id":job.id, "state":job.state, "filename":filename,
                              "created_at":datetime.fromtimestamp(job.created_at, timezone.utc).isoformat()}
                             for job, filename in rows]}

    @app.get("/api/imports/{job_id}")
    def get_import(job_id: str, request: Request, x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            job = db.get(Job, job_id)
            if job is None or job.kind != "import_text":
                raise HTTPException(404, "Not found")
            project_access(db, job.payload["project_id"], user, maintain=True)
            return {"id":job.id, "state":job.state, "result":job.result}

    @app.get("/api/projects/{project_id}/knowledge")
    def list_knowledge(project_id: str, request: Request, state: Literal["draft", "published", "retired"] | None = None,
                       q: str = Query(default="", max_length=255), limit: int = Query(default=50, ge=1, le=100),
                       offset: int = Query(default=0, ge=0, le=10000), x_user_id: str | None = Header(default=None),
                       x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            project_access(db, project_id, user, maintain=True)
            query = (select(KnowledgeVersion.id, KnowledgeVersion.state, SourceVersion.filename, SourceModule.module,
                            GuestPublication.version_id.is_not(None).label("guest_visible"))
                     .join(SourceVersion, KnowledgeVersion.source_id == SourceVersion.id)
                     .outerjoin(SourceModule, SourceModule.source_id == SourceVersion.id)
                     .outerjoin(GuestPublication, GuestPublication.version_id == KnowledgeVersion.id)
                     .where(KnowledgeVersion.project_id == project_id, SourceVersion.project_id == project_id,
                            KnowledgeVersion.state != 'deleted'))
            if state:
                query = query.where(KnowledgeVersion.state == state)
            if q:
                query = query.where(SourceVersion.filename.contains(q, autoescape=True))
            rows = db.execute(query.order_by(KnowledgeVersion.id).offset(offset).limit(limit + 1)).all()
            return {"items": [{"id": row.id, "state": row.state, "filename": row.filename,
                               "module":row.module or PUBLIC_MODULE, "guest_visible": row.guest_visible} for row in rows[:limit]],
                    "has_more": len(rows) > limit}

    @app.post('/api/knowledge/{version_id}/revisions', status_code=201)
    def create_revision(version_id: str, payload: KnowledgeRevisionInput, request: Request,
                        x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None),
                        x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        try:
            raw = payload.content.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise HTTPException(422, 'Invalid revision content') from exc
        if not payload.content.strip() or '\x00' in payload.content or len(raw) > max_file_bytes:
            raise HTTPException(422, 'Invalid revision content')
        try:
            revised_module = module_name(payload.module) if payload.module is not None else None
        except ValueError as exc:
            raise HTTPException(422, 'Invalid module') from exc
        with Session(engine) as db:
            parent = db.get(KnowledgeVersion, version_id)
            if parent is None:
                raise HTTPException(404, 'Not found')
            project_access(db, parent.project_id, user, maintain=True)
            if parent.state not in ('draft', 'published') or (parent.state == 'draft' and db.get(KnowledgeRevision, parent.id)):
                raise HTTPException(409, 'Knowledge version cannot be revised')
            project_id = parent.project_id
        source_id, new_id, key = str(uuid4()), str(uuid4()), uuid4().hex
        path = object_root / key
        committed = False
        created = False
        try:
            object_root.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            try:
                stream = os.fdopen(fd, 'wb')
            except BaseException:
                os.close(fd)
                raise
            with stream:
                stream.write(raw)
            with Session(engine) as db, db.begin():
                # Membership precedes the parent lock, matching publication's lock order.
                project_access(db, project_id, user, maintain=True)
                locked = db.execute(update(KnowledgeVersion).where(KnowledgeVersion.id == version_id,
                                    KnowledgeVersion.project_id == project_id,
                                    KnowledgeVersion.state.in_(['draft', 'published']))
                                    .values(state=KnowledgeVersion.state)).rowcount
                if not locked:
                    raise HTTPException(409, 'Knowledge version changed')
                parent = db.get(KnowledgeVersion, version_id)
                if parent.state == 'draft' and db.get(KnowledgeRevision, parent.id):
                    raise HTTPException(409, 'Knowledge revision must be published first')
                source = db.get(SourceVersion, parent.source_id)
                source_module = db.get(SourceModule, source.id)
                filename = f'{Path(source.filename).stem[:220]}-修订.txt'
                db.add(SourceVersion(id=source_id, project_id=parent.project_id, filename=filename,
                                     object_key=key, sha256=hashlib.sha256(raw).hexdigest()))
                db.add(SourceModule(source_id=source_id, module=revised_module if revised_module is not None
                                    else source_module.module if source_module else PUBLIC_MODULE))
                db.add(KnowledgeVersion(id=new_id, source_id=source_id, project_id=parent.project_id,
                                        content=payload.content, state='draft',
                                        locator={'start_line':1, 'end_line':len(payload.content.splitlines())}))
                db.add(KnowledgeRevision(version_id=new_id, parent_id=version_id, parent_state=parent.state))
                record_audit(db, actor_id=user, action='knowledge.revision.created', resource_id=new_id,
                             request_id=request.state.request_id, details={'project_id':parent.project_id, 'parent_id':version_id})
                project_id = parent.project_id
            committed = True
            log_event(logger, logging.INFO, 'knowledge', 'revision_created', request_id=request.state.request_id,
                      project_id=project_id, knowledge_id=new_id, parent_id=version_id)
            return {'id':new_id, 'state':'draft'}
        finally:
            if created and not committed:
                path.unlink(missing_ok=True)

    @app.post("/api/knowledge/{version_id}/retire")
    def retire_knowledge(version_id: str, request: Request, x_user_id: str | None = Header(default=None),
                         x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            version = db.get(KnowledgeVersion, version_id)
            if version is None:
                raise HTTPException(404, "Not found")
            project_access(db, version.project_id, user, maintain=True)
            result = db.execute(update(KnowledgeVersion).where(KnowledgeVersion.id == version_id,
                                KnowledgeVersion.state == "published").values(state="retired"))
            if result.rowcount != 1:
                raise HTTPException(409, "Only published knowledge can be retired")
            db.execute(delete(GuestPublication).where(GuestPublication.version_id == version_id))
            record_audit(db, actor_id=user, action="knowledge.retired", resource_id=version_id,
                         request_id=request.state.request_id, details={"project_id": version.project_id})
        return {"version_id": version_id, "state": "retired"}

    @app.delete('/api/knowledge/{version_id}', status_code=204)
    def delete_knowledge(version_id: str, request: Request, x_user_id: str | None = Header(default=None),
                         x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            version = db.get(KnowledgeVersion, version_id)
            if version is None or version.state == 'deleted':
                raise HTTPException(404, 'Not found')
            project_id = version.project_id
            project_access(db, project_id, user, maintain=True)
            changed = db.execute(update(KnowledgeVersion).where(KnowledgeVersion.id == version_id,
                                 KnowledgeVersion.project_id == project_id, KnowledgeVersion.state != 'deleted')
                                 .values(state='deleted')).rowcount
            if not changed:
                raise HTTPException(404, 'Not found')
            db.execute(delete(GuestPublication).where(GuestPublication.version_id == version_id))
            record_audit(db, actor_id=user, action='knowledge.deleted', resource_id=version_id,
                         request_id=request.state.request_id, details={'project_id':project_id})
        log_event(logger, logging.INFO, 'knowledge', 'knowledge_deleted', request_id=request.state.request_id,
                  project_id=project_id, knowledge_id=version_id)
        return Response(status_code=204)

    @app.get("/api/knowledge/{version_id}")
    def get_knowledge(version_id: str, request: Request, x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            version = db.get(KnowledgeVersion, version_id)
            if version is None or version.state == 'deleted':
                raise HTTPException(404, "Not found")
            project_access(db, version.project_id, user, maintain=version.state != "published")
            source = db.get(SourceVersion, version.source_id)
            shared = db.get(GuestPublication, version.id) is not None
            source_module = db.get(SourceModule, version.source_id)
            revision = db.get(KnowledgeRevision, version.id)
            return {"id":version.id, "project_id":version.project_id, "state":version.state,
                    "content":version.content, "locator":version.locator, "guest_visible":shared,
                    "can_revise":version.state == 'published' or (version.state == 'draft' and revision is None),
                    "parent_id":revision.parent_id if revision else None,
                    "module":source_module.module if source_module else PUBLIC_MODULE,
                    "source": {"id":source.id, "filename":source.filename, "sha256":source.sha256}}

    @app.get("/api/sources/{source_id}/download")
    def download_source(source_id: str, request: Request, x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, None)
        with Session(engine) as db:
            source = db.get(SourceVersion, source_id)
            if source is None:
                raise HTTPException(404, "Not found")
            project_access(db, source.project_id, user)
            published = db.scalar(select(KnowledgeVersion.id).where(
                KnowledgeVersion.source_id == source_id, KnowledgeVersion.state == "published"
            ).limit(1))
            if published is None:
                project_access(db, source.project_id, user, maintain=True)
            filename, digest, key = source.filename, source.sha256, source.object_key
        return verified_download(object_root, key, filename, digest, max_file_bytes)

    @app.put("/api/knowledge/{version_id}/guest-visibility")
    def set_guest_visibility(version_id: str, payload: GuestVisibilityInput, request: Request, x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        with Session(engine) as db, db.begin():
            version = db.get(KnowledgeVersion, version_id)
            if version is None:
                raise HTTPException(404, "Not found")
            project_access(db, version.project_id, user, maintain=True)
            # Lock the version before checking publication state; SQLite ignores FOR UPDATE.
            locked = db.execute(update(KnowledgeVersion).where(KnowledgeVersion.id == version_id,
                                KnowledgeVersion.state == 'published').values(state=KnowledgeVersion.state)).rowcount
            if not locked:
                raise HTTPException(409, "Only published knowledge can be shared")
            version = db.scalar(select(KnowledgeVersion).where(KnowledgeVersion.id == version_id).with_for_update())
            if version is None or version.state != "published":
                raise HTTPException(409, "Only published knowledge can be shared")
            db.execute(delete(GuestPublication).where(GuestPublication.version_id == version_id))
            if payload.visible:
                db.add(GuestPublication(version_id=version_id))
            record_audit(db, actor_id=user, action="knowledge.guest_visibility.changed", resource_id=version_id,
                         request_id=request.state.request_id,
                         details={"project_id":version.project_id, "guest_visible":payload.visible})
        return {"version_id":version_id, "guest_visible":payload.visible}

    @app.post("/api/knowledge/publish-batch")
    def publish_knowledge(payload: PublishBatchInput, request: Request, x_user_id: str | None = Header(default=None), x_principal_type: str | None = Header(default=None), x_csrf_token: str | None = Header(default=None)):
        user = actor(request, x_user_id, x_principal_type, x_csrf_token, True)
        if len(set(payload.version_ids)) != len(payload.version_ids):
            raise HTTPException(422, "Duplicate version")
        with Session(engine) as db, db.begin():
            versions = {version.id: version for version in db.scalars(
                select(KnowledgeVersion).where(KnowledgeVersion.id.in_(payload.version_ids))
            )}
            if len(versions) != len(payload.version_ids):
                raise HTTPException(404, "Not found")
            # Stable lock order avoids opposite-order multi-project batch deadlocks.
            for project_id in sorted({version.project_id for version in versions.values()}):
                project_access(db, project_id, user, maintain=True)
            for version_id in sorted(payload.version_ids):
                version = versions[version_id]
                revision = db.get(KnowledgeRevision, version_id)
                if revision is not None:
                    if revision.parent_id in payload.version_ids:
                        raise HTTPException(409, 'Cannot publish a revision and its predecessor together')
                    replaced = db.execute(update(KnowledgeVersion).where(KnowledgeVersion.id == revision.parent_id,
                                          KnowledgeVersion.project_id == version.project_id,
                                          KnowledgeVersion.state == revision.parent_state).values(state='retired')).rowcount
                    if replaced != 1:
                        raise HTTPException(409, 'Predecessor changed; create a new revision')
                    db.execute(delete(GuestPublication).where(GuestPublication.version_id == revision.parent_id))
                    record_audit(db, actor_id=user, action='knowledge.replaced', resource_id=revision.parent_id,
                                 request_id=request.state.request_id,
                                 details={'project_id':version.project_id, 'replacement_id':version_id})
                result = db.execute(update(KnowledgeVersion).where(KnowledgeVersion.id == version_id, KnowledgeVersion.state == "draft").values(state="published"))
                if result.rowcount != 1:
                    raise HTTPException(409, "Version is not a draft")
                if payload.guest_visible:
                    db.add(GuestPublication(version_id=version_id))
                record_audit(db, actor_id=user, action="knowledge.published", resource_id=version_id, request_id=request.state.request_id, details={"project_id":version.project_id, "guest_visible":payload.guest_visible})
        return {"version_ids":payload.version_ids}
