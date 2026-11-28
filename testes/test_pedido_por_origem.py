"""A origem do pedido no servidor: a mesma lacuna ou a mesma comparação nunca dá dois pedidos.

Antes, a tela só lembrava no navegador o que já virara diligência; outra pessoa, outro navegador ou outra aba criava um
segundo pedido para a mesma lacuna automática ou a mesma comparação pendente. Agora a diligência guarda ``vem_de`` (a
lacuna de uma hipótese, ou a chave da comparação) e criar de novo a partir da mesma origem devolve o pedido que existe
(``existente: true``, nada gravado), a menos que ele tenha sido cancelado. ``diligencias-listar`` com ``origens: true``
lista esses pedidos, leves, para o quadro mostrar "Ver pedido" pelo servidor. Dados sintéticos; sem modelo e sem rede.
"""
import threading
import unittest
import uuid

import test_caderno as notebook_fixture
import caderno
import diligencias
import hipoteses
import rotas_caderno

ANA = {'id': 'ana1', 'nome': 'Ana Lima'}
BIA = {'id': 'bia2', 'nome': 'Bia Souza'}
COMPARACAO = 'comparacao|A0001|0001234-56.2021|0009876-54.2022'


class PedidoPorOrigemTest(unittest.TestCase):
    def setUp(self):
        self.fx = notebook_fixture.CadernoTest(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root
        self.hipotese = hipoteses.salvar(self.root, {
            'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Repórter A',
            'enunciado': 'O valor declarado foi pago.', 'evidencias': [], 'lacunas': [{'descricao': 'Ordem bancária.'}]})
        self.nota = caderno.salvar(self.root, self.fx.request())

    def lacuna(self, texto='Nenhuma evidência de suporte conferida.', hipotese=None):
        return {'tipo': 'lacuna', 'hipotese_id': hipotese or self.hipotese['id'], 'texto': texto}

    def pedido(self, vem_de, **mudancas):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Editora A', 'origem': None,
                'acao': 'Pedir a ordem bancária', 'responsavel': 'Repórter B', 'prazo': None,
                'tipo': 'pedido_informacao', 'destinatario': 'Secretaria de Obras', 'vem_de': vem_de, **mudancas}

    def criar(self, vem_de, conta=None, **mudancas):
        return diligencias.salvar(self.root, self.pedido(vem_de, **mudancas), 'criar', conta)

    def total(self):
        return diligencias.listar(self.root, 'alpha')['total']

    def test_a_mesma_lacuna_devolve_o_pedido_que_existe_de_qualquer_pessoa_e_qualquer_tentativa(self):
        primeiro = self.criar(self.lacuna(), ANA)
        self.assertIs(primeiro['existente'], False)
        self.assertEqual(primeiro['diligencia']['vem_de'], self.lacuna())
        # Outra pessoa, outro navegador (outra requisicao_id), outro responsável: o mesmo pedido, sem gravar nada.
        segundo = self.criar(self.lacuna(), BIA, autor='Editor B', responsavel='Outra pessoa',
                             destinatario='Outro órgão', acao='Outra ação')
        self.assertIs(segundo['existente'], True)
        self.assertEqual((segundo['id'], segundo['sha256']), (primeiro['id'], primeiro['sha256']))
        self.assertEqual(len(segundo['historico']), 1)
        self.assertEqual(self.total(), 1)
        # A mesma tentativa reenviada continua devolvendo o que ela criou (idempotência de sempre), sem a marca.
        corpo = self.pedido(self.lacuna('Outra lacuna.'))
        criado = diligencias.salvar(self.root, corpo, 'criar', ANA)
        self.assertEqual(diligencias.salvar(self.root, corpo, 'criar', ANA)['sha256'], criado['sha256'])
        self.assertEqual(self.total(), 2)

    def test_outra_lacuna_ou_outra_hipotese_ou_outra_comparacao_e_outra_origem(self):
        outra = hipoteses.salvar(self.root, {
            'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Repórter A',
            'enunciado': 'Outra hipótese.', 'evidencias': [], 'lacunas': []})
        ids = {self.criar(vem)['id'] for vem in (
            self.lacuna(), self.lacuna('Outro texto da lacuna.'), self.lacuna(hipotese=outra['id']),
            {'tipo': 'comparacao', 'chave': COMPARACAO}, {'tipo': 'comparacao', 'chave': COMPARACAO + '|2'})}
        self.assertEqual(len(ids), 5)
        self.assertEqual(self.total(), 5)
        igual = self.criar({'tipo': 'comparacao', 'chave': COMPARACAO}, BIA)
        self.assertEqual((igual['existente'], igual['id'] in ids), (True, True))
        self.assertEqual(self.total(), 5)

    def test_pedido_cancelado_libera_a_origem_e_o_novo_passa_a_valer(self):
        primeiro = self.criar(self.lacuna(), ANA)
        cancelado = diligencias.salvar(self.root, {
            'caso': 'alpha', 'diligencia_id': primeiro['id'], 'anterior_sha256': primeiro['sha256'],
            'requisicao_id': uuid.uuid4().hex, 'autor': 'Editora A', 'acao': primeiro['diligencia']['acao'],
            'responsavel': 'Repórter B', 'prazo': None, 'estado': 'cancelada', 'observacao': 'Desistimos.'}, 'atualizar', ANA)
        self.assertEqual(cancelado['diligencia']['vem_de'], self.lacuna(), 'a origem acompanha o pedido, imutável')
        novo = self.criar(self.lacuna(), BIA)
        self.assertEqual((novo['existente'], novo['id'] != primeiro['id']), (False, True))
        # E agora a origem vale para o novo, não para o cancelado.
        de_novo = self.criar(self.lacuna(), ANA)
        self.assertEqual((de_novo['existente'], de_novo['id']), (True, novo['id']))
        lista = diligencias.pedidos_por_origem(self.root, 'alpha')
        self.assertEqual({p['id']: p['estado'] for p in lista['pedidos']},
                         {primeiro['id']: 'cancelada', novo['id']: 'a_solicitar'})

    def test_origem_invalida_e_recusada_sem_gravar(self):
        for vem in ({'tipo': 'lacuna', 'hipotese_id': self.hipotese['id']},                       # sem texto
                    {'tipo': 'lacuna', 'hipotese_id': self.hipotese['id'], 'texto': '  '},
                    {'tipo': 'lacuna', 'hipotese_id': 'Hinexistente', 'texto': 'x'},             # hipótese que não existe
                    {'tipo': 'lacuna', 'hipotese_id': 7, 'texto': 'x'},
                    {'tipo': 'lacuna', 'hipotese_id': self.hipotese['id'], 'texto': 'x', 'extra': 1},
                    {'tipo': 'comparacao'}, {'tipo': 'comparacao', 'chave': ''},
                    {'tipo': 'comparacao', 'chave': 'x' * 401}, {'tipo': 'achado', 'chave': 'x'}, 'lacuna', ['x']):
            with self.assertRaisesRegex(ValueError, 'Origem do pedido|Hipótese|hipótese|Lacuna|Comparação|não encontrada|inválid'):
                self.criar(vem)
        self.assertEqual(self.total(), 0)

    def test_so_a_criacao_aceita_a_origem_e_ela_nao_muda(self):
        item = self.criar(self.lacuna())
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            diligencias.salvar(self.root, {
                'caso': 'alpha', 'diligencia_id': item['id'], 'anterior_sha256': item['sha256'],
                'requisicao_id': uuid.uuid4().hex, 'autor': 'A', 'acao': 'x', 'responsavel': 'y', 'prazo': None,
                'estado': 'em_andamento', 'observacao': '', 'vem_de': self.lacuna('Outra.')}, 'atualizar')
        atualizada = diligencias.salvar(self.root, {
            'caso': 'alpha', 'diligencia_id': item['id'], 'anterior_sha256': item['sha256'],
            'requisicao_id': uuid.uuid4().hex, 'autor': 'A', 'acao': 'x', 'responsavel': 'y', 'prazo': None,
            'estado': 'em_andamento', 'observacao': 'Começamos.'}, 'atualizar')
        self.assertEqual(atualizada['diligencia']['vem_de'], self.lacuna())
        self.assertNotIn('existente', atualizada)

    def test_o_pedido_sem_origem_segue_como_antes(self):
        corpo = self.pedido(None)
        del corpo['vem_de']
        item = diligencias.salvar(self.root, corpo, 'criar', ANA)
        self.assertNotIn('existente', item)
        self.assertNotIn('vem_de', item['diligencia'])
        outro = self.pedido(None)
        del outro['vem_de']
        self.assertNotEqual(diligencias.salvar(self.root, outro, 'criar', BIA)['id'], item['id'])  # sem origem, sem dedup
        self.assertEqual(diligencias.pedidos_por_origem(self.root, 'alpha')['pedidos'], [])

    def test_a_listagem_leve_pela_rota_diz_o_que_o_quadro_precisa(self):
        a = self.criar(self.lacuna(), ANA)
        b = self.criar({'tipo': 'comparacao', 'chave': COMPARACAO}, BIA)
        resposta = rotas_caderno.executar(self.root, 'diligencias-listar', {'caso': 'alpha', 'origens': True}, ANA)
        self.assertEqual(resposta['total'], 2)
        self.assertEqual({p['id']: (p['estado'], p['vem_de']) for p in resposta['pedidos']},
                         {a['id']: ('a_solicitar', self.lacuna()), b['id']: ('a_solicitar', {'tipo': 'comparacao', 'chave': COMPARACAO})})
        for pedido in resposta['pedidos']:
            self.assertEqual(set(pedido), {'id', 'estado', 'vem_de', 'atualizada_em_utc'}, 'leve: nada da ação nem do contato')
        # Sem `origens`, a listagem inteira de sempre.
        inteira = rotas_caderno.executar(self.root, 'diligencias-listar', {'caso': 'alpha'}, ANA)
        self.assertEqual(inteira['total'], 2)
        self.assertIn('historico', inteira['resultados'][0])
        # Outra apuração não vê estes pedidos.
        self.assertEqual(rotas_caderno.executar(self.root, 'diligencias-listar', {'caso': 'beta', 'origens': True}, ANA)['total'], 0)

    def test_dois_cliques_ao_mesmo_tempo_dao_um_pedido_so(self):
        resultados, erros = [], []

        def pedir(conta):
            try:
                resultados.append(self.criar(self.lacuna('Disputa.'), conta))
            except ValueError as exc:  # a trava do caderno recusa quem chega junto: ele tenta de novo, abaixo
                erros.append(str(exc))
        threads = [threading.Thread(target=pedir, args=(c,)) for c in (ANA, BIA, ANA, BIA)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        for _ in erros:  # a nova tentativa encontra o pedido que ganhou
            resultados.append(self.criar(self.lacuna('Disputa.'), ANA))
        self.assertEqual(len({r['id'] for r in resultados}), 1)
        self.assertEqual(sum(1 for r in resultados if r['existente'] is False), 1, 'só um criou')
        self.assertEqual(self.total(), 1)


if __name__ == '__main__':
    unittest.main()
