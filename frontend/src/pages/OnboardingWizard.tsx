import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Link as LinkIcon,
  Loader2,
  RotateCcw,
  Trash2,
  Upload,
  ArrowRight,
  Plus,
} from 'lucide-react';
import { api } from '../api';

interface OnboardingWizardProps {
  t: any;
  onComplete: () => void;
  onNotify: (msg: string) => void;
}

export const OnboardingWizard: React.FC<OnboardingWizardProps> = ({ t, onComplete, onNotify }) => {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [useAi, setUseAi] = useState(true);
  const [busy, setBusy] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<any>(null);
  const [vault, setVault] = useState<any>(null);

  const [linkUrl, setLinkUrl] = useState('');
  const [linkLabel, setLinkLabel] = useState('');

  const primaryInputRef = useRef<HTMLInputElement>(null);
  const extraInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Load current vault on mount so refreshing never traps the user
  useEffect(() => {
    api
      .getVault()
      .then((v) => setVault(v))
      .catch(() => {});
  }, []);

  // Live elapsed timer during CV parsing
  useEffect(() => {
    if (!busy) {
      setElapsedSec(0);
      return;
    }
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [busy]);

  const validateAndUploadCv = async (file: File) => {
    setError(null);
    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.pdf') && !lower.endsWith('.docx')) {
      setError(t.onboarding.invalidFileType);
      return;
    }
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setBusy(true);
    try {
      const res = await api.uploadPrimaryCv(file, useAi, ctrl.signal);
      setResult(res);
      onNotify(`${res.facts_count} ${t.onboarding.extractedCount}`);
      const v = await api.getVault();
      setVault(v);
      setStep(2);
    } catch (e: any) {
      if (e?.name === 'AbortError') {
        setError('Upload cancelled.');
      } else {
        setError(e.message || 'Upload failed');
      }
    } finally {
      setBusy(false);
      if (primaryInputRef.current) primaryInputRef.current.value = '';
    }
  };

  const handleResetWizard = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.resetVault();
      setResult(null);
      const v = await api.getVault();
      setVault(v);
      setStep(1);
      onNotify(t.vault.vaultResetDone);
    } catch (e: any) {
      setError(e.message || 'Reset failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const f = e.dataTransfer.files?.[0];
    if (f) validateAndUploadCv(f);
  };

  const handleExtraFiles = async (files: FileList) => {
    setBusy(true);
    setError(null);
    try {
      for (const file of Array.from(files)) {
        const res = await api.uploadSupplementalDoc(file);
        const fCount = res.facts_added ?? 0;
        onNotify(`${res.filename || res.title} (+${fCount} facts)`);
      }
      const v = await api.getVault();
      setVault(v);
    } catch (e: any) {
      setError(e.message || 'Could not attach document');
    } finally {
      setBusy(false);
      if (extraInputRef.current) extraInputRef.current.value = '';
    }
  };

  const handleAttachLink = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!linkUrl.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.attachProfileLink(linkUrl.trim(), linkLabel.trim());
      const addedCount = res.added_count ?? 1;
      const fCount = res.facts_added ?? 0;
      onNotify(addedCount > 1 ? `Added ${addedCount} links (+${fCount} facts)` : `${res.title || res.url} (+${fCount} facts)`);
      setLinkUrl('');
      setLinkLabel('');
      const v = await api.getVault();
      setVault(v);
    } catch (e: any) {
      setError(e.message || 'Could not attach link');
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteDoc = async (docId: number) => {
    await api.deleteVaultDocument(docId);
    const v = await api.getVault();
    setVault(v);
  };

  const toggleFact = async (factId: string, confirmed: boolean) => {
    await api.updateFact(factId, { confirmed });
    const v = await api.getVault();
    setVault(v);
  };

  const deleteFact = async (factId: string) => {
    await api.deleteFact(factId);
    const v = await api.getVault();
    setVault(v);
  };

  const hasExistingCv = Boolean(vault?.meta?.cv_filename || (vault?.facts?.length ?? 0) > 0);
  const loadedCvName = result?.cv_filename || result?.filename || vault?.meta?.cv_filename || '';

  return (
    <div className="max-w-3xl mx-auto py-6">
      <div className="mb-8 text-center">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-indigo-500/35 bg-indigo-500/10 text-indigo-400 font-mono text-[11px] font-semibold tracking-wider uppercase mb-3">
          <img src="/brand/zyren-mark-2d.png" alt="ŽYREN" className="w-4 h-4 object-contain" />
          <span>ŽYREN FRAME // ONBOARDING</span>
        </div>
        <h1 className="font-display text-2xl font-bold tracking-tight mb-2">{t.onboarding.title}</h1>
        <p className="text-sm text-[var(--text-secondary)] max-w-xl mx-auto">{t.onboarding.subtitle}</p>
      </div>

      {/* Clickable Stepper */}
      <div className="grid grid-cols-3 gap-3 mb-6">
        {[
          { num: 1 as const, label: t.onboarding.step1 },
          { num: 2 as const, label: t.onboarding.step2 },
          { num: 3 as const, label: t.onboarding.step3 },
        ].map((s) => {
          const canJump = s.num === 1 || hasExistingCv;
          return (
            <button
              key={s.num}
              type="button"
              disabled={!canJump || busy}
              onClick={() => canJump && setStep(s.num)}
              className={`card px-4 py-3 flex items-center gap-2.5 text-xs font-semibold transition text-start ${
                step === s.num
                  ? 'border-indigo-500/70 bg-indigo-500/12 text-indigo-400'
                  : step > s.num || (hasExistingCv && s.num === 1)
                    ? 'text-emerald-400 border-emerald-500/35 hover:border-indigo-500/50'
                    : 'text-[var(--text-secondary)] opacity-70'
              }`}
            >
              <span className="w-5 h-5 rounded-full font-mono flex items-center justify-center text-[11px] bg-[var(--bg-elevated)]">
                {step > s.num ? '✓' : s.num}
              </span>
              <span>{s.label}</span>
            </button>
          );
        })}
      </div>

      {error && (
        <div className="mb-4 p-3 rounded-xl border border-rose-500/40 bg-rose-500/10 text-rose-400 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {step === 1 && (
        <div className="card p-6 space-y-4">
          {hasExistingCv && !busy && (
            <div className="p-4 rounded-xl border border-indigo-500/35 bg-indigo-500/10 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div>
                <div className="font-semibold text-indigo-300">{t.onboarding.existingCvBanner}</div>
                <div className="text-[11px] text-[var(--text-secondary)] font-mono mt-0.5">
                  {loadedCvName || 'Career Vault'} ({vault?.facts?.length || 0} facts)
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setStep(2)}
                  className="btn-zyren px-3.5 py-1.5 text-xs"
                >
                  {t.onboarding.continueSteps}
                </button>
                <button
                  type="button"
                  onClick={handleResetWizard}
                  className="btn-ghost px-3.5 py-1.5 text-xs text-rose-400 inline-flex items-center gap-1.5"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>{t.onboarding.wipeAndRestart}</span>
                </button>
              </div>
            </div>
          )}

          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleDrop}
            onClick={() => !busy && primaryInputRef.current?.click()}
            className="frame-slot p-10 text-center cursor-pointer"
          >
            <input
              ref={primaryInputRef}
              type="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) validateAndUploadCv(f);
              }}
            />
            <div className="w-12 h-12 rounded-2xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-400 flex items-center justify-center mx-auto mb-3">
              {busy ? <Loader2 className="w-6 h-6 animate-spin" /> : <Upload className="w-6 h-6" />}
            </div>
            <p className="font-display text-sm font-semibold mb-1">
              {busy ? `${t.onboarding.analyzing} (${elapsedSec}s)` : t.onboarding.dropTitle}
            </p>
            <p className="font-mono text-[11px] text-[var(--text-secondary)] max-w-md mx-auto">
              {busy ? t.onboarding.analyzingSub : t.onboarding.dropSub}
            </p>
            {busy && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  abortRef.current?.abort();
                }}
                className="mt-4 btn-ghost px-4 py-1.5 text-xs text-rose-400"
              >
                {t.common.cancel}
              </button>
            )}
          </div>

          <label className="flex items-center gap-2.5 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
            <input
              type="checkbox"
              checked={useAi}
              disabled={busy}
              onChange={(e) => setUseAi(e.target.checked)}
              className="accent-indigo-500"
            />
            <span>{t.onboarding.useAiParse}</span>
          </label>
        </div>
      )}

      {step === 2 && (
        <div className="card p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-400">
            <div className="flex items-center gap-2.5">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <div>
                <strong className="font-mono">{loadedCvName}</strong> — {result?.facts_count ?? vault?.facts?.length ?? 0}{' '}
                {t.onboarding.extractedCount}
              </div>
            </div>
            <button
              type="button"
              onClick={handleResetWizard}
              className="btn-ghost px-3 py-1 text-[11px] text-rose-400 inline-flex items-center gap-1"
            >
              <RotateCcw className="w-3 h-3" />
              <span>{t.onboarding.wipeAndRestart}</span>
            </button>
          </div>

          <div>
            <h2 className="font-display text-base font-semibold mb-1">{t.onboarding.extrasTitle}</h2>
            <p className="text-xs text-[var(--text-secondary)]">{t.onboarding.extrasSub}</p>
          </div>

          <div className="grid md:grid-cols-2 gap-4">
            <div className="card-elevated p-4 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold">
                <FileText className="w-4 h-4 text-indigo-400" />
                <span>{t.vault.addDoc}</span>
              </div>
              <input
                ref={extraInputRef}
                type="file"
                multiple
                accept=".pdf,.docx,.txt,.md"
                className="hidden"
                onChange={(e) => {
                  if (e.target.files?.length) handleExtraFiles(e.target.files);
                }}
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => extraInputRef.current?.click()}
                className="btn-ghost w-full py-2 text-xs font-medium"
              >
                {busy ? t.common.working : t.vault.addDoc}
              </button>
              <p className="text-[11px] text-[var(--text-secondary)]">
                Supports multiple `.pdf`, `.docx`, `.txt`, `.md` files (certificates, transcripts, portfolios).
              </p>
            </div>

            <form onSubmit={handleAttachLink} className="card-elevated p-4 space-y-2.5">
              <div className="flex items-center justify-between gap-2 text-xs font-semibold">
                <div className="flex items-center gap-2">
                  <LinkIcon className="w-4 h-4 text-violet-400" />
                  <span>{t.vault.addLink}</span>
                </div>
                <span className="font-mono text-[10px] text-[var(--text-secondary)]">Add 1 or many</span>
              </div>
              <textarea
                rows={2}
                value={linkUrl}
                onChange={(e) => setLinkUrl(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !linkUrl.includes('\n')) {
                    e.preventDefault();
                    handleAttachLink();
                  }
                }}
                placeholder={"https://github.com/username\nhttps://linkedin.com/in/username\nhttps://zyrenframe.com"}
                className="input-clean w-full px-3 py-1.5 text-xs resize-none"
              />
              <div className="flex gap-2">
                <input
                  type="text"
                  value={linkLabel}
                  onChange={(e) => setLinkLabel(e.target.value)}
                  placeholder={t.vault.linkLabelPlaceholder}
                  className="input-clean flex-1 px-3 py-1.5 text-xs"
                />
                <button
                  type="submit"
                  disabled={busy || !linkUrl.trim()}
                  className="btn-zyren px-3.5 py-1.5 text-xs inline-flex items-center gap-1"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>{t.common.add}</span>
                </button>
              </div>
            </form>
          </div>

          {/* Live Persisted List of Attached Extra Links & Documents (with Delete button) */}
          {(vault?.documents || []).filter((d: any) => d.doc_role !== 'primary_cv').length > 0 && (
            <div className="space-y-2">
              <div className="font-mono text-[11px] uppercase tracking-wider text-indigo-400 font-semibold">
                Attached Extras ({(vault?.documents || []).filter((d: any) => d.doc_role !== 'primary_cv').length})
              </div>
              <div className="grid sm:grid-cols-2 gap-2">
                {(vault?.documents || [])
                  .filter((d: any) => d.doc_role !== 'primary_cv')
                  .map((d: any) => (
                    <div
                      key={d.id}
                      className="card-elevated px-3 py-2 text-xs flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <div className="font-semibold truncate text-emerald-400">✓ {d.title || d.filename}</div>
                        {d.url && (
                          <a
                            href={d.url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-[11px] text-[var(--text-secondary)] hover:text-indigo-300 truncate block"
                          >
                            {d.url}
                          </a>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDeleteDoc(d.id)}
                        className="p-1 text-[var(--text-secondary)] hover:text-rose-400 shrink-0"
                        title={t.common.delete}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
              </div>
            </div>
          )}

          <div className="flex justify-end pt-2">
            <button
              type="button"
              onClick={() => setStep(3)}
              className="btn-zyren px-5 py-2.5 text-xs inline-flex items-center gap-2"
            >
              <span>{t.onboarding.skipToReview}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="card p-6 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-display text-base font-semibold mb-1">{t.onboarding.reviewTitle}</h2>
              <p className="text-xs text-[var(--text-secondary)]">{t.onboarding.reviewSub}</p>
            </div>
            <button
              type="button"
              onClick={handleResetWizard}
              className="btn-ghost px-3 py-1.5 text-xs text-rose-400 inline-flex items-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>{t.onboarding.wipeAndRestart}</span>
            </button>
          </div>

          {vault?.profile && (
            <div className="card-elevated p-4 grid sm:grid-cols-2 gap-3 text-xs">
              <div>
                <span className="text-[var(--text-secondary)] block text-[11px]">{t.vault.fullName}</span>
                <span className="font-semibold">{vault.profile.displayName || vault.profile.full_name || '—'}</span>
              </div>
              <div>
                <span className="text-[var(--text-secondary)] block text-[11px]">{t.vault.headline}</span>
                <span className="font-semibold">{vault.profile.headline || '—'}</span>
              </div>
              <div className="sm:col-span-2">
                <span className="text-[var(--text-secondary)] block text-[11px]">{t.vault.targetRoles}</span>
                <span>{(vault.profile.targetRoles || vault.profile.target_roles || []).join(', ') || '—'}</span>
              </div>
              <div className="sm:col-span-2">
                <span className="text-[var(--text-secondary)] block text-[11px]">{t.vault.coreSkills}</span>
                <div className="flex flex-wrap gap-1.5 mt-1">
                  {(vault.profile.primaryTrackKeywords || vault.profile.core_skills || []).slice(0, 14).map((sk: string) => (
                    <span
                      key={sk}
                      className="px-2 py-0.5 rounded-md border border-indigo-500/30 bg-indigo-500/12 text-indigo-300 font-mono text-[11px] font-medium"
                    >
                      {sk}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div className="max-h-72 overflow-y-auto space-y-2 pr-1">
            {(vault?.facts || []).map((f: any) => (
              <div
                key={f.id}
                className="flex items-start justify-between gap-2.5 p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/40 text-xs"
              >
                <label className="flex items-start gap-2.5 flex-1 cursor-pointer min-w-0">
                  <input
                    type="checkbox"
                    checked={!!f.confirmed}
                    onChange={(e) => toggleFact(f.id, e.target.checked)}
                    className="mt-0.5 accent-indigo-500"
                  />
                  <div className="flex-1 min-w-0">
                    <span className="font-mono text-[10px] text-indigo-400 mr-2">[{f.id}]</span>
                    <span className={f.confirmed ? '' : 'line-through opacity-50'}>{f.text}</span>
                  </div>
                </label>
                <button
                  type="button"
                  onClick={() => deleteFact(f.id)}
                  className="p-1 text-[var(--text-secondary)] hover:text-rose-400 shrink-0"
                  title={t.common.delete}
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>

          <div className="flex justify-end">
            <button type="button" onClick={onComplete} className="btn-zyren px-6 py-2.5 text-xs">
              {t.onboarding.finishSetup}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
