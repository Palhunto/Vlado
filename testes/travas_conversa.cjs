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
async function abrir(respostas, {idioma = 'pt', conversa = {estado: 'concluido'}, custos} = {}) {
  const fila = [...respostas];
  let aberta = false;   // o servidor só lista a conversa que a pergunta aceita abriu
  const m = criarMesa({idioma, armazenamento: {'vlado-idioma': idioma}, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa',
    api: async operacao => {
      if (operacao === 'codex-perguntar') { const r = fila.shift(); if (r instanceof Error) throw r; aberta ||= !!r?.conversa; return typeof r === 'function' ? r() : r; }
      if (operacao === 'codex-listar') return {conversas: aberta ? [{id: 'chat1', titulo: 'Conversa', estado: conversa.estado, rodadas: ['R001'], custos}] : []};
      if (operacao === 'codex-estimativa') return {estimativa: {minimo_brl: '0.90', maximo_brl: '1.40', tipo: 'pergunta'}, aviso: null};
      if (operacao === 'codex-eventos') return {conversa, eventos: [], cursor: 0, acervos: {}};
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
