"""Registro de consultas enxuto (lancamento/consultas-enxutas, Maestro 03/12): a busca grava a cobertura do corpus por
referência ao manifesto do índice, e não inteira em cada registro; quem recebe o resultado continua com a cobertura
inteira; as duas formas de registro se leem. Só fixtures sintéticas."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from comum import ler_json  # noqa: E402
import indice_sqlite  # noqa: E402
from indice_sqlite import cobertura, cobertura_do_registro, pesquisar  # noqa: E402
import test_indice_sqlite as base  # noqa: E402


def _pdf_paginas(destino, paginas):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    pdf = canvas.Canvas(str(destino), pagesize=A4, invariant=1)
    for texto in paginas:
        pdf.setFont('Helvetica', 12)
        pdf.drawString(50, 780, texto)
        pdf.showPage()
    pdf.save()


class ConsultasEnxutasTest(unittest.TestCase):
    caso, rodada = base.IndiceTest.caso, base.IndiceTest.rodada

    def setUp(self):
        base.IndiceTest.setUp(self)
        indice_sqlite._COBERTURAS_DOS_INDICES.clear()

    def manifesto(self, run):
        return ler_json(run / 'indice/v1/manifesto.json')

    def log(self, run, resposta):
        return json.loads((run / resposta['arquivo_log']).read_text(encoding='utf-8'))

    def test_busca_grava_a_cobertura_por_referencia_e_devolve_inteira(self):
        self.caso()
        run = self.rodada()
        resposta = pesquisar(self.root, 'alpha', 'R001', 'acao')
        guardada = self.manifesto(run)['cobertura']
        self.assertEqual(resposta['cobertura'], guardada, 'quem recebe o resultado continua com a cobertura inteira')
        self.assertNotIn('cobertura_no_indice', resposta)
        registro = self.log(run, resposta)
        self.assertNotIn('cobertura', registro)
        self.assertEqual(registro['cobertura_no_indice'], {
            'arquivo': 'indice/v1/manifesto.json', 'sha256': indice_sqlite._hash_da_cobertura(guardada),
            'documentos_pesquisaveis': 1, 'total_documentos': 1})
        self.assertEqual({k: v for k, v in registro.items() if k != 'cobertura_no_indice'},
                         {k: v for k, v in resposta.items() if k != 'cobertura'})
        self.assertEqual(list(registro), ['cobertura_no_indice' if k == 'cobertura' else k for k in resposta])
        self.assertEqual(cobertura_do_registro(run, registro), resposta['cobertura'])

    def test_busca_com_erro_de_consulta_tambem(self):
        self.caso()
        run = self.rodada()
        resposta = pesquisar(self.root, 'alpha', 'R001', 'NEAR(', modo='fts')
        self.assertEqual(resposta['estado'], 'erro_consulta')
        registro = self.log(run, resposta)
        self.assertNotIn('cobertura', registro)
        self.assertEqual(cobertura_do_registro(run, registro), resposta['cobertura'])

    def test_registro_antigo_com_a_cobertura_inteira_continua_legivel(self):
        self.caso()
        run = self.rodada()
        resposta = pesquisar(self.root, 'alpha', 'R001', 'acao')
        antigo = dict(resposta)  # a forma de antes: a cobertura inteira no registro
        self.assertEqual(cobertura_do_registro(run, antigo), resposta['cobertura'])
        leitura = indice_sqlite.ler_passagem(self.root, 'alpha', 'R001', resposta['resultados'][0]['referencia'])
        self.assertIsNone(cobertura_do_registro(run, self.log(run, leitura)))

    def test_indice_de_versao_antiga_grava_a_cobertura_inteira(self):
        """Cobertura do manifesto diferente da que a busca devolve (um índice construído por versão antiga do
        código): o registro fica como antes, com a cobertura inteira."""
        self.caso()
        run = self.rodada()
        caminho = run / 'indice/v1/manifesto.json'
        manifesto = ler_json(caminho)
        for documento in manifesto['cobertura']['documentos']:
            documento.pop('pesquisavel')
        caminho.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding='utf-8')
        resposta = pesquisar(self.root, 'alpha', 'R001', 'acao')
        registro = self.log(run, resposta)
        self.assertNotIn('cobertura_no_indice', registro)
        self.assertEqual(registro, resposta)

    def test_manifesto_alterado_depois_da_busca_e_recusado_na_leitura(self):
        self.caso()
        run = self.rodada()
        registro = self.log(run, pesquisar(self.root, 'alpha', 'R001', 'acao'))
        caminho = run / 'indice/v1/manifesto.json'
        manifesto = ler_json(caminho)
        manifesto['cobertura']['total_documentos'] = 2
        caminho.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'diverge do manifesto'):
            cobertura_do_registro(run, registro)
        # A busca seguinte não usa o manifesto trocado como referência: a cobertura vai inteira no registro dela.
        resposta = pesquisar(self.root, 'alpha', 'R001', 'acao')
        self.assertEqual(self.log(run, resposta), resposta)
        caminho.unlink()
        with self.assertRaisesRegex(ValueError, 'não está na rodada'):
            cobertura_do_registro(run, registro)
        for arquivo in ('../../x/manifesto.json', 'indice/v1/../../registro.json', 'saidas/manifesto.json', None):
            with self.subTest(arquivo=arquivo), self.assertRaisesRegex(ValueError, 'Referência de cobertura inválida'):
                cobertura_do_registro(run, {'cobertura_no_indice': {**registro['cobertura_no_indice'], 'arquivo': arquivo}})

    def test_a_acao_cobertura_continua_gravando_a_cobertura_inteira(self):
        self.caso()
        run = self.rodada()
        resposta = cobertura(self.root, 'alpha', 'R001')
        registro = self.log(run, resposta)
        self.assertEqual(registro, resposta)
        self.assertIn('documentos', registro['cobertura'])

    def test_o_teto_do_registro_cabe_muito_mais_buscas(self):
        """Um PDF de 400 páginas: a cobertura gravada em cada busca passaria de 1 MB em 40 buscas; por referência,
        as 40 cabem num teto de 1 MB, e cada registro fica pequeno."""
        pdf = self.root / 'gama.pdf'
        _pdf_paginas(pdf, [f'Pagina {n} do processo sintetico gama.' for n in range(1, 401)])
        base.criar_caso(self.root, 'gama', 'Caso sintetico gama', [pdf], 'sinteticos')
        run = self.rodada('gama')
        guardada = self.manifesto(run)['cobertura']
        self.assertGreater(40 * len(json.dumps(guardada, ensure_ascii=False, indent=2)), 1 << 20)
        with patch.dict(os.environ, {'VLADO_CONSULTAS_MAX_MB': '1'}):
            respostas = [pesquisar(self.root, 'gama', 'R001', 'processo sintetico') for _ in range(40)]
        for resposta in respostas:
            self.assertEqual(resposta['retornados'], 10)
            self.assertLess((run / resposta['arquivo_log']).stat().st_size, 16 * 1024)
        self.assertEqual(cobertura_do_registro(run, self.log(run, respostas[-1])), guardada)


if __name__ == '__main__':
    unittest.main()
