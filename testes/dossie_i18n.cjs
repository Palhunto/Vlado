'use strict';
// As telas do dossiê (interface/dossie*.js) em inglês: todo t('...') literal tem a tradução (no dicionário principal ou em dossie_en.js), toda tradução do dossiê serve a um texto que
// existe, e todo código de erro do dossiê e das tarjas (scripts/erros.py) tem a frase em inglês. O i18n.js junta dossie_en.js ao dicionário principal sem sobrescrever chave.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const interfaces = path.resolve(__dirname, '..', 'interface');
const ler = (pasta, nome) => fs.readFileSync(path.join(pasta, nome), 'utf8');
function dicionario(nome, variavel) {
  const contexto = {window: {}}; vm.createContext(contexto);
  vm.runInContext(ler(interfaces, nome), contexto);
  return contexto.window[variavel];
}
const principal = dicionario('i18n_en.js', 'VLADO_I18N_EN'), dossie = dicionario('dossie_en.js', 'VLADO_I18N_EN_DOSSIE');
// mais o download da apuração inteira (apuracao_inteira.js, PROD-08), cujo inglês também mora em dossie_en.js
const modulos = fs.readdirSync(interfaces).filter(n => /^dossie_.*\.js$/.test(n) && n !== 'dossie_en.js').concat(['dossie.js', 'apuracao_inteira.js']);

// os literais de t('...') e t("...") (com escapes simples), de todos os módulos do dossiê
function literais(fonte) {
  const achados = [];
  for (const m of fonte.matchAll(/\bt\(\s*(['"])((?:\\.|(?!\1).)*)\1/g)) achados.push(m[2].replace(/\\(['"\\])/g, '$1').replace(/\\n/g, '\n'));
  // plural(n, 'um', 'varios'): os dois textos também passam por t()
  for (const m of fonte.matchAll(/\bplural\([^,]+,\s*(['"])((?:\\.|(?!\1).)*)\1\s*,\s*(['"])((?:\\.|(?!\3).)*)\3/g)) achados.push(m[2], m[4]);
  // `() => t('...')` e `{... t('...')}` já entram pela regra acima; os textos fixos de FALTAS ficam em dossie.js (por código)
  return achados;
}

test('todo t(\'...\') literal dos módulos do dossiê tem inglês', () => {
  const sem = [];
  for (const nome of modulos) for (const chave of literais(ler(interfaces, nome))) {
    if (!(chave in principal.textos) && !(chave in dossie.textos)) sem.push(`${nome}: ${chave}`);
  }
  assert.deepEqual(sem, []);
});

test('dossie_en.js não guarda tradução de texto que ninguém usa', () => {
  // (uma chave que o dicionário principal também tenha, como "Fechar", é inofensiva: o i18n.js não sobrescreve)
  const fontes = modulos.map(nome => ler(interfaces, nome));
  const orfas = Object.keys(dossie.textos).filter(chave => !fontes.some(f => f.includes(chave)) && !fontes.some(f => f.includes(chave.replace(/'/g, "\\'"))));
  assert.deepEqual(orfas, [], 'tradução sem texto');
});

test('todo código de erro do dossiê e das tarjas em scripts/erros.py tem a frase em inglês', () => {
  const erros = ler(path.resolve(__dirname, '..', 'scripts'), 'erros.py');
  const codigos = [...erros.matchAll(/\(\s*'((?:dossie|tarja|publicacao|origem|ocr|outro_lado|protecao|fontes_web|apuracao_inteira)_[a-z_]+)'/g)].map(m => m[1]);
  assert.ok(codigos.length >= 9, 'os códigos do dossiê existem');
  const faltam = codigos.filter(c => !(c in dossie.erros) && !(c in (principal.erros || {})));
  assert.deepEqual(faltam, []);
  for (const [codigo, frase] of Object.entries(dossie.erros)) assert.ok(codigos.includes(codigo), `${codigo} não é um código do servidor`), assert.ok(frase.length > 10);
});

test('as frases com variável usam os mesmos nomes nos dois idiomas', () => {
  for (const [pt, en] of Object.entries(dossie.textos)) {
    const nomes = texto => [...texto.matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort();
    assert.deepEqual(nomes(en), nomes(pt), pt);
  }
});
