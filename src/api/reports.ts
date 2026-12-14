import type {
  AppraiserAssessment,
  AuthenticatedUser,
  BuildingActivity,
  DamageReport,
  LocalAuthorityApproval,
  NewLocalAuthorityApproval,
  NewAppraiserAssessment,
  NewDamageReport,
  ReportStatus,
} from '../types/report'

export interface ReportReadinessUpdate {
  hasDamagePhotos: boolean
  hasEngineerReport: boolean
  eligibilityChecked: boolean
  apartmentCount: number
  hasSocialApproval: boolean
}

export interface BudgetRequestResponse {
  id: number
  buildingId: number
  createdAt: string
}

export interface ReturnHomePackageResponse {
  fileUrl: string
}

export interface NotificationRecord {
  messageId: string
  buildingId: number
  idempotencyKey: string
  buildingAddress: string | null
  email: string
  subject: string
  date: string
  time: string
  status: 'SENT' | 'FAILED'
}

export type NotificationMode =
  | 'SUCCESS'
  | 'ALWAYS_FAIL'
  | 'FAIL_FIRST_ATTEMPT'
  | 'RANDOM_FAILURE'
  | 'RESPONSE_LOST_TIMEOUT'

export interface NotificationModeResponse {
  mode: NotificationMode
}

export interface ReturnHomePackageJobCreatedResponse {
  jobId: string
  status: 'PENDING'
}

export interface ReturnHomePackageJobResult {
  buildingId: number
  outcome: 'PENDING' | 'SUCCEEDED' | 'FAILED' | 'SKIPPED'
  failureReason: string | null
  documentUrl: string | null
}

export interface ReturnHomePackageJobStatusResponse {
  jobId: string
  status: 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'FAILED'
  total: number
  processed: number
  succeeded: number
  failed: number
  skipped: number
  results: ReturnHomePackageJobResult[]
}

// SETTLEMENT PROCESSES - NEW
export interface SettlementProcess {
  id: number
  settlementName: string
  startedBy: string
  startedAt: string
  completedAt: string | null
  status: 'PROCESSING' | 'COMPLETED'
}

// SYSTEM HEALTH - NEW
export interface SystemHealth {
  settlementProcesses: { completed: number; processing: number }
  notifications: { successful: number; failed: number; retryCount: number }
  performance: { averageSettlementDurationSeconds: number | null }
}

export interface ReportsApi {
  login(username: string, password: string): Promise<AuthenticatedUser>
  getCurrentUser(signal?: AbortSignal): Promise<AuthenticatedUser>
  logout(): Promise<void>
  getBuildingActivity(
    buildingId: number,
    signal?: AbortSignal,
  ): Promise<BuildingActivity[]>
  list(signal?: AbortSignal): Promise<DamageReport[]>
  listNotifications(signal?: AbortSignal): Promise<NotificationRecord[]>
  getNotificationMode(signal?: AbortSignal): Promise<NotificationModeResponse>
  updateNotificationMode(mode: NotificationMode): Promise<NotificationModeResponse>
  create(report: NewDamageReport): Promise<DamageReport>
  get(id: number, signal?: AbortSignal): Promise<DamageReport>
  createBudgetRequest(buildingId: number): Promise<BudgetRequestResponse>
  createReturnHomePackageJob(
    buildingIds: number[],
    settlementName?: string,
  ): Promise<ReturnHomePackageJobCreatedResponse>
  listSettlementProcesses(signal?: AbortSignal): Promise<SettlementProcess[]>
  getSystemHealth(signal?: AbortSignal): Promise<SystemHealth>
  getReturnHomePackageJob(
    jobId: string,
  ): Promise<ReturnHomePackageJobStatusResponse>
  generateReturnHomePackage(
    buildingId: number,
  ): Promise<ReturnHomePackageResponse>
  getAppraiserAssessment(
    buildingId: number,
    signal?: AbortSignal,
  ): Promise<AppraiserAssessment | null>
  saveAppraiserAssessment(
    buildingId: number,
    assessment: NewAppraiserAssessment,
  ): Promise<AppraiserAssessment>
  getLocalAuthorityApproval(
    buildingId: number,
    signal?: AbortSignal,
  ): Promise<LocalAuthorityApproval | null>
  saveLocalAuthorityApproval(
    buildingId: number,
    approval: NewLocalAuthorityApproval,
  ): Promise<LocalAuthorityApproval>
  updateReadiness(
    id: number,
    update: ReportReadinessUpdate,
  ): Promise<DamageReport>
  updateStatus(id: number, status: ReportStatus): Promise<DamageReport>
  updateFamilyEmail(
    id: number,
    familyEmail: string,
  ): Promise<DamageReport>
}

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function assertSuccessfulResponse(response: Response): void {
  if (!response.ok) {
    throw new ApiError(
      `Request failed (${response.status} ${response.statusText})`,
      response.status,
    )
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    credentials: 'include',
  })
  assertSuccessfulResponse(response)

  return response.json() as Promise<T>
}

async function requestWithoutResponseBody(
  url: string,
  init?: RequestInit,
): Promise<void> {
  const response = await fetch(url, {
    ...init,
    credentials: 'include',
  })
  assertSuccessfulResponse(response)
}

export const reportsApi: ReportsApi = {
  login(username, password) {
    return request<AuthenticatedUser>('/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    })
  },
  getCurrentUser(signal) {
    return request<AuthenticatedUser>('/auth/me', { signal })
  },
  logout() {
    return requestWithoutResponseBody('/auth/logout', { method: 'POST' })
  },
  getBuildingActivity(buildingId, signal) {
    return request<BuildingActivity[]>(
      `/buildings/${buildingId}/activity`,
      { signal },
    )
  },
  list(signal) {
    return request<DamageReport[]>('/reports', { signal })
  },
  listNotifications(signal) {
    return request<NotificationRecord[]>('/notifications', { signal })
  },
  getNotificationMode(signal) {
    return request<NotificationModeResponse>('/notifications/mode', { signal })
  },
  updateNotificationMode(mode) {
    return request<NotificationModeResponse>('/notifications/mode', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    })
  },
  create(report) {
    return request<DamageReport>('/reports', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(report),
    })
  },
  get(id, signal) {
    return request<DamageReport>(`/reports/${id}`, { signal })
  },
  createBudgetRequest(buildingId) {
    return request<BudgetRequestResponse>(
      `/buildings/${buildingId}/budget-request`,
      { method: 'POST' },
    )
  },
  createReturnHomePackageJob(buildingIds, settlementName) {
    return request<ReturnHomePackageJobCreatedResponse>(
      '/return-home-package-jobs',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        // SETTLEMENT PROCESSES - CHANGE: settlementName is sent only when
        // generating for a whole settlement
        body: JSON.stringify(
          settlementName === undefined
            ? { buildingIds }
            : { buildingIds, settlementName },
        ),
      },
    )
  },
  listSettlementProcesses(signal) {
    return request<SettlementProcess[]>('/settlement-processes', { signal })
  },
  getSystemHealth(signal) {
    return request<SystemHealth>('/system-health', { signal })
  },
  getReturnHomePackageJob(jobId) {
    return request<ReturnHomePackageJobStatusResponse>(
      `/return-home-package-jobs/${jobId}`,
    )
  },
  generateReturnHomePackage(buildingId) {
    return request<ReturnHomePackageResponse>(
      `/buildings/${buildingId}/return-home-package`,
      { method: 'POST' },
    )
  },
  getAppraiserAssessment(buildingId, signal) {
    return request<AppraiserAssessment | null>(
      `/buildings/${buildingId}/appraiser-assessment`,
      { signal },
    )
  },
  saveAppraiserAssessment(buildingId, assessment) {
    return request<AppraiserAssessment>(
      `/buildings/${buildingId}/appraiser-assessment`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(assessment),
      },
    )
  },
  getLocalAuthorityApproval(buildingId, signal) {
    return request<LocalAuthorityApproval | null>(
      `/buildings/${buildingId}/local-authority-approval`,
      { signal },
    )
  },
  saveLocalAuthorityApproval(buildingId, approval) {
    return request<LocalAuthorityApproval>(
      `/buildings/${buildingId}/local-authority-approval`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(approval),
      },
    )
  },
  updateReadiness(id, update) {
    return request<DamageReport>(`/reports/${id}/readiness`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(update),
    })
  },
  updateStatus(id, status) {
    return request<DamageReport>(`/reports/${id}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    })
  },
  updateFamilyEmail(id, familyEmail) {
    return request<DamageReport>(`/reports/${id}/family-email`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ familyEmail }),
    })
  },
}
