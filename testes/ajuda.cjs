'use strict';
// A ajuda no contexto (interface/ajuda.js; componentes.md#primeiro-uso, "3. A ajuda no contexto"): o "?" ao lado do rótulo, o balão de até 320 px que abre com clique (não com o mouse), fecha com Esc,
// com outro clique ou fora e devolve o foco; um balão por vez; pt/en. Ligado, por ora, ao estado "Lida por OCR" e à "Versão dos documentos" em Documentos. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const DOCS = [{id: 'D001', nome_recebido: 'contrato.pdf', arquivo: 'a', sha256: 'a'.repeat(64), extracao_pdf: {paginas_pdf: 2, paginas_ocr: [1], paginas_sem_texto: [], paginas_com_erro: []}},
  {id: 'D002', nome_recebido: 'aditivo.pdf', arquivo: 'b', sha256: 'b'.repeat(64), extracao_pdf: {paginas_pdf: 1, paginas_ocr: [], paginas_sem_texto: [], paginas_com_erro: []}}];
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
function abrir(idioma = 'pt') {
  return criarMesa({papel: 'admin', desktop: true, idioma, catalogo: [ALFA], scripts: [...PILHA, 'ajuda.js'], armazenamento: {'vlado-idioma': idioma}, url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa',
    api: op => ({inventario: {caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', total_documentos: 2, documentos: DOCS, aviso_sigilo: {versao: 1, confirmado: true, confirmado_em_utc: '2026-11-28T10:00:00+00:00'}}, 'codex-listar': {conversas: []}}[op] || {})});
}
const espera = m => m.esperar(14);

test('o botão "?": nome acessível "Ajuda: {conceito}", fechado por padrão; clicar abre o balão com o texto e aria-expanded; passar o mouse não abre', async () => {
  const m = abrir(); await espera(m); const Ajuda = m.janela.Ajuda;
  const b = Ajuda.botao('ocr'); m.doc.body.append(b);
  assert.equal(b.textContent, '?'); assert.equal(b.getAttribute('aria-label'), 'Ajuda: Lida por OCR'); assert.equal(b.getAttribute('aria-expanded'), 'false');
  b.dispatchEvent(new Evento('mouseover', {bubbles: true})); assert.equal(m.doc.querySelector('.ajuda-balao'), null, 'o mouse não abre');
  b.click(); const balao = m.doc.querySelector('.ajuda-balao'); assert.ok(balao); assert.equal(b.getAttribute('aria-expanded'), 'true'); assert.equal(b.getAttribute('aria-describedby'), balao.id);
  assert.equal(texto(balao), 'O texto desta página foi reconhecido a partir da imagem, no servidor da Mesa. Pode trocar letras e números: confira no original.');
  assert.equal(balao.querySelector('a'), null, '"Saiba mais" só quando há página no guia');
  b.click(); assert.equal(m.doc.querySelector('.ajuda-balao'), null, 'outro clique no "?" fecha'); assert.equal(b.getAttribute('aria-expanded'), 'false');
  assert.equal(Ajuda.botao('nao-existe'), null); assert.deepEqual(m.erros, []);
});

test('Esc fecha e devolve o foco ao "?"; clicar fora fecha; um balão por vez', async () => {
  const m = abrir(); await espera(m); const Ajuda = m.janela.Ajuda;
  const a = Ajuda.botao('ocr'), b = Ajuda.botao('suporte'); m.doc.body.append(a, b);
  a.click(); b.click(); assert.equal(m.doc.querySelectorAll('.ajuda-balao').length, 1, 'um por vez'); assert.equal(a.getAttribute('aria-expanded'), 'false'); assert.equal(b.getAttribute('aria-expanded'), 'true');
  m.doc.dispatchEvent(new Evento('keydown', {key: 'Escape', bubbles: true, cancelable: true})); assert.equal(m.doc.querySelector('.ajuda-balao'), null); assert.equal(m.doc.activeElement, b, 'o foco volta ao "?"');
  a.click(); m.doc.body.dispatchEvent(new Evento('click', {bubbles: true})); assert.equal(m.doc.querySelector('.ajuda-balao'), null, 'clicar fora fecha');
});

test('os oito conceitos do desenho têm texto; em inglês o rótulo e o texto saem em inglês', async () => {
  const m = abrir('en'); await espera(m); const Ajuda = m.janela.Ajuda;
  assert.deepEqual([...Ajuda.conceitos].sort(), ['analise', 'conferido', 'natureza', 'ocr', 'revisao_ia', 'sinais', 'suporte', 'versao']);
  const b = Ajuda.botao('revisao_ia'); m.doc.body.append(b); assert.equal(b.getAttribute('aria-label'), 'Help: AI review');
  b.click(); assert.equal(texto(m.doc.querySelector('.ajuda-balao')), 'A second AI stage checks whether each finding is backed by the documents. It is neither human nor independent review.');
  for (const chave of Ajuda.conceitos) { const x = Ajuda.botao(chave); m.doc.body.append(x); x.click(); assert.doesNotMatch(texto(m.doc.querySelector('.ajuda-balao')), /[ãçõ]|ção/, chave); x.click(); }
});

test('em Documentos: o "?" aparece ao lado de "Lida por OCR" só nos documentos lidos por OCR, e na "Versão dos documentos" dos detalhes técnicos', async () => {
  const m = abrir(); await espera(m); await new Promise(r => setTimeout(r, 40)); await espera(m);
  const alvo = m.doc.createElement('div'); m.doc.body.append(alvo); m.janela.Documentos.lista(alvo, {caso_id: 'alfa', titulo: 'Pauta Alfa', corpus_id: 'c1', documentos: structuredClone(DOCS)});
  const linhas = [...alvo.querySelectorAll('tbody tr')]; assert.equal(linhas.length, 2);
  assert.equal(linhas[0].querySelector('.docs-leitura .ajuda-botao').getAttribute('aria-label'), 'Ajuda: Lida por OCR'); assert.equal(linhas[1].querySelector('.docs-leitura .ajuda-botao'), null);
  assert.ok(linhas[0].querySelector('.docs-tecnicos dt .ajuda-botao'), 'versão dos documentos'); assert.equal(linhas[0].querySelector('.docs-tecnicos dt .ajuda-botao').getAttribute('aria-label'), 'Ajuda: Versão dos documentos');
  assert.equal(linhas[0].querySelectorAll('.docs-tecnicos .ajuda-botao').length, 1, 'só no rótulo da versão');
});
