'use strict';
// Pedido via LAI, parte 3 (interface/lai_eventos.js; componentes.md#lai-linha-do-tempo): "Registrar evento" com o menu vindo do servidor (eventos_disponiveis), o formulário de cada evento,
// anterior_sha256 e requisicao_id, "O pedido mudou" preservando o formulário, "o prazo mudou de A para B" (mudancas_de_prazo), a correção com motivo e a confirmação de dia sem expediente.
// As respostas do servidor são as reais (testes/fixtures/lai/).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ler = nome => JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'lai', `${nome}.json`), 'utf8'));
const FX = Object.fromEntries(['perfis', 'pedido_aguardando', 'pedido_negado', 'pedido_corrigido', 'evento_correcao_hora', 'evento_dia_sem_expediente', 'evento_resposta_negada', 'lista'].map(n => [n, ler(n)]));
const DILIGENCIA = FX.pedido_aguardando.diligencia_id;
const item = {id: DILIGENCIA, caso: 'alfa', sha256: 'e'.repeat(64), diligencia: {acao: 'Pedir o contrato do transporte escolar', responsavel: 'Ana Lima', prazo: null, estado: 'em_andamento', tipo: 'pedido_lai',
  destinatario: 'Secretaria Nacional de Transporte Escolar', origem: {redacao: 'Lacuna.', identidade: {tipo: 'livre'}}, respostas: []}, historico: []};

function montar({detalhe = FX.pedido_aguardando, evento = () => FX.evento_resposta_negada, modo = 'conta', idioma = 'pt', papel = 'admin'} = {}) {
  const chamadas = []; let atual = detalhe;
  const m = criarMesa({modo, idioma, papel, catalogo: [{id: 'alfa', titulo: 'Alfa', rodadas: []}], api: (operacao, dados) => {
    chamadas.push({operacao, dados});
    if (operacao === 'codex-listar') return {conversas: []};
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'};
    if (operacao === 'diligencias-listar') return {resultados: [item], total: 1};
    if (operacao === 'lai-listar') return {...FX.lista, pedidos: [{...FX.lista.pedidos[0], id: atual.id, diligencia_id: DILIGENCIA}]};
    if (operacao === 'lai-perfis') return FX.perfis;
    if (operacao === 'lai-detalhe') return atual;
    if (operacao === 'lai-evento') { const r = evento(dados); atual = r; return r; }
    return {};
  }});
  m.avaliar('window.contextoCaso = () => "alfa";');
  return {...m, chamadas, de: op => chamadas.filter(c => c.operacao === op)};
}
const espera = m => m.esperar(14);
const juntar = n => n.nodeType === 3 ? n.data : n.nodeType === 1 ? n.childNodes.map(juntar).join(' ') : '';
const texto = no => juntar(no).replace(/\s+/g, ' ').trim();
const digitar = (no, v) => { no.value = v; no.dispatchEvent(new Evento('input', {bubbles: true})); };
const escolher = (no, v) => { no.value = v; no.dispatchEvent(new Evento('change', {bubbles: true})); };
const por = (raiz, rotulo, seletor = 'button') => [...raiz.querySelectorAll(seletor)].find(b => texto(b) === rotulo);
async function abrirPedido(m, rotulo = 'Abrir pedido') {
  m.janela.dispatchEvent(new Evento('diligencias-abrir')); await espera(m);
  por(m.janela.document.querySelector(`[data-diligencia="${DILIGENCIA}"]`), rotulo).click(); await espera(m);
  return m.janela.document.querySelector('.lai-pedido');
}
const dialogo = m => m.janela.document.querySelector('.lai-dialogo');
const campo = (d, rotulo) => [...d.querySelectorAll('label.lai-campo')].find(l => texto(l).startsWith(rotulo))?.querySelector('input,select,textarea');
const opcao = (d, nome, valor) => d.querySelector(`input[name="lai-${nome}"][value="${valor}"]`);
const marcar = o => { o.checked = true; o.dispatchEvent(new Evento('change', {bubbles: true})); };

test('"Registrar evento": o menu vem de eventos_disponiveis; o fora de hora fica desabilitado, com a razão; a instância é a do perfil', async () => {
  const m = montar(); const p = await abrirPedido(m);
  const menu = p.querySelector('.lai-menu'); assert.equal(menu.hidden, true, 'o menu começa fechado');
  por(p, 'Registrar evento').click(); assert.equal(menu.hidden, false);
  const itens = [...menu.querySelectorAll('.lai-menu-item')];
  const doItem = nome => itens.find(li => texto(li).startsWith(nome));
  assert.equal(doItem('Resposta recebida').querySelector('button').disabled, false);
  const prorrog = doItem('Prorrogação comunicada'); assert.equal(prorrog.querySelector('button').disabled, false, 'ainda sem resposta: disponível');
  const recurso = doItem('Recurso apresentado · Superior hierárquico de quem decidiu');
  assert.equal(recurso.querySelector('button').disabled, true); assert.match(texto(recurso), /Disponível depois da resposta\./);
  assert.match(texto(doItem('Decisão recebida · Superior hierárquico de quem decidiu')), /Sem recurso apresentado nesta instância\./);
  assert.equal(recurso.querySelector('button').getAttribute('aria-disabled'), 'true');
  assert.ok(recurso.querySelector('button').getAttribute('aria-describedby'), 'a razão é lida com o botão');
  const depois = montar({detalhe: FX.pedido_negado}); const p2 = await abrirPedido(depois); por(p2, 'Registrar evento').click();
  const it2 = [...p2.querySelectorAll('.lai-menu-item')]; const prorr2 = it2.find(li => texto(li).startsWith('Prorrogação comunicada'));
  assert.match(texto(prorr2), /A resposta já foi registrada\./); assert.equal(prorr2.querySelector('button').disabled, true);
  assert.equal(it2.find(li => texto(li).startsWith('Recurso apresentado · Superior')).querySelector('button').disabled, false);
  assert.deepEqual(m.erros, []);
});

test('quem não registra (leitor) vê o pedido sem o menu nem "Corrigir este registro"', async () => {
  const m = montar(); m.avaliar('window.Sessao = {pode: op => !["lai-evento", "lai-criar", "lai-duplicar"].includes(op), pronta: Promise.resolve(), resolvida: () => true};');
  const p = await abrirPedido(m);
  assert.equal(p.querySelector('.lai-menu'), null); assert.equal(por(p, 'Corrigir este registro'), undefined);
  assert.ok(p.querySelector('.lai-linha-do-tempo'), 'lê a linha do tempo');
});

test('resposta negada: motivo alegado só aparece em "Negada"; grava por lai-evento com anterior_sha256 e requisicao_id; foca a linha nova e anuncia o próximo prazo', async () => {
  const m = montar({evento: () => FX.evento_resposta_negada}); const p = await abrirPedido(m);
  por(p, 'Registrar evento').click(); por(p, 'Resposta recebida', '.lai-menu button').click(); await espera(m);
  const d = dialogo(m); assert.ok(d); assert.match(texto(d.querySelector('h2')), /^Resposta recebida$/);
  const motivo = campo(d, 'Motivo alegado'); assert.equal(motivo.closest('label').hidden, true, 'só aparece em Negada');
  por(d, 'Registrar').click(); await espera(m);
  assert.match(texto(d.querySelector('.lai-erro')), /Preencha: Tipo da resposta\./); assert.equal(m.de('lai-evento').length, 0);
  marcar(opcao(d, 'resposta', 'negada')); assert.equal(motivo.closest('label').hidden, false);
  por(d, 'Registrar').click(); await espera(m); assert.match(texto(d.querySelector('.lai-erro')), /Preencha: Motivo alegado\./);
  escolher(motivo, 'sigilo'); digitar(campo(d, 'Data em que você tomou ciência'), '2026-12-22'); digitar(campo(d, 'Observação'), 'Por e-mail.');
  por(d, 'Registrar').click(); await espera(m); await new Promise(r => setTimeout(r, 60));
  const [{dados}] = m.de('lai-evento'); assert.match(dados.requisicao_id, /^[0-9a-f]{32}$/); delete dados.requisicao_id;
  assert.deepEqual(dados, {caso: 'alfa', id: FX.pedido_aguardando.id, anterior_sha256: FX.pedido_aguardando.sha256, tipo: 'resposta', dados: {resposta: 'negada', motivo: 'sigilo', ciencia_em: '2026-12-22'}, observacao: 'Por e-mail.'});
  assert.equal(dialogo(m), null, 'fecha');
  assert.equal(m.janela.document.activeElement.dataset.sequencia, String(FX.evento_resposta_negada.linha_do_tempo.at(-1).sequencia), 'o foco vai à linha nova');
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /^Registrado\. O próximo prazo é segunda, 04\/01\/2027\.$/);
  assert.deepEqual(m.erros, []);
});

test('"O pedido mudou": o texto do servidor aparece, o formulário fica como estava e a próxima tentativa parte do pedido atual com outro requisicao_id', async () => {
  let n = 0;
  const m = montar({evento: () => { if (n++ === 0) throw Object.assign(new Error('O pedido mudou. Atualize antes de registrar; seu formulário foi preservado.'), {result: {erro: 'O pedido mudou. Atualize antes de registrar; seu formulário foi preservado.'}}); return FX.evento_resposta_negada; }});
  const p = await abrirPedido(m);
  m.avaliar("let __n = 0; Object.defineProperty(globalThis, 'crypto', {value: {randomUUID: () => 'a1b2c3d4-' + String(++__n).padStart(4, '0') + '-4000-8000-000000000000'}, configurable: true});");
  por(p, 'Registrar evento').click(); por(p, 'Prorrogação comunicada', '.lai-menu button').click(); await espera(m);
  const d = dialogo(m); digitar(campo(d, 'Data da comunicação'), '2026-12-20'); marcar(opcao(d, 'justificativa', 'true'));
  por(d, 'Registrar').click(); await espera(m);
  assert.equal(d.querySelector('.lai-erro').getAttribute('role'), 'alert'); assert.match(texto(d.querySelector('.lai-erro')), /^O pedido mudou\. Atualize antes de registrar; seu formulário foi preservado\.$/);
  assert.ok(dialogo(m), 'segue aberto'); assert.equal(campo(d, 'Data da comunicação').value, '2026-12-20'); assert.equal(opcao(d, 'justificativa', 'true').checked, true);
  assert.equal(m.de('lai-detalhe').length, 2, 'o pedido foi relido para a próxima tentativa');
  por(d, 'Registrar').click(); await espera(m);
  const [primeira, segunda] = m.de('lai-evento'); assert.notEqual(primeira.dados.requisicao_id, segunda.dados.requisicao_id);
  assert.deepEqual(primeira.dados.dados, {comunicada_em: '2026-12-20', justificativa: true}); assert.equal(dialogo(m), null);
});

test('a correção do protocolo: o mesmo formulário preenchido, com motivo obrigatório; o original fica inteiro e substituído, e o texto diz "o prazo mudou de A para B"', async () => {
  const m = montar({detalhe: FX.pedido_aguardando, evento: () => FX.evento_correcao_hora}); const p = await abrirPedido(m);
  const proto = p.querySelector('.lai-evento[data-tipo="protocolo"]');
  por(proto, 'Mais ações', 'summary'); por(proto, 'Corrigir este registro').click(); await espera(m);
  const d = dialogo(m); assert.match(texto(d.querySelector('h2')), /^Corrigir este registro$/);
  assert.equal(campo(d, 'Hora do registro').value, '20:10'); assert.equal(campo(d, 'Data do registro').value, '2026-12-04'); assert.equal(campo(d, 'Órgão ou entidade').value, 'Secretaria Nacional de Transporte Escolar');
  digitar(campo(d, 'Hora do registro'), '18:10');
  por(d, 'Salvar correção').click(); await espera(m); assert.match(texto(d.querySelector('.lai-erro')), /Escreva o motivo da correção\./); assert.equal(m.de('lai-evento').length, 0);
  digitar(campo(d, 'Motivo da correção'), 'Hora conferida no comprovante'); por(d, 'Salvar correção').click(); await espera(m); await new Promise(r => setTimeout(r, 60));
  const [{dados}] = m.de('lai-evento'); assert.equal(dados.tipo, 'correcao'); assert.equal(dados.dados.corrige, 1); assert.equal(dados.dados.motivo, 'Hora conferida no comprovante');
  assert.equal(dados.dados.dados.hora, '18:10'); assert.equal(dados.anterior_sha256, FX.pedido_aguardando.sha256);
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /O prazo de resposta com prorrogação mudou de quarta, 06\/01\/2027 para segunda, 04\/01\/2027\./);
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /O prazo de abertura de reclamação mudou de quarta, 06\/01\/2027 para domingo, 03\/01\/2027\./);
  assert.deepEqual(m.erros, []);
});

test('depois da correção: a linha original continua inteira (20h10) com "Substituído pela correção de …, de Ana Lima", e a correção mostra "Hora: 20h10 → 18h10" e o motivo', async () => {
  const m = montar({detalhe: FX.pedido_corrigido}); const p = await abrirPedido(m);
  const original = p.querySelector('.lai-evento[data-tipo="protocolo"]'), correcao = p.querySelector('.lai-evento[data-tipo="correcao"]');
  assert.match(texto(original), /^Protocolo registrado sexta, 04\/12\/2026, 20h10 \(Brasília\)/, 'o registro original, inteiro');
  assert.match(texto(original), /Substituído pela correção de \d{2}\/\d{2}\/\d{4} às \d{2}h\d{2}, de Ana Lima Ver a correção/);
  assert.equal(por(original, 'Corrigir este registro'), undefined, 'o substituído não se corrige de novo');
  assert.match(texto(correcao), /^Correção Hora: 20h10 → 18h10 Motivo da correção: Hora conferida no comprovante/);
  por(original, 'Ver a correção').click(); assert.equal(m.janela.document.activeElement, correcao);
});

test('"Este dia não tem expediente?" abre a confirmação com a data já preenchida; tipo, hora (só se encerrou cedo) e fonte são obrigatórios; o texto diz qual vencimento mudou', async () => {
  const m = montar({evento: () => FX.evento_dia_sem_expediente}); const p = await abrirPedido(m);
  const contado = p.querySelector('.lai-contado'); por(contado, 'Este dia não tem expediente?').click(); await espera(m);
  const d = dialogo(m); assert.match(texto(d.querySelector('h2')), /^Dia sem expediente$/); assert.equal(campo(d, 'Data').value, '2026-12-28', 'a data do vencimento já vem preenchida');
  assert.equal(campo(d, 'Hora em que o expediente encerrou').closest('label').hidden, true);
  por(d, 'Registrar').click(); await espera(m); assert.match(texto(d.querySelector('.lai-erro')), /Preencha: Tipo\./);
  escolher(campo(d, 'Tipo'), 'expediente_encerrado_cedo'); assert.equal(campo(d, 'Hora em que o expediente encerrou').closest('label').hidden, false);
  escolher(campo(d, 'Tipo'), 'ponto_facultativo'); digitar(campo(d, 'De onde vem'), 'Aviso no site do órgão');
  por(d, 'Registrar').click(); await espera(m); await new Promise(r => setTimeout(r, 60));
  assert.deepEqual(m.de('lai-evento')[0].dados.dados, {data: '2026-12-28', tipo_de_dia: 'ponto_facultativo', fonte: 'Aviso no site do órgão'});
  assert.match(texto(m.janela.document.querySelector('.lai-anuncio')), /^O prazo de resposta mudou de segunda, 28\/12\/2026 para terça, 29\/12\/2026\.$/);
});

test('suspensão: a fonte (norma e link) é obrigatória e vai dentro de fonte; modo local pede o nome; inglês sai em inglês', async () => {
  const m = montar({evento: () => FX.evento_resposta_negada, modo: 'local'}); const p = await abrirPedido(m);
  por(p, 'Registrar evento').click(); por(p, 'Suspensão de prazo', '.lai-menu button').click(); await espera(m);
  const d = dialogo(m); digitar(campo(d, 'Início'), '2026-12-24'); por(d, 'Registrar').click(); await espera(m); assert.match(texto(d.querySelector('.lai-erro')), /Preencha: Norma\./);
  digitar(campo(d, 'Norma'), 'Portaria MGI 8.821/2026'); digitar(campo(d, 'Link da norma'), 'https://www.in.gov.br/portaria'); por(d, 'Registrar').click(); await espera(m);
  assert.match(texto(d.querySelector('.lai-erro')), /Escreva o seu nome\./); digitar(campo(d, 'Seu nome'), 'Ana Lima'); por(d, 'Registrar').click(); await espera(m);
  const [{dados}] = m.de('lai-evento'); assert.deepEqual(dados.dados, {inicio: '2026-12-24', fonte: {norma: 'Portaria MGI 8.821/2026', url: 'https://www.in.gov.br/portaria'}}); assert.equal(dados.autor, 'Ana Lima');
  const en = montar({idioma: 'en'}); const pe = await abrirPedido(en, 'Open request'); por(pe, 'Record event').click();
  assert.ok(por(pe, 'Reply received', '.lai-menu button')); assert.match(texto(pe.querySelector('.lai-menu')), /Available after the reply\./);
});
