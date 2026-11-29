// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import GuestIssues from './GuestIssues'
import OwnerIssues from './OwnerIssues'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

it('allows the owner to register a shared issue', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'i1'}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',project_name:'项目一',module:'通信',title:'连接失败',description:'连接失败',state:'new',version:1}],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<OwnerIssues csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'}]} />)
  await screen.findByText('暂无问题。')
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'通信'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'连接失败'}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  await screen.findByText('问题已登记。')
  expect(fetcher.mock.calls[1][0]).toBe('/api/issues')
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({project_id:'p1',module:'通信',description:'连接失败'})
  expect(screen.getByRole('button',{name:'查看问题：连接失败'})).toBeTruthy()
})

it('allows the owner to include an optional log when registering an issue', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'i1'}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<OwnerIssues csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'}]} />)
  await screen.findByText('暂无问题。')
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'通信'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'连接失败'}})
  fireEvent.change(screen.getByLabelText('问题日志（可选）'),{target:{files:[new File(['错误'],'failure.txt',{type:'text/plain'})]}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  await screen.findByText('问题已登记。')
  expect(fetcher.mock.calls[1][0]).toBe('/api/issues/with-log')
  const body = fetcher.mock.calls[1][1].body as FormData
  expect((body.get('log') as File).name).toBe('failure.txt')
  expect(body.get('project_id')).toBe('p1')
  expect(fetcher.mock.calls[1][1].headers['X-CSRF-Token']).toBe('token')
})

it('asks for confirmation before deleting an issue', async () => {
  const issue = {id:'i1',project_name:'项目一',module:'通信',title:'连接失败',description:'故障',state:'new',version:2}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[issue],has_more:false})))
    .mockResolvedValueOnce(new Response(null,{status:204}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：连接失败'}))
  fireEvent.click(screen.getByRole('button',{name:'删除问题'}))
  expect(screen.getByRole('dialog',{name:'删除问题'})).toBeTruthy()
  expect(fetcher).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button',{name:'确认删除'}))
  await screen.findByText('问题已删除。')
  expect(fetcher.mock.calls[1][0]).toBe('/api/issues/i1?expected_version=2')
  expect(fetcher.mock.calls[1][1].method).toBe('DELETE')
})

it('prevents deleting an issue while its analysis is queued', async () => {
  const issue = {id:'i1',project_name:'项目一',title:'故障',description:'故障',state:'new',version:1,analysis_state:'queued'}
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[issue],has_more:false}))))
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：故障'}))
  expect((screen.getByRole('button',{name:'删除问题'}) as HTMLButtonElement).disabled).toBe(true)
})

it('edits an issue with its current version', async () => {
  const issue = {id:'i1',project_name:'项目一',module:'旧模块',title:'旧现象',description:'旧现象',state:'new',version:1}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[issue],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'i1',version:2})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{...issue,module:'新模块',title:'新现象',description:'新现象',version:2}],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：旧现象'}))
  fireEvent.click(screen.getByRole('button',{name:'编辑问题'}))
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'新模块'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'新现象'}})
  fireEvent.click(screen.getByRole('button',{name:'保存修改'}))
  await screen.findByText('问题已更新。')
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({module:'新模块',description:'新现象',expected_version:1})
})

it('shows historical reports after issue content changes', async () => {
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',project_name:'项目一',module:'通信',description:'新现象',state:'new',analysis:null}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'old',state:'completed',created_at:1,report:'旧报告',usage:null,is_current:false}],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：新现象'}))
  fireEvent.click(screen.getByRole('button',{name:'查看分析记录'}))
  expect(await screen.findByText(/修改前的历史报告/)).toBeTruthy()
  expect(await screen.findByText('旧报告')).toBeTruthy()
})

it('renders guest current and historical reports safely as Markdown', async () => {
  const report = '# 排查结论\n\n- **原因**\n\n<script>alert(1)</script>\n\n![外部图](https://example.com/image.png)'
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',project_name:'项目一',description:'现象',state:'new',analysis:{state:'completed',report}}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'old',state:'completed',report:'# 历史结论',usage:null,is_current:false}],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：现象'}))
  expect(await screen.findByRole('heading',{name:'排查结论'})).toBeTruthy()
  expect(screen.getByText('原因').tagName).toBe('STRONG')
  expect(document.querySelector('script')).toBeNull()
  expect(document.querySelector('img')).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'查看分析记录'}))
  expect(await screen.findByRole('heading',{name:'历史结论'})).toBeTruthy()
})

it('renders the owner issue report as Markdown', async () => {
  const issue = {id:'i1',project_name:'项目一',title:'故障',description:'故障',state:'new',version:1,analysis:{state:'completed',report:'# 排查报告'}}
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[issue],has_more:false}))))
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：故障'}))
  expect(await screen.findByRole('heading',{name:'排查报告'})).toBeTruthy()
})

it('lets the owner inspect analysis history and replay using owner endpoints', async () => {
  const issue = {id:'i1',project_name:'项目一',title:'故障',description:'故障',state:'new',version:1,analysis:{state:'completed',report:'报告'}}
  const fetcher = vi.fn((url:string)=>Promise.resolve(new Response(JSON.stringify(url.includes('/events?')
    ? {items:[{id:1,type:'started',created_at:1,details:{}}],has_more:false}
    : url.includes('/analyses?') ? {items:[{id:'run',state:'completed',report:'历史分析',usage:null,is_current:true}],has_more:false}
    : {items:[issue],has_more:false}))))
  vi.stubGlobal('fetch',fetcher)
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：故障'}))
  fireEvent.click(screen.getByRole('button',{name:'查看分析记录'}))
  expect(await screen.findByText('历史分析')).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'查看运行过程'}))
  expect(await screen.findByText('开始分析')).toBeTruthy()
  expect(fetcher.mock.calls.some(([url])=>url.startsWith('/api/issues/i1/analyses/run/events?'))).toBe(true)
})

it('lets the owner start analysis and refresh its state', async () => {
  const issue = {id:'i1',project_name:'项目一',title:'故障',description:'故障',state:'new',version:1}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[issue],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'run',state:'queued'}),{status:202}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{...issue,analysis_state:'queued'}],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：故障'}))
  fireEvent.click(screen.getByRole('button',{name:'开始分析'}))
  await waitFor(()=>expect(fetcher.mock.calls.some(([url])=>url === '/api/issues/i1/analyze')).toBe(true))
  const call = fetcher.mock.calls.find(([url])=>url === '/api/issues/i1/analyze')!
  expect(call[1].headers['X-CSRF-Token']).toBe('token')
  expect(await screen.findByText('分析已排队。')).toBeTruthy()
  expect((screen.getByRole('button',{name:'分析排队中'}) as HTMLButtonElement).disabled).toBe(true)
})

it('refreshes active owner analysis history until it completes', async () => {
  const issue = {id:'i1',project_name:'项目一',title:'故障',description:'故障',state:'new',version:1}
  let historyCalls = 0
  const fetcher = vi.fn((url:string)=>{
    if (!url.includes('/analyses?')) return Promise.resolve(new Response(JSON.stringify({items:[issue],has_more:false})))
    historyCalls++
    return Promise.resolve(new Response(JSON.stringify({items:[{id:'run',state:historyCalls === 1 ? 'running' : 'completed',usage:null}],has_more:false})))
  })
  vi.stubGlobal('fetch',fetcher)
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：故障'}))
  fireEvent.click(screen.getByRole('button',{name:'查看分析记录'}))
  await screen.findByText(/状态：running/)
  expect(await screen.findByText(/状态：completed/, {}, {timeout:5000})).toBeTruthy()
  expect(historyCalls).toBe(2)
})

it('shows guest issues as a summary list and reveals details only when selected', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'i1',project_name:'项目一',module:'通信',description:'连接失败\n完整排查细节',log_filename:'a.log',state:'new',analysis:{state:'completed',report:'完整分析报告'}}],has_more:false}))))
  render(<GuestIssues projects={[]} />)
  expect(await screen.findByRole('table',{name:'共享问题列表'})).toBeTruthy()
  expect(screen.getByText('通信')).toBeTruthy()
  expect(screen.getByText('分析完成')).toBeTruthy()
  expect(screen.queryByText('完整分析报告')).toBeNull()
  expect(screen.queryByText(/完整排查细节/)).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'查看问题：连接失败'}))
  expect(screen.getByText('完整分析报告')).toBeTruthy()
  expect(screen.getByText(/完整排查细节/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'查看问题：连接失败'}))
  expect(screen.queryByText('完整分析报告')).toBeNull()
})

it('loads the owner list on entry and opens issue actions only on selection', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'i1',project_name:'项目一',module:'通信',title:'连接失败',description:'完整详情',state:'new',version:1,analysis_state:'running',analysis:{state:'running',report:'分析记录'}}],has_more:false}))))
  render(<OwnerIssues csrf="token" />)
  expect(await screen.findByRole('table',{name:'负责人问题列表'})).toBeTruthy()
  expect(screen.getByText('通信')).toBeTruthy()
  expect(screen.getByText('分析中')).toBeTruthy()
  expect(screen.queryByText('完整详情')).toBeNull()
  expect(screen.queryByText('分析记录')).toBeNull()
  expect(screen.queryByLabelText('处理说明')).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'查看问题：连接失败'}))
  expect(screen.getByText('完整详情')).toBeTruthy()
  expect(screen.getByText('分析记录')).toBeTruthy()
  expect(screen.getByLabelText('处理说明')).toBeTruthy()
})

it('refreshes owner analysis status without losing the open details or draft reason', async () => {
  const issue = {id:'i1',project_name:'项目一',title:'故障',description:'描述',state:'new',version:1,analysis_state:'running'}
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[issue],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{...issue,analysis_state:'completed',analysis:{state:'completed',report:'完成报告'}}],has_more:false}))))
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：故障'}))
  fireEvent.change(screen.getByLabelText('处理说明'),{target:{value:'尚未提交的说明'}})
  expect(await screen.findByText('完成报告', {}, {timeout:5000})).toBeTruthy()
  expect((screen.getByLabelText('处理说明') as HTMLInputElement).value).toBe('尚未提交的说明')
})

it('submits a visitor issue with an optional log and shows the shared list', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'i1'}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',project_id:'p1',project_name:'项目一',module:'接口',description:'请求失败',log_filename:'app.log',state:'new',analysis:null}],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<GuestIssues projects={[{id:'p1',name:'项目一'}]} />)
  await screen.findByText('暂无问题。')
  expect(screen.queryByLabelText('问题所属项目')).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  fireEvent.change(screen.getByLabelText('问题所属项目'),{target:{value:'p1'}})
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'接口'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'请求失败'}})
  expect((screen.getByRole('button',{name:'提交问题'}) as HTMLButtonElement).disabled).toBe(false)
  const log = new File(['error'], 'app.log', {type:'text/plain'})
  fireEvent.change(screen.getByLabelText('日志文件'),{target:{files:[log]}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  await screen.findByText('问题已提交。')
  expect(await screen.findByText('请求失败')).toBeTruthy()
  const body = fetcher.mock.calls[1][1].body as FormData
  expect(body.get('project_id')).toBe('p1')
  expect(body.get('module')).toBe('接口')
  expect(body.get('description')).toBe('请求失败')
  expect(body.get('log')).toBe(log)
})

it('reuses the submission key after a network failure and changes it when the issue changes', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockRejectedValueOnce(new TypeError('network'))
    .mockRejectedValueOnce(new TypeError('network'))
    .mockRejectedValueOnce(new TypeError('network'))
  vi.stubGlobal('fetch', fetcher)
  render(<GuestIssues projects={[{id:'p1',name:'项目一'}]} />)
  await screen.findByText('暂无问题。')
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  fireEvent.change(screen.getByLabelText('问题所属项目'),{target:{value:'p1'}})
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'接口'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'请求失败'}})
  fireEvent.change(screen.getByLabelText('日志文件'),{target:{files:[new File(['x'],'app.log')]}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  await screen.findByText('网络异常，提交结果未知，请直接重试。')
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(3))
  await screen.findByText('网络异常，提交结果未知，请直接重试。')
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'新的问题'}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(4))
  const keys = fetcher.mock.calls.slice(1).map(call => call[1].headers['Idempotency-Key'])
  expect(keys[0]).toMatch(/^[\da-f-]{36}$/)
  expect(keys[1]).toBe(keys[0])
  expect(keys[2]).not.toBe(keys[0])
})

it('queues analysis and displays the resulting report after polling', async () => {
  const issue = {id:'i1',project_name:'项目一',module:'接口',description:'请求失败',log_filename:'app.log',state:'new'}
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[issue],has_more:false})))
    .mockResolvedValueOnce(new Response('{}'))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{...issue,analysis:{state:'queued'}}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{...issue,analysis:{state:'succeeded',report:'分析报告'}}],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：请求失败'}))
  fireEvent.click(await screen.findByRole('button',{name:'分析问题'}))
  expect(await screen.findByText('分析报告', {}, {timeout:5000})).toBeTruthy()
  expect(fetcher.mock.calls[1][0]).toBe('/api/guest/issues/i1/analyze')
})

it('lets the owner transition an issue with a reason and version', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',project_name:'项目一',title:'接口异常',description:'请求失败',state:'new',version:1}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'i1',state:'triaged',version:2})))
  vi.stubGlobal('fetch', fetcher)
  render(<OwnerIssues csrf="token" />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：接口异常'}))
  await screen.findByText('请求失败')
  fireEvent.change(screen.getByLabelText('处理说明'),{target:{value:'已完成分诊'}})
  fireEvent.click(screen.getByRole('button',{name:'标记已分诊'}))
  await screen.findByText('问题状态已更新。')
  expect(fetcher.mock.calls[1][0]).toBe('/api/issues/i1/transition')
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({state:'triaged',reason:'已完成分诊',expected_version:1})
  expect(screen.getByText('已分诊')).toBeTruthy()
})

it('shows analysis failures for older issues without optional fields', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'old',description:'旧问题',analysis:{state:'failed',reason:'日志无法读取'}}],has_more:false}))))
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：旧问题'}))
  expect(screen.getByText('失败原因：分析失败，请联系负责人检查后重试。')).toBeTruthy()
  expect((screen.getByRole('button',{name:'分析问题'}) as HTMLButtonElement).disabled).toBe(false)
  expect(screen.getByText('未上传日志，分析将基于问题描述和可用资料。')).toBeTruthy()
})

it('keeps polling an active analysis after repeated list failures', async () => {
  const issue = {id:'i1',description:'待分析',analysis:{state:'running'}}
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[issue],has_more:false})))
    .mockResolvedValueOnce(new Response('', {status:500}))
    .mockResolvedValueOnce(new Response('', {status:500}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{...issue,analysis:{state:'succeeded',report:'恢复后的报告'}}],has_more:false}))))
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：待分析'}))
  expect(await screen.findByText('恢复后的报告', {}, {timeout:8000})).toBeTruthy()
}, 10000)


it('pages through shared issues and polls the current page', async () => {
  const fetcher = vi.fn((url: string) => {
    if (url.includes('offset=50')) return Promise.resolve(new Response(JSON.stringify({items:[{id:'second',description:'第二页问题',log_filename:'second.log',analysis:{state:'running'}}],has_more:false})))
    return Promise.resolve(new Response(JSON.stringify({items:[{id:'first',description:'第一页问题'}],has_more:true})))
  })
  vi.stubGlobal('fetch', fetcher)
  render(<GuestIssues projects={[]} />)
  await screen.findByText('第一页问题')
  fireEvent.click(screen.getByRole('button',{name:'下一页'}))
  expect(await screen.findByText('第二页问题')).toBeTruthy()
  await new Promise(resolve => setTimeout(resolve, 2200))
  expect(fetcher.mock.calls.filter(call => call[0].includes('offset=50')).length).toBeGreaterThanOrEqual(2)
  fireEvent.click(screen.getByRole('button',{name:'上一页'}))
  expect(await screen.findByText('第一页问题')).toBeTruthy()
})

it('explains the upload size limit', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false}))).mockResolvedValueOnce(new Response('', {status:413})))
  render(<GuestIssues projects={[{id:'p1',name:'项目一'}]} />)
  await screen.findByText('暂无问题。')
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  fireEvent.change(screen.getByLabelText('问题所属项目'),{target:{value:'p1'}})
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'接口'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'请求失败'}})
  fireEvent.change(screen.getByLabelText('日志文件'),{target:{files:[new File(['x'],'app.log')]}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  expect(await screen.findByText('日志文件不能超过 10 MB。')).toBeTruthy()
})

it('explains an analysis conflict', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',description:'问题',log_filename:'app.log'}],has_more:false}))).mockResolvedValueOnce(new Response('', {status:409})))
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：问题'}))
  fireEvent.click(await screen.findByRole('button',{name:'分析问题'}))
  expect(await screen.findByText('分析已在排队或运行中，请刷新列表。')).toBeTruthy()
})

it('opens a dialog and submits an issue without a log', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'existing',description:'现有问题',analysis:{state:'running'}}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'new'}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'new',description:'连接失败',module:'通信',analysis:null}],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<GuestIssues projects={[{id:'p1',name:'项目一'}]} />)
  expect(await screen.findByText('现有问题')).toBeTruthy()
  expect(screen.getByText('分析中')).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  expect(screen.getByRole('dialog',{name:'登记问题'})).toBeTruthy()
  fireEvent.change(screen.getByLabelText('问题所属项目'),{target:{value:'p1'}})
  fireEvent.change(screen.getByLabelText('功能模块'),{target:{value:'通信'}})
  fireEvent.change(screen.getByLabelText('问题现象'),{target:{value:'连接失败'}})
  fireEvent.click(screen.getByRole('button',{name:'提交问题'}))
  expect(await screen.findByText('问题已提交。')).toBeTruthy()
  expect(screen.queryByRole('dialog')).toBeNull()
  expect((fetcher.mock.calls[1][1].body as FormData).has('log')).toBe(false)
  expect(await screen.findByText('连接失败')).toBeTruthy()
})

it('suggests the selected project modules when entering an issue', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify(['公共知识','通信'])))
  vi.stubGlobal('fetch', fetcher)
  render(<GuestIssues projects={[{id:'p1',name:'项目一'}]} />)
  await screen.findByText('暂无问题。')
  fireEvent.click(screen.getByRole('button',{name:'登记问题'}))
  fireEvent.change(screen.getByLabelText('问题所属项目'),{target:{value:'p1'}})
  fireEvent.focus(screen.getByLabelText('功能模块'))
  await waitFor(() => expect(document.querySelector('#issue-modules option[value="通信"]')).not.toBeNull())
  expect(fetcher.mock.calls[1][0]).toBe('/api/guest/projects/p1/modules')
})

it('closes the registration dialog with Escape and restores focus', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[],has_more:false}))))
  render(<GuestIssues projects={[{id:'p1',name:'项目一'}]} />)
  await screen.findByText('暂无问题。')
  const open = screen.getByRole('button',{name:'登记问题'})
  fireEvent.click(open)
  const dialog = screen.getByRole('dialog',{name:'登记问题'})
  expect(document.activeElement).toBe(dialog)
  fireEvent.keyDown(dialog,{key:'Escape'})
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(document.activeElement).toBe(open)
})

it('explains analysis failures without exposing internal reason codes', async () => {
  const reasons = ['model_not_configured', 'code_root_unavailable', 'skill_root_unavailable', 'log_integrity_failed', 'context_limit', 'timeout', 'resource_unavailable', 'unexpected_code']
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({items:reasons.map((reason, index) => ({id:String(index),description:`问题 ${index}`,analysis:{state:'failed',reason}})),has_more:false}))))
  render(<GuestIssues projects={[]} />)
  const messages = ['分析模型未配置，请联系负责人配置模型。', '项目代码目录不可用，请联系负责人检查配置。', '技能目录不可用，请联系负责人检查配置。', '日志校验失败，请重新提交问题和日志。', '分析内容超过模型上下文限制，请缩小日志范围后重试。', '分析超时，请稍后重试。', '分析所需资源不可用，请联系负责人检查。', '分析失败，请联系负责人检查后重试。']
  for (const [index, message] of messages.entries()) {
    fireEvent.click(await screen.findByRole('button',{name:`查看问题：问题 ${index}`}))
    expect(screen.getByText(`失败原因：${message}`)).toBeTruthy()
  }
  expect(screen.queryByText(/unexpected_code/)).toBeNull()
})

it('shows paginated analysis usage and unknown historical usage', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'i1',description:'问题',analysis:{id:'a2',state:'completed'}}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'a2',state:'completed',created_at:100,usage:{input:10,output:5,cache_read:2,cache_write:0,total:17}},{id:'a1',state:'failed',created_at:90,usage:null}],has_more:true})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'a0',state:'completed',created_at:80,usage:null}],has_more:false}))))
  render(<GuestIssues projects={[]} />)
  fireEvent.click(await screen.findByRole('button',{name:'查看问题：问题'}))
  fireEvent.click(await screen.findByRole('button',{name:'查看分析记录'}))
  expect(await screen.findByText(/总计 17/)).toBeTruthy()
  expect(screen.getByText('Token 用量：未知')).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'分析记录下一页'}))
  expect(await screen.findByText('第 2 页分析记录')).toBeTruthy()
})
