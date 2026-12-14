// SETTLEMENT PROCESSES - NEW FILE: list of every run of
// "generate occupancy packages for a settlement", newest first.
import { useEffect, useState } from 'react'
import { reportsApi, type SettlementProcess } from '../api/reports'
import './SettlementProcesses.css'

function formatTimestamp(timestamp: string | null): string {
  if (timestamp === null) {
    return '—'
  }
  const isoTimestamp = timestamp.includes('T')
    ? timestamp
    : `${timestamp.replace(' ', 'T')}Z`
  const date = new Date(isoTimestamp)
  return Number.isNaN(date.getTime())
    ? timestamp
    : new Intl.DateTimeFormat('he-IL', {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

export function SettlementProcesses() {
  const [processes, setProcesses] = useState<SettlementProcess[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let timeoutId: number | undefined
    let loadedOnce = false

    async function loadProcesses() {
      let hasProcessing: boolean
      try {
        const records = await reportsApi.listSettlementProcesses(
          controller.signal,
        )
        loadedOnce = true
        setProcesses(records)
        setError(null)
        hasProcessing = records.some(
          (process) => process.status === 'PROCESSING',
        )
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        if (!loadedOnce) {
          setError(
            err instanceof Error
              ? err.message
              : 'An unexpected error occurred while loading the processes.',
          )
          return
        }
        // A refresh failed: keep the table shown and try again.
        hasProcessing = true
      }

      // Refresh automatically while a process is still running.
      if (hasProcessing && !controller.signal.aborted) {
        timeoutId = window.setTimeout(() => {
          void loadProcesses()
        }, 2000)
      }
    }

    void loadProcesses()
    return () => {
      controller.abort()
      if (timeoutId !== undefined) {
        window.clearTimeout(timeoutId)
      }
    }
  }, [])

  return (
    <section className="settlement-processes">
      <h2 className="settlement-processes__title">Settlement Processes</h2>
      {error ? (
        <p
          className="settlement-processes__state settlement-processes__state--error"
          role="alert"
        >
          Error loading processes: {error}
        </p>
      ) : processes === null ? (
        <p className="settlement-processes__state" role="status">
          Loading processes...
        </p>
      ) : processes.length === 0 ? (
        <p className="settlement-processes__state">
          No processes have been recorded.
        </p>
      ) : (
        <div className="settlement-processes__table-wrapper">
          <table>
            <thead>
              <tr>
                <th scope="col">Settlement</th>
                <th scope="col">Started By</th>
                <th scope="col">Started At</th>
                <th scope="col">Completed At</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {processes.map((process) => (
                <tr key={process.id}>
                  <td>{process.settlementName}</td>
                  <td>{process.startedBy}</td>
                  <td>{formatTimestamp(process.startedAt)}</td>
                  <td>{formatTimestamp(process.completedAt)}</td>
                  <td>{process.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
