import { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorCallout, InfoCallout, halfCreditText, statusBadge } from '../components'
import type { ExternalApplicationView, ExternalRecognitionDetail, User } from '../types'

export default function ExternalReviewPage() {
  const [students, setStudents] = useState<User[]>([])
  const [studentId, setStudentId] = useState(0)
  const [apps, setApps] = useState<ExternalApplicationView[]>([])
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [day, setDay] = useState(0)
  const [note, setNote] = useState('')

  async function refresh(sid: number) {
    if (!sid) return
    setApps(await api.get(`/api/external/applications?student_id=${sid}`))
  }
  useEffect(() => { api.get<User[]>('/api/users?role=student').then(setStudents) }, [])
  useEffect(() => { refresh(studentId).catch((e) => setError(e.message)) }, [studentId])
  const flash = (m: string) => { setMsg(m); setError(null); setTimeout(() => setMsg(null), 6000) }
  const fail = (e: unknown) => setError((e as Error).message)

  async function verify(recordId: number, verified: boolean) {
    try {
      await api.post('/api/external/authenticity', { record_id: recordId, verified, note: note || undefined, day })
      flash(`真实性已${verified ? '核实通过' : '标记存疑'}：只针对本人材料，不替代内容认定`)
      setNote('')
      refresh(studentId)
    } catch (e) { fail(e) }
  }

  async function decide(rec: ExternalRecognitionDetail, approve: boolean) {
    try {
      const r = await api.post<{ status: string; problems: string[] }>('/api/external/recognitions/decide', {
        recognition_id: rec.id, approve, note: note || undefined, day,
      })
      if (approve && r.status === 'waiting_material') {
        setError(`不能批准，具体未满足项：${r.problems.join('；')}`)
      } else {
        flash(approve ? `认定 #${rec.id} 已逐人批准（三层审查通过，仅批目标学分）` : `认定 #${rec.id} 已驳回`)
      }
      setNote('')
      refresh(studentId)
    } catch (e) { fail(e) }
  }

  async function correctGrade(recordId: number, newStatus: string) {
    if (!confirm(`将该来源成绩更正为「${newStatus}」？原记录保留并失效，自动开立更正案件。`)) return
    try {
      const r = await api.post<{ correction_case_ids: number[] }>('/api/external/grades/correct', {
        record_id: recordId, new_status: newStatus, note: note || '来源校更正', day,
      })
      flash(`成绩已更正，开立更正案件 ${r.correction_case_ids.map((x) => `#${x}`).join('、')}；原成绩与原专家理由保留`)
      setNote('')
      refresh(studentId)
    } catch (e) { fail(e) }
  }

  const openApps = apps.filter((a) => ['submitted', 'under_review', 'waiting_material', 'correction_pending'].includes(a.status))

  return (
    <div>
      <h1 className="page-title">校外认定 · 真实性复核与逐人认定</h1>
      <p className="page-desc">
        三层在此分离执行：通用决议只证明内容等价；您必须对<strong>本人</strong>每份来源成绩独立核实真实性，再逐人批准可认学分。
        待审认定不预占额度，先批准者获得唯一 live 占用；来源事实已被他人/他项占用时批准会被具体原因拦截。
      </p>
      <ErrorCallout message={error} />
      {msg && <div className="callout success">✓ {msg}</div>}
      <InfoCallout>
        即使 19 名学生都通过，缺 B 成绩的人仍停在“待补材料”；不能因为前一个学生认过就跳过本人真实成绩核查。
      </InfoCallout>

      <div className="card">
        <div className="flex">
          <strong>学生：</strong>
          <select style={{ width: 320 }} value={studentId} onChange={(e) => setStudentId(Number(e.target.value))}>
            <option value={0}>请选择…</option>
            {students.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
          </select>
          <div style={{ width: 120 }}><label>办理日</label><input type="number" value={day} onChange={(e) => setDay(Number(e.target.value))} /></div>
          <div style={{ flex: 1 }}><label>意见备注（随本次操作写入，原样留痕）</label><input value={note} onChange={(e) => setNote(e.target.value)} /></div>
        </div>
      </div>

      {openApps.map((a) => (
        <div key={a.id} className="card">
          <div className="flex">
            <h2 style={{ margin: 0 }}>申请 #{a.id}</h2>{statusBadge(a.status)}
            <span className="muted">第{a.submitted_day}日提交{a.note ? `；${a.note}` : ''}</span>
          </div>

          <h2 style={{ fontSize: 14, marginTop: 12 }}>第二层 · 本人材料真实性复核</h2>
          <table>
            <thead><tr><th>记录#</th><th>来源校/课号@版本</th><th>学期</th><th>成绩</th><th>原始学分</th><th>真实性</th><th>操作</th><th>来源更正</th></tr></thead>
            <tbody>
              {a.records.map((r) => (
                <tr key={r.record_id} style={r.voided ? { opacity: 0.45, textDecoration: 'line-through' } : undefined}>
                  <td>{r.record_id}</td>
                  <td>{r.school_code}/{r.source_course_code}@{r.syllabus_version}<div className="muted">{r.source_course_name}</div></td>
                  <td>{r.term}</td><td>{statusBadge(r.grade_status)}</td><td>{halfCreditText(r.original_half_credits)}</td>
                  <td>{statusBadge(r.authenticity_status)}<div className="muted">{r.authenticity_note}</div></td>
                  <td>
                    {!r.voided && (
                      <div className="pill-row">
                        <button className="btn small" disabled={r.authenticity_status === 'verified'} onClick={() => verify(r.record_id, true)}>核实通过</button>
                        <button className="btn small danger" disabled={r.authenticity_status === 'disputed'} onClick={() => verify(r.record_id, false)}>存疑</button>
                      </div>
                    )}
                  </td>
                  <td>
                    {!r.voided && (
                      <select defaultValue="" onChange={(e) => { if (e.target.value) correctGrade(r.record_id, e.target.value) }}>
                        <option value="" disabled>成绩更正为…</option>
                        <option value="failed">未通过</option>
                        <option value="unknown">未知</option>
                        <option value="in_progress">在修</option>
                      </select>
                    )}
                    {r.voided && <span className="muted" title={r.void_note ?? ''}>已失效·原记录保留</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <h2 style={{ fontSize: 14, marginTop: 12 }}>第三层 · 逐人可认学分认定（额度不重复、余学分不自动塞入）</h2>
          <table>
            <thead><tr><th>认定#</th><th>目标</th><th>来源组合与本人状态</th><th>来源→批准学分</th><th>状态/原因</th><th>操作</th></tr></thead>
            <tbody>
              {a.recognitions.map((rec) => (
                <tr key={rec.id}>
                  <td>{rec.id}</td>
                  <td>{rec.target_title}<div className="muted mono">{rec.pseudo_code}</div></td>
                  <td style={{ fontSize: 12 }}>
                    {rec.records.map((rr) => (
                      <div key={rr.record_id} className={rr.voided ? 'muted' : ''}>
                        {rr.school_code}/{rr.source_course_code}@{rr.syllabus_version}：
                        {statusBadge(rr.grade_status)} / {statusBadge(rr.authenticity_status)}
                        {rr.voided ? '（已失效）' : ''}
                      </div>
                    ))}
                  </td>
                  <td>{halfCreditText(rec.source_half_credits)} → <strong>{halfCreditText(rec.granted_half_credits)}</strong>
                    {rec.surplus_half_credits > 0 && <div className="muted">{rec.surplus_reason}</div>}
                  </td>
                  <td>{statusBadge(rec.status)}<div className="muted" style={{ maxWidth: 280 }}>{rec.review_note}</div>
                    {rec.formally_adopted && <div className="muted">已计入正式预审 #{rec.formal_review_id}，撤回须走更正案件</div>}
                  </td>
                  <td>
                    {['pending', 'waiting_material'].includes(rec.status) && (
                      <div className="pill-row">
                        <button className="btn small" onClick={() => decide(rec, true)}>逐人批准</button>
                        <button className="btn small danger" onClick={() => decide(rec, false)}>驳回</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {openApps.length === 0 && <div className="card muted">该学生当前没有待办的校外认定申请</div>}

      <div className="card">
        <h2>历史申请（含已批准 / 已作废 / 已更正）</h2>
        <table>
          <thead><tr><th>申请#</th><th>状态</th><th>认定数</th><th>认定状态概览</th></tr></thead>
          <tbody>
            {apps.map((a) => (
              <tr key={a.id}>
                <td>{a.id}</td><td>{statusBadge(a.status)}</td><td>{a.recognitions.length}</td>
                <td>{a.recognitions.map((r) => `#${r.id}:${r.status}`).join('；')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
