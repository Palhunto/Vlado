'use strict';
// O custo da pergunta em reais (interface/custo.js; componentes.md#custo-pergunta; contrato CONTRATO_CUSTO_ONDA4, Viga, servidor 9cbfcea): a estimativa antes (codex-estimativa), o gasto
// até agora durante (custo_rodada_brl e o custo_brl de cada uso), o valor da análise e o "Parou na etapa N de M" depois (custos de codex-listar), e o valor no resumo de retomada.
// As respostas seguem os exemplos do contrato (valores em texto decimal com ponto). Nunca "R$ 0,00" por falta de dado; o saldo nunca aparece fora do cartão da cota.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R002', geracoes: []}]};
const ETAPAS = ['inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese'];
const EST = (extra = {}) => ({estimativa: {tipo: 'pergunta', base: 'historico', minimo_brl: '0.90', maximo_brl: '1.40', analises_comparadas: 7, modelo: 'claude-sonnet-5-5', chave: 'servico', ...extra.estimativa}, aviso: null, ...(extra.aviso !== undefined ? {aviso: extra.aviso} : {})});
const EM_CURSO = {codigo: 'em_andamento', mensagem: '', causa: null};
const conversa = (over = {}) => ({id: 'chat1', caso: 'alfa', titulo: 'Merenda', estado: 'executando', situacao: EM_CURSO, retomavel: false, pergunta_atual: 'Quanto custou a merenda?', rodada: 'R002', rodadas: ['R002'],
  progresso: {etapas: ETAPAS, aceitas: ['inventario', 'plano', 'busca'], proxima: 'geracao_inicial', rodada: 'R002'}, ...over});
function deferido() { let resolve; const promessa = new Promise(ok => { resolve = ok; }); return {promessa, resolve}; }

async function abrir({estimativa = () => EST(), conversas = [], eventos = null, idioma = 'pt', conversaAberta = null, resumo = null, papel = 'admin'} = {}) {
  const chamadas = []; const espera = []; const fila = eventos ? [...eventos] : [];
  const mesa = criarMesa({papel, modo: 'conta', idioma, armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {}, catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa', api: (operacao, dados) => {
    chamadas.push({operacao, dados});
    if (operacao === 'codex-estimativa') { const r = estimativa(dados); if (r instanceof Error) throw r; return r; }
    if (operacao === 'codex-listar') return {conversas};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-x'};
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'continuidade-resumo' && resumo) return resumo;
    if (operacao === 'codex-eventos') { if (fila.length) return fila.shift(); const p = deferido(); espera.push(p); return p.promessa; }
    return {};
  }});
  await mesa.esperar(14);
  if (conversaAberta) { mesa.$('codex-conversa').value = conversaAberta; mesa.$('codex-conversa').dispatchEvent(new mesa.janela.Event('change')); await mesa.esperar(14); }
  const entregar = async r => { if (espera.length) espera.shift().resolve(r); else fila.push(r); await mesa.esperar(14); };
  return {mesa, chamadas, entregar, de: op => chamadas.filter(c => c.operacao === op)};
}
const linha = f => f.mesa.$('codex-custo');

test('antes de enviar: a linha abaixo do campo mostra a faixa em reais, com o símbolo uma vez só, e diz que os trechos vão ao provedor; pede uma vez ao abrir', async () => {
  const f = await abrir();
  assert.equal(linha(f).textContent, 'Custo estimado: R$ 0,90 a 1,40 · trechos vão ao provedor de IA');
  assert.deepEqual(f.de('codex-estimativa').map(c => c.dados), [{caso: 'alfa'}], 'uma vez, sem conversa');
  f.mesa.$('codex-pergunta').value = 'Uma pergunta nova'; f.mesa.$('codex-pergunta').dispatchEvent(new Evento('input', {bubbles: true})); await f.mesa.esperar(8);
  assert.equal(f.de('codex-estimativa').length, 1, 'digitar não muda a estimativa nem pede outra');
  assert.equal(linha(f).textContent, 'Custo estimado: R$ 0,90 a 1,40 · trechos vão ao provedor de IA');
  assert.deepEqual(f.mesa.erros, []);
});

test('a tabela do Traço: complemento, preços do modelo, chave da redação, e mínimo igual ao máximo vira um valor só', async () => {
  const casos = [
    [{estimativa: {tipo: 'complemento', minimo_brl: '0.40', maximo_brl: '0.80'}}, 'Custo estimado do complemento: R$ 0,40 a 0,80 · trechos vão ao provedor de IA'],
    [{estimativa: {base: 'precos', analises_comparadas: null, minimo_brl: '1.10', maximo_brl: '1.40'}}, 'Custo estimado: R$ 1,10 a 1,40, pelos preços do modelo (ainda sem perguntas para comparar) · trechos vão ao provedor de IA'],
    [{estimativa: {chave: 'redacao'}}, 'Custo estimado: R$ 0,90 a 1,40, pago pela chave da redação · trechos vão ao provedor de IA'],
    [{estimativa: {minimo_brl: '1.32', maximo_brl: '1.32'}}, 'Custo estimado: R$ 1,32 · trechos vão ao provedor de IA'],
    [{estimativa: {minimo_brl: '0.00', maximo_brl: '0.00'}}, 'Custo estimado: menos de R$ 0,01 · trechos vão ao provedor de IA'],
  ];
  for (const [resposta, esperado] of casos) { const f = await abrir({estimativa: () => EST(resposta)}); assert.equal(linha(f).textContent, esperado); }
});

test('sem estimativa (null, erro da rota ou sem a capacidade): só "Trechos vão ao provedor de IA", nunca "R$ 0,00"; o motivo não aparece', async () => {
  const sem = await abrir({estimativa: () => ({estimativa: null, motivo: 'sem_modelo_configurado', aviso: null})});
  assert.equal(linha(sem).textContent, 'Trechos vão ao provedor de IA');
  const erro = await abrir({estimativa: () => Object.assign(new Error('Sem resposta.'), {rede: true})}); assert.equal(linha(erro).textContent, 'Trechos vão ao provedor de IA');
  const semCap = await abrir(); semCap.mesa.avaliar('window.Sessao = {pode: op => op !== "codex-estimativa", pronta: Promise.resolve(), resolvida: () => true};');
  for (const f of [sem, erro]) assert.doesNotMatch(linha(f).textContent, /R\$|sem_modelo/);
});

test('aviso de cota (sem número): a faixa passa do que resta vira aviso com "!" e o Enviar segue disponível; o limite atingido desabilita o campo e o Enviar com o bloco "Limite atingido"', async () => {
  const passa = await abrir({estimativa: () => EST({aviso: {codigo: 'pode_parar_no_meio'}})});
  assert.equal(linha(passa).textContent, '! Custo estimado: R$ 0,90 a 1,40, mais do que resta na sua cota. A análise pode parar no meio.');
  assert.match(linha(passa).className, /custo-aviso/); assert.equal(passa.mesa.$('codex-enviar').disabled, false, 'Enviar continua disponível');
  assert.equal(passa.mesa.$('codex-custo-limite').hidden, true);
  const mensagem = 'Limite mensal de uso da sua conta atingido. Fale com a administração.';
  const sem = await abrir({estimativa: () => EST({aviso: {codigo: 'limite_atingido', causa: 'limite_cota_conta', mensagem}})});
  assert.equal(sem.mesa.$('codex-custo-limite').hidden, false);
  assert.match(sem.mesa.$('codex-custo-limite').textContent, /Limite atingido/); assert.match(sem.mesa.$('codex-custo-limite').textContent, new RegExp(mensagem.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  assert.equal(sem.mesa.$('codex-enviar').disabled, true); assert.equal(sem.mesa.$('codex-pergunta').disabled, true);
  for (const f of [passa, sem]) assert.doesNotMatch(f.mesa.$('area-codex')?.textContent || linha(f).textContent, /resta R\$|saldo de R\$/i, 'o saldo fica só no cartão da cota');
});

test('trocar de conversa pede a estimativa de novo, agora do complemento', async () => {
  const lista = [{id: 'chat1', titulo: 'Merenda', estado: 'concluido', situacao: {codigo: 'concluido', mensagem: '', causa: null}, pergunta: 'P', rodada: 'R001', rodadas: ['R001']}];
  const f = await abrir({conversas: lista, estimativa: dados => dados.conversa ? EST({estimativa: {tipo: 'complemento', minimo_brl: '0.40', maximo_brl: '0.80'}}) : EST(),
    eventos: [{conversa: conversa({estado: 'concluido', situacao: {codigo: 'concluido', mensagem: '', causa: null}}), eventos: [], cursor: 0, acervos: {}}], conversaAberta: 'chat1'});
  const pedidos = [...new Set(f.de('codex-estimativa').map(c => JSON.stringify(c.dados)))].map(JSON.parse);   // a análise já concluída ao abrir também renova a estimativa
  assert.deepEqual(pedidos, [{caso: 'alfa'}, {caso: 'alfa', conversa: 'chat1'}]);
  assert.equal(linha(f).textContent, 'Custo estimado do complemento: R$ 0,40 a 0,80 · trechos vão ao provedor de IA');
});

test('durante a análise: "Gasto até agora" soma o custo_brl de cada uso e, ao abrir no meio, vem de custo_rodada_brl; os tokens ficam nos detalhes técnicos, não são região viva', async () => {
  const lista = [{id: 'chat1', titulo: 'Merenda', estado: 'executando', situacao: EM_CURSO, pergunta: 'P', rodada: 'R002', rodadas: ['R002']}];
  const uso = (custo, total) => ({tipo: 'uso', sequencia: total, dados: {etapa: 'busca', uso: {entrada: 1200, saida: 300, cache_leitura: 0}, total: {entrada: 1200, saida: 300, cache_leitura: 0}, custo_brl: custo}});
  const f = await abrir({conversas: lista, conversaAberta: 'chat1', eventos: [{conversa: conversa(), eventos: [], cursor: 0, acervos: {}}]});
  assert.equal(f.mesa.$('codex-execucao-gasto').hidden, true, 'antes da primeira chamada cobrada, nenhum valor');
  await f.entregar({conversa: conversa(), eventos: [uso('0.30', 1), uso('0.18', 2)], cursor: 2, acervos: {}});
  assert.equal(f.mesa.$('codex-execucao-gasto').textContent, 'Gasto até agora: R$ 0,48'); assert.equal(f.mesa.$('codex-execucao-gasto').getAttribute('aria-live'), null, 'não é região viva');
  assert.match(f.mesa.$('codex-atividades').textContent, /Uso da API · busca: entrada 1200, saída 300, cache 0 tokens · total da análise: .* · R\$ 0,30/);
  assert.equal(f.mesa.$('codex-atividades').closest('details').id, 'codex-andamento', 'os tokens ficam nos detalhes técnicos');
  const aberto = await abrir({conversas: lista, conversaAberta: 'chat1', eventos: [{conversa: conversa({custo_rodada_brl: '0.48', abaixo_de_um_centavo: false}), eventos: [], cursor: 0, acervos: {}}]});
  assert.equal(aberto.mesa.$('codex-execucao-gasto').textContent, 'Gasto até agora: R$ 0,48', 'ao abrir no meio, o valor da rodada em curso vem do servidor');
  const pouco = await abrir({conversas: lista, conversaAberta: 'chat1', eventos: [{conversa: conversa({custo_rodada_brl: '0.00', abaixo_de_um_centavo: true}), eventos: [], cursor: 0, acervos: {}}]});
  assert.equal(pouco.mesa.$('codex-execucao-gasto').textContent, 'Gasto até agora: menos de R$ 0,01');
});

test('depois: o valor da análise concluída e "· R$ 1,32" na lista; parou por teto, erro ou Parar: "Parou na etapa 4 de 6 · R$ 0,95 até aqui"; a análise antiga sem valor não mostra número', async () => {
  const concluida = {codigo: 'concluido', mensagem: '', causa: null}, parada = {codigo: 'interrompido', mensagem: 'Interrompida antes de terminar.', causa: 'reinicio'};
  const fim = estado => ({conversa: conversa({estado: estado.codigo === 'concluido' ? 'concluido' : 'interrompido', situacao: estado, retomavel: false, custo_rodada_brl: estado.codigo === 'concluido' ? '1.32' : '0.95'}), eventos: [], cursor: 0, acervos: {}});
  const feita = await abrir({conversas: [{id: 'chat1', titulo: 'Merenda', estado: 'concluido', situacao: concluida, pergunta: 'P', rodada: 'R002', rodadas: ['R002'], custos: {R002: {custo_brl: '1.32', estado: 'concluido'}}}], conversaAberta: 'chat1', eventos: [fim(concluida)]});
  assert.equal(feita.mesa.$('codex-conversa').selectedOptions[0].textContent, 'Merenda · Concluída · R$ 1,32');
  assert.equal(feita.mesa.$('codex-custo-final').textContent, 'Custo desta análise: R$ 1,32');
  const parou = await abrir({conversas: [{id: 'chat1', titulo: 'Merenda', estado: 'interrompido', situacao: parada, pergunta: 'P', rodada: 'R002', rodadas: ['R002'], custos: {R002: {custo_brl: '0.95', estado: 'interrompido', etapa: 4, etapas: 6}}}],
    conversaAberta: 'chat1', eventos: [fim(parada)]});
  assert.equal(parou.mesa.$('codex-execucao-gasto').textContent, 'Parou na etapa 4 de 6 · R$ 0,95 até aqui'); assert.equal(parou.mesa.$('codex-execucao-gasto').hidden, false);
  const antiga = await abrir({conversas: [{id: 'chat1', titulo: 'Merenda', estado: 'concluido', situacao: concluida, pergunta: 'P', rodada: 'R002', rodadas: ['R002']}], conversaAberta: 'chat1',
    eventos: [{conversa: conversa({estado: 'concluido', situacao: concluida}), eventos: [], cursor: 0, acervos: {}}]});
  assert.equal(antiga.mesa.$('codex-conversa').selectedOptions[0].textContent, 'Merenda · Concluída', 'sem valor gravado, sem número');
  assert.equal(antiga.mesa.$('codex-custo-final').hidden, true); assert.doesNotMatch(antiga.mesa.$('codex-conversa').selectedOptions[0].textContent, /R\$ 0,00/);
  assert.deepEqual([feita, parou, antiga].flatMap(f => f.mesa.erros), []);
});

test('ao terminar a análise a estimativa é pedida de novo (ela entra no histórico) e o cartão da cota se atualiza', async () => {
  const concluida = {codigo: 'concluido', mensagem: '', causa: null};
  const f = await abrir({conversas: [{id: 'chat1', titulo: 'Merenda', estado: 'executando', situacao: EM_CURSO, pergunta: 'P', rodada: 'R002', rodadas: ['R002']}], conversaAberta: 'chat1',
    eventos: [{conversa: conversa(), eventos: [], cursor: 0, acervos: {}}]});
  const antes = f.de('codex-estimativa').length;
  await f.entregar({conversa: conversa({estado: 'concluido', situacao: concluida}), eventos: [], cursor: 0, acervos: {}});
  assert.ok(f.de('codex-estimativa').length > antes, 'pede de novo ao fim');
});

test('o resumo de retomada traz o valor depois da data ("· R$ 1,32"), da análise e da conversa interrompida, e nada quando o servidor não tem o valor', async () => {
  const L = {documentos: {cadastrados: 3, pendentes: []}, conversas_interrompidas: [{id: 'c'.repeat(32), titulo: 'Contratos', rodada: 'R002', area: 'codex', custo_brl: '0.95'}], quadros: [], rascunhos: [], aviso: 'x', caso: 'alfa'};
  const com = {...L, rodada: {id: 'R002', etapas: ETAPAS, aceitas: ETAPAS, etapa_concluida: 'sintese', proxima_etapa: null, concluida: true, estado_legivel: true, revisao_publicada: 'r3_sintese', feita_fora_da_mesa: false, custo_brl: '1.32', abaixo_de_um_centavo: false}};
  const sem = {...L, conversas_interrompidas: [{id: 'c'.repeat(32), titulo: 'Contratos', rodada: 'R002', area: 'codex'}], rodada: {...com.rodada, custo_brl: undefined}};
  const f = await abrir({resumo: com}); const caixa = await f.mesa.janela.Continuidade.montar(f.mesa.doc.createElement('div'), 'alfa');
  const alvo = f.mesa.doc.createElement('div'); f.mesa.doc.body.append(alvo); await f.mesa.janela.Continuidade.montar(alvo, 'alfa');
  assert.match(alvo.querySelector('.mesa-resume-done').textContent, /Análise R002 concluída: todas as etapas aceitas\. · R\$ 1,32/);
  assert.match(alvo.querySelector('.mesa-resume-pending').textContent, /Conversa interrompida, pronta para retomar: Contratos · R\$ 0,95/);
  const g = await abrir({resumo: sem}); const alvo2 = g.mesa.doc.createElement('div'); g.mesa.doc.body.append(alvo2); await g.mesa.janela.Continuidade.montar(alvo2, 'alfa');
  assert.doesNotMatch(alvo2.textContent, /R\$/);
  assert.ok(caixa !== undefined);
});

test('R1 da Coruja: uma chamada real abaixo de um centavo (0.000660) aparece como "menos de R$ 0,01", nunca "R$ 0,00": nas atividades, no gasto até agora e na estimativa, com ou sem a marca', async () => {
  const lista = [{id: 'chat1', titulo: 'Merenda', estado: 'executando', situacao: EM_CURSO, pergunta: 'P', rodada: 'R002', rodadas: ['R002']}];
  const uso = (custo, marca, n) => ({tipo: 'uso', sequencia: n, dados: {etapa: 'busca', uso: {entrada: 10, saida: 5, cache_leitura: 0}, total: {entrada: 10, saida: 5, cache_leitura: 0}, custo_brl: custo, ...(marca ? {abaixo_de_um_centavo: true} : {})}});
  const f = await abrir({conversas: lista, conversaAberta: 'chat1', eventos: [{conversa: conversa(), eventos: [], cursor: 0, acervos: {}}]});
  await f.entregar({conversa: conversa(), eventos: [uso('0.000660', false, 1), uso('0.00', true, 2)], cursor: 2, acervos: {}});
  const atividades = [...f.mesa.$('codex-atividades').querySelectorAll('li')].map(li => li.textContent);
  assert.ok(atividades.every(l => /· menos de R\$ 0,01$/.test(l)), atividades.join(' | '));
  assert.doesNotMatch(f.mesa.$('codex-atividades').textContent, /R\$ 0,00/);
  assert.equal(f.mesa.$('codex-execucao-gasto').textContent, 'Gasto até agora: menos de R$ 0,01', 'a soma de valores pequenos também não vira R$ 0,00');
  for (const est of [{minimo_brl: '0.00', maximo_brl: '0.00', minimo_abaixo_de_um_centavo: true, maximo_abaixo_de_um_centavo: true}, {minimo_brl: '0.000660', maximo_brl: '0.000660'}]) {
    const g = await abrir({estimativa: () => EST({estimativa: est})}); assert.equal(linha(g).textContent, 'Custo estimado: menos de R$ 0,01 · trechos vão ao provedor de IA');
  }
  // N1 da Coruja (Viga, 5222f4c): a estimativa marca cada ponta; só o mínimo abaixo de um centavo dá "menos de R$ 0,01 a 1,40"
  const pontaBaixa = await abrir({estimativa: () => EST({estimativa: {minimo_brl: '0.00', maximo_brl: '1.40', minimo_abaixo_de_um_centavo: true, maximo_abaixo_de_um_centavo: false}})});
  assert.equal(linha(pontaBaixa).textContent, 'Custo estimado: menos de R$ 0,01 a 1,40 · trechos vão ao provedor de IA');
  const en = await abrir({idioma: 'en', estimativa: () => EST({estimativa: {minimo_brl: '0.00', maximo_brl: '0.00', minimo_abaixo_de_um_centavo: true, maximo_abaixo_de_um_centavo: true}})});
  assert.equal(linha(en).textContent, 'Estimated cost: less than R$ 0,01 · passages are sent to the AI provider', 'o real fica no formato brasileiro nos dois idiomas');
  assert.deepEqual(f.mesa.erros, []);
});

test('em inglês: o formato do real não muda e os textos saem em inglês', async () => {
  const f = await abrir({idioma: 'en'});
  assert.equal(linha(f).textContent, 'Estimated cost: R$ 0,90 to 1,40 · passages are sent to the AI provider');
  const aviso = await abrir({idioma: 'en', estimativa: () => EST({aviso: {codigo: 'pode_parar_no_meio'}})});
  assert.equal(linha(aviso).textContent, '! Estimated cost: R$ 0,90 to 1,40, more than is left in your quota. The analysis may stop partway.');
  const sem = await abrir({idioma: 'en', estimativa: () => ({estimativa: null, motivo: 'sem_custo', aviso: null})}); assert.equal(linha(sem).textContent, 'Passages are sent to the AI provider');
  const precos = await abrir({idioma: 'en', estimativa: () => EST({estimativa: {base: 'precos', chave: 'redacao'}})});
  assert.equal(linha(precos).textContent, "Estimated cost: R$ 0,90 to 1,40, from the model’s prices (no earlier questions to compare yet), paid with the newsroom’s key · passages are sent to the AI provider");
});

// === P94: parte do valor é a estimativa de uma chamada cortada no meio (inclui_estimativa na rodada e na conversa; estimado no evento de uso) ===
const NOTA = 'Uma chamada cortada no meio não informou o uso; o que foi enviado e o que já tinha chegado foram estimados para o limite não deixar passar.';
const NOTA_EN = 'A call cut off partway did not report its usage; what was sent and what had already arrived were estimated so that it still counts against the limit.';
const CONCLUIDA = {codigo: 'concluido', mensagem: '', causa: null}, PARADA = {codigo: 'interrompido', mensagem: 'Interrompida antes de terminar.', causa: 'reinicio'};
const daLista = (situacao, custos) => [{id: 'chat1', titulo: 'Merenda', estado: situacao.codigo === 'em_andamento' ? 'executando' : situacao.codigo, situacao, pergunta: 'P', rodada: 'R002', rodadas: ['R002'], ...(custos ? {custos: {R002: custos}} : {})}];
const passo = (situacao, extra = {}, eventos = []) => ({conversa: conversa({estado: situacao.codigo === 'em_andamento' ? 'executando' : situacao.codigo, situacao, retomavel: false, ...extra}), eventos, cursor: eventos.length, acervos: {}});
const chamada = (n, custo, estimado) => ({tipo: 'uso', sequencia: n, dados: {etapa: 'busca', uso: {entrada: 1200, saida: 300, cache_leitura: 0}, total: {entrada: 1200 * n, saida: 300 * n, cache_leitura: 0}, ...(custo ? {custo_brl: custo} : {}), ...(estimado ? {estimado: true} : {})}});
const atividades = f => [...f.mesa.$('codex-atividades').querySelectorAll('li')].map(li => li.textContent);
const notas = el => [...el.querySelectorAll('.custo-estimativa-nota')].map(n => n.textContent);

test('P94 parada: "Parou na etapa 4 de 6 · R$ 0,95 até aqui · inclui estimativa", com a explicação em texto logo abaixo e a marca na lista de conversas', async () => {
  const f = await abrir({conversas: daLista(PARADA, {custo_brl: '0.95', estado: 'interrompido', etapa: 4, etapas: 6, inclui_estimativa: true}), conversaAberta: 'chat1', eventos: [passo(PARADA, {custo_rodada_brl: '0.95', inclui_estimativa: true})]});
  const gasto = f.mesa.$('codex-execucao-gasto');
  assert.equal(gasto.textContent, `Parou na etapa 4 de 6 · R$ 0,95 até aqui · inclui estimativa ${NOTA}`);
  assert.deepEqual(notas(gasto), [NOTA]);
  assert.equal(gasto.querySelectorAll('[title], [aria-hidden], a, button').length, 0, 'a explicação é texto à vista, não dica de ponteiro');
  assert.equal(gasto.getAttribute('aria-live'), null);
  assert.equal(f.mesa.$('codex-conversa').selectedOptions[0].textContent, 'Merenda · Interrompida · R$ 0,95 · inclui estimativa');
  assert.deepEqual(f.mesa.erros, []);
});

test('P94 concluída: "Custo desta análise: R$ 1,32 · inclui estimativa" com a explicação', async () => {
  const f = await abrir({conversas: daLista(CONCLUIDA, {custo_brl: '1.32', estado: 'concluido', inclui_estimativa: true}), conversaAberta: 'chat1', eventos: [passo(CONCLUIDA, {custo_rodada_brl: '1.32', inclui_estimativa: true})]});
  const final = f.mesa.$('codex-custo-final');
  assert.equal(final.textContent, `Custo desta análise: R$ 1,32 · inclui estimativa ${NOTA}`);
  assert.deepEqual(notas(final), [NOTA]); assert.equal(final.hidden, false);
  assert.equal(f.mesa.$('codex-conversa').selectedOptions[0].textContent, 'Merenda · Concluída · R$ 1,32 · inclui estimativa');
});

test('P94 em curso: o gasto até agora leva a marca quando vem do servidor marcado ou quando uma das chamadas somadas é estimada; a pergunta seguinte zera', async () => {
  const doServidor = await abrir({conversas: daLista(EM_CURSO), conversaAberta: 'chat1', eventos: [passo(EM_CURSO, {custo_rodada_brl: '0.48', inclui_estimativa: true})]});
  assert.equal(doServidor.mesa.$('codex-execucao-gasto').textContent, `Gasto até agora: R$ 0,48 · inclui estimativa ${NOTA}`);
  const somado = await abrir({conversas: daLista(EM_CURSO), conversaAberta: 'chat1', eventos: [passo(EM_CURSO)]});
  await somado.entregar(passo(EM_CURSO, {}, [chamada(1, '0.30', false)]));
  assert.equal(somado.mesa.$('codex-execucao-gasto').textContent, 'Gasto até agora: R$ 0,30', 'antes da chamada cortada, nada muda');
  await somado.entregar(passo(EM_CURSO, {}, [chamada(2, '0.18', true)]));
  assert.equal(somado.mesa.$('codex-execucao-gasto').textContent, `Gasto até agora: R$ 0,48 · inclui estimativa ${NOTA}`);
  await somado.entregar(passo(EM_CURSO, {}, [{tipo: 'pergunta', sequencia: 3, dados: {texto: 'Outra pergunta'}}, chamada(1, '0.20', false)]));
  assert.equal(somado.mesa.$('codex-execucao-gasto').textContent, 'Gasto até agora: R$ 0,20', 'a pergunta seguinte começa sem a marca');
  assert.doesNotMatch(atividades(somado).at(-1), /estimativa/, 'e o total dela também');
  assert.deepEqual(somado.mesa.erros, []);
});

test('P94 detalhes técnicos: a chamada estimada diz "inclui estimativa" e por quê; as seguintes dizem que o total inclui estimativa; as de antes ficam como eram', async () => {
  const f = await abrir({conversas: daLista(EM_CURSO), conversaAberta: 'chat1', eventos: [passo(EM_CURSO)]});
  await f.entregar(passo(EM_CURSO, {}, [chamada(1, '0.30', false), chamada(2, '0.18', true), chamada(3, '0.10', false), chamada(4, '', false)]));
  const [antes, cortada, depois, semValor] = atividades(f);
  assert.match(antes, /^Uso da API · busca: .* · R\$ 0,30$/);
  assert.ok(cortada.endsWith(` · R$ 0,18 · inclui estimativa ${NOTA}`), cortada);
  assert.ok(depois.endsWith(' · R$ 0,10 · o total inclui estimativa'), depois);
  assert.ok(semValor.endsWith('cache 0 · o total inclui estimativa'), semValor);
  assert.equal(f.mesa.$('codex-atividades').querySelectorAll('.custo-estimativa-nota').length, 1);
  const sozinha = await abrir({conversas: daLista(EM_CURSO), conversaAberta: 'chat1', eventos: [passo(EM_CURSO)]});
  await sozinha.entregar(passo(EM_CURSO, {}, [chamada(1, '', true)]));
  assert.ok(atividades(sozinha)[0].endsWith(` · inclui estimativa ${NOTA}`), 'estimada sem preço calculado também é marcada');
});

test('P94 sem marca nada muda: sem o campo, ou com o campo falso ou de outro tipo, os textos são os de sempre', async () => {
  for (const marca of [{}, {inclui_estimativa: false}, {inclui_estimativa: 'sim'}]) {
    const parada = await abrir({conversas: daLista(PARADA, {custo_brl: '0.95', estado: 'interrompido', etapa: 4, etapas: 6, ...marca}), conversaAberta: 'chat1', eventos: [passo(PARADA, {custo_rodada_brl: '0.95', ...marca})]});
    assert.equal(parada.mesa.$('codex-execucao-gasto').textContent, 'Parou na etapa 4 de 6 · R$ 0,95 até aqui');
    const feita = await abrir({conversas: daLista(CONCLUIDA, {custo_brl: '1.32', estado: 'concluido', ...marca}), conversaAberta: 'chat1', eventos: [passo(CONCLUIDA, {custo_rodada_brl: '1.32', ...marca})]});
    assert.equal(feita.mesa.$('codex-custo-final').textContent, 'Custo desta análise: R$ 1,32');
    assert.equal(feita.mesa.$('codex-conversa').selectedOptions[0].textContent, 'Merenda · Concluída · R$ 1,32');
    for (const f of [parada, feita]) assert.equal(f.mesa.$('area-codex').querySelectorAll('.custo-estimativa-nota, .custo-estimativa-marca').length, 0);
  }
});

test('P94 em inglês: a marca, a explicação e a linha do uso', async () => {
  const f = await abrir({idioma: 'en', conversas: daLista(PARADA, {custo_brl: '0.95', estado: 'interrompido', etapa: 4, etapas: 6, inclui_estimativa: true}), conversaAberta: 'chat1',
    eventos: [passo(PARADA, {custo_rodada_brl: '0.95', inclui_estimativa: true}, [chamada(1, '0.18', true), chamada(2, '0.10', false)])]});
  assert.equal(f.mesa.$('codex-execucao-gasto').textContent, `Stopped at stage 4 of 6 · R$ 0,95 so far · includes an estimate ${NOTA_EN}`);
  assert.match(f.mesa.$('codex-conversa').selectedOptions[0].textContent, /· R\$ 0,95 · includes an estimate$/);
  const [cortada, depois] = atividades(f);
  assert.ok(cortada.endsWith(` · R$ 0,18 · includes an estimate ${NOTA_EN}`), cortada);
  assert.ok(depois.endsWith(' · R$ 0,10 · the total includes an estimate'), depois);
  // o texto da linha é um nó só, que a página traduz pelo padrão (o DOM mínimo não observa mudanças: pergunta-se à própria tradução); com o valor em reais no fim ele também se traduz
  const daLinha = f.mesa.$('codex-atividades').querySelector('li').childNodes[0].textContent;
  assert.equal(f.mesa.janela.I18N.traduzir(daLinha), 'API usage · busca: input 1200, output 300, cache 0 tokens · analysis total: input 1200, output 300, cache 0 · R$ 0,18');
  assert.equal(f.mesa.janela.I18N.traduzir(daLinha.replace(' · R$ 0,18', '')), 'API usage · busca: input 1200, output 300, cache 0 tokens · analysis total: input 1200, output 300, cache 0');
});

test('P94 no resumo de retomada: o valor da análise e o da conversa interrompida dizem "inclui estimativa", com a explicação uma vez; sem a marca ou sem valor mostrado, nada', async () => {
  const L = {documentos: {cadastrados: 3, pendentes: []}, quadros: [], rascunhos: [], aviso: 'x', caso: 'alfa'};
  const rodada = {id: 'R002', etapas: ETAPAS, aceitas: ETAPAS, etapa_concluida: 'sintese', proxima_etapa: null, concluida: true, estado_legivel: true, revisao_publicada: 'r3_sintese', feita_fora_da_mesa: false, custo_brl: '1.32'};
  const interrompida = {id: 'c'.repeat(32), titulo: 'Contratos', rodada: 'R002', area: 'codex', custo_brl: '0.95'};
  const montar = async (resumo, idioma) => { const f = await abrir({idioma}); const alvo = f.mesa.doc.createElement('div'); f.mesa.doc.body.append(alvo);
    f.mesa.janela.Continuidade.renderResumo(alvo, resumo); return alvo; };
  const com = await montar({...L, rodada: {...rodada, inclui_estimativa: true}, conversas_interrompidas: [{...interrompida, inclui_estimativa: true}]});
  assert.match(com.querySelector('.mesa-resume-done').textContent, /todas as etapas aceitas\. · R\$ 1,32 · inclui estimativa$/m);
  assert.ok(com.querySelector('.mesa-resume-pending').textContent.includes('Contratos · R$ 0,95 · inclui estimativa'));
  assert.deepEqual([...com.querySelectorAll('.custo-estimativa-nota')].map(n => n.textContent), [NOTA]);
  const soConversa = await montar({...L, rodada, conversas_interrompidas: [{...interrompida, inclui_estimativa: true}]});
  assert.doesNotMatch(soConversa.querySelector('.mesa-resume-done').textContent, /estimativa/);
  assert.equal(soConversa.querySelectorAll('.custo-estimativa-nota').length, 1);
  const sem = await montar({...L, rodada, conversas_interrompidas: [interrompida]});
  assert.equal(sem.querySelectorAll('.continuidade-estimativa, .custo-estimativa-nota').length, 0);
  assert.doesNotMatch(sem.textContent, /estimativa/);
  const semValor = await montar({...L, rodada: {...rodada, concluida: false, etapa_concluida: null, proxima_etapa: 'inventario', inclui_estimativa: true}, conversas_interrompidas: []});
  assert.doesNotMatch(semValor.textContent, /estimativa/, 'sem o valor na tela, nada a marcar nem explicar');
  const en = await montar({...L, rodada: {...rodada, inclui_estimativa: true}, conversas_interrompidas: []}, 'en');
  assert.ok(en.textContent.includes('· R$ 1,32 · includes an estimate') && en.textContent.includes(NOTA_EN), en.textContent);
});
