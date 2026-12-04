"""A chamada de ferramenta que termina, ou recebe a vez, depois que a conversa saiu do gerenciador (N2 da Coruja na 4374694), e
o ponto de fecho de uma conversa apagada no meio dele.

Uma consulta ao acervo roda numa thread própria por pedido do provedor e pode durar mais que a execução. O apagamento
definitivo recusa enquanto ela está na conta do gerenciador; passada a conta, ela ainda monta a resposta, e uma segunda chamada
da mesma conversa espera a vez fora da conta (N1). As duas encontram a conversa fora do gerenciador: são descartadas com uma
linha no registro do servidor, sem exceção, sem gravar nada no lugar do que foi apagado e sem mandar nada ao modelo. O ponto de
fecho em curso nesse instante não tem mais o que fechar e não registra falha, e o que esperava fecho debaixo do que foi apagado
é esquecido.

A consulta que termina depois do fim da execução, com a conversa no lugar ou fora da memória (V7 da Tranca, medida em
04/12/2026): a saída dela e o registro da consulta esperavam um ponto de fecho que não vinha mais. A chamada que termina sem
execução em curso na rodada dela fecha ela mesma o que gravou, ainda dentro da conta das ferramentas; a que termina com a
execução em curso não ganha fsync nenhum.

Casos sintéticos, o gerenciador de conversas de verdade e um provedor simulado; sem modelo, rede ou navegador.
"""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apagamento
import codex_apuracao
from codex_apuracao import ACTIVE
import comum
from agente_fluxo_fixture import aguardar_fim, esperar
import test_apagamento_ferramenta as base  # module import: its TestCases are not re-collected here

PEDIDO = {'tool': 'consultar_acervo', 'arguments': {'acao': 'buscar', 'consulta': 'Alfabeto'}, 'turnId': 'turn-fixture'}
DESCARTADA = {'success': False, 'contentItems': [{'type': 'inputText', 'text': codex_apuracao.CHAMADA_DESCARTADA}]}
# The line of the server's log, as the operator's guide (deploy/MONITORAMENTO.md) quotes it with <id>.
LINHA = 'Chamada de ferramenta tardia descartada: a conversa {} não está mais no gerenciador'
GUIA = Path(__file__).resolve().parents[1] / 'deploy/MONITORAMENTO.md'


def pendentes_sob(pasta):
    """What still waits for a closing point under ``pasta``, by the path as written (as ``comum.fechar`` reads it)."""
    raiz = os.path.abspath(pasta)
    with comum._TRAVA_PENDENTES:
        return sorted(p for p in comum._PENDENTES if p == raiz or p.startswith(raiz + os.sep))


class Vez:
    """A lock of the conversation (``tool_lock``, ``trava_fecho``) that tells the test who asks for the turn and who gives it
    back: ``ao_pedir(n)`` right before the n-th request waits, ``ao_devolver(n)`` right after the n-th release."""

    def __init__(self, trava, ao_pedir=None, ao_devolver=None):
        self.trava, self.ao_pedir, self.ao_devolver = trava, ao_pedir, ao_devolver
        self.conta, self.pedidos, self.devolucoes = threading.Lock(), 0, 0

    def __enter__(self):
        with self.conta:
            self.pedidos += 1
            numero = self.pedidos
        if self.ao_pedir:
            self.ao_pedir(numero)
        return self.trava.__enter__()

    def __exit__(self, *erro):
        saida = self.trava.__exit__(*erro)
        with self.conta:
            self.devolucoes += 1
            numero = self.devolucoes
        if self.ao_devolver:
            self.ao_devolver(numero)
        return saida


class ChamadaTardiaTest(unittest.TestCase):
    # The helpers of the tool-in-course tests, borrowed as plain functions: inheriting the class would run its tests again here.
    perguntar = base.FerramentaEmCursoTest.perguntar
    busca_lenta = base.FerramentaEmCursoTest.busca_lenta
    apagar = base.FerramentaEmCursoTest.apagar
    sem_rastro_de_apagamento = base.FerramentaEmCursoTest.sem_rastro_de_apagamento

    def setUp(self):
        self.mortes = []  # a thread that dies of an exception nobody caught: what N2 was
        gancho = patch.object(threading, 'excepthook', lambda args: self.mortes.append(repr(args.exc_value)))
        gancho.start()
        self.addCleanup(gancho.stop)  # the last cleanup to run: the manager's threads end before it
        # After the manager closed and the folder left: what a test leaves waiting on purpose does not stay in the process.
        self.addCleanup(lambda: comum.esquecer_pendentes(self.root))
        base.FerramentaEmCursoTest.setUp(self)

    def fim(self, identificador):
        """The end of the execution, and of its closing point. That point runs after the state says it ended, out of the
        manager's lock, and writes the closing copies inside the item: a deletion confirmed in that moment answers that the
        content changed, and a test that deletes right after the end would fail by it now and then."""
        conversa = aguardar_fim(self.manager, identificador)
        pasta, rodada = self.pastas(identificador)
        correntes = [pasta / 'conversa.json', pasta / 'api_historico.json', rodada / 'saidas/codex_fluxo_estado.json']

        def fechada():
            try:
                return all(comum.copia_de_fecho(c).read_bytes() == c.read_bytes() for c in correntes if c.is_file())
            except OSError:  # a copy that is not there yet, or that is being replaced right now
                return False
        esperar(fechada, 30, 'O ponto de fecho do fim da execução não terminou.')
        return conversa

    def pastas(self, identificador):
        """(the conversation's folder, its round's): the two roots the deletion of the conversation takes."""
        return self.manager._path(identificador), self.manager.contexts[identificador]['run']

    def parar_e_mandar_a_lixeira(self, identificador):
        self.manager.cancelar(identificador)
        self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
        return self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': identificador})['item']

    def resposta(self, numero):
        """What the provider's layer got for the request; with none, the test fails saying what killed the thread."""
        rpc = self.manager.rpc
        with rpc.answers:
            chegou = rpc.answers.wait_for(lambda: any(m['id'] == numero for m in rpc.sent), timeout=10)
        self.assertEqual(self.mortes, [])
        self.assertTrue(chegou, f'O pedido {numero} ficou sem resposta.')
        return next(m for m in rpc.sent if m['id'] == numero)

    @contextmanager
    def espias(self):
        """What the closing points do meanwhile. ``fechados``: each ``comum.fechar``, with the folder and how many NOVO files
        it took to the disk; ``na_conta``: whether a tool call was in the manager's count at each of them;
        ``sincronizados``: each eventos.jsonl flushed, with the type of its last event then; ``conversas``: each closing
        point of a conversation, by its id."""
        visto = SimpleNamespace(fechados=[], na_conta=[], sincronizados=[], conversas=[])
        fechar, sincronizar, da_conversa = comum.fechar, comum.sincronizar, self.manager._fechar

        def fechar_e_anotar(pasta):
            visto.na_conta.append(bool(self.manager.ferramentas))
            quantos = fechar(pasta)
            visto.fechados.append((Path(pasta), quantos))
            return quantos

        def sincronizar_e_anotar(caminho):
            linhas = Path(caminho).read_text(encoding='utf-8').splitlines() if Path(caminho).is_file() else []
            visto.sincronizados.append((Path(caminho), json.loads(linhas[-1])['tipo'] if linhas else None))
            return sincronizar(caminho)

        def da_conversa_e_anotar(identificador, *args, **kwargs):
            visto.conversas.append(identificador)
            return da_conversa(identificador, *args, **kwargs)
        with patch.object(comum, 'fechar', fechar_e_anotar), patch.object(comum, 'sincronizar', sincronizar_e_anotar), \
                patch.object(self.manager, '_fechar', da_conversa_e_anotar):
            yield visto

    def parada_com_pedido_vivo(self, entrou, numero):
        """A question whose slow search, asked by the provider, is still running after the execution ended, with the closing
        point of that end done: (the conversation's id, its folder, its round's)."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': f'c{numero}'}, request=numero)
        self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
        self.manager.cancelar(identificador)
        self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
        self.assertEqual(pendentes_sob(rodada), [])  # the closing point of the end took what there was
        return identificador, conversa, rodada

    def complementar(self, identificador):
        """Another question in the same conversation, in course: its new round."""
        self.manager.perguntar({'caso': 'alpha', 'conversa': identificador, 'pergunta': 'Complemento técnico sintético.'})
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE)
        self.assertEqual(meta()['estado'], 'executando', meta().get('situacao'))
        return self.manager.contexts[identificador]['run']

    def nada_no_lugar(self, *pastas):
        for pasta in pastas:
            self.assertFalse(pasta.exists(), pasta)
            self.assertEqual(pendentes_sob(pasta), [])
        self.sem_rastro_de_apagamento()
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.mortes, [])

    # --- the late call ---------------------------------------------------------------------------------------------------

    def test_duas_chamadas_no_pior_momento_sao_descartadas_sem_excecao_e_nada_e_recriado(self):
        """c1 of the Coruja's probe: the second call waits its turn outside the count, and the deletion goes through when the
        first one has lowered the count and still holds the turn."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, rpc = self.manager.contexts[identificador], self.manager.rpc
        segunda_espera, baixou, seguir = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(seguir.set)
        # The first call asks for the turn twice (_request, then ferramenta); the third request is the second call's.
        contexto['tool_lock'] = Vez(contexto['tool_lock'], ao_pedir=lambda numero: numero == 3 and segunda_espera.set())
        verdadeira, vezes = codex_apuracao.para_o_modelo, []

        def depois_da_conta(*args, **kwargs):  # _request calls it with the count already down and the turn still held
            vezes.append(1)
            if len(vezes) == 1:
                baixou.set()
                seguir.wait(60)
            return verdadeira(*args, **kwargs)
        with self.busca_lenta() as (entrou, soltar), patch.object(codex_apuracao, 'para_o_modelo', depois_da_conta):
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=81)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c2'}, request=82)
            self.assertTrue(segunda_espera.wait(30), 'A segunda chamada não chegou à espera da vez.')
            self.assertEqual(len(self.manager.ferramentas['alpha', identificador]), 1)  # N1: it waits outside the count
            item = self.parar_e_mandar_a_lixeira(identificador)
            soltar.set()
            self.assertTrue(baixou.wait(30), 'A primeira chamada não terminou.')
            self.assertEqual(self.manager.ferramentas, {})
            # What the first call wrote after the closing point of its turn's end, the call closed itself (V7). What a
            # closing point that failed leaves waiting (``comum.fechar`` puts it back) has no other one to come either.
            self.assertEqual(pendentes_sob(rodada), [])
            sobra = rodada / 'saidas' / 'codex_ferramenta_0001.json'
            self.assertTrue(sobra.is_file())
            comum.pendente_de_fecho(sobra)
            self.assertEqual(pendentes_sob(rodada), [os.path.abspath(sobra)])
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                self.assertEqual(self.apagar(item)['estado'], 'apagado')
                self.assertEqual(pendentes_sob(rodada), [])  # no closing point of it ever comes: forgotten by the deletion
                seguir.set()
                respostas = [self.resposta(81)['result'], self.resposta(82)['result']]
        # Neither goes to the model: not what the first one read from what was deleted meanwhile, nor anything of the second.
        self.assertEqual(respostas, [DESCARTADA, DESCARTADA])
        self.assertEqual(len(registro.output), 2, registro.output)  # one line each, and no failure line with them
        for linha in registro.output:
            self.assertIn(LINHA.format(identificador), linha)
            self.assertNotIn('tinha falhado', linha)
        self.nada_no_lugar(conversa, rodada)

    def test_chamada_que_falha_tarde_e_descartada_sem_aviso_e_sem_falha_no_registro(self):
        """c2 of the Coruja's probe: the call fails late, and the deletion goes through after it lowered the count and before
        the notice ``_request`` would write in the conversation."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, rpc = self.manager.contexts[identificador], self.manager.rpc
        baixou, seguir = threading.Event(), threading.Event()
        self.addCleanup(seguir.set)

        def devolveu(numero):  # the second release is the one of _request: the count is down, the failure not yet handled
            if numero == 2:
                baixou.set()
                seguir.wait(60)
        contexto['tool_lock'] = Vez(contexto['tool_lock'], ao_devolver=devolveu)
        with self.busca_lenta(RuntimeError('falha tardia sintética ao ler arquivo_sintetico.txt')) as (entrou, soltar):
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=91)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            item = self.parar_e_mandar_a_lixeira(identificador)
            soltar.set()
            self.assertTrue(baixou.wait(30), 'A chamada não falhou.')
            self.assertEqual(self.manager.ferramentas, {})
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                self.assertEqual(self.apagar(item)['estado'], 'apagado')
                seguir.set()
                self.assertEqual(self.resposta(91)['result'], DESCARTADA)
        self.assertEqual(len(registro.output), 1, registro.output)  # the discard, and no "falha da conversa" before it
        self.assertIn(LINHA.format(identificador), registro.output[0])
        self.assertIn('A chamada tinha falhado (RuntimeError).', registro.output[0])
        self.assertNotIn('arquivo_sintetico', registro.output[0])  # the type of the failure, never its message
        self.nada_no_lugar(conversa, rodada)

    def test_o_apagamento_que_chega_durante_o_aviso_da_falha_espera_o_aviso(self):
        """The look at the manager and the notice are one step: a deletion asked for between them waits for the notice,
        and then answers that the content changed. Until 04/12/2026 it went through there, and the notice died of the
        KeyError of the id (c2 of the Coruja's probe, hooked where she hooked it)."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        rpc, falha, saida = self.manager.rpc, RuntimeError('falha tardia sintética'), {}
        terminou, verdadeira = threading.Event(), codex_apuracao.registrar_falha

        def apagar_agora():
            try:
                saida['estado'] = self.apagar(item, confirmacao)['estado']
            except ValueError as exc:
                saida['recusa'] = str(exc)
            finally:
                terminou.set()
        apagador = threading.Thread(target=apagar_agora, daemon=True)

        def antes_do_aviso(exc, *args, **kwargs):  # between the look at the manager and the notice
            if exc is falha:
                apagador.start()
                saida['apagou_antes_do_aviso'] = terminou.wait(.5)
            return verdadeira(exc, *args, **kwargs)
        with self.busca_lenta(falha) as (entrou, soltar), patch.object(codex_apuracao, 'registrar_falha', antes_do_aviso):
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=92)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            item = self.parar_e_mandar_a_lixeira(identificador)
            confirmacao = apagamento.alcance(self.root, item['id'])['confirmacao']
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(92)['result']
            self.assertTrue(terminou.wait(30), 'O apagamento não respondeu.')
        self.assertIs(saida['apagou_antes_do_aviso'], False)
        self.assertRegex(saida.get('recusa', ''), 'mudou desde a conferência')  # the notice is in what would be deleted
        self.assertNotEqual(resposta, DESCARTADA)  # the conversation was there: the failure is answered as before
        self.assertFalse(resposta['success'])
        self.assertEqual(len(registro.output), 1, registro.output)
        self.assertIn('falha da conversa', registro.output[0])
        eventos = self.manager.contexts[identificador]['events']
        self.assertEqual(sum(e['tipo'] == 'aviso' and e['dados'].get('ref') in registro.output[0] for e in eventos), 1)
        self.assertEqual(self.mortes, [])
        self.assertTrue(conversa.is_dir() and rodada.is_dir())
        self.sem_rastro_de_apagamento()

    def test_chamada_que_termina_com_a_conversa_fora_da_memoria_e_descartada_e_a_conversa_fica_no_disco(self):
        """The other way out of the manager: an idle context dropped from memory (CONF-03) with the call still running."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        rpc = self.manager.rpc
        with self.busca_lenta() as (entrou, soltar):
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=51)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            self.manager.cancelar(identificador)
            self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
            with self.manager.lock:
                self.assertTrue(self.manager._descartavel(self.manager.contexts[identificador]))  # nothing in course, it says
                del self.manager.contexts[identificador]
            with self.espias() as visto, self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                self.assertEqual(self.resposta(51)['result'], DESCARTADA)
        self.assertEqual(len(registro.output), 1, registro.output)
        self.assertIn(LINHA.format(identificador), registro.output[0])
        self.assertIn('A chamada tinha falhado (KeyError).', registro.output[0])  # it had no context to record its event in
        # V7: discarded, and what it wrote in its round (its output and the query's record) reaches the disk all the same,
        # with the call still in the count; the conversation is not in the manager, and has no closing point to make.
        self.assertEqual((visto.fechados, visto.na_conta, visto.conversas), ([(rodada, 2)], [True], []))
        self.assertEqual(pendentes_sob(rodada), [])
        esperar(lambda: not self.manager.ferramentas, 30, 'A conta das ferramentas não baixou.')
        self.assertEqual(self.mortes, [])
        self.assertTrue((conversa / 'conversa.json').is_file())  # out of memory, not deleted: it opens again from the disk
        self.assertTrue(rodada.is_dir())
        self.assertEqual(self.manager.eventos(identificador)['conversa']['id'], identificador)

    def test_pedido_de_conversa_ausente_e_descartado_na_entrada_e_o_que_nao_e_ferramenta_segue_recusado(self):
        identificador, ausente = self.perguntar(), 'f' * 32
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.manager._request(ausente, {'id': 61, 'method': 'item/tool/call', 'params': {**PEDIDO, 'callId': 'c1'}})
        self.assertEqual(self.resposta(61)['result'], DESCARTADA)
        self.assertEqual(len(registro.output), 1, registro.output)
        self.assertIn(LINHA.format(ausente), registro.output[0])
        self.assertNotIn('tinha falhado', registro.output[0])
        # The line the operator's guide quotes is this one.
        self.assertIn(LINHA.format('<id>'), ' '.join(GUIA.read_text(encoding='utf-8').split()))
        # A tool that is not the authorized one fails before the conversation is looked up: discarded all the same.
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.manager._request(ausente, {'id': 62, 'method': 'item/tool/call',
                                            'params': {**PEDIDO, 'tool': 'outra_ferramenta', 'callId': 'c2'}})
        self.assertEqual(self.resposta(62)['result'], DESCARTADA)
        self.assertEqual(len(registro.output), 1, registro.output)
        self.assertIn('A chamada tinha falhado (ValueError).', registro.output[0])
        # Any other request is refused as before; its notice is written only where there is a conversation to keep it.
        with self.assertNoLogs('vlado.conversas', 'WARNING'):
            self.manager._request(ausente, {'id': 63, 'method': 'item/outro/pedido', 'params': {}})
            self.manager._request(identificador, {'id': 64, 'method': 'item/outro/pedido', 'params': {}})
        self.assertEqual([self.resposta(numero)['error']['code'] for numero in (63, 64)], [-32601, -32601])
        avisos = [e['dados']['mensagem'] for e in self.manager.contexts[identificador]['events'] if e['tipo'] == 'aviso']
        self.assertEqual(sum('Solicitação não suportada recusada' in aviso for aviso in avisos), 1)
        self.assertEqual(self.manager.ferramentas, {})
        self.assertFalse((self.root / 'conversas' / ausente).exists())
        self.assertEqual(self.mortes, [])

    # --- the closing point of the late call (V7) -------------------------------------------------------------------------

    def test_chamada_que_termina_depois_do_fim_da_execucao_fecha_o_que_gravou_e_a_conversa(self):
        """The conversation is in the manager, its execution ended, and the search ends after that: what it writes waited
        for a closing point that never came (the end's had passed, and a new question closes its own round only)."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, 71)
            with self.espias() as visto, self.assertNoLogs('vlado.conversas', 'WARNING'):
                soltar.set()
                resposta = self.resposta(71)['result']
        self.assertTrue(resposta['success'])  # the conversation is in its place: the call is answered as before
        self.assertTrue((rodada / 'saidas/codex_ferramenta_0001.json').is_file())
        self.assertEqual(len(list((rodada / 'saidas/consultas_sqlite').glob('*.json'))), 1)
        # The call's own closing point takes the two to the disk; then the conversation's, which finds nothing left of them.
        self.assertEqual(visto.fechados, [(rodada, 2), (rodada, 0)])
        self.assertEqual(visto.na_conta, [True, True])  # in the count: the definitive deletion refuses until it is done
        self.assertEqual(visto.conversas, [identificador])
        self.assertEqual(visto.sincronizados, [(conversa / 'eventos.jsonl', 'ferramenta')])  # the event the call left
        self.assertEqual(pendentes_sob(rodada), [])
        for corrente in (conversa / 'conversa.json', rodada / 'saidas/codex_fluxo_estado.json'):
            self.assertEqual(comum.copia_de_fecho(corrente).read_bytes(), corrente.read_bytes(), corrente.name)
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.mortes, [])

    def test_chamada_que_termina_dentro_de_outra_rodada_fecha_a_rodada_dela_e_nao_a_conversa(self):
        """The person asks again while the search of the round before is still running, and it ends inside the new round:
        the execution in course closes the conversation at its own points, and the old round has none to come."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, 72)
            nova = self.complementar(identificador)
            self.assertNotEqual(nova, rodada)
            with self.espias() as visto:
                soltar.set()
                self.resposta(72)
        self.assertEqual((visto.fechados, visto.na_conta), ([(rodada, 2)], [True]))
        self.assertEqual(visto.conversas, [])
        self.assertEqual(pendentes_sob(rodada), [])
        self.assertEqual(self.mortes, [])

    def test_chamada_que_termina_com_a_execucao_em_curso_nao_ganha_ponto_de_fecho(self):
        """The call of every day: the stage's closing point, or the end's, comes after it. No fsync of its own."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        with self.espias() as visto:
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=73)
            self.assertTrue(self.resposta(73)['result']['success'])
        self.assertEqual((visto.fechados, visto.sincronizados, visto.conversas), ([], [], []))
        self.assertEqual(len(pendentes_sob(rodada)), 2)  # its output and the query's record wait for the stage's
        self.manager.cancelar(identificador)
        self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
        self.assertEqual(pendentes_sob(rodada), [])

    def test_chamada_recusada_depois_do_fim_nao_fecha_a_conversa_de_novo(self):
        """A call that arrives after the end is refused and writes nothing in its round: no closing point for it."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        self.manager.cancelar(identificador)
        self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
        with self.espias() as visto:
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=74)
            self.assertFalse(self.resposta(74)['result']['success'])
        self.assertEqual(visto.fechados, [(rodada, 0)])  # it looked: nothing of its round was waiting
        self.assertEqual((visto.sincronizados, visto.conversas), ([], []))
        self.assertEqual(list((rodada / 'saidas').glob('codex_ferramenta_*.json')), [])
        self.assertEqual(self.mortes, [])

    def tardia_com_fecho_que_falha(self, numero, falha):
        """The late call whose own closing point fails with ``falha``: (the id, the round, the answer, the log's lines)."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, numero)
            with patch.object(comum, 'fechar', side_effect=falha), self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(numero)['result']
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.mortes, [])
        return identificador, rodada, resposta, registro.output

    def test_ponto_de_fecho_tardio_que_o_disco_recusa_nao_esconde_a_resposta_e_diz_o_erro_sem_o_caminho(self):
        falha = OSError(errno.EIO, 'Input/output error', str(self.root / 'execucoes/alpha/arquivo_sintetico.json'))
        identificador, rodada, resposta, linhas = self.tardia_com_fecho_que_falha(75, falha)
        self.assertTrue(resposta['success'])  # what the call returned goes to the provider all the same
        self.assertEqual(linhas, ['WARNING:vlado.conversas:Ponto de fecho da chamada de ferramenta tardia não gravado na '
                                  f'conversa {identificador} (OSError (EIO)).'])
        self.assertEqual(len(pendentes_sob(rodada)), 2)  # still waiting: a resumption of the round closes them

    def test_ponto_de_fecho_tardio_que_falha_por_outro_erro_tambem_nao_levanta(self):
        identificador, rodada, resposta, linhas = self.tardia_com_fecho_que_falha(76, RuntimeError('falha sintética'))
        self.assertTrue(resposta['success'])
        self.assertEqual(linhas, ['WARNING:vlado.conversas:Ponto de fecho da chamada de ferramenta tardia não gravado na '
                                  f'conversa {identificador} (RuntimeError: falha sintética).'])

    def test_quem_fecha_o_que_ao_fim_da_chamada(self):
        """The decision of the late closing point, row by row, on a conversation whose execution ended: the round the call
        wrote in is closed by the call unless an execution of that same round is in course, and the conversation only when
        it is in the manager with nothing in course."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        self.manager.cancelar(identificador)
        self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
        contexto, espera = self.manager.contexts[identificador], rodada / '00_pergunta_original.md'
        self.assertTrue(espera.is_file())
        encerrada, outra = contexto['meta']['estado'], rodada.with_name('rodada_sintetica_de_depois')
        linhas = [  # busy, the state and the round of the context -> what comum.fechar took, and the conversations closed
            ('parada na mesma rodada', False, encerrada, rodada, [(rodada, 1), (rodada, 0)], [identificador]),
            ('ocupada na mesma rodada', True, encerrada, rodada, [], []),
            ('em curso na mesma rodada', False, 'executando', rodada, [], []),
            ('em curso em outra rodada', True, 'executando', outra, [(rodada, 1)], []),
            ('parada em outra rodada', False, encerrada, outra, [(rodada, 1), (outra, 0)], [identificador]),
            ('parada e sem rodada', False, encerrada, None, [(rodada, 1)], [identificador]),
        ]
        for nome, ocupada, estado, do_contexto, fechados, conversas in linhas:
            with self.subTest(linha=nome):
                comum.pendente_de_fecho(espera)  # what the call left waiting in its round
                with patch.dict(contexto, {'busy': ocupada, 'run': do_contexto}), \
                        patch.dict(contexto['meta'], {'estado': estado}), self.espias() as visto:
                    self.manager._fechar_tardia(identificador, rodada)
                self.assertEqual((visto.fechados, visto.conversas), (fechados, conversas))
        with self.subTest(linha='fora do gerenciador'):
            comum.pendente_de_fecho(espera)
            with patch.dict(self.manager.contexts), self.espias() as visto:
                del self.manager.contexts[identificador]
                self.manager._fechar_tardia(identificador, rodada)
            self.assertEqual((visto.fechados, visto.conversas), ([(rodada, 1)], []))
        self.assertEqual(pendentes_sob(rodada), [])

    def test_chamada_sem_rodada_nao_tem_o_que_fechar(self):
        with self.espias() as visto, self.assertNoLogs('vlado.conversas', 'WARNING'):
            self.manager._fechar_tardia('f' * 32, None)
        self.assertEqual((visto.fechados, visto.conversas), ([], []))

    # --- the closing point -----------------------------------------------------------------------------------------------

    def test_o_ponto_de_fecho_de_uma_conversa_apagada_no_meio_nao_registra_falha_nem_recria_nada(self):
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto = self.manager.contexts[identificador]
        item = self.parar_e_mandar_a_lixeira(identificador)
        # The line of before stays for what is a failure: a copy that is not written, with the conversation in its place.
        with patch.object(comum, 'gravar_fecho', side_effect=OSError(errno.ENOSPC, 'No space left on device')), \
                self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.manager._fechar(identificador)
        self.assertEqual(len(registro.output), 1, registro.output)
        self.assertIn('Ponto de fecho da conversa não gravado', registro.output[0])
        # Two closing points on their way when the conversation is deleted: one held in its first step, one waiting its turn.
        entrou, segundo_espera, soltar = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(soltar.set)
        contexto['trava_fecho'] = Vez(threading.Lock(), ao_pedir=lambda numero: numero == 2 and segundo_espera.set())
        verdadeira, tentativas = comum.sincronizar, []

        def presa(caminho):
            if Path(caminho).name == 'eventos.jsonl' and Path(caminho).parent.name == identificador:
                tentativas.append(1)
                if len(tentativas) == 1:
                    entrou.set()
                    soltar.wait(60)
            return verdadeira(caminho)
        pontos = [threading.Thread(target=self.manager._fechar, args=(identificador,), daemon=True) for _ in range(2)]
        with patch.object(comum, 'sincronizar', presa), self.assertNoLogs('vlado.conversas', 'WARNING'):
            pontos[0].start()
            self.assertTrue(entrou.wait(30), 'O ponto de fecho não começou.')
            pontos[1].start()
            self.assertTrue(segundo_espera.wait(30), 'O segundo ponto de fecho não chegou à espera da vez.')
            self.assertEqual(self.apagar(item)['estado'], 'apagado')
            self.assertIs(contexto.get('apagada'), True)  # the mark the deletion leaves in the context it takes out
            self.assertNotIn(identificador, self.manager.contexts)
            soltar.set()
            for ponto in pontos:
                ponto.join(30)
                self.assertFalse(ponto.is_alive())
        self.assertEqual(len(tentativas), 1)  # the one that waited its turn did not even try
        self.nada_no_lugar(conversa, rodada)


class EsquecerPendentesTest(unittest.TestCase):
    def test_esquece_o_que_esta_debaixo_da_pasta_e_nada_alem_dela(self):
        with comum._TRAVA_PENDENTES:
            dos_outros = set(comum._PENDENTES)  # of other tests of this process: none of them is touched
        with tempfile.TemporaryDirectory() as temp:
            raiz = Path(temp)
            self.addCleanup(comum.esquecer_pendentes, raiz)  # a failed test leaves nothing of its own behind
            rodada = raiz / 'execucoes/alpha/rodada_1'
            de_dentro = [rodada / 'saidas/codex_ferramenta_0001.json', rodada / 'sintetico.json']
            de_fora = [raiz / 'execucoes/alpha/rodada_10/saidas/codex_ferramenta_0001.json',  # a name that starts the same
                       raiz / 'execucoes/alpha/rodada_1.json', raiz / 'execucoes/beta/rodada_1/sintetico.json']
            for caminho in de_dentro + de_fora:  # no file is needed: nothing here touches the disk
                comum.pendente_de_fecho(caminho)
            self.assertEqual(comum.esquecer_pendentes(rodada), 2)
            self.assertEqual(pendentes_sob(raiz), sorted(os.path.abspath(c) for c in de_fora))
            self.assertEqual(comum.esquecer_pendentes(str(rodada)), 0)  # nothing left of it; a path in text is accepted
            self.assertEqual(comum.esquecer_pendentes(raiz / 'execucoes/alpha/rodada_1.json'), 1)  # the pending file itself
            self.assertEqual(comum.esquecer_pendentes(raiz / 'pasta_que_nao_existe'), 0)
            self.assertEqual(comum.esquecer_pendentes(raiz), 2)
            self.assertEqual(pendentes_sob(raiz), [])
        with comum._TRAVA_PENDENTES:
            self.assertEqual(set(comum._PENDENTES), dos_outros)


if __name__ == '__main__':
    unittest.main()
