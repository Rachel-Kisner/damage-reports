import { Fragment, useEffect, useState, type FormEvent } from 'react'
import { reportsApi } from '../api/reports'
import type {
  AppraiserAssessment,
  AppraiserAssessmentSeverity,
  DamageReport,
  NewAppraiserAssessment,
  ReportStatus,
} from '../types/report'
import './AppraisersPortal.css'

interface AssessmentForm {
  severity: AppraiserAssessmentSeverity | ''
  comments: string
  inspectionDate: string
  followUpRequired: boolean
}

const EMPTY_ASSESSMENT: AssessmentForm = {
  severity: '',
  comments: '',
  inspectionDate: '',
  followUpRequired: false,
}

const STATUS_LABELS: Record<ReportStatus, string> = {
  WAITING_FOR_VALIDATION: 'ממתין לאימות',
  NEW: 'חדש',
  IN_REVIEW: 'בבדיקה',
  IN_REHABILITATION: 'מבנה בתהליך שיקום',
  REHABILITATION_COMPLETED: 'תהליך שיקום הסתיים',
}

function toAssessmentForm(
  assessment: AppraiserAssessment | null,
): AssessmentForm {
  if (!assessment) {
    return EMPTY_ASSESSMENT
  }

  return {
    severity: assessment.severity,
    comments: assessment.comments,
    inspectionDate: assessment.inspectionDate,
    followUpRequired: assessment.followUpRequired,
  }
}

export function AppraisersPortal() {
  const [buildings, setBuildings] = useState<DamageReport[] | null>(null)
  const [buildingsError, setBuildingsError] = useState(false)
  const [selectedBuildingId, setSelectedBuildingId] = useState<number | null>(
    null,
  )
  const [assessmentForm, setAssessmentForm] =
    useState<AssessmentForm>(EMPTY_ASSESSMENT)
  const [assessmentLoading, setAssessmentLoading] = useState(false)
  const [assessmentError, setAssessmentError] = useState(false)
  const [saveError, setSaveError] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveSuccess, setSaveSuccess] = useState(false)
  const [refreshError, setRefreshError] = useState(false)
  useEffect(() => {
    const controller = new AbortController()

    async function loadBuildings() {
      try {
        setBuildings(await reportsApi.list(controller.signal))
        setBuildingsError(false)
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') {
          return
        }
        setBuildingsError(true)
      }
    }

    void loadBuildings()
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (selectedBuildingId === null) {
      return
    }

    const controller = new AbortController()

    async function loadAssessment() {
      setAssessmentLoading(true)
      setAssessmentError(false)
      setSaveError(false)
      setAssessmentForm(EMPTY_ASSESSMENT)
      setSaveSuccess(false)
      setRefreshError(false)

      try {
        const assessment = await reportsApi.getAppraiserAssessment(
          selectedBuildingId,
          controller.signal,
        )
        setAssessmentForm(toAssessmentForm(assessment))
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') {
          return
        }
        setAssessmentError(true)
      } finally {
        if (!controller.signal.aborted) {
          setAssessmentLoading(false)
        }
      }
    }

    void loadAssessment()
    return () => controller.abort()
  }, [selectedBuildingId])

  async function saveAssessment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (
      selectedBuildingId === null ||
      assessmentForm.severity === '' ||
      !assessmentForm.inspectionDate
    ) {
      return
    }

    const assessment: NewAppraiserAssessment = {
      severity: assessmentForm.severity,
      comments: assessmentForm.comments,
      inspectionDate: assessmentForm.inspectionDate,
      followUpRequired: assessmentForm.followUpRequired,
    }

    setSaving(true)
    setSaveSuccess(false)
    setSaveError(false)
    setRefreshError(false)

    try {
      const savedAssessment = await reportsApi.saveAppraiserAssessment(
        selectedBuildingId,
        assessment,
      )
      setAssessmentForm(toAssessmentForm(savedAssessment))
      setSaveSuccess(true)

      try {
        setBuildings(await reportsApi.list())
      } catch {
        setRefreshError(true)
      }
    } catch {
      setSaveError(true)
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="appraisers-portal" dir="rtl">
      <header className="appraisers-portal__header">
        <h2>פורטל שמאים</h2>
        <p>בחרו מבנה כדי להזין או לעדכן את הערכת הנזק.</p>
      </header>

      {buildingsError && (
        <p className="appraisers-portal__message appraisers-portal__message--error" role="alert">
          לא ניתן לטעון את רשימת המבנים. נסו לרענן את העמוד.
        </p>
      )}
      {buildings === null && !buildingsError && (
        <p className="appraisers-portal__message" role="status">
          טוען מבנים...
        </p>
      )}
      {buildings?.length === 0 && (
        <p className="appraisers-portal__message">לא נמצאו מבנים במערכת.</p>
      )}
      {buildings && buildings.length > 0 && (
        <div className="appraisers-portal__table-wrap">
          <table className="appraisers-portal__table">
            <thead>
              <tr>
                <th scope="col">כתובת המבנה</th>
                <th scope="col">יישוב</th>
                <th scope="col">סטטוס טיפול נוכחי</th>
                <th scope="col">האם קיימת הערכת שמאי</th>
              </tr>
            </thead>
            <tbody>
              {buildings.map((building) => {
                const isSelected = selectedBuildingId === building.id
                const assessmentId = `appraiser-assessment-${building.id}`

                return (
                  <Fragment key={building.id}>
                    <tr
                      className={`appraisers-portal__building-row${
                        isSelected ? ' is-selected' : ''
                      }`}
                      role="button"
                      tabIndex={0}
                      aria-disabled={saving}
                      aria-expanded={isSelected}
                      aria-controls={isSelected ? assessmentId : undefined}
                      aria-label={`כתובת: ${building.address}; יישוב: ${
                        building.city || 'לא צוין'
                      }; סטטוס טיפול: ${
                        STATUS_LABELS[building.status]
                      }; הערכת שמאי: ${
                        building.appraiserAssessmentExists
                          ? 'קיימת'
                          : 'לא קיימת'
                      }. פתיחת הטופס`}
                      onClick={() => {
                        if (!saving) {
                          setSelectedBuildingId(building.id)
                        }
                      }}
                      onKeyDown={(event) => {
                        if (
                          !saving &&
                          (event.key === 'Enter' || event.key === ' ')
                        ) {
                          event.preventDefault()
                          setSelectedBuildingId(building.id)
                        }
                      }}
                    >
                      <td>{building.address}</td>
                      <td>{building.city || 'לא צוין'}</td>
                      <td>
                        {
                          STATUS_LABELS[building.status]
                        }
                      </td>
                      <td>
                        {building.appraiserAssessmentExists ? 'כן' : 'לא'}
                      </td>
                    </tr>
                    {isSelected && (
                      <tr className="appraisers-portal__assessment-row">
                        <td colSpan={4}>
                          <section
                            id={assessmentId}
                            className="appraisers-portal__editor"
                          >
                            <h3>הערכת נזק למבנה: {building.address}</h3>
                            {assessmentLoading && (
                              <p
                                className="appraisers-portal__message"
                                role="status"
                              >
                                טוען הערכה קיימת...
                              </p>
                            )}
                            {assessmentError && (
                              <p
                                className="appraisers-portal__message appraisers-portal__message--error"
                                role="alert"
                              >
                                לא ניתן לטעון את ההערכה הקיימת.
                              </p>
                            )}
                            {saveError && (
                              <p
                                className="appraisers-portal__message appraisers-portal__message--error"
                                role="alert"
                              >
                                לא ניתן לשמור את ההערכה. בדקו את הנתונים ונסו
                                שוב.
                              </p>
                            )}
                            {saveSuccess && (
                              <p
                                className="appraisers-portal__message appraisers-portal__message--success"
                                role="status"
                              >
                                הערכת השמאי נשמרה בהצלחה.
                              </p>
                            )}
                            {refreshError && (
                              <p
                                className="appraisers-portal__message appraisers-portal__message--error"
                                role="alert"
                              >
                                ההערכה נשמרה, אך רשימת המבנים לא התרעננה.
                                רעננו את העמוד.
                              </p>
                            )}
                            {!assessmentLoading && !assessmentError && (
                              <form
                                className="appraisers-portal__form"
                                onSubmit={saveAssessment}
                              >
                                <label>
                                  <span>דרגת נזק</span>
                                  <select
                                    required
                                    value={assessmentForm.severity}
                                    disabled={saving}
                                    onChange={(event) =>
                                      setAssessmentForm((current) => ({
                                        ...current,
                                        severity: event.target
                                          .value as AppraiserAssessmentSeverity | '',
                                      }))
                                    }
                                  >
                                    <option value="">בחרו דרגת נזק</option>
                                    <option value="MINOR">קל</option>
                                    <option value="MODERATE">בינוני</option>
                                    <option value="SEVERE">חמור</option>
                                  </select>
                                </label>
                                <label>
                                  <span>הערות שמאי</span>
                                  <textarea
                                    value={assessmentForm.comments}
                                    disabled={saving}
                                    onChange={(event) =>
                                      setAssessmentForm((current) => ({
                                        ...current,
                                        comments: event.target.value,
                                      }))
                                    }
                                  />
                                </label>
                                <label>
                                  <span>תאריך בדיקה</span>
                                  <input
                                    type="date"
                                    required
                                    value={assessmentForm.inspectionDate}
                                    disabled={saving}
                                    onChange={(event) =>
                                      setAssessmentForm((current) => ({
                                        ...current,
                                        inspectionDate: event.target.value,
                                      }))
                                    }
                                  />
                                </label>
                                <label className="appraisers-portal__follow-up">
                                  <input
                                    type="checkbox"
                                    checked={assessmentForm.followUpRequired}
                                    disabled={saving}
                                    onChange={(event) =>
                                      setAssessmentForm((current) => ({
                                        ...current,
                                        followUpRequired: event.target.checked,
                                      }))
                                    }
                                  />
                                  <span>האם נדרשת בדיקה חוזרת?</span>
                                </label>
                                <div className="appraisers-portal__actions">
                                  <button type="submit" disabled={saving}>
                                    {saving ? 'שומר...' : 'שמירת הערכה'}
                                  </button>
                                  <button
                                    type="button"
                                    disabled={saving}
                                    onClick={() =>
                                      setSelectedBuildingId(null)
                                    }
                                  >
                                    ביטול
                                  </button>
                                </div>
                              </form>
                            )}
                          </section>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
