import { useState, type FormEvent } from 'react'

interface LoginFormProps {
  onLogin: (username: string, password: string) => Promise<void>
}

export function LoginForm({ onLogin }: LoginFormProps) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitting(true)
    setError(null)

    try {
      await onLogin(username, password)
    } catch {
      setError('ההתחברות נכשלה. בדקו את שם המשתמש והסיסמה ונסו שוב.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="app-shell auth-shell">
      <section className="login-card" aria-labelledby="login-title">
        <div>
          <p className="app-eyebrow">שיקום מבנים</p>
          <h1 id="login-title">התחברות</h1>
        </div>
        <form className="login-form" onSubmit={submit}>
          <label>
            שם משתמש
            <input
              type="text"
              name="username"
              autoComplete="username"
              required
              value={username}
              disabled={submitting}
              onChange={(event) => {
                setUsername(event.target.value)
                setError(null)
              }}
            />
          </label>
          <label>
            סיסמה
            <input
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              disabled={submitting}
              onChange={(event) => {
                setPassword(event.target.value)
                setError(null)
              }}
            />
          </label>
          {error && (
            <p className="login-error" role="alert">
              {error}
            </p>
          )}
          <button
            className="login-form__submit"
            type="submit"
            disabled={submitting}
          >
            {submitting ? 'מתחברים…' : 'התחברות'}
          </button>
        </form>
      </section>
    </main>
  )
}
