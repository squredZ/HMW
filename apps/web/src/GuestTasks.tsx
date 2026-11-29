import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import AnalysisReplay from './AnalysisReplay'
import TokenUsage, { Usage } from './TokenUsage'
import ReportView from './ReportView'
import { submissionKey } from './submissionKey'

type Project = {id:string; name:string}
type Input = {key:string; label:string; kind:'text' | 'file'; required:boolean}
type TaskType = {id:string; name:string; inputs:Input[]}
type Task = {id:string; project_id:string; name:string; state:string; report:string | null; reason:string | null; created_at:number; usage?:Usage | null}
type Page = {items:Task[]; has_more:boolean}
const labels:Record<string,string> = {queued:'排队中',running:'运行中',completed:'已完成',failed:'失败'}
const failureReasons:Record<string,string> = {tool_unavailable:'任务需要的工具不可用，请联系负责人。', tool_policy_changed:'工具配置已变化，请重新提交任务。', skill_unavailable:'任务需要的 Skill 不可用，请联系负责人。', skill_changed:'任务执行期间 Skill 已变化，请重新提交。', skill_limit:'任务 Skill 超过限制，请联系负责人调整。', input_file_changed:'任务文件不可用或已变化，请重新提交。', code_repository_unavailable:'任务代码库不可用，请联系负责人。', code_repository_changed:'任务执行期间代码库配置已变化，请重新提交。'}

export default function GuestTasks({projects}:{projects:Project[]}) {
  const [page,setPage] = useState<Page | null>(null)
  const [offset,setOffset] = useState(0)
  const [revision,setRevision] = useState(0)
  const [open,setOpen] = useState(false)
  const [project,setProject] = useState('')
  const [types,setTypes] = useState<TaskType[]>([])
  const [type,setType] = useState('')
  const [inputs,setInputs] = useState<Record<string,string>>({})
  const [files,setFiles] = useState<Record<string,File>>({})
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const dialog = useRef<HTMLDivElement | null>(null)
  const opener = useRef<HTMLButtonElement | null>(null)
  const submitting = useRef(false)
  const submitController = useRef<AbortController | null>(null)
  const submission = useRef<{key:string; project:string; type:string; inputs:string; files:[string,File][]} | null>(null)
  const selected = types.find(item=>item.id === type)

  useEffect(()=>{
    const controller = new AbortController()
    let timer:number | undefined
    async function load() {
      try {
        const response = await fetch(`/api/guest/tasks?limit=50&offset=${offset}`,{credentials:'same-origin',signal:controller.signal})
        if (!response.ok) throw new Error()
        const result:Page = await response.json()
        if (!controller.signal.aborted) { setPage(result); if (result.items.some(item=>item.state === 'queued' || item.state === 'running')) timer=window.setTimeout(load,2000) }
      } catch { if (!controller.signal.aborted) { setMessage('任务列表加载失败，请刷新重试。'); timer=window.setTimeout(load,5000) } }
    }
    void load()
    return ()=>{controller.abort();window.clearTimeout(timer)}
  },[offset,revision])
  useEffect(()=>{
    setTypes([]); setType(''); setInputs({}); setFiles({})
    if (!project) return
    const controller = new AbortController()
    void fetch(`/api/guest/projects/${encodeURIComponent(project)}/task-types`,{credentials:'same-origin',signal:controller.signal})
      .then(response=>{if (!response.ok) throw new Error();return response.json()})
      .then(value=>{if (!controller.signal.aborted) setTypes(value.items)})
      .catch(()=>{if (!controller.signal.aborted) setMessage('任务类型加载失败，请重试。')})
    return ()=>controller.abort()
  },[project])
  useEffect(()=>{if (open) {dialog.current?.focus(); return ()=>opener.current?.focus()}},[open])
  useEffect(()=>()=>submitController.current?.abort(),[])

  function dialogKey(event:KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' && !busy) {event.preventDefault();setOpen(false);return}
    if (event.key !== 'Tab') return
    const controls=dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), select:not(:disabled), textarea:not(:disabled), input:not(:disabled)')
    if (!controls?.length) {event.preventDefault();return}
    const first=controls[0], last=controls[controls.length-1]
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {event.preventDefault();last.focus()}
    else if (!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus()}
  }
  async function submit(event:FormEvent) {
    event.preventDefault()
    if (!selected || submitting.current) return
    const inputSnapshot = JSON.stringify(Object.entries(inputs).sort(([a],[b])=>a.localeCompare(b)))
    const fileSnapshot = Object.entries(files).sort(([a],[b])=>a.localeCompare(b))
    const previous = submission.current
    if (!previous || previous.project !== project || previous.type !== type || previous.inputs !== inputSnapshot ||
        previous.files.length !== fileSnapshot.length || previous.files.some(([key,file],index)=>key !== fileSnapshot[index][0] || file !== fileSnapshot[index][1])) {
      submission.current = {key:submissionKey(), project, type, inputs:inputSnapshot, files:fileSnapshot}
    }
    submitting.current=true; setBusy(true); setMessage('')
    const controller=new AbortController();submitController.current=controller
    try {
      const hasFileFields = selected.inputs.some(item=>item.kind === 'file')
      let body:BodyInit = JSON.stringify({project_id:project,task_type_id:type,inputs})
      if (hasFileFields) {
        const form = new FormData()
        form.set('project_id',project); form.set('task_type_id',type); form.set('inputs',JSON.stringify(inputs))
        Object.entries(files).forEach(([key,file])=>form.append(`file:${key}`,file))
        body = form
      }
      const response=await fetch(hasFileFields ? '/api/guest/tasks/with-files' : '/api/guest/tasks',
        {method:'POST',credentials:'same-origin',signal:controller.signal,
         headers:hasFileFields ? {'Idempotency-Key':submission.current!.key} : {'Content-Type':'application/json','Idempotency-Key':submission.current!.key},body})
      if (!response.ok) throw new Error(response.status === 409 || response.status === 404 ? '任务类型已发生变化，请重新选择。' : '提交失败，请检查输入后重试。')
      if (!controller.signal.aborted) {submission.current=null;setOpen(false);setInputs({});setFiles({});setOffset(0);setRevision(value=>value+1);setMessage('任务已提交。')}
    } catch(error) {if (!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，提交结果未知，请直接重试。' : (error as Error).message)}
    finally {if (!controller.signal.aborted) {submitting.current=false;setBusy(false)}}
  }
  return <section className="card issue-board"><div className="issue-board-header"><div><h2>DIY 任务</h2><p>选择项目和任务类型，提交输入并查看共享报告。</p></div><div className="actions"><button type="button" className="secondary" onClick={()=>setRevision(value=>value+1)}>刷新任务</button><button type="button" ref={opener} onClick={()=>{setMessage('');setOpen(true)}}>登记任务</button></div></div>
    {message && !open && <p role="status">{message}</p>}
    {page && page.items.length === 0 && <p>暂无任务。</p>}
    {page && page.items.length > 0 && <div className="issue-table-scroll"><table className="issue-table"><thead><tr><th>任务</th><th>项目</th><th>状态</th><th>报告与过程</th></tr></thead><tbody>{page.items.map(item=><tr key={item.id}><td>{item.name}</td><td>{projects.find(project=>project.id === item.project_id)?.name ?? '项目'}</td><td>{labels[item.state] ?? item.state}</td><td>{item.report ? <details><summary>查看报告</summary><ReportView content={item.report} /></details> : item.state === 'failed' ? failureReasons[item.reason ?? ''] ?? '分析失败，请联系负责人。' : '尚未生成'}{(item.state === 'completed' || item.state === 'failed') && <p><TokenUsage usage={item.usage} /></p>}<AnalysisReplay taskId={item.id} active={item.state === 'queued' || item.state === 'running'} /></td></tr>)}</tbody></table></div>}
    {page && <div className="actions"><button type="button" className="secondary" disabled={offset === 0} onClick={()=>setOffset(value=>Math.max(0,value-50))}>上一页</button><button type="button" className="secondary" disabled={!page.has_more || offset >= 10000} onClick={()=>setOffset(value=>value+50)}>下一页</button></div>}
    {open && createPortal(<div className="issue-dialog-backdrop" onMouseDown={event=>{if(event.target === event.currentTarget && !busy) setOpen(false)}}><div ref={dialog} className="card issue-dialog task-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="task-submit-title" tabIndex={-1} onKeyDown={dialogKey}>
      <h2 id="task-submit-title">登记任务</h2><p>提交后所有访客均可查看报告。</p><form onSubmit={submit}>
        <label>任务所属项目<select value={project} disabled={busy} onChange={event=>setProject(event.target.value)}><option value="">选择项目</option>{projects.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>任务类型<select value={type} disabled={busy || !project} onChange={event=>{setType(event.target.value);setInputs({});setFiles({})}}><option value="">选择任务类型</option>{types.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        {selected?.inputs.map(item=><label key={item.key}>{item.label}{item.kind === 'file'
          ? <input type="file" required={item.required} disabled={busy} onChange={event=>{const file=event.target.files?.[0]; setFiles(current=>{const next={...current}; if (file) next[item.key]=file; else delete next[item.key]; return next})}} />
          : <textarea maxLength={10000} required={item.required} disabled={busy} value={inputs[item.key] ?? ''} onChange={event=>setInputs({...inputs,[item.key]:event.target.value})} />}</label>)}
        {selected?.inputs.some(item=>item.kind === 'file') && <p>文件合计不超过 10 MiB；提交后由任务以只读方式使用。</p>}
        {message && <p role="status">{message}</p>}<div className="issue-dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={()=>setOpen(false)}>取消</button><button disabled={busy || !selected}>提交任务</button></div>
      </form></div></div>,document.body)}
  </section>
}
