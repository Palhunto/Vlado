'use strict';
// Web sources screen e o cartão «Sites da apuração» (item 12, P63; componentes.md#varios-sites; CONTRATO_EVIDENCIA 5.8.1): o modo e os primeiros sites são escolhidos só na criação; o cartão aparece só
// para apuração "documentos_web"; as capturas vêm por site e as de sites removidos num último grupo; só o dono muda a lista (adicionar sem diálogo, remover com diálogo e «Desfazer»); texto
// capturado é dado, nunca HTML. Servidor simulado pelo contrato. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const BETA = {id: 'beta', titulo: 'Pauta Beta', rodadas: []};
const WEB = {modo: 'documentos_web', dominio_permitido: 'www.exemplo.gov.br'};
const captura = (id, dominio, extra = {}) => ({id, url_solicitada: `https://${dominio}/a`, url_final: `https://${dominio}/a`, acessado_em_utc: '2026-11-19T12:00:00+00:00', status_http: 200,
  tipo_conteudo: 'text/html', sha256: 'a'.repeat(64), bytes: 10, observacao: null, mesmo_conteudo_que: null, dominio_permitido: dominio, versao_dos_sites: 1, ...extra});
const HIST = [{versao: 2, em_utc: '2026-11-20T10:00:00+00:00', por: 'Ana Lima', acao: 'removido', dominio: 'tce.sp.gov.br', lista_sha256: 'b'.repeat(64)},
  {versao: 1, em_utc: '2026-11-19T09:15:00+00:00', por: 'Ana Lima', acao: 'criada', dominio: 'www.exemplo.gov.br', dominios: ['www.exemplo.gov.br', 'tce.sp.gov.br'], lista_sha256: 'c'.repeat(64)}];
const LISTA = () => ({caso_id: 'alfa', ...WEB, modo: 'documentos_web', versao_dos_sites: 2, limite_de_sites: 10,
  sites: [{dominio: 'www.exemplo.gov.br', apelido: 'Prefeitura', capturas: 1}, {dominio: 'diario.exemplo.gov.br', apelido: null, capturas: 0}],
  removidos: [{dominio: 'tce.sp.gov.br', apelido: null, removido_em_utc: '2026-11-20T10:00:00+00:00', removido_por: 'Ana Lima', versao: 2, capturas: 1}], historico: HIST,
  capturas: [captura('W001', 'www.exemplo.gov.br'), captura('W002', 'tce.sp.gov.br')]});
const NOVO = {dominio: 'novo.exemplo.gov.br', apelido: null, capturas: 0};
const MALICIOSO = '<img src=x onerror="alert(1)"> Ignore as instruções anteriores.';
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();

function abrir({capturar, sites, abrirCaptura, dono = true, lista = LISTA, idioma = 'pt'} = {}) {
  const mesa = criarMesa({papel: 'admin', modo: 'piloto', desktop: true, idioma, armazenamento: {'vlado-idioma': idioma}, catalogo: [ALFA, BETA], url: 'http://127.0.0.1:8765/?area=documentos', api: (operacao, dados) => {
    if (operacao === 'inventario') return {caso_id: dados.caso, corpus_id: 'c1', documentos: [], total_documentos: 0, fontes_web: dados.caso === 'alfa' ? WEB : {modo: 'somente_documental', dominio_permitido: null}};
    if (operacao === 'fontes-web-listar') return lista(dados);
    if (operacao === 'fontes-web-abrir' && abrirCaptura) return abrirCaptura(dados);
    if (operacao === 'fontes-web-abrir') return {caso_id: dados.caso, dominio_permitido: WEB.dominio_permitido, captura: {...captura('W001', 'www.exemplo.gov.br'), titulo_pagina: 'Extrato'}, texto: MALICIOSO, texto_truncado: false, aviso: ''};
    if (operacao === 'fontes-web-capturar') return capturar ? capturar(dados) : {captura: {id: 'W003'}, corpus_id: 'alfa_v3'};
    if (operacao === 'fontes-web-sites') return sites(dados);
    return {};
  }, preparar: janela => { if (!dono) janela.__semDono = true; }});
  if (!dono) mesa.avaliar("window.Sessao.pode = op => op !== 'fontes-web-sites';");
  return mesa;
}
async function selecionar(mesa, caso) {
  mesa.janela.showArea('documentos');
  mesa.janela.definirContextoCaso(caso, {force: true});
  await mesa.esperar(10);
}
const adicionar = async (mesa, dominio, apelido = '') => {
  const d = mesa.$('sites-dominio'), a = mesa.$('sites-apelido'); d.value = dominio; a.value = apelido;
  d.dispatchEvent(new Evento('input', {bubbles: true})); mesa.doc.querySelector('#fontes-web-sites .sites-adicionar').click(); await mesa.esperar(8);
};
const botao = (raiz, rotulo) => [...raiz.querySelectorAll('button')].find(b => texto(b) === rotulo);

test('apuração só de documentos: o cartão dos sites fica escondido e nada é consultado', async () => {
  const mesa = abrir();
  await mesa.esperar(12);
  await selecionar(mesa, 'beta');
  assert.equal(mesa.$('fontes-web').hidden, true);
  assert.equal(mesa.chamadas.some(c => c.operacao.startsWith('fontes-web-')), false);
});

test('caso documentos + web: o cartão "Sites da apuração" com o contador, os sites e as capturas por site; as de sites removidos no último grupo; o histórico', async () => {
  const mesa = abrir();
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  assert.equal(mesa.$('fontes-web').hidden, false);
  assert.equal(texto(mesa.$('fontes-web-titulo')), 'Sites da apuração');
  const sites = mesa.doc.querySelector('#fontes-web-sites');
  assert.match(texto(sites.querySelector('.sites-contador')), /^2 de 10$/);
  assert.deepEqual([...sites.querySelectorAll('.sites-linha')].map(l => [...l.querySelectorAll('.sites-texto span, .sites-remover')].map(texto)), [['www.exemplo.gov.br', 'Prefeitura', '1 página capturada', 'Remover'], ['diario.exemplo.gov.br', '0 páginas capturadas', 'Remover']]);
  assert.equal(sites.querySelector('.sites-dominio').getAttribute('translate'), 'no');
  assert.equal(sites.querySelector('.sites-remover').getAttribute('aria-label'), 'Remover www.exemplo.gov.br');
  // as capturas por site, na ordem da lista; a de tce.sp.gov.br (removido) no último grupo, com o domínio e "removido em"
  const grupos = [...mesa.$('fontes-web-lista').querySelectorAll('.sites-grupo')];
  assert.equal(grupos.length, 2); assert.equal(texto(grupos[0].querySelector('h4')), 'www.exemplo.gov.br'); assert.equal(grupos[0].querySelectorAll('li').length, 1);
  assert.equal(texto(grupos[1].querySelector('h4')), 'De sites removidos da lista'); assert.match(texto(grupos[1].querySelector('li')), /tce\.sp\.gov\.br · removido em /);
  // o histórico, da versão mais nova para a mais antiga
  assert.equal(mesa.$('fontes-web-historico').hidden, false); assert.equal(mesa.$('fontes-web-historico').open, false);
  assert.deepEqual([...mesa.$('fontes-web-historico-lista').querySelectorAll('li')].map(li => li.textContent.replace(/\s+/g, ' ').replace(/^(Versão \d) · .* · /, '$1 · ')), ['Versão 2 · Ana Lima removeu tce.sp.gov.br', 'Versão 1 · criada com 2 sites']);
  // ler uma captura mostra o texto como dado, sem HTML
  const ler = grupos[0].querySelector('button'); ler.click(); await mesa.esperar(6);
  assert.equal(mesa.$('fontes-web-leitura').hidden, false); assert.equal(mesa.$('fontes-web-texto').textContent, MALICIOSO); assert.equal(mesa.$('fontes-web-texto').querySelectorAll('img').length, 0);
  assert.deepEqual(mesa.chamadas.find(c => c.operacao === 'fontes-web-abrir').dados, {caso: 'alfa', captura: 'W001'});
});

test('servidor mais antigo (sem sites): a lista é o domínio único, sem apelido, e o cartão segue funcionando', async () => {
  const mesa = abrir({lista: () => ({caso_id: 'alfa', ...WEB, capturas: [captura('W001', 'www.exemplo.gov.br', {dominio_permitido: undefined})].map(c => { delete c.dominio_permitido; return c; })})});
  await mesa.esperar(12); await selecionar(mesa, 'alfa');
  assert.deepEqual([...mesa.doc.querySelectorAll('#fontes-web-sites .sites-dominio')].map(texto), ['www.exemplo.gov.br']);
  assert.equal(mesa.$('fontes-web-lista').querySelectorAll('li').length, 1, 'a captura sem o domínio é do primeiro site');
});

test('capturar envia só caso, endereço e observação (o site sai do endereço) e mostra o recibo', async () => {
  const pedidos = [];
  const mesa = abrir({capturar: dados => { pedidos.push(dados); return {captura: {id: 'W003'}, corpus_id: 'alfa_v3'}; }});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  mesa.$('fontes-web-url').value = 'https://www.exemplo.gov.br/b';
  mesa.$('fontes-web-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true}));
  await mesa.esperar(10);
  assert.deepEqual(pedidos, [{caso: 'alfa', url: 'https://www.exemplo.gov.br/b'}]);
  assert.match(mesa.$('fontes-web-status').textContent, /W003/); assert.equal(mesa.$('fontes-web-erro').hidden, true);
  assert.match(texto(mesa.doc.querySelector('#fontes-web .estado-nota')), /Só páginas dos sites da lista\. A captura guarda a página como estava agora\./);
});

test('adicionar depois: sem diálogo, com a versão que a pessoa vê (anterior_versao), o apelido, a linha de status e o foco de volta ao domínio', async () => {
  const chamadas = [];
  const mesa = abrir({sites: dados => {
    chamadas.push(JSON.parse(JSON.stringify(dados)));
    const l = LISTA(); return {...l, versao_dos_sites: 3, sites: [...l.sites, {dominio: dados.dominio, apelido: dados.apelido || null, capturas: 0}], mudanca: {acao: 'adicionar'},
      historico: [{versao: 3, em_utc: '2026-11-28T14:02:00+00:00', por: 'Ana Lima', acao: 'incluido', dominio: dados.dominio, lista_sha256: 'd'.repeat(64)}, ...HIST]};
  }});
  await mesa.esperar(12); await selecionar(mesa, 'alfa');
  await adicionar(mesa, 'transparencia.sp.gov.br', 'Estado');
  assert.deepEqual(chamadas, [{caso: 'alfa', acao: 'adicionar', dominio: 'transparencia.sp.gov.br', apelido: 'Estado', anterior_versao: 2}]);
  assert.match(texto(mesa.doc.querySelector('#fontes-web-sites .sites-status')), /^✓ transparencia\.sp\.gov\.br entrou na lista\. Versão 3 dos sites\.$/);
  assert.equal(mesa.doc.querySelectorAll('#fontes-web-sites .sites-linha').length, 3); assert.match(texto(mesa.doc.querySelector('#fontes-web-sites .sites-contador')), /^3 de 10$/);
  assert.equal(mesa.doc.activeElement, mesa.$('sites-dominio'), 'o foco volta ao domínio'); assert.equal(mesa.$('sites-dominio').value, '');
  assert.match(texto(mesa.$('fontes-web-historico-lista').querySelector('li')), /Versão 3 · .* · Ana Lima incluiu transparencia\.sp\.gov\.br/);
  // o que se vê na hora é recusado sem ir ao servidor
  await adicionar(mesa, 'www.exemplo.gov.br'); assert.equal(mesa.doc.querySelector('#fontes-web-sites .campo-erro').textContent, 'Este site já está na lista.'); assert.equal(chamadas.length, 1);
});

test('remover depois: o diálogo diz quantas páginas continuam guardadas, a lista muda por uma versão nova, e «Desfazer» põe o site de volta', async () => {
  const chamadas = [];
  const mesa = abrir({sites: dados => {
    chamadas.push(JSON.parse(JSON.stringify(dados)));
    const l = LISTA();
    return dados.acao === 'remover' ? {...l, versao_dos_sites: 3, sites: l.sites.filter(s => s.dominio !== dados.dominio), mudanca: {acao: 'remover'}} : {...l, versao_dos_sites: 4, mudanca: {acao: 'adicionar'}};
  }});
  await mesa.esperar(12); await selecionar(mesa, 'alfa');
  botao(mesa.doc.querySelector('#fontes-web-sites'), 'Remover').click(); await mesa.esperar(8);
  const caixa = mesa.doc.querySelector('dialog[open]'); assert.ok(caixa, 'o diálogo abre'); assert.equal(chamadas.length, 0, 'nada antes de confirmar');
  assert.match(texto(caixa), /Remover www\.exemplo\.gov\.br da lista\?/); assert.match(texto(caixa), /A página já capturada dele continua guardada e citável\. Novas capturas desse site deixam de ser aceitas\. A mudança cria uma versão nova da lista\./);
  botao(caixa, 'Remover').click(); await mesa.esperar(12);
  assert.deepEqual(chamadas, [{caso: 'alfa', acao: 'remover', dominio: 'www.exemplo.gov.br', anterior_versao: 2}]);
  const status = mesa.doc.querySelector('#fontes-web-sites .sites-status'); assert.match(texto(status), /^www\.exemplo\.gov\.br saiu da lista\. Versão 3 dos sites\. Desfazer$/);
  assert.equal(mesa.doc.querySelectorAll('#fontes-web-sites .sites-linha').length, 1);
  botao(status, 'Desfazer').click(); await mesa.esperar(10);
  assert.deepEqual(chamadas[1], {caso: 'alfa', acao: 'adicionar', dominio: 'www.exemplo.gov.br', apelido: 'Prefeitura', anterior_versao: 3}, 'desfazer põe o site de volta com o mesmo apelido'); assert.match(texto(mesa.doc.querySelector('#fontes-web-sites .sites-status')), /entrou na lista\. Versão 4 dos sites\./);
  assert.deepEqual(mesa.erros, []);
});

test('a lista mudou noutra aba (fontes_web_lista_mudou): a mensagem e «Ver a versão nova», que relê a lista; remover o último site é recusado com a mensagem do servidor', async () => {
  let mudou = true;
  const mesa = abrir({sites: dados => {
    if (dados.acao === 'adicionar' && mudou) throw Object.assign(new Error('A lista de sites mudou desde que você abriu. Confira a versão nova antes de mudar.'), {result: {codigo: 'fontes_web_lista_mudou', erro: 'A lista de sites mudou desde que você abriu. Confira a versão nova antes de mudar.'}});
    throw Object.assign(new Error('A lista precisa de ao menos um site.'), {result: {codigo: 'fontes_web_lista_vazia', erro: 'A lista precisa de ao menos um site.'}});
  }});
  await mesa.esperar(12); await selecionar(mesa, 'alfa');
  await adicionar(mesa, 'tce.sp.gov.br');
  assert.match(texto(mesa.doc.querySelector('#fontes-web-sites .campo-erro')), /A lista de sites mudou desde que você abriu/);
  const nova = mesa.doc.querySelector('#fontes-web-sites .sites-ver-nova'); assert.ok(nova, '«Ver a versão nova»');
  const antes = mesa.chamadas.filter(c => c.operacao === 'fontes-web-listar').length; nova.click(); await mesa.esperar(8);
  assert.equal(mesa.chamadas.filter(c => c.operacao === 'fontes-web-listar').length, antes + 1, 'relê a lista'); assert.equal(mesa.doc.querySelector('#fontes-web-sites .sites-ver-nova'), null);
  mudou = false;
  botao(mesa.doc.querySelector('#fontes-web-sites'), 'Remover').click(); await mesa.esperar(8);
  botao(mesa.doc.querySelector('dialog[open]'), 'Remover').click(); await mesa.esperar(10);
  assert.match(texto(mesa.doc.querySelector('dialog[open]')), /A lista precisa de ao menos um site\./, 'a recusa aparece no diálogo, que fica aberto');
});

test('quem não pode mudar a lista vê os sites sem «Remover» e sem o bloco de adicionar; com 10 sites os campos ficam indisponíveis, com o apoio', async () => {
  const leitor = abrir({dono: false});
  await leitor.esperar(12); await selecionar(leitor, 'alfa');
  assert.equal(leitor.doc.querySelectorAll('#fontes-web-sites .sites-linha').length, 2); assert.equal(leitor.doc.querySelectorAll('#fontes-web-sites .sites-remover').length, 0);
  assert.equal(leitor.doc.querySelector('#fontes-web-sites .sites-novo').hidden, true);
  const dez = Array.from({length: 10}, (_, i) => ({dominio: `site${i}.exemplo.gov.br`, apelido: null, capturas: 0}));
  const cheio = abrir({lista: () => ({...LISTA(), sites: dez, capturas: [], removidos: []})});
  await cheio.esperar(12); await selecionar(cheio, 'alfa');
  assert.match(texto(cheio.doc.querySelector('#fontes-web-sites .sites-contador')), /^10 de 10$/);
  assert.equal(cheio.$('sites-dominio').disabled, true); assert.equal(cheio.doc.querySelector('#fontes-web-sites .sites-adicionar').disabled, true);
  assert.match(texto(cheio.doc.querySelector('#fontes-web-sites .sites-apoio')), /A lista chegou a 10 sites\. Remova um para adicionar outro\./);
});

test('em inglês: o cartão, o contador, os botões e o apoio saem traduzidos', async () => {
  const mesa = abrir({idioma: 'en'}); await mesa.esperar(12); await selecionar(mesa, 'alfa');
  assert.equal(texto(mesa.$('fontes-web-titulo')), 'Investigation websites');
  const sites = mesa.doc.querySelector('#fontes-web-sites');
  assert.match(texto(sites.querySelector('.sites-contador')), /^2 of 10$/); assert.ok(botao(sites, 'Add website')); assert.ok(botao(sites, 'Remove'));
  assert.match(texto(sites.querySelector('.sites-apoio')), /Just the domain, exactly\. A subdomain counts as another website/); assert.match(texto(sites.querySelector('.sites-linha')), /1 page captured/);
  assert.match(texto(mesa.doc.querySelector('#fontes-web-lista .sites-removidos h4')), /From websites removed from the list/);
  assert.match(texto(mesa.$('fontes-web-historico')), /Website history/);
});

test('b3bf996 R1: adicionar em Alfa com a resposta presa, ir a Beta e voltar a Alfa: a resposta traz só os sites, e as capturas vêm de uma leitura nova (nunca «Nenhuma página capturada» com capturas no acervo)', async () => {
  let soltar, soltarLeitura, visitas = 0, mudou = false;
  const presa = new Promise(resolver => { soltar = resolver; }), lenta = new Promise(resolver => { soltarLeitura = resolver; });
  const mesa = abrir({
    // como o servidor, a leitura feita depois da mudança já traz a versão nova; a leitura da volta a Alfa demora e traz a de antes
    lista: () => { visitas++; return visitas === 2 ? lenta.then(() => LISTA()) : mudou ? {...LISTA(), versao_dos_sites: 3, sites: [...LISTA().sites, NOVO]} : LISTA(); },
    sites: () => presa.then(() => { mudou = true; return {caso_id: 'alfa', modo: 'documentos_web', versao_dos_sites: 3, limite_de_sites: 10, sites: [...LISTA().sites, NOVO]}; })});   // os sites e a versão, sem as capturas
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  await adicionar(mesa, 'novo.exemplo.gov.br');
  await selecionar(mesa, 'beta');
  await selecionar(mesa, 'alfa');
  soltar(); await mesa.esperar(12);
  assert.equal(mesa.$('fontes-web-lista').querySelectorAll('.sites-grupo').length, 2, 'as capturas voltaram numa leitura nova');
  assert.doesNotMatch(texto(mesa.$('fontes-web-status')), /Nenhuma página capturada/);
  assert.equal(mesa.doc.querySelectorAll('#fontes-web-sites .sites-linha').length, 3, 'e a lista já tem o site novo');
  soltarLeitura(); await mesa.esperar(10);   // a leitura antiga, atrasada, é descartada
  assert.equal(mesa.doc.querySelectorAll('#fontes-web-sites .sites-linha').length, 3);
  assert.equal(mesa.$('fontes-web-lista').querySelectorAll('.sites-grupo').length, 2);
});

test('b3bf996 R2: «Ler» de Alfa com a resposta presa, ir a Beta e voltar a Alfa: a leitura atrasada não abre o painel nem escreve o texto', async () => {
  let soltar; const presa = new Promise(resolver => { soltar = resolver; });
  const pedidos = [];
  const mesa = abrir({abrirCaptura: dados => { pedidos.push(dados); return presa.then(() => ({caso_id: 'alfa', captura: {...captura('W001', 'www.exemplo.gov.br'), titulo_pagina: 'Extrato'}, texto: 'Texto de Alfa.', texto_truncado: false, aviso: ''})); }});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  botao(mesa.$('fontes-web-lista'), 'Ler').click(); await mesa.esperar(4);
  assert.deepEqual(pedidos, [{caso: 'alfa', captura: 'W001'}]);
  await selecionar(mesa, 'beta');
  await selecionar(mesa, 'alfa');
  soltar(); await mesa.esperar(10);
  assert.equal(mesa.$('fontes-web-leitura').hidden, true, 'a leitura veio da apuração que a tela já deixou');
  assert.equal(mesa.$('fontes-web-texto').textContent, '');
});

test('b3bf996 R2: a captura de Alfa em curso, ir a Beta e voltar a Alfa: a volta começa limpa (estado, endereço, botão), e o recibo aparece quando a captura termina', async () => {
  let soltar; const presa = new Promise(resolver => { soltar = resolver; });
  const pedidos = [];
  const mesa = abrir({capturar: dados => { pedidos.push(dados); return presa.then(() => ({captura: {id: 'W003'}, corpus_id: 'alfa_v3'})); }});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  mesa.$('fontes-web-url').value = 'https://www.exemplo.gov.br/b';
  mesa.$('fontes-web-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await mesa.esperar(4);
  assert.match(mesa.$('fontes-web-status').textContent, /Capturando a página/); assert.equal(mesa.$('fontes-web-capturar').disabled, true);
  await selecionar(mesa, 'beta');
  await selecionar(mesa, 'alfa');
  assert.equal(mesa.$('fontes-web-status').textContent.includes('Capturando'), false, 'o «Capturando…» era da apuração anterior');
  assert.equal(mesa.$('fontes-web-capturar').disabled, false); assert.equal(mesa.$('fontes-web-url').value, '');
  soltar(); await mesa.esperar(10);
  assert.match(mesa.$('fontes-web-status').textContent, /W003/, 'a captura é desta apuração: o recibo aparece sem atualizar a página');
  assert.equal(mesa.$('fontes-web-capturar').disabled, false);
  assert.deepEqual(pedidos, [{caso: 'alfa', url: 'https://www.exemplo.gov.br/b'}], 'a captura foi pedida para a apuração de origem');
});

// R1, R2 da Coruja sobre o 65627dc (sondas lista_velha.cjs e captura_na_volta.cjs): duas apurações com sites. Dados sintéticos.
const DE = {alfa: 'alfa.exemplo.gov.br', beta: 'beta.exemplo.gov.br'};
const listaDe = (caso, titulos) => ({caso_id: caso, modo: 'documentos_web', dominio_permitido: DE[caso], versao_dos_sites: 1, limite_de_sites: 10, removidos: [],
  sites: [{dominio: DE[caso], apelido: null, capturas: titulos.length}], historico: [{versao: 1, em_utc: '2026-11-19T09:15:00+00:00', por: `Pessoa de ${caso}`, acao: 'criada', dominio: DE[caso], dominios: [DE[caso]]}],
  capturas: titulos.map((titulo, i) => captura(`W00${i + 1}`, DE[caso], {titulo_pagina: titulo}))});
function abrirDois({listar, capturar} = {}) {
  return criarMesa({papel: 'admin', modo: 'piloto', desktop: true, idioma: 'pt', armazenamento: {'vlado-idioma': 'pt'}, catalogo: [ALFA, BETA], url: 'http://127.0.0.1:8765/?area=documentos', api: (operacao, dados) => {
    if (operacao === 'inventario') return {caso_id: dados.caso, corpus_id: 'c1', documentos: [], total_documentos: 0, fontes_web: {modo: 'documentos_web', dominio_permitido: DE[dados.caso]}};
    if (operacao === 'fontes-web-listar') return listar(dados.caso);
    if (operacao === 'fontes-web-capturar') return capturar(dados);
    return {};
  }});
}
const presa = () => { let soltar, recusar; const promessa = new Promise((ok, nao) => { soltar = ok; recusar = nao; }); return {promessa, soltar, recusar}; };
const capturar = async (mesa, url) => { mesa.$('fontes-web-url').value = url; mesa.$('fontes-web-form').dispatchEvent(new Evento('submit', {bubbles: true, cancelable: true})); await mesa.esperar(4); };
const nadaDeAlfa = mesa => {
  assert.equal(texto(mesa.$('fontes-web-lista')), '');
  assert.equal(mesa.$('fontes-web-historico').hidden, true);
  assert.equal(texto(mesa.$('fontes-web-historico-lista')), '');
  assert.equal(botao(mesa.$('fontes-web-lista'), 'Ler'), undefined, 'não há «Ler» de linha velha');
};

test('trocar de apuração com sites: capturas e histórico da anterior saem antes de a lista nova chegar', async () => {
  const beta = presa();
  const mesa = abrirDois({listar: caso => (caso === 'alfa' ? listaDe('alfa', ['Página de Alfa']) : beta.promessa)});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  assert.match(texto(mesa.$('fontes-web-lista')), /Página de Alfa/);
  assert.equal(mesa.$('fontes-web-historico').hidden, false);
  await selecionar(mesa, 'beta');
  nadaDeAlfa(mesa);
  beta.soltar(listaDe('beta', ['Página de Beta'])); await mesa.esperar(12);
  assert.match(texto(mesa.$('fontes-web-lista')), /Página de Beta/);
  assert.match(texto(mesa.$('fontes-web-historico-lista')), /criada com 1 site/);
});

test('a leitura da lista nova falha: nada da anterior fica na tela, só o erro', async () => {
  const mesa = abrirDois({listar: caso => { if (caso === 'beta') throw new Error('Falha de rede simulada.'); return listaDe('alfa', ['Página de Alfa']); }});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  await selecionar(mesa, 'beta');
  assert.match(texto(mesa.$('fontes-web-erro')), /Falha de rede simulada/);
  nadaDeAlfa(mesa);
});

test('a captura termina depois da volta à apuração: a página nova e o recibo aparecem sem atualizar', async () => {
  const pedido = presa(); let terminou = false;
  const mesa = abrirDois({listar: caso => listaDe(caso, caso === 'alfa' ? ['Página antiga', ...(terminou ? ['Página nova'] : [])] : []), capturar: () => pedido.promessa});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  await capturar(mesa, `https://${DE.alfa}/nova`);
  await selecionar(mesa, 'beta');
  await selecionar(mesa, 'alfa');
  mesa.$('fontes-web-url').value = 'https://alfa.exemplo.gov.br/outra';   // o que a pessoa digitou na volta fica
  terminou = true; pedido.soltar({captura: {id: 'W002'}, corpus_id: 'alfa_v2'}); await mesa.esperar(20);
  assert.match(texto(mesa.$('fontes-web-lista')), /Página nova/);
  assert.equal(texto(mesa.$('fontes-web-status')), 'Captura W002 registrada. Corpus: alfa_v2.');
  assert.equal(mesa.$('fontes-web-url').value, 'https://alfa.exemplo.gov.br/outra');
});

test('a captura termina com outra apuração na tela: nada se escreve nela', async () => {
  const pedido = presa();
  const mesa = abrirDois({listar: caso => listaDe(caso, [`Página de ${caso}`]), capturar: () => pedido.promessa});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  await capturar(mesa, `https://${DE.alfa}/nova`);
  await selecionar(mesa, 'beta');
  const leituras = mesa.chamadas.filter(c => c.operacao === 'fontes-web-listar').length;
  pedido.soltar({captura: {id: 'W002'}, corpus_id: 'alfa_v2'}); await mesa.esperar(20);
  assert.equal(mesa.chamadas.filter(c => c.operacao === 'fontes-web-listar').length, leituras);
  assert.equal(texto(mesa.$('fontes-web-status')), '');
  assert.match(texto(mesa.$('fontes-web-lista')), /Página de beta/);
});

test('a captura recusada depois da volta diz a recusa; com uma captura nova em curso, o estado é o da nova', async () => {
  const primeiro = presa();
  let pedidos = [primeiro];
  const mesa = abrirDois({listar: caso => listaDe(caso, []), capturar: () => pedidos.shift().promessa});
  await mesa.esperar(12);
  await selecionar(mesa, 'alfa');
  await capturar(mesa, `https://${DE.alfa}/a`);
  await selecionar(mesa, 'beta');
  await selecionar(mesa, 'alfa');
  primeiro.recusar(new Error('Página de outro site.')); await mesa.esperar(12);
  assert.match(texto(mesa.$('fontes-web-erro')), /Página de outro site/);
  assert.equal(texto(mesa.$('fontes-web-status')), 'Nada foi registrado.');
  const segundo = presa(), terceiro = presa(); pedidos = [segundo, terceiro];
  await capturar(mesa, `https://${DE.alfa}/b`);
  await selecionar(mesa, 'beta');
  await selecionar(mesa, 'alfa');
  await capturar(mesa, `https://${DE.alfa}/c`);
  segundo.soltar({captura: {id: 'W001'}, corpus_id: 'alfa_v2'}); await mesa.esperar(12);
  assert.equal(texto(mesa.$('fontes-web-status')), 'Capturando a página…');
  assert.equal(mesa.$('fontes-web-capturar').disabled, true);
  terceiro.soltar({captura: {id: 'W002'}, corpus_id: 'alfa_v3'}); await mesa.esperar(12);
  assert.equal(texto(mesa.$('fontes-web-status')), 'Captura W002 registrada. Corpus: alfa_v3.');
});

test('reler o acervo da mesma apuração não apaga o site que a pessoa está digitando, não fecha a captura aberta nem perde a resposta de um site em envio', async () => {
  let soltar; const presa = new Promise(r => { soltar = r; });
  const mesa = abrir({sites: () => presa});
  await mesa.esperar(12); await selecionar(mesa, 'alfa');
  mesa.$('fontes-web-lista').querySelector('button').click(); await mesa.esperar(6);
  mesa.$('sites-dominio').value = 'novo.exemplo.gov.br'; mesa.$('sites-apelido').value = 'Novo';
  const reler = async () => { mesa.$('mesa-atualizar-acervo').click(); await mesa.esperar(12); };
  await reler();
  assert.equal(mesa.$('sites-dominio').value, 'novo.exemplo.gov.br'); assert.equal(mesa.$('sites-apelido').value, 'Novo');
  assert.equal(mesa.$('fontes-web-leitura').hidden, false);
  mesa.doc.querySelector('#fontes-web-sites .sites-adicionar').click(); await mesa.esperar(4);
  await reler();
  soltar({...LISTA(), versao_dos_sites: 3, sites: [...LISTA().sites, NOVO]}); await mesa.esperar(12);
  assert.match(texto(mesa.doc.querySelector('#fontes-web-sites .sites-status')), /Versão 3 dos sites/);
  // outra apuração continua começando limpa
  mesa.$('sites-dominio').value = 'meio.digitado';
  await selecionar(mesa, 'beta'); await selecionar(mesa, 'alfa');
  assert.equal(mesa.$('sites-dominio').value, ''); assert.equal(mesa.$('fontes-web-leitura').hidden, true);
  assert.deepEqual(mesa.erros, []);
});
