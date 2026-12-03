'use strict';
// Cartão da cota do mês na barra lateral (GET /api/cota, docs/design/componentes.md#barra-lateral): valor em reais e medidor com texto
// acessível; esgotada nunca só pela cor (rótulo "Cota esgotada", aria-label por extenso); sem a rota o cartão não aparece. DOM sintético.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa} = require('./dom_minimo.cjs');
const {blocos} = require('./tokens_tema.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};

async function abrir(cota, idioma = 'pt') {
  const mesa = criarMesa({desktop: true, modo: 'piloto', papel: 'admin', idioma, url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa', catalogo: [ALFA],
    api: operacao => {
      if (operacao === 'cota') { if (cota instanceof Error) throw cota; return typeof cota === 'function' ? cota() : cota; }
      return ({inventario: {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0}, 'diligencias-listar': {resultados: []}}[operacao] || {});
    }});
  await mesa.esperar(20);
  return mesa;
}
const conta = (gasto, teto, esgotada = false) => ({mes: '2026-11', moeda: 'BRL', conta: {gasto_brl: gasto, teto_brl: teto, saldo_brl: '0.00', esgotada}});

test('cota normal: valor em reais, teto sem centavos quando inteiro e medidor com aria-label', async () => {
  const mesa = await abrir(conta('18.40', '50.00'));
  assert.equal(mesa.$('mesa-cota').hidden, false);
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Cota do mês');
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 18,40 de R$ 50');
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-label'), '37% da cota usada');
  assert.equal(mesa.$('mesa-cota').dataset.esgotada, 'false');
});

test('cota esgotada: rótulo, valor e aria-label dizem, não só a cor; medidor cheio', async () => {
  const mesa = await abrir(conta('50.00', '50.00', true));
  assert.equal(mesa.$('mesa-cota').dataset.esgotada, 'true');
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Cota esgotada');
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 50,00 de R$ 50');
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-label'), 'Cota do mês esgotada: R$ 50,00 de R$ 50');
});

test('sem a rota ou com resposta sem conta, o cartão não aparece', async () => {
  assert.equal((await abrir(new Error('403'))).$('mesa-cota').hidden, true);
  assert.equal((await abrir({})).$('mesa-cota').hidden, true);
});

test('em inglês o rótulo e o aria-label da cota esgotada são traduzidos', async () => {
  const mesa = await abrir(conta('50.00', '50.00', true), 'en');
  mesa.janela.I18N.aplicar(mesa.$('mesa-sidebar'));   // o observador do navegador faz isto sozinho; o DOM sintético não tem
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Quota used up');
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 50,00 of R$ 50');
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-label'), 'Monthly quota used up: R$ 50,00 of R$ 50');
});

test('folha de estilos: esgotada troca fundo, borda, texto, sinal "!" e medidor para os tokens de aviso', () => {
  const css = fs.readFileSync(path.join(__dirname, '..', 'interface', 'style.css'), 'utf8');
  const esgotada = blocos(css).filter(r => /mesa-cota\[data-esgotada=true\]/.test(r.seletor));
  const corpos = esgotada.map(r => r.corpo).join(';');
  assert.match(corpos, /background:var\(--theme-warning-bg\)/);
  assert.match(corpos, /border-color:var\(--theme-warning-line\)/);
  assert.match(corpos, /color:var\(--theme-warning\)/);
  assert.ok(esgotada.some(r => /rotulo::before/.test(r.seletor) && /content:'! '/.test(r.corpo)), 'sinal ! antes do rótulo');
  assert.ok(esgotada.some(r => /medidor::before/.test(r.seletor) && /var\(--theme-warning\)/.test(r.corpo)), 'medidor de aviso');
});

// Administrador também recebe a cota da instalação: o cartão mostra a mais apertada (a de menor saldo).
const comOrganizacao = (conta_, organizacao) => ({mes: '2026-11', moeda: 'BRL', conta: conta_, organizacao});
const bloco = (gasto, teto, saldo, esgotada = false) => ({gasto_brl: gasto, teto_brl: teto, saldo_brl: saldo, esgotada});

test('administrador: se a instalação tem menos saldo que a conta, o cartão mostra a da instalação', async () => {
  const mesa = await abrir(comOrganizacao(bloco('10.00', '50.00', '40.00'), bloco('99.00', '100.00', '1.00')));
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Cota da instalação');
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 99,00 de R$ 100');
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-label'), '99% da cota da instalação usada');
});

test('administrador: instalação esgotada vira o estado esgotado, com o rótulo da instalação', async () => {
  const mesa = await abrir(comOrganizacao(bloco('10.00', '50.00', '40.00'), bloco('100.00', '100.00', '0.00', true)));
  assert.equal(mesa.$('mesa-cota').dataset.esgotada, 'true');
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Cota da instalação esgotada');
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-label'), 'Cota da instalação esgotada: R$ 100,00 de R$ 100');
});

test('administrador: se a conta tem menos saldo que a instalação, o cartão segue na conta', async () => {
  const mesa = await abrir(comOrganizacao(bloco('45.00', '50.00', '5.00'), bloco('60.00', '500.00', '440.00')));
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Cota do mês');
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 45,00 de R$ 50');
});

test('ao terminar uma pergunta, codex.js atualiza o cartão: atualizarCotaBarra(true) pede a rota de novo', async () => {
  let atual = conta('10.00', '50.00');
  const mesa = await abrir(() => atual);
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 10,00 de R$ 50');
  atual = conta('12.30', '50.00');
  mesa.janela.atualizarCotaBarra(true);
  await mesa.esperar(6);
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 12,30 de R$ 50');
});

test('codex.js avisa o cartão quando a pergunta termina (o acompanhamento para de esperar eventos)', () => {
  const codigo = fs.readFileSync(path.join(__dirname, '..', 'interface', 'codex.js'), 'utf8');
  assert.match(codigo, /if \(!active && data\.eventos\.length < 100\) \{ window\.atualizarCotaBarra\?\.\(true\);/);
});

test('P40 (b): o que a chave própria pagou é parte do valor da cota ("dos quais R$ 3,25 com a chave própria", 14 muted abaixo do medidor); o dono vê também o total da redação; R$ 0,00 sem gasto; some sem o campo', async () => {
  const comChave = (gasto, propria, redacao) => ({...conta(gasto, '50.00'), chave_propria: {conta_brl: propria, ...(redacao ? {organizacao_brl: redacao} : {})}});
  const pessoa = await abrir(comChave('18.40', '3.25'));
  assert.equal(pessoa.$('mesa-cota-valor').textContent, 'R$ 18,40 de R$ 50', 'a cota do serviço segue como estava');
  assert.equal(pessoa.$('mesa-cota-chave').hidden, false);
  assert.equal(pessoa.$('mesa-cota-chave').textContent, 'dos quais R$ 3,25 com a chave própria');
  assert.equal(pessoa.$('mesa-cota-medidor').getAttribute('aria-label'), '37% da cota usada, dos quais R$ 3,25 com a chave própria');
  assert.equal(pessoa.$('mesa-cota-chave-redacao').hidden, true, 'a pessoa não vê o total da redação');
  const dono = await abrir(comChave('18.40', '3.25', '12.00'));
  assert.equal(dono.$('mesa-cota-chave-redacao').hidden, false);
  assert.equal(dono.$('mesa-cota-chave-redacao').querySelector('.mesa-cota-rotulo').textContent, 'Chave própria da redação');
  assert.equal(dono.$('mesa-cota-chave-redacao-valor').textContent, 'R$ 12,00');
  // a forma que o servidor manda (custo.situacao, b03a919): sem chave salva nem gasto o campo NÃO vem, para a pessoa e para o dono; com chave e sem gasto vem em R$ 0,00
  const zero = await abrir(comChave('0.00', '0.00'));
  assert.equal(zero.$('mesa-cota-chave').textContent, 'dos quais R$ 0,00 com a chave própria', 'R$ 0,00 se a redação tem chave e ainda não houve gasto');
  const donoSem = await abrir(conta('18.40', '50.00'));
  assert.equal(donoSem.$('mesa-cota-chave').hidden, true, 'dono de redação sem chave própria: o campo não vem e a linha da pessoa some');
  assert.equal(donoSem.$('mesa-cota-chave-redacao').hidden, true, 'nem o total da redação aparece');
  const donoGasto = await abrir(comChave('18.40', '0.00', '3.00'));
  assert.equal(donoGasto.$('mesa-cota-chave').textContent, 'dos quais R$ 0,00 com a chave própria');
  assert.equal(donoGasto.$('mesa-cota-chave-redacao-valor').textContent, 'R$ 3,00', 'dono com gasto da redação: as duas linhas aparecem');
  const sem = await abrir(conta('18.40', '50.00'));
  assert.equal(sem.$('mesa-cota-chave').hidden, true, 'sem chave própria, a linha some'); assert.equal(sem.$('mesa-cota-chave-redacao').hidden, true);
  assert.equal(sem.$('mesa-cota-medidor').getAttribute('aria-label'), '37% da cota usada');
  const esgotada = await abrir({...comChave('50.00', '8.00'), conta: {gasto_brl: '50.00', teto_brl: '50.00', saldo_brl: '0.00', esgotada: true}});
  assert.equal(esgotada.$('mesa-cota-medidor').getAttribute('aria-label'), 'Cota do mês esgotada: R$ 50,00 de R$ 50, dos quais R$ 8,00 com a chave própria');
  const ingles = await abrir(comChave('18.40', '3.25', '12.00'), 'en');
  ingles.janela.I18N.aplicar(ingles.$('mesa-sidebar'));
  assert.equal(ingles.$('mesa-cota-chave').textContent, "of which R$ 3,25 with the newsroom’s own key");
  assert.equal(ingles.$('mesa-cota-medidor').getAttribute('aria-label'), "37% of the quota used, of which R$ 3,25 with the newsroom’s own key");
  assert.equal(ingles.$('mesa-cota-chave-redacao').querySelector('.mesa-cota-rotulo').textContent, "Newsroom’s own key");
});

test('quando o cartão mostra a cota da instalação (ela não inclui a chave própria), a linha "dos quais" não aparece; o dono segue vendo o total da redação', async () => {
  const org = {...conta('10.00', '50.00'), conta: {gasto_brl: '10.00', teto_brl: '50.00', saldo_brl: '40.00', esgotada: false},
    organizacao: {gasto_brl: '45.00', teto_brl: '50.00', saldo_brl: '5.00', esgotada: false}, chave_propria: {conta_brl: '3.25', organizacao_brl: '12.00'}};
  const mesa = await abrir(org);
  assert.equal(mesa.$('mesa-cota-rotulo').textContent, 'Cota da instalação');
  assert.equal(mesa.$('mesa-cota-chave').hidden, true);
  assert.equal(mesa.$('mesa-cota-chave-redacao').hidden, false);
});

test('folha de estilos: "dos quais" em 14 px muted logo abaixo do medidor (8 px do cartão), e a linha do total da redação sem quebra no rótulo', () => {
  const estilo = fs.readFileSync(path.join(__dirname, '..', 'interface', 'style.css'), 'utf8');
  assert.ok(estilo.includes('.mesa-cota-dos-quais{margin:0;font-size:var(--text-md);line-height:1.25;color:var(--muted)}'));
  assert.ok(estilo.includes('#mesa-cota-chave-redacao .mesa-cota-rotulo{white-space:nowrap}'));
});

// P94: parte da soma pode ser a estimativa de chamadas cortadas no meio (inclui_estimativa nos blocos conta, organizacao e chave_propria de /api/cota)
const NOTA = 'Uma chamada cortada no meio não informou o uso; o que foi enviado e o que já tinha chegado foram estimados para o limite não deixar passar.';
const NOTA_EN = 'A call cut off partway did not report its usage; what was sent and what had already arrived were estimated so that it still counts against the limit.';
const marcado = b => ({...b, inclui_estimativa: true});
const visivel = (mesa, id) => (mesa.$(id).hidden ? null : mesa.$(id).textContent);

test('P94: a cota do mês diz "inclui estimativa" em texto, com a explicação no cartão; o medidor e o cabeçalho a trazem como descrição', async () => {
  const mesa = await abrir({mes: '2026-11', moeda: 'BRL', conta: marcado(bloco('18.40', '50.00', '31.60'))});
  assert.equal(mesa.$('mesa-cota-valor').textContent, 'R$ 18,40 de R$ 50', 'o valor segue como era');
  assert.equal(visivel(mesa, 'mesa-cota-estimativa'), 'inclui estimativa');
  assert.equal(visivel(mesa, 'mesa-cota-nota'), NOTA);
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-label'), '37% da cota usada');
  for (const id of ['mesa-cota-medidor', 'mesa-cota-cabecalho']) assert.equal(mesa.$(id).getAttribute('aria-describedby'), 'mesa-cota-estimativa mesa-cota-nota', id);
  assert.equal(mesa.$('mesa-cota-cabecalho').textContent, 'R$ 18,40 de 50inclui estimativa');
  assert.equal(mesa.$('mesa-cota-cabecalho').querySelectorAll('.custo-estimativa-marca').length, 1);
});

test('P94: sem a marca (ausente, falsa ou de outro tipo) o cartão e o cabeçalho ficam como sempre; a marca some quando a leitura seguinte não a traz', async () => {
  for (const extra of [{}, {inclui_estimativa: false}, {inclui_estimativa: 'sim'}]) {
    const mesa = await abrir({mes: '2026-11', moeda: 'BRL', conta: {...bloco('18.40', '50.00', '31.60'), ...extra}});
    assert.equal(mesa.$('mesa-cota-estimativa').hidden, true); assert.equal(mesa.$('mesa-cota-nota').hidden, true);
    assert.equal(mesa.$('mesa-cota-cabecalho').textContent, 'R$ 18,40 de 50');
    for (const id of ['mesa-cota-medidor', 'mesa-cota-cabecalho']) assert.equal(mesa.$(id).getAttribute('aria-describedby'), null, id);
  }
  let atual = {mes: '2026-11', moeda: 'BRL', conta: marcado(bloco('18.40', '50.00', '31.60')), chave_propria: {conta_brl: '3.25', organizacao_brl: '12.00', inclui_estimativa: true}};
  const mesa = await abrir(() => atual);
  atual = {mes: '2026-12', moeda: 'BRL', conta: bloco('0.00', '50.00', '50.00'), chave_propria: {conta_brl: '0.00', organizacao_brl: '0.00'}};
  mesa.janela.atualizarCotaBarra(true); await mesa.esperar(6);
  assert.equal(mesa.$('mesa-cota-estimativa').hidden, true); assert.equal(mesa.$('mesa-cota-nota').hidden, true);
  assert.equal(mesa.$('mesa-cota-chave').textContent, 'dos quais R$ 0,00 com a chave própria');
  assert.equal(mesa.$('mesa-cota-chave-redacao-valor').textContent, 'R$ 0,00');
  assert.equal(mesa.$('mesa-cota-medidor').getAttribute('aria-describedby'), null);
});

test('P94: vale a marca do bloco que o cartão mostra: a da instalação quando é a mais apertada, nunca a do outro bloco', async () => {
  const daOrg = await abrir(comOrganizacao(bloco('10.00', '50.00', '40.00'), marcado(bloco('99.00', '100.00', '1.00'))));
  assert.equal(daOrg.$('mesa-cota-rotulo').textContent, 'Cota da instalação'); assert.equal(visivel(daOrg, 'mesa-cota-estimativa'), 'inclui estimativa');
  const daConta = await abrir(comOrganizacao(bloco('45.00', '50.00', '5.00'), marcado(bloco('60.00', '500.00', '440.00'))));
  assert.equal(daConta.$('mesa-cota-estimativa').hidden, true); assert.equal(daConta.$('mesa-cota-nota').hidden, true);
});

test('P94: a chave própria marcada: "dos quais" leva a marca só quando a soma da pessoa também a leva; o total da redação a leva; a explicação aparece', async () => {
  const base = (contaMarcada, chave) => ({mes: '2026-11', moeda: 'BRL', conta: contaMarcada ? marcado(bloco('18.40', '50.00', '31.60')) : bloco('18.40', '50.00', '31.60'), chave_propria: chave});
  const pessoa = await abrir(base(true, {conta_brl: '3.25', inclui_estimativa: true}));
  assert.equal(pessoa.$('mesa-cota-chave').textContent, 'dos quais R$ 3,25 com a chave própria · inclui estimativa');
  assert.equal(pessoa.$('mesa-cota-medidor').getAttribute('aria-label'), '37% da cota usada, dos quais R$ 3,25 com a chave própria');
  const soRedacao = await abrir(base(false, {conta_brl: '0.00', organizacao_brl: '12.00', inclui_estimativa: true}));
  assert.equal(soRedacao.$('mesa-cota-chave').textContent, 'dos quais R$ 0,00 com a chave própria', 'a estimativa é de outra pessoa: a parte desta não a leva');
  assert.equal(soRedacao.$('mesa-cota-chave-redacao-valor').textContent, 'R$ 12,00inclui estimativa');
  assert.equal(soRedacao.$('mesa-cota-estimativa').hidden, true); assert.equal(visivel(soRedacao, 'mesa-cota-nota'), NOTA);
  const semChaveMarcada = await abrir(base(true, {conta_brl: '3.25', organizacao_brl: '12.00'}));
  assert.equal(semChaveMarcada.$('mesa-cota-chave').textContent, 'dos quais R$ 3,25 com a chave própria');
  assert.equal(semChaveMarcada.$('mesa-cota-chave-redacao-valor').textContent, 'R$ 12,00');
});

test('P94 em inglês: a marca, a explicação e a parte da chave própria se traduzem; e voltam ao português', async () => {
  const mesa = await abrir({mes: '2026-11', moeda: 'BRL', conta: marcado(bloco('18.40', '50.00', '31.60')), chave_propria: {conta_brl: '3.25', inclui_estimativa: true}}, 'en');
  mesa.janela.I18N.aplicar(mesa.$('mesa-sidebar'));
  assert.equal(mesa.$('mesa-cota-estimativa').textContent, 'includes an estimate');
  assert.equal(mesa.$('mesa-cota-nota').textContent, NOTA_EN);
  assert.equal(mesa.$('mesa-cota-chave').textContent, 'of which R$ 3,25 with the newsroom’s own key · includes an estimate');
});
