// Os formulários com senha da página Entrar, num Chromium de verdade, com a API lenta (chamado por
// test_entrar_corrida_navegador.py). A página é a interface/ do disco, servida pelo próprio Playwright numa origem
// sintética; as rotas /api/* são simuladas, e a que a página espera antes de ficar pronta demora `atraso` ms. "/" é uma página mínima.
// Sem servidor, sem conta e sem rede: só dados sintéticos.
//
// Em cada cenário, o roteiro faz o que uma pessoa rápida faz (ou o preenchimento automático): abre a página, preenche e envia
// logo, sem esperar a página terminar de carregar os dados. Confere duas coisas:
//   1. nenhum segredo (senha, confirmação, código, e-mail) vai em URL nenhuma: nem na final, nem em navegação ou pedido no meio;
//   2. o envio chega ao fim pela API (o POST do fluxo): a Mesa ("/") ou a confirmação da própria tela.
// Escreve um JSON por linha, {"cenario", "ok", "problemas"}, e sai com 1 se algum cenário falhar.
// Uso: node qa_entrar_corrida.cjs '{"raiz": "<raiz do repositório>", "atraso": 1500}'
const fs = require('fs');
const path = require('path');
const {chromium} = require('playwright');

const entrada = JSON.parse(process.argv[2] || '{}');
const RAIZ = entrada.raiz || path.resolve(__dirname, '..');
const ATRASO = Number(entrada.atraso ?? 1500);
const ORIGEM = 'http://127.0.0.1:59999';
const LIMITE = ATRASO + 8000;
const TIPOS = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.woff2': 'font/woff2', '.json': 'application/json'};
const MESA = '<!DOCTYPE html><html lang="pt"><head><meta charset="utf-8"><title>Mesa</title></head><body><h1 id="mesa-sintetica">Mesa</h1></body></html>';
const PAGINAS = {'/entrar': 'entrar.html', '/primeiro-acesso': 'entrar.html', '/ativar': 'entrar.html'};
const SENHA = 'senha-sintetica-corrida-123';
const CONFIRMA = SENHA;
const CODIGO = '482913';
const EMAIL = 'pessoa.sintetica@exemplo.invalid';
// Chaves que um envio nativo poria na query (os name dos campos de entrar.html).
const CHAVES = ['password', 'new-password', 'confirm-password', 'otp', 'username', 'email', 'name'];

function arquivoDe(caminho) {
  if (PAGINAS[caminho]) return PAGINAS[caminho];
  if (/^\/(ativar|aceitar|redefinir|confirmar-email)(\/|$)/.test(caminho)) return 'entrar.html';
  return caminho.slice(1);
}

async function cenario(browser, nome, {atrasar = [], api = {}, segredos, envio, passos}) {
  const page = await browser.newPage();
  const urls = [], problemas = [], posts = [];
  page.on('request', pedido => {
    urls.push(pedido.url());
    if (pedido.method() === 'POST' && new URL(pedido.url()).pathname.startsWith('/api/')) posts.push(new URL(pedido.url()).pathname);
  });
  page.on('framenavigated', frame => { if (frame === page.mainFrame()) urls.push(frame.url()); });
  page.on('pageerror', erro => problemas.push(`erro na página: ${erro.message}`));
  const respostas = {'/api/sessao': [401, {}], '/api/entrada': [200, {esqueci_senha: false}], ...api};
  await page.route('**/*', async rota => {
    const url = new URL(rota.request().url());
    if (url.origin !== ORIGEM) return rota.abort();   // nada sai da origem sintética
    if (url.pathname.startsWith('/api/')) {
      if (atrasar.includes(url.pathname)) await new Promise(r => setTimeout(r, ATRASO));
      const [status, corpo] = respostas[url.pathname] || [404, {codigo: 'nao_simulado'}];
      return rota.fulfill({status, contentType: 'application/json', body: JSON.stringify(corpo)});
    }
    if (url.pathname === '/' || url.pathname === '/index.html') return rota.fulfill({status: 200, contentType: TIPOS['.html'], body: MESA});
    const arquivo = path.join(RAIZ, 'interface', arquivoDe(url.pathname));
    if (!arquivo.startsWith(path.join(RAIZ, 'interface')) || !fs.existsSync(arquivo) || fs.statSync(arquivo).isDirectory()) {
      return rota.fulfill({status: 404, body: ''});
    }
    return rota.fulfill({status: 200, contentType: TIPOS[path.extname(arquivo)] || 'application/octet-stream', body: fs.readFileSync(arquivo)});
  });
  try {
    await passos(page);
  } catch (erro) {
    problemas.push(`não chegou ao fim: ${String(erro.message || erro).split('\n')[0]}`);
  }
  // O fim tem de vir do envio pela API (o fetch do entrar.js), e não de uma tela parecida depois de um envio nativo.
  if (!posts.includes(envio)) problemas.push(`o envio não passou pela API: nenhum POST ${envio}`);
  for (const url of urls) {
    const u = new URL(url);
    const vazou = segredos.filter(s => decodeURIComponent(url).includes(s) || url.includes(encodeURIComponent(s)));
    const chaves = CHAVES.filter(c => u.searchParams.has(c));
    if (vazou.length || chaves.length) problemas.push(`segredo na URL ${u.pathname} (${[...chaves, ...vazou.map(() => 'valor')].join(', ')})`);
  }
  await page.close();
  const resultado = {cenario: nome, ok: problemas.length === 0, problemas: [...new Set(problemas)], posts};
  console.log(JSON.stringify(resultado));
  return resultado;
}

const naMesa = page => page.waitForURL(u => new URL(u).pathname === '/', {timeout: LIMITE});
const visivel = (page, seletor) => page.locator(seletor).waitFor({state: 'visible', timeout: LIMITE});

(async () => {
  const browser = await chromium.launch();
  const resultados = [];
  const entrarRapido = async (page, enviar) => {
    await page.goto(`${ORIGEM}/entrar`);
    await page.fill('#entrar-login', 'conta-sintetica');
    await page.fill('#entrar-senha', SENHA);
    await enviar(page);
  };
  for (const lenta of ['/api/entrada', '/api/sessao']) {
    resultados.push(await cenario(browser, `entrar, clique, ${lenta} lenta`, {
      atrasar: [lenta], api: {'/api/entrar': [200, {destino: '/'}]}, segredos: [SENHA], envio: '/api/entrar',
      passos: page => entrarRapido(page, async p => { await Promise.all([naMesa(p), p.click('#entrar-enviar')]); }),
    }));
  }
  resultados.push(await cenario(browser, 'entrar, Enter no campo da senha, /api/entrada lenta', {
    atrasar: ['/api/entrada'], api: {'/api/entrar': [200, {destino: '/'}]}, segredos: [SENHA], envio: '/api/entrar',
    // Com o botão desativado até a página ficar pronta, o Enter cedo não envia nada; quem não viu resposta aperta de novo.
    passos: page => entrarRapido(page, async p => {
      await p.press('#entrar-senha', 'Enter');
      try { await p.waitForURL(u => new URL(u).pathname === '/', {timeout: ATRASO + 1000}); return; } catch (_) { /* segue */ }
      if (new URL(p.url()).pathname !== '/entrar' || await p.inputValue('#entrar-senha') !== SENHA) throw new Error(`depois do Enter a tela foi para ${new URL(p.url()).pathname} e a senha saiu do campo`);
      await Promise.all([naMesa(p), p.press('#entrar-senha', 'Enter')]);
    }),
  }));
  resultados.push(await cenario(browser, 'segundo fator depois da senha', {
    api: {'/api/entrar': [200, {estado: 'segundo_fator'}], '/api/entrar-segundo-fator': [200, {destino: '/'}]}, segredos: [SENHA, CODIGO], envio: '/api/entrar-segundo-fator',
    passos: async page => {
      await entrarRapido(page, p => p.click('#entrar-enviar'));
      await visivel(page, '#fator-codigo');
      await page.fill('#fator-codigo', CODIGO);
      await Promise.all([naMesa(page), page.click('#fator-enviar')]);
    },
  }));
  resultados.push(await cenario(browser, 'ativar a conta, /api/ativacao-consultar lenta', {
    atrasar: ['/api/ativacao-consultar'], api: {'/api/ativacao-consultar': [200, {login: 'conta-sintetica'}], '/api/ativar': [200, {}]},
    segredos: [SENHA, CONFIRMA], envio: '/api/ativar',
    passos: async page => {
      await page.goto(`${ORIGEM}/ativar/tokensinteticodeativacao`);
      await page.fill('#ativar-senha', SENHA);
      await page.fill('#ativar-confirmar', CONFIRMA);
      await page.click('#ativar-enviar');
      await visivel(page, '#ativar-pronto');
    },
  }));
  resultados.push(await cenario(browser, 'primeiro acesso', {
    api: {'/api/primeiro-admin': [200, {}]}, segredos: [SENHA, CONFIRMA], envio: '/api/primeiro-admin',
    passos: async page => {
      await page.goto(`${ORIGEM}/primeiro-acesso`);
      await page.fill('#primeiro-nome', 'Pessoa Sintética');
      await page.fill('#primeiro-login', 'conta-sintetica');
      await page.fill('#primeiro-senha', SENHA);
      await page.fill('#primeiro-confirmar', CONFIRMA);
      await page.click('#primeiro-enviar');
      await visivel(page, '#primeiro-pronto');
    },
  }));
  resultados.push(await cenario(browser, 'redefinir a senha', {
    api: {'/api/senha-redefinir': [200, {}]}, segredos: [SENHA], envio: '/api/senha-redefinir',
    passos: async page => {
      await page.goto(`${ORIGEM}/redefinir/tokensinteticoderedefinir`);
      await page.fill('#redefinir-senha', SENHA);
      await page.click('#redefinir-enviar');
      await visivel(page, '#redefinir-pronto');
    },
  }));
  resultados.push(await cenario(browser, 'esqueci a senha', {
    api: {'/api/entrada': [200, {esqueci_senha: true}], '/api/senha-esqueci': [200, {}]}, segredos: [EMAIL], envio: '/api/senha-esqueci',
    passos: async page => {
      await page.goto(`${ORIGEM}/entrar`);
      await page.click('#entrar-esqueci');
      await page.fill('#esqueci-email', EMAIL);
      await page.click('#esqueci-enviar');
      await visivel(page, '#esqueci-enviado');
    },
  }));
  await browser.close();
  process.exit(resultados.every(r => r.ok) ? 0 : 1);
})().catch(erro => { console.error(erro); process.exit(2); });
