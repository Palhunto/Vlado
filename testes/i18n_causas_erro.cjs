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

test('a leitura de scripts/codex_apuracao.py acha todas as causas (sem isso o teste das traduções passaria vazio)', () => {
  const {declaradas, causas} = causasDoServidor();
  assert.ok(declaradas.length >= 20, `só ${declaradas.length} causas declaradas`);
  assert.deepEqual(Object.keys(causas), declaradas, 'uma entrada que a leitura não entende ficou de fora: ensinar causasDoServidor a lê-la');
  for (const codigo of ['autenticacao', 'max_tokens', 'tempo_etapa']) assert.equal(typeof causas[codigo], 'string', `${codigo} sem a frase lida`);
});

test('toda frase de CAUSAS_ERRO tem tradução inteira no i18n_en.js', () => {
  const {causas} = causasDoServidor();
  const {I18N} = mesaEmIngles().janela;
  const sem = [];
  for (const [codigo, frase] of Object.entries(causas)) {
    if (frase === null) continue;   // sem texto fixo: o servidor mostra a mensagem do próprio módulo de custo, que não é uma frase desta lista
    const ingles = I18N.t(frase);
    if (ingles === frase || PORTUGUES.test(ingles)) sem.push(codigo);
  }
  assert.deepEqual(sem, [], `causas sem tradução inteira no i18n_en.js: ${sem.join(', ')}. Ponha a frase, igual à do Python, como chave de \`textos\`.`);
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

// As quatro frases que estavam sem tradução em 7d5de84f, antes da «poda» (cobranca, limite_painel, recusa e filtro; decisão do Maestro, 19/12): o inglês de cada uma, e os nomes que ela cita conferidos contra o
// inglês que a tela já tem, e não contra a memória de quem traduziu:
//   - «a Mesa» é «Vlado»: a dica da mesma tela de cobrança, «Avise quem administra a Mesa; …», diz «Tell whoever administers Vlado; …» (o dicionário erros diz «the Mesa» na ia_cobranca; a tela é a que vale);
//   - a metade da cobranca antes do «;» é, palavra por palavra, a da ia_cobranca (o mesmo aviso, em outra camada);
//   - «recusou responder» e «as etapas concluídas estão guardadas na análise» são as da tela de recusa («declined to answer», «completed stages … saved in the analysis»), e como essa tela fala em «stage N of M»
//     («Stopped at stage 4 of 6: the provider declined»), a etapa é «stage» nestas duas; as outras causas, da retomada («Resumed at step 3 of 6»), dizem «step».
const QUATRO = {
  cobranca: 'The AI provider account is out of credit or has reached its spending cap. Trying again will not help until billing is fixed on the provider’s account; tell whoever administers Vlado. '
    + 'Work already completed was kept.',
  limite_painel: 'The spending limit set in the AI provider’s panel was reached. Trying again will not help until whoever administers the provider’s account raises the limit in the panel or the month turns; '
    + 'tell whoever administers Vlado. Work already completed was kept.',
  recusa: 'The AI provider declined to answer at this stage. The question and the completed stages are saved in the analysis.',
  filtro: 'The AI provider’s content filter stopped the answer at this stage. The question and the completed stages are saved in the analysis.',
};

test('as quatro frases que estavam sem tradução aparecem em inglês, com os nomes que a tela já usa', () => {
  const {causas} = causasDoServidor();
  const mesa = mesaEmIngles();
  const {I18N, VLADO_I18N_EN: dicionario} = mesa.janela;
  for (const [codigo, esperado] of Object.entries(QUATRO)) assert.equal(I18N.t(causas[codigo]), esperado, codigo);

  // «a Mesa»: o mesmo nome da dica da tela de cobrança.
  const dica = I18N.t('Avise quem administra a Mesa; o que já foi concluído foi preservado.');
  assert.match(dica, /whoever administers Vlado/, 'a dica da tela de cobrança mudou o nome da Mesa: acertar as duas frases de cobrança');
  for (const codigo of ['cobranca', 'limite_painel']) assert.match(I18N.t(causas[codigo]), /whoever administers Vlado/, codigo);

  // A cobranca antes do «;» é a ia_cobranca, palavra por palavra.
  const antesDoPontoEVirgula = dicionario.erros.ia_cobranca.split('; ')[0] + '; ';
  assert.ok(I18N.t(causas.cobranca).startsWith(antesDoPontoEVirgula), 'a cobranca e a ia_cobranca divergem antes do «;»');

  // recusa e filtro: o título e a frase da tela de recusa, e a mesma palavra para a etapa que a linha de custo dela.
  const titulo = I18N.t('O provedor de IA recusou responder');
  const guardada = I18N.t('A pergunta e as etapas concluídas estão guardadas na análise.');
  assert.ok(I18N.t(causas.recusa).startsWith(titulo), 'a recusa não começa pelo título da tela de recusa');
  for (const codigo of ['recusa', 'filtro']) {
    const ingles = I18N.t(causas[codigo]);
    assert.ok(ingles.endsWith(guardada), `${codigo}: a segunda frase difere da tela de recusa`);
    assert.match(ingles, /at this stage/, codigo);
    assert.doesNotMatch(ingles, /\bsteps?\b/, `${codigo}: a tela de recusa diz «stage», não «step»`);
  }
  assert.match(I18N.t('Parou na etapa {n} de {m}: o provedor recusou · {valor} até aqui'), /stage \{n\} of \{m\}/, 'a linha de custo da recusa deixou de dizer «stage»');
  assert.match(I18N.t('Filtro de conteúdo do provedor'), /content filter/i);
  assert.match(I18N.t(causas.filtro), /content filter/);
});
