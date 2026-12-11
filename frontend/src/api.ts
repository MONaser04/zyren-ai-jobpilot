export interface JobItem {
  id: number;
  company: string;
  company_norm: string;
  title: string;
  location: string;
  country: string;
  work_mode: string;
  employment_type: string;
  seniority: string;
  language: string;
  salary_text: string;
  track_tags: string[];
  noise_flags: string[];
  posted_at: string;
  posted_day: string;
  first_seen_at: string;
  origin: string;
  source_id: string;
  apply_url: string;
  triage_status: string;
  snippet: string;
  company_status: 'neutral' | 'watchlist' | 'muted';
  calibrated_score: number | null;
  tier: string | null;
  eligibility_verdict: string | null;
  eligibility_reason: string | null;
  decision_verdict: string | null;
  output_status: string | null;
  docx_path: string | null;
  pdf_path: string | null;
}

export interface JobDetail extends JobItem {
  description: string;
  user_notes: string;
  bm25_score: number | null;
  cosine_score: number | null;
  rerank_logit: number | null;
  decision_quote: string | null;
  eligibility_quote: string | null;
  requirements: Array<{
    req?: string;
    requirement?: string;
    fact_id?: string | null;
    status?: string;
    note?: string;
  }>;
  analyzer_model: string | null;
  same_family_degraded: number | null;
  output_language: string | null;
  output: {
    language?: string;
    slots?: Record<string, string>;
    gate1?: { passed: boolean; violations: string[]; word_count?: number };
    gate2?: { passed: boolean; issues?: string[]; skipped?: boolean; model?: string };
    passed?: boolean;
    edited_by_user?: boolean;
    drafter_model?: string;
  } | null;
  listings: Array<{
    source_id: string;
    listing_url: string;
    first_seen_at: string;
    last_seen_at: string;
  }>;
}

export interface ScopeFilterState {
  q: string;
  date_mode: 'all' | 'relative_hours' | 'relative_days' | 'specific_dates' | 'range';
  relative_hours?: number;
  relative_days?: number;
  specific_dates: string[];
  date_from: string;
  date_to: string;
  sources: string[];
  company_mode: 'all_unmuted' | 'watchlist_only' | 'include_only' | 'all';
  companies: string[];
  exclude_companies: string[];
  work_modes: string[];
  employment_types: string[];
  triage_statuses: string[];
  tiers: string[];
  eligibility_verdicts: string[];
  include_noise: boolean;
  sort: 'newest' | 'score' | 'company';
  page: number;
  page_size: number;
}

export interface JobsResponse {
  total: number;
  page: number;
  page_size: number;
  items: JobItem[];
  facets: {
    dates: Array<{ date: string; count: number }>;
    companies: Array<{ company_norm: string; company: string; count: number; status: 'neutral' | 'watchlist' | 'muted' }>;
    sources: Array<{ source_id: string; origin: string; count: number }>;
  };
}

export interface OverviewResponse {
  onboarding_completed: boolean;
  confirmed_facts: number;
  sources_enabled: number;
  fresh_24h: number;
  totals: {
    total_jobs: number;
    open_jobs: number;
    inbox_new: number;
    shortlisted: number;
    active_apps: number;
    applied: number;
    active_companies: number;
  };
  tiers: {
    tier_a: number;
    tier_b: number;
    tier_c: number;
    eligible: number;
    unclear: number;
  };
  today_spend: {
    utc_date: string;
    llm_calls: number;
    retrieval_calls: number;
    ai_passes: number;
    drafts_created: number;
  };
  recent_runs: Array<{
    id: number;
    started_at: string;
    ended_at: string | null;
    run_type: string;
    trigger_src: string;
    status: string;
    error: string | null;
  }>;
}

export interface ScopePreset {
  id: number;
  name: string;
  description: string;
  is_auto_default: boolean;
  scope: Partial<ScopeFilterState>;
  auto_draft: boolean;
  auto_draft_tiers: string[];
  daily_ai_cap: number;
  daily_draft_cap: number;
  updated_at: string;
}

export interface LiveEvent {
  type: string;
  message: string;
  ts: string;
  run_id?: number;
  stage?: string;
  progress?: number;
  total?: number;
  data?: Record<string, unknown>;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: init?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      detail = err.detail || err.message || detail;
    } catch {
      // ignore non-json
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function buildJobsQuery(scope: Partial<ScopeFilterState>): string {
  const sp = new URLSearchParams();
  if (scope.q) sp.set('q', scope.q);
  if (scope.date_mode) sp.set('date_mode', scope.date_mode);
  if (scope.date_mode === 'relative_hours' && scope.relative_hours) sp.set('relative_hours', String(scope.relative_hours));
  if (scope.date_mode === 'relative_days' && scope.relative_days) sp.set('relative_days', String(scope.relative_days));
  if (scope.date_mode === 'specific_dates' && scope.specific_dates?.length) sp.set('specific_dates', scope.specific_dates.join(','));
  if (scope.date_mode === 'range') {
    if (scope.date_from) sp.set('date_from', scope.date_from);
    if (scope.date_to) sp.set('date_to', scope.date_to);
  }
  if (scope.sources?.length) sp.set('sources', scope.sources.join(','));
  if (scope.company_mode) sp.set('company_mode', scope.company_mode);
  if (scope.companies?.length) sp.set('companies', scope.companies.join(','));
  if (scope.exclude_companies?.length) sp.set('exclude_companies', scope.exclude_companies.join(','));
  if (scope.work_modes?.length) sp.set('work_modes', scope.work_modes.join(','));
  if (scope.employment_types?.length) sp.set('employment_types', scope.employment_types.join(','));
  if (scope.triage_statuses?.length) sp.set('triage_statuses', scope.triage_statuses.join(','));
  if (scope.tiers?.length) sp.set('tiers', scope.tiers.join(','));
  if (scope.eligibility_verdicts?.length) sp.set('eligibility_verdicts', scope.eligibility_verdicts.join(','));
  if (scope.include_noise === false) sp.set('include_noise', 'false');
  if (scope.sort) sp.set('sort', scope.sort);
  if (scope.page) sp.set('page', String(scope.page));
  if (scope.page_size) sp.set('page_size', String(scope.page_size));
  return sp.toString();
}

export const api = {
  getOverview: () => request<OverviewResponse>('/api/overview'),
  listJobs: (scope: Partial<ScopeFilterState>) => request<JobsResponse>(`/api/jobs?${buildJobsQuery(scope)}`),
  getJob: (jobId: number) => request<JobDetail>(`/api/jobs/${jobId}`),
  triageJob: (jobId: number, status: string, notes?: string) =>
    request<{ ok: boolean; cleaned_bundle?: boolean }>(`/api/jobs/${jobId}/triage`, {
      method: 'POST',
      body: JSON.stringify({ status, notes }),
    }),
  bulkTriage: (jobIds: number[], status: string) =>
    request<{ ok: boolean; updated: number }>('/api/jobs/bulk-triage', {
      method: 'POST',
      body: JSON.stringify({ job_ids: jobIds, status }),
    }),
  draftCoverLetter: (jobId: number, language?: string, via_n8n = false) =>
    request<{ ok: boolean; status: string; dispatched_via: string }>(`/api/jobs/${jobId}/draft`, {
      method: 'POST',
      body: JSON.stringify({ language: language || null, via_n8n }),
    }),
  listApplications: () => request<{ items: any[] }>('/api/applications'),
  updateApplicationSlots: (jobId: number, language: string, slots: Record<string, string>) =>
    request<{ ok: boolean; gate1: any; export: any }>(`/api/applications/${jobId}/slots`, {
      method: 'PUT',
      body: JSON.stringify({ language, slots }),
    }),

  listCompanies: (q = '', status = '') => {
    const sp = new URLSearchParams();
    if (q) sp.set('q', q);
    if (status) sp.set('status', status);
    return request<{ items: any[] }>(`/api/companies?${sp.toString()}`);
  },
  setCompanyRule: (companyNorm: string, displayName: string, status: 'neutral' | 'watchlist' | 'muted', reason = '') =>
    request<{ ok: boolean }>(`/api/companies/${encodeURIComponent(companyNorm)}`, {
      method: 'PUT',
      body: JSON.stringify({ display_name: displayName, status, reason }),
    }),

  listSources: () => request<{ items: any[] }>('/api/sources'),
  createSource: (payload: any) => request<{ ok: boolean; id: string }>('/api/sources', { method: 'POST', body: JSON.stringify(payload) }),
  patchSource: (id: string, payload: any) => request<{ ok: boolean }>(`/api/sources/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteSource: (id: string) => request<{ ok: boolean }>(`/api/sources/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  listDiscovery: (status = 'discovered') => request<{ items: any[] }>(`/api/discovery?status=${encodeURIComponent(status)}`),
  runDiscovery: (providers: string[], keyword = '') =>
    request<{ ok: boolean; found: number; added: number }>('/api/discovery/run', {
      method: 'POST',
      body: JSON.stringify({ providers, keyword }),
    }),
  actOnDiscovery: (id: number, action: 'add' | 'ignore') =>
    request<{ ok: boolean }>(`/api/discovery/${id}/action`, { method: 'POST', body: JSON.stringify({ action }) }),

  uploadPrimaryCv: (file: File, useLlm = true, signal?: AbortSignal) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<any>(`/api/onboarding/cv?use_llm=${useLlm ? 'true' : 'false'}`, {
      method: 'POST',
      body: fd,
      signal,
    });
  },
  uploadSupplementalDoc: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<any>('/api/onboarding/document', { method: 'POST', body: fd });
  },
  attachProfileLink: (url: string, label = '') =>
    request<any>('/api/onboarding/link', { method: 'POST', body: JSON.stringify({ url, label }) }),
  reanalyzeCv: () => request<any>('/api/onboarding/reanalyze', { method: 'POST' }),

  getVault: () => request<any>('/api/vault'),
  createFact: (text: string, category = 'general') =>
    request<any>('/api/vault/facts', { method: 'POST', body: JSON.stringify({ text, category }) }),
  updateFact: (factId: string, patch: { text?: string; confirmed?: boolean; category?: string }) =>
    request<any>(`/api/vault/facts/${encodeURIComponent(factId)}`, { method: 'PUT', body: JSON.stringify(patch) }),
  deleteFact: (factId: string) =>
    request<any>(`/api/vault/facts/${encodeURIComponent(factId)}`, { method: 'DELETE' }),
  deleteVaultDocument: (docId: number) =>
    request<any>(`/api/vault/documents/${docId}`, { method: 'DELETE' }),
  resetVault: () => request<any>('/api/vault/reset', { method: 'POST' }),
  resetJobs: () => request<any>('/api/system/reset-jobs', { method: 'POST' }),
  factoryReset: () => request<any>('/api/system/factory-reset', { method: 'POST' }),

  listPresets: () => request<{ items: ScopePreset[] }>('/api/presets'),
  createPreset: (payload: Partial<ScopePreset>) =>
    request<{ ok: boolean; id: number }>('/api/presets', { method: 'POST', body: JSON.stringify(payload) }),
  updatePreset: (id: number, payload: Partial<ScopePreset>) =>
    request<{ ok: boolean; id: number }>(`/api/presets/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deletePreset: (id: number) => request<{ ok: boolean }>(`/api/presets/${id}`, { method: 'DELETE' }),

  getSettings: () => request<any>('/api/settings'),
  putSettings: (patch: any) => request<any>('/api/settings', { method: 'PUT', body: JSON.stringify(patch) }),

  getProviders: () => request<{ providers: Record<string, any>; routing: Record<string, any> }>('/api/providers'),
  putProviders: (patch: any) => request<any>('/api/providers', { method: 'PUT', body: JSON.stringify(patch) }),
  listProviderModels: (providerId: string, refresh = false) =>
    request<{ ok: boolean; provider_id: string; live: boolean; count: number; models: string[]; error?: string }>(
      `/api/providers/${encodeURIComponent(providerId)}/models?refresh=${refresh ? 'true' : 'false'}`,
    ),
  createCustomProvider: (payload: { label: string; base_url: string; protocol: string; api_key?: string; rpm_limit?: number }) =>
    request<{ ok: boolean; provider_id: string; live_models: any }>('/api/providers/custom', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteCustomProvider: (providerId: string) =>
    request<{ ok: boolean }>(`/api/providers/custom/${encodeURIComponent(providerId)}`, { method: 'DELETE' }),
  saveSecret: (env_var: string, value: string) =>
    request<{ ok: boolean; configured: boolean }>('/api/providers/secret', { method: 'POST', body: JSON.stringify({ env_var, value }) }),
  testProvider: (provider_id: string, model_id?: string, stage?: string) =>
    request<{ ok: boolean; latency_ms?: number; detail?: string; error?: string; model?: string }>('/api/providers/test', {
      method: 'POST',
      body: JSON.stringify({ provider_id, model_id: model_id || null, stage: stage || null }),
    }),

  triggerHarvest: (source_ids?: string[], via_n8n = false) =>
    request<{ ok: boolean; dispatched_via: string }>('/api/pipeline/harvest', {
      method: 'POST',
      body: JSON.stringify({ source_ids: source_ids || null, via_n8n }),
    }),
  triggerEvaluate: (scope: Partial<ScopeFilterState>, ai_cap = 25, job_ids?: number[], via_n8n = false) =>
    request<{ ok: boolean; dispatched_via: string }>('/api/pipeline/evaluate', {
      method: 'POST',
      body: JSON.stringify({ scope, ai_cap, job_ids: job_ids || null, via_n8n }),
    }),
  triggerScopedAuto: (preset_id?: number, via_n8n = false) =>
    request<{ ok: boolean; dispatched_via: string }>('/api/pipeline/scoped-auto', {
      method: 'POST',
      body: JSON.stringify({ preset_id: preset_id || null, via_n8n }),
    }),
  triggerMaintenance: () => request<any>('/api/pipeline/maintenance', { method: 'POST' }),
};
