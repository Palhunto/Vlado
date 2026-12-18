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
from provedor_anthropic import PARADAS_COM_ERRO, RECUSA_COBRADA_ANTES_DA_SAIDA, ProvedorAnthropic  # noqa: E402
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


def recusa_antes_da_saida(categoria, entrada=412, content=(), saida=0, como_dicionario=False):
    """A refusal as the page shows it: ``content`` empty, ``output_tokens`` 0, ``stop_details.category``."""
    detalhes = {'type': 'refusal', 'category': categoria} if como_dicionario else NS(type='refusal', category=categoria)
    return NS(content=list(content), model='claude-sintetico', stop_reason='refusal', stop_stream=None, stop_details=detalhes,
              usage=NS(input_tokens=entrada, output_tokens=saida, cache_read_input_tokens=0, cache_creation_input_tokens=0))


def erro_da(final):
    try:
        gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([], final))))
    except ErroIA as erro:
        return erro
    raise AssertionError('esperava ErroIA')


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

    def test_recusa_antes_da_saida_so_conta_nas_tres_categorias_que_a_pagina_lista(self):
        self.assertEqual(RECUSA_COBRADA_ANTES_DA_SAIDA, ('bio', 'frontier_llm', 'reasoning_extraction'))
        uso = provedor_anthropic.uso_da_resposta(NS(input_tokens=412, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0))
        for dicionario in (False, True):
            for categoria in ('bio', 'frontier_llm', 'reasoning_extraction'):
                with self.subTest(categoria=categoria, dicionario=dicionario):
                    erro = erro_da(recusa_antes_da_saida(categoria, como_dicionario=dicionario))
                    self.assertEqual((erro.codigo, erro.uso, erro.modelo, erro.uso_desconhecido, erro.recusa_sem_custo),
                                     ('recusa', uso, 'claude-sintetico', False, None))
            for categoria in ('cyber', 'general_harms', None):
                with self.subTest(categoria=categoria, dicionario=dicionario):
                    erro = erro_da(recusa_antes_da_saida(categoria, como_dicionario=dicionario))
                    # not billed: the error rises with no usage, as before this change; the message and the code are the same
                    self.assertEqual((erro.codigo, erro.uso, erro.uso_desconhecido, erro.recusa_sem_custo, str(erro)),
                                     ('recusa', None, False, None, 'O modelo recusou a solicitação nesta etapa.'))

    def test_categoria_que_a_pagina_nao_lista_nao_conta_e_o_erro_diz_que_houve_recusa_sem_custo(self):
        for categoria in ('nova_categoria', 'csam', 'Bio'):
            with self.subTest(categoria=categoria):
                erro = erro_da(recusa_antes_da_saida(categoria))
                self.assertEqual((erro.uso, erro.uso_desconhecido, erro.recusa_sem_custo, erro.codigo), (None, False, categoria, 'recusa'))
        self.assertEqual(erro_da(recusa_antes_da_saida('x' * 500)).recusa_sem_custo, 'x' * 60)

    def test_categoria_que_vai_para_o_registro_so_tem_letras_digitos_ponto_traco_e_sublinhado_ate_60(self):
        casos = {'cat com espaço': 'cat_com_espa_o', 'a\x00b\nc\x1b[31m': 'a_b_c_31m', '<b>x</b>': '_b_x_b_', 'a/b\\c': 'a_b_c',
                 'ok.v-2_x': 'ok.v-2_x', 'ñ' * 100: '_', '': 'vazia', '   ': '_', 'z' * 59 + 'é' + 'y': 'z' * 59 + '_'}
        for categoria, esperado in casos.items():
            for dicionario in (False, True):
                with self.subTest(categoria=categoria, dicionario=dicionario):
                    erro = erro_da(recusa_antes_da_saida(categoria, como_dicionario=dicionario))
                    self.assertEqual((erro.recusa_sem_custo, erro.uso, erro.uso_desconhecido), (esperado, None, False))
                    self.assertRegex(erro.recusa_sem_custo, r'^[A-Za-z0-9_.-]{1,60}$')

    def test_categoria_que_nao_e_texto_vira_invalida_e_nao_conta(self):
        for categoria in (5, 1.5, True, ['bio'], {'a': 1}, b'bio'):
            with self.subTest(categoria=categoria):
                erro = erro_da(recusa_antes_da_saida(categoria))
                self.assertEqual((erro.recusa_sem_custo, erro.uso, erro.uso_desconhecido, erro.codigo), ('invalida', None, False, 'recusa'))

    def test_queda_depois_da_recusa_nao_cobrada_nao_sobe_o_uso_parcial(self):
        # the stream broke after message_delta carried a refusal that the provider does not bill: the snapshot has the input
        # tokens, but they are not charged, so the lower bound must not go up (a refusal in a billed category does)
        for categoria in ('cyber', 'general_harms', None, 'nova_categoria', 5):
            with self.subTest(categoria=categoria):
                eventos = [APIConnectionError('queda')]
                with self.assertRaises(ErroIA) as ctx:
                    gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic(eventos, recusa_antes_da_saida(categoria)))))
                erro = ctx.exception
                self.assertEqual((erro.codigo, erro.uso, erro.modelo, erro.uso_parcial, erro.uso_desconhecido),
                                 ('conexao', None, None, False, False))

    def test_queda_depois_da_recusa_que_o_provedor_cobra_ou_que_ja_trouxe_saida_sobe_o_uso_parcial(self):
        casos = [recusa_antes_da_saida('bio'), recusa_antes_da_saida('frontier_llm'), recusa_antes_da_saida('reasoning_extraction'),
                 recusa_antes_da_saida('cyber', saida=17), recusa_antes_da_saida('cyber', content=[NS(type='text', text='Começo')])]
        for final in casos:
            with self.subTest(categoria=final.stop_details.category, saida=final.usage.output_tokens, content=len(final.content)):
                with self.assertRaises(ErroIA) as ctx:
                    gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([APIConnectionError('queda')], final))))
                erro = ctx.exception
                self.assertEqual((erro.codigo, erro.uso_parcial, erro.uso, erro.modelo),
                                 ('conexao', True, provedor_anthropic.uso_da_resposta(final.usage), 'claude-sintetico'))

    def test_recusa_no_meio_da_saida_conta_em_qualquer_categoria(self):
        com_texto = recusa_antes_da_saida('cyber', content=[NS(type='text', text='Começo da resposta')])
        com_saida = recusa_antes_da_saida('cyber', saida=17)
        for final in (com_texto, com_saida):
            with self.subTest(content=len(final.content), saida=final.usage.output_tokens):
                erro = erro_da(final)
                self.assertEqual((erro.uso is not None, erro.recusa_sem_custo, erro.codigo), (True, None, 'recusa'))

    def test_recusa_de_categoria_cobrada_sem_uso_e_desconhecida(self):
        final = recusa_antes_da_saida('bio')
        final.usage = None
        erro = erro_da(final)
        self.assertEqual((erro.uso, erro.uso_desconhecido, erro.recusa_sem_custo), (None, True, None))

    def test_ferramenta_truncada_com_entrada_que_nao_e_objeto_vira_truncada_e_leva_o_uso(self):
        for entrada in ([1, 2], 12, 'texto', [[1], [2]]):
            with self.subTest(entrada=entrada):
                final = mensagem_anthropic([NS(type='tool_use', id='x', name='consultar_acervo', input=entrada)], stop='max_tokens')
                erro = erro_da(final)
                self.assertEqual((erro.codigo, erro.uso, erro.modelo), ('max_tokens', USO_ANTHROPIC, 'claude-sintetico'))
                self.assertIn('cortada antes do fim', str(erro))  # C1: the sentence said to the journalist

    def test_ferramenta_completa_com_entrada_que_nao_e_objeto_leva_o_uso_na_mesma_falha(self):
        final = mensagem_anthropic([NS(type='tool_use', id='x', name='consultar_acervo', input=[1, 2])], stop='tool_use')
        erro = erro_da(final)
        self.assertEqual((erro.codigo, erro.uso, erro.modelo), (None, USO_ANTHROPIC, 'claude-sintetico'))
        # the text is the one the turn shows today for any exception that is not an ErroIA
        self.assertTrue(str(erro).startswith('Falha inesperada na API: '))
        cancelada = mensagem_anthropic([NS(type='tool_use', id='x', name='consultar_acervo', input=[1, 2])], stop=None)
        resposta, _ = gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([NS(type='text', text='P')], cancelada))),
                            cancelado=lambda: True)
        self.assertEqual(resposta.chamadas, ())  # cancelled: the calls are not built, nothing fails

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
        # C1 (18/12/2026): the cut answer is said to the journalist, without configuracao.json (how to raise it is in the log).
        self.assertEqual(str(self.incompleta('max_output_tokens')), 'A resposta da IA nesta etapa ficou mais longa do que o limite '
                         'de tamanho e foi cortada antes do fim.')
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


class EventosQueCai(EventosOpenAI):
    """The stream yields its events and then the connection falls (an exception from the transport)."""
    def __init__(self, eventos, erro):
        super().__init__(eventos)
        self.erro = erro

    def __iter__(self):
        yield from list.__iter__(self)
        raise self.erro


class OpenAIUsoTest(unittest.TestCase):
    """B1 e R1 da Coruja: o uso que está na mão não se perde; o que pode ter sido cobrado e não se sabe fica desconhecido."""

    def final(self, **extra):
        return resposta_openai([NS(type='message', content=[NS(type='output_text', text='Pronto.')])], **extra)

    def gerar(self, eventos, **opcoes):
        return gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(eventos)), **opcoes)

    def test_cancelar_no_instante_em_que_a_resposta_termina_leva_o_uso_do_evento_final(self):
        for tipo, extra in (('response.completed', {}), ('response.incomplete', {'status': 'incomplete', 'motivo': 'max_output_tokens'})):
            with self.subTest(tipo=tipo):
                eventos = EventosOpenAI([NS(type=tipo, response=self.final(**extra))])
                resposta, deltas = self.gerar(eventos, cancelado=lambda: True)
                self.assertTrue(eventos.closed)
                self.assertEqual((resposta.uso, resposta.modelo, resposta.uso_desconhecido, resposta.chamadas, deltas),
                                 (USO_OPENAI, 'gpt-sintetico', False, (), []))

    def test_cancelar_com_response_failed_que_traz_uso_leva_o_uso(self):
        falha = NS(error=NS(message='falhou', code=None), model='gpt-sintetico', usage=resposta_openai([]).usage)
        resposta, _ = self.gerar(EventosOpenAI([NS(type='response.failed', response=falha)]), cancelado=lambda: True)
        self.assertEqual((resposta.uso, resposta.uso_desconhecido), (USO_OPENAI, False))

    def test_cancelar_em_evento_que_nao_e_final_ou_sem_uso_continua_desconhecido(self):
        for evento in (NS(type='response.output_text.delta', delta='x'),
                       NS(type='response.created', response=self.final()),
                       NS(type='response.completed', response=NS(output=[], model='m', usage=None, incomplete_details=None))):
            with self.subTest(tipo=evento.type):
                resposta, _ = self.gerar(EventosOpenAI([evento]), cancelado=lambda: True)
                self.assertEqual((resposta.uso, resposta.uso_desconhecido), ({}, True))

    def test_queda_depois_da_resposta_final_leva_o_uso_dela(self):
        # the connection falls before the end of the stream; the answer was complete and billed, and the call fails on the error
        eventos = EventosQueCai([NS(type='response.completed', response=self.final())], APIConnectionError('queda depois do fim'))
        with self.assertRaises(ErroIA) as ctx:
            self.gerar(eventos)
        self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.modelo, ctx.exception.uso_desconhecido),
                         ('conexao', USO_OPENAI, 'gpt-sintetico', False))

    def test_queda_no_meio_do_fluxo_e_streaming_sem_resposta_final_ficam_desconhecidos(self):
        queda = EventosQueCai([NS(type='response.created', response=self.final()), NS(type='response.output_text.delta', delta='Pr')],
                              APIConnectionError('queda no meio'))
        with self.assertRaises(ErroIA) as ctx:
            self.gerar(queda)
        self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.uso_desconhecido), ('conexao', None, True))
        with self.assertRaises(ErroIA) as ctx:
            self.gerar(EventosOpenAI([NS(type='response.created', response=self.final())]))
        self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.uso_desconhecido), ('incompleta', None, True))

    def test_falha_antes_de_qualquer_evento_nao_inventa_nada(self):
        for eventos, codigo in ((EventosQueCai([], APIConnectionError('queda ao abrir')), 'conexao'), (EventosOpenAI([]), 'incompleta')):
            with self.subTest(codigo=codigo):
                with self.assertRaises(ErroIA) as ctx:
                    self.gerar(eventos)
                self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.uso_desconhecido), (codigo, None, False))

    def test_response_failed_de_cobranca_ou_limite_com_uso_leva_o_uso(self):
        for codigo_api, codigo in (('insufficient_quota', 'cobranca'), ('billing_not_active', 'cobranca'), ('rate_limit_exceeded', 'limite'), ('outro', None)):
            with self.subTest(codigo=codigo_api):
                falha = NS(error=NS(message='falhou', code=codigo_api), model='gpt-sintetico', usage=resposta_openai([]).usage)
                with self.assertRaises(ErroIA) as ctx:
                    self.gerar(EventosOpenAI([NS(type='response.failed', response=falha)]))
                self.assertEqual((ctx.exception.codigo, ctx.exception.uso, ctx.exception.modelo), (codigo, USO_OPENAI, 'gpt-sintetico'))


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

    def test_o_uso_parcial_do_erro_sai_uma_vez_so(self):
        """R4 (m12): uma queda de ponta a ponta tem UM registro de uso, e o evento não repete."""
        _, recebidas = self.rodar(ErroIA('Falha de conexão.', codigo='conexao', uso={'entrada': 9, 'saida': 1}, uso_parcial=True, modelo='m'))
        usos = self.usos(recebidas)
        self.assertEqual([(u['uso'], u['usoParcial']) for u in usos], [({'entrada': 9, 'saida': 1}, True)])
        self.assertEqual(sum(1 for m in recebidas if m['method'] == 'item/usage'), 1)

    def test_cancelar_durante_o_erro_trunca_a_pergunta_com_um_uso_e_o_mesmo_erro(self):
        """R4 (m13): o cancelamento que entra entre o uso e o fim do turno não esconde o erro nem repete o uso."""
        erro = ErroIA('Resposta truncada.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}, modelo='m')

        class CancelaAoFalhar(ProvedorRoteirizado):
            def gerar(this, **kwargs):  # noqa: N805
                self.servidor.threads[next(iter(self.servidor.threads))].cancelar.set()
                raise erro
        self.provedor = CancelaAoFalhar([])
        self.servidor = self.novo_servidor()
        thread = self.iniciar_thread()
        self.turno(thread)
        recebidas = []
        while True:
            recebidas.append(self.mensagens.get(timeout=5))
            if recebidas[-1]['method'] == 'turn/completed':
                break
        self.assertEqual(len(self.usos(recebidas)), 1)
        turno = recebidas[-1]['params']['turn']
        self.assertEqual((turno['status'], turno['error']['message'], turno['error']['codexErrorInfo']), ('failed', str(erro), 'max_tokens'))

    def test_recusa_sem_custo_sai_como_recusa_no_evento_de_uso_sem_custo(self):
        _, recebidas = self.rodar(ErroIA('O modelo recusou a solicitação nesta etapa.', codigo='recusa', recusa_sem_custo='nova_categoria'))
        uso = self.usos(recebidas)[0]
        self.assertEqual((uso['uso'], uso['recusaSemCusto'], 'usoDesconhecido' in uso), ({}, 'nova_categoria', False))
        self.setUp()
        _, recebidas = self.rodar(ErroIA('O modelo recusou a solicitação nesta etapa.', codigo='recusa'))
        self.assertEqual(self.usos(recebidas), [])  # a refusal the page lists as not billed: no usage, as before

    def test_resposta_cancelada_marca_o_uso_e_a_normal_nao(self):
        from inferencia_api import Resposta
        self.provedor.roteiro = [Resposta('', (), {}, 'm', uso_desconhecido=True)]
        self.turno(self.iniciar_thread())
        uso = self.proxima('item/usage')['params']
        # Depois do uso, a thread do turno ainda grava o histórico em conversas/<id>, e o turn/completed só sai depois disso.
        # Sem esperá-lo, o 2º setUp e a limpeza do fim corriam com ela (WinError 145 no rmtree, achado da Sonda na 9dd9092).
        self.proxima('turn/completed')
        self.assertEqual((uso['uso'], uso.get('usoDesconhecido')), ({}, True))
        self.setUp()
        self.provedor.roteiro = [Resposta('Ok.', (), {'entrada': 1}, 'm')]
        self.turno(self.iniciar_thread())
        uso = self.proxima('item/usage')['params']
        self.proxima('turn/completed')
        self.assertNotIn('usoDesconhecido', uso)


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


def corpo_recusa(categoria, entrada=1000):
    """A refusal before any output, as the stream brings it: no content, 0 output tokens, ``stop_details.category`` in the last delta."""
    uso = {'input_tokens': entrada, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}
    return sse({'type': 'message_start', 'message': {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'claude-sonnet-5-5',
                                                     'content': [], 'stop_reason': None, 'stop_sequence': None, 'usage': uso}},
               {'type': 'message_delta', 'delta': {'stop_reason': 'refusal', 'stop_sequence': None,
                                                   'stop_details': {'type': 'refusal', 'category': categoria, 'explanation': None}},
                'usage': {'output_tokens': 0}},
               {'type': 'message_stop'})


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

    def mesa(self, falha, vezes=1):
        # C1 (18/12/2026): with a ceiling below the default, a call cut at it is asked once more with the default and the same
        # history: ``vezes`` is how many calls of that same step get the failure (2: the cut one and its repetition).
        agente = AgenteSintetico('anthropic', falhas={('inventario', 0): falha})
        self.agente = agente
        if vezes > 1:
            restantes = [vezes - 1]

            class DeNovo:
                def gerar(this, **kwargs):  # noqa: N805
                    if restantes[0] > 0:
                        restantes[0] -= 1
                        with agente.lock:
                            agente.falhas[('inventario', 0)] = this
                    return falha.gerar(**kwargs)
            agente.falhas[('inventario', 0)] = DeNovo()
        manager = Conversas(self.root, lambda root, callback: ServidorAPI(root, callback, criar_provedor=lambda inf, chave: agente))
        self.addCleanup(encerrar_gerenciador, manager)
        return manager

    def perguntar(self, falha, vezes=1):
        manager = self.mesa(falha, vezes)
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
        self.assertIn('cortada antes do fim', final['situacao']['mensagem'])
        self.assertNotIn('configuracao.json', final['situacao']['mensagem'])
        self.assertEqual(custo.gasto(self.root, None)['conta'], micro)  # the month's quota counts it
        ctx = manager.contexts[conversa]
        self.assertEqual(ctx['meta']['custo_micro_brl'], micro)
        registro = ler_json(ctx['run'] / 'saidas/api_uso_0001.json')
        self.assertEqual((registro['uso'], registro['custo']['micro_brl'], registro['modelo']), (uso, micro, 'claude-sonnet-5-5'))
        self.assertNotIn('uso_parcial', registro)
        self.assertEqual(len(list((ctx['run'] / 'saidas').glob('api_uso_*.json'))), 1)  # once, never twice
        # C1: a cut at the default (64000) is not asked again (R1 and R2 of the Coruja on 7c71101e).
        self.assertEqual(self.agente.pedidos.count(('inventario', 0)), 1)
        historico = ler_json(manager.root / 'conversas' / conversa / 'api_historico.json')
        self.assertNotIn('assistente', [m['papel'] for m in historico['mensagens']])

    def test_teto_antigo_de_16_mil_cortado_sai_de_novo_e_a_pergunta_conclui_com_o_gasto_da_cortada(self):
        """C1: an installation that kept 16000 (the Windows installer does not rewrite the user's file): the call cut there is
        asked once more with the default, which completes the stage; the cut call stays in the cost, as its first record."""
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'max_tokens_saida': 16000})
        manager, conversa, final = self.perguntar(provedor_com_corpo('anthropic', self.corpo_truncado()))
        uso, micro = self.esperado()
        self.assertEqual((final['estado'], final['situacao']['codigo']), ('concluido', 'concluido'))
        self.assertEqual(self.agente.pedidos.count(('inventario', 0)), 2)
        ctx = manager.contexts[conversa]
        registro = ler_json(ctx['run'] / 'saidas/api_uso_0001.json')
        self.assertEqual((registro['uso'], registro['custo']['micro_brl']), (uso, micro))
        self.assertGreater(ctx['meta']['custo_micro_brl'], micro)
        self.assertEqual(custo.gasto(self.root, None)['conta'], ctx['meta']['custo_micro_brl'])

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
        # R4 (m11, m12): um registro só, e o uso parcial entra nos totais da pergunta, no custo e no mês, iguais entre si
        self.assertEqual(len(list((ctx['run'] / 'saidas').glob('api_uso_*.json'))), 1)
        self.assertEqual(ctx['meta']['uso_tokens'], registro['uso'])
        self.assertEqual(ctx['meta']['custo_micro_brl'], registro['custo']['micro_brl'])
        self.assertEqual(custo.gasto(self.root, None)['conta'], registro['custo']['micro_brl'])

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

    def refusa(self, categoria, entrada=1000, **config):
        if config:
            atual = ler_json(self.root / 'configuracao.json')
            escrever_json(self.root / 'configuracao.json', {**atual, **config})
        return self.perguntar(provedor_com_corpo('anthropic', corpo_recusa(categoria, entrada)))

    def test_recusa_antes_da_saida_em_categoria_cobrada_entra_no_custo(self):
        manager, conversa, final = self.refusa('bio')
        micro = self.esperado(entrada=1000, saida=0, lidos=0)[1]
        self.assertEqual(final['situacao']['causa'], 'recusa')
        # Item 13, camada e: the refusal is a state of its own, and "Detalhes" reads the provider, the model and its reason.
        self.assertEqual({k: final['situacao'].get(k) for k in ('codigo', 'camada', 'provedor', 'motivo')},
                         {'codigo': 'recusa_do_provedor', 'camada': 'e', 'provedor': 'anthropic', 'motivo': 'bio'})
        self.assertTrue(final['situacao'].get('modelo'))
        self.assertEqual((custo.gasto(self.root, None)['conta'], manager.contexts[conversa]['meta']['custo_micro_brl']), (micro, micro))
        self.assertEqual(len(list((manager.contexts[conversa]['run'] / 'saidas').glob('api_uso_*.json'))), 1)

    def test_recusa_antes_da_saida_em_categoria_nao_cobrada_nao_grava_gasto_nem_tranca_a_pergunta(self):
        for categoria in ('cyber', 'general_harms', None):
            with self.subTest(categoria=categoria):
                self.setUp()
                # 120 mil de entrada com o teto de 100 mil por consulta: no 251a238 a pergunta é retomada e publica
                manager, conversa, final = self.refusa(categoria, 120_000, limites={'tokens_por_consulta': 100_000, 'tokens_por_dia': None})
                self.assertEqual((final['estado'], final['situacao']['causa']), ('erro', 'recusa'))
                self.assertEqual(custo.gasto(self.root, None)['conta'], 0)
                self.assertEqual(list((manager.contexts[conversa]['run'] / 'saidas').glob('api_uso_*.json')), [])
                # The 120 thousand of the refused call do not go to the question's ceiling (P95). Since the item 13 (camada e)
                # the provider's refusal is a state of its own and is not resumed (the same question would be refused again):
                # the ceiling is read where the next call would read it, and "Retomar" is refused.
                self.assertEqual(custo.tokens_totais(manager.contexts[conversa]['meta'].get('uso_tokens') or {}), 0)
                self.assertEqual((final['situacao']['codigo'], final['situacao']['camada']), ('recusa_do_provedor', 'e'))
                with self.assertRaisesRegex(ValueError, 'não tem uma execução interrompida'):
                    manager.retomar(conversa)

    def test_recusa_antes_da_saida_em_categoria_que_a_pagina_nao_lista_nao_conta_e_fica_registrada(self):
        manager, conversa, final = self.refusa('nova_categoria', 120_000, limites={'tokens_por_consulta': 100_000, 'tokens_por_dia': None})
        self.assertEqual((final['estado'], final['situacao']['causa']), ('erro', 'recusa'))
        self.assertEqual(custo.gasto(self.root, None)['conta'], 0)
        registro = ler_json(manager.contexts[conversa]['run'] / 'saidas/api_uso_0001.json')
        self.assertEqual((registro['uso'], registro['recusa_sem_custo'], 'custo' in registro), ({}, 'nova_categoria', False))
        self.assertNotIn('custo_micro_brl', manager.contexts[conversa]['meta'])

    def test_openai_failed_de_cobranca_com_uso_entra_no_custo(self):
        """R4 (m8): response.failed com insufficient_quota e uso: a cobrança tem causa própria e o gasto conta."""
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'provedor': 'openai', 'modelo_preferido': None})
        ambiente = mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-sintetica-QZ7W'})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        resposta = {'id': 'resp_1', 'object': 'response', 'created_at': 0, 'model': 'gpt-6.1-sol', 'output': [], 'status': 'failed',
                    'error': {'code': 'insufficient_quota', 'message': 'You exceeded your current quota.'},
                    'parallel_tool_calls': True, 'tool_choice': 'auto', 'tools': [],
                    'usage': {'input_tokens': 1000, 'output_tokens': 300, 'total_tokens': 1300,
                              'input_tokens_details': {'cached_tokens': 200}, 'output_tokens_details': {'reasoning_tokens': 50}}}
        manager, conversa, final = self.perguntar(provedor_com_corpo('openai', sse({'type': 'response.failed', 'sequence_number': 1, 'response': resposta})))
        micro = custo.custo_da_chamada(self.root, 'gpt-6.1-sol', {'entrada_sem_cache': 800, 'cache_leitura': 200, 'saida': 300})['micro_brl']
        self.assertEqual(final['situacao']['causa'], 'cobranca_api')
        self.assertEqual(custo.gasto(self.root, None)['conta'], micro)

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
