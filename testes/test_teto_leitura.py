"""Teto da leitura que vai ao modelo (tarefa csv-teto, item 1, 18/12).

A ação texto lia 200 linhas fixas, fosse qual fosse o tamanho delas, e ignorava ``limite``: num CSV largo, o resultado ia ao modelo
cortado em 60.000 caracteres no meio de uma linha, e o modelo não tinha como pedir menos. Agora: no máximo TETO_LEITURA caracteres de
texto, linhas inteiras enquanto couberem, a primeira linha maior que o teto cortada e avisada, ``limite`` de 1 a 200 linhas, e
``proximo_inicio`` para continuar. Só dados sintéticos; sem modelo e sem rede.
"""
import csv
import io
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cadastrar_documentos as cadastro
from codex_apuracao import LINHAS_DO_TEXTO, TETO_LEITURA, fatiar_linhas, janela_da_unidade, para_o_modelo
from comum import ler_json
import test_codex_integracao as integracao


def csv_largo(linhas=183, colunas=287):
    """Um CSV sintético largo, como os de compras públicas: cabeçalho com nomes de coluna e linhas de ~2.500 caracteres."""
    saida = io.StringIO()
    escrita = csv.writer(saida, lineterminator='\n')
    escrita.writerow([f'coluna_sintetica_{c:03d}' for c in range(colunas)])
    for n in range(1, linhas):
        escrita.writerow([f'v{n}x{c}' if c % 3 else '' for c in range(colunas)])
    return saida.getvalue()


class FatiarLinhasTest(unittest.TestCase):
    def test_leitura_comum_fica_como_antes(self):
        linhas = [f'linha {n} de prosa sintética' for n in range(1, 501)]
        r = fatiar_linhas(linhas, 1)
        self.assertEqual((r['localizador'], r['texto'], r['total_linhas']), ('linhas 1-200', '\n'.join(linhas[:200]), 500))
        self.assertEqual(r['proximo_inicio'], 201)
        self.assertNotIn('truncado', r)
        fim = fatiar_linhas(linhas, 401)
        self.assertEqual(fim['localizador'], 'linhas 401-500')
        self.assertNotIn('proximo_inicio', fim)

    def test_linhas_largas_param_no_teto_inteiras(self):
        linhas = ['x' * 2500] * 183
        r = fatiar_linhas(linhas, 1)
        self.assertLessEqual(len(r['texto']), TETO_LEITURA)
        self.assertEqual((r['localizador'], r['proximo_inicio'], r['truncado']), ('linhas 1-7', 8, True))  # 8 linhas e 7 quebras passariam de 20.000
        self.assertEqual(r['texto'].split('\n'), linhas[:7])
        self.assertIn('inicio=8', r['aviso'])

    def test_uma_linha_maior_que_o_teto_vem_cortada_e_avisada(self):
        linhas = ['cabecalho', 'y' * 24_000, 'depois']
        r = fatiar_linhas(linhas, 2, 1)
        self.assertEqual((len(r['texto']), r['localizador'], r['proximo_inicio'], r['truncado']), (TETO_LEITURA, 'linhas 2-2', 3, True))
        self.assertIn('A linha 2 tem 24000 caracteres', r['aviso'])

    def test_limite_pede_menos_linhas(self):
        linhas = [f'l{n}' for n in range(1, 184)]
        r = fatiar_linhas(linhas, 175, 1)
        self.assertEqual((r['texto'], r['localizador'], r['proximo_inicio']), ('l175', 'linhas 175-175', 176))
        self.assertNotIn('truncado', r)

    def test_inicio_alem_do_fim_como_antes(self):
        self.assertEqual(fatiar_linhas(['a'] * 183, 300), {'texto': '', 'localizador': 'linhas 300-183', 'total_linhas': 183})


def unidade(n, largura=100):
    return [{'linha': i, 'texto': f'{i:05d} ' + 'p' * largura} for i in range(1, n + 1)]


class JanelaDaUnidadeTest(unittest.TestCase):
    """O mesmo teto no ler (pedido do Maestro): a unidade que passa do teto vai como janela em torno da passagem."""

    def test_unidade_que_cabe_vai_inteira(self):
        linhas = unidade(40)
        self.assertEqual(janela_da_unidade(linhas, {'linha_inicio': 1, 'linha_fim': 40}), (linhas, None))

    def test_unidade_grande_vai_em_janela_com_todas_as_linhas_citaveis(self):
        linhas = unidade(1000)
        janela, nota = janela_da_unidade(linhas, {'linha_inicio': 500, 'linha_fim': 539})
        numeros = [item['linha'] for item in janela]
        self.assertEqual(numeros, list(range(numeros[0], numeros[-1] + 1)))  # contínua
        self.assertLessEqual(numeros[0], 500)
        self.assertGreaterEqual(numeros[-1], 539)
        self.assertLessEqual(len(json.dumps(janela, ensure_ascii=False)), TETO_LEITURA + 2 * len(janela))
        self.assertLess(abs((500 - numeros[0]) - (numeros[-1] - 539)), 2)  # o entorno dos dois lados
        self.assertEqual((nota['total_linhas'], nota['linhas_enviadas']), (1000, f'{numeros[0]}-{numeros[-1]}'))
        self.assertIn('linhas citáveis 500 a 539', nota['aviso'])

    def test_no_comeco_o_entorno_vai_para_depois(self):
        janela, _ = janela_da_unidade(unidade(1000), {'linha_inicio': 1, 'linha_fim': 40})
        self.assertEqual(janela[0]['linha'], 1)
        self.assertGreater(janela[-1]['linha'], 100)

    def test_passagem_maior_que_o_teto_vem_inteira(self):
        janela, nota = janela_da_unidade(unidade(100, 1000), {'linha_inicio': 30, 'linha_fim': 69})
        self.assertEqual([i['linha'] for i in janela], list(range(30, 70)))
        self.assertEqual(nota['linhas_enviadas'], '30-69')

    def test_no_caminho_do_modelo_e_so_nas_rodadas_enxutas(self):
        resultado = {'operacao': 'ler', 'passagem': {'referencia': 'r', 'linha_inicio': 500, 'linha_fim': 539, 'trecho': 't'},
                     'unidade_completa': unidade(1000), 'aviso': 'Contexto textual.'}
        antes = json.dumps(resultado)
        enviado = para_o_modelo(resultado, 'ler', mock.Mock(enxuto=lambda: True))
        self.assertIn('unidade_recortada', enviado)
        self.assertLess(len(enviado['unidade_completa']), 1000)
        self.assertEqual(json.dumps(resultado), antes)  # o registro fica inteiro
        self.assertIs(para_o_modelo(resultado, 'ler', mock.Mock(enxuto=lambda: False)), resultado)
        pequeno = {**resultado, 'unidade_completa': unidade(30)}
        self.assertNotIn('unidade_recortada', para_o_modelo(pequeno, 'ler', mock.Mock(enxuto=lambda: True)))


class AcaoTextoTest(unittest.TestCase):
    setUp = integracao.CodexIntegrationTest.setUp
    start = integracao.CodexIntegrationTest.start
    tool = integracao.CodexIntegrationTest.tool

    def cadastrar_csv(self):
        pasta = self.root / 'recebidos_csv'
        pasta.mkdir()
        (pasta / 'contratos_sinteticos.csv').write_text(csv_largo(), encoding='utf-8')
        cadastro.cadastrar(self.root, 'alpha', [pasta / 'contratos_sinteticos.csv'], natureza='sinteticos')
        return next(d['id'] for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos'] if d['arquivo'].endswith('.csv'))

    def test_csv_largo_vem_no_teto_com_a_continuacao_e_limite_vale(self):
        documento = self.cadastrar_csv()
        identificador = self.start()
        r = self.tool(identificador, 'texto', documento=documento)
        self.assertLessEqual(len(r['texto']), TETO_LEITURA)
        self.assertTrue(r['truncado'])
        self.assertEqual(r['total_linhas'], 183)
        self.assertEqual(r['localizador'], f'linhas 1-{r["proximo_inicio"] - 1}')
        uma = self.tool(identificador, 'texto', documento=documento, inicio=180, limite=1)
        self.assertEqual((uma['localizador'], uma['proximo_inicio']), ('linhas 180-180', 181))
        self.assertTrue(uma['texto'].startswith(',v179x1,'))
        for limite in (0, LINHAS_DO_TEXTO + 1, '3', 2.0):  # noqa: B007
            with self.subTest(limite=limite), self.assertRaisesRegex(ValueError, 'Limite de linhas inválido'):
                self.tool(identificador, 'texto', documento=documento, limite=limite)

    def test_ler_de_um_arquivo_de_texto_grande_vai_em_janela(self):
        pasta = self.root / 'recebidos_txt'
        pasta.mkdir()
        linhas = [f'{n:05d} relato sintético longo ' + ('palavra ' * 12) + ('marcadorraro' if n == 700 else '') for n in range(1, 1201)]
        (pasta / 'relato_longo.txt').write_text('\n'.join(linhas) + '\n', encoding='utf-8')
        cadastro.cadastrar(self.root, 'alpha', [pasta / 'relato_longo.txt'], natureza='sinteticos')
        identificador = self.start()
        hit = self.tool(identificador, 'buscar', consulta='marcadorraro')['resultados'][0]
        lido = self.tool(identificador, 'ler', referencia=hit['referencia'])
        self.assertEqual(len(lido['unidade_completa']), 1200)  # o registro e a tela: a unidade inteira
        # A rodada deste fixture é do modo de antes da Mesa (sem MESA.md): a de uma rodada da Mesa, pelo mesmo caminho.
        enviado = para_o_modelo(lido, 'ler', mock.Mock(enxuto=lambda: True))
        numeros = [item['linha'] for item in enviado['unidade_completa']]
        self.assertLessEqual(numeros[0], lido['passagem']['linha_inicio'])
        self.assertGreaterEqual(numeros[-1], lido['passagem']['linha_fim'])
        self.assertLess(len(numeros), 1200)
        self.assertEqual(enviado['unidade_recortada']['total_linhas'], 1200)
        self.assertLessEqual(len(json.dumps(enviado['unidade_completa'], ensure_ascii=False)), TETO_LEITURA + 2 * len(numeros))


if __name__ == '__main__':
    unittest.main()
