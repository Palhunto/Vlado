'use strict';
// A recusa do servidor ao lote sem a confirmação do aviso de sigilo (aviso_sigilo_pendente), num navegador de verdade contra o servidor de verdade
// (test_recusa_sigilo_navegador.py o chama). É o caminho que NÃO é o normal: no normal a caixa está à vista e a área bloqueada antes do envio
// (qa_navegacao.confirmarAviso e test_aviso_sigilo_local_navegador exigem isso). Aqui a tela acredita que o aviso já foi confirmado (outra versão do aviso, como
// depois de o texto mudar no servidor com a página aberta), o lote sai, o servidor recusa e nada é cadastrado; a tela traz a caixa de volta com o erro, à vista, a pessoa
// a marca e envia de novo, e o servidor aceita.
// Uso: node qa_recusa_sigilo.cjs '<json>' com {porta, origem}. Sem argumento não faz nada. Dados sintéticos.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const LIMITE = 40000;

(async () => {
  const pasta = fs.mkdtempSync(path.join(os.tmpdir(), 'recusa_sigilo_'));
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
    page.on('response', async r => { if (r.request().method() === 'POST' && r.status() >= 400 && r.url().includes('/api/')) recusas.push({status: r.status(), corpo: (await r.text().catch(() => '')).slice(0, 400)}); });
    await page.goto(args.origem);
    await page.locator('#area-inicio').waitFor({state: 'visible', timeout: LIMITE});
    await page.waitForSelector('#inicio-nova', {timeout: LIMITE});
    await page.evaluate(() => document.getElementById('inicio-nova').click());
    await page.waitForSelector('#area-nova:not([hidden])');
    await page.fill('#nova-nome', `Obra da recusa ${Date.now()}`);
    await page.click('#nova-continuar');
    await page.waitForSelector('#area-documentos:not([hidden])');
    await page.waitForSelector('#docs-sigilo-caixa', {state: 'visible', timeout: LIMITE});   // o normal: a caixa à vista
    // a tela passa a acreditar que um aviso de outra versão já foi confirmado: a caixa some, a área libera e o lote leva a versão errada
    await page.evaluate(() => window.Documentos.sigilo.definir({versao: 999, confirmado: true, confirmado_em_utc: '2026-11-28T00:00:00Z'}, ''));
    assert.equal(await page.locator('#docs-sigilo-caixa').count(), 0, 'a tela acredita que já confirmou: sem caixa');
    assert.equal(await page.getAttribute('#documentos-zona', 'aria-disabled'), null, 'a área está livre');
    await page.setInputFiles('#documentos-zona input[type="file"]', arquivo);
    // o servidor recusa o lote; a caixa volta com o erro, à vista (a aba do acervo), e nada foi cadastrado
    await page.waitForSelector('.docs-sigilo-erro:not([hidden])', {state: 'visible', timeout: LIMITE});
    await page.waitForSelector('#docs-sigilo-caixa', {state: 'visible', timeout: LIMITE});
    assert.equal(await page.isChecked('#docs-sigilo-caixa'), false, 'a caixa volta desmarcada');
    assert.equal(await page.getAttribute('#documentos-zona', 'aria-disabled'), 'true', 'e a área de envio volta a bloquear');
    assert.equal(recusas.length, 1, `uma recusa do servidor: ${JSON.stringify(recusas)}`);
    assert.equal(recusas[0].status, 400);
    assert.match(recusas[0].corpo, /aviso_sigilo_pendente/, 'a recusa é a do aviso de sigilo');
    assert.equal(await page.evaluate(() => /^apuracao_[0-9a-f]{32}$/.test(window.contextoCaso?.() || '')), false, 'recusado: nenhuma apuração foi criada');
    // a pessoa marca a caixa e envia de novo: o servidor aceita
    await page.check('#docs-sigilo-caixa');
    await page.setInputFiles('#documentos-zona input[type="file"]', arquivo);
    await page.waitForFunction(() => /^apuracao_[0-9a-f]{32}$/.test(window.contextoCaso?.() || ''), null, {timeout: 60000});
    assert.equal(recusas.length, 1, 'o reenvio não foi recusado');
    assert.deepEqual(erros, []);
    resultado.ok = true;
    await ctx.close();
  } finally {
    await browser.close();
    fs.rmSync(pasta, {recursive: true, force: true});
  }
  console.log(JSON.stringify(resultado));
})().catch(erro => { console.error(erro.stack || erro); process.exit(1); });
