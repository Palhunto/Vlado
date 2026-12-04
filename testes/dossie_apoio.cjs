'use strict';
// Apoio dos testes das telas do dossiê (interface/dossie*.js): as respostas REAIS das rotas (testes/fixtures/dossie/, geradas por testes/gerar_fixtures_dossie.py)
// e uma Mesa de teste com os módulos do dossiê carregados depois da pilha de produção. Os módulos se ligam à Mesa pelos ganchos do Frontend; aqui a pilha os carrega sozinha.
const fs = require('node:fs');
const path = require('node:path');
const {criarMesa, Evento, PILHA} = require('./dom_minimo.cjs');

let janelas = 0;
const ler = nome => JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'dossie', `${nome}.json`), 'utf8'));
const MODULOS = ['dossie.js', 'dossie_gerar.js', 'dossie_entrega.js', 'dossie_publicacao.js', 'dossie_origem.js', 'dossie_ocr.js', 'dossie_outro_lado.js']
  .filter(nome => fs.existsSync(path.join(__dirname, '..', 'interface', nome)));

// O texto como a pessoa lê: um espaço entre um bloco e o seguinte.
const juntar = n => n.nodeType === 3 ? n.data : n.nodeType === 1 ? n.childNodes.map(juntar).join(' ') : '';
const texto = no => juntar(no).replace(/\s+/g, ' ').trim();
const por = (raiz, rotulo, seletor = 'button') => [...raiz.querySelectorAll(seletor)].find(b => texto(b) === rotulo);

// `respostas`: {operacao: resposta | função(dados) | erro}; o que não está lá devolve {}. `Erro(msg, codigo)` faz a recusa com o código estável.
const Erro = (mensagem, codigo, extra = {}) => Object.assign(new Error(mensagem), {result: {erro: mensagem, codigo, ...extra}});
function montar({respostas = {}, idioma = 'pt', modo = 'conta', pode = null, caso = 'alfa'} = {}) {
  const chamadas = [];
  const m = criarMesa({modo, idioma, catalogo: [{id: caso, titulo: 'Alfa', rodadas: []}], scripts: [...PILHA, ...MODULOS], api: (operacao, dados) => {
    chamadas.push({operacao, dados});
    if (operacao === 'codex-listar') return {conversas: []};
    if (operacao === 'inventario') return {caso_id: caso, corpus_id: 'c1', documentos: [], total_documentos: 0};
    if (operacao === 'codex-status') return {autenticado: true, provedor: 'anthropic', modelo: 'modelo-teste'};
    const r = respostas[operacao];
    if (r instanceof Error) throw r;
    const resposta = typeof r === 'function' ? r(dados, chamadas.filter(c => c.operacao === operacao).length) : (r ?? {});
    return resposta && typeof resposta.then !== 'function' ? JSON.parse(JSON.stringify(resposta)) : resposta;   // uma cópia: a tela mexe nas listas que recebe e a fixture não pode mudar entre testes
  }});
  // O dicionário em inglês dos módulos do dossiê entra no principal (no produto, quem junta é o i18n.js; sem sobrescrever chave que já exista).
  if (fs.existsSync(path.join(__dirname, '..', 'interface', 'dossie_en.js'))) {
    m.executar('dossie_en.js');
    m.avaliar(`(() => { const d = window.VLADO_I18N_EN_DOSSIE, p = window.VLADO_I18N_EN; if (!d || !p) return;
      for (const [k, v] of Object.entries(d.textos || {})) if (!(k in p.textos)) p.textos[k] = v;
      p.erros = p.erros || {}; for (const [k, v] of Object.entries(d.erros || {})) if (!(k in p.erros)) p.erros[k] = v; })()`);
  }
  // Ids de requisição que mudam a cada pedido (a Mesa de teste antiga devolvia sempre o mesmo UUID)
  let n = 0; const aba = String(++janelas).padStart(8, '0');
  m.janela.crypto = {randomUUID: () => `${aba}-0000-4000-8000-${String(++n).padStart(12, '0')}`};
  m.avaliar(`window.contextoCaso = () => ${JSON.stringify(caso)};`);
  if (pode) m.avaliar(`window.Sessao = Object.assign(window.Sessao || {}, {pode: operacao => (${pode.toString()})(operacao), pronta: Promise.resolve()});`);
  return {...m, chamadas, de: op => chamadas.filter(c => c.operacao === op)};
}

module.exports = {ler, montar, Erro, texto, por, Evento, MODULOS};
