"""P90: o gasto de uma chamada cobrada cuja resposta não serve (truncada, recusada, cortada) entra no custo.

Antes, ``provedor_anthropic._resposta`` e ``provedor_openai._resposta`` levantavam ``ErroIA`` ANTES de devolver o uso, e o laço
(``inferencia_api.ServidorAPI._laco``) só emitia ``item/usage`` depois: o gasto, cobrado, não chegava ao custo, à cota da redação nem
ao teto por pergunta. Agora o erro leva o uso e o modelo; o laço emite o uso uma vez e levanta o MESMO erro (mesma mensagem, mesmo
código). Sem rede, sem chave, sem chamada paga: provedores simulados e o SDK de verdade sobre um transporte HTTP falso.
"""
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
from agente_api_sintetico import AgenteSintetico  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import custo  # noqa: E402
from inferencia_api import ErroIA, ServidorAPI  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import provedor_anthropic  # noqa: E402
from provedor_anthropic import PARADAS_COM_ERRO, ProvedorAnthropic  # noqa: E402
import provedor_openai  # noqa: E402
from provedor_openai import ProvedorOpenAI  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402
from test_custo_chave_propria import A, B, PROPRIA, ComChaves  # noqa: E402
from test_inferencia_api import Base as BaseLaco, ProvedorRoteirizado  # noqa: E402
from test_provedores_api import (APIConnectionError, ClienteAnthropic, ClienteOpenAI, EventosOpenAI, StreamAnthropic,  # noqa: E402
                                 gerar, mensagem_anthropic, resposta_openai)

USO_ANTHROPIC = provedor_anthropic.uso_da_resposta(NS(input_tokens=11, output_tokens=7, cache_read_input_tokens=5,
                                                      cache_creation_input_tokens=None))
USO_OPENAI = provedor_openai.uso_da_resposta(NS(input_tokens=20, output_tokens=9, input_tokens_details=NS(cached_tokens=4),
                                                output_tokens_details=NS(reasoning_tokens=3)))


class SemSnapshot(StreamAnthropic):
    """The SDK asserts when the stream broke before the first event: there is no message to read."""
    @property
    def current_message_snapshot(self):
        raise AssertionError

    @current_message_snapshot.setter
    def current_message_snapshot(self, valor):
        pass


class AnthropicTest(unittest.TestCase):
    def test_cada_parada_com_erro_leva_o_uso_e_o_modelo_sem_mudar_mensagem_nem_codigo(self):
        for stop, (mensagem, codigo) in PARADAS_COM_ERRO.items():
            with self.subTest(stop=stop):
                final = mensagem_anthropic([NS(type='text', text='Corta')], stop=stop)
                with self.assertRaises(ErroIA) as ctx:
                    gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([], final))))
                erro = ctx.exception
                self.assertEqual((str(erro), erro.codigo), (mensagem, codigo))
                self.assertEqual((erro.uso, erro.modelo), (USO_ANTHROPIC, 'claude-sintetico'))
                self.assertEqual((erro.uso_parcial, erro.uso_desconhecido), (False, False))

    def test_resposta_sem_uso_e_desconhecida_e_nao_zero(self):
        final = mensagem_anthropic([NS(type='text', text='Corta')], stop='max_tokens')
        final.usage = None
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([], final))))
        self.assertEqual((ctx.exception.uso, ctx.exception.uso_desconhecido, ctx.exception.codigo), (None, True, 'max_tokens'))

    def test_queda_no_meio_do_fluxo_leva_o_uso_parcial_que_o_sdk_ja_tinha(self):
        final = mensagem_anthropic([NS(type='text', text='Par')], stop=None)
        eventos = [NS(type='text', text='Par'), APIConnectionError('queda')]
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic(eventos, final))))
        erro = ctx.exception
        self.assertEqual((erro.codigo, erro.uso, erro.modelo, erro.uso_parcial), ('conexao', USO_ANTHROPIC, 'claude-sintetico', True))

    def test_queda_antes_da_primeira_mensagem_nao_inventa_uso(self):
        eventos = [APIConnectionError('queda')]
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(SemSnapshot(eventos, mensagem_anthropic([])))))
        self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.uso_desconhecido, ctx.exception.uso_parcial),
                         ('conexao', None, False, False))

    def test_falha_ao_abrir_o_pedido_nao_inventa_uso(self):
        cliente = NS(messages=NS(stream=mock.Mock(side_effect=APIConnectionError('sem rede'))))
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorAnthropic('k', cliente=cliente))
        self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.uso_desconhecido), ('conexao', None, False))

    def test_cancelamento_devolve_o_uso_do_que_ja_veio_marcado_como_parcial(self):
        final = mensagem_anthropic([NS(type='text', text='Par')], stop=None)
        resposta, _ = gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([NS(type='text', text='P')], final))),
                            cancelado=lambda: True)
        self.assertEqual((resposta.uso, resposta.uso_parcial, resposta.uso_desconhecido), (USO_ANTHROPIC, True, False))

    def test_resposta_normal_nao_e_marcada(self):
        final = mensagem_anthropic([NS(type='text', text='Ok')])
        resposta, _ = gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([], final))))
        self.assertEqual((resposta.uso_parcial, resposta.uso_desconhecido), (False, False))


class OpenAITest(unittest.TestCase):
    def incompleta(self, motivo, usage=True):
        final = resposta_openai([NS(type='message', content=[NS(type='output_text', text='Cort')])], status='incomplete', motivo=motivo)
        if not usage:
            final.usage = None
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(EventosOpenAI([NS(type='response.incomplete', response=final)]))))
        return ctx.exception

    def test_cada_motivo_de_resposta_incompleta_leva_o_uso_e_o_modelo(self):
        for motivo, codigo in (('max_output_tokens', 'max_tokens'), ('content_filter', 'filtro'), ('outro_motivo', 'incompleta')):
            with self.subTest(motivo=motivo):
                erro = self.incompleta(motivo)
                self.assertEqual((erro.codigo, erro.uso, erro.modelo, erro.uso_desconhecido), (codigo, USO_OPENAI, 'gpt-sintetico', False))

    def test_mensagens_seguem_as_mesmas(self):
        self.assertEqual(str(self.incompleta('max_output_tokens')), 'Resposta truncada pelo limite max_tokens_saida. Aumente '
                         'max_tokens_saida em configuracao.json.')
        self.assertEqual(str(self.incompleta('content_filter')), 'A resposta foi interrompida pelo filtro de conteúdo do provedor.')
        self.assertEqual(str(self.incompleta('x')), 'A API devolveu uma resposta incompleta (x).')

    def test_resposta_sem_uso_e_desconhecida_e_nao_zero(self):
        erro = self.incompleta('max_output_tokens', usage=False)
        self.assertEqual((erro.uso, erro.uso_desconhecido, erro.codigo), (None, True, 'max_tokens'))

    def test_response_failed_com_uso_leva_o_uso_e_sem_uso_nao_inventa(self):
        falha = NS(error=NS(message='falhou', code=None), model='gpt-sintetico', usage=resposta_openai([]).usage)
        sem_uso = NS(error=NS(message='falhou', code=None))
        for resposta, esperado in ((falha, USO_OPENAI), (sem_uso, None)):
            with self.subTest(esperado=esperado):
                with self.assertRaises(ErroIA) as ctx:
                    gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(EventosOpenAI([NS(type='response.failed', response=resposta)]))))
                self.assertEqual((ctx.exception.uso, ctx.exception.uso_desconhecido), (esperado, False))
                self.assertEqual(ctx.exception.codigo, None)

    def test_cancelamento_diz_que_o_uso_e_desconhecido(self):
        eventos = EventosOpenAI([NS(type='response.output_text.delta', delta='x')])
        resposta, _ = gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(eventos)), cancelado=lambda: True)
        self.assertEqual((resposta.uso, resposta.uso_desconhecido), ({}, True))

    def test_resposta_normal_nao_e_marcada(self):
        final = resposta_openai([NS(type='message', content=[NS(type='output_text', text='Ok')])])
        resposta, _ = gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(EventosOpenAI([NS(type='response.completed', response=final)]))))
        self.assertEqual((resposta.uso_parcial, resposta.uso_desconhecido), (False, False))


class LacoTest(BaseLaco):
    """O laço: o uso do erro sai uma vez, antes do fim do turno, e o MESMO erro sobe."""

    def rodar(self, erro):
        self.provedor.roteiro = [erro]
        thread = self.iniciar_thread()
        self.turno(thread)
        recebidas = []
        while True:
            mensagem = self.mensagens.get(timeout=5)
            recebidas.append(mensagem)
            if mensagem['method'] == 'turn/completed':
                return thread, recebidas

    def usos(self, recebidas):
        return [m['params'] for m in recebidas if m['method'] == 'item/usage']

    def test_erro_com_uso_emite_o_uso_uma_vez_antes_do_fim_e_levanta_o_mesmo_erro(self):
        erro = ErroIA('Resposta truncada pelo limite max_tokens_saida.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}, modelo='modelo-real')
        _, recebidas = self.rodar(erro)
        usos = self.usos(recebidas)
        self.assertEqual(len(usos), 1)
        self.assertEqual((usos[0]['uso'], usos[0]['modelo'], usos[0]['chavePropria']), ({'entrada': 10, 'saida': 4}, 'modelo-real', False))
        self.assertNotIn('usoParcial', usos[0])
        self.assertNotIn('usoDesconhecido', usos[0])
        metodos = [m['method'] for m in recebidas]
        self.assertLess(metodos.index('item/usage'), metodos.index('turn/completed'))
        turno = recebidas[-1]['params']['turn']
        self.assertEqual(turno['status'], 'failed')
        self.assertEqual((turno['error']['message'], turno['error']['codexErrorInfo']), (str(erro), 'max_tokens'))

    def test_o_historico_nao_ganha_a_resposta_que_falhou(self):
        thread, _ = self.rodar(ErroIA('x', codigo='max_tokens', uso={'entrada': 1}, modelo='m'))
        salvo = json.loads((self.workspace.parent / 'api_historico.json').read_text(encoding='utf-8'))
        self.assertEqual([m['papel'] for m in salvo['mensagens']], ['usuario'])

    def test_modelo_ausente_do_erro_usa_o_da_thread(self):
        _, recebidas = self.rodar(ErroIA('x', codigo='filtro', uso={'entrada': 1}))
        self.assertEqual(self.usos(recebidas)[0]['modelo'], 'modelo-sintetico')

    def test_erro_sem_uso_nao_emite_nada(self):
        for erro in (ErroIA('Falha de conexão.', codigo='conexao'), ErroIA('Chave ausente.', codigo='autenticacao'), ValueError('inesperado')):
            with self.subTest(erro=type(erro).__name__, codigo=getattr(erro, 'codigo', None)):
                self.setUp()
                _, recebidas = self.rodar(erro)
                self.assertEqual(self.usos(recebidas), [])

    def test_uso_desconhecido_e_parcial_chegam_marcados(self):
        _, recebidas = self.rodar(ErroIA('x', codigo='max_tokens', uso_desconhecido=True, modelo='m'))
        uso = self.usos(recebidas)[0]
        self.assertEqual((uso['uso'], uso['usoDesconhecido']), ({}, True))
        self.setUp()
        _, recebidas = self.rodar(ErroIA('x', codigo='conexao', uso={'entrada': 9}, uso_parcial=True))
        uso = self.usos(recebidas)[0]
        self.assertEqual((uso['uso'], uso['usoParcial']), ({'entrada': 9}, True))

    def test_resposta_cancelada_marca_o_uso_e_a_normal_nao(self):
        from inferencia_api import Resposta
        self.provedor.roteiro = [Resposta('', (), {}, 'm', uso_desconhecido=True)]
        self.turno(self.iniciar_thread())
        uso = self.proxima('item/usage')['params']
        self.assertEqual((uso['uso'], uso.get('usoDesconhecido')), ({}, True))
        self.setUp()
        self.provedor.roteiro = [Resposta('Ok.', (), {'entrada': 1}, 'm')]
        self.turno(self.iniciar_thread())
        self.assertNotIn('usoDesconhecido', self.proxima('item/usage')['params'])


class ChavePropriaTest(ComChaves):
    """Which key paid the failed call: the usage event of the error says it, as the one of a normal answer does."""

    def falhar(self, redacao):
        self.provedor.roteiro = [ErroIA('Resposta truncada.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}, modelo='m')]
        thread = self.iniciar_thread()
        params = {'threadId': thread, 'input': [{'type': 'text', 'text': 'Pergunta sintética.'}]}
        if redacao:
            params['redacao'] = redacao
        self.servidor.call('turn/start', params)
        uso = self.proxima('item/usage')['params']
        turno = self.proxima('turn/completed')['params']['turn']
        self.assertEqual((turno['status'], turno['error']['codexErrorInfo']), ('failed', 'max_tokens'))
        return self.chaves[-1], uso['chavePropria']

    def test_a_chamada_truncada_diz_qual_chave_pagou(self):
        self.assertEqual(self.falhar(A), (PROPRIA, True))
        self.assertEqual(self.falhar(B), ('sk-ant-sintetica', False))
        self.assertEqual(self.falhar(None), ('sk-ant-sintetica', False))


# -- ponta a ponta: o SDK de verdade sobre um transporte falso, a Mesa de verdade ---------------------------------------------------
def sse(*eventos):
    return ''.join(f'event: {e["type"]}\ndata: {json.dumps(e)}\n\n' for e in eventos).encode('utf-8')


def eventos_anthropic(stop, entrada=1000, saida=300, lidos=200, texto='Corta'):
    uso = {'input_tokens': entrada, 'output_tokens': 1, 'cache_read_input_tokens': lidos, 'cache_creation_input_tokens': 0}
    return [{'type': 'message_start', 'message': {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'claude-sonnet-5-5',
                                                  'content': [], 'stop_reason': None, 'stop_sequence': None, 'usage': uso}},
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
            {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': texto}}], \
        [{'type': 'content_block_stop', 'index': 0},
         {'type': 'message_delta', 'delta': {'stop_reason': stop, 'stop_sequence': None}, 'usage': {'output_tokens': saida}},
         {'type': 'message_stop'}]


def provedor_com_corpo(provedor, corpo):
    """The real adapter over the real SDK; the transport answers with ``corpo`` (bytes, or an iterator that may raise)."""
    import httpx2

    class Fluxo(httpx2.SyncByteStream):
        def __iter__(self):
            yield from corpo() if callable(corpo) else [corpo]

    def responder(pedido):
        return httpx2.Response(200, headers={'content-type': 'text/event-stream'}, stream=Fluxo())
    cliente = httpx2.Client(transport=httpx2.MockTransport(responder))
    if provedor == 'anthropic':
        import anthropic
        sdk = anthropic.Anthropic(api_key='sk-ant-sintetica', max_retries=0, timeout=30, http_client=cliente)
        return ProvedorAnthropic('sk-ant-sintetica', cliente=sdk)
    import openai
    sdk = openai.OpenAI(api_key='sk-sintetica', max_retries=0, timeout=30, http_client=cliente)
    return ProvedorOpenAI('sk-sintetica', cliente=sdk)


class PontaAPontaTest(unittest.TestCase):
    def setUp(self):
        temp, self.root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'provedor': 'anthropic', 'modelo_preferido': None})
        ambiente = mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-sintetica-XK4P'})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def mesa(self, falha):
        agente = AgenteSintetico('anthropic', falhas={('inventario', 0): falha})
        manager = Conversas(self.root, lambda root, callback: ServidorAPI(root, callback, criar_provedor=lambda inf, chave: agente))
        self.addCleanup(encerrar_gerenciador, manager)
        return manager

    def perguntar(self, falha):
        manager = self.mesa(falha)
        conversa = manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'})['conversa']
        return manager, conversa, aguardar_fim(manager, conversa, 60)

    def esperado(self, entrada=1000, saida=300, lidos=200):
        uso = provedor_anthropic.uso_da_resposta(NS(input_tokens=entrada, output_tokens=saida, cache_read_input_tokens=lidos,
                                                    cache_creation_input_tokens=0))
        return uso, custo.custo_da_chamada(self.root, 'claude-sonnet-5-5', uso)['micro_brl']

    def corpo_truncado(self, entrada=1000):
        antes, depois = eventos_anthropic('max_tokens', entrada=entrada)
        return sse(*antes, *depois)

    def test_resposta_truncada_entra_no_custo_e_na_cota_e_o_erro_e_o_de_sempre(self):
        manager, conversa, final = self.perguntar(provedor_com_corpo('anthropic', self.corpo_truncado()))
        uso, micro = self.esperado()
        self.assertGreater(micro, 0)
        self.assertEqual((final['estado'], final['situacao']['codigo'], final['situacao']['causa']), ('erro', 'erro', 'max_tokens'))
        self.assertIn('truncada pelo limite de tokens', final['situacao']['mensagem'])
        self.assertEqual(custo.gasto(self.root, None)['conta'], micro)  # the month's quota counts it
        ctx = manager.contexts[conversa]
        self.assertEqual(ctx['meta']['custo_micro_brl'], micro)
        registro = ler_json(ctx['run'] / 'saidas/api_uso_0001.json')
        self.assertEqual((registro['uso'], registro['custo']['micro_brl'], registro['modelo']), (uso, micro, 'claude-sonnet-5-5'))
        self.assertNotIn('uso_parcial', registro)
        self.assertEqual(len(list((ctx['run'] / 'saidas').glob('api_uso_*.json'))), 1)  # once, never twice
        historico = ler_json(manager.root / 'conversas' / conversa / 'api_historico.json')
        self.assertNotIn('assistente', [m['papel'] for m in historico['mensagens']])

    def test_recusa_tambem_entra_no_custo(self):
        antes, depois = eventos_anthropic('refusal')
        manager, conversa, final = self.perguntar(provedor_com_corpo('anthropic', sse(*antes, *depois)))
        self.assertEqual((final['situacao']['causa'], custo.gasto(self.root, None)['conta']), ('recusa', self.esperado()[1]))

    def test_queda_no_meio_do_fluxo_entra_como_uso_parcial(self):
        import httpx2
        antes, _ = eventos_anthropic('max_tokens')

        def cortado():
            yield sse(*antes)
            raise httpx2.ReadError('queda no meio do fluxo')
        manager, conversa, final = self.perguntar(provedor_com_corpo('anthropic', cortado))
        self.assertEqual(final['estado'], 'erro')
        ctx = manager.contexts[conversa]
        registro = ler_json(ctx['run'] / 'saidas/api_uso_0001.json')
        self.assertTrue(registro['uso_parcial'])
        self.assertEqual((registro['uso']['entrada_sem_cache'], registro['uso']['cache_leitura']), (1000, 200))
        self.assertGreater(custo.gasto(self.root, None)['conta'], 0)

    def test_o_teto_por_pergunta_atingido_pela_propria_chamada_truncada_para_a_pergunta(self):
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'limites': {'tokens_por_consulta': 100, 'tokens_por_dia': None}})
        manager, conversa, final = self.perguntar(provedor_com_corpo('anthropic', self.corpo_truncado()))
        # The call's own spend is now seen, so the ceiling is what stops the question (before, it was never counted).
        self.assertEqual((final['estado'], final['situacao']['causa']), ('interrompido', 'limite_consulta'))
        self.assertTrue(final['situacao']['mensagem'].startswith('Limite de tokens por consulta atingido'))
        self.assertEqual(manager.contexts[conversa]['meta']['uso_tokens']['entrada_sem_cache'], 1000)

    def test_cota_do_mes_estourada_pela_propria_chamada_truncada(self):
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'orcamento': {
            'mensal_por_conta_brl': 1.0, 'estimativa_minima_tokens': {'entrada': 1000, 'saida': 100}}})
        manager, conversa, final = self.perguntar(provedor_com_corpo('anthropic', self.corpo_truncado(entrada=1_000_000)))
        self.assertEqual(final['situacao']['causa'], 'limite_cota_conta')
        self.assertGreater(custo.gasto(self.root, None)['conta'], 1_000_000)

    def test_uso_desconhecido_vira_registro_sem_custo_e_sem_zero_inventado(self):
        antes, depois = eventos_anthropic('max_tokens')
        corpo = sse(*antes, *depois)
        falha = provedor_com_corpo('anthropic', corpo)
        # The SDK always reports usage; to see the provider that does not, the error itself says it.
        original = falha.gerar

        def sem_uso(**kwargs):
            try:
                return original(**kwargs)
            except ErroIA as erro:
                raise ErroIA(str(erro), codigo=erro.codigo, uso_desconhecido=True, modelo='claude-sonnet-5-5') from None
        falha.gerar = sem_uso
        manager, conversa, final = self.perguntar(falha)
        ctx = manager.contexts[conversa]
        registro = ler_json(ctx['run'] / 'saidas/api_uso_0001.json')
        self.assertEqual((registro['uso'], registro['uso_desconhecido']), ({}, True))
        self.assertNotIn('custo', registro)
        self.assertNotIn('custo_micro_brl', ctx['meta'])
        self.assertEqual(custo.gasto(self.root, None)['conta'], 0)
        self.assertEqual(final['situacao']['causa'], 'max_tokens')

    def test_openai_resposta_incompleta_entra_no_custo(self):
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'provedor': 'openai', 'modelo_preferido': None})
        ambiente = mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-sintetica-QZ7W'})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        resposta = {'id': 'resp_1', 'object': 'response', 'created_at': 0, 'model': 'gpt-6.1-sol', 'output': [], 'status': 'incomplete',
                    'incomplete_details': {'reason': 'max_output_tokens'}, 'parallel_tool_calls': True, 'tool_choice': 'auto', 'tools': [],
                    'usage': {'input_tokens': 1000, 'output_tokens': 300, 'total_tokens': 1300,
                              'input_tokens_details': {'cached_tokens': 200}, 'output_tokens_details': {'reasoning_tokens': 50}}}
        corpo = sse({'type': 'response.incomplete', 'sequence_number': 1, 'response': resposta})
        manager, conversa, final = self.perguntar(provedor_com_corpo('openai', corpo))
        micro = custo.custo_da_chamada(self.root, 'gpt-6.1-sol', {'entrada_sem_cache': 800, 'cache_leitura': 200, 'saida': 300})['micro_brl']
        self.assertEqual(final['situacao']['causa'], 'max_tokens')
        self.assertEqual(custo.gasto(self.root, None)['conta'], micro)


if __name__ == '__main__':
    unittest.main()
