'use strict';
// Travas da conversa na tela (item 13; componentes.md#travas-conversa; interface/travas.js e codex.js). O servidor simulado responde na forma do contrato:
// `codex-perguntar` devolve {trava} no lugar da conversa, e o erro leva `codigo`. Dados sintéticos; sem modelo nem rede.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const PERGUNTA = 'Qual é a capital de um país?';
const TRAVA = (categoria = 'fora_do_escopo', extra = {}) => ({trava: {id: 'a'.repeat(32), categoria, camada: 'c', custo_brl: '0.00', abaixo_de_um_centavo: true,
  pode_enviar_mesmo_assim: categoria !== 'manipulacao', ...extra}});
const SEGUE = {conversa: 'chat1', estado: 'executando'};
const falha = (codigo, erro) => Object.assign(new Error(erro), {result: {estado: 'erro', erro, codigo}});
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();

// `respostas`: uma por chamada de codex-perguntar, na ordem (um Error é lançado; uma função é aguardada)
async function abrir(respostas, {idioma = 'pt', conversa = {estado: 'concluido'}, custos, eventos = [], consulta} = {}) {
  const fila = [...respostas];
  let aberta = false;   // o servidor só lista a conversa que a pergunta aceita abriu
  const m = criarMesa({idioma, armazenamento: {'vlado-idioma': idioma}, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa',
    api: async operacao => {
      if (operacao === 'codex-perguntar') { const r = fila.shift(); if (r instanceof Error) throw r; aberta ||= !!r?.conversa; return typeof r === 'function' ? r() : r; }
      if (operacao === 'codex-listar') return {conversas: aberta ? [{id: 'chat1', titulo: 'Conversa', estado: conversa.estado, rodadas: ['R001'], custos}] : []};
      if (operacao === 'codex-estimativa') return {estimativa: {minimo_brl: '0.90', maximo_brl: '1.40', tipo: 'pergunta'}, aviso: null};
      if (operacao === 'codex-eventos') return consulta ? consulta() : {conversa, eventos, cursor: eventos.length, acervos: {}};
      if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
      return {};
    }});
  const esperar = async () => { await new Promise(resolve => setTimeout(resolve, 60)); await m.esperar(12); };
  await new Promise(resolve => setTimeout(resolve, 200)); await esperar();
  const campo = m.$('codex-pergunta');
  const enviar = async (pergunta = PERGUNTA) => {
    if (pergunta !== null) { campo.value = pergunta; campo.dispatchEvent(new Evento('input', {bubbles: true})); }
    m.$('codex-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await esperar();
  };
  const bloco = () => m.$('codex-trava').firstChild;
  const botao = rotulo => [...m.$('codex-trava').querySelectorAll('button')].find(b => texto(b) === rotulo);
  const clicar = async b => { b.click(); await esperar(); };
  const pedidos = () => m.chamadas.filter(c => c.operacao === 'codex-perguntar').map(c => JSON.parse(JSON.stringify(c.dados)));
  return {m, campo, enviar, bloco, botao, clicar, pedidos, esperar};
}

test('fora do escopo: a pergunta fica no campo, nenhuma conversa abre, e o bloco acima do campo diz o que houve, o que fazer e um exemplo', async () => {
  const t = await abrir([TRAVA()]); await t.enviar();
  assert.deepEqual(t.m.erros, []);
  assert.equal(t.campo.value, PERGUNTA, 'a pergunta não se perde');
  assert.equal(t.m.chamadas.filter(c => c.operacao === 'codex-eventos').length, 0, 'não há conversa para acompanhar');
  const dito = texto(t.bloco());
  assert.match(dito, /Esta pergunta não é sobre os documentos da apuração/);
  assert.match(dito, /“Em que páginas os documentos citam o valor do aditivo\?”/);
  assert.match(dito, /A análise não começou\. Só a conferência da pergunta conta na cota: menos de R\$ 0,01\./);
  assert.match(dito, /Roda como uma pergunta normal e conta na sua cota: R\$ 0,90 a 1,40 estimados/);
  assert.match(dito, /nunca o texto delas/);
  assert.equal(t.bloco().getAttribute('role'), 'status');
  assert.ok(t.m.doc.activeElement === t.bloco().querySelector('.estado-titulo'), 'o foco vai ao título do bloco');
  assert.ok(t.campo.getAttribute('aria-describedby').split(' ').includes('codex-trava-bloco'));
  assert.equal(t.bloco().querySelector('details summary').textContent, 'O que a Mesa responde');
  await t.clicar(t.botao('Reformular'));
  assert.ok(t.m.doc.activeElement === t.campo, '"Reformular" leva ao campo');
  assert.ok(t.bloco(), 'e o bloco continua até a pessoa escrever');
  t.campo.value = `${PERGUNTA} E a data?`; t.campo.dispatchEvent(new Evento('input', {bubbles: true}));
  assert.ok(!t.bloco(), 'escrever tira o bloco');
  assert.equal(t.campo.getAttribute('aria-describedby'), 'codex-destino');
});

test('"Enviar mesmo assim" reenvia o mesmo pedido com o trava_id; aceita, a conversa abre e o campo se esvazia', async () => {
  const t = await abrir([TRAVA(), SEGUE]); await t.enviar();
  await t.clicar(t.botao('Enviar mesmo assim'));
  const [primeiro, segundo] = t.pedidos();
  assert.deepEqual(segundo, {...primeiro, trava_id: 'a'.repeat(32)});
  assert.ok(!('trava_id' in primeiro));
  assert.equal(t.campo.value, '');
  assert.ok(!t.bloco());
  assert.ok(t.m.chamadas.some(c => c.operacao === 'codex-eventos' && c.dados.conversa === 'chat1'));
});

test('manipulação: nunca há "Enviar mesmo assim", nem inativo, ainda que a resposta diga que pode', async () => {
  const t = await abrir([TRAVA('manipulacao', {pode_enviar_mesmo_assim: true})]); await t.enviar();
  assert.match(texto(t.bloco()), /A Mesa não pode fazer o que esta pergunta pede/);
  assert.match(texto(t.bloco()), /fale com o dono da redação/);
  assert.ok(!t.botao('Enviar mesmo assim'));
  assert.ok(t.botao('Reformular'));
  assert.doesNotMatch(texto(t.bloco()), /Roda como uma pergunta normal/);
});

test('uso da Mesa: ajuda estática no próprio bloco, sem "Reformular", com "Enviar mesmo assim" para quem perguntava aos documentos', async () => {
  const t = await abrir([TRAVA('uso_da_mesa')]); await t.enviar();
  assert.deepEqual([...t.bloco().querySelectorAll('summary')].map(texto), ['O que a Mesa responde', 'Como enviar documentos', 'Como conferir no original', 'Custo e cota']);
  assert.match(texto(t.bloco()), /Era sobre os documentos\?/);
  assert.ok(t.botao('Enviar mesmo assim'));
  assert.ok(!t.botao('Reformular'));
  assert.ok(!t.bloco().classList.contains('estado-aviso'), 'é ajuda, não aviso');
  assert.equal(t.pedidos().length, 1, 'a ajuda não chama nada');
});

test('a conferência falhou: a pergunta continua no campo, o erro é anunciado e "Tentar de novo" manda sem trava_id', async () => {
  const t = await abrir([falha('classificador_falhou', 'Não deu para conferir a pergunta. Ela não foi enviada e continua no campo. Tente de novo em instantes.'), SEGUE]);
  await t.enviar();
  assert.equal(t.campo.value, PERGUNTA);
  assert.equal(t.bloco().getAttribute('role'), 'alert');
  assert.match(texto(t.bloco()), /Não deu para conferir a pergunta/);
  assert.doesNotMatch(texto(t.bloco()), /Nada foi cobrado/, 'a resposta fora das categorias é cobrada: a tela não afirma o contrário');
  assert.ok(t.m.$('codex-erro').hidden);
  await t.clicar(t.botao('Tentar de novo'));
  assert.equal(t.pedidos().length, 2);
  assert.ok(!('trava_id' in t.pedidos()[1]));
  assert.ok(!t.bloco());
});

test('"Enviar mesmo assim" recusado: trava vencida tira o bloco; outra recusa o mantém, com o botão de volta; a pergunta fica nos dois', async () => {
  const vencida = 'Este "Enviar mesmo assim" não vale mais (passou o prazo, já foi usado ou a pergunta mudou). Envie a pergunta de novo.';
  const t = await abrir([TRAVA(), falha('cota_diaria_esgotada', 'Limite diário de 5 perguntas.'), falha('trava_invalida', vencida)]); await t.enviar();
  await t.clicar(t.botao('Enviar mesmo assim'));
  assert.ok(t.bloco());
  assert.ok(!t.botao('Enviar mesmo assim').disabled);
  assert.match(t.m.$('codex-erro').textContent, /Limite diário/);
  await t.clicar(t.botao('Enviar mesmo assim'));
  assert.ok(!t.bloco());
  assert.match(t.m.$('codex-erro').textContent, /não vale mais/);
  assert.equal(t.campo.value, PERGUNTA);
});

test('enquanto o servidor confere, o botão diz "Conferindo a pergunta…"; "Nova conversa" tira o bloco', async () => {
  let soltar; const espera = new Promise(resolve => { soltar = resolve; });
  const t = await abrir([() => espera]); await t.enviar();
  assert.equal(texto(t.m.$('codex-enviar')), 'Conferindo a pergunta…');
  assert.ok(t.m.$('codex-enviar').disabled);
  soltar(TRAVA()); await t.esperar();
  assert.equal(texto(t.m.$('codex-enviar')), 'Enviar pergunta');
  t.m.$('codex-nova').click(); await t.esperar();
  assert.ok(!t.bloco());
});

test('a análise enviada depois do aviso leva a marca na linha de execução', async () => {
  const conversa = {estado: 'concluido', rodada: 'R001'}, custos = {R001: {custo_brl: '1.10', abaixo_de_um_centavo: false, estado: 'concluido', enviada_apos_trava: true}};
  const t = await abrir([TRAVA(), SEGUE], {conversa, custos}); await t.enviar();
  await t.clicar(t.botao('Enviar mesmo assim')); await t.esperar();
  assert.equal(texto(t.m.$('codex-custo-final')), 'Custo desta análise: R$ 1,10 · enviada depois do aviso de escopo');
  assert.match(texto(t.m.$('codex-conversa')), /R\$ 1,10 · enviada depois do aviso de escopo/, 'e na lista de conversas');
});

test('conferência sem custo ("0.00" sem a marca): a frase do valor sai', async () => {
  const t = await abrir([TRAVA('fora_do_escopo', {abaixo_de_um_centavo: false})]); await t.enviar();
  assert.match(texto(t.bloco()), /A análise não começou\./);
  assert.doesNotMatch(texto(t.bloco()), /conta na cota: |R\$ 0,00/);
});

test('em inglês, o bloco sai todo no dicionário', async () => {
  const t = await abrir([TRAVA()], {idioma: 'en'}); await t.enviar('What is the capital of a country?');
  const dito = texto(t.bloco());
  assert.match(dito, /This question is not about the investigation's documents/);
  assert.match(dito, /Send anyway/);
  assert.match(dito, /counts against your quota: R\$ 0,90 to 1,40 estimated/);
  assert.doesNotMatch(dito, /[ãçõ]/, 'nada em português');
});

// ---------- camada e (item 13): a saída retida e a recusa do provedor (contrato fixo do Trilho, travas-conversa 4312f72) ----------
const ETAPAS = {etapas: ['inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese'], aceitas: ['inventario', 'plano'], proxima: 'busca'};
const parada = (situacao, extra = {}) => ({estado: 'erro', situacao: {mensagem: 'Mensagem do servidor, que a tela não repete.', ...situacao}, retomavel: false, rodada: 'R001', pergunta_atual: PERGUNTA, progresso: ETAPAS, ...extra});
const RECUSA = {codigo: 'recusa_do_provedor', causa: 'recusa', camada: 'e', provedor: 'anthropic', modelo: 'claude-haiku-5-5', motivo: 'cyber'};
const CUSTO = estado => ({R001: {custo_brl: '0.32', abaixo_de_um_centavo: false, estado, etapa: 3, etapas: 6}});
const blocoDaSaida = t => t.m.$('codex-execucao-saida');

test('recusa do provedor: o bloco no lugar do progresso, o gasto, os detalhes, sem "Retomar"; "Reformular" devolve a pergunta ao campo', async () => {
  const t = await abrir([SEGUE], {conversa: parada(RECUSA), custos: CUSTO('recusa_do_provedor')}); await t.enviar();
  assert.deepEqual(t.m.erros, []);
  const dito = texto(blocoDaSaida(t));
  assert.match(dito, /O provedor de IA recusou responder.*A pergunta e as etapas concluídas estão guardadas na análise\. Conta na cota o que foi gasto até a recusa: R\$ 0,32\..*Reformule dizendo o que procura/);
  assert.equal(texto(blocoDaSaida(t).querySelector('code')), 'Provedor: Anthropic · Modelo: claude-haiku-5-5 · Motivo informado pelo provedor: cyber');
  assert.equal(t.m.$('codex-execucao-mensagem').hidden, true, 'a mensagem do servidor não se repete');
  assert.equal(texto(t.m.$('codex-execucao-selo')), 'Recusada pelo provedor');
  assert.equal(texto(t.m.$('codex-status')), 'Recusada pelo provedor');
  assert.equal(t.m.$('codex-execucao-etapas').hidden, true, 'sem o progresso');
  assert.equal(t.m.$('codex-retomar').hidden, true);
  assert.equal(texto(t.m.$('codex-execucao-gasto')), 'Parou na etapa 3 de 6: o provedor recusou · R$ 0,32 até aqui');
  assert.equal(t.campo.value, '');
  const antes = blocoDaSaida(t).firstChild;
  await t.clicar([...blocoDaSaida(t).querySelectorAll('button')].find(b => texto(b) === 'Reformular'));
  assert.equal(t.campo.value, PERGUNTA); assert.ok(t.m.doc.activeElement === t.campo);
  assert.ok(blocoDaSaida(t).firstChild === antes, 'o mesmo estado não redesenha o bloco (nem o anuncia de novo)');
  t.campo.value = 'Outra pergunta, já escrita'; t.campo.dispatchEvent(new Evento('input', {bubbles: true}));
  await t.clicar([...blocoDaSaida(t).querySelectorAll('button')].find(b => texto(b) === 'Reformular'));
  assert.equal(t.campo.value, 'Outra pergunta, já escrita', 'o que a pessoa escreveu fica');
  assert.match(texto(t.m.$('codex-anuncio')), /O campo já tinha um texto, que foi mantido/);
  t.m.$('codex-nova').click(); await t.esperar();
  assert.equal(blocoDaSaida(t).hidden, true); assert.equal(blocoDaSaida(t).firstChild, null);
});

test('saída retida: o parcial mostrado em pedaços sai da tela, a resposta já conferida fica, e o bloco não repete o trecho', async () => {
  const eventos = [{tipo: 'pergunta', dados: {texto: PERGUNTA}}, {tipo: 'escopo', dados: {caso: 'alfa', rodada: 'R001', corpus_id: 'c1'}},
    {tipo: 'delta', dados: {item: 'a', texto: 'Inventário em pedaços', rodada: 'R001'}}, {tipo: 'resposta', dados: {item: 'a', texto: 'Inventário conferido e inteiro.', rodada: 'R001', fase: ''}},
    {tipo: 'delta', dados: {item: 'b', texto: 'COMECO-DO-QUE-FOI-RETIDO ', rodada: 'R001'}},
    {tipo: 'estado', dados: {estado: 'erro', situacao: 'retida', causa: 'retida', camada: 'e', retomavel: false}}];
  const t = await abrir([SEGUE], {conversa: parada({codigo: 'retida', causa: 'retida', camada: 'e'}), custos: CUSTO('retida'), eventos}); await t.enviar();
  assert.deepEqual(t.m.erros, []);
  const mensagens = texto(t.m.$('codex-mensagens'));
  assert.match(mensagens, /Inventário conferido e inteiro\./); assert.doesNotMatch(mensagens, /COMECO-DO-QUE-FOI-RETIDO/);
  assert.match(texto(blocoDaSaida(t)), /A resposta foi retida antes de aparecer.*sem alteração, como toda geração\. Conta na cota o que foi gasto: R\$ 0,32\..*Faça a pergunta de novo, de outro jeito\./);
  assert.match(texto(blocoDaSaida(t).querySelector('code')), /camada e/);
  assert.equal(texto(t.m.$('codex-execucao-selo')), 'Resposta retida');
  assert.equal(texto(t.m.$('codex-execucao-gasto')), 'Parou na etapa 3 de 6 · R$ 0,32 até aqui');
  assert.equal(t.m.$('codex-retomar').hidden, true);
});

test('mensagem descartada: o cartão com os pedaços já mostrados sai da tela, os outros ficam e a rodada segue; sem cartão, o sinal não faz nada', async () => {
  const delta = (item, texto) => ({tipo: 'delta', dados: {item, texto, rodada: 'R001'}});
  const descartada = item => ({tipo: 'mensagem_descartada', dados: {item, rodada: 'R001'}});
  let sinal; const chegou = new Promise(resolve => { sinal = resolve; });
  const lotes = [
    {conversa: {estado: 'executando'}, eventos: [{tipo: 'pergunta', dados: {texto: PERGUNTA}}, {tipo: 'escopo', dados: {caso: 'alfa', rodada: 'R001', corpus_id: 'c1'}},
      {tipo: 'resposta', dados: {item: 'a', texto: 'Inventário conferido e inteiro.', rodada: 'R001', fase: ''}}, delta('b', 'Vou citar cada afirmação com '), delta('c', 'Leitura em andamento. ')]},
    chegou.then(() => ({conversa: {estado: 'concluido'}, eventos: [descartada('b'), descartada('nunca-saiu'), delta('c', 'Segue a leitura.')]})),
  ];
  let feitas = 0;
  const t = await abrir([SEGUE], {consulta: async () => ({cursor: feitas + 1, acervos: {}, ...(await (lotes[feitas++] || {conversa: {estado: 'concluido'}, eventos: []}))})});
  await t.enviar();
  const mensagens = () => texto(t.m.$('codex-mensagens'));
  const cartoes = () => t.m.$('codex-mensagens').querySelectorAll('article.panel').length;
  assert.match(mensagens(), /Vou citar cada afirmação com/, 'os pedaços já tinham saído');
  assert.equal(cartoes(), 3);
  const cartaoB = [...t.m.$('codex-mensagens').querySelectorAll('article.panel')].find(c => /Vou citar/.test(texto(c)));
  cartaoB.querySelector('summary').focus();
  sinal(); await t.esperar();
  assert.equal(t.m.doc.activeElement?.getAttribute('aria-label'), 'Atualizações de andamento da IA', 'o foco que estava no cartão não se perde');
  assert.deepEqual(t.m.erros, []);
  assert.doesNotMatch(mensagens(), /Vou citar cada afirmação com/);
  assert.equal(cartoes(), 2, 'sai só o cartão desse item');
  assert.match(mensagens(), /Inventário conferido e inteiro\./);
  assert.match(mensagens(), /Leitura em andamento\. Segue a leitura\./);
  assert.equal(blocoDaSaida(t).hidden, true, 'a rodada segue: nada de bloco de saída retida');
});

test('filtro de conteúdo, sem motivo (convidado) e sem valor: a frase do gasto sai e os detalhes dizem só o que veio; em inglês, no dicionário', async () => {
  const t = await abrir([SEGUE], {idioma: 'en', conversa: parada({codigo: 'recusa_do_provedor', causa: 'filtro', camada: 'e', provedor: 'openai'})}); await t.enviar('What do the documents say?');
  const dito = texto(blocoDaSaida(t));
  assert.match(dito, /The AI provider declined to answer.*The question and the completed stages are saved in the analysis\..*Rephrase by saying/);
  assert.doesNotMatch(dito, /counts against your quota/);
  assert.equal(texto(blocoDaSaida(t).querySelector('code')), 'Provider content filter · Provider: OpenAI');
  assert.equal(texto(t.m.$('codex-execucao-selo')), 'Declined by the provider');
});
