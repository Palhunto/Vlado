'use strict';
// P94, o custo com estimativa num navegador de verdade contra o servidor de verdade (test_custo_estimativa_navegador.py o chama):
//  1. a conversa parada pela queda no meio do fluxo: «Parou na etapa 1 de N · R$ X até aqui · inclui estimativa», com a explicação à vista; a lista de conversas e a linha «Uso da API» também;
//  2. a retomada até o fim: «Custo desta análise: … · inclui estimativa»; nos detalhes técnicos só a chamada cortada explica, e as seguintes dizem que o total inclui estimativa;
//  3. a conversa sem queda: nada de marca nem de explicação;
//  4. a «Cota do mês» (cartão da barra; no celular, o cabeçalho e a gaveta) e o resumo de retomada dizem o mesmo;
//  5. nos dois temas, a 1440 e a 375 px: contraste AA (4,5:1) do texto novo e sem rolagem horizontal; e uma volta em inglês.
//  Com `contas` (servidor com login): «Seu uso neste mês» e a aba Equipe (gasto de cada pessoa, o da redação e a chave própria).
// Uso: node qa_custo_estimativa.cjs '<json>' com {porta, caso, parada, concluida, limpa, saida?} ou {porta, contas: {login, senha, dona, rui, eva}, saida?}.
// `saida` é uma pasta onde ficam as capturas. Sem argumento não faz nada.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const ORIGEM = `http://127.0.0.1:${args.porta}`;
const NOTA = 'Uma chamada cortada no meio não informou o uso; o que foi enviado e o que já tinha chegado foram estimados para o limite não deixar passar.';
const NOTA_EN = 'A call cut off partway did not report its usage; what was sent and what had already arrived were estimated so that it still counts against the limit.';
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
// A calma antes de medir: a Mesa redesenha o bloco da execução depois de mostrar os eventos (codex.js: o poll espera codex-listar e chama runBlock, e
// custo.js troca o nó da explicação a cada desenho). Espera 500 ms sem mudança em #area-codex; a medida em si é feita numa só page.evaluate, no mesmo nó.
const QUIETO_MS = 500;
async function esperarCalma(page) {
  await page.evaluate(() => {
    if (window.__qaCalma) return;
    const calma = window.__qaCalma = {ultima: performance.now()};
    new MutationObserver(() => { calma.ultima = performance.now(); })
      .observe(document.getElementById('area-codex'), {subtree: true, childList: true, characterData: true, attributes: true});
  });
  await page.waitForFunction(ms => performance.now() - window.__qaCalma.ultima >= ms, QUIETO_MS, {timeout: 20000, polling: 100});
}
// Cada explicação visível, medida de uma vez: a caixa e se um ancestral a esconde do leitor de tela, no mesmo nó (sem .all() seguido de boundingBox()).
const medirNotas = () => [...document.querySelectorAll('.custo-estimativa-nota')].filter(e => {
  const r = e.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden';
}).map(e => { const r = e.getBoundingClientRect(); return {x: r.x, largura: r.width, escondida: !!e.closest('[aria-hidden="true"], [inert]'), texto: (e.textContent || '').trim().slice(0, 40)}; });
const VOLTAS = [{tema: 'light', largura: 1440}, {tema: 'dark', largura: 1440}, {tema: 'light', largura: 375}, {tema: 'dark', largura: 375}, {tema: 'light', largura: 1440, en: true}];
const sufixo = ({tema, largura}) => `${largura}-${tema === 'light' ? 'claro' : 'escuro'}`;
async function novaPagina(browser, {tema, largura, en}, erros) {
  const ctx = await browser.newContext({viewport: {width: largura, height: largura === 375 ? 800 : 1000}, locale: 'pt-BR', colorScheme: tema});
  await ctx.addInitScript(([t, i]) => { try { localStorage.setItem('vlado-idioma', i); localStorage.setItem('apuracao:tema', t); } catch (_) { /* sem armazenamento */ } }, [tema, en ? 'en' : 'pt']);
  const page = await ctx.newPage();
  page.on('pageerror', erro => erros.push(erro.message));
  return {ctx, page};
}
const semRolagem = async (page, onde) => { const r = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth); assert.ok(r <= 0, `${onde}: rolagem horizontal de ${r} px`); };
async function fotografar(page, resultado, nome, volta) {
  if (!args.saida || volta.en) return;
  const arquivo = path.join(args.saida, `${nome}-${sufixo(volta)}.png`);
  await page.screenshot({path: arquivo});
  resultado.capturas.push(arquivo);
}
function concluir(resultado, minimoDeMedidas) {
  const ruins = resultado.contrastes.filter(c => c.razao < c.minimo);
  assert.deepEqual(ruins, [], `contraste abaixo do mínimo: ${JSON.stringify(ruins)}`);
  assert.ok(resultado.contrastes.length >= minimoDeMedidas, `o contraste foi medido nos dois temas (${resultado.contrastes.length})`);
  console.log(JSON.stringify({...resultado, contrastes: resultado.contrastes.length, menorContraste: Math.min(...resultado.contrastes.map(c => c.razao))}));
}

// A cota do mês com a marca: o cartão (na barra; no celular, na gaveta) e, no celular, o cabeçalho.
async function conferirCota(page, volta, resultado) {
  const {largura, en} = volta, marca = en ? 'includes an estimate' : 'inclui estimativa', nota = en ? NOTA_EN : NOTA, onde = `cota ${sufixo(volta)}${en ? ' en' : ''}`;
  if (largura === 375) {
    const cabecalho = page.locator('#mesa-cota-cabecalho');
    await cabecalho.waitFor({state: 'visible'});
    assert.match(plano(await cabecalho.innerText()), new RegExp(`^R\\$ [\\d.,]+ (?:de|of) 50 ${marca}$`), onde);
    assert.equal(await cabecalho.getAttribute('aria-describedby'), 'mesa-cota-estimativa mesa-cota-nota');
    const [c, s, m] = await page.evaluate(ids => ids.map(id => { const r = document.getElementById(id).getBoundingClientRect(); return {x: r.x, width: r.width}; }), ['mesa-cota-cabecalho', 'contexto-caso', 'mesa-menu']);
    assert.ok(c.x + c.width <= largura && s.x + s.width <= c.x + 0.5 && m.x + m.width <= s.x + 0.5, `${onde}: o cabeçalho cabe sem sobrepor (${JSON.stringify({m, s, c})})`);
    resultado.contrastes.push(...await page.evaluate(medir, '#mesa-cota-cabecalho, #mesa-cota-cabecalho .custo-estimativa-marca'));
    await semRolagem(page, onde);
    await fotografar(page, resultado, 'cota-cabecalho', volta);
    await page.click('#mesa-menu');
  }
  const cartao = page.locator('#mesa-cota');
  await page.locator('#mesa-cota-estimativa').waitFor({state: 'visible'});
  await cartao.scrollIntoViewIfNeeded();
  assert.equal(plano(await page.locator('#mesa-cota-estimativa').innerText()), marca, onde);
  assert.equal(plano(await page.locator('#mesa-cota-nota').innerText()), nota, onde);
  assert.match(plano(await cartao.ariaSnapshot()), new RegExp(`${marca}.*${en ? 'did not report' : 'não informou o uso'}`), 'a árvore de acessibilidade traz a marca e a explicação');
  resultado.contrastes.push(...await page.evaluate(medir, '#mesa-cota .custo-estimativa-marca, #mesa-cota-nota, #mesa-cota-valor'));
  await fotografar(page, resultado, 'cota', volta);
  if (args.saida && !en) { const arquivo = path.join(args.saida, `cota-cartao-${sufixo(volta)}.png`); await cartao.screenshot({path: arquivo}); resultado.capturas.push(arquivo); }
  if (largura === 375) await page.keyboard.press('Escape');
  else {
    // numa tela baixa o cartão maior não cobre a navegação nem o perfil
    await page.setViewportSize({width: largura, height: 620});
    const sobra = await page.evaluate(() => {
      const itens = [...document.querySelectorAll('#mesa-sidebar nav :is(a, button)')].filter(b => b.getClientRects().length);
      const fim = itens.at(-1).getBoundingClientRect().bottom, topo = document.getElementById('mesa-cota').getBoundingClientRect().top;
      return {fim, topo};
    });
    assert.ok(sobra.fim <= sobra.topo + 0.5, `${onde}: o cartão não cobre a navegação a 620 px de altura (${JSON.stringify(sobra)})`);
    await page.setViewportSize({width: largura, height: 1000});
  }
}

async function comContas(browser) {
  const resultado = {contrastes: [], capturas: [], voltas: 0};
  const {login, senha, dona, rui, eva} = args.contas;
  for (const volta of VOLTAS) {
    const {largura, en} = volta, marca = en ? 'includes an estimate' : 'inclui estimativa', nota = en ? NOTA_EN : NOTA, onde = `contas ${sufixo(volta)}${en ? ' en' : ''}`;
    const erros = [], {ctx, page} = await novaPagina(browser, volta, erros);
    await page.goto(`${ORIGEM}/entrar`);
    await page.fill('#entrar-login', login);
    await page.fill('#entrar-senha', senha);
    await Promise.all([page.waitForURL(url => url.pathname === '/' || url.pathname === '/index.html', {timeout: 20000}), page.click('#entrar-enviar')]);
    await page.goto(`${ORIGEM}/?area=configuracoes`);
    const uso = page.locator('#area-configuracoes [data-cartao="uso"]');
    await uso.waitFor({state: 'visible', timeout: 20000});
    assert.ok(plano(await uso.innerText()).includes(`${marca} ${nota}`), `${onde}: ${plano(await uso.innerText())}`);
    await uso.scrollIntoViewIfNeeded();
    resultado.contrastes.push(...await page.evaluate(medir, '#area-configuracoes .custo-estimativa-marca, #area-configuracoes .custo-estimativa-nota'));
    await semRolagem(page, `${onde}, minha conta`);
    await fotografar(page, resultado, 'minha-conta', volta);
    await page.click('#conta-aba-equipe');
    const gasto = page.locator('#area-configuracoes [data-cartao="gasto"]');
    await gasto.waitFor({state: 'visible', timeout: 20000});
    const linha = id => page.locator(`#area-configuracoes [data-conta="${id}"]:visible`).first();
    await linha(rui).waitFor();
    const doRui = plano(await linha(rui).innerText()), daEva = plano(await linha(eva).innerText()), daDona = plano(await linha(dona).innerText());
    assert.match(doRui, new RegExp(`${marca}.*(?:dos quais|of which) R\\$ 0,50 .* · ${marca}`), `${onde}: ${doRui}`);
    if (largura >= 1024) assert.ok(daDona.includes(marca), daDona);   // no celular o cartão da própria pessoa não mostra o uso dela
    assert.ok(!daEva.includes(marca), `sem marca, nada muda: ${daEva}`);
    const doCartao = plano(await gasto.innerText());
    assert.ok(doCartao.includes(`· ${marca}`) && doCartao.includes(nota), `${onde}: ${doCartao}`);
    assert.equal(await page.locator('#area-configuracoes [data-layout] .custo-estimativa-nota').count(), 1, 'uma explicação abaixo da lista');
    resultado.contrastes.push(...await page.evaluate(medir, '#area-configuracoes .custo-estimativa-marca, #area-configuracoes .custo-estimativa-nota, #area-configuracoes .equipe-uso-propria'));
    await semRolagem(page, `${onde}, equipe`);
    await linha(rui).scrollIntoViewIfNeeded();
    await fotografar(page, resultado, 'equipe', volta);
    assert.deepEqual(erros, [], 'nenhum erro de página');
    resultado.voltas += 1;
    await ctx.close();
  }
  concluir(resultado, 20);
}

(async () => {
  const browser = await chromium.launch();
  const resultado = {contrastes: [], capturas: [], voltas: 0};
  if (args.saida) fs.mkdirSync(args.saida, {recursive: true});
  try {
    if (args.contas) { await comContas(browser); return; }
    for (const volta of VOLTAS) {
      const {tema, largura, en} = volta, onde = `${tema} ${largura}${en ? ' en' : ''}`;
      const erros = [], {ctx, page} = await novaPagina(browser, volta, erros);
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
        await esperarCalma(page);
        resultado.contrastes.push(...await page.evaluate(medir, '#codex-execucao-gasto, #codex-custo-final, .custo-estimativa-nota, .custo-estimativa-marca'));
        const rolagem = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert.ok(rolagem <= 0, `${nome} ${onde}: rolagem horizontal de ${rolagem} px`);
        const notas = await page.evaluate(medirNotas);
        assert.ok(notas.length >= 1, `${nome} ${onde}: a explicação está à vista`);
        for (const nota of notas) {
          assert.ok(nota.x >= 0 && nota.x + nota.largura <= largura + 0.5, `${nome} ${onde}: a explicação cabe na tela (${JSON.stringify(nota)})`);
          assert.equal(nota.escondida, false, `${nome} ${onde}: o leitor de tela alcança a explicação (${nota.texto})`);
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

      // 4. a cota do mês e o resumo de retomada
      await conferirCota(page, volta, resultado);
      await page.goto(`${ORIGEM}/?area=inicio`);
      await page.locator('#area-inicio').waitFor({state: 'visible', timeout: 20000});
      await page.selectOption('#contexto-caso', args.caso);
      const resumo = page.locator('#area-inicio .continuidade-resumo');
      await resumo.waitFor({state: 'visible', timeout: 20000});
      const pendente = plano(await resumo.locator('.mesa-resume-pending').innerText());
      assert.ok(pendente.includes(en ? '· includes an estimate' : '· inclui estimativa'), `${onde}: ${pendente}`);
      assert.equal(plano(await resumo.locator('.continuidade-estimativa').innerText()), en ? NOTA_EN : NOTA, onde);
      assert.doesNotMatch(plano(await resumo.locator('.mesa-resume-done').innerText()), /estimativa|estimate/, 'a análise atual não teve queda');
      await resumo.locator('.continuidade-estimativa').scrollIntoViewIfNeeded();
      resultado.contrastes.push(...await page.evaluate(medir, '.continuidade-estimativa .custo-estimativa-nota'));
      await semRolagem(page, `${onde}, resumo`);
      await fotografar(page, resultado, 'retomada', volta);
      assert.deepEqual(erros, [], 'nenhum erro de página');
      resultado.voltas += 1;
      await ctx.close();
    }
    concluir(resultado, 30);
  } finally { await browser.close(); }
})().catch(erro => { console.error(erro.stack || erro.message || erro); process.exit(1); });
