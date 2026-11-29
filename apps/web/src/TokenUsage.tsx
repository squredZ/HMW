export type Usage = {input:number; output:number; cache_read:number; cache_write:number; total:number; partial:boolean}

export default function TokenUsage({usage}:{usage:Usage | null | undefined}) {
  if (!usage) return <span>Token 用量：未知</span>
  return <span>Token 用量：{usage.partial ? '至少 ' : ''}{usage.total}（输入 {usage.input}，输出 {usage.output}，缓存读取 {usage.cache_read}，缓存写入 {usage.cache_write}）</span>
}
