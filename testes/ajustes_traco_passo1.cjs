'use strict';
// Ajustes de tela pedidos pelo Traço na conferência das capturas do passo 1 (traco-ajustes-capturas-passo1.txt; B3, B5, B6, B7, B9, B14 e os que vierem):
// o que dá para provar no DOM mínimo e na folha de estilo. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const css = nome => fs.readFileSync(path.join(__dirname, '..', 'interface', nome), 'utf-8');
const REF = {tipo: 'ia', caso_id: 'alpha', rodada: 'R001', revisao: 'r2', registros_sha256: 'a'.repeat(64), evidencia_id: 'E001'};
const evidencia = {referencia: REF, papel: 'suporte', suporte: 'parcial', natureza: 'alegacao_atribuida', justificativa: 'Declara.', documento_id: 'D001', original_sha256: 'd'.repeat(64), estado: 'conferida', erro: null,
  localizador: {tipo: 'linhas', pagina_pdf: null, linha_inicio: 3, linha_fim: 3, descricao: '', legivel: 'D001 · linha 3'}, evidencia: {documento: {documento_id: 'D001', nome: 'nota.txt'}, trecho: 'A fonte declara.', localizador: {legivel: 'D001 · linha 3'}}};
const QUADRO = {caso: 'alpha', total: 1, divergentes: [], aviso: '', hipoteses: [{id: 'H' + '1'.repeat(32), enunciado: 'Uma hipótese.', situacao: 'em_aberto', condicao: 'com_evidencia', natureza: null, situacao_sem_base: false,
  sustentam: [evidencia], contrariam: [], contexto: [], indisponiveis: [], faltam: []}]};
function montar() {
  const m = criarMesa({modo: 'conta', scripts: [...PILHA, 'quadros.js', 'sugestoes.js', 'formularios.js', 'analise.js', 'indicador_salvamento.js'], desktop: true,
    api: operacao => operacao === 'hipoteses-quadro' ? QUADRO : operacao === 'sugestoes-listar' ? {sugestoes: []} : {},
    preparar: janela => { const original = janela.fetch; janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => ({quadros_evidencia: true})} : original(rota, opcoes); }});
  m.avaliar('window.contextoCaso = () => "alpha";');
  return m;
}
const espera = async m => { await new Promise(r => setTimeout(r, 12)); await m.esperar(10); };
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const por = (raiz, seletor, rotulo) => [...raiz.querySelectorAll(seletor)].find(b => texto(b) === rotulo);
async function abrir(m) { m.$('ver-quadros').click(); await espera(m); return m.$('quadros-hipoteses'); }

test('B6/B7/B14: Salvar é principal, Cancelar e Editar são secundários, e Voltar é botão secundário', async () => {
  const m = montar(); const painel = await abrir(m);
  const editar = por(painel, 'button', 'Editar');
  assert.ok(editar && editar.classList.contains('secondary'), 'Editar é secundário');
  const novo = por(painel, 'button', '+ Nova hipótese'); novo.click(); await espera(m);
  assert.ok(!por(painel, 'button', 'Salvar').classList.contains('secondary'), 'Salvar é o principal');
  assert.ok(por(painel, 'button', 'Cancelar').classList.contains('secondary'));
  const voltar = painel.querySelector('.form-voltar');
  assert.equal(voltar.tagName, 'BUTTON'); assert.ok(voltar.classList.contains('secondary') && !voltar.classList.contains('link-botao'), 'Voltar é botão secundário, não link');
});

test('B9: o selo de suporte guarda o rótulo à parte (a coluna estreita mostra só o texto) e a folha de estilo nunca quebra a pílula', async () => {
  const m = montar(); const painel = await abrir(m);
  const selo = painel.querySelector('.quadro-selo.suporte-parcial');
  assert.equal(texto(selo), 'Avaliação: suporte parcial');
  assert.equal(texto(selo.querySelector('.quadro-selo-rotulo')), 'Avaliação:');
  const folha = css('componentes_o3.css');
  assert.match(folha, /\.quadro-selo\{white-space:nowrap\}/);
  assert.match(folha, /@container coluna \(max-width:260px\)/);
});

test('B3/B5/B7: o botão da lacuna aberto ou com o mouse em cima mantém as cores de aviso; o campo com foco rola para cima do pé; Editar fica na base de "+ Nova tabela"', async () => {
  const folha = css('componentes_o3.css');
  assert.match(folha, /\.lacuna-virar-botao:hover,\.lacuna-virar-botao\[aria-expanded=true\]\{background:var\(--theme-warning-bg\);color:var\(--theme-warning\)/);
  assert.match(folha, /scroll-margin-bottom:96px/);
  assert.match(folha, /\.quadro-lateral:has\(\.form-quadro\)\{padding-bottom:0\}/);
  assert.match(folha, /\.quadro-acoes\{align-items:flex-end\}/);
});

test('B8: o nome da sugestão no mapa também quebra em duas linhas (o nome inteiro segue no aria-label)', async () => {
  const folha = css('componentes_o3.css');
  assert.match(folha, /\.mapa-no\.is-sugestao \.mapa-nome\{-webkit-line-clamp:2\}/);
  assert.doesNotMatch(folha, /\.mapa-no\.is-sugestao \.mapa-nome\{-webkit-line-clamp:1\}/);
});

test('B13: o texto de abertura dos quadros e o aviso do mapa não dizem "conferido" nem "registradas por pessoas" (sem pessoa que conferiu)', async () => {
  const html = fs.readFileSync(path.join(__dirname, '..', 'interface', 'index.html'), 'utf-8');
  assert.match(html, /Hipóteses, acontecimentos, tabelas e ligações a partir das evidências desta apuração\. O que a IA sugere fica marcado até uma pessoa confirmar\. Cada evidência abre o original; os quadros organizam e apontam lacunas, sem avaliar veracidade\./);
  assert.doesNotMatch(html, /abre o original conferido/);
  const servidor = fs.readFileSync(path.join(__dirname, '..', 'scripts', 'mapa_relacoes.py'), 'utf-8');
  assert.match(servidor, /Ligações a partir de evidências; não indicam culpa nem causalidade\. /);
  assert.match(servidor, /A linha fica contínua só com evidência de suporte sustentada, /);
  assert.match(servidor, /Sugestões da IA ficam tracejadas até uma pessoa confirmar\./);
  assert.doesNotMatch(servidor, /Ligações registradas por pessoas/);
  const en = fs.readFileSync(path.join(__dirname, '..', 'interface', 'i18n_en.js'), 'utf-8');
  assert.match(en, /What the AI suggests stays marked until a person confirms it\./);
  assert.match(en, /AI suggestions stay dashed until a person confirms them\./);
});
