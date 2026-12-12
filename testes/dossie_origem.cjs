'use strict';
// Dossiê de verificação, de onde veio cada documento (interface/dossie_origem.js; componentes.md#dossie, R-DOS-1): o campo «Origem» do documento, a sugestão do registro de downloads,
// os quatro tipos, a correção e a fonte protegida. Respostas reais do servidor (testes/fixtures/dossie/).
const test = require('node:test');
const assert = require('node:assert/strict');
const {ler, montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const FX = Object.fromEntries(['origem_listar_vazia', 'origem_listar_sugestao', 'origem_listar_registradas', 'origem_listar_protegida', 'origem_download', 'origem_resposta_lai', 'origem_remetente',
  'origem_corrigida', 'erro_origem_ja_registrada'].map(n => [n, ler(n)]));
const HEX32 = /^[0-9a-f]{32}$/;
const D1 = FX.origem_listar_vazia.documentos[0], D2 = FX.origem_listar_vazia.documentos[1], D3 = FX.origem_listar_vazia.documentos[2];

function iniciar({lista = FX.origem_listar_vazia, extras = {}, ...resto} = {}) { return montar({respostas: {'origem-listar': lista, ...extras}, ...resto}); }
async function campo(m, documento, opcoes = {}) {
  const el = await m.janela.Dossie.campoOrigem({caso: 'alfa', documento, ...opcoes});
  if (el) m.janela.document.body.append(el);
  return el;
}
const campoPor = (d, rotulo) => [...d.querySelectorAll('.dossie-campo')].find(c => c.querySelector('.dossie-rotulo') && texto(c.querySelector('.dossie-rotulo')) === rotulo);
const digitar = (m, c, valor) => { const x = c.querySelector('input,textarea,select'); x.value = valor; x.dispatchEvent(new m.janela.Event(x.tagName === 'SELECT' ? 'change' : 'input')); };
const visivel = c => !c.hidden;

test('sem origem registrada: «Origem não registrada», nunca inventada; sem sugestão só «Registrar a origem»', async () => {
  const m = iniciar(); const e = await campo(m, {id: D1.documento_id});
  assert.deepEqual(m.de('origem-listar')[0].dados, {caso: 'alfa'});
  assert.equal(texto(e), 'Origem não registrada Registrar a origem');
  assert.ok((await campo(m, {id: 'D999'})) === null, 'documento que a lista não traz');
  assert.equal(m.de('origem-listar').length, 1, 'uma chamada para a apuração toda');
});

test('a sugestão do registro de downloads não é registro: a pessoa confirma, e a tela manda a data em Brasília', async () => {
  const eventos = []; let confirmou = false;
  const m = iniciar({lista: FX.origem_listar_sugestao, extras: {'origem-listar': () => (confirmou ? FX.origem_listar_registradas : FX.origem_listar_sugestao), 'origem-registrar': () => { confirmou = true; return FX.origem_download; }}});
  m.janela.addEventListener('dossie-origem-mudou', e => eventos.push(JSON.parse(JSON.stringify(e.detail))));
  const e = await campo(m, {id: D1.documento_id});
  assert.match(texto(e), /^Origem não registrada Sugestão do registro de downloads: baixado de https:\/\/tce\.example\/doc\/9 em 25\/11\/2026, 00h45 \(horário de Brasília\)\. Confirme para registrar; a sugestão sozinha não é registro\. Confirmar o download Registrar a origem$/);
  por(e, 'Confirmar o download').click(); await m.esperar(10);
  const c = m.de('origem-registrar')[0].dados;
  assert.deepEqual({...c, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, documento_id: 'D001', documento_sha256: D1.sha256, tipo: 'download', url: 'https://tce.example/doc/9',
    baixado_em: {data: '2026-11-25', hora: '00:45', fuso: 'America/Sao_Paulo'}});
  assert.match(c.requisicao_id, HEX32);
  assert.match(texto(e), /^Origem: Download \(URL\) · https:\/\/tce\.example\/doc\/9 · baixado em 25\/11\/2026, 00h45 \(horário de Brasília\)/);
  assert.deepEqual(eventos, [{caso: 'alfa', documentoId: 'D001', tipo: 'download'}], 'a Mesa pode recarregar o documento');
});

test('as origens registradas aparecem com os dados de cada tipo', async () => {
  const m = iniciar({lista: FX.origem_listar_registradas});
  assert.match(texto(await campo(m, {id: 'D002'})), /^Origem: Resposta de LAI \(protocolo\) · protocolo 00000\.000123\/2026-01 · respondida em 10\/11\/2026 Corrigir a origem$/);
  assert.match(texto(await campo(m, {id: 'D003'})), /^Origem: Remetente institucional · Secretaria de Obras · recebido em 11\/11\/2026 Corrigir a origem$/);
  assert.equal((await campo(m, {id: 'D001'})).querySelector('.dossie-origem-dado').getAttribute('translate'), 'no', 'o dado não se traduz');
});

test('o formulário de cada tipo: campos, conferência antes de enviar e o que vai ao servidor', async () => {
  const m = iniciar({extras: {'origem-registrar': FX.origem_download}}); const e = await campo(m, {id: 'D001'});
  por(e, 'Registrar a origem').click(); await m.esperar(4);
  assert.equal(campoPor(e, 'Tipo de origem').querySelector('select').options.length, 4);
  assert.deepEqual(['Endereço de onde foi baixado', 'Data do download', 'Hora do download', 'Fuso', 'Observação (opcional)'].map(r => visivel(campoPor(e, r))), [true, true, true, true, true]);
  assert.equal(visivel(campoPor(e, 'Protocolo do pedido')), false);
  por(e, 'Salvar a origem').click(); await m.esperar(4);
  assert.equal(m.de('origem-registrar').length, 0); assert.equal(texto(campoPor(e, 'Endereço de onde foi baixado').querySelector('.dossie-erro-campo')), '✕ Preencha este campo.');
  digitar(m, campoPor(e, 'Endereço de onde foi baixado'), 'tce.example'); digitar(m, campoPor(e, 'Data do download'), '2026-11-25'); digitar(m, campoPor(e, 'Hora do download'), '00:45');
  por(e, 'Salvar a origem').click(); await m.esperar(4);
  assert.match(texto(campoPor(e, 'Endereço de onde foi baixado').querySelector('.dossie-erro-campo')), /Use um endereço que comece com http:\/\/ ou https:\/\//);
  digitar(m, campoPor(e, 'Endereço de onde foi baixado'), 'https://tce.example/doc/9'); digitar(m, campoPor(e, 'Observação (opcional)'), 'Baixado da página do TCE.');
  por(e, 'Salvar a origem').click(); await m.esperar(10);
  const c = m.de('origem-registrar')[0].dados;
  assert.equal(c.tipo, 'download'); assert.equal(c.url, 'https://tce.example/doc/9'); assert.deepEqual(c.baixado_em, {data: '2026-11-25', hora: '00:45', fuso: 'America/Sao_Paulo'});
  assert.equal(c.observacao, 'Baixado da página do TCE.'); assert.equal(c.documento_id, 'D001'); assert.equal(c.documento_sha256, D1.sha256); assert.equal(c.id, undefined);

  const l = iniciar({extras: {'origem-registrar': FX.origem_resposta_lai}}); const el = await campo(l, {id: 'D002'});
  por(el, 'Registrar a origem').click(); await l.esperar(4); digitar(l, campoPor(el, 'Tipo de origem'), 'resposta_lai');
  assert.equal(visivel(campoPor(el, 'Protocolo do pedido')), true); assert.equal(visivel(campoPor(el, 'Endereço de onde foi baixado')), false);
  digitar(l, campoPor(el, 'Protocolo do pedido'), '00000.000123/2026-01'); digitar(l, campoPor(el, 'Data da resposta'), '2026-11-10');
  por(el, 'Salvar a origem').click(); await l.esperar(10);
  assert.deepEqual({...l.de('origem-registrar')[0].dados, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, documento_id: 'D002', documento_sha256: D2.sha256, tipo: 'resposta_lai', protocolo: '00000.000123/2026-01', respondido_em: '2026-11-10'});
});

test('corrigir a origem: o formulário vem preenchido e a correção manda o hash do registro, sem trocar de documento', async () => {
  const m = iniciar({lista: FX.origem_listar_registradas, extras: {'origem-registrar': FX.origem_corrigida}}); const e = await campo(m, {id: 'D003'});
  por(e, 'Corrigir a origem').click(); await m.esperar(4);
  assert.equal(campoPor(e, 'Tipo de origem').querySelector('select').value, 'remetente_institucional');
  assert.equal(campoPor(e, 'Quem enviou').querySelector('input').value, 'Secretaria de Obras');
  digitar(m, campoPor(e, 'Quem enviou'), 'Gabinete do Secretário'); por(e, 'Salvar a origem').click(); await m.esperar(10);
  const c = m.de('origem-registrar')[0].dados;
  assert.deepEqual({...c, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, id: FX.origem_remetente.id, anterior_sha256: FX.origem_remetente.sha256, tipo: 'remetente_institucional', remetente: 'Gabinete do Secretário', recebido_em: '2026-11-11'});
});

test('fonte protegida: sem campos, com o aviso e a confirmação obrigatória; depois o documento fica sem nome e sem «Corrigir»', async () => {
  let marcada = false; const eventos = [];
  const protegida = FX.origem_listar_protegida.documentos[0].origem;
  const m = iniciar({extras: {'origem-listar': () => (marcada ? FX.origem_listar_protegida : FX.origem_listar_vazia), 'origem-registrar': () => { marcada = true; return protegida; }}});
  m.janela.addEventListener('dossie-origem-mudou', e => eventos.push(JSON.parse(JSON.stringify(e.detail))));
  const e = await campo(m, {id: 'D001'});
  por(e, 'Registrar a origem').click(); await m.esperar(4); digitar(m, campoPor(e, 'Tipo de origem'), 'fonte_protegida');
  assert.deepEqual(['Endereço de onde foi baixado', 'Protocolo do pedido', 'Quem enviou', 'Observação (opcional)'].map(r => visivel(campoPor(e, r))), [false, false, false, false]);
  assert.match(texto(e.querySelector('.dossie-avisos')), /Fonte protegida: o Vlado não guarda nenhum dado da fonte \(nem endereço, nem remetente, nem observação\)\. O nome deste arquivo some para todos, em toda a Mesa, e o original nunca entra em dossiê nenhum\./);
  por(e, 'Salvar a origem').click(); await m.esperar(4);
  assert.match(texto(e.querySelector('.dossie-form > .dossie-erro-campo')), /^✕ Confirme para marcar a fonte como protegida\.$/); assert.equal(m.de('origem-registrar').length, 0);
  e.querySelector('input[type="checkbox"]').checked = true; por(e, 'Salvar a origem').click(); await m.esperar(10);
  const c = m.de('origem-registrar')[0].dados; assert.equal(c.tipo, 'fonte_protegida'); assert.deepEqual(Object.keys(c).sort(), ['caso', 'documento_id', 'documento_sha256', 'requisicao_id', 'tipo']);
  assert.deepEqual(eventos, [{caso: 'alfa', documentoId: 'D001', tipo: 'fonte_protegida'}]);
  assert.match(texto(e), /^Origem: Fonte protegida A proteção de fonte não se retira nesta versão\. Documento marcado como fonte protegida\. O nome do arquivo some em toda a Mesa\.$/);
  assert.equal(por(e, 'Corrigir a origem'), undefined);
  assert.ok(!texto(e).includes(D1.nome_recebido), 'o nome do arquivo não aparece');
});

test('quem só lê vê a origem, sem botões; sem a capacidade de ler, nada; a recusa do servidor aparece e a próxima tentativa é outra', async () => {
  const leitor = iniciar({lista: FX.origem_listar_registradas, pode: op => op !== 'origem-registrar'});
  assert.equal(texto(await campo(leitor, {id: 'D002'})).includes('Corrigir'), false);
  assert.equal(texto(await campo(iniciar({pode: op => op !== 'origem-registrar'}), {id: 'D001'})), 'Origem não registrada');
  assert.ok((await campo(iniciar({pode: op => op !== 'origem-listar'}), {id: 'D001'})) === null);
  let vez = 0; const m = iniciar({extras: {'origem-registrar': () => { vez++; throw Erro(FX.erro_origem_ja_registrada.erro, 'origem_ja_registrada'); }}});
  const e = await campo(m, {id: 'D001'}); por(e, 'Registrar a origem').click(); await m.esperar(4); digitar(m, campoPor(e, 'Tipo de origem'), 'remetente_institucional'); digitar(m, campoPor(e, 'Quem enviou'), 'X');
  por(e, 'Salvar a origem').click(); await m.esperar(10);
  assert.match(texto(e.querySelector('.dossie-estado')), /^✕ Este documento já tem a origem registrada/);
  por(e, 'Salvar a origem').click(); await m.esperar(10);
  const [a, b] = m.de('origem-registrar').map(c => c.dados.requisicao_id); assert.notEqual(a, b);
});

test('em inglês: rótulos, tipos e a frase da origem não registrada', async () => {
  const m = iniciar({idioma: 'en', lista: FX.origem_listar_sugestao}); const e = await campo(m, {id: 'D001'});
  assert.match(texto(e), /^Source not recorded Suggestion from the download log: downloaded from https:\/\/tce\.example\/doc\/9 on 25\/11\/2026, 00:45 \(Brasília time\)\. Confirm to record it; the suggestion alone is not a record\. Confirm the download Record the source$/);
  por(e, 'Record the source').click(); await m.esperar(4);
  const tipos = [...campoPor(e, 'Source type').querySelectorAll('option')].map(o => texto(o)); assert.deepEqual(tipos, ['Download (URL)', 'FOI response (reference)', 'Institutional sender', 'Protected source']);
  const r = iniciar({idioma: 'en', lista: FX.origem_listar_registradas}); assert.match(texto(await campo(r, {id: 'D002'})), /^Source: FOI response \(reference\) · reference 00000\.000123\/2026-01 · answered on 10\/11\/2026 Correct the source$/);
});

// QA da Sonda (1692831f): no modo local o servidor grava o autor declarado e recusa sem ele; a tela pede o nome antes de enviar.
test('modo local: «Seu nome» é obrigatório para salvar a origem; sem ele nada vai ao servidor', async () => {
  const m = iniciar({modo: 'local', extras: {'origem-registrar': FX.origem_download}}); const e = await campo(m, {id: 'D001'});
  por(e, 'Registrar a origem').click(); await m.esperar(4);
  digitar(m, campoPor(e, 'Endereço de onde foi baixado'), 'https://tce.example/doc/9'); digitar(m, campoPor(e, 'Data do download'), '2026-11-25'); digitar(m, campoPor(e, 'Hora do download'), '10:00');
  por(e, 'Salvar a origem').click(); await m.esperar(6);
  assert.equal(m.de('origem-registrar').length, 0); assert.equal(texto(campoPor(e, 'Seu nome').querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.');
  digitar(m, campoPor(e, 'Seu nome'), 'Ana Lima'); por(e, 'Salvar a origem').click(); await m.esperar(10);
  assert.equal(m.de('origem-registrar')[0].dados.autor, 'Ana Lima');
});

// B1 da Coruja em 5e3c03a0: «Confirmar o download» grava num clique, sem formulário; no modo local saía sem autor e o servidor recusava, sem saída na tela.
test('modo local: «Confirmar o download» leva o nome guardado; sem nome guardado, pede «Seu nome» ali e só então grava', async () => {
  for (const guardado of ['Ana Lima', null]) {
    const m = iniciar({modo: 'local', lista: FX.origem_listar_sugestao, extras: {'origem-registrar': FX.origem_download}});
    if (guardado) m.janela.localStorage.setItem('vlado-autor', guardado);
    const e = await campo(m, {id: D1.documento_id});
    por(e, 'Confirmar o download').click(); await m.esperar(10);
    if (guardado) { assert.equal(m.de('origem-registrar')[0].dados.autor, 'Ana Lima'); assert.equal(campoPor(e, 'Seu nome'), undefined, 'com o nome guardado, nada a pedir'); continue; }
    assert.equal(m.de('origem-registrar').length, 0, 'sem nome, nenhum pedido');
    const nome = campoPor(e, 'Seu nome'); assert.ok(nome, 'o campo aparece no lugar'); assert.equal(nome.hidden, false);
    assert.equal(texto(nome.querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.');
    digitar(m, nome, 'Rui Prado'); por(e, 'Confirmar o download').click(); await m.esperar(10);
    assert.equal(m.de('origem-registrar')[0].dados.autor, 'Rui Prado'); assert.equal(m.janela.localStorage.getItem('vlado-autor'), 'Rui Prado', 'fica guardado');
    assert.deepEqual(m.erros, []);
  }
});
