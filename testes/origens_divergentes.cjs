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

test('servidor sem a regra da união: um registro divergente de um documento: o aviso do documento, em português e em inglês, sem o texto do erro do ambiente', async () => {
  const extra = {origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: 'D002'}], origens_divergentes_sem_documento: false};
  const mesa = abrir(extra); await mesa.esperar(14);
  const alvo = mesa.$('documentos-origens'); assert.equal(alvo.hidden, false);
  assert.equal(texto(alvo.querySelector('.docs-origens-aviso')), 'Há um problema nos registros de origem; o documento fica protegido até alguém conferir.');
  assert.ok(alvo.querySelector('svg'), 'sinal junto da palavra'); assert.equal(alvo.querySelector('.docs-origens-aviso').getAttribute('role'), 'status');
  assert.doesNotMatch(texto(alvo), /Palha|segredos|jsonl/);
  const en = abrir(extra, 'en'); await en.esperar(14);
  assert.equal(texto(en.$('documentos-origens').querySelector('.docs-origens-aviso')), 'There is a problem in the source records; the document stays protected until someone checks it.');
  assert.deepEqual([mesa.erros, en.erros], [[], []]);
});

test('regra da união (Prumo c09ee7a): qualquer divergência protege TODOS os documentos; o aviso diz que todos ficam protegidos, no singular e no plural, em português e em inglês; sem divergência, nada aparece', async () => {
  const uniao = (n, ...ids) => ({origens_divergentes: ids.slice(0, n).map((id, i) => ({id, erro: ERRO, documento_id: i ? 'D001' : null})), origens_divergentes_sem_documento: true});
  const um = abrir(uniao(1, 'O1')); await um.esperar(14);
  assert.equal(texto(um.$('documentos-origens').querySelector('.docs-origens-aviso')), 'Há um problema nos registros de origem; todos os documentos desta apuração ficam protegidos até alguém conferir.');
  const varios = abrir(uniao(2, 'O1', 'O2')); await varios.esperar(14);
  assert.equal(texto(varios.$('documentos-origens')), 'Há 2 problemas nos registros de origem; todos os documentos desta apuração ficam protegidos até alguém conferir.');
  const en = abrir(uniao(2, 'O1', 'O2'), 'en'); await en.esperar(14);
  assert.equal(texto(en.$('documentos-origens')), 'There are 2 problems in the source records; all documents in this investigation stay protected until someone checks them.');
  const en1 = abrir(uniao(1, 'O1'), 'en'); await en1.esperar(14);
  assert.equal(texto(en1.$('documentos-origens')), 'There is a problem with the source records; all documents in this investigation stay protected until someone checks.');
  for (const extra of [{}, {origens_divergentes: [], origens_divergentes_sem_documento: false}]) { const m = abrir(extra); await m.esperar(14); assert.equal(m.$('documentos-origens').hidden, true); assert.equal(m.$('documentos-origens').children.length, 0); }
  assert.doesNotMatch(texto(um.$('documentos-origens')), /Palha|segredos|jsonl/);
});

test('na lista, o documento com origem_divergente (ou todos, se o registro é sem documento) leva a marca "Protegido até alguém conferir"', async () => {
  const mesa = abrir({origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: 'D002'}], origens_divergentes_sem_documento: false}); await mesa.esperar(14);
  const monta = (m, extra) => { const alvo = m.doc.createElement('div'); m.doc.body.append(alvo); m.janela.Documentos.lista(alvo, inventario(extra)); return [...alvo.querySelectorAll('tbody tr')]; };
  const linhas = monta(mesa, {origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: 'D002'}], origens_divergentes_sem_documento: false});
  assert.equal(linhas.length, 2); assert.equal(linhas[0].querySelector('.docs-protegido'), null); assert.match(texto(linhas[1].querySelector('.docs-protegido')), /Protegido até alguém conferir o registro de origem/);
  const todos = monta(mesa, {origens_divergentes: [{id: 'O1', erro: ERRO, documento_id: null}], origens_divergentes_sem_documento: true});
  assert.deepEqual(todos.map(l => !!l.querySelector('.docs-protegido')), [true, true]);
});

test('N1 da Coruja: o role=status do aviso só entra quando o estado muda, não a cada atualização do inventário nem a cada troca de idioma', async () => {
  const uniao = n => ({origens_divergentes: Array.from({length: n}, (_, i) => ({id: 'O' + i, erro: ERRO, documento_id: null})), origens_divergentes_sem_documento: true});
  const mesa = abrir(uniao(1)); await mesa.esperar(14);
  const aviso = () => mesa.$('documentos-origens').querySelector('.docs-origens-aviso'), O = mesa.janela.Documentos.origens;
  assert.equal(aviso().getAttribute('role'), 'status', 'a primeira vez anuncia');
  O.definir(inventario(uniao(1))); assert.equal(aviso().getAttribute('role'), null, 'o mesmo estado, de novo: não repete'); O.redesenhar(); assert.equal(aviso().getAttribute('role'), null, 'nem ao redesenhar');
  O.definir(inventario(uniao(2))); assert.equal(aviso().getAttribute('role'), 'status', 'o estado mudou: anuncia');
  O.definir(null); assert.equal(mesa.$('documentos-origens').hidden, true); O.definir(inventario(uniao(2))); assert.equal(aviso().getAttribute('role'), 'status', 'voltou depois de sumir (outra apuração): anuncia');
});

test('protecao_nao_se_retira (Prumo 82914b3): a recusa de tirar a proteção de uma fonte se traduz pelo código; em português fica o texto do servidor', async () => {
  const PT = 'A proteção de fonte não se retira nesta versão.', corpo = {estado: 'erro', codigo: 'protecao_nao_se_retira', erro: PT};
  const en = abrir({}, 'en'); await en.esperar(14); assert.equal(en.janela.I18N.erro(corpo), 'Source protection cannot be removed in this version.');
  const pt = abrir({}); await pt.esperar(14); assert.equal(pt.janela.I18N.erro(corpo), PT);
});

test('N1 da Coruja: com a pasta das origens virada arquivo a lista vem vazia mas todos os documentos vêm marcados: o aviso aparece também assim (e não com só alguns marcados)', async () => {
  const todos = abrir({origens_divergentes: [], origens_divergentes_sem_documento: true, documentos: DOCS.map(d => ({...d, origem_divergente: true}))}); await todos.esperar(14);
  const alvo = todos.$('documentos-origens'); assert.equal(alvo.hidden, false);
  assert.equal(texto(alvo.querySelector('.docs-origens-aviso')), 'Há um problema nos registros de origem; todos os documentos desta apuração ficam protegidos até alguém conferir.');
  assert.equal(alvo.querySelector('.docs-origens-aviso').getAttribute('role'), 'status');
  const en = abrir({origens_divergentes: [], documentos: DOCS.map(d => ({...d, origem_divergente: true}))}, 'en'); await en.esperar(14);
  assert.equal(texto(en.$('documentos-origens')), 'There is a problem with the source records; all documents in this investigation stay protected until someone checks.');
  const alguns = abrir({origens_divergentes: []}); await alguns.esperar(14); assert.equal(alguns.$('documentos-origens').hidden, true, 'só um documento marcado, sem lista: sem aviso geral');
  const nenhum = abrir({origens_divergentes: [], documentos: []}); await nenhum.esperar(14); assert.equal(nenhum.$('documentos-origens').hidden, true, 'sem documentos não há "todos"');
});
