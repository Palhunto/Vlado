'use strict';
// Cabeçalho do celular (docs/design/componentes.md#cabecalho-celular): abaixo de 720 px "Configurações" vai para a gaveta, como a primeira do grupo, e a cota curta
// ("R$ 18,40 de 50", "! Cota esgotada") aparece à direita; de 720 a 1023 px vão à gaveta os mesmos botões menos Ajuda; a partir de 1024 px voltam ao cabeçalho na ordem
// de sempre. A medida (reticências, largura) é do navegador.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
async function abrir({desktop, cota, idioma = 'pt'}) {
  const mesa = criarMesa({desktop, modo: 'piloto', papel: 'admin', idioma, url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa', catalogo: [ALFA],
    api: operacao => {
      if (operacao === 'cota') { if (cota instanceof Error) throw cota; return cota; }
      return ({inventario: {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0}, 'diligencias-listar': {resultados: []}}[operacao] || {});
    }});
  await mesa.esperar(20);
  return mesa;
}
const conta = (gasto, teto, esgotada = false) => ({mes: '2026-11', moeda: 'BRL', conta: {gasto_brl: gasto, teto_brl: teto, saldo_brl: '0.00', esgotada}});
const ids = no => [...no.children].map(filho => filho.id);

test('no celular Configurações abre a gaveta, antes de idioma, Sair e tema, e sai do cabeçalho', async () => {
  const mesa = await abrir({desktop: false, cota: conta('18.40', '50.00')});
  const gaveta = mesa.doc.querySelector('.mesa-drawer-controls');
  assert.deepEqual(ids(gaveta), ['mesa-ajuda', 'mesa-configuracoes', 'mesa-idioma', 'mesa-sair', 'mesa-tema']);
  const cabecalho = mesa.doc.querySelector('.app-header');
  for (const id of ['mesa-ajuda', 'mesa-configuracoes', 'mesa-idioma', 'mesa-sair', 'mesa-tema']) assert.ok(!ids(cabecalho).includes(id), `${id} fora do cabeçalho`);
  assert.equal(mesa.$('mesa-configuracoes').getAttribute('data-requer'), 'ia-config', 'continua dependendo da capacidade');
});

test('de 720 a 1023 px Configurações, idioma, Sair e tema ficam na gaveta e Ajuda no cabeçalho; ao alargar e estreitar, cada um volta ao lugar', async () => {
  const consultas = [];
  let largura = 800;
  const casa = consulta => { const max = /max-width:\s*(\d+)px/.exec(consulta), min = /min-width:\s*(\d+)px/.exec(consulta); return max ? largura <= Number(max[1]) : min ? largura >= Number(min[1]) : false; };
  const mesa = criarMesa({desktop: false, modo: 'piloto', papel: 'admin', url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa', catalogo: [ALFA], api: () => ({}),
    preparar: janela => { janela.matchMedia = consulta => { const lista = {media: consulta, get matches() { return casa(consulta); }, addEventListener: (_, f) => consultas.push(f), removeEventListener() {}}; return lista; }; }});
  await mesa.esperar(20);
  const cabecalho = () => ids(mesa.doc.querySelector('.app-header')), gaveta = () => mesa.doc.querySelector('.mesa-drawer-controls');
  const ir = async w => { largura = w; for (const avisar of consultas) avisar({matches: false}); await mesa.esperar(8); };
  assert.deepEqual(ids(gaveta()), ['mesa-configuracoes', 'mesa-idioma', 'mesa-sair', 'mesa-tema']);
  assert.ok(cabecalho().includes('mesa-ajuda'), 'Ajuda fica no cabeçalho');
  await ir(1024);
  assert.deepEqual(cabecalho().slice(-5), ['mesa-ajuda', 'mesa-idioma', 'mesa-configuracoes', 'mesa-sair', 'mesa-tema']);
  assert.equal(gaveta(), null);
  await ir(719);
  assert.deepEqual(ids(gaveta()), ['mesa-ajuda', 'mesa-configuracoes', 'mesa-idioma', 'mesa-sair', 'mesa-tema']);
  await ir(1023);
  assert.deepEqual(ids(gaveta()), ['mesa-configuracoes', 'mesa-idioma', 'mesa-sair', 'mesa-tema']);
  assert.ok(cabecalho().includes('mesa-ajuda'));
  assert.deepEqual(mesa.erros, []);
});

test('a partir de 1024 px os botões ficam no cabeçalho na ordem de sempre e a gaveta fica sem eles', async () => {
  const mesa = await abrir({desktop: true, cota: conta('18.40', '50.00')});
  const cabecalho = ids(mesa.doc.querySelector('.app-header'));
  assert.deepEqual(cabecalho.slice(-4), ['mesa-idioma', 'mesa-configuracoes', 'mesa-sair', 'mesa-tema']);
  assert.equal(mesa.doc.querySelector('.mesa-drawer-controls'), null);
});

test('a cota curta no cabeçalho: "R$ 18,40 de 50", "! Cota esgotada" no teto, em inglês, e some sem a rota', async () => {
  const normal = await abrir({desktop: false, cota: conta('18.40', '50.00')});
  const curta = normal.$('mesa-cota-cabecalho');
  assert.equal(curta.hidden, false); assert.equal(curta.textContent, 'R$ 18,40 de 50');
  assert.equal(curta.getAttribute('aria-label'), '37% da cota usada', 'o nome acessível diz do que é o número');
  const esgotada = await abrir({desktop: false, cota: conta('50.00', '50.00', true)});
  assert.equal(esgotada.$('mesa-cota-cabecalho').textContent, '! Cota esgotada');
  const fracionado = await abrir({desktop: false, cota: conta('3.10', '12.50')});
  assert.equal(fracionado.$('mesa-cota-cabecalho').textContent, 'R$ 3,10 de 12,50');
  const ingles = await abrir({desktop: false, cota: conta('18.40', '50.00'), idioma: 'en'});
  ingles.janela.I18N.aplicar(ingles.$('mesa-cota-cabecalho'));
  assert.equal(ingles.$('mesa-cota-cabecalho').textContent, 'R$ 18,40 of 50');
  // o mesmo bloco do cartão (C1 da Coruja): o administrador cuja instalação tem o menor saldo vê a da instalação, no formato curto e sem a parte da chave própria
  const instalacao = {...conta('10.00', '50.00'), conta: {gasto_brl: '10.00', teto_brl: '50.00', saldo_brl: '40.00', esgotada: false},
    organizacao: {gasto_brl: '160.00', teto_brl: '200.00', saldo_brl: '40.00', esgotada: false}, chave_propria: {conta_brl: '3.25', organizacao_brl: '12.00'}};
  instalacao.organizacao.saldo_brl = '30.00';
  const adm = await abrir({desktop: false, cota: instalacao});
  assert.equal(adm.$('mesa-cota-rotulo').textContent, 'Cota da instalação');
  assert.equal(adm.$('mesa-cota-cabecalho').textContent, 'Cota da instalação R$ 160,00 de 200', 'o número do cabeçalho é o do cartão');
  assert.equal(adm.$('mesa-cota-valor').textContent, 'R$ 160,00 de R$ 200');
  assert.ok(!/dos quais|chave/i.test(adm.$('mesa-cota-cabecalho').textContent + adm.$('mesa-cota-cabecalho').getAttribute('aria-label')), 'a chave própria fica só no cartão');
  assert.equal(adm.$('mesa-cota-cabecalho').getAttribute('aria-label'), '80% da cota da instalação usada');
  const instalacaoEsgotada = await abrir({desktop: false, cota: {...instalacao, organizacao: {gasto_brl: '200.00', teto_brl: '200.00', saldo_brl: '0.00', esgotada: true}}});
  assert.equal(instalacaoEsgotada.$('mesa-cota-cabecalho').textContent, '! Cota da instalação esgotada');
  const pessoaComChave = await abrir({desktop: false, cota: {...conta('18.40', '50.00'), chave_propria: {conta_brl: '3.25'}}});
  assert.equal(pessoaComChave.$('mesa-cota-cabecalho').textContent, 'R$ 18,40 de 50');
  assert.equal(pessoaComChave.$('mesa-cota-cabecalho').getAttribute('aria-label'), '37% da cota usada', 'sem a parte da chave própria');
  const instalacaoEn = await abrir({desktop: false, cota: instalacao, idioma: 'en'});
  instalacaoEn.janela.I18N.aplicar(instalacaoEn.$('mesa-cota-cabecalho'));
  assert.equal(instalacaoEn.$('mesa-cota-cabecalho').textContent, 'Installation quota R$ 160,00 of 200');
  const sem = await abrir({desktop: false, cota: new Error('sem rota')});
  assert.equal(sem.$('mesa-cota-cabecalho').hidden, true, 'sem a rota, sem cota no cabeçalho como no cartão');
  assert.equal(sem.$('mesa-cota').hidden, true);
});

test('a nota da versão no cabeçalho não repete o identificador da apuração; o inteiro fica no title, e sai com a apuração', async () => {
  const id = 'exemplo_' + '0123456789abcdef'.repeat(2);
  const comVersao = async (corpus, idioma = 'pt') => {
    const mesa = criarMesa({desktop: true, modo: 'piloto', papel: 'admin', idioma, url: `http://127.0.0.1:8765/?area=inicio&caso=${id}`, catalogo: [{id, titulo: 'Exemplo sintético', rodadas: []}],
      api: operacao => ({inventario: {caso_id: id, corpus_id: corpus, documentos: [], total_documentos: 0}, 'diligencias-listar': {resultados: []}}[operacao] || {})});
    await mesa.esperar(20);
    return mesa;
  };
  const curta = await comVersao(`${id}_v3`), nota = curta.$('mesa-versao');
  assert.equal(nota.textContent, 'Versão dos documentos: v3');
  assert.equal(nota.title, `${id}_v3`);
  const outra = await comVersao('lote-sem-o-prefixo');
  assert.equal(outra.$('mesa-versao').textContent, 'Versão dos documentos: lote-sem-o-prefixo', 'sem o prefixo da apuração, a versão sai inteira');
  const ingles = await comVersao(`${id}_v3`, 'en');
  ingles.janela.I18N.aplicar(ingles.$('mesa-versao'));
  assert.equal(ingles.$('mesa-versao').textContent, 'Document version: v3');
  curta.janela.definirContextoCaso('', {force: true}); await curta.esperar(12);
  assert.equal(nota.textContent, 'Documentos, achados e fontes');
  assert.equal(nota.title, '', 'o identificador da apuração anterior não fica para trás');
});
