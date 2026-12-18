'use strict';
// A apuração nova logo depois do primeiro envio, com o lote ainda na leitura: o inventário responde 200 com `estado: em_cadastro`, sem `corpus_id` e sem
// documentos (scripts/cadastrar_documentos.py, inventario_em_cadastro; antes era a falha interna «Falha ao processar a requisição no servidor»). A Documentos
// mostra o acervo vazio, sem erro, e o cabeçalho não diz «Versão dos documentos: null». Dados sintéticos; sem servidor.
const test = require('node:test');
const assert = require('node:assert/strict');
const {criarMesa} = require('./dom_minimo.cjs');

const ID = 'apuracao_' + '0123456789abcdef'.repeat(2);
const EM_CADASTRO = {caso_id: ID, titulo: 'Apuração sintética nova', corpus_id: null, total_documentos: 0, documentos: [], recibos: [],
  limite_de_documentos: {usados: 0, limite: 20, restante: 20, de_onde: 'instalacao'}, fontes_web: {modo: 'somente_documental', dominio_permitido: null},
  capturas_web: 0, estado: 'em_cadastro', lotes_pendentes: ['0'.repeat(32)], origens_divergentes: [], origens_divergentes_sem_documento: false};

async function abrir(inventario) {
  const mesa = criarMesa({desktop: true, modo: 'piloto', papel: 'admin', url: `http://127.0.0.1:8765/?area=documentos&caso=${ID}`,
    catalogo: [{id: ID, titulo: 'Apuração sintética nova', rodadas: []}],
    api: operacao => ({inventario, 'diligencias-listar': {resultados: []}}[operacao] || {})});
  await mesa.esperar(20);
  return mesa;
}

test('a apuração em cadastro abre a Documentos vazia, sem erro e sem «null» no cabeçalho', async () => {
  const mesa = await abrir(EM_CADASTRO);
  assert.equal(mesa.$('mesa-versao').textContent, 'Documentos, achados e fontes', 'sem versão ainda: a nota neutra do cabeçalho');
  assert.equal(mesa.$('mesa-acervo-erro').hidden, true, 'nenhum erro na Documentos');
  assert.match(mesa.$('mesa-acervo-lista').textContent, /Nenhum documento nesta apuração ainda/);
  assert.equal(mesa.$('mesa-acervo-status').textContent, 'Os originais estão preservados; a extração não substitui a conferência.');
});

test('depois da leitura, o inventário com corpus_id volta a dar a versão no cabeçalho', async () => {
  const mesa = await abrir({...EM_CADASTRO, corpus_id: `${ID}_v1`, estado: 'cadastrado_aguardando_pergunta', lotes_pendentes: undefined});
  assert.equal(mesa.$('mesa-versao').textContent, 'Versão dos documentos: v1');
  assert.equal(mesa.$('mesa-versao').title, `${ID}_v1`);
});
