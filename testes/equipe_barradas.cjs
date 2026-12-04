'use strict';
// O painel do dono "Perguntas barradas" na aba Equipe (item 13, T5; componentes.md#travas-conversa), com a resposta de travas-contagem na forma do contrato. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {abrir, esperar, texto, dados, recusa, sessaoDe, equipeListar, pessoa, ID, CAPACIDADES_DONO} = require('./contas_apoio.cjs');

const ANA = () => pessoa(ID.ana, 'Ana Lima', 'dono');
const RUI = () => pessoa(ID.rui, 'Rui Castro', 'reporter', {casos: ['alfa']});
const linha = (conta, extra = {}) => ({conta, fora_do_escopo: 0, manipulacao: 0, uso_da_mesa: 0, retidas_ou_recusadas: 0, enviadas_mesmo_assim: 0, limite: 0, ...extra});
const contagem = (pessoas, mes = '2026-12') => {
  const total = linha(null); delete total.conta;
  for (const p of pessoas) for (const k of Object.keys(total)) total[k] += p[k];
  return {mes, pessoas, total};
};
const COM_DUAS = () => contagem([linha(ID.rui, {fora_do_escopo: 3, enviadas_mesmo_assim: 1}), linha(ID.ana, {manipulacao: 1})]);

async function abrirEquipe({respostas = {atual: COM_DUAS(), anterior: contagem([], '2026-11')}, capacidades = [...CAPACIDADES_DONO, 'travas-contagem'], desktop = true, idioma = 'pt'} = {}) {
  const pedidos = [];
  const f = abrir({desktop, idioma, sessao: {...sessaoDe('dono'), capacidades}, api: (op, d) => {
    if (op === 'equipe-listar') return equipeListar([ANA(), RUI()]);
    if (op === 'travas-contagem') { pedidos.push(dados(d)); return respostas[d.mes]; }
    return undefined;
  }});
  await esperar(f.mesa); f.mesa.$('conta-aba-equipe').click(); await esperar(f.mesa); await esperar(f.mesa);
  const cartao = () => f.mesa.doc.querySelector('.equipe-barradas');
  const mes = async rotulo => { [...cartao().querySelectorAll('button')].find(b => texto(b) === rotulo).click(); await esperar(f.mesa); await esperar(f.mesa); };
  return {...f, cartao, mes, pedidos};
}

test('sem a capacidade travas-contagem o cartão não aparece e nada é pedido', async () => {
  const t = await abrirEquipe({capacidades: CAPACIDADES_DONO});
  assert.ok(t.cartao().hidden);
  assert.equal(t.pedidos.length, 0);
});

test('a tabela: na ordem da lista de pessoas, só quem tem contagem, zero apagado, linha de total; sem a coluna do limite quando não houve', async () => {
  const t = await abrirEquipe();
  assert.deepEqual(t.pedidos, [{mes: 'atual'}]);
  assert.equal(texto(t.cartao().querySelector('h2')), 'Perguntas barradas neste mês');
  assert.match(texto(t.cartao()), /O texto das perguntas fica na apuração/);
  assert.deepEqual([...t.cartao().querySelectorAll('thead th')].map(texto), ['Pessoa', 'Fora do escopo', 'Instrução à Mesa', 'Uso da Mesa', 'Retidas ou recusadas', 'Enviadas mesmo assim']);
  const linhas = [...t.cartao().querySelectorAll('tbody tr')].map(tr => [...tr.childNodes].map(texto));
  assert.deepEqual(linhas, [['Ana Lima', '0', '1', '0', '0', '0'], ['Rui Castro', '3', '0', '0', '0', '1']]);
  assert.ok(t.cartao().querySelector('tbody td').classList.contains('equipe-zero'));
  assert.deepEqual([...t.cartao().querySelector('tfoot tr').childNodes].map(texto), ['Total', '3', '1', '0', '0', '1']);
  assert.equal(t.cartao().querySelector('tbody th span').getAttribute('translate'), 'no');
  assert.equal(t.cartao().querySelectorAll('a').length, 0, 'sem link para análise nenhuma');
});

test('o limite da porta ganha coluna quando houve; quem saiu da redação continua contado, ao fim', async () => {
  const t = await abrirEquipe({respostas: {atual: contagem([linha('f'.repeat(16), {limite: 2}), linha(ID.rui, {uso_da_mesa: 1})])}});
  assert.equal(texto([...t.cartao().querySelectorAll('thead th')].at(-1)), 'Acima do limite');
  const linhas = [...t.cartao().querySelectorAll('tbody tr')].map(tr => texto(tr.childNodes[0]));
  assert.deepEqual(linhas, ['Rui Castro', 'Conta fora da lista de pessoas']);
});

test('"Mês passado" pede o mês anterior, muda o título e mostra o vazio; "Este mês" volta', async () => {
  const t = await abrirEquipe();
  await t.mes('Mês passado');
  assert.deepEqual(t.pedidos.at(-1), {mes: 'anterior'});
  assert.equal(texto(t.cartao().querySelector('h2')), 'Perguntas barradas no mês passado');
  assert.match(texto(t.cartao()), /Nenhuma pergunta barrada no mês passado\./);
  assert.equal(t.cartao().querySelector('table'), null);
  assert.equal(t.cartao().querySelector('[data-mes=anterior]').getAttribute('aria-pressed'), 'true');
  await t.mes('Este mês');
  assert.equal(t.cartao().querySelectorAll('tbody tr').length, 2);
});

test('abaixo de 1024 px: um cartão por pessoa, só com as contagens diferentes de zero', async () => {
  const t = await abrirEquipe({desktop: false});
  assert.equal(t.cartao().querySelector('table'), null);
  assert.deepEqual([...t.cartao().querySelectorAll('li')].map(li => [...li.childNodes].map(texto)),
    [['Ana Lima', 'Instrução à Mesa: 1'], ['Rui Castro', 'Fora do escopo: 3', 'Enviadas mesmo assim: 1']]);
});

test('a leitura recusada fica no cartão, e o resto da Equipe segue', async () => {
  const t = await abrirEquipe({respostas: {atual: recusa('erro', 'Campos inválidos na contagem das travas.')}});
  assert.match(texto(t.cartao()), /Campos inválidos/);
  assert.equal(t.mesa.doc.querySelectorAll('.equipe-tabela tbody tr').length, 2);
});

test('em inglês, o cartão sai no dicionário', async () => {
  const t = await abrirEquipe({idioma: 'en'});
  assert.match(texto(t.cartao()), /Questions stopped this month/);
  assert.match(texto(t.cartao()), /Out of scope/);
  assert.doesNotMatch(texto(t.cartao()), /[ãçõ]/);
});
