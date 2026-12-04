'use strict';
// Evidence boards (Core routes, CONTRATO_EVIDENCIA §5.2–5.3): hypotheses in three columns
// (supports, contradicts, missing) and a vertical timeline filtered by date type. Every
// evidence shows its locator and opens the original through the existing hash-checked routes
// (achados-original / caderno-original) and window.abrirOriginal. All source text enters as
// text nodes marked translate="no"; the boards only organise, they never judge.
// window.Quadros also offers the tab strip and helpers to analise.js (comparator, tables, map).
window.Quadros = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const dado = (tag, texto, classe) => { const no = element(tag, texto, classe); no.setAttribute('translate', 'no'); return no; };
  const botao = (rotulo, classe = 'secondary') => { const b = element('button', rotulo, classe); b.type = 'button'; return b; };
  const SUPORTE = {nao_revisado: 'Suporte não revisado', sustentado: 'Sustentado', parcial: 'Suporte parcial',
    nao_sustentado: 'Não sustentado', ilegivel: 'Ilegível'};
  const NATUREZA = {declaracao_documental: 'Declaração documental', alegacao_atribuida: 'Alegação atribuída',
    inferencia: 'Inferência', pendencia: 'Pendência'};
  const SITUACAO = {em_aberto: 'Em aberto', sustentada: 'Sustentada', contrariada: 'Contrariada',
    inconclusiva: 'Inconclusiva', descartada: 'Descartada'};
  const caso = () => window.contextoCaso?.() || '';

  // Loading, empty and error states share one element so a screen reader hears each change.
  // With estados.js (W11): esqueleto for waiting, block with what the thing is and an action for empty, three-part block for errors.
  // `extra`: {titulo, acao: {rotulo, aoClicar}} for empty; {titulo, acoes} for errors.
  function estado(alvo, tipo, texto, extra = {}) {
    const E = window.Estados;
    let bloco;
    if (E && tipo === 'carregando') { E.esqueleto(alvo, {rotulo: texto}); return alvo.firstChild; }
    if (E && tipo === 'vazio') bloco = E.vazio(alvo, {titulo: extra.titulo, texto, acao: extra.acao});
    else if (E && tipo === 'erro') bloco = E.erro(alvo, {titulo: extra.titulo || t('Não deu para abrir este quadro.'), texto, acoes: extra.acoes});
    else {
      bloco = element('p', texto, `${tipo === 'erro' ? 'notice' : 'small'}`);
      bloco.dataset.estado = tipo;
      bloco.setAttribute('role', tipo === 'erro' ? 'alert' : 'status');
      alvo.replaceChildren(bloco);
    }
    bloco.classList.add('quadro-estado');
    return bloco;
  }
  // Empty states lead somewhere that exists: another area of the desk.
  const irPara = area => () => window.areaMesa?.ir(area);
  const perguntar = () => ({rotulo: t('Fazer uma pergunta'), aoClicar: irPara('conversa')});

  // The server announces each board in /api/integracao; an older server keeps the screen honest.
  let integracao = null;
  function disponivel(chave) {
    integracao ||= fetch('/api/integracao').then(r => r.ok ? r.json() : {}).catch(() => ({}));
    return integracao.then(dados => dados?.[chave] === true);
  }

  // Original of a saved link, through the route of its origin (IA evidence or notebook source).
  async function abrirOriginal(casoId, vinculo, gatilho, retorno) {
    const ref = vinculo.referencia || {}, ev = vinculo.evidencia || {};
    gatilho.disabled = true; retorno.textContent = '';
    try {
      const blob = ref.tipo === 'ia'
        ? await api('achados-original', {caso: casoId, rodada: ref.rodada, revisao: ref.revisao, evidencia_id: ref.evidencia_id}, true)
        : await api('caderno-original', {caso: casoId, registro_id: ref.registro_id, sha256: ref.sha256, fonte_indice: ref.fonte}, true);
      // o original pedido numa apuração não abre por cima de outra: se a pessoa trocou enquanto o servidor respondia, a resposta é descartada
      const atual = window.contextoCaso?.(); if (atual && atual !== casoId) return;
      const loc = ev.localizador || vinculo.localizador || {};
      await window.abrirOriginal(blob, ev.documento?.nome || 'original', loc.pagina_pdf || 1, ev.trecho || '');
    } catch (erro) { retorno.textContent = erro.message; }
    finally { gatilho.disabled = false; }
  }

  // O selo de suporte: o rótulo ("Avaliação: ") é um nó à parte, para a coluna estreita mostrar só "Suporte parcial · Alegação atribuída" em texto (nunca a pílula quebrada).
  function selo(rotulo, valor, classe) {
    const s = element('span', undefined, classe); s.append(element('span', t(rotulo), 'quadro-selo-rotulo'), valor); return s;
  }
  // One saved link (CONTRATO §3.2, with `estado`/`evidencia` from conferir_vinculos).
  function evidencia(casoId, vinculo, tag = 'li') {
    const item = element(tag, undefined, 'quadro-evidencia');
    const ev = vinculo.evidencia, loc = ev?.localizador || vinculo.localizador || {};
    const nome = ev?.documento?.nome ? Leitura.nome({nome_documento: ev.documento.nome}) : (vinculo.documento_id || t('Documento'));
    item.append(dado('p', `${nome} · ${loc.legivel || Leitura.localizador(loc)}`, 'small quadro-localizador'));
    if (vinculo.estado === 'indisponivel' || !ev) {
      item.classList.add('is-indisponivel');
      item.append(element('p', t('Fonte indisponível: {erro}', {erro: vinculo.erro || t('o original não pôde ser conferido.')}), 'notice'));
      return item;
    }
    item.append(dado('blockquote', ev.trecho || t('Fonte visual: consulte o original.')));
    const selos = element('p', undefined, 'quadro-selos small');
    // The seal is the assessment of this link, also in the "contradicts" column: say so. Quando o suporte vem só da revisão da IA (sugestão
    // ainda não confirmada, ou `suporte_so_da_ia` do servidor), a marca é a pílula da P20a, "IA · sustentado", e nunca o selo da avaliação humana.
    selos.append(vinculo.suporte_so_da_ia === true ? seloIA(vinculo.suporte)
      : selo('Avaliação: ', t(SUPORTE[vinculo.suporte] || vinculo.suporte).toLowerCase(), `quadro-selo suporte-${vinculo.suporte}`),
      element('span', t(NATUREZA[vinculo.natureza] || vinculo.natureza), 'quadro-selo'));
    item.append(selos);
    if (vinculo.justificativa) item.append(dado('p', vinculo.justificativa, 'quadro-justificativa'));
    const abrir = botao(Leitura.rotuloOriginal(Leitura.pagina(loc))), retorno = element('p', '', 'small');
    retorno.setAttribute('role', 'status');
    abrir.setAttribute('aria-label', `${abrir.textContent}: ${nome} · ${loc.legivel || ''}`.trim());
    abrir.addEventListener('click', () => abrirOriginal(casoId, vinculo, abrir, retorno));
    item.append(abrir, retorno);
    return item;
  }

  // Tab strip (WAI-ARIA tabs): arrows, Home and End move between tabs; only the active one is in the Tab order.
  const abas = [];
  function registrarAba({id, rotulo, carregar}) {
    const lista = $('quadros-abas'), paineis = $('quadros-paineis');
    const aba = botao(rotulo, 'quadros-aba'); aba.id = `quadros-aba-${id}`;
    aba.setAttribute('role', 'tab'); aba.setAttribute('aria-controls', `quadros-${id}`);
    const painel = element('div', undefined, 'quadros-painel'); painel.id = `quadros-${id}`;
    painel.setAttribute('role', 'tabpanel'); painel.setAttribute('aria-labelledby', aba.id); painel.tabIndex = 0;
    lista.append(aba); paineis.append(painel);
    const registro = {id, aba, painel, carregar, carregado: null};
    abas.push(registro);
    aba.addEventListener('click', () => selecionar(id));
    aba.addEventListener('keydown', evento => {
      const i = abas.indexOf(registro), n = abas.length;
      const destino = {ArrowRight: (i + 1) % n, ArrowLeft: (i - 1 + n) % n, Home: 0, End: n - 1}[evento.key];
      if (destino === undefined) return;
      evento.preventDefault(); selecionar(abas[destino].id); abas[destino].aba.focus();
    });
    marcar(abas[0].id);
    return registro;
  }
  let ativa = null;
  function marcar(id) {
    ativa = id;
    for (const r of abas) {
      const sim = r.id === id;
      r.aba.setAttribute('aria-selected', String(sim)); r.aba.tabIndex = sim ? 0 : -1; r.painel.hidden = !sim;
    }
  }
  function selecionar(id, forcar = false) {
    marcar(id);
    const r = abas.find(a => a.id === id), atual = caso();
    if (r && (forcar || r.carregado !== atual)) { r.carregado = atual; return r.carregar(r.painel, atual); }
  }
  const aberta = () => !$('area-quadros').hidden;
  window.addEventListener('quadros-abrir', () => selecionar(ativa, true));
  window.addEventListener('mesa-contexto-alterado', () => { for (const r of abas) r.carregado = null; if (aberta()) selecionar(ativa); });
  window.addEventListener('sessao-pronta', () => { for (const r of abas) r.carregado = null; if (aberta()) selecionar(ativa, true); });

  // Common opening of a board: availability, chosen case, loading state, stale answers dropped.
  function quadro(chave, carregar) {
    let sequencia = 0;
    return async (painel, casoId) => {
      const pedido = ++sequencia;
      if (!casoId) { estado(painel, 'vazio', t('Escolha uma apuração no topo da Mesa para ver este quadro.'), {titulo: t('Nenhuma apuração escolhida'), acao: {rotulo: t('Escolher apuração'), aoClicar: () => document.getElementById('contexto-caso')?.focus()}}); return; }
      estado(painel, 'carregando', t('Carregando…'));
      try {
        if (!await disponivel(chave)) { if (pedido === sequencia) estado(painel, 'erro', t('Este quadro ainda não está disponível neste servidor. Atualize a Mesa para a versão mais recente.')); return; }
        await carregar(painel, casoId, () => pedido === sequencia);
      } catch (erro) { if (pedido === sequencia) estado(painel, 'erro', erro.message); }
    };
  }
  // Ícones do Vlado (docs/design/icones/*.svg, traço único de 1,6 em 24 x 24, na cor do texto). A tabela é gerada dos SVG do Design;
  // icone() devolve um <svg> embutido (a CSP da Mesa não aceita imagem data:) e CAMINHOS serve ao desenho do mapa, que os põe dentro do SVG.
  const CAMINHOS = {
    'contrato': 'M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5',
    'data': 'M4 5h16v15H4zM4 10h16M8 3v4M16 3v4',
    'documento': 'M8 3h8l4 4v14H8zM16 3v5h4M4 7v14M11 12h6M11 16h6',
    'empresa': 'M5 21V7l7-3v17M12 9h7v12M3 21h18M8 9h1M8 13h1M15 13h1M15 17h1',
    'evento-aditivo': 'M7 3h7l4 4v14H7zM14 3v4h4M12 11v6M9 14h6',
    'evento-pedido': 'M4 6h16v12H4zM4 7l8 6 8-6',
    'lacuna': 'M21 12a9 9 0 11-18 0 9 9 0 0118 0zM9.6 9.4a2.5 2.5 0 114 2c-.9.5-1.6 1.1-1.6 2v.4M12 16.8v.2',
    'orgao-publico': 'M3 10l9-5 9 5M5 10v8M10 10v8M14 10v8M19 10v8M3 20h18',
    'pagamento': 'M20 12a8 8 0 11-16 0 8 8 0 0116 0zM12 8v8M14.5 10c-.3-.7-1.2-1-2.5-1-1.5 0-2.5.6-2.5 1.5S10.5 12 12 12s2.5.6 2.5 1.5S13.5 15 12 15c-1.3 0-2.2-.3-2.5-1',
    'pessoa': 'M12 12a4 4 0 100-8 4 4 0 000 8zM4 21c0-4 4-6 8-6s8 2 8 6',
    'relacao-cargo': 'M4 8h16v11H4zM9 8V5h6v3M4 13h16',
    'relacao-parentesco': 'M8 11a3 3 0 100-6 3 3 0 000 6zM16 11a3 3 0 100-6 3 3 0 000 6zM3 19c0-3 2-5 5-5s5 2 5 5M14 14.3c.6-.2 1.3-.3 2-.3 3 0 5 2 5 5',
    'relacao-socio': 'M9 15l6-6M10 6l1-1a4 4 0 016 6l-1 1M14 18l-1 1a4 4 0 01-6-6l1-1',
    'relacao-vinculo': 'M12 4v6M6 20v-5h12v5M12 10v5',
    'sinal-corrigido': 'M5 19l1-4L16 5l3 3L9 18zM14 7l3 3',
    'sinal-parcial': 'M20 12a8 8 0 11-16 0 8 8 0 0116 0zM12 4v16M12 8h3M12 12h4M12 16h3',
    'sinal-sem-suporte': 'M7 7l10 10M17 7L7 17',
  };
  function icone(nome, classe = 'icone-vlado') {
    const no = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    no.setAttribute('viewBox', '0 0 24 24'); no.setAttribute('aria-hidden', 'true'); no.setAttribute('class', classe);
    const caminho = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    caminho.setAttribute('d', CAMINHOS[nome] || CAMINHOS.documento); no.append(caminho);
    return no;
  }
  // Moldura do quadro com o painel da direita (componentes.md#sugestao-ia e #formularios-quadros; #telas-aprovadas): o conteúdo do quadro fica à esquerda e o painel
  // (sugestão da IA, formulário, seletor de evidência) abre numa coluna de 360 px à direita, para a pessoa continuar vendo o mapa ou a linha do tempo. Abaixo de 1024 px
  // o painel é uma camada de tela cheia sobre o quadro (o quadro fica `inert` enquanto ela está aberta). Devolve {lateral, abrir, voltar, fechar}.
  const celularLargo = () => !!window.matchMedia?.('(max-width:1023px)').matches;
  function montarQuadro(painel, corpo) {
    const grade = element('div', undefined, 'quadro-grade'), principal = element('div', undefined, 'quadro-principal');
    principal.append(...corpo);
    const lateral = element('aside', undefined, 'quadro-lateral'); lateral.hidden = true; lateral.setAttribute('aria-label', t('Painel do quadro'));
    grade.append(principal, lateral); painel.replaceChildren(grade);
    let pilha = [], gatilho = null, aoFecharCb = null;
    const fechar = () => {
      const cb = aoFecharCb; aoFecharCb = null; if (cb) cb();
      lateral.hidden = true; lateral.replaceChildren(); pilha = []; grade.classList.remove('tem-lateral'); principal.inert = false; principal.removeAttribute('inert');
      if (gatilho && document.contains(gatilho)) gatilho.focus?.();
      gatilho = null;
    };
    const mostrar = nos => {
      const topo = element('div', undefined, 'quadro-lateral-topo');
      const voltar = botao('‹ ' + t('Voltar'), 'secondary quadro-lateral-voltar');
      voltar.addEventListener('click', () => api_.voltar());
      topo.append(voltar);
      lateral.replaceChildren(topo, ...nos); lateral.hidden = false; grade.classList.add('tem-lateral'); ajustar();
      if (celularLargo()) principal.inert = true; else principal.inert = false;
    };
    // Altura do painel a partir do topo real dele: com a página rolada perto do começo do quadro o painel ainda está mais abaixo que a margem de 16 px, e `100vh` passaria o pé da tela
    const ajustar = () => { if (lateral.hidden) return; lateral.style.setProperty('--lateral-topo', `${Math.max(16, Math.round(lateral.getBoundingClientRect().top))}px`); };
    if (painel.__ajusteLateral) { window.removeEventListener('scroll', painel.__ajusteLateral); window.removeEventListener('resize', painel.__ajusteLateral); }
    painel.__ajusteLateral = ajustar; window.addEventListener('scroll', ajustar, {passive: true}); window.addEventListener('resize', ajustar);
    const api_ = {
      lateral,
      // `empilhar`: guarda o que está aberto (a sugestão) para "Cancelar" voltar a ela intacta.
      abrir(nos, {empilhar = false, origem = null, aoFechar = null} = {}) {
        const anterior = aoFecharCb; aoFecharCb = null; if (anterior && !empilhar) anterior();
        aoFecharCb = aoFechar;
        if (empilhar && !lateral.hidden) pilha.push([...lateral.childNodes].slice(1));
        else { pilha = []; if (origem) gatilho = origem; }
        mostrar(nos);
        const alvo = lateral.querySelector('.sugestao-titulo, .form-titulo, .seletor-titulo'); if (alvo) { alvo.tabIndex = -1; alvo.focus?.(); alvo.scrollIntoView?.({block: 'nearest'}); }
      },
      voltar() { if (pilha.length) { mostrar(pilha.pop()); const alvo = lateral.querySelector('.sugestao-titulo'); alvo?.focus?.(); } else fechar(); },
      fechar,
    };
    painel.__lateral = api_;
    return api_;
  }
  // Capacidade para mostrar "Criar", "Editar" e as ações das sugestões: com a sessão ainda a caminho (/api/sessao atrasado), quem não sabe ainda não vê o botão (o servidor
  // recusaria a um leitor); ao chegar, os quadros abertos recarregam. Sem Sessao (testes) ou sem a marca `resolvida`, vale o que `pode` diz.
  // Sem as capacidades (sessão recusada ou sem rede: dados nulos), `pode` volta ao papel, que só nega ao convidado: o leitor também não escreve nesse caso; quem edita
  // segue com a ação e o servidor decide.
  const capaz = operacao => {
    const S = window.Sessao; if (!S?.pode) return true;
    if (S.resolvida && !S.resolvida()) return false;
    if (S.dados && !Array.isArray(S.dados()?.capacidades) && document.body.dataset.papel === 'leitor') return false;
    return S.pode(operacao);
  };
  // Autor no modo local (o padrão de diligencias.js): sem conta, o servidor exige o nome de quem grava (até 120 caracteres) em toda gravação dos quadros, das tabelas
  // e das decisões sobre sugestões; com conta, vale a conta e a tela não tem o campo. A Mesa lembra o último nome usado neste navegador.
  const AUTOR_CHAVE = 'vlado:autor-dos-quadros';
  const autoria = {
    local: () => document.body?.dataset?.modo === 'local',
    lembrado() { try { return localStorage.getItem(AUTOR_CHAVE) || ''; } catch (_) { return ''; } },
    lembrar(nome) { try { if (nome) localStorage.setItem(AUTOR_CHAVE, nome); } catch (_) { /* sem armazenamento: o nome só vale nesta tela */ } },
  };
  // Botão com aparência de link (componentes.md#link): texto --theme-accent, 44 px de altura.
  const linkBotao = (rotulo, classe = '') => botao(rotulo, `link-botao ${classe}`.trim());

  // Seletor comum de evidência (P47, componentes.md#seletor-evidencia). Um componente só, para os quatro formulários dos quadros e,
  // depois, para o painel da afirmação do caderno. Nunca procura fora da apuração aberta: quem o monta entrega `buscar`.
  //   buscar({texto, origem, analise}) -> Promise<{analise_atual: {id, rotulo}, analises: [{id, rotulo, pergunta}], resultados: [Resultado]}>
  //   Resultado: {chave, origem: 'ia'|'caderno', tipo, texto, localizador, conferencia: 'conferido'|'a_conferir',
  //               suporte_ia, natureza, destino, ligada, preenchimento: {papel, suporte, natureza}}
  //   opcoes: {rotuloVoltar, aoVoltar(), aoLigar(resultado), aoAbrirOriginal(resultado, gatilho, retorno), limite: {atingido, razao}, atraso}
  const ORIGENS = [['tudo', 'Tudo'], ['ia', 'Achados da IA'], ['caderno', 'Caderno']];
  function seletorEvidencia(opcoes) {
    const {buscar} = opcoes, atraso = opcoes.atraso ?? 250;
    const raiz = element('section', undefined, 'seletor-evidencia');
    const titulo = element('h3', t('Ligar evidência'), 'seletor-titulo'); titulo.tabIndex = -1;
    raiz.setAttribute('aria-label', t('Ligar evidência'));
    const voltar = botao(`‹ ${t(opcoes.rotuloVoltar || 'Voltar ao formulário')}`, 'secondary seletor-voltar');
    voltar.addEventListener('click', () => opcoes.aoVoltar?.());
    const rotuloBusca = element('label', t('Buscar nos achados e no caderno'), 'seletor-rotulo');
    const busca = element('input', undefined, 'seletor-busca'); busca.type = 'search'; busca.autocomplete = 'off'; busca.id = 'seletor-busca';
    rotuloBusca.setAttribute('for', busca.id);
    const origens = element('div', undefined, 'seletor-origens'); origens.setAttribute('role', 'group'); origens.setAttribute('aria-label', t('Origem'));
    const pilulas = ORIGENS.map(([chave, rotulo]) => {
      const b = botao(t(rotulo), 'seletor-pilula'); b.dataset.origem = chave; origens.append(b); return b;
    });
    const analise = element('p', '', 'small seletor-analise');
    const avancado = element('details', undefined, 'seletor-avancado'); avancado.hidden = true;
    const listaAnalises = element('ul', undefined, 'seletor-analises');
    avancado.append(element('summary', t('Avançado')), listaAnalises);
    const status = element('p', '', 'seletor-status'); status.setAttribute('role', 'status');
    const lista = element('div', undefined, 'seletor-resultados');
    raiz.append(voltar, titulo, rotuloBusca, busca, origens, analise, avancado, status, lista);
    // O seletor liga achados e trechos do caderno; um documento ainda não citado entra por lá (citar o documento direto daqui mudaria a P47).
    // Dentro de um formulário a ida ao Caderno perde o que foi digitado (trocar de área o fecha): a dica diz isso antes da ida.
    if (window.Sessao?.pode?.('caderno-salvar') !== false) raiz.append(element('p', [t('Não está na lista? No Caderno, em «Trechos com fonte e contribuições», use «Registrar trecho com fonte» com a passagem do documento: ela passa a aparecer aqui.'),
      ...(opcoes.emFormulario ? [t('Antes de ir: sair de Quadros fecha este formulário, e o que está nele não é guardado.')] : [])].join(' '), 'small seletor-nota seletor-dica'));

    let origem = 'tudo', analiseEscolhida = null, sequencia = 0, adiar = null, aberto = null;
    const consulta = () => ({texto: busca.value.trim(), origem, analise: analiseEscolhida});
    // A partir do segundo caractere; com um só, a lista volta a ser a da análise sem busca.
    const efetiva = () => { const c = consulta(); return {...c, texto: c.texto.length >= 2 ? c.texto : ''}; };

    function cartao(r) {
      const fechado = r.ligada || r.indisponivel;
      const bloco = element(fechado ? 'div' : 'button', undefined, 'seletor-resultado');
      if (!fechado) bloco.type = 'button';
      bloco.dataset.chave = r.chave; bloco.dataset.origem = r.origem;
      bloco.append(element('span', t(r.tipo || (r.origem === 'ia' ? 'Achado da IA' : 'Trecho do caderno')), 'seletor-tipo'),
        dado('span', r.texto || '', 'seletor-texto'), dado('span', r.localizador || '', 'seletor-localizador'));
      const situacao = element('span', undefined, 'seletor-estado');
      situacao.append(element('span', r.conferencia === 'conferido' ? `✓ ${t('Conferido no original')}` : `○ ${t('A conferir')}`,
        `seletor-conferencia ${r.conferencia === 'conferido' ? 'is-conferido' : 'is-a-conferir'}`));
      if (r.origem === 'ia' && r.suporte_ia) situacao.append(seloIA(r.suporte_ia));
      if (r.destino === 'retirado') situacao.append(element('span', t('retirado pela revisão'), 'seletor-retirado'));
      else if (r.destino === 'fora_do_briefing') situacao.append(element('span', t('fora do briefing (sustentado)'), 'seletor-nota'));
      bloco.append(situacao);
      if (r.indisponivel) { bloco.classList.add('is-ligada', 'is-indisponivel'); bloco.append(element('span', t('A evidência não está mais disponível.'), 'seletor-nota')); return bloco; }
      if (r.ligada) { bloco.classList.add('is-ligada'); bloco.append(element('span', t('Já ligada a este item'), 'seletor-nota')); return bloco; }
      bloco.setAttribute('aria-expanded', 'false');
      bloco.addEventListener('click', () => abrir(r, bloco));
      return bloco;
    }
    // Resultado aberto: borda 2 px --theme-accent, com os campos do vínculo já preenchidos (P47), "Abrir o original" e "Ligar".
    function abrir(r, bloco) {
      if (aberto) { aberto.bloco.classList.remove('is-aberto'); aberto.bloco.setAttribute('aria-expanded', 'false'); aberto.detalhe.remove(); }
      if (aberto?.bloco === bloco) { aberto = null; return; }
      const detalhe = element('div', undefined, 'seletor-aberto');
      const p = r.preenchimento || {};
      const campos = element('dl', undefined, 'seletor-campos');
      for (const [rotulo, valor] of [['Papel', p.papel && PAPEL[p.papel]], ['Suporte', p.suporte && SUPORTE[p.suporte]], ['Natureza', p.natureza && NATUREZA[p.natureza]]]) {
        const termo = element('dt', t(rotulo)), ajuda = window.Ajuda?.botao({Suporte: 'suporte', Natureza: 'natureza'}[rotulo]); if (ajuda) termo.append(' ', ajuda);
        campos.append(termo, element('dd', valor ? t(valor) : t('A escolher')));
      }
      const acoes = element('div', undefined, 'seletor-acoes');
      const original = botao(t('Abrir o original')), retorno = element('p', '', 'small'); retorno.setAttribute('role', 'status');
      const semNatureza = !p.natureza;
      let escolhaNatureza = null;
      if (semNatureza) {
        // Fonte do caderno: a natureza não tem preenchimento. A pessoa escolhe o que a fonte é; sem isso, "Ligar" não se habilita.
        escolhaNatureza = element('select', undefined, 'seletor-natureza'); escolhaNatureza.id = 'seletor-natureza';
        const vazioOp = element('option', t('Escolha a natureza')); vazioOp.value = ''; escolhaNatureza.append(vazioOp);
        for (const [k, rot] of Object.entries(NATUREZA)) { const o = element('option', t(rot)); o.value = k; escolhaNatureza.append(o); }
        const rotuloNat = element('label', t('Natureza'), 'seletor-rotulo'); rotuloNat.setAttribute('for', escolhaNatureza.id);
        detalhe.append(rotuloNat, escolhaNatureza, element('p', t('Falta a natureza. Escolha o que a fonte é: declaração documental, alegação atribuída, inferência ou pendência.'), 'small seletor-nota'));
      }
      original.addEventListener('click', () => opcoes.aoAbrirOriginal?.(r, original, retorno));
      const ligar = botao(t('Ligar'), 'seletor-ligar');
      const lim = opcoes.limite?.();
      if (lim?.atingido) { ligar.disabled = true; const razao = element('p', t(lim.razao), 'small seletor-nota'); razao.id = 'seletor-razao'; ligar.setAttribute('aria-describedby', razao.id); detalhe.append(razao); }
      if (escolhaNatureza) {
        if (!lim?.atingido) ligar.disabled = true;
        escolhaNatureza.addEventListener('change', () => { r.preenchimento = {...r.preenchimento, natureza: escolhaNatureza.value}; ligar.disabled = !escolhaNatureza.value || !!lim?.atingido; });
      }
      ligar.addEventListener('click', () => opcoes.aoLigar?.(r));
      acoes.append(original, ligar);
      detalhe.prepend(campos); detalhe.append(acoes, retorno);
      bloco.classList.add('is-aberto'); bloco.setAttribute('aria-expanded', 'true'); bloco.after(detalhe);
      aberto = {bloco, detalhe};
    }
    function pintar(dados) {
      aberto = null;
      const a = dados.analise_atual;
      analise.textContent = a ? t('Achados da análise mais recente ({quando})', {quando: a.rotulo}) : '';
      listaAnalises.replaceChildren();
      for (const x of dados.analises || []) {
        const li = element('li'), b = botao(x.rotulo, 'link-botao'); b.setAttribute('aria-pressed', String((analiseEscolhida || a?.id) === x.id));
        b.addEventListener('click', () => { analiseEscolhida = x.id; carregar(); });
        li.append(b); if (x.pergunta) li.append(dado('span', ` — ${x.pergunta}`, 'small')); listaAnalises.append(li);
      }
      avancado.hidden = !(dados.analises?.length > 1);
      const itens = dados.resultados || [];
      status.textContent = '';
      if (!itens.length) {
        const c = efetiva();
        if (c.texto) {
          estado(lista, 'vazio', t('A busca não encontrou. Isso não prova que não esteja nos documentos.'), {titulo: t('Nada encontrado para “{texto}”.', {texto: c.texto}),
            acao: {rotulo: t('Limpar a busca'), aoClicar: () => { busca.value = ''; carregar(); busca.focus(); }}});
        } else {
          estado(lista, 'vazio', t('Esta apuração ainda não tem achados nem trechos com fonte.'), {titulo: t('Nada para ligar ainda'), acao: perguntar()});
        }
        return;
      }
      lista.replaceChildren(...itens.map(cartao));
      status.textContent = t(itens.length === 1 ? '{n} resultado' : '{n} resultados', {n: itens.length});
    }
    // Esqueleto só depois de 0,3 s: nada de piscar quando a resposta é rápida (W11, regra 2).
    async function carregar() {
      const minha = ++sequencia, espera = setTimeout(() => { if (minha === sequencia) estado(lista, 'carregando', t('Buscando…')); }, 300);
      try { const dados = await buscar(efetiva()); if (minha === sequencia) pintar(dados); }
      catch (erro) { if (minha === sequencia) estado(lista, 'erro', erro.message, {titulo: t('Não deu para buscar as evidências.')}); }
      finally { clearTimeout(espera); }
    }
    busca.addEventListener('input', () => { clearTimeout(adiar); adiar = setTimeout(carregar, atraso); });
    for (const b of pilulas) {
      b.setAttribute('aria-pressed', String(b.dataset.origem === origem));
      b.addEventListener('click', () => { origem = b.dataset.origem; for (const o of pilulas) o.setAttribute('aria-pressed', String(o === b)); carregar(); });
    }
    raiz.carregar = carregar;
    raiz.foco = () => busca.focus();
    carregar();
    return raiz;
  }
  const PAPEL = {suporte: 'Suporte', contradicao: 'Contradição', contexto: 'Contexto'};

  // dd/mm, hhHmm de uma data ISO: "26/11, 14h32" (a análise mais recente, no seletor).
  function quando(iso) {
    const d = new Date(iso); if (Number.isNaN(d.getTime())) return '';
    return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}, ${d.getHours()}h${String(d.getMinutes()).padStart(2, '0')}`;
  }
  // A busca do seletor contra `evidencia-buscar` (CONTRATO_QUADROS_ONDA4.md, seção 4): só nesta apuração. `item` ({quadro, id}) marca o que já está ligado.
  // Devolve a forma que seletorEvidencia entende; `bruto` guarda o resultado do servidor para montar o vínculo (P47: papel, suporte e natureza já preenchidos).
  function buscaEvidencias(casoId, item = null) {
    return async ({texto, origem, analise}) => {
      const dados = await api('evidencia-buscar', {caso: casoId, texto, origem, rodada: analise || null, ...(item ? {item} : {}), limite: 50, deslocamento: 0});
      const rotuloDe = a => quando(a.em_utc);
      const resultados = (dados.resultados || []).map(r => {
        const nome = r.documento?.nome || '', loc = r.localizador?.legivel || '';
        return {chave: `${r.origem}:${JSON.stringify(r.vinculo_sugerido?.referencia || {})}:${r.achado?.id || ''}:${r.vinculo_sugerido?.papel || ''}`, origem: r.origem,
          tipo: r.origem === 'ia' ? 'Achado da IA' : 'Trecho do caderno', texto: r.texto || r.trecho || '', localizador: `${nome ? nome + ', ' : ''}${loc}`,
          conferencia: r.conferencia_humana?.estado === 'conferida_no_original' ? 'conferido' : 'a_conferir',
          suporte_ia: r.revisao_ia?.suporte || null, natureza: r.revisao_ia?.natureza || null, destino: r.achado?.destino || null,
          ligada: !!r.ja_ligado, indisponivel: r.estado === 'indisponivel', preenchimento: r.vinculo_sugerido || {}, bruto: r};
      });
      return {analise_atual: dados.analise ? {id: dados.analise.rodada, rotulo: rotuloDe(dados.analise)} : null,
        analises: (dados.analises || []).map(a => ({id: a.rodada, rotulo: rotuloDe(a), pergunta: a.pergunta || ''})), resultados};
    };
  }

  // Selo "IA · sugestão" (P45, componentes.md#sugestao-ia): a pílula do veredito da IA (P20a), sem fundo, borda tracejada e sem sinal.
  function seloSugestao() {
    const selo = element('span', undefined, 'selo-sugestao');
    selo.append(element('span', t('IA · sugestão'), 'badge-origin'));
    return selo;
  }
  // Veredito da revisão da IA na forma da P20a ("IA · sustentado"): borda tracejada, sem fundo, nunca a aparência da conferência humana.
  const SUPORTE_IA = {nao_revisado: 'IA · não revisado', sustentado: 'IA · sustentado', parcial: 'IA · parcial',
    nao_sustentado: 'IA · não sustentado', ilegivel: 'IA · ilegível'};
  function seloIA(suporte, texto) {
    const selo = element('span', undefined, `support-badge ai-support support-${suporte}`);
    selo.title = t('Suporte documental avaliado pela IA');
    selo.append(element('span', t(texto || SUPORTE_IA[suporte] || `IA · ${suporte}`), 'badge-origin'));
    return selo;
  }
  return {capaz, autoria, t, dado, botao, estado, irPara, perguntar, evidencia, abrirOriginal, disponivel, registrarAba, selecionar, quadro, SUPORTE, NATUREZA, caso, icone, CAMINHOS, seloSugestao, seloIA, linkBotao, seletorEvidencia, buscaEvidencias, quando, montarQuadro};
})();

// Hypotheses: three columns per hypothesis; the declared situation is a person's, never the board's.
(() => {
  const Q = window.Quadros, {t} = Q;
  const COLUNAS = [['sustentam', 'Sustenta', 'sustenta'], ['contrariam', 'Contraria', 'contraria'], ['faltam', 'Falta', 'falta']];
  // O mesmo rótulo do filtro de Pedidos e prazos (nunca o código cru do servidor)
  const ESTADO_DILIGENCIA = {a_solicitar: 'A solicitar', em_andamento: 'Em andamento', aguardando_resposta: 'Aguardando resposta', resposta_recebida: 'Resposta recebida', concluida: 'Concluída', cancelada: 'Cancelada'};
  function coluna(casoId, h, [campo, titulo, classe]) {
    const secao = element('section', undefined, `quadro-coluna coluna-${classe}`);
    const cabeca = element('h4', t(titulo));
    const itens = h[campo] || [];
    const contagem = t(itens.length === 1 ? '{n} item' : '{n} itens', {n: itens.length});
    secao.setAttribute('aria-label', `${t(titulo)}: ${contagem}`);
    secao.append(cabeca, element('p', contagem, 'small quadro-contagem'));
    const lista = element('ul', undefined, 'quadro-lista');
    if (campo === 'faltam') {
      for (const lacuna of itens) {
        const li = element('li', undefined, 'quadro-lacuna');
        li.append(lacuna.origem === 'automatica' ? element('p', t(lacuna.descricao)) : Q.dado('p', lacuna.descricao),
          element('p', lacuna.origem === 'automatica' ? t('Lacuna apontada pelo quadro') : t('Lacuna registrada por pessoa'), 'small'));
        if (lacuna.diligencia_id) {
          li.append(element('p', t('Diligência ligada: {estado}', {estado: lacuna.diligencia_estado ? t(ESTADO_DILIGENCIA[lacuna.diligencia_estado] || lacuna.diligencia_estado) : t('sem estado')}), 'small'));
          // a lacuna que já virou pedido leva ao pedido, no mesmo botão de aviso do "Virar pergunta ou pedido" (uma lacuna gera um pedido)
          const ver = Q.botao(t('Ver pedido'), 'lacuna-virar-botao'); ver.addEventListener('click', () => window.areaMesa?.ir('diligencias')); li.append(ver);
        }
        else { const virar = Q.formularios?.virarPedido({casoId, texto: lacuna.descricao, hipoteseId: lacuna.origem === 'automatica' ? null : h.id, origemId: h.id, aoCriar: () => Q.selecionar('hipoteses', true)}); if (virar) li.append(virar); }
        lista.append(li);
      }
    } else for (const vinculo of itens) lista.append(Q.evidencia(casoId, vinculo));
    if (!itens.length) lista.append(element('li', campo === 'faltam' ? t('Nenhuma lacuna registrada.') : t('Nenhuma evidência conferida nesta coluna.'), 'small quadro-vazio'));
    secao.append(lista);
    return secao;
  }
  function hipotese(casoId, h) {
    const cartao = element('article', undefined, 'quadro-hipotese');
    cartao.dataset.hipotese = h.id;
    const titulo = Q.dado('h3', h.enunciado); titulo.id = `hipotese-${h.id}`;
    cartao.setAttribute('aria-labelledby', titulo.id);
    const meta = element('p', undefined, 'small quadro-meta');
    // Suporte só da IA (componentes.md#suporte-so-da-ia): se toda a base da hipótese vem da revisão da IA, sem pessoa que mudasse ou conferisse, a condição não
    // diz "conferida": vem na pílula da P20a ("Com evidência sustentada pela revisão da IA"). Com uma só base humana, vale a condição de sempre.
    const base = [...(h.sustentam || []), ...(h.contrariam || [])].filter(v => v.suporte === 'sustentado' && ['declaracao_documental', 'alegacao_atribuida'].includes(v.natureza));
    const soIA = h.condicao === 'com_evidencia' && base.length > 0 && base.every(v => v.suporte_so_da_ia === true);
    const condicao = soIA ? element('span', t('Com evidência sustentada pela revisão da IA'), 'support-badge ai-support quadro-condicao condicao-so-ia')
      : element('span', h.condicao === 'com_evidencia' ? t('Com evidência conferida') : t('Pendente de evidência conferida'), `quadro-condicao condicao-${h.condicao}`);
    meta.append(element('span', t('Situação declarada: {situacao}', {situacao: t({em_aberto: 'Em aberto', sustentada: 'Sustentada', contrariada: 'Contrariada', inconclusiva: 'Inconclusiva', descartada: 'Descartada'}[h.situacao] || h.situacao)})), condicao);
    cartao.append(titulo, meta);
    const origem = Q.sugestoes?.nota('hipoteses', h.id); if (origem) cartao.append(origem);
    const editar = Q.formularios?.botaoEditar('hipotese', 'hipoteses', casoId, h.id, h.enunciado); if (editar) cartao.append(editar);
    if (h.situacao_sem_base) cartao.append(element('p', t('A situação declarada perdeu a evidência que a fundamentava. Confira antes de usar.'), 'notice'));
    const grade = element('div', undefined, 'quadro-colunas');
    for (const c of COLUNAS) grade.append(coluna(casoId, h, c));
    cartao.append(grade);
    if (h.contexto?.length) {
      const extra = element('details', undefined, 'quadro-contexto');
      extra.append(element('summary', t('Contexto ({n})', {n: h.contexto.length})));
      const lista = element('ul', undefined, 'quadro-lista');
      for (const v of h.contexto) lista.append(Q.evidencia(casoId, v));
      extra.append(lista); cartao.append(extra);
    }
    if (h.indisponiveis?.length) {
      const extra = element('details', undefined, 'quadro-indisponiveis');
      extra.append(element('summary', t('Fontes indisponíveis ({n})', {n: h.indisponiveis.length})));
      const lista = element('ul', undefined, 'quadro-lista');
      for (const v of h.indisponiveis) lista.append(Q.evidencia(casoId, v));
      extra.append(lista); cartao.append(extra);
    }
    return cartao;
  }
  Q.registrarAba({id: 'hipoteses', rotulo: t('Hipóteses'), carregar: Q.quadro('quadros_evidencia', async (painel, casoId, vigente) => {
    const dados = await api('hipoteses-quadro', {caso: casoId});
    const S = Q.sugestoes ? await Q.sugestoes.listar(casoId, 'hipoteses') : {abertas: [], descartadas: []};
    if (!vigente()) return;
    if (!dados.hipoteses?.length && !S.abertas.length && !S.descartadas.length) {
      // quadro vazio: criar a primeira hipótese (principal, quando a pessoa pode criar) e fazer uma pergunta; o formulário abre no painel do quadro
      const primeira = Q.formularios?.botaoNovo('hipotese', 'hipoteses', casoId, undefined, 'Criar a primeira hipótese');
      const vazio = element('div'); Q.estado(vazio, 'vazio', t('Uma hipótese é uma afirmação que os documentos podem sustentar ou contrariar.'), {titulo: t('Nenhuma hipótese ainda'), acao: primeira ? [{no: primeira}, {...Q.perguntar(), secundaria: true}] : Q.perguntar()});
      Q.montarQuadro(painel, [vazio, Q.sugestoes?.semCandidatos(S)].filter(Boolean)); return;
    }
    const novo = Q.formularios?.botaoNovo('hipotese', 'hipoteses', casoId);
    const corpo = [...(novo ? [novo] : []), element('p', t(dados.aviso || ''), 'small quadro-aviso')];
    // Sugestões da IA: grupo próprio entre a hipótese em aberto e as fechadas (componentes.md#sugestao-ia). Nunca entram na contagem de hipóteses.
    const ctx = Q.sugestoes ? Q.sugestoes.contexto(casoId, 'hipoteses', Q.formularios?.podeCriar('hipoteses') ? {corrigir: sug => Q.formularios.abrirNoPainel({tipo: 'hipotese', abaId: 'hipoteses', casoId, sugestao: sug})} : {}) : null;
    const grupo = Q.sugestoes?.secao(S.abertas, (sug, origem) => painel.__lateral.abrir([Q.sugestoes.painel(sug, ctx)], {origem}), 'hipotese-sugestoes');
    const abertas = dados.hipoteses.filter(h => h.situacao === 'em_aberto'), fechadas = dados.hipoteses.filter(h => h.situacao !== 'em_aberto');
    for (const h of abertas) corpo.push(hipotese(casoId, h));
    if (grupo) corpo.push(grupo);
    for (const h of fechadas) corpo.push(hipotese(casoId, h));
    if (dados.divergentes?.length) corpo.push(element('p', t('{n} registros com histórico divergente ficaram de fora.', {n: dados.divergentes.length}), 'notice'));
    const descartadas = Q.sugestoes?.descartadas(S.descartadas, ctx); if (descartadas) corpo.push(descartadas);
    Q.montarQuadro(painel, corpo);
  })});
})();

// Timeline: vertical list (the same list on phones), filter by date type, exact vs partial dates.
(() => {
  const Q = window.Quadros, {t} = Q;
  const PRECISAO = {dia: 'Data exata', mes: 'Data parcial: mês', ano: 'Data parcial: ano'};
  const formatar = data => {
    const [a, m, d] = String(data.valor).split('-');
    return data.precisao === 'dia' ? `${d}/${m}/${a}` : data.precisao === 'mes' ? `${m}/${a}` : a;
  };
  // Linha do tempo (componentes.md#linha-do-tempo): ano como cabeçalho, dia e mês na coluna da data, marco cheio (data exata) ou vazado (parcial)
  // com o ícone do tipo de data, cartão com o acontecimento e o selo da fonte.
  const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
  const ICONE_TIPO = {assinatura: 'contrato', emissao_documento: 'documento', publicacao: 'documento', registro: 'documento', declarada_por_fonte: 'documento',
    pagamento: 'pagamento', recebimento: 'data', fato: 'data', vigencia_inicio: 'data', vigencia_fim: 'data'};
  const quandoCurto = data => {
    const [a, m, d] = String(data.valor).split('-');
    return data.precisao === 'dia' ? `${Number(d)} ${MESES[Number(m) - 1]}` : data.precisao === 'mes' ? MESES[Number(m) - 1] : a;
  };
  const anoDe = data => String(data.valor).slice(0, 4);
  let tipos = null, escolhidos = null;
  // Filtro por tipo de data (componentes.md#linha-do-tempo): "Tudo" fica ligado enquanto nenhum tipo foi escolhido e os tipos ficam desligados;
  // ligar um tipo desliga "Tudo"; desligar o último volta a "Tudo". Com a linha preenchida ou filtrada as pílulas ficam sempre à vista, no celular também.
  function filtro(painel, casoId, carregar) {
    const campo = element('fieldset', undefined, 'tempo-filtro');
    campo.append(element('legend', t('Tipos de data')));
    const tudo = element('button', t('Tudo'), 'tempo-tudo'); tudo.type = 'button'; tudo.setAttribute('aria-pressed', String(!escolhidos));
    tudo.addEventListener('click', () => { escolhidos = null; carregar(painel, casoId); });
    campo.append(tudo);
    for (const [tipo, rotulo] of Object.entries(tipos)) {
      const caixa = element('input'); caixa.type = 'checkbox'; caixa.value = tipo; caixa.id = `tempo-tipo-${tipo}`;
      caixa.checked = !!escolhidos && escolhidos.includes(tipo);
      const etiqueta = element('label', undefined, 'tempo-opcao'); etiqueta.setAttribute('for', caixa.id);
      etiqueta.append(caixa, element('span', t(rotulo)));
      caixa.addEventListener('change', () => {
        const marcados = [...campo.querySelectorAll('input')].filter(c => c.checked).map(c => c.value);
        escolhidos = marcados.length ? marcados : null;
        carregar(painel, casoId);
      });
      campo.append(etiqueta);
    }
    return campo;
  }
  // "Como ler": as duas marcas do marco, com o texto (nunca só a forma).
  function comoLer(comSugestao = false) {
    const caixa = element('div', undefined, 'tempo-como-ler');
    caixa.append(element('p', t('Como ler'), 'eyebrow'));
    const lista = element('ul', undefined, 'tempo-como-ler-lista');
    const marcas = [['exato', 'Data exata no documento'], ['parcial', 'Data parcial: só mês ou ano']];
    if (comSugestao) marcas.push(['sugestao', 'Sugestão da IA: marco e cartão tracejados']);
    for (const [classe, texto] of marcas) {
      const item = element('li'); const marca = element('span', undefined, `tempo-marca ${classe}`); marca.setAttribute('aria-hidden', 'true');
      item.append(marca, element('span', t(texto))); lista.append(item);
    }
    caixa.append(lista);
    return caixa;
  }
  function entrada(casoId, e, abrirSugestao) {
    const li = element('li', undefined, `tempo-evento${e.sugestao ? ' is-sugestao' : ''}`);
    if (e.sugestao) li.dataset.sugestao = e.sugestao.id;
    const exata = e.data.precisao === 'dia' && !e.data.aproximada;
    li.dataset.precisao = e.data.precisao; li.dataset.tipo = e.data.tipo;
    li.classList.add(exata ? 'marco-exato' : 'marco-parcial');
    // Coluna da data: dia e mês em destaque; o qualificador diz o que não se sabe (nunca só pela cor).
    const quando = element('p', undefined, 'tempo-data');
    const hora = element('time', quandoCurto(e.data)); hora.setAttribute('datetime', e.data.valor); hora.setAttribute('title', formatar(e.data));
    // a data parcial também pode ser aproximada: o texto diz as duas coisas
    const qualificador = e.data.precisao === 'dia' ? (e.data.aproximada ? t('data aproximada') : t('data exata'))
      : `${e.data.precisao === 'mes' ? t('dia não informado') : t('mês e dia não informados')}${e.data.aproximada ? `, ${t('data aproximada')}` : ''}`;
    quando.append(hora, element('span', qualificador, `tempo-qualificador${exata ? '' : ' is-parcial'}`));
    // Marco: círculo cheio para data exata, vazado para parcial, com o ícone do tipo de data.
    const marco = element('span', undefined, 'tempo-marco'); marco.setAttribute('aria-hidden', 'true'); marco.append(Q.icone(ICONE_TIPO[e.data.tipo] || 'data', 'tempo-marco-icone'));
    // Cartão: o acontecimento em serifa, o tipo de data e a observação, e o selo da fonte à direita.
    const cartao = element('div', undefined, 'tempo-cartao');
    const texto = element('div', undefined, 'tempo-cartao-texto');
    // No celular a data e o qualificador entram no cartão, acima do acontecimento (a coluna da data some, com display:none); nos dois tamanhos só um deles está na árvore de acessibilidade, então a data é lida uma vez.
    const noCartao = element('p', undefined, 'tempo-data-cartao');
    noCartao.append(element('span', quandoCurto(e.data), 'tempo-data-cartao-dia'), element('span', qualificador, `tempo-qualificador${exata ? '' : ' is-parcial'}`));
    let titulo = Q.dado('h4', e.descricao);
    if (e.sugestao) {
      // Sugestão da IA: o título é o botão que abre o painel; o nome acessível começa pela origem e o selo visível fica fora da leitura (aria-hidden).
      titulo = element('h4'); const abrir = Q.botao('', 'sugestao-abrir tempo-abrir'); abrir.dataset.sugestao = e.sugestao.id; abrir.setAttribute('aria-pressed', 'false');
      abrir.setAttribute('aria-label', Q.sugestoes.rotuloAcessivel(e.sugestao)); abrir.append(Q.dado('span', e.descricao));
      abrir.addEventListener('click', () => {
        for (const o of document.querySelectorAll('.tempo-evento.is-ativa')) { o.classList.remove('is-ativa'); o.querySelector('.tempo-abrir')?.setAttribute('aria-pressed', 'false'); }
        li.classList.add('is-ativa'); abrir.setAttribute('aria-pressed', 'true'); abrirSugestao(e.sugestao, abrir);
      });
      titulo.append(abrir);
      const selo = Q.seloSugestao(); selo.setAttribute('aria-hidden', 'true'); texto.append(noCartao, selo);
    } else texto.append(noCartao);
    texto.append(titulo, element('p', t(e.data.rotulo || e.data.tipo), 'small tempo-tipo'));
    // Período: a sugestão traz mais de uma data; a primeira dá o lugar na linha, e as outras aparecem aqui, cada uma com o seu tipo.
    const outras = e.sugestao ? Q.sugestoes.listaDatas(e.sugestao, {pular: 1, rotulo: t('Outras datas deste acontecimento')}) : null;
    if (outras) texto.append(outras);
    const origem = e.sugestao ? null : Q.sugestoes?.nota('linha_tempo', e.evento_id); if (origem) texto.append(origem);
    const editar = e.sugestao ? null : Q.formularios?.botaoEditar('acontecimento', 'tempo', casoId, e.evento_id, e.descricao, () => ({tiposData: tipos})); if (editar) texto.append(editar);
    if (e.data.observacao) texto.append(Q.dado('p', e.data.observacao, 'small'));
    if (e.divergente) texto.append(element('p', t('Há datas divergentes do mesmo tipo neste evento. O quadro não escolhe uma: confira as fontes.'), 'notice'));
    // Core nº 10 (QUAL-06): o suporte da fonte da data já vem do servidor (`fonte_da_data.suporte`); "não sustentado" aparece no cartão, com o sinal e o texto, e não só dentro da evidência recolhida.
    if (e.fonte_da_data?.suporte === 'nao_sustentado') {
      const aviso = element('p', undefined, 'notice tempo-suporte'); const sinal = element('span', '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true');
      aviso.append(sinal, ' ', element('span', t('Suporte da data não sustentado: o trecho ligado foi avaliado como não sustentado. Confira a fonte.'))); texto.append(aviso);
    }
    if (e.retirado) { const aviso = element('p', `${t('Evento retirado:')} `, 'notice'); aviso.append(Q.dado('span', e.motivo_retirada)); texto.append(aviso); }
    cartao.append(texto);
    const fonte = element('div', undefined, 'tempo-fonte');
    if (e.fonte_da_data) {
      const v = e.fonte_da_data, ev = v.evidencia, loc = ev?.localizador || v.localizador || {};
      const nome = ev?.documento?.nome ? Leitura.nome({nome_documento: ev.documento.nome}) : (v.documento_id || t('Documento'));
      const selo = Q.botao(`${nome}, ${loc.legivel || Leitura.localizador(loc)}`, 'tempo-selo'); selo.setAttribute('translate', 'no');
      const retorno = element('p', '', 'small'); retorno.setAttribute('role', 'status');
      selo.setAttribute('aria-label', `${t('Abrir o original')}: ${nome} · ${loc.legivel || ''}`.trim());
      selo.addEventListener('click', () => Q.abrirOriginal(casoId, v, selo, retorno));
      fonte.append(selo, retorno);
      // A evidência inteira (trecho, avaliação, justificativa) segue a um clique, recolhida.
      const detalhe = element('details', undefined, 'tempo-evidencia');
      detalhe.append(element('summary', t('Evidência da data')), Q.evidencia(casoId, e.fonte_da_data, 'div'));
      texto.append(detalhe);
    } else fonte.append(element('p', t('Data sem fonte vinculada.'), 'notice'));
    cartao.append(fonte);
    li.append(quando, marco, cartao);
    return li;
  }
  // Agrupa por ano: cabeçalho com o ano e a contagem ("6 acontecimentos · 5 com documento"), e a lista do ano.
  function porAno(casoId, entradas, abrirSugestao) {
    const anos = new Map();
    for (const e of entradas) { const ano = anoDe(e.data); if (!anos.has(ano)) anos.set(ano, []); anos.get(ano).push(e); }
    return [...anos].map(([ano, lista]) => {
      const secao = element('section', undefined, 'tempo-ano'); secao.setAttribute('aria-labelledby', `tempo-ano-${ano}`);
      const cab = element('header', undefined, 'tempo-ano-cab');
      const titulo = element('h3', ano, 'tempo-ano-titulo'); titulo.id = `tempo-ano-${ano}`;
      // A sugestão da IA nunca entra na contagem do ano (P45): ela ainda não é acontecimento do quadro.
      const reais = lista.filter(e => !e.sugestao), com = reais.filter(e => e.fonte_da_data).length;
      cab.append(titulo, element('span', undefined, 'tempo-ano-filete'),
        element('span', reais.length ? t(reais.length === 1 ? '1 acontecimento · {c} com documento' : '{n} acontecimentos · {c} com documento', {n: reais.length, c: com}) : t('Só sugestões da IA'), 'tempo-ano-conta'));
      const ol = element('ol', undefined, 'tempo-lista');
      ol.setAttribute('aria-label', t('Acontecimentos de {ano}', {ano}));
      for (const e of lista) ol.append(entrada(casoId, e, abrirSugestao));
      secao.append(cab, ol);
      return secao;
    });
  }
  // Sugestão de acontecimento no formato da entrada (a data vem de campos.datas[0]); a fonte da data é a evidência indicada por `fonte`.
  const chaveData = valor => { const [a, m = '01', d = '01'] = String(valor).split('-'); return `${a}-${m}-${d}`; };
  function entradaDaSugestao(sug) {
    const c = sug.campos, d = c.datas?.[0]; if (!d) return null;
    return {evento_id: sug.id, descricao: c.descricao, sugestao: sug, divergente: false, retirado: false,
      data: {tipo: d.tipo, valor: d.valor, precisao: Q.sugestoes.precisaoDe(d.valor), aproximada: !!d.aproximada, observacao: d.observacao || '', rotulo: tipos?.[d.tipo] || d.tipo},
      fonte_da_data: Q.sugestoes.vinculo(sug, d.fonte || 0)};
  }
  // Cada sugestão ocupa o lugar que teria como item: na ordem das datas, depois dos itens que têm a mesma data.
  function juntar(entradas, abertas) {
    const lista = [...entradas];
    for (const sug of abertas) {
      const e = entradaDaSugestao(sug); if (!e || (escolhidos && !escolhidos.includes(e.data.tipo))) continue;
      const k = chaveData(e.data.valor), pos = lista.findIndex(x => chaveData(x.data.valor) > k);
      lista.splice(pos < 0 ? lista.length : pos, 0, e);
    }
    return lista;
  }
  const carregar = Q.quadro('quadros_evidencia', async (painel, casoId, vigente) => {
    const pedido = {caso: casoId};
    if (escolhidos) pedido.tipos = escolhidos;
    const dados = await api('linha-tempo-listar', pedido);
    const S = Q.sugestoes ? await Q.sugestoes.listar(casoId, 'linha_tempo') : {abertas: [], descartadas: []};
    if (!vigente()) return;
    tipos = dados.tipos_data || tipos || {}; Q.sugestoes?.definirTipos(tipos);
    const entradas = juntar(dados.entradas || [], S.abertas), reais = (dados.entradas || []).length;
    const comTipos = () => ({tiposData: tipos});
    const ctx = Q.sugestoes ? Q.sugestoes.contexto(casoId, 'tempo', Q.formularios?.podeCriar('linha-tempo') ? {corrigir: sug => Q.formularios.abrirNoPainel({tipo: 'acontecimento', abaId: 'tempo', casoId, sugestao: sug, ...comTipos()})} : {}) : null;
    const vazioSemFiltro = !entradas.length && !escolhidos;
    const novo = vazioSemFiltro ? null : Q.formularios?.botaoNovo('acontecimento', 'tempo', casoId, comTipos);
    const comFontes = vazioSemFiltro && Q.formularios ? await Q.formularios.temFontes(casoId) : false;
    if (!vigente()) return;
    const primeiro = comFontes ? Q.formularios.botaoNovo('acontecimento', 'tempo', casoId, comTipos, 'Adicionar acontecimento') : null;
    const abrirSugestao = (sug, origem) => painel.__lateral.abrir([Q.sugestoes.painel(sug, ctx)], {origem});
    const conta = element('p', undefined, 'small quadro-conta');
    conta.append(t(reais === 1 ? '{n} acontecimento' : '{n} acontecimentos', {n: reais}));
    if (S.abertas.length) conta.append(element('span', Q.sugestoes.contagemTexto(S.abertas.length), 'quadro-conta-sugestoes'));
    // Sem nada na linha (nem sugestão aberta) e sem filtro ligado não há o que filtrar, ler nem contar: o estado vazio vem primeiro.
    const corpo = vazioSemFiltro ? [] : [...(novo ? [novo] : []), filtro(painel, casoId, carregar), comoLer(S.abertas.length > 0), element('p', t(dados.aviso || ''), 'small quadro-aviso'), conta];
    if (!entradas.length) corpo.push(escolhidos ? Q.estado(element('div'), 'vazio', t('Nenhum acontecimento tem os tipos de data escolhidos.'), {titulo: t('Nenhum acontecimento com esses tipos de data'), acao: {rotulo: t('Mostrar tudo'), aoClicar: () => { escolhidos = null; carregar(painel, casoId); }}})
      : Q.estado(element('div'), 'vazio', t('A linha do tempo reúne os acontecimentos datados que os documentos registram.'), {titulo: t('Nenhum acontecimento com data ainda'), acao: primeiro ? [{no: primeiro}, {...Q.perguntar(), secundaria: true}] : Q.perguntar()}));
    else {
      const linha = element('div', undefined, 'tempo-linha');
      linha.setAttribute('role', 'group'); linha.setAttribute('aria-label', t('Linha do tempo: {n} eventos', {n: reais}));
      linha.append(...porAno(casoId, entradas, abrirSugestao));
      corpo.push(linha);
    }
    if (!entradas.length && !escolhidos) { const motivo = Q.sugestoes?.semCandidatos(S); if (motivo) corpo.push(motivo); }
    if (dados.fontes_indisponiveis?.length) corpo.push(element('p', t('{n} fontes de data estão indisponíveis.', {n: dados.fontes_indisponiveis.length}), 'notice'));
    const descartadas = Q.sugestoes?.descartadas(S.descartadas, ctx); if (descartadas) corpo.push(descartadas);
    Q.montarQuadro(painel, corpo);
  });
  window.addEventListener('mesa-contexto-alterado', () => { tipos = null; escolhidos = null; });
  Q.registrarAba({id: 'tempo', rotulo: t('Linha do tempo'), carregar});
})();
