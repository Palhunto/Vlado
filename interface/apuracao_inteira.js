'use strict';
// A apuração inteira num ZIP (PROD-08, Onda 4, item 7): o diálogo «Baixar a apuração inteira» (`ApuracaoInteira.abrir({caso, titulo, gatilho})`).
// Servidor: scripts/exportar_caso.py, rota apuracao-exportar-inteira (só o dono, por enquanto; no modo local, quem opera a Mesa). O servidor decide o que
// entra e lista, no manifesto do próprio ZIP, o que ficou de fora e por quê; a tela só explica, pede e baixa. O gancho é do Frontend: o botão
// «Baixar a apuração inteira» em Apurações e lixeira (gerenciar.js), com data-requer="apuracao-exportar-inteira".
// Uma exportação por vez nesta janela: fechar o diálogo não cancela o pedido (o arquivo ainda chega e é baixado), e abrir de novo mostra a espera em
// vez de pedir outro ZIP. Nenhuma função daqui lança: a falha aparece dentro do diálogo.
window.ApuracaoInteira = (() => {
  const OPERACAO = 'apuracao-exportar-inteira';
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const ingles = () => window.I18N?.idioma?.() === 'en';
  const no = (tag, texto, classe) => { const n = document.createElement(tag); if (texto !== undefined && texto !== null) n.textContent = texto; if (classe) n.className = classe; return n; };
  // Sem a sessão a tela não sabe o que o papel alcança: não oferece o download (o servidor continua sendo a barreira).
  const pode = () => typeof window.Sessao?.pode === 'function' && Boolean(window.Sessao.pode(OPERACAO));
  const botao = (rotulo, classe, aoClicar) => { const b = no('button', rotulo, classe || ''); b.type = 'button'; b.addEventListener('click', aoClicar); return b; };
  // atenção: «!»; erro: «✕» (a cor nunca é o único sinal). As classes são as do dossiê (dossie.css, que a Mesa inteira carrega).
  const aviso = (texto, nivel = 'atencao') => {
    const erro = nivel === 'erro', p = no('p', undefined, `notice dossie-aviso${erro ? ' dossie-aviso-erro' : ''}`);
    if (erro) p.setAttribute('role', 'alert');
    const sinal = no('span', erro ? '✕' : '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true');
    p.append(sinal, ' ', no('span', texto));
    return p;
  };
  const lista = itens => { const ul = no('ul', undefined, 'apuracao-inteira-lista'); for (const item of itens) ul.append(no('li', item)); return ul; };

  // O nome do arquivo é da tela, como no dossiê: apuracao_<apuração>_<data de hoje no computador de quem baixa>.zip
  function nomeDoArquivo(caso, agora = new Date()) {
    const dois = n => String(n).padStart(2, '0');
    return `apuracao_${caso}_${agora.getFullYear()}-${dois(agora.getMonth() + 1)}-${dois(agora.getDate())}.zip`;
  }
  // "12,3 MB" ou "12.3 MB": o tamanho do que chegou (o servidor só sabe o tamanho depois de montar)
  function tamanho(bytes) {
    const n = Math.max(0, Number(bytes) || 0), kb = Math.max(1, Math.ceil(n / 1024));
    const numero = (valor, casas) => new Intl.NumberFormat(ingles() ? 'en' : 'pt-BR', {maximumFractionDigits: casas}).format(valor);
    return kb < 1024 ? `${numero(kb, 0)} KB` : `${numero(n / (1024 * 1024), 1)} MB`;
  }
  // A frase da falha, na língua da tela: a do servidor vem com o `codigo`, que app.js já traduz; sem conexão, uma frase que diz o que fazer;
  // qualquer outra coisa (um erro da própria página) vira a frase genérica, nunca um texto técnico.
  const falhaDe = erro => {
    // o 403 desta rota quer dizer uma coisa só (a capacidade mudou com a tela aberta): a frase diz quem baixa, não a recusa genérica
    if (erro?.result?.codigo === 'operacao_proibida') return t('Só o dono da redação baixa a apuração inteira.');
    if (erro?.rede) return t('Sem conexão com o servidor. Tente de novo; se a apuração for muito grande, peça ao administrador da Mesa uma cópia completa.');
    return (erro?.result || erro?.status) && erro.message ? erro.message : t('Não foi possível completar a operação.');
  };

  // ---------- O pedido (um por vez nesta janela) ----------
  let andamento = null;   // {caso, promessa}: a promessa nunca rejeita; devolve {nome, bytes} ou {falha}
  function pedir(caso) {
    if (andamento) return andamento.promessa;
    const nome = nomeDoArquivo(caso), atual = {caso, promessa: null};
    andamento = atual;
    atual.promessa = (async () => {
      try {
        const arquivo = await api(OPERACAO, {caso}, true);
        download(arquivo, nome);
        return {nome, bytes: arquivo?.size};
      } catch (erro) {
        return {falha: falhaDe(erro)};
      }
    })().then(fim => { if (andamento === atual) andamento = null; return fim; });
    return atual.promessa;
  }

  // ---------- O diálogo ----------
  function abrir({caso, titulo, gatilho} = {}) {
    if (!caso || !window.Dialogo?.confirmar) return Promise.resolve(false);
    let desenhar = () => {};
    return window.Dialogo.confirmar({
      variante: 'simples', titulo: 'Baixar a apuração inteira', linha: titulo ? ['Apuração', titulo] : undefined, semAcoes: true, gatilho,
      preparar: ctx => { desenhar = montar(ctx, caso); },
      aoIdioma: () => desenhar(),
    }).catch(() => false);
  }

  // Monta o corpo e devolve a função que o redesenha (na troca de idioma e quando um pedido termina).
  function montar(ctx, caso) {
    ctx.corpo.classList.add('apuracao-inteira');
    let resultado = null, acompanhado = null;   // o que devolveu o pedido desta apuração que este diálogo fez ou encontrou em andamento
    const redesenhar = () => { if (!ctx.fechou()) desenhar(); };
    const acompanhar = promessa => { acompanhado = promessa; promessa.then(fim => { if (acompanhado === promessa) resultado = fim; redesenhar(); }); };
    if (andamento) { if (andamento.caso === caso) acompanhar(andamento.promessa); else andamento.promessa.then(redesenhar); }

    function desenhar() {
      const ocupado = Boolean(andamento), desta = andamento?.caso === caso, permitido = pode();
      const partes = [
        no('p', t('Um arquivo ZIP com tudo o que a Mesa guarda desta apuração, para levar com você ou guardar fora dela.')),
        no('h3', t('O que vai'), 'apuracao-inteira-titulo'),
        lista([t('os documentos originais, as páginas da web capturadas e o texto extraído de cada um;'), t('os quadros, o caderno e as notas;'),
          t('os pedidos de LAI e as diligências;'), t('os dossiês de verificação;'), t('as perguntas feitas à IA e as respostas das rodadas concluídas;'),
          t('o SHA-256 de cada arquivo, para conferir.')]),
        no('h3', t('O que fica de fora'), 'apuracao-inteira-titulo'),
        lista([t('o documento de fonte protegida: o original não vai, e o nome dele é trocado em todo o texto;'),
          t('as respostas da pergunta que ainda estava em andamento;'), t('o que está na lixeira;'), t('contas, senhas, chaves, rascunhos e o gasto com a IA.')]),
        aviso(t('O arquivo leva os documentos originais. Guarde-o como guardaria os próprios documentos.')),
        no('p', t('Dentro dele, COMO_CONFERIR.txt explica como conferir os arquivos, e o manifesto lista o que ficou de fora e por quê.'), 'small'),
        no('p', t('Até 512 MB. Acima disso, o administrador da Mesa faz uma cópia completa.'), 'small'),
      ];
      if (!permitido) partes.push(aviso(t('Só o dono da redação baixa a apuração inteira.')));
      if (resultado?.falha && !ocupado) partes.push(aviso(resultado.falha, 'erro'));
      const estado = no('p', undefined, 'small apuracao-inteira-estado'); estado.setAttribute('role', 'status'); estado.setAttribute('aria-live', 'polite');
      if (ocupado && desta) estado.textContent = t('Montando o arquivo. Numa apuração grande, isso leva alguns minutos, e o download começa sozinho. Não feche a Mesa até ele começar.');
      else if (ocupado) estado.textContent = t('Outra apuração está sendo montada nesta janela. Espere ela terminar para baixar esta.');
      else if (resultado?.nome) estado.textContent = t('Pronto: {nome} ({tamanho}). Para conferir os arquivos, abra COMO_CONFERIR.txt, que vai dentro dele.', {nome: resultado.nome, tamanho: tamanho(resultado.bytes)});
      partes.push(estado);
      const acoes = no('div', undefined, 'actions');
      if (permitido) {
        const baixar = botao(ocupado && desta ? t('Montando o arquivo…') : t('Baixar (ZIP)'), '', () => {
          if (andamento || !pode()) return;   // ocupado: o segundo clique não pede outro ZIP
          resultado = null;
          acompanhar(pedir(caso));
          desenhar();
        });
        if (ocupado) { baixar.setAttribute('aria-disabled', 'true'); if (desta) baixar.setAttribute('aria-busy', 'true'); }
        acoes.append(baixar);
      }
      acoes.append(botao(t('Fechar'), 'secondary', () => ctx.fechar(false)));
      partes.push(acoes);
      // O corpo é redesenhado inteiro: o foco volta ao botão na mesma posição (o de baixar, que a pessoa acabou de usar).
      const botoes = () => [...ctx.corpo.querySelectorAll('button')];
      const focado = botoes().indexOf(document.activeElement);
      ctx.corpo.replaceChildren(...partes);
      if (focado >= 0) botoes()[Math.min(focado, botoes().length - 1)]?.focus();
    }
    desenhar();
    return desenhar;
  }

  return {abrir, nomeDoArquivo, tamanho, ocupado: () => Boolean(andamento)};
})();
