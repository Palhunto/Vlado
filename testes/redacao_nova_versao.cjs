'use strict';
// A nova versão do texto (PROD-02; interface/redacao.js; contrato do Prumo, CONTRATO_PRODUTO_ONDA4): só quem grava versão nova (o dono e o repórter) vê "Nova versão do texto"; o texto parte do atual;
// "Revisar o que muda" chama a prévia (redacao-nova-versao-previa, sem gravar) e mostra reabertas, removidas e novas; se a versão apaga a revisão humana de alguma afirmação, só a confirmação
// da pessoa manda confirmar_reabertura; reabertura_pendente mostra a lista de novo. O rascunho tem o anterior_sha256 em que começou. Servidor simulado pelo contrato. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const SHA = 'b'.repeat(64);
const VISAO = {caso: 'alfa', id: 'C' + 'a'.repeat(32), sha256: SHA, titulo: 'Reportagem sintética', texto: 'A fonte declara valor 12. O valor é 14.', versao: 1,
  resumo: {total: 2, por_estado: {sem_suporte: 0, suporte_parcial: 0, suportada: 2, revisada_por_humano: 1}, com_sinais: 0, reabertas: 0}, versoes: [], aviso: 'Sinais.',
  afirmacoes: [{id: 'F' + '1'.repeat(32), texto: 'A fonte declara valor 12.', inicio: 0, fim: 25, estado: 'suportada', estado_automatico: 'suportada', sinais: [], reaberta: false, revisao_humana: null, evidencias: []},
    {id: 'F' + '2'.repeat(32), texto: 'O valor é 14.', inicio: 26, fim: 39, estado: 'revisada_por_humano', estado_automatico: 'suportada', sinais: [], reaberta: false,
     revisao_humana: {decisao: 'conferida_no_original', por: 'Ana', em_utc: '2026-11-27T12:00:00+00:00', observacao: ''}, evidencias: []}]};
const NOVA = {...structuredClone(VISAO), versao: 2, sha256: 'c'.repeat(64)};
const PREVIA = {caso: 'alfa', id: VISAO.id, versao_atual: 1, versao_nova: 2, texto_mudou: true, precisa_confirmar: true, confirmar_reabertura: 2, revisoes_afetadas: 2,
  ficam: [{identificador: 'A1', frase: 'A fonte declara valor 12.'}],
  reabertas: [{identificador: 'A2', frase_anterior: 'O valor é 14.', frase_nova: 'O valor é 15.', perde_a_revisao: {decisao: 'conferida_no_original', por: 'Ana', em_utc: '2026-11-27T12:00:00+00:00', observacao: ''}, vinculos_que_seguem: 2, pedido_de_ajuste_aberto: true}],
  removidas: [{identificador: 'A3', frase: 'Frase que sai.', perde_a_revisao: {decisao: 'precisa_de_ajuste', por: 'Bia', em_utc: '2026-11-27T12:00:00+00:00', observacao: ''}, pedido_de_ajuste_aberto: false}],
  novas: [{frase: 'Frase que entra.'}]};
const SEM_REVISAO = {...structuredClone(PREVIA), precisa_confirmar: false, confirmar_reabertura: 0, revisoes_afetadas: 0, reabertas: [], removidas: [], novas: [{frase: 'Frase que entra.'}]};
const REPORTER = ['redacao-criar', 'redacao-nova-versao', 'redacao-classificar', 'redacao-vincular'], EDITOR = ['redacao-revisar', 'redacao-justificar'];

function quadrosFalso(janela, capacidades) {
  const doc = janela.document, abas = [];
  const el = (tag, texto, classe) => { const n = doc.createElement(tag); if (texto !== undefined) n.textContent = texto; if (classe) n.className = classe; return n; };
  janela.Quadros = {
    t: (texto, vars) => janela.I18N ? janela.I18N.t(texto, vars) : texto,
    dado: (tag, texto, classe) => { const n = el(tag, texto, classe); n.setAttribute('translate', 'no'); return n; },
    botao: (rotulo, classe = 'secondary') => { const b = el('button', rotulo, classe); b.type = 'button'; return b; },
    estado: (alvo, tipo, texto) => { const p = el('p', texto, 'quadro-estado'); p.dataset.estado = tipo; alvo.replaceChildren(p); return p; },
    evidencia: (_, v, tag = 'li') => el(tag, v.evidencia?.trecho || 'indisponível', 'quadro-evidencia'),
    quadro: (chave, carregar) => async (painel, caso) => { await carregar(painel, caso, () => true); },
    registrarAba: registro => abas.push(registro), capaz: op => capacidades.includes(op),
  };
  janela.abas = abas;
}
async function abrir({capacidades = REPORTER, idioma = 'pt', modo = 'piloto', previa = PREVIA, gravar = null, rascunhos = false} = {}) {
  const api = async (op, dados) => {
    if (op === 'redacao-listar') return {caso: 'alfa', textos: [{id: VISAO.id, titulo: VISAO.titulo, versao: 1, resumo: VISAO.resumo}], divergentes: []};
    if (op === 'redacao-conferir') return structuredClone(VISAO);
    if (op === 'redacao-nova-versao-previa') return typeof previa === 'function' ? previa(dados) : structuredClone(previa);
    if (op === 'redacao-nova-versao') { if (gravar) return gravar(dados); return structuredClone(NOVA); }
    return {};
  };
  const mesa = criarMesa({modo, desktop: true, idioma, api, armazenamento: {'vlado-idioma': idioma}, scripts: ['i18n_en.js', 'i18n.js', 'leitura.js', 'app.js', 'redacao.js'],
    preparar: janela => {
      quadrosFalso(janela, capacidades);
      if (rascunhos) { janela.registrosDeRascunho = []; janela.Rascunhos = {registrar: opcoes => { const c = {abrir() {}, concluir() { janela.registrosDeRascunho.push('concluir'); }, soltar() { janela.registrosDeRascunho.push('soltar'); }}; janela.registrosDeRascunho.opcoes = opcoes; return c; }}; }
    }});
  await mesa.esperar(8);
  const painel = mesa.doc.createElement('div'); mesa.doc.body.append(painel);
  await mesa.janela.abas.find(a => a.id === 'redacao').carregar(painel, 'alfa'); await mesa.esperar(4);
  painel.querySelector('.redacao-textos button').click(); await mesa.esperar(8);
  return {mesa, painel, chamadas: op => mesa.chamadas.filter(c => c.operacao === op)};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const botao = (raiz, rotulo) => [...raiz.querySelectorAll('button')].find(b => texto(b) === rotulo);
const espera = async f => { await new Promise(r => setTimeout(r, 15)); await f.mesa.esperar(8); };

test('só quem grava versão nova vê "Nova versão do texto": o repórter vê; o editor e o leitor não (a prévia e a gravação lhes dão 403)', async () => {
  const f = await abrir(); assert.ok(botao(f.painel, 'Nova versão do texto'));
  const editor = await abrir({capacidades: EDITOR}); assert.equal(botao(editor.painel, 'Nova versão do texto'), undefined);
  const leitor = await abrir({capacidades: []}); assert.equal(botao(leitor.painel, 'Nova versão do texto'), undefined);
  assert.deepEqual([f.mesa.erros, editor.mesa.erros, leitor.mesa.erros], [[], [], []]);
});

test('o texto parte da versão atual; a prévia mostra reabertas, removidas e novas, a perda da revisão e o pedido de ajuste, SEM gravar; confirmar manda confirmar_reabertura igual a revisoes_afetadas', async () => {
  const f = await abrir(); botao(f.painel, 'Nova versão do texto').click(); await espera(f);
  const area = f.painel.querySelector('textarea'); assert.equal(area.value, VISAO.texto); assert.equal(f.painel.querySelector('input').value, VISAO.titulo);
  area.value = 'A fonte declara valor 12. O valor é 15. Frase que entra.';
  botao(f.painel, 'Revisar o que muda').click(); await espera(f);
  const previa = f.chamadas('redacao-nova-versao-previa'); assert.equal(previa.length, 1); assert.deepEqual([previa[0].dados.caso, previa[0].dados.id, previa[0].dados.texto], ['alfa', VISAO.id, area.value]);
  assert.equal(f.chamadas('redacao-nova-versao').length, 0, 'a prévia não grava');
  const caixa = f.painel.querySelector('.redacao-previa'); const t = texto(caixa);
  assert.match(t, /Versão 1 → versão 2: 1 ficam, 1 reabertas, 1 novas, 1 removidas\./);
  assert.match(t, /Reabertas \(1\)/); assert.match(t, /“O valor é 14\.” → “O valor é 15\.”/); assert.match(t, /Perde a revisão humana: Conferida no original, de Ana/); assert.match(t, /2 vínculos seguem\./);
  assert.match(t, /! Há um pedido de ajuste aberto nesta afirmação\./); assert.match(t, /Removidas \(1\)/); assert.match(t, /“Frase que sai\.”/); assert.match(t, /Perde a revisão humana: Precisa de ajuste, de Bia/);
  assert.match(t, /Novas \(1\)/); assert.match(t, /“Frase que entra\.”/);
  assert.match(t, /Esta versão apaga a revisão humana de 2 afirmações\. Confirme para continuar\./);
  const confirmar = botao(caixa, 'Confirmar e enviar a nova versão'); assert.ok(confirmar, 'o botão pede a confirmação'); assert.equal(botao(caixa, 'Enviar a nova versão'), undefined);
  confirmar.click(); await espera(f);
  const g = f.chamadas('redacao-nova-versao'); assert.equal(g.length, 1);
  assert.equal(g[0].dados.confirmar_reabertura, 2); assert.equal(g[0].dados.anterior_sha256, SHA); assert.equal(g[0].dados.texto, area.value); assert.equal('titulo' in g[0].dados, false, 'título igual não vai');
  assert.match(g[0].dados.requisicao_id, /^[0-9a-f]{32}$/);
  assert.match(texto(f.painel), /Versão 2|v2|versão 2/i); assert.deepEqual(f.mesa.erros, []);
});

test('sem revisão a perder: "Enviar a nova versão" não manda confirmar_reabertura; só o título mudou é dito; "Voltar a editar" não grava e volta ao texto', async () => {
  const f = await abrir({previa: SEM_REVISAO}); botao(f.painel, 'Nova versão do texto').click(); await espera(f);
  f.painel.querySelector('textarea').value = 'Texto novo.'; botao(f.painel, 'Revisar o que muda').click(); await espera(f);
  assert.doesNotMatch(texto(f.painel.querySelector('.redacao-previa')), /apaga a revisão/);
  botao(f.painel, 'Voltar a editar').click(); await espera(f); assert.equal(f.painel.querySelector('.redacao-previa'), null); assert.equal(f.chamadas('redacao-nova-versao').length, 0);
  botao(f.painel, 'Revisar o que muda').click(); await espera(f); botao(f.painel, 'Enviar a nova versão').click(); await espera(f);
  const g = f.chamadas('redacao-nova-versao'); assert.equal(g.length, 1); assert.equal('confirmar_reabertura' in g[0].dados, false);
  const titulo = await abrir({previa: {...SEM_REVISAO, texto_mudou: false, novas: [], ficam: []}}); botao(titulo.painel, 'Nova versão do texto').click(); await espera(titulo);
  titulo.painel.querySelector('input').value = 'Outro título'; botao(titulo.painel, 'Revisar o que muda').click(); await espera(titulo);
  assert.match(texto(titulo.painel.querySelector('.redacao-previa')), /Só o título mudou: nenhuma afirmação é afetada\./);
});

test('reabertura_pendente (a revisão mudou no meio do caminho): a mensagem do servidor e a prévia de novo, com o número novo, e nada foi gravado', async () => {
  let previas = 0;
  const f = await abrir({previa: () => (++previas === 1 ? structuredClone(SEM_REVISAO) : {...structuredClone(PREVIA), revisoes_afetadas: 3, confirmar_reabertura: 3}),
    gravar: () => { throw Object.assign(new Error('Reabertura pendente: esta versão apaga a revisão de 3 afirmação(ões). Nada foi gravado.'), {result: {estado: 'erro', codigo: 'reabertura_pendente', parametros: {afetadas: 3}, erro: 'Reabertura pendente: esta versão apaga a revisão de 3 afirmação(ões). Nada foi gravado.'}}); }});
  botao(f.painel, 'Nova versão do texto').click(); await espera(f); f.painel.querySelector('textarea').value = 'Texto novo.';
  botao(f.painel, 'Revisar o que muda').click(); await espera(f); botao(f.painel, 'Enviar a nova versão').click(); await espera(f); await espera(f);
  assert.equal(previas, 2, 'a prévia foi chamada de novo');
  assert.match(texto(f.painel), /Reabertura pendente: esta versão apaga a revisão de 3 afirmação\(ões\)\. Nada foi gravado\./);
  const visivel = [...f.painel.querySelectorAll('[role=alert]')].filter(n => !n.hidden).map(texto).join(' '); assert.match(visivel, /Reabertura pendente/, 'a mensagem fica visível, não só no texto');
  assert.match(texto(f.painel.querySelector('.redacao-previa')), /apaga a revisão humana de 3 afirmações/);
  botao(f.painel, 'Confirmar e enviar a nova versão').click(); await espera(f); assert.equal(f.chamadas('redacao-nova-versao').at(-1).dados.confirmar_reabertura, 3);
});

test('modo local pede "Seu nome"; o rascunho usa a tela redacao-texto/<id> com o anterior_sha256 em que começou, e avisa se o texto mudou desde então', async () => {
  const f = await abrir({modo: 'local', rascunhos: true}); botao(f.painel, 'Nova versão do texto').click(); await espera(f);
  assert.ok([...f.painel.querySelectorAll('label')].some(l => /Seu nome/.test(texto(l))), 'nome obrigatório sem conta');
  botao(f.painel, 'Revisar o que muda').click(); await espera(f); assert.match(texto(f.painel), /Escreva o seu nome\./); assert.equal(f.chamadas('redacao-nova-versao-previa').length, 0);
  const op = f.mesa.janela.registrosDeRascunho.opcoes; assert.equal(JSON.stringify(op.alvo()), JSON.stringify({caso: 'alfa', tela: `redacao-texto/${VISAO.id}`}));
  assert.equal(op.ler().anterior_sha256, SHA); assert.equal(op.ler().texto, VISAO.texto);
  op.aplicar({anterior_sha256: 'f'.repeat(64), texto: 'Rascunho antigo.', titulo: 'T'});
  assert.match(texto(f.painel), /O texto mudou desde o seu rascunho\. Confira a versão atual antes de enviar\./); assert.equal(f.painel.querySelector('textarea').value, 'Rascunho antigo.');
});

test('em inglês: o botão, a prévia, a confirmação e a mensagem de reabertura_pendente por código', async () => {
  const f = await abrir({idioma: 'en'}); botao(f.painel, 'New version of the text').click(); await espera(f);
  botao(f.painel, 'Review what changes').click(); await espera(f); const t = texto(f.painel.querySelector('.redacao-previa'));
  assert.match(t, /^What changes with this versionVersion 1 → version 2: 1 stay, 1 reopened, 1 new, 1 removed\./); assert.match(t, /Loses the human review: Checked against the original, by Ana/);
  assert.match(t, /2 links stay\./); assert.match(t, /! There is an open change request on this claim\./); assert.match(t, /This version erases the human review of 2 claims\. Confirm to continue\./);
  assert.ok(botao(f.painel, 'Confirm and send the new version')); assert.doesNotMatch(t, /Reabertas|Removidas|vínculos|Perde a revisão|Esta versão/);
  const corpo = {estado: 'erro', codigo: 'reabertura_pendente', parametros: {afetadas: 3}, erro: 'Reabertura pendente: esta versão apaga a revisão de 3 afirmação(ões). Confirme enviando confirmar_reabertura = 3. Nada foi gravado.'};
  assert.equal(f.mesa.janela.I18N.erro(corpo), 'Reopening pending: this version erases the review of 3 claim(s). Confirm it before sending. Nothing was saved.');
});
