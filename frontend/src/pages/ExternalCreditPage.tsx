import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../auth'
import { ErrorCallout, InfoCallout, halfCreditText, statusBadge } from '../components'
import type { ExternalRecognitionDetail, ExternalTraceRow, ExternalWorkload, User } from '../types'

export default function ExternalCreditPage() {
  const { user } = useAuth()
  const isStudent = user?.role === 'student'
  const [students, setStudents] = useState<User[]>([])
  const [studentId, setStudentId] = useState(isStudent ? user!.id : 0)
  const [recs, setRecs] = useState<ExternalRecognitionDetail[]>([])
  const [trace, setTrace] = useState<ExternalTraceRow[]>([])
  const [workload, setWorkload] = useState<ExternalWorkload | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!isStudent) api.get<User[]>('/api/users?role=student').then(setStudents)
    api.get<ExternalWorkload>('/api/external/workload').then(setWorkload)
  }, [isStudent])

  useEffect(() => {
    const qs = isStudent || !studentId ? '' : `?student_id=${studentId}`
    Promise.all([
      api.get<ExternalRecognitionDetail[]>(`/api/external/recognitions${qs}`),
      api.get<ExternalTraceRow[]>(`/api/external/traceability${qs}`),
    ]).then(([r, t]) => { setRecs(r); setTrace(t) })
      .catch((e) => setError(e.message))
  }, [studentId, isStudent])

  const totalGranted = recs
    .filter((r) => ['approved', 'corrected'].includes(r.status))
    .reduce((s, r) => s + r.granted_half_credits, 0)
  const totalSurplus = recs.reduce((s, r) => s + (r.status === 'approved' ? r.surplus_half_credits : 0), 0)

  return (
    <div>
      <h1 className="page-title">校外认定 · 可认学分与本校要求归类</h1>
      <p className="page-desc">
        认定为本校课程只增加批准目标学分；来源多出的学分只显示“不予计入”原因，不会自动塞入另一要求。
        下方可追查每一份来源通过事实到本校学分去向（学生仅可见本人数据）。
      </p>
      <ErrorCallout message={error} />
      {!isStudent && (
        <div className="card">
          <div className="flex">
            <strong>学生筛选：</strong>
            <select style={{ width: 320 }} value={studentId} onChange={(e) => setStudentId(Number(e.target.value))}>
              <option value={0}>全部学生</option>
              {students.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
            </select>
          </div>
        </div>
      )}

      <div className="grid3">
        <div className="stat"><div className="num">{recs.length}</div><div className="lbl">认定事项总数</div></div>
        <div className="stat"><div className="num">{halfCreditText(totalGranted).replace(' 半学分（', '（').replace('）', ' 本校学分）')}</div><div className="lbl">累计可认本校学分（仅批准目标）</div></div>
        <div className="stat"><div className="num">{totalSurplus / 2}</div><div className="lbl">来源余学分（不予计入、不自动转用）</div></div>
      </div>

      {workload && (
        <div className="card">
          <InfoCallout>
            共用决议路线实际耗时：内容审查 {workload.content_reviews} 次 × 30 分钟 + 本人核实 {workload.personal_checks_done} 次 × 5 分钟
            = <strong>{workload.total_minutes_spent} 分钟</strong>；20 人题设对照 130（共用）对 700（逐人全审）分钟。
          </InfoCallout>
        </div>
      )}

      <div className="card">
        <h2>可认学分与本校要求归类（批准目标学分口径）</h2>
        <table>
          <thead>
            <tr><th>学生</th><th>认定#</th><th>归类目标</th><th>来源组合</th><th>来源学分</th><th>批准本校学分</th><th>余学分</th><th>状态</th><th>正式预审</th></tr>
          </thead>
          <tbody>
            {recs.map((r) => (
              <tr key={r.id}>
                <td>#{r.student_id}</td>
                <td>{r.id}<div className="muted mono">{r.pseudo_code}</div></td>
                <td>{r.target_title}
                  <div className="muted">{r.target_kind === 'home_course' ? `本校叶子 ${r.target_node_code}` : '无课号选修额度'}</div>
                </td>
                <td style={{ fontSize: 12 }}>
                  {r.records.map((x) => (
                    <div key={x.record_id} className={x.voided ? 'muted' : ''}>
                      {x.school_code}/{x.source_course_code}@{x.syllabus_version}
                    </div>
                  ))}
                </td>
                <td>{halfCreditText(r.source_half_credits)}</td>
                <td><strong>{halfCreditText(r.granted_half_credits)}</strong></td>
                <td className="muted">{r.surplus_half_credits ? `${r.surplus_half_credits / 2} 学分` : '—'}
                  {r.surplus_reason && <div style={{ maxWidth: 220 }}>{r.surplus_reason}</div>}
                </td>
                <td>{statusBadge(r.status)}</td>
                <td>{r.formally_adopted ? `已计入 #${r.formal_review_id}` : '未采用'}</td>
              </tr>
            ))}
            {recs.length === 0 && <tr><td colSpan={9} className="muted">暂无认定</td></tr>}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h2>来源事实 → 本校学分去向追查（隐私受控、全程留痕）</h2>
        <table>
          <thead>
            <tr><th>学生</th><th>来源校</th><th>稳定课号@版本</th><th>学期/成绩</th><th>记录#</th><th>认定#</th><th>本校目标/学分</th><th>占用</th><th>正式预审</th><th>更正案件</th></tr>
          </thead>
          <tbody>
            {trace.map((t, i) => (
              <tr key={i} style={t.released ? { opacity: 0.55 } : undefined}>
                <td>#{t.student_id}</td>
                <td>{t.school_code}</td>
                <td className="mono">{t.source_course_code}@{t.syllabus_version}</td>
                <td>{t.term} / {statusBadge(t.grade_status)}</td>
                <td>{t.record_id}</td>
                <td>#{t.recognition_id}</td>
                <td>{t.target_title}<div className="muted">{halfCreditText(t.granted_half_credits)}</div></td>
                <td>{t.released ? <span className="muted">已释放</span> : <strong>占用中</strong>}</td>
                <td>{t.formal_review_id ? `#${t.formal_review_id}` : '—'}</td>
                <td>{t.correction_case_id ? `#${t.correction_case_id}` : '—'}</td>
              </tr>
            ))}
            {trace.length === 0 && <tr><td colSpan={10} className="muted">暂无追查记录</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}
