import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fauxProvider, fauxAssistantMessage, fauxToolCall } from '@earendil-works/pi-ai/providers/faux'
import { createModels } from '@earendil-works/pi-ai'
import { runAnalysisAgent } from '../analysis.mjs'

test('analysis agent invokes host read tools', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  faux.setResponses([
    fauxAssistantMessage([fauxToolCall('list_resources',{kind:'code',path:'',offset:0})], {stopReason:'toolUse'}),
    fauxAssistantMessage([fauxToolCall('read_resource',{kind:'code',path:'a.txt',offset:0})], {stopReason:'toolUse'}),
    fauxAssistantMessage('{"answer":"ok","citations":[]}'),
  ])
  const calls=[]
  const result=await runAnalysisAgent({question:'分析'}, faux.getModel(), models.streamSimple.bind(models), ()=> 'key', async (name,args)=>{calls.push([name,args]); return {text:'ok'}})
  assert.deepEqual(calls.map(call=>call[0]),['list_resources','read_resource'])
  assert.equal(result.answer,'ok')
})

test('analysis agent exposes task file resources to the model', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  faux.setResponses([fauxAssistantMessage([fauxToolCall('list_resources',{kind:'input',path:'',offset:0})], {stopReason:'toolUse'}),
    fauxAssistantMessage('{"answer":"ok","citations":[]}')])
  let context, calls = []
  await runAnalysisAgent({question:'分析文件'}, faux.getModel(), (model, value, options) => {
    context = JSON.stringify(value)
    return models.streamSimple(model, value, options)
  }, () => 'key', async (name,args) => {calls.push([name,args]); return {entries:[]}})
  assert.match(context, /"input"/)
  assert.equal(calls[0][1].kind, 'input')
})

test('analysis runtime exposes only tools selected for a task', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  faux.setResponses([fauxAssistantMessage('{"answer":"ok","citations":[]}')])
  let context
  await runAnalysisAgent({question:'检查', tool_names:['read_knowledge']}, faux.getModel(), (model, value, options) => {
    context = JSON.stringify(value)
    return models.streamSimple(model, value, options)
  }, () => 'key', async () => ({}))
  assert.match(context, /read_knowledge/)
  assert.doesNotMatch(context, /read_resource|run_command/)
})

test('requests JSON output and accepts an uncited analysis report', async () => {
  const faux = fauxProvider()
  const models = createModels()
  models.setProvider(faux.provider)
  faux.setResponses([fauxAssistantMessage('{"answer":"日志显示连接失败。"}')])
  const result = await runAnalysisAgent({question:'分析'}, faux.getModel(), (model, context, options) => {
    assert.deepEqual(options.onPayload({model:'test'}).response_format, {type:'json_object'})
    return models.streamSimple(model, context, options)
  }, () => 'key', async () => ({}))
  assert.equal(result.answer, '日志显示连接失败。')
  assert.deepEqual(result.citations, [])
})

test('reports cumulative token usage across model calls', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  faux.setResponses([
    fauxAssistantMessage([fauxToolCall('list_resources',{kind:'code',path:'',offset:0})], {stopReason:'toolUse'}),
    fauxAssistantMessage('{"answer":"ok","citations":[]}'),
  ])
  const snapshots = []
  await runAnalysisAgent({question:'分析'}, faux.getModel(), models.streamSimple.bind(models), () => 'key', async () => ({}), usage => snapshots.push(usage))
  assert.equal(snapshots.length, 3)
  assert.ok(snapshots[1].total > snapshots[0].total)
  assert.equal(snapshots[1].partial, true)
  assert.equal(snapshots[2].partial, false)
})

test('does not report default zero usage from provider errors', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  const snapshots = []
  const {createAssistantMessageEventStream} = await import('@earendil-works/pi-ai')
  const stream = () => {
    const output = createAssistantMessageEventStream()
    const message = {...fauxAssistantMessage('', {stopReason:'error'}), usage:{input:0,output:0,cacheRead:0,cacheWrite:0,totalTokens:0,cost:{input:0,output:0,cacheRead:0,cacheWrite:0,total:0}}}
    queueMicrotask(() => { output.push({type:'error',reason:'error',error:message}); output.end(message) })
    return output
  }
  await assert.rejects(runAnalysisAgent({question:'分析'}, faux.getModel(), stream, () => 'key', async () => ({}), usage => snapshots.push(usage)))
  assert.deepEqual(snapshots, [])
})
