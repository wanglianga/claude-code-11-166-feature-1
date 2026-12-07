import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { ErrorCallout, InfoCallout, halfCreditText, statusBadge } from '../components'
import type {
  ExternalApplicationView,
  ExternalCourseVersion,
  ExternalRecognitionDetail,
  ExternalResolution,
  User,
} from '../types'

export default function ExternalMaterialsPage() {
  const { user } = useAuth()
  const isCounselor = user?.role === 'counselor'
  const [students, setStudents] = useState<User[]>([])
  const [studentId, setStudentId] = useState(user?.role === 'student' ? user.id : 0)
  const [versions, setVersions] = useState<ExternalCourseVersion[]>([])
  const [resolutions, setResolutions] = useState<ExternalResolution[]>([])
  const [apps, setApps] = useState<ExternalApplicationView[]>([])
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [day, setDay] = useState(0)

  // application form
  const [picked, setPicked] = useState<Record<number, { term: string; grade_status: string; original_half_credits: number }>>({})
  const [resPicks, setResPicks] = useState<Record<number, number[]>>({})

  useEffect(() => {
    api.get<User[]>('/api/users?role=student').then(setStudents).catch(() => undefined)
    api.get<ExternalCourseVersion[]>('/api/external/course-versions').then(setVersions)
    api.get<ExternalResolution[]>('/api/external/resolutions').then(setResolutions)
  }, [])

  const load = useCallback((sid: number) => {
    if (!sid) return
    api.get<ExternalApplicationView[]>(`/api/external/applications?student_id=${sid}`).then(setApps)
      .catch((e) => setError(e.message))
  }, [])

  useEffect(() => { if (studentId) load(studentId) }, [studentId, load])
  const flash = (m: string) => { setMsg(m); setError(null); setTimeout(() => setMsg(null), 5000) }

  function toggleVersion(v: ExternalCourseVersion) {
    setPicked((prev) => {
      const next = { ...prev }
      if (next[v.id]) delete next[v.id]
      else next[v.id] = { term: '2025-1', grade_status: 'passed', original_half_credits: v.half_credits }
      return next
    })
  }

  function toggleResolutionVersion(resId: number, versionId: number) {
    setResPicks((prev) => {
      const cur = new Set(prev[resId] ?? [])
      if (cur.has(versionId)) cur.delete(versionId)
      else cur.add(versionId)
      return { ...prev, [resId]: Array.from(cur) }
    })
  }

  async function submit() {
    setError(null); setMsg(null)
    const records = Object.entries(picked).map(([vid, p]) => ({
      external_course_version_id: Number(vid), ...p,
    }))
    const requests = Object.entries(resPicks)
      .filter(([, ids]) => ids.length > 0)
      .map(([rid, ids]) => ({ resolution_id: Number(rid), record_version_ids: ids }))
    if (records.length === 0 || requests.length === 0) {
      setError('请至少选择一条来源成绩并为一项认定请求勾齐来源组合')
      return
    }
    try {
      const r = await api.post<{ application_id: number; warnings: string[] }>('/api/external/applications', {
        student_id: studentId, day, records, requests,
      })
      flash(`申请 #${r.application_id} 已提交` + (r.warnings.length ? `；提示：${r.warnings.join('；')}` : ''))
      setPicked({}); setResPicks({})
      load(studentId)
    } catch (e) { setError((e as Error).message) }
  }

  async function withdraw(appId: number) {
    try {
      const r = await api.post<{ status: string }>('/api/external/applications/withdraw', {
        application_id: appId, day,
      })
      flash(`申请已撤回（${r.status}），未采用的认定占用已释放`)
      load(studentId)
    } catch (e) { setError((e as Error).message) }
  }

  const activeResolutions = resolutions.filter((r) => r.status === 'active')

  return (
    <div>
      <h1 className="page-title">校外成绩认定 · 个人材料</h1>
      <p className="page-desc">
        提交来源学校、稳定来源课号、修读学期、大纲版本、成绩与原始学分（结构化虚构材料，无 OCR / 真实接口）。
        两门来源课可成组抵本校一门；每份来源通过事实在本学位内的认定额度只能使用一次，多认的来源学分不会自动塞入其他要求。
      </p>
      {isCounselor && (
        <div className="card">
          <div className="flex">
            <strong>协助的学生：</strong>
            <select style={{ width: 320 }} value={studentId} onChange={(e) => setStudentId(Number(e.target.value))}>
              {students.map((s) => <option key={s.id} value={s.id}>{s.display_name}（{s.username}）</option>)}
            </select>
          </div>
        </div>
      )}
      <ErrorCallout message={error} />
      {msg && <div className="callout success">✓ {msg}</div>}

      <div className="card">
        <h2>第一步：勾选本人来源成绩单条目</h2>
        <table>
          <thead><tr><th>选</th><th>来源校</th><th>稳定课号</th><th>大纲版本</th><th>原始学分</th><th>状态</th></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.id} style={v.frozen ? { opacity: 0.5 } : undefined}>
                <td><input type="checkbox" checked={!!picked[v.id]} onChange={() => toggleVersion(v)} disabled={v.frozen} /></td>
                <td>{v.school_name}<div className="muted mono">{v.school_code}</div></td>
                <td className="mono">{v.source_course_code}<div className="muted">{v.source_course_name}</div></td>
                <td>{v.syllabus_version}</td>
                <td>{halfCreditText(v.half_credits)}</td>
                <td>{v.frozen ? statusBadge('frozen') : <span className="muted">{v.freeze_note ?? '可提交'}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {Object.keys(picked).length > 0 && (
          <table style={{ marginTop: 10 }}>
            <thead><tr><th>来源课</th><th>修读学期</th><th>成绩</th><th>原始半学分</th></tr></thead>
            <tbody>
              {Object.entries(picked).map(([vid, p]) => {
                const v = versions.find((x) => x.id === Number(vid))!
                return (
                  <tr key={vid}>
                    <td className="mono">{v.source_course_code}@{v.syllabus_version}</td>
                    <td><input value={p.term} onChange={(e) => setPicked({ ...picked, [vid]: { ...p, term: e.target.value } })} /></td>
                    <td>
                      <select value={p.grade_status} onChange={(e) => setPicked({ ...picked, [vid]: { ...p, grade_status: e.target.value } })}>
                        <option value="passed">通过</option><option value="failed">未通过</option>
                        <option value="in_progress">在修</option><option value="unknown">未知</option>
                      </select>
                    </td>
                    <td><input type="number" style={{ width: 90 }} value={p.original_half_credits}
                      onChange={(e) => setPicked({ ...picked, [vid]: { ...p, original_half_credits: Number(e.target.value) } })} /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h2>第二步：选择认定请求（可一课抵一课、多课成组抵一课、或无课号选修额度）</h2>
        <InfoCallout>通用内容决议只证明“内容等价”，不含任何个人许可；本人仍须通过真实性复核与逐人批准。</InfoCallout>
        {activeResolutions.map((res) => (
          <div key={res.id} className="card" style={{ background: '#f7f9ff' }}>
            <div className="flex">
              <strong>{res.target_title}</strong>
              {statusBadge(res.status)}
              <span className="muted">
                {res.target_kind === 'home_course' ? `认成本校叶子 ${res.target_node_code}` : '无具体课号的选修额度'}
                ，可认 {res.granted_half_credits / 2} 学分；组合来源至少 {res.required_source_half_credits / 2} 学分
              </span>
            </div>
            <div className="muted" style={{ margin: '6px 0' }}>专家理由：{res.expert_note}</div>
            <div className="pill-row">
              {res.items.map((v) => (
                <button key={v.id} type="button"
                  className={`btn small ${(resPicks[res.id] ?? []).includes(v.id) ? '' : 'secondary'}`}
                  disabled={!picked[v.id]}
                  title={picked[v.id] ? '' : '请先在第一步勾选该来源成绩'}
                  onClick={() => toggleResolutionVersion(res.id, v.id)}>
                  {v.school_code}/{v.source_course_code}@{v.syllabus_version}
                </button>
              ))}
            </div>
          </div>
        ))}
        <div className="flex" style={{ marginTop: 10 }}>
          <div style={{ width: 120 }}>
            <label>发生日</label>
            <input type="number" value={day} onChange={(e) => setDay(Number(e.target.value))} />
          </div>
          <button className="btn" onClick={submit}>提交校外认定申请</button>
        </div>
      </div>

      <div className="card">
        <h2>我的申请与认定结论（含每份来源学分去向）</h2>
        {apps.map((a) => (
          <div key={a.id} className="card" style={{ background: '#fbfbfb' }}>
            <div className="flex">
              <strong>申请 #{a.id}</strong>{statusBadge(a.status)}
              <span className="muted">第{a.submitted_day}日提交{a.note ? `；${a.note}` : ''}</span>
              {['submitted', 'under_review', 'waiting_material'].includes(a.status) && (
                <button className="btn small danger" onClick={() => withdraw(a.id)}>撤回（释放未采用占用）</button>
              )}
            </div>
            <h2 style={{ fontSize: 14, marginTop: 10 }}>来源成绩单条目</h2>
            <table>
              <thead><tr><th>来源校/课号</th><th>版本</th><th>学期</th><th>成绩</th><th>原始学分</th><th>真实性</th><th>失效</th></tr></thead>
              <tbody>
                {a.records.map((r) => (
                  <tr key={r.record_id} style={r.voided ? { opacity: 0.45, textDecoration: 'line-through' } : undefined}>
                    <td>{r.school_code}/{r.source_course_code}<div className="muted">{r.source_course_name}</div></td>
                    <td>{r.syllabus_version}</td><td>{r.term}</td>
                    <td>{statusBadge(r.grade_status)}</td><td>{halfCreditText(r.original_half_credits)}</td>
                    <td>{statusBadge(r.authenticity_status)}</td>
                    <td>{r.voided ? <span title={r.void_note ?? ''}>已失效（原记录保留）</span> : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <h2 style={{ fontSize: 14, marginTop: 10 }}>认定事项</h2>
            <table>
              <thead><tr><th>#</th><th>目标</th><th>来源学分</th><th>批准本校学分</th><th>余学分处理</th><th>状态</th><th>专家理由（原样保留）</th></tr></thead>
              <tbody>
                {a.recognitions.map((rec: ExternalRecognitionDetail) => (
                  <tr key={rec.id}>
                    <td>{rec.id}</td><td>{rec.target_title}<div className="muted mono">{rec.pseudo_code}</div></td>
                    <td>{halfCreditText(rec.source_half_credits)}</td>
                    <td><strong>{halfCreditText(rec.granted_half_credits)}</strong></td>
                    <td className="muted">{rec.surplus_half_credits ? rec.surplus_reason : '无余学分'}</td>
                    <td>{statusBadge(rec.status)}{rec.formally_adopted && <div className="muted">已计入正式预审 #{rec.formal_review_id}</div>}</td>
                    <td className="muted" style={{ maxWidth: 320 }}>{rec.review_note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {apps.length === 0 && <div className="muted">暂无申请</div>}
      </div>
    </div>
  )
}
