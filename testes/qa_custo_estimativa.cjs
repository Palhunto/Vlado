'use strict';
// P94, o custo com estimativa num navegador de verdade contra o servidor de verdade (test_custo_estimativa_navegador.py o chama):
//  1. a conversa parada pela queda no meio do fluxo: «Parou na etapa 1 de N · R$ X até aqui · inclui estimativa», com a explicação à vista; a lista de conversas e a linha «Uso da API» também;
//  2. a retomada até o fim: «Custo desta análise: … · inclui estimativa»; nos detalhes técnicos só a chamada cortada explica, e as seguintes dizem que o total inclui estimativa;
//  3. a conversa sem queda: nada de marca nem de explicação;
//  4. nos dois temas, a 1440 e a 375 px: contraste AA (4,5:1) do texto novo e sem rolagem horizontal; e uma volta em inglês.
// Uso: node qa_custo_estimativa.cjs '<json>' com {porta, caso, parada, concluida, limpa, saida?}. `saida` é uma pasta onde ficam as capturas. Sem argumento não faz nada.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const ORIGEM = `http://127.0.0.1:${args.porta}`;
const NOTA = 'Uma chamada cortada no meio não informou o uso; a entrada foi estimada para o limite não deixar passar.';
const NOTA_EN = 'A call cut off partway did not report its usage; the input was estimated so that it still counts against the limit.';
const VALOR = '(?:menos de )?R\\$ [\\d.]+,\\d{2}';

// Contraste do texto contra o fundo que de fato está atrás dele (sobe pelos ancestrais até uma cor opaca; a cor do texto com alfa se compõe sobre esse fundo).
const medir = seletor => {
  const analisar = cor => { const m = cor.match(/rgba?\(([^)]+)\)/); if (!m) return null; const [r, g, b, a = 1] = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return {r, g, b, a}; };
  const luz = ({r, g, b}) => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const fundoDe = no => { for (let e = no; e; e = e.parentElement) { const c = analisar(getComputedStyle(e).backgroundColor); if (c && c.a > 0.99) return c; } return {r: 255, g: 255, b: 255, a: 1}; };
  return [...document.querySelectorAll(seletor)].filter(e => e.getClientRects().length).map(e => {
    const fundo = fundoDe(e), c = analisar(getComputedStyle(e).color) || {r: 0, g: 0, b: 0, a: 1};
    const real = {r: c.r * c.a + fundo.r * (1 - c.a), g: c.g * c.a + fundo.g * (1 - c.a), b: c.b * c.a + fundo.b * (1 - c.a)};
    const [a, b] = [luz(real), luz(fundo)].sort((x, y) => y - x);
    const tamanho = parseFloat(getComputedStyle(e).fontSize), negrito = Number(getComputedStyle(e).fontWeight) >= 700;
    return {seletor, razao: Math.round((a + 0.05) / (b + 0.05) * 100) / 100, minimo: tamanho >= 24 || (tamanho >= 18.66 && negrito) ? 3 : 4.5, texto: (e.textContent || '').trim().slice(0, 40)};
  });
};
const plano = texto => texto.replace(/\s+/g, ' ').trim();

(async () => {
  const browser = await chromium.launch();
  const resultado = {contrastes: [], capturas: [], voltas: 0};
  if (args.saida) fs.mkdirSync(args.saida, {recursive: true});
  try {
    for (const volta of [{tema: 'light', largura: 1440}, {tema: 'dark', largura: 1440}, {tema: 'light', largura: 375}, {tema: 'dark', largura: 375}, {tema: 'light', largura: 1440, en: true}]) {
      const {tema, largura, en} = volta, onde = `${tema} ${largura}${en ? ' en' : ''}`;
      const ctx = await browser.newContext({viewport: {width: largura, height: largura === 375 ? 800 : 1000}, locale: 'pt-BR', colorScheme: tema});
      await ctx.addInitScript(([t, i]) => { try { localStorage.setItem('vlado-idioma', i); localStorage.setItem('apuracao:tema', t); } catch (_) { /* sem armazenamento */ } }, [tema, en ? 'en' : 'pt']);
      const page = await ctx.newPage();
      const erros = [];
      page.on('pageerror', erro => erros.push(erro.message));
      const abrir = async conversa => {
        await page.goto(ORIGEM);
        await page.locator('#area-inicio').waitFor({state: 'visible', timeout: 20000});
        await page.selectOption('#contexto-caso', args.caso);
        await page.evaluate(() => window.areaMesa.ir('codex'));
        await page.locator('#area-codex').waitFor({state: 'visible'});
        await page.locator(`#codex-conversa option[value="${conversa}"]`).waitFor({state: 'attached', timeout: 20000});
        await page.evaluate(() => { document.getElementById('codex-acervo').open = true; });
        await page.selectOption('#codex-conversa', conversa);
        await page.waitForFunction(() => document.querySelectorAll('#codex-atividades li').length > 1, null, {timeout: 20000});
      };
      const opcao = async conversa => plano(await page.locator(`#codex-conversa option[value="${conversa}"]`).textContent());
      const usos = async () => (await page.locator('#codex-atividades li').allTextContents()).map(plano).filter(x => /^(Uso da API|API usage)/.test(x));
      const conferir = async (alvo, nome) => {
        await page.evaluate(() => { document.getElementById('codex-andamento').open = true; });
        resultado.contrastes.push(...await page.evaluate(medir, '#codex-execucao-gasto, #codex-custo-final, .custo-estimativa-nota, .custo-estimativa-marca'));
        const rolagem = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert.ok(rolagem <= 0, `${nome} ${onde}: rolagem horizontal de ${rolagem} px`);
        for (const nota of await page.locator('.custo-estimativa-nota:visible').all()) {
          const caixa = await nota.boundingBox();
          assert.ok(caixa.x >= 0 && caixa.x + caixa.width <= largura + 0.5, `${nome} ${onde}: a explicação cabe na tela`);
          assert.equal(await nota.evaluate(e => !!e.closest('[aria-hidden="true"], [inert]')), false, 'o leitor de tela alcança a explicação');
        }
        await page.evaluate(() => { document.getElementById('codex-andamento').open = false; });
        if (args.saida && !en) {
          await alvo.scrollIntoViewIfNeeded();
          const arquivo = path.join(args.saida, `${nome}-${largura}-${tema === 'light' ? 'claro' : 'escuro'}.png`);
          await page.screenshot({path: arquivo});
          resultado.capturas.push(arquivo);
        }
      };

      // 1. parada pela queda
      await abrir(args.parada);
      const gasto = page.locator('#codex-execucao-gasto');
      await gasto.waitFor({state: 'visible', timeout: 20000});
      assert.match(plano(await gasto.innerText()), en ? new RegExp(`^Stopped at stage 1 of \\d+ · (?:less than )?R\\$ [\\d.,]+ so far · includes an estimate ${NOTA_EN.replace(/\./g, '\\.')}$`)
        : new RegExp(`^Parou na etapa 1 de \\d+ · ${VALOR} até aqui · inclui estimativa ${NOTA.replace(/\./g, '\\.')}$`), onde);
      assert.match(await opcao(args.parada), en ? / · includes an estimate$/ : / · inclui estimativa$/, onde);
      assert.match(plano(await gasto.ariaSnapshot()), en ? /includes an estimate.*did not report its usage/ : /inclui estimativa.*não informou o uso/, 'a árvore de acessibilidade traz a marca e a explicação');
      const cortadas = await usos();
      assert.equal(cortadas.length, 1, onde);
      assert.ok(cortadas[0].endsWith(en ? ` · includes an estimate ${NOTA_EN}` : ` · inclui estimativa ${NOTA}`), cortadas[0]);
      if (en) assert.match(cortadas[0], /^API usage · .*analysis total: input \d+, output \d+, cache \d+/, 'a linha do uso, com o valor no fim, também sai em inglês');
      await conferir(gasto, 'parada');

      // 2. retomada até o fim
      await abrir(args.concluida);
      const final = page.locator('#codex-custo-final');
      await final.waitFor({state: 'visible', timeout: 20000});
      assert.match(plano(await final.innerText()), en ? /^Cost of this analysis: .* · includes an estimate A call cut off partway/ : new RegExp(`^Custo desta análise: ${VALOR} · inclui estimativa ${NOTA.replace(/\./g, '\\.')}$`), onde);
      const linhas = await usos();
      assert.ok(linhas.length > 1, 'a retomada fez chamadas depois da cortada');
      assert.equal(linhas.filter(x => x.includes(en ? NOTA_EN : NOTA)).length, 1, 'só a chamada cortada explica');
      assert.ok(linhas[0].includes(en ? NOTA_EN : NOTA), 'a cortada é a primeira');
      for (const x of linhas.slice(1)) assert.ok(x.endsWith(en ? ' · the total includes an estimate' : ' · o total inclui estimativa'), x);
      await conferir(final, 'concluida');
      if (args.saida && largura === 1440 && !en) {
        await page.evaluate(() => { document.getElementById('codex-andamento').open = true; });
        await page.locator('#codex-atividades .custo-estimativa-nota').first().scrollIntoViewIfNeeded();
        const arquivo = path.join(args.saida, `detalhes-${largura}-${tema === 'light' ? 'claro' : 'escuro'}.png`);
        await page.screenshot({path: arquivo});
        resultado.capturas.push(arquivo);
      }

      // 3. sem queda: nada muda
      await abrir(args.limpa);
      await final.waitFor({state: 'visible', timeout: 20000});
      assert.match(plano(await final.innerText()), en ? /^Cost of this analysis: (?:less than )?R\$ [\d.,]+$/ : new RegExp(`^Custo desta análise: ${VALOR}$`), onde);
      assert.doesNotMatch(await opcao(args.limpa), /estimativa|estimate/);
      assert.equal(await page.locator('#area-codex .custo-estimativa-nota, #area-codex .custo-estimativa-marca').count(), 0, 'sem marca, nada muda');
      assert.deepEqual(erros, [], 'nenhum erro de página');
      resultado.voltas += 1;
      await ctx.close();
    }
    const ruins = resultado.contrastes.filter(c => c.razao < c.minimo);
    assert.deepEqual(ruins, [], `contraste abaixo do mínimo: ${JSON.stringify(ruins)}`);
    assert.ok(resultado.contrastes.length >= 12, 'o contraste foi medido nos dois temas');
    console.log(JSON.stringify({...resultado, contrastes: resultado.contrastes.length, menorContraste: Math.min(...resultado.contrastes.map(c => c.razao))}));
  } finally { await browser.close(); }
})().catch(erro => { console.error(erro.stack || erro.message || erro); process.exit(1); });
