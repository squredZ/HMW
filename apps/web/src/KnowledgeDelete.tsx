import { KeyboardEvent, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

export default function KnowledgeDelete({id,csrf,disabled,onDeleted}:{id:string;csrf:string;disabled:boolean;onDeleted:()=>void}) {
  const [open,setOpen] = useState(false)
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const opener = useRef<HTMLButtonElement | null>(null)
  const dialog = useRef<HTMLDivElement | null>(null)
  const request = useRef<AbortController | null>(null)
  const submitting = useRef(false)
  useEffect(()=>{if(open){dialog.current?.focus();return ()=>opener.current?.focus()}},[open])
  useEffect(()=>()=>request.current?.abort(),[])
  function onKey(event:KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' && !busy) {event.preventDefault();setOpen(false);return}
    if (event.key !== 'Tab') return
    const buttons=dialog.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
    if (!buttons?.length) {event.preventDefault();return}
    const first=buttons[0],last=buttons[buttons.length-1]
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {event.preventDefault();last.focus()}
    else if (!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus()}
  }
  async function remove() {
    if (submitting.current) return
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    try {
      const response=await fetch(`/api/knowledge/${encodeURIComponent(id)}`,{method:'DELETE',credentials:'same-origin',
        headers:{'X-CSRF-Token':csrf},signal:controller.signal})
      if (!response.ok) throw new Error('删除失败，请重新加载后重试。')
      if (!controller.signal.aborted) {setOpen(false);onDeleted()}
    } catch(error) {if (!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，请刷新知识列表确认结果。' : (error as Error).message)}
    finally {if (!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  return <><button type="button" className="secondary" ref={opener} disabled={disabled} onClick={()=>{setMessage('');setOpen(true)}}>删除知识</button>
    {open && createPortal(<div className="issue-dialog-backdrop" onMouseDown={event=>{if(event.target === event.currentTarget && !busy) setOpen(false)}}>
      <div ref={dialog} className="card issue-dialog task-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="knowledge-delete-title" tabIndex={-1} onKeyDown={onKey}>
        <h2 id="knowledge-delete-title">删除知识</h2><p>删除后访客和问答不能访问此版本，后台保留来源及审计记录。</p>
        {message && <p role="status">{message}</p>}<div className="issue-dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={()=>setOpen(false)}>取消</button><button type="button" disabled={busy} onClick={()=>void remove()}>确认删除</button></div>
      </div></div>,document.body)}
  </>
}
