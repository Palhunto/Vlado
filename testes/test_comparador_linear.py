"""comparador.marcas sem o laço quadrático: o texto de um briefing inteiro (300 mil caracteres) levava 24 s.

Cada data e cada valor percorria a lista inteira dos trechos já tomados por uma data. Agora uma busca binária responde,
porque os trechos tomados nunca se sobrepõem. O resultado tem de ser o mesmo de antes, marca por marca. ``marcas_antes``,
abaixo, é o algoritmo antigo copiado, só com a contagem do que ele recusou por sobreposição. Os textos sintéticos
misturam datas, datas parciais, números de ato e valores colados uns nos outros, para passar por esse caminho em todas as
passadas. Sem modelo e sem rede.
"""
from collections import Counter
from datetime import date
from pathlib import Path
import random
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import comparador
from comparador import DATAS, DATAS_PARCIAIS, NUMERO_DE_ATO, PARCIAL_NUMERICA, UNIDADES, VALOR, _data, _numero
from linha_tempo import data_parcial
import re


def marcas_antes(text, recusadas=None):
    """comparador.marcas até 5a1b178, cada trecho conferido contra todos os tomados. ``recusadas`` conta, por passada,
    os casamentos recusados por se sobreporem a um trecho tomado."""
    recusadas = Counter() if recusadas is None else recusadas

    def _livre(taken, start, end, passada):
        livre = not any(start < r.stop and r.start < end for r in taken)
        recusadas[passada] += not livre
        return livre

    found, taken = [], []
    for indice, (pattern, parts) in enumerate(DATAS):
        for m in pattern.finditer(text):
            if not _livre(taken, m.start(), m.end(), f'data {indice}'):
                continue
            year, month, day = (int(x) for x in parts(m))
            try:
                value, valid = date(year, month, day).isoformat(), True
            except ValueError:
                value, valid = None, False
            _data(found, m, value, 'dia', valid)
            taken.append(range(m.start(), m.end()))
    for indice, (pattern, parts) in enumerate(DATAS_PARCIAIS):
        for m in pattern.finditer(text):
            if not _livre(taken, m.start(), m.end(), f'parcial {indice}'):
                continue
            if pattern is PARCIAL_NUMERICA and NUMERO_DE_ATO.search(text[max(0, m.start() - 40):m.start()]):
                taken.append(range(m.start(), m.end()))
                continue
            year, month = parts(m)
            value = f'{int(year):04d}-{int(month):02d}'
            try:
                precision, valid = data_parcial(value), True
            except ValueError:
                precision, valid = None, False
            _data(found, m, value, precision, valid)
            taken.append(range(m.start(), m.end()))
    for m in VALOR.finditer(text):
        if not _livre(taken, m.start('num'), m.end('num'), 'valor'):
            continue
        number = _numero(m['num'])
        unit, dimension = UNIDADES[re.sub(r'\s+', ' ', m['unidade']).casefold()] if m['unidade'] else (None, None)
        if m['pct']:
            kind, unit, dimension, normal = 'percentual', '%', 'percentual', number + '%'
        elif m['moeda']:
            kind, dimension = 'valor_monetario', 'moeda'
            normal = f'{m["moeda"]} {number}' + (' ' + unit if unit else '')
            unit = m['moeda'] + (' ' + unit if unit else '')
        else:
            kind, normal = 'numero', number + (' ' + unit if unit else '')
        found.append({'tipo': kind, 'bruto': m[0].strip(), 'posicao': m.start('moeda' if m['moeda'] else 'num'),
                      'fim': m.end(), 'normalizado': normal, 'valor': number, 'unidade': unit, 'dimensao': dimension})
    return sorted(found, key=lambda x: x['posicao'])


# Pedaços que, colados, se sobrepõem entre as passadas: a data por extenso sobre a ISO ("1º de abril de 2024-05-06"), a
# parcial numérica sobre a ISO ("5/2024-05-06"), a parcial por extenso dentro da data por extenso, números dentro de datas,
# números de ato antes de MM/AAAA, datas inválidas e grudadas sem espaço.
PECAS = ['12/03/2024', '1/2/2024', '31/02/2024', '29.02.2024', '12.03/2024', '2024-05-06', '2024-13-45', '1º de abril de',
         '1 de abril de 2025', '31 de junho de 2023', 'março de 2024', 'Marco de 2024', 'abril de', '03/2024', '5/2024',
         '13/2024', '00/2024', '7/2023', 'ofício', 'Ofício Circular nº', 'Lei', 'nº', 'n.', 'no', 'Portaria', 'Pago no',
         'R$ 1.234,56', 'R$', 'US$ 10', '€5', '12,5%', '12,5 %', '30 kg', '30kg', '4.500', '8,75 milhões', '1.234.567,89',
         '12.5', '10 metros quadrados', '2 m²', '7 t', '3 ha', 'de', 'em', 'pagou', 'contrato', '2024', '2025', '12', '03',
         '05-06', '-05-06', '/', '-', '.', ',', '%', 'kg', 'mil', 'x']
SEPARADORES = [' ', ' ', ' ', ' ', '', '', '\n', '  ', '/', '.', '-', ', ']
DENSO = ('Em 12/03/2024 o ofício 7/2023 pagou R$ 1.234,56 (12,5%) por 30 kg; em março de 2024, 03/2024, '
         'mais 2024-05-06 e 1º de abril de 2025 com 4.500 itens e 8,75 milhões. ')


def sintetico(semente, pecas=(1, 120)):
    sorteio = random.Random(semente)
    return ''.join(sorteio.choice(PECAS) + sorteio.choice(SEPARADORES) for _ in range(sorteio.randint(*pecas)))


class MesmasMarcasDeAntesTest(unittest.TestCase):
    def test_os_textos_sinteticos_dao_as_mesmas_marcas_e_passam_por_toda_recusa(self):
        recusadas = Counter()
        for semente in range(600):
            texto = sintetico(semente)
            esperado = marcas_antes(texto, recusadas)
            with self.subTest(semente=semente):
                self.assertEqual(comparador.marcas(texto), esperado, texto)
        # The first pass has nothing taken before it; every later pass met a stretch taken by an earlier one.
        for passada in ('data 1', 'data 2', 'parcial 0', 'parcial 1', 'valor'):
            self.assertGreater(recusadas[passada], 0, passada)

    def test_os_casos_de_sobreposicao_escritos_a_mao(self):
        for texto in ('1º de abril de 2024-05-06', '5/2024-05-06', '12/03/2024-05-06', '12.03/2024', '1 de abril de 2025',
                      'Ofício Circular nº 7/2023 de 12/03/2024', 'Pago no 03/2024 e Lei nº 8/1993', '31/02/2024 13/2024',
                      'abril de 2024abril de 2025', '2024-05-062024-05-06', 'R$ 1.234,56 12,5% 30kg 8,75 milhões', '',
                      'Em 3 de março de 2022 pagou R$ 1.234,56 (12,5%) no contrato R001; 10 itens.'):
            with self.subTest(texto=texto):
                self.assertEqual(comparador.marcas(texto), marcas_antes(texto))

    def test_um_texto_longo_e_denso_da_as_mesmas_marcas(self):
        texto = ' '.join(sintetico(semente, (200, 200)) for semente in range(1000, 1020)) + DENSO * 40
        self.assertGreater(len(texto), 20000)
        self.assertEqual(comparador.marcas(texto), marcas_antes(texto))


class TrechosTomadosTest(unittest.TestCase):
    """_livre e _juntar contra a conferência antiga, trecho por trecho. Nas bordas, um trecho que acaba onde o outro
    começa não se sobrepõe a ele. Os padrões de hoje nunca chegam a colar dois trechos (toda data termina em \\b depois
    de um dígito), e o teste segura a regra para quando mudarem."""

    def test_livre_e_juntar_respondem_como_a_conferencia_antiga_ate_nas_bordas(self):
        sorteio = random.Random(7)
        for _ in range(300):
            inicios, fins, tomados = [], [], []
            for _passada in range(sorteio.randint(1, 5)):
                novos, posicao = [], 0
                while posicao < 200:  # like finditer: in order, never overlapping one another, sometimes touching
                    inicio = posicao + sorteio.randint(0, 6)
                    fim = posicao = inicio + sorteio.randint(1, 8)
                    livre = not any(inicio < b and a < fim for a, b in tomados + novos)
                    self.assertEqual(comparador._livre(inicios, fins, inicio, fim), livre, (inicio, fim))
                    if livre:
                        novos.append((inicio, fim))
                comparador._juntar(inicios, fins, novos)
                tomados += novos
                self.assertEqual(list(zip(inicios, fins)), sorted(tomados))
            for a, b in tomados:
                for inicio, fim in ((b, b + 3), (a - 3, a), (a - 1, a + 1), (b - 1, b + 1), (a, b), (a - 2, b + 2)):
                    livre = not any(inicio < y and x < fim for x, y in tomados)
                    self.assertEqual(comparador._livre(inicios, fins, inicio, fim), livre, (inicio, fim))


class TempoLinearTest(unittest.TestCase):
    def test_trezentos_mil_caracteres_em_poucos_segundos(self):
        texto = (DENSO * (300000 // len(DENSO) + 1))[:300000]
        inicio = time.process_time()  # the process's own time: a busy machine does not count against it
        achadas = comparador.marcas(texto)
        segundos = time.process_time() - inicio
        self.assertGreater(len(achadas), 15000)
        self.assertLess(segundos, 6, f'{segundos:.1f} s')  # before: about 24 s, growing with the square of the size


if __name__ == '__main__':
    unittest.main()
