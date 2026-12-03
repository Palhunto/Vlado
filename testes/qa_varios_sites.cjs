'use strict';
// Vários sites por apuração, num navegador de verdade contra o servidor de verdade (test_varios_sites_navegador.py o chama; item 12, P63).
// A dona cria uma apuração «Documentos e sites» pelo passo 1 (dois sites, um com apelido, as recusas na hora), envia o primeiro documento e, no cartão «Sites da apuração» de Documentos, adiciona um terceiro
// site, remove outro pelo diálogo, desfaz, e tenta capturar uma página de fora da lista (recusada antes de qualquer conexão). O que o servidor guardou se confere no teste Python.
// Uso: node qa_varios_sites.cjs '<json>' com {porta, origem, login, senha, capturas?}. Sem argumento não faz nada. Dados sintéticos; nenhuma captura sai para a rede.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const LIMITE = 40000;
const texto = async (page, seletor) => (await page.textContent(seletor)).replace(/\s+/g, ' ').trim();

(async () => {
  const pasta = fs.mkdtempSync(path.join(os.tmpdir(), 'varios_sites_'));
  const arquivo = path.join(pasta, 'relatorio_sintetico.txt');
  fs.writeFileSync(arquivo, 'Relatório sintético da obra. Valor 123.\n');
  const browser = await chromium.launch();
  const resultado = {};
  try {
    const ctx = await browser.newContext({viewport: {width: 1440, height: 1000}, locale: 'pt-BR'});
    await ctx.addInitScript(() => { try { localStorage.setItem('vlado-idioma', 'pt'); } catch (_) { /* sem armazenamento */ } });
    // O servidor fala HTTP e se apresenta como a origem https; esta branch ainda não anuncia o envio em fluxo, e o servidor o aceita.
    await ctx.route(`${args.origem}/**`, async rota => { try {
      const pedido = rota.request(), endereco = new URL(pedido.url());
      const resposta = await rota.fetch({url: `http://127.0.0.1:${args.porta}${endereco.pathname}${endereco.search}`, headers: {...pedido.headers(), host: new URL(args.origem).host}, maxRedirects: 0});
      await rota.fulfill({response: resposta});
    } catch (_) { /* a página fechou com o pedido em voo */ } });
    const page = await ctx.newPage();
    const erros = []; page.on('pageerror', erro => erros.push(erro.message));
    const capturar = async nome => { if (args.capturas) { fs.mkdirSync(args.capturas, {recursive: true}); await page.screenshot({path: path.join(args.capturas, `${nome}.png`)}); } };
    await page.goto(`${args.origem}/entrar`);
    await page.fill('#entrar-login', args.login); await page.fill('#entrar-senha', args.senha);
    await Promise.all([page.waitForURL(url => url.pathname === '/' || url.pathname === '/index.html'), page.click('#entrar-enviar')]);
    await page.waitForSelector('#inicio-nova', {timeout: LIMITE});

    // ---- passo 1: a lista de sites
    const titulo = `Obra com sites ${Date.now()}`;
    await page.evaluate(() => document.getElementById('inicio-nova').click());
    await page.waitForSelector('#area-nova:not([hidden])');
    await page.fill('#nova-nome', titulo);
    await page.check('input[name="nova-fontes"][value="documentos_web"]');
    await page.waitForSelector('#nova-sites:not([hidden])');
    assert.match(await texto(page, '#nova-sites'), /Nenhum site ainda\. Adicione ao menos um\./);
    const adicionar = async (dominio, apelido = '') => { await page.fill('#nova-sites-dominio', dominio); await page.fill('#nova-sites-apelido', apelido); await page.click('#nova-sites .sites-adicionar'); };
    await adicionar('http://vilaserena.sp.gov.br/x');
    assert.match(await texto(page, '#nova-sites .campo-erro'), /^Site inválido/);
    await adicionar('127.0.0.1');
    assert.match(await texto(page, '#nova-sites .campo-erro'), /^Este endereço é interno/);
    await adicionar('vilaserena.sp.gov.br', 'Prefeitura');
    assert.match(await texto(page, '#nova-sites .sites-status'), /^✓ vilaserena\.sp\.gov\.br entrou na lista\.$/);
    await adicionar('vilaserena.sp.gov.br');
    assert.match(await texto(page, '#nova-sites .campo-erro'), /^Este site já está na lista\.$/);
    await adicionar('diariooficial.vilaserena.sp.gov.br');   // subdomínio conta como outro site
    assert.equal(await page.locator('#nova-sites .sites-linha').count(), 2);
    assert.match(await texto(page, '#nova-sites .sites-contador'), /^2 de 10$/);
    await capturar('sites-passo1');
    await page.click('#nova-continuar');
    await page.waitForSelector('#area-documentos:not([hidden])');

    // ---- passo 2: o aviso de sigilo à vista, a área bloqueada; marcada a caixa, o primeiro envio cria a apuração com a lista
    await page.waitForSelector('#docs-sigilo-caixa', {state: 'visible', timeout: LIMITE});
    await page.check('#docs-sigilo-caixa');
    await page.setInputFiles('#documentos-zona input[type="file"]', arquivo);
    await page.waitForFunction(() => /^apuracao_[0-9a-f]{32}$/.test(window.contextoCaso?.() || ''), null, {timeout: 60000});
    resultado.caso = await page.evaluate(() => window.contextoCaso());
    await page.waitForFunction(() => document.querySelector('#nova-etapas-2 [aria-current="step"]')?.textContent.includes('3'), null, {timeout: 120000});

    // ---- o cartão «Sites da apuração»
    await page.evaluate(() => window.showArea('documentos'));
    await page.waitForSelector('#fontes-web:not([hidden]) .sites-linha', {timeout: LIMITE});
    assert.equal(await texto(page, '#fontes-web-titulo'), 'Sites da apuração');
    assert.deepEqual(await page.locator('#fontes-web-sites .sites-dominio').allTextContents(), ['vilaserena.sp.gov.br', 'diariooficial.vilaserena.sp.gov.br']);
    assert.match(await texto(page, '#fontes-web-sites .sites-contador'), /^2 de 10$/);
    assert.equal(await page.locator('#fontes-web-sites .sites-remover').count(), 2, 'a dona pode remover');
    assert.match(await texto(page, '#fontes-web-sites .sites-linha'), /Prefeitura/);
    await capturar('sites-cartao');
    // adicionar depois: sem diálogo, versão nova
    await page.fill('#sites-dominio', 'tce.sp.gov.br'); await page.fill('#sites-apelido', 'Tribunal de Contas'); await page.click('#fontes-web-sites .sites-adicionar');
    try { await page.waitForFunction(() => /Versão 2 dos sites/.test(document.querySelector('#fontes-web-sites .sites-status')?.textContent || ''), null, {timeout: LIMITE}); }
    catch (erro) { throw new Error(`o site não entrou na lista: ${(await page.textContent('#fontes-web-sites')).replace(/\s+/g, ' ').slice(0, 600)} | caso=${await page.evaluate(() => window.contextoCaso())}`); }
    assert.match(await texto(page, '#fontes-web-sites .sites-status'), /^✓ tce\.sp\.gov\.br entrou na lista\. Versão 2 dos sites\.$/);
    assert.equal(await page.locator('#fontes-web-sites .sites-linha').count(), 3);
    // remover depois: diálogo, versão nova, Desfazer
    await page.click('#fontes-web-sites .sites-linha:has-text("tce.sp.gov.br") .sites-remover');
    await page.waitForSelector('dialog[open]');
    assert.match(await texto(page, 'dialog[open]'), /Remover tce\.sp\.gov\.br da lista\?/);
    await page.click('dialog[open] button:has-text("Remover")');
    await page.waitForFunction(() => /saiu da lista\. Versão 3 dos sites/.test(document.querySelector('#fontes-web-sites .sites-status')?.textContent || ''), null, {timeout: LIMITE});
    assert.equal(await page.locator('#fontes-web-sites .sites-linha').count(), 2);
    await capturar('sites-removido');
    await page.click('#fontes-web-sites .sites-desfazer');
    await page.waitForFunction(() => /Versão 4 dos sites/.test(document.querySelector('#fontes-web-sites .sites-status')?.textContent || ''), null, {timeout: LIMITE});
    assert.deepEqual(await page.locator('#fontes-web-sites .sites-dominio').allTextContents(), ['vilaserena.sp.gov.br', 'diariooficial.vilaserena.sp.gov.br', 'tce.sp.gov.br']);
    assert.match(await texto(page, '#fontes-web-sites .sites-linha:has-text("tce.sp.gov.br")'), /Tribunal de Contas/, 'o apelido volta com o site');
    // o histórico, da mais nova para a mais antiga
    await page.click('#fontes-web-historico summary');
    const linhas = await page.locator('#fontes-web-historico-lista li').allTextContents();
    assert.equal(linhas.length, 4); assert.match(linhas[0], /^Versão 4 · .* · .* incluiu tce\.sp\.gov\.br$/); assert.match(linhas[1], /removeu tce\.sp\.gov\.br$/); assert.match(linhas[3], /^Versão 1 · .* · criada com 2 sites$/);
    await capturar('sites-historico');
    // capturar uma página de fora da lista: recusada antes de qualquer conexão, com a mensagem do servidor, sem gravar nada
    await page.fill('#fontes-web-url', 'https://outro-site.exemplo.gov.br/pagina'); await page.click('#fontes-web-capturar');
    await page.waitForSelector('#fontes-web .campo-erro', {timeout: LIMITE});
    assert.match(await texto(page, '#fontes-web .campo-erro'), /Domínio recusado/);
    assert.match(await texto(page, '#fontes-web-status'), /Nada foi registrado/);
    assert.deepEqual(erros, []);
    resultado.titulo = titulo;
    await ctx.close();
  } finally {
    await browser.close();
    fs.rmSync(pasta, {recursive: true, force: true});
  }
  console.log(JSON.stringify(resultado));
})().catch(erro => { console.error(erro.stack || erro); process.exit(1); });
