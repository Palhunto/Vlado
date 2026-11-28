"""Item 8 (primeiro uso, PROD-10): a apuração de exemplo, montada do pacote fixo pelos caminhos reais de gravação.

Parte 1: o pacote conferido arquivo a arquivo; documentos, rodada, achados r1_busca, r2_revisao e r3_sintese com o
índice g1, a sugestão da IA aberta e a diligência; a marca do exemplo conferida no servidor; nenhum custo (nenhum
api_uso) e o OCR nunca inventado (sem a leitura congelada, o digitalizado entra como página sem texto).
Sem modelo e sem rede.
"""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import diligencias  # noqa: E402
import exemplo  # noqa: E402
import extrair_pdf  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from registros_achados import carregar  # noqa: E402
import sugestoes_quadros  # noqa: E402


class PacoteTest(unittest.TestCase):
    def test_o_pacote_confere_e_a_alteracao_e_recusada(self):
        dados = exemplo.pacote()
        self.assertEqual(dados['versao'], '1')
        self.assertEqual(dados['conteudo']['titulo'], 'Exemplo: Estrada do Campo Verde')
        with tempfile.TemporaryDirectory() as pasta:
            copia = Path(pasta) / 'pacote'
            shutil.copytree(exemplo.PACOTE, copia)
            (copia / 'documentos/aditivo_01_sintetico.pdf').write_bytes(b'%PDF-alterado')
            with self.assertRaisesRegex(ValueError, 'divergente: documentos/aditivo_01_sintetico.pdf'):
                exemplo.pacote(copia)

    def test_id_novo_a_cada_exemplo(self):
        primeiro, segundo = exemplo.novo_id(), exemplo.novo_id()
        self.assertNotEqual(primeiro, segundo)
        self.assertRegex(primeiro, r'^exemplo_[0-9a-f]{32}$')


class MontagemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Ambiente()
        cls.root = cls.env.root
        cls.info = exemplo.montar(cls.root, 'conta-sintetica', mapear=extrair_pdf.mapa_pdf)
        cls.caso = cls.info['caso']

    @classmethod
    def tearDownClass(cls):
        cls.env.cleanup()

    def test_marca_do_exemplo(self):
        marca = exemplo.marca(self.root, self.caso)
        self.assertEqual((marca['conta'], marca['versao_pacote']), ('conta-sintetica', '1'))
        self.assertEqual(marca['pacote_sha256'], exemplo.pacote()['sha256'])
        self.assertIsNone(exemplo.marca(self.root, 'alpha'))  # a real case has no mark

    def test_analise_pronta_com_achados_revisados_e_lacuna(self):
        dados, _ = carregar(self.root, self.caso, 'R001', 'r3_sintese')
        self.assertEqual([(a['id'], a['versoes'][-1]['natureza']) for a in dados['achados']],
                         [('A001', 'declaracao_documental'), ('A002', 'declaracao_documental'),
                          ('A003', 'alegacao_atribuida'), ('A004', 'pendencia')])
        self.assertEqual([(d['achado_id'], d['destino']) for d in dados['destinos']],
                         [('A001', 'incluido'), ('A002', 'incluido'), ('A003', 'incluido'), ('A004', 'pendencia')])
        briefing = (self.root / f'execucoes/{self.caso}/R001/saidas/08_briefing.md').read_text(encoding='utf-8')
        self.assertIn('## Lacunas e diligências', briefing)
        self.assertNotIn('{E00', briefing)
        self.assertTrue((self.root / f'execucoes/{self.caso}/R001/saidas/achados/indices/g1').is_dir())

    def test_sugestao_aberta_e_diligencia(self):
        sugestoes = sugestoes_quadros.listar(self.root, self.caso, {'caso': self.caso, 'quadro': 'mapa'})
        self.assertEqual(sugestoes['contagem']['abertas'], 1)
        self.assertEqual(sugestoes['sugestoes'][0]['estado'], 'aberta')
        lista = diligencias.listar(self.root, self.caso)
        self.assertEqual(lista['total'], 1)
        self.assertIn('extrato de pagamentos', json.dumps(lista['resultados'][0], ensure_ascii=False))

    def test_sem_custo_e_sem_ocr_inventado(self):
        run = self.root / f'execucoes/{self.caso}/R001'
        self.assertEqual(list((run / 'saidas').glob('api_uso_*.json')), [])
        manifesto = json.loads((self.root / f'casos/{self.caso}/manifesto.json').read_text(encoding='utf-8'))
        medicao = next(d for d in manifesto['documentos'] if 'medicao' in d['nome_recebido'])
        self.assertNotIn('ocr', medicao['extracao_pdf']['paginas_origem'].values())  # no frozen OCR in the package yet
        self.assertEqual(medicao['extracao_pdf']['paginas_ocr'], [])


if __name__ == '__main__':
    unittest.main()
