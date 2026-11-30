/**
 * Documento HTML (srcDoc) executado dentro do iframe do canvas.
 *
 * O runtime embutido cuida de seleção (inclusive múltipla, com Shift/Ctrl),
 * edição de texto inline, arrastar para reordenar/mover, alças de
 * redimensionamento, atalhos e do modo interativo. O iframe roda sem
 * `allow-same-origin` (origem opaca): toda comunicação com o editor acontece
 * por `postMessage`.
 */

export interface CanvasDocTokens {
  [key: string]: string;
}

const CANVAS_RUNTIME = `
      <script id="mockbird-runtime-script">
        let selectedEl = null;
        let selectedEls = [];
        let currentMode = 'edit';
        let overlay = null;
        let hoverEl = null;
        let inlineEditing = false;
        let inlineEl = null;
        let inlineOriginal = null;
        let suppressClick = false;
        let dragCandidate = null;
        let dragged = null;
        let dragInfo = null;
        let dropMarker = null;
        let dropTarget = null;
        let devtoolsThrottle = 'off';
        let devtoolsInstalled = false;
        let devtoolsOriginals = null;
        let devtoolsNodeCounter = 0;
        let devtoolsHoverBox = null;
        let devtoolsInspectActive = false;
        let devtoolsSelectedNode = null;
        let devtoolsNetworkCounter = 0;

        function post(payload) {
          window.parent.postMessage(payload, '*');
        }

        function devtoolsText(value) {
          if (value === undefined) return 'undefined';
          if (value === null) return 'null';
          if (typeof value === 'function') return value.toString();
          if (value instanceof Error) return (value.name || 'Error') + ': ' + value.message + (value.stack ? '\\n' + value.stack : '');
          if (value && value.nodeType === 1) {
            const idStr = value.id ? '#' + value.id : '';
            const cls = value.className && typeof value.className === 'string' ? '.' + value.className.trim().split(/\\s+/).slice(0, 2).join('.') : '';
            return '<' + value.tagName.toLowerCase() + idStr + cls + '>';
          }
          try {
            return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
          } catch (e) {
            return String(value);
          }
        }

        function devtoolsDelay() {
          return devtoolsThrottle === 'slow3g' ? 2000 : devtoolsThrottle === '4g' ? 150 : 0;
        }

        function devtoolsLog(level, args) {
          post({
            type: 'MOCKBIRD_DEVTOOLS_CONSOLE',
            level: level,
            text: Array.prototype.map.call(args, devtoolsText).join(' '),
            timestamp: new Date().toLocaleTimeString('pt-BR', { hour12: false })
          });
        }

        function devtoolsNetwork(info) {
          post({
            type: 'MOCKBIRD_DEVTOOLS_NETWORK',
            id: info.id || ('req-' + (++devtoolsNetworkCounter)),
            method: info.method || 'GET',
            url: String(info.url || ''),
            status: info.status || 0,
            statusText: info.statusText || (info.ok ? 'OK' : (info.error ? 'Failed' : '')),
            duration: Math.max(1, Math.round(performance.now() - (info.started || 0))),
            ok: Boolean(info.ok),
            error: info.error || undefined,
            reqType: info.reqType || 'fetch',
            requestHeaders: info.requestHeaders || {},
            responseHeaders: info.responseHeaders || {},
            requestBody: info.requestBody || '',
            responseBody: info.responseBody || '',
            size: info.size || 0
          });
        }

        function devtoolsInstall() {
          if (devtoolsInstalled) return;
          devtoolsInstalled = true;
          try {
            Object.defineProperty(window, '$0', {
              configurable: true,
              get: function () { return devtoolsSelectedNode || selectedEl || document.body; }
            });
            if (!window.$) {
              window.$ = function (sel) { return document.querySelector(sel); };
            }
            if (!window.$$) {
              window.$$ = function (sel) { return Array.from(document.querySelectorAll(sel)); };
            }
          } catch (e) {}
          devtoolsOriginals = { console: {}, fetch: window.fetch, xhr: window.XMLHttpRequest, onerror: window.onerror, rejection: window.onunhandledrejection };
          ['log', 'warn', 'error', 'info', 'table', 'dir'].forEach(function (level) {
            if (!console[level]) return;
            devtoolsOriginals.console[level] = console[level];
            console[level] = function () {
              devtoolsLog(level === 'table' || level === 'dir' ? 'info' : level, arguments);
              devtoolsOriginals.console[level].apply(console, arguments);
            };
          });
          devtoolsOriginals.console.clear = console.clear;
          console.clear = function () {
            post({ type: 'MOCKBIRD_DEVTOOLS_CONSOLE_CLEAR' });
            if (devtoolsOriginals.console.clear) devtoolsOriginals.console.clear.apply(console, arguments);
          };
          window.onerror = function (message, source, lineno, colno, error) { devtoolsLog('error', [message + (lineno ? ' (linha ' + lineno + ')' : '')]); if (devtoolsOriginals.onerror) return devtoolsOriginals.onerror.apply(window, arguments); return false; };
          window.onunhandledrejection = function (event) { devtoolsLog('error', ['Unhandled rejection:', event.reason]); if (devtoolsOriginals.rejection) return devtoolsOriginals.rejection.call(window, event); return false; };
          if (devtoolsOriginals.fetch) {
            window.fetch = function (input, init) {
              const method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
              const url = typeof input === 'string' ? input : (input && input.url ? input.url : String(input));
              const started = performance.now();
              const wait = devtoolsDelay();
              const reqHeaders = {};
              if (init && init.headers) {
                try {
                  if (typeof init.headers.forEach === 'function') {
                    init.headers.forEach(function (v, k) { reqHeaders[k] = v; });
                  } else if (typeof init.headers === 'object') {
                    Object.keys(init.headers).forEach(function (k) { reqHeaders[k] = String(init.headers[k]); });
                  }
                } catch (e) {}
              }
              const reqBody = init && init.body ? (typeof init.body === 'string' ? init.body : devtoolsText(init.body)) : '';
              return new Promise(function (resolve, reject) { setTimeout(function () {
                devtoolsOriginals.fetch.call(window, input, init).then(function (response) {
                  const resHeaders = {};
                  try {
                    if (response.headers && typeof response.headers.forEach === 'function') {
                      response.headers.forEach(function (v, k) { resHeaders[k] = v; });
                    }
                  } catch (e) {}
                  try {
                    const cloned = response.clone();
                    cloned.text().then(function (txt) {
                      devtoolsNetwork({
                        method: method,
                        url: url,
                        status: response.status,
                        statusText: response.statusText,
                        started: started,
                        ok: response.ok,
                        reqType: 'fetch',
                        requestHeaders: reqHeaders,
                        responseHeaders: resHeaders,
                        requestBody: reqBody,
                        responseBody: txt.slice(0, 8000),
                        size: txt.length
                      });
                    }).catch(function () {
                      devtoolsNetwork({ method: method, url: url, status: response.status, statusText: response.statusText, started: started, ok: response.ok, reqType: 'fetch', requestHeaders: reqHeaders, responseHeaders: resHeaders, requestBody: reqBody });
                    });
                  } catch (e) {
                    devtoolsNetwork({ method: method, url: url, status: response.status, statusText: response.statusText, started: started, ok: response.ok, reqType: 'fetch', requestHeaders: reqHeaders, responseHeaders: resHeaders, requestBody: reqBody });
                  }
                  resolve(response);
                }, function (error) {
                  devtoolsNetwork({ method: method, url: url, status: 0, started: started, ok: false, error: devtoolsText(error), reqType: 'fetch', requestHeaders: reqHeaders, requestBody: reqBody });
                  reject(error);
                });
              }, wait); });
            };
          }
          const OriginalXHR = devtoolsOriginals.xhr;
          if (OriginalXHR) {
            window.XMLHttpRequest = function () {
              const xhr = new OriginalXHR();
              const started = performance.now();
              let method = 'GET';
              let url = '';
              let reqBody = '';
              const reqHeaders = {};
              const open = xhr.open;
              xhr.open = function (m, u) { method = String(m || 'GET').toUpperCase(); url = String(u || ''); return open.apply(xhr, arguments); };
              const setHeader = xhr.setRequestHeader;
              if (setHeader) {
                xhr.setRequestHeader = function (k, v) { reqHeaders[k] = v; return setHeader.apply(xhr, arguments); };
              }
              const send = xhr.send;
              if (send) {
                xhr.send = function (b) { if (b) reqBody = typeof b === 'string' ? b : devtoolsText(b); return send.apply(xhr, arguments); };
              }
              xhr.addEventListener('loadend', function () {
                let respText = '';
                try { respText = typeof xhr.responseText === 'string' ? xhr.responseText.slice(0, 8000) : ''; } catch (e) {}
                devtoolsNetwork({
                  method: method,
                  url: url,
                  status: xhr.status,
                  statusText: xhr.statusText,
                  started: started,
                  ok: xhr.status >= 200 && xhr.status < 400,
                  reqType: 'xhr',
                  requestHeaders: reqHeaders,
                  requestBody: reqBody,
                  responseBody: respText,
                  size: respText.length
                });
              });
              return xhr;
            };
            window.XMLHttpRequest.prototype = OriginalXHR.prototype;
          }
        }

        function devtoolsNodeId(node) {
          if (!node || node.nodeType !== 1) return '';
          if (!node.__mockbirdDevtoolsId) node.__mockbirdDevtoolsId = 'node-' + (++devtoolsNodeCounter);
          return node.__mockbirdDevtoolsId;
        }

        function findNodeByDevtoolsId(id) {
          if (!id) return null;
          if (devtoolsNodeId(document.documentElement) === id) return document.documentElement;
          if (devtoolsNodeId(document.head) === id) return document.head;
          if (devtoolsNodeId(document.body) === id) return document.body;
          let target = null;
          document.querySelectorAll('*').forEach(function (node) {
            if (devtoolsNodeId(node) === id) target = node;
          });
          return target;
        }

        function devtoolsExcluded(node) {
          if (!node || node.nodeType !== 1) return true;
          if (node.id === 'mb-overlay' || node.id === 'mb-drop-marker' || node.id === 'mb-devtools-hover-box') return true;
          if (node.id === 'mockbird-presentation-styles' || node.id === 'mockbird-presentation-runtime' || node.id === 'mockbird-runtime-script' || node.id === 'mockbird-runtime-style' || node.id === 'mockbird-tailwind-config' || node.id === 'mockbird-tailwind-script' || node.id === 'mockbird-dynamic-tokens') return true;
          return false;
        }

        function extractDirectText(node) {
          if (!node) return '';
          let direct = '';
          Array.prototype.forEach.call(node.childNodes || [], function (child) {
            if (child.nodeType === 3) {
              direct += child.nodeValue || '';
            }
          });
          return direct.trim().replace(/\\s+/g, ' ');
        }

        function devtoolsDom() {
          const nodes = [];
          const walk = function (node, parentId) {
            if (!node || node.nodeType !== 1 || devtoolsExcluded(node)) return null;
            
            // Se for o mockbird-root interno, expõe seus filhos diretamente para não poluir a árvore
            if (node.id === 'mockbird-root') {
              const rootChildIds = [];
              Array.prototype.forEach.call(node.children, function (child) {
                const childId = walk(child, parentId);
                if (childId) rootChildIds.push(childId);
              });
              return rootChildIds[0] || null;
            }

            const id = devtoolsNodeId(node);
            const item = {
              id: id,
              tag: node.tagName.toLowerCase(),
              attributes: {},
              textSnippet: extractDirectText(node),
              parentId: parentId,
              childIds: [],
              rect: (function () {
                const r = node.getBoundingClientRect();
                return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
              })()
            };
            Array.prototype.forEach.call(node.attributes, function (a) {
              if (a.name !== '__mockbirddevtoolsid') {
                if (a.name === 'class') {
                  const cleaned = a.value.split(/\\s+/).filter(function (c) { return c && c !== 'mb-selected' && c !== 'mb-hover' && c !== 'mb-editing'; }).join(' ');
                  if (cleaned) item.attributes[a.name] = cleaned;
                } else {
                  item.attributes[a.name] = a.value;
                }
              }
            });
            nodes.push(item);

            Array.prototype.forEach.call(node.children, function (child) {
              if (child.id === 'mockbird-root') {
                Array.prototype.forEach.call(child.children, function (gc) {
                  const gcId = walk(gc, id);
                  if (gcId) item.childIds.push(gcId);
                });
              } else {
                const childId = walk(child, id);
                if (childId) item.childIds.push(childId);
              }
            });
            return id;
          };
          walk(document.documentElement, null);
          return nodes;
        }

        function ensureDevtoolsHoverBox() {
          if (devtoolsHoverBox && devtoolsHoverBox.isConnected) return devtoolsHoverBox;
          devtoolsHoverBox = document.createElement('div');
          devtoolsHoverBox.id = 'mb-devtools-hover-box';
          devtoolsHoverBox.style.cssText = 'position: fixed; pointer-events: none; z-index: 2147483647; display: none; transition: none; box-sizing: border-box;';
          document.documentElement.appendChild(devtoolsHoverBox);
          return devtoolsHoverBox;
        }

        function parsePx(val) {
          const n = parseFloat(val);
          return isNaN(n) ? 0 : Math.round(n * 10) / 10;
        }

        function devtoolsHoverHighlight(id) {
          const box = ensureDevtoolsHoverBox();
          if (!id) {
            box.style.display = 'none';
            return;
          }
          const target = findNodeByDevtoolsId(id);
          if (!target) {
            box.style.display = 'none';
            return;
          }
          const isDocRoot = target === document.documentElement || target === document.body;
          const rect = target.getBoundingClientRect();
          const width = isDocRoot ? window.innerWidth : rect.width;
          const height = isDocRoot ? window.innerHeight : rect.height;
          if (width === 0 && height === 0) {
            box.style.display = 'none';
            return;
          }
          const cs = window.getComputedStyle(target);
          const mt = isDocRoot ? 0 : Math.max(0, parsePx(cs.marginTop));
          const mr = isDocRoot ? 0 : Math.max(0, parsePx(cs.marginRight));
          const mb = isDocRoot ? 0 : Math.max(0, parsePx(cs.marginBottom));
          const ml = isDocRoot ? 0 : Math.max(0, parsePx(cs.marginLeft));
          const pt = isDocRoot ? 0 : Math.max(0, parsePx(cs.paddingTop));
          const pr = isDocRoot ? 0 : Math.max(0, parsePx(cs.paddingRight));
          const pb = isDocRoot ? 0 : Math.max(0, parsePx(cs.paddingBottom));
          const pl = isDocRoot ? 0 : Math.max(0, parsePx(cs.paddingLeft));

          const tag = target.tagName.toLowerCase();
          const idStr = target.id ? '<span style="color:#f29766">#' + target.id + '</span>' : '';
          const classStr = Array.from(target.classList || [])
            .filter(function (c) { return !c.startsWith('mb-'); })
            .slice(0, 3)
            .map(function (c) { return '.' + c; })
            .join('');
          const classHtml = classStr ? '<span style="color:#8ab4f8">' + classStr + '</span>' : '';
          const dims = Math.round(width) + ' × ' + Math.round(height);

          const left = isDocRoot ? 0 : rect.left;
          const top = isDocRoot ? 0 : rect.top;

          box.style.display = 'block';
          box.style.left = left + 'px';
          box.style.top = top + 'px';
          box.style.width = width + 'px';
          box.style.height = height + 'px';
          box.style.backgroundColor = 'transparent';
          box.style.border = '1px solid rgba(111, 168, 220, 0.9)';

          const isNearTop = (top - mt) < 30;
          const tipStyle = isNearTop
            ? 'position: absolute; top: calc(100% + ' + (mb + 4) + 'px); left: 0;'
            : 'position: absolute; bottom: calc(100% + ' + (mt + 4) + 'px); left: 0;';

          // Margin overlay (laranja Chrome: rgba(246, 178, 107, 0.35))
          const marginOverlay = (mt || mr || mb || ml)
            ? '<div style="position:absolute; top:' + (-mt) + 'px; left:' + (-ml) + 'px; right:' + (-mr) + 'px; bottom:' + (-mb) + 'px; border-top:' + mt + 'px solid rgba(246, 178, 107, 0.38); border-right:' + mr + 'px solid rgba(246, 178, 107, 0.38); border-bottom:' + mb + 'px solid rgba(246, 178, 107, 0.38); border-left:' + ml + 'px solid rgba(246, 178, 107, 0.38); pointer-events:none;"></div>'
            : '';

          // Padding + Content overlay (Padding verde Chrome: rgba(147, 196, 125, 0.38), Content azul Chrome: rgba(111, 168, 220, 0.38))
          const innerOverlay = '<div style="position:absolute; inset:0; border-top:' + pt + 'px solid rgba(147, 196, 125, 0.42); border-right:' + pr + 'px solid rgba(147, 196, 125, 0.42); border-bottom:' + pb + 'px solid rgba(147, 196, 125, 0.42); border-left:' + pl + 'px solid rgba(147, 196, 125, 0.42); background: rgba(111, 168, 220, 0.35); box-sizing:border-box; pointer-events:none;"></div>';

          box.innerHTML =
            marginOverlay +
            innerOverlay +
            '<div style="' + tipStyle + ' background: #202124; color: #e8eaed; border: 1px solid #3c4043; border-radius: 4px; padding: 3px 7px; font-family: monospace; font-size: 11px; font-weight: 600; white-space: nowrap; box-shadow: 0 4px 12px rgba(0,0,0,0.55); pointer-events: none; z-index: 2147483647; display:flex; align-items:center; gap:6px;">' +
              '<span><span style="color:#c586c0">' + tag + '</span>' + idStr + classHtml + '</span>' +
              '<span style="color:#9aa0a6; font-weight:normal;">' + dims + '</span>' +
            '</div>';
        }

        function collectMatchedCssRules(target) {
          const rules = [];
          if (!target || target.nodeType !== 1) return rules;
          try {
            Array.prototype.forEach.call(document.styleSheets || [], function (sheet, sIdx) {
              let cssRules;
              try {
                cssRules = sheet.cssRules || sheet.rules;
              } catch (e) {
                return;
              }
              if (!cssRules) return;
              const ownerNode = sheet.ownerNode;
              if (ownerNode && (ownerNode.id === 'mockbird-runtime-style' || ownerNode.id === 'mockbird-presentation-styles')) return;
              const sourceLabel = ownerNode && ownerNode.id
                ? '<style#' + ownerNode.id + '>'
                : sheet.href
                ? sheet.href.split('/').pop()
                : '<style>';

              Array.prototype.forEach.call(cssRules, function (rule) {
                if (rule.type !== 1 || !rule.selectorText) return;
                if (rule.selectorText.indexOf('.mb-') >= 0 || rule.selectorText.indexOf('#mb-') >= 0) return;
                let matched = false;
                try {
                  matched = target.matches(rule.selectorText);
                } catch (e) {
                  matched = false;
                }
                if (matched && rule.style && rule.style.length > 0) {
                  const declarations = {};
                  for (let i = 0; i < rule.style.length; i++) {
                    const prop = rule.style[i];
                    declarations[prop] = rule.style.getPropertyValue(prop);
                  }
                  if (Object.keys(declarations).length > 0) {
                    rules.push({
                      selector: rule.selectorText,
                      source: sourceLabel,
                      declarations: declarations
                    });
                  }
                }
              });
            });
          } catch (e) {}
          return rules.slice(-18).reverse();
        }

        function devtoolsStyles(id) {
          const target = findNodeByDevtoolsId(id);
          const inlineStyles = {};
          const computedStyles = {};
          let matchedRules = [];
          let boxModel = null;
          let className = '';
          if (target) {
            devtoolsSelectedNode = target;
            const rawClass = target.getAttribute('class') || '';
            className = rawClass
              .split(/\\s+/)
              .filter(function (c) { return c && c !== 'mb-selected' && c !== 'mb-hover' && c !== 'mb-editing'; })
              .join(' ');
            // 1. Extrai propriedades de estilo inline
            if (target.style) {
              for (let i = 0; i < target.style.length; i++) {
                const prop = target.style[i];
                inlineStyles[prop] = target.style.getPropertyValue(prop);
              }
            }
            // 2. Extrai propriedades computadas completas e Box Model
            const computed = window.getComputedStyle(target);
            if (computed) {
              for (let i = 0; i < computed.length; i++) {
                computedStyles[computed[i]] = computed.getPropertyValue(computed[i]);
              }
              const rect = target.getBoundingClientRect();
              const bt = parsePx(computed.borderTopWidth);
              const br = parsePx(computed.borderRightWidth);
              const bb = parsePx(computed.borderBottomWidth);
              const bl = parsePx(computed.borderLeftWidth);
              const pt = parsePx(computed.paddingTop);
              const pr = parsePx(computed.paddingRight);
              const pb = parsePx(computed.paddingBottom);
              const pl = parsePx(computed.paddingLeft);
              boxModel = {
                width: Math.max(0, Math.round(rect.width - bl - br - pl - pr)),
                height: Math.max(0, Math.round(rect.height - bt - bb - pt - pb)),
                margin: {
                  top: parsePx(computed.marginTop),
                  right: parsePx(computed.marginRight),
                  bottom: parsePx(computed.marginBottom),
                  left: parsePx(computed.marginLeft)
                },
                border: { top: bt, right: br, bottom: bb, left: bl },
                padding: { top: pt, right: pr, bottom: pb, left: pl },
                position: computed.position,
                display: computed.display,
                boxSizing: computed.boxSizing
              };
            }
            // 3. Regras CSS que dão match no elemento
            matchedRules = collectMatchedCssRules(target);
          }
          post({
            type: 'MOCKBIRD_DEVTOOLS_STYLES',
            nodeId: id,
            inlineStyles: inlineStyles,
            computedStyles: computedStyles,
            matchedRules: matchedRules,
            boxModel: boxModel,
            className: className,
            styles: inlineStyles,
          });
        }
        devtoolsInstall();

        function rootEl() {
          return document.getElementById('mockbird-root') || document.body;
        }

        function isOverlayTarget(node) {
          return !!(node && node.closest && node.closest('#mb-overlay, #mb-drop-marker'));
        }

        function isFormControl(node) {
          if (!node || !node.tagName) return false;
          return /^(INPUT|TEXTAREA|SELECT|OPTION|VIDEO|AUDIO|IFRAME)$/.test(node.tagName);
        }

        function emitHtmlChanged() {
          const isSnippet = Boolean(document.getElementById('mockbird-root'));
          if (isSnippet) {
            const root = document.getElementById('mockbird-root');
            if (!root) return;
            const clone = root.cloneNode(true);
            clone.querySelectorAll('#mb-overlay, #mb-drop-marker, #mb-devtools-hover-box, [data-mb-injected-action], #mockbird-screen-css, #mockbird-screen-js, #mock-toast, #mock-live').forEach(function (n) { n.remove(); });
            clone.querySelectorAll('.mb-hover, .mb-selected, .mb-editing').forEach(function (n) {
              n.classList.remove('mb-hover', 'mb-selected', 'mb-editing');
            });
            clone.querySelectorAll('[contenteditable]').forEach(function (n) {
              n.removeAttribute('contenteditable');
              n.style.removeProperty('user-select');
            });
            post({ type: 'MOCKBIRD_HTML_CHANGED', html: clone.innerHTML });
          } else {
            const clone = document.documentElement.cloneNode(true);
            clone.querySelectorAll('#mb-overlay, #mb-drop-marker, #mb-devtools-hover-box, #mockbird-presentation-styles, #mockbird-presentation-runtime, #mockbird-runtime-script, #mockbird-runtime-style, #mockbird-dynamic-tokens, #mockbird-tailwind-config, #mockbird-tailwind-script, [data-mb-injected-action], #mockbird-screen-css, #mockbird-screen-js, #mock-toast, #mock-live').forEach(function (n) { n.remove(); });
            clone.querySelectorAll('.mb-hover, .mb-selected, .mb-editing').forEach(function (n) {
              n.classList.remove('mb-hover', 'mb-selected', 'mb-editing');
            });
            clone.querySelectorAll('[contenteditable]').forEach(function (n) {
              n.removeAttribute('contenteditable');
              n.style.removeProperty('user-select');
            });
            clone.querySelectorAll('*').forEach(function (n) {
              n.removeAttribute('__mockbirddevtoolsid');
            });
            post({ type: 'MOCKBIRD_HTML_CHANGED', html: '<!DOCTYPE html>\\n' + clone.outerHTML });
          }
        }

        function extractSnippet(target) {
          if (!target) return '';
          const text = (target.innerText || '').trim().replace(/\\s+/g, ' ');
          if (text) return text.length > 36 ? text.substring(0, 36) + '…' : text;
          const img = target.querySelector('img') || (target.tagName.toLowerCase() === 'img' ? target : null);
          if (img && img.src) {
            const parts = img.src.split('/');
            return parts[parts.length - 1].substring(0, 30);
          }
          return '';
        }

        function buildSelector(target) {
          if (!target || target === document.body) return '';
          const tag = target.tagName.toLowerCase();
          const id = target.id ? '#' + target.id : '';
          const classes = Array.from(target.classList || [])
            .filter(function (c) { return c.indexOf('mb-') !== 0; })
            .slice(0, 2)
            .map(function (c) { return '.' + c; })
            .join('');
          return tag + id + classes;
        }

        function ensureOverlay() {
          if (overlay && overlay.isConnected) return overlay;
          overlay = document.createElement('div');
          overlay.id = 'mb-overlay';
          document.body.appendChild(overlay);
          overlay.addEventListener('pointerdown', onHandleDown);
          return overlay;
        }

        // Uma caixa por elemento selecionado; as alças só aparecem com um.
        function positionOverlay() {
          if (!overlay) return;
          const alive = selectedEls.filter(function (el) { return el && el.isConnected; });
          selectedEls = alive;
          if (selectedEl && alive.indexOf(selectedEl) < 0) {
            selectedEl = alive.length ? alive[alive.length - 1] : null;
          }

          overlay.innerHTML = '';
          if (!alive.length || inlineEditing) {
            overlay.style.display = 'none';
            return;
          }
          overlay.style.display = 'block';

          alive.forEach(function (el) {
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 && rect.height === 0) return;
            const box = document.createElement('div');
            box.className = 'mb-box' + (el === selectedEl ? ' mb-box-primary' : '');
            box.style.left = (rect.left + window.scrollX) + 'px';
            box.style.top = (rect.top + window.scrollY) + 'px';
            box.style.width = rect.width + 'px';
            box.style.height = rect.height + 'px';
            if (alive.length === 1) {
              ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'].forEach(function (dir) {
                const handle = document.createElement('div');
                handle.className = 'mb-handle';
                handle.setAttribute('data-dir', dir);
                handle.setAttribute('title', 'Redimensionar');
                box.appendChild(handle);
              });
            }
            overlay.appendChild(box);
          });
        }

        function hideOverlay() {
          if (overlay) overlay.style.display = 'none';
        }

        function setHover(el) {
          if (hoverEl === el) return;
          if (hoverEl) hoverEl.classList.remove('mb-hover');
          hoverEl = el;
          if (hoverEl && hoverEl !== selectedEl) hoverEl.classList.add('mb-hover');
        }

        function getBreadcrumbs(el) {
          var trail = [];
          var cur = el;
          while (cur && cur !== document.body && cur !== document.documentElement) {
            if (cur.nodeType === 1) {
              trail.unshift({
                mbId: cur.getAttribute('data-mb-id') || cur.id || cur.tagName.toLowerCase(),
                tag: cur.tagName.toLowerCase(),
                selector: buildSelector(cur)
              });
            }
            cur = cur.parentElement;
          }
          return trail;
        }

        function postSelection() {
          if (!selectedEl) {
            post({ type: 'MOCKBIRD_DESELECT' });
            return;
          }
          devtoolsSelectedNode = selectedEl;
          const computed = window.getComputedStyle(selectedEl);
          post({
            type: 'MOCKBIRD_ELEMENT_SELECTED',
            mbId: selectedEl.getAttribute('data-mb-id') || selectedEl.tagName.toLowerCase(),
            tag: selectedEl.tagName.toLowerCase(),
            text: selectedEl.innerText || '',
            selector: buildSelector(selectedEl),
            snippet: extractSnippet(selectedEl),
            leaf: selectedEl.children.length === 0 && !isFormControl(selectedEl),
            count: selectedEls.length,
            devtoolsNodeId: devtoolsNodeId(selectedEl),
            breadcrumbs: getBreadcrumbs(selectedEl),
            dataGo: selectedEl.getAttribute('data-go') || selectedEl.getAttribute('href') || '',
            dataToast: selectedEl.getAttribute('data-toast') || '',
            dataOverlay: selectedEl.getAttribute('data-overlay') || '',
            dataClose: selectedEl.hasAttribute('data-close'),
            dataMock: selectedEl.getAttribute('data-mock') || '',
            styles: {
              color: computed.color,
              backgroundColor: computed.backgroundColor,
              padding: computed.padding,
              fontSize: computed.fontSize,
              borderRadius: computed.borderRadius
            }
          });
        }

        function setSelection(list) {
          if (inlineEditing) return;
          const next = [];
          list.forEach(function (el) {
            if (!el || el === document.body || el === document.documentElement) return;
            if (next.indexOf(el) < 0) next.push(el);
          });

          selectedEls.forEach(function (el) {
            if (next.indexOf(el) < 0) el.classList.remove('mb-selected');
          });
          next.forEach(function (el) { el.classList.add('mb-selected'); });

          selectedEls = next;
          selectedEl = next.length ? next[next.length - 1] : null;
          if (selectedEl) devtoolsSelectedNode = selectedEl;
          setHover(null);
          ensureOverlay();
          positionOverlay();
          postSelection();
        }

        function selectElement(target) {
          if (inlineEditing) return;
          setSelection(target ? [target] : []);
        }

        function toggleInSelection(target) {
          if (selectedEls.indexOf(target) >= 0) {
            setSelection(selectedEls.filter(function (el) { return el !== target; }));
          } else {
            setSelection(selectedEls.concat([target]));
          }
        }

        // ---------------------------------------------------------------
        // Edição de texto inline (duplo clique)
        // ---------------------------------------------------------------
        function finishInlineEdit(cancel) {
          if (!inlineEditing) return;
          const el = inlineEl;
          const original = inlineOriginal;
          inlineEditing = false;
          inlineEl = null;
          inlineOriginal = null;
          if (!el) return;

          el.removeEventListener('blur', onInlineBlur);
          el.removeAttribute('contenteditable');
          el.classList.remove('mb-editing');
          el.style.removeProperty('user-select');

          if (cancel && original) {
            if (el.isConnected) el.replaceWith(original);
            selectElement(original);
            return;
          }
          emitHtmlChanged();
          if (el.isConnected) selectElement(el);
        }

        function onInlineBlur() {
          finishInlineEdit(false);
        }

        function startInlineEdit(el) {
          if (!el || currentMode !== 'edit' || isFormControl(el) || inlineEditing) return;
          selectElement(el);
          inlineEditing = true;
          inlineEl = el;
          inlineOriginal = el.cloneNode(true);

          el.setAttribute('contenteditable', 'plaintext-only');
          el.classList.add('mb-editing');
          el.classList.add('mb-selected');
          el.style.userSelect = 'text';
          hideOverlay();

          const range = document.createRange();
          range.selectNodeContents(el);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          el.focus();

          el.addEventListener('blur', onInlineBlur);
          el.addEventListener('keydown', function onInlineKey(ev) {
            if (ev.key === 'Escape') {
              ev.preventDefault();
              ev.stopPropagation();
              el.removeEventListener('keydown', onInlineKey);
              el.blur();
              finishInlineEdit(true);
            } else if (ev.key === 'Enter' && !ev.shiftKey) {
              ev.preventDefault();
              el.blur();
            }
          });
        }

        // ---------------------------------------------------------------
        // Arrastar: reordenar (elementos no fluxo) ou mover livremente
        // ---------------------------------------------------------------
        function createDropMarker() {
          if (!dropMarker || !dropMarker.isConnected) {
            dropMarker = document.createElement('div');
            dropMarker.id = 'mb-drop-marker';
            document.body.appendChild(dropMarker);
          }
          dropMarker.style.display = 'none';
        }

        function moveDropMarker(e) {
          if (!dropMarker || !dragged || !dragged.parentElement) return;
          const parent = dragged.parentElement;
          const style = window.getComputedStyle(parent);
          const isFlex = style.display.indexOf('flex') >= 0;
          const horizontal = (isFlex && style.flexDirection.indexOf('row') === 0) ||
            (style.display.indexOf('grid') >= 0 && style.gridAutoFlow.indexOf('column') >= 0);

          let best = null;
          let bestDist = Infinity;
          Array.prototype.forEach.call(parent.children, function (child) {
            if (child === dragged || child.nodeType !== 1) return;
            const rect = child.getBoundingClientRect();
            const cx = rect.left + rect.width / 2;
            const cy = rect.top + rect.height / 2;
            const dist = Math.pow(e.clientX - cx, 2) + Math.pow(e.clientY - cy, 2);
            if (dist < bestDist) {
              bestDist = dist;
              best = { child: child, rect: rect };
            }
          });

          if (!best) {
            dropTarget = null;
            dropMarker.style.display = 'none';
            return;
          }

          const before = horizontal
            ? e.clientX < best.rect.left + best.rect.width / 2
            : e.clientY < best.rect.top + best.rect.height / 2;

          dropTarget = { parent: parent, ref: best.child, before: before };

          dropMarker.style.display = 'block';
          if (horizontal) {
            const x = before ? best.rect.left : best.rect.right;
            dropMarker.style.left = (x + window.scrollX - 1.5) + 'px';
            dropMarker.style.top = (best.rect.top + window.scrollY) + 'px';
            dropMarker.style.width = '3px';
            dropMarker.style.height = best.rect.height + 'px';
          } else {
            const y = before ? best.rect.top : best.rect.bottom;
            dropMarker.style.left = (best.rect.left + window.scrollX) + 'px';
            dropMarker.style.top = (y + window.scrollY - 1.5) + 'px';
            dropMarker.style.width = best.rect.width + 'px';
            dropMarker.style.height = '3px';
          }
        }

        function beginDrag(e) {
          const startEl = dragCandidate.el;
          // Arrastar um item da seleção move o grupo inteiro.
          const group = (selectedEls.length > 1 && selectedEls.indexOf(startEl) >= 0)
            ? selectedEls.slice()
            : [startEl];
          const singleStatic = group.length === 1 && window.getComputedStyle(startEl).position === 'static';

          dragged = startEl;
          // O movimento conta a partir do pointerdown: o elemento segue o cursor
          // desde o ponto em que o arraste começou.
          dragInfo = {
            startX: dragCandidate.x,
            startY: dragCandidate.y,
            moved: false,
            singleStatic: singleStatic,
            items: []
          };

          group.forEach(function (el) {
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            let left = parseFloat(style.left);
            let top = parseFloat(style.top);
            if (isNaN(left)) left = null;
            if (isNaN(top)) top = null;

            if (singleStatic) {
              dragInfo.items.push({ el: el, rect: rect, position: style.position, left: null, top: null, reset: null });
              return;
            }

            // Elementos no fluxo passam a ser posicionados relativamente para mover junto.
            let reset = null;
            if (style.position === 'static') {
              reset = { position: el.style.position, left: el.style.left, top: el.style.top };
              el.style.position = 'relative';
              el.style.left = '0px';
              el.style.top = '0px';
              left = 0;
              top = 0;
            } else {
              const parent = el.offsetParent;
              const parentRect = parent ? parent.getBoundingClientRect() : { left: 0, top: 0 };
              if (left === null) left = rect.left - parentRect.left;
              if (top === null) top = rect.top - parentRect.top;
            }
            dragInfo.items.push({ el: el, rect: rect, position: style.position, left: left, top: top, reset: reset });
          });

          setHover(null);
          hideOverlay();
          document.body.classList.add('mb-dragging');
          try { document.documentElement.setPointerCapture(e.pointerId); } catch (err) {}

          if (singleStatic) createDropMarker();
        }

        function updateDrag(e) {
          if (!dragged || !dragInfo) return;
          const dx = e.clientX - dragInfo.startX;
          const dy = e.clientY - dragInfo.startY;
          if (Math.abs(dx) + Math.abs(dy) > 2) dragInfo.moved = true;

          if (dragInfo.singleStatic) {
            moveDropMarker(e);
            return;
          }

          dragInfo.items.forEach(function (item) {
            item.el.style.left = (item.left + dx) + 'px';
            item.el.style.top = (item.top + dy) + 'px';
          });
          positionOverlay();
        }

        function endDrag() {
          const info = dragInfo;
          const items = info ? info.items.slice() : [];
          const target = dropTarget;
          const moved = !!(info && info.moved);

          document.body.classList.remove('mb-dragging');
          if (dropMarker) dropMarker.style.display = 'none';

          dragged = null;
          dragInfo = null;
          dropTarget = null;
          dragCandidate = null;

          if (!items.length) return;

          if (!moved) {
            // Só o preparo do arraste mexeu nos estilos: devolve tudo.
            items.forEach(function (item) {
              if (!item.reset) return;
              item.el.style.position = item.reset.position;
              item.el.style.left = item.reset.left;
              item.el.style.top = item.reset.top;
            });
            positionOverlay();
            return;
          }

          if (info.singleStatic && target) {
            let ref = target.ref;
            if (!target.before) ref = ref.nextSibling;
            if (ref !== items[0].el) target.parent.insertBefore(items[0].el, ref);
          }

          emitHtmlChanged();
          suppressClick = true;
          setTimeout(function () { suppressClick = false; }, 80);
          setSelection(items.map(function (item) { return item.el; }));
        }

        // ---------------------------------------------------------------
        // Redimensionar pelas alças
        // ---------------------------------------------------------------
        function onHandleDown(e) {
          if (!selectedEl) return;
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();

          const dir = e.target.getAttribute('data-dir') || '';
          const el = selectedEl;
          const rect = el.getBoundingClientRect();
          const style = window.getComputedStyle(el);
          const start = {
            x: e.clientX,
            y: e.clientY,
            width: rect.width,
            height: rect.height,
            left: parseFloat(style.left),
            top: parseFloat(style.top),
            position: style.position
          };
          if (isNaN(start.left)) start.left = 0;
          if (isNaN(start.top)) start.top = 0;
          if (style.display === 'inline') el.style.display = 'inline-block';

          try { e.target.setPointerCapture(e.pointerId); } catch (err) {}

          function onMove(ev) {
            const dx = ev.clientX - start.x;
            const dy = ev.clientY - start.y;
            let width = start.width;
            let height = start.height;

            if (dir.indexOf('e') >= 0) width = start.width + dx;
            if (dir.indexOf('w') >= 0) width = start.width - dx;
            if (dir.indexOf('s') >= 0) height = start.height + dy;
            if (dir.indexOf('n') >= 0) height = start.height - dy;

            if (dir.indexOf('e') >= 0 || dir.indexOf('w') >= 0) {
              el.style.width = Math.max(8, width) + 'px';
            }
            if (dir.indexOf('s') >= 0 || dir.indexOf('n') >= 0) {
              el.style.height = Math.max(8, height) + 'px';
            }

            if (start.position !== 'static') {
              if (dir.indexOf('w') >= 0) el.style.left = (start.left + dx) + 'px';
              if (dir.indexOf('n') >= 0) el.style.top = (start.top + dy) + 'px';
            }
            positionOverlay();
          }

          function onUp() {
            document.removeEventListener('pointermove', onMove, true);
            document.removeEventListener('pointerup', onUp, true);
            emitHtmlChanged();
            setSelection([el]);
          }

          document.addEventListener('pointermove', onMove, true);
          document.addEventListener('pointerup', onUp, true);
        }

        // ---------------------------------------------------------------
        // Modo edição x interativo
        // ---------------------------------------------------------------
        function applyMode(mode) {
          currentMode = mode === 'interactive' ? 'interactive' : 'edit';
          document.body.classList.toggle('mb-interactive', currentMode === 'interactive');
          document.body.classList.remove('mb-dragging');          if (inlineEditing) finishInlineEdit(false);
          setHover(null);
          // A seleção feita com Shift/Ctrl continua válida nos dois modos.
          positionOverlay();
        }

        // ---------------------------------------------------------------
        // Eventos
        // ---------------------------------------------------------------
        document.addEventListener('pointerdown', function () {
          post({ type: 'MOCKBIRD_CLOSE_CONTEXT_MENU' });
        }, true);

        document.addEventListener('pointerover', function (e) {
          if (devtoolsInspectActive) {
            const node = e.target;
            if (node && node.nodeType === 1 && !devtoolsExcluded(node)) {
              devtoolsHoverHighlight(devtoolsNodeId(node));
            }
            return;
          }
          if (currentMode !== 'edit' || inlineEditing) return;
          const node = e.target;
          if (!node || node.nodeType !== 1 || node === document.body || node === document.documentElement || isOverlayTarget(node)) return;
          setHover(node.closest('[data-mb-id]') || node);
        }, true);

        document.addEventListener('mouseout', function (e) {
          if (!e.relatedTarget) setHover(null);
        });

        // Destino de um clique no modo mock: data-go ou link para outra tela.
        function mockTarget(node) {
          if (!node || !node.closest) return null;
          // Se o elemento clicado (ou ancestral imediato) possui data-overlay, data-action ou data-close,
          // não deve ser interceptado como navegação de página.
          const actionOrOverlay = node.closest('[data-overlay], [data-action], [data-close]');
          const goEl = node.closest('[data-go]');
          if (goEl) {
            if (window.Mock && typeof window.Mock.go === 'function') return null;
            const value = (goEl.getAttribute('data-go') || '').trim();
            if (value && value !== '#') return { kind: 'screen', target: value };
          }
          if (actionOrOverlay) return null;
          const link = node.closest('a[href]');
          if (!link || link.hasAttribute('download')) return null;
          if (
            link.hasAttribute('data-overlay') ||
            link.hasAttribute('data-action') ||
            link.hasAttribute('data-close') ||
            link.hasAttribute('data-toast') ||
            link.hasAttribute('onclick') ||
            typeof link.onclick === 'function'
          ) {
            return null;
          }
          const href = (link.getAttribute('href') || '').trim();
          if (!href || href === '#' || href.indexOf('javascript:') === 0) return null;
          if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.indexOf('//') === 0) {
            return { kind: 'external', target: href };
          }
          if (href.charAt(0) === '#' && href.charAt(1) !== '/') {
            return { kind: 'anchor', target: href };
          }
          // Contrato Mockbird v1: links <a href="09-novo-chat.html"> relativos ao mesmo canvas (sem '/')
          // são gatilhos de modal (Mock.overlay), não navegação de página.
          if (window.Mock && typeof window.Mock.overlay === 'function') {
            const fileOnly = href.split(/[?#]/)[0];
            if (/\\.html?$/i.test(fileOnly) && fileOnly.indexOf('/') < 0 && fileOnly.indexOf('\\\\') < 0) {
              return null;
            }
          }
          return { kind: 'screen', target: href };
        }

        // Âncora na própria página (#secao): rola até o elemento, como num site real.
        function scrollToAnchor(hash) {
          let id = String(hash || '').replace(/^#/, '');
          try { id = decodeURIComponent(id); } catch (err) {}
          if (!id) return false;
          const el = document.getElementById(id) ||
            document.getElementsByName(id)[0] ||
            document.querySelector("[data-mb-id='" + id + "']");
          if (!el) return false;
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          return true;
        }

        // Clique: no modo mock age como na página; Shift/Ctrl seleciona e
        // acumula elementos (em qualquer modo). No modo edição, clique seleciona.
        document.addEventListener('click', function (e) {
          post({ type: 'MOCKBIRD_CLOSE_CONTEXT_MENU' });
          if (devtoolsInspectActive) {
            e.preventDefault();
            e.stopPropagation();
            devtoolsInspectActive = false;
            document.body.style.cursor = '';
            devtoolsHoverHighlight(null);
            let picked = e.target;
            if (!picked || picked.nodeType !== 1 || devtoolsExcluded(picked)) {
              picked = document.body;
            }
            devtoolsSelectedNode = picked;
            selectElement(picked);
            post({
              type: 'MOCKBIRD_DEVTOOLS_INSPECT_PICKED',
              devtoolsNodeId: devtoolsNodeId(picked),
              nodes: devtoolsDom()
            });
            devtoolsStyles(devtoolsNodeId(picked));
            return;
          }
          if (inlineEditing || suppressClick || isOverlayTarget(e.target)) return;

          const target = e.target.closest('[data-mb-id]') || e.target;
          const isCanvasNode = target && target !== document.body && target !== document.documentElement;
          const additive = e.shiftKey || e.ctrlKey || e.metaKey;

          if (currentMode === 'edit' || additive) {
            if (isCanvasNode) {
              e.preventDefault();
              e.stopPropagation();
              if (additive) toggleInSelection(target);
              else selectElement(target);
            } else if (!additive) {
              selectElement(null);
            }
            return;
          }

          // Ações interativas: data-toast
          const toastEl = e.target.closest('[data-toast]');
          if (toastEl && !(window.Mock && typeof window.Mock.toast === 'function')) {
            const msg = toastEl.getAttribute('data-toast');
            if (msg) post({ type: 'MOCKBIRD_TOAST', message: msg });
          }

          // Ações interativas: data-overlay (abrir modal)
          const overlayTrigger = e.target.closest('[data-overlay]');
          if (overlayTrigger && !(window.Mock && typeof window.Mock.overlay === 'function')) {
            const overlayAttr = overlayTrigger.getAttribute('data-overlay');
            if (overlayAttr) {
              const cleanId = overlayAttr.replace(/^#/, '');
              const modalEl = document.getElementById(cleanId) ||
                document.querySelector('[data-mb-id="' + cleanId + '"]') ||
                document.querySelector('[data-mb-id*="' + cleanId + '"]');
              if (modalEl) {
                e.preventDefault();
                modalEl.hidden = false;
                modalEl.style.display = 'flex';
                modalEl.classList.remove('hidden');
                return;
              }
            }
          }

          // Ações interativas: data-close (fechar modal)
          const closeTrigger = e.target.closest('[data-close]');
          if (closeTrigger && !(window.Mock && typeof window.Mock.close === 'function' && closeTrigger.closest('.mock-overlay'))) {
            const modalEl = closeTrigger.closest('[data-mb-id*="modal"], [data-mb-id*="overlay"], [role="dialog"], .fixed');
            if (modalEl) {
              e.preventDefault();
              modalEl.style.display = 'none';
              return;
            }
          }

          const nav = mockTarget(e.target);
          if (nav) {
            e.preventDefault();
            if (nav.kind === 'anchor' && scrollToAnchor(nav.target)) return;
            post({ type: 'MOCKBIRD_NAVIGATE', target: nav.target, external: nav.kind === 'external' });
            return;
          }
          if (!isCanvasNode) selectElement(null);
        }, true);

        // Formulário no mock não envia nada: deixa handlers inline/addEventListener do form
        // rodarem primeiro e previne reload real do iframe no bubble phase.
        document.addEventListener('submit', function (e) {
          const alreadyHandled = e.defaultPrevented;
          e.preventDefault();
          if (alreadyHandled) return;
          const form = e.target;
          if (!form || !form.getAttribute) return;
          if (typeof form.onsubmit === 'function' || form.hasAttribute('onsubmit')) return;
          const go = (form.getAttribute('data-go') || form.getAttribute('action') || '').trim();
          if (go && go !== '#' && go.indexOf('javascript:') !== 0) {
            post({ type: 'MOCKBIRD_NAVIGATE', target: go, external: false });
          }
        }, false);

        // Duplo clique: texto editável inline (Shift+duplo clique no modo mock).
        document.addEventListener('dblclick', function (e) {
          if (currentMode !== 'edit' && !e.shiftKey) return;
          const node = e.target;
          if (!node || node.nodeType !== 1 || isOverlayTarget(node)) return;
          const target = node.closest('[data-mb-id]') || node;
          if (!target || target === document.body || target === document.documentElement) return;
          e.preventDefault();
          e.stopPropagation();
          if (isFormControl(target)) {
            selectElement(target);
            return;
          }
          startInlineEdit(target);
        }, true);

        // Arrastar para reordenar/mover (no mock, apenas com Shift).
        document.addEventListener('pointerdown', function (e) {
          if (inlineEditing || e.button !== 0) return;
          if (isOverlayTarget(e.target)) return;
          if (currentMode !== 'edit' && !e.shiftKey) return;
          const node = e.target;
          if (!node || node.nodeType !== 1 || node === document.body || node === document.documentElement) return;
          if (isFormControl(node) || node.isContentEditable) return;
          const target = node.closest('[data-mb-id]') || node;
          // Com vários selecionados, Shift+clique em outro elemento ainda adiciona à seleção.
          if (selectedEls.length > 1 && selectedEls.indexOf(target) < 0) return;
          dragCandidate = {
            el: target,
            x: e.clientX,
            y: e.clientY,
            pointerId: e.pointerId
          };
        });

        document.addEventListener('pointermove', function (e) {
          if (dragCandidate && !dragged) {
            if (Math.abs(e.clientX - dragCandidate.x) + Math.abs(e.clientY - dragCandidate.y) < 5) return;
            beginDrag(e);
          }
          if (dragged) updateDrag(e);
        });

        document.addEventListener('pointerup', function () {
          if (dragged) endDrag();
          dragCandidate = null;
        });

        window.addEventListener('pointercancel', function () {
          if (dragged) endDrag();
          dragCandidate = null;
        });

        // Botão direito / contextmenu
        document.addEventListener('contextmenu', function (e) {
          post({ type: 'MOCKBIRD_CLOSE_CONTEXT_MENU' });
          if (e.shiftKey || e.altKey) return;

          e.preventDefault();
          e.stopPropagation();
          const exactNode = (e.target && e.target.nodeType === 1 && !devtoolsExcluded(e.target)) ? e.target : null;
          const target = e.target.closest('[data-mb-id]') ||
            (exactNode && exactNode !== document.body && exactNode !== document.documentElement ? exactNode : null);

          if (target) {
            if (currentMode === 'edit' && selectedEls.indexOf(target) < 0) selectElement(target);
            const inspectNode = exactNode || target;
            devtoolsSelectedNode = inspectNode;
            post({
              type: 'MOCKBIRD_CONTEXT_MENU',
              kind: 'element',
              clientX: e.clientX,
              clientY: e.clientY,
              target: {
                mbId: target.getAttribute('data-mb-id') || target.tagName.toLowerCase(),
                tag: inspectNode.tagName.toLowerCase(),
                selector: buildSelector(inspectNode),
                snippet: extractSnippet(inspectNode),
                outerHtml: inspectNode.outerHTML,
                devtoolsNodeId: devtoolsNodeId(inspectNode)
              }
            });
          } else {
            if (currentMode === 'edit') selectElement(null);
            post({
              type: 'MOCKBIRD_CONTEXT_MENU',
              kind: 'canvas',
              clientX: e.clientX,
              clientY: e.clientY
            });
          }
        });

        window.addEventListener('wheel', function (e) {
          post({ type: 'MOCKBIRD_CLOSE_CONTEXT_MENU' });
          // Repassa zoom e scroll/pan para o canvas pai quando Ctrl pressionado ou fora do mock
          if (e.ctrlKey || e.metaKey || currentMode !== 'interactive') {
            post({
              type: 'MOCKBIRD_IFRAME_WHEEL',
              deltaX: e.deltaX,
              deltaY: e.deltaY,
              ctrlKey: e.ctrlKey,
              metaKey: e.metaKey,
              clientX: e.clientX,
              clientY: e.clientY
            });
            if (e.ctrlKey || e.metaKey) {
              e.preventDefault();
            }
          }
        }, { passive: false });

        // Repassa tecla Espaço para ativar modo Mão (Pan)
        document.addEventListener('keydown', function (e) {
          if (e.code === 'Space' && !e.repeat) {
            var active = document.activeElement;
            if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA' || active.isContentEditable)) return;
            post({ type: 'MOCKBIRD_SPACE_KEY', pressed: true });
          }
        });
        document.addEventListener('keyup', function (e) {
          if (e.code === 'Space') {
            post({ type: 'MOCKBIRD_SPACE_KEY', pressed: false });
          }
        });

        document.addEventListener('scroll', positionOverlay, true);
        window.addEventListener('resize', positionOverlay);
        document.addEventListener('dragstart', function (e) {
          if (currentMode === 'edit' || e.shiftKey) e.preventDefault();
        }, true);

        // Atalhos dentro do canvas: desfazer/refazer, Esc e setas para mover.
        let nudgeTimer = null;
        function scheduleEmit() {
          if (nudgeTimer) clearTimeout(nudgeTimer);
          nudgeTimer = setTimeout(function () {
            nudgeTimer = null;
            emitHtmlChanged();
          }, 220);
        }

        document.addEventListener('keydown', function (e) {
          const mod = e.ctrlKey || e.metaKey;
          // Atalhos universais do DevTools (funcionam mesmo com foco dentro do iframe)
          if (e.key === 'F12' || (mod && e.shiftKey && (e.key === 'I' || e.key === 'i' || e.key === 'J' || e.key === 'j'))) {
            e.preventDefault();
            e.stopPropagation();
            post({
              type: 'MOCKBIRD_TOGGLE_DEVTOOLS',
              tab: (e.key === 'J' || e.key === 'j') ? 'console' : undefined
            });
            return;
          }
          if (mod && e.shiftKey && (e.key === 'C' || e.key === 'c')) {
            e.preventDefault();
            e.stopPropagation();
            devtoolsInspectActive = !devtoolsInspectActive;
            document.body.style.cursor = devtoolsInspectActive ? 'crosshair' : '';
            if (!devtoolsInspectActive) devtoolsHoverHighlight(null);
            post({ type: 'MOCKBIRD_DEVTOOLS_INSPECT_SHORTCUT', active: devtoolsInspectActive });
            return;
          }
          if (mod && e.shiftKey && (e.key === 'M' || e.key === 'm')) {
            e.preventDefault();
            e.stopPropagation();
            post({ type: 'MOCKBIRD_DEVTOOLS_TOGGLE_DEVICE' });
            return;
          }

          if (inlineEditing) return;

          if (mod && (e.key === 'z' || e.key === 'Z')) {
            e.preventDefault();
            post({ type: e.shiftKey ? 'MOCKBIRD_REDO' : 'MOCKBIRD_UNDO' });
            return;
          }
          if (mod && (e.key === 'y' || e.key === 'Y')) {
            e.preventDefault();
            post({ type: 'MOCKBIRD_REDO' });
            return;
          }
          if (e.key === 'Escape') {
            if (devtoolsInspectActive) {
              devtoolsInspectActive = false;
              document.body.style.cursor = '';
              devtoolsHoverHighlight(null);
              post({ type: 'MOCKBIRD_DEVTOOLS_INSPECT_SHORTCUT', active: false });
              return;
            }
            if (selectedEls.length) setSelection([]);
            return;
          }
          if (!selectedEls.length || mod) return;

          const step = e.shiftKey ? 10 : 1;
          let dx = 0;
          let dy = 0;
          if (e.key === 'ArrowLeft') dx = -step;
          else if (e.key === 'ArrowRight') dx = step;
          else if (e.key === 'ArrowUp') dy = -step;
          else if (e.key === 'ArrowDown') dy = step;
          else return;

          e.preventDefault();
          selectedEls.forEach(function (el) {
            if (window.getComputedStyle(el).position === 'static') {
              el.style.position = 'relative';
              el.style.left = '0px';
              el.style.top = '0px';
            }
            const left = parseFloat(el.style.left) || 0;
            const top = parseFloat(el.style.top) || 0;
            el.style.left = (left + dx) + 'px';
            el.style.top = (top + dy) + 'px';
          });
          positionOverlay();
          scheduleEmit();
        });

        function getNestedValue(obj, path) {
          if (!obj || !path) return undefined;
          var parts = path.split('.');
          var cur = obj;
          for (var i = 0; i < parts.length; i++) {
            if (cur == null) return undefined;
            cur = cur[parts[i]];
          }
          return cur;
        }

        function evaluateCondition(obj, cond) {
          if (!cond) return true;
          if (cond.indexOf('!=') >= 0) {
            var p = cond.split('!=');
            return String(getNestedValue(obj, p[0].trim())) !== p[1].trim();
          }
          if (cond.indexOf('=') >= 0) {
            var p = cond.split('=');
            return String(getNestedValue(obj, p[0].trim())) === p[1].trim();
          }
          var val = getNestedValue(obj, cond.trim());
          return !!val;
        }

        function applyMockData(data) {
          if (!data || typeof data !== 'object') return;
          window.__MOCK_DATA__ = data;

          // 1. data-mock="caminho"
          document.querySelectorAll('[data-mock]').forEach(function(el) {
            var path = el.getAttribute('data-mock');
            if (!path) return;
            var val = getNestedValue(data, path);
            if (val !== undefined && val !== null) {
              if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {
                el.value = String(val);
              } else {
                el.innerText = String(val);
              }
            }
          });

          // 2. data-mock-show="cond"
          document.querySelectorAll('[data-mock-show]').forEach(function(el) {
            var cond = el.getAttribute('data-mock-show');
            var ok = evaluateCondition(data, cond);
            el.style.display = ok ? '' : 'none';
          });

          // 3. data-mock-hide="cond"
          document.querySelectorAll('[data-mock-hide]').forEach(function(el) {
            var cond = el.getAttribute('data-mock-hide');
            var ok = evaluateCondition(data, cond);
            el.style.display = ok ? 'none' : '';
          });

          // 4. data-mock-list="itens"
          document.querySelectorAll('[data-mock-list]').forEach(function(container) {
            var listKey = container.getAttribute('data-mock-list');
            var items = getNestedValue(data, listKey);
            if (!Array.isArray(items)) return;

            if (!container._mockTemplate) {
              var firstChild = container.firstElementChild;
              if (!firstChild) return;
              container._mockTemplate = firstChild.cloneNode(true);
            }

            container.innerHTML = '';
            if (items.length === 0) return;

            items.forEach(function(item) {
              var clone = container._mockTemplate.cloneNode(true);
              if (typeof item === 'object' && item !== null) {
                clone.querySelectorAll('[data-mock-item]').forEach(function(itemEl) {
                  var prop = itemEl.getAttribute('data-mock-item');
                  var val = item[prop];
                  if (val !== undefined && val !== null) itemEl.innerText = String(val);
                });
              } else {
                clone.innerText = String(item);
              }
              container.appendChild(clone);
            });
          });
        }

        // Mensagens do editor
        window.addEventListener('message', function (ev) {
          if (!ev.data) return;

          if (ev.data.type === 'MOCKBIRD_SET_THEME') {
            var theme = ev.data.theme || 'dark';
            document.documentElement.setAttribute('data-theme', theme);
            document.documentElement.style.colorScheme = theme;
            if (theme === 'dark') {
              document.documentElement.classList.add('dark');
              if (document.body) document.body.classList.add('dark');
            } else {
              document.documentElement.classList.remove('dark');
              if (document.body) document.body.classList.remove('dark');
            }
            if (ev.data.tokens) {
              var themeTokens = ev.data.tokens;
              var dynamicStyle = document.getElementById('mockbird-dynamic-tokens');
              if (!dynamicStyle) {
                dynamicStyle = document.createElement('style');
                dynamicStyle.id = 'mockbird-dynamic-tokens';
                document.head.appendChild(dynamicStyle);
              }
              var cssRules = Object.keys(themeTokens).map(function (k) {
                return '--' + k + ': ' + themeTokens[k] + ';';
              }).join(' ');
              dynamicStyle.textContent = ':root, [data-theme="' + theme + '"], html, body { ' + cssRules + ' }';
            }
            positionOverlay();
            return;
          }

          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_EVAL') {
            try {
              var evalRes = (0, eval)(ev.data.code);
              post({ type: 'MOCKBIRD_DEVTOOLS_CONSOLE', level: 'info', text: devtoolsText(evalRes) });
            } catch (err) {
              post({ type: 'MOCKBIRD_DEVTOOLS_CONSOLE', level: 'error', text: devtoolsText(err) });
            }
            return;
          }

          if (ev.data.type === 'MOCKBIRD_APPLY_SCENARIO') {
            applyMockData(ev.data.data);
            positionOverlay();
            return;
          }

          if (ev.data.type === 'MOCKBIRD_SELECT_BY_MB_ID') {
            var targetMbId = ev.data.mbId;
            var elToSelect = document.querySelector('[data-mb-id="' + targetMbId + '"]') || document.getElementById(targetMbId);
            if (elToSelect) selectElement(elToSelect);
            return;
          }

          if (ev.data.type === 'MOCKBIRD_TOGGLE_VISIBILITY') {
            var targetToggleId = ev.data.mbId;
            var elToToggle = document.querySelector('[data-mb-id="' + targetToggleId + '"]') || document.getElementById(targetToggleId);
            if (elToToggle) {
              elToToggle.style.display = elToToggle.style.display === 'none' ? '' : 'none';
              emitHtmlChanged();
              positionOverlay();
            }
            return;
          }

          if (ev.data.type === 'MOCKBIRD_UPDATE_ATTRIBUTES') {
            var attrs = ev.data.attributes || {};
            if (selectedEl) {
              Object.keys(attrs).forEach(function (k) {
                var val = attrs[k];
                if (val !== null && val !== undefined && val !== false) {
                  selectedEl.setAttribute(k, String(val));
                } else {
                  selectedEl.removeAttribute(k);
                }
              });
              emitHtmlChanged();
              positionOverlay();
              postSelection();
            }
            return;
          }

          if (ev.data.type === 'MOCKBIRD_SET_MODE') {
            applyMode(ev.data.mode);
            return;
          }

          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_REQUEST_DOM') { post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() }); return; }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_REQUEST_STYLES') { devtoolsStyles(ev.data.nodeId); return; }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_UPDATE_STYLE') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target) {
              if (ev.data.value === null || ev.data.value === undefined || ev.data.value === '') {
                target.style.removeProperty(ev.data.property);
              } else {
                target.style.setProperty(ev.data.property, String(ev.data.value));
              }
              positionOverlay();
              emitHtmlChanged();
              devtoolsStyles(ev.data.nodeId);
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_UPDATE_CLASSES') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target) {
              if (ev.data.className) {
                target.setAttribute('class', ev.data.className);
              } else {
                target.removeAttribute('class');
              }
              positionOverlay();
              emitHtmlChanged();
              devtoolsStyles(ev.data.nodeId);
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_UPDATE_ATTRIBUTE') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target) {
              if (ev.data.value === null || ev.data.value === undefined) {
                target.removeAttribute(ev.data.name);
              } else {
                target.setAttribute(ev.data.name, String(ev.data.value));
              }
              positionOverlay();
              emitHtmlChanged();
              post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_UPDATE_TEXT') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target) {
              var replaced = false;
              Array.prototype.forEach.call(target.childNodes || [], function (child) {
                if (!replaced && child.nodeType === 3 && (child.nodeValue || '').trim()) {
                  child.nodeValue = String(ev.data.text || '');
                  replaced = true;
                }
              });
              if (!replaced) {
                if (target.children.length === 0) {
                  target.textContent = String(ev.data.text || '');
                } else {
                  target.insertBefore(document.createTextNode(String(ev.data.text || '')), target.firstChild);
                }
              }
              positionOverlay();
              emitHtmlChanged();
              post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_EDIT_OUTER_HTML') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target && target !== document.documentElement && target !== document.head) {
              if (target === document.body) {
                var rootContainer = document.getElementById('mockbird-root') || document.body;
                rootContainer.innerHTML = String(ev.data.html || '');
                positionOverlay();
                emitHtmlChanged();
                post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
              } else {
                var temp = document.createElement('div');
                temp.innerHTML = String(ev.data.html || '').trim();
                var replacement = temp.firstElementChild;
                if (replacement) {
                  target.replaceWith(replacement);
                  devtoolsSelectedNode = replacement;
                  var newId = devtoolsNodeId(replacement);
                  positionOverlay();
                  emitHtmlChanged();
                  post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
                  post({ type: 'MOCKBIRD_DEVTOOLS_INSPECT_PICKED', devtoolsNodeId: newId });
                  devtoolsStyles(newId);
                }
              }
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_REQUEST_OUTER_HTML') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target) {
              var clone = target.cloneNode(true);
              if (clone.classList) clone.classList.remove('mb-selected', 'mb-hover', 'mb-editing');
              if (clone.querySelectorAll) {
                clone.querySelectorAll('#mb-overlay, #mb-drop-marker, #mb-devtools-hover-box').forEach(function (n) { n.remove(); });
                clone.querySelectorAll('.mb-selected, .mb-hover, .mb-editing').forEach(function (n) {
                  n.classList.remove('mb-selected', 'mb-hover', 'mb-editing');
                });
              }
              var htmlOut = (target === document.body && document.getElementById('mockbird-root'))
                ? document.getElementById('mockbird-root').innerHTML.trim()
                : clone.outerHTML;
              post({
                type: 'MOCKBIRD_DEVTOOLS_NODE_OUTER_HTML',
                nodeId: ev.data.nodeId,
                html: htmlOut,
                mode: ev.data.mode || 'edit'
              });
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_DELETE_NODE') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target && target !== document.documentElement && target !== document.head && target !== document.body && target.id !== 'mockbird-root') {
              var parent = target.parentElement;
              target.remove();
              if (selectedEl === target) setSelection([]);
              positionOverlay();
              emitHtmlChanged();
              post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
              if (parent) {
                var parentId = devtoolsNodeId(parent.id === 'mockbird-root' ? document.body : parent);
                devtoolsStyles(parentId);
              }
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_DUPLICATE_NODE') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target && target !== document.documentElement && target !== document.head && target !== document.body && target.id !== 'mockbird-root') {
              var clone = target.cloneNode(true);
              if (clone.classList) clone.classList.remove('mb-selected', 'mb-hover', 'mb-editing');
              target.after(clone);
              positionOverlay();
              emitHtmlChanged();
              post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_TOGGLE_HIDE_NODE') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target && target.style) {
              target.style.visibility = target.style.visibility === 'hidden' ? '' : 'hidden';
              positionOverlay();
              emitHtmlChanged();
              devtoolsStyles(ev.data.nodeId);
              post({ type: 'MOCKBIRD_DEVTOOLS_DOM_TREE', nodes: devtoolsDom() });
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_SELECT_NODE') {
            var target = findNodeByDevtoolsId(ev.data.nodeId);
            if (target) {
              devtoolsSelectedNode = target;
              if (target !== document.body && target !== document.documentElement && target !== document.head) {
                selectElement(target);
              }
              try { target.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' }); } catch (e) {}
              devtoolsHoverHighlight(ev.data.nodeId);
              setTimeout(function () { devtoolsHoverHighlight(null); }, 1200);
              devtoolsStyles(ev.data.nodeId);
            }
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_HOVER_NODE') {
            devtoolsHoverHighlight(ev.data.nodeId);
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_INSPECT_MODE') {
            devtoolsInspectActive = Boolean(ev.data.active);
            document.body.style.cursor = devtoolsInspectActive ? 'crosshair' : '';
            if (!devtoolsInspectActive) devtoolsHoverHighlight(null);
            return;
          }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_SET_THROTTLE') { devtoolsThrottle = ev.data.profile === 'slow3g' || ev.data.profile === '4g' ? ev.data.profile : 'off'; return; }
          if (ev.data.type === 'MOCKBIRD_DEVTOOLS_CLEAR') {
            if (devtoolsInstalled && devtoolsOriginals) { ['log', 'warn', 'error', 'info'].forEach(function (level) { console[level] = devtoolsOriginals.console[level]; }); window.fetch = devtoolsOriginals.fetch; window.XMLHttpRequest = devtoolsOriginals.xhr; window.onerror = devtoolsOriginals.onerror; window.onunhandledrejection = devtoolsOriginals.rejection; devtoolsInstalled = false; }
            return;
          }

          if (ev.data.type === 'MOCKBIRD_REQUEST_OUTER_HTML') {
            if (selectedEl) {
              const clone = selectedEl.cloneNode(true);
              clone.classList.remove('mb-selected', 'mb-hover', 'mb-editing');
              clone.removeAttribute('contenteditable');
              post({ type: 'MOCKBIRD_OUTER_HTML_RESPONSE', html: clone.outerHTML });
            }
            return;
          }

          if (ev.data.type === 'MOCKBIRD_DESELECT_ALL') {
            setSelection([]);
            return;
          }

          if (ev.data.type === 'MOCKBIRD_PATCH_ELEMENT') {
            const newSnippet = (ev.data.html || '').trim();
            const targetMbId = ev.data.mbId;
            const targetSel = ev.data.selector;
            let target = selectedEl;
            if (!target && targetMbId) {
              target = document.querySelector('[data-mb-id="' + targetMbId + '"]') || document.getElementById(targetMbId);
            }
            if (!target && targetSel) {
              try { target = document.querySelector(targetSel); } catch (err) {}
            }
            if (target && newSnippet) {
              const temp = document.createElement('div');
              temp.innerHTML = newSnippet;
              const newEl = temp.firstElementChild || temp;
              target.replaceWith(newEl);
              emitHtmlChanged();
              selectElement(newEl);
            } else if (!target && newSnippet) {
              // Fallback de segurança: se o alvo cirúrgico não foi localizado no DOM
              // mas a tela contém o placeholder inicial (root-hero / mockbird-hero), substitui o hero
              const hero = document.querySelector('[data-mb-id="root-hero"]') || document.querySelector('.mockbird-hero');
              if (hero) {
                const temp = document.createElement('div');
                temp.innerHTML = newSnippet;
                const newEl = temp.firstElementChild || temp;
                hero.replaceWith(newEl);
                emitHtmlChanged();
              }
            }
            return;
          }

          if (!selectedEls.length) return;

          if (ev.data.type === 'MOCKBIRD_UPDATE_ELEMENT') {
            const patch = ev.data.patch || {};
            selectedEls.forEach(function (el) {
              if (patch.text !== undefined && el.children.length === 0) el.innerText = patch.text;
              if (patch.bg) el.style.backgroundColor = patch.bg;
              if (patch.color) el.style.color = patch.color;
              if (patch.borderRadius) el.style.borderRadius = patch.borderRadius;
              if (patch.padding) el.style.padding = patch.padding;
            });
            positionOverlay();
            emitHtmlChanged();
          } else if (ev.data.type === 'MOCKBIRD_MOVE_UP') {
            selectedEls.slice().forEach(function (el) {
              const prev = el.previousElementSibling;
              if (prev) prev.before(el);
            });
            emitHtmlChanged();
            positionOverlay();
          } else if (ev.data.type === 'MOCKBIRD_MOVE_DOWN') {
            selectedEls.slice().reverse().forEach(function (el) {
              const next = el.nextElementSibling;
              if (next) next.after(el);
            });
            emitHtmlChanged();
            positionOverlay();
          } else if (ev.data.type === 'MOCKBIRD_DUPLICATE') {
            const clones = [];
            selectedEls.forEach(function (el) {
              const clone = el.cloneNode(true);
              clone.classList.remove('mb-selected', 'mb-hover', 'mb-editing');
              clone.removeAttribute('contenteditable');
              if (clone.hasAttribute('data-mb-id')) {
                clone.setAttribute('data-mb-id', clone.getAttribute('data-mb-id') + '-copy');
              }
              el.after(clone);
              clones.push(clone);
            });
            emitHtmlChanged();
            setSelection(clones);
          } else if (ev.data.type === 'MOCKBIRD_DELETE') {
            selectedEls.slice().forEach(function (el) { el.remove(); });
            selectedEls = [];
            selectedEl = null;
            emitHtmlChanged();
            setSelection([]);
          }
        });

        function boot() {
          ensureOverlay();
          // O canvas abre como mock navegável; o editor envia o modo real no load.
          applyMode('interactive');
        }

        // Fallback nativo de window.Mock para telas criadas no Mockbird v2 (ou via IA/MCP)
        // que utilizam Mock.registerActions, Mock.toast, Mock.go, Mock.overlay, Mock.close,
        // Mock.state ou data-action="tela.acao" sem terem o mock.js do corpus v1 embutido.
        if (!window.Mock) {
          var __mbFallbackActions = new Map();
          var __mbFallbackStack = [];
          var __mbFallbackStore = (function () {
            try {
              if (window.name && window.name.indexOf('__MB_STATE__:') === 0) {
                return JSON.parse(window.name.slice(13)) || {};
              }
            } catch (e) {}
            return {};
          })();
          function __mbSaveFallbackStore() {
            try { window.name = '__MB_STATE__:' + JSON.stringify(__mbFallbackStore); } catch (e) {}
          }
          window.Mock = {
            __isFallback: true,
            toast: function (message) {
              if (message) post({ type: 'MOCKBIRD_TOAST', message: String(message) });
            },
            go: function (file) {
              if (file) post({ type: 'MOCKBIRD_NAVIGATE', target: String(file), external: false });
            },
            state: {
              get: function (key) {
                var k = 'mock.' + key;
                try { return JSON.parse(sessionStorage.getItem(k) || 'null'); } catch (e) {
                  return Object.prototype.hasOwnProperty.call(__mbFallbackStore, k) ? JSON.parse(__mbFallbackStore[k]) : null;
                }
              },
              set: function (key, val) {
                var k = 'mock.' + key;
                var s = JSON.stringify(val);
                try { sessionStorage.setItem(k, s); } catch (e) {
                  __mbFallbackStore[k] = s;
                  __mbSaveFallbackStore();
                }
              },
              clear: function () {
                __mbFallbackStore = {};
                __mbSaveFallbackStore();
              }
            },
            registerActions: function (ns, map) {
              if (typeof ns !== 'string' || !map || typeof map !== 'object') return;
              var cur = __mbFallbackActions.get(ns) || {};
              Object.keys(map).forEach(function (k) {
                if (typeof map[k] === 'function') cur[k] = map[k];
              });
              __mbFallbackActions.set(ns, cur);
            },
            loadActions: function () { return Promise.resolve(true); },
            overlay: function (url) {
              var cleanId = String(url || '').replace(/^#/, '');
              var el = cleanId ? (document.getElementById(cleanId) || document.querySelector('[data-mb-id="' + cleanId + '"]')) : null;
              if (el) {
                el.hidden = false;
                el.style.display = 'flex';
                el.classList.remove('hidden');
                __mbFallbackStack.push(el);
                return Promise.resolve(el);
              }
              return Promise.resolve(null);
            },
            close: function () {
              var top = __mbFallbackStack.pop();
              if (top) {
                top.style.display = 'none';
                top.hidden = true;
              }
            }
          };
          document.addEventListener('click', function (ev) {
            if (!window.Mock || !window.Mock.__isFallback || currentMode === 'edit') return;
            var actEl = ev.target && ev.target.closest ? ev.target.closest('[data-action]') : null;
            if (!actEl) return;
            var name = actEl.getAttribute('data-action') || '';
            var dot = name.indexOf('.');
            var map = dot > 0 ? __mbFallbackActions.get(name.slice(0, dot)) : null;
            var fn = map ? map[name.slice(dot + 1)] : null;
            if (typeof fn === 'function') fn(ev, actEl);
          });
        }

        if (document.readyState === 'loading') {
          document.addEventListener('DOMContentLoaded', boot);
        } else {
          boot();
        }
      </script>
      <style id="mockbird-runtime-style">
        :root {
          \${cssVars}
        }
        body:not(.mb-interactive) .mb-hover {
          outline: 1px dashed #5e6ad2 !important;
          outline-offset: 1px;
          cursor: pointer;
        }
        body:not(.mb-interactive) [contenteditable] {
          outline: none !important;
          cursor: text !important;
          user-select: text !important;
        }
        body.mb-interactive a[href],
        body.mb-interactive [data-go] {
          cursor: pointer;
        }
        body.mb-dragging, body.mb-dragging * {
          cursor: grabbing !important;
        }
        #mb-overlay {
          position: absolute;
          left: 0;
          top: 0;
          z-index: 2147483000;
          pointer-events: none;
          display: none;
        }
        #mb-overlay .mb-box {
          position: absolute;
          box-sizing: border-box;
          border: 1.5px solid #6366f1;
          box-shadow: 0 0 0 1px rgba(99, 102, 241, 0.35), 0 0 0 4px rgba(99, 102, 241, 0.12);
          border-radius: 2px;
        }
        #mb-overlay .mb-box-primary {
          border: 2px solid #818cf8;
        }
        #mb-overlay .mb-handle {
          position: absolute;
          width: 10px;
          height: 10px;
          background: #ffffff;
          border: 2px solid #5e6ad2;
          border-radius: 3px;
          box-sizing: border-box;
          pointer-events: auto;
        }
        #mb-overlay .mb-handle[data-dir="nw"] { left: -6px; top: -6px; cursor: nwse-resize; }
        #mb-overlay .mb-handle[data-dir="n"] { left: 50%; top: -6px; margin-left: -5px; cursor: ns-resize; }
        #mb-overlay .mb-handle[data-dir="ne"] { right: -6px; top: -6px; cursor: nesw-resize; }
        #mb-overlay .mb-handle[data-dir="e"] { right: -6px; top: 50%; margin-top: -5px; cursor: ew-resize; }
        #mb-overlay .mb-handle[data-dir="se"] { right: -6px; bottom: -6px; cursor: nwse-resize; }
        #mb-overlay .mb-handle[data-dir="s"] { left: 50%; bottom: -6px; margin-left: -5px; cursor: ns-resize; }
        #mb-overlay .mb-handle[data-dir="sw"] { left: -6px; bottom: -6px; cursor: nesw-resize; }
        #mb-overlay .mb-handle[data-dir="w"] { left: -6px; top: 50%; margin-top: -5px; cursor: ew-resize; }
        #mb-drop-marker {
          position: absolute;
          z-index: 2147483000;
          background: #5e6ad2;
          border-radius: 2px;
          pointer-events: none;
          box-shadow: 0 0 0 1px rgba(94, 106, 210, 0.5);
          display: none;
        }
      </style>
`;

/**
 * Aplica o tema (data-theme, class="dark" e color-scheme) na tag <html>.
 */
export function applyThemeToHtml(html: string, theme: 'light' | 'dark' = 'dark'): string {
  if (!html) return html;
  const isDark = theme === 'dark';
  const htmlTagRegex = /<html\b([^>]*)>/i;
  const match = html.match(htmlTagRegex);

  if (!match) return html;

  let attrs = match[1] || '';

  // 1. data-theme
  if (/data-theme\s*=\s*["'][^"']*["']/i.test(attrs)) {
    attrs = attrs.replace(/data-theme\s*=\s*["'][^"']*["']/i, `data-theme="${theme}"`);
  } else {
    attrs = `${attrs} data-theme="${theme}"`;
  }

  // 2. class="...": adiciona ou remove 'dark'
  if (/class\s*=\s*["']([^"']*)["']/i.test(attrs)) {
    attrs = attrs.replace(/class\s*=\s*["']([^"']*)["']/i, (_all, classes) => {
      const classList = classes.split(/\s+/).filter(Boolean).filter((c: string) => c !== 'dark');
      if (isDark) classList.push('dark');
      return `class="${classList.join(' ')}"`;
    });
  } else if (isDark) {
    attrs = `${attrs} class="dark"`;
  }

  // 3. style="...": atualiza ou adiciona color-scheme
  if (/style\s*=\s*["']([^"']*)["']/i.test(attrs)) {
    attrs = attrs.replace(/style\s*=\s*["']([^"']*)["']/i, (_all, styles) => {
      const cleaned = styles.replace(/color-scheme\s*:\s*(?:light|dark)\s*;?/gi, '').trim();
      return `style="color-scheme: ${theme}; ${cleaned}"`;
    });
  } else {
    attrs = `${attrs} style="color-scheme: ${theme};"`;
  }

  return html.replace(htmlTagRegex, `<html${attrs}>`);
}

/**
 * Monta o documento do canvas com o runtime de seleção/edição embutido.
 */
export function buildCanvasDoc(
  html: string,
  tokens: CanvasDocTokens,
  theme: 'light' | 'dark' = 'dark',
  extraCss?: string,
  extraJs?: string
): string {
  const cssVars = Object.entries(tokens)
    .map(([k, v]) => `--${k}: ${v};`)
    .join('\n');

  const runtime = CANVAS_RUNTIME.replace('${cssVars}', () => cssVars);

  const raw = applyThemeToHtml((html || '').trim(), theme);
  const isV1Corpus =
    raw.includes('name="mockbird-v1-file"') ||
    raw.includes("name='mockbird-v1-file'") ||
    raw.includes('/* mockbird:config-driven:v2 */');
  const tailwindScript = isV1Corpus
    ? ''
    : '<script id="mockbird-tailwind-config">window.tailwind = { config: { darkMode: "class" } };</script><script id="mockbird-tailwind-script" src="https://cdn.tailwindcss.com"></script>';
  const cssTag = extraCss && extraCss.trim() ? `<style id="mockbird-screen-css">\n${extraCss}\n</style>` : '';
  const jsTag = extraJs && extraJs.trim() ? `<script id="mockbird-screen-js">\n${extraJs}\n</script>` : '';

  if (raw.toLowerCase().includes('<!doctype') || raw.toLowerCase().includes('<html')) {
    let doc = raw;
    if (doc.includes('</head>')) {
      doc = doc.replace('</head>', () => `${tailwindScript}${runtime}${cssTag}</head>`);
    } else if (doc.includes('</body>')) {
      doc = doc.replace('</body>', () => `${tailwindScript}${runtime}${cssTag}</body>`);
    } else {
      doc = `${doc}\n${tailwindScript}${runtime}${cssTag}`;
    }
    if (jsTag) {
      if (doc.includes('</body>')) {
        doc = doc.replace('</body>', () => `${jsTag}</body>`);
      } else {
        doc = `${doc}\n${jsTag}`;
      }
    }
    return doc;
  }

  const isDark = theme === 'dark';
  return `
      <!doctype html>
      <html lang="pt-BR" data-theme="${theme}" class="${isDark ? 'dark' : ''}" style="color-scheme: ${theme};">
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          ${tailwindScript}
          ${runtime}
          <style>
            body {
              margin: 0;
              padding: 0;
              min-height: 100vh;
              background-color: var(--color-bg, ${isDark ? '#09090b' : '#ffffff'});
              color: var(--color-text, ${isDark ? '#f4f4f5' : '#0f172a'});
              font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
              user-select: none;
            }
          </style>
          ${cssTag}
        </head>
        <body>
          <div id="mockbird-root" style="width: 100%; min-height: 100vh;">
            ${raw || '<div class="min-h-screen flex items-center justify-center text-slate-500 font-mono text-xs">Tela vazia</div>'}
          </div>
          ${jsTag}
        </body>
      </html>
    `;
}
