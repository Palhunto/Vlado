'use strict';
// Automatic drafts for the question and the panel forms. Each keystroke goes to localStorage at
// once (the copy in this browser) and, after a short pause, to the server (the durable copy,
// POST /api/rascunhos-*). Leaving the tab (visibilitychange) or the page (pagehide) sends at once.
// The notebook (Caderno) keeps its own drafts: sessionStorage plus the server's note save,
// because contract section 3 keeps note text out of localStorage.
// Drafts never hold keys: password fields and key-like names or values are not kept anywhere.
window.Rascunhos = (() => {
  const PREFIXO = 'vlado:rascunho-tela:';
  const PAUSA = 1200;
  // keepalive bodies are capped by browsers (64 KB); larger drafts stay in this browser on pagehide.
  const KEEPALIVE = 60000;
  const VALOR_DE_CHAVE = /\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|ANTHROPIC_API_KEY|OPENAI_API_KEY|ANTHROPIC_AUTH_TOKEN/;
  const CAMPO_PROIBIDO = /chave|key|senha|password|passwd|token|secret|segredo|credencia|api/i;
  const CAMPO = /^[a-z][a-z0-9_]{0,39}$/;
  const SEM_CHAVE = 'Rascunho não guardado: retire a chave de API, senha ou token do texto.';
  const SEM_REDE = 'Sem conexão — salvo neste navegador';
  // Templates with {name}, translated by i18n.js (keys in i18n_en.js), like the notebook's.
  const preencher = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const controles = new Set();
  let encerrado = false;
  // Aggregate status for the header (Rascunhos.indicador). Each screen's line maps to one kind;
  // the most urgent kind across screens wins. Consumers render the text themselves.
  const TIPOS = {'': 'ocioso', 'Salvando…': 'salvando', 'Salvo às {hora}': 'salvo', [SEM_REDE]: 'sem_rede',
    [SEM_CHAVE]: 'sem_chave', 'Escolha acima qual rascunho manter para continuar salvando.': 'decidir',
    'Não foi possível guardar no servidor — salvo neste navegador. {erro}': 'erro'};
  const URGENCIA = ['decidir', 'sem_chave', 'erro', 'sem_rede', 'salvando', 'salvo', 'ocioso'];
  const situacoes = new Map(), ouvintes = new Set();
  let ultimaHora = null;
  function agregado() {
    let tipo = 'ocioso', telas = 0;
    for (const [controle, s] of situacoes) {
      const atual = controle.estado().decidir ? 'decidir' : s;
      if (URGENCIA.indexOf(atual) < URGENCIA.indexOf(tipo)) tipo = atual;
      if (['salvando', 'sem_rede', 'erro'].includes(atual) || controle.estado().pendente) telas++;
    }
    return {tipo, hora: ultimaHora, telas};
  }
  function notificar() {
    const dados = agregado();
    for (const fn of ouvintes) { try { fn(dados); } catch { /* A consumer error never stops saving. */ } }
    try { document.dispatchEvent(new CustomEvent('vlado:rascunho-estado', {detail: dados})); } catch { /* Old engines. */ }
  }
  const indicador = {
    estado: agregado,
    assinar(fn) { if (typeof fn !== 'function') return () => {}; ouvintes.add(fn); fn(agregado()); return () => ouvintes.delete(fn); },
  };
  // The account that owns the copies in this browser. In the modes with accounts (piloto,
  // local-contas) it comes from /api/sessao, like the notebook's; until it is known nothing is read
  // from or written to localStorage, so one account never sees another account's unsent text.
  const CONTA = /^[a-z0-9]{1,64}$/;
  let contaSessao = null, pedidoConta = null;
  const conta = () => document.body.dataset.conta || (document.body.dataset.modo === 'local' ? 'local' : contaSessao);
  function contaPronta() {
    if (conta()) return Promise.resolve(conta());
    if (!pedidoConta) {
      pedidoConta = fetch('/api/sessao').then(resposta => resposta.ok ? resposta.json() : null)
        .then(dados => { const id = dados?.conta?.id; if (typeof id === 'string' && CONTA.test(id)) contaSessao = id; })
        .catch(() => { /* Unknown account: this browser keeps no copy; the server copy goes on. */ })
        .finally(() => { pedidoConta = null; });
    }
    return pedidoConta.then(conta);
  }
  const area = () => { try { return window.localStorage || null; } catch { return null; } };
  const chave = alvo => conta() ? `${PREFIXO}${conta()}:${alvo.caso}:${alvo.tela}` : null;
  // Two tabs on the same draft (docs/design/componentes.md#rascunho-duas-abas): each tab keeps its OWN copy (`<chave>#<aba>`), besides the shared one that restoring reads, so
  // the last tab to type never overwrites the other's. `ABA` is a NEW id on every page load: the browser copies sessionStorage when a tab is duplicated, so an id kept there would be the
  // same in both windows, and with no network their copies would be one (B's replaced by A's, no tab warned). sessionStorage keeps only the id of the PREVIOUS load, ABA_ANTERIOR,
  // so a reload can recover the tab's own unsent copy (`carregar`); a duplicated tab finds there the id of a tab that is still alive, and takes only copies marked closed.
  const ABA = Math.random().toString(36).slice(2, 12) + Date.now().toString(36);
  const ABA_ANTERIOR = (() => {
    try { const guardada = window.sessionStorage?.getItem('vlado:aba') || null; window.sessionStorage?.setItem('vlado:aba', ABA); return guardada && guardada !== ABA ? guardada : null; } catch { return null; }
  })();
  const RESOLVIDO = 'resolvido';   // `<chave>#resolvido`: the choice one tab made, for the other to follow
  const plano = valor => valor === null || ['string', 'number', 'boolean'].includes(typeof valor);
  function valido(conteudo) {
    return !!conteudo && typeof conteudo === 'object' && !Array.isArray(conteudo)
      && Object.entries(conteudo).every(([nome, valor]) => CAMPO.test(nome) && plano(valor));
  }
  function temChave(conteudo) {
    return Object.entries(conteudo).some(([nome, valor]) => CAMPO_PROIBIDO.test(nome) || (typeof valor === 'string' && VALOR_DE_CHAVE.test(valor)));
  }
  const vazio = conteudo => !conteudo || Object.entries(conteudo).every(([nome, valor]) => nome === 'contexto' || valor === null || valor === false || valor === '');
  const ordenado = conteudo => JSON.stringify(Object.keys(conteudo || {}).sort().map(nome => [nome, conteudo[nome]]));
  const igual = (a, b) => ordenado(a) === ordenado(b);
  function lerLocal(alvo) {
    try {
      const nome = chave(alvo);
      const dados = nome ? JSON.parse(area()?.getItem(nome) || 'null') : null;
      return dados && valido(dados.conteudo) && Number.isInteger(dados.versao) && typeof dados.em === 'string' ? dados : null;
    } catch { return null; }
  }
  function gravarLocal(alvo, dados) {
    const nome = chave(alvo);
    if (encerrado || !nome) return;
    try { area()?.setItem(nome, JSON.stringify(dados)); } catch { /* Full or blocked: the server copy goes on. */ }
  }
  // This draft's copies of the tabs (`<chave>#<aba>`, and the settled choice): they go with the draft when it is sent or discarded.
  function chavesDeCopias(alvo) {
    const base = alvo && chave(alvo), armazenamento = area(), nomes = [];
    if (!base || !armazenamento) return nomes;
    for (let i = 0; i < armazenamento.length; i++) { const nome = armazenamento.key(i); if (nome?.startsWith(`${base}#`)) nomes.push(nome); }
    return nomes;
  }
  // `todas: false` (the field was emptied here): only this tab's copy and the shared one go; another tab's unsent copy stays for the choice.
  function removerLocal(alvo, todas = true) {
    const nome = chave(alvo); if (!nome) return;
    try {
      for (const copia of chavesDeCopias(alvo)) if (todas || copia === `${nome}#${ABA}`) area()?.removeItem(copia);
      area()?.removeItem(nome);
    } catch { /* Nothing kept. */ }
  }
  function hora(iso) {
    const data = new Date(iso);
    return Number.isNaN(data.getTime()) ? '' : `${String(data.getHours()).padStart(2, '0')}:${String(data.getMinutes()).padStart(2, '0')}`;
  }
  // UTF-8 size (keepalive caps bytes, not characters).
  const bytes = texto => encodeURIComponent(texto).replace(/%[0-9A-F]{2}/g, '.').length;
  // The browser caps ALL keepalive requests in flight of a page at 64 KB together (not each one): `emCurso` counts the bytes of the ones started and not answered yet.
  let emCurso = 0;
  // A keepalive save the server never answers ends by time, as no connection (the copy in this browser stays pending), instead of staying "in flight" for ever.
  const PRAZO_KEEPALIVE = 15000;
  // Same as api(), plus keepalive so a save started on pagehide survives the page.
  async function pedir(operacao, dados, manter = false) {
    const corpo = manter ? JSON.stringify(dados) : '';
    const tamanho = manter ? bytes(corpo) : 0;
    // Too big for keepalive (alone or with the ones already in flight): a normal request (may not
    // finish if the page closes; the copy in this browser stays pending and is offered on the next opening).
    if (!manter || emCurso + tamanho > KEEPALIVE) return api(operacao, dados);
    emCurso += tamanho;
    const controle = typeof AbortController === 'function' ? new AbortController() : null;
    let relogio = null, resposta, resultado;
    const prazo = new Promise((_, falha) => { relogio = setTimeout(() => { try { controle?.abort(); } catch { /* Nothing to abort. */ } falha(new Error('Sem resposta do servidor.')); }, PRAZO_KEEPALIVE); });
    try {
      try {
        resposta = await Promise.race([fetch(`/api/${operacao}`, {method: 'POST', keepalive: true, ...(controle ? {signal: controle.signal} : {}),
          headers: {'Content-Type': 'application/json', 'X-Session-Token': token}, body: corpo}), prazo]);
      } catch (causa) { throw Object.assign(new Error('Sem conexão com o servidor.'), {rede: true, cause: causa}); }
      try { resultado = await Promise.race([resposta.json(), prazo]); } catch (causa) { throw Object.assign(new Error('Sem conexão com o servidor.'), {rede: true, cause: causa}); }
    } finally { clearTimeout(relogio); emCurso -= tamanho; prazo.catch(() => {}); }
    if (!resposta.ok) throw Object.assign(new Error(resultado.erro || ''), {result: resultado});
    return resultado;
  }

  // `alvo()` -> {caso, tela} or null; `ler()` -> flat fields; `aplicar(conteudo)` puts them back.
  // `ancora` is where the status line and the restore offer appear (right after it).
  // `compativel(conteudo)` may refuse a draft written for another item of the same screen.
  function registrar({origem, ancora, alvo, ler, aplicar, compativel = () => true}) {
    const estado = element('p', '', 'small rascunho-estado');
    estado.setAttribute('role', 'status'); estado.setAttribute('aria-live', 'polite'); estado.hidden = true;
    const oferta = element('div', undefined, 'rascunho-oferta notice'); oferta.hidden = true;
    // The notice of the other tab (never takes the focus) and the live line for what a choice did.
    const aviso = element('p', '', 'rascunho-aviso-abas notice'); aviso.setAttribute('role', 'status'); aviso.hidden = true;
    const anuncio = element('p', '', 'small rascunho-anuncio'); anuncio.setAttribute('role', 'status'); anuncio.hidden = true;
    ancora.after(estado, aviso, oferta, anuncio);
    let controle = null, atual = null, versao = 0, timer = null, emVoo = null, denovo = false, decidir = false, sequencia = 0, semRede = false, abrindo = null;
    // `despedida`: what leaving the page asked to send while a save was still in flight; it goes with keepalive the moment that save ends (a timer would not survive the page).
    let despedida = null;
    // A5: when this tab opened the target (copies older than that are the restore's business), the notes "Na outra aba: …" under fields, and whether the notice was shown.
    let abertoEm = Date.now(), avisou = false, notas = [], bloco = false;
    // `ultimo`: the fields last read for the current target. Leaving a target sends this, not
    // ler(), because the caller may already have put another target's text in the field.
    // `alheio`: the server holds a draft of another item of this screen; closing does not discard it.
    let ultimo = null, alheio = false;
    const concluidos = new Map();  // targets finished while a save was in flight -> content sent
    const nomeAlvo = a => `${a.caso}\n${a.tela}`;
    const mesmo = a => !!a && !!atual && a.caso === atual.caso && a.tela === atual.tela;
    function mostrar(texto, vars) {
      estado.textContent = texto ? preencher(texto, vars) : ''; estado.hidden = !texto;
      const tipo = TIPOS[texto || ''] || 'erro';
      if (tipo === 'salvo' && vars?.hora) ultimaHora = vars.hora;
      if (controle) { situacoes.set(controle, tipo); notificar(); }
    }
    function fecharOferta() { decidir = false; bloco = false; oferta.hidden = true; oferta.replaceChildren(); }
    function perguntar(texto, vars, opcoes) {
      decidir = true; oferta.replaceChildren(element('p', preencher(texto, vars)));
      const acoes = element('div', undefined, 'actions');
      for (const [rotulo, acao, classe] of opcoes) {
        const botao = element('button', rotulo, classe); botao.type = 'button';
        botao.addEventListener('click', () => { fecharOferta(); acao(); });
        acoes.append(botao);
      }
      oferta.append(acoes); oferta.hidden = false;
    }

    // ---- A5: a mesma tela aberta em duas abas (docs/design/componentes.md#rascunho-duas-abas). Cada aba tem a própria cópia; sem rede e com a outra aba editando, as duas
    // avisam; ao voltar a rede, se as cópias diferem, o envio para e a pessoa escolhe com as duas versões à vista. A escolha de uma aba vale para a outra.
    const idHora = iso => { const d = new Date(iso || ''); if (Number.isNaN(d.getTime())) return '--:--'; const h = String(d.getHours()).padStart(2, '0'), m = String(d.getMinutes()).padStart(2, '0'); return window.I18N?.idioma?.() === 'en' ? `${h}:${m}` : `${h}h${m}`; };
    const chaveAba = (a, aba = ABA) => { const n = a && chave(a); return n ? `${n}#${aba}` : null; };
    const lerPropria = (a, aba = ABA) => { try { const n = chaveAba(a, aba); return n ? JSON.parse(area()?.getItem(n) || 'null') : null; } catch { return null; } };
    function gravarPropria(a, dados) { const n = chaveAba(a); if (encerrado || !n) return; try { area()?.setItem(n, JSON.stringify({...dados, aba: ABA})); } catch { /* Full or blocked. */ } }
    function lerOutras(a) {
      const saida = [];
      for (const nome of chavesDeCopias(a)) {
        const aba = nome.slice(chave(a).length + 1);
        if (aba === ABA || aba === RESOLVIDO) continue;
        try { const d = JSON.parse(area().getItem(nome)); if (d && valido(d.conteudo) && typeof d.em === 'string') saida.push({...d, aba}); } catch { /* A broken copy is not a version. */ }
      }
      return saida.sort((x, y) => (Date.parse(y.em) || 0) - (Date.parse(x.em) || 0));
    }
    // The other tabs' copies still unsent, edited after this tab opened the target (older ones are the restore's business), that differ from what is in this tab.
    function outrasDivergentes() {
      if (!atual) return [];
      const meu = ler();
      return lerOutras(atual).filter(o => o.pendente && (Date.parse(o.em) || 0) >= abertoEm && !igual(o.conteudo, meu));
    }
    const campoDe = nome => document.getElementById(nome.replace(/_/g, '-'));
    function rotuloDe(nome) {
      const el = campoDe(nome), rotulo = el && (document.querySelector(`label[for="${el.id}"]`) || null);
      return (rotulo?.textContent || el?.getAttribute?.('aria-label') || nome.replace(/_/g, ' ')).trim();
    }
    function anunciar(texto, vars) { anuncio.textContent = texto ? preencher(texto, vars) : ''; anuncio.hidden = !texto; }
    function limparNotas() { for (const n of notas) n.remove?.(); notas = []; }
    function focarCampo(inicio = false) {
      const campo = origem.matches?.('textarea,input,select') ? origem : origem.querySelector?.('textarea,input:not([type=hidden]):not([type=file]),select');
      campo?.focus?.(); if (inicio) campo?.setSelectionRange?.(0, 0);
    }
    function desenharBloco() {
      const outras = outrasDivergentes();
      if (!outras.length) { fecharOferta(); return; }
      const outra = outras[0], meu = ler(), minha = lerPropria(atual), meuEm = minha?.em || new Date().toISOString();
      const nova = (Date.parse(outra.em) || 0) > (Date.parse(meuEm) || 0) ? 'outra' : 'minha';
      bloco = true; decidir = true; aviso.hidden = true; oferta.replaceChildren();
      const titulo = element('p', undefined, 'rascunho-bloco-titulo'), sinal = element('span', '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true');
      titulo.append(sinal, ' ', element('span', preencher('Este rascunho mudou em duas abas enquanto você estava sem conexão.')));
      const diferem = Object.keys({...meu, ...outra.conteudo}).filter(k => k !== 'contexto' && (meu[k] ?? '') !== (outra.conteudo[k] ?? ''));
      const copias = element('div', undefined, 'rascunho-bloco-copias');
      const cartao = (rubrica, conteudo, em, recente) => {
        const c = element('section', undefined, 'rascunho-bloco-copia');
        c.append(element('h4', preencher(rubrica), 'small'), element('p', preencher(recente ? 'Editado às {hora}, mais recente' : 'Editado às {hora}', {hora: idHora(em)}), 'small'));
        for (const k of diferem) {
          if (diferem.length > 1) c.append(element('p', rotuloDe(k), 'small rascunho-copia-rotulo'));
          const v = conteudo[k], sem = v === undefined || v === null || v === '' || v === false;
          const p = element('p', sem ? preencher('(vazio)') : String(v), sem ? 'small rascunho-copia-vazio' : 'rascunho-copia-texto is-recolhido');
          if (!sem) { p.style.whiteSpace = 'pre-wrap'; p.style.maxHeight = '9em'; p.style.overflow = 'hidden'; }
          c.append(p);
          if (!sem && (String(v).split('\n').length > 6 || String(v).length > 400)) {
            const mais = element('button', preencher('Mostrar tudo'), 'link-botao'); mais.type = 'button'; mais.setAttribute('aria-expanded', 'false');
            mais.addEventListener('click', () => { const aberto = mais.getAttribute('aria-expanded') === 'true'; mais.setAttribute('aria-expanded', String(!aberto)); mais.textContent = preencher(aberto ? 'Mostrar tudo' : 'Mostrar menos'); p.style.maxHeight = aberto ? '9em' : 'none'; p.classList.toggle('is-recolhido', aberto); });
            c.append(mais);
          }
        }
        return c;
      };
      copias.append(cartao('DESTA ABA', meu, meuEm, nova === 'minha'), cartao(outra.fechada ? 'DA OUTRA ABA (FECHADA)' : 'DA OUTRA ABA', outra.conteudo, outra.em, nova === 'outra'));
      const acoes = element('div', undefined, 'actions rascunho-bloco-acoes');
      const botao = (rotulo, modo, classe) => { const b = element('button', preencher(rotulo), classe); b.type = 'button'; b.dataset.escolha = modo; b.addEventListener('click', () => escolher(modo, outra, b)); acoes.append(b); };
      botao('Manter a desta aba', 'minha', ''); botao('Usar a da outra aba', 'outra', 'secondary');
      if (!vazio(meu) && !vazio(outra.conteudo)) botao('Manter as duas', 'juntas', 'secondary');
      oferta.append(titulo, element('p', preencher('Nada foi apagado. Escolha o que fica.')), copias);
      if (outras.length > 1) oferta.append(element('p', preencher(outras.length === 2 ? 'Há mais {n} versão, de outra aba, editada às {hora}.' : 'Há mais {n} versões, de outras abas, a mais recente editada às {hora}.', {n: outras.length - 1, hora: idHora(outras[1].em)}), 'small'));
      oferta.append(acoes, element('p', preencher('Enquanto você não escolhe, esta aba não salva no servidor.'), 'small'));
      oferta.hidden = false;
    }
    // "Manter as duas": nos campos de texto, o desta aba, uma linha com a hora da outra e o texto dela; nos campos de escolha, fica o desta aba e uma nota diz o da outra.
    function juntar(meu, outra) {
      const novo = {...meu}, notasNovas = [];
      for (const k of Object.keys({...meu, ...outra.conteudo})) {
        if (k === 'contexto') continue;
        const a = meu[k] ?? '', b = outra.conteudo[k] ?? '';
        if (a === b) continue;
        // sem o campo na página (a pergunta tem controle próprio), texto é texto
        const el = campoDe(k), texto = !el || el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && ['text', 'search', 'url', 'email', ''].includes(el.type || 'text'));
        if (texto && typeof a === 'string' && typeof b === 'string') novo[k] = !a ? b : !b ? a : `${a}\n\n${preencher('— Da outra aba, editado às {hora} —', {hora: idHora(outra.em)})}\n${b}`;
        else if (el) notasNovas.push([el, b]);
      }
      return {novo, notasNovas};
    }
    async function escolher(modo, outra, clicado) {
      for (const b of oferta.querySelectorAll('button')) b.disabled = true;
      if (clicado) clicado.textContent = preencher('Salvando…');
      const meu = ler(), agora = new Date().toISOString();
      let final = meu, texto = 'Rascunho desta aba mantido e salvo.', pendentesDeNota = [];
      parar(); bloco = false; fecharOferta();
      if (modo === 'outra') { aplicar(outra.conteudo); final = ler(); texto = 'Rascunho da outra aba aplicado e salvo.'; }
      else if (modo === 'juntas') { const junto = juntar(meu, outra); aplicar(junto.novo); final = ler(); pendentesDeNota = junto.notasNovas; texto = 'As duas versões ficaram no campo. Apague o que não quiser.'; }
      limparNotas();
      for (const [el, valor] of pendentesDeNota) {
        const rotulo = el.tagName === 'SELECT' ? ([...el.options].find(o => o.value === valor)?.textContent || valor) : (valor === true ? '✓' : valor === false ? '—' : valor);
        const nota = element('p', preencher('Na outra aba: {valor}', {valor: String(rotulo)}), 'small rascunho-nota-outra'); el.after(nota); notas.push(nota);
        el.addEventListener('input', () => nota.remove(), {once: true});
      }
      ultimo = final;
      gravarLocal(atual, {conteudo: final, versao, em: agora, pendente: true}); gravarPropria(atual, {conteudo: final, em: agora, pendente: true, semRede});
      // a outra aba segue a escolha e a cópia dela sai; em três abas ou mais, cada escolha resolve um par
      try {
        area()?.setItem(`${chave(atual)}#${RESOLVIDO}`, JSON.stringify({aba: ABA, para: outra.aba, em: agora, conteudo: final}));
        area()?.removeItem(chaveAba(atual, outra.aba));
      } catch { /* Without storage there is no copy to settle. */ }
      anunciar(texto); focarCampo(modo === 'juntas'); parar();
      await enviar();
      if (semRede && !bloco) anunciar('Ainda sem conexão. A sua escolha vale quando a conexão voltar.');
    }
    // The other tab chose: follow it (its text is the draft now), say so, and go on to the next pair if there is one.
    function resolvidaPelaOutra(bruto) {
      let r = null; try { r = JSON.parse(bruto || 'null'); } catch { /* Not a choice. */ }
      if (!r || r.para !== ABA || !atual) { if (bloco) desenharBloco(); return; }
      parar(); bloco = false; fecharOferta(); aviso.hidden = true; avisou = false; limparNotas();
      aplicar(r.conteudo || {}); parar(); ultimo = ler();
      gravarLocal(atual, {conteudo: ultimo, versao, em: r.em, pendente: false}); gravarPropria(atual, {conteudo: ultimo, em: r.em, pendente: false, semRede});
      anunciar('O rascunho foi resolvido na outra aba às {hora}.', {hora: idHora(r.em)});
      if (outrasDivergentes().length) desenharBloco();
    }
    // `storage` only reaches the OTHER tabs: another tab wrote (or removed) a copy of this very draft.
    function outraAba(e) {
      if (encerrado || !atual) return;
      const base = chave(atual);
      if (!base || typeof e.key !== 'string' || !e.key.startsWith(`${base}#`)) return;
      if (e.key === `${base}#${RESOLVIDO}`) { resolvidaPelaOutra(e.newValue); return; }
      if (bloco) { desenharBloco(); return; }
      const outras = outrasDivergentes();
      if (avisou && !outras.length) { avisou = false; aviso.hidden = true; return; }
      if (decidir || avisou || !outras.length) return;
      if (semRede || outras.some(o => o.semRede)) { avisou = true; aviso.textContent = preencher('Este rascunho também está aberto em outra aba. Sem conexão, cada aba guarda a sua cópia. Quando a conexão voltar, você escolhe qual fica.'); aviso.hidden = false; }
    }
    // The page is leaving: the copy of this tab says it is closed (the other tab shows "DA OUTRA ABA (FECHADA)").
    function fechou() { const p = atual && lerPropria(atual); if (p) gravarPropria(atual, {...p, fechada: true}); }
    function parar() { clearTimeout(timer); timer = null; }
    function agendar() { parar(); timer = setTimeout(() => { timer = null; enviar(); }, PAUSA); }
    // Copy in this browser at once, then the server after the pause. While a restore or conflict
    // choice is on screen nothing is written, so the older draft cannot be overwritten silently.
    function mudou() {
      if (encerrado) return;
      const alvoAgora = alvo();
      if (!alvoAgora) return;
      // First keystroke on a target not opened yet: open it (may offer a draft), then save.
      if (!mesmo(alvoAgora)) { abrir().then(() => { if (mesmo(alvoAgora) && !decidir) mudou(); }); return; }
      if (decidir) { mostrar('Escolha acima qual rascunho manter para continuar salvando.'); if (bloco) desenharBloco(); return; }   // o bloco mostra o que está no campo agora
      const conteudo = ler();
      if (temChave(conteudo)) { parar(); removerLocal(atual); ultimo = null; mostrar(SEM_CHAVE); return; }
      ultimo = conteudo; alheio = false; anuncio.hidden = true;
      const agora = new Date().toISOString();
      gravarLocal(atual, {conteudo, versao, em: agora, pendente: true});
      gravarPropria(atual, {conteudo, em: agora, pendente: true, semRede});
      if (avisou && !outrasDivergentes().length) { avisou = false; aviso.hidden = true; }   // as cópias ficaram iguais: nada a escolher
      agendar();
    }
    async function enviar(manter = false, fixo = null) {
      // The version comes from the server read in abrir(): never save before it answers.
      if (abrindo && !manter) await abrindo;
      if (encerrado || decidir || !atual) return;
      // Back from being offline with another tab holding a different unsent copy: nothing goes to the server until the person chooses.
      if (!manter && semRede && !emVoo && outrasDivergentes().length) { parar(); desenharBloco(); return; }
      if (emVoo) { denovo = true; if (manter && fixo) despedida = fixo; return emVoo; }
      const alvoEnvio = atual, conteudo = fixo || ler(), versaoAntes = versao;
      if (temChave(conteudo)) return;
      if (vazio(conteudo)) { removerLocal(alvoEnvio, false); if (versao) await descartarServidor(alvoEnvio, ultimo); mostrar(''); return; }
      mostrar('Salvando…');
      emVoo = (async () => {
        try {
          const resultado = await pedir('rascunhos-salvar', {caso: alvoEnvio.caso, tela: alvoEnvio.tela, versao, conteudo}, manter);
          if (!mesmo(alvoEnvio)) {
            if (concluidos.has(nomeAlvo(alvoEnvio))) {
              concluidos.delete(nomeAlvo(alvoEnvio));
              api('rascunhos-descartar', {caso: alvoEnvio.caso, tela: alvoEnvio.tela, versao: resultado.versao}).catch(() => {});
            }
            return;
          }
          versao = resultado.versao; semRede = false;
          const local = lerLocal(alvoEnvio);
          if (local) gravarLocal(alvoEnvio, {...local, versao, pendente: !igual(local.conteudo, conteudo)});
          const propria = lerPropria(alvoEnvio);
          if (propria) gravarPropria(alvoEnvio, {...propria, pendente: !igual(propria.conteudo, conteudo), semRede: false});
          limparNotas();
          mostrar('Salvo às {hora}', {hora: hora(resultado.atualizado_em_utc || new Date().toISOString())});
        } catch (erro) {
          if (!mesmo(alvoEnvio)) {
            // The text was sent while this save was in flight and the save failed: nobody else discards the draft saved before it (or this one, if it did reach the server), so it is not offered again.
            if (concluidos.has(nomeAlvo(alvoEnvio))) { concluidos.delete(nomeAlvo(alvoEnvio)); descartarServidor(alvoEnvio, conteudo, versaoAntes).catch(() => {}); }
            return;
          }
          if (erro.rede) { semRede = true; const propria = lerPropria(alvoEnvio); if (propria) gravarPropria(alvoEnvio, {...propria, semRede: true}); mostrar(SEM_REDE); return; }
          const resposta = erro.result || {};
          if (resposta.codigo === 'rascunho_conflito' && resposta.atual) { conflito(resposta.atual, conteudo); return; }
          if (resposta.codigo === 'rascunho_com_chave') { removerLocal(alvoEnvio); mostrar(SEM_CHAVE); return; }
          mostrar('Não foi possível guardar no servidor — salvo neste navegador. {erro}', {erro: erro.message});
        }
      })();
      try { await emVoo; } finally {
        emVoo = null;
        if (denovo) {
          denovo = false;
          const ultimaDespedida = despedida; despedida = null;
          if (ultimaDespedida && !decidir && !encerrado && atual) enviar(true, ultimaDespedida).catch(() => {});
          else if (!manter && !decidir) agendar();
        }
      }
    }
    // Another tab or window wrote first: nothing was overwritten; the writer chooses.
    function conflito(servidor, meu) {
      versao = servidor.versao;
      if (servidor.conteudo && igual(servidor.conteudo, meu)) {
        const local = lerLocal(atual);
        if (local) gravarLocal(atual, {...local, versao, pendente: !igual(local.conteudo, meu)});
        mostrar('Salvo às {hora}', {hora: hora(servidor.atualizado_em_utc)}); return;
      }
      mostrar('');
      perguntar('Este rascunho mudou em outra aba ou janela. Qual versão manter?', {}, [
        ['Manter o desta aba', () => enviar(), ''],
        ['Usar o da outra aba', () => {
          aplicar(servidor.conteudo || {});
          gravarLocal(atual, {conteudo: ler(), versao, em: servidor.atualizado_em_utc || new Date().toISOString(), pendente: false});
          mostrar(servidor.conteudo ? 'Salvo às {hora}' : '', {hora: hora(servidor.atualizado_em_utc)});
        }, 'secondary']]);
    }
    // On a conflict, another tab wrote after this one: its draft stays unless it is what this tab knew.
    async function descartarServidor(alvoDescarte, conhecido, versaoInicial = versao) {
      let versaoDescarte = versaoInicial;
      for (let tentativa = 0; tentativa < 2; tentativa++) {
        try { const r = await api('rascunhos-descartar', {caso: alvoDescarte.caso, tela: alvoDescarte.tela, versao: versaoDescarte}); if (mesmo(alvoDescarte)) versao = r.versao; return; }
        catch (erro) {
          const resposta = erro.result || {};
          if (resposta.codigo !== 'rascunho_conflito' || !resposta.atual) return;
          if (mesmo(alvoDescarte)) versao = resposta.atual.versao;
          if (resposta.atual.descartado || !conhecido || !igual(resposta.atual.conteudo, conhecido)) return;
          versaoDescarte = resposta.atual.versao;
        }
      }
    }
    // Leaving the tab or page: send at once what is still only in this browser.
    function despedir() {
      if (!atual || decidir) return;
      const local = lerLocal(atual);
      const conteudo = ultimo || (local?.pendente ? local.conteudo : null);
      if ((timer || local?.pendente) && conteudo) { parar(); enviar(true, conteudo).catch(() => {}); }
    }
    // Called when the screen opens or its target changes: offers a newer draft back.
    function abrir() {
      const novo = alvo();
      if (novo && mesmo(novo)) return abrindo || Promise.resolve();
      despedir(); fecharOferta(); mostrar('');
      atual = novo ? {caso: novo.caso, tela: novo.tela} : null; versao = 0; semRede = false; ultimo = null; alheio = false; despedida = null;
      abertoEm = Date.now(); avisou = false; aviso.hidden = true; anunciar(''); limparNotas();
      const pedido = ++sequencia;
      if (!atual || encerrado) { abrindo = null; return Promise.resolve(); }
      const promessa = carregar(novo, pedido).finally(() => { if (pedido === sequencia) abrindo = null; });
      abrindo = promessa;
      return promessa;
    }
    async function carregar(novo, pedido) {
      await contaPronta();
      if (pedido !== sequencia || !mesmo(novo)) return;
      const local = lerLocal(atual);
      let servidor = null;
      try { servidor = await api('rascunhos-ler', {caso: atual.caso, tela: atual.tela}); } catch (erro) { if (erro.rede) semRede = true; }
      if (pedido !== sequencia || !mesmo(novo)) return;
      versao = servidor ? servidor.versao : (local?.versao || 0);
      alheio = !!(servidor?.conteudo && !servidor.descartado && valido(servidor.conteudo) && !compativel(servidor.conteudo));
      const candidatos = [];
      if (servidor?.conteudo && !servidor.descartado && valido(servidor.conteudo)) candidatos.push({conteudo: servidor.conteudo, em: servidor.atualizado_em_utc || ''});
      // The local copy counts while unsent, or when the server could not answer. A discard (the question went out) is newer than a copy that knew an older version AND was written before it: that copy is the question
      // that went out. A copy with no known version (0), or written after the discard, is what was typed since the last question went out (here, with the server not answering, or after another device sent its own) and
      // it must come back. The two times come from two clocks (the browser's and the server's); with either unreadable the copy is taken as older, as before.
      const depoisDoDescarte = (Date.parse(local?.em) || 0) > (Date.parse(servidor?.atualizado_em_utc) || Infinity);
      if (local && (local.pendente || !servidor) && !(servidor?.descartado && local.versao > 0 && local.versao < servidor.versao && !depoisDoDescarte)) candidatos.push({conteudo: local.conteudo, em: local.em});
      // A reload of this tab: its own unsent copy of the previous load (marked closed when the page left) comes first, even if another tab wrote the shared copy after it
      const anterior = ABA_ANTERIOR ? lerPropria(atual, ABA_ANTERIOR) : null;
      if (anterior?.pendente && anterior.fechada && valido(anterior.conteudo) && typeof anterior.em === 'string') {
        candidatos.push({conteudo: anterior.conteudo, em: anterior.em, propria: true});
        try { area()?.removeItem(chaveAba(atual, ABA_ANTERIOR)); } catch { /* Nothing kept. */ }
      }
      candidatos.sort((a, b) => (b.propria ? 1 : 0) - (a.propria ? 1 : 0) || (Date.parse(b.em) || 0) - (Date.parse(a.em) || 0));
      const melhor = candidatos.find(c => !vazio(c.conteudo) && compativel(c.conteudo));
      if (servidor?.descartado && !local?.pendente) removerLocal(atual);
      if (semRede) mostrar(SEM_REDE);
      if (!melhor || igual(melhor.conteudo, ler())) return;
      perguntar('Há um rascunho de {hora} que não foi enviado. Restaurar?', {hora: hora(melhor.em)}, [
        ['Restaurar rascunho', () => {
          aplicar(melhor.conteudo);
          ultimo = ler();
          gravarLocal(atual, {conteudo: ultimo, versao, em: new Date().toISOString(), pendente: true});
          enviar();
        }, ''],
        ['Descartar rascunho', () => { removerLocal(atual); if (versao) descartarServidor(atual, melhor.conteudo); mostrar(''); }, 'secondary']]);
    }
    // The text was sent or saved for real: the draft is no longer needed.
    function concluir() {
      parar(); fecharOferta(); mostrar(''); aviso.hidden = true; avisou = false; anunciar(''); limparNotas();
      if (!atual) return;
      const feito = atual;
      if (!alheio) {
        removerLocal(feito);
        if (emVoo) concluidos.set(nomeAlvo(feito), true);
        else if (versao) descartarServidor(feito, ultimo);
      }
      atual = null; versao = 0; abrindo = null; ultimo = null; alheio = false; despedida = null; ++sequencia;
    }
    // Forget the target without discarding (the next abrir() reads it again).
    function soltar() { despedir(); parar(); fecharOferta(); mostrar(''); aviso.hidden = true; avisou = false; limparNotas(); atual = null; versao = 0; ultimo = null; alheio = false; despedida = null; ++sequencia; }
    // Would leaving the page lose what is on the screen? Not when this browser's own copy already holds exactly that text: each keystroke writes it there, and leaving the page sends it to the server.
    // Yes while a choice between two drafts is open (nothing is written meanwhile), for text that looks like a key (never kept), and with no storage or no account known yet.
    function guardado() {
      if (!atual || decidir) return false;
      const local = lerLocal(atual);
      return !!local && igual(local.conteudo, ler());
    }
    origem.addEventListener('input', mudou);
    origem.addEventListener('change', mudou);
    controle = {abrir, concluir, soltar, enviar, despedir, parar, outraAba, fechou, guardado, estado: () => ({alvo: atual, versao, pendente: !!timer, semRede, decidir})};
    controles.add(controle);
    return controle;
  }
  // Flat fields of a form, by id (dashes become underscores). Password, file and key-like
  // fields are never read.
  function campos(forms) {
    return forms.flatMap(form => [...form.querySelectorAll('input[id], textarea[id], select[id]')]).filter(el => {
      const nome = el.id.replace(/-/g, '_');
      return !['password', 'file', 'hidden', 'submit', 'button'].includes(el.type) && CAMPO.test(nome) && !CAMPO_PROIBIDO.test(nome);
    }).slice(0, 49);
  }
  const marcavel = el => el.type === 'checkbox' || el.type === 'radio';
  function lerFormulario(forms) {
    const dados = {};
    for (const el of campos(forms)) dados[el.id.replace(/-/g, '_')] = marcavel(el) ? !!el.checked : String(el.value ?? '');
    return dados;
  }
  function aplicarFormulario(forms, conteudo) {
    for (const el of campos(forms)) {
      const nome = el.id.replace(/-/g, '_');
      if (!(nome in conteudo)) continue;
      if (marcavel(el)) el.checked = !!conteudo[nome]; else el.value = conteudo[nome] ?? '';
      el.dispatchEvent(new Event('input', {bubbles: true}));  // counters and "unsaved" checks follow
    }
  }
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') for (const c of controles) c.despedir(); });
  window.addEventListener('pagehide', () => { for (const c of controles) { c.despedir(); c.fechou(); } });
  window.addEventListener('storage', evento => { for (const c of controles) c.outraAba(evento); });
  window.addEventListener('online', () => { for (const c of controles) if (c.estado().semRede) c.enviar(); });
  // Sign-out: stop saving and leave nothing of these drafts in this browser.
  function limparTudo() {
    encerrado = true;
    for (const c of controles) c.parar();
    try {
      const armazenamento = area(), nomes = [];
      if (!armazenamento) return;
      for (let i = 0; i < armazenamento.length; i++) { const nome = armazenamento.key(i); if (nome?.startsWith(PREFIXO)) nomes.push(nome); }
      for (const nome of nomes) armazenamento.removeItem(nome);
    } catch { /* Storage blocked: nothing was kept. */ } finally { situacoes.clear(); ultimaHora = null; notificar(); }
  }
  // Stable short id of an item's identity text, so each item of a screen has its own draft
  // (tela `quadro-revisao/<id>`). Two 32-bit FNV-1a variants: 16 hex digits.
  function idItem(texto) {
    let a = 0x811c9dc5, b = 0x9e3779b9;
    for (const letra of String(texto)) { const n = letra.codePointAt(0); a = Math.imul(a ^ n, 16777619); b = Math.imul(b ^ n, 2246822507); }
    return (a >>> 0).toString(16).padStart(8, '0') + (b >>> 0).toString(16).padStart(8, '0');
  }
  return {registrar, lerFormulario, aplicarFormulario, limparTudo, indicador, idItem, PREFIXO, PAUSA};
})();
(() => {
  const dialog=$('continuidade-dialogo');
  let scope=null, preview=null, busy=false, sequence=0;
  function fail(message='') { $('continuidade-erro').textContent=message; $('continuidade-erro').hidden=!message; }
  function controls() {
    for(const control of $('continuidade-cadastro').elements) control.disabled=busy;
    $('continuidade-fechar').disabled=busy; $('continuidade-atualizar').disabled=busy;
    $('continuidade-usar').disabled=busy||!preview;
    // sem a confirmação do aviso de sigilo nesta apuração o cadastro fica desabilitado (a frase diz como liberar)
    const bloqueada=!!scope&&!!window.Documentos?.sigilo?.bloqueada(scope.caso);
    $('continuidade-cadastrar').disabled=busy||bloqueada;
    $('continuidade-sigilo-bloqueio').hidden=!bloqueada;$('continuidade-sigilo-bloqueio').textContent=bloqueada?window.Documentos.sigilo.frase():'';
  }
  window.Documentos?.sigilo?.aoMudar(()=>controls());
  window.mostrarCorpusNovo=(target,data)=>{
    target.replaceChildren(element('p',`${Leitura.quantidade(data.documentos_novos.length,'documento novo','documentos novos')} · ${data.total_documentos} no total.`));
    const list=element('ul',undefined,'document-list');
    for(const doc of data.documentos_novos){
      const row=element('li',Leitura.nome(doc));
      for(const warning of Leitura.lacunas(doc)) row.append(element('p',warning,'notice'));
      list.append(row);
    }
    target.append(list,element('p',data.rodada_atual?'Versão incorporada nesta rodada. As conferências anteriores foram preservadas; os novos achados começam pendentes.':'O comparativo usará a última resposta concluída desta conversa. As conferências anteriores serão preservadas; os novos achados começarão pendentes.','small'),
      Leitura.tecnicos(`${data.corpus_anterior} → ${data.corpus_novo} · comparação com ${data.rodada_anterior}`));
  };
  async function refresh(version=sequence){
    preview=null; $('continuidade-previa').hidden=true; controls();
    const result=await api('codex-corpus-previa',scope);
    if(version!==sequence||!dialog.open) return;
    preview=result; window.mostrarCorpusNovo($('continuidade-documentos'),result);
    $('continuidade-previa').hidden=false; controls();
  }
  $('codex-continuar-documentos').addEventListener('click',()=>{
    const current=window.estadoConversa(); if(current.ocupada||!current.conversa)return;
    scope={caso:current.caso,conversa:current.conversa}; preview=null; ++sequence;
    $('continuidade-cadastro').reset(); $('continuidade-previa').hidden=true;
    $('continuidade-recibo').hidden=true; $('continuidade-recibo').replaceChildren();
    $('continuidade-status').textContent='O cadastro registra os arquivos antes da próxima pergunta; não inicia a análise.';
    // o mesmo aviso de sigilo de Documentos, ligado à apuração desta conversa: forte e com a caixa até a pessoa confirmar nela
    window.Documentos?.sigilo?.registrarAlvo($('continuidade-aviso'),'continuidade-sigilo-caixa',scope.caso);
    fail(); controls(); dialog.showModal();
    window.Documentos?.sigilo?.garantir(scope.caso).then(()=>controls());
  });
  $('continuidade-fechar').addEventListener('click',()=>{if(!busy)dialog.close();});
  dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
  // fechar a retomada solta o aviso dela: o estado da apuração da conversa não fica na página (a Mesa segue com o da apuração que mostra)
  dialog.addEventListener('close',()=>{++sequence;scope=null;preview=null;window.Documentos?.sigilo?.soltarAlvo($('continuidade-aviso'));});
  $('continuidade-atualizar').addEventListener('click',async()=>{
    if(busy||!scope)return;busy=true;controls();fail();
    try{await refresh();$('continuidade-status').textContent='Confira a versão antes de usá-la na próxima pergunta.';}
    catch(error){fail(error.message);}finally{busy=false;controls();}
  });
  $('continuidade-cadastro').addEventListener('submit',async event=>{
    event.preventDefault();if(busy||!scope)return;
    const caso=scope.caso;   // a apuração desta conversa: fechar o diálogo no meio do envio não muda de quem é a recusa
    const files=[...$('continuidade-arquivos').files]; if(!files.length)return;
    if(files.reduce((n,f)=>n+f.size,0)>50*1024*1024){fail('O lote excede 50 MB. Divida os arquivos em lotes menores.');return;}
    busy=true;preview=null;controls();fail();$('continuidade-previa').hidden=true;
    $('continuidade-status').textContent='Cadastrando os arquivos e conferindo o recibo…';
    try{
      const arquivos=await Promise.all(files.map(encodeFile));
      const versaoSigilo=window.Documentos?.sigilo?.versaoParaEnviar(caso);
      const result=await api('codex-documentos-cadastrar',{...scope,arquivos,natureza:$('continuidade-natureza').value,...(versaoSigilo?{aviso_sigilo:versaoSigilo}:{})});
      if(result.recebidos!==files.length||result.arquivos.length!==files.length)throw new Error('Recibo incompleto; confira o cadastro antes de continuar.');
      const receipt=$('continuidade-recibo');receipt.replaceChildren(element('h3','Recibo do lote'),
        element('p',`${result.recebidos} recebidos · ${result.novos} novos · ${result.duplicados} duplicados.`));
      for(const file of result.arquivos){
        receipt.append(element('p',`${file.nome_recebido} · ${file.estado}`));
        if(file.extracao_pdf) receipt.append(element('p',`${file.extracao_pdf.paginas_com_texto} de ${file.extracao_pdf.paginas_pdf??'?'} páginas com texto. Estado: ${file.extracao_pdf.estado}.`,'small'));
      }
      receipt.append(Leitura.tecnicos(element('pre',JSON.stringify(result,null,2),'raw-briefing')));receipt.hidden=false;
      $('continuidade-arquivos').value='';$('continuidade-status').textContent='Lote cadastrado. A conversa ainda não mudou de versão.';
      try{await refresh();}catch(error){fail(error.message);}
    }catch(error){
      // o servidor recusou por falta da confirmação: o aviso forte volta com a caixa desmarcada e o foco nela
      if(error.result?.codigo==='aviso_sigilo_pendente'){window.Documentos?.sigilo?.recusado(error.result.parametros?.versao,caso);fail('Confirme o aviso para enviar estes documentos. Nada foi cadastrado.');$('continuidade-status').textContent='';}
      else{fail(error.message);$('continuidade-status').textContent='O recebimento não foi confirmado nesta tela. Confira os documentos cadastrados; reenvios identificam duplicatas.';}
    }
    finally{busy=false;controls();}
  });
  $('continuidade-usar').addEventListener('click',()=>{
    if(busy||!preview)return;
    try{window.selecionarCorpusNovo(preview);dialog.close();}catch(error){fail(error.message);}
  });
  window.mostrarComparativo=(target,data,chat)=>{
    const scope={caso:data.caso_id,rodada:data.rodada_atual,revisao:data.revisao_atual,geracao:'g1'};
    target.append(element('h3','O que mudou com os novos documentos'),element('p',data.limitacao,'small'));
    function section(title){const block=element('section',undefined,'comparison-section');block.append(element('h4',title));target.append(block);return block;}
    function openClaim(claim){
      const button=element('button','Ver achado e fontes','secondary');button.type='button';
      button.addEventListener('click',()=>window.abrirAchadosDaRodada(scope,claim.id).catch(error=>{button.after(element('p',error.message,'notice'));}));
      return button;
    }
    const evidence=section('Evidências novas');
    if(!data.evidencias_novas.length)evidence.append(element('p','Nenhuma evidência dos novos documentos foi publicada como suporte nesta rodada.','small'));
    for(const item of data.evidencias_novas){
      const block=element('article',undefined,'feedback-item');
      block.append(element('p',Leitura.fonte({...item,...item.localizador})),element('blockquote',item.trecho||'Fonte visual: consulte o original.'));
      const source=element('a','Abrir fonte lida nesta rodada');source.href='#fonte-'+item.referencia_atual;
      source.addEventListener('click',event=>{event.preventDefault();const card=$('fonte-'+item.referencia_atual);if(card){$('codex-painel-fontes').open=true;card.open=true;card.scrollIntoView({block:'center'});card.querySelector('blockquote').focus();}});
      const original=element('button','Baixar original','secondary');original.type='button';
      original.addEventListener('click',async()=>{
        original.disabled=true;try{download(await api('codex-original',{conversa:chat,referencia:item.referencia_atual},true),item.original.split('/').pop());}
        catch(error){block.append(element('p',error.message,'notice'));}finally{original.disabled=false;}
      });block.append(source,original);evidence.append(block);
    }
    for(const [kind,title]of [['alterada','Conclusões alteradas'],['pendencia_respondida','Pendências respondidas'],['nova','Achados novos'],['mantida','Conclusões mantidas'],['nao_retomada','Achados não retomados']]){
      const block=section(title),entries=data.comparacoes.filter(e=>e.tipo===kind);
      if(!entries.length)block.append(element('p','Nenhum registro nesta categoria.','small'));
      for(const entry of entries){
        const card=element('article',undefined,'feedback-item');
        for(const claim of entry.anteriores)card.append(element('p',`Antes · ${claim.redacao}`),Leitura.tecnicos(`${data.rodada_anterior} · ${claim.id}@v${claim.versao}`));
        for(const claim of entry.atuais)card.append(element('p',`Agora · ${claim.redacao}`),element('p',`Suporte da IA: ${pretty(claim.suporte)}`,'small'),openClaim(claim));
        card.append(element('p',`Avaliação da IA: ${entry.justificativa}`,'small'));block.append(card);
      }
    }
    const review=section('Achados para nova conferência');
    review.append(element('p','Todos os achados da nova rodada começam pendentes. Estes se destacam por serem novos, alterados ou terem evidência de documento novo.','small'));
    if(!data.nova_conferencia.length)review.append(element('p','Nenhum achado destacado nesta rodada.','small'));
    for(const claim of data.nova_conferencia)review.append(element('p',claim.redacao),openClaim(claim));
    if(data.documentos_novos_sem_leitura_registrada.length)target.append(element('p',`Há documentos novos sem leitura registrada: ${data.documentos_novos_sem_leitura_registrada.map(id=>Leitura.nome(data.documentos_novos.find(d=>d.id===id))).join(', ')}. A comparação não cobre seu conteúdo.`,'notice'));
    const exportButton=element('button','Exportar comparativo · texto com referências','secondary');exportButton.type='button';
    exportButton.addEventListener('click',()=>window.exportarEditorial(data,`comparativo_${data.rodada_anterior}_${data.rodada_atual}`));
    const jsonButton=element('button','Dados técnicos · JSON','secondary');jsonButton.type='button';jsonButton.addEventListener('click',()=>window.exportarEditorial(data,`comparativo_${data.rodada_anterior}_${data.rodada_atual}`,'json'));target.append(jsonButton);
    target.append(exportButton,Leitura.tecnicos(element('pre',JSON.stringify(data,null,2),'raw-briefing')));
  };
})();
// Resume summary at the case entry (POST /api/continuidade-resumo): what is finished and what is
// still open, each pending item linked to the Mesa area that resolves it. Metadata only: draft
// text never leaves the drafts module. Other screens use Continuidade.resumo / renderResumo.
window.Continuidade = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const ETAPAS = {inventario: 'inventário', plano: 'plano', busca: 'busca', geracao_inicial: 'geração inicial',
    revisao: 'revisão', sintese: 'síntese', comparacao: 'comparação'};
  const MOTIVOS = {sem_extracao: 'PDF sem extração textual registrada: {nome}', protegido: 'PDF protegido por senha: {nome}',
    falha_extracao: 'Falha na extração do texto: {nome}', paginas_com_erro: 'Páginas com falha de extração: {nome}',
    paginas_sem_texto: 'Páginas sem texto extraível: {nome}'};
  const QUADROS = {hipoteses: ['Hipóteses em aberto: {n}', 'Não foi possível ler o quadro de hipóteses.'],
    diligencias: ['Diligências em andamento: {n}', 'Não foi possível ler as diligências.'],
    tabelas: ['Tabelas com células pendentes: {n}', 'Não foi possível ler as tabelas.']};
  const TELAS = [['pergunta', 'Pergunta em preparo guardada às {hora}'], ['quadro-revisao', 'Revisão de achado guardada às {hora}'],
    ['quadro-caderno', 'Seleção para o caderno guardada às {hora}'], ['quadro-diligencias-resposta', 'Resposta de diligência guardada às {hora}'],
    ['quadro-diligencias', 'Diligência em preparo guardada às {hora}'], ['caderno', 'Nota do caderno guardada às {hora}']];
  const etapa = nome => ETAPAS[nome] ? t(ETAPAS[nome]) : String(nome);
  const hora = iso => { const d = new Date(iso || ''); return Number.isNaN(d.getTime()) ? '--:--' : `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
  const rotuloTela = r => t((TELAS.find(([p]) => r.tela === p || r.tela.startsWith(p + '/')) || [null, 'Rascunho guardado às {hora}'])[1], {hora: hora(r.atualizado_em_utc)});
  const sequencias = new WeakMap();  // container -> number of its latest montar() call
  const resumo = caso => api('continuidade-resumo', {caso});
  // The server announces the route in /api/integracao; an older server, or one that fails, hides the summary.
  let anuncio = null;
  const disponivel = () => (anuncio ||= fetch('/api/integracao').then(r => r.ok ? r.json() : {}).catch(() => ({})))
    .then(dados => dados?.continuidade_resumo === true);
  function ligacao(texto, area) {
    const item = element('li'), link = element('a', texto);
    link.href = window.enderecoAreaMesa ? window.enderecoAreaMesa(area) : `?area=${encodeURIComponent(area)}`;
    link.dataset.area = typeof areaDaRota === 'function' ? areaDaRota(area) : area;   // o nome interno (codex), ainda que o endereço diga conversa
    link.addEventListener('click', evento => {
      if (evento.ctrlKey || evento.metaKey || evento.shiftKey || evento.altKey || evento.button) return;
      evento.preventDefault(); showArea(area);
    });
    item.append(link); return item;
  }
  // O valor da análise depois da data ("· R$ 1,32"): só quando o servidor tem o valor gravado; nunca "R$ 0,00" por falta de dado
  const valorDe = item => (item && window.Custo ? window.Custo.valor(item.custo_brl, item.abaixo_de_um_centavo) : '');
  const comValor = (texto, item) => { const v = valorDe(item); return v ? `${texto} · ${window.Custo.comMarca(v, item.inclui_estimativa)}` : texto; };   // P94: com estimativa, a marca vem junto
  // A apuração nova com o primeiro lote ainda na leitura: o servidor diz `estado: em_cadastro` e a pendência `cadastro` em leitura. Ainda não há o que contar: «0 documentos cadastrados» com «Nada
  // pendente nesta apuração.» pareceria um fato, quando o primeiro envio está sendo lido (campanha de testes reais, 18/12). Os dois sinais valem; a apuração publicada não os traz.
  const emLeitura = dados => dados.estado === 'em_cadastro' || (dados.pendencias || []).some(p => p.tipo === 'cadastro' && p.motivo === 'em_leitura');
  function concluidos(dados) {
    if (emLeitura(dados)) return [];
    const itens = [Leitura.quantidade(dados.documentos.cadastrados, 'documento cadastrado', 'documentos cadastrados')];
    const r = dados.rodada;
    // uma revisão final publicada fora da Mesa (rodada do agente de chat) encerra a análise sem etapas aceitas: diz de onde veio, em vez de «concluída até a etapa …»
    if (r && r.concluida && r.feita_fora_da_mesa) itens.push(comValor(t('Análise {id} feita fora da Mesa.', {id: r.id}), r));
    else if (r && r.concluida) itens.push(comValor(t('Análise {id} concluída: todas as etapas aceitas.', {id: r.id}), r));
    else if (r && r.etapa_concluida) itens.push(comValor(t('Análise {id}: concluída até a etapa «{etapa}».', {id: r.id, etapa: etapa(r.etapa_concluida)}), r));
    for (const q of dados.quadros) if (!q.erro && q.total && !q.pendentes) itens.push(t({hipoteses: 'Hipóteses sem pendência: {n}', diligencias: 'Diligências encerradas: {n}', tabelas: 'Tabelas sem célula pendente: {n}'}[q.quadro], {n: q.total}));
    return itens;
  }
  function pendentes(dados) {
    const itens = [];
    if (emLeitura(dados)) itens.push(ligacao(t('Primeiro envio em leitura: acompanhe em Documentos'), (dados.pendencias || []).find(p => p.tipo === 'cadastro')?.area || 'documentos'));
    for (const d of dados.documentos.pendentes) itens.push(ligacao(t(MOTIVOS[d.motivo] || 'Documento com limitação: {nome}', {nome: d.nome}), 'documentos'));
    const r = dados.rodada;
    // a síntese da Mesa saiu (revisão publicada), mas a etapa não foi registrada nem a rodada fechada: a pendência é registrar, não refazer. Só vale para a síntese:
    // com a comparação pendente depois dela (rodada de continuidade) a síntese já está registrada e o que falta é uma etapa a fazer, que o texto de sempre diz
    if (r && !r.concluida) itens.push(ligacao(r.estado_legivel && r.revisao_publicada && r.proxima_etapa === 'sintese' ? t('Análise {id}: a síntese foi publicada, mas a etapa «{etapa}» ainda não foi registrada.', {id: r.id, etapa: etapa(r.proxima_etapa)})
      : r.estado_legivel ? t('Análise {id}: próxima etapa «{etapa}»', {id: r.id, etapa: etapa(r.proxima_etapa)})
      : t('Análise {id}: não foi possível ler o progresso.', {id: r.id}), 'conversa'));
    for (const c of dados.conversas_interrompidas) itens.push(ligacao(comValor(t('Conversa interrompida, pronta para retomar: {titulo}', {titulo: c.titulo || c.id}), c), c.area));
    for (const q of dados.quadros) {
      const [texto, erro] = QUADROS[q.quadro] || ['{n}', ''];
      if (q.erro) itens.push(ligacao(t(erro), q.area)); else if (q.pendentes) itens.push(ligacao(t(texto, {n: q.pendentes}), q.area));
    }
    for (const r2 of dados.rascunhos) itens.push(ligacao(rotuloTela(r2), r2.area));
    return itens;
  }
  // Pure rendering, for any container: two lists, "Concluído" and "Pendente".
  function renderResumo(alvo, dados) {
    const caixa = element('section', undefined, 'continuidade-resumo');
    caixa.setAttribute('aria-label', 'Retomada da apuração');
    const feito = element('div', undefined, 'mesa-resume-done'), falta = element('div', undefined, 'mesa-resume-pending');
    const listaFeito = element('ul', undefined, 'mesa-resume-list');
    for (const texto of concluidos(dados)) listaFeito.append(element('li', texto));
    if (!listaFeito.children.length) listaFeito.append(element('li', t('Nada concluído ainda.')));
    const itens = pendentes(dados), listaFalta = element('ul', undefined, 'mesa-resume-list');
    if (itens.length) listaFalta.append(...itens); else listaFalta.append(element('li', 'Nada pendente nesta apuração.'));
    feito.append(element('p', 'CONCLUÍDO', 'eyebrow'), listaFeito);
    falta.append(element('p', 'PENDENTE', 'eyebrow'), listaFalta);
    caixa.append(feito, falta);
    // P94: a explicação uma vez, quando algum valor mostrado nas duas listas leva a marca
    const mostrado = r => !!r && (r.concluida || r.etapa_concluida) && !!valorDe(r) && r.inclui_estimativa === true;
    if (mostrado(dados.rodada) || dados.conversas_interrompidas.some(c => c.inclui_estimativa === true && valorDe(c))) { const nota = element('p', undefined, 'small continuidade-estimativa'); nota.append(window.Custo.explicacao()); caixa.append(nota); }
    caixa.append(element('p', dados.aviso, 'small'));
    caixa.dataset.caso = dados.caso;
    alvo.replaceChildren(caixa);
    return caixa;
  }
  // Fetch and render into `alvo`; a newer call on the same container drops its older answer.
  // The sequence is per container: two screens (home card and boards) can mount at the same time.
  async function montar(alvo, caso) {
    const pedido = (sequencias.get(alvo) || 0) + 1;
    sequencias.set(alvo, pedido);
    alvo.replaceChildren(element('p', 'Verificando o que falta…', 'small'));
    try {
      const dados = await resumo(caso);
      if (pedido !== sequencias.get(alvo) || !alvo.isConnected) return null;
      return renderResumo(alvo, dados);
    } catch (erro) {
      if (pedido === sequencias.get(alvo)) alvo.replaceChildren(element('p', 'Não foi possível montar o resumo agora.', 'notice'));
      return null;
    }
  }
  return {resumo, renderResumo, montar, disponivel};
})();
