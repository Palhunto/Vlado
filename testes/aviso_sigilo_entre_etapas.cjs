'use strict';
// A caixa do aviso de sigilo quando a tela troca de etapa (campanha de testes reais, 18/12). Na Nova apuração a pessoa marca a caixa no passo 2 e envia; o servidor guarda a confirmação com o
// primeiro lote, e a tela passa à apuração criada (passo 3). Ali a caixa voltava DESMARCADA e a área de envio BLOQUEADA (a pessoa tinha de marcar de novo) até o inventário responder, e o inventário
// da apuração que acabou de nascer só existe depois da publicação do lote. O mesmo acontecia a cada releitura do acervo de uma apuração já confirmada: o aviso forte e o bloqueio piscavam enquanto
// o inventário vinha. Aqui: o que a tela já sabe da mesma apuração não se esquece; só o servidor muda isso (docs/design/componentes.md#aviso-sigilo). DOM sintético (dom_minimo).
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const CASO_NOVO = 'apuracao_' + 'a'.repeat(32);

// `inventario(caso)` responde a leitura do acervo; `segurar` guarda as leituras até `liberar()` (o inventário que demora).
function abrir({url = 'http://127.0.0.1:8765/', confirmado = true, segurar = false} = {}) {
  const pedidos = [], segurados = [], estado = {segurar, confirmado}, catalogo = [ALFA];
  class XHR {
    constructor() { this.ouvintes = {}; this.upload = {addEventListener() {}}; pedidos.push(this); }
    open() {} setRequestHeader() {} addEventListener(tipo, f) { this.ouvintes[tipo] = f; } send(corpo) { this.corpo = corpo; }
    responder(status, corpo) { this.status = status; this.responseText = JSON.stringify(corpo); this.ouvintes.load(); }
  }
  const mesa = criarMesa({catalogo, url,
    api: (operacao, dados) => {
      if (operacao !== 'inventario') return ({'codex-listar': {conversas: []}}[operacao] || {});
      const corpo = {caso_id: dados?.caso || CASO_NOVO, corpus_id: 'c1', total_documentos: 1, documentos: [],
        aviso_sigilo: {versao: 1, confirmado: estado.confirmado, confirmado_em_utc: estado.confirmado ? '2026-12-18T10:00:00+00:00' : null}};
      return estado.segurar ? new Promise(resolver => segurados.push(() => resolver(corpo))) : corpo;
    },
    preparar: janela => {
      janela.XMLHttpRequest = XHR; janela.TextEncoder = TextEncoder;
      janela.setTimeout = (funcao, ms, ...resto) => (ms === 1500 ? setImmediate(funcao) : setTimeout(funcao, ms, ...resto));
      const original = janela.fetch;
      janela.fetch = async (endereco, opcoes) => {
        if (String(endereco) === '/api/integracao') return {ok: true, json: async () => ({envio_fluxo: true})};
        if (String(endereco) === '/api/catalogo') return {ok: true, json: async () => ({casos: catalogo})};
        // o catálogo só ganha a apuração nova quando o lote é publicado (depois da leitura dos arquivos)
        if (String(endereco).startsWith('/api/fila?lote=') && !catalogo.some(c => c.id === CASO_NOVO)) catalogo.push({id: CASO_NOVO, titulo: 'Transporte escolar', rodadas: []});
        if (String(endereco).startsWith('/api/fila?lote=')) return {ok: true, json: async () => ({lote: {lote: 'L1', caso: CASO_NOVO, estado: 'publicado', recibo: {recebidos: 1, novos: 1, duplicados: 0, corpus_id: 'c1'}, arquivos: [{indice: 0, estado: 'pronto', extracao: 'extraido', paginas: 2}]}})};
        return original(endereco, opcoes);
      };
    }});
  const liberar = async () => { segurados.splice(0).forEach(f => f()); await mesa.esperar(10); };
  return {...mesa, pedidos, estado, liberar, pendentes: () => segurados.length};
}
const marcar = (mesa, valor) => { const caixa = mesa.$('docs-sigilo-caixa'); caixa.checked = valor; caixa.dispatchEvent(new Evento('change', {bubbles: true})); };
const forte = mesa => mesa.$('documentos-aviso').querySelector('.docs-sigilo');
const bloqueada = mesa => mesa.$('documentos-zona').getAttribute('aria-disabled') === 'true';
// A área também fica desabilitada enquanto o envio do primeiro lote não termina (um envio por vez): o que o passo 3 mede aqui é o AVISO de sigilo, que fala por `sigilo.bloqueada()` e pela frase da área.
const bloqueadaPeloAviso = mesa => mesa.avaliar('window.Documentos.sigilo.bloqueada()');
const fraseDaArea = mesa => mesa.$('documentos-zona').querySelector('.docs-zona-bloqueio').textContent;

// A Nova apuração até o primeiro envio aceito pelo servidor (o lote entrou na fila): a apuração nasceu e a tela passou ao passo 3.
async function primeiroLoteAceito(opcoes) {
  const mesa = abrir(opcoes); await mesa.esperar(14);
  mesa.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.dispatchEvent(new Event('sessao-pronta'));"); await mesa.esperar(6);
  mesa.$('inicio-nova').click(); await mesa.esperar(4);
  mesa.$('nova-nome').value = 'Transporte escolar'; mesa.$('nova-nome').dispatchEvent(new Evento('input', {bubbles: true}));
  mesa.$('nova-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await mesa.esperar(8);
  assert.ok(forte(mesa), 'o passo 2 mostra o aviso forte'); assert.equal(bloqueada(mesa), true, 'e a área de envio bloqueada até a caixa');
  marcar(mesa, true); assert.equal(bloqueada(mesa), false);
  const soltar = new Evento('drop', {bubbles: true, cancelable: true}); soltar.dataTransfer = {files: [{name: 'primeiro.pdf', size: 500}]};
  mesa.$('documentos-zona').dispatchEvent(soltar); await mesa.esperar(10);
  const manifesto = JSON.parse(Buffer.from(mesa.pedidos[0].corpo.partes[0]).toString('utf8'));
  assert.equal(manifesto.aviso_sigilo, 1, 'o primeiro lote leva a versão do aviso'); assert.equal(manifesto.novo, true);
  mesa.pedidos[0].responder(200, {estado: 'enfileirado', lote: {lote: 'L1', caso: CASO_NOVO, estado: 'enfileirado', arquivos: []}});
  await mesa.esperar(14);
  return mesa;
}

test('o primeiro lote aceito leva a confirmação à apuração criada: no passo 3 o aviso forte não volta nem a área bloqueia, mesmo com o inventário demorando', async () => {
  const mesa = await primeiroLoteAceito({segurar: true});
  assert.equal(mesa.avaliar('window.contextoCaso()'), CASO_NOVO, 'a tela passou à apuração criada');
  assert.ok(mesa.pendentes() > 0, 'o inventário dela ainda não respondeu');
  assert.equal(forte(mesa) === null, true, 'sem o aviso forte: a confirmação dada no passo 2 vale');
  assert.equal(mesa.$('docs-sigilo-caixa') === null, true);
  assert.equal(bloqueadaPeloAviso(mesa), false, 'o aviso não bloqueia a área: não é preciso marcar de novo');
  assert.doesNotMatch(fraseDaArea(mesa), /Confirme acima/, 'se a área diz algo, é do envio em andamento, não da confirmação');
  assert.deepEqual({caso: mesa.avaliar('window.Documentos.sigilo.estado().caso'), confirmado: mesa.avaliar('window.Documentos.sigilo.estado().confirmado')}, {caso: CASO_NOVO, confirmado: true});
  await mesa.liberar();
  assert.equal(forte(mesa) === null, true); assert.equal(bloqueadaPeloAviso(mesa), false, 'o inventário confirma o que a tela já sabia');
  assert.deepEqual(mesa.erros, []);
});

test('o servidor que ainda não guardou a confirmação decide: o aviso forte volta, mas com a caixa que a pessoa marcou ainda marcada e a área livre', async () => {
  const mesa = await primeiroLoteAceito({confirmado: false});
  assert.ok(forte(mesa), 'o inventário disse que não está confirmado: o aviso forte fica à vista');
  assert.equal(mesa.$('docs-sigilo-caixa').checked, true, 'a caixa não desmarca sozinha');
  assert.equal(bloqueada(mesa), false, 'e o envio seguinte segue livre, levando a versão');
  assert.deepEqual(mesa.erros, []);
});

test('o que vale no passo 3 é só da apuração criada: outra apuração pede a sua confirmação, e sem a caixa marcada nada é herdado', async () => {
  const mesa = await primeiroLoteAceito({segurar: true});
  mesa.avaliar("window.Documentos.sigilo.definir({versao: 1, confirmado: false, confirmado_em_utc: null}, 'alfa');");
  assert.ok(forte(mesa), 'alfa nunca foi confirmada por esta pessoa'); assert.equal(mesa.$('docs-sigilo-caixa').checked, false); assert.equal(bloqueada(mesa), true);
  // uma Nova apuração em que a pessoa não marcou nada: `adotar` não confirma por ela
  const outra = abrir(); await outra.esperar(14);
  outra.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.dispatchEvent(new Event('sessao-pronta'));"); await outra.esperar(6);
  outra.avaliar("window.Documentos.sigilo.adotar('apuracao_' + 'b'.repeat(32));");
  assert.deepEqual({caso: outra.avaliar('window.Documentos.sigilo.estado().caso'), confirmado: outra.avaliar('window.Documentos.sigilo.estado().confirmado')}, {caso: '', confirmado: false});
});

test('reler o acervo de uma apuração já confirmada não devolve o aviso forte nem bloqueia o envio durante a leitura', async () => {
  const mesa = abrir({url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa'}); await mesa.esperar(16);
  // a versão do aviso vem da conta (/api/sessao, ou /api/integracao no modo local): sem o estado do servidor na releitura é ela que a tela tem
  mesa.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.dispatchEvent(new Event('sessao-pronta'));"); await mesa.esperar(6);
  assert.equal(forte(mesa) === null, true, 'confirmada: só o rodapé'); assert.equal(bloqueada(mesa), false);
  mesa.estado.segurar = true;
  mesa.avaliar("window.dispatchEvent(new CustomEvent('acervo-alterado', {detail: {}}));"); await mesa.esperar(8);
  assert.ok(mesa.pendentes() > 0, 'a releitura do inventário está no ar');
  assert.equal(forte(mesa) === null, true, 'o aviso forte não pisca durante a leitura'); assert.equal(bloqueada(mesa), false, 'a área de envio não bloqueia durante a leitura');
  await mesa.liberar();
  assert.equal(forte(mesa) === null, true); assert.equal(bloqueada(mesa), false);
  // trocar de apuração continua partindo de nada confirmado até o servidor dizer (o aviso forte e a área bloqueada)
  mesa.estado.segurar = false; mesa.estado.confirmado = false;
  mesa.avaliar("window.Documentos.sigilo.definir({versao: 1, confirmado: false, confirmado_em_utc: null}, 'beta');");
  assert.ok(forte(mesa)); assert.equal(bloqueada(mesa), true);
  assert.deepEqual(mesa.erros, []);
});
