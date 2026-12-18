'use strict';
// «Apurações e lixeira» lista todas as apurações da conta (campanha de testes reais, 18/12). Sem uma apuração escolhida no topo a tela mostrava só o título e a lixeira, como se a conta não
// tivesse apuração (o seletor da própria tela fica escondido: o do topo é o que vale), embora existissem sete. O servidor (gerenciar-listar) sempre respondeu a lista inteira; a tela é que a
// escondia. Agora a lista está à vista, «Escolher» faz o mesmo que o seletor do topo, e a apuração escolhida abre logo abaixo, com as conversas e as análises dela. DOM sintético (dom_minimo).
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R001', geracoes: []}, {id: 'R002', geracoes: []}]};
const BETA = {id: 'beta', titulo: 'Pauta Beta', rodadas: []};
const GAMA = {id: 'gama', titulo: 'Pauta Gama', rodadas: [{id: 'R001', geracoes: []}]};

function abrir({casos = [ALFA, BETA, GAMA], caso = '', idioma = 'pt', lixeira = [], conversas = []} = {}) {
  const listagens = [];
  const mesa = criarMesa({catalogo: casos, idioma, armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {},
    url: `http://127.0.0.1:8765/?area=gerenciar${caso ? `&caso=${caso}` : ''}`,
    api: (operacao, dados) => {
      if (operacao === 'gerenciar-listar') { listagens.push(dados); return {casos: structuredClone(casos), conversas: structuredClone(conversas), lixeira: structuredClone(lixeira)}; }
      if (operacao === 'inventario') return {caso_id: dados?.caso, corpus_id: 'c1', documentos: [], total_documentos: 0};
      if (operacao === 'codex-listar') return {conversas: []};
      return {};
    }});
  return {mesa, listagens};
}
const linhas = mesa => [...mesa.$('gerenciar-apuracoes').querySelectorAll('li')];
const titulo = linha => linha.querySelector('h4').firstChild.textContent;
const escolher = linha => [...linha.querySelectorAll('button')].find(b => b.textContent === 'Escolher' || b.textContent === 'Choose');

test('sem apuração escolhida no topo a tela lista todas as da conta, cada uma com «Escolher», e nada abre embaixo', async () => {
  const {mesa, listagens} = abrir();
  await mesa.esperar(14);
  assert.deepEqual(mesa.erros, []);
  assert.equal(mesa.avaliar('window.contextoCaso()'), '', 'nenhuma apuração escolhida');
  assert.deepEqual(listagens, [{caso: null}], 'o servidor foi perguntado sem apuração e respondeu a lista inteira');
  assert.deepEqual(linhas(mesa).map(titulo), ['Pauta Alfa', 'Pauta Beta', 'Pauta Gama']);
  assert.equal(linhas(mesa).every(l => !!escolher(l)), true, 'todas podem ser escolhidas');
  assert.equal(linhas(mesa).some(l => l.getAttribute('aria-current') === 'true'), false);
  assert.equal(mesa.$('gerenciar-selecao').hidden, true, 'sem escolha, não há conversas nem análises a mostrar');
  // a contagem usa o termo do produto, «análise» (docs/design/componentes.md#vocabulario: «rodada» nunca na tela), com o singular
  assert.deepEqual(linhas(mesa).map(l => l.querySelector('p').textContent), ['2 análises', '0 análises', '1 análise']);
  assert.doesNotMatch(mesa.$('gerenciar-apuracoes').textContent, /rodada/i);
  assert.equal(mesa.$('gerenciar-apuracoes-titulo').textContent, 'Suas apurações');
  assert.equal(mesa.$('gerenciar-apuracoes').getAttribute('aria-labelledby'), 'gerenciar-apuracoes-titulo');
});

test('«Escolher» faz o que o seletor do topo faz: a apuração passa a valer e abre logo abaixo, e a lista a marca como a em uso', async () => {
  const {mesa, listagens} = abrir();
  await mesa.esperar(14);
  escolher(linhas(mesa)[2]).click();
  await mesa.esperar(14);
  assert.equal(mesa.avaliar('window.contextoCaso()'), 'gama', 'o contexto do topo passou a ser a escolhida');
  assert.equal(mesa.$('contexto-caso').value, 'gama');
  assert.equal(listagens.at(-1).caso, 'gama', 'a lista foi relida para a escolhida');
  assert.equal(mesa.$('gerenciar-selecao').hidden, false); assert.equal(mesa.$('gerenciar-nome').textContent, 'Pauta Gama');
  const gama = linhas(mesa)[2];
  assert.equal(gama.getAttribute('aria-current'), 'true'); assert.match(gama.querySelector('h4').textContent, /Pauta Gama.*Em uso agora/);
  assert.equal(escolher(gama), undefined, 'a que está em uso não oferece «Escolher»');
  assert.equal(escolher(linhas(mesa)[0]) !== undefined && escolher(linhas(mesa)[1]) !== undefined, true, 'as outras continuam à escolha');
  assert.deepEqual(mesa.erros, []);
});

test('com uma apuração já escolhida a lista traz todas, marca a em uso e o detalhe dela abre abaixo', async () => {
  const {mesa} = abrir({caso: 'beta'});
  await mesa.esperar(14);
  assert.deepEqual(linhas(mesa).map(titulo), ['Pauta Alfa', 'Pauta Beta', 'Pauta Gama']);
  assert.deepEqual(linhas(mesa).map(l => l.getAttribute('aria-current') === 'true'), [false, true, false]);
  assert.equal(mesa.$('gerenciar-selecao').hidden, false); assert.equal(mesa.$('gerenciar-nome').textContent, 'Pauta Beta');
});

test('conta sem nenhuma apuração: a lista diz isso e aponta onde começar uma', async () => {
  const {mesa} = abrir({casos: []});
  await mesa.esperar(14);
  assert.deepEqual(linhas(mesa).map(l => l.textContent), ['Nenhuma apuração nesta conta. Comece uma em «Nova apuração», na Visão geral.']);
  assert.equal(linhas(mesa)[0].classList.contains('manage-empty'), true);
});

test('trocar o idioma refaz a lista no idioma novo; com uma resposta incompleta do servidor a troca não lança erro', async () => {
  const {mesa} = abrir({caso: 'alfa'});
  await mesa.esperar(14);
  assert.equal(escolher(linhas(mesa)[1]).textContent, 'Escolher');
  await mesa.avaliar("window.I18N.definir('en')"); await mesa.esperar(10);
  assert.equal(escolher(linhas(mesa)[1]).textContent, 'Choose', 'a lista já desenhada passa para o inglês');
  assert.match(linhas(mesa)[0].querySelector('h4').textContent, /In use now/);
  await mesa.avaliar("window.I18N.definir('pt')"); await mesa.esperar(10);
  assert.equal(escolher(linhas(mesa)[1]).textContent, 'Escolher', 'e volta para o português');
  assert.deepEqual(mesa.erros, []);
  // o servidor respondeu sem a lista (resposta incompleta): a troca de idioma não derruba a tela
  const incompleta = criarMesa({catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=gerenciar&caso=alfa', api: operacao => (operacao === 'inventario' ? {caso_id: 'alfa', documentos: [], total_documentos: 0} : operacao === 'codex-listar' ? {conversas: []} : {})});
  await incompleta.esperar(14);
  await incompleta.avaliar("window.I18N.definir('en')"); await incompleta.esperar(10);
  assert.deepEqual(incompleta.erros, []);
});

test('em inglês: título, ajuda, «Choose», «In use now» e a conta sem apuração', async () => {
  const {mesa} = abrir({idioma: 'en', caso: 'alfa'});
  await mesa.esperar(14);
  assert.equal(mesa.$('gerenciar-apuracoes-titulo').textContent, 'Your investigations');
  assert.match(mesa.$('area-gerenciar').textContent, /Choose an investigation to see its conversations and analyses and to delete it\./);
  assert.match(linhas(mesa)[0].querySelector('h4').textContent, /In use now/);
  assert.equal(escolher(linhas(mesa)[1]).textContent, 'Choose');
  // o que a tela escreve por código (aqui, a contagem) é traduzido pelo observador do navegador; no DOM de teste, à mão
  mesa.janela.I18N.aplicar(mesa.$('gerenciar-apuracoes'));
  assert.deepEqual(linhas(mesa).map(l => l.querySelector('p').textContent), ['2 analyses', '0 analyses', '1 analysis']);
  const vazia = abrir({idioma: 'en', casos: []});
  await vazia.mesa.esperar(14);
  assert.equal(linhas(vazia.mesa)[0].textContent, 'No investigations in this account. Start one with “New investigation”, on the Overview.');
});

// As duas linhas que ainda diziam «rodadas», sem inglês: o resumo da apuração escolhida («N conversas · N análises») e a linha de cada conversa («N análises · Análise em andamento»).
// «análise» é o termo do produto (docs/design/componentes.md#vocabulario: «rodada» e «execução» nunca na tela). A tela as escreve por código; o inglês vem de padrões compostos, um por singular e plural.
const conversa = (id, titulo, rodadas, estado = 'concluida') => ({id, titulo, estado, rodadas});
const resumoDe = mesa => mesa.$('gerenciar-resumo').textContent;
const linhasDeConversas = mesa => [...mesa.$('gerenciar-conversas').querySelectorAll('li')].map(l => l.querySelector('p').textContent);
// cinco análises repartidas entre quatro conversas: uma parada com duas, uma lendo com uma, uma vazia e uma esperando a aprovação com duas
const DELTA = {id: 'delta', titulo: 'Pauta Delta', rodadas: ['R001', 'R002', 'R003', 'R004', 'R005'].map(id => ({id, geracoes: []}))};
const CONVERSAS_DELTA = [conversa('C001', 'Conversa parada', ['R001', 'R002']), conversa('C002', 'Conversa lendo', ['R003'], 'executando'),
  conversa('C003', 'Conversa vazia', []), conversa('C004', 'Conversa esperando', ['R004', 'R005'], 'aguardando_aprovacao')];

test('o resumo da apuração escolhida e a linha de cada conversa dizem «análises» e, com a análise em curso, «Análise em andamento» (nunca «rodada» nem «execução»)', async () => {
  const {mesa} = abrir({casos: [DELTA], caso: 'delta', conversas: CONVERSAS_DELTA});
  await mesa.esperar(14);
  assert.deepEqual(mesa.erros, []);
  assert.equal(resumoDe(mesa), '4 conversas · 5 análises');
  assert.deepEqual(linhasDeConversas(mesa), ['2 análises', '1 análise · Análise em andamento', '0 análises', '2 análises · Análise em andamento'],
    'a contagem de cada conversa, com o singular, e o aviso só nas que estão em curso (executando, aguardando a aprovação…)');
  assert.doesNotMatch([resumoDe(mesa), ...linhasDeConversas(mesa)].join(' | '), /rodada|execu/i, 'o vocabulário do produto: «análise»');
});

test('o resumo acerta o singular dos dois lados («1 conversa · 1 análise», «1 conversa · 2 análises», «2 conversas · 1 análise», «0 conversas · 0 análises») em português e em inglês', async () => {
  const analises = ids => ids.map(id => ({id, geracoes: []}));
  const combinacoes = [
    [[], [], '0 conversas · 0 análises', '0 conversations · 0 analyses'],
    [['R001'], [conversa('C001', 'Única', ['R001'])], '1 conversa · 1 análise', '1 conversation · 1 analysis'],
    [['R001', 'R002'], [conversa('C001', 'Única', ['R001', 'R002'])], '1 conversa · 2 análises', '1 conversation · 2 analyses'],
    [['R001'], [conversa('C001', 'Primeira', ['R001']), conversa('C002', 'Segunda', [])], '2 conversas · 1 análise', '2 conversations · 1 analysis'],
  ];
  for (const [rodadas, conversas, pt, en] of combinacoes) {
    const {mesa} = abrir({casos: [{id: 'eps', titulo: 'Pauta Épsilon', rodadas: analises(rodadas)}], caso: 'eps', conversas});
    await mesa.esperar(14);
    assert.equal(resumoDe(mesa), pt);
    await mesa.avaliar("window.I18N.definir('en')"); await mesa.esperar(10);
    // a troca de idioma redesenha a tela com o texto em português (o que ela escreve por código); o observador do navegador o traduz, e no DOM de teste a tradução é aplicada à mão
    mesa.janela.I18N.aplicar(mesa.$('gerenciar-selecao'));
    assert.equal(resumoDe(mesa), en, `«${pt}» em inglês`);
    await mesa.avaliar("window.I18N.definir('pt')"); await mesa.esperar(10);
    assert.equal(resumoDe(mesa), pt, 'e volta para o português');
    assert.deepEqual(mesa.erros, []);
  }
});

test('em inglês, a linha de cada conversa traz «analyses» e «Analysis in progress»', async () => {
  const {mesa} = abrir({casos: [DELTA], caso: 'delta', conversas: CONVERSAS_DELTA, idioma: 'en'});
  await mesa.esperar(14);
  // o que a tela escreve por código é traduzido pelo observador do navegador; no DOM de teste, à mão
  mesa.janela.I18N.aplicar(mesa.$('gerenciar-selecao'));
  assert.equal(resumoDe(mesa), '4 conversations · 5 analyses');
  assert.deepEqual(linhasDeConversas(mesa), ['2 analyses', '1 analysis · Analysis in progress', '0 analyses', '2 analyses · Analysis in progress']);
  assert.doesNotMatch([resumoDe(mesa), ...linhasDeConversas(mesa)].join(' | '), /rodada|execu|análise|conversa\b/i, 'nada ficou em português');
  assert.deepEqual(mesa.erros, []);
});

// A dica do botão «Excluir apuração» bloqueado: dizia «Aguarde o encerramento das execuções deste caso.» («execuções» e «caso» fora do vocabulário) e não tinha inglês.
test('com uma análise em curso, «Excluir apuração» fica bloqueado e a dica diz «Aguarde o fim das análises em andamento desta apuração.», também em inglês; sem análise em curso, não há dica', async () => {
  const botao = mesa => mesa.$('gerenciar-excluir-caso');
  const curso = abrir({casos: [DELTA], caso: 'delta', conversas: CONVERSAS_DELTA}).mesa;   // «Conversa lendo» está executando
  await curso.esperar(14);
  assert.equal(botao(curso).dataset.blocked, 'true');
  assert.equal(botao(curso).title, 'Aguarde o fim das análises em andamento desta apuração.');
  assert.doesNotMatch(botao(curso).title, /execu|caso/i, 'o vocabulário do produto: «análise» e «apuração»');
  await curso.avaliar("window.I18N.definir('en')"); await curso.esperar(10);
  // a troca de idioma redesenha a tela com o texto em português; o observador do navegador traduz o atributo, e no DOM de teste a tradução é aplicada à mão
  curso.janela.I18N.aplicar(curso.$('gerenciar-selecao'));
  assert.equal(botao(curso).title, 'Wait for the analyses in progress in this investigation to finish.');
  assert.deepEqual(curso.erros, []);
  const parada = abrir({casos: [DELTA], caso: 'delta', conversas: CONVERSAS_DELTA.filter(c => c.estado === 'concluida')}).mesa;
  await parada.esperar(14);
  assert.equal(botao(parada).dataset.blocked, 'false', 'sem análise em curso, o botão está livre');
  assert.equal(botao(parada).title, '', 'e sem dica');
  assert.deepEqual(parada.erros, []);
});
