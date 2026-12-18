'use strict';
// OCR das imagens avulsas no envio (PROD-06; interface/documentos.js, envio.js; contrato do Prumo, CONTRATO_PRODUTO_ONDA4): a caixa "Ler o texto das imagens (OCR)", marcada por padrão quando o OCR
// existe (decisão do Maestro, 18/12), com o aviso do próprio OCR embaixo; desligada e com o motivo quando o inventário diz ocr_imagens.disponivel: false; o envio leva `ocr_imagens` como booleano estrito (e só se o servidor anunciou
// o campo); o recibo diz o que o OCR fez ("2 imagens lidas, 1 sem texto, 1 pendente (sem Tesseract)"). Servidor simulado pelo contrato. DOM sintético.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const AVISO = 'Texto de reconhecimento automatico (OCR), sujeito a erros; conferir no original antes de usar como evidencia.';
const MOTIVO = 'O OCR de imagens não está disponível neste computador (Tesseract não encontrado). As imagens serão guardadas, mas o texto delas não será lido.';
const CONFIRMADO = {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'};
const inventario = ocr => ({caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 0, documentos: [], aviso_sigilo: CONFIRMADO, ...(ocr === undefined ? {} : {ocr_imagens: ocr})});

function abrir({ocr = {disponivel: true, motivo: null, aviso: AVISO}, fluxo = true, idioma = 'pt'} = {}) {
  const pedidos = [], chamadas = [];
  class XHR {
    constructor() { this.ouvintes = {}; this.upload = {addEventListener() {}}; pedidos.push(this); }
    open() {} setRequestHeader() {} addEventListener(tipo, f) { this.ouvintes[tipo] = f; } send(corpo) { this.corpo = corpo; }
    responder(status, corpo) { this.status = status; this.responseText = JSON.stringify(corpo); this.ouvintes.load(); }
  }
  const mesa = criarMesa({papel: 'admin', desktop: true, idioma, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: (operacao, dados) => { chamadas.push({operacao, dados}); return ({inventario: inventario(ocr === 'ausente' ? undefined : ocr), 'codex-listar': {conversas: []}, cadastrar: {recebidos: 1, novos: 1, duplicados: 0, arquivos: [{nome_recebido: 'foto.png', estado: 'pronto'}], caso_id: 'alfa', corpus_id: 'c1'}}[operacao] || {}); },
    preparar: janela => {
      janela.XMLHttpRequest = XHR; janela.TextEncoder = TextEncoder;
      const original = janela.fetch;
      janela.fetch = async (endereco, opcoes) => String(endereco) === '/api/integracao' ? {ok: true, json: async () => ({envio_fluxo: fluxo})} : original(endereco, opcoes);
    }});
  return {...mesa, pedidos, chamadas};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const soltar = (mesa, arquivos = [{name: 'foto.png', size: 500}]) => { const e = new Evento('drop', {bubbles: true, cancelable: true}); e.dataTransfer = {files: arquivos}; mesa.$('documentos-zona').dispatchEvent(e); return e; };
const caixa = mesa => mesa.$('documentos-ocr-caixa');
const marcar = (mesa, v) => { caixa(mesa).checked = v; caixa(mesa).dispatchEvent(new Evento('change', {bubbles: true})); };
const manifesto = p => JSON.parse(Buffer.from(p.corpo.partes[0]).toString('utf8'));

test('a caixa "Ler o texto das imagens (OCR)" vem marcada quando o OCR existe, com o aviso do próprio OCR embaixo e ligada ao texto por aria-describedby', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  const host = mesa.$('documentos-ocr'); assert.equal(host.hidden, false);
  assert.equal(caixa(mesa).checked, true, 'marcada por padrão'); assert.equal(caixa(mesa).disabled, false);
  assert.match(texto(host), /^Ler o texto das imagens \(OCR\)/); assert.match(texto(host), /Texto de reconhecimento automatico \(OCR\), sujeito a erros; conferir no original antes de usar como evidencia\./);
  assert.equal(caixa(mesa).getAttribute('aria-describedby'), 'documentos-ocr-nota');
  assert.deepEqual(mesa.erros, []);
});

test('sem Tesseract (disponivel: false) a caixa vem desligada e o motivo aparece embaixo; o envio manda ocr_imagens: false', async () => {
  const mesa = abrir({ocr: {disponivel: false, motivo: MOTIVO, aviso: AVISO}}); await mesa.esperar(14);
  assert.equal(caixa(mesa).disabled, true); assert.equal(caixa(mesa).checked, false);
  assert.match(texto(mesa.$('documentos-ocr')), /O OCR de imagens não está disponível neste computador \(Tesseract não encontrado\)\. As imagens serão guardadas, mas o texto delas não será lido\./);
  marcar(mesa, true); assert.strictEqual(mesa.janela.Documentos.ocr.valor(), false, 'não se pede o que não existe');
  soltar(mesa); await mesa.esperar(10);
  assert.strictEqual(manifesto(mesa.pedidos[0]).ocr_imagens, false, 'booleano estrito, nunca "sim" nem null');
});

test('o envio leva ocr_imagens como booleano estrito: true com a caixa marcada, false desmarcada; vale na linha de manifesto do envio em fluxo', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  soltar(mesa); await mesa.esperar(10);
  assert.strictEqual(manifesto(mesa.pedidos[0]).ocr_imagens, true, 'o padrão, com o OCR disponível, é true');
  marcar(mesa, false); mesa.pedidos[0].responder(200, {}); await mesa.esperar(6);
  soltar(mesa); await mesa.esperar(12);
  const ultimo = mesa.pedidos.at(-1); assert.strictEqual(manifesto(ultimo).ocr_imagens, false); assert.equal(manifesto(ultimo).caso, 'alfa');
});

test('o envio em JSON (sem o envio em fluxo) leva o mesmo booleano em cadastrar', async () => {
  const mesa = abrir({fluxo: false}); await mesa.esperar(14); mesa.avaliar('window.encodeFile = async f => ({nome: f.name, base64: "AAAA"});');
  soltar(mesa); await mesa.esperar(14);
  const cad = mesa.chamadas.find(c => c.operacao === 'cadastrar'); assert.ok(cad, 'cadastrar foi chamado'); assert.strictEqual(cad.dados.ocr_imagens, true, 'o padrão');
  const sem = abrir({fluxo: false}); await sem.esperar(14); sem.avaliar('window.encodeFile = async f => ({nome: f.name, base64: "AAAA"});'); marcar(sem, false); soltar(sem); await sem.esperar(14);
  assert.strictEqual(sem.chamadas.find(c => c.operacao === 'cadastrar').dados.ocr_imagens, false, 'desmarcada');
});

test('servidor sem o campo (o inventário não traz ocr_imagens): a caixa não aparece e nada é enviado, para um servidor mais antigo não recusar o campo desconhecido', async () => {
  const mesa = abrir({ocr: 'ausente'}); await mesa.esperar(14);
  assert.equal(mesa.$('documentos-ocr').hidden, true); assert.equal(caixa(mesa), null);
  soltar(mesa); await mesa.esperar(10);
  assert.equal('ocr_imagens' in manifesto(mesa.pedidos[0]), false);
});

test('desmarcar não grava nada: trocar de apuração volta ao padrão (marcada)', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  marcar(mesa, false); assert.equal(mesa.janela.Documentos.ocr.valor(), false);
  mesa.janela.Documentos.ocr.definir(inventario({disponivel: true, motivo: null, aviso: AVISO}), 'beta');
  assert.equal(caixa(mesa).checked, true); assert.equal(mesa.janela.Documentos.ocr.valor(), true);
});

test('o recibo diz o que o OCR fez com as imagens, sem esconder o que ficou sem ler', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  const recibo = (r, base = {recebidos: 4, novos: 4, duplicados: 0, caso_id: 'alfa', corpus_id: 'c1', arquivos: [{}, {}, {}, {}]}) => { const d = mesa.doc.createElement('div'); mesa.janela.Envio.renderRecibo(d, {...base, ocr_imagens_resumo: r}); return d; };
  const lido = recibo({solicitado: true, imagens: 4, processadas_agora: 2, extraido: 2, sem_texto: 1, pendente: 1, erro: 0, sem_ocr: 0, aviso: AVISO});
  assert.match(texto(lido.querySelector('.docs-ocr-recibo')), /^2 imagens lidas, 1 sem texto, 1 pendente \(sem Tesseract\)$/); assert.ok(lido.querySelector('.docs-ocr-recibo svg'), 'o que ficou sem ler leva sinal');
  assert.match(texto(lido), /Texto de reconhecimento automatico \(OCR\), sujeito a erros/, 'o aviso do OCR acompanha o texto lido');
  const so = recibo({solicitado: true, imagens: 1, processadas_agora: 1, extraido: 1, sem_texto: 0, pendente: 0, erro: 0, sem_ocr: 0, aviso: AVISO});
  assert.equal(texto(so.querySelector('.docs-ocr-recibo')), '1 imagem lida'); assert.equal(so.querySelector('.docs-ocr-recibo svg'), null);
  const nao = recibo({solicitado: false, imagens: 3, processadas_agora: 0, extraido: 0, sem_texto: 0, pendente: 0, erro: 0, sem_ocr: 3, aviso: AVISO});
  assert.equal(texto(nao.querySelector('.docs-ocr-recibo')), '3 imagens guardadas, sem leitura de texto (OCR não pedido)'); assert.doesNotMatch(texto(nao), /Texto de reconhecimento/, 'sem leitura, sem o aviso de texto lido');
  const erro = recibo({solicitado: true, imagens: 2, processadas_agora: 2, extraido: 1, sem_texto: 0, pendente: 0, erro: 1, sem_ocr: 0, aviso: AVISO}); assert.match(texto(erro.querySelector('.docs-ocr-recibo')), /^1 imagem lida, 1 com erro$/);
  assert.equal(recibo(undefined).querySelector('.docs-ocr-recibo'), null, 'sem imagem no lote, sem linha'); assert.equal(recibo({solicitado: true, imagens: 0}).querySelector('.docs-ocr-recibo'), null);
});

test('em inglês a caixa, o motivo e o recibo saem em inglês', async () => {
  const mesa = abrir({idioma: 'en', ocr: {disponivel: false, motivo: 'O OCR de imagens não está disponível neste computador.', aviso: AVISO}}); await mesa.esperar(14);
  assert.match(texto(mesa.$('documentos-ocr')), /^Read the text in images \(OCR\)/);
  const d = mesa.doc.createElement('div'); mesa.janela.Envio.renderRecibo(d, {recebidos: 4, novos: 4, duplicados: 0, caso_id: 'alfa', corpus_id: 'c1', arquivos: [{}, {}, {}, {}], ocr_imagens_resumo: {solicitado: true, imagens: 4, extraido: 2, sem_texto: 1, pendente: 1, erro: 0, sem_ocr: 0, aviso: AVISO}});
  assert.equal(texto(d.querySelector('.docs-ocr-recibo')), '2 images read, 1 with no text, 1 pending (no Tesseract)');
});

test('N1 do Prumo (ecf3f7c): o motivo de o OCR não estar disponível se traduz pelo CÓDIGO, em português e em inglês, sem o texto do ambiente; sem código (servidor mais antigo) fica o motivo do servidor', async () => {
  const casos = [
    [{motivo_codigo: 'tesseract_ausente'}, /^O OCR de imagens não está disponível neste computador: o Tesseract não foi encontrado\. As imagens serão guardadas/, /^Image OCR is not available on this computer: Tesseract was not found\. The images will be kept/],
    [{motivo_codigo: 'idioma_ausente', idiomas_ausentes: ['por']}, /falta o idioma português do Tesseract/, /the Tesseract language Portuguese is missing/],
    [{motivo_codigo: 'idioma_ausente', idiomas_ausentes: ['por', 'xyz']}, /falta o idioma português, xyz do Tesseract/, /language Portuguese, xyz is missing/],
    [{motivo_codigo: 'ocr_desligado'}, /^O OCR de imagens está desligado nesta instalação\./, /^Image OCR is turned off in this installation\./],
    [{motivo_codigo: 'sem_motor'}, /o motor de leitura não está pronto/, /the reading engine is not ready/],
    [{motivo_codigo: 'nao_verificado'}, /ainda não foi verificado neste computador/, /has not been checked on this computer yet/],
  ];
  for (const [campos, pt, en] of casos) {
    const ambiente = 'C:\\Users\\Palha\\AppData\\Local\\Tesseract-OCR\\tesseract.exe não respondeu';   // o texto do ambiente que o motivo em português do servidor traz
    const ocr = {disponivel: false, motivo: `O OCR de imagens não está disponível neste computador (${ambiente}). As imagens serão guardadas, mas o texto delas não será lido.`, aviso: AVISO, ...campos};
    const a = abrir({ocr}); await a.esperar(14); const b = abrir({ocr, idioma: 'en'}); await b.esperar(14);
    assert.match(texto(a.$('documentos-ocr-nota')), pt, JSON.stringify(campos)); assert.match(texto(b.$('documentos-ocr-nota')), en, JSON.stringify(campos));
    for (const m of [a, b]) { assert.doesNotMatch(texto(m.$('documentos-ocr')), /Tesseract-OCR|AppData|respondeu/, 'o texto do ambiente não aparece'); assert.equal(caixa(m).disabled, true); }
  }
  const disponivel = abrir({ocr: {disponivel: true, motivo: null, motivo_codigo: null, idiomas_ausentes: [], aviso: AVISO}}); await disponivel.esperar(14);
  assert.equal(caixa(disponivel).disabled, false); assert.doesNotMatch(texto(disponivel.$('documentos-ocr')), /não está disponível/);
});
