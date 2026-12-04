"""O caminho do servidor não sai no resultado da extração (A1 da Coruja sobre a 7cc2bc68, decidido pelo Maestro em 04/12/2026).

O resultado de cada arquivo é guardado inteiro no bloco do documento e /api/inventario o devolve. Uma exceção ao abrir o
original (preso por outro programa, erro de disco) levava ali o texto do sistema, com o caminho absoluto. As três cenas da
sonda da Coruja (o Office preso na abertura, o índice do zip ilegível, o PDF preso) passam pelo passo único da extração,
cadastrar_documentos.extrair_item; a cena já corrigida pela 51164062 vai junto, como controle. Dados sintéticos, pasta
temporária própria, sem OCR, sem modelo e sem rede.
"""
import builtins
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cadastrar_documentos as cadastro  # noqa: E402
import comum  # noqa: E402
from test_extrair_office import _p, docx  # noqa: E402

NOME = 'sintetico_preso'


class SemCaminhoTest(unittest.TestCase):
    """comum.sem_caminho e comum.descrever_excecao: a regra num lugar só."""

    def test_caminhos_absolutos_viram_marcador_e_o_resto_fica(self):
        casos = {
            "[Errno 2] No such file or directory: '/app/casos/x/originais/rel.pdf'": '[Errno 2] No such file or directory: <caminho>',
            "[WinError 5] Acesso negado: 'C:\\\\Users\\\\x\\\\Temp\\\\a b\\\\rel.docx'": '[WinError 5] Acesso negado: <caminho>',
            'falhou em C:\\dados\\vlado\\x.pdf agora': 'falhou em <caminho> agora',
            'falhou em C:/dados/vlado/x.pdf': 'falhou em <caminho>',
            'erro em \\\\servidor\\pasta\\x.pdf': 'erro em <caminho>',
            'lendo /dados/vlado/execucoes/R001/saidas/inventario.json (req_1)': 'lendo <caminho> (req_1)',
            'em ~/vlado/x': 'em <caminho>',
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(comum.sem_caminho(texto), esperado)
        # R1 of the Coruja on 99ca6e9b: a part with a space when a separator comes after it, glued to a colon, file://, the
        # long-path prefix of Windows.
        mais = {
            'cannot read input file C:\\Users\\Pessoa Sintetica\\AppData\\Local\\Temp\\tmp1\\p_3.png: No such file':
                'cannot read input file <caminho>: No such file',  # a Windows name never holds ":"
            'nao encontrado em C:\\Program Files\\Vlado\\tesseract\\tesseract.exe': 'nao encontrado em <caminho>',
            'lendo /srv/dados da redacao/vlado/casos/x.json agora': 'lendo <caminho> agora',
            'OCRmyPDF falhou: InputFileError:/dados/vlado/casos/x.pdf': 'OCRmyPDF falhou: InputFileError:<caminho>',
            'unable to open file:///dados/vlado/acesso/contas.db': 'unable to open <caminho>',
            'falha em \\\\?\\C:\\dados\\vlado\\x.pdf': 'falha em <caminho>',
        }
        for texto, esperado in mais.items():
            with self.subTest(texto=texto):
                self.assertEqual(comum.sem_caminho(texto), esperado)
        # What is not an absolute path stays: relative paths of the project (decided by the Maestro), "e/ou", a URL, a
        # route of an API (N1), a date.
        for texto in ('ajustes/inferencia.json ilegível', 'e/ou', 'https://api.example.com/v1/messages', 'em /tmp',
                      'O provedor devolveu 529 em POST /v1/messages', 'Rota /api/inventario indisponível', '03/12/2026'):
            with self.subTest(texto=texto):
                self.assertEqual(comum.sem_caminho(texto), texto)

    def test_as_raizes_que_o_servidor_conhece_saem_por_igualdade_com_espaco_e_tudo(self):
        with tempfile.TemporaryDirectory(prefix='raiz com espaco ') as temp:
            dados = Path(temp).resolve() / 'dados da redacao'
            comum.conhecer_raiz(dados)
            self.addCleanup(comum._RAIZES_REGISTRADAS.discard, str(dados))
            for grafia in (str(dados / 'casos' / 'x.pdf'), (dados / 'casos' / 'x.pdf').as_posix()):
                with self.subTest(grafia=grafia):
                    limpo = comum.sem_caminho(f'Tesseract falhou lendo {grafia} agora')
                    self.assertNotIn('redacao', limpo)
                    self.assertNotIn('espaco', limpo)
                    self.assertTrue(limpo.startswith('Tesseract falhou lendo <caminho>'), limpo)
            # The temporary folder: by equality, keeping the relative rest, when it is longer than one short part; "/tmp"
            # (Linux, the CI) is left to the expression, which takes the whole path.
            temporaria = tempfile.gettempdir()
            esperado = f'em <caminho>{os.sep}tmpab12{os.sep}p.png' if len(temporaria.rstrip('/\\')) > 4 else 'em <caminho>'
            self.assertEqual(comum.sem_caminho(f'em {temporaria}{os.sep}tmpab12{os.sep}p.png'), esperado)

    def test_linux_raizes_curtas_ficam_para_as_expressoes(self):
        """R1 of the Coruja on 9fb8c6ca: the roots of a Linux, given by hand (the CI is Linux)."""
        formas = comum._formas_das_raizes(('/tmp', '/app', '/usr/local', '/root', '/srv/dados da redacao'))
        self.assertNotIn('/tmp', formas)
        self.assertIn('/usr/local', formas)
        with patch.object(comum, '_raizes_do_servidor', lambda: formas):
            self.assertEqual(comum.sem_caminho('em /tmp'), 'em /tmp')
            self.assertEqual(comum.sem_caminho('em /tmp/tmpab12/p.png'), 'em <caminho>')
            self.assertEqual(comum.sem_caminho('em /usr/local/bin/tesseract agora'), 'em <caminho>/bin/tesseract agora')
            self.assertEqual(comum.sem_caminho('lendo /srv/dados da redacao/casos/x.pdf'), 'lendo <caminho>/casos/x.pdf')

    def test_sem_temporaria_nem_home_nao_levanta(self):
        """R2 of the Coruja on 9fb8c6ca: sem_caminho runs inside the error handlers."""
        with patch.object(comum.tempfile, 'gettempdir', side_effect=FileNotFoundError(2, 'No usable temporary directory')), \
                patch.object(Path, 'home', side_effect=RuntimeError('Could not determine home directory.')):
            self.assertEqual(comum.sem_caminho('falhou em C:/dados/x.pdf'), 'falhou em <caminho>')
        with patch.object(comum, '_raizes_do_servidor', side_effect=RuntimeError('sintético')):
            self.assertEqual(comum.sem_caminho('falhou em C:/dados/x.pdf'), 'falhou em <caminho>')

    def test_a_frase_depois_do_caminho_fica(self):
        """N1 of the Coruja on 9fb8c6ca: the path ends at the part that looks like a file."""
        casos = {
            'falha em C:\\dados\\x.pdf ao ler a página 3 de 10 e/ou a seguinte':
                'falha em <caminho> ao ler a página 3 de 10 e/ou a seguinte',
            'Tesseract falhou em C:\\arquivos\\p.png: erro na página 3/10, tente de novo':
                'Tesseract falhou em <caminho>: erro na página 3/10, tente de novo',
            'cópia de C:\\dados\\a.pdf para o lote falhou em 03/12/2026 às 10h':
                'cópia de <caminho> para o lote falhou em 03/12/2026 às 10h',
            'arquivo /dados/vlado/x.pdf nao existe desde 03/12/2026': 'arquivo <caminho> nao existe desde 03/12/2026',
            'arquivo /dados/vlado/x.pdf: nao existe desde 03/12/2026': 'arquivo <caminho>: nao existe desde 03/12/2026',
            # R2 of the Coruja on 1c662ddd: up to eight words a part, and a number with dots is not an extension.
            'falha em D:\\Fontes\\pasta com mais de quatro palavras\\x.pdf agora': 'falha em <caminho> agora',
            'falha em D:\\Fontes\\relatorios v1.2 finais\\x.pdf agora': 'falha em <caminho> agora',
            'falha em /srv/2026.12.03 reuniao/x.pdf agora': 'falha em <caminho> agora',
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(comum.sem_caminho(texto), esperado)

    def test_o_caminho_entre_aspas_sai_inteiro_mesmo_numa_raiz_conhecida(self):
        """N2 of the Coruja on 9fb8c6ca: the quotes go first."""
        usuario = 'C:\\Users\\Pessoa Sintetica'
        texto = f"[WinError 5] Acesso negado: '{usuario}\\AppData\\Local\\Vlado\\casos\\alpha\\originais\\x.pdf'"
        with patch.object(comum, '_raizes_do_servidor', lambda: comum._formas_das_raizes((usuario,))):
            self.assertEqual(comum.sem_caminho(texto), '[WinError 5] Acesso negado: <caminho>')

    def test_texto_da_excecao(self):
        self.assertEqual(comum.texto_da_excecao(ValueError('tabela ilegível em /a/b/c.json')), 'tabela ilegível em <caminho>')
        self.assertEqual(comum.texto_da_excecao(PermissionError(13, 'Permission denied', '/a/b')), 'PermissionError (EACCES)')
        self.assertEqual(comum.texto_da_excecao(KeyError('x')), "KeyError: 'x'")

    def test_descrever_excecao(self):
        self.assertEqual(comum.descrever_excecao(PermissionError(errno.EACCES, 'Permission denied', '/a/b/c.pdf')),
                         'PermissionError (EACCES)')
        self.assertEqual(comum.descrever_excecao(OSError('Disco cheio em /a/b/c')), 'OSError')  # no errno: the type
        self.assertEqual(comum.descrever_excecao(zipfile.BadZipFile('File is not a zip file')), 'BadZipFile: File is not a zip file')
        self.assertEqual(comum.descrever_excecao(ValueError('ilegível em /a/b/c.json')), 'ValueError: ilegível em <caminho>')
        self.assertEqual(comum.descrever_excecao(ValueError('x' * 50), 10), 'ValueError: ' + 'x' * 10)


class ExtracaoSemCaminhoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        (self.base / 'originais').mkdir()

    def extrair(self, tipo, origem, numero):
        tarefa = {'lote': '0' * 32, 'indice': numero, 'tipo': tipo, 'origem': str(origem),
                  'destino': str(self.base / f'derivados/{numero}/D00{numero}_texto.md'), 'identificador': f'D00{numero}'}
        return cadastro.extrair_item(tarefa, base=self.base)['resultado']

    def assertSemCaminho(self, resultado, esperado):
        texto = json.dumps(resultado, ensure_ascii=False)
        for forma in (str(self.base), self.base.as_posix(), json.dumps(str(self.base))[1:-1], NOME, 'Errno', 'Permission denied',
                      'Input/output'):
            self.assertNotIn(forma, texto)
        self.assertIn(esperado, resultado['mensagem'])

    def test_as_tres_cenas_da_sonda_e_o_controle(self):
        origem = Path(docx(self.base / 'originais' / f'{NOME}.docx', _p('Corpo sintético.')) or self.base / 'originais' / f'{NOME}.docx')
        abrir_parte = zipfile.ZipFile.open

        def parte_presa(pacote, nome, *args, **kwargs):
            if getattr(nome, 'filename', nome) == 'word/document.xml':
                raise OSError(errno.EIO, 'Input/output error', str(origem))
            return abrir_parte(pacote, nome, *args, **kwargs)

        abrir = Path.open

        def preso(caminho, *args, **kwargs):
            if Path(caminho) == origem:
                raise PermissionError(errno.EACCES, 'Permission denied', str(origem))
            return abrir(caminho, *args, **kwargs)

        iniciar = zipfile.ZipFile.__init__

        def indice_ilegivel(pacote, arquivo, *args, **kwargs):
            if isinstance(arquivo, (str, Path)) and Path(arquivo) == origem:
                raise OSError(errno.EIO, 'Input/output error', str(origem))
            return iniciar(pacote, arquivo, *args, **kwargs)

        cenas = (('1. controle: erro de disco numa parte', patch.object(zipfile.ZipFile, 'open', parte_presa), 'OSError (EIO)'),
                 ('2. Office preso na abertura', patch.object(Path, 'open', preso), 'PermissionError (EACCES)'),
                 ('3. índice do zip ilegível', patch.object(zipfile.ZipFile, '__init__', indice_ilegivel), 'OSError (EIO)'))
        for numero, (cena, falha, esperado) in enumerate(cenas, 1):
            with self.subTest(cena), falha:
                resultado = self.extrair('office', origem, numero)
            self.assertSemCaminho(resultado, esperado)

    def test_quarta_cena_o_pdf_preso_na_abertura(self):
        pdf = self.base / 'originais' / f'{NOME}.pdf'
        pdf.write_bytes(b'%PDF-1.4\n% sintetico\n')
        abrir_embutido = builtins.open

        def pdf_preso(arquivo, *args, **kwargs):
            if isinstance(arquivo, (str, Path)) and Path(arquivo) == pdf:
                raise PermissionError(errno.EACCES, 'Permission denied', str(pdf))
            return abrir_embutido(arquivo, *args, **kwargs)

        with patch('builtins.open', pdf_preso):
            resultado = self.extrair('pdf', pdf, 4)
        self.assertEqual(resultado['estado'], 'erro')
        self.assertSemCaminho(resultado, 'PermissionError (EACCES)')

    def test_a_rede_do_passo_unico_cobre_qualquer_texto_do_resultado(self):
        """Whatever an extractor writes (a catch-all not written yet, the OCR engine's path, a warning), extrair_item
        takes the server's paths out: the original and the copy become their path relative to the batch, any other
        absolute path becomes <caminho>."""
        origem = self.base / 'originais' / f'{NOME}.docx'
        origem.write_bytes(b'x')
        destino = self.base / 'derivados/5/D005_texto.md'
        devolvido = {'estado': 'erro', 'mensagem': f'Falhou em {origem} e em {str(origem)!r}; cópia {destino.as_posix()}.',
                     'avisos': ['motor /opt/motores/bin/tesseract não executou',  # a root no machine knows (in the CI's
                                # container /usr/local is Python's, a known root)
                                {'parte': f'em {self.base}{os.sep}tmp{os.sep}x{os.sep}y'}], 'linhas': 3}
        with patch.object(cadastro, 'extrair_office', return_value=devolvido):
            resultado = self.extrair('office', origem, 5)
        texto = json.dumps(resultado, ensure_ascii=False)
        for forma in (str(self.base), self.base.as_posix(), json.dumps(str(self.base))[1:-1], '/opt/motores'):
            self.assertNotIn(forma, texto)
        relativo = f'originais/{NOME}.docx'
        self.assertEqual(resultado['mensagem'], f"Falhou em {relativo} e em '{relativo}'; cópia derivados/5/D005_texto.md.")
        self.assertEqual(resultado['avisos'][0], 'motor <caminho> não executou')
        # Another file of the batch: its path relative to the batch, on any system (R1 of the Coruja on 1c662ddd).
        self.assertEqual(resultado['avisos'][1]['parte'], f'em tmp{os.sep}x{os.sep}y')
        self.assertEqual(resultado['linhas'], 3)


class FalhaAoModeloTest(unittest.TestCase):
    def test_a_falha_da_ferramenta_cabe_a_recusa_inteira_e_segue_sem_caminho(self):
        """Regression of 9fb8c6ca found by the Tranca (04/12/2026): the tool's failure was cut at 2000 characters, below
        the refusal of the synthesis (LIMITE_DA_RECUSA). The cut is seguro's; the path still leaves."""
        import codex_apuracao
        import registros_achados
        self.assertGreater(codex_apuracao.LIMITE_FALHA_AO_MODELO, registros_achados.LIMITE_DA_RECUSA)
        recusa = 'Frase sintética da recusa. ' * (registros_achados.LIMITE_DA_RECUSA // 27) + 'Fim da conferência.'
        texto = comum.texto_da_excecao(ValueError(recusa), codex_apuracao.LIMITE_FALHA_AO_MODELO)
        self.assertEqual(texto, recusa)
        caminho = comum.texto_da_excecao(ValueError(recusa + r' em D:\Fontes\x.pdf'), codex_apuracao.LIMITE_FALHA_AO_MODELO)
        self.assertTrue(caminho.endswith('Fim da conferência. em <caminho>'), caminho[-60:])


if __name__ == '__main__':
    unittest.main()
