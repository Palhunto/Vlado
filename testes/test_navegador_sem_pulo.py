"""Regra: nenhum teste de navegador pula em silêncio no CI.

Em 623a620 o `test_dados_conta_navegador` falhava e o CI não acusou: ele pulava sem o Playwright do Node em
`.ferramentas/node`, que o CI não instalava. A regra tem quatro partes:

1. o decorador `auxiliar_node.requer_navegador_node` pula na máquina de quem desenvolve e FALHA com
   `VLADO_EXIGIR_PLAYWRIGHT=1` (o CI, como no portão de contraste);
2. todo módulo de teste que abre um navegador usa esse decorador (ou `VLADO_EXIGIR_PLAYWRIGHT` por conta própria);
   um teste novo que pule por outro caminho reprova aqui, antes de chegar ao CI;
3. `executar_suite.py`, com `VLADO_EXIGIR_PLAYWRIGHT=1`, reprova a execução se qualquer teste pular citando
   Playwright ou Chromium;
4. navegador do Node não vai para a suíte lenta: no CI só o job rápido instala o Playwright do Node (o lento
   instala o do Python, para o portão de contraste), e um módulo desses na lenta deixaria o job vermelho.

Sem navegador, sem rede e sem modelo.
"""
from pathlib import Path
import os
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auxiliar_node
import executar_suite

TESTES = Path(__file__).resolve().parent
# Sinais de que o módulo dirige um navegador: roteiro Node, Playwright do Node ou do Python.
SINAIS = re.compile(r"qa_\w+\.cjs|['\"]\.ferramentas['\"]|sync_playwright|from playwright|import playwright")
# A exigência tem de ser real: o decorador aplicado, ou a leitura da variável no código (não um comentário que a cite).
DECORADOR = re.compile(r"^\s*@requer_navegador_node\b", re.M)
LEITURA = re.compile(r"os\.environ\.get\(\s*['\"]VLADO_EXIGIR_PLAYWRIGHT['\"]")
# Pulo condicional que testa o navegador sem a exigência do CI (na mesma linha: skipUnless, skipIf ou skipTest).
PULO_SOLTO = re.compile(r"skip(?:Unless|If|Test)\([^\n]*(node|playwright|chromium|ferramentas)", re.I)
# Sinais do navegador do Node (o Playwright do Python, `sync_playwright`, não conta: o job lento o instala).
NAVEGADOR_NODE = re.compile(r"^\s*@requer_navegador_node\b|qa_\w+\.cjs|['\"]\.ferramentas['\"]|\bPLAYWRIGHT_NODE\b|\bnavegador_node_disponivel\b", re.M)


def do_node_na_lenta(lentos, ler):
    """Os módulos de `lentos` cujo texto (`ler(nome)`; None se o arquivo não existe) dirige o navegador do Node."""
    return sorted(nome for nome in lentos if NAVEGADOR_NODE.search(ler(nome) or ''))


def texto_do_modulo(nome):
    caminho = TESTES / f'{nome}.py'
    return caminho.read_text(encoding='utf-8') if caminho.is_file() else None


def modulos_de_navegador():
    # `test*.py` é o padrão da descoberta do unittest: um `teste_x.py` também é descoberto e não pode escapar.
    for caminho in sorted(TESTES.glob('test*.py')):
        if caminho.name == Path(__file__).name:
            continue
        texto = caminho.read_text(encoding='utf-8')
        if SINAIS.search(texto):
            yield caminho.name, texto


class RegraNoCodigoTest(unittest.TestCase):
    def test_todo_modulo_de_navegador_exige_o_navegador_no_ci(self):
        modulos = list(modulos_de_navegador())
        self.assertGreaterEqual(len(modulos), 8, 'a busca não achou os módulos de navegador conhecidos')
        sem_exigencia = [nome for nome, texto in modulos if not (DECORADOR.search(texto) or LEITURA.search(texto))]
        self.assertEqual(sem_exigencia, [], 'módulo que abre um navegador sem exigir o Playwright no CI: '
                         'use @requer_navegador_node (testes/auxiliar_node.py)')

    def test_nenhum_pulo_solto_de_node_ou_navegador(self):
        # Quem lê a variável decide sozinho quando pular (portão de contraste); quem só põe o decorador não pula por fora.
        soltos = [nome for nome, texto in modulos_de_navegador()
                  if PULO_SOLTO.search(texto) and not LEITURA.search(texto)]
        self.assertEqual(soltos, [], 'use @requer_navegador_node em vez de skipUnless de Node/Playwright')

    def test_nenhum_navegador_do_node_na_suite_lenta(self):
        lentos = executar_suite.modulos_lentos()
        self.assertTrue(lentos, 'suite_lenta.txt não foi lida')
        self.assertEqual(do_node_na_lenta(lentos, texto_do_modulo), [], 'o job "Suíte lenta" do CI não instala o '
                         'Playwright do Node (só o rápido instala): deixe o módulo na suíte rápida')


class PadroesDaRegraTest(unittest.TestCase):
    """A marca e o pulo da regra pegam o que devem e só isso."""

    def test_a_exigencia_e_o_decorador_ou_a_leitura_real_da_variavel(self):
        def vale(texto):
            return bool(DECORADOR.search(texto) or LEITURA.search(texto))
        self.assertTrue(vale('@requer_navegador_node\nclass A: pass'))
        self.assertTrue(vale("EXIGIR = os.environ.get('VLADO_EXIGIR_PLAYWRIGHT') == '1'"))
        # Citar a variável ou o decorador num comentário, num texto ou numa linha de código qualquer não vale.
        self.assertFalse(vale('# usa VLADO_EXIGIR_PLAYWRIGHT no CI'))
        self.assertFalse(vale('# @requer_navegador_node\nclass A: pass'))
        self.assertFalse(vale('"""Com VLADO_EXIGIR_PLAYWRIGHT=1 falha."""'))
        self.assertFalse(vale('x = requer_navegador_node_antigo'))

    def test_o_pulo_solto_pega_skipunless_skipif_e_skiptest(self):
        for linha in ("@unittest.skipUnless(shutil.which('node'), 'sem node')",
                      "@unittest.skipIf(not PLAYWRIGHT.is_dir(), 'sem playwright')",
                      "            self.skipTest('Chromium não instalado')",
                      "        self.skipTest('sem Node')"):
            self.assertTrue(PULO_SOLTO.search(linha), linha)
        for linha in ("self.skipTest('sem linha de base')", "@unittest.skipUnless(find_spec('pypdf'), 'extrator')"):
            self.assertFalse(PULO_SOLTO.search(linha), linha)


    def test_o_navegador_do_node_na_lenta_e_apontado_e_o_do_python_nao(self):
        textos = {'com_decorador': '@requer_navegador_node\nclass A: pass', 'com_roteiro': "subprocess.run(['node', 'qa_x.cjs'])",
                  'com_a_pasta': "RAIZ / '.ferramentas' / 'node'", 'do_python': 'from playwright.sync_api import sync_playwright',
                  'sem_navegador': '# fala de navegador sem abrir nenhum'}
        self.assertEqual(do_node_na_lenta({*textos, 'sem_arquivo'}, textos.get), ['com_a_pasta', 'com_decorador', 'com_roteiro'])


class DecoradorTest(unittest.TestCase):
    """O comportamento do decorador, com a disponibilidade simulada (não depende do navegador desta máquina)."""

    def aplicar(self, disponivel, exigir):
        ambiente = {'VLADO_EXIGIR_PLAYWRIGHT': '1'} if exigir else {}
        with patch.dict(os.environ, ambiente):
            if not exigir:
                os.environ.pop('VLADO_EXIGIR_PLAYWRIGHT', None)
            decorador = auxiliar_node._pular_ou_exigir(disponivel, 'sem navegador', 'VLADO_EXIGIR_PLAYWRIGHT')

        class Alvo(unittest.TestCase):
            def test_x(self):
                pass
        return decorador(Alvo)

    def executar(self, classe):
        resultado = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(classe).run(resultado)
        return resultado

    def test_disponivel_roda_o_teste(self):
        resultado = self.executar(self.aplicar(True, exigir=True))
        self.assertEqual((resultado.testsRun, len(resultado.skipped), len(resultado.errors)), (1, 0, 0))

    def test_indisponivel_pula_fora_do_ci(self):
        resultado = self.executar(self.aplicar(False, exigir=False))
        self.assertEqual((len(resultado.skipped), len(resultado.errors), len(resultado.failures)), (1, 0, 0))

    def test_indisponivel_falha_no_ci(self):
        resultado = self.executar(self.aplicar(False, exigir=True))
        self.assertEqual(len(resultado.skipped), 0)
        self.assertEqual(len(resultado.errors) + len(resultado.failures), 1)
        mensagem = (resultado.errors + resultado.failures)[0][1]
        self.assertIn('VLADO_EXIGIR_PLAYWRIGHT=1', mensagem)

    def test_decorador_dos_testes_de_navegador_usa_o_caminho_do_cjs(self):
        # O .cjs faz `require` deste mesmo caminho: se divergirem, o teste roda e o roteiro quebra.
        cjs = (TESTES / 'qa_dados_conta.cjs').read_text(encoding='utf-8')
        self.assertIn("'.ferramentas', 'node', 'node_modules', 'playwright'", cjs)
        self.assertEqual(auxiliar_node.PLAYWRIGHT_NODE.parts[-4:], ('.ferramentas', 'node', 'node_modules', 'playwright')[-4:])


class RedeDeSegurancaTest(unittest.TestCase):
    def um_pulado(self, motivo):
        class Alvo(unittest.TestCase):
            def test_x(self):
                pass
        return Alvo('test_x'), motivo

    def test_pulo_por_falta_de_navegador_e_apontado(self):
        pulados = [self.um_pulado('precisa do Node e do Playwright em .ferramentas/node'),
                   self.um_pulado('Chromium não instalado'),
                   self.um_pulado('sem linha de base'),
                   self.um_pulado('Tesseract ausente')]
        apontados = executar_suite.pulos_de_navegador(pulados)
        self.assertEqual([motivo for _, motivo in apontados],
                         ['precisa do Node e do Playwright em .ferramentas/node', 'Chromium não instalado'])


if __name__ == '__main__':
    unittest.main()
