'use strict';
// Pedido via LAI, parte 4 (interface/lai_recurso.js; componentes.md#lai-recursos): a janela do recurso com "Preparar o recurso" e "Registrar recurso apresentado", o modelo de cinco partes
// (lai-texto-recurso, sem IA) com a nota "O Vlado não protocola" e a exportação, "Refazer o pedido" (lai-duplicar) e o texto de quando o pedido já foi refeito. Respostas reais do servidor.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ler = nome => JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'lai', `${nome}.json`), 'utf8'));
const FX = Object.fromEntries(['perfis', 'pedido_aguardando', 'pedido_negado', 'pedido_antigo_detalhe', 'texto_recurso', 'duplicar', 'lista'].map(n => [n, ler(n)]));
const item = id => ({id, caso: 'alfa', sha256: 'e'.repeat(64), diligencia: {acao: 'Pedir o contrato do transporte escolar', responsavel: 'Ana Lima', prazo: null, estado: 'em_andamento', tipo: 'pedido_lai',
  destinatario: 'Secretaria Nacional de Transporte Escolar', origem: {redacao: 'Lacuna.', identidade: {tipo: 'livre'}}, respostas: []}, historico: []});

function montar({detalhe, duplicar = () => FX.duplicar, texto = () => FX.texto_recurso, idioma = 'pt', podeDuplicar = true} = {}) {
  const chamadas = []; const dilig = detalhe.diligencia_id;
  const m = criarMesa({modo: 'conta', idioma, catalogo: [{id: 'alfa', titulo: 'Alfa', rodadas: []}], api: (operacao, dados) => {
    chamadas.push({operacao, dados});
    if (operacao === 'codex-listar') return {conversas: []};
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'};
    if (operacao === 'diligencias-listar') return {resultados: [item(dilig)], total: 1};
    if (operacao === 'lai-listar') return {...FX.lista, pedidos: [{...FX.lista.pedidos[0], id: detalhe.id, diligencia_id: dilig}]};
    if (operacao === 'lai-perfis') return FX.perfis;
    if (operacao === 'lai-detalhe') return dados.id === detalhe.id ? detalhe : FX.pedido_aguardando;
    if (operacao === 'lai-texto-recurso') return texto(dados);
    if (operacao === 'lai-duplicar') return duplicar(dados);
    if (operacao === 'lai-calcular') return {estado: 'incompleto', perfil: FX.perfis.perfis[0] && {id: 'federal-executivo', versao: '2026-11-27.1', conferido: true, informado_por: null}, calculo: null, falta: ['data']};
    return {};
  }});
  m.avaliar('window.contextoCaso = () => "alfa";');
  if (!podeDuplicar) m.avaliar('window.Sessao = {pode: op => op !== "lai-duplicar", pronta: Promise.resolve(), resolvida: () => true};');
  return {...m, chamadas, dilig, de: op => chamadas.filter(c => c.operacao === op)};
}
const espera = m => m.esperar(14);
const juntar = n => n.nodeType === 3 ? n.data : n.nodeType === 1 ? n.childNodes.map(juntar).join(' ') : '';
const texto = no => juntar(no).replace(/\s+/g, ' ').trim();
const por = (raiz, rotulo, seletor = 'button') => [...raiz.querySelectorAll(seletor)].find(b => texto(b) === rotulo);
async function abrirPedido(m, rotulo = 'Abrir pedido') {
  m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
  por(m.janela.document.querySelector(`[data-diligencia="${m.dilig}"]`), rotulo).click(); await espera(m);
  return m.janela.document.querySelector('.lai-pedido');
}
const dialogo = m => m.janela.document.querySelector('.lai-dialogo');

test('a janela do recurso aberta oferece "Preparar o recurso" (secundário) e "Registrar recurso apresentado" (link)', async () => {
  const m = montar({detalhe: FX.pedido_negado}); const p = await abrirPedido(m);
  const janela = p.querySelector('.lai-prazo[data-etapa="primeira"]');
  assert.ok(por(janela, 'Preparar o recurso')); assert.ok(por(janela, 'Registrar recurso apresentado'));
  por(janela, 'Registrar recurso apresentado').click(); await espera(m);
  assert.match(texto(dialogo(m).querySelector('h2')), /^Recurso apresentado · Superior hierárquico de quem decidiu$/);
  assert.equal(p.querySelector('.lai-prazo[data-etapa="resposta"] .lai-acoes-prazo'), null, 'só a janela do recurso leva as ações');
  assert.deepEqual(m.erros, []);
});

test('"Preparar o recurso": camada com as cinco partes editáveis, os alertas, a nota "O Vlado não protocola" e a exportação do .md com o que a pessoa escreveu', async () => {
  const m = montar({detalhe: FX.pedido_negado}); const p = await abrirPedido(m);
  por(p.querySelector('.lai-prazo[data-etapa="primeira"]'), 'Preparar o recurso').click(); await espera(m);
  assert.deepEqual(m.de('lai-texto-recurso')[0].dados, {caso: 'alfa', id: FX.pedido_negado.id, instancia: 'primeira'});
  const d = dialogo(m); assert.match(texto(d.querySelector('h2')), /^Recurso: Superior hierárquico de quem decidiu$/);
  const rubricas = [...d.querySelectorAll('.lai-rubrica')].map(texto);
  assert.deepEqual(rubricas, ['O PEDIDO ORIGINAL', 'A RESPOSTA RECEBIDA', 'O QUE FALTA', 'FUNDAMENTOS DO RECURSO (RASCUNHO: REVISE)', 'NORMA CITADA']);
  assert.match(texto(d), /O recurso não deve abordar um novo assunto/);
  assert.match(texto(d), /Rascunho para você revisar e adaptar\. Confira no modelo da WikiLAI ou da Transparência Brasil antes de protocolar\. O Vlado não protocola o recurso/);
  assert.match(texto(d), /A CGU orienta mostrar o que foi pedido e o que falta\. O recurso não deve trazer assunto novo: pergunta nova pede pedido novo\./);
  const areas = [...d.querySelectorAll('textarea')]; assert.equal(areas.length, 5);
  assert.match(areas[1].value, /Negada/); assert.match(areas[3].value, /fundamento legal da classificação/);
  areas[2].value = 'O contrato e os aditivos de 2025.'; areas[2].dispatchEvent(new Evento('input', {bubbles: true}));
  let baixado = null; m.avaliar('window.download = (blob, nome) => { window.__baixado = {blob, nome}; };');
  por(d, 'Exportar texto do recurso').click(); await espera(m);
  baixado = m.janela.__baixado; assert.equal(baixado.nome, FX.texto_recurso.nome_arquivo);
  assert.deepEqual(m.erros, []);
  por(d, 'Fechar').click(); assert.equal(dialogo(m), null);
});

test('o texto do recurso não é sugestão da IA nem promessa: nenhuma marca de IA, e o motivo sem fundamento conferido pede o argumento da pessoa', async () => {
  const sem = {...FX.texto_recurso, fundamentos_conferidos: false};
  const m = montar({detalhe: FX.pedido_negado, texto: () => sem}); const p = await abrirPedido(m);
  por(p.querySelector('.lai-prazo[data-etapa="primeira"]'), 'Preparar o recurso').click(); await espera(m);
  const d = dialogo(m); assert.doesNotMatch(texto(d), /sugest[aã]o da IA|gerado por IA/i);
  assert.match(texto(d), /O motivo alegado não tem fundamento conferido pelo Vlado: o texto traz um espaço para você escrever o seu\./);
});

test('pedido que perdeu a janela: "Refazer o pedido" cria a diligência do pedido novo e abre o protocolo já com o órgão e o canal', async () => {
  const m = montar({detalhe: FX.pedido_antigo_detalhe, duplicar: () => FX.duplicar}); const p = await abrirPedido(m);
  assert.match(texto(p.querySelector('.lai-avisos')), /✕ Vencido sem resposta registrada: o prazo de 20 dias/, 'o aviso de vencido leva o sinal de erro');
  assert.ok(p.querySelector('.lai-aviso-erro'));
  por(p, 'Refazer o pedido').click(); await espera(m);
  const [{dados}] = m.de('lai-duplicar'); assert.match(dados.requisicao_id, /^[0-9a-f]{32}$/); assert.deepEqual({caso: dados.caso, id: dados.id}, {caso: 'alfa', id: FX.pedido_antigo_detalhe.id});
  const d = dialogo(m); assert.match(texto(d.querySelector('h2')), /^Registrar protocolo$/);
  assert.equal([...d.querySelectorAll('label.lai-campo')].find(l => texto(l).startsWith('Órgão ou entidade')).querySelector('input').value, 'Secretaria Nacional de Transporte Escolar');
  await new Promise(r => setTimeout(r, 60));
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /^Pedido refeito\. Registre o protocolo do pedido novo\.$/);
  assert.deepEqual(m.erros, []);
});

test('o pedido já foi refeito e a diligência do novo está cancelada: "Este pedido já foi refeito. Reabra a diligência do pedido novo para continuar.", com o link para ele', async () => {
  const novo = 'L' + '7'.repeat(32);
  const m = montar({detalhe: FX.pedido_antigo_detalhe, duplicar: () => ({...FX.duplicar, existente: true, diligencia_cancelada: true, pedido_novo: novo})}); const p = await abrirPedido(m);
  por(p, 'Refazer o pedido').click(); await espera(m);
  const bloco = p.querySelector('.lai-refeito'); assert.ok(bloco);
  assert.match(texto(bloco), /^! Este pedido já foi refeito\. Reabra a diligência do pedido novo para continuar\. Ver o pedido novo$/);
  assert.doesNotMatch(texto(bloco), /já existe/i, 'não só "já existe"');
  assert.equal(dialogo(m), null, 'não cria nada nem abre o protocolo');
  await new Promise(r => setTimeout(r, 60));
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /Este pedido já foi refeito\. Reabra a diligência do pedido novo/);
  por(bloco, 'Ver o pedido novo').click(); await espera(m);
  assert.equal(m.de('lai-detalhe').at(-1).dados.id, novo, 'o link leva ao pedido novo');
});

test('pedido refeito com a diligência viva: "Este pedido já foi refeito." com o link; sem protocolo do novo: oferece registrá-lo; sem a capacidade, não há "Refazer o pedido"', async () => {
  const novo = 'L' + '8'.repeat(32);
  const m = montar({detalhe: FX.pedido_antigo_detalhe, duplicar: () => ({...FX.duplicar, existente: true, diligencia_cancelada: false, pedido_novo: novo})}); const p = await abrirPedido(m);
  por(p, 'Refazer o pedido').click(); await espera(m);
  assert.match(texto(p.querySelector('.lai-refeito')), /^Este pedido já foi refeito\. Ver o pedido novo$/);
  const sem = montar({detalhe: FX.pedido_antigo_detalhe, duplicar: () => ({...FX.duplicar, existente: true, diligencia_cancelada: false, pedido_novo: null})}); const p2 = await abrirPedido(sem);
  por(p2, 'Refazer o pedido').click(); await espera(sem);
  assert.match(texto(p2.querySelector('.lai-refeito')), /Este pedido já tem uma diligência para refazê-lo; falta registrar o protocolo dela\. Registrar o protocolo do pedido novo/);
  const nao = montar({detalhe: FX.pedido_antigo_detalhe, podeDuplicar: false}); const p3 = await abrirPedido(nao);
  assert.equal(por(p3, 'Refazer o pedido'), undefined);
  const aberto = montar({detalhe: FX.pedido_negado}); const p4 = await abrirPedido(aberto); assert.equal(por(p4, 'Refazer o pedido'), undefined, 'a janela ainda está aberta: nada a refazer');
});

test('o servidor recusa refazer: o texto dele aparece e nada é aberto; em inglês, a frase da duplicação sai em inglês', async () => {
  const m = montar({detalhe: FX.pedido_antigo_detalhe, duplicar: () => { throw Object.assign(new Error('Este pedido ainda pode ser recorrido.'), {result: {erro: 'Este pedido ainda pode ser recorrido.'}}); }}); const p = await abrirPedido(m);
  por(p, 'Refazer o pedido').click(); await espera(m);
  assert.match(texto(p.querySelector('.lai-acoes')), /Este pedido ainda pode ser recorrido\./); assert.equal(dialogo(m), null);
  const en = montar({detalhe: FX.pedido_antigo_detalhe, duplicar: () => ({...FX.duplicar, existente: true, diligencia_cancelada: true, pedido_novo: 'L' + '7'.repeat(32)}), idioma: 'en'}); const pe = await abrirPedido(en, 'Open request');
  por(pe, 'File the request again').click(); await espera(en);
  assert.match(texto(pe.querySelector('.lai-refeito')), /^! This request was already redone\. Reopen the follow-up of the new request to continue\. See the new request$/);
});

test('CMRI sem data (R-LAI-8): a linha diz "sem data calculável" com o texto do servidor e oferece "Informar a data de autuação", que corrige o recurso com o motivo já escrito', async () => {
  const base = JSON.parse(JSON.stringify(FX.pedido_negado));
  base.linha_do_tempo.push({sequencia: 3, tipo: 'recurso', natureza: 'registrado', observacao: '', quando: null, registrado_em_utc: '2026-11-28T10:40:00+00:00', registrado_por: 'Ana Lima', retirado_por: null, substituido_por: null,
    dados: {instancia: 'cmri', apresentado_em: '2027-03-01'}, dados_efetivos: {instancia: 'cmri', apresentado_em: '2027-03-01'}});
  base.prazos_calculados.push({etapa: 'cmri', tipo_do_prazo: 'decisao', estado: 'sem_data_calculavel', natureza: 'calculado', nome: 'Comissão Mista de Reavaliação de Informações', norma: 'Decreto 7.724/2012 (arts. 48 e 50)',
    texto: 'Decisão da CMRI: sem data calculável. Pela norma, até a 3ª reunião ordinária depois da autuação, com reuniões mensais: cerca de três meses.'});
  const m = montar({detalhe: base, duplicar: () => FX.duplicar}); const p = await abrirPedido(m);
  const linha = p.querySelector('.lai-prazo[data-etapa="cmri"]'); assert.match(texto(linha), /Decisão da CMRI: sem data calculável\. Pela norma, até a 3ª reunião ordinária depois da autuação/);
  assert.doesNotMatch(texto(linha), /faltam|vence|venceu/, 'nenhum aviso de vencimento sem data');
  por(linha, 'Informar a data de autuação').click(); await espera(m);
  const d = dialogo(m); assert.match(texto(d.querySelector('h2')), /^Corrigir este registro · /);
  const campo = rot => [...d.querySelectorAll('label.lai-campo')].find(l => texto(l).startsWith(rot))?.querySelector('input,select,textarea');
  assert.equal(campo('Motivo da correção').value, 'Data de autuação informada'); assert.equal(campo('Data do recurso').value, '2027-03-01');
  campo('Data de autuação').value = '2027-03-10'; campo('Data de autuação').dispatchEvent(new Evento('input', {bubbles: true}));
  por(d, 'Salvar correção').click(); await espera(m);
  const [{dados}] = m.de('lai-evento'); assert.equal(dados.tipo, 'correcao'); assert.equal(dados.dados.corrige, 3); assert.equal(dados.dados.dados.autuada_em, '2027-03-10'); assert.equal(dados.dados.dados.instancia, 'cmri');
});
