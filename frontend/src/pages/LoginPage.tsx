import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { ErrorCallout } from '../components'

const DEMO = [
  ['linxiao / 123456', '学生林晓：X/Y/Z 第0–3日主场景'],
  ['wangmian / 123456', '学生王勉：半学分、重修、同名异课号、替代'],
  ['sudao / 123456', '苏辅导员：协助调整归类'],
  ['chenadmin / 123456', '学院管理员：方案、课程、成绩、替代、免修'],
  ['zhoufj / 123456', '周老师：基础要求审核员'],
  ['wuxx / 123456', '吴老师：选修要求审核员'],
  ['sunqt / 123456', '孙老师：子组要求审核员'],
  ['zhengjw / 123456', '郑老师：教务处正式整审'],
]

export default function LoginPage() {
  const { login } = useAuth()
  const nav = useNavigate()
  const [username, setUsername] = useState('linxiao')
  const [password, setPassword] = useState('123456')
  const [error, setError] = useState<string | null>(null)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    try {
      await login(username.trim(), password)
      nav('/')
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <h1>高校履修与毕业预审平台</h1>
        <p className="muted" style={{ marginTop: 0 }}>
          虚构院系 · 本地账号 · 不接真实学籍系统
        </p>
        <ErrorCallout message={error} />
        <div className="field">
          <label>账号</label>
          <input value={username} onChange={(e) => setUsername(e.target.value)} />
        </div>
        <div className="field">
          <label>密码</label>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <button className="btn" style={{ width: '100%' }}>登录</button>
        <div className="login-accounts">
          <strong>演示账号（密码均为 123456）</strong>
          {DEMO.map(([acct, desc]) => (
            <div key={acct}>
              <code>{acct}</code> — {desc}
            </div>
          ))}
        </div>
      </form>
    </div>
  )
}
