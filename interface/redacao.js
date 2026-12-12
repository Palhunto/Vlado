'use strict';
// Phase 08 screens on the evidence boards (CONTRATO_EVIDENCIA §5.9): the story text with each claim
// highlighted by its state, the support and overstatement panel, the human review button, and the
// interview/request preparation (gaps, questions, linked follow-up, answers, Markdown export).
// Tabs register in window.Quadros (quadros.js, phase 06) and reuse its helpers. Source and user text
// enter as text nodes marked translate="no". Human review: only an explicit action of an
// authenticated account; nothing is preselected, nothing is approved automatically, and the
// server refuses it in local mode (no account) anyway.
(() => {
  const iniciar = () => {
    const Q = window.Quadros;
    if (!Q || typeof Q.registrarAba !== 'function') return;  // older page without the boards
    const {t} = Q;
    const ESTADOS = {sem_suporte: 'Sem suporte', suporte_parcial: 'Com suporte parcial', suportada: 'Suportada',
      revisada_por_humano: 'Revisada por pessoa'};
    const DECISOES = {conferida_no_original: 'Conferida no original', precisa_de_ajuste: 'Precisa de ajuste',
      sem_suporte_suficiente: 'Sem suporte suficiente'};
    const SINAIS = {numero_divergente: 'Número ou data diferente da fonte', quantificador_mais_forte: 'Quantificador mais forte que a fonte',
      causalidade_sem_suporte: 'Causalidade sem suporte', certeza_sem_atribuicao: 'Certeza onde a fonte só atribui'};
    const TIPOS = {entrevista: 'Entrevista', pedido_informacao: 'Pedido de informação', pedido_lai: 'Pedido via LAI'};
    const SITUACOES = {aberta: 'Aberta', respondida: 'Respondida', parcial: 'Respondida em parte', sem_resposta: 'Sem resposta'};
    const ORIGENS = {registrada: 'Lacuna registrada na hipótese', automatica: 'Lacuna apontada pelo quadro de hipóteses',
      afirmacao_sem_suporte: 'Afirmação sem suporte no texto'};
    // Number agreement: "1 parcial", "2 parciais" (and "1 partial claim" in English through the dictionary).
    const contagem = (n, um, varios) => t(n === 1 ? um : varios, {n});
    const comConta = () => document.body.dataset.modo !== 'local';
    // Fluxo do editor (item 3, P54; componentes.md#fluxo-editor): quem pode o quê vem das capacidades da sessão (o editor revisa e comenta, o repórter escreve e ajusta)
    const capaz = operacao => (typeof Q.capaz === 'function' ? Q.capaz(operacao) : true);
    const quando = iso => {
      const d = new Date(iso); if (Number.isNaN(d.getTime())) return '';
      const hora = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`, hoje = new Date();
      const mesmoDia = d.getFullYear() === hoje.getFullYear() && d.getMonth() === hoje.getMonth() && d.getDate() === hoje.getDate();
      return mesmoDia ? t('hoje, às {hora}', {hora}) : t('{dia}, às {hora}', {dia: `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}/${d.getFullYear()}`, hora});
    };
    let observacaoGuardada = null;   // o que o editor digitou quando o texto mudou: volta ao campo na versão nova
    const celular = () => !!window.matchMedia?.('(max-width:1023px)').matches;
    const rid = () => window.crypto.randomUUID().replace(/-/g, '').slice(0, 32);
    const opcoes = (mapa, vazio) => {
      const campo = element('select');
      campo.append(new Option(t(vazio), ''), ...Object.entries(mapa).map(([valor, rotulo]) => new Option(t(rotulo), valor)));
      return campo;
    };
    const rotulado = (rotulo, controle) => { const l = element('label'); l.append(element('span', t(rotulo)), controle); return l; };
    const aviso = (alvo, texto, erro = false) => {
      alvo.textContent = texto || ''; alvo.className = erro ? 'notice' : 'small'; alvo.setAttribute('role', erro ? 'alert' : 'status');
    };

    // --- Item 8: claim-by-claim review of the story text ------------------------------------
    function textoMarcado(visao, escolher) {
      const corpo = element('div', undefined, 'redacao-texto');
      corpo.setAttribute('translate', 'no');
      let pos = 0;
      for (const a of [...visao.afirmacoes].sort((x, y) => x.inicio - y.inicio)) {
        if (a.inicio > pos) corpo.append(visao.texto.slice(pos, a.inicio));
        const trecho = element('button', visao.texto.slice(a.inicio, a.fim), `redacao-afirmacao estado-${a.estado}`);
        trecho.type = 'button'; trecho.dataset.afirmacao = a.id; trecho.dataset.estado = a.estado;
        trecho.setAttribute('aria-label', `${t(ESTADOS[a.estado] || a.estado)}${a.sinais.length ? ` · ${contagem(a.sinais.length, '{n} sinal', '{n} sinais')}` : ''}: ${a.texto}`);
        trecho.addEventListener('click', () => escolher(a, trecho));
        corpo.append(trecho);
        // o pedido do editor: sinal em texto e traço, nunca só cor (W04)
        if (a.pedido_aberto) { const sinal = element('span', t('! ajuste pedido'), 'redacao-sinal-pedido'); corpo.append(sinal); trecho.setAttribute('aria-label', `${trecho.getAttribute('aria-label')} · ${t('ajuste pedido')}`); }
        pos = Math.max(pos, a.fim);
      }
      if (pos < visao.texto.length) corpo.append(visao.texto.slice(pos));
      return corpo;
    }
    // «Ir para a afirmação» do dossiê (a lista das incompletas, o bloqueio da entrega): o evento `dossie-ir-afirmacao` {caso, textoId, identificador, justificar?}. A nota aberta escolhe a frase de
    // identificador igual (redacao-conferir traz `identificador` por afirmação); só a nota que está na tela responde, e o ouvinte é um só, para não somar a cada recarga.
    let irParaAfirmacao = null;
    window.addEventListener('dossie-ir-afirmacao', ev => { try { irParaAfirmacao?.(ev.detail || {}); } catch { /* o dossiê não depende de a frase ser achada */ } });
    // «Conferi este trecho no original» (Prumo; dossie_ocr.js) no cartão de cada evidência: o servidor diz (dossie-resumo, ocr_pendentes) se a página veio de OCR e ninguém conferiu; o módulo devolve o
    // botão, a marca «Conferido no original por…» ou null (e então nada entra). Chega depois da rede; null ou gancho que lança não quebra o painel.
    function ocrDoCartao(casoId, textoId, cartao, vinculo) {
      const ev = vinculo.evidencia; if (!window.Dossie?.botaoOcr || !ev) return;
      const loc = ev.localizador || vinculo.localizador || {}, documento = ev.documento || {};
      const evidencia = {documento_id: vinculo.documento_id || documento.documento_id || documento.id, pagina_pdf: loc.pagina_pdf, trecho: ev.trecho, documento_sha256: vinculo.original_sha256 || documento.original_sha256 || documento.sha256 || ev.documento_sha256};
      const lugar = element('div', undefined, 'redacao-ocr'); cartao.append(lugar);
      Promise.resolve().then(() => window.Dossie.botaoOcr({caso: casoId, evidencia, textoId})).then(caixa => { if (caixa && lugar.isConnected !== false) lugar.append(caixa); }).catch(() => {});
    }
    function legenda() {
      const lista = element('ul', undefined, 'redacao-legenda small'); lista.dataset.tour = 'legenda-sinais';   // o passo 5 do tour
      lista.setAttribute('aria-label', t('Legenda dos estados'));
      for (const [estado, rotulo] of Object.entries(ESTADOS)) {
        const item = element('li', undefined, `estado-${estado}`); item.append(element('span', t(rotulo))); lista.append(item);
      }
      const ajuda = window.Ajuda?.botao('sinais'); if (ajuda) { const item = element('li', undefined, 'redacao-legenda-ajuda'); item.append(element('span', t('Sinais do texto')), ' ', ajuda); lista.append(item); }
      return lista;
    }
    // O pedido de ajuste do editor (e o "sem suporte suficiente"), no painel da afirmação ou na lista das frases que saíram do texto
    function blocoDoPedido(p, frase = null) {
      const caixa = element('section', undefined, 'redacao-pedido notice');
      const titulo = element('p', undefined, 'redacao-pedido-titulo'), sinal = element('span', '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true');
      titulo.append(sinal, ' ', Q.dado('span', p.decisao === 'sem_suporte_suficiente' ? t('{nome}: sem suporte suficiente', {nome: p.responsavel || ''}) : t('{nome} pediu ajuste', {nome: p.responsavel || ''})));
      caixa.append(titulo);
      if (frase) caixa.append(Q.dado('blockquote', frase, 'redacao-pedido-frase'));
      if (p.observacao) caixa.append(Q.dado('p', `“${p.observacao}”`));
      caixa.append(element('p', quando(p.em_utc), 'small'));
      return caixa;
    }

    // --- Dossiê (item 7, R-DOS-3; componentes.md#dossie): o que a frase publicada é e, sem documento, a justificativa do editor ----------------------------------------------
    const TIPOS_ENUNCIADO = [['fato_documentado', 'Fato documentado'], ['alegacao_atribuida', 'Alegação atribuída'], ['inferencia', 'Inferência da reportagem'], ['calculo', 'Cálculo'], ['opiniao', 'Opinião ou análise']];
    const TIPOS_JUSTIFICATIVA = [['fonte_protegida', 'Fonte protegida'], ['fato_notorio', 'Fato notório'], ['opiniao', 'Opinião'], ['entrevista_gravada_sob_guarda', 'Entrevista gravada sob guarda']];
    const nomeDe = (lista, id) => t((lista.find(x => x[0] === id) || [])[1] || id || '');
    const quemEQuando = marca => marca ? t('Registrado por {nome} em {quando}', {nome: marca.autor || '', quando: marca.em_utc ? quando(marca.em_utc) : ''}) : '';
    // O tipo de enunciado é do repórter e do dono (redacao-classificar): a lista é obrigatória, e o que cada tipo pede aparece só nele
    function blocoEnunciado(casoId, visao, a, recarregar) {
      const caixa = element('section', undefined, 'redacao-enunciado');
      caixa.append(element('h5', t('Tipo de enunciado')));
      const atual = a.enunciado;
      if (atual) {
        caixa.append(element('p', nomeDe(TIPOS_ENUNCIADO, atual.tipo), 'redacao-enunciado-tipo'));
        if (atual.atribuicao) caixa.append(Q.dado('p', `${t('Quem disse')}: ${atual.atribuicao.quem}${atual.atribuicao.onde ? ` · ${atual.atribuicao.onde}` : ''} · ${atual.atribuicao.identificada_na_materia ? t('identificada na matéria') : t('não identificada na matéria')}`, 'small'));
        if (atual.calculo) {
          const c = atual.calculo; caixa.append(Q.dado('p', `${c.formula} = ${c.resultado} ${c.unidade}`, 'small'));
          const ul = element('ul', undefined, 'quadro-lista'); for (const o of c.operandos) ul.append(Q.dado('li', `${o.rotulo}: ${o.valor}${o.localizador ? ` (${o.localizador})` : ''}`, 'small')); caixa.append(ul);
        }
        caixa.append(element('p', quemEQuando(atual.marca), 'small'));
      } else caixa.append(element('p', t('Falta o tipo de enunciado: o dossiê mostra esta afirmação como incompleta.'), 'notice redacao-falta'));
      if (!comConta()) return caixa;
      if (!capaz('redacao-classificar')) { if (!atual) caixa.append(element('p', t('O tipo de enunciado é registrado por quem escreveu a matéria.'), 'small')); return caixa; }
      const form = element('form', undefined, 'redacao-form redacao-enunciado-form'); form.noValidate = true;
      const v = {tipo: atual?.tipo || '', quem: atual?.atribuicao?.quem || '', onde: atual?.atribuicao?.onde || '', identificada: atual?.atribuicao?.identificada_na_materia === true,
        formula: atual?.calculo?.formula || '', unidade: atual?.calculo?.unidade || '', resultado: atual?.calculo?.resultado || '', operandos: atual?.calculo ? atual.calculo.operandos.map(o => ({...o})) : [{rotulo: '', valor: '', localizador: ''}]};
      const grupo = element('fieldset', undefined, 'redacao-tipos'); grupo.append(element('legend', t('Tipo de enunciado'), 'small'));
      const atribuicao = element('div', undefined, 'redacao-atribuicao'), calculo = element('div', undefined, 'redacao-calculo');
      const mostrar = () => { atribuicao.hidden = v.tipo !== 'alegacao_atribuida'; calculo.hidden = v.tipo !== 'calculo'; };
      for (const [id, nome] of TIPOS_ENUNCIADO) {
        const l = element('label', undefined, 'lai-opcao'), r = element('input'); r.type = 'radio'; r.name = `tipo-${a.id}`; r.value = id; r.setAttribute('value', id); r.checked = v.tipo === id;
        r.addEventListener('change', () => { v.tipo = id; mostrar(); }); l.append(r, element('span', t(nome))); grupo.append(l);
      }
      const campo = (rotulo, chave, maximo, alvo = v, tipo = 'text') => { const i = element('input'); i.type = tipo; i.maxLength = maximo; i.value = alvo[chave] || ''; i.addEventListener('input', () => { alvo[chave] = i.value; }); return rotulado(rotulo, i); };
      const identificada = element('input'); identificada.type = 'checkbox'; identificada.checked = v.identificada; identificada.addEventListener('change', () => { v.identificada = identificada.checked; });
      const rotuloIdent = element('label', undefined, 'lai-opcao'); rotuloIdent.append(identificada, element('span', t('A pessoa é identificada na matéria')));
      atribuicao.append(campo('Quem disse', 'quem', 200), campo('Onde foi dito (opcional)', 'onde', 300), rotuloIdent);
      const operandos = element('div', undefined, 'redacao-operandos');
      const desenharOperandos = () => {
        operandos.replaceChildren();
        v.operandos.forEach((o, i) => {
          const bloco = element('fieldset', undefined, 'redacao-operando'); bloco.append(element('legend', `${t('Operando')} ${i + 1}`, 'small'));
          bloco.append(campo('Rótulo do operando', 'rotulo', 100, o), campo('Valor do operando', 'valor', 100, o), campo('Localizador (opcional)', 'localizador', 200, o));
          if (v.operandos.length > 1) { const tirar = Q.botao(t('Tirar o operando')); tirar.addEventListener('click', () => { v.operandos.splice(i, 1); desenharOperandos(); }); bloco.append(tirar); }
          operandos.append(bloco);
        });
        if (v.operandos.length < 20) { const mais = Q.botao(`+ ${t('Operando')}`); mais.addEventListener('click', () => { v.operandos.push({rotulo: '', valor: '', localizador: ''}); desenharOperandos(); }); operandos.append(mais); }
      };
      desenharOperandos();
      calculo.append(campo('Fórmula', 'formula', 500), operandos, campo('Unidade', 'unidade', 40), campo('Resultado', 'resultado', 100));
      mostrar();
      const autorC = Q.formularios?.campoAutor?.() || null;
      const erro = element('p', '', 'form-erro'); erro.setAttribute('role', 'alert'); erro.hidden = true;
      const enviar = element('button', t(atual ? 'Alterar o tipo' : 'Registrar o tipo')); enviar.type = 'submit';
      form.addEventListener('submit', async ev => {
        ev.preventDefault(); erro.hidden = true;
        if (!v.tipo) { erro.textContent = t('Escolha o tipo de enunciado.'); erro.hidden = false; return; }
        if (autorC && !autorC.conferir()) return;
        const corpo = {caso: casoId, requisicao_id: rid(), autor: autorC ? autorC.autor() : '', id: visao.id, anterior_sha256: visao.sha256, afirmacao_id: a.id, tipo: v.tipo};
        if (v.tipo === 'alegacao_atribuida') corpo.atribuicao = {quem: v.quem, ...(v.onde.trim() ? {onde: v.onde} : {}), identificada_na_materia: v.identificada};
        if (v.tipo === 'calculo') corpo.calculo = {formula: v.formula, operandos: v.operandos.map(o => ({rotulo: o.rotulo, valor: o.valor, ...(o.localizador ? {localizador: o.localizador} : {})})), unidade: v.unidade, resultado: v.resultado};
        enviar.disabled = true; enviar.textContent = t('Registrando…');
        try { const nova = await api('redacao-classificar', corpo); recarregar(nova, a.id); Q.sugestoes?.anunciar?.(t('Tipo de enunciado registrado.')); }
        catch (e2) { erro.textContent = e2.message; erro.hidden = false; enviar.disabled = false; enviar.textContent = t(atual ? 'Alterar o tipo' : 'Registrar o tipo'); }
      });
      form.append(grupo, atribuicao, calculo, ...(autorC ? [autorC] : []), erro, enviar);
      const abrir = Q.botao(t(atual ? 'Alterar o tipo' : 'Escolher o tipo')); abrir.setAttribute('aria-expanded', String(!atual)); form.hidden = !!atual;
      abrir.addEventListener('click', () => { form.hidden = !form.hidden; abrir.setAttribute('aria-expanded', String(!form.hidden)); });
      caixa.append(...(atual ? [abrir] : []), form);
      return caixa;
    }
    // A justificativa de uma afirmação sem documento é do editor e do dono (redacao-justificar): fonte protegida, fato notório, opinião ou entrevista sob guarda, com o motivo
    function blocoJustificativa(casoId, visao, a, recarregar, semSuporte = true) {
      const caixa = element('section', undefined, 'redacao-justificativa');
      caixa.append(element('h5', t('Justificativa sem documento')));
      const atual = a.justificativa;
      if (atual) { caixa.append(element('p', nomeDe(TIPOS_JUSTIFICATIVA, atual.tipo), 'redacao-enunciado-tipo'), Q.dado('p', atual.motivo, 'small'), element('p', quemEQuando(atual.marca), 'small')); }
      else caixa.append(element('p', t('Sem suporte documental e sem justificativa: isto impede a versão de entrega do dossiê.'), 'notice redacao-falta'));
      // Uma justificativa de antes de o documento ser ligado: a afirmação tem suporte documental agora, e o formulário não abre (trocar o tipo aqui registraria uma justificativa que já não se aplica);
      // fica o aviso e a ação de retirá-la
      if (!semSuporte) caixa.append(element('p', t('Esta justificativa ficou de antes de o documento ser ligado: a afirmação tem suporte documental agora. Você pode retirá-la.'), 'notice redacao-justificativa-antiga'));
      if (!comConta() || !capaz('redacao-justificar')) return caixa;
      const form = element('form', undefined, 'redacao-form'); form.noValidate = true;
      const tipo = opcoes(Object.fromEntries(TIPOS_JUSTIFICATIVA), 'Escolha o tipo da justificativa'); tipo.value = atual?.tipo || '';
      const motivo = element('textarea'); motivo.maxLength = 500; motivo.rows = 3; motivo.value = atual?.motivo || '';
      const autorC = Q.formularios?.campoAutor?.() || null;
      const erro = element('p', '', 'form-erro'); erro.setAttribute('role', 'alert'); erro.hidden = true;
      const enviar = element('button', t(atual ? 'Alterar a justificativa' : 'Registrar a justificativa')); enviar.type = 'submit';
      const enviarCom = async (justificativa, botao, rotuloVolta) => {
        erro.hidden = true; if (autorC && !autorC.conferir()) return;
        botao.disabled = true; botao.textContent = t('Registrando…');
        try { const nova = await api('redacao-justificar', {caso: casoId, requisicao_id: rid(), autor: autorC ? autorC.autor() : '', id: visao.id, anterior_sha256: visao.sha256, afirmacao_id: a.id, justificativa}); recarregar(nova, a.id); Q.sugestoes?.anunciar?.(t('Justificativa registrada.')); }
        catch (e2) { erro.textContent = e2.message; erro.hidden = false; botao.disabled = false; botao.textContent = rotuloVolta; }
      };
      form.addEventListener('submit', ev => {
        ev.preventDefault();
        if (!tipo.value) { erro.textContent = t('Escolha o tipo da justificativa.'); erro.hidden = false; return; }
        if (!motivo.value.trim()) { erro.textContent = t('Falta o motivo. Diga por que a afirmação não tem documento.'); erro.hidden = false; motivo.focus(); return; }
        enviarCom({tipo: tipo.value, motivo: motivo.value.trim()}, enviar, t(atual ? 'Alterar a justificativa' : 'Registrar a justificativa'));
      });
      form.append(rotulado('Tipo da justificativa', tipo), rotulado('Motivo', motivo), ...(autorC ? [autorC] : []), erro, enviar);
      if (atual) { const retirar = Q.botao(t('Retirar a justificativa')); retirar.addEventListener('click', () => enviarCom(null, retirar, t('Retirar a justificativa'))); (semSuporte ? form : caixa).append(retirar); }
      if (semSuporte) caixa.append(form);
      return caixa;
    }
    function formRevisao(casoId, visao, a, recarregar) {
      const caixa = element('div', undefined, 'redacao-revisao');
      if (a.revisao_humana) {
        const r = a.revisao_humana;
        const linhaRevisada = element('p', t('Revisão humana: {decisao}', {decisao: t(DECISOES[r.decisao] || r.decisao)}), 'redacao-revisada');
        const ajudaConferido = r.decisao === 'conferida_no_original' ? window.Ajuda?.botao('conferido') : null; if (ajudaConferido) linhaRevisada.append(' ', ajudaConferido);
        caixa.append(linhaRevisada,
          Q.dado('p', `${r.responsavel} · ${new Date(r.em_utc).toLocaleString()}`, 'small'));
        if (r.observacao) caixa.append(Q.dado('p', r.observacao, 'small'));
      } else caixa.append(element('p', t('Esta afirmação ainda não tem revisão humana.'), 'small'));
      if (!comConta()) {
        caixa.append(element('p', t('A revisão humana exige uma conta autenticada da Mesa. Neste modo local ela não pode ser registrada.'), 'notice'));
        return caixa;
      }
      // quem escreveu a matéria não a revisa (decisão 7, P27): para o repórter as três decisões não aparecem
      if (!capaz('redacao-revisar')) { caixa.append(element('p', t('A revisão é de um editor ou do dono da redação.'), 'small redacao-so-editor')); return caixa; }
      // comentar é a revisão com observação (redacao-revisar): marcar como revisada, pedir ajuste ou apontar a falta de suporte; nada vem pré-marcado nem se envia sozinho
      const form = element('form', undefined, 'redacao-form'); form.noValidate = true;
      const obs = element('textarea'); obs.maxLength = 500; obs.rows = 3; if (observacaoGuardada?.afirmacao === a.id) obs.value = observacaoGuardada.texto;
      const erroObs = element('p', '', 'form-erro'); erroObs.setAttribute('role', 'alert'); erroObs.hidden = true;
      const retorno = element('p', '', 'small'); retorno.setAttribute('role', 'status');
      const campoObs = rotulado('Observação', obs); campoObs.append(element('span', t('Opcional ao marcar como revisada. Ao pedir ajuste ou apontar a falta de suporte, diga o que ajustar ou o que falta.'), 'small'));
      const FALTA = {precisa_de_ajuste: 'Falta o motivo. Diga ao repórter o que ajustar.', sem_suporte_suficiente: 'Falta o motivo. Diga ao repórter o que falta.'};
      const acoes = element('div', undefined, 'actions redacao-decisoes');
      const botoes = [['conferida_no_original', 'Marcar como revisada por mim', ''], ['precisa_de_ajuste', 'Pedir ajuste', 'secondary'], ['sem_suporte_suficiente', 'Sem suporte suficiente', 'secondary']].map(([decisao, rotulo, classe]) => {
        const b = element('button', t(rotulo), classe); b.type = 'button'; b.dataset.decisao = decisao; acoes.append(b);
        b.addEventListener('click', async () => {
          erroObs.hidden = true; retorno.textContent = '';
          if (FALTA[decisao] && !obs.value.trim()) { erroObs.textContent = t(FALTA[decisao]); erroObs.hidden = false; obs.focus(); return; }
          for (const x of botoes) x.disabled = true; b.textContent = t('Registrando…');
          try {
            const nova = await api('redacao-revisar', {caso: casoId, requisicao_id: rid(), autor: '', id: visao.id,
              anterior_sha256: visao.sha256, afirmacao_id: a.id, decisao, observacao_revisao: obs.value.trim()});
            observacaoGuardada = null; recarregar(nova, a.id); Q.sugestoes?.anunciar?.(t('Revisão registrada.'));
          } catch (erro) {
            for (const x of botoes) x.disabled = false; b.textContent = t([['conferida_no_original', 'Marcar como revisada por mim'], ['precisa_de_ajuste', 'Pedir ajuste'], ['sem_suporte_suficiente', 'Sem suporte suficiente']].find(r => r[0] === decisao)[1]);
            // o texto mudou enquanto o editor revisava (a recusa por anterior_sha256): a observação digitada fica e a versão nova se abre a pedido
            if (['registro_mudou', 'conflito'].includes(erro.result?.codigo)) {
              observacaoGuardada = {afirmacao: a.id, texto: obs.value};
              aviso(retorno, t('O texto mudou desde que você abriu. Confira a versão nova antes de revisar.'), true);
              const abrirNova = element('button', t('Abrir a versão nova'), 'secondary'); abrirNova.type = 'button';
              abrirNova.addEventListener('click', async () => { try { recarregar(await api('redacao-conferir', {caso: casoId, id: visao.id}), a.id); } catch (e2) { aviso(retorno, e2.message, true); } });
              retorno.append(' ', abrirNova);
            } else aviso(retorno, erro.message, true);
          }
        });
        return b;
      });
      form.addEventListener('submit', ev => ev.preventDefault());
      form.append(campoObs, erroObs, acoes, retorno);
      caixa.append(form);
      return caixa;
    }
    function painelAfirmacao(casoId, visao, a, recarregar) {
      const painel = element('section', undefined, 'redacao-painel');
      painel.tabIndex = -1;
      const titulo = element('h4', t('Afirmação selecionada')); titulo.id = `redacao-painel-${a.id}`;
      painel.setAttribute('aria-labelledby', titulo.id);
      painel.append(titulo, Q.dado('blockquote', a.texto));
      const meta = element('p', undefined, 'quadro-selos small');
      meta.append(element('span', t(ESTADOS[a.estado] || a.estado), `quadro-selo estado-${a.estado}`));
      if (a.estado === 'revisada_por_humano')
        meta.append(element('span', t('Estado automático: {estado}', {estado: t(ESTADOS[a.estado_automatico] || a.estado_automatico)}), 'quadro-selo'));
      if (a.reaberta) meta.append(element('span', t('Reaberta após mudança'), 'quadro-selo'));
      painel.append(meta);
      const sinais = element('section', undefined, 'redacao-sinais');
      sinais.append(element('h5', t('Sinais de exagero ({n})', {n: a.sinais.length})));
      if (a.sinais.length) {
        const lista = element('ul', undefined, 'quadro-lista');
        for (const s of a.sinais) {
          const li = element('li', undefined, `redacao-sinal sinal-${s.tipo}`);
          li.append(element('strong', t(SINAIS[s.tipo] || s.tipo)));
          if (s.trecho) li.append(' ', Q.dado('span', `“${s.trecho}”`));
          lista.append(li);
        }
        sinais.append(lista, element('p', t('Sinais são regras fixas para conferência humana; não julgam o texto.'), 'small'));
      } else sinais.append(element('p', t('Nenhum sinal de exagero em relação às evidências de suporte.'), 'small'));
      const suporte = element('section', undefined, 'redacao-suporte');
      suporte.append(element('h5', t('Evidências vinculadas ({n})', {n: a.evidencias.length})));
      const lista = element('ul', undefined, 'quadro-lista');
      for (const v of a.evidencias) { const cartao = Q.evidencia(casoId, v); lista.append(cartao); ocrDoCartao(casoId, visao.id, cartao, v); }
      if (!a.evidencias.length) lista.append(element('li', t('Nenhuma evidência vinculada a esta afirmação.'), 'small quadro-vazio'));
      suporte.append(lista);
      // "Ligar outra evidência" (P47): o seletor comum abre no painel da afirmação, com "Voltar à afirmação"; ligar substitui os vínculos da afirmação pelos de agora mais o novo.
      if (Q.seletorEvidencia && Q.buscaEvidencias && Q.capaz('redacao-vincular')) {
        const ligar = Q.linkBotao('+ ' + t('Ligar outra evidência'), 'redacao-ligar'), retornoLigar = element('p', '', 'small'); retornoLigar.setAttribute('role', 'alert');
        // modo local: o nome de quem liga (o servidor o exige sem conta)
        const autorC = Q.formularios?.campoAutor?.() || null;
        ligar.disabled = a.evidencias.length >= 100;
        ligar.addEventListener('click', () => {
          if (autorC && !autorC.conferir()) return;
          const lado = painel.parentNode; if (!lado) return;
          const voltar = () => { lado.replaceChildren(painel); ligar.focus?.(); };
          const seletor = Q.seletorEvidencia({buscar: Q.buscaEvidencias(casoId), rotuloVoltar: 'Voltar à afirmação', aoVoltar: voltar, limite: () => ({atingido: a.evidencias.length >= 100, razao: 'Este item já tem 100 evidências, o limite.'}),
            aoAbrirOriginal: (r, gatilho, retorno) => Q.abrirOriginal(casoId, {referencia: r.preenchimento?.referencia, evidencia: {documento: r.bruto?.documento, trecho: r.bruto?.trecho, localizador: r.bruto?.localizador}, localizador: r.bruto?.localizador}, gatilho, retorno),
            aoLigar: async r => {
              const p = r.preenchimento || {};
              if (!p.referencia || !p.natureza) return;
              const atuais = a.evidencias.map(v => ({referencia: v.referencia, papel: v.papel, suporte: v.suporte, natureza: v.natureza, justificativa: v.justificativa || ''}));
              const novo = {referencia: p.referencia, ...((p.achado_id || r.bruto?.achado?.id) ? {achado_id: p.achado_id || r.bruto.achado.id} : {}), papel: p.papel || 'suporte', suporte: p.suporte || 'nao_revisado', natureza: p.natureza, justificativa: p.justificativa || ''};
              try {
                const nova = await api('redacao-vincular', {caso: casoId, requisicao_id: rid(), autor: autorC ? autorC.autor() : '', id: visao.id, anterior_sha256: visao.sha256, afirmacao_id: a.id, evidencias: [...atuais, novo]});
                recarregar(nova, a.id);
                Q.sugestoes?.anunciar(t('Evidência ligada.'));
              } catch (erro) { voltar(); retornoLigar.textContent = `${t('Não deu para ligar:')} ${erro.message}`; }
            }});
          lado.replaceChildren(seletor); seletor.foco();
        });
        suporte.append(...(autorC ? [autorC] : []), ligar, retornoLigar);
      }
      // o dossiê: o tipo de enunciado em toda afirmação e, sem documento, a justificativa (R-DOS-3)
      const semSuporte = a.estado === 'sem_suporte' || a.estado_automatico === 'sem_suporte', semDocumento = semSuporte || !!a.justificativa;
      // O bloco «Outro lado» (Prumo; dossie_outro_lado.js): os contatos ligados a esta afirmação (pelo identificador AF-…), «Ligar um contato» e «Sem registro de busca do outro lado.». Chega depois da rede;
      // null (sem a capacidade) ou gancho que lança não anexa nada nem quebra o painel.
      const lugarOutroLado = element('div', undefined, 'redacao-outro-lado');
      if (window.Dossie?.blocoOutroLado && a.identificador) Promise.resolve().then(() => window.Dossie.blocoOutroLado({caso: casoId, afirmacao: {identificador: a.identificador}})).then(bloco => { if (bloco && lugarOutroLado.isConnected !== false) lugarOutroLado.append(bloco); }).catch(() => {});
      painel.append(...(a.pedido_aberto ? [blocoDoPedido(a.pedido_aberto)] : []), sinais, suporte, blocoEnunciado(casoId, visao, a, recarregar), lugarOutroLado,
        ...(semDocumento ? [blocoJustificativa(casoId, visao, a, recarregar, semSuporte)] : []), formRevisao(casoId, visao, a, recarregar));
      return painel;
    }

    // --- A nova versão do texto (PROD-02, fase 10, P47; contrato do Prumo, CONTRATO_PRODUTO_ONDA4) -------------------------------------------------------------------------------
    // Só quem grava versão nova (o dono e o repórter: redacao-nova-versao) a vê; o editor e o leitor recebem 403 da prévia e da gravação, e a tela nem as oferece. O texto parte do atual
    // (pré-preenchido), o rascunho fica no servidor (rascunhos-*, tela `redacao-texto/<id>`, com o anterior_sha256 em que começou), e antes de gravar a prévia (redacao-nova-versao-previa) mostra
    // o que acontece com cada frase SEM gravar: as reabertas, as removidas, as novas. Se a versão apaga a revisão humana de alguma afirmação, só a confirmação da pessoa manda confirmar_reabertura.
    const podeNovaVersao = () => capaz('redacao-nova-versao');
    function listaDaPrevia(titulo, itens, render, aberta = true) {
      if (!itens?.length) return null;
      const d = element('details', undefined, 'redacao-previa-grupo'); d.open = aberta;
      d.append(element('summary', `${titulo} (${itens.length})`));
      const ul = element('ul', undefined, 'quadro-lista'); for (const i of itens) ul.append(render(i)); d.append(ul);
      return d;
    }
    const perda = r => r ? t('Perde a revisão humana: {decisao}, de {nome}, em {quando}.', {decisao: t(DECISOES[r.decisao] || r.decisao), nome: r.por || '', quando: quando(r.em_utc)}) : t('Sem revisão humana a perder.');
    function previaDaVersao(p, aoVoltar, aoEnviar) {
      const caixa = element('section', undefined, 'redacao-previa');
      caixa.append(element('h4', t('O que muda com esta versão')));
      caixa.append(element('p', t('Versão {de} → versão {para}: {ficam} ficam, {reabertas} reabertas, {novas} novas, {removidas} removidas.', {de: p.versao_atual, para: p.versao_nova,
        ficam: (p.ficam || []).length, reabertas: (p.reabertas || []).length, novas: (p.novas || []).length, removidas: (p.removidas || []).length}), 'small redacao-previa-resumo'));
      // o servidor parou de comparar antes do fim (prazo): parte das alteradas está em Novas, e as antigas delas em Removidas; o aviso vem antes das listas
      if (p.reconciliacao_cortada) caixa.append(element('p', t('O texto mudou muito: algumas frases foram tratadas como novas e precisam de evidência de novo.'), 'notice redacao-previa-corte'));
      const g = [
        listaDaPrevia(t('Reabertas'), p.reabertas, r => { const li = element('li'); li.append(element('strong', r.identificador || ''), ' ', Q.dado('span', `“${r.frase_anterior}” → “${r.frase_nova}”`), element('br'), element('span', perda(r.perde_a_revisao), 'small'));
          if (r.vinculos_que_seguem) li.append(element('br'), element('span', t(r.vinculos_que_seguem === 1 ? '1 vínculo segue.' : '{n} vínculos seguem.', {n: r.vinculos_que_seguem}), 'small'));
          if (r.pedido_de_ajuste_aberto) li.append(element('br'), element('span', t('! Há um pedido de ajuste aberto nesta afirmação.'), 'small redacao-previa-pedido')); return li; }),
        listaDaPrevia(t('Removidas'), p.removidas, r => { const li = element('li'); li.append(element('strong', r.identificador || ''), ' ', Q.dado('span', `“${r.frase}”`), element('br'), element('span', perda(r.perde_a_revisao), 'small'));
          if (r.perde_os_vinculos) li.append(element('br'), element('span', t(r.perde_os_vinculos === 1 ? '1 vínculo sai com a frase.' : '{n} vínculos saem com a frase.', {n: r.perde_os_vinculos}), 'small'));
          if (r.pedido_de_ajuste_aberto) li.append(element('br'), element('span', t('! O pedido de ajuste aberto se perde junto com a frase.'), 'small redacao-previa-pedido')); return li; }),
        listaDaPrevia(t('Novas'), p.novas, r => Q.dado('li', `“${r.frase}”`)),
        listaDaPrevia(t('Ficam como estão'), p.ficam, r => Q.dado('li', `${r.identificador || ''} “${r.frase}”`), false),
      ].filter(Boolean);
      caixa.append(...g);
      const afetadas = p.revisoes_afetadas || 0, confirma = !!p.precisa_confirmar;
      if (confirma) caixa.append(element('p', t(afetadas === 1 ? 'Esta versão apaga a revisão humana de 1 afirmação. Confirme para continuar.' : 'Esta versão apaga a revisão humana de {n} afirmações. Confirme para continuar.', {n: afetadas}), 'notice redacao-previa-confirmar'));
      else if (!p.texto_mudou) caixa.append(element('p', t('Só o título mudou: nenhuma afirmação é afetada.'), 'small'));
      const acoes = element('div', undefined, 'actions redacao-previa-acoes');
      const voltar = Q.botao(t('Voltar a editar')); voltar.addEventListener('click', aoVoltar);
      const enviar = Q.botao(t(confirma ? 'Confirmar e enviar a nova versão' : 'Enviar a nova versão'), ''); enviar.dataset.confirma = String(confirma);
      // o token que a prévia mandou confirmar (64 hexadecimais, ligado ao texto, ao título e às revisões de agora) vai de volta exatamente como veio; a tela não o calcula
      enviar.addEventListener('click', () => aoEnviar(confirma && p.confirmar_reabertura ? p.confirmar_reabertura : undefined, enviar));
      acoes.append(voltar, enviar); caixa.append(acoes);
      return caixa;
    }
    function formNovaVersao(painel, casoId, visao) {
      const form = element('form', undefined, 'redacao-form redacao-nova-versao'); form.noValidate = true;
      const titulo = element('input'); titulo.maxLength = 300; titulo.value = visao.titulo || '';
      const texto = element('textarea'); texto.rows = 14; texto.maxLength = 50000; texto.value = visao.texto || '';
      const autor = element('input'); autor.maxLength = 120;
      const aviso2 = element('p', '', 'small'), erro = element('p', '', 'form-erro'); erro.setAttribute('role', 'alert'); erro.hidden = true;
      const campoTexto = rotulado('Texto da reportagem', texto), area = element('div'); area.setAttribute('aria-live', 'polite');
      const revisar = Q.botao(t('Revisar o que muda'), ''), cancelar = Q.botao(t('Cancelar'));
      const acoes = element('div', undefined, 'actions'); acoes.append(cancelar, revisar);
      form.append(element('h4', t('Nova versão do texto')), element('p', t('O texto parte da versão atual. Antes de gravar você vê o que acontece com cada frase.'), 'small'), rotulado('Título', titulo), campoTexto);
      if (!comConta()) { autor.required = true; form.append(rotulado('Seu nome', autor)); }
      form.append(aviso2, erro, acoes, area);
      // o rascunho fica no servidor (e no navegador), com o sha256 do registro em que começou; se o texto mudou desde então, a pessoa é avisada antes de enviar
      let base = visao.sha256, controle = null, atual = visao;   // `atual`: a versão a que o envio se refere; depois de um conflito ela é recarregada, mantendo o texto do rascunho
      if (window.Rascunhos?.registrar) {
        controle = window.Rascunhos.registrar({origem: form, ancora: campoTexto, alvo: () => ({caso: casoId, tela: `redacao-texto/${visao.id}`}),
          ler: () => ({anterior_sha256: base, texto: texto.value, titulo: titulo.value}),
          aplicar: c => {
            descartarPrevia(); if (typeof c.titulo === 'string') titulo.value = c.titulo; if (typeof c.texto === 'string') texto.value = c.texto;
            if (c.anterior_sha256 && c.anterior_sha256 !== visao.sha256) aviso(aviso2, t('O texto mudou desde o seu rascunho. Confira a versão atual antes de enviar.'), true);
          }});
        controle.abrir();
      }
      // A prévia vale para ESTE texto: enquanto está aberta, o texto e o título ficam só leitura e o envio manda exatamente o texto da prévia (B1 da Coruja). Editar descarta a prévia e pede outra.
      let congelado = null;
      const travar = ligado => { texto.readOnly = ligado; titulo.readOnly = ligado; texto.setAttribute('aria-readonly', String(ligado)); titulo.setAttribute('aria-readonly', String(ligado)); };
      const descartarPrevia = () => { if (!congelado) return; congelado = null; travar(false); area.replaceChildren(); erro.hidden = true; revisar.disabled = false; };
      const voltarAoTexto = () => { descartarPrevia(); area.replaceChildren(); erro.hidden = true; revisar.disabled = false; texto.focus(); };
      for (const campo of [texto, titulo]) campo.addEventListener('input', descartarPrevia);
      const nomeDeAutor = () => (comConta() ? '' : autor.value);
      async function pedirPrevia(motivo) {
        erro.hidden = true;
        if (!texto.value.trim()) { aviso(erro, t('O texto não pode ficar vazio.'), true); erro.hidden = false; texto.focus(); return; }
        if (!comConta() && !autor.value.trim()) { aviso(erro, t('Escreva o seu nome.'), true); erro.hidden = false; autor.focus(); return; }
        revisar.disabled = true; area.replaceChildren(element('p', t('Calculando o que muda…'), 'small'));
        try {
          const enviado = {texto: texto.value, titulo: titulo.value};
          // o título entra no token: se vai no envio, vai também na prévia
          const p = await api('redacao-nova-versao-previa', {caso: casoId, id: visao.id, texto: enviado.texto, ...(enviado.titulo !== atual.titulo ? {titulo: enviado.titulo} : {})});
          congelado = {...enviado, p}; travar(true);
          area.replaceChildren(previaDaVersao(p, voltarAoTexto, enviar)); if (typeof motivo === 'string') { aviso(erro, motivo, true); erro.hidden = false; }
          area.querySelector('h4')?.setAttribute('tabindex', '-1'); area.querySelector('h4')?.focus();
        } catch (e) { area.replaceChildren(); aviso(erro, e.message, true); erro.hidden = false; revisar.disabled = false; }
      }
      async function enviar(confirmar, botao) {
        if (!congelado || texto.value !== congelado.texto || titulo.value !== congelado.titulo) { descartarPrevia(); aviso(erro, t('O texto mudou depois da prévia. Revise o que muda de novo antes de enviar.'), true); erro.hidden = false; return; }
        const previa = congelado;
        botao.disabled = true; const rotulo = botao.textContent; botao.textContent = t('Registrando…');
        try {
          const nova = await api('redacao-nova-versao', {caso: casoId, requisicao_id: rid(), autor: nomeDeAutor(), id: visao.id, anterior_sha256: atual.sha256, texto: previa.texto, ...(previa.titulo !== atual.titulo ? {titulo: previa.titulo} : {}),
            ...(confirmar !== undefined ? {confirmar_reabertura: confirmar} : {})});
          controle?.concluir(); conferencia(painel, casoId, nova); Q.sugestoes?.anunciar?.(t('Nova versão registrada.'));
        } catch (e) {
          botao.disabled = false; botao.textContent = rotulo;
          if (e.result?.codigo === 'reabertura_pendente') {
            // a revisão mudou no meio do caminho: a lista de novo, com o que vale agora
            const n = Number.isInteger(e.result?.parametros?.afetadas) ? e.result.parametros.afetadas : null;
            descartarPrevia(); texto.readOnly = false; titulo.readOnly = false;
            await pedirPrevia(n === null ? t('A revisão mudou desde a prévia. Confira a lista abaixo e confirme de novo. Nada foi gravado.')
              : t(n === 1 ? 'A revisão mudou desde a prévia: esta versão apaga a revisão de 1 afirmação. Confira a lista abaixo e confirme de novo. Nada foi gravado.'
                : 'A revisão mudou desde a prévia: esta versão apaga a revisão de {n} afirmações. Confira a lista abaixo e confirme de novo. Nada foi gravado.', {n}));
          } else if (e.result?.codigo === 'confirmacao_invalida') {
            // o token não é o da prévia (formato errado ou de outro texto): a confirmação não vale; a prévia é pedida de novo, sem o nome do campo na frase
            descartarPrevia(); await pedirPrevia(t('A confirmação não vale para este texto. Revise o que muda de novo antes de enviar.'));
          } else if (e.result?.codigo === 'reconciliacao_refeita') {
            // a gravação refez a conta e o prazo cortou (B1 da Coruja sobre 105f4582): a prévia nova mostra o corte, e o que ela mostra é o que se grava
            descartarPrevia(); await pedirPrevia(t('Ao gravar, a comparação dos textos foi refeita e parou no limite de tempo, por isso nada foi gravado. Confira a prévia abaixo e envie de novo.'));
          } else if (['registro_mudou', 'conflito'].includes(e.result?.codigo)) {
            // outra pessoa gravou uma versão no meio (N1 da Coruja): a versão é recarregada, o texto e o título do rascunho ficam, e a prévia é pedida de novo contra a versão nova
            descartarPrevia();
            try {
              atual = await api('redacao-conferir', {caso: casoId, id: visao.id}); base = atual.sha256;
              await pedirPrevia(t('O texto mudou desde que você abriu: outra versão foi gravada. O seu texto foi mantido; confira o que muda contra a versão nova.'));
            } catch (e2) { aviso(erro, e2.message, true); erro.hidden = false; }
          } else { aviso(erro, e.message, true); erro.hidden = false; }
        }
      }
      revisar.addEventListener('click', () => pedirPrevia()); cancelar.addEventListener('click', () => { controle?.soltar(); conferencia(painel, casoId, atual); });
      form.addEventListener('submit', ev => ev.preventDefault());
      return form;
    }
    function conferencia(painel, casoId, visao, focoInicial) {
      const lado = element('div', undefined, 'redacao-detalhe');
      const vazio = element('p', t('Escolha uma afirmação no texto para ver o suporte e os sinais.'), 'small redacao-dica');
      lado.append(vazio);
      const recarregar = (nova, foco) => conferencia(painel, casoId, nova, foco);
      let selecionada = null;
      const escolher = a => {
        selecionada = a.id;
        for (const b of painel.querySelectorAll('.redacao-afirmacao')) b.setAttribute('aria-pressed', String(b.dataset.afirmacao === a.id));
        const detalhe = painelAfirmacao(casoId, visao, a, recarregar);
        lado.replaceChildren(detalhe);
        if (celular()) { detalhe.focus(); detalhe.scrollIntoView?.(); }  // on phones the panel sits below the text
      };
      const cabeca = element('header', undefined, 'redacao-cabeca');
      const voltar = Q.botao(t('Todos os textos')); voltar.addEventListener('click', () => lista(painel, casoId));
      const novaVersao = podeNovaVersao() ? Q.botao(t('Nova versão do texto')) : null;
      novaVersao?.addEventListener('click', () => { painel.replaceChildren(formNovaVersao(painel, casoId, visao)); painel.querySelector('textarea')?.focus(); });
      // O dossiê de verificação desta nota (Prumo; dossie.js): a versão interna completa e, depois, a de entrega. Só com o módulo e a capacidade; o data-tour é onde o tour para no passo 6.
      const dossie = window.Dossie && capaz('dossie-resumo') ? Q.botao(t('Dossiê de verificação')) : null;
      if (dossie) { dossie.dataset.tour = 'exportar'; dossie.addEventListener('click', () => window.Dossie.abrir({caso: casoId, textoId: visao.id, gatilho: dossie})); }
      const r = visao.resumo.por_estado;
      cabeca.append(voltar, ...(novaVersao ? [novaVersao] : []), ...(dossie ? [dossie] : []), Q.dado('h3', visao.titulo), element('p', [t('Versão {versao}', {versao: visao.versao}),
        contagem(visao.resumo.total, '{n} afirmação', '{n} afirmações'), t('{n} sem suporte', {n: r.sem_suporte}),
        contagem(r.suporte_parcial, '{n} parcial', '{n} parciais'), contagem(r.suportada, '{n} suportada', '{n} suportadas'),
        contagem(r.revisada_por_humano, '{n} revisada por pessoa', '{n} revisadas por pessoa')].join(' · '), 'small redacao-resumo'));
      // A barra da publicação (Prumo; dossie_publicacao.js): "Registrar a publicação" ou "Publicação registrada em 25/11 · Ver publicação". Chega depois da rede; o módulo nunca lança e devolve null sem a capacidade.
      // Quando algo muda (publicar, corrigir) ele avisa por aoMudar e a conferência é recarregada, para o aviso de "texto que mudou" e os vínculos valerem a versão de agora.
      if (window.Dossie?.botaoPublicacao) {
        const lugar = element('div', undefined, 'redacao-publicacao'); cabeca.append(lugar);
        const aoMudar = async () => { try { recarregar(await api('redacao-conferir', {caso: casoId, id: visao.id})); } catch { /* a conferência fica como está */ } };
        Promise.resolve().then(() => window.Dossie.botaoPublicacao({caso: casoId, textoId: visao.id, titulo: visao.titulo, aoMudar})).then(barra => { if (barra && lugar.isConnected !== false) lugar.append(barra); }).catch(() => {});
      }
      // A pílula "5 incompletas para o dossiê" (Prumo; dossie.js), ao lado do contador "a revisar" (ou sozinha, para quem não revisa); null sem incompletas ou sem a capacidade dossie-resumo.
      const lugarPilula = element('span', undefined, 'redacao-dossie-pilula'); let pilulaColocada = false;
      if (window.Dossie?.pilula) Promise.resolve().then(() => window.Dossie.pilula({caso: casoId, textoId: visao.id})).then(botao => { if (botao && lugarPilula.isConnected !== false) lugarPilula.append(botao); }).catch(() => {});
      // A fila "A revisar" (só de quem revisa): as afirmações da versão atual que ainda não foram conferidas por uma pessoa, na ordem do texto, e "Próxima a revisar"
      const ordem = [...visao.afirmacoes].sort((x, y) => x.inicio - y.inicio);
      const fila = ordem.filter(a => !a.revisao_humana || a.revisao_humana.decisao !== 'conferida_no_original');
      const extras = [];
      if (comConta() && capaz('redacao-revisar')) {
        const barra = element('div', undefined, 'redacao-fila');
        const pilula = element('span', fila.length ? t('{n} a revisar', {n: fila.length}) : t('Nenhuma afirmação a revisar nesta versão.'), 'redacao-fila-contador');
        const anuncio = element('p', '', 'small redacao-fila-anuncio'); anuncio.setAttribute('role', 'status');
        barra.append(pilula, lugarPilula); pilulaColocada = true;
        if (fila.length) {
          const proxima = Q.botao(t('Próxima a revisar'));
          proxima.addEventListener('click', () => {
            const depois = fila.filter(a => a.inicio > (ordem.find(x => x.id === selecionada)?.inicio ?? -1));
            const alvo = depois[0];
            if (!alvo) { anuncio.textContent = t('Nada mais a revisar nesta versão.'); return; }
            anuncio.textContent = '';
            escolher(alvo); const trecho = painel.querySelector(`.redacao-afirmacao[data-afirmacao="${alvo.id}"]`); trecho?.focus?.();
          });
          barra.append(proxima);
        }
        barra.append(anuncio); extras.push(barra);
      }
      // O pedido do editor cuja frase saiu do texto ou foi reescrita sem ligação: o servidor não distingue as duas, e o pedido segue aberto até o editor revisá-lo
      if (visao.pedidos_sem_frase?.length) {
        const sem = element('section', undefined, 'redacao-sem-frase');
        sem.append(element('h4', t('Frase retirada ou reescrita')), element('p', t('O pedido segue aberto, ligado à frase original, até o editor revisá-lo.'), 'small'));
        for (const p of visao.pedidos_sem_frase) sem.append(blocoDoPedido(p, p.frase_origem));
        extras.push(sem);
      }
      if (!pilulaColocada) extras.push(lugarPilula);
      const semTipo = visao.afirmacoes.filter(a => (a.faltam_no_enunciado || []).includes('tipo_de_enunciado')).length;
      if (semTipo) extras.push(element('p', t(semTipo === 1 ? '{n} afirmação sem tipo de enunciado' : '{n} afirmações sem tipo de enunciado', {n: semTipo}), 'redacao-fila-contador redacao-sem-tipo'));
      const grade = element('div', undefined, 'redacao-grade');
      grade.append(textoMarcado(visao, escolher), lado);
      painel.replaceChildren(cabeca, ...extras, element('p', t(visao.aviso), 'small quadro-aviso'), legenda(), grade);
      const alvo = focoInicial && visao.afirmacoes.find(a => a.id === focoInicial);
      if (alvo) escolher(alvo);
      irParaAfirmacao = ({caso, textoId, identificador, justificar} = {}) => {
        if (painel.isConnected === false || (caso && caso !== casoId) || (textoId && textoId !== visao.id)) return;
        const frase = visao.afirmacoes.find(a => a.identificador === identificador); if (!frase) return;
        escolher(frase);
        // o diálogo do dossiê devolve o foco ao botão que o abriu ao fechar: o foco da frase vem depois
        setTimeout(() => {
          const trecho = painel.querySelector(`.redacao-afirmacao[data-afirmacao="${frase.id}"]`);
          trecho?.scrollIntoView?.({block: 'center'});
          const alvoDoFoco = (justificar && painel.querySelector('.redacao-justificativa select, .redacao-justificativa textarea, .redacao-justificativa button')) || trecho;
          alvoDoFoco?.focus?.();
        }, 0);
      };
    }
    function formNovo(painel, casoId) {
      const form = element('form', undefined, 'redacao-form');
      const titulo = element('input'); titulo.required = true; titulo.maxLength = 300;
      const texto = element('textarea'); texto.required = true; texto.rows = 8; texto.maxLength = 50000;
      const autor = element('input'); autor.maxLength = 120;
      const enviar = element('button', t('Conferir este texto')); enviar.type = 'submit';
      const retorno = element('p', '', 'small');
      form.append(element('h4', t('Novo texto para conferir')), rotulado('Título', titulo), rotulado('Texto da reportagem', texto));
      if (!comConta()) { autor.required = true; form.append(rotulado('Seu nome', autor)); }
      form.append(enviar, retorno);
      form.addEventListener('submit', async evento => {
        evento.preventDefault(); enviar.disabled = true; aviso(retorno, t('Dividindo o texto em afirmações…'));
        try {
          const visao = await api('redacao-criar', {caso: casoId, requisicao_id: rid(), autor: autor.value, titulo: titulo.value, texto: texto.value});
          conferencia(painel, casoId, visao);
        } catch (erro) { aviso(retorno, erro.message, true); enviar.disabled = false; }
      });
      return form;
    }
    async function lista(painel, casoId, vigente = () => true) {
      const dados = await api('redacao-listar', {caso: casoId});
      if (!vigente()) return;
      const corpo = [];
      if (dados.textos.length) {
        const ul = element('ul', undefined, 'quadro-lista redacao-textos');
        for (const item of dados.textos) {
          const li = element('li'), abrir = Q.botao(item.titulo);
          abrir.setAttribute('translate', 'no');
          abrir.addEventListener('click', async () => {
            Q.estado(painel, 'carregando', t('Carregando a conferência…'));
            try { conferencia(painel, casoId, await api('redacao-conferir', {caso: casoId, id: item.id})); }
            catch (erro) { Q.estado(painel, 'erro', erro.message); }
          });
          li.append(abrir, element('p', [t('Versão {versao}', {versao: item.versao}),
            contagem(item.resumo.total, '{n} afirmação', '{n} afirmações')].join(' · '), 'small'));
          ul.append(li);
        }
        corpo.push(ul);
      } else corpo.push(Q.estado(element('div'), 'vazio', t('Nenhum texto desta apuração foi enviado para conferência.'), {titulo: t('Nenhum texto em conferência'), acao: {rotulo: t('Abrir o caderno'), aoClicar: () => window.areaMesa?.ir('apuracao')}}));
      if (dados.divergentes?.length) corpo.push(element('p', t('{n} textos com histórico divergente ficaram de fora.', {n: dados.divergentes.length}), 'notice'));
      painel.replaceChildren(...corpo, ...(capaz('redacao-criar') ? [formNovo(painel, casoId)] : []));
    }
    Q.registrarAba({id: 'redacao', rotulo: t('Conferência do texto'), carregar: Q.quadro('conferencia_redacao', lista)});

    // --- Item 9: interviews and information requests -----------------------------------------
    function formPreparar(casoId, lacuna, recarregar) {
      const form = element('form', undefined, 'redacao-form'); form.hidden = true;
      const tipo = opcoes(TIPOS, 'Escolha o tipo de contato'); tipo.required = true;
      const destinatario = element('input'); destinatario.required = true; destinatario.maxLength = 200;
      const responsavel = element('input'); responsavel.required = true; responsavel.maxLength = 120;
      const prazo = element('input'); prazo.type = 'date';
      const autor = element('input'); autor.maxLength = 120;
      const enviar = element('button', t('Preparar pergunta')); enviar.type = 'submit';
      const retorno = element('p', '', 'small');
      form.append(rotulado('Tipo de contato', tipo), rotulado('Destinatário', destinatario), rotulado('Responsável pelo contato', responsavel),
        rotulado('Prazo (opcional)', prazo));
      if (!comConta()) { autor.required = true; form.append(rotulado('Seu nome', autor)); }
      form.append(enviar, retorno);
      form.addEventListener('submit', async evento => {
        evento.preventDefault(); enviar.disabled = true; aviso(retorno, t('Preparando…'));
        try {
          // With an account the server takes the author from it: the browser sends no name of its own.
          await api('entrevistas-preparar', {caso: casoId, requisicao_id: rid(), autor: comConta() ? '' : autor.value, origem: lacuna.origem,
            tipo: tipo.value, destinatario: destinatario.value, responsavel: responsavel.value, prazo: prazo.value || null});
          recarregar();
        } catch (erro) { aviso(retorno, erro.message, true); enviar.disabled = false; }
      });
      return form;
    }
    // O formulário abre embaixo do botão, muitas vezes fora da janela: abrir leva o foco ao primeiro campo e rola até ele.
    function abrirAbaixo(abrir, form) {
      abrir.setAttribute('aria-expanded', 'false');
      abrir.addEventListener('click', () => {
        form.hidden = !form.hidden; abrir.setAttribute('aria-expanded', String(!form.hidden));
        if (!form.hidden) { form.querySelector('select, input, textarea')?.focus(); form.scrollIntoView?.({block: 'nearest'}); }
      });
    }
    function itemLacuna(casoId, lacuna, recarregar) {
      const li = element('li', undefined, 'quadro-lacuna');
      li.append(Q.dado('p', lacuna.motivo.lacuna), element('p', t(ORIGENS[lacuna.motivo.origem_lacuna] || lacuna.motivo.origem_lacuna), 'small'),
        Q.dado('p', lacuna.motivo.contexto, 'small'),
        element('p', contagem(lacuna.evidencias.length, '{n} evidência motiva esta lacuna', '{n} evidências motivam esta lacuna'), 'small'));
      if (lacuna.pergunta_id) li.append(element('p', t('Pergunta preparada · {situacao}', {situacao: t(SITUACOES[lacuna.situacao] || lacuna.situacao)}), 'quadro-selo'));
      else {
        const form = formPreparar(casoId, lacuna, recarregar), abrir = Q.botao(t('Preparar pergunta'));
        abrirAbaixo(abrir, form);
        li.append(abrir, form);
      }
      return li;
    }
    function formResposta(casoId, pergunta, recarregar) {
      const form = element('form', undefined, 'redacao-form'); form.hidden = true;
      const situacao = opcoes({respondida: SITUACOES.respondida, parcial: SITUACOES.parcial, sem_resposta: SITUACOES.sem_resposta}, 'Escolha a situação');
      situacao.required = true;
      const fonte = element('fieldset', undefined, 'redacao-fonte');
      const documento = element('select'), localizador = element('input'), trecho = element('textarea'), pagina = element('input');
      const manual = element('input'); manual.type = 'checkbox';
      pagina.type = 'number'; pagina.min = '1'; trecho.rows = 4; localizador.maxLength = 300;
      const marca = element('label', undefined, 'redacao-opcao'); marca.append(manual, element('span', t('Transcrição manual conferida no original')));
      fonte.append(element('legend', t('Trecho do documento da resposta')), rotulado('Documento já cadastrado', documento),
        rotulado('Página do PDF (se for PDF)', pagina), rotulado('Localização no documento', localizador), rotulado('Trecho', trecho), marca);
      fonte.hidden = true;
      const obs = element('textarea'); obs.rows = 2; obs.maxLength = 2000;
      const autor = element('input'); autor.maxLength = 120;
      const enviar = element('button', t('Registrar resposta')); enviar.type = 'submit';
      const retorno = element('p', '', 'small');
      let origem = null;
      situacao.addEventListener('change', async () => {
        fonte.hidden = !['respondida', 'parcial'].includes(situacao.value);
        if (!fonte.hidden && !origem) {
          try {
            const docs = await api('caderno-documentos', {caso: casoId});
            origem = docs.origem_id;
            documento.replaceChildren(new Option(t('Escolha o documento'), ''),
              ...docs.documentos.map(d => new Option(d.nome_recebido, `${d.documento_id}|${d.sha256}`)));
          } catch (erro) { aviso(retorno, erro.message, true); }
        }
      });
      form.append(rotulado('Situação da resposta', situacao), fonte, rotulado('Observação (opcional)', obs));
      if (!comConta()) { autor.required = true; form.append(rotulado('Seu nome', autor)); }
      form.append(enviar, retorno);
      form.addEventListener('submit', async evento => {
        evento.preventDefault();
        if (!situacao.value) { aviso(retorno, t('Escolha a situação da resposta.'), true); return; }
        const pedido = {caso: casoId, requisicao_id: rid(), autor: autor.value, id: pergunta.id, anterior_sha256: pergunta.sha256,
          situacao: situacao.value, observacao_resposta: obs.value};
        if (!fonte.hidden) {
          const [documento_id, documento_sha256] = documento.value.split('|');
          pedido.resposta = {origem_id: origem, documento_id, documento_sha256, pagina_pdf: pagina.value ? Number(pagina.value) : null,
            localizador: localizador.value, trecho: trecho.value, transcricao_manual: !!manual.checked};
        }
        enviar.disabled = true; aviso(retorno, t('Registrando…'));
        try { await api('entrevistas-responder', pedido); recarregar(); }
        catch (erro) { aviso(retorno, erro.message, true); enviar.disabled = false; }
      });
      return form;
    }
    function itemPergunta(casoId, p, selecionadas, recarregar) {
      const li = element('li', undefined, 'redacao-pergunta');
      li.dataset.pergunta = p.id;
      const marcar = element('input'); marcar.type = 'checkbox'; marcar.value = p.id;
      marcar.addEventListener('change', () => { if (marcar.checked) selecionadas.add(p.id); else selecionadas.delete(p.id); });
      const escolha = element('label', undefined, 'redacao-opcao'); escolha.append(marcar, element('span', t('Incluir na exportação')));
      const d = p.diligencia;
      li.append(Q.dado('h4', p.pergunta),
        element('p', t('Situação: {situacao}', {situacao: t(SITUACOES[p.situacao] || p.situacao)}), `quadro-selo situacao-${p.situacao}`));
      if (d.disponivel) {
        const contato = element('p', undefined, 'small');
        contato.append(element('span', `${t(TIPOS[d.tipo] || 'Diligência')} · `), Q.dado('span', d.destinatario || ''),
          element('span', ` · ${d.prazo ? t('prazo {prazo}', {prazo: d.prazo}) : t('sem prazo')}`));
        li.append(contato);
      } else li.append(element('p', t('Diligência indisponível: {erro}', {erro: d.erro}), 'notice'));
      li.append(Q.dado('p', p.motivo.lacuna, 'small'));
      if (p.evidencias.length) {
        const ev = element('details'); ev.append(element('summary', t('Evidências que motivam a pergunta ({n})', {n: p.evidencias.length})));
        const lista = element('ul', undefined, 'quadro-lista'); for (const v of p.evidencias) lista.append(Q.evidencia(casoId, v));
        ev.append(lista); li.append(ev);
      }
      for (const r of p.respostas) {
        const caixa = element('div', undefined, 'redacao-resposta');
        caixa.append(element('p', t('Resposta: {situacao}', {situacao: t(SITUACOES[r.situacao] || r.situacao)}), 'small'));
        if (r.observacao) caixa.append(Q.dado('p', r.observacao, 'small'));
        if (r.fonte) caixa.append(Q.evidencia(casoId, {referencia: r.referencia, estado: r.fonte.estado, evidencia: r.fonte.evidencia,
          erro: r.fonte.erro, suporte: 'nao_revisado', natureza: 'pendencia', localizador: r.fonte.evidencia?.localizador || {}}, 'div'));
        li.append(caixa);
      }
      const form = formResposta(casoId, p, recarregar), abrir = Q.botao(t('Registrar resposta recebida'));
      abrirAbaixo(abrir, form);
      li.append(escolha, abrir, form);
      return li;
    }
    function exportacao(casoId, selecionadas) {
      const caixa = element('section', undefined, 'redacao-exportar');
      const retorno = element('p', '', 'small'), saida = element('pre', '', 'redacao-markdown'); saida.hidden = true;
      saida.setAttribute('translate', 'no');
      const link = element('a', t('Baixar o arquivo Markdown')); link.hidden = true;
      let endereco = null;  // one blob URL at a time: the previous export is released before a new one
      const liberar = () => { if (endereco) URL.revokeObjectURL(endereco); endereco = null; };
      const exportar = async formato => {
        if (!selecionadas.size) { aviso(retorno, t('Marque ao menos uma pergunta para exportar.'), true); return; }
        try {
          const dados = await api('entrevistas-exportar', {caso: casoId, ids: [...selecionadas], formato});
          saida.textContent = dados.markdown; saida.hidden = false;
          liberar();
          endereco = URL.createObjectURL(new Blob([dados.markdown], {type: 'text/markdown'}));
          link.href = endereco; link.download = dados.nome_arquivo; link.hidden = false;
          aviso(retorno, formato === 'pauta' ? t('Pauta interna gerada: não envie à fonte.') : t('Pedido gerado só com as perguntas.'));
        } catch (erro) { aviso(retorno, erro.message, true); }
      };
      const pauta = Q.botao(t('Exportar pauta interna')), pedido = Q.botao(t('Exportar texto do pedido'));
      pauta.addEventListener('click', () => exportar('pauta')); pedido.addEventListener('click', () => exportar('pedido'));
      caixa.append(element('h4', t('Exportar em Markdown')), pauta, pedido, retorno, link, saida);
      return caixa;
    }
    async function entrevistas(painel, casoId, vigente = () => true) {
      const [lacunas, perguntas] = await Promise.all([api('entrevistas-lacunas', {caso: casoId}), api('entrevistas-listar', {caso: casoId})]);
      if (!vigente()) return;
      const recarregar = () => entrevistas(painel, casoId);
      const blocoLacunas = element('section', undefined, 'redacao-lacunas');
      blocoLacunas.append(element('h3', t('Lacunas ({n})', {n: lacunas.lacunas.length})), element('p', t(lacunas.aviso), 'small quadro-aviso'));
      const ul = element('ul', undefined, 'quadro-lista');
      for (const l of lacunas.lacunas) ul.append(itemLacuna(casoId, l, recarregar));
      if (!lacunas.lacunas.length) ul.append(element('li', t('Nenhuma lacuna aberta nesta apuração.'), 'small quadro-vazio'));
      blocoLacunas.append(ul);
      const selecionadas = new Set();
      const blocoPerguntas = element('section', undefined, 'redacao-perguntas');
      blocoPerguntas.append(element('h3', t('Entrevistas e pedidos ({n})', {n: perguntas.perguntas.length})));
      const lista = element('ul', undefined, 'quadro-lista');
      for (const p of perguntas.perguntas) lista.append(itemPergunta(casoId, p, selecionadas, recarregar));
      if (!perguntas.perguntas.length) lista.append(element('li', t('Nenhuma pergunta preparada ainda.'), 'small quadro-vazio'));
      blocoPerguntas.append(lista);
      if (perguntas.perguntas.length) blocoPerguntas.append(exportacao(casoId, selecionadas));
      painel.replaceChildren(blocoLacunas, blocoPerguntas);
    }
    Q.registrarAba({id: 'entrevistas', rotulo: t('Entrevistas e pedidos'), carregar: Q.quadro('entrevistas', entrevistas)});
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
