'use strict';
// As frases de CAUSAS_ERRO (scripts/codex_apuracao.py) são o texto que a tela mostra quando uma execução para: a mensagem da situação da conversa
// (codex-execucao-mensagem, por t()) e o alerta de uma falha. Em inglês, cada uma só aparece em inglês se o i18n_en.js tiver a MESMA frase, letra por
// letra, como chave de `textos`. Uma causa nova no servidor sem a linha no dicionário aparecia em português no meio de uma tela em inglês, e nada reprovava.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa} = require('./dom_minimo.cjs');

function lerPython(arquivo) {
  return fs.readFileSync(path.join(__dirname, '..', 'scripts', arquivo), 'utf8').replace(/\r\n?/g, '\n');
}

// Os literais de texto do Python, um ao lado do outro («'a' 'b'»), são um só: o Python os junta, e a leitura também.
const LITERAL = String.raw`'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"`;
function juntar(literais, quem) {
  return [...literais.matchAll(new RegExp(LITERAL, 'g'))].map(literal => {
    const texto = literal[0].slice(1, -1);
    if (/\\[^'"\\]/.test(texto)) throw new Error(`a leitura não trata o escape de «${quem}»: ${texto}`);
    return texto.replace(/\\(['"\\])/g, '$1');
  }).join('');
}

// Uma constante de texto do Python («NOME = 'a' 'b'» ou «NOME = ('a'\n 'b')»); null se o arquivo não a tem.
function constanteDoPython(arquivo, nome) {
  const achada = new RegExp(String.raw`\n${nome} = \(?\s*((?:(?:${LITERAL})\s*)+)`).exec(lerPython(arquivo));
  return achada ? juntar(achada[1], nome) : null;
}

// As frases são lidas do próprio Python: não há uma segunda cópia delas aqui. O que a leitura não entende fica de fora das `causas` e reprova o primeiro teste.
// `declaradas` conta toda chave de primeiro nível, seja qual for o código (algarismo, hífen) e a aspa (simples ou dupla): com a regra estreita de `entrada` (só «[a-z_]» entre aspas simples),
// uma causa «limite_5h» ou «"outra-causa"» ficava fora das duas listas e o teste passava sem vê-la.
function causasDoServidor(fonte = lerPython('codex_apuracao.py')) {
  const inicio = fonte.indexOf('\nCAUSAS_ERRO = {');
  assert.ok(inicio >= 0, 'CAUSAS_ERRO = { não foi achado em scripts/codex_apuracao.py');
  const bloco = fonte.slice(inicio, fonte.indexOf('\n}\n', inicio)).split('\n').filter(linha => !/^\s*#/.test(linha)).join('\n');
  const declaradas = [...bloco.matchAll(/^ {4}['"]([^'"\n]+)['"]\s*:/gm)].map(m => m[1]);
  const causas = {};
  const entrada = new RegExp(String.raw`['"]([\w-]+)['"]:\s*\(\s*['"][\w-]+['"],\s*['"][\w-]+['"],\s*((?:(?:${LITERAL})\s*)+|None)\s*\)\s*,`, 'g');
  for (const m of bloco.matchAll(entrada)) causas[m[1]] = m[2].trim() === 'None' ? null : juntar(m[2], m[1]);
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

  // O mesmo aviso nas duas camadas: o código da rota (erros.ia_limite_painel, uma das falhas do provedor que o erros_en.cjs cobre) e a frase da conversa dizem a mesma coisa, em inglês.
  assert.equal(dicionario.erros.ia_limite_painel, I18N.t(causas.limite_painel), 'ia_limite_painel e a frase de limite_painel divergem');
});

// N1 da Coruja (19/12): a leitura só via código «[a-z_]» entre aspas simples, e `declaradas` tinha a mesma regra estreita, então uma causa «limite_5h» ou «"outra-causa"» não aparecia em lista nenhuma e
// o teste das traduções passava sem vê-la. Aqui a leitura é provada sobre um bloco escrito à mão, sem depender do Python do momento.
test('a leitura enxerga a causa com algarismo, hífen ou aspas duplas no código, e a entrada que não entende fica declarada e não lida', () => {
  const fonte = ['', 'CAUSAS_ERRO = {',
    "    'limite_5h': ('sem_cota', 'limite_5h', 'Frase de um código com algarismo.'),",
    '    "outra-causa": ("erro", "outra-causa", "Frase com aspas duplas e hífen."),',
    "    'em_pedacos': ('erro', 'em_pedacos', 'Primeiro pedaço, '",
    "                   'segundo pedaço.'),",
    "    'sem_frase': ('erro', 'sem_frase', None),",
    "    'ilegivel_2': ('erro', 'ilegivel_2', FRASE_DE_OUTRO_LUGAR),",
    '}', ''].join('\n');
  const {declaradas, causas} = causasDoServidor(fonte);
  assert.deepEqual(declaradas, ['limite_5h', 'outra-causa', 'em_pedacos', 'sem_frase', 'ilegivel_2']);
  assert.deepEqual(causas, {limite_5h: 'Frase de um código com algarismo.', 'outra-causa': 'Frase com aspas duplas e hífen.', em_pedacos: 'Primeiro pedaço, segundo pedaço.', sem_frase: null});
  // A última não tem uma frase que a leitura entenda: fica declarada e não lida, e o primeiro teste deste arquivo a acusa.
  assert.notDeepEqual(Object.keys(causas), declaradas);
});

// N3 (a): o alerta do topo (codex.js, fail) mostra o texto do evento de erro. Para o convidado, scripts/codex_apuracao.registrar_falha escreve a frase de CAUSAS_ERRO (a FALHA_INTERNA, quando o código não é
// conhecido) seguida de « (ref. 1a2b3c4d)», e a referência muda a cada falha: nenhuma chave de `textos` casa a frase inteira, e o alerta ficava em português numa tela em inglês. A regra da referência do
// i18n.js (COM_REFERENCIA) traduz a frase e conserva a referência. As oito causas sem frase fixa (a mensagem é a do módulo de custo, que não é uma frase desta lista) não entram neste teste.
const REFERENCIA = '1a2b3c4d';

test('o alerta do convidado, «frase (ref. …)», aparece em inglês para cada causa com frase e para a falha interna', () => {
  const {causas} = causasDoServidor();
  const mesa = mesaEmIngles();
  const {I18N} = mesa.janela;
  const alerta = mesa.$('codex-erro');   // o elemento da página em que codex.js (fail) escreve a mensagem do evento de erro
  const falhaInterna = constanteDoPython('codex_apuracao.py', 'FALHA_INTERNA');
  assert.ok(falhaInterna, 'FALHA_INTERNA não foi lida de scripts/codex_apuracao.py');
  const frases = {...Object.fromEntries(Object.entries(causas).filter(([, frase]) => frase !== null)), falha_interna: falhaInterna};
  assert.ok(Object.keys(frases).length >= 16, `só ${Object.keys(frases).length} frases lidas`);
  const sem = [];
  for (const [codigo, frase] of Object.entries(frases)) {
    const lida = `${frase} (ref. ${REFERENCIA})`;
    alerta.textContent = lida;
    I18N.aplicar(alerta);   // o que o observador do navegador faz com o texto que fail() escreve (o DOM do teste não o tem)
    if (alerta.textContent === lida || alerta.textContent !== `${I18N.t(frase)} (ref. ${REFERENCIA})` || PORTUGUES.test(alerta.textContent)) sem.push(codigo);
  }
  assert.deepEqual(sem, [], `alerta do convidado sem tradução inteira: ${sem.join(', ')}. A frase tem de ter a sua chave em \`textos\`, e a referência segue como veio.`);
});

test('o servidor ainda escreve a falha do convidado como «frase (ref. 8 hexadecimais)», que é o que a regra da referência do i18n.js separa', () => {
  const fonte = lerPython('codex_apuracao.py');
  // Os dois lugares em que o convidado recebe uma referência: a frase da causa (registrar_falha) e a falha interna de um evento sem `publica` (evento_para_convidado).
  assert.match(fonte, /'publica': f'\{[^}\n]*\} \(ref\. \{ref\}\)'/, 'registrar_falha deixou de pôr « (ref. …)» ao fim da frase do convidado: a regra COM_REFERENCIA do i18n.js tem de acompanhar');
  assert.match(fonte, /sufixo = f' \(ref\. \{ref\}\)' if .*\[0-9a-f\]\{8\}/, 'evento_para_convidado deixou de pôr « (ref. 8 hexadecimais)» na falha interna: a regra COM_REFERENCIA do i18n.js tem de acompanhar');
  assert.match(fonte, /ref = secrets\.token_hex\(4\)/, 'a referência deixou de ter 8 hexadecimais: a regra COM_REFERENCIA do i18n.js tem de acompanhar');
});

// N3 (b): PODA_SEM_AVISO (scripts/inferencia_api.py, lancamento/poda-aviso 32486a4d) é o texto da falha com que a API para a etapa quando o backend não trata o aviso da poda (codexErrorInfo «poda»).
// Quem não é convidado o lê como veio no alerta do topo (registrar_falha só tira caminho e segredo), sem chave no dicionário; o convidado lê a frase de CAUSAS_ERRO['poda'] e a referência. Copiado aqui
// para o teste reprovar antes da junção; depois dela o teste lê a constante do Python e confere que a cópia não se afastou.
const PODA_SEM_AVISO = 'A conta das leituras da etapa não recebeu a poda do contexto; a etapa parou para não aceitar uma fonte que o modelo já não vê.';

test('o texto cru da poda, que quem não é convidado lê no alerta do topo, aparece em inglês', t => {
  const mesa = mesaEmIngles();
  const alerta = mesa.$('codex-erro');
  alerta.textContent = PODA_SEM_AVISO;
  mesa.janela.I18N.aplicar(alerta);
  assert.equal(alerta.textContent, 'The step’s tally of readings did not receive the context trimming; the step stopped so as not to accept a source the model no longer sees.');
  assert.doesNotMatch(alerta.textContent, PORTUGUES);
  const doPython = constanteDoPython('inferencia_api.py', 'PODA_SEM_AVISO');
  if (doPython === null) t.diagnostic('PODA_SEM_AVISO ainda não existe em scripts/inferencia_api.py (lancamento/poda-aviso não foi junta): só a cópia deste teste foi conferida');
  else assert.equal(doPython, PODA_SEM_AVISO, 'a cópia de PODA_SEM_AVISO deste teste difere da de scripts/inferencia_api.py: acertar as duas e a chave do dicionário');
});
