"""O comando da prova de modelo por etapa (passo 4, item 3), só no ensaio: provedor simulado da régua, sem chave, sem rede.

A prova de verdade é paga e é do dono; aqui só o caminho: lote, conferência antes de gastar, uma rodada nova por configuração,
teto do lote antes de cada chamada, recusa anotada e o lote seguindo, tabela e publicações guardadas.
"""
import json
from pathlib import Path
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
                         [('base', ()), ('c', tuple(C.items()))])
        for ruim in ([], {}, [{'nome': 'a'}], [{'nome': 'A', 'modelos_por_etapa': {}}], [{'nome': 'a', 'modelos_por_etapa': {}, 'x': 1}],
                     [{'nome': 'a', 'modelos_por_etapa': {}}] * 2, [{'nome': 'a', 'modelos_por_etapa': {'outra': HAIKU}}],
                     [{'nome': f'n{i}', 'modelos_por_etapa': {}} for i in range(21)]):
            with self.subTest(ruim=str(ruim)[:60]), self.assertRaises(ValueError):
                prova.ler_lote(self.lote(ruim))
        (self.pasta / 'lote.json').write_text('[', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'ilegível'):
            prova.ler_lote(self.pasta / 'lote.json')

    def test_nada_se_gasta_sem_a_anthropic_ou_com_modelo_fora_da_lista(self):
        escrever_json(self.pasta / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None})
        lote = self.lote([{'nome': 'c', 'modelos_por_etapa': C}])
        saida = self.pasta / 'saida'
        with self.assertRaisesRegex(ValueError, f'{HAIKU} não está entre os permitidos'):
            prova.main(['--lote', str(lote), '--teto-brl', '10', '--saida', str(saida), '--raiz', str(self.pasta), '--caso', 'x',
                        '--pergunta-arquivo', str(lote)])
        escrever_json(self.pasta / 'configuracao.json', {'provedor': 'openai', 'modelo_preferido': None})
        with self.assertRaisesRegex(ValueError, 'só com a Anthropic'):
            prova.conferir(self.pasta, prova.ler_lote(self.lote([{'nome': 'base', 'modelos_por_etapa': {}}])))
        self.assertFalse(saida.exists())
        # no ceiling, even in the rehearsal; without --simulado, the data folder, the case and the question, all three
        for argumentos in (['--teto-brl', '0', '--simulado'], ['--teto-brl', '-1', '--simulado'], ['--teto-brl', '10'],
                           ['--teto-brl', '10', '--raiz', str(self.pasta)], ['--teto-brl', '10', '--raiz', str(self.pasta), '--caso', 'x']):
            with self.subTest(argumentos=argumentos), self.assertRaises(SystemExit), mock.patch('sys.stderr'):
                prova.main(['--lote', str(lote), '--saida', str(saida), *argumentos])


class EnsaioTest(Pasta):
    def ensaio(self, itens, teto='100'):
        saida = self.pasta / 'saida'
        with mock.patch('codex_apuracao.log'), mock.patch('sys.stdout'):
            resultado = prova.main(['--lote', str(self.lote(itens)), '--teto-brl', teto, '--saida', str(saida), '--simulado'])
        return resultado, saida

    def test_cada_configuracao_numa_rodada_nova_com_a_tabela_e_as_publicacoes(self):
        resultado, saida = self.ensaio([{'nome': 'base', 'modelos_por_etapa': {}}, {'nome': 'c', 'modelos_por_etapa': C}])
        base, c = resultado['configuracoes']
        self.assertEqual((base['estado'], c['estado'], resultado['teto_atingido']), ('concluido', 'concluido', False))
        self.assertEqual((base['modelos'], c['modelos']), ([SONNET], [HAIKU, SONNET]))
        self.assertEqual(base['por_etapa']['trocas'], [])
        [troca] = c['por_etapa']['trocas']
        self.assertEqual((troca['etapa'], troca['de'], troca['para']), ('geracao_inicial', HAIKU, SONNET))
        self.assertGreater(troca['tokens_regravados'], 0)
        self.assertEqual({e: d['modelos'] for e, d in c['por_etapa']['etapas'].items()},
                         {**{e: [HAIKU] for e in C}, **{e: [SONNET] for e in ('geracao_inicial', 'revisao', 'sintese')}})
        # The batch's own count is the product's record of each call.
        self.assertEqual(resultado['gasto_micro_brl'], base['custo_micro_brl'] + c['custo_micro_brl'])
        self.assertLess(c['custo_micro_brl'], base['custo_micro_brl'])
        self.assertEqual(ler_json(saida / 'resultado.json'), json.loads(json.dumps(resultado)))
        texto = (saida / 'tabela.md').read_text(encoding='utf-8')
        self.assertIn('## c: concluido', texto)
        self.assertIn(f'Troca em geracao_inicial: {HAIKU} -> {SONNET}', texto)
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
