"""Check whether a configured task can be submitted under current project policy."""
from workbench.code_repositories import selected_repositories
from workbench.questions.agent import AgentError
from workbench.tasks.skills import selected_skills


def unavailable_reason(db, row, allowed_tools):
    if not row.enabled:
        return 'disabled'
    if any(item.get('kind') not in ('text', 'file') for item in row.inputs):
        return 'input_unsupported'
    if (row.code_repository_ids or any(item['kind'] == 'file' for item in row.inputs)) and not {'list_resources', 'read_resource'}.issubset(row.tools):
        return 'resource_tools_required'
    try:
        selected_skills(db, row.project_id, row.skill_ids)
        selected_repositories(db, row.project_id, row.code_repository_ids)
    except AgentError as exc:
        return exc.reason if exc.reason in {'skill_unavailable', 'skill_limit', 'code_repository_unavailable'} else 'resource_unavailable'
    if not set(row.tools).issubset(allowed_tools):
        return 'tool_unavailable'
    return None
