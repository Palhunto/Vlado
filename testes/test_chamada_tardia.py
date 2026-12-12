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

A consulta que termina, ou recebe a vez, depois que a pessoa mandou outra pergunta na mesma conversa (cena D da Tranca, medida
em 04/12/2026; decisão do Maestro): a chamada pertence à rodada em que foi pedida. Fora dela é descartada com uma linha no
registro, e nada dela entra na rodada nova: nem ação contada, nem número de saída, nem passagem, leitura ou evento, nem o
aviso da falha dela. O registro bruto da consulta que chegou a rodar fica na rodada dela.

Casos sintéticos, o gerenciador de conversas de verdade e um provedor simulado; sem modelo, rede ou navegador.
"""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import re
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
from agente_fluxo_fixture import aguardar_fim, esperar, PRAZO_DA_PREPARACAO_S
import test_apagamento_ferramenta as base  # module import: its TestCases are not re-collected here

PEDIDO = {'tool': 'consultar_acervo', 'arguments': {'acao': 'buscar', 'consulta': 'Alfabeto'}, 'turnId': 'turn-fixture'}
DESCARTADA = {'success': False, 'contentItems': [{'type': 'inputText', 'text': codex_apuracao.CHAMADA_DESCARTADA}]}
# The line of the server's log, as the operator's guide (deploy/MONITORAMENTO.md) quotes it with <id>.
LINHA = 'Chamada de ferramenta tardia descartada: a conversa {} não está mais no gerenciador'
# The same for the call of a round the conversation has left: the conversation's id and the round's name.
DESCARTADA_DE_OUTRA = {'success': False,
                       'contentItems': [{'type': 'inputText', 'text': codex_apuracao.CHAMADA_DE_OUTRA_RODADA}]}
LINHA_DE_OUTRA = 'Chamada de ferramenta tardia descartada: a conversa {} já está em outra rodada (a chamada era da rodada {})'
GUIA = Path(__file__).resolve().parents[1] / 'deploy/MONITORAMENTO.md'
# The two lines of a closing point the disk refused, as the guide quotes them, and the search it gives for both.
FECHO_DA_CONVERSA = 'falha da conversa (ref <ref>): Ponto de fecho da conversa não gravado: <erro>'
FECHO_TARDIO = 'Ponto de fecho da chamada de ferramenta tardia não gravado na conversa <id> (<erro>)'
TERMO_DA_BUSCA = 'Ponto de fecho'
BUSCA_DO_FECHO = f'docker compose logs vlado | grep "{TERMO_DA_BUSCA}"'


def guia_numa_linha():
    return ' '.join(GUIA.read_text(encoding='utf-8').split())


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

    @contextmanager
    def presa(self, nome):
        """``codex_apuracao.<nome>`` (the reading of a passage, the coverage) held until ``soltar``, as ``busca_lenta``
        holds the search."""
        entrou, soltar, verdadeira = threading.Semaphore(0), threading.Event(), getattr(codex_apuracao, nome)
        self.addCleanup(soltar.set)  # a failed test never leaves a thread waiting

        def lenta(*args, **kwargs):
            entrou.release()
            if not soltar.wait(60):
                raise AssertionError('A consulta lenta não foi solta pelo teste.')
            return verdadeira(*args, **kwargs)
        with patch.object(codex_apuracao, nome, lenta):
            yield entrou, soltar

    def da_rodada_em_curso(self, identificador):
        """What a call of the round before must leave as it is in the round in course: the actions and the readings of its
        stage, its output number, its passages and references, the conversation's events, and its tool outputs."""
        contexto = self.manager.contexts[identificador]
        fluxo = contexto['pipeline']
        return {'acoes': list(fluxo.actions), 'todas_as_acoes': list(fluxo.all_actions), 'leituras': sorted(fluxo.reads),
                'numero_de_saida': contexto['tool_number'], 'passagens': dict(contexto['passages']),
                'referencias': dict(contexto['references']), 'eventos': len(contexto['events']),
                'saidas': sorted(p.name for p in (contexto['run'] / 'saidas').glob('codex_ferramenta_*.json')),
                'consultas': len(list((contexto['run'] / 'saidas/consultas_sqlite').glob('*.json')))}

    def uma_linha_de_outra_rodada(self, linhas, identificador, rodada, falhou=None):
        self.assertEqual(len(linhas), 1, linhas)
        self.assertIn(LINHA_DE_OUTRA.format(identificador, rodada.name), linhas[0])
        self.assertIn('O resultado não vai ao modelo.', linhas[0])
        if falhou:
            self.assertIn(f'A chamada tinha falhado ({falhou}).', linhas[0])
        else:
            self.assertNotIn('tinha falhado', linhas[0])

    def complementar(self, identificador):
        """Another question in the same conversation, in course: its new round."""
        self.manager.perguntar({'caso': 'alpha', 'conversa': identificador, 'pergunta': 'Complemento técnico sintético.'})
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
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
        # It had no context to record its event in: that is the absence itself, and the line does not call it a failure of
        # the call (until 04/12/2026 it said «A chamada tinha falhado (KeyError)»).
        self.assertNotIn('tinha falhado', registro.output[0])
        # V7: discarded, and what it wrote in its round (its output and the query's record) reaches the disk all the same,
        # with the call still in the count; the conversation is not in the manager, and has no closing point to make.
        self.assertEqual((visto.fechados, visto.na_conta, visto.conversas), ([(rodada, 2)], [True], []))
        self.assertEqual(pendentes_sob(rodada), [])
        esperar(lambda: not self.manager.ferramentas, 30, 'A conta das ferramentas não baixou.')
        self.assertEqual(self.mortes, [])
        self.assertTrue((conversa / 'conversa.json').is_file())  # out of memory, not deleted: it opens again from the disk
        self.assertTrue(rodada.is_dir())
        self.assertEqual(self.manager.eventos(identificador)['conversa']['id'], identificador)

    def fora_da_memoria_com_busca_que_falha(self, numero, falha):
        """The conversation dropped from memory by hand with its search still running, which then raises what ``falha``
        makes of the conversation's id: (the id, the answer, the log's lines)."""
        identificador = self.perguntar()
        with self.busca_lenta(falha(identificador)) as (entrou, soltar):
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': f'c{numero}'}, request=numero)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            self.manager.cancelar(identificador)
            self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
            with self.manager.lock:
                del self.manager.contexts[identificador]
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(numero)['result']
        esperar(lambda: not self.manager.ferramentas, 30, 'A conta das ferramentas não baixou.')
        self.assertEqual(self.mortes, [])
        return identificador, resposta, registro.output

    def test_falha_de_verdade_com_a_conversa_fora_da_memoria_segue_dita_na_linha(self):
        """Only the KeyError of the conversation's own id is its absence: a KeyError of something else is a failure of the
        call, said in the line by its type and never by its text."""
        identificador, resposta, linhas = self.fora_da_memoria_com_busca_que_falha(
            52, lambda identificador: KeyError('campo_sintetico'))
        self.assertEqual(resposta, DESCARTADA)
        self.assertEqual(len(linhas), 1, linhas)
        self.assertIn(LINHA.format(identificador), linhas[0])
        self.assertIn('A chamada tinha falhado (KeyError).', linhas[0])
        self.assertNotIn('campo_sintetico', linhas[0])

    def test_erro_de_outro_tipo_com_o_id_da_conversa_no_texto_nao_passa_por_ausencia(self):
        identificador, resposta, linhas = self.fora_da_memoria_com_busca_que_falha(53, RuntimeError)
        self.assertEqual(resposta, DESCARTADA)
        self.assertEqual(len(linhas), 1, linhas)
        self.assertIn(LINHA.format(identificador), linhas[0])
        self.assertIn('A chamada tinha falhado (RuntimeError).', linhas[0])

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
        the execution in course closes the conversation at its own points, and the old round has none to come. The call
        is discarded there (cena D, below); the record of the query that did run stays in its round, and is closed."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, 72)
            nova = self.complementar(identificador)
            self.assertNotEqual(nova, rodada)
            with self.espias() as visto, self.assertLogs('vlado.conversas', 'WARNING'):
                soltar.set()
                self.resposta(72)
        self.assertEqual((visto.fechados, visto.na_conta), ([(rodada, 1)], [True]))
        self.assertEqual(visto.conversas, [])
        self.assertEqual(pendentes_sob(rodada), [])
        self.assertEqual(len(list((rodada / 'saidas/consultas_sqlite').glob('*.json'))), 1)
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
        # The line the operator's guide quotes is this one, and the search the guide gives finds it.
        self.assertEqual(linhas[0], 'WARNING:vlado.conversas:'
                         + FECHO_TARDIO.replace('<id>', identificador).replace('<erro>', 'OSError (EIO)') + '.')
        self.assertIn(f'`{FECHO_TARDIO}`', guia_numa_linha())
        self.assertIn(f'`{BUSCA_DO_FECHO}`', guia_numa_linha())
        self.assertIn(TERMO_DA_BUSCA, linhas[0])
        # The example the guide gives of what stands for <erro> is what the code writes for a full disk.
        cheio = comum.descrever_excecao(OSError(errno.ENOSPC, 'No space left on device', str(self.root / 'sintetico.json')))
        self.assertEqual(cheio, 'OSError (ENOSPC)')
        self.assertIn(f'(`{cheio}`)', guia_numa_linha())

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

    # --- the call of a round the conversation has left (cena D) ----------------------------------------------------------

    def test_busca_que_termina_dentro_de_outra_rodada_e_descartada_e_nada_dela_entra_na_rodada_nova(self):
        """Measured 04/12/2026: the follow-up is accepted with the search of the round before still running, and that
        search ended inside the new round. Its action counted in the stage in course there, the new round's output number
        went from 0 to 1 (the output itself in the old round's folder), and an event of it entered the conversation."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, 81)
            nova = self.complementar(identificador)
            antes = self.da_rodada_em_curso(identificador)
            self.assertEqual((antes['acoes'], antes['numero_de_saida'], antes['passagens'], antes['saidas']), ([], 0, {}, []))
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(81)['result']
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)  # nothing of what it read from the old round goes to the model
        self.assertNotEqual(DESCARTADA_DE_OUTRA, DESCARTADA)  # the conversation was not deleted, and the answer does not say so
        self.uma_linha_de_outra_rodada(registro.output, identificador, rodada)
        self.assertEqual(self.da_rodada_em_curso(identificador), antes)
        # No output anywhere: the number it would take is the new round's. The raw record of the query stays, in its round.
        self.assertEqual(list((rodada / 'saidas').glob('codex_ferramenta_*.json')), [])
        self.assertEqual(len(list((rodada / 'saidas/consultas_sqlite').glob('*.json'))), 1)
        self.assertEqual(self.manager.contexts[identificador]['meta']['estado'], 'executando')  # the new round goes on
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.mortes, [])
        # The line the operator's guide quotes is this one.
        self.assertIn(LINHA_DE_OUTRA.format('<id>', '<rodada>'), ' '.join(GUIA.read_text(encoding='utf-8').split()))

    def test_chamada_que_recebe_a_vez_em_outra_rodada_nao_roda_nela(self):
        """A second call of the round before waits its turn behind the slow one, outside the count (N1), and gets it after
        the person asked again: it ran whole as a call of the new round (its index searched, its number, its action). It
        is discarded without waiting for the turn of the new round either, which a call of that round may hold for long."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, rpc = self.manager.contexts[identificador], self.manager.rpc
        segunda_espera = threading.Event()
        # The first call asks for the turn twice (_request, then ferramenta); the third request is the second call's.
        contexto['tool_lock'] = Vez(contexto['tool_lock'], ao_pedir=lambda numero: numero == 3 and segunda_espera.set())
        with self.busca_lenta() as (entrou, soltar):
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=82)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c2'}, request=83)
            self.assertTrue(segunda_espera.wait(30), 'A segunda chamada não chegou à espera da vez.')
            self.manager.cancelar(identificador)
            self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
            self.complementar(identificador)
            antes = self.da_rodada_em_curso(identificador)
            self.assertNotIsInstance(contexto['tool_lock'], Vez)  # the new round has a turn of its own
            with contexto['tool_lock'], self.assertLogs('vlado.conversas', 'WARNING') as registro:  # that turn, taken
                soltar.set()
                respostas = [self.resposta(82)['result'], self.resposta(83)['result']]
            self.assertFalse(entrou.acquire(blocking=False))  # the one that waited searched nothing, in either round
        self.assertEqual(respostas, [DESCARTADA_DE_OUTRA, DESCARTADA_DE_OUTRA])
        self.assertEqual(len(registro.output), 2, registro.output)
        for linha in registro.output:
            self.uma_linha_de_outra_rodada([linha], identificador, rodada)
        self.assertEqual(self.da_rodada_em_curso(identificador), antes)
        self.assertEqual(len(list((rodada / 'saidas/consultas_sqlite').glob('*.json'))), 1)  # the first one's, in its round
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.mortes, [])

    def test_leitura_que_termina_dentro_de_outra_rodada_nao_vira_leitura_dela(self):
        """The reading of a passage records a reference, counts as a reading of the stage and leaves an event: none of it
        in the round that came after."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, rpc = self.manager.contexts[identificador], self.manager.rpc
        rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=84)
        self.assertTrue(self.resposta(84)['result']['success'])
        referencia = next(iter(contexto['passages']))  # a passage the round's own search brought
        with self.presa('ler_passagem') as (entrou, soltar):
            rpc.emit('item/tool/call', {**PEDIDO, 'arguments': {'acao': 'ler', 'referencia': referencia}, 'callId': 'c2'},
                     request=85)
            self.assertTrue(entrou.acquire(timeout=30), 'A leitura não começou.')
            self.manager.cancelar(identificador)
            self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
            self.complementar(identificador)
            antes = self.da_rodada_em_curso(identificador)
            self.assertEqual((antes['referencias'], antes['leituras']), ({}, []))
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(85)['result']
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)
        self.uma_linha_de_outra_rodada(registro.output, identificador, rodada)
        self.assertEqual(self.da_rodada_em_curso(identificador), antes)
        self.assertEqual(sorted(p.name for p in (rodada / 'saidas').glob('codex_ferramenta_*.json')),
                         ['codex_ferramenta_0001.json'])  # the search of before, made in its round; no output of the reading
        self.assertEqual(self.mortes, [])

    def test_cobertura_que_termina_dentro_de_outra_rodada_nao_toma_numero_de_saida_dela(self):
        """A call with nothing to record before its output: the output number is the first thing it would take."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        with self.presa('cobertura') as (entrou, soltar):
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'arguments': {'acao': 'cobertura'}, 'callId': 'c1'}, request=86)
            self.assertTrue(entrou.acquire(timeout=30), 'A cobertura não começou.')
            self.manager.cancelar(identificador)
            self.assertNotIn(self.fim(identificador)['estado'], ACTIVE)
            self.complementar(identificador)
            antes = self.da_rodada_em_curso(identificador)
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(86)['result']
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)
        self.uma_linha_de_outra_rodada(registro.output, identificador, rodada)
        self.assertEqual(self.da_rodada_em_curso(identificador), antes)
        self.assertEqual(list((rodada / 'saidas').glob('codex_ferramenta_*.json')), [])
        self.assertEqual(self.mortes, [])

    def test_chamada_que_falha_dentro_de_outra_rodada_nao_deixa_aviso_nela(self):
        """The failure of a call of the round before is not of the round in course: no notice in it, and no failure line."""
        with self.busca_lenta(RuntimeError('falha tardia sintética ao ler arquivo_sintetico.txt')) as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, 87)
            self.complementar(identificador)
            antes = self.da_rodada_em_curso(identificador)
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                soltar.set()
                resposta = self.resposta(87)['result']
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)
        self.uma_linha_de_outra_rodada(registro.output, identificador, rodada, falhou='RuntimeError')
        self.assertNotIn('arquivo_sintetico', registro.output[0])  # the type of the failure, never its message
        self.assertEqual(self.da_rodada_em_curso(identificador), antes)  # no notice among the events
        self.assertEqual(self.mortes, [])

    def test_rodada_que_muda_enquanto_a_saida_e_gravada_nao_ganha_acao_nem_evento(self):
        """The output is written out of the manager's lock: a new question that takes the round there finds the number
        taken and the output in the old round's folder, and nothing else. The round is changed by hand, at that point."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, outra = self.manager.contexts[identificador], rodada.with_name('rodada_sintetica_de_depois')
        self.addCleanup(contexto.__setitem__, 'run', rodada)  # the manager closes the conversation it knows
        verdadeira = codex_apuracao.escrever_json

        def grava_e_muda(caminho, *args, **kwargs):
            saida = verdadeira(caminho, *args, **kwargs)
            if Path(caminho).name.startswith('codex_ferramenta_'):
                with self.manager.lock:  # what a new question does, under this lock
                    contexto['run'] = outra
            return saida
        eventos = len(contexto['events'])
        with patch.object(codex_apuracao, 'escrever_json', grava_e_muda), \
                self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=88)
            resposta = self.resposta(88)['result']
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)
        self.uma_linha_de_outra_rodada(registro.output, identificador, rodada)
        self.assertTrue((rodada / 'saidas/codex_ferramenta_0001.json').is_file())  # written while the round was its own
        self.assertEqual((contexto['pipeline'].actions, len(contexto['events'])), ([], eventos))
        self.assertEqual(self.mortes, [])

    def test_rodada_que_muda_depois_da_chamada_e_antes_da_resposta_nao_leva_o_resultado_ao_modelo(self):
        """The call ended in its round, and left there what it had to; the answer is made after that, out of the count."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, outra = self.manager.contexts[identificador], rodada.with_name('rodada_sintetica_de_depois')
        self.addCleanup(contexto.__setitem__, 'run', rodada)
        verdadeira = codex_apuracao.para_o_modelo

        def muda_e_monta(*args, **kwargs):  # _request calls it with the call ended and the turn still held
            with self.manager.lock:
                contexto['run'] = outra
            return verdadeira(*args, **kwargs)
        with patch.object(codex_apuracao, 'para_o_modelo', muda_e_monta), \
                self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=89)
            resposta = self.resposta(89)['result']
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)
        self.uma_linha_de_outra_rodada(registro.output, identificador, rodada)
        self.assertEqual(contexto['pipeline'].actions, ['buscar'])  # recorded in its own round, while it was the round
        self.assertEqual(contexto['events'][-1]['tipo'], 'ferramenta')
        self.assertEqual(self.mortes, [])

    def test_retomada_da_mesma_rodada_nao_descarta_a_chamada_de_antes(self):
        """A resumption in the same process keeps the round and its live objects: the call that was running is still a
        call of that round, and is recorded and answered as before."""
        with self.busca_lenta() as (entrou, soltar):
            identificador, conversa, rodada = self.parada_com_pedido_vivo(entrou, 90)
            contexto = self.manager.contexts[identificador]
            self.manager.retomar(identificador)
            esperar(lambda: contexto['meta'].get('turn_id') or contexto['meta']['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
            self.assertEqual(contexto['meta']['estado'], 'executando', contexto['meta'].get('situacao'))
            self.assertEqual(contexto['run'], rodada)
            with self.assertNoLogs('vlado.conversas', 'WARNING'):
                soltar.set()
                resposta = self.resposta(90)['result']
        self.assertTrue(resposta['success'])
        self.assertTrue((rodada / 'saidas/codex_ferramenta_0001.json').is_file())
        self.assertEqual(contexto['events'][-1]['tipo'], 'ferramenta')
        self.assertEqual(self.mortes, [])

    def test_rodada_que_muda_durante_a_espera_da_vez_nao_deixa_a_chamada_rodar(self):
        """The round is checked before the wait for the turn and again, with the manager's lock, when the turn comes: what
        changes during the wait is seen by the second check. The round is changed by hand, as the turn is asked for."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto, outra = self.manager.contexts[identificador], rodada.with_name('rodada_sintetica_de_depois')
        self.addCleanup(contexto.__setitem__, 'run', rodada)  # the manager closes the conversation it knows
        contexto['tool_lock'] = Vez(contexto['tool_lock'], ao_pedir=lambda numero: contexto.__setitem__('run', outra))
        antes = (contexto['tool_number'], len(contexto['events']), dict(contexto['passages']), list(contexto['pipeline'].actions))
        with self.busca_lenta() as (entrou, soltar):
            soltar.set()
            with self.assertRaises(codex_apuracao.OutraRodada):
                self.manager.ferramenta(identificador, dict(PEDIDO['arguments']))
            self.assertFalse(entrou.acquire(blocking=False))  # it searched nothing
        self.assertEqual((contexto['tool_number'], len(contexto['events']), dict(contexto['passages']),
                          list(contexto['pipeline'].actions)), antes)
        self.assertEqual(list((rodada / 'saidas/consultas_sqlite').glob('*.json')), [])
        self.assertEqual(self.manager.ferramentas, {})
        self.assertEqual(self.mortes, [])

    def test_chamada_feita_sem_dizer_a_rodada_e_da_rodada_em_curso(self):
        """Who calls the tool with no wait of its own does not say the round: the call is of the round the conversation has
        when it comes in, and is recorded there as before."""
        identificador = self.perguntar()
        conversa, rodada = self.pastas(identificador)
        contexto = self.manager.contexts[identificador]
        with self.assertNoLogs('vlado.conversas', 'WARNING'):
            resultado, imagens = self.manager.ferramenta(identificador, dict(PEDIDO['arguments']))
        self.assertTrue(resultado['resultados'])
        self.assertEqual((contexto['pipeline'].actions, contexto['tool_number']), (['buscar'], 1))
        self.assertTrue((rodada / 'saidas/codex_ferramenta_0001.json').is_file())
        self.assertEqual(contexto['events'][-1]['tipo'], 'ferramenta')
        self.assertEqual(self.mortes, [])

    def test_falha_de_chamada_da_rodada_em_curso_segue_com_o_aviso_e_a_resposta_de_falha(self):
        """What the discard of another round's call must not take with it: the failure of a call of the round in course is
        said in the conversation and answered to the model as a failure, as before."""
        identificador = self.perguntar()
        contexto = self.manager.contexts[identificador]
        eventos = len(contexto['events'])
        with self.busca_lenta(RuntimeError('falha sintética da busca')) as (entrou, soltar):
            soltar.set()
            self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'callId': 'c1'}, request=91)
            resposta = self.resposta(91)['result']
        self.assertFalse(resposta['success'])
        self.assertEqual(len(resposta['contentItems']), 1)
        self.assertIn('falha sintética da busca', resposta['contentItems'][0]['text'])
        novos = contexto['events'][eventos:]
        self.assertEqual([e['tipo'] for e in novos], ['aviso'])
        self.assertTrue(novos[0]['dados']['publica'].startswith('Falha ao executar a ferramenta de consulta. (ref. '),
                        novos[0]['dados'])
        self.assertEqual(self.mortes, [])

    def test_pedido_recusado_antes_de_achar_a_conversa_nao_e_de_outra_rodada(self):
        """A request refused before its conversation is looked up has read no round: it is a failure of the round in
        course, with its notice, and not a discard."""
        identificador = self.perguntar()
        contexto = self.manager.contexts[identificador]
        eventos = len(contexto['events'])
        self.manager.rpc.emit('item/tool/call', {**PEDIDO, 'tool': 'outra_ferramenta', 'callId': 'c1'}, request=92)
        resposta = self.resposta(92)['result']
        self.assertEqual(resposta, {'success': False,
                                    'contentItems': [{'type': 'inputText', 'text': 'Ferramenta não autorizada.'}]})
        self.assertEqual([e['tipo'] for e in contexto['events'][eventos:]], ['aviso'])
        self.assertEqual(self.mortes, [])

    def test_descarte_de_chamada_pedida_antes_de_haver_rodada(self):
        """A request that arrives between two rounds reads no round; the line says so, with no name to give."""
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            resposta = self.manager._descartar_chamada('a' * 32, rodada=None)
        self.assertEqual(resposta, DESCARTADA_DE_OUTRA)
        self.assertEqual(registro.output, ['WARNING:vlado.conversas:Chamada de ferramenta tardia descartada: a conversa '
                                           + 'a' * 32 + ' já está em outra rodada (a chamada era de antes dela). O resultado '
                                           'não vai ao modelo.'])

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
        # The line the operator's guide quotes is this one, with the reference and the whole text of the error in their
        # places, and the search the guide gives finds it.
        forma = re.escape(FECHO_DA_CONVERSA).replace(re.escape('<ref>'), '[0-9a-f]{8}').replace(re.escape('<erro>'), '.+')
        self.assertRegex(registro.output[0], '^WARNING:vlado\\.conversas:' + forma + '$')
        self.assertIn('No space left on device', registro.output[0])
        self.assertIn(f'`{FECHO_DA_CONVERSA}`', guia_numa_linha())
        self.assertIn(TERMO_DA_BUSCA, registro.output[0])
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
