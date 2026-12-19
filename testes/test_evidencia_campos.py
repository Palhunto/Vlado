"""An evidence that does not bring a field of its format (paid test of 18/12/2026, image f6ac3ec7). The model sent
{"documento_id","referencia","localizador","trecho","papel"}, was refused with «atribuicao: informe texto não vazio...» and
took it for filled. Synthetic data only."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from fluxo_codex import Fluxo  # noqa: E402

IMAGEM, PASSAGEM = 'a' * 64, 'b' * 64


class CamposDaEvidenciaTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        run = Path(pasta.name) / 'R001'
        (run / 'saidas').mkdir(parents=True)
        comum = {'documento_id': 'D002', 'caso_id': 'caso_a', 'rodada': 'R001', 'geracao': 'v1',
                 'original': 'entradas/documento_sintetico.pdf', 'original_sha256': 'c' * 64, 'pagina_pdf': 3}
        referencias = {
            IMAGEM: {**comum, 'referencia': IMAGEM, 'localizador': 'página física PDF 3',
                     'trecho': 'Leitura visual enviada ao modelo; sem transcrição automática validada.',
                     'direta': True, 'modo_leitura': 'imagem'},
            PASSAGEM: {**comum, 'referencia': PASSAGEM, 'trecho': 'Total sintético 200.', 'fonte_textual': 'derivados/d.txt',
                       'fonte_sha256': 'd' * 64, 'referencia_sqlite': 'e' * 64, 'indice_id': 'v1', 'banco_sha256': 'f' * 64,
                       'linha_inicio': 4, 'linha_fim': 4}}
        self.fluxo = Fluxo(Path(pasta.name), run, {'caso': 'caso_a', 'rodada': 'R001'}, referencias, instrucoes={})
        self.fluxo.stage = 'geracao_inicial'

    @staticmethod
    def completa(**campos):
        return {'referencia': PASSAGEM, 'trecho': 'Total sintético 200.', 'papel': 'suporte',
                'justificativa': 'O total está no quadro.', 'atribuicao': 'Quadro sintético', 'contexto': 'Página três.',
                'limitacoes': 'Documento sintético.', **campos}

    def recusa(self, *evidencias, achado='A001'):
        with self.assertRaises(ValueError) as recusa:
            self.fluxo.attach({'evidencias': [], 'vinculos': []}, achado, 1, list(evidencias), {})
        return str(recusa.exception)

    def test_a_evidencia_do_teste_pago_recebe_os_campos_que_nao_vieram(self):
        do_teste_pago = {'documento_id': 'D002', 'referencia': IMAGEM, 'trecho': 'Total: R$ 1.234,56', 'papel': 'suporte',
                         'localizador': {'tipo': 'imagem', 'pagina_pdf': 3, 'descricao': 'totais'}}
        self.assertEqual(self.recusa(self.completa(), do_teste_pago),
                         'A evidência 2 do achado A001 (item 1 de achados) não traz os campos obrigatórios justificativa, '
                         'atribuicao, contexto e limitacoes.')
        self.fluxo.stage = 'revisao'
        self.assertEqual(self.recusa(do_teste_pago, achado='A003'),
                         'A evidência adicional 1 da revisão de A003 não traz os campos obrigatórios justificativa, '
                         'atribuicao, contexto e limitacoes.')

    def test_campo_nulo_falta_e_um_so_campo_e_dito_no_singular(self):
        sem = self.completa()
        del sem['papel']
        self.assertEqual(self.recusa(sem), 'A evidência 1 do achado A001 (item 1 de achados) não traz o campo obrigatório '
                                           'papel.')
        self.assertEqual(self.recusa(self.completa(contexto=None, limitacoes=None)),
                         'A evidência 1 do achado A001 (item 1 de achados) não traz os campos obrigatórios contexto e '
                         'limitacoes.')

    def test_campo_que_veio_vazio_continua_com_a_sua_recusa(self):
        for campo in ('atribuicao', 'contexto', 'limitacoes'):
            for vazio in ('', '  ', 7):
                with self.subTest(campo=campo, valor=vazio):
                    self.assertEqual(self.recusa(self.completa(**{campo: vazio})),
                                     f'{campo}: informe texto não vazio, até 200000 caracteres.')
        self.assertEqual(self.recusa(self.completa(justificativa='')),
                         'Justificativa: informe texto não vazio, até 200000 caracteres.')
        self.assertEqual(self.recusa(self.completa(papel='outro')), 'Papel da evidência inválido.')

    def test_referencia_nao_lida_ainda_e_dita_primeiro_e_a_completa_passa(self):
        self.assertEqual(self.recusa({'referencia': 'f' * 64, 'papel': 'suporte'}),
                         'Evidência exige referência efetivamente lida na rodada atual.')
        data = {'evidencias': [], 'vinculos': []}
        [evidencia] = self.fluxo.attach(data, 'A001', 1, [self.completa()], {})
        self.assertEqual((evidencia['atribuicao'], evidencia['contexto'], evidencia['limitacoes']),
                         ('Quadro sintético', 'Página três.', 'Documento sintético.'))


if __name__ == '__main__':
    unittest.main()
