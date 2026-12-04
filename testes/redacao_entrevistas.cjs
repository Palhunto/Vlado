'use strict';
// Phase 08 screens (interface/redacao.js): claim review of the story text and interview/request
// preparation, mounted as tabs of window.Quadros. A stub of the phase 06 board helpers keeps this
// test independent of quadros.js. Checks: both screens mount, claims keep their positions, English
// texts exist for every string, no human review happens without an explicit click by an account
// (nothing preselected, local mode cannot review) and phones move focus to the claim panel.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa} = require('./dom_minimo.cjs');

const TEXTO = 'A fonte declara valor 12. O valor é 14.';
const VISAO = {caso: 'alfa', id: 'C' + 'a'.repeat(32), sha256: 'b'.repeat(64), titulo: 'Reportagem sintética', texto: TEXTO, versao: 1,
  resumo: {total: 2, por_estado: {sem_suporte: 0, suporte_parcial: 1, suportada: 1, revisada_por_humano: 0}, com_sinais: 1, reabertas: 0},
  versoes: [], aviso: 'Sinais de exagero são regras fixas sobre o texto extraído, para conferência humana; não julgam a reportagem. Só uma conta autenticada registra revisão humana; a IA não revisa.',
  afirmacoes: [
    {id: 'F' + '1'.repeat(32), texto: 'A fonte declara valor 12.', inicio: 0, fim: 25, estado: 'suportada', estado_automatico: 'suportada',
     sinais: [], reaberta: false, revisao_humana: null,
     evidencias: [{estado: 'conferida', evidencia: {trecho: 'A fonte declara valor 12.'}, referencia: {tipo: 'ia'}}]},
    {id: 'F' + '2'.repeat(32), texto: 'O valor é 14.', inicio: 26, fim: 39, estado: 'suporte_parcial', estado_automatico: 'suporte_parcial',
     sinais: [{tipo: 'numero_divergente', trecho: '14', posicao: 10}, {tipo: 'certeza_sem_atribuicao', trecho: null, posicao: null}],
     reaberta: false, revisao_humana: null,
     evidencias: [{estado: 'conferida', evidencia: {trecho: 'A fonte declara valor 12.'}, referencia: {tipo: 'ia'}}]}]};
const PERGUNTA = {id: 'J' + 'c'.repeat(32), sha256: 'd'.repeat(64), pergunta: 'Pode documentar a ordem bancária?', situacao: 'aberta',
  origem: {tipo: 'hipotese'}, motivo: {lacuna: 'Ordem bancária do pagamento.', contexto: 'O valor foi pago.', origem_lacuna: 'registrada'},
  evidencias: [], respostas: [], diligencia: {disponivel: true, tipo: 'pedido_lai', destinatario: 'Prefeitura', prazo: '2026-12-01', estado: 'a_solicitar'}};
const LACUNAS = {caso: 'alfa', aviso: 'Lacunas do quadro de hipóteses e afirmações sem suporte; a pergunta é um rascunho a revisar.', lacunas: [
  {origem: {tipo: 'hipotese', hipotese_id: 'H1'}, motivo: {lacuna: 'Contrato assinado.', contexto: 'O valor foi pago.', origem_lacuna: 'registrada'},
   evidencias: [], pergunta_id: null, situacao: null}]};

// Board helpers of quadros.js (phase 06), reduced to what redacao.js calls.
function quadrosFalso(janela) {
  const doc = janela.document, abas = [];
  const el = (tag, texto, classe) => { const n = doc.createElement(tag); if (texto !== undefined) n.textContent = texto; if (classe) n.className = classe; return n; };
  janela.Quadros = {
    t: (texto, vars) => janela.I18N ? janela.I18N.t(texto, vars) : texto,
    dado: (tag, texto, classe) => { const n = el(tag, texto, classe); n.setAttribute('translate', 'no'); return n; },
    botao: (rotulo, classe = 'secondary') => { const b = el('button', rotulo, classe); b.type = 'button'; return b; },
    estado: (alvo, tipo, texto) => { const p = el('p', texto, 'quadro-estado'); p.dataset.estado = tipo; alvo.replaceChildren(p); return p; },
    evidencia: (_, v, tag = 'li') => el(tag, v.evidencia?.trecho || 'indisponível', 'quadro-evidencia'),
    quadro: (chave, carregar) => async (painel, caso) => { janela.chavesAnunciadas.push(chave); await carregar(painel, caso, () => true); },
    registrarAba: registro => abas.push(registro),
  };
  janela.abas = abas; janela.chavesAnunciadas = [];
}

async function abrir({modo = 'local', desktop = true, idioma = 'pt', respostas = {}, capacidades = null} = {}) {
  const api = async (op, dados) => {
    if (op in respostas) return typeof respostas[op] === 'function' ? respostas[op](dados) : structuredClone(respostas[op]);
    if (op === 'redacao-listar') return {caso: 'alfa', textos: [{id: VISAO.id, titulo: VISAO.titulo, versao: 1, resumo: VISAO.resumo}], divergentes: []};
    if (op === 'redacao-conferir' || op === 'redacao-revisar') return structuredClone(VISAO);
    if (op === 'entrevistas-lacunas') return structuredClone(LACUNAS);
    if (op === 'entrevistas-listar') return {caso: 'alfa', perguntas: [structuredClone(PERGUNTA)], divergentes: []};
    if (op === 'entrevistas-exportar') return {caso: 'alfa', formato: dados.formato, nome_arquivo: 'pedido.md', markdown: '# Pedido via LAI\n\n1. Pergunta'};
    return {};
  };
  const mesa = criarMesa({modo, desktop, idioma, api, armazenamento: {'vlado-idioma': idioma},
    scripts: ['i18n_en.js', 'i18n.js', 'leitura.js', 'app.js', 'redacao.js'], preparar: janela => { quadrosFalso(janela); if (capacidades) janela.Quadros.capaz = op => capacidades.includes(op); }});
  await mesa.esperar(8);
  const montar = async id => {
    const aba = mesa.janela.abas.find(a => a.id === id), painel = mesa.doc.createElement('div');
    mesa.doc.body.append(painel);
    await aba.carregar(painel, 'alfa'); await mesa.esperar(4);
    return painel;
  };
  const conferir = async () => {
    const painel = await montar('redacao');
    painel.querySelector('.redacao-textos button').click(); await mesa.esperar(6);
    return painel;
  };
  const chamadas = op => mesa.chamadas.filter(c => c.operacao === op);
  return {mesa, montar, conferir, chamadas};
}

test('as duas telas se registram como abas dos quadros e anunciam o recurso do servidor', async () => {
  const f = await abrir();
  assert.deepEqual(f.mesa.janela.abas.map(a => [a.id, a.rotulo]), [['redacao', 'Conferência do texto'], ['entrevistas', 'Entrevistas e pedidos']]);
  await f.montar('redacao'); await f.montar('entrevistas');
  assert.deepEqual(f.mesa.janela.chavesAnunciadas, ['conferencia_redacao', 'entrevistas']);
  assert.deepEqual(f.mesa.erros, []);
});

test('sem window.Quadros (página antiga) o script não quebra nada', () => {
  const mesa = criarMesa({scripts: ['i18n_en.js', 'i18n.js', 'leitura.js', 'app.js', 'redacao.js']});
  assert.equal(mesa.janela.Quadros, undefined);
  assert.deepEqual(mesa.erros, []);
});

test('texto com cada afirmação destacada pelo estado, nas posições do servidor; painel de suporte e sinais', async () => {
  const f = await abrir();
  const painel = await f.conferir();
  const texto = painel.querySelector('.redacao-texto');
  assert.equal(texto.textContent, TEXTO, 'o texto fica íntegro, só com as afirmações marcadas');
  assert.equal(texto.getAttribute('translate'), 'no');
  const trechos = [...painel.querySelectorAll('.redacao-afirmacao')];
  assert.deepEqual(trechos.map(b => [b.textContent, b.dataset.estado]), [['A fonte declara valor 12.', 'suportada'], ['O valor é 14.', 'suporte_parcial']]);
  assert.ok(trechos.every(b => b.localName === 'button' && b.type === 'button'), 'cada afirmação é focável pelo teclado');
  trechos[1].click(); await f.mesa.esperar(2);
  assert.equal(trechos[1].getAttribute('aria-pressed'), 'true');
  const detalhe = painel.querySelector('.redacao-painel');
  assert.match(detalhe.textContent, /Sinais de exagero \(2\)/);
  assert.match(detalhe.textContent, /Número ou data diferente da fonte/);
  assert.match(detalhe.textContent, /Certeza onde a fonte só atribui/);
  assert.equal(detalhe.querySelectorAll('.quadro-evidencia').length, 1);
  assert.equal(painel.querySelectorAll('.redacao-legenda li').length, 4);
});

test('modo local: não há botão de revisão humana, só o aviso de que exige conta', async () => {
  const f = await abrir({modo: 'local'});
  const painel = await f.conferir();
  painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  assert.equal(painel.querySelectorAll('.redacao-revisao button').length, 0);
  assert.match(painel.querySelector('.redacao-revisao').textContent, /exige uma conta autenticada/);
  assert.equal(f.chamadas('redacao-revisar').length, 0);
});

test('com conta: as três decisões do editor, nada pré-marcado nem enviado sem clique; pedir ajuste e apontar falta de suporte exigem o motivo, marcar como revisada não', async () => {
  const f = await abrir({modo: 'piloto'});
  const painel = await f.conferir();
  painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const caixa = painel.querySelector('.redacao-revisao');
  const botoes = [...caixa.querySelectorAll('.redacao-decisoes button')];
  assert.deepEqual(botoes.map(b => [b.dataset.decisao, b.textContent]), [['conferida_no_original', 'Marcar como revisada por mim'], ['precisa_de_ajuste', 'Pedir ajuste'], ['sem_suporte_suficiente', 'Sem suporte suficiente']]);
  assert.equal(botoes[0].className, '', 'a principal'); assert.ok(botoes.slice(1).every(b => b.className === 'secondary'));
  await f.mesa.esperar(10);
  assert.equal(f.chamadas('redacao-revisar').length, 0, 'nada é aprovado sozinho com o tempo');
  const obs = caixa.querySelector('textarea'), erro = caixa.querySelector('.form-erro');
  botoes[1].click(); await f.mesa.esperar(4);
  assert.equal(f.chamadas('redacao-revisar').length, 0, 'pedir ajuste sem motivo não registra nada');
  assert.equal(erro.hidden, false); assert.equal(erro.getAttribute('role'), 'alert'); assert.equal(erro.textContent, 'Falta o motivo. Diga ao repórter o que ajustar.');
  botoes[2].click(); await f.mesa.esperar(4); assert.equal(erro.textContent, 'Falta o motivo. Diga ao repórter o que falta.'); assert.equal(f.chamadas('redacao-revisar').length, 0);
  obs.value = 'A data do contrato é de 2024, não de 2025.';
  botoes[1].click(); await f.mesa.esperar(8);
  const [chamada] = f.chamadas('redacao-revisar');
  assert.equal(f.chamadas('redacao-revisar').length, 1);
  assert.equal(chamada.dados.decisao, 'precisa_de_ajuste'); assert.equal(chamada.dados.observacao_revisao, 'A data do contrato é de 2024, não de 2025.');
  assert.equal(chamada.dados.afirmacao_id, VISAO.afirmacoes[0].id); assert.equal(chamada.dados.anterior_sha256, VISAO.sha256);
});

test('marcar como revisada por mim vale sem observação', async () => {
  const f = await abrir({modo: 'piloto'}); const painel = await f.conferir();
  painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  painel.querySelector('.redacao-decisoes button[data-decisao="conferida_no_original"]').click(); await f.mesa.esperar(8);
  const [c] = f.chamadas('redacao-revisar'); assert.equal(c.dados.decisao, 'conferida_no_original'); assert.equal(c.dados.observacao_revisao, '');
});

test('o repórter não revisa a própria matéria: as decisões não aparecem e a tela diz de quem é a revisão', async () => {
  const f = await abrir({modo: 'piloto', capacidades: ['redacao-criar', 'redacao-pendencias']});
  const painel = await f.conferir();
  painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  assert.equal(painel.querySelectorAll('.redacao-decisoes button').length, 0);
  assert.equal(painel.querySelector('.redacao-so-editor').textContent, 'A revisão é de um editor ou do dono da redação.');
  assert.equal(painel.querySelector('.redacao-fila'), null, 'a fila é de quem revisa');
});

const COM_PEDIDO = () => {
  const v = structuredClone(VISAO);
  v.afirmacoes[1].pedido_aberto = {decisao: 'precisa_de_ajuste', observacao: 'O valor é 12, como diz a fonte.', responsavel: 'Ana Lima', conta_id: 'k1', sequencia: 2, versao: 1, em_utc: '2026-11-20T15:02:00+00:00'};
  v.afirmacoes[0].revisao_humana = {decisao: 'conferida_no_original', responsavel: 'Ana Lima', em_utc: '2026-11-20T14:40:00+00:00', observacao: '', conta_id: 'k1'};
  v.afirmacoes[0].estado = 'revisada_por_humano';
  v.pedidos_sem_frase = [{decisao: 'sem_suporte_suficiente', observacao: 'Falta a ordem bancária.', responsavel: 'Ana Lima', conta_id: 'k1', sequencia: 1, versao: 1, em_utc: '2026-11-19T10:00:00+00:00',
    afirmacao_id: 'F' + '9'.repeat(32), frase_origem: 'O contrato custou R$ 2 milhões.', marca: 'frase_retirada', identificador: 'AF-alfa-03'}];
  return v;
};

test('o pedido do editor: o sinal "! ajuste pedido" no texto, o bloco no painel da afirmação com quem, o motivo e quando; o repórter vê o mesmo, sem as decisões', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': COM_PEDIDO()}, capacidades: ['redacao-criar', 'redacao-pendencias']});
  const painel = await f.conferir();
  const sinais = [...painel.querySelectorAll('.redacao-sinal-pedido')]; assert.equal(sinais.length, 1); assert.equal(sinais[0].textContent, '! ajuste pedido');
  const trechos = [...painel.querySelectorAll('.redacao-afirmacao')]; assert.match(trechos[1].getAttribute('aria-label'), /ajuste pedido/);
  trechos[1].click(); await f.mesa.esperar(2);
  const bloco = painel.querySelector('.redacao-painel .redacao-pedido');
  assert.match(bloco.textContent, /^!\s*Ana Lima pediu ajuste/); assert.match(bloco.textContent, /“O valor é 12, como diz a fonte\.”/); assert.match(bloco.textContent, /20\/11\/2026, às \d{2}:\d{2}/);
  assert.equal(painel.querySelectorAll('.redacao-decisoes button').length, 0, 'o repórter não revisa');
  const editor = await abrir({modo: 'piloto', respostas: {'redacao-conferir': COM_PEDIDO()}}); const p2 = await editor.conferir();
  p2.querySelectorAll('.redacao-afirmacao')[1].click(); await editor.mesa.esperar(2);
  assert.equal(p2.querySelectorAll('.redacao-decisoes button').length, 3); assert.match(p2.querySelector('.redacao-painel .redacao-pedido').textContent, /Ana Lima pediu ajuste/);
  assert.equal(p2.querySelector('.redacao-texto').textContent.includes(TEXTO), true);
});

test('o pedido cuja frase saiu do texto: "Frase retirada ou reescrita", com a frase original e o pedido, e o pedido segue aberto até o editor revisar', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': COM_PEDIDO()}});
  const painel = await f.conferir();
  const sem = painel.querySelector('.redacao-sem-frase'); assert.ok(sem);
  assert.equal(sem.querySelector('h4').textContent, 'Frase retirada ou reescrita');
  assert.match(sem.textContent, /O pedido segue aberto, ligado à frase original, até o editor revisá-lo\./);
  assert.match(sem.querySelector('blockquote').textContent, /O contrato custou R\$ 2 milhões\./);
  assert.match(sem.textContent, /Ana Lima: sem suporte suficiente/); assert.match(sem.textContent, /“Falta a ordem bancária\.”/);
  const nenhum = await abrir({modo: 'piloto'}); assert.equal((await nenhum.conferir()).querySelector('.redacao-sem-frase'), null);
});

test('a fila "A revisar": o contador, "Próxima a revisar" na ordem do texto e a última avisa; a revisada por pessoa sai da fila', async () => {
  const f = await abrir({modo: 'piloto'}); const painel = await f.conferir();
  assert.equal(painel.querySelector('.redacao-fila-contador').textContent, '2 a revisar');
  const proxima = painel.querySelector('.redacao-fila button'); assert.equal(proxima.textContent, 'Próxima a revisar');
  proxima.click(); await f.mesa.esperar(2);
  assert.equal(painel.querySelectorAll('.redacao-afirmacao')[0].getAttribute('aria-pressed'), 'true');
  proxima.click(); await f.mesa.esperar(2); assert.equal(painel.querySelectorAll('.redacao-afirmacao')[1].getAttribute('aria-pressed'), 'true');
  proxima.click(); await f.mesa.esperar(2);
  assert.equal(painel.querySelector('.redacao-fila-anuncio').textContent, 'Nada mais a revisar nesta versão.'); assert.equal(painel.querySelector('.redacao-fila-anuncio').getAttribute('role'), 'status');
  const feita = structuredClone(VISAO); feita.afirmacoes[0].revisao_humana = {decisao: 'conferida_no_original', responsavel: 'Editora C', em_utc: '2026-11-19T10:00:00+00:00', observacao: '', conta_id: 'k1'};
  const g = await abrir({modo: 'piloto', respostas: {'redacao-conferir': feita}}); const p2 = await g.conferir();
  assert.equal(p2.querySelector('.redacao-fila-contador').textContent, '1 a revisar');
  const toda = structuredClone(feita); toda.afirmacoes[1].revisao_humana = toda.afirmacoes[0].revisao_humana;
  const h = await abrir({modo: 'piloto', respostas: {'redacao-conferir': toda}}); const p3 = await h.conferir();
  assert.equal(p3.querySelector('.redacao-fila-contador').textContent, 'Nenhuma afirmação a revisar nesta versão.'); assert.equal(p3.querySelector('.redacao-fila button'), null);
});

test('o texto mudou enquanto o editor revisava: a recusa vira a frase da tela, a observação digitada fica e "Abrir a versão nova" recarrega', async () => {
  const recusa = Object.assign(new Error('O texto mudou. Atualize antes de revisar.'), {result: {codigo: 'conflito', erro: 'O texto mudou. Atualize antes de revisar.'}});
  const nova = structuredClone(VISAO); nova.versao = 2; nova.sha256 = 'c'.repeat(64);
  let primeira = true;
  const f = await abrir({modo: 'piloto', respostas: {'redacao-revisar': () => { if (primeira) { primeira = false; throw recusa; } return nova; }, 'redacao-conferir': nova}});
  const painel = await f.conferir(); painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const obs = painel.querySelector('.redacao-revisao textarea'); obs.value = 'Confira a data do contrato.';
  painel.querySelector('.redacao-decisoes button[data-decisao="precisa_de_ajuste"]').click(); await f.mesa.esperar(8);
  const retorno = painel.querySelector('.redacao-revisao .notice');
  assert.match(retorno.textContent, /^O texto mudou desde que você abriu\. Confira a versão nova antes de revisar\./); assert.equal(obs.value, 'Confira a data do contrato.', 'a observação fica no campo');
  [...retorno.querySelectorAll('button')].find(b => b.textContent === 'Abrir a versão nova').click(); await f.mesa.esperar(8);
  assert.match(painel.querySelector('.redacao-resumo').textContent, /Versão 2/);
  assert.equal(painel.querySelector('.redacao-revisao textarea').value, 'Confira a data do contrato.', 'a observação volta na versão nova');
});

test('o editor não escreve o texto da matéria: sem redacao-criar a tela não mostra "Conferir este texto"; em inglês os textos do fluxo saem em inglês', async () => {
  const f = await abrir({modo: 'piloto', capacidades: ['redacao-revisar', 'redacao-pendencias']});
  const painel = await f.montar('redacao'); assert.equal(painel.querySelector('form.redacao-form'), null, 'sem o formulário de texto novo');
  const com = await abrir({modo: 'piloto'}); assert.ok((await com.montar('redacao')).querySelector('form.redacao-form'));
  const en = await abrir({modo: 'piloto', idioma: 'en', respostas: {'redacao-conferir': COM_PEDIDO()}}); const pe = await en.conferir();
  assert.equal(pe.querySelector('.redacao-fila-contador').textContent, '1 to review'); assert.equal(pe.querySelector('.redacao-fila button').textContent, 'Next to review');
  assert.equal(pe.querySelector('.redacao-sem-frase h4').textContent, 'Sentence removed or rewritten'); assert.equal(pe.querySelector('.redacao-sinal-pedido').textContent, '! change requested');
  pe.querySelectorAll('.redacao-afirmacao')[1].click(); await en.mesa.esperar(2);
  assert.deepEqual([...pe.querySelectorAll('.redacao-decisoes button')].map(b => b.textContent), ['Mark as reviewed by me', 'Request a change', 'Not enough support']);
  assert.match(pe.querySelector('.redacao-painel .redacao-pedido').textContent, /Ana Lima requested a change/);
});

test('revisão humana já registrada aparece com decisão e responsável, sem novo envio', async () => {
  const revisada = structuredClone(VISAO);
  Object.assign(revisada.afirmacoes[0], {estado: 'revisada_por_humano', revisao_humana: {decisao: 'conferida_no_original', responsavel: 'Editora C',
    em_utc: '2026-11-19T10:00:00+00:00', observacao: 'Conferi a linha 1.', conta_id: 'k1'}});
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': revisada}});
  const painel = await f.conferir();
  painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const caixa = painel.querySelector('.redacao-revisao');
  assert.match(caixa.textContent, /Revisão humana: Conferida no original/);
  assert.match(caixa.textContent, /Editora C/);
  assert.equal(f.chamadas('redacao-revisar').length, 0);
});

test('celular: escolher uma afirmação leva o foco ao painel; no desktop o foco fica no texto', async () => {
  for (const [desktop, esperado] of [[false, true], [true, false]]) {
    const f = await abrir({desktop});
    const painel = await f.conferir();
    const trecho = painel.querySelector('.redacao-afirmacao');
    trecho.focus(); trecho.click(); await f.mesa.esperar(2);
    const ativo = f.mesa.doc.activeElement;
    assert.equal(ativo?.classList.contains('redacao-painel'), esperado, desktop ? 'desktop' : 'celular');
  }
});

test('entrevistas: lacunas, pergunta com diligência ligada, formulário fechado e exportação só com seleção', async () => {
  const f = await abrir({modo: 'piloto'});
  const painel = await f.montar('entrevistas');
  assert.match(painel.querySelector('.redacao-lacunas').textContent, /Contrato assinado\./);
  const preparar = painel.querySelector('.redacao-lacunas form');
  assert.equal(preparar.hidden, true);
  assert.equal(preparar.querySelector('select').value, '', 'tipo de contato não vem pré-escolhido');
  const pergunta = painel.querySelector('.redacao-pergunta');
  assert.match(pergunta.textContent, /Pode documentar a ordem bancária\?/);
  assert.match(pergunta.textContent, /Pedido via LAI/);
  assert.match(pergunta.textContent, /prazo 2026-12-01/);
  assert.equal(pergunta.querySelector('form').querySelector('select').value, '', 'situação da resposta não vem pré-escolhida');
  const [pauta, pedido] = painel.querySelectorAll('.redacao-exportar button');
  pedido.click(); await f.mesa.esperar(4);
  assert.equal(f.chamadas('entrevistas-exportar').length, 0, 'sem pergunta marcada nada é exportado');
  const marcar = pergunta.querySelector('input[type="checkbox"]');
  marcar.checked = true; marcar.dispatchEvent(new (f.mesa.janela.Event)('change'));
  pedido.click(); await f.mesa.esperar(4);
  assert.deepEqual(f.chamadas('entrevistas-exportar')[0].dados, {caso: 'alfa', ids: [PERGUNTA.id], formato: 'pedido'});
  const saida = painel.querySelector('.redacao-markdown');
  assert.equal(saida.hidden, false);
  assert.equal(saida.getAttribute('translate'), 'no');
  assert.match(saida.textContent, /^# Pedido via LAI/);
  assert.ok(pauta);
  assert.equal(f.chamadas('entrevistas-responder').length, 0);
});

test('M3: cada exportação libera a URL do arquivo anterior antes de criar a nova', async () => {
  const f = await abrir({modo: 'piloto'});
  const criadas = [], liberadas = [];
  f.mesa.janela.URL.createObjectURL = () => { const url = `blob:teste-${criadas.length + 1}`; criadas.push(url); return url; };
  f.mesa.janela.URL.revokeObjectURL = url => liberadas.push(url);
  const painel = await f.montar('entrevistas');
  const marcar = painel.querySelector('.redacao-pergunta input[type="checkbox"]');
  marcar.checked = true; marcar.dispatchEvent(new (f.mesa.janela.Event)('change'));
  const [pauta, pedido] = painel.querySelectorAll('.redacao-exportar button');
  pauta.click(); await f.mesa.esperar(4);
  assert.deepEqual(liberadas, [], 'a primeira exportação não tem o que liberar');
  pedido.click(); await f.mesa.esperar(4);
  pauta.click(); await f.mesa.esperar(4);
  assert.deepEqual(criadas, ['blob:teste-1', 'blob:teste-2', 'blob:teste-3']);
  assert.deepEqual(liberadas, ['blob:teste-1', 'blob:teste-2'], 'só a URL da exportação vigente continua viva');
  assert.equal(painel.querySelector('.redacao-exportar a').href, 'blob:teste-3');
});

test('M4: com conta o pedido de pergunta não leva nome de autor; no modo local leva o nome informado', async () => {
  for (const [modo, esperado] of [['piloto', ''], ['local', 'Repórter Local']]) {
    const f = await abrir({modo});
    const painel = await f.montar('entrevistas');
    const form = painel.querySelector('.redacao-lacunas form');
    const [tipo] = form.querySelectorAll('select'), campos = form.querySelectorAll('input');
    tipo.value = 'entrevista';
    campos[0].value = 'Secretaria de Obras'; campos[1].value = 'Responsável Fulano';
    assert.equal(form.querySelectorAll('input').length, modo === 'local' ? 4 : 3, 'campo "Seu nome" só no modo local');
    if (modo === 'local') campos[3].value = 'Repórter Local';
    form.requestSubmit(); await f.mesa.esperar(6);
    const [chamada] = f.chamadas('entrevistas-preparar');
    assert.equal(chamada.dados.autor, esperado, modo);
    assert.equal(chamada.dados.responsavel, 'Responsável Fulano');
  }
});

test('M5: o resumo concorda em número, em português e em inglês', async () => {
  const resumo = async (idioma, porEstado, total, evidencias) => {
    const visao = structuredClone(VISAO);
    Object.assign(visao.resumo, {total, por_estado: porEstado});
    const lacunas = structuredClone(LACUNAS);
    lacunas.lacunas[0].evidencias = Array.from({length: evidencias}, () => ({}));
    const f = await abrir({idioma, respostas: {'redacao-conferir': visao, 'entrevistas-lacunas': lacunas,
      'redacao-listar': {caso: 'alfa', textos: [{id: VISAO.id, titulo: VISAO.titulo, versao: 1, resumo: visao.resumo}], divergentes: []}}});
    const lista = await f.montar('redacao');
    const linhaLista = lista.querySelector('.redacao-textos p').textContent;
    lista.querySelector('.redacao-textos button').click(); await f.mesa.esperar(6);
    const entrevistas = await f.montar('entrevistas');
    return [linhaLista, lista.querySelector('.redacao-resumo').textContent, entrevistas.querySelector('.redacao-lacunas li').textContent];
  };
  const um = {sem_suporte: 0, suporte_parcial: 1, suportada: 1, revisada_por_humano: 1};
  const [lista, cabeca, lacuna] = await resumo('pt', um, 1, 1);
  assert.equal(lista, 'Versão 1 · 1 afirmação');
  assert.equal(cabeca, 'Versão 1 · 1 afirmação · 0 sem suporte · 1 parcial · 1 suportada · 1 revisada por pessoa');
  assert.match(lacuna, /1 evidência motiva esta lacuna/);
  const dois = {sem_suporte: 2, suporte_parcial: 2, suportada: 2, revisada_por_humano: 0};
  const [, cabeca2, lacuna2] = await resumo('pt', dois, 6, 2);
  assert.equal(cabeca2, 'Versão 1 · 6 afirmações · 2 sem suporte · 2 parciais · 2 suportadas · 0 revisadas por pessoa');
  assert.match(lacuna2, /2 evidências motivam esta lacuna/);
  const [listaEn, cabecaEn, lacunaEn] = await resumo('en', um, 1, 1);
  assert.equal(listaEn, 'Version 1 · 1 claim');
  assert.equal(cabecaEn, 'Version 1 · 1 claim · 0 unsupported · 1 partial · 1 supported · 1 reviewed by a person');
  assert.match(lacunaEn, /1 piece of evidence prompts this gap/);
});

// Dossiê (item 7, R-DOS-3): o tipo de enunciado de cada afirmação (repórter e dono) e a justificativa de quem não tem documento (editor e dono). Servidor: 0bddaea (redacao-classificar, redacao-justificar).
const SEM_TIPO = () => {
  const v = structuredClone(VISAO);
  for (const a of v.afirmacoes) Object.assign(a, {identificador: 'AF-alfa-0' + (v.afirmacoes.indexOf(a) + 1), enunciado: null, justificativa: null, faltam_no_enunciado: ['tipo_de_enunciado']});
  v.afirmacoes[1].estado = 'sem_suporte'; v.afirmacoes[1].estado_automatico = 'sem_suporte';
  v.resumo.sem_tipo_de_enunciado = 2;
  return v;
};
const REPORTER = ['redacao-criar', 'redacao-classificar', 'redacao-vincular', 'redacao-pendencias'], EDITOR = ['redacao-revisar', 'redacao-justificar', 'redacao-pendencias'];
const radio = (painel, id) => painel.querySelector(`.redacao-tipos input[value="${id}"]`);
const marcar = no => { no.checked = true; no.dispatchEvent(new (no.ownerDocument.defaultView.Event)('change', {bubbles: true})); };
const digitar = (no, v) => { no.value = v; no.dispatchEvent(new (no.ownerDocument.defaultView.Event)('input', {bubbles: true})); };

test('dossiê: a afirmação sem tipo de enunciado aparece como incompleta (aviso no painel e contagem acima do texto) para quem lê', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: ['redacao-pendencias']});
  const painel = await f.conferir();
  assert.equal(painel.querySelector('.redacao-sem-tipo').textContent, '2 afirmações sem tipo de enunciado');
  painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const bloco = painel.querySelector('.redacao-enunciado');
  assert.match(bloco.textContent, /Falta o tipo de enunciado: o dossiê mostra esta afirmação como incompleta\./);
  assert.match(bloco.textContent, /O tipo de enunciado é registrado por quem escreveu a matéria\./); assert.equal(bloco.querySelector('form'), null, 'o leitor e o editor não classificam');
});

test('o repórter registra o tipo: a lista é obrigatória e o que cada tipo pede aparece só nele; grava por redacao-classificar', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: REPORTER});
  const painel = await f.conferir(); painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const form = painel.querySelector('.redacao-enunciado-form'); assert.equal(form.hidden, false, 'sem tipo, o formulário já está aberto');
  assert.deepEqual([...form.querySelectorAll('.redacao-tipos label')].map(l => l.textContent), ['Fato documentado', 'Alegação atribuída', 'Inferência da reportagem', 'Cálculo', 'Opinião ou análise']);
  assert.equal(form.querySelectorAll('.redacao-tipos input:checked').length, 0, 'nada pré-marcado');
  assert.equal(form.querySelector('.redacao-atribuicao').hidden, true); assert.equal(form.querySelector('.redacao-calculo').hidden, true);
  form.requestSubmit(); await f.mesa.esperar(4);
  assert.equal(f.chamadas('redacao-classificar').length, 0); assert.equal(form.querySelector('.form-erro').textContent, 'Escolha o tipo de enunciado.');
  marcar(radio(painel, 'fato_documentado')); form.requestSubmit(); await f.mesa.esperar(8);
  const [c] = f.chamadas('redacao-classificar');
  assert.match(c.dados.requisicao_id, /^[0-9a-f]{32}$/); delete c.dados.requisicao_id;
  assert.deepEqual(c.dados, {caso: 'alfa', autor: '', id: VISAO.id, anterior_sha256: VISAO.sha256, afirmacao_id: VISAO.afirmacoes[0].id, tipo: 'fato_documentado'});
});

test('alegação atribuída pede quem disse e se a pessoa é identificada; cálculo pede fórmula, operandos, unidade e resultado', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: REPORTER});
  const painel = await f.conferir(); painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const form = painel.querySelector('.redacao-enunciado-form');
  marcar(radio(painel, 'alegacao_atribuida')); assert.equal(form.querySelector('.redacao-atribuicao').hidden, false); assert.equal(form.querySelector('.redacao-calculo').hidden, true);
  const [quem, onde] = form.querySelectorAll('.redacao-atribuicao input[type="text"]'); digitar(quem, 'Secretário de Obras'); digitar(onde, 'Audiência de 12/11');
  form.querySelector('.redacao-atribuicao input[type="checkbox"]').checked = true; form.querySelector('.redacao-atribuicao input[type="checkbox"]').dispatchEvent(new (f.mesa.janela.Event)('change'));
  form.requestSubmit(); await f.mesa.esperar(8);
  assert.deepEqual(f.chamadas('redacao-classificar')[0].dados.atribuicao, {quem: 'Secretário de Obras', onde: 'Audiência de 12/11', identificada_na_materia: true});
  const g = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: REPORTER});
  const p2 = await g.conferir(); p2.querySelector('.redacao-afirmacao').click(); await g.mesa.esperar(2);
  const f2 = p2.querySelector('.redacao-enunciado-form'); marcar(radio(p2, 'calculo')); assert.equal(f2.querySelector('.redacao-calculo').hidden, false);
  const campos = [...f2.querySelectorAll('.redacao-calculo input[type="text"]')];   // fórmula, rótulo, valor, localizador, unidade, resultado
  digitar(campos[0], 'pago / contratado'); digitar(campos[1], 'Pago'); digitar(campos[2], '12'); digitar(campos[4], '%'); digitar(campos[5], '80');
  f2.requestSubmit(); await g.mesa.esperar(8);
  assert.deepEqual(g.chamadas('redacao-classificar')[0].dados.calculo, {formula: 'pago / contratado', operandos: [{rotulo: 'Pago', valor: '12'}], unidade: '%', resultado: '80'});
});

test('o tipo já registrado aparece com quem registrou; "Alterar o tipo" abre o formulário preenchido', async () => {
  const v = SEM_TIPO(); v.afirmacoes[0].enunciado = {tipo: 'alegacao_atribuida', atribuicao: {quem: 'Secretário', onde: 'Audiência', identificada_na_materia: false}, calculo: null, marca: {autor: 'Rui Castro', origem_autoria: 'conta', sequencia: 1, em_utc: '2026-11-20T12:00:00+00:00'}};
  v.afirmacoes[0].faltam_no_enunciado = [];
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': v}, capacidades: REPORTER});
  const painel = await f.conferir(); painel.querySelector('.redacao-afirmacao').click(); await f.mesa.esperar(2);
  const bloco = painel.querySelector('.redacao-enunciado');
  assert.match(bloco.textContent, /Alegação atribuída/); assert.match(bloco.textContent, /Quem disse: Secretário · Audiência · não identificada na matéria/); assert.match(bloco.textContent, /Registrado por Rui Castro em /);
  assert.doesNotMatch(bloco.textContent, /Falta o tipo/); const form = bloco.querySelector('form'); assert.equal(form.hidden, true);
  [...bloco.querySelectorAll('button')].find(b => b.textContent === 'Alterar o tipo').click();
  assert.equal(form.hidden, false); assert.equal(radio(painel, 'alegacao_atribuida').checked, true); assert.equal(form.querySelector('.redacao-atribuicao input[type="text"]').value, 'Secretário');
  assert.equal(painel.querySelector('.redacao-sem-tipo').textContent, '1 afirmação sem tipo de enunciado');
});

test('a justificativa sem documento é do editor: aparece só na afirmação sem suporte, exige tipo e motivo, grava por redacao-justificar e pode ser retirada', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: EDITOR});
  const painel = await f.conferir();
  painel.querySelectorAll('.redacao-afirmacao')[0].click(); await f.mesa.esperar(2); assert.equal(painel.querySelector('.redacao-justificativa'), null, 'só a afirmação sem suporte documental');
  painel.querySelectorAll('.redacao-afirmacao')[1].click(); await f.mesa.esperar(2);
  const bloco = painel.querySelector('.redacao-justificativa'); assert.match(bloco.textContent, /Sem suporte documental e sem justificativa: isto impede a versão de entrega do dossiê\./);
  const form = bloco.querySelector('form'), tipo = form.querySelector('select'), motivo = form.querySelector('textarea');
  assert.deepEqual([...tipo.options].map(o => o.textContent), ['Escolha o tipo da justificativa', 'Fonte protegida', 'Fato notório', 'Opinião', 'Entrevista gravada sob guarda']);
  form.requestSubmit(); await f.mesa.esperar(4); assert.equal(form.querySelector('.form-erro').textContent, 'Escolha o tipo da justificativa.');
  tipo.value = 'fato_notorio'; form.requestSubmit(); await f.mesa.esperar(4); assert.match(form.querySelector('.form-erro').textContent, /Falta o motivo\./); assert.equal(f.chamadas('redacao-justificar').length, 0);
  motivo.value = 'Dado público e amplamente divulgado.'; form.requestSubmit(); await f.mesa.esperar(8);
  const [c] = f.chamadas('redacao-justificar'); assert.deepEqual(c.dados.justificativa, {tipo: 'fato_notorio', motivo: 'Dado público e amplamente divulgado.'}); assert.equal(c.dados.afirmacao_id, VISAO.afirmacoes[1].id);
  const com = SEM_TIPO(); com.afirmacoes[1].justificativa = {tipo: 'fonte_protegida', motivo: 'Fonte pediu anonimato.', marca: {autor: 'Ana Lima', origem_autoria: 'conta', sequencia: 2, em_utc: '2026-11-20T15:02:00+00:00'}};
  const g = await abrir({modo: 'piloto', respostas: {'redacao-conferir': com}, capacidades: EDITOR}); const p2 = await g.conferir();
  p2.querySelectorAll('.redacao-afirmacao')[1].click(); await g.mesa.esperar(2);
  const b2 = p2.querySelector('.redacao-justificativa'); assert.match(b2.textContent, /Fonte protegida/); assert.match(b2.textContent, /Fonte pediu anonimato\./); assert.doesNotMatch(b2.textContent, /impede a versão de entrega/);
  [...b2.querySelectorAll('button')].find(b => b.textContent === 'Retirar a justificativa').click(); await g.mesa.esperar(8);
  assert.equal(g.chamadas('redacao-justificar')[0].dados.justificativa, null, 'retirar manda null');
});

test('B1 da Coruja: a justificativa de antes de o documento ser ligado, numa afirmação que já tem suporte documental, mostra só o aviso e "Retirar a justificativa"; o formulário não abre e nada se registra por troca de tipo', async () => {
  const v = SEM_TIPO(); v.afirmacoes[0].estado = 'suportada'; v.afirmacoes[0].estado_automatico = 'suportada';   // com documento ligado agora
  v.afirmacoes[0].justificativa = {tipo: 'fonte_protegida', motivo: 'Fonte pediu anonimato.', marca: {autor: 'Ana Lima', origem_autoria: 'conta', sequencia: 2, em_utc: '2026-11-20T15:02:00+00:00'}};
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': v}, capacidades: EDITOR}); const painel = await f.conferir();
  painel.querySelectorAll('.redacao-afirmacao')[0].click(); await f.mesa.esperar(2);
  const bloco = painel.querySelector('.redacao-justificativa'); assert.ok(bloco, 'a justificativa que existe continua à vista');
  assert.match(bloco.textContent, /Fonte protegida/); assert.match(bloco.textContent, /Fonte pediu anonimato\./);
  assert.match(bloco.querySelector('.redacao-justificativa-antiga').textContent, /Esta justificativa ficou de antes de o documento ser ligado: a afirmação tem suporte documental agora\. Você pode retirá-la\./);
  assert.equal(bloco.querySelector('form'), null, 'o formulário não abre'); assert.equal(bloco.querySelector('select'), null); assert.equal(bloco.querySelector('textarea'), null);
  assert.deepEqual([...bloco.querySelectorAll('button')].map(b => b.textContent), ['Retirar a justificativa']);
  assert.equal(f.chamadas('redacao-justificar').length, 0, 'abrir o painel não registra nada');
  bloco.querySelector('button').click(); await f.mesa.esperar(8);
  const [c] = f.chamadas('redacao-justificar'); assert.equal(c.dados.justificativa, null, 'só retirar'); assert.equal(c.dados.afirmacao_id, v.afirmacoes[0].id);
  // sem suporte o formulário abre, como antes; sem justificativa e com suporte, o bloco nem aparece
  const sem = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: EDITOR}); const p2 = await sem.conferir();
  p2.querySelectorAll('.redacao-afirmacao')[1].click(); await sem.mesa.esperar(2); assert.ok(p2.querySelector('.redacao-justificativa form')); assert.equal(p2.querySelector('.redacao-justificativa-antiga'), null);
  p2.querySelectorAll('.redacao-afirmacao')[0].click(); await sem.mesa.esperar(2); assert.equal(p2.querySelector('.redacao-justificativa'), null);
  const leitor = await abrir({modo: 'piloto', respostas: {'redacao-conferir': v}, capacidades: ['redacao-pendencias']}); const p3 = await leitor.conferir();
  p3.querySelectorAll('.redacao-afirmacao')[0].click(); await leitor.mesa.esperar(2);
  assert.equal(p3.querySelectorAll('.redacao-justificativa button').length, 0, 'quem não justifica só lê');
});

test('quem não é editor nem dono vê a justificativa, mas não o formulário; o repórter não justifica e o editor não classifica', async () => {
  const f = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: REPORTER});
  const painel = await f.conferir(); painel.querySelectorAll('.redacao-afirmacao')[1].click(); await f.mesa.esperar(2);
  assert.equal(painel.querySelector('.redacao-justificativa').querySelector('form'), null, 'o repórter não justifica');
  assert.ok(painel.querySelector('.redacao-enunciado-form'), 'mas classifica');
  const e = await abrir({modo: 'piloto', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: EDITOR}); const p2 = await e.conferir(); p2.querySelectorAll('.redacao-afirmacao')[1].click(); await e.mesa.esperar(2);
  assert.equal(p2.querySelector('.redacao-enunciado-form'), null, 'o editor não classifica'); assert.ok(p2.querySelector('.redacao-justificativa form'));
  const local = await abrir({modo: 'local', respostas: {'redacao-conferir': SEM_TIPO()}}); const p3 = await local.conferir(); p3.querySelector('.redacao-afirmacao').click(); await local.mesa.esperar(2);
  assert.equal(p3.querySelector('.redacao-enunciado-form'), null, 'o modo local não registra');
});

test('em inglês o tipo de enunciado, a justificativa e as mensagens saem em inglês', async () => {
  const f = await abrir({modo: 'piloto', idioma: 'en', respostas: {'redacao-conferir': SEM_TIPO()}, capacidades: [...REPORTER, ...EDITOR]});
  const painel = await f.conferir();
  assert.equal(painel.querySelector('.redacao-sem-tipo').textContent, '2 claims without a statement type');
  painel.querySelectorAll('.redacao-afirmacao')[1].click(); await f.mesa.esperar(2);
  assert.deepEqual([...painel.querySelectorAll('.redacao-tipos label')].map(l => l.textContent), ['Documented fact', 'Attributed claim', 'Reporting inference', 'Calculation', 'Opinion or analysis']);
  assert.match(painel.querySelector('.redacao-enunciado').textContent, /The statement type is missing: the dossier shows this claim as incomplete\./);
  assert.match(painel.querySelector('.redacao-justificativa').textContent, /No documentary support and no justification: this blocks the delivery version of the dossier\./);
  assert.deepEqual([...painel.querySelector('.redacao-justificativa select').options].map(o => o.textContent), ['Choose the justification type', 'Protected source', 'Common knowledge', 'Opinion', 'Recorded interview in safekeeping']);
});

test('em inglês as duas telas aparecem traduzidas', async () => {
  const f = await abrir({idioma: 'en', modo: 'piloto'});
  assert.deepEqual(f.mesa.janela.abas.map(a => a.rotulo), ['Claim review', 'Interviews and requests']);
  const painel = await f.conferir();
  painel.querySelectorAll('.redacao-afirmacao')[1].click(); await f.mesa.esperar(2);
  assert.match(painel.textContent, /Overstatement signals \(2\)/);
  assert.match(painel.textContent, /Mark as reviewed by me/); assert.match(painel.textContent, /Request a change/);
  const entrevistas = await f.montar('entrevistas');
  assert.match(entrevistas.textContent, /Interviews and requests \(1\)/);
  assert.match(entrevistas.textContent, /Access-to-information \(LAI\) request/);
});

test('todo texto de interface de redacao.js tem tradução, e o dicionário não repete chaves', () => {
  const fonte = fs.readFileSync(path.join(__dirname, '..', 'interface', 'redacao.js'), 'utf8');
  const literais = new Set([...fonte.matchAll(/\bt\('((?:[^'\\]|\\.)*)'/g)].map(m => m[1]));
  for (const bloco of fonte.matchAll(/const (?:ESTADOS|DECISOES|SINAIS|TIPOS|SITUACOES|ORIGENS) = \{([^}]*)\}/g))
    for (const m of bloco[1].matchAll(/: '([^']*)'/g)) literais.add(m[1]);
  for (const m of fonte.matchAll(/(?:rotulado|opcoes\([A-Z{][^,]*,)\s*\(?'([^']*)'/g)) literais.add(m[1]);
  for (const m of fonte.matchAll(/contagem\([^,]+,\s*'([^']*)',\s*'([^']*)'\)/g)) { literais.add(m[1]); literais.add(m[2]); }
  const mesa = criarMesa({scripts: ['i18n_en.js']});
  const textos = mesa.janela.VLADO_I18N_EN.textos;
  // os textos do dossiê (ligações no cabeçalho da nota) têm o inglês em dossie_en.js, que o i18n.js junta ao principal
  const doDossie = (() => { const c = {window: {}}; new Function('window', fs.readFileSync(path.join(__dirname, '..', 'interface', 'dossie_en.js'), 'utf8'))(c.window); return c.window.VLADO_I18N_EN_DOSSIE.textos; })();
  const ausentes = [...literais].filter(l => !(l in textos) && !(l in doDossie));
  assert.ok(literais.size > 60, `literais lidos: ${literais.size}`);
  assert.deepEqual(ausentes, []);
  const dicionario = fs.readFileSync(path.join(__dirname, '..', 'interface', 'i18n_en.js'), 'utf8');
  const chaves = [...dicionario.matchAll(/^\s+("(?:[^"\\]|\\.)*"):/gm)].map(m => m[1]);
  const repetidas = chaves.filter((c, i) => chaves.indexOf(c) !== i);
  assert.deepEqual(repetidas.filter(c => literais.has(JSON.parse(c))), [], 'nenhuma chave da fase 08 repetida');
});

test('«Preparar pergunta» e «Registrar resposta recebida» levam o foco ao primeiro campo do formulário que abrem e rolam até ele; fechar não rola', async () => {
  const f = await abrir();
  const painel = await f.montar('entrevistas');
  for (const rotulo of ['Preparar pergunta', 'Registrar resposta recebida']) {
    const botao = [...painel.querySelectorAll('button[aria-expanded]')].find(b => b.textContent === rotulo);
    const form = botao.parentElement.querySelector('form.redacao-form');
    const rolagens = []; form.scrollIntoView = opcoes => rolagens.push(opcoes);
    botao.click(); await f.mesa.esperar(2);
    assert.equal(form.hidden, false, rotulo);
    assert.equal(f.mesa.doc.activeElement, form.querySelector('select'), `${rotulo}: o foco vai ao primeiro campo`);
    assert.equal(JSON.stringify(rolagens), JSON.stringify([{block: 'nearest'}]), rotulo);
    botao.click(); await f.mesa.esperar(2);
    assert.equal(form.hidden, true);
    assert.equal(rolagens.length, 1, 'fechar não rola');
  }
});
