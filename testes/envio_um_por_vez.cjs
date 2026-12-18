'use strict';
// Um envio por vez (campanha de testes reais, 18/12). Com o envio de uma apuração ainda subindo (a leitura por OCR leva minutos), a pessoa começou outra apuração, marcou a caixa do aviso de sigilo
// e escolheu os arquivos: o seletor aceitou, NENHUM lote foi criado e a tela não disse nada (seguiu mostrando o progresso do envio da anterior); e a frase «Confirme acima que os documentos são
// públicos…» ficava à vista. Agora a área de envio diz que há um envio em andamento (de qual apuração) e que os arquivos escolhidos não foram enviados, e a frase da confirmação não aparece
// enquanto não há como enviar. Acabado o envio, a área volta e o mesmo gesto envia. DOM sintético (dom_minimo).
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const CASO_F = 'apuracao_' + 'f'.repeat(32), CASO_G = 'apuracao_' + 'e'.repeat(32);
const FRASE_SIGILO = /Confirme acima que os documentos são públicos ou sintéticos para enviar\.|Confirm above that the documents are public or synthetic to upload\./;

// `lotes`: o que a fila diz de cada lote (processando até a pessoa do teste o publicar com `publicar(id)`).
function abrir({url = 'http://127.0.0.1:8765/?area=documentos&caso=alfa', idioma = 'pt'} = {}) {
  const pedidos = [], catalogo = [ALFA], lotes = new Map();
  class XHR {
    constructor() { this.ouvintes = {}; this.upload = {addEventListener() {}}; pedidos.push(this); }
    open() {} setRequestHeader() {} addEventListener(tipo, f) { this.ouvintes[tipo] = f; } send(corpo) { this.corpo = corpo; }
    responder(status, corpo) { this.status = status; this.responseText = JSON.stringify(corpo); this.ouvintes.load(); }
  }
  const mesa = criarMesa({catalogo, url, idioma, armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {},
    api: (operacao, dados) => (operacao === 'inventario'
      ? {caso_id: dados?.caso, corpus_id: 'c1', total_documentos: 1, documentos: [], aviso_sigilo: {versao: 1, confirmado: dados?.caso === 'alfa', confirmado_em_utc: dados?.caso === 'alfa' ? '2026-12-18T10:00:00+00:00' : null}}
      : ({'codex-listar': {conversas: []}}[operacao] || {})),
    preparar: janela => {
      janela.XMLHttpRequest = XHR; janela.TextEncoder = TextEncoder;
      janela.setTimeout = (funcao, ms, ...resto) => (ms === 1500 ? setImmediate(funcao) : setTimeout(funcao, ms, ...resto));   // a consulta da fila a cada volta
      const original = janela.fetch;
      janela.fetch = async (endereco, opcoes) => {
        const texto = String(endereco);
        if (texto === '/api/integracao') return {ok: true, json: async () => ({envio_fluxo: true})};
        if (texto === '/api/catalogo') return {ok: true, json: async () => ({casos: catalogo})};
        if (texto.startsWith('/api/fila?lote=')) {
          const lote = lotes.get(decodeURIComponent(texto.split('=')[1]));
          if (!lote) return {ok: false, json: async () => ({erro: 'Lote desconhecido.'})};
          if (lote.publicado && !catalogo.some(c => c.id === lote.caso)) catalogo.push({id: lote.caso, titulo: lote.titulo, rodadas: []});   // o catálogo ganha a apuração nova na publicação
          return {ok: true, json: async () => ({lote: lote.publicado
            ? {lote: lote.id, caso: lote.caso, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0, corpus_id: 'c1'}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 2}]}
            : {lote: lote.id, caso: lote.caso, estado: 'processando', arquivos: [{indice: 0, estado: 'ocr', etapa: 'ocr', pagina: 3, paginas: 28}]}})};
        }
        return original(endereco, opcoes);
      };
    }});
  // o servidor aceita o lote (o POST) e o põe na fila; a fila o publica quando o teste mandar
  const aceitar = async (pedido, {id, caso, titulo}) => {
    lotes.set(id, {id, caso, titulo, publicado: false});
    pedido.responder(200, {estado: 'enfileirado', lote: {lote: id, caso, estado: 'enfileirado', arquivos: []}});
    await mesa.esperar(14);
  };
  const publicar = async id => { lotes.get(id).publicado = true; await mesa.esperar(24); };
  return {...mesa, pedidos, aceitar, publicar};
}
const zona = mesa => mesa.$('documentos-zona');
const parada = mesa => zona(mesa).getAttribute('aria-disabled') === 'true';
const frase = mesa => { const p = zona(mesa).querySelector('.docs-zona-bloqueio'); return p && !p.hidden ? p.textContent : ''; };
const convite = mesa => { const p = zona(mesa).querySelector('.docs-zona-chamada'); return !!p && !p.hidden; };
const soltar = async (mesa, nome) => {
  const evento = new Evento('drop', {bubbles: true, cancelable: true}); evento.dataTransfer = {files: [{name: nome, size: 500}]};
  zona(mesa).dispatchEvent(evento); await mesa.esperar(10);
};
const manifestoDe = pedido => JSON.parse(Buffer.from(pedido.corpo.partes[0]).toString('utf8'));
const marcar = (mesa, valor) => { const caixa = mesa.$('docs-sigilo-caixa'); caixa.checked = valor; caixa.dispatchEvent(new Evento('change', {bubbles: true})); };
// A Nova apuração até o primeiro lote aceito (a apuração nasceu e o lote segue na fila).
async function novaApuracao(mesa, nome, {marcarCaixa = true} = {}) {
  mesa.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.dispatchEvent(new Event('sessao-pronta'));"); await mesa.esperar(6);
  mesa.$('inicio-nova').click(); await mesa.esperar(4);
  mesa.$('nova-nome').value = nome; mesa.$('nova-nome').dispatchEvent(new Evento('input', {bubbles: true}));
  mesa.$('nova-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await mesa.esperar(8);
  if (marcarCaixa) marcar(mesa, true);
}

test('com um envio em andamento a área de envio diz isso, nomeia a apuração e não manda um segundo lote; terminado o envio, o mesmo gesto envia', async () => {
  const mesa = abrir(); await mesa.esperar(16);
  assert.equal(parada(mesa), false, 'sem envio nenhum a área está livre'); assert.equal(convite(mesa), true);
  await soltar(mesa, 'primeiro.pdf');
  assert.equal(mesa.pedidos.length, 1, 'o primeiro lote foi para o servidor');
  await mesa.aceitar(mesa.pedidos[0], {id: 'L1', caso: 'alfa', titulo: 'Pauta Alfa'});
  assert.equal(mesa.avaliar('window.Documentos.ocupado()'), true, 'o envio segue na fila (leitura por OCR)');
  assert.equal(parada(mesa), true, 'a área fica desabilitada'); assert.equal(convite(mesa), false, 'sem o convite «Arraste arquivos para cá»');
  assert.match(frase(mesa), /^Há um envio em andamento, da apuração «Pauta Alfa»\. Aguarde o recibo dele para enviar mais arquivos\.$/);
  // o seletor aceita os arquivos de um segundo gesto, mas nada vai para o servidor, e a tela diz isso
  await soltar(mesa, 'segundo.pdf');
  assert.equal(mesa.pedidos.length, 1, 'nenhum segundo lote');
  assert.match(frase(mesa), /Aguarde o recibo dele para enviar mais arquivos\. Os arquivos escolhidos não foram enviados\.$/);
  // o recibo do primeiro chega: a área volta, e o mesmo gesto agora envia
  await mesa.publicar('L1');
  assert.equal(mesa.avaliar('window.Documentos.ocupado()'), false);
  assert.equal(parada(mesa), false, 'a área volta'); assert.equal(convite(mesa), true); assert.equal(frase(mesa), '');
  await soltar(mesa, 'segundo.pdf');
  assert.equal(mesa.pedidos.length, 2, 'agora o segundo lote vai');
  assert.deepEqual(mesa.erros, []);
});

test('a Nova apuração que começa com o envio da anterior em andamento: a área diz de qual envio se trata, a frase da confirmação não aparece (com a caixa marcada ou não), e nada vai até o recibo', async () => {
  const mesa = abrir({url: 'http://127.0.0.1:8765/'}); await mesa.esperar(16);
  await novaApuracao(mesa, 'Transporte escolar');
  await soltar(mesa, 'primeiro.pdf');
  assert.equal(manifestoDe(mesa.pedidos[0]).novo, true);
  await mesa.aceitar(mesa.pedidos[0], {id: 'L1', caso: CASO_F, titulo: 'Transporte escolar'});
  assert.equal(mesa.avaliar('window.contextoCaso()'), CASO_F, 'a apuração nasceu e o lote dela segue na fila');
  // a segunda apuração, enquanto a primeira ainda lê os arquivos
  await novaApuracao(mesa, 'Merenda escolar', {marcarCaixa: false});
  assert.equal(mesa.avaliar('window.contextoCaso()'), '', 'sem apuração escolhida: a segunda nasce no primeiro envio');
  assert.ok(mesa.$('docs-sigilo-caixa'), 'o passo 2 pede a confirmação do aviso dela'); assert.equal(mesa.$('docs-sigilo-caixa').checked, false);
  assert.equal(parada(mesa), true);
  assert.match(frase(mesa), /^Há um envio em andamento, da apuração «Transporte escolar»\./, 'sem caixa marcada a área também diz do envio em andamento');
  assert.doesNotMatch(frase(mesa), FRASE_SIGILO, 'a frase da confirmação não vale enquanto não há como enviar');
  marcar(mesa, true);
  assert.equal(parada(mesa), true, 'caixa marcada, mas o envio da anterior segue: a área continua parada');
  assert.match(frase(mesa), /^Há um envio em andamento, da apuração «Transporte escolar»\./);
  assert.doesNotMatch(frase(mesa), FRASE_SIGILO, 'com a caixa marcada a frase da confirmação não fica na tela');
  await soltar(mesa, 'segundo.pdf');
  assert.equal(mesa.pedidos.length, 1, 'nenhum lote da segunda apuração foi para o servidor');
  assert.match(frase(mesa), /Os arquivos escolhidos não foram enviados\.$/, 'e a tela diz que os arquivos não foram enviados');
  // o recibo da primeira chega: a segunda segue com a caixa marcada, e o envio dela leva o aviso
  await mesa.publicar('L1');
  assert.equal(parada(mesa), false, 'a área volta sem a pessoa marcar de novo'); assert.equal(frase(mesa), '');
  await soltar(mesa, 'segundo.pdf');
  assert.equal(mesa.pedidos.length, 2, 'a segunda apuração é enviada');
  const manifesto = manifestoDe(mesa.pedidos[1]);
  assert.equal(manifesto.novo, true); assert.equal(manifesto.titulo, 'Merenda escolar'); assert.equal(manifesto.aviso_sigilo, 1);
  assert.deepEqual(mesa.erros, []);
});

test('sem envio em andamento a frase da confirmação continua a mesma: só com a caixa desmarcada', async () => {
  const mesa = abrir({url: 'http://127.0.0.1:8765/'}); await mesa.esperar(16);
  await novaApuracao(mesa, 'Transporte escolar', {marcarCaixa: false});
  assert.equal(parada(mesa), true); assert.match(frase(mesa), FRASE_SIGILO);
  marcar(mesa, true);
  assert.equal(parada(mesa), false); assert.equal(frase(mesa), '', 'caixa marcada e nenhum envio: a frase some');
  marcar(mesa, false);
  assert.match(frase(mesa), FRASE_SIGILO, 'desmarcada, volta');
});

test('em inglês: a frase, o título da apuração e o aviso de que os arquivos não foram enviados', async () => {
  const mesa = abrir({idioma: 'en'}); await mesa.esperar(16);
  await soltar(mesa, 'primeiro.pdf');
  await mesa.aceitar(mesa.pedidos[0], {id: 'L1', caso: 'alfa', titulo: 'Pauta Alfa'});
  assert.equal(frase(mesa), 'An upload is in progress, for the investigation “Pauta Alfa”. Wait for its receipt to upload more files.');
  await soltar(mesa, 'segundo.pdf');
  assert.match(frase(mesa), /Wait for its receipt to upload more files\. The files you chose were not uploaded\.$/);
  await mesa.publicar('L1');   // o envio termina: a consulta da fila não fica rodando depois do teste
});
