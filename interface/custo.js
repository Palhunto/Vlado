'use strict';
// O custo da pergunta em reais, antes, durante e depois (Onda 4, item 4, CUS-02; docs/design/componentes.md#custo-pergunta; contrato: CONTRATO_CUSTO_ONDA4, Viga).
// Antes: a estimativa abaixo do campo (codex-estimativa); durante: o gasto até agora no bloco de execução; depois: o valor da análise e, se parou, "Parou na etapa N de M".
// Valores em reais chegam como texto decimal com ponto e duas casas ("1.32") e saem no formato brasileiro nos dois idiomas ("R$ 1,32"). Nunca "R$ 0,00" por falta de dado:
// sem valor, a tela não mostra número. O saldo nunca aparece aqui: ele fica só no cartão da cota.
window.Custo = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const numero = valor => { const n = Number(valor); return Number.isFinite(n) ? n : null; };
  const formato = n => new Intl.NumberFormat('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2}).format(n);
  const reais = valor => { const n = numero(valor); return n === null ? '' : `R$ ${formato(n)}`; };
  // Valor real abaixo de um centavo: "menos de R$ 0,01", nunca "R$ 0,00". O servidor marca com abaixo_de_um_centavo: true (na estimativa, na rodada e em cada uso); e uma chamada
  // real de 0.000660 que chega sem a marca também é menos de um centavo (a tela não arredonda um valor positivo para zero).
  const menosDeUmCentavo = (v, abaixo) => abaixo === true || (numero(v) !== null && numero(v) > 0 && numero(v) < 0.01);
  const valor = (v, abaixo = false) => v === undefined || v === null || v === '' ? '' : menosDeUmCentavo(v, abaixo) ? t('menos de R$ 0,01') : reais(v);
  // Faixa com o símbolo uma vez só: "R$ 0,90 a 1,40" / "R$ 0,90 to 1,40"; mínimo igual ao máximo: um valor só
  // A estimativa marca cada ponta (minimo_abaixo_de_um_centavo, maximo_abaixo_de_um_centavo): com o máximo abaixo de um centavo a faixa toda é "menos de R$ 0,01"; só o mínimo, "menos de R$ 0,01 a 1,40"
  const faixa = (min, max, abaixoMin = false, abaixoMax = false) => {
    const a = numero(min), b = numero(max);
    if (a === null || b === null) return '';
    if (abaixoMax === true || b < 0.01) return t('menos de R$ 0,01');
    if (a === b) return reais(b);
    return t('{min} a {max}', {min: abaixoMin === true || a < 0.01 ? t('menos de R$ 0,01') : reais(a), max: formato(b)});
  };

  const LINHA = 'Trechos vão ao provedor de IA';
  let ultima = '', bloqueado = false, pedido = 0, faixaDaEstimativa = '';
  const linha = () => document.getElementById('codex-custo');
  const caixaDoLimite = () => document.getElementById('codex-custo-limite');
  const capaz = () => !window.Sessao?.pode || window.Sessao.pode('codex-estimativa');
  const avisarMudanca = () => { try { window.dispatchEvent(new Event('custo-mudou')); } catch (_) { /* sem evento */ } };

  // A linha da estimativa, por caso (a tabela do Traço): histórico ou preços, pergunta ou complemento, chave da redação, aviso de cota
  function desenhar(r) {
    const el = linha(), caixa = caixaDoLimite(); if (!el) return;
    const e = r?.estimativa, aviso = r?.aviso;
    faixaDaEstimativa = e ? faixa(e.minimo_brl, e.maximo_brl, e.minimo_abaixo_de_um_centavo === true, e.maximo_abaixo_de_um_centavo === true) : '';
    const limite = aviso?.codigo === 'limite_atingido';
    if (caixa) { caixa.hidden = !limite; caixa.replaceChildren(); }
    if (limite && caixa) {
      const titulo = element('p', undefined, 'estado-titulo'), sinal = element('span', '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true'); titulo.append(sinal, element('span', t('Limite atingido')));
      caixa.append(titulo, element('p', aviso.mensagem || '', 'estado-texto'));
    }
    if (bloqueado !== limite) { bloqueado = limite; avisarMudanca(); }
    el.className = 'small custo-linha';
    if (!e || !faixa(e.minimo_brl, e.maximo_brl)) { el.textContent = t(LINHA); return; }
    const f = faixa(e.minimo_brl, e.maximo_brl, e.minimo_abaixo_de_um_centavo === true, e.maximo_abaixo_de_um_centavo === true), partes = [];
    if (aviso?.codigo === 'pode_parar_no_meio') {
      el.className = 'small custo-linha custo-aviso';
      el.textContent = `${t('! Custo estimado: {faixa}, mais do que resta na sua cota. A análise pode parar no meio.', {faixa: f})}`;
      return;
    }
    const rotulo = e.tipo === 'complemento' ? t('Custo estimado do complemento: {faixa}', {faixa: f}) : t('Custo estimado: {faixa}', {faixa: f});
    if (e.base === 'precos') partes.push(t('pelos preços do modelo (ainda sem perguntas para comparar)'));
    if (e.chave === 'redacao') partes.push(t('pago pela chave da redação'));
    el.textContent = `${rotulo}${partes.length ? `, ${partes.join(', ')}` : ''} · ${t('trechos vão ao provedor de IA')}`;
  }

  // Pede uma vez quando a área de pergunta abre e de novo quando a conversa muda (a resposta não depende do texto digitado). Erro da rota é o mesmo que sem estimativa.
  async function atualizar(caso, conversa, forcar = false) {
    const chave = `${caso || ''}|${conversa || ''}`;
    if (!caso || !linha()) return;
    if (!forcar && chave === ultima) return;
    ultima = chave; const minha = ++pedido;
    if (!capaz()) { desenhar(null); return; }
    let r = null;
    try { r = await api('codex-estimativa', {caso, ...(conversa ? {conversa} : {})}); } catch (_) { r = null; }
    if (minha !== pedido) return;
    desenhar(r);
  }

  // Durante: o gasto até agora. O servidor manda a soma da rodada em curso na conversa (custo_rodada_brl); sem ela, soma o custo_brl de cada evento de uso. Não é região viva.
  let somado = null, somadoEstimado = false;
  const gasto = () => document.getElementById('codex-execucao-gasto');
  function somarUso(v, estimado) { if (estimado === true) somadoEstimado = true; const n = numero(v); if (n === null) return; somado = (somado || 0) + n; }
  function zerarSoma() { somado = null; somadoEstimado = false; }

  // P94: parte de um valor pode ser a estimativa de uma chamada cortada no meio (inclui_estimativa na rodada, na conversa, no resumo de retomada, na cota e na equipe; estimado no evento de uso). Nunca passa por uso real:
  // a marca é texto, junto do valor, e a explicação fica à vista logo abaixo (sem dica de ponteiro: o toque, o teclado e o leitor de tela a alcançam). Sem a marca, nada muda.
  const MARCA = 'inclui estimativa';
  const EXPLICACAO = 'Uma chamada cortada no meio não informou o uso; o que foi enviado e o que já tinha chegado foram estimados para o limite não deixar passar.';
  const comMarca = (texto, estimado) => texto && estimado === true ? `${texto} · ${t(MARCA)}` : texto;
  const explicacao = () => element('span', t(EXPLICACAO), 'custo-estimativa-nota');
  const selo = () => element('span', t(MARCA), 'custo-estimativa-marca');   // a marca sozinha, para a tela que a põe ao lado de uma soma (cota, equipe)
  function escrever(el, texto, estimado) {
    el.textContent = comMarca(texto, estimado);
    if (texto && estimado === true) el.append(' ', explicacao());
  }
  // A linha de uma chamada nos detalhes técnicos. O total da análise é a soma das chamadas: depois de uma estimada, ele também a inclui (até a pergunta seguinte, que zera os dois).
  function marcarUso(item, estimada) {
    if (estimada === true) item.append(element('span', ` · ${t(MARCA)}`, 'custo-estimativa-marca'), ' ', explicacao());
    else if (somadoEstimado) item.append(element('span', ` · ${t('o total inclui estimativa')}`, 'custo-estimativa-marca'));
  }
  // Com a análise em curso: "Gasto até agora"; parada (Parar, teto ou erro): "Parou na etapa N de M · R$ X até aqui"
  function mostrarGasto(run, ativo, custos) {
    const el = gasto(); if (!el) return;
    const doServidor = !!run && run.custo_rodada_brl !== undefined && run.custo_rodada_brl !== null, dado = doServidor ? run.custo_rodada_brl : somado;
    const texto = ativo && dado !== null && dado !== undefined ? valor(dado, run?.abaixo_de_um_centavo) : '';
    const daRodada = !ativo ? doRodada(custos, run?.rodada) : null, parada = parou(daRodada);
    const estimado = texto ? (doServidor ? run.inclui_estimativa === true : somadoEstimado) : daRodada?.inclui_estimativa === true || run?.inclui_estimativa === true;
    escrever(el, texto ? t('Gasto até agora: {valor}', {valor: texto}) : parada, estimado); el.hidden = !(texto || parada);
  }

  // Depois: o valor de cada análise. `custos` é {rodada: {custo_brl, estado, etapa?, etapas?, abaixo_de_um_centavo?, inclui_estimativa?}} (codex-listar); a rodada sem valor não aparece e a tela não inventa um.
  const doRodada = (custos, rodada) => (custos && rodada && custos[rodada]) || null;
  function parou(c) {
    if (!c || c.estado === 'concluido' || valor(c.custo_brl, c.abaixo_de_um_centavo) === '') return '';
    const dados = {n: c.etapa, m: c.etapas, valor: valor(c.custo_brl, c.abaixo_de_um_centavo)};
    if (c.estado === 'recusa_do_provedor') {   // item 13, camada e: a linha diz quem parou a análise
      return c.etapa && c.etapas ? t('Parou na etapa {n} de {m}: o provedor recusou · {valor} até aqui', dados) : t('Parou: o provedor recusou · {valor} até aqui', dados);
    }
    return c.etapa && c.etapas ? t('Parou na etapa {n} de {m} · {valor} até aqui', dados) : t('Parou · {valor} até aqui', dados);
  }
  function mostrarFinal(run, custos, ativo) {
    const el = document.getElementById('codex-custo-final'); if (!el) return;
    const c = doRodada(custos, run?.rodada), v = c ? valor(c.custo_brl, c.abaixo_de_um_centavo) : run?.custo_rodada_brl !== undefined && run?.custo_rodada_brl !== null ? valor(run.custo_rodada_brl, run.abaixo_de_um_centavo) : '';
    const concluida = !ativo && (c ? c.estado === 'concluido' : run?.estado === 'concluido');
    // item 13: a análise enviada depois do aviso de escopo leva a marca na linha de execução, depois do valor
    const insistida = !ativo && c?.estado === 'concluido' && c.enviada_apos_trava === true;
    const partes = [concluida && v ? t('Custo desta análise: {valor}', {valor: v}) : '', insistida ? t('enviada depois do aviso de escopo') : ''].filter(Boolean);
    escrever(el, partes.join(' · '), !!(concluida && v) && (c?.inclui_estimativa === true || run?.inclui_estimativa === true)); el.hidden = !partes.length;
  }

  return {atualizar, bloqueado: () => bloqueado, faixaAtual: () => faixaDaEstimativa, desenhar, somarUso, zerarSoma, marcarUso, comMarca, selo, explicacao, mostrarGasto, mostrarFinal, doRodada, parou, valor, faixa, reais};
})();
