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

    def test_a_exclusao_pede_ao_servidor_que_pare_e_espere_e_so_entao_apaga_pelo_gerenciador(self):
        """Lot of the accounts (04/12/2026; R1 of the Coruja on the Prumo's conversa-memoria): after the account's
        transaction the server is asked to stop and wait (``parar_e_esperar``), and only then the files of each example go,
        through the conversations manager. An account with no example asks nothing of the server."""
        outro, gerenciador, passos = 'exemplo_' + 'b' * 32, object(), []
        acesso.registrar_exemplo(self.root, outro, self.leitor_a)

        def esperar(conta, casos):
            passos.append(('parar', conta, casos, acesso.exemplos_da_conta(self.root, conta)))

        def apagar(root, caso, *, quem, gerenciador=None):
            passos.append(('apagar', caso, quem, gerenciador))
        with patch.object(exemplo, 'apagar_arquivos', apagar):
            acesso.remover(self.root, self.leitor_a, self.dono_a, self.a, senha=SENHA, gerenciador=gerenciador,
                           parar_e_esperar=esperar)
            # The account was gone when the server was asked (its examples are no longer its own): nothing new starts there.
            self.assertEqual(passos, [('parar', self.leitor_a, (EXEMPLO, outro), []),
                                      ('apagar', EXEMPLO, 'conta excluída', gerenciador),
                                      ('apagar', outro, 'conta excluída', gerenciador)])
            del passos[:]
            do_reporter = 'exemplo_' + 'c' * 32
            acesso.registrar_exemplo(self.root, do_reporter, self.rep_a)
            acesso.excluir_conta(self.root, self.rep_a, 'Rep A', SENHA, gerenciador=gerenciador, parar_e_esperar=esperar)
            self.assertEqual(passos, [('parar', self.rep_a, (do_reporter,), []),
                                      ('apagar', do_reporter, 'conta excluída', gerenciador)])
            del passos[:]
            sem_exemplo = self.pessoa('Sem Exemplo', 'sem.exemplo', 'leitor', self.a)
            acesso.remover(self.root, sem_exemplo, self.dono_a, self.a, senha=SENHA, gerenciador=gerenciador,
                           parar_e_esperar=esperar)
            self.assertEqual(passos, [])

    def test_o_exemplo_que_nao_sai_e_dito_no_registro_e_o_resto_segue(self):
        """An example whose deletion is refused never undoes the account's, nor stops the rest: the log names it and the
        account, the next example still goes, and the first-use state goes always. It used to stay, with every example after
        the first failure; a set-up still running then kept the example of an account that no longer existed, because the
        set-up discards what it made only when the state no longer names it."""
        outro = 'exemplo_' + 'b' * 32
        acesso.registrar_exemplo(self.root, outro, self.leitor_a)
        exemplo.anotar(self.root, self.leitor_a, tour='visto', montando=outro)
        apagados = []

        def apagar(root, caso, **_):
            if caso == EXEMPLO:
                raise ValueError('Há uma execução em andamento.')
            apagados.append(caso)

        def esperar(conta, casos):
            raise RuntimeError('o servidor não parou nada')
        with patch.object(exemplo, 'apagar_arquivos', apagar), self.assertLogs('vlado.acesso', level='ERROR') as log:
            resposta = acesso.remover(self.root, self.leitor_a, self.dono_a, self.a, senha=SENHA, parar_e_esperar=esperar)
        self.assertEqual(resposta, {'id': self.leitor_a, 'situacao': 'excluida'})  # the account went all the same
        self.assertEqual(apagados, [outro])
        mensagens = [registro.getMessage() for registro in log.records]
        self.assertEqual(mensagens[1:], [acesso.EXEMPLO_FICOU % (EXEMPLO, self.leitor_a, 'ValueError')])
        self.assertIn(self.leitor_a, mensagens[0])  # the stop that failed is said too, and the deletion went on
        estado = exemplo.estado_da_conta(self.root, self.leitor_a)
        self.assertEqual((estado['tour'], estado['montando']), (None, None))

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
