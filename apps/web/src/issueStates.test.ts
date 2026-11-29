import { expect, it } from 'vitest'
import { analysisFailureMessage } from './issueStates'

it('explains code repository access and configuration changes', ()=>{
  expect(analysisFailureMessage('code_repository_unavailable')).toBe('项目代码库不可用，请联系负责人检查配置。')
  expect(analysisFailureMessage('code_repository_changed')).toBe('分析期间代码库配置已变更，请重新发起分析。')
})
