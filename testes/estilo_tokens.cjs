'use strict';
// Design system contracts that need no browser (docs/design/design-system.md). Colours live only in
// interface/tokens.css, in three layers: primitives (--vlado-*), semantic (--theme-* and the short
// names, one set per theme) and components. Rules never use primitives or colour literals; text
// pairs reach 4.5:1 and control borders 3:1 (WCAG AA) in both themes; text sizes come from one scale.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {raiz, ler, semComentarios, tokens, blocos, propriedades, claro, escuro, cor, contraste} = require('./tokens_tema.cjs');

const css = ler('style.css');
// Sheets whose rules paint the Mesa: none may hold a colour value of its own. São TODAS as .css de interface/, em
// qualquer subpasta nova (folha nova entra no contrato sozinha, sem lista por nome a esquecer). Exceções explícitas:
// tokens.css, o lugar onde as cores moram (checado por testes próprios abaixo), e vendor/, que é código de terceiros.
const FOLHAS_FORA_DO_CONTRATO = ['tokens.css'];
const PASTAS_FORA_DO_CONTRATO = ['vendor'];   // caminho inteiro a partir de interface/: uma pasta chamada vendor mais fundo NÃO fica de fora
function folhasEm(pasta, prefixo = '') {
  return fs.readdirSync(pasta, {withFileTypes: true}).flatMap(entrada => {
    const relativo = prefixo + entrada.name;
    if (entrada.isDirectory()) return PASTAS_FORA_DO_CONTRATO.includes(relativo) ? [] : folhasEm(path.join(pasta, entrada.name), relativo + '/');
    return entrada.name.endsWith('.css') && !FOLHAS_FORA_DO_CONTRATO.includes(relativo) ? [relativo] : [];
  });
}
const FOLHAS = folhasEm(raiz).sort();

test('a lista de folhas vem do disco e não encolhe em silêncio', () => {
  for (const nome of ['style.css', 'caderno.css', 'entrar.css', 'redacao.css']) assert.ok(FOLHAS.includes(nome), `${nome} fora do contrato`);
  assert.ok(!FOLHAS.includes('tokens.css'));
  assert.ok(!FOLHAS.some(nome => nome.startsWith('vendor/')), 'vendor/ fora do contrato');
  for (const nome of FOLHAS_FORA_DO_CONTRATO) assert.ok(fs.existsSync(path.join(raiz, nome)), `exceção ${nome} não existe mais`);
  for (const pasta of PASTAS_FORA_DO_CONTRATO) assert.ok(fs.existsSync(path.join(raiz, pasta)), `exceção ${pasta}/ não existe mais`);
});

test('tokens.css é carregado antes das folhas da Mesa e da página de entrada', () => {
  for (const pagina of ['index.html', 'entrar.html']) {
    const html = ler(pagina), base = html.indexOf('href="/tokens.css'), estilo = html.indexOf('href="/style.css');
    assert.ok(base > 0, `${pagina}: link para /tokens.css`);
    assert.ok(base < estilo, `${pagina}: tokens.css antes de style.css`);
  }
});

test('três camadas: primitivos com valor, semânticos e componentes só por referência', () => {
  const definidos = blocos(tokens).flatMap(b => propriedades(b.corpo).map(([nome, valor]) => ({seletor: b.seletor, nome, valor})));
  const primitivos = definidos.filter(d => d.nome.startsWith('--vlado-'));
  assert.ok(primitivos.length >= 40, `${primitivos.length} primitivos`);
  assert.deepEqual([...new Set(primitivos.map(d => d.seletor))], [':root'], 'primitivos não mudam por tema');
  for (const d of definidos.filter(d => !d.nome.startsWith('--vlado-'))) {
    assert.doesNotMatch(d.valor, /#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(/i, `${d.nome} deve citar um primitivo, não um valor`);
  }
});

test('nenhuma regra usa cor literal nem primitivo: só tokens semânticos ou de componente', () => {
  // Colour tokens are always defined: a fallback would hide a missing one. Layout measures
  // set at run time (--mesa-header-height) keep theirs.
  const cores = Object.keys(escuro).filter(n => !/^--(text|espaco|raio|mesa)-/.test(n)).map(n => n.slice(2)).join('|');
  for (const nome of FOLHAS) {
    const texto = semComentarios(ler(nome));
    assert.deepEqual(texto.match(/#[0-9a-f]{3,8}\b/gi) || [], [], `${nome}: hexadecimal solto`);
    assert.deepEqual(texto.match(/rgba?\(|hsla?\(/gi) || [], [], `${nome}: cor literal`);
    assert.deepEqual(texto.match(/:\s*(white|black)\s*[;}!]/gi) || [], [], `${nome}: nome de cor`);
    assert.deepEqual(texto.match(/var\(--vlado-[\w-]+\)/g) || [], [], `${nome}: primitivo usado direto`);
    assert.deepEqual(texto.match(new RegExp(`var\\(--(?:${cores})\\s*,`, 'g')) || [], [], `${nome}: var() de cor com reserva`);
    assert.deepEqual(blocos(texto).filter(b => propriedades(b.corpo).some(([n]) => /^--(theme|vlado)-/.test(n))).map(b => b.seletor), [],
      `${nome}: token definido fora de tokens.css`);
  }
  assert.deepEqual(ler('desktop.js').match(/#[0-9a-f]{6}\b/gi) || [], [], 'cor fixa em desktop.js');
  for (const script of ['quadros.js', 'analise.js'].filter(n => fs.existsSync(path.join(raiz, n)))) {
    assert.deepEqual(ler(script).match(/#[0-9a-f]{6}\b|rgba?\(/gi) || [], [], `cor fixa em ${script}`);
  }
});

test('todo token usado nas folhas está definido', () => {
  for (const nome of [...FOLHAS, 'tokens.css']) {
    const texto = semComentarios(ler(nome));
    // A sheet may define its own layout measures (--faixa-ambiente); colours come from tokens.css.
    const definidos = new Set([...Object.keys(escuro), ...blocos(texto).flatMap(b => propriedades(b.corpo).map(([n]) => n))]);
    const usados = [...new Set([...texto.matchAll(/var\((--[\w-]+)\)/g)].map(m => m[1]))];
    // Custom properties set at run time by scripts or the PDF reader are not design tokens.
    const faltam = usados.filter(n => !definidos.has(n) && !/^--(total-scale-factor|scale-factor|min-font-size|text-scale-factor|font-height|scale-x|rotate|min-font-size-inv|user-unit|mesa-[\w-]+)$/.test(n));
    assert.deepEqual(faltam, [], `${nome}: tokens usados sem definição`);
  }
});

test('cada tema tem um único conjunto de tokens semânticos, com os mesmos nomes', () => {
  const nomesTema = b => propriedades(b.corpo).map(([n]) => n).filter(n => n.startsWith('--theme-')).sort();
  const temas = blocos(tokens).filter(b => nomesTema(b).length);
  assert.deepEqual(temas.map(b => b.seletor), [':root', ':root[data-theme=dark]']);
  assert.deepEqual(nomesTema(temas[0]), nomesTema(temas[1]));
});

test('pares de texto e fundo passam no contraste AA (4,5:1) nos dois temas', () => {
  const textos = ['text', 'muted', 'accent', 'warning', 'danger'];
  const fundos = ['background', 'surface', 'reading', 'soft', 'sidebar', 'active'];
  const pares = [...textos.flatMap(t => fundos.map(f => [t, f])),
    ['on-primary', 'accent'], ['on-primary', 'primary-hover'], ['warning', 'warning-bg'], ['danger', 'danger-bg'], ['text', 'warning-bg'], ['text', 'danger-bg'],
    ['--comparar-removido-texto', '--comparar-removido-fundo'], ['--comparar-incluido-texto', '--comparar-incluido-fundo']];
  for (const [nome, tema] of [['claro', claro], ['escuro', escuro]]) {
    for (const [frente, fundo] of pares) {
      const razao = contraste(cor(tema, frente), cor(tema, fundo));
      assert.ok(razao >= 4.5, `${nome}: ${frente} ${cor(tema, frente)} sobre ${fundo} ${cor(tema, fundo)} = ${razao.toFixed(2)} < 4.5`);
    }
  }
});

test('bordas de controles, foco e marcas do mapa alcançam 3:1 nos dois temas', () => {
  const pares = [
    ['claro', claro, 'input-line', ['surface', 'background', 'soft', 'reading']],
    ['claro', claro, 'danger-line', ['surface', 'reading']],
    ['claro', claro, 'accent-line', ['surface']],
    ['claro', claro, 'focus', ['background', 'surface']],
    ['claro', claro, 'entidade-pessoa', ['surface', 'background']],
    ['claro', claro, 'entidade-organizacao', ['surface', 'background']],
    ['escuro', escuro, 'input-line', ['surface', 'background']],
    ['escuro', escuro, 'danger-line', ['surface']],
    ['escuro', escuro, 'accent-line', ['surface']],
    ['escuro', escuro, 'focus', ['background', 'surface']],
    ['escuro', escuro, 'entidade-pessoa', ['surface', 'background']],
    ['escuro', escuro, 'entidade-organizacao', ['surface', 'background']],
  ];
  for (const [nome, tema, borda, fundos] of pares) {
    for (const fundo of fundos) {
      const razao = contraste(cor(tema, borda), cor(tema, fundo));
      assert.ok(razao >= 3, `${nome}: ${borda} ${cor(tema, borda)} sobre ${fundo} ${cor(tema, fundo)} = ${razao.toFixed(2)} < 3`);
    }
  }
});

test('marcas do mapa e o foco delas alcançam 3:1 sobre o fundo do próprio mapa', () => {
  // The SVG sits on --quadro-coluna-fundo (reading), not on the page surface.
  for (const [nome, tema] of [['claro', claro], ['escuro', escuro]]) {
    for (const marca of ['--mapa-ligacao', '--mapa-ligacao-destaque', '--mapa-ligacao-aberta', '--mapa-pessoa', '--mapa-organizacao']) {
      const razao = contraste(cor(tema, marca), cor(tema, '--quadro-coluna-fundo'));
      assert.ok(razao >= 3, `${nome}: ${marca} sobre o fundo do mapa = ${razao.toFixed(2)} < 3`);
    }
  }
});

test('no mapa, a ligação aberta se distingue do foco pela cor e pelo rótulo cheio, não só pelo halo (N7; componentes.md#mapa: aberta 4 px em acento)', () => {
  const regra = seletor => (css.match(new RegExp(`${seletor.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\{([^}]*)\\}`)) || [])[1] || '';
  const aberta = regra('.mapa-ligacao.is-ativa .mapa-linha'), foco = regra('.mapa-ligacao:focus-visible .mapa-linha,.mapa-ligacao:hover .mapa-linha');
  assert.match(aberta, /stroke:var\(--mapa-ligacao-aberta\)/);
  assert.match(aberta, /stroke-width:4/);   // o Design pede 4 px para a ligação selecionada; a espessura deixa de ser o que a separa do foco
  assert.equal(regra('.mapa-pilula.is-ativa .mapa-pilula-fundo'), 'fill:var(--theme-accent);stroke:none', 'o rótulo da ligação aberta: cheio de acento, sem borda (regra inteira)');
  assert.match(foco, /stroke:var\(--mapa-ligacao-destaque\)/);
  assert.match(foco, /stroke-width:4/);
  for (const tema of [claro, escuro]) assert.notEqual(cor(tema, '--mapa-ligacao-aberta'), cor(tema, '--mapa-ligacao-destaque'));
});

test('campos e botões secundários usam a borda de controle, sem cor fixa', () => {
  assert.match(css, /input,select,textarea\{[^}]*border-color:var\(--theme-input-line\)/);
  assert.match(css, /\.secondary\{[^}]*border-color:var\(--theme-input-line\)/);
  assert.match(css, /\.danger\{[^}]*border-color:var\(--theme-danger-line\)/);
});

test('texto usa seis degraus e nunca fica abaixo de 14px', t => {
  // Decisão do dono (P11, docs/design/mudancas-de-token.md, item 4): seis degraus, piso de 14 px.
  // --text-xs e --text-sm são alias de --text-md enquanto as regras migram; as exceções de tamanho
  // (destaque, número, marca, citação, marca antiga) ficam fora da escala de interface.
  const ALIAS = ['--text-xs', '--text-sm'];
  const EXCECOES = ['--text-destaque', '--text-numero', '--text-marca', '--text-quote', '--text-brand'];
  const escala = Object.entries(claro).filter(([nome]) => nome.startsWith('--text-'));
  const interface_ = escala.filter(([nome]) => ![...ALIAS, ...EXCECOES].includes(nome));
  assert.deepEqual(interface_.map(([, valor]) => parseInt(valor, 10)), [14, 16, 18, 22, 28, 36], 'degraus de interface');
  for (const [nome, valor] of escala) {
    if (ALIAS.includes(nome)) { assert.equal(valor, 'var(--text-md)', `${nome} aponta para o piso de 14 px`); continue; }
    assert.match(valor, /^\d+px$/, nome);
    assert.ok(parseInt(valor, 10) >= 14, `${nome}: ${valor}`);
  }
  const fixos = blocos(css).flatMap(r => (r.corpo.match(/font(?:-size)?\s*:[^;]*?\d+px[^;]*/g) || []).map(d => `${r.seletor} { ${d} }`));
  assert.deepEqual(fixos, [], 'tamanho de texto fora da escala');
  t.diagnostic(`escala: ${escala.map(([nome, valor]) => `${nome.slice(7)} ${valor}`).join(', ')}`);
});

test('as chaves de cada folha fecham: uma chave a mais faz o navegador descartar a regra seguinte', () => {
  for (const nome of [...FOLHAS, 'tokens.css']) {
    const texto = semComentarios(ler(nome)).replace(/"(\\.|[^"\\\n])*"|'(\\.|[^'\\\n])*'/g, '""');
    let nivel = 0;
    for (const letra of texto) {
      if (letra === '{') nivel += 1;
      else if (letra === '}') { nivel -= 1; assert.ok(nivel >= 0, `${nome}: chave a mais`); }
    }
    assert.equal(nivel, 0, `${nome}: chave sem fechar`);
  }
});

test('o "?" da ajuda é um círculo de 24 px: o mínimo de 44 dos botões não o estica (o alvo de 44 vem do ::after)', () => {
  const folha = ler('componentes_o3.css');
  const regra = /\.ajuda-botao\{([^}]*)\}/.exec(folha)?.[1] || '';
  for (const medida of ['width:24px', 'height:24px', 'min-width:24px', 'min-height:24px']) assert.ok(regra.split(';').includes(medida), medida);
  assert.match(folha, /\.ajuda-botao::after\{content:"";position:absolute;inset:-10px\}/);
});
