'use strict';
// Envio por arquivo (interface/envio.js, docs/design/componentes.md#documentos, W02 regras 2, 3, 5, 6 e 8; UX-05). DOM sintético com um
// XMLHttpRequest de teste: o formato em fluxo (manifesto + bytes), a barra por arquivo, o estado da fila, a falha de um sem derrubar os outros.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const HTML = '<!doctype html><html><head><meta name="session-token" content="csrf-teste"></head><body data-idioma-padrao="pt"><main id="conteudo"><div id="alvo"></div><div id="cadastro-recibo" hidden></div></main></body></html>';
const MB = 1024 * 1024;
const arquivo = (name, size = 1000) => ({name, size});

// XMLHttpRequest de teste: guarda o pedido e deixa o teste disparar progresso e resposta.
function abrir({fila = () => ({}), idioma = 'pt', relogio} = {}) {
  const pedidos = [];
  class XHR {
    constructor() { this.ouvintes = {}; this.upload = {ouvintes: {}, addEventListener: (tipo, f) => { this.upload.ouvintes[tipo] = f; }}; this.cabecalhos = {}; pedidos.push(this); }
    open(metodo, url) { this.metodo = metodo; this.url = url; }
    setRequestHeader(nome, valor) { this.cabecalhos[nome] = valor; }
    addEventListener(tipo, f) { this.ouvintes[tipo] = f; }
    send(corpo) { this.corpo = corpo; }
    abort() { this.ouvintes.abort?.(); }
    progresso(loaded) { this.upload.ouvintes.progress({loaded, total: 0}); }
    responder(status, corpo) { this.status = status; this.responseText = JSON.stringify(corpo); this.ouvintes.load(); }
    falharRede() { this.ouvintes.error(); }
  }
  const mesa = criarMesa({scripts: ['i18n_en.js', 'i18n.js', 'estados.js', 'envio.js'], html: HTML,
    api: () => ({}), armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {},
    preparar: janela => {
      janela.XMLHttpRequest = XHR; janela.TextEncoder = TextEncoder;
      janela.setTimeout = funcao => setImmediate(funcao);
      if (relogio) {   // a hora e o relógio de um segundo são do teste: ele anda o tempo e dispara o tique
        janela.Date = class extends Date { static now() { return relogio.agora; } };
        janela.setInterval = funcao => { relogio.ticks.push(funcao); return relogio.ticks.length; };
        janela.clearInterval = id => { relogio.ticks[id - 1] = null; };
      }
    }});
  const original = mesa.janela.fetch;
  mesa.janela.fetch = async (endereco, opcoes) => {
    if (String(endereco).startsWith('/api/fila?lote=')) { const lote = fila(String(endereco).split('=')[1]); return {ok: true, json: async () => ({lote})}; }
    return original(endereco, opcoes);
  };
  mesa.pedidos = pedidos;
  return mesa;
}
const linhas = mesa => mesa.$('alvo').querySelectorAll('.envio-arquivo');
const resultado = li => li.querySelector('.envio-resultado').textContent;
const livre = mesa => mesa.esperar(6);

test('recusa antes do envio: nome que a Mesa não aceita e arquivo acima de 50 MB; os demais seguem (regra 2)', async () => {
  const mesa = abrir();
  const {Envio} = mesa.janela;
  assert.match(Envio.recusa(arquivo('relatório?.pdf')), /nome do arquivo/);
  assert.match(Envio.recusa(arquivo('nul.txt')), /nome do arquivo/);
  assert.match(Envio.recusa(arquivo('termina com ponto.')), /nome do arquivo/);
  assert.match(Envio.recusa(arquivo('grande.pdf', 51 * MB)), /Passa de 50 MB/);
  assert.equal(Envio.recusa(arquivo('contrato.pdf', 10 * MB)), null);
  const promessa = Envio.enviar({escopo: {caso: 'alfa', natureza: 'publicos'}, arquivos: [arquivo('bom.pdf'), arquivo('ruim:nome.pdf'), arquivo('enorme.pdf', 60 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  assert.equal(mesa.pedidos.length, 1, 'só o arquivo bom foi enviado');
  const [bom, ruim, enorme] = linhas(mesa);
  assert.match(resultado(ruim), /Renomeie/);
  assert.match(resultado(enorme), /Passa de 50 MB/);
  assert.equal(ruim.querySelector('svg.estado-sinal') !== null, true, 'a recusa leva sinal, não só cor');
  assert.equal(ruim.querySelector('[role="progressbar"]').hidden, true, 'linha recusada não tem medidor');
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'publicado', arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 3}], recibo: {recebidos: 1, novos: 1, duplicados: 0, corpus_id: 'c1'}}});
  const final = await promessa;
  assert.equal(final.recusados, 2);
  assert.equal(final.recebidos, 1);
  assert.equal(final.pendentes, 2); assert.equal(final.naoCadastrados, 2); assert.equal(final.aConferir, 0);
  assert.match(resultado(bom), /Pronto, 3 pág\./);
  assert.match(mesa.$('alvo').querySelector('.envio-recibo').textContent, /Recibo do lote: 1 de 3 cadastrados, 2 não cadastrados\. É conferido antes da primeira pergunta\./);
});

test('formato em fluxo: tipo, token, manifesto de uma linha com nome e tamanho, assincrono, e os bytes depois', async () => {
  const mesa = abrir();
  const a = arquivo('a.pdf', 10), b = arquivo('b.docx', 20);
  mesa.janela.Envio.enviar({escopo: {novo: true, caso: 'apuracao_x', titulo: 'Minha apuração', natureza: 'publicos'}, arquivos: [a, b], alvo: mesa.$('alvo')});
  await livre(mesa);
  const pedido = mesa.pedidos[0];
  assert.equal(pedido.metodo, 'POST'); assert.equal(pedido.url, '/api/cadastrar');
  assert.equal(pedido.cabecalhos['Content-Type'], 'application/vnd.vlado.lote');
  assert.equal(pedido.cabecalhos['X-Session-Token'], 'csrf-teste');
  const [linha, ...bytes] = pedido.corpo.partes;
  const texto = Buffer.from(linha).toString('utf8');
  assert.ok(texto.endsWith('\n') && texto.indexOf('\n') === texto.length - 1, 'o manifesto é uma linha só');
  assert.deepEqual(JSON.parse(texto), {novo: true, caso: 'apuracao_x', titulo: 'Minha apuração', natureza: 'publicos', assincrono: true,
    arquivos: [{nome: 'a.pdf', tamanho: 10}, {nome: 'b.docx', tamanho: 20}]});
  assert.deepEqual(bytes, [a, b], 'os arquivos vão como estão, na ordem do manifesto');
});

test('barra por arquivo: bytes enviados repartidos na ordem; depois a etapa de leitura e a página de cada um; aria-busy e anúncio (regras 2 e 9)', async () => {
  let estado = {lote: 'L1', estado: 'processando', arquivos: [
    {indice: 0, estado: 'pronto', extracao: 'extraido', pagina: null, paginas: 14},
    {indice: 1, estado: 'ocr', etapa: 'reconhecimento', pagina: 2, paginas: 5, extracao: null}]};
  const mesa = abrir({fila: () => estado});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('um.pdf', 100), arquivo('dois.pdf', 100)], alvo: mesa.$('alvo')});
  await livre(mesa);
  const pedido = mesa.pedidos[0], manifesto = pedido.corpo.partes[0].length;
  const cartao = mesa.$('alvo').querySelector('.envio-cartao');
  assert.equal(cartao.getAttribute('aria-busy'), 'true');
  assert.match(cartao.textContent, /Enviando 2 arquivos/);
  assert.match(cartao.textContent, /Você pode continuar trabalhando e sair desta tela\./);
  pedido.progresso(manifesto + 150);   // o primeiro inteiro e metade do segundo
  const [um, dois] = linhas(mesa);
  assert.equal(um.querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '100');
  assert.equal(dois.querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '50');
  assert.match(resultado(dois), /Enviando… 50%/);
  pedido.responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: [{indice: 0, estado: 'enfileirado'}, {indice: 1, estado: 'enfileirado'}]}});
  await livre(mesa);
  // A fila responde "processando": o primeiro pronto, o segundo lendo por OCR, página 2 de 5.
  assert.match(resultado(um), /Pronto, 14 pág\./);
  assert.match(resultado(dois), /Lendo por OCR, pág\. 2 de 5/);
  assert.equal(dois.querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '40');
  assert.equal(cartao.getAttribute('aria-busy'), 'true');
  estado = {lote: 'L1', estado: 'publicado', arquivos: [estado.arquivos[0], {indice: 1, estado: 'pronto', extracao: 'extraido', paginas: 5}], recibo: {recebidos: 2, novos: 2, duplicados: 0, corpus_id: 'c9'}};
  const final = await promessa;
  assert.equal(cartao.getAttribute('aria-busy'), 'false');
  assert.equal(final.recebidos, 2); assert.equal(final.corpus_id, 'c9');
  assert.match(mesa.$('alvo').querySelector('[role="status"]').textContent, /2 de 2 arquivos concluídos/);
  assert.match(mesa.$('alvo').querySelector('.envio-recibo').textContent, /2 de 2 cadastrados, 1 com leitura a conferir\. É conferido/);
});

test('a falha de um arquivo não derruba os outros: resultado com sinal e texto, o que foi preservado e "O que fazer" (regras 2, 5 e 6)', async () => {
  const mesa = abrir({fila: () => ({lote: 'L1', estado: 'publicado', recibo: {recebidos: 3, novos: 3, duplicados: 0}, arquivos: [
    {indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 2},
    {indice: 1, estado: 'pronto', extracao: 'erro', motivo: null},
    {indice: 2, estado: 'pronto', extracao: 'parcial', paginas: 8}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('a.pdf'), arquivo('planilha.xlsx'), arquivo('c.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  const final = await promessa;
  const [ok, erro, parcial] = linhas(mesa);
  assert.match(resultado(ok), /✓ Pronto, 2 pág\./);
  assert.match(resultado(erro), /Não foi possível ler este arquivo\. O original ficou guardado\./);
  assert.equal(erro.querySelector('.envio-resultado').dataset.tom, 'erro');
  assert.ok(erro.querySelector('svg.estado-sinal'));
  assert.equal(erro.querySelector('.envio-ajuda').hidden, false, '"O que fazer" aparece só onde há erro');
  assert.equal(erro.querySelector('.envio-ajuda').className.includes('secondary'), true, '"O que fazer" é botão secundário');
  assert.equal(ok.querySelector('.envio-ajuda').hidden, true);
  assert.equal(erro.querySelector('[role="progressbar"]').hidden, true, 'linha que falhou não tem medidor: a barra cheia leria como sucesso');
  assert.equal(erro.dataset.falha, 'true');
  assert.equal(ok.querySelector('[role="progressbar"]').hidden, false);
  const explicacao = erro.querySelector('.envio-explicacao'), ajuda = erro.querySelector('.envio-ajuda');
  assert.equal(explicacao.hidden, true);
  ajuda.click();
  assert.equal(explicacao.hidden, false); assert.equal(ajuda.getAttribute('aria-expanded'), 'true');
  assert.match(explicacao.textContent, /O original está guardado no caso/);
  const link = mesa.$('alvo').querySelector('.envio-recibo a');
  assert.equal(link.textContent, 'Ver recibo'); assert.equal(link.localName, 'a', '"Ver recibo" é link, não botão');
  assert.equal(mesa.$('alvo').querySelector('.envio-cabeca').children.length, 2, 'título e aviso na mesma linha');
  assert.match(resultado(parcial), /Lida em parte/);
  assert.equal(parcial.querySelector('.envio-resultado').dataset.tom, 'aviso', 'aviso nas cores de aviso, nunca de erro (regra 6)');
  assert.equal(final.aConferir, 2, 'o com erro e o lido em parte têm leitura a conferir; os três estão cadastrados');
  assert.equal(final.naoCadastrados, 0);
  assert.match(mesa.$('alvo').querySelector('.envio-recibo').textContent, /3 de 3 cadastrados, 2 com leitura a conferir\./);
});

test('texto que passou pelo OCR vira "Lida por OCR: confira números", com sinal parcial e cor de aviso', async () => {
  let estado = {lote: 'L1', estado: 'processando', arquivos: [{indice: 0, estado: 'ocr', etapa: 'reconhecimento', pagina: 1, paginas: 3, extracao: null}]};
  const mesa = abrir({fila: () => estado});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('digitalizado.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  await livre(mesa);
  estado = {lote: 'L1', estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 3}]};
  await promessa;
  const li = linhas(mesa)[0];
  assert.match(resultado(li), /Lida por OCR: confira números/);
  assert.equal(li.querySelector('.envio-resultado').dataset.tom, 'aviso');
  assert.ok(li.querySelector('svg.estado-sinal'));
});

test('lotes: mais de 50 MB somados ou 100 arquivos viram mais de um lote, em ordem', () => {
  const {Envio} = abrir().janela;
  const f = (n, mb) => ({nome: n, bytes: mb * MB});
  assert.equal(JSON.stringify(Envio.planejar([f('a', 30), f('b', 15), f('c', 10), f('d', 49)]).map(l => l.map(x => x.nome))), '[["a","b"],["c"],["d"]]');
  const cento = Array.from({length: 101}, (_, i) => ({nome: String(i), bytes: 1}));
  assert.equal(JSON.stringify(Envio.planejar(cento).map(l => l.length)), '[100,1]');
});

test('segundo lote de uma apuração nova entra na mesma apuração: novo vira falso depois do primeiro publicado', async () => {
  const mesa = abrir({fila: id => ({lote: id, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido'}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, caso: 'apuracao_x', titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  assert.equal(mesa.pedidos.length, 1, 'o segundo lote espera o primeiro');
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 2);
  const manifesto = JSON.parse(Buffer.from(mesa.pedidos[1].corpo.partes[0]).toString('utf8'));
  assert.equal(manifesto.novo, false); assert.equal(manifesto.caso, 'apuracao_x');
  mesa.pedidos[1].responder(200, {estado: 'enfileirado', lote: {lote: 'L2', estado: 'enfileirado', arquivos: []}});
  const final = await promessa;
  assert.equal(final.recebidos, 2); assert.equal(final.lotes.length, 2);
});

test('erro de rede no envio: o arquivo fica "não enviado" com a razão e o resultado traz o erro; nada vira cadastrado', async () => {
  const mesa = abrir();
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('a.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].falharRede();
  const final = await promessa;
  assert.match(resultado(linhas(mesa)[0]), /Sem conexão com o servidor\./);
  assert.equal(final.recebidos, 0); assert.ok(final.erro);
  assert.equal(final.pendentes, 1);
});

test('erro do servidor (400) mostra a mensagem do servidor junto ao arquivo; lote em falha na fila também', async () => {
  const mesa = abrir({fila: () => ({lote: 'L1', estado: 'falha', motivo: 'O limite de documentos desta apuração foi atingido.', arquivos: []})});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('a.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  const final = await promessa;
  assert.match(resultado(linhas(mesa)[0]), /limite de documentos/);
  assert.equal(final.recebidos, 0);
  const outra = abrir();
  const p2 = outra.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('a.pdf')], alvo: outra.$('alvo')});
  await livre(outra);
  outra.pedidos[0].responder(400, {erro: 'O lote excede 50 MB; nenhum arquivo cadastrado.'});
  await p2;
  assert.match(resultado(linhas(outra)[0]), /excede 50 MB/);
});

test('cancelar durante o envio: o pedido é abortado, os arquivos ficam cancelados e o resultado diz que foi cancelado', async () => {
  const mesa = abrir();
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('a.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  const cancelar = [...mesa.$('alvo').querySelectorAll('button')].find(b => b.textContent === 'Cancelar envio');
  assert.ok(cancelar, 'há "Cancelar envio" enquanto os bytes sobem (regra 3 de W11)');
  cancelar.click();
  const final = await promessa;
  assert.equal(final.cancelado, true);
  assert.match(resultado(linhas(mesa)[0]), /Envio cancelado\. Nada deste arquivo foi cadastrado\./);
  assert.equal([...mesa.$('alvo').querySelectorAll('button')].some(b => b.textContent === 'Cancelar envio'), false, 'o botão some depois');
});

// A tela Cadastrar (app.js) com o envio em fluxo: só quando o servidor o anuncia em /api/integracao.
test('recibo conferido: só a contagem do lote e Detalhes técnicos, plural concordado e sem repetir o resultado de cada arquivo', () => {
  const mesa = abrir();
  const destino = mesa.$('cadastro-recibo');
  const lote = (novos, duplicados, nomes) => ({caso_id: 'alfa', corpus_id: 'c1', recebidos: novos + duplicados, novos, duplicados, arquivos: nomes.map(nome => ({nome, estado: 'pronto', extracao: 'extraido'}))});
  mesa.janela.Envio.renderRecibo(destino, lote(3, 0, ['a.pdf', 'b.pdf', 'c.pdf']));
  assert.equal(destino.hidden, false);
  assert.equal(destino.querySelector('h3').textContent, 'Recibo do lote: 3 de 3 arquivos');
  assert.equal(destino.querySelectorAll('p')[0].textContent, '3 novos · nenhum duplicado');
  assert.equal(destino.querySelectorAll('li').length, 0, 'sem a lista de arquivos: o cartão de envio já a mostra');
  assert.match(destino.querySelector('details').textContent, /Apuração: alfa · Corpus: c1/);
  mesa.janela.Envio.renderRecibo(destino, lote(1, 1, ['a.pdf', 'b.pdf']));
  assert.equal(destino.querySelectorAll('p')[0].textContent, '1 novo · 1 duplicado');
  mesa.janela.Envio.renderRecibo(destino, lote(0, 2, ['a.pdf', 'b.pdf']));
  assert.equal(destino.querySelectorAll('p')[0].textContent, 'nenhum novo · 2 duplicados');
});

test('aviso_natureza do servidor aparece no recibo do lote, como aviso (sinal e cor de aviso), e não como erro', async () => {
  const AVISO = 'Os documentos deste lote foram informados como públicos, diferente da apuração (sintéticos): a apuração passa a natureza não informada (mista).';
  const mesa = abrir({fila: () => ({lote: 'L1', estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0, aviso_natureza: AVISO}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 1}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa', natureza: 'publicos'}, arquivos: [arquivo('a.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  const final = await promessa;
  assert.equal(final.avisos.length, 1);
  mesa.janela.Envio.renderRecibo(mesa.$('cadastro-recibo'), final);
  const aviso = mesa.$('cadastro-recibo').querySelector('.docs-aviso');
  assert.ok(aviso, 'o aviso está no recibo');
  assert.equal(aviso.textContent, AVISO);
  assert.equal(aviso.getAttribute('role'), 'status', 'aviso, não alerta de erro');
  assert.ok(aviso.querySelector('svg.estado-sinal'));
  assert.equal(mesa.$('cadastro-recibo').querySelector('[role="alert"]'), null);
});

// --- Apuração nova: o identificador é escolhido pelo servidor (contrato de contas, 4.4; o portão recusa `novo` com `caso`) ----------------------
const manifestoDe = pedido => JSON.parse(Buffer.from(pedido.corpo.partes[0]).toString('utf8'));

test('apuração nova: o primeiro lote vai com novo:true e sem caso; os seguintes entram com o caso_id que o servidor devolveu', async () => {
  const mesa = abrir({fila: id => ({lote: id, caso: 'apuracao_do_servidor', estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0, corpus_id: 'c1'}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido'}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  const primeiro = manifestoDe(mesa.pedidos[0]);
  assert.equal(primeiro.novo, true); assert.ok(!('caso' in primeiro), 'o primeiro lote não escolhe o identificador');
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', caso: 'apuracao_do_servidor', estado: 'enfileirado', arquivos: []}});
  await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 2);
  const segundo = manifestoDe(mesa.pedidos[1]);
  assert.equal(segundo.novo, false); assert.equal(segundo.caso, 'apuracao_do_servidor', 'o segundo lote cai na mesma apuração');
  mesa.pedidos[1].responder(200, {estado: 'enfileirado', lote: {lote: 'L2', caso: 'apuracao_do_servidor', estado: 'enfileirado', arquivos: []}});
  await livre(mesa); await livre(mesa);
  const terceiro = manifestoDe(mesa.pedidos[2]);
  assert.equal(terceiro.novo, false); assert.equal(terceiro.caso, 'apuracao_do_servidor');
  mesa.pedidos[2].responder(200, {estado: 'enfileirado', lote: {lote: 'L3', caso: 'apuracao_do_servidor', estado: 'enfileirado', arquivos: []}});
  const final = await promessa;
  assert.equal(final.caso_id, 'apuracao_do_servidor'); assert.equal(final.lotes.length, 3); assert.equal(final.recebidos, 3);
});

test('apuração que já existe: todos os lotes levam o caso desde o primeiro, e o resultado traz o mesmo caso_id', async () => {
  const mesa = abrir({fila: id => ({lote: id, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido'}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: false, caso: 'alfa'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  assert.deepEqual([manifestoDe(mesa.pedidos[0]).novo, manifestoDe(mesa.pedidos[0]).caso], [false, 'alfa']);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  await livre(mesa); await livre(mesa);
  assert.deepEqual([manifestoDe(mesa.pedidos[1]).novo, manifestoDe(mesa.pedidos[1]).caso], [false, 'alfa']);
  mesa.pedidos[1].responder(200, {estado: 'enfileirado', lote: {lote: 'L2', estado: 'enfileirado', arquivos: []}});
  assert.equal((await promessa).caso_id, 'alfa');
});

// --- B1 da Coruja: entrar no caso assim que o servidor o devolve (aceitação do lote), não só na publicação --------------------------------------
const CASO_DO_SERVIDOR = 'apuracao_aceita_primeiro';
const aceitar = (mesa, indice, lote) => mesa.pedidos[indice].responder(200, {estado: 'enfileirado', lote: {lote, caso: CASO_DO_SERVIDOR, estado: 'enfileirado', arquivos: []}});

test('primeiro lote aceito e depois FALHO na fila: o segundo lote vai ao mesmo caso (novo:false), e não cria outra apuração', async () => {
  const mesa = abrir({fila: id => (id === 'L1'
    ? {lote: id, caso: CASO_DO_SERVIDOR, estado: 'falha', motivo: 'Não foi possível ler os arquivos.', arquivos: []}
    : {lote: id, caso: CASO_DO_SERVIDOR, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0, corpus_id: 'c1'}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido'}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  assert.ok(!('caso' in manifestoDe(mesa.pedidos[0])));
  aceitar(mesa, 0, 'L1');
  await livre(mesa); await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 2, 'o segundo lote segue, mesmo com o primeiro falho');
  const segundo = manifestoDe(mesa.pedidos[1]);
  assert.equal(segundo.novo, false); assert.equal(segundo.caso, CASO_DO_SERVIDOR, 'o caso que o servidor devolveu ao aceitar o primeiro');
  aceitar(mesa, 1, 'L2');
  const final = await promessa;
  assert.equal(final.caso_id, CASO_DO_SERVIDOR); assert.equal(final.lotes.length, 1, 'só o segundo publicou'); assert.ok(final.erro, 'o primeiro falhou e o resultado diz');
});

test('primeiro lote aceito e depois SUMIDO da fila: o segundo lote também leva o caso', async () => {
  const mesa = abrir();
  const original = mesa.janela.fetch;
  mesa.janela.fetch = async (endereco, opcoes) => (String(endereco) === '/api/fila?lote=L1'
    ? {ok: false, json: async () => ({erro: 'Lote não encontrado na fila.'})}
    : String(endereco) === '/api/fila?lote=L2'
      ? {ok: true, json: async () => ({lote: {lote: 'L2', caso: CASO_DO_SERVIDOR, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido'}]}})}
      : original(endereco, opcoes));
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  aceitar(mesa, 0, 'L1');
  await livre(mesa); await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 2);
  const segundo = manifestoDe(mesa.pedidos[1]);
  assert.equal(segundo.novo, false); assert.equal(segundo.caso, CASO_DO_SERVIDOR);
  aceitar(mesa, 1, 'L2');
  assert.equal((await promessa).caso_id, CASO_DO_SERVIDOR);
});

test('se o servidor diz que a apuração nova não existe, o envio para e avisa: os lotes que faltam não são enviados', async () => {
  const mesa = abrir({fila: id => ({lote: id, caso: CASO_DO_SERVIDOR, estado: 'falha', motivo: 'x', arquivos: []})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  aceitar(mesa, 0, 'L1');
  await livre(mesa); await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 2);
  mesa.pedidos[1].responder(400, {estado: 'erro', codigo: 'caso_inexistente', erro: 'Caso inexistente; não cadastrar em outro caso automaticamente.'});
  const final = await promessa;
  assert.equal(mesa.pedidos.length, 2, 'o terceiro lote não foi enviado');
  assert.ok(final.erro, 'o resultado traz o erro');
  const [, segunda, terceira] = linhas(mesa);
  assert.match(resultado(segunda), /A apuração nova não foi criada: o primeiro envio não terminou\. Envie de novo\./);
  assert.match(resultado(terceira), /A apuração nova não foi criada/);
  assert.equal(final.recebidos, 0); assert.equal(final.pendentes, 3);
});

// --- P37 (decisão do dono, segunda rodada da Coruja) ---------------------------------------------------------------------------------------------
const AVISO_INCERTO = 'Não sabemos se a apuração foi criada: a resposta do servidor não chegou. Confira a apuração na Visão geral antes de enviar de novo.';

test('R1: o pedido do primeiro lote termina em erro de rede ou 502: para os lotes seguintes e avisa para conferir a Visão geral', async () => {
  for (const falhar of [pedido => pedido.falharRede(), pedido => pedido.responder(502, {})]) {
    const mesa = abrir();
    const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
    await livre(mesa);
    falhar(mesa.pedidos[0]);
    const final = await promessa;
    assert.equal(mesa.pedidos.length, 1, 'nenhum lote seguinte foi enviado');
    assert.equal(final.incerto, true); assert.equal(final.aviso_incerto, AVISO_INCERTO); assert.equal(final.recebidos, 0);
    for (const linha of linhas(mesa)) assert.match(resultado(linha), /Não sabemos se a apuração foi criada/);
    assert.equal(final.pendentes, 3);
  }
});

test('R1 só vale para o PRIMEIRO lote de uma apuração nova: depois de aceito, um erro de rede no segundo não para os demais; e 503 (recusa clara) não é incerto', async () => {
  const mesa = abrir({fila: id => ({lote: id, caso: CASO_DO_SERVIDOR, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido'}]})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  aceitar(mesa, 0, 'L1');
  await livre(mesa); await livre(mesa); await livre(mesa);
  mesa.pedidos[1].falharRede();
  await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 3, 'o terceiro lote segue: a apuração já existe');
  aceitar(mesa, 2, 'L3');
  const final = await promessa;
  assert.notEqual(final.incerto, true); assert.equal(final.lotes.length, 2);
  const recusado = abrir();
  const outra = recusado.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: recusado.$('alvo')});
  await livre(recusado);
  recusado.pedidos[0].responder(503, {});
  await livre(recusado); await livre(recusado);
  assert.equal(recusado.pedidos.length, 2, 'uma recusa clara do servidor não é "não sabemos": os outros lotes seguem');
  recusado.pedidos[1].responder(503, {});
  assert.notEqual((await outra).incerto, true, 'duas recusas claras: nunca houve dúvida sobre a apuração');
});

test('R2: o aviso "A apuração nova não foi criada" só aparece para a recusa que diz isso, não para qualquer 400', async () => {
  const mesa = abrir({fila: id => ({lote: id, caso: CASO_DO_SERVIDOR, estado: 'falha', motivo: 'x', arquivos: []})});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  aceitar(mesa, 0, 'L1');
  await livre(mesa); await livre(mesa); await livre(mesa);
  mesa.pedidos[1].responder(400, {estado: 'erro', erro: 'O nome do arquivo tem caracteres que a Mesa não aceita.'});   // outro 400
  await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 3, 'o terceiro lote segue: esse 400 não diz que a apuração não existe');
  const [, segunda] = linhas(mesa);
  assert.doesNotMatch(resultado(segunda), /A apuração nova não foi criada/); assert.match(resultado(segunda), /O nome do arquivo tem caracteres/);
  aceitar(mesa, 2, 'L3');
  const final = await promessa;
  assert.notEqual(final.incerto, true);
  // e a recusa que diz isso, por código ou por texto, para o envio
  for (const corpo of [{estado: 'erro', codigo: 'caso_inexistente', erro: 'Caso inexistente; não cadastrar em outro caso automaticamente.'}, {estado: 'indisponivel', codigo: 'caso_indisponivel', erro: 'Apuração indisponível para esta conta.'}]) {
    const outro = abrir({fila: id => ({lote: id, caso: CASO_DO_SERVIDOR, estado: 'falha', motivo: 'x', arquivos: []})});
    const envio = outro.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: outro.$('alvo')});
    await livre(outro); aceitar(outro, 0, 'L1');
    await livre(outro); await livre(outro); await livre(outro);
    outro.pedidos[1].responder(corpo.codigo ? 404 : 400, corpo);
    await envio;
    assert.equal(outro.pedidos.length, 2, JSON.stringify(corpo));
    assert.match(resultado(linhas(outro)[2]), /A apuração nova não foi criada/);
  }
});

test('R3, Nova apuração: depois de um envio sem nada recebido e sem saber se a apuração nasceu, um reenvio pede confirmação com o aviso; cancelar não envia', async () => {
  const {criarMesa: criar, Evento} = require('./dom_minimo.cjs');
  const pedidos = [];
  class XHR {
    constructor() { this.ouvintes = {}; this.upload = {addEventListener() {}}; pedidos.push(this); }
    open() {} setRequestHeader() {} addEventListener(tipo, f) { this.ouvintes[tipo] = f; } send(corpo) { this.corpo = corpo; }
    falharRede() { this.ouvintes.error(); }
  }
  const mesa = criar({catalogo: [], api: () => ({}), preparar: janela => {
    janela.XMLHttpRequest = XHR; janela.TextEncoder = TextEncoder;
    const original = janela.fetch;
    janela.fetch = async (endereco, opcoes) => (String(endereco) === '/api/integracao' ? {ok: true, json: async () => ({envio_fluxo: true})} : original(endereco, opcoes));
  }});
  await mesa.esperar(12);
  mesa.$('inicio-nova').click(); await mesa.esperar(3);
  mesa.$('nova-nome').value = 'Obra';
  mesa.$('nova-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await mesa.esperar(4);
  const soltar = async () => { const e = new Evento('drop', {bubbles: true, cancelable: true}); e.dataTransfer = {files: [{name: 'a.pdf', size: 500}]}; mesa.$('documentos-zona').dispatchEvent(e); await mesa.esperar(8); };
  await soltar();
  assert.equal(pedidos.length, 1);
  pedidos[0].falharRede(); await mesa.esperar(12);
  assert.equal(mesa.$('nova-incerto').hidden, false, 'o aviso fica na tela');
  assert.equal(mesa.$('nova-incerto').textContent, AVISO_INCERTO);
  assert.equal(mesa.janela.NovaApuracao.ativa(), true, 'a apuração continua por criar');
  await soltar();
  const dialogo = mesa.doc.querySelector('dialog.dialogo');
  assert.ok(dialogo, 'um reenvio pede confirmação'); assert.equal(pedidos.length, 1, 'nada foi enviado ainda');
  assert.equal(dialogo.querySelector('.dialogo-titulo').textContent, 'Enviar de novo pode criar outra apuração');
  assert.ok(dialogo.textContent.includes(AVISO_INCERTO));
  [...dialogo.querySelectorAll('.dialogo-acoes button')][0].click(); await mesa.esperar(6);   // Cancelar
  assert.equal(pedidos.length, 1); assert.equal(mesa.$('nova-incerto').hidden, false);
  await soltar();
  [...mesa.doc.querySelector('dialog.dialogo').querySelectorAll('.dialogo-acoes button')][1].click(); await mesa.esperar(10);   // Enviar mesmo assim
  assert.equal(pedidos.length, 2, 'depois de ver o aviso, o reenvio segue');
});

test('N2: um 500 no pedido do primeiro lote de apuração nova também é incerto (como rede, 502 e 504): para os lotes seguintes e avisa', async () => {
  for (const status of [500, 504]) {
    const mesa = abrir();
    const promessa = mesa.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: mesa.$('alvo')});
    await livre(mesa);
    mesa.pedidos[0].responder(status, {});
    const final = await promessa;
    assert.equal(mesa.pedidos.length, 1, `${status}: nenhum lote seguinte`); assert.equal(final.incerto, true, String(status)); assert.equal(final.aviso_incerto, AVISO_INCERTO);
  }
  const claro = abrir();   // 400 e 503 seguem sendo recusa clara
  const envio = claro.janela.Envio.enviar({escopo: {novo: true, titulo: 'T'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: claro.$('alvo')});
  await livre(claro); claro.pedidos[0].responder(400, {estado: 'erro', erro: 'Informe o título do novo caso.'});
  await livre(claro); await livre(claro);
  assert.equal(claro.pedidos.length, 2); claro.pedidos[1].responder(400, {estado: 'erro', erro: 'Informe o título do novo caso.'});
  assert.notEqual((await envio).incerto, true);
});

test('N3: depois de o primeiro lote falhar, o reenvio ao caso responde "inexistente" e a pessoa lê "recomece a Nova apuração", sem enviar os outros lotes', async () => {
  const mesa = abrir();
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: false, caso: 'apuracao_perdida'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(400, {estado: 'erro', codigo: 'caso_inexistente', erro: 'Caso inexistente; não cadastrar em outro caso automaticamente.'});
  const final = await promessa;
  assert.equal(mesa.pedidos.length, 1, 'os outros lotes não são enviados');
  for (const linha of linhas(mesa)) assert.match(resultado(linha), /Esta apuração não chegou a ser criada: o primeiro envio falhou\. Recomece a Nova apuração\./);
  assert.equal(final.recebidos, 0); assert.ok(final.erro);
});

test('R1 da Coruja em 5b84ae71: com o primeiro lote ainda na leitura, o reenvio ao caso diz que a apuração está sendo criada, nunca «recomece a Nova apuração»', async () => {
  const EM_CADASTRO = 'Esta apuração ainda está sendo criada: os arquivos do primeiro envio estão sendo lidos. Tente de novo quando a leitura terminar.';
  for (const codigo of ['erro', 'apuracao_em_cadastro']) {   // o código de hoje em erros.py e o que a Lume dá à frase
    const mesa = abrir();
    const promessa = mesa.janela.Envio.enviar({escopo: {novo: false, caso: 'apuracao_em_leitura'}, arquivos: [arquivo('a.pdf')], alvo: mesa.$('alvo')});
    await livre(mesa);
    mesa.pedidos[0].responder(400, {estado: 'erro', codigo, erro: EM_CADASTRO});
    const final = await promessa;
    for (const linha of linhas(mesa)) {
      assert.ok(resultado(linha).includes(EM_CADASTRO), `${codigo}: ${resultado(linha)}`);
      assert.doesNotMatch(resultado(linha), /Recomece a Nova apuração/);
    }
    assert.equal(final.recebidos, 0); assert.ok(final.erro);
  }
});

// O Trilho (cab652a3) fez o segundo envio a uma apuração em leitura responder com a frase de EmCadastro; com o código `apuracao_em_cadastro` (erros.py) o envio PARA nela, como no caso
// inexistente: cada parte seguinte seria recusada igual (um pedido, uma linha de recusa, para cada parte).
const EM_CADASTRO = 'Esta apuração ainda está sendo criada: os arquivos do primeiro envio estão sendo lidos. Tente de novo quando a leitura terminar.';
const EM_CADASTRO_EN = 'This investigation is still being created: the files of the first upload are being read. Try again when the reading finishes.';

test('com várias partes, a recusa «ainda está sendo criada» para o envio: as partes seguintes não saem e todo arquivo diz o que fazer', async () => {
  const mesa = abrir();
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: false, caso: 'apuracao_em_leitura'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(400, {estado: 'erro', codigo: 'apuracao_em_cadastro', erro: EM_CADASTRO});
  await livre(mesa); await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 1, 'as outras partes não são enviadas');
  const final = await promessa;
  const todas = [...linhas(mesa)];
  assert.equal(todas.length, 3);
  for (const linha of todas) {
    assert.equal(resultado(linha), EM_CADASTRO, 'a linha traz a frase do servidor, a deste lote e as dos que não saíram');
    assert.equal(linha.dataset.estado, 'nao-enviado');
    assert.equal(linha.querySelector('.envio-resultado').dataset.tom, 'erro', 'a linha é de erro: o arquivo não foi cadastrado');
  }
  assert.equal(final.recebidos, 0); assert.equal(final.pendentes, 3); assert.ok(final.erro, 'o resultado traz o erro');
  assert.equal(final.incerto, undefined, 'não é a incerteza de rede: a apuração existe e está sendo lida');
});

test('só essa recusa para o envio: um 400 de outro código com várias partes segue enviando e recusando cada parte', async () => {
  const mesa = abrir();
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: false, caso: 'apuracao_existente'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB), arquivo('c.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  for (let i = 0; i < 3; i++) {
    assert.equal(mesa.pedidos.length, i + 1, `a parte ${i + 1} saiu`);
    mesa.pedidos[i].responder(400, {estado: 'erro', codigo: 'limite_de_documentos', erro: 'O limite de documentos da apuração foi atingido.'});
    await livre(mesa); await livre(mesa);
  }
  const final = await promessa;
  assert.equal(mesa.pedidos.length, 3, 'as três partes foram enviadas');
  assert.equal(final.recebidos, 0); assert.ok(final.erro);
});

test('em inglês, a recusa «ainda está sendo criada» também para o envio, com a frase em inglês em cada arquivo', async () => {
  const mesa = abrir({idioma: 'en'});
  const promessa = mesa.janela.Envio.enviar({escopo: {novo: false, caso: 'apuracao_em_leitura'}, arquivos: [arquivo('a.pdf', 40 * MB), arquivo('b.pdf', 40 * MB)], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(400, {estado: 'erro', codigo: 'apuracao_em_cadastro', erro: EM_CADASTRO});
  await livre(mesa); await livre(mesa); await livre(mesa);
  assert.equal(mesa.pedidos.length, 1, 'a segunda parte não é enviada');
  await promessa;
  for (const linha of linhas(mesa)) assert.equal(resultado(linha), EM_CADASTRO_EN);
});

test('Envio.disponivel não guarda uma consulta FALHA a /api/integracao: a falha vale só para aquele envio, e a próxima consulta tenta de novo (só a resposta boa fica guardada)', async () => {
  const mesa = abrir();
  const original = mesa.janela.fetch;
  let chamadas = 0, modo = 'rede';
  mesa.janela.fetch = async (endereco, opcoes) => {
    if (String(endereco) !== '/api/integracao') return original(endereco, opcoes);
    chamadas += 1;
    if (modo === 'rede') throw new Error('sem rede');
    if (modo === '502') return {ok: false, status: 502, json: async () => ({})};
    return {ok: true, json: async () => ({envio_fluxo: true})};
  };
  const {Envio} = mesa.janela;
  assert.equal(await Envio.disponivel(), false, 'rede caída: sem envio em fluxo desta vez');
  modo = '502';
  assert.equal(await Envio.disponivel(), false, 'resposta 502: também não');
  modo = 'boa';
  assert.equal(await Envio.disponivel(), true, 'a consulta foi refeita e a resposta boa vale');
  assert.equal(chamadas, 3);
  modo = 'rede';
  assert.equal(await Envio.disponivel(), true, 'a resposta boa fica guardada: sem nova consulta');
  assert.equal(chamadas, 3);
});

// O OCR de um PDF digitalizado (um de 28 páginas leva vários minutos): o OCRmyPDF só avisa a fila no começo e no fim do reconhecimento (0 de N e N de N), e a tela
// mostrava «Lendo por OCR» com a barra em zero até o fim, que o dono leu como travamento. Aqui a linha diz há quanto tempo está em OCR, sem medidor parado.
const ocr = (etapa, pagina, paginas = 28) => ({lote: 'L1', estado: 'processando', arquivos: [{indice: 0, estado: 'ocr', etapa, pagina, paginas, extracao: null}]});
const PUBLICADO = {lote: 'L1', estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0, corpus_id: 'c1'}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 28}]};
async function comOcr(inicial, {idioma = 'pt'} = {}) {
  const relogio = {agora: 1_000_000, ticks: []}, rodada = {estado: inicial};
  const mesa = abrir({fila: () => (typeof rodada.estado === 'function' ? rodada.estado() : rodada.estado), idioma, relogio});   // uma função faz de consulta que responde ou falha
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('digitalizado.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  await livre(mesa);
  const medidor = () => linhas(mesa)[0].querySelector('[role="progressbar"]');
  return {mesa, relogio, rodada, promessa, li: () => linhas(mesa)[0], medidor, nota: () => mesa.$('alvo').querySelector('[aria-live="polite"]'),
    relogios: () => relogio.ticks.filter(Boolean).length,
    passar: async segundos => { relogio.agora += segundos * 1000; relogio.ticks.filter(Boolean).forEach(tique => tique()); await livre(mesa); }};
}

test('OCR sem página contada (0 de 28): sem medidor parado, diz há quanto tempo está em OCR e que leva minutos, e o tempo anda sozinho', async () => {
  const o = await comOcr(ocr('reconhecimento', 0));
  assert.equal(resultado(o.li()), 'Lendo por OCR há 0 s');
  assert.doesNotMatch(o.li().textContent, /0 de 28|pág\./, 'nenhuma contagem parada em zero');
  assert.equal(o.medidor().hidden, true, 'uma barra em zero lê como parada');
  assert.equal(o.li().dataset.semMedidor, 'true'); assert.equal(o.li().dataset.falha, 'false', 'esperar o OCR não é falha');
  assert.equal(o.li().querySelector('.envio-resultado').dataset.tom, 'neutro');
  assert.equal(o.nota().hidden, false);
  assert.match(o.nota().textContent, /^Arquivo escaneado grande leva minutos no OCR\. A leitura continua mesmo sem mostrar a página em que está\.$/);
  assert.equal(o.relogios(), 1, 'um relógio só, não um por consulta da fila');
  await o.passar(7); assert.equal(resultado(o.li()), 'Lendo por OCR há 7 s');
  await o.passar(185); assert.equal(resultado(o.li()), 'Lendo por OCR há 3 min 12 s');
  await o.passar(3533); assert.equal(resultado(o.li()), 'Lendo por OCR há 1 h 02 min');
  o.rodada.estado = PUBLICADO; await o.promessa;
  assert.match(resultado(o.li()), /Lida por OCR: confira números/);
  assert.equal(o.nota().hidden, true, 'a nota some quando nenhum arquivo espera o OCR');
  assert.equal(o.relogios(), 0, 'o relógio para quando o envio acaba');
});

test('a conferência da orientação conta páginas e a barra anda; o reconhecimento que vem depois não volta a uma barra em zero: o tempo conta desde que o arquivo entrou em OCR', async () => {
  const o = await comOcr(ocr('orientacao', 12));
  assert.equal(resultado(o.li()), 'Conferindo a orientação das páginas, pág. 12 de 28');
  assert.equal(o.medidor().getAttribute('aria-valuenow'), '43'); assert.equal(o.medidor().hidden, false);
  assert.equal(o.nota().hidden, true, 'há página contada: a nota não aparece'); assert.equal(o.relogios(), 0, 'e o relógio não corre');
  o.rodada.estado = ocr('orientacao', 28); await o.passar(0);
  assert.equal(resultado(o.li()), 'Conferindo a orientação das páginas, pág. 28 de 28');
  o.rodada.estado = ocr('reconhecimento', 0); await o.passar(75);
  assert.equal(resultado(o.li()), 'Lendo por OCR há 1 min 15 s', 'desde a entrada em OCR, e não desde o começo do reconhecimento');
  assert.equal(o.medidor().hidden, true); assert.equal(o.nota().hidden, false); assert.equal(o.relogios(), 1);
  // se a fila passar a contar as páginas do reconhecimento, a tela já mostra a contagem, a barra e deixa o relógio
  o.rodada.estado = ocr('reconhecimento', 14); await o.passar(0);
  assert.equal(resultado(o.li()), 'Lendo por OCR, pág. 14 de 28');
  assert.equal(o.medidor().getAttribute('aria-valuenow'), '50'); assert.equal(o.medidor().hidden, false);
  assert.equal(o.nota().hidden, true); assert.equal(o.relogios(), 0);
  o.rodada.estado = PUBLICADO; await o.promessa;
});

test('imagem avulsa em OCR (uma leitura só): o tempo, sem a nota do arquivo escaneado grande; se o arquivo volta à fila e entra de novo em OCR, o tempo recomeça', async () => {
  const o = await comOcr(ocr('paginas', 0, 1));
  assert.equal(resultado(o.li()), 'Lendo por OCR há 0 s'); assert.equal(o.nota().hidden, true);
  await o.passar(40); assert.equal(resultado(o.li()), 'Lendo por OCR há 40 s');
  o.rodada.estado = {lote: 'L1', estado: 'processando', arquivos: [{indice: 0, estado: 'enfileirado'}]}; await o.passar(30);
  assert.equal(resultado(o.li()), 'Na fila para leitura'); assert.equal(o.relogios(), 0);
  o.rodada.estado = ocr('paginas', 0, 1); await o.passar(0); await o.passar(5);
  assert.equal(resultado(o.li()), 'Lendo por OCR há 5 s', 'o tempo é desta vez em OCR, não o da primeira');
  o.rodada.estado = PUBLICADO; await o.promessa;
});

test('em inglês: a linha, a conferência da orientação e a nota', async () => {
  const o = await comOcr(ocr('orientacao', 12), {idioma: 'en'});
  assert.equal(resultado(o.li()), 'Checking page orientation, page 12 of 28');
  o.rodada.estado = ocr('reconhecimento', 0); await o.passar(192);
  assert.equal(resultado(o.li()), 'Reading with OCR for 3 min 12 s');
  assert.equal(o.nota().textContent, 'A large scanned file takes minutes in OCR. Reading continues even though the page it is on is not shown.');
  o.rodada.estado = PUBLICADO; await o.promessa;
});

test('o relógio não fica ligado se o envio termina de outro jeito (lote em falha na fila com o arquivo ainda "em OCR")', async () => {
  const o = await comOcr(ocr('reconhecimento', 0));
  assert.equal(o.relogios(), 1);
  o.rodada.estado = {lote: 'L1', estado: 'falha', motivo: 'O lote não foi cadastrado.', arquivos: []}; await o.promessa;
  assert.equal(o.relogios(), 0);
});

// Arquivo repetido (C4 do Trilho): a fila diz em «repetido» onde ele já estava. «nao_necessaria» é o sinal de que não foi lido de novo; se o envio anterior não
// cadastrar o arquivo, este é lido pelos estados normais e mostra o resultado normal. Hoje o duplicado aparecia como «✓ Pronto», como se tivesse sido lido.
const NA_FILA = {onde: 'fila', lote: 'L0', le_de_novo: false, mensagem: 'Este arquivo já está em outro envio desta apuração.'};
const JA_CADASTRADO = (extra = {}) => ({onde: 'cadastrado', documento_id: 'D003', le_de_novo: false, mensagem: 'Já cadastrado como D003.', ...extra});
const unico = arquivoDaFila => ({lote: 'L1', estado: 'processando', arquivos: [{indice: 0, ...arquivoDaFila}]});
const FIM = arquivoDaFila => ({lote: 'L1', estado: 'publicado', recibo: {recebidos: 1, novos: 0, duplicados: 1, corpus_id: 'c1'}, arquivos: [{indice: 0, ...arquivoDaFila}]});
async function enviarRepetido(inicial, idioma = 'pt') {
  const rodada = {estado: inicial};
  const mesa = abrir({fila: () => rodada.estado, idioma});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('repetido.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: [{indice: 0, estado: 'enfileirado', repetido: NA_FILA}]}});
  await livre(mesa);
  return {mesa, rodada, promessa, li: () => linhas(mesa)[0]};
}

test('repetido na fila: espera o envio anterior com aviso; quando ele cadastra, vira «não foi lido de novo» (não «Pronto»); com sinal e cor de aviso', async () => {
  const o = await enviarRepetido(unico({estado: 'enfileirado', repetido: NA_FILA}));
  assert.equal(resultado(o.li()), 'Já está em outro envio desta apuração; espera ele terminar para não ser lido duas vezes.');
  assert.equal(o.li().querySelector('.envio-resultado').dataset.tom, 'aviso'); assert.ok(o.li().querySelector('svg.estado-sinal'), 'o aviso leva sinal, não só cor');
  o.rodada.estado = FIM({estado: 'pronto', extracao: 'nao_necessaria', repetido: NA_FILA}); await o.promessa;
  assert.equal(resultado(o.li()), 'Já estava em outro envio desta apuração: não foi lido de novo.');
  assert.doesNotMatch(resultado(o.li()), /Pronto/); assert.equal(o.li().querySelector('.envio-resultado').dataset.tom, 'aviso');
  assert.equal(o.li().querySelector('[role="progressbar"]').getAttribute('aria-valuenow'), '100');
});

test('repetido já cadastrado: nasce pronto, sem leitura, e diz como qual documento está; com a leitura anterior em erro (le_de_novo) o aviso diz que será lido de novo e o resultado vem normal', async () => {
  const o = await enviarRepetido(unico({estado: 'pronto', extracao: 'nao_necessaria', repetido: JA_CADASTRADO()}));
  assert.equal(resultado(o.li()), 'Já estava cadastrado como D003: não foi lido de novo.');
  o.rodada.estado = FIM({estado: 'pronto', extracao: 'nao_necessaria', repetido: JA_CADASTRADO()}); await o.promessa;
  const reler = await enviarRepetido(unico({estado: 'enfileirado', repetido: JA_CADASTRADO({le_de_novo: true})}));
  assert.equal(resultado(reler.li()), 'Já estava cadastrado como D003, com leitura que deu erro; vai ser lido de novo.');
  reler.rodada.estado = unico({estado: 'extraindo', etapa: 'texto', pagina: 1, paginas: 3, repetido: JA_CADASTRADO({le_de_novo: true})}); await livre(reler.mesa);
  assert.equal(resultado(reler.li()), 'Lendo pág. 1 de 3', 'lido de novo: os estados normais');
  reler.rodada.estado = FIM({estado: 'pronto', extracao: 'extraido', paginas: 3, repetido: JA_CADASTRADO({le_de_novo: true})}); await reler.promessa;
  assert.equal(resultado(reler.li()), '✓ Pronto, 3 pág.'); assert.equal(reler.li().querySelector('.envio-resultado').dataset.tom, 'ok');
});

test('repetido na fila cujo envio anterior não cadastrou o arquivo: ele é lido de verdade e o resultado é o normal', async () => {
  const o = await enviarRepetido(unico({estado: 'enfileirado', repetido: NA_FILA}));
  o.rodada.estado = unico({estado: 'extraindo', etapa: 'texto', pagina: 2, paginas: 5, repetido: NA_FILA}); await livre(o.mesa);
  assert.equal(resultado(o.li()), 'Lendo pág. 2 de 5');
  o.rodada.estado = FIM({estado: 'pronto', extracao: 'extraido', paginas: 5, repetido: NA_FILA}); await o.promessa;
  assert.equal(resultado(o.li()), '✓ Pronto, 5 pág.'); assert.equal(o.li().querySelector('.envio-resultado').dataset.tom, 'ok');
});

test('sem «repetido» nada muda: pronto com «nao_necessaria» segue «Pronto»; em inglês, os quatro avisos', async () => {
  const sem = await enviarRepetido(unico({estado: 'pronto', extracao: 'nao_necessaria'}));
  assert.equal(resultado(sem.li()), '✓ Pronto');
  sem.rodada.estado = FIM({estado: 'pronto', extracao: 'nao_necessaria'}); await sem.promessa;
  const en = await enviarRepetido(unico({estado: 'enfileirado', repetido: NA_FILA}), 'en');
  assert.equal(resultado(en.li()), 'Already in another upload of this investigation; waiting for it to finish so it is not read twice.');
  en.rodada.estado = unico({estado: 'pronto', extracao: 'nao_necessaria', repetido: NA_FILA}); await livre(en.mesa);
  assert.equal(resultado(en.li()), 'Already in another upload of this investigation: not read again.');
  en.rodada.estado = unico({estado: 'pronto', extracao: 'nao_necessaria', repetido: JA_CADASTRADO()}); await livre(en.mesa);
  assert.equal(resultado(en.li()), 'Already registered as D003: not read again.');
  en.rodada.estado = unico({estado: 'enfileirado', repetido: JA_CADASTRADO({le_de_novo: true})}); await livre(en.mesa);
  assert.equal(resultado(en.li()), 'Already registered as D003, but its earlier reading failed; it will be read again.');
  en.rodada.estado = FIM({estado: 'pronto', extracao: 'extraido', paginas: 2}); await en.promessa;
});

// R1 da Coruja sobre a 2274900a: com a Mesa caída ou a rede fora, a consulta da fila falha e se repete, e a tela seguia contando «Lendo por OCR há 1 h 10 min» e
// dizendo que a leitura continua. Depois de algumas consultas seguidas que falham, a linha diz há quanto tempo não há contato, sem a nota; a primeira resposta boa
// devolve o estado de verdade, que a tela guardou.
const SEM_REDE = () => { throw new TypeError('Failed to fetch'); };

test('a Mesa cai no meio do OCR: a linha troca o tempo de OCR por «Sem contato com a Mesa há X», sem a nota, e o tempo conta desde a última resposta', async () => {
  const o = await comOcr(ocr('reconhecimento', 0));
  await o.passar(40);
  assert.equal(resultado(o.li()), 'Lendo por OCR há 40 s'); assert.equal(o.nota().hidden, false);
  o.rodada.estado = SEM_REDE; await livre(o.mesa);
  assert.equal(resultado(o.li()), 'Sem contato com a Mesa há 0 s');
  assert.equal(o.li().querySelector('.envio-resultado').dataset.tom, 'aviso'); assert.ok(o.li().querySelector('svg.estado-sinal'), 'o aviso leva sinal, não só cor');
  assert.equal(o.medidor().hidden, true, 'sem barra'); assert.equal(o.li().dataset.semMedidor, 'true'); assert.equal(o.li().dataset.falha, 'false', 'aviso, não falha');
  assert.equal(o.nota().hidden, true, 'a nota que diz que a leitura continua some');
  await o.passar(7); assert.equal(resultado(o.li()), 'Sem contato com a Mesa há 7 s');
  await o.passar(4193); assert.equal(resultado(o.li()), 'Sem contato com a Mesa há 1 h 10 min');
  assert.doesNotMatch(resultado(o.li()), /OCR/); assert.equal(o.nota().hidden, true);
  assert.equal(o.relogios(), 1, 'o tempo segue andando para contar o silêncio, e só um relógio');
  o.rodada.estado = PUBLICADO; await o.promessa; assert.equal(o.relogios(), 0);
});

test('uma consulta que falha e logo passa não mexe na linha: só depois de falhas seguidas é que não há contato', async () => {
  const o = await comOcr(ocr('reconhecimento', 0));
  await o.passar(10);
  let consultas = 0;
  o.rodada.estado = () => { consultas += 1; if (consultas <= 2) throw new TypeError('Failed to fetch'); return ocr('reconhecimento', 0); };
  await livre(o.mesa);
  assert.ok(consultas > 2, 'as duas primeiras falharam e a terceira respondeu');
  assert.equal(resultado(o.li()), 'Lendo por OCR há 10 s'); assert.equal(o.nota().hidden, false);
  o.rodada.estado = PUBLICADO; await o.promessa;
});

test('a Mesa volta: a linha mostra o estado da fila de novo (a contagem se houver) e a nota; o fim chega pelos estados de sempre', async () => {
  const o = await comOcr(ocr('reconhecimento', 0));
  await o.passar(30);
  o.rodada.estado = SEM_REDE; await livre(o.mesa);
  await o.passar(90); assert.match(resultado(o.li()), /^Sem contato com a Mesa há 1 min 30 s$/);
  o.rodada.estado = ocr('reconhecimento', 14); await livre(o.mesa);
  assert.equal(resultado(o.li()), 'Lendo por OCR, pág. 14 de 28'); assert.equal(o.medidor().hidden, false); assert.equal(o.nota().hidden, true);
  assert.equal(o.relogios(), 0);
  o.rodada.estado = SEM_REDE; await livre(o.mesa);
  assert.equal(resultado(o.li()), 'Sem contato com a Mesa há 0 s', 'também com a contagem de páginas: a última página vista não vale sem contato');
  assert.equal(o.medidor().hidden, true);
  o.rodada.estado = ocr('reconhecimento', 0); await livre(o.mesa);
  assert.equal(resultado(o.li()), 'Lendo por OCR há 2 min 00 s', 'o tempo de OCR segue contado desde a entrada, e não zera com o silêncio');
  assert.equal(o.nota().hidden, false);
  o.rodada.estado = PUBLICADO; await o.promessa;
  assert.equal(resultado(o.li()), 'Lida por OCR: confira números'); assert.equal(o.relogios(), 0);
});

test('sem contato vale também para a fila e a leitura do texto, e não mexe no que já terminou; em inglês', async () => {
  const lote = estados => ({lote: 'L1', estado: 'processando', arquivos: estados.map((a, indice) => ({indice, ...a}))});
  const rodada = {estado: lote([{estado: 'pronto', extracao: 'extraido', paginas: 2}, {estado: 'extraindo', etapa: 'texto', pagina: 1, paginas: 4}, {estado: 'enfileirado'}])};
  const mesa = abrir({idioma: 'en', fila: () => (typeof rodada.estado === 'function' ? rodada.estado() : rodada.estado)});
  const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('a.pdf'), arquivo('b.pdf'), arquivo('c.pdf')], alvo: mesa.$('alvo')});
  await livre(mesa);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
  await livre(mesa);
  const [pronto, lendo, fila] = linhas(mesa);
  assert.equal(resultado(lendo), 'Reading page 1 of 4'); assert.equal(resultado(fila), 'Queued for reading');
  rodada.estado = SEM_REDE; await livre(mesa);
  assert.match(resultado(lendo), /^No contact with the Mesa for \d+ s$/); assert.match(resultado(fila), /^No contact with the Mesa for \d+ s$/);
  assert.equal(resultado(pronto), '✓ Ready, 2 pp.', 'o arquivo que já terminou segue como estava');
  rodada.estado = {...lote([{estado: 'pronto', extracao: 'extraido', paginas: 2}, {estado: 'pronto', extracao: 'extraido', paginas: 4}, {estado: 'pronto', extracao: 'extraido', paginas: 1}]),
    estado: 'publicado', recibo: {recebidos: 3, novos: 3, duplicados: 0, corpus_id: 'c1'}};
  await promessa;
  assert.equal(resultado(lendo), '✓ Ready, 4 pp.'); assert.equal(resultado(fila), '✓ Ready, 1 pp.');
});

test('lote que a fila não conhece mais continua «sem acompanhamento»: a rede caída não encerra o laço, mas a resposta de erro sim', async () => {
  const o = await comOcr(ocr('reconhecimento', 0));
  o.rodada.estado = SEM_REDE; await livre(o.mesa);
  assert.match(resultado(o.li()), /^Sem contato com a Mesa há /);
  o.mesa.janela.fetch = async () => ({ok: false, status: 404, json: async () => ({erro: 'Lote desconhecido.'})});
  await o.promessa;
  assert.equal(resultado(o.li()), 'Recebido. Não foi possível acompanhar a leitura; confira em Documentos.');
  assert.equal(o.relogios(), 0);
});

test('CSV acima do teto de células: a linha mostra o motivo que diz o que fazer, em português e em inglês pelo código', async () => {
  const frase = 'Tem 1000001 células preenchidas, acima do limite de 1 milhão; envie um recorte com menos colunas ou menos linhas (por exemplo, só as colunas da pergunta). O original fica preservado.';
  for (const [idioma, esperado] of [['pt', frase], ['en', 'It has 1000001 filled cells, above the limit of 1 million; send a cut with fewer columns or fewer rows (for example, only the columns of the question). The original was kept.']]) {
    const mesa = abrir({idioma, fila: () => ({lote: 'L1', estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0}, arquivos: [
      {indice: 0, estado: 'pronto', extracao: 'erro', motivo: frase, codigo: 'csv_celulas', parametros: {celulas: 1000001}}]})});
    const promessa = mesa.janela.Envio.enviar({escopo: {caso: 'alfa'}, arquivos: [arquivo('gastos.csv')], alvo: mesa.$('alvo')});
    await livre(mesa);
    mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', estado: 'enfileirado', arquivos: []}});
    await promessa;
    const [linha] = linhas(mesa);
    assert.equal(resultado(linha).trim().endsWith(esperado), true, `${idioma}: ${resultado(linha)}`);
    assert.equal(linha.querySelector('.envio-resultado').dataset.tom, 'erro');
  }
});
