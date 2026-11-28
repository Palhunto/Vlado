'use strict';
// Pedido via LAI, parte 4: recurso, reclamação sem data (CMRI) e "Refazer o pedido" (docs/design/componentes.md#lai-recursos, R-LAI-5 a R-LAI-8 e R-LAI-11; entrega C do servidor).
// "Preparar o recurso" é um modelo de cinco partes (sem chamar a IA, sem marca de sugestão): lai-texto-recurso só lê; a tela mostra a nota "O Vlado não protocola" e exporta o .md.
// "Refazer o pedido" (lai-duplicar) cria a diligência do pedido novo, ligada ao antigo; se o pedido já foi refeito, a tela diz isso e leva ao novo, em vez de só "já existe".
window.LaiRecurso = (() => {
  const L = window.Lai, {t, no, aviso, botao, link} = L;
  const pode = op => L.pode(op);

  // ---------- Preparar o recurso ----------
  // O markdown do servidor vira cinco áreas de texto: o cabeçalho (título e prazo) fica à parte e cada "## n. Título" é uma parte editável
  function partirMarkdown(markdown) {
    const blocos = String(markdown || '').split(/\n(?=## )/), cabeca = blocos.shift() || '';
    return {cabeca, partes: blocos.map(b => { const [titulo, ...resto] = b.split('\n'); return {titulo: titulo.replace(/^##\s*/, ''), corpo: resto.join('\n').trim()}; })};
  }
  const juntarMarkdown = (cabeca, partes) => `${cabeca.trimEnd()}\n\n${partes.map(p => `## ${p.titulo}\n\n${p.corpo.trim()}`).join('\n\n')}\n`;
  function baixar(nome, texto) {
    const blob = new Blob([texto], {type: 'text/markdown;charset=utf-8'});
    if (typeof download === 'function') { download(blob, nome); return; }
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = nome; document.body.append(a); a.click(); a.remove();
  }
  async function prepararRecurso(ctx, instancia) {
    let r;
    try { r = await api('lai-texto-recurso', {caso: ctx.caso, id: ctx.pedido.id, ...(instancia ? {instancia} : {})}); }
    catch (erro) { L.anunciar(erro.message || t('Não deu para preparar o recurso.')); return aviso(erro.message || t('Não deu para preparar o recurso.')); }
    const dialogo = no('dialog', undefined, 'human-review-dialog lai-dialogo lai-recurso'); dialogo.setAttribute('aria-labelledby', 'lai-recurso-titulo');
    const titulo = no('h2', t('Recurso: {instancia}', {instancia: r.instancia?.nome || ''}), 'form-titulo'); titulo.id = 'lai-recurso-titulo'; titulo.tabIndex = -1;
    const {cabeca, partes} = partirMarkdown(r.markdown);
    const corpo = no('div', undefined, 'lai-recurso-corpo');
    corpo.append(no('p', ctx.pedido.orgao, 'small'));
    for (const a of r.alertas || []) {
      const bloco = aviso(a.texto, a.nivel === 'info' ? 'info' : 'atencao');
      if (a.pode_duplicar && pode('lai-duplicar')) bloco.append(' ', botao(t('Refazer o pedido'), 'secondary', () => { fechar(); refazer(ctx); }));
      corpo.append(bloco);
    }
    if (r.fundamentos_conferidos === false) corpo.append(aviso(t('O motivo alegado não tem fundamento conferido pelo Vlado: o texto traz um espaço para você escrever o seu.'), 'info'));
    const campos = partes.map((p, i) => {
      const caixa = no('label', undefined, 'lai-campo'); caixa.append(no('span', p.titulo.replace(/^\d+\.\s*/, '').toUpperCase(), 'lai-rubrica'));
      const area = no('textarea'); area.rows = 6; area.value = p.corpo; area.addEventListener('input', () => { p.corpo = area.value; });
      caixa.append(area);
      // o que falta: pergunta nova pede pedido novo (o recurso não deve trazer assunto novo)
      if (/o que falta/i.test(p.titulo)) caixa.append(no('span', t('A CGU orienta mostrar o que foi pedido e o que falta. O recurso não deve trazer assunto novo: pergunta nova pede pedido novo.'), 'small lai-ajuda'),
        ...(pode('lai-duplicar') && ctx.pedido.pode_duplicar ? [link(t('Fazer um pedido novo'), () => { fechar(); refazer(ctx); })] : []));
      return caixa;
    });
    corpo.append(...campos);
    corpo.append(no('p', r.nota, 'small lai-nota-fixa'));
    const pe = no('div', undefined, 'form-pe');
    const fechar = () => { try { dialogo.close(); } catch (_) { /* já fechado */ } dialogo.remove(); };
    pe.append(botao(t('Fechar'), 'secondary', fechar), botao(t('Exportar texto do recurso'), '', () => { baixar(r.nome_arquivo || 'recurso.md', juntarMarkdown(cabeca, partes)); L.anunciar(t('Texto do recurso exportado.')); }));
    dialogo.append(titulo, corpo, pe); document.body.append(dialogo); dialogo.addEventListener('cancel', () => dialogo.remove()); dialogo.showModal(); titulo.focus();
    return dialogo;
  }

  // ---------- Refazer o pedido ----------
  // lai-duplicar: um pedido perdido tem um só pedido novo, mesmo que a diligência do primeiro tenha sido cancelada (existente, pedido_novo, diligencia_cancelada)
  async function refazer(ctx) {
    const host = document.querySelector('.lai-acoes') || document.body;
    let r;
    try { r = await api('lai-duplicar', {caso: ctx.caso, id: ctx.pedido.id, requisicao_id: L.rid(), ...(document.body.dataset.modo === 'local' ? {autor: window.prompt?.(t('Seu nome')) || ''} : {})}); }
    catch (erro) { L.anunciar(erro.message); host.append(aviso(erro.message)); return null; }
    const abrirNovo = () => r.pedido_novo ? window.LaiPedido.abrir({caso: ctx.caso, id: r.pedido_novo, diligencia: {id: r.diligencia_id, caso: ctx.caso, diligencia: {acao: r.acao, destinatario: r.destinatario}}, aoMudar: ctx.aoMudar})
      : ctx.aoMudar?.().then?.(() => document.querySelector(`[data-diligencia="${r.diligencia_id}"]`)?.focus?.());
    if (r.existente && r.diligencia_cancelada) {
      // o pedido já foi refeito, e a diligência dele está cancelada: reabrir essa diligência, em vez de criar outra
      const texto = t('Este pedido já foi refeito. Reabra a diligência do pedido novo para continuar.');
      const bloco = aviso(texto); bloco.classList.add('lai-refeito'); bloco.append(' ', link(t('Ver o pedido novo'), abrirNovo)); host.append(bloco); L.anunciar(texto); return r;
    }
    if (r.existente) {
      const texto = r.pedido_novo ? t('Este pedido já foi refeito.') : t('Este pedido já tem uma diligência para refazê-lo; falta registrar o protocolo dela.');
      const bloco = aviso(texto, 'info'); bloco.classList.add('lai-refeito');
      bloco.append(' ', r.pedido_novo ? link(t('Ver o pedido novo'), abrirNovo) : link(t('Registrar o protocolo do pedido novo'), () => protocoloDoNovo(ctx, r)), ''); host.append(bloco); L.anunciar(texto); return r;
    }
    L.anunciar(t('Pedido refeito. Registre o protocolo do pedido novo.'));
    protocoloDoNovo(ctx, r); return r;
  }
  // o formulário do protocolo do pedido novo, já com o que o servidor devolveu (órgão, canal, esfera e poder)
  function protocoloDoNovo(ctx, r) {
    return L.registrarProtocolo({caso: ctx.caso, diligencia: {id: r.diligencia_id, diligencia: {destinatario: r.rascunho_do_protocolo?.orgao || r.destinatario}}, inicial: r.rascunho_do_protocolo || {},
      aoSalvar: pedido => window.LaiPedido.abrir({caso: ctx.caso, id: pedido.id, diligencia: {id: r.diligencia_id, caso: ctx.caso, diligencia: {acao: r.acao, destinatario: r.destinatario}}, aoMudar: ctx.aoMudar})});
  }

  return {
    preparar(ctx) {
      ctx.aoPrepararRecurso = instancia => prepararRecurso(ctx, instancia);
      if (pode('lai-evento')) ctx.aoRegistrarRecurso = instancia => window.LaiEventos?.formulario({ctx, tipo: 'recurso', instancia});
      if (pode('lai-duplicar') && ctx.pedido.pode_duplicar) ctx.aoRefazer = () => refazer(ctx);
      // "Informar a data de autuação" (CMRI): corrige o recurso registrado com a data, pelo mesmo caminho de toda correção
      if (pode('lai-evento')) ctx.aoInformarAutuacao = () => {
        const ev = [...(ctx.pedido.linha_do_tempo || [])].reverse().find(e => e.tipo === 'recurso' && !e.substituido_por && (e.dados_efetivos || e.dados).instancia === 'cmri');
        if (ev) window.LaiEventos.corrigir(ctx, ev, {motivo: t('Data de autuação informada')});
      };
    },
    acoes(ctx, host) { if (ctx.aoRefazer) host.append(botao(t('Refazer o pedido'), 'secondary', () => ctx.aoRefazer())); },
    prepararRecurso, refazer, partirMarkdown, juntarMarkdown,
  };
})();
