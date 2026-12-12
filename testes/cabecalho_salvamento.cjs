'use strict';
// O aviso do rascunho no cabeçalho abaixo de 1536 px: fora da linha (o seletor «Apuração» não disputa largura com ele), pendurado sob o cabeçalho, sem mudar a altura dele.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const css = fs.readFileSync(path.join(__dirname, '..', 'interface', 'style.css'), 'utf8').replace(/\r\n/g, '\n');

test('abaixo de 1536 px o aviso do rascunho sai da linha do cabeçalho e vira faixa sob ele; de 1536 para cima fica na linha', () => {
  const bloco = /@media \(max-width:1535px\) \{\n {2}\.app-header \.save-indicator\{([^}]*)\}\n\}/.exec(css);
  assert.ok(bloco);
  for (const regra of ['position:absolute', 'top:100%', 'left:0', 'right:0', 'background:inherit', 'padding:var(--espaco-1) var(--espaco-8)']) assert.ok(bloco[1].split(';').includes(regra), regra);
});

test('de 1536 a 1855 px só as frases de falha viram a mesma faixa; «salvando» e «salvo» seguem na linha', () => {
  const todos = /@media \(max-width:1535px\) \{\n {2}\.app-header \.save-indicator\{([^}]*)\}\n\}/.exec(css);
  const falhas = /@media \(min-width:1536px\) and \(max-width:1855px\) \{\n {2}\.app-header \.save-indicator:is\(([^)]*)\)\{([^}]*)\}\n\}/.exec(css);
  assert.ok(falhas);
  assert.equal(falhas[1], ['sem_rede', 'erro', 'sem_chave', 'decidir'].map(t => `[data-tipo=${t}]`).join(','));
  assert.equal(falhas[2], todos[1], 'a faixa é a mesma');
});

test('no celular a faixa segue a margem do cabeçalho de lá, e a rolagem até um campo conta com ela', () => {
  const bloco = /@media \(max-width:719px\) \{\n {2}\.app-header \.save-indicator\{padding-inline:18px\}\n {2}html:has\(#mesa-salvamento:not\(\[hidden\]\)\)\{([^}]*)\}\n\}/.exec(css);
  assert.ok(bloco);
  assert.equal(bloco[1], 'scroll-padding-top:calc(var(--faixa-ambiente) + 112px)');
});

test('o aviso continua com texto (a marca só reforça) e entra na linha antes da versão dos documentos', () => {
  assert.equal(css.split('position:absolute;top:100%;left:0;right:0;justify-content:flex-end').length, 3, 'duas regras de posição: a de todos os estados e a das falhas');
  assert.doesNotMatch(css, /\.save-indicator[^{]*\{[^}]*(font-size:0|display:none|clip-path)/);
  const modulo = fs.readFileSync(path.join(__dirname, '..', 'interface', 'indicador_salvamento.js'), 'utf8');
  assert.ok(modulo.includes("cabecalho?.querySelector('.header-note')") && modulo.includes('nota.before(indicador)'));
});
