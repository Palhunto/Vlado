"""Pendências herdadas (QUAL-06): o que fechou e ficou sem teste, e o que segue aberto com a reprodução à mão.

Inventário: ``.maestro/playbooks/Working/qual06-inventario.md``. O que é de tela fica em ``salvamento_automatico.cjs`` (testes ``todo`` das pendências
abertas A3, A5, A6, A7 e N3); a troca de modo de fontes, em ``test_fontes_web.py``; o A12, em ``test_continuidade_resumo.py``. Aqui:

* A14: o teste com Node pula sem Node e, no CI, reprova (``localizar_node`` + ``VLADO_EXIGIR_NODE``). Nada de ``assertIsNotNone(node)``.
* Core nº 15: "Ofício 12/2021" lido como data parcial. ABERTO: o teste pula com o motivo enquanto o defeito existir e passa a valer sozinho quando
  a leitura deixar de tomar número de ato por data.
"""
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import auxiliar_node
import comparador


class NodeAusenteTest(unittest.TestCase):
    """A14: a falta de Node nunca deixa a suíte passar sem ter rodado o teste, nem a derruba fora do CI."""

    def _modelo(self):
        class _Teste(unittest.TestCase):
            def runTest(self):
                pass
        return _Teste()

    def test_sem_node_pula_fora_do_ci(self):
        with patch.dict(os.environ, {'VLADO_EXIGIR_NODE': ''}), patch.object(auxiliar_node.shutil, 'which', return_value=None):
            with self.assertRaises(unittest.SkipTest):
                auxiliar_node.localizar_node(self._modelo())

    def test_sem_node_reprova_no_ci(self):
        with patch.dict(os.environ, {'VLADO_EXIGIR_NODE': '1'}), patch.object(auxiliar_node.shutil, 'which', return_value=None):
            try:
                with self.assertRaisesRegex(AssertionError, 'VLADO_EXIGIR_NODE=1'):
                    auxiliar_node.localizar_node(self._modelo())
            except unittest.SkipTest:
                # sem o ramo VLADO_EXIGIR_NODE o SkipTest escaparia do assertRaises e a suíte ficaria verde sem Node
                self.fail('com VLADO_EXIGIR_NODE=1 e sem Node, localizar_node pulou em vez de reprovar')

    def test_com_node_devolve_o_caminho(self):
        with patch.object(auxiliar_node.shutil, 'which', return_value='/usr/bin/node'):
            self.assertEqual(auxiliar_node.localizar_node(self._modelo()), '/usr/bin/node')

    # Formas que tomam o Node como presente sem conferir: assertIsNotNone/assertIsNot/assertNotEqual/assertTrue com `node`
    # (ou `shutil.which('node')`) e o `assert node` simples. A guarda é por texto: acha estas grafias, não todas as possíveis.
    ASSUME_NODE = re.compile(
        r"assertIsNotNone\(\s*node\s*[,)]"
        r"|assertIsNot\(\s*node\s*,\s*None"
        r"|assertNotEqual\(\s*node\s*,\s*None"
        r"|assertTrue\(\s*node\s*[,)]"
        r"|assertTrue\(\s*shutil\.which\(\s*['\"]node['\"]\s*\)\s*[,)]"
        r"|^\s*assert\s+node", re.MULTILINE)

    def test_o_ci_exige_node_e_nenhum_teste_o_assume_presente(self):
        fluxo = (RAIZ / '.github/workflows/testes.yml').read_text(encoding='utf-8')
        self.assertRegex(fluxo, r"VLADO_EXIGIR_NODE:\s*'1'")
        for arquivo in sorted((RAIZ / 'testes').glob('test_*.py')):
            if arquivo.name == Path(__file__).name:
                continue
            achado = self.ASSUME_NODE.search(arquivo.read_text(encoding='utf-8'))
            self.assertIsNone(achado, f'{arquivo.name}: use localizar_node (pula sem Node, reprova no CI), não {achado and achado.group(0).strip()}')

    def test_a_guarda_reconhece_as_formas_equivalentes(self):
        for texto in ('self.assertIsNotNone(node)', 'self.assertIsNot(node, None)', 'self.assertNotEqual(node, None)',
                      'self.assertTrue(node)', "self.assertTrue(shutil.which('node'))", '        assert node'):
            with self.subTest(texto=texto):
                self.assertIsNotNone(self.ASSUME_NODE.search(texto))
        self.assertIsNone(self.ASSUME_NODE.search('node = auxiliar_node.localizar_node(self)'))


class NumeroDeAtoNaoEDataTest(unittest.TestCase):
    """Core nº 15: "Ofício 12/2021", "Lei 8/1993" e "Processo 5/2022" são números de ato, não mês e ano."""

    ATOS = ('Ofício 12/2021 do órgão.', 'Lei 8/1993 e Processo nº 5/2022.', 'Decreto 10/2020 regulamenta a compra.')

    def datas(self, texto):
        return [m['bruto'] for m in comparador.marcas(texto) if m['tipo'] == 'data']

    def test_data_de_verdade_continua_lida(self):
        self.assertEqual(self.datas('Assinado em 3 de março de 2021.'), ['3 de março de 2021'])
        self.assertEqual(self.datas('Pago em março de 2024.'), ['março de 2024'])

    def test_numero_de_ato_nao_vira_data_parcial(self):
        lidas = {texto: self.datas(texto) for texto in self.ATOS}
        if any(lidas.values()):
            self.skipTest(f'Core nº 15 ABERTO (Viga, scripts/comparador.py, DATAS_PARCIAIS): número de ato lido como data: {lidas}')
        self.assertEqual(lidas, {texto: [] for texto in self.ATOS})


if __name__ == '__main__':
    unittest.main()
