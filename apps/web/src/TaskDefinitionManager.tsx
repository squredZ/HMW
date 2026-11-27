import { FormEvent, useEffect, useRef, useState } from 'react'

type Project = {id:string; name:string; role:string}
type Input = {key:string; label:string; kind:'text' | 'file'; required:boolean}
type Definition = {id:string; version:number; name:string; prompt:string; enabled:boolean; inputs:Input[]; tools:string[]; knowledge_modules:string[]; skill_ids:string[]; code_repository_ids:string[]}
type Draft = Omit<Definition, 'id' | 'version'>
type Page = {items:Definition[]; has_more:boolean}
const tools = [
  ['list_knowledge', '查看知识目录'], ['read_knowledge', '阅读知识'],
  ['list_resources', '查看资源目录'], ['read_resource', '阅读资源'], ['run_command', '运行只读命令'],
] as const
const emptyDraft = ():Draft => ({name:'',prompt:'',enabled:false,inputs:[],tools:[],knowledge_modules:[],skill_ids:[],code_repository_ids:[]})
const lines = (value:string) => value.split('\n').map(item=>item.trim()).filter(Boolean)

export default function TaskDefinitionManager({csrf, projects}:{csrf:string; projects:Project[]}) {
  const [project, setProject] = useState('')
  const [page, setPage] = useState<Page | null>(null)
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [editing, setEditing] = useState<Definition | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const pending = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!project) return
    const controller = new AbortController()
    setPage(null)
    void fetch(`/api/projects/${encodeURIComponent(project)}/task-definitions?limit=50&offset=${offset}`, {credentials:'same-origin',signal:controller.signal})
      .then(response=>{if (!response.ok) throw new Error(); return response.json()})
      .then(data=>{if (!controller.signal.aborted) setPage(data)})
      .catch(()=>{if (!controller.signal.aborted) setMessage('任务类型加载失败，请重试。')})
    return ()=>controller.abort()
  }, [project, offset, revision])
  useEffect(()=>()=>pending.current?.abort(), [])

  function changeInput(index:number, value:Partial<Input>) {
    setDraft(current=>current && ({...current, inputs:current.inputs.map((item, i)=>i === index ? {...item,...value} : item)}))
  }
  async function save(event:FormEvent) {
    event.preventDefault()
    if (!draft || busy) return
    setBusy(true); setMessage('')
    const controller = new AbortController(); pending.current = controller
    try {
      const base = `/api/projects/${encodeURIComponent(project)}/task-definitions`
      const values = {...draft, knowledge_modules:lines(draft.knowledge_modules.join('\n')),
        skill_ids:lines(draft.skill_ids.join('\n')), code_repository_ids:lines(draft.code_repository_ids.join('\n'))}
      const response = await fetch(editing ? `${base}/${encodeURIComponent(editing.id)}` : base, {
        method:editing ? 'PUT' : 'POST', credentials:'same-origin', signal:controller.signal,
        headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
        body:JSON.stringify(editing ? {...values,expected_version:editing.version} : values),
      })
      if (!response.ok) throw new Error(response.status === 409 ? '配置已被修改，请重新加载后再保存。' : '保存失败，请检查配置后重试。')
      if (!controller.signal.aborted) { setDraft(null); setEditing(null); setMessage('任务类型已保存。'); setRevision(value=>value+1) }
    } catch (error) { if (!controller.signal.aborted) setMessage((error as Error).message || '保存失败，请重试。') }
    finally { if (!controller.signal.aborted) setBusy(false) }
  }
  async function remove(item:Definition) {
    if (busy || !window.confirm(`确定删除任务类型“${item.name}”？`)) return
    setBusy(true); setMessage('')
    const controller = new AbortController(); pending.current = controller
    try {
      const response = await fetch(`/api/projects/${encodeURIComponent(project)}/task-definitions/${encodeURIComponent(item.id)}?expected_version=${item.version}`, {
        method:'DELETE',credentials:'same-origin',signal:controller.signal,headers:{'X-CSRF-Token':csrf},
      })
      if (!response.ok) throw new Error(response.status === 409 ? '配置已被修改，请重新加载后删除。' : '删除失败，请重试。')
      if (!controller.signal.aborted) { setDraft(null); setEditing(null); setMessage('任务类型已删除。'); setRevision(value=>value+1) }
    } catch (error) { if (!controller.signal.aborted) setMessage((error as Error).message || '删除失败，请重试。') }
    finally { if (!controller.signal.aborted) setBusy(false) }
  }
  function edit(item:Definition) {
    const {id: _id, version: _version, ...values} = item
    setEditing(item); setDraft(values); setMessage('')
  }
  return <section className="card task-definition-manager"><h2>任务编排</h2>
    <p>配置项目任务的输入、提示词和只读资源。任务运行功能仍在开发，保存配置后暂不能由访客发起。</p>
    <label>编排项目<select value={project} disabled={busy} onChange={event=>{setProject(event.target.value);setDraft(null);setEditing(null);setPage(null);setOffset(0);setMessage('')}}>
      <option value="">选择项目</option>{projects.filter(item=>item.role === 'owner' || item.role === 'maintainer').map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    {project && <><div className="actions"><button type="button" disabled={busy} onClick={()=>{setEditing(null);setDraft(emptyDraft());setMessage('')}}>新建任务类型</button>
      <button type="button" className="secondary" disabled={busy} onClick={()=>setRevision(value=>value+1)}>刷新配置</button></div>
      {page && <>{page.items.length === 0 && <p>暂无任务类型。</p>}<ul>{page.items.map(item=><li key={item.id}>{item.name} · {item.enabled ? '已启用' : '未启用'} · 版本 {item.version} <button type="button" className="secondary" disabled={busy} onClick={()=>edit(item)}>编辑 {item.name}</button> <button type="button" className="secondary" disabled={busy} onClick={()=>void remove(item)}>删除 {item.name}</button></li>)}</ul>
        <div className="actions"><button type="button" className="secondary" disabled={busy || offset === 0} onClick={()=>setOffset(value=>Math.max(0,value-50))}>上一页</button><button type="button" className="secondary" disabled={busy || !page.has_more || offset >= 10000} onClick={()=>setOffset(value=>value+50)}>下一页</button></div></>}
    </>}
    {draft && <form onSubmit={save}><h3>{editing ? '编辑任务类型' : '新建任务类型'}</h3>
      <label>任务名称<input required maxLength={200} value={draft.name} disabled={busy} onChange={event=>setDraft({...draft,name:event.target.value})} /></label>
      <label>任务提示词<textarea required maxLength={8000} rows={6} value={draft.prompt} disabled={busy} onChange={event=>setDraft({...draft,prompt:event.target.value})} /></label>
      <label className="check"><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event=>setDraft({...draft,enabled:event.target.checked})} />启用任务类型</label>
      <fieldset><legend>输入字段</legend>{draft.inputs.map((item,index)=><div key={index}>
        <label>输入标识 {index+1}<input required pattern="[A-Za-z][A-Za-z0-9_]*" maxLength={64} value={item.key} disabled={busy} onChange={event=>changeInput(index,{key:event.target.value})} /></label>
        <label>输入名称 {index+1}<input required maxLength={200} value={item.label} disabled={busy} onChange={event=>changeInput(index,{label:event.target.value})} /></label>
        <label>输入类型 {index+1}<select value={item.kind} disabled={busy} onChange={event=>changeInput(index,{kind:event.target.value as Input['kind']})}><option value="text">文本</option><option value="file">文件</option></select></label>
        <label className="check"><input type="checkbox" checked={item.required} disabled={busy} onChange={event=>changeInput(index,{required:event.target.checked})} />输入 {index+1} 必填</label>
        <button type="button" className="secondary" disabled={busy} onClick={()=>setDraft({...draft,inputs:draft.inputs.filter((_,i)=>i !== index)})}>移除输入 {index+1}</button>
      </div>)}<button type="button" className="secondary" disabled={busy || draft.inputs.length >= 20} onClick={()=>setDraft({...draft,inputs:[...draft.inputs,{key:'',label:'',kind:'text',required:true}]})}>添加输入</button></fieldset>
      <fieldset><legend>可用工具</legend>{tools.map(([key,label])=><label className="check" key={key}><input type="checkbox" checked={draft.tools.includes(key)} disabled={busy} onChange={event=>setDraft({...draft,tools:event.target.checked ? [...draft.tools,key] : draft.tools.filter(item=>item !== key)})} />{label}</label>)}</fieldset>
      <label>知识模块（每行一个）<textarea value={draft.knowledge_modules.join('\n')} disabled={busy} onChange={event=>setDraft({...draft,knowledge_modules:event.target.value.split('\n')})} onBlur={()=>setDraft({...draft,knowledge_modules:lines(draft.knowledge_modules.join('\n'))})} /></label>
      <label>Skill 标识（每行一个）<textarea value={draft.skill_ids.join('\n')} disabled={busy} onChange={event=>setDraft({...draft,skill_ids:event.target.value.split('\n')})} onBlur={()=>setDraft({...draft,skill_ids:lines(draft.skill_ids.join('\n'))})} /></label>
      <label>代码库标识（每行一个）<textarea value={draft.code_repository_ids.join('\n')} disabled={busy} onChange={event=>setDraft({...draft,code_repository_ids:event.target.value.split('\n')})} onBlur={()=>setDraft({...draft,code_repository_ids:lines(draft.code_repository_ids.join('\n'))})} /></label>
      <div className="actions"><button disabled={busy}>保存任务类型</button><button type="button" className="secondary" disabled={busy} onClick={()=>{setDraft(null);setEditing(null)}}>取消</button></div>
    </form>}
    {message && <p role="status">{message}</p>}
  </section>
}
