# Divisão da tela do dossiê entre o Produto (Prumo) e o Frontend (Lume)

Pela especificação do Traço (`docs/design/componentes.md#dossie`, e31dc2f) e pelo `CONTRATO_DOSSIE.md`. Regra: o Produto escreve **módulos novos** em `interface/` (e os testes `.cjs` deles); o Lume só **liga** esses módulos nos arquivos compartilhados. Nenhum arquivo compartilhado é editado pelo Produto.

## O que já é do Lume e continua dele

- Tipo de enunciado (`redacao-classificar`) e justificativa sem documento (`redacao-justificar`) no painel da afirmação (`redacao.js`).
- O fluxo do editor, o aviso de origem divergente e a marca «Protegido até alguém conferir».
- Os arquivos compartilhados: `index.html`, `app.js`, `redacao.js`, `caderno.js`, `apuracao.js`, `documentos.js`, `diligencias.js`, `i18n_en.js`, `style.css`, `componentes_o3.css`, `rotas_estaticas.py`.

## O que o Produto escreve (arquivos novos)

| Módulo | O que faz | Rotas |
|---|---|---|
| `interface/dossie.js` | o núcleo `window.Dossie` (rotas, papéis, datas, pedaços comuns) e o diálogo «Dossiê de verificação» (duas versões, linha de resumo, «Último: …») | `dossie-resumo`, `dossie-geracoes`, `dossie-entregas` |
| `interface/dossie_publicacao.js` | «Registrar a publicação», o cartão da publicação (vínculos, fora da publicação, aviso de texto que mudou) e «Registrar correção» | `publicacao-listar`, `-ver`, `-registrar`, `-corrigir` |
| `interface/dossie_origem.js` | o campo «Origem» do documento (quatro tipos), a sugestão do TSV de downloads e a correção (sem oferecer retirar a fonte protegida) | `origem-listar`, `origem-registrar` |
| `interface/dossie_ocr.js` | «Conferi este trecho no original» e a marca «Conferido no original por X em dd/mm» (modo local pede «Seu nome») | `ocr-listar`, `ocr-conferir` |
| `interface/dossie_outro_lado.js` | o bloco «Outro lado» da afirmação: ligar um contato, registrar canal, resposta literal ou resumo, «Sem resposta até», uso na matéria; «Sem registro de busca do outro lado.» | `outro-lado-listar`, `outro-lado-registrar` (e `diligencias-criar` tipo `outro_lado`) |
| `interface/dossie_gerar.js` | «Gerar» da versão interna, «Montando o dossiê…», «Baixar PDF» e «Baixar pacote (ZIP)», os SHA-256, a lista de gerações, o erro de hash e «Tentar de novo» | `dossie-gerar-interno`, `dossie-geracoes`, `dossie-baixar` |
| `interface/dossie_entrega.js` | a versão de entrega: «Para quem vai», bloqueio com «Justificar», uma linha por afirmação de fonte protegida com «Incluir o hash na entrega», «Revisar as tarjas» (desfazer com motivo, marcar termo), geração e download | `dossie-tarjas`, `dossie-tarja`, `dossie-gerar-entrega`, `dossie-entregas`, `dossie-baixar-entrega` |
| `interface/dossie.css` | os estilos dos módulos acima, só com os tokens (`tokens.css`) | — |
| `interface/dossie_en.js` | as frases em inglês dos módulos (`window.VLADO_I18N_EN_DOSSIE = {textos: {…}}`) | — |
| `testes/gerar_fixtures_dossie.py` e `testes/fixtures/dossie/*.json` | as respostas reais das rotas (como o `gerar_fixtures_lai.py`) | — |
| `testes/dossie_*.cjs` | um teste por tela, em pt e en, contra as fixtures | — |

## Os ganchos nos arquivos do Lume (a interface que o Produto promete)

Todos devolvem um elemento do DOM (ou `null` quando o papel não alcança a rota); quem chama só o anexa. O módulo decide o papel por `Sessao.pode(operacao)`. Nada nos módulos depende de um arquivo compartilhado além de `api`, `element`, `Sessao` e `I18N`.

1. **`index.html`**: `dossie.css` e, depois de `lai_recurso.js`, `dossie.js`, `dossie_publicacao.js`, `dossie_origem.js`, `dossie_ocr.js`, `dossie_outro_lado.js`, `dossie_gerar.js`, `dossie_entrega.js`. **`rotas_estaticas.py`**: as mesmas entradas (o Produto não toca neste arquivo). **`i18n`**: juntar `window.VLADO_I18N_EN_DOSSIE.textos` ao dicionário inglês quando o idioma for `en` (por exemplo, ao final de `i18n_en.js`, ou o carregamento de `dossie_en.js` junto dele: a escolha é do Lume).
2. **«Exportar» da nota do texto (`caderno.js`) e «Exportar apuração» (`apuracao.js`)**: a entrada «Dossiê de verificação» chama `Dossie.abrir({caso, textoId})` (o `textoId` pode faltar em «Exportar apuração»: o diálogo oferece a escolha). Não substitui `caderno-exportar`.
3. **Nota do texto (`redacao.js`)**: ao lado do contador «3 a revisar», `await Dossie.pilula({caso, textoId})` (a pílula «5 incompletas para o dossiê»; devolve `null` sem incompletas). Clicar abre a lista, e escolher uma afirmação dispara o evento `dossie-ir-afirmacao` com `{identificador}` (o Lume rola até ela). Também o botão `Dossie.botaoPublicacao({caso, textoId, aoMudar})` («Registrar a publicação»; depois, «Publicação registrada em 25/11 · Registrar correção»).
4. **Painel da afirmação (`redacao.js`)**: abaixo do bloco que o Lume já fez, `Dossie.blocoOutroLado({caso, afirmacao})` («Outro lado») e, em cada cartão de evidência, `Dossie.botaoOcr({caso, evidencia})` (a conferência do OCR).
5. **Documentos (`documentos.js`)**: no cartão do documento, `Dossie.campoOrigem({caso, documento})` («Origem»: «Origem não registrada» quando falta).
6. **Pedidos e prazos (`diligencias.js`)**: o tipo «Outro lado» no formulário de nova diligência, e, no cartão de uma diligência desse tipo, `Dossie.registroOutroLado({caso, diligencia})`.
7. **Datas**: o Produto usa as de `window.Lai` (`dataHoraFuso`, `diaSemana`) se existirem. O Lume expõe as que precisar (`Lai.dataHoraFuso`, `Lai.dataBr`).

## Dois pontos abertos

- **A página é OCR?** A tela não tem hoje como saber, antes de a pessoa conferir, se a página de uma evidência veio de OCR (só o modelo do dossiê sabe: `texto_da_pagina.origem`). O Produto acrescenta ao servidor, em `dossie-resumo`, a lista `ocr_pendentes[]` por afirmação (`documento_id`, `pagina_pdf`, `trecho`, se já conferido), e `botaoOcr` aparece só para elas. O Lume não precisa de nada.
- **Origem por lote.** A especificação fala do campo «Origem» por lote no cadastro; o servidor registra por **documento** (um registro por documento). O Produto faz por documento e, no cadastro de vários arquivos, uma ação «Aplicar a todos os documentos do lote» que chama `origem-registrar` uma vez por documento. O Lume decide se quer o gancho no cadastro, depois do primeiro passo.

## Ordem de entrega

1. `dossie.js` + `dossie_gerar.js` (diálogo, interno, baixar) e as fixtures. 2. `dossie_publicacao.js`. 3. `dossie_entrega.js` (tarjas e entrega). 4. `dossie_origem.js`, `dossie_ocr.js`, `dossie_outro_lado.js`. Cada passo é um commit, com o teste, e o Produto avisa o Lume a cada um com os ganchos prontos.
