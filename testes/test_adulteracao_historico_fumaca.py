"""Fumaça da adulteração de histórico (P66, item F) na suíte rápida: três mecanismos de famílias diferentes (uma coleção com fonte protegida,
uma coleção de quadro e o LAI, que tem o próprio laço). O completo, nos 17, é test_adulteracao_historico (suite_lenta.txt)."""
import unittest

from apoio_historicos_cenarios import CONSTRUTORES, MECANISMOS, classe_de_testes, formato_da_troca_e_o_do_produto

FumacaDaAdulteracaoTest = classe_de_testes(('origens', 'hipoteses', 'lai'), 'FumacaDaAdulteracaoTest')


class ControlesDoApoioTest(unittest.TestCase):
    """Controles sem marca de «vermelho esperado»: o que as 76 falhas esperadas escondem se estiver errado."""

    def test_a_troca_sai_no_formato_do_produto(self):
        for nome in ('origens', 'hipoteses', 'lai'):
            for eventos in (1, 2):
                h = CONSTRUTORES[nome](eventos)
                if h is None:
                    continue
                with self.subTest(mecanismo=nome, eventos=eventos):
                    self.addCleanup(h.limpar)
                    self.assertEqual(formato_da_troca_e_o_do_produto(h), (True, True))

    def test_os_17_mecanismos_do_plano_estao_registrados(self):
        self.assertEqual(set(CONSTRUTORES), set(MECANISMOS))

if __name__ == '__main__':
    unittest.main()
