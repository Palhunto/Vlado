'use strict';
// A proteção falha fechada (interface/documentos.js; CONTRATO_DOSSIE; Prumo 74c82c2): um registro de origem divergente ou ilegível não tira a proteção; o inventário traz origens_divergentes[]
// ({id, erro, documento_id|null}), origens_divergentes_sem_documento e, em cada documento, origem_divergente. A tela avisa e marca o documento; o texto do erro (do ambiente) não aparece.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const CONFIRMADO = {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'};
const ERRO = 'Histórico da origem não fecha em C:\Users\Palha\segredos\origens.jsonl';
const DOCS = [{id: 'D001', nome_recebido: 'a.txt', arquivo: 'a'}, {id: 'D002', nome_recebido: 'b.txt', arquivo: 'b', origem_divergente: true}];
const inventario = extra => ({caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 2, documentos: structuredClone(DOCS), aviso_sigilo: CONFIRMADO, ...extra});
function abrir(extra, idioma = 'pt') {
  return criarMesa({papel: 'admin', desktop: true, idioma, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: operacao => ({inventario: inventario(extra), 'codex-listar': {conversas: []}}[operacao] || {})});
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();

test('um registro de origem divergente: o aviso, em português e em inglês, sem o texto do erro do ambiente; o documento marcado', async () => {
  const extra = {origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: 'D002'}], origens_divergentes_sem_documento: false};
  const mesa = abrir(extra); await mesa.esperar(14);
  const alvo = mesa.$('documentos-origens'); assert.equal(alvo.hidden, false);
  assert.equal(texto(alvo.querySelector('.docs-origens-aviso')), 'Há um registro de origem com problema; o documento fica protegido até alguém conferir.');
  assert.ok(alvo.querySelector('svg'), 'sinal junto da palavra'); assert.equal(alvo.querySelector('.docs-origens-aviso').getAttribute('role'), 'status'); assert.equal(alvo.querySelector('.docs-origens-todos'), null);
  assert.doesNotMatch(texto(alvo), /Palha|segredos|jsonl/);
  const en = abrir(extra, 'en'); await en.esperar(14);
  assert.equal(texto(en.$('documentos-origens').querySelector('.docs-origens-aviso')), 'There is a source record with a problem; the document stays protected until someone checks it.');
  assert.deepEqual([mesa.erros, en.erros], [[], []]);
});

test('vários registros e registro sem documento: o plural e a frase de que todos os documentos ficam protegidos; sem divergência, nada aparece', async () => {
  const varios = abrir({origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: null}, {id: 'O2', erro: ERRO, documento_id: 'D001'}], origens_divergentes_sem_documento: true}); await varios.esperar(14);
  const t = texto(varios.$('documentos-origens')); assert.match(t, /Há 2 registros de origem com problema; os documentos ficam protegidos até alguém conferir\./);
  assert.match(t, /Não se sabe de qual documento era o registro: todos os documentos desta apuração ficam protegidos\./);
  for (const extra of [{}, {origens_divergentes: [], origens_divergentes_sem_documento: false}]) { const m = abrir(extra); await m.esperar(14); assert.equal(m.$('documentos-origens').hidden, true); assert.equal(m.$('documentos-origens').children.length, 0); }
  const enx = abrir({origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: null}], origens_divergentes_sem_documento: true}, 'en'); await enx.esperar(14);
  assert.match(texto(enx.$('documentos-origens')), /It is not known which document the record belonged to: all documents in this investigation stay protected\./);
});

test('na lista, o documento com origem_divergente (ou todos, se o registro é sem documento) leva a marca "Protegido até alguém conferir"', async () => {
  const mesa = abrir({origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: 'D002'}], origens_divergentes_sem_documento: false}); await mesa.esperar(14);
  const monta = (m, extra) => { const alvo = m.doc.createElement('div'); m.doc.body.append(alvo); m.janela.Documentos.lista(alvo, inventario(extra)); return [...alvo.querySelectorAll('tbody tr')]; };
  const linhas = monta(mesa, {origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: 'D002'}], origens_divergentes_sem_documento: false});
  assert.equal(linhas.length, 2); assert.equal(linhas[0].querySelector('.docs-protegido'), null); assert.match(texto(linhas[1].querySelector('.docs-protegido')), /Protegido até alguém conferir o registro de origem/);
  const todos = monta(mesa, {origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: null}], origens_divergentes_sem_documento: true});
  assert.deepEqual(todos.map(l => !!l.querySelector('.docs-protegido')), [true, true]);
});
