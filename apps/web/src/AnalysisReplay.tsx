import { useEffect, useState } from 'react'
import TokenUsage, { Usage } from './TokenUsage'

type Event = {id:number; attempt?:number; type:string; created_at:number; details:{tool?:string; resource_type?:string; result?:string; duration_ms?:number; usage?:Usage}}
type EventPage = {items:Event[]; has_more:boolean}
const tools:Record<string,string> = {list_resources:'查看资源目录', read_resource:'阅读资源', run_command:'运行只读命令', list_knowledge:'查看知识目录', read_knowledge:'阅读知识'}
const resources:Record<string,string> = {code:'代码', log:'日志', knowledge:'知识', skill:'Skill', input:'任务文件'}

function describe(event:Event):string {
  if (event.type === 'started') return '开始分析'
  if (event.type === 'completed') return '分析完成'
  if (event.type === 'failed') return '分析失败'
  if (event.type === 'tool') {
    const action = tools[event.details.tool || ''] || '调用工具'
    const resource = resources[event.details.resource_type || '']
    return `${action}${resource ? ` · ${resource}` : ''} · ${event.details.result === 'completed' ? '完成' : '失败'}`
  }
  return '运行事件'
}

type ReplayProps = {issueId:string; analysisId:string; active:boolean; owner?:boolean} | {taskId:string; active:boolean}

export default function AnalysisReplay(props:ReplayProps) {
  const {active} = props
  const endpoint = 'taskId' in props ? `/api/guest/tasks/${encodeURIComponent(props.taskId)}/events`
    : `/api/${props.owner ? '' : 'guest/'}issues/${encodeURIComponent(props.issueId)}/analyses/${encodeURIComponent(props.analysisId)}/events`
  const [open, setOpen] = useState(false)
  const [cursors, setCursors] = useState([0])
  const [page, setPage] = useState<EventPage | null>(null)
  const [error, setError] = useState('')
  const cursor = cursors[cursors.length - 1]
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    let timer:number | undefined
    async function load() {
      try {
        const response = await fetch(`${endpoint}?after=${cursor}&limit=100`, {credentials:'same-origin', signal:controller.signal})
        if (!response.ok) throw new Error()
        const result:EventPage = await response.json()
        if (!controller.signal.aborted) { setPage(result); setError('') }
      } catch {
        if (!controller.signal.aborted) setError('运行过程加载失败，请稍后重试。')
      } finally {
        if (active && !controller.signal.aborted) timer = window.setTimeout(load, 2000)
      }
    }
    setPage(null)
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [endpoint, active, open, cursor])
  return <div className="analysis-replay">
    <button type="button" className="secondary" onClick={()=>setOpen(value=>!value)}>{open ? '收起运行过程' : '查看运行过程'}</button>
    {open && <div aria-label="分析运行过程">
      {error && <p role="status">{error}</p>}
      {page && <>{page.items.length ? <ol>{page.items.map(event=><li key={event.id}>
        <span>{event.attempt ? `第 ${event.attempt} 次运行 · ` : ''}{describe(event)}</span>{typeof event.details.duration_ms === 'number' && <span> · {event.details.duration_ms} ms</span>}
        {event.details.usage && <p><TokenUsage usage={event.details.usage} /></p>}
      </li>)}</ol> : <p>暂无运行事件。</p>}
      <div className="actions"><button type="button" className="secondary" disabled={cursors.length === 1} onClick={()=>setCursors(current=>current.slice(0,-1))}>过程上一页</button>
        <button type="button" className="secondary" disabled={!page.has_more} onClick={()=>setCursors(current=>[...current,page.items[page.items.length-1].id])}>过程下一页</button></div></>}
    </div>}
  </div>
}
