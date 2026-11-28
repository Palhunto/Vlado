'use strict';
// Pedido via LAI, parte 1 (interface/lai.js; docs/design/componentes.md#lai-prazos): o cartão do pedido na lista de Pedidos e prazos e o formulário "Registrar protocolo", com o
// perfil de prazos, a prévia de lai-calcular, o regulamento não cadastrado e a gravação por lai-criar. As respostas do servidor são as REAIS das rotas (servidor do Prumo, 1803722),
// geradas com dados sintéticos em testes/fixtures/lai/. A tela não calcula data: tudo o que aparece vem daí.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ler = nome => JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'lai', `${nome}.json`), 'utf8'));
const FX = Object.fromEntries(['perfis', 'calcular_federal', 'calcular_incompleto', 'calcular_sem_perfil', 'calcular_poder_sem_perfil', 'pedido_aguardando', 'lista'].map(n => [n, ler(n)]));
const DILIGENCIA = FX.pedido_aguardando.diligencia_id;
const item = (id, estado = 'a_solicitar', tipo = 'pedido_lai') => ({id, caso: 'alfa', sha256: id[1].repeat(64), diligencia: {acao: 'Pedir o contrato do transporte escolar', responsavel: 'Ana Lima', prazo: null, estado,
  tipo, destinatario: 'Secretaria Nacional de Transporte Escolar', origem: {redacao: 'Lacuna.', identidade: {tipo: 'livre'}}, respostas: []}, historico: []});

function montar({lista = {caso: 'alfa', pedidos: [], total: 0}, criar = () => FX.pedido_aguardando, calcular, modo = 'conta', idioma = 'pt', itens = [item(DILIGENCIA)]} = {}) {
  const chamadas = [];
  const m = criarMesa({modo, idioma, catalogo: [{id: 'alfa', titulo: 'Alfa', rodadas: []}], api: (operacao, dados) => {
    chamadas.push({operacao, dados});
    if (operacao === 'codex-listar') return {conversas: []};
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'};
    if (operacao === 'diligencias-listar') return {resultados: itens, total: itens.length};
    if (operacao === 'lai-listar') return lista;
    if (operacao === 'lai-perfis') return FX.perfis;
    if (operacao === 'lai-calcular') {
      if (calcular) return calcular(dados);
      if (dados.esfera === 'municipal') return FX.calcular_sem_perfil;
      if (dados.poder === 'legislativo') return FX.calcular_poder_sem_perfil;
      return dados.data ? FX.calcular_federal : FX.calcular_incompleto;
    }
    if (operacao === 'lai-criar') return criar(dados);
    return {};
  }});
  m.avaliar('window.contextoCaso = () => "alfa";');
  return {...m, chamadas, de: op => chamadas.filter(c => c.operacao === op)};
}
const espera = m => m.esperar(14);
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const digitar = (no, v) => { no.value = v; no.dispatchEvent(new Evento('input', {bubbles: true})); };
const escolher = (no, v) => { no.value = v; no.dispatchEvent(new Evento('change', {bubbles: true})); };
const por = (raiz, rotulo, seletor = 'button') => [...raiz.querySelectorAll(seletor)].find(b => texto(b) === rotulo);
async function abrirLista(m) {
  m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
  return m.janela.document.querySelector(`[data-diligencia="${DILIGENCIA}"]`);
}
const dialogo = m => m.janela.document.querySelector('.lai-dialogo');
const campo = (d, rotulo) => [...d.querySelectorAll('label.lai-campo')].find(l => texto(l).startsWith(rotulo))?.querySelector('input,select');
async function preencherFederal(m, d) {
  digitar(campo(d, 'Data do registro'), '2026-12-04'); digitar(campo(d, 'Hora do registro'), '20:10');
  await new Promise(r => setTimeout(r, 300)); await espera(m);
}

test('o cartão da diligência de pedido via LAI sem protocolo oferece "Registrar protocolo"; outras diligências não ganham cartão', async () => {
  const outra = item('G' + '2'.repeat(32), 'a_solicitar', 'entrevista');
  const m = montar({itens: [item(DILIGENCIA), outra]}); const cartao = await abrirLista(m);
  assert.ok(por(cartao, 'Registrar protocolo'), 'a ação principal do pedido ainda não protocolado');
  assert.equal(m.janela.document.querySelector(`[data-diligencia="${outra.id}"] .lai-cartao`), null);
  assert.deepEqual(m.erros, []);
});

test('o pedido protocolado mostra o selo de prazo (código do servidor), o próximo prazo com a norma e o protocolo, sem "Registrar protocolo"', async () => {
  const m = montar({lista: FX.lista}); const cartao = await abrirLista(m);
  const lai = cartao.querySelector('.lai-cartao');
  assert.equal(por(lai, 'Registrar protocolo'), undefined);
  assert.equal(texto(lai.querySelector('.lai-selo')), '! vence em 5 dias · segunda, 28/12/2026');
  assert.match(texto(lai), /Resposta do órgão · Lei 12\.527\/2011; Decreto 7\.724\/2012 \(art\. 11, § 1º; art\. 15, § 1º\)/);
  assert.match(texto(lai), /Protocolo 00000\.000123\/2026-01 · 04\/12\/2026, 20h10 \(Brasília\)/);
  assert.deepEqual(m.erros, []);
});

test('selo: cada código do servidor tem o seu texto; nenhum diz "descumpriu", "atrasou" ou "ilegal"', async () => {
  const m = montar(); await abrirLista(m);
  const L = m.janela.Lai, base = FX.lista.pedidos[0];
  const selo = (selo, prazo) => texto(L.seloDoPrazo({...base, selo, proximo_prazo: {...base.proximo_prazo, ...prazo}}));
  assert.equal(selo('vencido', {data: '2026-12-28'}), '✕ venceu em 28/12/2026');
  assert.equal(selo('vence', {dias: 0}), '! vence hoje'); assert.equal(selo('vence', {dias: 1}), '! vence amanhã');
  assert.equal(selo('falta_ciencia', {}), '○ falta a data de ciência');
  assert.equal(selo('em_dia', {dias: 12, data: '2027-01-04'}), 'faltam 12 dias · segunda, 04/01/2027');
  assert.equal(selo('encerrado', {}), 'Encerrado'); assert.equal(selo('sem_calculo', {}), 'Sem cálculo: regulamento não cadastrado'); assert.equal(selo('sem_prazo', {}), 'sem prazo');
  for (const s of ['vencido', 'vence', 'falta_ciencia', 'em_dia', 'encerrado', 'sem_calculo', 'ilegivel', 'sem_prazo']) assert.doesNotMatch(selo(s, {dias: 3, data: '2026-12-28'}), /descumpr|atras|ilegal|infra/i);
});

test('registrar protocolo: o formulário traz o perfil federal, o órgão da diligência e a prévia de lai-calcular, com a norma em cada data', async () => {
  const m = montar(); const cartao = await abrirLista(m);
  por(cartao, 'Registrar protocolo').click(); await espera(m);
  const d = dialogo(m); assert.ok(d, 'o formulário abre');
  assert.equal(campo(d, 'Órgão ou entidade').value, 'Secretaria Nacional de Transporte Escolar');
  assert.equal(campo(d, 'Fuso').value, 'America/Sao_Paulo');
  await new Promise(r => setTimeout(r, 300)); await espera(m);
  assert.match(texto(d.querySelector('.lai-perfil')), /^Perfil: Poder Executivo federal · versão de 27\/11\/2026Lei 12\.527\/2011, Decreto 7\.724\/2012, Lei 9\.784\/1999Ver as regras/);
  await preencherFederal(m, d);
  const previa = texto(d.querySelector('.lai-previa'));
  assert.match(previa, /^Data-base: segunda, 07\/12\/2026\. O registro de 04\/12\/2026 depois das 19:00 conta como de 07\/12\/2026\./);
  assert.match(previa, /A resposta vence na segunda, 28\/12\/2026\. 27\/12 é domingo, e o prazo passa ao dia útil seguinte\. \(Lei 12\.527\/2011; Decreto 7\.724\/2012 \(art\. 11, § 1º; art\. 15, § 1º\)\)/);
  assert.match(previa, /Com prorrogação: quarta, 06\/01\/2027 \(Lei 12\.527\/2011 \(art\. 11, § 2º\)\)/);
  assert.match(previa, /Reclamação por omissão: de quarta, 06\/01\/2027 a segunda, 18\/01\/2027 · autoridade de monitoramento \(LAI, art\. 40\) \(Decreto 7\.724\/2012 \(art\. 22\)\)/);
  assert.match(previa, /A portaria dos pontos facultativos federais de 2027 não está cadastrada/);
  const chamada = m.de('lai-calcular').at(-1).dados;
  assert.deepEqual(chamada, {caso: 'alfa', esfera: 'federal', poder: 'executivo', orgao: 'Secretaria Nacional de Transporte Escolar', data: '2026-12-04', hora: '20:10', fuso: 'America/Sao_Paulo'});
  const regras = d.querySelector('.lai-regras'); assert.equal(regras.hidden, true);
  por(d, 'Ver as regras').click();
  assert.equal(regras.hidden, false);
  assert.match(texto(regras), /Hora de corte do dia—CGU, Profoco em Casa/); assert.match(texto(regras), /Regra da CGU em material de capacitação, não em norma \(F4\)\./);
  assert.match(texto(regras), /Recurso: Superior hierárquico de quem decidiu10/, 'o nome da instância vem do perfil');
  assert.ok([...regras.querySelectorAll('a')].every(a => /^https:\/\//.test(a.href) && a.rel.includes('noopener')), 'cada norma com o endereço');
  assert.deepEqual(m.erros, []);
});

test('registrar protocolo grava por lai-criar com hora e fuso, anuncia o novo prazo e atualiza a lista; falta hora, não envia', async () => {
  const m = montar({criar: () => FX.pedido_aguardando}); const cartao = await abrirLista(m);
  por(cartao, 'Registrar protocolo').click(); await espera(m);
  const d = dialogo(m);
  digitar(campo(d, 'Data do registro'), '2026-12-04');
  por(d, 'Registrar protocolo').click(); await espera(m);
  assert.equal(m.de('lai-criar').length, 0, 'sem hora, nada vai');
  assert.match(texto(d.querySelector('.lai-erro')), /Escreva a hora do registro/);
  digitar(campo(d, 'Hora do registro'), '20:10'); digitar(campo(d, 'Número do protocolo (NUP ou equivalente)'), '00000.000123/2026-01');
  por(d, 'Registrar protocolo').click(); await espera(m);
  const [{dados}] = m.de('lai-criar');
  assert.match(dados.requisicao_id, /^[0-9a-f]{32}$/); delete dados.requisicao_id;
  assert.deepEqual(dados, {caso: 'alfa', diligencia_id: DILIGENCIA, esfera: 'federal', poder: 'executivo', orgao: 'Secretaria Nacional de Transporte Escolar', data: '2026-12-04', hora: '20:10',
    fuso: 'America/Sao_Paulo', canal: 'falabr', numero: '00000.000123/2026-01', identidade_preservada: false});
  assert.equal(dialogo(m), null, 'o formulário fecha');
  await new Promise(r => setTimeout(r, 60));
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /^Protocolo registrado\. A resposta vence na segunda, 28\/12\/2026\.$/);
  assert.ok(m.de('lai-listar').length >= 2, 'a lista é relida');
  assert.deepEqual(m.erros, []);
});

test('recusa do servidor: o texto vem acima das ações e os campos ficam como estavam', async () => {
  const recusa = () => { throw Object.assign(new Error('Este registro deixaria o pedido sem leitura. Nada foi gravado; confira as datas.'), {result: {erro: 'Este registro deixaria o pedido sem leitura. Nada foi gravado; confira as datas.'}}); };
  const m = montar({criar: recusa}); const cartao = await abrirLista(m);
  por(cartao, 'Registrar protocolo').click(); await espera(m);
  const d = dialogo(m); digitar(campo(d, 'Data do registro'), '2026-12-04'); digitar(campo(d, 'Hora do registro'), '20:10');
  por(d, 'Registrar protocolo').click(); await espera(m);
  assert.ok(dialogo(m), 'o formulário segue aberto');
  assert.equal(d.querySelector('.lai-erro').getAttribute('role'), 'alert');
  assert.equal(texto(d.querySelector('.lai-erro')), 'Este registro deixaria o pedido sem leitura. Nada foi gravado; confira as datas.');
  assert.equal(campo(d, 'Data do registro').value, '2026-12-04'); assert.equal(campo(d, 'Hora do registro').value, '20:10');
});

test('fuso de outro lugar: o aviso do servidor (fuso_diferente) aparece na prévia, e a tela não converte a hora', async () => {
  const comAviso = {...FX.calcular_federal, calculo: {...FX.calcular_federal.calculo, avisos: [{codigo: 'fuso_diferente', nivel: 'atencao', texto: 'A hora foi informada em America/Cuiaba (UTC-04:00) e a contagem vale no fuso do sistema que recebeu o pedido (America/Sao_Paulo, UTC-03:00): no horário do sistema o registro foi às 19:30 de 04/12/2026.'}]}};
  const m = montar({calcular: dados => dados.data ? comAviso : FX.calcular_incompleto}); const cartao = await abrirLista(m);
  por(cartao, 'Registrar protocolo').click(); await espera(m);
  const d = dialogo(m); escolher(campo(d, 'Fuso'), 'America/Manaus'); await preencherFederal(m, d);
  assert.match(texto(d.querySelector('.lai-previa .lai-aviso')), /^! A hora foi informada em America\/Cuiaba .* o registro foi às 19:30 de 04\/12\/2026\.$/);
  assert.equal(m.de('lai-calcular').at(-1).dados.fuso, 'America/Manaus');
});

test('regulamento não cadastrado: município sem perfil mostra o cartão de aviso, sem datas; Informar os prazos abre o bloco e o cálculo leva prazos_informados', async () => {
  const informado = JSON.parse(JSON.stringify(FX.calcular_federal));
  informado.perfil = {...informado.perfil, conferido: false, informado_por: 'Ana Lima', id: 'informado-pela-pessoa'};
  const m = montar({calcular: dados => dados.prazos_informados ? informado : FX.calcular_sem_perfil}); const cartao = await abrirLista(m);
  por(cartao, 'Registrar protocolo').click(); await espera(m);
  const d = dialogo(m);
  d.querySelector('input[name="lai-esfera"][value="municipal"]').checked = true; d.querySelector('input[name="lai-esfera"][value="municipal"]').dispatchEvent(new Evento('change', {bubbles: true}));
  digitar(campo(d, 'Município'), 'Vila Serena'); await new Promise(r => setTimeout(r, 300)); await espera(m);
  const cartaoSem = d.querySelector('.lai-sem-perfil'); assert.ok(cartaoSem);
  assert.match(texto(cartaoSem), /^!Regulamento não cadastradoO Vlado ainda não tem os prazos de Vila Serena conferidos na norma\. Por isso, não calcula recurso nem reclamação para este pedido\.Pela LAI, art\. 11, a resposta é de até 20 dias, prorrogáveis por mais 10\. O início da contagem e os recursos dependem do regulamento de Vila Serena \(LAI, art\. 45\)\./);
  assert.equal(d.querySelector('.lai-previa-caixa').children.length, 0, 'o Vlado não dá data');
  assert.ok(por(cartaoSem, 'Informar os prazos do regulamento')); assert.ok(por(cartaoSem, 'Registrar sem prazos'));
  por(cartaoSem, 'Informar os prazos do regulamento').click(); await espera(m);
  const bloco = d.querySelector('.lai-informar'); assert.equal(bloco.hidden, false);
  assert.deepEqual([...bloco.querySelectorAll('h4,legend')].map(texto), ['Norma', 'Instância 1']);
  digitar(campo(bloco, 'Nome da norma'), 'Decreto municipal 12/2020'); digitar(campo(bloco, 'Artigo'), 'art. 5º'); digitar(campo(bloco, 'Link da norma'), 'https://exemplo.gov.br/decreto-12');
  digitar(campo(bloco, 'Prazo de resposta (dias)'), '20'); digitar(campo(bloco, 'Dias para recorrer'), '10');
  digitar(campo(d, 'Data do registro'), '2026-12-04'); digitar(campo(d, 'Hora do registro'), '20:10'); await new Promise(r => setTimeout(r, 300)); await espera(m);
  const ultimo = m.de('lai-calcular').at(-1).dados;
  assert.deepEqual(ultimo.prazos_informados, {norma: {nome: 'Decreto municipal 12/2020', artigo: 'art. 5º', url: 'https://exemplo.gov.br/decreto-12'}, resposta_dias: 20, tipo_dia: 'corridos',
    inicio: 'dia_seguinte', instancias: [{nome: '', recorrer_dias: 10}]});
  assert.match(texto(d.querySelector('.lai-previa')), /\(Pelos prazos que Ana Lima informou, não conferidos pelo Vlado\.\)/, 'cada data leva a marca de prazo informado');
  assert.deepEqual(m.erros, []);
});

test('poder sem perfil padrão (art. 18): o texto troca e não oferece data; "Registrar sem prazos" grava o protocolo sem prazos_informados', async () => {
  const m = montar(); const cartao = await abrirLista(m);
  por(cartao, 'Registrar protocolo').click(); await espera(m);
  const d = dialogo(m); escolher(campo(d, 'Poder'), 'legislativo'); await new Promise(r => setTimeout(r, 300)); await espera(m);
  assert.match(texto(d.querySelector('.lai-sem-perfil')), /Cada poder regula os recursos no seu âmbito \(LAI, art\. 18\), e o Vlado não tem perfil padrão para Legislativo\./);
  digitar(campo(d, 'Data do registro'), '2026-12-04'); digitar(campo(d, 'Hora do registro'), '10:00');
  por(d.querySelector('.lai-sem-perfil'), 'Registrar sem prazos').click(); await espera(m);
  const [{dados}] = m.de('lai-criar'); assert.equal(dados.poder, 'legislativo'); assert.equal('prazos_informados' in dados, false);
});

test('modo local pede o nome de quem registra; com contas a conta assina e nenhum campo de autor aparece', async () => {
  const local = montar({modo: 'local'}); const cartao = await abrirLista(local);
  por(cartao, 'Registrar protocolo').click(); await espera(local);
  const d = dialogo(local); digitar(campo(d, 'Data do registro'), '2026-12-04'); digitar(campo(d, 'Hora do registro'), '20:10');
  por(d, 'Registrar protocolo').click(); await espera(local);
  assert.match(texto(d.querySelector('.lai-erro')), /Escreva o seu nome\./); assert.equal(local.de('lai-criar').length, 0);
  digitar(campo(d, 'Seu nome'), 'Ana Lima'); por(d, 'Registrar protocolo').click(); await espera(local);
  assert.equal(local.de('lai-criar')[0].dados.autor, 'Ana Lima');
  const conta = montar(); const c2 = await abrirLista(conta); por(c2, 'Registrar protocolo').click(); await espera(conta);
  assert.equal(campo(dialogo(conta), 'Seu nome').closest('label').hidden, true);
});

test('em inglês o formulário, o perfil, a prévia e o anúncio saem em inglês, com a data em dia, mês e ano', async () => {
  const m = montar({idioma: 'en'}); const cartao = await abrirLista(m);
  assert.ok(por(cartao, 'Record filing'));
  por(cartao, 'Record filing').click(); await espera(m);
  const d = dialogo(m); assert.equal(texto(d.querySelector('h2')), 'Record filing');
  assert.ok(campo(d, 'Filing date') && campo(d, 'Filing time') && campo(d, 'Time zone') && campo(d, 'Agency or body'));
  assert.deepEqual([...campo(d, 'Time zone').querySelectorAll('option')].map(texto)[0], 'Brasília time (UTC−3)');
  digitar(campo(d, 'Filing date'), '2026-12-04'); digitar(campo(d, 'Filing time'), '20:10'); await new Promise(r => setTimeout(r, 300)); await espera(m);
  assert.match(texto(d.querySelector('.lai-perfil')), /^Profile: Poder Executivo federal · version of 27\/11\/2026/);
  const previa = texto(d.querySelector('.lai-previa'));
  assert.match(previa, /Base date: Monday 07\/12\/2026\./); assert.match(previa, /The reply is due on Monday 28\/12\/2026\. 27\/12 is Sunday, so the deadline moves to the next working day\./);
  assert.match(previa, /If extended: Wednesday 06\/01\/2027 \(/);
  assert.deepEqual(m.erros, []);
});
