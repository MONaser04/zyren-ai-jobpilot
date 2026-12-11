import React, { useEffect, useState } from 'react';
import {
  CheckCircle2,
  Download,
  ExternalLink,
  FileText,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { api } from '../api';

interface ApplicationsPageProps {
  t: any;
  onNotify: (msg: string) => void;
  refreshTick: number;
}

const SLOT_FIELDS = [
  { key: 'job_title', labelKey: 'slotSubject', multiline: false },
  { key: 'salutation', labelKey: 'slotSalutation', multiline: false },
  { key: 'opening_hook', labelKey: 'slotOpening', multiline: true },
  { key: 'academic_skill_bridge', labelKey: 'slotBody1', multiline: true },
  { key: 'practical_experience_paragraph', labelKey: 'slotBody2', multiline: true },
  { key: 'company_fit_value_paragraph', labelKey: 'slotClosing', multiline: true },
  { key: 'closing_availability_and_cta', labelKey: 'slotAvailability', multiline: true },
];

export const ApplicationsPage: React.FC<ApplicationsPageProps> = ({ t, onNotify, refreshTick }) => {
  const [items, setItems] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [slots, setSlots] = useState<Record<string, string>>({});
  const [lang, setLang] = useState('en');
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const res = await api.listApplications();
      const list = res.items || [];
      setItems(list);
      if (list.length > 0 && (!selectedId || !list.some((x: any) => x.job_id === selectedId))) {
        selectItem(list[0]);
      } else if (selectedId) {
        const found = list.find((x: any) => x.job_id === selectedId);
        if (found) selectItem(found);
      }
    } catch {
      // ignore
    }
  };

  const selectItem = (item: any) => {
    setSelectedId(item.job_id);
    setLang(item.language || item.output?.language || 'en');
    setSlots(item.output?.slots || {});
  };

  useEffect(() => {
    load();
  }, [refreshTick]);

  const activeItem = items.find((x) => x.job_id === selectedId) || null;

  const handleSaveSlots = async () => {
    if (!activeItem) return;
    setBusy(true);
    try {
      const res = await api.updateApplicationSlots(activeItem.job_id, lang, slots);
      onNotify(res.gate1?.passed ? t.applications.gate1Pass : t.applications.gate1Fail);
      await load();
    } catch (e: any) {
      onNotify(e.message || 'Save failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDraft = async (jobId: number) => {
    setBusy(true);
    try {
      await api.draftCoverLetter(jobId, lang);
      onNotify(t.inbox.draftingHint);
      await load();
    } catch (e: any) {
      onNotify(e.message || 'Draft failed');
    } finally {
      setBusy(false);
    }
  };

  const handleMarkApplied = async (jobId: number) => {
    await api.triageJob(jobId, 'applied');
    onNotify(t.inbox.markApplied + ' ✓');
    await load();
  };

  return (
    <div className="space-y-5 max-w-6xl mx-auto">
      <div>
        <p className="zyren-kicker mb-1">ŽYREN FRAME // APPLICATIONS</p>
        <h1 className="font-display text-2xl font-bold tracking-tight">{t.applications.title}</h1>
        <p className="text-xs text-[var(--text-secondary)] mt-1">{t.applications.subtitle}</p>
      </div>

      {!items.length ? (
        <div className="card p-12 text-center text-xs text-[var(--text-secondary)]">
          <FileText className="w-8 h-8 mx-auto mb-3 opacity-40" />
          <p>{t.applications.empty}</p>
        </div>
      ) : (
        <div className="grid lg:grid-cols-12 gap-4 items-start">
          {/* Application List */}
          <div className="lg:col-span-4 space-y-2 max-h-[75vh] overflow-y-auto pr-1">
            {items.map((item) => {
              const active = item.job_id === selectedId;
              return (
                <button
                  key={item.job_id}
                  type="button"
                  onClick={() => selectItem(item)}
                  className={`w-full text-start card p-3.5 transition ${
                    active ? 'border-indigo-500/70 bg-indigo-500/8 ring-1 ring-indigo-500/30' : 'hover:border-indigo-500/40'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="font-mono text-[11px] font-semibold text-indigo-400 truncate">{item.company}</span>
                    <span className="px-2 py-0.5 rounded text-[10px] uppercase font-bold bg-[var(--bg-elevated)]">
                      {item.triage_status}
                    </span>
                  </div>
                  <div className="text-xs font-bold line-clamp-2 mb-1.5">{item.title}</div>
                  <div className="flex items-center justify-between text-[10px] text-[var(--text-secondary)]">
                    <span>{item.posted_day || '—'}</span>
                    {item.docx_path && <span className="text-emerald-400 font-semibold">DOCX Ready</span>}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Inline Cover Letter Editor & Export Controls */}
          <div className="lg:col-span-8">
            {activeItem && (
              <div className="card p-5 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-[var(--border-subtle)]">
                  <div>
                    <div className="font-mono text-xs font-semibold text-indigo-400">{activeItem.company}</div>
                    <h2 className="font-display text-lg font-bold">{activeItem.title}</h2>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {activeItem.apply_url && (
                      <a
                        href={activeItem.apply_url}
                        target="_blank"
                        rel="noreferrer"
                        className="btn-ghost px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        <span>{t.common.openExternal}</span>
                      </a>
                    )}
                    {activeItem.triage_status !== 'applied' && (
                      <button
                        type="button"
                        onClick={() => handleMarkApplied(activeItem.job_id)}
                        className="btn-ghost px-3 py-1.5 text-xs text-emerald-400 inline-flex items-center gap-1.5"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>{t.inbox.markApplied}</span>
                      </button>
                    )}
                  </div>
                </div>

                {!activeItem.output?.slots ? (
                  <div className="card-elevated p-8 text-center space-y-3">
                    <p className="text-xs text-[var(--text-secondary)]">{t.applications.notDraftedYet}</p>
                    <button
                      type="button"
                      disabled={busy || activeItem.triage_status === 'drafting'}
                      onClick={() => handleDraft(activeItem.job_id)}
                      className="btn-zyren px-5 py-2 text-xs inline-flex items-center gap-2"
                    >
                      <Sparkles className="w-4 h-4" />
                      <span>
                        {activeItem.triage_status === 'drafting' ? t.common.working : t.applications.writeNow}
                      </span>
                    </button>
                  </div>
                ) : (
                  <>
                    {/* Gate 1 & Gate 2 Badges + Downloads */}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        {activeItem.output?.gate1?.passed ? (
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/15 text-emerald-400 text-[11px] font-semibold">
                            <ShieldCheck className="w-3.5 h-3.5" />
                            <span>{t.applications.gate1Pass}</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-500/15 text-amber-400 text-[11px] font-semibold">
                            <ShieldAlert className="w-3.5 h-3.5" />
                            <span>{t.applications.gate1Fail}</span>
                          </span>
                        )}

                        {activeItem.output?.gate2?.passed && !activeItem.output?.gate2?.skipped ? (
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-sky-500/15 text-sky-400 text-[11px] font-semibold">
                            <ShieldCheck className="w-3.5 h-3.5" />
                            <span>{t.applications.gate2Pass}</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-elevated)] text-[var(--text-secondary)] text-[11px]">
                            <span>{t.applications.gate2Pending}</span>
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        {activeItem.docx_path && (
                          <a
                            href={`/api/applications/${activeItem.job_id}/download/docx`}
                            className="btn-zyren px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
                          >
                            <Download className="w-3.5 h-3.5" />
                            <span>{t.applications.downloadDocx}</span>
                          </a>
                        )}
                        {activeItem.pdf_path && (
                          <a
                            href={`/api/applications/${activeItem.job_id}/download/pdf`}
                            className="btn-ghost px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
                          >
                            <Download className="w-3.5 h-3.5" />
                            <span>{t.applications.downloadPdf}</span>
                          </a>
                        )}
                      </div>
                    </div>

                    {activeItem.output?.gate1?.violations?.length > 0 && (
                      <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-400 text-xs space-y-1">
                        {activeItem.output.gate1.violations.map((v: string, idx: number) => (
                          <div key={idx}>• {v}</div>
                        ))}
                      </div>
                    )}

                    {/* Slot Editor */}
                    <div className="space-y-3">
                      {SLOT_FIELDS.map((sf) => (
                        <div key={sf.key}>
                          <label className="block text-[11px] font-semibold text-[var(--text-secondary)] mb-1">
                            {t.applications[sf.labelKey]}
                          </label>
                          {sf.multiline ? (
                            <textarea
                              rows={3}
                              value={slots[sf.key] || ''}
                              onChange={(e) => setSlots({ ...slots, [sf.key]: e.target.value })}
                              className="input-clean w-full px-3 py-2 text-xs leading-relaxed"
                            />
                          ) : (
                            <input
                              type="text"
                              value={slots[sf.key] || ''}
                              onChange={(e) => setSlots({ ...slots, [sf.key]: e.target.value })}
                              className="input-clean w-full px-3 py-2 text-xs"
                            />
                          )}
                        </div>
                      ))}
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleDraft(activeItem.job_id)}
                        className="btn-ghost px-4 py-2 text-xs inline-flex items-center gap-1.5"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                        <span>{t.applications.redraft}</span>
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={handleSaveSlots}
                        className="btn-zyren px-5 py-2 text-xs inline-flex items-center gap-1.5"
                      >
                        <Save className="w-3.5 h-3.5" />
                        <span>{t.applications.saveAndRerender}</span>
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
