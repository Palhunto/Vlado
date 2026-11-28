'use strict';
// Item 10 (componentes.md#vocabulario): "codex" sai do que a pessoa vê. A área de perguntas é `conversa` no endereço e o parâmetro da conversa é `conversa`;
// por dentro seguem `codex`, #area-codex e #codex-conversa. Os endereços antigos (?area=codex, &codex-conversa=ID) abrem do mesmo jeito, e a barra passa a mostrar
// o endereço novo sem criar entrada no histórico (replaceState). Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const CONVERSA = 'C' + 'a'.repeat(32);
const api = operacao => ({
  'codex-listar': {conversas: [{id: CONVERSA, titulo: 'Quem assinou o contrato?', estado: 'concluida', atualizada_em_utc: '2026-11-26T17:32:00+00:00'}]},
  inventario: {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0}, 'codex-status': {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'}, ambiente: {},
}[operacao] || {});
async function abrir(endereco, extra = {}) {
  const mesa = criarMesa({api, catalogo: [ALFA], url: `http://127.0.0.1:8765/${endereco}`, ...extra});
  await mesa.esperar(14);
  return mesa;
}
const rota = mesa => new URL(mesa.janela.location.href).searchParams;

test('?area=conversa abre a área de perguntas e a barra continua com o endereço novo', async () => {
  const mesa = await abrir('?area=conversa&caso=alfa');
  assert.deepEqual(mesa.erros, []);
  assert.equal(mesa.$('area-codex').hidden, false, 'a área de perguntas está aberta');
  assert.equal(rota(mesa).get('area'), 'conversa');
});

test('endereço antigo ?area=codex abre do mesmo jeito e a barra passa ao endereço novo', async () => {
  for (const desktop of [true, false]) {
    const mesa = await abrir('?area=codex&caso=alfa', {desktop});
    assert.deepEqual(mesa.erros, []);
    assert.equal(mesa.$('area-codex').hidden, false, `área aberta (${desktop ? 'desktop' : 'celular'})`);
    assert.equal(rota(mesa).get('area'), 'conversa', 'a barra mostra o endereço novo');
    assert.equal(rota(mesa).get('caso'), 'alfa');
  }
});

test('o parâmetro da conversa: &conversa=ID abre a conversa, &codex-conversa=ID (antigo) também, e a barra fica com o novo', async () => {
  for (const nome of ['conversa', 'codex-conversa']) {
    const mesa = await abrir(`?area=conversa&caso=alfa&${nome}=${CONVERSA}`);
    assert.deepEqual(mesa.erros, [], nome);
    assert.equal(mesa.$('codex-conversa').value, CONVERSA, `${nome}: a conversa abriu`);
    assert.equal(rota(mesa).get('conversa'), CONVERSA, `${nome}: a barra mostra &conversa=`);
    assert.equal(rota(mesa).has('codex-conversa'), false, `${nome}: o nome antigo sai`);
  }
});

test('os links e a passagem entre áreas usam o nome novo; o interno não vaza para o endereço', async () => {
  const mesa = await abrir('?area=documentos&caso=alfa');
  assert.equal(new URL(mesa.janela.enderecoAreaMesa('codex')).searchParams.get('area'), 'conversa');
  assert.equal(new URL(mesa.janela.enderecoAreaMesa('conversa')).searchParams.get('area'), 'conversa');
  const caminho = mesa.doc.querySelector('a[data-mesa-area="conversa"]');
  assert.ok(caminho, 'o link do caminho da página inicial');
  assert.equal(new URL(caminho.href, 'http://127.0.0.1:8765/').searchParams.get('area'), 'conversa');
  mesa.janela.showArea('conversa'); await mesa.esperar(8);
  assert.equal(mesa.$('area-codex').hidden, false);
  assert.equal(rota(mesa).get('area'), 'conversa');
  mesa.janela.showArea('codex'); await mesa.esperar(8);
  assert.equal(mesa.$('area-codex').hidden, false, 'o nome interno ainda funciona por dentro');
  assert.equal(rota(mesa).get('area'), 'conversa');
});

test('convidado: entra pelo endereço novo (o do servidor, /?area=conversa) e fica na conversa', async () => {
  const mesa = await abrir('?area=conversa', {papel: 'convidado', modo: 'piloto'});
  assert.deepEqual(mesa.erros, []);
  assert.equal(mesa.$('area-codex').hidden, false);
  assert.equal(mesa.janela.contextoCaso(), 'alfa', 'a única apuração do convite vem selecionada');
  assert.equal(rota(mesa).get('area'), 'conversa');
});

test('o texto da tela não diz "codex": nem no texto visível, nem no que a leitura de tela e o mouse mostram (aria-label, title, placeholder, alt), nem nos links', async () => {
  for (const url of ['?area=conversa&caso=alfa', '?area=documentos&caso=alfa', '?area=inicio']) {
    const mesa = await abrir(url);
    const nos = [...mesa.doc.querySelectorAll('*')];
    const texto = nos.filter(no => !['SCRIPT', 'STYLE', 'TEMPLATE'].includes(no.tagName)).map(no => [...(no.childNodes || [])].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ')).join(' ');
    assert.doesNotMatch(texto, /codex/i, `${url}: texto visível`);
    const atributos = nos.flatMap(no => ['aria-label', 'title', 'placeholder', 'alt', 'aria-description', 'data-nome'].map(a => no.getAttribute?.(a) || '')).join(' ');
    assert.doesNotMatch(atributos, /codex/i, `${url}: atributos que a pessoa lê`);
    const links = nos.filter(no => no.tagName === 'A').map(no => no.getAttribute('href') || '').join(' ');
    assert.doesNotMatch(links, /area=codex|codex-conversa/, `${url}: endereços dos links`);
    // as opções do seletor de conversas, os rótulos de botão e o título da página também
    assert.doesNotMatch(String(mesa.doc.title || ''), /codex/i, `${url}: título`);
  }
  const ingles = await abrir('?area=conversa&caso=alfa', {idioma: 'en'});
  const emIngles = [...ingles.doc.querySelectorAll('h1,h2,h3,h4,p,label,button,a,summary,legend,option')].map(no => no.textContent).join(' ');
  assert.doesNotMatch(emIngles, /codex/i, 'em inglês também');
});
