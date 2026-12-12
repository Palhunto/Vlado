'use strict';
// Dossiê de verificação, a versão de entrega e a pílula das incompletas (interface/dossie_entrega.js e dossie.js; componentes.md#dossie, R-DOS-7 e R-DOS-11): «Para quem vai», o bloqueio com
// «Justificar», o hash de fonte protegida por afirmação, as tarjas e o download. Respostas reais do servidor (testes/fixtures/dossie/).
const test = require('node:test');
const assert = require('node:assert/strict');
const {ler, montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const FX = Object.fromEntries(['resumo_antes_da_publicacao', 'resumo_entrega_bloqueada', 'resumo_liberado', 'resumo_fonte_protegida', 'geracoes_vazia', 'tarjas', 'tarja_marcar', 'tarja_reverter', 'tarjas_depois',
  'gerar_entrega', 'gerar_entrega_hash_marcado', 'entregas', 'erro_entrega_sem_destinatario', 'erro_entrega_sem_publicacao', 'tarjas_termo_ausente'].map(n => [n, ler(n)]));
const TEXTO = FX.resumo_liberado.textos[0].texto_id;
const HEX32 = /^[0-9a-f]{32}$/;

function iniciar({resumo = FX.resumo_liberado, extras = {}, entregas = {caso: 'alfa', geracoes: [], total: 0, divergentes: []}, ...resto} = {}) {
  return montar({respostas: {'dossie-resumo': resumo, 'dossie-geracoes': FX.geracoes_vazia, 'dossie-entregas': entregas, 'dossie-tarjas': FX.tarjas, ...extras}, ...resto});
}
async function paraEntrega(m) {
  m.janela.Dossie.abrir({caso: 'alfa', textoId: TEXTO}); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  const radio = [...d.querySelectorAll('input[name="dossie-versao"]')].find(r => r.value === 'entrega');
  radio.checked = true; radio.dispatchEvent(new m.janela.Event('change')); await m.esperar(14);
  return d;
}
const campoPor = (d, rotulo) => [...d.querySelectorAll('.dossie-campo')].find(c => c.querySelector('.dossie-rotulo') && texto(c.querySelector('.dossie-rotulo')) === rotulo);
const digitar = (m, campo, valor) => { const c = campo.querySelector('input,textarea'); c.value = valor; c.dispatchEvent(new m.janela.Event('input')); };

test('o diálogo oferece as duas versões; a de entrega só para quem a alcança (dono e editor)', async () => {
  const m = iniciar(); m.janela.Dossie.abrir({caso: 'alfa', textoId: TEXTO}); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  assert.deepEqual([...d.querySelectorAll('.dossie-opcao-texto')].map(x => texto(x.querySelector('strong'))), ['Interno', 'Para entrega']);
  assert.equal(d.querySelector('input[name="dossie-versao"]').checked, true);
  const leitor = iniciar({pode: op => op !== 'dossie-entregas'}); leitor.janela.Dossie.abrir({caso: 'alfa', textoId: TEXTO}); await leitor.esperar(14);
  assert.deepEqual([...leitor.janela.document.querySelector('.dossie-dialogo').querySelectorAll('.dossie-opcao-texto strong')].map(texto), ['Interno']);
  assert.deepEqual(leitor.de('dossie-entregas'), [], 'o repórter e o leitor não pedem nem a lista da entrega');
});

test('com afirmação sem suporte e sem justificativa a entrega fica bloqueada, com a lista e «Justificar», que leva à afirmação', async () => {
  const m = iniciar({resumo: FX.resumo_entrega_bloqueada}); const d = await paraEntrega(m);
  assert.match(texto(d.querySelector('.dossie-avisos')), /^! 1 afirmação sem suporte e sem justificativa impede a entrega\. AF-alpha-03 «A obra parou em março\.» Justificar$/);
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), 'true');
  por(d, 'Gerar').click(); await m.esperar(4); assert.equal(m.de('dossie-gerar-entrega').length, 0);
  const eventos = []; m.janela.addEventListener('dossie-ir-afirmacao', e => eventos.push(JSON.parse(JSON.stringify(e.detail))));
  por(d, 'Justificar').click(); await m.esperar(8);
  assert.deepEqual(eventos, [{caso: 'alfa', textoId: TEXTO, identificador: 'AF-alpha-03', justificar: true}]);
  assert.equal(m.janela.document.querySelector('.dossie-dialogo'), null, 'o diálogo fecha para a pessoa justificar na afirmação');
});

test('sem a publicação registrada: «Registre a publicação para gerar a versão de entrega.» e nada a gerar', async () => {
  const m = iniciar({resumo: FX.resumo_antes_da_publicacao}); const d = await paraEntrega(m);
  assert.match(texto(d.querySelector('.dossie-avisos')), /^! Registre a publicação para gerar a versão de entrega\.$/);
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), 'true');
});

test('«Para quem vai» é obrigatório; liberada, gera a entrega com o destinatário, sem hash nem originais, e baixa pela rota da entrega', async () => {
  const m = iniciar({extras: {'dossie-gerar-entrega': FX.gerar_entrega, 'dossie-baixar-entrega': {size: 3}}}); const d = await paraEntrega(m);
  assert.equal(texto(d.querySelector('.dossie-tarjas-resumo')), 'Tarjas automáticas: 4 telefones.');
  por(d, 'Gerar').click(); await m.esperar(4);
  assert.equal(texto(campoPor(d, 'Para quem vai').querySelector('.dossie-erro-campo')), '✕ Preencha este campo.'); assert.equal(m.de('dossie-gerar-entrega').length, 0);
  digitar(m, campoPor(d, 'Para quem vai'), 'Marina Costa, advogada');
  por(d, 'Gerar').click(); await m.esperar(14);
  const c = m.de('dossie-gerar-entrega')[0].dados;
  assert.deepEqual(Object.keys(c).sort(), ['caso', 'destinatario', 'requisicao_id', 'texto_id']); assert.match(c.requisicao_id, HEX32); assert.equal(c.destinatario, 'Marina Costa, advogada');
  const nova = d.querySelector('.dossie-geracao-nova');
  assert.match(texto(nova), /^Dossiê número 1 · 29\/11, 12h00 · por Ana Lima Para: Marina Costa, advogada/);
  por(nova, 'Baixar PDF').click(); await m.esperar(6);
  assert.deepEqual(m.de('dossie-baixar-entrega')[0].dados, {caso: 'alfa', id: FX.gerar_entrega.id, arquivo: 'pdf'}); assert.equal(m.de('dossie-baixar').length, 0, 'a entrega nunca passa pela rota do interno');
  assert.deepEqual(m.erros, []);
});

test('fonte protegida: uma linha por afirmação, com «Incluir o hash na entrega» desmarcada; o que o editor marca vai em hash_de_fonte_protegida', async () => {
  const m = iniciar({resumo: FX.resumo_fonte_protegida, extras: {'dossie-gerar-entrega': FX.gerar_entrega_hash_marcado}}); const d = await paraEntrega(m);
  const protegida = [...d.querySelectorAll('fieldset')].find(f => texto(f.querySelector('legend')) === 'Fonte protegida');
  const linhas = [...protegida.querySelectorAll('.dossie-opcao')];
  assert.equal(linhas.length, 2); assert.match(texto(linhas[0]), /^AF-alpha-01 · «A fonte declara valor 12\.» Incluir o hash na entrega$/);
  assert.ok(linhas.every(l => l.querySelector('input').checked === false), 'desmarcadas');
  assert.match(texto(protegida), /A imagem e o arquivo desse documento nunca vão\. O hash só vai se você marcar\./);
  linhas[0].querySelector('input').checked = true;
  digitar(m, campoPor(d, 'Para quem vai'), 'Marina Costa, advogada'); por(d, 'Gerar').click(); await m.esperar(14);
  assert.deepEqual(m.de('dossie-gerar-entrega')[0].dados.hash_de_fonte_protegida, ['AF-alpha-01']);
});

test('«Incluir os arquivos originais» começa desmarcado, avisa que a tarja não vale dentro dos arquivos e, marcado, vai como incluir_originais', async () => {
  const m = iniciar({extras: {'dossie-gerar-entrega': FX.gerar_entrega}}); const d = await paraEntrega(m);
  const caixa = [...d.querySelectorAll('.dossie-opcao')].find(l => /Incluir os arquivos originais/.test(texto(l)));
  assert.equal(caixa.querySelector('input').checked, false); assert.match(texto(caixa), /As tarjas valem para o texto do dossiê, não para dentro dos arquivos\./);
  caixa.querySelector('input').checked = true; digitar(m, campoPor(d, 'Para quem vai'), 'X Y'); por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-entrega')[0].dados.incluir_originais, true);
});

test('«Revisar as tarjas»: o que foi achado, onde, desfazer com motivo, voltar a tarjar e marcar um termo', async () => {
  let depois = false;
  const m = iniciar({extras: {'dossie-tarjas': () => (depois ? FX.tarjas_depois : FX.tarjas), 'dossie-tarja': dados => { depois = true; return dados.acao === 'marcar' ? FX.tarja_marcar : FX.tarja_reverter; }}});
  const d = await paraEntrega(m);
  por(d, 'Revisar as tarjas').click(); await m.esperar(8);
  assert.equal(por(d, 'Revisar as tarjas').getAttribute('aria-expanded'), 'true');
  const revisao = d.querySelector('.dossie-revisao');
  assert.match(texto(revisao), /Saem sozinhos só CPF, telefone, e-mail e endereço com CEP\. O que mais identifica alguém, você marca aqui\./);
  const item = revisao.querySelector('.dossie-tarja');
  assert.match(texto(item), /^Número de telefone \(11\) 98765-4321 4 vez\(es\) · AF-alpha-01, anexos ✓ Tarjada/);
  assert.equal(item.querySelector('.dossie-hash').getAttribute('translate'), 'no');
  por(item, 'Desfazer…').click();
  por(item, 'Desfazer a tarja').click(); await m.esperar(4);
  assert.match(texto(item.querySelector('.dossie-erro-campo')), /^✕ Diga o motivo\.$/); assert.equal(m.de('dossie-tarja').length, 0);
  digitar(m, campoPor(item, 'Motivo de desfazer'), 'É o telefone da assessoria, público.');
  por(item, 'Desfazer a tarja').click(); await m.esperar(14);
  const c = m.de('dossie-tarja')[0].dados;
  assert.deepEqual({acao: c.acao, chave: c.chave, motivo: c.motivo, texto_id: c.texto_id, caso: c.caso}, {acao: 'reverter', chave: FX.tarjas.automaticas[0].chave, motivo: 'É o telefone da assessoria, público.', texto_id: TEXTO, caso: 'alfa'});
  assert.match(c.requisicao_id, HEX32);
  assert.equal(texto(d.querySelector('.dossie-tarjas-resumo')), 'Nenhuma tarja automática. Marcada por você: 1 termo.', 'a linha de resumo se atualiza com o que o servidor devolveu');
  const itens = [...d.querySelectorAll('.dossie-revisao .dossie-tarja')].map(texto);
  assert.match(itens[0], /! Desfeita por Ana Lima: É o telefone da assessoria, público\./); const vezes = FX.tarjas_depois.do_editor[0].ocorrencias; assert.ok(vezes > 0, 'o termo aparece no texto da fixture');
  assert.ok(itens[1].startsWith(`Marcada por você Secretário de Obras ${vezes} vez(es) · por Ana Lima ✓ Tarjada`), itens[1]);
  por(d.querySelector('.dossie-tarja-desfeita'), 'Voltar a tarjar').click(); await m.esperar(10);
  assert.equal(m.de('dossie-tarja')[1].dados.acao, 'restaurar');
  const termo = campoPor(d, 'Marcar um termo para tarjar'); digitar(m, termo, 'ab'); por(d, 'Marcar').click(); await m.esperar(4);
  assert.match(texto(termo.querySelector('.dossie-erro-campo')), /^✕ O termo tem de 3 a 200 caracteres\.$/); assert.equal(m.de('dossie-tarja').length, 2);
  digitar(m, termo, '  Secretário   de Obras '); por(d, 'Marcar').click(); await m.esperar(10);
  const marcar = m.de('dossie-tarja')[2].dados; assert.equal(marcar.acao, 'marcar'); assert.equal(marcar.termo, 'Secretário de Obras');
  assert.deepEqual(m.erros, []);
});

test('C5: o termo marcado que não aparece no texto avisa na linha, no lugar de «✓ Tarjada», e na linha de resumo', async () => {
  const ausente = FX.tarjas_termo_ausente.do_editor.find(e => e.termo === 'Beltrano Sicrano');
  assert.equal(ausente.ocorrencias, 0, 'o servidor diz quantas vezes cada termo aparece');
  const m = iniciar({extras: {'dossie-tarjas': FX.tarjas_termo_ausente}}); const d = await paraEntrega(m);
  assert.match(texto(d.querySelector('.dossie-tarjas-resumo')), /Marcadas por você: 2 termos\. Atenção: 1 termo marcado não aparece no texto\.$/);
  por(d, 'Revisar as tarjas').click(); await m.esperar(8);
  const linhas = [...d.querySelectorAll('.dossie-revisao .dossie-tarja')];
  const semAchado = linhas.find(li => texto(li).includes('Beltrano Sicrano')), comAchado = linhas.find(li => texto(li).includes('Secretário de Obras'));
  assert.match(texto(semAchado), /^Marcada por você Beltrano Sicrano 0 vez\(es\) · por Ana Lima ! Não aparece no texto do dossiê: nada foi tarjado com este termo\./);
  assert.equal(semAchado.querySelector('.dossie-estado-ok'), null, 'sem «✓ Tarjada» para o que não tarjou nada');
  assert.ok(semAchado.querySelector('.dossie-estado-aviso'));
  assert.match(texto(comAchado), /✓ Tarjada/);
  assert.deepEqual(m.erros, []);
});

test('as recusas do servidor: a frase aparece, sem «Tentar de novo» nas que a pessoa resolve; as entregas anteriores têm download', async () => {
  const m = iniciar({entregas: FX.entregas, extras: {'dossie-gerar-entrega': () => { throw Erro(FX.erro_entrega_sem_destinatario.erro, 'dossie_destinatario_invalido'); }}}); const d = await paraEntrega(m);
  assert.equal(texto(d.querySelector('.dossie-anteriores .dossie-subtitulo')), 'Entregas deste texto');
  assert.match(texto(d.querySelector('.dossie-anteriores .dossie-geracao')), /Para: Marina Costa, advogada/);
  digitar(m, campoPor(d, 'Para quem vai'), 'X'); por(d, 'Gerar').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-estado')), /^✕ Para quem vai: informe texto válido, até 200 caracteres\.$/); assert.equal(por(d, 'Tentar de novo'), undefined);
});

// QA da Sonda (1692831f): no modo local o nome é obrigatório também na entrega e nas tarjas (o servidor grava quem gerou e quem decidiu a tarja).
test('modo local: «Seu nome» é obrigatório para gerar a entrega e para decidir uma tarja; sem ele nada vai ao servidor', async () => {
  const m = iniciar({modo: 'local', extras: {'dossie-gerar-entrega': FX.gerar_entrega, 'dossie-tarja': FX.tarja_reverter}}); const d = await paraEntrega(m);
  const nome = campoPor(d, 'Seu nome'); assert.ok(nome, 'o rótulo é «Seu nome», sem «(opcional)»'); assert.equal(nome.hidden, false);
  digitar(m, campoPor(d, 'Para quem vai'), 'Marina Costa, advogada');
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-entrega').length, 0);
  assert.equal(texto(nome.querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.'); assert.equal(d.querySelector('.dossie-falha'), null);
  por(d, 'Revisar as tarjas').click(); await m.esperar(8);
  const item = d.querySelector('.dossie-revisao .dossie-tarja');
  por(item, 'Desfazer…').click(); digitar(m, campoPor(item, 'Motivo de desfazer'), 'É o telefone da assessoria, público.');
  por(item, 'Desfazer a tarja').click(); await m.esperar(14);
  assert.equal(m.de('dossie-tarja').length, 0, 'a tarja também grava quem decidiu');
  assert.match(texto(d.querySelector('.dossie-revisao .dossie-estado')), /^✕ Informe o seu nome\.$/);
  digitar(m, nome, 'Ana Lima');
  por(item, 'Desfazer a tarja').click(); await m.esperar(14);
  assert.equal(m.de('dossie-tarja')[0].dados.autor, 'Ana Lima');
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-entrega')[0].dados.autor, 'Ana Lima');
  assert.deepEqual(m.erros, []);
});

test('a recusa do servidor pelo nome, na entrega: a frase dela, sem «Tentar de novo»', async () => {
  const m = iniciar({modo: 'local', extras: {'dossie-gerar-entrega': () => { throw Erro('Autor da geração: informe texto válido, até 120 caracteres.', 'dossie_autor_invalido'); }}});
  const d = await paraEntrega(m);
  digitar(m, campoPor(d, 'Seu nome'), 'Ana Lima'); digitar(m, campoPor(d, 'Para quem vai'), 'Marina Costa, advogada');
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-entrega').length, 1);
  assert.match(texto(d.querySelector('.dossie-estado')), /^✕ Autor da geração: informe texto válido, até 120 caracteres\.$/);
  assert.equal(por(d, 'Tentar de novo'), undefined); assert.equal(d.querySelector('.dossie-falha'), null);
});

// B2 da Coruja em 5e3c03a0: na entrega também, o código fora da lista de recusas é falha, com a frase só em Detalhes.
test('na entrega, resposta com código fora da lista de recusas: «Tentar de novo», e o texto interno só em Detalhes', async () => {
  const m = iniciar({extras: {'dossie-gerar-entrega': () => { throw Erro('Expecting value: line 1 column 1 (char 0)', 'json_invalido'); }}}); const d = await paraEntrega(m);
  digitar(m, campoPor(d, 'Para quem vai'), 'Marina Costa, advogada'); por(d, 'Gerar').click(); await m.esperar(14);
  const falha = d.querySelector('.dossie-falha'); assert.ok(falha);
  assert.match(texto(falha), /^✕ Não foi possível montar o dossiê\. Nada foi alterado\. Tente de novo\./); assert.ok(por(falha, 'Tentar de novo'));
  assert.equal(falha.querySelector('.dossie-detalhes').hidden, true);
});

test('quem só lê a entrega não a gera: vê a lista e o aviso', async () => {
  const m = iniciar({entregas: FX.entregas, pode: op => op !== 'dossie-gerar-entrega'}); const d = await paraEntrega(m);
  assert.match(texto(d.querySelector('.dossie-avisos')), /Gerar a versão de entrega é do dono e do editor\./);
  assert.equal(por(d, 'Gerar'), undefined); assert.ok(d.querySelector('.dossie-anteriores .dossie-geracao'));
});

test('em inglês: versão, tarjas, «Recipient», bloqueio e a pílula', async () => {
  const m = iniciar({idioma: 'en', resumo: FX.resumo_entrega_bloqueada}); const d = await paraEntrega(m);
  assert.deepEqual([...d.querySelectorAll('.dossie-opcao-texto strong')].map(texto), ['Internal', 'For delivery']);
  assert.match(texto(d.querySelector('.dossie-avisos')), /^! 1 claim without support or justification blocks delivery\. AF-alpha-03 «A obra parou em março\.» Justify$/);
  assert.equal(texto(d.querySelector('.dossie-tarjas-resumo')), 'Automatic redactions: 4 phone numbers.'); assert.ok(por(d, 'Review redactions')); assert.ok(campoPor(d, 'Recipient'));
});

test('a pílula «3 incompletas para o dossiê» abre a lista com o que falta e leva à afirmação; sem incompletas ou sem permissão, nada', async () => {
  const m = iniciar({resumo: FX.resumo_entrega_bloqueada});
  const b = await m.janela.Dossie.pilula({caso: 'alfa', textoId: TEXTO}); m.janela.document.body.append(b);
  assert.equal(texto(b), '3 incompletas para o dossiê');
  b.click(); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo'); assert.match(texto(d.closest('dialog')), /^Afirmações incompletas para o dossiê/);
  const itens = [...d.querySelectorAll('.dossie-vinculo')].map(texto);
  assert.equal(itens.length, 3); assert.match(itens[0], /^AF-alpha-01 «A fonte declara valor 12\.» ○ Falta o registro do outro lado\. Ir para a afirmação$/);
  assert.match(itens[2], /○ Falta o registro do outro lado\. ○ Sem suporte documental e sem justificativa\. ! Bloqueia a entrega Ir para a afirmação$/);
  const eventos = []; m.janela.addEventListener('dossie-ir-afirmacao', e => eventos.push(JSON.parse(JSON.stringify(e.detail))));
  por(d.querySelectorAll('.dossie-vinculo')[1], 'Ir para a afirmação').click(); await m.esperar(8);
  assert.deepEqual(eventos, [{caso: 'alfa', textoId: TEXTO, identificador: 'AF-alpha-02'}]); assert.equal(m.janela.document.querySelector('.dossie-dialogo'), null);
  const zero = JSON.parse(JSON.stringify(FX.resumo_liberado)); zero.textos[0].resumo.incompletas = 0; zero.textos[0].incompletas = [];
  assert.equal(await iniciar({resumo: zero}).janela.Dossie.pilula({caso: 'alfa', textoId: TEXTO}), null);
  assert.equal(await iniciar({pode: op => op !== 'dossie-resumo'}).janela.Dossie.pilula({caso: 'alfa', textoId: TEXTO}), null);
  const en = iniciar({idioma: 'en', resumo: FX.resumo_entrega_bloqueada}); assert.equal(texto(await en.janela.Dossie.pilula({caso: 'alfa', textoId: TEXTO})), '3 incomplete for the dossier');
});

test('a pílula se atualiza quando o dossiê muda e some quando não há mais incompletas', async () => {
  let n = 3;
  const m = iniciar({extras: {'dossie-resumo': () => { const r = JSON.parse(JSON.stringify(FX.resumo_entrega_bloqueada)); r.textos[0].resumo.incompletas = n; return r; }}});
  const b = await m.janela.Dossie.pilula({caso: 'alfa', textoId: TEXTO}); m.janela.document.body.append(b);
  n = 1; m.janela.dispatchEvent(new m.janela.CustomEvent('dossie-mudou', {detail: {caso: 'alfa', textoId: TEXTO}})); await m.esperar(8);
  assert.equal(texto(b), '1 incompleta para o dossiê');
  n = 0; m.janela.dispatchEvent(new m.janela.CustomEvent('dossie-mudou', {detail: {caso: 'alfa', textoId: TEXTO}})); await m.esperar(8);
  assert.equal(b.hidden, true);
});

test('as listas da entrega mostram o trecho como sai na entrega (tarjado), nunca o cru (B1 da Coruja)', async () => {
  const r = JSON.parse(JSON.stringify(FX.resumo_fonte_protegida));
  const t = r.textos[0];
  t.apoiadas_em_fonte_protegida[0].trecho_na_entrega = 'Fulana (CPF [tarja: CPF]) recebeu o contrato.';
  delete t.apoiadas_em_fonte_protegida[0].trecho;
  const bloqueado = JSON.parse(JSON.stringify(FX.resumo_entrega_bloqueada)); bloqueado.textos[0].bloqueios_da_entrega[0].trecho_na_entrega = 'Ligue para [tarja: marcada pelo editor].';
  assert.equal('trecho' in bloqueado.textos[0].bloqueios_da_entrega[0], false, 'o servidor não manda o trecho cru nas listas da entrega');
  const m = iniciar({resumo: r}); const d = await paraEntrega(m);
  const protegida = [...d.querySelectorAll('fieldset')].find(f => texto(f.querySelector('legend')) === 'Fonte protegida');
  assert.match(texto(protegida.querySelector('.dossie-opcao')), /^AF-alpha-01 · «Fulana \(CPF \[tarja: CPF\]\) recebeu o contrato\.» Incluir o hash na entrega$/);
  const b = iniciar({resumo: bloqueado}); const db = await paraEntrega(b);
  assert.match(texto(db.querySelector('.dossie-avisos')), /AF-alpha-03 «Ligue para \[tarja: marcada pelo editor\]\.» Justificar$/);
  assert.ok(!texto(d).includes('undefined') && !texto(db).includes('undefined'));
});

test('a cena da Coruja: o editor marca o nome e desfaz a tarja do telefone no mesmo diálogo, e as duas listas da entrega acompanham o que o PDF traria', async () => {
  const CENA = Object.fromEntries(['cena_resumo_antes', 'cena_resumo_depois', 'cena_tarjas_antes', 'cena_tarjas_depois', 'cena_tarja_marcar', 'cena_tarja_reverter'].map(n => [n, ler(n)]));
  const id = CENA.cena_resumo_antes.textos[0].texto_id, af = CENA.cena_resumo_antes.textos[0].apoiadas_em_fonte_protegida[0].identificador;
  const so = CENA.cena_resumo_antes.textos[0].apoiadas_em_fonte_protegida[0].trecho_na_entrega;
  assert.equal(so, 'Fulana de Tal atendeu pelo telefone [tarja: telefone].', 'antes: o nome em claro e o telefone tarjado');
  const ESTAGIOS = [CENA.cena_resumo_antes];
  // depois de marcar o nome: o nome tarjado e o telefone ainda tarjado (o que o servidor dá nesse ponto); depois de desfazer a do telefone: o da fixture real
  const meio = JSON.parse(JSON.stringify(CENA.cena_resumo_antes)); meio.textos[0].apoiadas_em_fonte_protegida[0].trecho_na_entrega = '[tarja: marcada pelo editor] atendeu pelo telefone [tarja: telefone].';
  ESTAGIOS.push(meio, CENA.cena_resumo_depois);
  let acoes = 0;
  const m = montar({respostas: {'dossie-resumo': () => ESTAGIOS[Math.min(acoes, 2)], 'dossie-geracoes': FX.geracoes_vazia, 'dossie-entregas': {geracoes: [], total: 0, divergentes: []},
    'dossie-tarjas': () => (acoes >= 2 ? CENA.cena_tarjas_depois : CENA.cena_tarjas_antes), 'dossie-tarja': dados => { acoes++; return dados.acao === 'marcar' ? CENA.cena_tarja_marcar : CENA.cena_tarja_reverter; }}});
  m.janela.Dossie.abrir({caso: 'alfa', textoId: id}); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  const radio = [...d.querySelectorAll('input[name="dossie-versao"]')].find(r => r.value === 'entrega'); radio.checked = true; radio.dispatchEvent(new m.janela.Event('change')); await m.esperar(14);
  const linhas = () => [...[...d.querySelectorAll('fieldset')].find(f => texto(f.querySelector('legend')) === 'Fonte protegida').querySelectorAll('.dossie-opcao')];
  assert.equal(texto(linhas()[0]), `${af} · «${so}» Incluir o hash na entrega`);
  linhas()[0].querySelector('input').checked = true;   // a escolha do hash não se perde quando a lista se redesenha
  por(d, 'Revisar as tarjas').click(); await m.esperar(8);
  // 1) marcar o nome
  const termo = campoPor(d, 'Marcar um termo para tarjar'); digitar(m, termo, 'Fulana de Tal'); por(d, 'Marcar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-resumo').length, 2, 'o aoMudar relê o dossie-resumo');
  assert.equal(texto(linhas()[0]), `${af} · «[tarja: marcada pelo editor] atendeu pelo telefone [tarja: telefone].» Incluir o hash na entrega`);
  // 2) desfazer a tarja do telefone, com o motivo
  const item = [...d.querySelectorAll('.dossie-revisao .dossie-tarja')].find(x => /Número de telefone/.test(texto(x)));
  por(item, 'Desfazer…').click(); digitar(m, campoPor(item, 'Motivo de desfazer'), 'É o telefone da assessoria, público.'); por(item, 'Desfazer a tarja').click(); await m.esperar(14);
  assert.equal(m.de('dossie-resumo').length, 3);
  const depois = CENA.cena_resumo_depois.textos[0].apoiadas_em_fonte_protegida[0].trecho_na_entrega;
  assert.equal(depois, '[tarja: marcada pelo editor] atendeu pelo telefone (11) 98765-4321.', 'depois: o nome tarjado e o telefone em claro, como o PDF');
  assert.equal(texto(linhas()[0]), `${af} · «${depois}» Incluir o hash na entrega`);
  assert.equal(linhas().length, 1, 'uma linha só: a lista foi redesenhada, não acrescentada');
  assert.equal(linhas()[0].querySelector('input').checked, true, 'o hash marcado continua marcado');
  assert.equal(texto(d.querySelector('.dossie-tarjas-resumo')), 'Nenhuma tarja automática. Marcada por você: 1 termo.');
  assert.deepEqual(m.erros, []);
});

test('o bloqueio também se redesenha quando as tarjas mudam', async () => {
  const antes = JSON.parse(JSON.stringify(FX.resumo_entrega_bloqueada)), depois = JSON.parse(JSON.stringify(FX.resumo_entrega_bloqueada));
  antes.textos[0].bloqueios_da_entrega[0].trecho_na_entrega = 'Ligue para Maria.'; depois.textos[0].bloqueios_da_entrega[0].trecho_na_entrega = 'Ligue para [tarja: marcada pelo editor].';
  let acoes = 0;
  const m = iniciar({resumo: antes, extras: {'dossie-resumo': () => (acoes ? depois : antes), 'dossie-tarja': () => { acoes++; return FX.tarja_marcar; }}}); const d = await paraEntrega(m);
  assert.match(texto(d.querySelector('.dossie-bloqueios')), /AF-alpha-03 «Ligue para Maria\.» Justificar$/);
  por(d, 'Revisar as tarjas').click(); await m.esperar(8);
  digitar(m, campoPor(d, 'Marcar um termo para tarjar'), 'Maria'); por(d, 'Marcar').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-bloqueios')), /AF-alpha-03 «Ligue para \[tarja: marcada pelo editor\]\.» Justificar$/);
  assert.equal(d.querySelectorAll('.dossie-bloqueios .dossie-vinculo').length, 1);
});
