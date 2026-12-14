import { useEffect, useState } from 'react'
import {
  reportsApi,
  type NotificationMode,
  type NotificationRecord,
} from '../api/reports'
import './NotificationCenter.css'

export function NotificationCenter() {
  const [notifications, setNotifications] = useState<
    NotificationRecord[] | null
  >(null)
  const [error, setError] = useState<string | null>(null)
  const [notificationMode, setNotificationMode] =
    useState<NotificationMode>('SUCCESS')
  const [modeError, setModeError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    async function loadNotifications() {
      try {
        const records = await reportsApi.listNotifications(controller.signal)
        setNotifications(records)
        const modeResponse =
          await reportsApi.getNotificationMode(controller.signal)
        setNotificationMode(modeResponse.mode)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }

        setError(
          err instanceof Error
            ? err.message
            : 'An unexpected error occurred while loading notifications.',
        )
      }
    }

    void loadNotifications()

    return () => controller.abort()
  }, [])

  async function changeNotificationMode(mode: NotificationMode) {
    setModeError(null)
    try {
      const response = await reportsApi.updateNotificationMode(mode)
      setNotificationMode(response.mode)
    } catch (err) {
      setModeError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred while changing the server mode.',
      )
    }
  }

  function renderNotificationModeSelector() {
    return (
      <div className="notification-mode">
        <label htmlFor="notification-mode">Notification Server Mode</label>
        <select
          id="notification-mode"
          value={notificationMode}
          onChange={(event) =>
            void changeNotificationMode(
              event.target.value as NotificationMode,
            )
          }
        >
          <option value="SUCCESS">Success</option>
          <option value="ALWAYS_FAIL">Always Fail</option>
          <option value="FAIL_FIRST_ATTEMPT">Fail First Attempt</option>
          <option value="RANDOM_FAILURE">Random Failure (30%)</option>
          <option value="RESPONSE_LOST_TIMEOUT">
            Response Lost (Timeout)
          </option>
        </select>
        {modeError && (
          <p className="notification-mode__error" role="alert">
            {modeError}
          </p>
        )}
      </div>
    )
  }

  if (error) {
    return (
      <section className="notification-center">
        <h2 className="notification-center__title">מרכז הודעות</h2>
        {renderNotificationModeSelector()}
        <p className="notification-center__state notification-center__state--error" role="alert">
          Error loading notifications: {error}
        </p>
      </section>
    )
  }

  if (notifications === null) {
    return (
      <section className="notification-center">
        <h2 className="notification-center__title">מרכז הודעות</h2>
        {renderNotificationModeSelector()}
        <p className="notification-center__state" role="status">
          Loading notifications...
        </p>
      </section>
    )
  }

  return (
    <section className="notification-center">
      <h2 className="notification-center__title">מרכז הודעות</h2>
      {renderNotificationModeSelector()}
      {notifications.length === 0 ? (
        <p className="notification-center__state">
          No notifications have been recorded.
        </p>
      ) : (
        <div className="notification-center__table-wrapper">
          <table>
            <thead>
              <tr>
                <th scope="col">Message ID</th>
                <th scope="col">Building ID</th>
                <th scope="col">Idempotency Key</th>
                <th scope="col">כתובת המבנה</th>
                <th scope="col">כתובת המייל</th>
                <th scope="col">Subject</th>
                <th scope="col">Date &amp; Time</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {notifications.map((notification) => (
                <tr key={notification.messageId}>
                  <td>{notification.messageId}</td>
                  <td>{notification.buildingId}</td>
                  <td>{notification.idempotencyKey}</td>
                  <td>{notification.buildingAddress ?? '—'}</td>
                  <td>{notification.email}</td>
                  <td>{notification.subject}</td>
                  <td>
                    {notification.date} {notification.time}
                  </td>
                  <td>{notification.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
