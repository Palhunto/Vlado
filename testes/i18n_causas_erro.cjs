'use strict';
// As frases de CAUSAS_ERRO (scripts/codex_apuracao.py) são o texto que a tela mostra quando uma execução para: a mensagem da situação da conversa
// (codex-execucao-mensagem, por t()) e o alerta de uma falha. Em inglês, cada uma só aparece em inglês se o i18n_en.js tiver a MESMA frase, letra por
// letra, como chave de `textos`. Uma causa nova no servidor sem a linha no dicionário aparecia em português no meio de uma tela em inglês, e nada reprovava.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa} = require('./dom_minimo.cjs');

// As frases são lidas do próprio Python: não há uma segunda cópia delas aqui. O que a leitura não entende fica de fora das `causas` e reprova o primeiro teste.
function causasDoServidor() {
  const fonte = fs.readFileSync(path.join(__dirname, '..', 'scripts', 'codex_apuracao.py'), 'utf8').replace(/\r\n?/g, '\n');
  const inicio = fonte.indexOf('\nCAUSAS_ERRO = {');
  assert.ok(inicio >= 0, 'CAUSAS_ERRO = { não foi achado em scripts/codex_apuracao.py');
  const bloco = fonte.slice(inicio, fonte.indexOf('\n}\n', inicio)).split('\n').filter(linha => !/^\s*#/.test(linha)).join('\n');
  const declaradas = [...bloco.matchAll(/^ {4}'([a-z_]+)':/gm)].map(m => m[1]);
  const causas = {};
  const entrada = /'([a-z_]+)':\s*\(\s*'[a-z_]+',\s*'[a-z_]+',\s*((?:(?:'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")\s*)+|None)\s*\)\s*,/g;
  for (const m of bloco.matchAll(entrada)) {
    // Literais vizinhos (a frase cortada em várias linhas): o Python os junta numa só.
    causas[m[1]] = m[2].trim() === 'None' ? null : [...m[2].matchAll(/'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"/g)].map(literal => {
      const texto = literal[1] ?? literal[2];
      if (/\\[^'"\\]/.test(texto)) throw new Error(`a leitura não trata o escape de «${m[1]}»: ${texto}`);
      return texto.replace(/\\(['"\\])/g, '$1');
    }).join('');
  }
  return {declaradas, causas};
}

function mesaEmIngles() {
  const mesa = criarMesa({idioma: 'en', armazenamento: {'vlado-idioma': 'en'}, scripts: ['i18n_en.js', 'i18n.js']});
  assert.equal(mesa.janela.I18N.idioma(), 'en', 'a mesa do teste abre em inglês');
  return mesa;
}

// O que sobra de uma frase traduzida pela metade (letras e aspas do português; o inglês do dicionário usa “ ” e ’).
const PORTUGUES = /[ãõçáàâéêíóôú«»]/i;

// Quatro frases já estavam sem tradução em 7d5de84f, antes da «poda», e seguem: numa tela em inglês elas aparecem em português onde forem mostradas.
// Ficam aqui à vista, e não escondidas: o teste reprova quando uma delas ganha tradução (tire do rol) e quando outra causa fica sem.
const JA_SEM_TRADUCAO = ['cobranca', 'limite_painel', 'recusa', 'filtro'];

test('a leitura de scripts/codex_apuracao.py acha todas as causas (sem isso o teste das traduções passaria vazio)', () => {
  const {declaradas, causas} = causasDoServidor();
  assert.ok(declaradas.length >= 20, `só ${declaradas.length} causas declaradas`);
  assert.deepEqual(Object.keys(causas), declaradas, 'uma entrada que a leitura não entende ficou de fora: ensinar causasDoServidor a lê-la');
  for (const codigo of ['autenticacao', 'max_tokens', 'tempo_etapa']) assert.equal(typeof causas[codigo], 'string', `${codigo} sem a frase lida`);
});

test('toda frase de CAUSAS_ERRO tem tradução inteira no i18n_en.js, e só as quatro já conhecidas ficam sem', () => {
  const {causas} = causasDoServidor();
  const {I18N} = mesaEmIngles().janela;
  const sem = [];
  for (const [codigo, frase] of Object.entries(causas)) {
    if (frase === null) continue;   // sem texto fixo: o servidor mostra a mensagem do próprio módulo de custo, que não é uma frase desta lista
    const ingles = I18N.t(frase);
    if (ingles === frase || PORTUGUES.test(ingles)) sem.push(codigo);
  }
  const esperado = JA_SEM_TRADUCAO.filter(codigo => codigo in causas);
  assert.deepEqual(sem.sort(), esperado.sort(),
    `sem tradução inteira no i18n_en.js: ${sem.join(', ') || '(nenhuma)'}; esperado só o rol conhecido: ${esperado.join(', ')}. `
    + 'Causa nova: ponha a frase, igual à do Python, em `textos`; uma do rol que já tem tradução: tire do JA_SEM_TRADUCAO.');
});

// A causa «poda» (lancamento/poda-aviso, 32486a4d): a API parou a etapa porque o backend não tratou o aviso da poda; a conversa fica retomável. A frase é a
// de CAUSAS_ERRO['poda'] daquele ramo, copiada aqui para o teste reprovar também antes da junção; depois dela o teste acima a lê do Python.
const PODA = 'A etapa parou por uma falha interna ao enxugar o contexto da IA (leituras antigas retiradas). '
  + 'O que já foi concluído foi preservado; use «Tentar novamente» para retomar desta etapa.';

test('a causa «poda» aparece em inglês, no mesmo molde das outras, e cita o botão pelo nome que ele tem em inglês', () => {
  const {I18N} = mesaEmIngles().janela;
  const ingles = I18N.t(PODA);
  assert.equal(ingles, 'The step stopped because of an internal failure while trimming the AI’s context (old readings removed). '
    + 'Work already completed was kept; use “Try again” to resume from this step.');
  // O botão da retomada: a frase manda usá-lo, então o nome entre aspas tem de ser o do botão.
  assert.ok(ingles.includes(`“${I18N.t('Tentar novamente')}”`), 'o nome do botão na frase difere do botão');
  assert.doesNotMatch(ingles, PORTUGUES);
});
