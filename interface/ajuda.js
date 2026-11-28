'use strict';
// A ajuda no contexto: o botão "?" ao lado do rótulo de um conceito e o balão curto que explica (docs/design/componentes.md#primeiro-uso, "3. A ajuda no contexto").
// `Ajuda.botao('ocr')` devolve o botão; quem o monta o anexa logo depois do rótulo do conceito, nunca dentro do texto da resposta. Abre com clique ou Enter (passar o mouse não abre); fecha com Esc,
// com outro clique no "?" ou ao clicar fora, e devolve o foco ao "?". Um balão por vez, até 320 px, texto em 14. Os textos são da interface (pt; o inglês vem do dicionário).
// "Saiba mais" só aparece quando o conceito tem página no guia (a Documentação a escreve na Onda 5): hoje nenhum tem.
window.Ajuda = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const no = (tag, classe, texto) => { const n = document.createElement(tag); if (classe) n.className = classe; if (texto !== undefined) n.textContent = texto; return n; };
  // conceito -> {nome (do aria-label), texto, guia (página do guia, quando houver)}
  const CONCEITOS = {
    analise: {nome: 'Análise', texto: 'O trabalho da IA para responder uma pergunta: seis etapas sobre uma versão congelada dos documentos. Fica guardada como foi feita.'},
    versao: {nome: 'Versão dos documentos', texto: 'Os documentos como estavam quando a pergunta foi feita. Documentos novos entram numa versão nova; as análises antigas não mudam.'},
    ocr: {nome: 'Lida por OCR', texto: 'O texto desta página foi reconhecido a partir da imagem, no servidor da Mesa. Pode trocar letras e números: confira no original.'},
    natureza: {nome: 'Natureza', texto: 'Declaração documental: o documento afirma. Alegação atribuída: o documento diz que alguém afirma. Inferência: conclusão tirada dos documentos, que eles não dizem com essas palavras. Pendência: o que ainda falta confirmar.'},
    suporte: {nome: 'Suporte', texto: 'Quanto o trecho sustenta o que se afirma: sustentado, suporte parcial, não sustentado ou ilegível. “Não revisado” quer dizer que ninguém, nem a IA, avaliou ainda.'},
    revisao_ia: {nome: 'Revisão da IA', texto: 'Uma segunda etapa da IA confere se cada achado tem apoio nos documentos. Não é revisão humana nem independente.'},
    conferido: {nome: 'Conferido no original', texto: 'Uma pessoa abriu o original na página e confirmou que o trecho diz o que o achado diz. Só pessoas conferem.'},
    sinais: {nome: 'Sinais do texto', texto: 'Regras fixas que comparam a frase com o trecho da fonte: número diferente, quantificador mais forte, causa sem suporte e certeza onde a fonte só atribui. Não julgam a reportagem.'},
  };
  let aberto = null;   // {botao, balao}
  let contador = 0;
  function fechar(devolverFoco = true) {
    if (!aberto) return;
    const {botao, balao} = aberto; aberto = null; balao.remove(); botao.setAttribute('aria-expanded', 'false'); botao.removeAttribute('aria-describedby');
    if (devolverFoco) botao.focus();
  }
  function posicionar(botao, balao) {
    const r = botao.getBoundingClientRect(), largura = Math.min(320, window.innerWidth - 32), esquerda = Math.min(Math.max(16, r.left), Math.max(16, window.innerWidth - largura - 16));
    Object.assign(balao.style, {top: `${Math.round(r.bottom + 6 + window.scrollY)}px`, left: `${Math.round(esquerda + window.scrollX)}px`, width: `${largura}px`});
  }
  function abrir(botao, conceito) {
    if (aberto?.botao === botao) { fechar(); return; }
    fechar(false);
    const balao = no('div', 'ajuda-balao'); balao.id = `ajuda-balao-${++contador}`; balao.setAttribute('role', 'tooltip');
    balao.append(no('p', 'ajuda-texto', t(conceito.texto)));
    if (conceito.guia) { const mais = no('a', 'ajuda-saiba', t('Saiba mais')); mais.href = conceito.guia; balao.append(mais); }
    document.body.append(balao); posicionar(botao, balao); botao.setAttribute('aria-expanded', 'true'); botao.setAttribute('aria-describedby', balao.id); aberto = {botao, balao};
  }
  function botao(chave) {
    const conceito = CONCEITOS[chave]; if (!conceito) return null;
    const b = no('button', 'ajuda-botao', '?'); b.type = 'button'; b.setAttribute('aria-expanded', 'false'); b.dataset.ajuda = chave;
    b.setAttribute('aria-label', t('Ajuda: {conceito}', {conceito: t(conceito.nome)}));
    b.addEventListener('click', ev => { ev.stopPropagation(); abrir(b, conceito); });
    return b;
  }
  // Esc com o balão aberto só o fecha: nada mais reage a esse Esc (o tour, por exemplo, não pula)
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && aberto) { ev.stopImmediatePropagation(); ev.preventDefault(); fechar(); } }, true);
  document.addEventListener('click', ev => { if (aberto && !ev.target.closest?.('.ajuda-balao, .ajuda-botao')) fechar(false); });
  window.addEventListener('vlado-idioma', () => fechar(false));
  return {botao, fechar, conceitos: Object.keys(CONCEITOS), aberto: () => !!aberto};
})();
