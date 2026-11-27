import { Fragment, ReactNode } from 'react'
import { issueStateLabels } from './issueStates'

export type IssueSummary = {
  id:string; project_id?:string; project_name?:string; module?:string | null; title?:string | null
  description?:string | null; state?:string; created_at?:string; analysis_state?:string | null
}

const analysisLabels: Record<string,string> = {queued:'排队中', running:'分析中', completed:'分析完成', failed:'分析失败'}

export function analysisLabel(state?:string | null): string {
  return state ? analysisLabels[state] ?? '未知状态' : '未开始'
}

function summary(issue:IssueSummary): string {
  const value = (issue.title || issue.description || '').trim().split(/\r?\n/, 1)[0].trim() || '未填写问题现象'
  return value.length > 80 ? value.slice(0, 80) + '…' : value
}

function displayDate(value?:string):string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', {year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})
}

export default function IssueListTable<T extends IssueSummary>({items, selectedId, onSelect, renderDetails, label}:
  {items:T[]; selectedId:string | null; onSelect:(id:string)=>void; renderDetails:(item:T)=>ReactNode; label:string}) {
  return <div className="issue-table-scroll"><table className="issue-table" aria-label={label}>
    <thead><tr><th scope="col">问题</th><th scope="col">项目</th><th scope="col">功能模块</th><th scope="col">处理状态</th><th scope="col">分析状态</th><th scope="col">登记时间</th></tr></thead>
    <tbody>{items.map(item=>{
      const title = summary(item), expanded = selectedId === item.id
      return <Fragment key={item.id}><tr className={expanded ? 'issue-row selected' : 'issue-row'}>
        <td><button type="button" className="issue-title-link" aria-expanded={expanded} aria-label={`查看问题：${title}`} onClick={()=>onSelect(item.id)}>{title}</button></td>
        <td data-label="项目">{item.project_name || item.project_id || '未知项目'}</td><td data-label="功能模块">{item.module || '未填写'}</td>
        <td data-label="处理状态"><span className="issue-status">{issueStateLabels[item.state ?? ''] ?? '未知'}</span></td>
        <td data-label="分析状态"><span className={`issue-status ${item.analysis_state === 'failed' ? 'issue-status-failed' : item.analysis_state === 'running' || item.analysis_state === 'queued' ? 'issue-status-active' : ''}`}>{analysisLabel(item.analysis_state)}</span></td><td data-label="登记时间">{displayDate(item.created_at)}</td>
      </tr>{expanded && <tr className="issue-detail-row"><td colSpan={6}>{renderDetails(item)}</td></tr>}</Fragment>
    })}</tbody>
  </table></div>
}
