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
NAO_LIDA = '1a' * 32  # a passage of this round's searches (or a neighbour list) that ler never opened
DESCONHECIDA = ('traz referência não reconhecida nesta rodada: copie a referencia do resultado de ler (numa evidência '
                'visual, do resultado de imagem).')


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
        self.fluxo = Fluxo(Path(pasta.name), run, {'caso': 'caso_a', 'rodada': 'R001'}, referencias, instrucoes={},
                           passagens={PASSAGEM: 'e' * 64, NAO_LIDA: '2' * 64})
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
                         f'A evidência 1 do achado A001 (item 1 de achados) {DESCONHECIDA}')
        self.assertTrue(self.recusa({'referencia': NAO_LIDA, 'papel': 'suporte'}).endswith(' antes de citar.'))
        data = {'evidencias': [], 'vinculos': []}
        [evidencia] = self.fluxo.attach(data, 'A001', 1, [self.completa()], {})
        self.assertEqual((evidencia['atribuicao'], evidencia['contexto'], evidencia['limitacoes']),
                         ('Quadro sintético', 'Página três.', 'Documento sintético.'))

    def test_passagem_desta_rodada_nao_lida_diz_qual_evidencia_e_ler_com_a_referencia(self):
        # Paid test of 19/12/2026: a review ended incomplete with evidences citing passages of searches and neighbour lists
        # that ler never opened.
        sem_ler = f'cita uma passagem desta rodada que não foi lida: leia com {{"acao": "ler", "referencia": "{NAO_LIDA}"}} antes de citar.'
        self.assertEqual(self.recusa(self.completa(), self.completa(referencia=NAO_LIDA)),
                         f'A evidência 2 do achado A001 (item 1 de achados) {sem_ler}')
        self.fluxo.stage = 'revisao'
        self.assertEqual(self.recusa(self.completa(referencia=NAO_LIDA), achado='A003'),
                         f'A evidência adicional 1 da revisão de A003 {sem_ler}')

    def test_referencia_que_a_rodada_nao_conhece_diz_qual_evidencia_e_de_onde_copiar_sem_repetir_o_valor(self):
        # The same paid test: a reference that no result had given. The index's own reference of a passage read
        # (referencia_sqlite) is not one of the conversation's either; a value that is not text is never repeated.
        for valor in ('0' * 64, 'e' * 64, NAO_LIDA.upper(), ['R1'], {'referencia': NAO_LIDA}, None):
            with self.subTest(valor=str(valor)[:12]):
                self.assertEqual(self.recusa(self.completa(referencia=valor), achado='A002'),
                                 f'A evidência 1 do achado A002 (item 2 de achados) {DESCONHECIDA}')
        self.fluxo.stage = 'revisao'
        self.assertEqual(self.recusa(self.completa(referencia='0' * 64), achado='A003'),
                         f'A evidência adicional 1 da revisão de A003 {DESCONHECIDA}')


if __name__ == '__main__':
    unittest.main()
