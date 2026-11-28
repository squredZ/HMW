// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import ToolManager from './ToolManager'

afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks()})
const available = [{name:'read_knowledge',label:'阅读知识'}, {name:'list_knowledge',label:'查看知识目录'}]

it('registers a built-in capability for the selected project', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({configured:false,items:[],available})))
    .mockResolvedValueOnce(new Response(JSON.stringify({name:'read_knowledge',version:1}),{status:201}))
    .mockResolvedValueOnce(new Response(JSON.stringify({configured:true,items:[{name:'read_knowledge',label:'阅读知识',description:'',enabled:true,version:1}],available})))
  vi.stubGlobal('fetch',fetcher)
  render(<ToolManager csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'}]} />)
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  fireEvent.click(await screen.findByRole('button',{name:'添加 阅读知识'}))
  fireEvent.click(screen.getByRole('button',{name:'保存工具'}))
  expect(await screen.findByText('工具已保存。')).toBeTruthy()
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({name:'read_knowledge',label:'阅读知识',description:'',enabled:true})
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(3))
})

it('keeps the edit draft when another request changes the tool', async () => {
  const item = {name:'read_knowledge',label:'阅读知识',description:'说明',enabled:true,version:2}
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({configured:true,items:[item],available})))
    .mockResolvedValueOnce(new Response('',{status:409}))
  vi.stubGlobal('fetch',fetcher)
  render(<ToolManager csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'}]} />)
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  fireEvent.click(await screen.findByRole('button',{name:'编辑 阅读知识'}))
  fireEvent.change(screen.getByLabelText('工具名称'),{target:{value:'新名称'}})
  fireEvent.click(screen.getByRole('button',{name:'保存工具'}))
  expect(await screen.findByText('工具已被修改，请刷新后重试。')).toBeTruthy()
  expect((screen.getByLabelText('工具名称') as HTMLInputElement).value).toBe('新名称')
  expect(JSON.parse(fetcher.mock.calls[1][1].body).expected_version).toBe(2)
})

it('requires confirmation to remove a tool', async () => {
  const item = {name:'read_knowledge',label:'阅读知识',description:'',enabled:true,version:1}
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({configured:true,items:[item],available})))
    .mockResolvedValueOnce(new Response(null,{status:204}))
    .mockResolvedValueOnce(new Response(JSON.stringify({configured:true,items:[],available})))
  vi.stubGlobal('fetch',fetcher)
  render(<ToolManager csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'}]} />)
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  fireEvent.click(await screen.findByRole('button',{name:'移除 阅读知识'}))
  expect(screen.getByRole('dialog',{name:'移除工具'})).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'确认移除'}))
  expect(await screen.findByText('工具已移除。')).toBeTruthy()
  expect(fetcher.mock.calls[1][0]).toContain('/tools/read_knowledge?expected_version=1')
})
