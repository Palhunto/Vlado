'use strict';
// Sugestões da IA nos quadros (P45, componentes.md#sugestao-ia; interface/sugestoes.js, analise.js, quadros.js), com dados sintéticos
// (Vila Serena, Construtora Alfa, Marta Reis) no formato de CONTRATO_QUADROS_ONDA4.md, seção 2.1. O servidor é simulado: o estado das sugestões muda
// com confirmar, descartar e restaurar, como mudaria no servidor.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const ALFA = 'P' + 'a'.repeat(32);
const SID = n => 'S' + String(n).repeat(32);
const ANALISE = {caso: 'alpha', rodada: 'R002', revisao: 'r3_sintese', registros_sha256: '7'.repeat(64), em_utc: '2026-11-26T17:32:00+00:00', pergunta: 'Quem são os sócios da contratada?'};
const ACHADO = {id: 'A002', versao: 1, redacao: 'Marta Reis é sócia-administradora da Construtora Alfa.', natureza: 'declaracao_documental', suporte_ia: 'sustentado', destino: 'incluido', motivo_destino: '', versao_atual: 1};
const referencia = n => ({tipo: 'ia', caso_id: 'alpha', rodada: 'R002', revisao: 'r3_sintese', registros_sha256: '7'.repeat(64), evidencia_id: `E00${n}`});
const salvo = n => ({referencia: referencia(n), papel: 'suporte', suporte: 'sustentado', natureza: 'declaracao_documental', justificativa: 'O contrato social lista Marta Reis como sócia-administradora.'});
const resolvida = (n, extra = {}) => ({referencia: referencia(n), estado: 'conferida', documento: {documento_id: 'D002', nome: 'contrato_social_alfa.pdf'},
  localizador: {tipo: 'linhas', pagina_pdf: 1, linha_inicio: 12, linha_fim: 14, descricao: '', legivel: 'D002 · página PDF 1 · linhas 12–14'}, trecho: 'Marta Reis, sócia-administradora…',
  revisao_ia: {suporte: 'sustentado', natureza: 'declaracao_documental', papel: 'suporte', destino: 'incluido'}, conferencia_humana: null, ...extra});
const base = (n, tipo, quadro, campos, extra = {}) => ({id: SID(n), tipo, quadro, campos: {...campos, evidencias: [salvo(3)]}, evidencias: [resolvida(3)], achado: ACHADO, analise: ANALISE,
  estado: 'aberta', decisao: null, descartada_antes: null, bloqueio: null, avisos: [], ...extra});
const PESSOA = () => base(1, 'pessoa', 'mapa', {tipo: 'pessoa', nome: 'Marta Reis', variantes: [], identificadores: []});
const LIGACAO = () => base(2, 'ligacao', 'mapa', {origem: null, destino: ALFA, tipo: 'sócia', descricao: 'Sócia-administradora.'},
  {pontas: {origem: {sugestao_id: SID(1), estado: 'aberta', item_id: null, nome: 'Marta Reis'}, destino: {sugestao_id: SID(0), estado: 'confirmada', item_id: ALFA, nome: 'Construtora Alfa Ltda.'}}, bloqueio: 'ponta_ainda_sugestao'});
const EVENTO = () => base(3, 'acontecimento', 'linha_tempo', {descricao: 'Assinatura do Contrato 041/2025', datas: [{tipo: 'assinatura', valor: '2025-03-03', aproximada: false, fonte: 0, observacao: ''}],
  retirado: false, motivo_retirada: ''});
const HIPOTESE = () => base(4, 'hipotese', 'hipoteses', {enunciado: 'A sócia da contratada assinou o contrato também como testemunha.', situacao: 'em_aberto', lacunas: []});

const TIPOS = {assinatura: 'Data de assinatura', fato: 'Data do fato (ocorrência)', vigencia_inicio: 'Início de vigência', vigencia_fim: 'Fim de vigência'};
const entrada = (id, tipo, valor, precisao) => ({evento_id: id, sha256: 'e'.repeat(64), descricao: `Evento ${id}`, data: {tipo, valor, precisao, aproximada: false, fonte: 0, observacao: '', rotulo: TIPOS[tipo]},
  fonte_da_data: null, fonte_conferida: false, evidencias: [], divergente: false, divergencia: null, retirado: false, motivo_retirada: ''});
const MAPA = {caso: 'alpha', aviso: '', homonimos: [], relacoes: [], entidades: [{id: ALFA, nome: 'Construtora Alfa Ltda.', tipo: 'organizacao', situacao: 'com_evidencia', identificadores: []}]};
const hip = (id, situacao) => ({id, enunciado: `Hipótese ${id}`, situacao, condicao: 'pendencia', natureza: null, situacao_sem_base: false, sustentam: [], contrariam: [], faltam: [], contexto: [], indisponiveis: []});

const FONTE_HUMANA = {referencia: referencia(3), papel: 'suporte', suporte: 'sustentado', natureza: 'declaracao_documental', justificativa: 'Conferida por pessoa.', documento_id: 'D001', estado: 'conferida',
  evidencia: {documento: {nome: 'edital.pdf'}, trecho: 'Edital publicado.', localizador: {pagina_pdf: 2, legivel: 'D001 · p. 2'}}, localizador: {legivel: 'D001 · p. 2'}};
function montar({sugestoes, quando = {}, permissao = true, listarFalha = false, confirmarFalha = null, comFonte = false, vazio = false, filtroSemItens = false, semCandidatos, idioma = 'pt'} = {}) {
  const estado = sugestoes.map(s => ({...s}));
  const m = criarMesa({scripts: [...PILHA, 'quadros.js', 'sugestoes.js', 'analise.js', 'indicador_salvamento.js'], desktop: true, idioma,
    api: (operacao, dados) => {
      if (operacao === 'mapa-ver') return vazio ? {...MAPA, entidades: []} : MAPA;
      if (operacao === 'linha-tempo-listar') return {caso: 'alpha', total: 2, divergencias: [], fontes_indisponiveis: [], divergentes: [], tipos_data: TIPOS, aviso: '',
        entradas: vazio || (filtroSemItens && dados.tipos) ? [] : [entrada('T1', 'fato', '2025-02-10', 'dia'), entrada('T2', 'fato', '2025-06-01', 'dia')].map(e => (comFonte && e.evento_id === 'T1' ? {...e, fonte_da_data: FONTE_HUMANA} : e))};
      if (operacao === 'hipoteses-quadro') return {caso: 'alpha', total: 2, divergentes: [], aviso: '', hipoteses: vazio ? [] : [hip('H1', 'sustentada'), hip('H2', 'em_aberto')]};
      if (operacao === 'sugestoes-listar') {
        if (listarFalha) throw Object.assign(new Error('Operação desconhecida.'), {result: {erro: 'Operação desconhecida.', codigo: 'operacao_desconhecida'}});
        // como o de verdade com incluir_decididas: as confirmadas voltam na lista (a tela as separa); a contagem é só das abertas e das descartadas
        const lista = estado.filter(s => s.quadro === dados.quadro && (dados.incluir_decididas || s.estado !== 'confirmada'));
        return {caso: 'alpha', quadro: dados.quadro, contagem: {abertas: lista.filter(s => s.estado === 'aberta').length, descartadas: lista.filter(s => s.estado === 'descartada').length}, sugestoes: lista,
          ...(semCandidatos ? {sem_candidatos: semCandidatos} : {})};
      }
      const alvo = estado.find(s => s.id === dados.id);
      if (operacao === 'sugestoes-confirmar') {
        if (confirmarFalha) throw Object.assign(new Error(confirmarFalha.erro), {result: confirmarFalha});
        alvo.estado = 'confirmada'; return {sugestao: alvo, item: {id: alvo.tipo === 'pessoa' ? 'P' + 'f'.repeat(32) : 'T' + 'f'.repeat(32)}};
      }
      if (operacao === 'sugestoes-descartar') { alvo.estado = 'descartada'; return {sugestao: alvo, item: null}; }
      if (operacao === 'sugestoes-restaurar') { alvo.estado = 'aberta'; return {sugestao: alvo, item: null}; }
      return {};
    },
    preparar: janela => {
      const original = janela.fetch;
      janela.fetch = async (rota, opcoes) => String(rota) === '/api/integracao' ? {ok: true, json: async () => ({quadros_evidencia: true})} : original(rota, opcoes);
    }});
  m.avaliar('window.contextoCaso = () => "alpha";');
  if (!permissao) m.avaliar('window.Sessao = {pode: () => false, pronta: Promise.resolve()};');
  return m;
}
const espera = async m => { await new Promise(r => setTimeout(r, 10)); await m.esperar(10); };
async function abrirAba(m, aba) { m.$('ver-quadros').click(); await espera(m); if (aba) { m.$(`quadros-aba-${aba}`).click(); await espera(m); } }
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();

test('mapa: a sugestão entra no desenho com os três sinais, fora da contagem de itens, e a legenda e a lista a trazem', async () => {
  const m = montar({sugestoes: [PESSOA(), LIGACAO()]}); await abrirAba(m, 'mapa');
  const painel = m.$('quadros-mapa');
  const no = painel.querySelector('.mapa-no.is-sugestao');
  assert.ok(no, 'nó tracejado da sugestão');
  assert.ok(no.classList.contains('pessoa'));
  assert.equal(no.getAttribute('aria-label'), 'Sugestão da IA: Marta Reis, pessoa', 'o nome acessível começa pela origem');
  assert.ok(no.querySelector('.selo-sugestao'), 'selo "IA · sugestão" dentro do nó');
  assert.equal(no.querySelector('.selo-sugestao').getAttribute('aria-hidden'), 'true', 'o selo não repete na leitura');
  assert.match(no.querySelector('.selo-sugestao').textContent, /IA · sugestão/);
  const ligacao = painel.querySelector('.mapa-ligacao.is-sugestao');
  assert.ok(ligacao, 'ligação tracejada entre a sugestão e a entidade já no mapa');
  assert.equal(ligacao.getAttribute('aria-label'), 'Sugestão da IA: Marta Reis — sócia — Construtora Alfa Ltda.');
  assert.match(texto(painel.querySelector('.mapa-pilula.is-sugestao')), /IA · sócia/);
  assert.match(texto(painel.querySelector('.mapa-legenda')), /Sugestão da IA/);
  const conta = texto(painel.querySelector('.quadro-conta'));
  assert.match(conta, /1 pessoa ou organização · 0 ligações/, 'a contagem não inclui sugestões');
  assert.match(conta, /, 2 sugestões da IA/);
  const itens = [...painel.querySelectorAll('.sugestoes-secao .sugestao-abrir')];
  assert.equal(itens.length, 2, 'lista das sugestões (a leitura abaixo de 1024 px)');
  assert.deepEqual(m.erros, []);
});

test('mapa: o painel diz o que a IA propõe, com a evidência e a origem, e nada o apresenta como conferido', async () => {
  const m = montar({sugestoes: [PESSOA()]}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  const p = m.$('quadros-mapa').querySelector('.sugestao-painel');
  assert.ok(p, 'painel aberto');
  assert.match(texto(p), /Sugestão da IA/);
  assert.match(texto(p.querySelector('.sugestao-titulo')), /^Marta Reis · pessoa$/);
  assert.match(texto(p), /Marta Reis, sócia-administradora…/);
  assert.match(texto(p), /contrato_social_alfa\.pdf, D002 · página PDF 1 · linhas 12–14/);
  assert.match(texto(p), /IA · sustentado/);
  assert.match(texto(p), /Declaração documental/);
  assert.match(texto(p), /Da análise de \d\d\/\d\d, às \d+h\d\d/);
  assert.match(texto(p), /Ver a pergunta/);
  assert.match(texto(p), /Confirmar põe a sugestão no quadro\. A conferência no original continua no achado\./);
  assert.doesNotMatch(texto(p), /Conferido no original|✓/);
  assert.equal(p.querySelector('blockquote').getAttribute('translate'), 'no');
  const botoes = [...p.querySelectorAll('.sugestao-acoes button')].map(b => b.textContent);
  assert.deepEqual(botoes, ['Confirmar', 'Descartar'], 'Corrigir entra com os formulários');
});

test('ligação com uma ponta ainda sugestão: Confirmar fica indisponível, com a razão ligada por aria-describedby', async () => {
  const m = montar({sugestoes: [PESSOA(), LIGACAO()]}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-ligacao.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  const p = m.$('quadros-mapa').querySelector('.sugestao-painel');
  const confirmar = [...p.querySelectorAll('.sugestao-acoes button')].find(b => b.textContent === 'Confirmar');
  assert.ok(confirmar.disabled === true);
  const razao = m.doc.getElementById(confirmar.getAttribute('aria-describedby'));
  assert.match(texto(razao), /Confirme antes Marta Reis, a outra ponta da ligação\./);
  const descartar = [...p.querySelectorAll('.sugestao-acoes button')].find(b => b.textContent === 'Descartar');
  assert.ok(descartar.disabled === false, 'Descartar continua ativo');
});

test('confirmar chama a rota com requisicao_id, recarrega o quadro e anuncia; a sugestão sai da lista', async () => {
  const m = montar({sugestoes: [PESSOA()]}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  [...m.$('quadros-mapa').querySelectorAll('.sugestao-acoes button')].find(b => b.textContent === 'Confirmar').click();
  await espera(m);
  const chamada = m.chamadas.find(c => c.operacao === 'sugestoes-confirmar');
  assert.ok(chamada, 'rota de confirmar');
  assert.equal(chamada.dados.id, SID(1)); assert.equal(chamada.dados.caso, 'alpha');
  assert.match(chamada.dados.requisicao_id, /^[0-9a-f]{32}$/);
  assert.equal(m.$('quadros-mapa').querySelectorAll('.mapa-no.is-sugestao').length, 0, 'a sugestão deixou o desenho');
  assert.match(texto(m.$('quadros-anuncio')), /Sugestão confirmada: Marta Reis entrou no quadro\./);
  assert.equal(m.$('quadros-anuncio').getAttribute('role'), 'status');
});

test('confirmar recusado: o erro aparece no painel com role=alert e a sugestão continua aberta', async () => {
  const m = montar({sugestoes: [PESSOA()], confirmarFalha: {erro: 'A evidência não está mais publicada.', codigo: 'evidencia_indisponivel'}}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  const confirmar = () => [...m.$('quadros-mapa').querySelectorAll('.sugestao-acoes button')].find(b => b.textContent === 'Confirmar');
  confirmar().click(); await espera(m);
  const erro = m.$('quadros-mapa').querySelector('.sugestao-erro');
  assert.equal(erro.getAttribute('role'), 'alert'); assert.ok(erro.hidden === false);
  assert.match(texto(erro), /Não deu para confirmar: A evidência não está mais publicada\./);
  assert.equal(m.$('quadros-mapa').querySelectorAll('.mapa-no.is-sugestao').length, 1, 'continua sugestão');
  assert.ok(confirmar().disabled === false, 'o botão volta a funcionar');
});

test('descartar vai para "Descartadas (n)" e Restaurar a devolve como sugestão', async () => {
  const m = montar({sugestoes: [PESSOA()]}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  [...m.$('quadros-mapa').querySelectorAll('.sugestao-acoes button')].find(b => b.textContent === 'Descartar').click();
  await espera(m);
  assert.equal(m.$('quadros-mapa').querySelectorAll('.mapa-no.is-sugestao').length, 0);
  assert.match(texto(m.$('quadros-anuncio')), /Sugestão descartada\. Ela fica em Descartadas, com Restaurar\./);
  const caixa = m.$('quadros-mapa').querySelector('details.sugestoes-descartadas');
  assert.ok(caixa, 'Descartadas no pé do quadro');
  assert.ok(!caixa.open, 'fechada');
  assert.match(texto(caixa.querySelector('summary')), /Descartadas \(1\)/);
  caixa.querySelector('li button').click(); await espera(m);
  assert.equal(m.$('quadros-mapa').querySelectorAll('.mapa-no.is-sugestao').length, 1, 'voltou como sugestão, não como item');
  assert.equal(m.$('quadros-mapa').querySelector('details.sugestoes-descartadas'), null);
  assert.match(texto(m.$('quadros-anuncio')), /Sugestão restaurada\./);
});

test('sem permissão de editar o quadro: as ações ficam indisponíveis, com a razão, e a pessoa continua vendo a sugestão', async () => {
  const m = montar({sugestoes: [PESSOA()], permissao: false}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  const p = m.$('quadros-mapa').querySelector('.sugestao-painel');
  const botoes = [...p.querySelectorAll('.sugestao-acoes button')];
  assert.ok(botoes.length > 0 && botoes.every(b => b.disabled));
  assert.match(texto(m.doc.getElementById(botoes[0].getAttribute('aria-describedby'))), /Só repórter e editor mudam os quadros\./);
  assert.match(texto(p), /Marta Reis/);
});

test('servidor sem a rota de sugestões: o mapa abre como sempre', async () => {
  const m = montar({sugestoes: [PESSOA()], listarFalha: true}); await abrirAba(m, 'mapa');
  assert.equal(m.$('quadros-mapa').querySelectorAll('.mapa-no').length, 1);
  assert.equal(m.$('quadros-mapa').querySelectorAll('.is-sugestao').length, 0);
  assert.doesNotMatch(texto(m.$('quadros-mapa')), /sugestões? da IA/i);
  assert.deepEqual(m.erros, []);
});

test('linha do tempo: a sugestão fica na ordem das datas, com marco e cartão tracejados, e não entra na contagem do ano', async () => {
  const m = montar({sugestoes: [EVENTO()]}); await abrirAba(m, 'tempo');
  const painel = m.$('quadros-tempo');
  const eventos = [...painel.querySelectorAll('.tempo-evento')];
  assert.equal(eventos.length, 3);
  assert.ok(eventos[1].classList.contains('is-sugestao'), 'entre 10/02 e 01/06 pela data de 03/03/2025');
  const abrir = eventos[1].querySelector('.tempo-abrir');
  assert.equal(abrir.getAttribute('aria-label'), 'Sugestão da IA: Assinatura do Contrato 041/2025, 3 mar 2025, data exata');
  assert.equal(eventos[1].querySelector('.selo-sugestao').getAttribute('aria-hidden'), 'true');
  assert.match(texto(painel.querySelector('.tempo-ano-conta')), /^2 acontecimentos · 0 com documento$/, 'a sugestão não entra na contagem do ano');
  assert.match(texto(painel.querySelector('.quadro-conta')), /2 acontecimentos, 1 sugestão da IA/);
  assert.match(texto(painel.querySelector('.tempo-como-ler')), /Sugestão da IA: marco e cartão tracejados/);
  abrir.click();
  assert.equal(painel.querySelector('.quadro-lateral').hidden, false, 'o painel abre na coluna da direita');
  assert.match(texto(painel.querySelector('.quadro-lateral .sugestao-titulo')), /Assinatura do Contrato 041\/2025 · 3 mar 2025, data exata/);
  assert.equal(painel.querySelectorAll('.quadro-principal .tempo-evento').length, 3, 'a linha do tempo continua à vista');
  assert.equal(abrir.getAttribute('aria-pressed'), 'true');
});

test('linha do tempo sem sugestões: nada muda (sem selo, sem contagem extra, sem "Descartadas")', async () => {
  const m = montar({sugestoes: []}); await abrirAba(m, 'tempo');
  assert.equal(m.$('quadros-tempo').querySelectorAll('.is-sugestao').length, 0);
  assert.doesNotMatch(texto(m.$('quadros-tempo')), /sugestões? da IA|Descartadas/i);
  assert.doesNotMatch(texto(m.$('quadros-tempo').querySelector('.tempo-como-ler')), /Sugestão/);
});

test('hipóteses: grupo "Sugestões da IA (n)" entre a hipótese em aberto e as fechadas', async () => {
  const m = montar({sugestoes: [HIPOTESE()]}); await abrirAba(m, 'hipoteses');
  const principal = m.$('quadros-hipoteses').querySelector('.quadro-principal');
  const filhos = [...principal.children].map(no => no.className || no.tagName);
  const iAberta = filhos.findIndex((c, i) => /quadro-hipotese/.test(c) && /Hipótese H2/.test(texto(principal.children[i])));
  const iGrupo = filhos.findIndex(c => /sugestoes-secao/.test(c));
  const iFechada = filhos.findIndex((c, i) => /quadro-hipotese/.test(c) && /Hipótese H1/.test(texto(principal.children[i])));
  assert.ok(iAberta >= 0 && iGrupo > iAberta && iFechada > iGrupo, `ordem: aberta ${iAberta}, grupo ${iGrupo}, fechada ${iFechada}`);
  const cartao = m.$('quadros-hipoteses').querySelector('.hipotese-sugestoes .sugestao-abrir');
  assert.match(texto(cartao), /A sócia da contratada assinou o contrato também como testemunha\./);
  assert.match(texto(cartao), /contrato_social_alfa\.pdf, D002/);
  assert.equal(cartao.getAttribute('aria-label'), 'Sugestão da IA: A sócia da contratada assinou o contrato também como testemunha.');
  cartao.click();
  assert.ok(m.$('quadros-hipoteses').querySelector('.quadro-lateral .sugestao-painel'), 'painel na coluna da direita');
  assert.match(texto(m.$('quadros-hipoteses').querySelector('.sugestoes-titulo')), /Sugestões da IA \(1\)/);
});

test('B1: na linha do tempo, a evidência da data de uma sugestão leva a pílula "IA · sustentado", nunca o selo humano "Avaliação: sustentado"', async () => {
  const m = montar({sugestoes: [EVENTO()], comFonte: true}); await abrirAba(m, 'tempo');
  const evento = m.$('quadros-tempo').querySelector('.tempo-evento.is-sugestao');
  const evidencia = evento.querySelector('.tempo-evidencia');
  assert.ok(evidencia, 'a evidência da data segue a um clique');
  assert.equal(evidencia.querySelector('.quadro-selo.suporte-sustentado'), null, 'sem o selo da avaliação humana');
  assert.doesNotMatch(texto(evidencia), /Avaliação: sustentado/);
  const pilula = evidencia.querySelector('.support-badge.ai-support');
  assert.ok(pilula, 'pílula do veredito da IA');
  assert.match(texto(pilula), /^IA · sustentado$/);
  assert.match(texto(evidencia), /Declaração documental/, 'a natureza continua à vista');
  // Um item que já está no quadro, com avaliação de pessoa, continua com o selo humano.
  const outro = m.$('quadros-tempo').querySelector('.tempo-evento:not(.is-sugestao) .tempo-evidencia');
  assert.ok(outro.querySelector('.quadro-selo.suporte-sustentado'), 'o item do quadro mantém o selo da avaliação');
  assert.equal(outro.querySelector('.ai-support'), null);
});

// R1: cada razão pela qual Confirmar não está disponível (componentes.md#sugestao-ia, tabela "Quando Confirmar fica indisponível").
const BLOQUEIOS = [
  ['nao_sustentado', /A revisão da IA não sustentou esta evidência\. Corrija com outra evidência ou descarte\./],
  ['ilegivel', /A revisão da IA não conseguiu ler esta evidência\. Confira no original e corrija, ou descarte\./],
  ['achado_retirado', /A revisão da IA retirou este achado\. Corrija com outra evidência ou descarte\./],
  ['versao_substituida', /Há uma versão mais nova deste achado\. Corrija para ligar a nova versão\./],
  ['evidencia_indisponivel', /A evidência não está mais disponível\. Descarte ou corrija com outra\./],
];
for (const [codigo, razao] of BLOQUEIOS) {
  test(`R1: com bloqueio ${codigo}, Confirmar fica indisponível com a razão ligada por aria-describedby e Descartar continua ativo`, async () => {
    const m = montar({sugestoes: [{...PESSOA(), bloqueio: codigo}]}); await abrirAba(m, 'mapa');
    m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
    const botoes = [...m.$('quadros-mapa').querySelectorAll('.sugestao-acoes button')];
    const confirmar = botoes.find(b => b.textContent === 'Confirmar'), descartar = botoes.find(b => b.textContent === 'Descartar');
    assert.ok(confirmar.disabled === true);
    assert.match(texto(m.doc.getElementById(confirmar.getAttribute('aria-describedby'))), razao);
    assert.ok(descartar.disabled === false);
    confirmar.click(); await espera(m);
    assert.ok(!m.chamadas.some(c => c.operacao === 'sugestoes-confirmar'), 'nada é enviado');
  });
}

test('a9264ac: histórico divergente trava as quatro ações desta sugestão, com a razão, e o aviso decisao_divergente aparece', async () => {
  const m = montar({sugestoes: [{...PESSOA(), bloqueio: 'historico_divergente', avisos: ['decisao_divergente']}]}); await abrirAba(m, 'mapa');
  m.$('quadros-mapa').querySelector('.mapa-no.is-sugestao').dispatchEvent(new Evento('click', {bubbles: true}));
  const p = m.$('quadros-mapa').querySelector('.sugestao-painel');
  const botoes = [...p.querySelectorAll('.sugestao-acoes button')];
  assert.ok(botoes.length > 0 && botoes.every(b => b.disabled === true), 'Confirmar e Descartar travados');
  assert.match(texto(m.doc.getElementById(botoes[0].getAttribute('aria-describedby'))), /O histórico das decisões desta sugestão está divergente\. As ações ficam indisponíveis/);
  assert.match(texto(p.querySelector('.notice')), /O histórico das decisões desta sugestão está divergente: o registro precisa ser conferido antes de decidir\./);
  assert.doesNotMatch(p.querySelector('.notice').className, /danger/, 'aviso, não erro');
});

// === P98 (a): período com todas as datas, «aproximada» também na data parcial, e o motivo de não haver sugestões ===
const PERIODO = () => base(5, 'acontecimento', 'linha_tempo', {descricao: 'Vigência do contrato', datas: [
  {tipo: 'vigencia_inicio', valor: '2025-03-10', aproximada: false, fonte: 0, observacao: ''},
  {tipo: 'vigencia_fim', valor: '2026', aproximada: true, fonte: 0, observacao: 'o aditivo só dá o ano'}], retirado: false, motivo_retirada: ''});
const comDatas = (datas, descricao = 'Assinatura do Contrato 041/2025') => base(3, 'acontecimento', 'linha_tempo', {descricao, datas, retirado: false, motivo_retirada: ''});

test('período: a sugestão com duas datas mostra as duas, cada uma com o seu tipo, no nome acessível, no cartão e no painel', async () => {
  const m = montar({sugestoes: [PERIODO()]}); await abrirAba(m, 'tempo');
  const painel = m.$('quadros-tempo');
  const evento = painel.querySelector('.tempo-evento.is-sugestao'), abrir = evento.querySelector('.tempo-abrir');
  assert.equal(abrir.getAttribute('aria-label'), 'Sugestão da IA: Vigência do contrato, Início de vigência: 10 mar 2025, data exata; Fim de vigência: 2026, mês e dia não informados, data aproximada');
  assert.equal(evento.querySelector('.tempo-data-cartao-dia').textContent, '10 mar', 'a primeira data dá o lugar na linha');
  const extras = evento.querySelector('.tempo-cartao-texto .sugestao-datas');
  assert.equal(extras.getAttribute('aria-label'), 'Outras datas deste acontecimento');
  assert.equal(extras.querySelectorAll('li').length, 1, 'a primeira já está na coluna da data');
  assert.equal(texto(extras), 'Fim de vigência: 2026, mês e dia não informados, data aproximada · o aditivo só dá o ano');
  assert.equal(extras.querySelector('.sugestao-data-observacao').getAttribute('translate'), 'no', 'a observação é dado da fonte');
  abrir.click();
  const lateral = painel.querySelector('.quadro-lateral');
  assert.equal(texto(lateral.querySelector('.sugestao-titulo')), 'Vigência do contrato', 'com período o título é só a descrição');
  const lista = lateral.querySelector('.sugestao-datas');
  assert.equal(lista.getAttribute('aria-label'), 'Datas do acontecimento');
  assert.deepEqual([...lista.querySelectorAll('li')].map(texto), ['Início de vigência: 10 mar 2025, data exata', 'Fim de vigência: 2026, mês e dia não informados, data aproximada · o aditivo só dá o ano']);
});

test('uma data só: o painel e o nome acessível ficam como sempre, sem lista nem tipo repetido', async () => {
  const m = montar({sugestoes: [EVENTO()]}); await abrirAba(m, 'tempo');
  const painel = m.$('quadros-tempo');
  assert.equal(painel.querySelectorAll('.sugestao-datas').length, 0);
  painel.querySelector('.tempo-abrir').click();
  assert.equal(painel.querySelectorAll('.sugestao-datas').length, 0);
  assert.match(texto(painel.querySelector('.quadro-lateral .sugestao-titulo')), /^Assinatura do Contrato 041\/2025 · 3 mar 2025, data exata$/);
});

test('data parcial aproximada: o texto diz a precisão e que é aproximada, no painel, no nome acessível e na coluna da data', async () => {
  const m = montar({sugestoes: [comDatas([{tipo: 'fato', valor: '2025-03', aproximada: true, fonte: 0, observacao: ''}])]}); await abrirAba(m, 'tempo');
  const evento = m.$('quadros-tempo').querySelector('.tempo-evento.is-sugestao');
  assert.equal(evento.querySelector('.tempo-abrir').getAttribute('aria-label'), 'Sugestão da IA: Assinatura do Contrato 041/2025, mar 2025, dia não informado, data aproximada');
  assert.equal(texto(evento.querySelector('.tempo-data .tempo-qualificador')), 'dia não informado, data aproximada');
  const {dataLegivel} = m.janela.Quadros.sugestoes;
  assert.equal(dataLegivel({valor: '2025', aproximada: true}), '2025, mês e dia não informados, data aproximada');
  assert.equal(dataLegivel({valor: '2025', aproximada: false}), '2025, mês e dia não informados');
  assert.equal(dataLegivel({valor: '2025-03', aproximada: false}), 'mar 2025, dia não informado');
  assert.equal(dataLegivel({valor: '2025-03-03', aproximada: true}), '3 mar 2025, data aproximada');
  assert.equal(dataLegivel({valor: '2025-03-03', aproximada: false}), '3 mar 2025, data exata');
});

test('período em inglês: tipo e qualificador traduzidos', async () => {
  const m = montar({sugestoes: [PERIODO()], idioma: 'en'}); await abrirAba(m, 'tempo');
  const abrir = m.$('quadros-tempo').querySelector('.tempo-abrir');
  assert.match(abrir.getAttribute('aria-label'), /^AI suggestion: Vigência do contrato, Start of validity: 10 mar 2025, exact date; End of validity: 2026, .*approximate date$/);
});

// o motivo: dia e hora saem do relógio local, como os outros avisos de data da tela
const quando = iso => { const d = new Date(iso); return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}, às ${d.getHours()}h${String(d.getMinutes()).padStart(2, '0')}`; };
const EM = '2026-12-01T18:00:00.123456+00:00';
const MOTIVO = 'Os documentos desta rodada não citam pessoas, datas nem hipóteses que a análise possa sustentar.';
const SEM = [{rodada: 'R002', em_utc: EM, motivo: MOTIVO}, {rodada: 'R001', em_utc: '2026-11-20T09:05:00.000000+00:00', motivo: 'Outro motivo, de uma rodada mais antiga.'}];
const linha = (m, aba) => [...m.$(`quadros-${aba}`).querySelectorAll('.sugestoes-sem-candidatos')];   // só o painel da aba aberta: a aba de entrada também carrega

for (const [aba, rotulo] of [['mapa', 'mapa'], ['hipoteses', 'hipóteses'], ['tempo', 'linha do tempo']]) {
  test(`${rotulo} vazio: uma linha diz por que a IA não sugeriu nada, com a rodada e a data, e só a rodada mais recente`, async () => {
    const m = montar({sugestoes: [], vazio: true, semCandidatos: SEM}); await abrirAba(m, aba);
    const [uma, ...resto] = linha(m, aba);
    assert.equal(resto.length, 0);
    assert.equal(texto(uma), `A análise de ${quando(EM)} (rodada R002) não sugeriu nada. Motivo: ${MOTIVO}`);
    assert.equal(uma.localName, 'p');
    assert.equal(uma.hidden, false);
    assert.equal(uma.querySelector('.sugestoes-motivo').getAttribute('translate'), 'no', 'o motivo é dado do modelo');
    assert.doesNotMatch(texto(uma), /Outro motivo/);
  });
}

test('o motivo é texto: HTML, link e imagem do modelo ficam como letras, sem elemento, sem href', async () => {
  const perigo = '<a href="https://x.exemplo.org/p">clique aqui</a> <img src=x onerror=alert(1)> https://y.exemplo.org/z [rótulo](https://w.exemplo.org)';
  const m = montar({sugestoes: [], vazio: true, semCandidatos: [{rodada: 'R002', em_utc: EM, motivo: perigo}]}); await abrirAba(m, 'mapa');
  const [uma] = linha(m, 'mapa');
  const motivo = uma.querySelector('.sugestoes-motivo');
  assert.equal(motivo.textContent, perigo);
  assert.equal(motivo.children.length, 0, 'nenhum elemento dentro do motivo');
  assert.equal(uma.querySelectorAll('a, img, [href], [onerror], button, [tabindex]').length, 0);
});

test('os textos fixos do servidor e o motivo vazio: «motivo não informado» e «motivo omitido» em português e em inglês', async () => {
  for (const [motivo, pt, en] of [['motivo não informado', 'Motivo: motivo não informado', 'Reason: reason not given'],
    ['motivo omitido: trazia CPF ou CNPJ', 'Motivo: motivo omitido: trazia CPF ou CNPJ', 'Reason: reason left out: it carried a CPF or CNPJ'], ['', 'Motivo: motivo não informado', 'Reason: reason not given']]) {
    const dados = {sugestoes: [], vazio: true, semCandidatos: [{rodada: 'R002', em_utc: EM, motivo}]};
    const a = montar(dados); await abrirAba(a, 'mapa'); assert.ok(texto(linha(a, 'mapa')[0]).endsWith(pt), texto(linha(a, 'mapa')[0]));
    const b = montar({...dados, idioma: 'en'}); await abrirAba(b, 'mapa');
    assert.equal(texto(linha(b, 'mapa')[0]), `The analysis of ${quando(EM).replace(', às ', ', at ')} (round R002) suggested nothing. ${en}`);
  }
});

test('sem data ou sem rodada na entrada: a frase curta, sem quebrar', async () => {
  const m = montar({sugestoes: [], vazio: true, semCandidatos: [{rodada: 'R002', em_utc: null, motivo: MOTIVO}]}); await abrirAba(m, 'hipoteses');
  assert.equal(texto(linha(m, 'hipoteses')[0]), `A análise não sugeriu nada. Motivo: ${MOTIVO}`);
});

test('sem o campo (rodada antiga, servidor antigo) ou com lista vazia: nada aparece, e o estado vazio fica como estava', async () => {
  for (const semCandidatos of [undefined, [], [null, 'texto']]) {
    for (const aba of ['mapa', 'hipoteses', 'tempo']) {
      const m = montar({sugestoes: [], vazio: true, semCandidatos}); await abrirAba(m, aba);
      assert.equal(linha(m, aba).length, 0, aba);
      assert.equal(m.$(`quadros-${aba}`).querySelectorAll('.quadro-estado').length, 1, 'o estado vazio continua');
    }
  }
});

test('o motivo só aparece com o quadro vazio de sugestões: com sugestão aberta, com descartada ou com itens, nada', async () => {
  const sem = [{rodada: 'R002', em_utc: EM, motivo: MOTIVO}];
  const aberta = montar({sugestoes: [PESSOA()], vazio: true, semCandidatos: sem}); await abrirAba(aberta, 'mapa'); assert.equal(linha(aberta, 'mapa').length, 0);
  const descartada = montar({sugestoes: [{...PESSOA(), estado: 'descartada'}], vazio: true, semCandidatos: sem}); await abrirAba(descartada, 'mapa'); assert.equal(linha(descartada, 'mapa').length, 0);
  for (const aba of ['mapa', 'hipoteses', 'tempo']) { const cheio = montar({sugestoes: [], semCandidatos: sem}); await abrirAba(cheio, aba); assert.equal(linha(cheio, aba).length, 0, `${aba} com itens`); }
  const filtrado = montar({sugestoes: [], filtroSemItens: true, semCandidatos: sem}); await abrirAba(filtrado, 'tempo');
  const caixa = filtrado.$('quadros-tempo').querySelector('#tempo-tipo-fato'); caixa.checked = true; caixa.dispatchEvent(new Evento('change', {bubbles: true})); await espera(filtrado);
  assert.match(texto(filtrado.$('quadros-tempo')), /Nenhum acontecimento tem os tipos de data escolhidos/, 'o filtro valeu');
  assert.equal(linha(filtrado, 'tempo').length, 0, 'com filtro de tipos a mensagem é outra: o motivo não se aplica');
});

// === P98, B1 da Coruja: a linha não diz «não sugeriu nada» quando uma análise igual ou mais nova sugeriu (em qualquer estado) ===
const deRodada = (s, rodada, em) => ({...s, analise: {...ANALISE, rodada, em_utc: em}});
const confirmada = (s, rodada, em) => ({...deRodada(s, rodada, em), estado: 'confirmada', decisao: {item_id: 'P' + 'f'.repeat(32), por: 'Ana Lima', em_utc: em, corrigida: false}});
const SEM_R002 = [{rodada: 'R002', em_utc: EM, motivo: MOTIVO}];

test('B1: sugestão confirmada de rodada mais nova (o item depois tirado do quadro): a linha não aparece, no mapa e nas hipóteses', async () => {
  const mapa = montar({sugestoes: [confirmada(PESSOA(), 'R003', '2026-12-01T19:30:00+00:00')], vazio: true, semCandidatos: SEM_R002}); await abrirAba(mapa, 'mapa');
  assert.equal(linha(mapa, 'mapa').length, 0, 'mapa');
  const hip = {...confirmada(HIPOTESE(), 'R003', '2026-12-01T19:30:00+00:00')};
  const hipoteses = montar({sugestoes: [hip], vazio: true, semCandidatos: SEM_R002}); await abrirAba(hipoteses, 'hipoteses');
  assert.equal(linha(hipoteses, 'hipoteses').length, 0, 'hipóteses');
  const tempo = montar({sugestoes: [confirmada(EVENTO(), 'R003', '2026-12-01T19:30:00+00:00')], vazio: true, semCandidatos: SEM_R002}); await abrirAba(tempo, 'tempo');
  assert.equal(linha(tempo, 'tempo').length, 0, 'linha do tempo');
});

test('B1: sugestão de rodada IGUAL em qualquer estado (aberta, descartada, confirmada) apaga a linha; de rodada MAIS ANTIGA não', async () => {
  for (const estado of ['aberta', 'descartada', 'confirmada']) {
    const s = estado === 'confirmada' ? confirmada(PESSOA(), 'R002', EM) : {...deRodada(PESSOA(), 'R002', EM), estado};
    const m = montar({sugestoes: [s], vazio: true, semCandidatos: SEM_R002}); await abrirAba(m, 'mapa');
    assert.equal(linha(m, 'mapa').length, 0, `${estado} de R002`);
  }
  // (no mapa e nas hipóteses a descartada já tira o estado vazio; a linha do tempo mostra o estado vazio e a linha, pois a descartada não entra na linha)
  for (const estado of ['descartada', 'confirmada']) {
    const s = estado === 'confirmada' ? confirmada(EVENTO(), 'R001', '2026-11-20T09:05:00+00:00') : {...deRodada(EVENTO(), 'R001', '2026-11-20T09:05:00+00:00'), estado};
    const m = montar({sugestoes: [s], vazio: true, semCandidatos: SEM_R002}); await abrirAba(m, 'tempo');
    assert.equal(linha(m, 'tempo').length, 1, `${estado} de R001 (mais antiga que a entrada R002): a linha é verdadeira`);
  }
  const igual = montar({sugestoes: [{...deRodada(EVENTO(), 'R002', EM), estado: 'descartada'}], vazio: true, semCandidatos: SEM_R002}); await abrirAba(igual, 'tempo');
  assert.equal(linha(igual, 'tempo').length, 0, 'descartada de R002 na linha do tempo');
});

test('B1: ids fora do padrão comparam pela data; sem como comparar, a linha some', async () => {
  const sem = [{rodada: 'rodada-b', em_utc: EM, motivo: MOTIVO}];
  const antiga = montar({sugestoes: [{...deRodada(EVENTO(), 'rodada-a', '2026-11-20T09:05:00+00:00'), estado: 'descartada'}], vazio: true, semCandidatos: sem}); await abrirAba(antiga, 'tempo');
  assert.equal(linha(antiga, 'tempo').length, 1, 'mais antiga pela data');
  const nova = montar({sugestoes: [{...deRodada(EVENTO(), 'rodada-c', '2026-12-02T09:05:00+00:00'), estado: 'descartada'}], vazio: true, semCandidatos: sem}); await abrirAba(nova, 'tempo');
  assert.equal(linha(nova, 'tempo').length, 0, 'mais nova pela data');
  const semData = montar({sugestoes: [{...deRodada(EVENTO(), 'rodada-c', null), estado: 'descartada'}], vazio: true, semCandidatos: [{rodada: 'rodada-b', em_utc: null, motivo: MOTIVO}]}); await abrirAba(semData, 'tempo');
  assert.equal(linha(semData, 'tempo').length, 0, 'sem como comparar: some');
});

test('R1: tipo de data com nome do protótipo ou com marcação não vira função nem HTML: sai o código, como texto', async () => {
  for (const tipo of ['constructor', '__proto__', 'toString', 'hasOwnProperty', '<b>x</b>', '{rodada}']) {
    const sug = comDatas([{tipo: 'fato', valor: '2025-03-10', aproximada: false, fonte: 0, observacao: ''}, {tipo, valor: '2026', aproximada: true, fonte: 0, observacao: ''}]);
    const m = montar({sugestoes: [sug]}); await abrirAba(m, 'tempo');
    const painel = m.$('quadros-tempo');
    assert.ok(painel.querySelector('.tempo-abrir').getAttribute('aria-label').includes(`; ${tipo}: 2026, `), tipo);
    assert.ok(texto(painel.querySelector('.tempo-cartao-texto .sugestao-datas')).startsWith(`${tipo}: 2026`), tipo);
    assert.equal(painel.querySelectorAll('b').length, 0, `${tipo}: nenhum elemento a mais`);
    assert.deepEqual(m.erros, [], tipo);
  }
});

test('R2: o motivo longo é cortado na tela em 500 caracteres, com reticências, sem partir um caractere', async () => {
  const longo = `${'a'.repeat(499)}😀${'b'.repeat(20000)}`;
  const m = montar({sugestoes: [], vazio: true, semCandidatos: [{rodada: 'R002', em_utc: EM, motivo: longo}]}); await abrirAba(m, 'mapa');
  const motivo = linha(m, 'mapa')[0].querySelector('.sugestoes-motivo').textContent;
  assert.equal([...motivo].length, 501);
  assert.ok(motivo.endsWith('😀…'), 'termina inteiro, com as reticências');
  const exato = 'c'.repeat(500);
  const n = montar({sugestoes: [], vazio: true, semCandidatos: [{rodada: 'R002', em_utc: EM, motivo: exato}]}); await abrirAba(n, 'mapa');
  assert.equal(linha(n, 'mapa')[0].querySelector('.sugestoes-motivo').textContent, exato, 'com 500 não corta');
});

test('R3: entrada malformada não produz linha nenhuma (e não derruba a tela)', async () => {
  for (const ruim of [[1, 2], 'texto', 7, {rodada: 7, em_utc: EM, motivo: 'm'}, {rodada: '', em_utc: EM, motivo: 'm'}, {rodada: 'R'.repeat(41), em_utc: EM, motivo: 'm'}, {em_utc: EM, motivo: 'm'},
    {rodada: 'R002', em_utc: EM, motivo: {a: 1}}, {rodada: 'R002', em_utc: EM, motivo: 5}, {rodada: 'R002', em_utc: '<img>', motivo: 'm'}, {rodada: 'R002', em_utc: 20261201, motivo: 'm'}]) {
    const m = montar({sugestoes: [], vazio: true, semCandidatos: [ruim]}); await abrirAba(m, 'mapa');
    assert.equal(linha(m, 'mapa').length, 0, JSON.stringify(ruim));
    assert.equal(m.$('quadros-mapa').querySelectorAll('.quadro-estado').length, 1, 'o estado vazio continua');
    assert.deepEqual(m.erros, []);
  }
  // a entrada ruim na frente não deixa passar a seguinte: só a primeira vale
  const m = montar({sugestoes: [], vazio: true, semCandidatos: [{rodada: 7}, {rodada: 'R001', em_utc: EM, motivo: MOTIVO}]}); await abrirAba(m, 'mapa');
  assert.equal(linha(m, 'mapa').length, 0);
});
