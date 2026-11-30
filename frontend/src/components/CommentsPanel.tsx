import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  MessageSquare,
  Plus,
  Sparkles,
  Clock,
  Check,
  Copy,
  Trash2,
  RotateCcw,
  Reply,
  Send,
  Search,
  X,
} from 'lucide-react';

interface CommentItem {
  id: string;
  screen_id: string;
  screen_name?: string;
  author_name: string;
  element_mb_id: string;
  element_snippet: string;
  pin_x: number;
  pin_y: number;
  body: string;
  status: 'open' | 'resolved';
  created_at: string;
}

export interface CommentElementContext {
  selector: string;
  snippet?: string;
  pinX?: number;
  pinY?: number;
  mbId?: string;
}

interface CommentsPanelProps {
  screenId: string;
  onSendToAI: (commentText: string) => void;
  initialElementContext?: CommentElementContext | null;
  /** Incrementado quando outro usuário cria um comentário via WebSocket. */
  refreshKey?: number;
  /** Comentário que deve receber foco (clique no pin do canvas). */
  focusedCommentId?: string | null;
  /** Notifica o editor para re-sincronizar os pins do canvas. */
  onChanged?: () => void;
  /** Limpa o elemento-alvo depois de criar o apontamento. */
  onClearElementContext?: () => void;
}

type StatusTab = 'open' | 'resolved';

/** Clipboard com fallback para contextos não-seguros (http em rede interna). */
async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* cai no fallback */
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function formatComment(c: CommentItem): string {
  const lines = [
    '[Apontamento Mockbird]',
    `Tela: ${c.screen_name || c.screen_id}`,
    `Elemento: ${c.element_mb_id || '(sem seletor)'}`,
  ];
  if (c.element_snippet) lines.push(`Trecho: ${c.element_snippet}`);
  lines.push(`Autor: ${c.author_name}`);
  lines.push(`Status: ${c.status === 'resolved' ? 'Resolvido' : 'Pendente'}`);
  lines.push(`Comentário: ${c.body}`);
  return lines.join('\n');
}

export const CommentsPanel: React.FC<CommentsPanelProps> = ({
  screenId,
  onSendToAI,
  initialElementContext,
  refreshKey = 0,
  focusedCommentId,
  onChanged,
  onClearElementContext,
}) => {
  const [comments, setComments] = useState<CommentItem[]>([]);
  const [newCommentBody, setNewCommentBody] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [activeTab, setActiveTab] = useState<StatusTab>('open');
  const [filter, setFilter] = useState('');
  const [replyFor, setReplyFor] = useState<string | null>(null);
  const [replyText, setReplyText] = useState('');
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [copiedAll, setCopiedAll] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);

  const loadComments = async () => {
    if (!screenId || screenId === 'temp') return;
    try {
      const res = await fetch(`/api/comments/screen/${screenId}`);
      if (res.ok) {
        const data = await res.json();
        setComments(Array.isArray(data) ? data : []);
      }
    } catch (e) {
      console.error('Erro ao buscar comentários:', e);
    }
  };

  useEffect(() => {
    loadComments();
  }, [screenId, refreshKey]);

  // Clique num pin do canvas: abre a aba correta e rola até o comentário.
  useEffect(() => {
    if (!focusedCommentId) return;
    const target = comments.find((c) => c.id === focusedCommentId);
    if (target) setActiveTab(target.status === 'resolved' ? 'resolved' : 'open');
    const timer = window.setTimeout(() => {
      document.getElementById(`mb-comment-${focusedCommentId}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [focusedCommentId, comments]);

  const notifyChanged = () => {
    loadComments();
    onChanged?.();
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newCommentBody.trim() || submitting) return;
    setSubmitting(true);
    try {
      const res = await fetch('/api/comments', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          screen_id: screenId,
          element_mb_id: initialElementContext?.selector || 'canvas-element',
          element_snippet: initialElementContext?.snippet || '',
          pin_x: initialElementContext?.pinX ?? 50.0,
          pin_y: initialElementContext?.pinY ?? 50.0,
          body: newCommentBody.trim(),
        }),
      });
      if (res.ok) {
        setNewCommentBody('');
        setActiveTab('open');
        onClearElementContext?.();
        notifyChanged();
      } else {
        console.error('Falha ao criar comentário:', res.status, await res.text().catch(() => ''));
      }
    } catch (err) {
      console.error(err);
    } finally {
      setSubmitting(false);
    }
  };

  const handleResolve = async (commentId: string) => {
    try {
      const res = await fetch(`/api/comments/${commentId}/resolve`, { method: 'PATCH' });
      if (res.ok) notifyChanged();
    } catch (e) {
      console.error(e);
    }
  };

  const handleReopen = async (commentId: string) => {
    try {
      const res = await fetch(`/api/comments/${commentId}/reopen`, { method: 'PATCH' });
      if (res.ok) notifyChanged();
    } catch (e) {
      console.error(e);
    }
  };

  const handleDelete = async (commentId: string) => {
    if (!window.confirm('Excluir este apontamento? Essa ação não pode ser desfeita.')) return;
    try {
      const res = await fetch(`/api/comments/${commentId}`, { method: 'DELETE' });
      if (res.ok) {
        setComments((prev) => prev.filter((c) => c.id !== commentId));
        if (replyFor === commentId) setReplyFor(null);
        onChanged?.();
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleReply = async (commentId: string) => {
    const text = replyText.trim();
    if (!text) return;
    try {
      const res = await fetch(`/api/comments/${commentId}/reply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
      });
      if (res.ok) {
        setReplyText('');
        setReplyFor(null);
        notifyChanged();
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleCopy = async (c: CommentItem) => {
    const ok = await copyText(formatComment(c));
    if (ok) {
      setCopiedId(c.id);
      window.setTimeout(() => setCopiedId((v) => (v === c.id ? null : v)), 1800);
    }
  };

  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return comments.filter((c) => {
      if ((c.status === 'resolved' ? 'resolved' : 'open') !== activeTab) return false;
      if (!q) return true;
      return [c.body, c.element_mb_id, c.element_snippet, c.author_name]
        .filter(Boolean)
        .some((field) => String(field).toLowerCase().includes(q));
    });
  }, [comments, activeTab, filter]);

  const openCount = comments.filter((c) => c.status !== 'resolved').length;
  const resolvedCount = comments.filter((c) => c.status === 'resolved').length;

  const handleCopyAll = async () => {
    if (visible.length === 0) return;
    const ok = await copyText(visible.map(formatComment).join('\n\n---\n\n'));
    if (ok) {
      setCopiedAll(true);
      window.setTimeout(() => setCopiedAll(false), 1800);
    }
  };

  return (
    <div className="flex-1 flex flex-col h-full p-4 space-y-3 select-none overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-mockbird-border pb-2.5 shrink-0">
        <span className="text-[11px] font-medium text-slate-400 flex items-center gap-1.5">
          <MessageSquare size={12} />
          Apontamentos na tela
        </span>
        <button
          type="button"
          onClick={handleCopyAll}
          disabled={visible.length === 0}
          className="text-[10px] px-2 py-0.5 rounded-full bg-mockbird-blue/15 text-mockbird-cyan border border-mockbird-blue/20 font-medium hover:bg-mockbird-blue/25 disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1"
          title="Copiar os comentários visíveis para usar externamente"
        >
          {copiedAll ? <Check size={10} /> : <Copy size={10} />}
          {copiedAll ? 'Copiado!' : 'Copiar todos'}
        </button>
      </div>

      {/* Abas Pendentes / Resolvidos */}
      <div className="flex items-center gap-1 shrink-0" role="tablist" aria-label="Filtro de comentários">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'open'}
          onClick={() => setActiveTab('open')}
          className={`flex-1 text-[11px] font-medium px-2 py-1.5 rounded-lg border transition-colors ${
            activeTab === 'open'
              ? 'bg-mockbird-card text-slate-100 border-mockbird-borderlight'
              : 'bg-transparent text-slate-500 border-transparent hover:text-slate-300'
          }`}
        >
          Pendentes ({openCount})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'resolved'}
          onClick={() => setActiveTab('resolved')}
          className={`flex-1 text-[11px] font-medium px-2 py-1.5 rounded-lg border transition-colors ${
            activeTab === 'resolved'
              ? 'bg-mockbird-card text-slate-100 border-mockbird-borderlight'
              : 'bg-transparent text-slate-500 border-transparent hover:text-slate-300'
          }`}
        >
          Resolvidos ({resolvedCount})
        </button>
      </div>

      {/* Busca */}
      <div className="relative shrink-0">
        <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500" />
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filtrar comentários…"
          className="mb-input !text-xs !py-1.5 !pl-7 !pr-7 w-full"
        />
        {filter && (
          <button
            type="button"
            onClick={() => setFilter('')}
            className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
            aria-label="Limpar filtro"
          >
            <X size={12} />
          </button>
        )}
      </div>

      {/* Alerta de elemento selecionado para comentar */}
      {initialElementContext?.selector && (
        <div className="p-2 rounded-lg bg-mockbird-card border border-mockbird-border text-[11px] text-slate-300 flex items-center justify-between gap-2 shrink-0">
          <div className="truncate">
            <span className="text-slate-500">Alvo: </span>
            <span className="font-mono text-mockbird-cyan">{initialElementContext.selector}</span>
          </div>
          {onClearElementContext && (
            <button
              type="button"
              onClick={onClearElementContext}
              className="text-slate-500 hover:text-slate-300 shrink-0"
              aria-label="Limpar elemento-alvo"
              title="Limpar elemento-alvo"
            >
              <X size={12} />
            </button>
          )}
        </div>
      )}

      {/* Novo comentário */}
      <form onSubmit={handleAddComment} className="space-y-2 shrink-0">
        <textarea
          rows={2}
          value={newCommentBody}
          onChange={(e) => setNewCommentBody(e.target.value)}
          placeholder={
            initialElementContext?.selector
              ? `Descreva a alteração em ${initialElementContext.selector}…`
              : 'Descreva a alteração desejada ou bug…'
          }
          className="mb-input !text-xs !py-2 resize-none"
        />
        <button
          type="submit"
          disabled={submitting || !newCommentBody.trim()}
          className="mb-btn-primary w-full !py-1.5 !text-xs"
        >
          <Plus size={13} />
          <span>{submitting ? 'Adicionando…' : 'Adicionar apontamento'}</span>
        </button>
      </form>

      {/* Lista */}
      <div ref={listRef} className="space-y-2.5 flex-1 overflow-y-auto pr-1">
        {visible.length === 0 ? (
          <div className="py-10 text-center text-slate-500 text-xs space-y-1">
            <MessageSquare size={24} className="mx-auto text-slate-600 stroke-1" />
            <p>
              {comments.length === 0
                ? 'Nenhum comentário nesta tela.'
                : activeTab === 'open'
                ? 'Nenhum comentário pendente.'
                : 'Nenhum comentário resolvido.'}
            </p>
            <p className="text-[10px] text-slate-600">
              {comments.length === 0
                ? 'Clique com botão direito em qualquer elemento para comentar.'
                : 'Ajuste a busca para encontrar outro apontamento.'}
            </p>
          </div>
        ) : (
          visible.map((c) => {
            const isResolved = c.status === 'resolved';
            const focused = focusedCommentId === c.id;
            return (
              <div
                key={c.id}
                id={`mb-comment-${c.id}`}
                className={`p-3 rounded-lg border text-xs space-y-2 transition-all ${
                  focused
                    ? 'border-mockbird-cyan ring-1 ring-mockbird-cyan/40 bg-mockbird-card'
                    : isResolved
                    ? 'bg-mockbird-bg/60 border-mockbird-border/40'
                    : 'bg-mockbird-card border-mockbird-border hover:border-mockbird-borderlight shadow-sm'
                }`}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-medium text-slate-200 flex items-center gap-1.5">
                    <span className="w-4 h-4 rounded-full bg-slate-700 text-white flex items-center justify-center text-[9px] font-semibold">
                      {c.author_name?.[0]?.toUpperCase() || 'U'}
                    </span>
                    {c.author_name}
                  </span>
                  <span className="text-[10px] text-slate-500 flex items-center gap-1 font-mono">
                    <Clock size={10} />
                    {new Date(c.created_at).toLocaleDateString('pt-BR')}
                  </span>
                </div>

                <button
                  type="button"
                  onClick={() => copyText(c.element_mb_id).catch(() => {})}
                  className="block max-w-full truncate text-left text-[10px] font-mono text-mockbird-cyan/80 hover:text-mockbird-cyan"
                  title="Copiar seletor do elemento"
                >
                  {c.element_mb_id || '(sem seletor)'}
                </button>
                {c.element_snippet && (
                  <p className="text-[10px] text-slate-500 italic truncate" title={c.element_snippet}>
                    “{c.element_snippet}”
                  </p>
                )}

                <p className={`leading-relaxed text-xs whitespace-pre-wrap ${isResolved ? 'text-slate-500' : 'text-slate-300'}`}>
                  {c.body}
                </p>

                {replyFor === c.id && (
                  <div className="flex items-center gap-1.5 pt-1">
                    <input
                      autoFocus
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleReply(c.id);
                        }
                        if (e.key === 'Escape') {
                          setReplyFor(null);
                          setReplyText('');
                        }
                      }}
                      placeholder="Responder…"
                      className="mb-input !text-[11px] !py-1 flex-1"
                    />
                    <button
                      type="button"
                      onClick={() => handleReply(c.id)}
                      disabled={!replyText.trim()}
                      className="text-mockbird-cyan hover:text-white disabled:opacity-40 p-1"
                      aria-label="Enviar resposta"
                      title="Enviar resposta"
                    >
                      <Send size={12} />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setReplyFor(null);
                        setReplyText('');
                      }}
                      className="text-slate-500 hover:text-slate-300 p-1"
                      aria-label="Cancelar resposta"
                      title="Cancelar"
                    >
                      <X size={12} />
                    </button>
                  </div>
                )}

                <div className="flex items-center justify-between pt-2 border-t border-mockbird-border/60 gap-1">
                  <div className="flex items-center gap-1">
                    <button
                      onClick={() => onSendToAI(`Corrija na tela o seguinte apontamento: "${c.body}"`)}
                      className="text-[11px] text-mockbird-cyan hover:underline font-medium flex items-center gap-1"
                      title="Pedir para a IA ajustar na tela com 1 clique"
                    >
                      <Sparkles size={11} />
                      <span>Corrigir com IA</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleCopy(c)}
                      className="text-[11px] text-slate-400 hover:text-slate-200 font-medium flex items-center gap-1 px-1"
                      title="Copiar este comentário para usar externamente"
                    >
                      {copiedId === c.id ? <Check size={11} className="text-emerald-400" /> : <Copy size={11} />}
                      <span>{copiedId === c.id ? 'Copiado' : 'Copiar'}</span>
                    </button>
                  </div>

                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        setReplyFor(c.id);
                        setReplyText('');
                      }}
                      className="text-[11px] text-slate-400 hover:text-slate-200 font-medium flex items-center gap-1 px-1"
                      title="Responder a este comentário"
                    >
                      <Reply size={11} />
                    </button>
                    {!isResolved ? (
                      <button
                        onClick={() => handleResolve(c.id)}
                        className="text-[11px] text-slate-400 hover:text-emerald-400 font-medium flex items-center gap-1 px-1"
                        title="Marcar como resolvido"
                      >
                        <Check size={12} />
                        <span>Resolver</span>
                      </button>
                    ) : (
                      <button
                        onClick={() => handleReopen(c.id)}
                        className="text-[11px] text-emerald-400/90 hover:text-emerald-300 font-medium flex items-center gap-1 px-1"
                        title="Reabrir comentário"
                      >
                        <RotateCcw size={11} />
                        <span>Reabrir</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => handleDelete(c.id)}
                      className="text-[11px] text-slate-500 hover:text-red-400 font-medium flex items-center gap-1 px-1"
                      title="Excluir comentário"
                      aria-label="Excluir comentário"
                    >
                      <Trash2 size={11} />
                    </button>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
