"""P94: a chamada da OpenAI cortada depois do primeiro evento (cancelada ou caída) gastou a entrada sem dizer o uso.

Antes (P90), ela virava ``uso_desconhecido`` e não entrava no teto nem na cota: cancelamentos em série gastavam sem contar. Agora entra por uma
ESTIMATIVA, marcada como tal em todo lugar (``uso_estimado`` no erro e na resposta, ``usoEstimado`` no evento, ``uso_estimado`` no registro
``api_uso_NNNN.json``, ``inclui_estimativa`` no valor da rodada) e nunca tomada por uso real:

- tokens por caracteres do que o modelo lê (textos, argumentos, saídas, instruções e definição das ferramentas, nunca o JSON em volta), pela constante do produto (3,5 por token, faixa de 3 a 4: ``medir_instrucoes_mesa``); imagem fora da contagem de
  caracteres, pelo menor valor que a página de visão da OpenAI dá para as dimensões dela; o raciocínio cifrado do histórico não conta;
- cache: a entrada total da última chamada da conversa com uso real ou estimado entra como leitura de cache e só o novo como entrada cheia;
- onde se soma o uso (mês, ``uso_tokens``) a parte estimada fica marcada, e a faixa da próxima estimativa de custo não a recebe;
- Anthropic cancelado fica FORA (a entrada já conta; a saída não): limite escrito, não mudança.

Sem rede, sem chave, sem chamada paga: provedores simulados e o SDK de verdade sobre um transporte HTTP falso.
"""
import base64
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib
from types import SimpleNamespace as NS
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
from agente_api_sintetico import AgenteSintetico  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador  # noqa: E402
import cenario_redacoes as cenario  # noqa: E402
import codex_apuracao  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import continuidade  # noqa: E402
import custo  # noqa: E402
from inferencia_api import ErroIA, Resposta, ServidorAPI, entrada_total_do_uso, uso_da_estimativa  # noqa: E402
import medir_instrucoes_mesa  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import provedor_openai  # noqa: E402
from provedor_openai import (CARACTERES_POR_TOKEN, FAIXA_CARACTERES_POR_TOKEN, TOKENS_DA_IMAGEM_SEM_MEDIDA, ProvedorOpenAI,  # noqa: E402
                             estimar_entrada, estimativa_da_chamada, tokens_da_imagem)
import test_codex_integracao as integracao  # noqa: E402
from test_custo_chave_propria import A, ComChaves  # noqa: E402
import test_gasto_truncado as gt  # noqa: E402
from test_inferencia_api import Base as BaseLaco  # noqa: E402
from test_provedores_api import (APIConnectionError, ClienteAnthropic, ClienteOpenAI, EventosOpenAI, StreamAnthropic,  # noqa: E402
                                 gerar, mensagem_anthropic, resposta_openai)
from provedor_anthropic import ProvedorAnthropic  # noqa: E402

DELTA = lambda texto: NS(type='response.output_text.delta', delta=texto)  # noqa: E731
CRIADA = lambda: NS(type='response.created', response=resposta_openai([]))  # noqa: E731
MARGEM_ACIMA = 1.15  # a estimativa pode passar do conteúdo em tokens em até 15% (o texto mais leve da faixa: 4 caracteres por token; 4/3,5 = 1,143)
FERRAMENTA_CONTADA = {'name': 'consultar_acervo', 'description': 'Consulta o acervo.', 'parameters': {'type': 'object', 'properties': {'acao': {'type': 'string'}}}}


def pedido_de(historico, instrucoes='Regras.'):
    """O pedido como o provedor o monta (provedor_openai.ProvedorOpenAI.gerar), para contar o que ele conta."""
    return {'model': 'm', 'input': provedor_openai.converter(historico), 'max_output_tokens': 100, 'store': False, 'stream': True,
            'include': ['reasoning.encrypted_content'], 'instructions': instrucoes, 'tools': []}


def pedido_contado():
    """(pedido que o provedor monta, caracteres do conteúdo contados à mão sobre o histórico neutro): a conta do teste não usa nada da estimativa."""
    instrucoes = 'Regras: "cite" a fonte.'
    pergunta = 'Qual foi o valor pago? Veja o "Contrato" 12.\n' * 200
    saida = 'linha 1\nlinha "2"\n{"valor": 10}\n' * 300
    historico = [{'papel': 'usuario', 'texto': pergunta},
                 {'papel': 'assistente', 'texto': 'Vou ler.',
                  'opaco': [{'provedor': 'openai', 'item': {'type': 'reasoning', 'id': 'rs_1', 'encrypted_content': 'z' * 5000,
                                                            'summary': [{'type': 'summary_text', 'text': 'Resumo.'}]}}],
                  'chamadas': [{'id': 'call_1', 'nome': 'consultar_acervo', 'argumentos': {'acao': 'ler', 'referencia': 'r1'}}]},
                 {'papel': 'ferramenta', 'id': 'call_1', 'texto': saida}]
    cliente = ClienteOpenAI(EventosOpenAI([NS(type='response.completed', response=resposta_openai([]))]))
    ProvedorOpenAI('k', cliente=cliente).gerar(modelo='m', instrucoes=instrucoes, historico=historico, ferramentas=[FERRAMENTA_CONTADA],
                                               max_tokens=100, ao_texto=lambda delta: None, cancelado=lambda: False)
    lidos = (instrucoes, pergunta, 'Resumo.', 'Vou ler.', 'consultar_acervo', '{"acao": "ler", "referencia": "r1"}', saida,
             'consultar_acervo', 'Consulta o acervo.', '{"type":"object","properties":{"acao":{"type":"string"}}}')
    return cliente.kwargs, sum(len(texto) for texto in lidos)


def png(largura, altura, enchimento=0):
    """Um PNG com o cabeçalho de verdade (assinatura e IHDR); o resto é enchimento (a conta lê só o cabeçalho)."""
    ihdr = struct.pack('>IIBBBBB', largura, altura, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + ihdr + struct.pack('>I', zlib.crc32(b'IHDR' + ihdr)) + b'\0' * enchimento


def jpeg(largura, altura, enchimento=0):
    """Um JPEG com APP0 e SOF0 de verdade; o resto é enchimento."""
    app0 = b'\xff\xe0' + struct.pack('>H', 16) + b'JFIF\0' + b'\x01\x01\0\0\x01\0\x01\0\0'
    sof0 = b'\xff\xc0' + struct.pack('>HBHHB', 17, 8, altura, largura, 3) + b'\0' * 9
    return b'\xff\xd8' + app0 + sof0 + b'\0' * enchimento


def imagem(largura, altura, enchimento=0, formato=png):
    return {'mime': 'image/png' if formato is png else 'image/jpeg', 'dados': base64.b64encode(formato(largura, altura, enchimento)).decode('ascii')}


def com_imagens(quantidade, largura=893, altura=1263, enchimento=1_000_000):
    """Uma pergunta com ``quantidade`` páginas em imagem; 893 x 1263 é o que o produto manda de uma página A4 de PDF (zoom 1,5)."""
    return [{'papel': 'usuario', 'texto': 'Leia as páginas.'},
            {'papel': 'ferramenta', 'id': 'c1', 'texto': 'páginas', 'imagens': [imagem(largura, altura, enchimento)] * quantidade}]


class ConstantesTest(unittest.TestCase):
    def test_a_constante_e_a_que_o_produto_ja_usa_e_a_faixa_esta_dita(self):
        self.assertEqual(CARACTERES_POR_TOKEN, 3.5)
        self.assertEqual(CARACTERES_POR_TOKEN, medir_instrucoes_mesa.CARACTERES_POR_TOKEN)
        self.assertEqual(FAIXA_CARACTERES_POR_TOKEN, tuple(sorted(medir_instrucoes_mesa.FAIXA)))
        self.assertEqual(FAIXA_CARACTERES_POR_TOKEN, (3.0, 4.0))

    def test_a_imagem_e_contada_pelo_menor_valor_que_a_pagina_de_visao_da_openai_da_para_as_suas_dimensoes(self):
        """A página (guia de imagens e visão, lida em 01/12/2026) não nomeia gpt-6.1-sol, o modelo da tabela do produto: nenhuma regra é a dele, e vale a
        MENOR das que ela dá (ladrilhos de gpt-5.1: 70 + 140 por ladrilho; de gpt-4o e gpt-4.1: 85 + 170; patches de 32 px a 1,2, no máximo 2500)."""
        # página A4 de PDF como o produto a renderiza (zoom 1,5): 893 x 1263. Ladrilhos: o lado menor passa de 768 e vai a 768, o outro a
        # floor(1263 * 768 / 893) = 1086; 2 x 3 = 6 ladrilhos. gpt-5.1: 70 + 6 x 140 = 910; gpt-4o: 85 + 6 x 170 = 1105; patches: 28 x 40 = 1120 x 1,2 = 1344.
        self.assertEqual(tokens_da_imagem(893, 1263), 910)
        self.assertEqual(tokens_da_imagem(1024, 1024), 630)  # 2 x 2 ladrilhos: 70 + 4 x 140 (o 765 de 85 + 4 x 170 é o de gpt-4o, não o menor)
        self.assertEqual(tokens_da_imagem(4000, 3000), 630)  # cabe em 2048 x 1536, o menor lado vai a 768: 1024 x 768, 4 ladrilhos
        self.assertEqual(tokens_da_imagem(300, 300), 120)  # 1 ladrilho dá 210; 10 x 10 patches x 1,2 dão 120
        self.assertEqual(TOKENS_DA_IMAGEM_SEM_MEDIDA, 210)  # um ladrilho da regra mais baixa: 70 + 140

    def test_as_dimensoes_saem_do_cabecalho_do_png_e_do_jpeg_e_o_que_nao_se_le_vale_o_minimo_sem_medida(self):
        for formato in (png, jpeg):
            with self.subTest(formato=formato.__name__):
                pedido = pedido_de([{'papel': 'ferramenta', 'id': 'c1', 'texto': 't', 'imagens': [imagem(893, 1263, 5000, formato)]}])
                sem = pedido_de([{'papel': 'ferramenta', 'id': 'c1', 'texto': 't'}])
                self.assertEqual(provedor_openai._dimensoes(pedido['input'][0]['output'][1]['image_url']), (893, 1263))
                self.assertEqual(estimar_entrada(pedido) - estimar_entrada(sem), 910)  # só os tokens da imagem: o envelope não conta
        for ilegivel in ('data:image/png;base64,' + 'A' * 100, 'data:image/png;base64,###', 'data:image/jpeg;base64,/9j/', 'sem virgula', None, 5):
            with self.subTest(ilegivel=ilegivel):
                self.assertIsNone(provedor_openai._dimensoes(ilegivel))
        sem_medida = {'type': 'input_image', 'image_url': 'data:image/png;base64,' + 'A' * 100}
        diferenca = estimar_entrada({'input': [{'content': [sem_medida]}]}) - estimar_entrada({'input': [{'content': []}]})
        self.assertEqual(diferenca, TOKENS_DA_IMAGEM_SEM_MEDIDA)


class EstimativaTest(unittest.TestCase):
    def test_a_entrada_e_o_conteudo_que_o_modelo_le_e_nao_o_json_do_pedido(self):
        pedido, conteudo = pedido_contado()
        self.assertEqual(estimar_entrada(pedido), math.ceil(conteudo / CARACTERES_POR_TOKEN))
        # o JSON do mesmo pedido, já sem o raciocínio cifrado, é bem maior que o conteúdo: não é ele que se conta
        self.assertGreater(len(json.dumps(pedido, ensure_ascii=False)) - 5000, conteudo * 1.1)

    def test_pergunta_com_tres_paginas_em_imagem_conta_a_imagem_pelas_dimensoes_e_nao_pelo_base64(self):
        """(A) O input convertido leva a imagem em base64: contar o JSON inteiro multiplicaria a conta por dezenas."""
        sem = estimar_entrada(pedido_de(com_imagens(0)))
        tres = estimar_entrada(pedido_de(com_imagens(3)))
        quatro = estimar_entrada(pedido_de(com_imagens(4)))
        ingenuo = math.ceil(len(json.dumps(pedido_de(com_imagens(3)), ensure_ascii=False)) / CARACTERES_POR_TOKEN)
        self.assertGreater(ingenuo, 800_000)  # o que a conta ingênua daria (três imagens de 1 MB em base64)
        self.assertEqual((tres - sem, quatro - tres), (3 * 910, 910))  # só os tokens das páginas
        self.assertLess(tres * 100, ingenuo)  # dezenas de vezes menos que a conta ingênua
        # o tamanho do arquivo não muda a conta: só as dimensões
        self.assertEqual(estimar_entrada(pedido_de(com_imagens(3, enchimento=10))), tres)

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

    def test_a_margem_que_sobra_e_a_da_razao_de_caracteres_por_token(self):
        """O uso real não se mede offline (nenhuma chamada paga, nenhum tokenizador): a margem é dita contra uma conta independente do conteúdo, na
        faixa do próprio produto. Com 3,5 caracteres por token a estimativa é o conteúdo; com 3 (denso) fica 14% abaixo; com 4 (leve) fica 14%
        acima, e nunca mais que isso: uma pergunta que passaria com o uso de uma chamada igual não é barrada por estimativa maior."""
        pedido, conteudo = pedido_contado()
        estimativa = estimar_entrada(pedido)
        for por_token, desvio in ((FAIXA_CARACTERES_POR_TOKEN[0], -1 / 7), (CARACTERES_POR_TOKEN, 0.0), (FAIXA_CARACTERES_POR_TOKEN[1], 1 / 7)):
            with self.subTest(caracteres_por_token=por_token):
                self.assertAlmostEqual(estimativa / (conteudo / por_token) - 1, desvio, delta=0.002)
        self.assertLessEqual(estimativa, conteudo / FAIXA_CARACTERES_POR_TOKEN[1] * MARGEM_ACIMA)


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

    def test_argumentos_de_ferramenta_e_texto_de_recusa_ja_recebidos_contam_na_saida_sem_ir_para_a_tela(self):
        """A etapa que a chamada grava viaja nos argumentos de ``consultar_acervo``: cortada ali, a saída recebida não é zero."""
        eventos = EventosOpenAI([NS(type='response.function_call_arguments.delta', delta='x' * 70),
                                 NS(type='response.refusal.delta', delta='y' * 35), DELTA('Parcial'), DELTA('fim')])
        (resposta, deltas), _ = self.rodar(eventos, cancelado=self.apos(3))
        self.assertEqual(deltas, ['Parcial'])
        self.assertEqual(resposta.uso_estimado['saida'], math.ceil((70 + 35 + len('Parcial')) / CARACTERES_POR_TOKEN))

    def test_cancelar_junto_com_falha_informada_pela_api_e_a_mesma_falha_sem_estimativa(self):
        falha = NS(type='response.failed', response=NS(error=NS(code='server_error', message='falhou'), usage=None, model='m'))
        erro = NS(type='error', code='server_error', message='falhou')
        limite = NS(type='error', code='rate_limit_exceeded', message='devagar')
        for evento, codigo in ((falha, None), (erro, None), (limite, 'limite')):
            with self.subTest(evento=evento.type, codigo=codigo):
                vistos = []
                for cancelado in (lambda: False, self.apos(1)):
                    eventos = EventosOpenAI([CRIADA(), evento])
                    with self.assertRaises(ErroIA) as ctx:
                        gerar(ProvedorOpenAI('k', cliente=ClienteOpenAI(eventos)), cancelado=cancelado)
                    e = ctx.exception
                    vistos.append((e.codigo, str(e), e.uso, e.uso_desconhecido, e.uso_estimado))
                self.assertEqual(vistos[0], vistos[1])
                self.assertEqual((vistos[1][0], vistos[1][2:]), (codigo, (None, False, None)))
                self.assertTrue(eventos.closed)
        # a falha que vem com uso continua sendo o uso conhecido, com o cancelamento pendente
        com_uso = NS(type='response.failed', response=resposta_openai([], status='failed'))
        (resposta, _), _ = self.rodar(EventosOpenAI([com_uso]), cancelado=lambda: True)
        self.assertEqual((resposta.uso['entrada'], resposta.uso_estimado, resposta.uso_desconhecido), (20, None, False))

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
        uso, = self.um_turno(self.iniciar_thread())  # espera o turno acabar: a pasta temporária não se apaga com ele gravando o histórico
        self.assertEqual((uso['uso']['entrada_sem_cache'], uso['uso']['saida'], uso['usoEstimado'], 'usoDesconhecido' in uso), (300, 0, True, False))

    def test_o_laco_emite_a_estimativa_toda_como_entrada_cheia_e_a_referencia_do_cache_e_do_registro(self):
        """(B) O laço não guarda referência de cache: ela vem do último api_uso gravado (Conversas._uso), que sobrevive a um reinício do servidor.
        Aqui, mesmo depois de uma chamada com uso real na mesma thread, o evento da estimativa traz tudo como entrada cheia."""
        real = {'entrada': 800, 'entrada_sem_cache': 300, 'cache_leitura': 500, 'saida': 10}
        estimativa = ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 1000, 'saida': 4})
        self.provedor.roteiro = [Resposta('Ok.', (), real, 'm'), estimativa]
        thread = self.iniciar_thread()
        self.assertEqual(len(self.um_turno(thread)), 1)
        uso = self.um_turno(thread)[0]['uso']
        self.assertEqual((uso['cache_leitura'], uso['entrada_sem_cache'], uso['entrada']), (0, 1000, 1000))

    def test_a_chamada_cortada_sai_uma_vez_so(self):
        self.provedor.roteiro = [ErroIA('queda', codigo='conexao', uso_desconhecido=True, uso_estimado={'entrada_total': 10, 'saida': 1})]
        thread = self.iniciar_thread()
        self.assertEqual(len(self.um_turno(thread)), 1)


class ReferenciaDoCacheTest(unittest.TestCase):
    """(B) A referência do cache é lida dos registros gravados em disco, não da memória: depois de um reinício do servidor a estimativa não pode contar o
    histórico inteiro a preço cheio (isso erraria para CIMA)."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_ = Path(temp.name)
        (self.run_ / 'saidas').mkdir()

    def gravar(self, numero, registro):
        escrever_json(self.run_ / 'saidas' / f'api_uso_{numero:04}.json', registro)

    REAL = {'numero': 1, 'uso': {'entrada': 800, 'saida': 10, 'entrada_sem_cache': 300, 'cache_leitura': 500, 'cache_escrita': 0}}

    def test_o_ultimo_uso_real_gravado_e_a_referencia(self):
        self.gravar(1, self.REAL)
        self.gravar(2, {'numero': 2, 'uso': {'entrada_sem_cache': 150, 'cache_leitura': 1000, 'saida': 3}})
        self.assertEqual(codex_apuracao.entrada_de_referencia(self.run_), 1150)

    def test_registro_parcial_desconhecido_ou_recusa_sem_custo_nao_serve_de_referencia(self):
        self.gravar(1, self.REAL)
        self.gravar(2, {'numero': 2, 'uso': {'entrada_sem_cache': 900, 'saida': 1}, 'uso_parcial': True})
        self.gravar(3, {'numero': 3, 'uso': {}, 'uso_desconhecido': True})
        self.gravar(4, {'numero': 4, 'uso': {}, 'recusa_sem_custo': 'nova_categoria'})
        self.assertEqual(codex_apuracao.entrada_de_referencia(self.run_), 800)

    def test_o_registro_estimado_tambem_serve_de_referencia(self):
        """B1 da Coruja: o pedido da chamada cortada foi mandado; o corte seguinte não pode contar o mesmo histórico a preço cheio de novo."""
        self.gravar(1, self.REAL)
        self.gravar(2, {'numero': 2, 'uso': {'entrada': 1000, 'entrada_sem_cache': 200, 'cache_leitura': 800, 'saida': 4}, 'uso_estimado': True})
        self.assertEqual(codex_apuracao.entrada_de_referencia(self.run_), 1000)

    def test_sem_registro_real_nao_ha_referencia_e_tudo_fica_entrada_cheia(self):
        self.assertIsNone(codex_apuracao.entrada_de_referencia(self.run_))
        self.assertIsNone(codex_apuracao.entrada_de_referencia(None))
        self.gravar(1, {'numero': 1, 'uso': {'entrada_sem_cache': 900}, 'uso_parcial': True})
        self.assertIsNone(codex_apuracao.entrada_de_referencia(self.run_))
        self.assertIsNone(codex_apuracao.entrada_de_referencia(self.run_ / 'inexistente'))

    def test_registro_ilegivel_ou_sem_uso_e_pulado(self):
        self.gravar(1, self.REAL)
        (self.run_ / 'saidas' / 'api_uso_0002.json').write_text('{ não é json', encoding='utf-8')
        self.gravar(3, ['nao', 'e', 'objeto'])
        self.gravar(4, {'numero': 4})
        self.gravar(5, {'numero': 5, 'uso': {'saida': 7}})
        self.assertEqual(codex_apuracao.entrada_de_referencia(self.run_), 800)

    def test_a_referencia_e_da_conversa_a_rodada_em_curso_primeiro_e_depois_as_anteriores(self):
        """O histórico passa de uma pergunta para a seguinte: a primeira chamada cortada de uma rodada nova usa a última chamada real da conversa."""
        nova = self.run_ / 'nova'
        (nova / 'saidas').mkdir(parents=True)
        self.gravar(1, self.REAL)  # a rodada anterior
        self.assertEqual(codex_apuracao.entrada_de_referencia(nova, nova, self.run_), 800)
        escrever_json(nova / 'saidas' / 'api_uso_0001.json', {'numero': 1, 'uso': {'entrada': 950, 'saida': 1}, 'uso_estimado': True})
        self.assertEqual(codex_apuracao.entrada_de_referencia(nova, self.run_), 950)  # a estimativa da rodada nova já serve
        escrever_json(nova / 'saidas' / 'api_uso_0002.json', {'numero': 2, 'uso': {'entrada': 900, 'saida': 1}})
        self.assertEqual(codex_apuracao.entrada_de_referencia(nova, self.run_), 900)  # a mais nova ganha
        self.assertEqual(codex_apuracao.entrada_de_referencia(None, self.run_ / 'inexistente', self.run_), 800)

    def test_depois_de_reiniciar_o_servidor_a_referencia_continua_a_mesma(self):
        """Nada fica em memória: uma leitura nova da mesma pasta (o que um servidor recém-iniciado faz) dá a mesma referência."""
        self.gravar(1, self.REAL)
        antes = codex_apuracao.entrada_de_referencia(self.run_)
        depois = codex_apuracao.entrada_de_referencia(Path(str(self.run_)))
        self.assertEqual((antes, depois), (800, 800))
        # com ela, a estimativa conta só o que é novo como entrada cheia, em vez de tudo a preço cheio
        uso = uso_da_estimativa({'entrada_total': 1000, 'saida': 4}, depois)
        self.assertEqual((uso['cache_leitura'], uso['entrada_sem_cache']), (800, 200))
        sem = uso_da_estimativa({'entrada_total': 1000, 'saida': 4}, None)
        self.assertEqual((sem['cache_leitura'], sem['entrada_sem_cache']), (0, 1000))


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

    def cortador(self, gravados, texto='Parcial'):
        """O provedor de verdade sobre o transporte que cai; ``gravados`` recebe o pedido que ele montou."""
        provedor = gt.provedor_com_corpo('openai', self.corpo_cortado(texto))
        original = provedor.cliente.responses.create
        provedor.cliente = NS(responses=NS(create=lambda **p: gravados.append(p) or original(**p)))
        return provedor

    def perguntar(self, gravados, texto='Parcial'):
        self.agente = AgenteSintetico('openai', falhas={('inventario', 0): self.cortador(gravados, texto)})
        manager = Conversas(self.root, lambda root, callback: ServidorAPI(root, callback, criar_provedor=lambda inf, chave: self.agente))
        self.addCleanup(encerrar_gerenciador, manager)
        conversa = manager.perguntar({'caso': 'alpha', 'pergunta': self.PERGUNTA})['conversa']
        return manager, conversa, aguardar_fim(manager, conversa, 60)

    def mes_gravado(self):
        return ler_json(custo._arquivo(self.root))['meses'][custo.mes()]

    def test_o_registro_do_produto_conta_a_estimada_como_estimada(self):
        """R2 of the Coruja on c76db94: the product's record asks the price of an estimated call as such (custo_da_chamada
        estimada=True), so a large one goes to the high tier at the dense end; a real call never."""
        gravados = []
        with mock.patch.object(custo, 'custo_da_chamada', wraps=custo.custo_da_chamada) as espiao:
            manager, conversa, _ = self.perguntar(gravados)
        estimadas = [c.kwargs.get('estimada') for c in espiao.call_args_list]
        self.assertIn(True, estimadas)
        run = manager.contexts[conversa]['run']
        registro, = [ler_json(c) for c in sorted((run / 'saidas').glob('api_uso_*.json'))]
        self.assertTrue(registro['uso_estimado'])

    def test_dois_cortes_seguidos_e_depois_a_rodada_concluida_dizem_o_que_e_estimativa(self):
        """B1 e R3 da Coruja: cortar, retomar e cortar de novo não paga o mesmo pedido a preço cheio; o que soma o uso marca a parte estimada, e a
        faixa da próxima estimativa de custo não a recebe."""
        gravados = []
        manager, conversa, _ = self.perguntar(gravados)
        retomada = continuidade.resumo_caso(self.root, 'alpha', conversas=manager.listar('alpha')['conversas'])
        self.assertTrue(retomada['rodada']['inclui_estimativa'])  # o valor da rodada no resumo de retomada
        interrompida, = [c for c in retomada['conversas_interrompidas'] if c['id'] == conversa]
        self.assertTrue(interrompida['inclui_estimativa'])
        self.agente.falhas[('inventario', 0)] = self.cortador(gravados)
        manager.retomar(conversa)
        aguardar_fim(manager, conversa, 60)
        run = manager.contexts[conversa]['run']
        ler = lambda: [ler_json(caminho) for caminho in sorted((run / 'saidas').glob('api_uso_*.json'))]  # noqa: E731
        primeiro, segundo = ler()
        self.assertEqual(gravados[0], gravados[1])  # a retomada manda o mesmo pedido
        total = primeiro['uso']['entrada']
        self.assertEqual((segundo['uso']['entrada'], segundo['uso']['cache_leitura'], segundo['uso']['entrada_sem_cache']), (total, total, 0))
        self.assertLess(segundo['custo']['micro_brl'], primeiro['custo']['micro_brl'])
        manager.retomar(conversa)
        self.assertEqual(aguardar_fim(manager, conversa, 90)['estado'], 'concluido')
        registros = ler()
        estimados = [r for r in registros if r.get('uso_estimado')]
        reais = [r for r in registros if not r.get('uso_estimado')]
        self.assertEqual(len(estimados), 2)
        meta = manager.contexts[conversa]['meta']
        for chave in ('entrada', 'saida', 'cache_leitura', 'entrada_sem_cache'):
            self.assertEqual(meta['uso_tokens_estimados'][chave], sum(r['uso'].get(chave, 0) for r in estimados), chave)
            self.assertEqual(meta['uso_tokens'][chave], sum(r['uso'].get(chave, 0) for r in registros), chave)  # os limites seguem vendo tudo
        execucao = ler_json(run / 'saidas' / 'codex_execucao.json')
        self.assertEqual(execucao['uso_tokens_estimados'], meta['uso_tokens_estimados'])
        real = sum(r['custo']['micro_brl'] for r in reais)
        estimado = sum(r['custo']['micro_brl'] for r in estimados)
        self.assertEqual(custo.custo_da_rodada(run)[0], real + estimado)  # o valor da rodada conta tudo (e diz inclui_estimativa)
        self.assertEqual(custo.historico_do_caso(self.root, 'alpha', 'pergunta', 'gpt-6.1-sol'), [real])  # a faixa não recebe a estimativa
        mes = custo.situacao(self.root, None, administrador=True)
        self.assertEqual((mes['conta']['inclui_estimativa'], mes['organizacao']['inclui_estimativa']), (True, True))
        chaves = custo.chaves_orcamento(None, self.root)
        self.assertEqual(self.mes_gravado()['estimado_contas'], {chaves['conta']: estimado})
        self.assertEqual(self.mes_gravado()['contas'][chaves['conta']], real + estimado)
        manager.perguntar({'caso': 'alpha', 'conversa': conversa, 'pergunta': 'Segunda pergunta técnica sintética.'})
        aguardar_fim(manager, conversa, 90)
        self.assertNotIn('uso_tokens_estimados', manager.contexts[conversa]['meta'])  # a rodada nova começa sem marca

    def test_a_soma_do_mes_so_marca_onde_ha_estimativa(self):
        custo.somar_gasto(self.root, None, 1_000_000)
        custo.somar_gasto(self.root, None, 0, estimado=True)  # nada a marcar
        self.assertFalse([grupo for grupo in self.mes_gravado() if grupo.startswith('estimado_')])
        self.assertNotIn('inclui_estimativa', custo.situacao(self.root, None, administrador=True)['conta'])
        custo.somar_gasto(self.root, None, 500_000, chave_propria=True, estimado=True)
        mes = custo.situacao(self.root, None, administrador=True, piloto=True)
        self.assertEqual(mes['conta']['gasto_brl'], '1.50')
        self.assertTrue(mes['conta']['inclui_estimativa'])  # o teto da pessoa soma as duas chaves
        self.assertTrue(mes['chave_propria']['inclui_estimativa'])
        self.assertNotIn('inclui_estimativa', mes['organizacao'])  # a cota do serviço da redação não recebeu estimativa
        self.assertEqual(sorted(grupo for grupo in self.mes_gravado() if grupo.startswith('estimado_')),
                         ['estimado_chaves_proprias', 'estimado_chaves_proprias_contas', 'estimado_contas'])

    def test_a_marca_do_mes_nao_se_perde_quando_a_gravacao_falha_e_um_grupo_danificado_nao_se_le(self):
        custo.somar_gasto(self.root, None, 1)
        with mock.patch.object(custo, '_atomico', side_effect=OSError('disco cheio')):
            with self.assertRaises(custo.GastoSemRegistro):
                custo.somar_gasto(self.root, None, 700_000, estimado=True)
        custo.somar_gasto(self.root, None, 0)
        conta = custo.chaves_orcamento(None, self.root)['conta']
        self.assertEqual(self.mes_gravado()['estimado_contas'], {conta: 700_000})
        for grupo in custo.GRUPOS_ESTIMADOS:
            with self.subTest(grupo=grupo):
                dados = ler_json(custo._arquivo(self.root))
                dados['meses'][custo.mes()][grupo] = {conta: -1}
                danificado = self.root / f'{grupo}.json'
                escrever_json(danificado, dados)
                with self.assertRaises(ValueError):
                    custo._registro(danificado)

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
        self.assertTrue(final['inclui_estimativa'])  # a conversa aberta diz o mesmo que o histórico
        evento, = [e['dados'] for e in manager.eventos(conversa)['eventos'] if e['tipo'] == 'uso']
        self.assertEqual((evento['estimado'], evento['uso']), (True, esperado))
        self.assertEqual(final['estado'], 'erro')  # a queda continua sendo erro

    def test_a_referencia_do_cache_gravada_na_rodada_entra_na_estimativa_da_chamada_cortada(self):
        """(B) Pela Mesa de verdade: com um uso real já gravado na rodada, o registro da chamada cortada põe a entrada dele como leitura de cache."""
        manager, conversa, _ = self.perguntar([])
        cheio = ler_json(next((manager.contexts[conversa]['run'] / 'saidas').glob('api_uso_*.json')))
        total = cheio['uso']['entrada']
        self.assertEqual((cheio['uso']['cache_leitura'], cheio['uso']['entrada_sem_cache']), (0, total))  # sem chamada anterior, tudo cheio
        self.setUp()
        with mock.patch.object(codex_apuracao, 'entrada_de_referencia', return_value=total // 2):
            manager, conversa, _ = self.perguntar([])
        com = ler_json(next((manager.contexts[conversa]['run'] / 'saidas').glob('api_uso_*.json')))
        self.assertEqual((com['uso']['cache_leitura'], com['uso']['entrada_sem_cache'], com['uso']['entrada']), (total // 2, total - total // 2, total))
        self.assertTrue(com['uso_estimado'])
        self.assertLess(com['custo']['micro_brl'], cheio['custo']['micro_brl'])  # a leitura de cache custa menos que a entrada cheia

    def test_na_segunda_pergunta_da_conversa_a_referencia_do_cache_vem_da_rodada_anterior(self):
        """(B) A primeira chamada da rodada nova não tem registro na própria rodada: vale a última chamada real da conversa, na rodada anterior."""
        agente = AgenteSintetico('openai')
        manager = Conversas(self.root, lambda root, callback: ServidorAPI(root, callback, criar_provedor=lambda inf, chave: agente))
        self.addCleanup(encerrar_gerenciador, manager)
        conversa = manager.perguntar({'caso': 'alpha', 'pergunta': self.PERGUNTA})['conversa']
        sem_corte = aguardar_fim(manager, conversa, 60)
        self.assertNotIn('inclui_estimativa', sem_corte)  # sem chamada cortada, nada se diz estimado
        self.assertNotIn('inclui_estimativa', custo.situacao(self.root, None, administrador=True)['conta'])
        self.assertNotIn('uso_tokens_estimados', manager.contexts[conversa]['meta'])
        sem_estimativa = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual(('custo_brl' in sem_estimativa, 'inclui_estimativa' in sem_estimativa), (True, False))
        self.assertFalse([e for e in manager.eventos(conversa)['eventos'] if e['tipo'] == 'uso' and 'estimado' in e['dados']])
        self.assertNotIn('inclui_estimativa', codex_apuracao.custos_publicos(manager.contexts[conversa]['meta'])[manager.contexts[conversa]['meta']['rodada']])
        primeira = manager.contexts[conversa]['run']
        anterior = codex_apuracao.entrada_de_referencia(primeira)
        self.assertEqual(anterior, agente.uso['entrada'])
        agente.falhas[('inventario', 0)] = gt.provedor_com_corpo('openai', self.corpo_cortado())
        manager.perguntar({'caso': 'alpha', 'conversa': conversa, 'pergunta': 'Segunda pergunta técnica sintética.'})
        aguardar_fim(manager, conversa, 60)
        segunda = manager.contexts[conversa]['run']
        self.assertNotEqual(segunda, primeira)
        registros = [ler_json(caminho) for caminho in (segunda / 'saidas').glob('api_uso_*.json')]
        self.assertEqual(len(registros), 1)
        uso = registros[0]['uso']
        self.assertTrue(registros[0]['uso_estimado'])
        self.assertEqual(uso['cache_leitura'], min(anterior, uso['entrada']))
        self.assertEqual(uso['entrada_sem_cache'], uso['entrada'] - uso['cache_leitura'])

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
        def gravado(manager, conversa):
            registro, = (manager.contexts[conversa]['run'] / 'saidas').glob('api_uso_*.json')
            return ler_json(registro)['custo']['micro_brl']

        manager, conversa, _ = self.perguntar([])
        primeira = gravado(manager, conversa)
        self.assertGreater(primeira, 0)
        config = ler_json(self.root / 'configuracao.json')
        # a cota do mês cobre duas e meia: a terceira a estoura
        escrever_json(self.root / 'configuracao.json', {**config, 'orcamento': {
            'mensal_por_conta_brl': primeira * 2.5 / 1_000_000, 'estimativa_minima_tokens': {'entrada': 1, 'saida': 1}}})
        manager, conversa, segunda = self.perguntar([])
        valores = [primeira, gravado(manager, conversa)]
        manager, conversa, terceira = self.perguntar([])
        valores.append(gravado(manager, conversa))
        self.assertNotEqual(segunda['situacao']['causa'], 'limite_cota_conta')
        self.assertEqual(terceira['situacao']['causa'], 'limite_cota_conta')
        self.assertEqual(custo.gasto(self.root, None)['conta'], sum(valores))
        # a mesma pergunta estima quase o mesmo; a diferença é a configuração, que vai nas instruções da rodada e ganhou a cota
        for valor in valores[1:]:
            self.assertAlmostEqual(valor, primeira, delta=primeira * 0.05)


class GastoPorPessoaERedacaoTest(cenario.DuasRedacoes):
    """A tela Equipe e a barra da cota dizem onde a soma do mês inclui estimativa, e só ali (R3 da Coruja)."""

    def test_a_equipe_e_a_cota_marcam_a_soma_da_pessoa_e_a_da_redacao_nas_duas_chaves(self):
        with mock.patch.object(custo, 'mes', return_value='2031-03'):  # um mês só deste teste
            custo.somar_gasto(self.root, self.ids['reporter'], 1_000_000, estimado=True)
            custo.somar_gasto(self.root, self.ids['reporter'], 2_000_000, chave_propria=True, estimado=True)
            custo.somar_gasto(self.root, self.ids['reporter_b'], 3_000_000)
            custo.somar_gasto(self.root, self.ids['reporter_b'], 4_000_000, chave_propria=True)
            for dono, reporter, marcado in (('dono', 'reporter', True), ('dono_b', 'reporter_b', False)):
                with self.subTest(dono=dono):
                    corpo = self.post(dono, 'equipe-listar', {})[1]
                    pessoas = {p['id']: p for p in corpo['pessoas']}
                    com_gasto = {k for k, p in pessoas.items() if 'inclui_estimativa' in p['gasto']}
                    com_chave = {k for k, p in pessoas.items() if 'gasto_chave_propria_inclui_estimativa' in p}
                    esperado = {self.ids[reporter]} if marcado else set()
                    self.assertEqual((com_gasto, com_chave), (esperado, esperado))
                    self.assertEqual(('inclui_estimativa' in corpo['gasto'], 'gasto_chave_propria_inclui_estimativa' in corpo),
                                     (marcado, marcado))
                    for quem in (dono, reporter):
                        cota = self.get(quem, '/api/cota')[1]
                        self.assertEqual('inclui_estimativa' in cota['chave_propria'], marcado, quem)
                    self.assertEqual('inclui_estimativa' in self.get(dono, '/api/cota')[1]['organizacao'], marcado)
                    self.assertEqual('inclui_estimativa' in self.get(reporter, '/api/cota')[1]['conta'], marcado)


if __name__ == '__main__':
    unittest.main()
