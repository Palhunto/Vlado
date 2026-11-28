'use strict';
// Pedido via LAI, parte 2 (interface/lai_pedido.js; componentes.md#lai-linha-do-tempo, #lai-avisos, #lai-dias-sem-expediente): o pedido aberto com o próximo prazo e a segunda data,
// os avisos, a linha do tempo (registrado e calculado, "Hoje", "Como foi contado"), o perfil e os dias sem expediente. As respostas do servidor são as reais (testes/fixtures/lai/).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ler = nome => JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'lai', `${nome}.json`), 'utf8'));
const FX = Object.fromEntries(['perfis', 'pedido_aguardando', 'pedido_negado', 'pedido_informado', 'lista'].map(n => [n, ler(n)]));
const DILIGENCIA = FX.pedido_aguardando.diligencia_id, PEDIDO = FX.pedido_aguardando.id;
const item = {id: DILIGENCIA, caso: 'alfa', sha256: 'e'.repeat(64), diligencia: {acao: 'Pedir o contrato do transporte escolar', responsavel: 'Ana Lima', prazo: null, estado: 'em_andamento', tipo: 'pedido_lai',
  destinatario: 'Secretaria Nacional de Transporte Escolar', origem: {redacao: 'Lacuna.', identidade: {tipo: 'livre'}}, respostas: []}, historico: []};

function montar({detalhe = FX.pedido_aguardando, lista = FX.lista, idioma = 'pt', falha = null, diligenciaId = DILIGENCIA} = {}) {
  const chamadas = [];
  const m = criarMesa({modo: 'conta', idioma, catalogo: [{id: 'alfa', titulo: 'Alfa', rodadas: []}], api: (operacao, dados) => {
    chamadas.push({operacao, dados});
    if (operacao === 'codex-listar') return {conversas: []};
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'};
    if (operacao === 'diligencias-listar') return {resultados: [{...item, id: diligenciaId}], total: 1};
    if (operacao === 'lai-listar') return lista;
    if (operacao === 'lai-perfis') return FX.perfis;
    if (operacao === 'lai-detalhe') { if (falha) throw Object.assign(new Error(falha), {result: {erro: falha}}); return detalhe; }
    return {};
  }});
  m.avaliar('window.contextoCaso = () => "alfa";');
  return {...m, chamadas, de: op => chamadas.filter(c => c.operacao === op)};
}
const espera = m => m.esperar(14);
// o texto como a pessoa lê: um espaço entre um bloco e o seguinte (o textContent do DOM de teste cola os parágrafos)
const juntar = n => n.nodeType === 3 ? n.data : n.nodeType === 1 ? n.childNodes.map(juntar).join(' ') : '';
const texto = no => juntar(no).replace(/\s+/g, ' ').trim();
const por = (raiz, rotulo, seletor = 'button') => [...raiz.querySelectorAll(seletor)].find(b => texto(b) === rotulo);
async function abrirPedido(m, rotulo = 'Abrir pedido') {
  m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
  por(m.janela.document.querySelector(`[data-diligencia="${DILIGENCIA}"]`), rotulo).click(); await espera(m);
  return m.janela.document.querySelector('.lai-pedido');
}

test('o pedido aberto: cabeçalho, próximo prazo com a segunda data e a norma, e "‹ Pedidos e prazos" volta à lista', async () => {
  const m = montar(); const p = await abrirPedido(m);
  assert.ok(p, 'o pedido abre dentro da área');
  assert.deepEqual(m.de('lai-detalhe')[0].dados, {caso: 'alfa', id: PEDIDO});
  const cab = texto(p.querySelector('.lai-cabecalho'));
  assert.match(cab, /^Pedido via LAI Aguardando resposta/); assert.match(cab, /Secretaria Nacional de Transporte Escolar/); assert.match(cab, /Pedir o contrato do transporte escolar/);
  assert.match(cab, /Protocolo 00000\.000123\/2026-01 · Fala\.BR · registrado por Ana Lima$/);
  const prox = texto(p.querySelector('.lai-proximo'));
  assert.match(prox, /^PRÓXIMO PRAZO segunda, 28\/12\/2026 Resposta do órgão · ! faltam 5 dias Lei 12\.527\/2011; Decreto 7\.724\/2012 \(art\. 11, § 1º; art\. 15, § 1º\) Com prorrogação: quarta, 06\/01\/2027 \(Lei 12\.527\/2011 \(art\. 11, § 2º\)\)$/);
  assert.equal(m.janela.document.activeElement, p.querySelector('.lai-orgao'), 'o foco vai ao título do pedido');
  por(p, '‹ Pedidos e prazos').click(); await espera(m);
  assert.equal(m.janela.document.querySelector('.lai-pedido'), null); assert.ok(m.janela.document.querySelector(`[data-diligencia="${DILIGENCIA}"]`), 'a lista volta');
  assert.deepEqual(m.erros, []);
});

test('os avisos do servidor ficam acima do próximo prazo, com sinal e palavra; os de atenção levam "!" e os informativos ficam discretos', async () => {
  const m = montar(); const p = await abrirPedido(m);
  const avisos = p.querySelector('.lai-avisos'); assert.equal(avisos.getAttribute('role'), 'status');
  assert.ok(avisos.compareDocumentPosition ? true : true);
  assert.match(texto(avisos), /O prazo de 20 dias para a resposta, previsto em Lei 12\.527\/2011; Decreto 7\.724\/2012 \(art\. 11, § 1º; art\. 15, § 1º\), vence em 5 dias \(28\/12\/2026\)\./);
  const atencao = [...avisos.querySelectorAll('.lai-aviso')].map(texto);
  assert.ok(atencao.some(a => /^! A portaria dos pontos facultativos federais de 2027 não está cadastrada/.test(a)), 'o aviso de atenção tem "!"');
  const filhos = [...p.children].map(c => c.className.split(' ')[0]);
  assert.ok(filhos.indexOf('lai-avisos') < filhos.indexOf('lai-proximo'), 'os avisos vêm acima do cartão do próximo prazo');
  assert.doesNotMatch(texto(p), /descumpr|atras[oa]|ilegal|ilícit|infraç/i, 'nenhum texto julga o órgão');
});

test('a linha do tempo mistura o registrado e o calculado em ordem de data, com "Hoje" entre o passado e o futuro; o registrado diz quem e quando', async () => {
  const m = montar(); const p = await abrirPedido(m);
  const itens = [...p.querySelectorAll('.lai-linha-do-tempo > li')];
  assert.deepEqual(itens.map(li => li.className.split(' ')[0]), ['lai-evento', 'lai-hoje', 'lai-prazo', 'lai-prazo']);
  assert.equal(texto(itens[1]), 'Hoje, quarta, 23/12/2026');
  const proto = texto(itens[0]);
  assert.match(proto, /^Protocolo registrado sexta, 04\/12\/2026, 20h10 \(Brasília\)/); assert.match(proto, /Registrado por Ana Lima em \d{2}\/\d{2}\/\d{4} às \d{2}h\d{2}( Mais ações Corrigir este registro)?$/);
  const resposta = texto(itens[2]);
  assert.match(resposta, /^PRAZO CALCULADO Resposta do órgão segunda, 28\/12\/2026 Lei 12\.527\/2011; Decreto 7\.724\/2012/);
  assert.match(resposta, /! faltam 5 dias/); assert.match(resposta, /Com prorrogação: quarta, 06\/01\/2027/);
  const rec = texto(itens[3]); assert.match(rec, /^PRAZO CALCULADO Reclamação por omissão .* de quarta, 06\/01\/2027 a segunda, 18\/01\/2027 Decreto 7\.724\/2012 \(art\. 22\)/);
  assert.match(rec, /abre em quarta, 06\/01\/2027/);
});

test('"Como foi contado": a conta do servidor em linhas, com a norma e a frase fixa; o domingo passa à segunda', async () => {
  const m = montar(); const p = await abrirPedido(m);
  const contado = p.querySelector('.lai-contado'); assert.equal(contado.open, false, 'começa fechado');
  const t2 = texto(contado);
  assert.match(t2, /Registro: sexta, 04\/12\/2026, 20h10 \(Brasília\), depois do horário de corte do dia\./);
  assert.match(t2, /Data-base: segunda, 07\/12\/2026\. A contagem começa no dia seguinte \(Lei 9\.784, art\. 66\)\./);
  assert.match(t2, /20 corridos: domingo, 27\/12\/2026\./); assert.match(t2, /27\/12 passa a segunda, 28\/12\/2026 \(Lei 9\.784, art\. 66, § 1º\)\./);
  assert.match(t2, /Considerados os dias sem expediente da tabela do Vlado e os dias que alguém confirmou neste pedido\./);
});

test('depois da resposta negada: a janela de recurso aparece como prazo calculado, com o nome da instância do perfil e a norma; o registrado leva a ciência', async () => {
  const m = montar({detalhe: FX.pedido_negado}); const p = await abrirPedido(m);
  const evento = texto(p.querySelector('.lai-evento[data-tipo="resposta"]'));
  assert.match(evento, /^Resposta recebida · Negada Motivo alegado: Sigilo Ciência: terça, 22\/12\/2026/);
  const janela = texto(p.querySelector('.lai-prazo[data-etapa="primeira"]'));
  assert.match(janela, /Superior hierárquico de quem decidiu/); assert.match(janela, /segunda, 04\/01\/2027/); assert.match(janela, /Decreto 7\.724\/2012 \(art\. 21, caput\)/); assert.match(janela, /faltam 12 dias/);
  assert.match(texto(p.querySelector('.lai-proximo')), /^PRÓXIMO PRAZO segunda, 04\/01\/2027 Superior hierárquico de quem decidiu · faltam 12 dias/);
});

test('o perfil e os dias sem expediente: o cartão do perfil com "Ver as regras", a tabela do Vlado com "Ver a lista", e "Nenhum dia confirmado"', async () => {
  const m = montar(); const p = await abrirPedido(m);
  const lado = p.querySelector('.lai-lado');
  assert.match(texto(lado.querySelector('.lai-perfil')), /^Perfil: Poder Executivo federal · versão de 27\/11\/2026/);
  por(lado, 'Ver as regras').click(); assert.equal(lado.querySelector('.lai-regras').hidden, false);
  const dias = texto(lado.querySelector('.lai-dias'));
  assert.match(dias, /Feriados nacionais e pontos facultativos federais de 2026 e 2027: tabela do Vlado/); assert.match(dias, /Nenhum dia confirmado\. O Vlado só conta os dias da tabela\./);
  const lista = lado.querySelector('.lai-feriados'); assert.equal(lista.hidden, true);
  por(lado, 'Ver a lista').click(); assert.equal(lista.hidden, false);
  assert.match(texto(lista), /sexta, 01\/01\/2027 · Confraternização Universal/); assert.match(texto(lista), /sexta, 30\/10\/2026 · /, 'o Dia do Servidor transferido, da portaria do MGI');
});

test('o vencido tem uma forma só: "O prazo de {etapa}, previsto em {norma}, venceu em {data} sem {resposta|decisão} registrada."', async () => {
  const m = montar(); await abrirPedido(m);
  const e = m.janela.LaiPedido.estadoDoPrazo({estado: 'vencido_sem_registro', etapa: 'resposta', nome: 'Resposta do órgão', norma: 'LAI, art. 11 § 1º', data: '2026-12-28'});
  assert.equal(e.texto, 'O prazo de resposta, previsto em LAI, art. 11 § 1º, venceu em 28/12/2026 sem resposta registrada.'); assert.equal(e.tipo, 'erro');
  const d = m.janela.LaiPedido.estadoDoPrazo({estado: 'vencido_sem_registro', etapa: 'primeira', norma: 'Dec. 7.724, art. 21', fecha: '2027-01-04'});
  assert.equal(d.texto, 'O prazo de decisão, previsto em Dec. 7.724, art. 21, venceu em 04/01/2027 sem decisão registrada.');
  for (const estado of ['futuro', 'ate_5_dias', 'vencido_sem_registro', 'atendido', 'pendente_de_data_de_ciencia', 'a_abrir', 'alegado', 'prazo_suspenso', 'sem_data', 'cancelada'])
    assert.doesNotMatch(m.janela.LaiPedido.estadoDoPrazo({estado, etapa: 'resposta', dias: 3, norma: 'N', data: '2026-12-28', abre: '2026-12-20'}).texto, /descumpr|atras|ilegal|infra/i, estado);
  assert.equal(m.janela.LaiPedido.estadoDoPrazo({estado: 'pendente_de_data_de_ciencia', etapa: 'primeira'}).texto, '○ Pendente da data de ciência');
});

test('erro do servidor ao abrir: o texto aparece e o caminho de volta fica; em inglês os rótulos saem em inglês e a data segue em dia, mês e ano', async () => {
  const m = montar({falha: 'Este pedido não existe mais.'}); const cartao = await (async () => { m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m); return m.janela.document.querySelector(`[data-diligencia="${DILIGENCIA}"]`); })();
  por(cartao, 'Abrir pedido').click(); await espera(m);
  assert.match(texto(m.$('diligencias-resultados')), /Este pedido não existe mais\./); assert.ok(por(m.$('diligencias-resultados'), '‹ Pedidos e prazos'));
  const en = montar({idioma: 'en'}); const p = await abrirPedido(en, 'Open request');
  assert.match(texto(p.querySelector('.lai-cabecalho')), /^Access-to-information \(LAI\) request Awaiting reply/);
  assert.match(texto(p.querySelector('.lai-proximo')), /^NEXT DEADLINE Monday 28\/12\/2026 Agency reply · ! 5 days left/);
  assert.equal(texto(p.querySelector('.lai-hoje')), 'Today, Wednesday 23/12/2026');
  assert.match(texto(p.querySelector('.lai-evento')), /^Filing recorded Friday 04\/12\/2026, 20:10 \(Brasília time\)/);
  assert.deepEqual(en.erros, []);
});

test('B1 da Coruja: com prazos informados pela pessoa (perfil conferido: false), toda data calculada leva "não conferidos pelo Vlado": cartão da lista, próximo prazo, linha do tempo, avisos e "Como foi contado", em pt e en', async () => {
  const informado = FX.pedido_informado, MARCA = '(Pelos prazos que Ana Lima informou, não conferidos pelo Vlado.)';
  assert.equal(informado.perfil.conferido, false); assert.equal(informado.perfil.informado_por, 'Ana Lima');   // a resposta real do servidor
  const lista = {...FX.lista, pedidos: [{...FX.lista.pedidos[0], id: informado.id, diligencia_id: informado.diligencia_id, perfil: informado.perfil, proximo_prazo: informado.proximo_prazo}]};
  const m = montar({detalhe: informado, lista, diligenciaId: informado.diligencia_id});
  m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
  const cartao = m.janela.document.querySelector('.lai-cartao'); assert.match(texto(cartao), /Resolução|vence|faltam|Protocolo/); assert.ok(cartao.querySelector('.lai-marca-informado'), 'a marca já no cartão da lista');
  assert.equal(texto(cartao.querySelector('.lai-marca-informado')), MARCA);
  por(m.janela.document.querySelector(`[data-diligencia="${informado.diligencia_id}"]`), 'Abrir pedido').click(); await espera(m);
  const p = m.janela.document.querySelector('.lai-pedido');
  const prox = p.querySelector('.lai-proximo'); assert.match(texto(prox), /Resolução 12\/2020 \(art\. 5º\)/); assert.match(texto(prox), /quinta, 24\/12\/2026/);
  assert.equal(texto(prox.querySelector('.lai-marca-informado')), MARCA, 'no cartão do próximo prazo');
  const calculados = [...p.querySelectorAll('.lai-prazo')]; assert.ok(calculados.length >= 1);
  for (const linha of calculados) assert.equal(texto(linha.querySelector('.lai-marca-informado')), MARCA, 'em cada prazo calculado da linha do tempo');
  const contado = p.querySelector('.lai-contado'); assert.equal(texto(contado.querySelector('.lai-marca-informado')), MARCA, 'em "Como foi contado"');
  const avisos = texto(p.querySelector('.lai-avisos')); assert.equal((avisos.match(/não conferidos pelo Vlado/g) || []).length, 1, 'o aviso de data traz a marca uma vez só, sem repetir');
  assert.match(avisos, /vence em 1 dia \(24\/12\/2026\)\. \(Pelos prazos que Ana Lima informou, não conferidos pelo Vlado\.\)/);
  assert.doesNotMatch(texto(p), /conferido pelo Vlado(?!\.)(?! \()/, 'nada sem conferência aparece como conferido');
  // o pedido de perfil conferido não leva a marca
  const conf = montar(); const pc = await abrirPedido(conf); assert.equal(pc.querySelector('.lai-marca-informado'), null);
  // em inglês
  const en = montar({detalhe: informado, lista, idioma: 'en', diligenciaId: informado.diligencia_id}); en.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(en);
  por(en.janela.document.querySelector(`[data-diligencia="${informado.diligencia_id}"]`), 'Open request').click(); await espera(en);
  const pe = en.janela.document.querySelector('.lai-pedido'), MARCA_EN = '(Using the deadlines Ana Lima entered, not checked by Vlado.)';
  assert.equal(texto(pe.querySelector('.lai-proximo .lai-marca-informado')), MARCA_EN);
  for (const linha of pe.querySelectorAll('.lai-prazo')) assert.equal(texto(linha.querySelector('.lai-marca-informado')), MARCA_EN);
  assert.equal(texto(pe.querySelector('.lai-contado .lai-marca-informado')), MARCA_EN);
  assert.deepEqual([m.erros, en.erros], [[], []]);
});

test('N1 da Coruja: em inglês os avisos do servidor saem traduzidos pelo código, e o pedido de prazos informados leva UMA marca (a da tela, em inglês), não a do servidor em português mais a da tela', async () => {
  const informado = FX.pedido_informado, antigo = ler('pedido_antigo_detalhe'), MARCA_EN = '(Using the deadlines Ana Lima entered, not checked by Vlado.)';
  const abrirEn = async (detalhe, lista) => { const m = montar({detalhe, lista, idioma: 'en', diligenciaId: detalhe.diligencia_id}); m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
    por(m.janela.document.querySelector(`[data-diligencia="${detalhe.diligencia_id}"]`), 'Open request').click(); await espera(m); return {m, p: m.janela.document.querySelector('.lai-pedido')}; };
  const lista = (d) => ({...FX.lista, pedidos: [{...FX.lista.pedidos[0], id: d.id, diligencia_id: d.diligencia_id, perfil: d.perfil, proximo_prazo: d.proximo_prazo}]});
  const {m, p} = await abrirEn(informado, lista(informado));
  const avisos = texto(p.querySelector('.lai-avisos'));
  assert.match(avisos, /The 20-day deadline for the reply, set by Resolução 12\/2020 \(art\. 5º\), is due in 1 day \(24\/12\/2026\)\. \(Using the deadlines Ana Lima entered, not checked by Vlado\.\)/);
  assert.equal((avisos.match(/not checked by Vlado/g) || []).length, 1, 'uma marca só'); assert.doesNotMatch(avisos, /não conferidos pelo Vlado|Pelos prazos que/, 'a marca em português do servidor sai');
  assert.match(avisos, /The MGI annual ordinance for 2027 has not been published yet \(checked on 27\/11\/2026\)\./);
  const federal = await abrirEn(FX.pedido_aguardando, lista(FX.pedido_aguardando)); const af = texto(federal.p.querySelector('.lai-avisos'));
  assert.match(af, /The ordinance on federal optional days off for 2027 is not on file: the deadline does not take them into account\. Confirm the agency’s days without office hours\./);
  assert.doesNotMatch(avisos + af, /portaria|prazo não os considera/, 'os avisos de calendário também saem em inglês');
  assert.equal(texto(p.querySelector('.lai-proximo .lai-marca-informado')), MARCA_EN);
  const velho = await abrirEn(antigo, lista(antigo)); const a2 = texto(velho.p.querySelector('.lai-avisos'));
  assert.match(a2, /Passed with no reply recorded: the 20-day deadline, set by Lei 12\.527\/2011; Decreto 7\.724\/2012 \(art\. 11, § 1º; art\. 15, § 1º\), passed on 21\/10\/2026\. Applicable: complaint for lack of reply, to the autoridade de monitoramento \(LAI, art\. 40\), from 31\/10\/2026 to 10\/11\/2026, set by Decreto 7\.724\/2012 \(art\. 22\)\./);
  assert.match(a2, /The complaint window for lack of reply, from 31\/10\/2026 to 10\/11\/2026, set by Decreto 7\.724\/2012 \(art\. 22\), ended with no complaint recorded\./);
  assert.doesNotMatch(a2, /Vencido sem resposta|terminou sem reclamação/, 'o pedido de perfil conferido também');
  assert.equal(a2.includes('Using the deadlines'), false, 'e sem marca');
  // em português o texto do servidor segue como está, com a marca dele uma vez só
  const pt = montar({detalhe: informado, lista: lista(informado), diligenciaId: informado.diligencia_id}); pt.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(pt);
  por(pt.janela.document.querySelector(`[data-diligencia="${informado.diligencia_id}"]`), 'Abrir pedido').click(); await espera(pt);
  const apt = texto(pt.janela.document.querySelector('.lai-avisos')); assert.match(apt, /vence em 1 dia \(24\/12\/2026\)\. \(Pelos prazos que Ana Lima informou, não conferidos pelo Vlado\.\)/); assert.equal((apt.match(/não conferidos pelo Vlado/g) || []).length, 1);
  // o aviso que o servidor não reconhece ao traduzir fica como veio, inteiro
  assert.equal(m.janela.Lai.textoDoAviso({codigo: 'um_codigo_novo', texto: 'Texto novo do servidor.'}), 'Texto novo do servidor.');
  assert.deepEqual([m.erros, velho.m.erros, pt.erros], [[], [], []]);
});

test('N1 da Coruja: "restam 1 dia" e "falta 1 dia" saem no singular em inglês ("1 day left"), e o plural segue plural', async () => {
  const m = montar({idioma: 'en'}); await abrirPedido(m, 'Open request');
  const L = m.janela.Lai, P = m.janela.LaiPedido;
  const aviso = n => L.textoDoAviso({codigo: 'janela_recurso_aberta', texto: `A janela para o recurso a Superior hierárquico de quem decidiu está aberta até 04/01/2027 (${n === 1 ? 'restam 1 dia' : `restam ${n} dias`}) conforme Decreto 7.724/2012 (art. 21, caput).`});
  assert.equal(aviso(1), 'The window for the appeal to Superior hierárquico de quem decidiu is open until 04/01/2027 (1 day left) under Decreto 7.724/2012 (art. 21, caput).');
  assert.match(aviso(12), /\(12 days left\)/); assert.doesNotMatch(aviso(1), /1 days/);
  assert.equal(P.estadoDoPrazo({estado: 'futuro', etapa: 'primeira', dias: 1}).texto, '1 day left'); assert.equal(P.estadoDoPrazo({estado: 'futuro', etapa: 'primeira', dias: 12}).texto, '12 days left');
  assert.doesNotMatch(L.seloDoPrazo({selo: 'em_dia', proximo_prazo: {dias: 1, data: '2027-01-04'}}).textContent, /1 days/);
  const pt = montar(); await abrirPedido(pt);
  assert.equal(pt.janela.LaiPedido.estadoDoPrazo({estado: 'futuro', etapa: 'primeira', dias: 1}).texto, 'falta 1 dia'); assert.equal(pt.janela.LaiPedido.estadoDoPrazo({estado: 'futuro', etapa: 'primeira', dias: 5}).texto, 'faltam 5 dias');
});
