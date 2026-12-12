'use strict';
// Dossiê de verificação, o outro lado (interface/dossie_outro_lado.js; componentes.md#dossie, R-DOS-5): o bloco «Outro lado» da afirmação, «Ligar um contato», o registro do contato de um
// pedido «Outro lado» e a correção. Respostas reais do servidor (testes/fixtures/dossie/).
const test = require('node:test');
const assert = require('node:assert/strict');
const {ler, montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const FX = Object.fromEntries(['outro_lado_listar', 'outro_lado_listar_vazio', 'outro_lado_listar_af01', 'outro_lado_listar_af01_vazio', 'outro_lado_registrado', 'outro_lado_sem_resposta',
  'outro_lado_corrigido_resposta', 'outro_lado_ligado', 'diligencias_outro_lado', 'erro_outro_lado_resposta_antes_do_contato'].map(n => [n, ler(n)]));
const C1 = FX.outro_lado_registrado, C2 = FX.outro_lado_sem_resposta;
const CAMARA = FX.diligencias_outro_lado.resultados.find(x => x.diligencia.destinatario === 'Câmara Municipal');
const HEX32 = /^[0-9a-f]{32}$/;
const so = (lista, id) => ({...lista, contatos: lista.contatos.filter(c => c.afirmacoes.includes(id))});

function iniciar({listar = FX.outro_lado_listar, porAfirmacao = null, extras = {}, ...resto} = {}) {
  const respostas = {'outro-lado-listar': dados => (dados.afirmacao ? (porAfirmacao ? porAfirmacao(dados.afirmacao) : so(listar, dados.afirmacao)) : listar), 'diligencias-listar': FX.diligencias_outro_lado, ...extras};
  return montar({respostas, ...resto});
}
async function bloco(m, afirmacao = {identificador: 'AF-alpha-01'}) {
  const el = await m.janela.Dossie.blocoOutroLado({caso: 'alfa', afirmacao});
  if (el) m.janela.document.body.append(el);
  return el;
}
const campoPor = (d, rotulo) => [...d.querySelectorAll('.dossie-campo')].find(c => c.querySelector('.dossie-rotulo') && texto(c.querySelector('.dossie-rotulo')) === rotulo);
const digitar = (m, c, valor) => { const x = c.querySelector('input,textarea,select'); x.value = valor; x.dispatchEvent(new m.janela.Event(x.tagName === 'SELECT' ? 'change' : 'input')); };

test('sem contato ligado: «Sem registro de busca do outro lado.» e «Ligar um contato» (o vazio aparece, nunca some)', async () => {
  const m = iniciar({listar: FX.outro_lado_listar_vazio, porAfirmacao: () => FX.outro_lado_listar_af01_vazio}); const b = await bloco(m);
  assert.deepEqual(m.de('outro-lado-listar')[0].dados, {caso: 'alfa', afirmacao: 'AF-alpha-01'});
  assert.equal(texto(b), 'Outro lado Sem registro de busca do outro lado. Ligar um contato');
  assert.equal(b.getAttribute('aria-label'), 'Outro lado');
});

test('o contato que respondeu: quem, canal, quando, prazo, a resposta literal marcada e como entrou na matéria', async () => {
  const b = await bloco(iniciar());
  assert.match(texto(b), /^Outro lado Secretário de Obras · E-mail Procurado em 20\/11\/2026, 10h00 \(horário de Brasília\) Prazo dado: 24\/11\/2026 ✓ Respondeu em 22\/11\/2026 · Resposta literal “O valor do contrato foi de R\$ 12 mil, conforme o aditivo\.” Na matéria: Citada no segundo parágrafo\. Corrigir o registro Ligar um contato$/);
  assert.equal(b.querySelector('.dossie-resposta .dossie-trecho').getAttribute('translate'), 'no', 'a resposta é dado, não texto da interface');
});

test('sem resposta e aguardando: o sinal e a palavra, sem inventar data', async () => {
  const m = iniciar(); const b = await bloco(m, {identificador: 'AF-alpha-03'});
  assert.match(texto(b), /Assessoria da Prefeitura de Vila Serena · Telefone Procurado em 20\/11\/2026, 10h00 .* ○ Sem resposta até 24\/11\/2026/);
  const aguardando = iniciar({porAfirmacao: () => ({...FX.outro_lado_listar, contatos: [{...C2, situacao: 'aguardando', sem_resposta_ate: null}]})});
  assert.match(texto(await bloco(aguardando)), /○ Aguardando resposta/);
});

test('uma resposta corrigida acrescenta: a anterior continua visível, marcada', async () => {
  const antiga = {forma: 'literal', recebida_em: '2026-11-24', texto: 'Ainda estamos apurando.', registrada_por: 'Ana Lima', vigente: false};
  const corrigido = {...FX.outro_lado_corrigido_resposta, respostas: [antiga, ...FX.outro_lado_corrigido_resposta.respostas]};   // a fixture real traz só a vigente: a anterior é sintética
  const b = await bloco(iniciar({porAfirmacao: () => ({...FX.outro_lado_listar, contatos: [corrigido]})}), {identificador: 'AF-alpha-03'});
  assert.match(texto(b), /Respondeu em 25\/11\/2026 · Resumo “A assessoria disse que a obra aguarda licitação\.”/);
  assert.match(texto(b), /Resposta anterior de Ana Lima \(24\/11\/2026\): “Ainda estamos apurando\.”/);
});

test('«Ligar um contato»: oferece o contato que a apuração já tem e o pedido «Outro lado» sem registro; ligar corrige o registro com a lista de afirmações', async () => {
  const eventos = []; const m = iniciar({listar: FX.outro_lado_listar, porAfirmacao: () => FX.outro_lado_listar_af01_vazio, extras: {'outro-lado-registrar': FX.outro_lado_ligado}});
  m.janela.addEventListener('dossie-outro-lado-mudou', e => eventos.push(JSON.parse(JSON.stringify(e.detail))));
  const b = await bloco(m); por(b, 'Ligar um contato').click(); await m.esperar(14);
  const itens = [...b.querySelectorAll('.dossie-vinculo')].map(texto);
  assert.equal(itens.length, 2, 'o que já está nesta afirmação não se oferece de novo'); assert.match(itens[0], /^Assessoria da Prefeitura de Vila Serena Telefone · Procurado em 20\/11\/2026, 10h00 .* Ligar a esta afirmação$/);
  assert.match(itens[1], /^Câmara Municipal Pedido ainda sem o registro do contato Registrar o contato$/);
  assert.match(texto(b), /Escolha um contato que já foi procurado, ou registre o de um pedido do tipo «Outro lado»\./);
  por([...b.querySelectorAll('.dossie-vinculo')][0], 'Ligar a esta afirmação').click(); await m.esperar(14);
  const c = m.de('outro-lado-registrar')[0].dados;
  assert.deepEqual({...c, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, id: C2.id, anterior_sha256: C2.sha256, afirmacoes: ['AF-alpha-03', 'AF-alpha-01']}); assert.match(c.requisicao_id, HEX32);
  assert.deepEqual(eventos, [{caso: 'alfa'}], 'a pílula e a nota podem recarregar');
});

test('registrar o contato de um pedido: confere os campos, a resposta não chega antes do contato, e manda a afirmação de onde veio', async () => {
  const m = iniciar({porAfirmacao: () => FX.outro_lado_listar_af01_vazio, extras: {'outro-lado-registrar': C1}}); const b = await bloco(m);
  por(b, 'Ligar um contato').click(); await m.esperar(14); por([...b.querySelectorAll('.dossie-vinculo')][1], 'Registrar o contato').click(); await m.esperar(6);
  assert.match(texto(b.querySelector('.dossie-contato-titulo')), /^Contato com Câmara Municipal$/);
  assert.equal(campoPor(b, 'Canal').querySelector('select').options.length, 7); assert.equal(campoPor(b, 'Qual canal').hidden, true);
  por(b, 'Salvar o contato').click(); await m.esperar(4); assert.equal(m.de('outro-lado-registrar').length, 0);
  assert.equal(texto(campoPor(b, 'Data do contato').querySelector('.dossie-erro-campo')), '✕ Preencha este campo.');
  digitar(m, campoPor(b, 'Canal'), 'oficio'); digitar(m, campoPor(b, 'Data do contato'), '2026-11-20'); digitar(m, campoPor(b, 'Hora do contato'), '10:00');
  digitar(m, campoPor(b, 'Situação'), 'respondeu'); assert.equal(campoPor(b, 'Resposta').closest('.dossie-form').hidden, false);
  digitar(m, campoPor(b, 'Resposta'), 'Resposta do ofício.'); digitar(m, campoPor(b, 'Data em que chegou'), '2026-11-10');
  por(b, 'Salvar o contato').click(); await m.esperar(4);
  assert.equal(texto(campoPor(b, 'Data em que chegou').querySelector('.dossie-erro-campo')), '✕ A resposta não pode ter chegado antes do contato.'); assert.equal(m.de('outro-lado-registrar').length, 0);
  digitar(m, campoPor(b, 'Data em que chegou'), '2026-11-22'); digitar(m, campoPor(b, 'Como a resposta entrou na matéria (opcional)'), 'Citada.');
  por(b, 'Salvar o contato').click(); await m.esperar(14);
  const c = m.de('outro-lado-registrar')[0].dados;
  assert.deepEqual({...c, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, diligencia_id: CAMARA.id, canal: 'oficio', contatado_em: {data: '2026-11-20', hora: '10:00', fuso: 'America/Sao_Paulo'},
    resposta: {forma: 'literal', texto: 'Resposta do ofício.', recebida_em: '2026-11-22'}, uso_na_materia: 'Citada.', afirmacoes: ['AF-alpha-01']});
});

test('corrigir: leva só o que mudou; uma resposta nova tira o «sem resposta até»; quem já respondeu não volta a «aguardando»', async () => {
  const m = iniciar({extras: {'outro-lado-registrar': FX.outro_lado_corrigido_resposta}}); const b = await bloco(m, {identificador: 'AF-alpha-03'});
  por(b, 'Corrigir o registro').click(); await m.esperar(6);
  assert.equal(campoPor(b, 'Situação').querySelector('select').value, 'sem_resposta'); assert.equal(campoPor(b, 'Sem resposta até').querySelector('input').value, '2026-11-24');
  digitar(m, campoPor(b, 'Situação'), 'respondeu'); digitar(m, campoPor(b, 'A resposta é'), 'resumo');
  digitar(m, campoPor(b, 'Resposta'), 'A assessoria disse que a obra aguarda licitação.'); digitar(m, campoPor(b, 'Data em que chegou'), '2026-11-25');
  por(b, 'Salvar o contato').click(); await m.esperar(14);
  const c = m.de('outro-lado-registrar')[0].dados;
  assert.deepEqual({...c, requisicao_id: undefined}, {caso: 'alfa', requisicao_id: undefined, id: C2.id, anterior_sha256: C2.sha256, resposta: {forma: 'resumo', texto: 'A assessoria disse que a obra aguarda licitação.', recebida_em: '2026-11-25'}, sem_resposta_ate: null});
  const respondido = iniciar({porAfirmacao: () => ({...FX.outro_lado_listar, contatos: [FX.outro_lado_corrigido_resposta]})}); const r = await bloco(respondido, {identificador: 'AF-alpha-03'});
  por(r, 'Corrigir o registro').click(); await respondido.esperar(6);
  const opcoes = [...campoPor(r, 'Situação').querySelectorAll('option')].map(o => [o.value, o.disabled === true]);
  assert.deepEqual(opcoes, [['aguardando', true], ['respondeu', false], ['sem_resposta', true]], 'uma resposta registrada não se apaga');
});

test('o cartão do pedido «Outro lado»: o registro do contato e a ligação, ou «Registrar o contato»', async () => {
  const m = iniciar();
  const com = await m.janela.Dossie.registroOutroLado({caso: 'alfa', diligencia: {id: C1.diligencia_id, destinatario: 'Secretário de Obras'}}); m.janela.document.body.append(com);
  assert.match(texto(com), /^Secretário de Obras · E-mail .* ✓ Respondeu em 22\/11\/2026 .* Corrigir o registro Ligado a: AF-alpha-01, AF-alpha-02$/);
  const sem = await m.janela.Dossie.registroOutroLado({caso: 'alfa', diligencia: {id: CAMARA.id, destinatario: 'Câmara Municipal'}}); m.janela.document.body.append(sem);
  assert.equal(texto(sem), 'Sem registro do contato. Registrar o contato');
  por(sem, 'Registrar o contato').click(); await m.esperar(6); assert.match(texto(sem.querySelector('.dossie-contato-titulo')), /^Contato com Câmara Municipal$/);
});

test('quem só lê vê os contatos sem botões; sem a capacidade, nada; a recusa do servidor aparece e nunca lança', async () => {
  const leitor = iniciar({pode: op => op !== 'outro-lado-registrar'}); const b = await bloco(leitor);
  assert.equal(por(b, 'Ligar um contato'), undefined); assert.equal(por(b, 'Corrigir o registro'), undefined);
  assert.ok((await bloco(iniciar({pode: op => op !== 'outro-lado-listar'}))) === null);
  assert.ok((await bloco(iniciar(), {})) === null, 'sem identificador');
  const falha = iniciar({extras: {'outro-lado-listar': Erro('Não foi possível completar a operação.', 'erro')}}); assert.match(texto(await bloco(falha)), /^Outro lado ✕ /); assert.deepEqual(falha.erros, []);
  const recusa = iniciar({extras: {'outro-lado-registrar': () => { throw Erro(FX.erro_outro_lado_resposta_antes_do_contato.erro, 'outro_lado_resposta_antes_do_contato', {parametros: {data: '20/11/2026'}}); }}});
  const r = await bloco(recusa, {identificador: 'AF-alpha-03'}); por(r, 'Corrigir o registro').click(); await recusa.esperar(6);
  digitar(recusa, campoPor(r, 'Canal'), 'mensagem'); por(r, 'Salvar o contato').click(); await recusa.esperar(10);
  assert.match(texto(r.querySelector('.dossie-estado')), /^✕ A resposta não pode ter chegado antes do contato \(20\/11\/2026\)/);
});

test('em inglês: título, canais, situação e as frases do contato', async () => {
  const m = iniciar({idioma: 'en', porAfirmacao: () => FX.outro_lado_listar_af01_vazio}); const b = await bloco(m);
  assert.equal(texto(b), 'Other side No record of seeking the other side. Link a contact');
  const c = await bloco(iniciar({idioma: 'en'}));
  assert.match(texto(c), /Secretário de Obras · E-?mail Contacted on 20\/11\/2026, 10:00 \(Brasília time\) Deadline given: 24\/11\/2026 ✓ Replied on 22\/11\/2026 · Verbatim reply “O valor/);
  por(c, 'Correct the record').click(); await m.esperar(6);
  const canais = [...campoPor(c, 'Channel').querySelectorAll('option')].map(o => texto(o)); assert.match(canais[0], /^E-?mail$/); assert.deepEqual(canais.slice(1), ['Phone', 'Message', 'In person', 'Official letter', 'Form', 'Other']);
});

// QA da Sonda (1692831f): no modo local o servidor grava o autor declarado e recusa sem ele; a tela pede o nome antes de enviar.
test('modo local: «Seu nome» é obrigatório para salvar o contato; sem ele nada vai ao servidor', async () => {
  const m = iniciar({modo: 'local', porAfirmacao: () => FX.outro_lado_listar_af01_vazio, extras: {'outro-lado-registrar': C1}}); const b = await bloco(m);
  por(b, 'Ligar um contato').click(); await m.esperar(14); por([...b.querySelectorAll('.dossie-vinculo')][1], 'Registrar o contato').click(); await m.esperar(6);
  digitar(m, campoPor(b, 'Canal'), 'oficio'); digitar(m, campoPor(b, 'Data do contato'), '2026-11-20'); digitar(m, campoPor(b, 'Hora do contato'), '10:00');
  por(b, 'Salvar o contato').click(); await m.esperar(6);
  assert.equal(m.de('outro-lado-registrar').length, 0); assert.equal(texto(campoPor(b, 'Seu nome').querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.');
  digitar(m, campoPor(b, 'Seu nome'), 'Ana Lima'); por(b, 'Salvar o contato').click(); await m.esperar(14);
  assert.equal(m.de('outro-lado-registrar')[0].dados.autor, 'Ana Lima');
});

// B1 da Coruja em 5e3c03a0: «Ligar a esta afirmação» grava num clique, sem formulário; no modo local saía sem autor e o servidor recusava, sem saída na tela.
test('modo local: «Ligar a esta afirmação» leva o nome guardado; sem nome guardado, pede «Seu nome» na linha e só então grava', async () => {
  for (const guardado of ['Ana Lima', null]) {
    const m = iniciar({modo: 'local', listar: FX.outro_lado_listar, porAfirmacao: () => FX.outro_lado_listar_af01_vazio, extras: {'outro-lado-registrar': FX.outro_lado_ligado}});
    if (guardado) m.janela.localStorage.setItem('vlado-autor', guardado);
    const b = await bloco(m); por(b, 'Ligar um contato').click(); await m.esperar(14);
    const linha = () => [...b.querySelectorAll('.dossie-vinculo')][0];
    por(linha(), 'Ligar a esta afirmação').click(); await m.esperar(14);
    if (guardado) { assert.equal(m.de('outro-lado-registrar')[0].dados.autor, 'Ana Lima'); continue; }
    assert.equal(m.de('outro-lado-registrar').length, 0, 'sem nome, nenhum pedido');
    const nome = campoPor(linha(), 'Seu nome'); assert.ok(nome, 'o campo aparece na linha do contato');
    assert.equal(texto(nome.querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.');
    digitar(m, nome, 'Rui Prado'); por(linha(), 'Ligar a esta afirmação').click(); await m.esperar(14);
    assert.equal(m.de('outro-lado-registrar')[0].dados.autor, 'Rui Prado');
    assert.deepEqual(m.erros, []);
  }
});
