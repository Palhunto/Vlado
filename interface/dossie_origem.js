'use strict';
// Dossiê de verificação, de onde veio cada documento (R-DOS-1; docs/design/componentes.md#dossie; contrato: CONTRATO_DOSSIE.md, D1(a)): o campo «Origem» do documento, com os quatro tipos
// (download, resposta de LAI, remetente institucional, fonte protegida), a sugestão do registro de downloads (a pessoa confirma; a sugestão não é registro) e a correção.
// Gancho: `await Dossie.campoOrigem({caso, documento})` (o cartão do documento). A origem não registrada aparece como tal, nunca inventada. Marcar «fonte protegida» tira o nome do arquivo de toda
// a Mesa e não se desfaz nesta versão (a tela pede a confirmação e não oferece sair dela); o evento 'dossie-origem-mudou' diz à Mesa que o nome do documento pode ter mudado.
(() => {
  const D = window.Dossie;
  if (!D) return;
  const {t, no, botao, aviso, campo, entrada, area, lista, FUSOS, campoAutor, nomeNoLugar, falhaDe, quandoDe, dataBr, emBrasilia, rid, pode} = D;

  // O que a lista de origens do servidor diz de cada documento: uma chamada por apuração, repetida só quando algo muda.
  const guardado = new Map();
  const carregar = (caso, renovar = false) => {
    if (renovar || !guardado.has(caso)) guardado.set(caso, api('origem-listar', {caso}).catch(erro => { guardado.delete(caso); throw erro; }));
    return guardado.get(caso);
  };
  window.addEventListener('dossie-origem-mudou', evento => { if (evento.detail?.caso) guardado.delete(evento.detail.caso); });

  const ROTULO = {download: () => t('Download (URL)'), resposta_lai: () => t('Resposta de LAI (protocolo)'), remetente_institucional: () => t('Remetente institucional'), fonte_protegida: () => t('Fonte protegida')};
  const rotuloDe = tipo => (ROTULO[tipo] ? ROTULO[tipo]() : tipo);
  const dado = texto => { const c = no('span', texto, 'dossie-origem-dado'); c.setAttribute('translate', 'no'); return c; };

  // A origem registrada, em uma frase com os dados que o tipo tem
  function descricao(origem) {
    const p = no('p', undefined, 'dossie-origem-linha');
    p.append(no('strong', `${t('Origem')}:`), ' ', rotuloDe(origem.tipo));
    const parte = (rotulo, valor) => { if (valor) { p.append(' · ', rotulo ? `${rotulo} ` : '', dado(valor)); } };
    if (origem.tipo === 'download') { parte('', origem.url); if (origem.baixado_em) p.append(' · ', t('baixado em {quando}', {quando: quandoDe(origem.baixado_em)})); }
    if (origem.tipo === 'resposta_lai') { parte(t('protocolo'), origem.protocolo); if (origem.respondido_em) p.append(' · ', t('respondida em {data}', {data: dataBr(origem.respondido_em)})); }
    if (origem.tipo === 'remetente_institucional') { parte('', origem.remetente); if (origem.recebido_em) p.append(' · ', t('recebido em {data}', {data: dataBr(origem.recebido_em)})); }
    if (origem.observacao) p.append(' · ', dado(origem.observacao));
    return p;
  }

  // O formulário de registrar ou corrigir, com os campos do tipo escolhido
  function formulario({caso, linha, tipos, atual, aoSalvar, aoCancelar}) {
    const form = no('form', undefined, 'dossie-form');
    const tipo = campo(t('Tipo de origem'), lista(tipos.map(x => [x.tipo, rotuloDe(x.tipo)]), atual?.tipo || tipos[0]?.tipo));
    const f = {
      url: campo(t('Endereço de onde foi baixado'), entrada('text', 500), t('Começa com https://')), data: campo(t('Data do download'), entrada('date')), hora: campo(t('Hora do download'), entrada('time')),
      fuso: campo(t('Fuso'), lista(FUSOS(), atual?.baixado_em?.fuso || 'America/Sao_Paulo')),
      protocolo: campo(t('Protocolo do pedido'), entrada('text', 100)), respondido_em: campo(t('Data da resposta'), entrada('date')),
      remetente: campo(t('Quem enviou'), entrada('text', 300)), recebido_em: campo(t('Data em que recebeu (opcional)'), entrada('date')),
      observacao: campo(t('Observação (opcional)'), area(500, 2)),
    };
    f.url.controle.value = atual?.url || ''; f.data.controle.value = atual?.baixado_em?.data || ''; f.hora.controle.value = atual?.baixado_em?.hora || '';
    f.protocolo.controle.value = atual?.protocolo || ''; f.respondido_em.controle.value = atual?.respondido_em || '';
    f.remetente.controle.value = atual?.remetente || ''; f.recebido_em.controle.value = atual?.recebido_em || ''; f.observacao.controle.value = atual?.observacao || '';
    const campos = {
      download: [f.url, f.data, f.hora, f.fuso, f.observacao], resposta_lai: [f.protocolo, f.respondido_em, f.observacao], remetente_institucional: [f.remetente, f.recebido_em, f.observacao], fonte_protegida: [],
    };
    const todos = [...new Set(Object.values(campos).flat())];
    const aviso1 = no('div', undefined, 'dossie-avisos');
    const ciente = entrada('checkbox'); const linhaCiente = no('label', undefined, 'dossie-opcao');
    linhaCiente.append(ciente, no('span', t('Entendo que o Vlado tira o nome deste arquivo de toda a Mesa e que isto não se desfaz nesta versão.'), 'dossie-opcao-texto'));
    const erroCiente = no('span', undefined, 'dossie-erro-campo'); erroCiente.hidden = true; erroCiente.setAttribute('role', 'alert');
    const estado = no('div', undefined, 'dossie-estado'); estado.setAttribute('aria-live', 'polite');
    const autor = campoAutor();
    const enviar = botao(t('Salvar a origem'), '', () => salvar());
    form.addEventListener('submit', evento => { evento.preventDefault(); salvar(); });
    const atualizar = () => {
      const t0 = tipo.controle.value, visiveis = new Set(campos[t0] || []);
      for (const c of todos) c.caixa.hidden = !visiveis.has(c);
      aviso1.replaceChildren();
      if (t0 === 'fonte_protegida') aviso1.append(aviso(t('Fonte protegida: o Vlado não guarda nenhum dado da fonte (nem endereço, nem remetente, nem observação). O nome deste arquivo some para todos, em toda a Mesa, e o original nunca entra em dossiê nenhum.')));
      linhaCiente.hidden = t0 !== 'fonte_protegida' || atual?.tipo === 'fonte_protegida';
    };
    tipo.controle.addEventListener('change', atualizar);
    form.append(tipo.caixa, ...todos.map(c => c.caixa), aviso1, linhaCiente, erroCiente, autor.elemento, estado, Object.assign(no('div', undefined, 'dossie-acoes'), {}));
    form.lastChild.append(enviar, botao(t('Cancelar'), 'secondary', aoCancelar));
    atualizar();
    const vazio = c => c.erro(c.controle.value.trim() ? '' : t('Preencha este campo.'));
    let tentativa = null;
    async function salvar() {
      if (enviar.getAttribute('aria-disabled') === 'true') return;
      const t0 = tipo.controle.value;
      const erros = [];
      if (t0 === 'download') {
        erros.push(vazio(f.url), vazio(f.data), vazio(f.hora));
        if (f.url.controle.value.trim() && !/^https?:\/\/\S+$/.test(f.url.controle.value.trim())) erros.push(f.url.erro(t('Use um endereço que comece com http:// ou https://.')));
      }
      if (t0 === 'resposta_lai') erros.push(vazio(f.protocolo), vazio(f.respondido_em));
      if (t0 === 'remetente_institucional') erros.push(vazio(f.remetente));
      if (t0 === 'fonte_protegida' && !linhaCiente.hidden && !ciente.checked) { erroCiente.textContent = `✕ ${t('Confirme para marcar a fonte como protegida.')}`; erroCiente.hidden = false; erros.push(true); } else erroCiente.hidden = true;
      erros.push(autor.conferir());   // modo local: o nome é obrigatório (o servidor recusa sem ele)
      if (erros.some(Boolean)) { form.querySelector('[aria-invalid="true"]')?.focus?.(); return; }
      const valor = c => c.controle.value.trim();
      const corpo = {caso, requisicao_id: (tentativa = tentativa || rid()), tipo: t0};
      if (atual) { corpo.id = atual.id; corpo.anterior_sha256 = atual.sha256; } else { corpo.documento_id = linha.documento_id; corpo.documento_sha256 = linha.sha256; }
      if (t0 === 'download') { corpo.url = valor(f.url); corpo.baixado_em = {data: f.data.controle.value, hora: f.hora.controle.value, fuso: f.fuso.controle.value}; }
      if (t0 === 'resposta_lai') { corpo.protocolo = valor(f.protocolo); corpo.respondido_em = f.respondido_em.controle.value; }
      if (t0 === 'remetente_institucional') { corpo.remetente = valor(f.remetente); if (f.recebido_em.controle.value) corpo.recebido_em = f.recebido_em.controle.value; }
      if (t0 !== 'fonte_protegida' && valor(f.observacao)) corpo.observacao = valor(f.observacao);
      if (autor.valor()) corpo.autor = autor.valor();
      enviar.setAttribute('aria-disabled', 'true'); enviar.setAttribute('aria-busy', 'true'); estado.replaceChildren();
      try { aoSalvar(await api('origem-registrar', corpo)); }
      catch (erro) {
        if (!erro?.rede) tentativa = null;
        estado.replaceChildren(aviso(falhaDe(erro), 'erro'));
        enviar.removeAttribute('aria-disabled'); enviar.removeAttribute('aria-busy');
      }
    }
    return form;
  }

  // `await Dossie.campoOrigem({caso, documento})`: «Origem: …» ou «Origem não registrada», com o que a pessoa pode fazer; nulo se o documento não está na lista. Nunca lança.
  async function campoOrigem({caso, documento} = {}) {
    try {
      caso = caso || window.contextoCaso?.();
      const id = documento?.documento_id || documento?.id;
      if (!caso || !id || !pode('origem-listar')) return null;
      const caixa = no('div', undefined, 'dossie-origem');
      let dados = await carregar(caso);
      if (!(dados.documentos || []).some(x => x.documento_id === id)) return null;   // o documento não está na lista desta apuração
      const desenhar = async renovar => {
        if (renovar) dados = await carregar(caso, true);
        const linha = (dados.documentos || []).find(x => x.documento_id === id);
        if (!linha) { caixa.replaceChildren(); return; }
        const podeRegistrar = pode('origem-registrar');
        const acoes = no('div', undefined, 'dossie-acoes');
        const abrirFormulario = atual => {
          const f = formulario({caso, linha, tipos: dados.tipos || [], atual, aoCancelar: () => desenhar(false), aoSalvar: async registrada => {
            window.dispatchEvent(new CustomEvent('dossie-origem-mudou', {detail: {caso, documentoId: id, tipo: registrada.tipo}})); D.mudou(caso, null);
            await desenhar(true);
            if (registrada.tipo === 'fonte_protegida') caixa.append(aviso(t('Documento marcado como fonte protegida. O nome do arquivo some em toda a Mesa.'), 'info'));
          }});
          caixa.replaceChildren(f); f.querySelector('select,input')?.focus?.();
        };
        if (linha.origem) {
          caixa.replaceChildren(descricao(linha.origem));
          if (linha.origem.tipo === 'fonte_protegida') caixa.append(no('p', t('A proteção de fonte não se retira nesta versão.'), 'small dossie-nota'));
          else if (podeRegistrar) { acoes.append(botao(t('Corrigir a origem'), 'secondary', () => abrirFormulario(linha.origem))); caixa.append(acoes); }
          return;
        }
        caixa.replaceChildren(no('p', t('Origem não registrada'), 'dossie-origem-linha dossie-origem-vazia'));
        const sugestao = linha.sugestao_do_download;
        if (sugestao && podeRegistrar) {
          const quando = emBrasilia(sugestao.baixado_em_utc);
          caixa.append(no('p', t('Sugestão do registro de downloads: baixado de {url} em {quando}. Confirme para registrar; a sugestão sozinha não é registro.', {url: sugestao.url, quando: quando ? quandoDe(quando) : sugestao.baixado_em_utc}), 'small dossie-nota'));
          // modo local: o registro guarda quem confirmou; vai o nome guardado e, sem ele, o campo «Seu nome» aparece aqui (B1 da Coruja em 5e3c03a0)
          const lugarDoNome = no('div', undefined, 'dossie-nome-no-lugar'), quem = nomeNoLugar(lugarDoNome);
          caixa.append(lugarDoNome);
          if (quando) acoes.append(botao(t('Confirmar o download'), 'secondary', async () => {
            const nome = quem.nome(); if (nome === null) return;
            try {
              const corpo = {caso, requisicao_id: rid(), documento_id: linha.documento_id, documento_sha256: linha.sha256, tipo: 'download', url: sugestao.url, baixado_em: quando};
              if (nome) corpo.autor = nome;
              const registrada = await api('origem-registrar', corpo);
              window.dispatchEvent(new CustomEvent('dossie-origem-mudou', {detail: {caso, documentoId: id, tipo: registrada.tipo}})); D.mudou(caso, null);
              await desenhar(true);
            } catch (erro) { caixa.append(aviso(falhaDe(erro), 'erro')); }
          }));
        }
        if (podeRegistrar) acoes.append(botao(t('Registrar a origem'), 'secondary', () => abrirFormulario(null)));
        if (acoes.children.length) caixa.append(acoes);
      };
      await desenhar(false);
      return caixa;
    } catch (_) { return null; }
  }

  D.campoOrigem = campoOrigem;
})();
