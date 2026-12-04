'use strict';
// O tour do primeiro uso (interface/tour.js; componentes.md#primeiro-uso; CONTRATO_PRIMEIRO_USO): seis passos num balão role=dialog NÃO modal, foco no título, Esc pula; começa sozinho só com tour nunca visto
// e exemplo pronto; "Terminar"/"Pular" gravam visto/pulado no servidor; sem o elemento o balão cai no pé, sem travar; o convite do passo 5 só com redacao-revisar. Servidor simulado. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const REAL = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const EXEMPLO = {id: 'exemplo_6e97', titulo: 'Exemplo: Estrada do Campo Verde', rodadas: [], exemplo: true};
const estado = (tour, capacidades = ['redacao-revisar']) => ({tour, exemplo: {estado: 'pronto', caso: EXEMPLO.id, versao_pacote: '1', titulo: EXEMPLO.titulo, conversa: 'c1',
  convite_a_revisar: {redacao_id: 'C1', afirmacao_id: 'F' + '4'.repeat(32)}, capacidades}});

async function abrir({tour = null, capacidades, idioma = 'pt', caso = 'exemplo_6e97', desktop = true} = {}) {
  const corrente = {estado: estado(tour, capacidades)};
  const mesa = criarMesa({papel: 'admin', modo: 'piloto', desktop, idioma, url: `http://127.0.0.1:8765/?area=inicio&caso=${caso}`, catalogo: [REAL, EXEMPLO],
    scripts: [...PILHA, 'ajuda.js', 'tour.js', 'primeiro_uso.js'], armazenamento: {'vlado-idioma': idioma},
    api: (operacao, dados) => {
      if (operacao === 'primeiro-uso-estado') return structuredClone(corrente.estado);
      if (operacao === 'primeiro-uso-tour') { corrente.estado = {...corrente.estado, tour: dados.estado === 'reiniciar' ? null : dados.estado}; return structuredClone(corrente.estado); }
      return operacao === 'codex-listar' ? {conversas: []} : {};
    }});
  mesa.janela.Tour.configurar({espera: 30});
  return {mesa, corrente, chamadas: op => mesa.chamadas.filter(c => c.operacao === op)};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const espera = async (f, ms = 220) => { await new Promise(r => setTimeout(r, ms)); await f.mesa.esperar(8); };
const balao = f => f.mesa.doc.querySelector('.tour-balao');
const botao = (f, rotulo) => [...balao(f).querySelectorAll('button')].find(b => texto(b) === rotulo);
const criar = (f, tag, atributos = {}, filhos = [], conteudo) => {
  const n = f.mesa.doc.createElement(tag); for (const [k, v] of Object.entries(atributos)) n.setAttribute(k, v); if (conteudo) n.textContent = conteudo; n.append(...filhos); return n;
};
const semear = (f, ...nos) => { const caixa = f.mesa.doc.createElement('div'); caixa.append(...nos); f.mesa.doc.body.append(caixa); return caixa; };

test('primeiro acesso (tour nunca visto): o tour começa sozinho no passo 1, ancorado na pílula, com o balão não modal e o foco no título', async () => {
  const f = await abrir(); await espera(f, 200);
  const b = balao(f); assert.ok(b, 'o balão apareceu'); assert.equal(b.getAttribute('role'), 'dialog'); assert.equal(b.getAttribute('aria-modal'), 'false');
  assert.equal(b.getAttribute('aria-labelledby'), 'tour-titulo'); assert.match(texto(b), /Passo 1 de 6/); assert.match(texto(b.querySelector('h3')), /Uma apuração de exemplo/);
  assert.match(texto(b), /Os documentos são fictícios\. Explore à vontade: nada aqui é real, e a análise pronta não custa nada\./);
  assert.ok(f.mesa.$('contexto-exemplo').classList.contains('tour-alvo'), 'o elemento ganha o contorno');
  assert.equal(f.mesa.doc.activeElement, b.querySelector('h3'), 'o foco vai para o título');
  assert.equal(botao(f, 'Anterior'), undefined, 'no passo 1 não há Anterior'); assert.ok(botao(f, 'Próximo')); assert.ok(botao(f, 'Pular tour'));
  assert.deepEqual(f.mesa.erros, []);
});

test('quem já viu ou pulou não vê de novo; sem exemplo pronto o tour não começa', async () => {
  for (const tour of ['visto', 'pulado']) { const f = await abrir({tour}); await espera(f, 200); assert.equal(balao(f), null, tour); }
  const erro = await abrir(); erro.mesa.janela.Tour.terminar; // só para tocar a API
  const sem = criarMesa({papel: 'admin', modo: 'piloto', desktop: true, scripts: [...PILHA, 'tour.js', 'primeiro_uso.js'], catalogo: [REAL],
    api: operacao => (operacao === 'primeiro-uso-estado' ? {tour: null, exemplo: {estado: 'erro', motivo: 'x'}} : {})});
  await sem.esperar(10); await new Promise(r => setTimeout(r, 150)); assert.equal(sem.doc.querySelector('.tour-balao'), null, 'estado erro: o tour não começa');
});

test('os seis passos, na ordem, com Próximo e Anterior; o último diz "Terminar" e grava visto; os textos do desenho', async () => {
  const f = await abrir(); await espera(f, 200);
  const titulos = [];
  for (let i = 1; i <= 6; i++) {
    const b = balao(f); assert.match(texto(b), new RegExp(`Passo ${i} de 6`)); titulos.push(texto(b.querySelector('h3')));
    if (i < 6) { botao(f, 'Próximo').click(); await espera(f); }
  }
  assert.deepEqual(titulos, ['Uma apuração de exemplo', 'Cada documento diz como foi lido', 'Cada número leva a fonte', 'A IA sugere, você confere', 'Cada afirmação mostra a sua prova', 'O dossiê de verificação']);
  assert.ok(botao(f, 'Terminar'), 'o último passo termina'); assert.equal(botao(f, 'Próximo'), undefined);
  botao(f, 'Anterior').click(); await espera(f); assert.match(texto(balao(f)), /Passo 5 de 6/); botao(f, 'Próximo').click(); await espera(f);
  botao(f, 'Terminar').click(); await espera(f);
  assert.equal(balao(f), null, 'o balão sai'); const g = f.chamadas('primeiro-uso-tour'); assert.equal(g.length, 1); assert.equal(g[0].dados.estado, 'visto'); assert.match(g[0].dados.requisicao_id, /^[0-9a-f]{32}$/);
  assert.equal(f.mesa.doc.querySelectorAll('.tour-alvo').length, 0, 'o contorno sai');
});

test('"Pular tour" e Esc gravam pulado; o tour nunca prende o foco nem escurece a página', async () => {
  const a = await abrir(); await espera(a, 200); botao(a, 'Pular tour').click(); await espera(a);
  assert.equal(balao(a), null); assert.equal(a.chamadas('primeiro-uso-tour')[0].dados.estado, 'pulado');
  const b = await abrir(); await espera(b, 200);
  b.mesa.doc.dispatchEvent(new Evento('keydown', {key: 'Escape', bubbles: true, cancelable: true})); await espera(b);
  assert.equal(balao(b), null); assert.equal(b.chamadas('primeiro-uso-tour')[0].dados.estado, 'pulado');
  const c = await abrir(); await espera(c, 200); assert.equal(c.mesa.doc.querySelector('[aria-modal="true"]'), null); assert.equal(c.mesa.doc.querySelector('dialog[open]'), null); assert.equal(balao(c).closest('[inert]'), null);
});

test('o passo 2 destaca a linha do documento lido por OCR (sem texto nativo); sem o elemento, o balão fica no pé, sem seta, e o tour segue', async () => {
  const f = await abrir(); await espera(f, 200);
  semear(f, criar(f, 'table', {class: 'docs-lista'}, [criar(f, 'tbody', {}, [criar(f, 'tr', {'data-leitura': 'lido'}, [], 'contrato.pdf'), criar(f, 'tr', {'data-leitura': 'sem-texto'}, [], 'boletim.pdf')])]));
  botao(f, 'Próximo').click(); await espera(f, 200);
  assert.match(texto(balao(f)), /Passo 2 de 6/); const alvo = f.mesa.doc.querySelector('tr[data-leitura="sem-texto"]'); assert.ok(alvo.classList.contains('tour-alvo'));
  assert.match(texto(balao(f)), /Este não teve o texto lido/); assert.doesNotMatch(texto(balao(f)), /lido por OCR/, 'o texto segue o estado real do documento (N1 da Coruja)');
  assert.equal(f.mesa.doc.querySelector('tr[data-leitura="lido"]').classList.contains('tour-alvo'), false);
  botao(f, 'Próximo').click(); await espera(f, 200);
  assert.match(texto(balao(f)), /Passo 3 de 6/); assert.ok(botao(f, 'Próximo'), 'o tour segue');
  for (let i = 0; i < 2; i++) { botao(f, 'Próximo').click(); await espera(f, 250); }
  assert.match(texto(balao(f)), /Passo 5 de 6/); assert.equal(f.mesa.doc.querySelector('.redacao-legenda'), null, 'sem a legenda dos sinais'); assert.ok(balao(f).dataset.lado === 'pe' || f.mesa.doc.querySelector('.tour-alvo')?.tagName === 'H2', 'sem o elemento: cai no título da área (reserva) ou no pé, e nunca fica sem lugar');
  assert.ok(botao(f, 'Próximo'), 'e o tour segue');
});

test('o convite do passo 5: só com redacao-revisar, ancorado na frase pela identidade do convite, não pelo texto', async () => {
  const frase = 'F' + '4'.repeat(32);
  const com = await abrir(); await espera(com, 200);
  semear(com, criar(com, 'ul', {class: 'redacao-legenda'}), criar(com, 'button', {'data-afirmacao': frase}, [], 'Frase qualquer'), criar(com, 'button', {'data-afirmacao': 'Foutra'}, [], 'Outra'));
  for (let i = 0; i < 4; i++) { botao(com, 'Próximo').click(); await espera(com, 320); }
  assert.match(texto(balao(com)), /Passo 5 de 6/); assert.match(texto(balao(com)), /Revise esta frase para ver o quarto sinal\./);
  assert.ok(com.mesa.doc.querySelector(`[data-afirmacao="${frase}"]`).classList.contains('tour-alvo-convite')); assert.equal(com.mesa.doc.querySelector('[data-afirmacao="Foutra"]').classList.contains('tour-alvo-convite'), false);
  const sem = await abrir({capacidades: ['codex-perguntar']}); await espera(sem, 200);
  semear(sem, criar(sem, 'ul', {class: 'redacao-legenda'}), criar(sem, 'button', {'data-afirmacao': frase}, [], 'Frase qualquer'));
  for (let i = 0; i < 4; i++) { botao(sem, 'Próximo').click(); await espera(sem, 320); }
  assert.match(texto(balao(sem)), /Passo 5 de 6/); assert.doesNotMatch(texto(balao(sem)), /Revise esta frase/); assert.equal(sem.mesa.doc.querySelector('.tour-alvo-convite'), null);
});

test('em inglês: o passo, os botões e o texto saem em inglês', async () => {
  const f = await abrir({idioma: 'en'}); await espera(f, 200);
  const b = balao(f); assert.match(texto(b), /Step 1 of 6/); assert.equal(texto(b.querySelector('h3')), 'An example investigation');
  assert.match(texto(b), /The documents are fictitious\. Explore freely: nothing here is real, and the ready-made analysis costs nothing\./);
  assert.ok(botao(f, 'Skip tour')); assert.ok(botao(f, 'Next')); botao(f, 'Next').click(); await espera(f, 120); assert.ok(botao(f, 'Previous'));
  assert.equal(texto(balao(f).querySelector('h3')), 'Each document shows how it was read');
});

test('"Ver o tour de novo" em Ajuda reinicia no servidor e o tour recomeça no passo 1', async () => {
  const f = await abrir({tour: 'visto'}); await espera(f, 150); assert.equal(balao(f), null);
  f.mesa.$('mesa-ajuda').click(); await espera(f);
  [...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].find(b => texto(b) === 'Ver o tour de novo').click(); await espera(f, 200);
  assert.equal(f.chamadas('primeiro-uso-tour')[0].dados.estado, 'reiniciar'); assert.ok(balao(f)); assert.match(texto(balao(f)), /Passo 1 de 6/);
});

test('depois de "Terminar": o cartão "Pronto para a sua apuração?" com Nova apuração e Continuar no exemplo; quem pulou não o vê; sem permissão de criar, a frase de espera', async () => {
  const f = await abrir(); await espera(f, 200);
  for (let i = 0; i < 5; i++) { botao(f, 'Próximo').click(); await espera(f, 250); }
  botao(f, 'Terminar').click(); await espera(f, 250);
  assert.equal(f.mesa.janela.PrimeiroUso.estado().tour, 'visto', 'o estado da tela acompanha o que o tour gravou');
  const cartao = f.mesa.$('primeiro-uso-cartao'); assert.equal(cartao.hidden, false); assert.match(texto(cartao), /Pronto para a sua apuração\?/);
  const rotulos = [...cartao.querySelectorAll('button')].map(texto); assert.deepEqual(rotulos, ['Nova apuração', 'Continuar no exemplo']);
  [...cartao.querySelectorAll('button')][1].click(); assert.equal(cartao.hidden, true, 'continuar no exemplo fecha o cartão');
  const pulou = await abrir(); await espera(pulou, 200); botao(pulou, 'Pular tour').click(); await espera(pulou, 200); assert.equal(pulou.mesa.$('primeiro-uso-cartao').hidden, true);
  const en = await abrir({idioma: 'en'}); await espera(en, 200); for (let i = 0; i < 5; i++) { botao(en, 'Next').click(); await espera(en, 250); }
  botao(en, 'Finish').click(); await espera(en, 250); assert.match(texto(en.mesa.$('primeiro-uso-cartao')), /Ready for your own investigation\?/);
  assert.deepEqual([...en.mesa.$('primeiro-uso-cartao').querySelectorAll('button')].map(texto), ['New investigation', 'Stay in the example']);
  const leitor = await abrir(); leitor.mesa.janela.Sessao.pode = op => op !== 'cadastrar'; leitor.mesa.janela.PrimeiroUso.cartaoFinal();
  assert.match(texto(leitor.mesa.$('primeiro-uso-cartao')), /Quando alguém incluir você numa apuração, ela aparece aqui\./); assert.equal(leitor.mesa.$('primeiro-uso-cartao').querySelectorAll('button').length, 0);
});


test('o texto do passo 2 segue o estado real do documento: "lido por OCR" só para o que o OCR leu; sem documento marcado, o texto geral', async () => {
  const ocr = await abrir(); await espera(ocr, 200);
  semear(ocr, criar(ocr, 'table', {class: 'docs-lista'}, [criar(ocr, 'tbody', {}, [criar(ocr, 'tr', {'data-leitura': 'ocr'}, [], 'carta.pdf')])]));
  botao(ocr, 'Próximo').click(); await espera(ocr, 200);
  assert.match(texto(balao(ocr)), /Este foi lido por OCR, no servidor da Mesa\. O OCR pode trocar números: confira no original\./);
  const geral = await abrir(); await espera(geral, 200);
  semear(geral, criar(geral, 'table', {class: 'docs-lista'}, [criar(geral, 'tbody', {}, [criar(geral, 'tr', {'data-leitura': 'lido'}, [], 'contrato.pdf')])]));
  botao(geral, 'Próximo').click(); await espera(geral, 200);
  assert.match(texto(balao(geral)), /Cada documento mostra como foi lido: pelo texto do próprio arquivo, por OCR ou sem leitura\./); assert.doesNotMatch(texto(balao(geral)), /Este foi lido por OCR/);
});

test('o Esc do menu Ajuda e o do balão de ajuda são deles: o tour não é pulado (R1 da Coruja)', async () => {
  const f = await abrir(); await espera(f, 200); assert.ok(balao(f));
  f.mesa.$('mesa-ajuda').click(); await espera(f, 60); assert.ok(f.mesa.$('mesa-ajuda-menu'), 'o menu abriu');
  f.mesa.$('mesa-ajuda-menu').dispatchEvent(new Evento('keydown', {key: 'Escape', bubbles: true, cancelable: true})); await espera(f, 60);
  assert.equal(f.mesa.$('mesa-ajuda-menu'), null, 'o Esc fechou o menu'); assert.ok(balao(f), 'o tour segue'); assert.equal(f.chamadas('primeiro-uso-tour').length, 0, 'nada de pulado no servidor');
  // o tour ainda pula com Esc quando nada mais está aberto
  f.mesa.doc.dispatchEvent(new Evento('keydown', {key: 'Escape', bubbles: true, cancelable: true})); await espera(f, 80);
  assert.equal(balao(f), null); assert.equal(f.chamadas('primeiro-uso-tour')[0].dados.estado, 'pulado');
});

test('com a gaveta aberta o Esc é dela, o balão não toma o foco, e o tour pedido com ela aberta a fecha', async () => {
  const f = await abrir({desktop: false}); await espera(f, 200); assert.ok(balao(f));
  const aberta = () => f.mesa.doc.body.classList.contains('mesa-menu-open'), esc = () => f.mesa.doc.activeElement.dispatchEvent(new Evento('keydown', {key: 'Escape', bubbles: true, cancelable: true}));
  f.mesa.$('mesa-menu').click(); assert.ok(aberta());
  const dentro = f.mesa.doc.activeElement; assert.ok(f.mesa.$('mesa-sidebar').contains(dentro), 'o foco está na gaveta');
  f.mesa.janela.dispatchEvent(new f.mesa.janela.Event('vlado-idioma')); await espera(f);
  assert.ok(balao(f), 'o balão foi redesenhado'); assert.ok(f.mesa.$('mesa-sidebar').contains(f.mesa.doc.activeElement), 'o balão redesenhado não tira o foco da gaveta');
  esc(); await espera(f, 80);
  assert.equal(aberta(), false, 'o Esc fechou a gaveta'); assert.ok(balao(f), 'o tour segue'); assert.equal(f.chamadas('primeiro-uso-tour').length, 0, 'nada de pulado no servidor');
  esc(); await espera(f, 80); assert.equal(balao(f), null, 'sem a gaveta, o Esc é do tour');
  f.mesa.$('mesa-menu').click(); assert.ok(aberta());
  f.mesa.janela.Tour.iniciar(); await espera(f, 200);
  assert.equal(aberta(), false, 'o tour pedido fecha a gaveta'); assert.ok(balao(f)); assert.equal(f.mesa.doc.activeElement, balao(f).querySelector('h3'));
  assert.deepEqual(f.mesa.erros, []);
});

test('o tour é dentro do exemplo: com o exemplo pronto e a pessoa em outra apuração, ele a leva ao exemplo antes do passo 1 (R2 da Coruja)', async () => {
  const f = await abrir({caso: 'alfa'}); await espera(f, 250);
  assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id, 'foi para o exemplo'); assert.ok(balao(f)); assert.match(texto(balao(f)), /Passo 1 de 6/);
});
