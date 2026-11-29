"""Queue a shared issue analysis with a database-enforced active-run constraint."""
import logging
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from workbench.audit import record_audit
from workbench.issues.analysis_models import IssueAnalysis, IssueAnalysisContent, IssueContentRevision
from workbench.issues.models import Issue
from workbench.logging_utils import log_event
from workbench.projects.models import Project

logger = logging.getLogger('workbench.issues')


def queue_analysis(engine, owner_id, actor_id, issue_id, request_id):
    analysis_id = str(uuid4())
    try:
        with Session(engine) as db, db.begin():
            # The issue write serializes queuing against edits and deletion, including on SQLite.
            locked = db.execute(update(Issue).where(Issue.id == issue_id, Issue.state != 'deleted',
                                Issue.project_id.in_(select(Project.id).where(Project.owner == owner_id)))
                                .values(version=Issue.version)).rowcount
            if not locked:
                raise HTTPException(404, 'Not found')
            issue = db.get(Issue, issue_id)
            project_id = issue.project_id
            db.add(IssueAnalysis(id=analysis_id, issue_id=issue_id, state='queued',
                                 created_at=datetime.now(timezone.utc).timestamp()))
            revision = db.get(IssueContentRevision, issue_id)
            db.add(IssueAnalysisContent(analysis_id=analysis_id, revision=revision.revision if revision else ''))
            record_audit(db, actor_id=actor_id, action='issue.analysis.requested', resource_id=issue_id,
                         request_id=request_id, details={'analysis_id':analysis_id})
    except IntegrityError as exc:
        raise HTTPException(409, 'Analysis already queued or running') from exc
    log_event(logger, logging.INFO, 'issues', 'analysis_queued', request_id=request_id,
              issue_id=issue_id, analysis_id=analysis_id, project_id=project_id)
    return {'id':analysis_id, 'state':'queued'}
