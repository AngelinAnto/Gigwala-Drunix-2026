/**
 * GigWala API Client
 * Centralized HTTP service for authentication, worker, lender, admin,
 * and DRUNIX blockchain endpoints.
 */

const API_BASE = '/api';

export interface User {
  id: string;
  email: string;
  role: 'worker' | 'lender' | 'admin';
  name: string;
  phone?: string;
}

export interface WorkerProfile {
  id: string;
  user_id: string;
  full_name: string;
  phone: string;
  city: string;
  platforms: string[];
  primary_platform: string;
  vehicle_type: string;
  years_in_gig: number;
  monthly_target_earnings: number;
  consent_given: boolean | number;
  consent_timestamp?: string;
  consent_version?: string;
}

export interface UploadedDocument {
  id: string;
  worker_id: string;
  document_type: 'bank_statement' | 'platform_payout' | 'identity' | 'other';
  platform_name?: string;
  filename: string;
  file_size: number;
  status: 'uploaded' | 'processing' | 'verified' | 'partially_verified' | 'unverified' | 'unmatched' | 'duplicate' | 'conflicting' | 'reconciliation_failed' | 'manual_review_required';
  reconciliation_status?: string;
  opening_balance: number;
  closing_balance: number;
  calculated_closing: number;
  reconciliation_gap: number;
  total_credits: number;
  total_debits: number;
  verified_share: number;
  duplicate_count?: number;
  unmatched_count?: number;
  conflicting_count?: number;
  reconciliation_details?: any;
  created_at: string;
}

export interface Assessment {
  id: string;
  worker_id: string;
  gai: number | null;
  earnings_pillar: number | null;
  regularity_pillar: number | null;
  stability_pillar: number | null;
  commitment_pillar: number | null;
  capacity_band: 'C1_STRONG' | 'C2_ADEQUATE' | 'C3_TIGHT' | 'C4_STRETCHED' | 'C5_NOT_SERVICEABLE';
  capacity_band_per_capita?: string;
  evidence_grade: 'E1' | 'E2' | 'E3' | 'E4';
  routing: string;
  requested_loan_inr: number;
  requested_tenure_days: number;
  conservative_monthly_income: number;
  essential_outflow: number;
  disposable_income: number;
  buffer_reserve: number;
  max_sustainable_instalment: number;
  coverage_ratio: number;
  is_sensitive_to_household: boolean | number;
  flags: string[];
  reason_codes: Array<{ code: string; worker_text: string; severity: string }>;
  repayment_recommendation?: any;
  reconciliation_summary?: any;
  feature_digest: string;
  worker_hash: string;
  report_pdf_path?: string;
  why_pdf_path?: string;
  drunix_status: string;
  drunix_tx_id?: string;
  drunix_block_height?: number;
  drunix?: any;
  created_at: string;
}

export interface LoanApplication {
  id: string;
  worker_id: string;
  assessment_id?: string;
  requested_amount: number;
  requested_tenure_days: number;
  purpose: string;
  status: 'draft' | 'submitted' | 'under_review' | 'additional_info_required' | 'approved' | 'rejected' | 'disbursement_pending' | 'active' | 'completed' | 'cancelled';
  full_name?: string;
  city?: string;
  primary_platform?: string;
  gai?: number | null;
  capacity_band?: string;
  evidence_grade?: string;
  lender_notes?: string;
  decision_reason?: string;
  created_at: string;
}

export interface RepaymentInstalment {
  id: string;
  schedule_id: string;
  loan_id: string;
  instalment_number: number;
  due_date: string;
  amount: number;
  principal_component: number;
  interest_component: number;
  status: 'pending' | 'paid' | 'overdue' | 'partially_paid';
  paid_amount: number;
  paid_at?: string;
  external_txn_ref?: string;
  lender_notes?: string;
}

export interface RepaymentData {
  has_active_loan: boolean;
  loan?: any;
  schedule?: any;
  instalments: RepaymentInstalment[];
  pending_revision?: any;
}

export interface DrunixBlock {
  id: string;
  assessment_id: string;
  worker_hash: string;
  feature_digest: string;
  tx_id: string;
  block_number: number;
  prev_block_hash: string;
  block_hash: string;
  fabric_tx_id?: string;
  fabric_block_number?: number;
  local_audit_digest?: string;
  pdc_evidence_hash?: string;
  channel: string;
  assessor_msp: string;
  affordability_band: string;
  evidence_grade: string;
  routing: string;
  decision_ref?: string;
  decided_by_msp?: string;
  status: 'simulated' | 'committed' | 'pending' | 'failed';
  network_mode?: string;
  gateway_endpoint?: string;
  error_message?: string;
  timestamp: string;
}

export const getToken = (): string | null => localStorage.getItem('gigwala_token');
export const setToken = (t: string) => localStorage.setItem('gigwala_token', t);
export const removeToken = () => localStorage.removeItem('gigwala_token');

const request = async (endpoint: string, options: RequestInit = {}): Promise<any> => {
  const token = getToken();
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string>),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }

  const res = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let errMessage = 'Request failed';
    try {
      const errData = await res.json();
      errMessage = errData.error || errData.message || `HTTP ${res.status}`;
    } catch {
      errMessage = `HTTP ${res.status}: ${res.statusText}`;
    }
    throw new Error(errMessage);
  }

  return res.json();
};

export const api = {
  getHealth: () => request('/health'),

  // Auth
  login: (email: string, password: string) =>
    request('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  register: (data: any) =>
    request('/auth/register', { method: 'POST', body: JSON.stringify(data) }),
  getMe: () => request('/auth/me'),

  // Worker Profile & Consent
  getWorkerProfile: () => request('/worker/profile'),
  updateWorkerProfile: (data: any) =>
    request('/worker/profile', { method: 'PUT', body: JSON.stringify(data) }),
  submitConsent: (scope?: string, granted = true, consentVersion = 'DPDP-2023-v1') =>
    request('/worker/consent', {
      method: 'POST',
      body: JSON.stringify({ scope, granted, consent_version: consentVersion }),
    }),

  // Documents
  getDocuments: (workerId?: string) =>
    request(`/worker/documents${workerId ? `?worker_id=${workerId}` : ''}`),
  uploadDocument: (file: File, documentType: string, platformName: string) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('document_type', documentType);
    formData.append('platform_name', platformName);
    return request('/worker/documents', { method: 'POST', body: formData });
  },

  // Assessments
  requestAssessment: (requestedLoanInr: number, requestedTenureDays: number) =>
    request('/worker/assessments', {
      method: 'POST',
      body: JSON.stringify({ requested_loan_inr: requestedLoanInr, requested_tenure_days: requestedTenureDays }),
    }),
  getAssessments: () => request('/worker/assessments'),
  getLatestAssessment: (workerId?: string) =>
    request(`/worker/assessments/latest${workerId ? `?worker_id=${workerId}` : ''}`),
  getAssessmentById: (id: string) => request(`/worker/assessments/${id}`),
  downloadReport: async (assessmentId: string, type: 'evidence' | 'why') => {
    const token = getToken();
    const res = await fetch(`${API_BASE}/worker/assessments/${assessmentId}/download-report?type=${type}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      let msg = `Download failed (HTTP ${res.status})`;
      try {
        const err = await res.json();
        msg = err.error || msg;
      } catch {}
      throw new Error(msg);
    }
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `GigWala_${type}_${assessmentId}.pdf`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  // Loan Applications
  applyForLoan: (requestedAmount: number, requestedTenureDays: number, purpose: string, assessmentId?: string) =>
    request('/loans/apply', {
      method: 'POST',
      body: JSON.stringify({
        requested_amount: requestedAmount,
        requested_tenure_days: requestedTenureDays,
        purpose,
        assessment_id: assessmentId,
      }),
    }),
  getApplications: () => request('/loans/applications'),
  getApplicationById: (id: string) => request(`/loans/applications/${id}`),
  lenderDecideApplication: (appId: string, decisionData: any) =>
    request(`/loans/applications/${appId}/decision`, {
      method: 'POST',
      body: JSON.stringify(decisionData),
    }),

  // Repayments
  getRepayments: (workerId?: string) =>
    request(`/repayments${workerId ? `?worker_id=${workerId}` : ''}`),
  confirmRepayment: (loanId: string, instalmentId: string, amount: number, externalTxnRef: string, notes?: string) =>
    request(`/repayments/${loanId}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ instalment_id: instalmentId, amount, external_txn_ref: externalTxnRef, notes }),
    }),
  triggerOverdue: (instalmentId: string, reason?: string) =>
    request(`/repayments/instalments/${instalmentId}/overdue`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  decideScheduleRevision: (revisionId: string, decision: 'approved' | 'rejected', notes?: string) =>
    request(`/repayments/revisions/${revisionId}/decide`, {
      method: 'POST',
      body: JSON.stringify({ decision, notes }),
    }),

  // DRUNIX Blockchain
  getDrunixExplorer: () => request('/drunix/explorer'),
  verifyDrunixDigest: (assessmentId: string) => request(`/drunix/verify/${assessmentId}`),

  // Admin
  getAdminStats: () => request('/admin/stats'),
  getAdminUsers: () => request('/admin/users'),
  getAdminAuditLogs: () => request('/admin/audit-logs'),
  resetDemoData: () => request('/admin/reset-demo', { method: 'POST' }),

  // Notifications
  getNotifications: () => request('/notifications'),
  markNotificationRead: (id: string) => request(`/notifications/${id}/read`, { method: 'POST' }),
};
