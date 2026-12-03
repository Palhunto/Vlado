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
import linha_de_base as regua  # noqa: E402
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
                         [{'nome': 'base', 'modelos_por_etapa': ()}, {'nome': 'c', 'modelos_por_etapa': tuple(C.items())}])
        outra = str(self.pasta / 'outra/scripts')
        self.assertEqual(prova.ler_lote(self.lote([{'nome': 'a', 'modelos_por_etapa': {'busca': 'x'}, 'codigo': outra, 'raiz': 'r', 'caso': 'k',
                                                   'pergunta_arquivo': 'p'}])),
                         [{'nome': 'a', 'modelos_por_etapa': (('busca', 'x'),), 'codigo': outra, 'raiz': 'r', 'caso': 'k', 'pergunta_arquivo': 'p'}])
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
        with self.assertRaisesRegex(ValueError, 'só com a Anthropic'):
            prova.conferir(self.pasta, [()])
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
            self.assertIsNone(velha['arvore'])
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
