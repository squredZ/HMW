import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

type Project = {id:string;name:string;role:string}
type Capability = {name:string;label:string}
type Tool = Capability & {description:string;enabled:boolean;version:number}
type Catalog = {configured:boolean;items:Tool[];available:Capability[]}
type Draft = Capability & {description:string;enabled:boolean;version?:number}

export default function ToolManager({csrf,projects}:{csrf:string;projects:Project[]}) {
  const [project,setProject]=useState('')
  const [catalog,setCatalog]=useState<Catalog | null>(null)
  const [draft,setDraft]=useState<Draft | null>(null)
  const [removing,setRemoving]=useState<Tool | null>(null)
  const [busy,setBusy]=useState(false)
  const [message,setMessage]=useState('')
  const [revision,setRevision]=useState(0)
  const request=useRef<AbortController | null>(null)
  const submitting=useRef(false)
  const dialog=useRef<HTMLDivElement | null>(null)
  const previousFocus=useRef<HTMLElement | null>(null)

  useEffect(()=>{
    if(!project) return
    const controller=new AbortController()
    setCatalog(null)
    void fetch(`/api/projects/${encodeURIComponent(project)}/tools`,{credentials:'same-origin',signal:controller.signal})
      .then(response=>{if(!response.ok) throw new Error();return response.json()})
      .then(value=>{if(!controller.signal.aborted) setCatalog(value)})
      .catch(()=>{if(!controller.signal.aborted) setMessage('工具列表加载失败，请刷新重试。')})
    return ()=>controller.abort()
  },[project,revision])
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
    const buttons=dialog.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
    if(!buttons?.length) {event.preventDefault();return}
    const first=buttons[0],last=buttons[buttons.length-1]
    if(event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {event.preventDefault();last.focus()}
    else if(!event.shiftKey && document.activeElement === last) {event.preventDefault();first.focus()}
  }
  async function save(event:FormEvent) {
    event.preventDefault()
    if(!draft || submitting.current || !draft.label.trim()) return
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    const {name,label,description,enabled,version}=draft
    try {
      const base=`/api/projects/${encodeURIComponent(project)}/tools`
      const response=await fetch(version ? `${base}/${encodeURIComponent(name)}` : base,{method:version ? 'PUT' : 'POST',
        credentials:'same-origin',signal:controller.signal,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
        body:JSON.stringify(version ? {label,description,enabled,expected_version:version} : {name,label,description,enabled})})
      if(!response.ok) throw new Error(response.status === 409 ? '工具已被修改，请刷新后重试。' : '工具保存失败，请检查内容后重试。')
      if(!controller.signal.aborted) {setDraft(null);setMessage('工具已保存。');setRevision(value=>value+1)}
    } catch(error) {if(!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，请刷新工具列表确认结果。' : (error as Error).message)}
    finally {if(!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  async function remove() {
    if(!removing || submitting.current) return
    submitting.current=true;setBusy(true);setMessage('')
    const controller=new AbortController();request.current=controller
    try {
      const response=await fetch(`/api/projects/${encodeURIComponent(project)}/tools/${encodeURIComponent(removing.name)}?expected_version=${removing.version}`,
        {method:'DELETE',credentials:'same-origin',signal:controller.signal,headers:{'X-CSRF-Token':csrf}})
      if(!response.ok) throw new Error(response.status === 409 ? '工具已被修改，请刷新后重试。' : '工具移除失败，请重新加载后重试。')
      if(!controller.signal.aborted) {setRemoving(null);setDraft(null);setMessage('工具已移除。');setRevision(value=>value+1)}
    } catch(error) {if(!controller.signal.aborted) setMessage(error instanceof TypeError ? '网络异常，请刷新工具列表确认结果。' : (error as Error).message)}
    finally {if(!controller.signal.aborted) {setBusy(false);submitting.current=false}}
  }
  return <section className="card skill-page"><h2>工具管理</h2><p>按项目管理已实现的只读工具。工具本身不能新增写入权限或执行任意脚本。</p>
    <fieldset className="skill-projects"><legend>所属项目</legend>{!projects.some(item=>item.role === 'owner' || item.role === 'maintainer') && <p>暂无可管理的项目，请先创建项目。</p>}<div className="skill-project-options">{projects.filter(item=>item.role === 'owner' || item.role === 'maintainer').map(item=><button type="button" className="secondary" disabled={busy} aria-pressed={project === item.id} key={item.id} onClick={()=>{if(project !== item.id){setProject(item.id);setDraft(null);setRemoving(null);setMessage('')}}}>{item.name}</button>)}</div></fieldset>
    {catalog && <><p>{catalog.configured ? '当前项目仅允许已登记并启用的工具。' : '当前项目沿用默认工具。首次登记后，只有已登记并启用的工具可用于问一问、问题分析和 DIY 任务。'}</p>
      <h3>已登记工具</h3>{catalog.items.length === 0 && <p>暂无登记的工具。</p>}
      <ul>{catalog.items.map(item=><li key={item.name}><strong>{item.label}</strong> · {item.enabled ? '已启用' : '已停用'}<p>{item.description || '暂无说明'}</p><div className="actions"><button type="button" className="secondary" disabled={busy} onClick={()=>{setDraft({...item});setMessage('')}}>编辑 {item.label}</button><button type="button" className="secondary" disabled={busy} onClick={()=>{setMessage('');setRemoving(item)}}>移除 {item.label}</button></div></li>)}</ul>
      <h3>可添加的内置工具</h3><div className="skill-project-options">{catalog.available.filter(item=>!catalog.items.some(row=>row.name === item.name)).map(item=><button type="button" className="secondary" key={item.name} disabled={busy} onClick={()=>{setDraft({...item,description:'',enabled:true});setMessage('')}}>添加 {item.label}</button>)}</div></>}
    {draft && <form onSubmit={save}><h3>{draft.version ? '编辑工具' : '添加工具'}</h3><p>能力：{catalog?.available.find(item=>item.name === draft.name)?.label ?? draft.label}</p>
      <label>工具名称<input value={draft.label} maxLength={200} required disabled={busy} onChange={event=>setDraft({...draft,label:event.target.value})} /></label>
      <label>工具说明<textarea value={draft.description} maxLength={1000} rows={3} disabled={busy} onChange={event=>setDraft({...draft,description:event.target.value})} /></label>
      <label className="check"><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event=>setDraft({...draft,enabled:event.target.checked})} />启用此工具</label>
      <div className="actions"><button disabled={busy || !draft.label.trim()}>保存工具</button><button type="button" className="secondary" disabled={busy} onClick={()=>setDraft(null)}>取消编辑</button></div></form>}
    {message && !removing && <p role="status">{message}</p>}
    {removing && createPortal(<div className="issue-dialog-backdrop" onMouseDown={event=>{if(event.target === event.currentTarget && !busy) setRemoving(null)}}>
      <div ref={dialog} className="card issue-dialog task-confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="tool-delete-title" tabIndex={-1} onKeyDown={dialogKey}>
        <h2 id="tool-delete-title">移除工具</h2><p>移除“{removing.label}”后，项目任务将不能调用此工具。</p>{message && <p role="status">{message}</p>}
        <div className="issue-dialog-actions"><button type="button" className="secondary" disabled={busy} onClick={()=>setRemoving(null)}>取消</button><button type="button" disabled={busy} onClick={()=>void remove()}>确认移除</button></div>
      </div></div>,document.body)}
  </section>
}
