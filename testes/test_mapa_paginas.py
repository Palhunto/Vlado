"""R14 e R7 da Lupa (R002 do caso Alfa e do caso Beta): o mapa de páginas congelado na rodada e devolvido pela cobertura.

- R14: as páginas sem palavra no corpo (só cabeçalho e rodapé) e sem OCR sumiam do registro: a cobertura passa a
  listá-las, em todo corpus, novo ou antigo, e avisa quando um PDF foi extraído por uma versão anterior do extrator.
- R7: a imagem dentro de página de texto (um quadro colado no corpo) e a figura anunciada no texto (linha com ":"
  seguida de "Fonte:") viram "imagem a conferir".
- As medidas do PDF correm só no processo isolado da extração (SEG-01), também no modo local; valem pelo SHA-256 do
  original, refeito no pedido (P52), e a Mesa mede antes da trava de cadastro.
- O --preparar-pdfs refaz o PDF extraído por versão anterior do extrator numa versão nova do corpus, diz quantos
  refez no recibo, e as rodadas antigas seguem lendo os derivados que congelaram.
Só PDFs sintéticos; sem rede e sem modelo.
"""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cadastrar_documentos as cadastro  # noqa: E402
import codex_apuracao
import extrair_pdf
import fila_extracao
import mapa_paginas
import nova_rodada
import trava_cadastro
from agente_fluxo_fixture import completar, esperar, PRAZO_DA_PREPARACAO_S
from comum import escrever_json, ler_json, sha256
from indice_sqlite import cobertura, ler_passagem, pesquisar
from nova_rodada import criar_rodada
from selecionar_caso import selecionar
from test_codex_integracao import FakeServer
import test_registros as fixtures

HAS_FITZ = importlib.util.find_spec('pymupdf') is not None
HAS_PYPDF = importlib.util.find_spec('pypdf') is not None
TEXTO = 'Alfabeto sintetico. Relatorio sintetico do contrato numero 7, com a prorrogacao da vigencia por doze meses. '
RODAPE = 'Documento assinado digitalmente. Codigo sintetico 0000000.'


def _png(largura, altura):
    import pymupdf
    origem = pymupdf.open()
    pagina = origem.new_page(width=largura, height=altura)
    pagina.draw_rect(pagina.rect, color=(0, 0, 0), fill=(0.8, 0.8, 0.8))
    return pagina.get_pixmap(dpi=40).tobytes('png')


def pdf(caminho, paginas):
    """paginas: 'texto' (texto no corpo); 'so_rodape' (imagem entre margens e só o rodapé nativo, como no tribunal sintético);
    'texto_com_quadro' (texto no corpo e um quadro colado como imagem: 300 x 200 numa página de 480 x 640);
    'digitalizada' (imagem de página inteira sob uma camada de texto no corpo); 'texto_com_logo' (logotipo no
    cabeçalho e texto no corpo)."""
    import pymupdf
    documento = pymupdf.open()
    for tipo in paginas:
        pagina = documento.new_page(width=480, height=640)
        if tipo in ('texto', 'texto_com_quadro', 'texto_com_logo'):
            pagina.insert_textbox(pymupdf.Rect(40, 110, 440, 300), TEXTO * 3, fontsize=10, fontname='helv')
        if tipo == 'texto_com_quadro':
            pagina.insert_image(pymupdf.Rect(90, 320, 390, 520), stream=_png(300, 200), keep_proportion=False)
        elif tipo == 'texto_com_logo':
            pagina.insert_image(pymupdf.Rect(20, 10, 120, 80), stream=_png(100, 70), keep_proportion=False)
        elif tipo == 'so_rodape':
            pagina.insert_image(pymupdf.Rect(40, 150, 440, 450), stream=_png(400, 300), keep_proportion=False)
            pagina.insert_text((20, 625), RODAPE, fontsize=7, fontname='helv')
        elif tipo == 'digitalizada':
            pagina.insert_image(pagina.rect, stream=_png(480, 640), keep_proportion=False)
            pagina.insert_textbox(pymupdf.Rect(40, 200, 440, 400), TEXTO, fontsize=10, fontname='helv',
                                  render_mode=3)
    documento.save(str(caminho))
    documento.close()
    return caminho


PAGINAS = ('texto', 'so_rodape', 'texto_com_quadro', 'digitalizada', 'texto_com_logo')


def pdf_com_timbre(caminho):
    """R1 of the Coruja on 6ce883a: pages 1 to 3 carry the same picture in the body (a letterhead banner drawn below
    the header band, embedded again on each page, as the tribunal sintético pieces do); page 2 also has a small table of its own
    (6% of the page, like Beta D002 p. 3)."""
    import pymupdf
    documento = pymupdf.open()
    banner = _png(400, 60)
    for numero in (1, 2, 3):
        pagina = documento.new_page(width=480, height=640)
        pagina.insert_textbox(pymupdf.Rect(40, 200, 440, 400), TEXTO * 2, fontsize=10, fontname='helv')
        pagina.insert_image(pymupdf.Rect(40, 100, 440, 160), stream=banner, keep_proportion=False)
        if numero == 2:
            pagina.insert_image(pymupdf.Rect(140, 420, 340, 512), stream=_png(200, 92), keep_proportion=False)
    documento.save(str(caminho))
    documento.close()
    return caminho


@unittest.skipUnless(HAS_FITZ, 'Requer PyMuPDF')
class MedidasDoPdfTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pdf = pdf(Path(pasta.name) / 'mapa.pdf', PAGINAS)

    def test_corpo_e_imagem_no_corpo_de_cada_pagina(self):
        paginas = extrair_pdf.mapa_pdf(self.pdf)['paginas']
        self.assertEqual(list(paginas), ['1', '2', '3', '4', '5'])
        self.assertEqual([paginas[n]['corpo'] for n in paginas], [True, False, True, True, True])
        self.assertEqual(paginas['1']['imagem_no_corpo'], 0.0)
        self.assertAlmostEqual(paginas['3']['imagem_no_corpo'], 300 * 200 / (480 * 640), places=3)
        self.assertEqual(paginas['4']['imagem_no_corpo'], 0.0)  # the page's own scan does not count
        self.assertLess(paginas['5']['imagem_no_corpo'], extrair_pdf.IMAGEM_NO_CORPO_MINIMA)  # a header logo

    def test_imagem_repetida_no_documento_nao_conta(self):
        """R1 of the Coruja: the repeated banner does not count; the table of its own does, at 6% of the page."""
        paginas = extrair_pdf.mapa_pdf(pdf_com_timbre(self.pdf.with_name('timbre.pdf')))['paginas']
        self.assertEqual([paginas[n]['imagem_no_corpo'] for n in ('1', '3')], [0.0, 0.0])
        self.assertAlmostEqual(paginas['2']['imagem_no_corpo'], 200 * 92 / (480 * 640), places=3)
        self.assertGreaterEqual(paginas['2']['imagem_no_corpo'], extrair_pdf.IMAGEM_NO_CORPO_MINIMA)
        # The L7 (OCR of footer-only pages) still sees every image, repeated or not.
        self.assertGreater(extrair_pdf.imagem_e_corpo(self.pdf.with_name('timbre.pdf'), [1])[1][0], 0)

    def test_no_processo_isolado_da_extracao(self):
        """SEG-01: the map comes from a new trabalhador_extracao, with the same answer as in this process."""
        abertos = []
        abrir = fila_extracao._abrir_trabalhador

        def contar():
            abertos.append(1)
            return abrir()
        with patch.object(fila_extracao, '_abrir_trabalhador', contar):
            isolado = fila_extracao.mapear_paginas(self.pdf, prazo=120)
            with self.assertRaisesRegex(ValueError, 'mapa de páginas|ilegível'):
                fila_extracao.mapear_paginas(self.pdf.with_suffix('.txt'), prazo=120)
        self.assertEqual(len(abertos), 2)
        self.assertEqual(mapa_paginas._medidas(isolado), mapa_paginas._medidas(extrair_pdf.mapa_pdf(self.pdf)))

    def test_sem_processo_possivel_mede_aqui(self):
        """The frozen Windows desk cannot start the Python worker: only there the map is measured in-process."""
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(fila_extracao, '_abrir_trabalhador', side_effect=AssertionError('sem processo')):
            self.assertEqual(fila_extracao.mapear_paginas(self.pdf), extrair_pdf.mapa_pdf(self.pdf))


class ConferenciaDoQueVemDoProcessoTest(unittest.TestCase):
    def test_medidas_malformadas_sao_recusadas(self):
        bom = {'paginas': {'1': {'corpo': True, 'imagem_no_corpo': 0.2}}}
        self.assertEqual(mapa_paginas._medidas(bom), bom['paginas'])
        for ruim in ({}, {'paginas': []}, {'paginas': {'2': {'corpo': True, 'imagem_no_corpo': 0}}},
                     {'paginas': {'1': {'corpo': 1, 'imagem_no_corpo': 0}}},
                     {'paginas': {'1': {'corpo': True, 'imagem_no_corpo': 1.5}}},
                     {'paginas': {'1': {'corpo': True, 'imagem_no_corpo': 0, 'extra': 1}}}):
            with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                mapa_paginas._medidas(ruim)

    def test_figura_anunciada_so_com_fonte_depois(self):
        import tempfile
        with tempfile.TemporaryDirectory() as pasta:
            derivado = Path(pasta) / 'D001_texto_pdf.md'
            derivado.write_text('\n'.join([
                '# D001 - copia textual de trabalho', '',
                '## D001 - pagina PDF 1', '',
                '[L0001] O extrato do contrato foi publicado:', '[L0002]  ', '[L0003]   Fonte: D.O.E., pag. 12', '',
                '## D001 - pagina PDF 2', '',
                '[L0001] Considerando:', '[L0002]  ', '[L0003] que o prazo terminou.', '',
                '## D001 - pagina PDF 3', '',
                '[L0001] Posteriormente, conforme exposto abaixo:', '[L0002] Fonte: Sistema sintetico', '']),
                encoding='utf-8')
            self.assertEqual(mapa_paginas.figuras_anunciadas(derivado, 'D001'), [1, 3])


@unittest.skipUnless(HAS_FITZ and HAS_PYPDF, 'Requer PyMuPDF e pypdf')
class MapaNaRodadaTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RegistrosTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        selecionar(self.root, None)
        # OCR off: the footer-only page keeps no body text, which is the case R14 is about.
        sem_ocr = patch.object(extrair_pdf, '_tentar_ocr', return_value={})
        sem_ocr.start()
        self.addCleanup(sem_ocr.stop)
        self.medidas = []
        real = nova_rodada.mapear_paginas

        def medir(caminho):
            self.medidas.append(Path(caminho).name)
            return real(caminho)
        self.medir = medir
        espiao = patch.object(nova_rodada, 'mapear_paginas', medir)
        espiao.start()
        self.addCleanup(espiao.stop)
        fonte = pdf(self.root / 'quadro.pdf', PAGINAS)
        cadastro.cadastrar(self.root, 'alpha', [fonte], novo=True, titulo='PDF sintetico', natureza='sinteticos')
        selecionar(self.root, 'alpha')

    def documento(self, rodada):
        return cobertura(self.root, 'alpha', rodada)['cobertura']

    def test_a_cobertura_traz_o_mapa_congelado(self):
        run = criar_rodada(self.root, 'R001', 'Pergunta sintetica.', indice=True)
        congelado = {x['arquivo']: x['sha256'] for x in ler_json(run / 'snapshot.json')}
        self.assertEqual(congelado[mapa_paginas.ARQUIVO], sha256(run / mapa_paginas.ARQUIVO))
        resultado = self.documento('R001')
        documento, = resultado['documentos']
        self.assertEqual(documento['mapa_paginas'], 'mapeado')
        self.assertEqual(documento['paginas_sem_corpo'], [2])
        self.assertEqual(documento['paginas_imagem_a_conferir'], [{'pagina': 3, 'motivos': ['imagem_no_texto']}])
        self.assertEqual(documento['versao_extrator'], extrair_pdf.VERSAO_EXTRATOR)
        self.assertIsNone(resultado['mapa_paginas']['aviso_extrator'])
        self.assertNotIn('medidas', documento)
        self.assertEqual(self.medidas, ['D001_quadro.pdf'])

    def test_a_rodada_seguinte_reaproveita_pelo_hash(self):
        criar_rodada(self.root, 'R001', 'Pergunta sintetica.', indice=True)
        criar_rodada(self.root, 'R002', 'Outra pergunta sintetica.', indice=True)
        self.assertEqual(self.medidas, ['D001_quadro.pdf'])
        self.assertEqual(self.documento('R002')['documentos'][0]['paginas_sem_corpo'], [2])

    def test_reaproveita_so_se_o_mapa_anterior_confere(self):
        run = criar_rodada(self.root, 'R001', 'Pergunta sintetica.', indice=True)
        mapa = ler_json(run / mapa_paginas.ARQUIVO)
        mapa['documentos'][0]['medidas']['2']['corpo'] = True
        escrever_json(run / mapa_paginas.ARQUIVO, mapa)
        with self.assertRaisesRegex(ValueError, 'hash divergente'):
            cobertura(self.root, 'alpha', 'R001')
        criar_rodada(self.root, 'R002', 'Outra pergunta sintetica.', indice=True)
        self.assertEqual(self.medidas, ['D001_quadro.pdf', 'D001_quadro.pdf'])
        self.assertEqual(self.documento('R002')['documentos'][0]['paginas_sem_corpo'], [2])

    def test_falha_do_mapa_nao_impede_a_rodada(self):
        with patch.object(nova_rodada, 'mapear_paginas', side_effect=ValueError('PDF ilegível sintético.')):
            criar_rodada(self.root, 'R001', 'Pergunta sintetica.', indice=True)
        documento, = self.documento('R001')['documentos']
        self.assertEqual((documento['mapa_paginas'], documento['motivo_mapa']), ('nao_mapeado', 'PDF ilegível sintético.'))
        self.assertNotIn('paginas_sem_corpo', documento)

    def test_rodada_sem_mapa_segue_com_a_cobertura_de_antes(self):
        with patch.object(mapa_paginas, '_pdfs', return_value=[]):
            run = criar_rodada(self.root, 'R001', 'Pergunta sintetica.', indice=True)
        self.assertFalse((run / mapa_paginas.ARQUIVO).exists())
        resultado = self.documento('R001')
        self.assertNotIn('mapa_paginas', resultado)
        self.assertNotIn('paginas_sem_corpo', resultado['documentos'][0])

    def test_extrator_antigo_avisa_e_o_preparar_refaz_em_corpus_novo(self):
        """R14 and the owner's condition (AGENTS.md): redoing by the extractor version makes a new corpus version,
        and R001 and R002 keep reading the working copies they froze."""
        caminho = self.root / 'casos/alpha/manifesto.json'
        manifest = ler_json(caminho)
        documento = manifest['documentos'][0]
        documento['extracao_pdf'].pop('versao_extrator')  # extracted before the version mark
        documento['derivados'][0].pop('versao_extrator')
        escrever_json(caminho, manifest)
        antigas = [criar_rodada(self.root, r, 'Pergunta sintetica.', indice=True) for r in ('R001', 'R002')]
        aviso = self.documento('R001')['mapa_paginas']['aviso_extrator']
        self.assertIn(documento['id'], aviso)
        self.assertIn('versão anterior do extrator', aviso)
        antes = {run.name: {p.relative_to(run): sha256(p) for p in run.rglob('*') if p.is_file()} for run in antigas}
        passagens = {run.name: pesquisar(self.root, 'alpha', run.name, 'prorrogacao')['resultados'][0]
                     for run in antigas}
        recibo = cadastro.preparar_pdfs(self.root, 'alpha')
        self.assertEqual(recibo['corpus_id'], 'alpha_v2')
        self.assertEqual(recibo['extracao_pdf_resumo']['refeitos_por_versao_extrator'], 1)
        novo = ler_json(caminho)['documentos'][0]
        self.assertEqual(novo['extracao_pdf']['versao_extrator'], extrair_pdf.VERSAO_EXTRATOR)
        self.assertNotEqual(novo['derivados'][0]['arquivo'], documento['derivados'][0]['arquivo'])
        for run in antigas:
            self.assertEqual({p.relative_to(run): sha256(p) for p in run.rglob('*') if p.is_file()
                              and not p.is_relative_to(run / 'saidas')},
                             {k: v for k, v in antes[run.name].items() if k.parts[0] != 'saidas'})
            lida = ler_passagem(self.root, 'alpha', run.name, passagens[run.name]['referencia'])
            self.assertIn('prorrogacao', json.dumps(lida, ensure_ascii=False))
            self.assertIn(documento['derivados'][0]['arquivo'], json.dumps(lida, ensure_ascii=False))
        # A round frozen after the preparation reads the PDF at the current version: no warning.
        criar_rodada(self.root, 'R003', 'Pergunta sintetica.', indice=True)
        self.assertIsNone(self.documento('R003')['mapa_paginas']['aviso_extrator'])
        self.assertEqual(cadastro._extrator_antigo(novo['extracao_pdf']), False)


@unittest.skipUnless(HAS_FITZ and HAS_PYPDF, 'Requer PyMuPDF e pypdf')
class MapaNaMesaTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RegistrosTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        selecionar(self.root, None)

    def test_a_mesa_mede_no_processo_isolado_antes_da_trava(self):
        manager = codex_apuracao.Conversas(self.root, FakeServer)
        self.addCleanup(manager.close)
        vistos = []

        def medir(caminho):
            vistos.append((Path(caminho).name, (trava_cadastro.ler_dono(self.root) or {}).get('estado')))
            return fila_extracao.mapear_paginas(caminho, prazo=120)
        manager.mapear_paginas = medir
        self.assertIs(codex_apuracao.Conversas(self.root, FakeServer).mapear_paginas, nova_rodada.mapear_paginas)
        fonte = pdf(self.root / 'quadro.pdf', PAGINAS)
        with patch.object(extrair_pdf, '_tentar_ocr', return_value={}):
            cadastro.cadastrar(self.root, 'beta', [fonte], novo=True, titulo='PDF sintetico', natureza='sinteticos')
        conversa = manager.perguntar({'caso': 'beta', 'pergunta': 'Pergunta sintetica.'})['conversa']
        ctx = manager.contexts[conversa]
        esperar(lambda: not ctx['busy'] or (ctx['meta']['rodada_pergunta'] == 'R001' and ctx['meta'].get('turn_id')), PRAZO_DA_PREPARACAO_S)
        completar(manager, conversa)
        self.assertEqual(ctx['meta']['estado'], 'concluido', ctx['meta']['situacao'])
        self.assertEqual(len(vistos), 1)
        self.assertNotEqual(vistos[0][1], 'ocupada')  # measured outside the cadastro lock
        documento, = cobertura(self.root, 'beta', 'R001')['cobertura']['documentos']
        self.assertEqual(documento['paginas_sem_corpo'], [2])


if __name__ == '__main__':
    unittest.main()
