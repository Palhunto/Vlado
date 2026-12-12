"""O nome recebido de documento de fonte protegida não entra na rodada nova (P56; Maestro, 28/11).

Marca o documento como protegido, cria a rodada pela conversa e faz chamadas de ferramenta simuladas (buscar, ler). O nome recebido e o nome do
arquivo não aparecem em nenhum arquivo da rodada (o índice incluído) nem em nenhuma resposta da ferramenta. O original vai como ``D001.<ext>`` e o
manifesto da rodada guarda o nome público. Também cobre um PDF com derivado (a linha "Original:"), a continuação que copia uma rodada antiga (a
antiga fica como estava) e a recusa quando o registro de origens não se lê. Sem modelo e sem rede.
"""
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cadastrar_documentos import cadastrar
import caderno
from codex_apuracao import ACTIVE, _entradas
from comum import ler_json, sha256
import fonte_protegida
import nova_rodada
import origens
from agente_fluxo_fixture import aguardar_fim, completar, esperar, PRAZO_DA_PREPARACAO_S
import test_codex_integracao as base

CONTA = {'id': 'conta-ana', 'nome': 'Ana Lima'}
PDF = Path(__file__).resolve().parents[1] / 'modelos/exemplo/campo_verde/documentos/aditivo_01_sintetico.pdf'
NOME_PDF = 'Relato_da_fonte_Joana_Prado.pdf'


class NomeProtegidoNaRodadaTest(unittest.TestCase):
    setUp = base.CodexIntegrationTest.setUp
    tool = base.CodexIntegrationTest.tool

    def proteger(self, documento_id):
        doc = next(d for d in caderno.documentos(self.root, 'alpha')['documentos'] if d.get('documento_id', d.get('id')) == documento_id)
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': documento_id,
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        self.assertIn(documento_id, fonte_protegida.protegidos(self.root, 'alpha'))
        manifesto = ler_json(self.root / 'casos/alpha/manifesto.json')
        vivo = next(d for d in manifesto['documentos'] if d['id'] == documento_id)
        return vivo['nome_recebido'], Path(vivo['arquivo']).name

    def perguntar(self, **extra):
        identificador = self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.', **extra})['conversa']
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        return identificador

    def sem_nome(self, run, respostas, segredos):
        for caminho in sorted(p for p in run.rglob('*') if p.is_file()):
            conteudo = caminho.read_bytes()
            for segredo in segredos:
                self.assertNotIn(segredo, str(caminho.relative_to(run)), f'{caminho.name}: o nome está no caminho')
                self.assertNotIn(segredo.encode('utf-8'), conteudo, f'{caminho.relative_to(run)}: o nome está no arquivo')
        texto = json.dumps(respostas, ensure_ascii=False, default=str)
        for segredo in segredos:
            self.assertNotIn(segredo, texto, 'o nome está numa resposta da ferramenta')

    def test_rodada_nova_e_ferramentas_sem_o_nome_recebido(self):
        nome, arquivo = self.proteger('D001')
        manifesto_antes = (self.root / 'casos/alpha/manifesto.json').read_bytes()
        identificador = self.perguntar()
        run = self.manager.contexts[identificador]['run']
        achado = self.tool(identificador, 'buscar', consulta='Alfabeto')
        lido = self.tool(identificador, 'ler', referencia=achado['resultados'][0]['referencia'])
        self.sem_nome(run, [achado, lido, self.manager.contexts[identificador]['manifest']], (nome, arquivo))
        da_rodada = next(d for d in _entradas(run, 'alpha', run.name)[0]['documentos'] if d['id'] == 'D001')
        self.assertEqual(da_rodada['nome_recebido'], fonte_protegida.rotulo('D001'))
        self.assertEqual(Path(da_rodada['arquivo']).name, 'D001.txt')
        self.assertEqual(sha256(run / 'entradas' / da_rodada['arquivo']), da_rodada['sha256'], 'o original é o mesmo, com outro nome')
        self.assertEqual(manifesto_antes, (self.root / 'casos/alpha/manifesto.json').read_bytes(), 'o manifesto do caso não muda')

    def test_pdf_com_derivado_e_recibo(self):
        origem = self.root / NOME_PDF
        shutil.copyfile(PDF, origem)
        cadastrar(self.root, 'alpha', [origem], natureza='sinteticos')
        documento = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos'] if d.get('derivados'))
        nome, arquivo = self.proteger(documento['id'])
        self.assertEqual(nome, NOME_PDF)
        run = nova_rodada.criar_rodada(self.root, 'R050', 'Pergunta?', caso='alpha', indice=True, mapear=lambda pdf: {'erro': 'sem medida'})
        manifesto, _ = _entradas(run, 'alpha', 'R050')
        da_rodada = next(d for d in manifesto['documentos'] if d['id'] == documento['id'])
        derivado = (run / 'entradas' / da_rodada['derivados'][0]['arquivo']).read_text(encoding='utf-8')
        self.assertIn(f"Original: {documento['id']}.pdf", derivado)
        self.sem_nome(run, [], (nome, arquivo, Path(NOME_PDF).stem))

    def test_continuacao_de_rodada_antiga_sem_o_nome_e_a_antiga_intacta(self):
        identificador = self.perguntar()
        antiga = self.manager.contexts[identificador]['run']
        completar(self.manager, identificador, 'Resposta técnica sintética.')
        self.assertEqual(aguardar_fim(self.manager, identificador)['estado'], 'concluido')
        nome, arquivo = self.proteger('D001')
        antes = {p.relative_to(antiga): sha256(p) for p in antiga.rglob('*') if p.is_file() and 'saidas' not in p.parts}
        self.manager.rpc.ready.clear()
        self.perguntar(conversa=identificador, pergunta='Complemento técnico sintético.')
        self.assertEqual(self.manager.contexts[identificador]['meta']['rodadas'], ['R001', 'R002'])
        nova = self.manager.contexts[identificador]['run']
        self.assertEqual(nova.name, 'R002')
        achado = self.tool(identificador, 'buscar', consulta='Alfabeto')
        lido = self.tool(identificador, 'ler', referencia=achado['resultados'][0]['referencia'])
        self.sem_nome(nova, [achado, lido], (nome, arquivo))
        depois = {p.relative_to(antiga): sha256(p) for p in antiga.rglob('*') if p.is_file() and 'saidas' not in p.parts}
        self.assertEqual(antes, depois, 'a rodada antiga não muda')
        self.assertIn(nome.encode('utf-8'), (antiga / 'entradas/casos/alpha/manifesto.json').read_bytes())

    def test_a_rodada_segue_a_regra_unica_dos_protegidos(self):
        """B1 da Coruja sobre e6f1c10: quem é protegido na rodada é o que fonte_protegida.protegidos responde, mesmo quando a lista de
        origens legíveis não traz o documento (o registro divergente que por_documento descarta)."""
        nome, arquivo = self.proteger('D001')
        with patch.object(origens, 'por_documento', return_value={}), \
                patch.object(fonte_protegida, 'protegidos', return_value=frozenset({'D001'})):
            run = nova_rodada.criar_rodada(self.root, 'R060', 'Pergunta?', caso='alpha', indice=True)
        self.sem_nome(run, [], (nome, arquivo))

    def arquivo_do_registro(self):
        pasta = origens.COLECAO.pasta(self.root, 'alpha')
        return sorted(next(p for p in pasta.glob('O*') if p.is_dir()).glob('*.json'))[0]

    @unittest.skipUnless(hasattr(fonte_protegida, 'divergencias'), 'a regra que falha fechada é a do Prumo (74c82c2)')
    def test_registro_divergente_continua_protegendo_na_rodada(self):
        nome, arquivo = self.proteger('D001')
        registro = self.arquivo_do_registro()
        registro.write_text(registro.read_text(encoding='utf-8').replace('"tipo": "fonte_protegida"', '"tipo": "adulterado"'),
                            encoding='utf-8')
        self.assertTrue(origens.COLECAO.listar(self.root, 'alpha')[0]['divergente'], 'o registro está divergente')
        identificador = self.perguntar()
        run = self.manager.contexts[identificador]['run']
        achado = self.tool(identificador, 'buscar', consulta='Alfabeto')
        lido = self.tool(identificador, 'ler', referencia=achado['resultados'][0]['referencia'])
        self.sem_nome(run, [achado, lido], (nome, arquivo))

    @unittest.skipUnless(hasattr(fonte_protegida, 'divergencias'), 'a regra que falha fechada é a do Prumo (74c82c2)')
    def test_registro_ilegivel_protege_todos_e_a_rodada_segue(self):
        nome, arquivo = self.proteger('D001')
        self.arquivo_do_registro().write_text('{não é json', encoding='utf-8')
        self.assertTrue(fonte_protegida.divergencias(self.root, 'alpha')['todos'])
        run = nova_rodada.criar_rodada(self.root, 'R061', 'Pergunta?', caso='alpha', indice=True)
        self.sem_nome(run, [], (nome, arquivo))
        manifesto, _ = _entradas(run, 'alpha', 'R061')
        self.assertTrue(all(d['nome_recebido'] == fonte_protegida.rotulo(d['id']) for d in manifesto['documentos']))


if __name__ == '__main__':
    unittest.main()
