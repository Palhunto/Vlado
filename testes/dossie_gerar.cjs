'use strict';
// Dossiê de verificação, o diálogo e a versão interna (interface/dossie.js e dossie_gerar.js; componentes.md#dossie): o resumo do texto, «Gerar», «Montando o dossiê…», os downloads,
// os SHA-256, as falhas e o inglês. As respostas do servidor são as reais (testes/fixtures/dossie/, de testes/gerar_fixtures_dossie.py).
const test = require('node:test');
const assert = require('node:assert/strict');
const {ler, montar, Erro, texto, por} = require('./dossie_apoio.cjs');

const FX = Object.fromEntries(['resumo_antes_da_publicacao', 'resumo_entrega_bloqueada', 'resumo_liberado', 'geracoes_vazia', 'geracoes', 'gerar_interno'].map(n => [n, ler(n)]));
const TEXTO = FX.resumo_liberado.textos[0].texto_id;
const HEX32 = /^[0-9a-f]{32}$/;

function abrir({resumo = FX.resumo_liberado, geracoes = FX.geracoes_vazia, extras = {}, ...resto} = {}) {
  return montar({respostas: {'dossie-resumo': resumo, 'dossie-geracoes': geracoes, 'dossie-entregas': {geracoes: [], total: 0, divergentes: []}, ...extras}, ...resto});
}
async function aberto(m) {
  m.janela.Dossie.abrir({caso: 'alfa', textoId: TEXTO}); await m.esperar(14);
  return m.janela.document.querySelector('.dossie-dialogo');
}

test('o diálogo mostra a linha de resumo do texto e a versão interna, sem pedir a IA', async () => {
  const m = abrir(); const d = await aberto(m);
  assert.ok(d, 'o diálogo abre');
  assert.match(texto(d.closest('dialog')), /^Dossiê de verificação/);
  assert.equal(texto(d.querySelector('.dossie-resumo')), 'Versão 1 do texto · publicado em 25/11 · 3 afirmações, 2 incompletas');
  assert.deepEqual(m.de('dossie-resumo')[0].dados, {caso: 'alfa', texto_id: TEXTO});
  assert.ok(por(d, 'Gerar'), 'o botão principal');
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), null);
  assert.deepEqual(m.chamadas.filter(c => /pergunta|rodada|inferencia/.test(c.operacao)), [], 'nenhuma chamada de IA');
  assert.deepEqual(m.erros, []);
});

test('«Gerar» pede a geração interna com um requisicao_id, mostra «Montando o dossiê…» e depois o PDF, o pacote e os SHA-256', async () => {
  let solta; const preso = new Promise(r => { solta = r; });
  const m = abrir({extras: {'dossie-gerar-interno': async () => { await preso; return FX.gerar_interno; }}});
  const d = await aberto(m);
  por(d, 'Gerar').click(); await m.esperar(6);
  const ocupado = por(d, 'Montando o dossiê…');
  assert.ok(ocupado, 'o botão diz que está montando'); assert.equal(ocupado.getAttribute('aria-disabled'), 'true'); assert.equal(ocupado.getAttribute('aria-busy'), 'true');
  ocupado.click(); await m.esperar(4); assert.equal(m.de('dossie-gerar-interno').length, 1, 'o segundo clique não duplica o pedido');
  solta(); await m.esperar(14);
  const chamada = m.de('dossie-gerar-interno')[0].dados;
  assert.equal(chamada.caso, 'alfa'); assert.equal(chamada.texto_id, TEXTO); assert.match(chamada.requisicao_id, HEX32); assert.equal(chamada.autor, undefined, 'com conta, o nome vem da conta');
  const nova = d.querySelector('.dossie-geracao-nova');
  assert.match(texto(nova), /^Dossiê número 1 · 29\/11, 12h00 · por Ana Lima/);
  assert.ok(por(nova, 'Baixar PDF')); assert.ok(por(nova, 'Baixar pacote (ZIP)'));
  const hashes = [...nova.querySelectorAll('.dossie-hash')].map(texto);
  assert.deepEqual(hashes, [FX.gerar_interno.pdf_sha256, FX.gerar_interno.pacote_sha256].map(h => h.replace(/(.{8})(?=.)/g, '$1 ')), 'os SHA-256 em grupos de 8');
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), null, 'o botão volta');
  assert.deepEqual(m.erros, []);
});

test('baixar o PDF e o pacote pede ao servidor o arquivo da geração, que confere o hash; a falha aparece junto da geração', async () => {
  let falha = false;
  const m = abrir({geracoes: FX.geracoes, extras: {'dossie-baixar': () => { if (falha) throw Erro('O arquivo desta geração mudou ou não está acessível: gere o dossiê de novo. Nada foi entregue.', 'dossie_arquivo_mudou'); return {size: 3, type: 'application/pdf'}; }}});
  const d = await aberto(m);
  const g = FX.geracoes.geracoes[0];
  const cartao = d.querySelector('.dossie-geracao');
  assert.match(texto(cartao), /^Dossiê número 1/);
  por(cartao, 'Baixar PDF').click(); await m.esperar(6);
  por(cartao, 'Baixar pacote (ZIP)').click(); await m.esperar(6);
  assert.deepEqual(m.de('dossie-baixar').map(c => c.dados), [{caso: 'alfa', id: g.id, arquivo: 'pdf'}, {caso: 'alfa', id: g.id, arquivo: 'pacote'}]);
  falha = true; por(cartao, 'Baixar PDF').click(); await m.esperar(6);
  const erro = cartao.querySelector('[role="alert"]');
  assert.match(texto(erro), /O arquivo desta geração mudou ou não está acessível/); assert.match(texto(erro), /^✕/);
  assert.deepEqual(m.erros, []);
});

test('a linha «Último» e a lista das gerações anteriores vêm do servidor', async () => {
  const m = abrir({geracoes: FX.geracoes}); const d = await aberto(m);
  assert.equal(texto(d.querySelector('.dossie-ultimo')), 'Último: interno, 29/11, 12h00, por Ana Lima');
  assert.equal(texto(d.querySelector('.dossie-subtitulo')), 'Gerações deste texto');
});

test('repetir sem mudança devolve a geração que já existia, e a tela diz isso em vez de mostrar outra', async () => {
  const existente = FX.geracoes.geracoes[0];
  const m = abrir({geracoes: FX.geracoes, extras: {'dossie-gerar-interno': existente}});
  const d = await aberto(m);
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-estado')), /Nada mudou desde o dossiê número 1: esta é a geração que já existia\./);
  assert.equal(d.querySelectorAll('.dossie-geracao').length, 1, 'uma só geração na tela');
});

test('o original que não bate com o hash: a frase do servidor, sem «Tentar de novo»; outra falha: frase calma com «Tentar de novo» e «Detalhes»', async () => {
  let vez = 0;
  const m = abrir({extras: {'dossie-gerar-interno': () => {
    vez++;
    if (vez === 1) throw Erro('O dossiê não foi gerado: o original de D004 não é mais o arquivo recebido. Avise o dono da redação.', 'dossie_original_mudou', {parametros: {documento: 'D004'}});
    // a falha interna do servidor (interface_pesquisa.falha_interna): a frase fixa com a referência; esta, sim, é «tente de novo»
    throw Erro('Falha ao processar a requisição no servidor. Tente de novo; se continuar, avise quem administra a Mesa (ref. 0a1b2c3d).', 'falha_interna', {parametros: {ref: '0a1b2c3d'}});
  }}});
  const d = await aberto(m);
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-estado')), /^✕ O dossiê não foi gerado: o original de D004 não é mais o arquivo recebido\. Avise o dono da redação\.$/);
  assert.equal(por(d, 'Tentar de novo'), undefined);
  por(d, 'Gerar').click(); await m.esperar(14);
  const falha = d.querySelector('.dossie-falha');
  assert.match(texto(falha), /^✕ Não foi possível montar o dossiê\. Nada foi alterado\. Tente de novo\./);
  assert.ok(por(falha, 'Tentar de novo')); const detalhes = por(falha, 'Detalhes'); assert.equal(falha.querySelector('.dossie-detalhes').hidden, true);
  detalhes.click(); assert.equal(falha.querySelector('.dossie-detalhes').hidden, false); assert.match(texto(falha.querySelector('.dossie-detalhes')), /\(ref\. 0a1b2c3d\)/);
  assert.notEqual(m.de('dossie-gerar-interno')[0].dados.requisicao_id, m.de('dossie-gerar-interno')[1].dados.requisicao_id, 'outra tentativa é outra geração');
});

test('sem conexão, «Tentar de novo» repete o mesmo requisicao_id (a mesma tentativa devolve a mesma geração)', async () => {
  const m = abrir({extras: {'dossie-gerar-interno': FX.gerar_interno}});
  const original = m.janela.fetch; let caiu = false;
  m.janela.fetch = async (endereco, opcoes) => { if (!caiu && String(endereco).endsWith('/dossie-gerar-interno')) { caiu = true; m.chamadas.push({operacao: 'dossie-gerar-interno', dados: JSON.parse(opcoes.body)}); throw new TypeError('queda'); } return original(endereco, opcoes); };
  const d = await aberto(m);
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-falha')), /Não foi possível montar o dossiê/);
  por(d, 'Tentar de novo').click(); await m.esperar(14);
  const [a, b] = m.de('dossie-gerar-interno').map(c => c.dados.requisicao_id);
  assert.equal(a, b);
  assert.ok(d.querySelector('.dossie-geracao-nova'));
});

test('texto sem afirmações: «Gerar» desabilitado com a razão; antes da publicação a tela avisa que o dossiê sai marcado', async () => {
  const vazio = JSON.parse(JSON.stringify(FX.resumo_antes_da_publicacao)); vazio.textos[0].resumo.afirmacoes = 0; vazio.textos[0].resumo.incompletas = 0;
  const m = abrir({resumo: vazio}); const d = await aberto(m);
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), 'true');
  assert.match(texto(d.querySelector('.dossie-avisos')), /O texto ainda não tem afirmações a conferir\./);
  assert.match(texto(d.querySelector('.dossie-avisos')), /Antes da publicação: o dossiê sai marcado «Antes da publicação», com o texto da versão 1 da Mesa, não o publicado\./);
  por(d, 'Gerar').click(); await m.esperar(4); assert.equal(m.de('dossie-gerar-interno').length, 0);
});

test('o leitor baixa o que já foi gerado, mas não gera', async () => {
  const m = abrir({geracoes: FX.geracoes, pode: op => op !== 'dossie-gerar-interno'}); const d = await aberto(m);
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), 'true');
  assert.match(texto(d.querySelector('.dossie-avisos')), /Você baixa o que já foi gerado\. Gerar é de quem trabalha na matéria\./);
  assert.ok(por(d.querySelector('.dossie-geracao'), 'Baixar PDF'));
});

// QA da Sonda (1692831f): a tela dizia «Seu nome (opcional)» e o servidor recusava sem o nome (caderno.autoria), com «Tente de novo» e a causa em Detalhes.
// O lado certo é o do servidor (CONTRATO_DOSSIE: no modo local o registro guarda o autor declarado): o nome é obrigatório e a falta aparece antes de pedir.
test('no modo local «Seu nome» é obrigatório: sem ele nada vai ao servidor e o campo diz o que falta; com ele, vai como autor e fica lembrado', async () => {
  const m = abrir({modo: 'local', extras: {'dossie-gerar-interno': FX.gerar_interno}}); const d = await aberto(m);
  const campo = d.querySelector('.dossie-campo'); assert.equal(campo.hidden, false);
  assert.equal(texto(campo.querySelector('.dossie-rotulo')), 'Seu nome'); assert.doesNotMatch(texto(d), /opcional/);
  const entrada = campo.querySelector('input'); assert.equal(entrada.value, ''); assert.equal(entrada.getAttribute('aria-required'), 'true');
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-interno').length, 0, 'sem o nome, nenhum pedido');
  assert.equal(texto(campo.querySelector('.dossie-erro-campo')), '✕ Informe o seu nome.'); assert.equal(entrada.getAttribute('aria-invalid'), 'true');
  assert.equal(d.querySelector('.dossie-falha'), null, 'nada de «Tente de novo»');
  entrada.value = '   '; entrada.dispatchEvent(new m.janela.Event('input')); por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-interno').length, 0, 'só espaços também não é nome');
  entrada.value = 'Ana Lima'; entrada.dispatchEvent(new m.janela.Event('input')); entrada.dispatchEvent(new m.janela.Event('change'));
  assert.equal(campo.querySelector('.dossie-erro-campo').hidden, true, 'a mensagem some quando a pessoa escreve');
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-interno')[0].dados.autor, 'Ana Lima');
  assert.equal(m.janela.localStorage.getItem('vlado-autor'), 'Ana Lima');
  assert.deepEqual(m.erros, []);
});

test('a recusa do servidor pelo nome mostra a frase dela, sem «Tente de novo» nem Detalhes, nas duas línguas', async () => {
  for (const [idioma, frase] of [['pt', /^✕ Autor da geração: informe texto válido, até 120 caracteres\.$/], ['en', /^✕ Author of the generation: enter valid text, up to 120 characters\.$/]]) {
    const m = abrir({modo: 'local', idioma, extras: {'dossie-gerar-interno': () => { throw Erro('Autor da geração: informe texto válido, até 120 caracteres.', 'dossie_autor_invalido'); }}});
    const d = await aberto(m);
    const entrada = d.querySelector('.dossie-campo input'); entrada.value = 'Ana Lima'; entrada.dispatchEvent(new m.janela.Event('input'));
    por(d, idioma === 'pt' ? 'Gerar' : 'Generate').click(); await m.esperar(14);
    assert.equal(m.de('dossie-gerar-interno').length, 1);
    assert.match(texto(d.querySelector('.dossie-estado')), frase, idioma);
    assert.equal(d.querySelector('.dossie-falha'), null, idioma); assert.equal(por(d, 'Tentar de novo'), undefined); assert.equal(por(d, 'Try again'), undefined);
  }
});

test('com conta o campo do nome não aparece e o pedido não leva autor (o servidor usa o nome da conta)', async () => {
  const m = abrir({extras: {'dossie-gerar-interno': FX.gerar_interno}}); const d = await aberto(m);
  assert.equal(d.querySelector('.dossie-campo').hidden, true);
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(m.de('dossie-gerar-interno').length, 1); assert.equal('autor' in m.de('dossie-gerar-interno')[0].dados, false);
});

// B2 da Coruja em 5e3c03a0: só passa à vista a recusa com código da lista (D.eRecusa); qualquer outra resposta, mesmo com frase, pode ser texto interno
// («Expecting value…», «'utf-8' codec…», e em inglês «The request is not valid JSON», que é falso): «Tente de novo», com a frase em Detalhes.
test('resposta com código fora da lista de recusas não vai ao aviso: «Tente de novo», com a frase só em Detalhes, nas duas línguas', async () => {
  for (const [idioma, codigo, frase] of [['pt', 'json_invalido', 'Expecting value: line 1 column 1 (char 0)'], ['pt', 'erro', "'utf-8' codec can't decode byte 0xff in position 0"],
    ['en', 'json_invalido', 'Expecting value: line 1 column 1 (char 0)']]) {
    const m = abrir({idioma, extras: {'dossie-gerar-interno': () => { throw Erro(frase, codigo); }}}); const d = await aberto(m);
    por(d, idioma === 'pt' ? 'Gerar' : 'Generate').click(); await m.esperar(14);
    const falha = d.querySelector('.dossie-falha'); assert.ok(falha, `${idioma} ${codigo}`);
    const aviso = texto(falha.querySelector('.dossie-aviso'));
    assert.doesNotMatch(aviso, /Expecting|codec|not valid JSON/, `${idioma} ${codigo}: o texto interno não vai ao aviso`);
    assert.ok(por(falha, idioma === 'pt' ? 'Tentar de novo' : 'Try again')); assert.equal(falha.querySelector('.dossie-detalhes').hidden, true);
  }
});

test('geração retirada (um documento virou fonte protegida): sem downloads e com a explicação', async () => {
  const retirada = {...FX.geracoes.geracoes[0], retirada: true, arquivos_para_baixar: [], motivo_da_retirada: 'x'};
  const m = abrir({geracoes: {...FX.geracoes, geracoes: [retirada]}}); const d = await aberto(m);
  const cartao = d.querySelector('.dossie-geracao');
  assert.equal(por(cartao, 'Baixar PDF'), undefined);
  assert.match(texto(cartao), /Retirada: um documento citado virou fonte protegida depois desta geração/);
});

test('em inglês: título, resumo, botões, falhas e hashes sem tradução', async () => {
  const m = abrir({idioma: 'en', geracoes: FX.geracoes, extras: {'dossie-gerar-interno': () => { throw Erro('O dossiê não foi gerado: o original de D004 não é mais o arquivo recebido. Avise o dono da redação.', 'dossie_original_mudou', {parametros: {documento: 'D004'}}); }}});
  const d = await aberto(m);
  assert.match(texto(d.closest('dialog')), /^Verification dossier/);
  assert.equal(texto(d.querySelector('.dossie-resumo')), 'Text version 1 · published on 25/11 · 3 claims, 2 incomplete');
  assert.equal(texto(d.querySelector('.dossie-ultimo')), 'Latest: internal, 29/11, 12:00, by Ana Lima');
  assert.ok(por(d, 'Generate')); assert.ok(por(d.querySelector('.dossie-geracao'), 'Download PDF')); assert.ok(por(d.querySelector('.dossie-geracao'), 'Download package (ZIP)'));
  assert.equal(texto(d.querySelector('.dossie-subtitulo')), 'Generations of this text');
  por(d, 'Generate').click(); await m.esperar(14);
  assert.match(texto(d.querySelector('.dossie-estado')), /^✕ The dossier was not generated: the original of D004 is no longer the file that was received\. Tell the newsroom owner\.$/);
});

test('com mais de um texto na apuração, a pessoa escolhe qual', async () => {
  const dois = JSON.parse(JSON.stringify(FX.resumo_liberado)); dois.textos.push({...dois.textos[0], texto_id: 'Coutro', titulo: 'Outro texto'}); dois.total = 2;
  const m = montar({respostas: {'dossie-resumo': dois, 'dossie-geracoes': FX.geracoes_vazia, 'dossie-entregas': {geracoes: []}}});
  m.janela.Dossie.abrir({caso: 'alfa'}); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  const lista = d.querySelector('select'); assert.equal(lista.options.length, 2);
  lista.value = 'Coutro'; lista.dispatchEvent(new m.janela.Event('change')); await m.esperar(14);
  assert.deepEqual(m.de('dossie-geracoes').map(c => c.dados.texto_id), [TEXTO, 'Coutro']);
});

test('a data de «publicado em» é a que o veículo informou, a mesma da barra e do cartão, não o UTC convertido (R1 da Coruja)', async () => {
  const manaus = JSON.parse(JSON.stringify(FX.resumo_liberado));
  manaus.textos[0].publicado_em = {data: '2026-11-25', hora: '23:30', fuso: 'America/Manaus', utc: '2026-11-26T03:30:00+00:00'};   // 23h30 em Manaus já é dia 26 em UTC e em Brasília
  const m = abrir({resumo: manaus}); const d = await aberto(m);
  assert.equal(texto(d.querySelector('.dossie-resumo')), 'Versão 1 do texto · publicado em 25/11 · 3 afirmações, 2 incompletas');
});

test('sem a sessão a tela não oferece ação: «Gerar» fica indisponível (N1 da Coruja)', async () => {
  const m = abrir({geracoes: FX.geracoes}); await m.esperar(20);   // a Mesa termina de carregar com a sessão; depois a sessão some
  m.avaliar('window.Sessao = undefined;');
  m.janela.Dossie.abrir({caso: 'alfa', textoId: TEXTO}); await m.esperar(14);
  const d = m.janela.document.querySelector('.dossie-dialogo');
  assert.equal(por(d, 'Gerar').getAttribute('aria-disabled'), 'true');
  assert.equal(m.janela.Dossie.pode('dossie-gerar-interno'), false);
  por(d, 'Gerar').click(); await m.esperar(4); assert.equal(m.de('dossie-gerar-interno').length, 0);
});

test('«Último» aparece e se atualiza quando uma geração sai, sem reabrir o diálogo (N2 da Coruja)', async () => {
  const m = abrir({extras: {'dossie-gerar-interno': FX.gerar_interno}}); const d = await aberto(m);
  assert.equal(d.querySelector('.dossie-ultimo').hidden, true, 'sem geração, sem linha');
  por(d, 'Gerar').click(); await m.esperar(14);
  assert.equal(d.querySelector('.dossie-ultimo').hidden, false);
  assert.equal(texto(d.querySelector('.dossie-ultimo')), 'Último: interno, 29/11, 12h00, por Ana Lima');
});

// Os botões de opção «Interno» e «Para entrega» são os da casa (como .nova-opcao): em linha com o texto, 20 px e na cor de acento; a regra geral de `label` é em coluna e peso 600.
test('os botões de opção das duas versões ficam ao lado do texto, no tamanho e na cor dos outros da Mesa (QA final, E)', () => {
  const css = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', 'interface', 'dossie.css'), 'utf8');
  const regra = seletor => (new RegExp(`^\\${seletor}\\{([^}]*)\\}`, 'm').exec(css)?.[1] || '').split(';');
  for (const d of ['flex-direction:row', 'align-items:flex-start', 'font-weight:400', 'min-height:44px']) assert.ok(regra('.dossie-opcao').includes(d), d);
  for (const d of ['flex:none', 'width:var(--espaco-5)', 'height:var(--espaco-5)', 'min-height:0', 'accent-color:var(--theme-accent)']) assert.ok(regra('.dossie-opcao input').includes(d), d);
});
