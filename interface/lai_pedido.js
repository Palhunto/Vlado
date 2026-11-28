'use strict';
// Pedido via LAI, parte 2: o pedido aberto e a linha do tempo (docs/design/componentes.md#lai-linha-do-tempo, #lai-avisos, #lai-dias-sem-expediente; R-LAI-3 e R-LAI-10).
// Lê lai-detalhe e mostra o que o servidor devolve: o próximo prazo com a segunda data, os avisos, a linha do tempo (o registrado e o calculado, com "Como foi contado"),
// o perfil e os dias sem expediente. Nada é calculado aqui: cada data vem com a norma ao lado, e o prazo vencido tem uma forma só ("venceu em {data} sem {resposta|decisão} registrada").
window.LaiPedido = (() => {
  const L = window.Lai, {t, no, aviso, link, botao, diaSemana, dataBr, horaBr} = L;

  // P45 aplicada aos prazos: num pedido com prazos que a pessoa informou (perfil conferido: false, informado_por), TODA data calculada leva a marca "não conferidos pelo Vlado": no cartão do
  // próximo prazo, na linha do tempo, nos avisos e em "Como foi contado". Nada sem conferência aparece como conferido.
  const MARCA = 'Pelos prazos que {nome} informou, não conferidos pelo Vlado.';
  const marcaDe = pedido => pedido?.perfil?.informado_por ? t('(' + MARCA + ')', {nome: pedido.perfil.informado_por}) : '';
  const comMarca = (texto, marca) => marca && !String(texto).includes(marca) ? `${texto} ${marca}` : texto;
  const linhaDaMarca = marca => marca ? no('p', marca, 'small lai-marca-informado') : null;

  // ---------- Textos por código do servidor (o código nunca vai à tela) ----------
  const SITUACAO = {aguardando_resposta: 'Aguardando resposta', pendente: 'Pendente', suspenso: 'Suspenso', em_recurso: 'Em recurso', respondido: 'Respondido', encerrado: 'Encerrado',
    sem_calculo: 'Sem cálculo', ilegivel: 'Ilegível', sem_data: 'Sem data'};
  const RESPOSTA = {concedida: 'Concedida', parcial: 'Parcial', negada: 'Negada', nao_possui: 'Não possui a informação', reencaminhada: 'Reencaminhada'};
  const MOTIVO = {sigilo: 'Sigilo', pedido_generico: 'Pedido genérico', desproporcional: 'Desproporcional', trabalho_adicional: 'Trabalho adicional', dado_pessoal: 'Dado pessoal', outro: 'Outro'};
  const TIPO_DE_DIA = {feriado_estadual: 'Feriado estadual', feriado_municipal: 'Feriado municipal', ponto_facultativo: 'Ponto facultativo', expediente_encerrado_cedo: 'Expediente encerrado mais cedo', outro: 'Outro'};
  const RESULTADO = {provido: 'Provido', parcial: 'Parcialmente provido', negado: 'Negado', infrutifera: 'Infrutífera', nao_conhecido: 'Não conhecido'};
  const TITULO = {protocolo: 'Protocolo registrado', prorrogacao: 'Prorrogação comunicada', resposta: 'Resposta recebida', reclamacao: 'Reclamação apresentada', recurso: 'Recurso apresentado',
    decisao: 'Decisão recebida', reencaminhamento: 'Reencaminhado', cumprimento: 'Cumprimento', suspensao: 'Suspensão de prazo', ciencia: 'Ciência registrada', dia_sem_expediente: 'Dia sem expediente confirmado',
    dia_com_expediente: 'Dia com expediente confirmado', dia_sem_expediente_retirado: 'Confirmação retirada', correcao: 'Correção'};
  const CAMPO_CORRIGIDO = {hora: 'Hora', data: 'Data', fuso: 'Fuso', orgao: 'Órgão', numero: 'Número', ciencia_em: 'Ciência', comunicada_em: 'Comunicação', apresentada_em: 'Data', apresentado_em: 'Data',
    recebido_em: 'Recebimento', em: 'Data', inicio: 'Início', fim: 'Fim', resposta: 'Tipo da resposta', motivo: 'Motivo alegado', resultado: 'Resultado', novo_orgao: 'Novo órgão', entregue: 'Entregue', justificativa: 'Justificativa'};
  const ICONE = {protocolo: 'evento-pedido', recurso: 'evento-pedido', reclamacao: 'evento-pedido', resposta: 'documento', decisao: 'documento'};

  // A hora em que o registro foi gravado (UTC no servidor), no horário de Brasília: só exibição
  const gravadoEm = iso => {
    try {
      const partes = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {timeZone: 'America/Sao_Paulo', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'})
        .formatToParts(new Date(iso)).map(p => [p.type, p.value]));
      return `${partes.day}/${partes.month}/${partes.year} ${L.ingles() ? 'at' : 'às'} ${L.ingles() ? `${partes.hour}:${partes.minute}` : `${partes.hour}h${partes.minute}`}`;
    } catch (_) { return ''; }
  };
  const quandoCompleto = (data, hora, fuso) => !data ? '' : `${diaSemana(data)}${hora ? `, ${L.dataHoraFuso(data, hora, fuso).replace(/^[^,]*, /, '')}` : ''}`;
  const sim = v => v === true ? t('Sim') : v === false ? t('Não') : '';

  // O nome da instância vem do perfil, nunca escrito pela tela ("1ª instância", "CGU")
  const nomeDaInstancia = (id, perfil) => id === 'reclamacao' ? t('Reclamação por omissão') : (perfil?.instancias || []).find(i => i.id === id)?.nome || id || '';

  // ---------- A linha do tempo ----------
  function descreverEvento(ev, ctx) {
    // o registro substituído fica inteiro, como foi dado; os outros valem pelo que a correção deixou (dados_efetivos)
    const d = (ev.substituido_por ? ev.dados : ev.dados_efetivos || ev.dados) || {}, linhas = [];
    let titulo = t(TITULO[ev.tipo] || ev.tipo), quando = '';
    switch (ev.tipo) {
      case 'protocolo': quando = quandoCompleto(d.data, d.hora, d.fuso); break;
      case 'prorrogacao': quando = quandoCompleto(d.comunicada_em); linhas.push(`${t('Veio justificativa?')} ${sim(d.justificativa)}`); break;
      case 'resposta': titulo = `${titulo} · ${t(RESPOSTA[d.resposta] || d.resposta || '')}`; if (d.motivo) linhas.push(`${t('Motivo alegado')}: ${t(MOTIVO[d.motivo] || d.motivo)}`);
        if (d.ciencia_em) linhas.push(`${t('Ciência')}: ${diaSemana(d.ciencia_em)}`); break;
      case 'reclamacao': quando = quandoCompleto(d.apresentada_em, d.hora, d.fuso); break;
      case 'recurso': titulo = `${titulo} · ${nomeDaInstancia(d.instancia, ctx.perfil)}`; quando = quandoCompleto(d.apresentado_em, d.hora, d.fuso); break;
      case 'decisao': titulo = `${titulo} · ${nomeDaInstancia(d.instancia || d.reclamacao && 'reclamacao', ctx.perfil)}`; if (d.resultado) linhas.push(t(RESULTADO[d.resultado] || d.resultado));
        if (d.ciencia_em) linhas.push(`${t('Ciência')}: ${diaSemana(d.ciencia_em)}`); break;
      case 'reencaminhamento': titulo = t('Reencaminhado a {orgao} em {data}', {orgao: d.novo_orgao || '', data: dataBr(d.recebido_em)}); break;
      case 'cumprimento': quando = quandoCompleto(d.em); if (d.entregue) linhas.push(String(d.entregue)); break;
      case 'suspensao': quando = d.fim ? `${diaSemana(d.inicio)} → ${diaSemana(d.fim)}` : diaSemana(d.inicio); if (d.fonte) linhas.push(`${d.fonte.norma || ''}${d.fonte.artigo ? `, ${d.fonte.artigo}` : ''}`); break;
      case 'ciencia': quando = quandoCompleto(d.ciencia_em); break;
      case 'dia_sem_expediente': quando = quandoCompleto(d.data); linhas.push(t(TIPO_DE_DIA[d.tipo_de_dia] || d.tipo_de_dia || '') + (d.hora ? ` · ${horaBr(d.hora)}` : '')); if (d.fonte) linhas.push(String(d.fonte.texto || d.fonte)); break;
      case 'dia_com_expediente': quando = quandoCompleto(d.data); break;
      case 'correcao': {
        // o que mudou ("Hora: 20h10 → 18h10") e o motivo; o registro original segue onde estava, inteiro
        const mostra = (k, valor) => valor === undefined || valor === null || valor === '' ? t('(vazio)') : /hora$/.test(k) ? horaBr(valor) : /(^data$|_em$)/.test(k) ? dataBr(valor) : String(valor);
        for (const m of ev.mudancas || []) linhas.push(`${t(CAMPO_CORRIGIDO[m.campo] || m.campo)}: ${mostra(m.campo, m.de)} → ${mostra(m.campo, m.para)}`);
        linhas.push(`${t('Motivo da correção')}: ${ev.dados?.motivo || ''}`); break;
      }
      default: break;
    }
    if (ev.observacao) linhas.push(ev.observacao);
    return {titulo, quando, linhas};
  }
  function linhaRegistrada(ev, ctx) {
    const li = no('li', undefined, 'lai-evento'); li.dataset.sequencia = ev.sequencia; li.dataset.tipo = ev.tipo;
    const d = descreverEvento(ev, ctx);
    const marco = no('span', undefined, 'lai-marco lai-marco-cheio'); marco.setAttribute('aria-hidden', 'true'); marco.dataset.icone = ICONE[ev.tipo] || 'data';
    const corpo = no('div', undefined, 'lai-evento-corpo');
    corpo.append(no('h4', d.titulo, 'lai-evento-titulo'));
    if (d.quando) corpo.append(no('p', d.quando));
    for (const l of d.linhas) corpo.append(no('p', l, 'small'));
    corpo.append(no('p', `${t('Registrado por {nome} em {quando}', {nome: ev.registrado_por || '', quando: gravadoEm(ev.registrado_em_utc)})}`, 'small lai-quem'));
    if (ev.tipo === 'protocolo' && !(ev.dados_efetivos || ev.dados).numero) corpo.append(no('p', t('sem número registrado'), 'small'));
    if (ev.substituido_por) {
      const s = no('p', undefined, 'small lai-substituido'); s.append(t('Substituído pela correção de {quando}, de {nome}', {quando: gravadoEm(ev.substituido_por.em_utc), nome: ev.substituido_por.autor}), ' ',
        link(t('Ver a correção'), () => { const alvo = document.querySelector(`.lai-evento[data-sequencia="${ev.substituido_por.sequencia}"]`); if (alvo) { alvo.tabIndex = -1; alvo.focus(); } })); corpo.append(s);
    }
    if (ev.retirado_por) corpo.append(no('p', t('Retirado por {nome}', {nome: ev.retirado_por.autor || ev.retirado_por}), 'small'));
    li.append(marco, corpo); ctx.aoLinhaRegistrada?.(li, ev, corpo);
    return li;
  }

  // O estado de um prazo calculado em sinal e palavra (nunca só cor). O vencido segue a forma única da regra 3.
  const NOME_DA_ETAPA = {resposta: 'resposta', reclamacao: 'reclamação'};
  function estadoDoPrazo(p) {
    if (p.situacao === 'a_abrir' && p.abre) return {tipo: 'neutro', texto: t('abre em {data}', {data: diaSemana(p.abre)})};   // a janela ainda não abriu: a data de abertura, não a contagem até o fim
    const dias = p.dias, etapa = t(p.etapa === 'resposta' ? 'resposta' : p.etapa === 'reclamacao' ? 'reclamação' : 'decisão');
    switch (p.estado) {
      case 'futuro': case 'aberta': return {tipo: 'neutro', texto: dias === undefined || dias === null ? '' : dias === 1 ? t('falta 1 dia') : t('faltam {n} dias', {n: dias})};
      case 'ate_5_dias': return {tipo: 'aviso', texto: dias === 0 ? t('! vence hoje') : dias === 1 ? t('! vence amanhã') : t('! faltam {n} dias', {n: dias})};
      case 'vencido_sem_registro': return {tipo: 'erro', texto: t('O prazo de {etapa}, previsto em {norma}, venceu em {data} sem {registro} registrada.', {etapa: p.nome ? etapa : etapa, norma: p.norma, data: dataBr(p.fecha || p.data),
        registro: p.etapa === 'resposta' ? t('resposta') : t('decisão')})};
      case 'atendido': return {tipo: 'ok', texto: t('✓ Registrada')};
      case 'pendente': case 'pendente_de_data_de_ciencia': return {tipo: 'neutro', texto: t('○ Pendente da data de ciência')};
      case 'a_abrir': return {tipo: 'neutro', texto: p.abre ? t('abre em {data}', {data: diaSemana(p.abre)}) : t('ainda não abriu')};
      case 'alegado': return {tipo: 'neutro', texto: t('Prazo alegado pelo órgão')};
      case 'prazo_suspenso': return {tipo: 'neutro', texto: t('Prazo suspenso: sem data até o fim da suspensão')};
      case 'sem_data': case 'sem_data_calculavel': case 'prazo_sem_data': return {tipo: 'neutro', texto: p.texto || t('sem data')};
      case 'cancelada': return {tipo: 'neutro', texto: t('Cancelada')};
      default: return {tipo: 'neutro', texto: ''};
    }
  }
  // "Como foi contado": a conta do servidor, em linhas curtas, com a norma; o que o servidor não devolveu não aparece
  function comoFoiContado(c, ctx) {
    const marca = marcaDe(ctx.pedido);
    const d = no('details', undefined, 'lai-contado'); d.append(no('summary', t('Como foi contado'), 'link-resumo'));
    const tipoDia = ctx.perfil?.contagem?.tipo_dia === 'util' ? t('úteis') : t('corridos');
    d.append(no('p', `${t('Registro: {quando}', {quando: quandoCompleto(c.registro.data, c.registro.hora, c.registro.fuso)})}${c.motivo_da_data_base === 'depois_do_corte' ? `, ${t('depois do horário de corte do dia')}` : ''}.`, 'small'),
      no('p', t('Data-base: {data}. A contagem começa no dia seguinte (Lei 9.784, art. 66).', {data: diaSemana(c.data_base)}), 'small'),
      no('p', `${c.dias} ${tipoDia}: ${diaSemana(c.bruta)}.${c.ajustado ? '' : ''}`, 'small'));
    if (c.ajustado) d.append(no('p', t('{dia} passa a {data} (Lei 9.784, art. 66, § 1º).', {dia: dataBr(c.bruta).slice(0, 5), data: diaSemana(c.vencimento)}), 'small'));
    if (marca) d.append(linhaDaMarca(marca));
    d.append(no('p', t('Considerados os dias sem expediente da tabela do Vlado e os dias que alguém confirmou neste pedido.'), 'small lai-nota-fixa'));
    if (ctx.aoDiaSemExpediente) d.append(link(t('Este dia não tem expediente?'), () => ctx.aoDiaSemExpediente(c.vencimento)));
    return d;
  }
  function linhaCalculada(p, ctx) {
    const li = no('li', undefined, 'lai-prazo'); li.dataset.etapa = p.etapa;
    const est = estadoDoPrazo(p); li.dataset.estado = est.tipo;
    const marco = no('span', undefined, `lai-marco lai-marco-vazado lai-marco-${est.tipo}`); marco.setAttribute('aria-hidden', 'true');
    const corpo = no('div', undefined, 'lai-evento-corpo');
    corpo.append(no('p', p.estado === 'alegado' ? t('PRAZO ALEGADO PELO ÓRGÃO') : t('PRAZO CALCULADO'), 'lai-rubrica'));
    corpo.append(no('h4', t(p.nome || ''), 'lai-evento-titulo'));
    const quando = p.abre && p.fecha ? t('de {de} a {ate}', {de: diaSemana(p.abre), ate: diaSemana(p.fecha)}) : p.data ? diaSemana(p.data) : '';
    if (quando) corpo.append(no('p', quando));
    if (p.norma) corpo.append(no('p', p.norma, 'small'));
    if (est.texto) corpo.append(no('p', est.texto, `lai-estado lai-estado-${est.tipo}`));
    const venc = p.vencimento_prorrogado; if (venc?.data && p.etapa === 'resposta') corpo.append(no('p', `${t('Com prorrogação: {data}.', {data: diaSemana(venc.data)}).replace(/\.$/, '')} (${venc.norma})`, 'small'));
    if (p.data || p.fecha) { const m = linhaDaMarca(marcaDe(ctx.pedido)); if (m) corpo.append(m); }
    if (p.como_contado) corpo.append(comoFoiContado(p.como_contado, ctx));
    // a janela do recurso aberta: preparar o texto (secundário) e registrar o recurso apresentado (link); a decisão da CMRI sem data pede a data de autuação
    if (p.tipo_do_prazo === 'janela_de_recurso' && p.situacao === 'aberta' && (ctx.aoPrepararRecurso || ctx.aoRegistrarRecurso)) {
      const acoes = no('div', undefined, 'lai-acoes-prazo');
      if (ctx.aoPrepararRecurso) acoes.append(botao(t('Preparar o recurso'), 'secondary', () => ctx.aoPrepararRecurso(p.etapa)));
      if (ctx.aoRegistrarRecurso) acoes.append(link(t('Registrar recurso apresentado'), () => ctx.aoRegistrarRecurso(p.etapa)));
      corpo.append(acoes);
    }
    if (p.estado === 'sem_data_calculavel' && p.etapa === 'cmri' && ctx.aoInformarAutuacao) corpo.append(botao(t('Informar a data de autuação'), 'secondary', () => ctx.aoInformarAutuacao()));
    li.append(marco, corpo); return li;
  }
  const dataDoItem = (item, tipo) => {
    if (tipo === 'prazo') return item.abre || item.data || item.fecha || '9999-12-31';
    const d = item.dados_efetivos || item.dados || {}, q = item.quando && item.quando.data;
    return q || d.data || d.ciencia_em || d.comunicada_em || d.apresentada_em || d.apresentado_em || d.recebido_em || d.em || d.inicio || String(item.registrado_em_utc || '').slice(0, 10) || '0000-00-00';
  };

  // ---------- O pedido aberto ----------
  async function abrir({caso, id, diligencia, aoMudar, host = document.getElementById('diligencias-resultados'), lista = null}) {
    host.replaceChildren(no('p', t('Calculando…'), 'small'));
    let pedido, lai;
    try { [pedido, lai] = await Promise.all([api('lai-detalhe', {caso, id}), L.perfis(caso).catch(() => null)]); }
    catch (erro) { host.replaceChildren(aviso(erro.message || t('Não deu para abrir o pedido.'), 'atencao'), link(t('‹ Pedidos e prazos'), () => aoMudar?.())); return; }
    const perfilCompleto = (lai?.perfis || []).find(p => p.id === pedido.perfil?.id) || null;
    const ctx = {perfil: perfilCompleto, pedido, caso, diligencia, recarregar: () => abrir({caso, id, diligencia, aoMudar, host}), aoMudar};
    window.LaiEventos?.preparar?.(ctx); window.LaiRecurso?.preparar?.(ctx);
    const raiz = no('article', undefined, 'lai-pedido'); raiz.dataset.pedido = pedido.id;
    const voltar = link(t('‹ Pedidos e prazos'), () => aoMudar?.()); voltar.classList.add('lai-voltar');

    // cabeçalho
    const cab = no('header', undefined, 'lai-cabecalho');
    const linha1 = no('p', undefined, 'lai-linha'); linha1.append(no('span', t('Pedido via LAI'), 'lai-selo lai-selo-neutro'), ' ', no('span', t(SITUACAO[pedido.situacao] || pedido.situacao), 'small lai-situacao'));
    const titulo = no('h2', pedido.orgao, 'lai-orgao'); titulo.tabIndex = -1;
    const pergunta = diligencia?.diligencia?.acao || '';
    const p = pedido.protocolo || {};
    cab.append(linha1, titulo);
    if (pergunta) { const q = no('p', pergunta, 'lai-pergunta is-recolhida'); cab.append(q);
      if (pergunta.length > 200) { const mais = link(t('Mostrar tudo'), () => { q.classList.toggle('is-recolhida'); mais.textContent = t(q.classList.contains('is-recolhida') ? 'Mostrar tudo' : 'Mostrar menos'); }); cab.append(mais); } }
    const canal = (L.CANAIS.find(c => c[0] === p.canal) || [])[1];
    cab.append(no('p', `${t('Protocolo')} ${p.numero || t('sem número registrado')} · ${canal ? t(canal) : p.canal_outro || ''} · ${t('registrado por {nome}', {nome: pedido.registrado_por || ''})}`, 'small'));
    raiz.append(voltar, cab);

    // avisos em linha, acima do próximo prazo (nunca tiram o foco)
    const avisos = (pedido.avisos || []).filter(a => a.nivel !== 'info' || a.codigo.startsWith('resposta') || a.codigo.startsWith('janela') || a.codigo.startsWith('prazo'));
    const caixaAvisos = no('div', undefined, 'lai-avisos'); caixaAvisos.setAttribute('role', 'status');
    // o aviso que traz uma data calculada leva a marca do prazo informado (o do servidor já a traz no fim do texto; sem repetir)
    for (const a of pedido.avisos || []) caixaAvisos.append(aviso(L.textoDoAviso(a, pedido.perfil?.informado_por || ''), a.nivel === 'info' ? 'info' : a.nivel === 'vencido' || a.nivel === 'erro' ? 'vencido' : 'atencao'));
    if (avisos) raiz.append(caixaAvisos);

    // próximo prazo (segunda data sempre visível, R-LAI-3)
    const pp = pedido.proximo_prazo;
    if (pp) {
      const est = estadoDoPrazo(pp), cartao = no('section', undefined, `lai-proximo lai-proximo-${est.tipo}`);
      cartao.append(no('p', t('PRÓXIMO PRAZO'), 'lai-rubrica'), no('p', pp.data ? diaSemana(pp.data) : t('sem data'), 'lai-data-grande'), no('p', `${t(pp.nome)}${est.texto ? ` · ${est.texto}` : ''}`));
      if (pp.norma) cartao.append(no('p', pp.norma, 'small'));
      const sd = pp.segunda_data; if (sd) cartao.append(no('p', `${t('Com prorrogação: {data}.', {data: diaSemana(sd.data)}).replace(/\.$/, '')} (${sd.norma})`, 'small'));
      const m = linhaDaMarca(marcaDe(pedido)); if (m && pp.data) cartao.append(m);
      raiz.append(cartao);
    }
    const principal = no('div', undefined, 'lai-acoes');
    const titLinha = no('h3', t('Linha do tempo'), 'lai-tl-titulo');
    window.LaiEventos?.acoes?.(ctx, principal); window.LaiRecurso?.acoes?.(ctx, principal);
    raiz.append(principal);

    // a linha do tempo: o registrado e o calculado na mesma coluna, em ordem de data, com "Hoje" entre o passado e o futuro
    const itens = [...(pedido.linha_do_tempo || []).map(e => ({tipo: 'evento', e, d: dataDoItem(e, 'evento')})), ...(pedido.prazos_calculados || []).map(p2 => ({tipo: 'prazo', e: p2, d: dataDoItem(p2, 'prazo')}))]
      .sort((a, b) => a.d < b.d ? -1 : a.d > b.d ? 1 : a.tipo === b.tipo ? 0 : a.tipo === 'evento' ? -1 : 1);
    const ol = no('ol', undefined, 'lai-linha-do-tempo'); ol.setAttribute('aria-label', t('Linha do tempo'));
    let hoje = false;
    const marcaHoje = () => { const li = no('li', undefined, 'lai-hoje'); li.append(no('span', t('Hoje, {data}', {data: diaSemana(pedido.hoje)}))); ol.append(li); hoje = true; };
    for (const it of itens) { if (!hoje && it.d > pedido.hoje) marcaHoje(); ol.append(it.tipo === 'evento' ? linhaRegistrada(it.e, ctx) : linhaCalculada(it.e, ctx)); }
    if (!hoje) marcaHoje();
    if (pedido.sem_calculo) raiz.append(no('p', t('Sem cálculo: regulamento não cadastrado'), 'small lai-sem-calculo'));
    const corpoTl = no('div', undefined, 'lai-tl'); corpoTl.append(titLinha, ol);

    // coluna da direita: perfil e dias sem expediente
    const lado = no('aside', undefined, 'lai-lado');
    if (pedido.perfil) {
      const cp = L.cartaoDoPerfil(pedido.perfil, lai?.perfis); const nova = pedido.versao_nova_do_perfil;
      if (nova) cp.append(no('p', t('Calculado pela versão de {data}, vigente no protocolo. Há uma versão nova, de {nova}.', {data: dataBr(String(pedido.perfil.versao).slice(0, 10)), nova: dataBr(String(nova.versao || nova).slice(0, 10))}), 'small'));
      lado.append(no('h3', t('Perfil de prazos'), 'lai-lado-titulo'), cp);
    }
    lado.append(cartaoDias(pedido, lai, ctx));
    const grade = no('div', undefined, 'lai-grade'); grade.append(corpoTl, lado); raiz.append(grade);
    host.replaceChildren(raiz); titulo.focus();
    return {raiz, pedido};
  }
  // "Dias sem expediente": a tabela do Vlado, os dias que alguém confirmou neste pedido e a ação de confirmar
  function cartaoDias(pedido, lai, ctx) {
    const c = no('section', undefined, 'lai-dias'); c.append(no('h3', t('Dias sem expediente'), 'lai-lado-titulo'));
    const anos = pedido.tabela_de_feriados?.anos || [];
    c.append(no('p', t('Feriados nacionais e pontos facultativos federais de {anos}: tabela do Vlado', {anos: anos.length > 1 ? t('{a} e {b}', {a: anos.slice(0, -1).join(', '), b: anos.at(-1)}) : anos.join('')}), 'small'));
    if (lai?.feriados) {
      const lista = no('ul', undefined, 'lai-feriados'); lista.hidden = true;
      for (const ano of anos) for (const dia of lai.feriados.nacionais?.[ano]?.dias || []) lista.append(no('li', `${diaSemana(dia.data)} · ${dia.nome} (${dia.base})`, 'small'));
      for (const ano of anos) for (const dia of lai.feriados.pontos_facultativos_federais?.[ano]?.dias || []) lista.append(no('li', `${diaSemana(dia.data)} · ${dia.nome}${dia.parcial ? ` (${t('expediente parcial')})` : ''}`, 'small'));
      const ver = link(t('Ver a lista'), () => { lista.hidden = !lista.hidden; ver.textContent = t(lista.hidden ? 'Ver a lista' : 'Ocultar a lista'); }); c.append(ver, lista);
    }
    const dias = (pedido.dias_sem_expediente || []).filter(d => d.tipo === 'dia_sem_expediente' && !d.retirado_por);
    if (!dias.length) c.append(no('p', t('Nenhum dia confirmado. O Vlado só conta os dias da tabela.'), 'small'));
    for (const d of dias) c.append(no('p', `${diaSemana(d.dados.data)} · ${t(TIPO_DE_DIA[d.dados.tipo_de_dia] || d.dados.tipo_de_dia || '')}${d.dados.hora ? ` · ${horaBr(d.dados.hora)}` : ''} · ${t('Confirmado por {nome} em {quando}', {nome: d.confirmado_por, quando: gravadoEm(d.confirmado_em_utc)})}`, 'small'));
    if (ctx.aoDiaSemExpediente) c.append(botao(t('Confirmar um dia sem expediente'), 'secondary', () => ctx.aoDiaSemExpediente()));
    return c;
  }

  // "o prazo de X mudou de A para B": o servidor diz qual prazo (etapa.campo) e as duas datas; a tela só dá nome a eles
  function nomeDoPrazoMudado(codigo, perfil) {
    const [etapa, campo] = String(codigo).split('.');
    const base = etapa === 'resposta' ? t('resposta') : etapa === 'reclamacao' ? t('reclamação') : nomeDaInstancia(etapa, perfil);
    return campo === 'prorrogado' ? t('{base} com prorrogação', {base}) : campo === 'abre' ? t('abertura de {base}', {base}) : campo === 'fecha' ? t('fim do prazo de {base}', {base}) : campo === 'decisao' ? t('decisão de {base}', {base}) : base;
  }
  return {abrir, nomeDoPrazoMudado, descreverEvento, estadoDoPrazo, gravadoEm, quandoCompleto, nomeDaInstancia, RESPOSTA, MOTIVO, TIPO_DE_DIA, RESULTADO, TITULO};
})();
