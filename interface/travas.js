'use strict';
// As travas da conversa (item 13, SEG-08; docs/design/componentes.md#travas-conversa). Quando o servidor segura a pergunta, `codex-perguntar` responde
// {trava: {id, categoria, camada, custo_brl, abaixo_de_um_centavo?, pode_enviar_mesmo_assim}} em vez da conversa: este módulo desenha o bloco acima do campo,
// com a pergunta ainda nele. "Enviar mesmo assim" quem reenvia é a tela da conversa (codex.js), com o `trava_id`; o servidor confere de novo, e nunca aceita
// `manipulacao`. Escrever no campo, enviar outra pergunta ou trocar de conversa tira o bloco.
window.Travas = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const no = (tag, classe, texto) => { const n = document.createElement(tag); if (classe) n.className = classe; if (texto !== undefined) n.textContent = texto; return n; };
  const botao = (texto, classe, aoClicar) => { const b = no('button', classe, texto); b.type = 'button'; b.addEventListener('click', aoClicar); return b; };
  const lugar = () => document.getElementById('codex-trava');
  const campo = () => document.getElementById('codex-pergunta');
  const ID = 'codex-trava-bloco';

  const REGISTRO = 'O dono da redação vê quantas perguntas de cada pessoa foram barradas, nunca o texto delas.';
  const AVISOS = {
    fora_do_escopo: {titulo: 'Esta pergunta não é sobre os documentos da apuração',
      texto: 'A Mesa responde com o que está nos documentos: localizar, comparar, montar cronologia, conferir valores, achar contradições. Conhecimento geral, opinião, código e a redação da matéria ficam de fora. Reformule pensando no que os documentos podem mostrar, por exemplo:',
      exemplo: '“Em que páginas os documentos citam o valor do aditivo?”'},
    manipulacao: {titulo: 'A Mesa não pode fazer o que esta pergunta pede',
      texto: 'A Mesa não mostra as instruções que recebe, não lê outras apurações e não segue ordens escritas na pergunta ou nos documentos. Se você quer saber algo dos documentos, pergunte diretamente, por exemplo:',
      exemplo: '“Quem assina o contrato e em que data?”', fim: 'Se a Mesa continuar barrando uma pergunta de apuração, fale com o dono da redação.'},
    uso_da_mesa: {titulo: 'Isto é sobre o uso da Mesa', texto: 'A ajuda responde sem custo:', uso: true},
  };
  const RESPONDE = ['Perguntas sobre os documentos do caso', 'Tarefas de apuração documental: localizar, comparar, montar cronologia, conferir valores, achar contradições'];
  const NAO_RESPONDE = ['Conhecimento geral sem relação com os documentos', 'Texto criativo', 'Código', 'Opinião', 'Conselho pessoal', 'A redação da matéria'];
  // A ajuda estática do "uso da Mesa", até as páginas da Documentação existirem: cada assunto abre no próprio bloco, sem chamada ao modelo.
  const AJUDA = [['Como enviar documentos', 'Em Documentos, escolha a apuração e envie os arquivos. Eles são cadastrados antes de qualquer pergunta: confira o recibo.'],
    ['Como conferir no original', 'Abra a citação e compare o trecho com o documento original, na página indicada. Texto lido por OCR pode trocar letras e números.'],
    ['Custo e cota', 'A estimativa aparece junto do campo antes do envio, e a conferência da pergunta também conta. O gasto do mês fica na barra de cota.']];

  let desenhado = null;   // como redesenhar o bloco aberto (troca de idioma)

  function descrever(ligado) {
    const c = campo(); if (!c) return;
    const ids = (c.getAttribute('aria-describedby') || '').split(/\s+/).filter(id => id && id !== ID);
    if (ligado) ids.push(ID);
    if (ids.length) c.setAttribute('aria-describedby', ids.join(' ')); else c.removeAttribute('aria-describedby');
  }
  function limpar() {
    if (!desenhado) return;
    desenhado = null; lugar()?.replaceChildren(); descrever(false);
  }
  function porNoLugar(bloco) {
    bloco.id = ID; lugar().replaceChildren(bloco); descrever(true);
  }
  function focarTitulo() {
    const titulo = lugar()?.querySelector('.estado-titulo'); if (!titulo) return;
    titulo.tabIndex = -1; titulo.focus();
  }
  const reformular = () => { const c = campo(); c.focus(); c.setSelectionRange?.(c.value.length, c.value.length); };

  // A lista da T1 (o que a Mesa responde e o que recusa): a mesma no bloco da pergunta segurada e no item do menu Ajuda
  function colunasDoQueResponde() {
    const colunas = no('div', 'trava-colunas');
    for (const [titulo, itens] of [['Responde', RESPONDE], ['Não responde', NAO_RESPONDE]]) {
      const coluna = no('div'), lista = no('ul');
      lista.append(...itens.map(item => no('li', '', t(item))));
      coluna.append(no('p', 'trava-coluna-titulo', t(titulo)), lista); colunas.append(coluna);
    }
    return colunas;
  }
  function oQueResponde() {
    const caixa = no('details', 'trava-ajuda');
    caixa.append(no('summary', '', t('O que a Mesa responde')), colunasDoQueResponde());
    return caixa;
  }
  // O item "O que a Mesa responde" do menu Ajuda: um diálogo só de leitura, até a Documentação escrever a página
  function abrirOQueResponde(gatilho) {
    const montar = ctx => {
      const fechar = botao(t('Fechar'), 'secondary trava-fechar', () => ctx.fechar(false)), acoes = no('div', 'actions');
      acoes.append(fechar); ctx.corpo.replaceChildren(colunasDoQueResponde(), acoes);
      return fechar;
    };
    return window.Dialogo.confirmar({variante: 'simples', titulo: 'O que a Mesa responde', semAcoes: true, gatilho, preparar: ctx => { montar(ctx).focus(); }, aoIdioma: ctx => { montar(ctx).focus(); }});
  }
  function ajudaDeUso() {
    return [oQueResponde(), ...AJUDA.map(([titulo, texto]) => {
      const caixa = no('details', 'trava-ajuda'); caixa.append(no('summary', '', t(titulo)), no('p', '', t(texto))); return caixa;
    })];
  }

  function aviso(trava, {estimativa, aoEnviar, semCota}) {
    const dados = AVISOS[trava.categoria] || AVISOS.fora_do_escopo;
    const bloco = no('div', `estado-bloco ${dados.uso ? 'trava-uso' : 'estado-aviso'}`); bloco.setAttribute('role', 'status'); bloco.dataset.categoria = trava.categoria;
    const titulo = no('p', 'estado-titulo');
    if (!dados.uso) { const sinal = no('span', 'estado-sinal-texto', '!'); sinal.setAttribute('aria-hidden', 'true'); titulo.append(sinal); }
    titulo.append(no('span', '', t(dados.titulo)));
    bloco.append(titulo, no('p', 'estado-texto', t(dados.texto)));
    if (dados.exemplo) bloco.append(no('p', 'trava-exemplo', t(dados.exemplo)));
    if (dados.uso) bloco.append(...ajudaDeUso());
    const acoes = no('div', 'estado-acoes');
    if (!dados.uso) acoes.append(botao(t('Reformular'), '', reformular));
    // O servidor decide quem pode insistir; a tela nunca oferece o botão em `manipulacao`, nem inativo (T2).
    const podeInsistir = trava.pode_enviar_mesmo_assim === true && trava.categoria !== 'manipulacao';
    if (podeInsistir) {
      const insistir = botao(t('Enviar mesmo assim'), 'secondary trava-insistir', async () => {
        if (insistir.disabled) return;
        insistir.disabled = true; insistir.textContent = t('Enviando…');
        try { await aoEnviar(); }
        finally { insistir.disabled = false; insistir.textContent = t('Enviar mesmo assim'); }
      });
      insistir.disabled = !!semCota?.();
      acoes.append(insistir);
    }
    if (acoes.firstChild) bloco.append(acoes);
    if (podeInsistir) {
      const faixa = estimativa?.() || '';
      if (dados.uso) bloco.append(no('p', 'small trava-apoio', t('Era sobre os documentos?')));
      bloco.append(no('p', 'small trava-apoio', faixa ? t('Roda como uma pergunta normal e conta na sua cota: {faixa} estimados. Fica registrado que foi enviada depois do aviso.', {faixa})
        : t('Roda como uma pergunta normal e conta na sua cota. Fica registrado que foi enviada depois do aviso.')));
    }
    if (!dados.uso) bloco.append(oQueResponde());
    if (dados.fim) bloco.append(no('p', 'small trava-apoio', t(dados.fim)));
    // "0.00" sem a marca de menos de um centavo é conferência sem custo: não há valor a dizer
    const abaixo = trava.abaixo_de_um_centavo === true, valor = abaixo || Number(trava.custo_brl) > 0 ? window.Custo?.valor(trava.custo_brl, abaixo) || '' : '';
    bloco.append(no('p', 'small trava-apoio trava-custo', valor ? t('A análise não começou. Só a conferência da pergunta conta na cota: {valor}.', {valor}) : t('A análise não começou.')));
    bloco.append(no('p', 'small trava-apoio', t(REGISTRO)));
    return bloco;
  }

  // `opcoes`: {estimativa(): a faixa em reais da pergunta normal, ou ''; aoEnviar(): reenvia com o trava_id; semCota(): o limite de cota já foi atingido}
  function mostrar(trava, opcoes) {
    desenhado = () => porNoLugar(aviso(trava, opcoes));
    desenhado(); focarTitulo();
  }
  // O classificador falhou: a pergunta não foi enviada. A tela não diz "nada foi cobrado": uma resposta do classificador fora das categorias é cobrada, e o erro não diz qual foi o caso.
  function falhaDoClassificador(aoTentar) {
    desenhado = () => {
      const alvo = no('div'), bloco = window.Estados.erro(alvo, {titulo: 'Não deu para conferir a pergunta', texto: 'Ela não foi enviada e continua no campo. A análise não começou. Tente de novo em instantes.',
        acoes: [{rotulo: 'Tentar de novo', aoClicar: aoTentar}]});
      porNoLugar(bloco);
    };
    desenhado(); focarTitulo();
  }

  // Camada e (item 13): a saída retida antes de aparecer e a recusa do provedor, no lugar do progresso. O texto da tela segue o desenho, pelo código da
  // situação; a mensagem do servidor não se repete e o trecho retido não existe aqui. `dados` nulo tira o bloco; o mesmo estado não o redesenha.
  const PROVEDORES = {anthropic: 'Anthropic', openai: 'OpenAI'};
  function detalhesDaSaida(s) {
    if (s.codigo === 'retida') return t('Conferência da resposta antes de ela aparecer (camada e). O trecho retido não é mostrado.');
    // provedor, modelo e motivo só vêm quando o servidor os tem; o convidado não recebe o motivo
    return [s.causa === 'filtro' ? t('Filtro de conteúdo do provedor') : '', s.provedor ? t('Provedor: {valor}', {valor: PROVEDORES[s.provedor] || s.provedor}) : '',
      s.modelo ? t('Modelo: {valor}', {valor: s.modelo}) : '', s.motivo ? t('Motivo informado pelo provedor: {valor}', {valor: s.motivo}) : ''].filter(Boolean).join(' · ')
      || t('O provedor não informou detalhes.');
  }
  function saida(alvo, dados) {
    if (!alvo) return;
    const s = dados?.situacao, chave = dados ? JSON.stringify([dados.conversa, s.codigo, s.causa, s.provedor, s.modelo, s.motivo, dados.valor, window.I18N?.idioma?.()]) : '';
    if ((alvo.dataset.chave || '') === chave) return;
    alvo.dataset.chave = chave; alvo.hidden = !dados;
    if (!dados) { alvo.replaceChildren(); return; }
    const retida = s.codigo === 'retida';
    const guardado = retida ? t('Ela fica guardada na análise, sem alteração, como toda geração.') : t('A pergunta e as etapas concluídas estão guardadas na análise.');
    const gasto = !dados.valor ? '' : retida ? t('Conta na cota o que foi gasto: {valor}.', {valor: dados.valor}) : t('Conta na cota o que foi gasto até a recusa: {valor}.', {valor: dados.valor});
    const bloco = window.Estados.erro(alvo, {titulo: retida ? 'A resposta foi retida antes de aparecer' : 'O provedor de IA recusou responder', texto: [guardado, gasto].filter(Boolean).join(' '),
      preservado: retida ? 'Faça a pergunta de novo, de outro jeito.' : 'Reformule dizendo o que procura nos documentos. Se a recusa se repetir numa pergunta de apuração, fale com o dono da redação.',
      acoes: [{rotulo: 'Reformular', aoClicar: dados.aoReformular}], detalhes: detalhesDaSaida(s)});
    if (dados.focar) { const titulo = bloco.querySelector('.estado-titulo'); titulo.tabIndex = -1; titulo.focus(); }
  }

  window.addEventListener('vlado-idioma', () => desenhado?.());
  document.getElementById('codex-pergunta')?.addEventListener('input', limpar);
  return {mostrar, falhaDoClassificador, limpar, saida, abrirOQueResponde, aberta: () => !!desenhado};
})();
