'use strict';
// O tour do primeiro uso: seis passos ancorados nos elementos da Mesa, dentro da apuração de exemplo (docs/design/componentes.md#primeiro-uso, "2. O tour"; contrato: CONTRATO_PRIMEIRO_USO).
// Um balão `role="dialog"` NÃO modal (a página segue usável, o foco nunca fica preso, o resto não escurece); o foco vai para o título a cada passo; Esc pula. Cada passo abre a área certa antes
// de mostrar o balão e, se o elemento não aparece (o exemplo ainda não carregou, ou a tela mudou), o balão fica sem seta, no pé: o tour nunca trava a pessoa. "Pular" e "Terminar" gravam
// `pulado`/`visto` no servidor (primeiro-uso-tour), por conta, para valer em qualquer aparelho. Nenhum passo pergunta à IA: o tour não depende da chave.
window.Tour = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const $ = id => document.getElementById(id);
  const no = (tag, classe, texto) => { const n = document.createElement(tag); if (classe) n.className = classe; if (texto !== undefined) n.textContent = texto; return n; };
  const rid = () => window.crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  let espera_maxima = 8000; const PASSO_DA_ESPERA = 60;
  const areaAtual = () => (typeof currentArea === 'string' ? currentArea : '');
  const celular = () => !!window.matchMedia?.('(max-width:719px)').matches;

  // O que cada passo mostra. `area` é a área da Mesa a abrir antes; `ancoras` são os seletores, na ordem, do elemento a destacar (data-tour é o contrato estável; os demais são o que a tela
  // tem hoje). `preparar` leva a tela ao ponto certo quando só abrir a área não basta.
  // Quadros > Conferência do texto > o texto da matéria aberto (a legenda dos sinais, as frases e o botão do dossiê só existem com o texto aberto)
  const textoAberto = async () => {
    window.showArea?.('quadros'); const aba = await esperar(() => $('quadros-aba-redacao')); if (!aba) return;
    if (aba.getAttribute('aria-selected') !== 'true') aba.click();
    const dentro = await esperar(() => document.querySelector('.redacao-cabeca') || document.querySelector('.redacao-textos button'));
    if (dentro && !document.querySelector('.redacao-cabeca')) { dentro.click(); await esperar(() => document.querySelector('.redacao-cabeca')); }
  };
  // Perguntar > a conversa semeada do exemplo aberta (a análise pronta, com as citações da resposta)
  const conversaDoExemplo = async () => {
    const id = estadoDoExemplo()?.conversa, seletor = await esperar(() => $('codex-conversa'));
    if (!id || !seletor) return;
    await esperar(() => [...seletor.options].some(o => o.value === id));
    if (seletor.value !== id && [...seletor.options].some(o => o.value === id)) { seletor.value = id; seletor.dispatchEvent(new Event('change', {bubbles: true})); }
  };
  const PASSOS = [
    {area: null, ancoras: ['[data-tour="exemplo"]', '#contexto-exemplo', '#contexto-caso'], titulo: 'Uma apuração de exemplo',
     texto: 'Os documentos são fictícios. Explore à vontade: nada aqui é real, e a análise pronta não custa nada.'},
    // O texto do passo 2 segue o estado REAL do documento (N1 da Coruja): só diz "lido por OCR" de um documento que o OCR leu; o do exemplo, sem o OCR instalado, aparece como "Sem texto lido".
    {area: 'documentos', ancoras: ['[data-tour="documento-ocr"]', '.docs-lista tr[data-leitura="sem-texto"]', '.docs-lista tr[data-leitura="sem-leitura"]', '.docs-lista tr[data-leitura="ocr"]'], reserva: ['.docs-lista tbody tr', '#area-documentos h2'],
     titulo: 'Cada documento diz como foi lido', texto: 'Cada documento mostra como foi lido: pelo texto do próprio arquivo, por OCR ou sem leitura. Abra o original para conferir.',
     textoDoAlvo: alvo => {
       const leitura = alvo?.dataset?.leitura;
       if (leitura === 'ocr') return 'Este foi lido por OCR, no servidor da Mesa. O OCR pode trocar números: confira no original.';
       if (leitura === 'sem-texto' || leitura === 'sem-leitura') return 'Este não teve o texto lido, e a Mesa avisa quando isso acontece. Abra o original para conferir o que ele diz.';
       return null;
     }},
    {area: 'codex', preparar: conversaDoExemplo, ancoras: ['[data-tour="selo-fonte"]', '#area-codex .source-citation'], reserva: ['#area-codex h2'], titulo: 'Cada número leva a fonte',
     texto: 'Clique na fonte para abrir o original na página citada. Quando os documentos não dizem algo, a resposta diz que não localizou.'},
    {area: 'achados', ancoras: ['[data-tour="achado-conferido"]', '#area-achados .human-review-badge.human-conferida_no_original'], reserva: ['#area-achados h2'], titulo: 'A IA sugere, você confere',
     texto: 'Só a conferência de uma pessoa no original vira “conferido”. A revisão da IA ajuda, mas não substitui.'},
    {area: 'quadros', preparar: textoAberto, ancoras: ['[data-tour="legenda-sinais"]', '.redacao-legenda'], reserva: ['#area-quadros h2'], titulo: 'Cada afirmação mostra a sua prova',
     texto: 'Com fonte, exagero, sem fonte ou revisada: o sinal de cada frase diz o que os documentos sustentam.', convite: true},
    {area: 'quadros', preparar: textoAberto, ancoras: ['[data-tour="exportar"]'], reserva: ['.redacao-cabeca', '#area-quadros h2'], titulo: 'O dossiê de verificação',
     texto: 'Exporte cada afirmação com documento, página, trecho e hash do original, num PDF para o editor e o advogado.'},
  ];

  const s = {ativo: false, passo: 0, balao: null, alvo: null, convite: null, auto: false, aposTerminar: null, sequencia: 0};
  async function esperar(procura, limite = espera_maxima) {
    const fim = Date.now() + limite;
    for (;;) { const achado = procura(); if (achado) return achado; if (Date.now() >= fim) return null; await new Promise(r => setTimeout(r, PASSO_DA_ESPERA)); }
  }
  const achar = ancoras => { for (const seletor of ancoras) { const n = document.querySelector(seletor); if (n && !n.closest('[hidden]')) return n; } return null; };
  const estadoDoExemplo = () => window.PrimeiroUso?.estado?.()?.exemplo || null;
  const gravar = async estado => { try { await api('primeiro-uso-tour', {estado, requisicao_id: rid()}); } catch { /* o tour já saiu da tela; o servidor volta a perguntar no próximo acesso */ } };

  function limpar() {
    s.balao?.remove(); s.balao = null;
    for (const alvo of document.querySelectorAll('.tour-alvo, .tour-alvo-convite')) alvo.classList.remove('tour-alvo', 'tour-alvo-convite');
    s.alvo = null;
  }
  function posicionar(balao, alvo) {
    if (!alvo || celular()) { balao.dataset.lado = alvo ? 'folha' : 'pe'; balao.removeAttribute('style'); return; }
    const r = alvo.getBoundingClientRect(), largura = Math.min(360, window.innerWidth - 32), altura = balao.offsetHeight || 180;
    const abaixo = r.bottom + 8 + altura < window.innerHeight || r.top < altura + 16;
    const topo = abaixo ? r.bottom + 12 : Math.max(8, r.top - altura - 12);
    const esquerda = Math.min(Math.max(16, r.left), Math.max(16, window.innerWidth - largura - 16));
    balao.dataset.lado = abaixo ? 'abaixo' : 'acima';
    Object.assign(balao.style, {top: `${Math.round(topo + window.scrollY)}px`, left: `${Math.round(esquerda + window.scrollX)}px`, width: `${largura}px`});
    const seta = balao.querySelector('.tour-seta'); if (seta) seta.style.left = `${Math.round(Math.min(Math.max(24, r.left + r.width / 2 - esquerda), largura - 24))}px`;
  }
  async function mostrar(i) {
    const rodada = ++s.sequencia; s.passo = Math.min(Math.max(i, 0), PASSOS.length - 1); const p = PASSOS[s.passo];
    limpar();
    if (p.area && areaAtual() !== p.area && typeof window.showArea === 'function') window.showArea(p.area);
    try { await p.preparar?.(); } catch { /* sem o preparo o balão cai no pé, sem seta */ }
    // Espera o elemento certo (a conversa e os achados carregam do servidor) e só então cai no de reserva (o título da área): o balão nunca fica sem lugar, mas também não se contenta cedo demais
    const alvo = (await esperar(() => achar(p.ancoras), p.ancoras.length ? espera_maxima : 0)) || achar(p.reserva || []);
    if (rodada !== s.sequencia || !s.ativo) return;   // a pessoa já foi para outro passo, ou saiu
    s.alvo = alvo; alvo?.classList.add('tour-alvo'); alvo?.scrollIntoView?.({block: 'center', behavior: 'auto'});
    const balao = no('div', 'tour-balao'); balao.setAttribute('role', 'dialog'); balao.setAttribute('aria-modal', 'false'); s.balao = balao; balao.dataset.passo = String(s.passo + 1);
    const titulo = no('h3', 'tour-titulo', t(p.titulo)); titulo.id = 'tour-titulo'; titulo.tabIndex = -1; balao.setAttribute('aria-labelledby', titulo.id);
    const corpo = no('p', 'tour-texto', t((p.textoDoAlvo && p.textoDoAlvo(alvo)) || p.texto));
    balao.append(no('span', 'tour-seta'), no('p', 'tour-passo small', t('Passo {n} de {total}', {n: s.passo + 1, total: PASSOS.length})), titulo, corpo);
    // O convite do passo 5 (decisão do Maestro): só quem pode revisar vê a frase para revisar, achada pela identidade do convite, não pelo texto dela.
    const convite = estadoDoExemplo()?.convite_a_revisar, pode = (estadoDoExemplo()?.capacidades || []).includes('redacao-revisar');
    if (p.convite && convite && pode) {
      balao.append(no('p', 'tour-convite', t('Revise esta frase para ver o quarto sinal.')));
      const frase = document.querySelector(`[data-afirmacao="${typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(convite.afirmacao_id) : convite.afirmacao_id}"]`); frase?.classList.add('tour-alvo-convite');
    }
    const pe = no('div', 'tour-pe'), pular = no('button', 'tour-pular', t('Pular tour')); pular.type = 'button'; pular.addEventListener('click', () => terminar('pulado'));
    const acoes = no('div', 'tour-acoes');
    if (s.passo > 0) { const anterior = no('button', 'secondary', t('Anterior')); anterior.type = 'button'; anterior.addEventListener('click', () => mostrar(s.passo - 1)); acoes.append(anterior); }
    const ultimo = s.passo === PASSOS.length - 1, proximo = no('button', '', t(ultimo ? 'Terminar' : 'Próximo')); proximo.type = 'button';
    proximo.addEventListener('click', () => (ultimo ? terminar('visto') : mostrar(s.passo + 1))); acoes.append(proximo);
    pe.append(pular, acoes); balao.append(pe);
    document.body.append(balao); posicionar(balao, alvo);
    if (!gavetaAberta()) titulo.focus({preventScroll: true});   // com a gaveta aberta (a troca de idioma é feita nela) o foco fica com ela
  }
  async function terminar(estado) {
    if (!s.ativo) return;
    s.ativo = false; s.sequencia++; limpar(); document.removeEventListener('keydown', teclas, true);
    await gravar(estado);
    window.dispatchEvent(new CustomEvent('tour-terminado', {detail: estado}));
  }
  // Abaixo de 1280 a navegação é uma gaveta por cima da página (desktop.js)
  const gavetaAberta = () => document.body.classList.contains('mesa-menu-open');
  // Esc pula o tour, mas só quando é o Esc do tour: com um diálogo aberto, a gaveta, o menu Ajuda ou um balão de ajuda aberto, o Esc é deles (R1 da Coruja)
  const escDeOutro = () => !!document.querySelector('dialog[open]') || gavetaAberta() || !!document.getElementById('mesa-ajuda-menu') || !!window.Ajuda?.aberto?.();
  function teclas(ev) { if (ev.key === 'Escape' && s.ativo && !ev.defaultPrevented && !escDeOutro()) { ev.preventDefault(); terminar('pulado'); } }
  function iniciar() {
    if (s.ativo) return false;
    if (estadoDoExemplo()?.estado !== 'pronto') return false;   // o tour é dentro do exemplo; sem ele (erro, removido) não começa
    // O tour é DENTRO do exemplo (R2 da Coruja): com o exemplo pronto e a pessoa em outra apuração (a aba foi fechada durante o "Preparando", por exemplo), ele a leva ao exemplo primeiro.
    const caso = estadoDoExemplo().caso;
    if (caso && window.contextoCaso?.() !== caso) window.definirContextoCaso?.(caso, {force: true});
    if (gavetaAberta()) document.getElementById('mesa-menu')?.click();   // o tour pedido de dentro da gaveta aparece sem ela por cima
    s.ativo = true; document.addEventListener('keydown', teclas, true); mostrar(0);
    return true;
  }
  // O primeiro acesso: tour nunca visto (null) e exemplo pronto. Quem já viu ou pulou não vê de novo; "Ver o tour de novo" em Ajuda reinicia.
  function iniciarSeNovo(estado) {
    if (s.auto || s.ativo || !estado || estado.tour !== null || estado.exemplo?.estado !== 'pronto') return false;
    s.auto = true; return iniciar();
  }
  window.addEventListener('vlado-idioma', () => { if (s.ativo) mostrar(s.passo); });
  window.addEventListener('resize', () => { if (s.ativo && s.balao) posicionar(s.balao, s.alvo); });
  return {configurar: ({espera} = {}) => { if (Number.isFinite(espera)) espera_maxima = espera; }, iniciar, iniciarSeNovo, terminar, ativo: () => s.ativo, passo: () => s.passo, total: PASSOS.length};
})();
