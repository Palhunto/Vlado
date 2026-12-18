'use strict';
// O aviso do navegador ao sair da página (beforeunload) com uma pergunta por enviar: ele só vale para o texto que o navegador NÃO guardou.
// Com o texto já na cópia deste navegador (continuidade.js: cada tecla grava na hora, e sair manda a cópia ao servidor) o aviso não pede nada:
// ele cancelava a abertura de um endereço de outra apuração (?area=conversa&caso=...) e o recarregar, e a página, com a pergunta, ficava na apuração
// anterior. A campanha de testes reais (18/12) achou assim uma pergunta que ia para a apuração errada e o endereço «?area=conversa» que caía em Documentos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R002', geracoes: []}]};
const PREFIXO = 'vlado:rascunho-tela:local:alfa:';
const OUTRA = 'd'.repeat(32);

function memoria() {
  const dados = new Map();
  return {dados, getItem: k => dados.get(k) ?? null, setItem: (k, v) => dados.set(k, String(v)), removeItem: k => dados.delete(k),
    key: i => [...dados.keys()][i] ?? null, get length() { return dados.size; }};
}
// Armazenamento que recusa a gravação (cheio ou bloqueado): o navegador não guarda nada.
const semArmazenamento = () => ({getItem: () => null, setItem() { throw new Error('cheio'); }, removeItem() {}, key: () => null, length: 0});

// Servidor de rascunhos em memória, com a mesma regra de versão de scripts/rascunhos.py.
function servidor(inicial = {}) {
  const telas = new Map(Object.entries(inicial));
  const publico = (tela, d) => d ? {caso: 'alfa', tela, versao: d.versao, conteudo: d.conteudo, descartado: false, atualizado_em_utc: d.em, bytes: 1}
    : {caso: 'alfa', tela, versao: 0, conteudo: null, descartado: false, atualizado_em_utc: null, bytes: 0};
  return {responder(op, dados) {
    const atual = telas.get(dados.tela);
    if (op === 'rascunhos-ler') return publico(dados.tela, atual);
    if (op === 'rascunhos-salvar') { const novo = {versao: (atual ? atual.versao : 0) + 1, conteudo: dados.conteudo, em: '2026-12-18T14:05:00Z'}; telas.set(dados.tela, novo); return publico(dados.tela, novo); }
    if (op === 'rascunhos-descartar') { telas.delete(dados.tela); return {...publico(dados.tela, null), versao: (atual ? atual.versao : 0) + 1, descartado: true}; }
    return null;
  }};
}

async function abrir({local = memoria(), rascunhos = servidor()} = {}) {
  const mesa = criarMesa({catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa', papel: 'admin', modo: 'local', idioma: 'pt',
    api: (op, dados) => {
      if (op === 'sessao') return {};
      const resposta = op.startsWith('rascunhos-') ? rascunhos.responder(op, dados) : null;
      if (resposta) return resposta;
      if (op === 'codex-listar') return {conversas: []};
      if (op === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-x'};
      if (op === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
      if (op === 'codex-eventos') return new Promise(() => {});
      return {};
    },
    preparar: janela => {
      janela.localStorage = local;
      // A pausa do salvamento no servidor (1,2 s) fica parada: o que importa aqui é a cópia que o navegador grava a cada tecla.
      const paradas = [];
      janela.setTimeout = (funcao, ms, ...args) => {
        if ((ms || 0) < 1000) return setTimeout(funcao, ms, ...args);
        const item = {funcao, args, ms}; paradas.push(item); return item;
      };
      janela.clearTimeout = item => { const i = paradas.indexOf(item); if (i >= 0) paradas.splice(i, 1); else clearTimeout(item); };
      const original = janela.fetch;
      janela.fetch = async (rota, opcoes = {}) => (String(rota) === '/api/integracao' ? {ok: true, json: async () => ({continuidade_resumo: false})} : original(rota, opcoes));
    }});
  await mesa.esperar(16);
  const escrever = async texto => {
    mesa.$('codex-pergunta').value = texto;
    mesa.$('codex-pergunta').dispatchEvent(new Evento('input', {bubbles: true}));
    await mesa.esperar(6);
  };
  // O que o navegador faz ao sair: manda `beforeunload`; um ouvinte que chama preventDefault() faz aparecer «Sair do site?».
  const sair = () => { const evento = new Evento('beforeunload', {cancelable: true}); mesa.janela.dispatchEvent(evento); return evento; };
  const trocarDeConversa = async id => {
    if (![...mesa.$('codex-conversa').options].some(o => o.value === id)) { const opcao = mesa.doc.createElement('option'); opcao.value = id; opcao.textContent = `Conversa ${id.slice(0, 4)}`; mesa.$('codex-conversa').append(opcao); }
    mesa.$('codex-conversa').value = id;
    mesa.$('codex-conversa').dispatchEvent(new Evento('change', {bubbles: true}));
    await mesa.esperar(12);
  };
  return {mesa, local, escrever, sair, trocarDeConversa, oferta: () => mesa.doc.querySelector('.rascunho-oferta'),
    botao: rotulo => [...mesa.doc.querySelector('.rascunho-oferta').querySelectorAll('button')].find(b => b.textContent === rotulo)};
}

test('o texto que o navegador já guardou não pede confirmação ao sair (a abertura do endereço e o recarregar seguem)', async () => {
  const t = await abrir();
  assert.deepEqual(t.mesa.erros, []);
  await t.escrever('Quanto custou a merenda?');
  assert.equal(JSON.parse(t.local.getItem(PREFIXO + 'pergunta')).conteudo.pergunta, 'Quanto custou a merenda?', 'o texto está na cópia deste navegador');
  const saida = t.sair();
  assert.equal(saida.defaultPrevented, false, 'sem «Sair do site?»: o rascunho volta na próxima abertura da pergunta');
  assert.equal(saida.returnValue, undefined);
  assert.equal(t.mesa.$('codex-pergunta').value, 'Quanto custou a merenda?', 'sair não mexe no campo');
});

test('sem texto na pergunta, sair também não pede nada', async () => {
  const t = await abrir();
  assert.equal(t.sair().defaultPrevented, false);
  await t.escrever('rascunho'); await t.escrever('   ');
  assert.equal(t.sair().defaultPrevented, false, 'só espaços não é uma pergunta por enviar');
});

test('o texto que parece chave de API não é guardado: sair continua pedindo confirmação', async () => {
  const t = await abrir();
  await t.escrever('use sk-ant-' + 'a'.repeat(30));
  assert.equal(t.local.getItem(PREFIXO + 'pergunta'), null, 'nada ficou no navegador');
  assert.equal(t.sair().defaultPrevented, true);
  // tirando a chave do texto ele passa a ser guardado, e o aviso some
  await t.escrever('use a chave do ambiente');
  assert.equal(t.sair().defaultPrevented, false);
});

test('com a escolha entre duas cópias aberta nada é guardado: sair continua pedindo, até a pessoa escolher', async () => {
  const rascunhos = servidor({pergunta: {versao: 4, conteudo: {pergunta: 'Pergunta guardada no servidor'}, em: '2026-12-18T13:00:00Z'}});
  const t = await abrir({rascunhos});
  assert.match(t.oferta().textContent, /Há um rascunho de .* que não foi enviado\. Restaurar\?/);
  await t.escrever('Texto novo, escrito com a oferta aberta');
  assert.equal(t.sair().defaultPrevented, true, 'o texto novo ainda não foi para a cópia do navegador');
  t.botao('Restaurar rascunho').click();
  await t.mesa.esperar(12);
  assert.equal(t.mesa.$('codex-pergunta').value, 'Pergunta guardada no servidor');
  assert.equal(t.sair().defaultPrevented, false, 'restaurado, o texto está na cópia do navegador');
});

test('sem poder gravar no navegador (cheio ou bloqueado) sair continua pedindo confirmação', async () => {
  const t = await abrir({local: semArmazenamento()});
  await t.escrever('Quanto custou a merenda?');
  assert.equal(t.sair().defaultPrevented, true);
});

test('o rascunho de outra conversa que o navegador não guardou continua pedindo, ainda que o da conversa atual esteja guardado', async () => {
  const t = await abrir();
  await t.escrever('use sk-ant-' + 'b'.repeat(30));                      // não guardado
  await t.trocarDeConversa(OUTRA);
  assert.equal(t.mesa.$('codex-pergunta').value, '', 'a outra conversa começa vazia');
  await t.escrever('Pergunta da outra conversa');                         // guardado
  assert.equal(JSON.parse(t.local.getItem(PREFIXO + `pergunta/${OUTRA}`)).conteudo.pergunta, 'Pergunta da outra conversa');
  assert.equal(t.sair().defaultPrevented, true, 'o texto da primeira conversa, com a chave, só existe nesta página');
  await t.trocarDeConversa('');
  assert.match(t.mesa.$('codex-pergunta').value, /^use sk-ant-/, 'voltando à primeira, o texto está lá');
  await t.escrever('use a chave do ambiente');                            // sem a chave, é guardado
  assert.equal(t.sair().defaultPrevented, false, 'as duas conversas estão guardadas');
});

test('o rascunho que o navegador guardou volta ao reabrir a pergunta (sair não o perde)', async () => {
  const local = memoria();
  const antes = await abrir({local});
  await antes.escrever('Quanto custou a merenda?');
  assert.equal(antes.sair().defaultPrevented, false);
  // outra carga da página, no mesmo navegador (mesma cópia local; o servidor desta tela não recebeu nada)
  const depois = await abrir({local});
  assert.match(depois.oferta().textContent, /Há um rascunho de .* que não foi enviado\. Restaurar\?/);
  depois.botao('Restaurar rascunho').click();
  await depois.mesa.esperar(12);
  assert.equal(depois.mesa.$('codex-pergunta').value, 'Quanto custou a merenda?');
});
