'use strict';
// Dossiê de verificação, a matéria como foi publicada (interface/dossie_publicacao.js; componentes.md#dossie, R-DOS-2): a barra da nota do texto, o formulário «Registrar a publicação»,
// o cartão (vínculos idênticos e parecidos, o que ficou fora, correções) e «Registrar correção». Respostas reais do servidor (testes/fixtures/dossie/).
const test = require('node:test');
const assert = require('node:assert/strict');
const {ler, montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const FX = Object.fromEntries(['publicacao_lista', 'publicacao_registrada', 'publicacao_com_alteradas', 'publicacao_corrigida', 'publicacao_corrigida_com_texto', 'erro_publicacao_repetida',
  'erro_publicacao_registro_mudou'].map(n => [n, ler(n)]));
const TEXTO = FX.publicacao_registrada.texto_id;
const VAZIA = {caso: 'alfa', publicacoes: [], total: 0, divergentes: []};
const HEX32 = /^[0-9a-f]{32}$/;

function iniciar({lista = VAZIA, extras = {}, ...resto} = {}) {
  return montar({respostas: {'publicacao-listar': lista, ...extras}, ...resto});
}
async function barra(m, opcoes = {}) {
  const el = await m.janela.Dossie.botaoPublicacao({caso: 'alfa', textoId: TEXTO, titulo: 'A obra parada', ...opcoes});
  if (el) m.janela.document.body.append(el);
  return el;
}
const campoPor = (d, rotulo) => [...d.querySelectorAll('.dossie-campo')].find(c => texto(c.querySelector('.dossie-rotulo')) === rotulo);
const preencher = (m, d, valores) => {
  for (const [rotulo, valor] of Object.entries(valores)) {
    const c = campoPor(d, rotulo).querySelector('input,textarea,select'); c.value = valor; c.dispatchEvent(new m.janela.Event('input'));
  }
};
const ENTRADA = {'Título da matéria': 'A obra parada', 'Veículo': 'Jornal da Vila', 'Autores': 'Rita Souza\nPaulo Reis', 'Endereço da matéria': 'https://jornal.example/obra-parada',
  'Data em que saiu': '2026-11-25', 'Hora em que saiu': '14:30', 'Texto publicado': 'A fonte declara valor 12.\n\nO valor foi pago em 2022.'};
async function abrirFormulario(m) {
  const b = await barra(m); por(b, 'Registrar a publicação').click(); await m.esperar(14);
  return m.janela.document.querySelector('.dossie-dialogo');
}

test('sem publicação registrada a nota do texto ganha «Registrar a publicação»; sem permissão, só o aviso; sem permissão de ler, nada', async () => {
  const m = iniciar(); const b = await barra(m);
  assert.deepEqual(m.de('publicacao-listar')[0].dados, {caso: 'alfa'});
  assert.ok(por(b, 'Registrar a publicação')); assert.match(por(b, 'Registrar a publicação').className, /secondary/);
  const so = iniciar({pode: op => op !== 'publicacao-registrar'}); assert.match(texto(await barra(so)), /^Publicação ainda não registrada\.$/);
  const nada = iniciar({pode: op => op !== 'publicacao-listar'});
  assert.equal(await nada.janela.Dossie.botaoPublicacao({caso: 'alfa', textoId: TEXTO}), null);
  assert.deepEqual(nada.chamadas.filter(c => c.operacao === 'publicacao-listar'), []);
});

test('o formulário confere os campos antes de enviar: obrigatórios, endereço, autores e tamanho do texto; nada vai ao servidor', async () => {
  const m = iniciar(); const d = await abrirFormulario(m);
  assert.ok(d, 'o diálogo abre'); assert.match(texto(d.closest('dialog')), /^Publicação da matéria/);
  assert.equal(campoPor(d, 'Título da matéria').querySelector('input').value, 'A obra parada', 'o título vem da nota');
  por(d, 'Registrar a publicação').click(); await m.esperar(4);
  const erros = [...d.querySelectorAll('.dossie-erro-campo')].filter(e => !e.hidden).map(texto);
  assert.ok(erros.length >= 6 && erros.every(e => e === '✕ Preencha este campo.'), erros.join('|'));
  preencher(m, d, {...ENTRADA, 'Endereço da matéria': 'www.jornal.example', 'Autores': Array.from({length: 11}, (_, i) => `Autor ${i}`).join('\n'), 'Texto publicado': 'x'.repeat(50001)});
  por(d, 'Registrar a publicação').click(); await m.esperar(4);
  const texto2 = [...d.querySelectorAll('.dossie-erro-campo')].filter(e => !e.hidden).map(texto).join('|');
  assert.match(texto2, /Use um endereço que comece com http:\/\/ ou https:\/\//); assert.match(texto2, /Informe até 10 autores\./); assert.match(texto2, /O texto passa de 50\.000 caracteres\./);
  assert.equal(m.de('publicacao-registrar').length, 0);
  assert.equal(campoPor(d, 'Autores').querySelector('textarea').getAttribute('aria-invalid'), 'true');
});

test('registrar envia o que foi preenchido, mostra o que o servidor ligou (idênticas, parecidas, fora) e avisa a nota', async () => {
  let mudou = 0; const eventos = [];
  const m = iniciar({extras: {'publicacao-registrar': FX.publicacao_com_alteradas}});
  m.janela.addEventListener('dossie-mudou', e => eventos.push(e.detail));
  const d = await abrirFormulario(m);
  preencher(m, d, ENTRADA);
  por(d, 'Registrar a publicação').click(); await m.esperar(14);
  const c = m.de('publicacao-registrar')[0].dados;
  assert.equal(c.caso, 'alfa'); assert.equal(c.texto_id, TEXTO); assert.match(c.requisicao_id, HEX32); assert.equal(c.titulo, 'A obra parada'); assert.equal(c.veiculo, 'Jornal da Vila');
  assert.deepEqual(c.autores, ['Rita Souza', 'Paulo Reis']); assert.equal(c.url, 'https://jornal.example/obra-parada');
  assert.deepEqual(c.publicado_em, {data: '2026-11-25', hora: '14:30', fuso: 'America/Sao_Paulo'}); assert.equal(c.texto, ENTRADA['Texto publicado']); assert.equal(c.autor, undefined);
  const destaque = texto(d.querySelector('.notice, .dossie-nota')); assert.match(texto(d), /Publicação registrada: 2 afirmações ligadas ao trecho publicado\. 1 é parecida, não idêntica: confira abaixo\. 1 ficou fora do texto publicado\./);
  const vinculos = [...d.querySelectorAll('.dossie-vinculo')].map(texto);
  assert.match(vinculos[0], /^AF-alpha-01 ✓ Idêntica «A fonte declara valor 12\.» parágrafo 1$/);
  assert.match(vinculos[1], /^AF-alpha-02 ! Parecida: confira «O valor foi pago em 2022\.» parágrafo 2$/);
  assert.match(vinculos[2], /^AF-alpha-03 «A obra parou em março\.»$/, 'a que ficou fora');
  assert.match(texto(d), /1 afirmação fora da publicação Estas afirmações não aparecem no texto publicado: saem do dossiê e ficam no caso\./);
  assert.deepEqual(JSON.parse(JSON.stringify(eventos)), [{caso: 'alfa', textoId: TEXTO}], 'a nota e a pílula podem recarregar');
  assert.ok(por(d, 'Registrar correção') && por(d, 'Fechar'));
  assert.deepEqual(m.erros, []);
});

test('recusa do servidor: a frase aparece e a próxima tentativa é outra; queda de rede: a mesma tentativa', async () => {
  let vez = 0;
  const m = iniciar({extras: {'publicacao-registrar': () => { vez++; if (vez === 1) throw Erro(FX.erro_publicacao_repetida.erro, 'publicacao_ja_registrada'); return FX.publicacao_registrada; }}});
  const d = await abrirFormulario(m); preencher(m, d, ENTRADA);
  por(d, 'Registrar a publicação').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('[role="alert"].dossie-aviso-erro')), /^✕ Este texto já tem a publicação registrada: registre a correção publicada/);
  assert.ok(por(d, 'Registrar a publicação'), 'o formulário continua, preenchido');
  por(d, 'Registrar a publicação').click(); await m.esperar(14);
  const [a, b] = m.de('publicacao-registrar').map(x => x.dados.requisicao_id); assert.notEqual(a, b);

  const m2 = iniciar({extras: {'publicacao-registrar': FX.publicacao_registrada}});
  const original = m2.janela.fetch; let caiu = false;
  m2.janela.fetch = async (endereco, opcoes) => { if (!caiu && String(endereco).endsWith('/publicacao-registrar')) { caiu = true; m2.chamadas.push({operacao: 'publicacao-registrar', dados: JSON.parse(opcoes.body)}); throw new TypeError('queda'); } return original(endereco, opcoes); };
  const d2 = await abrirFormulario(m2); preencher(m2, d2, ENTRADA);
  por(d2, 'Registrar a publicação').click(); await m2.esperar(14);
  por(d2, 'Registrar a publicação').click(); await m2.esperar(14);
  const [x, y] = m2.de('publicacao-registrar').map(c => c.dados.requisicao_id); assert.equal(x, y);
});

test('com a publicação registrada: «Publicação registrada em 25/11» e o cartão com título, endereço, hora, hash e correções', async () => {
  const m = iniciar({lista: FX.publicacao_lista, extras: {'publicacao-ver': FX.publicacao_corrigida}});
  const b = await barra(m);
  assert.equal(texto(b), 'Publicação registrada em 25/11 Ver publicação');
  por(b, 'Ver publicação').click(); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  assert.deepEqual(m.de('publicacao-ver')[0].dados, {caso: 'alfa', id: FX.publicacao_registrada.id});
  const p = texto(d.querySelector('.dossie-publicacao'));
  assert.match(p, /^A obra parada · Jornal da Vila Autores: Rita Souza https:\/\/jornal\.example\/obra-parada Publicado em 25\/11\/2026, 14h30 \(horário de Brasília\)/);
  assert.match(p, /Registrado por Ana Lima em 29\/11, 12h00/);
  assert.equal(d.querySelector('a').href, 'https://jornal.example/obra-parada'); assert.equal(d.querySelector('a').rel, 'noopener noreferrer');
  assert.equal(texto(d.querySelector('.dossie-hash')), FX.publicacao_corrigida.texto_sha256.replace(/(.{8})(?=.)/g, '$1 '));
  assert.match(p, /3 afirmações ligadas ao trecho publicado/);
  assert.match(p, /Correções publicadas 26\/11\/2026, 09h10 \(horário de Brasília\) Corrigido o ano do pagamento\. Afirmações: AF-alpha-02 · sem texto corrigido · por Ana Lima/);
  assert.deepEqual(m.erros, []);
});

test('«Registrar correção» manda o hash do registro lido, as afirmações marcadas e, se houver, o texto; depois mostra a correção', async () => {
  const m = iniciar({lista: FX.publicacao_lista, extras: {'publicacao-ver': FX.publicacao_registrada, 'publicacao-corrigir': FX.publicacao_corrigida_com_texto}});
  const b = await barra(m); por(b, 'Ver publicação').click(); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  por(d, 'Registrar correção').click(); await m.esperar(6);
  por(d, 'Registrar correção').click(); await m.esperar(4);
  assert.equal(m.de('publicacao-corrigir').length, 0, 'sem o que mudou nada vai');
  preencher(m, d, {'O que mudou': 'Voltamos ao ano de 2021.', 'Data em que a correção saiu': '2026-11-26', 'Hora em que saiu': '09:10', 'Texto corrigido (opcional)': 'A fonte declara valor 12. O valor foi pago em 2021. A obra parou em março.'});
  [...d.querySelectorAll('input[type="checkbox"]')].find(c => c.value === 'AF-alpha-02').checked = true;
  por(d, 'Registrar correção').click(); await m.esperar(14);
  const c = m.de('publicacao-corrigir')[0].dados;
  assert.equal(c.id, FX.publicacao_registrada.id); assert.equal(c.anterior_sha256, FX.publicacao_registrada.sha256); assert.match(c.requisicao_id, HEX32);
  assert.deepEqual(c.em, {data: '2026-11-26', hora: '09:10', fuso: 'America/Sao_Paulo'}); assert.equal(c.o_que_mudou, 'Voltamos ao ano de 2021.'); assert.deepEqual(c.afirmacoes, ['AF-alpha-02']); assert.match(c.texto, /pago em 2021/);
  assert.match(texto(d), /Correção registrada\./); assert.match(texto(d), /Voltamos ao ano de 2021\./);
});

test('o registro mudou enquanto a pessoa escrevia a correção: a tela recarrega o hash, avisa e mantém o formulário', async () => {
  let vez = 0;
  const m = iniciar({lista: FX.publicacao_lista, extras: {'publicacao-ver': (dados, n) => (n === 1 ? FX.publicacao_registrada : FX.publicacao_corrigida),
    'publicacao-corrigir': () => { vez++; if (vez === 1) throw Erro(FX.erro_publicacao_registro_mudou.erro, 'registro_mudou'); return FX.publicacao_corrigida_com_texto; }}});
  const b = await barra(m); por(b, 'Ver publicação').click(); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  por(d, 'Registrar correção').click(); await m.esperar(6);
  preencher(m, d, {'O que mudou': 'Outra correção.', 'Data em que a correção saiu': '2026-11-27', 'Hora em que saiu': '10:00'});
  por(d, 'Registrar correção').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-estado')), /A publicação mudou enquanto você escrevia\./);
  assert.equal(campoPor(d, 'O que mudou').querySelector('textarea').value, 'Outra correção.', 'o formulário foi mantido');
  por(d, 'Registrar correção').click(); await m.esperar(14);
  const [a, c] = m.de('publicacao-corrigir').map(x => x.dados.anterior_sha256);
  assert.equal(a, FX.publicacao_registrada.sha256); assert.equal(c, FX.publicacao_corrigida.sha256, 'agora com o hash recarregado');
});

test('o texto da Mesa mudou depois do registro: o cartão avisa e a barra também', async () => {
  const mudou = JSON.parse(JSON.stringify(FX.publicacao_registrada)); mudou.texto_da_mesa = {versao_atual: 2, mudou_desde_o_registro: true};
  const lista = JSON.parse(JSON.stringify(FX.publicacao_lista)); lista.publicacoes[0].texto_da_mesa = mudou.texto_da_mesa;
  const m = iniciar({lista, extras: {'publicacao-ver': mudou}});
  const b = await barra(m); assert.match(texto(b), /O texto da Mesa mudou depois do registro\./);
  por(b, 'Ver publicação').click(); await m.esperar(14);
  assert.match(texto(m.janela.document.querySelector('.dossie-publicacao')), /O texto da Mesa mudou depois do registro \(agora na versão 2\)\. O dossiê usa a versão 1, a que foi publicada\./);
});

test('nenhum gancho lança: a falha de rede vira um estado de erro dentro da barra', async () => {
  const m = iniciar({lista: Erro('Não foi possível completar a operação.', 'erro')});
  const b = await barra(m); assert.match(texto(b), /^✕ /); assert.deepEqual(m.erros, []);
});

test('depois de registrar, a barra se redesenha pelo evento dossie-mudou', async () => {
  let registrada = false;
  const m = iniciar({extras: {'publicacao-listar': () => (registrada ? FX.publicacao_lista : VAZIA), 'publicacao-registrar': () => { registrada = true; return FX.publicacao_registrada; }}});
  const b = await barra(m); const d = await (async () => { por(b, 'Registrar a publicação').click(); await m.esperar(14); return m.janela.document.querySelector('.dossie-dialogo'); })();
  preencher(m, d, ENTRADA); por(d, 'Registrar a publicação').click(); await m.esperar(16);
  assert.equal(texto(b), 'Publicação registrada em 25/11 Ver publicação');
});

test('em inglês: botões, rótulos, erros de campo e o cartão', async () => {
  const m = iniciar({idioma: 'en', lista: FX.publicacao_lista, extras: {'publicacao-ver': FX.publicacao_com_alteradas}});
  const b = await barra(m); assert.equal(texto(b), 'Publication recorded on 25/11 View publication');
  por(b, 'View publication').click(); await m.esperar(14);
  const p = texto(m.janela.document.querySelector('.dossie-publicacao'));
  assert.match(p, /Authors: Rita Souza, Paulo Reis/); assert.match(p, /Published on 25\/11\/2026, 14:30 \(Brasília time\)/); assert.match(p, /! Similar: check it/); assert.match(p, /1 claim outside the publication/);
  const v = iniciar({idioma: 'en'}); const bv = await barra(v); por(bv, 'Record publication').click(); await v.esperar(14);
  const d = v.janela.document.querySelector('.dossie-dialogo'); assert.ok(campoPor(d, 'Article title') && campoPor(d, 'Published text') && campoPor(d, 'Time zone'));
  por(d, 'Record publication').click(); await v.esperar(4);
  assert.equal(texto([...d.querySelectorAll('.dossie-erro-campo')].find(e => !e.hidden)), '✕ Fill in this field.');
});

// QA da Sonda (1692831f): no modo local o servidor grava o autor declarado e recusa sem ele; a tela pede o nome antes de enviar.
test('modo local: «Seu nome» é obrigatório para registrar a publicação; sem ele nada vai ao servidor', async () => {
  const m = iniciar({modo: 'local', extras: {'publicacao-registrar': FX.publicacao_com_alteradas}}); const d = await abrirFormulario(m);
  preencher(m, d, ENTRADA);
  por(d, 'Registrar a publicação').click(); await m.esperar(6);
  assert.equal(m.de('publicacao-registrar').length, 0); assert.equal(texto(campoPor(d, 'Seu nome').querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.');
  preencher(m, d, {'Seu nome': 'Ana Lima'}); por(d, 'Registrar a publicação').click(); await m.esperar(14);
  assert.equal(m.de('publicacao-registrar')[0].dados.autor, 'Ana Lima');
});
