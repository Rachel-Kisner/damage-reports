// import { useEffect, useRef, useState } from 'react'
// import { reportsApi } from '../api/reports'
// import type { DamageReport, RehabilitationStatus } from '../types/report'

// interface ReportsListProps {
//   onSelect?: (reportId: number) => void
//   onGeneratePackages: (buildingIds: number[]) => void
//   bulkGenerationRunning: boolean
//   refreshKey: number
// }

// function getCityFromAddress(address: string): string | null {
//   const city = address.split(',').pop()?.trim()
//   return city || null
// }

// export function ReportsList({
//   onSelect,
//   onGeneratePackages,
//   bulkGenerationRunning,
//   refreshKey,
// }: ReportsListProps) {
//   const [reports, setReports] = useState<DamageReport[] | null>(null)
//   const [error, setError] = useState<string | null>(null)
//   const [budgetReadyOnly, setBudgetReadyOnly] = useState(false)
//   const [workQueueOnly, setWorkQueueOnly] = useState(false)
//   const [selectedCity, setSelectedCity] = useState('')
//   const [generatingPackageIds, setGeneratingPackageIds] = useState<Set<number>>(
//     () => new Set(),
//   )
//   const [packageErrors, setPackageErrors] = useState<Record<number, string>>({})
//   const [packageFileUrls, setPackageFileUrls] = useState<Record<number, string>>(
//     {},
//   )
//   const [updatingRehabilitationStatusIds, setUpdatingRehabilitationStatusIds] =
//     useState<Set<number>>(() => new Set())
//   const [rehabilitationStatusErrors, setRehabilitationStatusErrors] = useState<
//     Record<number, string>
//   >({})
//   const packageGenerationLocks = useRef(new Set<number>())
//   const rehabilitationStatusUpdateLocks = useRef(new Set<number>())

//   useEffect(() => {
//     const controller = new AbortController()

//     async function loadReports() {
//       try {
//         const data = await reportsApi.list(controller.signal)
//         setReports(data)
//         const documentUrls: Record<number, string> = {}
//         for (const report of data) {
//           if (report.returnHomePackageUrl) {
//             documentUrls[report.id] = report.returnHomePackageUrl
//           }
//         }
//         setPackageFileUrls(documentUrls)
//       } catch (err) {
//         if (err instanceof DOMException && err.name === 'AbortError') {
//           return
//         }

//         setError(
//           err instanceof Error
//             ? err.message
//             : 'An unexpected error occurred while fetching reports.',
//         )
//       }
//     }

//     void loadReports()

//     return () => controller.abort()
//   }, [refreshKey])

//   async function generateReturnHomePackage(buildingId: number) {
//     if (packageGenerationLocks.current.has(buildingId)) {
//       return
//     }

//     packageGenerationLocks.current.add(buildingId)
//     setGeneratingPackageIds((current) => new Set(current).add(buildingId))
//     setPackageErrors((current) => {
//       const next = { ...current }
//       delete next[buildingId]
//       return next
//     })

//     try {
//       const response = await reportsApi.generateReturnHomePackage(buildingId)
//       storePackageUrl(buildingId, response.fileUrl)
//     } catch (err) {
//       setPackageErrors((current) => ({
//         ...current,
//         [buildingId]:
//           err instanceof Error
//             ? err.message
//             : 'An unexpected error occurred while generating the Return Home Package.',
//       }))
//     } finally {
//       packageGenerationLocks.current.delete(buildingId)
//       setGeneratingPackageIds((current) => {
//         const next = new Set(current)
//         next.delete(buildingId)
//         return next
//       })
//     }
//   }

//   function generatePackagesForFilteredReports() {
//     const eligibleReports = visibleReports.filter(
//       (report) => report.returnHomePackageEligible,
//     )
//     setPackageErrors((current) => {
//       const next = { ...current }
//       for (const report of eligibleReports) {
//         delete next[report.id]
//       }
//       return next
//     })
//     onGeneratePackages(eligibleReports.map((report) => report.id))
//   }

//   async function updateRehabilitationStatus(
//     reportId: number,
//     status: RehabilitationStatus,
//   ) {
//     if (rehabilitationStatusUpdateLocks.current.has(reportId)) {
//       return
//     }

//     rehabilitationStatusUpdateLocks.current.add(reportId)
//     setUpdatingRehabilitationStatusIds((current) =>
//       new Set(current).add(reportId),
//     )
//     setRehabilitationStatusErrors((current) => {
//       const next = { ...current }
//       delete next[reportId]
//       return next
//     })

//     try {
//       const updatedReport = await reportsApi.updateRehabilitationStatus(
//         reportId,
//         status,
//       )
//       setReports((current) =>
//         current?.map((report) =>
//           report.id === reportId ? updatedReport : report,
//         ) ?? current,
//       )
//     } catch (err) {
//       setRehabilitationStatusErrors((current) => ({
//         ...current,
//         [reportId]:
//           err instanceof Error
//             ? err.message
//             : 'אירעה שגיאה בעדכון סטטוס השיקום.',
//       }))
//     } finally {
//       rehabilitationStatusUpdateLocks.current.delete(reportId)
//       setUpdatingRehabilitationStatusIds((current) => {
//         const next = new Set(current)
//         next.delete(reportId)
//         return next
//       })
//     }
//   }

//   if (error) {
//     return <p role="alert">Error loading reports: {error}</p>
//   }

//   if (reports === null) {
//     return <p>Loading reports...</p>
//   }

//   function storePackageUrl(reportId: number, fileUrl: string) {
//     setPackageFileUrls((current) => ({
//       ...current,
//       [reportId]: fileUrl,
//     }))
//     setReports((current) =>
//       current?.map((report) =>
//         report.id === reportId
//           ? { ...report, returnHomePackageUrl: fileUrl }
//           : report,
//       ) ?? current,
//     )
//   }

//   if (reports.length === 0) {
//     return <p>No reports found.</p>
//   }

//   const cities = [
//     ...new Set(
//       reports
//         .map((report) => getCityFromAddress(report.address))
//         .filter((city): city is string => city !== null),
//     ),
//   ].sort((a, b) => a.localeCompare(b, 'he'))

//   const selectedCommunityReports = selectedCity
//     ? reports.filter(
//         (report) => getCityFromAddress(report.address) === selectedCity,
//       )
//     : []
//   const communitySummary = selectedCommunityReports.reduce(
//     (summary, report) => ({
//       total: summary.total + 1,
//       eligible:
//         summary.eligible + Number(report.communityOpeningEligible),
//       awaitingAppraiserAssessment:
//         summary.awaitingAppraiserAssessment +
//         Number(report.awaitingAppraiserAssessment),
//       awaitingLocalAuthorityApproval:
//         summary.awaitingLocalAuthorityApproval +
//         Number(report.awaitingLocalAuthorityApproval),
//       otherBlockers:
//         summary.otherBlockers +
//         Number(report.hasOtherCommunityOpeningBlockers),
//     }),
//     {
//       total: 0,
//       eligible: 0,
//       awaitingAppraiserAssessment: 0,
//       awaitingLocalAuthorityApproval: 0,
//       otherBlockers: 0,
//     },
//   )

//   const visibleReports = reports.filter((report) => {
//     const matchesBudgetFilter = !budgetReadyOnly || report.readyForBudgetRelease
//     const matchesWorkQueueFilter = !workQueueOnly || report.workQueueReady
//     const matchesCity =
//       !selectedCity || getCityFromAddress(report.address) === selectedCity

//     return matchesBudgetFilter && matchesWorkQueueFilter && matchesCity
//   })

//   return (
//     <>
//       <div className="reports-toolbar" dir="rtl">
//         <label className="reports-city-filter">
//           <span>סינון לפי יישוב</span>
//           <select
//             aria-label="סינון לפי יישוב"
//             dir="rtl"
//             value={selectedCity}
//             onChange={(event) => setSelectedCity(event.target.value)}
//           >
//             <option value="">כל היישובים</option>
//             {cities.map((city) => (
//               <option key={city} value={city}>
//                 {city}
//               </option>
//             ))}
//           </select>
//         </label>
//         <button
//           type="button"
//           disabled={bulkGenerationRunning}
//           onClick={() => void generatePackagesForFilteredReports()}
//         >
//           {selectedCity
//             ? 'הפק תיקי אכלוס לכל היישוב'
//             : 'הפק תיקי אכלוס לכל המבנים הזכאים'}
//         </button>
//       </div>
//       {selectedCity && (
//         <section
//           className="community-opening-summary"
//           aria-labelledby="community-opening-summary-title"
//           dir="rtl"
//         >
//           <h2 id="community-opening-summary-title">
//             סיכום פתיחת יישוב: {selectedCity}
//           </h2>
//           <dl>
//             <div>
//               <dt>מספר המבנים הכולל</dt>
//               <dd>{communitySummary.total}</dd>
//             </div>
//             <div>
//               <dt>כשירים לפתיחת יישוב</dt>
//               <dd>{communitySummary.eligible}</dd>
//             </div>
//             <div>
//               <dt>לא כשירים לפתיחת יישוב</dt>
//               <dd>{communitySummary.total - communitySummary.eligible}</dd>
//             </div>
//             <div>
//               <dt>ממתינים להערכת שמאי</dt>
//               <dd>{communitySummary.awaitingAppraiserAssessment}</dd>
//             </div>
//             <div>
//               <dt>ממתינים לאישור רשות מקומית</dt>
//               <dd>{communitySummary.awaitingLocalAuthorityApproval}</dd>
//             </div>
//             <div>
//               <dt>חסמים נוספים לפתיחת יישוב</dt>
//               <dd>{communitySummary.otherBlockers}</dd>
//             </div>
//           </dl>
//         </section>
//       )}
//       <label>
//         <input
//           type="checkbox"
//           checked={budgetReadyOnly}
//           onChange={(event) => setBudgetReadyOnly(event.target.checked)}
//         />
//         Show only reports ready to open a budget request
//       </label>
//       <label>
//         <input
//           type="checkbox"
//           checked={workQueueOnly}
//           onChange={(event) => setWorkQueueOnly(event.target.checked)}
//         />
//         הצג רק מבנים הממתינים בתור לעבודה
//       </label>
//       {budgetReadyOnly && visibleReports.length === 0 && (
//         <p>No reports are ready to open a budget request.</p>
//       )}
//       <table>
//         <thead>
//           <tr>
//             <th scope="col">Report ID</th>
//             <th scope="col">Reporter name</th>
//             <th scope="col">Address</th>
//             <th scope="col">Damage type</th>
//             <th scope="col">Status</th>
//             <th scope="col">סטטוס שיקום</th>
//             <th scope="col">ממתין בתור לעבודה</th>
//             <th scope="col">מוכן לשחרור תקציב</th>
//             <th scope="col">Return Home Package</th>
//             <th scope="col">כשירות לפתיחת יישוב</th>
//             <th scope="col">Details</th>
//           </tr>
//         </thead>
//         <tbody>
//           {visibleReports.map((report) => {
//             return (
//               <tr key={report.id}>
//                 <td>{report.id}</td>
//                 <td>{report.reporterName}</td>
//                 <td>{report.address}</td>
//                 <td>{report.damageType}</td>
//                 <td>
//                   <span
//                     className={`reports-status reports-status--${report.status.toLowerCase()}`}
//                   >
//                     {report.status}
//                   </span>
//                 </td>
//                 <td>
//                   <select
//                     className="report-status-select"
//                     aria-label={`סטטוס שיקום עבור דוח ${report.id}`}
//                     dir="rtl"
//                     value={report.rehabilitationStatus}
//                     disabled={
//                       updatingRehabilitationStatusIds.has(report.id) ||
//                       report.rehabilitationStatus === 'COMPLETED'
//                     }
//                     onChange={(event) => {
//                       const status = event.currentTarget.value
//                       if (
//                         status === 'IN_PROGRESS' ||
//                         status === 'COMPLETED'
//                       ) {
//                         void updateRehabilitationStatus(report.id, status)
//                       }
//                     }}
//                   >
//                     <option value="IN_PROGRESS">
//                       מבנה בתהליך שיקום
//                     </option>
//                     <option value="COMPLETED">
//                       תהליך השיקום הסתיים
//                     </option>
//                   </select>
//                   {updatingRehabilitationStatusIds.has(report.id) && (
//                     <p role="status">שומר סטטוס שיקום...</p>
//                   )}
//                   {rehabilitationStatusErrors[report.id] && (
//                     <p role="alert">
//                       שגיאה בעדכון סטטוס השיקום:{' '}
//                       {rehabilitationStatusErrors[report.id]}
//                     </p>
//                   )}
//                 </td>
//                 <td>{report.workQueueReady ? 'כן' : 'לא'}</td>
//                 <td>{report.readyForBudgetRelease ? 'כן' : 'לא'}</td>
//                 <td>
//                   {report.returnHomePackageUrl ? (
//                     <a
//                       className="report-package-link"
//                       href={
//                         packageFileUrls[report.id] ??
//                         report.returnHomePackageUrl
//                       }
//                       target="_blank"
//                       rel="noopener noreferrer"
//                       aria-label={`פתח קובץ PDF עבור דוח ${report.id}`}
//                       title={`פתח קובץ PDF עבור דוח ${report.id}`}
//                     >
//                       <svg
//                         aria-hidden="true"
//                         focusable="false"
//                         viewBox="0 0 24 24"
//                         fill="none"
//                         stroke="currentColor"
//                         strokeWidth="1.8"
//                         strokeLinecap="round"
//                         strokeLinejoin="round"
//                       >
//                         <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
//                         <path d="M14 2v6h6M8 13h8M8 17h8" />
//                       </svg>
//                     </a>
//                   ) : report.returnHomePackageEligible === true ? (
//                     <button
//                       type="button"
//                       disabled={generatingPackageIds.has(report.id)}
//                       onClick={() =>
//                         void generateReturnHomePackage(report.id)
//                       }
//                     >
//                       {generatingPackageIds.has(report.id)
//                         ? 'מפיק...'
//                         : 'הפק תיק אכלוס מחדש'}
//                     </button>
//                   ) : null}
//                   {packageErrors[report.id] && (
//                     <p role="alert">
//                       שגיאה בהפקת תיק אכלוס מחדש: {packageErrors[report.id]}
//                     </p>
//                   )}
//                 </td>
//                 <td>
//                   <span
//                     className={
//                       report.communityOpeningEligible
//                         ? 'community-opening-status is-eligible'
//                         : 'community-opening-status is-ineligible'
//                     }
//                   >
//                     {report.communityOpeningEligible
//                       ? 'כשיר לפתיחת יישוב'
//                       : 'לא כשיר לפתיחת יישוב'}
//                   </span>
//                 </td>
//                 <td>
//                   <button type="button" onClick={() => onSelect?.(report.id)}>
//                     View Details
//                   </button>
//                 </td>
//               </tr>
//             )
//           })}
//         </tbody>
//       </table>
//     </>
//   )
// }

import { useEffect, useRef, useState } from 'react'
import { reportsApi } from '../api/reports'
import { getReportStatusLabel, type DamageReport } from '../types/report'

interface ReportsListProps {
  onSelect?: (reportId: number) => void
  // SETTLEMENT PROCESSES - CHANGE: settlementName is passed when a settlement
  // is selected ("generate for the whole settlement")
  onGeneratePackages: (buildingIds: number[], settlementName?: string) => void
  bulkGenerationRunning: boolean
  refreshKey: number
}

function getCityFromAddress(address: string): string | null {
  const city = address.split(',').pop()?.trim()
  return city || null
}

export function ReportsList({
  onSelect,
  onGeneratePackages,
  bulkGenerationRunning,
  refreshKey,
}: ReportsListProps) {
  const [reports, setReports] = useState<DamageReport[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [budgetReadyOnly, setBudgetReadyOnly] = useState(false)
  const [workQueueOnly, setWorkQueueOnly] = useState(false)
  const [selectedCity, setSelectedCity] = useState('')
  const [generatingPackageIds, setGeneratingPackageIds] = useState<Set<number>>(
    () => new Set(),
  )
  const [packageErrors, setPackageErrors] = useState<Record<number, string>>({})
  const [packageFileUrls, setPackageFileUrls] = useState<Record<number, string>>(
    {},
  )
  const packageGenerationLocks = useRef(new Set<number>())

  useEffect(() => {
    const controller = new AbortController()

    async function loadReports() {
      try {
        const data = await reportsApi.list(controller.signal)
        setReports(data)
        const documentUrls: Record<number, string> = {}
        for (const report of data) {
          if (report.returnHomePackageUrl) {
            documentUrls[report.id] = report.returnHomePackageUrl
          }
        }
        setPackageFileUrls(documentUrls)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }

        setError(
          err instanceof Error
            ? err.message
            : 'An unexpected error occurred while fetching reports.',
        )
      }
    }

    void loadReports()

    return () => controller.abort()
  }, [refreshKey])

  async function refreshReport(reportId: number) {
    try {
      const freshReport = await reportsApi.get(reportId)
      setReports((current) =>
        current?.map((report) =>
          report.id === reportId ? freshReport : report,
        ) ?? current,
      )
    } catch (err) {
      console.error('Could not refresh report after package generation', err)
    }
  }

  async function generateReturnHomePackage(buildingId: number) {
    if (packageGenerationLocks.current.has(buildingId)) {
      return
    }

    packageGenerationLocks.current.add(buildingId)
    setGeneratingPackageIds((current) => new Set(current).add(buildingId))
    setPackageErrors((current) => {
      const next = { ...current }
      delete next[buildingId]
      return next
    })

    try {
      const response = await reportsApi.generateReturnHomePackage(buildingId)
      storePackageUrl(buildingId, response.fileUrl)
      await refreshReport(buildingId)
    } catch (err) {
      setPackageErrors((current) => ({
        ...current,
        [buildingId]:
          err instanceof Error
            ? err.message
            : 'An unexpected error occurred while generating the Return Home Package.',
      }))
    } finally {
      packageGenerationLocks.current.delete(buildingId)
      setGeneratingPackageIds((current) => {
        const next = new Set(current)
        next.delete(buildingId)
        return next
      })
    }
  }

  function generatePackagesForFilteredReports() {
    const eligibleReports = visibleReports.filter(
      (report) => report.returnHomePackageEligible,
    )
    setPackageErrors((current) => {
      const next = { ...current }
      for (const report of eligibleReports) {
        delete next[report.id]
      }
      return next
    })
    onGeneratePackages(
      eligibleReports.map((report) => report.id),
      selectedCity || undefined,
    )
  }

  if (error) {
    return <p role="alert">Error loading reports: {error}</p>
  }

  if (reports === null) {
    return <p>Loading reports...</p>
  }

  function storePackageUrl(reportId: number, fileUrl: string) {
    setPackageFileUrls((current) => ({
      ...current,
      [reportId]: fileUrl,
    }))
    setReports((current) =>
      current?.map((report) =>
        report.id === reportId
          ? { ...report, returnHomePackageUrl: fileUrl }
          : report,
      ) ?? current,
    )
  }

  if (reports.length === 0) {
    return <p>No reports found.</p>
  }

  const cities = [
    ...new Set(
      reports
        .map((report) => getCityFromAddress(report.address))
        .filter((city): city is string => city !== null),
    ),
  ].sort((a, b) => a.localeCompare(b, 'he'))

  const selectedCommunityReports = selectedCity
    ? reports.filter(
        (report) => getCityFromAddress(report.address) === selectedCity,
      )
    : []
  const communitySummary = selectedCommunityReports.reduce(
    (summary, report) => ({
      total: summary.total + 1,
      eligible:
        summary.eligible + Number(report.communityOpeningEligible),
      awaitingAppraiserAssessment:
        summary.awaitingAppraiserAssessment +
        Number(report.awaitingAppraiserAssessment),
      awaitingLocalAuthorityApproval:
        summary.awaitingLocalAuthorityApproval +
        Number(report.awaitingLocalAuthorityApproval),
      otherBlockers:
        summary.otherBlockers +
        Number(report.hasOtherCommunityOpeningBlockers),
    }),
    {
      total: 0,
      eligible: 0,
      awaitingAppraiserAssessment: 0,
      awaitingLocalAuthorityApproval: 0,
      otherBlockers: 0,
    },
  )

  const visibleReports = reports.filter((report) => {
    const matchesBudgetFilter = !budgetReadyOnly || report.readyForBudgetRelease
    const matchesWorkQueueFilter = !workQueueOnly || report.workQueueReady
    const matchesCity =
      !selectedCity || getCityFromAddress(report.address) === selectedCity

    return matchesBudgetFilter && matchesWorkQueueFilter && matchesCity
  })

  return (
    <>
      <div className="reports-toolbar" dir="rtl">
        <label className="reports-city-filter">
          <span>סינון לפי יישוב</span>
          <select
            aria-label="סינון לפי יישוב"
            dir="rtl"
            value={selectedCity}
            onChange={(event) => setSelectedCity(event.target.value)}
          >
            <option value="">כל היישובים</option>
            {cities.map((city) => (
              <option key={city} value={city}>
                {city}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={bulkGenerationRunning}
          onClick={() => void generatePackagesForFilteredReports()}
        >
          {selectedCity
            ? 'הפק תיקי איכלוס לכל היישוב'
            : 'הפק תיקי אכלוס לכל המבנים הזכאים'}
        </button>
      </div>
      {selectedCity && (
        <section
          className="community-opening-summary"
          aria-labelledby="community-opening-summary-title"
          dir="rtl"
        >
          <h2 id="community-opening-summary-title">
            סיכום פתיחת יישוב: {selectedCity}
          </h2>
          <dl>
            <div>
              <dt>מספר המבנים הכולל ביישוב</dt>
              <dd>{communitySummary.total}</dd>
            </div>
            <div>
              <dt>מספר המבנים הכשירים לפתיחת יישוב</dt>
              <dd>{communitySummary.eligible}</dd>
            </div>
            <div>
              <dt>מספר המבנים שעדיין אינם כשירים לפתיחת יישוב</dt>
              <dd>{communitySummary.total - communitySummary.eligible}</dd>
            </div>
            <div>
              <dt>מספר המבנים הממתינים להערכת שמאי</dt>
              <dd>{communitySummary.awaitingAppraiserAssessment}</dd>
            </div>
            <div>
              <dt>מספר המבנים הממתינים לאישור הרשות המקומית</dt>
              <dd>{communitySummary.awaitingLocalAuthorityApproval}</dd>
            </div>
            <div>
              <dt>מספר המבנים שאינם כשירים מסיבות אחרות</dt>
              <dd>{communitySummary.otherBlockers}</dd>
            </div>
          </dl>
        </section>
      )}
      <label>
        <input
          type="checkbox"
          checked={budgetReadyOnly}
          onChange={(event) => setBudgetReadyOnly(event.target.checked)}
        />
        הצג רק מבנים המוכנים לשחרור תקציב
      </label>
      <label>
        <input
          type="checkbox"
          checked={workQueueOnly}
          onChange={(event) => setWorkQueueOnly(event.target.checked)}
        />
        הצג רק מבנים הממתינים בתור לעבודה
      </label>
      {budgetReadyOnly && visibleReports.length === 0 && (
        <p>אין מבנים המוכנים לשחרור תקציב.</p>
      )}
      <table>
        <thead>
          <tr>
            <th scope="col">מזהה פנייה</th>
            <th scope="col">שם המדווח</th>
            <th scope="col">כתובת</th>
            <th scope="col">סוג נזק</th>
            <th scope="col">סטטוס</th>
            <th scope="col">ממתין בתור לעבודה</th>
            <th scope="col">מוכן לשחרור תקציב</th>
            <th scope="col">תיק אכלוס מחדש</th>
            <th scope="col">כשיר לפתיחת יישוב</th>
            <th scope="col">פרטי דיווח</th>
          </tr>
        </thead>
        <tbody>
          {visibleReports.map((report) => {
            return (
              <tr key={report.id}>
                <td>{report.id}</td>
                <td>{report.reporterName}</td>
                <td>{report.address}</td>
                <td>{report.damageType}</td>
                <td>
                  <span
                    className={`reports-status reports-status--${report.status.toLowerCase()}`}
                  >
                    {getReportStatusLabel(report.status)}
                  </span>
                </td>
                <td>{report.workQueueReady ? 'כן' : 'לא'}</td>
                <td>{report.readyForBudgetRelease ? 'כן' : 'לא'}</td>
                <td>
                  {report.returnHomePackageUrl ? (
                    <a
                      className="report-package-link"
                      href={
                        packageFileUrls[report.id] ??
                        report.returnHomePackageUrl
                      }
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`פתח קובץ PDF עבור דוח ${report.id}`}
                      title={`פתח קובץ PDF עבור דוח ${report.id}`}
                    >
                      <svg
                        aria-hidden="true"
                        focusable="false"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      >
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <path d="M14 2v6h6M8 13h8M8 17h8" />
                      </svg>
                    </a>
                  ) : null}
                  {report.returnHomePackageEligible === true && (
                    <button
                      type="button"
                      disabled={generatingPackageIds.has(report.id)}
                      onClick={() =>
                        void generateReturnHomePackage(report.id)
                      }
                    >
                      {generatingPackageIds.has(report.id)
                        ? 'מפיק...'
                        : 'הפק תיק אכלוס מחדש'}
                    </button>
                  )}
                  {packageErrors[report.id] && (
                    <p role="alert">
                      שגיאה בהפקת תיק אכלוס מחדש: {packageErrors[report.id]}
                    </p>
                  )}
                </td>
                <td>
                  <span
                    className={
                      report.communityOpeningEligible
                        ? 'community-opening-status is-eligible'
                        : 'community-opening-status is-ineligible'
                    }
                  >
                    {report.communityOpeningEligible ? 'כן' : 'לא'}
                  </span>
                </td>
                <td>
                  <button type="button" onClick={() => onSelect?.(report.id)}>
                    פרטי דיווח
                  </button>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </>
  )
}