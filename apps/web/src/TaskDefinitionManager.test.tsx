// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import TaskDefinitionManager from './TaskDefinitionManager'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

it('creates a task definition with text and file inputs and selected tools', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'task',version:1}), {status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'), {target:{value:'p'}})
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(1))
  fireEvent.click(screen.getByRole('button',{name:'新建任务类型'}))
  fireEvent.change(screen.getByLabelText('任务名称'), {target:{value:'代码检视'}})
  fireEvent.change(screen.getByLabelText('任务提示词'), {target:{value:'检查变更'}})
  fireEvent.click(screen.getByRole('button',{name:'添加输入'}))
  fireEvent.change(screen.getByLabelText('输入标识 1'), {target:{value:'description'}})
  fireEvent.change(screen.getByLabelText('输入名称 1'), {target:{value:'变更说明'}})
  fireEvent.click(screen.getByRole('button',{name:'添加输入'}))
  fireEvent.change(screen.getByLabelText('输入标识 2'), {target:{value:'attachment'}})
  fireEvent.change(screen.getByLabelText('输入名称 2'), {target:{value:'附件'}})
  fireEvent.change(screen.getByLabelText('输入类型 2'), {target:{value:'file'}})
  fireEvent.click(screen.getByLabelText('阅读资源'))
  fireEvent.click(screen.getByRole('button',{name:'保存任务类型'}))
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(3))
  const [url, options] = fetcher.mock.calls[1]
  expect(url).toBe('/api/projects/p/task-definitions')
  expect(options.headers['X-CSRF-Token']).toBe('csrf')
  expect(JSON.parse(options.body)).toMatchObject({name:'代码检视',prompt:'检查变更',tools:['read_resource'],inputs:[
    {key:'description',label:'变更说明',kind:'text',required:true},
    {key:'attachment',label:'附件',kind:'file',required:true},
  ]})
})

it('saves skill selections from the project list', async () => {
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'s1',name:'排查步骤',module:'通信'}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'task',version:1}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'),{target:{value:'p'}})
  fireEvent.click(screen.getByRole('button',{name:'新建任务类型'}))
  fireEvent.change(screen.getByLabelText('任务名称'),{target:{value:'分析'}})
  fireEvent.change(screen.getByLabelText('任务提示词'),{target:{value:'检查'}})
  fireEvent.click(screen.getByRole('button',{name:'加载可选 Skill'}))
  fireEvent.click(await screen.findByLabelText('排查步骤 · 通信'))
  fireEvent.click(screen.getByRole('button',{name:'保存任务类型'}))
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(4))
  expect(JSON.parse(fetcher.mock.calls[2][1].body).skill_ids).toEqual(['s1'])
})

it('selects known knowledge modules while retaining a manually entered module', async () => {
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify(['公共知识','订单结算'])))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'task',version:1}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'),{target:{value:'p'}})
  fireEvent.click(screen.getByRole('button',{name:'新建任务类型'}))
  fireEvent.change(screen.getByLabelText('任务名称'),{target:{value:'分析'}})
  fireEvent.change(screen.getByLabelText('任务提示词'),{target:{value:'检查'}})
  fireEvent.change(screen.getByLabelText('知识模块（每行一个）'),{target:{value:'手工模块'}})
  fireEvent.click(screen.getByRole('button',{name:'加载知识模块'}))
  fireEvent.click(await screen.findByLabelText('选择知识模块 订单结算'))
  fireEvent.click(screen.getByRole('button',{name:'保存任务类型'}))
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(4))
  expect(JSON.parse(fetcher.mock.calls[2][1].body).knowledge_modules).toEqual(['手工模块','订单结算'])
})

it('explains why a task type is unavailable to visitors', async () => {
  const item = {id:'t',version:1,name:'检视',prompt:'检查',enabled:true,inputs:[],tools:[],knowledge_modules:[],skill_ids:[],code_repository_ids:[]}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[item],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({available:false,reason:'skill_unavailable'})))
  vi.stubGlobal('fetch',fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'),{target:{value:'p'}})
  fireEvent.click(await screen.findByRole('button',{name:'检查可用性 检视'}))
  expect(await screen.findByText('任务需要的 Skill 不可用或不属于当前项目。')).toBeTruthy()
  expect(fetcher.mock.calls[1][0]).toBe('/api/projects/p/task-definitions/t/availability')
})

it('saves selected project repositories without manual identifiers', async () => {
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[{id:'r1',name:'工程',enabled:true}],has_more:false})))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'task',version:1}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'),{target:{value:'p'}})
  fireEvent.click(screen.getByRole('button',{name:'新建任务类型'}))
  fireEvent.change(screen.getByLabelText('任务名称'),{target:{value:'检视'}})
  fireEvent.change(screen.getByLabelText('任务提示词'),{target:{value:'检查代码'}})
  fireEvent.click(screen.getByRole('button',{name:'加载可选代码库'}))
  fireEvent.click(await screen.findByLabelText('工程'))
  fireEvent.click(screen.getByRole('button',{name:'保存任务类型'}))
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(4))
  expect(JSON.parse(fetcher.mock.calls[2][1].body).code_repository_ids).toEqual(['r1'])
})

it('sends version on update and reports a conflict without discarding the draft', async () => {
  const item = {id:'t',version:3,name:'检视',prompt:'检查',enabled:false,inputs:[],tools:[],knowledge_modules:[],skill_ids:[],code_repository_ids:[]}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[item],has_more:false})))
    .mockResolvedValueOnce(new Response('', {status:409}))
  vi.stubGlobal('fetch', fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'), {target:{value:'p'}})
  fireEvent.click(await screen.findByRole('button',{name:'编辑 检视'}))
  fireEvent.change(screen.getByLabelText('任务名称'), {target:{value:'新名称'}})
  fireEvent.click(screen.getByRole('button',{name:'保存任务类型'}))
  expect(await screen.findByText(/配置已被修改/)).toBeTruthy()
  expect((screen.getByLabelText('任务名称') as HTMLInputElement).value).toBe('新名称')
  expect(JSON.parse(fetcher.mock.calls[1][1].body).expected_version).toBe(3)
})

it('deletes a selected version after confirmation and reloads the list', async () => {
  const item = {id:'t',version:2,name:'检视',prompt:'检查',enabled:false,inputs:[],tools:[],knowledge_modules:[],skill_ids:[],code_repository_ids:[]}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[item],has_more:false})))
    .mockResolvedValueOnce(new Response(null, {status:204}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'), {target:{value:'p'}})
  fireEvent.click(await screen.findByRole('button',{name:'删除 检视'}))
  expect(screen.getByRole('dialog', {name:'删除任务类型'})).toBeTruthy()
  expect(fetcher).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button',{name:'确认删除'}))
  await screen.findByText('任务类型已删除。')
  expect(fetcher.mock.calls[1][0]).toContain('/task-definitions/t?expected_version=2')
  expect(fetcher.mock.calls[1][1].method).toBe('DELETE')
})

it('cancels deletion without sending a request', async () => {
  const item = {id:'t',version:2,name:'检视',prompt:'检查',enabled:false,inputs:[],tools:[],knowledge_modules:[],skill_ids:[],code_repository_ids:[]}
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[item],has_more:false})))
  vi.stubGlobal('fetch', fetcher)
  render(<TaskDefinitionManager csrf="csrf" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.change(screen.getByLabelText('编排项目'), {target:{value:'p'}})
  fireEvent.click(await screen.findByRole('button',{name:'删除 检视'}))
  fireEvent.keyDown(screen.getByRole('dialog',{name:'删除任务类型'}), {key:'Escape'})
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(fetcher).toHaveBeenCalledTimes(1)
})
