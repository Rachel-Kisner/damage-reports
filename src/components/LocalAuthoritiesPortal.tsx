import { Fragment, useEffect, useState, type FormEvent } from 'react'
import { reportsApi } from '../api/reports'
import type {
  DamageReport,
  LocalAuthorityApproval,
  NewLocalAuthorityApproval,
  ReportStatus,
} from '../types/report'
import './LocalAuthoritiesPortal.css'

interface ApprovalForm {
  waterSupplyOperational: boolean
  electricitySupplyOperational: boolean
  accessRoadsOpen: boolean
  environmentalHazardsCleared: boolean
  comments: string
  authorityApproved: boolean
}

const EMPTY_APPROVAL: ApprovalForm = {
  waterSupplyOperational: false,
  electricitySupplyOperational: false,
  accessRoadsOpen: false,
  environmentalHazardsCleared: false,
  comments: '',
  authorityApproved: false,
}

const STATUS_LABELS: Record<ReportStatus, string> = {
  WAITING_FOR_VALIDATION: 'ממתין לאימות',
  NEW: 'חדש',
  IN_REVIEW: 'בבדיקה',
  IN_REHABILITATION: 'מבנה בתהליך שיקום',
  REHABILITATION_COMPLETED: 'תהליך שיקום הסתיים',
}

function toApprovalForm(
  approval: LocalAuthorityApproval | null,
): ApprovalForm {
  if (!approval) {
    return { ...EMPTY_APPROVAL }
  }

  return {
    waterSupplyOperational: approval.waterSupplyOperational,
    electricitySupplyOperational: approval.electricitySupplyOperational,
    accessRoadsOpen: approval.accessRoadsOpen,
    environmentalHazardsCleared: approval.environmentalHazardsCleared,
    comments: approval.comments,
    authorityApproved: approval.authorityApproved,
  }
}

export function LocalAuthoritiesPortal() {
  const [buildings, setBuildings] = useState<DamageReport[] | null>(null)
  const [buildingsError, setBuildingsError] = useState(false)
  const [selectedBuildingId, setSelectedBuildingId] = useState<number | null>(
    null,
  )
  const [selectionReloadKey, setSelectionReloadKey] = useState(0)
  const [approvalForm, setApprovalForm] =
    useState<ApprovalForm>(EMPTY_APPROVAL)
  const [approvalLoading, setApprovalLoading] = useState(false)
  const [approvalError, setApprovalError] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(false)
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

    async function loadApproval() {
      setApprovalLoading(true)
      setApprovalError(false)
      setSaveError(false)
      setSaveSuccess(false)
      setRefreshError(false)
      setApprovalForm({ ...EMPTY_APPROVAL })

      try {
        const approval = await reportsApi.getLocalAuthorityApproval(
          selectedBuildingId,
          controller.signal,
        )
        setApprovalForm(toApprovalForm(approval))
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') {
          return
        }
        setApprovalError(true)
      } finally {
        if (!controller.signal.aborted) {
          setApprovalLoading(false)
        }
      }
    }

    void loadApproval()
    return () => controller.abort()
  }, [selectedBuildingId, selectionReloadKey])

  function selectBuilding(buildingId: number) {
    if (saving) {
      return
    }
    if (selectedBuildingId === buildingId) {
      setSelectionReloadKey((current) => current + 1)
      return
    }
    setSelectedBuildingId(buildingId)
  }

  async function saveApproval(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (selectedBuildingId === null) {
      return
    }

    const approval: NewLocalAuthorityApproval = { ...approvalForm }
    setSaving(true)
    setSaveError(false)
    setSaveSuccess(false)
    setRefreshError(false)

    try {
      const savedApproval = await reportsApi.saveLocalAuthorityApproval(
        selectedBuildingId,
        approval,
      )
      setApprovalForm(toApprovalForm(savedApproval))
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
    <section className="local-authorities-portal" dir="rtl">
      <header className="local-authorities-portal__header">
        <h2>פורטל רשויות מקומיות</h2>
      </header>

      {buildingsError && (
        <p className="local-authorities-portal__message local-authorities-portal__message--error" role="alert">
          לא ניתן לטעון את רשימת המבנים. נסו לרענן את העמוד.
        </p>
      )}
      {buildings === null && !buildingsError && (
        <p className="local-authorities-portal__message" role="status">
          טוען מבנים...
        </p>
      )}
      {buildings?.length === 0 && (
        <p className="local-authorities-portal__message">
          לא נמצאו מבנים במערכת.
        </p>
      )}
      {buildings && buildings.length > 0 && (
        <div className="local-authorities-portal__table-wrap">
          <table className="local-authorities-portal__table">
            <caption>רשימת מבנים</caption>
            <thead>
              <tr>
                <th scope="col">כתובת המבנה</th>
                <th scope="col">יישוב</th>
                <th scope="col">סטטוס טיפול נוכחי</th>
                <th scope="col">האם קיים כבר אישור רשות</th>
              </tr>
            </thead>
            <tbody>
              {buildings.map((building) => {
                const isSelected = selectedBuildingId === building.id
                const formId = `local-authority-approval-${building.id}`
                const approvalExists = building.localAuthorityApprovalExists

                return (
                  <Fragment key={building.id}>
                    <tr
                      className={`local-authorities-portal__building-row${
                        isSelected ? ' is-selected' : ''
                      }`}
                      role="button"
                      tabIndex={0}
                      aria-disabled={saving}
                      aria-expanded={isSelected}
                      aria-controls={isSelected ? formId : undefined}
                      aria-label={`כתובת: ${building.address}; יישוב: ${
                        building.city || 'לא צוין'
                      }; סטטוס טיפול: ${
                        STATUS_LABELS[building.status]
                      }; אישור רשות מקומית: ${
                        approvalExists ? 'קיים' : 'טרם הוזן'
                      }. פתיחת הטופס`}
                      onClick={() => selectBuilding(building.id)}
                      onKeyDown={(event) => {
                        if (
                          !saving &&
                          (event.key === 'Enter' || event.key === ' ')
                        ) {
                          event.preventDefault()
                          selectBuilding(building.id)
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
                      <td>{approvalExists ? 'קיים' : 'טרם הוזן'}</td>
                    </tr>
                    {isSelected && (
                      <tr className="local-authorities-portal__approval-row">
                        <td colSpan={4}>
                          <section
                            id={formId}
                            className="local-authorities-portal__editor"
                          >
                            <h3>פרטי אישור רשות מקומית</h3>
                            {approvalLoading && (
                              <p
                                className="local-authorities-portal__message"
                                role="status"
                              >
                                טוען אישור קיים...
                              </p>
                            )}
                            {approvalError && (
                              <p
                                className="local-authorities-portal__message local-authorities-portal__message--error"
                                role="alert"
                              >
                                לא ניתן לטעון את האישור הקיים.
                              </p>
                            )}
                            {saveError && (
                              <p
                                className="local-authorities-portal__message local-authorities-portal__message--error"
                                role="alert"
                              >
                                לא ניתן לשמור את האישור. נסו שוב.
                              </p>
                            )}
                            {saveSuccess && (
                              <p
                                className="local-authorities-portal__message local-authorities-portal__message--success"
                                role="status"
                              >
                                האישור נשמר בהצלחה.
                              </p>
                            )}
                            {refreshError && (
                              <p
                                className="local-authorities-portal__message local-authorities-portal__message--error"
                                role="alert"
                              >
                                האישור נשמר, אך רשימת המבנים לא התרעננה.
                                רעננו את העמוד.
                              </p>
                            )}
                            {!approvalLoading && !approvalError && (
                              <form
                                className="local-authorities-portal__form"
                                onSubmit={saveApproval}
                              >
                                <div className="local-authorities-portal__checkboxes">
                                  <label className="local-authorities-portal__checkbox">
                                    <input
                                      type="checkbox"
                                      checked={
                                        approvalForm.waterSupplyOperational
                                      }
                                      disabled={saving}
                                      onChange={(event) =>
                                        setApprovalForm((current) => ({
                                          ...current,
                                          waterSupplyOperational:
                                            event.target.checked,
                                        }))
                                      }
                                    />
                                    <span>אספקת מים תקינה</span>
                                  </label>
                                  <label className="local-authorities-portal__checkbox">
                                    <input
                                      type="checkbox"
                                      checked={
                                        approvalForm.electricitySupplyOperational
                                      }
                                      disabled={saving}
                                      onChange={(event) =>
                                        setApprovalForm((current) => ({
                                          ...current,
                                          electricitySupplyOperational:
                                            event.target.checked,
                                        }))
                                      }
                                    />
                                    <span>אספקת חשמל תקינה</span>
                                  </label>
                                  <label className="local-authorities-portal__checkbox">
                                    <input
                                      type="checkbox"
                                      checked={approvalForm.accessRoadsOpen}
                                      disabled={saving}
                                      onChange={(event) =>
                                        setApprovalForm((current) => ({
                                          ...current,
                                          accessRoadsOpen:
                                            event.target.checked,
                                        }))
                                      }
                                    />
                                    <span>דרכי גישה פתוחות</span>
                                  </label>
                                  <label className="local-authorities-portal__checkbox">
                                    <input
                                      type="checkbox"
                                      checked={
                                        approvalForm.environmentalHazardsCleared
                                      }
                                      disabled={saving}
                                      onChange={(event) =>
                                        setApprovalForm((current) => ({
                                          ...current,
                                          environmentalHazardsCleared:
                                            event.target.checked,
                                        }))
                                      }
                                    />
                                    <span>מפגעים סביבתיים פונו</span>
                                  </label>
                                </div>
                                <label className="local-authorities-portal__field">
                                  <span>הערות הרשות המקומית</span>
                                  <textarea
                                    value={approvalForm.comments}
                                    disabled={saving}
                                    onChange={(event) =>
                                      setApprovalForm((current) => ({
                                        ...current,
                                        comments: event.target.value,
                                      }))
                                    }
                                  />
                                </label>
                                <label className="local-authorities-portal__field">
                                  <span>אישור רשות מקומית</span>
                                  <select
                                    value={
                                      approvalForm.authorityApproved
                                        ? 'true'
                                        : 'false'
                                    }
                                    disabled={saving}
                                    onChange={(event) =>
                                      setApprovalForm((current) => ({
                                        ...current,
                                        authorityApproved:
                                          event.target.value === 'true',
                                      }))
                                    }
                                  >
                                    <option value="true">כן</option>
                                    <option value="false">לא</option>
                                  </select>
                                </label>
                                <div className="local-authorities-portal__actions">
                                  <button type="submit" disabled={saving}>
                                    {saving ? 'שומר...' : 'שמירת אישור'}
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
