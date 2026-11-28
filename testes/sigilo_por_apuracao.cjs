'use strict';
// B2 da Coruja sobre a4ca186 (P58, (B)): o estado do aviso de sigilo é por apuração. A retomada da conversa de OUTRA apuração (a conversa em beta, a Mesa em alfa: o seletor da
// conversa não volta quando a troca é recusada) não pode trocar o estado único da página: Documentos de alfa perdia o aviso forte e o envio a alfa saía com aviso_sigilo: 1, gravando
// uma confirmação que a pessoa não deu. Agora quem envia lê o estado DAQUELA apuração (versaoParaEnviar(caso)) e fechar a retomada deixa a página como estava. DOM sintético.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []}, BETA = {id: 'beta', titulo: 'Pauta Beta', rodadas: []};
const CONVERSA = 'c'.repeat(32);
const SEM = {versao: 1, confirmado: false, confirmado_em_utc: null}, COM = {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'};

function abrir({alfa, beta}) {
  const chamadas = [];
  const mesa = criarMesa({papel: 'admin', desktop: true, catalogo: [ALFA, BETA], url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: (operacao, dados) => {
      chamadas.push({operacao, dados});
      if (operacao === 'inventario') return {caso_id: dados.caso, corpus_id: 'c1', total_documentos: 0, documentos: [], aviso_sigilo: dados.caso === 'beta' ? beta : alfa};
      if (operacao === 'codex-documentos-cadastrar') return {recebidos: 1, novos: 1, duplicados: 0, arquivos: [{nome_recebido: 'novo.pdf', estado: 'novo'}]};
      return {conversas: []};
    },
    preparar: janela => { const original = janela.fetch; janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => ({})} : original(rota, opcoes); }});
  mesa.avaliar(`window.estadoConversa = () => ({ocupada: false, conversa: '${CONVERSA}', caso: 'beta'}); window.encodeFile = async f => ({nome: f.name, base64: 'AAAA'});`);
  return {...mesa, chamadas};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const sigilo = mesa => mesa.janela.Documentos.sigilo;
async function abrirRetomada(mesa) {
  await mesa.esperar(14);
  mesa.$('codex-continuar-documentos').disabled = false; mesa.$('codex-continuar-documentos').click(); await mesa.esperar(14);
}
const escolher = mesa => Object.defineProperty(mesa.$('continuidade-arquivos'), 'files', {value: [{name: 'novo.pdf', size: 500}], configurable: true});
const enviar = async mesa => { mesa.$('continuidade-cadastro').dispatchEvent(new Evento('submit', {cancelable: true})); await mesa.esperar(14); };
const marcar = (mesa, valor) => { const c = mesa.$('continuidade-sigilo-caixa'); c.checked = valor; c.dispatchEvent(new Evento('change', {bubbles: true})); };
const fortePagina = mesa => mesa.$('documentos-aviso').querySelector('.docs-sigilo');

test('a cena da Coruja: conversa em beta já confirmada, Mesa em alfa sem confirmar: Documentos de alfa mantém o aviso forte e nada sai com a versão de alfa', async () => {
  const mesa = abrir({alfa: SEM, beta: COM}); await mesa.esperar(14);
  assert.ok(fortePagina(mesa), 'antes: alfa mostra o aviso forte');
  await abrirRetomada(mesa);
  assert.ok(mesa.chamadas.some(c => c.operacao === 'inventario' && c.dados.caso === 'beta'), 'a retomada lê o estado de beta');
  assert.ok(fortePagina(mesa), 'a retomada de beta não tira o aviso forte de alfa');
  assert.equal(sigilo(mesa).bloqueada('alfa'), true, 'o envio a alfa segue bloqueado');
  assert.equal(sigilo(mesa).versaoParaEnviar('alfa'), undefined, 'e não leva a versão de uma confirmação que a pessoa não deu em alfa');
  assert.equal(sigilo(mesa).versaoParaEnviar(), undefined, 'a página, sem apuração dita, é a de alfa');
  assert.equal(mesa.$('continuidade-aviso').querySelector('.docs-sigilo'), null, 'beta confirmou: a retomada não mostra o aviso forte');
  assert.equal(mesa.$('continuidade-cadastrar').disabled, false);
  escolher(mesa); await enviar(mesa);
  assert.equal(mesa.chamadas.find(c => c.operacao === 'codex-documentos-cadastrar').dados.aviso_sigilo, 1, 'o envio a beta leva a versão de beta');
  assert.equal(mesa.chamadas.find(c => c.operacao === 'codex-documentos-cadastrar').dados.caso, 'beta');
});

test('fechar a retomada deixa a página como estava: o aviso forte de alfa, a caixa de alfa e o envio a alfa', async () => {
  const mesa = abrir({alfa: SEM, beta: COM}); await abrirRetomada(mesa);
  mesa.$('continuidade-fechar').click(); await mesa.esperar(14);
  assert.ok(fortePagina(mesa), 'alfa segue com o aviso forte');
  assert.equal(sigilo(mesa).estado().caso, 'alfa'); assert.equal(sigilo(mesa).estado().confirmado, false);
  assert.equal(sigilo(mesa).bloqueada('alfa'), true);
  assert.equal(mesa.$('continuidade-aviso').children.length, 0, 'e a retomada não deixa o aviso dela solto');
});

test('o contrário: alfa confirmada, beta não: a retomada de beta pede a caixa dela e marcá-la não vale para alfa nem muda a página', async () => {
  const mesa = abrir({alfa: COM, beta: SEM}); await abrirRetomada(mesa);
  assert.equal(fortePagina(mesa), null, 'alfa confirmada: só o rodapé');
  assert.ok(mesa.$('continuidade-aviso').querySelector('.docs-sigilo'), 'beta não confirmou: aviso forte na retomada');
  assert.equal(mesa.$('continuidade-cadastrar').disabled, true);
  assert.equal(sigilo(mesa).versaoParaEnviar('alfa'), 1, 'alfa segue confirmada');
  marcar(mesa, true);
  assert.equal(sigilo(mesa).versaoParaEnviar('beta'), 1); assert.equal(mesa.$('continuidade-cadastrar').disabled, false);
  escolher(mesa); await enviar(mesa);
  assert.equal(mesa.chamadas.find(c => c.operacao === 'codex-documentos-cadastrar').dados.aviso_sigilo, 1);
  mesa.$('continuidade-fechar').click(); await mesa.esperar(14);
  assert.equal(sigilo(mesa).versaoParaEnviar('beta'), undefined, 'a caixa marcada não grava nada: fechar a retomada a esquece');
  assert.equal(sigilo(mesa).versaoParaEnviar('alfa'), 1);
});

test('a recusa do servidor em beta volta o aviso de beta, não o de alfa', async () => {
  const mesa = abrir({alfa: COM, beta: COM});
  await abrirRetomada(mesa);
  sigilo(mesa).recusado(1, 'beta');
  assert.equal(sigilo(mesa).bloqueada('beta'), true, 'beta volta ao aviso forte');
  assert.equal(sigilo(mesa).bloqueada('alfa'), false, 'alfa segue como estava');
  assert.equal(sigilo(mesa).versaoParaEnviar('alfa'), 1);
  assert.ok(mesa.$('continuidade-aviso').querySelector('.docs-sigilo'));
  assert.equal(fortePagina(mesa), null);
});
