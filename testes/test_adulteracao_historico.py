"""P66 (item F), completo: adulteração de um histórico de eventos encadeados nos 17 mecanismos que o usam (módulo de suite_lenta.txt: ~2 min).

Hoje o evento N guarda o hash dos bytes do N-1, então o último (ou o único) evento de um histórico não é guardado por ninguém: trocar por um
valor VÁLIDO, truncar e apagar a pasta do registro passam sem aviso. O livro de registros do caso (plano
.maestro/equipe/PLANO_LIVRO_DE_REGISTROS_V2.md) fecha isso. Os cenários e o contrato estão em apoio_historicos_cenarios; a fumaça de três
mecanismos, que roda na suíte rápida, é test_adulteracao_historico_fumaca.
"""
import unittest

from apoio_historicos_cenarios import CONSTRUTORES, MECANISMOS, _livro, _trocar_o_unico, classe_de_testes, eventos_da, formato_da_troca_e_o_do_produto


class IntegridadeTest(unittest.TestCase):
    """Controle: histórico intacto não é percebido como adulterado (vale hoje e com o livro)."""

    def test_o_historico_intacto_le_ok_e_nao_tem_problema(self):
        for nome, construir in CONSTRUTORES.items():
            for eventos in (1, 2):
                h = construir(eventos)
                if h is None:
                    continue
                with self.subTest(mecanismo=nome, eventos=eventos):
                    self.addCleanup(h.limpar)
                    self.assertEqual(h.ler(), 'ok')
                    livro = _livro()
                    self.assertEqual(livro.conferir(h.root, h.caso) if livro else [], [])
                    self.assertEqual(len(eventos_da(h.pasta)), eventos)

    def test_os_17_mecanismos_do_plano_estao_registrados_e_so_eles(self):
        self.assertEqual(set(CONSTRUTORES), set(MECANISMOS))

    def test_a_troca_de_apoio_sai_no_formato_do_produto_em_todos_os_mecanismos(self):
        """R1 da Coruja: uma troca que reescreve o JSON em outra ordem ou sem recuo faria 31 das 76 falhas esperadas ficarem verdes com um «livro» que só olha o formato."""
        for nome, construir in CONSTRUTORES.items():
            for eventos in (1, 2):
                h = construir(eventos)
                if h is None:
                    continue
                with self.subTest(mecanismo=nome, eventos=eventos):
                    self.addCleanup(h.limpar)
                    self.assertEqual(formato_da_troca_e_o_do_produto(h), (True, True))

    def test_a_troca_de_apoio_e_valida_para_o_formato(self):
        """A «troca válida» do apoio mantém o JSON e as chaves: o que uma mão externa escreveria sem quebrar nada."""
        for nome, construir in CONSTRUTORES.items():
            h = construir(1)
            with self.subTest(mecanismo=nome):
                self.addCleanup(h.limpar)
                _trocar_o_unico(h)


AdulteracaoDeHistoricoTest = classe_de_testes(CONSTRUTORES)

if __name__ == '__main__':
    unittest.main()
