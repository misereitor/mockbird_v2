/**
 * Resolve o destino de um clique no mock para uma tela do projeto.
 *
 * Aceita o que aparece no HTML: `02-cadastro.html`, `cadastro.html`,
 * `../login/01-login.html`, `#/cadastro` ou o nome da tela. O prefixo numérico
 * dos arquivos do corpus v1 (`02-`) é ignorado, então `02-cadastro.html` casa
 * com a tela "Cadastro".
 */

export interface NavScreen {
  id: string;
  name: string;
  slug?: string;
  is_entry?: boolean;
  is_main?: boolean;
  html_content?: string;
}

interface V1ScreenMeta {
  file: string;
  basename: string;
  id: string;
}

const V1_META_RE = /<meta\s+name=["']mockbird-v1-file["']\s+content=["']([^"']+)["'](?:\s+data-v1-id=["']([^"']*)["'])?/i;

function extractV1Meta(screen: NavScreen): V1ScreenMeta | null {
  const html = screen.html_content;
  if (!html) return null;
  const headSlice = html.slice(0, 4096);
  const match = V1_META_RE.exec(headSlice);
  if (!match) return null;
  const file = match[1].replace(/\\/g, '/').replace(/^\/+/, '').toLowerCase();
  const basename = file.split('/').pop() || file;
  const id = (match[2] || '').toLowerCase();
  return { file, basename, id };
}

/** Normaliza um alvo/nome para comparação. */
export function screenKey(value: string): string {
  let raw = String(value || '').trim();
  if (!raw) return '';
  // Se começar com #/ ou #, limpa o prefixo de rota SPA
  raw = raw.replace(/^#\/?/, '');
  // Separa query params e fragmentos adicionais
  raw = raw.split('?')[0].split('#')[0];
  raw = raw.replace(/\\/g, '/');
  raw = raw.split('/').filter(Boolean).pop() || raw;
  raw = raw.replace(/\.html?$/i, '');
  try {
    raw = decodeURIComponent(raw);
  } catch {
    /* mantém o valor original */
  }
  return raw
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/^\d+[\s._-]*/, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

/** Índice da tela correspondente ao alvo, ou -1. */
export function resolveScreenIndex(target: string, screens: NavScreen[]): number {
  if (!target || !screens || screens.length === 0) return -1;
  const trimmed = target.trim();

  // Se o alvo for a rota raiz, vazia, ou placeholder padrão do Mockbird,
  // direciona com segurança para a tela inicial do projeto (is_entry/is_main ou índice 0).
  if (
    trimmed === 'mockbird://tela' ||
    trimmed === '/' ||
    trimmed === '#' ||
    trimmed === '#/' ||
    trimmed.toLowerCase() === 'home'
  ) {
    const entryIdx = screens.findIndex((s) => s.is_entry || s.is_main);
    return entryIdx >= 0 ? entryIdx : 0;
  }

  const key = screenKey(target);
  if (!key) {
    const entryIdx = screens.findIndex((s) => s.is_entry || s.is_main);
    return entryIdx >= 0 ? entryIdx : 0;
  }

  const byId = screens.findIndex((screen) => screen.id === trimmed);
  if (byId >= 0) return byId;

  // Resolução exata por metadados de arquivo do Mockbird v1 (<meta name="mockbird-v1-file">)
  const cleanTargetPath = trimmed
    .split('?')[0]
    .split('#')[0]
    .replace(/\\/g, '/')
    .replace(/^(\.\.\/|\.\/|\/)+/, '')
    .toLowerCase();
  const cleanTargetBase = cleanTargetPath.split('/').pop() || cleanTargetPath;
  const metas = screens.map(extractV1Meta);

  if (cleanTargetPath) {
    const byExactV1File = metas.findIndex((m) => m && m.file === cleanTargetPath);
    if (byExactV1File >= 0) return byExactV1File;

    const byV1Basename = metas.findIndex((m) => m && m.basename === cleanTargetBase);
    if (byV1Basename >= 0) return byV1Basename;

    const byV1Id = metas.findIndex((m) => m && m.id && (m.id === key || screenKey(m.id) === key));
    if (byV1Id >= 0) return byV1Id;

    if (cleanTargetPath.includes('/')) {
      const folder = cleanTargetPath.split('/')[0];
      const byV1FolderFirst = metas.findIndex((m) => m && m.file.startsWith(folder + '/01-'));
      if (byV1FolderFirst >= 0) return byV1FolderFirst;
    }
  }

  const bySlug = screens.findIndex((screen) => screen.slug && screenKey(screen.slug) === key);
  if (bySlug >= 0) return bySlug;

  const keys = screens.map((screen) => screenKey(screen.name));
  const exact = keys.indexOf(key);
  if (exact >= 0) return exact;

  // Equivalência sem hífens (ex: "whitelabel" === "white-label")
  const compactKey = key.replace(/-/g, '');
  const byCompact = keys.findIndex((candidate) => candidate.replace(/-/g, '') === compactKey);
  if (byCompact >= 0) return byCompact;

  const partial = keys.findIndex(
    (candidate) => candidate.length >= 3 && (candidate.includes(key) || key.includes(candidate)),
  );
  if (partial >= 0) return partial;

  // Fallback por tokens significativos (ex: "agentes-ia" -> "agentes-de-ia", "kanban-mobile" -> "kanban-crm-mobile")
  const STOP_WORDS = new Set(['de', 'da', 'do', 'das', 'dos', 'para', 'com', 'por']);
  const targetTokens = key.split('-').filter((t) => t.length >= 2 && !STOP_WORDS.has(t));
  if (targetTokens.length > 0) {
    let bestIdx = -1;
    let bestScore = 0;
    keys.forEach((candidate, idx) => {
      const candTokens = candidate.split('-').filter((t) => t.length >= 2 && !STOP_WORDS.has(t));
      const matched = targetTokens.filter((t) => candTokens.includes(t)).length;
      if (matched === targetTokens.length && matched > bestScore) {
        bestScore = matched;
        bestIdx = idx;
      }
    });
    if (bestIdx >= 0) return bestIdx;
  }

  if (trimmed.startsWith('mockbird://')) {
    const entryIdx = screens.findIndex((s) => s.is_entry || s.is_main);
    return entryIdx >= 0 ? entryIdx : 0;
  }

  return -1;
}
