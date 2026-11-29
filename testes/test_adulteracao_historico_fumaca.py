"""Fumaça da adulteração de histórico (P66, item F) na suíte rápida: três mecanismos de famílias diferentes (uma coleção com fonte protegida,
uma coleção de quadro e o LAI, que tem o próprio laço). O completo, nos 17, é test_adulteracao_historico (suite_lenta.txt)."""
from apoio_historicos_cenarios import classe_de_testes

FumacaDaAdulteracaoTest = classe_de_testes(('origens', 'hipoteses', 'lai'), 'FumacaDaAdulteracaoTest')

if __name__ == '__main__':
    import unittest
    unittest.main()
