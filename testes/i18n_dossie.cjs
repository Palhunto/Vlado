'use strict';
// O inglês das telas do dossiê (dossie_en.js; window.VLADO_I18N_EN_DOSSIE) se junta ao dicionário principal sem sobrescrever o que ele já tem: textos e erros por código.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

function abrir(extra) {
  return criarMesa({papel: 'admin', desktop: true, idioma: 'en', scripts: ['i18n_en.js', 'i18n.js'], armazenamento: {'vlado-idioma': 'en'}, api: () => ({}),
    preparar: janela => { if (extra) janela.VLADO_I18N_EN_DOSSIE = extra; }});
}

test('textos e erros do dossiê entram no dicionário; chave que o principal já tem não é sobrescrita', async () => {
  const extra = {textos: {'Nova frase só do dossiê': 'A dossier-only sentence', 'Cancelar': 'NÃO DEVE SOBRESCREVER'}, erros: {dossie_sem_texto: 'The dossier has no text.', registro_mudou: 'NÃO DEVE SOBRESCREVER'}};
  const m = abrir(extra); await m.esperar(8);
  assert.equal(m.janela.I18N.t('Nova frase só do dossiê'), 'A dossier-only sentence');
  assert.equal(m.janela.I18N.t('Cancelar'), 'Cancel');
  assert.equal(m.janela.I18N.erro({estado: 'erro', codigo: 'dossie_sem_texto', erro: 'x'}), 'The dossier has no text.');
  assert.doesNotMatch(m.janela.I18N.erro({estado: 'erro', codigo: 'registro_mudou', erro: 'x'}), /NÃO DEVE/);
});

test('sem dossie_en.js (instalação sem as telas do dossiê) nada muda', async () => {
  const m = abrir(null); await m.esperar(8);
  assert.equal(m.janela.I18N.t('Cancelar'), 'Cancel'); assert.equal(m.janela.I18N.t('Nova frase só do dossiê'), 'Nova frase só do dossiê');
});
