import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { submissionKey } from './submissionKey'

type Project = {id:string; name:string; role:string}

export default function OwnerIssueCreate({csrf, projects, onCreated}:{csrf:string; projects:Project[]; onCreated:()=>void}) {
  const [open,setOpen] = useState(false)
  const [project,setProject] = useState('')
  const [module,setModule] = useState('')
  const [description,setDescription] = useState('')
  const [log,setLog] = useState<File | null>(null)
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const request = useRef<AbortController | null>(null)
  const submitting = useRef(false)
  const submission = useRef<{key:string; project:string; module:string; description:string; log:File | null} | null>(null)
  const opener = useRef<HTMLButtonElement | null>(null)
  const dialog = useRef<HTMLDivElement | null>(null)
  const available = projects.filter(item=>item.role === 'owner')
  function close() { setOpen(false); setLog(null) }
  useEffect(()=>{if (open) {dialog.current?.focus();return ()=>opener.current?.focus()}},[open])
  useEffect(()=>()=>request.current?.abort(),[])
  function dialogKey(event:KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' && !busy) {event.preventDefault();close();return}
    if (event.key !== 'Tab') return
    const controls=dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),textarea:not(:disabled)')
    if (!controls?.length) {event.preventDefault();return}
    const first=controls[0], last=controls[controls.length-1]
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {event.preventDefault();last.focus()}
    else if (!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus()}
  }
  async function submit(event:FormEvent) {
    event.preventDefault()
    if (submitting.current || !available.some(item=>item.id === project) || !module.trim() || !description.trim()) return
    const previous = submission.current
    if (!previous || previous.project !== project || previous.module !== module.trim() ||
        previous.description !== description.trim() || previous.log !== log) {
      submission.current = {key:submissionKey(), project, module:module.trim(), description:description.trim(), log}
    }
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    try {
      let body:BodyInit = JSON.stringify({project_id:project,module:module.trim(),description:description.trim()})
      if (log) {
        const form = new FormData()
        form.set('project_id',project); form.set('module',module.trim()); form.set('description',description.trim()); form.set('log',log)
        body = form
      }
      const response=await fetch(log ? '/api/issues/with-log' : '/api/issues',{method:'POST',credentials:'same-origin',signal:controller.signal,
        headers:log ? {'X-CSRF-Token':csrf, 'Idempotency-Key':submission.current!.key} :
          {'Content-Type':'application/json','X-CSRF-Token':csrf, 'Idempotency-Key':submission.current!.key},body})
      if (!response.ok) throw new Error(response.status === 413 ? '日志文件不能超过 10 MiB。' : '登记失败，请检查项目和内容后重试。')
      if (!controller.signal.aborted) {submission.current=null;close();setModule('');setDescription('');onCreated()}
    } catch(error) {if (!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，提交结果未知，请直接重试。' : (error as Error).message)}
    finally {if (!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  return <><button type="button" ref={opener} onClick={()=>{setMessage('');setOpen(true)}}>登记问题</button>
    {open && createPortal(<div className="issue-dialog-backdrop" onMouseDown={event=>{if (event.target === event.currentTarget && !busy) close()}}>
      <div ref={dialog} className="card issue-dialog task-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="owner-issue-title" tabIndex={-1} onKeyDown={dialogKey}>
        <h2 id="owner-issue-title">登记问题</h2><p>问题提交后对所有访客可见。</p><form onSubmit={submit}>
          <fieldset className="skill-projects"><legend>所属项目</legend><div className="skill-project-options">{available.map(item=><button type="button" className="secondary" aria-pressed={project === item.id} key={item.id} disabled={busy} onClick={()=>setProject(item.id)}>{item.name}</button>)}</div>{available.length === 0 && <p>暂无可管理的项目。</p>}</fieldset>
          <label>功能模块<input value={module} maxLength={200} disabled={busy} onChange={event=>setModule(event.target.value)} /></label>
          <label>问题现象<textarea value={description} rows={6} maxLength={10000} disabled={busy} onChange={event=>setDescription(event.target.value)} /></label>
          <label>问题日志（可选）<input type="file" disabled={busy} onChange={event=>setLog(event.target.files?.[0] ?? null)} /></label><p>日志不超过 10 MiB。</p>
          {message && <p role="status">{message}</p>}<div className="issue-dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={close}>取消</button><button disabled={busy || !project || !module.trim() || !description.trim()}>提交问题</button></div>
        </form>
      </div></div>,document.body)}
  </>
}
