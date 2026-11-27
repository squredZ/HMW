import { useEffect, useState } from 'react'
import SkillManager from './SkillManager'

type Project = {id:string; name:string; role:string}

export default function SkillPage({csrf, projects}:{csrf:string; projects:Project[]}) {
  const [project,setProject] = useState('')
  const [module,setModule] = useState('公共知识')
  const [modules,setModules] = useState<string[]>([])
  const [message,setMessage] = useState('')
  const [loading,setLoading] = useState(false)

  useEffect(()=>{
    if (!project) return
    const controller = new AbortController()
    setLoading(true);setModules([]);setMessage('')
    void fetch(`/api/projects/${encodeURIComponent(project)}/modules`, {credentials:'same-origin',signal:controller.signal})
      .then(response=>{if(!response.ok) throw new Error();return response.json()})
      .then((value:string[])=>{if(!controller.signal.aborted) setModules(value)})
      .catch(()=>{if(!controller.signal.aborted) setMessage('模块建议加载失败，仍可手动输入。')})
      .finally(()=>{if(!controller.signal.aborted) setLoading(false)})
    return ()=>controller.abort()
  },[project])
  const available=projects.filter(item=>item.role === 'owner' || item.role === 'maintainer')
  return <section className="card skill-page">
    <h2>Skill 管理</h2><p>选择项目和功能模块，管理问题分析使用的技能。</p>
    <fieldset className="skill-projects"><legend>所属项目</legend>
      {available.length === 0 && <p>暂无可管理的项目，请先创建项目。</p>}
      <div className="skill-project-options">{available.map(item=><button type="button" key={item.id} className="secondary" aria-pressed={project === item.id}
        onClick={()=>{if (project !== item.id) {setProject(item.id);setModule('公共知识')}}}>{item.name}</button>)}</div>
    </fieldset>
    <label>Skill 特性模块<input value={module} maxLength={200} disabled={!project} onChange={event=>setModule(event.target.value)} /></label>
    <p>默认“公共知识”，也可以输入新的功能模块。</p>
    {loading && <p role="status">正在加载模块…</p>}
    {message && <p role="status">{message}</p>}
    {modules.length > 0 && <div className="skill-module-options" aria-label="已有模块">{modules.map(item=><button type="button" className="secondary" key={item} aria-pressed={module === item} onClick={()=>setModule(item)}>{item}</button>)}</div>}
    <SkillManager project={project} module={module} csrf={csrf} />
  </section>
}
