'use strict';
// Automatic drafts (continuidade.js): the question in preparation and the panel forms go to
// localStorage at once and to the server (rascunhos-*) after a short pause, on visibilitychange
// and on pagehide. Opening a screen with a newer draft offers to restore or discard it; without a
// connection the status says the draft stayed in this browser. Keys are never kept.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R002', geracoes: []}]};
const PREFIXO = 'vlado:rascunho-tela:local:alfa:';

function memoria(inicial = {}) {
  const dados = new Map(Object.entries(inicial)), janelas = [];
  const base = {dados, getItem: k => dados.get(k) ?? null, setItem: (k, v) => dados.set(k, String(v)), removeItem: k => dados.delete(k),
    key: i => [...dados.keys()][i] ?? null, get length() { return dados.size; }};
  // Como o navegador: uma mudança feita por uma janela chega às OUTRAS como evento `storage` (key, newValue), nunca à própria.
  base.paraJanela = janela => {
    janelas.push(janela);
    const avisar = (k, novo) => { for (const outra of janelas) if (outra !== janela) outra.dispatchEvent(new Evento('storage', {key: k, newValue: novo})); };
    return {getItem: base.getItem, key: base.key, get length() { return dados.size; }, setItem: (k, v) => { dados.set(k, String(v)); avisar(k, String(v)); }, removeItem: k => { const havia = dados.delete(k); if (havia) avisar(k, null); }};
  };
  return base;
}

// In-memory server with the same version rule as scripts/rascunhos.py.
function servidorRascunhos(inicial = {}) {
  const telas = new Map(Object.entries(inicial));
  const publico = (tela, d) => d ? {caso: 'alfa', tela, versao: d.versao, conteudo: d.conteudo, descartado: !!d.descartado,
    atualizado_em_utc: d.em, bytes: 1} : {caso: 'alfa', tela, versao: 0, conteudo: null, descartado: false, atualizado_em_utc: null, bytes: 0};
  const conflito = (tela, d) => { const erro = new Error('Conflito'); erro.result = {estado: 'erro', codigo: 'rascunho_conflito', erro: 'O rascunho mudou.', atual: publico(tela, d)}; throw erro; };
  return {telas, responder(op, dados) {
    const atual = telas.get(dados.tela), gravada = atual ? atual.versao : 0;
    if (op === 'rascunhos-ler') return publico(dados.tela, atual);
    if (op === 'rascunhos-salvar') {
      if (dados.versao !== gravada) return conflito(dados.tela, atual);
      const novo = {versao: gravada + 1, conteudo: dados.conteudo, descartado: false, em: '2026-11-19T14:05:00Z'};
      telas.set(dados.tela, novo); return publico(dados.tela, novo);
    }
    if (op === 'rascunhos-descartar') {
      if (dados.versao !== gravada) return conflito(dados.tela, atual);
      const novo = {versao: gravada + 1, conteudo: null, descartado: true, em: '2026-11-19T14:06:00Z'};
      telas.set(dados.tela, novo); return publico(dados.tela, novo);
    }
    return null;
  }};
}

// Same shape as continuidade.resumo_caso (scripts/continuidade.py).
const RESUMO = {esquema: 1, caso: 'alfa', titulo: 'Pauta Alfa',
  documentos: {cadastrados: 3, pendentes: [{id: 'D002', nome: 'visual.pdf', motivo: 'paginas_sem_texto'}]},
  rodada: {id: 'R002', total_rodadas: 2, etapas: ['inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese'],
    aceitas: ['inventario', 'plano'], etapa_concluida: 'plano', proxima_etapa: 'busca', concluida: false, estado_legivel: true,
    revisao_publicada: null, feita_fora_da_mesa: false, estado_da_mesa: 'executando'},
  conversas_interrompidas: [{id: 'c'.repeat(32), titulo: 'Contratos da merenda', rodada: 'R002', area: 'codex'}],
  quadros: [{quadro: 'hipoteses', pendentes: 2, total: 3, area: 'apuracao', erro: null},
    {quadro: 'diligencias', pendentes: 0, total: 1, area: 'diligencias', erro: null},
    {quadro: 'tabelas', pendentes: null, total: null, area: 'apuracao', erro: 'ilegivel'}],
  rascunhos: [{tela: 'pergunta', versao: 3, atualizado_em_utc: '2026-11-19T13:00:00Z', area: 'codex'}],
  pendencias: [], aviso: 'Resumo dos registros da apuração; não confere conteúdo nem substitui a leitura dos originais.'};

async function abrir({rascunhos = servidorRascunhos(), local = memoria(), semRede = () => false,
  area = 'codex', resumo = RESUMO, papel = 'admin', modo = 'local', sessao = {}, integracao = {continuidade_resumo: true}, idioma = 'pt', armazenamentoSessao = null} = {}) {
  const relogio = [], envios = [];
  const mesa = criarMesa({catalogo: [ALFA], url: `http://127.0.0.1:8765/?area=${area}&caso=alfa`, papel, modo, idioma,
    api: (op, dados) => {
      if (op === 'sessao') return sessao;
      if (op === 'continuidade-resumo') { if (resumo instanceof Error) throw resumo; return resumo; }
      const resposta = op.startsWith('rascunhos-') ? rascunhos.responder(op, dados) : null;
      if (resposta) return resposta;
      if (op === 'codex-listar') return {conversas: []};
      if (op === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-x'};
      if (op === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
      if (op === 'codex-perguntar') return {conversa: 'c'.repeat(32), estado: 'preparando'};
      if (op === 'codex-eventos') return new Promise(() => {});
      return {};
    },
    preparar: janela => {
      janela.localStorage = local.paraJanela ? local.paraJanela(janela) : local;
      if (armazenamentoSessao) janela.sessionStorage = armazenamentoSessao;
      // Only the draft pause (>= 1 s) is held; the test runs it with avancar().
      janela.setTimeout = (funcao, ms, ...args) => {
        if ((ms || 0) < 1000) return setTimeout(funcao, ms, ...args);
        const item = {funcao, args, ms}; relogio.push(item); return item;
      };
      janela.clearTimeout = item => { const i = relogio.indexOf(item); if (i >= 0) relogio.splice(i, 1); else clearTimeout(item); };
      const original = janela.fetch;
      janela.fetch = async (rota, opcoes = {}) => {
        if (String(rota) === '/api/integracao') return {ok: true, json: async () => integracao};
        if (String(rota).startsWith('/api/rascunhos-')) {
          envios.push({op: String(rota).slice(5), dados: JSON.parse(opcoes.body), keepalive: !!opcoes.keepalive});
          if (semRede()) throw new TypeError('Failed to fetch');
        }
        // Like a real fetch, a request given a `signal` ends with AbortError when the signal aborts.
        const interrompido = opcoes.signal ? new Promise((_, falha) => opcoes.signal.addEventListener('abort', () => falha(Object.assign(new Error('The operation was aborted.'), {name: 'AbortError'})))) : null;
        return interrompido ? Promise.race([original(rota, opcoes), interrompido]) : original(rota, opcoes);
      };
    }});
  await mesa.esperar(16);
  const avancar = async () => { for (const item of relogio.splice(0).filter(i => i.ms === 1200)) item.funcao(...item.args); await mesa.esperar(10); };
  const escrever = async texto => {
    mesa.$('codex-pergunta').value = texto;
    mesa.$('codex-pergunta').dispatchEvent(new Evento('input', {bubbles: true}));
    await mesa.esperar(6);
  };
  const estado = () => mesa.doc.querySelector('.rascunho-estado');
  const oferta = () => mesa.doc.querySelector('.rascunho-oferta');
  const botao = rotulo => [...oferta().querySelectorAll('button')].find(b => b.textContent === rotulo);
  const salvamentos = () => envios.filter(e => e.op === 'rascunhos-salvar');
  return {mesa, avancar, escrever, estado, oferta, botao, envios, salvamentos, local, rascunhos, relogio};
}

test('salva no navegador a cada digitação e no servidor depois da pausa curta', async () => {
  const t = await abrir();
  assert.deepEqual(t.mesa.erros, []);
  assert.ok(t.envios.some(e => e.op === 'rascunhos-ler' && e.dados.tela === 'pergunta'), 'lê o rascunho ao abrir a pergunta');
  await t.escrever('Quanto custou a merenda?');
  const copia = JSON.parse(t.local.getItem(PREFIXO + 'pergunta'));
  assert.equal(copia.conteudo.pergunta, 'Quanto custou a merenda?');
  assert.equal(copia.pendente, true);
  assert.equal(t.salvamentos().length, 0, 'ainda dentro da pausa');
  await t.avancar();
  assert.deepEqual(t.salvamentos().map(e => e.dados), [{caso: 'alfa', tela: 'pergunta', versao: 0, conteudo: {pergunta: 'Quanto custou a merenda?'}}]);
  assert.match(t.estado().textContent, /^Salvo às \d{2}:\d{2}$/);
  assert.equal(JSON.parse(t.local.getItem(PREFIXO + 'pergunta')).pendente, false);
  await t.escrever('Quanto custou a merenda em 2024?');
  await t.avancar();
  assert.equal(t.salvamentos()[1].dados.versao, 1, 'a próxima gravação leva a versão recebida');
});

test('pagehide e troca de aba enviam na hora, sem esperar a pausa', async () => {
  const t = await abrir();
  await t.escrever('Primeira versão');
  t.mesa.janela.dispatchEvent(new Evento('pagehide'));
  await t.mesa.esperar(10);
  assert.equal(t.salvamentos().length, 1);
  assert.equal(t.salvamentos()[0].keepalive, true, 'o pedido sobrevive ao fechamento da página');
  assert.equal(t.relogio.filter(i => i.ms === 1200).length, 0, 'a pausa pendente foi cancelada');
  await t.escrever('Segunda versão');
  t.mesa.doc.visibilityState = 'hidden';
  t.mesa.doc.dispatchEvent(new Evento('visibilitychange'));
  await t.mesa.esperar(10);
  assert.equal(t.salvamentos().length, 2);
  assert.deepEqual(t.salvamentos()[1].dados.conteudo, {pergunta: 'Segunda versão'});
});

test('ao reabrir oferece restaurar o rascunho do servidor', async () => {
  const rascunhos = servidorRascunhos({pergunta: {versao: 4, conteudo: {pergunta: 'Pergunta guardada'}, em: '2026-11-19T13:00:00Z'}});
  const t = await abrir({rascunhos});
  assert.equal(t.oferta().hidden, false);
  assert.match(t.oferta().textContent, /Há um rascunho de \d{2}:\d{2} que não foi enviado\. Restaurar\?/);
  assert.equal(t.mesa.$('codex-pergunta').value, '');
  t.botao('Restaurar rascunho').click();
  await t.mesa.esperar(10);
  assert.equal(t.mesa.$('codex-pergunta').value, 'Pergunta guardada');
  assert.equal(t.oferta().hidden, true);
  assert.equal(t.salvamentos().at(-1).dados.versao, 4);
});

test('descartar apaga a cópia do navegador e marca o rascunho do servidor', async () => {
  const rascunhos = servidorRascunhos({pergunta: {versao: 2, conteudo: {pergunta: 'Velha'}, em: '2026-11-19T13:00:00Z'}});
  const local = memoria({[PREFIXO + 'pergunta']: JSON.stringify({conteudo: {pergunta: 'Velha'}, versao: 2, em: '2026-11-19T13:00:00Z', pendente: false})});
  const t = await abrir({rascunhos, local});
  t.botao('Descartar rascunho').click();
  await t.mesa.esperar(10);
  assert.deepEqual(t.envios.filter(e => e.op === 'rascunhos-descartar').map(e => e.dados), [{caso: 'alfa', tela: 'pergunta', versao: 2}]);
  assert.equal(t.local.getItem(PREFIXO + 'pergunta'), null);
  assert.equal(rascunhos.telas.get('pergunta').descartado, true);
  assert.equal(t.mesa.$('codex-pergunta').value, '');
});

test('sem conexão: avisa que ficou neste navegador e oferece a cópia local ao reabrir', async () => {
  let offline = true;
  const local = memoria();
  const t = await abrir({local, semRede: () => offline});
  await t.escrever('Texto escrito sem rede');
  await t.avancar();
  assert.equal(t.estado().textContent, 'Sem conexão — salvo neste navegador');
  assert.equal(JSON.parse(local.getItem(PREFIXO + 'pergunta')).pendente, true);
  // The page closes; a new one opens in the same browser, still offline.
  const outra = await abrir({local, semRede: () => offline});
  assert.equal(outra.oferta().hidden, false);
  assert.equal(outra.estado().textContent, 'Sem conexão — salvo neste navegador');
  outra.botao('Restaurar rascunho').click();
  await outra.mesa.esperar(10);
  assert.equal(outra.mesa.$('codex-pergunta').value, 'Texto escrito sem rede');
  offline = false;
  outra.mesa.janela.dispatchEvent(new Evento('online'));
  await outra.mesa.esperar(10);
  assert.match(outra.estado().textContent, /^Salvo às/);
});

test('conflito com outra aba: nada é sobrescrito e quem escreve escolhe', async () => {
  const rascunhos = servidorRascunhos();
  const t = await abrir({rascunhos});
  // Another tab saves first.
  rascunhos.telas.set('pergunta', {versao: 1, conteudo: {pergunta: 'Da outra aba'}, em: '2026-11-19T14:00:00Z'});
  await t.escrever('Desta aba');
  await t.avancar();
  assert.equal(rascunhos.telas.get('pergunta').conteudo.pergunta, 'Da outra aba', 'a gravação atrasada não sobrescreve');
  assert.match(t.oferta().textContent, /mudou em outra aba ou janela/);
  await t.escrever('Desta aba, mais');
  assert.equal(t.relogio.filter(i => i.ms === 1200).length, 0, 'nada é gravado enquanto a escolha está aberta');
  t.botao('Manter o desta aba').click();
  await t.mesa.esperar(10);
  assert.equal(rascunhos.telas.get('pergunta').conteudo.pergunta, 'Desta aba, mais');
  assert.equal(rascunhos.telas.get('pergunta').versao, 2);
});

test('usar a versão da outra aba substitui o campo', async () => {
  const rascunhos = servidorRascunhos();
  const t = await abrir({rascunhos});
  rascunhos.telas.set('pergunta', {versao: 1, conteudo: {pergunta: 'Da outra aba'}, em: '2026-11-19T14:00:00Z'});
  await t.escrever('Desta aba');
  await t.avancar();
  t.botao('Usar o da outra aba').click();
  await t.mesa.esperar(10);
  assert.equal(t.mesa.$('codex-pergunta').value, 'Da outra aba');
  assert.equal(JSON.parse(t.local.getItem(PREFIXO + 'pergunta')).conteudo.pergunta, 'Da outra aba');
});

test('texto com forma de chave de API não vai para o navegador nem para o servidor', async () => {
  const t = await abrir();
  await t.escrever('use sk-ant-' + 'a'.repeat(30));
  await t.avancar();
  assert.equal(t.local.getItem(PREFIXO + 'pergunta'), null);
  assert.equal(t.salvamentos().length, 0);
  assert.match(t.estado().textContent, /Rascunho não guardado/);
});

test('enviar a pergunta descarta o rascunho', async () => {
  const t = await abrir();
  await t.escrever('Pergunta final');
  await t.avancar();
  t.mesa.$('codex-form').requestSubmit();
  await t.mesa.esperar(16);
  assert.ok(t.mesa.chamadas.some(c => c.operacao === 'codex-perguntar'));
  assert.deepEqual(t.envios.filter(e => e.op === 'rascunhos-descartar').map(e => e.dados), [{caso: 'alfa', tela: 'pergunta', versao: 1}]);
  assert.equal(t.local.getItem(PREFIXO + 'pergunta'), null);
});

test('formulário de quadro guarda o rascunho e o fechamento o descarta', async () => {
  const t = await abrir();
  const dialogo = t.mesa.$('diligencias-dialogo');
  dialogo.showModal();
  t.mesa.$('diligencias-acao').dispatchEvent(new Evento('focusin', {bubbles: true}));
  await t.mesa.esperar(6);
  t.mesa.$('diligencias-acao').value = 'Pedir contrato à prefeitura';
  t.mesa.$('diligencias-acao').dispatchEvent(new Evento('input', {bubbles: true}));
  await t.mesa.esperar(6);
  await t.avancar();
  const salvo = t.salvamentos().find(e => e.dados.tela === 'quadro-diligencias');
  assert.ok(salvo, 'o quadro tem a própria tela de rascunho');
  assert.equal(salvo.dados.conteudo.diligencias_acao, 'Pedir contrato à prefeitura');
  assert.ok(Object.keys(salvo.dados.conteudo).every(nome => !/chave|key|senha|token|api/i.test(nome)));
  dialogo.close();
  await t.mesa.esperar(10);
  assert.ok(t.envios.some(e => e.op === 'rascunhos-descartar' && e.dados.tela === 'quadro-diligencias'));
  assert.equal(t.local.getItem(PREFIXO + 'quadro-diligencias'), null);
});

test('trocar de conversa na pausa envia o texto da conversa que ficou, sem apagá-lo', async () => {
  const t = await abrir({semRede: () => true});
  await t.escrever('Pergunta da conversa nova');
  const outra = 'd'.repeat(32), opcao = t.mesa.doc.createElement('option');
  opcao.value = outra; opcao.textContent = 'Outra conversa'; t.mesa.$('codex-conversa').append(opcao);
  t.mesa.$('codex-conversa').value = outra;
  t.mesa.$('codex-conversa').dispatchEvent(new Evento('change', {bubbles: true}));
  await t.mesa.esperar(10);
  const daNova = t.salvamentos().filter(e => e.dados.tela === 'pergunta');
  assert.deepEqual(daNova.map(e => e.dados.conteudo), [{pergunta: 'Pergunta da conversa nova'}], 'o texto enviado é o da tela que ficou');
  assert.ok(!t.salvamentos().some(e => e.dados.tela === 'pergunta' && e.dados.conteudo.pergunta !== 'Pergunta da conversa nova'));
  assert.ok(!t.envios.some(e => e.op === 'rascunhos-descartar'), 'nada é descartado na troca');
  assert.equal(JSON.parse(t.local.getItem(PREFIXO + 'pergunta')).conteudo.pergunta, 'Pergunta da conversa nova');
});

test('cada item de um quadro tem o próprio rascunho; fechar outro item não o apaga', async () => {
  const rascunhos = servidorRascunhos(), local = memoria();
  const abrirItem = async (t, achado) => {
    t.mesa.$('revisao-afirmacao').textContent = achado;
    t.mesa.$('revisao-dialogo').showModal();
    t.mesa.$('revisao-observacao').dispatchEvent(new Evento('focusin', {bubbles: true}));
    await t.mesa.esperar(8);
  };
  const ofertaQuadro = t => t.mesa.$('revisao-dialogo').querySelector('.rascunho-oferta');
  const primeira = await abrir({rascunhos, local});
  await abrirItem(primeira, 'Achado F1: o contrato custou R$ 10 mil.');
  primeira.mesa.$('revisao-observacao').value = 'Conferir a página 3 do contrato';
  primeira.mesa.$('revisao-observacao').dispatchEvent(new Evento('input', {bubbles: true}));
  await primeira.mesa.esperar(6);
  await primeira.avancar();
  const telaF1 = primeira.salvamentos()[0].dados.tela;
  assert.match(telaF1, /^quadro-revisao\/[0-9a-f]{16}$/);
  // The page closes; another finding is opened and closed without typing.
  const segunda = await abrir({rascunhos, local});
  await abrirItem(segunda, 'Achado F2: a obra atrasou.');
  assert.equal(ofertaQuadro(segunda).hidden, true, 'o rascunho de F1 não é oferecido em F2');
  segunda.mesa.$('revisao-dialogo').close();
  await segunda.mesa.esperar(10);
  assert.ok(!segunda.envios.some(e => e.op === 'rascunhos-descartar' && e.dados.tela === telaF1));
  assert.equal(rascunhos.telas.get(telaF1).conteudo.revisao_observacao, 'Conferir a página 3 do contrato');
  // F1 again: its own draft is offered.
  const terceira = await abrir({rascunhos, local});
  await abrirItem(terceira, 'Achado F1: o contrato custou R$ 10 mil.');
  assert.equal(ofertaQuadro(terceira).hidden, false);
});

test('Sair apaga deste navegador os rascunhos das telas', async () => {
  const local = memoria({[PREFIXO + 'pergunta']: '{}', 'vlado:rascunho-tela:k1:beta:pergunta': '{}', 'vlado-idioma': 'pt'});
  const t = await abrir({local});
  t.mesa.janela.Rascunhos.limparTudo();
  assert.deepEqual([...local.dados.keys()].filter(k => k.startsWith('vlado:rascunho-tela:')), []);
  assert.equal(local.getItem('vlado-idioma'), 'pt', 'preferências que não são rascunho ficam');
  await t.escrever('Depois de sair');
  assert.equal(local.getItem(PREFIXO + 'pergunta'), null, 'depois de sair nada é gravado');
});

test('com contas, a cópia deste navegador é de cada conta: B não recebe o rascunho de A', async () => {
  const local = memoria();
  // Account A writes offline and the window closes without Sair (session expired).
  const a = await abrir({local, modo: 'piloto', sessao: {conta: {id: 'aaaa1111'}}, semRede: () => true});
  await a.escrever('Pauta não publicada de A');
  assert.equal(JSON.parse(local.getItem('vlado:rascunho-tela:aaaa1111:alfa:pergunta')).conteudo.pergunta, 'Pauta não publicada de A');
  assert.deepEqual([...local.dados.keys()].filter(k => k.includes(':sessao:')), [], 'nenhuma chave comum a todas as contas');
  // Account B signs in on the same browser: no offer, and A's copy is not touched.
  const b = await abrir({local, modo: 'piloto', sessao: {conta: {id: 'bbbb2222'}}, semRede: () => true});
  assert.equal(b.oferta().hidden, true);
  await b.escrever('Texto de B');
  assert.equal(JSON.parse(local.getItem('vlado:rascunho-tela:aaaa1111:alfa:pergunta')).conteudo.pergunta, 'Pauta não publicada de A');
  assert.equal(JSON.parse(local.getItem('vlado:rascunho-tela:bbbb2222:alfa:pergunta')).conteudo.pergunta, 'Texto de B');
  // A comes back: the offer is A's own text.
  const deNovo = await abrir({local, modo: 'piloto', sessao: {conta: {id: 'aaaa1111'}}, semRede: () => true});
  assert.equal(deNovo.oferta().hidden, false);
  deNovo.botao('Restaurar rascunho').click();
  await deNovo.mesa.esperar(10);
  assert.equal(deNovo.mesa.$('codex-pergunta').value, 'Pauta não publicada de A');
});

test('com contas e sessão desconhecida, nada vai para o navegador', async () => {
  const local = memoria({'vlado:rascunho-tela:sessao:alfa:pergunta': JSON.stringify({conteudo: {pergunta: 'antigo'}, versao: 0, em: '2026-11-19T10:00:00Z', pendente: true})});
  const t = await abrir({local, modo: 'piloto', sessao: {}});
  assert.equal(t.oferta().hidden, true, 'chave sem conta conhecida não é oferecida');
  await t.escrever('Sem conta conhecida');
  assert.deepEqual([...local.dados.keys()].filter(k => k.startsWith('vlado:rascunho-tela:')), ['vlado:rascunho-tela:sessao:alfa:pergunta']);
  await t.avancar();
  assert.equal(t.salvamentos().length, 1, 'a cópia do servidor continua');
});

// Header indicator (Rascunhos.indicador): the Interface consumes it without editing continuidade.js.
test('indicador agregado: salvando, salvo às HH:MM e sem conexão, por assinatura e por evento', async () => {
  let offline = false;
  const t = await abrir({semRede: () => offline});
  const indicador = t.mesa.janela.Rascunhos.indicador;
  const vistos = [], eventos = [];
  const cancelar = indicador.assinar(estado => vistos.push(estado));
  t.mesa.doc.addEventListener('vlado:rascunho-estado', e => eventos.push(e.detail));
  assert.equal(vistos[0].tipo, 'ocioso', 'a assinatura recebe o estado atual na hora');
  await t.escrever('Quanto custou a merenda?');
  await t.avancar();
  assert.ok(vistos.some(v => v.tipo === 'salvando'));
  assert.equal(indicador.estado().tipo, 'salvo');
  assert.match(indicador.estado().hora, /^\d{2}:\d{2}$/);
  assert.equal(eventos.at(-1).tipo, 'salvo');
  offline = true;
  await t.escrever('Sem rede agora');
  await t.avancar();
  assert.equal(indicador.estado().tipo, 'sem_rede');
  assert.equal(indicador.estado().telas, 1, 'uma tela com envio pendente');
  cancelar();
  const total = vistos.length;
  await t.escrever('Depois de cancelar');
  await t.avancar();
  assert.equal(vistos.length, total, 'quem cancelou não recebe mais avisos');
});

test('indicador mostra a escolha pendente num conflito entre abas', async () => {
  const rascunhos = servidorRascunhos();
  const t = await abrir({rascunhos});
  rascunhos.telas.set('pergunta', {versao: 1, conteudo: {pergunta: 'Da outra aba'}, em: '2026-11-19T14:00:00Z'});
  await t.escrever('Desta aba');
  await t.avancar();
  assert.equal(t.mesa.janela.Rascunhos.indicador.estado().tipo, 'decidir');
});

// Resume summary at the case entry (Continuidade.montar, called by the home card).
test('entrada do caso mostra concluído e pendente com links para cada pendência', async () => {
  const t = await abrir({area: 'inicio'});
  await t.mesa.esperar(10);
  assert.ok(t.mesa.chamadas.some(c => c.operacao === 'continuidade-resumo' && c.dados.caso === 'alfa'));
  const caixa = t.mesa.doc.querySelector('.continuidade-resumo');
  assert.ok(caixa, 'o resumo aparece na entrada do caso');
  const feito = caixa.querySelector('.mesa-resume-done').textContent;
  assert.match(feito, /3 documentos cadastrados/);
  assert.match(feito, /Análise R002: concluída até a etapa «plano»/);
  assert.match(feito, /Diligências encerradas: 1/);
  const links = [...caixa.querySelector('.mesa-resume-pending').querySelectorAll('a')];
  const textos = links.map(a => a.textContent);
  assert.deepEqual(textos, ['Páginas sem texto extraível: visual.pdf', 'Análise R002: próxima etapa «busca»',
    'Conversa interrompida, pronta para retomar: Contratos da merenda', 'Hipóteses em aberto: 2',
    'Não foi possível ler as tabelas.', textos.at(-1)]);
  assert.match(textos.at(-1), /^Pergunta em preparo guardada às \d{2}:\d{2}$/);
  assert.deepEqual(links.map(a => a.dataset.area), ['documentos', 'codex', 'codex', 'apuracao', 'apuracao', 'codex']);
  assert.match(links[0].href, /area=documentos/);
  links[0].click();
  await t.mesa.esperar(6);
  assert.equal(t.mesa.$('area-documentos').hidden, false, 'o link abre a área da pendência');
});

// A rodada feita pelo agente de chat tem a revisão publicada e nenhuma etapa aceita pela Mesa (continuidade.py, REVISOES_FINAIS): a tela diz de onde veio, não «concluída até a etapa».
test('rodada feita fora da Mesa: "feita fora da Mesa" em Concluído, sem etapa pendente', async () => {
  const fora = {...RESUMO, rodada: {...RESUMO.rodada, aceitas: [], etapa_concluida: 'sintese', proxima_etapa: null, concluida: true, revisao_publicada: 'r3_briefing', feita_fora_da_mesa: true, estado_da_mesa: null}};
  const t = await abrir({area: 'inicio', resumo: fora}); await t.mesa.esperar(10);
  const feito = t.mesa.doc.querySelector('.mesa-resume-done').textContent, falta = t.mesa.doc.querySelector('.mesa-resume-pending').textContent;
  assert.match(feito, /Análise R002 feita fora da Mesa\./);
  assert.doesNotMatch(feito, /concluída até a etapa|todas as etapas aceitas/);
  assert.doesNotMatch(falta, /Análise R002/, 'nenhuma etapa pendente que não existe');
  const mesa = {...RESUMO, rodada: {...RESUMO.rodada, aceitas: RESUMO.rodada.etapas, etapa_concluida: 'sintese', proxima_etapa: null, concluida: true, revisao_publicada: 'r3_sintese', feita_fora_da_mesa: false, estado_da_mesa: 'concluido'}};
  const dela = await abrir({area: 'inicio', resumo: mesa}); await dela.mesa.esperar(10);
  assert.match(dela.mesa.doc.querySelector('.mesa-resume-done').textContent, /Análise R002 concluída: todas as etapas aceitas\./);
  assert.doesNotMatch(dela.mesa.doc.querySelector('.mesa-resume-done').textContent, /fora da Mesa/);
});

test('rodada da Mesa que caiu depois de publicar a síntese: a pendência é registrar a etapa, e em inglês também', async () => {
  const caiu = {...RESUMO, rodada: {...RESUMO.rodada, aceitas: ['inventario', 'plano', 'busca', 'geracao_inicial', 'revisao'], etapa_concluida: 'revisao', proxima_etapa: 'sintese', concluida: false, revisao_publicada: 'r3_sintese', feita_fora_da_mesa: false, estado_da_mesa: 'executando'}};
  const t = await abrir({area: 'inicio', resumo: caiu}); await t.mesa.esperar(10);
  const links = [...t.mesa.doc.querySelector('.mesa-resume-pending').querySelectorAll('a')].map(a => a.textContent);
  assert.ok(links.includes('Análise R002: a síntese foi publicada, mas a etapa «síntese» ainda não foi registrada.'), JSON.stringify(links));
  assert.doesNotMatch(links.join('|'), /próxima etapa/);
  const en = await abrir({area: 'inicio', resumo: caiu, idioma: 'en'}); await en.mesa.esperar(10);
  assert.match(en.mesa.doc.querySelector('.mesa-resume-pending').textContent, /Analysis R002: the synthesis was published, but the “synthesis” stage has not been recorded yet\./);
  const fora = {...RESUMO, rodada: {...RESUMO.rodada, aceitas: [], etapa_concluida: 'sintese', proxima_etapa: null, concluida: true, revisao_publicada: 'r3_briefing', feita_fora_da_mesa: true}};
  const enFora = await abrir({area: 'inicio', resumo: fora, idioma: 'en'}); await enFora.mesa.esperar(10);
  assert.match(enFora.mesa.doc.querySelector('.mesa-resume-done').textContent, /Analysis R002 was done outside the Mesa\./);
});

test('comparação pendente depois da síntese: é uma etapa a fazer, não "ainda não foi registrada"', async () => {
  const comparacao = {...RESUMO, rodada: {...RESUMO.rodada, etapas: [...RESUMO.rodada.etapas, 'comparacao'], aceitas: RESUMO.rodada.etapas, etapa_concluida: 'sintese', proxima_etapa: 'comparacao', concluida: false,
    revisao_publicada: 'r3_sintese', feita_fora_da_mesa: false, estado_da_mesa: 'executando'}};
  const t = await abrir({area: 'inicio', resumo: comparacao}); await t.mesa.esperar(10);
  const links = [...t.mesa.doc.querySelector('.mesa-resume-pending').querySelectorAll('a')].map(a => a.textContent);
  assert.ok(links.includes('Análise R002: próxima etapa «comparação»'), JSON.stringify(links));
  assert.doesNotMatch(links.join('|'), /ainda não foi registrada/);
});

test('cada aba gera os seus ids: duas abas nunca mandam o mesmo requisicao_id', async () => {
  const a = await abrir(), b = await abrir();
  const ids = [a, b].flatMap(aba => [aba.mesa.janela.crypto.randomUUID(), aba.mesa.janela.crypto.randomUUID()]);
  assert.equal(new Set(ids).size, 4, ids.join(' '));
});

test('resumo sem pendências e falha do servidor têm mensagens próprias', async () => {
  const vazio = {...RESUMO, documentos: {cadastrados: 1, pendentes: []}, rodada: null, conversas_interrompidas: [],
    quadros: [], rascunhos: []};
  const t = await abrir({area: 'inicio', resumo: vazio});
  await t.mesa.esperar(10);
  assert.match(t.mesa.doc.querySelector('.mesa-resume-pending').textContent, /Nada pendente nesta apuração\./);
  const falha = await abrir({area: 'inicio', resumo: new Error('Apuração indisponível.')});
  await falha.mesa.esperar(10);
  assert.match(falha.mesa.doc.querySelector('.mesa-resume-progress').textContent, /Não foi possível montar o resumo agora\./);
});

test('dois contêineres montados ao mesmo tempo chegam os dois ao resumo final', async () => {
  // Both answers arrive only after both mounts started (e.g. home card and boards on a case change).
  let liberar;
  const resposta = new Promise(resolver => { liberar = () => resolver(RESUMO); });
  const t = await abrir({area: 'codex', resumo: resposta});
  const {Continuidade} = t.mesa.janela;
  const [a, b] = ['resumo-a', 'resumo-b'].map(id => { const no = t.mesa.doc.createElement('div'); no.id = id; t.mesa.doc.body.append(no); return no; });
  const montagens = [Continuidade.montar(a, 'alfa'), Continuidade.montar(b, 'alfa')];
  await t.mesa.esperar(4);
  assert.match(a.textContent, /Verificando o que falta…/);
  assert.match(b.textContent, /Verificando o que falta…/);
  liberar();
  const [ra, rb] = await Promise.all(montagens);
  assert.ok(ra && rb, 'nenhuma das duas montagens descartou a resposta');
  for (const alvo of [a, b]) {
    assert.ok(alvo.querySelector('.continuidade-resumo'), `${alvo.id} mostra o resumo`);
    assert.doesNotMatch(alvo.textContent, /Verificando o que falta…/);
  }
  // On one container, a newer call still wins over an older one.
  let segunda;
  const lenta = new Promise(resolver => { segunda = () => resolver({...RESUMO, titulo: 'antiga'}); });
  const rapida = Promise.resolve(RESUMO);
  const respostas = [lenta, rapida];
  t.mesa.janela.api = async () => respostas.shift();
  const antiga = Continuidade.montar(a, 'alfa');
  const nova = Continuidade.montar(a, 'alfa');
  assert.ok(await nova);
  segunda();
  assert.equal(await antiga, null, 'a resposta mais antiga do mesmo contêiner é descartada');
});

test('sem o anúncio continuidade_resumo em /api/integracao, a entrada do caso não pede nem mostra o resumo', async () => {
  for (const integracao of [{}, {continuidade_resumo: false}]) {
    const t = await abrir({area: 'inicio', integracao});
    await t.mesa.esperar(10);
    assert.ok(!t.mesa.chamadas.some(c => c.operacao === 'continuidade-resumo'), JSON.stringify(integracao));
    assert.equal(t.mesa.doc.querySelector('.mesa-resume-progress'), null, 'o espaço do resumo é retirado');
  }
});

test('convidado não pede o resumo de retomada', async () => {
  const t = await abrir({area: 'inicio', papel: 'convidado'});
  await t.mesa.esperar(10);
  assert.ok(!t.mesa.chamadas.some(c => c.operacao === 'continuidade-resumo'));
});

// ---------------------------------------------------------------------------------------------------------------------------------
// Pendências herdadas da fase 05 (QUAL-06; lista em .maestro/playbooks/Working/salvamento-pendencias.md, inventário em qual06-inventario.md).
// Os testes comuns travam o que já funciona. Os marcados com `todo` reproduzem uma pendência ABERTA: falham hoje sem derrubar a suíte e,
// quando a correção entrar, passam; aí se tira o `todo`. Um `todo` que passa sem correção avisa que a pendência fechou.
// Nenhum `todo` resta: A3, A5, A6, A7 e N3 fecharam em continuidade.js e seus testes valem sem `todo`.
// ---------------------------------------------------------------------------------------------------------------------------------

// Servidor de rascunhos que SEGURA as gravações (uma gravação "em voo") até o teste soltá-las: `liberar` entrega, `recusar` falha.
function segurar(rascunhos) {
  const base = rascunhos.responder, pendentes = [];
  rascunhos.segurando = false;
  rascunhos.responder = (op, dados) => {
    if (op !== 'rascunhos-salvar' || !rascunhos.segurando) return base(op, dados);
    return new Promise((ok, falha) => pendentes.push({
      liberar: () => { try { ok(base(op, dados)); } catch (erro) { falha(erro); } },
      recusar: mensagem => falha(new Error(mensagem))}));
  };
  return pendentes;
}
const tamanho = envio => Buffer.byteLength(JSON.stringify(envio.dados));

test('A3: enviar a pergunta com a gravação em voo descarta, ao chegar, o rascunho que ela criou', async () => {
  const rascunhos = servidorRascunhos(), pendentes = segurar(rascunhos);
  const t = await abrir({rascunhos});
  await t.escrever('Primeira versão');
  await t.avancar();
  rascunhos.segurando = true;
  await t.escrever('Segunda versão');
  await t.avancar();
  assert.equal(pendentes.length, 1, 'a segunda gravação está em voo');
  t.mesa.$('codex-form').requestSubmit();
  await t.mesa.esperar(16);
  assert.ok(t.mesa.chamadas.some(c => c.operacao === 'codex-perguntar'));
  rascunhos.segurando = false;
  pendentes[0].liberar();
  await t.mesa.esperar(16);
  assert.equal(rascunhos.telas.get('pergunta').descartado, true, 'a pergunta já enviada não fica aberta no servidor');
  assert.equal(t.local.getItem(PREFIXO + 'pergunta'), null);
});

test('A3 (fechada): se a gravação em voo FALHA depois do envio da pergunta, o rascunho anterior fica descartado', async () => {
    const rascunhos = servidorRascunhos(), pendentes = segurar(rascunhos);
    const t = await abrir({rascunhos});
    await t.escrever('Primeira versão');
    await t.avancar();
    rascunhos.segurando = true;
    await t.escrever('Segunda versão');
    await t.avancar();
    t.mesa.$('codex-form').requestSubmit();
    await t.mesa.esperar(16);
    pendentes[0].recusar('O servidor não respondeu.');
    await t.mesa.esperar(16);
    assert.equal(rascunhos.telas.get('pergunta').descartado, true, 'o rascunho da pergunta já enviada seria oferecido de novo');
  });

// A5 (QUAL-06; docs/design/componentes.md#rascunho-duas-abas): a mesma tela aberta em duas abas sem rede. Cada aba guarda a própria cópia (a última a digitar não
// sobrescreve a outra), as duas avisam, e ao voltar a rede, com cópias diferentes, o envio para e a pessoa escolhe com as duas versões à vista; a escolha vale para as duas.
// O navegador só avisa as OUTRAS abas de uma mudança no localStorage (evento `storage`): `memoria().paraJanela` faz o mesmo entre as janelas deste teste.
const texto2 = no => no.textContent.replace(/\s+/g, ' ').trim();
async function duasAbas({offline = {valor: true}, rascunhos = servidorRascunhos(), local = memoria()} = {}) {
  const a = await abrir({local, rascunhos, semRede: () => offline.valor}), b = await abrir({local, rascunhos, semRede: () => offline.valor});
  return {a, b, local, rascunhos, offline};
}
const aviso = aba => aba.mesa.doc.querySelector('.rascunho-aviso-abas');
const anuncio = aba => aba.mesa.doc.querySelector('.rascunho-anuncio');
const acao = (aba, escolha) => [...aba.oferta().querySelectorAll('button')].find(x => x.dataset.escolha === escolha);
const rascunhoPergunta = aba => aba.mesa.$('codex-pergunta').value;
// A escreve e falha ao enviar; B escreve; as duas passam pelo segundo envio sem rede: o bloco de escolha aparece nas duas.
async function chegarAoBloco({a, b}) {
  await a.escrever('Texto da aba A'); await a.avancar();
  await b.escrever('Texto da aba B'); await b.avancar();
  await a.escrever('Texto da aba A, mais'); await a.avancar();
  await b.avancar();
}

test('A5: duas abas sem rede não se sobrescrevem: cada uma guarda a sua cópia e as duas avisam, sem tirar o foco', async () => {
  const t = await duasAbas();
  await t.a.escrever('Texto da aba A'); await t.a.avancar();
  await t.b.escrever('Texto da aba B');
  const copias = [...t.local.dados.keys()].filter(k => k.startsWith(PREFIXO + 'pergunta#'));
  assert.equal(copias.length, 2, 'uma cópia por aba, além da compartilhada');
  assert.deepEqual(copias.map(k => JSON.parse(t.local.getItem(k)).conteudo.pergunta).sort(), ['Texto da aba A', 'Texto da aba B']);
  for (const aba of [t.a, t.b]) {
    assert.equal(aviso(aba).hidden, false, 'as duas abas avisam');
    assert.equal(aviso(aba).getAttribute('role'), 'status');
    assert.equal(texto2(aviso(aba)), 'Este rascunho também está aberto em outra aba. Sem conexão, cada aba guarda a sua cópia. Quando a conexão voltar, você escolhe qual fica.');
  }
  assert.equal(t.a.oferta().hidden, true, 'o aviso não é o bloco de escolha: sem ação');
  assert.equal(rascunhoPergunta(t.a), 'Texto da aba A'); assert.equal(rascunhoPergunta(t.b), 'Texto da aba B', 'cada aba segue com o seu texto');
  assert.deepEqual([t.a.mesa.erros, t.b.mesa.erros], [[], []]);
});

test('A5: com cópias iguais ou sem a outra aba editando nada aparece', async () => {
  const t = await duasAbas();
  await t.a.escrever('Mesmo texto'); await t.a.avancar();
  await t.b.escrever('Mesmo texto'); await t.b.avancar();
  assert.equal(aviso(t.a).hidden, true); assert.equal(aviso(t.b).hidden, true);
  await t.a.avancar(); await t.b.avancar();
  assert.equal(t.a.oferta().hidden, true); assert.equal(t.b.oferta().hidden, true);
  const sozinha = await abrir({semRede: () => true});
  await sozinha.escrever('Só eu'); await sozinha.avancar();
  assert.equal(aviso(sozinha).hidden, true);
});

test('A5: ao voltar a rede com cópias diferentes o envio para e o bloco mostra as duas versões, com três ações', async () => {
  const t = await duasAbas(); await chegarAoBloco(t);
  for (const [aba, minha, outra] of [[t.a, 'Texto da aba A, mais', 'Texto da aba B'], [t.b, 'Texto da aba B', 'Texto da aba A, mais']]) {
    assert.equal(aba.oferta().hidden, false, 'o bloco de escolha nas duas abas');
    const bloco = texto2(aba.oferta());
    assert.match(bloco, /^! Este rascunho mudou em duas abas enquanto você estava sem conexão\.Nada foi apagado\. Escolha o que fica\./);
    assert.match(bloco, /DESTA ABAEditado às \d{2}h\d{2}/); assert.match(bloco, /DA OUTRA ABAEditado às \d{2}h\d{2}/);
    assert.match(bloco, /mais recente/, 'o mais novo diz em texto');
    assert.ok(bloco.includes(minha) && bloco.includes(outra), 'as duas versões à vista');
    assert.deepEqual([...aba.oferta().querySelectorAll('button')].map(b => texto2(b)), ['Manter a desta aba', 'Usar a da outra aba', 'Manter as duas']);
    assert.match(bloco, /Enquanto você não escolhe, esta aba não salva no servidor\.$/);
    assert.equal(aviso(aba).hidden, true, 'o aviso vira o bloco');
    assert.equal(aba.estado().textContent === '', false);
  }
  assert.equal(t.rascunhos.telas.size, 0, 'nada foi ao servidor enquanto a pessoa não escolheu');
  t.a.mesa.$('codex-pergunta').dispatchEvent(new Evento('input', {bubbles: true}));
  await t.a.mesa.esperar(6);
  assert.match(texto2(t.a.estado()), /Escolha acima qual rascunho manter para continuar salvando\./);
});

test('A5: "Usar a da outra aba": esta aba recebe o texto da outra, salva, e a outra aba segue a escolha', async () => {
  const t = await duasAbas(); await chegarAoBloco(t);
  t.offline.valor = false;
  acao(t.a, 'outra').click(); await t.a.mesa.esperar(20);
  assert.equal(rascunhoPergunta(t.a), 'Texto da aba B');
  assert.equal(t.a.oferta().hidden, true);
  assert.equal(texto2(anuncio(t.a)), 'Rascunho da outra aba aplicado e salvo.');
  assert.equal(t.rascunhos.telas.get('pergunta').conteudo.pergunta, 'Texto da aba B', 'foi ao servidor');
  assert.equal(t.b.oferta().hidden, true, 'a outra aba fechou o bloco');
  assert.equal(rascunhoPergunta(t.b), 'Texto da aba B');
  assert.match(texto2(anuncio(t.b)), /^O rascunho foi resolvido na outra aba às \d{2}h\d{2}\.$/);
  assert.equal([...t.local.dados.keys()].filter(k => k.includes('#') && !k.endsWith('#resolvido')).length, 1, 'a cópia da outra aba saiu; fica a desta');
  assert.deepEqual([t.a.mesa.erros, t.b.mesa.erros], [[], []]);
});

test('A5: "Manter a desta aba": o texto desta aba fica e vai ao servidor; a outra aba recebe o mesmo', async () => {
  const t = await duasAbas(); await chegarAoBloco(t);
  t.offline.valor = false;
  acao(t.a, 'minha').click(); await t.a.mesa.esperar(20);
  assert.equal(rascunhoPergunta(t.a), 'Texto da aba A, mais');
  assert.equal(texto2(anuncio(t.a)), 'Rascunho desta aba mantido e salvo.');
  assert.equal(t.rascunhos.telas.get('pergunta').conteudo.pergunta, 'Texto da aba A, mais');
  assert.equal(rascunhoPergunta(t.b), 'Texto da aba A, mais'); assert.equal(t.b.oferta().hidden, true);
});

test('A5: "Manter as duas": o texto desta aba, a linha com a hora da outra e o texto dela', async () => {
  const t = await duasAbas(); await chegarAoBloco(t);
  t.offline.valor = false;
  acao(t.a, 'juntas').click(); await t.a.mesa.esperar(20);
  assert.match(rascunhoPergunta(t.a), /^Texto da aba A, mais\n\n— Da outra aba, editado às \d{2}h\d{2} —\nTexto da aba B$/);
  assert.equal(texto2(anuncio(t.a)), 'As duas versões ficaram no campo. Apague o que não quiser.');
  assert.equal(rascunhoPergunta(t.b), rascunhoPergunta(t.a), 'a outra aba fica com o mesmo texto');
  assert.equal(t.rascunhos.telas.get('pergunta').conteudo.pergunta, rascunhoPergunta(t.a));
});

test('A5: ainda sem conexão depois da escolha: a escolha fica guardada e a tela diz que vale quando a conexão voltar', async () => {
  const t = await duasAbas(); await chegarAoBloco(t);
  acao(t.a, 'outra').click(); await t.a.mesa.esperar(20);
  assert.equal(texto2(anuncio(t.a)), 'Ainda sem conexão. A sua escolha vale quando a conexão voltar.');
  assert.equal(rascunhoPergunta(t.a), 'Texto da aba B');
  assert.equal(t.rascunhos.telas.size, 0);
  t.offline.valor = false; t.a.mesa.janela.dispatchEvent(new Evento('online')); await t.a.mesa.esperar(20);
  assert.equal(t.rascunhos.telas.get('pergunta').conteudo.pergunta, 'Texto da aba B', 'quando a conexão volta, a escolha vai');
});

test('A5: esvaziar o campo nesta aba não apaga a cópia da outra; a cópia vazia diz "(vazio)" e não oferece "Manter as duas"', async () => {
  const t = await duasAbas();
  await t.a.escrever('Texto da aba A'); await t.a.avancar();
  await t.b.escrever('Texto da aba B'); await t.b.avancar();
  assert.equal(t.b.oferta().hidden, false, 'sem rede e com a outra aba diferente, o bloco já está à vista');
  await t.b.escrever('');
  assert.ok([...t.local.dados.keys()].some(k => k.includes('#') && JSON.parse(t.local.getItem(k)).conteudo.pergunta === 'Texto da aba A'), 'a cópia da aba A segue guardada');
  assert.equal(t.b.oferta().hidden, false, 'a outra aba tem texto que esta não tem: a pessoa escolhe');
  assert.match(texto2(t.b.oferta()), /DESTA ABA.*\(vazio\).*DA OUTRA ABA.*Texto da aba A/);
  assert.deepEqual([...t.b.oferta().querySelectorAll('button')].map(b => texto2(b)), ['Manter a desta aba', 'Usar a da outra aba']);
});

test('A5: a outra aba já fechada aparece como "DA OUTRA ABA (FECHADA)"', async () => {
  const t = await duasAbas();
  await t.b.escrever('Texto da aba B'); await t.b.avancar();
  await t.a.escrever('Texto da aba A'); await t.a.avancar();
  t.b.mesa.janela.dispatchEvent(new Evento('pagehide')); await t.b.mesa.esperar(10);
  await t.a.avancar();
  assert.match(texto2(t.a.oferta()), /DA OUTRA ABA \(FECHADA\)Editado às/);
});

test('A5: três abas: o bloco compara com a cópia mais recente, avisa das demais e cada escolha resolve um par', async () => {
  const offline = {valor: true}, local = memoria(), rascunhos = servidorRascunhos();
  const a = await abrir({local, rascunhos, semRede: () => offline.valor}), b = await abrir({local, rascunhos, semRede: () => offline.valor}), c = await abrir({local, rascunhos, semRede: () => offline.valor});
  await a.escrever('Texto A'); await a.avancar();
  await b.escrever('Texto B'); await b.avancar();
  await new Promise(r => setTimeout(r, 5));
  await c.escrever('Texto C'); await c.avancar();
  await a.escrever('Texto A'); await a.avancar();
  assert.equal(a.oferta().hidden, false);
  assert.match(texto2(a.oferta()), /Há mais 1 versão, de outra aba, editada às \d{2}h\d{2}\./);
  offline.valor = false;
  acao(a, 'minha').click(); await a.mesa.esperar(20);
  assert.equal(rascunhoPergunta(a), 'Texto A');
  assert.equal(a.oferta().hidden, false, 'o bloco volta com o próximo par');
  assert.doesNotMatch(texto2(a.oferta()), /Há mais/);
});

test('A5 em inglês: o aviso, o bloco, as ações e o anúncio', async () => {
  const local = memoria(), rascunhos = servidorRascunhos(), offline = {valor: true};
  const a = await abrir({local, rascunhos, idioma: 'en', semRede: () => offline.valor}), b = await abrir({local, rascunhos, idioma: 'en', semRede: () => offline.valor});
  await a.escrever('Text A'); await a.avancar();
  await b.escrever('Text B');
  assert.equal(texto2(aviso(a)), 'This draft is also open in another tab. While offline, each tab keeps its own copy. When the connection is back, you choose which one stays.');
  await b.avancar();
  const bloco = texto2(b.oferta());
  assert.match(bloco, /^! This draft changed in two tabs while you were offline\.Nothing was deleted\. Choose what stays\.THIS TAB/);
  assert.match(bloco, /OTHER TABEdited at \d{2}:\d{2}/); assert.match(bloco, /Until you choose, this tab does not save to the server\.$/);
  assert.deepEqual([...b.oferta().querySelectorAll('button')].map(x => texto2(x)), ['Keep this tab’s', 'Use the other tab’s', 'Keep both']);
  acao(b, 'juntas').click(); await b.mesa.esperar(20);
  assert.match(rascunhoPergunta(b), /^Text B\n\n— From the other tab, edited at \d{2}:\d{2} —\nText A$/);
  assert.equal(texto2(anuncio(b)), 'Still offline. Your choice applies when the connection is back.');
  assert.match(texto2(anuncio(a)), /^The draft was resolved in the other tab at \d{2}:\d{2}\.$/);
});

// B1 da Coruja sobre 97eca53: o navegador copia o sessionStorage quando a pessoa duplica a aba. O id da aba vivia ali; com o mesmo `vlado:aba` nas duas janelas e sem rede, a cópia de
// uma era trocada pela da outra e nenhuma avisava (e, se a outra fechasse antes de a rede voltar, o texto dela sumia sem escolha). Agora cada carga da página tem o seu id.
const copiasPorAba = local => [...local.dados.keys()].filter(k => k.startsWith(PREFIXO + 'pergunta#') && !k.endsWith('#resolvido'));

test('B1: a aba duplicada (sessionStorage copiado, mesmo vlado:aba) tem o seu id: duas cópias, as duas avisam, e o texto da que fecha antes da rede voltar não some', async () => {
  const offline = {valor: true}, local = memoria(), rascunhos = servidorRascunhos();
  const sessaoA = memoria({'vlado:aba': 'aba-copiada'}), sessaoB = memoria({'vlado:aba': 'aba-copiada'});   // o navegador copia o sessionStorage ao duplicar
  const a = await abrir({local, rascunhos, semRede: () => offline.valor, armazenamentoSessao: sessaoA}), b = await abrir({local, rascunhos, semRede: () => offline.valor, armazenamentoSessao: sessaoB});
  await a.escrever('Texto de A'); await a.avancar();
  await b.escrever('Texto de B');
  const copias = copiasPorAba(local);
  assert.equal(copias.length, 2, 'uma cópia por aba, não uma só');
  assert.ok(copias.every(k => !k.endsWith('#aba-copiada')), 'o id da aba não vem do sessionStorage copiado');
  assert.notEqual(sessaoA.getItem('vlado:aba'), sessaoB.getItem('vlado:aba'), 'cada janela guarda o seu id para a próxima carga');
  assert.deepEqual(copias.map(k => JSON.parse(local.getItem(k)).conteudo.pergunta).sort(), ['Texto de A', 'Texto de B']);
  for (const aba of [a, b]) { assert.equal(aviso(aba).hidden, false, 'as duas abas avisam'); assert.equal(rascunhoPergunta(aba), aba === a ? 'Texto de A' : 'Texto de B'); }
  // B fecha antes de a rede voltar: o texto dela fica guardado e A o mostra como "da outra aba (fechada)"
  b.mesa.janela.dispatchEvent(new Evento('pagehide')); await b.mesa.esperar(6);
  await a.escrever('Texto de A, mais'); await a.avancar();
  assert.equal(a.oferta().hidden, false); assert.match(texto2(a.oferta()), /DA OUTRA ABA \(FECHADA\)Editado às \d{2}h\d{2}Texto de B/);
  assert.deepEqual([a.mesa.erros, b.mesa.erros], [[], []]);
});

test('B1: três janelas com o mesmo sessionStorage copiado guardam três cópias', async () => {
  const local = memoria(), sessao = () => memoria({'vlado:aba': 'aba-copiada'});
  const a = await abrir({local, armazenamentoSessao: sessao()}), b = await abrir({local, armazenamentoSessao: sessao()}), c = await abrir({local, armazenamentoSessao: sessao()});
  for (const [aba, texto] of [[a, 'A'], [b, 'B'], [c, 'C']]) await aba.escrever(`Texto ${texto}`);
  assert.equal(copiasPorAba(local).length, 3, 'três janelas, três cópias');
});

test('recarregar a aba: o sessionStorage guarda só o id da carga anterior, e a cópia que a aba deixou sem enviar volta, mesmo com outra aba tendo escrito depois', async () => {
  const offline = {valor: true}, local = memoria(), rascunhos = servidorRascunhos(), sessaoA = memoria();
  const a = await abrir({local, rascunhos, semRede: () => offline.valor, armazenamentoSessao: sessaoA}), b = await abrir({local, rascunhos, semRede: () => offline.valor});
  const idDaCarga = sessaoA.getItem('vlado:aba'); assert.ok(idDaCarga, 'a carga deixa o seu id para a próxima');
  await a.escrever('Texto de A'); await a.avancar();
  await new Promise(r => setTimeout(r, 5));
  await b.escrever('Texto de B');                                   // a cópia compartilhada agora é a de B
  assert.equal(JSON.parse(local.getItem(PREFIXO + 'pergunta')).conteudo.pergunta, 'Texto de B');
  a.mesa.janela.dispatchEvent(new Evento('pagehide')); await a.mesa.esperar(6);
  const recarregada = await abrir({local, rascunhos, semRede: () => offline.valor, armazenamentoSessao: sessaoA});   // a mesma aba, outra carga: o sessionStorage é o dela
  assert.notEqual(sessaoA.getItem('vlado:aba'), idDaCarga, 'id novo a cada carga');
  assert.equal(recarregada.oferta().hidden, false, 'oferece o que a aba deixou');
  assert.match(texto2(recarregada.oferta()), /Há um rascunho de \d{2}:\d{2} que não foi enviado\. Restaurar\?/);
  recarregada.botao('Restaurar rascunho').click(); await recarregada.mesa.esperar(8);
  assert.equal(rascunhoPergunta(recarregada), 'Texto de A', 'o texto dela, não o da outra aba');
  assert.equal(copiasPorAba(local).filter(k => k.endsWith(`#${idDaCarga}`)).length, 0, 'a cópia da carga anterior foi consumida');
});

test('A5: enviar a pergunta apaga as cópias de todas as abas junto com o rascunho', async () => {
  const t = await duasAbas({offline: {valor: false}});
  await t.a.escrever('Pergunta que vai'); await t.a.avancar();
  await t.b.escrever('Outro texto');
  assert.ok([...t.local.dados.keys()].some(k => k.includes('#')));
  t.a.mesa.$('codex-form').requestSubmit(); await t.a.mesa.esperar(20);
  assert.equal([...t.local.dados.keys()].filter(k => k.startsWith(PREFIXO + 'pergunta')).length, 0, 'nada fica no navegador');
});

test('A6 (fechada): pagehide durante uma gravação em voo reenvia o texto novo com keepalive ao fim do voo', async () => {
    const rascunhos = servidorRascunhos(), pendentes = segurar(rascunhos);
    const t = await abrir({rascunhos});
    rascunhos.segurando = true;
    await t.escrever('Primeira versão');
    await t.avancar();
    assert.equal(pendentes.length, 1);
    await t.escrever('Segunda versão');
    t.mesa.janela.dispatchEvent(new Evento('pagehide'));
    await t.mesa.esperar(10);
    rascunhos.segurando = false;
    pendentes[0].liberar();
    await t.mesa.esperar(20);
    const reenviado = t.salvamentos().find(e => e.dados.conteudo.pergunta === 'Segunda versão');
    assert.ok(reenviado && reenviado.keepalive, 'o texto novo precisa sair na hora, com keepalive, e não esperar a pausa de 1,2 s');
  });

test('A7: o limite de keepalive conta bytes, não caracteres', async () => {
  const t = await abrir();
  await t.escrever('é'.repeat(35000));  // 35 mil caracteres, 70 mil bytes em UTF-8
  t.mesa.janela.dispatchEvent(new Evento('pagehide'));
  await t.mesa.esperar(10);
  assert.equal(t.salvamentos().length, 1);
  assert.equal(t.salvamentos()[0].keepalive, false, 'acima de ~60 KB o pedido vai sem keepalive (o navegador recusaria)');
  const b = await abrir();
  await b.escrever('é'.repeat(20000));  // 40 mil bytes: cabe
  b.mesa.janela.dispatchEvent(new Evento('pagehide'));
  await b.mesa.esperar(10);
  assert.equal(b.salvamentos()[0].keepalive, true);
});

test('A7 (fechada): a cota de keepalive é da página, não de cada controle', async () => {
    const t = await abrir();
    await t.escrever('a'.repeat(36000));
    const dialogo = t.mesa.$('diligencias-dialogo');
    dialogo.showModal();
    t.mesa.$('diligencias-acao').dispatchEvent(new Evento('focusin', {bubbles: true}));
    await t.mesa.esperar(6);
    t.mesa.$('diligencias-acao').value = 'b'.repeat(36000);
    t.mesa.$('diligencias-acao').dispatchEvent(new Evento('input', {bubbles: true}));
    await t.mesa.esperar(6);
    t.mesa.janela.dispatchEvent(new Evento('pagehide'));
    await t.mesa.esperar(10);
    const mantidos = t.salvamentos().filter(e => e.keepalive);
    assert.ok(mantidos.length >= 1, 'o teste precisa de ao menos um envio com keepalive');
    assert.ok(mantidos.reduce((soma, e) => soma + tamanho(e), 0) <= 65536, 'a soma dos corpos keepalive em curso passa dos 64 KB da página');
  });

test('N3 (fechada): o envio com keepalive que o servidor nunca responde acaba por prazo, com estado de erro', async () => {
    const rascunhos = servidorRascunhos();
    segurar(rascunhos);  // nunca solta
    const t = await abrir({rascunhos});
    rascunhos.segurando = true;
    await t.escrever('Texto que o servidor não responde');
    t.mesa.janela.dispatchEvent(new Evento('pagehide'));
    await t.mesa.esperar(10);
    assert.equal(t.estado().textContent, 'Salvando…');
    for (const item of t.relogio.splice(0)) item.funcao(...item.args);  // passa o tempo: todos os prazos vencem
    await t.mesa.esperar(20);
    assert.notEqual(t.estado().textContent, 'Salvando…', 'sem prazo, o aviso de "Salvando…" não sai e nada mais é enviado');
  });
