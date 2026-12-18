"""O relógio da etapa (T1 e T2, aprovados pelo Maestro em 18/12/2026).

Até então os 10 minutos contavam do início do turno e cobriam todas as chamadas, ferramentas e recusas dele: uma revisão
que reescrevia a entrega inteira a cada recusa esgotava o prazo com todas as chamadas respondendo, e a pergunta inteira
acabava. T1: o turno acaba depois de PRAZO_ETAPA segundos sem atividade (aviso do provedor ou fim de ferramenta), ou de
PRAZO_ETAPA_TOTAL segundos com atividade ou não. T2: a primeira tentativa que fica PRAZO_ETAPA em silêncio dá lugar à
segunda, que lê por quê e a última recusa. O teto encerra a pergunta já na primeira (R1 da Coruja no 3e2c383a: um turno
que responde por 30 minutos é laço de recusas, e a segunda tentativa dobraria o custo), e a segunda que passa do tempo
também a encerra, como antes. Provedor simulado (test_codex_integracao),
prazos de frações de segundo, dados sintéticos.
"""
import time
import unittest
from unittest.mock import patch

import test_codex_integracao as integracao  # module import: its TestCase is not re-collected here
from agente_fluxo_fixture import aguardar_fim, entrega, esperar
import codex_apuracao
from codex_apuracao import ACTIVE, ENTREGUE_COM_O_QUE_LEU, TEMPO_DA_TENTATIVA, TEMPO_ESGOTADO, tempo_excedido


class TempoExcedidoTest(unittest.TestCase):
    def test_conta_da_ultima_atividade_com_teto_por_turno(self):
        with patch.object(codex_apuracao, 'PRAZO_ETAPA', 600), patch.object(codex_apuracao, 'PRAZO_ETAPA_TOTAL', 1800):
            self.assertIsNone(tempo_excedido(0, None, 599))
            self.assertEqual(tempo_excedido(0, None, 600), 'parado')
            self.assertIsNone(tempo_excedido(0, 500, 1099))  # 599 s since the last activity
            self.assertEqual(tempo_excedido(0, 500, 1100), 'parado')
            self.assertEqual(tempo_excedido(0, 1799, 1800), 'total')  # the cap, whatever the activity
            self.assertIsNone(tempo_excedido(100, 50, 699))  # an activity before the turn's start counts as the start

    def test_textos_dizem_os_prazos_de_producao(self):
        self.assertEqual((codex_apuracao.PRAZO_ETAPA, codex_apuracao.PRAZO_ETAPA_TOTAL), (600, 1800))
        self.assertIn('10 minutos', TEMPO_ESGOTADO['parado'])
        self.assertIn('30 minutos', TEMPO_ESGOTADO['total'])
        self.assertIn('10 minutos', TEMPO_DA_TENTATIVA)  # only the silence gives a second attempt (R1)


class TempoDaEtapaTest(unittest.TestCase):
    start = integracao.CodexIntegrationTest.start

    def setUp(self):
        integracao.CodexIntegrationTest.setUp(self)
        self.refs, self.numero = {}, 0

    def tool(self, identifier, args):
        return self.manager.ferramenta(identifier, args)[0]

    def chamar(self, args):
        """A tool call as the provider makes it (item/tool/call): activity of the turn, at the call and at its end."""
        self.numero += 1
        self.manager.rpc.emit('item/tool/call', {'tool': 'consultar_acervo', 'arguments': args,
                                                 'callId': str(self.numero)}, request=self.numero)
        return self.manager.rpc.answer(self.numero)['result']

    def wait_stage(self, identifier, stage, attempt=1):
        ctx = self.manager.contexts[identifier]
        esperar(lambda: ctx['meta'].get('etapa') == stage and ctx['meta'].get('tentativa_etapa') == attempt
                and ctx['meta'].get('turn_id'), 15)

    def end(self, identifier):
        turn = self.manager.contexts[identifier]['meta']['turn_id']
        self.manager.rpc.emit('turn/completed', {'turn': {'id': turn, 'status': 'completed'}})

    def chamadas(self, metodo):
        return [p for m, p in self.manager.rpc.calls if m == metodo]

    def pedido(self):
        return self.chamadas('turn/start')[-1]['input'][0]['text']

    def eventos(self, identifier, tipo):
        return [e['dados'] for e in self.manager.contexts[identifier]['events'] if e['tipo'] == tipo]

    def test_atividade_segura_o_turno_e_o_silencio_passa_a_segunda_tentativa_que_entrega(self):
        with patch.object(codex_apuracao, 'PRAZO_ETAPA', 1.5), patch.object(codex_apuracao, 'PRAZO_ETAPA_TOTAL', 60), \
                self.assertLogs('vlado.conversas', 'WARNING') as registro:
            identifier = self.start()
            ctx = self.manager.contexts[identifier]
            self.wait_stage(identifier, 'inventario')
            # A refused delivery (the inventory without cobertura), then three times PRAZO_ETAPA with a search every 0.2 s:
            # the turn goes on.
            recusa = self.chamar({'acao': 'guardar', 'etapa': 'inventario', 'texto': 'Inventário sintético.'})
            self.assertFalse(recusa['success'])
            ultima = ctx['pipeline'].last_error
            self.assertEqual(ultima, 'Consulte cobertura nesta etapa antes de concluir o inventário.')
            fim = time.monotonic() + 4.5
            while time.monotonic() < fim:
                self.assertTrue(self.chamar({'acao': 'buscar', 'consulta': 'Alfabeto'})['success'])
                time.sleep(0.2)
            self.assertEqual(self.chamadas('turn/interrupt'), [])
            self.assertEqual(ctx['meta']['tentativa_etapa'], 1)
            # Then silence: the first attempt is interrupted and the second starts, told why and the last refusal, with
            # the history and the reads of the first one kept.
            self.wait_stage(identifier, 'inventario', 2)
            codex_apuracao.PRAZO_ETAPA = 60  # the test delivers now, at its pace (the patch restores the value)
            self.assertEqual([p['turnId'] for p in self.chamadas('turn/interrupt')], ['turn-1'])
            self.assertIn('Corrija a falha anterior: ' + TEMPO_DA_TENTATIVA + ENTREGUE_COM_O_QUE_LEU
                          + ' Última recusa: ' + ultima, self.pedido())
            self.assertEqual(ctx['meta']['estado'], 'executando')
            self.assertTrue(self.eventos(identifier, 'aviso')[-1]['publica'].startswith(
                'A etapa inventario passou do tempo sem uma entrega validada. Nova tentativa automática, com o que já foi '
                'lido. (ref. '))
            self.assertEqual(self.eventos(identifier, 'erro'), [])
            # The second attempt delivers, and the question goes on to the next stage.
            texto = entrega('inventario', lambda args: self.tool(identifier, args), self.refs)
            self.tool(identifier, {'acao': 'guardar', 'etapa': 'inventario', 'texto': texto})
            self.end(identifier)
            self.wait_stage(identifier, 'plano')
            self.assertNotIn('Corrija a falha anterior', self.pedido())
            self.manager.cancelar(identifier)
            aguardar_fim(self.manager, identifier)
        self.assertTrue([linha for linha in registro.output if 'tentativa 1 da etapa inventario passou do tempo (parado)' in linha])

    def test_teto_do_turno_vale_com_atividade_e_encerra_a_pergunta_sem_segunda_tentativa(self):
        """R1 da Coruja no 3e2c383a (custo): o turno que responde o tempo todo até o teto é um laço de recusas, e a segunda
        tentativa o dobraria. O teto encerra a pergunta já na primeira, como antes do T2."""
        with patch.object(codex_apuracao, 'PRAZO_ETAPA', 30), patch.object(codex_apuracao, 'PRAZO_ETAPA_TOTAL', 1.0):
            identifier = self.start()
            ctx = self.manager.contexts[identifier]
            fim = time.monotonic() + 20
            while ctx['meta']['estado'] in ACTIVE and time.monotonic() < fim:  # activity all the time
                self.chamar({'acao': 'cobertura'})
                time.sleep(0.1)
            aguardar_fim(self.manager, identifier)
        meta = ctx['meta']
        self.assertEqual((meta['estado'], (meta.get('situacao') or {}).get('causa')), ('erro', 'tempo_etapa'))
        self.assertEqual([p['turnId'] for p in self.chamadas('turn/interrupt')], ['turn-1'])
        self.assertEqual(len(self.chamadas('turn/start')), 1)
        self.assertEqual([e['mensagem'] for e in self.eventos(identifier, 'erro')], [TEMPO_ESGOTADO['total']])
        self.assertFalse([a for a in self.eventos(identifier, 'aviso') if 'Nova tentativa' in a.get('publica', '')])

    def test_silencio_na_primeira_tentativa_e_teto_na_segunda_encerram_a_pergunta(self):
        """A segunda tentativa, aberta pelo silêncio da primeira, tem o teto dela: com atividade o tempo todo, ele encerra
        a pergunta, sem terceira tentativa."""
        with patch.object(codex_apuracao, 'PRAZO_ETAPA', 1.5), patch.object(codex_apuracao, 'PRAZO_ETAPA_TOTAL', 60), \
                self.assertLogs('vlado.conversas', 'WARNING') as registro:
            identifier = self.start()
            ctx = self.manager.contexts[identifier]
            self.wait_stage(identifier, 'inventario')
            self.wait_stage(identifier, 'inventario', 2)  # the silence of the first attempt
            codex_apuracao.PRAZO_ETAPA, codex_apuracao.PRAZO_ETAPA_TOTAL = 30, 1.0  # the patches restore both
            fim = time.monotonic() + 20
            while ctx['meta']['estado'] in ACTIVE and time.monotonic() < fim:  # activity all the time
                self.chamar({'acao': 'cobertura'})
                time.sleep(0.1)
            aguardar_fim(self.manager, identifier)
        meta = ctx['meta']
        self.assertEqual((meta['estado'], (meta.get('situacao') or {}).get('causa')), ('erro', 'tempo_etapa'))
        self.assertEqual([p['turnId'] for p in self.chamadas('turn/interrupt')], ['turn-1', 'turn-2'])
        self.assertEqual(len(self.chamadas('turn/start')), 2)
        self.assertEqual([e['mensagem'] for e in self.eventos(identifier, 'erro')], [TEMPO_ESGOTADO['total']])
        self.assertTrue([linha for linha in registro.output if 'tentativa 1 da etapa inventario passou do tempo (parado)' in linha])

    def test_entrega_aceita_no_turno_cortado_pelo_tempo_segue_sem_segunda_tentativa(self):
        # The short clock only once the stage is accepted (intermittent found by the Coruja, 18/12). With 0.6 s from the
        # start, a busy machine took longer than that between two calls of the delivery (0.09-0.34 s on a quiet one): the
        # first attempt was cut before the guardar, and the question ended at the second (tempo_etapa).
        with patch.object(codex_apuracao, 'PRAZO_ETAPA', 60), patch.object(codex_apuracao, 'PRAZO_ETAPA_TOTAL', 60), \
                self.assertLogs('vlado.conversas', 'WARNING'):
            identifier = self.start()
            ctx = self.manager.contexts[identifier]
            self.wait_stage(identifier, 'inventario')
            texto = entrega('inventario', lambda args: self.tool(identifier, args), self.refs)
            self.tool(identifier, {'acao': 'guardar', 'etapa': 'inventario', 'texto': texto})
            # The turn never ends by itself: the time cuts it, the delivery stands, and the next stage starts at its first
            # attempt, with no word of the time to the model nor to the screen.
            codex_apuracao.PRAZO_ETAPA = 0.6  # the patch restores the value
            esperar(lambda: self.chamadas('turn/interrupt'), 15)
            # Back to 60 at the cut, before the next stage's turn starts: a slow wait for it never cuts that turn too.
            codex_apuracao.PRAZO_ETAPA = 60
            self.wait_stage(identifier, 'plano')
            self.assertEqual([p['turnId'] for p in self.chamadas('turn/interrupt')], ['turn-1'])
            self.assertEqual(ctx['meta']['estado'], 'executando')
            self.assertNotIn(TEMPO_DA_TENTATIVA, self.pedido())
            self.assertFalse([a for a in self.eventos(identifier, 'aviso') if 'passou do tempo' in a.get('publica', '')])
            self.manager.cancelar(identifier)
            aguardar_fim(self.manager, identifier)


if __name__ == '__main__':
    unittest.main()
