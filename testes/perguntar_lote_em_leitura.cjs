'use strict';
// A pergunta recusada porque há documentos da apuração em leitura (R1 da Coruja em 5a57cb50). O servidor recusa antes do classificador de escopo, com código próprio
// (documentos_em_processamento; apuracao_em_cadastro quando o lote em leitura é o que cria a apuração): a pergunta digitada continua no campo, a frase diz o que fazer,
// em inglês pelo código, e nenhuma conversa abre. Dados sintéticos; DOM sintético (dom_minimo), sem servidor.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const PERGUNTA = 'Quais documentos sintéticos citam o valor do aditivo?';
const EM_PROCESSAMENTO = 'Há documentos desta apuração em processamento. Envie a pergunta quando o cadastro terminar.';
const EM_CADASTRO = 'Esta apuração ainda está sendo criada: os arquivos do primeiro envio estão sendo lidos. Tente de novo quando a leitura terminar.';
const falha = (codigo, erro) => Object.assign(new Error(erro), {result: {estado: 'erro', erro, codigo}});

async function perguntar(recusa, idioma = 'pt') {
  const m = criarMesa({idioma, armazenamento: {'vlado-idioma': idioma}, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa',
    api: async operacao => {
      if (operacao === 'codex-perguntar') throw recusa;
      if (operacao === 'codex-listar') return {conversas: []};
      if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
      return {};
    }});
  const esperar = async () => { await new Promise(resolve => setTimeout(resolve, 60)); await m.esperar(12); };
  await new Promise(resolve => setTimeout(resolve, 200)); await esperar();
  const campo = m.$('codex-pergunta');
  campo.value = PERGUNTA; campo.dispatchEvent(new Evento('input', {bubbles: true}));
  m.$('codex-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await esperar();
  return {m, campo};
}

test('a recusa por documentos em leitura deixa a pergunta no campo e diz o que fazer; nenhuma conversa abre', async () => {
  for (const [codigo, frase] of [['documentos_em_processamento', EM_PROCESSAMENTO], ['apuracao_em_cadastro', EM_CADASTRO]]) {
    const {m, campo} = await perguntar(falha(codigo, frase));
    assert.deepEqual(m.erros, []);
    assert.equal(m.chamadas.filter(c => c.operacao === 'codex-perguntar').length, 1, codigo);
    assert.equal(campo.value, PERGUNTA, `${codigo}: a pergunta não se perde`);
    assert.equal(campo.disabled, false, `${codigo}: o campo segue livre para enviar de novo`);
    assert.equal(m.$('codex-erro').hidden, false, codigo);
    assert.equal(m.$('codex-erro').textContent, frase);
    assert.equal(m.chamadas.filter(c => c.operacao === 'codex-eventos').length, 0, `${codigo}: não há conversa para acompanhar`);
  }
});

test('em inglês, a recusa vem traduzida pelo código, e a pergunta continua no campo', async () => {
  for (const [codigo, frase, traducao] of [
    ['documentos_em_processamento', EM_PROCESSAMENTO, 'Documents of this investigation are still being read. Send the question when the reading finishes.'],
    ['apuracao_em_cadastro', EM_CADASTRO, 'This investigation is still being created: the files of the first upload are being read. Try again when the reading finishes.']]) {
    const {m, campo} = await perguntar(falha(codigo, frase), 'en');
    assert.deepEqual(m.erros, []);
    assert.equal(campo.value, PERGUNTA, codigo);
    assert.equal(m.$('codex-erro').textContent, traducao);
  }
});
