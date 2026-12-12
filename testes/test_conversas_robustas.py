"""O gerenciador de conversas diante do que acontece no meio de uma chamada de ferramenta (achados V1 a V6 da Tranca,
medidos pela Viga em 04/12/2026 e decididos pelo Maestro).

V3: o aviso que não grava no tratador de falha do _request matava a thread sem responder ao provedor, e o turno esperava a
ferramenta até ESPERA_FERRAMENTA (300 s). V5: com uma chamada em curso depois do fim da execução, o contexto saía da memória.
V6: a conversa que sai entre o _find_thread e o contexts[id] dava um KeyError cru. V1: o ponto de fecho do fim da execução era
pulado se o contexto saísse antes de a thread do fecho começar. V2: as travas de fecho nunca eram podadas. V4: com a rodada
apagada no meio da ferramenta, o resultado ainda ia ao modelo. Casos sintéticos, o gerenciador de verdade e o provedor
simulado das provas de integração; sem modelo, rede ou navegador.
"""
import errno
import gc
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_apuracao  # noqa: E402
import comum  # noqa: E402
from agente_fluxo_fixture import aguardar_fim  # noqa: E402
import test_apagamento_ferramenta as base  # noqa: E402 - module import: its TestCases are not re-collected here

PEDIDO = {'tool': 'consultar_acervo', 'arguments': {'acao': 'buscar', 'consulta': 'Alfabeto'}, 'turnId': 'turn-fixture'}
DESCARTADA = {'success': False, 'contentItems': [{'type': 'inputText', 'text': codex_apuracao.CHAMADA_DESCARTADA}]}


class ConversasRobustasTest(unittest.TestCase):
    perguntar = base.FerramentaEmCursoTest.perguntar
    busca_lenta = base.FerramentaEmCursoTest.busca_lenta
    em_thread = base.FerramentaEmCursoTest.em_thread
    parada_com_busca_viva = base.FerramentaEmCursoTest.parada_com_busca_viva
    fim = base.FerramentaEmCursoTest.fim  # parada_com_busca_viva calls it since 5b249011

    def setUp(self):
        self.mortes = []  # a thread that dies of an exception nobody caught
        gancho = patch.object(threading, 'excepthook', lambda args: self.mortes.append(repr(args.exc_value)))
        gancho.start()
        self.addCleanup(gancho.stop)
        base.FerramentaEmCursoTest.setUp(self)

    def pedir(self, identificador, numero):
        """A tool call from the provider, in a thread of its own as each one runs; what the provider's layer got."""
        thread = threading.Thread(target=self.manager._request,
                                  args=(identificador, {'id': numero, 'method': 'item/tool/call', 'params': PEDIDO}))
        thread.start()
        thread.join(15)
        rpc = self.manager.rpc
        with rpc.answers:
            chegou = rpc.answers.wait_for(lambda: any(m['id'] == numero for m in rpc.sent), timeout=5)
        self.assertEqual(self.mortes, [])
        self.assertTrue(chegou, f'O pedido {numero} ficou sem resposta.')
        return next(m for m in rpc.sent if m['id'] == numero)['result']

    def encerrar(self, identificador):
        self.manager.cancelar(identificador)
        aguardar_fim(self.manager, identificador)

    def test_v3_o_aviso_que_nao_grava_nao_deixa_o_provedor_sem_resposta(self):
        identificador = self.perguntar()
        verdadeiro = self.manager._event

        def evento(ident, tipo, dados):
            if tipo == 'aviso':
                raise OSError(errno.ENOSPC, 'No space left on device', str(self.root / 'conversas'))
            return verdadeiro(ident, tipo, dados)
        with patch.object(codex_apuracao, 'pesquisar', side_effect=RuntimeError('falha sintética da busca')), \
                patch.object(self.manager, '_event', evento), self.assertLogs('vlado', 'WARNING') as registro:
            resposta = self.pedir(identificador, 991)
        self.assertFalse(resposta['success'])
        linha = next(l for l in registro.output if 'aviso da ferramenta não gravado' in l)
        self.assertIn('OSError (ENOSPC)', linha)
        self.assertNotIn(str(self.root), linha)
        self.encerrar(identificador)

    def test_v5_a_conversa_com_chamada_em_curso_nao_sai_da_memoria(self):
        with self.busca_lenta() as (entrou, soltar):
            identificador, thread, saida = self.parada_com_busca_viva(entrou)
            self.assertEqual(len(self.manager.ferramentas_em_curso(conversa=identificador)), 1)
            with self.manager.lock, patch.object(codex_apuracao, 'MAXIMO_CONTEXTOS', 0), \
                    patch.object(codex_apuracao, 'OCIOSO_CONTEXTO', 0):
                self.manager._descartar_ociosos()
            self.assertIn(identificador, self.manager.contexts)
            soltar.set()
            thread.join(30)
        self.assertNotIn('erro', saida)
        with self.manager.lock, patch.object(codex_apuracao, 'MAXIMO_CONTEXTOS', 0):
            self.manager._descartar_ociosos()  # the call ended: now it may leave
        self.assertNotIn(identificador, self.manager.contexts)

    def test_v6_a_conversa_que_sai_no_meio_da_notificacao_nao_levanta(self):
        identificador = self.perguntar()
        verdadeiro, contexto = self.manager._find_thread, self.manager.contexts[identificador]

        def acha_e_some(thread):
            ident = verdadeiro(thread)
            if ident == identificador:
                self.manager.contexts.pop(ident)  # it leaves right after being found
            return ident
        thread_id = contexto['meta']['thread_id']
        try:
            with patch.object(self.manager, '_find_thread', acha_e_some):
                self.manager._notification({'method': 'turn/started', 'params': {'threadId': thread_id, 'turn': {'id': 't'}}})
            self.manager.contexts[identificador] = contexto
            recusado = threading.Event()
            with patch.object(self.manager, '_find_thread', acha_e_some), \
                    patch.object(self.manager, '_reject_unknown', side_effect=lambda message: recusado.set()):
                self.manager._notification({'id': 992, 'method': 'item/tool/call', 'params': {'threadId': thread_id, **PEDIDO}})
                # A tool call whose conversation left is refused, as an unknown one (in a thread of its own).
                self.assertTrue(recusado.wait(10))
        finally:
            self.manager.contexts[identificador] = contexto
        self.assertEqual(self.mortes, [])
        self.encerrar(identificador)

    def test_v1_o_fecho_pedido_sob_a_trava_leva_o_contexto(self):
        identificador = self.perguntar()
        self.encerrar(identificador)
        conversa = self.manager._path(identificador) / 'conversa.json'
        with self.manager.lock:
            ctx = self.manager.contexts[identificador]
            ctx['meta']['titulo_sintetico'] = 'marca do fecho'  # what the closing point must carry to the disk
            antes = threading.enumerate()
            self.manager._fechar(identificador)  # under the lock: a thread of its own, which waits for it
            nova = [t for t in threading.enumerate() if t not in antes]
            del self.manager.contexts[identificador]  # dropped from memory before that thread starts
        for thread in nova:
            thread.join(30)
        self.assertIn('marca do fecho', comum.copia_de_fecho(conversa).read_text(encoding='utf-8'))
        self.manager.contexts[identificador] = ctx

    def test_v4_a_rodada_apagada_no_meio_da_ferramenta_nada_vai_ao_modelo(self):
        identificador = self.perguntar()
        verdadeiro = codex_apuracao.escrever_json

        def rodada_sumiu(caminho, *args, **kwargs):
            if Path(caminho).name.startswith('codex_ferramenta_'):
                raise comum.RodadaAusente(errno.ENOENT, 'rodada apagada')
            return verdadeiro(caminho, *args, **kwargs)
        with patch.object(codex_apuracao, 'escrever_json', rodada_sumiu):
            resposta = self.pedir(identificador, 993)
        self.assertEqual(resposta, DESCARTADA)
        self.encerrar(identificador)


class TravasDeFechoTest(unittest.TestCase):
    def test_v2_a_trava_de_fecho_vive_enquanto_alguem_a_usa_e_depois_sai(self):
        with tempfile.TemporaryDirectory() as temp:
            pasta = Path(temp) / 'R001'
            chave = os.path.abspath(pasta)
            with comum.trava_de_fecho(pasta):
                self.assertIs(comum.trava_de_fecho(pasta), comum._TRAVAS_DE_FECHO[chave])  # the same, while held
                with comum.trava_de_fecho(pasta):  # reentrant
                    pass
            gc.collect()
            self.assertNotIn(chave, comum._TRAVAS_DE_FECHO)


if __name__ == '__main__':
    unittest.main()
