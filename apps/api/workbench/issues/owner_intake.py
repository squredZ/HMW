"""Create owner-submitted issues with bounded, privately staged log files."""
import hashlib
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from workbench.audit import record_audit
from workbench.issues.analysis_models import IssueAttachment
from workbench.issues.models import Issue, IssueDetail
from workbench.knowledge.modules import module_name
from workbench.logging_utils import log_event
from workbench.projects.models import Project

logger = logging.getLogger('workbench.issues')
LOG_LIMIT = 10 * 1024 * 1024


class OwnerIssueInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    project_id: str = Field(min_length=1, max_length=64)
    module: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=10000)


async def stage_log(upload: UploadFile, root: Path):
    name = upload.filename or ''
    if not name or len(name) > 255 or name != Path(name).name or '\\' in name:
        raise HTTPException(422, 'Invalid log filename')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = uuid4().hex
    path = root / key
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            stream = os.fdopen(fd, 'wb')
        except BaseException:
            os.close(fd)
            raise
        digest, size = hashlib.sha256(), 0
        with stream:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > LOG_LIMIT:
                    raise HTTPException(413, 'Log exceeds size limit')
                digest.update(chunk)
                stream.write(chunk)
        if not size:
            raise HTTPException(422, 'Log is empty')
        return key, name, digest.hexdigest()
    except BaseException:
        path.unlink(missing_ok=True)
        raise


async def create_with_log(engine, root: Path, user: str, request):
    key = None
    committed = False
    try:
        async with request.form(max_files=1, max_fields=3) as form:
            fields = list(form.multi_items())
            if len(fields) != 4 or any(sum(key == name for key, _ in fields) != 1 for name in ('project_id','module','description','log')):
                raise HTTPException(422, 'Invalid issue fields')
            upload = form.get('log')
            if not isinstance(upload, UploadFile):
                raise HTTPException(422, 'Invalid log')
            try:
                payload = OwnerIssueInput.model_validate({name:form.get(name) for name in ('project_id','module','description')})
                module = module_name(payload.module)
            except (ValidationError, ValueError) as exc:
                raise HTTPException(422, 'Invalid issue') from exc
            with Session(engine) as db:
                if not db.scalar(select(Project.id).where(Project.id == payload.project_id, Project.owner == user)):
                    raise HTTPException(404, 'Not found')
            key, filename, digest = await stage_log(upload, root)
            issue_id = str(uuid4())
            with Session(engine) as db, db.begin():
                if not db.scalar(select(Project.id).where(Project.id == payload.project_id, Project.owner == user).with_for_update()):
                    raise HTTPException(404, 'Not found')
                db.add(Issue(id=issue_id, project_id=payload.project_id, visitor_id=user,
                             title=payload.description.splitlines()[0][:200], description=payload.description,
                             state='new', version=1, created_at=datetime.now(timezone.utc)))
                db.add(IssueDetail(issue_id=issue_id, module=module))
                db.add(IssueAttachment(issue_id=issue_id, module=module, filename=filename, object_key=key, sha256=digest))
                record_audit(db, actor_id=user, action='issue.created_by_owner', resource_id=issue_id,
                             resource_version=1, request_id=request.state.request_id, details={'project_id':payload.project_id})
            committed = True
        log_event(logger, logging.INFO, 'issues', 'owner_issue_created', request_id=request.state.request_id,
                  project_id=payload.project_id, issue_id=issue_id, version=1, has_log=True)
        return {'id':issue_id, 'state':'new', 'version':1}
    finally:
        if key is not None and not committed:
            (root / key).unlink(missing_ok=True)
