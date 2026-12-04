'use strict';
// P98 (a), a tela das sugestões num navegador de verdade contra o servidor de verdade (test_sugestoes_periodo_navegador.py o chama):
//  1. uma sugestão de acontecimento com PERÍODO (duas datas, a segunda só o ano e aproximada) mostra as duas, cada uma com o tipo, no cartão da linha do tempo e no painel;
//  2. o estado vazio dos três quadros (mapa, hipóteses, linha do tempo) diz por que a IA não sugeriu nada (o campo sem_candidatos de sugestoes-listar, que aqui a rota do
//     navegador põe na resposta, com uma entrada mais antiga e HTML de propósito no motivo: tem de aparecer como letras; pelo servidor, ver qa_sugestoes_motivo.cjs);
//  3. nos dois temas: contraste AA (4,5:1) do texto novo, sem rolagem horizontal a 375 px, e nenhum link nem elemento dentro do motivo.
// Uso: node qa_sugestoes_periodo.cjs '<json>' com {porta, caso, saida?}. `saida` é uma pasta onde ficam as capturas (claro e escuro). Sem argumento não faz nada. Dados sintéticos, sem rede.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const ORIGEM = `http://127.0.0.1:${args.porta}`;
const MOTIVO = 'Os documentos desta rodada não citam pessoas, datas nem hipóteses que a análise possa sustentar. <a href="https://x.exemplo.org/p">clique</a> <img src=x onerror=alert(1)>';
const SEM = [{rodada: 'R002', em_utc: '2026-12-01T18:00:00.123456+00:00', motivo: MOTIVO}, {rodada: 'R001', em_utc: '2026-11-20T09:05:00.000000+00:00', motivo: 'Outro motivo, de uma rodada mais antiga.'}];
const VAZIOS = {
  'mapa-ver': {caso: args.caso, aviso: '', homonimos: [], relacoes: [], entidades: []},
  'hipoteses-quadro': {caso: args.caso, total: 0, divergentes: [], aviso: '', hipoteses: []},
  'linha-tempo-listar': {caso: args.caso, total: 0, divergencias: [], fontes_indisponiveis: [], divergentes: [], aviso: '', entradas: [], tipos_data: {}},
};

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

(async () => {
  const browser = await chromium.launch();
  const resultado = {contrastes: [], capturas: [], quadros: []};
  if (args.saida) fs.mkdirSync(args.saida, {recursive: true});
  try {
    for (const tema of ['light', 'dark']) {
      const ctx = await browser.newContext({viewport: {width: 1440, height: 1000}, locale: 'pt-BR', colorScheme: tema});
      await ctx.addInitScript(t => { try { localStorage.setItem('vlado-idioma', 'pt'); localStorage.setItem('apuracao:tema', t); } catch (_) { /* sem armazenamento */ } }, tema);
      const page = await ctx.newPage();
      const erros = [];
      page.on('pageerror', erro => erros.push(erro.message));
      let vazio = false;
      // Com `vazio`, os três quadros respondem vazios e a lista de sugestões vem sem itens, com o motivo; sem ele, tudo é a resposta real do servidor.
      await page.route('**/api/*', async rota => {
        const operacao = new URL(rota.request().url()).pathname.split('/api/')[1];
        if (rota.request().method() === 'POST' && vazio && VAZIOS[operacao]) return rota.fulfill({json: VAZIOS[operacao]});
        if (rota.request().method() === 'POST' && vazio && operacao === 'sugestoes-listar') {
          const quadro = JSON.parse(rota.request().postData() || '{}').quadro;
          return rota.fulfill({json: {caso: args.caso, quadro, contagem: {abertas: 0, descartadas: 0}, sugestoes: [], sem_candidatos: SEM}});
        }
        return rota.continue();
      });
      const aba = async id => { await page.locator(`#quadros-aba-${id}`).click(); await page.locator(`#quadros-${id}`).waitFor({state: 'visible'}); await page.waitForLoadState('networkidle'); };
      const abrirQuadros = async () => {
        await page.goto(ORIGEM);
        await page.locator('#area-inicio').waitFor({state: 'visible', timeout: 20000});
        await page.selectOption('#contexto-caso', args.caso);
        // abaixo de 1024 px o botão do cabeçalho some (a navegação é outra): a Mesa abre a área pelo mesmo caminho que os estados vazios usam
        await page.evaluate(() => window.areaMesa.ir('quadros'));
        await page.locator('#area-quadros').waitFor({state: 'visible'});
      };
      const capturar = async nome => { if (args.saida) { const arquivo = path.join(args.saida, `${nome}-${tema === 'light' ? 'claro' : 'escuro'}.png`); await page.screenshot({path: arquivo}); resultado.capturas.push(arquivo); } };

      // 1. período, na linha do tempo real
      await abrirQuadros();
      await aba('tempo');
      const painel = page.locator('#quadros-tempo');
      const periodo = painel.locator('.tempo-evento.is-sugestao', {hasText: 'Vigência do contrato'});
      await periodo.waitFor({timeout: 10000});
      const rotulo = await periodo.locator('.tempo-abrir').getAttribute('aria-label');
      assert.match(rotulo, /Vigência do contrato, Início de vigência: 10 mar 2025, data exata; Fim de vigência: 2026, mês e dia não informados, data aproximada$/, rotulo);
      const extras = periodo.locator('.sugestao-datas li');
      assert.equal(await extras.count(), 1);
      assert.match(await extras.first().innerText(), /^Fim de vigência: 2026, mês e dia não informados, data aproximada · o aditivo só dá o ano$/);
      await periodo.locator('.tempo-abrir').click();
      const lateral = painel.locator('.quadro-lateral .sugestao-painel');
      await lateral.waitFor();
      assert.equal((await lateral.locator('.sugestao-titulo').innerText()).trim(), 'Vigência do contrato');
      assert.deepEqual((await lateral.locator('.sugestao-datas li').allInnerTexts()).map(x => x.replace(/\s+/g, ' ').trim()),
        ['Início de vigência: 10 mar 2025, data exata', 'Fim de vigência: 2026, mês e dia não informados, data aproximada · o aditivo só dá o ano']);
      await periodo.scrollIntoViewIfNeeded();
      resultado.contrastes.push(...await page.evaluate(medir, '.sugestao-datas, .sugestao-datas li, .sugestao-data-observacao, .sugestao-data-tipo'));
      await capturar('periodo-1440');

      // 2. estado vazio dos três quadros, com o motivo; 1440 e 375 px
      vazio = true;
      for (const largura of [1440, 375]) {
        await page.setViewportSize({width: largura, height: largura === 375 ? 800 : 1000});
        await abrirQuadros();
        for (const id of ['mapa', 'hipoteses', 'tempo']) {
          await aba(id);
          const linha = page.locator(`#quadros-${id} .sugestoes-sem-candidatos`);
          await linha.waitFor({timeout: 10000});
          assert.equal(await linha.count(), 1, `${id}: uma linha`);
          assert.match((await linha.innerText()).replace(/\s+/g, ' '), /^A análise de \d{2}\/\d{2}, às \d{1,2}h\d{2} \(rodada R002\) não sugeriu nada\. Motivo: Os documentos desta rodada .* <a href="https:\/\/x\.exemplo\.org\/p">clique<\/a> <img src=x onerror=alert\(1\)>$/);
          assert.equal(await linha.locator('a, img, [href], [onerror], button').count(), 0, `${id}: o motivo é texto`);
          assert.doesNotMatch(await linha.innerText(), /Outro motivo/);
          resultado.contrastes.push(...await page.evaluate(medir, '.sugestoes-sem-candidatos, .sugestoes-motivo-rotulo, .sugestoes-motivo'));
          const rolagem = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
          assert.ok(rolagem <= 0, `${id} a ${largura} px: rolagem horizontal de ${rolagem} px`);
          if (!resultado.quadros.includes(id)) resultado.quadros.push(id);
          if (id === 'mapa' || id === 'tempo') { await linha.scrollIntoViewIfNeeded(); await capturar(`motivo-${id}-${largura}`); }
        }
      }
      assert.deepEqual(erros, [], 'nenhum erro de página');
      await ctx.close();
    }
    const ruins = resultado.contrastes.filter(c => c.razao < c.minimo);
    assert.deepEqual(ruins, [], `contraste abaixo do mínimo: ${JSON.stringify(ruins)}`);
    assert.ok(resultado.contrastes.length >= 12, 'o contraste foi medido nos dois temas');
    console.log(JSON.stringify({...resultado, menorContraste: Math.min(...resultado.contrastes.map(c => c.razao))}));
  } finally { await browser.close(); }
})().catch(erro => { console.error(erro.stack || erro.message || erro); process.exit(1); });
