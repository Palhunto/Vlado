"""Item 8 (primeiro uso), os testes curtos: os que não montam o exemplo (o tour, a recusa de remover um caso real, o
convidado legado e a instalação vazia, regra 7). Ficam na suíte rápida; os que montam o exemplo estão em
test_primeiro_uso, na suíte lenta. Mesmo caminho do servidor: o portão (autorizacao.conferir) e depois a rota. Sem modelo
e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import acesso  # noqa: E402
import autorizacao  # noqa: E402
import exemplo  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from test_primeiro_uso import PrimeiroUsoBase, executar, pedido  # noqa: E402


class PrimeiroUsoRapidoTest(PrimeiroUsoBase):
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

    def test_remover_um_caso_real_e_recusado(self):
        with self.assertRaises(autorizacao.Recusa):
            self.chamar('rep.a', 'exemplo-remover', {'caso': 'caso_a', 'requisicao_id': pedido()})
        self.assertIsNotNone(acesso.posse(self.root, 'caso_a'))

    def test_o_convidado_legado_nao_tem_primeiro_uso(self):
        self.pessoa('Convidada', 'convidada.a', 'convidado', self.a, casos=['caso_a'])
        with self.assertRaises(autorizacao.Recusa):
            self.chamar('convidada.a', 'primeiro-uso-estado', {})



class PrimeiroUsoLocalRapidoTest(unittest.TestCase):
    def test_instalacao_vazia_segue_a_regra_7_e_a_marca_nao_muda_depois(self):
        """(c) Instalação sem apuração real na primeira subida: a conta local fica ausente e o exemplo é montado no
        primeiro acesso. (d) Uma apuração real que chega depois não dispensa ninguém numa segunda subida."""
        from interface_pesquisa import Servidor
        from comum import escrever_json, ler_json
        env = Ambiente()
        self.addCleanup(env.cleanup)
        catalogo = env.root / 'casos' / 'catalogo.json'
        cheio = ler_json(catalogo)
        escrever_json(catalogo, {**cheio, 'casos': []})  # a new installation: no investigation yet
        server = Servidor(('127.0.0.1', 0), env.root)
        server.server_close()
        principal = {'papel': 'dono', 'conta': None, 'casos': None}
        self.assertEqual(executar(env.root, 'local', principal, 'primeiro-uso-estado', {}, com_contas=False),
                         {'tour': None, 'exemplo': {'estado': 'ausente'}})
        escrever_json(catalogo, cheio)  # the first real investigation arrives
        server = Servidor(('127.0.0.1', 0), env.root)
        server.server_close()
        registro = exemplo.primeira_subida(env.root, [])
        self.assertEqual((registro['com_apuracao'], registro['dispensadas']), (False, []))
        self.assertEqual(executar(env.root, 'local', principal, 'primeiro-uso-estado', {}, com_contas=False)['exemplo'],
                         {'estado': 'ausente'})
        self.assertFalse(acesso.caminho_bd(env.root).exists(), 'a subida local não cria o banco de contas')

    def test_c12_o_exemplo_nao_oferece_a_lista_de_sites_nem_a_captura(self):
        """C12 da segunda passada da Tranca: fontes-web-sites entrou em RECUSADAS_NO_EXEMPLO, junto da captura. A lista de capacidades
        do exemplo vem do mesmo conjunto, então a tela do exemplo não mostra a lista de sites para mudar."""
        import rotas_primeiro_uso
        capacidades = rotas_primeiro_uso._capacidades(None, 'local', {'papel': 'dono', 'conta': None, 'casos': None}, None)
        self.assertIn('redacao-revisar', capacidades)
        self.assertFalse({'fontes-web-sites', 'fontes-web-capturar'} & set(capacidades))
        self.assertIn('fontes-web-sites', autorizacao.RECUSADAS_NO_EXEMPLO)



if __name__ == '__main__':
    unittest.main()
