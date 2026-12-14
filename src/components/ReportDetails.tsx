import { useEffect, useRef, useState, type FormEvent } from 'react'
import { reportsApi } from '../api/reports'
import {
  getReportStatusLabel,
  REPORT_STATUS_ORDER,
  type AppraiserAssessment,
  type BuildingActivity,
  type DamageReport,
  type LocalAuthorityApproval,
  type ReportStatus,
  type UserRole,
} from '../types/report'
import './ReportDetails.css'

// WAITING_FOR_VALIDATION: the statuses a report can move to (forward only;
// skipping a status is allowed)
function getLaterStatuses(status: ReportStatus): ReportStatus[] {
  return REPORT_STATUS_ORDER.slice(REPORT_STATUS_ORDER.indexOf(status) + 1)
}

interface ReportDetailsProps {
  reportId: number
  role: UserRole | null
  onUpdated: (report: DamageReport) => void
}

type ReadinessFields = Omit<
  Pick<
    DamageReport,
    | 'hasDamagePhotos'
    | 'hasEngineerReport'
    | 'eligibilityChecked'
    | 'apartmentCount'
    | 'hasSocialApproval'
  >,
  'apartmentCount'
> & {
  apartmentCount: string
}

function formatActivityTimestamp(timestamp: string): string {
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

function getActivityAction(activity: BuildingActivity): string {
  switch (activity.action) {
    case 'Appraiser assessment updated':
      return 'הערכת שמאי עודכנה'
    case 'Municipal approval updated': {
      const authorityApproved = activity.details?.authorityApproved
      if (typeof authorityApproved !== 'boolean') {
        return 'אישור הרשות המקומית עודכן'
      }

      return authorityApproved
        ? 'אישור הרשות המקומית – אושר'
        : 'אישור הרשות המקומית – נדחה'
    }
    case 'Budget request created':
      return 'נוצרה בקשת תקציב'
    default:
      return 'פעילות אחרת'
  }
}

export function ReportDetails({
  reportId,
  role,
  onUpdated,
}: ReportDetailsProps) {
  const canViewAppraiserAssessment =
    role === 'MINISTRY' || role === 'APPRAISER'
  const canViewLocalAuthorityApproval =
    role === 'MINISTRY' || role === 'MUNICIPALITY'
  const canCreateBudgetRequest = role === 'MINISTRY'
  const [report, setReport] = useState<DamageReport | null>(null)
  const [appraiserAssessment, setAppraiserAssessment] =
    useState<AppraiserAssessment | null>(null)
  const [appraiserAssessmentLoading, setAppraiserAssessmentLoading] =
    useState(true)
  const [appraiserAssessmentError, setAppraiserAssessmentError] =
    useState(false)
  const [localAuthorityApproval, setLocalAuthorityApproval] =
    useState<LocalAuthorityApproval | null>(null)
  const [localAuthorityApprovalLoading, setLocalAuthorityApprovalLoading] =
    useState(true)
  const [localAuthorityApprovalError, setLocalAuthorityApprovalError] =
    useState(false)
  const [loading, setLoading] = useState(true)
  const [updating, setUpdating] = useState(false)
  const [savingReadiness, setSavingReadiness] = useState(false)
  const [familyEmail, setFamilyEmail] = useState('')
  const [savingFamilyEmail, setSavingFamilyEmail] = useState(false)
  const [familyEmailError, setFamilyEmailError] = useState<string | null>(null)
  const [familyEmailSaved, setFamilyEmailSaved] = useState(false)
  const [creatingBudgetRequest, setCreatingBudgetRequest] = useState(false)
  const [budgetRequestId, setBudgetRequestId] = useState<number | null>(null)
  const [budgetRequestError, setBudgetRequestError] = useState<string | null>(
    null,
  )
  const [activityHistory, setActivityHistory] = useState<BuildingActivity[]>([])
  const [activityHistoryLoading, setActivityHistoryLoading] = useState(true)
  const [activityHistoryError, setActivityHistoryError] = useState<string | null>(
    null,
  )
  const [activityRefreshKey, setActivityRefreshKey] = useState(0)
  const [readinessFields, setReadinessFields] =
    useState<ReadinessFields | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saveSuccess, setSaveSuccess] = useState(false)
  const budgetRequestSubmissionInProgress = useRef(false)

  useEffect(() => {
    const controller = new AbortController()

    async function loadReport() {
      setLoading(true)
      setReport(null)
      setReadinessFields(null)
      setFamilyEmail('')
      setError(null)
      setFamilyEmailError(null)
      setFamilyEmailSaved(false)
      setSaveSuccess(false)
      setBudgetRequestId(null)
      setBudgetRequestError(null)

      try {
        const data = await reportsApi.get(reportId, controller.signal)
        setReport(data)
        setFamilyEmail(data.familyEmail ?? '')
        setReadinessFields({
          hasDamagePhotos: data.hasDamagePhotos,
          hasEngineerReport: data.hasEngineerReport,
          eligibilityChecked: data.eligibilityChecked,
          apartmentCount: String(data.apartmentCount),
          hasSocialApproval: data.hasSocialApproval,
        })
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }

        setError(
          err instanceof Error
            ? err.message
            : 'An unexpected error occurred while loading the report.',
        )
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      }
    }

    void loadReport()

    return () => controller.abort()
  }, [reportId])

  useEffect(() => {
    const controller = new AbortController()

    async function loadActivityHistory() {
      setActivityHistory([])
      setActivityHistoryLoading(true)
      setActivityHistoryError(null)
      try {
        const history = await reportsApi.getBuildingActivity(
          reportId,
          controller.signal,
        )
        setActivityHistory(history)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setActivityHistoryError(
          'לא ניתן לטעון את היסטוריית הפעולות. נסו שוב.',
        )
      } finally {
        if (!controller.signal.aborted) {
          setActivityHistoryLoading(false)
        }
      }
    }

    void loadActivityHistory()
    return () => controller.abort()
  }, [reportId, activityRefreshKey])

  useEffect(() => {
    const controller = new AbortController()

    async function loadLocalAuthorityApproval() {
      setLocalAuthorityApproval(null)
      if (!canViewLocalAuthorityApproval) {
        setLocalAuthorityApprovalLoading(false)
        setLocalAuthorityApprovalError(false)
        return
      }

      setLocalAuthorityApprovalLoading(true)
      setLocalAuthorityApprovalError(false)

      try {
        const approval = await reportsApi.getLocalAuthorityApproval(
          reportId,
          controller.signal,
        )
        setLocalAuthorityApproval(approval)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setLocalAuthorityApprovalError(true)
      } finally {
        if (!controller.signal.aborted) {
          setLocalAuthorityApprovalLoading(false)
        }
      }
    }

    void loadLocalAuthorityApproval()
    return () => controller.abort()
  }, [reportId, canViewLocalAuthorityApproval])

  useEffect(() => {
    const controller = new AbortController()

    async function loadAppraiserAssessment() {
      setAppraiserAssessment(null)
      if (!canViewAppraiserAssessment) {
        setAppraiserAssessmentLoading(false)
        setAppraiserAssessmentError(false)
        return
      }

      setAppraiserAssessmentLoading(true)
      setAppraiserAssessmentError(false)

      try {
        const assessment = await reportsApi.getAppraiserAssessment(
          reportId,
          controller.signal,
        )
        setAppraiserAssessment(assessment)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setAppraiserAssessmentError(true)
      } finally {
        if (!controller.signal.aborted) {
          setAppraiserAssessmentLoading(false)
        }
      }
    }

    void loadAppraiserAssessment()
    return () => controller.abort()
  }, [reportId, canViewAppraiserAssessment])

  // WAITING_FOR_VALIDATION: forward only (skipping a status is allowed)
  async function updateStatus(nextStatus: ReportStatus) {
    if (!report || !getLaterStatuses(report.status).includes(nextStatus)) {
      return
    }
    setUpdating(true)
    setError(null)

    try {
      const updatedReport = await reportsApi.updateStatus(reportId, nextStatus)
      setReport(updatedReport)
      onUpdated(updatedReport)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred while updating the report.',
      )
    } finally {
      setUpdating(false)
    }
  }

  async function saveFamilyEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSavingFamilyEmail(true)
    setFamilyEmailError(null)
    setFamilyEmailSaved(false)

    try {
      const updatedReport = await reportsApi.updateFamilyEmail(
        reportId,
        familyEmail.trim(),
      )
      setReport(updatedReport)
      setFamilyEmail(updatedReport.familyEmail ?? '')
      setFamilyEmailSaved(true)
    } catch (err) {
      setFamilyEmailError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred while saving the family email.',
      )
    } finally {
      setSavingFamilyEmail(false)
    }
  }

  async function createBudgetRequest() {
    if (
      budgetRequestSubmissionInProgress.current ||
      budgetRequestId !== null ||
      report?.budgetRequestExists
    ) {
      return
    }

    budgetRequestSubmissionInProgress.current = true
    setCreatingBudgetRequest(true)
    setBudgetRequestError(null)

    try {
      const createdRequest = await reportsApi.createBudgetRequest(reportId)
      setBudgetRequestId(createdRequest.id)
      setActivityRefreshKey((key) => key + 1)
    } catch (err) {
      setBudgetRequestError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred while creating the budget request.',
      )
    } finally {
      budgetRequestSubmissionInProgress.current = false
      setCreatingBudgetRequest(false)
    }
  }

  async function saveReadiness() {
    if (!readinessFields) {
      return
    }

    const apartmentCount = Number(readinessFields.apartmentCount)
    if (
      readinessFields.apartmentCount.trim() === '' ||
      !Number.isInteger(apartmentCount) ||
      apartmentCount < 0
    ) {
      setError('Apartment count must be a non-negative integer.')
      return
    }

    setSavingReadiness(true)
    setError(null)
    setSaveSuccess(false)

    try {
      const updatedReport = await reportsApi.updateReadiness(reportId, {
        ...readinessFields,
        apartmentCount,
      })
      setReport(updatedReport)
      setReadinessFields({
        hasDamagePhotos: updatedReport.hasDamagePhotos,
        hasEngineerReport: updatedReport.hasEngineerReport,
        eligibilityChecked: updatedReport.eligibilityChecked,
        apartmentCount: String(updatedReport.apartmentCount),
        hasSocialApproval: updatedReport.hasSocialApproval,
      })
      setSaveSuccess(true)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'An unexpected error occurred while saving readiness details.',
      )
    } finally {
      setSavingReadiness(false)
    }
  }

  if (loading) {
    return <p className="report-state report-state--loading">Loading report...</p>
  }

  if (error && !report) {
    return (
      <p className="report-state report-state--error" role="alert">
        Error loading report: {error}
      </p>
    )
  }

  if (!report || !readinessFields) {
    return null
  }

  const {
    rehabilitationReady,
    socialApprovalRequired,
    readyForBudgetRelease,
  } = report

  return (
    <section className="report-details-card">
      <header className="report-details-header">
        <div>
          <p className="report-details-eyebrow">Report overview</p>
          <h2>Report details</h2>
        </div>
      </header>

      <dl className="report-details-grid">
        <div className="report-detail">
          <dt>מזהה פנייה</dt>
          <dd>{report.id}</dd>
        </div>
        <div className="report-detail">
          <dt>שם המדווח</dt>
          <dd>{report.reporterName}</dd>
        </div>
        <div className="report-detail">
          <dt>כתובת</dt>
          <dd>{report.address}</dd>
        </div>
        <div className="report-detail report-detail--wide">
          <dt>Family Email</dt>
          <dd>
            <form className="family-email-form" onSubmit={saveFamilyEmail}>
              <input
                type="email"
                autoComplete="email"
                aria-label="Family Email"
                required
                value={familyEmail}
                disabled={savingFamilyEmail}
                onChange={(event) => {
                  setFamilyEmail(event.target.value)
                  setFamilyEmailError(null)
                  setFamilyEmailSaved(false)
                }}
              />
              <button
                className="readiness-save-button"
                type="submit"
                disabled={savingFamilyEmail}
              >
                {savingFamilyEmail ? 'Saving...' : 'Save Family Email'}
              </button>
            </form>
            {familyEmailSaved && (
              <p className="readiness-success" role="status">
                Family Email saved successfully.
              </p>
            )}
            {familyEmailError && (
              <p className="readiness-error" role="alert">
                Error saving Family Email: {familyEmailError}
              </p>
            )}
          </dd>
        </div>
        <div className="report-detail">
          <dt>סוג נזק</dt>
          <dd>{report.damageType}</dd>
        </div>
        <div className="report-detail report-detail--wide">
          <dt>תיאור הנזק</dt>
          <dd>{report.description}</dd>
        </div>
        <div className="report-detail">
          <dt>סטטוס נוכחי</dt>
          <dd>
            {getLaterStatuses(report.status).length > 0 ? (
              <select
                className="report-status-select"
                aria-label="סטטוס נוכחי"
                value={report.status}
                disabled={updating || savingReadiness}
                onChange={(event) => {
                  const nextStatus = getLaterStatuses(report.status).find(
                    (status) => status === event.target.value,
                  )
                  if (nextStatus) {
                    void updateStatus(nextStatus)
                  }
                }}
              >
                <option value={report.status}>
                  {getReportStatusLabel(report.status)}
                </option>
                {getLaterStatuses(report.status).map((status) => (
                  <option key={status} value={status}>
                    {getReportStatusLabel(status)}
                  </option>
                ))}
              </select>
            ) : (
              <span
                className={`report-status report-status--${report.status.toLowerCase()}`}
              >
                {getReportStatusLabel(report.status)}
              </span>
            )}
          </dd>
        </div>
      </dl>

      <section className="readiness-panel">
        <header className="readiness-panel-header">
          <div>
            <p className="report-details-eyebrow">Rehabilitation</p>
            <h3>Readiness information</h3>
          </div>
          <p
            className={`readiness-indicator ${
              rehabilitationReady ? 'is-ready' : 'is-incomplete'
            }`}
          >
            {rehabilitationReady
              ? 'ניתן להתחיל שיקום'
              : 'חסר מידע להתחלת שיקום'}
          </p>
        </header>

        <div className="readiness-fields">
          <label className="readiness-checkbox">
            <input
              type="checkbox"
              checked={readinessFields.hasDamagePhotos}
              disabled={savingReadiness || updating}
              onChange={(event) => {
                setReadinessFields({
                  ...readinessFields,
                  hasDamagePhotos: event.target.checked,
                })
                setError(null)
                setSaveSuccess(false)
              }}
            />
            <span>Has damage photos</span>
          </label>
          <label className="readiness-checkbox">
            <input
              type="checkbox"
              checked={readinessFields.hasEngineerReport}
              disabled={savingReadiness || updating}
              onChange={(event) => {
                setReadinessFields({
                  ...readinessFields,
                  hasEngineerReport: event.target.checked,
                })
                setError(null)
                setSaveSuccess(false)
              }}
            />
            <span>Has engineer report</span>
          </label>
          <label className="readiness-checkbox">
            <input
              type="checkbox"
              checked={readinessFields.eligibilityChecked}
              disabled={savingReadiness || updating}
              onChange={(event) => {
                setReadinessFields({
                  ...readinessFields,
                  eligibilityChecked: event.target.checked,
                })
                setError(null)
                setSaveSuccess(false)
              }}
            />
            <span>Eligibility checked</span>
          </label>
          <label className="readiness-checkbox">
            <input
              type="checkbox"
              checked={readinessFields.hasSocialApproval}
              disabled={savingReadiness || updating}
              onChange={(event) => {
                setReadinessFields({
                  ...readinessFields,
                  hasSocialApproval: event.target.checked,
                })
                setError(null)
                setSaveSuccess(false)
              }}
            />
            <span>אישור חברתי</span>
          </label>
        </div>

        <label className="apartment-count-field">
          <span>Apartment count</span>
          <input
            type="number"
            min="0"
            step="1"
            value={readinessFields.apartmentCount}
            disabled={savingReadiness || updating}
            onChange={(event) => {
              setReadinessFields({
                ...readinessFields,
                apartmentCount: event.target.value,
              })
              setError(null)
              setSaveSuccess(false)
            }}
          />
        </label>

        <div className="readiness-actions">
          <button
            className="readiness-save-button"
            type="button"
            disabled={savingReadiness || updating}
            onClick={() => void saveReadiness()}
          >
            {savingReadiness ? 'Saving...' : 'Save'}
          </button>
          {saveSuccess && (
            <p className="readiness-success" role="status">
              Readiness details saved successfully.
            </p>
          )}
          {error && (
            <p className="readiness-error" role="alert">
              Error updating report: {error}
            </p>
          )}
        </div>
      </section>
      <div className="readiness-actions">
        {socialApprovalRequired && (
          <p className="readiness-indicator is-incomplete" role="note">
            נדרש אישור חברתי לפני פתיחת בקשת תקציב בבניין עם יותר מ-24 דירות.
          </p>
        )}
        {!rehabilitationReady && (
          <p className="readiness-indicator is-incomplete" role="note">
            יש להשלים את כל המידע הנדרש לפני פתיחת בקשת תקציב.
          </p>
        )}
        {canCreateBudgetRequest && (
          <button
            className="budget-request-button"
            type="button"
            aria-busy={creatingBudgetRequest}
            disabled={
              !readyForBudgetRelease ||
              creatingBudgetRequest ||
              budgetRequestId !== null ||
              report.budgetRequestExists
            }
            onClick={() => void createBudgetRequest()}
          >
            פתח בקשת תקציב
          </button>
        )}
        {(budgetRequestId !== null || report.budgetRequestExists) && (
          <p className="readiness-success" role="status">
            כבר קיימת בקשת תקציב עבור מבנה זה.
          </p>
        )}
        {budgetRequestError && (
          <p className="readiness-error" role="alert">
            שגיאה ביצירת בקשת תקציב: {budgetRequestError}
          </p>
        )}
      </div>
      {canViewAppraiserAssessment && (
        <section className="readiness-panel appraiser-assessment-panel">
        <header className="readiness-panel-header">
          <div>
            <h3>הערכת שמאי</h3>
          </div>
        </header>
        {appraiserAssessmentLoading && (
          <p role="status">טוען הערכת שמאי...</p>
        )}
        {appraiserAssessmentError && (
          <p className="readiness-error" role="alert">
            לא ניתן לטעון את הערכת השמאי.
          </p>
        )}
        {!appraiserAssessmentLoading &&
          !appraiserAssessmentError &&
          (appraiserAssessment ? (
            <dl className="report-details-grid">
              <div className="report-detail">
                <dt>דרגת נזק</dt>
                <dd>
                  {appraiserAssessment.severity === 'MINOR'
                    ? 'קל'
                    : appraiserAssessment.severity === 'MODERATE'
                      ? 'בינוני'
                      : 'חמור'}
                </dd>
              </div>
              <div className="report-detail report-detail--wide">
                <dt>הערות שמאי</dt>
                <dd>{appraiserAssessment.comments || 'לא נמסרו הערות'}</dd>
              </div>
              <div className="report-detail">
                <dt>תאריך בדיקה</dt>
                <dd>{appraiserAssessment.inspectionDate}</dd>
              </div>
              <div className="report-detail">
                <dt>נדרשת בדיקה חוזרת</dt>
                <dd>{appraiserAssessment.followUpRequired ? 'כן' : 'לא'}</dd>
              </div>
            </dl>
          ) : (
            <p>טרם הוזנה הערכת שמאי עבור מבנה זה.</p>
          ))}
        </section>
      )}
      {canViewLocalAuthorityApproval && (
        <section className="readiness-panel local-authority-approval-panel">
        <header className="readiness-panel-header">
          <div>
            <h3>אישור רשות מקומית</h3>
          </div>
        </header>
        {localAuthorityApprovalLoading && (
          <p role="status">טוען אישור רשות מקומית...</p>
        )}
        {localAuthorityApprovalError && (
          <p className="readiness-error" role="alert">
            לא ניתן לטעון את אישור הרשות המקומית.
          </p>
        )}
        {!localAuthorityApprovalLoading &&
          !localAuthorityApprovalError &&
          (localAuthorityApproval ? (
            <dl className="report-details-grid">
              <div className="report-detail">
                <dt>אספקת מים תקינה</dt>
                <dd>
                  {localAuthorityApproval.waterSupplyOperational ? 'כן' : 'לא'}
                </dd>
              </div>
              <div className="report-detail">
                <dt>אספקת חשמל תקינה</dt>
                <dd>
                  {localAuthorityApproval.electricitySupplyOperational
                    ? 'כן'
                    : 'לא'}
                </dd>
              </div>
              <div className="report-detail">
                <dt>דרכי גישה פתוחות</dt>
                <dd>{localAuthorityApproval.accessRoadsOpen ? 'כן' : 'לא'}</dd>
              </div>
              <div className="report-detail">
                <dt>מפגעים סביבתיים פונו</dt>
                <dd>
                  {localAuthorityApproval.environmentalHazardsCleared
                    ? 'כן'
                    : 'לא'}
                </dd>
              </div>
              <div className="report-detail report-detail--wide">
                <dt>הערות הרשות המקומית</dt>
                <dd>
                  {localAuthorityApproval.comments || 'לא נמסרו הערות'}
                </dd>
              </div>
              <div className="report-detail">
                <dt>אישור רשות מקומית</dt>
                <dd>
                  {localAuthorityApproval.authorityApproved ? 'כן' : 'לא'}
                </dd>
              </div>
            </dl>
          ) : (
            <p>טרם הוזן אישור רשות מקומית עבור מבנה זה.</p>
          ))}
        </section>
      )}
      <section className="readiness-panel activity-history-panel">
          <header className="readiness-panel-header">
            <div>
              <h3>היסטוריית פעולות</h3>
            </div>
          </header>
          {activityHistoryLoading && (
            <p role="status">טוען את היסטוריית הפעולות…</p>
          )}
          {activityHistoryError && (
            <p className="readiness-error" role="alert">
              {activityHistoryError}
            </p>
          )}
          {!activityHistoryLoading &&
            !activityHistoryError &&
            (activityHistory.length > 0 ? (
              <ul className="activity-history-list">
                {activityHistory.map((activity) => (
                  <li className="activity-history-item" key={activity.id}>
                    <time
                      className="activity-history-item__time"
                      dateTime={
                        activity.timestamp.includes('T')
                          ? activity.timestamp
                          : `${activity.timestamp.replace(' ', 'T')}Z`
                      }
                    >
                      {formatActivityTimestamp(activity.timestamp)}
                    </time>
                    <span className="activity-history-item__user">
                      {activity.userName}
                    </span>
                    <span className="activity-history-item__action">
                      {getActivityAction(activity)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p>לא נרשמו פעולות עבור המבנה הזה.</p>
            ))}
      </section>
    </section>
  )
}
