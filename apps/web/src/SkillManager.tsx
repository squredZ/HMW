import { useEffect, useRef, useState } from 'react'

type Skill = {id:string; name:string; module:string; content:string; revision:string}

export default function SkillManager({project, module, csrf}:{project:string; module:string; csrf:string}) {
  const [name,setName] = useState('')
  const [content,setContent] = useState('')
  const [editing,setEditing] = useState<Skill | null>(null)
  const [editModule,setEditModule] = useState('')
  const [items,setItems] = useState<Skill[]>([])
  const [offset,setOffset] = useState(0)
  const [more,setMore] = useState(false)
  const [message,setMessage] = useState('')
  const [busy,setBusy] = useState(false)
  const generation = useRef(0)
  const request = useRef<AbortController | null>(null)

  useEffect(() => { generation.current++; request.current?.abort(); setBusy(false); setItems([]); setOffset(0); setMore(false); setName(''); setContent(''); setEditing(null); setEditModule(''); setMessage('') }, [project])
  useEffect(() => () => { generation.current++; request.current?.abort() }, [])

  async function load(next = 0) {
    if (!project) return
    const current = generation.current
    const controller = new AbortController(); request.current = controller
    setBusy(true); setMessage('')
    try {
      const response = await fetch(`/api/projects/${encodeURIComponent(project)}/skills?limit=50&offset=${next}`, {credentials:'same-origin', signal:controller.signal})
      if (!response.ok) throw new Error()
      const data: {items:Skill[]; has_more:boolean} = await response.json()
      if (current === generation.current) { setItems(data.items); setMore(data.has_more); setOffset(next); if (!data.items.length) setMessage('暂无 Skill') }
    } catch { if (current === generation.current) setMessage('Skill 加载失败，请重试。') }
    finally { if (current === generation.current) setBusy(false) }
  }

  async function save() {
    const selectedModule = editing ? editModule : module
    if (!project || !selectedModule.trim() || !name.trim() || !content.trim() || busy) return
    const current = generation.current
    const controller = new AbortController(); request.current = controller
    setBusy(true); setMessage('')
    try {
      const url = `/api/projects/${encodeURIComponent(project)}/skills${editing ? `/${encodeURIComponent(editing.id)}` : ''}`
      const values = {module:selectedModule.trim(),name:name.trim(),content:content.trim()}
      const response = await fetch(url, {method:editing ? 'PUT' : 'POST', credentials:'same-origin',
        headers:{'Content-Type':'application/json','X-CSRF-Token':csrf}, body:JSON.stringify(editing ? {...values,expected_revision:editing.revision} : values), signal:controller.signal})
      if (!response.ok) throw new Error(response.status === 409 ? 'Skill 已被修改，请重新加载后重试。' : 'Skill 保存失败，请检查内容并重试。')
      if (current === generation.current) { setName(''); setContent(''); setEditing(null); setEditModule(''); setItems([]); setOffset(0); setMore(false); setMessage('Skill 已保存') }
    } catch (error) { if (current === generation.current) setMessage((error as Error).message || 'Skill 保存失败，请检查内容并重试。') }
    finally { if (current === generation.current) setBusy(false) }
  }

  async function retire(id:string) {
    const current = generation.current
    const controller = new AbortController(); request.current = controller
    setBusy(true); setMessage('')
    try {
      const response = await fetch(`/api/projects/${encodeURIComponent(project)}/skills/${encodeURIComponent(id)}`, {method:'DELETE', credentials:'same-origin',headers:{'X-CSRF-Token':csrf}, signal:controller.signal})
      if (!response.ok) throw new Error()
      if (current === generation.current) { setItems(existing=>existing.filter(item=>item.id !== id)); setMessage('Skill 已停用') }
    } catch { if (current === generation.current) setMessage('Skill 停用失败，请重试。') }
    finally { if (current === generation.current) setBusy(false) }
  }

  async function readFile(file:File | undefined) {
    if (!file) return
    if (!/\.(md|txt)$/i.test(file.name) || file.size > 24000) { setMessage('请选择不超过 24 KB 的 UTF-8 Markdown 或文本文件。'); return }
    const current = generation.current
    try {
      const text = new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer())
      if (text.length > 8000) { if (current === generation.current) setMessage('Skill 内容不能超过 8000 个字符。'); return }
      if (current === generation.current) { setContent(text); setName(file.name.replace(/\.(md|txt)$/i, '')); setMessage('已载入文件，请检查后保存。') }
    } catch { if (current === generation.current) setMessage('文件无法按 UTF-8 读取。') }
  }

  return <section className="skill-manager"><h3>录入与管理 Skill</h3><p>保存到当前项目和上方选择的特性模块。分析时会匹配该模块与公共知识的 Skill。</p>
    <label>Skill 名称<input value={name} maxLength={200} disabled={busy} onChange={event=>setName(event.target.value)} /></label>
    {editing && <label>Skill 所属模块<input value={editModule} maxLength={200} disabled={busy} onChange={event=>setEditModule(event.target.value)} /></label>}
    <label>导入 Skill 文件<input type="file" accept=".md,.txt" disabled={busy} onChange={event=>void readFile(event.target.files?.[0])} /></label>
    <label>Skill 内容<textarea value={content} maxLength={8000} rows={8} disabled={busy} onChange={event=>setContent(event.target.value)} placeholder="填写排查步骤和判断方法" /></label>
    <div className="actions"><button type="button" disabled={busy || !project || !(editing ? editModule : module).trim() || !name.trim() || !content.trim()} onClick={()=>void save()}>{editing ? '保存修改' : '保存 Skill'}</button>{editing && <button type="button" className="secondary" disabled={busy} onClick={()=>{setEditing(null);setName('');setContent('');setEditModule('')}}>取消编辑</button>}<button type="button" className="secondary" disabled={busy || !project} onClick={()=>void load()}>加载 Skill</button></div>
    {items.map(item=><details key={item.id}><summary>{item.name} · {item.module}</summary><pre>{item.content}</pre><button type="button" className="secondary" disabled={busy} onClick={()=>{setEditing(item);setName(item.name);setContent(item.content);setEditModule(item.module);setMessage('')}}>编辑 {item.name}</button><button type="button" className="secondary" disabled={busy} onClick={()=>void retire(item.id)}>停用 {item.name}</button></details>)}
    {(offset > 0 || more) && <div className="actions"><button type="button" className="secondary" disabled={busy || offset === 0} onClick={()=>void load(Math.max(0,offset-50))}>Skill 上一页</button><button type="button" className="secondary" disabled={busy || !more} onClick={()=>void load(offset+50)}>Skill 下一页</button></div>}
    {message && <p role="status">{message}</p>}
  </section>
}
