"""Item 8 (primeiro uso): as rotas do tour e do exemplo (rotas_primeiro_uso; CONTRATO_PRIMEIRO_USO).

Pelo caminho do servidor: o portão (autorizacao.conferir) e depois a rota. Só a própria conta: o estado, o tour e o
exemplo de uma pessoa não tocam os de outra; só a dona remove o exemplo; ninguém mais o alcança por nenhuma leitura
(catálogo, gerenciar-listar, evidencia-buscar). A falha na montagem não deixa nada pela metade. O modo local tem o
exemplo da instalação. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import autorizacao  # noqa: E402
import exemplo  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
import rotas_primeiro_uso as rotas  # noqa: E402
from test_acesso import DuasRedacoes  # noqa: E402

MODO = 'local-contas'


def pedido():
    return uuid.uuid4().hex


class PrimeiroUsoTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        Ambiente(self.root)  # prompts, configuration and a real case 'alpha' in the same root
        self.leitora = self.pessoa('Leitora A', 'leitora.a', 'leitor', self.a, casos=['caso_a'])

    def chamar(self, login, operacao, dados):
        principal = self.principal(login)
        autorizacao.conferir(self.root, MODO, principal, operacao, dados)
        return rotas.executar(self.root, MODO, principal, operacao, dados, com_contas=True)

    def test_primeiro_acesso_cria_o_exemplo_pronto(self):
        inicio = self.chamar('leitora.a', 'primeiro-uso-estado', {})
        self.assertEqual(inicio, {'tour': None, 'exemplo': {'estado': 'ausente'}})
        requisicao = pedido()
        pronto = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': requisicao})['exemplo']
        self.assertEqual(pronto['estado'], 'pronto')
        self.assertEqual(pronto['caso'], acesso.exemplos_da_conta(self.root, self.leitora)[0])
        self.assertTrue(pronto['conversa'] and pronto['convite_a_revisar']['afirmacao_id'])
        self.assertTrue({'redacao-revisar', 'achados-revisao-salvar', 'codex-perguntar'} <= set(pronto['capacidades']))
        self.assertFalse({'caso-incluir', 'cadastrar', 'excluir'} & set(pronto['capacidades']))
        repetido = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': requisicao})['exemplo']
        self.assertEqual(repetido['caso'], pronto['caso'])
        self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [pronto['caso']])  # one per person
        from comum import ler_json
        entrada = next(c for c in ler_json(self.root / 'casos/catalogo.json')['casos'] if c['id'] == pronto['caso'])
        self.assertIs(entrada['exemplo'], True)

    def test_tour_da_propria_conta(self):
        for valor, esperado in (('visto', 'visto'), ('reiniciar', None), ('pulado', 'pulado')):
            with self.subTest(valor=valor):
                self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-tour',
                                             {'estado': valor, 'requisicao_id': pedido()})['tour'], esperado)
        self.assertIsNone(self.chamar('rep.a', 'primeiro-uso-estado', {})['tour'])  # another account's tour
        with self.assertRaisesRegex(ValueError, 'visto, pulado ou reiniciar'):
            self.chamar('leitora.a', 'primeiro-uso-tour', {'estado': 'talvez', 'requisicao_id': pedido()})
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            self.chamar('leitora.a', 'primeiro-uso-estado', {'conta': self.rep_a})

    def test_so_a_dona_remove_e_ninguem_mais_alcanca(self):
        caso = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']['caso']
        for login in ('dona.a', 'rep.a', 'dono.b'):
            with self.subTest(login=login):
                with self.assertRaises((autorizacao.Recusa, ValueError)):
                    self.chamar(login, 'exemplo-remover', {'caso': caso, 'requisicao_id': pedido()})
                with self.assertRaises((autorizacao.Recusa, ValueError)):
                    self.chamar(login, 'evidencia-buscar', {'caso': caso, 'quadro': 'hipoteses'})
                principal = self.principal(login)
                self.assertNotIn(caso, principal['casos'])  # catalog and gerenciar-listar are filtered by this list
                self.assertEqual(self.chamar(login, 'primeiro-uso-estado', {})['exemplo']['estado'], 'ausente')
        removido = self.chamar('leitora.a', 'exemplo-remover', {'caso': caso, 'requisicao_id': pedido()})
        self.assertEqual(removido['exemplo'], {'estado': 'removido'})
        self.assertFalse((self.root / 'casos' / caso).exists())
        novo = self.chamar('leitora.a', 'exemplo-recriar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(novo['estado'], 'pronto')
        self.assertNotEqual(novo['caso'], caso)

    def test_remover_um_caso_real_e_recusado(self):
        with self.assertRaises(autorizacao.Recusa):
            self.chamar('rep.a', 'exemplo-remover', {'caso': 'caso_a', 'requisicao_id': pedido()})
        self.assertIsNotNone(acesso.posse(self.root, 'caso_a'))

    def test_falha_na_montagem_nao_deixa_nada(self):
        with patch.object(exemplo, '_conversa', side_effect=OSError('Disco cheio (sintético).')):
            erro = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(erro['estado'], 'erro')
        self.assertIn('Disco cheio', erro['motivo'])
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [])
        self.assertEqual(list((self.root / 'casos').glob('exemplo_*')), [])
        pronto = self.chamar('leitora.a', 'exemplo-recriar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(pronto['estado'], 'pronto')

    def test_o_convidado_legado_nao_tem_primeiro_uso(self):
        self.pessoa('Convidada', 'convidada.a', 'convidado', self.a, casos=['caso_a'])
        with self.assertRaises(autorizacao.Recusa):
            self.chamar('convidada.a', 'primeiro-uso-estado', {})


class PrimeiroUsoLocalTest(unittest.TestCase):
    def test_exemplo_da_instalacao_no_modo_local(self):
        env = Ambiente()
        self.addCleanup(env.cleanup)
        principal = {'papel': 'dono', 'conta': None, 'casos': None}
        estado = rotas.executar(env.root, 'local', principal, 'exemplo-criar', {'requisicao_id': pedido()}, com_contas=False)
        self.assertEqual(estado['exemplo']['estado'], 'pronto')
        self.assertEqual(exemplo.marca(env.root, estado['exemplo']['caso'])['conta'], 'local')
        self.assertIn('redacao-revisar', estado['exemplo']['capacidades'])
        self.assertNotIn('cadastrar', estado['exemplo']['capacidades'])


if __name__ == '__main__':
    unittest.main()
