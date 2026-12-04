'use strict';
// Primeiro uso e tour num Chromium de verdade contra o servidor de verdade (test_primeiro_uso_navegador.py o chama; correções da Coruja nos commits 0f30ce0 e 6658ce9).
// Uso: node qa_primeiro_uso.cjs '<json>'   com {porta, origem, login, senha, capturas?}. Sem argumento não faz nada. Dados sintéticos (o pacote de exemplo é fictício).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

if (!process.argv[2]) process.exit(0);
const args = JSON.parse(process.argv[2]);
const {chromium} = require(path.join(__dirname, '..', '.ferramentas', 'node', 'node_modules', 'playwright'));
const LIMITE = 40000;

async function contexto(browser, tela, tema) {
  const ctx = await browser.newContext({viewport: tela, colorScheme: tema, locale: 'pt-BR'});
  await ctx.addInitScript(() => { try { localStorage.setItem('vlado-idioma', 'pt'); } catch (_) { /* sem armazenamento: o padrão do servidor */ } });
  // O servidor fala HTTP e se apresenta como a origem https (o Origin e o Host que ele confere).
  await ctx.route(`${args.origem}/**`, async rota => { try {
    const pedido = rota.request(), endereco = new URL(pedido.url());
    const resposta = await rota.fetch({url: `http://127.0.0.1:${args.porta}${endereco.pathname}${endereco.search}`,
      headers: {...pedido.headers(), host: new URL(args.origem).host}, maxRedirects: 0});
    await rota.fulfill({response: resposta});
  } catch (_) { /* a página fechou com o pedido em voo */ } });
  return ctx;
}
async function capturar(page, nome, tela, tema) {
  if (!args.capturas) return;
  fs.mkdirSync(args.capturas, {recursive: true});
  await page.screenshot({path: path.join(args.capturas, `${nome}-${tela}-${tema}.png`)});
}
const texto = async (page, seletor) => (await page.textContent(seletor)).replace(/\s+/g, ' ').trim();
const balao = page => page.locator('.tour-balao');
async function passoAtual(page) { return page.evaluate(() => Number(document.querySelector('.tour-balao')?.dataset.passo || 0)); }
// Espera o balão do passo `n` já ancorado (o elemento do passo com o contorno) ou, quando `semAlvo`, só o balão.
async function esperarPasso(page, n, seletorAlvo) {
  try {
    await page.waitForFunction(({n, seletorAlvo}) => {
      const b = document.querySelector('.tour-balao'); if (!b || Number(b.dataset.passo) !== n) return false;
      return !seletorAlvo || !!document.querySelector(`${seletorAlvo}.tour-alvo, ${seletorAlvo}.tour-alvo-convite`);
    }, {n, seletorAlvo}, {timeout: LIMITE});
  } catch (erro) {
    const visto = await page.evaluate(() => ({passo: document.querySelector('.tour-balao')?.dataset.passo, area: typeof currentArea === 'string' ? currentArea : null, caso: window.contextoCaso?.(),
      alvos: [...document.querySelectorAll('.tour-alvo, .tour-alvo-convite')].map(n => `${n.tagName}.${n.className}`), lado: document.querySelector('.tour-balao')?.dataset.lado,
      estado: window.PrimeiroUso?.estado?.()?.exemplo?.estado}));
    throw new Error(`o passo ${n} não ficou ancorado em ${seletorAlvo}: ${JSON.stringify(visto)}`);
  }
}
async function proximo(page) { await page.click('.tour-balao button:has-text("Próximo")'); }
// O menu Ajuda aberto, com o tour no passo 1: inteiro dentro da janela, abaixo do cabeçalho, cada item alcançável, por cima do balão (rolando o menu, se a janela for baixa), e o atalho de pular à vista.
async function conferirMenuNaJanela(page, rotulo, tema) {
  await page.click('#mesa-ajuda'); await page.waitForSelector('#mesa-ajuda-menu');
  await capturar(page, 'menu-ajuda', rotulo, tema);
  const visto = await page.evaluate(() => {
    const menu = document.getElementById('mesa-ajuda-menu'), caixa = menu.getBoundingClientRect();
    const fora = [...menu.querySelectorAll('[role=menuitem]')].filter(item => {
      item.scrollIntoView({block: 'nearest'});
      const b = item.getBoundingClientRect();
      return b.top < 0 || b.bottom > innerHeight || document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2) !== item;
    }).map(item => item.textContent);
    return {fora, topo: caixa.top, pe: caixa.bottom, esquerda: caixa.left, direita: caixa.right, janela: [innerWidth, innerHeight],
      cabecalho: document.querySelector('.app-header').getBoundingClientRect().bottom - 1};
  });
  assert.deepEqual(visto.fora, [], `item do menu Ajuda fora de alcance em ${rotulo}: ${JSON.stringify(visto)}`);
  // Com o menu aberto, o atalho de pular, quando focado, aparece por cima da barra (N1 da Coruja: em 1024 ficava sob ela)
  const atalho = await page.evaluate(() => {
    const a = document.querySelector('.skip-link'), antes = document.activeElement; a.focus();
    const b = a.getBoundingClientRect(), visto = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2) === a; antes.focus();
    return visto;
  });
  assert.ok(atalho, `o atalho de pular fica coberto com o menu Ajuda aberto em ${rotulo}`);
  assert.ok(visto.topo >= visto.cabecalho && visto.pe <= visto.janela[1] && visto.esquerda >= 0 && visto.direita <= visto.janela[0], `menu Ajuda fora da janela em ${rotulo}: ${JSON.stringify(visto)}`);
  await page.keyboard.press('Escape'); await page.waitForSelector('#mesa-ajuda-menu', {state: 'detached'});
}

// No celular, com o tour no passo 1 (a folha no pé da tela): a gaveta aberta passa por cima dela, cada controle da gaveta e do menu Ajuda é o que se alcança no ponto dele, e o Esc é da gaveta.
async function conferirGavetaComOTour(page, tema) {
  const cobertos = seletor => page.evaluate(s => [...document.querySelectorAll(s)].filter(item => {
    item.scrollIntoView({block: 'nearest'});
    const b = item.getBoundingClientRect(), topo = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    return topo !== item && !item.contains(topo);
  }).map(item => item.textContent.trim()), seletor);
  for (const altura of [667, 812]) {
    await page.setViewportSize({width: 375, height: altura});
    await page.click('#mesa-menu'); await page.waitForTimeout(400);
    assert.deepEqual(await cobertos('#mesa-sidebar .areas button:not([hidden]), .mesa-drawer-controls>button:not([hidden])'), [], `controle da gaveta coberto em 375x${altura}`);
    await page.click('#mesa-ajuda'); await page.waitForSelector('#mesa-ajuda-menu');
    assert.deepEqual(await cobertos('#mesa-ajuda-menu [role=menuitem]'), [], `item do menu Ajuda coberto na gaveta, 375x${altura}`);
    await capturar(page, `gaveta-tour-${altura}`, '375', tema);
    await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.body.classList.contains('mesa-menu-open'), null, {timeout: LIMITE});
    assert.equal(await passoAtual(page), 1, 'o Esc fechou o menu e a gaveta, não o tour');
  }
}

// Escolher outra apuração no meio do preparo: nada puxa a pessoa de volta, nem na recarga. O pedido que cria o exemplo fica retido no navegador enquanto ela escolhe.
async function escolhaDuranteOPreparo(browser) {
  const ctx = await contexto(browser, {width: 1440, height: 900}, 'light');
  const page = await ctx.newPage();
  const erros = [];
  page.on('pageerror', erro => erros.push(erro.message));
  let soltar, pedidos = 0; const retido = new Promise(r => { soltar = r; });
  await page.route(`${args.origem}/api/exemplo-criar`, async rota => { pedidos += 1; await retido; await rota.fallback(); });
  await page.goto(`${args.origem}/entrar`);
  await page.fill('#entrar-login', args.login);
  await page.fill('#entrar-senha', args.senha);
  await Promise.all([page.waitForURL(url => url.pathname === '/' || url.pathname === '/index.html'), page.click('#entrar-enviar')]);
  const preparando = () => page.waitForFunction(() => /Preparando a apuração de exemplo/.test(document.getElementById('primeiro-uso-aviso')?.textContent || ''), null, {timeout: LIMITE});
  await preparando();
  await page.waitForFunction(() => [...document.getElementById('contexto-caso').options].some(o => o.value === 'alpha'), null, {timeout: LIMITE});
  await page.selectOption('#contexto-caso', 'alpha');
  await page.waitForFunction(() => window.contextoCaso() === 'alpha', null, {timeout: LIMITE});
  // recarregar ainda no meio do preparo: o primeiro pedido nunca chega ao servidor, e a página nova pede de novo, também retido
  await page.reload();
  await preparando();
  assert.equal(await page.evaluate(() => window.contextoCaso()), 'alpha', 'a escolha sobrevive à recarga');
  soltar();
  await page.waitForFunction(() => window.PrimeiroUso?.estado?.()?.exemplo?.estado === 'pronto', null, {timeout: LIMITE});
  await page.waitForTimeout(2500);   // o tempo de o tour abrir e de a Mesa trocar de apuração, se fossem fazê-lo
  const conferir = async quando => {
    assert.equal(await page.evaluate(() => window.contextoCaso()), 'alpha', `${quando}: continua na apuração escolhida`);
    assert.equal(await page.inputValue('#contexto-caso'), 'alpha');
    assert.equal(await balao(page).count(), 0, `${quando}: o tour não abre`);
    assert.equal(await page.evaluate(() => window.PrimeiroUso.estado().tour), 'pulado');
  };
  await conferir('preparo concluído');
  await page.reload();
  await page.waitForFunction(() => window.PrimeiroUso?.estado?.()?.exemplo?.estado === 'pronto', null, {timeout: LIMITE});
  await page.waitForTimeout(1500);
  await conferir('na recarga');
  await page.click('#mesa-ajuda'); await page.waitForSelector('#mesa-ajuda-menu >> text=Ver o tour de novo', {timeout: LIMITE});
  assert.ok(pedidos >= 2, 'o pedido que cria o exemplo passou pela retenção');
  assert.deepEqual(erros, [], 'sem erro de script na página');
  await ctx.close();
}

// Quem já usava a Mesa ("dispensado"): nada é criado, trocado nem aberto; a Ajuda oferece as duas coisas, e "Ver o tour" cria o exemplo e o abre.
async function quemJaUsava(browser) {
  const ctx = await contexto(browser, {width: 1440, height: 900}, 'light');
  const page = await ctx.newPage();
  const erros = []; let criacoes = 0;
  page.on('pageerror', erro => erros.push(erro.message));
  page.on('request', pedido => { if (pedido.url().endsWith('/api/exemplo-criar')) criacoes += 1; });
  await page.goto(`${args.origem}/entrar`);
  await page.fill('#entrar-login', args.login);
  await page.fill('#entrar-senha', args.senha);
  await Promise.all([page.waitForURL(url => url.pathname === '/' || url.pathname === '/index.html'), page.click('#entrar-enviar')]);
  await page.waitForFunction(() => window.PrimeiroUso?.estado?.()?.exemplo?.estado === 'dispensado', null, {timeout: LIMITE});
  await page.waitForTimeout(1500);
  assert.equal(criacoes, 0, 'nada é criado sozinho');
  assert.equal(await balao(page).count(), 0, 'o tour não abre');
  assert.doesNotMatch(await page.evaluate(() => window.contextoCaso()), /^exemplo_/);
  await page.click('#mesa-ajuda'); await page.waitForSelector('#mesa-ajuda-menu');
  const rotulos = await page.locator('#mesa-ajuda-menu [role=menuitem]').allTextContents();
  assert.deepEqual(rotulos.filter(r => r !== 'O que a Mesa responde'), ['Criar a apuração de exemplo', 'Ver o tour']);   // o item das travas (13) entra quando a página tem travas.js
  await page.click('#mesa-ajuda-menu [role=menuitem]:text-is("Ver o tour")');
  await esperarPasso(page, 1, '#contexto-exemplo');
  assert.equal(criacoes, 1);
  assert.equal(await page.evaluate(() => window.contextoCaso()), await page.evaluate(() => window.PrimeiroUso.estado().exemplo.caso), 'o tour abre dentro do exemplo');
  await page.keyboard.press('Escape'); await page.waitForSelector('.tour-balao', {state: 'detached'});
  await page.waitForFunction(() => window.PrimeiroUso.estado().tour === 'pulado', null, {timeout: LIMITE});
  await page.reload(); await page.waitForFunction(() => window.PrimeiroUso?.estado?.()?.exemplo?.estado === 'pronto', null, {timeout: LIMITE});
  await page.waitForTimeout(800); assert.equal(await balao(page).count(), 0);
  assert.deepEqual(erros, [], 'sem erro de script na página');
  await ctx.close();
}

(async () => {
  const browser = await chromium.launch();
  const resultado = {};
  try {
    if (args.escolha) { await escolhaDuranteOPreparo(browser); console.log(JSON.stringify({escolha: 'ok'})); return; }
    if (args.dispensado) { await quemJaUsava(browser); console.log(JSON.stringify({dispensado: 'ok'})); return; }
    for (const [rotuloTela, tela] of [['1440', {width: 1440, height: 900}], ['375', {width: 375, height: 812}]]) {
      const tema = 'light', marca = `${rotuloTela}-${tema}`;
      const ctx = await contexto(browser, tela, tema);
      const page = await ctx.newPage();
      const erros = [];
      page.on('pageerror', erro => erros.push(erro.message));
      page.on('console', m => { if (m.type() === 'error' && !/status of 401/.test(m.text())) erros.push(`console: ${m.text()}`); });   // o 401 é o pedido anônimo antes do login
      await page.goto(`${args.origem}/entrar`);
      await page.fill('#entrar-login', args.login);
      await page.fill('#entrar-senha', args.senha);
      await Promise.all([page.waitForURL(url => url.pathname === '/' || url.pathname === '/index.html'), page.click('#entrar-enviar')]);

      // 1. O primeiro acesso: o servidor cria o exemplo, a tela entra nele e o tour começa sozinho no passo 1, ancorado na pílula.
      try { await page.waitForFunction(() => window.PrimeiroUso?.estado?.()?.exemplo?.estado === 'pronto', null, {timeout: LIMITE}); }
      catch (erro) {
        const visto = await page.evaluate(() => ({url: location.href, estado: window.PrimeiroUso?.estado?.(), aviso: document.getElementById('primeiro-uso-aviso')?.textContent, pode: window.Sessao?.pode?.('primeiro-uso-estado')}));
        throw new Error(`o exemplo não ficou pronto: ${JSON.stringify(visto)}; erros: ${JSON.stringify(erros)}`);
      }
      // Na primeira passagem o tour começa sozinho (primeiro acesso); nas seguintes a conta já o terminou, e ele recomeça por "Ver o tour de novo".
      if (rotuloTela !== '1440') await page.evaluate(() => window.PrimeiroUso.reiniciarTour());
      await esperarPasso(page, 1, '#contexto-exemplo');
      const exemplo = await page.evaluate(() => window.PrimeiroUso.estado().exemplo);
      assert.equal(await page.evaluate(() => window.contextoCaso()), exemplo.caso, 'a tela entrou no exemplo');
      assert.equal(await page.evaluate(() => document.getElementById('contexto-exemplo').hidden), false, 'a pílula "Exemplo" aparece');
      assert.equal(await texto(page, '#contexto-exemplo'), 'Exemplo');
      assert.equal(await page.evaluate(() => document.querySelector('.tour-balao').getAttribute('aria-modal')), 'false');
      assert.equal(await page.evaluate(() => document.querySelector('.tour-balao').getAttribute('role')), 'dialog');
      // Com ou sem `exemplo: true` no catálogo (o servidor da Viga o põe numa correção ainda a mesclar), a tela reconhece o exemplo pelo estado do servidor (exemplo.caso): B1 da Coruja.
      assert.equal(await page.evaluate(() => window.PrimeiroUso.ehExemplo(window.contextoCaso())), true);
      await capturar(page, 'tour-1-exemplo', rotuloTela, tema);
      if (rotuloTela === '375') await conferirGavetaComOTour(page, tema);

      // 2. O Esc do menu Ajuda é do menu: o tour não é pulado. (Em 375 px o botão Ajuda mora na gaveta de navegação: o menu é conferido só no desktop.)
      const desktop = rotuloTela === '1440';
      if (desktop) {
        await page.click('#mesa-ajuda'); await page.waitForSelector('#mesa-ajuda-menu');
        await page.keyboard.press('Escape'); await page.waitForSelector('#mesa-ajuda-menu', {state: 'detached'});
        assert.equal(await passoAtual(page), 1, 'o Esc do menu Ajuda não pulou o tour');
        assert.equal(await page.evaluate(() => window.PrimeiroUso.estado().tour), null, 'nada gravado como pulado');
        for (const [largura, altura] of [[1366, 768], [1280, 260], [1024, 768], [1440, 900]]) {
          await page.setViewportSize({width: largura, height: altura});
          await conferirMenuNaJanela(page, `${largura}x${altura}`, tema);
        }
        assert.equal(await passoAtual(page), 1, 'conferir o menu não mexeu no tour');
      }

      // 3. Passo 2: a lista de documentos; o texto segue o estado real do documento marcado.
      await proximo(page); await esperarPasso(page, 2, '[data-tour="documento-ocr"]');
      const leitura = await page.evaluate(() => document.querySelector('[data-tour="documento-ocr"]').dataset.leitura);
      const falaOcr = /lido por OCR/.test(await texto(page, '.tour-balao .tour-texto')), falaSemTexto = /não teve o texto lido/.test(await texto(page, '.tour-balao .tour-texto'));
      assert.equal(falaOcr, leitura === 'ocr', `"lido por OCR" só para documento lido por OCR (leitura: ${leitura})`);
      assert.equal(falaSemTexto, leitura === 'sem-texto' || leitura === 'sem-leitura', `"não teve o texto lido" só para documento sem leitura (leitura: ${leitura})`);
      assert.equal(await page.evaluate(() => document.getElementById('documentos-exemplo').hidden), false, 'a área de envio do exemplo diz que ele não recebe documentos');
      assert.match(await texto(page, '#documentos-exemplo'), /O exemplo não recebe documentos\. Para os seus, crie uma apuração\./);
      await capturar(page, 'tour-2-documentos', rotuloTela, tema);

      // 4. Passo 3: a conversa semeada aberta e o selo da fonte.
      await proximo(page); await esperarPasso(page, 3, '[data-tour="selo-fonte"]');
      assert.equal(await page.evaluate(() => document.getElementById('codex-conversa').value), exemplo.conversa, 'abriu a conversa semeada do exemplo');
      await capturar(page, 'tour-3-fonte', rotuloTela, tema);

      // 5. Passo 4: o achado conferido.
      await proximo(page); await esperarPasso(page, 4, '[data-tour="achado-conferido"]');
      await capturar(page, 'tour-4-achado', rotuloTela, tema);

      // 6. Passo 5: o texto da matéria aberto, a legenda dos sinais e o convite à frase.
      await proximo(page); await esperarPasso(page, 5, '[data-tour="legenda-sinais"]');
      const pode = (exemplo.capacidades || []).includes('redacao-revisar');
      if (pode) {
        assert.ok(await page.evaluate(() => !!document.querySelector('.tour-alvo-convite')), 'a frase do convite ganhou o contorno');
        assert.match(await texto(page, '.tour-balao'), /Revise esta frase para ver o quarto sinal\./);
      }
      await capturar(page, 'tour-5-legenda', rotuloTela, tema);

      // 7. Passo 6: o botão do dossiê de verificação.
      await proximo(page); await esperarPasso(page, 6, '[data-tour="exportar"]');
      await capturar(page, 'tour-6-dossie', rotuloTela, tema);
      await page.click('.tour-balao button:has-text("Terminar")');
      await page.waitForSelector('.tour-balao', {state: 'detached'});
      await page.waitForFunction(() => window.PrimeiroUso.estado().tour === 'visto', null, {timeout: LIMITE});
      await page.waitForSelector('#primeiro-uso-cartao:not([hidden])');
      assert.match(await texto(page, '#primeiro-uso-cartao'), /Pronto para a sua apuração\?/);

      // 8. Recarregar: visto no servidor, o tour não volta. "Ver o tour de novo" fora do exemplo leva ao exemplo antes do passo 1 (o tour é dentro do exemplo).
      await page.reload(); await page.waitForFunction(() => window.PrimeiroUso?.estado?.()?.tour === 'visto', null, {timeout: LIMITE});
      await page.waitForTimeout(800); assert.equal(await balao(page).count(), 0, 'visto: o tour não recomeça');
      await page.evaluate(() => window.definirContextoCaso('', {force: true}));
      if (!desktop) { await page.evaluate(() => window.PrimeiroUso.reiniciarTour()); }
      else { await page.click('#mesa-ajuda'); await page.click('#mesa-ajuda-menu >> text=Ver o tour de novo'); }
      await esperarPasso(page, 1, '#contexto-exemplo');
      assert.equal(await page.evaluate(() => window.contextoCaso()), exemplo.caso, 'o tour reiniciado leva ao exemplo');
      await page.keyboard.press('Escape'); await page.waitForSelector('.tour-balao', {state: 'detached'});
      await page.waitForFunction(() => window.PrimeiroUso.estado().tour === 'pulado', null, {timeout: LIMITE});   // o servidor gravou pulado

      // 9. As ligações do dossiê (Prumo) contra o servidor real, no exemplo: a barra da publicação, a pílula das incompletas com «Ir para a afirmação», o campo «Origem» no cartão do documento e o
      // botão do OCR no cartão da evidência. Só no desktop (a tela é a mesma em 375 px; o teste dos passos já a percorreu).
      if (desktop) {
        await page.evaluate(() => window.showArea('quadros'));
        await page.click('#quadros-aba-redacao'); await page.waitForSelector('.redacao-textos button', {timeout: LIMITE}); await page.click('.redacao-textos button');
        await page.waitForSelector('.redacao-cabeca', {timeout: LIMITE});
        await page.waitForSelector('.redacao-publicacao button', {timeout: LIMITE});
        assert.match(await texto(page, '.redacao-publicacao'), /Registrar a publicação/);
        await page.waitForSelector('.redacao-dossie-pilula .dossie-pilula', {timeout: LIMITE});
        assert.match(await texto(page, '.redacao-dossie-pilula'), /incompletas? para o dossiê/);
        await capturar(page, 'dossie-nota', rotuloTela, tema);
        await page.click('.redacao-dossie-pilula .dossie-pilula'); await page.waitForSelector('dialog[open] .dossie-vinculo', {timeout: LIMITE});
        await page.click('dialog[open] .dossie-vinculo button:has-text("Ir para a afirmação")');
        await page.waitForSelector('dialog[open]', {state: 'detached', timeout: LIMITE});
        await page.waitForSelector('.redacao-afirmacao[aria-pressed="true"]', {timeout: LIMITE});
        // O cartão de cada evidência tem o espaço do OCR; o texto do exemplo só cita D001 e D003 (texto nativo, nenhuma página de OCR), e por isso o servidor não manda
        // ocr_pendentes e o botão «Conferi este trecho no original» corretamente não aparece. Com OCR a ligação é a do teste dossie_ligacoes.cjs.
        await page.click('.redacao-afirmacao');   // a primeira frase, a do valor do contrato, tem evidência
        await page.waitForSelector('.quadro-evidencia .redacao-ocr', {state: 'attached', timeout: LIMITE});
        assert.equal(await page.locator('.redacao-ocr .dossie-ocr').count(), 0, 'sem página de OCR, sem o botão');
        // «Outro lado»: o exemplo não traz contato; o bloco diz que não há registro e oferece «Ligar um contato»
        await page.waitForSelector('.redacao-outro-lado .dossie-outro-lado', {timeout: LIMITE});
        assert.match(await texto(page, '.redacao-outro-lado'), /Sem registro de busca do outro lado\./);
        await capturar(page, 'dossie-outro-lado', rotuloTela, tema);
        await capturar(page, 'dossie-ocr', rotuloTela, tema);
        await page.evaluate(() => window.showArea('documentos'));
        await page.waitForSelector('.docs-lista .docs-origem .dossie-origem', {timeout: LIMITE});
        assert.match(await texto(page, '.docs-lista .docs-origem .dossie-origem'), /Origem/);
        await capturar(page, 'dossie-origem', rotuloTela, tema);
        // Abaixo de 1280 a nota da versão sai do cabeçalho: os botões ficam encostados na borda direita, sem sobra de barra (medida da Coruja).
        const conferirSobra = async (rotulo, largura) => {
          await page.setViewportSize({width: largura, height: 800});
          const sobra = await page.evaluate(() => {
            const barra = document.querySelector('.app-header'), ultimo = [...barra.querySelectorAll(':scope>button')].filter(b => b.getBoundingClientRect().width).at(-1);
            return Math.round(barra.getBoundingClientRect().right - parseFloat(getComputedStyle(barra).paddingRight) - ultimo.getBoundingClientRect().right);
          });
          await capturar(page, rotulo, `${largura}`, tema);
          assert.ok(Math.abs(sobra) <= 1, `sobram ${sobra} px de barra à direita dos botões em ${largura} px (${rotulo})`);
        };
        for (const largura of [1024, 1200, 1279]) await conferirSobra('cabecalho', largura);
        // No exemplo, com o selo, só 1279 sobrava; numa apuração comum o seletor chega ao teto antes, e em 1200 a sobra já aparecia (medida da Coruja).
        const doExemplo = await page.evaluate(() => window.contextoCaso());
        for (const caso of ['alpha', doExemplo]) {
          await page.evaluate(c => window.definirContextoCaso(c, {force: true}), caso);
          await page.waitForFunction(c => document.getElementById('mesa-versao').title.startsWith(c), caso, {timeout: LIMITE});
          if (caso === 'alpha') await conferirSobra('cabecalho-comum', 1200);
        }
        await page.setViewportSize({width: 1440, height: 900});
      }

      assert.deepEqual(erros, [], `sem erro de script na página (${marca})`);
      resultado[marca] = 'ok';
      await ctx.close();
    }
  } finally { await browser.close(); }
  console.log(JSON.stringify(resultado));
})().catch(erro => { console.error(erro.stack || erro); process.exit(1); });
