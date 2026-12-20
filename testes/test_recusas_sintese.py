"""As recusas da síntese dizem o que falhou e o que valeria, e saem juntas.

Na prova paga, a publicação da síntese foi recusada de 4 a 5 vezes por rodada com "Referência do briefing sem destino
correspondente.", sem dizer qual referência nem quais valiam: cada recusa é uma chamada inteira com o contexto todo. A
recusa agora nomeia todas as marcas, o motivo de cada uma e as que valem; o mesmo para as recusas vizinhas que o modelo
pode corrigir. Só IDs, versões e nomes de destino: nada de caminho interno nem de texto de documento.

Agente sintético e provedor simulado; sem rede e sem modelo.
"""
import json
import re
import time
import unittest
from unittest import mock

import test_codex_integracao as fixture
import test_fluxo_codex as fluxo
import test_fora_do_briefing as fora
from agente_fluxo_fixture import decisao_da_rodada
from comum import sha256
from fixture_achados import Ambiente
import conferencia_briefing
import inferencia_api
import registros_achados
from registros_achados import (ENCOLHE_PRIMEIRO, ENCOLHE_POR_ULTIMO, LIMITE_DA_RECUSA, LIMITE_NA_RECUSA, Falta, falta, juntar,
                               publicar, validar)

INDEVIDOS = ('saidas', 'execucoes', '.md', 'A fonte declara', 'A fonte sintética')


class MensagensDoValidadorTest(unittest.TestCase):
    """O validador da publicação (o mesmo do agente de chat) sobre uma síntese montada à mão."""

    def setUp(self):
        self.fx = Ambiente()
        self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root
        inicial = self.fx.dados()
        primeira = publicar(self.root, 'alpha', 'R001', inicial)
        self.anterior = inicial
        self.dados = self.fx.sucessora(inicial, primeira, 'r2')
        self.fx.revisar(self.dados)
        self.fx.briefing(self.dados)

    def texto(self, conteudo):
        artefato = next(a for a in self.dados['artefatos'] if a['tipo'] == 'briefing')
        caminho = self.fx.run() / artefato['arquivo']
        caminho.write_text(conteudo, encoding='utf-8')
        artefato['sha256'] = sha256(caminho)

    def recusa(self):
        with self.assertRaises(ValueError) as erro:
            validar(self.root, 'alpha', 'R001', self.dados, self.anterior)
        mensagem = str(erro.exception)
        for trecho in INDEVIDOS:
            self.assertNotIn(trecho, mensagem)
        return mensagem

    def test_a_sintese_de_partida_e_aceita(self):
        self.assertEqual(validar(self.root, 'alpha', 'R001', self.dados, self.anterior)['estado'], 'valido')

    def test_todas_as_marcas_sem_destino_com_o_motivo_e_as_que_valem(self):
        self.dados['destinos'].append({'achado_id': 'A002', 'versao': 1, 'destino': 'pendencia', 'motivo': 'Sem suporte.',
                                       'briefing': None, 'revisao_suporte': None})
        self.texto('[A001@v2] valor. [A001@v1] antigo. [A002@v1] pendente. [A999@v1] inventado. [A001@v1] de novo.\n')
        mensagem = self.recusa()
        self.assertIn('Referência do briefing sem destino correspondente.', mensagem)
        self.assertIn('[A001@v1] (o destino incluido de A001 é o da v2: escreva [A001@v2])', mensagem)
        self.assertIn('[A002@v1] (A002 está como pendencia)', mensagem)
        self.assertIn('[A999@v1] (A999 não é achado deste conjunto)', mensagem)
        self.assertIn('Marcas que valem (destino incluido neste briefing): [A001@v2].', mensagem)
        self.assertEqual(mensagem.count('[A001@v1] ('), 1)  # a repeated mark is named once
        self.assertNotIn('ID/versão ausente', mensagem)

    def test_incluido_sem_a_marca_e_marca_errada_saem_na_mesma_recusa(self):
        self.texto('[A001@v1, A001@v2] valor.\n[A001@v1] antigo.\n')
        mensagem = self.recusa()
        self.assertIn('ID/versão ausente do briefing: o texto não traz a marca de achado com destino incluido: [A001@v2].', mensagem)
        self.assertIn('uma por colchete', mensagem)
        self.assertIn('[A001@v1] (o destino incluido de A001', mensagem)

    def test_a_lista_longa_e_cortada_e_contada(self):
        self.texto('[A001@v2] valor.\n' + ' '.join(f'[A{n:03}@v1]' for n in range(100, 100 + LIMITE_NA_RECUSA + 5)))
        mensagem = self.recusa()
        self.assertEqual(len(re.findall(r'\[A1\d\d@v1\] \(', mensagem)), LIMITE_NA_RECUSA)
        self.assertIn(' e mais 5.', mensagem)

    def test_marca_com_numero_longo_demais_e_contada_sem_ser_nomeada_e_sem_erro_do_python(self):
        """N2 e N3 da Coruja no 507c8d7: marca copiada de documento hostil, com milhares de algarismos. Nomeada, ela sozinha não
        cabia na recusa, que dizia só "E mais 1 falha(s)"; com mais de 4300 algarismos na versão, a recusa era o erro do int() do
        Python, em inglês. Agora, com mais de 9 algarismos no ID ou na versão, não é marca: a recusa a conta e pede que saia."""
        for longa in ('[A' + '1' * 5000 + '@v1]', '[A001@v' + '1' * 5000 + ']', '[A' + '1' * 10 + '@v1]', '[A001@v' + '1' * 10 + ']'):
            with self.subTest(algarismos=len(longa) - 7):
                self.texto(f'[A001@v2] valor. {longa} copiado do documento.\n')
                mensagem = self.recusa()
                self.assertIn('Marca com número longo demais: o texto tem 1 marca(s) com mais de 9 algarismos no ID ou na versão',
                              mensagem)
                self.assertIn('a marca de um achado tem a forma [A001@v1].', mensagem)
                for indevido in ('E mais', 'digits', '1' * 10, 'Referência do briefing sem destino'):
                    self.assertNotIn(indevido, mensagem)
        # Até 9 algarismos segue marca, e a de achado que não existe é nomeada como antes.
        self.texto('[A001@v2] valor. [A123456789@v1] inventado. [A001@v123456789] outra versão.\n')
        mensagem = self.recusa()
        self.assertIn('[A123456789@v1] (A123456789 não é achado deste conjunto)', mensagem)
        self.assertIn('[A001@v123456789] (o destino incluido de A001 é o da v2: escreva [A001@v2])', mensagem)
        self.assertNotIn('longo demais', mensagem)

    def test_destino_orfao_diz_qual_e_as_versoes_atuais(self):
        self.dados['destinos'].append({'achado_id': 'A001', 'versao': 7, 'destino': 'pendencia', 'motivo': 'x',
                                       'briefing': None, 'revisao_suporte': None})
        self.assertIn('Destino editorial órfão: A001 v7 não é achado e versão deste conjunto. '
                      'Achados e versões atuais: A001 v2, A002 v1.', self.recusa())

    def test_inclusao_sem_suporte_diz_qual_o_motivo_e_quem_pode(self):
        self.dados['destinos'][-1]['revisao_suporte'] = 1  # the review of v1, 'parcial'
        mensagem = self.recusa()
        self.assertIn('Inclusão exige redação sustentada e briefing identificado: A001 v2 '
                      '(revisao_suporte não aponta uma revisão sustentado dessa versão).', mensagem)
        self.assertIn('Achados cuja versão atual tem a última revisão sustentado: A001 v2.', mensagem)
        self.assertNotIn('Tire do texto', mensagem)  # R2 of the Coruja on 6c872e4: the destination fixes it, the mark stays
        self.dados['destinos'][-1]['revisao_suporte'] = 2
        self.dados['revisoes_assistidas'].pop()
        mensagem = self.recusa()
        self.assertIn('A001 v2 (a última revisão dessa versão não é sustentado)', mensagem)
        self.assertIn('última revisão sustentado: nenhum.', mensagem)
        # No fix of the destination includes A001 v2 now: the mark leaves the text (R2 of the Coruja on 6c872e4).
        self.assertIn('Tire do texto a marca de inclusão que esta resposta recusa: [A001@v2].', mensagem)

    def test_suporte_que_mudou_diz_qual(self):
        self.dados['revisoes_assistidas'].append({**self.dados['revisoes_assistidas'][-1], 'suporte': 'parcial'})
        mensagem = self.recusa()
        self.assertIn('Suporte mudou: acrescentar retirada/substituição do destino antes de publicar: A001 v2 não tem mais', mensagem)
        self.assertNotIn('Tire do texto', mensagem)  # a withdrawal appended fixes it: the briefing already written keeps its mark

    def test_fora_da_lista_diz_todos(self):
        self.dados['destinos'][-1]['destino'] = 'fora_do_briefing'
        self.texto('Texto principal sem marca.\n\nOutros achados sustentados\n- nada\n')
        self.assertIn('Achado fora do briefing ausente da lista "Outros achados sustentados" do briefing: falta escrever na '
                      'lista, por extenso, A001 v2.', self.recusa())

    # R2 of the Coruja on 5481b2a: a destination that the same answer refuses is not a mark that counts.
    def destino(self, achado, versao, revisao):
        briefing = next(a for a in self.dados['artefatos'] if a['tipo'] == 'briefing')['arquivo']
        self.dados['destinos'].append({'achado_id': achado, 'versao': versao, 'destino': 'incluido', 'motivo': 'x',
                                       'briefing': briefing, 'revisao_suporte': revisao})

    def test_o_destino_orfao_nao_entra_nas_marcas_que_valem_nem_e_pedido(self):
        self.destino('A001', 7, 2)
        self.texto('[A001@v2] valor. [A999@v1] inventado.\n')
        mensagem = self.recusa()
        self.assertIn('Destino editorial órfão: A001 v7 não é achado e versão deste conjunto.', mensagem)
        self.assertIn('Marcas do texto sem destino incluido para este briefing: [A999@v1] (A999 não é achado deste conjunto). '
                      'Marcas que valem (destino incluido neste briefing): [A001@v2].', mensagem)
        self.assertNotIn('[A001@v7]', mensagem)  # before: listed as valid, and asked for as missing
        self.assertNotIn('ID/versão ausente', mensagem)

    def test_a_inclusao_recusada_nao_vale_e_sua_marca_nao_e_recusada_duas_vezes(self):
        self.destino('A002', 1, 1)  # the review at 1 is of A001 v1, and A002 v1 has none 'sustentado'
        self.texto('[A001@v2] valor. [A002@v1] pendente. [A002@v9] errado. [A999@v1] inventado.\n')
        mensagem = self.recusa()
        self.assertIn('Inclusão exige redação sustentada e briefing identificado: A002 v1 (a última revisão dessa versão '
                      'não é sustentado).', mensagem)
        self.assertIn('Marcas que valem (destino incluido neste briefing): [A001@v2].', mensagem)
        self.assertIn('[A002@v9] (a inclusão de A002 v1 é recusada nesta resposta)', mensagem)  # before: "escreva [A002@v1]"
        self.assertNotIn('[A002@v1] (', mensagem)
        # R2 of the Coruja on 6c872e4: the first refusal says that the mark leaves the text with the fix of the destination.
        self.assertIn('Tire do texto a marca de inclusão que esta resposta recusa: [A002@v1].', mensagem)
        self.texto('[A001@v2] valor.\n')
        mensagem = self.recusa()
        self.assertNotIn('ID/versão ausente', mensagem)  # the mark of the refused inclusion is not asked for
        self.assertNotIn('Tire do texto', mensagem)  # and, once out of the text, not named


class CorteDaRecusaTest(unittest.TestCase):
    """R1 da Coruja no 5481b2a: o erro da ferramenta chega ao modelo cortado em 4000 caracteres (inferencia_api.seguro), no
    meio da frase e sem aviso. A recusa cabe antes disso: cada parte inteira, as listas mais curtas com o resto contado; a
    conferência do briefing sempre aparece."""
    IDS = [f'A{n:03} v1' for n in range(100, 160)]

    def partes(self, ids=IDS):
        return [falta(lambda a: f'Primeira falta: {a}. Fim da primeira.', ids),
                falta(lambda a, b: f'Segunda falta: {a}. Valem: {b}. Fim da segunda.', ids, ids[:3]),
                Falta(lambda n: f'Conferência: {n} motivo(s).' + ' Motivo longo da conferência.' * n, 6, fixa=True),
                'Sem achados incluídos, declare explicitamente a insuficiência do suporte.']

    def nomeados_e_resto(self, trecho):
        resto = re.search(r' e mais (\d+)$', trecho)
        return len(re.findall(r'A\d{3} v1', trecho[:resto.start()] if resto else trecho)) + (int(resto[1]) if resto else 0)

    def test_o_limite_fica_abaixo_do_corte_do_seguro(self):
        self.assertLess(LIMITE_DA_RECUSA, len(inferencia_api.seguro('x' * 10000)))

    def test_o_que_cabe_sai_como_antes(self):
        partes = self.partes(self.IDS[:5])
        self.assertEqual(juntar(partes), ' '.join(partes))
        self.assertEqual(partes[0], 'Primeira falta: A100 v1, A101 v1, A102 v1, A103 v1, A104 v1. Fim da primeira.')

    def test_o_que_nao_cabe_nomeia_menos_e_conta_o_resto_sem_cortar_parte_nenhuma(self):
        for limite in (300, 450, 700, 1000):
            with self.subTest(limite=limite):
                mensagem = juntar(self.partes(), limite)
                self.assertLessEqual(len(mensagem), limite)
                for fim in ('Fim da primeira.', 'Fim da segunda.', 'Motivo longo da conferência.',
                            'insuficiência do suporte.'):
                    self.assertIn(fim, mensagem)
                self.assertEqual(self.nomeados_e_resto(re.search(r'Primeira falta: (.*?)\. Fim', mensagem)[1]), 60)
                self.assertEqual(self.nomeados_e_resto(re.search(r'Segunda falta: (.*?)\. Valem', mensagem)[1]), 60)
                self.assertIn(' e mais ', mensagem)

    def test_cabe_no_que_o_modelo_le_depois_do_que_o_seguro_reescreve(self):
        """N1 da Coruja no 6c872e4: ``seguro`` troca três asteriscos (negrito-itálico de Markdown) por '[credencial
        omitida]', mais longo. A recusa cabe no que o modelo lê, depois dessa troca."""
        mensagem = juntar([falta(lambda a: f'Frases: {a}.', [f'***frase*** {n}' for n in range(60)])], 600)
        self.assertGreater(len(inferencia_api.seguro(mensagem)), len(mensagem))
        self.assertLessEqual(len(inferencia_api.seguro(mensagem)), 600)

    def test_itens_curtos_tambem_encurtam(self):
        # Naming one item fewer adds " e mais 1", longer than a short ID: the list goes on to name fewer still.
        parte = falta(lambda a: f'Lista: {a}.', ['A1', 'A2', 'A3', 'A4'])
        self.assertEqual(parte.encurtada(), 'Lista: A1 e mais 3.')
        self.assertIsNone(falta(lambda a: f'Lista: {a}.', ['A1', 'A2']).encurtada())

    def test_sem_espaco_nem_com_um_item_por_lista_saem_as_ultimas_contadas_e_a_conferencia_fica(self):
        mensagem = juntar(self.partes(), 150)
        self.assertLessEqual(len(mensagem), 150)
        self.assertIn('Conferência: 1 motivo(s). Motivo longo da conferência.', mensagem)
        self.assertIn('E mais 3 falha(s) que não couberam nesta resposta; corrija estas e envie de novo.', mensagem)
        self.assertNotIn('Primeira falta', mensagem)

    def test_a_conferencia_nomeia_menos_frases_e_conta_o_resto(self):
        recusas = {'recusas': [{'frase': f'Frase {n}.', 'motivo': 'sem achado.'} for n in range(1, 9)]}
        texto = conferencia_briefing.mensagem(recusas, 2)
        self.assertIn('2) "Frase 2.": sem achado.', texto)
        self.assertNotIn('Frase 3.', texto)
        self.assertTrue(texto.endswith('... e mais 6 frase(s) com o mesmo problema.'))
        self.assertEqual(conferencia_briefing.mensagem(recusas),
                         conferencia_briefing.mensagem(recusas, conferencia_briefing.LIMITE_MOTIVOS))

    def test_encolhem_primeiro_as_listas_que_o_modelo_conserta_sem_elas_e_a_conferencia_por_ultimo(self):
        """R1 da Coruja no 6c872e4: a regra era «a parte mais longa nomeia menos», e a conferência costuma ser a mais longa.
        Agora a lista que o modelo conserta sem ela (marcas sem destino, referências sem leitura) nomeia menos antes das
        outras, e a conferência só nomeia menos frases quando nenhuma outra lista pode encurtar."""
        def partes():
            return [falta(lambda a: f'Destinos: {a}. Fim dos destinos.', self.IDS),
                    falta(lambda a: f'Marcas sem destino: {a}. Fim das marcas.', self.IDS, vezes=(ENCOLHE_PRIMEIRO,)),
                    Falta(lambda n: f'Conferência: {n} motivo(s).' + ' Motivo longo da conferência.' * n, 6, fixa=True,
                          vezes=(ENCOLHE_POR_ULTIMO,))]

        def no_minimo(parte):
            while parte.encurtada() is not None:
                parte = parte.encurtada()
            return parte
        destinos, marcas, conferencia = partes()
        # Room for the marks naming one item: only they name fewer.
        cabe = ' '.join((destinos, no_minimo(marcas), conferencia))
        self.assertEqual(juntar(partes(), len(cabe)), cabe)
        # Room for both lists naming one item: the check still names its six sentences.
        piso = ' '.join((no_minimo(destinos), no_minimo(marcas), conferencia))
        self.assertEqual(juntar(partes(), len(piso)), piso)
        self.assertIn('Destinos: A100 v1 e mais 59.', piso)
        # Only below that the check names fewer sentences, and it stays in the refusal.
        mensagem = juntar(partes(), len(piso) - 1)
        self.assertLessEqual(len(mensagem), len(piso) - 1)
        self.assertIn('Conferência: 5 motivo(s).', mensagem)

    def test_o_seguro_so_le_o_que_cabe_no_corte_e_a_recusa_com_itens_longos_sai_rapida(self):
        """B1 da Coruja no 507c8d7: o seguro é quadrático numa sequência sem espaço, e a recusa o chamava sobre o texto inteiro a
        cada lista encurtada: com marcas de milhares de algarismos, a recusa passou de 0,3 s a 43,6 s, e os outros fios do
        servidor paravam até 13 s. Acima do corte do seguro a recusa não cabe de todo jeito, e ele não é chamado."""
        self.assertEqual(len(inferencia_api.seguro('x' * 10000)), registros_achados.CORTE_DO_SEGURO)
        lidos, original = [], inferencia_api.seguro

        def seguro(valor):
            lidos.append(len(valor))
            return original(valor)
        itens = [f'A{n:03}' + '7' * 3000 for n in range(100, 110)]  # dez itens de 3 mil caracteres sem espaço
        with mock.patch.object(inferencia_api, 'seguro', seguro):
            inicio = time.perf_counter()
            mensagem = juntar([falta(lambda a: f'Falta de itens longos: {a}.', itens), 'Outra falta, curta.'])
            gasto = time.perf_counter() - inicio
        self.assertTrue(lidos)
        self.assertLessEqual(max(lidos), registros_achados.CORTE_DO_SEGURO)
        self.assertLessEqual(len(mensagem), LIMITE_DA_RECUSA)
        self.assertIn(' e mais 9. Outra falta, curta.', mensagem)
        self.assertLess(gasto, 10)  # folgado: sem o corte, cada chamada leria 30 mil caracteres

    def test_a_conferencia_le_as_marcas_com_o_mesmo_limite_de_algarismos(self):
        """N3 da Coruja no 507c8d7 também na conferência do briefing, que lê as marcas e as citações por extenso da lista
        "Outros achados sustentados" com int(): o mesmo limite de 9 algarismos, e o número mais longo não é lido."""
        self.assertEqual(conferencia_briefing._RE_MARCA.pattern, registros_achados._MARCA.pattern)
        self.assertEqual(registros_achados.ALGARISMOS_DA_MARCA, 9)
        texto = f'[A001@v{"7" * 5000}] A001 v{"8" * 5000} [A{"6" * 10}@v1] [A002@v3] A003 v4 [A123456789@v123456789]'
        self.assertEqual(conferencia_briefing._citacoes(texto, True)[0],
                         {('A002', 3), ('A003', 4), ('A123456789', 123456789)})


    def test_os_destinos_sem_motivo_sao_uma_parte_que_encolhe_com_o_resto_contado(self):
        # The Maestro's decision (b), 19/12/2026: each destination by its finding, and what to write, in one part.
        from fluxo_codex import falta_dos_campos, frase_dos_campos
        parte = falta_dos_campos([frase_dos_campos(f'O destino de A{n:03}', [('motivo', 'vazio')]) for n in range(1, 31)])
        self.assertEqual(parte.count('O destino de'), 30)
        self.assertNotIn('E mais', parte)
        mensagem = juntar([parte], limite=600)
        self.assertLessEqual(len(mensagem), 600)
        mostrados = mensagem.count('O destino de')
        self.assertGreater(mostrados, 1)
        self.assertTrue(mensagem.startswith('O destino de A001: o campo motivo está vazio. O destino de A002: '), mensagem)
        self.assertTrue(mensagem.endswith(f'E mais {30 - mostrados} ponto(s) com campos a preencher. Escreva em cada campo '
                                          'nomeado o que o formato pede; se não houver o que dizer, escreva o porquê.'),
                        mensagem)


class RecusaDaSinteseNoFluxoTest(unittest.TestCase):
    """O que o modelo recebe ao guardar a síntese na Mesa, e se só com a recusa dá para corrigir na chamada seguinte."""

    start = fixture.CodexIntegrationTest.start
    setUp = fluxo.FluxoAutomaticoTest.setUp
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n) for n in
                                             ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia, ate_a_sintese = fora.ForaDoBriefingTest.evidencia, fora.ForaDoBriefingTest.ate_a_sintese

    def entrega(self, texto, *destinos):
        return json.dumps({'texto': texto, 'destinos': [{'achado_id': a, 'destino': d, 'motivo': 'Sintético.'} for a, d in destinos],
                           **decisao_da_rodada(self.ctx_atual()['meta'].get('instrucoes'))}, ensure_ascii=False)

    def ctx_atual(self):
        return self.manager.contexts[self.identifier]

    def pelo_modelo(self, entrega):
        """The call as the agent's server makes it: the answer is the tool result the model reads."""
        antes = len(self.manager.rpc.sent)
        self.manager._request(self.identifier, {'id': 'sintese-sintetica', 'method': 'item/tool/call', 'params': {
            'tool': 'consultar_acervo', 'arguments': {'acao': 'guardar', 'etapa': 'sintese', 'texto': entrega}}})
        resposta = self.manager.rpc.sent[antes:][-1]['result']
        return resposta['success'], resposta['contentItems'][0]['text']

    def test_uma_recusa_traz_tudo_e_basta_para_a_chamada_seguinte_publicar(self):
        self.ate_a_sintese(suporte_a002='parcial')
        pipeline = self.ctx_atual()['pipeline']
        inventada = 'f' * 64
        errada = ('Resposta sintética.\n[A001@v9] A fonte sintética declara valor 123.\n'
                  f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{inventada}]\n'
                  'O repasse foi de 900 mil.\n')
        destinos = (('A001', 'incluido'), ('A002', 'pendencia'))
        aceito, mensagem = self.pelo_modelo(self.entrega(errada, *destinos))
        self.assertFalse(aceito)
        for trecho in (f'referência sem leitura registrada nesta rodada: [fonte:{inventada[:16]}...]',
                       'Incluído sem citação de sua evidência de suporte na síntese: A001 v1 (evidências de suporte: E001)',
                       'a marca de achado com destino incluido: [A001@v1].',
                       '[A001@v9] (o destino incluido de A001 é o da v1: escreva [A001@v1])',
                       '[A002@v1] (A002 está como pendencia)',
                       'Marcas que valem (destino incluido neste briefing): [A001@v1].',
                       'Conferência do briefing contra os achados', '"900 mil"'):
            self.assertIn(trecho, mensagem)
        self.assertEqual(mensagem.count(f'[fonte:{inventada[:16]}...]'), 1)  # named once, not again by the briefing check
        for trecho in ('saidas/', 'execucoes', str(self.root)):
            self.assertNotIn(trecho, mensagem)
        self.assertEqual(sorted(p.name for p in (self.ctx_atual()['run'] / 'saidas/achados/revisoes').iterdir()),
                         ['r1_busca', 'r2_revisao'])
        # The correction uses only what the message says (the mark to write, the evidence to cite, what to drop).
        escrever = re.search(r'escreva (\[A001@v\d+\])', mensagem)[1]
        evidencia = re.search(r'A001 v1 \(evidências de suporte: (E\d{3})', mensagem)[1]
        certa = (f'Resposta sintética.\n{escrever} A fonte sintética declara valor 123. [fonte:{pipeline.evidence_refs[evidencia]}]\n'
                 # The pending finding is cited by its source alone, as the refusal says.
                 f'Fica pendente a marcação de script. [fonte:{pipeline.evidence_refs["E002"]}]\n')
        aceito, resposta = self.pelo_modelo(self.entrega(certa, *destinos))
        self.assertTrue(aceito, resposta)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_todos_os_achados_com_o_mesmo_erro_saem_numa_recusa_so(self):
        self.ate_a_sintese()
        ref = self.refs['hit']['referencia']
        texto = (f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
                 f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{ref}]\n')
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'fora_do_briefing'), ('A002', 'fora_do_briefing')))
        self.assertFalse(aceito)
        self.assertIn('A001 v1, A002 v1 está fora do briefing: liste sem a marca [A001@v1], [A002@v1]', mensagem)
        self.assertIn('A001 v1, A002 v1 está fora do briefing: depois do texto principal, abra a seção', mensagem)
        self.assertIn('Marcas que valem (destino incluido neste briefing): nenhum.', mensagem)
        aceito, mensagem = self.pelo_modelo(self.entrega(
            'Resposta sintética.\n\n## Outros achados sustentados\n- nada por extenso\n',
            ('A001', 'fora_do_briefing'), ('A002', 'fora_do_briefing')))
        self.assertFalse(aceito)
        self.assertIn('pelo ID e versão por extenso: A001 v1, A002 v1.', mensagem)
        self.assertIn('sem a citação [fonte:...] da sua evidência de suporte na seção "Outros achados sustentados": '
                      'A001 v1 (evidências de suporte: E001), A002 v1 (evidências de suporte: E002).', mensagem)
        self.manager.cancelar(self.identifier)
        self.terminal()

    def test_o_nao_sustentado_diz_qual_e_quem_pode_e_o_destino_que_falta_diz_os_achados(self):
        self.ate_a_sintese(suporte_a002='parcial')
        ref = self.refs['hit']['referencia']
        texto = (f'[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
                 f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{ref}]\n')
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido')))
        self.assertFalse(aceito)
        self.assertIn('Inclua exatamente um destino para cada achado: A001, A002.', mensagem)
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido'), ('A002', 'incluido')))
        self.assertFalse(aceito)
        self.assertIn('A síntese só pode incluir a redação com última revisão sustentado (também na lista fora do briefing): '
                      'A002 v1 (parcial, destino incluido). Achados cuja versão atual tem a última revisão sustentado: A001 v1;',
                      mensagem)
        self.assertNotIn('Referência do briefing', mensagem)  # the mark of a destination already refused is not refused twice
        self.manager.cancelar(self.identifier)
        self.terminal()

    def test_o_motivo_sem_texto_do_destino_diz_qual_destino_e_sai_com_as_outras_recusas(self):
        # The Maestro's decision (b), 19/12/2026: the destination's motivo as the evidences' text fields, named by its
        # finding, one part of the same refusal as the synthesis's others; never «Motivo do destino: informe texto».
        self.ate_a_sintese()
        certa = fora.ForaDoBriefingTest.briefing(self)  # A001 incluido; A002 fora_do_briefing, in its list
        a001, a002 = certa['destinos']
        sem_motivo = {chave: valor for chave, valor in a002.items() if chave != 'motivo'}
        errada = {**certa, 'texto': certa['texto'].replace('[A001@v1]', '[A001@v9]'),
                  'destinos': [{**a001, 'motivo': ' '}, sem_motivo]}
        aceito, mensagem = self.pelo_modelo(json.dumps(errada, ensure_ascii=False))
        self.assertFalse(aceito)
        self.assertIn('O destino de A001: o campo motivo está vazio. O destino de A002 não traz o campo obrigatório motivo. '
                      'Escreva em cada campo nomeado o que o formato pede; se não houver o que dizer, escreva o porquê.',
                      mensagem)
        self.assertIn('[A001@v9] (o destino incluido de A001 é o da v1: escreva [A001@v1])', mensagem)  # with the others
        self.assertNotRegex(mensagem, r'informe|Motivo do destino')
        aceito, mensagem = self.pelo_modelo(json.dumps({**certa, 'destinos': [{**a001, 'motivo': 7}, a002]}))
        self.assertFalse(aceito)
        self.assertIn('O destino de A001: o campo motivo não é uma string. Escreva', mensagem)
        self.assertNotIn('A002', mensagem)
        # Fixed as the refusal says, it publishes.
        aceito, resposta = self.pelo_modelo(json.dumps(certa, ensure_ascii=False))
        self.assertTrue(aceito, resposta)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_destino_que_nao_e_objeto_ou_sem_id_em_texto_e_recusado_pelo_item(self):
        # As achados' (b0f96c09): an item of destinos that is not an object, or whose achado_id is not text, gave the
        # model the text of an AttributeError or of a TypeError. Its items, every one at once; never the value (P56).
        self.ate_a_sintese()
        certa = fora.ForaDoBriefingTest.briefing(self)
        a001, a002 = certa['destinos']
        aceito, mensagem = self.pelo_modelo(json.dumps({**certa, 'destinos': ['A001 incluido', a002]}, ensure_ascii=False))
        self.assertFalse(aceito)
        self.assertIn('Item 1 de destinos: cada destino é um objeto com achado_id, destino e motivo.', mensagem)
        aceito, mensagem = self.pelo_modelo(json.dumps({**certa, 'destinos': [{**a001, 'achado_id': ['A001']},
                                                                              {**a002, 'achado_id': 7}]}))
        self.assertFalse(aceito)
        self.assertIn('Itens 1 e 2 de destinos: achado_id é o id de um achado deste conjunto, como A001.', mensagem)
        aceito, mensagem = self.pelo_modelo(json.dumps({**certa, 'destinos': [a001, {**a002, 'achado_id': None}]}))
        self.assertIn('Item 2 de destinos: achado_id é o id de um achado deste conjunto, como A001.', mensagem)
        self.assertNotRegex(mensagem, r'attribute|unhashable|A001 incluido')
        aceito, resposta = self.pelo_modelo(json.dumps(certa, ensure_ascii=False))
        self.assertTrue(aceito, resposta)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def falhas_registradas(self):
        pasta = self.ctx_atual()['run'] / 'saidas/achados/operacoes'
        recibos = [json.loads(p.read_text(encoding='utf-8')) for p in pasta.glob('*.json')] if pasta.is_dir() else []
        return [r for r in recibos if r.get('estado') == 'falha']

    def test_a_marca_errada_deixa_o_recibo_de_falha_como_quando_publicar_a_recusava(self):
        # R3 of the Coruja on 5481b2a: who counts the refusals by the receipts must not count fewer.
        self.ate_a_sintese()
        pipeline, ref = self.ctx_atual()['pipeline'], self.refs['hit']['referencia']
        antes = len(self.falhas_registradas())
        texto = f'Resposta sintética.\n[A001@v1] [A001@v9] A fonte sintética declara valor 123. [fonte:{ref}]\n'
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido'), ('A002', 'pendencia')))
        self.assertFalse(aceito)
        falhas = self.falhas_registradas()
        self.assertEqual(len(falhas), antes + 1)
        recibo = max(falhas, key=lambda r: r['em_utc'])
        self.assertEqual((recibo['operacao'], recibo['caso_id'], recibo['rodada']),
                         ('registrar', pipeline.meta['caso'], pipeline.meta['rodada']))
        self.assertTrue(recibo['erro'].startswith('Referência do briefing sem destino correspondente.'), recibo['erro'])
        self.assertIn('[A001@v9] (o destino incluido de A001 é o da v1: escreva [A001@v1])', recibo['erro'])
        # A refusal without a wrong mark never reached publicar: it leaves no receipt, as before.
        aceito, mensagem = self.pelo_modelo(self.entrega('Resposta sintética sem conclusão.\n', ('A001', 'pendencia'),
                                                         ('A002', 'pendencia')))
        self.assertFalse(aceito)
        self.assertIn('declare explicitamente a insuficiência do suporte', mensagem)
        self.assertEqual(len(self.falhas_registradas()), antes + 1)
        self.manager.cancelar(self.identifier)
        self.terminal()

    def test_a_recusa_que_nao_cabe_chega_inteira_com_a_conferencia_e_o_resto_contado(self):
        # R1 of the Coruja on 5481b2a, on what the model reads (after inferencia_api.seguro), with a smaller limit.
        self.ate_a_sintese()
        ref = self.refs['hit']['referencia']
        inventadas = [format(n, '016x') + 'a' * 48 for n in range(1, 41)]
        texto = (f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
                 + ' '.join(f'[A{n:03}@v1]' for n in range(100, 140)) + ' inventados.\n'
                 + ' '.join(f'[fonte:{r}]' for r in inventadas) + '\n'
                 'O repasse foi de 900 mil. O contrato foi de 1.234 reais. A obra custou 77 milhões. O prazo foi de 45 dias.\n')
        entrega = self.entrega(texto, ('A001', 'incluido'), ('A002', 'pendencia'))
        with mock.patch.object(registros_achados, 'LIMITE_DA_RECUSA', 1500):
            aceito, mensagem = self.pelo_modelo(entrega)
        self.assertFalse(aceito)
        self.assertLessEqual(len(mensagem), 1500)
        for inteira in ('Síntese contém referência sem leitura registrada nesta rodada: ',
                        'Use só as referências devolvidas pela ferramenta nesta rodada (referencias_por_evidencia).',
                        'Referência do briefing sem destino correspondente.', 'use só o [fonte:...] da evidência dele.',
                        'Conferência do briefing contra os achados'):
            self.assertIn(inteira, mensagem)
        for lista, total, item in ((r'sem destino incluido para este briefing: (.*?)\. Marcas que valem', 40, r'\[A1\d\d@v1\] \('),
                                   (r'sem leitura registrada nesta rodada: (.*?)\. Use só', 40, r'\[fonte:[0-9a-f]{16}\.\.\.\]')):
            trecho = re.search(lista, mensagem)[1]
            resto = re.search(r' e mais (\d+)$', trecho)
            self.assertIsNotNone(resto, trecho)
            self.assertEqual(len(re.findall(item, trecho)) + int(resto[1]), total, trecho)
        aceito, inteira = self.pelo_modelo(entrega)  # with the real limit the same refusal fits as it is
        self.assertFalse(aceito)
        self.assertGreater(len(inteira), 1500)
        self.assertLessEqual(len(inteira), LIMITE_DA_RECUSA)
        self.manager.cancelar(self.identifier)
        self.terminal()

    def recusa_longa(self, frases):
        """A recusa da sonda da Coruja no 6c872e4, tudo errado de uma vez: A001 incluído sem citação e sem marca, A002 incluído
        com revisão parcial, 40 marcas inventadas, 40 referências inventadas, a marca de outra versão e as ``frases``."""
        self.ate_a_sintese(suporte_a002='parcial')
        texto = ('Resposta sintética.\n[A001@v9] A fonte sintética declara valor 123.\n[A002@v9] outra versão.\n'
                 + ' '.join(f'[A{n:03}@v1]' for n in range(100, 140)) + ' inventados.\n'
                 + ' '.join(f'[fonte:{format(n, "016x") + "a" * 48}]' for n in range(1, 41)) + '\n' + '\n'.join(frases) + '\n')
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido'), ('A002', 'incluido')))
        self.assertFalse(aceito)
        self.manager.cancelar(self.identifier)
        self.terminal()
        return mensagem

    # The two lists the long refusal names fewer first (R1 of the Coruja on 6c872e4): what lists them, an item, how many.
    LISTAS_QUE_ENCOLHEM = ((r'sem destino incluido para este briefing: (.*?)\. Marcas que valem', r'\[A\d+@v\d+\] \(', 42),
                           (r'sem leitura registrada nesta rodada: (.*?)\. Use só', r'\[fonte:[0-9a-f]{16}\.\.\.\]', 40))

    def test_a_recusa_longa_com_negrito_italico_nas_frases_citadas_chega_inteira(self):
        """N1 da Coruja no 6c872e4, caso 5 da sonda dela: com a conferência nomeando mais frases, o ``***`` delas, que o
        ``seguro`` reescreve mais longo, levava a recusa ao corte de 4000 caracteres, no meio da conferência. Esta é também a
        recusa que passa do limite com folga (R1 da Coruja no 6c872e4): as duas listas nomeiam um item só antes de a
        conferência nomear menos frases, e ela ainda nomeia mais de duas."""
        mensagem = self.recusa_longa([f'O ***repasse*** do ***convênio*** sintético ***número*** {n} foi de ***{900 + n}*** mil '
                                      f'***reais*** ao ***município*** de ***Vila*** Sintética em ***{2000 + n}***.'
                                      for n in range(1, 11)])
        self.assertLessEqual(len(mensagem), LIMITE_DA_RECUSA)
        self.assertRegex(mensagem, r'\.\.\. e mais \d+ frase\(s\) com o mesmo problema\.$')
        for lista, item, total in self.LISTAS_QUE_ENCOLHEM:
            trecho = re.search(lista, mensagem)[1]
            self.assertEqual(len(re.findall(item, trecho)), 1, trecho)
            self.assertTrue(trecho.endswith(f' e mais {total - 1}'), trecho)
        conferencia = mensagem[mensagem.index('Conferência do briefing contra os achados'):]
        frases = len(re.findall(r'(?<![0-9])[0-9]+\) "', conferencia))
        self.assertGreater(frases, 2, conferencia)
        self.assertLess(frases, conferencia_briefing.LIMITE_MOTIVOS, conferencia)

    def test_a_recusa_longa_de_verdade_encolhe_marcas_e_referencias_antes_da_conferencia(self):
        """R1 da Coruja no 6c872e4, sobre a sonda dela, com o limite de verdade: tudo errado de uma vez. As marcas sem destino e
        as referências sem leitura nomeiam menos primeiro (o modelo as conserta sem a lista, porque a recusa diz quais valem);
        a conferência, por último. Antes, ela nomeava 2 frases de 11, e as duas listas, 19 e 20 itens. Desde a prevenção das
        recusas (V), o motivo da frase sem marca é mais curto, e esta recusa cabe com as listas encolhidas e a conferência
        inteira; a que passa do limite com folga, com as listas num item e a conferência cortada, é a do negrito e itálico."""
        mensagem = self.recusa_longa([f'O repasse do convênio sintético número {n} foi de {900 + n} mil reais ao município de '
                                      f'Vila Sintética no exercício de {2000 + n}, segundo a planilha inventada.' for n in range(1, 11)])
        self.assertLessEqual(len(mensagem), LIMITE_DA_RECUSA)
        for lista, item, total in self.LISTAS_QUE_ENCOLHEM:
            trecho = re.search(lista, mensagem)[1]
            nomeados = len(re.findall(item, trecho))
            self.assertLess(nomeados, LIMITE_NA_RECUSA, trecho)  # named fewer, while the check names all it can
            self.assertTrue(trecho.endswith(f' e mais {total - nomeados}'), trecho)
        for inteira in ('(referencias_por_evidencia).', 'use só o [fonte:...] da evidência dele.', 'aos outros dê pendencia ou retirado.'):
            self.assertIn(inteira, mensagem)
        conferencia = mensagem[mensagem.index('Conferência do briefing contra os achados'):]
        self.assertEqual(len(re.findall(r'(?<![0-9])[0-9]+\) "', conferencia)), conferencia_briefing.LIMITE_MOTIVOS, conferencia)
        self.assertRegex(conferencia, r'\.\.\. e mais \d+ frase\(s\) com o mesmo problema\.$')

    def test_a_inclusao_recusada_com_a_marca_no_texto_pede_na_primeira_recusa_que_a_marca_saia(self):
        """R2 da Coruja no 6c872e4, sobre a sonda dela: A002 com revisão parcial enviado como incluido, com a marca no texto. A
        primeira recusa já diz para tirar a marca, e quem faz só o que ela diz publica na chamada seguinte. Antes, trocado só
        o destino, a segunda recusava a marca, e só a terceira publicava."""
        self.ate_a_sintese(suporte_a002='parcial')
        ref = self.refs['hit']['referencia']
        texto = (f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
                 f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{ref}]\n')
        antes = len(self.falhas_registradas())
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido'), ('A002', 'incluido')))
        self.assertFalse(aceito)
        self.assertIn('A002 v1 (parcial, destino incluido)', mensagem)
        self.assertIn('Tire do texto a marca de inclusão que esta resposta recusa: [A002@v1].', mensagem)
        self.assertEqual(len(self.falhas_registradas()), antes)  # not a wrong mark: no receipt (R3 of the Coruja on 5481b2a)
        aceito, resposta = self.pelo_modelo(self.entrega(texto.replace('[A002@v1] ', ''), ('A001', 'incluido'), ('A002', 'pendencia')))
        self.assertTrue(aceito, resposta)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_marcas_com_milhares_de_algarismos_na_mesa_saem_rapido_contadas_e_em_portugues(self):
        """B1, N2 e N3 da Coruja no 507c8d7, pelo caminho do modelo na Mesa (com a conferência do briefing): dez marcas de 5 mil
        algarismos no ID e uma na versão, copiadas de documento hostil. A recusa as conta, sem nomeá-las nem cair no erro do
        Python, sai rápida e deixa o recibo de falha da marca errada (R3 da Coruja no 5481b2a). Quem as tira publica."""
        self.ate_a_sintese()
        ref = self.refs['hit']['referencia']
        certa = f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
        longas = ' '.join('[A' + str(d) * 5000 + '@v1]' for d in range(10)) + ' [A001@v' + '9' * 5000 + ']'
        destinos = (('A001', 'incluido'), ('A002', 'pendencia'))
        antes = len(self.falhas_registradas())
        inicio = time.perf_counter()
        aceito, mensagem = self.pelo_modelo(self.entrega(certa + f'Marcas {longas} copiadas.\n', *destinos))
        gasto = time.perf_counter() - inicio
        self.assertFalse(aceito)
        self.assertIn('Marca com número longo demais: o texto tem 11 marca(s) com mais de 9 algarismos', mensagem)
        self.assertLessEqual(len(mensagem), LIMITE_DA_RECUSA)
        for indevido in ('E mais', 'digits', 'Referência do briefing sem destino'):
            self.assertNotIn(indevido, mensagem)
        self.assertLess(gasto, 10)  # folgado: 43,6 s na sonda da Coruja
        self.assertEqual(len(self.falhas_registradas()), antes + 1)
        aceito, resposta = self.pelo_modelo(self.entrega(certa, *destinos))
        self.assertTrue(aceito, resposta)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))


if __name__ == '__main__':
    unittest.main()
