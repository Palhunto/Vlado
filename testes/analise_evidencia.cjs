'use strict';
// Analysis boards (interface/analise.js) on the real index.html with the minimal DOM. Synthetic
// answers follow CONTRATO_EVIDENCIA §5.4 (comparar-documentos), §5.7 (tabelas-*) and §5.5 (mapa-ver).
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const REF = {tipo: 'ia', caso_id: 'alpha', rodada: 'R001', revisao: 'r2', registros_sha256: 'a'.repeat(64), evidencia_id: 'E002'};
const VINCULO = {referencia: REF, papel: 'suporte', suporte: 'sustentado', natureza: 'declaracao_documental', justificativa: 'Ata registra a função.',
  documento_id: 'D002', original_sha256: 'd'.repeat(64), estado: 'conferida', erro: null,
  localizador: {tipo: 'linhas', pagina_pdf: null, linha_inicio: 7, linha_fim: 7, legivel: 'D002 · linha 7'},
  evidencia: {documento: {nome: 'ata.txt'}, trecho: 'Lúcia Prates, fiscal do contrato.', localizador: {legivel: 'D002 · linha 7'}}};
const COMPARACAO = {caso: 'alpha', rodada: 'R001', identicos: false, semelhanca: 0.8, total_alteracoes: 1, truncado: false,
  a: {documento_id: 'D001', paginas_sem_texto: []}, b: {documento_id: 'D002', paginas_sem_texto: [3]},
  alteracoes: [{operacao: 'substituido', classe: 'valor', a: 'Valor global: R$ 8.750.000,00.', b: 'Valor global: R$ 10.937.500,00.',
    localizador_a: {pagina_pdf: null, linha_inicio: 6, linha_fim: 6}, localizador_b: {pagina_pdf: null, linha_inicio: 6, linha_fim: 6},
    contexto_a: [{pagina_pdf: null, linha: 5, texto: 'Objeto: pavimentação de 12,4 km.'}], contexto_b: [{pagina_pdf: null, linha: 5, texto: 'Objeto: pavimentação de 12,4 km.'}],
    calculo: {operacao: 'b - a', unidade: 'R$', diferenca: '2187500', motivo: null},
    palavras: {segmentos: [{operacao: 'igual', a: 'Valor global:', b: 'Valor global:'}, {operacao: 'substituido', a: 'R$ 8.750.000,00.', b: 'R$ 10.937.500,00.'}]}}],
  marcas: {}, aviso: 'Comparação do texto extraído (nativo ou OCR); conferir no original nomes, valores e tabelas.'};
const celula = (valor, estado, fonte, extra = {}) => ({valor, fonte, estado, fonte_legivel: fonte === null ? null : 'D003 · Pagamentos!B2', fonte_conferida: fonte !== null, ultima_correcao: null, ...extra});
const TABELA = {caso: 'alpha', id: 'Q' + '1'.repeat(32), titulo: 'Pagamentos 2024', descricao: '', aviso: 'Valores como registrados nas fontes.',
  colunas: [{id: 'data', nome: 'Data', tipo: 'data', moeda: null, unidade: null}, {id: 'valor', nome: 'Valor', tipo: 'monetario', moeda: 'BRL', unidade: null}],
  linhas: [{id: 'L0001', celulas: {data: celula('2024-01', 'extraido', 0), valor: celula('1200.00', 'extraido', 0)}},
    {id: 'L0002', celulas: {data: celula('2024-02', 'extraido', 0), valor: celula('1145.50', 'corrigido_manual', 0,
      {ultima_correcao: {sequencia: 2, em_utc: '2026-11-19T10:00:00+00:00', autor: 'Ana', valor_anterior: '1154.50', justificativa: 'Dígitos trocados na transcrição.'}})}},
    {id: 'L0003', celulas: {data: celula(null, 'pendente', null), valor: celula(null, 'pendente', null)}}],
  evidencias: [], celulas_por_estado: {extraido: 3, corrigido_manual: 1, pendente: 2},
  calculos: [{id: 'total', nome: 'Total pago', operacao: 'soma', estado: 'com_fonte', expressao: '1200.00 + 1145.50', resultado: '2345.50',
    grandeza: {tipo: 'monetario', moeda: 'BRL', unidade: null}, arredondamento: null,
    celulas: [{linha: 'L0001', coluna: 'valor', nome_coluna: 'Valor', valor: '1200.00', fonte_legivel: 'D003 · Pagamentos!B2'},
      {linha: 'L0002', coluna: 'valor', nome_coluna: 'Valor', valor: '1145.50', fonte_legivel: 'D003 · Pagamentos!B3'}]},
    {id: 'dif', nome: 'Diferença negativa', operacao: 'diferenca', estado: 'com_fonte', expressao: '(-1200.50) - 10000', resultado: '-11200.50',
      grandeza: {tipo: 'monetario', moeda: 'BRL', unidade: null}, arredondamento: null,
      celulas: [{linha: 'L0001', coluna: 'valor', valor: '-1200.50', fonte_legivel: 'D003'}, {linha: 'L0002', coluna: 'valor', valor: '10000', fonte_legivel: 'D003'}]},
    {id: 'cont', nome: 'Contagem', operacao: 'contagem', estado: 'com_fonte', expressao: '1234 de 2000 célula(s) com valor', resultado: '1234',
      grandeza: {tipo: 'contagem', moeda: null, unidade: 'células com valor'}, arredondamento: null, celulas: []},
    {id: 'id', nome: 'Expressão com ID', operacao: 'soma', estado: 'pendente', expressao: 'E1234 + 1200.00', resultado: '1200.00',
      grandeza: {tipo: 'monetario', moeda: 'BRL', unidade: null}, arredondamento: null, celulas: []}]};
const MAPA = {caso: 'alpha', divergentes: [], aviso: 'Ligações registradas por pessoas a partir de evidências; não indicam culpa nem causalidade.',
  entidades: [
    {id: 'P1', tipo: 'pessoa', nome: 'Lúcia Prates', identificadores: [{tipo: 'matricula', fonte: 0, valor_exibicao: '7781'}], situacao: 'com_evidencia', evidencias: []},
    {id: 'P2', tipo: 'pessoa', nome: 'Lucia  PRATES', identificadores: [], situacao: 'sem_evidencia', evidencias: []},
    {id: 'P3', tipo: 'organizacao', nome: 'Construtora Exemplo Ltda.', identificadores: [{tipo: 'cnpj', fonte: 0, valor_exibicao: '12.***.***/0001-**'}], situacao: 'com_evidencia', evidencias: []}],
  relacoes: [{id: 'L1', origem: 'P1', destino: 'P3', tipo: 'fiscal de contrato com', descricao: '', evidencias: [VINCULO], situacao: 'documentada', entidades_disponiveis: true},
    {id: 'L2', origem: 'P2', destino: 'P3', tipo: 'citada por', descricao: '', evidencias: [VINCULO], situacao: 'inferida', entidades_disponiveis: true}],
  homonimos: [{entidades: ['P2', 'P1'], nomes: ['Lucia  PRATES', 'Lúcia Prates'], motivo: 'nome_igual', identificadores_comuns: [], identificadores_divergentes: ['matricula'],
    conferencias: [], situacao: 'pendente', aviso: 'Sugestão para conferência humana; as entidades não foram fundidas.'}]};

function mesa({integracao = {quadros_evidencia: true, tabelas_apuracao: true}, desktop = true} = {}) {
  const m = criarMesa({
    desktop,
    scripts: [...PILHA, 'quadros.js', 'analise.js'],
    catalogo: [{id: 'alpha', titulo: 'Alfa', rodadas: [{id: 'R001', geracoes: ['g1']}]}],
    api: (operacao, dados) => ({
      inventario: {caso_id: 'alpha', documentos: [{id: 'D001', nome_recebido: 'contrato_v1.txt', arquivo: 'a'}, {id: 'D002', nome_recebido: 'contrato_v2.txt', arquivo: 'b'}]},
      'comparar-documentos': COMPARACAO, 'tabelas-listar': {caso: 'alpha', tabelas: [{id: TABELA.id, titulo: TABELA.titulo, total_linhas: 3}], total: 1},
      'tabelas-detalhe': TABELA, 'mapa-ver': MAPA, 'achados-original': 'bytes',
    })[operacao] ?? {},
    preparar: janela => {
      const original = janela.fetch;
      janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => integracao} : original(rota, opcoes);
    },
  });
  m.avaliar("window.contextoCaso = () => 'alpha'; window.abrirOriginal = async () => {};");
  return m;
}
async function aba(m, id) { m.$('ver-quadros').click(); await m.esperar(8); m.$(`quadros-aba-${id}`).click(); await m.esperar(10); return m.$(`quadros-${id}`); }

test('as abas do comparador, das tabelas e do mapa entram na mesma lista de abas', async () => {
  const m = mesa(); m.$('ver-quadros').click(); await m.esperar(8);
  assert.deepEqual([...m.$('quadros-abas').querySelectorAll('[role=tab]')].map(b => b.id),
    ['quadros-aba-hipoteses', 'quadros-aba-tempo', 'quadros-aba-comparador', 'quadros-aba-tabelas', 'quadros-aba-mapa']);
});

test('comparador destaca a diferença com o contexto dos dois lados, sem rótulo de culpa', async () => {
  const m = mesa(); const painel = await aba(m, 'comparador');
  assert.deepEqual(painel.querySelector('#comparar-documento-a').options.map(o => o.value), ['D001', 'D002']);
  assert.equal(painel.querySelector('#comparar-documento-b').value, 'D002');
  painel.querySelector('form').requestSubmit(); await m.esperar(8);
  assert.deepEqual(m.chamadas.at(-1), {operacao: 'comparar-documentos', dados: {caso: 'alpha', rodada: 'R001', documento_a: 'D001', documento_b: 'D002', contexto: 2}});
  const alt = painel.querySelector('.comparar-alteracao');
  assert.match(alt.querySelector('h4').textContent, /Diferença de valor/);
  assert.equal(alt.querySelector('del').textContent, 'R$ 8.750.000,00.');
  assert.equal(alt.querySelector('ins').textContent, 'R$ 10.937.500,00.');
  assert.equal(alt.querySelectorAll('.comparar-contexto').length, 2, 'linha anterior nos dois lados');
  assert.match(alt.textContent, /linha 6/);
  assert.equal(painel.querySelector('.comparar-resumo').textContent, '1 diferença · semelhança de 80%', 'uma diferença no singular');
  assert.match(alt.textContent, /Diferença calculada \(b - a\): 2\.187\.500 R\$/);
  assert.match(painel.textContent, /páginas sem texto \(3\)/);
  assert.doesNotMatch(painel.textContent, /fraude|culpa|irregular/i);
});

test('comparador: duas ou mais diferenças no plural', async () => {
  const antes = COMPARACAO.total_alteracoes; COMPARACAO.total_alteracoes = 3;
  try {
    const m = mesa(); const painel = await aba(m, 'comparador');
    painel.querySelector('form').requestSubmit(); await m.esperar(8);
    assert.equal(painel.querySelector('.comparar-resumo').textContent, '3 diferenças · semelhança de 80%');
  } finally { COMPARACAO.total_alteracoes = antes; }
});

test('tabela conferível: fonte da célula no foco, célula corrigida marcada e navegação por setas', async () => {
  const m = mesa(); const painel = await aba(m, 'tabelas');
  const celulas = painel.querySelectorAll('td.tabela-celula');
  assert.equal(celulas.length, 6);
  assert.equal(celulas[0].getAttribute('tabindex'), '0');
  assert.equal(celulas[1].getAttribute('tabindex'), '-1');
  const corrigida = celulas[3];
  assert.ok(corrigida.classList.contains('estado-corrigido_manual'));
  assert.match(corrigida.textContent, /corrigida manualmente/);
  corrigida.dispatchEvent(new Evento('focus'));
  const fonte = painel.querySelector('#tabela-fonte');
  assert.match(fonte.textContent, /D003 · Pagamentos!B2/);
  assert.match(fonte.textContent, /Corrigida por Ana/);
  assert.match(fonte.textContent, /Valor anterior: R\$ 1\.154,50\./, 'monetário com a moeda na frente, em notação brasileira');
  assert.match(fonte.textContent, /R\$ 1\.145,50/);
  assert.equal(corrigida.querySelector('[translate=no]').textContent, '1.145,50');
  assert.equal(celulas[2].querySelector('[translate=no]').textContent, '02/2024', 'B12: a data parcial aparece como o documento traz (o valor guardado segue ISO)');
  assert.match(painel.textContent, /3 com fonte · 1 corrigida · 2 pendentes/, 'singular e plural');
  assert.match(fonte.textContent, /Dígitos trocados/);
  assert.deepEqual([...fonte.querySelectorAll('[translate=no]')].map(n => n.textContent).filter(x => ['Ana', 'R$ 1.154,50'].includes(x)), ['R$ 1.154,50', 'Ana', 'R$ 1.154,50'],
    'autor e valor anterior são dados, fora da tradução');
  assert.match(celulas[4].textContent, /pendente/);
  let anuncios = 0; celulas[2].addEventListener('focus', () => anuncios++);
  celulas[0].dispatchEvent(new Evento('keydown', {key: 'ArrowDown', cancelable: true}));
  assert.equal(m.doc.activeElement, celulas[2]);
  assert.equal(anuncios, 0, 'a seta só move o foco; o navegador dispara o focus uma vez');
  assert.equal(celulas[2].getAttribute('tabindex'), '0');
  celulas[2].dispatchEvent(new Evento('keydown', {key: 'ArrowRight', cancelable: true}));
  assert.equal(m.doc.activeElement, celulas[3]);
});

test('painel de cálculo mostra operação, células usadas e resultado, e destaca as células', async () => {
  const m = mesa(); const painel = await aba(m, 'tabelas');
  const calc = painel.querySelector('.tabela-calculo');
  assert.match(calc.textContent, /Operação: Soma/);
  assert.match(calc.textContent, /1\.200,00 \+ 1\.145,50 = 2\.345,50 BRL/);
  assert.match(calc.textContent, /L0002 · Valor: 1\.145,50/);
  assert.equal(calc.querySelectorAll('.tabela-usadas li').length, 2);
  calc.querySelector('button').click();
  const usadas = [...painel.querySelectorAll('td.is-usada')].map(td => `${td.dataset.linha}|${td.dataset.coluna}`);
  assert.deepEqual(usadas, ['L0001|valor', 'L0002|valor']);
});

test('notação brasileira só nos valores da conta: IDs, contagens e divisores ficam como registrados (N6)', async () => {
  const m = mesa(); const painel = await aba(m, 'tabelas');
  const contas = [...painel.querySelectorAll('.tabela-expressao')].map(p => p.textContent);
  assert.equal(contas[1], '(-1.200,50) - 10.000 = -11.200,50 BRL', 'termo negativo entre parênteses, como no Core');
  assert.equal(contas[2], '1234 de 2000 célula(s) com valor = 1234 células com valor', 'contagem não vira valor monetário');
  assert.match(contas[3], /^E1234 \+ 1200\.00 = /, 'sem os valores das células, a expressão do Core aparece como está');
  assert.doesNotMatch(contas.join(' '), /E1\.234/);
});

test('mapa: SVG sem biblioteca, forma por tipo, traço por situação e evidência em cada ligação', async () => {
  const m = mesa(); const painel = await aba(m, 'mapa');
  const desenho = painel.querySelector('svg.mapa-svg');
  assert.ok(desenho);
  // Parte E: cada nó leva o ícone do tipo na forma do tipo (círculo para pessoa, quadrado para organização), com o nome e o tipo por escrito.
  assert.equal(desenho.querySelectorAll('.mapa-no.pessoa .mapa-ico svg.mapa-ico-svg').length, 2);
  assert.equal(desenho.querySelectorAll('.mapa-no.organizacao .mapa-ico svg.mapa-ico-svg').length, 1);
  assert.equal(desenho.querySelectorAll('.mapa-no .mapa-sub').length, 3, 'o tipo vem escrito em cada nó (Pessoa ou Organização)');
  // Ressalva do Traço: a reticência da 2ª linha é só visual (line-clamp). O leitor de tela recebe o nome inteiro, no texto do nó (fora de aria-hidden) e no <title>.
  for (const [no, entidade] of [...desenho.querySelectorAll('.mapa-no')].map((no, i) => [no, MAPA.entidades[i]])) {
    assert.equal(no.querySelector('.mapa-nome').textContent, entidade.nome, `o nome inteiro de ${entidade.id} está no texto do nó`);
    assert.equal(no.querySelector('title').textContent, entidade.nome, `o <title> de ${entidade.id} traz o nome inteiro`);
    assert.equal(no.querySelector('.mapa-nome').closest('[aria-hidden="true"]'), null, `o nome de ${entidade.id} não fica escondido do leitor de tela`);
  }
  // Cada ligação tem o rótulo em pílula, com o ícone do tipo de relação e o texto do tipo (nunca só o ícone).
  const pilulas = desenho.querySelectorAll('.mapa-pilula');
  assert.equal(pilulas.length, 2);
  for (const pilula of pilulas) { assert.ok(pilula.querySelector('.mapa-pilula-icone path')); assert.ok(pilula.querySelector('.mapa-pilula-texto').textContent.length > 0); }
  const [documentada, inferida] = desenho.querySelectorAll('.mapa-ligacao');
  assert.ok(documentada.classList.contains('traco-solido'));
  assert.ok(inferida.classList.contains('traco-tracejado'));
  assert.equal(documentada.getAttribute('tabindex'), '0');
  const detalhe = painel.querySelector('.mapa-detalhe');
  documentada.dispatchEvent(new Evento('focus'));
  assert.match(detalhe.textContent, /Escolha uma ligação/, 'o foco só destaca; o painel ao vivo não muda');
  assert.equal(documentada.getAttribute('aria-pressed'), 'false');
  documentada.dispatchEvent(new Evento('keydown', {key: 'Enter', cancelable: true}));
  assert.equal(documentada.getAttribute('aria-pressed'), 'true', 'a ligação aberta fica marcada também para o leitor de tela');
  assert.ok(documentada.classList.contains('is-ativa'));
  assert.equal(inferida.getAttribute('aria-pressed'), 'false');
  assert.match(detalhe.textContent, /Lúcia Prates — fiscal de contrato com — Construtora Exemplo Ltda\./);
  assert.match(detalhe.textContent, /Lúcia Prates, fiscal do contrato\./);
  detalhe.querySelector('button').click(); await m.esperar();
  assert.equal(m.chamadas.at(-1).operacao, 'achados-original');
  // Legenda no pé do mapa (depois do desenho), com os textos do Design; "Suporte parcial ou não revisado" só aparece se houver ligação pontilhada.
  const legenda = painel.querySelector('.mapa-legenda');
  assert.match(legenda.textContent, /PessoaOrganizaçãoLigação com documentoA confirmar, sem documento$/);
  const visual = [...painel.querySelector('.mapa-visual').children];
  assert.ok(visual.indexOf(legenda) > visual.indexOf(painel.querySelector('.mapa-svg')), 'a legenda vem depois do mapa');
  assert.doesNotMatch(painel.textContent, /fraude|culpado/i);
});

test('mapa em lista acessível e lista lateral de homônimos, sem fundir entidades', async () => {
  const m = mesa(); const painel = await aba(m, 'mapa');
  const lista = painel.querySelector('.mapa-lista');
  assert.equal(lista.querySelectorAll('.mapa-entidade').length, 3, 'as duas grafias continuam no mapa');
  const lucia = lista.querySelectorAll('.mapa-entidade')[0];
  assert.match(lucia.textContent, /Lúcia Prates — fiscal de contrato com — Construtora Exemplo Ltda\./);
  const construtora = lista.querySelectorAll('.mapa-entidade')[2];
  assert.match(construtora.textContent, /Lúcia Prates — fiscal de contrato com — Construtora Exemplo Ltda\./, 'a ligação se lê igual nas duas pontas');
  assert.doesNotMatch(construtora.textContent, /\(fiscal de contrato com\)/);
  assert.match(lucia.textContent, /MATRICULA 7781/);
  lucia.querySelector('button').click();
  assert.match(painel.querySelector('.mapa-detalhe').textContent, /Ata registra a função\./);
  const hom = painel.querySelector('.mapa-homonimos');
  assert.match(hom.textContent, /Lucia {2}PRATES · Lúcia Prates/);
  assert.match(hom.textContent, /Motivo: Nome igual/);
  assert.match(hom.textContent, /Conferência pendente/);
  assert.match(hom.textContent, /Nada é fundido/);
  assert.ok([...hom.querySelectorAll('[translate=no]')].some(n => n.textContent === 'matricula'), 'identificadores divergentes fora da tradução');
});

test('tabelas ficam atrás da verificação de disponibilidade da rota', async () => {
  const m = mesa({integracao: {quadros_evidencia: true}}); const painel = await aba(m, 'tabelas');
  assert.match(painel.textContent, /não está disponível neste servidor/);
  assert.equal(m.chamadas.filter(c => c.operacao.startsWith('tabelas-')).length, 0);
});

test('textos das telas de análise têm tradução para o inglês', () => {
  const m = mesa();
  const textos = m.janela.VLADO_I18N_EN.textos;
  for (const chave of ['Comparador', 'Tabelas', 'Mapa de relações', 'Diferença de valor', 'Comparar', 'Documento A', 'Documento B', 'Cálculos declarados',
    'Possíveis homônimos para conferência', 'Ligação com documento', 'A confirmar, sem documento', 'Suporte parcial ou não revisado', 'Ver evidências', 'Conferência pendente', 'Destacar células usadas',
    'Leve o foco a uma célula para ver a fonte, o estado e a última correção.', 'Lista de pessoas e organizações']) {
    assert.ok(textos[chave], `tradução de “${chave}”`);
  }
});

test('ícone da relação pelo texto do tipo: sócio, parentesco, cargo, pagamento, contrato; o resto, vínculo', async () => {
  const m = mesa(); await aba(m, 'mapa');
  const icone = m.janela.Quadros.iconeRelacao;
  assert.equal(icone('Sócio'), 'relacao-socio');
  assert.equal(icone('Sócia'), 'relacao-socio');
  assert.equal(icone('Irmãos? A confirmar'), 'relacao-parentesco');
  assert.equal(icone('Servidora até 2023'), 'relacao-cargo');
  assert.equal(icone('pagou'), 'pagamento');
  assert.equal(icone('Contrato 041/2025'), 'contrato');
  assert.equal(icone('Subcontrato'), 'contrato');
  assert.equal(icone('Vinculada'), 'relacao-vinculo');
  assert.equal(icone('fiscal de contrato com'), 'contrato');
  assert.equal(icone(''), 'relacao-vinculo');
});

test('disposição do mapa: nenhum rótulo cobre nó nem outra ligação, de 2 a 8 entidades', () => {
  const m = mesa();
  const dispor = m.janela.Quadros.dispor;
  const sobrepoe = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  const corta = (p, q, [x0, y0, x1, y1]) => {
    let t0 = 0, t1 = 1; const dx = q[0] - p[0], dy = q[1] - p[1];
    for (const [d, r] of [[-dx, p[0] - x0], [dx, x1 - p[0]], [-dy, p[1] - y0], [dy, y1 - p[1]]]) {
      if (d === 0) { if (r < 0) return false; continue; }
      const k = r / d; if (d < 0) { if (k > t1) return false; if (k > t0) t0 = k; } else { if (k < t0) return false; if (k < t1) t1 = k; }
    }
    return true;
  };
  for (let n = 2; n <= 8; n += 1) {
    const entidades = Array.from({length: n}, (_, i) => ({id: `E${i}`, tipo: i % 2 ? 'pessoa' : 'organizacao', nome: `Entidade ${i}`}));
    // Uma entidade central ligada a todas, mais algumas ligações entre as do anel (o caso do canvas: Carlos–João atravessava outra ligação).
    const relacoes = entidades.slice(1).map((e, i) => ({id: `L${i}`, origem: 'E0', destino: e.id, tipo: ['Sócio', 'Irmãos? A confirmar', 'Contrato 041/2025', 'Servidora até 2023'][i % 4], situacao: i % 3 === 1 ? 'inferida' : 'documentada'}));
    if (n >= 4) relacoes.push({id: 'LX', origem: 'E1', destino: 'E2', tipo: 'Irmãos? A confirmar', situacao: 'inferida'});
    const d = dispor({entidades, relacoes});
    const nos = entidades.map(e => [d.pos[e.id][0] - 100, d.pos[e.id][1] - 40, d.pos[e.id][0] + 100, d.pos[e.id][1] + 40]);
    for (let i = 0; i < nos.length; i += 1) for (let j = i + 1; j < nos.length; j += 1) assert.ok(!sobrepoe(nos[i], nos[j]), `n=${n}: os nós ${i} e ${j} não se sobrepõem`);
    for (const r of relacoes) {
      const ret = d.pilulas[r.id].ret;
      nos.forEach((no, i) => assert.ok(!sobrepoe(ret, no), `n=${n}: o rótulo de ${r.id} não cobre o nó ${i}`));
      for (const o of relacoes) if (o.id !== r.id) assert.ok(!corta(d.pos[o.origem], d.pos[o.destino], ret), `n=${n}: o rótulo de ${r.id} não cobre a ligação ${o.id}`);
      for (const o of relacoes) if (o.id < r.id) assert.ok(!sobrepoe(ret, d.pilulas[o.id].ret), `n=${n}: os rótulos de ${o.id} e ${r.id} não se tocam`);
    }
    assert.ok(d.pos.E0 && d.L >= 760);
  }
});

test('disposição do mapa grande: busca por trocas dentro do orçamento de tempo, com poucos rótulos sobre nó (central ligada a todas)', () => {
  const m = mesa();
  const sobrepoe = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  // Máximo de rótulos sobre nó por tamanho. Referências medidas: a busca inteira de antes (13 frações, sem orçamento) deixava 2, 4, 6 e 12;
  // a busca inteira com as 25 frações de hoje (sem orçamento: 1, 3, 10 e 44 s) deixa 0 nos quatro. Com 150 ms de orçamento o resultado varia um pouco
  // com a máquina, então o limite tem uma unidade de folga sobre o que se mede aqui (0, 0, 1 e 1); o que sobra é limitação documentada.
  for (const [n, limite] of [[12, 1], [14, 1], [20, 2], [28, 2]]) {
    const entidades = Array.from({length: n}, (_, i) => ({id: `E${i}`, tipo: i % 2 ? 'pessoa' : 'organizacao', nome: `Entidade ${i}`}));
    const relacoes = entidades.slice(1).map((e, i) => ({id: `L${String(i).padStart(2, '0')}`, origem: 'E0', destino: e.id, tipo: ['Sócio', 'Irmãos? A confirmar', 'Contrato 041/2025', 'Servidora até 2023'][i % 4], situacao: 'documentada'}));
    const inicio = Date.now();
    const d = m.janela.Quadros.dispor({entidades, relacoes});
    const ms = Date.now() - inicio;
    assert.ok(ms < 400, `n=${n}: a disposição levou ${ms} ms (orçamento de 150 ms; limite folgado: 400)`);
    const nos = entidades.map(e => [d.pos[e.id][0] - 100, d.pos[e.id][1] - 40, d.pos[e.id][0] + 100, d.pos[e.id][1] + 40]);
    for (let i = 0; i < nos.length; i += 1) for (let j = i + 1; j < nos.length; j += 1) assert.ok(!sobrepoe(nos[i], nos[j]), `n=${n}: os nós ${i} e ${j} não se sobrepõem`);
    const sobreNo = relacoes.filter(r => nos.some(no => sobrepoe(d.pilulas[r.id].ret, no))).length;
    assert.ok(sobreNo <= limite, `n=${n}: ${sobreNo} de ${relacoes.length} rótulos sobre nó (limite ${limite})`);
    for (const r of relacoes) for (const o of relacoes) if (o.id < r.id) assert.ok(!sobrepoe(d.pilulas[r.id].ret, d.pilulas[o.id].ret), `n=${n}: os rótulos de ${o.id} e ${r.id} não se tocam`);
  }
});

test('disposição do mapa: com orçamento zero ainda devolve uma posição para cada entidade e um rótulo para cada ligação', () => {
  const m = mesa();
  const entidades = Array.from({length: 12}, (_, i) => ({id: `E${i}`, tipo: 'pessoa', nome: `Entidade ${i}`}));
  const relacoes = entidades.slice(1).map((e, i) => ({id: `L${i}`, origem: 'E0', destino: e.id, tipo: 'Sócio', situacao: 'documentada'}));
  const d = m.janela.Quadros.dispor({entidades, relacoes}, {orcamento: 0});
  assert.equal(Object.keys(d.pos).length, 12, 'com orçamento zero ainda há uma posição para cada entidade');
  assert.equal(Object.keys(d.pilulas).length, relacoes.length);
});

test('disposição do mapa: 28 entidades e 40 ligações custam pouco (teto de trabalho) e o desenho não é calculado com ele oculto', async () => {
  const m = mesa();
  const entidades = Array.from({length: 28}, (_, i) => ({id: `E${i}`, tipo: i % 2 ? 'pessoa' : 'organizacao', nome: `Entidade ${i}`}));
  const relacoes = Array.from({length: 40}, (_, i) => ({id: `L${String(i).padStart(2, '0')}`, origem: `E${i % 28}`, destino: `E${(i * 7 + 3) % 28}`, tipo: 'Contrato 041/2025', situacao: 'documentada'}))
    .filter(r => r.origem !== r.destino);
  const inicio = Date.now();
  const d = m.janela.Quadros.dispor({entidades, relacoes});
  assert.ok(Date.now() - inicio < 300, `a disposição de 28 entidades levou ${Date.now() - inicio} ms (limite folgado: 300)`);
  assert.equal(Object.keys(d.pos).length, 28);
  // Abaixo de 1024 px o mapa se lê como a lista: o desenho nem é montado, e dispor não é chamado.
  const estreito = mesa({desktop: false});
  let chamadas = 0; const original = estreito.janela.Quadros.dispor;
  estreito.janela.Quadros.dispor = (...argumentos) => { chamadas += 1; return original(...argumentos); };
  estreito.$('ver-quadros').click(); await estreito.esperar(8);
  estreito.$('quadros-aba-mapa').click(); await estreito.esperar(8);
  assert.ok(estreito.$('quadros-mapa').querySelector('.mapa-lista'), 'a lista continua lá');
  assert.equal(estreito.$('quadros-mapa').querySelector('.mapa-svg'), null, 'sem desenho abaixo de 1024 px');
  assert.equal(chamadas, 0, 'dispor não é chamado com o desenho oculto');
});

const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
test('B1/B10/B11/B12 do Traço: célula corrigida com o sinal antes do valor, painel com histórico sem segundos, rubrica e valor com a moeda, datas como o documento traz, e tabela que rola no celular', async () => {
  const fs = require('node:fs'), path = require('node:path');
  const m = mesa(); const painel = await aba(m, 'tabelas');
  const celulas = painel.querySelectorAll('td.tabela-celula');
  const corrigida = celulas[3];
  assert.ok(corrigida.querySelector('svg.tabela-sinal-corrigido'), 'o sinal corrigido, antes do valor');
  assert.doesNotMatch(texto(corrigida), /\(corrigida manualmente\)/, 'sem o texto entre parênteses na célula');
  assert.match(corrigida.querySelector('.sr-only').textContent, /corrigida manualmente/, 'o leitor de tela continua sabendo');
  corrigida.dispatchEvent(new Evento('focus'));
  const fonte = painel.querySelector('#tabela-fonte');
  assert.equal(texto(fonte.querySelector('.tabela-rubrica')), 'Célula L0002 · Valor', 'rubrica na fonte da Mesa (a caixa alta vem do estilo)');
  assert.match(texto(fonte.querySelector('.tabela-valor-corrigido')), /^R\$ 1\.145,50$/, 'o valor corrigido com a moeda na frente');
  assert.match(texto(fonte.querySelector('.tabela-valor-anterior')), /^R\$ 1\.154,50$/, 'o anterior riscado');
  assert.match(texto(fonte.querySelector('.tabela-historico h5')), /^Histórico desta célula \(1\)$/);
  assert.match(texto(fonte.querySelector('.tabela-historico')), /Corrigida por Ana em 19\/11\/2026, às \d{2}h\d{2}\. Valor anterior: R\$ 1\.154,50\./, 'data e hora sem segundos');
  assert.match(texto(painel.querySelector('.tabela-aviso-rolagem')), /^A tabela rola para o lado dentro da caixa\.$/);
  const estilo = fs.readFileSync(path.join(__dirname, '..', 'interface', 'style.css'), 'utf-8');
  assert.match(estilo, /@media \(max-width:719px\)\{\s*\.tabela-conferivel\{min-width:560px\}\s*\.tabela-conferivel td,\.tabela-conferivel th\{white-space:nowrap\}/);
  assert.match(estilo, /\.tabela-rubrica\{[^}]*text-transform:uppercase/);
});
