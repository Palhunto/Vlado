'use strict';
// "Tentar novamente": a failed or interrupted question resumes in the same round from the
// first stage not yet accepted. The button follows the server's retomavel flag and progress.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R002', geracoes: []}]};
const ETAPAS = ['inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese'];
const INTERROMPIDA = {codigo: 'interrompido', mensagem: 'Interrompida antes de terminar. O que já foi concluído foi preservado.',
  causa: 'reinicio', em_utc: '2026-11-12T10:00:00+00:00'};

function conversa(over = {}) {
  return {id: 'chat1', caso: 'alfa', titulo: 'Merenda', estado: 'interrompido', situacao: INTERROMPIDA, retomavel: true,
    pergunta_atual: 'Quanto custou a merenda escolar?', rodada: 'R002', rodadas: ['R002'],
    progresso: {etapas: ETAPAS, aceitas: ['inventario', 'plano'], proxima: 'busca', rodada: 'R002'}, ...over};
}
function deferido() {
  let resolve, reject;
  const promessa = new Promise((ok, erro) => { resolve = ok; reject = erro; });
  return {promessa, resolve, reject};
}

// codex-eventos answers from a queue; an empty queue holds the request (a long poll).
async function abrir({estado = conversa(), papel = 'admin', modo = 'local', idioma = 'pt', retomar, eventos = [], falhar = {}} = {}) {
  const fila = [{conversa: estado, eventos, cursor: eventos.length, acervos: {}}];   // os eventos guardados chegam na leitura que abre a conversa
  const espera = [];
  const mesa = criarMesa({papel, modo, idioma, armazenamento: idioma === 'en' ? {'vlado-idioma': 'en'} : {}, catalogo: [ALFA],
    url: 'http://127.0.0.1:8765/?area=codex&caso=alfa', api: (operacao, dados) => {
      if (falhar[operacao]) throw new Error(falhar[operacao]);
      if (operacao === 'codex-listar') return {conversas: [{id: 'chat1', titulo: 'Merenda', estado: estado.estado, situacao: estado.situacao,
        retomavel: estado.retomavel, pergunta: estado.pergunta_atual, rodada: 'R002', rodadas: ['R002']}]};
      if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-x'};
      if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
      if (operacao === 'codex-eventos') {
        if (fila.length) return fila.shift();
        const pedido = deferido(); espera.push(pedido); return pedido.promessa;
      }
      if (operacao === 'codex-retomar') return retomar ? retomar(dados) : {conversa: 'chat1', estado: 'preparando', rodada: 'R002', retomada_da_etapa: 'busca'};
      return {};
    }});
  await mesa.esperar(12);
  mesa.$('codex-conversa').value = 'chat1';
  mesa.$('codex-conversa').dispatchEvent(new mesa.janela.Event('change'));
  await mesa.esperar(12);
  const entregar = async resposta => { if (espera.length) espera.shift().resolve(resposta); else fila.push(resposta); await mesa.esperar(12); };
  return {mesa, entregar};
}
const botao = mesa => mesa.$('codex-retomar');
const etapas = mesa => [...mesa.$('codex-execucao-etapas').querySelectorAll('li')].map(li => [li.dataset.estado, li.querySelector('.run-step-name').textContent]);

test('conversa interrompida mostra selo, mensagem, causa, etapas e o botão com a próxima etapa', async () => {
  const {mesa} = await abrir();
  assert.deepEqual(mesa.erros, []);
  assert.equal(mesa.$('codex-execucao').hidden, false);
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Interrompida');
  assert.equal(mesa.$('codex-execucao-pergunta').textContent, 'Quanto custou a merenda escolar?');
  assert.equal(mesa.$('codex-execucao-pergunta').getAttribute('translate'), 'no');
  assert.equal(mesa.$('codex-execucao-mensagem').textContent, INTERROMPIDA.mensagem);
  assert.equal(mesa.$('codex-execucao-causa').textContent, 'Causa: o servidor foi reiniciado.');
  assert.deepEqual(etapas(mesa), [['aceita', 'Inventário do acervo'], ['aceita', 'Plano da apuração'], ['proxima', 'Busca e leitura das fontes'],
    ['pendente', 'Geração inicial dos achados'], ['pendente', 'Revisão do suporte'], ['pendente', 'Síntese']]);
  assert.equal(botao(mesa).hidden, false);
  assert.equal(botao(mesa).disabled, false);
  assert.equal(botao(mesa).textContent, 'Tentar novamente a partir de «Busca e leitura das fontes»');
  assert.equal(mesa.$('codex-conversa').selectedOptions[0].textContent, 'Merenda · Interrompida');
});

test('sem etapa pendente o botão conclui a publicação', async () => {
  const {mesa} = await abrir({estado: conversa({progresso: {etapas: ETAPAS, aceitas: ETAPAS, proxima: null, rodada: 'R002'}})});
  assert.equal(botao(mesa).textContent, 'Concluir publicação');
  assert.ok(etapas(mesa).every(([estado]) => estado === 'aceita'));
});

test('sem o botão quando o servidor diz que não é retomável', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'erro', retomavel: false,
    situacao: {codigo: 'erro', mensagem: 'A conversa excedeu a janela de contexto do modelo. Abra uma nova conversa.', causa: 'contexto'}})});
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Falhou');
  assert.equal(botao(mesa).hidden, true);
  assert.equal(mesa.$('codex-execucao-causa').textContent, 'Abra uma nova conversa para continuar.');
});

test('sem o botão enquanto a execução corre, com a lista de etapas visível', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'executando', retomavel: true,
    situacao: {codigo: 'em_andamento', mensagem: 'Em execução.', causa: null}})});
  assert.equal(mesa.$('codex-execucao').hidden, false);
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Em execução');
  assert.equal(botao(mesa).hidden, true);
  assert.equal(etapas(mesa).length, 6);
});

test('conversa concluída não mostra o bloco de execução', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'concluido', retomavel: false,
    situacao: {codigo: 'concluido', mensagem: 'Concluída e publicada.', causa: null}})});
  assert.equal(mesa.$('codex-execucao').hidden, true);
});

test('conversa antiga sem situação deriva o selo do estado', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'erro', situacao: null, retomavel: false, progresso: undefined, pergunta_atual: null})});
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Falhou');
  assert.equal(mesa.$('codex-execucao-etapas').hidden, true);
  assert.equal(botao(mesa).hidden, true);
});

test('clique envia só a conversa, mostra “Retomando…” e segue o acompanhamento com o aviso da retomada', async () => {
  const pedido = deferido();
  const {mesa, entregar} = await abrir({retomar: () => pedido.promessa});
  const consultas = () => mesa.chamadas.filter(c => c.operacao === 'codex-eventos').length;
  const antes = consultas();
  botao(mesa).click();
  await mesa.esperar(4);
  assert.deepEqual(mesa.chamadas.find(c => c.operacao === 'codex-retomar').dados, {conversa: 'chat1'});
  assert.equal(botao(mesa).textContent, 'Retomando…');
  assert.equal(botao(mesa).disabled, true);
  assert.equal(botao(mesa).hidden, false);
  pedido.resolve({conversa: 'chat1', estado: 'preparando', rodada: 'R002', retomada_da_etapa: 'busca'});
  await mesa.esperar(12);
  assert.equal(botao(mesa).hidden, true, 'nada de novo botão com a execução ativa');
  assert.ok(consultas() > antes, 'voltou a acompanhar os eventos');
  await entregar({conversa: conversa({estado: 'executando', retomavel: false, situacao: {codigo: 'em_andamento', mensagem: 'Em execução.', causa: null}}),
    eventos: [{tipo: 'retomada', dados: {etapa: 'busca', rodada: 'R002', numero: 3, total: 6, etapas_aceitas: ['inventario', 'plano'],
      situacao_anterior: 'interrompido', tentativa_retomada: 1}}], cursor: 1, acervos: {}});
  assert.equal(mesa.$('codex-execucao-aviso').textContent, 'Retomada da etapa 3 de 6: Busca e leitura das fontes.');
  assert.equal(mesa.$('codex-execucao-aviso').hidden, false);
  assert.equal(mesa.chamadas.some(c => c.operacao === 'codex-perguntar'), false, 'nenhuma pergunta nova');
});

test('recusa mostra o alerta com a mensagem e mantém o botão', async () => {
  const recusa = 'Esta conversa não tem uma execução interrompida para retomar.';
  const {mesa} = await abrir({retomar: () => { throw new Error(recusa); }});
  botao(mesa).click();
  await mesa.esperar(8);
  assert.equal(mesa.$('codex-erro').hidden, false);
  assert.equal(mesa.$('codex-erro').textContent, recusa);
  assert.equal(botao(mesa).hidden, false);
  assert.equal(botao(mesa).disabled, false);
  assert.equal(botao(mesa).textContent, 'Tentar novamente a partir de «Busca e leitura das fontes»');
});

// Só o reinício da Mesa não gasta a cota do convidado, e só nas DUAS primeiras retomadas de cada rodada (Conversas.retomada_sem_cota, 7eaa9a95 e o teto da Tranca, 830514ea): a execução que o próprio convidado
// cancelou continua contando, e a terceira retomada por reinício também. Quem decide é o SERVIDOR, que devolve retomada_sem_cota na conversa (a mesma resposta que decide a cota); a tela confia nele e não na causa.
const CANCELADA_PELO_CONVIDADO = {codigo: 'cancelado', mensagem: 'Cancelada por você. O que já foi concluído foi preservado.', causa: 'usuario',
  em_utc: '2026-11-12T10:00:00+00:00'};
const FRASE_DA_COTA = 'A nova tentativa conta como uma pergunta da sua cota diária. Se o servidor recusar, a pergunta volta para a cota.';
const FRASE_DA_COTA_EN = 'Trying again counts as one question from your daily quota. If the server refuses it, the question goes back to your quota.';

test('convidado que cancelou a execução envia só a conversa e é lembrado de que a nova tentativa usa a cota', async () => {
  const cancelada = () => conversa({situacao: CANCELADA_PELO_CONVIDADO, retomada_sem_cota: false});
  const {mesa} = await abrir({papel: 'convidado', modo: 'piloto', estado: cancelada()});
  assert.equal(botao(mesa).hidden, false);
  assert.equal(mesa.$('codex-retomar-cota').hidden, false);
  assert.equal(mesa.$('codex-retomar-cota').textContent, FRASE_DA_COTA);
  botao(mesa).click();
  await mesa.esperar(8);
  assert.deepEqual(mesa.chamadas.find(c => c.operacao === 'codex-retomar').dados, {conversa: 'chat1'});
  const admin = await abrir({estado: cancelada()});
  assert.equal(admin.mesa.$('codex-retomar-cota').hidden, true);
});

test('depois do reinício do servidor as duas primeiras retomadas não gastam a cota do convidado (retomada_sem_cota): a frase da cota some e o botão fica', async () => {
  const pedido = deferido();
  const {mesa} = await abrir({papel: 'convidado', modo: 'piloto', estado: conversa({retomada_sem_cota: true}), retomar: () => pedido.promessa});   // a situação padrão deste arquivo é a do reinício
  assert.equal(mesa.$('codex-execucao-causa').textContent, 'Causa: o servidor foi reiniciado.');
  assert.equal(botao(mesa).hidden, false);
  assert.equal(mesa.$('codex-retomar-cota').hidden, true, 'a retomada depois do reinício não conta: a frase de que conta não vale');
  botao(mesa).click();
  await mesa.esperar(4);
  assert.deepEqual(mesa.chamadas.find(c => c.operacao === 'codex-retomar').dados, {conversa: 'chat1'});
  assert.equal(botao(mesa).textContent, 'Retomando…');
  assert.equal(mesa.$('codex-retomar-cota').hidden, true, 'nem com a nova tentativa em curso');
  pedido.resolve({conversa: 'chat1', estado: 'preparando', rodada: 'R002', retomada_da_etapa: 'busca'});
  await mesa.esperar(12);
});

test('a terceira retomada depois do reinício conta na cota: com retomada_sem_cota falso a frase da cota aparece, com o botão', async () => {
  // a causa continua sendo o reinício, mas o servidor já deu as duas retomadas de graça desta rodada
  const {mesa} = await abrir({papel: 'convidado', modo: 'piloto', estado: conversa({retomada_sem_cota: false})});
  assert.equal(mesa.$('codex-execucao-causa').textContent, 'Causa: o servidor foi reiniciado.');
  assert.equal(botao(mesa).hidden, false);
  assert.equal(mesa.$('codex-retomar-cota').hidden, false, 'a retomada conta: a frase de que conta vale');
  assert.equal(mesa.$('codex-retomar-cota').textContent, FRASE_DA_COTA);
  // uma conversa sem o campo (de antes do teto): a tela não presume a isenção, só o servidor diz que a retomada é de graça
  const antiga = await abrir({papel: 'convidado', modo: 'piloto'});
  assert.equal(antiga.mesa.$('codex-retomar-cota').hidden, false);
  // quem administra não tem cota diária: nunca vê a frase
  const admin = await abrir({estado: conversa({retomada_sem_cota: false})});
  assert.equal(admin.mesa.$('codex-retomar-cota').hidden, true);
  assert.deepEqual(mesa.erros, []);
});

test('a frase da cota volta quando a nova tentativa cai de novo no reinício e o servidor passa a dizer que a próxima retomada conta', async () => {
  const {mesa, entregar} = await abrir({papel: 'convidado', modo: 'piloto', estado: conversa({retomada_sem_cota: true}),
    retomar: () => ({conversa: 'chat1', estado: 'preparando', rodada: 'R002', retomada_da_etapa: 'busca'})});
  assert.equal(mesa.$('codex-retomar-cota').hidden, true, 'a segunda retomada ainda é de graça');
  botao(mesa).click();
  await mesa.esperar(12);
  // a nova tentativa corre (o servidor não a contou); com a execução em curso não há botão nem frase
  await entregar({conversa: conversa({estado: 'executando', retomavel: false, situacao: EM_CURSO, retomada_sem_cota: false}), eventos: [], cursor: 0, acervos: {}});
  assert.equal(botao(mesa).hidden, true);
  assert.equal(mesa.$('codex-retomar-cota').hidden, true);
  // a Mesa reiniciou de novo: a conversa volta interrompida pelo reinício, e agora o servidor diz que a próxima retomada conta
  await entregar({conversa: conversa({retomada_sem_cota: false}), eventos: [], cursor: 0, acervos: {}});
  assert.equal(mesa.$('codex-execucao-causa').textContent, 'Causa: o servidor foi reiniciado.');
  assert.equal(botao(mesa).hidden, false);
  assert.equal(mesa.$('codex-retomar-cota').hidden, false);
  assert.equal(mesa.$('codex-retomar-cota').textContent, FRASE_DA_COTA);
  assert.deepEqual(mesa.erros, []);
});

test('em inglês a frase da cota some nas duas primeiras retomadas depois do reinício e segue traduzida quando a nova tentativa conta', async () => {
  const reinicio = await abrir({papel: 'convidado', modo: 'piloto', idioma: 'en', estado: conversa({retomada_sem_cota: true})});
  reinicio.mesa.janela.I18N.aplicar(reinicio.mesa.doc.body);
  assert.equal(reinicio.mesa.$('codex-execucao-causa').textContent, 'Cause: the server was restarted.');
  assert.equal(botao(reinicio.mesa).hidden, false);
  assert.equal(reinicio.mesa.$('codex-retomar-cota').hidden, true);
  const terceira = await abrir({papel: 'convidado', modo: 'piloto', idioma: 'en', estado: conversa({retomada_sem_cota: false})});
  terceira.mesa.janela.I18N.aplicar(terceira.mesa.doc.body);
  assert.equal(terceira.mesa.$('codex-retomar-cota').hidden, false);
  assert.equal(terceira.mesa.$('codex-retomar-cota').textContent, FRASE_DA_COTA_EN);
  const cancelada = await abrir({papel: 'convidado', modo: 'piloto', idioma: 'en', estado: conversa({situacao: CANCELADA_PELO_CONVIDADO, retomada_sem_cota: false})});
  cancelada.mesa.janela.I18N.aplicar(cancelada.mesa.doc.body);
  assert.equal(cancelada.mesa.$('codex-retomar-cota').hidden, false);
  assert.equal(cancelada.mesa.$('codex-retomar-cota').textContent, FRASE_DA_COTA_EN);
});

test('limite diário avisa que a nova tentativa pode ser recusada', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'erro', situacao: {codigo: 'sem_cota',
    mensagem: 'Limite diário de tokens da instalação atingido (1000). Novas perguntas voltam amanhã (UTC).', causa: 'limite_dia'}})});
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Limite de uso atingido');
  assert.equal(mesa.$('codex-conexao-estado').textContent,
    'Parada no limite diário — antes de retomar pelo botão abaixo, é preciso ajustar o limite ou esperar o dia seguinte (UTC).');
  assert.equal(mesa.$('codex-execucao-causa').hidden, true, 'a linha de situação já diz: a dica não repete');
  assert.equal(botao(mesa).hidden, false);
});

test('em inglês o bloco de execução e o botão saem traduzidos', async () => {
  const {mesa} = await abrir({idioma: 'en'});
  mesa.janela.I18N.aplicar(mesa.doc.body);
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Interrupted');
  assert.equal(mesa.$('codex-execucao-mensagem').textContent, 'Interrupted before finishing. Work already completed was kept.');
  assert.equal(mesa.$('codex-execucao-causa').textContent, 'Cause: the server was restarted.');
  assert.equal(botao(mesa).textContent, 'Try again from “Searching and reading the sources”');
  assert.deepEqual(etapas(mesa).map(([, nome]) => nome), ['Archive inventory', 'Investigation plan', 'Searching and reading the sources',
    'Initial findings', 'Support review', 'Synthesis']);
  mesa.janela.I18N.definir('pt');
  assert.equal(botao(mesa).textContent, 'Tentar novamente a partir de «Busca e leitura das fontes»');
  assert.equal(mesa.$('codex-execucao-selo').textContent, 'Interrompida');
});

// Limite de gasto ou crédito da conta do provedor (causa cobranca_api): o que destrava acontece fora da Mesa. A tela não pode dizer «retomar com o botão abaixo»
// e, logo abaixo, «tentar de novo não resolve»: a situação diz quando o botão serve, e a mensagem do servidor e o alerta do topo não repetem a recusa (QA final, D).
const SERVIDOR_PAINEL = 'O limite de gasto definido no painel do provedor da IA foi atingido. Tentar de novo não resolve até quem administra a conta do provedor aumentar o limite no painel ou o mês virar; avise quem administra a Mesa. O que já foi concluído foi preservado.';
const PARADA = {codigo: 'sem_cota', causa: 'cobranca_api', mensagem: SERVIDOR_PAINEL};
for (const [idioma, R] of Object.entries({
  pt: {situacao: 'Parada pelo limite de gasto ou pelo crédito da conta do provedor da IA. Depois que quem administra essa conta aumentar o limite no painel ou regularizar a cobrança (ou o mês virar), use o botão abaixo para retomar; antes disso, a nova tentativa é recusada de novo, sem gasto.', dica: 'Avise quem administra a Mesa; o que já foi concluído foi preservado.', nunca: /Tentar de novo não resolve|Interrompida — retomar/},
  en: {situacao: 'Stopped by the spending limit or the credit of the AI provider account. Once whoever administers that account raises the limit in its panel or settles the billing (or the month turns), use the button below to resume; before that, a new attempt is refused again, at no cost.', dica: 'Tell whoever administers Vlado; the work already completed was kept.', nunca: /Trying again|will not help|Interrupted — resume/}}))
  test(`cobranca_api (${idioma}): a situação diz quando o botão serve, a dica é uma frase só e a recusa do servidor não se repete`, async () => {
    const {mesa} = await abrir({idioma, estado: conversa({estado: 'erro', situacao: PARADA}),
      eventos: [{tipo: 'erro', dados: {mensagem: SERVIDOR_PAINEL, codigo: 'limite_painel'}}]});
    assert.match(mesa.$('codex-atividades').textContent, /^Erro: /, 'o evento chegou à tela e fica no andamento');
    mesa.janela.I18N.aplicar(mesa.doc.body);
    assert.equal(mesa.$('codex-conexao-estado').textContent, R.situacao);
    assert.equal(mesa.$('codex-conexao-estado').dataset.conexao, 'cobranca');
    assert.equal(mesa.$('codex-execucao-causa').textContent, R.dica);
    assert.equal(mesa.$('codex-execucao-causa').hidden, false);
    assert.equal(mesa.$('codex-execucao-mensagem').hidden, true);
    assert.equal(mesa.$('codex-erro').hidden, true, 'o alerta do topo não repete a recusa');
    assert.equal(botao(mesa).hidden, false, 'o botão continua: a Mesa só descobre que destravou tentando');
    const visivel = ['codex-conexao-estado', 'codex-execucao-causa'].map(id => mesa.$(id).textContent).join(' ');
    assert.doesNotMatch(visivel, R.nunca);
    assert.deepEqual(mesa.erros, []);
  });

test('cobranca_api que o servidor não deixa retomar: sem botão, fica a mensagem do servidor como veio', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'erro', retomavel: false, situacao: PARADA})});
  assert.equal(botao(mesa).hidden, true);
  assert.equal(mesa.$('codex-conexao-estado').textContent, '');
  assert.equal(mesa.$('codex-execucao-mensagem').hidden, false);
  assert.equal(mesa.$('codex-execucao-mensagem').textContent, SERVIDOR_PAINEL);
});

test('outra falha continua no alerta do topo', async () => {
  const {mesa} = await abrir({eventos: [{tipo: 'erro', dados: {mensagem: 'Falha sintética de rede.', codigo: 'conexao'}}]});
  assert.equal(mesa.$('codex-erro').textContent, 'Falha sintética de rede.');
});

// R1 da Coruja sobre a 2574cb28: o alerta do topo só se cala quando a situação mostrada é a de cobrança. A gravada pode ser outra (a primeira causa da execução,
// ou o cancelamento da pessoa), e aí a recusa só aparecia em Detalhes técnicos, fechado.
const RECUSA = {tipo: 'erro', dados: {mensagem: SERVIDOR_PAINEL, codigo: 'limite_painel'}};
const OUTRAS = {
  'a primeira causa foi outra': {codigo: 'erro', causa: 'tempo_etapa', mensagem: 'Tempo máximo de 10 minutos para a etapa excedido.'},
  'a pessoa cancelou': {codigo: 'cancelado', causa: null, mensagem: 'Cancelada por você.'},
};
const EM_CURSO = {codigo: 'em_andamento', mensagem: 'Em execução.', causa: null};
for (const [nome, situacao] of Object.entries(OUTRAS))
  test(`recusa de cobrança com outra situação gravada (${nome}): a frase fica no alerta do topo`, async () => {
    const {mesa} = await abrir({estado: conversa({estado: 'erro', situacao}), eventos: [RECUSA]});
    assert.equal(mesa.$('codex-erro').hidden, false);
    assert.equal(mesa.$('codex-erro').textContent, SERVIDOR_PAINEL);
    assert.equal(mesa.$('codex-conexao-estado').dataset.conexao, 'retomavel');
    assert.deepEqual(mesa.erros, []);
  });

test('o evento da recusa chega com a análise ainda em curso: a decisão espera a situação parada', async () => {
  for (const [final, alerta] of [[{estado: 'erro', situacao: PARADA}, ''], [{estado: 'erro', situacao: OUTRAS['a primeira causa foi outra']}, SERVIDOR_PAINEL]]) {
    const {mesa, entregar} = await abrir({estado: conversa({estado: 'executando', retomavel: false, situacao: EM_CURSO}), eventos: [RECUSA]});
    assert.equal(mesa.$('codex-erro').hidden, true, 'ainda em curso');
    await entregar({conversa: conversa(final), eventos: [], cursor: 1, acervos: {}});
    assert.equal(mesa.$('codex-erro').textContent, alerta);
    assert.equal(mesa.$('codex-erro').hidden, !alerta);
  }
});

test('cobrança sem retomada: a mensagem já está no bloco, e o alerta não a repete', async () => {
  const {mesa} = await abrir({estado: conversa({estado: 'erro', retomavel: false, situacao: PARADA}), eventos: [RECUSA]});
  assert.equal(mesa.$('codex-execucao-mensagem').textContent, SERVIDOR_PAINEL);
  assert.equal(mesa.$('codex-erro').hidden, true);
});

// R2 da Coruja sobre a cfd7217a: parada por cobrança, outra pergunta na mesma conversa, e a página reaberta relê tudo. A recusa antiga não pode tomar o lugar da
// falha nova no alerta, nem aparecer quando a pergunta nova terminou concluída.
test('pergunta nova na mesma conversa: a recusa de cobrança da anterior não volta ao alerta', async () => {
  const antes = [{tipo: 'pergunta', dados: {texto: 'Pergunta sintética antiga?'}}, RECUSA, {tipo: 'pergunta', dados: {texto: 'Pergunta sintética nova?'}}];
  const falha = {tipo: 'erro', dados: {mensagem: 'Falha sintética de rede.', codigo: 'conexao'}};
  const CONCLUIDA = {codigo: 'concluido', mensagem: 'Concluída.', causa: null};
  for (const [estado, eventos, alerta] of [
    [{estado: 'erro', situacao: {codigo: 'erro', causa: 'conexao', mensagem: 'Falha sintética de rede.'}}, [...antes, falha], 'Falha sintética de rede.'],
    [{estado: 'concluido', situacao: CONCLUIDA, retomavel: false}, antes, '']]) {
    const {mesa} = await abrir({estado: conversa(estado), eventos});
    assert.equal(mesa.$('codex-erro').textContent, alerta);
    assert.equal(mesa.$('codex-erro').hidden, !alerta);
    assert.deepEqual(mesa.erros, []);
  }
});

// Rodada que terminou «incompleto» (uma etapa recusada depois das tentativas): nada caiu, e a linha de situação não diz «Interrompida».
const INCOMPLETA = {codigo: 'incompleto', causa: null, mensagem: 'Terminou sem todas as etapas validadas. O que já foi concluído foi preservado.'};
for (const [idioma, frase] of [['pt', 'Incompleta — uma etapa não foi aceita; dá para tentar de novo pelo botão abaixo.'], ['en', 'Incomplete — one step was not accepted; you can try again with the button below.']])
  test(`análise incompleta e retomável: a linha de situação diz que ficou incompleta (${idioma})`, async () => {
    const {mesa} = await abrir({idioma, estado: conversa({estado: 'incompleto', situacao: INCOMPLETA})});
    mesa.janela.I18N.aplicar(mesa.doc.body);
    assert.equal(mesa.$('codex-conexao-estado').textContent, frase);
    assert.equal(mesa.$('codex-conexao-estado').dataset.conexao, 'retomavel');
    assert.equal(botao(mesa).hidden, false);
    assert.deepEqual(mesa.erros, []);
  });

test('a linha troca de frase quando a situação passa de interrompida a incompleta, e some sem retomada', async () => {
  const {mesa, entregar} = await abrir({estado: conversa({estado: 'executando', retomavel: false, situacao: {codigo: 'em_andamento', mensagem: 'Em execução.', causa: null}})});
  await entregar({conversa: conversa({estado: 'incompleto', situacao: INCOMPLETA}), eventos: [], cursor: 0, acervos: {}});
  assert.match(mesa.$('codex-conexao-estado').textContent, /^Incompleta —/);
  const interrompida = await abrir();
  assert.equal(interrompida.mesa.$('codex-conexao-estado').textContent, 'Interrompida — retomar com o botão abaixo.');
  const semBotao = await abrir({estado: conversa({estado: 'incompleto', situacao: INCOMPLETA, retomavel: false})});
  assert.equal(semBotao.mesa.$('codex-conexao-estado').textContent, '');
});

// As outras situações retomáveis: «Interrompida» é só da interrompida, e a do limite não diz que basta apertar o botão.
for (const [codigo, estado, causa, pt, en] of [
  ['erro', 'erro', 'conexao',
    'Falhou — dá para tentar de novo pelo botão abaixo.',
    'Failed — you can try again with the button below.'],
  ['cancelado', 'cancelado', 'usuario',
    'Cancelada — dá para retomar pelo botão abaixo.',
    'Cancelled — you can resume with the button below.'],
  ['sem_cota', 'erro', 'limite_cota_conta',
    'Parada no limite de uso — antes de retomar pelo botão abaixo, é preciso ajustar o limite ou esperar o novo período.',
    'Stopped at the usage limit — before resuming with the button below, the limit has to be adjusted or a new period has to start.'],
  ['sem_cota', 'erro', null,
    'Parada no limite de uso — antes de retomar pelo botão abaixo, é preciso ajustar o limite ou esperar o novo período.',
    'Stopped at the usage limit — before resuming with the button below, the limit has to be adjusted or a new period has to start.'],
  ['sem_cota', 'erro', 'limite_consulta',
    'Parada no limite por pergunta — antes de retomar pelo botão abaixo, é preciso ajustar o limite.',
    'Stopped at the per-question limit — before resuming with the button below, the limit has to be adjusted.'],
  ['sem_cota', 'erro', 'limite_dia',
    'Parada no limite diário — antes de retomar pelo botão abaixo, é preciso ajustar o limite ou esperar o dia seguinte (UTC).',
    'Stopped at the daily limit — before resuming with the button below, the limit has to be adjusted or the next day (UTC) has to arrive.'],
  ['sem_cota', 'erro', 'limite_api',
    'Parada no limite do provedor da IA — espere um pouco antes de retomar pelo botão abaixo.',
    'Stopped at the limit of the AI provider — wait a little before resuming with the button below.'],
])
  for (const [idioma, frase] of [['pt', pt], ['en', en]])
    test(`situação retomável ${codigo}/${causa}: a linha diz o próprio motivo (${idioma})`, async () => {
      const {mesa} = await abrir({idioma, estado: conversa({estado, situacao: {codigo, causa, mensagem: 'Mensagem sintética do servidor.'}})});
      mesa.janela.I18N.aplicar(mesa.doc.body);
      assert.equal(mesa.$('codex-conexao-estado').textContent, frase);
      assert.equal(mesa.$('codex-conexao-estado').dataset.conexao, 'retomavel');
      assert.equal(botao(mesa).hidden, false);
      assert.deepEqual(mesa.erros, []);
    });

// M1 da Sonda: a conversa que caiu, foi retomada pelo «Tentar novamente a partir de…» e terminou concluída mostrava, ao reabrir (trocar de conversa e voltar, ou
// recarregar), «Falha na API: …» sob «Execução concluída». Ao vivo o clique em retomar já limpava o alerta; na releitura dos eventos guardados, nem a retomada nem a
// pergunta nova o limpavam, e o erro da tentativa antiga ficava. O erro que é o estado final continua no alerta.
const CONCLUIDA = {estado: 'concluido', retomavel: false, situacao: {codigo: 'concluido', mensagem: 'Concluída e publicada.', causa: null}};
const CAIDA = {estado: 'erro', situacao: {codigo: 'erro', causa: 'conexao', mensagem: 'Falha sintética.'}};
const QUEDA = {tipo: 'erro', dados: {mensagem: 'Falha na API: queda sintética no meio da etapa.', codigo: 'conexao'}};
const OUTRA_QUEDA = {tipo: 'erro', dados: {mensagem: 'Falha na API: segunda queda sintética.', codigo: 'conexao'}};
const PERGUNTA = texto => ({tipo: 'pergunta', dados: {texto}});
const RETOMADA = {tipo: 'retomada', dados: {etapa: 'busca', rodada: 'R002', numero: 3, total: 6, etapas_aceitas: ['inventario', 'plano'],
  situacao_anterior: 'erro', tentativa_retomada: 1}};
const alerta = mesa => [mesa.$('codex-erro').hidden, mesa.$('codex-erro').textContent];

test('conversa relida depois de erro e retomada: concluída não mostra o erro da tentativa antiga', async () => {
  const {mesa} = await abrir({estado: conversa(CONCLUIDA), eventos: [PERGUNTA('Pergunta sintética?'), QUEDA, RETOMADA]});
  assert.equal(mesa.$('codex-status').textContent, 'Execução concluída');
  assert.deepEqual(alerta(mesa), [true, '']);
  assert.match(mesa.$('codex-atividades').textContent, /Erro: Falha na API: queda sintética/, 'a queda continua no histórico do andamento');
  assert.deepEqual(mesa.erros, []);
});

test('pergunta nova na mesma conversa: o erro da anterior não volta ao alerta, e o da nova fica', async () => {
  const antes = [PERGUNTA('Pergunta sintética antiga?'), QUEDA, PERGUNTA('Pergunta sintética nova?')];
  for (const [estado, eventos, esperado] of [
    [CONCLUIDA, antes, [true, '']],
    [CAIDA, [...antes, OUTRA_QUEDA], [false, OUTRA_QUEDA.dados.mensagem]]]) {
    const {mesa} = await abrir({estado: conversa(estado), eventos});
    assert.deepEqual(alerta(mesa), esperado);
    assert.deepEqual(mesa.erros, []);
  }
});

test('o erro que é o estado final continua no alerta: o último da releitura, e só ele', async () => {
  for (const [eventos, mensagem] of [
    [[PERGUNTA('Pergunta sintética?'), QUEDA], QUEDA.dados.mensagem],
    [[PERGUNTA('Pergunta sintética?'), QUEDA, RETOMADA, OUTRA_QUEDA], OUTRA_QUEDA.dados.mensagem]]) {
    const {mesa} = await abrir({estado: conversa(CAIDA), eventos});
    assert.deepEqual(alerta(mesa), [false, mensagem]);
  }
});

test('conversa concluída com um erro antigo e sem evento de retomada (gravada antes dele): o alerta fica limpo', async () => {
  const {mesa} = await abrir({estado: conversa(CONCLUIDA), eventos: [PERGUNTA('Pergunta sintética?'), QUEDA]});
  assert.deepEqual(alerta(mesa), [true, '']);
});

test('a conclusão só tira o erro da tentativa antiga: o alerta de outra ação continua', async () => {
  const {mesa, entregar} = await abrir({estado: conversa({estado: 'executando', retomavel: false, situacao: EM_CURSO}),
    falhar: {'codex-cancelar': 'Falha sintética ao cancelar.'}});
  mesa.$('codex-cancelar').click();
  await mesa.esperar(8);
  assert.deepEqual(alerta(mesa), [false, 'Falha sintética ao cancelar.']);
  await entregar({conversa: conversa(CONCLUIDA), eventos: [], cursor: 0, acervos: {}});
  assert.equal(mesa.$('codex-status').textContent, 'Execução concluída');
  assert.deepEqual(alerta(mesa), [false, 'Falha sintética ao cancelar.']);
});

test('ao vivo: o clique em retomar limpa o alerta e a conversa que conclui não o traz de volta', async () => {
  const {mesa, entregar} = await abrir({estado: conversa(CAIDA), eventos: [PERGUNTA('Pergunta sintética?'), QUEDA]});
  assert.deepEqual(alerta(mesa), [false, QUEDA.dados.mensagem]);
  botao(mesa).click();
  await mesa.esperar(12);
  assert.deepEqual(alerta(mesa), [true, '']);
  await entregar({conversa: conversa(CONCLUIDA), eventos: [RETOMADA], cursor: 3, acervos: {}});
  assert.equal(mesa.$('codex-status').textContent, 'Execução concluída');
  assert.deepEqual(alerta(mesa), [true, '']);
});

// R1 da Coruja sobre o d6d2be0f: em inglês o i18n.js troca o texto do alerta pela tradução (o observador do navegador; aqui, I18N.aplicar), e o erro que chegou numa leitura
// tem de sair com a retomada que chega na seguinte (a divisa das páginas de 100 eventos ao reabrir uma conversa retomada; uma retomada pedida em outra aba). Comparar o alerta
// só com o texto cru do servidor deixava o erro da tentativa antiga sob a execução que seguia. As duas mensagens têm tradução: a do servidor (a poda, do Prumo, por chave
// exata) e a do convidado, «frase (ref. …)» (a falha interna, pela regra da referência do motor).
const PODA_CRUA = 'A conta das leituras da etapa não recebeu a poda do contexto; a etapa parou para não aceitar uma fonte que o modelo já não vê.';
const FALHA_INTERNA_DO_CONVIDADO = 'A execução falhou por um erro interno. O que já foi concluído foi preservado. (ref. 1a2b3c4d)';
for (const [rotulo, mensagem] of [['mensagem do servidor', PODA_CRUA], ['mensagem do convidado com a referência', FALHA_INTERNA_DO_CONVIDADO]])
  test(`em inglês, o erro de uma leitura sai com a retomada da seguinte, com o alerta já traduzido (${rotulo})`, async () => {
    const executando = () => conversa({estado: 'executando', retomavel: false, situacao: EM_CURSO});
    const {mesa, entregar} = await abrir({idioma: 'en', estado: executando(),
      eventos: [PERGUNTA('Pergunta sintética?'), {tipo: 'erro', dados: {mensagem, codigo: 'poda'}}]});
    mesa.janela.I18N.aplicar(mesa.doc.body);   // o observador do navegador faz isto entre uma leitura e a outra
    const ingles = mesa.janela.I18N.traduzir(mensagem);
    assert.ok(ingles && ingles !== mensagem, 'a mensagem tem tradução');
    assert.deepEqual(alerta(mesa), [false, ingles], 'a tela inglesa mostra a tradução, e não o texto cru do servidor');
    await entregar({conversa: executando(), eventos: [RETOMADA], cursor: 3, acervos: {}});
    assert.deepEqual(alerta(mesa), [true, ''], 'a retomada tira o erro da tentativa antiga, mesmo traduzido');
    assert.match(mesa.$('codex-atividades').textContent, /Erro: /, 'o erro continua no histórico do andamento');
    assert.deepEqual(mesa.erros, []);
  });

// A comparação tira só o erro que veio de um evento: se outra ação falhou depois dele (cancelar, abrir o original), o alerta é dela e a retomada o deixa, em português ou em inglês.
// (Sem este caso, uma comparação larga demais, que limpasse qualquer alerta, passava em toda a suíte: os testes do alerta de outra ação nunca tinham um erro de evento guardado.)
for (const idioma of ['pt', 'en'])
  test(`a retomada só tira o erro do evento: o alerta de outra ação, que veio depois dele, continua (${idioma})`, async () => {
    const executando = () => conversa({estado: 'executando', retomavel: false, situacao: EM_CURSO});
    const {mesa, entregar} = await abrir({idioma, estado: executando(), falhar: {'codex-cancelar': 'Falha sintética ao cancelar.'},
      eventos: [PERGUNTA('Pergunta sintética?'), {tipo: 'erro', dados: {mensagem: PODA_CRUA, codigo: 'poda'}}]});
    mesa.$('codex-cancelar').click();
    await mesa.esperar(8);
    mesa.janela.I18N.aplicar(mesa.doc.body);
    const deOutraAcao = alerta(mesa);   // em inglês a falha da rota sai como «The server refused the operation. (…)»
    assert.equal(deOutraAcao[0], false);
    assert.match(deOutraAcao[1], /Falha sintética ao cancelar\./, 'o alerta passou a ser o da outra ação');
    await entregar({conversa: executando(), eventos: [RETOMADA], cursor: 3, acervos: {}});
    assert.deepEqual(alerta(mesa), deOutraAcao, 'a retomada não tira o alerta de outra ação');
    assert.deepEqual(mesa.erros, []);
  });
