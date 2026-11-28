'use strict';
// Pedido via LAI, parte 3: "Registrar evento" e "Corrigir este registro" (docs/design/componentes.md#lai-linha-do-tempo; R-LAI-5, R-LAI-10, R-LAI-12 menos a fonte do caderno).
// O menu vem pronto do servidor (`eventos_disponiveis`: tipo, disponivel, razao, instancia, a_partir_de): o evento fora de hora aparece desabilitado, com a razão. Cada registro é imutável:
// a tela manda `anterior_sha256` (o do pedido que leu) e um `requisicao_id` gerado aqui; se outra pessoa registrou antes, o servidor recusa e o formulário fica como estava.
window.LaiEventos = (() => {
  const L = window.Lai, {t, no, aviso, botao, link, rotulo, lista, campoTexto, diaSemana, dataBr} = L;
  const pode = () => L.pode('lai-evento');

  // ---------- Os campos de cada evento ----------
  const FUSO = {nome: 'fuso', rotulo: 'Fuso', tipo: 'fuso'};
  const HORA = {nome: 'hora', rotulo: 'Hora', tipo: 'time'};
  const SIM_NAO = [['true', 'Sim'], ['false', 'Não']];
  const FORMULARIOS = {
    prorrogacao: {titulo: 'Prorrogação comunicada', campos: [{nome: 'comunicada_em', rotulo: 'Data da comunicação', tipo: 'date', obrigatorio: true}, {nome: 'justificativa', rotulo: 'Veio justificativa?', tipo: 'opcao', opcoes: SIM_NAO, obrigatorio: true, booleano: true}]},
    resposta: {titulo: 'Resposta recebida', campos: [{nome: 'resposta', rotulo: 'Tipo da resposta', tipo: 'opcao', obrigatorio: true,
      opcoes: [['concedida', 'Concedida'], ['parcial', 'Parcial'], ['negada', 'Negada'], ['nao_possui', 'Não possui a informação'], ['reencaminhada', 'Reencaminhada']],
      ajuda: 'Se a resposta não atende ao que foi pedido, registre como parcial: a parcial abre a janela de recurso.'},
      {nome: 'motivo', rotulo: 'Motivo alegado', tipo: 'select', obrigatorio: true, so: v => v.resposta === 'negada', opcoes: [['', '—'], ['sigilo', 'Sigilo'], ['pedido_generico', 'Pedido genérico'], ['desproporcional', 'Desproporcional'],
        ['trabalho_adicional', 'Trabalho adicional'], ['dado_pessoal', 'Dado pessoal'], ['outro', 'Outro']]},
      {nome: 'ciencia_em', rotulo: 'Data em que você tomou ciência', tipo: 'date', ajuda: 'A janela de recurso corre desde a ciência. Por e-mail, é o dia em que a mensagem chegou. Sem essa data, o Vlado não calcula nem avisa a janela.'}]},
    reclamacao: {titulo: 'Reclamação apresentada', campos: [{nome: 'apresentada_em', rotulo: 'Data da reclamação', tipo: 'date', obrigatorio: true}, HORA, FUSO]},
    recurso: {titulo: 'Recurso apresentado', campos: [{nome: 'apresentado_em', rotulo: 'Data do recurso', tipo: 'date', obrigatorio: true}, HORA, FUSO, {nome: 'recebido_em', rotulo: 'Data em que o órgão recebeu', tipo: 'date'},
      {nome: 'autuada_em', rotulo: 'Data de autuação', tipo: 'date', so: (v, ctx) => ctx.instancia === 'cmri'}]},
    decisao: {titulo: 'Decisão recebida', campos: [{nome: 'resultado', rotulo: 'Resultado', tipo: 'select', obrigatorio: true, opcoes: [['', '—'], ['provido', 'Provido'], ['parcial', 'Parcialmente provido'], ['negado', 'Negado'],
      ['infrutifera', 'Infrutífera'], ['nao_conhecido', 'Não conhecido']]}, {nome: 'ciencia_em', rotulo: 'Data em que você tomou ciência', tipo: 'date', ajuda: 'A janela de recurso corre desde a ciência.'}]},
    reencaminhamento: {titulo: 'Reencaminhado a outro órgão', campos: [{nome: 'novo_orgao', rotulo: 'Novo órgão', tipo: 'text', maximo: 300, obrigatorio: true}, {nome: 'recebido_em', rotulo: 'Data em que o novo órgão recebeu o pedido', tipo: 'date', obrigatorio: true}, HORA, FUSO]},
    cumprimento: {titulo: 'Cumprimento', campos: [{nome: 'em', rotulo: 'Data do cumprimento', tipo: 'date', obrigatorio: true}, {nome: 'entregue', rotulo: 'O que foi entregue', tipo: 'area', maximo: 1000, obrigatorio: true}]},
    suspensao: {titulo: 'Suspensão de prazo', campos: [{nome: 'inicio', rotulo: 'Início', tipo: 'date', obrigatorio: true}, {nome: 'fim', rotulo: 'Fim (opcional)', tipo: 'date'},
      {nome: 'norma', rotulo: 'Norma', tipo: 'text', maximo: 300, obrigatorio: true, ajuda: 'Prazos só se suspendem por norma excepcional ou força maior (Lei 9.784, art. 67). O Vlado recalcula a partir daqui.'},
      {nome: 'artigo', rotulo: 'Artigo', tipo: 'text', maximo: 200}, {nome: 'url', rotulo: 'Link da norma', tipo: 'url', maximo: 500, obrigatorio: true}]},
    ciencia: {titulo: 'Data de ciência', campos: [{nome: 'alvo', rotulo: 'Qual registro', tipo: 'registro', obrigatorio: true}, {nome: 'ciencia_em', rotulo: 'Data em que você tomou ciência', tipo: 'date', obrigatorio: true}]},
    dia_sem_expediente: {titulo: 'Dia sem expediente', campos: [{nome: 'data', rotulo: 'Data', tipo: 'date', obrigatorio: true}, {nome: 'tipo_de_dia', rotulo: 'Tipo', tipo: 'select', obrigatorio: true,
      opcoes: [['', '—'], ['feriado_estadual', 'Feriado estadual'], ['feriado_municipal', 'Feriado municipal'], ['ponto_facultativo', 'Ponto facultativo'], ['expediente_encerrado_cedo', 'Expediente encerrado mais cedo'], ['outro', 'Outro']]},
      {nome: 'hora', rotulo: 'Hora em que o expediente encerrou', tipo: 'time', obrigatorio: true, so: v => v.tipo_de_dia === 'expediente_encerrado_cedo'},
      {nome: 'fonte', rotulo: 'De onde vem', tipo: 'area', maximo: 500, obrigatorio: true, ajuda: 'Fonte: norma, portaria ou aviso do órgão, com link se houver'}]},
    dia_com_expediente: {titulo: 'Dia com expediente', campos: [{nome: 'data', rotulo: 'Data', tipo: 'date', obrigatorio: true}, {nome: 'fonte', rotulo: 'De onde vem', tipo: 'area', maximo: 500, obrigatorio: true}]},
    protocolo: {titulo: 'Protocolo', campos: [{nome: 'orgao', rotulo: 'Órgão ou entidade', tipo: 'text', maximo: 300, obrigatorio: true}, {nome: 'data', rotulo: 'Data do registro', tipo: 'date', obrigatorio: true},
      {nome: 'hora', rotulo: 'Hora do registro', tipo: 'time', obrigatorio: true}, FUSO, {nome: 'numero', rotulo: 'Número do protocolo (NUP ou equivalente)', tipo: 'text', maximo: 100}]},
  };
  const RAZAO = {pedido_encerrado: 'O pedido está encerrado.', resposta_ja_registrada: 'A resposta já foi registrada.', prorrogacao_ja_registrada: 'A prorrogação já foi registrada.',
    janela_sem_data_por_suspensao: 'A janela está sem data por causa da suspensão.', sem_omissao_no_perfil: 'O perfil não prevê reclamação por omissão.', recurso_ja_registrado: 'Este recurso já foi registrado.',
    depois_da_decisao_da_instancia_anterior: 'Disponível depois da decisão da instância anterior ou do vencimento dela.', depois_da_resposta: 'Disponível depois da resposta.',
    sem_recurso_apresentado: 'Sem recurso apresentado nesta instância.', decisao_ja_registrada: 'A decisão já foi registrada.', sem_reclamacao_apresentada: 'Sem reclamação apresentada.'};
  const NOME_NO_MENU = {resposta: 'Resposta recebida', prorrogacao: 'Prorrogação comunicada', reclamacao: 'Reclamação apresentada', recurso: 'Recurso apresentado', decisao: 'Decisão recebida',
    reencaminhamento: 'Reencaminhado a outro órgão', cumprimento: 'Cumprimento', suspensao: 'Suspensão de prazo', ciencia: 'Informar a data de ciência', dia_sem_expediente: 'Confirmar um dia sem expediente',
    dia_com_expediente: 'Confirmar um dia com expediente'};
  const ORDEM = Object.keys(NOME_NO_MENU);

  // ---------- O formulário de um evento (registrar ou corrigir) ----------
  function formulario({ctx, tipo, instancia = null, corrige = null, inicial = {}, motivoInicial = ''}) {
    const def = FORMULARIOS[tipo]; const pedido = ctx.pedido;
    const dialogo = no('dialog', undefined, 'human-review-dialog lai-dialogo'); dialogo.setAttribute('aria-labelledby', 'lai-evento-titulo');
    const nomeTitulo = corrige ? t('Corrigir este registro') : t(def.titulo);
    const titulo = no('h2', instancia ? `${nomeTitulo} · ${window.LaiPedido.nomeDaInstancia(instancia, ctx.perfil)}` : nomeTitulo, 'form-titulo'); titulo.id = 'lai-evento-titulo'; titulo.tabIndex = -1;
    const form = no('form', undefined, 'lai-form'); form.noValidate = true;
    const v = {...inicial}; const blocos = new Map();
    const fuso0 = (() => { try { const g = Intl.DateTimeFormat().resolvedOptions().timeZone; return g; } catch (_) { return ''; } })();
    for (const c of def.campos) {
      let controle, caixa;
      const tem = v[c.nome] !== undefined && v[c.nome] !== null;
      if (c.tipo === 'opcao') {
        caixa = no('fieldset', undefined, 'lai-esferas'); caixa.append(no('legend', t(c.rotulo), 'lai-rotulo'));
        for (const [valor, nome] of c.opcoes) {
          const l = no('label', undefined, 'lai-opcao'); const r = no('input'); r.type = 'radio'; r.name = `lai-${c.nome}`; r.value = valor; r.setAttribute('value', valor);
          r.checked = tem && String(v[c.nome]) === valor; r.addEventListener('change', () => { v[c.nome] = c.booleano ? valor === 'true' : valor; atualizar(); }); l.append(r, no('span', t(nome))); caixa.append(l);
        }
      } else {
        if (c.tipo === 'select') controle = lista(c.opcoes, tem ? v[c.nome] : '');
        else if (c.tipo === 'fuso') controle = lista(L.FUSOS.map(f => [f[0], f[1]]), tem ? v[c.nome] : (L.FUSOS.some(f => f[0] === fuso0) ? fuso0 : 'America/Sao_Paulo'));
        else if (c.tipo === 'registro') {
          const alvos = (pedido.linha_do_tempo || []).filter(e => ['resposta', 'decisao'].includes(e.tipo) && !e.substituido_por && !e.retirado_por);
          controle = lista([['', '—'], ...alvos.map(e => [String(e.sequencia), `${t(window.LaiPedido.TITULO[e.tipo])} (${e.sequencia})`])], tem ? String(v[c.nome]) : '', false);
        } else if (c.tipo === 'area') { controle = no('textarea'); controle.rows = 3; if (c.maximo) controle.maxLength = c.maximo; controle.value = tem ? v[c.nome] : ''; }
        else { controle = campoTexto(c.maximo || 0, c.tipo); if (tem) controle.value = v[c.nome]; }
        if (c.tipo === 'fuso' && !tem) v[c.nome] = controle.value;
        controle.addEventListener(c.tipo === 'select' || c.tipo === 'fuso' || c.tipo === 'registro' ? 'change' : 'input', () => { v[c.nome] = controle.value; atualizar(); });
        caixa = rotulo(c.rotulo, controle, c.ajuda);
      }
      if (c.tipo === 'opcao' && c.ajuda) caixa.append(no('span', t(c.ajuda), 'small lai-ajuda'));
      blocos.set(c.nome, {caixa, c}); form.append(caixa);
    }
    let motivo = null;
    if (corrige) { const m = no('textarea'); m.rows = 3; m.maxLength = 500; m.value = motivoInicial; motivo = {valor: motivoInicial}; m.addEventListener('input', () => { motivo.valor = m.value; }); form.append(rotulo('Motivo da correção', m)); motivo.controle = m; }
    const obs = no('textarea'); obs.rows = 3; obs.maxLength = 1000; let observacao = ''; obs.addEventListener('input', () => { observacao = obs.value; }); if (!corrige) form.append(rotulo('Observação', obs));
    const autor = campoTexto(120); const campoAutor = rotulo('Seu nome', autor); campoAutor.hidden = document.body.dataset.modo !== 'local'; form.append(campoAutor);
    function atualizar() { for (const {caixa, c} of blocos.values()) caixa.hidden = c.so ? !c.so(v, {instancia}) : false; }
    atualizar();
    const erro = no('p', undefined, 'form-erro lai-erro'); erro.setAttribute('role', 'alert'); erro.hidden = true;
    const salvarB = botao(corrige ? t('Salvar correção') : t('Registrar'), '', () => salvar()), cancelarB = botao(t('Cancelar'), 'secondary', () => fechar());
    const pe = no('div', undefined, 'form-pe'); pe.append(cancelarB, salvarB); form.append(erro, pe); form.addEventListener('submit', ev => ev.preventDefault());
    let ocupado = false, requisicao = L.rid();
    const falha = (mensagem, no2) => { erro.textContent = mensagem; erro.hidden = false; no2?.focus?.(); };
    async function salvar() {
      if (ocupado) return; erro.hidden = true;
      const dados = {};
      for (const {c} of blocos.values()) {
        if (c.so && !c.so(v, {instancia})) continue;
        const valor = v[c.nome];
        const vazio = valor === undefined || valor === null || valor === '';
        if (c.obrigatorio && vazio) return falha(t('Preencha: {campo}.', {campo: t(c.rotulo)}), blocos.get(c.nome).caixa.querySelector('input,select,textarea'));
        if (!vazio) dados[c.nome] = c.nome === 'alvo' ? Number(valor) : valor;
      }
      if (instancia) dados.instancia = instancia;
      if (tipo === 'suspensao') { dados.fonte = {norma: dados.norma, ...(dados.artigo ? {artigo: dados.artigo} : {}), url: dados.url}; for (const k of ['norma', 'artigo', 'url']) delete dados[k]; }
      if (corrige && !String(motivo.valor).trim()) return falha(t('Escreva o motivo da correção.'), motivo.controle);
      if (document.body.dataset.modo === 'local' && !autor.value.trim()) return falha(t('Escreva o seu nome.'), autor);
      ocupado = true; salvarB.disabled = cancelarB.disabled = true; salvarB.textContent = t('Registrando…'); form.setAttribute('aria-busy', 'true');
      const corpo = {caso: ctx.caso, id: pedido.id, requisicao_id: requisicao, anterior_sha256: pedido.sha256, ...(document.body.dataset.modo === 'local' ? {autor: autor.value.trim()} : {}),
        ...(corrige ? {tipo: 'correcao', dados: {corrige: corrige.sequencia, motivo: String(motivo.valor).trim(), dados}} : {tipo, dados}), ...(!corrige && observacao.trim() ? {observacao: observacao.trim()} : {})};
      try {
        const resposta = await api('lai-evento', corpo);
        const mudancas = (resposta.mudancas_de_prazo || []).map(m => t('O prazo de {prazo} mudou de {de} para {para}.', {prazo: window.LaiPedido.nomeDoPrazoMudado(m.prazo, ctx.perfil), de: m.de ? diaSemana(m.de) : t('sem data'), para: m.para ? diaSemana(m.para) : t('sem data')}));
        fechar(); await ctx.recarregar();
        const ultima = (resposta.linha_do_tempo || []).at(-1);
        const linha = ultima && document.querySelector(`.lai-evento[data-sequencia="${ultima.sequencia}"]`); if (linha) { linha.tabIndex = -1; linha.focus(); }
        L.anunciar(mudancas.length ? mudancas.join(' ') : resposta.proximo_prazo?.data ? t('Registrado. O próximo prazo é {data}.', {data: diaSemana(resposta.proximo_prazo.data)}) : t('Registrado.'));
      } catch (e) {
        // o texto do servidor, acima das ações, e o formulário como estava; se o pedido mudou, a próxima tentativa já parte do que está no servidor
        erro.textContent = e.message || t('Não deu para registrar.'); erro.hidden = false; requisicao = L.rid();
        if (/^O pedido mudou/.test(e.message || '')) { try { const novo = await api('lai-detalhe', {caso: ctx.caso, id: pedido.id}); pedido.sha256 = novo.sha256; } catch (_) { /* a próxima tentativa decide */ } }
      } finally { ocupado = false; salvarB.disabled = cancelarB.disabled = false; salvarB.textContent = corrige ? t('Salvar correção') : t('Registrar'); form.removeAttribute('aria-busy'); }
    }
    function fechar() { try { dialogo.close(); } catch (_) { /* já fechado */ } dialogo.remove(); }
    dialogo.append(titulo, form); document.body.append(dialogo); dialogo.addEventListener('cancel', ev => { if (ocupado) ev.preventDefault(); else dialogo.remove(); });
    dialogo.showModal(); titulo.focus();
    return {dialogo, form, fechar};
  }

  // ---------- O menu "Registrar evento" ----------
  function menu(ctx) {
    const raiz = no('div', undefined, 'lai-menu-caixa');
    const abrir = botao(t('Registrar evento'), '', () => { lista2.hidden = !lista2.hidden; abrir.setAttribute('aria-expanded', String(!lista2.hidden)); });
    abrir.setAttribute('aria-expanded', 'false'); abrir.setAttribute('aria-haspopup', 'true');
    const lista2 = no('ul', undefined, 'lai-menu'); lista2.hidden = true;
    const itens = [...(ctx.pedido.eventos_disponiveis || [])].filter(e => NOME_NO_MENU[e.tipo])
      .sort((a, b) => ORDEM.indexOf(a.tipo) - ORDEM.indexOf(b.tipo) || (a.instancia || '').localeCompare(b.instancia || ''));
    for (const e of itens) {
      const li = no('li', undefined, 'lai-menu-item'); const nome = `${t(NOME_NO_MENU[e.tipo])}${e.instancia ? ` · ${window.LaiPedido.nomeDaInstancia(e.instancia, ctx.perfil)}` : ''}`;
      const b = botao(nome, 'secondary', () => { lista2.hidden = true; abrir.setAttribute('aria-expanded', 'false'); formulario({ctx, tipo: e.tipo, instancia: e.instancia || null}); });
      li.append(b);
      if (!e.disponivel) {
        b.disabled = true; b.setAttribute('aria-disabled', 'true');
        const razao = no('span', `${t(RAZAO[e.razao] || 'Não disponível agora.')}${e.a_partir_de ? ` ${t('Disponível a partir de {data}.', {data: dataBr(e.a_partir_de)})}` : ''}`, 'small lai-ajuda'); razao.id = `lai-razao-${e.tipo}-${e.instancia || ''}`; b.setAttribute('aria-describedby', razao.id); li.append(razao);
      }
      lista2.append(li);
    }
    raiz.append(abrir, lista2); return raiz;
  }

  return {
    // chamados por lai_pedido.js ao montar o pedido aberto
    preparar(ctx) {
      if (!pode()) return;
      ctx.aoDiaSemExpediente = data => formulario({ctx, tipo: 'dia_sem_expediente', inicial: data ? {data} : {}});
      // o menu "Mais ações" de cada registro: só os que ainda valem (não substituídos, não retirados, e a correção não se corrige)
      ctx.aoLinhaRegistrada = (li, ev, corpo) => {
        if (ev.substituido_por || ev.retirado_por || ev.tipo === 'correcao' || !FORMULARIOS[ev.tipo]) return;
        const mais = no('details', undefined, 'lai-mais'); mais.append(no('summary', t('Mais ações'), 'link-resumo'), link(t('Corrigir este registro'), () => window.LaiEventos.corrigir(ctx, ev)));
        corpo.append(mais);
      };
    },
    acoes(ctx, host) { if (pode()) host.append(menu(ctx)); },
    // "Corrigir este registro": o mesmo formulário preenchido, com o motivo obrigatório; o original fica inteiro
    corrigir(ctx, ev, {motivo = ''} = {}) {
      const d = {...(ev.dados_efetivos || ev.dados)}; if (ev.tipo === 'suspensao') { d.norma = d.fonte?.norma; d.artigo = d.fonte?.artigo; d.url = d.fonte?.url; }
      if (!FORMULARIOS[ev.tipo]) return null; return formulario({ctx, tipo: ev.tipo, instancia: ev.tipo === 'recurso' || ev.tipo === 'decisao' ? d.instancia : null, corrige: ev, inicial: d, motivoInicial: motivo});
    },
    formulario, FORMULARIOS, RAZAO,
  };
})();
