"""O teto de 200 caracteres no miolo de ``[fonte:...]`` nas seis expressões que leem o briefing (Coruja, 12/12).

Sem o teto, uma linha só com ``[fonte:`` repetido, sem fechar, custava o quadrado do comprimento numa busca só, e a Mesa
inteira parava: 10,9 s com 100 mil caracteres e 171,6 s com 400 mil. Cada expressão tem um teste com a linha hostil
abaixo de 1 s. Outro teste compara a expressão nova com a antiga em linhas sorteadas: elas acham as mesmas marcas,
desde que o miolo tenha até 200 caracteres (uma referência é um sha256 de 64). Acima disso, a marca deixa de ser
marca, como a tela já a lê (interface/leitura.js). Sem rede, sem modelo e sem arquivos.
"""
import random
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import codex_apuracao  # noqa: E402
import conferencia_briefing  # noqa: E402
import fidelidade  # noqa: E402
import fluxo_codex  # noqa: E402
import travas_conversa  # noqa: E402

ANTIGA = re.compile(r'\[fonte:([^\]\n]+)\]')
ANTIGA_FIDELIDADE = re.compile(r'\[fonte:([^\]\n]*)\]')  # a da fidelidade aceitava o miolo vazio
HOSTIL = '[fonte:' * 57_143  # cerca de 400 mil caracteres, nenhuma marca fechada
REFERENCIA = 'a1b2c3d4' * 8  # um sha256: 64 caracteres hex


class MarcaFonteTetoTest(unittest.TestCase):
    def rapida(self, expressao):
        inicio = time.monotonic()
        self.assertEqual(expressao.findall(HOSTIL), [])
        self.assertEqual(expressao.findall('Texto. ' + HOSTIL + f'\nE a fonte: [fonte:{REFERENCIA}].\n'), [REFERENCIA])
        self.assertLess(time.monotonic() - inicio, 1)

    def test_fluxo_codex_na_sintese_e_na_lista_fora_do_briefing(self):  # fluxo_codex: as duas buscas da síntese
        self.rapida(fluxo_codex._RE_FONTE)

    def test_codex_apuracao_no_fim_da_conversa(self):  # as referências sem leitura registrada, no fim
        self.rapida(codex_apuracao._RE_FONTE)

    def test_conferencia_briefing(self):
        self.rapida(conferencia_briefing._RE_FONTE)

    def test_travas_conversa_camada_e(self):
        self.rapida(travas_conversa.PADRAO_FONTE)

    def test_fidelidade(self):
        self.rapida(fidelidade._RE_FONTE)

    def test_a_nova_acha_as_mesmas_marcas_que_a_antiga_ate_200_caracteres(self):
        pedacos = ['[fonte:', ']', '\n', ' ', 'a', REFERENCIA, 'texto ', '[', '[fonte:]', '[fonte:x]', 'é', '\t', ':']
        sorteio = random.Random(20261212)
        linhas = []
        while len(linhas) < 20_000:  # linhas de até 208 caracteres: nenhum miolo passa de 200 (acima disso, o teste seguinte)
            linha = ''.join(sorteio.choice(pedacos) for _ in range(sorteio.randint(1, 12)))
            if len(linha) <= 208:
                linhas.append(linha)
        linhas += [f'[fonte:{"x" * 200}]', f'[fonte:{REFERENCIA}] e [fonte:{REFERENCIA[:16]}]', '[fonte:[fonte:a]']
        achadas = 0
        for nova, antiga in ((fluxo_codex._RE_FONTE, ANTIGA), (codex_apuracao._RE_FONTE, ANTIGA),
                             (conferencia_briefing._RE_FONTE, ANTIGA), (travas_conversa.PADRAO_FONTE, ANTIGA),
                             (fidelidade._RE_FONTE, ANTIGA_FIDELIDADE)):
            for linha in linhas:
                esperado = antiga.findall(linha)
                achadas += len(esperado)
                self.assertEqual(nova.findall(linha), esperado, repr(linha))
        self.assertGreater(achadas, 10_000)

    def test_acima_de_200_caracteres_nao_e_marca(self):
        """O limite, igual em todas e igual ao da tela: 200 caracteres é marca; 201 não é."""
        for expressao in (fluxo_codex._RE_FONTE, codex_apuracao._RE_FONTE, conferencia_briefing._RE_FONTE,
                          travas_conversa.PADRAO_FONTE, fidelidade._RE_FONTE):
            with self.subTest(expressao=expressao.pattern):
                self.assertEqual(expressao.findall(f'[fonte:{"x" * 200}]'), ['x' * 200])
                self.assertEqual(expressao.findall(f'[fonte:{"x" * 201}]'), [])


if __name__ == '__main__':
    unittest.main()
