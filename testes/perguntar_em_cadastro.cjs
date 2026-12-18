'use strict';
// A Perguntar de uma apuração nova durante a leitura do primeiro lote (campanha de testes reais, 18/12). O catálogo só ganha a apuração quando o lote é publicado, então a lista da Perguntar
// não a tem: o campo ficava desabilitado e a frase dizia «Escolha uma apuração para escrever a pergunta.», embora ela estivesse escolhida no topo. Agora a frase diz que a apuração ainda está
// sendo criada, com a ligação para a Documentos, e volta ao normal quando o lote é publicado. Dados sintéticos; DOM sintético (dom_minimo), sem servidor.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const NOVA = 'apuracao_' + '0123456789abcdef'.repeat(2), TITULO = 'Apuração sintética nova';
const FRASE = 'Esta apuração ainda está sendo criada: o primeiro envio está sendo lido. Você poderá perguntar quando a leitura terminar.';
const FRASE_EN = 'This investigation is still being created: the first upload is being read. You will be able to ask when the reading finishes.';
const DOCUMENTOS = 'O primeiro envio ainda está sendo lido: os documentos aparecem aqui quando a leitura terminar.';
const ESCOLHA = 'Escolha uma apuração para escrever a pergunta.';
const LOTE = '0'.repeat(32);
const CAMPOS = {limite_de_documentos: {usados: 0, limite: 20, restante: 20, de_onde: 'instalacao'}, fontes_web: {modo: 'somente_documental', dominio_permitido: null}, capturas_web: 0,
  origens_divergentes: [], origens_divergentes_sem_documento: false};
const inventarioLendo = caso => ({caso_id: caso, titulo: TITULO, corpus_id: null, total_documentos: 0, documentos: [], recibos: [], estado: 'em_cadastro', lotes_pendentes: [LOTE], ...CAMPOS});
const inventarioPronto = caso => ({caso_id: caso, titulo: TITULO, corpus_id: `${caso}_v1`, total_documentos: 1, estado: 'cadastrado_aguardando_pergunta', recibos: [], ...CAMPOS,
  documentos: [{id: 'D001', nome_recebido: 'a.pdf', sha256: 'a'.repeat(64), paginas: 2, extracao: 'extraido'}]});

// `situacao.lote`: 'lendo' (o inventário responde em_cadastro), 'publicado' (responde com o documento) ou 'inexistente' (a recusa de sempre para uma apuração que não existe).
async function abrir({idioma = 'pt', situacao = {lote: 'lendo'}} = {}) {
  const catalogo = [{id: 'alpha', titulo: 'Caso sintético', rodadas: []}];
  const mesa = criarMesa({desktop: true, modo: 'piloto', papel: 'admin', idioma, armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {}, catalogo,
    api: (operacao, dados) => {
      if (operacao === 'inventario' && dados.caso === NOVA) {
        if (situacao.lote === 'inexistente') throw Object.assign(new Error('Apuração não encontrada.'), {result: {estado: 'erro', codigo: 'apuracao_inexistente', erro: 'Apuração não encontrada.'}});
        return situacao.lote === 'publicado' ? inventarioPronto(NOVA) : inventarioLendo(NOVA);
      }
      return {inventario: inventarioPronto('alpha'), 'codex-listar': {conversas: []}, 'diligencias-listar': {resultados: []},
        'codex-status': {autenticado: true, provedor: 'anthropic', modelo: 'modelo-sintetico', versao: 'teste'}}[operacao] || {};
    }});
  await mesa.esperar(20);
  // como a Nova apuração faz quando o servidor aceita o primeiro lote (app.js, criada): a lista do app ganha a apuração, com o título digitado, e ela vira a do topo.
  // Uma cópia da lista, não push: o DOM de teste devolve o próprio array do catálogo como resposta do servidor, e o servidor ainda não tem a apuração.
  mesa.avaliar(`cases = [...cases, {id: ${JSON.stringify(NOVA)}, titulo: ${JSON.stringify(TITULO)}, rodadas: []}]`);
  mesa.janela.definirContextoCaso(NOVA, {force: true});
  await mesa.esperar(20);
  mesa.janela.showArea('conversa');   // abrir a Perguntar relê o catálogo do servidor, que ainda não tem a apuração
  await mesa.esperar(30);
  if (idioma === 'en') { mesa.janela.I18N.aplicar(mesa.$('codex-destino')); mesa.janela.I18N.aplicar(mesa.$('codex-inventario')); }
  return {mesa, catalogo, situacao};
}
const destino = mesa => mesa.$('codex-destino').textContent.replace(/\s+/g, ' ').trim();

test('durante a leitura do primeiro lote a Perguntar diz que a apuração está sendo criada, em vez de «Escolha uma apuração», e o campo segue desabilitado', async () => {
  const {mesa} = await abrir();
  assert.deepEqual(mesa.erros, []);
  assert.equal(mesa.janela.contextoCaso(), NOVA, 'a apuração está escolhida no topo');
  const texto = destino(mesa);
  assert.ok(texto.includes(FRASE), texto);
  assert.ok(!texto.includes(ESCOLHA), 'a frase de «escolha» não aparece: a apuração está escolhida');
  assert.match(texto, /Acompanhar a leitura em Documentos/);
  assert.equal(mesa.$('codex-pergunta').disabled, true, 'ainda não há documentos para perguntar');
  assert.equal(mesa.$('codex-enviar').disabled, true);
  assert.equal(mesa.$('codex-inventario').textContent, DOCUMENTOS, 'o painel de documentos também diz que o envio está em leitura');
  assert.ok(mesa.chamadas.some(c => c.operacao === 'inventario' && c.dados.caso === NOVA), 'a tela perguntou ao servidor em que estado a apuração está');
});

test('a ligação da frase abre a Documentos', async () => {
  const {mesa} = await abrir();
  const link = mesa.$('codex-destino').querySelector('a');
  assert.ok(link, 'há uma ligação na frase');
  assert.match(link.getAttribute('href'), /area=documentos/);
  link.click();
  await mesa.esperar(8);
  assert.equal(mesa.avaliar('currentArea'), 'documentos');
});

test('publicado o lote, a Perguntar passa a aceitar a pergunta sem a pessoa sair da tela', async () => {
  const {mesa, catalogo, situacao} = await abrir();
  assert.ok(destino(mesa).includes(FRASE));
  // o lote é publicado: o servidor passa a responder com o documento, o catálogo ganha a apuração e o app o relê (app.js, aoConcluir: loadCatalog)
  situacao.lote = 'publicado';
  catalogo.push({id: NOVA, titulo: TITULO, rodadas: []});
  await mesa.avaliar('loadCatalog()');
  await mesa.esperar(40);
  assert.deepEqual(mesa.erros, []);
  const texto = destino(mesa);
  assert.ok(!texto.includes(FRASE), texto);
  assert.match(texto, /^Destino da pergunta: Apuração sintética nova · Nova conversa$/);
  assert.equal(mesa.$('codex-caso').value, NOVA);
  assert.equal(mesa.$('codex-pergunta').disabled, false, 'o campo libera');
  assert.equal(mesa.$('codex-enviar').disabled, false);
  assert.equal(mesa.$('codex-destino').querySelector('a'), null, 'a ligação sai com a frase');
});

test('o que não é o primeiro lote em leitura não muda: a apuração que o servidor não conhece segue com a frase de «escolha», sem erro novo', async () => {
  const {mesa} = await abrir({situacao: {lote: 'inexistente'}});
  assert.equal(destino(mesa), ESCOLHA);
  assert.equal(mesa.$('codex-destino').querySelector('a'), null);
  assert.equal(mesa.$('codex-erro').hidden, true, 'a consulta que o servidor recusou não vira alerta');
  assert.equal(mesa.$('codex-pergunta').disabled, true);
  assert.equal(mesa.$('codex-inventario').textContent, 'Escolha uma apuração para conferir seus documentos.');
});

test('em inglês: a frase, a ligação e o painel de documentos', async () => {
  const {mesa} = await abrir({idioma: 'en'});
  assert.deepEqual(mesa.erros, []);
  const texto = destino(mesa);
  assert.ok(texto.includes(FRASE_EN), texto);
  assert.match(texto, /Follow the reading in Documents/);
  assert.ok(!texto.includes('Choose an investigation to write your question.'));
  assert.equal(mesa.$('codex-inventario').textContent, 'The first upload is still being read: the documents appear here when the reading finishes.');
});
