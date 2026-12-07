import { Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import { useAuth } from './auth'
import LoginPage from './pages/LoginPage'
import ProgramPage from './pages/ProgramPage'
import StudentPage from './pages/StudentPage'
import ReviewPage from './pages/ReviewPage'
import RegistrarPage from './pages/RegistrarPage'
import AuditPage from './pages/AuditPage'
import ExternalMaterialsPage from './pages/ExternalMaterialsPage'
import ExternalExpertPage from './pages/ExternalExpertPage'
import ExternalReviewPage from './pages/ExternalReviewPage'
import ExternalCreditPage from './pages/ExternalCreditPage'
import type { Role } from './types'

const NAV: { key: string; label: string; roles: Role[] }[] = [
  { key: 'student', label: '学生课单与归类候选', roles: ['student', 'counselor'] },
  { key: 'external-materials', label: '校外认定·个人材料', roles: ['student', 'counselor'] },
  { key: 'program', label: '培养方案与事实维护', roles: ['college_admin'] },
  { key: 'external-expert', label: '校外认定·专家组合对照', roles: ['college_admin', 'requirement_reviewer'] },
  { key: 'review', label: '分要求审查与课程承诺', roles: ['requirement_reviewer'] },
  { key: 'external-review', label: '校外认定·真实性复核', roles: ['requirement_reviewer', 'college_admin'] },
  { key: 'external-credit', label: '校外认定·学分归类与追查', roles: ['student', 'counselor', 'college_admin', 'requirement_reviewer', 'registrar'] },
  { key: 'registrar', label: '正式整审与异议更正', roles: ['registrar'] },
  { key: 'audit', label: '办理记录（时间线）', roles: ['student', 'counselor', 'college_admin', 'requirement_reviewer', 'registrar'] },
]

function Shell() {
  const { user, logout } = useAuth()
  const nav = useNavigate()
  if (!user) return <Navigate to="/login" replace />
  const items = NAV.filter((n) => n.roles.includes(user.role))
  const roleLabel: Record<Role, string> = {
    student: '学生',
    counselor: '辅导员',
    college_admin: '学院管理员',
    requirement_reviewer: '分要求审核员',
    registrar: '教务',
  }
  return (
    <div className="layout">
      <aside className="sidebar">
        <h1>履修与毕业预审</h1>
        <div className="sub">候选路线：有条件认可 → 教务整份正式化</div>
        {items.map((n) => (
          <button key={n.key} onClick={() => nav(`/${n.key}`)}>
            {n.label}
          </button>
        ))}
        <div className="who">
          {user.display_name}
          <br />
          岗位：{roleLabel[user.role]}
          <br />
          <button style={{ marginTop: 10 }} onClick={() => { logout(); nav('/login') }}>
            退出登录
          </button>
        </div>
      </aside>
      <main className="main">
        <Routes>
          <Route path="/" element={<Navigate to={items[0] ? `/${items[0].key}` : '/audit'} replace />} />
          <Route path="/student" element={<StudentPage />} />
          <Route path="/external-materials" element={<ExternalMaterialsPage />} />
          <Route path="/program" element={<ProgramPage />} />
          <Route path="/external-expert" element={<ExternalExpertPage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/external-review" element={<ExternalReviewPage />} />
          <Route path="/external-credit" element={<ExternalCreditPage />} />
          <Route path="/registrar" element={<RegistrarPage />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/*" element={<Shell />} />
    </Routes>
  )
}
