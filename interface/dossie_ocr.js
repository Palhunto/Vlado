'use strict';
// Dossiê de verificação, a conferência do OCR por trecho (R-DOS-6; docs/design/componentes.md#dossie; contrato: CONTRATO_DOSSIE.md, D1(d)): no cartão de cada evidência cujo trecho veio de página
// lida por OCR, «Conferi este trecho no original», que vira «Conferido no original por Ana Lima em 26/11». Sem conferência o dossiê diz «OCR não conferido».
// Gancho: `await Dossie.botaoOcr({caso, evidencia, textoId?})` com `evidencia` = {documento_id, pagina_pdf, trecho, documento_sha256?}. A tela não sabe sozinha se a página é OCR: o servidor diz,
// em `dossie-resumo` (ocr_pendentes[]), e a tela só mostra o botão onde ele manda. O nome e a hora da conferência saem do servidor; no modo local (sem contas) a pessoa declara o nome.
(() => {
  const D = window.Dossie;
  if (!D) return;
  const {t, no, botao, aviso, campoAutor, falhaDe, dataCurta, rid, pode} = D;
  const normal = valor => String(valor ?? '').replace(/\s+/g, ' ').trim();

  // O que o servidor sabe do OCR da apuração (pendentes e conferidos): uma leitura por apuração, repetida quando algo muda.
  const guardado = new Map();
  const carregar = (caso, textoId) => {
    const chave = `${caso}|${textoId || ''}`;
    if (!guardado.has(chave)) guardado.set(chave, Promise.all([D.resumo(caso, textoId), api('ocr-listar', {caso})]).catch(erro => { guardado.delete(chave); throw erro; }));
    return guardado.get(chave);
  };
  const esquecer = evento => { for (const k of [...guardado.keys()]) if (!evento?.detail?.caso || k.startsWith(`${evento.detail.caso}|`)) guardado.delete(k); };
  window.addEventListener('dossie-mudou', esquecer); window.addEventListener('dossie-ocr-mudou', esquecer);

  const frase = conferencia => {
    const declarado = conferencia.origem_autoria === 'humana_declarada_na_interface';
    return t('Conferido no original por {quem} em {data}', {quem: conferencia.conferido_por || '—', data: dataCurta(conferencia.conferido_em_utc)}) + (declarado ? ` ${t('(autor declarado)')}` : '');
  };

  // `await Dossie.botaoOcr({caso, evidencia})`: o botão, a marca «Conferido no original…» ou nada (a página não é OCR, ou falta a página). Nunca lança.
  async function botaoOcr({caso, evidencia, textoId} = {}) {
    try {
      caso = caso || window.contextoCaso?.();
      const documento = evidencia?.documento_id, pagina = evidencia?.pagina_pdf ?? evidencia?.localizador?.pagina_pdf, trecho = normal(evidencia?.trecho);
      if (!caso || !documento || !pagina || !trecho || !pode('ocr-listar') || !pode('dossie-resumo')) return null;
      const [resumo, ocr] = await carregar(caso, textoId);
      const mesmo = x => x.documento_id === documento && Number(x.pagina_pdf) === Number(pagina) && normal(x.trecho) === trecho;
      const conferida = (ocr.conferencias || []).find(mesmo);
      const pendente = (resumo.textos || []).flatMap(x => x.ocr_pendentes || []).find(mesmo);
      const caixa = no('div', undefined, 'dossie-ocr');
      if (conferida) { caixa.append(no('p', `✓ ${frase(conferida)}`, 'small dossie-estado-ok')); return caixa; }
      if (!pendente) return null;
      caixa.append(no('p', t('OCR não conferido'), 'small dossie-nota'));
      if (!pode('ocr-conferir')) return caixa;
      const autor = campoAutor({obrigatorio: true});
      const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
      const confirmar = botao(t('Conferi este trecho no original'), 'secondary', () => enviar());
      const local = D.modoLocal();
      let tentativa = null, pedindoNome = false;
      async function enviar() {
        if (confirmar.getAttribute('aria-disabled') === 'true') return;
        if (local && !pedindoNome) { pedindoNome = true; autor.elemento.hidden = false; autor.entrada.focus?.(); return; }
        if (autor.falta()) { estado.replaceChildren(aviso(t('Informe o seu nome.'), 'erro')); autor.entrada.focus?.(); return; }
        tentativa = tentativa || rid();
        confirmar.setAttribute('aria-disabled', 'true'); confirmar.setAttribute('aria-busy', 'true'); estado.replaceChildren();
        try {
          const corpo = {caso, requisicao_id: tentativa, documento_id: documento, documento_sha256: pendente.documento_sha256 || evidencia.documento_sha256, pagina_pdf: Number(pagina), trecho: evidencia.trecho};
          if (local) corpo.autor = autor.valor();
          const registro = await api('ocr-conferir', corpo);
          caixa.replaceChildren(no('p', `✓ ${frase(registro)}`, 'small dossie-estado-ok'));
          window.dispatchEvent(new CustomEvent('dossie-ocr-mudou', {detail: {caso, documentoId: documento, paginaPdf: Number(pagina)}})); D.mudou(caso, textoId || null);
        } catch (erro) {
          if (!erro?.rede) tentativa = null;
          estado.replaceChildren(aviso(falhaDe(erro), 'erro'));
          confirmar.removeAttribute('aria-disabled'); confirmar.removeAttribute('aria-busy');
        }
      }
      autor.elemento.hidden = true;
      caixa.append(...(local ? [autor.elemento] : []), confirmar, estado);
      return caixa;
    } catch (_) { return null; }
  }

  D.botaoOcr = botaoOcr;
})();
