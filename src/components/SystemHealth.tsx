// SYSTEM HEALTH - NEW FILE: overall picture of the system, computed by the
// server from the data the system already collects. Refreshed every few
// seconds while the screen is open.
import { useEffect, useState } from 'react'
import { reportsApi, type SystemHealth as SystemHealthData } from '../api/reports'
import './SystemHealth.css'

const REFRESH_INTERVAL_MS = 5000

function formatDuration(seconds: number | null): string {
  if (seconds === null) {
    return '—'
  }
  if (seconds < 60) {
    return `${seconds.toFixed(1)} sec`
  }
  const minutes = Math.floor(seconds / 60)
  const remainingSeconds = Math.round(seconds % 60)
  return `${minutes} min ${remainingSeconds} sec`
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="system-health__metric">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

export function SystemHealth() {
  const [health, setHealth] = useState<SystemHealthData | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let timeoutId: number | undefined

    async function loadHealth() {
      try {
        setHealth(await reportsApi.getSystemHealth(controller.signal))
        setError(null)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setError(
          err instanceof Error
            ? err.message
            : 'An unexpected error occurred while loading the metrics.',
        )
      }
      if (!controller.signal.aborted) {
        timeoutId = window.setTimeout(() => {
          void loadHealth()
        }, REFRESH_INTERVAL_MS)
      }
    }

    void loadHealth()
    return () => {
      controller.abort()
      if (timeoutId !== undefined) {
        window.clearTimeout(timeoutId)
      }
    }
  }, [])

  return (
    <section className="system-health">
      <h2 className="system-health__title">System Health</h2>
      {error && health === null ? (
        <p
          className="system-health__state system-health__state--error"
          role="alert"
        >
          Error loading metrics: {error}
        </p>
      ) : health === null ? (
        <p className="system-health__state" role="status">
          Loading metrics...
        </p>
      ) : (
        <div className="system-health__groups">
          <section className="system-health__group">
            <h3>Settlement Processes</h3>
            <dl>
              <Metric
                label="Completed"
                value={health.settlementProcesses.completed}
              />
              <Metric
                label="Processing"
                value={health.settlementProcesses.processing}
              />
            </dl>
          </section>
          <section className="system-health__group">
            <h3>Notifications</h3>
            <dl>
              <Metric
                label="Successful"
                value={health.notifications.successful}
              />
              <Metric label="Failed" value={health.notifications.failed} />
              <Metric
                label="Retry Count"
                value={health.notifications.retryCount}
              />
            </dl>
          </section>
          <section className="system-health__group">
            <h3>Performance</h3>
            <dl>
              <Metric
                label="Average Settlement Duration"
                value={formatDuration(
                  health.performance.averageSettlementDurationSeconds,
                )}
              />
            </dl>
          </section>
        </div>
      )}
    </section>
  )
}
