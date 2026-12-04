import React, { useEffect, useMemo, useState } from 'react';
import {
  History,
  RotateCcw,
  Clock,
  User,
  AlertCircle,
  X,
  ChevronDown,
  ChevronRight,
  FileCode2,
  Undo2,
  RefreshCw,
  Check,
  AlertTriangle,
} from 'lucide-react';
import { diffLines, diffWordsWithSpace, structuredPatch, type StructuredPatch } from 'diff';

interface Revision {
  id: string;
  screen_id: string;
  revision_number: number;
  actor: string;
  change_summary: string;
  created_at: string;
  html_content: string;
  css_content: string;
  js_content: string;
}

export interface ScreenContent {
  html_content: string;
  css_content: string;
  js_content: string;
}

interface HistoryPanelProps {
  screenId: string;
  /** Conteúdo vivo do editor, incluindo alterações ainda não salvas. */
  currentContent?: ScreenContent;
  onRevertSuccess: (revertedScreen: any) => void;
  onClose?: () => void;
}

type FieldKey = 'html_content' | 'css_content' | 'js_content';

const FIELDS: { key: FieldKey; label: string; short: string }[] = [
  { key: 'html_content', label: 'HTML', short: 'HTML' },
  { key: 'css_content', label: 'CSS', short: 'CSS' },
  { key: 'js_content', label: 'JavaScript', short: 'JS' },
];

interface FieldDiff {
  key: FieldKey;
  label: string;
  short: string;
  patch: StructuredPatch;
  items: ChangeItem[];
  added: number;
  removed: number;
  changed: boolean;
}

interface RevisionDiff {
  fields: FieldDiff[];
  changedFields: FieldDiff[];
}

/** Um item individual de mudança (trecho alterado, adicionado ou removido). */
interface ChangeItem {
  id: string;
  kind: 'added' | 'removed' | 'modified';
  /** Trecho antigo (com 3 linhas de contexto) — usado no desfecho item a item. */
  before: string;
  /** Trecho novo (com 3 linhas de contexto) — procurado no conteúdo vivo. */
  after: string;
  oldStart: number;
  oldCount: number;
  newStart: number;
  newCount: number;
  removedLines: string[];
  addedLines: string[];
}

const PREVIEW_CTX = 3;
const PREVIEW_MAX = 260;

function splitLines(text: string): string[] {
  return text ? text.split('\n') : [];
}

/**
 * Quebra o diff linha-a-linha em itens humanos: uma sequência de remoções +
 * adições vira um único item "Alterado"; sozinhas viram "Removido"/"Adicionado".
 * `before`/`after` guardam o trecho com contexto para reverter só aquele item.
 */
function buildChangeItems(key: FieldKey, oldText: string, newText: string): ChangeItem[] {
  const oldLines = splitLines(oldText);
  const newLines = splitLines(newText);
  const parts = diffLines(oldText || '', newText || '');
  const items: ChangeItem[] = [];
  let oldPos = 0;
  let newPos = 0;
  let removedBuf: string[] = [];
  let addedBuf: string[] = [];
  let seq = 0;

  const flush = () => {
    if (!removedBuf.length && !addedBuf.length) return;
    const oldStart = oldPos - removedBuf.length;
    const newStart = newPos - addedBuf.length;
    const before = oldLines
      .slice(Math.max(0, oldStart - PREVIEW_CTX), oldStart + removedBuf.length + PREVIEW_CTX)
      .join('\n');
    const after = newLines
      .slice(Math.max(0, newStart - PREVIEW_CTX), newStart + addedBuf.length + PREVIEW_CTX)
      .join('\n');
    if (before !== after) {
      items.push({
        id: `${key}-c${seq++}`,
        kind: removedBuf.length && addedBuf.length ? 'modified' : addedBuf.length ? 'added' : 'removed',
        before,
        after,
        oldStart,
        oldCount: removedBuf.length,
        newStart,
        newCount: addedBuf.length,
        removedLines: removedBuf,
        addedLines: addedBuf,
      });
    }
    removedBuf = [];
    addedBuf = [];
  };

  for (const part of parts) {
    const lines = splitLines(part.value.replace(/\n$/, ''));
    if (part.removed) {
      removedBuf.push(...lines);
      oldPos += lines.length;
    } else if (part.added) {
      addedBuf.push(...lines);
      newPos += lines.length;
    } else {
      flush();
      oldPos += lines.length;
      newPos += lines.length;
    }
  }
  flush();
  return items;
}

function itemLineLabel(item: ChangeItem): string {
  if (item.oldCount > 0) {
    const from = item.oldStart + 1;
    const to = item.oldStart + item.oldCount;
    return from === to ? `linha ${from}` : `linhas ${from}–${to}`;
  }
  const from = item.newStart + 1;
  const to = item.newStart + item.newCount;
  return from === to ? `linha ${from}` : `linhas ${from}–${to}`;
}

function clip(text: string): string {
  if (text.length <= PREVIEW_MAX) return text;
  return `${text.slice(0, PREVIEW_MAX)}…`;
}

/** Prévia legível de um item: palavras alteradas em destaque quando for 1×1. */
function ItemPreview({ item }: { item: ChangeItem }) {
  const singlePair =
    item.removedLines.length === 1 &&
    item.addedLines.length === 1 &&
    item.removedLines[0].length <= PREVIEW_MAX &&
    item.addedLines[0].length <= PREVIEW_MAX;

  if (singlePair) {
    const words = diffWordsWithSpace(item.removedLines[0], item.addedLines[0]);
    return (
      <pre className="text-[10px] leading-[1.55] font-mono whitespace-pre-wrap break-all text-slate-400">
        {words.map((w, i) => {
          if (w.added) {
            return (
              <span key={i} className="bg-emerald-500/15 text-emerald-300 rounded-[2px]">
                {w.value}
              </span>
            );
          }
          if (w.removed) {
            return (
              <span key={i} className="bg-rose-500/15 text-rose-300 rounded-[2px]">
                {w.value}
              </span>
            );
          }
          return <span key={i}>{w.value}</span>;
        })}
      </pre>
    );
  }

  return (
    <div className="space-y-0.5">
      {item.removedLines.map((line, i) => (
        <div
          key={`r${i}`}
          className="text-[10px] font-mono leading-[1.55] whitespace-pre-wrap break-all bg-rose-500/10 text-rose-300 rounded px-1 py-0.5"
        >
          − {clip(line) || ' '}
        </div>
      ))}
      {item.addedLines.map((line, i) => (
        <div
          key={`a${i}`}
          className="text-[10px] font-mono leading-[1.55] whitespace-pre-wrap break-all bg-emerald-500/10 text-emerald-300 rounded px-1 py-0.5"
        >
          + {clip(line) || ' '}
        </div>
      ))}
    </div>
  );
}

function countHunkLines(patch: StructuredPatch) {
  let added = 0;
  let removed = 0;
  for (const hunk of patch.hunks) {
    for (const line of hunk.lines) {
      if (line.startsWith('+++') || line.startsWith('---') || line.startsWith('@@')) continue;
      if (line.startsWith('+')) added += 1;
      else if (line.startsWith('-')) removed += 1;
    }
  }
  return { added, removed };
}

function computeDiff(previous: ScreenContent, rev: Revision): RevisionDiff {
  const fields = FIELDS.map(({ key, label, short }) => {
    const oldText = previous[key] || '';
    const newText = rev[key] || '';
    const patch = structuredPatch(`antes.${key}`, `depois.${key}`, oldText, newText, undefined, undefined, {
      context: 4,
    });
    const { added, removed } = countHunkLines(patch);
    const changed = oldText !== newText;
    return {
      key,
      label,
      short,
      patch,
      items: changed ? buildChangeItems(key, oldText, newText) : [],
      added,
      removed,
      changed,
    };
  });
  return { fields, changedFields: fields.filter((f) => f.changed) };
}

function contentFromRevision(rev: Revision): ScreenContent {
  return {
    html_content: rev.html_content || '',
    css_content: rev.css_content || '',
    js_content: rev.js_content || '',
  };
}

function sameContent(a: ScreenContent, b: ScreenContent) {
  return a.html_content === b.html_content && a.css_content === b.css_content && a.js_content === b.js_content;
}

export const HistoryPanel: React.FC<HistoryPanelProps> = ({
  screenId,
  currentContent,
  onRevertSuccess,
  onClose,
}) => {
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [expandedField, setExpandedField] = useState<FieldKey>('html_content');
  const [revertingId, setRevertingId] = useState<string | null>(null);

  const fetchRevisions = async () => {
    if (!screenId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/screens/${screenId}/revisions`);
      if (!res.ok) throw new Error('Não foi possível carregar as revisões');
      const data = await res.json();
      setRevisions(Array.isArray(data) ? data : []);
    } catch (e: any) {
      setError(e.message || 'Erro ao carregar histórico');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRevisions();
  }, [screenId]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const liveContent: ScreenContent = useMemo(() => {
    if (currentContent) return currentContent;
    if (revisions[0]) return contentFromRevision(revisions[0]);
    return { html_content: '', css_content: '', js_content: '' };
  }, [currentContent, revisions]);

  const latestSaved = revisions[0] ? contentFromRevision(revisions[0]) : null;
  const hasUnsaved = Boolean(latestSaved && !sameContent(liveContent, latestSaved));

  // Diffs calculados por revisão, sempre em relação à revisão anterior.
  const diffs = useMemo(() => {
    const map = new Map<string, RevisionDiff>();
    revisions.forEach((rev, index) => {
      const previousRev = revisions[index + 1];
      const previous = previousRev
        ? contentFromRevision(previousRev)
        : { html_content: '', css_content: '', js_content: '' };
      map.set(rev.id, computeDiff(previous, rev));
    });
    return map;
  }, [revisions]);

  const saveAndApply = async (partial: Partial<ScreenContent>, summary: string) => {
    const next: ScreenContent = { ...liveContent, ...partial };
    setBusy(summary);
    setNotice(null);
    try {
      const res = await fetch(`/api/screens/${screenId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          html_content: next.html_content,
          css_content: next.css_content,
          js_content: next.js_content,
          change_summary: summary,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || 'Falha ao salvar a alteração');
      }
      const updatedScreen = await res.json();
      onRevertSuccess(updatedScreen);
      await fetchRevisions();
      setNotice({ kind: 'ok', text: 'Alteração aplicada e nova revisão criada.' });
      return true;
    } catch (e: any) {
      setNotice({ kind: 'error', text: e.message || 'Erro ao aplicar alteração' });
      return false;
    } finally {
      setBusy(null);
    }
  };

  const handleUndoItem = async (rev: Revision, field: FieldDiff, item: ChangeItem) => {
    const live = liveContent[field.key] || '';
    if (!item.after || item.after === item.before) {
      setNotice({ kind: 'error', text: 'Este item já não está presente no código atual.' });
      return;
    }
    const idx = live.indexOf(item.after);
    if (idx < 0) {
      setNotice({
        kind: 'error',
        text: 'Este item não existe mais exatamente no código atual (o arquivo mudou depois desta revisão). Desfaça o campo inteiro ou reverta a revisão completa.',
      });
      return;
    }
    const next = live.slice(0, idx) + item.before + live.slice(idx + item.after.length);
    await saveAndApply(
      { [field.key]: next } as Partial<ScreenContent>,
      `Desfazer item de ${field.label} (revisão #${rev.revision_number})`
    );
  };

  const handleRestoreField = async (rev: Revision, field: FieldDiff) => {
    if (!confirm(`Restaurar todo o ${field.label} desta tela para a versão da revisão #${rev.revision_number}?`)) return;
    await saveAndApply(
      { [field.key]: rev[field.key] || '' } as Partial<ScreenContent>,
      `Restaurar ${field.label} da revisão #${rev.revision_number}`
    );
  };

  const handleUndoField = async (rev: Revision, previous: Revision, field: FieldDiff) => {
    if (!confirm(`Desfazer apenas as alterações de ${field.label} feitas na revisão #${rev.revision_number}?`)) return;
    await saveAndApply(
      { [field.key]: previous[field.key] || '' } as Partial<ScreenContent>,
      `Desfazer alterações de ${field.label} da revisão #${rev.revision_number}`
    );
  };

  const handleRevertAll = async (revId: string, revNum: number) => {
    if (!confirm(`Reverter a tela inteira para a revisão #${revNum}?\n\nIsso substitui HTML, CSS e JS atuais e cria uma nova revisão de checkpoint.`)) {
      return;
    }
    setRevertingId(revId);
    setNotice(null);
    try {
      const res = await fetch(`/api/screens/${screenId}/revisions/${revId}/revert`, {
        method: 'POST',
      });
      if (!res.ok) throw new Error('Falha ao reverter revisão');
      const updatedScreen = await res.json();
      onRevertSuccess(updatedScreen);
      await fetchRevisions();
      setNotice({ kind: 'ok', text: `Tela revertida para a revisão #${revNum}.` });
    } catch (e: any) {
      setNotice({ kind: 'error', text: e.message || 'Erro ao reverter' });
    } finally {
      setRevertingId(null);
    }
  };

  const toggleExpanded = (rev: Revision, diff: RevisionDiff) => {
    if (expandedId === rev.id) {
      setExpandedId(null);
      return;
    }
    setExpandedId(rev.id);
    const firstChanged = diff.changedFields[0];
    if (firstChanged) setExpandedField(firstChanged.key);
  };

  return (
    <div className="flex flex-col h-full bg-mockbird-surface text-slate-200">
      <div className="p-4 border-b border-mockbird-border flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <History size={16} className="text-mockbird-cyan" />
          <h3 className="text-sm font-semibold">Histórico de Versões</h3>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={fetchRevisions}
            className="text-slate-400 hover:text-white p-1 rounded"
            title="Atualizar histórico"
            aria-label="Atualizar histórico"
          >
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          </button>
          <span className="text-[11px] text-slate-400 font-mono">
            {revisions.length} checkpoints
          </span>
          {onClose && (
            <button onClick={onClose} className="text-slate-400 hover:text-white p-1 rounded" title="Fechar">
              <X size={14} />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
        {hasUnsaved && (
          <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/25 text-amber-200 text-[11px] flex items-start gap-2">
            <AlertTriangle size={13} className="shrink-0 mt-0.5" />
            <span>
              Você tem alterações não salvas. Ao desfazer um trecho ou arquivo, o conteúdo atual do editor é salvo junto.
            </span>
          </div>
        )}

        {notice && (
          <div
            className={`p-2.5 rounded-lg text-[11px] flex items-start gap-2 border ${
              notice.kind === 'ok'
                ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-200'
                : 'bg-rose-500/10 border-rose-500/25 text-rose-200'
            }`}
          >
            {notice.kind === 'ok' ? (
              <Check size={13} className="shrink-0 mt-0.5" />
            ) : (
              <AlertCircle size={13} className="shrink-0 mt-0.5" />
            )}
            <span>{notice.text}</span>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/20 text-rose-300 text-xs flex items-center gap-2">
            <AlertCircle size={14} className="shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading && revisions.length === 0 && (
          <div className="text-center py-8 text-xs text-slate-400">Carregando histórico...</div>
        )}

        {!loading && revisions.length === 0 && !error && (
          <div className="text-center py-10 text-xs text-slate-500">
            Nenhuma revisão registrada ainda. Altere a tela para criar checkpoints automáticos.
          </div>
        )}

        {revisions.map((rev, index) => {
          const previous = revisions[index + 1];
          const diff = diffs.get(rev.id);
          if (!diff) return null;

          const isLatest = index === 0;
          const revContent = contentFromRevision(rev);
          const isLive = isLatest && sameContent(liveContent, revContent);
          const isExpanded = expandedId === rev.id;
          const field = diff.fields.find((f) => f.key === expandedField) || diff.fields[0];
          const dateStr = new Date(rev.created_at).toLocaleString('pt-BR', {
            day: '2-digit',
            month: '2-digit',
            hour: '2-digit',
            minute: '2-digit',
          });

          return (
            <div
              key={rev.id}
              data-revision-number={rev.revision_number}
              className={`rounded-xl border transition-all ${
                isLive
                  ? 'bg-mockbird-card/80 border-mockbird-cyan/40 shadow-sm'
                  : 'bg-mockbird-bg border-mockbird-border'
              }`}
            >
              <div className="p-3">
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xs font-bold text-white flex items-center gap-1.5">
                    #{rev.revision_number}
                    {isLive ? (
                      <span className="px-1.5 py-0.5 rounded text-[10px] bg-mockbird-cyan/20 text-mockbird-cyan font-normal">
                        Atual
                      </span>
                    ) : isLatest ? (
                      <span className="px-1.5 py-0.5 rounded text-[10px] bg-amber-500/15 text-amber-300 font-normal">
                        Salva
                      </span>
                    ) : null}
                  </span>
                  <span className="text-[10px] text-slate-400 flex items-center gap-1">
                    <Clock size={11} /> {dateStr}
                  </span>
                </div>

                <p className="text-[11px] text-slate-300 mb-2 font-sans break-words">
                  {rev.change_summary || (previous ? 'Atualização visual ou de código' : 'Criação da tela')}
                </p>

                {diff.changedFields.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1 mb-2">
                    {diff.changedFields.map((f) => (
                      <button
                        key={f.key}
                        type="button"
                        onClick={() => {
                          setExpandedId(rev.id);
                          setExpandedField(f.key);
                        }}
                        className={`px-1.5 py-0.5 rounded text-[10px] font-mono border transition-colors ${
                          isExpanded && field.key === f.key
                            ? 'bg-mockbird-blue/20 border-mockbird-blue/40 text-mockbird-cyan'
                            : 'bg-mockbird-card border-mockbird-border text-slate-300 hover:border-slate-500'
                        }`}
                        title={
                          f.items.length
                            ? `Ver as ${f.items.length} ${f.items.length === 1 ? 'mudança' : 'mudanças'} de ${f.label}`
                            : `Ver alterações de ${f.label} nesta revisão`
                        }
                      >
                        {f.label}{' '}
                        <span className="text-emerald-400">+{f.added}</span>{' '}
                        <span className="text-rose-400">-{f.removed}</span>
                        {f.items.length > 0 && (
                          <span className="text-slate-500">
                            {' '}
                            · {f.items.length} {f.items.length === 1 ? 'item' : 'itens'}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="text-[10px] text-slate-500 mb-2">Sem alterações de conteúdo nesta revisão.</p>
                )}

                <div className="flex items-center justify-between pt-2 border-t border-mockbird-border/50 text-[11px] text-slate-400 gap-2">
                  <span className="flex items-center gap-1 min-w-0 truncate">
                    <User size={11} className="shrink-0" /> {rev.actor || 'Usuário'}
                  </span>

                  <div className="flex items-center gap-1 shrink-0">
                    {diff.changedFields.length > 0 && (
                      <button
                        type="button"
                        onClick={() => toggleExpanded(rev, diff)}
                        className="px-2 py-1 rounded-md bg-mockbird-card hover:bg-mockbird-border border border-mockbird-border text-slate-300 font-medium text-[11px] flex items-center gap-1 transition"
                      >
                        {isExpanded ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
                        <span>{isExpanded ? 'Ocultar' : 'Ver mudanças'}</span>
                      </button>
                    )}
                    {!isLive && (
                      <button
                        type="button"
                        onClick={() => handleRevertAll(rev.id, rev.revision_number)}
                        disabled={revertingId === rev.id || Boolean(busy)}
                        className="px-2 py-1 rounded-md bg-mockbird-blue/20 hover:bg-mockbird-blue text-mockbird-cyan hover:text-white font-medium text-[11px] flex items-center gap-1 transition disabled:opacity-50"
                        title="Reverter a tela inteira (HTML, CSS e JS) para esta revisão"
                      >
                        <RotateCcw size={11} />
                        <span>{revertingId === rev.id ? 'Revertendo...' : 'Reverter tudo'}</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>

              {isExpanded && field && (
                <div className="border-t border-mockbird-border/60 bg-[#09090b]/60 rounded-b-xl overflow-hidden">
                  <div className="flex items-center gap-1 px-2 py-1.5 border-b border-mockbird-border/50">
                    {diff.fields.map((f) => (
                      <button
                        key={f.key}
                        type="button"
                        data-field={f.key}
                        onClick={() => setExpandedField(f.key)}
                        className={`px-2 py-1 rounded text-[10px] font-medium transition-colors ${
                          field.key === f.key
                            ? 'bg-mockbird-blue/20 text-mockbird-cyan'
                            : 'text-slate-500 hover:text-slate-300'
                        }`}
                      >
                        <FileCode2 size={10} className="inline mr-1" />
                        {f.short}
                        {f.changed && (
                          <span className="ml-1 font-mono">
                            <span className="text-emerald-400">+{f.added}</span>
                            <span className="text-rose-400">-{f.removed}</span>
                          </span>
                        )}
                      </button>
                    ))}
                  </div>

                  {field.changed ? (
                    <div className="max-h-72 overflow-auto p-2 space-y-2">
                      {field.items.length === 0 ? (
                        <p className="px-1 py-2 text-[11px] text-slate-500 text-center">
                          Nenhuma alteração de {field.label} nesta revisão.
                        </p>
                      ) : (
                        field.items.map((item) => {
                          const badge =
                            item.kind === 'added'
                              ? { text: '+ Adicionado', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25' }
                              : item.kind === 'removed'
                              ? { text: '− Removido', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/25' }
                              : { text: '~ Alterado', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/25' };
                          return (
                            <div
                              key={item.id}
                              data-kind={item.kind}
                              className="rounded-lg border border-mockbird-border/60 bg-mockbird-card/60 p-2 space-y-1.5"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5 min-w-0 flex-wrap">
                                  <span className={`text-[9px] font-semibold px-1.5 py-0.5 rounded border ${badge.cls}`}>
                                    {badge.text}
                                  </span>
                                  <span className="text-[10px] text-slate-500 font-mono">
                                    {itemLineLabel(item)}
                                  </span>
                                </div>
                                {previous && (
                                  <button
                                    type="button"
                                    onClick={() => handleUndoItem(rev, field, item)}
                                    disabled={Boolean(busy)}
                                    className="text-[10px] px-2 py-1 rounded bg-amber-500/10 border border-amber-500/25 text-amber-300 hover:bg-amber-500/20 font-medium flex items-center gap-1 shrink-0 disabled:opacity-50"
                                    title="Desfazer apenas esta alteração no código atual"
                                  >
                                    <Undo2 size={10} />
                                    Desfazer item
                                  </button>
                                )}
                              </div>
                              <ItemPreview item={item} />
                            </div>
                          );
                        })
                      )}
                    </div>
                  ) : (
                    <p className="px-3 py-4 text-[11px] text-slate-500 text-center">
                      Nenhuma alteração de {field.label} nesta revisão.
                    </p>
                  )}

                  {field.changed && (
                    <div className="flex items-center justify-end gap-1 px-2 py-1.5 border-t border-mockbird-border/50">
                      {previous && (
                        <button
                          type="button"
                          onClick={() => handleUndoField(rev, previous, field)}
                          disabled={Boolean(busy)}
                          className="text-[10px] px-2 py-1 rounded bg-amber-500/10 border border-amber-500/25 text-amber-300 hover:bg-amber-500/20 font-medium flex items-center gap-1 disabled:opacity-50"
                          title={`Desfazer todas as alterações de ${field.label} desta revisão`}
                        >
                          <Undo2 size={10} />
                          Desfazer {field.short} desta revisão
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleRestoreField(rev, field)}
                        disabled={Boolean(busy)}
                        className="text-[10px] px-2 py-1 rounded bg-mockbird-blue/15 border border-mockbird-blue/30 text-mockbird-cyan hover:bg-mockbird-blue/25 font-medium flex items-center gap-1 disabled:opacity-50"
                        title={`Restaurar todo o ${field.label} para esta versão`}
                      >
                        <RotateCcw size={10} />
                        Restaurar {field.short}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}

        <p className="text-[10px] text-slate-600 pt-2 px-1 leading-relaxed">
          Cada checkpoint guarda HTML, CSS e JS da tela. Design tokens são do projeto e não entram no histórico da tela.
        </p>
      </div>
    </div>
  );
};
