// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import TaskSkillPicker from './TaskSkillPicker'

afterEach(()=>{cleanup();vi.unstubAllGlobals()})

it('selects project skills by name instead of requiring identifiers', async ()=>{
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[{id:'s1',name:'链路排查',module:'通信'}],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  function Example() {
    const [ids,setIds]=useState<string[]>([])
    return <><TaskSkillPicker project="p1" selected={ids} onChange={setIds} disabled={false} /><p>选择结果：{ids.join(',')}</p></>
  }
  render(<Example />)
  fireEvent.click(screen.getByRole('button',{name:'加载可选 Skill'}))
  fireEvent.click(await screen.findByLabelText('链路排查 · 通信'))
  expect(screen.getByText('选择结果：s1')).toBeTruthy()
  expect(fetcher.mock.calls[0][0]).toBe('/api/projects/p1/skills?limit=50&offset=0')
  fireEvent.click(screen.getByRole('button',{name:'清空已选 Skill'}))
  expect(screen.getByText('选择结果：')).toBeTruthy()
})
