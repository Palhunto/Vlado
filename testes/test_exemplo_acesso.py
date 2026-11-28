"""Item 8 (primeiro uso): o alcance da apuração de exemplo no registro de contas (acesso.py, com o aval do Maestro).

Só a dona alcança o exemplo, e responde por ele em qualquer papel (decisão B(a)); o dono da redação não o alcança;
a Equipe não o mostra; o convidado legado não tem exemplo; e o exemplo acaba com a conta, sem passar ao dono.
Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import exemplo  # noqa: E402
from test_acesso import DuasRedacoes, SENHA  # noqa: E402

EXEMPLO = 'exemplo_' + 'a' * 32


class AlcanceDoExemploTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        self.leitor_a = self.pessoa('Leitora A', 'leitora.a', 'leitor', self.a)
        acesso.registrar_exemplo(self.root, EXEMPLO, self.leitor_a)

    def test_so_a_dona_alcanca_e_responde_em_qualquer_papel(self):
        self.assertEqual(acesso.alcance(self.root, self.leitor_a), (frozenset({EXEMPLO}), frozenset({EXEMPLO})))
        for outra in (self.dono_a, self.rep_a, self.dono_b, self.rep_b):
            with self.subTest(conta=outra):
                self.assertNotIn(EXEMPLO, acesso.alcance(self.root, outra)[0])
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitor_a), [EXEMPLO])
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.dono_a), [])

    def test_o_exemplo_do_dono_e_so_dele_e_a_equipe_nao_o_mostra(self):
        do_dono = 'exemplo_' + 'b' * 32
        acesso.registrar_exemplo(self.root, do_dono, self.dono_a)
        self.assertEqual(acesso.alcance(self.root, self.dono_a), (frozenset({'caso_a', do_dono}), frozenset({do_dono})))
        self.assertNotIn(do_dono, acesso.alcance(self.root, self.rep_a)[0])
        for pessoa in acesso.equipe(self.root, self.a)['pessoas']:
            with self.subTest(pessoa=pessoa['id']):
                self.assertFalse({EXEMPLO, do_dono} & set(pessoa['responsavel_de']))

    def test_sem_evento_na_atividade_e_sem_exemplo_para_o_convidado(self):
        antes = acesso.atividade(self.root, self.a, 200, None)
        acesso.registrar_exemplo(self.root, 'exemplo_' + 'c' * 32, self.rep_a)
        self.assertEqual(acesso.atividade(self.root, self.a, 200, None), antes)
        convidado = self.pessoa('Convidada', 'convidada.a', 'convidado', self.a, casos=['caso_a'])
        with self.assertRaises(ValueError):
            acesso.registrar_exemplo(self.root, 'exemplo_' + 'd' * 32, convidado)

    def test_o_exemplo_acaba_com_a_conta_e_nao_passa_ao_dono(self):
        apagados = []
        with patch.object(exemplo, 'apagar_arquivos', lambda root, caso, **_: apagados.append(caso)):
            acesso.remover(self.root, self.leitor_a, self.dono_a, self.a, senha=SENHA)
        self.assertEqual(apagados, [EXEMPLO])
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitor_a), [])
        self.assertNotIn(EXEMPLO, acesso.alcance(self.root, self.dono_a)[0])
        self.assertIsNone(acesso.posse(self.root, EXEMPLO)['responsavel'])

    def test_desativar_ou_mudar_o_papel_nao_tira_a_dona_do_exemplo(self):
        """B1 of the Coruja on 66daa76: the owner keeps answering for her example, and it still ends with the account."""
        exemplo_rep = 'exemplo_' + 'e' * 32
        acesso.registrar_exemplo(self.root, exemplo_rep, self.rep_a)
        with self.gravar_direto() as tx:
            acesso._sem_responsabilidade(tx, self.rep_a)  # what deactivating or changing the role does
            acesso._definir_participacoes(tx, acesso._conta(tx, self.rep_a), ['caso_a'], self.dono_a, acesso.agora())
        self.assertEqual(acesso.posse(self.root, exemplo_rep)['responsavel'], self.rep_a)
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.rep_a), [exemplo_rep])
        self.assertIn(exemplo_rep, acesso.alcance(self.root, self.rep_a)[1])
        apagados = []
        with patch.object(exemplo, 'apagar_arquivos', lambda root, caso, **_: apagados.append(caso)):
            acesso.remover(self.root, self.rep_a, self.dono_a, self.a, senha=SENHA)
        self.assertEqual(apagados, [exemplo_rep])
        self.assertIsNotNone(acesso.posse(self.root, exemplo_rep)['apagada_em'])

    def test_ninguem_e_incluido_no_exemplo_nem_o_responsavel_muda(self):
        """B2 of the Coruja on 66daa76: a reporter who owns an example cannot bring a colleague into it."""
        exemplo_rep = 'exemplo_' + 'f' * 32
        acesso.registrar_exemplo(self.root, exemplo_rep, self.rep_a)
        colega = self.pessoa('Colega A', 'colega.a', 'reporter', self.a)
        with self.assertRaisesRegex(ValueError, 'só de quem a recebeu'):
            acesso.incluir_participante(self.root, exemplo_rep, colega, self.rep_a, self.a)
        with self.assertRaisesRegex(ValueError, 'só de quem a recebeu'):
            acesso.definir_responsavel(self.root, exemplo_rep, colega, self.dono_a, self.a)
        with self.gravar_direto() as tx, self.assertRaises(ValueError):
            acesso._definir_participacoes(tx, acesso._conta(tx, colega), [exemplo_rep], self.dono_a, acesso.agora())
        self.assertNotIn(exemplo_rep, acesso.alcance(self.root, colega)[0])

    def gravar_direto(self):
        return acesso._bd(self.root, escrever=True)

    def test_excluir_a_propria_conta_tambem_apaga_o_exemplo(self):
        apagados = []
        with patch.object(exemplo, 'apagar_arquivos', lambda root, caso, **_: apagados.append(caso)):
            resposta = acesso.excluir_conta(self.root, self.leitor_a, 'Leitora A', SENHA)
        self.assertEqual(apagados, [EXEMPLO])
        self.assertNotIn('_exemplos', resposta)


if __name__ == '__main__':
    unittest.main()
