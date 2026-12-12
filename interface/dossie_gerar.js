'use strict';
// Dossiê de verificação, a versão interna: «Gerar», «Montando o dossiê…», «Baixar PDF» e «Baixar pacote (ZIP)», os SHA-256 e a lista das gerações (docs/design/componentes.md#dossie).
// O painel se registra em dossie.js (`Dossie.registrarVersao`). O servidor monta o dossiê do estado salvo, sem chamar a IA; a tela só pede, mostra e baixa. O mesmo `requisicao_id`
// devolve a mesma geração (a tela não duplica o clique), e uma geração nunca sobrescreve a anterior.
(() => {
  const D = window.Dossie;
  if (!D) return;
  const {t, no, botao, link, aviso, hash8, linhaDeHash, campoAutor, falhaDe, eRecusa, dataHoraCurta} = D;

  // Uma geração em uma linha, com o que se baixa dela. `completa` põe também os SHA-256 do PDF e do pacote (a que acabou de ser gerada).
  function cartaoDaGeracao(caso, geracao, {completa = false} = {}) {
    const caixa = no('li', undefined, `dossie-geracao${completa ? ' dossie-geracao-nova' : ''}`);
    const titulo = no('p', undefined, 'dossie-geracao-titulo');
    titulo.append(no('strong', t('Dossiê número {n}', {n: geracao.numero})), ' · ', dataHoraCurta(geracao.gerado_em_utc), ' · ', t('por {quem}', {quem: geracao.gerado_por || '—'}));
    caixa.append(titulo);
    if (geracao.destinatario) caixa.append(no('p', t('Para: {quem}', {quem: geracao.destinatario}), 'small'));
    if (geracao.antes_da_publicacao) caixa.append(no('p', t('Antes da publicação'), 'small dossie-nota'));
    if (geracao.retirada) {
      caixa.append(aviso(t('Retirada: um documento citado virou fonte protegida depois desta geração. O pacote, o JSON e o PDF não são mais entregues; gere o dossiê de novo.')));
      return caixa;
    }
    const erroDeDownload = no('div'); erroDeDownload.setAttribute('aria-live', 'polite');
    const baixar = (rotulo, arquivo, classe) => botao(rotulo, classe, async () => {
      erroDeDownload.replaceChildren();
      try { await D.baixar({caso, geracao, arquivo}); } catch (erro) { erroDeDownload.replaceChildren(aviso(falhaDe(erro), 'erro')); }
    });
    const disponiveis = new Set(geracao.arquivos_para_baixar || []);
    const acoes = no('div', undefined, 'dossie-acoes');
    if (disponiveis.has('pdf')) acoes.append(baixar(t('Baixar PDF'), 'pdf', completa ? '' : 'secondary'));
    if (disponiveis.has('pacote')) acoes.append(baixar(t('Baixar pacote (ZIP)'), 'pacote', 'secondary'));
    if (disponiveis.has('json')) acoes.append(baixar(t('Baixar JSON'), 'json', 'secondary'));
    caixa.append(acoes, erroDeDownload);
    if (completa) {
      if (geracao.pdf_sha256) caixa.append(linhaDeHash(t('SHA-256 do PDF'), geracao.pdf_sha256));
      if (geracao.pacote_sha256) caixa.append(linhaDeHash(t('SHA-256 do pacote'), geracao.pacote_sha256));
      if (geracao.recortes_nao_prontos > 0) caixa.append(aviso(t('Em {n} trecho(s) o recorte do original ainda não estava pronto e ficou sem imagem. Gere o dossiê de novo para incluí-los.', {n: geracao.recortes_nao_prontos})));
    }
    return caixa;
  }

  async function montar(c) {
    const {caso, texto} = c;
    const painel = no('div', undefined, 'dossie-interno');
    const resumo = texto.resumo || {};
    const semAfirmacoes = !(resumo.afirmacoes > 0);
    const podeGerar = c.pode('dossie-gerar-interno');
    const autor = campoAutor();
    const aviso1 = no('div', undefined, 'dossie-avisos');
    if (!texto.publicacao_registrada) aviso1.append(aviso(t('Antes da publicação: o dossiê sai marcado «Antes da publicação», com o texto da versão {n} da Mesa, não o publicado.', {n: texto.versao_do_texto}), 'info'));
    if (!podeGerar) aviso1.append(aviso(t('Você baixa o que já foi gerado. Gerar é de quem trabalha na matéria.'), 'info'));
    const gerar = botao(t('Gerar'), '', () => pedir());
    const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    const resultado = no('ul', undefined, 'dossie-geracoes dossie-geracoes-nova');
    const anteriores = no('div', undefined, 'dossie-anteriores');
    let tentativa = null;

    const desenharLista = (excetoId = null) => {
      const lista = c.geracoes.filter(g => g.id !== excetoId);
      anteriores.replaceChildren();
      if (!lista.length) return;
      const ul = no('ul', undefined, 'dossie-geracoes');
      for (const g of lista) ul.append(cartaoDaGeracao(caso, g));
      anteriores.append(no('h3', t('Gerações deste texto'), 'dossie-subtitulo'), ul);
    };
    desenharLista();

    const desabilitar = motivo => { gerar.setAttribute('aria-disabled', 'true'); gerar.dataset.motivo = motivo; };
    if (semAfirmacoes) { desabilitar('sem_afirmacoes'); aviso1.append(aviso(t('O texto ainda não tem afirmações a conferir.'), 'info')); }
    if (!podeGerar) desabilitar('papel');

    function mostrarFalha(erro) {
      const codigo = erro?.result?.codigo;
      estado.replaceChildren();
      // a recusa por um dado do pedido (o nome que falta, o original que mudou, o limite) diz a frase dela, nunca «Tente de novo»
      if (eRecusa(erro) || codigo === 'dossie_original_mudou' || codigo === 'dossie_limite_de_geracoes') { estado.append(aviso(falhaDe(erro), 'erro')); return; }
      const bloco = no('div', undefined, 'dossie-falha');
      const detalhes = no('p', falhaDe(erro), 'small dossie-detalhes'); detalhes.hidden = true;
      bloco.append(aviso(t('Não foi possível montar o dossiê. Nada foi alterado. Tente de novo.'), 'erro'),
        no('div', undefined, 'dossie-acoes'));
      bloco.lastChild.append(botao(t('Tentar de novo'), 'secondary', () => pedir(erro?.rede ? tentativa : null)),
        link(t('Detalhes'), () => { detalhes.hidden = !detalhes.hidden; }));
      bloco.append(detalhes);
      estado.append(bloco);
    }

    async function pedir(repetir = null) {
      if (gerar.getAttribute('aria-disabled') === 'true') return;
      if (autor.conferir()) return;   // modo local: sem o nome o servidor recusa; a falta aparece no campo e nada vai ao servidor
      const requisicao = repetir?.rid || c.rid();   // a mesma tentativa devolve a mesma geração: «Tentar de novo» depois de uma queda de rede a repete
      tentativa = {rid: requisicao};
      gerar.setAttribute('aria-disabled', 'true'); gerar.setAttribute('aria-busy', 'true'); gerar.textContent = t('Montando o dossiê…');
      c.aoOcupar(true); estado.replaceChildren(); resultado.replaceChildren();
      try {
        const corpo = {caso, requisicao_id: requisicao, texto_id: texto.texto_id};
        if (autor.valor()) corpo.autor = autor.valor();
        const nova = await api('dossie-gerar-interno', corpo);
        const existente = c.geracoes.some(g => g.id === nova.id);
        if (!existente) c.geracoes.unshift(nova);
        resultado.append(cartaoDaGeracao(caso, nova, {completa: true}));
        if (existente) estado.append(aviso(t('Nada mudou desde o dossiê número {n}: esta é a geração que já existia.', {n: nova.numero}), 'info'));
        desenharLista(nova.id);
        c.aoMudar();
      } catch (erro) { mostrarFalha(erro); }
      finally { gerar.removeAttribute('aria-busy'); gerar.textContent = t('Gerar'); if (!semAfirmacoes && podeGerar) gerar.removeAttribute('aria-disabled'); c.aoOcupar(false); }
    }

    painel.append(aviso1, autor.elemento, no('div', undefined, 'dossie-acoes'), estado, resultado, anteriores);
    painel.children[2].append(gerar);
    return painel;
  }

  D.registrarVersao('interno', {rotulo: () => t('Interno'), para: () => t('Para editor e advogado: leva os pedidos de ajuste e as justificativas por inteiro.'), montar});
  D.cartaoDaGeracao = cartaoDaGeracao;
})();
