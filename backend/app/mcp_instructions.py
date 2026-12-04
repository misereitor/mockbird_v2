"""Manual enxuto do MCP Mockbird, entregue no handshake (`server_info.instructions`).

O texto vai no contexto do modelo a cada sessão, por isso é curto e imperativo. Cada
regra abaixo corresponde a uma armadilha que custou uma sessão de agente (ver
`docs/plano-arquitetura-mockbird-v2.md` §4.3). Nenhuma regra descreve um
comportamento que as ferramentas não tenham: escape vem de `app.html_escape`,
literalidade de `replace` de `app.html_ops`, `js_scope` de `app.js_scope_lint`,
o guard de partials e o `ensure_mb_ids` de `app.routes_mcp`.

Módulo puro: sem banco, sem FastAPI, sem navegador, sem efeito colateral no import.
"""

MCP_SERVER_INSTRUCTIONS: str = """Manual do Mockbird MCP — siga estas regras antes de editar; cada uma já custou uma sessão.
1. ESCOPO JS: código adicionado deve viver dentro do MESMO IIFE dos helpers do documento. Um bloco novo no escopo global não enxerga $, $$, toast nem os helpers do runtime (ReferenceError que a captura de tela não mostra). Confirme com diagnose_screen, campo js_scope.
2. ESCAPE: para exibir <script> como texto use &#60;script&#62;. Um <script> literal em conteúdo textual é executado pelo navegador. set_code_snippet faz esse escape sozinho; edit_screen_html também normaliza snippets textuais em toda chamada, então um <pre> com <script> literal é escapado lá também.
3. PARTIALS: HTML entre <!-- PARTIAL:x --> e <!-- /PARTIAL:x --> (e o formato legado <!-- component:x --> / <!-- /component:x -->) pertence ao componente x; edite-o com set_component_source. edit_screen_html e update_screen_html recusam com HTTP 409 qualquer escrita que mudaria o corpo de um partial, salvo allow_component_edit=true. edit_screen_html recusa antes, quando uma op toca o span do partial; update_screen_html só recusa se o corpo mudou de verdade — reescrever o documento inteiro com os corpos dos partials idênticos é permitido.
4. SELECT: a ação input não define o value de um <select> (só aceita input/textarea/contenteditable); use click na <option> desejada, que exige a option visível — num select fechado prefira um listbox (size) ou confirme o value com eval_in_page.
5. EDIÇÃO: prefira edit_screen_html a update_screen_html — ops ancoradas, transacionais, e a resposta traz só o diff. `replace` é literal: $&, $$ e $1 no texto de substituição não são interpretados.
6. DIAGNÓSTICO: prefira eval_in_page a injetar scripts de sondagem; nada é persistido na tela. É somente-leitura para o registro, mas NÃO é isolado de rede.
7. LEITURA: prefira get_screen(fields=[...]) e grep_screen a baixar o documento inteiro para inspecionar.
8. TELAS NOVAS: telas criadas ou copiadas depois de uma propagação de componente consomem a cópia antiga do partial até a próxima propagação; validate_screen reporta component_out_of_sync.
9. IDs DUPLICADOS: agrupe todas as operações de id de um bundle em UMA chamada edit_screen_html, porque o gate roda no estado final e uma chamada intermediária com id repetido devolve 422; ensure_mb_ids é true por padrão e injeta/renomeia duplicados de data-mb-id (use ensure_mb_ids: false para desligar).
10. CONSULTAS BARATAS: não precisam de navegador — cada chamada que renderiza abre um Chromium novo; para texto ou linha use grep_screen.
11. VERIFICAÇÃO: para conferir uma edição leia de volta com grep_screen, eval_in_page ou render_screen_state, em vez de baixar o documento para conferir."""
