'use strict';
// Reabrir um pedido cancelado cuja origem já deu outro pedido vivo (diligencias.js; servidor: pedido_da_origem_existe, 400, parametros.pedido): a tela diz que nada foi
// alterado, nomeia o outro pedido e oferece "Ver pedido" dele; os outros erros seguem como antes. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const CANCELADO = 'G' + '1'.repeat(32), OUTRO = 'G' + '3'.repeat(32);
const item = (id, estado, acao) => ({id, caso: 'alfa', sha256: id[1].repeat(64), diligencia: {acao, responsavel: 'Ana Lima', prazo: null, estado, respostas: [],
  origem: {redacao: 'Parecer jurídico da dispensa.', identidade: {tipo: 'livre'}}}, historico: []});
const ITENS = [item(CANCELADO, 'cancelada', 'Pedido cancelado'), item(OUTRO, 'em_andamento', 'Pedido vivo')];

function montar(falha) {
  let listagens = 0;
  const m = criarMesa({modo: 'conta', catalogo: [{id: 'alfa', titulo: 'Alfa', rodadas: []}], api: (operacao, dados) => {
    if (operacao === 'codex-listar') return {conversas: []};
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'};
    if (operacao === 'diligencias-listar') { listagens++; return {resultados: ITENS, total: ITENS.length}; }
    if (operacao === 'diligencias-atualizar') throw Object.assign(new Error(falha.erro), {result: falha});
    return {};
  }});
  m.avaliar('window.contextoCaso = () => "alfa";');
  return {...m, listagens: () => listagens};
}
const espera = m => m.esperar(14);
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
async function reabrir(m) {
  m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
  const cartao = m.janela.document.querySelector(`[data-diligencia="${CANCELADO}"]`);
  assert.ok(cartao, 'o pedido cancelado está no quadro');
  [...cartao.querySelectorAll('button')].find(b => texto(b) === 'Assumir / atualizar').click(); await espera(m);
  m.$('diligencias-estado').value = 'a_solicitar'; m.$('diligencias-observacao').value = 'Reaberto.';
  m.$('diligencias-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await espera(m);
}

test('a recusa pedido_da_origem_existe diz que nada foi alterado, nomeia o outro pedido e oferece Ver pedido, que leva ao outro', async () => {
  const m = montar({codigo: 'pedido_da_origem_existe', erro: `Já existe outro pedido para esta origem (${OUTRO}); abra-o em vez de reabrir este. Nada foi alterado.`, parametros: {pedido: OUTRO}});
  await reabrir(m);
  const erro = m.$('diligencias-form-erro');
  assert.equal(erro.hidden, false);
  assert.equal(texto(erro), `Já existe outro pedido para esta origem (${OUTRO}); abra-o em vez de reabrir este. Nada foi alterado. Ver pedido`);
  const ver = [...erro.querySelectorAll('button')].find(b => texto(b) === 'Ver pedido');
  assert.ok(ver, 'Ver pedido do outro');
  const antes = m.listagens();
  ver.click(); await espera(m);
  assert.ok(m.listagens() > antes, 'o quadro é relido, sem filtro');
  assert.equal(m.janela.document.activeElement?.dataset?.diligencia, OUTRO, 'o foco vai ao outro pedido');
  assert.deepEqual(m.erros, []);
});

test('outro erro do servidor não ganha Ver pedido', async () => {
  const m = montar({codigo: 'conflito', erro: 'A diligência mudou.'});
  await reabrir(m);
  assert.equal(texto(m.$('diligencias-form-erro')), 'A diligência mudou.');
  assert.equal(m.$('diligencias-form-erro').querySelectorAll('button').length, 0);
});

test('em inglês a recusa vem pelo código, com o pedido no texto', async () => {
  const m = criarMesa({idioma: 'en'});
  const texto = m.janela.I18N.erro({codigo: 'pedido_da_origem_existe', erro: 'x', parametros: {pedido: OUTRO}});
  assert.equal(texto, `Another request already exists for this origin (${OUTRO}); open it instead of reopening this one. Nothing was changed.`);
});
