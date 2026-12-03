'use strict';
// Dossiê de verificação, a conferência do OCR por trecho (interface/dossie_ocr.js; componentes.md#dossie, R-DOS-6): o botão só onde o servidor diz que a página veio de OCR e ninguém conferiu,
// «Conferido no original por … em …», o nome declarado no modo local e as recusas. Respostas reais do servidor (testes/fixtures/dossie/).
const test = require('node:test');
const assert = require('node:assert/strict');
const {ler, montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const FX = Object.fromEntries(['resumo_ocr_pendente', 'ocr_listar_vazia', 'ocr_listar_conferida', 'ocr_conferida', 'ocr_conferida_local', 'erro_ocr_repetido', 'erro_ocr_local_sem_nome'].map(n => [n, ler(n)]));
const PENDENTE = FX.resumo_ocr_pendente.textos[0].ocr_pendentes[0];
const EVIDENCIA = {documento_id: PENDENTE.documento_id, pagina_pdf: PENDENTE.pagina_pdf, trecho: PENDENTE.trecho};
const HEX32 = /^[0-9a-f]{32}$/;

function iniciar({resumo = FX.resumo_ocr_pendente, ocr = FX.ocr_listar_vazia, extras = {}, ...resto} = {}) { return montar({respostas: {'dossie-resumo': resumo, 'ocr-listar': ocr, ...extras}, ...resto}); }
async function botao(m, evidencia = EVIDENCIA, opcoes = {}) {
  const el = await m.janela.Dossie.botaoOcr({caso: 'alfa', evidencia, ...opcoes});
  if (el) m.janela.document.body.append(el);
  return el;
}

test('onde o servidor diz que a página é OCR e ninguém conferiu: «OCR não conferido» e o botão; o trecho com espaços diferentes é o mesmo trecho', async () => {
  const m = iniciar(); const b = await botao(m, {...EVIDENCIA, trecho: `  ${EVIDENCIA.trecho.replace(/ /g, '   ')} `});
  assert.equal(texto(b), 'OCR não conferido Conferi este trecho no original');
  assert.deepEqual(m.de('dossie-resumo')[0].dados, {caso: 'alfa'}); assert.deepEqual(m.de('ocr-listar')[0].dados, {caso: 'alfa'});
});

test('conferir manda o documento, o hash, a página e o trecho; o nome e a hora são do servidor; depois vira «Conferido no original por … em …»', async () => {
  const eventos = [];
  const m = iniciar({extras: {'ocr-conferir': FX.ocr_conferida}}); m.janela.addEventListener('dossie-ocr-mudou', e => eventos.push(JSON.parse(JSON.stringify(e.detail))));
  const b = await botao(m); por(b, 'Conferi este trecho no original').click(); await m.esperar(10);
  const c = m.de('ocr-conferir')[0].dados;
  assert.deepEqual({...c, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, documento_id: 'D001', documento_sha256: PENDENTE.documento_sha256, pagina_pdf: 2, trecho: PENDENTE.trecho});
  assert.match(c.requisicao_id, HEX32); assert.equal(c.autor, undefined, 'com conta, o nome vem da conta');
  assert.equal(texto(b), '✓ Conferido no original por Ana Lima em 29/11');
  assert.deepEqual(eventos, [{caso: 'alfa', documentoId: 'D001', paginaPdf: 2}]);
});

test('o trecho já conferido aparece como conferido, sem botão; o que não é OCR (ou não tem página) não ganha nada', async () => {
  const m = iniciar({ocr: FX.ocr_listar_conferida}); assert.equal(texto(await botao(m)), '✓ Conferido no original por Ana Lima em 29/11');
  const outra = iniciar(); assert.ok((await botao(outra, {...EVIDENCIA, pagina_pdf: 1})) === null, 'página que não veio de OCR');
  assert.ok((await botao(outra, {...EVIDENCIA, documento_id: 'D002'})) === null);
  assert.ok((await botao(outra, {...EVIDENCIA, pagina_pdf: null})) === null);
  assert.ok((await botao(outra, {documento_id: 'D001'})) === null);
  assert.ok((await botao(outra, {documento_id: 'D001', localizador: {pagina_pdf: 2}, trecho: PENDENTE.trecho})) !== null, 'a página também vale em localizador');
});

test('no modo local a pessoa declara o nome: o primeiro clique pede o nome, sem nome nada vai, e a marca diz «(autor declarado)»', async () => {
  const m = iniciar({modo: 'local', extras: {'ocr-conferir': FX.ocr_conferida_local}}); const b = await botao(m);
  const nome = b.querySelector('.dossie-campo'); assert.equal(nome.hidden, true, 'o campo só aparece quando a pessoa pede');
  por(b, 'Conferi este trecho no original').click(); await m.esperar(4);
  assert.equal(nome.hidden, false); assert.match(texto(nome), /^Seu nome$/); assert.equal(m.de('ocr-conferir').length, 0);
  por(b, 'Conferi este trecho no original').click(); await m.esperar(4);
  assert.match(texto(b.querySelector('.dossie-estado')), /^✕ Informe o seu nome\.$/); assert.equal(m.de('ocr-conferir').length, 0);
  const entrada = nome.querySelector('input'); entrada.value = 'Ana Lima'; entrada.dispatchEvent(new m.janela.Event('input'));
  por(b, 'Conferi este trecho no original').click(); await m.esperar(10);
  assert.equal(m.de('ocr-conferir')[0].dados.autor, 'Ana Lima');
  assert.equal(texto(b), '✓ Conferido no original por Ana Lima em 29/11 (autor declarado)');
});

test('a recusa do servidor aparece e o botão volta; o mesmo trecho conferido por outra pessoa: a próxima tentativa é outra', async () => {
  let vez = 0; const m = iniciar({extras: {'ocr-conferir': () => { vez++; throw Erro(FX.erro_ocr_repetido.erro, 'ocr_ja_conferido'); }}}); const b = await botao(m);
  por(b, 'Conferi este trecho no original').click(); await m.esperar(10);
  assert.match(texto(b.querySelector('.dossie-estado')), /^✕ Este trecho já foi conferido no original\.$/);
  por(b, 'Conferi este trecho no original').click(); await m.esperar(10);
  const [a, c] = m.de('ocr-conferir').map(x => x.dados.requisicao_id); assert.notEqual(a, c);
});

test('sem permissão: quem só lê vê «OCR não conferido» sem botão; sem as leituras, nada; nunca lança', async () => {
  assert.equal(texto(await botao(iniciar({pode: op => op !== 'ocr-conferir'}))), 'OCR não conferido');
  assert.ok((await botao(iniciar({pode: op => op !== 'ocr-listar'}))) === null);
  assert.ok((await botao(iniciar({pode: op => op !== 'dossie-resumo'}))) === null);
  const falha = iniciar({extras: {'ocr-listar': Erro('Não foi possível completar a operação.', 'erro')}}); assert.ok((await botao(falha)) === null); assert.deepEqual(falha.erros, []);
});

test('em inglês: botão, marca e o autor declarado', async () => {
  const m = iniciar({idioma: 'en'}); const b = await botao(m); assert.equal(texto(b), 'OCR not checked I checked this passage against the original');
  const c = iniciar({idioma: 'en', ocr: {...FX.ocr_listar_conferida, conferencias: [{...FX.ocr_listar_conferida.conferencias[0], origem_autoria: 'humana_declarada_na_interface'}]}});
  assert.equal(texto(await botao(c)), '✓ Checked against the original by Ana Lima on 29/11 (declared author)');
});
