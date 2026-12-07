import { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorCallout, InfoCallout, halfCreditText, statusBadge } from '../components'
import type {
  ExternalCorrectionCaseView,
  ExternalCourseVersion,
  ExternalResolution,
  ExternalSchool,
  ExternalWorkload,
} from '../types'

export default function ExternalExpertPage() {
  const [schools, setSchools] = useState<ExternalSchool[]>([])
  const [versions, setVersions] = useState<ExternalCourseVersion[]>([])
  const [resolutions, setResolutions] = useState<ExternalResolution[]>([])
  const [cases, setCases] = useState<ExternalCorrectionCaseView[]>([])
  const [workload, setWorkload] = useState<ExternalWorkload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [day, setDay] = useState(0)

  const [schoolForm, setSchoolForm] = useState({ code: '', name: '' })
  const [versionForm, setVersionForm] = useState({
    school_code: '', source_course_code: '', source_course_name: '',
    syllabus_version: '', half_credits: 4,
  })
  const [resForm, setResForm] = useState({
    target_kind: 'home_course' as 'home_course' | 'elective_quota',
    target_node_code: 'EXTERNAL_C_LEAF',
    target_title: '', granted_half_credits: 6, required_source_half_credits: 8,
    item_version_ids: [] as number[], expert_note: '',
  })

  async function refresh() {
    setSchools(await api.get('/api/external/schools'))
    setVersions(await api.get('/api/external/course-versions'))
    setResolutions(await api.get('/api/external/resolutions'))
    setCases(await api.get('/api/external/correction-cases'))
    setWorkload(await api.get('/api/external/workload'))
  }
  useEffect(() => { refresh().catch((e) => setError(e.message)) }, [])
  const flash = (m: string) => { setMsg(m); setError(null); setTimeout(() => setMsg(null), 5000) }
  const fail = (e: unknown) => setError((e as Error).message)

  async function addSchool() {
    try {
      await api.post('/api/external/schools', schoolForm)
      setSchoolForm({ code: '', name: '' })
      flash('来源校已登记；同名另一校须用不同代码区分')
      refresh()
    } catch (e) { fail(e) }
  }

  async function addVersion() {
    try {
      await api.post('/api/external/course-versions', versionForm)
      flash('来源课程版本已登记（稳定课号 + 大纲版本；改版新建版本行）')
      setVersionForm({ ...versionForm, source_course_code: '', source_course_name: '', syllabus_version: '' })
      refresh()
    } catch (e) { fail(e) }
  }

  function toggleItem(vid: number) {
    const cur = new Set(resForm.item_version_ids)
    if (cur.has(vid)) cur.delete(vid); else cur.add(vid)
    setResForm({ ...resForm, item_version_ids: Array.from(cur) })
  }

  async function addResolution() {
    try {
      await api.post('/api/external/resolutions', { ...resForm, day })
      flash('通用内容认定已建立：只含内容等价结论，不含任何学生或许可例外')
      setResForm({ ...resForm, target_title: '', item_version_ids: [], expert_note: '' })
      refresh()
    } catch (e) { fail(e) }
  }

  async function freezeVersion(v: ExternalCourseVersion) {
    if (!confirm(`确认冻结 ${v.school_code}/${v.source_course_code}@${v.syllabus_version}？将暂停引用它的全部通用决议并定位所有个人认定。`)) return
    try {
      const r = await api.post<{ affected_recognition_ids: number[]; correction_case_ids: number[] }>(
        '/api/external/course-versions/freeze',
        { course_version_id: v.id, note: '来源确认大纲版本标错', day },
      )
      flash(`已冻结：定位 ${r.affected_recognition_ids.length} 条个人认定、开立 ${r.correction_case_ids.length} 个更正案件；同名他校不受影响`)
      refresh()
    } catch (e) { fail(e) }
  }

  async function freezeResolution(id: number) {
    try {
      await api.post('/api/external/resolutions/freeze', { resolution_id: id, note: '学院撤销该内容认定', day })
      flash('通用决议已撤销；已采用的个人认定保留，新预审暂停')
      refresh()
    } catch (e) { fail(e) }
  }

  async function resolveCase(c: ExternalCorrectionCaseView, uphold: boolean) {
    try {
      await api.post('/api/external/correction-cases/resolve', {
        case_id: c.id, uphold, note: uphold ? '按新依据维持，须重办' : '依据不成立，认定作废、额度释放', day,
      })
      flash(uphold ? '案件已处理：维持（须按新依据重办）' : '案件已处理：认定作废、额度释放，原文件与原理由保留')
      refresh()
    } catch (e) { fail(e) }
  }

  const selectableVersions = versions.filter((v) => !v.frozen)

  return (
    <div>
      <h1 className="page-title">校外认定 · 专家组合对照（学院）</h1>
      <p className="page-desc">
        本平台采用“共用内容决议”组织：专家对同校同大纲版本的来源课程组合只做一次内容等价认定（无学生字段），
        再由审核岗逐人核实真实性与适用范围。通用决议不能夹带个案例外；来源大纲标错时冻结版本、定位全部引用并暂停新预审。
      </p>
      <ErrorCallout message={error} />
      {msg && <div className="callout success">✓ {msg}</div>}

      {workload && (
        <div className="grid3">
          <div className="stat"><div className="num">{workload.content_reviews}</div><div className="lbl">通用内容审查（每次30分钟）</div></div>
          <div className="stat"><div className="num">{workload.personal_checks_done}</div><div className="lbl">已完成本人材料核实（每次5分钟）</div></div>
          <div className="stat"><div className="num">{workload.total_minutes_spent}</div><div className="lbl">实际专家耗时（分钟）</div></div>
        </div>
      )}
      {workload && (
        <div className="card">
          <InfoCallout>
            题设 20 人对照：逐人各审内容 30 + 本人核实 5 = <strong>{workload.formula.per_case_route_20} 分钟</strong>；
            共用方式一次内容审查 30 + 20 次本人核实 = <strong>{workload.formula.shared_route_20} 分钟</strong>（另计决议维护）。
            当前待真实性核实 {workload.pending_authenticity} 条、待逐人认定 {workload.pending_recognitions} 项、未结更正案件 {workload.open_correction_cases} 个。
          </InfoCallout>
        </div>
      )}

      <div className="grid2">
        <div className="card">
          <h2>来源学校（稳定代码区分同名他校）</h2>
          <table>
            <thead><tr><th>代码</th><th>名称</th></tr></thead>
            <tbody>{schools.map((s) => <tr key={s.id}><td className="mono">{s.code}</td><td>{s.name}</td></tr>)}</tbody>
          </table>
          <div className="grid2" style={{ marginTop: 10 }}>
            <div className="field"><label>代码</label><input value={schoolForm.code} onChange={(e) => setSchoolForm({ ...schoolForm, code: e.target.value })} /></div>
            <div className="field"><label>名称</label><input value={schoolForm.name} onChange={(e) => setSchoolForm({ ...schoolForm, name: e.target.value })} /></div>
          </div>
          <button className="btn small" onClick={addSchool}>登记来源校</button>
        </div>

        <div className="card">
          <h2>来源课程版本（稳定课号 + 大纲版本）</h2>
          <table>
            <thead><tr><th>来源校</th><th>课号</th><th>版本</th><th>原始学分</th><th>状态</th><th></th></tr></thead>
            <tbody>
              {versions.map((v) => (
                <tr key={v.id}>
                  <td>{v.school_code}</td><td className="mono">{v.source_course_code}</td>
                  <td>{v.syllabus_version}</td><td>{halfCreditText(v.half_credits)}</td>
                  <td>{v.frozen ? statusBadge('frozen') : <span className="muted">有效</span>}</td>
                  <td>{!v.frozen && <button className="btn small danger" onClick={() => freezeVersion(v)}>大纲标错·冻结</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="grid2" style={{ marginTop: 10 }}>
            <div className="field"><label>来源校代码</label>
              <select value={versionForm.school_code} onChange={(e) => setVersionForm({ ...versionForm, school_code: e.target.value })}>
                <option value="">请选择…</option>{schools.map((s) => <option key={s.id} value={s.code}>{s.code} {s.name}</option>)}
              </select>
            </div>
            <div className="field"><label>稳定来源课号</label><input value={versionForm.source_course_code} onChange={(e) => setVersionForm({ ...versionForm, source_course_code: e.target.value })} /></div>
            <div className="field"><label>课程名称</label><input value={versionForm.source_course_name} onChange={(e) => setVersionForm({ ...versionForm, source_course_name: e.target.value })} /></div>
            <div className="field"><label>大纲版本</label><input value={versionForm.syllabus_version} onChange={(e) => setVersionForm({ ...versionForm, syllabus_version: e.target.value })} /></div>
            <div className="field"><label>原始半学分</label><input type="number" value={versionForm.half_credits} onChange={(e) => setVersionForm({ ...versionForm, half_credits: Number(e.target.value) })} /></div>
          </div>
          <button className="btn small" onClick={addVersion}>登记来源课程版本</button>
        </div>
      </div>

      <div className="card">
        <h2>通用内容认定决议（内容等价层 · 不含个人许可）</h2>
        <table>
          <thead><tr><th>#</th><th>目标</th><th>类型/叶子</th><th>来源组合</th><th>来源门槛→可认学分</th><th>状态</th><th></th></tr></thead>
          <tbody>
            {resolutions.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.target_title}</td>
                <td>{r.target_kind === 'home_course' ? `本校课·${r.target_node_code}` : '无课号选修额度'}</td>
                <td className="mono" style={{ fontSize: 12 }}>
                  {r.items.map((v) => `${v.school_code}/${v.source_course_code}@${v.syllabus_version}`).join(' + ')}
                </td>
                <td>{r.required_source_half_credits / 2} → {r.granted_half_credits / 2} 学分</td>
                <td>{statusBadge(r.status)}</td>
                <td>{r.status === 'active' && <button className="btn small danger" onClick={() => freezeResolution(r.id)}>撤销决议</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>

        <h2 style={{ fontSize: 14, marginTop: 16 }}>新建内容认定（组合必须同校、同大纲版本）</h2>
        <div className="grid3">
          <div className="field"><label>目标类型</label>
            <select value={resForm.target_kind} onChange={(e) => setResForm({ ...resForm, target_kind: e.target.value as 'home_course' | 'elective_quota' })}>
              <option value="home_course">认成本校课程（指定叶子）</option>
              <option value="elective_quota">无课号选修额度</option>
            </select>
          </div>
          <div className="field"><label>目标叶子（home_course 时）</label>
            <select value={resForm.target_node_code ?? ''} onChange={(e) => setResForm({ ...resForm, target_node_code: e.target.value })}>
              <option value="EXTERNAL_C_LEAF">EXTERNAL_C_LEAF 本校课程C叶子</option>
              <option value="EXTERNAL_QUOTA_LEAF">EXTERNAL_QUOTA_LEAF 选修额度叶子</option>
            </select>
          </div>
          <div className="field"><label>目标名称</label><input value={resForm.target_title} onChange={(e) => setResForm({ ...resForm, target_title: e.target.value })} placeholder="如：本校课程C（3学分）" /></div>
          <div className="field"><label>可认本校半学分（批准上限）</label><input type="number" value={resForm.granted_half_credits} onChange={(e) => setResForm({ ...resForm, granted_half_credits: Number(e.target.value) })} /></div>
          <div className="field"><label>组合来源最低半学分</label><input type="number" value={resForm.required_source_half_credits} onChange={(e) => setResForm({ ...resForm, required_source_half_credits: Number(e.target.value) })} /></div>
          <div className="field"><label>办理日</label><input type="number" value={day} onChange={(e) => setDay(Number(e.target.value))} /></div>
        </div>
        <div className="field"><label>专家理由（内容等价依据）</label><input value={resForm.expert_note} onChange={(e) => setResForm({ ...resForm, expert_note: e.target.value })} /></div>
        <div className="pill-row" style={{ margin: '8px 0' }}>
          {selectableVersions.map((v) => (
            <button key={v.id} type="button" className={`btn small ${resForm.item_version_ids.includes(v.id) ? '' : 'secondary'}`} onClick={() => toggleItem(v.id)}>
              {v.school_code}/{v.source_course_code}@{v.syllabus_version}（{v.half_credits / 2}学分）
            </button>
          ))}
        </div>
        <button className="btn small" onClick={addResolution}>建立通用内容认定</button>
      </div>

      <div className="card">
        <h2>更正案件（大纲标错 / 成绩更正；原成绩与原专家理由保留）</h2>
        <table>
          <thead><tr><th>#</th><th>类型</th><th>影响来源</th><th>详情</th><th>关联认定</th><th>状态</th><th>处理</th></tr></thead>
          <tbody>
            {cases.map((c) => (
              <tr key={c.id}>
                <td>{c.id}</td><td>{c.kind === 'syllabus_mislabel' ? '大纲版本标错' : '成绩更正'}</td>
                <td className="mono" style={{ fontSize: 12 }}>{c.affected_school_code}/{c.affected_source_course_code}@{c.affected_syllabus_version}</td>
                <td className="muted" style={{ maxWidth: 360 }}>{c.detail}</td>
                <td>{c.recognition_ids.map((x) => `#${x}`).join('、')}</td>
                <td>{statusBadge(c.status)}</td>
                <td>{c.status === 'open' && (
                  <div className="pill-row">
                    <button className="btn small" onClick={() => resolveCase(c, true)}>维持（按新依据重办）</button>
                    <button className="btn small danger" onClick={() => resolveCase(c, false)}>作废并释放额度</button>
                  </div>
                )}</td>
              </tr>
            ))}
            {cases.length === 0 && <tr><td colSpan={7} className="muted">暂无更正案件</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}
