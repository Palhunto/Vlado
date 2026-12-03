"""O comando da prova de modelo por etapa (passo 4, item 3), só no ensaio: provedor simulado da régua, sem chave, sem rede.

A prova de verdade é paga e é do dono; aqui só o caminho: lote, conferência antes de gastar, uma rodada nova por configuração,
teto do lote antes de cada chamada, recusa anotada e o lote seguindo, tabela e publicações guardadas.
"""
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
    """P94: an OpenAI call cut after its first event reports no usage; it enters the ceiling by the product's estimate, all as
    full input, and the round says so; without an estimate, the batch stops."""
    ESTIMADO = {'entrada_total': 100000, 'saida': 1000}

    def provedor(self, faz):
        teto = prova.Teto(TESTES.parent, 10_000_000)
        falso = SimpleNamespace(gerar=lambda **pedido: faz())
        return prova.ProvedorComTeto(falso, teto), teto

    def esperado(self):
        uso = prova.inferencia_api.uso_da_estimativa(self.ESTIMADO)
        return prova.custo.custo_da_chamada(TESTES.parent, 'gpt-6.1-sol', uso)['micro_brl']

    def test_o_erro_estimado_entra_no_teto_e_nao_para(self):
        def cortar():
            raise prova.ErroIA('A API encerrou o streaming sem resposta final.', codigo='incompleta', uso_desconhecido=True,
                               uso_estimado=self.ESTIMADO, modelo='gpt-6.1-sol')
        provedor, teto = self.provedor(cortar)
        with self.assertRaises(prova.ErroIA):
            provedor.gerar(modelo='gpt-6.1-sol')
        # 100 thousand of full input at US$ 2 and a thousand out at 10, at 5.5 reais: R$ 1.155, no cache read
        self.assertEqual((teto.gasto, teto.estimado, teto.parar), (self.esperado(), True, None))
        self.assertEqual(teto.gasto, 1_155_000)

    def test_a_resposta_estimada_tambem(self):
        provedor, teto = self.provedor(lambda: prova.inferencia_api.Resposta('', (), {}, 'gpt-6.1-sol', uso_desconhecido=True,
                                                                             uso_estimado=self.ESTIMADO))
        provedor.gerar(modelo='gpt-6.1-sol')
        self.assertEqual((teto.gasto, teto.estimado, teto.parar), (1_155_000, True, None))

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

    def test_a_resposta_com_uso_parcial_conta_e_para(self):
        provedor, teto = self.provedor(lambda: prova.inferencia_api.Resposta('', (), {'saida': 1000}, 'gpt-6.1-sol', uso_parcial=True))
        provedor.gerar(modelo='gpt-6.1-sol')
        self.assertGreater(teto.gasto, 0)
        self.assertIn('uso parcial', teto.parar)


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
    def ensaio(self, itens, teto='100', *extra):
        saida = self.pasta / 'saida'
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
        self.assertEqual((base['modelos'], c['modelos']), ([SONNET], [HAIKU, SONNET]))
        self.assertEqual(base['por_etapa']['trocas'], [])
        [troca] = c['por_etapa']['trocas']
        self.assertEqual((troca['etapa'], troca['de'], troca['para']), ('geracao_inicial', HAIKU, SONNET))
        self.assertGreater(troca['tokens_gravados'], troca['tokens_que_leria_sem_troca'])
        self.assertGreater(troca['micro_brl_gravado'], troca['micro_brl_a_mais'])
        self.assertEqual({e: d['modelos'] for e, d in c['por_etapa']['etapas'].items()},
                         {**{e: [HAIKU] for e in C}, **{e: [SONNET] for e in ('geracao_inicial', 'revisao', 'sintese')}})
        # The batch's own count is the product's record of each call.
        self.assertEqual(resultado['gasto_micro_brl'], base['custo_micro_brl'] + c['custo_micro_brl'])
        self.assertLess(c['custo_micro_brl'], base['custo_micro_brl'])
        self.assertEqual(ler_json(saida / 'resultado.json'), json.loads(json.dumps(resultado)))
        texto = (saida / 'tabela.md').read_text(encoding='utf-8')
        self.assertIn('## c: concluido', texto)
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
        chamadas = []
        responder = regua.Cliente._responder
        with mock.patch.object(regua.Cliente, '_responder', lambda cliente, pedido: chamadas.append(1) or responder(cliente, pedido)):
            resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'b', 'modelos_por_etapa': {}}], teto='0.000001')
        self.assertEqual(len(chamadas), 1)  # the provider was asked once: the ceiling is checked BEFORE the next call
        a, b = resultado['configuracoes']
        self.assertTrue(resultado['teto_atingido'])
        self.assertEqual(a['estado'], 'erro')
        self.assertEqual(len(list((saida / 'a/saidas').glob('api_uso_*.json'))), 1)  # the first call went out, the second did not
        self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'])
        self.assertEqual((b['estado'], b['motivo']), ('nao_rodou', 'teto do lote atingido'))
        self.assertIn('(teto atingido)', (saida / 'tabela.md').read_text(encoding='utf-8'))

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
        with mock.patch.object(prova.Teto, 'somar', lambda teto, uso, modelo: None):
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
        tabela = (self.pasta / 'saida/tabela.md').read_text(encoding='utf-8')
        self.assertIn('O gasto inclui estimativa de chamada cortada da OpenAI (P94).', tabela)
        self.assertEqual(tabela.count('Gasto: inclui estimativa'), 1)

    def test_a_openai_no_ensaio_pela_regua_da_openai(self):
        """The same script by the Responses API, in a data folder whose provider is OpenAI: one ceiling for both providers."""
        resultado, saida = self.ensaio([{'nome': 'a', 'modelos_por_etapa': {}}, {'nome': 'o', 'modelos_por_etapa': {}, 'provedor': 'openai'}])
        a, o = resultado['configuracoes']
        self.assertEqual((a['estado'], o['estado'], a['provedor'], o['provedor']), ('concluido', 'concluido', 'anthropic', 'openai'))
        self.assertEqual((a['modelos'], o['modelos']), ([SONNET], ['gpt-6.1-sol']))
        self.assertGreater(o['custo_micro_brl'], 0)
        self.assertEqual(resultado['gasto_micro_brl'], a['custo_micro_brl'] + o['custo_micro_brl'])
        self.assertNotIn('inclui_estimativa', resultado)
        tabela = (saida / 'tabela.md').read_text(encoding='utf-8')
        self.assertIn('## o: concluido\n\nModelos por etapa: nenhum (o da conversa em todas)\nProvedor: OpenAI\n', tabela)
        registro = ler_json(next((saida / 'o/saidas').glob('api_uso_*.json')))
        self.assertEqual((registro['modelo'], registro['custo']['preco_estimado']), ('gpt-6.1-sol', False))

    def test_a_chamada_da_openai_cortada_no_ensaio_entra_pela_estimativa(self):
        """P94 end to end: the stream of the 2nd call breaks after its first event; the product estimates it, the ceiling takes
        the estimate, the round fails, the batch goes on and says the spend includes an estimate."""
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
            return Cortado() if len(vezes) == 2 else criar(cliente, **pedido)
        with mock.patch.object(regua_openai.ClienteOpenAI, 'create', create):
            resultado, saida = self.ensaio([{'nome': 'o', 'modelos_por_etapa': {}, 'provedor': 'openai'},
                                            {'nome': 'b', 'modelos_por_etapa': {}, 'provedor': 'openai'}])
        o, b = resultado['configuracoes']
        self.assertEqual((o['estado'], b['estado'], resultado.get('parou')), ('erro', 'concluido', None))
        self.assertTrue(o['gasto_inclui_estimativa'] and resultado['inclui_estimativa'])
        estimados = [r for r in map(ler_json, (saida / 'o/saidas').glob('api_uso_*.json')) if r.get('uso_estimado')]
        self.assertEqual(len(estimados), 1)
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
