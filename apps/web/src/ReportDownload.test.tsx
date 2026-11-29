// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import ReportView from './ReportView'

afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals()})

it('downloads the original Markdown and releases the object URL when unmounted', async ()=>{
  const create = vi.fn().mockReturnValue('blob:report')
  const revoke = vi.fn()
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {createObjectURL:create, revokeObjectURL:revoke}))
  const clicked = vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(function(this:HTMLAnchorElement) {
    expect(this.getAttribute('href')).toBe('blob:report')
    expect(this.download).toBe('report.md')
  })
  const {unmount} = render(<ReportView content={'# 报告\n内容'} />)
  fireEvent.click(screen.getByRole('button',{name:'下载 Markdown'}))
  expect(clicked).toHaveBeenCalledOnce()
  const blob = create.mock.calls[0][0] as Blob
  expect(blob.type).toBe('text/markdown;charset=utf-8')
  const text = await new Promise<string>((resolve,reject)=>{
    const reader = new FileReader()
    reader.onload = ()=>resolve(String(reader.result))
    reader.onerror = ()=>reject(reader.error)
    reader.readAsText(blob)
  })
  expect(text).toBe('# 报告\n内容')
  unmount()
  expect(revoke).toHaveBeenCalledWith('blob:report')
})

it('replaces the download after report content changes', ()=>{
  const create = vi.fn().mockReturnValueOnce('blob:first').mockReturnValueOnce('blob:second')
  const revoke = vi.fn()
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {createObjectURL:create, revokeObjectURL:revoke}))
  vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{})
  const {rerender, unmount} = render(<ReportView content="原报告" />)
  fireEvent.click(screen.getByRole('button',{name:'下载 Markdown'}))
  fireEvent.click(screen.getByRole('button',{name:'下载 Markdown'}))
  expect(create).toHaveBeenCalledTimes(1)
  rerender(<ReportView content="新报告" />)
  expect(revoke).toHaveBeenCalledWith('blob:first')
  fireEvent.click(screen.getByRole('button',{name:'下载 Markdown'}))
  expect(create).toHaveBeenCalledTimes(2)
  unmount()
  expect(revoke).toHaveBeenCalledWith('blob:second')
})

it('shows an actionable error if the browser cannot prepare the file', ()=>{
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {createObjectURL:()=>{throw new Error('unavailable')}, revokeObjectURL:vi.fn()}))
  render(<ReportView content="报告" />)
  fireEvent.click(screen.getByRole('button',{name:'下载 Markdown'}))
  expect(screen.getByRole('status').textContent).toBe('报告下载失败，请稍后重试。')
})
