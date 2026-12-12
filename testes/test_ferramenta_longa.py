"""A linha do registro do servidor para a ferramenta que passa de 10 minutos em curso (decisão do Maestro de 04/12/2026).

No serviço hospedado ninguém vê a lista das consultas em curso (o diagnóstico a esconde lá), e a linha que o apagamento grava
só sai quando alguém tenta apagar. Esta não depende de tentativa: uma vigia do gerenciador, viva só enquanto há chamada em
curso, grava apuração, conversa e segundos quando a chamada mais antiga de uma conversa passa de 10 minutos, e de novo a cada
10 minutos enquanto ela durar; nunca o texto da consulta. Casos sintéticos, o gerenciador de conversas de verdade e um provedor
simulado; sem modelo, rede ou navegador.
"""
from pathlib import Path
import re
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_apuracao
from codex_apuracao import Conversas
from agente_fluxo_fixture import esperar
import test_apagamento_ferramenta as base  # module import: its TestCases are not re-collected here

# The line of the server's log, as the operator's guide (deploy/MONITORAMENTO.md) quotes it with <id>, <caso> and <n>.
LINHA = 'Ferramenta em curso na conversa {} (apuração {}) há {} s'
GUIA = Path(__file__).resolve().parents[1] / 'deploy/MONITORAMENTO.md'
A, B, C = ('alpha', 'c' * 32), ('beta', 'd' * 32), ('alpha', 'e' * 32)


class FerramentaLongaTest(unittest.TestCase):
    # The fixture and the helpers of the tool-in-course tests, borrowed as plain functions: inheriting would run them again.
    setUp = base.FerramentaEmCursoTest.setUp
    perguntar = base.FerramentaEmCursoTest.perguntar
    busca_lenta = base.FerramentaEmCursoTest.busca_lenta
    em_thread = base.FerramentaEmCursoTest.em_thread

    def olhar(self, quando):
        """One look of the watcher with the clock at ``quando``: (what it returned, the lines it wrote)."""
        with patch.object(codex_apuracao.log, 'warning') as aviso:
            devolvidas = self.manager._avisar_ferramentas_longas(quando)
        return devolvidas, [chamada.args[0] % chamada.args[1:] for chamada in aviso.call_args_list]

    def linhas(self, quando):
        """Who got a line at ``quando``, in the order written: [((case, conversation), seconds)]."""
        devolvidas, escritas = self.olhar(quando)
        self.assertEqual(len(devolvidas), len(escritas))
        for devolvida, escrita in zip(devolvidas, escritas):
            self.assertEqual(set(devolvida), {'caso', 'conversa', 'segundos'})
            comeco = LINHA.format(devolvida['conversa'], devolvida['caso'], devolvida['segundos']) + ': '
            self.assertTrue(escrita.startswith(comeco), escrita)
        return [((d['caso'], d['conversa']), d['segundos']) for d in devolvidas]

    def test_a_linha_sai_aos_dez_minutos_e_de_novo_a_cada_dez_enquanto_a_chamada_durar(self):
        self.assertEqual((Conversas.FERRAMENTA_LONGA, Conversas.VIGIA_FERRAMENTAS), (600, 60))
        agora = 50_000.0  # a clock of the test's own: whole numbers, and no watcher runs here (no call entered the count)
        with self.manager.lock:
            self.manager.ferramentas.update({A: [agora - 5, agora - 700], B: [agora - 599], C: [agora - 2000]})
        self.addCleanup(self.manager.ferramentas.clear)
        self.assertIsNone(self.manager.vigia)
        # The oldest first, by the oldest call of each conversation; the one that has not got to 10 minutes has no line.
        self.assertEqual(self.linhas(agora), [(C, 2000), (A, 700)])
        self.assertEqual(self.linhas(agora + 1), [(B, 600)])  # at 10 minutes sharp
        self.assertEqual(self.linhas(agora + 599), [])  # not again before 10 minutes since its last line
        self.assertEqual(self.linhas(agora + 600), [(C, 2600), (A, 1300)])
        self.assertEqual(self.linhas(agora + 601), [(B, 1200)])
        # The oldest call of a conversation ends and another one goes on: the line follows the one that is left.
        with self.manager.lock:
            self.manager.ferramentas[A] = [agora - 5]
            del self.manager.ferramentas[B]
        self.assertEqual(self.linhas(agora + 1200), [(C, 3200), (A, 1205)])
        self.assertNotIn(B, self.manager.avisadas)  # its calls ended: nothing of it is kept
        # A conversation whose calls ended starts its own count with the next one.
        with self.manager.lock:
            del self.manager.ferramentas[C]
        self.assertEqual(self.linhas(agora + 1300), [])
        self.assertEqual(set(self.manager.avisadas), {A})
        with self.manager.lock:
            self.manager.ferramentas[C] = [agora + 1300]
        self.assertEqual(self.linhas(agora + 1800), [(A, 1805)])
        self.assertEqual(self.linhas(agora + 1899), [])
        self.assertEqual(self.linhas(agora + 1900), [(C, 600)])
        # The whole line: ids and a duration, and what it holds meanwhile; the guide quotes its beginning.
        _, escritas = self.olhar(agora + 2500)
        self.assertEqual(escritas, [
            LINHA.format(A[1], A[0], 2505) + ': enquanto durar, o apagamento definitivo dessa apuração é recusado.',
            LINHA.format(C[1], C[0], 1200) + ': enquanto durar, o apagamento definitivo dessa apuração é recusado.'])
        self.assertIn(LINHA.format('<id>', '<caso>', '<n>'), ' '.join(GUIA.read_text(encoding='utf-8').split()))

    def test_a_vigia_grava_sozinha_enquanto_a_chamada_dura_e_acaba_com_ela(self):
        identificador = self.perguntar()
        self.assertIsNone(self.manager.vigia)  # nothing in course, nobody watching
        with patch.object(Conversas, 'FERRAMENTA_LONGA', .2), patch.object(Conversas, 'VIGIA_FERRAMENTAS', .05), \
                self.busca_lenta() as (entrou, soltar):
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                thread, saida = self.em_thread(identificador)
                self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
                vigia = self.manager.vigia
                self.assertTrue(vigia is not None and vigia.is_alive() and vigia.daemon)
                self.assertEqual(vigia.name, 'vlado-ferramentas-em-curso')
                # A second call of the conversation, waiting its turn, is counted and watched by the same one.
                segunda, _ = self.em_thread(identificador)
                esperar(lambda: len(self.manager.ferramentas.get(('alpha', identificador), [])) == 2, 30, 'A segunda não entrou.')
                with self.manager.lock:  # the count and the watcher are settled in one step, under this lock
                    self.assertIs(self.manager.vigia, vigia)
                # Nobody asks for anything: the line comes by itself, and again while the call lasts.
                esperar(lambda: len(registro.output) >= 2, 30, 'A linha da ferramenta em curso não se repetiu.')
                soltar.set()
                thread.join(30)
                segunda.join(30)
                esperar(lambda: self.manager.vigia is None, 30, 'A vigia não acabou com a última chamada.')
            esperada = re.escape(LINHA.format(identificador, 'alpha', '@')).replace('@', r'\d+')
            for linha in registro.output:
                self.assertRegex(linha, r'^WARNING:vlado\.conversas:' + esperada + ': ')
            vigia.join(30)
            self.assertFalse(vigia.is_alive())
            self.assertEqual(self.manager.avisadas, {})
        self.assertNotIn('erro', saida, saida.get('erro'))
        self.assertEqual(self.manager.ferramentas, {})

    def test_o_fecho_do_gerenciador_encerra_a_vigia_com_a_chamada_ainda_em_curso(self):
        identificador = self.perguntar()
        with self.busca_lenta() as (entrou, soltar):
            thread, _ = self.em_thread(identificador)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            vigia = self.manager.vigia
            self.assertTrue(vigia.is_alive())
            self.manager.close(prazo=5)
            vigia.join(10)  # by the close, not by the next look: that one is a minute away
            self.assertFalse(vigia.is_alive())
            self.assertEqual(len(self.manager.ferramentas_em_curso()), 1)  # the call itself goes on, and is still counted
            soltar.set()
            thread.join(30)
        self.assertEqual(self.manager.ferramentas, {})

    def test_sem_thread_para_a_vigia_a_chamada_segue_sem_ela_e_a_proxima_tenta_de_novo(self):
        identificador = self.perguntar()
        partir = threading.Thread.start

        def sem_vigia(thread):
            if thread.name == 'vlado-ferramentas-em-curso':
                raise RuntimeError("can't start new thread")
            return partir(thread)
        with patch.object(threading.Thread, 'start', sem_vigia), self.assertLogs('vlado.conversas', 'WARNING') as registro:
            resultado = self.manager.ferramenta(identificador, {'acao': 'buscar', 'consulta': 'Alfabeto'})[0]
        self.assertTrue(resultado, 'A chamada não devolveu a busca.')
        self.assertEqual(registro.output, ['WARNING:vlado.conversas:Vigia das ferramentas em curso não iniciada (RuntimeError); '
                                           'a próxima chamada tenta de novo.'])
        self.assertIsNone(self.manager.vigia)
        self.assertEqual(self.manager.ferramentas, {})  # the count went down as ever: nothing holds the deletion
        with self.busca_lenta() as (entrou, soltar):
            thread, saida = self.em_thread(identificador)
            self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
            self.assertTrue(self.manager.vigia.is_alive())
            soltar.set()
            thread.join(30)
        self.assertNotIn('erro', saida, saida.get('erro'))

    def test_a_vigia_que_morre_por_excecao_e_trocada_pela_chamada_seguinte(self):
        """N1 of the Coruja on cd365ab3: the watcher's thread dies of an exception in a look, and its field keeps pointing
        to the dead thread. The next call starts another one, and the line comes again."""
        identificador = self.perguntar()
        olhar_de_verdade, quedas, mortes = Conversas._avisar_ferramentas_longas, [], []

        def olhar(gerenciador, agora_=None):
            if not quedas:
                quedas.append(threading.current_thread())
                raise RuntimeError('falha sintética do olhar')
            return olhar_de_verdade(gerenciador, agora_)
        with patch.object(Conversas, 'FERRAMENTA_LONGA', .2), patch.object(Conversas, 'VIGIA_FERRAMENTAS', .05), \
                patch.object(Conversas, '_avisar_ferramentas_longas', olhar), \
                patch.object(threading, 'excepthook', lambda args: mortes.append(args.exc_type)), \
                self.busca_lenta() as (entrou, soltar):
            with self.assertLogs('vlado.conversas', 'WARNING') as registro:
                thread, saida = self.em_thread(identificador)
                self.assertTrue(entrou.acquire(timeout=30), 'A busca não começou.')
                morta = self.manager.vigia
                morta.join(30)
                self.assertFalse(morta.is_alive())
                self.assertEqual((quedas, mortes), ([morta], [RuntimeError]))
                with self.manager.lock:
                    self.assertIs(self.manager.vigia, morta)  # nobody took it out of the field: it did not end by itself
                self.assertEqual(len(self.manager.ferramentas_em_curso()), 1)  # the call goes on, with nobody watching
                # The next call of the conversation, waiting its turn: counted, and it starts another watcher.
                segunda, _ = self.em_thread(identificador)
                esperar(lambda: len(self.manager.ferramentas.get(('alpha', identificador), [])) == 2, 30, 'A segunda não entrou.')
                with self.manager.lock:
                    nova = self.manager.vigia
                self.assertIsNot(nova, morta)
                self.assertTrue(nova.is_alive() and nova.daemon)
                self.assertEqual(nova.name, 'vlado-ferramentas-em-curso')
                esperar(lambda: len(registro.output) >= 1, 30, 'A linha da ferramenta em curso não veio com a vigia nova.')
                soltar.set()
                thread.join(30)
                segunda.join(30)
                esperar(lambda: self.manager.vigia is None, 30, 'A vigia nova não acabou com a última chamada.')
            esperada = re.escape(LINHA.format(identificador, 'alpha', '@')).replace('@', r'\d+')
            for linha in registro.output:
                self.assertRegex(linha, r'^WARNING:vlado\.conversas:' + esperada + ': ')
            nova.join(30)
            self.assertFalse(nova.is_alive())
        self.assertEqual(mortes, [RuntimeError])  # only the first one died
        self.assertNotIn('erro', saida, saida.get('erro'))
        self.assertEqual(self.manager.ferramentas, {})


if __name__ == '__main__':
    unittest.main()
