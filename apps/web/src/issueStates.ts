export const issueStateLabels: Record<string, string> = {
  new:'待处理', needs_info:'待补充信息', triaged:'已分诊', in_progress:'处理中', resolved:'已解决', closed:'已关闭',
}

const analysisReasons: Record<string,string> = {
  model_not_configured:'分析模型未配置，请联系负责人配置模型。',
  code_root_unavailable:'项目代码目录不可用，请联系负责人检查配置。',
  code_repository_unavailable:'项目代码库不可用，请联系负责人检查配置。',
  code_repository_changed:'分析期间代码库配置已变更，请重新发起分析。',
  skill_root_unavailable:'技能目录不可用，请联系负责人检查配置。',
  skill_limit:'匹配的 Skill 过多或内容过长，请联系负责人调整。',
  skill_changed:'分析期间 Skill 已变更，请重新发起分析。',
  tool_policy_changed:'分析期间工具配置已变更，请重新发起分析。',
  log_integrity_failed:'日志校验失败，请重新提交问题和日志。',
  context_limit:'分析内容超过模型上下文限制，请缩小日志范围后重试。',
  timeout:'分析超时，请稍后重试。',
  resource_unavailable:'分析所需资源不可用，请联系负责人检查。',
}

export function analysisFailureMessage(reason?:string | null):string {
  return (reason && analysisReasons[reason]) || '分析失败，请联系负责人检查后重试。'
}

export const issueActions: Record<string, {state:string; label:string}[]> = {
  new:[{state:'needs_info',label:'需要补充信息'}, {state:'triaged',label:'标记已分诊'}],
  needs_info:[{state:'triaged',label:'标记已分诊'}],
  triaged:[{state:'needs_info',label:'需要补充信息'}, {state:'in_progress',label:'开始处理'}],
  in_progress:[{state:'needs_info',label:'需要补充信息'}, {state:'resolved',label:'标记已解决'}],
  resolved:[{state:'in_progress',label:'重新打开'}, {state:'closed',label:'关闭问题'}],
  closed:[],
}
