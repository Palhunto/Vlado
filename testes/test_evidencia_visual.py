"""The region's description of an evidence read on an image (paid test of 18/12/2026, image f6ac3ec7). The review sent
its new evidence in the shape a saved one has in the DATA, with the description inside localizador, and was refused four
times by «Descrição da região visual: informe texto não vazio, até 200000 caracteres.», which did not name the field.
Synthetic data only."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from fluxo_codex import Fluxo  # noqa: E402

IMAGEM = 'a' * 64
RECUSA = ('Evidência visual exige descricao (texto não vazio, até 200000 caracteres): a descrição da região da imagem, '
          'no campo descricao da evidência ou em localizador.descricao.')


class EvidenciaVisualTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        run = Path(pasta.name) / 'R001'
        (run / 'saidas').mkdir(parents=True)
        # As codex_apuracao registers acao=imagem: a direct reading, page 3 of a synthetic document.
        referencias = {IMAGEM: {
            'referencia': IMAGEM, 'documento_id': 'D002', 'caso_id': 'caso_a', 'rodada': 'R001', 'geracao': 'v1',
            'original': 'entradas/documento_sintetico.pdf', 'original_sha256': 'c' * 64,
            'localizador': 'página PDF 3 renderizada; identificar a região na resposta', 'pagina_pdf': 3,
            'trecho': 'Leitura visual enviada ao modelo; sem transcrição automática validada.',
            'direta': True, 'modo_leitura': 'imagem'}}
        self.fluxo = Fluxo(Path(pasta.name), run, {'caso': 'caso_a', 'rodada': 'R001'}, referencias, instrucoes={})
        self.fluxo.stage = 'revisao'

    @staticmethod
    def evidencia(**campos):
        return {'referencia': IMAGEM, 'papel': 'suporte', 'justificativa': 'O quadro traz o total.',
                'atribuicao': 'Documento sintético', 'contexto': 'Quadro de totais', 'limitacoes': 'Leitura visual.', **campos}

    def test_descricao_dentro_do_localizador_como_nos_dados(self):
        # The shape of the paid test: modo, tipo and the description as the saved evidence shows them in the DATA.
        dada = self.evidencia(modo='imagem', trecho='Total: R$ 1.234,56', localizador={
            'tipo': 'imagem', 'pagina_pdf': 9, 'linha_inicio': None, 'linha_fim': None, 'descricao': 'totais'})
        data = {'evidencias': [], 'vinculos': []}
        [evidencia] = self.fluxo.attach(data, 'A001', 1, [dada], {})
        self.assertEqual(evidencia['modo'], 'visual')
        # Only the description is taken from the model's localizador; the page is the one read, the type the backend's.
        self.assertEqual(evidencia['localizador'], {'tipo': 'regiao', 'pagina_pdf': 3, 'linha_inicio': None,
                                                    'linha_fim': None, 'descricao': 'totais'})
        self.assertEqual(data['vinculos'], [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E001', 'papel': 'suporte',
                                             'justificativa': 'O quadro traz o total.'}])

    def test_descricao_da_evidencia_vale_antes_da_do_localizador(self):
        dada = self.evidencia(descricao='quadro de totais', localizador={'descricao': 'totais'})
        self.assertEqual(self.fluxo.evidence(dada, 'E001')['localizador']['descricao'], 'quadro de totais')
        self.assertEqual(self.fluxo.evidence(self.evidencia(descricao='quadro de totais'), 'E001')['localizador']['descricao'],
                         'quadro de totais')

    def test_descricao_que_falta_na_evidencia_vem_do_localizador(self):
        for faltando in ({}, {'descricao': None}, {'descricao': ''}, {'descricao': ' \n'}, {'descricao': 7}):
            with self.subTest(faltando=faltando):
                dada = self.evidencia(**faltando, localizador={'descricao': 'totais'})
                self.assertEqual(self.fluxo.evidence(dada, 'E001')['localizador']['descricao'], 'totais')

    def test_sem_descricao_a_recusa_diz_o_campo_e_os_dois_lugares(self):
        for campos in ({}, {'descricao': ' '}, {'localizador': {'tipo': 'imagem', 'pagina_pdf': 3}},
                       {'localizador': {'descricao': ''}}, {'localizador': {'descricao': ['totais']}},
                       {'localizador': 'totais'}, {'localizador': ['totais']}, {'descricao': None, 'localizador': None}):
            with self.subTest(campos=campos):
                with self.assertRaises(ValueError) as recusa:
                    self.fluxo.evidence(self.evidencia(**campos), 'E001')
                self.assertEqual(str(recusa.exception), RECUSA)

    def test_descricao_longa_demais_e_recusada_onde_estiver(self):
        limite = 'x' * 200000
        self.assertEqual(self.fluxo.evidence(self.evidencia(descricao=limite), 'E001')['localizador']['descricao'], limite)
        self.assertEqual(self.fluxo.evidence(self.evidencia(localizador={'descricao': limite}), 'E001')
                         ['localizador']['descricao'], limite)
        # A description over the limit is not missing: the localizador's is not taken in its place.
        for campos in ({'descricao': limite + 'x'}, {'localizador': {'descricao': limite + 'x'}},
                       {'descricao': limite + 'x', 'localizador': {'descricao': 'totais'}}):
            with self.subTest(campos=sorted(campos)):
                with self.assertRaises(ValueError) as recusa:
                    self.fluxo.evidence(self.evidencia(**campos), 'E001')
                self.assertEqual(str(recusa.exception), RECUSA)


if __name__ == '__main__':
    unittest.main()
