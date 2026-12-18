'use strict';
// Tela Documentos (docs/design/componentes.md#documentos, W02, P16): área de envio e lista de documentos com os estados de leitura.
//
//   Documentos.zona(alvo, {aoEscolher})            área de envio: arrastar ou escolher; "Escolher arquivos" no celular
//   Documentos.lista(alvo, inventario, opcoes)     tabela no desktop e cartões no celular (P16.3); opcoes: {consulta, limitacoes, abrir}
//   Documentos.leitura(doc)                        {chave, tom, sinal, texto, paginas}: os estados de leitura de um documento
//   Documentos.enviar(arquivos, contexto)          envio por arquivo para a apuração escolhida (envio.js)
//
// Três estados de leitura, sempre com sinal e texto (W02, regra 5): "✓ Texto do próprio arquivo", "Lida por OCR: confira números" e
// "○ Imagem sem leitura" (só arquivo de imagem). Três a mais, aprovados pelo Design: "Lida em parte" (páginas sem texto), "○ Sem texto lido" (PDF sem
// nenhuma página com texto) e "Não foi lido" (erro ou PDF protegido).
// Hash, identificador e versão ficam em "Detalhes técnicos" de cada documento, nunca na lista (regra 7).
(() => {
  const t = (pt, vars) => (window.I18N ? window.I18N.t(pt, vars) : String(pt).replace(/\{(\w+)\}/g, (todo, nome) => vars?.[nome] ?? todo));
  const IMAGEM = /\.(png|jpe?g|gif|tiff?|bmp|webp)$/i;

  function no(etiqueta, classe, texto) {
    const elemento = document.createElement(etiqueta);
    if (classe) elemento.className = classe;
    if (texto !== undefined && texto !== null) elemento.textContent = texto;
    return elemento;
  }

  // Estado de leitura de um documento do inventário. `extracao_pdf` só existe nos PDFs; os demais formatos entram com o texto do arquivo.
  function leitura(doc) {
    const info = doc.extracao_pdf;
    const nome = doc.nome_recebido || doc.nome_documento || '';
    const total = info?.paginas_pdf ?? null;
    const semTexto = info?.paginas_sem_texto?.length || 0, comErro = info?.paginas_com_erro?.length || 0, viaOcr = info?.paginas_ocr?.length || 0;
    const base = {paginas: total};
    if (info?.protegido || (info?.estado === 'erro' && !comErro)) return {...base, chave: 'erro', tom: 'erro', sinal: 'sem-suporte', texto: t('Não foi lido. O original ficou guardado.')};
    if (info) {
      if (total && semTexto >= total) {
        // "Imagem sem leitura" vale só para arquivo de imagem; PDF digitalizado sem nenhuma página com texto é "Sem texto lido" (componentes.md).
        if (IMAGEM.test(nome)) return {...base, chave: 'sem-leitura', tom: 'neutro', marca: '○', texto: t('Imagem sem leitura')};
        return {...base, chave: 'sem-texto', tom: 'neutro', marca: '○', texto: t('Sem texto lido')};
      }
      if (semTexto || comErro) return {...base, chave: 'parcial', tom: 'aviso', sinal: 'parcial', texto: t('Lida em parte: confira as páginas sem texto')};
      if (viaOcr) return {...base, chave: 'ocr', tom: 'aviso', sinal: 'parcial', texto: t('Lida por OCR: confira números')};
      return {...base, chave: 'texto', tom: 'ok', marca: '✓', texto: t('Texto do próprio arquivo')};
    }
    if (IMAGEM.test(nome)) return {...base, chave: 'sem-leitura', tom: 'neutro', marca: '○', texto: t('Imagem sem leitura')};
    if (/\.pdf$/i.test(nome)) return {...base, chave: 'erro', tom: 'erro', sinal: 'sem-suporte', texto: t('Não foi lido. O original ficou guardado.')};
    return {...base, chave: 'texto', tom: 'ok', marca: '✓', texto: t('Texto do próprio arquivo')};
  }

  function celulaLeitura(estado) {
    const celula = no('span', 'docs-leitura'); celula.dataset.tom = estado.tom; celula.dataset.leitura = estado.chave;
    if (estado.sinal) celula.append(window.Estados.sinal(estado.sinal));
    else if (estado.marca) { const marca = no('span', 'docs-marca', estado.marca); marca.setAttribute('aria-hidden', 'true'); celula.append(marca); }
    celula.append(estado.texto);
    if (estado.chave === 'ocr') { const ajuda = window.Ajuda?.botao('ocr'); if (ajuda) celula.append(' ', ajuda); }   // "?" depois do rótulo, nunca dentro do texto
    return celula;
  }

  function tecnicos(doc, inventario) {
    const caixa = no('details', 'docs-tecnicos');
    caixa.append(no('summary', '', t('Detalhes técnicos')));
    const dados = no('dl', 'docs-tecnicos-dados');
    const linhas = [[t('Identificador'), doc.id], [t('Arquivo recebido'), doc.nome_recebido], [t('Hash (SHA-256)'), doc.sha256], [t('Versão dos documentos'), inventario.corpus_id]];
    for (const [rotulo, valor] of linhas) {
      if (!valor) continue;
      const termo = no('dt', '', rotulo), definicao = no('dd', '', String(valor)); definicao.setAttribute('translate', 'no');
      if (valor === inventario.corpus_id && rotulo === t('Versão dos documentos')) { const ajuda = window.Ajuda?.botao('versao'); if (ajuda) termo.append(' ', ajuda); }
      dados.append(termo, definicao);
    }
    caixa.append(dados);
    return caixa;
  }

  // Tabela no desktop; no celular a mesma marcação vira um cartão por documento (CSS). A coluna da ação tem rótulo só para leitor de tela.
  function lista(alvo, inventario, {consulta = '', limitacoes = false, abrir} = {}) {
    const nomeDe = doc => (window.Leitura ? window.Leitura.nome(doc) : doc.nome_recebido);
    const consultaNorm = consulta.toLocaleLowerCase('pt-BR');
    const docs = inventario.documentos.filter(doc => nomeDe(doc).toLocaleLowerCase('pt-BR').includes(consultaNorm)
      && (!limitacoes || window.Leitura.lacunas(doc).length));
    const moldura = no('div', 'docs-tabela');
    const tabela = no('table', 'docs-lista');
    tabela.append(no('caption', 'sr-only', `${inventario.titulo || ''} · ${inventario.corpus_id || ''}`));
    const cabeca = no('thead'), linhaCabeca = no('tr');
    for (const [rotulo, leitor] of [[t('Documento'), false], [t('Páginas'), false], [t('Leitura'), false], [t('Ação'), true]]) {
      const th = no('th'); th.scope = 'col';
      th.append(leitor ? no('span', 'sr-only', rotulo) : rotulo);
      linhaCabeca.append(th);
    }
    cabeca.append(linhaCabeca); tabela.append(cabeca);
    const corpo = no('tbody');
    for (const doc of docs) {
      const estado = leitura(doc);
      const linha = no('tr'); linha.dataset.leitura = estado.chave;
      if (['ocr', 'sem-texto', 'sem-leitura'].includes(estado.chave)) linha.dataset.tour = 'documento-ocr';   // o passo 2 do tour aponta para o primeiro documento que não veio do texto do arquivo
      const colNome = no('td', 'docs-nome'), colPaginas = no('td', 'docs-paginas'), colLeitura = no('td'), colAcao = no('td', 'docs-acao');
      const titulo = no('span', 'docs-titulo', nomeDe(doc)); titulo.setAttribute('translate', 'no');
      colNome.append(titulo, tecnicos(doc, inventario));
      // O campo «Origem» (Prumo; dossie_origem.js): "Origem não registrada" ou a origem registrada, com «Registrar a origem». Chega depois da rede (uma consulta por apuração); o módulo
      // devolve null quando o documento não está na lista ou falta a capacidade, e uma falha do gancho não quebra a tabela.
      if (window.Dossie?.campoOrigem) {
        const lugarOrigem = no('div', 'docs-origem'); colNome.append(lugarOrigem);
        Promise.resolve().then(() => window.Dossie.campoOrigem({caso: inventario.caso_id, documento: doc})).then(campo => { if (campo && lugarOrigem.isConnected !== false) lugarOrigem.append(campo); }).catch(() => {});
      }
      if (doc.origem_divergente || inventario.origens_divergentes_sem_documento === true) {
        const marca = no('span', 'small docs-protegido', ''); marca.append(window.Estados.sinal('parcial'), t('Protegido até alguém conferir o registro de origem')); colNome.append(marca);
      }
      colPaginas.dataset.rotulo = t('Páginas');
      colPaginas.textContent = estado.paginas != null ? (estado.paginas === 1 ? t('1 página') : t('{n} páginas', {n: estado.paginas})) : '—';
      colLeitura.append(celulaLeitura(estado));
      const botao = no('button', 'docs-abrir', t('Abrir original')); botao.type = 'button';
      botao.setAttribute('aria-label', `${t('Abrir original')}: ${nomeDe(doc)}`);
      botao.addEventListener('click', () => abrir?.(doc, botao));
      colAcao.append(botao);
      linha.append(colNome, colPaginas, colLeitura, colAcao);
      corpo.append(linha);
    }
    tabela.append(corpo); moldura.append(tabela);
    if (!docs.length) {
      alvo.replaceChildren();
      if (inventario.documentos.length) window.Estados.vazio(alvo, {titulo: 'Nenhum documento nesta seleção', texto: 'Tente outro nome ou remova o filtro.'});
      else window.Estados.vazio(alvo, {titulo: 'Nenhum documento nesta apuração ainda', texto: 'Envie os primeiros arquivos na área acima. Cada um recebe um resultado e o lote recebe um recibo.'});
      return docs;
    }
    alvo.replaceChildren(moldura);
    return docs;
  }


  // ---------- Aviso de sigilo (item 9, PROD-03, D4 a; componentes.md#aviso-sigilo) ----------
  // O Vlado não guarda sigilo de fonte no lançamento. O aviso forte vem antes do primeiro envio da pessoa NESSA apuração, com a caixa de confirmação; sem a caixa marcada
  // a área de envio fica desabilitada. Depois do primeiro lote aceito o servidor guarda a confirmação (conta, data, versão) e só fica o rodapé. A tela não guarda nada
  // no navegador: o estado vem do inventário (aviso_sigilo) e, na Nova apuração, de /api/sessao. O envio leva `aviso_sigilo: <versão>` quando a pessoa confirmou.
  // Servidor sem o aviso (sem a versão em lugar nenhum): nada disso aparece e nada é enviado.
  const sigilo = (() => {
    // O estado do aviso é por apuração. `s` é o da apuração que a página mostra (Documentos); a retomada da conversa pode ser de outra, e então tem o estado dela em `outros`,
    // sem tocar o da página: quem envia a uma apuração lê o estado DAQUELA (`versaoParaEnviar(caso)`), nunca o de outra (o aviso de alfa não vale para beta, nem o contrário).
    const s = {versao: null, confirmado: false, em: null, marcada: false, erro: false, caso: null};
    const outros = new Map();
    const estadoDe = caso => (!caso || caso === s.caso) ? s : (outros.get(caso) || {versao: null, confirmado: false, em: null, marcada: false, erro: false, caso});
    const ouvintes = [], extras = [];
    // A versão do aviso para a Nova apuração (sem apuração, não há inventário): a da sessão (/api/sessao, hospedado) ou, no modo local, que não tem sessão, a que o servidor anuncia em
    // /api/integracao (`aviso_sigilo: {versao}`, pública e igual nos dois modos). Servidor que não a anuncia: nada aparece e nada é enviado, como antes.
    let versaoAnunciada = null;
    const versaoDaSessao = () => { const v = window.Sessao?.dados?.()?.aviso_sigilo?.versao; return Number.isInteger(v) ? v : null; };
    const pode = () => document.body.dataset.papel !== 'convidado' && (!window.Sessao?.pode || window.Sessao.pode('cadastrar'));
    const provedor = () => window.provedorExibido || '';
    const bloqueada = caso => { const e = estadoDe(caso); return !!e.versao && pode() && !e.confirmado && !e.marcada; };
    const versaoParaEnviar = caso => { const e = estadoDe(caso); return e.versao && (e.confirmado || e.marcada) ? e.versao : undefined; };
    const fala = (pt, vars) => t(pt, vars);
    // Os três grupos do aviso (o que vai ao provedor, o que não vai e onde ficam os originais): servem ao aviso forte e ao detalhe do rodapé.
    function grupos() {
      const raiz = no('div', 'docs-sigilo-grupos');
      for (const [rubrica, itens] of [
        ['Vai ao provedor, só quando alguém pergunta', ['a pergunta e os complementos',
          'trechos do texto extraído que a IA pede para ler; numa apuração longa, pode ser boa parte do acervo',
          'imagens de páginas, quando a IA precisa ver uma tabela, uma digitalização ou uma assinatura, e imagens avulsas inteiras',
          'os nomes dos arquivos: renomeie antes de enviar se o nome revelar o assunto',
          'as observações e diligências que você escolher levar à pergunta']],
        ['Não vai', ['nada no cadastro, na leitura por OCR e na busca, que são feitos no servidor da Mesa', 'as notas do Caderno', 'documentos de outras apurações', 'contas, senhas e chaves de API']],
        ['Onde ficam os originais', ['no servidor da Mesa, na pasta desta apuração, sem cifra; quem administra o servidor tem acesso, e eles entram nas cópias de segurança',
          'o que vai ao provedor fica guardado lá pelas regras da conta do provedor, não do Vlado']]]) {
        const grupo = no('section', 'docs-sigilo-grupo'); grupo.append(no('h4', '', fala(rubrica)));
        const lista = no('ul'); for (const item of itens) lista.append(no('li', '', fala(item))); grupo.append(lista); raiz.append(grupo);
      }
      return raiz;
    }
    function forte(idCaixa = 'docs-sigilo-caixa', e = s) {
      const bloco = no('section', 'estado-bloco estado-aviso docs-sigilo'); bloco.dataset.estado = 'sigilo';
      const titulo = no('p', 'estado-titulo'); titulo.id = `${idCaixa}-titulo`; bloco.setAttribute('aria-labelledby', titulo.id);
      const sinal = no('span', 'estado-sinal-texto', '!'); sinal.setAttribute('aria-hidden', 'true');
      titulo.append(sinal, no('span', '', fala('Use só documentos públicos')));
      const nome = provedor();
      const texto = no('p', 'estado-texto', fala(nome ? 'O Vlado está em teste e não guarda sigilo de fonte. Quando alguém faz uma pergunta, partes dos documentos vão ao provedor de IA ({provedor}) para análise. Não envie material vazado, sob segredo de justiça ou que identifique uma fonte protegida.'
        : 'O Vlado está em teste e não guarda sigilo de fonte. Quando alguém faz uma pergunta, partes dos documentos vão ao provedor de IA para análise. Não envie material vazado, sob segredo de justiça ou que identifique uma fonte protegida.', {provedor: nome}));
      const erro = no('p', 'docs-sigilo-erro', fala('Confirme o aviso para enviar estes documentos. Nada foi cadastrado.')); erro.setAttribute('role', 'alert'); erro.hidden = !e.erro;
      const rotulo = no('label', 'docs-sigilo-confirma'); const caixa = document.createElement('input'); caixa.type = 'checkbox'; caixa.checked = e.marcada; caixa.id = idCaixa;
      caixa.addEventListener('change', () => { e.marcada = caixa.checked; if (e.marcada) e.erro = false; erro.hidden = !e.erro; avisar(); });
      rotulo.append(caixa, no('span', '', fala('Confirmo que os documentos desta apuração são públicos ou sintéticos.')));
      bloco.append(titulo, texto, grupos(), erro, rotulo);
      return bloco;
    }
    function rodape() {
      const raiz = no('div', 'docs-sigilo-rodape');
      raiz.append(no('p', 'small docs-sigilo-linha', fala('Só documentos públicos. Ao perguntar, trechos, imagens de páginas e nomes de arquivo vão ao provedor de IA.')));
      const detalhe = no('details', 'docs-sigilo-detalhe'); detalhe.append(no('summary', 'link-resumo', fala('O que vai e o que não vai')), grupos()); raiz.append(detalhe);
      return raiz;
    }
    function desenhar() {
      const alvoForte = document.getElementById('documentos-aviso'), alvoRodape = document.getElementById('documentos-sigilo-rodape');
      const ativo = !!s.versao && pode();
      if (alvoForte) { alvoForte.replaceChildren(); if (ativo && !s.confirmado) alvoForte.append(forte()); }
      // outros lugares que enviam arquivos (a retomada da conversa) mostram o mesmo aviso forte, com a mesma confirmação
      for (const x of extras) { x.alvo.replaceChildren(); const e = estadoDe(x.caso); if (x.caso !== null && !!e.versao && pode() && !e.confirmado) x.alvo.append(forte(x.idCaixa, e)); }
      if (alvoRodape) { alvoRodape.replaceChildren(); if (ativo) alvoRodape.append(rodape()); }
    }
    function avisar() { for (const f of ouvintes) f(); }
    return {
      // `estado`: {versao, confirmado, confirmado_em_utc} do inventário; sem ele (Nova apuração), só a versão de /api/sessao e nada confirmado
      definir(estado, caso) {
        const daConta = versaoDaSessao() ?? versaoAnunciada;
        const novo = estado?.versao ? estado : (daConta ? {versao: daConta, confirmado: false, confirmado_em_utc: null} : null);
        const outroCaso = (caso || '') !== (s.caso || '') || (novo?.versao || null) !== s.versao;
        s.caso = caso || ''; s.versao = novo?.versao || null;
        // Sem o estado do servidor (a leitura do inventário ainda não voltou, ou falhou) a mesma apuração conserva o que já se sabe dela: reler o acervo não devolve o aviso forte nem bloqueia o envio
        // por um instante, e a confirmação dada aqui não some enquanto o inventário não a repete. Outra apuração (ou outra versão do aviso) parte do que o servidor disser, ou de nada confirmado.
        if (estado?.versao || outroCaso) { s.confirmado = !!novo?.confirmado; s.em = novo?.confirmado_em_utc || null; }
        if (outroCaso) { s.marcada = false; s.erro = false; }   // a caixa marcada não grava nada e sair a desmarca
        desenhar(); avisar();
      },
      redesenhar: desenhar,
      // Uma Nova apuração que começa do zero: a caixa marcada da anterior (abandonada) não vale para esta. `definir` só desmarca ao mudar de apuração ou de versão, e aqui ambas são as mesmas.
      reiniciar() { s.marcada = false; s.erro = false; desenhar(); avisar(); },
      // O primeiro lote da Nova apuração foi aceito com a caixa marcada, e o servidor guarda a confirmação com ele (rotas_documentos: gravada quando o lote entra na fila, antes de ser publicado). A tela passa
      // à apuração criada já com a confirmação dela: no passo 3 a caixa não volta desmarcada nem a área de envio bloqueada enquanto o inventário (que só existe depois da publicação) não responde. Se o servidor
      // não a guardou, o inventário diz `confirmado: false` ou o próximo lote é recusado (`aviso_sigilo_pendente`) e `recusado` traz o aviso forte de volta: o servidor continua sendo quem decide.
      adotar(caso) {
        if (!caso || s.caso || !s.versao || !(s.marcada || s.confirmado)) return;   // só a Nova apuração (sem apuração) que a pessoa confirmou
        s.caso = caso; s.confirmado = true; s.erro = false;
        desenhar(); avisar();
      },
      // O servidor anunciou a versão do aviso (/api/integracao): quem está na Nova apuração passa a vê-la já, sem esperar uma recusa
      anunciada(versao) { if (!Number.isInteger(versao)) return; versaoAnunciada = versao; if (!s.caso) this.definir(null, ''); },
      // O servidor recusou o lote (aviso_sigilo_pendente): o aviso forte volta, com a caixa desmarcada e o erro acima dela
      recusado(versao, caso) {
        // a recusa é da apuração que recebeu o lote: o estado dela (o da página, ou o próprio dela se for outra) volta ao aviso forte; o das outras não muda
        const e = (!caso || caso === s.caso) ? s : (outros.get(caso) || outros.set(caso, {versao: null, confirmado: false, em: null, marcada: false, erro: false, caso}).get(caso));
        if (versao) e.versao = versao; e.confirmado = false; e.marcada = false; e.erro = true; desenhar(); avisar();
        // o aviso e a área de envio moram no acervo: com a aba "Pesquisar no conteúdo" aberta, a caixa existiria dentro de um painel escondido; volta à aba do acervo
        if (document.getElementById('docs-sigilo-caixa')?.closest('[hidden]')) window.mostrarAcervo?.();
        // o foco vai à caixa que está à vista (a da página ou a da retomada da conversa)
        for (const id of ['docs-sigilo-caixa', ...extras.map(e => e.idCaixa)]) { const c = document.getElementById(id); if (c && c.offsetParent !== null && !c.closest('[hidden]')) { c.focus(); break; } }
      },
      // O aviso forte também aparece em `alvo` (a retomada da conversa), com o estado da apuração `caso` dela; a caixa tem o próprio id. `soltarAlvo` o tira e esquece o que não era
      // da página: a caixa marcada não grava nada, e fechar a retomada deixa a página como estava.
      registrarAlvo(alvo, idCaixa, caso) {
        let x = extras.find(e => e.alvo === alvo); if (!x) extras.push(x = {alvo, idCaixa, caso: null});
        if (x.caso && x.caso !== caso && x.caso !== s.caso) outros.delete(x.caso);
        x.caso = caso || null; desenhar();
      },
      soltarAlvo(alvo) { const x = extras.find(e => e.alvo === alvo); if (!x) return; if (x.caso && x.caso !== s.caso) outros.delete(x.caso); x.caso = null; desenhar(); avisar(); },
      // O estado confirmado da apuração, lido do servidor (inventário), sem mexer no que a página mostra: quem envia de outro lugar não depende da caixa marcada nesta carga
      async consultar(caso) { const r = await api('inventario', {caso}); return r.aviso_sigilo || null; },
      // Garante que o estado do aviso é o da apuração `caso` (a retomada da conversa pode ser de outra que a página mostra)
      // Se é a da página, o estado é o dela; se é outra, vira o estado próprio dessa apuração, e o da página não muda.
      async garantir(caso) {
        if (caso === s.caso && s.versao) return;
        let lido = null; try { lido = await this.consultar(caso); } catch (_) { /* sem o estado, o servidor decide e a recusa traz o aviso */ return; }
        if (caso === s.caso || !s.caso && !caso) { this.definir(lido, caso); return; }
        if (!outros.has(caso)) outros.set(caso, {versao: null, confirmado: false, em: null, marcada: false, erro: false, caso});
        const o = outros.get(caso); o.versao = lido?.versao || null; o.confirmado = !!lido?.confirmado; o.em = lido?.confirmado_em_utc || null;
        desenhar(); avisar();
      },
      bloqueada, versaoParaEnviar, pode, aoMudar: f => { ouvintes.push(f); }, estado: () => ({...s}),
      frase: () => fala('Confirme acima que os documentos são públicos ou sintéticos para enviar.'),
    };
  })();
  window.addEventListener('provedor-conhecido', () => sigilo.redesenhar());
  // A sessão chega DEPOIS de a Mesa desenhar a Nova apuração: sem apuração, o estado do aviso nasceu sem a versão (a de /api/sessao) e só `provedor-conhecido` o redesenhava, sem relê-la. Quando a
  // sessão chega, a Nova apuração relê a versão: a caixa fica à vista e a área de envio bloqueada desde o primeiro momento, e não só depois de o servidor recusar um envio.
  // No modo local não há sessão: a versão do aviso vem de /api/integracao, que a página já lê. Uma só leitura; falha ou servidor sem o campo deixam tudo como estava.
  try { Promise.resolve(window.fetch('/api/integracao', {headers: {Accept: 'application/json'}, credentials: 'same-origin'})).then(r => (r?.ok ? r.json() : null)).then(j => sigilo.anunciada(j?.aviso_sigilo?.versao)).catch(() => {}); } catch (_) { /* sem rede: o aviso vem da sessão ou da recusa */ }
  const aoChegarASessao = () => { if (!sigilo.estado().caso) sigilo.definir(null, ''); else sigilo.redesenhar(); };
  window.addEventListener('sessao-pronta', aoChegarASessao);
  if (window.Sessao?.resolvida?.()) aoChegarASessao();
  // ---------- A proteção falha fechada (CONTRATO_DOSSIE; Prumo 74c82c2) ----------
  // Um registro de origem de fonte protegida divergente ou ilegível NÃO tira a proteção: o documento fica protegido até alguém conferir (e, se não se sabe de qual era, todos). O inventário
  // traz origens_divergentes[] ({id, erro, documento_id|null}), origens_divergentes_sem_documento e, em cada documento, origem_divergente. A tela avisa; o texto do erro (do ambiente) não aparece.
  const origens = (() => {
    const s = {n: 0, semDocumento: false, marcados: false};   // marcados: todos os documentos vieram com origem_divergente, mesmo sem a lista (a pasta das origens virou arquivo)
    let anunciado = '';   // o estado já anunciado: o role=status só entra quando o estado muda, não a cada atualização do inventário nem a cada troca de idioma
    function desenhar() {
      const alvo = document.getElementById('documentos-origens'); if (!alvo) return;
      const aviso0 = s.n > 0 || s.marcados;
      alvo.replaceChildren(); alvo.hidden = !aviso0; if (!aviso0) { anunciado = ''; return; }
      const aviso = no('p', 'notice docs-origens-aviso', '');
      const estado = `${s.n}|${s.semDocumento}|${s.marcados}`; if (estado !== anunciado) { aviso.setAttribute('role', 'status'); anunciado = estado; }
      // Regra da união (Prumo c09ee7a): qualquer divergência protege TODOS os documentos (origens_divergentes_sem_documento vem true); um servidor mais antigo ainda marca só o documento do registro.
      const texto = !s.n ? 'Há um problema nos registros de origem; todos os documentos desta apuração ficam protegidos até alguém conferir.' : s.semDocumento
        ? (s.n === 1 ? 'Há um problema nos registros de origem; todos os documentos desta apuração ficam protegidos até alguém conferir.' : 'Há {n} problemas nos registros de origem; todos os documentos desta apuração ficam protegidos até alguém conferir.')
        : (s.n === 1 ? 'Há um problema nos registros de origem; o documento fica protegido até alguém conferir.' : 'Há {n} problemas nos registros de origem; os documentos ficam protegidos até alguém conferir.');
      aviso.append(window.Estados.sinal('parcial'), t(texto, {n: s.n}));
      alvo.append(aviso);
    }
    return {
      definir(inventario) {
        const l = Array.isArray(inventario?.origens_divergentes) ? inventario.origens_divergentes : [];
        const docs = Array.isArray(inventario?.documentos) ? inventario.documentos : [];
        s.n = l.length; s.semDocumento = s.n > 0 && inventario.origens_divergentes_sem_documento === true; s.marcados = docs.length > 0 && docs.every(d => d?.origem_divergente === true); desenhar();
      },
      estado: () => ({...s}), redesenhar: desenhar,
    };
  })();

  // ---------- O limite de documentos por apuração (PROD-05; contrato do Prumo) ----------
  // O inventário traz limite_de_documentos: {usados, limite, restante, de_onde: organizacao|instalacao|padrao}. A tela diz "18 de 200 documentos" ao lado do envio, avisa quando resta pouco e,
  // sem vaga, que um documento NOVO não é aceito (reenviar um já cadastrado não pede vaga). Mais documentos, mais leitura da IA: a análise de uma apuração maior custa mais.
  const limite = (() => {
    const s = {presente: false, usados: 0, limite: 0, restante: 0, deOnde: ''};
    let anunciado = '';   // o aviso já anunciado (pouca vaga ou cheio, com o número): o role=status só entra quando ele muda
    const DE_ONDE = {organizacao: 'definido para a sua redação', instalacao: 'definido nesta instalação', padrao: 'o padrão da instalação'};
    const pouco = () => s.restante <= Math.max(5, Math.ceil(s.limite * 0.1));
    function desenhar() {
      const alvo = document.getElementById('documentos-limite'); if (!alvo) return;
      alvo.replaceChildren(); alvo.hidden = !s.presente; if (!s.presente) { anunciado = ''; return; }
      alvo.classList.toggle('docs-limite-aviso', s.restante === 0 || pouco());
      const estado = s.restante === 0 ? 'cheio' : pouco() ? `pouco|${s.restante}` : ''; const novo = estado !== anunciado; anunciado = estado;
      const linha = no('p', 'docs-limite-linha', ''), contador = no('strong', '', t('{usados} de {limite} documentos', {usados: s.usados, limite: s.limite})); contador.id = 'documentos-limite-contador';
      linha.append(contador);
      if (DE_ONDE[s.deOnde]) linha.append(no('span', 'small docs-limite-origem', ` · ${t(DE_ONDE[s.deOnde])}`));
      alvo.append(linha);
      if (s.restante === 0) {
        const aviso = no('p', 'notice docs-limite-cheio', ''); if (novo) aviso.setAttribute('role', 'status');
        aviso.append(window.Estados.sinal('parcial'), t('Limite de documentos atingido: um documento novo não é aceito (reenviar um já cadastrado vale). Divida o trabalho em outra apuração ou peça ao operador para ampliar o limite.'));
        alvo.append(aviso);
      } else if (pouco()) {
        const aviso = no('p', 'notice docs-limite-pouco', ''); if (novo) aviso.setAttribute('role', 'status');
        aviso.append(window.Estados.sinal('parcial'), s.restante === 1 ? t('Resta 1 vaga para documentos novos.') : t('Restam {n} vagas para documentos novos.', {n: s.restante}));
        alvo.append(aviso);
      }
      alvo.append(no('p', 'small docs-limite-custo', t('A análise de uma apuração maior custa mais: mais documentos, mais leitura da IA.')));
    }
    return {
      definir(inventario) {
        const l = inventario?.limite_de_documentos, bom = !!l && [l.usados, l.limite, l.restante].every(n => Number.isInteger(n) && n >= 0);
        s.presente = bom; if (bom) Object.assign(s, {usados: l.usados, limite: l.limite, restante: l.restante, deOnde: l.de_onde || ''});
        desenhar();
      },
      estado: () => ({...s}), redesenhar: desenhar,
    };
  })();

  // ---------- OCR das imagens avulsas (PROD-06; contrato do Prumo, CONTRATO_PRODUTO_ONDA4) ----------
  // A caixa "Ler o texto das imagens (OCR)": MARCADA por padrão quando o OCR existe neste computador (decisão do Maestro, 18/12: um JPG manuscrito sem OCR fica sem fonte citável),
  // com o aviso do próprio OCR embaixo; o inventário da apuração diz se o OCR existe (ocr_imagens: {disponivel, motivo, aviso}). Sem Tesseract a caixa vem DESLIGADA, com o motivo.
  // O envio leva `ocr_imagens` como booleano estrito, e só quando o servidor anunciou o campo (um servidor sem ele recusaria o campo desconhecido). Desmarcar não grava nada: sair da
  // apuração volta ao padrão (marcada). O texto lido é reconhecimento automático, sujeito a erros.
  const ocr = (() => {
    const s = {presente: false, disponivel: false, motivo: null, codigo: null, ausentes: [], aviso: '', marcada: true, caso: null};
    // O motivo de o OCR não estar disponível vem com um CÓDIGO (motivo_codigo): a tela o traduz, porque o texto em português do servidor traz o do ambiente e sairia meio traduzido em inglês.
    const IDIOMAS = {por: 'português', eng: 'inglês', spa: 'espanhol', fra: 'francês'};
    const motivoPorCodigo = () => {
      switch (s.codigo) {
        case 'tesseract_ausente': return t('O OCR de imagens não está disponível neste computador: o Tesseract não foi encontrado. As imagens serão guardadas, mas o texto delas não será lido.');
        case 'idioma_ausente': return t('O OCR de imagens não está disponível neste computador: falta o idioma {idiomas} do Tesseract. As imagens serão guardadas, mas o texto delas não será lido.',
          {idiomas: (s.ausentes.length ? s.ausentes : ['por']).map(i => (IDIOMAS[i] ? t(IDIOMAS[i]) : i)).join(', ')});
        case 'ocr_desligado': return t('O OCR de imagens está desligado nesta instalação. As imagens serão guardadas, mas o texto delas não será lido.');
        case 'sem_motor': return t('O OCR de imagens não está disponível neste computador: o motor de leitura não está pronto. As imagens serão guardadas, mas o texto delas não será lido.');
        case 'nao_verificado': return t('O OCR de imagens ainda não foi verificado neste computador. As imagens serão guardadas, mas o texto delas não será lido.');
        default: return null;
      }
    };
    function desenhar() {
      const alvo = document.getElementById('documentos-ocr'); if (!alvo) return;
      alvo.replaceChildren(); alvo.hidden = !s.presente;
      if (!s.presente) return;
      const rotulo = no('label', 'docs-ocr-caixa'), caixa = document.createElement('input'); caixa.type = 'checkbox'; caixa.id = 'documentos-ocr-caixa';
      caixa.checked = s.disponivel && s.marcada; caixa.disabled = !s.disponivel;
      caixa.addEventListener('change', () => { s.marcada = caixa.checked; });
      rotulo.append(caixa, no('span', '', t('Ler o texto das imagens (OCR)')));
      const motivo = () => {
        const m = /^O OCR de imagens não está disponível neste computador(?: \((.+?)\))?\. As imagens serão guardadas, mas o texto delas não será lido\.$/.exec(s.motivo || '');
        return m ? (m[1] ? t('O OCR de imagens não está disponível neste computador ({detalhe}). As imagens serão guardadas, mas o texto delas não será lido.', {detalhe: m[1]})
          : t('O OCR de imagens não está disponível neste computador. As imagens serão guardadas, mas o texto delas não será lido.')) : t(s.motivo || 'O OCR de imagens não está disponível neste computador.');
      };
      const nota = no('p', 'small docs-ocr-aviso', s.disponivel ? t(s.aviso || '') : (motivoPorCodigo() || motivo())); nota.id = 'documentos-ocr-nota';
      caixa.setAttribute('aria-describedby', nota.id);
      alvo.append(rotulo, nota);
      if (!s.disponivel && s.aviso) alvo.append(no('p', 'small docs-ocr-aviso', t(s.aviso)));
    }
    return {
      // `inventario`: a resposta do servidor; sem `ocr_imagens` (servidor mais antigo, ou sem apuração) a caixa não aparece e nada é enviado
      definir(inventario, caso) {
        const o = inventario?.ocr_imagens, presente = !!o && typeof o === 'object' && typeof o.disponivel === 'boolean';
        if ((caso || '') !== (s.caso || '')) s.marcada = true;
        s.caso = caso || ''; s.presente = presente; s.disponivel = presente && o.disponivel === true; s.motivo = presente ? o.motivo || null : null; s.codigo = presente && !s.disponivel ? o.motivo_codigo || null : null;
        s.ausentes = presente && Array.isArray(o.idiomas_ausentes) ? o.idiomas_ausentes.filter(i => typeof i === 'string') : []; s.aviso = presente ? String(o.aviso || '') : '';
        desenhar();
      },
      // booleano estrito para o corpo do envio, ou undefined quando o servidor não anunciou o campo
      valor: () => (s.presente ? s.disponivel && s.marcada : undefined),
      estado: () => ({...s}), redesenhar: desenhar,
    };
  })();


  // ---------- Um envio por vez ----------
  // Enquanto um envio não termina (a leitura por OCR leva minutos) a área de envio diz que há um em andamento, em vez de aceitar os arquivos escolhidos e ignorá-los: um segundo lote dividiria o
  // cartão do primeiro, e a Nova apuração seguinte parecia enviar sem enviar nada, com o cartão da anterior à vista (campanha de testes reais, 18/12). `envioDe` é o título da apuração desse envio.
  let ocupado = false, envioDe = '';
  const ouvintesOcupado = [];
  const avisarOcupado = () => { for (const f of ouvintesOcupado) { try { f(); } catch (_) { /* um ouvinte com defeito não impede os outros */ } } };
  const fraseOcupado = () => (envioDe
    ? t('Há um envio em andamento, da apuração «{titulo}». Aguarde o recibo dele para enviar mais arquivos.', {titulo: envioDe})
    : t('Há um envio em andamento. Aguarde o recibo dele para enviar mais arquivos.'));

  // Área de envio (W02): arrastar ou escolher. No celular, o botão principal "Escolher arquivos". `aoEscolher(File[])` recebe os arquivos.
  function zona(alvo, {aoEscolher}) {
    const entrada = document.createElement('input');
    entrada.type = 'file'; entrada.multiple = true; entrada.hidden = true; entrada.setAttribute('aria-label', t('Escolher arquivos'));
    const chamada = no('p', 'docs-zona-chamada');
    const escolher = no('button', 'docs-escolher', t('escolha no computador')); escolher.type = 'button';
    chamada.append(no('strong', '', t('Arraste arquivos para cá')), ` ${t('ou')} `, escolher);
    const celular = no('button', 'docs-escolher-celular', t('Escolher arquivos')); celular.type = 'button';
    const formatos = no('p', 'docs-formatos', t('PDF, DOCX, XLSX, CSV, TXT e imagens · até 50 MB por arquivo'));
    alvo.classList.add('docs-zona');
    const bloqueio = no('p', 'docs-zona-bloqueio', ''); bloqueio.setAttribute('role', 'status'); bloqueio.hidden = true;
    alvo.replaceChildren(chamada, celular, formatos, bloqueio, entrada);
    // Até a confirmação do aviso de sigilo a área fica desabilitada (borda e texto muted, aria-disabled) e, no lugar de "Arraste arquivos para cá", vem a frase que diz como liberar;
    // quem clica nela a recebe num role=status, e o foco não pula para a caixa. Com um envio em andamento a área também fica desabilitada, e a frase é a de esperar o recibo dele
    // (a da confirmação não vale enquanto não há como enviar, e não fica na tela com a caixa já marcada).
    const atualizarBloqueio = () => {
      const espera = ocupado, fechada = !espera && sigilo.bloqueada(), parada = espera || fechada;
      alvo.classList.toggle('docs-zona-bloqueada', parada); if (parada) alvo.setAttribute('aria-disabled', 'true'); else alvo.removeAttribute('aria-disabled');
      for (const b of [escolher, celular]) { if (parada) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled'); }
      chamada.hidden = parada; bloqueio.hidden = !parada; bloqueio.textContent = espera ? fraseOcupado() : fechada ? sigilo.frase() : '';
    };
    sigilo.aoMudar(atualizarBloqueio); ouvintesOcupado.push(atualizarBloqueio); atualizarBloqueio();
    window.addEventListener('vlado-idioma', atualizarBloqueio);   // a frase da área é texto da tela: segue o idioma
    // `tentativa`: a pessoa escolheu ou soltou arquivos (e não só clicou): com um envio em andamento a frase diz também que eles não foram enviados.
    const livre = (tentativa = false) => {
      if (!ocupado && !sigilo.bloqueada()) return true;
      bloqueio.hidden = false; bloqueio.textContent = '';
      bloqueio.textContent = ocupado ? `${fraseOcupado()}${tentativa ? ` ${t('Os arquivos escolhidos não foram enviados.')}` : ''}` : sigilo.frase();
      return false;
    };
    const abrirSeletor = () => { if (livre()) entrada.click(); };
    escolher.addEventListener('click', abrirSeletor); celular.addEventListener('click', abrirSeletor);
    entrada.addEventListener('change', () => {
      const arquivos = Array.from(entrada.files || []);
      entrada.value = '';
      if (arquivos.length && livre(true)) aoEscolher(arquivos);
    });
    let dentro = 0;
    const ativa = valor => alvo.classList.toggle('docs-zona-ativa', valor);
    alvo.addEventListener('dragenter', evento => { evento.preventDefault(); dentro++; ativa(true); });
    alvo.addEventListener('dragover', evento => { evento.preventDefault(); });
    alvo.addEventListener('dragleave', () => { dentro = Math.max(0, dentro - 1); if (!dentro) ativa(false); });
    alvo.addEventListener('drop', evento => {
      evento.preventDefault(); dentro = 0; ativa(false);
      const arquivos = Array.from(evento.dataTransfer?.files || []);
      if (arquivos.length && livre(true)) aoEscolher(arquivos);
    });
    return {escolher: abrirSeletor};
  }

  // Envio por arquivo para a apuração escolhida. Sem o envio em fluxo no servidor, o caminho é a tela de Nova apuração (envio em JSON).
  async function enviar(arquivos, {caso, escopo, alvo, alvoRecibo, aoConcluir, aoIndisponivel, aoCriar, aoTerminar}) {
    if (ocupado) { avisarOcupado(); return null; }   // a área de envio já diz que há um em andamento; quem chama de outro lugar também não manda um segundo lote por cima do primeiro
    ocupado = true;   // antes de qualquer espera: um segundo clique durante a consulta ao servidor não manda o lote duas vezes
    const titulo = escopo?.novo ? escopo.titulo : window.Catalogo?.caso?.(caso)?.titulo;
    envioDe = typeof titulo === 'string' ? titulo : '';
    avisarOcupado();
    try {
      if (!window.Envio || !(await window.Envio.disponivel())) { await aoIndisponivel?.(arquivos); return null; }   // a trava só solta quando o envio em JSON termina
      // Sem "natureza": o servidor usa a que a apuração já tem.
      // `escopo` é da Nova apuração (novo: true, sem caso: o servidor escolhe o identificador); sem ele, o envio vai à apuração escolhida.
      const versao = sigilo.versaoParaEnviar(escopo?.novo ? undefined : caso), lerImagens = escopo?.novo ? undefined : ocr.valor();
      const resultado = await window.Envio.enviar({escopo: {...(escopo || {novo: false, caso}), ...(versao ? {aviso_sigilo: versao} : {}), ...(lerImagens !== undefined ? {ocr_imagens: lerImagens} : {})}, arquivos, alvo, alvoRecibo, aoCriar, aoTerminar});
      if (resultado.recebidos) { window.Envio.renderRecibo(alvoRecibo, resultado); await aoConcluir?.(resultado); }
      return resultado;
    } finally { ocupado = false; envioDe = ''; avisarOcupado(); }
  }

  window.Documentos = {zona, lista, leitura, enviar, sigilo, ocr, limite, origens, ocupado: () => ocupado};
})();
