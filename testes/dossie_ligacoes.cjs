'use strict';
// As ligações da tela do dossiê nos arquivos compartilhados (Prumo, DIVISAO_TELA_DOSSIE, gancho 2): "Dossiê de verificação" ao lado de Exportar no Caderno (sem textoId: o diálogo oferece a escolha)
// e no cabeçalho da conferência do texto (com o id da nota, e com o data-tour onde o tour para no passo 6); só com o módulo e a capacidade; index.html e as rotas servem os arquivos.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, PILHA} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const raiz = path.join(__dirname, '..', 'interface');

test('index.html e as rotas servem dossie.js, dossie_gerar.js, dossie.css (depois de componentes_o3.css) e dossie_en.js (só rota, sem <script>)', () => {
  const html = fs.readFileSync(path.join(raiz, 'index.html'), 'utf8'), rotas = fs.readFileSync(path.join(raiz, '..', 'scripts', 'rotas_estaticas.py'), 'utf8');
  assert.ok(html.indexOf('/dossie.css') > html.indexOf('/componentes_o3.css'), 'o css depois do componentes_o3');
  assert.ok(html.indexOf('/dossie.js') > html.indexOf('/lai_recurso.js') && html.indexOf('/dossie_gerar.js') > html.indexOf('/dossie.js'), 'a ordem dos scripts');
  assert.doesNotMatch(html, /dossie_en\.js/, 'dossie_en.js não é <script>');
  assert.ok(html.indexOf('/dossie_publicacao.js') > html.indexOf('/dossie_gerar.js'), 'a publicação depois do gerar');
  for (const rota of ['/dossie.js', '/dossie_gerar.js', '/dossie_publicacao.js', '/dossie.css', '/dossie_en.js']) assert.ok(rotas.includes(`'${rota}'`), rota);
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
  afirmacoes: [{id: 'F' + '1'.repeat(32), texto: 'A fonte declara valor 12.', inicio: 0, fim: 25, estado: 'suportada', estado_automatico: 'suportada', sinais: [], reaberta: false, revisao_humana: null, evidencias: []}]};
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
});
