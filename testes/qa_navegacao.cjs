'use strict';
const assert = require('node:assert/strict');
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
    await pagina.fill('#nova-sites-dominio', site);
    await pagina.click('.sites-adicionar');
  }
  await pagina.click('#nova-continuar');
  await pagina.locator('#area-documentos:not([hidden])').waitFor();
}

// Aviso de sigilo (item 9): enquanto a pessoa não confirma, a caixa do aviso está à vista e a área de envio bloqueada ANTES de qualquer envio (nos dois modos; Lume
// 21916a1 e 6d2e40b). Este passo exige isso e só então marca a caixa, como a pessoa faria: se a caixa não aparece, ou aparece sem bloquear a área, o roteiro falha, em vez de
// enviar e deixar o servidor recusar. A recusa do servidor (aviso_sigilo_pendente) tem teste próprio: test_recusa_sigilo_navegador.
// `idCaixa` é a da área de envio ('docs-sigilo-caixa') ou a da retomada da conversa ('continuidade-sigilo-caixa'). Espera o estado do aviso chegar: a caixa, ou o rodapé que
// fica depois da confirmação (apuração já confirmada: não há o que marcar). Sem nenhum dos dois, o aviso não veio e o roteiro falha. Devolve true se marcou agora.
async function confirmarAviso(pagina, idCaixa = 'docs-sigilo-caixa', {timeout = 20000} = {}) {
  const caixa = pagina.locator(`#${idCaixa}`);
  const retomada = idCaixa !== 'docs-sigilo-caixa';
  const rodape = retomada ? '' : ', #documentos-sigilo-rodape .docs-sigilo-rodape';
  await pagina.locator(`#${idCaixa}${rodape}`).first().waitFor({state: 'attached', timeout});   // se o aviso nunca vem, o erro é o do Playwright
  if (!(await caixa.count())) return false;   // rodapé: já confirmado nesta apuração
  await caixa.waitFor({state: 'visible', timeout});
  if (await caixa.isChecked()) return false;
  if (retomada) {
    assert.equal(await pagina.locator('#continuidade-sigilo-bloqueio').isVisible(), true, 'antes de confirmar o aviso, a retomada diz como liberar');
    assert.equal(await pagina.locator('#continuidade-cadastrar').isDisabled(), true, 'antes de confirmar o aviso, o cadastro da retomada está bloqueado');
  } else {
    assert.equal(await pagina.getAttribute('#documentos-zona', 'aria-disabled'), 'true', 'antes de confirmar o aviso, a área de envio está bloqueada');
  }
  await caixa.check();
  if (!retomada) assert.equal(await pagina.getAttribute('#documentos-zona', 'aria-disabled'), null, 'com a caixa marcada a área de envio libera');
  return true;
}

// Envia arquivos pela área de envio de Documentos (confirmando antes o aviso de sigilo, como acima) e espera o recibo do lote (novo, se já havia um de um lote anterior).
async function enviarArquivos(pagina, arquivos, {timeout = 60000} = {}) {
  const recibo = pagina.locator('#documentos-recibo');
  const antes = await recibo.evaluate(el => el.hidden ? '' : el.textContent).catch(() => '');
  await confirmarAviso(pagina);
  await pagina.setInputFiles('#documentos-zona input[type=file]', arquivos);
  await pagina.waitForFunction(textoAntes => {
    const el = document.getElementById('documentos-recibo');
    return el && !el.hidden && el.textContent.includes('Recibo do lote') && el.textContent !== textoAntes;
  }, antes, {timeout});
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

module.exports = {irParaDocumentos, irParaGerenciar, irParaNovaApuracao, criarApuracao, confirmarAviso, enviarArquivos, dialogoConfirmar, dialogoCancelar};
