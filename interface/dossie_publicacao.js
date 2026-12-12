'use strict';
// Dossiê de verificação, a matéria como foi publicada (R-DOS-2; docs/design/componentes.md#dossie; contrato: CONTRATO_DOSSIE.md, D1(b)): «Registrar a publicação», o cartão da publicação
// (a que afirmação cada trecho publicado se liga, o que ficou fora, as correções) e «Registrar correção».
// Ganchos: `Dossie.botaoPublicacao({caso, textoId, titulo, aoMudar})` (a barra da nota do texto) e `Dossie.abrirPublicacao({caso, textoId, titulo, aoMudar})` (o diálogo).
// Regras: a tela guarda o texto que a pessoa colou e mostra o que o servidor ligou; ela não liga frase nenhuma. O Vlado não confere o texto com a página no ar, e a captura da página
// só se faz a pedido do jornalista. Nenhum gancho lança.
(() => {
  const D = window.Dossie;
  if (!D) return;
  const {t, no, botao, link, aviso, linhaDeHash, campoAutor, falhaDe, campo, entrada, area, lista, FUSOS, quandoDe, dataHoraCurta, plural, rid, pode} = D;
  const LIMITE_TEXTO = 50000, LIMITE_AUTORES = 10;
  const obrigatorio = c => c.erro(c.controle.value.trim() ? '' : t('Preencha este campo.'));

  // ---------- O cartão da publicação ----------
  function cartao(pub) {
    const caixa = no('div', undefined, 'dossie-publicacao');
    const titulo = no('p', undefined, 'dossie-pub-titulo'); titulo.append(no('strong', pub.titulo), ' · ', pub.veiculo);
    const endereco = no('a', pub.url); endereco.href = pub.url; endereco.target = '_blank'; endereco.rel = 'noopener noreferrer'; endereco.setAttribute('translate', 'no');
    caixa.append(titulo, no('p', t('Autores: {nomes}', {nomes: (pub.autores || []).join(', ')}), 'small'), endereco,
      no('p', t('Publicado em {quando}', {quando: quandoDe(pub.publicado_em)}), 'small'),
      no('p', t('Registrado por {quem} em {quando}', {quem: pub.registrada_por || '—', quando: dataHoraCurta(pub.registrada_em_utc)}), 'small'),
      linhaDeHash(t('SHA-256 do texto publicado'), pub.texto_sha256));
    if (pub.texto_da_mesa?.mudou_desde_o_registro) caixa.append(aviso(t('O texto da Mesa mudou depois do registro (agora na versão {atual}). O dossiê usa a versão {registrada}, a que foi publicada.', {atual: pub.texto_da_mesa.versao_atual, registrada: pub.versao_mesa})));
    const vinculos = pub.vinculos || [];
    caixa.append(no('h3', plural(vinculos.length, '{n} afirmação ligada ao trecho publicado', '{n} afirmações ligadas ao trecho publicado'), 'dossie-subtitulo'));
    const ul = no('ul', undefined, 'dossie-vinculos');
    for (const v of vinculos) {
      const alterada = v.estado === 'alterada';
      const li = no('li', undefined, `dossie-vinculo${alterada ? ' dossie-vinculo-alterada' : ''}`);
      li.append(no('strong', v.identificador, 'dossie-id'), ' ', no('span', alterada ? t('! Parecida: confira') : t('✓ Idêntica'), alterada ? 'dossie-estado-aviso' : 'dossie-estado-ok'),
        no('span', `«${v.trecho}»`, 'dossie-trecho'), no('span', t('parágrafo {n}', {n: v.paragrafo}), 'small dossie-nota'));
      ul.append(li);
    }
    caixa.append(ul);
    const fora = pub.fora_da_publicacao || [];
    if (fora.length) {
      caixa.append(no('h3', plural(fora.length, '{n} afirmação fora da publicação', '{n} afirmações fora da publicação'), 'dossie-subtitulo'),
        no('p', t('Estas afirmações não aparecem no texto publicado: saem do dossiê e ficam no caso.'), 'small dossie-nota'));
      const lf = no('ul', undefined, 'dossie-vinculos');
      for (const f of fora) { const li = no('li', undefined, 'dossie-vinculo'); li.append(no('strong', f.identificador, 'dossie-id'), no('span', `«${f.texto}»`, 'dossie-trecho')); lf.append(li); }
      caixa.append(lf);
    }
    const correcoes = pub.correcoes || [];
    if (correcoes.length) {
      caixa.append(no('h3', t('Correções publicadas'), 'dossie-subtitulo'));
      const lc = no('ul', undefined, 'dossie-vinculos');
      for (const c of correcoes) {
        const li = no('li', undefined, 'dossie-vinculo');
        li.append(no('strong', quandoDe(c.em)), no('span', c.o_que_mudou, 'dossie-trecho'),
          no('span', [c.afirmacoes?.length ? t('Afirmações: {ids}', {ids: c.afirmacoes.join(', ')}) : '', c.texto_sha256 ? t('com o texto corrigido') : t('sem texto corrigido'),
            t('por {quem}', {quem: c.registrada_por || '—'})].filter(Boolean).join(' · '), 'small dossie-nota'));
        lc.append(li);
      }
      caixa.append(lc);
    }
    caixa.append(no('p', t('O Vlado guarda o texto que você informou, com o hash tirado no registro: não o confere com a página no ar. A captura da página publicada só se faz a pedido do jornalista.'), 'small dossie-nota'));
    return caixa;
  }

  // ---------- Registrar a publicação ----------
  function formularioDeRegistro(ctx, {caso, textoId, titulo, aoPublicar}) {
    const f = {
      titulo: campo(t('Título da matéria'), entrada('text', 300)), veiculo: campo(t('Veículo'), entrada('text', 200)),
      autores: campo(t('Autores'), area(0, 3), t('Um por linha, até {n}.', {n: LIMITE_AUTORES})), url: campo(t('Endereço da matéria'), entrada('text', 500), t('Começa com https://')),
      data: campo(t('Data em que saiu'), entrada('date')), hora: campo(t('Hora em que saiu'), entrada('time')), fuso: campo(t('Fuso'), lista(FUSOS(), 'America/Sao_Paulo')),
      texto: campo(t('Texto publicado'), area(0, 10), t('Cole o texto final como saiu. Até {n} caracteres.', {n: '50.000'})),
    };
    f.titulo.controle.value = titulo || '';
    const autor = campoAutor();
    const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    const enviar = botao(t('Registrar a publicação'), '', () => registrar());
    const quando = no('div', undefined, 'dossie-duas'); quando.append(f.data.caixa, f.hora.caixa);
    const form = no('form', undefined, 'dossie-form');
    form.addEventListener('submit', evento => { evento.preventDefault(); registrar(); });
    form.append(no('p', t('O Vlado liga cada afirmação ao trecho do texto publicado. A que não aparecer nele sai do dossiê e fica no caso. O Vlado não confere o texto com a página no ar.'), 'small dossie-nota'),
      f.titulo.caixa, f.veiculo.caixa, f.autores.caixa, f.url.caixa, quando, f.fuso.caixa, f.texto.caixa, autor.elemento, estado,
      Object.assign(no('div', undefined, 'dossie-acoes'), {}));
    form.lastChild.append(enviar, botao(t('Cancelar'), 'secondary', () => ctx.fechar(false)));

    const validar = () => {
      const erros = [obrigatorio(f.titulo), obrigatorio(f.veiculo), obrigatorio(f.data), obrigatorio(f.hora)];
      const nomes = f.autores.controle.value.split('\n').map(n => n.trim()).filter(Boolean);
      erros.push(f.autores.erro(!nomes.length ? t('Preencha este campo.') : nomes.length > LIMITE_AUTORES ? t('Informe até {n} autores.', {n: LIMITE_AUTORES})
        : new Set(nomes).size !== nomes.length ? t('Há autores repetidos.') : ''));
      const endereco = f.url.controle.value.trim();
      erros.push(f.url.erro(!endereco ? t('Preencha este campo.') : /^https?:\/\/\S+$/.test(endereco) ? '' : t('Use um endereço que comece com http:// ou https://.')));
      const texto = f.texto.controle.value;
      erros.push(f.texto.erro(!texto.trim() ? t('Preencha este campo.') : texto.length > LIMITE_TEXTO ? t('O texto passa de {n} caracteres.', {n: '50.000'}) : ''));
      erros.push(autor.conferir());   // modo local: o nome é obrigatório (o servidor recusa sem ele)
      return {ok: !erros.some(Boolean), nomes};
    };
    let tentativa = null;
    async function registrar() {
      if (enviar.getAttribute('aria-disabled') === 'true') return;
      const {ok, nomes} = validar();
      if (!ok) { form.querySelector('[aria-invalid="true"]')?.focus?.(); return; }
      tentativa = tentativa || rid();
      enviar.setAttribute('aria-disabled', 'true'); enviar.setAttribute('aria-busy', 'true'); enviar.textContent = t('Registrando…'); estado.replaceChildren();
      try {
        const corpo = {caso, requisicao_id: tentativa, texto_id: textoId, titulo: f.titulo.controle.value.trim(), veiculo: f.veiculo.controle.value.trim(), autores: nomes,
          url: f.url.controle.value.trim(), publicado_em: {data: f.data.controle.value, hora: f.hora.controle.value, fuso: f.fuso.controle.value}, texto: f.texto.controle.value};
        if (autor.valor()) corpo.autor = autor.valor();
        const pub = await api('publicacao-registrar', corpo);
        aoPublicar(pub);
      } catch (erro) {
        if (!erro?.rede) tentativa = null;   // só a queda de rede repete a mesma tentativa; uma recusa do servidor é outra tentativa
        estado.replaceChildren(aviso(falhaDe(erro), 'erro'));
        enviar.removeAttribute('aria-disabled'); enviar.removeAttribute('aria-busy'); enviar.textContent = t('Registrar a publicação');
      }
    }
    return form;
  }

  // ---------- Registrar a correção ----------
  function formularioDeCorrecao(ctx, {caso, pub, aoCorrigir, voltar}) {
    const f = {
      data: campo(t('Data em que a correção saiu'), entrada('date')), hora: campo(t('Hora em que saiu'), entrada('time')), fuso: campo(t('Fuso'), lista(FUSOS(), pub.publicado_em?.fuso || 'America/Sao_Paulo')),
      mudou: campo(t('O que mudou'), area(1000, 3)),
      texto: campo(t('Texto corrigido (opcional)'), area(0, 8), t('Cole o texto corrigido se a matéria mudou. Em branco, só se registra o aviso da correção.')),
    };
    const atingidas = no('fieldset', undefined, 'dossie-versoes'); atingidas.append(no('legend', t('Afirmações atingidas (opcional)')));
    const caixas = [];
    for (const v of pub.vinculos || []) {
      const r = no('label', undefined, 'dossie-opcao'); const c = entrada('checkbox'); c.value = v.identificador; caixas.push(c);
      r.append(c, no('span', `${v.identificador} · «${v.trecho}»`, 'dossie-opcao-texto')); atingidas.append(r);
    }
    const autor = campoAutor();
    const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    const enviar = botao(t('Registrar correção'), '', () => corrigir());
    const quando = no('div', undefined, 'dossie-duas'); quando.append(f.data.caixa, f.hora.caixa);
    const form = no('form', undefined, 'dossie-form');
    form.addEventListener('submit', evento => { evento.preventDefault(); corrigir(); });
    form.append(f.mudou.caixa, quando, f.fuso.caixa, ...((pub.vinculos || []).length ? [atingidas] : []), f.texto.caixa, autor.elemento, estado, no('div', undefined, 'dossie-acoes'));
    form.lastChild.append(enviar, botao(t('Cancelar'), 'secondary', voltar));
    let atual = pub, tentativa = null;
    async function corrigir() {
      if (enviar.getAttribute('aria-disabled') === 'true') return;
      const erros = [obrigatorio(f.mudou), obrigatorio(f.data), obrigatorio(f.hora), f.texto.erro(f.texto.controle.value.length > LIMITE_TEXTO ? t('O texto passa de {n} caracteres.', {n: '50.000'}) : '')];
      erros.push(autor.conferir());   // modo local: o nome é obrigatório (o servidor recusa sem ele)
      if (erros.some(Boolean)) { form.querySelector('[aria-invalid="true"]')?.focus?.(); return; }
      tentativa = tentativa || rid();
      enviar.setAttribute('aria-disabled', 'true'); enviar.setAttribute('aria-busy', 'true'); enviar.textContent = t('Registrando…'); estado.replaceChildren();
      try {
        const corpo = {caso, requisicao_id: tentativa, id: atual.id, anterior_sha256: atual.sha256, em: {data: f.data.controle.value, hora: f.hora.controle.value, fuso: f.fuso.controle.value},
          o_que_mudou: f.mudou.controle.value.trim()};
        const ids = caixas.filter(c => c.checked).map(c => c.value); if (ids.length) corpo.afirmacoes = ids;
        if (f.texto.controle.value.trim()) corpo.texto = f.texto.controle.value;
        if (autor.valor()) corpo.autor = autor.valor();
        aoCorrigir(await api('publicacao-corrigir', corpo));
      } catch (erro) {
        if (!erro?.rede) tentativa = null;
        if (erro?.result?.codigo === 'registro_mudou') {
          // outra pessoa corrigiu antes: a tela recarrega a publicação (o `sha256` novo) e mantém o formulário preenchido
          try { atual = await api('publicacao-ver', {caso, id: atual.id}); } catch (_) { /* fica com o que tinha */ }
          estado.replaceChildren(aviso(t('A publicação mudou enquanto você escrevia. Recarregamos o registro; confira o que mudou e registre de novo. O seu formulário foi mantido.')));
        } else estado.replaceChildren(aviso(falhaDe(erro), 'erro'));
        enviar.removeAttribute('aria-disabled'); enviar.removeAttribute('aria-busy'); enviar.textContent = t('Registrar correção');
      }
    }
    return form;
  }

  // ---------- O diálogo ----------
  // `Dossie.abrirPublicacao({caso, textoId, titulo, aoMudar})`: sem publicação registrada, o formulário; com ela, o cartão e «Registrar correção».
  function abrirPublicacao({caso, textoId, titulo, aoMudar, gatilho} = {}) {
    caso = caso || window.contextoCaso?.();
    if (!caso || !textoId) return Promise.resolve(false);
    return D.dialogo(t('Publicação da matéria'), async ctx => {
      const corpo = ctx.corpo; let mudou = false;
      const avisarMudanca = () => { mudou = true; try { aoMudar?.(); } catch (_) { /* quem chamou que cuide */ } D.mudou(caso, textoId); };
      const fechar = botao(t('Fechar'), 'secondary', () => ctx.fechar(mudou));
      const mostrarCartao = (pub, destaque = '') => {
        const acoes = no('div', undefined, 'dossie-acoes');
        if (pode('publicacao-corrigir')) acoes.append(botao(t('Registrar correção'), '', () => corpo.replaceChildren(formularioDeCorrecao(ctx, {caso, pub, aoCorrigir: nova => { avisarMudanca(); mostrarCartao(nova, t('Correção registrada.')); }, voltar: () => mostrarCartao(pub)}))));
        acoes.append(fechar);
        corpo.replaceChildren(...(destaque ? [aviso(destaque, 'info')] : []), cartao(pub), acoes);
      };
      ctx.estado(t('Carregando a publicação…'));
      let existente = null;
      try { existente = ((await api('publicacao-listar', {caso})).publicacoes || []).find(p => p.texto_id === textoId) || null; } catch (erro) { ctx.estado(''); corpo.replaceChildren(aviso(falhaDe(erro), 'erro'), fechar); return; }
      if (existente) { try { existente = await api('publicacao-ver', {caso, id: existente.id}); } catch (erro) { ctx.estado(''); corpo.replaceChildren(aviso(falhaDe(erro), 'erro'), fechar); return; } }
      ctx.estado('');
      if (existente) { mostrarCartao(existente); return; }
      if (!pode('publicacao-registrar')) { corpo.replaceChildren(aviso(t('A publicação desta matéria ainda não foi registrada.'), 'info'), fechar); return; }
      corpo.replaceChildren(formularioDeRegistro(ctx, {caso, textoId, titulo, aoPublicar: pub => {
        avisarMudanca();
        const n = pub.alteradas || 0, fora = pub.afirmacoes_fora_da_publicacao || 0;
        const partes = [plural(pub.afirmacoes_ligadas || 0, 'Publicação registrada: {n} afirmação ligada ao trecho publicado.', 'Publicação registrada: {n} afirmações ligadas ao trecho publicado.')];
        if (n) partes.push(plural(n, '{n} é parecida, não idêntica: confira abaixo.', '{n} são parecidas, não idênticas: confira abaixo.'));
        if (fora) partes.push(plural(fora, '{n} ficou fora do texto publicado.', '{n} ficaram fora do texto publicado.'));
        mostrarCartao(pub, partes.join(' '));
      }}));
      corpo.querySelector('input,textarea')?.focus?.();
    }, {gatilho});
  }

  // ---------- A barra da nota do texto ----------
  // `await Dossie.botaoPublicacao({caso, textoId, titulo, aoMudar})`: «Registrar a publicação» (secundário) ou, com a publicação registrada, «Publicação registrada em 25/11» e «Ver publicação».
  async function botaoPublicacao({caso, textoId, titulo, aoMudar} = {}) {
    try {
      caso = caso || window.contextoCaso?.();
      if (!caso || !textoId || !pode('publicacao-listar')) return null;
      const barra = no('div', undefined, 'dossie-publicacao-barra');
      const desenhar = async () => {
        let existente = null;
        try { existente = ((await api('publicacao-listar', {caso})).publicacoes || []).find(p => p.texto_id === textoId) || null; }
        catch (erro) { barra.replaceChildren(aviso(falhaDe(erro), 'erro')); return; }
        const reabrir = gatilho => abrirPublicacao({caso, textoId, titulo, gatilho, aoMudar});   // quem muda dispara 'dossie-mudou', e a barra se redesenha por ele
        if (existente) {
          const b = botao(t('Ver publicação'), 'secondary', () => reabrir(b));
          barra.replaceChildren(no('span', t('Publicação registrada em {data}', {data: D.dataBr(existente.publicado_em.data).slice(0, 5)}), 'dossie-pub-resumo'), b);
          if (existente.texto_da_mesa?.mudou_desde_o_registro) barra.append(aviso(t('O texto da Mesa mudou depois do registro.'), 'info'));
        } else if (pode('publicacao-registrar')) {
          const b = botao(t('Registrar a publicação'), 'secondary', () => reabrir(b)); barra.replaceChildren(b);
        } else barra.replaceChildren(no('span', t('Publicação ainda não registrada.'), 'small dossie-nota'));
      };
      await desenhar();
      let vista = false;
      const ligada = () => (typeof barra.isConnected === 'boolean' ? barra.isConnected : document.body.contains(barra));
      const recarregar = evento => {
        if (ligada()) vista = true; else if (vista) { window.removeEventListener('dossie-mudou', recarregar); return; }   // a barra saiu da tela: o ouvinte sai com ela
        if (evento.detail?.textoId === textoId) desenhar();
      };
      window.addEventListener('dossie-mudou', recarregar);
      return barra;
    } catch (_) { return null; }
  }

  D.botaoPublicacao = botaoPublicacao;
  D.abrirPublicacao = abrirPublicacao;
})();
