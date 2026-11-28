'use strict';
// Aviso de sigilo na retomada da conversa com novos documentos (continuidade.js, codex-documentos-cadastrar) e na resposta de diligência (diligencias.js).
// B1 da Coruja sobre 6098049: o servidor também exige `aviso_sigilo` em codex-documentos-cadastrar; a retomada mandava o corpo sem ele e sem mostrar o aviso, e quem nunca
// enviou naquela apuração levava 400 sem caixa para confirmar. Agora a retomada usa o mesmo componente (Documentos.sigilo), ligado à apuração da conversa.
// N1: a diligência lê o estado confirmado do servidor (inventário), nunca a caixa marcada nesta carga da página. O corpo é o que a tela monta, sem aviso_sigilo à mão. DOM sintético.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const CONVERSA = 'c'.repeat(32);

function abrir({aviso = {versao: 1, confirmado: false, confirmado_em_utc: null}, recusa = false} = {}) {
  const chamadas = [];
  const mesa = criarMesa({papel: 'admin', desktop: true, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=conversa&caso=alfa',
    api: (operacao, dados) => {
      chamadas.push({operacao, dados});
      if (operacao === 'inventario') return {caso_id: dados.caso, corpus_id: 'c1', total_documentos: 0, documentos: [], ...(aviso ? {aviso_sigilo: aviso} : {})};
      if (operacao === 'codex-documentos-cadastrar') {
        if (recusa) throw Object.assign(new Error('Confirme o aviso de sigilo (versão 1) para enviar estes documentos. Nada foi cadastrado.'), {status: 400, result: {estado: 'erro', codigo: 'aviso_sigilo_pendente', parametros: {versao: 1}}});
        return {recebidos: 1, novos: 1, duplicados: 0, arquivos: [{nome_recebido: 'novo.pdf', estado: 'novo'}]};
      }
      return {conversas: []};
    },
    preparar: janela => { const original = janela.fetch; janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => ({})} : original(rota, opcoes); }});
  mesa.avaliar(`window.estadoConversa = () => ({ocupada: false, conversa: '${CONVERSA}', caso: 'alfa'}); window.encodeFile = async f => ({nome: f.name, base64: 'AAAA'});`);
  return {...mesa, chamadas};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
async function abrirRetomada(mesa) {
  await mesa.esperar(14);
  mesa.$('codex-continuar-documentos').disabled = false; mesa.$('codex-continuar-documentos').click(); await mesa.esperar(14);
  return mesa.$('continuidade-dialogo');
}
const escolher = mesa => Object.defineProperty(mesa.$('continuidade-arquivos'), 'files', {value: [{name: 'novo.pdf', size: 500}], configurable: true});
const enviar = async mesa => { mesa.$('continuidade-cadastro').dispatchEvent(new Evento('submit', {cancelable: true})); await mesa.esperar(14); };
const marcar = (mesa, valor) => { const c = mesa.$('continuidade-sigilo-caixa'); c.checked = valor; c.dispatchEvent(new Evento('change', {bubbles: true})); };

test('retomada: quem ainda não confirmou nesta apuração vê o aviso forte com a caixa, e o cadastro fica desabilitado até marcar', async () => {
  const mesa = abrir(); await abrirRetomada(mesa);
  const forte = mesa.$('continuidade-aviso').querySelector('.docs-sigilo');
  assert.ok(forte, 'aviso forte na retomada');
  assert.match(texto(forte), /Use só documentos públicos/);
  assert.equal(mesa.$('continuidade-sigilo-caixa').checked, false);
  assert.equal(mesa.$('continuidade-cadastrar').disabled, true, 'sem confirmar, o cadastro não sai');
  assert.match(texto(mesa.$('continuidade-sigilo-bloqueio')), /Confirme acima que os documentos são públicos ou sintéticos para enviar\./);
  assert.ok(mesa.chamadas.some(c => c.operacao === 'inventario' && c.dados.caso === 'alfa'), 'o estado vem do inventário da apuração da conversa');
  marcar(mesa, true);
  assert.equal(mesa.$('continuidade-cadastrar').disabled, false);
  assert.equal(mesa.$('continuidade-sigilo-bloqueio').hidden, true);
});

test('retomada: o corpo que a tela monta leva aviso_sigilo com a versão confirmada', async () => {
  const mesa = abrir(); await abrirRetomada(mesa);
  marcar(mesa, true); escolher(mesa); await enviar(mesa);
  const envio = mesa.chamadas.find(c => c.operacao === 'codex-documentos-cadastrar');
  assert.ok(envio, 'o cadastro saiu');
  assert.equal(envio.dados.aviso_sigilo, 1, 'a versão, inteiro');
  assert.equal(envio.dados.caso, 'alfa'); assert.equal(envio.dados.conversa, CONVERSA); assert.ok(Array.isArray(envio.dados.arquivos));
});

test('retomada: o servidor recusa com aviso_sigilo_pendente: o aviso volta com a caixa desmarcada, o erro em role=alert e o foco na caixa', async () => {
  const mesa = abrir({recusa: true}); await abrirRetomada(mesa);
  marcar(mesa, true); escolher(mesa); await enviar(mesa);
  assert.equal(mesa.$('continuidade-sigilo-caixa').checked, false, 'caixa desmarcada');
  assert.equal(mesa.$('continuidade-erro').hidden, false);
  assert.equal(mesa.$('continuidade-erro').getAttribute('role'), 'alert');
  assert.equal(texto(mesa.$('continuidade-erro')), 'Confirme o aviso para enviar estes documentos. Nada foi cadastrado.');
  assert.ok(mesa.doc.activeElement === mesa.$('continuidade-sigilo-caixa'), 'o foco vai à caixa');
  assert.equal(mesa.$('continuidade-cadastrar').disabled, true);
});

test('retomada: já confirmada nesta apuração (o servidor diz): sem o aviso forte, cadastro livre e a versão vai mesmo assim', async () => {
  const mesa = abrir({aviso: {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'}}); await abrirRetomada(mesa);
  assert.equal(mesa.$('continuidade-aviso').querySelector('.docs-sigilo'), null);
  assert.equal(mesa.$('continuidade-cadastrar').disabled, false);
  escolher(mesa); await enviar(mesa);
  assert.equal(mesa.chamadas.find(c => c.operacao === 'codex-documentos-cadastrar').dados.aviso_sigilo, 1);
});

test('retomada num servidor sem o aviso: nada aparece e o corpo não leva o campo', async () => {
  const mesa = abrir({aviso: null}); await abrirRetomada(mesa);
  assert.equal(mesa.$('continuidade-aviso').children.length, 0);
  assert.equal(mesa.$('continuidade-cadastrar').disabled, false);
  escolher(mesa); await enviar(mesa);
  assert.equal('aviso_sigilo' in mesa.chamadas.find(c => c.operacao === 'codex-documentos-cadastrar').dados, false);
});

test('N1: a diligência lê o estado confirmado do servidor (inventário), não a caixa marcada nesta carga: marcar sem enviar não libera', async () => {
  const mesa = abrir(); await mesa.esperar(14);
  mesa.avaliar("window.Documentos.sigilo.definir({versao: 1, confirmado: false, confirmado_em_utc: null}, 'alfa');");
  marcar2(mesa);
  assert.equal(mesa.janela.Documentos.sigilo.versaoParaEnviar(), 1, 'a caixa marcada vale para os envios de Documentos');
  const lido = await mesa.janela.Documentos.sigilo.consultar('alfa');
  assert.deepEqual(JSON.parse(JSON.stringify(lido)), {versao: 1, confirmado: false, confirmado_em_utc: null}, 'o servidor ainda não tem a confirmação');
  const fonte = fs.readFileSync(path.join(__dirname, '..', 'interface', 'diligencias.js'), 'utf-8');
  assert.doesNotMatch(fonte, /versaoParaEnviar/, 'a diligência não depende da caixa marcada');
  assert.match(fonte, /sigilo\.consultar\(response\.item\.caso\)/, 'e lê o inventário da apuração da diligência');
  assert.match(fonte, /aviso\?\.versao&&!aviso\.confirmado/);
});
function marcar2(mesa) { const c = mesa.$('docs-sigilo-caixa'); c.checked = true; c.dispatchEvent(new Evento('change', {bubbles: true})); }
