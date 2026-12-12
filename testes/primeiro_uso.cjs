'use strict';
// Primeiro uso, parte 1 (interface/primeiro_uso.js; CONTRATO_PRIMEIRO_USO, Viga): o estado do servidor decide; no primeiro acesso (ausente) a tela cria o exemplo e mostra "Preparando…"; removido não recria sozinho;
// a pílula "Exemplo" vem de `exemplo: true` do catálogo; o menu Ajuda tem "Ver o tour de novo", "Recriar" e "Remover" (com o diálogo); a área de envio do exemplo diz que ele não recebe documentos.
// Servidor simulado pelo contrato. Dados sintéticos.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

const REAL = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: []};
const EXEMPLO = {id: 'exemplo_6e97', titulo: 'Exemplo: Estrada do Campo Verde', rodadas: [], exemplo: true};
const pronto = (extra = {}) => ({tour: 'visto', exemplo: {estado: 'pronto', caso: EXEMPLO.id, versao_pacote: '1', titulo: EXEMPLO.titulo, titulo_en: 'Example: Estrada do Campo Verde', conversa: 'c1',
  convite_a_revisar: {redacao_id: 'C1', afirmacao_id: 'F1'}, capacidades: ['redacao-revisar'], ...extra}});

function abrir({estado, casos = [REAL, EXEMPLO], idioma = 'pt', criar = null, url = 'http://127.0.0.1:8765/?area=inicio'} = {}) {
  const corrente = {estado: structuredClone(estado)}, catalogo = structuredClone(casos);
  const trocar = novo => catalogo.splice(0, catalogo.length, ...structuredClone(novo));   // o catálogo é lido pelo harness na hora de cada /api/catalogo
  let remocao = null;   // a recusa pedida por falharRemocao: deixa o exemplo na lixeira, ou (fica) como estava
  const mesa = criarMesa({papel: 'admin', modo: 'piloto', desktop: true, idioma, url, scripts: [...PILHA, 'primeiro_uso.js'], armazenamento: {'vlado-idioma': idioma}, catalogo,
    api: (operacao, dados) => {
      if (operacao === 'primeiro-uso-estado') return structuredClone(corrente.estado);
      if (operacao === 'exemplo-criar' || operacao === 'exemplo-recriar') {
        if (criar) return criar(operacao, dados, corrente, trocar);
        corrente.estado = pronto({tour: null}); trocar([REAL, EXEMPLO]); return structuredClone(corrente.estado);
      }
      if (operacao === 'exemplo-remover') {
        if (remocao) { if (!remocao.fica) { corrente.estado = naPartida(); trocar([REAL]); } throw Object.assign(new Error('recusa sintética'), {result: {erro: 'recusa sintética'}}); }
        corrente.estado = {tour: 'visto', exemplo: {estado: 'removido'}}; trocar([REAL]); return structuredClone(corrente.estado);
      }
      if (operacao === 'primeiro-uso-tour') { corrente.estado = {...corrente.estado, tour: dados.estado === 'reiniciar' ? null : dados.estado}; return structuredClone(corrente.estado); }
      return {};
    }});
  return {mesa, corrente, trocar, chamadas: op => mesa.chamadas.filter(c => c.operacao === op), falharRemocao: (como = {}) => { remocao = como; }};
}
const texto = no => no.textContent.replace(/\s+/g, ' ').trim();
const espera = async f => { await new Promise(r => setTimeout(r, 25)); await f.mesa.esperar(10); };

test('estado pronto: nada é criado; o botão Ajuda aparece; a pílula "Exemplo" só no caso com exemplo: true', async () => {
  const f = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=inicio&caso=exemplo_6e97'}); await espera(f);
  assert.equal(f.chamadas('primeiro-uso-estado').length, 1); assert.equal(f.chamadas('exemplo-criar').length, 0);
  assert.equal(f.mesa.$('mesa-ajuda').hidden, false);
  assert.equal(f.mesa.$('contexto-exemplo').hidden, false); assert.equal(texto(f.mesa.$('contexto-exemplo')), 'Exemplo');
  const real = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa'}); await espera(real);
  assert.equal(real.mesa.$('contexto-exemplo').hidden, true); assert.equal(real.mesa.$('area-descricao').querySelector('.exemplo-pilula'), null);
  assert.deepEqual([f.mesa.erros, real.mesa.erros], [[], []]);
});

test('primeiro acesso (ausente): cria o exemplo, mostra "Preparando…" enquanto espera e seleciona o exemplo; a criação leva requisicao_id', async () => {
  let solta; const segura = new Promise(r => { solta = r; });
  const f = abrir({estado: {tour: null, exemplo: {estado: 'ausente'}}, casos: [REAL],
    criar: async (op, dados, corrente, trocar) => { await segura; corrente.estado = pronto({tour: null}); trocar([REAL, EXEMPLO]); return structuredClone(corrente.estado); }});
  await f.mesa.esperar(8); await new Promise(r => setTimeout(r, 15));
  assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, false); assert.match(texto(f.mesa.$('primeiro-uso-aviso')), /Preparando a apuração de exemplo…/);
  solta(); await espera(f); await espera(f);
  assert.equal(f.chamadas('exemplo-criar').length, 1); assert.match(f.chamadas('exemplo-criar')[0].dados.requisicao_id, /^[0-9a-f]{32}$/);
  assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, true);
  assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id, 'já dentro do exemplo');
});

test('removido não se recria sozinho; erro mostra "Tente de novo em Ajuda" e não cria; falha na criação também', async () => {
  const removido = abrir({estado: {tour: 'visto', exemplo: {estado: 'removido'}}, casos: [REAL]}); await espera(removido);
  assert.equal(removido.chamadas('exemplo-criar').length, 0); assert.equal(removido.mesa.$('primeiro-uso-aviso').hidden, true);
  const erro = abrir({estado: {tour: null, exemplo: {estado: 'erro', motivo: 'x'}}, casos: [REAL]}); await espera(erro);
  assert.equal(erro.chamadas('exemplo-criar').length, 0); assert.match(texto(erro.mesa.$('primeiro-uso-aviso')), /A apuração de exemplo não ficou pronta\. Tente de novo em Ajuda\./);
  const falha = abrir({estado: {tour: null, exemplo: {estado: 'ausente'}}, casos: [REAL], criar: () => { throw Object.assign(new Error('x'), {result: {erro: 'x'}}); }}); await espera(falha); await espera(falha);
  assert.match(texto(falha.mesa.$('primeiro-uso-aviso')), /não ficou pronta/); assert.deepEqual(falha.mesa.erros, []);
});

test('o menu Ajuda: os três itens do exemplo pronto e "O que a Mesa responde"; sem exemplo, "Recriar" e a ajuda; Esc fecha e devolve o foco', async () => {
  const f = abrir({estado: pronto()}); await espera(f);
  f.mesa.$('mesa-ajuda').click(); await espera(f);
  const itens = m => [...m.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].map(texto);
  assert.deepEqual(itens(f), ['Ver o tour de novo', 'Recriar a apuração de exemplo', 'Remover a apuração de exemplo', 'O que a Mesa responde']); assert.equal(f.mesa.$('mesa-ajuda').getAttribute('aria-expanded'), 'true');
  f.mesa.$('mesa-ajuda-menu').dispatchEvent(new Evento('keydown', {key: 'Escape', bubbles: true, cancelable: true})); await espera(f);
  assert.equal(f.mesa.$('mesa-ajuda-menu'), null); assert.equal(f.mesa.$('mesa-ajuda').getAttribute('aria-expanded'), 'false');
  const sem = abrir({estado: {tour: 'visto', exemplo: {estado: 'removido'}}, casos: [REAL]}); await espera(sem); sem.mesa.$('mesa-ajuda').click(); await espera(sem);
  assert.deepEqual(itens(sem), ['Recriar a apuração de exemplo', 'O que a Mesa responde']);
});

test('"O que a Mesa responde" no menu Ajuda: o diálogo com o que responde e o que não responde; "Fechar" fecha e devolve o foco à Ajuda; sem chamada nenhuma; em inglês também', async () => {
  const f = abrir({estado: pronto()}); await espera(f);
  const clica = async m => { m.mesa.$('mesa-ajuda').click(); await espera(m); [...m.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].at(-1).click(); await espera(m); };
  const antes = f.mesa.chamadas.length; await clica(f);
  const caixa = f.mesa.doc.querySelector('dialog[open]'); assert.ok(caixa, 'o diálogo abre');
  assert.deepEqual([...caixa.querySelectorAll('.trava-coluna-titulo')].map(texto), ['Responde', 'Não responde']);
  assert.match(texto(caixa), /O que a Mesa responde.*Perguntas sobre os documentos do caso.*Conhecimento geral sem relação com os documentos.*A redação da matéria/);
  const fechar = caixa.querySelector('.trava-fechar'); assert.equal(f.mesa.doc.activeElement, fechar, 'o foco no único botão');
  fechar.click(); await espera(f); assert.equal(f.mesa.doc.querySelector('dialog[open]'), null);
  assert.equal(f.mesa.doc.activeElement, f.mesa.$('mesa-ajuda'));
  assert.equal(f.mesa.chamadas.length, antes, 'nada vai ao servidor');
  const en = abrir({estado: pronto(), idioma: 'en'}); await espera(en); await clica(en);
  const dialogo = en.mesa.doc.querySelector('dialog[open]'); assert.match(texto(dialogo), /What the Mesa answers.*Answers.*Does not answer/); assert.doesNotMatch(texto(dialogo), /[ãçõ]/);
  assert.deepEqual(f.mesa.erros, []); assert.deepEqual(en.mesa.erros, []);
});

test('"Ver o tour de novo" manda reiniciar e abre o exemplo; "Remover" confirma no diálogo, manda exemplo-remover e tira a pílula', async () => {
  const f = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa'}); await espera(f);
  const abreMenu = async () => { f.mesa.$('mesa-ajuda').click(); await espera(f); };
  const clica = async rotulo => { [...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].find(b => texto(b) === rotulo).click(); await espera(f); };
  await abreMenu(); await clica('Ver o tour de novo');
  assert.equal(f.chamadas('primeiro-uso-tour')[0].dados.estado, 'reiniciar'); assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id);
  await abreMenu(); await clica('Remover a apuração de exemplo');
  const caixa = f.mesa.doc.querySelector('dialog[open]'); assert.ok(caixa, 'o diálogo abre'); assert.match(texto(caixa), /Remover a apuração de exemplo\?/); assert.match(texto(caixa), /Você pode criá-la de novo em Ajuda\./);
  assert.equal(f.chamadas('exemplo-remover').length, 0, 'nada antes de confirmar');
  [...caixa.querySelectorAll('button')].find(b => texto(b) === 'Remover').click(); await espera(f); await espera(f);
  const r = f.chamadas('exemplo-remover'); assert.equal(r.length, 1); assert.equal(r[0].dados.caso, EXEMPLO.id); assert.match(r[0].dados.requisicao_id, /^[0-9a-f]{32}$/);
  assert.equal(f.mesa.$('contexto-exemplo').hidden, true, 'sem o exemplo, sem a pílula');
});

const SEGURA = 'a'.repeat(32), OUTRO = 'b'.repeat(32);
const naPartida = seguram => ({tour: null, exemplo: {estado: 'remocao_pendente', ...(seguram ? {apagamento_seguram: seguram} : {})}});
const avisoDe = f => texto(f.mesa.$('primeiro-uso-aviso'));
const itensDaAjuda = async f => { f.mesa.$('mesa-ajuda').click(); await espera(f); return [...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].map(texto); };
const botoesDoAviso = f => [...f.mesa.$('primeiro-uso-aviso').querySelectorAll('button')].map(texto);

test('remoção que espera a partida: nada é criado nem aberto, o tour não começa, a Ajuda não oferece Remover nem Recriar e o aviso diz o que fazer', async () => {
  for (const seguram of [null, [{item: SEGURA, fase: 'removendo'}, {item: OUTRO, fase: 'renomeando'}]]) {
    const f = abrir({estado: naPartida(seguram), casos: [REAL]}); await espera(f); await espera(f);
    assert.deepEqual(f.mesa.chamadas.filter(c => /^exemplo-|primeiro-uso-tour/.test(c.operacao)), []);
    assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, false);
    assert.equal(avisoDe(f).replace(/^\W+/, ''), 'A remoção da apuração de exemplo não terminou. Na próxima partida da Mesa o exemplo volta ou a remoção se conclui. Reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.');
    assert.deepEqual(botoesDoAviso(f), [], 'o que a partida resolve não pede Gerenciar');
    assert.ok(!f.mesa.doc.querySelector('.tour-balao'));
    assert.deepEqual(doExemplo(await itensDaAjuda(f)), ['Ver o aviso sobre o exemplo']); assert.deepEqual(f.mesa.erros, []);
  }
});

test('remoção que espera uma pessoa (conflito ou sem fase): o aviso mostra os ids e leva a Gerenciar; em inglês também', async () => {
  for (const fase of ['conflito', null]) {
    const f = abrir({estado: naPartida([{item: SEGURA, fase}, {item: OUTRO, fase: 'removendo'}]), casos: [REAL]}); await espera(f);
    assert.match(avisoDe(f), /só reiniciar a Mesa não resolve: avise quem opera o Vlado e informe o id abaixo\./);
    assert.ok(avisoDe(f).includes(SEGURA) && !avisoDe(f).includes(OUTRO), 'só o que espera uma pessoa');
    assert.deepEqual(botoesDoAviso(f), ['Ver em Gerenciar']);
    [...f.mesa.$('primeiro-uso-aviso').querySelectorAll('button')][0].click(); await espera(f);
    assert.equal(f.mesa.$('area-gerenciar').hidden, false); assert.deepEqual(f.mesa.erros, []);
  }
  const en = abrir({estado: naPartida([{item: SEGURA, fase: 'conflito'}]), casos: [REAL], idioma: 'en'}); await espera(en);
  assert.match(avisoDe(en), /did not finish, and restarting Vlado alone will not settle it.*Pending id: a{32}.*See it in Manage/);
  assert.deepEqual(doExemplo(await itensDaAjuda(en)), ['See the notice about the example']);
});

test('remover ou recriar que deixa o exemplo na lixeira: o estado é relido, o diálogo fecha, o exemplo sai do topo, nada é montado e o aviso aparece na Visão geral', async () => {
  for (const acao of ['Remover a apuração de exemplo', 'Recriar a apuração de exemplo']) {
    const f = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=documentos&caso=exemplo_6e97',
      criar: (op, dados, corrente, trocar) => { corrente.estado = naPartida(); trocar([REAL]); throw Object.assign(new Error('recusa'), {result: {erro: 'recusa'}}); }});
    await espera(f);
    f.falharRemocao();
    f.mesa.$('mesa-ajuda').click(); await espera(f);
    [...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].find(b => texto(b) === acao).click(); await espera(f);
    const caixa = f.mesa.doc.querySelector('dialog[open]');
    [...caixa.querySelectorAll('button')].find(b => texto(b) === acao.split(' ')[0]).click(); await espera(f); await espera(f); await espera(f);
    assert.ok(!f.mesa.doc.querySelector('dialog[open]'), `${acao}: o diálogo fecha`);   // ok, não equal: a diferença de um nó estoura a memória
    assert.equal(f.mesa.janela.contextoCaso(), '', acao); assert.equal(f.mesa.$('area-inicio').hidden, false, acao);
    assert.match(avisoDe(f), /A remoção da apuração de exemplo não terminou\./, acao);
    assert.doesNotMatch(avisoDe(f), /não ficou pronta/, acao);
    assert.equal(f.chamadas('exemplo-criar').length, 0, acao); assert.deepEqual(f.mesa.erros, [], acao);
    assert.deepEqual(doExemplo(await itensDaAjuda(f)), ['Ver o aviso sobre o exemplo'], acao);
  }
});

test('remover recusado sem deixar nada na lixeira segue como era; e a remoção respondida como removido não monta outro exemplo', async () => {
  const recusa = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=inicio&caso=exemplo_6e97'}); await espera(recusa);
  recusa.falharRemocao({fica: true});
  const confirmar = async f => { f.mesa.$('mesa-ajuda').click(); await espera(f); [...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].find(b => texto(b) === 'Remover a apuração de exemplo').click(); await espera(f);
    [...f.mesa.doc.querySelector('dialog[open]').querySelectorAll('button')].find(b => texto(b) === 'Remover').click(); await espera(f); await espera(f); };
  await confirmar(recusa);
  assert.match(texto(recusa.mesa.doc.querySelector('dialog[open]')), /recusa sintética/); assert.equal(recusa.mesa.janela.contextoCaso(), EXEMPLO.id); assert.equal(recusa.mesa.$('primeiro-uso-aviso').hidden, true);
  const feito = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=inicio&caso=exemplo_6e97'}); await espera(feito); await confirmar(feito);
  await feito.mesa.janela.PrimeiroUso.carregar(); await espera(feito);
  assert.equal(feito.chamadas('exemplo-criar').length + feito.chamadas('exemplo-recriar').length, 0); assert.equal(feito.mesa.$('primeiro-uso-aviso').hidden, true);
});

test('a área de envio do exemplo: "O exemplo não recebe documentos. Para os seus, crie uma apuração." com "Nova apuração"; em inglês também', async () => {
  const f = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=documentos&caso=exemplo_6e97'}); await espera(f);
  assert.equal(f.mesa.$('documentos-exemplo').hidden, false); assert.match(texto(f.mesa.$('documentos-exemplo')), /O exemplo não recebe documentos\. Para os seus, crie uma apuração\./);
  assert.ok([...f.mesa.$('documentos-exemplo').querySelectorAll('button')].some(b => texto(b) === 'Nova apuração')); assert.equal(f.mesa.doc.body.dataset.casoExemplo, 'true');
  const en = abrir({estado: pronto(), idioma: 'en', url: 'http://127.0.0.1:8765/?area=documentos&caso=exemplo_6e97'}); await espera(en);
  assert.match(texto(en.mesa.$('documentos-exemplo')), /The example does not accept documents\. To use your own, create an investigation\./); assert.equal(texto(en.mesa.$('contexto-exemplo')), 'Example');
  const real = abrir({estado: pronto(), url: 'http://127.0.0.1:8765/?area=documentos&caso=alfa'}); await espera(real); assert.equal(real.mesa.$('documentos-exemplo').hidden, true);
});


test('exemplo em segundo plano: exemplo-criar responde "montando", a tela segue em "Preparando…", consulta o estado até "pronto" e só então entra no exemplo e inicia o tour', async () => {
  const f = abrir({estado: {tour: null, exemplo: {estado: 'ausente'}}, casos: [REAL],
    criar: (op, dados, corrente) => { corrente.estado = {tour: null, exemplo: {estado: 'montando'}}; return structuredClone(corrente.estado); }});
  f.mesa.janela.PrimeiroUso.configurar({intervalo: 20, limite: 5000});
  await f.mesa.esperar(8); await new Promise(r => setTimeout(r, 60));
  assert.equal(f.chamadas('exemplo-criar').length, 1); assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, false); assert.match(texto(f.mesa.$('primeiro-uso-aviso')), /Preparando a apuração de exemplo…/);
  assert.ok(f.chamadas('primeiro-uso-estado').length >= 2, 'consultou de novo');
  assert.notEqual(f.mesa.janela.contextoCaso(), EXEMPLO.id, 'ainda montando: não entrou no exemplo');
  f.corrente.estado = pronto({tour: null}); f.trocar([REAL, EXEMPLO]); await espera(f); await espera(f);
  assert.equal(f.chamadas('exemplo-criar').length, 1, 'não cria outro'); assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, true);
  assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id); assert.deepEqual(f.mesa.erros, []);
});

test('exemplo em segundo plano: a consulta termina em "erro" (mostra "não ficou pronta") e, depois do limite, também; o menu Ajuda não oferece nada enquanto monta', async () => {
  const erro = abrir({estado: {tour: null, exemplo: {estado: 'ausente'}}, casos: [REAL],
    criar: (op, dados, corrente) => { corrente.estado = {tour: null, exemplo: {estado: 'montando'}}; return structuredClone(corrente.estado); }});
  erro.mesa.janela.PrimeiroUso.configurar({intervalo: 20, limite: 5000});
  await erro.mesa.esperar(8); await new Promise(r => setTimeout(r, 50)); erro.corrente.estado = {tour: null, exemplo: {estado: 'erro', motivo: 'x'}}; await espera(erro); await espera(erro);
  assert.match(texto(erro.mesa.$('primeiro-uso-aviso')), /A apuração de exemplo não ficou pronta\. Tente de novo em Ajuda\./); assert.equal(erro.chamadas('exemplo-criar').length, 1);
  const demora = abrir({estado: {tour: null, exemplo: {estado: 'montando'}}, casos: [REAL]});
  demora.mesa.janela.PrimeiroUso.configurar({intervalo: 15, limite: 120});
  await demora.mesa.esperar(8); await new Promise(r => setTimeout(r, 40));
  assert.equal(demora.chamadas('exemplo-criar').length, 0, 'já montando: só espera, não cria outro');
  demora.mesa.$('mesa-ajuda').click(); await demora.mesa.esperar(8);
  assert.deepEqual([...demora.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].map(texto), ['O que a Mesa responde'], 'sem itens do exemplo enquanto monta (o servidor recusa remover)'); demora.mesa.$('mesa-ajuda').click();
  await new Promise(r => setTimeout(r, 250)); await demora.mesa.esperar(8);
  assert.match(texto(demora.mesa.$('primeiro-uso-aviso')), /não ficou pronta/); assert.deepEqual(demora.mesa.erros, []);
});

// Quem escolhe durante o preparo fica onde está (decisão do Maestro, 03/12)
async function emPreparo({url, tour = null} = {}) {
  let solta; const segura = new Promise(r => { solta = r; });
  const f = abrir({estado: {tour, exemplo: {estado: 'ausente'}}, casos: [REAL], ...(url ? {url} : {}),
    criar: async (op, dados, corrente, trocar) => { await segura; corrente.estado = {...pronto(), tour: corrente.estado.tour}; trocar([REAL, EXEMPLO]); return structuredClone(corrente.estado); }});
  const iniciados = []; f.mesa.janela.Tour = {iniciarSeNovo: estado => iniciados.push(estado?.tour)};
  await f.mesa.esperar(8); await new Promise(r => setTimeout(r, 25)); await f.mesa.esperar(8);
  assert.match(texto(f.mesa.$('primeiro-uso-aviso')), /Preparando a apuração de exemplo…/);
  return {f, iniciados, terminar: async () => { solta(); await espera(f); await espera(f); }};
}
const escolher = async (f, caso) => { const alvo = f.mesa.$('contexto-caso'); alvo.value = caso; alvo.dispatchEvent(new Evento('change', {bubbles: true})); await espera(f); };

test('escolher outra apuração durante o preparo: a Mesa fica nela, não abre o tour e o grava como pulado na hora (fica em Ajuda)', async () => {
  const {f, iniciados, terminar} = await emPreparo();
  await escolher(f, REAL.id);
  assert.deepEqual(f.chamadas('primeiro-uso-tour').map(c => c.dados.estado), ['pulado'], 'gravado antes de o preparo terminar');
  await terminar();
  assert.equal(f.mesa.janela.contextoCaso(), REAL.id); assert.deepEqual(iniciados, []);
  assert.equal(f.mesa.janela.PrimeiroUso.estado().tour, 'pulado'); assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, true);
  f.mesa.$('mesa-ajuda').click(); await espera(f);
  assert.ok([...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')].some(b => texto(b) === 'Ver o tour de novo'));
  assert.deepEqual(f.mesa.erros, []);
});

test('começar uma apuração nova durante o preparo também é escolha: a Mesa não troca para o exemplo nem abre o tour', async () => {
  const {f, iniciados, terminar} = await emPreparo();
  f.mesa.$('ver-nova').click(); await espera(f);
  await terminar();
  assert.notEqual(f.mesa.janela.contextoCaso(), EXEMPLO.id); assert.deepEqual(iniciados, []);
  assert.deepEqual(f.chamadas('primeiro-uso-tour').map(c => c.dados.estado), ['pulado']); assert.deepEqual(f.mesa.erros, []);
});

test('sem escolha, a apuração que a página repõe ao abrir não conta: a Mesa entra no exemplo e o tour começa', async () => {
  const {f, iniciados, terminar} = await emPreparo({url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa'});
  await terminar();
  assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id); assert.deepEqual(iniciados, [null]);
  assert.equal(f.chamadas('primeiro-uso-tour').length, 0); assert.deepEqual(f.mesa.erros, []);
});

test('recarregada a página no meio do preparo depois da escolha (tour já pulado, apuração no endereço): ela continua na apuração escolhida', async () => {
  const {f, terminar} = await emPreparo({url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa', tour: 'pulado'});
  await terminar();
  assert.equal(f.mesa.janela.contextoCaso(), REAL.id); assert.deepEqual(f.mesa.erros, []);
});

// `dispensado`: quem já usava a Mesa quando o primeiro uso chegou (CONTRATO_PRIMEIRO_USO, seção 1)
const doExemplo = rotulos => rotulos.filter(r => !['O que a Mesa responde', 'What the Mesa answers'].includes(r));   // o item das travas (13) entra no menu quando a página tem travas.js
const DISPENSADO = {tour: 'pulado', exemplo: {estado: 'dispensado'}};
async function dispensado(idioma = 'pt') {
  const f = abrir({estado: DISPENSADO, idioma, casos: [REAL], url: 'http://127.0.0.1:8765/?area=inicio&caso=alfa',
    criar: (op, dados, corrente, trocar) => { corrente.estado = {...pronto(), tour: corrente.estado.tour}; trocar([REAL, EXEMPLO]); return structuredClone(corrente.estado); }});
  const iniciados = []; f.mesa.janela.Tour = {iniciarSeNovo: estado => iniciados.push(`sozinho:${estado?.tour}`), iniciar: () => iniciados.push('pedido')};
  await espera(f);
  const itens = () => [...f.mesa.doc.querySelectorAll('#mesa-ajuda-menu [role=menuitem]')];
  const escolher = async rotulo => { f.mesa.$('mesa-ajuda').click(); await espera(f); itens().find(b => texto(b) === rotulo).click(); await espera(f); await espera(f); };
  return {f, iniciados, itens, escolher};
}

test('dispensado: nada é criado, trocado nem aberto; a Ajuda oferece "Criar a apuração de exemplo" e "Ver o tour"', async () => {
  const {f, iniciados, itens} = await dispensado();
  assert.equal(f.chamadas('exemplo-criar').length, 0); assert.equal(f.chamadas('primeiro-uso-tour').length, 0);
  assert.equal(f.mesa.janela.contextoCaso(), REAL.id); assert.equal(f.mesa.$('primeiro-uso-aviso').hidden, true);
  assert.deepEqual(iniciados.filter(i => i === 'pedido'), []);
  f.mesa.$('mesa-ajuda').click(); await espera(f);
  assert.deepEqual(doExemplo(itens().map(texto)), ['Criar a apuração de exemplo', 'Ver o tour']);
  const en = await dispensado('en'); en.f.mesa.$('mesa-ajuda').click(); await espera(en.f);
  assert.deepEqual(doExemplo(en.itens().map(texto)), ['Create the example investigation', 'Take the tour']);
  assert.deepEqual([f.mesa.erros, en.f.mesa.erros], [[], []]);
});

test('dispensado, "Criar a apuração de exemplo": manda exemplo-criar, entra no exemplo e não abre o tour', async () => {
  const {f, iniciados, escolher} = await dispensado();
  await escolher('Criar a apuração de exemplo');
  assert.equal(f.chamadas('exemplo-criar').length, 1); assert.equal(f.chamadas('exemplo-recriar').length, 0); assert.equal(f.chamadas('primeiro-uso-tour').length, 0);
  assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id); assert.deepEqual(iniciados.filter(i => i === 'pedido'), []); assert.deepEqual(f.mesa.erros, []);
});

test('dispensado, "Ver o tour": reinicia o tour, cria o exemplo (o tour é dentro dele), entra nele e abre o tour', async () => {
  const {f, iniciados, escolher} = await dispensado();
  await escolher('Ver o tour');
  assert.deepEqual(f.mesa.chamadas.filter(c => ['primeiro-uso-tour', 'exemplo-criar'].includes(c.operacao)).map(c => c.dados.estado || c.operacao), ['reiniciar', 'exemplo-criar']);
  assert.equal(f.mesa.janela.contextoCaso(), EXEMPLO.id); assert.deepEqual(iniciados.filter(i => i === 'pedido'), ['pedido']); assert.deepEqual(f.mesa.erros, []);
});
