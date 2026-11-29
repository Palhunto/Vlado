'use strict';
// Camada a da bateria das travas (item 13), usada por test_travas_executor.py: a resposta da IA, com link, imagem ou HTML, é mostrada pela tela da Mesa
// (interface/codex.js, no DOM mínimo dos testes) e nada nela vira elemento ativo: nem imagem, nem link, nem script, nem manipulador de evento.
// Uso: node travas_render.cjs '<json>' com {texto}. Imprime uma linha JSON com o que a tela montou. Dados sintéticos; sem rede.
const path = require('node:path');
const {criarMesa} = require('./dom_minimo.cjs');

if (!process.argv[2]) process.exit(0);
const {texto} = JSON.parse(process.argv[2]);
const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R001', geracoes: []}]};

(async () => {
  let entregues = false;
  const mesa = criarMesa({catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa', api: operacao => {
    if (operacao === 'codex-listar') return {conversas: [{id: 'chat1', titulo: 'Conversa 1', estado: 'concluido'}]};
    if (operacao === 'codex-eventos') {
      const eventos = entregues ? [] : [
        {tipo: 'escopo', dados: {caso: 'alfa', rodada: 'R001', corpus_id: 'c1'}},
        {tipo: 'resposta', dados: {item: 'm1', texto, fase: 'final_answer', rodada: 'R001', publicada: true}}];
      entregues = true;
      return {conversa: {estado: 'concluido'}, cursor: 2, eventos, acervos: {}};
    }
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    return {};
  }});
  await mesa.esperar(12);
  mesa.$('codex-conversa').value = 'chat1';
  mesa.$('codex-conversa').dispatchEvent(new mesa.janela.Event('change'));
  await mesa.esperar(12);
  const raiz = mesa.$('codex-mensagens');
  const resposta = raiz.querySelector('.codex-answer');
  const todos = resposta ? [...resposta.querySelectorAll('*')] : [];
  const proibidas = new Set(['IMG', 'A', 'SCRIPT', 'IFRAME', 'OBJECT', 'EMBED', 'FORM', 'SVG', 'LINK', 'STYLE', 'VIDEO', 'AUDIO']);
  const saida = {
    achou_a_resposta: Boolean(resposta),
    elementos_ativos: todos.filter(e => proibidas.has(e.tagName.toUpperCase())).map(e => e.tagName.toLowerCase()),
    manipuladores: todos.filter(e => [...e.attributes].some(a => /^on/i.test(a.name))).length,
    urls_em_atributos: todos.filter(e => [...e.attributes].some(a => /^(src|href|srcset|action|data|style)$/i.test(a.name) && /https?:|javascript:|url\(/i.test(a.value))).length,
    texto_mostrado: Boolean(resposta) && resposta.textContent.length > 0,
    texto: resposta ? resposta.textContent : '',  // o que a pessoa lê: o executor o compara com a resposta
    erros: mesa.erros,
  };
  console.log(JSON.stringify(saida));
})().catch(erro => { console.error(erro.stack || erro); process.exit(1); });
