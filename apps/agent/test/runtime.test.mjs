import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fauxProvider, fauxAssistantMessage, fauxToolCall } from '@earendil-works/pi-ai/providers/faux'
import { createModels } from '@earendil-works/pi-ai'
import { runAgent } from '../runtime.mjs'

test('shared runtime exposes only configured tools to the model', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  faux.setResponses([fauxAssistantMessage(' {"answer":"完成","citations":[]} ')])
  let available
  const result = await runAgent({question:'测试'}, faux.getModel(), (model, context, options) => {
    available = JSON.stringify(context)
    return models.streamSimple(model, context, options)
  }, () => 'key', async () => ({}), {
    systemPrompt:'测试', toolNames:['list_knowledge'],
  })
  assert.match(available, /list_knowledge/)
  assert.doesNotMatch(available, /read_resource|run_command|read_knowledge/)
  assert.equal(result.answer, '完成')
})

test('shared runtime rejects an unknown tool configuration before calling the model', async () => {
  const faux = fauxProvider()
  let called = false
  await assert.rejects(runAgent({question:'测试'}, faux.getModel(), () => { called = true },
    () => 'key', async () => ({}), {systemPrompt:'测试', toolNames:['shell']}), /invalid_tool/)
  assert.equal(called, false)
})

test('shared runtime runs configured tools through the host callback', async () => {
  const faux = fauxProvider(), models = createModels(); models.setProvider(faux.provider)
  faux.setResponses([
    fauxAssistantMessage([fauxToolCall('read_resource', {kind:'code',path:'demo.txt',offset:0})], {stopReason:'toolUse'}),
    fauxAssistantMessage('{"answer":"报告","citations":[]}'),
  ])
  const calls = []
  await runAgent({question:'检查'}, faux.getModel(), models.streamSimple.bind(models), () => 'key',
    async (name, args) => { calls.push([name, args]); return {text:'示例'} },
    {systemPrompt:'测试', toolNames:['read_resource']})
  assert.deepEqual(calls, [['read_resource', {kind:'code',path:'demo.txt',offset:0}]])
})
