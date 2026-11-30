import React, { useEffect, useState, useMemo, useRef, useCallback } from 'react';
import {
  X,
  Settings,
  MoreVertical,
  MousePointer2,
  Smartphone,
  Ban,
  Search,
  ChevronRight,
  ChevronDown,
  PanelRight,
  PanelBottom,
  AlertTriangle,
  AlertCircle,
  Plus,
  Trash2,
  Copy,
  Code2,
  EyeOff,
  Check,
  FileCode
} from 'lucide-react';

type NodeItem = {
  id: string;
  tag: string;
  attributes: Record<string, string>;
  textSnippet: string;
  parentId: string | null;
  childIds: string[];
  rect: { x?: number; y?: number; width: number; height: number };
};

type ConsoleItem = {
  level: string;
  text: string;
  timestamp?: string;
};

type NetworkItem = {
  id?: string;
  method: string;
  url: string;
  status: number;
  statusText?: string;
  duration: number;
  ok: boolean;
  error?: string;
  reqType?: string;
  requestHeaders?: Record<string, string>;
  responseHeaders?: Record<string, string>;
  requestBody?: string;
  responseBody?: string;
  size?: number;
};

type MatchedCssRule = {
  selector: string;
  source: string;
  declarations: Record<string, string>;
};

type BoxModelInfo = {
  width: number;
  height: number;
  margin: { top: number; right: number; bottom: number; left: number };
  border: { top: number; right: number; bottom: number; left: number };
  padding: { top: number; right: number; bottom: number; left: number };
  position: string;
  display: string;
  boxSizing: string;
};

export interface DevToolsDockProps {
  dockPosition?: 'right' | 'bottom';
  onDockChange?: (position: 'right' | 'bottom') => void;
  onClose?: () => void;
  initialTab?: 'elements' | 'console' | 'network' | 'sources';
  targetNodeId?: string | null;
  screenKey?: string;
  onToggleDeviceToolbar?: () => void;
  deviceToolbarActive?: boolean;
  iframeSelector?: string;
}

export function DevToolsDock({
  dockPosition = 'right',
  onDockChange,
  onClose,
  initialTab,
  targetNodeId,
  screenKey,
  onToggleDeviceToolbar,
  deviceToolbarActive = false,
  iframeSelector = 'iframe[data-mockbird-canvas="frame"]',
}: DevToolsDockProps) {
  const [tab, setTab] = useState<'elements' | 'console' | 'network' | 'sources'>(initialTab || 'elements');
  const [nodes, setNodes] = useState<NodeItem[]>([]);
  const [consoleItems, setConsoleItems] = useState<ConsoleItem[]>([]);
  const [network, setNetwork] = useState<NetworkItem[]>([]);
  const [inlineStyles, setInlineStyles] = useState<Record<string, string>>({});
  const [disabledProps, setDisabledProps] = useState<Record<string, string>>({});
  const [computedStyles, setComputedStyles] = useState<Record<string, string>>({});
  const [matchedRules, setMatchedRules] = useState<MatchedCssRule[]>([]);
  const [boxModel, setBoxModel] = useState<BoxModelInfo | null>(null);
  const [elementClasses, setElementClasses] = useState<string>('');
  const [selected, setSelected] = useState<string | null>(null);
  const [profile, setProfile] = useState('off');
  const [expandedNodes, setExpandedNodes] = useState<Set<string>>(new Set());
  const [showDockMenu, setShowDockMenu] = useState(false);
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [consoleInput, setConsoleInput] = useState('');
  const [consoleFilter, setConsoleFilter] = useState('');
  const [consoleLevelFilter, setConsoleLevelFilter] = useState<'all' | 'error' | 'warn' | 'info'>('all');
  const [consoleHistory, setConsoleHistory] = useState<string[]>([]);
  const [historyCursor, setHistoryCursor] = useState<number>(-1);
  const [inspectActive, setInspectActive] = useState(false);

  // Busca na Árvore DOM
  const [domSearch, setDomSearch] = useState('');
  const [showDomSearch, setShowDomSearch] = useState(false);

  // Edição inline de atributos / texto / outerHTML na Árvore DOM
  const [editingAttr, setEditingAttr] = useState<{ nodeId: string; name: string; value: string; isNew?: boolean } | null>(null);
  const [editingTextNodeId, setEditingTextNodeId] = useState<string | null>(null);
  const [editingTextValue, setEditingTextValue] = useState('');
  const [editingOuterHtmlNodeId, setEditingOuterHtmlNodeId] = useState<string | null>(null);
  const [editingOuterHtmlValue, setEditingOuterHtmlValue] = useState('');
  const [nodeCtxMenu, setNodeCtxMenu] = useState<{ x: number; y: number; node: NodeItem } | null>(null);

  // Sub-aba inferior de Elements: Styles | Computed | Layout (Box Model)
  const [elementsSubTab, setElementsSubTab] = useState<'styles' | 'computed'>('styles');
  const [computedFilter, setComputedFilter] = useState('');
  const [stylesFilter, setStylesFilter] = useState('');
  const [showClassToggles, setShowClassToggles] = useState(false);
  const [newClassToken, setNewClassToken] = useState('');

  // Estados de Nova Propriedade de Estilo
  const [newPropName, setNewPropName] = useState('');
  const [newPropVal, setNewPropVal] = useState('');
  const [editingClass, setEditingClass] = useState(false);
  const [classInputValue, setClassInputValue] = useState('');

  // Estados de Network
  const [networkFilter, setNetworkFilter] = useState('');
  const [selectedNetReq, setSelectedNetReq] = useState<NetworkItem | null>(null);
  const [netDetailTab, setNetDetailTab] = useState<'headers' | 'payload' | 'response'>('headers');
  const [preserveLog, setPreserveLog] = useState(false);

  // Preferências do DevTools (Settings)
  const [showBoxModelInStyles, setShowBoxModelInStyles] = useState(true);
  const [wordWrapDom, setWordWrapDom] = useState(false);
  const [showTimestamps, setShowTimestamps] = useState(false);

  // HTML para a aba Sources
  const [sourceHtml, setSourceHtml] = useState('');

  const message = useCallback((payload: Record<string, unknown>) => {
    const frame =
      document.querySelector<HTMLIFrameElement>(iframeSelector) ||
      document.querySelector<HTMLIFrameElement>('iframe[data-mockbird-canvas="frame"]') ||
      document.querySelector<HTMLIFrameElement>('iframe');
    frame?.contentWindow?.postMessage(payload, '*');
  }, [iframeSelector]);

  useEffect(() => {
    if (initialTab) setTab(initialTab);
  }, [initialTab]);

  // Ao trocar de tela, solicita imediatamente a nova árvore DOM
  useEffect(() => {
    if (!screenKey) return;
    setSelected(null);
    setDisabledProps({});
    const t = window.setTimeout(() => {
      message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_DOM' });
    }, 80);
    return () => window.clearTimeout(t);
  }, [screenKey, message]);

  // 1. Redimensionamento da Janela DevTools
  const [dockWidth, setDockWidth] = useState<number>(() => {
    const saved = localStorage.getItem('mb_devtools_width');
    return saved ? Math.max(320, Math.min(920, Number(saved))) : 500;
  });
  const [dockHeight, setDockHeight] = useState<number>(() => {
    const saved = localStorage.getItem('mb_devtools_height');
    return saved ? Math.max(180, Math.min(680, Number(saved))) : 300;
  });

  // 2. Redimensionamento Interno (Divisão entre Árvore DOM e Styles)
  const [splitPercent, setSplitPercent] = useState<number>(() => {
    const saved = localStorage.getItem('mb_devtools_split_percent');
    return saved ? Math.max(25, Math.min(80, Number(saved))) : 50;
  });

  const isResizingDock = useRef(false);
  const isResizingSplit = useRef(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const treeContainerRef = useRef<HTMLDivElement>(null);

  const nodeMap = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);
  const rootNodes = useMemo(() => nodes.filter((n) => !n.parentId || !nodeMap.has(n.parentId)), [nodes, nodeMap]);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const nodeMapRef = useRef(nodeMap);
  nodeMapRef.current = nodeMap;
  const preserveLogRef = useRef(preserveLog);
  preserveLogRef.current = preserveLog;

  // Função para abrir automaticamente todos os pais até o nó selecionado
  const expandAncestors = useCallback((nodeId: string, map: Map<string, NodeItem>) => {
    const toExpand: string[] = [];
    let cur = map.get(nodeId);
    while (cur && cur.parentId) {
      toExpand.push(cur.parentId);
      cur = map.get(cur.parentId);
    }
    if (toExpand.length > 0) {
      setExpandedNodes((prev) => {
        const next = new Set(prev);
        toExpand.forEach((id) => next.add(id));
        return next;
      });
    }
  }, []);

  // Sempre que o nó selecionado mudar ou a árvore expandir, garante que os ancestrais
  // estejam abertos e rola suavemente a árvore DOM até a linha do elemento selecionado
  useEffect(() => {
    if (!selected || tab !== 'elements') return;
    if (nodeMapRef.current.has(selected)) {
      expandAncestors(selected, nodeMapRef.current);
    }
    const timer = window.setTimeout(() => {
      const container = treeContainerRef.current;
      if (!container) return;
      const el = container.querySelector<HTMLElement>(`[data-devtools-node-id="${selected}"]`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
      }
    }, 40);
    return () => window.clearTimeout(timer);
  }, [selected, tab, nodes.length, expandAncestors]);

  // Quando targetNodeId vem de fora (ex: clique direito -> Inspecionar elemento)
  useEffect(() => {
    if (targetNodeId) {
      setTab('elements');
      setSelected(targetNodeId);
      expandAncestors(targetNodeId, nodeMapRef.current);
      message({ type: 'MOCKBIRD_DEVTOOLS_SELECT_NODE', nodeId: targetNodeId });
      message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_STYLES', nodeId: targetNodeId });
    }
  }, [targetNodeId, expandAncestors, message]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      const data = event.data;
      if (!data) return;

      if (data.type === 'MOCKBIRD_DEVTOOLS_CONSOLE') {
        setConsoleItems((items) =>
          [...items, { level: data.level, text: data.text, timestamp: data.timestamp }].slice(-300)
        );
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_CONSOLE_CLEAR') {
        setConsoleItems([]);
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_NETWORK') {
        setNetwork((items) => [...items, data].slice(-300));
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_DOM_TREE') {
        const newNodes: NodeItem[] = data.nodes || [];
        setNodes(newNodes);
        const newMap = new Map(newNodes.map((n) => [n.id, n]));

        setExpandedNodes((prev) => {
          const next = new Set<string>();
          prev.forEach((id) => {
            if (newMap.has(id)) next.add(id);
          });
          if (next.size === 0 && newNodes.length > 0) {
            newNodes.forEach((n: NodeItem) => {
              if (n.tag === 'html' || n.tag === 'body') {
                next.add(n.id);
              }
            });
          }
          return next;
        });

        const curSelected = selectedRef.current;
        if ((!curSelected || !newMap.has(curSelected)) && newNodes[0]) {
          const bodyNode = newNodes.find((n: NodeItem) => n.tag === 'body') || newNodes[0];
          setSelected(bodyNode.id);
          message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_STYLES', nodeId: bodyNode.id });
        }
      }
      if (data.type === 'MOCKBIRD_ELEMENT_SELECTED' && data.devtoolsNodeId) {
        setSelected(data.devtoolsNodeId);
        setDisabledProps({});
        expandAncestors(data.devtoolsNodeId, nodeMapRef.current);
        message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_STYLES', nodeId: data.devtoolsNodeId });
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_INSPECT_PICKED' && data.devtoolsNodeId) {
        setInspectActive(false);
        setTab('elements');
        if (Array.isArray(data.nodes) && data.nodes.length > 0) {
          setNodes(data.nodes);
          const freshMap = new Map<string, NodeItem>(data.nodes.map((n: NodeItem) => [n.id, n]));
          nodeMapRef.current = freshMap;
        }
        setSelected(data.devtoolsNodeId);
        setDisabledProps({});
        expandAncestors(data.devtoolsNodeId, nodeMapRef.current);
        message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_STYLES', nodeId: data.devtoolsNodeId });
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_INSPECT_SHORTCUT') {
        setInspectActive(Boolean(data.active));
        if (data.active) setTab('elements');
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_STYLES') {
        setInlineStyles(data.inlineStyles || {});
        setComputedStyles(data.computedStyles || {});
        setMatchedRules(data.matchedRules || []);
        setBoxModel(data.boxModel || null);
        setElementClasses(data.className || '');
        setClassInputValue(data.className || '');
      }
      if (data.type === 'MOCKBIRD_DEVTOOLS_NODE_OUTER_HTML') {
        if (data.mode === 'sources') {
          setSourceHtml(data.html || '');
        } else if (data.mode === 'copy') {
          navigator.clipboard?.writeText(data.html || '');
        } else {
          setEditingOuterHtmlNodeId(data.nodeId);
          setEditingOuterHtmlValue(data.html || '');
        }
      }
    };

    window.addEventListener('message', onMessage);
    const requestDom = () => message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_DOM' });
    const onFrameLoad = () => {
      if (!preserveLogRef.current) {
        setConsoleItems([]);
        setNetwork([]);
      }
      requestDom();
    };
    const frame =
      document.querySelector<HTMLIFrameElement>(iframeSelector) ||
      document.querySelector<HTMLIFrameElement>('iframe[data-mockbird-canvas="frame"]') ||
      document.querySelector<HTMLIFrameElement>('iframe');
    frame?.addEventListener('load', onFrameLoad);
    requestDom();
    const timer = window.setInterval(requestDom, 2500);

    return () => {
      window.removeEventListener('message', onMessage);
      frame?.removeEventListener('load', onFrameLoad);
      window.clearInterval(timer);
    };
  }, [expandAncestors, iframeSelector, message]);

  // Atualiza código na aba Sources quando selecionada
  useEffect(() => {
    if (tab === 'sources') {
      const rootNode = nodes.find((n) => n.tag === 'html') || nodes.find((n) => n.tag === 'body') || nodes[0];
      if (rootNode) {
        message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_OUTER_HTML', nodeId: rootNode.id, mode: 'sources' });
      }
    }
  }, [tab, nodes, message]);

  // Fechar menu de contexto da árvore DOM ao clicar fora
  useEffect(() => {
    if (!nodeCtxMenu) return;
    const close = () => setNodeCtxMenu(null);
    window.addEventListener('click', close);
    return () => window.removeEventListener('click', close);
  }, [nodeCtxMenu]);

  // Arraste de Redimensionamento do DevTools (Largura ou Altura)
  const handleDockResizeStart = (e: React.MouseEvent) => {
    e.preventDefault();
    isResizingDock.current = true;
    const startX = e.clientX;
    const startY = e.clientY;
    const startWidth = dockWidth;
    const startHeight = dockHeight;

    const onMouseMove = (ev: MouseEvent) => {
      if (!isResizingDock.current) return;
      if (dockPosition === 'right') {
        const delta = startX - ev.clientX;
        const next = Math.max(320, Math.min(920, startWidth + delta));
        setDockWidth(next);
        localStorage.setItem('mb_devtools_width', String(next));
      } else {
        const delta = startY - ev.clientY;
        const next = Math.max(180, Math.min(680, startHeight + delta));
        setDockHeight(next);
        localStorage.setItem('mb_devtools_height', String(next));
      }
    };

    const onMouseUp = () => {
      isResizingDock.current = false;
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  // Arraste de Redimensionamento Interno (Splitter Horizontal entre Árvore e Styles)
  const handleSplitResizeStart = (e: React.MouseEvent) => {
    e.preventDefault();
    isResizingSplit.current = true;
    const container = containerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();

    const onMouseMove = (ev: MouseEvent) => {
      if (!isResizingSplit.current) return;
      const relativeY = ev.clientY - rect.top;
      const percent = Math.max(20, Math.min(80, (relativeY / rect.height) * 100));
      setSplitPercent(percent);
      localStorage.setItem('mb_devtools_split_percent', String(percent));
    };

    const onMouseUp = () => {
      isResizingSplit.current = false;
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  const pick = useCallback((id: string) => {
    setSelected(id);
    setDisabledProps({});
    message({ type: 'MOCKBIRD_DEVTOOLS_SELECT_NODE', nodeId: id });
    message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_STYLES', nodeId: id });
  }, [message]);

  const handleNodeClick = (node: NodeItem) => {
    pick(node.id);
  };

  const handleNodeHover = (nodeId: string | null) => {
    message({ type: 'MOCKBIRD_DEVTOOLS_HOVER_NODE', nodeId });
  };

  const toggleExpand = (id: string, e?: React.MouseEvent) => {
    e?.stopPropagation();
    setExpandedNodes((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  // Lista linear de nós visíveis na árvore para navegação por teclado (Setas ↑/↓/←/→/Delete/H)
  const visibleNodeIds = useMemo(() => {
    const list: string[] = [];
    const traverse = (n: NodeItem) => {
      list.push(n.id);
      if (expandedNodes.has(n.id)) {
        n.childIds.forEach((cid) => {
          const child = nodeMap.get(cid);
          if (child) traverse(child);
        });
      }
    };
    rootNodes.forEach(traverse);
    return list;
  }, [rootNodes, expandedNodes, nodeMap]);

  const handleTreeKeyDown = (e: React.KeyboardEvent) => {
    if (editingAttr || editingTextNodeId || editingOuterHtmlNodeId) return;
    if ((e.ctrlKey || e.metaKey) && (e.key === 'f' || e.key === 'F')) {
      e.preventDefault();
      setShowDomSearch((v) => !v);
      return;
    }
    if (!selected) return;
    const currentNode = nodeMap.get(selected);
    if (!currentNode) return;

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      const idx = visibleNodeIds.indexOf(selected);
      if (idx >= 0 && idx < visibleNodeIds.length - 1) {
        pick(visibleNodeIds[idx + 1]);
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const idx = visibleNodeIds.indexOf(selected);
      if (idx > 0) {
        pick(visibleNodeIds[idx - 1]);
      }
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      if (currentNode.childIds.length > 0) {
        if (!expandedNodes.has(selected)) {
          toggleExpand(selected);
        } else {
          pick(currentNode.childIds[0]);
        }
      }
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      if (expandedNodes.has(selected) && currentNode.childIds.length > 0) {
        toggleExpand(selected);
      } else if (currentNode.parentId && nodeMap.has(currentNode.parentId)) {
        pick(currentNode.parentId);
      }
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      if (currentNode.tag !== 'html' && currentNode.tag !== 'head' && currentNode.tag !== 'body') {
        message({ type: 'MOCKBIRD_DEVTOOLS_DELETE_NODE', nodeId: selected });
      }
    } else if (e.key === 'h' || e.key === 'H') {
      e.preventDefault();
      message({ type: 'MOCKBIRD_DEVTOOLS_TOGGLE_HIDE_NODE', nodeId: selected });
    } else if (e.key === 'F2' || e.key === 'Enter') {
      e.preventDefault();
      message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_OUTER_HTML', nodeId: selected, mode: 'edit' });
    }
  };

  // Trilha de breadcrumbs do nó selecionado na barra inferior da aba Elements
  const domBreadcrumbs = useMemo(() => {
    if (!selected) return [];
    const trail: NodeItem[] = [];
    let cur = nodeMap.get(selected);
    while (cur) {
      trail.unshift(cur);
      cur = cur.parentId ? nodeMap.get(cur.parentId) : undefined;
    }
    return trail;
  }, [selected, nodeMap]);

  // Funções de Edição de Estilo em Tempo Real
  const updateStyleProperty = (property: string, value: string) => {
    if (!selected) return;
    setInlineStyles((prev) => {
      const next = { ...prev };
      if (!value) delete next[property];
      else next[property] = value;
      return next;
    });
    message({
      type: 'MOCKBIRD_DEVTOOLS_UPDATE_STYLE',
      nodeId: selected,
      property,
      value,
    });
  };

  const toggleStyleCheckbox = (property: string, currentValue: string) => {
    if (!selected) return;
    if (property in disabledProps) {
      const restored = disabledProps[property];
      setDisabledProps((prev) => {
        const next = { ...prev };
        delete next[property];
        return next;
      });
      updateStyleProperty(property, restored);
    } else {
      setDisabledProps((prev) => ({ ...prev, [property]: currentValue }));
      message({
        type: 'MOCKBIRD_DEVTOOLS_UPDATE_STYLE',
        nodeId: selected,
        property,
        value: '',
      });
    }
  };

  const handleAddStyle = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected || !newPropName.trim()) return;
    let prop = newPropName.trim().toLowerCase();
    let val = newPropVal.trim();
    // Suporta colar "color: red" diretamente no campo de propriedade
    if (prop.includes(':') && !val) {
      const parts = prop.split(':');
      prop = parts[0].trim();
      val = parts.slice(1).join(':').replace(/;$/, '').trim();
    }
    if (!prop) return;
    updateStyleProperty(prop, val || 'initial');
    setNewPropName('');
    setNewPropVal('');
  };

  const applyClassString = (nextClasses: string) => {
    if (!selected) return;
    const cleaned = nextClasses.trim().replace(/\s+/g, ' ');
    setElementClasses(cleaned);
    setClassInputValue(cleaned);
    message({
      type: 'MOCKBIRD_DEVTOOLS_UPDATE_CLASSES',
      nodeId: selected,
      className: cleaned,
    });
    message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_DOM' });
  };

  const handleUpdateClasses = (e: React.FormEvent) => {
    e.preventDefault();
    applyClassString(classInputValue);
    setEditingClass(false);
  };

  const toggleSingleClass = (cls: string) => {
    const tokens = elementClasses.split(/\s+/).filter(Boolean);
    const exists = tokens.includes(cls);
    const next = exists ? tokens.filter((c) => c !== cls) : [...tokens, cls];
    applyClassString(next.join(' '));
  };

  const handleAddSingleClass = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newClassToken.trim()) return;
    const tokens = elementClasses.split(/\s+/).filter(Boolean);
    const toAdd = newClassToken.trim().split(/\s+/).filter(Boolean);
    const merged = Array.from(new Set([...tokens, ...toAdd]));
    applyClassString(merged.join(' '));
    setNewClassToken('');
  };

  // Edição de atributos na Árvore DOM
  const commitAttributeEdit = () => {
    if (!editingAttr) return;
    const { nodeId, name, value } = editingAttr;
    const trimmedName = name.trim();
    const trimmedVal = value.trim();
    if (trimmedName) {
      message({
        type: 'MOCKBIRD_DEVTOOLS_UPDATE_ATTRIBUTE',
        nodeId,
        name: trimmedName,
        value: trimmedVal || null,
      });
      if (trimmedName === 'class' && nodeId === selected) {
        setElementClasses(trimmedVal);
        setClassInputValue(trimmedVal);
      }
    }
    setEditingAttr(null);
  };

  const commitTextEdit = (nodeId: string) => {
    message({
      type: 'MOCKBIRD_DEVTOOLS_UPDATE_TEXT',
      nodeId,
      text: editingTextValue,
    });
    setEditingTextNodeId(null);
  };

  const commitOuterHtmlEdit = () => {
    if (!editingOuterHtmlNodeId) return;
    message({
      type: 'MOCKBIRD_DEVTOOLS_EDIT_OUTER_HTML',
      nodeId: editingOuterHtmlNodeId,
      html: editingOuterHtmlValue,
    });
    setEditingOuterHtmlNodeId(null);
  };

  const throttle = (value: string) => {
    setProfile(value);
    message({ type: 'MOCKBIRD_DEVTOOLS_SET_THROTTLE', profile: value });
  };

  const errorCount = consoleItems.filter((i) => i.level === 'error').length;
  const warnCount = consoleItems.filter((i) => i.level === 'warn').length;

  const isColorValue = (val: string) => {
    if (!val) return false;
    return /^(#[0-9a-f]{3,8}|rgba?\([^)]+\)|hsla?\([^)]+\))$/i.test(val.trim());
  };

  // Verifica se o nó corresponde à busca na árvore DOM
  const matchesDomQuery = (node: NodeItem, q: string): boolean => {
    if (!q) return false;
    const lower = q.toLowerCase();
    if (node.tag.toLowerCase().includes(lower)) return true;
    if (node.textSnippet && node.textSnippet.toLowerCase().includes(lower)) return true;
    for (const [k, v] of Object.entries(node.attributes)) {
      if (k.toLowerCase().includes(lower) || v.toLowerCase().includes(lower)) return true;
      if (k === 'id' && `#${v.toLowerCase()}` === lower) return true;
      if (k === 'class' && v.toLowerCase().split(/\s+/).some((c) => `.${c}` === lower)) return true;
    }
    return false;
  };

  // Renderizador recursivo fiel ao Chrome DevTools Elements Tree
  const renderElementNode = (node: NodeItem, depth: number = 0) => {
    const hasChildren = node.childIds.length > 0;
    const isExpanded = expandedNodes.has(node.id);
    const isSelected = selected === node.id;
    const isCustomElement = node.tag.includes('-');
    const isSearchMatch = domSearch.trim().length > 0 && matchesDomQuery(node, domSearch.trim());
    const isEditingThisHtml = editingOuterHtmlNodeId === node.id;

    if (isEditingThisHtml) {
      return (
        <div
          key={node.id}
          className="my-1 p-2 rounded bg-[#161b22] border border-[#8ab4f8] font-mono text-[11px]"
          style={{ marginLeft: `${depth * 14 + 4}px` }}
        >
          <div className="flex items-center justify-between text-[10px] text-[#8ab4f8] mb-1 font-sans">
            <span>Edit as HTML (&lt;{node.tag}&gt;) — Ctrl+Enter para aplicar</span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setEditingOuterHtmlNodeId(null)}
                className="px-1.5 py-0.5 rounded text-slate-400 hover:text-white"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={commitOuterHtmlEdit}
                className="px-2 py-0.5 rounded bg-[#8ab4f8] text-black font-semibold"
              >
                Aplicar HTML
              </button>
            </div>
          </div>
          <textarea
            autoFocus
            rows={5}
            value={editingOuterHtmlValue}
            onChange={(e) => setEditingOuterHtmlValue(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                e.preventDefault();
                commitOuterHtmlEdit();
              } else if (e.key === 'Escape') {
                e.preventDefault();
                setEditingOuterHtmlNodeId(null);
              }
            }}
            className="w-full bg-[#0d1117] text-[#e8eaed] p-2 rounded border border-[#30363d] outline-none font-mono text-[11px] resize-y"
          />
        </div>
      );
    }

    return (
      <div key={node.id} className={`font-mono text-[11px] leading-5 select-text ${wordWrapDom ? 'whitespace-normal break-all' : 'whitespace-nowrap'}`}>
        <div
          data-devtools-node-id={node.id}
          onClick={() => handleNodeClick(node)}
          onDoubleClick={(e) => toggleExpand(node.id, e)}
          onContextMenu={(e) => {
            e.preventDefault();
            e.stopPropagation();
            pick(node.id);
            setNodeCtxMenu({ x: e.clientX, y: e.clientY, node });
          }}
          onMouseEnter={() => handleNodeHover(node.id)}
          onMouseLeave={() => handleNodeHover(null)}
          className={`group flex items-center hover:bg-[#282f3a] cursor-pointer py-[1px] px-1 rounded-sm transition-colors ${
            isSelected
              ? 'bg-[#0e3a64] text-white hover:bg-[#124474]'
              : isSearchMatch
              ? 'bg-amber-500/20 text-amber-200 ring-1 ring-amber-400/50'
              : 'text-[#abb2bf]'
          }`}
          style={{ paddingLeft: `${depth * 14 + 4}px` }}
        >
          {hasChildren ? (
            <button
              type="button"
              onClick={(e) => toggleExpand(node.id, e)}
              className="w-4 h-4 flex items-center justify-center text-slate-400 hover:text-white shrink-0 mr-0.5 rounded hover:bg-white/10"
              title={isExpanded ? 'Recolher' : 'Expandir'}
            >
              {isExpanded ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
            </button>
          ) : (
            <span className="w-4 mr-0.5 shrink-0" />
          )}

          <span className="text-[#80868b]">&lt;</span>
          <span className="text-[#5db0d7] font-semibold">{node.tag}</span>

          {Object.entries(node.attributes).map(([attrName, attrVal]) => {
            const isEditingThisAttr =
              editingAttr && editingAttr.nodeId === node.id && editingAttr.name === attrName && !editingAttr.isNew;

            if (isEditingThisAttr) {
              return (
                <span key={attrName} className="ml-1.5 inline-flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                  <span className="text-[#e29548]">{attrName}</span>
                  <span className="text-[#80868b]">="</span>
                  <input
                    autoFocus
                    value={editingAttr.value}
                    onChange={(e) => setEditingAttr({ ...editingAttr, value: e.target.value })}
                    onBlur={commitAttributeEdit}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        commitAttributeEdit();
                      } else if (e.key === 'Escape') {
                        e.preventDefault();
                        setEditingAttr(null);
                      }
                    }}
                    className="bg-[#161b22] text-[#9cdcfe] px-1 py-0 rounded border border-[#8ab4f8] outline-none font-mono text-[11px] min-w-[90px]"
                  />
                  <span className="text-[#80868b]">"</span>
                </span>
              );
            }

            let displayVal = attrVal;
            if (!wordWrapDom && attrName === 'class' && displayVal.length > 52) {
              displayVal = displayVal.slice(0, 49) + '…';
            }
            return (
              <span
                key={attrName}
                onDoubleClick={(e) => {
                  e.stopPropagation();
                  setEditingAttr({ nodeId: node.id, name: attrName, value: attrVal });
                }}
                title={`Duplo-clique para editar ${attrName}="${attrVal}"`}
                className="ml-1.5 whitespace-nowrap hover:underline decoration-dotted"
              >
                <span className="text-[#e29548]">{attrName}</span>
                <span className="text-[#80868b]">=</span>
                <span className="text-[#9cdcfe]">"{displayVal}"</span>
              </span>
            );
          })}

          {/* Novo atributo sendo adicionado via menu de contexto "Add attribute" */}
          {editingAttr && editingAttr.nodeId === node.id && editingAttr.isNew && (
            <span className="ml-1.5 inline-flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
              <input
                autoFocus
                placeholder="attr"
                value={editingAttr.name}
                onChange={(e) => setEditingAttr({ ...editingAttr, name: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') setEditingAttr(null);
                }}
                className="w-16 bg-[#161b22] text-[#e29548] px-1 py-0 rounded border border-[#8ab4f8] outline-none font-mono text-[11px]"
              />
              <span className="text-[#80868b]">="</span>
              <input
                placeholder="valor"
                value={editingAttr.value}
                onChange={(e) => setEditingAttr({ ...editingAttr, value: e.target.value })}
                onBlur={commitAttributeEdit}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    commitAttributeEdit();
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    setEditingAttr(null);
                  }
                }}
                className="w-24 bg-[#161b22] text-[#9cdcfe] px-1 py-0 rounded border border-[#8ab4f8] outline-none font-mono text-[11px]"
              />
              <span className="text-[#80868b]">"</span>
            </span>
          )}

          <span className="text-[#80868b]">&gt;</span>

          {isCustomElement && (
            <span className="ml-1.5 px-1 py-[0.5px] rounded bg-[#333a44] text-[#9aa0a6] text-[9px] font-sans border border-[#444c56]">
              custom-element
            </span>
          )}

          {/* Texto direto do elemento (editável com duplo clique!) */}
          {(!isExpanded || !hasChildren) && node.textSnippet && (
            editingTextNodeId === node.id ? (
              <input
                autoFocus
                value={editingTextValue}
                onClick={(e) => e.stopPropagation()}
                onChange={(e) => setEditingTextValue(e.target.value)}
                onBlur={() => commitTextEdit(node.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    commitTextEdit(node.id);
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    setEditingTextNodeId(null);
                  }
                }}
                className="mx-1 bg-[#161b22] text-white px-1.5 py-0 rounded border border-[#8ab4f8] outline-none font-mono text-[11px]"
              />
            ) : (
              <span
                onDoubleClick={(e) => {
                  e.stopPropagation();
                  setEditingTextNodeId(node.id);
                  setEditingTextValue(node.textSnippet);
                }}
                title="Duplo-clique para editar texto"
                className="text-[#e8eaed] mx-1 truncate max-w-[220px] hover:bg-white/10 px-0.5 rounded"
              >
                {node.textSnippet}
              </span>
            )
          )}

          {!isExpanded && hasChildren && (
            <span className="text-[#80868b] mx-0.5">…</span>
          )}

          {(!isExpanded || !hasChildren) && (
            <>
              <span className="text-[#80868b]">&lt;/</span>
              <span className="text-[#5db0d7] font-semibold">{node.tag}</span>
              <span className="text-[#80868b]">&gt;</span>
            </>
          )}

          {isSelected && (
            <span className="ml-2 text-slate-400 text-[10px] font-sans font-normal opacity-90">
              == $0
            </span>
          )}
        </div>

        {isExpanded && hasChildren && (
          <div>
            {node.textSnippet && (
              <div
                onDoubleClick={(e) => {
                  e.stopPropagation();
                  setEditingTextNodeId(node.id);
                  setEditingTextValue(node.textSnippet);
                }}
                className="text-[#e8eaed] py-0.5 select-text hover:bg-[#282f3a] cursor-text"
                style={{ paddingLeft: `${(depth + 1) * 14 + 16}px` }}
                title="Duplo-clique para editar texto"
              >
                {editingTextNodeId === node.id ? (
                  <input
                    autoFocus
                    value={editingTextValue}
                    onChange={(e) => setEditingTextValue(e.target.value)}
                    onBlur={() => commitTextEdit(node.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        commitTextEdit(node.id);
                      } else if (e.key === 'Escape') {
                        e.preventDefault();
                        setEditingTextNodeId(null);
                      }
                    }}
                    className="bg-[#161b22] text-white px-1.5 py-0 rounded border border-[#8ab4f8] outline-none font-mono text-[11px]"
                  />
                ) : (
                  `"${node.textSnippet}"`
                )}
              </div>
            )}

            {node.childIds.map((childId) => {
              const childNode = nodeMap.get(childId);
              return childNode ? renderElementNode(childNode, depth + 1) : null;
            })}

            <div
              onClick={() => handleNodeClick(node)}
              onMouseEnter={() => handleNodeHover(node.id)}
              onMouseLeave={() => handleNodeHover(null)}
              className="py-[1px] px-1 hover:bg-[#282f3a] cursor-pointer"
              style={{ paddingLeft: `${depth * 14 + 20}px` }}
            >
              <span className="text-[#80868b]">&lt;/</span>
              <span className="text-[#5db0d7] font-semibold">{node.tag}</span>
              <span className="text-[#80868b]">&gt;</span>
            </div>
          </div>
        )}
      </div>
    );
  };

  const handleConsoleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!consoleInput.trim()) return;
    const cmd = consoleInput.trim();
    setConsoleHistory((prev) => [...prev, cmd]);
    setHistoryCursor(-1);

    if (cmd === 'clear()' || cmd === 'console.clear()') {
      setConsoleItems([]);
      setConsoleInput('');
      return;
    }

    setConsoleItems((prev) => [
      ...prev,
      { level: 'command', text: `> ${cmd}`, timestamp: new Date().toLocaleTimeString('pt-BR', { hour12: false }) },
    ]);
    try {
      message({ type: 'MOCKBIRD_DEVTOOLS_EVAL', code: cmd });
    } catch (err: any) {
      setConsoleItems((prev) => [...prev, { level: 'error', text: String(err) }]);
    }
    setConsoleInput('');
  };

  const handleConsoleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowUp') {
      if (consoleHistory.length === 0) return;
      e.preventDefault();
      const nextIdx = historyCursor < 0 ? consoleHistory.length - 1 : Math.max(0, historyCursor - 1);
      setHistoryCursor(nextIdx);
      setConsoleInput(consoleHistory[nextIdx]);
    } else if (e.key === 'ArrowDown') {
      if (historyCursor < 0) return;
      e.preventDefault();
      const nextIdx = historyCursor + 1;
      if (nextIdx >= consoleHistory.length) {
        setHistoryCursor(-1);
        setConsoleInput('');
      } else {
        setHistoryCursor(nextIdx);
        setConsoleInput(consoleHistory[nextIdx]);
      }
    } else if (e.ctrlKey && (e.key === 'l' || e.key === 'L')) {
      e.preventDefault();
      setConsoleItems([]);
    }
  };

  // Renderizador do Diagrama Visual de Box Model do Chrome DevTools
  const renderBoxModelDiagram = () => {
    if (!boxModel) return null;
    const { margin, border, padding, width, height } = boxModel;
    const fmt = (n: number) => (n === 0 ? '-' : String(n));
    return (
      <div className="my-2 flex flex-col items-center justify-center font-mono text-[10px] select-none">
        {/* Margin (Laranja Chrome) */}
        <div className="bg-[#f6b26b]/25 border border-dashed border-[#f6b26b]/70 text-[#f6b26b] px-4 py-2 rounded relative flex flex-col items-center min-w-[230px]">
          <span className="absolute left-1.5 top-0.5 text-[9px] uppercase tracking-wider opacity-85">margin</span>
          <span>{fmt(margin.top)}</span>
          <div className="flex items-center gap-2 my-1 w-full justify-between">
            <span className="w-6 text-center">{fmt(margin.left)}</span>
            {/* Border (Amarelo Chrome) */}
            <div className="bg-[#ffd966]/20 border border-[#ffd966]/70 text-[#ffd966] px-3.5 py-1.5 rounded relative flex flex-col items-center flex-1">
              <span className="absolute left-1.5 top-0.5 text-[9px] uppercase tracking-wider opacity-85">border</span>
              <span>{fmt(border.top)}</span>
              <div className="flex items-center gap-2 my-1 w-full justify-between">
                <span className="w-5 text-center">{fmt(border.left)}</span>
                {/* Padding (Verde Chrome) */}
                <div className="bg-[#93c47d]/25 border border-dashed border-[#93c47d]/80 text-[#93c47d] px-3 py-1.5 rounded relative flex flex-col items-center flex-1">
                  <span className="absolute left-1 top-0 text-[8px] uppercase tracking-wider opacity-85">padding</span>
                  <span>{fmt(padding.top)}</span>
                  <div className="flex items-center gap-1.5 my-1 w-full justify-between">
                    <span className="w-4 text-center">{fmt(padding.left)}</span>
                    {/* Content (Azul Chrome) */}
                    <div className="bg-[#6fa8dc]/35 border border-[#6fa8dc] text-white px-2.5 py-1.5 rounded text-center font-semibold whitespace-nowrap min-w-[76px]">
                      {width} × {height}
                    </div>
                    <span className="w-4 text-center">{fmt(padding.right)}</span>
                  </div>
                  <span>{fmt(padding.bottom)}</span>
                </div>
                <span className="w-5 text-center">{fmt(border.right)}</span>
              </div>
              <span>{fmt(border.bottom)}</span>
            </div>
            <span className="w-6 text-center">{fmt(margin.right)}</span>
          </div>
          <span>{fmt(margin.bottom)}</span>
        </div>
      </div>
    );
  };

  const allStyleEntries = useMemo(() => {
    const combined: Array<{ prop: string; val: string; disabled: boolean }> = [];
    Object.entries(inlineStyles).forEach(([prop, val]) => {
      if (!stylesFilter || prop.toLowerCase().includes(stylesFilter.toLowerCase()) || val.toLowerCase().includes(stylesFilter.toLowerCase())) {
        combined.push({ prop, val, disabled: false });
      }
    });
    Object.entries(disabledProps).forEach(([prop, val]) => {
      if (!(prop in inlineStyles)) {
        if (!stylesFilter || prop.toLowerCase().includes(stylesFilter.toLowerCase()) || val.toLowerCase().includes(stylesFilter.toLowerCase())) {
          combined.push({ prop, val, disabled: true });
        }
      }
    });
    return combined;
  }, [inlineStyles, disabledProps, stylesFilter]);

  return (
    <section
      data-testid="devtools-dock"
      style={{
        width: dockPosition === 'right' ? `${dockWidth}px` : '100%',
        height: dockPosition === 'bottom' ? `${dockHeight}px` : '100%',
      }}
      className={`shrink-0 bg-[#202124] text-[#abb2bf] flex flex-col font-sans select-none z-30 shadow-2xl relative ${
        dockPosition === 'right'
          ? 'border-l border-[#3c4043]'
          : 'border-t border-[#3c4043]'
      }`}
    >
      {/* Resizer da Borda da Janela DevTools (Arrastar para redimensionar a largura ou altura) */}
      <div
        onMouseDown={handleDockResizeStart}
        className={`absolute z-40 bg-transparent hover:bg-[#8ab4f8]/50 transition-colors ${
          dockPosition === 'right'
            ? 'top-0 bottom-0 -left-1.5 w-3 cursor-col-resize'
            : '-top-1.5 left-0 right-0 h-3 cursor-row-resize'
        }`}
        title="Arrastar para redimensionar o DevTools"
      />

      {/* Barra de Ferramentas Superior do Chrome DevTools */}
      <nav className="h-8 bg-[#1f1f1f] flex items-center px-1.5 border-b border-[#2d333b] text-xs shrink-0 gap-0.5">
        <button
          type="button"
          data-testid="devtools-inspect-btn"
          onClick={() => {
            const next = !inspectActive;
            setInspectActive(next);
            message({ type: 'MOCKBIRD_DEVTOOLS_INSPECT_MODE', active: next });
          }}
          className={`p-1 rounded transition ${
            inspectActive
              ? 'text-[#8ab4f8] bg-[#333a44] border border-[#8ab4f8]/50'
              : 'text-slate-400 hover:text-white hover:bg-[#333a44]'
          }`}
          title={inspectActive ? 'Modo de inspeção ativo (clique em um elemento na página)' : 'Selecionar um elemento na página para inspecioná-lo (Ctrl+Shift+C)'}
        >
          <MousePointer2 size={13} />
        </button>

        <button
          type="button"
          data-testid="devtools-device-btn"
          onClick={() => onToggleDeviceToolbar?.()}
          className={`p-1 rounded transition ${
            deviceToolbarActive
              ? 'text-[#8ab4f8] bg-[#333a44]'
              : 'hover:bg-[#333a44] text-slate-400 hover:text-white'
          }`}
          title="Alternar modo de dispositivo responsivo / mobile (Ctrl+Shift+M)"
        >
          <Smartphone size={13} />
        </button>

        <div className="w-px h-4 bg-[#3c4043] mx-1" />

        {(
          [
            { id: 'elements', label: 'Elements', testId: 'devtools-tab-elements' },
            { id: 'console', label: 'Console', testId: 'devtools-tab-console' },
            { id: 'network', label: 'Network', testId: 'devtools-tab-network' },
            { id: 'sources', label: 'Sources', testId: 'devtools-tab-sources' },
          ] as const
        ).map(({ id, label, testId }) => {
          const isActive = tab === id;
          return (
            <button
              key={id}
              data-testid={testId}
              onClick={() => setTab(id)}
              className={`px-2.5 py-1 text-[11px] font-medium transition relative ${
                isActive
                  ? 'text-white font-semibold'
                  : 'text-[#9aa0a6] hover:text-slate-200 hover:bg-white/5'
              }`}
            >
              {label}
              {isActive && (
                <div className="absolute bottom-0 left-0 right-0 h-[2px] bg-[#8ab4f8]" />
              )}
            </button>
          );
        })}

        {/* Lado Direito da Barra DevTools */}
        <div className="ml-auto flex items-center gap-1">
          {errorCount > 0 && (
            <div
              className="flex items-center gap-1 text-[10px] text-rose-400 bg-rose-950/40 px-1.5 py-0.5 rounded cursor-pointer"
              onClick={() => setTab('console')}
              title={`${errorCount} erros no Console`}
            >
              <AlertCircle size={11} />
              <span>{errorCount}</span>
            </div>
          )}

          {warnCount > 0 && (
            <div
              className="flex items-center gap-1 text-[10px] text-amber-400 bg-amber-950/40 px-1.5 py-0.5 rounded cursor-pointer"
              onClick={() => setTab('console')}
              title={`${warnCount} avisos no Console`}
            >
              <AlertTriangle size={11} />
              <span>{warnCount}</span>
            </div>
          )}

          {/* Botão de Busca na Árvore DOM */}
          {tab === 'elements' && (
            <button
              type="button"
              onClick={() => setShowDomSearch((v) => !v)}
              className={`p-1 rounded transition ${
                showDomSearch ? 'bg-[#333a44] text-[#8ab4f8]' : 'text-slate-400 hover:text-white hover:bg-[#333a44]'
              }`}
              title="Buscar elemento por tag, texto, #id ou .classe (Ctrl+F)"
            >
              <Search size={13} />
            </button>
          )}

          {/* Botão de Configurações do DevTools */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setShowSettingsModal((v) => !v)}
              className={`p-1 rounded transition ${
                showSettingsModal ? 'bg-[#333a44] text-[#8ab4f8]' : 'text-slate-400 hover:text-white hover:bg-[#333a44]'
              }`}
              title="Preferências do DevTools"
            >
              <Settings size={13} />
            </button>

            {showSettingsModal && (
              <div className="absolute right-0 top-full mt-1 w-60 rounded-lg bg-[#292a2d] border border-[#3c4043] p-2.5 shadow-2xl z-50 text-xs space-y-2">
                <div className="flex items-center justify-between border-b border-[#3c4043] pb-1.5">
                  <span className="text-[10px] uppercase font-semibold text-slate-300">
                    Preferências do DevTools
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowSettingsModal(false)}
                    className="text-slate-400 hover:text-white"
                  >
                    <X size={12} />
                  </button>
                </div>

                <label className="flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={showBoxModelInStyles}
                    onChange={(e) => setShowBoxModelInStyles(e.target.checked)}
                    className="accent-[#8ab4f8]"
                  />
                  <span>Mostrar diagrama Box Model em Styles</span>
                </label>

                <label className="flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={wordWrapDom}
                    onChange={(e) => setWordWrapDom(e.target.checked)}
                    className="accent-[#8ab4f8]"
                  />
                  <span>Quebrar linhas longas na árvore DOM</span>
                </label>

                <label className="flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={showTimestamps}
                    onChange={(e) => setShowTimestamps(e.target.checked)}
                    className="accent-[#8ab4f8]"
                  />
                  <span>Exibir horário nos logs do Console</span>
                </label>

                <label className="flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={preserveLog}
                    onChange={(e) => setPreserveLog(e.target.checked)}
                    className="accent-[#8ab4f8]"
                  />
                  <span>Preservar logs ao trocar de tela</span>
                </label>
              </div>
            )}
          </div>

          <div className="relative">
            <button
              type="button"
              onClick={() => setShowDockMenu((v) => !v)}
              className={`p-1 rounded transition ${
                showDockMenu ? 'bg-[#333a44] text-white' : 'text-slate-400 hover:text-white hover:bg-[#333a44]'
              }`}
              title="Posição do DevTools"
            >
              <MoreVertical size={13} />
            </button>

            {showDockMenu && (
              <div className="absolute right-0 top-full mt-1 w-48 rounded-lg bg-[#292a2d] border border-[#3c4043] p-1.5 shadow-2xl z-50 text-xs space-y-1">
                <span className="text-[10px] uppercase font-semibold text-slate-400 px-2 py-1 block">
                  Dock side
                </span>
                <button
                  type="button"
                  onClick={() => {
                    onDockChange?.('right');
                    setShowDockMenu(false);
                  }}
                  className={`w-full flex items-center gap-2 px-2 py-1.5 rounded text-left transition ${
                    dockPosition === 'right' ? 'bg-[#8ab4f8]/20 text-[#8ab4f8]' : 'text-slate-300 hover:bg-white/5'
                  }`}
                >
                  <PanelRight size={13} />
                  <span>Fixar na lateral direita</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    onDockChange?.('bottom');
                    setShowDockMenu(false);
                  }}
                  className={`w-full flex items-center gap-2 px-2 py-1.5 rounded text-left transition ${
                    dockPosition === 'bottom' ? 'bg-[#8ab4f8]/20 text-[#8ab4f8]' : 'text-slate-300 hover:bg-white/5'
                  }`}
                >
                  <PanelBottom size={13} />
                  <span>Fixar na parte inferior</span>
                </button>
              </div>
            )}
          </div>

          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="p-1 rounded text-slate-400 hover:text-white hover:bg-[#333a44] transition"
              title="Fechar DevTools (F12)"
            >
              <X size={13} />
            </button>
          )}
        </div>
      </nav>

      {/* Conteúdo da Aba */}
      <div ref={containerRef} className="flex-1 overflow-hidden flex flex-col min-h-0 bg-[#202124] relative">
        {/* 1. ELEMENTS PANEL (ÁRVORE DOM EM CIMA, BREADCRUMBS, STYLES EMBAIXO COM RESIZER) */}
        {tab === 'elements' && (
          <div className="flex-1 flex flex-col h-full overflow-hidden">
            {/* Barra de Busca na Árvore DOM (Ctrl+F) */}
            {showDomSearch && (
              <div className="h-7 bg-[#161b22] border-b border-[#2d333b] px-2 flex items-center gap-1.5 text-xs shrink-0">
                <Search size={12} className="text-slate-400 shrink-0" />
                <input
                  autoFocus
                  value={domSearch}
                  onChange={(e) => setDomSearch(e.target.value)}
                  placeholder="Buscar por string, seletor, #id ou .classe…"
                  className="flex-1 bg-transparent text-slate-200 outline-none text-[11px] font-mono"
                />
                {domSearch && (
                  <button
                    type="button"
                    onClick={() => setDomSearch('')}
                    className="text-slate-400 hover:text-white text-[10px]"
                  >
                    Limpar
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setShowDomSearch(false);
                    setDomSearch('');
                  }}
                  className="text-slate-400 hover:text-white"
                >
                  <X size={12} />
                </button>
              </div>
            )}

            {/* PARTE SUPERIOR: Árvore DOM */}
            <div
              ref={treeContainerRef}
              tabIndex={0}
              onKeyDown={handleTreeKeyDown}
              style={{ height: `${splitPercent}%` }}
              className="overflow-auto p-2 min-h-[80px] outline-none"
            >
              <div className="text-[10px] text-slate-500 font-mono mb-1 flex items-center justify-between">
                <span>&lt;!DOCTYPE html&gt;</span>
                <span className="text-[9px] font-sans text-slate-500">
                  Duplo-clique: editar atributo/texto · Botão direito: opções
                </span>
              </div>
              {rootNodes.map((node) => renderElementNode(node, 0))}
            </div>

            {/* BARRA DE BREADCRUMBS DO DOM (Como no rodapé da árvore Elements do Chrome) */}
            {domBreadcrumbs.length > 0 && (
              <div className="h-6 bg-[#1a1b1e] border-t border-[#2d333b] px-2 flex items-center gap-0.5 overflow-x-auto text-[11px] font-mono shrink-0">
                {domBreadcrumbs.map((crumb, idx) => {
                  const isLast = idx === domBreadcrumbs.length - 1;
                  const idSuffix = crumb.attributes.id ? `#${crumb.attributes.id}` : '';
                  const clsSuffix = crumb.attributes.class
                    ? '.' + crumb.attributes.class.split(/\s+/).filter(Boolean).slice(0, 2).join('.')
                    : '';
                  return (
                    <React.Fragment key={crumb.id}>
                      {idx > 0 && <span className="text-slate-600 mx-0.5">›</span>}
                      <button
                        type="button"
                        onClick={() => pick(crumb.id)}
                        onMouseEnter={() => handleNodeHover(crumb.id)}
                        onMouseLeave={() => handleNodeHover(null)}
                        className={`px-1.5 py-0.5 rounded-sm whitespace-nowrap transition ${
                          isLast
                            ? 'bg-[#0e3a64] text-white font-semibold'
                            : 'text-[#9aa0a6] hover:text-white hover:bg-[#282f3a]'
                        }`}
                      >
                        {crumb.tag}
                        <span className="text-[#e29548]">{idSuffix}</span>
                        <span className="text-[#8ab4f8]">{clsSuffix}</span>
                      </button>
                    </React.Fragment>
                  );
                })}
              </div>
            )}

            {/* SPLITTER HORIZONTAL REDIMENSIONÁVEL (Arrastar para cima/baixo como no Chrome) */}
            <div
              onMouseDown={handleSplitResizeStart}
              className="h-1 bg-[#2d333b] hover:bg-[#8ab4f8] transition-colors cursor-row-resize shrink-0 relative group"
              title="Arrastar para redimensionar o painel Styles"
            >
              <div className="absolute inset-x-0 -top-1 -bottom-1" />
            </div>

            {/* PARTE INFERIOR: PAINEL STYLES & COMPUTED (100% como no Chrome DevTools!) */}
            <div
              style={{ height: `${100 - splitPercent}%` }}
              className="bg-[#1e1f22] flex flex-col min-h-[90px] border-t border-[#2d333b] overflow-hidden"
            >
              {/* Abas do Painel Inferior: Styles | Computed + Ações rápidas (.cls, +rule) */}
              <div className="h-7 bg-[#202124] border-b border-[#2d333b] px-2 flex items-center justify-between text-xs shrink-0 gap-2">
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    data-testid="devtools-tab-styles"
                    onClick={() => setElementsSubTab('styles')}
                    className={`px-2.5 py-0.5 rounded text-[11px] font-medium transition ${
                      elementsSubTab === 'styles'
                        ? 'bg-[#333a44] text-[#8ab4f8]'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    Styles
                  </button>
                  <button
                    type="button"
                    onClick={() => setElementsSubTab('computed')}
                    className={`px-2.5 py-0.5 rounded text-[11px] font-medium transition ${
                      elementsSubTab === 'computed'
                        ? 'bg-[#333a44] text-[#8ab4f8]'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    Computed
                  </button>
                </div>

                <div className="flex items-center gap-1.5 ml-auto">
                  {elementsSubTab === 'styles' && (
                    <>
                      <div className="flex items-center gap-1 bg-[#161b22] px-1.5 py-0.5 rounded border border-[#30363d]">
                        <Search size={10} className="text-slate-500" />
                        <input
                          value={stylesFilter}
                          onChange={(e) => setStylesFilter(e.target.value)}
                          placeholder="Filter"
                          className="bg-transparent text-slate-200 outline-none w-20 text-[10px] font-mono"
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() => setShowClassToggles((v) => !v)}
                        className={`px-1.5 py-0.5 rounded font-mono text-[10px] border transition ${
                          showClassToggles
                            ? 'bg-[#8ab4f8]/20 text-[#8ab4f8] border-[#8ab4f8]/40'
                            : 'bg-[#161b22] text-slate-300 border-[#30363d] hover:text-white'
                        }`}
                        title="Alternar classes do elemento (.cls)"
                      >
                        .cls
                      </button>
                    </>
                  )}
                  <span className="text-[10px] font-mono text-[#8ab4f8] truncate max-w-[110px]">
                    {selected ? `<${nodeMap.get(selected)?.tag}>` : 'nenhum'}
                  </span>
                </div>
              </div>

              {/* Painel expansível .cls estilo Chrome DevTools */}
              {elementsSubTab === 'styles' && showClassToggles && selected && (
                <div className="bg-[#161b22] border-b border-[#2d333b] p-2 space-y-1.5 text-[11px] font-mono">
                  <form onSubmit={handleAddSingleClass} className="flex items-center gap-1">
                    <input
                      value={newClassToken}
                      onChange={(e) => setNewClassToken(e.target.value)}
                      placeholder="Add new class (ex: flex items-center bg-sky-600)"
                      className="flex-1 bg-[#0d1117] text-slate-200 px-2 py-1 rounded border border-[#30363d] focus:border-[#8ab4f8] outline-none text-[11px]"
                    />
                    <button
                      type="submit"
                      className="px-2 py-1 rounded bg-[#333a44] text-[#8ab4f8] hover:bg-[#444c56] text-[10px] font-sans font-semibold"
                    >
                      Add
                    </button>
                  </form>
                  {elementClasses ? (
                    <div className="flex flex-wrap gap-2 pt-0.5">
                      {elementClasses
                        .split(/\s+/)
                        .filter(Boolean)
                        .map((cls) => (
                          <label key={cls} className="inline-flex items-center gap-1 text-[#9cdcfe] cursor-pointer hover:text-white">
                            <input
                              type="checkbox"
                              checked={true}
                              onChange={() => toggleSingleClass(cls)}
                              className="accent-[#8ab4f8]"
                            />
                            <span>{cls}</span>
                          </label>
                        ))}
                    </div>
                  ) : (
                    <div className="text-slate-500 text-[10px] font-sans italic">Nenhuma classe aplicada neste elemento.</div>
                  )}
                </div>
              )}

              {/* Conteúdo: Sub-aba STYLES (Editável em tempo real + Regras CSS + Box Model!) */}
              {elementsSubTab === 'styles' && (
                <div className="flex-1 overflow-auto p-3 font-mono text-[11px] space-y-3">
                  {selected ? (
                    <>
                      {/* 1. element.style { ... } (Editável com checkboxes!) */}
                      <div className="bg-[#202124] p-2.5 rounded-lg border border-[#2d333b] shadow-sm">
                        <div className="flex items-center justify-between text-[#8ab4f8] font-semibold mb-1.5">
                          <span>element.style &#123;</span>
                          <span className="text-[9px] font-sans text-slate-500 font-normal">
                            clique para editar · checkbox ativa/desativa
                          </span>
                        </div>

                        {/* Lista de Declarações Inline Existentes */}
                        <div className="pl-2 space-y-1 text-slate-300">
                          {allStyleEntries.map(({ prop, val, disabled }) => (
                            <div key={prop} className={`flex items-center gap-1.5 group ${disabled ? 'opacity-50 line-through' : ''}`}>
                              <input
                                type="checkbox"
                                checked={!disabled}
                                onChange={() => toggleStyleCheckbox(prop, val)}
                                className="accent-[#8ab4f8] cursor-pointer"
                                title={disabled ? 'Reativar propriedade' : 'Desativar propriedade temporariamente'}
                              />
                              <span className="text-[#9cdcfe] shrink-0">{prop}</span>
                              <span className="text-slate-500">:</span>
                              {isColorValue(val) && (
                                <span
                                  className="w-2.5 h-2.5 rounded-xs border border-white/30 shrink-0 inline-block"
                                  style={{ backgroundColor: val }}
                                />
                              )}
                              <input
                                type="text"
                                value={val}
                                disabled={disabled}
                                onChange={(e) => updateStyleProperty(prop, e.target.value)}
                                className="bg-transparent text-[#ce9178] px-1 py-0.5 rounded hover:bg-[#282f3a] focus:bg-[#161b22] focus:border-[#8ab4f8] border border-transparent outline-none flex-1 font-mono text-[11px]"
                                title="Editar valor do estilo"
                              />
                              <span className="text-slate-500">;</span>
                              <button
                                type="button"
                                onClick={() => {
                                  if (disabled) {
                                    setDisabledProps((prev) => {
                                      const n = { ...prev };
                                      delete n[prop];
                                      return n;
                                    });
                                  } else {
                                    updateStyleProperty(prop, '');
                                  }
                                }}
                                className="opacity-0 group-hover:opacity-100 p-0.5 text-slate-500 hover:text-rose-400 transition ml-auto"
                                title="Remover propriedade"
                              >
                                <Trash2 size={11} />
                              </button>
                            </div>
                          ))}

                          {/* Formulário Inline para Adicionar Nova Propriedade */}
                          <form onSubmit={handleAddStyle} className="flex items-center gap-1 pt-1.5 border-t border-[#2d333b]/60">
                            <input
                              placeholder="+ propriedade (ex: color)"
                              value={newPropName}
                              onChange={(e) => setNewPropName(e.target.value)}
                              className="w-32 bg-[#161b22] text-[#9cdcfe] px-1.5 py-0.5 rounded border border-[#30363d] focus:border-[#8ab4f8] outline-none text-[11px]"
                            />
                            <span className="text-slate-500">:</span>
                            <input
                              placeholder="valor (ex: #38bdf8)"
                              value={newPropVal}
                              onChange={(e) => setNewPropVal(e.target.value)}
                              className="flex-1 bg-[#161b22] text-[#ce9178] px-1.5 py-0.5 rounded border border-[#30363d] focus:border-[#8ab4f8] outline-none text-[11px]"
                            />
                            <button
                              type="submit"
                              disabled={!newPropName.trim()}
                              className="p-1 rounded bg-[#333a44] text-[#8ab4f8] hover:bg-[#444c56] disabled:opacity-40 transition"
                              title="Adicionar regra de estilo"
                            >
                              <Plus size={12} />
                            </button>
                          </form>
                        </div>

                        <div className="text-[#8ab4f8] font-semibold mt-1.5">&#125;</div>
                      </div>

                      {/* 2. Classes CSS do Elemento (Editáveis!) */}
                      <div className="bg-[#202124] p-2.5 rounded-lg border border-[#2d333b]">
                        <div className="flex items-center justify-between text-[#e29548] font-semibold mb-1">
                          <span>.classes &#123;</span>
                          {!editingClass ? (
                            <button
                              type="button"
                              onClick={() => setEditingClass(true)}
                              className="text-[10px] font-sans text-[#8ab4f8] hover:underline"
                            >
                              Editar classes
                            </button>
                          ) : null}
                        </div>

                        {editingClass ? (
                          <form onSubmit={handleUpdateClasses} className="space-y-1.5 py-1">
                            <input
                              autoFocus
                              value={classInputValue}
                              onChange={(e) => setClassInputValue(e.target.value)}
                              placeholder="ex: flex items-center px-4 py-2 bg-slate-900"
                              className="w-full bg-[#161b22] text-[#9cdcfe] px-2 py-1 rounded border border-[#8ab4f8] outline-none font-mono text-[11px]"
                            />
                            <div className="flex items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setClassInputValue(elementClasses);
                                  setEditingClass(false);
                                }}
                                className="px-2 py-0.5 rounded text-[10px] text-slate-400 hover:text-white"
                              >
                                Cancelar
                              </button>
                              <button
                                type="submit"
                                className="px-2 py-0.5 rounded text-[10px] bg-[#8ab4f8] text-black font-semibold"
                              >
                                Aplicar
                              </button>
                            </div>
                          </form>
                        ) : (
                          <div
                            onClick={() => setEditingClass(true)}
                            className="pl-3 text-slate-300 text-[11px] cursor-pointer hover:bg-[#282f3a] py-1 rounded"
                            title="Clique para editar classes"
                          >
                            {elementClasses ? (
                              <span className="text-[#9cdcfe] break-all">{elementClasses}</span>
                            ) : (
                              <span className="text-slate-500 italic">nenhuma classe CSS</span>
                            )}
                          </div>
                        )}

                        <div className="text-[#e29548] font-semibold mt-1">&#125;</div>
                      </div>

                      {/* 3. Regras CSS Aplicadas pelas Folhas de Estilo (Matched CSS Rules) */}
                      {matchedRules.length > 0 && (
                        <div className="space-y-2">
                          <div className="text-[10px] uppercase font-sans font-semibold text-slate-500 tracking-wider px-1">
                            Matched CSS Rules ({matchedRules.length})
                          </div>
                          {matchedRules.map((rule, rIdx) => {
                            const entries = Object.entries(rule.declarations).filter(
                              ([k, v]) =>
                                !stylesFilter ||
                                k.toLowerCase().includes(stylesFilter.toLowerCase()) ||
                                v.toLowerCase().includes(stylesFilter.toLowerCase())
                            );
                            if (entries.length === 0) return null;
                            return (
                              <div key={rIdx} className="bg-[#202124] p-2.5 rounded-lg border border-[#2d333b]">
                                <div className="flex items-center justify-between gap-2 mb-1">
                                  <span className="text-[#e29548] font-semibold break-all">{rule.selector} &#123;</span>
                                  <span className="text-[10px] text-slate-500 underline shrink-0">{rule.source}</span>
                                </div>
                                <div className="pl-3 space-y-0.5">
                                  {entries.map(([prop, val]) => {
                                    const overridden = prop in inlineStyles;
                                    return (
                                      <div
                                        key={prop}
                                        onClick={() => updateStyleProperty(prop, val)}
                                        className={`flex items-center gap-1 py-0.5 px-1 rounded hover:bg-[#282f3a] cursor-pointer group ${
                                          overridden ? 'line-through opacity-50' : ''
                                        }`}
                                        title="Clique para copiar e sobrescrever em element.style"
                                      >
                                        <span className="text-[#9cdcfe] shrink-0">{prop}</span>
                                        <span className="text-slate-500">:</span>
                                        {isColorValue(val) && (
                                          <span
                                            className="w-2.5 h-2.5 rounded-xs border border-white/30 shrink-0 inline-block ml-0.5"
                                            style={{ backgroundColor: val }}
                                          />
                                        )}
                                        <span className="text-[#ce9178] break-all">{val}</span>
                                        <span className="text-slate-500">;</span>
                                      </div>
                                    );
                                  })}
                                </div>
                                <div className="text-[#e29548] font-semibold mt-1">&#125;</div>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {/* 4. Diagrama Visual de Box Model na aba Styles */}
                      {showBoxModelInStyles && boxModel && (
                        <div className="bg-[#202124] p-2.5 rounded-lg border border-[#2d333b]">
                          <div className="flex items-center justify-between text-[10px] font-sans text-slate-400 mb-1">
                            <span className="font-semibold text-[#8ab4f8]">Box Model</span>
                            <span className="font-mono text-[10px] text-slate-500">
                              display: {boxModel.display} · position: {boxModel.position}
                            </span>
                          </div>
                          {renderBoxModelDiagram()}
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="text-slate-500 text-center py-6 text-[11px]">
                      Selecione um elemento para inspecionar e editar regras de estilo.
                    </div>
                  )}
                </div>
              )}

              {/* Conteúdo: Sub-aba COMPUTED (Com Diagrama Box Model + Propriedades Computadas) */}
              {elementsSubTab === 'computed' && (
                <div className="flex-1 overflow-auto flex flex-col p-2 space-y-2">
                  {renderBoxModelDiagram()}
                  <div className="flex items-center gap-1.5 bg-[#161b22] px-2 py-1 rounded border border-[#30363d] text-xs shrink-0">
                    <Search size={12} className="text-slate-500" />
                    <input
                      placeholder="Filtrar propriedades computadas..."
                      value={computedFilter}
                      onChange={(e) => setComputedFilter(e.target.value)}
                      className="bg-transparent text-slate-200 outline-none w-full text-[11px]"
                    />
                  </div>
                  <div className="flex-1 overflow-auto bg-[#202124] p-3 rounded-lg border border-[#2d333b] font-mono text-[11px] select-text min-h-[120px]">
                    <div className="text-slate-400 font-sans text-[11px] font-semibold mb-2 flex items-center justify-between border-b border-[#2d333b] pb-1.5">
                      <span className="text-[#8ab4f8]">Valores Computados do Navegador</span>
                      <span className="text-[10px] text-slate-500 font-normal">
                        {Object.keys(computedStyles).length} propriedades
                      </span>
                    </div>
                    <div className="space-y-0.5">
                      {Object.entries(computedStyles)
                        .filter(([k, v]) => !computedFilter || k.toLowerCase().includes(computedFilter.toLowerCase()) || v.toLowerCase().includes(computedFilter.toLowerCase()))
                        .sort(([a], [b]) => a.localeCompare(b))
                        .map(([prop, val]) => (
                          <div
                            key={prop}
                            onClick={() => {
                              updateStyleProperty(prop, val);
                              setElementsSubTab('styles');
                            }}
                            className="flex items-center pl-2 py-[2px] hover:bg-[#282f3a] rounded cursor-pointer group"
                            title="Clique para editar esta propriedade em element.style"
                          >
                            <span className="text-[#9cdcfe] shrink-0 font-medium">{prop}</span>
                            <span className="text-[#80868b] mr-1.5">:</span>
                            {isColorValue(val) && (
                              <span
                                className="w-2.5 h-2.5 rounded-xs border border-white/30 shrink-0 inline-block mr-1"
                                style={{ backgroundColor: val }}
                              />
                            )}
                            <span className="text-[#ce9178] truncate" title={val}>{val}</span>
                            <span className="opacity-0 group-hover:opacity-100 text-[9px] text-[#8ab4f8] ml-auto font-sans">
                              + editar
                            </span>
                          </div>
                        ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* 2. CONSOLE PANEL */}
        {tab === 'console' && (
          <div className="flex-1 flex flex-col overflow-hidden">
            <div className="h-7 bg-[#1f1f1f] border-b border-[#2d333b] px-2 flex items-center justify-between gap-2 text-xs shrink-0">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setConsoleItems([])}
                  className="p-1 rounded text-slate-400 hover:text-white hover:bg-white/10"
                  title="Limpar console (Ctrl+L ou clear())"
                >
                  <Ban size={12} />
                </button>
                <div className="flex items-center gap-1 bg-[#161b22] px-2 py-0.5 rounded text-[11px] text-slate-300 border border-[#30363d]">
                  <Search size={11} className="text-slate-500" />
                  <input
                    placeholder="Filtrar"
                    value={consoleFilter}
                    onChange={(e) => setConsoleFilter(e.target.value)}
                    className="bg-transparent outline-none w-24 text-[11px]"
                  />
                </div>
                <div className="flex items-center gap-0.5 text-[10px]">
                  {(['all', 'error', 'warn', 'info'] as const).map((lvl) => (
                    <button
                      key={lvl}
                      type="button"
                      onClick={() => setConsoleLevelFilter(lvl)}
                      className={`px-1.5 py-0.5 rounded capitalize transition ${
                        consoleLevelFilter === lvl
                          ? 'bg-[#333a44] text-[#8ab4f8] font-semibold'
                          : 'text-slate-400 hover:text-white'
                      }`}
                    >
                      {lvl === 'all' ? 'All' : lvl}
                    </button>
                  ))}
                </div>
              </div>
              <span className="text-[10px] text-slate-500 font-mono">
                {consoleItems.length} msgs
              </span>
            </div>

            <div className="flex-1 overflow-auto p-2 font-mono text-[11px] space-y-1 select-text">
              {consoleItems.length === 0 && (
                <div className="text-slate-500 italic py-4">
                  Console pronto. Use <code className="text-[#8ab4f8]">$0</code> para acessar o elemento selecionado, <code className="text-[#8ab4f8]">$('seletor')</code> ou comandos JS.
                </div>
              )}
              {consoleItems
                .filter((item) => {
                  if (consoleLevelFilter !== 'all' && item.level !== consoleLevelFilter && item.level !== 'command') {
                    return false;
                  }
                  return !consoleFilter || item.text.toLowerCase().includes(consoleFilter.toLowerCase());
                })
                .map((item, index) => {
                  const isErr = item.level === 'error';
                  const isWarn = item.level === 'warn';
                  const isCmd = item.level === 'command';
                  return (
                    <div
                      key={index}
                      className={`flex items-start gap-2 py-1 px-1.5 rounded ${
                        isErr
                          ? 'bg-rose-950/25 text-rose-300 border-l-2 border-rose-500'
                          : isWarn
                          ? 'bg-amber-950/25 text-amber-300 border-l-2 border-amber-500'
                          : isCmd
                          ? 'text-[#8ab4f8] bg-white/[0.02]'
                          : 'text-slate-200 hover:bg-white/5'
                      }`}
                    >
                      {showTimestamps && item.timestamp && (
                        <span className="text-[9px] text-slate-500 shrink-0 mt-0.5">{item.timestamp}</span>
                      )}
                      <span className="text-slate-500 select-none text-[10px] mt-0.5">
                        {isCmd ? '' : '‹'}
                      </span>
                      <span className="flex-1 break-all whitespace-pre-wrap">{item.text}</span>
                    </div>
                  );
                })}
            </div>

            <form
              onSubmit={handleConsoleSubmit}
              className="h-8 bg-[#1f1f1f] border-t border-[#2d333b] px-2 flex items-center gap-1.5 font-mono text-xs shrink-0"
            >
              <span className="text-[#8ab4f8] select-none font-bold">&gt;</span>
              <input
                value={consoleInput}
                onChange={(e) => setConsoleInput(e.target.value)}
                onKeyDown={handleConsoleKeyDown}
                placeholder="Executar JS no contexto da tela ($0, document, fetch)…"
                className="flex-1 bg-transparent text-slate-100 outline-none text-[11px]"
              />
            </form>
          </div>
        )}

        {/* 3. NETWORK PANEL (Com filtro, limpar, throttling e inspeção de Headers/Response) */}
        {tab === 'network' && (
          <div className="flex-1 flex flex-col overflow-hidden">
            <div className="h-7 bg-[#1f1f1f] border-b border-[#2d333b] px-2 flex items-center justify-between gap-2 text-xs shrink-0">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setNetwork([]);
                    setSelectedNetReq(null);
                  }}
                  className="p-1 rounded text-slate-400 hover:text-white hover:bg-white/10"
                  title="Limpar requisições de rede"
                >
                  <Ban size={12} />
                </button>
                <div className="flex items-center gap-1 bg-[#161b22] px-2 py-0.5 rounded text-[11px] text-slate-300 border border-[#30363d]">
                  <Search size={11} className="text-slate-500" />
                  <input
                    placeholder="Filtrar URL"
                    value={networkFilter}
                    onChange={(e) => setNetworkFilter(e.target.value)}
                    className="bg-transparent outline-none w-24 text-[11px]"
                  />
                </div>
              </div>
              <select
                data-testid="network-type"
                value={profile}
                onChange={(event) => throttle(event.target.value)}
                className="bg-[#161b22] border border-[#30363d] px-1.5 py-0.5 rounded text-[11px] text-slate-200"
              >
                <option value="off">No throttling</option>
                <option value="slow3g">Slow 3G</option>
                <option value="4g">4G</option>
              </select>
            </div>

            <div className="flex-1 flex flex-col overflow-hidden">
              <div className={`${selectedNetReq ? 'h-1/2 border-b border-[#2d333b]' : 'flex-1'} overflow-auto font-mono text-[11px]`}>
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-[#2d333b] text-slate-500 text-[10px] bg-[#161b22] sticky top-0">
                      <th className="py-1 px-2">Name</th>
                      <th className="py-1 px-2">Method</th>
                      <th className="py-1 px-2">Status</th>
                      <th className="py-1 px-2">Type</th>
                      <th className="py-1 px-2">Time</th>
                    </tr>
                  </thead>
                  <tbody>
                    {network.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-6 text-center text-slate-500 italic">
                          Nenhuma requisição registrada.
                        </td>
                      </tr>
                    ) : (
                      network
                        .filter((item) => !networkFilter || item.url.toLowerCase().includes(networkFilter.toLowerCase()))
                        .map((item, index) => {
                          const isSel = selectedNetReq === item;
                          return (
                            <tr
                              key={item.id || index}
                              onClick={() => setSelectedNetReq(isSel ? null : item)}
                              className={`border-b border-[#2d333b]/40 cursor-pointer transition ${
                                isSel ? 'bg-[#0e3a64] text-white' : 'hover:bg-[#282f3a]'
                              }`}
                            >
                              <td className="py-1 px-2 truncate max-w-[150px] text-slate-200" title={item.url}>
                                {item.url.split('/').pop() || item.url}
                              </td>
                              <td className="py-1 px-2 font-bold text-[#8ab4f8]">{item.method}</td>
                              <td className="py-1 px-2">
                                <span className={item.ok ? 'text-emerald-400' : 'text-rose-400'}>
                                  {item.status || (item.ok ? 200 : 'ERR')}
                                </span>
                              </td>
                              <td className="py-1 px-2 text-slate-400">{item.reqType || 'fetch'}</td>
                              <td className="py-1 px-2 text-slate-400">{item.duration}ms</td>
                            </tr>
                          );
                        })
                    )}
                  </tbody>
                </table>
              </div>

              {/* Painel de Detalhes da Requisição Selecionada (Headers / Payload / Response) */}
              {selectedNetReq && (
                <div className="h-1/2 bg-[#1a1b1e] flex flex-col overflow-hidden">
                  <div className="h-7 bg-[#202124] border-b border-[#2d333b] px-2 flex items-center justify-between text-[11px] shrink-0">
                    <div className="flex items-center gap-1">
                      {(['headers', 'payload', 'response'] as const).map((sub) => (
                        <button
                          key={sub}
                          type="button"
                          onClick={() => setNetDetailTab(sub)}
                          className={`px-2 py-0.5 rounded capitalize transition ${
                            netDetailTab === sub
                              ? 'bg-[#333a44] text-[#8ab4f8] font-semibold'
                              : 'text-slate-400 hover:text-white'
                          }`}
                        >
                          {sub}
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedNetReq(null)}
                      className="text-slate-400 hover:text-white p-0.5"
                      title="Fechar detalhes"
                    >
                      <X size={12} />
                    </button>
                  </div>

                  <div className="flex-1 overflow-auto p-2.5 font-mono text-[11px] select-text space-y-2">
                    {netDetailTab === 'headers' && (
                      <>
                        <div>
                          <div className="text-[#8ab4f8] font-semibold mb-1">General</div>
                          <div className="pl-2 space-y-0.5 text-slate-300">
                            <div><span className="text-slate-500">Request URL:</span> {selectedNetReq.url}</div>
                            <div><span className="text-slate-500">Request Method:</span> {selectedNetReq.method}</div>
                            <div>
                              <span className="text-slate-500">Status Code:</span>{' '}
                              <span className={selectedNetReq.ok ? 'text-emerald-400' : 'text-rose-400'}>
                                {selectedNetReq.status} {selectedNetReq.statusText || ''}
                              </span>
                            </div>
                            <div><span className="text-slate-500">Duration:</span> {selectedNetReq.duration} ms</div>
                          </div>
                        </div>
                        {selectedNetReq.responseHeaders && Object.keys(selectedNetReq.responseHeaders).length > 0 && (
                          <div>
                            <div className="text-[#8ab4f8] font-semibold mb-1">Response Headers</div>
                            <div className="pl-2 space-y-0.5">
                              {Object.entries(selectedNetReq.responseHeaders).map(([k, v]) => (
                                <div key={k}>
                                  <span className="text-[#9cdcfe]">{k}:</span>{' '}
                                  <span className="text-slate-300">{v}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </>
                    )}

                    {netDetailTab === 'payload' && (
                      <pre className="text-slate-200 whitespace-pre-wrap break-all">
                        {selectedNetReq.requestBody || 'Nenhum payload enviado nesta requisição.'}
                      </pre>
                    )}

                    {netDetailTab === 'response' && (
                      <pre className="text-slate-200 whitespace-pre-wrap break-all">
                        {selectedNetReq.responseBody || selectedNetReq.error || 'Sem corpo de resposta capturado.'}
                      </pre>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* 4. SOURCES PANEL (Visualizador e Editor direto do código HTML da página) */}
        {tab === 'sources' && (
          <div className="flex-1 flex flex-col overflow-hidden">
            <div className="h-7 bg-[#1f1f1f] border-b border-[#2d333b] px-2.5 flex items-center justify-between text-xs shrink-0">
              <div className="flex items-center gap-1.5 text-slate-300 font-mono text-[11px]">
                <FileCode size={12} className="text-[#8ab4f8]" />
                <span>index.html (DOM ao vivo)</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  const bodyNode = nodes.find((n) => n.tag === 'body') || nodes[0];
                  if (bodyNode && sourceHtml.trim()) {
                    message({
                      type: 'MOCKBIRD_DEVTOOLS_EDIT_OUTER_HTML',
                      nodeId: bodyNode.id,
                      html: sourceHtml,
                    });
                  }
                }}
                className="px-2 py-0.5 rounded bg-[#8ab4f8] text-black font-semibold text-[10px] hover:bg-[#a6c8ff] transition flex items-center gap-1"
                title="Aplicar alterações ao DOM (Ctrl+S)"
              >
                <Check size={11} />
                <span>Aplicar ao DOM</span>
              </button>
            </div>
            <textarea
              value={sourceHtml}
              onChange={(e) => setSourceHtml(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')) {
                  e.preventDefault();
                  const bodyNode = nodes.find((n) => n.tag === 'body') || nodes[0];
                  if (bodyNode && sourceHtml.trim()) {
                    message({
                      type: 'MOCKBIRD_DEVTOOLS_EDIT_OUTER_HTML',
                      nodeId: bodyNode.id,
                      html: sourceHtml,
                    });
                  }
                }
              }}
              spellCheck={false}
              className="flex-1 w-full bg-[#161b22] text-[#e8eaed] p-3 font-mono text-[11px] leading-5 outline-none resize-none"
            />
          </div>
        )}
      </div>

      {/* Menu de Contexto da Árvore DOM (Botão direito em qualquer tag de Elements) */}
      {nodeCtxMenu && (
        <div
          style={{
            left: `${Math.min(nodeCtxMenu.x, window.innerWidth - 200)}px`,
            top: `${Math.min(nodeCtxMenu.y, window.innerHeight - 220)}px`,
          }}
          onClick={(e) => e.stopPropagation()}
          className="fixed z-50 w-48 rounded-lg bg-[#292a2d] border border-[#3c4043] p-1 shadow-2xl text-xs text-slate-200 font-sans space-y-0.5"
        >
          <div className="px-2 py-1 text-[10px] font-mono text-[#8ab4f8] border-b border-[#3c4043] truncate">
            &lt;{nodeCtxMenu.node.tag}&gt;
          </div>
          <button
            type="button"
            onClick={() => {
              setEditingAttr({ nodeId: nodeCtxMenu.node.id, name: '', value: '', isNew: true });
              setNodeCtxMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded hover:bg-white/10 text-left"
          >
            <Plus size={12} />
            <span>Add attribute</span>
          </button>
          <button
            type="button"
            onClick={() => {
              message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_OUTER_HTML', nodeId: nodeCtxMenu.node.id, mode: 'edit' });
              setNodeCtxMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded hover:bg-white/10 text-left"
          >
            <Code2 size={12} />
            <span>Edit as HTML (F2)</span>
          </button>
          <button
            type="button"
            onClick={() => {
              message({ type: 'MOCKBIRD_DEVTOOLS_REQUEST_OUTER_HTML', nodeId: nodeCtxMenu.node.id, mode: 'copy' });
              setNodeCtxMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded hover:bg-white/10 text-left"
          >
            <Copy size={12} />
            <span>Copy outerHTML</span>
          </button>
          <button
            type="button"
            onClick={() => {
              message({ type: 'MOCKBIRD_DEVTOOLS_DUPLICATE_NODE', nodeId: nodeCtxMenu.node.id });
              setNodeCtxMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded hover:bg-white/10 text-left"
          >
            <Copy size={12} />
            <span>Duplicate element</span>
          </button>
          <button
            type="button"
            onClick={() => {
              message({ type: 'MOCKBIRD_DEVTOOLS_TOGGLE_HIDE_NODE', nodeId: nodeCtxMenu.node.id });
              setNodeCtxMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded hover:bg-white/10 text-left"
          >
            <EyeOff size={12} />
            <span>Hide element (H)</span>
          </button>
          {nodeCtxMenu.node.tag !== 'html' && nodeCtxMenu.node.tag !== 'head' && nodeCtxMenu.node.tag !== 'body' && (
            <button
              type="button"
              onClick={() => {
                message({ type: 'MOCKBIRD_DEVTOOLS_DELETE_NODE', nodeId: nodeCtxMenu.node.id });
                setNodeCtxMenu(null);
              }}
              className="w-full flex items-center gap-2 px-2 py-1.5 rounded hover:bg-rose-500/20 text-rose-400 text-left"
            >
              <Trash2 size={12} />
              <span>Delete element (Del)</span>
            </button>
          )}
        </div>
      )}
    </section>
  );
}
