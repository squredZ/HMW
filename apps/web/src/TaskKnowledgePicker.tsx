import { useEffect, useRef, useState } from 'react'

export default function TaskKnowledgePicker({project, selected, onChange, disabled}:{project:string; selected:string[]; onChange:(modules:string[])=>void; disabled:boolean}) {
  const [items,setItems] = useState<string[]>([])
  const [loading,setLoading] = useState(false)
  const [message,setMessage] = useState('')
  const [query,setQuery] = useState('')
  const request = useRef<AbortController | null>(null)
  useEffect(()=>{request.current?.abort();setItems([]);setLoading(false);setMessage('');setQuery('');return ()=>request.current?.abort()},[project])

  async function load() {
    if (!project || loading) return
    request.current?.abort()
    const controller = new AbortController(); request.current = controller
    setLoading(true); setMessage('')
    try {
      const response = await fetch(`/api/projects/${encodeURIComponent(project)}/modules`,{credentials:'same-origin',signal:controller.signal})
      if (!response.ok) throw new Error()
      const result:unknown = await response.json()
      if (!Array.isArray(result) || !result.every(item=>typeof item === 'string')) throw new Error()
      if (!controller.signal.aborted) setItems(result)
    } catch { if (!controller.signal.aborted) setMessage('知识模块加载失败，请重试或手动填写。') }
    finally { if (!controller.signal.aborted) setLoading(false) }
  }

  const matches = items.filter(item=>item.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  return <fieldset><legend>选择已有知识模块</legend><p>可选择已有模块或手动填写；最多选择 50 个。列表包含知识和 Skill 使用过的模块。</p>
    <button type="button" className="secondary" disabled={disabled || loading || !project} onClick={()=>void load()}>加载知识模块</button>
    {items.length > 0 && <label>筛选知识模块<input value={query} disabled={disabled || loading} onChange={event=>setQuery(event.target.value)} /></label>}
    {matches.length > 50 && <p>仅显示前 50 个匹配项，请输入名称筛选。</p>}
    {matches.slice(0,50).map(item=><label className="check" key={item}><input type="checkbox" aria-label={`选择知识模块 ${item}`} checked={selected.includes(item)}
      disabled={disabled || loading || (!selected.includes(item) && selected.filter(value=>value.trim()).length >= 50)}
      onChange={event=>onChange(event.target.checked ? [...selected.filter(value=>value.trim()),item] : selected.filter(value=>value !== item))} />{item}</label>)}
    {message && <p role="status">{message}</p>}
  </fieldset>
}
