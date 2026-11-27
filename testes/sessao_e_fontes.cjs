'use strict';
// Duas notas da Coruja sobre o quadro vazio e os botões de criar (interface/quadros.js, formularios.js, app.js):
// N1: com /api/sessao atrasado a Mesa tratava a capacidade como "sim" (Sessao.pode vale o papel até a sessão chegar), e um leitor via "Criar" e "Editar", que o servidor recusa.
//     Agora a tela espera: sem a sessão, nenhum botão de criar; ao chegar (evento sessao-pronta) os quadros abertos recarregam com o que a conta pode.
// N2: "Adicionar acontecimento" só aparecia com análise na apuração; uma apuração só com registros do caderno também tem de onde ligar evidência (o seletor busca nos dois).
// Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const VAZIOS = {
  'hipoteses-quadro': {caso: 'alpha', total: 0, divergentes: [], aviso: '', hipoteses: []},
  'linha-tempo-listar': {caso: 'alpha', total: 0, divergencias: [], fontes_indisponiveis: [], divergentes: [], tipos_data: {fato: 'Data do fato (ocorrência)'}, aviso: '', entradas: []},
  'sugestoes-listar': {caso: 'alpha', quadro: 'x', contagem: {}, sugestoes: []}};
function montar({rodadas = [{id: 'R001', geracoes: ['g1']}], caderno = {total: 0}} = {}) {
  const m = criarMesa({scripts: [...PILHA, 'quadros.js', 'sugestoes.js', 'formularios.js', 'analise.js', 'indicador_salvamento.js'], desktop: true,
    catalogo: [{id: 'alpha', titulo: 'Alfa', rodadas}],
    api: operacao => {
      if (operacao === 'caderno-listar') { if (caderno === 'falha') throw new Error('Sem permissão.'); return {caso: 'alpha', total: caderno.total, resultados: [], deslocamento: 0, proximo_deslocamento: null}; }
      return VAZIOS[operacao] ?? {};
    },
    preparar: janela => {
      const original = janela.fetch;
      janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => ({quadros_evidencia: true})} : original(rota, opcoes);
    }});
  m.avaliar('window.contextoCaso = () => "alpha";');
  return m;
}
const espera = async m => { await new Promise(r => setTimeout(r, 12)); await m.esperar(10); };
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
async function abrirAba(m, aba) { m.$('ver-quadros').click(); await espera(m); m.$(`quadros-aba-${aba}`).click(); await espera(m); }
const acoes = painel => [...painel.querySelectorAll('.estado-bloco .estado-acoes button')].map(texto);
const sessao = (m, {resolvida, pode}) => m.avaliar(`window.Sessao = {pode: () => ${pode}, resolvida: () => ${resolvida}, pronta: Promise.resolve()};`);

test('N1: com a sessão ainda a caminho, nenhum botão de criar; ao chegar a de um leitor, continuam sem; ao chegar a de quem edita, aparecem', async () => {
  const m = montar();
  sessao(m, {resolvida: false, pode: true});            // /api/sessao atrasado: pode() ainda vale o papel (sim)
  await abrirAba(m, 'hipoteses');
  assert.deepEqual(acoes(m.$('quadros-hipoteses')), ['Fazer uma pergunta'], 'sem a sessão, só a pergunta');
  sessao(m, {resolvida: true, pode: false});            // a sessão chega: leitor
  m.janela.dispatchEvent(new Evento('sessao-pronta')); await espera(m);
  assert.deepEqual(acoes(m.$('quadros-hipoteses')), ['Fazer uma pergunta'], 'o leitor não vê Criar');
  sessao(m, {resolvida: true, pode: true});             // outra sessão: quem edita
  m.janela.dispatchEvent(new Evento('sessao-pronta')); await espera(m);
  assert.deepEqual(acoes(m.$('quadros-hipoteses')), ['Criar a primeira hipótese', 'Fazer uma pergunta'], 'quem edita vê Criar, depois da sessão');
  assert.deepEqual(m.erros, []);
});

test('N1: a sessão real da Mesa informa quando chegou (Sessao.resolvida), e o modo local não espera por ela', async () => {
  const local = montar();
  assert.equal(local.avaliar('window.Sessao.resolvida()'), true, 'modo local: sem sessão a esperar');
  const hospedada = criarMesa({modo: 'piloto', scripts: [...PILHA], desktop: true, preparar: janela => { janela.fetch = () => new Promise(() => {}); }});
  assert.equal(hospedada.avaliar('window.Sessao.resolvida()'), false, 'modo hospedado: até /api/sessao responder');
});

test('N2: linha do tempo vazia numa apuração só com registros do caderno oferece "Adicionar acontecimento"', async () => {
  const m = montar({rodadas: [], caderno: {total: 3}}); await abrirAba(m, 'tempo');
  assert.deepEqual(acoes(m.$('quadros-tempo')), ['Adicionar acontecimento', 'Fazer uma pergunta']);
  assert.deepEqual(m.erros, []);
});

test('N2: sem análise e sem registros do caderno (ou sem poder lê-lo), continua só "Fazer uma pergunta"', async () => {
  const sem = montar({rodadas: [], caderno: {total: 0}}); await abrirAba(sem, 'tempo');
  assert.deepEqual(acoes(sem.$('quadros-tempo')), ['Fazer uma pergunta']);
  const falha = montar({rodadas: [], caderno: 'falha'}); await abrirAba(falha, 'tempo');
  assert.deepEqual(acoes(falha.$('quadros-tempo')), ['Fazer uma pergunta']);
});

test('N2: com análise, o caderno nem é consultado', async () => {
  const chamadas = [];
  const m = criarMesa({scripts: [...PILHA, 'quadros.js', 'sugestoes.js', 'formularios.js', 'analise.js', 'indicador_salvamento.js'], desktop: true,
    catalogo: [{id: 'alpha', titulo: 'Alfa', rodadas: [{id: 'R001', geracoes: ['g1']}]}],
    api: operacao => { chamadas.push(operacao); return VAZIOS[operacao] ?? {}; },
    preparar: janela => { const original = janela.fetch; janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => ({quadros_evidencia: true})} : original(rota, opcoes); }});
  m.avaliar('window.contextoCaso = () => "alpha";');
  await abrirAba(m, 'tempo');
  assert.deepEqual(acoes(m.$('quadros-tempo')), ['Adicionar acontecimento', 'Fazer uma pergunta']);
  assert.ok(!chamadas.includes('caderno-listar'));
});
