'use strict';
// A Início de uma apuração nova durante a leitura do primeiro lote (campanha de testes reais, 18/12). O cartão mostrava «0 documentos cadastrados» e «Nada pendente nesta apuração.», e a
// linha do alto «0 documentos», como fatos, quando o primeiro envio estava sendo lido. O servidor passou a dizer o que acontece (scripts/cadastrar_documentos.inventario_em_cadastro e
// scripts/continuidade._resumo_em_cadastro: `estado: em_cadastro` e a pendência `cadastro` em leitura), e a tela agora o diz: o que está em leitura, onde acompanhar e o que fazer. A frase de erro
// da apuração ainda em criação tem código (apuracao_em_cadastro) e tradução. Dados sintéticos; DOM sintético (dom_minimo), sem servidor.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ID = 'apuracao_' + '0123456789abcdef'.repeat(2), LOTE = '0'.repeat(32), TITULO = 'Apuração sintética nova';
const AVISO = 'Resumo dos registros da apuração; não confere conteúdo nem substitui a leitura dos originais.';
const QUADROS = ['hipoteses', 'diligencias', 'tabelas'].map(quadro => ({quadro, pendentes: 0, total: 0, erro: null, area: quadro === 'diligencias' ? 'diligencias' : 'apuracao'}));
const LAI = {quadro: 'lai', pendentes: 0, total: 0, erro: null, vencem: 0, vencidos: 0, ilegiveis: 0, area: 'diligencias'};
const BASE_RESUMO = {esquema: 1, caso: ID, titulo: TITULO, rodada: null, conversas_interrompidas: [], quadros: QUADROS, lai: LAI, rascunhos: [], aviso: AVISO};
// O que o servidor responde enquanto o primeiro lote é lido, e depois de publicado.
const INVENTARIO_LENDO = {caso_id: ID, titulo: TITULO, corpus_id: null, total_documentos: 0, documentos: [], recibos: [], limite_de_documentos: {usados: 0, limite: 20, restante: 20, de_onde: 'instalacao'},
  fontes_web: {modo: 'somente_documental', dominio_permitido: null}, capturas_web: 0, estado: 'em_cadastro', lotes_pendentes: [LOTE], origens_divergentes: [], origens_divergentes_sem_documento: false};
const RESUMO_LENDO = {...BASE_RESUMO, estado: 'em_cadastro', documentos: {cadastrados: 0, pendentes: []}, pendencias: [{tipo: 'cadastro', id: LOTE, motivo: 'em_leitura', area: 'documentos'}]};
const INVENTARIO_PRONTO = {...INVENTARIO_LENDO, corpus_id: `${ID}_v1`, total_documentos: 1, estado: 'cadastrado_aguardando_pergunta', lotes_pendentes: undefined,
  documentos: [{id: 'D001', nome_recebido: 'a.pdf', sha256: 'a'.repeat(64), paginas: 2, extracao: 'extraido'}]};
const RESUMO_PRONTO = {...BASE_RESUMO, documentos: {cadastrados: 1, pendentes: []}, pendencias: []};

async function abrir({inventario = INVENTARIO_LENDO, resumo = RESUMO_LENDO, idioma = 'pt'} = {}) {
  const mesa = criarMesa({desktop: true, modo: 'piloto', papel: 'admin', idioma, armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {},
    url: `http://127.0.0.1:8765/?caso=${ID}`, catalogo: [{id: ID, titulo: TITULO, rodadas: []}],
    api: operacao => ({inventario, 'continuidade-resumo': resumo, 'diligencias-listar': {resultados: []}}[operacao] || {}),
    preparar: janela => {
      const original = janela.fetch;
      janela.fetch = async (rota, opcoes) => (String(rota) === '/api/integracao' ? {ok: true, json: async () => ({continuidade_resumo: true})} : original(rota, opcoes));
    }});
  await mesa.esperar(26);
  if (idioma === 'en') mesa.janela.I18N.aplicar(mesa.$('mesa-retomada'));   // o texto escrito por código é traduzido pelo observador da página; aqui, na mão
  return mesa;
}
const cartao = mesa => mesa.$('mesa-retomada');
const coluna = (mesa, classe) => cartao(mesa).querySelector(`.${classe}`);
const botaoDaProximaAcao = mesa => cartao(mesa).querySelector('.mesa-resume-next button');
const itens = (mesa, classe) => [...coluna(mesa, classe).querySelectorAll('li')].map(li => li.textContent);

test('durante a leitura do primeiro lote o cartão da Início diz que o envio está em leitura, em vez de «0 documentos cadastrados» e «Nada pendente»', async () => {
  const mesa = await abrir();
  assert.deepEqual(mesa.erros, []);
  const texto = cartao(mesa).textContent;
  assert.match(texto, /Primeiro envio em leitura/, 'a linha do alto diz o que está acontecendo');
  assert.doesNotMatch(texto, /0 documentos/, 'zero documentos não é um fato enquanto o primeiro envio é lido');
  assert.match(texto, /Aguarde a leitura do primeiro envio: o recibo aparece em Documentos, e então você pode perguntar à IA\./);
  assert.doesNotMatch(texto, /Confira o recebimento dos documentos e faça sua primeira pergunta/);
  // o cartão de retomada: nada concluído, e o que está pendente é o envio em leitura, com o caminho para acompanhar
  assert.deepEqual(itens(mesa, 'mesa-resume-done'), ['Nada concluído ainda.']);
  assert.deepEqual(itens(mesa, 'mesa-resume-pending'), ['Primeiro envio em leitura: acompanhe em Documentos']);
  assert.doesNotMatch(texto, /documentos? cadastrados?/);
  assert.doesNotMatch(texto, /Nada pendente nesta apuração/);
  const link = coluna(mesa, 'mesa-resume-pending').querySelector('a');
  assert.match(link.getAttribute('href'), /area=documentos/, 'o link leva à Documentos, onde o envio mostra cada arquivo sendo lido');
  assert.equal(botaoDaProximaAcao(mesa).textContent, 'Acompanhar a leitura →', 'o botão acompanha a próxima ação, em vez de «Retomar trabalho» (a pergunta ainda não tem o que perguntar)');
});

test('o link do envio em leitura e o botão da próxima ação abrem a Documentos', async () => {
  const pelaLista = await abrir();
  coluna(pelaLista, 'mesa-resume-pending').querySelector('a').click();
  await pelaLista.esperar(8);
  assert.equal(pelaLista.avaliar('currentArea'), 'documentos');
  const peloBotao = await abrir();
  botaoDaProximaAcao(peloBotao).click();
  await peloBotao.esperar(8);
  assert.equal(peloBotao.avaliar('currentArea'), 'documentos');
});

test('publicado o lote, o cartão volta ao de sempre: documentos cadastrados e nada pendente', async () => {
  const mesa = await abrir({inventario: INVENTARIO_PRONTO, resumo: RESUMO_PRONTO});
  assert.deepEqual(mesa.erros, []);
  const texto = cartao(mesa).textContent;
  assert.match(texto, /1 documento · 0 análises/);
  assert.match(texto, /Confira o recebimento dos documentos e faça sua primeira pergunta\./);
  assert.equal(botaoDaProximaAcao(mesa).textContent, 'Retomar trabalho →', 'com o lote publicado o botão é o de sempre');
  botaoDaProximaAcao(mesa).click();
  await mesa.esperar(8);
  assert.equal(mesa.avaliar('currentArea'), 'codex', '«Retomar trabalho» leva à conversa');
  assert.deepEqual(itens(mesa, 'mesa-resume-done'), ['1 documento cadastrado']);
  assert.deepEqual(itens(mesa, 'mesa-resume-pending'), ['Nada pendente nesta apuração.']);
  assert.doesNotMatch(texto, /em leitura/);
});

test('em inglês, o cartão do lote publicado também sai em inglês, no singular e no plural', async () => {
  const um = await abrir({inventario: INVENTARIO_PRONTO, resumo: RESUMO_PRONTO, idioma: 'en'});
  assert.match(cartao(um).textContent, /1 document · 0 analyses/);
  assert.deepEqual(itens(um, 'mesa-resume-done'), ['1 document registered']);
  assert.deepEqual(itens(um, 'mesa-resume-pending'), ['Nothing pending in this investigation.']);
  const tres = await abrir({inventario: {...INVENTARIO_PRONTO, total_documentos: 3}, resumo: {...RESUMO_PRONTO, documentos: {cadastrados: 3, pendentes: []}}, idioma: 'en'});
  assert.match(cartao(tres).textContent, /3 documents · 0 analyses/);
  assert.deepEqual(itens(tres, 'mesa-resume-done'), ['3 documents registered']);
});

test('cada sinal do servidor basta: só a pendência de cadastro em leitura, sem o estado, também mostra o envio em leitura', async () => {
  const semEstado = {...RESUMO_LENDO}; delete semEstado.estado;
  const mesa = await abrir({resumo: semEstado});
  assert.deepEqual(itens(mesa, 'mesa-resume-done'), ['Nada concluído ainda.']);
  assert.deepEqual(itens(mesa, 'mesa-resume-pending'), ['Primeiro envio em leitura: acompanhe em Documentos']);
  const soEstado = await abrir({resumo: {...RESUMO_LENDO, pendencias: []}});
  assert.deepEqual(itens(soEstado, 'mesa-resume-pending'), ['Primeiro envio em leitura: acompanhe em Documentos']);
});

test('em inglês: o cartão, o link e a frase de erro da apuração ainda em criação', async () => {
  const mesa = await abrir({idioma: 'en'});
  assert.deepEqual(mesa.erros, []);
  const texto = cartao(mesa).textContent;
  assert.match(texto, /First upload being read/);
  assert.match(texto, /Wait for the first upload to be read: the receipt appears in Documents, and then you can ask the AI\./);
  assert.equal(botaoDaProximaAcao(mesa).textContent, 'Follow the reading →');
  assert.deepEqual(itens(mesa, 'mesa-resume-done'), ['Nothing done yet.']);
  assert.deepEqual(itens(mesa, 'mesa-resume-pending'), ['First upload being read: follow it in Documents']);
  // a recusa do servidor (400 com `codigo`) chega traduzida; sem o código cairia no texto genérico
  const frase = 'Esta apuração ainda está sendo criada: os arquivos do primeiro envio estão sendo lidos. Tente de novo quando a leitura terminar.';
  const traduzida = mesa.janela.I18N.erro({erro: frase, codigo: 'apuracao_em_cadastro', parametros: {}});
  assert.equal(traduzida, 'This investigation is still being created: the files of the first upload are being read. Try again when the reading finishes.');
  assert.match(mesa.janela.I18N.erro({erro: frase, codigo: 'erro'}), /^The server refused the operation\./, 'a resposta sem código cai no genérico');
  const portugues = await abrir();
  assert.equal(portugues.janela.I18N.erro({erro: frase, codigo: 'apuracao_em_cadastro'}), frase, 'em português a frase do servidor segue como está');
});
