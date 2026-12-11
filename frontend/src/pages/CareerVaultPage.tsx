import React, { useEffect, useRef, useState } from 'react';
import { Check, FileText, Link as LinkIcon, Pencil, Plus, RotateCcw, Save, Trash2, Upload, X } from 'lucide-react';
import { api } from '../api';

interface CareerVaultPageProps {
  t: any;
  onNotify: (msg: string) => void;
}

export const CareerVaultPage: React.FC<CareerVaultPageProps> = ({ t, onNotify }) => {
  const [vault, setVault] = useState<any>(null);
  const [profileForm, setProfileForm] = useState({
    full_name: '',
    headline: '',
    city: '',
    contact_header: '',
    target_roles: '',
    core_skills: '',
    preferred_locations: '',
    languages: '',
    availability: '',
  });
  const [newFact, setNewFact] = useState('');
  const [newFactCat, setNewFactCat] = useState('experience');
  const [linkUrl, setLinkUrl] = useState('');
  const [linkLabel, setLinkLabel] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [editingFactId, setEditingFactId] = useState<string | null>(null);
  const [editingFactText, setEditingFactText] = useState('');

  const cvRef = useRef<HTMLInputElement>(null);
  const docRef = useRef<HTMLInputElement>(null);

  const load = async () => {
    const v = await api.getVault();
    setVault(v);
    const p = v.profile || {};
    setProfileForm({
      full_name: p.displayName || p.full_name || '',
      headline: p.headline || '',
      city: p.senderCity || p.city || '',
      contact_header: p.headerLine || p.contact_header || '',
      target_roles: (p.targetRoles || p.target_roles || []).join(', '),
      core_skills: (p.primaryTrackKeywords || p.core_skills || []).join(', '),
      preferred_locations: (p.preferredDomains || p.preferred_locations || []).join(', '),
      languages: Array.isArray(p.languages)
        ? p.languages.map((x: any) => (typeof x === 'string' ? x : `${x.language || ''} ${x.cefr || ''}`.trim())).join(', ')
        : '',
      availability: p.availability || '',
    });
  };

  useEffect(() => {
    load().catch(() => {});
  }, []);

  const splitCsv = (s: string) =>
    s
      .split(',')
      .map((x) => x.trim())
      .filter(Boolean);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.putSettings({
        profile: {
          displayName: profileForm.full_name,
          headline: profileForm.headline,
          senderCity: profileForm.city,
          headerLine: profileForm.contact_header,
          targetRoles: splitCsv(profileForm.target_roles),
          primaryTrackKeywords: splitCsv(profileForm.core_skills),
          preferredDomains: splitCsv(profileForm.preferred_locations),
          availability: profileForm.availability,
        },
      });
      onNotify(t.common.saved);
      await load();
    } catch (err: any) {
      onNotify(err.message || 'Save failed');
    } finally {
      setBusy(false);
    }
  };

  const handleCvUpload = async (file: File) => {
    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.pdf') && !lower.endsWith('.docx')) {
      onNotify(t.onboarding.invalidFileType);
      return;
    }
    setBusy(true);
    try {
      const res = await api.uploadPrimaryCv(file, true);
      onNotify(`${res.cv_filename || res.filename} → ${res.facts_count} facts`);
      await load();
    } catch (err: any) {
      onNotify(err.message || 'Upload failed');
    } finally {
      setBusy(false);
      if (cvRef.current) cvRef.current.value = '';
    }
  };

  const handleExtraDoc = async (file: File) => {
    setBusy(true);
    try {
      const res = await api.uploadSupplementalDoc(file);
      onNotify(`${res.filename} (+${res.facts_added} facts)`);
      await load();
    } catch (err: any) {
      onNotify(err.message || 'Upload failed');
    } finally {
      setBusy(false);
      if (docRef.current) docRef.current.value = '';
    }
  };

  const handleDeleteDoc = async (docId: number) => {
    setBusy(true);
    try {
      await api.deleteVaultDocument(docId);
      onNotify(t.vault.docDeleted);
      await load();
    } catch (err: any) {
      onNotify(err.message || 'Delete failed');
    } finally {
      setBusy(false);
    }
  };

  const handleResetVault = async () => {
    if (!confirmReset) {
      setConfirmReset(true);
      setTimeout(() => setConfirmReset(false), 5000);
      return;
    }
    setBusy(true);
    setConfirmReset(false);
    try {
      await api.resetVault();
      onNotify(t.vault.vaultResetDone);
      await load();
    } catch (err: any) {
      onNotify(err.message || 'Reset failed');
    } finally {
      setBusy(false);
    }
  };

  const handleAddLink = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!linkUrl.trim()) return;
    setBusy(true);
    try {
      const res = await api.attachProfileLink(linkUrl.trim(), linkLabel.trim());
      const cnt = res.added_count ?? 1;
      const fCount = res.facts_added ?? 0;
      onNotify(cnt > 1 ? `Added ${cnt} links (+${fCount} facts)` : `${res.title || res.url} (+${fCount} facts)`);
      setLinkUrl('');
      setLinkLabel('');
      await load();
    } catch (err: any) {
      onNotify(err.message || 'Failed');
    } finally {
      setBusy(false);
    }
  };

  const handleAddFact = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFact.trim()) return;
    await api.createFact(newFact.trim(), newFactCat);
    setNewFact('');
    onNotify(t.common.saved);
    await load();
  };

  const handleSaveEditedFact = async (factId: string) => {
    if (!editingFactText.trim()) return;
    await api.updateFact(factId, { text: editingFactText.trim() });
    setEditingFactId(null);
    setEditingFactText('');
    onNotify(t.common.saved);
    await load();
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="zyren-kicker mb-1">ŽYREN FRAME // CAREER VAULT</p>
          <h1 className="font-display text-2xl font-bold tracking-tight">{t.vault.title}</h1>
          <p className="text-xs text-[var(--text-secondary)] mt-1">{t.vault.subtitle}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={cvRef}
            type="file"
            accept=".pdf,.docx"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleCvUpload(f);
            }}
          />
          <input
            ref={docRef}
            type="file"
            accept=".pdf,.docx,.txt,.md"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleExtraDoc(f);
            }}
          />
          <button
            type="button"
            disabled={busy}
            onClick={handleResetVault}
            className={`px-3 py-2 text-xs rounded-xl border inline-flex items-center gap-1.5 font-semibold transition ${
              confirmReset
                ? 'border-rose-500 bg-rose-500/20 text-rose-300'
                : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-rose-400 hover:border-rose-500/60'
            }`}
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>{confirmReset ? t.vault.confirmReset : t.vault.resetVault}</span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => docRef.current?.click()}
            className="btn-ghost px-3 py-2 text-xs inline-flex items-center gap-1.5"
          >
            <FileText className="w-3.5 h-3.5" />
            <span>{t.vault.addDoc}</span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => cvRef.current?.click()}
            className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5"
          >
            <Upload className="w-3.5 h-3.5" />
            <span>{busy ? t.common.working : t.vault.reuploadCv}</span>
          </button>
        </div>
      </div>

      {/* Profile Preferences */}
      <form onSubmit={handleSaveProfile} className="card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-sm font-bold">{t.vault.profileSection}</h2>
          <button type="submit" disabled={busy} className="btn-zyren px-4 py-1.5 text-xs inline-flex items-center gap-1.5">
            <Save className="w-3.5 h-3.5" />
            <span>{t.vault.saveProfile}</span>
          </button>
        </div>

        <div className="grid md:grid-cols-3 gap-3 text-xs">
          <div>
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.fullName}</label>
            <input
              value={profileForm.full_name}
              onChange={(e) => setProfileForm({ ...profileForm, full_name: e.target.value })}
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.headline}</label>
            <input
              value={profileForm.headline}
              onChange={(e) => setProfileForm({ ...profileForm, headline: e.target.value })}
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.city}</label>
            <input
              value={profileForm.city}
              onChange={(e) => setProfileForm({ ...profileForm, city: e.target.value })}
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.contactHeader}</label>
            <input
              value={profileForm.contact_header}
              onChange={(e) => setProfileForm({ ...profileForm, contact_header: e.target.value })}
              placeholder="City • email@domain.com • github.com/username"
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.availability}</label>
            <input
              value={profileForm.availability}
              onChange={(e) => setProfileForm({ ...profileForm, availability: e.target.value })}
              placeholder="Immediate / 1 month notice"
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div className="md:col-span-3">
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.targetRoles}</label>
            <input
              value={profileForm.target_roles}
              onChange={(e) => setProfileForm({ ...profileForm, target_roles: e.target.value })}
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.coreSkills}</label>
            <input
              value={profileForm.core_skills}
              onChange={(e) => setProfileForm({ ...profileForm, core_skills: e.target.value })}
              className="input-clean w-full px-3 py-2"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--text-secondary)] mb-1">{t.vault.locations}</label>
            <input
              value={profileForm.preferred_locations}
              onChange={(e) => setProfileForm({ ...profileForm, preferred_locations: e.target.value })}
              className="input-clean w-full px-3 py-2"
            />
          </div>
        </div>
      </form>

      {/* Links & Documents with Delete Button */}
      <div className="card p-5 space-y-3">
        <h2 className="font-display text-sm font-bold">{t.vault.documentsSection}</h2>
        <form onSubmit={handleAddLink} className="flex flex-wrap gap-2">
          <input
            type="text"
            value={linkUrl}
            onChange={(e) => setLinkUrl(e.target.value)}
            placeholder="https://github.com/user, https://linkedin.com/in/user, https://zyrenframe.com"
            className="input-clean flex-1 min-w-[240px] px-3 py-2 text-xs"
          />
          <input
            type="text"
            value={linkLabel}
            onChange={(e) => setLinkLabel(e.target.value)}
            placeholder={t.vault.linkLabelPlaceholder}
            className="input-clean w-44 px-3 py-2 text-xs"
          />
          <button
            type="submit"
            disabled={busy || !linkUrl.trim()}
            className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5"
          >
            <LinkIcon className="w-3.5 h-3.5" />
            <span>{t.common.add}</span>
          </button>
        </form>

        {(vault?.documents || []).length === 0 ? (
          <p className="text-xs text-[var(--text-secondary)] py-2">{t.vault.noDocuments}</p>
        ) : (
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-2 pt-1">
            {vault.documents.map((d: any) => (
              <div key={d.id} className="card-elevated p-3 text-xs flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold truncate">{d.title || d.filename}</div>
                  <div className="font-mono text-[10px] text-indigo-400 uppercase">{d.doc_role}</div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  {d.url && (
                    <a href={d.url} target="_blank" rel="noreferrer" className="text-indigo-400 text-[11px] hover:underline">
                      Link
                    </a>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleDeleteDoc(d.id)}
                    className="p-1 text-[var(--text-secondary)] hover:text-rose-400"
                    title={t.common.delete}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Verified [FACT-n] Vault with Inline Edit & Delete */}
      <div className="card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-sm font-bold">
            {t.vault.factsSection} ({(vault?.facts || []).length})
          </h2>
          {vault?.meta?.cv_filename && (
            <span className="text-[11px] text-[var(--text-secondary)] font-mono">CV: {vault.meta.cv_filename}</span>
          )}
        </div>

        <form onSubmit={handleAddFact} className="flex flex-wrap gap-2">
          <input
            value={newFact}
            onChange={(e) => setNewFact(e.target.value)}
            placeholder={t.vault.addFactPlaceholder}
            className="input-clean flex-1 min-w-[240px] px-3 py-2 text-xs"
          />
          <select
            value={newFactCat}
            onChange={(e) => setNewFactCat(e.target.value)}
            className="input-clean px-3 py-2 text-xs"
          >
            <option value="experience">Experience</option>
            <option value="skill">Skill</option>
            <option value="project">Project</option>
            <option value="education">Education</option>
            <option value="language">Language</option>
            <option value="certification">Certification</option>
          </select>
          <button type="submit" className="btn-zyren px-4 py-2 text-xs inline-flex items-center gap-1.5">
            <Plus className="w-3.5 h-3.5" />
            <span>{t.vault.addFact}</span>
          </button>
        </form>

        <div className="space-y-2 max-h-[460px] overflow-y-auto pr-1">
          {(vault?.facts || []).map((f: any) => {
            const isEditing = editingFactId === f.id;
            return (
              <div
                key={f.id}
                className="card-elevated px-3.5 py-2.5 flex items-center justify-between gap-3 text-xs"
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
                    <button
                      type="button"
                      onClick={() => handleSaveEditedFact(f.id)}
                      className="btn-zyren p-1.5"
                      title={t.common.save}
                    >
                      <Check className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingFactId(null)}
                      className="btn-ghost p-1.5"
                      title={t.common.cancel}
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ) : (
                  <>
                    <label className="flex items-start gap-2.5 flex-1 cursor-pointer min-w-0">
                      <input
                        type="checkbox"
                        checked={!!f.confirmed}
                        onChange={async (e) => {
                          await api.updateFact(f.id, { confirmed: e.target.checked });
                          await load();
                        }}
                        className="mt-0.5 accent-indigo-500"
                      />
                      <div className="min-w-0">
                        <span className="font-mono text-[10px] text-indigo-400 mr-2">[{f.id}]</span>
                        <span className={f.confirmed ? '' : 'line-through opacity-50'}>{f.text}</span>
                      </div>
                    </label>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="px-2 py-0.5 rounded bg-[var(--bg-surface)] text-[10px] text-[var(--text-secondary)]">
                        {f.category}
                      </span>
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
                        onClick={async () => {
                          await api.deleteFact(f.id);
                          await load();
                        }}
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
      </div>
    </div>
  );
};
