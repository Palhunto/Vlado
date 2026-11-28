'use strict';
// O aviso de sigilo na Nova apuração no modo LOCAL, num navegador de verdade contra o servidor de verdade (test_aviso_sigilo_local_navegador.py o chama).
// O modo local não tem /api/sessao: a versão do aviso vem de /api/integracao. Antes de qualquer envio, no passo 2 da Nova apuração, a caixa do aviso está à vista e a área de envio
// bloqueada (spec 1959449), mesmo com a aba "Pesquisar no conteúdo" ativa de antes; marcada a caixa, o envio é aceito sem recusa.
// Uso: node qa_sigilo_local.cjs '<json>' com {porta, origem, capturas?}. Sem argumento não faz nada. Dados sintéticos.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const LIMITE = 40000;

(async () => {
  const pasta = fs.mkdtempSync(path.join(os.tmpdir(), 'sigilo_local_'));
  const arquivo = path.join(pasta, 'relatorio_sintetico.txt');
  fs.writeFileSync(arquivo, 'Relatório sintético da obra. Valor 123.\n');
  const browser = await chromium.launch();
  const resultado = {};
  try {
    const ctx = await browser.newContext({viewport: {width: 1440, height: 900}, locale: 'pt-BR'});
    await ctx.addInitScript(() => { try { localStorage.setItem('vlado-idioma', 'pt'); } catch (_) { /* sem armazenamento */ } });
    const page = await ctx.newPage();
    const erros = [], recusas = [];
    page.on('pageerror', erro => erros.push(erro.message));
    page.on('response', async r => { if (r.request().method() === 'POST' && r.status() >= 400 && r.url().includes('/api/')) recusas.push(`${r.url()} ${r.status()} ${(await r.text().catch(() => '')).slice(0, 200)}`); });
    await page.goto(args.origem);
    await page.locator('#area-inicio').waitFor({state: 'visible', timeout: LIMITE});
    assert.equal(await page.evaluate(() => document.body.dataset.modo), 'local', 'o servidor está no modo local');
    // a aba "Pesquisar no conteúdo" fica ativa de antes
    await page.evaluate(() => { window.showArea('documentos'); document.getElementById('mesa-aba-pesquisa').click(); window.showArea('inicio'); });
    await page.waitForSelector('#inicio-nova', {timeout: LIMITE});
    await page.evaluate(() => document.getElementById('inicio-nova').click());
    await page.waitForSelector('#area-nova:not([hidden])');
    await page.fill('#nova-nome', `Obra local ${Date.now()}`);
    await page.click('#nova-continuar');
    await page.waitForSelector('#area-documentos:not([hidden])');
    // antes de qualquer envio: o acervo à vista, a caixa à vista e a área bloqueada
    await page.waitForSelector('#mesa-acervo:not([hidden])', {timeout: LIMITE});
    await page.waitForSelector('#docs-sigilo-caixa', {state: 'visible', timeout: LIMITE});
    assert.equal(await page.isChecked('#docs-sigilo-caixa'), false, 'a caixa começa desmarcada');
    assert.equal(await page.getAttribute('#documentos-zona', 'aria-disabled'), 'true', 'a área de envio começa bloqueada');
    if (args.capturas) { fs.mkdirSync(args.capturas, {recursive: true}); await page.screenshot({path: path.join(args.capturas, 'sigilo-local-passo2.png')}); }
    await page.setInputFiles('#documentos-zona input[type="file"]', arquivo);
    await page.waitForTimeout(800);
    assert.equal(await page.evaluate(() => /^apuracao_[0-9a-f]{32}$/.test(window.contextoCaso?.() || '')), false, 'bloqueada: o arquivo escolhido não cria a apuração');
    // marcada a caixa, o envio é aceito, sem recusa
    await page.check('#docs-sigilo-caixa');
    assert.equal(await page.getAttribute('#documentos-zona', 'aria-disabled'), null, 'com a caixa marcada a área libera');
    await page.setInputFiles('#documentos-zona input[type="file"]', arquivo);
    await page.waitForFunction(() => /^apuracao_[0-9a-f]{32}$/.test(window.contextoCaso?.() || ''), null, {timeout: 60000});
    assert.deepEqual(recusas, [], 'nenhuma recusa do servidor (nem aviso_sigilo_pendente)');
    assert.deepEqual(erros, []);
    resultado.ok = true;
    await ctx.close();
  } finally {
    await browser.close();
    fs.rmSync(pasta, {recursive: true, force: true});
  }
  console.log(JSON.stringify(resultado));
})().catch(erro => { console.error(erro.stack || erro); process.exit(1); });
