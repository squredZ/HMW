import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

type Issue = {id:string; version:number; module?:string; description:string}

export default function OwnerIssueEdit({issue,csrf,disabled,onSaved}:{issue:Issue;csrf:string;disabled:boolean;onSaved:()=>void}) {
  const [open,setOpen] = useState(false)
  const [module,setModule] = useState('')
  const [description,setDescription] = useState('')
  const [version,setVersion] = useState(issue.version)
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const request = useRef<AbortController | null>(null)
  const submitting = useRef(false)
  const opener = useRef<HTMLButtonElement | null>(null)
  const dialog = useRef<HTMLDivElement | null>(null)
  useEffect(()=>{if (open) {dialog.current?.focus();return ()=>opener.current?.focus()}},[open])
  useEffect(()=>()=>request.current?.abort(),[])
  function onKey(event:KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' && !busy) {event.preventDefault();setOpen(false);return}
    if (event.key !== 'Tab') return
    const controls=dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),textarea:not(:disabled)')
    if (!controls?.length) {event.preventDefault();return}
    const first=controls[0],last=controls[controls.length-1]
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {event.preventDefault();last.focus()}
    else if (!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus()}
  }
  async function save(event:FormEvent) {
    event.preventDefault()
    if (submitting.current || !module.trim() || !description.trim()) return
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    try {
      const response=await fetch(`/api/issues/${encodeURIComponent(issue.id)}`,{method:'PUT',credentials:'same-origin',signal:controller.signal,
        headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({module:module.trim(),description:description.trim(),expected_version:version})})
      if (!response.ok) throw new Error(response.status === 409 ? '问题已变化或正在分析，请刷新后重试。' : '保存失败，请检查内容后重试。')
      if (!controller.signal.aborted) {setOpen(false);onSaved()}
    } catch(error) {if (!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，请刷新问题列表确认结果。' : (error as Error).message)}
    finally {if (!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  return <><button type="button" className="secondary" ref={opener} disabled={disabled} onClick={()=>{setModule(issue.module ?? '');setDescription(issue.description);setVersion(issue.version);setMessage('');setOpen(true)}}>编辑问题</button>
    {open && createPortal(<div className="issue-dialog-backdrop" onMouseDown={event=>{if(event.target === event.currentTarget && !busy) setOpen(false)}}>
      <div ref={dialog} className="card issue-dialog task-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="issue-edit-title" tabIndex={-1} onKeyDown={onKey}>
        <h2 id="issue-edit-title">编辑问题</h2><p>修改后原有分析报告保留在历史记录中，需要重新分析当前内容。</p><form onSubmit={save}>
          <label>功能模块<input value={module} maxLength={200} disabled={busy} onChange={event=>setModule(event.target.value)} /></label>
          <label>问题现象<textarea value={description} rows={6} maxLength={10000} disabled={busy} onChange={event=>setDescription(event.target.value)} /></label>
          {message && <p role="status">{message}</p>}<div className="issue-dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={()=>setOpen(false)}>取消</button><button disabled={busy || !module.trim() || !description.trim()}>保存修改</button></div>
        </form>
      </div></div>,document.body)}
  </>
}
