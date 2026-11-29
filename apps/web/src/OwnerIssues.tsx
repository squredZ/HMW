import { useCallback, useEffect, useRef, useState } from 'react'
import { analysisFailureMessage, issueActions } from './issueStates'
import IssueListTable, { analysisLabel } from './IssueListTable'
import OwnerIssueCreate from './OwnerIssueCreate'
import OwnerIssueDelete from './OwnerIssueDelete'
import OwnerIssueEdit from './OwnerIssueEdit'
import ReportView from './ReportView'
import IssueAnalysisHistory from './IssueAnalysisHistory'

type Issue = { id: string; project_name: string; module?:string; title: string; description: string; state: string; version: number; created_at?:string; analysis_state?:string | null; log_filename?:string; analysis?:{state:string; report?:string | null; reason?:string | null} | null }

export default function OwnerIssues({ csrf, projects = [] }: { csrf: string; projects?:{id:string;name:string;role:string}[] }) {
  const [items, setItems] = useState<Issue[]>([])
  const [offset, setOffset] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [analyzing, setAnalyzing] = useState<string | null>(null)
  const [historyRevision, setHistoryRevision] = useState(0)
  const request = useRef<AbortController | null>(null)
  const analysisRequest = useRef<AbortController | null>(null)

  const load = useCallback(async (next = 0, preserveDetail = false) => {
    request.current?.abort()
    const controller = new AbortController(); request.current = controller
    setBusy(true); setMessage('')
    try {
      const response = await fetch(`/api/issues?limit=50&offset=${next}`, {credentials:'same-origin', signal:controller.signal})
      if (!response.ok) throw new Error(`加载失败（${response.status}）`)
      const result: {items:Issue[]; has_more:boolean} = await response.json()
      if (!controller.signal.aborted) {
        setItems(result.items)
        if (preserveDetail) setSelectedId(current => result.items.some(item => item.id === current) ? current : null)
        else { setReasons({}); setSelectedId(null) }
        setHasMore(result.has_more); setOffset(next); setLoaded(true)
      }
    } catch (error) { if (!controller.signal.aborted) setMessage((error as Error).message) }
    finally { if (!controller.signal.aborted) setBusy(false) }
  }, [])

  useEffect(() => { void load(); return () => { request.current?.abort(); analysisRequest.current?.abort() } }, [load])
  useEffect(() => {
    if (busy || !items.some(item => item.analysis_state === 'queued' || item.analysis_state === 'running')) return
    const timer = window.setTimeout(() => { void load(offset, true) }, 2000)
    return () => window.clearTimeout(timer)
  }, [busy, items, load, offset])

  async function transition(item: Issue, state: string) {
    const reason = reasons[item.id]?.trim()
    if (!reason) return
    setBusy(true); setMessage('')
    try {
      const response = await fetch(`/api/issues/${encodeURIComponent(item.id)}/transition`, {method:'POST', credentials:'same-origin',
        headers:{'X-CSRF-Token':csrf, 'Content-Type':'application/json'},
        body:JSON.stringify({state, reason, expected_version:item.version})})
      if (!response.ok) throw new Error(`操作失败（${response.status}），请重新加载。`)
      const result: {state:string; version:number} = await response.json()
      setItems(current => current.map(entry => entry.id === item.id ? {...entry, state:result.state, version:result.version} : entry))
      setReasons(current => ({...current, [item.id]:''}))
      setMessage('问题状态已更新。')
    } catch (error) { setMessage((error as Error).message) } finally { setBusy(false) }
  }

  async function analyze(item:Issue) {
    if (analysisRequest.current) return
    const controller = new AbortController()
    analysisRequest.current = controller; setAnalyzing(item.id); setMessage('')
    try {
      const response = await fetch(`/api/issues/${encodeURIComponent(item.id)}/analyze`, {method:'POST', credentials:'same-origin',
        signal:controller.signal, headers:{'X-CSRF-Token':csrf}})
      if (!response.ok) throw new Error(response.status === 409 ? '分析已在排队或运行中，请刷新列表。' : '无法提交分析，请稍后重试。')
      if (!controller.signal.aborted) {
        await load(offset, true)
        if (!controller.signal.aborted) { setHistoryRevision(value=>value+1); setMessage('分析已排队。') }
      }
    } catch (error) {
      if (!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，提交结果未知，请刷新问题列表。' : (error as Error).message)
    } finally {
      if (analysisRequest.current === controller) { analysisRequest.current = null; setAnalyzing(null) }
    }
  }

  return <section className="card"><h2>问题中心</h2><p>查看和登记共享问题，并手动标记处理结果。</p>
    <div className="actions"><button type="button" disabled={busy} onClick={()=>load()}>加载问题</button><OwnerIssueCreate csrf={csrf} projects={projects} onCreated={()=>{void load(); setMessage('问题已登记。')}} /></div>
    {loaded && items.length === 0 && <p>暂无问题。</p>}
    {items.length > 0 && <IssueListTable label="负责人问题列表" items={items} selectedId={selectedId} onSelect={id=>setSelectedId(current=>current === id ? null : id)} renderDetails={item=><div className="issue-detail"><h3>问题详情</h3><p className="issue-description">{item.description}</p><p>日志：{item.log_filename || '无'}</p><p>分析状态：{analysisLabel(item.analysis_state)}</p>
      {item.analysis?.report && <ReportView content={item.analysis.report} />}{item.analysis?.state === 'failed' && <p>失败原因：{analysisFailureMessage(item.analysis.reason)}</p>}
      <button type="button" disabled={busy || analyzing !== null || item.analysis_state === 'queued' || item.analysis_state === 'running'} onClick={()=>void analyze(item)}>{item.analysis_state === 'queued' ? '分析排队中' : item.analysis_state === 'running' ? '分析中' : analyzing === item.id ? '提交中' : '开始分析'}</button>
      <IssueAnalysisHistory issueId={item.id} owner revision={historyRevision} />
      <div className="actions"><OwnerIssueEdit issue={item} csrf={csrf} disabled={busy || analyzing !== null || item.analysis_state === 'queued' || item.analysis_state === 'running'} onSaved={()=>{void load();setMessage('问题已更新。')}} /><OwnerIssueDelete id={item.id} version={item.version} csrf={csrf} disabled={busy || analyzing !== null || item.analysis_state === 'queued' || item.analysis_state === 'running'} onDeleted={()=>{void load();setMessage('问题已删除。')}} /></div>
      {(issueActions[item.state] ?? []).length > 0 && <><label>处理说明<input value={reasons[item.id] ?? ''} maxLength={500} disabled={busy} onChange={event=>setReasons(current=>({...current,[item.id]:event.target.value}))} /></label>
        <div className="actions">{issueActions[item.state].map(action=><button key={action.state} type="button" className="secondary" disabled={busy || !reasons[item.id]?.trim()} onClick={()=>void transition(item, action.state)}>{action.label}</button>)}</div></>}
    </div>} />}
    {(offset > 0 || hasMore) && <div className="actions"><button type="button" className="secondary" disabled={busy || offset === 0} onClick={()=>load(Math.max(0,offset-50))}>上一页</button><button type="button" className="secondary" disabled={busy || !hasMore || offset >= 10000} onClick={()=>load(offset+50)}>下一页</button></div>}
    {message && <p role="status">{message}</p>}
  </section>
}
