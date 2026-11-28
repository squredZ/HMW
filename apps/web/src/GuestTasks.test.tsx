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
  expect(await screen.findByText('# 结果')).toBeTruthy()
})

it('explains when the project tool policy changes', async ()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'run',project_id:'p',name:'检视',state:'failed',report:null,reason:'tool_policy_changed',created_at:1}],has_more:false}))))
  render(<GuestTasks projects={[{id:'p',name:'项目'}]} />)
  expect(await screen.findByText('工具配置已变化，请重新提交任务。')).toBeTruthy()
})
