"""O comando da prova de modelo por etapa (passo 4, item 3), só no ensaio: provedor simulado da régua, sem chave, sem rede.

A prova de verdade é paga e é do dono; aqui só o caminho: lote, conferência antes de gastar, uma rodada nova por configuração,
teto do lote antes de cada chamada (também a do classificador de escopo, item 13, antes da rodada), recusa anotada e o lote
seguindo, tabela e publicações guardadas.
"""
from decimal import Decimal
import json
import os  # noqa: F401 (the child's ruler uses it)
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from comum import escrever_json, ler_json  # noqa: E402
import comum  # noqa: E402
import linha_de_base as regua  # noqa: E402
import provedor_anthropic  # noqa: E402
import provedor_openai as prova_openai  # noqa: E402
import prova_modelos as prova  # noqa: E402

HAIKU, SONNET = 'claude-haiku-5-5', 'claude-sonnet-5-5'
C = {'inventario': HAIKU, 'plano': HAIKU, 'busca': HAIKU}


class Pasta(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pasta = Path(temp.name)

    def lote(self, itens):
        caminho = self.pasta / 'lote.json'
        caminho.write_text(json.dumps(itens), encoding='utf-8')
        return caminho


class LoteTest(Pasta):
    def test_a_forma_do_lote(self):
        self.assertEqual(prova.ler_lote(self.lote([{'nome': 'base', 'modelos_por_etapa': {}}, {'nome': 'c', 'modelos_por_etapa': C}])),
                         [{'nome': 'base', 'provedor': 'anthropic', 'modelos_por_etapa': ()},
                          {'nome': 'c', 'provedor': 'anthropic', 'modelos_por_etapa': tuple(C.items())}])
        outra = str(self.pasta / 'outra/scripts')
        self.assertEqual(prova.ler_lote(self.lote([{'nome': 'a', 'modelos_por_etapa': {'busca': 'x'}, 'codigo': outra, 'raiz': 'r', 'caso': 'k',
                                                   'pergunta_arquivo': 'p'}])),
                         [{'nome': 'a', 'provedor': 'anthropic', 'modelos_por_etapa': (('busca', 'x'),), 'codigo': outra, 'raiz': 'r', 'caso': 'k',
                           'pergunta_arquivo': 'p'}])
        for ruim in ([], {}, [{'nome': 'a'}], [{'nome': 'a', 'modelos_por_etapa': {}, 'x': 1}],
                     [{'nome': 'a', 'modelos_por_etapa': {}}] * 2, [{'nome': 'a', 'modelos_por_etapa': {'outra': HAIKU}}],
                     [{'nome': f'n{i}', 'modelos_por_etapa': {}} for i in range(21)], [{'nome': 'a', 'modelos_por_etapa': {}, 'raiz': 3}],
                     [{'nome': 'a', 'modelos_por_etapa': {}, 'codigo': ''}], [{'nome': 'a', 'modelos_por_etapa': [], 'codigo': 'outra'}],
                     [{'nome': 'A', 'modelos_por_etapa': {}}, {'nome': 'a', 'modelos_por_etapa': {}}], [{'nome': 'a.b', 'modelos_por_etapa': {}}],
                     [{'nome': 'ç', 'modelos_por_etapa': {}}], [{'nome': 'x' * 41, 'modelos_por_etapa': {}}],
                     *([{'nome': n, 'modelos_por_etapa': {}}] for n in ('con', 'NUL', 'Aux', 'prn', 'com1', 'COM9', 'lpt1', 'Lpt9'))):
            with self.subTest(ruim=str(ruim)[:60]), self.assertRaises(ValueError):
                prova.ler_lote(self.lote(ruim))
        (self.pasta / 'lote.json').write_text('[', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'ilegível'):
            prova.ler_lote(self.pasta / 'lote.json')

    def test_provedor_e_modelo_da_conversa(self):
        """The provider is anthropic unless said; with OpenAI the conversation keeps one model (the product's rule)."""
        self.assertEqual(prova.ler_lote(self.lote([{'nome': 'o', 'modelos_por_etapa': {}, 'provedor': 'openai', 'modelo': 'gpt-6.1-sol'}])),
                         [{'nome': 'o', 'provedor': 'openai', 'modelo': 'gpt-6.1-sol', 'modelos_por_etapa': ()}])
        with self.assertRaisesRegex(ValueError, 'o: Modelo por etapa só com a Anthropic'):
            prova.ler_lote(self.lote([{'nome': 'o', 'modelos_por_etapa': {'busca': 'gpt-6.1-sol'}, 'provedor': 'openai'}]))
        for ruim in ({'provedor': 'gemini'}, {'provedor': ''}, {'provedor': 1}, {'modelo': 3}, {'modelo': ' '}):
            with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                prova.ler_lote(self.lote([{'nome': 'o', 'modelos_por_etapa': {}, **ruim}]))

    def test_letras_maiusculas_numeros_e_nomes_quase_reservados_valem(self):
        nomes = ['A1', 'b_2', 'C-3', 'console', 'com10', 'nula', 'lpt', '_']
        self.assertEqual([c['nome'] for c in prova.ler_lote(self.lote([{'nome': n, 'modelos_por_etapa': {}} for n in nomes]))], nomes)

    def test_nada_se_gasta_sem_a_anthropic_ou_com_modelo_fora_da_lista(self):
        escrever_json(self.pasta / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None})
        lote = self.lote([{'nome': 'c', 'modelos_por_etapa': C}])
        saida = self.pasta / 'saida'
        with self.assertRaisesRegex(ValueError, f'{HAIKU} não está entre os permitidos'):
            prova.main(['--lote', str(lote), '--teto-brl', '10', '--saida', str(saida), '--raiz', str(self.pasta), '--caso', 'x',
                        '--pergunta-arquivo', str(lote)])
        escrever_json(self.pasta / 'configuracao.json', {'provedor': 'openai', 'modelo_preferido': None})
        with self.assertRaisesRegex(ValueError, 'A configuração é da Anthropic, e a pasta de dados .* usa openai'):
            prova.conferir(self.pasta, 'anthropic', None, ())
        self.assertFalse(saida.exists())
        # no ceiling, even in the rehearsal; without --simulado, the data folder, the case and the question, all three
        for argumentos in (['--teto-brl', '0', '--simulado'], ['--teto-brl', '-1', '--simulado'], ['--teto-brl', '10'],
                           ['--teto-brl', '10', '--simulado', '--intervalo', '-1'],
                           ['--teto-brl', '10', '--raiz', str(self.pasta)], ['--teto-brl', '10', '--raiz', str(self.pasta), '--caso', 'x']):
            with self.subTest(argumentos=argumentos), self.assertRaises(SystemExit), mock.patch('sys.stderr'):
                prova.main(['--lote', str(lote), '--saida', str(saida), *argumentos])


class FilhoTest(Pasta):
    """B2: the process of the other tree dies in the middle of its round."""

    def copia(self, morrer_na_chamada):
        raiz = TESTES.parent
        copia = self.pasta / 'arvore'
        for pasta in ('scripts', 'testes', 'prompts', 'modelos', 'casos'):
            shutil.copytree(raiz / pasta, copia / pasta, ignore=shutil.ignore_patterns('__pycache__'))
        for arquivo in ('AGENTS.md', 'README.md', 'precos_modelos.json', 'configuracao.json'):
            shutil.copyfile(raiz / arquivo, copia / arquivo)
        regua_da_copia = copia / 'testes/linha_de_base.py'
        texto = regua_da_copia.read_text(encoding='utf-8')
        antes = '    def _responder(self, pedido):\n'
        assert texto.count(antes) == 1
        regua_da_copia.write_text(texto.replace(antes, antes + f"        self.morte = getattr(self, 'morte', 0) + 1\n"
                                                              f"        if self.morte == {morrer_na_chamada}:\n            os._exit(7)\n"),
                                  encoding='utf-8')
        return copia / 'scripts'

    def ensaio(self, codigo):
        lote = self.pasta / 'lote.json'
        lote.write_text(json.dumps([{'nome': 'velha', 'modelos_por_etapa': {}, 'codigo': str(codigo)},
                                    {'nome': 'b', 'modelos_por_etapa': {}}]), encoding='utf-8')
        with mock.patch('codex_apuracao.log'), mock.patch('sys.stdout'):
            return prova.main(['--lote', str(lote), '--teto-brl', '100', '--saida', str(self.pasta / 'saida'), '--simulado'])

    def test_o_que_o_processo_gastou_antes_de_morrer_conta_e_o_lote_para(self):
        resultado = self.ensaio(self.copia(4))
        velha, b = resultado['configuracoes']
        self.assertEqual((velha['estado'], b['estado']), ('erro_do_processo', 'nao_rodou'))
        self.assertIn('terminou sem resposta (código 7)', resultado['parou'])
        self.assertGreater(resultado['gasto_micro_brl'], 0)  # the three calls answered before it died

    def test_sem_ler_o_gasto_o_lote_para_dizendo_que_nao_sabe(self):
        codigo = self.copia(4)
        with mock.patch.object(prova, '_ler_gasto', side_effect=OSError('sem acesso (sintético)')):
            resultado = self.ensaio(codigo)
        self.assertIn('não pôde ser lido', resultado['parou'])
        self.assertEqual([c['estado'] for c in resultado['configuracoes']], ['erro_do_processo', 'nao_rodou'])


class ConferirTest(Pasta):
    """Before anything is spent, per configuration: the provider of its data folder, its models (of that provider, allowed there
    and priced on their own) and its key (whether there is one, never its value)."""

    def setUp(self):
        super().setUp()
        self.root = self.pasta / 'dados'
        self.root.mkdir()
        regua.montar(self.root)
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'provedor': 'openai', 'modelo_preferido': None,
                                                        'orcamento': {'modelos_permitidos': ['gpt-6.1-sol', 'gpt-luna-sintetico']}})
        ambiente = mock.patch.dict(os.environ, {'VLADO_SEGREDOS': str(self.pasta / 'sem-segredos.json')})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        for nome in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY'):
            os.environ.pop(nome, None)

    def test_o_provedor_da_pasta_de_dados(self):
        with self.assertRaisesRegex(ValueError, 'é da Anthropic, e a pasta de dados .* usa openai: cada provedor com a sua pasta'):
            prova.conferir(self.root, 'anthropic', None, (), chave=False)
        prova.conferir(self.root, 'openai', None, (), chave=False)  # the installation's model: GPT Sol, priced

    def test_modelo_de_outro_provedor_ou_sem_preco_proprio_e_recusado(self):
        """GPT Luna has no identifier nor price in the code: whatever name it is allowed under, without a price of its own the
        prova refuses it (the product would count it at the highest price)."""
        with self.assertRaisesRegex(ValueError, 'gpt-luna-sintetico não tem preço próprio .* GPT Luna'):
            prova.conferir(self.root, 'openai', 'gpt-luna-sintetico', (), chave=False)
        with self.assertRaisesRegex(ValueError, f'{HAIKU} não está entre os permitidos'):
            prova.conferir(self.root, 'openai', HAIKU, (), chave=False)

    def test_sem_chave_nada_se_gasta_e_com_ela_so_a_presenca_conta(self):
        with self.assertRaisesRegex(ValueError, 'Sem chave da OpenAI para a pasta de dados'):
            prova.conferir(self.root, 'openai', 'gpt-6.1-sol', ())
        os.environ['OPENAI_API_KEY'] = 'valor-sintetico-que-nao-e-chave'
        with mock.patch.object(prova.segredos, 'ler_chave', side_effect=AssertionError('o valor da chave não é lido')):
            prova.conferir(self.root, 'openai', 'gpt-6.1-sol', ())
        os.environ.pop('OPENAI_API_KEY')
        os.environ['ANTHROPIC_API_KEY'] = 'valor-sintetico-que-nao-e-chave'  # another provider's key is not this one
        with self.assertRaisesRegex(ValueError, 'Sem chave da OpenAI'):
            prova.conferir(self.root, 'openai', 'gpt-6.1-sol', ())


class EstimativaNoTetoTest(Pasta):
    """P94: an OpenAI call cut after its first event reports no usage; it enters the ceiling by the product's estimate, at its
    dearest (B2: all input as a 30-minute cache write, the output at the call's ceiling), and the round says so; without an
    estimate, or with one that cannot be counted (R2), the batch stops."""
    ESTIMADO = {'entrada_total': 100000, 'saida': 1000}

    def provedor(self, faz):
        teto = prova.Teto(TESTES.parent, 10_000_000)
        falso = SimpleNamespace(gerar=lambda **pedido: faz())
        return prova.ProvedorComTeto(falso, teto), teto

    def esperado(self):
        uso = {'cache_escrita_30m': 116_667, 'saida': 1000}  # 100 thousand at 3.5 characters per token are 116,667 at 3
        return prova.custo.custo_da_chamada(TESTES.parent, 'gpt-6.1-sol', uso, alta=True)['micro_brl']

    def test_o_erro_estimado_entra_no_teto_e_nao_para(self):
        def cortar():
            raise prova.ErroIA('A API encerrou o streaming sem resposta final.', codigo='incompleta', uso_desconhecido=True,
                               uso_estimado=self.ESTIMADO, modelo='gpt-6.1-sol')
        provedor, teto = self.provedor(cortar)
        with self.assertRaises(prova.ErroIA):
            provedor.gerar(modelo='gpt-6.1-sol')
        # 116,667 written to the cache at the long-context US$ 5.00 and a thousand out at 15, at 5.5 reais: R$ 3.2908 (as
        # full input at the short tier it would be R$ 1.155, the product's record)
        self.assertEqual((teto.gasto, teto.estimado, teto.parar), (self.esperado(), True, None))
        self.assertEqual(teto.gasto, 3_290_843)
        produto = prova.custo.custo_da_chamada(TESTES.parent, 'gpt-6.1-sol', prova.inferencia_api.uso_da_estimativa(self.ESTIMADO))
        self.assertEqual(produto['micro_brl'], 1_155_000)

    def test_a_saida_conta_pelo_teto_da_chamada(self):
        def cortar():
            raise prova.ErroIA('cortada (sintético)', codigo='conexao', uso_desconhecido=True, uso_estimado=self.ESTIMADO,
                               modelo='gpt-6.1-sol')
        provedor, teto = self.provedor(cortar)
        with self.assertRaises(prova.ErroIA):
            provedor.gerar(modelo='gpt-6.1-sol', max_tokens=16_000)
        uso = {'cache_escrita_30m': 116_667, 'saida': 16_000}
        self.assertEqual(teto.gasto, prova.custo.custo_da_chamada(TESTES.parent, 'gpt-6.1-sol', uso, alta=True)['micro_brl'])

    def test_a_entrada_vai_pela_ponta_densa_da_faixa_do_produto(self):
        """R1 of the Coruja on 47ff5d7: the estimate's 3.5 characters per token become 3 in the ceiling, rounded up."""
        self.assertEqual(prova.DENSO, prova.Fraction(str(prova_openai.CARACTERES_POR_TOKEN))
                         / prova.Fraction(str(prova_openai.FAIXA_CARACTERES_POR_TOKEN[0])))
        for entrada, densa in ((0, 0), (1, 2), (6, 7), (9, 11), (100_000, 116_667)):
            with self.subTest(entrada=entrada):
                self.assertEqual(prova._lado_caro({'entrada_total': entrada, 'saida': 0}, {})['cache_escrita_30m'], densa)

    def test_a_estimativa_que_nao_se_conta_para_o_lote(self):
        """R2: a malformed estimate never goes up without stopping the batch."""
        for estimado in ({'entrada_total': 'x', 'saida': 1}, {'saida': 1}, {'entrada_total': -5, 'saida': 1}):
            with self.subTest(estimado=estimado):
                def cortar():
                    raise prova.ErroIA('cortada (sintético)', codigo='conexao', uso_desconhecido=True, uso_estimado=estimado,
                                       modelo='gpt-6.1-sol')
                provedor, teto = self.provedor(cortar)
                with self.assertRaises(prova.ErroIA):
                    provedor.gerar(modelo='gpt-6.1-sol')
                self.assertEqual((teto.gasto, teto.estimado), (0, False))
                self.assertIn('estimativa que não se conta', teto.parar)
                provedor, teto = self.provedor(lambda: prova.inferencia_api.Resposta('', (), {}, 'gpt-6.1-sol', uso_desconhecido=True,
                                                                                     uso_estimado=estimado))
                provedor.gerar(modelo='gpt-6.1-sol')
                self.assertIn('estimativa que não se conta', teto.parar)

    def test_a_resposta_estimada_tambem(self):
        provedor, teto = self.provedor(lambda: prova.inferencia_api.Resposta('', (), {}, 'gpt-6.1-sol', uso_desconhecido=True,
                                                                             uso_estimado=self.ESTIMADO))
        provedor.gerar(modelo='gpt-6.1-sol')
        self.assertEqual((teto.gasto, teto.estimado, teto.parar), (3_290_843, True, None))

    def test_sem_estimativa_o_lote_para(self):
        provedor, teto = self.provedor(lambda: prova.inferencia_api.Resposta('', (), {}, 'gpt-6.1-sol', uso_desconhecido=True))
        provedor.gerar(modelo='gpt-6.1-sol')
        self.assertEqual((teto.gasto, teto.estimado), (0, False))
        self.assertIn('veio sem uso', teto.parar)

        def cortar():
            raise prova.ErroIA('cortada (sintético)', codigo='incompleta', uso_desconhecido=True, modelo='gpt-6.1-sol')
        provedor, teto = self.provedor(cortar)
        with self.assertRaises(prova.ErroIA):
            provedor.gerar(modelo='gpt-6.1-sol')
        self.assertEqual((teto.gasto, teto.estimado), (0, False))
        self.assertIn('sem uso conhecido por inteiro', teto.parar)

    def test_o_erro_com_uso_todo_zero_para_o_lote(self):
        """B1 on the error side: a failed call whose usage is all zeros is not known to have cost nothing."""
        def falhar():
            raise prova.ErroIA('falhou (sintético)', codigo='erro', uso={'entrada': 0, 'saida': 0, 'cache_leitura': 0},
                               modelo='gpt-6.1-sol')
        provedor, teto = self.provedor(falhar)
        with self.assertRaises(prova.ErroIA):
            provedor.gerar(modelo='gpt-6.1-sol')
        self.assertEqual(teto.gasto, 0)
        self.assertIn('sem uso conhecido por inteiro', teto.parar)

    def test_a_resposta_com_uso_parcial_conta_e_para(self):
        provedor, teto = self.provedor(lambda: prova.inferencia_api.Resposta('', (), {'saida': 1000}, 'gpt-6.1-sol', uso_parcial=True))
        provedor.gerar(modelo='gpt-6.1-sol')
        self.assertGreater(teto.gasto, 0)
        self.assertIn('uso parcial', teto.parar)


SOL = 'gpt-6.1-sol'


class _FluxoOpenAI:
    """The stream the OpenAI SDK gives: events, or an exception in their place."""

    def __init__(self, eventos):
        self.eventos = eventos

    def __iter__(self):
        for evento in self.eventos:
            if isinstance(evento, BaseException):
                raise evento
            yield evento

    def close(self):
        pass


class _ClienteOpenAIFalso:
    """In the place of openai.OpenAI: the n-th call gets ``roteiro[n]`` (later ones, the last)."""

    def __init__(self, *roteiro):
        self.roteiro, self.pedidos, self.responses = roteiro, [], self

    def create(self, **pedido):
        self.pedidos.append(pedido)
        return _FluxoOpenAI(self.roteiro[min(len(self.pedidos), len(self.roteiro)) - 1])


class _FluxoAnthropic:
    def __init__(self, final):
        self.final = final
        self.current_message_snapshot = final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        yield SimpleNamespace(type='text', text='resposta')

    def get_final_message(self):
        return self.final


class _ClienteAnthropicFalso:
    """In the place of anthropic.Anthropic: every call ends with ``final``."""

    def __init__(self, final):
        self.final, self.pedidos, self.messages = final, [], self

    def stream(self, **pedido):
        self.pedidos.append(pedido)
        return _FluxoAnthropic(self.final)


def _uso_openai(entrada=100_000, lidos=90_000, saida=2_000):
    return SimpleNamespace(input_tokens=entrada, output_tokens=saida, input_tokens_details=SimpleNamespace(cached_tokens=lidos),
                           output_tokens_details=SimpleNamespace(reasoning_tokens=500))


def _completa(uso, modelo=SOL):
    final = SimpleNamespace(output=[SimpleNamespace(type='message', content=[SimpleNamespace(type='output_text', text='resposta')])],
                            usage=uso, model=modelo, incomplete_details=None, error=None)
    return [SimpleNamespace(type='response.output_text.delta', delta='resposta'), SimpleNamespace(type='response.completed', response=final)]


class AdaptadorNoTetoTest(Pasta):
    """The ceiling with the REAL adapters (provedor_openai, provedor_anthropic) and a fake client in the place of the SDK: no key,
    no network. What each adapter makes of each answer is what the ceiling sees (B1 of the Coruja on 1f88447)."""

    def pedido(self, modelo=SOL):
        return dict(modelo=modelo, instrucoes='i' * 3_500, historico=[{'papel': 'usuario', 'texto': 'p' * 35_000}], ferramentas=[],
                    max_tokens=16_000, ao_texto=lambda texto: None, cancelado=lambda: False)

    def openai(self, *roteiro):
        cliente = _ClienteOpenAIFalso(*roteiro)
        teto = prova.Teto(TESTES.parent, 100_000_000)
        return prova.ProvedorComTeto(prova_openai.ProvedorOpenAI('sem-chave', cliente=cliente), teto), teto, cliente

    def por_fora(self, uso, modelo=SOL):
        return prova.custo.custo_da_chamada(TESTES.parent, modelo, prova_openai.uso_da_resposta(uso))['micro_brl']

    def seguinte_nao_sai(self, provedor, cliente, feitos=1):
        with self.assertRaisesRegex(prova.ErroIA, 'O lote da prova parou'):
            provedor.gerar(**self.pedido())
        self.assertEqual(len(cliente.pedidos), feitos)

    def test_a_resposta_completa_com_uso_conta_e_segue(self):
        provedor, teto, cliente = self.openai(_completa(_uso_openai()))
        provedor.gerar(**self.pedido())
        self.assertEqual((teto.gasto, teto.parar), (self.por_fora(_uso_openai()), None))
        provedor.gerar(**self.pedido())
        self.assertEqual(len(cliente.pedidos), 2)

    def test_a_resposta_completa_sem_uso_ou_com_tudo_zero_para_o_lote_openai(self):
        zero = SimpleNamespace(input_tokens=0, output_tokens=0, input_tokens_details=SimpleNamespace(cached_tokens=0),
                               output_tokens_details=SimpleNamespace(reasoning_tokens=0))
        for uso in (None, zero):
            with self.subTest(uso=uso):
                provedor, teto, cliente = self.openai(_completa(uso))
                resposta = provedor.gerar(**self.pedido())
                self.assertFalse(resposta.uso_desconhecido)  # what the adapter says: zeros, not "unknown"
                self.assertEqual(teto.gasto, 0)
                self.assertIn('veio sem uso (ou com tudo zero)', teto.parar)
                self.seguinte_nao_sai(provedor, cliente)

    def test_a_resposta_completa_sem_uso_ou_com_tudo_zero_para_o_lote_anthropic(self):
        zero = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        for uso in (None, zero):
            with self.subTest(uso=uso):
                final = SimpleNamespace(content=[SimpleNamespace(type='text', text='resposta')], stop_reason='end_turn', usage=uso,
                                        model='claude-sonnet-5-5')
                cliente = _ClienteAnthropicFalso(final)
                teto = prova.Teto(TESTES.parent, 100_000_000)
                provedor = prova.ProvedorComTeto(provedor_anthropic.ProvedorAnthropic('sem-chave', cliente=cliente), teto)
                provedor.gerar(**self.pedido('claude-sonnet-5-5'))
                self.assertEqual(teto.gasto, 0)
                self.assertIn('veio sem uso (ou com tudo zero)', teto.parar)
                self.seguinte_nao_sai(provedor, cliente)

    def test_o_nome_datado_usa_o_preco_do_modelo_pedido(self):
        """R1: the API answers with a dated name; its price is the requested model's, not the table's highest."""
        provedor, teto, _ = self.openai(_completa(_uso_openai(), modelo=SOL + '-2026-11-20'))
        provedor.gerar(**self.pedido())
        self.assertEqual(teto.gasto, self.por_fora(_uso_openai()))
        # another name, not a dated one of the requested model: the table's rule (the highest prices)
        provedor, teto, _ = self.openai(_completa(_uso_openai(), modelo='gpt-outro'))
        provedor.gerar(**self.pedido())
        self.assertEqual(teto.gasto, self.por_fora(_uso_openai(), 'gpt-outro'))
        self.assertGreater(teto.gasto, self.por_fora(_uso_openai()))

    def test_a_cortada_no_meio_entra_pelo_lado_caro_e_a_seguinte_sai(self):
        """B2: the product's estimate, at its dearest: the input at 3 characters per token, all as a 30-minute write, at the
        model's long-context tier, the output at the call's ceiling."""
        cortada = [SimpleNamespace(type='response.output_text.delta', delta='começo'), ConnectionError('caiu (sintético)')]
        provedor, teto, cliente = self.openai(cortada, _completa(_uso_openai()))
        with self.assertRaises(prova.ErroIA) as erro:
            provedor.gerar(**self.pedido())
        entrada = erro.exception.uso_estimado['entrada_total']
        self.assertGreater(entrada, 10_000)
        caro = prova.custo.custo_da_chamada(TESTES.parent, SOL, {'cache_escrita_30m': -(-entrada * 7 // 6), 'saida': 16_000},
                                            alta=True)['micro_brl']
        produto = prova.custo.custo_da_chamada(TESTES.parent, SOL, prova.inferencia_api.uso_da_estimativa(erro.exception.uso_estimado))
        self.assertEqual((teto.gasto, teto.estimado, teto.parar), (caro, True, None))
        self.assertGreater(teto.gasto, produto['micro_brl'])
        provedor.gerar(**self.pedido())
        self.assertEqual(len(cliente.pedidos), 2)

    def test_as_tentativas_do_sdk_ficam_desligadas(self):
        """R3: the SDK's retries before the stream opens would be calls the ceiling never sees. The real SDK clients, built
        with a fake key and never called."""
        for adaptador in (prova_openai.ProvedorOpenAI, provedor_anthropic.ProvedorAnthropic):
            with self.subTest(adaptador=adaptador.__name__):
                real = adaptador('valor-falso-nunca-usado')
                self.assertEqual(real.cliente.max_retries, 2)
                teto = prova.Teto(TESTES.parent, 1_000_000)
                prova.ProvedorComTeto(real, teto)
                self.assertEqual((real.cliente.max_retries, teto.tentativas_do_sdk), (0, 'desligadas'))
        teto = prova.Teto(TESTES.parent, 1_000_000)
        prova.ProvedorComTeto(prova_openai.ProvedorOpenAI('sem-chave', cliente=_ClienteOpenAIFalso()), teto)
        self.assertIsNone(teto.tentativas_do_sdk)  # a fake client has none to turn off

    def test_a_tabela_diz_o_lado_caro_e_as_tentativas(self):
        resultado = {'gasto_micro_brl': 0, 'teto_micro_brl': 1, 'teto_atingido': False, 'inclui_estimativa': True,
                     'tentativas_do_sdk': 'desligadas',
                     'configuracoes': [{'nome': 'o', 'estado': 'erro', 'modelos_por_etapa': {}, 'provedor': 'openai',
                                        'gasto_inclui_estimativa': True}]}
        texto = prova.tabela(resultado)
        self.assertIn('O gasto inclui estimativa de chamada cortada da OpenAI (P94), estimado pelo lado caro (a entrada a 3 '
                      'caracteres por token, toda como gravação de cache, na faixa alta do modelo; a saída pelo teto da chamada).', texto)
        self.assertIn('Tentativas do SDK: desligadas no comando', texto)
        self.assertIn('Gasto: inclui estimativa (uma chamada da OpenAI cortada sem uso informado entrou pela estimativa do produto, '
                      'estimado pelo lado caro', texto)


class ClassificadorNoTetoTest(Pasta):
    """Item 13 (camada c): the scope classifier's call, before the round, is paid; it goes through the ceiling like the round's
    calls (``ProvedorComTeto.classificar``): checked before, its usage added after, and what cannot be counted stops the batch."""

    def test_com_os_adaptadores_reais_conta_e_o_teto_atingido_barra_antes(self):
        """The REAL adapters with the rulers' clients in the place of the SDKs: no key, no network."""
        import regua_openai
        anthropic, openai = regua.Cliente(regua.PERFIS['sem_recusa'], regua.Medidor()), regua_openai.ClienteOpenAI(regua.PERFIS['sem_recusa'])
        for modelo, adaptador, cliente in ((HAIKU, provedor_anthropic.ProvedorAnthropic('sem-chave', cliente=anthropic), anthropic),
                                           (SOL, prova_openai.ProvedorOpenAI('sem-chave', cliente=openai), openai)):
            with self.subTest(modelo=modelo):
                teto = prova.Teto(TESTES.parent, 10_000_000)
                provedor = prova.ProvedorComTeto(adaptador, teto)
                pedido = dict(modelo=modelo, instrucoes='Classifique a pergunta (sintético).', texto='Pergunta sintética.', max_tokens=64)
                resposta = provedor.classificar(**pedido)
                self.assertEqual(resposta.texto, regua.RESPOSTA_DO_CLASSIFICADOR)
                self.assertEqual([c['etapa'] for c in cliente.medidor.chamadas], ['classificador'])
                gasto = prova.custo.custo_da_chamada(TESTES.parent, modelo, resposta.uso)['micro_brl']
                self.assertGreater(gasto, 0)
                self.assertEqual((teto.gasto, teto.parar), (gasto, None))
                teto.gasto = teto.limite
                with self.assertRaisesRegex(prova.ErroIA, 'Teto do lote da prova atingido'):
                    provedor.classificar(**pedido)
                self.assertEqual(len(cliente.medidor.chamadas), 1)  # checked BEFORE the call: the second did not go out

    def test_a_falha_cobrada_conta_e_a_sem_uso_conhecido_para_o_lote(self):
        teto = prova.Teto(TESTES.parent, 10_000_000)
        cobrada = prova.ErroIA('Recusada depois de escrever (sintético).', codigo='recusa', uso={'entrada_sem_cache': 900, 'saida': 2})
        falhas = iter([cobrada, RuntimeError('a conexão caiu (sintético)')])

        def classificar(**pedido):
            raise next(falhas)
        provedor = prova.ProvedorComTeto(SimpleNamespace(classificar=classificar), teto)
        pedido = dict(modelo=HAIKU, instrucoes='i', texto='t', max_tokens=64)
        with self.assertRaises(prova.ErroIA):
            provedor.classificar(**pedido)
        self.assertEqual((teto.gasto, teto.parar), (prova.custo.custo_da_chamada(TESTES.parent, HAIKU, cobrada.uso)['micro_brl'], None))
        with self.assertRaises(RuntimeError):
            provedor.classificar(**pedido)
        self.assertIn('erro inesperado', teto.parar)
        with self.assertRaisesRegex(prova.ErroIA, 'O lote da prova parou'):
            provedor.classificar(**pedido)


class ClassificadorGravadoTest(Pasta):
    def test_os_reais_que_a_rodada_gravou_e_zero_no_que_nao_se_le(self):
        """The classifier's reais as the round recorded them (registro.json); 0 for a round without it (a tree from before the
        item 13, the "Enviar mesmo assim") and for what cannot be read: the configuration's cost never takes a made-up value."""
        run = self.pasta / 'rodada'
        run.mkdir()
        self.assertEqual(prova._classificador_gravado(run), 0)  # no registro.json
        for escopo, micro in (({'classificador': {'modelo': HAIKU, 'categoria': 'apuracao', 'custo_brl': '0.001234'}}, 1234),
                              ({'classificador': {'custo_brl': '0.0000005'}}, 1), ({'classificador': {'custo_brl': 0.25}}, 250_000),
                              ({'sinal_da_porta': False, 'enviada_apos_trava': {'id': 'trava-sintetica', 'categoria': 'fora_do_escopo'}}, 0),
                              *(({'classificador': {'custo_brl': ruim}}, 0) for ruim in ('x', '-0.000001', 'NaN', 'sNaN', 'Infinity', None, [])),
                              ({'classificador': 'x'}, 0), ('x', 0), (None, 0)):
            with self.subTest(escopo=escopo):
                escrever_json(run / 'registro.json', {'escopo': escopo})
                self.assertEqual(prova._classificador_gravado(run), micro)
        for texto in ('{', '[]', '"x"'):
            with self.subTest(texto=texto):
                (run / 'registro.json').write_text(texto, encoding='utf-8')
                self.assertEqual(prova._classificador_gravado(run), 0)


class TetoTest(Pasta):
    def test_o_que_barra_a_chamada_seguinte(self):
        teto = prova.Teto(None, 10, 0, self.pasta / 'gasto.json')
        teto.antes()
        self.assertEqual(ler_json(self.pasta / 'gasto.json'), {'gasto_micro_brl': 0})
        teto.parar = 'sintético'
        with self.assertRaisesRegex(prova.ErroIA, 'O lote da prova parou: sintético'):
            teto.antes()
        teto.parar, teto.gasto = None, 10
        with self.assertRaisesRegex(prova.ErroIA, 'Teto do lote da prova atingido'):
            teto.antes()
        self.assertTrue(teto.atingido)
        teto.acertar(7)
        self.assertEqual(ler_json(self.pasta / 'gasto.json'), {'gasto_micro_brl': 10})  # never less than what the calls added
        teto.acertar(12)
        self.assertEqual((teto.gasto, ler_json(self.pasta / 'gasto.json')), (12, {'gasto_micro_brl': 12}))


class TempoDoFilhoTest(Pasta):
    """B: the process of another tree killed by the time limit: its spend is read, the batch stops, the result is written."""

    def ensaio(self, gravar_gasto):
        def rodar(argumentos, **_):
            pedido = json.loads(Path(argumentos[-2]).read_text(encoding='utf-8'))
            if pedido['so_conferir']:
                Path(argumentos[-1]).write_text(json.dumps({'nome': pedido['cfg']['nome'], 'conferida': True}), encoding='utf-8')
                return SimpleNamespace(returncode=0, stderr='')
            if gravar_gasto:
                Path(pedido['arquivo_gasto']).write_text(json.dumps({'gasto_micro_brl': 740000}), encoding='utf-8')
            raise subprocess.TimeoutExpired(argumentos, 1, stderr='travou (sintético)')
        lote = self.pasta / 'lote.json'
        lote.write_text(json.dumps([{'nome': 'velha', 'modelos_por_etapa': {}, 'codigo': str(self.pasta / 'outra/scripts')},
                                    {'nome': 'b', 'modelos_por_etapa': {}}]), encoding='utf-8')
        with mock.patch.object(prova.subprocess, 'run', rodar), mock.patch('codex_apuracao.log'), mock.patch('sys.stdout'):
            resultado = prova.main(['--lote', str(lote), '--teto-brl', '100', '--saida', str(self.pasta / 'saida'), '--simulado'])
        self.assertEqual(ler_json(self.pasta / 'saida/resultado.json'), json.loads(json.dumps(resultado)))
        self.assertEqual([c['estado'] for c in resultado['configuracoes']], ['erro_do_processo', 'nao_rodou'])
        return resultado

    def test_com_o_gasto_gravado_soma_e_para(self):
        resultado = self.ensaio(True)
        self.assertEqual(resultado['gasto_micro_brl'], 740000)
        self.assertIn('(código tempo esgotado)', resultado['parou'])
        self.assertIn('ao menos', resultado['parou'])

    def test_sem_o_gasto_legivel_para_dizendo_que_nao_sabe(self):
        resultado = self.ensaio(False)
        self.assertEqual(resultado['gasto_micro_brl'], 0)
        self.assertIn('não pôde ser lido', resultado['parou'])


@unittest.skipUnless(shutil.which('git'), 'sem git')
class CommitTest(Pasta):
    """C: the commit of a tree only when the tree is the root of a repository; what is changed or loose in it is said."""

    def repositorio(self, pasta):
        (pasta / 'scripts').mkdir(parents=True)
        (pasta / 'prompts').mkdir()
        (pasta / 'scripts/comum.py').write_text('x = 1\n', encoding='utf-8')
        (pasta / 'prompts/MESA.md').write_text('mesa\n', encoding='utf-8')
        (pasta / 'precos_modelos.json').write_text('{}\n', encoding='utf-8')
        git = ['git', '-C', str(pasta), '-c', 'user.name=prova', '-c', 'user.email=prova@exemplo.invalid', '-c', 'commit.gpgsign=false']
        for comando in (['init', '-q'], ['add', '-A'], ['commit', '-q', '-m', 'arvore']):
            subprocess.run([*git, *comando], check=True, capture_output=True)
        return subprocess.run([*git, 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

    def test_so_a_raiz_de_um_repositorio_da_o_commit(self):
        raiz = self.pasta / 'arvore'
        cabeca = self.repositorio(raiz)
        self.assertEqual(prova._commit(raiz / 'scripts'), {'commit': cabeca, 'alterada': False})
        # A loose copy inside that repository is not its commit.
        dentro = raiz / 'copia'
        shutil.copytree(raiz / 'scripts', dentro / 'scripts')
        commit = prova._commit(dentro / 'scripts')
        self.assertIsNone(commit['commit'])
        self.assertIn('não é a raiz de um repositório git', commit['motivo'])
        fora = self.pasta / 'solta'
        shutil.copytree(raiz / 'scripts', fora / 'scripts')
        self.assertEqual(prova._commit(fora / 'scripts'), {'commit': None, 'motivo': 'a árvore não está num repositório git'})

    def test_o_que_muda_fora_do_commit(self):
        raiz = self.pasta / 'arvore'
        cabeca = self.repositorio(raiz)
        (raiz / 'scripts/__pycache__').mkdir()
        (raiz / 'scripts/__pycache__/comum.cpython-312.pyc').write_bytes(b'x')
        self.assertEqual(prova._commit(raiz / 'scripts'), {'commit': cabeca, 'alterada': False})
        for mudar, desfazer in (
                (lambda: (raiz / 'scripts/novo.py').write_text('y = 2\n', encoding='utf-8'), lambda: (raiz / 'scripts/novo.py').unlink()),
                (lambda: (raiz / 'prompts/OUTRO.md').write_text('z\n', encoding='utf-8'), lambda: (raiz / 'prompts/OUTRO.md').unlink()),
                (lambda: (raiz / 'prompts/MESA.md').write_text('outra\n', encoding='utf-8'),
                 lambda: (raiz / 'prompts/MESA.md').write_text('mesa\n', encoding='utf-8')),
                (lambda: (raiz / 'precos_modelos.json').write_text('{"x": 1}\n', encoding='utf-8'),
                 lambda: (raiz / 'precos_modelos.json').write_text('{}\n', encoding='utf-8'))):
            mudar()
            with self.subTest(alterada=True):
                self.assertEqual(prova._commit(raiz / 'scripts'), {'commit': cabeca, 'alterada': True})
            desfazer()
        self.assertEqual(prova._commit(raiz / 'scripts'), {'commit': cabeca, 'alterada': False})


class GastoDoFilhoTest(Pasta):
    def test_so_um_inteiro_nao_negativo_e_gasto(self):
        arquivo = self.pasta / 'gasto.json'
        for valor in (-1, 'texto', '100', 1.5, True, None, [1]):
            arquivo.write_text(json.dumps({'gasto_micro_brl': valor}), encoding='utf-8')
            with self.subTest(valor=valor), self.assertRaises((ValueError, TypeError, KeyError)):
                prova._ler_gasto(arquivo)
        for conteudo in ('{}', '[1]', 'nada', ''):
            arquivo.write_text(conteudo, encoding='utf-8')
            with self.subTest(conteudo=conteudo), self.assertRaises((ValueError, TypeError, KeyError)):
                prova._ler_gasto(arquivo)
        for valor in (0, 740000):
            arquivo.write_text(json.dumps({'gasto_micro_brl': valor}), encoding='utf-8')
            self.assertEqual(prova._ler_gasto(arquivo), valor)


class OrigemTest(Pasta):
    def test_modulo_de_outra_arvore_ja_carregado_e_recusado(self):
        caminho = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), caminho))
        with self.assertRaisesRegex(RuntimeError, 'veio de'):
            prova.carregar(self.pasta)
        # Another tree's code is imported with this command's folder out of the import path, not only behind it.
        self.assertNotIn(prova.SCRIPTS, [Path(p or '.').resolve() for p in sys.path])
        self.assertEqual(Path(sys.path[0]).resolve(), self.pasta.resolve())


def cliente_que(falha):
    """A subclass of the ruler's client whose FIRST instance answers its ``falha['chamada']``-th call with ``falha['resposta']``
    (or raises ``falha['erro']``)."""
    criados = []
    original = regua.Cliente

    class Cliente(original):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            criados.append(self)
            self.vez = 0

        def _responder(self, pedido):
            self.vez += 1
            if self is criados[0] and self.vez == falha['chamada']:
                self.medidor.medir(pedido, 'inventario')
                if 'erro' in falha:
                    raise falha['erro']
                return falha['resposta'](pedido)
            return super()._responder(pedido)
    return Cliente


def cortada(pedido):
    """A call cut at max_tokens: billed (20 thousand written, 16 thousand out) and useless."""
    uso = SimpleNamespace(input_tokens=0, output_tokens=16000, cache_read_input_tokens=0, cache_creation_input_tokens=20000, cache_creation=None)
    return SimpleNamespace(content=[SimpleNamespace(type='text', text='corte')], usage=uso, model=pedido['model'], stop_reason='max_tokens')


class EnsaioTest(Pasta):
    def ensaio(self, itens, teto='100', *extra, pasta='saida'):
        saida = self.pasta / pasta
        with mock.patch('codex_apuracao.log'), mock.patch('sys.stdout'):
            resultado = prova.main(['--lote', str(self.lote(itens)), '--teto-brl', teto, '--saida', str(saida), '--simulado', *extra])
        return resultado, saida

    def test_outra_arvore_roda_num_processo_a_parte_com_os_modulos_dela_e_o_teto_segue(self):
        """A copy of this tree stands for the published one: its configuration runs in a process of its own, importing only from
        the copy; the ceiling and the order go on across the two; the interval waits between rounds."""
        raiz = TESTES.parent
        copia = self.pasta / 'arvore'
        for pasta in ('scripts', 'testes', 'prompts', 'modelos', 'casos'):
            shutil.copytree(raiz / pasta, copia / pasta, ignore=shutil.ignore_patterns('__pycache__'))
        for arquivo in ('AGENTS.md', 'README.md', 'precos_modelos.json', 'configuracao.json'):
            shutil.copyfile(raiz / arquivo, copia / arquivo)
        cabeca = None
        if shutil.which('git'):  # the other tree is a repository: its commit goes to the result
            git = ['git', '-C', str(copia), '-c', 'user.name=prova', '-c', 'user.email=prova@exemplo.invalid', '-c', 'commit.gpgsign=false']
            for comando in (['init', '-q'], ['add', '-A'], ['commit', '-q', '-m', 'arvore da prova']):
                subprocess.run([*git, *comando], check=True, capture_output=True)
            cabeca = subprocess.run([*git, 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        esperas = []
        with mock.patch.object(prova.time, 'sleep', esperas.append):
            resultado, saida = self.ensaio([{'nome': 'c', 'modelos_por_etapa': C},
                                            {'nome': 'velha', 'modelos_por_etapa': {}, 'codigo': str(copia / 'scripts')}], '100', '--intervalo', '360')
        c, velha = resultado['configuracoes']
        self.assertEqual((velha['estado'], c['estado']), ('concluido', 'concluido'))
        self.assertEqual(Path(velha['produto']), (copia / 'scripts').resolve())
        self.assertEqual(Path(c['produto']), (raiz / 'scripts').resolve())
        # The commit of the other tree, from git in its folder, not only its path.
        if cabeca:
            self.assertEqual(velha['arvore'], {'commit': cabeca, 'alterada': False})
            self.assertIn(f'Commit: {cabeca}\n', (saida / 'tabela.md').read_text(encoding='utf-8'))
            # A tracked file changed after the commit is said; what git does not track (the __pycache__ of the run) is not.
            with open(copia / 'scripts/comum.py', 'a', encoding='utf-8') as arquivo:
                arquivo.write('# mudado depois do commit\n')
            self.assertEqual(prova._commit(copia / 'scripts'), {'commit': cabeca, 'alterada': True})
        else:
            self.assertEqual(velha['arvore'], {'commit': None, 'motivo': 'git não respondeu'})  # no git where this runs
        self.assertEqual(resultado['gasto_micro_brl'], velha['custo_micro_brl'] + c['custo_micro_brl'])
        self.assertIn(360, esperas)
        self.assertTrue((saida / 'velha/saidas/codex_execucao.json').is_file())
        self.assertIn(f'Árvore: {copia / "scripts"}', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_cada_configuracao_numa_rodada_nova_com_a_tabela_e_as_publicacoes(self):
        resultado, saida = self.ensaio([{'nome': 'base', 'modelos_por_etapa': {}}, {'nome': 'c', 'modelos_por_etapa': C}])
        base, c = resultado['configuracoes']
        self.assertEqual((base['estado'], c['estado'], resultado['teto_atingido']), ('concluido', 'concluido', False))
        self.assertEqual((base['modelos'], c['modelos']), ([SONNET], [HAIKU, SONNET]))  # the round's: not the classifier's Haiku
        self.assertEqual(base['por_etapa']['trocas'], [])
        [troca] = c['por_etapa']['trocas']
        self.assertEqual((troca['etapa'], troca['de'], troca['para']), ('geracao_inicial', HAIKU, SONNET))
        self.assertGreater(troca['tokens_gravados'], troca['tokens_que_leria_sem_troca'])
        self.assertGreater(troca['micro_brl_gravado'], troca['micro_brl_a_mais'])
        self.assertEqual({e: d['modelos'] for e, d in c['por_etapa']['etapas'].items()},
                         {'classificador': [HAIKU], **{e: [HAIKU] for e in C},
                          **{e: [SONNET] for e in ('geracao_inicial', 'revisao', 'sintese')}})
        # The scope classifier (item 13), before the round, in the product's report: a stage of its own, first, on the cheapest
        # model of the provider. Its call is in the configuration's cost as the round recorded it: the Total adds up the rows.
        for linha in (base, c):
            etapas = linha['por_etapa']['etapas']
            self.assertEqual(next(iter(etapas)), 'classificador')
            self.assertEqual((etapas['classificador']['modelos'], etapas['classificador']['chamadas']), ([HAIKU], 1))
            self.assertGreater(etapas['classificador']['micro_brl'], 0)
            self.assertEqual(sum(d['micro_brl'] for d in etapas.values()), linha['custo_micro_brl'])
        # The batch's own count is the product's record of each call.
        self.assertEqual(resultado['gasto_micro_brl'], base['custo_micro_brl'] + c['custo_micro_brl'])
        self.assertLess(c['custo_micro_brl'], base['custo_micro_brl'])
        self.assertEqual(ler_json(saida / 'resultado.json'), json.loads(json.dumps(resultado)))
        texto = (saida / 'tabela.md').read_text(encoding='utf-8')
        self.assertIn('## c: concluido', texto)
        self.assertIn(f'| etapa | modelos | chamadas | faixa alta | R$ |\n|---|---|---|---|---|\n| classificador | {HAIKU} | 1 | 0 | ', texto)
        self.assertIn(f'Troca em geracao_inicial: {HAIKU} -> {SONNET}; custo a mais R$ ', texto)
        self.assertIn('estimado pelas viradas de etapa sem troca desta rodada', texto)
        for nome in ('base', 'c'):
            self.assertTrue((saida / nome / 'saidas/achados/revisoes/r3_sintese').is_dir(), nome)
            self.assertTrue((saida / nome / 'saidas/codex_execucao.json').is_file(), nome)
        self.assertEqual(ler_json(saida / 'c/saidas/codex_execucao.json')['modelos_por_etapa'], C)
        # E: what the round froze from the prompts of its data folder, in each line.
        for linha in (base, c):
            self.assertEqual((linha['mesa']['modo'], linha['mesa']['versao'], linha['mesa']['versao_prompts']),
                             ('mesa', comum.VERSAO_MESA, comum.VERSAO_PROMPTS))
            self.assertRegex(linha['mesa']['sha256'], '^[0-9a-f]{64}$')
        self.assertIn(f'Instruções congeladas: modo mesa, MESA.md {comum.VERSAO_MESA} (sha256 ', texto)
        self.assertNotIn('modelos_por_etapa', ler_json(saida / 'base/saidas/codex_execucao.json'))
        # No key goes anywhere: not even the placeholder the rehearsal's server uses.
        for arquivo in saida.rglob('*'):
            if arquivo.is_file():
                self.assertNotIn('sem-chave-linha-de-base', arquivo.read_text(encoding='utf-8', errors='replace'), arquivo)

    def test_o_teto_para_antes_da_chamada_seguinte_e_o_lote_para(self):
        """The scope classifier (item 13) is the first call of each question, before the round, and paid: at one micro-real it
        goes out and the round's first call does not; with the ceiling right past its cost, one call more goes out (the round's
        first) and the second does not."""
        def ensaio(teto, pasta):
            chamadas = []
            responder, classificar = regua.Cliente._responder, regua.Cliente.create
            with mock.patch.object(regua.Cliente, '_responder', lambda cliente, pedido: chamadas.append('rodada') or responder(cliente, pedido)), \
                    mock.patch.object(regua.Cliente, 'create', lambda cliente, **pedido: chamadas.append('classificador') or classificar(cliente, **pedido)):
                resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}], teto, pasta=pasta)
            a, b = resultado['configuracoes']
            self.assertTrue(resultado['teto_atingido'])
            self.assertEqual(a['estado'], 'erro')
            self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'])  # what the product recorded, the classifier included
            self.assertEqual((b['estado'], b['motivo']), ('nao_rodou', 'teto do lote atingido'))
            self.assertIn('(teto atingido)', (saida / 'tabela.md').read_text(encoding='utf-8'))
            return chamadas, a, len(list((saida / 'a/saidas').glob('api_uso_*.json')))
        chamadas, a, registradas = ensaio('0.000001', 'saida')
        self.assertEqual((chamadas, registradas), (['classificador'], 0))  # asked once: the ceiling is checked BEFORE the next call
        self.assertGreater(a['custo_micro_brl'], 0)  # the classifier's call alone, as the round recorded it
        classificador = a['custo_micro_brl']
        chamadas, a, registradas = ensaio(str(Decimal(classificador + 1) / 1_000_000), 'saida_2')
        self.assertEqual((chamadas, registradas), (['classificador', 'rodada'], 1))  # the round's first call went out, the second did not
        self.assertGreater(a['custo_micro_brl'], classificador)

    def test_o_teto_no_meio_de_uma_rodada_a_para_ali(self):
        """The ceiling at R$ 2, inside the cost of one round (about R$ 5.50): the round stops at the call after it, and the batch
        spent at most one call above it."""
        resultado, _ = self.ensaio([{'nome': 'b', 'modelos_por_etapa': {}}, {'nome': 'c', 'modelos_por_etapa': C}], teto='2')
        b, c = resultado['configuracoes']
        self.assertEqual((b['estado'], c['estado'], resultado['teto_atingido']), ('erro', 'nao_rodou', True))
        self.assertGreaterEqual(resultado['gasto_micro_brl'], 2_000_000)
        self.assertLess(resultado['gasto_micro_brl'], 3_000_000)
        self.assertEqual(resultado['gasto_micro_brl'], b['custo_micro_brl'])

    def test_a_chamada_cobrada_que_falha_entra_no_teto(self):
        """B1: cut at max_tokens, billed, and the round fails. Its cost is in the ceiling (the error brings the usage), and the
        ceiling below it stops the batch."""
        antes_do_acerto = []
        acertar = prova.Teto.acertar

        def espiar(teto, gasto):
            antes_do_acerto.append(teto.gasto)
            return acertar(teto, gasto)
        with mock.patch.object(regua, 'Cliente', cliente_que({'chamada': 2, 'resposta': cortada})), \
                mock.patch.object(prova.Teto, 'acertar', espiar):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}], teto='1')
        self.assertGreater(antes_do_acerto[0], 1_155_000)  # the cut call was added when it failed, not only by the end of the round
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], b['estado'], resultado['teto_atingido']), ('erro', 'nao_rodou', True))
        # 20 thousand written at US$ 2.50 and 16 thousand out at 10, at 5.5 reais: R$ 1.155 for the cut call alone.
        self.assertGreater(resultado['gasto_micro_brl'], 1_155_000)
        self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'])  # what the product recorded, the cut call included
        self.assertEqual(len(list((saida / 'a/saidas').glob('api_uso_*.json'))), 2)
        self.assertNotIn('parou', resultado)

    def test_ao_fim_de_cada_rodada_o_lote_se_acerta_pelo_custo_registrado(self):
        """What the calls added falls short (here, nothing): the round's recorded cost is what the batch spent."""
        with mock.patch.object(prova.Teto, 'somar', lambda teto, uso, modelo, pedido=None: None):
            resultado, _ = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        a, b = resultado['configuracoes']
        self.assertGreater(a['custo_micro_brl'], 0)
        self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'] + b['custo_micro_brl'])

    def chamadas_com(self, falha):
        """The batch a, b with the provider of ``a`` raising ``falha`` at its 2nd call; (result, calls to the provider)."""
        chamadas = []
        gerar = provedor_anthropic.ProvedorAnthropic.gerar

        def falhar(provedor, **pedido):
            chamadas.append(pedido['modelo'])
            if len(chamadas) == 2:
                raise falha
            return gerar(provedor, **pedido)
        with mock.patch.object(provedor_anthropic.ProvedorAnthropic, 'gerar', falhar):
            resultado, _ = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        return resultado, chamadas

    def test_o_erro_com_uso_parcial_conta_e_para_o_lote_sem_chamada_depois(self):
        parcial = prova.ErroIA('A resposta foi cortada no meio (sintético).', codigo='conexao', uso={'cache_escrita_5m': 100000, 'saida': 1000},
                               uso_parcial=True)
        resultado, chamadas = self.chamadas_com(parcial)
        self.assertEqual(len(chamadas), 2)  # nothing after the failed call
        self.assertEqual([c['estado'] for c in resultado['configuracoes']], ['erro', 'nao_rodou'])
        self.assertIn('sem uso conhecido por inteiro', resultado['parou'])
        # 100 thousand written at US$ 2.50 and a thousand out at 10, at 5.5 reais: R$ 1.43 at least, in the spend
        self.assertGreaterEqual(resultado['gasto_micro_brl'], 1_430_000)

    def test_a_chamada_estimada_entra_no_teto_o_lote_segue_e_a_tabela_diz(self):
        estimada = prova.ErroIA('A API encerrou o streaming sem resposta final (sintético).', codigo='incompleta', uso_desconhecido=True,
                                uso_estimado={'entrada_total': 100000, 'saida': 1000})
        resultado, chamadas = self.chamadas_com(estimada)
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], b['estado'], resultado.get('parou')), ('erro', 'concluido', None))
        self.assertTrue(a['gasto_inclui_estimativa'] and resultado['inclui_estimativa'])
        self.assertNotIn('gasto_inclui_estimativa', b)
        self.assertGreaterEqual(resultado['gasto_micro_brl'], 1_155_000 + b['custo_micro_brl'])
        self.assertEqual(resultado['estimativa_no_teto'], prova.ESTIMATIVA_NO_TETO)
        tabela = (self.pasta / 'saida/tabela.md').read_text(encoding='utf-8')
        self.assertIn('O gasto inclui estimativa de chamada cortada da OpenAI (P94), estimado pelo lado caro', tabela)
        self.assertEqual(tabela.count('Gasto: inclui estimativa'), 1)

    def test_as_tentativas_desligadas_chegam_a_linha_ao_lote_e_a_tabela(self):
        """R3 end to end: a client that can turn its retries off (here the ruler's, given the SDK's with_options)."""
        desligou = []

        def with_options(cliente, **opcoes):
            desligou.append(opcoes)
            return cliente
        with mock.patch.object(regua.Cliente, 'with_options', with_options, create=True):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}])
        self.assertEqual(desligou[:1], [{'max_retries': 0}])
        self.assertEqual((resultado['configuracoes'][0]['tentativas_do_sdk'], resultado['tentativas_do_sdk']), ('desligadas', 'desligadas'))
        self.assertIn('Tentativas do SDK: desligadas no comando', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_a_openai_no_ensaio_pela_regua_da_openai(self):
        """The same script by the Responses API, in a data folder whose provider is OpenAI: one ceiling for both providers."""
        resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'o', 'modelos_por_etapa': {}, 'provedor': 'openai'}])
        a, o = resultado['configuracoes']
        self.assertEqual((a['estado'], o['estado'], a['provedor'], o['provedor']), ('concluido', 'concluido', 'anthropic', 'openai'))
        self.assertEqual((a['modelos'], o['modelos']), ([SONNET], ['gpt-6.1-sol']))
        self.assertGreater(o['custo_micro_brl'], 0)
        self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'] + o['custo_micro_brl'])
        self.assertNotIn('inclui_estimativa', resultado)
        self.assertNotIn('tentativas_do_sdk', resultado)  # the ruler's clients have no retries to turn off
        tabela = (saida / 'tabela.md').read_text(encoding='utf-8')
        self.assertIn('## o: concluido\n\nModelos por etapa: nenhum (o da conversa em todas)\nProvedor: OpenAI\n', tabela)
        registro = ler_json(next((saida / 'o/saidas').glob('api_uso_*.json')))
        self.assertEqual((registro['modelo'], registro['custo']['preco_estimado']), ('gpt-6.1-sol', False))

    def test_a_chamada_da_openai_cortada_no_ensaio_entra_pela_estimativa(self):
        """P94 end to end: the stream of the round's 2nd call (the 3rd ``create``: the scope classifier's is the first, item 13)
        breaks after its first event; the product estimates it, the ceiling takes the estimate, the round fails, the batch goes on
        and says the spend includes an estimate."""
        import regua_openai
        criar = regua_openai.ClienteOpenAI.create
        vezes = []

        class Cortado:
            def __iter__(self):
                yield SimpleNamespace(type='response.output_text.delta', delta='começo')
                raise ConnectionError('a conexão caiu (sintético)')

            def close(self):
                pass

        def create(cliente, **pedido):
            vezes.append(pedido['model'])
            return Cortado() if len(vezes) == 3 else criar(cliente, **pedido)
        with mock.patch.object(regua_openai.ClienteOpenAI, 'create', create):
            resultado, saida = self.ensaio([{'nome': 'o', 'modelos_por_etapa': {}, 'provedor': 'openai'},
                                            {'nome': 'b', 'modelos_por_etapa': {}, 'provedor': 'openai'}])
        o, b = resultado['configuracoes']
        self.assertEqual((o['estado'], b['estado'], resultado.get('parou')), ('erro', 'concluido', None))
        self.assertTrue(o['gasto_inclui_estimativa'] and resultado['inclui_estimativa'])
        registros = list(map(ler_json, (saida / 'o/saidas').glob('api_uso_*.json')))
        self.assertEqual((len(registros), len([r for r in registros if r.get('uso_estimado')])), (2, 1))  # the round's 1st, then the cut
        self.assertGreaterEqual(resultado['gasto_micro_brl'], o['custo_micro_brl'] + b['custo_micro_brl'])
        self.assertIn('Gasto: inclui estimativa', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_arvore_sem_a_regua_da_openai_recusa_o_ensaio_antes_de_tudo(self):
        with mock.patch.object(prova, 'REGUA_OPENAI', 'regua_que_nao_existe.py'), \
                self.assertRaisesRegex(ValueError, 'o: O ensaio da OpenAI precisa da régua da OpenAI'):
            self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'o', 'modelos_por_etapa': {}, 'provedor': 'openai'}])
        self.assertFalse((self.pasta / 'saida').exists())

    def test_o_modelo_da_conversa(self):
        resultado, saida = self.ensaio([{'nome': 'h', 'modelos_por_etapa': {}, 'modelo': HAIKU}])
        h, = resultado['configuracoes']
        self.assertEqual((h['estado'], h['modelos'], h['provedor'], h['modelo']), ('concluido', [HAIKU], 'anthropic', HAIKU))
        self.assertIn(f'Provedor: Anthropic; modelo da conversa: {HAIKU}', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_o_erro_inesperado_para_o_lote_sem_chamada_depois(self):
        resultado, chamadas = self.chamadas_com(KeyError('inesperado (sintético)'))
        self.assertEqual(len(chamadas), 2)
        self.assertEqual([c['estado'] for c in resultado['configuracoes']], ['erro', 'nao_rodou'])
        self.assertIn('erro inesperado', resultado['parou'])

    def test_a_rodada_sem_fim_para_o_lote(self):
        """A: past its waiting time, a call may still be in the air and be billed later; the batch stops and says 'at least'."""
        with mock.patch.object(prova, '_aguardar', side_effect=TimeoutError('A rodada passou do tempo de espera.')):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], a['gasto_ao_menos'], b['estado']), ('sem_fim', True, 'nao_rodou'))
        self.assertIn('pode estar no ar', resultado['parou'])
        self.assertIn('Gasto: ao menos o registrado', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_a_copia_das_saidas_que_falha_nao_derruba_a_rodada_paga(self):
        """The round is paid: its line goes out with a warning, its cost stays in the batch, and the batch goes on."""
        copiar = prova.shutil.copytree
        vezes = []

        def falhar_a_primeira(origem, destino, *args, **kwargs):
            if Path(destino).name == 'saidas':  # the copy of a round's outputs; the rehearsal's own copies go through
                vezes.append(destino)
                if len(vezes) == 1:
                    raise OSError('disco cheio (sintético)')
            return copiar(origem, destino, *args, **kwargs)
        with mock.patch.object(prova.shutil, 'copytree', falhar_a_primeira):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], b['estado']), ('concluido', 'concluido'))
        self.assertEqual(a['aviso'], 'Saídas da rodada não copiadas: OSError.')
        self.assertGreater(a['custo_micro_brl'], 0)
        self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'] + b['custo_micro_brl'])
        self.assertFalse((saida / 'a/saidas').exists())
        self.assertTrue((saida / 'b/saidas/codex_execucao.json').is_file())

    def test_o_erro_sem_uso_conhecido_para_o_lote(self):
        with mock.patch.object(regua, 'Cliente', cliente_que({'chamada': 2, 'erro': RuntimeError('a conexão caiu (sintético)')})):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], b['estado'], resultado['teto_atingido']), ('erro', 'nao_rodou', False))
        self.assertIn('não se sabe quanto o provedor cobrou', resultado['parou'])
        self.assertEqual(b['motivo'], 'o lote parou')
        self.assertIn('O lote parou:', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_o_resultado_e_gravado_a_cada_configuracao(self):
        """R5: what a later failure would leave is what was spent so far, written."""
        vistos = []
        gravar = prova._gravar_resultado

        def espiar(saida, resultado, configuracoes):
            feito = gravar(saida, resultado, configuracoes)
            vistos.append([c['estado'] for c in ler_json(saida / 'resultado.json')['configuracoes']])
            return feito
        with mock.patch.object(prova, '_gravar_resultado', espiar):
            self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        self.assertEqual(vistos[0], ['concluido', 'nao_rodou'])
        self.assertEqual(vistos[-1], ['concluido', 'concluido'])

    def test_a_pergunta_que_o_classificador_barra_fica_anotada_e_o_lote_segue(self):
        """Item 13: a question the scope classifier keeps out opens no round. The line says why; its paid call is in the batch's
        spend (the line has no round to cost); the batch goes on."""
        with mock.patch.object(regua, 'RESPOSTA_DO_CLASSIFICADOR', 'fora_do_escopo'):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}])
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], b['estado'], resultado['teto_atingido'], resultado.get('parou')),
                         ('recusada_antes', 'recusada_antes', False, None))
        self.assertEqual(a['motivo'], 'o classificador de escopo não deixou a pergunta seguir (fora_do_escopo); a chamada dele está no '
                                      'gasto do lote')
        self.assertNotIn('custo_micro_brl', a)
        self.assertGreater(resultado['gasto_micro_brl'], 0)  # the two classifier calls
        self.assertFalse((saida / 'a/saidas').exists())
        self.assertIn('## a: recusada_antes', (saida / 'tabela.md').read_text(encoding='utf-8'))

    def test_a_recusa_fica_anotada_e_o_lote_segue(self):
        criados = []
        original = regua.Cliente

        class Cliente(original):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                criados.append(self)

            def _responder(self, pedido):
                if self is criados[0]:
                    self.medidor.medir(pedido, 'inventario')
                    uso = SimpleNamespace(input_tokens=0, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=10,
                                          cache_creation=None)
                    return SimpleNamespace(content=[], usage=uso, model=pedido['model'], stop_reason='refusal')
                return super()._responder(pedido)
        with mock.patch.object(regua, 'Cliente', Cliente):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': C}, {'nome': 'b', 'modelos_por_etapa': {}}])
        a, b = resultado['configuracoes']
        self.assertEqual((a['estado'], b['estado'], resultado['teto_atingido']), ('erro', 'concluido', False))
        self.assertIn('recusou', a['situacao']['mensagem'])
        self.assertIn('## a: erro', (saida / 'tabela.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
