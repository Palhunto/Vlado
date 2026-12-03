'use strict';
// P98 (a): o motivo de não haver sugestões nos três quadros, contra o servidor de verdade e sem interceptar rota nenhuma (test_sugestoes_motivo_navegador.py o chama).
// Para cada volta [tema, largura, idioma] e cada quadro: espera o quadro desenhado (o título do estado vazio, ou a sugestão aberta), confere a linha esperada (uma, com a rodada e o
// motivo como letras) ou a falta dela, e que não há rolagem horizontal.
// Uso: node qa_sugestoes_motivo.cjs '<json>' com {porta, caso, motivos, voltas, tela: {mapa|hipoteses|tempo: ['chave:rodada' | null, 'vazio' | 'sugestao']}, saida?, nome?}. Sem
// argumento não faz nada. Dados sintéticos, sem rede.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const ORIGEM = `http://127.0.0.1:${args.porta}`;
// os dois textos fixos do servidor ganham o inglês; o que o modelo escreveu é dado e sai igual nos dois idiomas
const FIXOS = {
  nao_informado: {pt: 'motivo não informado', en: 'reason not given'},
  omitido: {pt: 'motivo omitido: trazia CPF ou CNPJ', en: 'reason left out: it carried a CPF or CNPJ'},
};
const VAZIO = {
  mapa: {pt: 'Nenhuma ligação ainda', en: 'No links yet'},
  hipoteses: {pt: 'Nenhuma hipótese ainda', en: 'No hypotheses yet'},
  tempo: {pt: 'Nenhum acontecimento com data ainda', en: 'No dated events yet'},
};
const SUGERIDO = '.mapa-no.is-sugestao, .tempo-evento.is-sugestao';   // o item que a IA sugeriu, desenhado no quadro
const letras = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

(async () => {
  const browser = await chromium.launch();
  let quadros = 0;
  try {
    for (const [tema, largura, idioma] of args.voltas) {
      const ctx = await browser.newContext({viewport: {width: largura, height: largura === 375 ? 800 : 1000}, locale: 'pt-BR', colorScheme: tema});
      await ctx.addInitScript(([t, i]) => { try { localStorage.setItem('vlado-idioma', i); localStorage.setItem('apuracao:tema', t); } catch (_) { /* sem armazenamento */ } }, [tema, idioma]);
      const page = await ctx.newPage();
      const erros = [];
      page.on('pageerror', erro => erros.push(erro.message));
      await page.goto(ORIGEM);
      await page.locator('#area-inicio').waitFor({state: 'visible', timeout: 20000});
      await page.selectOption('#contexto-caso', args.caso);
      await page.evaluate(() => window.areaMesa.ir('quadros'));
      await page.locator('#area-quadros').waitFor({state: 'visible'});
      for (const [quadro, [esperada, pronto]] of Object.entries(args.tela)) {
        const onde = `${quadro} ${tema} ${largura} ${idioma} ${esperada}`;
        await page.locator(`#quadros-aba-${quadro}`).click();
        const painel = page.locator(`#quadros-${quadro}`);
        await painel.waitFor({state: 'visible'});
        // o quadro desenhado: a linha entra na mesma montagem do estado vazio, então sem ela aqui é porque não vem
        await (pronto === 'vazio' ? painel.getByText(VAZIO[quadro][idioma]) : painel.locator(SUGERIDO)).first().waitFor({timeout: 15000});
        const linhas = painel.locator('.sugestoes-sem-candidatos');
        if (!esperada) assert.equal(await linhas.count(), 0, `${onde}: não devia haver linha`);
        else {
          const [chave, rodada] = esperada.split(':'), motivo = FIXOS[chave]?.[idioma] ?? args.motivos[chave];
          assert.equal(await linhas.count(), 1, `${onde}: uma linha`);
          const molde = idioma === 'en' ? `^The analysis of \\d{2}/\\d{2}, at \\d{1,2}h\\d{2} \\(round ${rodada}\\) suggested nothing\\. Reason: ${letras(motivo)}$`
            : `^A análise de \\d{2}/\\d{2}, às \\d{1,2}h\\d{2} \\(rodada ${rodada}\\) não sugeriu nada\\. Motivo: ${letras(motivo)}$`;
          assert.match((await linhas.innerText()).replace(/\s+/g, ' ').trim(), new RegExp(molde), onde);
          assert.equal(await linhas.locator('a, img, button, [href], [onerror]').count(), 0, `${onde}: o motivo é texto`);
          if (args.saida) {
            fs.mkdirSync(args.saida, {recursive: true});
            await linhas.scrollIntoViewIfNeeded();
            await page.screenshot({path: path.join(args.saida, `motivo-${args.nome}-${quadro}-${largura}-${tema === 'light' ? 'claro' : 'escuro'}-${idioma}.png`)});
          }
        }
        const rolagem = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert.ok(rolagem <= 0, `${onde}: rolagem horizontal de ${rolagem} px`);
        quadros += 1;
      }
      assert.deepEqual(erros, [], 'nenhum erro de página');
      await ctx.close();
    }
    console.log(JSON.stringify({quadros}));
  } finally { await browser.close(); }
})().catch(erro => { console.error(erro.stack || erro.message || erro); process.exit(1); });
