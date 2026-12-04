'use strict';
// A mudança da lista de sites fica presa à apuração em que nasceu (B1 da Coruja sobre o 9bab65d), num navegador de verdade contra o servidor de verdade.
// Duas apurações («alfa» e «beta», cada uma com dois sites), uma resposta de `fontes-web-sites` SEGURADA pelo navegador (o servidor já aplicou a mudança; a resposta chega depois):
//   1. adicionar em Alfa, ir para Beta, soltar a resposta: o cartão de Beta continua com os sites de Beta, e o Remover clicado ali tira o site de Beta e só dele;
//   2. adicionar em Beta, ir para Alfa, soltar: o cartão de Alfa continua com os de Alfa;
//   3. remover em Alfa com a resposta segurada e o diálogo ainda aberto, ir para Beta (o diálogo fecha), soltar: Beta intacta;
//   4. diálogo de remover aberto, sem confirmar, e a troca de apuração: o diálogo fecha sozinho e nada é removido.
// Uso: node qa_varios_sites_troca.cjs '<json>' com {porta, origem, login, senha, capturas?}. Sem argumento não faz nada. O que o servidor guardou se confere no teste Python. Dados sintéticos; nada sai para a rede.
const assert = require('node:assert/strict');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const LIMITE = 40000;
const texto = async (page, seletor) => (await page.textContent(seletor)).replace(/\s+/g, ' ').trim();
const dominios = page => page.locator('#fontes-web-sites .sites-dominio').allTextContents();

(async () => {
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({viewport: {width: 1440, height: 1000}, locale: 'pt-BR'});
    await ctx.addInitScript(() => { try { localStorage.setItem('vlado-idioma', 'pt'); } catch (_) { /* sem armazenamento */ } });
    // A resposta de `fontes-web-sites` pode ser segurada: o pedido vai ao servidor na hora (a mudança acontece), a resposta só volta à página quando `soltar()` é chamado.
    let segurar = null, chegou = null, soltar = null;
    const prender = () => { segurar = new Promise(resolver => { soltar = () => { segurar = null; resolver(); }; }); chegou = new Promise(resolver => { prender.avisar = resolver; }); };
    await ctx.route(`${args.origem}/**`, async rota => { try {
      const pedido = rota.request(), endereco = new URL(pedido.url());
      const resposta = await rota.fetch({url: `http://127.0.0.1:${args.porta}${endereco.pathname}${endereco.search}`, headers: {...pedido.headers(), host: new URL(args.origem).host}, maxRedirects: 0});
      if (endereco.pathname === '/api/fontes-web-sites' && segurar) { const espera = segurar; prender.avisar?.(); await espera; }
      await rota.fulfill({response: resposta});
    } catch (_) { /* a página fechou com o pedido em voo */ } });
    const page = await ctx.newPage();
    const erros = []; page.on('pageerror', erro => erros.push(erro.message));
    await page.goto(`${args.origem}/entrar`);
    await page.fill('#entrar-login', args.login); await page.fill('#entrar-senha', args.senha);
    await Promise.all([page.waitForURL(url => url.pathname === '/' || url.pathname === '/index.html'), page.click('#entrar-enviar')]);
    await page.waitForSelector('#inicio-nova', {timeout: LIMITE});

    const ir = async (caso, esperados) => {
      try { await page.locator(`#contexto-caso option[value="${caso}"]`).waitFor({state: 'attached', timeout: LIMITE}); }
      catch (erro) { throw new Error(`a apuração ${caso} não está na lista: ${JSON.stringify(await page.evaluate(() => [...document.querySelectorAll('#contexto-caso option')].map(o => o.value)))} | ${page.url()}`); }
      await page.selectOption('#contexto-caso', caso);
      await page.evaluate(() => window.showArea('documentos'));
      await page.waitForFunction(lista => { const l = [...document.querySelectorAll('#fontes-web-sites .sites-dominio')].map(n => n.textContent); return !document.getElementById('fontes-web').hidden && JSON.stringify(l) === JSON.stringify(lista); }, esperados, {timeout: LIMITE});
    };
    // Troca de apuração por dentro (o seletor fica inerte com o diálogo aberto): o mesmo evento que o seletor dispara
    const irPorDentro = async caso => { await page.evaluate(c => { const s = document.getElementById('contexto-caso'); s.value = c; s.dispatchEvent(new Event('change', {bubbles: true})); }, caso); };
    const adicionarSegurando = async (dominio) => {
      prender();
      await page.fill('#sites-dominio', dominio); await page.click('#fontes-web-sites .sites-adicionar');
      await chegou;   // o servidor já respondeu; a página ainda não viu a resposta
    };
    const calma = () => page.waitForTimeout(600);   // dá tempo de uma resposta errada (se houvesse) ser desenhada

    // ---- 1. adicionar em Alfa (resposta segurada), ir para Beta, soltar
    await ir('alfa', ['alfa.exemplo.gov.br', 'alfa2.exemplo.gov.br']);
    await adicionarSegurando('alfa3.exemplo.gov.br');
    await ir('beta', ['beta.exemplo.gov.br', 'beta2.exemplo.gov.br']);
    soltar(); await calma();
    assert.deepEqual(await dominios(page), ['beta.exemplo.gov.br', 'beta2.exemplo.gov.br'], 'a resposta atrasada de Alfa não entra no cartão de Beta');
    assert.match(await texto(page, '#fontes-web-sites .sites-contador'), /^2 de 10$/);
    assert.equal(await page.locator('#sites-dominio').isEnabled(), true, 'o editor de Beta não ficou preso na mudança de Alfa');
    assert.doesNotMatch(await texto(page, '#fontes-web-sites .sites-status'), /alfa3/);
    // o Remover clicado em Beta tira o site de Beta, e só ele
    await page.click('#fontes-web-sites .sites-linha:has-text("beta2.exemplo.gov.br") .sites-remover');
    await page.waitForSelector('dialog[open]');
    assert.match(await texto(page, 'dialog[open]'), /Remover beta2\.exemplo\.gov\.br da lista\?/);
    await page.click('dialog[open] button:has-text("Remover")');
    await page.waitForFunction(() => /saiu da lista/.test(document.querySelector('#fontes-web-sites .sites-status')?.textContent || ''), null, {timeout: LIMITE});
    assert.deepEqual(await dominios(page), ['beta.exemplo.gov.br']);

    // ---- 2. o outro sentido: adicionar em Beta (segurada), ir para Alfa, soltar
    await adicionarSegurando('beta3.exemplo.gov.br');
    await ir('alfa', ['alfa.exemplo.gov.br', 'alfa2.exemplo.gov.br', 'alfa3.exemplo.gov.br']);
    soltar(); await calma();
    assert.deepEqual(await dominios(page), ['alfa.exemplo.gov.br', 'alfa2.exemplo.gov.br', 'alfa3.exemplo.gov.br'], 'a resposta atrasada de Beta não entra no cartão de Alfa');
    assert.equal(await page.locator('#sites-dominio').isEnabled(), true);

    // ---- 3. remover em Alfa com a resposta segurada, trocar para Beta com o diálogo ainda aberto, soltar
    await ir('beta', ['beta.exemplo.gov.br', 'beta3.exemplo.gov.br']);
    await ir('alfa', ['alfa.exemplo.gov.br', 'alfa2.exemplo.gov.br', 'alfa3.exemplo.gov.br']);
    prender();
    await page.click('#fontes-web-sites .sites-linha:has-text("alfa3.exemplo.gov.br") .sites-remover');
    await page.waitForSelector('dialog[open]');
    await page.click('dialog[open] button:has-text("Remover")');
    await chegou;
    await irPorDentro('beta');
    await page.waitForFunction(() => !document.querySelector('dialog[open]'), null, {timeout: LIMITE});   // trocar de apuração fecha o diálogo
    await page.waitForFunction(() => JSON.stringify([...document.querySelectorAll('#fontes-web-sites .sites-dominio')].map(n => n.textContent)) === JSON.stringify(['beta.exemplo.gov.br', 'beta3.exemplo.gov.br']), null, {timeout: LIMITE});
    soltar(); await calma();
    assert.deepEqual(await dominios(page), ['beta.exemplo.gov.br', 'beta3.exemplo.gov.br'], 'a remoção de Alfa, ao chegar, não mexe no cartão de Beta');
    assert.equal(await page.locator('#fontes-web-sites .sites-linha .sites-remover').count(), 2);

    // ---- 4. o diálogo aberto e a troca de apuração: fecha sozinho, nada é removido
    await ir('alfa', ['alfa.exemplo.gov.br', 'alfa2.exemplo.gov.br']);
    await page.click('#fontes-web-sites .sites-linha:has-text("alfa2.exemplo.gov.br") .sites-remover');
    await page.waitForSelector('dialog[open]');
    await irPorDentro('beta');
    await page.waitForFunction(() => !document.querySelector('dialog[open]'), null, {timeout: LIMITE});
    await page.waitForFunction(() => JSON.stringify([...document.querySelectorAll('#fontes-web-sites .sites-dominio')].map(n => n.textContent)) === JSON.stringify(['beta.exemplo.gov.br', 'beta3.exemplo.gov.br']), null, {timeout: LIMITE});
    assert.equal(await page.locator('#fontes-web-sites .sites-linha').count(), 2);
    assert.equal(await page.locator('#sites-dominio').isEnabled(), true);
    assert.deepEqual(erros, []);
    await ctx.close();
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify({ok: true}));
})().catch(erro => { console.error(erro.stack || erro); process.exit(1); });
