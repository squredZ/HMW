// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import CodeRepositoryManager from './CodeRepositoryManager'

afterEach(()=>{cleanup();vi.unstubAllGlobals()})

it('edits and removes a versioned repository after confirmation', async ()=>{
  const repo={id:'r1',name:'工程',path:'/code',enabled:true,version:2}
  const fetcher=vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({items:[repo],has_more:false})))
    .mockResolvedValueOnce(new Response('',{status:409}))
    .mockResolvedValueOnce(new Response(null,{status:204}))
    .mockResolvedValueOnce(new Response(JSON.stringify({items:[],has_more:false})))
  vi.stubGlobal('fetch',fetcher)
  render(<CodeRepositoryManager csrf="token" projects={[{id:'p',name:'项目',role:'owner'}]} />)
  fireEvent.click(screen.getByRole('button',{name:'项目'}))
  fireEvent.click(await screen.findByRole('button',{name:'编辑 工程'}))
  fireEvent.change(screen.getByLabelText('代码库名称'),{target:{value:'新名称'}})
  fireEvent.click(screen.getByRole('button',{name:'保存代码库'}))
  expect(await screen.findByText('代码库已被修改，请刷新后重试。')).toBeTruthy()
  expect((screen.getByLabelText('代码库名称') as HTMLInputElement).value).toBe('新名称')
  expect(JSON.parse(fetcher.mock.calls[1][1].body).expected_version).toBe(2)
  fireEvent.click(screen.getByRole('button',{name:'移除 工程'}))
  expect(screen.getByRole('dialog',{name:'移除代码库'})).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'确认移除'}))
  await waitFor(()=>expect(fetcher.mock.calls[2][0]).toContain('expected_version=2'))
  expect(await screen.findByText('代码库已移除。')).toBeTruthy()
})
