'use strict';
// Caminhos dos roteiros Playwright pela barra lateral VISÍVEL da Mesa (a estrutura do canvas, Onda 3, fase 3).
// Cadastro, "Apurações e lixeira" e "Nova apuração" saíram da barra (ficam ocultos no DOM): clicar nos ids ocultos
// (#ver-gerenciar, #mesa-nova) não funciona mais. Quando a barra mudar de novo, só este arquivo muda.
//   Documentos              = barra lateral > Documentos (#area-documentos): lista, área de envio (#documentos-zona) e recibo
//   Nova apuração           = Visão geral > "Nova apuração" (#area-nova, passo 1: nome, natureza, fontes) > "Continuar para
//                             documentos" (passo 2: a mesma tela Documentos; o primeiro lote enviado cria a apuração)
//   Apurações e lixeira     = Visão geral > "Trocar de apuração" (some quando ainda não há apuração)
// A área "Cadastrar arquivos" (#area-cadastro, #cadastro-*) saiu (R4, P16.5): o envio de uma apuração que já existe é a área de
// envio de Documentos, e uma apuração nova nasce pela Nova apuração.
// Pré-condição: viewport de desktop (no celular a barra é uma gaveta; abra-a antes).

async function irParaDocumentos(pagina) {
  await pagina.click('#ver-documentos');
  await pagina.locator('#area-documentos:not([hidden])').waitFor();
}

async function irParaGerenciar(pagina) {
  await pagina.click('#ver-inicio');
  await pagina.click('#inicio-trocar');
}

async function irParaNovaApuracao(pagina) {
  await pagina.click('#ver-inicio');
  await pagina.click('#inicio-nova');
  await pagina.locator('#area-nova:not([hidden])').waitFor();
}

// Passo 1 da Nova apuração preenchido até "Continuar para documentos"; termina na tela Documentos (passo 2), ainda sem apuração criada.
async function criarApuracao(pagina, {nome, natureza = 'publicos', fontes = 'somente_documental', site = ''} = {}) {
  await irParaNovaApuracao(pagina);
  await pagina.fill('#nova-nome', nome);
  await pagina.selectOption('#nova-natureza', natureza);
  if (fontes === 'documentos_web') {
    await pagina.check('input[name="nova-fontes"][value="documentos_web"]');
    await pagina.fill('#nova-site', site);
  }
  await pagina.click('#nova-continuar');
  await pagina.locator('#area-documentos:not([hidden])').waitFor();
}

// Aviso de sigilo (item 9): enquanto a pessoa não confirma, a área de envio fica desabilitada e o lote não sai. Marca a caixa como a pessoa faria.
// Espera o estado do aviso chegar (a caixa, ou o rodapé que fica depois da confirmação). Sem nenhum dos dois, o servidor não tem o aviso, ou a tela ainda
// não o conhece, e não há o que marcar. `idCaixa` é a caixa da área de envio ('docs-sigilo-caixa') ou a da retomada da conversa ('continuidade-sigilo-caixa').
// Devolve true se marcou agora.
async function confirmarAviso(pagina, idCaixa = 'docs-sigilo-caixa', {timeout = 8000} = {}) {
  const caixa = pagina.locator(`#${idCaixa}`);
  const rodape = idCaixa === 'docs-sigilo-caixa' ? ', #documentos-sigilo-rodape .docs-sigilo-rodape' : '';
  try { await pagina.locator(`#${idCaixa}${rodape}`).first().waitFor({state: 'attached', timeout}); } catch { return false; }
  if (!(await caixa.count()) || !(await caixa.isVisible()) || await caixa.isChecked()) return false;
  await caixa.check();
  return true;
}

// O primeiro lote de uma apuração nova (passo 2 da Nova apuração), como a pessoa o envia: marca a caixa se o aviso já está na tela; se a tela ainda não
// o trouxe (no modo hospedado a Nova apuração pode abrir antes de a sessão dizer a versão do aviso), o servidor recusa o lote (aviso_sigilo_pendente), o aviso
// aparece com o erro, a pessoa marca a caixa e envia de novo. Devolve 'confirmado antes', 'recusado e reenviado' ou 'sem aviso'.
async function enviarPrimeiroLote(pagina, arquivos, {timeout = 60000} = {}) {
  const marcou = await confirmarAviso(pagina, 'docs-sigilo-caixa', {timeout: 3000});
  await pagina.setInputFiles('#documentos-zona input[type=file]', arquivos);
  if (marcou) return 'confirmado antes';
  const criada = () => pagina.waitForFunction(() => /^apuracao_[0-9a-f]{32}$/.test(window.contextoCaso?.() || ''), null, {timeout});
  const recusa = pagina.locator('.docs-sigilo-erro:not([hidden])');
  const desfecho = await Promise.race([criada().then(() => 'criada', () => 'tempo'), recusa.waitFor({timeout}).then(() => 'recusa', () => 'tempo')]);
  if (desfecho !== 'recusa') return 'sem aviso';
  await pagina.check('#docs-sigilo-caixa');
  await pagina.setInputFiles('#documentos-zona input[type=file]', arquivos);
  return 'recusado e reenviado';
}

// Envia arquivos pela área de envio de Documentos e espera o recibo do lote (novo, se já havia um de um lote anterior). Antes, confirma o aviso de sigilo como a
// pessoa faria; se a tela ainda não o trouxe e o servidor recusa o lote (aviso_sigilo_pendente), marca a caixa que aparece com o erro e envia de novo.
async function enviarArquivos(pagina, arquivos, {timeout = 60000} = {}) {
  const recibo = pagina.locator('#documentos-recibo');
  const antes = await recibo.evaluate(el => el.hidden ? '' : el.textContent).catch(() => '');
  await confirmarAviso(pagina, 'docs-sigilo-caixa', {timeout: 3000});
  await pagina.setInputFiles('#documentos-zona input[type=file]', arquivos);
  const recebido = () => pagina.waitForFunction(textoAntes => {
    const el = document.getElementById('documentos-recibo');
    return el && !el.hidden && el.textContent.includes('Recibo do lote') && el.textContent !== textoAntes;
  }, antes, {timeout});
  const recusa = pagina.locator('.docs-sigilo-erro:not([hidden])');
  const desfecho = await Promise.race([recebido().then(() => 'recibo', () => 'tempo'), recusa.waitFor({timeout}).then(() => 'recusa', () => 'tempo')]);
  if (desfecho === 'recusa') {
    await pagina.check('#docs-sigilo-caixa');
    await pagina.setInputFiles('#documentos-zona input[type=file]', arquivos);
    await recebido();
  } else if (desfecho === 'tempo') await recebido();   // repete a espera só para lançar o erro de sempre
}

// Diálogo de confirmação próprio da Mesa (Dialogo.confirmar, UX-16): substitui o confirm() do navegador, então page.once('dialog') não o alcança.
// A ação principal é o botão que não é "secondary" (".danger" nas destrutivas); Cancelar é o "secondary". Esc também cancela.
const DIALOGO = 'dialog.dialogo[open]';
async function dialogoConfirmar(pagina) {
  const caixa = pagina.locator(DIALOGO).last();
  await caixa.waitFor();
  await caixa.locator('.dialogo-acoes button:not(.secondary)').click();
  await caixa.waitFor({state: 'hidden'});
}
async function dialogoCancelar(pagina) {
  const caixa = pagina.locator(DIALOGO).last();
  await caixa.waitFor();
  await caixa.locator('.dialogo-acoes button.secondary').click();
  await caixa.waitFor({state: 'hidden'});
}

module.exports = {irParaDocumentos, irParaGerenciar, irParaNovaApuracao, criarApuracao, confirmarAviso, enviarPrimeiroLote, enviarArquivos, dialogoConfirmar, dialogoCancelar};
