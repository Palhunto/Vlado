'use strict';
// Sugestões da IA nos quadros (P45; componentes.md#sugestao-ia; contrato CONTRATO_QUADROS_ONDA4.md, seção 2). A IA sugere candidatos presos a uma
// evidência publicada; uma pessoa confirma, corrige ou descarta. Confirmar põe o item no quadro; conferir no original continua no achado.
// Este arquivo só monta o painel e as ações; mapa, linha do tempo e hipóteses (analise.js, quadros.js) decidem onde a sugestão aparece.
// Todo texto de fonte entra como nó de texto marcado translate="no". Nada aqui afirma que a sugestão foi conferida.
window.Quadros.sugestoes = (() => {
  const Q = window.Quadros, {t, dado, botao} = Q;
  const CAPACIDADE = {pessoa: 'mapa-entidade-criar', organizacao: 'mapa-entidade-criar', ligacao: 'mapa-relacao-criar',
    acontecimento: 'linha-tempo-criar', hipotese: 'hipoteses-criar'};
  const TIPO = {pessoa: 'Pessoa', organizacao: 'Organização', ligacao: 'Ligação', acontecimento: 'Acontecimento', hipotese: 'Hipótese'};
  const PODE_EDITAR = 'Só repórter e editor mudam os quadros.';
  const vazio = {sugestoes: [], abertas: [], descartadas: [], semCandidatos: [], erro: null};

  // Sem a lista de capacidades (servidor antigo, teste), a Mesa deixa o servidor decidir.
  const pode = sug => Q.capaz(CAPACIDADE[sug.tipo]);

  // Lista as sugestões de um quadro. Falha ou servidor sem a rota: o quadro abre como sempre, sem sugestões.
  // Quem decidiu cada item que nasceu de sugestão (decisao.item_id das confirmadas e corrigidas), por quadro: o painel do item mostra "Confirmado por …" (componentes.md#sugestao-ia).
  const origens = new Map();
  async function listar(casoId, quadro) {
    origens.set(quadro, new Map());
    try {
      const dados = await api('sugestoes-listar', {caso: casoId, quadro, incluir_decididas: true});
      const todas = dados.sugestoes || [];
      for (const s of todas) if (s.estado === 'confirmada' && s.decisao?.item_id) origens.get(quadro).set(s.decisao.item_id, s.decisao);
      // sem_candidatos (P98): uma entrada {rodada, em_utc, motivo} por rodada que não propôs nada, a mais recente primeiro; o campo some quando não há (rodada antiga, servidor antigo)
      const semCandidatos = Array.isArray(dados.sem_candidatos) ? dados.sem_candidatos.filter(x => x && typeof x === 'object') : [];
      return {sugestoes: todas, abertas: todas.filter(s => s.estado === 'aberta'), descartadas: todas.filter(s => s.estado === 'descartada'), semCandidatos, erro: null};
    } catch (erro) { return {...vazio, erro}; }
  }
  // "Confirmado por Ana Lima em 27/11, às 10h05, a partir de sugestão da IA" (14 muted); "Corrigido por" quando a pessoa mudou campos ao confirmar. Sem decisão registrada, nada.
  function nota(quadro, itemId) {
    const d = origens.get(quadro)?.get(itemId);
    if (!d) return null;
    const p = element('p', undefined, 'small sugestao-origem');
    p.append(`${t(d.acao === 'corrigir' ? 'Corrigido por' : 'Confirmado por')} `, dado('span', d.por || ''), ` ${t('em {dia}, às {hora}, a partir de sugestão da IA', {dia: dia(d.em_utc), hora: hora(d.em_utc)})}`);
    return p;
  }
  const contagemTexto = n => !n ? '' : t(n === 1 ? ', {n} sugestão da IA' : ', {n} sugestões da IA', {n});

  const requisicao = () => (globalThis.crypto?.randomUUID?.() || Array.from({length: 32}, () => Math.floor(Math.random() * 16).toString(16)).join('')).replace(/-/g, '');
  const dia = iso => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? '' : `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`; };
  const hora = iso => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? '' : `${d.getHours()}h${String(d.getMinutes()).padStart(2, '0')}`; };
  const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
  // AAAA, AAAA-MM ou AAAA-MM-DD, como o documento traz; a precisão vem do que foi escrito.
  function precisaoDe(valor) { const v = String(valor || ''); return v.length >= 10 ? 'dia' : v.length >= 7 ? 'mes' : 'ano'; }
  // O que a data diz de si: a precisão (dia, mês ou ano) e, junto, se é aproximada: a data parcial também pode ser aproximada, e o texto diz as duas coisas.
  function dataLegivel(data) {
    const [a, m, d] = String(data.valor).split('-'), p = precisaoDe(data.valor);
    const texto = p === 'dia' ? `${Number(d)} ${MESES[Number(m) - 1]} ${a}` : p === 'mes' ? `${MESES[Number(m) - 1]} ${a}` : a;
    const qual = p === 'dia' ? (data.aproximada ? t('data aproximada') : t('data exata')) : [p === 'mes' ? t('dia não informado') : t('mês e dia não informados'), ...(data.aproximada ? [t('data aproximada')] : [])].join(', ');
    return `${texto}, ${qual}`;
  }
  // Tipos de data como o servidor os rotula (linha-tempo-listar: tipos_data); a linha do tempo os entrega aqui ao carregar. Sem rótulo, o código.
  let rotulosData = {};
  const definirTipos = tipos => { rotulosData = tipos && typeof tipos === 'object' && !Array.isArray(tipos) ? tipos : {}; };
  // Só rótulo próprio e em texto: «constructor», «__proto__» e afins não saem do protótipo do objeto (R1 da Coruja).
  const rotuloData = codigo => { const c = String(codigo ?? ''); const r = Object.hasOwn(rotulosData, c) ? rotulosData[c] : null; return t(typeof r === 'string' && r ? r : c); };
  const datasDe = sug => (Array.isArray(sug.campos?.datas) ? sug.campos.datas : []).filter(d => d && d.valor);
  // Um acontecimento com período traz várias datas, cada uma com o seu tipo: «Início de vigência: 10 mar 2025, data exata; Fim de vigência: 2026, …». Uma só data fica como sempre.
  const datasTexto = sug => { const datas = datasDe(sug); return datas.length > 1 ? datas.map(d => `${rotuloData(d.tipo)}: ${dataLegivel(d)}`).join('; ') : datas.length ? dataLegivel(datas[0]) : ''; };
  // Lista das datas (do painel e, sem a primeira, do cartão da linha do tempo): o tipo, a data com a precisão, e a observação como dado.
  function listaDatas(sug, {pular = 0, rotulo = t('Datas do acontecimento')} = {}) {
    const datas = datasDe(sug).slice(pular); if (!datas.length) return null;
    const ul = element('ul', undefined, 'sugestao-datas'); ul.setAttribute('aria-label', rotulo);
    for (const d of datas) {
      const li = element('li'); li.append(element('span', `${rotuloData(d.tipo)}: `, 'sugestao-data-tipo'), element('span', dataLegivel(d)));
      if (d.observacao) li.append(' · ', dado('span', d.observacao, 'sugestao-data-observacao'));
      ul.append(li);
    }
    return ul;
  }

  // O vínculo no formato que Q.evidencia e Q.abrirOriginal já entendem: o salvo (campos) junto com o resolvido (evidencias).
  function vinculo(sug, i) {
    const salvo = sug.campos?.evidencias?.[i] || {}, ev = sug.evidencias?.[i] || {};
    return {referencia: ev.referencia || salvo.referencia, papel: salvo.papel, suporte: salvo.suporte, natureza: salvo.natureza, justificativa: salvo.justificativa || '',
      estado: ev.estado, erro: ev.erro, localizador: ev.localizador, suporte_so_da_ia: !!ev.revisao_ia && ev.conferencia_humana?.estado !== 'conferida_no_original' && salvo.suporte === ev.revisao_ia.suporte,
      evidencia: ev.estado === 'indisponivel' ? null : {documento: ev.documento, trecho: ev.trecho, localizador: ev.localizador}, revisao_ia: ev.revisao_ia, conferencia_humana: ev.conferencia_humana};
  }
  const nomeDa = (sug, ponta) => sug.pontas?.[ponta]?.nome || '';

  // O que a IA propõe, numa linha (painel, nome acessível, lista de descartadas).
  function proposta(sug, {datas = true} = {}) {
    const c = sug.campos || {};
    if (sug.tipo === 'pessoa' || sug.tipo === 'organizacao') return `${c.nome} · ${t(TIPO[sug.tipo]).toLowerCase()}`;
    if (sug.tipo === 'ligacao') return `${nomeDa(sug, 'origem')} — ${c.tipo} — ${nomeDa(sug, 'destino')}`;
    if (sug.tipo === 'acontecimento') return `${c.descricao}${datas && datasTexto(sug) ? ` · ${datasTexto(sug)}` : ''}`;
    return c.enunciado || '';
  }
  // Nome acessível: começa pela origem (P45).
  function rotuloAcessivel(sug) {
    const c = sug.campos || {};
    if (sug.tipo === 'pessoa' || sug.tipo === 'organizacao') return t('Sugestão da IA: {nome}, {tipo}', {nome: c.nome, tipo: t(TIPO[sug.tipo]).toLowerCase()});
    if (sug.tipo === 'ligacao') return t('Sugestão da IA: {a} — {tipo} — {b}', {a: nomeDa(sug, 'origem'), tipo: c.tipo, b: nomeDa(sug, 'destino')});
    if (sug.tipo === 'acontecimento') return t('Sugestão da IA: {descricao}, {data}', {descricao: c.descricao, data: datasTexto(sug)});
    return t('Sugestão da IA: {enunciado}', {enunciado: c.enunciado});
  }

  // Por que "Confirmar" está indisponível (componentes.md#sugestao-ia, tabela "Quando Confirmar fica indisponível").
  function razaoBloqueio(sug) {
    const ponta = ['origem', 'destino'].map(p => sug.pontas?.[p]).find(p => p && p.estado !== 'confirmada' && !p.item_id);
    switch (sug.bloqueio) {
      case 'historico_divergente': return t('O histórico das decisões desta sugestão está divergente. As ações ficam indisponíveis para ela até o registro ser conferido.');
      case 'ponta_ainda_sugestao': return t('Confirme antes {nome}, a outra ponta da ligação.', {nome: ponta?.nome || ''});
      case 'ponta_descartada': return t('{nome}, a outra ponta, está em Descartadas. Restaure-o ou troque a ponta em Corrigir.', {nome: ponta?.nome || ''});
      case 'achado_retirado': return t('A revisão da IA retirou este achado. Corrija com outra evidência ou descarte.');
      case 'versao_substituida': return t('Há uma versão mais nova deste achado. Corrija para ligar a nova versão.');
      case 'nao_sustentado': return t('A revisão da IA não sustentou esta evidência. Corrija com outra evidência ou descarte.');
      case 'ilegivel': return t('A revisão da IA não conseguiu ler esta evidência. Confira no original e corrija, ou descarte.');
      case 'evidencia_indisponivel': return t('A evidência não está mais disponível. Descarte ou corrija com outra.');
      default: return sug.bloqueio ? t('Não é possível confirmar esta sugestão agora.') : '';
    }
  }
  // Avisos do vínculo (componentes.md#avisos-vinculo): aviso em linha, nunca nas cores de erro.
  function avisos(sug) {
    const texto = {analise_sem_revisao: t('Esta análise não passou pela revisão de suporte. O vínculo começa em “não revisado”.'),
      achado_retirado: t('A revisão da IA retirou este achado: «{motivo}». Ele pode continuar ligado, com o suporte em “não revisado”: só sustenta o item se uma pessoa escolher.', {motivo: sug.achado?.motivo_destino || ''}),
      versao_substituida: t('Há uma versão mais nova deste achado.'),
      evidencia_indisponivel: t('A evidência não está mais disponível. O vínculo fica no registro, mas não abre o original.'),
      decisao_divergente: t('O histórico das decisões desta sugestão está divergente: o registro precisa ser conferido antes de decidir.')};
    return (sug.avisos || []).filter(codigo => texto[codigo]).map(codigo => {
      const aviso = element('p', undefined, 'notice sugestao-aviso'); aviso.setAttribute('role', 'status');
      aviso.append(codigo === 'achado_retirado' ? dado('span', texto[codigo]) : element('span', texto[codigo])); return aviso;
    });
  }

  function evidencias(casoId, sug) {
    const lista = element('div', undefined, 'sugestao-evidencias');
    (sug.evidencias || []).forEach((ev, i) => {
      const v = vinculo(sug, i), bloco = element('div', undefined, 'sugestao-evidencia');
      if (ev.estado === 'indisponivel') { bloco.append(element('p', t('A evidência não está mais disponível. O vínculo fica no registro, mas não abre o original.'), 'small')); lista.append(bloco); return; }
      const loc = ev.localizador?.legivel || '', nome = ev.documento?.nome || '';
      bloco.append(dado('blockquote', ev.trecho || t('Fonte visual: consulte o original.')));
      const linha = element('p', undefined, 'small sugestao-localizador');
      const abrir = botao(t('abrir o original'), 'link-botao'), retorno = element('p', '', 'small'); retorno.setAttribute('role', 'status');
      abrir.setAttribute('aria-label', `${t('Abrir o original')}: ${nome} · ${loc}`.trim());
      abrir.addEventListener('click', () => Q.abrirOriginal(casoId, v, abrir, retorno));
      linha.append(dado('span', `${nome ? nome + ', ' : ''}${loc} · `), abrir);
      bloco.append(linha, retorno);
      const ia = ev.revisao_ia || v.revisao_ia;
      if (ia) {
        const veredito = element('p', undefined, 'small sugestao-veredito');
        veredito.append(Q.seloIA(ia.suporte), ' ', element('span', t(Q.NATUREZA[ia.natureza] || ia.natureza || ''), 'sugestao-natureza'));
        bloco.append(veredito);
      }
      lista.append(bloco);
    });
    if (sug.achado?.destino === 'fora_do_briefing') {
      lista.append(element('p', t('Fora do briefing (sustentado): a revisão sustentou o achado, mas ele não entrou no briefing.'), 'small sugestao-nota'));
    }
    return lista;
  }

  // Painel da sugestão (componentes.md#painel-sugestao). ctx: {casoId, recarregar(item), anunciar(texto), corrigir(sug)?}.
  function painel(sug, ctx) {
    const raiz = element('section', undefined, 'sugestao-painel'); raiz.dataset.sugestao = sug.id; raiz.tabIndex = -1;
    // Com mais de uma data (período) o título fica na descrição e as datas vêm em lista, cada uma com o seu tipo; com uma só, a linha de sempre.
    const periodo = sug.tipo === 'acontecimento' && datasDe(sug).length > 1;
    const titulo = dado('h4', proposta(sug, {datas: !periodo}), 'sugestao-titulo'); titulo.id = `sugestao-${sug.id}`;
    raiz.setAttribute('aria-labelledby', titulo.id);
    raiz.append(element('p', t('Sugestão da IA'), 'sugestao-rubrica'), titulo, ...(periodo ? [listaDatas(sug)] : []), evidencias(ctx.casoId, sug));
    const a = sug.analise;
    if (a) {
      const origem = element('p', t('Da análise de {dia}, às {hora}', {dia: dia(a.em_utc), hora: hora(a.em_utc)}), 'small sugestao-origem');
      raiz.append(origem);
      if (a.pergunta) { const d = element('details', undefined, 'sugestao-pergunta'); d.append(element('summary', t('Ver a pergunta')), dado('p', a.pergunta, 'small')); raiz.append(d); }
    }
    raiz.append(...avisos(sug));
    const permitido = pode(sug), bloqueio = permitido ? razaoBloqueio(sug) : '';
    const erro = element('p', undefined, 'sugestao-erro'); erro.setAttribute('role', 'alert'); erro.hidden = true;
    // modo local: confirmar, corrigir e descartar levam o nome de quem decide (o servidor o guarda na decisão, e "Confirmado por" o mostra)
    const autorC = Q.formularios?.campoAutor?.() || null;
    const acoes = element('div', undefined, 'sugestao-acoes');
    const confirmar = botao(t('Confirmar'), ''), descartar = botao(t('Descartar')), corrigir = ctx.corrigir ? botao(t('Corrigir')) : null;
    const todos = [confirmar, corrigir, descartar].filter(Boolean);
    acoes.append(...todos);
    const travada = permitido && sug.bloqueio === 'historico_divergente';
    const razao = !permitido ? t(PODE_EDITAR) : bloqueio;
    if (razao) {
      const nota = element('p', razao, 'small sugestao-razao'); nota.id = `sugestao-razao-${sug.id}`;
      if (!permitido || travada) for (const b of todos) { b.disabled = true; b.setAttribute('aria-describedby', nota.id); }
      else { confirmar.disabled = true; confirmar.setAttribute('aria-describedby', nota.id); }
      raiz.append(erro, nota, ...(autorC ? [autorC] : []), acoes);
    } else raiz.append(erro, ...(autorC ? [autorC] : []), acoes);
    raiz.append(element('p', t('Confirmar põe a sugestão no quadro. A conferência no original continua no achado.'), 'small sugestao-pe'));

    // Ocupado: o botão escolhido no gerúndio, os outros desabilitados até a resposta (W11, regra 2). O erro fica no painel e a sugestão continua aberta.
    async function executar(botaoAtivo, rotuloOcupado, operacao, aoConcluir) {
      if (autorC && !autorC.conferir()) return;
      const rotulo = botaoAtivo.textContent;
      raiz.setAttribute('aria-busy', 'true'); erro.hidden = true; erro.textContent = '';
      for (const b of todos) b.disabled = true;
      botaoAtivo.textContent = rotuloOcupado;
      try {
        const resposta = await api(operacao, {caso: ctx.casoId, id: sug.id, requisicao_id: requisicao(), ...(autorC ? {autor: autorC.autor()} : {})});
        if (autorC) Q.autoria.lembrar(autorC.autor());
        await aoConcluir(resposta);
      } catch (falha) {
        raiz.removeAttribute('aria-busy'); botaoAtivo.textContent = rotulo;
        for (const b of todos) b.disabled = (!permitido) || travada || (b === confirmar && !!bloqueio);
        erro.textContent = `${t(operacao === 'sugestoes-confirmar' ? 'Não deu para confirmar:' : 'Não deu para descartar:')} ${falha.message}`; erro.hidden = false;
      }
    }
    confirmar.addEventListener('click', () => executar(confirmar, t('Confirmando…'), 'sugestoes-confirmar', async resposta => {
      const nome = sug.tipo === 'ligacao' ? t('a ligação') : (sug.campos?.nome || sug.campos?.descricao || sug.campos?.enunciado || '');
      await ctx.recarregar({item: resposta.item?.id || resposta.sugestao?.decisao?.item_id || null, proxima: null});
      ctx.anunciar(sug.tipo === 'ligacao' ? t('Sugestão confirmada: a ligação entrou no mapa.') : t('Sugestão confirmada: {nome} entrou no quadro.', {nome}));
    }));
    descartar.addEventListener('click', () => executar(descartar, t('Descartando…'), 'sugestoes-descartar', async () => {
      await ctx.recarregar({item: null, proxima: sug.id});
      ctx.anunciar(t('Sugestão descartada. Ela fica em Descartadas, com Restaurar.'));
    }));
    if (corrigir) corrigir.addEventListener('click', () => { if (autorC?.autor()) Q.autoria.lembrar(autorC.autor()); ctx.corrigir(sug); });
    return raiz;
  }

  // "Descartadas (n)": <details> fechado no pé do quadro. Restaurar devolve a sugestão como sugestão, nunca como item.
  function descartadas(lista, ctx) {
    if (!lista.length) return null;
    const caixa = element('details', undefined, 'sugestoes-descartadas');
    caixa.append(element('summary', t('Descartadas ({n})', {n: lista.length})));
    // o campo Autor (modo local) nasce quando a lista é aberta: fechada, nada escondido fica na tela
    let autorC = null;
    caixa.addEventListener('toggle', () => { if (caixa.open && !autorC) { autorC = Q.formularios?.campoAutor?.() || null; if (autorC) summaryAntes(autorC); } });
    const summaryAntes = c => caixa.querySelector('summary')?.after(c);
    const ul = element('ul', undefined, 'quadro-lista');
    for (const sug of lista) {
      const li = element('li', undefined, 'sugestao-descartada'); li.dataset.sugestao = sug.id;
      const texto = element('div', undefined, 'sugestao-descartada-texto');
      texto.append(dado('span', proposta(sug)));
      if (sug.descartada_antes) texto.append(element('span', t('já descartada em {dia}', {dia: dia(sug.descartada_antes.em_utc)}), 'small sugestao-nota'));
      const restaurar = botao(t('Restaurar')); restaurar.setAttribute('aria-label', `${t('Restaurar')}: ${proposta(sug)}`);
      if (!pode(sug)) restaurar.disabled = true;
      const erro = element('p', undefined, 'small sugestao-erro'); erro.setAttribute('role', 'alert'); erro.hidden = true;
      restaurar.addEventListener('click', async () => {
        if (autorC && !autorC.conferir()) return;
        restaurar.disabled = true; restaurar.textContent = t('Restaurando…'); erro.hidden = true;
        try {
          await api('sugestoes-restaurar', {caso: ctx.casoId, id: sug.id, requisicao_id: requisicao(), ...(autorC ? {autor: autorC.autor()} : {})});
          if (autorC) Q.autoria.lembrar(autorC.autor());
          await ctx.recarregar({item: null, proxima: sug.id});
          ctx.anunciar(t('Sugestão restaurada. Ela voltou a ser uma sugestão, não um item.'));
        } catch (falha) { restaurar.disabled = false; restaurar.textContent = t('Restaurar'); erro.textContent = `${t('Não deu para restaurar:')} ${falha.message}`; erro.hidden = false; }
      });
      li.append(texto, restaurar, erro); ul.append(li);
    }
    caixa.append(ul);
    return caixa;
  }
  const fonteCurta = sug => { const ev = sug.evidencias?.[0]; return ev && ev.estado !== 'indisponivel' ? `${ev.documento?.nome ? ev.documento.nome + ', ' : ''}${ev.localizador?.legivel || ''}` : t('Evidência indisponível'); };
  // A mesma sugestão numa lista de botões: é a leitura do quadro abaixo de 1024 px e o caminho pelo teclado em qualquer largura. `abrir(sug, botao)` mostra o painel.
  function secao(abertas, abrir, classe = '') {
    if (!abertas.length) return null;
    const caixa = element('section', undefined, `sugestoes-secao ${classe}`.trim());
    const titulo = element('h3', t('Sugestões da IA ({n})', {n: abertas.length}), 'sugestoes-titulo'); titulo.tabIndex = -1;
    caixa.append(titulo);
    const ul = element('ul', undefined, 'quadro-lista');
    for (const sug of abertas) {
      const li = element('li'), b = botao('', 'sugestao-abrir'); b.dataset.sugestao = sug.id; b.dataset.tipo = sug.tipo; b.setAttribute('aria-pressed', 'false');
      b.setAttribute('aria-label', rotuloAcessivel(sug));
      const selo = Q.seloSugestao(); selo.setAttribute('aria-hidden', 'true');
      b.append(selo, dado('span', proposta(sug), 'sugestao-texto'), dado('span', fonteCurta(sug), 'sugestao-fonte'));
      b.addEventListener('click', () => { for (const o of caixa.querySelectorAll('.sugestao-abrir')) o.setAttribute('aria-pressed', String(o === b)); abrir(sug, b); });
      li.append(b); ul.append(li);
    }
    caixa.append(ul);
    return caixa;
  }
  // Por que não há sugestões (P98): a síntese registra, por rodada, o motivo de não ter proposto nada. Só no estado vazio do quadro, e só quando o servidor mandou o campo.
  // O motivo do modelo é texto não confiável: entra como nó de texto (dado), nunca como HTML, sem link; os dois textos fixos do servidor ganham o inglês.
  const MOTIVOS_FIXOS = ['motivo não informado', 'motivo omitido: trazia CPF ou CNPJ'];
  // O servidor manda só a entrada da rodada publicada MAIS NOVA, e só se ela não propôs nada; a tela se defende também: some se houver sugestão, em qualquer estado
  // (aberta, descartada, confirmada, com o item depois tirado do quadro), de rodada igual ou mais nova que a da entrada (B1 da Coruja).
  const TETO_MOTIVO = 500;
  const numeroRodada = id => { const m = /^R(\d+)$/i.exec(String(id ?? '').trim()); return m ? Number(m[1]) : null; };
  const instante = iso => { const d = iso ? new Date(iso) : null; return d && !Number.isNaN(d.getTime()) ? d.getTime() : null; };
  // A sugestão é de rodada anterior à da entrada? Só então não desmente a linha. Sem como comparar (ids fora do padrão e sem data), conta como não anterior: a linha some.
  function anteriorA(sug, entrada) {
    const a = numeroRodada(sug.analise?.rodada), b = numeroRodada(entrada.rodada);
    if (a !== null && b !== null) return a < b;
    const x = instante(sug.analise?.em_utc), y = instante(entrada.em_utc);
    return x !== null && y !== null && x < y;
  }
  // Entrada malformada não vira linha: precisa ser objeto com rodada em texto curto, motivo em texto (ou ausente) e em_utc nulo ou data legível.
  const entradaValida = e => !!e && typeof e === 'object' && !Array.isArray(e) && typeof e.rodada === 'string' && e.rodada.trim() !== '' && e.rodada.trim().length <= 40
    && (e.motivo === undefined || e.motivo === null || typeof e.motivo === 'string') && (e.em_utc === undefined || e.em_utc === null || (typeof e.em_utc === 'string' && instante(e.em_utc) !== null));
  function semCandidatos(S) {
    const entrada = S?.semCandidatos?.[0];
    if (!entradaValida(entrada) || (S.sugestoes || []).some(s => !anteriorA(s, entrada))) return null;
    const rodada = entrada.rodada.trim(), tem = entrada.em_utc != null;
    let bruto = typeof entrada.motivo === 'string' ? entrada.motivo.trim() : '';
    const fixo = !bruto ? 'motivo não informado' : MOTIVOS_FIXOS.includes(bruto) ? bruto : null;
    // texto do modelo com teto na tela (por pontos de código, sem partir um par substituto); o resto fica no servidor
    const pontos = [...bruto]; if (pontos.length > TETO_MOTIVO) bruto = `${pontos.slice(0, TETO_MOTIVO).join('').trimEnd()}…`;
    const linha = element('p', undefined, 'small sugestoes-sem-candidatos');
    linha.append(element('span', tem ? t('A análise de {dia}, às {hora} (rodada {rodada}) não sugeriu nada.', {dia: dia(entrada.em_utc), hora: hora(entrada.em_utc), rodada}) : t('A análise não sugeriu nada.')),
      ' ', element('span', `${t('Motivo:')} `, 'sugestoes-motivo-rotulo'), fixo ? element('span', t(fixo)) : dado('span', bruto, 'sugestoes-motivo'));
    return linha;
  }
  // Anúncio para leitor de tela que sobrevive à recarga do quadro: um só elemento, fora dos painéis das abas.
  function anunciar(texto) {
    const area = document.getElementById('area-quadros'); if (!area) return;
    let no = document.getElementById('quadros-anuncio');
    if (!no) { no = element('p', '', 'sr-only'); no.id = 'quadros-anuncio'; no.setAttribute('role', 'status'); area.append(no); }
    no.textContent = ''; no.textContent = texto;
  }
  // Contexto de um quadro para o painel: recarrega a aba e leva o foco ao item novo (confirmar) ou à próxima sugestão (descartar e restaurar).
  function contexto(casoId, abaId, extra = {}) {
    return {casoId, anunciar, ...extra, async recarregar({item = null, proxima = null} = {}) {
      await Q.selecionar(abaId, true);
      const painelAba = document.getElementById(`quadros-${abaId}`); if (!painelAba) return;
      let alvo = null;
      if (item) alvo = painelAba.querySelector(`[data-entidade="${item}"],[data-relacao="${item}"],[data-item="${item}"]`);
      if (!alvo && proxima) alvo = painelAba.querySelector('.sugestao-abrir:not([data-sugestao="' + proxima + '"])');
      alvo ||= painelAba.querySelector('.sugestoes-titulo') || painelAba;
      if (!alvo.hasAttribute('tabindex') && !/^(BUTTON|A|INPUT)$/.test(alvo.tagName)) alvo.tabIndex = -1;
      alvo.focus?.();
    }};
  }
  return {nota, secao, fonteCurta, contexto, anunciar, listar, contagemTexto, painel, descartadas, proposta, rotuloAcessivel, vinculo, dataLegivel, listaDatas, definirTipos, semCandidatos, precisaoDe, pode, requisicao, TIPO};
})();
