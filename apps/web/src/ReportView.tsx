import { lazy, Suspense } from 'react'

const MarkdownReport = lazy(() => import('./MarkdownReport'))

export default function ReportView({content}:{content:string}) {
  return <Suspense fallback={<p>正在加载报告…</p>}><MarkdownReport content={content} /></Suspense>
}
