"""Número de documento não é data (Core nº 15, QUAL-06): "Ofício 12/2021" e "Lei 8/1993" não são mês e ano.

``comparador.marcas`` lia todo NÚMERO/ANO como data parcial AAAA-MM. Agora o MM/AAAA só vale como data quando o que vem
antes dele não o apresenta como número de um ato (tipo de ato, "nº", "número"). Data continua data, com ou sem a palavra
"contrato" por perto. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import comparador


def lidas(texto):
    return [(m['tipo'], m['bruto'], m.get('normalizado')) for m in comparador.marcas(texto)]


class NumeroDeAtoNaoEDataTest(unittest.TestCase):
    def test_os_casos_do_inventario_da_sonda_nao_viram_data(self):
        for texto in ('Ofício 12/2021 do órgão.', 'Lei 8/1993 e Processo nº 5/2022.', 'Decreto 10/2020 regulamenta a compra.'):
            with self.subTest(texto=texto):
                self.assertEqual(lidas(texto), [])

    def test_variantes_de_escrita_do_numero_do_ato(self):
        for texto in ('Ofício Circular nº 7/2021', 'Lei Municipal 12/2019', 'Lei nº 8/1993', 'Ofício n.º 4/2020', 'Portaria no 3/2022',
                      'PORTARIA 15/2023', 'Resolução número 9/2021', 'Contrato 03/2024', 'Edital nº 1/2022', 'Pregão 7/2023',
                      'Medida Provisória 2/2020', 'Processo administrativo 5/2022', 'conforme n° 11/2020', 'Proc. 5/2022'):
            with self.subTest(texto=texto):
                self.assertEqual([x for x in lidas(texto) if x[0] in ('data', 'data_invalida')], [], texto)

    def test_no_sozinho_nao_e_n_o_mas_depois_do_tipo_de_ato_e(self):
        # Sozinho só valem "nº", "n°", "n.º", "n.o", "n." e "número"; depois do tipo de ato, "no" é o número digitado sem o símbolo.
        for texto in ('Conforme nº 03/2024.', 'Conforme n° 03/2024.', 'Conforme n.º 03/2024.', 'Conforme n.o 03/2024.',
                      'Conforme n. 03/2024.', 'Conforme número 03/2024.', 'Portaria no 3/2022.', 'Lei no 8/1993.'):
            with self.subTest(texto=texto):
                self.assertEqual([x for x in lidas(texto) if x[0] == 'data'], [], texto)
        self.assertEqual([x[1] for x in lidas('Pago no 03/2024.') if x[0] == 'data'], ['03/2024'])
        self.assertEqual([x[1] for x in lidas('Fica no 03/2024 a prestação de contas.') if x[0] == 'data'], ['03/2024'])

    def test_o_numero_do_ato_tambem_nao_vira_dois_valores_soltos(self):
        self.assertEqual(lidas('Ofício 12/2021 do órgão.'), [], 'nem 12 nem 2021 viram valor numérico')
        self.assertEqual(lidas('Processo 5/2022 em R$ 100'), [('valor_monetario', 'R$ 100', 'R$ 100')])

    def test_data_de_verdade_continua_data(self):
        casos = {
            'Assinado em 3 de março de 2021.': [('data', '3 de março de 2021', '2021-03-03')],
            'Pago em março de 2024.': [('data', 'março de 2024', '2024-03')],
            'Pago em 03/2024.': [('data', '03/2024', '2024-03')],
            'Contrato firmado em 03/2024.': [('data', '03/2024', '2024-03')],
            'Contrato de 03/2024.': [('data', '03/2024', '2024-03')],
            'Vigência até 12/2021.': [('data', '12/2021', '2021-12')],
            'Emitido em 05/03/2021.': [('data', '05/03/2021', '2021-03-05')],
            'Relatório de 2021-03-05.': [('data', '2021-03-05', '2021-03-05')],
            'Position as of 03/2024.': [('data', '03/2024', '2024-03')],
            # N1 da Coruja: "no" sozinho é a preposição, não o "nº" do número do ato.
            'Pago no 03/2024.': [('data', '03/2024', '2024-03')],
            'Entregue no 12/2021.': [('data', '12/2021', '2021-12')],
            'Valor devido até o fim, no 06/2025.': [('data', '06/2025', '2025-06')],
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual([x for x in lidas(texto) if x[0] == 'data'], esperado)

    def test_numero_de_ato_e_data_na_mesma_frase_cada_um_no_seu_lugar(self):
        self.assertEqual(lidas('Ofício 12/2021 pago em 03/2024.'), [('data', '03/2024', '2024-03')])
        self.assertEqual(lidas('Lei 8/1993 foi citada em março de 2024.'), [('data', 'março de 2024', '2024-03')])

    def test_mes_invalido_segue_invalido_quando_nao_e_numero_de_ato(self):
        self.assertEqual([x[0] for x in lidas('Pago em 13/2024.')], ['data_invalida'])


if __name__ == '__main__':
    unittest.main()
