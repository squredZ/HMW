// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import GuestTasks from './GuestTasks'

afterEach(()=>{cleanup();vi.unstubAllGlobals()})

it('registers a configured text task and displays its report', async ()=>{
  const fetcher = vi.fn((url:string, options?:RequestInit)=>{
    if (url.includes('task-types')) return Promise.resolve(new Response(JSON.stringify({items:[{id:'t',name:'检视',inputs:[{key:'change',label:'修改说明',kind:'text',required:true}]}]})))
    if (options?.method === 'POST') return Promise.resolve(new Response(JSON.stringify({id:'run',state:'queued'}),{status:202}))
    return Promise.resolve(new Response(JSON.stringify({items:[{id:'run',project_id:'p',name:'检视',state:'completed',report:'# 结果',created_at:1}],has_more:false})))
  })
  vi.stubGlobal('fetch', fetcher)
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  fireEvent.click(await screen.findByRole('button',{name:'登记任务'}))
  fireEvent.change(screen.getByLabelText('任务所属项目'),{target:{value:'p'}})
  fireEvent.change(await screen.findByLabelText('任务类型'),{target:{value:'t'}})
  fireEvent.change(screen.getByLabelText('修改说明'),{target:{value:'修复错误'}})
  fireEvent.click(screen.getByRole('button',{name:'提交任务'}))
  await waitFor(()=>expect(fetcher.mock.calls.some(([,options])=>options?.method === 'POST')).toBe(true))
  expect(JSON.parse(fetcher.mock.calls.find(([,options])=>options?.method === 'POST')![1]!.body as string)).toEqual({project_id:'p',task_type_id:'t',inputs:{change:'修复错误'}})
  fireEvent.click(await screen.findByText('查看报告'))
  expect(await screen.findByRole('heading',{name:'结果'})).toBeTruthy()
})

it('renders Markdown reports without activating HTML, unsafe links or remote images', async ()=>{
  const report = '# 检视报告\n\n- **风险**\n\n| 项目 | 结果 |\n| --- | --- |\n| 结算 | 异常 |\n\n<script>alert(1)</script>\n\n[危险链接](javascript:alert(1))\n\n[文档](https://example.com/)\n\n![外部图片](https://example.com/a.png)'
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'run',project_id:'p',name:'检视',state:'completed',report,created_at:1}],has_more:false}))))
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  fireEvent.click(await screen.findByText('查看报告'))
  expect(await screen.findByRole('heading',{name:'检视报告'})).toBeTruthy()
  expect(screen.getByText('风险').tagName).toBe('STRONG')
  expect(document.querySelector('.markdown-report table')?.textContent).toContain('结算')
  expect(screen.getByRole('link',{name:'文档'}).getAttribute('rel')).toBe('noopener noreferrer')
  expect(document.querySelector('script')).toBeNull()
  expect(document.querySelector('img')).toBeNull()
  expect(document.querySelector('a[href^="javascript:"]')).toBeNull()
})

it('explains when the project tool policy changes', async ()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'run',project_id:'p',name:'检视',state:'failed',report:null,reason:'tool_policy_changed',created_at:1}],has_more:false}))))
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  expect(await screen.findByText('工具配置已变化，请重新提交任务。')).toBeTruthy()
})

it('shows the shared task execution history', async ()=>{
  const fetcher = vi.fn((url:string)=>Promise.resolve(new Response(JSON.stringify(url.includes('/events?')
    ? {items:[{id:1,attempt:2,type:'started',created_at:1,details:{}},{id:2,attempt:2,type:'completed',created_at:2,details:{usage:{input:10,output:5,cache_read:2,cache_write:0,total:17,partial:false}}}],has_more:false}
    : {items:[{id:'run',project_id:'p',name:'检视',state:'completed',report:'# 报告',created_at:1}],has_more:false}))))
  vi.stubGlobal('fetch',fetcher)
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看运行过程'}))
  expect(await screen.findByText('第 2 次运行 · 开始分析')).toBeTruthy()
  expect(screen.getByText('第 2 次运行 · 分析完成')).toBeTruthy()
  expect(screen.getByText('Token 用量：17（输入 10，输出 5，缓存读取 2，缓存写入 0）')).toBeTruthy()
  expect(fetcher.mock.calls.some(([url])=>url.startsWith('/api/guest/tasks/run/events?'))).toBe(true)
})

it('shows partial token usage for a failed task', async ()=>{
  const usage = {input:10,output:5,cache_read:2,cache_write:0,total:17,partial:true}
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'run',project_id:'p',name:'检视',state:'failed',report:null,reason:'provider_unavailable',created_at:1,usage}],has_more:false}))))
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  expect(await screen.findByText('Token 用量：至少 17（输入 10，输出 5，缓存读取 2，缓存写入 0）')).toBeTruthy()
})

it('submits a configured file input with the task', async ()=>{
  const fetcher = vi.fn((url:string, options?:RequestInit)=>{
    if (url.includes('task-types')) return Promise.resolve(new Response(JSON.stringify({items:[{id:'t',name:'检视',inputs:[{key:'patch',label:'补丁',kind:'file',required:true}]}]})))
    if (options?.method === 'POST') return Promise.resolve(new Response(JSON.stringify({id:'run',state:'queued'}),{status:202}))
    return Promise.resolve(new Response(JSON.stringify({items:[],has_more:false})))
  })
  vi.stubGlobal('fetch',fetcher)
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  fireEvent.click(await screen.findByRole('button',{name:'登记任务'}))
  fireEvent.change(screen.getByLabelText('任务所属项目'),{target:{value:'p'}})
  fireEvent.change(await screen.findByLabelText('任务类型'),{target:{value:'t'}})
  fireEvent.change(screen.getByLabelText('补丁'),{target:{files:[new File(['diff'],'change.txt',{type:'text/plain'})]}})
  fireEvent.submit(screen.getByRole('button',{name:'提交任务'}).closest('form')!)
  await waitFor(()=>expect(fetcher.mock.calls.some(([url])=>url === '/api/guest/tasks/with-files')).toBe(true))
  const data = fetcher.mock.calls.find(([url])=>url === '/api/guest/tasks/with-files')![1]!.body as FormData
  expect((data.get('file:patch') as File).name).toBe('change.txt')
  expect(data.get('project_id')).toBe('p')
})
