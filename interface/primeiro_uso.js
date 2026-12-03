'use strict';
// Primeiro uso: a apuração de exemplo, o menu Ajuda e o estado do tour (Onda 4, item 8, PROD-10; docs/design/componentes.md#primeiro-uso; contrato: CONTRATO_PRIMEIRO_USO, Viga).
// O servidor é a fonte: `primeiro-uso-estado` diz se o exemplo existe (pronto, ausente, removido ou erro), `exemplo-criar`/`-recriar`/`-remover` o mexem e `primeiro-uso-tour` guarda o tour por conta.
// A tela nunca decide que um caso é exemplo: ela lê `exemplo: true` do catálogo. Nada aqui chama o provedor de IA nem gasta.
window.PrimeiroUso = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const $ = id => document.getElementById(id);
  const no = (tag, classe, texto) => { const n = document.createElement(tag); if (classe) n.className = classe; if (texto !== undefined) n.textContent = texto; return n; };
  const rid = () => window.crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  const s = {estado: null, criando: false, falhou: false, menuAberto: false, consulta: 0};
  // A montagem do exemplo é em segundo plano (contrato da Viga, 28/11): `exemplo-criar`/`-recriar` respondem `montando` na hora e a tela consulta `primeiro-uso-estado` (a cada 1 s, por até 2 minutos)
  // até `pronto` ou `erro`. `configurar` existe para os testes.
  let intervalo = 1000, limite = 120000;
  const ativo = () => !window.Sessao?.pode || window.Sessao.pode('primeiro-uso-estado');
  const exemplo = () => s.estado?.exemplo || null;
  const casoDoExemplo = () => (exemplo()?.estado === 'pronto' ? exemplo().caso : null);
  const montando = () => exemplo()?.estado === 'montando';
  const doCatalogo = id => window.Catalogo?.caso?.(id) || null;
  // Exemplo é o caso do estado do servidor (exemplo.caso) OU o que o catálogo marca com exemplo: true; a tela não confia só no catálogo (B1 da Coruja: ele pode vir sem a marca)
  const ehExemplo = id => !!id && (id === casoDoExemplo() || doCatalogo(id)?.exemplo === true);
  const aviso = () => $('primeiro-uso-aviso');

  // ---------- O estado e a criação no primeiro acesso ----------
  async function recarregarCatalogo() { try { if (typeof loadCatalog === 'function') await loadCatalog(); } catch { /* o catálogo se refaz no próximo uso */ } }
  async function carregar() {
    if (window.Sessao?.pronta) await window.Sessao.pronta;
    if (!ativo()) { desenhar(); return null; }
    try { s.estado = await api('primeiro-uso-estado', {}); } catch { s.estado = null; desenhar(); return null; }
    // Só se cria sozinho quando a pessoa ainda não tem exemplo (ausente): removido é escolha dela, e erro pede "Tente de novo em Ajuda".
    // Montando (outra aba, ou esta página recarregada no meio): não cria outro, só espera ficar pronto.
    if (exemplo()?.estado === 'ausente') await criar({primeiroAcesso: true});
    else if (montando()) await aguardar({primeiroAcesso: true});
    desenhar(); window.dispatchEvent(new Event('primeiro-uso-estado'));
    window.Tour?.iniciarSeNovo?.(s.estado);   // tour nunca visto e exemplo pronto: começa já dentro do exemplo
    return s.estado;
  }
  async function criar({primeiroAcesso = false, recriar = false} = {}) {
    s.criando = true; s.falhou = false; desenhar();
    try {
      s.estado = await api(recriar ? 'exemplo-recriar' : 'exemplo-criar', {requisicao_id: rid()});
      if (montando()) await consultar();
      await concluir({primeiroAcesso, recriar});
    } catch { s.falhou = true; }
    s.criando = false; desenhar(); window.dispatchEvent(new Event('primeiro-uso-estado'));
    return !s.falhou && exemplo()?.estado !== 'erro';
  }
  // Espera uma montagem que outra aba (ou esta página, antes de recarregar) começou.
  async function aguardar({primeiroAcesso = false} = {}) {
    s.criando = true; s.falhou = false; desenhar();
    try { await consultar(); await concluir({primeiroAcesso}); } catch { s.falhou = true; }
    s.criando = false; desenhar(); window.dispatchEvent(new Event('primeiro-uso-estado'));
  }
  // Consulta o estado até sair de `montando`; passou o limite (ou a consulta falhou), a montagem "não ficou pronta" e a pessoa tenta de novo em Ajuda. Uma consulta nova cancela a anterior.
  async function consultar() {
    const minha = ++s.consulta, inicio = Date.now();
    while (montando()) {
      if (Date.now() - inicio >= limite) throw new Error('exemplo_demorou');
      await new Promise(r => setTimeout(r, intervalo));
      if (minha !== s.consulta) return;   // outra consulta assumiu
      s.estado = await api('primeiro-uso-estado', {});
    }
  }
  async function concluir({primeiroAcesso = false, recriar = false} = {}) {
    await recarregarCatalogo();
    if (casoDoExemplo() && (primeiroAcesso || recriar) && typeof window.definirContextoCaso === 'function') window.definirContextoCaso(casoDoExemplo(), {force: true});
  }
  async function remover() {
    const caso = casoDoExemplo(); if (!caso) return false;
    const ok = await window.Dialogo.confirmar({variante: 'simples', titulo: 'Remover a apuração de exemplo?', texto: 'Você pode criá-la de novo em Ajuda.', acao: 'Remover', ocupado: 'Removendo…', gatilho: $('mesa-ajuda'),
      executar: async () => { s.estado = await api('exemplo-remover', {caso, requisicao_id: rid()}); }});
    if (!ok) return false;
    if (window.contextoCaso?.() === caso) window.definirContextoCaso?.('', {force: true});
    await recarregarCatalogo(); desenhar(); window.dispatchEvent(new Event('primeiro-uso-estado'));
    return true;
  }
  async function recriar() {
    if (casoDoExemplo()) {
      const ok = await window.Dialogo.confirmar({variante: 'simples', titulo: 'Recriar a apuração de exemplo?', texto: 'Uma nova apuração de exemplo é montada do zero. O que você fez na atual não volta.', acao: 'Recriar', gatilho: $('mesa-ajuda')});
      if (!ok) return false;
    }
    return criar({recriar: true});
  }
  async function reiniciarTour() {
    try { s.estado = await api('primeiro-uso-tour', {estado: 'reiniciar', requisicao_id: rid()}); } catch { return false; }
    const caso = casoDoExemplo();
    if (caso && window.contextoCaso?.() !== caso) window.definirContextoCaso?.(caso, {force: true});
    window.dispatchEvent(new Event('primeiro-uso-estado')); window.Tour?.iniciar?.();
    return true;
  }

  // ---------- O que aparece: o aviso da Visão geral, a pílula "Exemplo" e a área de envio do exemplo ----------
  function pilula() { const p = no('span', 'exemplo-pilula', t('Exemplo')); return p; }
  function desenhar() {
    const a = aviso();
    if (a) {
      a.replaceChildren(); const ocupado = s.criando, erro = !ocupado && (s.falhou || exemplo()?.estado === 'erro');
      a.hidden = !(ocupado || erro);
      if (ocupado) { const p = no('p', 'estado-texto', t('Preparando a apuração de exemplo…')); p.setAttribute('role', 'status'); a.dataset.estado = 'ocupado'; a.append(p); }
      else if (erro) { const p = no('p', 'notice', ''); p.setAttribute('role', 'status'); a.dataset.estado = 'erro'; p.append(window.Estados?.sinal?.('parcial') || '', t('A apuração de exemplo não ficou pronta. Tente de novo em Ajuda.')); a.append(p); }
      else delete a.dataset.estado;
    }
    const botao = $('mesa-ajuda'); if (botao) botao.hidden = !ativo();
    marcarContexto();
  }
  function marcarContexto() {
    const caso = window.contextoCaso?.() || '', eh = ehExemplo(caso);
    document.body.dataset.casoExemplo = eh ? 'true' : 'false';
    const cab = $('contexto-exemplo'); if (cab) { cab.textContent = t('Exemplo'); cab.hidden = !eh; }
    const desc = $('area-descricao'); if (desc) { desc.querySelector('.exemplo-pilula')?.remove(); if (eh && !desc.hidden) { desc.append(' '); desc.append(pilula()); } }
    const doc = $('documentos-exemplo');
    if (doc) {
      doc.replaceChildren(); doc.hidden = !eh;
      if (eh) {
        const p = no('p', 'estado-texto', t('O exemplo não recebe documentos. Para os seus, crie uma apuração.'));
        doc.append(p);
        if (window.Sessao?.pode?.('cadastrar') !== false) { const nova = no('button', '', t('Nova apuração')); nova.type = 'button'; nova.addEventListener('click', () => $('ver-nova')?.click()); doc.append(nova); }
      }
    }
  }

  // ---------- O cartão depois do último passo ----------
  // Só logo depois de "Terminar" (visto): "Pronto para a sua apuração?" com "Nova apuração" (quem pode criar) e "Continuar no exemplo"; quem não cria (editor e leitor) lê que a apuração aparece aqui
  // quando alguém o incluir. Quem pulou não vê o cartão. Ele não guarda estado: some ao escolher e não volta a cada carregamento.
  function cartaoFinal() {
    const alvo = $('primeiro-uso-cartao'); if (!alvo) return;
    alvo.replaceChildren(); alvo.hidden = false;
    const pode = window.Sessao?.pode?.('cadastrar') !== false;
    const titulo = no('h2', '', t('Pronto para a sua apuração?')); titulo.id = 'primeiro-uso-cartao-titulo'; alvo.setAttribute('aria-labelledby', titulo.id);
    alvo.append(titulo);
    if (pode) {
      const acoes = no('div', 'actions'), nova = no('button', '', t('Nova apuração')), ficar = no('button', 'secondary', t('Continuar no exemplo'));
      nova.type = ficar.type = 'button';
      nova.addEventListener('click', () => { fecharCartao(); $('ver-nova')?.click(); }); ficar.addEventListener('click', () => { fecharCartao(); });
      acoes.append(nova, ficar); alvo.append(acoes);
    } else alvo.append(no('p', '', t('Quando alguém incluir você numa apuração, ela aparece aqui.')));
  }
  function fecharCartao() { const alvo = $('primeiro-uso-cartao'); if (alvo) { alvo.replaceChildren(); alvo.hidden = true; } }

  // ---------- O menu Ajuda ----------
  function fecharMenu(devolverFoco = true) {
    const menu = $('mesa-ajuda-menu'); if (menu) menu.remove();
    const botao = $('mesa-ajuda'); if (botao) { botao.setAttribute('aria-expanded', 'false'); if (devolverFoco) botao.focus(); }
    s.menuAberto = false;
  }
  function itens() {
    const lista = [];
    const est = exemplo()?.estado;
    if (est !== 'montando') {   // ainda sendo montado: nada a recriar nem a remover (o servidor recusa)
      if (est === 'pronto') lista.push([t('Ver o tour de novo'), reiniciarTour]);
      if (est && est !== 'pronto') lista.push([t('Recriar a apuração de exemplo'), recriar]);
      if (est === 'pronto') { lista.push([t('Recriar a apuração de exemplo'), recriar]); lista.push([t('Remover a apuração de exemplo'), remover]); }
    }
    // item 13: o que a Mesa responde e o que recusa (travas.js); não depende do exemplo
    if (window.Travas) lista.push([t('O que a Mesa responde'), () => window.Travas.abrirOQueResponde($('mesa-ajuda'))]);
    return lista;
  }
  function abrirMenu() {
    if (s.menuAberto) { fecharMenu(); return; }
    const botao = $('mesa-ajuda'); if (!botao) return;
    const menu = no('div', 'mesa-ajuda-menu'); menu.id = 'mesa-ajuda-menu'; menu.setAttribute('role', 'menu'); menu.setAttribute('aria-label', t('Ajuda'));
    const lista = itens();
    if (montando() || s.criando) menu.append(no('p', 'small', t('Preparando a apuração de exemplo…')));
    else if (!lista.length) menu.append(no('p', 'small', t('Nada por aqui ainda.')));
    for (const [rotulo, acao] of lista) {
      const item = no('button', 'mesa-ajuda-item', rotulo); item.type = 'button'; item.setAttribute('role', 'menuitem');
      item.addEventListener('click', async () => { fecharMenu(false); await acao(); });
      menu.append(item);
    }
    menu.addEventListener('keydown', ev => {
      const itensDoMenu = [...menu.querySelectorAll('[role=menuitem]')], i = itensDoMenu.indexOf(document.activeElement);
      if (ev.key === 'Escape') { ev.preventDefault(); fecharMenu(); }
      else if (ev.key === 'ArrowDown') { ev.preventDefault(); itensDoMenu[(i + 1) % itensDoMenu.length]?.focus(); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); itensDoMenu[(i - 1 + itensDoMenu.length) % itensDoMenu.length]?.focus(); }
    });
    botao.after(menu); botao.setAttribute('aria-expanded', 'true'); s.menuAberto = true;
    menu.querySelector('[role=menuitem]')?.focus();
  }
  function ligar() {
    $('mesa-ajuda')?.addEventListener('click', abrirMenu);
    document.addEventListener('click', ev => { if (s.menuAberto && !ev.target.closest?.('#mesa-ajuda-menu, #mesa-ajuda')) fecharMenu(false); });
    // O tour grava visto/pulado no servidor; o estado daqui acompanha, para ninguém ler "nunca visto" depois de terminar.
    window.addEventListener('tour-terminado', ev => { if (s.estado && (ev.detail === 'visto' || ev.detail === 'pulado')) s.estado.tour = ev.detail; if (ev.detail === 'visto') { window.showArea?.('inicio'); cartaoFinal(); } });
    window.addEventListener('mesa-contexto-alterado', marcarContexto);
    window.addEventListener('catalogo-carregado', marcarContexto);
    window.addEventListener('vlado-idioma', () => { desenhar(); if (s.menuAberto) fecharMenu(false); });
    carregar();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ligar); else ligar();
  return {configurar: o => { if (Number.isFinite(o?.intervalo)) intervalo = o.intervalo; if (Number.isFinite(o?.limite)) limite = o.limite; }, carregar, criar, recriar, remover, reiniciarTour, estado: () => s.estado, casoDoExemplo, ehExemplo, redesenhar: desenhar, abrirMenu, cartaoFinal};
})();
