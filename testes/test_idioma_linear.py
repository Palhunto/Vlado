"""O detector de idioma em tempo linear: um colchete ou uma aspa de abrir sem fecho levava tempo quadrático.

B1 da Lince em 8f3c7c87: cada «[» sem «]» na linha fazia a expressão das marcas varrer até o fim da linha, e cada «“» sem
«”», até o fim do texto. A conferência do idioma roda em toda síntese da Mesa, com a pergunta em português também, e o re
não solta o GIL: 200 mil colchetes, o teto da entrega, deixavam o processo inteiro parado por cerca de 4 minutos. Agora o
miolo de uma aspa ou de uma marca não atravessa outro sinal de abrir do mesmo tipo. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import idioma

TETO_DA_ENTREGA = 200000  # fluxo_codex.texto
# Opening signs without their closing ones, alone or with a word after them, and the other shapes the check takes out.
FORMAS = {
    'colchete': '[', 'aspa curva': '“', 'aspa angular': '«', 'marca sem fecho': '[A001 ', 'aspa curva e termo': '“termo ',
    'aspa angular e termo': '«termo ', 'aspa reta': '"', 'linha citada': '> x\n', 'sinais misturados': '[“«',
    # The single quotes (R1 of the Lince): the straight one is also the English apostrophe.
    'aspa simples': "'", 'aspa simples curva': '‘', 'aspa simples e termo': "'termo ", 'aspa simples curva e termo': '‘termo ',
    'apóstrofo': "company's ", 'apóstrofo curvo': 'company’s ', 'simples misturadas': "'‘[",
    # What English writes with a word of the Portuguese list, out before looking for Portuguese in sight (R1 of the
    # Lince on a2eefeaf): a long run without "@" or dot, hyphens, dots, at signs and the abbreviations without a number.
    'palavra longa': 'a', 'hífens': 'a-', 'pontos': 'a.', 'ponto e espaço': 'a. ', 'arrobas': 'a@', 'para.': 'para. ',
    'per': 'per ',
}


def repetida(unidade, tamanho):
    return (unidade * (tamanho // len(unidade) + 1))[:tamanho]


class TempoLinearTest(unittest.TestCase):
    tamanho = TETO_DA_ENTREGA

    def test_sinal_de_abrir_sem_fecho_no_teto_da_entrega_leva_poucos_segundos(self):
        textos = {nome: repetida(unidade, self.tamanho) for nome, unidade in FORMAS.items()}
        textos['colchetes aninhados'] = '[' * (self.tamanho // 2) + ']' * (self.tamanho // 2)
        for nome, texto in textos.items():
            with self.subTest(nome):
                inicio = time.process_time()  # the process's own time: a busy machine does not count against it
                idioma.conferir_resposta(texto, 'en')  # the briefing of a question in English: two passes
                idioma.da_pergunta(texto)
                idioma.portugues_a_vista(texto)  # da_pergunta looks only when English wins
                segundos = time.process_time() - inicio
                # Before: 0.9 s with 10,000 "[", 3.3 s with 20,000, growing with the square of the size.
                self.assertLess(segundos, 2, f'{nome}: {segundos:.1f} s')


class SinalSemFechoTest(unittest.TestCase):

    def test_o_sinal_sem_fecho_nao_engole_o_texto_e_a_citacao_seguinte_sai(self):
        self.assertEqual(idioma.sem_citacao('[ the [A001@v1] report').split(), ['[', 'the', 'report'])
        self.assertEqual(idioma.sem_citacao('“ the “quoted” report').split(), ['“', 'the', 'report'])
        self.assertEqual(idioma.sem_citacao('« the «citado» report').split(), ['«', 'the', 'report'])
        # Closed ones come out as before, links and abbreviations too.
        self.assertEqual(idioma.sem_citacao('the [fonte:abc] "x" “y” «z» www.exemplo.invalid e.g. report').split(),
                         ['the', 'report'])


if __name__ == '__main__':
    unittest.main()
