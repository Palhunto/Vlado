"""Teto da leitura que vai ao modelo (tarefa csv-teto, item 1, 18/12).

A ação texto lia 200 linhas fixas, fosse qual fosse o tamanho delas, e ignorava ``limite``: num CSV largo, o resultado ia ao modelo
cortado em 60.000 caracteres no meio de uma linha, e o modelo não tinha como pedir menos. Agora: no máximo TETO_LEITURA caracteres de
texto, linhas inteiras enquanto couberem, a primeira linha maior que o teto cortada e avisada, ``limite`` de 1 a 200 linhas, e
``proximo_inicio`` para continuar. Só dados sintéticos; sem modelo e sem rede.
"""
import csv
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cadastrar_documentos as cadastro
from codex_apuracao import LINHAS_DO_TEXTO, TETO_LEITURA, fatiar_linhas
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
        for limite in (0, LINHAS_DO_TEXTO + 1, '3', 2.0):
            with self.subTest(limite=limite), self.assertRaisesRegex(ValueError, 'Limite de linhas inválido'):
                self.tool(identificador, 'texto', documento=documento, limite=limite)


if __name__ == '__main__':
    unittest.main()
