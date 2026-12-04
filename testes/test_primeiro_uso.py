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


def executar(root, modo, principal, operacao, dados, *, com_contas):
    """The route, and for exemplo-criar/recriar the wait for the background set-up (decision (b)): then the state."""
    resposta = rotas.executar(root, modo, principal, operacao, dados, com_contas=com_contas)
    if operacao in ('exemplo-criar', 'exemplo-recriar'):
        rotas.aguardar_montagem(rotas._conta(principal, com_contas), 120)
        return rotas.executar(root, modo, principal, 'primeiro-uso-estado', {}, com_contas=com_contas)
    return resposta


class PrimeiroUsoTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        Ambiente(self.root)  # prompts, configuration and a real case 'alpha' in the same root
        self.leitora = self.pessoa('Leitora A', 'leitora.a', 'leitor', self.a, casos=['caso_a'])

    def chamar(self, login, operacao, dados):
        principal = self.principal(login)
        autorizacao.conferir(self.root, MODO, principal, operacao, dados)
        return executar(self.root, MODO, principal, operacao, dados, com_contas=True)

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

    def test_dossie_do_exemplo_so_para_a_dona_e_com_a_marca_ficticia(self):
        """Pendência (2) do item 8: nenhuma outra conta, nem o dono da redação, chega ao dossiê do exemplo; o da dona diz que é exemplo
        e chama a conferência de fictícia (condições 2 e 3 do Maestro)."""
        import dossie
        import revisao_humana
        import rotas_dossie
        pronto = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']
        caso, texto = pronto['caso'], pronto['convite_a_revisar']['redacao_id']
        for login in ('dona.a', 'rep.a', 'dono.b'):
            for operacao in rotas_dossie.OPERACOES:
                with self.subTest(login=login, operacao=operacao):
                    with self.assertRaises(autorizacao.Recusa):
                        autorizacao.conferir(self.root, MODO, self.principal(login), operacao, {'caso': caso, 'texto_id': texto})
        autorizacao.conferir(self.root, MODO, self.principal('leitora.a'), 'dossie-resumo', {'caso': caso, 'texto_id': texto})
        modelo = dossie.montar(self.root, caso, texto)
        self.assertIs(modelo['cabecalho']['exemplo'], True)
        self.assertEqual(modelo['cabecalho']['aviso_do_exemplo'], 'Exemplo com documentos fictícios.')
        marcas = [e['conferencia_do_achado'] for a in modelo['afirmacoes'] for e in a['evidencias'] if e.get('conferencia_do_achado')]
        self.assertTrue(marcas)
        for marca in marcas:
            self.assertIs(marca['ficticia'], True)
            self.assertEqual(marca['por'], revisao_humana.PESSOA_DO_EXEMPLO)
            self.assertIn('(conferência fictícia)', marca['rotulo'])

    def test_o_catalogo_marca_o_exemplo_so_para_a_dona(self):
        """B1 da Coruja: /api/catalogo leva exemplo: true no exemplo da própria conta, e nenhuma outra conta recebe o campo."""
        import rotas_documentos
        caso = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']['caso']

        def catalogo(login, filtrar=True):
            principal = self.principal(login)
            bruto = rotas_documentos.catalogo(self.root)
            visivel = autorizacao.filtrar(self.root, MODO, principal, 'GET:/api/catalogo', bruto) if filtrar else bruto
            return rotas_documentos.marcar_exemplo(self.root, visivel, principal['conta'], True)['casos']
        da_dona = {c['id']: c for c in catalogo('leitora.a')}
        self.assertIs(da_dona[caso].get('exemplo'), True)
        self.assertFalse([c for c in da_dona.values() if c['id'] != caso and 'exemplo' in c])
        for login in ('dona.a', 'rep.a', 'dono.b'):
            with self.subTest(login=login):
                self.assertNotIn(caso, [c['id'] for c in catalogo(login)])
                self.assertFalse([c for c in catalogo(login, filtrar=False) if 'exemplo' in c], 'nem sem o filtro do portão')

    def test_a_criacao_responde_na_hora_e_monta_em_segundo_plano(self):
        """Decisão (b) do Maestro: exemplo-criar responde montando; a tela consulta o estado até pronto. Um segundo clique
        durante a montagem não abre outra, e remover espera."""
        import threading
        from unittest.mock import patch
        liberar, comecou = threading.Event(), threading.Event()
        original = exemplo.montar

        def lento(*args, **kwargs):
            comecou.set()
            liberar.wait(60)
            return original(*args, **kwargs)
        principal = self.principal('leitora.a')
        with patch.object(exemplo, 'montar', lento):
            primeira = rotas.executar(self.root, MODO, principal, 'exemplo-criar', {'requisicao_id': pedido()}, com_contas=True)
            self.assertEqual(primeira['exemplo'], {'estado': 'montando'})
            self.assertTrue(comecou.wait(30))
            segunda = rotas.executar(self.root, MODO, principal, 'exemplo-criar', {'requisicao_id': pedido()}, com_contas=True)
            self.assertEqual(segunda['exemplo'], {'estado': 'montando'})
            with self.assertRaisesRegex(ValueError, 'ainda está sendo montado'):
                rotas.executar(self.root, MODO, principal, 'exemplo-remover', {'caso': 'exemplo_' + 'a' * 32,
                                                                                'requisicao_id': pedido()}, com_contas=True)
            self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo'], {'estado': 'montando'})
            liberar.set()
            rotas.aguardar_montagem(self.leitora, 120)
        self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo']['estado'], 'pronto')
        self.assertEqual(len(acesso.exemplos_da_conta(self.root, self.leitora)), 1, 'um só, apesar do segundo clique')

    def test_duas_criacoes_ao_mesmo_tempo_fazem_um_exemplo_so_e_o_catalogo_espera(self):
        """B1 da Coruja sobre af75265: duas abas mandam exemplo-criar juntas; o 'montando' é conferido sob a trava da conta.
        Enquanto monta, o catálogo não lista o exemplo."""
        import threading
        import rotas_documentos
        from unittest.mock import patch
        liberar, comecou = threading.Event(), threading.Event()
        original = exemplo.montar

        def lento(*args, **kwargs):
            comecou.set()
            liberar.wait(60)
            return original(*args, **kwargs)
        principal = self.principal('leitora.a')
        largada, respostas = threading.Barrier(2), []

        def aba():
            largada.wait()
            respostas.append(rotas.executar(self.root, MODO, principal, 'exemplo-criar', {'requisicao_id': pedido()},
                                            com_contas=True))
        with patch.object(exemplo, 'montar', lento):
            abas = [threading.Thread(target=aba) for _ in range(2)]
            for linha in abas:
                linha.start()
            for linha in abas:
                linha.join(60)
            self.assertTrue(comecou.wait(30))
            self.assertEqual([r['exemplo']['estado'] for r in respostas], ['montando', 'montando'])
            caso = exemplo.estado_da_conta(self.root, self.leitora)['montando']
            visivel = rotas_documentos.marcar_exemplo(self.root, {'casos': [{'id': caso, 'titulo': 't', 'rodadas': []}]},
                                                      self.leitora, True)
            self.assertEqual(visivel['casos'], [], 'em montagem, o catálogo não lista o exemplo')
            liberar.set()
            rotas.aguardar_montagem(self.leitora, 120)
        self.assertEqual(len(acesso.exemplos_da_conta(self.root, self.leitora)), 1, 'um exemplo só')
        self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo']['estado'], 'pronto')

    def test_a_montagem_que_passa_do_prazo_vira_erro_e_a_linha_abandonada_apaga_o_que_fez(self):
        """N3 da Coruja: a montagem que trava não deixa a conta em 'montando'; se terminar depois, não fica exemplo."""
        import threading
        from unittest.mock import patch
        liberar, comecou = threading.Event(), threading.Event()
        original = exemplo.montar

        def travada(*args, **kwargs):
            comecou.set()
            liberar.wait(60)
            return original(*args, **kwargs)
        principal = self.principal('leitora.a')
        with patch.object(exemplo, 'montar', travada):
            rotas.executar(self.root, MODO, principal, 'exemplo-criar', {'requisicao_id': pedido()}, com_contas=True)
            self.assertTrue(comecou.wait(30))
            abandonado = exemplo.estado_da_conta(self.root, self.leitora)['montando']
            with patch.object(rotas, 'PRAZO_DA_MONTAGEM_S', -1):
                estado = self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo']
            self.assertEqual(estado['estado'], 'erro')
            self.assertIn('passou do prazo', estado['motivo'])
            liberar.set()
            rotas.aguardar_montagem(self.leitora, 120)
        self.assertFalse((self.root / 'casos' / abandonado).exists(), 'a linha abandonada apagou o que fez')
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [])
        self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo']['estado'], 'erro')
        self.assertEqual(self.chamar('leitora.a', 'exemplo-recriar', {'requisicao_id': pedido()})['exemplo']['estado'], 'pronto')

    def test_a_montagem_interrompida_vira_erro_e_e_descartada(self):
        """O servidor parou no meio: o estado diz montando, mas não há linha de execução viva neste processo."""
        caso = exemplo.novo_id()
        acesso.registrar_exemplo(self.root, caso, self.leitora)
        exemplo._cadastrar(self.root, caso, exemplo.pacote())  # o que a montagem deixou antes da marca
        exemplo.anotar(self.root, self.leitora, montando=caso)
        estado = self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo']
        self.assertEqual(estado['estado'], 'erro')
        self.assertIn('interrompida', estado['motivo'])
        self.assertFalse((self.root / 'casos' / caso).exists(), 'o que ficou pela metade foi apagado')
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [])
        self.assertEqual(self.chamar('leitora.a', 'exemplo-recriar', {'requisicao_id': pedido()})['exemplo']['estado'], 'pronto')

    def test_instalacao_com_apuracao_dispensa_quem_ja_existe_e_o_convite_novo_segue_a_regra_7(self):
        """Decisão do Maestro de 03/12 (W10 regra 7 é do primeiro acesso de uma conta nova). (a) Instalação com apuração
        real ('alpha') na primeira subida desta versão: quem já existe fica dispensado, nada montado, tour fechado; a
        Ajuda cria. (b) Conta criada depois (convite): ausente e o exemplo. (d) Uma segunda subida não muda a marca."""
        from interface_pesquisa import Servidor
        server = Servidor(('127.0.0.1', 0), self.root, modo=MODO)  # the start records the first start of this version
        server.server_close()
        estado = self.chamar('leitora.a', 'primeiro-uso-estado', {})
        self.assertEqual(estado, {'tour': 'pulado', 'exemplo': {'estado': 'dispensado'}})
        self.assertEqual(acesso.exemplos_da_conta(self.root, self.leitora), [])
        self.assertEqual([c for c in (self.root / 'casos').iterdir() if exemplo.id_de_exemplo(c.name)], [])
        self.assertIsNone(rotas._MONTAGENS.get(self.leitora))
        registro = exemplo.primeira_subida(self.root, [])
        self.assertTrue(registro['com_apuracao'])
        self.assertIn(self.leitora, registro['dispensadas'])
        self.assertIn(rotas.CONTA_LOCAL, registro['dispensadas'])
        # (b) the new account after the start: rule 7
        nova = self.pessoa('Repórter Nova', 'reporter.nova', 'reporter', self.a, casos=['caso_a'])
        self.assertEqual(self.chamar('reporter.nova', 'primeiro-uso-estado', {}),
                         {'tour': None, 'exemplo': {'estado': 'ausente'}})
        self.assertEqual(self.chamar('reporter.nova', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']['estado'],
                         'pronto')
        # (d) a second start changes nothing, not even for the account created after the first
        server = Servidor(('127.0.0.1', 0), self.root, modo=MODO)
        server.server_close()
        self.assertEqual(exemplo.primeira_subida(self.root, [nova], com_apuracao=True), registro)
        self.assertFalse(exemplo.estado_da_conta(self.root, nova)['dispensado'])
        self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-estado', {})['exemplo'], {'estado': 'dispensado'})
        # (a) Ajuda: the dispensed account asks for the example and gets it
        pronto = self.chamar('leitora.a', 'exemplo-criar', {'requisicao_id': pedido()})['exemplo']
        self.assertEqual(pronto['estado'], 'pronto')
        self.assertFalse(exemplo.estado_da_conta(self.root, self.leitora)['dispensado'])

    def test_quem_ja_tinha_estado_de_primeiro_uso_fica_como_estava(self):
        exemplo.anotar(self.root, self.leitora, tour='visto', removido=True)
        exemplo.primeira_subida(self.root, [self.leitora, rotas.CONTA_LOCAL])
        self.assertEqual(self.chamar('leitora.a', 'primeiro-uso-estado', {}),
                         {'tour': 'visto', 'exemplo': {'estado': 'removido'}})

    def test_o_convidado_legado_nao_tem_primeiro_uso(self):
        self.pessoa('Convidada', 'convidada.a', 'convidado', self.a, casos=['caso_a'])
        with self.assertRaises(autorizacao.Recusa):
            self.chamar('convidada.a', 'primeiro-uso-estado', {})


class PrimeiroUsoLocalTest(unittest.TestCase):
    def test_exemplo_da_instalacao_no_modo_local(self):
        env = Ambiente()
        self.addCleanup(env.cleanup)
        principal = {'papel': 'dono', 'conta': None, 'casos': None}
        estado = executar(env.root, 'local', principal, 'exemplo-criar', {'requisicao_id': pedido()}, com_contas=False)
        self.assertEqual(estado['exemplo']['estado'], 'pronto')
        self.assertEqual(exemplo.marca(env.root, estado['exemplo']['caso'])['conta'], 'local')
        self.assertIn('redacao-revisar', estado['exemplo']['capacidades'])
        self.assertNotIn('cadastrar', estado['exemplo']['capacidades'])

    def test_o_catalogo_do_servidor_mostra_a_pilula_do_exemplo(self):
        import http.client
        import json
        import threading
        from interface_pesquisa import Servidor
        env = Ambiente()
        self.addCleanup(env.cleanup)
        caso = executar(env.root, 'local', {'papel': 'dono', 'conta': None, 'casos': None}, 'exemplo-criar',
                              {'requisicao_id': pedido()}, com_contas=False)['exemplo']['caso']
        server = Servidor(('127.0.0.1', 0), env.root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(3)))
        con = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        con.request('GET', '/api/catalogo', headers={'X-Session-Token': server.token, 'Origin': server.origin})
        resposta = con.getresponse()
        casos = {c['id']: c for c in json.loads(resposta.read())['casos']}
        con.close()
        self.assertEqual(resposta.status, 200)
        self.assertIs(casos[caso].get('exemplo'), True)
        self.assertNotIn('exemplo', casos['alpha'])

    def test_fechar_o_servidor_no_meio_da_montagem_para_e_nada_grava_depois(self):
        """Sonda (primeiro login da telas-o4): server_close manda a montagem parar entre duas etapas e a espera, com
        prazo curto; depois do fechamento nada é gravado na pasta de dados. O que ficou é descartado na leitura seguinte
        do estado (montagem interrompida), como depois de uma queda do processo."""
        import threading
        import time
        from interface_pesquisa import Servidor
        env = Ambiente()
        self.addCleanup(env.cleanup)
        principal = {'papel': 'dono', 'conta': None, 'casos': None}
        server = Servidor(('127.0.0.1', 0), env.root)
        servindo = threading.Thread(target=server.serve_forever, daemon=True)
        servindo.start()
        comecou, original = threading.Event(), exemplo._conferencia

        def demorada(*args, **kwargs):  # a step that takes a while: it ends when the close asks the set-up to stop
            comecou.set()
            linha = rotas._MONTAGENS[rotas.CONTA_LOCAL]
            linha.parar.wait(30)
            return original(*args, **kwargs)
        with patch.object(exemplo, '_conferencia', demorada):
            rotas.executar(env.root, 'local', principal, 'exemplo-criar', {'requisicao_id': pedido()}, com_contas=False)
            self.assertTrue(comecou.wait(60))
            caso = exemplo.estado_da_conta(env.root, rotas.CONTA_LOCAL)['montando']
            linha = rotas._MONTAGENS[rotas.CONTA_LOCAL]
            inicio = time.monotonic()
            with self.assertLogs('vlado.primeiro_uso', 'WARNING') as registro:
                server.shutdown()
                server.server_close()
            servindo.join(3)
            self.assertLess(time.monotonic() - inicio, 10)
        self.assertFalse(linha.is_alive(), 'a montagem terminou antes do fim do fechamento')
        self.assertIn('interrompida pelo fechamento', '\n'.join(registro.output))

        def retrato():
            return sorted((str(c.relative_to(env.root)), c.stat().st_size, c.stat().st_mtime_ns)
                          for c in env.root.rglob('*') if c.is_file())
        antes = retrato()
        time.sleep(0.5)
        self.assertEqual(retrato(), antes, 'nada gravado depois do fechamento')
        self.assertFalse(list((env.root / 'conversas').glob('*')) if (env.root / 'conversas').exists() else [],
                         'a etapa seguinte (a conversa) não rodou')
        self.assertEqual(exemplo.estado_da_conta(env.root, rotas.CONTA_LOCAL)['montando'], caso)
        estado = executar(env.root, 'local', principal, 'primeiro-uso-estado', {}, com_contas=False)['exemplo']
        self.assertEqual(estado['estado'], 'erro')
        self.assertIn('interrompida', estado['motivo'])
        self.assertFalse((env.root / 'casos' / caso).exists())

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

    def test_marca_copiada_num_caso_real_nunca_o_apaga(self):
        """R1 da Coruja sobre 3b8abdc: um exemplo.json de conta 'local' copiado para um caso real não o torna exemplo, e o exemplo-remover
        não o apaga. Só valem o id exemplo_ + 32 hex, a marca e o registro (no modo local, a entrada exemplo: true do catálogo)."""
        import shutil
        env = Ambiente()
        self.addCleanup(env.cleanup)
        principal = {'papel': 'dono', 'conta': None, 'casos': None}

        def chamar(operacao, dados):
            return executar(env.root, 'local', principal, operacao, dados, com_contas=False)
        caso = chamar('exemplo-criar', {'requisicao_id': pedido()})['exemplo']['caso']
        shutil.copyfile(env.root / 'casos' / caso / exemplo.MARCA, env.root / 'casos/alpha' / exemplo.MARCA)
        falso = 'exemplo_' + 'd' * 32  # the right format, a copied mark, but not in the catalog
        (env.root / 'casos' / falso).mkdir()
        shutil.copyfile(env.root / 'casos' / caso / exemplo.MARCA, env.root / 'casos' / falso / exemplo.MARCA)
        self.assertFalse(exemplo.do_exemplo_da_conta(env.root, 'alpha', 'local', False))
        self.assertFalse(exemplo.do_exemplo_da_conta(env.root, falso, 'local', False))
        with self.assertRaises(ValueError):
            exemplo.apagar_arquivos(env.root, 'alpha', quem='teste')
        chamar('exemplo-remover', {'caso': caso, 'requisicao_id': pedido()})
        self.assertEqual(chamar('primeiro-uso-estado', {})['exemplo'], {'estado': 'removido'})  # alpha is not taken as the example
        for alvo in ('alpha', falso):
            with self.subTest(alvo=alvo):
                with self.assertRaises(autorizacao.Recusa):
                    chamar('exemplo-remover', {'caso': alvo, 'requisicao_id': pedido()})
        self.assertTrue((env.root / 'casos/alpha/manifesto.json').is_file(), 'o caso real continua')
        self.assertTrue((env.root / 'casos' / falso).is_dir())


if __name__ == '__main__':
    unittest.main()
