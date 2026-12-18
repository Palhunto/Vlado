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
import shutil
import sys
import unicodedata
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cadastrar_documentos as cadastro
import test_registros as fixtures
from comum import ler_json, sha256
from selecionar_caso import selecionar
import caderno
import fonte_protegida
import nova_rodada
import origens
import test_codex_integracao as integracao
import test_extrair_office as office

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
                  'edital (another copy).docx', 'edital (2nd copy).docx', 'anexo (copy) (1).pdf', 'EDITAL - CÓPIA.PDF',
                  # R3 da Coruja: o acento decomposto do macOS, o GNOME em português, hífen e número depois do sublinhado
                  unicodedata.normalize('NFD', 'edital cópia.docx'), 'edital (outra cópia).docx', 'edital (3ª cópia).docx',
                  'edital-copia.docx', 'edital_copia_2.docx', 'edital (12).pdf']
        nomes = ['edital.docx', 'cópia do contrato.pdf', 'copia.txt', 'Relatório 2024.pdf', 'ata (versão final).pdf',
                 'foto 1.jpg', 'escopo.pdf', 'Copacabana.pdf', 'lei 8666 (texto compilado).pdf',
                 # R2 da Coruja: número entre parênteses de três ou mais algarismos é ano ou número do documento
                 'Lei 8666 (1993).pdf', 'Relatório (2023).pdf', 'nota fiscal (001).pdf']
        for nome in copias:
            self.assertTrue(cadastro.parece_copia(nome), nome)
        for nome in nomes:
            self.assertFalse(cadastro.parece_copia(nome), nome)


PDF = Path(__file__).resolve().parents[1] / 'modelos/exemplo/campo_verde/documentos/aditivo_01_sintetico.pdf'
RADICAL = 'Relato_da_fonte_Zefa_Ficticia'  # nome sintético; "zefa" marca qualquer pedaço dele
OCR_SIMULADO = {'motor': 'tesseract', 'versoes': {'tesseract': '5.x (simulado)'}, 'idiomas': 'por+eng',
                'texto': 'Placa sintetica\nNumero 42', 'avisos': []}


class CopiaDeTrabalhoDoNomeEscolhidoTest(unittest.TestCase):
    """B1 da Coruja (b6008d42): o original guardado ganha o nome escolhido, e a cópia de trabalho foi extraída da cópia
    preparada com o nome do PRIMEIRO arquivo. A linha "Original:" tem de dizer o arquivo que existe, e a fonte protegida (P56,
    troca por par exato) tem de alcançá-lo. Os testes de nome usam .txt, que não tem cópia de trabalho, e não pegavam."""
    setUp = integracao.CodexIntegrationTest.setUp

    def lote(self, sufixo='.pdf', fazer=None, **opcoes):
        pasta = self.root / f'recebidos{sufixo.replace(".", "_")}'
        pasta.mkdir()
        fontes = [pasta / f'{RADICAL} (1){sufixo}', pasta / f'{RADICAL}{sufixo}']  # a cópia primeiro: a ordem alfabética
        (fazer or (lambda destino: shutil.copyfile(PDF, destino)))(fontes[0])
        shutil.copyfile(fontes[0], fontes[1])
        cadastro.cadastrar(self.root, 'alpha', fontes, natureza='sinteticos', **opcoes)
        doc = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                   if d.get('derivados') and d['arquivo'].endswith(sufixo))
        return doc, (self.root / doc['derivados'][0]['arquivo']).read_text(encoding='utf-8')

    def conferir(self, doc, texto):
        guardado = Path(doc['arquivo']).name
        self.assertEqual(doc['nome_recebido'], RADICAL + Path(guardado).suffix)
        self.assertTrue((self.root / doc['arquivo']).is_file())
        self.assertIn(f'Original: {guardado}\n', texto)
        self.assertNotIn('(1)', texto)
        self.assertNotIn('__1_', texto)

    def test_pdf(self):
        self.conferir(*self.lote())

    def test_docx(self):
        self.conferir(*self.lote('.docx', lambda destino: office.docx(destino, office._p('Texto sintético do relato.'))))

    def test_imagem_com_ocr(self):
        from PIL import Image
        with patch('ocr.reconhecer_imagem', return_value=OCR_SIMULADO):
            doc, texto = self.lote('.png', lambda destino: Image.new('RGB', (40, 20), (255, 255, 255)).save(destino, 'PNG'),
                                   ocr_imagens=True)
        self.conferir(doc, texto)

    def test_fonte_protegida_nenhum_arquivo_da_rodada_nova_tem_o_nome(self):
        doc, _ = self.lote()
        do_caderno = next(d for d in caderno.documentos(self.root, 'alpha')['documentos'] if d.get('documento_id', d.get('id')) == doc['id'])
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['id'],
                                      'documento_sha256': do_caderno['sha256'], 'tipo': 'fonte_protegida'},
                          {'id': 'conta-ana', 'nome': 'Conta Sintetica'})
        self.assertIn(doc['id'], fonte_protegida.protegidos(self.root, 'alpha'))
        run = nova_rodada.criar_rodada(self.root, 'R050', 'Pergunta?', caso='alpha', indice=True,
                                       mapear=lambda pdf: {'erro': 'sem medida'})
        com_o_nome = [p.relative_to(run).as_posix() for p in run.rglob('*') if p.is_file()
                      and (b'zefa' in p.read_bytes().lower() or 'zefa' in p.relative_to(run).as_posix().lower())]
        self.assertEqual(com_o_nome, [])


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
