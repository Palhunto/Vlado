'use strict';
// Vários sites por apuração (item 12, P63; docs/design/componentes.md#varios-sites; contrato: CONTRATO_EVIDENCIA 5.8.1): o editor da lista de até 10 sites (domínio exato, apelido opcional),
// usado no passo 1 da Nova apuração (a lista só na tela, nada foi criado ainda: `local: true`) e no cartão «Sites da apuração» de Documentos (a lista no servidor: `aoAdicionar` e `aoRemover`).
// O servidor é quem decide o que vale (https, endereço público, cada salto no mesmo site); aqui só se recusa na hora o que dá para ver: em branco, com caminho ou https://, interno e repetido.
// O domínio é dado da apuração e não se traduz (translate="no"). Nada daqui chama o provedor de IA.
window.Sites = (() => {
  const t = (texto, vars) => (window.I18N ? window.I18N.t(texto, vars) : String(texto).replace(/\{(\w+)\}/g, (todo, nome) => vars?.[nome] ?? todo));
  const no = (tag, classe, texto) => { const n = document.createElement(tag); if (classe) n.className = classe; if (texto !== undefined) n.textContent = texto; return n; };
  const LIMITE = 10;
  const DOMINIO = /^(?=.{3,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;
  const INTERNO = /(^|\.)(localhost|local|internal|lan|localdomain|home\.arpa)$/;

  // O que a tela recusa na hora. Devolve {dominio} (normalizado) ou {erro} (o texto já em português, para passar por t()).
  function validar(texto, existentes = []) {
    const dominio = String(texto ?? '').trim().toLowerCase();
    if (!dominio) return {erro: 'Falta o site. Escreva o domínio, por exemplo prefeitura.sp.gov.br.'};
    if (/[\/:@?#*\s]/.test(dominio)) return {erro: 'Site inválido. Use só o domínio, sem https:// nem caminho, por exemplo prefeitura.sp.gov.br.'};
    if (/^[0-9.]+$/.test(dominio) || /^0x/.test(dominio) || !dominio.includes('.') || INTERNO.test(dominio)) return {erro: 'Este endereço é interno e não pode ser fonte. Use um site público.'};
    if (!DOMINIO.test(dominio)) return {erro: 'Site inválido. Use só o domínio, sem https:// nem caminho, por exemplo prefeitura.sp.gov.br.'};
    if (existentes.some(s => (s.dominio || s) === dominio)) return {erro: 'Este site já está na lista.'};
    return {dominio};
  }

  // `opcoes`: {sites: [{dominio, apelido, capturas?}], limite, podeMudar, local, titulo (texto do cabeçalho; sem ele, nenhum), prefixo,
  //            aoAdicionar({dominio, apelido}) -> {sites, limite, mensagem}, aoRemover(site, gatilho) -> {sites, limite, mensagem, desfazer?} | null, aoVerNova()}
  function editor(opcoes = {}) {
    const p = opcoes.prefixo || 'sites';
    const estado = {sites: [...(opcoes.sites || [])], limite: opcoes.limite || LIMITE, podeMudar: opcoes.podeMudar !== false, ocupado: false};
    let geracao = 0;   // `limpar()` (outra apuração) a troca: o que uma mudança em voo devolve depois disso não é mais desta lista e se descarta
    const raiz = no('section', 'sites-editor');
    const cabeca = no('div', 'sites-cabeca'), contador = no('span', 'sites-contador'); contador.setAttribute('aria-live', 'polite');
    if (opcoes.titulo) cabeca.append(no('h3', 'sites-titulo', t(opcoes.titulo)));
    cabeca.append(contador);
    const lista = no('ul', 'sites-lista'), vazio = no('p', 'small sites-vazio');
    const status = no('p', 'sites-status'); status.setAttribute('role', 'status');
    const campoDominio = document.createElement('input'); campoDominio.id = `${p}-dominio`; campoDominio.maxLength = 253; campoDominio.placeholder = 'prefeitura.sp.gov.br';
    campoDominio.setAttribute('translate', 'no'); campoDominio.autocomplete = 'off'; campoDominio.spellcheck = false; campoDominio.setAttribute('autocapitalize', 'none');
    const campoApelido = document.createElement('input'); campoApelido.id = `${p}-apelido`; campoApelido.maxLength = 60; campoApelido.placeholder = 'Prefeitura'; campoApelido.autocomplete = 'off';
    const rotDominio = no('label'), rotApelido = no('label');
    const adicionar = no('button', 'secondary sites-adicionar'); adicionar.type = 'button';
    const apoio = no('p', 'small sites-apoio'); apoio.id = `${p}-apoio`; campoDominio.setAttribute('aria-describedby', apoio.id);
    const grade = no('div', 'sites-campos'); grade.append(rotDominio, rotApelido);
    const bloco = no('div', 'sites-novo'); bloco.append(grade, adicionar, apoio);
    raiz.append(cabeca, lista, vazio, status, bloco);

    const limpaErro = () => { if (campoDominio._estadoErro) window.Estados?.limparErroCampo(campoDominio); raiz.querySelector('.sites-ver-nova')?.remove(); };
    const erro = (mensagem, verNova = false) => {
      limpaErro();
      let ultimo = rotDominio;
      if (window.Estados) { const aviso = window.Estados.erroCampo(campoDominio, mensagem, {foco: true}); rotDominio.after(aviso); ultimo = aviso; } else campoDominio.focus();
      if (verNova && opcoes.aoVerNova) {
        const b = no('button', 'secondary sites-ver-nova', t('Ver a versão nova')); b.type = 'button';
        b.addEventListener('click', async () => { limpaErro(); await opcoes.aoVerNova(); });
        ultimo.after(b);
      }
    };
    function anunciar(mensagem, acao) {
      status.replaceChildren(mensagem);
      if (acao) { status.append(' '); const b = no('button', 'sites-desfazer', t(acao.rotulo)); b.type = 'button'; b.addEventListener('click', () => acao.aoClicar(b)); status.append(b); }
    }

    function desenharTextos() {
      rotDominio.replaceChildren(t('Endereço do site'), campoDominio); rotApelido.replaceChildren(t('Apelido (opcional)'), campoApelido);
      adicionar.textContent = t(estado.ocupado ? 'Adicionando…' : 'Adicionar site');
      campoDominio.placeholder = 'prefeitura.sp.gov.br'; campoApelido.placeholder = t('Prefeitura');
    }
    function desenhar() {
      const cheio = estado.sites.length >= estado.limite;
      contador.textContent = t('{n} de {max}', {n: estado.sites.length, max: estado.limite});
      lista.replaceChildren(...estado.sites.map(site => {
        const linha = no('li', 'sites-linha'), texto = no('div', 'sites-texto');
        const dominio = no('span', 'sites-dominio', site.dominio); dominio.setAttribute('translate', 'no'); texto.append(dominio);
        if (site.apelido) { const a = no('span', 'small sites-apelido', site.apelido); a.setAttribute('translate', 'no'); texto.append(a); }
        if (Number.isInteger(site.capturas)) texto.append(no('span', 'small sites-capturas', t(site.capturas === 1 ? '{n} página capturada' : '{n} páginas capturadas', {n: site.capturas})));
        linha.append(texto);
        if (estado.podeMudar) {
          const remover = no('button', 'sites-remover', t('Remover')); remover.type = 'button'; remover.setAttribute('aria-label', t('Remover {dominio}', {dominio: site.dominio}));
          remover.addEventListener('click', () => remover_(site, remover)); linha.append(remover);
        }
        return linha;
      }));
      lista.hidden = !estado.sites.length; vazio.hidden = !!estado.sites.length;
      vazio.textContent = t(opcoes.local ? 'Nenhum site ainda. Adicione ao menos um.' : 'Nenhum site na lista. As capturas já feitas continuam abaixo.');
      lista.setAttribute('aria-busy', String(estado.ocupado));
      bloco.hidden = !estado.podeMudar;
      campoDominio.disabled = campoApelido.disabled = adicionar.disabled = cheio || estado.ocupado;
      apoio.textContent = cheio ? t('A lista chegou a {max} sites. Remova um para adicionar outro.', {max: estado.limite})
        : t('Só o domínio, exato. Subdomínio conta como outro site: diariooficial.vilaserena.sp.gov.br entra à parte.');
      desenharTextos();
    }
    function definir(novo = {}) {
      if (novo.sites) estado.sites = [...novo.sites];
      if (novo.limite) estado.limite = novo.limite;
      if (typeof novo.podeMudar === 'boolean') estado.podeMudar = novo.podeMudar;
      desenhar();
    }

    // Na lista só da tela (passo 1) tudo é síncrono: nada foi criado ainda
    function adicionarLocal() {
      limpaErro();
      const lido = validar(campoDominio.value, estado.sites);
      if (lido.erro) { erro(t(lido.erro)); return false; }
      const apelido = campoApelido.value.trim();
      estado.sites.push({dominio: lido.dominio, ...(apelido ? {apelido} : {})});
      campoDominio.value = campoApelido.value = ''; desenhar();
      anunciar(t('✓ {dominio} entrou na lista.', {dominio: lido.dominio})); campoDominio.focus();
      return true;
    }
    async function adicionar_() {
      if (opcoes.local) return adicionarLocal();
      if (estado.ocupado) return false;
      limpaErro();
      const lido = validar(campoDominio.value, estado.sites);
      if (lido.erro) { erro(t(lido.erro)); return false; }
      const apelido = campoApelido.value.trim();
      estado.ocupado = true; desenhar();
      const minha = geracao;
      try {
        const feito = await opcoes.aoAdicionar({dominio: lido.dominio, ...(apelido ? {apelido} : {})});
        if (minha !== geracao) return false;
        estado.ocupado = false; if (feito) definir(feito);
        campoDominio.value = campoApelido.value = ''; desenhar();
        if (feito?.mensagem) anunciar(feito.mensagem);
        campoDominio.focus();
        return true;
      } catch (falha) {
        if (minha !== geracao) return false;
        estado.ocupado = false; desenhar();
        erro(falha.message, falha.result?.codigo === 'fontes_web_lista_mudou');
        return false;
      }
    }
    async function remover_(site, gatilho) {
      if (estado.ocupado) return;
      limpaErro();
      if (opcoes.local) {
        const i = estado.sites.findIndex(s => s.dominio === site.dominio); if (i < 0) return;
        estado.sites.splice(i, 1); desenhar();
        anunciar(t('{dominio} saiu da lista.', {dominio: site.dominio}));
        (lista.querySelectorAll('.sites-remover')[i] || campoDominio).focus?.();
        return;
      }
      const posicao = estado.sites.findIndex(s => s.dominio === site.dominio);
      estado.ocupado = true; desenhar();
      const minha = geracao;
      try {
        const feito = await opcoes.aoRemover(site, gatilho);
        if (minha !== geracao) return;
        estado.ocupado = false;
        if (feito) { definir(feito); if (feito.mensagem) anunciar(feito.mensagem, feito.desfazer); (lista.querySelectorAll('.sites-remover')[Math.min(posicao, estado.sites.length - 1)] || campoDominio).focus?.(); }
        else desenhar();
      } catch (falha) {
        if (minha !== geracao) return;
        estado.ocupado = false; desenhar(); anunciar(falha.message, falha.result?.codigo === 'fontes_web_lista_mudou' && opcoes.aoVerNova ? {rotulo: 'Ver a versão nova', aoClicar: () => opcoes.aoVerNova()} : null);
      }
    }
    adicionar.addEventListener('click', adicionar_);
    campoDominio.addEventListener('keydown', evento => { if (evento.key === 'Enter') { evento.preventDefault(); adicionar_(); } });
    campoApelido.addEventListener('keydown', evento => { if (evento.key === 'Enter') { evento.preventDefault(); adicionar_(); } });
    campoDominio.addEventListener('input', limpaErro);
    window.addEventListener('vlado-idioma', desenhar);
    desenhar();

    return {
      elemento: raiz, definir, anunciar, adicionar: adicionar_, sites: () => estado.sites.map(s => ({...s})), foco: () => campoDominio.focus(),
      pendente: () => campoDominio.value.trim(),
      // «Continuar» com um domínio digitado e não adicionado: entra na lista sozinho se for válido; se não for, o erro aparece e a página não avança
      acolherPendente() { if (!campoDominio.value.trim()) return true; return opcoes.local ? adicionarLocal() : adicionar_(); },
      mostrarErro: texto => erro(t(texto)),
      limpar() { geracao++; estado.ocupado = false; estado.sites = []; campoDominio.value = campoApelido.value = ''; limpaErro(); status.replaceChildren(); desenhar(); },
    };
  }
  return {editor, validar, LIMITE};
})();
