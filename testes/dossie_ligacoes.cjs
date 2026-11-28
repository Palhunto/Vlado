'use strict';
// As ligações da tela do dossiê nos arquivos compartilhados (Prumo, DIVISAO_TELA_DOSSIE, gancho 2): "Dossiê de verificação" ao lado de Exportar no Caderno (sem textoId: o diálogo oferece a escolha)
// e no cabeçalho da conferência do texto (com o id da nota, e com o data-tour onde o tour para no passo 6); só com o módulo e a capacidade; index.html e as rotas servem os arquivos.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const raiz = path.join(__dirname, '..', 'interface');

test('index.html e as rotas servem dossie.js, dossie_gerar.js, dossie.css (depois de componentes_o3.css) e dossie_en.js (só rota, sem <script>)', () => {
  const html = fs.readFileSync(path.join(raiz, 'index.html'), 'utf8'), rotas = fs.readFileSync(path.join(raiz, '..', 'scripts', 'rotas_estaticas.py'), 'utf8');
  assert.ok(html.indexOf('/dossie.css') > html.indexOf('/componentes_o3.css'), 'o css depois do componentes_o3');
  assert.ok(html.indexOf('/dossie.js') > html.indexOf('/lai_recurso.js') && html.indexOf('/dossie_gerar.js') > html.indexOf('/dossie.js'), 'a ordem dos scripts');
  assert.doesNotMatch(html, /dossie_en\.js/, 'dossie_en.js não é <script>');
  assert.ok(html.indexOf('/dossie_publicacao.js') > html.indexOf('/dossie_gerar.js'), 'a publicação depois do gerar');
  assert.ok(html.indexOf('/dossie_entrega.js') > html.indexOf('/dossie_publicacao.js'), 'a entrega depois da publicação');
  assert.ok(html.indexOf('/dossie_origem.js') > html.indexOf('/dossie_entrega.js'), 'a origem depois da entrega');
  assert.ok(html.indexOf('/dossie_ocr.js') > html.indexOf('/dossie_origem.js'), 'o OCR depois da origem');
  assert.ok(html.indexOf('/dossie_outro_lado.js') > html.indexOf('/dossie_ocr.js'), 'o outro lado depois do OCR');
  for (const rota of ['/dossie.js', '/dossie_gerar.js', '/dossie_publicacao.js', '/dossie_entrega.js', '/dossie_origem.js', '/dossie_ocr.js', '/dossie_outro_lado.js', '/dossie.css', '/dossie_en.js']) assert.ok(rotas.includes(`'${rota}'`), rota);
});

test('Caderno: o botão "Dossiê de verificação" abre Dossie.abrir com a apuração (sem textoId) e o próprio botão como gatilho; só com apuração escolhida', async () => {
  const chamadas = [];
  const mesa = criarMesa({modo: 'local', desktop: true, catalogo: [ALFA], scripts: PILHA, url: 'http://127.0.0.1:8765/?area=apuracao&caso=alfa',
    api: op => ({'apuracao-notas': {caso: 'alfa', revisao_caderno: 1, notas: []}, inventario: {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0}, 'codex-listar': {conversas: []}}[op] || {}),
    preparar: janela => { janela.Dossie = {abrir: argumentos => { chamadas.push(argumentos); return Promise.resolve(true); }}; }});
  await mesa.esperar(20);
  const botao = mesa.$('apuracao-dossie'); assert.ok(botao); assert.equal(texto(botao), 'Dossiê de verificação'); assert.equal(botao.getAttribute('data-requer'), 'dossie-resumo');
  assert.equal(botao.disabled, false, 'com a apuração escolhida'); botao.click();
  assert.equal(chamadas.length, 1); assert.equal(chamadas[0].caso, 'alfa'); assert.equal('textoId' in chamadas[0], false, 'sem textoId: o diálogo pede a escolha'); assert.equal(chamadas[0].gatilho, botao);
  assert.deepEqual(mesa.erros, []);
});

test('Caderno sem o módulo do dossiê: o botão fica desabilitado e nada quebra', async () => {
  const mesa = criarMesa({modo: 'local', desktop: true, catalogo: [ALFA], scripts: PILHA, url: 'http://127.0.0.1:8765/?area=apuracao&caso=alfa',
    api: op => ({'apuracao-notas': {caso: 'alfa', revisao_caderno: 1, notas: []}, inventario: {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0}, 'codex-listar': {conversas: []}}[op] || {})});
  await mesa.esperar(20); assert.equal(mesa.$('apuracao-dossie').disabled, true); mesa.$('apuracao-dossie').click(); assert.deepEqual(mesa.erros, []);
});

const VISAO = {caso: 'alfa', id: 'C' + 'a'.repeat(32), sha256: 'b'.repeat(64), titulo: 'Reportagem sintética', texto: 'A fonte declara valor 12.', versao: 1,
  resumo: {total: 1, por_estado: {sem_suporte: 0, suporte_parcial: 0, suportada: 1, revisada_por_humano: 0}, com_sinais: 0, reabertas: 0}, versoes: [], aviso: 'Sinais.',
  afirmacoes: [{id: 'F' + '1'.repeat(32), identificador: 'AF-alfa-01', texto: 'A fonte declara valor 12.', inicio: 0, fim: 25, estado: 'suportada', estado_automatico: 'suportada', sinais: [], reaberta: false, revisao_humana: null, evidencias: []}]};
async function conferencia(capacidades, comModulo = true, ajustar = null) {
  const chamadas = [];
  const mesa = criarMesa({modo: 'piloto', desktop: true, scripts: ['i18n_en.js', 'i18n.js', 'leitura.js', 'app.js', 'redacao.js'], armazenamento: {},
    api: op => ({'redacao-listar': {caso: 'alfa', textos: [{id: VISAO.id, titulo: VISAO.titulo, versao: 1, resumo: VISAO.resumo}], divergentes: []}, 'redacao-conferir': structuredClone(VISAO)}[op] || {}),
    preparar: janela => {
      const doc = janela.document, abas = [], el = (tag, t, c) => { const n = doc.createElement(tag); if (t !== undefined) n.textContent = t; if (c) n.className = c; return n; };
      janela.Quadros = {t: (x, v) => janela.I18N ? janela.I18N.t(x, v) : x, dado: (tag, t, c) => { const n = el(tag, t, c); n.setAttribute('translate', 'no'); return n; }, botao: (r, c = 'secondary') => { const b = el('button', r, c); b.type = 'button'; return b; },
        estado: (alvo, tipo, t) => { const p = el('p', t, 'quadro-estado'); alvo.replaceChildren(p); return p; }, evidencia: (_, v, tag = 'li') => el(tag, 'x', 'quadro-evidencia'),
        quadro: (chave, carregar) => async (painel, caso) => { await carregar(painel, caso, () => true); }, registrarAba: r => abas.push(r), capaz: op => capacidades.includes(op)};
      janela.abas = abas;
      if (comModulo) janela.Dossie = {abrir: argumentos => { chamadas.push(argumentos); return Promise.resolve(true); }};
      if (comModulo) ajustar?.(janela);
    }});
  await mesa.esperar(8);
  const painel = mesa.doc.createElement('div'); mesa.doc.body.append(painel);
  await mesa.janela.abas.find(a => a.id === 'redacao').carregar(painel, 'alfa'); await mesa.esperar(4);
  painel.querySelector('.redacao-textos button').click(); await mesa.esperar(8);
  return {mesa, painel, chamadas};
}

test('conferência do texto: "Dossiê de verificação" no cabeçalho abre Dossie.abrir com a apuração e o id da nota; leva data-tour="exportar"', async () => {
  const f = await conferencia(['redacao-conferir', 'dossie-resumo']);
  const botao = [...f.painel.querySelectorAll('.redacao-cabeca button')].find(b => texto(b) === 'Dossiê de verificação'); assert.ok(botao); assert.equal(botao.dataset.tour, 'exportar');
  botao.click(); assert.equal(f.chamadas.length, 1); assert.equal(f.chamadas[0].caso, 'alfa'); assert.equal(f.chamadas[0].textoId, VISAO.id); assert.equal(f.chamadas[0].gatilho, botao); assert.deepEqual(f.mesa.erros, []);
});

test('sem a capacidade dossie-resumo, ou sem o módulo, a conferência do texto não oferece o dossiê', async () => {
  const sem = await conferencia(['redacao-conferir']); assert.equal([...sem.painel.querySelectorAll('button')].some(b => texto(b) === 'Dossiê de verificação'), false);
  const semModulo = await conferencia(['redacao-conferir', 'dossie-resumo'], false); assert.equal([...semModulo.painel.querySelectorAll('button')].some(b => texto(b) === 'Dossiê de verificação'), false);
});

test('a barra da publicação: o gancho recebe caso, textoId, título e aoMudar; a barra entra no cabeçalho da nota; aoMudar recarrega a conferência; sem o gancho ou sem barra, nada quebra', async () => {
  let recebido = null;
  const f = await conferencia(['redacao-conferir', 'dossie-resumo'], true, janela => {
    janela.Dossie.botaoPublicacao = async argumentos => { recebido = argumentos; const b = janela.document.createElement('button'); b.textContent = 'Registrar a publicação'; b.className = 'barra-publicacao'; return b; };
  });
  await f.mesa.esperar(8);
  assert.equal(recebido.caso, 'alfa'); assert.equal(recebido.textoId, VISAO.id); assert.equal(recebido.titulo, VISAO.titulo); assert.equal(typeof recebido.aoMudar, 'function');
  assert.ok(f.painel.querySelector('.redacao-cabeca .redacao-publicacao .barra-publicacao'), 'a barra no cabeçalho');
  const antes = f.mesa.chamadas.filter(c => c.operacao === 'redacao-conferir').length; await recebido.aoMudar(); await f.mesa.esperar(8);
  assert.equal(f.mesa.chamadas.filter(c => c.operacao === 'redacao-conferir').length, antes + 1, 'aoMudar recarrega a conferência');
  const nula = await conferencia(['redacao-conferir'], true, janela => { janela.Dossie.botaoPublicacao = async () => null; }); await nula.mesa.esperar(8);
  assert.equal(nula.painel.querySelector('.redacao-publicacao').children.length, 0, 'null: nada anexado'); assert.deepEqual(nula.mesa.erros, []);
  const quebra = await conferencia(['redacao-conferir'], true, janela => { janela.Dossie.botaoPublicacao = () => { throw new Error('x'); }; }); await quebra.mesa.esperar(8);
  assert.ok(quebra.painel.querySelector('.redacao-cabeca'), 'a nota abriu mesmo com o gancho lançando'); assert.deepEqual(quebra.mesa.erros, []);
});


test('a pílula das incompletas: o gancho recebe caso e textoId; fica ao lado do contador "a revisar" (ou sozinha, sem a revisão); null não anexa; falha do gancho não quebra', async () => {
  let recebido = null;
  const pilula = janela => { janela.Dossie.pilula = async argumentos => { recebido = argumentos; const b = janela.document.createElement('button'); b.textContent = '1 incompleta para o dossiê'; b.className = 'dossie-pilula'; return b; }; };
  const revisor = await conferencia(['redacao-conferir', 'dossie-resumo', 'redacao-revisar'], true, pilula); await revisor.mesa.esperar(8);
  assert.equal(recebido.caso, 'alfa'); assert.equal(recebido.textoId, VISAO.id);
  assert.ok(revisor.painel.querySelector('.redacao-fila .redacao-dossie-pilula .dossie-pilula'), 'dentro da barra do contador "a revisar"');
  const leitor = await conferencia(['redacao-conferir', 'dossie-resumo'], true, pilula); await leitor.mesa.esperar(8);
  assert.ok(leitor.painel.querySelector('.redacao-dossie-pilula .dossie-pilula'), 'sozinha, sem a barra da revisão'); assert.equal(leitor.painel.querySelector('.redacao-fila'), null);
  const nula = await conferencia(['redacao-conferir'], true, janela => { janela.Dossie.pilula = async () => null; }); await nula.mesa.esperar(8);
  assert.equal(nula.painel.querySelector('.redacao-dossie-pilula').children.length, 0); assert.deepEqual(nula.mesa.erros, []);
  const quebra = await conferencia(['redacao-conferir'], true, janela => { janela.Dossie.pilula = () => { throw new Error('x'); }; }); await quebra.mesa.esperar(8);
  assert.ok(quebra.painel.querySelector('.redacao-cabeca'), 'a nota abriu mesmo com o gancho lançando'); assert.deepEqual(quebra.mesa.erros, []);
});

test('«Ir para a afirmação» (evento dossie-ir-afirmacao): a nota aberta escolhe a frase de identificador igual; outro texto ou identificador desconhecido não faz nada; sem o evento do dossiê nada quebra', async () => {
  const f = await conferencia(['redacao-conferir', 'dossie-resumo']); await f.mesa.esperar(8);
  const frase = () => f.painel.querySelector(`.redacao-afirmacao[data-afirmacao="${VISAO.afirmacoes[0].id}"]`);
  assert.notEqual(frase().getAttribute('aria-pressed'), 'true', 'nada escolhido no começo');
  f.mesa.janela.dispatchEvent(new Evento('dossie-ir-afirmacao', {detail: {caso: 'alfa', textoId: 'C' + 'z'.repeat(32), identificador: 'AF-alfa-01'}})); await f.mesa.esperar(4);
  assert.notEqual(frase().getAttribute('aria-pressed'), 'true', 'outro texto: ignora');
  f.mesa.janela.dispatchEvent(new Evento('dossie-ir-afirmacao', {detail: {caso: 'alfa', textoId: VISAO.id, identificador: 'AF-alfa-99'}})); await f.mesa.esperar(4);
  assert.notEqual(frase().getAttribute('aria-pressed'), 'true', 'identificador desconhecido: ignora');
  f.mesa.janela.dispatchEvent(new Evento('dossie-ir-afirmacao', {detail: {caso: 'alfa', textoId: VISAO.id, identificador: 'AF-alfa-01'}})); await f.mesa.esperar(8);
  assert.equal(frase().getAttribute('aria-pressed'), 'true', 'escolheu a frase'); assert.deepEqual(f.mesa.erros, []);
  // recarregar a nota não soma ouvintes: um evento, uma escolha (a segunda conferência substitui a primeira)
  const outra = await conferencia(['redacao-conferir', 'dossie-resumo']); outra.mesa.janela.dispatchEvent(new Evento('dossie-ir-afirmacao', {detail: {caso: 'alfa', identificador: 'AF-alfa-01'}})); await outra.mesa.esperar(8);
  assert.deepEqual(outra.mesa.erros, []);
});


test('o campo «Origem» no cartão do documento: o gancho recebe caso e documento; o campo entra na célula do nome; null não anexa; um gancho que lança não quebra a tabela', async () => {
  const INV = {caso_id: 'alfa', documentos: [{id: 'D001', nome_recebido: 'contrato.pdf', sha256: 'a'.repeat(64), bytes: 10, extracao_pdf: {paginas_pdf: 1, paginas_sem_texto: [], paginas_ocr: [], paginas_com_erro: []}},
    {id: 'D002', nome_recebido: 'carta.pdf', sha256: 'b'.repeat(64), bytes: 10, extracao_pdf: {paginas_pdf: 1, paginas_sem_texto: [], paginas_ocr: [], paginas_com_erro: []}}]};
  const desenhar = async gancho => {
    const mesa = criarMesa({modo: 'piloto', desktop: true, armazenamento: {}, preparar: janela => { if (gancho) janela.Dossie = {campoOrigem: gancho(janela)}; }});
    await mesa.esperar(8);
    const alvo = mesa.doc.createElement('div'); mesa.doc.body.append(alvo); mesa.janela.Documentos.lista(alvo, INV, {}); await mesa.esperar(8);
    return {mesa, alvo};
  };
  const recebidos = [];
  const f = await desenhar(janela => async argumentos => { recebidos.push(argumentos); if (argumentos.documento.id === 'D002') return null; const p = janela.document.createElement('p'); p.className = 'dossie-origem'; p.textContent = 'Origem não registrada'; return p; });
  assert.deepEqual(recebidos.map(r => [r.caso, r.documento.id]), [['alfa', 'D001'], ['alfa', 'D002']]);
  const linhas = [...f.alvo.querySelectorAll('tbody tr')];
  assert.ok(linhas[0].querySelector('.docs-nome .docs-origem .dossie-origem'), 'o campo no cartão do D001'); assert.equal(linhas[1].querySelector('.dossie-origem'), null, 'null: nada anexado ao D002');
  const quebra = await desenhar(() => () => { throw new Error('x'); });
  assert.equal(quebra.alvo.querySelectorAll('tbody tr').length, 2, 'a tabela segue inteira'); assert.deepEqual(quebra.mesa.erros, []);
  const sem = await desenhar(null); assert.equal(sem.alvo.querySelectorAll('tbody tr').length, 2); assert.equal(sem.alvo.querySelector('.docs-origem'), null, 'sem o módulo, nada');
});


test('«Origem» marcada como fonte protegida: a Mesa relê o inventário (o nome do arquivo some); outra origem ou outra apuração não relê', async () => {
  const INV = {caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 1, documentos: [{id: 'D001', nome_recebido: 'contrato.pdf', sha256: 'a'.repeat(64), bytes: 10}]};
  const mesa = criarMesa({papel: 'admin', modo: 'piloto', desktop: true, catalogo: [{id: 'alfa', titulo: 'Pauta Alfa', rodadas: []}], url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: op => ({inventario: INV, 'codex-listar': {conversas: []}}[op] || {})});
  await mesa.esperar(12);
  const lidas = () => mesa.chamadas.filter(c => c.operacao === 'inventario').length, antes = lidas();
  mesa.janela.dispatchEvent(new Evento('dossie-origem-mudou', {detail: {caso: 'alfa', documentoId: 'D001', tipo: 'download'}})); await mesa.esperar(8);
  mesa.janela.dispatchEvent(new Evento('dossie-origem-mudou', {detail: {caso: 'beta', documentoId: 'D001', tipo: 'fonte_protegida'}})); await mesa.esperar(8);
  assert.equal(lidas(), antes, 'download ou outra apuração: não relê');
  mesa.janela.dispatchEvent(new Evento('dossie-origem-mudou', {detail: {caso: 'alfa', documentoId: 'D001', tipo: 'fonte_protegida'}})); await mesa.esperar(12);
  assert.ok(lidas() >= antes + 1, 'fonte protegida: relê o inventário (a lista de Documentos e a de Perguntar)'); assert.deepEqual(mesa.erros, []);
});


test('«Conferi este trecho no original»: o gancho recebe caso, textoId e a evidência (documento, página, trecho); o botão entra no cartão; null ou gancho que lança não quebra o painel', async () => {
  const EV = {documento: {documento_id: 'D002', original_sha256: 'c'.repeat(64), nome: 'medicao.pdf'}, trecho: 'Valor medido: 12.', localizador: {pagina_pdf: 1, legivel: 'p. 1'}};
  const comEvidencia = {...VISAO, afirmacoes: [{...VISAO.afirmacoes[0], evidencias: [{referencia: 'R1', documento_id: 'D002', estado: 'disponivel', suporte: 'suportado', natureza: 'declaracao_documental', papel: 'suporte', evidencia: EV, localizador: EV.localizador}]}]};
  const abrir = async gancho => {
    const mesa = criarMesa({modo: 'piloto', desktop: true, scripts: ['i18n_en.js', 'i18n.js', 'leitura.js', 'app.js', 'redacao.js'], armazenamento: {},
      api: op => ({'redacao-listar': {caso: 'alfa', textos: [{id: VISAO.id, titulo: VISAO.titulo, versao: 1, resumo: VISAO.resumo}], divergentes: []}, 'redacao-conferir': structuredClone(comEvidencia)}[op] || {}),
      preparar: janela => {
        const doc = janela.document, abas = [], el = (tag, t, c) => { const n = doc.createElement(tag); if (t !== undefined) n.textContent = t; if (c) n.className = c; return n; };
        janela.Quadros = {t: (x, v) => janela.I18N ? janela.I18N.t(x, v) : x, dado: (tag, t, c) => el(tag, t, c), botao: (r, c = 'secondary') => { const b = el('button', r, c); b.type = 'button'; return b; },
          estado: (alvo, tipo, t) => { const p = el('p', t, 'quadro-estado'); alvo.replaceChildren(p); return p; }, evidencia: () => el('li', 'evidência', 'quadro-evidencia'),
          quadro: (chave, carregar) => async (painel, caso) => { await carregar(painel, caso, () => true); }, registrarAba: r => abas.push(r), capaz: () => true};
        janela.abas = abas; if (gancho) janela.Dossie = {botaoOcr: gancho(janela)};
      }});
    await mesa.esperar(8);
    const painel = mesa.doc.createElement('div'); mesa.doc.body.append(painel);
    await mesa.janela.abas.find(a => a.id === 'redacao').carregar(painel, 'alfa'); await mesa.esperar(4);
    painel.querySelector('.redacao-textos button').click(); await mesa.esperar(8);
    painel.querySelector('.redacao-afirmacao').click(); await mesa.esperar(8);
    return {mesa, painel};
  };
  const recebidos = [];
  const f = await abrir(janela => async a => { recebidos.push(a); const b = janela.document.createElement('button'); b.className = 'dossie-ocr-botao'; b.textContent = 'Conferi este trecho no original'; return b; });
  assert.equal(recebidos.length, 1); assert.equal(recebidos[0].caso, 'alfa'); assert.equal(recebidos[0].textoId, VISAO.id);
  assert.deepEqual(JSON.parse(JSON.stringify(recebidos[0].evidencia)), {documento_id: 'D002', pagina_pdf: 1, trecho: 'Valor medido: 12.', documento_sha256: 'c'.repeat(64)});
  assert.ok(f.painel.querySelector('.quadro-evidencia .redacao-ocr .dossie-ocr-botao'), 'o botão no cartão da evidência');
  const nulo = await abrir(() => async () => null); assert.equal(nulo.painel.querySelector('.redacao-ocr').children.length, 0);
  const quebra = await abrir(() => () => { throw new Error('x'); });
  assert.ok(quebra.painel.querySelector('.quadro-evidencia'), 'o painel da afirmação abriu'); assert.deepEqual(quebra.mesa.erros, []);
});


test('«Outro lado» na afirmação: o gancho recebe o caso e o identificador AF-…; o bloco entra no painel abaixo do tipo de enunciado; null ou gancho que lança não quebra o painel', async () => {
  const comEvidencia = {...VISAO};
  const abrir = async gancho => {
    const mesa = criarMesa({modo: 'piloto', desktop: true, scripts: ['i18n_en.js', 'i18n.js', 'leitura.js', 'app.js', 'redacao.js'], armazenamento: {},
      api: op => ({'redacao-listar': {caso: 'alfa', textos: [{id: VISAO.id, titulo: VISAO.titulo, versao: 1, resumo: VISAO.resumo}], divergentes: []}, 'redacao-conferir': structuredClone(comEvidencia)}[op] || {}),
      preparar: janela => {
        const doc = janela.document, abas = [], el = (tag, t, c) => { const n = doc.createElement(tag); if (t !== undefined) n.textContent = t; if (c) n.className = c; return n; };
        janela.Quadros = {t: (x, v) => janela.I18N ? janela.I18N.t(x, v) : x, dado: (tag, t, c) => el(tag, t, c), botao: (r, c = 'secondary') => { const b = el('button', r, c); b.type = 'button'; return b; },
          estado: (alvo, tipo, t) => { const p = el('p', t, 'quadro-estado'); alvo.replaceChildren(p); return p; }, evidencia: () => el('li', 'evidência', 'quadro-evidencia'),
          quadro: (chave, carregar) => async (painel, caso) => { await carregar(painel, caso, () => true); }, registrarAba: r => abas.push(r), capaz: () => true};
        janela.abas = abas; if (gancho) janela.Dossie = {blocoOutroLado: gancho(janela)};
      }});
    await mesa.esperar(8);
    const painel = mesa.doc.createElement('div'); mesa.doc.body.append(painel);
    await mesa.janela.abas.find(a => a.id === 'redacao').carregar(painel, 'alfa'); await mesa.esperar(4);
    painel.querySelector('.redacao-textos button').click(); await mesa.esperar(8);
    painel.querySelector('.redacao-afirmacao').click(); await mesa.esperar(8);
    return {mesa, painel};
  };
  const recebidos = [];
  const f = await abrir(janela => async a => { recebidos.push(JSON.parse(JSON.stringify(a))); const s = janela.document.createElement('section'); s.className = 'dossie-outro-lado'; return s; });
  assert.deepEqual(recebidos, [{caso: 'alfa', afirmacao: {identificador: 'AF-alfa-01'}}]);
  assert.ok(f.painel.querySelector('.redacao-outro-lado .dossie-outro-lado'), 'o bloco no painel da afirmação');
  const nulo = await abrir(() => async () => null); assert.equal(nulo.painel.querySelector('.redacao-outro-lado').children.length, 0);
  const quebra = await abrir(() => () => { throw new Error('x'); }); assert.ok(quebra.painel.querySelector('.redacao-outro-lado'), 'o painel abriu'); assert.deepEqual(quebra.mesa.erros, []);
});

test('«Outro lado» em Pedidos e prazos: o cartão do pedido do tipo outro_lado recebe o registro do contato; outro tipo não; gancho que lança não quebra o cartão', async () => {
  const pedido = (id, tipo) => ({id, caso: 'alfa', sha256: 'e'.repeat(64), diligencia: {acao: 'Procurar a Secretaria', responsavel: 'Ana Lima', prazo: null, estado: 'em_andamento', tipo, destinatario: 'Secretaria de Obras',
    origem: {redacao: 'Lacuna.', identidade: {tipo: 'livre'}}, respostas: []}, historico: []});
  const montar = async gancho => {
    const mesa = criarMesa({modo: 'conta', catalogo: [{id: 'alfa', titulo: 'Alfa', rodadas: []}], api: op => ({'codex-listar': {conversas: []}, inventario: {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0},
      'diligencias-listar': {resultados: [pedido('Dolado', 'outro_lado'), pedido('Dentrevista', 'entrevista')], total: 2}}[op] || {})});
    mesa.avaliar('window.contextoCaso = () => "alfa";');
    if (gancho) gancho(mesa);
    mesa.janela.dispatchEvent(new Evento('diligencias-abrir')); await mesa.esperar(14);
    return mesa;
  };
  const recebidos = [];
  const m = await montar(mesa => { mesa.janela.Dossie = {registroOutroLado: async a => { recebidos.push(JSON.parse(JSON.stringify(a))); const d = mesa.janela.document.createElement('div'); d.className = 'dossie-outro-lado'; return d; }}; });
  assert.deepEqual(recebidos, [{caso: 'alfa', diligencia: {id: 'Dolado', destinatario: 'Secretaria de Obras'}}]);
  assert.ok(m.doc.querySelector('[data-diligencia="Dolado"] .diligencia-outro-lado .dossie-outro-lado')); assert.equal(m.doc.querySelector('[data-diligencia="Dentrevista"] .diligencia-outro-lado'), null);
  const quebra = await montar(mesa => { mesa.janela.Dossie = {registroOutroLado: () => { throw new Error('x'); }}; });
  assert.equal(quebra.doc.querySelectorAll('.diligence-entry').length, 2, 'os dois cartões abriram'); assert.deepEqual(quebra.erros, []);
});


test('Perguntar: marcar um documento como fonte protegida redesenha a lista de documentos com o nome público, sem recarregar; outra origem ou outra apuração não relê (B2 da Coruja)', async () => {
  let inv = {caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 1, documentos: [{id: 'D001', nome_recebido: 'tabela.csv', sha256: 'a'.repeat(64), bytes: 10}]};
  const mesa = criarMesa({papel: 'admin', modo: 'piloto', desktop: true, catalogo: [{id: 'alfa', titulo: 'Pauta Alfa', rodadas: []}], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa',
    api: op => ({inventario: structuredClone(inv), 'codex-listar': {conversas: []}}[op] || {})});
  await mesa.esperar(16);
  assert.match(mesa.$('codex-inventario').textContent, /tabela/, 'antes: o nome do arquivo'); assert.match(mesa.$('codex-inventario').textContent, /tabela\.csv/, 'e o nome recebido nos detalhes técnicos');
  inv = {...inv, documentos: [{id: 'D001', titulo_documento: 'Documento de fonte protegida D001', sha256: 'a'.repeat(64), bytes: 10, protegido_por_fonte: true}]};
  const lidas = () => mesa.chamadas.filter(c => c.operacao === 'inventario').length, antes = lidas();
  mesa.janela.dispatchEvent(new Evento('dossie-origem-mudou', {detail: {caso: 'alfa', documentoId: 'D001', tipo: 'download'}}));
  mesa.janela.dispatchEvent(new Evento('dossie-origem-mudou', {detail: {caso: 'beta', documentoId: 'D001', tipo: 'fonte_protegida'}})); await mesa.esperar(8);
  assert.equal(lidas(), antes, 'outra origem ou outra apuração: não relê'); assert.match(mesa.$('codex-inventario').textContent, /tabela\.csv/);
  mesa.janela.dispatchEvent(new Evento('dossie-origem-mudou', {detail: {caso: 'alfa', documentoId: 'D001', tipo: 'fonte_protegida'}})); await mesa.esperar(12);
  assert.equal(lidas(), antes + 1); const texto = mesa.$('codex-inventario').textContent;
  assert.match(texto, /Documento de fonte protegida D001/, 'o nome público'); assert.doesNotMatch(texto, /tabela\.csv|tabela/, 'o nome recebido some da lista e dos detalhes técnicos'); assert.deepEqual(mesa.erros, []);
});
