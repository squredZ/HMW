// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import TaskKnowledgePicker from './TaskKnowledgePicker'

afterEach(()=>{cleanup();vi.unstubAllGlobals()})

it('bounds the visible module list and filters it by name', async ()=>{
  const modules = Array.from({length:60},(_,index)=>`模块${index.toString().padStart(2,'0')}`)
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify(modules))))
  render(<TaskKnowledgePicker project="p" selected={[]} onChange={()=>{}} disabled={false} />)
  fireEvent.click(screen.getByRole('button',{name:'加载知识模块'}))
  await screen.findByText('仅显示前 50 个匹配项，请输入名称筛选。')
  expect(screen.getAllByRole('checkbox')).toHaveLength(50)
  fireEvent.change(screen.getByLabelText('筛选知识模块'),{target:{value:'模块59'}})
  expect(screen.getAllByRole('checkbox')).toHaveLength(1)
  expect(screen.getByLabelText('选择知识模块 模块59')).toBeTruthy()
})

it('aborts module loading when the selected project changes', ()=>{
  let signal:AbortSignal | undefined
  vi.stubGlobal('fetch',vi.fn().mockImplementation((_url, options)=>{signal=options.signal; return new Promise(()=>{})}))
  const {rerender} = render(<TaskKnowledgePicker project="first" selected={[]} onChange={()=>{}} disabled={false} />)
  fireEvent.click(screen.getByRole('button',{name:'加载知识模块'}))
  rerender(<TaskKnowledgePicker project="second" selected={[]} onChange={()=>{}} disabled={false} />)
  expect(signal?.aborted).toBe(true)
  expect((screen.getByRole('button',{name:'加载知识模块'}) as HTMLButtonElement).disabled).toBe(false)
})
