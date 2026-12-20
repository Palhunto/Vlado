"""An evidence that does not bring a field of its format (paid test of 18/12/2026, image f6ac3ec7). The model sent
{"documento_id","referencia","localizador","trecho","papel"}, was refused with «atribuicao: informe texto não vazio...» and
took it for filled. And one whose text field came empty (paid test of the leva 3, 19/12/2026, image 51ccd3b6): contexto ""
in some fifteen evidences of several findings, refused with «contexto: informe texto não vazio, até 200000 caracteres.»,
which the model took for the delivery's own texto, filled; the same delivery went seven times. The visual evidence's
descricao and the text fields of the finding, the review's item and its correction go in the same refusal (the Maestro's
decisions (a) and (b) of 19/12/2026). Synthetic data only."""
from pathlib import Path
import random
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fluxo_codex  # noqa: E402
from fluxo_codex import Fluxo, RecusaDoReabrir, recusa_cortada  # noqa: E402
from registros_achados import CitacaoRecusada  # noqa: E402

IMAGEM, PASSAGEM = 'a' * 64, 'b' * 64
NAO_LIDA = '1a' * 32  # a passage of this round's searches (or a neighbour list) that ler never opened
SEM_LER = ('cita uma passagem desta rodada que não foi lida: leia com {"acao": "ler", "referencia": "' + NAO_LIDA
           + '"} antes de citar.')
DESCONHECIDA = ('traz referência não reconhecida nesta rodada: copie a referencia do resultado de ler (numa evidência '
                'visual, do resultado de imagem).')
ESCREVA = ('Escreva em cada campo nomeado o que o formato pede; se não houver o que dizer, escreva o porquê (por exemplo, no '
           'campo contexto: «sem contexto adicional no documento»).')
# The example is the one of contexto: without contexto among the fields named, it is not given.
ESCREVA_SEM_EXEMPLO = 'Escreva em cada campo nomeado o que o formato pede; se não houver o que dizer, escreva o porquê.'
NO_TRECHO = 'no trecho, a cópia literal das linhas lidas'
NA_DESCRICAO = ('na descricao, a descrição da região da imagem, no campo descricao da evidência ou em '
                'localizador.descricao')
NO_TRECHO_VISUAL = 'no trecho de uma evidência visual, um texto, ou omita o campo: a região vai na descricao'


def com(escreva, *proprios):
    """``escreva`` with what goes in trecho and in descricao, when the refusal names them."""
    return escreva.replace('pede;', f'pede ({"; ".join(proprios)});')


ESCREVA_COM_TRECHO = com(ESCREVA, NO_TRECHO)
CAMPOS_A_PREENCHER = ('Campos a preencher em {} pontos desta entrega; nada foi publicado. {} Depois chame guardar de '
                      'novo com a entrega inteira, ainda neste turno: a etapa não acabou.')
FOLGA = 5  # seconds: the linear cut takes a fraction of one; the quadratic one took 45 s for 32 thousand lines


def corte_de_antes(cabeca, linhas, e_mais):
    """The cut before R1 of the Agulha on 12301b44, quadratic: the reference of what recusa_cortada gives."""
    for mostrar in range(len(linhas), 0, -1):
        resto = len(linhas) - mostrar
        mensagem = '\n'.join([cabeca] + linhas[:mostrar] + ([e_mais.format(resto=resto)] if resto else []))
        if len(mensagem) <= 3800:  # registros_achados.LIMITE_DA_RECUSA
            break
    return mensagem
NATUREZA = 'em natureza, use declaracao_documental, alegacao_atribuida, inferencia ou pendencia.'
PAPEL = 'em papel, use suporte, contradicao ou contexto.'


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

    @staticmethod
    def visual(**campos):
        """An evidence read on an image as the paid test of the leva 3 sent it: the region in descricao, contexto empty."""
        return {'referencia': IMAGEM, 'descricao': 'Região sintética de totais.', 'papel': 'suporte',
                'justificativa': 'A região traz o total.', 'atribuicao': 'Quadro sintético', 'contexto': '',
                'limitacoes': 'Leitura visual.', **campos}

    def imagem(self):
        """An evidence read on an image with every field: the region in descricao, and its context."""
        return self.visual(contexto='Quadro sintético de totais.')

    def recusa(self, *evidencias, achado='A001'):
        with self.assertRaises(ValueError) as recusa:
            self.fluxo.attach({'evidencias': [], 'vinculos': []}, achado, 1, list(evidencias), {})
        return str(recusa.exception)

    def test_a_evidencia_do_teste_pago_recebe_os_campos_que_nao_vieram(self):
        do_teste_pago = {'documento_id': 'D002', 'referencia': IMAGEM, 'trecho': 'Total: R$ 1.234,56', 'papel': 'suporte',
                         'localizador': {'tipo': 'imagem', 'pagina_pdf': 3, 'descricao': 'totais'}}
        # What to write in them, as well: a text field left out for want of something to say came back empty.
        self.assertEqual(self.recusa(self.completa(), do_teste_pago),
                         'A evidência 2 do achado A001 (item 1 de achados) não traz os campos obrigatórios justificativa, '
                         f'atribuicao, contexto e limitacoes. {ESCREVA}')
        self.fluxo.stage = 'revisao'
        self.assertEqual(self.recusa(do_teste_pago, achado='A003'),
                         'A evidência adicional 1 da revisão de A003 não traz os campos obrigatórios justificativa, '
                         f'atribuicao, contexto e limitacoes. {ESCREVA}')

    def test_campo_nulo_falta_e_um_so_campo_e_dito_no_singular(self):
        sem = self.completa()
        del sem['papel']
        self.assertEqual(self.recusa(sem), 'A evidência 1 do achado A001 (item 1 de achados) não traz o campo obrigatório '
                                           'papel.')
        self.assertEqual(self.recusa(self.completa(contexto=None, limitacoes=None)),
                         'A evidência 1 do achado A001 (item 1 de achados) não traz os campos obrigatórios contexto e '
                         f'limitacoes. {ESCREVA}')
        sem = self.completa()
        del sem['trecho']  # a passage's evidence brings its trecho; one read on an image does not (descricao)
        self.assertEqual(self.recusa(sem), 'A evidência 1 do achado A001 (item 1 de achados) não traz o campo obrigatório '
                                           f'trecho. {com(ESCREVA_SEM_EXEMPLO, NO_TRECHO)}')

    def test_campo_que_veio_sem_texto_diz_a_evidencia_o_campo_e_o_que_escrever(self):
        # The refusal of always named neither the evidence nor its finding, and said «texto»: the model took it for the
        # delivery's own texto. Now the evidence, the field and what goes in it; never «texto», nor the value (P56).
        longo = 'x' * 200001
        for campo in ('trecho', 'justificativa', 'atribuicao', 'contexto', 'limitacoes'):
            for valor, motivo in (('', 'está vazio'), (' \n', 'está vazio'), (7, 'não é uma string'),
                                  (['Página três.'], 'não é uma string'), (longo, 'passa de 200000 caracteres')):
                with self.subTest(campo=campo, valor=str(valor)[:12]):
                    recusa = self.recusa(self.completa(**{campo: valor}))
                    escreva = ESCREVA if campo == 'contexto' else ESCREVA_SEM_EXEMPLO
                    self.assertEqual(recusa, f'A evidência 1 do achado A001 (item 1 de achados): o campo {campo} {motivo}. '
                                             + (com(escreva, NO_TRECHO) if campo == 'trecho' else escreva))
                    self.assertNotRegex(recusa, r'\btexto\b|informe|Página três|xxx')
        self.assertEqual(self.recusa(self.completa(papel='outro')),
                         f'A evidência 1 do achado A001 (item 1 de achados): {PAPEL}')
        # Each evidence once, with all its fields: the ones that did not come, then the ones without text.
        mista = self.completa(trecho=' ', atribuicao=7, contexto='', justificativa=None)
        sentenca = ('A evidência 2 do achado A001 (item 1 de achados) não traz o campo obrigatório justificativa; os campos '
                    f'trecho e contexto estão vazios; o campo atribuicao não é uma string. {ESCREVA_COM_TRECHO}')
        self.assertEqual(self.recusa(self.completa(), mista), sentenca)
        self.assertEqual(self.geracao([self.completa(), mista]), sentenca)  # alone in a delivery: the same sentence
        # One read on an image brings no trecho (its region is in descricao): the paid test's, with its context, passes.
        [evidencia] = self.fluxo.attach({'evidencias': [], 'vinculos': []}, 'A001', 1, [self.visual(contexto='Quadro.')], {})
        self.assertEqual((evidencia['modo'], evidencia['contexto']), ('visual', 'Quadro.'))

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

    @staticmethod
    def achado(evidencias, **campos):
        return {'subquestao': 'Qual é o total?', 'redacao': 'O total sintético é 200.', 'natureza': 'declaracao_documental',
                'limitacoes': 'Documento sintético.', 'evidencias': evidencias, **campos}

    def geracao(self, *por_achado):
        """The refusal of a generation whose findings bring these lists of evidences."""
        return self.geracao_de([self.achado(evidencias) for evidencias in por_achado])

    def geracao_de(self, achados):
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

    def test_a_forma_do_teste_pago_contexto_vazio_em_evidencias_de_varios_achados_e_uma_recusa_so(self):
        # The leva 3's paid test (19/12/2026, image 51ccd3b6): contexto "" in evidences of several findings, most of them
        # visual with descricao, some of a passage with trecho. Seven deliveries refused by the same sentence; now one
        # refusal with every evidence, once, in the delivery's order, and what to write.
        de_passagem = self.completa(contexto='')
        recusa = self.geracao([self.visual(), self.visual(), de_passagem],
                              [self.completa(), self.visual(contexto='Quadro de totais.')],
                              [self.visual()] * 3 + [de_passagem])
        self.assertEqual(recusa.splitlines(), [CAMPOS_A_PREENCHER.format(7, ESCREVA)] + [
            f'- A evidência {n} do achado A00{a} (item {a} de achados): o campo contexto está vazio.'
            for a, n in ((1, 1), (1, 2), (1, 3), (3, 1), (3, 2), (3, 3), (3, 4))])
        # Never the delivery's texto, and only ids and the fields' names: no value the model sent (P56).
        self.assertNotRegex(recusa, r'\btexto\b|informe')
        for valor in ('Região sintética', 'Total sintético', 'O total está', 'A região traz', 'Quadro', 'Leitura visual',
                      'Documento sintético', 'Página três'):
            self.assertNotIn(valor, recusa)
        # The review's new evidences, the same: each one by its item (every source reopened: nothing else to say).
        recusa = str(self.excecao_ao_revisar([PASSAGEM, IMAGEM], [[self.visual()], [self.completa(), self.visual(
            limitacoes=' ')]], achados=2))
        self.assertEqual(recusa.splitlines(), [
            CAMPOS_A_PREENCHER.format(2, ESCREVA), '- A evidência adicional 1 da revisão de A001: o campo contexto está vazio.',
            '- A evidência adicional 2 da revisão de A002: os campos contexto e limitacoes estão vazios.'])

    def test_a_referencia_nao_lida_vem_antes_dos_campos_e_muitas_evidencias_cabem_no_limite_da_recusa(self):
        # A passage not read is read before its context is written: sem_leitura speaks first.
        self.assertEqual(self.geracao([self.visual(), self.completa(referencia=NAO_LIDA, contexto='')]),
                         f'A evidência 2 do achado A001 (item 1 de achados) {SEM_LER}')
        texto = self.geracao([self.visual()] * 60)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)  # registros_achados.LIMITE_DA_RECUSA, as the citations'
        self.assertEqual(linhas[0], CAMPOS_A_PREENCHER.format(60, ESCREVA))
        mostradas = len(linhas) - 2
        self.assertEqual(linhas[-1], f'E mais {60 - mostradas} ponto(s) com campos a preencher.')
        self.assertEqual(linhas[1:-1], [f'- A evidência {n} do achado A001 (item 1 de achados): o campo contexto está vazio.'
                                        for n in range(1, mostradas + 1)])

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

    def excecao_ao_revisar(self, lidas=(), adicionais=(), achados=3, refs=None, campos=None):
        """The exception of a review after these readings in the stage. Published findings: A001 with E001 (the passage);
        A002 with E002 (the image) and E003 (the passage); from A003 on, one evidence each, the passage. ``adicionais``:
        the evidencias_adicionais of each item, in order. ``refs``: the reference of each linked evidence, by its id, in
        place of those. ``campos``: by the item's number, the fields that replace its own."""
        vinculos = [('A001', 'E001'), ('A002', 'E002'), ('A002', 'E003')] + [
            (f'A{n:03}', f'E{n + 1:03}') for n in range(3, achados + 1)]
        self.fluxo.stage, self.fluxo.reads = 'revisao', set(lidas)
        self.fluxo.data = {'achados': [{'id': f'A{n:03}', 'versoes': [{'versao': 1}]} for n in range(1, achados + 1)],
                           'vinculos': [{'achado_id': a, 'versao': 1, 'evidencia_id': e, 'papel': 'suporte'}
                                        for a, e in vinculos], 'evidencias': [],
                           'revisao': 'r1_busca', 'revisoes_assistidas': []}
        self.fluxo.receipt = {'manifesto': {'registros_sha256': 'f' * 64}}  # so the check after attaching also speaks
        self.fluxo.evidence_refs = {e: refs[e] if refs else IMAGEM if e == 'E002' else PASSAGEM for _, e in vinculos}
        extras = list(adicionais) + [[]] * (achados - len(adicionais))
        revisoes = [{'achado_id': f'A{n:03}', 'suporte': 'sustentado', 'motivo': 'Sintético.', 'limitacoes': 'Sintético.',
                     'acao': 'manter', 'evidencias_adicionais': extra, **(campos or {}).get(n, {})}
                    for n, extra in enumerate(extras, 1)]
        with self.assertRaises(ValueError) as recusa:
            self.fluxo.review({'texto': 'Revisão sintética.', 'revisoes': revisoes})
        return recusa.exception

    def test_a_descricao_da_evidencia_visual_entra_na_mesma_recusa(self):
        # The Maestro's decision (a), 19/12/2026: an evidence read on an image without its region's description is one
        # line more of the same refusal, by the evidence; descricao is asked of it in place of trecho.
        self.assertEqual(self.recusa(self.visual(descricao=None)),
                         'A evidência 1 do achado A001 (item 1 de achados) não traz o campo obrigatório descricao; o campo '
                         f'contexto está vazio. {com(ESCREVA, NA_DESCRICAO)}')
        recusa = self.geracao([self.visual(descricao=' ', contexto='Quadro.'), self.completa(trecho='')],
                              [self.visual(descricao=7, contexto='Quadro.', limitacoes='')])
        self.assertEqual(recusa.splitlines(), [
            CAMPOS_A_PREENCHER.format(3, com(ESCREVA_SEM_EXEMPLO, NO_TRECHO, NA_DESCRICAO)),
            '- A evidência 1 do achado A001 (item 1 de achados): o campo descricao está vazio.',
            '- A evidência 2 do achado A001 (item 1 de achados): o campo trecho está vazio.',
            '- A evidência 1 do achado A002 (item 2 de achados): o campo descricao não é uma string; o campo limitacoes está '
            'vazio.'])
        self.assertNotRegex(recusa, r'\btexto\b|informe|exige descricao')
        # The description in the localizador, as a saved evidence shows it in the DATA, still counts.
        self.assertEqual(self.geracao([self.visual(descricao=None, localizador={'descricao': 'Totais.'})]),
                         'A evidência 1 do achado A001 (item 1 de achados): o campo contexto está vazio. ' + ESCREVA)

    def test_o_trecho_da_evidencia_visual_que_nao_e_texto_e_recusado_pelo_ponto(self):
        # A note of the Agulha on 3ec4e51f: a visual evidence's trecho that came as an object reached
        # mesmo_trecho_como_contexto, and the model read «'dict' object has no attribute 'split'». It is named in the
        # fields' refusal, by its point, with what goes in it (not the indexed reading's «cópia literal das linhas lidas»).
        self.assertEqual(self.geracao([self.visual(contexto='Quadro.', trecho={'texto': 'Total 200'})]),
                         'A evidência 1 do achado A001 (item 1 de achados): o campo trecho não é uma string. '
                         + com(ESCREVA_SEM_EXEMPLO, NO_TRECHO_VISUAL))
        recusa = self.geracao([self.imagem(), self.visual(contexto='Quadro.', trecho=['Total 200']),
                               self.completa(trecho=7)], [self.visual(trecho=200)])
        self.assertEqual(recusa.splitlines(), [
            CAMPOS_A_PREENCHER.format(3, com(ESCREVA, NO_TRECHO, NO_TRECHO_VISUAL)),
            '- A evidência 2 do achado A001 (item 1 de achados): o campo trecho não é uma string.',
            '- A evidência 3 do achado A001 (item 1 de achados): o campo trecho não é uma string.',
            '- A evidência 1 do achado A002 (item 2 de achados): o campo trecho não é uma string; o campo contexto está '
            'vazio.'])
        self.assertNotRegex(recusa, r'attribute|split|Total 200')
        self.assertEqual(str(self.excecao_ao_revisar(adicionais=[[], [self.visual(contexto='Quadro.', trecho={})]])),
                         'A evidência adicional 1 da revisão de A002: o campo trecho não é uma string. '
                         + com(ESCREVA_SEM_EXEMPLO, NO_TRECHO_VISUAL))
        # Left out, null or text, it passes: the record's trecho is text, null as omitted.
        for trecho, gravado in ((None, ''), ('', ''), ('Total 200', 'Total 200')):
            with self.subTest(trecho=trecho):
                self.assertEqual(self.fluxo.evidence(self.visual(contexto='Quadro.', trecho=trecho), 'E001')['trecho'],
                                 gravado)
        sem = self.imagem()
        sem.pop('trecho', None)
        self.assertEqual(self.fluxo.evidence(sem, 'E001')['trecho'], '')

    def test_os_campos_do_achado_vao_na_mesma_recusa_antes_das_suas_evidencias(self):
        # The Maestro's decision (b), 19/12/2026: the finding's text fields as the evidences', in the same refusal, each
        # finding before its evidences; never «Subquestão: informe texto» nor «redacao: informe texto».
        recusa = self.geracao_de([self.achado([self.visual()], redacao=' '), self.achado([self.completa()]),
                                  self.achado([self.completa(), self.visual(limitacoes=None)], subquestao=None,
                                              limitacoes=7)])
        self.assertEqual(recusa.splitlines(), [
            CAMPOS_A_PREENCHER.format(4, ESCREVA),
            '- O achado A001 (item 1 de achados): o campo redacao está vazio.',
            '- A evidência 1 do achado A001 (item 1 de achados): o campo contexto está vazio.',
            '- O achado A003 (item 3 de achados) não traz o campo obrigatório subquestao; o campo limitacoes não é uma '
            'string.',
            '- A evidência 2 do achado A003 (item 3 de achados) não traz o campo obrigatório limitacoes; o campo contexto '
            'está vazio.'])
        self.assertNotRegex(recusa, r'\btexto\b|informe|Subquestão')
        # Alone, its sentence; every text field of the finding, the same way.
        for campo in ('subquestao', 'redacao', 'limitacoes'):
            with self.subTest(campo=campo):
                self.assertEqual(self.geracao_de([self.achado([self.completa()], **{campo: ''})]),
                                 f'O achado A001 (item 1 de achados): o campo {campo} está vazio. {ESCREVA_SEM_EXEMPLO}')
        # natureza, a value of a list, keeps a refusal of its own, after the fields.
        self.assertEqual(self.geracao_de([self.achado([self.completa()], natureza='outra')]),
                         f'O achado A001 (item 1 de achados): {NATUREZA}')
        self.assertTrue(self.geracao_de([self.achado([self.completa()], natureza='outra', redacao='')]).startswith(
            'O achado A001 (item 1 de achados): o campo redacao está vazio.'))

    def test_natureza_fora_da_lista_diz_os_achados_e_os_valores(self):
        # The Maestro's decision of 19/12/2026: «Natureza do achado inválida.» named neither the finding nor the values.
        # Every finding out of the list at once, by its id and item; never the value (P56).
        recusa = self.geracao_de([self.achado([self.completa()], natureza='fato'), self.achado([self.completa()]),
                                  self.achado([self.completa()], natureza=None)])
        self.assertEqual(recusa, f'Os achados A001 e A003 (itens 1 e 3 de achados): {NATUREZA}')
        self.assertNotIn('fato', recusa)
        self.assertEqual(self.geracao_de([self.achado([self.completa()], natureza=7)] * 25),
                         'Os achados ' + ', '.join(f'A{n:03}' for n in range(1, 21)) + ' e mais 5 (itens '
                         + ', '.join(map(str, range(1, 21))) + f' e mais 5 de achados): {NATUREZA}')

    def test_papel_fora_da_lista_diz_as_evidencias_e_os_valores(self):
        # The Maestro's decision of 19/12/2026 (a note of the Agulha): «Papel da evidência inválido.» named neither the
        # evidence nor the values. Every evidence at once, by its position, after the fields; never the value (P56).
        self.assertEqual(self.geracao([self.completa(), self.completa(papel='fato')]),
                         f'A evidência 2 do achado A001 (item 1 de achados): {PAPEL}')
        recusa = self.geracao([self.completa(papel='outro')], [self.completa(), self.completa(papel=['suporte'])])
        self.assertEqual(recusa.splitlines(), [
            'Papel fora da lista em 2 evidências desta entrega; nada foi publicado. Em papel, use suporte, contradicao ou '
            'contexto. Depois chame guardar de novo com a entrega inteira, ainda neste turno: a etapa não acabou.',
            '- A evidência 1 do achado A001 (item 1 de achados).', '- A evidência 2 do achado A002 (item 2 de achados).'])
        self.assertNotRegex(recusa, r'outro|\[')
        # The fields first: a papel that did not come is a field to fill, and a field to fill speaks before.
        self.assertTrue(self.geracao([self.completa(papel='outro', contexto='')]).startswith(
            'A evidência 1 do achado A001 (item 1 de achados): o campo contexto está vazio.'))
        linhas = self.geracao([self.completa(papel='outro')] * 200).splitlines()
        self.assertEqual(linhas[-1], f'E mais {200 - (len(linhas) - 2)} evidência(s) com papel fora da lista.')
        # In the review, a new evidence by its position, before the reopen's refusal (no source was reopened).
        recusa = self.excecao_ao_revisar(adicionais=[[self.imagem()], [self.completa(papel='outro')]])
        self.assertEqual(str(recusa), f'A evidência adicional 1 da revisão de A002: {PAPEL}')
        self.assertNotIsInstance(recusa, RecusaDoReabrir)
        # And after the fields there too (R1 of the Agulha on 08b2c141: nothing held it, and with the order swapped every
        # test passed): a new evidence with contexto empty and papel out of the list meets the fields' refusal.
        self.assertEqual(str(self.excecao_ao_revisar(adicionais=[[], [self.completa(papel='outro', contexto='')]])),
                         f'A evidência adicional 1 da revisão de A002: o campo contexto está vazio. {ESCREVA}')

    def test_achado_que_nao_e_objeto_e_recusado_pelo_item(self):
        # The Maestro's decision of 19/12/2026: an item of achados that is not an object gave the model the text of an
        # AttributeError. Its item, every one at once, before anything else; never the value (P56).
        formato = 'cada achado é um objeto com subquestao, redacao, natureza, limitacoes e evidencias.'
        self.assertEqual(self.geracao_de(['Achado em frase solta.']), f'Item 1 de achados: {formato}')
        recusa = self.geracao_de([self.achado([self.visual()]), 7, ['Achado em lista.'], None,
                                  self.achado([self.completa(referencia=NAO_LIDA)], redacao='')])
        self.assertEqual(recusa, f'Itens 2, 3 e 4 de achados: {formato}')  # before the reading and the fields
        self.assertNotRegex(recusa, r'attribute|Achado em|\btexto\b')
        self.assertEqual(self.geracao_de([1] * 25),
                         'Itens ' + ', '.join(map(str, range(1, 21))) + f' e mais 5 de achados: {formato}')

    def test_os_campos_da_revisao_e_da_correcao_vao_na_mesma_recusa_antes_das_evidencias_do_item(self):
        # The Maestro's decision (b): the review item's motivo and limitacoes, and with acao corrigir its correction's
        # redacao, limitacoes and motivo, named by the item; never «Motivo da correção: informe texto».
        corrigir = {'acao': 'corrigir', 'correcao': {'redacao': ' ', 'natureza': 'declaracao_documental',
                                                     'suporte': 'sustentado', 'limitacoes': 'Sintético.'}}
        recusa = str(self.excecao_ao_revisar([PASSAGEM, IMAGEM], [[self.visual()], [], [self.completa(justificativa='')]],
                                             campos={1: {'motivo': ''}, 2: corrigir, 3: {'limitacoes': None}}))
        self.assertEqual(recusa.splitlines(), [
            CAMPOS_A_PREENCHER.format(5, ESCREVA),
            '- A revisão de A001: o campo motivo está vazio.',
            '- A evidência adicional 1 da revisão de A001: o campo contexto está vazio.',
            '- A revisão de A002 não traz o campo obrigatório correcao.motivo; o campo correcao.redacao está vazio.',
            '- A revisão de A003 não traz o campo obrigatório limitacoes.',
            '- A evidência adicional 1 da revisão de A003: o campo justificativa está vazio.'])
        self.assertNotRegex(recusa, r'\btexto\b|informe|Motivo da')
        # Alone, its sentence.
        self.assertEqual(str(self.excecao_ao_revisar([PASSAGEM, IMAGEM], campos={2: {'limitacoes': 7}})),
                         f'A revisão de A002: o campo limitacoes não é uma string. {ESCREVA_SEM_EXEMPLO}')
        # A correction is read only with acao corrigir: with another, it keeps the refusal that says so.
        self.assertEqual(str(self.excecao_ao_revisar([PASSAGEM, IMAGEM], campos={2: {'correcao': {'redacao': ''}}})),
                         'Ação corrigir exige correcao explícita; outras ações não a recebem.')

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
        self.assertEqual(self.reabrir([PASSAGEM], [[self.imagem()], [self.imagem()]])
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
        varios = self.excecao_ao_revisar(adicionais=[[], [self.imagem()]], achados=60, refs=por_id)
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
        recusa = self.excecao_ao_revisar([por_id['E001'], IMAGEM], [[], [self.imagem()]], refs=por_id)
        self.assertEqual(recusa.referencias_da_conversa, [por_id['E002'], por_id['E003'], por_id['E004']])
        self.assertEqual(recusa.referencias_da_entrega, [por_id['E001'], por_id['E002'], por_id['E003'], IMAGEM,
                                                         por_id['E004']])
        self.assertEqual([linha[:7] for linha in str(recusa).splitlines()[1:]], ['- A002:', '- A003:'])

    def test_o_corte_soma_os_tamanhos_uma_vez_e_da_o_mesmo_que_o_de_antes(self):
        # R1 of the Agulha on 12301b44: the same message as the loop of before, which built it whole for each count of
        # lines, around the limit: a heading alone over it, lines of every size, «E mais» of every size.
        sorteio = random.Random(19122026)
        for caso in range(400):
            cabeca = 'C' * sorteio.choice((0, 50, 2000, 3700, 3799, 3800, 3801, 5000))
            linhas = [f'- {"x" * sorteio.randrange(0, 500)}' for _ in range(sorteio.randrange(1, 80))]
            e_mais = ('E mais {resto} ponto(s).', 'E' * sorteio.randrange(0, 300) + ' {resto}', '{resto}')[caso % 3]
            with self.subTest(caso=caso):
                self.assertEqual(recusa_cortada(cabeca, linhas, e_mais), corte_de_antes(cabeca, linhas, e_mais))
        self.assertEqual(recusa_cortada('Cabeça.', [], 'E mais {resto}.'), 'Cabeça.')

    def test_trinta_e_dois_mil_achados_vazios_sao_recusados_em_tempo_linear(self):
        # R1 of the Agulha on 12301b44: 32 thousand findings {} took 45 s to refuse.
        inicio = time.perf_counter()
        texto = self.geracao_de([{}] * 32000)
        self.assertLess(time.perf_counter() - inicio, FOLGA)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)  # registros_achados.LIMITE_DA_RECUSA
        self.assertEqual(linhas[0], CAMPOS_A_PREENCHER.format(32000, ESCREVA_SEM_EXEMPLO))
        mostradas = len(linhas) - 2
        self.assertEqual(linhas[1:-1], [f'- O achado A{n:03} (item {n} de achados) não traz os campos obrigatórios '
                                        'subquestao, redacao e limitacoes.' for n in range(1, mostradas + 1)])
        self.assertEqual(linhas[-1], f'E mais {32000 - mostradas} ponto(s) com campos a preencher.')

    def test_trinta_e_dois_mil_achados_sem_reabrir_sao_recusados_em_tempo_linear(self):
        # The same cut in the reopen's refusal (R1 of the Agulha on 12301b44), called with the findings' sources: a
        # review of 32 thousand published findings has other scans by finding before it, which this one does not time.
        faltam = [(f'A{n:05}', [('E001', PASSAGEM)]) for n in range(1, 32001)]
        inicio = time.perf_counter()
        recusa = self.fluxo.recusa_de_reabrir(faltam)
        self.assertLess(time.perf_counter() - inicio, FOLGA)
        linhas = str(recusa).splitlines()
        self.assertLessEqual(len(str(recusa)), 3800)
        self.assertTrue(linhas[0].startswith('Reabra nesta etapa todas as fontes vinculadas aos 32000 achados abaixo'))
        self.assertEqual(linhas[1], '- A00001: reabra E001 com {"acao": "ler", "referencia": "' + PASSAGEM + '"}')
        self.assertEqual(linhas[-1], f'E mais {32000 - (len(linhas) - 2)} achado(s) com fontes a reabrir.')
        self.assertEqual(recusa.referencias_da_conversa, [PASSAGEM])

    def test_trinta_e_duas_mil_evidencias_nao_lidas_sao_recusadas_em_tempo_linear(self):
        # The same cut of R1 of the Agulha on 12301b44, in sem_leitura's refusal.
        inicio = time.perf_counter()
        texto = self.geracao([self.completa(referencia=NAO_LIDA)] * 32000)
        self.assertLess(time.perf_counter() - inicio, FOLGA)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)
        self.assertTrue(linhas[0].startswith('Referência não lida nesta rodada em 32000 evidências desta entrega;'))
        self.assertEqual(linhas[1], f'- A evidência 1 do achado A001 (item 1 de achados) {SEM_LER}')
        self.assertEqual(linhas[-1], f'E mais {32000 - (len(linhas) - 2)} evidência(s) com referência não lida nesta '
                                     'rodada.')

    def test_trinta_e_duas_mil_citacoes_recusadas_sao_cortadas_em_tempo_linear(self):
        # The same cut in the citations' refusal; each conferral refuses at once (conferir_evidencia replaced), so only
        # the cut is timed.
        self.fluxo.origens = {f'E{n:05}': f'A001 (item 1 de achados), evidência {n}' for n in range(1, 32001)}
        data = {'evidencias': [{'id': eid} for eid in self.fluxo.origens]}

        def recusar(*_):
            raise CitacaoRecusada('Trecho literal não corresponde', (1, 1), (4, 4), None, None)
        try:
            recusar()
        except CitacaoRecusada as exc:
            frase = str(exc)
        with mock.patch.object(fluxo_codex, 'conferir_evidencia', recusar):
            inicio = time.perf_counter()
            texto = self.fluxo._recusa_das_citacoes(data, None)
            self.assertLess(time.perf_counter() - inicio, FOLGA)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)
        self.assertTrue(linhas[0].startswith('Citação recusada em 32000 evidência(s) desta entrega; nada foi publicado.'))
        self.assertEqual(linhas[1], f'- A001 (item 1 de achados), evidência 1: {frase}')
        self.assertEqual(linhas[-1], f'E mais {32000 - (len(linhas) - 2)} evidência(s) com a citação recusada.')

    def test_na_revisao_os_campos_falam_antes_do_reabrir(self):
        # R2 of the Agulha on 12301b44: nothing held the order, and with it swapped every test passed. The delivery's
        # own fields first, with no source reopened in the stage: an item's motivo empty, then a new evidence's contexto.
        recusa = self.excecao_ao_revisar(campos={1: {'motivo': ''}})
        self.assertNotIsInstance(recusa, RecusaDoReabrir)
        self.assertEqual(str(recusa), f'A revisão de A001: o campo motivo está vazio. {ESCREVA_SEM_EXEMPLO}')
        recusa = self.excecao_ao_revisar(adicionais=[[], [self.visual()]])
        self.assertNotIsInstance(recusa, RecusaDoReabrir)
        self.assertEqual(str(recusa), f'A evidência adicional 1 da revisão de A002: o campo contexto está vazio. {ESCREVA}')
        # Written, the same review meets the reopen's refusal: no source was reopened.
        self.assertIsInstance(self.excecao_ao_revisar(adicionais=[[], [self.imagem()]]), RecusaDoReabrir)

    def test_muitos_achados_sem_reabrir_cabem_no_limite_da_recusa(self):
        texto = self.reabrir(achados=60)
        linhas = texto.splitlines()
        self.assertLessEqual(len(texto), 3800)  # registros_achados.LIMITE_DA_RECUSA, as the citations'
        self.assertTrue(linhas[0].startswith('Reabra nesta etapa todas as fontes vinculadas aos 60 achados abaixo antes de '
                                             'revisar;'))
        self.assertEqual(linhas[-1], f'E mais {60 - (len(linhas) - 2)} achado(s) com fontes a reabrir.')


if __name__ == '__main__':
    unittest.main()
