import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export default function MarkdownReport({content}:{content:string}) {
  return <div className="markdown-report"><Markdown remarkPlugins={[remarkGfm]} skipHtml components={{
    img: ({alt}) => <span>{alt || '图片'}</span>,
    a: ({href, children}) => href && /^https?:\/\//i.test(href)
      ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>,
  }}>{content}</Markdown></div>
}
