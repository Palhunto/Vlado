"""Item 8 (primeiro uso): o portão no exemplo (autorizacao.conferir; decisão B(a) do Maestro).

No próprio exemplo, conferido pela marca do servidor e pela origem 'exemplo' do registro de contas, a pessoa age como
responsável em qualquer papel; numa apuração real o papel vale como sempre (o mesmo leitor só lê). O que tiraria o
exemplo da dona é recusado nele, e ele não recebe documentos (exemplo_sem_documentos). Nada que a tela manda faz de um
caso um exemplo. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import autorizacao  # noqa: E402
from comum import escrever_json  # noqa: E402
from test_acesso import DuasRedacoes  # noqa: E402

EXEMPLO = 'exemplo_' + 'a' * 32
MODO = 'local-contas'


class PortaoNoExemploTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        self.leitor_a = self.pessoa('Leitora A', 'leitora.a', 'leitor', self.a, casos=['caso_a'])
        acesso.registrar_exemplo(self.root, EXEMPLO, self.leitor_a)
        self.marcar(EXEMPLO, self.leitor_a)

    def marcar(self, caso, conta):
        escrever_json(self.root / 'casos' / caso / 'exemplo.json', {'esquema': 1, 'conta': conta, 'versao_pacote': '1',
                                                                     'pacote_sha256': '0' * 64})

    def conferir(self, login, operacao, dados):
        return autorizacao.conferir(self.root, MODO, self.principal(login), operacao, dados)

    def recusa(self, login, operacao, dados):
        with self.assertRaises(autorizacao.Recusa) as contexto:
            self.conferir(login, operacao, dados)
        return contexto.exception

    def test_no_proprio_exemplo_a_leitora_age_como_responsavel(self):
        for operacao in ('achados-revisao-salvar', 'redacao-revisar', 'hipoteses-criar', 'diligencias-criar'):
            with self.subTest(operacao=operacao):
                self.conferir('leitora.a', operacao, {'caso': EXEMPLO})

    def test_numa_apuracao_real_a_mesma_leitora_so_le(self):
        self.conferir('leitora.a', 'inventario', {'caso': 'caso_a'})
        for operacao in ('achados-revisao-salvar', 'redacao-revisar', 'hipoteses-criar'):
            with self.subTest(operacao=operacao):
                self.assertEqual(self.recusa('leitora.a', operacao, {'caso': 'caso_a'}).status, 403)

    def test_o_que_tiraria_o_exemplo_da_dona_e_recusado_e_sem_documentos(self):
        for operacao in ('caso-incluir', 'caso-retirar', 'caso-responsavel', 'excluir', 'fontes-web-capturar'):
            with self.subTest(operacao=operacao):
                self.assertEqual(self.recusa('leitora.a', operacao, {'caso': EXEMPLO}).status, 403)
        for operacao in ('cadastrar', 'preparar-pdfs'):
            with self.subTest(operacao=operacao):
                recusa = self.recusa('rep.a', operacao, {'caso': self.exemplo_do_reporter()})
                self.assertEqual((recusa.status, recusa.codigo), (400, 'exemplo_sem_documentos'))
                self.assertEqual(recusa.corpo['erro'], autorizacao.SEM_DOCUMENTOS)

    def exemplo_do_reporter(self):
        caso = 'exemplo_' + 'b' * 32
        if not acesso.exemplos_da_conta(self.root, self.rep_a):
            acesso.registrar_exemplo(self.root, caso, self.rep_a)
            self.marcar(caso, self.rep_a)
        return caso

    def test_nada_da_tela_faz_de_um_caso_um_exemplo(self):
        self.marcar('caso_a', self.leitor_a)  # a mark file on a real case does not count: its origin is 'mesa'
        self.assertEqual(self.recusa('leitora.a', 'hipoteses-criar', {'caso': 'caso_a'}).status, 403)
        self.assertIn(self.recusa('leitora.a', 'hipoteses-criar', {'caso': ['caso_a', EXEMPLO]}).status, (400, 403))

    def test_ninguem_mais_alcanca_o_exemplo(self):
        for login in ('dona.a', 'rep.a', 'dono.b'):
            with self.subTest(login=login):
                self.assertIn(self.recusa(login, 'inventario', {'caso': EXEMPLO}).status, (400, 403, 404))


if __name__ == '__main__':
    unittest.main()
