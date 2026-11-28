"""Recorte do original para o dossiê (D4 do Prumo): a página do PDF recortada na área do trecho citado, em PNG.

- Corre só no processo isolado da extração (SEG-01), com o teto de CPU da leitura visual; onde o processo não sobe
  (a mesa congelada do Windows), não há recorte, e a função diz isso, em vez de abrir o PDF no processo da Mesa.
- O trecho é procurado com os espaços normalizados; sem ele inteiro, pelas primeiras palavras; sem nada, a página
  inteira (``achou`` falso). Margem limitada à página; o PNG nunca passa de LADO_VISUAL pixels no lado maior.
PDFs sintéticos; sem rede.
"""
import base64
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fila_extracao  # noqa: E402
import tetos_extracao as tetos  # noqa: E402

HAS_FITZ = importlib.util.find_spec('pymupdf') is not None and importlib.util.find_spec('pypdf') is not None
TRECHO = 'O valor global do contrato sintetico e de oito milhoes e setecentos e cinquenta mil reais.'


def pdf(caminho):
    import pymupdf
    documento = pymupdf.open()
    pagina = documento.new_page(width=480, height=640)
    pagina.insert_text((40, 80), 'Cabecalho sintetico da prefeitura de Vila Serena.', fontsize=10, fontname='helv')
    pagina.insert_textbox(pymupdf.Rect(40, 300, 440, 360), TRECHO, fontsize=11, fontname='helv')
    documento.save(str(caminho))
    documento.close()
    return caminho


def tamanho_png(png):
    return int.from_bytes(png[16:20], 'big'), int.from_bytes(png[20:24], 'big')


@unittest.skipUnless(HAS_FITZ, 'Requer PyMuPDF e pypdf')
class RecorteTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pdf = pdf(Path(pasta.name) / 'contrato.pdf')

    def test_acha_o_trecho_mesmo_quebrado_em_linhas(self):
        recorte = tetos.recortar_png(self.pdf, 1, '  O valor global do contrato\n sintetico  e de oito milhoes  ')
        self.assertTrue(recorte['achou'])
        x0, y0, x1, y1 = recorte['retangulo']
        self.assertTrue(28 <= x0 < 40 and 288 <= y0 < 300, recorte['retangulo'])  # the 12 pt margin
        self.assertLess(y1, 400)  # only the passage, not the header at the top
        self.assertEqual((recorte['pagina_largura'], recorte['pagina_altura']), (480, 640))
        self.assertTrue(recorte['png'].startswith(b'\x89PNG'))

    def test_trecho_inteiro_de_varias_linhas(self):
        recorte = tetos.recortar_png(self.pdf, 1, TRECHO)
        self.assertTrue(recorte['achou'])
        self.assertGreater(recorte['retangulo'][3] - recorte['retangulo'][1], 20)  # more than one line

    def test_sem_o_trecho_a_pagina_inteira(self):
        recorte = tetos.recortar_png(self.pdf, 1, 'Frase que nao esta na pagina.')
        self.assertEqual((recorte['achou'], recorte['achado']), (False, 'nenhum'))
        self.assertEqual(recorte['retangulo'], [0, 0, 480, 640])

    def test_so_o_inicio_nao_e_prova_do_trecho(self):
        """R1 of the Coruja on 9324c6f: a quote of R$ 5 million on a page with R$ 1 and 9 million that start alike."""
        import pymupdf
        caminho = self.pdf.with_name('valores.pdf')
        documento = pymupdf.open()
        pagina = documento.new_page(width=480, height=640)
        comeco = 'Conforme o termo aditivo numero sete assinado em marco do ano passado o valor passa a'
        pagina.insert_textbox(pymupdf.Rect(40, 100, 440, 160), comeco + ' R$ 1 milhao.', fontsize=10, fontname='helv')
        pagina.insert_textbox(pymupdf.Rect(40, 400, 440, 460), comeco + ' R$ 9 milhoes.', fontsize=10, fontname='helv')
        documento.save(str(caminho))
        documento.close()
        recorte = tetos.recortar_png(caminho, 1, comeco + ' R$ 5 milhoes.')
        self.assertEqual((recorte['achou'], recorte['achado'], recorte['retangulo']), (False, 'so_inicio', [0, 0, 480, 640]))
        inteiro = tetos.recortar_png(caminho, 1, comeco + ' R$ 9 milhoes.')
        self.assertEqual((inteiro['achou'], inteiro['achado']), (True, 'trecho'))
        self.assertGreater(inteiro['retangulo'][1], 380)  # the R$ 9 million paragraph, not the first one
        isolado = fila_extracao.recortar_pagina(caminho, 1, comeco + ' R$ 5 milhoes.', prazo=120)
        self.assertEqual((isolado['achou'], isolado['achado']), (False, 'so_inicio'))

    def test_margem_limitada_a_pagina_e_teto_de_pixels(self):
        recorte = tetos.recortar_png(self.pdf, 1, 'Cabecalho sintetico', margem_pt=144, escala=4.0)
        self.assertEqual(recorte['retangulo'][:2], [0, 0])
        self.assertLessEqual(max(tamanho_png(recorte['png'])), tetos.LADO_VISUAL)

    def test_pedidos_invalidos(self):
        for args, motivo in ((dict(numero=2, trecho='x'), 'fora do PDF'), (dict(numero=1, trecho=' '), 'vazio'),
                             (dict(numero=1, trecho='x', escala=9), 'Escala'),
                             (dict(numero=1, trecho='x', margem_pt=-1), 'Margem'), (dict(numero=0, trecho='x'), 'inválida')):
            with self.subTest(motivo=motivo), self.assertRaisesRegex(ValueError, motivo):
                tetos.recortar_png(self.pdf, **args)

    def test_no_processo_isolado(self):
        abertos = []
        abrir = fila_extracao._abrir_trabalhador

        def contar():
            abertos.append(1)
            return abrir()
        with patch.object(fila_extracao, '_abrir_trabalhador', contar):
            recorte = fila_extracao.recortar_pagina(self.pdf, 1, 'O valor global do contrato', prazo=120)
            with self.assertRaisesRegex(ValueError, 'fora do PDF'):
                fila_extracao.recortar_pagina(self.pdf, 5, 'O valor global', prazo=120)
        self.assertEqual(len(abertos), 2)
        self.assertTrue(recorte['achou'])
        self.assertTrue(recorte['png'].startswith(b'\x89PNG'))
        self.assertEqual(recorte['retangulo'], tetos.recortar_png(self.pdf, 1, 'O valor global do contrato')['retangulo'])

    def test_sem_processo_nao_ha_recorte(self):
        """The frozen Windows desk: no crop, and the PDF is never opened in the Mesa's process."""
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(tetos, 'recortar_png', side_effect=AssertionError('abriu o PDF na Mesa')):
            with self.assertRaisesRegex(ValueError, '^O recorte do original não está disponível neste ambiente.$'):
                fila_extracao.recortar_pagina(self.pdf, 1, 'O valor global')

    def test_resposta_malformada_do_processo(self):
        for resposta in ({'tipo': 'recorte', 'png': 'nao-e-base64!', 'achou': True, 'retangulo': [0, 0, 1, 1],
                          'pagina_largura': 1, 'pagina_altura': 1},
                         {'tipo': 'recorte', 'png': base64.b64encode(b'GIF89a').decode(), 'achou': True,
                          'retangulo': [0, 0, 1, 1], 'pagina_largura': 1, 'pagina_altura': 1},
                         {'tipo': 'recorte', 'png': base64.b64encode(b'\x89PNG').decode(), 'achou': True,
                          'retangulo': [0, 0], 'pagina_largura': 1, 'pagina_altura': 1},
                         {'tipo': 'recorte', 'png': base64.b64encode(b'\x89PNG').decode(), 'achou': True,
                          'achado': 'so_inicio', 'retangulo': [0, 0, 1, 1], 'pagina_largura': 1, 'pagina_altura': 1}):
            with self.subTest(resposta=str(resposta)[:50]), \
                    patch.object(fila_extracao, '_em_processo', return_value=resposta), \
                    self.assertRaisesRegex(ValueError, 'malformado'):
                fila_extracao.recortar_pagina(self.pdf, 1, 'x')


if __name__ == '__main__':
    unittest.main()
