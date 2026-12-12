'use strict';
// O diálogo «Baixar a apuração inteira» (interface/apuracao_inteira.js; PROD-08; servidor: scripts/exportar_caso.py): o que vai e o que fica de fora, o pedido
// único com «Montando o arquivo…», o nome do arquivo, o tamanho, as falhas (com o código traduzido), o pedido que segue com o diálogo fechado, a espera por outra
// apuração, quem não alcança a rota e o inglês. A Mesa de teste é a do dossiê (dossie_apoio.cjs), com este módulo carregado depois.
const test = require('node:test');
const assert = require('node:assert/strict');
const {montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const OPERACAO = 'apuracao-exportar-inteira';
const GRANDE = 'A apuração inteira passaria de 512 MB e não sai por aqui. Peça ao administrador do Vlado uma cópia completa (ele usa a cópia de segurança, backup.py).';
const MEGA = 1024 * 1024;

// `resposta(dados, n)` faz a rota; `segurar` devolve uma promessa que só termina quando o teste solta.
function mesa({resposta = () => ({size: 3.5 * MEGA}), ...resto} = {}) {
  const m = montar({respostas: {[OPERACAO]: resposta}, ...resto});
  m.executar('apuracao_inteira.js');
  m.avaliar('globalThis.baixados = []; globalThis.download = (arquivo, nome) => { baixados.push({arquivo, nome}); };');
  return {...m, baixados: () => m.avaliar('baixados'), pedidos: () => m.de(OPERACAO)};
}
function segurar() {
  let soltar, falhar;
  const promessa = new Promise((ok, erro) => { soltar = ok; falhar = erro; });
  return {promessa, soltar: valor => soltar(valor), falhar: erro => falhar(erro)};
}
async function abrir(m, caso = 'alfa', titulo = 'Alfa') {
  m.janela.ApuracaoInteira.abrir({caso, titulo}); await m.esperar(10);
  const corpos = [...m.janela.document.querySelectorAll('.apuracao-inteira')];
  return corpos[corpos.length - 1];
}
const estado = corpo => texto(corpo.querySelector('.apuracao-inteira-estado'));
const hoje = caso => { const d = new Date(), dois = n => String(n).padStart(2, '0'); return `apuracao_${caso}_${d.getFullYear()}-${dois(d.getMonth() + 1)}-${dois(d.getDate())}.zip`; };

test('o diálogo explica o que vai e o que fica de fora e só pede o ZIP no clique', async () => {
  const m = mesa(); const corpo = await abrir(m);
  assert.ok(corpo, 'o diálogo abre');
  const dialogo = corpo.closest('dialog');
  assert.match(texto(dialogo), /^Baixar a apuração inteira Apuração · Alfa /);
  const listas = [...corpo.querySelectorAll('.apuracao-inteira-lista')].map(l => [...l.querySelectorAll('li')].map(texto));
  assert.equal(listas.length, 2);
  assert.ok(listas[0].some(i => /documentos originais/.test(i)) && listas[0].some(i => /SHA-256/.test(i)), 'o que vai');
  assert.ok(listas[1].some(i => /fonte protegida/.test(i)) && listas[1].some(i => /lixeira/.test(i)) && listas[1].some(i => /gasto com a IA/.test(i)), 'o que fica de fora');
  assert.match(texto(corpo), /Guarde-o como guardaria os próprios documentos/);
  assert.match(texto(corpo), /COMO_CONFERIR\.txt/);
  assert.ok(por(corpo, 'Baixar (ZIP)')); assert.ok(por(corpo, 'Fechar'));
  assert.equal(estado(corpo), '');
  assert.deepEqual(m.pedidos(), [], 'abrir não pede nada');
  assert.deepEqual(m.erros, []);
});

test('«Baixar (ZIP)» pede uma vez só a apuração, mostra «Montando o arquivo…» e baixa com o nome da tela e o tamanho', async () => {
  const preso = segurar();
  const m = mesa({resposta: () => preso.promessa}); const corpo = await abrir(m);
  por(corpo, 'Baixar (ZIP)').click(); await m.esperar(6);
  const ocupado = por(corpo, 'Montando o arquivo…');
  assert.ok(ocupado, 'o botão diz que está montando');
  assert.equal(ocupado.getAttribute('aria-disabled'), 'true'); assert.equal(ocupado.getAttribute('aria-busy'), 'true');
  assert.match(estado(corpo), /^Montando o arquivo\. Numa apuração grande, isso leva alguns minutos/);
  ocupado.click(); await m.esperar(4);
  assert.equal(m.pedidos().length, 1, 'o segundo clique não pede outro ZIP');
  assert.deepEqual(m.pedidos()[0].dados, {caso: 'alfa'}, 'só a apuração vai no pedido');
  preso.soltar({size: 3.5 * MEGA}); await m.esperar(10);
  const baixados = m.baixados();
  assert.equal(baixados.length, 1);
  assert.equal(baixados[0].nome, hoje('alfa'));
  assert.equal(baixados[0].arquivo.size, 3.5 * MEGA);
  assert.equal(estado(corpo), `Pronto: ${hoje('alfa')} (3,5 MB). Para conferir os arquivos, abra COMO_CONFERIR.txt, que vai dentro dele.`);
  const livre = por(corpo, 'Baixar (ZIP)');
  assert.ok(livre, 'o botão volta'); assert.equal(livre.getAttribute('aria-disabled'), null);
  assert.equal(m.janela.ApuracaoInteira.ocupado(), false);
  assert.deepEqual(m.erros, []);
});

test('a recusa do servidor aparece no diálogo, com «✕», e dá para tentar de novo', async () => {
  let vez = 0;
  const m = mesa({resposta: () => { vez += 1; if (vez === 1) throw Erro(GRANDE, 'apuracao_inteira_grande_demais', {parametros: {limite: 512}}); return {size: 2048}; }});
  const corpo = await abrir(m);
  por(corpo, 'Baixar (ZIP)').click(); await m.esperar(10);
  const alerta = corpo.querySelector('[role="alert"]');
  assert.ok(alerta, 'a falha é um alerta');
  assert.equal(texto(alerta), `✕ ${GRANDE}`);
  assert.equal(estado(corpo), '');
  assert.equal(m.baixados().length, 0);
  por(corpo, 'Baixar (ZIP)').click(); await m.esperar(10);
  assert.equal(corpo.querySelector('[role="alert"]'), null, 'a falha some na nova tentativa');
  assert.equal(m.baixados().length, 1);
  assert.match(estado(corpo), /^Pronto: apuracao_alfa_.* \(2 KB\)\./);
});

test('sem conexão, a frase diz o que fazer; erro da própria página vira a frase genérica', async () => {
  const m = mesa(); const corpo = await abrir(m);
  const original = m.janela.fetch;
  m.janela.fetch = async (rota, opcoes) => { if (String(rota).endsWith(OPERACAO)) throw new TypeError('Failed to fetch'); return original(rota, opcoes); };
  por(corpo, 'Baixar (ZIP)').click(); await m.esperar(10);
  assert.equal(texto(corpo.querySelector('[role="alert"]')),
    '✕ Sem conexão com o servidor. Tente de novo; se a apuração for muito grande, peça ao administrador da Mesa uma cópia completa.');
  m.janela.fetch = original;
  m.avaliar('globalThis.download = () => { throw new TypeError("x is not a function"); };');
  por(corpo, 'Baixar (ZIP)').click(); await m.esperar(10);
  assert.equal(texto(corpo.querySelector('[role="alert"]')), '✕ Não foi possível completar a operação.', 'nunca o texto técnico');
});

test('fechar o diálogo não cancela: o arquivo chega e é baixado; abrir de novo mostra a espera, sem outro pedido', async () => {
  const preso = segurar();
  const m = mesa({resposta: () => preso.promessa});
  const primeiro = await abrir(m);
  por(primeiro, 'Baixar (ZIP)').click(); await m.esperar(6);
  por(primeiro, 'Fechar').click(); await m.esperar(6);
  assert.equal(primeiro.closest('dialog')?.isConnected ?? false, false, 'o diálogo fechou');
  const segundo = await abrir(m);
  assert.ok(por(segundo, 'Montando o arquivo…'), 'a espera continua à vista');
  por(segundo, 'Montando o arquivo…').click(); await m.esperar(4);
  assert.equal(m.pedidos().length, 1);
  preso.soltar({size: 10 * MEGA}); await m.esperar(10);
  assert.equal(m.baixados().length, 1, 'um download só');
  assert.match(estado(segundo), /^Pronto: apuracao_alfa_.* \(10 MB\)\./);
  assert.deepEqual(m.erros, []);
});

test('com outra apuração sendo montada, esta espera e não pede nada; quando aquela termina, o botão volta', async () => {
  const preso = segurar();
  const m = mesa({resposta: dados => (dados.caso === 'alfa' ? preso.promessa : {size: 1})});
  const alfa = await abrir(m);
  por(alfa, 'Baixar (ZIP)').click(); await m.esperar(6);
  por(alfa, 'Fechar').click(); await m.esperar(6);   // o diálogo é modal: o de outra apuração só abre depois deste fechar
  const beta = await abrir(m, 'beta', 'Beta');
  assert.equal(estado(beta), 'Outra apuração está sendo montada nesta janela. Espere ela terminar para baixar esta.');
  const parado = por(beta, 'Baixar (ZIP)');
  assert.equal(parado.getAttribute('aria-disabled'), 'true'); assert.equal(parado.getAttribute('aria-busy'), null);
  parado.click(); await m.esperar(4);
  assert.deepEqual(m.pedidos().map(p => p.dados.caso), ['alfa']);
  preso.soltar({size: 1}); await m.esperar(10);
  assert.equal(por(beta, 'Baixar (ZIP)').getAttribute('aria-disabled'), null);
  assert.equal(estado(beta), '', 'o resultado da outra apuração não aparece aqui');
});

test('quem não alcança a rota lê a explicação, mas não recebe o botão', async () => {
  const m = mesa({pode: operacao => operacao !== 'apuracao-exportar-inteira'});
  const corpo = await abrir(m);
  assert.equal(por(corpo, 'Baixar (ZIP)'), undefined);
  assert.match(texto(corpo), /Só o dono da redação baixa a apuração inteira\./);
  assert.ok(por(corpo, 'Fechar'));
  assert.deepEqual(m.pedidos(), []);
});

test('em inglês: o diálogo, o tamanho e a recusa pelo código', async () => {
  let vez = 0;
  const m = mesa({idioma: 'en', resposta: () => { vez += 1; if (vez === 1) throw Erro(GRANDE, 'apuracao_inteira_grande_demais', {parametros: {limite: 512}}); return {size: 3.5 * MEGA}; }});
  const corpo = await abrir(m);
  assert.match(texto(corpo.closest('dialog')), /^Download the whole investigation Investigation · Alfa /);
  assert.ok(por(corpo, 'Download (ZIP)'));
  assert.match(texto(corpo), /What goes in .* What stays out/);
  por(corpo, 'Download (ZIP)').click(); await m.esperar(10);
  assert.equal(texto(corpo.querySelector('[role="alert"]')),
    '✕ The whole investigation would go over 512 MB and cannot be downloaded here. Ask the Vlado administrator for a full copy (they use the backup, backup.py).');
  por(corpo, 'Download (ZIP)').click(); await m.esperar(10);
  assert.equal(estado(corpo), `Done: ${hoje('alfa')} (3.5 MB). To check the files, open COMO_CONFERIR.txt, which is inside it.`);
});

test('o nome do arquivo e o tamanho', () => {
  const m = mesa();
  const A = m.janela.ApuracaoInteira;
  assert.equal(A.nomeDoArquivo('alfa', new Date(2026, 11, 4, 23, 59)), 'apuracao_alfa_2026-12-04.zip');
  assert.equal(A.nomeDoArquivo('beta_2', new Date(2027, 0, 9, 0, 1)), 'apuracao_beta_2_2027-01-09.zip');
  assert.deepEqual([0, 1, 1024, 1536, MEGA - 1, MEGA, 3.5 * MEGA, 512 * MEGA].map(A.tamanho),
    ['1 KB', '1 KB', '1 KB', '2 KB', '1 MB', '1 MB', '3,5 MB', '512 MB']);
});
