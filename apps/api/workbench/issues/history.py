"""Owner-scoped issue analysis history and bounded event pages."""
from fastapi import HTTPException
from sqlalchemy import func, select

from workbench.issues.models import Issue
from workbench.issues.analysis_models import IssueAnalysis, IssueAnalysisContent, IssueAnalysisEvent, IssueAnalysisUsage, IssueContentRevision
from workbench.projects.models import Project


def analysis_history(db, owner_id, issue_id, limit, offset):
    if not db.scalar(select(Issue.id).join(Project, Project.id == Issue.project_id)
                     .where(Issue.id == issue_id, Project.owner == owner_id, Issue.state != 'deleted')):
        raise HTTPException(404, 'Not found')
    rows = db.execute(select(IssueAnalysis, IssueAnalysisUsage.usage,
                             (func.coalesce(IssueAnalysisContent.revision, '') == func.coalesce(IssueContentRevision.revision, '')).label('is_current'))
                      .outerjoin(IssueAnalysisUsage, IssueAnalysisUsage.analysis_id == IssueAnalysis.id)
                      .outerjoin(IssueAnalysisContent, IssueAnalysisContent.analysis_id == IssueAnalysis.id)
                      .outerjoin(IssueContentRevision, IssueContentRevision.issue_id == IssueAnalysis.issue_id)
                      .where(IssueAnalysis.issue_id == issue_id)
                      .order_by(IssueAnalysis.created_at.desc(), IssueAnalysis.id.desc()).offset(offset).limit(limit + 1)).all()
    return {'items':[{'id':run.id, 'state':run.state, 'report':run.report, 'reason':run.reason,
                      'created_at':run.created_at, 'usage':usage, 'is_current':is_current} for run, usage, is_current in rows[:limit]],
            'has_more':len(rows) > limit}


def analysis_events(db, owner_id, issue_id, analysis_id, after, limit):
    if not db.scalar(select(IssueAnalysis.id).join(Issue, Issue.id == IssueAnalysis.issue_id)
                     .join(Project, Project.id == Issue.project_id)
                     .where(Issue.id == issue_id, IssueAnalysis.id == analysis_id,
                            Project.owner == owner_id, Issue.state != 'deleted')):
        raise HTTPException(404, 'Not found')
    rows = db.scalars(select(IssueAnalysisEvent).where(IssueAnalysisEvent.analysis_id == analysis_id,
                      IssueAnalysisEvent.id > after).order_by(IssueAnalysisEvent.id).limit(limit + 1)).all()
    return {'items':[{'id':row.id, 'type':row.type, 'created_at':row.created_at, 'details':row.details}
                     for row in rows[:limit]], 'has_more':len(rows) > limit}
