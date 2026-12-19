"""Respostas de erro sem o nome de documento de fonte protegida (P56; Leva 2 do Maestro, 18/12/2026).

(1) e (2), a observação da Tranca: as respostas de ERRO não passavam pela troca da fonte protegida. Com o original de um
documento protegido fora do disco, o preparar-pdfs (dono e repórter) e o inventário (leitor e editor, que não são donos)
respondiam «Arquivo ausente: casos/.../originais/D002_<nome guardado>.pdf». Pelo caminho real, em HTTP, no modo piloto com
contas sintéticas. Sem modelo e sem rede.
"""
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cadastrar_documentos as cadastro  # noqa: E402
from comum import ler_json  # noqa: E402
import fila_extracao  # noqa: E402
import fonte_protegida  # noqa: E402
import interface_pesquisa  # noqa: E402
import origens  # noqa: E402
from test_autorizacao import Http  # noqa: E402
from test_fila_extracao import gravador  # noqa: E402

RECEBIDO = 'Relato de Zefa Fonte.pdf'  # o nome com que o arquivo chegou: leva à fonte
CONTA = {'id': 'conta-sintetica', 'nome': 'Conta Sintética'}


@unittest.skipUnless(importlib.util.find_spec('pypdf'), 'Extrator PDF necessário')
class ErroSemNomeHttpTest(Http):
    def setUp(self):
        super().setUp()
        from test_extracao_cadastro_pdf import pdf_sintetico
        envio = self.root / 'envio'
        envio.mkdir()
        cadastro.cadastrar(self.root, 'alpha', [pdf_sintetico(envio / RECEBIDO, ['Relato sintetico.'])], natureza='sinteticos')
        self.doc = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                        if d.get('nome_recebido') == RECEBIDO)
        self.guardado = Path(self.doc['arquivo']).name  # D002_Relato_de_Zefa_Fonte.pdf: o nome do arquivo na pasta de originais
        self.assertIn('Zefa', self.guardado)
        self.conta('Rui', 'rui', papel='reporter', casos=['alpha'])
        self.conta('Leo', 'leo', papel='leitor', casos=['alpha'])
        self.conta('Eva', 'eva', papel='editor', casos=['alpha'])
        self.pedidos = (('dono', self.admin, 'preparar-pdfs'), ('reporter', self.entrar('rui'), 'preparar-pdfs'),
                        ('leitor', self.entrar('leo'), 'inventario'), ('editor', self.entrar('eva'), 'inventario'))
        original = self.root / self.doc['arquivo']
        self.bytes_do_original = original.read_bytes()
        os.chmod(original, stat.S_IWRITE)
        original.unlink()  # o original sumiu do disco: a conferência do acervo recusa citando o arquivo

    def proteger(self):
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x',
                                      'documento_id': self.doc['id'], 'documento_sha256': self.doc['sha256'],
                                      'tipo': 'fonte_protegida'}, CONTA)
        self.assertIn(self.doc['id'], fonte_protegida.protegidos(self.root, 'alpha'))

    def sem_nome(self, corpo, onde):
        texto = json.dumps(corpo, ensure_ascii=False)
        self.assertNotIn(self.guardado, texto, f'{onde}: o nome do arquivo guardado apareceu')
        self.assertNotIn('Zefa', texto, f'{onde}: um pedaço do nome apareceu')

    def test_o_erro_do_preparar_pdfs_e_do_inventario_nao_cita_o_nome_do_protegido(self):
        # Controle: antes da proteção, o erro de quem lê a apuração cita o arquivo, como de qualquer documento.
        status, corpo = self.post(self.pedidos[2][1], 'inventario', {'caso': 'alpha'})
        self.assertEqual(status, 400, corpo)
        self.assertIn(self.guardado, corpo['erro'])
        self.proteger()
        for papel, sessao, operacao in self.pedidos:
            with self.subTest(papel=papel, operacao=operacao):
                status, corpo = self.post(sessao, operacao, {'caso': 'alpha'})
                self.assertEqual(status, 400, corpo)
                self.sem_nome(corpo, f'{papel} em {operacao}')
                # A mensagem da rota continua a dela, com o documento pelo id (a troca põe o id no lugar do nome do arquivo).
                self.assertTrue(corpo['erro'].startswith('Arquivo ausente: casos/alpha/'), corpo)
                self.assertIn(f'/originais/{self.doc["id"]}', corpo['erro'])

    def test_o_motivo_do_lote_na_falha_fechada_da_fila_nao_cita_o_nome(self):
        """A publicação que acha o acervo mudado e um original fora do disco recusa o lote citando o arquivo guardado
        (comum.conferir_arquivo), e a fila guarda esse motivo por 24 h. Com o manifesto ilegível, a troca da fila falha fechado:
        o motivo saía cru para quem alcança a apuração."""
        (self.root / self.doc['arquivo']).write_bytes(self.bytes_do_original)  # a recepção confere o acervo: o original no lugar
        self.proteger()
        recusa = ValueError(f'Arquivo ausente: {self.doc["arquivo"]}')  # a frase de conferir_arquivo, na publicação
        with mock.patch.object(fila_extracao, 'publicar_lote', side_effect=recusa):
            lote = self.server.fila.receber('alpha', gravador(('anexo.txt', b'Anexo sintetico.\n')), natureza='sinteticos')
            with self.assertRaisesRegex(ValueError, 'Arquivo ausente'):
                self.server.fila.aguardar(lote, 60)
        com_o_id = f'Arquivo ausente: {Path(self.doc["arquivo"]).parent.as_posix()}/{self.doc["id"]}'
        leitor = self.pedidos[2][1]
        status, _, bruto = self.get(leitor, '/api/fila?lote=' + lote)
        self.assertEqual(status, 200, bruto)
        self.assertEqual(json.loads(bruto)['lote']['motivo'], com_o_id)  # controle: legível, a troca da fila já põe o id
        (self.root / 'casos/alpha/manifesto.json').write_text('{"documentos": [', encoding='utf-8')
        for consulta in ('lote=' + lote, ''):
            with self.subTest(consulta=consulta):
                status, _, bruto = self.get(leitor, '/api/fila?' + consulta)
                self.assertEqual(status, 200, bruto)
                corpo = json.loads(bruto)
                self.sem_nome(corpo, f'fila com {consulta or "todos os lotes"}')
                nosso = corpo['lote'] if 'lote' in corpo else next(item for item in corpo['lotes'] if item['lote'] == lote)
                self.assertEqual((nosso['estado'], nosso['recibo'], nosso['motivo']), ('falha', None, com_o_id))

    def test_a_troca_que_falha_responde_a_frase_fixa(self):
        self.proteger()
        with mock.patch.object(interface_pesquisa.fonte_protegida, 'ocultar', side_effect=OSError('troca')):
            status, corpo = self.post(self.pedidos[2][1], 'inventario', {'caso': 'alpha'})
        self.assertEqual(status, 400, corpo)
        self.sem_nome(corpo, 'troca que falhou')
        self.assertTrue(corpo['erro'].startswith(interface_pesquisa.FALHA_INTERNA), corpo)


if __name__ == '__main__':
    unittest.main()
