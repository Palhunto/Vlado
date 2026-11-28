'use strict';
// Pedido via LAI em Pedidos e prazos (Onda 4, item 6, PROD-07; docs/design/componentes.md#lai-prazos; contrato: .maestro/equipe/CONTRATO_LAI_ROTAS.md).
// Esta parte: o módulo, o cartão do pedido na lista de Diligências e o formulário "Registrar protocolo" (perfil de prazos, prévia, regulamento não cadastrado).
// Três regras valem para tudo aqui: a tela não calcula data nem feriado (mostra o que lai-calcular e lai-detalhe devolvem, com a norma ao lado);
// o Vlado avisa e não age; o Vlado descreve o registro e não julga o órgão ("venceu sem resposta registrada", nunca "descumpriu" ou "atrasou").
window.Lai = (() => {
  const t = (texto, vars) => window.I18N ? window.I18N.t(texto, vars)
    : Object.entries(vars || {}).reduce((fim, [nome, valor]) => fim.split(`{${nome}}`).join(String(valor)), texto);
  const ingles = () => window.I18N?.idioma?.() === 'en';
  const rid = () => window.crypto.randomUUID().replace(/-/g, '').slice(0, 32);
  const modoLocal = () => document.body.dataset.modo === 'local';
  const pode = operacao => !window.Sessao?.pode || window.Sessao.pode(operacao);

  // ---------- Datas e horas: só exibição (a conta é do servidor) ----------
  const SEMANA = {pt: ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado'], en: ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']};
  const partes = iso => String(iso || '').split('-').map(Number);
  const dataBr = iso => { const [a, m, d] = String(iso || '').split('-'); return a && m && d ? `${d}/${m}/${a}` : String(iso || ''); };
  // "segunda, 28/12/2026" / "Monday 28/12/2026": o dia da semana vem sempre junto da data, e a data fica em dia, mês e ano nos dois idiomas
  function diaSemana(iso) {
    const [a, m, d] = partes(iso); if (!a || !m || !d) return String(iso || '');
    const nome = SEMANA[ingles() ? 'en' : 'pt'][new Date(Date.UTC(a, m - 1, d)).getUTCDay()];
    return ingles() ? `${nome} ${dataBr(iso)}` : `${nome}, ${dataBr(iso)}`;
  }
  const semanaCurta = iso => { const [a, m, d] = partes(iso); return SEMANA[ingles() ? 'en' : 'pt'][new Date(Date.UTC(a, m - 1, d)).getUTCDay()]; };
  const horaBr = hora => { const [h, m] = String(hora || '').split(':'); return h === undefined ? '' : ingles() ? `${h}:${m}` : `${h}h${m}`; };
  const FUSOS = [['America/Sao_Paulo', 'Brasília (UTC−3)', 'Brasília'], ['America/Manaus', 'Amazonas, Mato Grosso, Mato Grosso do Sul, Rondônia e Roraima (UTC−4)', 'Amazonas'],
    ['America/Rio_Branco', 'Acre e oeste do Amazonas (UTC−5)', 'Acre'], ['America/Noronha', 'Fernando de Noronha (UTC−2)', 'Fernando de Noronha']];
  const GRUPO_DO_FUSO = {'America/Sao_Paulo': 'America/Sao_Paulo', 'America/Fortaleza': 'America/Sao_Paulo', 'America/Recife': 'America/Sao_Paulo', 'America/Bahia': 'America/Sao_Paulo',
    'America/Belem': 'America/Sao_Paulo', 'America/Cuiaba': 'America/Manaus', 'America/Campo_Grande': 'America/Manaus', 'America/Manaus': 'America/Manaus', 'America/Porto_Velho': 'America/Manaus',
    'America/Boa_Vista': 'America/Manaus', 'America/Rio_Branco': 'America/Rio_Branco', 'America/Noronha': 'America/Noronha'};
  // "04/12/2026, 20h10 (Brasília)" / "04/12/2026, 20:10 (Brasília time)"
  function dataHoraFuso(data, hora, fuso) {
    const nome = (FUSOS.find(f => f[0] === (GRUPO_DO_FUSO[fuso] || fuso)) || [])[2];
    const lugar = nome ? (nome === 'Brasília' && ingles() ? 'Brasília time' : nome) : '';
    return `${dataBr(data)}${hora ? `, ${horaBr(hora)}` : ''}${lugar ? ` (${lugar})` : ''}`;
  }
  const ESFERAS = [['federal', 'Federal'], ['estadual', 'Estadual'], ['distrital', 'Distrital'], ['municipal', 'Municipal']];
  const PODERES = [['executivo', 'Executivo'], ['legislativo', 'Legislativo'], ['judiciario', 'Judiciário'], ['ministerio_publico', 'Ministério Público'], ['tribunal_de_contas', 'Tribunal de contas']];
  const CANAIS = [['falabr', 'Fala.BR'], ['sistema_estado_ou_municipio', 'Sistema do estado ou do município'], ['email', 'E-mail'], ['presencial', 'Presencial'], ['outro', 'Outro']];
  const UFS = 'AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO'.split(' ');
  const nomeDoPoder = id => t((PODERES.find(p => p[0] === id) || [])[1] || id || '');

  // ---------- Dados ----------
  let perfisPorCaso = new Map();
  const perfis = (caso, renovar = false) => {
    if (renovar || !perfisPorCaso.has(caso)) perfisPorCaso.set(caso, api('lai-perfis', {caso}).catch(erro => { perfisPorCaso.delete(caso); throw erro; }));
    return perfisPorCaso.get(caso);
  };
  const listar = caso => api('lai-listar', {caso});
  const disponivel = () => pode('lai-listar');

  // ---------- Pedaços de tela ----------
  const no = (tag, texto, classe) => element(tag, texto, classe);
  // atenção: "!" em aviso; vencido: "✕" em erro (cor nunca é o único sinal); info: nota discreta
  const aviso = (texto, nivel = 'atencao') => {
    const erro = nivel === 'vencido' || nivel === 'erro', forte = erro || nivel === 'atencao' || nivel === 'aviso';
    const p = no('p', undefined, forte ? `notice lai-aviso${erro ? ' lai-aviso-erro' : ''}` : 'small lai-nota');
    if (forte) { const sinal = no('span', erro ? '✕' : '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true'); p.append(sinal, ' '); }
    p.append(no('span', texto)); return p;
  };
  const link = (rotulo, aoClicar) => { const b = no('button', rotulo, 'link-botao'); b.type = 'button'; b.addEventListener('click', aoClicar); return b; };
  const botao = (rotulo, classe, aoClicar) => { const b = no('button', rotulo, classe || ''); b.type = 'button'; if (aoClicar) b.addEventListener('click', aoClicar); return b; };
  let regiao = null;
  function anunciar(texto) {
    if (!regiao) { regiao = no('p', '', 'lai-anuncio sr-only'); regiao.setAttribute('role', 'status'); document.body.append(regiao); }
    regiao.textContent = ''; setTimeout(() => { regiao.textContent = texto; }, 30);
  }

  // O selo de prazo do cartão: `selo` é código, nunca texto livre (contrato). A data e os dias vêm do servidor (proximo_prazo).
  function seloDoPrazo(pedido) {
    const p = pedido.proximo_prazo || {}, dias = p.dias, data = p.data ? diaSemana(p.data) : '';
    const feito = (texto, tipo) => { const s = no('span', texto, `lai-selo lai-selo-${tipo}`); return s; };
    switch (pedido.selo) {
      case 'vencido': return feito(t('✕ venceu em {data}', {data: p.data ? dataBr(p.data) : ''}), 'erro');
      case 'vence': return feito(dias === 0 ? t('! vence hoje') : dias === 1 ? t('! vence amanhã') : t('! vence em {n} dias · {data}', {n: dias, data}), 'aviso');
      case 'falta_ciencia': return feito(t('○ falta a data de ciência'), 'aviso');
      case 'em_dia': return feito(dias === 1 ? t('falta 1 dia · {data}', {data}) : t('faltam {n} dias · {data}', {n: dias, data}), 'neutro');
      case 'encerrado': return feito(t('Encerrado'), 'neutro');
      case 'sem_calculo': return feito(t('Sem cálculo: regulamento não cadastrado'), 'neutro');
      case 'ilegivel': return feito(t('✕ pedido ilegível'), 'erro');
      default: return feito(t('sem prazo'), 'neutro');
    }
  }

  // O cartão do pedido via LAI na lista de Diligências: sem protocolo, a ação principal é registrar o protocolo; com ele, o selo de prazo e o próximo prazo.
  function cartao(item, lista, {aoMudar} = {}) {
    const caixa = no('div', undefined, 'lai-cartao'); caixa.dataset.lai = item.id;
    const pedido = (lista?.pedidos || []).find(p => p.diligencia_id === item.id);
    if (!pedido) {
      if (pode('lai-criar')) caixa.append(botao(t('Registrar protocolo'), '', () => registrarProtocolo({caso: item.caso, diligencia: item, aoSalvar: () => aoMudar?.()})));
      else caixa.append(no('p', t('Este pedido ainda não foi protocolado.'), 'small'));
      return caixa;
    }
    caixa.dataset.pedido = pedido.id;
    const linha = no('p', undefined, 'lai-linha'); linha.append(seloDoPrazo(pedido));
    const prazo = pedido.proximo_prazo;
    if (prazo?.nome) linha.append(' ', no('span', `${t(prazo.nome)}${prazo.norma ? ` · ${prazo.norma}` : ''}`, 'small'));
    caixa.append(linha);
    if (pedido.perfil?.informado_por && pedido.proximo_prazo?.data) caixa.append(no('p', t('(Pelos prazos que {nome} informou, não conferidos pelo Vlado.)', {nome: pedido.perfil.informado_por}), 'small lai-marca-informado'));
    if (pedido.protocolo) caixa.append(no('p', `${t('Protocolo')} ${pedido.protocolo.numero || t('sem número registrado')} · ${dataHoraFuso(pedido.protocolo.data, pedido.protocolo.hora, pedido.protocolo.fuso)}`, 'small'));
    if (window.LaiPedido?.abrir) caixa.append(botao(t('Abrir pedido'), 'secondary', () => window.LaiPedido.abrir({caso: item.caso, id: pedido.id, diligencia: item, aoMudar})));
    return caixa;
  }

  // ---------- "Registrar protocolo" ----------
  const REGRA_DO_CORTE = 'Regra da CGU em material de capacitação, não em norma (F4).';
  // O nome de cada campo do perfil na tabela "Ver as regras". Os nomes das instâncias vêm do perfil (`instancia`): a tela não escreve "1ª instância" nem "CGU" por conta própria.
  const CAMPOS_DO_PERFIL = {resposta: 'Prazo de resposta', prorrogacao: 'Prorrogação', prorrogacao_antes_do_fim_do_prazo: 'Prorrogação: comunicar antes do fim do prazo', corte_de_hora: 'Hora de corte do dia',
    vencimento_em_dia_sem_expediente: 'Vencimento em dia sem expediente', dias_de_expediente_parcial: 'Dias de expediente parcial', reclamacao_abre_apos: 'Reclamação por omissão: abre depois de',
    reclamacao_prazo: 'Reclamação por omissão: prazo', reclamacao_decide: 'Reclamação por omissão: decisão', cgu_pratica_declarada: 'Prática declarada de decisão', cmri_decisao_sem_data: 'Decisão sem data calculável'};
  const nomeDoCampo = r => CAMPOS_DO_PERFIL[r.campo] ? t(CAMPOS_DO_PERFIL[r.campo])
    : /_recorrer$/.test(r.campo) ? t('Recurso: {instancia}', {instancia: r.instancia || r.campo}) : /_decidir$/.test(r.campo) ? t('Decisão: {instancia}', {instancia: r.instancia || r.campo}) : r.campo.replace(/_/g, ' ');
  function cartaoDoPerfil(perfil, lista) {
    const dono = lista?.find(p => p.id === perfil.id);
    const caixa = no('div', undefined, 'lai-perfil');
    caixa.append(no('p', t('Perfil: {ente} · versão de {data}', {ente: dono?.ente?.nome || perfil.id, data: dataBr(String(perfil.versao).slice(0, 10))}), 'lai-perfil-titulo'));
    if (dono) caixa.append(no('p', (dono.normas || []).map(n => n.nome.replace(/\s*\(.*\)$/, '')).join(', '), 'small'));
    if (perfil.informado_por) caixa.append(no('p', t('Pelos prazos que {nome} informou, não conferidos pelo Vlado.', {nome: perfil.informado_por}), 'small'));
    if (dono) {
      const regras = no('div', undefined, 'lai-regras'); regras.hidden = true;
      const tabela = no('table', undefined, 'lai-regras-tabela');
      const cab = no('tr'); for (const c of ['Regra', 'Dias', 'Norma', 'Artigo', 'Conferida em']) cab.append(no('th', t(c)));
      tabela.append(cab);
      for (const r of dono.regras || []) {
        const l = no('tr'); l.append(no('td', nomeDoCampo(r)), no('td', r.dias === null || r.dias === undefined ? '—' : String(r.dias)));
        const norma = no('td'); if (r.url) { const a = no('a', r.norma); a.href = r.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; norma.append(a); } else norma.append(r.norma);
        l.append(norma, no('td', r.artigo || ''), no('td', dataBr(r.conferida_em))); tabela.append(l);
      }
      regras.append(tabela, no('p', t(REGRA_DO_CORTE), 'small'));
      const ver = link(t('Ver as regras'), () => { regras.hidden = !regras.hidden; ver.setAttribute('aria-expanded', String(!regras.hidden)); }); ver.setAttribute('aria-expanded', 'false');
      caixa.append(ver, regras);
    }
    return caixa;
  }

  // Os avisos do servidor vêm em português (texto pronto). Em inglês a tela os traduz pelo CÓDIGO do aviso, como os erros: cada modelo casa com o texto do servidor, tira os valores e monta a frase;
  // o que não casa fica como o servidor mandou, inteiro (nunca meio traduzido).
  const AVISOS = [
    ['resposta_vence', /^O prazo de (\d+) dias para a resposta, previsto em (.+), vence hoje \((\d{2}\/\d{2}\/\d{4})\)\.$/, 'O prazo de {dias} dias para a resposta, previsto em {norma}, vence hoje ({data}).', ['dias', 'norma', 'data']],
    ['resposta_vence', /^O prazo de (\d+) dias para a resposta, previsto em (.+), vence em 1 dia \((\d{2}\/\d{2}\/\d{4})\)\.$/, 'O prazo de {dias} dias para a resposta, previsto em {norma}, vence em 1 dia ({data}).', ['dias', 'norma', 'data']],
    ['resposta_vence', /^O prazo de (\d+) dias para a resposta, previsto em (.+), vence em (\d+) dias \((\d{2}\/\d{2}\/\d{4})\)\.$/, 'O prazo de {dias} dias para a resposta, previsto em {norma}, vence em {n} dias ({data}).', ['dias', 'norma', 'n', 'data']],
    ['resposta_vencida', /^Vencido sem resposta registrada: o prazo de (\d+) dias, previsto em (.+?), venceu em (\d{2}\/\d{2}\/\d{4})\. Cabível: reclamação por omissão, à (.+?), de (\d{2}\/\d{2}\/\d{4}) a (\d{2}\/\d{2}\/\d{4}), prevista em (.+)\.$/, 'Vencido sem resposta registrada: o prazo de {dias} dias, previsto em {norma}, venceu em {data}. Cabível: reclamação por omissão, à {autoridade}, de {de} a {ate}, prevista em {norma2}.', ['dias', 'norma', 'data', 'autoridade', 'de', 'ate', 'norma2']],
    ['resposta_vencida', /^Vencido sem resposta registrada: o prazo de (\d+) dias, previsto em (.+?), venceu em (\d{2}\/\d{2}\/\d{4})\. Cabível: reclamação por omissão, à (.+?), a partir de (\d{2}\/\d{2}\/\d{4}); o fim da janela atravessa a suspensão e fica sem data até ela terminar\.$/, 'Vencido sem resposta registrada: o prazo de {dias} dias, previsto em {norma}, venceu em {data}. Cabível: reclamação por omissão, à {autoridade}, a partir de {de}; o fim da janela atravessa a suspensão e fica sem data até ela terminar.', ['dias', 'norma', 'data', 'autoridade', 'de']],
    ['resposta_vencida', /^Vencido sem resposta registrada: o prazo de (\d+) dias, previsto em (.+?), venceu em (\d{2}\/\d{2}\/\d{4})\. O perfil deste ente não prevê reclamação por omissão: consulte o regulamento\.$/, 'Vencido sem resposta registrada: o prazo de {dias} dias, previsto em {norma}, venceu em {data}. O perfil deste ente não prevê reclamação por omissão: consulte o regulamento.', ['dias', 'norma', 'data']],
    ['janela_reclamacao_aberta', /^A reclamação por omissão está aberta até (\d{2}\/\d{2}\/\d{4}), conforme (.+); a resposta ainda não está registrada\.$/, 'A reclamação por omissão está aberta até {data}, conforme {norma}; a resposta ainda não está registrada.', ['data', 'norma']],
    ['janela_reclamacao_perdida', /^A janela da reclamação por omissão, de (\d{2}\/\d{2}\/\d{4}) a (\d{2}\/\d{2}\/\d{4}), prevista em (.+), terminou sem reclamação registrada\.$/, 'A janela da reclamação por omissão, de {de} a {ate}, prevista em {norma}, terminou sem reclamação registrada.', ['de', 'ate', 'norma']],
    ['janela_recurso_aberta', /^A janela para o recurso a (.+) está aberta até (\d{2}\/\d{2}\/\d{4}) \(último dia\) conforme (.+)\.$/, 'A janela para o recurso a {instancia} está aberta até {data} (último dia) conforme {norma}.', ['instancia', 'data', 'norma']],
    ['janela_recurso_aberta', /^A janela para o recurso a (.+) está aberta até (\d{2}\/\d{2}\/\d{4}) \(restam 1 dia\) conforme (.+)\.$/, 'A janela para o recurso a {instancia} está aberta até {data} (restam 1 dia) conforme {norma}.', ['instancia', 'data', 'norma']],
    ['janela_recurso_aberta', /^A janela para o recurso a (.+) está aberta até (\d{2}\/\d{2}\/\d{4}) \(restam (\d+) dias\) conforme (.+)\.$/, 'A janela para o recurso a {instancia} está aberta até {data} (restam {n} dias) conforme {norma}.', ['instancia', 'data', 'n', 'norma']],
    ['janela_recurso_perdida', /^Prazo de recurso perdido; consulte o regulamento do ente\.$/, 'Prazo de recurso perdido; consulte o regulamento do ente.', []],
    ['decisao_vencida', /^O prazo de (\d+) dias para a decisão \((.+?)\), previsto em (.+), venceu em (\d{2}\/\d{2}\/\d{4}) sem decisão registrada\.$/, 'O prazo de {dias} dias para a decisão ({instancia}), previsto em {norma}, venceu em {data} sem decisão registrada.', ['dias', 'instancia', 'norma', 'data']],
    ['reclamacao_decisao_vencida', /^O prazo de (\d+) dias para decidir a reclamação, previsto em (.+), venceu em (\d{2}\/\d{2}\/\d{4}) sem decisão registrada\.$/, 'O prazo de {dias} dias para decidir a reclamação, previsto em {norma}, venceu em {data} sem decisão registrada.', ['dias', 'norma', 'data']],
    ['reclamacao_fora_da_janela', /^A reclamação foi apresentada em (\d{2}\/\d{2}\/\d{4}), fora da janela de (\d{2}\/\d{2}\/\d{4}) a (\d{2}\/\d{2}\/\d{4}), prevista em (.+)\.$/, 'A reclamação foi apresentada em {data}, fora da janela de {de} a {ate}, prevista em {norma}.', ['data', 'de', 'ate', 'norma']],
    ['recurso_fora_da_janela', /^O recurso a (.+?) consta como apresentado em (\d{2}\/\d{2}\/\d{4}), fora da janela de (\d{2}\/\d{2}\/\d{4}) a (\d{2}\/\d{2}\/\d{4}), prevista em (.+)\. O Vlado não decide se vale\.$/, 'O recurso a {instancia} consta como apresentado em {data}, fora da janela de {de} a {ate}, prevista em {norma}. O Vlado não decide se vale.', ['instancia', 'data', 'de', 'ate', 'norma']],
    ['prorrogacao_depois_do_prazo', /^A prorrogação foi comunicada em (\d{2}\/\d{2}\/\d{4}), depois do prazo inicial de (\d+) dias \(vencido em (\d{2}\/\d{2}\/\d{4})\), previsto em (.+)\. O vencimento original aparece como vencido e o prorrogado como alegado; o Vlado não decide qual vale\.$/, 'A prorrogação foi comunicada em {data}, depois do prazo inicial de {dias} dias (vencido em {vencido}), previsto em {norma}. O vencimento original aparece como vencido e o prorrogado como alegado; o Vlado não decide qual vale.', ['data', 'dias', 'vencido', 'norma']],
    ['prorrogacao_sem_justificativa', /^Não há justificativa registrada para a prorrogação; a norma exige justificativa expressa, prevista em (.+)\.$/, 'Não há justificativa registrada para a prorrogação; a norma exige justificativa expressa, prevista em {norma}.', ['norma']],
    ['prazos_suspensos', /^Os prazos estão suspensos desde (\d{2}\/\d{2}\/\d{4}), sem data de fim registrada(?: \((.+?)\))?\. O Vlado recalcula quando a suspensão terminar\.$/, 'Os prazos estão suspensos desde {desde}, sem data de fim registrada ({norma}). O Vlado recalcula quando a suspensão terminar.', ['desde', 'norma']],
    ['portaria_do_ano_pendente', /^A portaria anual do MGI de (\d{4}) ainda não foi publicada \(conferido em (\d{2}\/\d{2}\/\d{4})\)\. Constam os feriados de data fixa em lei; a Sexta-Feira da Paixão consta porque a administração federal a observou como feriado nacional na portaria de (\d{4}), e deve ser conferida quando a portaria de (\d{4}) sair\.$/, 'A portaria anual do MGI de {ano} ainda não foi publicada (conferido em {data}). Constam os feriados de data fixa em lei; a Sexta-Feira da Paixão consta porque a administração federal a observou como feriado nacional na portaria de {anterior}, e deve ser conferida quando a portaria de {ano2} sair.', ['ano', 'data', 'anterior', 'ano2']],
    ['pontos_facultativos_ausentes', /^A portaria dos pontos facultativos federais de (\d{4}) não está cadastrada: o prazo não os considera\. Confirme os dias sem expediente do órgão\.$/, 'A portaria dos pontos facultativos federais de {ano} não está cadastrada: o prazo não os considera. Confirme os dias sem expediente do órgão.', ['ano']],
    ['feriados_nacionais_ausentes', /^Não há tabela de feriados nacionais de (\d{4}); confira os dias sem expediente do prazo\.$/, 'Não há tabela de feriados nacionais de {ano}; confira os dias sem expediente do prazo.', ['ano']],
    ['fuso_diferente', /^A hora foi informada em (.+?) \((.+?)\) e a contagem vale no fuso do sistema que recebeu o pedido \((.+?), (.+?)\): no horário do sistema o registro foi às (\d{2}:\d{2}) de (\d{2}\/\d{2}\/\d{4})\.$/, 'A hora foi informada em {a} ({ua}) e a contagem vale no fuso do sistema que recebeu o pedido ({b}, {ub}): no horário do sistema o registro foi às {hora} de {data}.', ['a', 'ua', 'b', 'ub', 'hora', 'data']],
  ];
  const MARCA_PT = /\s*\(Pelos prazos que (.+?) informou, não conferidos pelo Vlado\.\)\s*$/;
  function traduzirAviso(codigo, texto) {
    if (!ingles()) return texto;
    for (const [cod, rx, chave, nomes] of AVISOS) {
      if (cod !== codigo) continue;
      const m = rx.exec(texto); if (!m) continue;
      const vars = {}; nomes.forEach((n, i) => { vars[n] = m[i + 1] === undefined ? '' : m[i + 1]; });
      if (codigo === 'prazos_suspensos' && !vars.norma) return t('Os prazos estão suspensos desde {desde}, sem data de fim registrada. O Vlado recalcula quando a suspensão terminar.', vars);
      return t(chave, vars);
    }
    return texto;
  }
  // O texto de um aviso do servidor na língua da tela, com UMA marca de prazo informado (a da tela, na língua dela): o servidor põe a dele em português no fim do texto dos avisos de prazo calculado
  // com prazos informados; ela sai e entra a da tela, só nos avisos que o servidor marcou
  function textoDoAviso(a, informadoPor = '') {
    const bruto = String(a.texto || ''), m = MARCA_PT.exec(bruto), quem = (m && m[1]) || a.informado_pela_pessoa || '';
    const base = traduzirAviso(a.codigo, bruto.replace(MARCA_PT, ''));
    const marcado = !!m || !!a.informado_pela_pessoa;
    return marcado && (quem || informadoPor) ? `${base} ${t('(Pelos prazos que {nome} informou, não conferidos pelo Vlado.)', {nome: quem || informadoPor})}` : base;
  }

  // Uma linha de data calculada: sempre com a norma ao lado (data sem norma não aparece)
  const MOTIVO_DO_AJUSTE = {fim_de_semana: 'é {dia}', feriado_nacional: 'é feriado nacional ({nome})', ponto_facultativo: 'é ponto facultativo ({nome})', dia_informado: 'foi confirmado como dia sem expediente ({nome})'};
  function explicarAjuste(prazo) {
    if (!prazo.ajustado) return '';
    const dia = semanaCurta(prazo.bruta), modelo = MOTIVO_DO_AJUSTE[prazo.motivo_do_ajuste];
    const motivo = modelo ? t(modelo, {dia, nome: prazo.nome_do_dia || ''}) : t('é dia sem expediente');
    return ` ${dataBr(prazo.bruta).slice(0, 5)} ${motivo}, ${t('e o prazo passa ao dia útil seguinte')}.`;
  }
  function previa(resposta, informadoPor) {
    const caixa = no('div', undefined, 'lai-previa');
    const marca = informadoPor ? ` ${t('(Pelos prazos que {nome} informou, não conferidos pelo Vlado.)', {nome: informadoPor})}` : '';
    const c = resposta.calculo;
    if (!c) return caixa;
    const linhas = [];
    if (c.d0) linhas.push(`${t('Data-base: {data}.', {data: diaSemana(c.d0)})}${c.texto_da_data_base ? ` ${c.texto_da_data_base}` : ''}`);
    const r = c.resposta?.inicial;
    if (r) linhas.push(`${t('A resposta vence na {data}.', {data: diaSemana(r.data)})}${explicarAjuste(r)} (${r.norma})${marca}`);
    const p = c.resposta?.prorrogado;
    if (p) linhas.push(`${t('Com prorrogação: {data}.', {data: diaSemana(p.data)}).replace(/\.$/, '')} (${p.norma})${marca}`);
    const o = c.reclamacao_por_omissao;
    if (o) linhas.push(`${t('Reclamação por omissão: de {de} a {ate}', {de: diaSemana(o.abre_util || o.abre), ate: diaSemana(o.fecha.data)})} · ${o.autoridade} (${o.norma})${marca}`);
    for (const l of linhas) caixa.append(no('p', l));
    for (const a of c.avisos || []) caixa.append(aviso(textoDoAviso(a, informadoPor || ''), a.nivel));
    return caixa;
  }

  const rotulo = (texto, controle, ajuda) => {
    const l = no('label', undefined, 'lai-campo'); l.append(no('span', t(texto), 'lai-rotulo'), controle);
    if (ajuda) l.append(no('span', t(ajuda), 'small lai-ajuda')); return l;
  };
  const lista = (opcoes, valor, traduzir = true) => {
    const s = no('select'); for (const [v, nome] of opcoes) { const o = no('option', traduzir ? t(nome) : nome); o.value = v; s.append(o); } s.value = valor; return s;
  };
  const campoTexto = (maximo, tipo = 'text') => { const i = no('input'); i.type = tipo; if (maximo) i.maxLength = maximo; return i; };

  // `diligencia`: o cartão de diligência do tipo "Pedido via LAI" a que o pedido nasce ligado
  function registrarProtocolo({caso, diligencia, aoSalvar, aoFechar, inicial = {}}) {
    const dialogo = no('dialog', undefined, 'human-review-dialog lai-dialogo'); dialogo.setAttribute('aria-labelledby', 'lai-protocolo-titulo');
    const titulo = no('h2', t('Registrar protocolo'), 'form-titulo'); titulo.id = 'lai-protocolo-titulo'; titulo.tabIndex = -1;
    const form = no('form', undefined, 'lai-form'); form.noValidate = true;
    const e = {esfera: 'federal', poder: 'executivo', uf: '', municipio: '', orgao: diligencia?.diligencia?.destinatario || '', data: '', hora: '', fuso: '', numero: '', canal: 'falabr', canalOutro: '', identidade: false, autor: '', informar: false};
    const navegador = (() => { try { return GRUPO_DO_FUSO[Intl.DateTimeFormat().resolvedOptions().timeZone] || ''; } catch (_) { return ''; } })();
    e.fuso = navegador || 'America/Sao_Paulo';
    // o que o servidor já sabe do pedido novo (refazer o pedido): órgão, esfera, poder, canal e identidade
    for (const k of ['esfera', 'poder', 'uf', 'municipio', 'orgao', 'canal']) if (typeof inicial[k] === 'string') e[k] = inicial[k];
    if (typeof inicial.identidade_preservada === 'boolean') e.identidade = inicial.identidade_preservada;
    const prazos = {nome: '', artigo: '', url: '', resposta: '', prorrogacao: '', tipo_dia: 'corridos', inicio: 'dia_seguinte', instancias: [{nome: '', recorrer: '', decidir: ''}]};

    // esfera, poder, ente
    const esferas = no('fieldset', undefined, 'lai-esferas'); esferas.append(no('legend', t('Esfera'), 'lai-rotulo'));
    for (const [valor, nome] of ESFERAS) {
      const l = no('label', undefined, 'lai-opcao'); const r = no('input'); r.type = 'radio'; r.name = 'lai-esfera'; r.value = valor; r.setAttribute('value', valor); r.checked = e.esfera === valor;
      r.addEventListener('change', () => { e.esfera = valor; ente(); recalcular(); }); l.append(r, no('span', t(nome))); esferas.append(l);
    }
    const poder = lista(PODERES, e.poder); poder.addEventListener('change', () => { e.poder = poder.value; recalcular(); });
    const uf = lista([['', '—'], ...UFS.map(u => [u, u])], '', false); uf.addEventListener('change', () => { e.uf = uf.value; recalcular(); });
    const municipio = campoTexto(200); municipio.addEventListener('input', () => { e.municipio = municipio.value; recalcular(); });
    const campoUf = rotulo('UF', uf), campoMunicipio = rotulo('Município', municipio);
    const ente = () => { campoUf.hidden = e.esfera === 'federal'; campoMunicipio.hidden = e.esfera !== 'municipal'; }; ente();
    const orgao = campoTexto(300); orgao.value = e.orgao; poder.value = e.poder; uf.value = e.uf; municipio.value = e.municipio; orgao.addEventListener('input', () => { e.orgao = orgao.value; });
    const campoOrgao = rotulo('Órgão ou entidade', orgao, 'Como aparece no sistema em que você pediu');

    // o perfil de prazos e a prévia
    const perfilCaixa = no('div', undefined, 'lai-perfil-caixa'); const previaCaixa = no('div', undefined, 'lai-previa-caixa'); previaCaixa.setAttribute('aria-live', 'polite');
    const data = campoTexto(0, 'date'); data.addEventListener('input', () => { e.data = data.value; recalcular(); });
    const hora = campoTexto(0, 'time'); hora.addEventListener('input', () => { e.hora = hora.value; recalcular(); });
    const fuso = lista(FUSOS.map(f => [f[0], f[1]]), e.fuso); fuso.addEventListener('change', () => { e.fuso = fuso.value; recalcular(); });
    const numero = campoTexto(100); numero.addEventListener('input', () => { e.numero = numero.value; });
    const canal = lista(CANAIS, e.canal); const canalOutro = campoTexto(200); const campoCanalOutro = rotulo('Qual canal', canalOutro); campoCanalOutro.hidden = true;
    canal.value = e.canal; canal.addEventListener('change', () => { e.canal = canal.value; campoCanalOutro.hidden = canal.value !== 'outro'; });
    canalOutro.addEventListener('input', () => { e.canalOutro = canalOutro.value; });
    const identidade = campoTexto(0, 'checkbox'); identidade.checked = e.identidade; identidade.addEventListener('change', () => { e.identidade = identidade.checked; });
    const campoIdentidade = no('label', undefined, 'lai-opcao'); campoIdentidade.append(identidade, no('span', t('Pedi identidade preservada')), no('span', t('Só registro: não muda o prazo.'), 'small lai-ajuda'));
    const autor = campoTexto(120); autor.addEventListener('input', () => { e.autor = autor.value; }); const campoAutor = rotulo('Seu nome', autor); campoAutor.hidden = !modoLocal();

    // regulamento não cadastrado: os prazos que a pessoa informa
    const informarCaixa = no('div', undefined, 'lai-informar'); informarCaixa.hidden = true;
    function desenharInformar() {
      informarCaixa.replaceChildren();
      const entrada = (nome, maximo, tipo = 'text') => { const i = campoTexto(maximo, tipo); i.addEventListener('input', () => { prazos[nome] = i.value; recalcular(); }); i.value = prazos[nome]; return i; };
      informarCaixa.append(no('h4', t('Norma'), 'lai-rotulo'), rotulo('Nome da norma', entrada('nome', 300)), rotulo('Artigo', entrada('artigo', 200)), rotulo('Link da norma', entrada('url', 500, 'url')),
        rotulo('Prazo de resposta (dias)', entrada('resposta', 4, 'number')), rotulo('Prorrogação (dias)', entrada('prorrogacao', 4, 'number')));
      const tipoDia = lista([['corridos', 'Corridos'], ['uteis', 'Úteis']], prazos.tipo_dia); tipoDia.addEventListener('change', () => { prazos.tipo_dia = tipoDia.value; recalcular(); });
      const inicio = lista([['dia_seguinte', 'Dia seguinte ao registro'], ['primeiro_dia_util_seguinte', 'Primeiro dia útil seguinte']], prazos.inicio); inicio.addEventListener('change', () => { prazos.inicio = inicio.value; recalcular(); });
      informarCaixa.append(rotulo('Tipo de dia', tipoDia), rotulo('Início da contagem', inicio));
      prazos.instancias.forEach((ins, i) => {
        const bloco = no('fieldset', undefined, 'lai-instancia'); bloco.append(no('legend', `${t('Instância')} ${i + 1}`, 'lai-rotulo'));
        for (const [campoNome, rot, tipo] of [['nome', 'Nome da instância', 'text'], ['recorrer', 'Dias para recorrer', 'number'], ['decidir', 'Dias para decidir', 'number']]) {
          const c = campoTexto(campoNome === 'nome' ? 200 : 4, tipo); c.value = ins[campoNome]; c.addEventListener('input', () => { ins[campoNome] = c.value; recalcular(); }); bloco.append(rotulo(rot, c));
        }
        informarCaixa.append(bloco);
      });
      if (prazos.instancias.length < 8) informarCaixa.append(botao(t('+ Instância'), 'secondary', () => { prazos.instancias.push({nome: '', recorrer: '', decidir: ''}); desenharInformar(); }));
    }
    const prazosInformados = () => {
      if (!e.informar || e.estado !== 'sem_perfil' && !e.informadoAtivo) return undefined;
      const n = v => v === '' ? undefined : Number(v);
      return {norma: {nome: prazos.nome, artigo: prazos.artigo, url: prazos.url}, resposta_dias: n(prazos.resposta), ...(n(prazos.prorrogacao) ? {prorrogacao_dias: n(prazos.prorrogacao)} : {}),
        tipo_dia: prazos.tipo_dia, inicio: prazos.inicio, instancias: prazos.instancias.map(i => ({nome: i.nome, recorrer_dias: n(i.recorrer), ...(n(i.decidir) !== undefined ? {decidir_dias: n(i.decidir)} : {})}))};
    };

    // a prévia: lai-calcular com o que o formulário já tem, sem gravar
    let versao = 0, pedido = null, tempo = null;
    const corpoDoCalculo = () => ({caso, esfera: e.esfera, poder: e.poder, ...(e.esfera !== 'federal' && e.uf ? {uf: e.uf} : {}), ...(e.esfera === 'municipal' && e.municipio.trim() ? {municipio: e.municipio.trim()} : {}),
      ...(e.orgao.trim() ? {orgao: e.orgao.trim()} : {}), ...(e.data ? {data: e.data} : {}), ...(e.hora ? {hora: e.hora} : {}), ...(e.fuso ? {fuso: e.fuso} : {}), ...(prazosInformados() ? {prazos_informados: prazosInformados()} : {})});
    function recalcular() {
      clearTimeout(tempo); const minha = ++versao;
      tempo = setTimeout(async () => {
        previaCaixa.setAttribute('aria-busy', 'true'); previaCaixa.replaceChildren(no('p', t('Calculando…'), 'small'));
        let resposta, lai = null;
        try { [resposta, lai] = await Promise.all([api('lai-calcular', corpoDoCalculo()), perfis(caso).catch(() => null)]); }
        catch (erro) {
          if (minha !== versao) return;
          previaCaixa.removeAttribute('aria-busy'); previaCaixa.replaceChildren(aviso(t(prazosInformados() && erro.message ? erro.message : 'Não deu para calcular os prazos agora. O protocolo pode ser registrado, e o cálculo volta ao abrir o pedido.')));
          return;
        }
        if (minha !== versao) return;
        e.estado = resposta.estado; e.informadoAtivo = !!resposta.perfil?.informado_por; previaCaixa.removeAttribute('aria-busy');
        perfilCaixa.replaceChildren(); previaCaixa.replaceChildren();
        if (resposta.estado === 'sem_perfil') {
          perfilCaixa.append(semPerfil(resposta));
          if (e.informar) { informarCaixa.hidden = false; }
        } else {
          informarCaixa.hidden = true; if (resposta.perfil) perfilCaixa.append(cartaoDoPerfil(resposta.perfil, lai?.perfis));
          if (resposta.estado === 'calculado') previaCaixa.append(previa(resposta, resposta.perfil?.informado_por));
          else if (resposta.estado === 'sem_data') previaCaixa.append(aviso(resposta.texto || t('sem data'), 'info'));
        }
        if (resposta.estado === 'sem_perfil' && e.informar && resposta.perfil) { perfilCaixa.append(cartaoDoPerfil(resposta.perfil, lai?.perfis)); if (resposta.calculo) previaCaixa.append(previa(resposta, resposta.perfil.informado_por)); }
      }, 250);
    }
    // o cartão "Regulamento não cadastrado" (padrão "Limite atingido" de estados: aviso, não erro)
    function semPerfil(resposta) {
      const caixa = no('section', undefined, 'estado-bloco estado-aviso lai-sem-perfil'); caixa.dataset.estado = 'sem-perfil';
      const titulo = no('p', undefined, 'estado-titulo'); const sinal = no('span', '!', 'estado-sinal-texto'); sinal.setAttribute('aria-hidden', 'true'); titulo.append(sinal, no('span', t('Regulamento não cadastrado')));
      const ente = e.esfera === 'federal' ? nomeDoPoder(e.poder) : e.esfera === 'municipal' ? (e.municipio || t('este município')) : (e.uf || t('este estado'));
      const texto = resposta.poder_sem_perfil_padrao ? t('Cada poder regula os recursos no seu âmbito (LAI, art. 18), e o Vlado não tem perfil padrão para {poder}.', {poder: nomeDoPoder(e.poder)})
        : t('O Vlado ainda não tem os prazos de {ente} conferidos na norma. Por isso, não calcula recurso nem reclamação para este pedido.', {ente});
      caixa.append(titulo, no('p', texto, 'estado-texto'), no('p', t('Pela LAI, art. 11, a resposta é de até 20 dias, prorrogáveis por mais 10. O início da contagem e os recursos dependem do regulamento de {ente} (LAI, art. 45).', {ente}), 'small'));
      const acoes = no('div', undefined, 'actions');
      acoes.append(botao(t('Informar os prazos do regulamento'), 'secondary', () => { e.informar = true; desenharInformar(); informarCaixa.hidden = false; informarCaixa.querySelector('input')?.focus(); }),
        link(t('Registrar sem prazos'), () => { e.informar = false; informarCaixa.hidden = true; salvar(); }));
      caixa.append(acoes); return caixa;
    }

    // salvar: lai-criar grava o protocolo como primeiro evento; a conta da sessão assina (o nome só no modo local)
    const erroGeral = no('p', undefined, 'form-erro lai-erro'); erroGeral.setAttribute('role', 'alert'); erroGeral.hidden = true;
    const registrar = botao(t('Registrar protocolo'), '', () => salvar()), cancelar = botao(t('Cancelar'), 'secondary', () => fechar());
    let ocupado = false, requisicao = rid();
    const falta = (campoNo, mensagem) => { erroGeral.textContent = mensagem; erroGeral.hidden = false; campoNo.focus?.(); };
    async function salvar() {
      if (ocupado) return;
      erroGeral.hidden = true;
      if (!e.orgao.trim()) return falta(orgao, t('Escreva o órgão ou entidade.'));
      if (!e.data) return falta(data, t('Escreva a data do registro.'));
      if (!e.hora) return falta(hora, t('Escreva a hora do registro: ela está no comprovante e muda a contagem.'));
      if (e.canal === 'outro' && !e.canalOutro.trim()) return falta(canalOutro, t('Diga qual foi o canal.'));
      if (modoLocal() && !e.autor.trim()) return falta(autor, t('Escreva o seu nome.'));
      ocupado = true; registrar.disabled = cancelar.disabled = true; registrar.textContent = t('Registrando…'); form.setAttribute('aria-busy', 'true');
      try {
        const informados = e.informar ? prazosInformados() : undefined;
        pedido = await api('lai-criar', {caso, requisicao_id: requisicao, diligencia_id: diligencia.id, esfera: e.esfera, poder: e.poder, ...(e.esfera !== 'federal' && e.uf ? {uf: e.uf} : {}),
          ...(e.esfera === 'municipal' ? {municipio: e.municipio.trim()} : {}), orgao: e.orgao.trim(), data: e.data, hora: e.hora, fuso: e.fuso, canal: e.canal, ...(e.canal === 'outro' ? {canal_outro: e.canalOutro.trim()} : {}),
          ...(e.numero.trim() ? {numero: e.numero.trim()} : {}), identidade_preservada: e.identidade, ...(informados ? {prazos_informados: informados} : {}), ...(modoLocal() ? {autor: e.autor.trim()} : {})});
        const prazo = pedido.proximo_prazo?.data;
        anunciar(prazo ? t('Protocolo registrado. A resposta vence na {data}.', {data: diaSemana(prazo)}) : t('Protocolo registrado.'));
        fechar(); await aoSalvar?.(pedido);
      } catch (erro) {
        // o texto do servidor, acima das ações, e os campos como estavam; a mesma tentativa só se repete se nada mudou
        erroGeral.textContent = erro.message || t('Não deu para registrar o protocolo.'); erroGeral.hidden = false; requisicao = rid();
      } finally { ocupado = false; registrar.disabled = cancelar.disabled = false; registrar.textContent = t('Registrar protocolo'); form.removeAttribute('aria-busy'); }
    }
    function fechar() { try { dialogo.close(); } catch (_) { /* já fechado */ } dialogo.remove(); aoFechar?.(); }
    const pe = no('div', undefined, 'form-pe'); pe.append(cancelar, registrar);
    form.addEventListener('submit', ev => ev.preventDefault());
    form.append(esferas, rotulo('Poder', poder), campoUf, campoMunicipio, campoOrgao, perfilCaixa, informarCaixa, rotulo('Data do registro', data),
      rotulo('Hora do registro', hora, 'Está no comprovante. Muda a contagem: no Executivo federal, pedido depois das 19h conta como do dia útil seguinte.'), rotulo('Fuso', fuso), previaCaixa,
      rotulo('Número do protocolo (NUP ou equivalente)', numero), rotulo('Canal', canal), campoCanalOutro, campoIdentidade, campoAutor, erroGeral, pe);
    dialogo.append(titulo, form); document.body.append(dialogo);
    dialogo.addEventListener('cancel', ev => { if (ocupado) ev.preventDefault(); else dialogo.remove(); });
    dialogo.showModal(); titulo.focus(); recalcular();
    return {dialogo, form, fechar};
  }

  return {t, ingles, rid, pode, diaSemana, semanaCurta, dataBr, horaBr, dataHoraFuso, perfis, listar, disponivel, cartao, seloDoPrazo, registrarProtocolo, anunciar, aviso, link, botao, rotulo, lista, campoTexto, no,
    ESFERAS, PODERES, CANAIS, UFS, FUSOS, nomeDoPoder, previa, cartaoDoPerfil, textoDoAviso};
})();
