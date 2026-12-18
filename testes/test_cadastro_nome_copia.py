"""O cadastro e os nomes de cópia, e o padrão do OCR de imagem na linha de comando (campanha de testes reais, 18/12).

1. O mesmo conteúdo duas vezes no lote ("edital.docx" e "edital (copia).docx"): o documento fica com o nome que não parece
   cópia, venha ele antes ou depois; o recibo guarda uma linha por arquivo recebido, com o nome de cada um.
2. A linha de comando lê as imagens avulsas por OCR quando o OCR está disponível; --sem-ocr-imagens desliga e --ocr-imagens
   pede mesmo sem ele (fica pendente sem Tesseract, como antes).
Só arquivos sintéticos em pasta temporária; sem modelo e sem rede.
"""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cadastrar_documentos as cadastro
import test_registros as fixtures
from comum import ler_json, sha256
from selecionar_caso import selecionar

CONTEUDO = 'Edital sintético número 7: prazo de trinta dias para as propostas.'


class NomeDeCopiaTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RegistrosTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        selecionar(self.root, None)
        self.pasta = self.root / 'recebidos'
        self.pasta.mkdir()

    def arquivo(self, nome, conteudo=CONTEUDO):
        caminho = self.pasta / nome
        caminho.write_text(conteudo, encoding='utf-8')
        return caminho

    def novo(self, arquivos):
        return cadastro.cadastrar(self.root, 'alpha', arquivos, novo=True, titulo='Caso sintético', natureza='sinteticos')

    def documentos(self):
        return ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']

    def test_a_copia_que_vem_primeiro_nao_da_o_nome_ao_documento(self):
        recibo = self.novo([self.arquivo('edital (copia).txt'), self.arquivo('edital.txt')])
        [doc] = self.documentos()
        self.assertEqual(doc['nome_recebido'], 'edital.txt')
        self.assertTrue(doc['arquivo'].endswith('/D001_edital.txt'), doc['arquivo'])
        self.assertEqual(sha256(self.root / doc['arquivo']), doc['sha256'])
        # Os dois nomes ficam no recibo, um por linha, com o mesmo documento; o "cadastrado" é o do nome escolhido.
        self.assertEqual([(a['nome_recebido'], a['documento_id'], a['estado']) for a in recibo['arquivos']],
                         [('edital (copia).txt', 'D001', 'duplicado'), ('edital.txt', 'D001', 'cadastrado')])
        self.assertEqual((recibo['recebidos'], recibo['novos'], recibo['duplicados']), (2, 1, 1))
        gravado = ler_json(self.root / recibo['arquivo_recibo'])
        self.assertEqual([a['nome_recebido'] for a in gravado['arquivos']], ['edital (copia).txt', 'edital.txt'])
        self.assertEqual(recibo['inventario']['documentos'][0]['nome_recebido'], 'edital.txt')

    def test_a_ordem_de_sempre_continua_igual(self):
        recibo = self.novo([self.arquivo('edital.txt'), self.arquivo('edital (1).txt')])
        self.assertEqual(self.documentos()[0]['nome_recebido'], 'edital.txt')
        self.assertEqual([a['estado'] for a in recibo['arquivos']], ['cadastrado', 'duplicado'])

    def test_so_copias_fica_a_primeira_e_conteudos_diferentes_nao_se_misturam(self):
        recibo = self.novo([self.arquivo('ata - Copy.txt'), self.arquivo('ata (2).txt'),
                            self.arquivo('anexo (copia).txt', 'Outro conteúdo sintético.')])
        self.assertEqual([d['nome_recebido'] for d in self.documentos()], ['ata - Copy.txt', 'anexo (copia).txt'])
        self.assertEqual([a['estado'] for a in recibo['arquivos']], ['cadastrado', 'duplicado', 'cadastrado'])

    def test_outra_extensao_nao_troca_o_nome(self):
        """O original guardado tem a extensão do primeiro; o nome escolhido é só entre os de mesma extensão."""
        self.novo([self.arquivo('edital (copia).txt'), self.arquivo('edital.md')])
        [doc] = self.documentos()
        self.assertEqual(doc['nome_recebido'], 'edital (copia).txt')
        self.assertTrue(doc['arquivo'].endswith('.txt'))

    def test_documento_de_lote_anterior_nao_e_renomeado(self):
        """O nome de um documento já cadastrado não muda num lote seguinte: o manifesto antigo e as rodadas ficam como estão."""
        self.novo([self.arquivo('edital (copia).txt')])
        recibo = cadastro.cadastrar(self.root, 'alpha', [self.arquivo('edital.txt')])
        self.assertEqual(self.documentos()[0]['nome_recebido'], 'edital (copia).txt')
        self.assertEqual([(a['nome_recebido'], a['estado']) for a in recibo['arquivos']], [('edital.txt', 'duplicado')])

    def test_nomes_que_parecem_copia(self):
        copias = ['edital (copia).docx', 'edital (cópia).docx', 'edital (Cópia 2).docx', 'edital (1).docx', 'edital(3).pdf',
                  'edital - Copy.docx', 'edital - Cópia.docx', 'edital - Cópia (2).docx', 'edital copy.docx', 'edital copy 2.docx',
                  'edital_copia.docx', 'Cópia de edital.docx', 'Copy of edital.docx', 'edital (copy).docx',
                  'edital (another copy).docx', 'edital (2nd copy).docx', 'anexo (copy) (1).pdf', 'EDITAL - CÓPIA.PDF']
        nomes = ['edital.docx', 'cópia do contrato.pdf', 'copia.txt', 'Relatório 2024.pdf', 'ata (versão final).pdf',
                 'foto 1.jpg', 'escopo.pdf', 'Copacabana.pdf', 'lei 8666 (texto compilado).pdf']
        for nome in copias:
            self.assertTrue(cadastro.parece_copia(nome), nome)
        for nome in nomes:
            self.assertFalse(cadastro.parece_copia(nome), nome)


class OcrDeImagemNaLinhaDeComandoTest(unittest.TestCase):
    def rodar(self, *opcoes, padrao=True):
        argv = ['cadastrar_documentos.py', '--caso', 'alpha', '--documentos', 'foto.png', *opcoes]
        with patch.object(sys, 'argv', argv), patch('cadastrar_documentos.cadastrar', return_value={}) as cadastrar, \
                patch('cadastrar_documentos.ocr_imagens_padrao', return_value=padrao), \
                patch('sys.stdout', io.TextIOWrapper(io.BytesIO())):  # main() reconfigures stdout
            cadastro.main()
        return cadastrar.call_args.kwargs['ocr_imagens']

    def test_sem_opcao_vale_o_ocr_deste_computador(self):
        self.assertIs(self.rodar(padrao=True), True)
        self.assertIs(self.rodar(padrao=False), False)

    def test_as_duas_chaves(self):
        self.assertIs(self.rodar('--ocr-imagens', padrao=False), True)
        self.assertIs(self.rodar('--sem-ocr-imagens', padrao=True), False)
        with patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            self.rodar('--ocr-imagens', '--sem-ocr-imagens')

    def test_o_padrao_olha_a_sonda_e_nunca_derruba_o_lote(self):
        with patch('ocr.diagnostico', return_value={'disponivel': True}):
            self.assertIs(cadastro.ocr_imagens_padrao(), True)
        with patch('ocr.diagnostico', return_value={'disponivel': False, 'motivo': 'Tesseract ou idiomas ausentes.'}):
            self.assertIs(cadastro.ocr_imagens_padrao(), False)
        with patch('ocr.diagnostico', side_effect=RuntimeError('sonda quebrada')):
            self.assertIs(cadastro.ocr_imagens_padrao(), False)

    def test_preparar_pdfs_recusa_as_duas_chaves(self):
        for chave in ('--ocr-imagens', '--sem-ocr-imagens'):
            argv = ['cadastrar_documentos.py', '--caso', 'alpha', '--preparar-pdfs', chave]
            with self.subTest(chave=chave), patch.object(sys, 'argv', argv), patch('sys.stderr', io.StringIO()), \
                    patch('cadastrar_documentos.preparar_pdfs') as preparar, self.assertRaises(SystemExit):
                cadastro.main()
            preparar.assert_not_called()


if __name__ == '__main__':
    unittest.main()
