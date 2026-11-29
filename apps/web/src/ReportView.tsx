import { lazy, Suspense, useEffect, useRef, useState } from 'react'

const MarkdownReport = lazy(() => import('./MarkdownReport'))

export default function ReportView({content}:{content:string}) {
  const objectUrl = useRef<string | null>(null)
  const [error, setError] = useState('')

  useEffect(() => () => {
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current)
    objectUrl.current = null
  }, [content])

  function download() {
    try {
      if (!objectUrl.current) objectUrl.current = URL.createObjectURL(new Blob([content], {type:'text/markdown;charset=utf-8'}))
      const link = document.createElement('a')
      link.href = objectUrl.current
      link.download = 'report.md'
      document.body.appendChild(link)
      try { link.click() } finally { link.remove() }
      setError('')
    } catch {
      setError('报告下载失败，请稍后重试。')
    }
  }

  return <div><button type="button" className="secondary" onClick={download}>下载 Markdown</button>{error && <p role="status">{error}</p>}<Suspense fallback={<p>正在加载报告…</p>}><MarkdownReport content={content} /></Suspense></div>
}
