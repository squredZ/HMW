import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

type Project = {id:string;name:string;role:string}
type Repository = {id:string;name:string;path:string;enabled:boolean;version:number}
type Draft = {id?:string;name:string;path:string;enabled:boolean;version?:number}
type Page = {items:Repository[];has_more:boolean}

export default function CodeRepositoryManager({csrf,projects}:{csrf:string;projects:Project[]}) {
  const [project,setProject]=useState(''), [offset,setOffset]=useState(0), [revision,setRevision]=useState(0)
  const [page,setPage]=useState<Page | null>(null), [draft,setDraft]=useState<Draft | null>(null)
  const [removing,setRemoving]=useState<Repository | null>(null), [message,setMessage]=useState('')
  const [busy,setBusy]=useState(false)
  const request=useRef<AbortController | null>(null), submitting=useRef(false)
  const dialog=useRef<HTMLDivElement | null>(null), previousFocus=useRef<HTMLElement | null>(null)
  useEffect(()=>{
    setPage(null)
    if(!project) return
    const controller=new AbortController()
    void fetch(`/api/projects/${encodeURIComponent(project)}/code-repositories?limit=50&offset=${offset}`,
      {credentials:'same-origin',signal:controller.signal})
      .then(response=>{if(!response.ok) throw new Error();return response.json()})
      .then(value=>{if(!controller.signal.aborted) setPage(value)})
      .catch(()=>{if(!controller.signal.aborted) setMessage('代码库加载失败，请刷新重试。')})
    return ()=>controller.abort()
  },[project,offset,revision])
  useEffect(()=>()=>request.current?.abort(),[])
  useEffect(()=>{
    if(!removing) return
    previousFocus.current=document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialog.current?.focus()
    return ()=>previousFocus.current?.focus()
  },[removing])
  function dialogKey(event:KeyboardEvent<HTMLDivElement>) {
    if(event.key === 'Escape' && !busy) {event.preventDefault();setRemoving(null);return}
    if(event.key !== 'Tab') return
    const controls=dialog.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
    if(!controls?.length) {event.preventDefault();return}
    const first=controls[0], last=controls[controls.length-1]
    if(event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {event.preventDefault();last.focus()}
    else if(!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus()}
  }
  async function save(event:FormEvent) {
    event.preventDefault()
    if(!draft || submitting.current || !draft.name.trim() || !draft.path.trim()) return
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    const {id,name,path,enabled,version}=draft
    try {
      const base=`/api/projects/${encodeURIComponent(project)}/code-repositories`
      const response=await fetch(id ? `${base}/${encodeURIComponent(id)}` : base,{method:id ? 'PUT' : 'POST',
        credentials:'same-origin',signal:controller.signal,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
        body:JSON.stringify(id ? {name,path,enabled,expected_version:version} : {name,path,enabled})})
      if(!response.ok) throw new Error(response.status === 409 ? '代码库已被修改，请刷新后重试。' : '保存失败，请检查服务器目录和访问权限。')
      if(!controller.signal.aborted) {setDraft(null);setMessage('代码库已保存。');setRevision(value=>value+1)}
    } catch(error) {if(!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，请刷新列表确认结果。' : (error as Error).message)}
    finally {if(!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  async function remove() {
    if(!removing || submitting.current) return
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    try {
      const response=await fetch(`/api/projects/${encodeURIComponent(project)}/code-repositories/${encodeURIComponent(removing.id)}?expected_version=${removing.version}`,
        {method:'DELETE',credentials:'same-origin',signal:controller.signal,headers:{'X-CSRF-Token':csrf}})
      if(!response.ok) throw new Error(response.status === 409 ? '代码库已被修改，请刷新后重试。' : '代码库移除失败，请重试。')
      if(!controller.signal.aborted) {setRemoving(null);setDraft(null);setMessage('代码库已移除。');setRevision(value=>value+1)}
    } catch(error) {if(!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，请刷新列表确认结果。' : (error as Error).message)}
    finally {if(!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  return <section className="card skill-page"><h2>代码库管理</h2><p>登记服务器上可只读访问的工程目录，供项目任务选择。</p>
    <fieldset className="skill-projects"><legend>所属项目</legend><div className="skill-project-options">{projects.filter(item=>item.role === 'owner' || item.role === 'maintainer').map(item=><button type="button" className="secondary" disabled={busy} aria-pressed={project === item.id} key={item.id} onClick={()=>{if(project !== item.id){setProject(item.id);setOffset(0);setDraft(null);setRemoving(null);setMessage('')}}}>{item.name}</button>)}</div></fieldset>
    {page && <><div className="actions"><button type="button" disabled={busy} onClick={()=>{setDraft({name:'',path:'',enabled:true});setMessage('')}}>登记代码库</button></div>
      {!page.items.length && <p>暂无登记的代码库。</p>}<ul>{page.items.map(item=><li key={item.id}><strong>{item.name}</strong> · {item.enabled ? '已启用' : '已停用'}<p>{item.path}</p><div className="actions"><button type="button" className="secondary" disabled={busy} onClick={()=>{setDraft(item);setMessage('')}}>编辑 {item.name}</button><button type="button" className="secondary" disabled={busy} onClick={()=>{setRemoving(item);setMessage('')}}>移除 {item.name}</button></div></li>)}</ul>
      <div className="actions"><button type="button" className="secondary" disabled={busy || offset === 0} onClick={()=>setOffset(value=>Math.max(0,value-50))}>上一页</button><button type="button" className="secondary" disabled={busy || !page.has_more || offset >= 10000} onClick={()=>setOffset(value=>value+50)}>下一页</button></div></>}
    {draft && <form onSubmit={save}><h3>{draft.id ? '编辑代码库' : '登记代码库'}</h3><label>代码库名称<input value={draft.name} maxLength={200} required disabled={busy} onChange={event=>setDraft({...draft,name:event.target.value})} /></label>
      <label>服务器目录<input value={draft.path} maxLength={4096} required disabled={busy} onChange={event=>setDraft({...draft,path:event.target.value})} /></label>
      <label className="check"><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event=>setDraft({...draft,enabled:event.target.checked})} />启用此代码库</label>
      <div className="actions"><button disabled={busy}>保存代码库</button><button type="button" className="secondary" disabled={busy} onClick={()=>setDraft(null)}>取消编辑</button></div></form>}
    {message && !removing && <p role="status">{message}</p>}
    {removing && createPortal(<div className="issue-dialog-backdrop" onMouseDown={event=>{if(event.target === event.currentTarget && !busy) setRemoving(null)}}><div ref={dialog} className="card issue-dialog task-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="repo-delete-title" tabIndex={-1} onKeyDown={dialogKey}>
      <h2 id="repo-delete-title">移除代码库</h2><p>移除“{removing.name}”的登记不会删除服务器文件，引用它的任务将不可用。</p>{message && <p role="status">{message}</p>}
      <div className="issue-dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={()=>setRemoving(null)}>取消</button><button type="button" disabled={busy} onClick={()=>void remove()}>确认移除</button></div>
    </div></div>,document.body)}
  </section>
}
