'use strict';
// Web sources per case ("documentos + web" mode) and the card "Sites da apuração" (item 12, P63; docs/design/componentes.md#varios-sites; CONTRATO_EVIDENCIA 5.8.1).
// The mode and the first sites are chosen when the case is created; afterwards only the dono changes the list (`fontes-web-sites`, a new version of the manifest each time), and nothing
// removed erases a capture. Captured text is shown as data (textContent in <pre>), never as HTML; the raw page is never rendered in the browser.
(() => {
  const el = id => document.getElementById(id);
  const t = (texto, vars) => (window.I18N ? window.I18N.t(texto, vars) : texto.replace(/\{(\w+)\}/g, (_, k) => vars?.[k] ?? ''));
  const MODO_WEB = 'documentos_web';
  let caso = '', sequencia = 0, ocupado = false, editor = null, dialogoAberto = null;
  // A «época» troca quando a tela passa a OUTRA apuração (não a cada releitura da mesma): o que um pedido de Ler ou de capturar devolve só vale se a época ainda é a de onde ele saiu.
  let epoca = 0, casoDaEpoca = null, leituraSeq = 0;
  let versao = null, dados = null;   // a versão da lista que a pessoa está vendo (vai em anterior_versao) e a última resposta de fontes-web-listar
  const podeMudar = () => !window.Sessao?.pode || window.Sessao.pode('fontes-web-sites');

  // O erro da captura (página de outro site, endereço inválido) vai ao campo do endereço, com o texto do servidor; a leitura de uma captura usa o aviso solto.
  function erro(mensagem = '', campo = false) {
    if (el('fontes-web-url')._estadoErro) window.Estados?.limparErroCampo(el('fontes-web-url'));
    if (campo && mensagem && window.Estados) {
      el('fontes-web-erro').hidden = true;
      el('fontes-web-url').closest('label').after(window.Estados.erroCampo(el('fontes-web-url'), mensagem));
      return;
    }
    el('fontes-web-erro').textContent = mensagem;
    el('fontes-web-erro').hidden = !mensagem;
  }

  // A data da captura, no idioma da Mesa e na hora de quem lê (o servidor guarda em UTC).
  function dataDa(iso, curta = false) {
    const quando = new Date(iso);
    if (!iso || Number.isNaN(quando.getTime())) return '';
    try { return new Intl.DateTimeFormat(window.I18N?.idioma?.() === 'en' ? 'en' : 'pt-BR', curta ? {dateStyle: 'short'} : {dateStyle: 'medium', timeStyle: 'short'}).format(quando); } catch { return String(iso); }
  }
  // Uma linha por captura: o título ou o endereço, a data e "Ler", que abre o texto logo abaixo.
  function linhaCaptura(item, removido = null) {
    const row = document.createElement('li');
    const titulo = document.createElement('strong');
    titulo.textContent = item.titulo_pagina || item.url_final;
    titulo.setAttribute('translate', 'no');
    const meta = document.createElement('span');
    meta.className = 'small';
    meta.textContent = ` ${dataDa(item.acessado_em_utc)}`;
    const abrir = document.createElement('button');
    abrir.type = 'button';
    abrir.className = 'docs-ler';
    abrir.textContent = t('Ler');
    abrir.setAttribute('aria-label', t('Ler a página {id}', {id: item.titulo_pagina || item.url_final}));
    abrir.addEventListener('click', () => ler(item.id));
    row.append(titulo, meta, ' ', abrir);
    if (removido) {
      const dominio = document.createElement('span'); dominio.className = 'small sites-removido'; dominio.setAttribute('translate', 'no'); dominio.textContent = ` · ${item.dominio_permitido}`;
      row.append(dominio, ' ', Object.assign(document.createElement('span'), {className: 'small', textContent: removido.removido_em_utc ? `· ${t('removido em {data}', {data: dataDa(removido.removido_em_utc, true)})}` : ''}));
    }
    return row;
  }
  const subtitulo = (texto, dominio = false) => { const h = document.createElement('h4'); h.className = 'sites-grupo-titulo'; h.textContent = texto; if (dominio) h.setAttribute('translate', 'no'); return h; };

  // As capturas por site, na ordem da lista; as de sites removidos, num último grupo (continuam no acervo e entram nas análises)
  function desenharCapturas() {
    if (!Array.isArray(dados.capturas)) return;   // a resposta de uma mudança traz os sites e não as capturas: sem a leitura delas a lista fica como está, sem dizer «nenhuma»
    const sites = dados.sites, capturas = dados.capturas || [], grupos = [];
    const primeiro = sites[0]?.dominio;
    const doSite = d => capturas.filter(c => (c.dominio_permitido || primeiro) === d);
    for (const site of sites) {
      const lista = doSite(site.dominio);
      if (!lista.length) continue;
      const bloco = document.createElement('div'); bloco.className = 'sites-grupo';
      const ul = document.createElement('ul'); ul.className = 'docs-paginas-lista'; ul.append(...lista.map(c => linhaCaptura(c)));
      bloco.append(subtitulo(site.dominio, true), ul); grupos.push(bloco);
    }
    const nasListas = new Set(sites.map(s => s.dominio));
    const removidas = capturas.filter(c => c.dominio_permitido && !nasListas.has(c.dominio_permitido));
    if (removidas.length) {
      const bloco = document.createElement('div'); bloco.className = 'sites-grupo sites-removidos';
      const ul = document.createElement('ul'); ul.className = 'docs-paginas-lista';
      ul.append(...removidas.map(c => linhaCaptura(c, (dados.removidos || []).find(r => r.dominio === c.dominio_permitido) || {})));
      bloco.append(subtitulo(t('De sites removidos da lista')), ul); grupos.push(bloco);
    }
    el('fontes-web-lista').replaceChildren(...grupos);
    if (!ocupado) el('fontes-web-status').textContent = capturas.length ? '' : t('Nenhuma página capturada ainda.');   // com uma captura em curso, o estado é o dela
  }
  function desenharHistorico() {
    const historico = dados.historico || [];
    el('fontes-web-historico').hidden = !historico.length;
    el('fontes-web-historico-lista').replaceChildren(...historico.map(h => {
      const li = document.createElement('li'), quando = dataDa(h.em_utc);
      const texto = h.acao === 'criada' ? t((h.dominios?.length || 1) === 1 ? 'criada com {n} site' : 'criada com {n} sites', {n: h.dominios?.length || 1})
        : t(h.acao === 'removido' ? '{por} removeu {dominio}' : '{por} incluiu {dominio}', {por: h.por, dominio: h.dominio});
      li.textContent = t('Versão {versao} · {quando} · {texto}', {versao: h.versao, quando, texto});
      return li;
    }));
  }
  // Cada resposta de fontes-web-sites e de fontes-web-listar traz a lista inteira: a tela só a desenha, sem montar nada à mão
  function aplicar(resposta) {
    dados = {...(dados || {}), ...resposta, sites: resposta.sites || (resposta.dominio_permitido ? [{dominio: resposta.dominio_permitido, apelido: null, capturas: (resposta.capturas || []).length}] : [])};
    versao = resposta.versao_dos_sites ?? versao ?? 1;
    editor?.definir({sites: dados.sites, limite: dados.limite_de_sites || 10, podeMudar: podeMudar()});
    desenharCapturas(); desenharHistorico();
  }

  async function listar() {
    const atual = ++sequencia, alvo = caso;
    try {
      const data = await api('fontes-web-listar', {caso: alvo});
      if (atual !== sequencia || alvo !== caso) return;
      if (versao != null && (data.versao_dos_sites ?? 1) < versao) return;   // uma leitura atrasada nunca desfaz uma mudança que a pessoa já fez
      aplicar(data);
    } catch (failure) { if (atual === sequencia && alvo === caso) erro(failure.message); }
  }

  async function ler(id) {
    const minhaEpoca = epoca, minha = ++leituraSeq, alvo = caso;
    erro();
    try {
      const data = await api('fontes-web-abrir', {caso: alvo, captura: id});
      if (minhaEpoca !== epoca || minha !== leituraSeq) return;   // a leitura é de outra apuração (ou de um «Ler» anterior): não escreve aqui
      const c = data.captura;
      el('fontes-web-leitura-titulo').textContent = c.titulo_pagina ? `${c.id} · ${c.titulo_pagina}` : c.id;
      el('fontes-web-leitura-meta').textContent = `${c.url_final} · ${c.acessado_em_utc} · SHA-256 ${c.sha256}`;
      el('fontes-web-texto').textContent = data.texto ?? t('Captura sem cópia textual; confira o conteúdo preservado.');
      el('fontes-web-leitura').hidden = false;
      el('fontes-web-leitura-titulo').focus?.();
    } catch (failure) { if (minhaEpoca === epoca && minha === leituraSeq) erro(failure.message); }
  }

  // ---------- Mudar a lista (só o dono): adicionar sem diálogo, remover com diálogo e «Desfazer» ----------
  // A mudança leva a apuração e a versão de onde o clique nasceu (`origem`), não as de quando a resposta chega: com outra apuração na tela, o pedido vai para a de origem e a
  // resposta (a lista inteira da outra) não é desenhada aqui. `desta()` diz se a tela ainda é a de onde a mudança saiu.
  const origemAtual = () => ({caso, versao});
  const desta = origem => origem.caso === caso && !!caso;
  async function mudar(acao, site, origem, extra = {}) {
    sequencia++;   // uma leitura da lista ainda em voo vale a versão de antes da mudança: descarta
    const resposta = await api('fontes-web-sites', {caso: origem.caso, acao, dominio: site.dominio, ...(acao === 'adicionar' && site.apelido ? {apelido: site.apelido} : {}), anterior_versao: origem.versao, ...extra});
    if (desta(origem)) {
      const semCapturas = !Array.isArray(dados?.capturas);   // a tela foi e voltou à apuração com a leitura ainda em voo (descartada acima): as capturas vêm de uma leitura nova
      sequencia++; aplicar(resposta);
      if (semCapturas) listar();
    }
    return resposta;
  }
  async function aoAdicionar(site) {
    const origem = origemAtual();
    const r = await mudar('adicionar', site, origem);
    if (!desta(origem)) return null;
    return {sites: r.sites, limite: r.limite_de_sites, mensagem: t('✓ {dominio} entrou na lista. Versão {versao} dos sites.', {dominio: site.dominio, versao: r.versao_dos_sites})};
  }
  async function desfazer(site, origem) {
    try {
      const r = await mudar('adicionar', {dominio: site.dominio, apelido: site.apelido}, origem);
      if (!desta(origem)) return;
      editor.anunciar(t('✓ {dominio} entrou na lista. Versão {versao} dos sites.', {dominio: site.dominio, versao: r.versao_dos_sites}));
    } catch (falha) { if (desta(origem)) editor.anunciar(falha.message); }
  }
  async function aoRemover(site, gatilho) {
    const origem = origemAtual();
    const n = Number.isInteger(site.capturas) ? site.capturas : ((dados.capturas || []).filter(c => c.dominio_permitido === site.dominio).length);
    const texto = [n ? t(n === 1 ? 'A página já capturada dele continua guardada e citável.' : 'As {n} páginas já capturadas dele continuam guardadas e citáveis.', {n}) : '',
      t('Novas capturas desse site deixam de ser aceitas. A mudança cria uma versão nova da lista.')].filter(Boolean).join(' ');
    let resposta = null;
    const confirmou = await window.Dialogo.confirmar({variante: 'simples', titulo: 'Remover {item} da lista?', item: site.dominio, itemAspas: false, texto, acao: 'Remover', ocupado: 'Removendo…', gatilho,
      preparar: ctx => { dialogoAberto = {ctx, origem}; },
      executar: async () => { resposta = await mudar('remover', site, origem); }});
    if (dialogoAberto?.origem === origem) dialogoAberto = null;
    if (!confirmou || !resposta || !desta(origem)) return null;
    const depois = origemAtual();   // o «Desfazer» nasce aqui: leva a versão que a remoção criou
    return {sites: resposta.sites, limite: resposta.limite_de_sites, mensagem: t('{dominio} saiu da lista. Versão {versao} dos sites.', {dominio: site.dominio, versao: resposta.versao_dos_sites}),
      desfazer: {rotulo: 'Desfazer', aoClicar: () => desfazer(site, depois)}};
  }
  // Trocar de apuração (ou sair dela) com o diálogo de remover aberto o fecha: ele era sobre um site da outra lista
  function fecharDialogo() { const aberto = dialogoAberto; dialogoAberto = null; if (aberto && !aberto.ctx.fechou()) aberto.ctx.fechar(false); }

  // As capturas, o histórico e a leitura aberta são da apuração anterior: saem antes de a lista da nova chegar, e continuam fora se essa leitura falhar
  function esvaziar() {
    el('fontes-web-leitura').hidden = true;
    el('fontes-web-lista').replaceChildren();
    el('fontes-web-historico').hidden = true;
    el('fontes-web-historico-lista').replaceChildren();
  }

  // Outra apuração na tela: o que era da anterior (leitura aberta, recibo, endereço digitado, captura em curso) não fica para a nova
  function novaEpoca(id) {
    casoDaEpoca = id; epoca++; leituraSeq++;
    ocupado = false;
    if (el('fontes-web-capturar')) el('fontes-web-capturar').disabled = false;
    for (const campo of ['fontes-web-url', 'fontes-web-observacao']) if (el(campo)) el(campo).value = '';
    if (el('fontes-web-status')) el('fontes-web-status').textContent = '';
    if (el('fontes-web-erro') && el('fontes-web-url')) erro();
  }
  function mostrar(inventario) {
    const outra = !!inventario && inventario.caso_id !== casoDaEpoca;   // reler o acervo da mesma apuração (mostrar(null) e depois ela de novo) não apaga o que a pessoa digita nem o que ela abriu
    if (outra) novaEpoca(inventario.caso_id);
    const bloco = inventario?.fontes_web;
    if (!bloco || bloco.modo !== MODO_WEB) { fecharDialogo(); el('fontes-web').hidden = true; caso = ''; return; }
    if (outra) { fecharDialogo(); esvaziar(); dados = null; versao = null; editor?.limpar(); }
    caso = inventario.caso_id;
    el('fontes-web-titulo').textContent = t('Sites da apuração');
    el('fontes-web').hidden = false;
    erro();
    listar();
  }

  // A captura que termina depois de a pessoa sair e voltar à mesma apuração: a leitura nova e o recibo (ou a falha) aparecem aqui, sem atualizar a página.
  // Com outra apuração na tela, nada se escreve. Com uma captura nova já em curso, só a lista se atualiza: o estado é o dela.
  async function aoVoltar(alvo, recibo, falha = null) {
    if (alvo !== caso) return;
    const volta = epoca;
    if (!falha) await listar();
    if (volta !== epoca || alvo !== caso || ocupado) return;
    if (falha) erro(falha.message);
    el('fontes-web-status').textContent = falha ? t('Nada foi registrado.') : recibo;
  }

  function iniciar() {
    if (!el('fontes-web')) return;
    if (window.Sites) {
      editor = window.Sites.editor({local: false, prefixo: 'sites', podeMudar: false, aoAdicionar, aoRemover, aoVerNova: async () => { await listar(); }});
      el('fontes-web-sites').append(editor.elemento);
    }
    window.addEventListener('vlado-idioma', () => { if (dados) { el('fontes-web-titulo').textContent = t('Sites da apuração'); desenharCapturas(); desenharHistorico(); } });
    el('fontes-web-form').addEventListener('submit', async event => {
      event.preventDefault();
      if (ocupado || !caso) return;
      const alvo = caso, minhaEpoca = epoca;
      erro();
      ocupado = true;
      el('fontes-web-capturar').disabled = true;
      el('fontes-web-status').textContent = t('Capturando a página…');
      try {
        const observacao = el('fontes-web-observacao').value.trim();
        const data = await api('fontes-web-capturar', {caso: alvo, url: el('fontes-web-url').value.trim(),
          ...(observacao ? {observacao} : {})});
        const recibo = t('Captura {id} registrada. Corpus: {corpus}.', {id: data.captura.id, corpus: data.corpus_id});
        if (minhaEpoca === epoca) {
          el('fontes-web-url').value = '';
          el('fontes-web-observacao').value = '';
          await listar();
          if (minhaEpoca === epoca) { el('fontes-web-status').textContent = recibo; return; }
        }
        await aoVoltar(alvo, recibo);   // a tela saiu da apuração de onde a captura nasceu: ela foi registrada lá
      } catch (failure) {
        if (minhaEpoca !== epoca) { await aoVoltar(alvo, '', failure); return; }
        erro(failure.message, true);
        el('fontes-web-status').textContent = t('Nada foi registrado.');
      } finally {
        if (minhaEpoca === epoca) { ocupado = false; el('fontes-web-capturar').disabled = false; }   // a época nova já soltou o botão
      }
    });
  }

  window.FontesWeb = {mostrar};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
