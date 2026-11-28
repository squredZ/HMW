import { useEffect, useRef, useState } from 'react'

type Repository = {id:string; name:string; enabled:boolean}

export default function TaskRepositoryPicker({project,selected,onChange,disabled}:{project:string;selected:string[];onChange:(ids:string[])=>void;disabled:boolean}) {
  const [items,setItems]=useState<Repository[]>([])
  const [offset,setOffset]=useState(0)
  const [hasMore,setHasMore]=useState(false)
  const [loading,setLoading]=useState(false)
  const [message,setMessage]=useState('')
  const request=useRef<AbortController | null>(null)
  useEffect(()=>{request.current?.abort();setItems([]);setOffset(0);setHasMore(false);setLoading(false);setMessage('');return ()=>request.current?.abort()},[project])

  async function load(next=0) {
    if (!project || loading) return
    request.current?.abort()
    const controller=new AbortController();request.current=controller
    setLoading(true);setMessage('')
    try {
      const response=await fetch(`/api/projects/${encodeURIComponent(project)}/code-repositories?limit=50&offset=${next}`,
        {credentials:'same-origin',signal:controller.signal})
      if (!response.ok) throw new Error()
      const result:{items:Repository[];has_more:boolean}=await response.json()
      if (!controller.signal.aborted) {setItems(result.items.filter(item=>item.enabled));setHasMore(result.has_more);setOffset(next);if (!result.items.length) setMessage('暂无可选代码库。')}
    } catch {if(!controller.signal.aborted) setMessage('代码库加载失败，请重试。')}
    finally {if(!controller.signal.aborted) setLoading(false)}
  }
  return <fieldset><legend>任务代码库</legend><p>可选择当前项目最多 10 个启用的代码库；还需启用资源目录和读取工具。</p>
    <div className="actions"><button type="button" className="secondary" disabled={disabled || loading || !project} onClick={()=>void load()}>加载可选代码库</button>
      <button type="button" className="secondary" disabled={disabled || loading || selected.length === 0} onClick={()=>onChange([])}>清空已选代码库</button><span>已选 {selected.length} 个</span></div>
    {items.map(item=><label className="check" key={item.id}><input type="checkbox" checked={selected.includes(item.id)} disabled={disabled || loading || (!selected.includes(item.id) && selected.length >= 10)}
      onChange={event=>onChange(event.target.checked ? [...selected,item.id] : selected.filter(id=>id !== item.id))} />{item.name}</label>)}
    {(offset > 0 || hasMore) && <div className="actions"><button type="button" className="secondary" disabled={disabled || loading || offset === 0} onClick={()=>void load(Math.max(0,offset-50))}>代码库上一页</button><button type="button" className="secondary" disabled={disabled || loading || !hasMore || offset >= 10000} onClick={()=>void load(offset+50)}>代码库下一页</button></div>}
    {message && <p role="status">{message}</p>}
  </fieldset>
}
