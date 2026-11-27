// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import AnalysisReplay from './AnalysisReplay'

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('loads and displays the recorded analysis steps on demand', async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[
    {id:1,type:'started',created_at:1,details:{}},
    {id:2,type:'tool',created_at:2,details:{tool:'read_resource',resource_type:'code',result:'completed',duration_ms:12}},
    {id:3,type:'completed',created_at:3,details:{}},
  ],has_more:false})))
  vi.stubGlobal('fetch', fetchMock)
  render(<AnalysisReplay issueId="issue" analysisId="analysis" active={false} />)
  expect(fetchMock).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', {name:'查看运行过程'}))
  expect(await screen.findByText(/阅读资源/)).toBeTruthy()
  expect(screen.getByText('分析完成')).toBeTruthy()
  expect(fetchMock.mock.calls[0][0]).toContain('/issues/issue/analyses/analysis/events')
})
