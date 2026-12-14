import { useEffect, useRef, useState } from 'react'
import { ApiError, reportsApi } from './api/reports'
import { AppraisersPortal } from './components/AppraisersPortal'
import { LoginForm } from './components/LoginForm'
import { LocalAuthoritiesPortal } from './components/LocalAuthoritiesPortal'
import { NotificationCenter } from './components/NotificationCenter'
import { ReportDetails } from './components/ReportDetails'
import { ReportForm } from './components/ReportForm'
import { ReportsList } from './components/ReportsList'
import { SettlementProcesses } from './components/SettlementProcesses'
import { SystemHealth } from './components/SystemHealth'
import type { AuthenticatedUser } from './types/report'
import './App.css'

type SessionState = 'checking' | 'authenticated' | 'unauthenticated' | 'error'

type GenerationToast = {
  kind: 'running' | 'complete' | 'error'
  message: string
}

function App() {
  const [sessionState, setSessionState] = useState<SessionState>('checking')
  const [currentUser, setCurrentUser] = useState<AuthenticatedUser | null>(null)
  const [sessionError, setSessionError] = useState<string | null>(null)
  const [sessionCheckVersion, setSessionCheckVersion] = useState(0)
  const [loggingOut, setLoggingOut] = useState(false)
  const [logoutError, setLogoutError] = useState<string | null>(null)
  const [view, setView] = useState<
    | 'list'
    | 'create'
    | 'details'
    | 'notifications'
    | 'appraisers'
    | 'local-authorities'
    | 'settlement-processes'
    | 'system-health'
  >('list')
  const [selectedReportId, setSelectedReportId] = useState<number | null>(null)
  const [activeJobId, setActiveJobId] = useState<string | null>(null)
  const [bulkGenerationRunning, setBulkGenerationRunning] = useState(false)
  const [generationToast, setGenerationToast] =
    useState<GenerationToast | null>(null)
  const [reportsRefreshKey, setReportsRefreshKey] = useState(0)
  const bulkGenerationLock = useRef(false)

  useEffect(() => {
    const controller = new AbortController()

    async function restoreSession() {
      setSessionState('checking')
      setSessionError(null)
      try {
        const user = await reportsApi.getCurrentUser(controller.signal)
        if (!controller.signal.aborted) {
          setCurrentUser(user)
          setSessionState('authenticated')
        }
      } catch (error) {
        if (controller.signal.aborted) {
          return
        }
        setCurrentUser(null)
        if (error instanceof ApiError && error.status === 401) {
          setSessionState('unauthenticated')
        } else {
          setSessionError('לא ניתן לבדוק את מצב ההתחברות. נסו שוב.')
          setSessionState('error')
        }
      }
    }

    void restoreSession()
    return () => controller.abort()
  }, [sessionCheckVersion])

  function showList() {
    setView('list')
    setSelectedReportId(null)
  }

  async function login(username: string, password: string) {
    const user = await reportsApi.login(username, password)
    setCurrentUser(user)
    setSessionState('authenticated')
    setSessionError(null)
  }

  async function logout() {
    setLoggingOut(true)
    setLogoutError(null)
    try {
      await reportsApi.logout()
      setCurrentUser(null)
      setSessionState('unauthenticated')
      setView('list')
      setSelectedReportId(null)
    } catch {
      setLogoutError('ההתנתקות נכשלה. נסו שוב.')
    } finally {
      setLoggingOut(false)
    }
  }

  async function generatePackages(
    buildingIds: number[],
    settlementName?: string,
  ) {
    if (bulkGenerationLock.current) {
      return
    }

    bulkGenerationLock.current = true
    setBulkGenerationRunning(true)
    setGenerationToast({ kind: 'running', message: 'מפיק תיקים...' })

    if (buildingIds.length === 0) {
      setGenerationToast({
        kind: 'complete',
        message: 'ההפקה הושלמה – הופקו 0 תיקי חזרה לבית',
      })
      setBulkGenerationRunning(false)
      bulkGenerationLock.current = false
      return
    }

    try {
      const job = await reportsApi.createReturnHomePackageJob(
        buildingIds,
        settlementName,
      )
      setActiveJobId(job.jobId)
    } catch (error) {
      setGenerationToast({
        kind: 'error',
        message:
          error instanceof Error
            ? error.message
            : 'לא ניתן להתחיל את הפקת התיקים.',
      })
      setBulkGenerationRunning(false)
      bulkGenerationLock.current = false
    }
  }

  useEffect(() => {
    if (!activeJobId) {
      return
    }

    let cancelled = false
    let timeoutId: number | undefined

    async function checkJobStatus() {
      try {
        const job = await reportsApi.getReturnHomePackageJob(activeJobId)
        if (cancelled) {
          return
        }

        if (job.status === 'COMPLETED' || job.status === 'FAILED') {
          setGenerationToast({
            kind: 'complete',
            message: `ההפקה הושלמה – הופקו ${job.succeeded} תיקי חזרה לבית`,
          })
          setActiveJobId(null)
          setBulkGenerationRunning(false)
          setReportsRefreshKey((current) => current + 1)
          bulkGenerationLock.current = false
          return
        }
      } catch (error) {
        if (!cancelled) {
          console.error('Could not retrieve Return Home Package job status', error)
        }
      }

      if (!cancelled) {
        timeoutId = window.setTimeout(() => {
          void checkJobStatus()
        }, 1000)
      }
    }

    void checkJobStatus()

    return () => {
      cancelled = true
      if (timeoutId !== undefined) {
        window.clearTimeout(timeoutId)
      }
    }
  }, [activeJobId])

  useEffect(() => {
    if (!generationToast || generationToast.kind === 'running') {
      return
    }

    const timeoutId = window.setTimeout(() => {
      setGenerationToast(null)
    }, 5000)
    return () => window.clearTimeout(timeoutId)
  }, [generationToast])

  if (sessionState === 'checking') {
    return (
      <main className="app-shell auth-shell">
        <p className="session-loading" role="status">
          בודק את מצב ההתחברות…
        </p>
      </main>
    )
  }

  if (sessionState === 'error') {
    return (
      <main className="app-shell auth-shell">
        <section className="login-card">
          <p className="session-error" role="alert">
            {sessionError}
          </p>
          <button
            className="app-navigation__button"
            type="button"
            onClick={() => setSessionCheckVersion((version) => version + 1)}
          >
            נסו שוב
          </button>
        </section>
      </main>
    )
  }

  if (sessionState === 'unauthenticated' || currentUser === null) {
    return <LoginForm onLogin={login} />
  }

  return (
    <main className="app-shell">
      <header className="app-header">
        <div className="app-heading">
          <p className="app-eyebrow">מוכנות לשיקום</p>
          <h1>מערכת שיקום מבנים</h1>
        </div>
        <nav className="app-navigation" aria-label="ניווט ראשי">
          <button
            type="button"
            className={view === 'list' ? 'app-navigation__button is-active' : 'app-navigation__button'}
            onClick={showList}
          >
            רשימת מבנים
          </button>
          <button
            type="button"
            className={
              view === 'create'
                ? 'app-navigation__button is-active'
                : 'app-navigation__button'
            }
            onClick={() => setView('create')}
          >
            יצירת דיווח
          </button>
          {(currentUser.role === 'MINISTRY' ||
            currentUser.role === 'APPRAISER') && (
            <button
              type="button"
              className={
                view === 'appraisers'
                  ? 'app-navigation__button is-active'
                  : 'app-navigation__button'
              }
              onClick={() => setView('appraisers')}
            >
              פורטל שמאים
            </button>
          )}
          {(currentUser.role === 'MINISTRY' ||
            currentUser.role === 'MUNICIPALITY') && (
            <button
              type="button"
              className={
                view === 'local-authorities'
                  ? 'app-navigation__button is-active'
                  : 'app-navigation__button'
              }
              onClick={() => setView('local-authorities')}
            >
              פורטל רשויות מקומיות
            </button>
          )}
          <button
            type="button"
            className={
              view === 'notifications'
                ? 'app-navigation__button is-active'
                : 'app-navigation__button'
            }
            onClick={() => setView('notifications')}
          >
            מרכז הודעות
          </button>
          <button
            type="button"
            className={
              view === 'settlement-processes'
                ? 'app-navigation__button is-active'
                : 'app-navigation__button'
            }
            onClick={() => setView('settlement-processes')}
          >
            Settlement Processes
          </button>
          <button
            type="button"
            className={
              view === 'system-health'
                ? 'app-navigation__button is-active'
                : 'app-navigation__button'
            }
            onClick={() => setView('system-health')}
          >
            System Health
          </button>
          {selectedReportId !== null && (
            <button
              type="button"
              className={
                view === 'details'
                  ? 'app-navigation__button is-active'
                  : 'app-navigation__button'
              }
              aria-label={`פרטי דיווח עבור מבנה ${selectedReportId}`}
              onClick={() => setView('details')}
            >
              פרטי דיווח
            </button>
          )}
          <div className="app-session">
            <span>{currentUser.fullName}</span>
            <button
              className="app-session__logout"
              type="button"
              disabled={loggingOut}
              onClick={() => void logout()}
            >
              {loggingOut ? 'מתנתק…' : 'התנתקות'}
            </button>
          </div>
        </nav>
      </header>
      <div className="app-content">
        {logoutError && (
          <p className="session-error" role="alert">
            {logoutError}
          </p>
        )}
        {view === 'list' && (
          <ReportsList
            bulkGenerationRunning={bulkGenerationRunning}
            onGeneratePackages={(buildingIds, settlementName) => {
              void generatePackages(buildingIds, settlementName)
            }}
            onSelect={(reportId) => {
              setSelectedReportId(reportId)
              setView('details')
            }}
            refreshKey={reportsRefreshKey}
          />
        )}
        {view === 'create' && <ReportForm onCreated={showList} />}
        {view === 'appraisers' &&
          (currentUser.role === 'MINISTRY' ||
            currentUser.role === 'APPRAISER') && (
            <AppraisersPortal />
          )}
        {view === 'local-authorities' &&
          (currentUser.role === 'MINISTRY' ||
            currentUser.role === 'MUNICIPALITY') && (
            <LocalAuthoritiesPortal />
          )}
        {view === 'notifications' && <NotificationCenter />}
        {view === 'settlement-processes' && <SettlementProcesses />}
        {view === 'system-health' && <SystemHealth />}
        {view === 'details' && selectedReportId !== null && (
          <ReportDetails
            reportId={selectedReportId}
            role={currentUser.role}
            onUpdated={showList}
          />
        )}
      </div>
      {generationToast && (
        <div className="generation-toast" role="status" aria-live="polite">
          {generationToast.message}
        </div>
      )}
    </main>
  )
}

export default App
