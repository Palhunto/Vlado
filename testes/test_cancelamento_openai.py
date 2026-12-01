"""P94: a chamada da OpenAI cortada depois do primeiro evento (cancelada ou caída) gastou a entrada sem dizer o uso.

Antes (P90), ela virava ``uso_desconhecido`` e não entrava no teto nem na cota: cancelamentos em série gastavam sem contar. Agora entra por uma
ESTIMATIVA, marcada como tal em todo lugar (``uso_estimado`` no erro e na resposta, ``usoEstimado`` no evento, ``uso_estimado`` no registro
``api_uso_NNNN.json``, ``inclui_estimativa`` no valor da rodada) e nunca tomada por uso real:

- tokens por caracteres, pela constante do produto (3,5 por token, faixa de 3 a 4: ``medir_instrucoes_mesa``); imagem fora da contagem de
  caracteres, por um valor fixo; o raciocínio cifrado do histórico não conta;
- cache: se a conversa já teve chamada com uso real, a entrada total dela entra como leitura de cache e só o novo como entrada cheia;
- Anthropic cancelado fica FORA (a entrada já conta; a saída não): limite escrito, não mudança.

Sem rede, sem chave, sem chamada paga: provedores simulados e o SDK de verdade sobre um transporte HTTP falso.
"""
import json
import math
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace as NS
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
from agente_api_sintetico import AgenteSintetico  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador  # noqa: E402
import codex_apuracao  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import custo  # noqa: E402
from inferencia_api import ErroIA, Resposta, ServidorAPI, entrada_total_do_uso, uso_da_estimativa  # noqa: E402
import medir_instrucoes_mesa  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import provedor_openai  # noqa: E402
from provedor_openai import (CARACTERES_POR_TOKEN, FAIXA_CARACTERES_POR_TOKEN, TOKENS_POR_IMAGEM, ProvedorOpenAI,  # noqa: E402
                             estimar_entrada, estimativa_da_chamada)
import test_codex_integracao as integracao  # noqa: E402
from test_custo_chave_propria import A, ComChaves  # noqa: E402
import test_gasto_truncado as gt  # noqa: E402
from test_inferencia_api import Base as BaseLaco  # noqa: E402
from test_provedores_api import (APIConnectionError, ClienteAnthropic, ClienteOpenAI, EventosOpenAI, StreamAnthropic,  # noqa: E402
                                 gerar, mensagem_anthropic, resposta_openai)
from provedor_anthropic import ProvedorAnthropic  # noqa: E402

DELTA = lambda texto: NS(type='response.output_text.delta', delta=texto)  # noqa: E731
CRIADA = lambda: NS(type='response.created', response=resposta_openai([]))  # noqa: E731
MARGEM_ACIMA = 1.15  # a estimativa pode passar do uso real em até 15% (o texto mais leve da faixa: 4 caracteres por token; 3,5/4 = 1,14)


def pedido_de(historico, instrucoes='Regras.'):
    """O pedido como o provedor o monta (provedor_openai.ProvedorOpenAI.gerar), para contar o que ele conta."""
    return {'model': 'm', 'input': provedor_openai.converter(historico), 'max_output_tokens': 100, 'store': False, 'stream': True,
            'include': ['reasoning.encrypted_content'], 'instructions': instrucoes, 'tools': []}


def com_imagens(quantidade, tamanho=1_000_000):
    imagens = [{'mime': 'image/png', 'dados': 'A' * tamanho}] * quantidade
    return [{'papel': 'usuario', 'texto': 'Leia as páginas.'},
            {'papel': 'ferramenta', 'id': 'c1', 'texto': 'páginas', 'imagens': imagens}]


class ConstantesTest(unittest.TestCase):
    def test_a_constante_e_a_que_o_produto_ja_usa_e_a_faixa_esta_dita(self):
        self.assertEqual(CARACTERES_POR_TOKEN, 3.5)
        self.assertEqual(CARACTERES_POR_TOKEN, medir_instrucoes_mesa.CARACTERES_POR_TOKEN)
        self.assertEqual(FAIXA_CARACTERES_POR_TOKEN, tuple(sorted(medir_instrucoes_mesa.FAIXA)))
        self.assertEqual(FAIXA_CARACTERES_POR_TOKEN, (3.0, 4.0))

    def test_o_valor_fixo_por_imagem_e_um_inteiro_positivo_dito_em_um_so_lugar(self):
        self.assertIsInstance(TOKENS_POR_IMAGEM, int)
        self.assertEqual(TOKENS_POR_IMAGEM, 765)


class EstimativaTest(unittest.TestCase):
    def test_entrada_de_texto_e_o_json_do_pedido_por_caracteres_por_token(self):
        pedido = pedido_de([{'papel': 'usuario', 'texto': 'a' * 3500}])
        esperado = math.ceil(len(json.dumps(pedido, ensure_ascii=False)) / CARACTERES_POR_TOKEN)
        self.assertEqual(estimar_entrada(pedido), esperado)
        self.assertGreaterEqual(estimar_entrada(pedido), 1000)

    def test_pergunta_com_tres_paginas_em_imagem_conta_a_imagem_por_valor_fixo_e_nao_pelo_base64(self):
        """(A) O input convertido leva a imagem em base64: contar o JSON inteiro multiplicaria a conta por dezenas."""
        sem = estimar_entrada(pedido_de(com_imagens(0)))
        tres = estimar_entrada(pedido_de(com_imagens(3)))
        quatro = estimar_entrada(pedido_de(com_imagens(4)))
        ingenuo = math.ceil(len(json.dumps(pedido_de(com_imagens(3)), ensure_ascii=False)) / CARACTERES_POR_TOKEN)
        self.assertGreater(ingenuo, 800_000)  # o que a conta ingênua daria
        self.assertGreaterEqual(tres - sem, 3 * TOKENS_POR_IMAGEM)
        self.assertLess(tres - sem, 3 * TOKENS_POR_IMAGEM + 100)  # só o valor fixo e o esqueleto de cada imagem
        self.assertLess(tres, 3 * TOKENS_POR_IMAGEM + sem + 100)
        self.assertGreaterEqual(quatro - tres, TOKENS_POR_IMAGEM)
        self.assertLess(quatro - tres, TOKENS_POR_IMAGEM + 30)
        self.assertLess(tres * 100, ingenuo)  # dezenas de vezes menos que a conta ingênua
        # o tamanho do base64 não muda a conta
        self.assertEqual(estimar_entrada(pedido_de(com_imagens(3, 10))), tres)

    def test_o_raciocinio_cifrado_do_historico_nao_conta(self):
        def historico(cifrado):
            return [{'papel': 'usuario', 'texto': 'Pergunta.'},
                    {'papel': 'assistente', 'texto': 'Resposta.',
                     'opaco': [{'provedor': 'openai', 'item': {'type': 'reasoning', 'id': 'rs_1', 'encrypted_content': cifrado, 'summary': []}}]}]
        self.assertEqual(estimar_entrada(pedido_de(historico('x' * 200_000))), estimar_entrada(pedido_de(historico('y'))))

    def test_a_saida_e_o_texto_ja_entregue_por_caracteres_por_token(self):
        pedido = pedido_de([{'papel': 'usuario', 'texto': 'Pergunta.'}])
        self.assertEqual(estimativa_da_chamada(pedido, 700)['saida'], 200)
        self.assertEqual(estimativa_da_chamada(pedido, 0)['saida'], 0)
        self.assertEqual(estimativa_da_chamada(pedido, 7)['saida'], 2)
        self.assertEqual(estimativa_da_chamada(pedido, 7)['entrada_total'], estimar_entrada(pedido))

    def test_pedido_que_nao_se_mede_fica_desconhecido_como_antes(self):
        self.assertIsNone(estimativa_da_chamada({'input': {1, 2}}, 0))

    def test_margem_contra_o_uso_real_de_uma_chamada_igual_concluida(self):
        """O produto não tem como medir o uso real offline (nenhuma chamada paga), então a margem é dita contra a faixa do próprio produto:
        se o texto tem 3 caracteres por token (o denso) o uso real passa da estimativa; se tem 4 (o leve) a estimativa passa do uso real em
        até 15%. Nunca mais: uma pergunta que passaria com o uso real de uma chamada igual não é barrada por uma estimativa maior que isso."""
        sem_imagens = pedido_de([{'papel': 'usuario', 'texto': 'Qual foi o valor pago pelo contrato e quem assinou o aditivo? ' * 300}])
        caracteres = len(json.dumps(sem_imagens, ensure_ascii=False))
        for por_token in FAIXA_CARACTERES_POR_TOKEN + (CARACTERES_POR_TOKEN,):
            real = math.ceil(caracteres / por_token)  # o texto, sem as imagens (o valor fixo delas entra igual dos dois lados)
            with self.subTest(caracteres_por_token=por_token):
                self.assertLessEqual(estimar_entrada(sem_imagens), real * MARGEM_ACIMA)
                if por_token <= CARACTERES_POR_TOKEN:
                    self.assertLessEqual(estimar_entrada(sem_imagens), real + 1)  # no denso e no central: nunca acima do real
        # pela chamada concluída de verdade (SDK sobre transporte falso): a estimativa do pedido que o provedor montou, contra o uso dessa chamada
        # com o texto mais leve da faixa
        uso_leve = math.ceil(caracteres / FAIXA_CARACTERES_POR_TOKEN[1])
        final = {'id': 'resp_1', 'object': 'response', 'created_at': 0, 'model': 'gpt-6.1-sol', 'status': 'completed', 'output': [],
                 'parallel_tool_calls': True, 'tool_choice': 'auto', 'tools': [],
                 'usage': {'input_tokens': uso_leve, 'output_tokens': 5, 'total_tokens': uso_leve + 5, 'input_tokens_details': {'cached_tokens': 0},
                           'output_tokens_details': {'reasoning_tokens': 0}}}
        provedor = gt.provedor_com_corpo('openai', gt.sse({'type': 'response.completed', 'sequence_number': 1, 'response': final}))
        gravados = []
        original = provedor.cliente.responses.create
        provedor.cliente = NS(responses=NS(create=lambda **p: gravados.append(p) or original(**p)))
        concluida, _ = gerar(provedor, historico=[{'papel': 'usuario', 'texto': 'Qual foi o valor pago pelo contrato e quem assinou o aditivo? ' * 300}])
        self.assertEqual(concluida.uso['entrada'], uso_leve)
        estimativa = estimar_entrada(gravados[0])
        # o pedido do provedor leva as instruções e o esqueleto da chamada: o mesmo texto de antes mais um pouco; a margem vale contra o real
        # que o mesmo pedido teria na ponta leve da faixa
        real_do_pedido = math.ceil(len(json.dumps(gravados[0], ensure_ascii=False)) / FAIXA_CARACTERES_POR_TOKEN[1])
        self.assertLessEqual(estimativa, real_do_pedido * MARGEM_ACIMA)
        self.assertGreaterEqual(estimativa, math.ceil(len(json.dumps(gravados[0], ensure_ascii=False)) / FAIXA_CARACTERES_POR_TOKEN[0]) * 0.8)


class CacheTest(unittest.TestCase):
    def test_sem_chamada_anterior_tudo_e_entrada_cheia(self):
        for anterior in (None, 0):
            self.assertEqual(uso_da_estimativa({'entrada_total': 1000, 'saida': 20}, anterior),
                             {'entrada': 1000, 'saida': 20, 'cache_leitura': 0, 'entrada_sem_cache': 1000})

    def test_com_chamada_anterior_o_que_ela_tinha_de_entrada_vira_leitura_de_cache_e_so_o_novo_e_cheio(self):
        self.assertEqual(uso_da_estimativa({'entrada_total': 1000, 'saida': 20}, 800),
                         {'entrada': 1000, 'saida': 20, 'cache_leitura': 800, 'entrada_sem_cache': 200})

    def test_historico_menor_que_o_da_chamada_anterior_nunca_da_cache_acima_do_total(self):
        uso = uso_da_estimativa({'entrada_total': 500, 'saida': 0}, 800)
        self.assertEqual((uso['cache_leitura'], uso['entrada_sem_cache']), (500, 0))

    def test_o_cache_separa_as_mesmas_fichas_e_nao_cria_nem_perde_nenhuma(self):
        sem = uso_da_estimativa({'entrada_total': 100_000, 'saida': 0}, None)
        com = uso_da_estimativa({'entrada_total': 100_000, 'saida': 0}, 90_000)
        self.assertEqual(custo.tokens_totais(sem), custo.tokens_totais(com))  # as mesmas fichas, só separadas (o teto de tokens vê o mesmo total)

    def test_entrada_total_do_uso_real_de_cada_provedor(self):
        openai = provedor_openai.uso_da_resposta(NS(input_tokens=800, output_tokens=9, input_tokens_details=NS(cached_tokens=500),
                                                    output_tokens_details=NS(reasoning_tokens=0)))
        self.assertEqual(entrada_total_do_uso(openai), 800)
        anthropic = {'entrada': 100, 'entrada_sem_cache': 100, 'cache_leitura': 500, 'cache_escrita': 50, 'saida': 7}
        self.assertEqual(entrada_total_do_uso(anthropic), 650)
        self.assertEqual(entrada_total_do_uso({}), 0)
        self.assertEqual(entrada_total_do_uso({'entrada': 5}), 5)
        self.assertEqual(entrada_total_do_uso(None), 0)


class ProvedorTest(unittest.TestCase):
    def rodar(self, eventos, cancelado=lambda: False):
        cliente = ClienteOpenAI(eventos)
        resultado = gerar(ProvedorOpenAI('k', cliente=cliente), cancelado=cancelado)
        return resultado, cliente.kwargs

    def apos(self, n):
        estado = {'n': 0}

        def cancelado():
            estado['n'] += 1
            return estado['n'] > n
        return cancelado

    def test_cancelar_depois_de_texto_recebido_conta_a_entrada_e_a_saida_estimadas_e_marca(self):
        eventos = EventosOpenAI([DELTA('Parcial'), DELTA(' mais')])
        (resposta, deltas), pedido = self.rodar(eventos, cancelado=self.apos(1))  # o primeiro evento passa, o segundo encontra o cancelamento
        self.assertTrue(eventos.closed)
        self.assertEqual(deltas, ['Parcial'])
        self.assertEqual((resposta.uso, resposta.uso_desconhecido, resposta.uso_parcial), ({}, True, False))  # nunca como uso real
        self.assertEqual(resposta.uso_estimado, {'entrada_total': estimar_entrada(pedido), 'saida': math.ceil(len('Parcial') / CARACTERES_POR_TOKEN)})

    def test_cancelar_no_primeiro_evento_conta_a_entrada_e_saida_zero(self):
        (resposta, _), pedido = self.rodar(EventosOpenAI([CRIADA()]), cancelado=lambda: True)
        self.assertEqual(resposta.uso_estimado, {'entrada_total': estimar_entrada(pedido), 'saida': 0})
        self.assertTrue(resposta.uso_desconhecido)

    def test_queda_no_meio_do_fluxo_conta_a_entrada_e_o_texto_recebido(self):
        eventos = gt.EventosQueCai([CRIADA(), DELTA('Pr')], APIConnectionError('queda no meio'))
        cliente = ClienteOpenAI(eventos)
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorOpenAI('k', cliente=cliente))
        erro = ctx.exception
        self.assertEqual((erro.codigo, erro.uso, erro.uso_desconhecido), ('conexao', None, True))
        self.assertEqual(erro.uso_estimado, {'entrada_total': estimar_entrada(cliente.kwargs), 'saida': math.ceil(2 / CARACTERES_POR_TOKEN)})

    def test_streaming_que_termina_sem_resposta_final_conta_a_entrada(self):
        cliente = ClienteOpenAI(EventosOpenAI([CRIADA()]))
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorOpenAI('k', cliente=cliente))
        self.assertEqual((ctx.exception.codigo, ctx.exception.uso_desconhecido), ('incompleta', True))
        self.assertEqual(ctx.exception.uso_estimado, {'entrada_total': estimar_entrada(cliente.kwargs), 'saida': 0})

    def test_antes_do_primeiro_evento_fica_como_hoje_e_anotado(self):
        """A página pública da OpenAI não diz se a entrada é cobrada quando a conexão cai ou se cancela antes do primeiro evento (as páginas do
        guia de streaming, do guia de segundo plano, da referência de cancelamento e dos códigos de erro, lidas em 01/12/2026, calam sobre
        cobrança): nada é estimado, como antes."""
        for eventos, codigo in ((gt.EventosQueCai([], APIConnectionError('queda ao abrir')), 'conexao'), (EventosOpenAI([]), 'incompleta')):
            with self.subTest(codigo=codigo):
                with self.assertRaises(ErroIA) as ctx:
                    gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(eventos)), cancelado=lambda: True)
                erro = ctx.exception
                self.assertEqual((erro.codigo, erro.uso, erro.uso_desconhecido, erro.uso_estimado), (codigo, None, False, None))

    def test_com_uso_real_nunca_se_estima(self):
        final = resposta_openai([NS(type='message', content=[NS(type='output_text', text='Pronto.')])])
        (resposta, _), _ = self.rodar(EventosOpenAI([NS(type='response.completed', response=final)]), cancelado=lambda: True)
        self.assertEqual((resposta.uso_estimado, resposta.uso_desconhecido), (None, False))
        queda = gt.EventosQueCai([NS(type='response.completed', response=final)], APIConnectionError('queda depois do fim'))
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(queda)))
        self.assertEqual((ctx.exception.uso_estimado, ctx.exception.uso_desconhecido), (None, False))
        (resposta, _), _ = self.rodar(EventosOpenAI([NS(type='response.completed', response=final)]))
        self.assertIsNone(resposta.uso_estimado)

    def test_falha_informada_pela_api_sem_uso_nao_e_estimada(self):
        eventos = EventosOpenAI([CRIADA(), NS(type='error', code='server_error', message='falhou')])
        with self.assertRaises(ErroIA) as ctx:
            gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(eventos)))
        self.assertEqual((ctx.exception.uso_estimado, ctx.exception.uso_desconhecido), (None, False))

    def test_anthropic_cancelado_fica_fora_a_entrada_ja_conta_e_a_saida_nao_e_estimada(self):
        """Limite escrito: o instantâneo do Anthropic traz a entrada (``uso_parcial``); a saída só conta o que o message_delta já trouxe."""
        final = mensagem_anthropic([NS(type='text', text='Par')], stop=None)
        resposta, _ = gerar(ProvedorAnthropic('k', cliente=ClienteAnthropic(StreamAnthropic([NS(type='text', text='P')], final))), cancelado=lambda: True)
        self.assertEqual((resposta.uso_parcial, resposta.uso_estimado, resposta.uso_desconhecido), (True, None, False))


class LacoTest(BaseLaco):
    """O laço: a estimativa sai como UM evento de uso marcado, nunca como uso real nem como desconhecido, e o cache vem da conversa."""

    def esperar_turno(self, thread):
        recebidas = []
        while True:
            mensagem = self.mensagens.get(timeout=5)
            recebidas.append(mensagem)
            if mensagem['method'] == 'turn/completed':
                break
        self.servidor.threads[thread].ocioso.wait(5)
        return [m['params'] for m in recebidas if m['method'] == 'item/usage']

    def um_turno(self, thread):
        self.turno(thread)
        return self.esperar_turno(thread)

    def test_erro_com_estimativa_emite_um_uso_estimado_sem_desconhecido_e_levanta_o_mesmo_erro(self):
        erro = ErroIA('Falha de conexão.', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 1000, 'saida': 20})
        self.provedor.roteiro = [erro]
        thread = self.iniciar_thread()
        self.turno(thread)
        recebidas = []
        while True:
            recebidas.append(self.mensagens.get(timeout=5))
            if recebidas[-1]['method'] == 'turn/completed':
                break
        usos = [m['params'] for m in recebidas if m['method'] == 'item/usage']
        self.assertEqual(len(usos), 1)
        self.assertEqual(usos[0]['uso'], {'entrada': 1000, 'saida': 20, 'cache_leitura': 0, 'entrada_sem_cache': 1000})
        self.assertEqual((usos[0]['usoEstimado'], usos[0]['modelo'], usos[0]['chavePropria']), (True, 'modelo-sintetico', False))
        self.assertNotIn('usoDesconhecido', usos[0])
        self.assertNotIn('usoParcial', usos[0])
        turno = recebidas[-1]['params']['turn']
        self.assertEqual((turno['status'], turno['error']['message'], turno['error']['codexErrorInfo']), ('failed', str(erro), 'conexao'))

    def test_resposta_cancelada_com_estimativa_sai_marcada_e_sem_uso_real(self):
        self.provedor.roteiro = [Resposta('', (), {}, 'm', uso_desconhecido=True, uso_estimado={'entrada_total': 300, 'saida': 0})]
        self.turno(self.iniciar_thread())
        uso = self.proxima('item/usage')['params']
        self.assertEqual((uso['uso']['entrada_sem_cache'], uso['uso']['saida'], uso['usoEstimado'], 'usoDesconhecido' in uso), (300, 0, True, False))

    def test_cache_com_chamada_anterior_de_uso_real_na_mesma_conversa(self):
        """(B) A entrada total que a chamada anterior tinha entra como leitura de cache e só o novo como entrada cheia."""
        real = {'entrada': 800, 'entrada_sem_cache': 300, 'cache_leitura': 500, 'saida': 10}
        estimativa = ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 1000, 'saida': 4})
        pequena = ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 500, 'saida': 0})
        self.provedor.roteiro = [Resposta('Ok.', (), real, 'm'), estimativa, estimativa, pequena]
        thread = self.iniciar_thread()
        self.assertEqual(len(self.um_turno(thread)), 1)  # o uso real
        segundo = self.um_turno(thread)[0]
        self.assertEqual((segundo['uso']['cache_leitura'], segundo['uso']['entrada_sem_cache'], segundo['uso']['entrada']), (800, 200, 1000))
        terceiro = self.um_turno(thread)[0]  # a estimativa não vira a "chamada anterior": a referência continua a do uso real
        self.assertEqual((terceiro['uso']['cache_leitura'], terceiro['uso']['entrada_sem_cache']), (800, 200))
        quarto = self.um_turno(thread)[0]  # entrada menor que a anterior: o cache nunca passa do total
        self.assertEqual((quarto['uso']['cache_leitura'], quarto['uso']['entrada_sem_cache']), (500, 0))

    def test_sem_chamada_anterior_de_uso_real_tudo_e_entrada_cheia_e_uso_parcial_ou_desconhecido_nao_serve_de_referencia(self):
        parcial = ErroIA('queda', codigo='conexao', uso={'entrada_sem_cache': 900, 'saida': 1}, uso_parcial=True, modelo='m')
        desconhecido = ErroIA('queda', codigo='conexao', uso_desconhecido=True)
        estimativa = ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 1000, 'saida': 4})
        self.provedor.roteiro = [parcial, desconhecido, estimativa]
        thread = self.iniciar_thread()
        self.um_turno(thread)
        self.um_turno(thread)
        uso = self.um_turno(thread)[0]['uso']
        self.assertEqual((uso['cache_leitura'], uso['entrada_sem_cache']), (0, 1000))

    def test_a_chamada_cortada_sai_uma_vez_so(self):
        self.provedor.roteiro = [ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 10, 'saida': 1})]
        thread = self.iniciar_thread()
        self.assertEqual(len(self.um_turno(thread)), 1)


class ChavePropriaTest(ComChaves):
    """A estimativa vai com a chave que pagou a chamada: a da própria redação ou a do serviço, como o uso real."""

    def estimar(self, redacao):
        self.provedor.roteiro = [ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 100, 'saida': 0})]
        thread = self.iniciar_thread()
        params = {'threadId': thread, 'input': [{'type': 'text', 'text': 'Pergunta sintética.'}]}
        if redacao:
            params['redacao'] = redacao
        self.servidor.call('turn/start', params)
        uso = self.proxima('item/usage')['params']
        self.proxima('turn/completed')
        return uso['chavePropria'], uso['usoEstimado']

    def test_a_estimativa_diz_qual_chave_pagou(self):
        self.assertEqual(self.estimar(A), (True, True))
        self.assertEqual(self.estimar(None), (False, True))


# -- ponta a ponta: o SDK de verdade sobre um transporte falso, a Mesa de verdade ---------------------------------------------------------
class PontaAPontaTest(unittest.TestCase):
    PERGUNTA = 'Pergunta técnica sintética.'

    def setUp(self):
        temp, self.root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'provedor': 'openai', 'modelo_preferido': None})
        ambiente = mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-sintetica-QZ7W'})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def corpo_cortado(self, texto='Parcial'):
        import httpx2

        def cortado():
            yield gt.sse({'type': 'response.created', 'sequence_number': 0, 'response': {'id': 'resp_1', 'object': 'response', 'created_at': 0, 'model': 'gpt-6.1-sol',
                                                                                          'status': 'in_progress', 'output': [], 'parallel_tool_calls': True,
                                                                                          'tool_choice': 'auto', 'tools': []}},
                         {'type': 'response.output_text.delta', 'sequence_number': 1, 'item_id': 'msg_1', 'output_index': 0, 'content_index': 0,
                          'delta': texto, 'logprobs': []})
            raise httpx2.ReadError('queda no meio do fluxo')
        return cortado

    def perguntar(self, gravados, texto='Parcial'):
        provedor = gt.provedor_com_corpo('openai', self.corpo_cortado(texto))
        original = provedor.cliente.responses.create
        provedor.cliente = NS(responses=NS(create=lambda **p: gravados.append(p) or original(**p)))
        agente = AgenteSintetico('openai', falhas={('inventario', 0): provedor})
        manager = Conversas(self.root, lambda root, callback: ServidorAPI(root, callback, criar_provedor=lambda inf, chave: agente))
        self.addCleanup(encerrar_gerenciador, manager)
        conversa = manager.perguntar({'caso': 'alpha', 'pergunta': self.PERGUNTA})['conversa']
        return manager, conversa, aguardar_fim(manager, conversa, 60)

    def test_queda_no_meio_do_fluxo_entra_no_custo_na_cota_e_no_valor_da_rodada_como_estimativa(self):
        gravados = []
        manager, conversa, final = self.perguntar(gravados)
        ctx = manager.contexts[conversa]
        esperado = uso_da_estimativa({'entrada_total': estimar_entrada(gravados[0]), 'saida': math.ceil(len('Parcial') / CARACTERES_POR_TOKEN)})
        registros = list((ctx['run'] / 'saidas').glob('api_uso_*.json'))
        self.assertEqual(len(registros), 1)  # uma vez, nunca duas
        registro = ler_json(registros[0])
        self.assertEqual((registro['uso'], registro['uso_estimado']), (esperado, True))
        self.assertNotIn('uso_desconhecido', registro)
        self.assertNotIn('uso_parcial', registro)
        micro = custo.custo_da_chamada(self.root, registro['modelo'], esperado)['micro_brl']
        self.assertGreater(micro, 0)
        self.assertEqual(registro['custo']['micro_brl'], micro)
        self.assertEqual(ctx['meta']['custo_micro_brl'], micro)
        self.assertEqual(custo.gasto(self.root, None)['conta'], micro)  # a cota do mês conta
        da_rodada = ctx['meta']['custo_por_rodada'][ctx['meta']['rodada']]
        self.assertEqual((da_rodada['micro'], da_rodada['estimado_micro']), (micro, micro))
        publico = codex_apuracao.custos_publicos(ctx['meta'])[ctx['meta']['rodada']]
        self.assertTrue(publico['inclui_estimativa'])
        self.assertEqual(final['estado'], 'erro')  # a queda continua sendo erro

    def test_o_teto_por_pergunta_e_a_cota_do_mes_param_a_pergunta_pela_estimativa(self):
        gravados = []
        self.perguntar(gravados)  # a medida: o que a estimativa dá para esta pergunta
        medido = custo.custo_da_chamada(self.root, 'gpt-6.1-sol', uso_da_estimativa(
            {'entrada_total': estimar_entrada(gravados[0]), 'saida': math.ceil(len('Parcial') / CARACTERES_POR_TOKEN)}))['micro_brl']
        self.setUp()
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'limites': {'tokens_por_consulta': 100, 'tokens_por_dia': None}})
        manager, conversa, final = self.perguntar([])
        self.assertEqual((final['estado'], final['situacao']['causa']), ('interrompido', 'limite_consulta'))
        self.setUp()
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'orcamento': {
            'mensal_por_conta_brl': medido / 2_000_000, 'estimativa_minima_tokens': {'entrada': 1, 'saida': 1}}})
        manager, conversa, final = self.perguntar([])
        self.assertEqual(final['situacao']['causa'], 'limite_cota_conta')

    def test_tres_cancelamentos_em_serie_somam_tres_estimativas_na_cota(self):
        """O caso que o dono quer fechar: perguntas canceladas em sequência gastavam sem contar."""
        manager, conversa, _ = self.perguntar([])
        micro = ler_json(next((manager.contexts[conversa]['run'] / 'saidas').glob('api_uso_*.json')))['custo']['micro_brl']
        self.assertGreater(micro, 0)
        config = ler_json(self.root / 'configuracao.json')
        # a cota do mês cobre duas e meia: a terceira a estoura (cada pergunta cancelada gasta o mesmo, a mesma entrada)
        escrever_json(self.root / 'configuracao.json', {**config, 'orcamento': {
            'mensal_por_conta_brl': micro * 2.5 / 1_000_000, 'estimativa_minima_tokens': {'entrada': 1, 'saida': 1}}})
        _, _, segunda = self.perguntar([])
        _, _, terceira = self.perguntar([])
        self.assertNotEqual(segunda['situacao']['causa'], 'limite_cota_conta')
        self.assertEqual(terceira['situacao']['causa'], 'limite_cota_conta')
        self.assertAlmostEqual(custo.gasto(self.root, None)['conta'], 3 * micro, delta=micro * 0.02)


if __name__ == '__main__':
    unittest.main()
