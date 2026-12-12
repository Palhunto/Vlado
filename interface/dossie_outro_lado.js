'use strict';
// Dossiê de verificação, o outro lado (R-DOS-5; docs/design/componentes.md#dossie; contrato: CONTRATO_DOSSIE.md, D1(e)): o bloco «Outro lado» de cada afirmação, com os contatos ligados a ela
// (quem foi procurado, quando, por qual canal, o prazo dado, a resposta literal ou o resumo, «Sem resposta até …» e como a resposta entrou na matéria), «Ligar um contato» e o registro do contato
// de um pedido do tipo «Outro lado». O contato é registrado uma vez, em Pedidos e prazos, e ligado a quantas afirmações couber. Sem contato ligado a tela diz «Sem registro de busca do outro lado.».
// Ganchos: `await Dossie.blocoOutroLado({caso, afirmacao})` (o painel da afirmação; `afirmacao` = {identificador: 'AF-…'}) e `await Dossie.registroOutroLado({caso, diligencia})` (o cartão do pedido).
// A tela não inventa data nem resposta: mostra o que o servidor guardou; uma resposta registrada não se apaga (corrigir acrescenta, e a anterior continua no histórico).
(() => {
  const D = window.Dossie;
  if (!D) return;
  const {t, no, botao, aviso, campo, entrada, area, lista, FUSOS, campoAutor, nomeNoLugar, falhaDe, quandoDe, dataBr, rid, pode} = D;

  const CANAIS = () => [['email', t('E-mail')], ['telefone', t('Telefone')], ['mensagem', t('Mensagem')], ['presencial', t('Presencial')], ['oficio', t('Ofício')], ['formulario', t('Formulário')], ['outro', t('Outro')]];
  const canalDe = c => { const achado = CANAIS().find(x => x[0] === c.canal); return c.canal === 'outro' ? (c.canal_outro || t('Outro')) : achado ? achado[1] : String(c.canal || ''); };
  const dado = texto => { const c = no('span', texto, 'dossie-trecho'); c.setAttribute('translate', 'no'); return c; };

  // ---------- Um contato ----------
  function cartao(c, {aoCorrigir} = {}) {
    const caixa = no('li', undefined, 'dossie-contato');
    const quem = c.contato?.quem || '—';
    const titulo = no('p', undefined, 'dossie-contato-titulo'); titulo.append(no('strong', quem), ' · ', canalDe(c));
    caixa.append(titulo, no('p', t('Procurado em {quando}', {quando: quandoDe(c.contatado_em)}), 'small'));
    if (c.contato?.prazo) caixa.append(no('p', t('Prazo dado: {data}', {data: dataBr(c.contato.prazo)}), 'small'));
    if (c.situacao === 'respondeu' && c.resposta) {
      caixa.append(no('p', `✓ ${t('Respondeu em {data}', {data: dataBr(c.resposta.recebida_em)})} · ${c.resposta.forma === 'resumo' ? t('Resumo') : t('Resposta literal')}`, 'dossie-estado-ok'));
      const q = no('p', undefined, 'dossie-resposta'); q.append(dado(`“${c.resposta.texto}”`)); caixa.append(q);
      const anteriores = (c.respostas || []).filter(r => !r.vigente);
      for (const r of anteriores) caixa.append(no('p', t('Resposta anterior de {quem} ({data}): “{texto}”', {quem: r.registrada_por || '—', data: dataBr(r.recebida_em), texto: r.texto}), 'small dossie-nota'));
      if (c.uso_na_materia) caixa.append(no('p', t('Na matéria: {uso}', {uso: c.uso_na_materia}), 'small'));
    } else if (c.situacao === 'sem_resposta') caixa.append(no('p', `○ ${t('Sem resposta até {data}', {data: dataBr(c.sem_resposta_ate)})}`, 'dossie-estado-aviso'));
    else caixa.append(no('p', `○ ${t('Aguardando resposta')}`, 'dossie-estado-aviso'));
    if (aoCorrigir && pode('outro-lado-registrar')) caixa.append(botao(t('Corrigir o registro'), 'secondary', () => aoCorrigir(c)));
    return caixa;
  }

  // ---------- O formulário do contato (registrar ou corrigir) ----------
  function formulario({caso, diligencia, atual, aoSalvar, aoCancelar}) {
    const f = {
      canal: campo(t('Canal'), lista(CANAIS(), atual?.canal || 'email')), canalOutro: campo(t('Qual canal'), entrada('text', 100)),
      data: campo(t('Data do contato'), entrada('date')), hora: campo(t('Hora do contato'), entrada('time')), fuso: campo(t('Fuso'), lista(FUSOS(), atual?.contatado_em?.fuso || 'America/Sao_Paulo')),
      forma: campo(t('A resposta é'), lista([['literal', t('Literal (colada como veio)')], ['resumo', t('Resumo (com as suas palavras)')]], atual?.resposta?.forma || 'literal')),
      texto: campo(t('Resposta'), area(0, 4)), recebida: campo(t('Data em que chegou'), entrada('date')), semResposta: campo(t('Sem resposta até'), entrada('date')),
      uso: campo(t('Como a resposta entrou na matéria (opcional)'), area(1000, 2)),
    };
    f.canalOutro.controle.value = atual?.canal_outro || ''; f.data.controle.value = atual?.contatado_em?.data || ''; f.hora.controle.value = atual?.contatado_em?.hora || '';
    f.texto.controle.value = atual?.resposta?.texto || ''; f.recebida.controle.value = atual?.resposta?.recebida_em || ''; f.semResposta.controle.value = atual?.sem_resposta_ate || ''; f.uso.controle.value = atual?.uso_na_materia || '';
    const respondeu = Boolean(atual?.resposta);
    const situacao = campo(t('Situação'), lista([['aguardando', t('Ainda aguardando')], ['respondeu', t('Respondeu')], ['sem_resposta', t('Sem resposta até uma data')]],
      atual?.situacao === 'sem_resposta' ? 'sem_resposta' : respondeu ? 'respondeu' : 'aguardando'));
    if (respondeu) { for (const o of [...situacao.controle.querySelectorAll('option')]) if (o.value !== 'respondeu') o.disabled = true; }   // uma resposta registrada não se apaga
    const form = no('form', undefined, 'dossie-form');
    const autor = campoAutor(), estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    const enviar = botao(t('Salvar o contato'), '', () => salvar());
    form.addEventListener('submit', evento => { evento.preventDefault(); salvar(); });
    const quando = no('div', undefined, 'dossie-duas'); quando.append(f.data.caixa, f.hora.caixa);
    const resposta = no('div', undefined, 'dossie-form'); resposta.append(f.forma.caixa, f.texto.caixa, f.recebida.caixa, f.uso.caixa);
    form.append(no('p', t('Contato com {quem}', {quem: diligencia?.destinatario || atual?.contato?.quem || '—'}), 'dossie-contato-titulo'), f.canal.caixa, f.canalOutro.caixa, quando, f.fuso.caixa, situacao.caixa, resposta, f.semResposta.caixa, autor.elemento, estado,
      Object.assign(no('div', undefined, 'dossie-acoes'), {}));
    form.lastChild.append(enviar, botao(t('Cancelar'), 'secondary', aoCancelar));
    const mostrar = () => {
      f.canalOutro.caixa.hidden = f.canal.controle.value !== 'outro';
      resposta.hidden = situacao.controle.value !== 'respondeu'; f.semResposta.caixa.hidden = situacao.controle.value !== 'sem_resposta';
    };
    f.canal.controle.addEventListener('change', mostrar); situacao.controle.addEventListener('change', mostrar); mostrar();
    const vazio = c => c.erro(c.controle.value.trim() ? '' : t('Preencha este campo.'));
    let tentativa = null;
    async function salvar() {
      if (enviar.getAttribute('aria-disabled') === 'true') return;
      const s = situacao.controle.value, erros = [vazio(f.data), vazio(f.hora)];
      if (f.canal.controle.value === 'outro') erros.push(vazio(f.canalOutro)); else f.canalOutro.erro('');
      if (s === 'respondeu') erros.push(vazio(f.texto), vazio(f.recebida)); else { f.texto.erro(''); f.recebida.erro(''); }
      if (s === 'sem_resposta') erros.push(vazio(f.semResposta)); else f.semResposta.erro('');
      if (f.data.controle.value && s === 'respondeu' && f.recebida.controle.value && f.recebida.controle.value < f.data.controle.value) erros.push(f.recebida.erro(t('A resposta não pode ter chegado antes do contato.')));
      if (f.data.controle.value && s === 'sem_resposta' && f.semResposta.controle.value && f.semResposta.controle.value < f.data.controle.value) erros.push(f.semResposta.erro(t('Esta data não pode ser antes do contato.')));
      erros.push(autor.conferir());   // modo local: o nome é obrigatório (o servidor recusa sem ele)
      if (erros.some(Boolean)) { form.querySelector('[aria-invalid="true"]')?.focus?.(); return; }
      const contatado = {data: f.data.controle.value, hora: f.hora.controle.value, fuso: f.fuso.controle.value};
      const nova = s === 'respondeu' ? {forma: f.forma.controle.value, texto: f.texto.controle.value.trim(), recebida_em: f.recebida.controle.value} : null;
      const corpo = {caso, requisicao_id: (tentativa = tentativa || rid())};
      if (atual) {
        // a correção leva só o que mudou (o servidor recusa «nada mudou»); uma resposta nova acrescenta, e a anterior continua no histórico
        corpo.id = atual.id; corpo.anterior_sha256 = atual.sha256;
        const canal = f.canal.controle.value;
        if (canal !== atual.canal || (canal === 'outro' && f.canalOutro.controle.value.trim() !== (atual.canal_outro || ''))) { corpo.canal = canal; if (canal === 'outro') corpo.canal_outro = f.canalOutro.controle.value.trim(); }
        if (contatado.data !== atual.contatado_em.data || contatado.hora !== atual.contatado_em.hora || contatado.fuso !== atual.contatado_em.fuso) corpo.contatado_em = contatado;
        if (nova && (!atual.resposta || nova.forma !== atual.resposta.forma || nova.texto !== atual.resposta.texto || nova.recebida_em !== atual.resposta.recebida_em)) { corpo.resposta = nova; if (atual.sem_resposta_ate) corpo.sem_resposta_ate = null; }
        if (s === 'sem_resposta' && f.semResposta.controle.value !== atual.sem_resposta_ate) corpo.sem_resposta_ate = f.semResposta.controle.value;
        if (nova && f.uso.controle.value.trim() !== (atual.uso_na_materia || '')) corpo.uso_na_materia = f.uso.controle.value.trim();
      } else {
        corpo.diligencia_id = diligencia.id; corpo.canal = f.canal.controle.value; if (corpo.canal === 'outro') corpo.canal_outro = f.canalOutro.controle.value.trim();
        corpo.contatado_em = contatado;
        if (nova) { corpo.resposta = nova; if (f.uso.controle.value.trim()) corpo.uso_na_materia = f.uso.controle.value.trim(); }
        if (s === 'sem_resposta') corpo.sem_resposta_ate = f.semResposta.controle.value;
        if (diligencia.afirmacoes?.length) corpo.afirmacoes = diligencia.afirmacoes;
      }
      if (autor.valor()) corpo.autor = autor.valor();
      enviar.setAttribute('aria-disabled', 'true'); enviar.setAttribute('aria-busy', 'true'); estado.replaceChildren();
      try { aoSalvar(await api('outro-lado-registrar', corpo)); }
      catch (erro) {
        if (!erro?.rede) tentativa = null;
        estado.replaceChildren(aviso(falhaDe(erro), 'erro'));
        enviar.removeAttribute('aria-disabled'); enviar.removeAttribute('aria-busy');
      }
    }
    return form;
  }

  const avisarMudanca = caso => { window.dispatchEvent(new CustomEvent('dossie-outro-lado-mudou', {detail: {caso}})); D.mudou(caso, null); };
  const todos = caso => api('outro-lado-listar', {caso});
  const identificadorDe = afirmacao => (typeof afirmacao === 'string' ? afirmacao : afirmacao?.identificador);

  // ---------- O bloco da afirmação ----------
  // `await Dossie.blocoOutroLado({caso, afirmacao})`. Nunca lança.
  async function blocoOutroLado({caso, afirmacao} = {}) {
    try {
      caso = caso || window.contextoCaso?.();
      const id = identificadorDe(afirmacao);
      if (!caso || !id || !pode('outro-lado-listar')) return null;
      const caixa = no('section', undefined, 'dossie-outro-lado'); caixa.setAttribute('aria-label', t('Outro lado'));
      const desenhar = async () => {
        let ligados;
        try { ligados = (await api('outro-lado-listar', {caso, afirmacao: id})).contatos || []; } catch (erro) { caixa.replaceChildren(no('h4', t('Outro lado'), 'dossie-subtitulo'), aviso(falhaDe(erro), 'erro')); return; }
        const corpo = no('div', undefined, 'dossie-outro-lado-corpo');
        const voltar = () => desenhar();
        const abrirForm = (props) => { corpo.replaceChildren(formulario({caso, ...props, aoCancelar: voltar, aoSalvar: () => { avisarMudanca(caso); desenhar(); }})); corpo.querySelector('select,input')?.focus?.(); };
        caixa.replaceChildren(no('h4', t('Outro lado'), 'dossie-subtitulo'), corpo);
        if (!ligados.length) corpo.append(no('p', t('Sem registro de busca do outro lado.'), 'dossie-nota'));
        else { const ul = no('ul', undefined, 'dossie-vinculos'); for (const c of ligados) ul.append(cartao(c, {aoCorrigir: atual => abrirForm({atual})})); corpo.append(ul); }
        if (pode('outro-lado-registrar')) corpo.append(botao(t('Ligar um contato'), 'secondary', () => abrirEscolha(corpo, {caso, id, ligados, abrirForm, voltar})));
      };
      await desenhar();
      let vista = false;
      const ligada = () => (typeof caixa.isConnected === 'boolean' ? caixa.isConnected : document.body.contains(caixa));
      const recarregar = evento => {
        if (ligada()) vista = true; else if (vista) { window.removeEventListener('dossie-outro-lado-mudou', recarregar); return; }   // o bloco saiu da tela: o ouvinte sai com ele
        if (!evento.detail?.caso || evento.detail.caso === caso) desenhar();
      };
      window.addEventListener('dossie-outro-lado-mudou', recarregar);
      return caixa;
    } catch (_) { return null; }
  }

  // «Ligar um contato»: um contato que a apuração já tem (e que ainda não está nesta afirmação) ou o contato de um pedido «Outro lado» que ainda não foi registrado
  async function abrirEscolha(corpo, {caso, id, ligados, abrirForm, voltar}) {
    corpo.replaceChildren(no('p', t('Carregando…'), 'small'));
    let contatos = [], pedidos = [];
    try {
      const todosOsContatos = (await todos(caso)).contatos || [];
      contatos = todosOsContatos.filter(c => !(c.afirmacoes || []).includes(id));
      const registrados = new Set(todosOsContatos.map(c => c.diligencia_id));
      if (pode('diligencias-listar')) pedidos = ((await api('diligencias-listar', {caso})).resultados || []).filter(x => x.diligencia?.tipo === 'outro_lado' && !registrados.has(x.id));
    } catch (erro) { corpo.replaceChildren(aviso(falhaDe(erro), 'erro'), botao(t('Voltar'), 'secondary', voltar)); return; }
    const ul = no('ul', undefined, 'dossie-vinculos'), estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    for (const c of contatos) {
      const li = no('li', undefined, 'dossie-vinculo');
      // modo local: a correção guarda quem ligou; vai o nome guardado e, sem ele, o campo «Seu nome» aparece nesta linha (B1 da Coruja em 5e3c03a0)
      const quem = nomeNoLugar(li);
      li.append(no('strong', c.contato?.quem || '—'), no('span', `${canalDe(c)} · ${t('Procurado em {quando}', {quando: quandoDe(c.contatado_em)})}`, 'small dossie-nota'),
        botao(t('Ligar a esta afirmação'), 'secondary', async () => {
          const nome = quem.nome(); if (nome === null) return;
          const corpo = {caso, requisicao_id: rid(), id: c.id, anterior_sha256: c.sha256, afirmacoes: [...(c.afirmacoes || []), id]};
          if (nome) corpo.autor = nome;
          try { await api('outro-lado-registrar', corpo); avisarMudanca(caso); voltar(); }
          catch (erro) { estado.replaceChildren(aviso(falhaDe(erro), 'erro')); }
        }));
      ul.append(li);
    }
    for (const p of pedidos) {
      const li = no('li', undefined, 'dossie-vinculo');
      li.append(no('strong', p.diligencia.destinatario || p.diligencia.acao), no('span', t('Pedido ainda sem o registro do contato'), 'small dossie-nota'),
        botao(t('Registrar o contato'), 'secondary', () => abrirForm({diligencia: {id: p.id, destinatario: p.diligencia.destinatario, afirmacoes: [id]}})));
      ul.append(li);
    }
    corpo.replaceChildren(no('p', t('Escolha um contato que já foi procurado, ou registre o de um pedido do tipo «Outro lado».'), 'small dossie-nota'));
    if (ul.children.length) corpo.append(ul); else corpo.append(no('p', t('Nenhum contato para ligar. Para procurar uma pessoa nova, crie um pedido do tipo «Outro lado» em Pedidos e prazos.'), 'small'));
    corpo.append(estado, botao(t('Voltar'), 'secondary', voltar));
  }

  // ---------- O cartão do pedido «Outro lado» ----------
  // `await Dossie.registroOutroLado({caso, diligencia})`: o registro do contato desse pedido (ou «Registrar o contato»). `diligencia` = {id, destinatario}. Nunca lança.
  async function registroOutroLado({caso, diligencia} = {}) {
    try {
      caso = caso || window.contextoCaso?.();
      if (!caso || !diligencia?.id || !pode('outro-lado-listar')) return null;
      const caixa = no('div', undefined, 'dossie-outro-lado');
      const desenhar = async () => {
        let atual;
        try { atual = ((await todos(caso)).contatos || []).find(c => c.diligencia_id === diligencia.id); } catch (erro) { caixa.replaceChildren(aviso(falhaDe(erro), 'erro')); return; }
        const voltar = () => desenhar();
        const abrirForm = props => { caixa.replaceChildren(formulario({caso, diligencia, ...props, aoCancelar: voltar, aoSalvar: () => { avisarMudanca(caso); desenhar(); }})); caixa.querySelector('select,input')?.focus?.(); };
        if (atual) { const ul = no('ul', undefined, 'dossie-vinculos'); ul.append(cartao(atual, {aoCorrigir: c => abrirForm({atual: c})}));
          caixa.replaceChildren(ul, ...(atual.afirmacoes?.length ? [no('p', t('Ligado a: {ids}', {ids: atual.afirmacoes.join(', ')}), 'small dossie-nota')] : [no('p', t('Ainda não está ligado a nenhuma afirmação.'), 'small dossie-nota')])); }
        else {
          caixa.replaceChildren(no('p', t('Sem registro do contato.'), 'dossie-nota'));
          if (pode('outro-lado-registrar')) caixa.append(botao(t('Registrar o contato'), 'secondary', () => abrirForm({})));
        }
      };
      await desenhar();
      return caixa;
    } catch (_) { return null; }
  }

  D.blocoOutroLado = blocoOutroLado;
  D.registroOutroLado = registroOutroLado;
})();
