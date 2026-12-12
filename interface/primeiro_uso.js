'use strict';
// Primeiro uso: a apuração de exemplo, o menu Ajuda e o estado do tour (Onda 4, item 8, PROD-10; docs/design/componentes.md#primeiro-uso; contrato: CONTRATO_PRIMEIRO_USO, Viga).
// O servidor é a fonte: `primeiro-uso-estado` diz se o exemplo existe (pronto, montando, erro, removido, dispensado ou ausente), `exemplo-criar`/`-recriar`/`-remover` o mexem e `primeiro-uso-tour` guarda o tour por conta.
// A tela nunca decide que um caso é exemplo: ela lê `exemplo: true` do catálogo. Nada aqui chama o provedor de IA nem gasta.
window.PrimeiroUso = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const $ = id => document.getElementById(id);
  const no = (tag, classe, texto) => { const n = document.createElement(tag); if (classe) n.className = classe; if (texto !== undefined) n.textContent = texto; return n; };
  const rid = () => window.crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  const s = {estado: null, criando: false, falhou: false, menuAberto: false, consulta: 0, partida: '', daPagina: '', escolheu: false};
  // A apuração que a própria página repõe ao abrir (a do endereço ou a última usada, como em experiencia.js): ela não é uma escolha feita durante o preparo.
  const reposta = (() => { try { const p = new URL(window.location.href).searchParams; return (p.has('area') || p.has('caso') ? p.get('caso') : window.localStorage.getItem('mesa-apuracao')) || ''; } catch { return ''; } })();
  // A montagem do exemplo é em segundo plano (contrato da Viga, 28/11): `exemplo-criar`/`-recriar` respondem `montando` na hora e a tela consulta `primeiro-uso-estado` (a cada 1 s, por até 2 minutos)
  // até `pronto` ou `erro`. `configurar` existe para os testes.
  let intervalo = 1000, limite = 120000;
  const ativo = () => !window.Sessao?.pode || window.Sessao.pode('primeiro-uso-estado');
  const exemplo = () => s.estado?.exemplo || null;
  const casoDoExemplo = () => (exemplo()?.estado === 'pronto' ? exemplo().caso : null);
  const montando = () => exemplo()?.estado === 'montando';
  const pendente = () => exemplo()?.estado === 'remocao_pendente';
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
    if (!s.escolheu) window.Tour?.iniciarSeNovo?.(s.estado);   // tour nunca visto e exemplo pronto: começa já dentro do exemplo
    return s.estado;
  }
  async function criar({primeiroAcesso = false, recriar = false, pedido = false} = {}) {
    const antes = casoDoExemplo();
    vigiar(primeiroAcesso); s.criando = true; s.falhou = false; desenhar();
    try {
      s.estado = await api(recriar ? 'exemplo-recriar' : 'exemplo-criar', {requisicao_id: rid()});
      if (montando()) await consultar();
      await concluir({primeiroAcesso, recriar, pedido});
    } catch { if (!await lerPendente()) s.falhou = true; }
    s.criando = false; desenhar(); window.dispatchEvent(new Event('primeiro-uso-estado'));
    if (pendente() && (recriar || pedido)) await mostrarPendente(antes);   // quem pediu vê o aviso
    return !s.falhou && exemplo()?.estado !== 'erro' && !pendente();
  }
  // Espera uma montagem que outra aba (ou esta página, antes de recarregar) começou.
  async function aguardar({primeiroAcesso = false} = {}) {
    vigiar(primeiroAcesso); s.criando = true; s.falhou = false; desenhar();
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
  async function concluir({primeiroAcesso = false, recriar = false, pedido = false} = {}) {
    await recarregarCatalogo();
    if (emNovaApuracao()) escolher();
    if (s.escolheu && s.estado && s.estado.tour === null) s.estado.tour = 'pulado';   // a resposta da montagem pode ter saído antes da gravação
    // Quem escolheu fica onde está. Recarregada a página no meio do preparo, a escolha é o que ficou: tour já pulado e uma apuração de verdade no topo.
    const atual = window.contextoCaso?.() || '', fica = s.escolheu || (primeiroAcesso && s.estado?.tour === 'pulado' && !!atual && !ehExemplo(atual));
    if (!fica && casoDoExemplo() && (primeiroAcesso || recriar || pedido) && typeof window.definirContextoCaso === 'function') window.definirContextoCaso(casoDoExemplo(), {force: true});
  }
  // ---------- A escolha da pessoa durante o preparo ----------
  // Quem escolhe outra apuração (ou começa uma nova) enquanto o exemplo é preparado não é puxado para ele nem recebe o tour, que fica em Ajuda (decisão do Maestro, 03/12): o tour é gravado
  // como pulado na hora, para não voltar a abrir sozinho numa recarga.
  function vigiar(primeiroAcesso) { s.partida = window.contextoCaso?.() || ''; s.daPagina = primeiroAcesso ? reposta : ''; s.escolheu = false; }
  const emNovaApuracao = () => (typeof currentArea === 'string' && currentArea === 'nova') || !!window.NovaApuracao?.ativa?.();
  function escolher() {
    if (s.escolheu) return;
    s.escolheu = true;
    if (s.estado?.tour === null) api('primeiro-uso-tour', {estado: 'pulado', requisicao_id: rid()}).catch(() => { /* nesta página o tour já não abre */ });
  }
  function aoTrocarDeApuracao() {
    marcarContexto();
    if (!s.criando) return;
    const caso = window.contextoCaso?.() || '';
    if (caso && caso !== s.partida && caso !== s.daPagina && !ehExemplo(caso)) escolher();
  }
  // ---------- A remoção que não terminou (estado remocao_pendente; CONTRATO_PRIMEIRO_USO, Tranca) ----------
  // O exemplo está na lixeira, sem caso, até a próxima partida da Mesa: não há o que abrir, remover nem recriar, e a tela não monta outro nem começa o tour.
  const PENDENTE = 'A remoção da apuração de exemplo não terminou. Na próxima partida da Mesa o exemplo volta ou a remoção se conclui. Reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.';
  const PENDENTE_DE_PESSOA = 'A remoção da apuração de exemplo não terminou, e só reiniciar a Mesa não resolve: avise quem opera o Vlado e informe o id abaixo.';
  // As fases que a partida resolve sozinha; as outras (conflito, sem fase) esperam uma pessoa
  const presos = () => (exemplo()?.apagamento_seguram || []).filter(x => x.fase !== 'renomeando' && x.fase !== 'removendo');
  function desenharPendente(alvo) {
    const caixa = no('div', 'notice'), frase = no('p', ''), seguram = presos(); caixa.setAttribute('role', 'status');
    frase.append(window.Estados?.sinal?.('parcial') || '', t(seguram.length ? PENDENTE_DE_PESSOA : PENDENTE)); caixa.append(frase);
    for (const preso of seguram) { const linha = no('p', 'small', `${t('Id pendente:')} `), id = no('code', '', preso.item); id.setAttribute('translate', 'no'); linha.append(id); caixa.append(linha); }
    if (seguram.length && window.Sessao?.pode?.('gerenciar-listar') !== false) {
      const abrir = no('button', 'secondary', t('Ver em Gerenciar')); abrir.type = 'button'; abrir.addEventListener('click', () => window.showArea?.('gerenciar')); caixa.append(abrir);
    }
    alvo.append(caixa);
  }
  // A recusa de remover ou de recriar pode ter deixado o exemplo na lixeira: quem diz é o estado, relido na hora (a frase do servidor não decide).
  async function lerPendente() {
    try { const lido = await api('primeiro-uso-estado', {}); if (lido?.exemplo?.estado !== 'remocao_pendente') return false; s.estado = lido; return true; } catch { return false; }
  }
  // O exemplo sai do topo (lá todo clique responderia a frase da lixeira) e a pessoa vai à Visão geral, onde está o aviso
  async function mostrarPendente(caso) {
    if (caso && window.contextoCaso?.() === caso) window.definirContextoCaso?.('', {force: true});
    await recarregarCatalogo(); window.showArea?.('inicio'); desenhar(); window.dispatchEvent(new Event('primeiro-uso-estado'));
  }
  function verAviso() { window.showArea?.('inicio'); const a = aviso(); if (a) { a.tabIndex = -1; a.focus(); } }
  async function remover() {
    const caso = casoDoExemplo(); if (!caso) return false;
    let ficou = false;
    const ok = await window.Dialogo.confirmar({variante: 'simples', titulo: 'Remover a apuração de exemplo?', texto: 'Você pode criá-la de novo em Ajuda.', acao: 'Remover', ocupado: 'Removendo…', gatilho: $('mesa-ajuda'),
      executar: async () => { try { s.estado = await api('exemplo-remover', {caso, requisicao_id: rid()}); } catch (falha) { if (!await lerPendente()) throw falha; ficou = true; } }});
    if (!ok) return false;
    if (ficou) { await mostrarPendente(caso); return false; }   // a remoção não terminou: o diálogo fecha e o aviso diz o que fazer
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
  // `dispensado` (quem já usava a Mesa quando o primeiro uso chegou): nada abre sozinho; a Ajuda cria o exemplo ou mostra o tour. O tour acontece dentro do exemplo, então pedi-lo cria o exemplo antes.
  async function verTourPelaPrimeiraVez() {
    try { s.estado = await api('primeiro-uso-tour', {estado: 'reiniciar', requisicao_id: rid()}); } catch { return false; }
    if (!await criar({pedido: true}) || s.escolheu) return false;   // não ficou pronto, ou a pessoa foi para outra apuração no meio
    window.Tour?.iniciar?.();
    return true;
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
      a.replaceChildren(); const ocupado = s.criando, espera = !ocupado && pendente(), erro = !ocupado && !espera && (s.falhou || exemplo()?.estado === 'erro');
      a.hidden = !(ocupado || espera || erro);
      if (ocupado) { const p = no('p', 'estado-texto', t('Preparando a apuração de exemplo…')); p.setAttribute('role', 'status'); a.dataset.estado = 'ocupado'; a.append(p); }
      else if (espera) { a.dataset.estado = 'pendente'; desenharPendente(a); }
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
      if (est === 'dispensado') lista.push([t('Criar a apuração de exemplo'), () => criar({pedido: true})], [t('Ver o tour'), verTourPelaPrimeiraVez]);
      else if (est === 'remocao_pendente') lista.push([t('Ver o aviso sobre o exemplo'), verAviso]);   // nem Remover nem Recriar até a partida
      else if (est && est !== 'pronto') lista.push([t('Recriar a apuração de exemplo'), recriar]);
      if (est === 'pronto') { lista.push([t('Recriar a apuração de exemplo'), recriar]); lista.push([t('Remover a apuração de exemplo'), remover]); }
    }
    // item 13: o que a Mesa responde e o que recusa (travas.js); não depende do exemplo
    if (window.Travas) lista.push([t('O que a Mesa responde'), () => window.Travas.abrirOQueResponde($('mesa-ajuda'))]);
    return lista;
  }
  // No cabeçalho, a direita do menu acompanha a do botão sem sair pela esquerda (na gaveta ele segue o fluxo: componentes_o3.css).
  function alinharMenu(menu, botao) {
    if (!menu.parentElement?.classList.contains('app-header')) return;
    menu.style.left = `${Math.max(8, botao.offsetLeft + botao.offsetWidth - menu.offsetWidth)}px`;
  }
  // Outra largura muda o botão de lugar (ou do cabeçalho para a gaveta): o menu fecha, e o foco que estava nele volta ao botão.
  function aoMudarDeLargura() {
    if (s.menuAberto && window.innerWidth !== s.larguraDoMenu) fecharMenu(!!$('mesa-ajuda-menu')?.contains(document.activeElement));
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
    s.larguraDoMenu = window.innerWidth; alinharMenu(menu, botao);
    menu.querySelector('[role=menuitem]')?.focus();
  }
  function ligar() {
    $('mesa-ajuda')?.addEventListener('click', abrirMenu);
    document.addEventListener('click', ev => { if (s.menuAberto && !ev.target.closest?.('#mesa-ajuda-menu, #mesa-ajuda')) fecharMenu(false); });
    // O tour grava visto/pulado no servidor; o estado daqui acompanha, para ninguém ler "nunca visto" depois de terminar.
    window.addEventListener('tour-terminado', ev => { if (s.estado && (ev.detail === 'visto' || ev.detail === 'pulado')) s.estado.tour = ev.detail; if (ev.detail === 'visto') { window.showArea?.('inicio'); cartaoFinal(); } });
    window.addEventListener('mesa-contexto-alterado', aoTrocarDeApuracao);
    window.addEventListener('catalogo-carregado', marcarContexto);
    window.addEventListener('vlado-idioma', () => { desenhar(); if (s.menuAberto) fecharMenu(false); });
    window.addEventListener('resize', aoMudarDeLargura);
    carregar();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ligar); else ligar();
  return {configurar: o => { if (Number.isFinite(o?.intervalo)) intervalo = o.intervalo; if (Number.isFinite(o?.limite)) limite = o.limite; }, carregar, criar, recriar, remover, reiniciarTour, estado: () => s.estado, casoDoExemplo, ehExemplo, redesenhar: desenhar, abrirMenu, cartaoFinal};
})();
