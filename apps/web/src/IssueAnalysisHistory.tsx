import { useEffect, useState } from 'react'
import AnalysisReplay from './AnalysisReplay'
import ReportView from './ReportView'

type Usage = {input:number; output:number; cache_read:number; cache_write:number; total:number; partial?:boolean}
type Analysis = {id:string; state:string; report?:string | null; usage?:Usage | null; created_at?:number; is_current?:boolean}

export default function IssueAnalysisHistory({issueId, owner = false, revision = 0}:{issueId:string; owner?:boolean; revision?:number}) {
  const [open, setOpen] = useState(false)
  const [page, setPage] = useState(0)
  const [result, setResult] = useState<{items:Analysis[]; has_more:boolean} | null>(null)
  const [error, setError] = useState('')
  const base = owner ? '/api/issues' : '/api/guest/issues'
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    let timer:number | undefined
    let hasActive = false
    setResult(null); setError('')
    async function load() {
      try {
        const response = await fetch(`${base}/${encodeURIComponent(issueId)}/analyses?limit=20&offset=${page * 20}`, {credentials:'same-origin', signal:controller.signal})
        if (!response.ok) throw new Error()
        const value:{items:Analysis[]; has_more:boolean} = await response.json()
        if (!controller.signal.aborted) {
          hasActive = value.items.some(item=>item.state === 'queued' || item.state === 'running')
          setResult(value); setError('')
        }
      } catch {
        if (!controller.signal.aborted) setError('分析记录加载失败，请关闭后重试。')
      } finally {
        if (hasActive && !controller.signal.aborted) timer = window.setTimeout(load, 2000)
      }
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [base, issueId, open, page, revision])
  return <div><button type="button" className="secondary" onClick={() => setOpen(value => !value)}>{open ? '收起分析记录' : '查看分析记录'}</button>
    {open && <div>{error && <p role="status">{error}</p>}{result && <>
      {result.items.map(item => <div key={item.id}><p>分析时间：{item.created_at != null ? new Date(item.created_at * 1000).toLocaleString() : '未知'} · 状态：{item.state}{item.is_current === false ? ' · 修改前的历史报告' : ''}</p>
        <p>{item.usage ? `Token 用量${item.usage.partial ? '（部分用量，至少）' : ''}：输入 ${item.usage.input}，输出 ${item.usage.output}，缓存读取 ${item.usage.cache_read}，缓存写入 ${item.usage.cache_write}，总计 ${item.usage.total}` : 'Token 用量：未知'}</p>
        {item.report && <ReportView content={item.report} />}<AnalysisReplay issueId={issueId} analysisId={item.id} owner={owner} active={item.state === 'queued' || item.state === 'running'} /></div>)}
      <button type="button" disabled={page === 0} onClick={() => setPage(value => value - 1)}>分析记录上一页</button>
      <span>第 {page + 1} 页分析记录</span>
      <button type="button" disabled={!result.has_more} onClick={() => setPage(value => value + 1)}>分析记录下一页</button>
    </>}</div>}
  </div>
}
