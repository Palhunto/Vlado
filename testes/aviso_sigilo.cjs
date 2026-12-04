'use strict';
// Aviso de sigilo no cadastro (item 9, PROD-03, D4 a; docs/design/componentes.md#aviso-sigilo; interface/documentos.js). O contrato do servidor (Prumo):
// o envio leva `aviso_sigilo: <versão>` (inteiro); sem a confirmação da pessoa NESSA apuração o servidor recusa com 400 `aviso_sigilo_pendente`; o inventário traz
// `aviso_sigilo: {versao, confirmado, confirmado_em_utc}` e /api/sessao, `aviso_sigilo: {versao}` para a Nova apuração. DOM sintético (dom_minimo).
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const inventario = aviso => ({caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 0, documentos: [], ...(aviso ? {aviso_sigilo: aviso} : {})});

function abrir({aviso = {versao: 1, confirmado: false, confirmado_em_utc: null}, papel = 'admin', desktop = true, idioma = 'pt'} = {}) {
  const pedidos = [];
  class XHR {
    constructor() { this.ouvintes = {}; this.upload = {addEventListener() {}}; pedidos.push(this); }
    open() {} setRequestHeader() {} addEventListener(tipo, f) { this.ouvintes[tipo] = f; } send(corpo) { this.corpo = corpo; }
    responder(status, corpo) { this.status = status; this.responseText = JSON.stringify(corpo); this.ouvintes.load(); }
  }
  const mesa = criarMesa({papel, desktop, idioma, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: operacao => ({inventario: inventario(aviso), 'codex-listar': {conversas: []}}[operacao] || {}),
    preparar: janela => {
      janela.XMLHttpRequest = XHR; janela.TextEncoder = TextEncoder;
      const original = janela.fetch;
      janela.fetch = async (endereco, opcoes) => String(endereco) === '/api/integracao' ? {ok: true, json: async () => ({envio_fluxo: true})} : original(endereco, opcoes);
    }});
  return {...mesa, pedidos};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const soltar = (mesa, arquivos = [{name: 'novo.pdf', size: 500}]) => { const e = new Evento('drop', {bubbles: true, cancelable: true}); e.dataTransfer = {files: arquivos}; mesa.$('documentos-zona').dispatchEvent(e); return e; };
const marcar = (mesa, valor) => { const caixa = mesa.$('docs-sigilo-caixa'); caixa.checked = valor; caixa.dispatchEvent(new Evento('change', {bubbles: true})); };

test('antes da primeira confirmação: o aviso forte com os três grupos e a caixa; a área de envio fica desabilitada com a frase que diz como liberar', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  const forte = mesa.$('documentos-aviso').querySelector('.docs-sigilo');
  assert.ok(forte, 'aviso forte');
  assert.match(texto(forte.querySelector('.estado-titulo')), /Use só documentos públicos/);
  assert.match(texto(forte), /O Vlado está em teste e não guarda sigilo de fonte\./);
  assert.deepEqual([...forte.querySelectorAll('.docs-sigilo-grupo h4')].map(texto), ['Vai ao provedor, só quando alguém pergunta', 'Não vai', 'Onde ficam os originais']);
  assert.equal(forte.querySelectorAll('.docs-sigilo-grupo li').length, 11);
  assert.match(texto(forte.querySelector('.docs-sigilo-confirma')), /Confirmo que os documentos desta apuração são públicos ou sintéticos\./);
  assert.equal(forte.querySelector('input[type=checkbox]').checked, false);
  const zona = mesa.$('documentos-zona');
  assert.equal(zona.getAttribute('aria-disabled'), 'true'); assert.ok(zona.classList.contains('docs-zona-bloqueada'));
  assert.match(texto(zona), /Confirme acima que os documentos são públicos ou sintéticos para enviar\./);
  assert.equal(zona.querySelector('.docs-zona-chamada').hidden, true, 'no lugar de "Arraste arquivos para cá"');
});

test('clicar na área desabilitada dá a frase num role=status, não envia e não leva o foco à caixa; soltar arquivos também não envia', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  const zona = mesa.$('documentos-zona');
  zona.querySelector('.docs-escolher').click();
  const status = zona.querySelector('.docs-zona-bloqueio');
  assert.equal(status.getAttribute('role'), 'status'); assert.equal(status.hidden, false);
  assert.match(texto(status), /^Confirme acima que os documentos são públicos ou sintéticos para enviar\.$/);
  assert.ok(mesa.doc.activeElement !== mesa.$('docs-sigilo-caixa'), 'o foco não pula para a caixa');
  const e = soltar(mesa); await mesa.esperar(8);
  assert.equal(e.defaultPrevented, true); assert.equal(mesa.pedidos.length, 0, 'nada foi enviado');
});

test('marcada a caixa a área libera; o envio leva aviso_sigilo com a versão; desmarcar volta a travar', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  marcar(mesa, true);
  const zona = mesa.$('documentos-zona');
  assert.equal(zona.getAttribute('aria-disabled'), null); assert.equal(zona.querySelector('.docs-zona-chamada').hidden, false, 'volta a chamada'); assert.equal(zona.querySelector('.docs-zona-bloqueio').hidden, true);
  soltar(mesa); await mesa.esperar(10);
  assert.equal(mesa.pedidos.length, 1, 'o lote saiu');
  const manifesto = JSON.parse(Buffer.from(mesa.pedidos[0].corpo.partes[0]).toString('utf8'));
  assert.equal(manifesto.aviso_sigilo, 1, 'a versão que a pessoa confirmou, inteiro');
  assert.equal(manifesto.caso, 'alfa');
  marcar(mesa, false);
  assert.equal(zona.getAttribute('aria-disabled'), 'true');
});

test('o servidor recusa com aviso_sigilo_pendente: o aviso forte volta, com a caixa desmarcada e o erro acima dela', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  marcar(mesa, true); soltar(mesa); await mesa.esperar(10);
  mesa.pedidos[0].responder(400, {estado: 'erro', codigo: 'aviso_sigilo_pendente', parametros: {versao: 1}, erro: 'Confirme o aviso de sigilo (versão 1) para enviar estes documentos. Nada foi cadastrado.'});
  await mesa.esperar(10);
  const forte = mesa.$('documentos-aviso').querySelector('.docs-sigilo');
  assert.ok(forte, 'o aviso forte está de volta');
  assert.equal(mesa.$('docs-sigilo-caixa').checked, false, 'caixa desmarcada');
  const erro = forte.querySelector('.docs-sigilo-erro');
  assert.equal(erro.hidden, false); assert.equal(erro.getAttribute('role'), 'alert');
  assert.equal(texto(erro), 'Confirme o aviso para enviar estes documentos. Nada foi cadastrado.');
  assert.ok(mesa.doc.activeElement === mesa.$('docs-sigilo-caixa'), 'o foco vai à caixa');
  assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), 'true');
});

test('já confirmada nesta apuração (o servidor diz): só o rodapé, a área livre, e o envio ainda leva a versão', async () => {
  const mesa = abrir({aviso: {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'}}); await mesa.esperar(14);
  assert.equal(mesa.$('documentos-aviso').querySelector('.docs-sigilo'), null, 'sem o aviso forte');
  assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), null);
  const rodape = mesa.$('documentos-sigilo-rodape');
  assert.match(texto(rodape), /Só documentos públicos\. Ao perguntar, trechos, imagens de páginas e nomes de arquivo vão ao provedor de IA\./);
  const resumo = rodape.querySelector('summary'); assert.equal(texto(resumo), 'O que vai e o que não vai');
  assert.equal(rodape.querySelectorAll('.docs-sigilo-grupo').length, 3, 'o detalhe traz os três grupos, sem a caixa');
  assert.equal(rodape.querySelector('input'), null);
  soltar(mesa); await mesa.esperar(10);
  assert.equal(JSON.parse(Buffer.from(mesa.pedidos[0].corpo.partes[0]).toString('utf8')).aviso_sigilo, 1);
});

test('o provedor configurado entra no texto ({provedor}); sem ele, sem parênteses', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  assert.match(texto(mesa.$('documentos-aviso')), /ao provedor de IA para análise\. Não envie/);
  mesa.avaliar("window.provedorExibido = 'Anthropic'; window.dispatchEvent(new Event('provedor-conhecido'));");
  assert.match(texto(mesa.$('documentos-aviso')), /ao provedor de IA \(Anthropic\) para análise\./);
});

test('servidor sem o aviso (sem versão no inventário nem na sessão) e convidado: nada aparece e nada é enviado', async () => {
  const antigo = abrir({aviso: null}); await antigo.esperar(14);
  assert.equal(antigo.$('documentos-aviso').children.length, 0); assert.equal(antigo.$('documentos-sigilo-rodape').children.length, 0);
  assert.equal(antigo.$('documentos-zona').getAttribute('aria-disabled'), null);
  soltar(antigo); await antigo.esperar(10);
  assert.equal(JSON.parse(Buffer.from(antigo.pedidos[0].corpo.partes[0]).toString('utf8')).aviso_sigilo, undefined, 'sem versão, o campo não vai');
  const convidado = abrir({papel: 'convidado'}); await convidado.esperar(14);
  assert.equal(convidado.$('documentos-aviso').children.length, 0); assert.equal(convidado.$('documentos-sigilo-rodape').children.length, 0);
});

test('Nova apuração (sem caso): a versão vem de /api/sessao, nada vem confirmado, e a caixa marcada não grava nada', async () => {
  const mesa = abrir({aviso: null}); await mesa.esperar(14);
  mesa.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.Documentos.sigilo.definir(null, '');");
  assert.ok(mesa.$('documentos-aviso').querySelector('.docs-sigilo'), 'o aviso forte da Nova apuração');
  marcar(mesa, true);
  assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), null);
  mesa.avaliar("window.Documentos.sigilo.definir(null, '');");     // sair e voltar: a caixa marcada não persiste (nada foi gravado antes do envio)
  assert.equal(mesa.$('docs-sigilo-caixa').checked, true, 'mesma tela: segue marcada');
  mesa.avaliar("window.Documentos.sigilo.definir({versao: 1, confirmado: false, confirmado_em_utc: null}, 'alfa');");
  assert.equal(mesa.$('docs-sigilo-caixa').checked, false, 'outra apuração pede a sua confirmação');
});

test('em inglês o aviso e a frase da área desabilitada estão traduzidos', async () => {
  const mesa = abrir({idioma: 'en'}); await mesa.esperar(14);
  const forte = texto(mesa.$('documentos-aviso'));
  assert.match(forte, /Use public documents only/); assert.match(forte, /Vlado is in testing and does not protect source confidentiality\./);
  assert.match(forte, /I confirm that the documents in this investigation are public or synthetic\./);
  assert.match(texto(mesa.$('documentos-zona')), /Confirm above that the documents are public or synthetic to upload\./);
});


test('Nova apuração, sessão chegando DEPOIS do primeiro desenho: o evento sessao-pronta relê a versão; a caixa fica à vista e a área bloqueada antes de qualquer envio (Sonda, item 9)', async () => {
  const mesa = abrir({aviso: null}); await mesa.esperar(14);
  mesa.avaliar("window.definirContextoCaso('', {force: true});"); await mesa.esperar(8);
  assert.equal(mesa.$('documentos-aviso').children.length, 0, 'sem a sessão ainda não há versão');
  mesa.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.dispatchEvent(new Event('sessao-pronta'));"); await mesa.esperar(8);
  assert.ok(mesa.$('documentos-aviso').querySelector('.docs-sigilo'), 'a caixa à vista');
  assert.equal(mesa.$('docs-sigilo-caixa').checked, false);
  assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), 'true', 'a área de envio bloqueada'); assert.match(texto(mesa.$('documentos-zona')), /Confirme acima que os documentos são públicos/);
  marcar(mesa, true); assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), null, 'marcada, libera');
  mesa.avaliar("window.dispatchEvent(new Event('sessao-pronta'));"); await mesa.esperar(8);
  assert.equal(mesa.$('docs-sigilo-caixa').checked, true, 'uma segunda sessao-pronta não desmarca a caixa');
  assert.deepEqual(mesa.erros, []);
});

test('a recusa (aviso_sigilo_pendente) com a aba "Pesquisar no conteúdo" ativa volta à aba do acervo, onde a caixa e a área de envio estão à vista', async () => {
  const mesa = abrir({aviso: {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-20T10:00:00Z'}}); await mesa.esperar(14);
  mesa.$('mesa-aba-pesquisa').click(); await mesa.esperar(6);
  assert.equal(mesa.$('mesa-acervo').hidden, true, 'a pesquisa está aberta e o acervo escondido');
  mesa.avaliar("window.Documentos.sigilo.recusado(2);"); await mesa.esperar(8);
  assert.equal(mesa.$('mesa-acervo').hidden, false, 'a recusa leva ao acervo'); assert.ok(mesa.$('docs-sigilo-caixa'), 'a caixa existe'); assert.equal(mesa.$('docs-sigilo-caixa').closest('[hidden]'), null, 'e está à vista');
  assert.equal(mesa.$('mesa-aba-acervo').getAttribute('aria-pressed'), 'true');
});


test('modo local (sem /api/sessao): a versão do aviso vem de /api/integracao; na Nova apuração a caixa fica à vista e a área bloqueada antes de qualquer envio', async () => {
  const mesa = criarMesa({papel: 'admin', desktop: true, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=documentos',
    api: operacao => ({inventario: inventario(null), 'codex-listar': {conversas: []}}[operacao] || {}),
    preparar: janela => { const original = janela.fetch; janela.fetch = async (endereco, opcoes) => (String(endereco) === '/api/integracao' ? {ok: true, json: async () => ({envio_fluxo: true, aviso_sigilo: {versao: 1}})} : original(endereco, opcoes)); }});
  await mesa.esperar(16);
  mesa.avaliar("window.definirContextoCaso('', {force: true});"); await mesa.esperar(8);
  assert.ok(mesa.$('documentos-aviso').querySelector('.docs-sigilo'), 'a caixa à vista, sem recusa nenhuma');
  assert.equal(mesa.$('docs-sigilo-caixa').checked, false);
  assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), 'true', 'a área de envio bloqueada');
  marcar(mesa, true); assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), null);
  assert.deepEqual(mesa.erros, []);
  // servidor que não anuncia a versão (mais antigo): nada aparece, como antes
  const antigo = abrir({aviso: null}); await antigo.esperar(16);
  antigo.avaliar("window.definirContextoCaso('', {force: true});"); await antigo.esperar(8);
  assert.equal(antigo.$('documentos-aviso').children.length, 0); assert.equal(antigo.$('documentos-zona').getAttribute('aria-disabled'), null);
});


test('uma Nova apuração abandonada e outra começada do zero: a caixa marcada na primeira não vale para a segunda (R1 da Coruja)', async () => {
  const mesa = abrir({aviso: null}); await mesa.esperar(14);
  mesa.avaliar("window.definirContextoCaso('', {force: true});"); await mesa.esperar(8);
  mesa.avaliar("window.Sessao.dados = () => ({aviso_sigilo: {versao: 1}}); window.dispatchEvent(new Event('sessao-pronta'));"); await mesa.esperar(8);
  marcar(mesa, true); assert.equal(mesa.$('docs-sigilo-caixa').checked, true); assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), null);
  mesa.avaliar("window.NovaApuracao.abrir();"); await mesa.esperar(8);   // a pessoa abandonou e começou outra
  assert.equal(mesa.$('docs-sigilo-caixa').checked, false, 'a caixa volta desmarcada'); assert.equal(mesa.$('documentos-zona').getAttribute('aria-disabled'), 'true', 'e a área bloqueada');
  assert.deepEqual(mesa.erros, []);
});
