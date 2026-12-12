"""O apagamento definitivo enquanto uma ferramenta ainda roda depois do fim da execução (A3 da revisão de segurança de 03/12/2026).

Uma busca lenta roda numa thread própria e pode voltar depois que a execução acabou: nem ``busy`` nem o estado da conversa
a mostram, e o que ela grava em seguida cairia dentro do que está sendo apagado. O gerenciador conta as chamadas em curso
(``Conversas.ferramentas_em_curso``) e o apagamento recusa na hora, sem esperar: a chamada que termina grava dentro do item,
e a confirmação dada deixaria de valer. Casos sintéticos, o gerenciador de conversas de verdade e um provedor simulado; sem
modelo, rede ou navegador.
"""
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apagamento
import autorizacao
import codex_apuracao
from codex_apuracao import ACTIVE, Conversas
from comum import copia_de_fecho, escrever_json
import erros
from interface_pesquisa import Servidor
import lixeira
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador, esperar, PRAZO_DA_PREPARACAO_S
from modelo_pasta import copiar
import test_codex_integracao as integracao  # module import: its TestCase is not re-collected here

OUTRA = 'b' * 32


class Interrompida(BaseException):
    """What is not an Exception: the count must go down all the same."""


class FerramentaEmCursoTest(unittest.TestCase):
    def setUp(self):
        temp, self.root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        self.manager = Conversas(self.root, integracao.FakeServer)
        # Runs before temp.cleanup (LIFO): no execution thread may still write in the folder.
        self.addCleanup(encerrar_gerenciador, self.manager)
        self.threads = []
        self.addCleanup(lambda: [t.join(30) for t in self.threads])

    def perguntar(self, caso='alpha'):
        identificador = self.manager.perguntar({'caso': caso, 'pergunta': 'Pergunta técnica sintética.'})['conversa']
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        self.assertEqual(meta()['estado'], 'executando', meta().get('situacao'))
        return identificador

    def fim(self, identificador, caso='alpha'):
        """The end of the execution, and of its closing point. That point runs after the state says it ended, out of the
        manager's lock (its fsyncs would hold every conversation), and writes the closing copies inside the item: a
        deletion confirmed in that moment answers that the content changed, and asks for the confirmation again. A person
        confirms again; a test that deletes right after the end would fail by it, now and then."""
        conversa = aguardar_fim(self.manager, identificador)
        pasta, rodada = self.root / 'conversas' / identificador, self.manager.contexts[identificador]['meta'].get('rodada')
        correntes = [pasta / 'conversa.json', pasta / 'api_historico.json']
        if rodada:
            correntes.append(self.root / 'execucoes' / caso / rodada / 'saidas/codex_fluxo_estado.json')

        def fechada():
            try:
                return all(copia_de_fecho(c).read_bytes() == c.read_bytes() for c in correntes if c.is_file())
            except OSError:  # a copy that is not there yet, or that is being replaced right now
                return False
        esperar(fechada, 30, 'O ponto de fecho do fim da execução não terminou.')
        return conversa

    @contextmanager
    def busca_lenta(self, falha=None):
        """The search of the tool held until ``soltar``: a slow query of a large case. With ``falha``, it raises it then."""
        entrou, soltar = threading.Semaphore(0), threading.Event()
        self.addCleanup(soltar.set)  # a failed test never leaves a thread waiting
        verdadeira = codex_apuracao.pesquisar

        def lenta(*args, **kwargs):
            entrou.release()
            if not soltar.wait(60):
                raise AssertionError('A busca lenta não foi solta pelo teste.')
            if falha is not None:
                raise falha
            return verdadeira(*args, **kwargs)
        with patch.object(codex_apuracao, 'pesquisar', lenta):
            yield entrou, soltar

    def em_thread(self, identificador):
        """A tool call in a thread of its own, as each one from the provider runs: (thread, what it returned or raised)."""
        saida = {}

        def rodar():
            try:
                saida['resultado'] = self.manager.ferramenta(identificador, {'acao': 'buscar', 'consulta': 'Alfabeto'})[0]
            except BaseException as exc:  # noqa: BLE001 - the test reads what the call raised
                saida['erro'] = exc
        thread = threading.Thread(target=rodar, daemon=True)
        self.threads.append(thread)
        thread.start()
        return thread, saida

    def parada_com_busca_viva(self, entrou):
        """A question whose slow search is still running after the person cancelled it and the execution ended."""
        identificador = self.perguntar()
        thread, saida = self.em_thread(identificador)
        self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
        self.manager.cancelar(identificador)
        self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
        self.assertFalse(self.manager.contexts[identificador]['busy'])
        self.assertTrue(thread.is_alive())
        return identificador, thread, saida

    def na_lixeira(self, tipo, caso='alpha', **campos):
        return lixeira.adicionar(self.root, tipo, caso, 'Título sintético', **campos)

    def apagar(self, item, confirmacao=None):
        confirmacao = confirmacao or apagamento.alcance(self.root, item['id'])['confirmacao']
        return apagamento.apagar(self.root, item['id'], confirmacao, quem='dona sintética', gerenciador=self.manager)

    def sem_rastro_de_apagamento(self):
        self.assertEqual([p.name for p in (self.root / apagamento.MANIFESTOS).glob('*')] if (self.root / apagamento.MANIFESTOS).is_dir()
                         else [], [])
        for volume in apagamento.VOLUMES:
            self.assertFalse((self.root / volume / apagamento.QUARENTENA).exists(), volume)

    # --- the refusal ----------------------------------------------------------------------------------------------------

    def test_busca_viva_depois_do_fim_recusa_o_apagamento_e_nada_e_movido(self):
        with self.busca_lenta() as (entrou, soltar):
            identificador, thread, saida = self.parada_com_busca_viva(entrou)
            rodada = self.manager.contexts[identificador]['meta']['rodada']
            pastas = (self.root / 'conversas' / identificador, self.root / 'execucoes/alpha' / rodada)
            em_curso = self.manager.ferramentas_em_curso('alpha')
            self.assertEqual([(f['caso'], f['conversa']) for f in em_curso], [('alpha', identificador)])
            self.assertGreaterEqual(em_curso[0]['segundos'], 0)
            # The trash accepts it (nothing is moved by it); the deletion for good does not.
            item = self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': identificador})['item']
            confirmacao = apagamento.alcance(self.root, item['id'])['confirmacao']
            with self.assertLogs('vlado.apagamento', 'WARNING') as registro, self.assertRaises(ValueError) as recusa:
                self.apagar(item, confirmacao)
            self.assertEqual(str(recusa.exception), apagamento.FERRAMENTA_EM_CURSO)
            self.assertEqual(erros.codigo_de(str(recusa.exception)), ('ferramenta_em_curso', {}))
            linha = '\n'.join(registro.output)  # for the operator: which conversation, of which case, for how long
            self.assertRegex(linha, rf'{item["id"]} recusado: ferramenta em curso na conversa {identificador} \(apuração alpha\) há \d+ s\.')
            for pasta in pastas:
                self.assertTrue(pasta.is_dir(), pasta)
            self.sem_rastro_de_apagamento()
            self.assertEqual([i['id'] for i in lixeira.ativos(self.root)], [item['id']])
            antes = sorted(p.name for p in (pastas[1] / 'saidas').glob('codex_ferramenta_*.json'))
            soltar.set()
            thread.join(30)
        self.assertNotIn('erro', saida, saida.get('erro'))
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.manager.ferramentas_em_curso(), [])
        # Why it is refused and not waited for: the call that ended wrote inside the item, so what the person confirmed
        # is no longer what would be deleted. The dialog shows the new reach and asks for the name again.
        depois = sorted(p.name for p in (pastas[1] / 'saidas').glob('codex_ferramenta_*.json'))
        self.assertEqual(len(depois), len(antes) + 1)
        with self.assertRaisesRegex(ValueError, 'mudou desde a conferência'):
            self.apagar(item, confirmacao)
        self.assertEqual(self.apagar(item)['estado'], 'apagado')
        for pasta in pastas:
            self.assertFalse(pasta.exists(), pasta)
        self.sem_rastro_de_apagamento()

    def test_o_alcance_da_recusa_e_o_da_execucao_ativa(self):
        escrever_json(self.root / f'conversas/{OUTRA}/conversa.json', {
            'id': OUTRA, 'caso': 'alpha', 'titulo': 'Outra conversa sintética', 'estado': 'concluido', 'rodadas': [],
            'criada_em_utc': '2026-01-01T00:00:00Z'})
        with self.busca_lenta() as (entrou, soltar):
            identificador, thread, _ = self.parada_com_busca_viva(entrou)
            for tipo, campos, recusa in (('caso', {}, True), ('rodada', {'rodada': 'R009'}, True),
                                         ('conversa', {'conversa': identificador}, True),
                                         ('conversa', {'conversa': OUTRA}, False)):
                item = {'tipo': tipo, 'caso': 'alpha', **campos}
                self.assertEqual(bool(apagamento._ferramentas_em_curso(item, self.manager)), recusa, item)
            self.assertEqual(apagamento._ferramentas_em_curso({'tipo': 'caso', 'caso': 'beta'}, self.manager), [])
            self.assertEqual(apagamento._ferramentas_em_curso({'tipo': 'caso', 'caso': 'alpha'}, None), [])  # the command line
            # Another conversation of the same case, and another case, are deleted while the search runs.
            self.assertEqual(self.apagar(self.na_lixeira('conversa', conversa=OUTRA, rodadas=[]))['estado'], 'apagado')
            self.assertEqual(self.apagar(self.na_lixeira('caso', caso='beta'))['estado'], 'apagado')
            self.assertFalse((self.root / 'casos/beta').exists())
            # The case of the search is not.
            do_caso = self.na_lixeira('caso')
            with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaises(ValueError) as recusada:
                self.apagar(do_caso)
            self.assertEqual(str(recusada.exception), apagamento.FERRAMENTA_EM_CURSO)
            self.assertTrue((self.root / 'casos/alpha/manifesto.json').is_file())
            self.sem_rastro_de_apagamento()
            soltar.set()
            thread.join(30)
        self.assertEqual(self.apagar(do_caso)['estado'], 'apagado')
        self.assertFalse((self.root / 'casos/alpha').exists())
        self.assertFalse((self.root / 'execucoes/alpha').exists())

    def test_contexto_descartado_ou_tool_lock_trocado_nao_escondem_a_chamada(self):
        """The count is the manager's: an idle context dropped from memory, or a new round's ``tool_lock``, do not lose it."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, thread, _ = self.parada_com_busca_viva(entrou)
            item = self.na_lixeira('conversa', conversa=identificador,
                                   rodadas=self.manager.contexts[identificador]['meta']['rodadas'])
            contexto = self.manager.contexts[identificador]
            contexto['tool_lock'] = threading.RLock()  # what a new round does
            with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaisesRegex(ValueError, 'ainda está terminando'):
                self.apagar(item)
            with self.manager.lock:
                self.assertTrue(self.manager._descartavel(contexto))  # nothing in course, by what the context says
                del self.manager.contexts[identificador]
            try:
                self.assertFalse(apagamento._ativo(self.root, item, self.manager, None))
                with self.assertLogs('vlado.apagamento', 'WARNING'), self.assertRaisesRegex(ValueError, 'ainda está terminando'):
                    self.apagar(item)
                self.assertTrue((self.root / 'conversas' / identificador).is_dir())
            finally:
                with self.manager.lock:
                    self.manager.contexts[identificador] = contexto
                soltar.set()
                thread.join(30)
        self.assertEqual(self.manager.ferramentas, {})

    # --- the count always goes down -------------------------------------------------------------------------------------

    def test_ferramenta_que_lanca_baixa_a_conta(self):
        identificador = self.perguntar()
        for falha in (RuntimeError('prazo da consulta estourado'), OSError('disco'), Interrompida()):
            with self.subTest(falha=type(falha).__name__), self.busca_lenta(falha) as (entrou, soltar):
                thread, saida = self.em_thread(identificador)
                self.assertTrue(entrou.acquire(timeout=30))
                self.assertEqual(len(self.manager.ferramentas_em_curso('alpha', identificador)), 1)
                soltar.set()
                thread.join(30)
                self.assertIs(saida.get('erro'), falha)
                self.assertEqual(self.manager.ferramentas, {})
        # Refused before it does anything: arguments that are not a dict, an action that does not exist.
        for argumentos, mensagem in (('buscar', 'Argumentos de ferramenta inválidos'), ({'acao': 'apagar'}, 'Ação não autorizada')):
            with self.assertRaisesRegex(ValueError, mensagem):
                self.manager.ferramenta(identificador, argumentos)
            self.assertEqual(self.manager.ferramentas, {})
        with self.assertRaises(KeyError):  # no such conversation: nothing was counted
            self.manager.ferramenta('f' * 32, {'acao': 'cobertura'})
        self.assertEqual(self.manager.ferramentas, {})
        # Cancelled: the call that comes after the end is refused, and counted down too.
        self.manager.cancelar(identificador)
        self.fim(identificador)
        with self.assertRaisesRegex(ValueError, 'Execução encerrada/cancelada'):
            self.manager.ferramenta(identificador, {'acao': 'cobertura'})
        self.assertEqual(self.manager.ferramentas, {})
        # With the count at zero the deletion goes on.
        item = self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': identificador})['item']
        self.assertEqual(self.apagar(item)['estado'], 'apagado')

    def test_pedido_do_provedor_que_lanca_responde_a_falha_e_baixa_a_conta(self):
        """The same through the provider's own path (one thread per request): the model gets the failure, the count is zero."""
        identificador = self.perguntar()
        rpc = self.manager.rpc
        with self.busca_lenta(RuntimeError('prazo da consulta estourado')) as (entrou, soltar):
            rpc.emit('item/tool/call', {'tool': 'consultar_acervo', 'arguments': {'acao': 'buscar', 'consulta': 'Alfabeto'},
                                        'callId': 'c1', 'turnId': 'turn-fixture'}, request=71)
            self.assertTrue(entrou.acquire(timeout=30))
            self.assertEqual([f['conversa'] for f in self.manager.ferramentas_em_curso()], [identificador])
            soltar.set()
            self.assertFalse(rpc.answer(71)['result']['success'])
        esperar(lambda: not self.manager.ferramentas, 30, 'A conta das ferramentas não baixou.')
        self.assertEqual(self.manager.ferramentas_em_curso(), [])

    def test_duas_chamadas_da_mesma_conversa_contam_ate_a_ultima_terminar(self):
        identificador = self.perguntar()
        with self.busca_lenta() as (entrou, soltar):
            primeira, _ = self.em_thread(identificador)
            self.assertTrue(entrou.acquire(timeout=30))
            segunda, _ = self.em_thread(identificador)  # waits for the first one's turn: counted from before the wait
            esperar(lambda: len(self.manager.ferramentas.get(('alpha', identificador), ())) == 2, 30)
            self.assertEqual(len(self.manager.ferramentas_em_curso()), 1)  # one line per conversation
            soltar.set()
            primeira.join(30)
            segunda.join(30)
        self.assertEqual(self.manager.ferramentas, {})

    def test_a_mais_antiga_vem_primeiro_e_a_resposta_so_tem_ids_e_segundos(self):
        agora = time.monotonic()
        with self.manager.lock:
            self.manager.ferramentas.update({('alpha', 'c' * 32): [agora - 5, agora - 700], ('beta', 'd' * 32): [agora - 60],
                                             ('alpha', 'e' * 32): [agora - 2]})
        self.addCleanup(self.manager.ferramentas.clear)
        todas = self.manager.ferramentas_em_curso()
        self.assertEqual([(f['caso'], f['conversa']) for f in todas], [('alpha', 'c' * 32), ('beta', 'd' * 32), ('alpha', 'e' * 32)])
        self.assertTrue(all(set(f) == {'caso', 'conversa', 'segundos'} for f in todas))
        self.assertTrue(700 <= todas[0]['segundos'] <= 730 and 60 <= todas[1]['segundos'] <= 90, todas)
        self.assertEqual([f['conversa'] for f in self.manager.ferramentas_em_curso('alpha')], ['c' * 32, 'e' * 32])
        self.assertEqual([f['conversa'] for f in self.manager.ferramentas_em_curso('alpha', 'e' * 32)], ['e' * 32])
        self.assertEqual(self.manager.ferramentas_em_curso('gama'), [])


class DiagnosticoDoOperadorTest(unittest.TestCase):
    """Where whoever can restart the Mesa sees the calls still running: the diagnostic of ``ambiente``, which the screen
    prints in "Detalhes técnicos". The hosted service is in test_isolamento_redacoes (there nobody gets it)."""

    def setUp(self):
        temp, self.root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def ambiente(self):
        conexao = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            conexao.request('POST', '/api/ambiente', '{}', {'Content-Type': 'application/json',
                                                             'X-Session-Token': self.server.token, 'Origin': self.server.origin})
            resposta = conexao.getresponse()
            return resposta.status, json.loads(resposta.read())
        finally:
            conexao.close()

    def test_o_operador_do_modo_local_ve_a_conversa_e_ha_quantos_segundos(self):
        status, corpo = self.ambiente()
        self.assertEqual((status, corpo['ferramentas_em_curso']), (200, []))
        self.assertIn('extracao_pdf', corpo)  # the diagnostic of before is all there
        self.assertNotIn('ferramentas_em_curso', self.server.ambiente)  # the start's own copy is not written over
        with self.server.conversas.lock:
            self.server.conversas.ferramentas['alpha', 'c' * 32] = [time.monotonic() - 1900]
        status, corpo = self.ambiente()
        self.assertEqual(status, 200)
        self.assertEqual([(f['caso'], f['conversa']) for f in corpo['ferramentas_em_curso']], [('alpha', 'c' * 32)])
        self.assertGreaterEqual(corpo['ferramentas_em_curso'][0]['segundos'], 1900)


class QuemVeTest(unittest.TestCase):
    """The gate decides who gets the live part of the diagnostic; no route reads the role (test_isolamento_redacoes)."""

    def test_com_contas_so_o_dono_recebe_e_no_servico_hospedado_ninguem(self):
        raiz = Path('.')  # the filter of this operation reads nothing from the disk
        cheia = {'pronto': True, 'python': 'C:/x/python.exe',
                 'ferramentas_em_curso': [{'caso': 'alpha', 'conversa': 'c' * 32, 'segundos': 9}]}
        for papel, ve in (('dono', True), ('reporter', False), ('editor', False), ('leitor', False), ('convidado', False)):
            filtrada = autorizacao.filtrar(raiz, 'local-contas', {'papel': papel, 'casos': ()}, 'ambiente', cheia)
            self.assertEqual('ferramentas_em_curso' in filtrada, ve, papel)
            self.assertEqual(filtrada['python'], cheia['python'], papel)  # as before: the path is hidden in the hosted service only
        for papel in ('dono', 'reporter'):
            self.assertEqual(autorizacao.filtrar(raiz, 'piloto', {'papel': papel, 'casos': ()}, 'ambiente', cheia), {'pronto': True})
        self.assertEqual(autorizacao.filtrar(raiz, 'local', {'papel': 'dono', 'casos': None}, 'ambiente', cheia), cheia)

    def test_a_rota_do_servico_hospedado_nem_monta_a_lista(self):
        """The first lock, without the gate: in the hosted service the route answers the start's diagnostic as it is."""
        import rotas_gestao

        class Conversas:
            def ferramentas_em_curso(self):
                return [{'caso': 'alpha', 'conversa': 'c' * 32, 'segundos': 9}]
        for modo, vai in (('piloto', False), ('local-contas', True), ('local', True)):
            servidor = SimpleNamespace(ambiente={'pronto': True}, modo=modo, conversas=Conversas())
            resposta = rotas_gestao.RotasGestao._gestao(SimpleNamespace(server=servidor), 'ambiente', {}, {})
            self.assertEqual('ferramentas_em_curso' in resposta, vai, modo)
            self.assertEqual(servidor.ambiente, {'pronto': True}, modo)  # never written over


if __name__ == '__main__':
    unittest.main()
