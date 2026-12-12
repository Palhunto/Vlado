'use strict';
// Dossiê de verificação, a versão de entrega (R-DOS-7, R-DOS-11; docs/design/componentes.md#dossie; contrato: CONTRATO_DOSSIE.md, D5): «Para quem vai», o bloqueio com «Justificar», a linha por
// afirmação apoiada em documento de fonte protegida («Incluir o hash na entrega»), as tarjas («Revisar as tarjas»: desfazer com motivo, restaurar, marcar um termo) e a geração e o download.
// A entrega vai a quem não é da redação: só o dono e o editor a veem. A tela não decide o que é tarjado nem o que bloqueia: mostra o que `dossie-resumo` e `dossie-tarjas` devolvem.
// O hash de um documento de fonte protegida só entra na entrega se o editor marcar, por afirmação, e a imagem e o arquivo desse documento nunca vão.
(() => {
  const D = window.Dossie;
  if (!D) return;
  const {t, no, botao, link, aviso, campo, entrada, area, campoAutor, falhaDe, eRecusa, plural, rid, pode, hash8} = D;

  // "3 CPFs", "1 endereço": o que a tarja automática achou, por tipo
  function descrever(tipo, n) {
    switch (tipo) {
      case 'cpf': return plural(n, '{n} CPF', '{n} CPFs');
      case 'telefone': return plural(n, '{n} telefone', '{n} telefones');
      case 'email': return plural(n, '{n} e-mail', '{n} e-mails');
      case 'endereco': return plural(n, '{n} endereço', '{n} endereços');
      default: return `${n} ${tipo}`;
    }
  }
  const rotuloDoTipo = tipo => ({cpf: t('CPF'), telefone: t('Número de telefone'), email: t('E-mail'), endereco: t('Endereço com CEP')})[tipo] || tipo;
  const ondeDe = onde => (onde || []).map(x => (x === 'cabeçalho' ? t('cabeçalho') : x === 'anexos' ? t('anexos') : x)).join(', ');

  function resumoDasTarjas(tarjas) {
    const soma = {};
    for (const a of tarjas.automaticas || []) if (a.situacao === 'tarjada') soma[a.tipo] = (soma[a.tipo] || 0) + (a.ocorrencias || 0);
    const partes = Object.entries(soma).filter(([, n]) => n > 0).map(([tipo, n]) => descrever(tipo, n));
    const editor = (tarjas.do_editor || []).filter(x => x.situacao === 'tarjada').length;
    const semAchado = (tarjas.do_editor || []).filter(x => x.situacao === 'tarjada' && x.ocorrencias === 0).length;  // C5
    const linha = partes.length ? t('Tarjas automáticas: {lista}.', {lista: partes.join(', ')}) : t('Nenhuma tarja automática.');
    const comEditor = editor ? `${linha} ${plural(editor, 'Marcada por você: {n} termo.', 'Marcadas por você: {n} termos.')}` : linha;
    return semAchado ? `${comEditor} ${plural(semAchado, 'Atenção: {n} termo marcado não aparece no texto.', 'Atenção: {n} termos marcados não aparecem no texto.')}` : comEditor;
  }

  // ---------- A revisão das tarjas ----------
  function revisao({caso, textoId, autor, aoMudar}) {
    const caixa = no('section', undefined, 'dossie-revisao'); caixa.setAttribute('aria-label', t('Revisar as tarjas'));
    const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    let tarjas = null;
    const agir = async corpo => {
      estado.replaceChildren();
      // modo local: a tarja grava quem decidiu; sem o nome o servidor recusa, então nada sai e o campo «Seu nome» (no alto do painel) mostra a falta
      if (autor.conferir()) { estado.replaceChildren(aviso(t('Informe o seu nome.'), 'erro')); return false; }
      try {
        const base = {caso, requisicao_id: rid(), texto_id: textoId, ...corpo}; if (autor.valor()) base.autor = autor.valor();
        await api('dossie-tarja', base);
        tarjas = await api('dossie-tarjas', {caso, texto_id: textoId});
        desenhar(); aoMudar(tarjas);
        return true;
      } catch (erro) { estado.replaceChildren(aviso(falhaDe(erro), 'erro')); return false; }
    };
    // a linha de uma tarja, com o que se pode fazer com ela
    const linha = (rotulo, achado, detalhes, tarja, chave) => {
      const li = no('li', undefined, `dossie-tarja${tarja.situacao === 'revertida' ? ' dossie-tarja-desfeita' : ''}`);
      const cima = no('p', undefined, 'dossie-tarja-cima'); cima.append(no('strong', rotulo));
      if (achado) { const c = no('code', achado, 'dossie-hash'); c.setAttribute('translate', 'no'); cima.append(' ', c); }
      li.append(cima, no('p', detalhes, 'small dossie-nota'));
      const acoes = no('div', undefined, 'dossie-acoes');
      if (tarja.situacao === 'tarjada') {
        li.append(no('p', t('✓ Tarjada'), 'dossie-estado-ok'));
        const motivo = campo(t('Motivo de desfazer'), area(500, 2)); motivo.caixa.hidden = true;
        const confirmar = botao(t('Desfazer a tarja'), 'secondary', async () => { if (!motivo.controle.value.trim()) { motivo.erro(t('Diga o motivo.')); return; } await agir({acao: 'reverter', chave, motivo: motivo.controle.value.trim()}); });
        confirmar.hidden = true;
        acoes.append(botao(t('Desfazer…'), 'secondary', () => { motivo.caixa.hidden = false; confirmar.hidden = false; motivo.controle.focus?.(); }), confirmar);
        li.append(motivo.caixa, acoes);
      } else {
        li.append(no('p', t('! Desfeita por {quem}: {motivo}', {quem: tarja.decidida_por || tarja.por || '—', motivo: tarja.motivo || '—'}), 'dossie-estado-aviso'));
        acoes.append(botao(t('Voltar a tarjar'), 'secondary', () => agir({acao: 'restaurar', chave})));
        li.append(acoes);
      }
      return li;
    };
    const lista = no('div'), marcar = no('form', undefined, 'dossie-form');
    const termo = campo(t('Marcar um termo para tarjar'), entrada('text', 200), t('Um nome, apelido ou trecho que identifique alguém ({min} a {max} caracteres). Vale sem diferenciar maiúsculas.', {min: 3, max: 200}));
    const enviar = botao(t('Marcar'), 'secondary', () => marcarTermo());
    marcar.addEventListener('submit', e => { e.preventDefault(); marcarTermo(); });
    marcar.append(termo.caixa, Object.assign(no('div', undefined, 'dossie-acoes'), {}));
    marcar.lastChild.append(enviar);
    async function marcarTermo() {
      const valor = termo.controle.value.trim().replace(/\s+/g, ' ');
      if (termo.erro(valor.length < 3 || valor.length > 200 ? t('O termo tem de 3 a 200 caracteres.') : '')) return;
      if (await agir({acao: 'marcar', termo: valor})) termo.controle.value = '';
    }
    function desenhar() {
      lista.replaceChildren(no('p', t('Saem sozinhos só CPF, telefone, e-mail e endereço com CEP. O que mais identifica alguém, você marca aqui.'), 'small dossie-nota'));
      const ul = no('ul', undefined, 'dossie-vinculos');
      for (const a of tarjas.automaticas || []) ul.append(linha(rotuloDoTipo(a.tipo), a.exemplo, `${t('{n} vez(es)', {n: a.ocorrencias})} · ${ondeDe(a.onde)}`, a, a.chave));
      for (const e of tarjas.do_editor || []) {
        const vezes = typeof e.ocorrencias === 'number' ? `${t('{n} vez(es)', {n: e.ocorrencias})} · ` : '';
        const li = linha(t('Marcada por você'), e.termo, `${vezes}${t('por {quem}', {quem: e.por || '—'})}`, e, e.chave);
        // C5: o termo que não aparece no texto não tarjou nada; «✓ Tarjada» daria a entender que o nome saiu da entrega.
        if (e.situacao === 'tarjada' && e.ocorrencias === 0) li.querySelector('.dossie-estado-ok')?.replaceWith(no('p', t('! Não aparece no texto do dossiê: nada foi tarjado com este termo. Se o nome está escrito de outro jeito no texto (abreviado, com outra grafia), marque também esse jeito.'), 'dossie-estado-aviso'));
        ul.append(li);
      }
      if (!ul.children.length) lista.append(no('p', t('Nada para tarjar neste texto, além do que você marcar.'), 'small'));
      else lista.append(ul);
    }
    return {caixa, abrir: async () => {
      if (!tarjas) { try { tarjas = await api('dossie-tarjas', {caso, texto_id: textoId}); } catch (erro) { caixa.replaceChildren(aviso(falhaDe(erro), 'erro')); return; } }
      desenhar(); caixa.replaceChildren(lista, marcar, estado);
    }};
  }

  // ---------- O painel da versão ----------
  async function montar(c) {
    const {caso, texto} = c;
    const painel = no('div', undefined, 'dossie-entrega');
    const bloqueios = texto.bloqueios_da_entrega || [], apoiadas = texto.apoiadas_em_fonte_protegida || [];
    const podeGerar = c.pode('dossie-gerar-entrega');
    const autor = campoAutor();
    const avisos = no('div', undefined, 'dossie-avisos');
    const motivos = [];
    if (!texto.publicacao_registrada) motivos.push(t('Registre a publicação para gerar a versão de entrega.'));
    else if (!(texto.resumo?.afirmacoes > 0)) motivos.push(t('O texto ainda não tem afirmações a conferir.'));
    for (const m of motivos) avisos.append(aviso(m, 'atencao'));
    // As duas listas da entrega (o bloqueio e a fonte protegida) mostram `trecho_na_entrega`, o trecho como sai tarjado. Se as tarjas mudam aqui mesmo (o editor marca um
    // termo ou desfaz uma tarja), o servidor relê o resumo e as duas listas se redesenham: a tela continua mostrando exatamente o que o PDF traria.
    const blocoBloqueios = no('div', undefined, 'dossie-bloqueios');
    const desenharBloqueios = () => {
      const lista = texto.bloqueios_da_entrega || [];
      blocoBloqueios.replaceChildren();
      if (!(texto.publicacao_registrada && lista.length)) return;
      blocoBloqueios.append(aviso(plural(lista.length, '{n} afirmação sem suporte e sem justificativa impede a entrega.', '{n} afirmações sem suporte e sem justificativa impedem a entrega.')));
      const ul = no('ul', undefined, 'dossie-vinculos');
      for (const b of lista) {
        const li = no('li', undefined, 'dossie-vinculo'); li.append(no('strong', b.identificador, 'dossie-id'), no('span', `«${b.trecho_na_entrega}»`, 'dossie-trecho'));
        li.append(botao(t('Justificar'), 'secondary', () => {
          window.dispatchEvent(new CustomEvent('dossie-ir-afirmacao', {detail: {caso, textoId: texto.texto_id, identificador: b.identificador, justificar: true}}));
          c.fechar(false);
        }));
        ul.append(li);
      }
      blocoBloqueios.append(ul);
    };
    avisos.append(blocoBloqueios);
    desenharBloqueios();
    const bloqueada = motivos.length > 0 || bloqueios.length > 0 || !podeGerar;   // as tarjas não mudam quem bloqueia a entrega
    if (!podeGerar) avisos.append(aviso(t('Gerar a versão de entrega é do dono e do editor.'), 'info'));

    // para quem vai (obrigatório)
    const quem = campo(t('Para quem vai'), entrada('text', 200), t('Obrigatório. Fica registrado na entrega e no PDF.'));
    // fonte protegida: uma linha por afirmação, hash desmarcado
    const caixaProtegida = no('fieldset', undefined, 'dossie-versoes'); caixaProtegida.append(no('legend', t('Fonte protegida')));
    const marcas = [], listaProtegida = no('div', undefined, 'dossie-protegida-lista');
    const desenharProtegida = () => {
      const marcadas = new Set(marcas.filter(x => x.checked).map(x => x.value));   // a escolha do hash, por afirmação, sobrevive ao redesenho
      marcas.length = 0; listaProtegida.replaceChildren();
      for (const a of texto.apoiadas_em_fonte_protegida || []) {
        const r = no('label', undefined, 'dossie-opcao'); const x = entrada('checkbox'); x.value = a.identificador; x.checked = marcadas.has(a.identificador); marcas.push(x);
        const t2 = no('span', undefined, 'dossie-opcao-texto'); t2.append(no('span', `${a.identificador} · «${a.trecho_na_entrega}»`), no('span', t('Incluir o hash na entrega'), 'small'));
        r.append(x, t2); listaProtegida.append(r);
      }
    };
    if (apoiadas.length) {
      caixaProtegida.append(no('p', t('Estas afirmações se apoiam em documento de fonte protegida. A imagem e o arquivo desse documento nunca vão. O hash só vai se você marcar.'), 'small dossie-nota'), listaProtegida);
      desenharProtegida();
    }
    // tarjas
    const tarjasLinha = no('p', undefined, 'dossie-tarjas-resumo'); const tarjasCaixa = no('div', undefined, 'dossie-tarjas'), estadoDasTarjas = no('div', undefined, 'dossie-estado-tarjas');
    let revisaoAberta = false;
    if (pode('dossie-tarjas')) {
      const aoMudar = async tarjas => {
        tarjasLinha.textContent = resumoDasTarjas(tarjas);
        try {
          const novo = (await D.resumo(caso, texto.texto_id)).textos?.[0];
          if (novo) { texto.bloqueios_da_entrega = novo.bloqueios_da_entrega; texto.apoiadas_em_fonte_protegida = novo.apoiadas_em_fonte_protegida; desenharBloqueios(); desenharProtegida(); }
        } catch (erro) { estadoDasTarjas.replaceChildren(aviso(falhaDe(erro), 'erro')); }
      };
      const rev = revisao({caso, textoId: texto.texto_id, autor, aoMudar});
      const botaoRevisar = botao(t('Revisar as tarjas'), 'secondary', async () => {
        revisaoAberta = !revisaoAberta; botaoRevisar.setAttribute('aria-expanded', String(revisaoAberta));
        if (revisaoAberta) { tarjasCaixa.append(rev.caixa); await rev.abrir(); } else rev.caixa.remove();
      });
      botaoRevisar.setAttribute('aria-expanded', 'false');
      try { tarjasLinha.textContent = resumoDasTarjas(await api('dossie-tarjas', {caso, texto_id: texto.texto_id})); } catch (erro) { tarjasLinha.replaceChildren(aviso(falhaDe(erro), 'erro')); }
      tarjasCaixa.prepend(tarjasLinha, botaoRevisar); tarjasCaixa.append(estadoDasTarjas);
    }
    // os originais
    const originais = entrada('checkbox'); const linhaOriginais = no('label', undefined, 'dossie-opcao');
    linhaOriginais.append(originais, (() => { const s = no('span', undefined, 'dossie-opcao-texto'); s.append(no('span', t('Incluir os arquivos originais')),
      no('span', t('As tarjas valem para o texto do dossiê, não para dentro dos arquivos. Sem eles, o hash de cada documento segue no dossiê para a pessoa conferir o arquivo que recebeu.'), 'small')); return s; })());

    const gerar = botao(t('Gerar'), '', () => pedir());
    const acoesDeGerar = no('div', undefined, 'dossie-acoes'); acoesDeGerar.append(gerar);
    const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    const resultado = no('ul', undefined, 'dossie-geracoes dossie-geracoes-nova'), anteriores = no('div', undefined, 'dossie-anteriores');
    if (bloqueada) gerar.setAttribute('aria-disabled', 'true');
    const desenharLista = (exceto = null) => {
      anteriores.replaceChildren();
      const lista = c.geracoes.filter(g => g.id !== exceto); if (!lista.length) return;
      const ul = no('ul', undefined, 'dossie-geracoes'); for (const g of lista) ul.append(D.cartaoDaGeracao(caso, g));
      anteriores.append(no('h3', t('Entregas deste texto'), 'dossie-subtitulo'), ul);
    };
    desenharLista();
    let tentativa = null;
    async function pedir(repetir = null) {
      if (gerar.getAttribute('aria-disabled') === 'true') return;
      const semNome = autor.conferir();   // modo local: o nome é obrigatório (o servidor recusa sem ele); a falta aparece no campo
      if (quem.erro(quem.controle.value.trim() ? '' : t('Preencha este campo.'))) { if (!semNome) quem.controle.focus?.(); return; }
      if (semNome) return;
      const requisicao = repetir?.rid || rid(); tentativa = {rid: requisicao};
      gerar.setAttribute('aria-disabled', 'true'); gerar.setAttribute('aria-busy', 'true'); gerar.textContent = t('Montando o dossiê…');
      c.aoOcupar(true); estado.replaceChildren(); resultado.replaceChildren();
      try {
        const corpo = {caso, requisicao_id: requisicao, texto_id: texto.texto_id, destinatario: quem.controle.value.trim()};
        const hashes = marcas.filter(x => x.checked).map(x => x.value); if (hashes.length) corpo.hash_de_fonte_protegida = hashes;
        if (originais.checked) corpo.incluir_originais = true;
        if (autor.valor()) corpo.autor = autor.valor();
        const nova = await api('dossie-gerar-entrega', corpo);
        const existente = c.geracoes.some(g => g.id === nova.id);
        if (!existente) c.geracoes.unshift(nova);
        resultado.append(D.cartaoDaGeracao(caso, nova, {completa: true}));
        if (existente) estado.append(aviso(t('Nada mudou desde a entrega número {n} para esta pessoa: esta é a geração que já existia.', {n: nova.numero}), 'info'));
        desenharLista(nova.id); c.aoMudar();
      } catch (erro) {
        estado.replaceChildren();
        const codigo = erro?.result?.codigo;
        // a recusa por um dado do pedido diz a frase dela (repetir dá a mesma recusa); «Tente de novo» só para a falha interna e a queda de rede
        if (!erro?.rede && !eRecusa(erro) && !['dossie_original_mudou', 'dossie_limite_de_geracoes', 'dossie_entrega_nao_gerada', 'dossie_destinatario_invalido'].includes(codigo)) {
          const bloco = no('div', undefined, 'dossie-falha'), detalhes = no('p', falhaDe(erro), 'small dossie-detalhes'); detalhes.hidden = true;
          bloco.append(aviso(t('Não foi possível montar o dossiê. Nada foi alterado. Tente de novo.'), 'erro'), Object.assign(no('div', undefined, 'dossie-acoes'), {}));
          bloco.lastChild.append(botao(t('Tentar de novo'), 'secondary', () => pedir(null)), link(t('Detalhes'), () => { detalhes.hidden = !detalhes.hidden; })); bloco.append(detalhes); estado.append(bloco);
        } else if (erro?.rede) {
          const bloco = no('div', undefined, 'dossie-falha'); bloco.append(aviso(t('Não foi possível montar o dossiê. Nada foi alterado. Tente de novo.'), 'erro'), Object.assign(no('div', undefined, 'dossie-acoes'), {}));
          bloco.lastChild.append(botao(t('Tentar de novo'), 'secondary', () => pedir(tentativa))); estado.append(bloco);
        } else estado.append(aviso(falhaDe(erro), 'erro'));
      } finally { gerar.removeAttribute('aria-busy'); gerar.textContent = t('Gerar'); if (!bloqueada) gerar.removeAttribute('aria-disabled'); c.aoOcupar(false); }
    }
    painel.append(avisos);
    if (!podeGerar) { painel.append(anteriores); return painel; }
    painel.append(autor.elemento, quem.caixa, ...(apoiadas.length ? [caixaProtegida] : []), tarjasCaixa, linhaOriginais, acoesDeGerar, estado, resultado, anteriores);
    return painel;
  }

  D.registrarVersao('entrega', {rotulo: () => t('Para entrega'), para: () => t('Para quem não é da redação (notificante, juízo ou terceiros): leva as tarjas e o anexo E, e nunca a imagem do original.'), montar});
})();
