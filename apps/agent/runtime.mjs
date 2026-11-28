// One Pi runtime; callers supply only an approved set of host-mediated tools.
import { Agent } from '@earendil-works/pi-agent-core'
import { budgetedStream, classifyModelFailure } from './model-config.mjs'

const resourceProperties = {kind:{type:'string',enum:['code','log','knowledge','skill','input']},path:{type:'string'},offset:{type:'integer',minimum:0}}
const schemas = {
  list_knowledge: {label:'查看知识目录', description:'按页列出当前项目的已发布知识。使用 next_offset 查看后续目录。',
    properties:{offset:{type:'integer',minimum:0}}, required:['offset']},
  read_knowledge: {label:'阅读知识', description:'按 ID 和字符偏移阅读知识，每次成功读取产生引用编号。',
    properties:{id:{type:'string'},offset:{type:'integer',minimum:0}}, required:['id','offset']},
  list_resources: {label:'查看资源目录', description:'只读查看项目资源目录，按 next_offset 分页。',
    properties:resourceProperties, required:['kind','path','offset']},
  read_resource: {label:'阅读资源', description:'只读访问项目资源。日志和任务文件归档使用 文件名!/路径，知识路径是知识 ID。',
    properties:resourceProperties, required:['kind','path','offset']},
  run_command: {label:'运行只读命令', description:'运行允许的只读命令；不支持 shell 语法。',
    properties:{command:{type:'string'},args:{type:'array',items:{type:'string'}}}, required:['command','args']},
}

export async function runAgent(input, model, streamFn, getApiKey, callTool, options) {
  const {systemPrompt, toolNames, onUsage, jsonMode = false, allowMissingCitations = false} = options
  if (!Array.isArray(toolNames) || new Set(toolNames).size !== toolNames.length ||
      toolNames.some(name => !Object.hasOwn(schemas, name))) throw new Error('invalid_tool')
  let calls = 0
  let contextExceeded = false
  const tools = toolNames.map(name => {
    const {label, description, properties, required} = schemas[name]
    return {name, label, description, executionMode:'sequential',
      parameters:{type:'object', properties, required, additionalProperties:false},
      execute:async (_id, args) => {
        if (++calls > 30) throw new Error('tool_limit')
        const result = await callTool(name, args)
        return {content:[{type:'text', text:JSON.stringify(result)}], details:{}}
      }}
  })
  const requestStream = jsonMode ? (selected, context, requestOptions) =>
    streamFn(selected, context, {...requestOptions, onPayload: body => ({...body, response_format:{type:'json_object'}})}) : streamFn
  const agent = new Agent({initialState:{model, thinkingLevel:input.settings?.reasoning_effort ?? 'off', tools, systemPrompt},
    getApiKey, streamFn:budgetedStream(requestStream, input.settings, () => { contextExceeded = true })})
  let usage = null
  let partial = false
  if (onUsage) agent.subscribe(event => {
    if (event.type !== 'message_end' || event.message.role !== 'assistant') return
    const value = event.message.usage
    const keys = ['input', 'output', 'cacheRead', 'cacheWrite', 'totalTokens']
    if (!value || !keys.every(key => Number.isSafeInteger(value[key]) && value[key] >= 0) || value.totalTokens === 0) {
      partial = true
      if (usage) onUsage({...usage, partial:true})
      return
    }
    const current = {input:value.input, output:value.output, cache_read:value.cacheRead, cache_write:value.cacheWrite, total:value.totalTokens}
    usage = usage ? Object.fromEntries(Object.keys(current).map(key => [key, usage[key] + current[key]])) : current
    onUsage({...usage, partial:true})
  })
  await agent.prompt(JSON.stringify({question:input.question, history:input.history ?? []}))
  if (contextExceeded) throw new Error('context_limit')
  const message = agent.state.messages.at(-1)
  if (message?.stopReason === 'length') throw new Error('output_limit')
  if (message?.role !== 'assistant' || message.stopReason !== 'stop') throw new Error(classifyModelFailure(message))
  const output = message.content.filter(item => item.type === 'text').map(item => item.text).join('')
  if (output.length > (input.settings?.max_answer_chars ?? 4000) * 6 + 2048) throw new Error('output_limit')
  try {
    const result = JSON.parse(output)
    if (allowMissingCitations && result && typeof result === 'object' && !Array.isArray(result) &&
        typeof result.answer === 'string' && result.citations === undefined && !/\[\d+\]/.test(result.answer)) result.citations = []
    if (usage) onUsage({...usage, partial})
    return result
  } catch { throw new Error('invalid_response') }
}
