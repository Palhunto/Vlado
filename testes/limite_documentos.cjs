'use strict';
// O limite de documentos por apuração (PROD-05; interface/documentos.js; contrato do Prumo, CONTRATO_PRODUTO_ONDA4): o inventário traz limite_de_documentos {usados, limite, restante, de_onde}.
// A tela diz "18 de 200 documentos" ao lado do envio, avisa quando resta pouco e, sem vaga, que um documento NOVO não é aceito. Servidor simulado pelo contrato. DOM sintético.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const CONFIRMADO = {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'};
const inventario = limite => ({caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 18, documentos: [], aviso_sigilo: CONFIRMADO, ...(limite === undefined ? {} : {limite_de_documentos: limite})});
function abrir({limite, idioma = 'pt'} = {}) {
  return criarMesa({papel: 'admin', desktop: true, idioma, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: operacao => ({inventario: inventario(limite === 'ausente' ? undefined : limite), 'codex-listar': {conversas: []}}[operacao] || {})});
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();

test('o contador "18 de 200 documentos" ao lado do envio, com de onde vem o limite e a nota de custo; sem aviso quando sobra bastante', async () => {
  const mesa = abrir({limite: {usados: 18, limite: 200, restante: 182, de_onde: 'padrao'}}); await mesa.esperar(14);
  const alvo = mesa.$('documentos-limite'); assert.equal(alvo.hidden, false);
  assert.equal(texto(mesa.$('documentos-limite-contador')), '18 de 200 documentos');
  assert.match(texto(alvo), /^18 de 200 documentos · o padrão da instalação/); assert.match(texto(alvo), /A análise de uma apuração maior custa mais: mais documentos, mais leitura da IA\./);
  assert.equal(alvo.querySelector('.docs-limite-pouco'), null); assert.equal(alvo.querySelector('.docs-limite-cheio'), null); assert.equal(alvo.classList.contains('docs-limite-aviso'), false);
  for (const [de, frase] of [['organizacao', 'definido para a sua redação'], ['instalacao', 'definido nesta instalação']]) {
    const m = abrir({limite: {usados: 18, limite: 200, restante: 182, de_onde: de}}); await m.esperar(14); assert.match(texto(m.$('documentos-limite')), new RegExp(frase));
  }
  assert.deepEqual(mesa.erros, []);
});

test('quando resta pouco: o aviso com o número de vagas (singular e plural), com sinal e palavra', async () => {
  const quase = abrir({limite: {usados: 185, limite: 200, restante: 15, de_onde: 'padrao'}}); await quase.esperar(14);
  assert.match(texto(quase.$('documentos-limite')), /185 de 200 documentos/); assert.equal(texto(quase.$('documentos-limite').querySelector('.docs-limite-pouco')), 'Restam 15 vagas para documentos novos.');
  assert.ok(quase.$('documentos-limite').querySelector('.docs-limite-pouco svg'), 'o sinal acompanha a palavra'); assert.equal(quase.$('documentos-limite').querySelector('.docs-limite-pouco').getAttribute('role'), 'status');
  const uma = abrir({limite: {usados: 19, limite: 20, restante: 1, de_onde: 'instalacao'}}); await uma.esperar(14); assert.equal(texto(uma.$('documentos-limite').querySelector('.docs-limite-pouco')), 'Resta 1 vaga para documentos novos.');
  const folga = abrir({limite: {usados: 10, limite: 20, restante: 10, de_onde: 'instalacao'}}); await folga.esperar(14); assert.equal(folga.$('documentos-limite').querySelector('.docs-limite-pouco'), null, 'com 10 de 20 vagas ainda não é pouco');
});

test('sem vaga: um documento novo não é aceito, reenviar um já cadastrado vale; a tela não bloqueia o envio (o servidor recusa o lote com a conta)', async () => {
  const mesa = abrir({limite: {usados: 200, limite: 200, restante: 0, de_onde: 'organizacao'}}); await mesa.esperar(14);
  const aviso = mesa.$('documentos-limite').querySelector('.docs-limite-cheio');
  assert.match(texto(aviso), /Limite de documentos atingido: um documento novo não é aceito \(reenviar um já cadastrado vale\)\. Divida o trabalho em outra apuração ou peça ao operador para ampliar o limite\./);
  assert.ok(aviso.querySelector('svg')); assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), null, 'a área de envio segue: reenviar o que já existe vale');
  assert.match(texto(mesa.$('documentos-limite')), /200 de 200 documentos · definido para a sua redação/);
});

test('servidor sem o campo, ou com o campo malformado: o contador não aparece e nada quebra; trocar de apuração limpa', async () => {
  const antigo = abrir({limite: 'ausente'}); await antigo.esperar(14); assert.equal(antigo.$('documentos-limite').hidden, true); assert.equal(antigo.$('documentos-limite').children.length, 0);
  const ruim = abrir({limite: {usados: 'x', limite: 200, restante: -1}}); await ruim.esperar(14); assert.equal(ruim.$('documentos-limite').hidden, true);
  const mesa = abrir({limite: {usados: 18, limite: 200, restante: 182, de_onde: 'padrao'}}); await mesa.esperar(14);
  mesa.janela.Documentos.limite.definir(null); assert.equal(mesa.$('documentos-limite').hidden, true);
  assert.deepEqual([antigo.erros, ruim.erros, mesa.erros], [[], [], []]);
});

test('em inglês o contador, o aviso e a nota de custo saem em inglês', async () => {
  const mesa = abrir({idioma: 'en', limite: {usados: 18, limite: 20, restante: 2, de_onde: 'instalacao'}}); await mesa.esperar(14);
  assert.match(texto(mesa.$('documentos-limite')), /^18 of 20 documents · set in this installation/); assert.match(texto(mesa.$('documentos-limite')), /2 slots left for new documents\./);
  assert.match(texto(mesa.$('documentos-limite')), /Analyzing a larger investigation costs more: more documents, more AI reading\./);
  const cheio = abrir({idioma: 'en', limite: {usados: 20, limite: 20, restante: 0, de_onde: 'padrao'}}); await cheio.esperar(14);
  assert.match(texto(cheio.$('documentos-limite')), /Document limit reached: a new document is not accepted \(re-sending one already registered is fine\)\./);
});

test('a recusa do lote por limite de documentos se traduz pelo código limite_de_documentos, com usados, limite e faltam (Prumo e352018); em português fica o texto do servidor', async () => {
  const PT = 'Lote não cadastrado: a apuração tem 18 de 20 documentos (definido nesta instalação); este lote traz 5 novo(s) e faltam 3 vaga(s). Nenhum arquivo deste lote foi confirmado. Divida o lote ou peça ao operador para ampliar o limite.';
  const corpo = {estado: 'erro', codigo: 'limite_de_documentos', parametros: {usados: 18, limite: 20, faltam: 3}, erro: PT};
  const en = abrir({idioma: 'en'}); await en.esperar(14);
  assert.equal(en.janela.I18N.erro(corpo), 'Batch not registered: the investigation has 18 of 20 documents, and this batch needs 3 more slot(s) than are free. No file in this batch was confirmed. Split the batch or ask the operator to raise the limit.');
  assert.doesNotMatch(en.janela.I18N.erro(corpo), /Lote não cadastrado|vaga/, 'nada em português');
  const pt = abrir(); await pt.esperar(14); assert.equal(pt.janela.I18N.erro(corpo), PT);
});

test('o role=status do aviso de vaga só entra quando o estado muda (o mesmo aviso, de novo, não repete)', async () => {
  const mesa = abrir({limite: {usados: 185, limite: 200, restante: 15, de_onde: 'padrao'}}); await mesa.esperar(14);
  const aviso = () => mesa.$('documentos-limite').querySelector('.docs-limite-pouco, .docs-limite-cheio'), L = mesa.janela.Documentos.limite;
  const inv = restante => ({limite_de_documentos: {usados: 200 - restante, limite: 200, restante, de_onde: 'padrao'}});
  assert.equal(aviso().getAttribute('role'), 'status'); L.definir(inv(15)); assert.equal(aviso().getAttribute('role'), null); L.redesenhar(); assert.equal(aviso().getAttribute('role'), null);
  L.definir(inv(14)); assert.equal(aviso().getAttribute('role'), 'status', 'o número mudou: anuncia'); L.definir(inv(0)); assert.equal(aviso().getAttribute('role'), 'status'); L.definir(inv(0)); assert.equal(aviso().getAttribute('role'), null);
});
