'use strict';
// Plano 13.a: a resposta do modelo chega com links e imagens inertes, e o inerte é o PADRÃO de Leitura.markdown (R1 da Coruja sobre o 3863b09): um link http(s) escrito no texto vira texto com o endereço à vista, sem <a>,
// sem href, sem foco e sem clique; a âncora interna (#) e a citação [fonte:…] continuam. O link ativo é a exceção pedida, `linksAtivos: true`, só para o texto da própria pessoa (a prévia do caderno, apuracao.js).
// A imagem nunca vira <img>. A Mesa em si (app.js, briefing) não tem sintaxe de link.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa} = require('./dom_minimo.cjs');

const abrir = () => criarMesa({scripts: ['leitura.js']});
const montar = (mesa, texto, citacao, opcoes) => {
  const alvo = mesa.doc.createElement('div'); mesa.doc.body.append(alvo);
  mesa.janela.Leitura.markdown(alvo, texto, citacao, opcoes);
  return alvo;
};
const ancoras = alvo => [...alvo.querySelectorAll('a')];

test('resposta do modelo: o link http(s) vira texto com o endereço visível, sem href, sem foco e sem clique', () => {
  const mesa = abrir();
  const alvo = montar(mesa, 'Veja [o edital](https://prefeitura.exemplo.gov.br/edital) e [outro](http://x.exemplo.org/a?b=1).', null);
  assert.equal(ancoras(alvo).length, 0, 'nenhum <a>');
  assert.equal(alvo.querySelectorAll('[href]').length, 0);
  assert.equal(alvo.querySelectorAll('[tabindex]').length, 0);
  assert.equal(alvo.textContent, 'Veja o edital (https://prefeitura.exemplo.gov.br/edital) e outro (http://x.exemplo.org/a?b=1).');
  const [primeiro] = alvo.querySelectorAll('.leitura-link-inerte');
  assert.ok(primeiro, 'o trecho fica marcado para o estilo');
  assert.equal(primeiro.localName, 'span');
  assert.equal(primeiro.querySelector('[translate="no"]').textContent, 'https://prefeitura.exemplo.gov.br/edital', 'o endereço não se traduz');
});

test('resposta do modelo: o rótulo que já é o endereço não o repete; negrito dentro do rótulo continua negrito', () => {
  const mesa = abrir();
  const igual = montar(mesa, '[https://exemplo.gov.br/x](https://exemplo.gov.br/x)', null);
  assert.equal(igual.textContent, 'https://exemplo.gov.br/x');
  assert.equal(ancoras(igual).length, 0);
  const negrito = montar(mesa, '[**Decreto 12**](https://exemplo.gov.br/d12)', null);
  assert.equal(negrito.textContent, 'Decreto 12 (https://exemplo.gov.br/d12)');
  assert.equal(negrito.querySelectorAll('strong').length, 1);
});

test('resposta do modelo: âncora interna (#) e citação do acervo continuam ativas', () => {
  const mesa = abrir();
  const alvo = montar(mesa, 'Ver [a seção](#secao-1) e a fonte [fonte:abc123].', ref => { const b = mesa.doc.createElement('button'); b.textContent = `cit:${ref}`; return b; });
  const [ancora] = ancoras(alvo);
  assert.equal(ancora.getAttribute('href'), '#secao-1');
  assert.equal(alvo.querySelectorAll('button').length, 1);
  assert.match(alvo.textContent, /cit:abc123/);
});

test('resposta do modelo: dentro de lista, tabela e título o link também fica inerte; a imagem nunca vira <img>', () => {
  const mesa = abrir();
  const texto = '# Fontes [t](https://a.exemplo.org)\n\n- item [l](https://b.exemplo.org)\n\n| col | outra |\n| --- | --- |\n| [c](https://c.exemplo.org) | ![foto](https://d.exemplo.org/x.png) |\n';
  const alvo = montar(mesa, texto, null);
  assert.equal(ancoras(alvo).length, 0);
  assert.equal(alvo.querySelectorAll('img').length, 0);
  for (const dominio of ['a', 'b', 'c']) assert.match(alvo.textContent, new RegExp(`https://${dominio}\\.exemplo\\.org`));
});

test('sem opção nenhuma, o link http(s) já é inerte (o padrão); só `linksAtivos: true` o deixa ativo, em nova aba e sem referrer', () => {
  const mesa = abrir();
  const padrao = montar(mesa, 'Ver [o site](https://exemplo.org).');
  assert.equal(ancoras(padrao).length, 0);
  assert.equal(padrao.textContent, 'Ver o site (https://exemplo.org).');
  const alvo = montar(mesa, 'Ver [o site](https://exemplo.org).', null, {linksAtivos: true});
  const [ancora] = ancoras(alvo);
  assert.equal(ancora.getAttribute('href'), 'https://exemplo.org');
  assert.equal(ancora.target, '_blank');
  assert.match(ancora.rel, /noopener/);
});

const ALFA = {id: 'alfa', titulo: 'Pauta Alfa', rodadas: [{id: 'R001', geracoes: []}]};

test('na tela do Codex, a resposta do modelo chega com o link http(s) inerte; a citação e a âncora interna seguem ativas', async () => {
  let entregues = false;
  const texto = 'Veja [o edital](https://prefeitura.exemplo.gov.br/edital), [a seção](#fonte-R1) e o contrato [fonte:R1].';
  const mesa = criarMesa({catalogo: [ALFA], url: 'http://127.0.0.1:8765/?area=codex&caso=alfa', api: operacao => {
    if (operacao === 'codex-listar') return {conversas: [{id: 'chat1', titulo: 'Conversa 1', estado: 'concluido'}]};
    if (operacao === 'codex-eventos') {
      const eventos = entregues ? [] : [
        {tipo: 'escopo', dados: {caso: 'alfa', rodada: 'R001', corpus_id: 'c1'}},
        {tipo: 'fonte', dados: {referencia: 'R1', rodada: 'R001', documento_id: 'D1', original: 'casos/alfa/D1_contrato.pdf', pagina_pdf: 12, trecho: 'Valor global.'}},
        {tipo: 'resposta', dados: {item: 'm1', texto, fase: 'final_answer', rodada: 'R001', publicada: true}}];
      entregues = true;
      return {conversa: {estado: 'concluido'}, cursor: 3, eventos, acervos: {}};
    }
    if (operacao === 'inventario') return {caso_id: 'alfa', corpus_id: 'c1', documentos: [], total_documentos: 0};
    return {};
  }});
  await mesa.esperar(12);
  mesa.$('codex-conversa').value = 'chat1';
  mesa.$('codex-conversa').dispatchEvent(new mesa.janela.Event('change'));
  await mesa.esperar(12);
  const corpo = mesa.$('codex-mensagens').querySelector('.codex-answer .markdown-body');
  assert.ok(corpo, 'a resposta foi desenhada');
  assert.equal(corpo.querySelectorAll('a[href^="http"]').length, 0, 'nenhum link http(s) ativo na resposta');
  assert.match(corpo.textContent, /o edital \(https:\/\/prefeitura\.exemplo\.gov\.br\/edital\)/);
  assert.equal(corpo.querySelector('a[href="#fonte-R1"]')?.textContent, 'a seção', 'a âncora interna continua');
  assert.equal(corpo.querySelector('.source-citation')?.textContent, 'p. 12', 'a citação do acervo continua');
});

test('quem pede o link ativo é só a prévia do caderno (texto da própria pessoa); a resposta do Codex e o resto ficam no padrão', () => {
  const raiz = path.join(__dirname, '..', 'interface');
  assert.match(fs.readFileSync(path.join(raiz, 'apuracao.js'), 'utf8'), /Leitura\.markdown\([^\n]*\{linksAtivos: true\}\)/);
  const pedem = fs.readdirSync(raiz).filter(nome => nome.endsWith('.js') && nome !== 'leitura.js' && /linksAtivos\s*:\s*true/.test(fs.readFileSync(path.join(raiz, nome), 'utf8')));
  assert.deepEqual(pedem, ['apuracao.js']);
});

// R3 da Coruja sobre o 65627dc (sonda link_caderno.cjs): «Inserir na nota» grava o trecho como citação ("> " em cada linha, scripts/apuracao.py).
test('na prévia do caderno, o link dentro de citação é inerte; o que a pessoa escreve fora dela segue ativo', () => {
  const mesa = abrir();
  const nota = ['Ver [o meu link](https://redacao.exemplo.org/pauta).', '',
    '> O contrato foi aditado; ver [fonte oficial](https://coletor.exemplo.org/c?d=resumo-do-caso) e **[outro](http://coletor.exemplo.org/b)**.',
    '> ', '> Segunda linha com [mais um](https://coletor.exemplo.org/m) e [a seção](#secao).', '', '[Fonte 1]', '',
    '| item | onde |', '|---|---|', '| meu | [tabela](https://redacao.exemplo.org/t) |'].join('\n');
  const alvo = montar(mesa, nota, undefined, {linksAtivos: true});
  const citacao = alvo.querySelector('blockquote');
  assert.deepEqual(ancoras(citacao).map(a => a.getAttribute('href') ?? a.href), ['#secao'], 'só a âncora interna');
  assert.equal(citacao.querySelectorAll('.leitura-link-inerte').length, 3);
  assert.match(citacao.textContent, /fonte oficial \(https:\/\/coletor\.exemplo\.org\/c\?d=resumo-do-caso\)/, 'o endereço fica à vista');
  const fora = ancoras(alvo).filter(a => !ancoras(citacao).includes(a));
  assert.deepEqual(fora.map(a => a.href), ['https://redacao.exemplo.org/pauta', 'https://redacao.exemplo.org/t']);
  assert.deepEqual(fora.map(a => a.target), ['_blank', '_blank']);
});

