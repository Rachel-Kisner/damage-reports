export type ReportStatus =
  | 'WAITING_FOR_VALIDATION'
  | 'NEW'
  | 'IN_REVIEW'
  // Return-home package sprint: the rehabilitation statuses
  | 'IN_REHABILITATION'
  | 'REHABILITATION_COMPLETED'

// Forward order of the statuses (moving back is not allowed)
export const REPORT_STATUS_ORDER: ReportStatus[] = [
  'WAITING_FOR_VALIDATION',
  'NEW',
  'IN_REVIEW',
  'IN_REHABILITATION',
  'REHABILITATION_COMPLETED',
]

// Return-home package sprint: the rehabilitation statuses in Hebrew
const REPORT_STATUS_LABELS: Partial<Record<ReportStatus, string>> = {
  IN_REHABILITATION: 'מבנה בתהליך שיקום',
  REHABILITATION_COMPLETED: 'תהליך שיקום הסתיים',
}

export function getReportStatusLabel(status: ReportStatus): string {
  return REPORT_STATUS_LABELS[status] ?? status
}
export type AppraiserAssessmentSeverity = 'MINOR' | 'MODERATE' | 'SEVERE'

export interface AppraiserAssessment {
  buildingId: number
  severity: AppraiserAssessmentSeverity
  comments: string
  inspectionDate: string
  followUpRequired: boolean
}

export type NewAppraiserAssessment = Omit<AppraiserAssessment, 'buildingId'>

export interface LocalAuthorityApproval {
  buildingId: number
  waterSupplyOperational: boolean
  electricitySupplyOperational: boolean
  accessRoadsOpen: boolean
  environmentalHazardsCleared: boolean
  comments: string
  authorityApproved: boolean
}

export type NewLocalAuthorityApproval = Omit<
  LocalAuthorityApproval,
  'buildingId'
>

export interface DamageReport {
  id: number
  returnHomePackageUrl: string | null
  reporterName: string
  familyEmail: string | null
  address: string
  city: string | null
  damageType: string
  description: string
  status: ReportStatus
  hasDamagePhotos: boolean
  hasEngineerReport: boolean
  eligibilityChecked: boolean
  apartmentCount: number
  hasSocialApproval: boolean
  rehabilitationReady: boolean
  workQueueReady: boolean
  socialApprovalRequired: boolean
  canOpenBudgetRequest: boolean
  readyForBudgetRelease: boolean
  budgetRequestExists: boolean
  returnHomePackageEligible: boolean
  appraiserAssessmentExists: boolean
  localAuthorityApprovalExists: boolean
  communityOpeningEligible: boolean
  awaitingAppraiserAssessment: boolean
  awaitingLocalAuthorityApproval: boolean
  hasOtherCommunityOpeningBlockers: boolean
}

export interface AuthenticatedUser {
  id: number
  fullName: string
  username: string
  role: UserRole | null
}

export type UserRole = 'MINISTRY' | 'MUNICIPALITY' | 'APPRAISER'

export interface BuildingActivity {
  id: number
  userId: number
  userName: string
  action: string
  entityType: string
  entityId: number
  timestamp: string
  details: Record<string, unknown> | null
}

export type NewDamageReport = Omit<
  DamageReport,
  | 'id'
  | 'returnHomePackageUrl'
  | 'city'
  | 'familyEmail'
  | 'status'
  | 'hasDamagePhotos'
  | 'hasEngineerReport'
  | 'eligibilityChecked'
  | 'apartmentCount'
  | 'hasSocialApproval'
  | 'rehabilitationReady'
  | 'workQueueReady'
  | 'socialApprovalRequired'
  | 'canOpenBudgetRequest'
  | 'readyForBudgetRelease'
  | 'budgetRequestExists'
  | 'returnHomePackageEligible'
  | 'appraiserAssessmentExists'
  | 'localAuthorityApprovalExists'
  | 'communityOpeningEligible'
  | 'awaitingAppraiserAssessment'
  | 'awaitingLocalAuthorityApproval'
  | 'hasOtherCommunityOpeningBlockers'
> & {
  familyEmail: string
}
