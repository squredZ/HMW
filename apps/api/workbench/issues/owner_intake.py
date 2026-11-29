"""Create owner-submitted issues with bounded, privately staged log files."""
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from workbench.audit import record_audit
from workbench.issues.analysis_models import IssueAttachment
from workbench.issues.models import Issue, IssueDetail, OwnerIssueSubmission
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


def previous_submission(db, user, key, digest):
    if key is None:
        return None
    previous = db.get(OwnerIssueSubmission, (user, key))
    if previous is None:
        return None
    if previous.payload_digest != digest:
        raise HTTPException(409, 'Idempotency key already used for a different issue')
    return {'id':previous.issue_id, 'state':'new', 'version':1}


def create_issue(engine, user, request, payload, attachment=None):
    try:
        module = module_name(payload.module)
    except ValueError as exc:
        raise HTTPException(422, 'Invalid module') from exc
    key = retry_digest(request)
    fingerprint = {'project_id':payload.project_id, 'module':module, 'description':payload.description,
                   'filename':attachment[1] if attachment else None, 'sha256':attachment[2] if attachment else None}
    digest = hashlib.sha256(json.dumps(fingerprint, ensure_ascii=False, sort_keys=True,
                                       separators=(',', ':')).encode('utf-8')).hexdigest()
    issue_id = str(uuid4())
    try:
        with Session(engine) as db, db.begin():
            # The project write serializes same-project submissions on SQLite and PostgreSQL.
            locked = db.execute(update(Project).where(Project.id == payload.project_id, Project.owner == user)
                                .values(name=Project.name)).rowcount
            if not locked:
                raise HTTPException(404, 'Not found')
            previous = previous_submission(db, user, key, digest)
            if previous is not None:
                result, created = previous, False
            else:
                db.add(Issue(id=issue_id, project_id=payload.project_id, visitor_id=user,
                             title=payload.description.splitlines()[0][:200], description=payload.description,
                             state='new', version=1, created_at=datetime.now(timezone.utc)))
                db.add(IssueDetail(issue_id=issue_id, module=module))
                if attachment:
                    object_key, filename, sha256 = attachment
                    db.add(IssueAttachment(issue_id=issue_id, module=module, filename=filename, object_key=object_key, sha256=sha256))
                if key:
                    db.add(OwnerIssueSubmission(owner_id=user, key_digest=key, payload_digest=digest, issue_id=issue_id))
                record_audit(db, actor_id=user, action='issue.created_by_owner', resource_id=issue_id,
                             resource_version=1, request_id=request.state.request_id, details={'project_id':payload.project_id})
                result, created = {'id':issue_id, 'state':'new', 'version':1}, True
    except IntegrityError:
        if key is None:
            raise
        with Session(engine) as db:
            result = previous_submission(db, user, key, digest)
        if result is None:
            raise
        created = False
    log_event(logger, logging.INFO, 'issues', 'owner_issue_created' if created else 'owner_issue_submission_replayed',
              request_id=request.state.request_id, project_id=payload.project_id, issue_id=result['id'], has_log=attachment is not None)
    return result, created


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
    retry_digest(request)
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
                module_name(payload.module)
            except (ValidationError, ValueError) as exc:
                raise HTTPException(422, 'Invalid issue') from exc
            with Session(engine) as db:
                if not db.scalar(select(Project.id).where(Project.id == payload.project_id, Project.owner == user)):
                    raise HTTPException(404, 'Not found')
            key, filename, digest = await stage_log(upload, root)
            result, committed = create_issue(engine, user, request, payload, (key, filename, digest))
        return result
    finally:
        if key is not None and not committed:
            (root / key).unlink(missing_ok=True)
