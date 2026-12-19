'use strict';
// Bilingual UI (pt/en). Translates UI chrome only: data (answers, excerpts, notes)
// is skipped. Strings are matched exactly (trimmed) or by registered patterns,
// and the original Portuguese is kept so switching back restores it.
(() => {
  const ATRIBUTOS = ['title', 'placeholder', 'aria-label', 'alt'];
  // Data containers. A textarea's text is its value, so only its attributes are chrome.
  const DADOS = '[translate="no"], blockquote, pre, code, .markdown-body, .vditor, [contenteditable="true"], script, style';
  const IGNORAR = DADOS + ', textarea';
  const CHAVE = 'vlado-idioma';
  // O dicionário em inglês (i18n_en.js, ~120 KB) só é baixado quando o idioma é o inglês (Onda 3, parte C, UX-14). Quem já o carregou
  // antes deste arquivo (os testes, ou uma página que o inclua) continua valendo, sem espera.
  let fonte = window.VLADO_I18N_EN || {textos: {}, padroes: []};
  if (window.VLADO_I18N_EN) juntarDossie(fonte);   // o dicionário já veio na página (os testes): o do dossiê, se também veio, junta já
  let textos = fonte.textos || {};
  let padroes = (fonte.padroes || []).map(([re, en]) => [new RegExp(re), en]);
  // As frases em inglês das telas do dossiê (dossie_en.js, window.VLADO_I18N_EN_DOSSIE) se juntam ao dicionário principal, sem sobrescrever chave que ele já tenha: textos, erros por código e padrões.
  function juntarDossie(dicionario) {
    const extra = window.VLADO_I18N_EN_DOSSIE;
    if (!extra || !dicionario || dicionario === extra) return;
    dicionario.textos = dicionario.textos || {};
    for (const [pt, en] of Object.entries(extra.textos || {})) if (!(pt in dicionario.textos)) dicionario.textos[pt] = en;
    dicionario.erros = dicionario.erros || {};
    for (const [codigo, modelo] of Object.entries(extra.erros || {})) if (!(codigo in dicionario.erros)) dicionario.erros[codigo] = modelo;
    if (Array.isArray(extra.padroes) && extra.padroes.length) dicionario.padroes = [...(dicionario.padroes || []), ...extra.padroes];
  }
  function usarDicionario(dicionario) {
    juntarDossie(dicionario);
    fonte = dicionario;
    textos = fonte.textos || {};
    padroes = (fonte.padroes || []).map(([re, en]) => [new RegExp(re), en]);
  }
  const temDicionario = () => Object.keys(textos).length > 0;
  // O hash do arquivo vem do servidor em <meta name="vlado-versoes"> (JSON nome -> hash); sem ele, a URL simples revalida por ETag.
  function urlDicionario() {
    try {
      const meta = document.querySelector('meta[name="vlado-versoes"]');
      const hash = meta && JSON.parse(meta.getAttribute('content'))['i18n_en.js'];
      if (hash) return `/i18n_en.js?v=${encodeURIComponent(hash)}`;
    } catch (_) { /* Sem versões: URL simples. */ }
    return '/i18n_en.js';
  }
  function urlDoDossie() {
    try {
      const meta = document.querySelector('meta[name="vlado-versoes"]');
      const hash = meta && JSON.parse(meta.getAttribute('content'))['dossie_en.js'];
      if (hash) return `/dossie_en.js?v=${encodeURIComponent(hash)}`;
    } catch (_) { /* Sem versões: URL simples. */ }
    return '/dossie_en.js';
  }
  // O arquivo do dossiê baixa junto do dicionário, sem <script> no index.html; se faltar (instalação sem as telas do dossiê), o dicionário principal segue sozinho.
  function carregarDossie() {
    if (window.VLADO_I18N_EN_DOSSIE) return Promise.resolve();
    return new Promise(pronto => {
      const tag = document.createElement('script');
      tag.src = urlDoDossie(); tag.onload = () => pronto(); tag.onerror = () => pronto();
      document.head.append(tag);
    });
  }
  let carregando = null;
  function carregarDicionario() {
    if (temDicionario()) return Promise.resolve();
    if (window.VLADO_I18N_EN) { usarDicionario(window.VLADO_I18N_EN); return Promise.resolve(); }
    carregando ??= new Promise(pronto => {
      const tag = document.createElement('script');
      tag.src = urlDicionario();
      tag.onload = () => { carregarDossie().then(() => { if (window.VLADO_I18N_EN) usarDicionario(window.VLADO_I18N_EN); pronto(); }); };
      tag.onerror = () => { carregando = null; pronto(); };   // sem o dicionário a tela segue em português
      document.head.append(tag);
    });
    return carregando;
  }
  const nos = new WeakMap();        // Text node -> {orig, en}
  const atributos = new WeakMap();  // Element -> {attr: {orig, en}}
  let lingua = 'pt';

  // A frase inteira: a chave exata de `textos` ou, na falta dela, o primeiro padrão que a casa.
  function traduzirChave(chave) {
    const exata = textos[chave];
    if (exata !== undefined) return exata;
    const regra = padroes.find(([re]) => re.test(chave));
    return regra ? chave.replace(regra[0], regra[1]) : undefined;
  }
  // O convidado lê a falha como «frase (ref. 1a2b3c4d)» (codex_apuracao.registrar_falha): a referência muda a cada falha e nenhuma chave casa a frase inteira.
  // Traduz-se a frase e a referência segue como veio, só quando a frase inteira não tem tradução própria (a do 500 da rota continua um padrão).
  const COM_REFERENCIA = /^([\s\S]*\S) \(ref\. ([0-9a-f]{8})\)$/;
  function traduzir(pt) {
    const chave = String(pt).trim();
    if (!chave) return null;
    let en = traduzirChave(chave);
    if (en === undefined && chave.endsWith(')')) {
      const falha = COM_REFERENCIA.exec(chave);
      const frase = falha ? traduzirChave(falha[1]) : undefined;
      if (frase !== undefined) en = `${frase} (ref. ${falha[2]})`;
    }
    if (en === undefined) return null;
    const inicio = String(pt).match(/^\s*/)[0], fim = String(pt).match(/\s*$/)[0];
    return inicio + en + fim;
  }
  function t(pt, vars) {
    let texto = lingua === 'en' ? (traduzir(pt) ?? pt) : pt;
    for (const [nome, valor] of Object.entries(vars || {})) texto = texto.split(`{${nome}}`).join(String(valor));
    return texto;
  }
  // Chrome placed inside data (a citation inside an answer) opts back in with translate="yes".
  function ignorado(el, seletor = IGNORAR) {
    if (!el || !el.closest) return true;
    const dado = el.closest(seletor);
    if (!dado) return false;
    const ilha = el.closest('[translate="yes"]');
    return !(ilha && ilha !== dado && dado.contains(ilha));
  }
  function texto(no) {
    if (ignorado(no.parentElement)) return;
    const registro = nos.get(no);
    if (lingua === 'en') {
      const orig = registro && no.data === registro.en ? registro.orig : no.data;
      const en = traduzir(orig);
      if (en === null) { nos.delete(no); return; }
      nos.set(no, {orig, en});
      if (no.data !== en) no.data = en;
    } else if (registro && no.data === registro.en) {
      no.data = registro.orig;
      nos.delete(no);
    }
  }
  function atributo(el, nome) {
    if (!el.hasAttribute(nome) || ignorado(el, DADOS)) return;
    const mapa = atributos.get(el) || {}, registro = mapa[nome], atual = el.getAttribute(nome);
    if (lingua === 'en') {
      const orig = registro && atual === registro.en ? registro.orig : atual;
      const en = traduzir(orig);
      if (en === null) { delete mapa[nome]; return; }
      mapa[nome] = {orig, en}; atributos.set(el, mapa);
      if (atual !== en) el.setAttribute(nome, en);
    } else if (registro && atual === registro.en) {
      el.setAttribute(nome, registro.orig);
      delete mapa[nome];
    }
  }
  function aplicar(raiz = document.body) {
    if (!raiz) return;
    if (raiz.nodeType === 3) { texto(raiz); return; }
    if (raiz.nodeType !== 1) return;
    for (const nome of ATRIBUTOS) atributo(raiz, nome);
    const walker = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    for (let no = walker.nextNode(); no; no = walker.nextNode()) {
      if (no.nodeType === 3) texto(no);
      else for (const nome of ATRIBUTOS) atributo(no, nome);
    }
  }
  // Message for a failed API answer: the server's Portuguese as is, or English by its stable code.
  function erro(resposta) {
    const original = resposta?.erro || 'Não foi possível completar a operação.';
    if (lingua !== 'en') return original;
    const modelo = (fonte.erros || {})[resposta?.codigo];
    if (!modelo || resposta.codigo === 'erro') return `${fonte.erroGenerico || 'The server refused the operation.'} (${original})`;
    const vars = {...(resposta.parametros || {}), ...(Array.isArray(resposta.faltam) ? {faltam: resposta.faltam.join(', ')} : {})};
    return Object.entries(vars).reduce((texto, [nome, valor]) => texto.split(`{${nome}}`).join(String(valor)), modelo);
  }
  function idioma() { return lingua; }
  function aplicarLingua(nova, gravar = true) {
    lingua = nova === 'en' ? 'en' : 'pt';
    document.documentElement.lang = lingua === 'en' ? 'en' : 'pt-BR';
    if (gravar) try { localStorage.setItem(CHAVE, lingua); } catch (_) { /* Storage may be blocked; the switch still works. */ }
    aplicar(document.body);
    const botao = document.getElementById('mesa-idioma');
    if (botao) {
      botao.textContent = lingua === 'en' ? 'Português' : 'English';
      botao.setAttribute('aria-label', lingua === 'en' ? 'Mudar para português' : 'Switch to English');
    }
    window.dispatchEvent(new CustomEvent('vlado-idioma', {detail: lingua}));
  }
  function definir(nova) {
    // Sem o dicionário a tela continua em português: lang=pt (o leitor de tela não lê português com voz inglesa) e a preferência não
    // é gravada; se ela já era inglês, fica como está para a próxima carga tentar de novo.
    if (nova === 'en' && !temDicionario()) return carregarDicionario().then(() => (temDicionario() ? aplicarLingua(nova) : aplicarLingua('pt', false)));
    return aplicarLingua(nova);
  }
  let salvo = '';
  try { salvo = localStorage.getItem(CHAVE) || ''; } catch (_) { /* Default language below. */ }
  const padrao = document.body && document.body.dataset.idiomaPadrao;
  lingua = ['pt', 'en'].includes(salvo) ? salvo : (padrao === 'en' ? 'en' : 'pt');
  window.I18N = {t, idioma, definir, aplicar, traduzir, erro};
  if (typeof MutationObserver === 'function' && document.documentElement) {
    new MutationObserver(registros => {
      if (lingua !== 'en') return;
      for (const r of registros) {
        if (r.type === 'childList') r.addedNodes.forEach(n => aplicar(n));
        else if (r.type === 'characterData') texto(r.target);
        else if (r.type === 'attributes') atributo(r.target, r.attributeName);
      }
    }).observe(document.documentElement, {subtree: true, childList: true, characterData: true,
      attributes: true, attributeFilter: ATRIBUTOS});
  }
  const iniciar = () => {
    const botao = document.getElementById('mesa-idioma');
    if (botao) botao.addEventListener('click', () => definir(lingua === 'en' ? 'pt' : 'en'));
    // Em inglês a tela espera o dicionário (style.css esconde o corpo até aqui, com uma saída de segurança de 3 s).
    Promise.resolve(definir(lingua)).finally(() => { try { document.body.setAttribute('data-i18n-pronto', ''); } catch (_) { /* Página já descartada (testes). */ } });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
