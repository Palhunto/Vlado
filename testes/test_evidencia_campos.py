"""An evidence that does not bring a field of its format (paid test of 18/12/2026, image f6ac3ec7). The model sent
{"documento_id","referencia","localizador","trecho","papel"}, was refused with «atribuicao: informe texto não vazio...» and
took it for filled. Synthetic data only."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from fluxo_codex import Fluxo, RecusaDoReabrir  # noqa: E402

IMAGEM, PASSAGEM = 'a' * 64, 'b' * 64
NAO_LIDA = '1a' * 32  # a passage of this round's searches (or a neighbour list) that ler never opened
SEM_LER = ('cita uma passagem desta rodada que não foi lida: leia com {"acao": "ler", "referencia": "' + NAO_LIDA
           + '"} antes de citar.')
DESCONHECIDA = ('traz referência não reconhecida nesta rodada: copie a referencia do resultado de ler (numa evidência '
                'visual, do resultado de imagem).')


class CamposDaEvidenciaTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        run = Path(pasta.name) / 'R001'
        (run / 'saidas').mkdir(parents=True)
        (run / 'snapshot.json').write_text('{}', encoding='utf-8')  # the generation hashes it before anything else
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
        self.assertEqual(self.recusa(self.completa(), self.completa(referencia=NAO_LIDA)),
                         f'A evidência 2 do achado A001 (item 1 de achados) {SEM_LER}')
        self.fluxo.stage = 'revisao'
        self.assertEqual(self.recusa(self.completa(referencia=NAO_LIDA), achado='A003'),
                         f'A evidência adicional 1 da revisão de A003 {SEM_LER}')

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

    def geracao(self, *por_achado):
        """The refusal of a generation whose findings bring these lists of evidences."""
        achados = [{'subquestao': 'Qual é o total?', 'redacao': 'O total sintético é 200.',
                    'natureza': 'declaracao_documental', 'limitacoes': 'Documento sintético.', 'evidencias': evidencias}
                   for evidencias in por_achado]
        with self.assertRaises(ValueError) as recusa:
            self.fluxo.generation({'texto': 'Geração sintética.', 'achados': achados})
        return str(recusa.exception)

    def revisao(self, *por_achado):
        """The refusal of a review of two published findings whose items bring these evidencias_adicionais."""
        self.fluxo.stage, self.fluxo.data = 'revisao', {'achados': [{'id': 'A001'}, {'id': 'A002'}]}
        revisoes = [{'achado_id': f'A{n:03}', 'suporte': 'sustentado', 'motivo': 'Sintético.',
                     'limitacoes': 'Sintético.', 'acao': 'manter', 'evidencias_adicionais': evidencias}
                    for n, evidencias in enumerate(por_achado, 1)]
        with self.assertRaises(ValueError) as recusa:
            self.fluxo.review({'texto': 'Revisão sintética.', 'revisoes': revisoes})
        return str(recusa.exception)

    def test_tres_nao_lidas_numa_entrega_sao_uma_recusa_so_com_cada_uma_e_o_que_fazer(self):
        # N2 of the Coruja on bba149e5 (cost): the refusal named one evidence, and three not read were three refused
        # deliveries, each repeating the whole delivery. Now one, as the citations': every evidence, in the delivery's
        # order (an item of another shape keeps its number and its own refusal, later).
        cabeca = ('Referência não lida nesta rodada em 3 evidências desta entrega; nada foi publicado. Faça o que cada '
                  'linha diz e chame guardar de novo com a entrega inteira, ainda neste turno: a etapa não acabou.')
        recusa = self.geracao([self.completa(), self.completa(referencia=NAO_LIDA)],
                              [{'referencia': '0' * 64, 'papel': 'suporte'}, 'E001', self.completa(referencia=NAO_LIDA)])
        self.assertEqual(recusa.splitlines(), [cabeca, f'- A evidência 2 do achado A001 (item 1 de achados) {SEM_LER}',
                                               f'- A evidência 1 do achado A002 (item 2 de achados) {DESCONHECIDA}',
                                               f'- A evidência 3 do achado A002 (item 2 de achados) {SEM_LER}'])
        recusa = self.revisao([self.completa(referencia=NAO_LIDA)],
                              [self.completa(referencia=['R1']), self.completa(referencia=NAO_LIDA)])
        self.assertEqual(recusa.splitlines(), [cabeca, f'- A evidência adicional 1 da revisão de A001 {SEM_LER}',
                                               f'- A evidência adicional 1 da revisão de A002 {DESCONHECIDA}',
                                               f'- A evidência adicional 2 da revisão de A002 {SEM_LER}'])

    def test_uma_so_nao_lida_fica_com_a_sua_frase_e_muitas_cabem_no_limite_da_recusa(self):
        self.assertEqual(self.geracao([self.completa()], [self.completa(referencia='0' * 64)]),
                         f'A evidência 1 do achado A002 (item 2 de achados) {DESCONHECIDA}')
        texto = self.geracao([self.completa(referencia=NAO_LIDA)] * 40)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)  # registros_achados.LIMITE_DA_RECUSA, as the citations'
        self.assertTrue(linhas[0].startswith('Referência não lida nesta rodada em 40 evidências desta entrega;'))
        mostradas = len(linhas) - 2
        self.assertEqual(linhas[-1], f'E mais {40 - mostradas} evidência(s) com referência não lida nesta rodada.')
        self.assertEqual(linhas[1:-1], [f'- A evidência {n} do achado A001 (item 1 de achados) {SEM_LER}'
                                        for n in range(1, mostradas + 1)])

    def excecao_ao_revisar(self, lidas=(), adicionais=(), achados=3, refs=None):
        """The exception of a review after these readings in the stage. Published findings: A001 with E001 (the passage);
        A002 with E002 (the image) and E003 (the passage); from A003 on, one evidence each, the passage. ``adicionais``:
        the evidencias_adicionais of each item, in order. ``refs``: the reference of each linked evidence, by its id, in
        place of those."""
        vinculos = [('A001', 'E001'), ('A002', 'E002'), ('A002', 'E003')] + [
            (f'A{n:03}', f'E{n + 1:03}') for n in range(3, achados + 1)]
        self.fluxo.stage, self.fluxo.reads = 'revisao', set(lidas)
        self.fluxo.data = {'achados': [{'id': f'A{n:03}', 'versoes': [{'versao': 1}]} for n in range(1, achados + 1)],
                           'vinculos': [{'achado_id': a, 'versao': 1, 'evidencia_id': e, 'papel': 'suporte'}
                                        for a, e in vinculos], 'evidencias': [],
                           'revisao': 'r1_busca'}
        self.fluxo.receipt = {'manifesto': {'registros_sha256': 'f' * 64}}  # so the check after attaching also speaks
        self.fluxo.evidence_refs = {e: refs[e] if refs else IMAGEM if e == 'E002' else PASSAGEM for _, e in vinculos}
        extras = list(adicionais) + [[]] * (achados - len(adicionais))
        revisoes = [{'achado_id': f'A{n:03}', 'suporte': 'sustentado', 'motivo': 'Sintético.', 'limitacoes': 'Sintético.',
                     'acao': 'manter', 'evidencias_adicionais': extra} for n, extra in enumerate(extras, 1)]
        with self.assertRaises(ValueError) as recusa:
            self.fluxo.review({'texto': 'Revisão sintética.', 'revisoes': revisoes})
        return recusa.exception

    def reabrir(self, *args, **kwargs):
        return str(self.excecao_ao_revisar(*args, **kwargs))

    def test_fontes_de_varios_achados_sem_reabrir_sao_uma_recusa_so_com_cada_fonte_e_a_chamada(self):
        # The Prumo measured it (paid test of 19/12/2026, with the pruning on): the refusal named one finding, and the
        # three left of the review's loop were three refused deliveries. Now one, with every finding and source.
        ler = '{"acao": "ler", "referencia": "' + PASSAGEM + '"}'
        imagem = '{"acao": "imagem", "referencia": "' + IMAGEM + '"}'
        cabeca = ('Reabra nesta etapa todas as fontes vinculadas aos {} achados abaixo antes de revisar; nada foi publicado. '
                  'Faça o que cada linha diz e chame guardar de novo com a entrega inteira, ainda neste turno: a etapa não '
                  'acabou.')
        self.assertEqual(self.reabrir().splitlines(), [cabeca.format(3), f'- A001: reabra E001 com {ler}',
                                                       f'- A002: reabra E002 com {imagem}; E003 com {ler}',
                                                       f'- A003: reabra E004 com {ler}'])
        # A new evidence of the review counts as its finding's source; a source of several names goes once, with all.
        self.assertEqual(self.reabrir([PASSAGEM], [[self.completa(referencia=IMAGEM)], [self.completa(referencia=IMAGEM)]])
                         .splitlines(), [cabeca.format(2), f'- A001: reabra a evidência adicional 1 com {imagem}',
                                         f'- A002: reabra E002 e a evidência adicional 1 com {imagem}'])
        # One finding keeps the sentence of always whole, and then its sources.
        self.assertEqual(self.reabrir([PASSAGEM]), 'Reabra nesta etapa todas as fontes vinculadas a A002 antes de revisar. '
                                                   f'Falta reabrir: E002 com {imagem}.')

    def test_as_duas_formas_levantam_a_recusa_do_reabrir_com_as_referencias_da_conversa(self):
        # The poda-revisao keeps exactly these readings whole in the pruned window of the turn, by the class and not by
        # the sentence (the Maestro's decision of 19/12/2026, the Agulha's suggestion): a new evidence of the review read
        # again could be pruned again, and the refusal came back. A ValueError: the Mesa refuses it as any other.
        por_id = {f'E{n:03}': f'{n:064x}' for n in range(1, 62)}  # a reference of its own for each linked evidence
        varios = self.excecao_ao_revisar(adicionais=[[], [self.completa(referencia=IMAGEM)]], achados=60, refs=por_id)
        self.assertIn('E mais', str(varios))
        todas = [por_id['E001'], por_id['E002'], por_id['E003'], IMAGEM] + [por_id[f'E{n:03}'] for n in range(4, 62)]
        with mock.patch.object(Fluxo, 'sem_reabrir', lambda *args: None):  # the check after attaching, alone
            depois_de_anexar = self.excecao_ao_revisar()
        # (form, exception, referencias_da_conversa, referencias_da_entrega)
        for forma, recusa, referencias, da_entrega in (
                ('um achado', self.excecao_ao_revisar([PASSAGEM]), [IMAGEM], [PASSAGEM, IMAGEM]),
                ('vários, os de «E mais» inclusive, e a evidência adicional', varios, todas, todas),
                ('cada referência uma vez', self.excecao_ao_revisar(), [PASSAGEM, IMAGEM], [PASSAGEM, IMAGEM]),
                ('a conferência depois de anexar', depois_de_anexar, [PASSAGEM], [PASSAGEM, IMAGEM])):
            with self.subTest(forma):
                self.assertIs(type(recusa), RecusaDoReabrir)
                self.assertIsInstance(recusa, ValueError)
                self.assertEqual((recusa.referencias_da_conversa, recusa.referencias_da_entrega), (referencias, da_entrega))
        self.assertEqual(str(depois_de_anexar), 'Reabra nesta etapa todas as fontes vinculadas a A001 antes de revisar. '
                                                'Falta reabrir: E001 com {"acao": "ler", "referencia": "' + PASSAGEM + '"}.')

    def test_a_fonte_aberta_na_recusa_do_reabrir_vai_nas_referencias_da_entrega(self):
        # The Coruja's (2) on 57396d60, the Maestro's decision (19/12/2026): referencias_da_conversa has only what is
        # missing at the refusal; a source of the same delivery open then was pruned while the model read the others
        # again, and the refusal came back for it. A001's source and A002's new evidence are open; A001 is not named.
        por_id = {f'E{n:03}': f'{n:064x}' for n in range(1, 5)}
        recusa = self.excecao_ao_revisar([por_id['E001'], IMAGEM], [[], [self.completa(referencia=IMAGEM)]], refs=por_id)
        self.assertEqual(recusa.referencias_da_conversa, [por_id['E002'], por_id['E003'], por_id['E004']])
        self.assertEqual(recusa.referencias_da_entrega, [por_id['E001'], por_id['E002'], por_id['E003'], IMAGEM,
                                                         por_id['E004']])
        self.assertEqual([linha[:7] for linha in str(recusa).splitlines()[1:]], ['- A002:', '- A003:'])

    def test_muitos_achados_sem_reabrir_cabem_no_limite_da_recusa(self):
        texto = self.reabrir(achados=60)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)  # registros_achados.LIMITE_DA_RECUSA, as the citations'
        self.assertTrue(linhas[0].startswith('Reabra nesta etapa todas as fontes vinculadas aos 60 achados abaixo antes de '
                                             'revisar;'))
        self.assertEqual(linhas[-1], f'E mais {60 - (len(linhas) - 2)} achado(s) com fontes a reabrir.')


if __name__ == '__main__':
    unittest.main()
