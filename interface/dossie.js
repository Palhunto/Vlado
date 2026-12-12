'use strict';
// Dossiê de verificação (Onda 4, item 7, PROD-08; docs/design/componentes.md#dossie; contrato do servidor: .maestro/equipe/CONTRATO_DOSSIE.md; divisão com o Frontend: DIVISAO_TELA_DOSSIE.md).
// Este arquivo: o núcleo `window.Dossie` (pedaços comuns, datas, papéis, download) e o diálogo «Dossiê de verificação» (`Dossie.abrir`): o resumo do texto, as duas versões e o painel de cada uma.
// Os painéis são de outros módulos, que se registram aqui (`Dossie.registrarVersao`): dossie_gerar.js (interno) e dossie_entrega.js (para entrega).
// Três regras valem para tudo aqui: a tela não calcula nada do dossiê (mostra o que as rotas devolvem; o servidor monta o dossiê sem chamar a IA); o campo que falta aparece como vazio
// ("Origem não registrada", "Sem registro de busca do outro lado"), nunca inventado; nenhum gancho lança: devolve nulo ou um estado de erro dentro do próprio elemento.
window.Dossie = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const ingles = () => window.I18N?.idioma?.() === 'en';
  const rid = () => window.crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  const modoLocal = () => document.body?.dataset?.modo === 'local';
  // Sem a sessão a tela não sabe o que o papel alcança: não oferece ação nenhuma (o servidor continua sendo a barreira).
  const pode = operacao => typeof window.Sessao?.pode === 'function' && Boolean(window.Sessao.pode(operacao));
  const no = (tag, texto, classe) => { const n = document.createElement(tag); if (texto !== undefined && texto !== null) n.textContent = texto; if (classe) n.className = classe; return n; };

  // ---------- Datas: só exibição (a hora é do servidor; a tela só a mostra em Brasília) ----------
  const FUSO = 'America/Sao_Paulo';
  const partesDe = iso => {
    const data = new Date(iso);
    if (!iso || Number.isNaN(data.getTime())) return null;
    const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {timeZone: FUSO, day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'})
      .formatToParts(data).filter(x => x.type !== 'literal').map(x => [x.type, x.value]));
    return p;
  };
  const dataCurta = iso => { const p = partesDe(iso); return p ? `${p.day}/${p.month}` : ''; };
  const dataBr = iso => { const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})/); return m ? `${m[3]}/${m[2]}/${m[1]}` : String(iso || ''); };
  const horaBr = (h, m) => ingles() ? `${h}:${m}` : `${h}h${m}`;
  // "26/11, 16h20" / "26/11, 16:20" (Brasília)
  // "25/11/2026, 14h30 (horário de Brasília)" a partir do que a pessoa informou ({data, hora, fuso}); o servidor guarda também o `utc`
  const NOME_DO_FUSO = {'America/Sao_Paulo': () => t('horário de Brasília'), 'America/Manaus': () => t('horário do Amazonas'), 'America/Rio_Branco': () => t('horário do Acre'), 'America/Noronha': () => t('horário de Noronha')};
  const quandoDe = q => {
    if (!q || !q.data) return '';
    const [h, m] = String(q.hora || '').split(':'), nome = NOME_DO_FUSO[q.fuso];
    return `${dataBr(q.data)}${q.hora ? `, ${horaBr(h, m)}` : ''}${nome ? ` (${nome()})` : ''}`;
  };
  // O instante em UTC como {data, hora, fuso} de Brasília (o que as rotas pedem quando a pessoa confirma uma data que o servidor só tem em UTC)
  const emBrasilia = iso => { const p = partesDe(iso); return p ? {data: `${p.year}-${p.month}-${p.day}`, hora: `${p.hour}:${p.minute}`, fuso: FUSO} : null; };
  const dataHoraCurta = iso => { const p = partesDe(iso); return p ? `${p.day}/${p.month}, ${horaBr(p.hour, p.minute)}` : ''; };
  const dataHoraCompleta = iso => { const p = partesDe(iso); return p ? `${p.day}/${p.month}/${p.year}, ${horaBr(p.hour, p.minute)}` : ''; };

  // ---------- Pedaços comuns ----------
  const botao = (rotulo, classe, aoClicar) => { const b = no('button', rotulo, classe || ''); b.type = 'button'; if (aoClicar) b.addEventListener('click', aoClicar); return b; };
  const link = (rotulo, aoClicar) => botao(rotulo, 'link-botao', aoClicar);
  // atenção: "!" em aviso; erro: "✕" (cor nunca é o único sinal); informativo: nota discreta
  const aviso = (texto, nivel = 'atencao') => {
    const erro = nivel === 'erro', forte = erro || nivel === 'atencao';
    const p = no('p', undefined, forte ? `notice dossie-aviso${erro ? ' dossie-aviso-erro' : ''}` : 'small dossie-nota');
    if (erro) p.setAttribute('role', 'alert');
    if (forte) { const sinal = no('span', erro ? '✕' : '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true'); p.append(sinal, ' '); }
    p.append(no('span', texto));
    return p;
  };
  const plural = (n, um, varios) => t(n === 1 ? um : varios, {n});
  // O hash em grupos de 8, em fonte monoespaçada; é dado, não texto da interface (translate="no").
  const hash8 = valor => { const c = no('code', String(valor || '').replace(/(.{8})(?=.)/g, '$1 '), 'dossie-hash'); c.setAttribute('translate', 'no'); return c; };
  const linhaDeHash = (rotulo, valor) => { const p = no('p', undefined, 'dossie-linha-hash'); p.append(no('span', rotulo, 'small'), ' ', hash8(valor)); return p; };

  // O campo «Seu nome»: só no modo local (sem contas), onde quem age é o nome declarado; com conta, o servidor usa o nome da conta e o campo não aparece.
  // No modo local o nome é OBRIGATÓRIO em toda gravação do dossiê (gerar, entregar, tarjar, origem, outro lado, publicação, OCR): o servidor recusa sem ele
  // (caderno.autoria: «Autor…: informe texto válido, até 120 caracteres.»), porque o registro guarda quem fez. `conferir()` mostra a falta no próprio campo,
  // antes de qualquer pedido, e devolve true quando falta.
  function campoAutor() {
    const caixa = no('label', undefined, 'dossie-campo'), msg = no('span', undefined, 'dossie-erro-campo');
    msg.hidden = true; msg.setAttribute('role', 'alert');
    const entrada = no('input'); entrada.type = 'text'; entrada.maxLength = 120; entrada.autocomplete = 'name'; entrada.setAttribute('aria-required', 'true');
    let guardado = '';
    try { guardado = window.localStorage?.getItem('vlado-autor') || ''; } catch (_) { guardado = ''; }
    entrada.value = guardado;
    caixa.append(no('span', t('Seu nome'), 'dossie-rotulo'), entrada, msg);
    caixa.hidden = !modoLocal();
    const erro = texto => { msg.textContent = texto ? `✕ ${texto}` : ''; msg.hidden = !texto; entrada.setAttribute('aria-invalid', texto ? 'true' : 'false'); };
    entrada.addEventListener('input', () => { if (entrada.value.trim()) erro(''); });
    entrada.addEventListener('change', () => { try { window.localStorage?.setItem('vlado-autor', entrada.value.trim()); } catch (_) { /* sem armazenamento, segue */ } });
    const falta = () => modoLocal() && !entrada.value.trim();
    const conferir = () => { if (!falta()) { erro(''); return false; } erro(t('Informe o seu nome.')); entrada.focus?.(); return true; };
    return {elemento: caixa, entrada, valor: () => (modoLocal() ? entrada.value.trim() : ''), falta, conferir};
  }
  // O nome para os botões que gravam num clique, sem formulário («Confirmar o download», «Ligar a esta afirmação»; B1 da Coruja em 5e3c03a0). Cada botão
  // cria o seu com o lugar onde o campo aparece. `nome()` devolve: `undefined` com conta (o pedido não leva autor); o nome guardado nesta Mesa, no modo
  // local; e, sem nome guardado, `null`: o campo «Seu nome» aparece no lugar, com a falta, e o pedido não sai. No clique seguinte vale o que a pessoa
  // escreveu, que fica guardado.
  function nomeNoLugar(lugar) {
    let campo = null;
    const guardado = () => { try { return (window.localStorage?.getItem('vlado-autor') || '').trim(); } catch (_) { return ''; } };
    return {nome() {
      if (!modoLocal()) return undefined;
      if (!campo) {
        const nome = guardado(); if (nome) return nome;
        campo = campoAutor(); lugar.append(campo.elemento);
      }
      if (campo.conferir()) return null;
      try { window.localStorage?.setItem('vlado-autor', campo.valor()); } catch (_) { /* sem armazenamento, segue */ }
      return campo.valor();
    }};
  }

  // A frase de uma falha, na língua da tela: o servidor traz `erro` e, quando conhece, o `codigo`; sem conexão, a de sempre.
  const falhaDe = erro => {
    if (erro?.rede) return t('Sem conexão com o servidor.');
    return erro?.message || t('Não foi possível completar a operação.');
  };
  // A recusa da geração por um dado do pedido, que a pessoa resolve (falta o nome ou o destinatário, o original mudou, o limite, a entrega bloqueada): a tela
  // mostra a frase dela e nunca «Tente de novo», porque repetir o mesmo pedido dá a mesma recusa. Só passa à vista o que está nesta LISTA de códigos (B2 da
  // Coruja em 5e3c03a0): qualquer outra resposta, mesmo com frase, é falha («Tente de novo», com a frase em Detalhes), porque pode ser texto interno.
  const RECUSAS_DA_GERACAO = new Set(['dossie_autor_invalido', 'dossie_destinatario_invalido', 'dossie_original_mudou', 'dossie_limite_de_geracoes',
    'dossie_entrega_nao_gerada', 'operacao_proibida']);
  const eRecusa = erro => !erro?.rede && RECUSAS_DA_GERACAO.has(erro?.result?.codigo);

  // O que falta em cada afirmação, por código (o rótulo do servidor vem em português; o código é estável).
  const FALTAS = {
    tipo_de_enunciado: 'Falta o tipo de enunciado.', outro_lado: 'Falta o registro do outro lado.', ocr_nao_conferido: 'OCR não conferido.',
    justificativa: 'Sem suporte documental e sem justificativa.',
  };
  const faltaDe = (codigo, rotuloDoServidor) => FALTAS[codigo] ? t(FALTAS[codigo]) : (rotuloDoServidor || codigo);

  // ---------- Formulários (os módulos de formulário do dossiê usam estes) ----------
  const FUSOS = () => [['America/Sao_Paulo', t('Brasília (UTC−3)')], ['America/Manaus', t('Amazonas, Mato Grosso, Mato Grosso do Sul, Rondônia e Roraima (UTC−4)')],
    ['America/Rio_Branco', t('Acre e oeste do Amazonas (UTC−5)')], ['America/Noronha', t('Fernando de Noronha (UTC−2)')]];
  const entrada = (tipo = 'text', maximo = 0) => { const i = no('input'); i.type = tipo; if (maximo) i.maxLength = maximo; return i; };
  const area = (maximo = 0, linhas = 4) => { const a = no('textarea'); a.rows = linhas; if (maximo) a.maxLength = maximo; return a; };
  const lista = (opcoes, valor = '') => { const s = no('select'); for (const [v, rotulo] of opcoes) s.append(Object.assign(no('option', rotulo), {value: v})); s.value = valor; return s; };
  // O campo com o rótulo, a ajuda e o lugar da mensagem do próprio campo (com «✕» e palavra: a cor nunca é o único sinal). `erro(texto)` mostra; `erro('')` limpa.
  function campo(rotulo, controle, apoio) {
    const caixa = no('label', undefined, 'dossie-campo'), msg = no('span', undefined, 'dossie-erro-campo');
    msg.hidden = true; msg.setAttribute('role', 'alert');
    caixa.append(no('span', rotulo, 'dossie-rotulo'), controle);
    if (apoio) caixa.append(no('span', apoio, 'small dossie-nota'));
    caixa.append(msg);
    return {caixa, controle, erro: texto => { msg.textContent = texto ? `✕ ${texto}` : ''; msg.hidden = !texto; controle.setAttribute('aria-invalid', texto ? 'true' : 'false'); return Boolean(texto); }};
  }
  // Um diálogo com o corpo montado por quem chama (`montar(ctx)`: ctx.corpo, ctx.fechar, ctx.estado, ctx.erro); devolve quando ele fecha; nunca lança.
  function dialogo(titulo, montar, {gatilho} = {}) {
    if (!window.Dialogo?.confirmar) return Promise.resolve(false);
    return window.Dialogo.confirmar({variante: 'simples', titulo, semAcoes: true, gatilho, preparar: ctx => { ctx.corpo.classList.add('dossie-dialogo'); return montar(ctx); }}).catch(() => false);
  }

  // ---------- Rotas ----------
  const resumo = (caso, textoId) => api('dossie-resumo', textoId ? {caso, texto_id: textoId} : {caso});
  const geracoes = (caso, textoId) => api('dossie-geracoes', {caso, texto_id: textoId});
  const entregas = (caso, textoId) => api('dossie-entregas', {caso, texto_id: textoId});
  const mudou = (caso, textoId) => window.dispatchEvent(new CustomEvent('dossie-mudou', {detail: {caso, textoId}}));
  // Baixa uma geração: o arquivo vem da rota de download (o servidor confere o hash do arquivo contra o do registro); o nome dado ao arquivo é da tela.
  const EXTENSAO = {pacote: 'zip', json: 'json', pdf: 'pdf'};
  async function baixar({caso, geracao, arquivo}) {
    const operacao = geracao.versao_do_dossie === 'entrega' ? 'dossie-baixar-entrega' : 'dossie-baixar';
    const blob = await api(operacao, {caso, id: geracao.id, arquivo}, true);
    const nome = `dossie-${geracao.versao_do_dossie === 'entrega' ? 'entrega' : 'interno'}-${caso}-${geracao.numero}.${EXTENSAO[arquivo] || arquivo}`;
    download(blob, nome);
  }

  // ---------- As versões (cada painel é de um módulo) ----------
  const versoes = new Map();
  const registrarVersao = (id, definicao) => { versoes.set(id, definicao); };

  // A linha de resumo do texto: "Versão 3 do texto · publicado em 25/11 · 24 afirmações, 5 incompletas"
  function linhaDeResumo(texto) {
    const r = texto.resumo || {};
    // a data como o veículo publicou (a que a pessoa informou, no fuso dela), a mesma da barra e do cartão da publicação: nunca a do UTC convertida
    const publicado = texto.publicacao_registrada && texto.publicado_em
      ? t('publicado em {data}', {data: dataBr(texto.publicado_em.data).slice(0, 5)}) : t('sem publicação registrada');
    return [t('Versão {n} do texto', {n: texto.versao_do_texto}), publicado,
      `${plural(r.afirmacoes || 0, '{n} afirmação', '{n} afirmações')}, ${plural(r.incompletas || 0, '{n} incompleta', '{n} incompletas')}`].join(' · ');
  }
  // "Último: interno, 26/11, 16h20, por Ana Lima"
  function linhaDoUltimo(lista) {
    const ultima = [...lista].filter(g => !g.retirada).sort((a, b) => String(b.gerado_em_utc).localeCompare(String(a.gerado_em_utc)))[0];
    if (!ultima) return '';
    return t('Último: {versao}, {quando}, por {quem}', {versao: ultima.versao_do_dossie === 'entrega' ? t('para entrega') : t('interno'), quando: dataHoraCurta(ultima.gerado_em_utc), quem: ultima.gerado_por || '—'});
  }

  async function carregar(caso, textoId) {
    const dados = await resumo(caso, textoId);
    const texto = (dados.textos || [])[0];
    return {dados, texto};
  }

  // O diálogo: `Dossie.abrir({caso, textoId, gatilho})`. Sem `textoId`, a pessoa escolhe o texto (se houver mais de um). Devolve quando o diálogo fecha; nunca lança.
  function abrir({caso, textoId, gatilho} = {}) {
    caso = caso || window.contextoCaso?.();
    if (!caso) return Promise.resolve(false);
    return dialogo(t('Dossiê de verificação'), ctx => montar(ctx, {caso, textoId}), {gatilho});
  }

  async function montar(ctx, {caso, textoId}) {
    const corpo = ctx.corpo;
    ctx.estado(t('Carregando o dossiê…'));
    let dados;
    try { dados = await resumo(caso, textoId); } catch (erro) { ctx.estado(''); corpo.replaceChildren(aviso(falhaDe(erro), 'erro'), botao(t('Fechar'), 'secondary', () => ctx.fechar(false))); return; }
    ctx.estado('');
    const textos = dados.textos || [];
    const fechar = botao(t('Fechar'), 'secondary dossie-fechar', () => ctx.fechar(true));
    if (!textos.length) { corpo.replaceChildren(aviso(t('Esta apuração ainda não tem texto da matéria.'), 'info'), fechar); return; }
    const cabecalho = no('div'), tela = no('div', undefined, 'dossie-tela');
    let escolhido = textoId ? textos.find(x => x.texto_id === textoId) || textos[0] : textos[0];
    if (textos.length > 1 && !textoId) {
      const lista = no('select'); lista.setAttribute('aria-label', t('Texto da matéria'));
      for (const x of textos) lista.append(Object.assign(no('option', x.titulo || x.texto_id), {value: x.texto_id}));
      lista.value = escolhido.texto_id;
      lista.addEventListener('change', () => { escolhido = textos.find(x => x.texto_id === lista.value); desenhar(); });
      const rotulo = no('label', undefined, 'dossie-campo'); rotulo.append(no('span', t('Texto da matéria')), lista); cabecalho.append(rotulo);
    }
    corpo.replaceChildren(cabecalho, tela, no('div', undefined, 'dossie-rodape'));
    corpo.lastChild.append(fechar);
    let ocupado = false, versaoAtual = 'interno';

    async function desenhar() {
      const texto = escolhido, versaoDoDesenho = ++sequencia;
      tela.replaceChildren(no('p', t('Carregando o dossiê…'), 'small'));
      let lista = [], entregaveis = [];
      try { lista = (await geracoes(caso, texto.texto_id)).geracoes || []; } catch (_) { lista = []; }
      if (pode('dossie-entregas')) { try { entregaveis = (await entregas(caso, texto.texto_id)).geracoes || []; } catch (_) { entregaveis = []; } }
      if (versaoDoDesenho !== sequencia) return;
      const resumoDoTexto = no('p', linhaDeResumo(texto), 'dossie-resumo');
      const ultimo = linhaDoUltimo([...lista, ...entregaveis]);
      const dois = [...versoes.entries()].filter(([id]) => id !== 'entrega' || pode('dossie-entregas'));
      const grupo = no('fieldset', undefined, 'dossie-versoes'); grupo.append(no('legend', t('Versão')));
      const painel = no('div', undefined, 'dossie-painel');
      if (!dois.some(([id]) => id === versaoAtual)) versaoAtual = dois[0]?.[0] || 'interno';
      const pintar = async () => {
        painel.replaceChildren();
        const definicao = versoes.get(versaoAtual);
        if (!definicao) return;
        const contexto = {caso, texto, geracoes: versaoAtual === 'entrega' ? entregaveis : lista, fechar: ctx.fechar, rid, pode, aoOcupar: valor => { ocupado = valor; tela.setAttribute('aria-busy', String(valor));
          for (const c of tela.querySelectorAll('input[name="dossie-versao"],select')) c.disabled = valor; },
          aoMudar: async () => { const l = linhaDoUltimo([...lista, ...entregaveis]); ultimoEl.textContent = l; ultimoEl.hidden = !l;   // «Último» acompanha a geração que acabou de sair
            mudou(caso, texto.texto_id); const novo = await resumo(caso, texto.texto_id).catch(() => null); if (novo?.textos?.[0]) { Object.assign(texto, novo.textos[0]); resumoDoTexto.textContent = linhaDeResumo(texto); } }};
        try { painel.append(await definicao.montar(contexto)); } catch (erro) { painel.append(aviso(falhaDe(erro), 'erro')); }
      };
      for (const [id, definicao] of dois) {
        const r = no('label', undefined, 'dossie-opcao'); const entrada = no('input'); entrada.type = 'radio'; entrada.name = 'dossie-versao'; entrada.value = id; entrada.checked = id === versaoAtual;
        entrada.addEventListener('change', () => { if (ocupado || !entrada.checked) return; versaoAtual = id; pintar(); });
        const texto2 = no('span', undefined, 'dossie-opcao-texto'); texto2.append(no('strong', definicao.rotulo()), no('span', definicao.para(), 'small'));
        r.append(entrada, texto2); grupo.append(r);
      }
      const ultimoEl = no('p', ultimo, 'small dossie-ultimo'); ultimoEl.hidden = !ultimo;
      const topo = [resumoDoTexto, ultimoEl];
      tela.replaceChildren(...topo, grupo, painel);
      await pintar();
    }
    await desenhar();
  }
  let sequencia = 0;

  // ---------- A pílula «5 incompletas para o dossiê» e a lista ----------
  // `Dossie.abrirIncompletas({caso, textoId, gatilho})`: cada afirmação incompleta com o que falta e, se bloqueia a entrega, o aviso. «Ir para a afirmação» dispara o evento
  // `dossie-ir-afirmacao` com {caso, textoId, identificador} (a nota do texto rola até ela) e fecha a lista.
  function abrirIncompletas({caso, textoId, gatilho} = {}) {
    caso = caso || window.contextoCaso?.();
    if (!caso || !textoId) return Promise.resolve(false);
    return dialogo(t('Afirmações incompletas para o dossiê'), async ctx => {
      const corpo = ctx.corpo, fechar = botao(t('Fechar'), 'secondary', () => ctx.fechar(false));
      ctx.estado(t('Carregando o dossiê…'));
      let texto;
      try { texto = (await resumo(caso, textoId)).textos?.[0]; } catch (erro) { ctx.estado(''); corpo.replaceChildren(aviso(falhaDe(erro), 'erro'), fechar); return; }
      ctx.estado('');
      const lista = texto?.incompletas || [];
      if (!lista.length) { corpo.replaceChildren(aviso(t('Nenhuma afirmação incompleta.'), 'info'), fechar); return; }
      corpo.append(no('p', t('Uma afirmação incompleta sai no dossiê com o que falta, e nunca some.'), 'small dossie-nota'));
      const ul = no('ul', undefined, 'dossie-vinculos');
      for (const item of lista) {
        const li = no('li', undefined, 'dossie-vinculo');
        li.append(no('strong', item.identificador, 'dossie-id'), no('span', `«${item.trecho}»`, 'dossie-trecho'));
        const faltas = no('ul', undefined, 'dossie-faltas');
        (item.faltam || []).forEach((codigo, i) => faltas.append(no('li', `○ ${faltaDe(codigo, (item.faltam_rotulos || [])[i])}`)));
        li.append(faltas);
        if (item.bloqueia_a_entrega) li.append(no('p', t('! Bloqueia a entrega'), 'dossie-estado-aviso'));
        li.append(botao(t('Ir para a afirmação'), 'secondary', () => {
          window.dispatchEvent(new CustomEvent('dossie-ir-afirmacao', {detail: {caso, textoId, identificador: item.identificador}}));
          ctx.fechar(true);
        }));
        ul.append(li);
      }
      corpo.replaceChildren(corpo.firstChild, ul, fechar);
    }, {gatilho});
  }
  // `await Dossie.pilula({caso, textoId})`: o botão «5 incompletas para o dossiê»; nulo se não há nenhuma, ou sem a capacidade dossie-resumo. Nunca lança.
  async function pilula({caso, textoId} = {}) {
    try {
      caso = caso || window.contextoCaso?.();
      if (!caso || !textoId || !pode('dossie-resumo')) return null;
      const quantas = async () => ((await resumo(caso, textoId)).textos?.[0]?.resumo?.incompletas) || 0;
      const n0 = await quantas();
      if (!n0) return null;
      const rotulo = n => plural(n, '{n} incompleta para o dossiê', '{n} incompletas para o dossiê');
      const b = botao(rotulo(n0), 'secondary dossie-pilula', () => abrirIncompletas({caso, textoId, gatilho: b}));
      let vista = false;
      const ligada = () => (typeof b.isConnected === 'boolean' ? b.isConnected : document.body.contains(b));
      const recarregar = async evento => {
        if (ligada()) vista = true; else if (vista) { window.removeEventListener('dossie-mudou', recarregar); return; }
        if (evento.detail?.textoId !== textoId) return;
        try { const n = await quantas(); b.textContent = rotulo(n); b.hidden = n === 0; } catch (_) { /* fica como estava */ }
      };
      window.addEventListener('dossie-mudou', recarregar);
      return b;
    } catch (_) { return null; }
  }

  return {t, ingles, rid, modoLocal, pode, no, botao, link, aviso, plural, hash8, linhaDeHash, campoAutor, nomeNoLugar, falhaDe, eRecusa, faltaDe, FALTAS, FUSOS, entrada, area, lista, campo, dialogo, dataBr, dataCurta, dataHoraCurta, dataHoraCompleta, quandoDe, horaBr, emBrasilia,
    resumo, geracoes, entregas, baixar, mudou, registrarVersao, abrir, abrirIncompletas, pilula, linhaDeResumo, versoes};
})();
