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
import erros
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

    def atualizar(self, item, estado, **mudancas):
        return diligencias.salvar(self.root, {
            'caso': 'alpha', 'diligencia_id': item['id'], 'anterior_sha256': item['sha256'], 'requisicao_id': uuid.uuid4().hex,
            'autor': 'Editora A', 'acao': item['diligencia']['acao'], 'responsavel': 'Repórter B', 'prazo': None,
            'estado': estado, 'observacao': 'Mudança de estado.', **mudancas}, 'atualizar', ANA)

    def test_reabrir_o_cancelado_com_outro_pedido_vivo_da_mesma_origem_e_recusado(self):
        """B1 da Coruja: cancelar A, criar B da mesma lacuna e reabrir A deixava dois pedidos vivos para uma origem."""
        a = self.criar(self.lacuna(), ANA)
        cancelado = self.atualizar(a, 'cancelada')
        b = self.criar(self.lacuna(), BIA)
        self.assertEqual((b['existente'], b['id'] != a['id']), (False, True))
        with self.assertRaises(diligencias.PedidoDaOrigemExiste) as erro:
            self.atualizar(cancelado, 'em_andamento')
        self.assertEqual(erro.exception.pedido, b['id'], 'o erro nomeia o outro, para a tela oferecer "Ver pedido"')
        self.assertEqual(erros.codigo_de(str(erro.exception), erro.exception), ('pedido_da_origem_existe', {'pedido': b['id']}))
        atual = diligencias.detalhe(self.root, 'alpha', a['id'])
        self.assertEqual((atual['diligencia']['estado'], len(atual['historico']), atual['sha256']),
                         ('cancelada', 2, cancelado['sha256']), 'nada foi gravado')
        vivos = [p['id'] for p in diligencias.pedidos_por_origem(self.root, 'alpha')['pedidos'] if p['estado'] != 'cancelada']
        self.assertEqual(vivos, [b['id']])
        # Cancelar o B libera a origem: agora o A reabre, e é ele o pedido da origem.
        self.atualizar(b, 'cancelada')
        reaberto = self.atualizar(cancelado, 'em_andamento')
        self.assertEqual(reaberto['diligencia']['estado'], 'em_andamento')
        de_novo = self.criar(self.lacuna(), ANA)
        self.assertEqual((de_novo['existente'], de_novo['id']), (True, a['id']))

    def test_reabrir_o_cancelado_sem_outro_pedido_segue_normal_e_so_a_saida_de_cancelada_confere(self):
        a = self.criar(self.lacuna(), ANA)
        cancelado = self.atualizar(a, 'cancelada')
        self.assertEqual(self.atualizar(cancelado, 'aguardando_resposta')['diligencia']['estado'], 'aguardando_resposta')
        # Um pedido cancelado fica cancelado ao ser atualizado sem sair de cancelada, mesmo com outro vivo ao lado.
        outra = self.criar(self.lacuna('Outra.'), ANA)
        c = self.atualizar(outra, 'cancelada')
        d = self.criar(self.lacuna('Outra.'), BIA)
        de_novo = self.atualizar(c, 'cancelada', observacao='Segue cancelado.')
        self.assertEqual((de_novo['diligencia']['estado'], d['existente']), ('cancelada', False))
        # Pedido sem origem: cancelar e reabrir como sempre.
        livre = self.pedido(None)
        del livre['vem_de']
        sem = diligencias.salvar(self.root, livre, 'criar', ANA)
        reaberto = self.atualizar(self.atualizar(sem, 'cancelada'), 'a_solicitar')
        self.assertEqual(reaberto['diligencia']['estado'], 'a_solicitar')

    def test_registrar_resposta_tambem_nao_reabre_o_cancelado_com_outro_vivo(self):
        from cadastrar_documentos import cadastrar
        a = self.criar(self.lacuna(), ANA)
        cancelado = self.atualizar(a, 'cancelada')
        b = self.criar(self.lacuna(), BIA)
        fonte = self.root / 'retorno_origem.txt'
        fonte.write_text('Contrato adicional. Valor total 246.', encoding='utf-8')
        cadastrar(self.root, 'alpha', [fonte], natureza='sinteticos')
        docs = caderno.documentos(self.root, 'alpha')
        doc = docs['documentos'][-1]
        resposta = {'caso': 'alpha', 'diligencia_id': a['id'], 'anterior_sha256': cancelado['sha256'], 'requisicao_id': uuid.uuid4().hex,
                    'autor': 'Editora C', 'observacao': 'Resposta recebida.', 'origem_id': docs['origem_id'],
                    'documentos': [{'documento_id': doc['documento_id'], 'sha256': doc['sha256']}]}
        with self.assertRaises(diligencias.PedidoDaOrigemExiste) as erro:
            diligencias.salvar(self.root, resposta, 'responder', ANA)
        self.assertEqual(erro.exception.pedido, b['id'])
        self.assertEqual(diligencias.detalhe(self.root, 'alpha', a['id'])['diligencia']['estado'], 'cancelada')

    def test_a_lista_leve_passa_pela_leitura_conferida_e_recusa_a_cadeia_que_diverge(self):
        """N1 da Coruja: a lista de origens não conferia a cadeia de eventos; agora recusa, como a listagem inteira."""
        a = self.criar(self.lacuna(), ANA)
        self.atualizar(a, 'em_andamento')
        self.assertEqual(diligencias.pedidos_por_origem(self.root, 'alpha')['total'], 1)
        primeiro = sorted((self.root / 'casos/alpha/diligencias' / a['id']).glob('*.json'))[0]
        primeiro.write_text(primeiro.read_text(encoding='utf-8') + '\n', encoding='utf-8')  # a cadeia já não confere
        with self.assertRaisesRegex(ValueError, 'Histórico da diligência divergente'):
            diligencias.pedidos_por_origem(self.root, 'alpha')
        with self.assertRaisesRegex(ValueError, 'Histórico da diligência divergente'):
            self.criar(self.lacuna('Qualquer outra.'), BIA)  # um registro quebrado nunca faz a origem parecer livre
        with self.assertRaisesRegex(ValueError, 'Histórico da diligência divergente'):
            diligencias.listar(self.root, 'alpha')

    def test_registro_sem_primeiro_evento_legivel_nao_some_da_lista_leve(self):
        a = self.criar(self.lacuna(), ANA)
        primeiro = sorted((self.root / 'casos/alpha/diligencias' / a['id']).glob('*.json'))[0]
        primeiro.write_text('{quebrado', encoding='utf-8')
        with self.assertRaises((ValueError, OSError)):
            diligencias.pedidos_por_origem(self.root, 'alpha')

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
