import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  FileText,
  Link as LinkIcon,
  Loader2,
  Pencil,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  Upload,
  ArrowRight,
  Plus,
  X,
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

  // Editable Step 3 Profile state
  const [profileForm, setProfileForm] = useState({
    displayName: '',
    headline: '',
    senderCity: '',
    targetRoles: '',
    coreSkills: '',
  });
  const [editingFactId, setEditingFactId] = useState<string | null>(null);
  const [editingFactText, setEditingFactText] = useState('');
  const [newFactText, setNewFactText] = useState('');

  const primaryInputRef = useRef<HTMLInputElement>(null);
  const extraInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const syncVaultState = (v: any) => {
    setVault(v);
    const p = v?.profile || {};
    setProfileForm({
      displayName: p.displayName || p.full_name || '',
      headline: p.headline || '',
      senderCity: p.senderCity || p.city || '',
      targetRoles: (p.targetRoles || p.target_roles || []).join(', '),
      coreSkills: (p.primaryTrackKeywords || p.core_skills || []).join(', '),
    });
  };

  useEffect(() => {
    api
      .getVault()
      .then(syncVaultState)
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!busy) {
      setElapsedSec(0);
      return;
    }
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [busy]);

  const splitCsv = (s: string) =>
    s
      .split(',')
      .map((x) => x.trim())
      .filter(Boolean);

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
      onNotify(
        res.used_ai_analysis
          ? `${res.facts_count} ${t.onboarding.extractedCount} (${res.ai_model_used})`
          : `${res.facts_count} ${t.onboarding.extractedCount} (local fallback)`,
      );
      const v = await api.getVault();
      syncVaultState(v);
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

  const handleReanalyzeWithAi = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.reanalyzeCv();
      setResult(res);
      const v = await api.getVault();
      syncVaultState(v);
      if (res.used_ai_analysis) {
        onNotify(`✓ Re-analyzed with AI (${res.ai_model_used}) — ${res.facts_count} facts`);
      } else {
        setError(`AI analysis failed: ${res.ai_error || 'Check Settings & AI provider keys/models.'}`);
      }
    } catch (e: any) {
      setError(e.message || 'AI re-analysis failed');
    } finally {
      setBusy(false);
    }
  };

  const handleResetWizard = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.resetVault();
      setResult(null);
      const v = await api.getVault();
      syncVaultState(v);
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
      syncVaultState(v);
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
      syncVaultState(v);
    } catch (e: any) {
      setError(e.message || 'Could not attach link');
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteDoc = async (docId: number) => {
    await api.deleteVaultDocument(docId);
    const v = await api.getVault();
    syncVaultState(v);
  };

  const handleSaveProfileEdits = async () => {
    setBusy(true);
    try {
      await api.putSettings({
        profile: {
          displayName: profileForm.displayName.trim(),
          headline: profileForm.headline.trim(),
          senderCity: profileForm.senderCity.trim(),
          targetRoles: splitCsv(profileForm.targetRoles),
          primaryTrackKeywords: splitCsv(profileForm.coreSkills),
        },
      });
      const v = await api.getVault();
      syncVaultState(v);
      onNotify(t.common.saved);
    } catch (e: any) {
      setError(e.message || 'Save failed');
    } finally {
      setBusy(false);
    }
  };

  const handleFinishSetup = async () => {
    await handleSaveProfileEdits();
    onComplete();
  };

  const toggleFact = async (factId: string, confirmed: boolean) => {
    await api.updateFact(factId, { confirmed });
    const v = await api.getVault();
    syncVaultState(v);
  };

  const handleSaveEditedFact = async (factId: string) => {
    if (!editingFactText.trim()) return;
    await api.updateFact(factId, { text: editingFactText.trim() });
    setEditingFactId(null);
    setEditingFactText('');
    const v = await api.getVault();
    syncVaultState(v);
    onNotify(t.common.saved);
  };

  const handleAddFact = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFactText.trim()) return;
    await api.createFact(newFactText.trim(), 'experience');
    setNewFactText('');
    const v = await api.getVault();
    syncVaultState(v);
  };

  const deleteFact = async (factId: string) => {
    await api.deleteFact(factId);
    const v = await api.getVault();
    syncVaultState(v);
  };

  const hasExistingCv = Boolean(vault?.meta?.cv_filename || (vault?.facts?.length ?? 0) > 0);
  const loadedCvName = result?.cv_filename || result?.filename || vault?.meta?.cv_filename || '';
  const aiModelUsed = result?.ai_model_used || vault?.profile?.lastAiModel || '';
  const aiError = result?.ai_error || vault?.profile?.lastAiError || '';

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
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={handleReanalyzeWithAi}
                className="btn-zyren px-3.5 py-1.5 text-xs inline-flex items-center gap-1.5"
              >
                {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                <span>{busy ? `${t.common.working} (${elapsedSec}s)` : 'Re-Analyze CV + Links with AI'}</span>
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={handleResetWizard}
                className="btn-ghost px-3 py-1.5 text-xs text-rose-400 inline-flex items-center gap-1.5"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>{t.onboarding.wipeAndRestart}</span>
              </button>
            </div>
          </div>

          {/* Transparent AI Status Indicator — NEVER hide AI fallback */}
          {aiModelUsed ? (
            <div className="px-3.5 py-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-400 text-xs font-mono flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>AI Extracted via {aiModelUsed}</span>
            </div>
          ) : (
            <div className="px-3.5 py-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 text-amber-300 text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <div>
                <strong>Basic local parser was used (AI did not run).</strong>{' '}
                {aiError ? <span className="font-mono text-[11px] block mt-0.5 opacity-90">{aiError}</span> : null}
                <span className="block text-[11px] opacity-85 mt-0.5">
                  Click &quot;Re-Analyze CV + Links with AI&quot; above or edit every field directly below.
                </span>
              </div>
            </div>
          )}

          {/* Fully Editable Profile Form */}
          <div className="card-elevated p-4 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[11px] uppercase tracking-wider text-indigo-400 font-semibold">
                {t.vault.profileSection}
              </span>
              <button
                type="button"
                disabled={busy}
                onClick={handleSaveProfileEdits}
                className="btn-ghost px-3 py-1 text-[11px] inline-flex items-center gap-1"
              >
                <Save className="w-3 h-3 text-indigo-400" />
                <span>{t.common.save}</span>
              </button>
            </div>
            <div className="grid sm:grid-cols-3 gap-3">
              <div>
                <label className="text-[var(--text-secondary)] block text-[11px] mb-1">{t.vault.fullName}</label>
                <input
                  value={profileForm.displayName}
                  onChange={(e) => setProfileForm({ ...profileForm, displayName: e.target.value })}
                  className="input-clean w-full px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="text-[var(--text-secondary)] block text-[11px] mb-1">{t.vault.headline}</label>
                <input
                  value={profileForm.headline}
                  onChange={(e) => setProfileForm({ ...profileForm, headline: e.target.value })}
                  className="input-clean w-full px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="text-[var(--text-secondary)] block text-[11px] mb-1">{t.vault.city}</label>
                <input
                  value={profileForm.senderCity}
                  onChange={(e) => setProfileForm({ ...profileForm, senderCity: e.target.value })}
                  className="input-clean w-full px-3 py-1.5 text-xs"
                />
              </div>
              <div className="sm:col-span-3">
                <label className="text-[var(--text-secondary)] block text-[11px] mb-1">{t.vault.targetRoles}</label>
                <input
                  value={profileForm.targetRoles}
                  onChange={(e) => setProfileForm({ ...profileForm, targetRoles: e.target.value })}
                  placeholder="AI Engineer, Python Backend Developer, Student Research Assistant (HiWi)..."
                  className="input-clean w-full px-3 py-1.5 text-xs"
                />
              </div>
              <div className="sm:col-span-3">
                <label className="text-[var(--text-secondary)] block text-[11px] mb-1">{t.vault.coreSkills}</label>
                <input
                  value={profileForm.coreSkills}
                  onChange={(e) => setProfileForm({ ...profileForm, coreSkills: e.target.value })}
                  placeholder="Python, TypeScript, FastAPI, Docker, CUDA, PyTorch..."
                  className="input-clean w-full px-3 py-1.5 text-xs"
                />
              </div>
            </div>
          </div>

          {/* Add New Fact Inline */}
          <form onSubmit={handleAddFact} className="flex gap-2">
            <input
              value={newFactText}
              onChange={(e) => setNewFactText(e.target.value)}
              placeholder={t.vault.addFactPlaceholder}
              className="input-clean flex-1 px-3 py-2 text-xs"
            />
            <button type="submit" disabled={!newFactText.trim()} className="btn-ghost px-3.5 py-2 text-xs inline-flex items-center gap-1">
              <Plus className="w-3.5 h-3.5 text-indigo-400" />
              <span>{t.vault.addFact}</span>
            </button>
          </form>

          {/* Editable Facts List */}
          <div className="max-h-80 overflow-y-auto space-y-2 pr-1">
            {(vault?.facts || []).map((f: any) => {
              const isEditing = editingFactId === f.id;
              return (
                <div
                  key={f.id}
                  className="flex items-start justify-between gap-2.5 p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-elevated)]/40 text-xs"
                >
                  {isEditing ? (
                    <div className="flex items-center gap-2 flex-1">
                      <span className="font-mono text-[10px] text-indigo-400 shrink-0">[{f.id}]</span>
                      <input
                        value={editingFactText}
                        onChange={(e) => setEditingFactText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') handleSaveEditedFact(f.id);
                          if (e.key === 'Escape') setEditingFactId(null);
                        }}
                        className="input-clean flex-1 px-2.5 py-1 text-xs"
                        autoFocus
                      />
                      <button type="button" onClick={() => handleSaveEditedFact(f.id)} className="btn-zyren p-1">
                        <Check className="w-3.5 h-3.5" />
                      </button>
                      <button type="button" onClick={() => setEditingFactId(null)} className="btn-ghost p-1">
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ) : (
                    <>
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
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingFactId(f.id);
                            setEditingFactText(f.text);
                          }}
                          className="p-1 text-[var(--text-secondary)] hover:text-indigo-400"
                          title={t.vault.editFact}
                        >
                          <Pencil className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteFact(f.id)}
                          className="p-1 text-[var(--text-secondary)] hover:text-rose-400"
                          title={t.common.delete}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </>
                  )}
                </div>
              );
            })}
          </div>

          <div className="flex justify-end">
            <button type="button" disabled={busy} onClick={handleFinishSetup} className="btn-zyren px-6 py-2.5 text-xs">
              {t.onboarding.finishSetup}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
