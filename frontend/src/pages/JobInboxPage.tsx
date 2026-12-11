import React, { useEffect, useState } from 'react';
import {
  Bookmark,
  Building2,
  Check,
  ExternalLink,
  EyeOff,
  FileText,
  Globe,
  Search,
  Sparkles,
  Star,
  X,
  RotateCcw,
} from 'lucide-react';
import { api, type JobDetail, type JobItem, type JobsResponse, type ScopeFilterState } from '../api';
import { DateScopePicker } from '../components/DateScopePicker';

interface JobInboxPageProps {
  t: any;
  isRtl: boolean;
  advanced: boolean;
  scope: ScopeFilterState;
  onScopeChange: (patch: Partial<ScopeFilterState>) => void;
  onResetScope: () => void;
  onNavigate: (page: string) => void;
  onNotify: (msg: string) => void;
  refreshTick: number;
}

export const JobInboxPage: React.FC<JobInboxPageProps> = ({
  t,
  isRtl,
  advanced,
  scope,
  onScopeChange,
  onResetScope,
  onNavigate,
  onNotify,
  refreshTick,
}) => {
  const [res, setRes] = useState<JobsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [busyEval, setBusyEval] = useState(false);
  const [busyAction, setBusyAction] = useState(false);
  const [searchInput, setSearchInput] = useState(scope.q);

  useEffect(() => {
    setSearchInput(scope.q);
  }, [scope.q]);

  // Debounce FTS5 search input
  useEffect(() => {
    const id = setTimeout(() => {
      if (searchInput !== scope.q) {
        onScopeChange({ q: searchInput, page: 1 });
      }
    }, 240);
    return () => clearTimeout(id);
  }, [searchInput]);

  const loadList = async () => {
    setLoading(true);
    try {
      const data = await api.listJobs(scope);
      setRes(data);
      if (data.items.length > 0 && (!selectedId || !data.items.some((j) => j.id === selectedId))) {
        setSelectedId(data.items[0].id);
      } else if (data.items.length === 0) {
        setSelectedId(null);
        setDetail(null);
      }
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadList();
  }, [JSON.stringify(scope), refreshTick]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    api
      .getJob(selectedId)
      .then(setDetail)
      .catch(() => setDetail(null));
  }, [selectedId, refreshTick]);

  const toggleInArray = (arr: string[], val: string) =>
    arr.includes(val) ? arr.filter((x) => x !== val) : [...arr, val];

  const handleEvaluateScope = async () => {
    setBusyEval(true);
    try {
      await api.triggerEvaluate(scope, 25);
      onNotify(t.inbox.evaluateScope + ' ✓');
    } catch (e: any) {
      onNotify(e.message || 'Evaluation failed');
    } finally {
      setBusyEval(false);
    }
  };

  const handleTriage = async (jobId: number, status: string) => {
    setBusyAction(true);
    try {
      await api.triageJob(jobId, status);
      onNotify(`#${jobId} → ${status}`);
      await loadList();
      if (selectedId === jobId) {
        const d = await api.getJob(jobId);
        setDetail(d);
      }
    } catch (e: any) {
      onNotify(e.message || 'Action failed');
    } finally {
      setBusyAction(false);
    }
  };

  const handleApproveAndDraft = async (jobId: number) => {
    setBusyAction(true);
    try {
      await api.draftCoverLetter(jobId);
      onNotify(t.inbox.draftingHint);
      await loadList();
      const d = await api.getJob(jobId);
      setDetail(d);
    } catch (e: any) {
      onNotify(e.message || 'Draft trigger failed');
    } finally {
      setBusyAction(false);
    }
  };

  const handleCompanyStatus = async (
    companyNorm: string,
    companyDisplay: string,
    status: 'neutral' | 'watchlist' | 'muted',
  ) => {
    try {
      await api.setCompanyRule(companyNorm, companyDisplay, status);
      onNotify(`${companyDisplay} → ${status}`);
      await loadList();
      if (detail && detail.company_norm === companyNorm) {
        setDetail({ ...detail, company_status: status });
      }
    } catch (e: any) {
      onNotify(e.message || 'Update failed');
    }
  };

  const tierBadge = (tier: string | null) => {
    if (!tier) return null;
    const map: Record<string, string> = {
      A: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
      B: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
      C: 'bg-slate-500/15 text-slate-400 border-slate-500/30',
    };
    return (
      <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold border ${map[tier] || map.C}`}>
        Tier {tier}
      </span>
    );
  };

  const totalPages = res ? Math.max(1, Math.ceil(res.total / res.page_size)) : 1;

  return (
    <div className="space-y-4">
      {/* Filter & Command Bar */}
      <div className="card p-4 space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[220px]">
            <Search
              className={`w-4 h-4 absolute top-1/2 -translate-y-1/2 text-[var(--text-secondary)] ${
                isRtl ? 'right-3' : 'left-3'
              }`}
            />
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder={t.common.search}
              className={`input-clean w-full py-2 text-xs ${isRtl ? 'pr-9 pl-3' : 'pl-9 pr-3'}`}
            />
          </div>

          <select
            value={scope.sort}
            onChange={(e) => onScopeChange({ sort: e.target.value as any, page: 1 })}
            className="input-clean px-3 py-2 text-xs"
          >
            <option value="newest">{t.inbox.sortNewest}</option>
            <option value="score">{t.inbox.sortScore}</option>
            <option value="company">{t.inbox.sortCompany}</option>
          </select>

          <button
            type="button"
            onClick={onResetScope}
            className="btn-ghost px-3 py-2 text-xs inline-flex items-center gap-1.5"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>{t.common.clearFilters}</span>
          </button>

            <button
              type="button"
              disabled={busyEval || !res?.total}
              onClick={handleEvaluateScope}
              className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5"
            >
            <Sparkles className="w-3.5 h-3.5" />
            <span>{t.inbox.evaluateScope}</span>
          </button>
        </div>

        {/* Date Scope Picker + Secondary Pills */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <DateScopePicker
            scope={scope}
            dateFacets={res?.facets?.dates || []}
            onChange={onScopeChange}
            t={t}
            isRtl={isRtl}
          />

          <div className="flex flex-wrap items-center gap-1.5">
            {(['remote', 'hybrid', 'onsite'] as const).map((wm) => {
              const active = scope.work_modes.includes(wm);
              return (
                <button
                  key={wm}
                  type="button"
                  onClick={() => onScopeChange({ work_modes: toggleInArray(scope.work_modes, wm), page: 1 })}
                  className={`px-2.5 py-1 text-[11px] rounded-lg border transition ${
                    active
                      ? 'border-indigo-500 bg-indigo-500/15 text-indigo-400 font-semibold'
                      : 'border-[var(--border-subtle)] text-[var(--text-secondary)] hover:border-indigo-500/40'
                  }`}
                >
                  {t.inbox[wm]}
                </button>
              );
            })}

            {advanced &&
              (['A', 'B', 'C'] as const).map((tr) => {
                const active = scope.tiers.includes(tr);
                return (
                  <button
                    key={tr}
                    type="button"
                    onClick={() => onScopeChange({ tiers: toggleInArray(scope.tiers, tr), page: 1 })}
                    className={`px-2 py-1 text-[11px] rounded-lg border transition ${
                      active
                        ? 'border-emerald-400 bg-emerald-500/15 text-emerald-400 font-semibold'
                        : 'border-[var(--border-subtle)] text-[var(--text-secondary)]'
                    }`}
                  >
                    Tier {tr}
                  </button>
                );
              })}

            <label className="inline-flex items-center gap-1.5 text-[11px] text-[var(--text-secondary)] px-2 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={!scope.include_noise}
                onChange={(e) => onScopeChange({ include_noise: !e.target.checked, page: 1 })}
                className="accent-indigo-500"
              />
              <span>{t.inbox.hideNoise}</span>
            </label>
          </div>
        </div>
      </div>

      {/* 3-Column Split Pane */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Left Facets Sidebar: Companies & Sources */}
        <aside className="lg:col-span-3 space-y-4">
          {/* Companies Facet */}
          <div className="card p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-1.5 text-xs font-bold">
                <Building2 className="w-3.5 h-3.5 text-indigo-400" />
                <span>{t.inbox.companies}</span>
              </div>
              <select
                value={scope.company_mode}
                onChange={(e) =>
                  onScopeChange({
                    company_mode: e.target.value as any,
                    companies: e.target.value === 'include_only' ? scope.companies : [],
                    page: 1,
                  })
                }
                className="input-clean px-2 py-1 text-[10px]"
              >
                <option value="all_unmuted">{t.inbox.allUnmuted}</option>
                <option value="watchlist_only">{t.inbox.watchlistOnly}</option>
                <option value="include_only">{t.inbox.selectedCompanies}</option>
              </select>
            </div>

            <div className="max-h-56 overflow-y-auto space-y-1 pr-1">
              {(res?.facets?.companies || []).slice(0, 35).map((c) => {
                const picked = scope.companies.includes(c.company_norm);
                return (
                  <div
                    key={c.company_norm}
                    className={`group flex items-center justify-between gap-1 px-2 py-1.5 rounded-lg text-xs transition ${
                      picked
                        ? 'bg-indigo-500/15 text-indigo-400 font-semibold'
                        : c.status === 'muted'
                          ? 'opacity-45 hover:opacity-80'
                          : 'hover:bg-[var(--bg-elevated)]'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        const next = toggleInArray(scope.companies, c.company_norm);
                        onScopeChange({
                          companies: next,
                          company_mode: next.length ? 'include_only' : 'all_unmuted',
                          page: 1,
                        });
                      }}
                      className="flex-1 text-start truncate"
                    >
                      {c.status === 'watchlist' && <span className="text-amber-400 mr-1">★</span>}
                      {c.company}
                    </button>
                    <div className="flex items-center gap-1 shrink-0">
                      <span className="text-[10px] text-[var(--text-secondary)] font-mono">{c.count}</span>
                      <button
                        type="button"
                        title={t.inbox.watchCompany}
                        onClick={() =>
                          handleCompanyStatus(
                            c.company_norm,
                            c.company,
                            c.status === 'watchlist' ? 'neutral' : 'watchlist',
                          )
                        }
                        className="opacity-0 group-hover:opacity-100 p-0.5 hover:text-amber-400"
                      >
                        <Star className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        title={c.status === 'muted' ? t.inbox.unmuteCompany : t.inbox.muteCompany}
                        onClick={() =>
                          handleCompanyStatus(
                            c.company_norm,
                            c.company,
                            c.status === 'muted' ? 'neutral' : 'muted',
                          )
                        }
                        className="opacity-0 group-hover:opacity-100 p-0.5 hover:text-red-400"
                      >
                        <EyeOff className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Sources Facet */}
          <div className="card p-3.5 space-y-2.5">
            <div className="flex items-center gap-1.5 text-xs font-bold">
              <Globe className="w-3.5 h-3.5 text-violet-400" />
              <span>{t.inbox.sources}</span>
            </div>
            <div className="max-h-48 overflow-y-auto space-y-1 pr-1">
              {(res?.facets?.sources || []).map((s) => {
                const picked = scope.sources.includes(s.source_id);
                return (
                  <button
                    key={s.source_id}
                    type="button"
                    onClick={() => onScopeChange({ sources: toggleInArray(scope.sources, s.source_id), page: 1 })}
                    className={`w-full flex items-center justify-between px-2 py-1.5 rounded-lg text-xs transition ${
                      picked
                        ? 'bg-indigo-500/15 text-indigo-400 font-semibold'
                        : 'hover:bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    <span className="truncate">{s.source_id}</span>
                    <span className="text-[10px] font-mono">{s.count}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </aside>

        {/* Center List: Job Cards */}
        <section className="lg:col-span-4 space-y-2.5">
          <div className="flex items-center justify-between px-1 text-xs text-[var(--text-secondary)]">
            <span>
              <strong className="text-[var(--text-primary)]">{res?.total ?? 0}</strong> {t.inbox.matchingJobs}
            </span>
            {totalPages > 1 && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={scope.page <= 1}
                  onClick={() => onScopeChange({ page: scope.page - 1 })}
                  className="btn-ghost px-2 py-0.5 text-[11px]"
                >
                  ‹
                </button>
                <span className="font-mono text-[11px]">
                  {scope.page}/{totalPages}
                </span>
                <button
                  type="button"
                  disabled={scope.page >= totalPages}
                  onClick={() => onScopeChange({ page: scope.page + 1 })}
                  className="btn-ghost px-2 py-0.5 text-[11px]"
                >
                  ›
                </button>
              </div>
            )}
          </div>

          {loading ? (
            <div className="card p-8 text-center text-xs text-[var(--text-secondary)]">{t.common.loading}</div>
          ) : !res?.items?.length ? (
            <div className="card p-8 text-center text-xs text-[var(--text-secondary)]">{t.common.noResults}</div>
          ) : (
            <div className="space-y-2 max-h-[70vh] overflow-y-auto pr-1">
              {res.items.map((job: JobItem) => {
                const active = job.id === selectedId;
                return (
                  <button
                    key={job.id}
                    type="button"
                    onClick={() => setSelectedId(job.id)}
                    className={`w-full text-start card p-3.5 transition ${
                      active ? 'border-indigo-500/70 bg-indigo-500/8 ring-1 ring-indigo-500/30' : 'hover:border-indigo-500/40'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2 mb-1">
                      <span className="font-mono text-[11px] font-semibold text-indigo-400 truncate">{job.company}</span>
                      <div className="flex items-center gap-1 shrink-0">
                        {job.calibrated_score != null && (
                          <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-elevated)]">
                            {Math.round(job.calibrated_score)}
                          </span>
                        )}
                        {tierBadge(job.tier)}
                      </div>
                    </div>

                    <div className="text-xs font-bold leading-snug mb-2 line-clamp-2">{job.title}</div>

                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-[var(--text-secondary)]">
                      <span>{job.posted_day || job.first_seen_at?.slice(0, 10)}</span>
                      <span>•</span>
                      <span className="capitalize">{job.work_mode}</span>
                      <span>•</span>
                      <span className="truncate max-w-[110px]">{job.source_id || job.origin}</span>
                      {job.triage_status !== 'new' && (
                        <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-400 font-semibold uppercase">
                          {job.triage_status}
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Right Reader Pane: Full Details + Approve-First Controls */}
        <section className="lg:col-span-5">
          {!detail ? (
            <div className="card p-10 text-center text-xs text-[var(--text-secondary)]">
              {t.inbox.selectJobPrompt}
            </div>
          ) : (
            <div className="card p-5 space-y-4 max-h-[75vh] overflow-y-auto">
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 font-mono text-xs text-indigo-400 font-semibold">
                      <span>{detail.company}</span>
                      {detail.company_status === 'watchlist' && <span className="text-amber-400">★</span>}
                    </div>
                    <h2 className="font-display text-lg font-bold leading-snug mt-0.5">{detail.title}</h2>
                  </div>
                  {detail.apply_url && (
                    <a
                      href={detail.apply_url}
                      target="_blank"
                      rel="noreferrer"
                      className="btn-ghost px-3 py-1.5 text-[11px] inline-flex items-center gap-1.5 shrink-0"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      <span>{t.common.openExternal}</span>
                    </a>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-secondary)]">
                  <span>{detail.location || '—'}</span>
                  <span>•</span>
                  <span className="capitalize">{detail.work_mode}</span>
                  <span>•</span>
                  <span>
                    {t.inbox.postedOn}: {detail.posted_day || detail.first_seen_at?.slice(0, 10)}
                  </span>
                  <span>•</span>
                  <span>
                    {t.inbox.fromSource}: {detail.source_id || detail.origin}
                  </span>
                </div>
              </div>

              {/* Approve-First Action Bar */}
              <div className="flex flex-wrap items-center gap-2 py-3 border-y border-[var(--border-subtle)]">
                {detail.triage_status === 'ready' || detail.output_status === 'ready' ? (
                  <button
                    type="button"
                    onClick={() => onNavigate('applications')}
                    className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5"
                  >
                    <FileText className="w-3.5 h-3.5" />
                    <span>{t.inbox.viewApplication}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busyAction || detail.triage_status === 'drafting'}
                    onClick={() => handleApproveAndDraft(detail.id)}
                    className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5"
                  >
                    <Check className="w-3.5 h-3.5" />
                    <span>
                      {detail.triage_status === 'drafting' ? t.common.working : t.inbox.approveDraft}
                    </span>
                  </button>
                )}

                <button
                  type="button"
                  disabled={busyAction}
                  onClick={() => handleTriage(detail.id, 'shortlisted')}
                  className="btn-ghost px-3 py-2 text-xs inline-flex items-center gap-1.5"
                >
                  <Bookmark className="w-3.5 h-3.5" />
                  <span>{t.inbox.shortlist}</span>
                </button>

                <button
                  type="button"
                  disabled={busyAction}
                  onClick={() => handleTriage(detail.id, 'rejected')}
                  className="btn-ghost px-3 py-2 text-xs text-red-400 inline-flex items-center gap-1.5"
                >
                  <X className="w-3.5 h-3.5" />
                  <span>{t.inbox.reject}</span>
                </button>

                <button
                  type="button"
                  onClick={() =>
                    handleCompanyStatus(
                      detail.company_norm,
                      detail.company,
                      detail.company_status === 'muted' ? 'neutral' : 'muted',
                    )
                  }
                  className="btn-ghost px-3 py-2 text-xs inline-flex items-center gap-1.5"
                >
                  <EyeOff className="w-3.5 h-3.5" />
                  <span>
                    {detail.company_status === 'muted' ? t.inbox.unmuteCompany : t.inbox.muteCompany}
                  </span>
                </button>
              </div>

              {/* AI Evaluation Card */}
              <div className="card-elevated p-3.5 space-y-2">
                <div className="flex items-center justify-between text-xs font-bold">
                  <span>{t.inbox.whyScore}</span>
                  <div className="flex items-center gap-1.5">
                    {detail.calibrated_score != null && (
                      <span className="font-mono text-indigo-400">{detail.calibrated_score}/100</span>
                    )}
                    {tierBadge(detail.tier)}
                    {detail.eligibility_verdict && (
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                          detail.eligibility_verdict === 'ELIGIBLE'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : detail.eligibility_verdict === 'INELIGIBLE'
                              ? 'bg-red-500/15 text-red-400'
                              : 'bg-amber-500/15 text-amber-400'
                        }`}
                      >
                        {detail.eligibility_verdict}
                      </span>
                    )}
                  </div>
                </div>

                {detail.eligibility_reason ? (
                  <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                    {detail.eligibility_reason}
                  </p>
                ) : (
                  <p className="text-xs text-[var(--text-secondary)]">{t.inbox.noEvaluationYet}</p>
                )}

                {detail.requirements?.length > 0 && (
                  <div className="pt-2 border-t border-[var(--border-subtle)] space-y-1">
                    <div className="text-[11px] font-semibold">{t.inbox.requirementsMatch}</div>
                    {detail.requirements.slice(0, 8).map((rq, idx) => (
                      <div key={idx} className="text-[11px] flex items-start gap-2">
                        <span
                          className={`shrink-0 font-bold ${
                            rq.status === 'matched'
                              ? 'text-emerald-400'
                              : rq.status === 'partial'
                                ? 'text-amber-400'
                                : 'text-red-400'
                          }`}
                        >
                          {rq.status === 'matched' ? '✓' : rq.status === 'partial' ? '~' : '✗'}
                        </span>
                        <span className="text-[var(--text-secondary)]">
                          {rq.req || rq.requirement}
                          {rq.fact_id && <span className="font-mono text-indigo-400 ml-1">[{rq.fact_id}]</span>}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Full Job Description */}
              <div className="space-y-1.5">
                <div className="text-xs font-bold">Job Description</div>
                <div className="text-xs text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed">
                  {detail.description}
                </div>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
