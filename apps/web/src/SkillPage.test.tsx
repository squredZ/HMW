// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import SkillPage from './SkillPage'

afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.restoreAllMocks()})

it('registers a skill under the selected project and module', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(['公共知识'])))
    .mockResolvedValueOnce(new Response(JSON.stringify({id:'s1'}),{status:201}))
  vi.stubGlobal('fetch', fetcher)
  render(<SkillPage csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'}]} />)
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  await screen.findByRole('button',{name:'公共知识'})
  expect((screen.getByLabelText('Skill 特性模块') as HTMLInputElement).value).toBe('公共知识')
  fireEvent.change(screen.getByLabelText('Skill 特性模块'),{target:{value:'通信'}})
  fireEvent.change(screen.getByLabelText('Skill 名称'),{target:{value:'链路排查'}})
  fireEvent.change(screen.getByLabelText('Skill 内容'),{target:{value:'检查链路状态'}})
  fireEvent.click(screen.getByRole('button',{name:'保存 Skill'}))
  await screen.findByText('Skill 已保存')
  expect(fetcher.mock.calls[1][0]).toBe('/api/projects/p1/skills')
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({module:'通信',name:'链路排查',content:'检查链路状态'})
})

it('resets the selected module and draft when switching projects', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(['公共知识']))))
  render(<SkillPage csrf="token" projects={[{id:'p1',name:'项目一',role:'owner'},{id:'p2',name:'项目二',role:'owner'}]} />)
  fireEvent.click(screen.getByRole('button',{name:'项目一'}))
  await screen.findByRole('button',{name:'公共知识'})
  fireEvent.change(screen.getByLabelText('Skill 特性模块'),{target:{value:'通信'}})
  fireEvent.change(screen.getByLabelText('Skill 内容'),{target:{value:'旧项目内容'}})
  fireEvent.click(screen.getByRole('button',{name:'项目二'}))
  expect((screen.getByLabelText('Skill 特性模块') as HTMLInputElement).value).toBe('公共知识')
  expect((screen.getByLabelText('Skill 内容') as HTMLTextAreaElement).value).toBe('')
})
