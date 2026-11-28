"""Resolve bounded, explicitly selected project skills for a task."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from workbench.knowledge.models import ProjectSkill
from workbench.questions.agent import AgentError


def selected_skills(db: Session, project_id: str, skill_ids: list[str]) -> list[tuple[str, str, str, str]]:
    if not isinstance(skill_ids, list) or len(skill_ids) > 10 or any(not isinstance(item, str) for item in skill_ids):
        raise AgentError('skill_limit')
    if len(set(skill_ids)) != len(skill_ids):
        raise AgentError('skill_unavailable')
    if not skill_ids:
        return []
    rows = db.execute(select(ProjectSkill.id, ProjectSkill.name, ProjectSkill.module, ProjectSkill.content)
                      .where(ProjectSkill.project_id == project_id, ProjectSkill.active.is_(True),
                             ProjectSkill.id.in_(skill_ids)).order_by(ProjectSkill.id)).all()
    if len(rows) != len(skill_ids):
        raise AgentError('skill_unavailable')
    if sum(len(row.content.encode('utf-8')) for row in rows) > 60000:
        raise AgentError('skill_limit')
    return [tuple(row) for row in rows]
