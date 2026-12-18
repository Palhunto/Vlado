"""Pergunta com documentos da apuração em leitura: recusada ANTES do classificador de escopo (R1 da Coruja em 5a57cb50).

A primeira pergunta de uma conversa congela o acervo como ele está; com um lote da apuração na fila de leitura, ela é
recusada. A recusa vinha depois do classificador de escopo (item 13, camada c), uma chamada paga que entra no gasto do mês,
e com o código genérico «erro». Agora vem antes, sem chamada paga e sem ocupar a janela do ritmo, com código próprio:
documentos_em_processamento, ou apuracao_em_cadastro quando o lote em leitura é o que cria a apuração. A conferência sob a
trava continua, para o lote que chega entre as duas. Dados sintéticos; servidor simulado (test_codex_integracao.FakeServer),
sem modelo e sem rede.
"""
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import uuid

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
import codex_apuracao  # noqa: E402
from cadastrar_documentos import EmCadastro  # noqa: E402
from comum import escrever_json  # noqa: E402
import erros  # noqa: E402
import fila_extracao  # noqa: E402
import test_codex_integracao as base  # noqa: E402

PERGUNTA = 'Quais documentos sintéticos citam o valor 123?'


class LoteAntesDoPorteiroTest(unittest.TestCase):
    start = base.CodexIntegrationTest.start
    finish = base.CodexIntegrationTest.finish

    def setUp(self):
        base.CodexIntegrationTest.setUp(self)
        env = patch.dict('os.environ', {'VLADO_REGISTRO': str(self.root / 'registro_teste')})
        env.start()
        self.addCleanup(env.stop)
        self.rpc = self.manager._start()

    def lote(self, caso, estado='processando', *, novo=False):
        """A batch of ``caso`` in the extraction queue, written by hand (as test_caso_em_cadastro.LoteQueCriaTest)."""
        lote = uuid.uuid4().hex
        pasta = fila_extracao.pasta_fila(self.root) / lote
        escrever_json(pasta / 'pedido.json', {'esquema': 1, 'lote': lote, 'caso': caso, 'novo': novo, 'titulo': 'Apuração sintética nova',
                                               'natureza': 'sinteticos', 'operacao': 'recepcao_documentos', 'fontes_web': None,
                                               'recebido_em_utc': datetime.now(timezone.utc).isoformat(), 'itens': []})
        self.estado(lote, estado)
        return lote

    def estado(self, lote, estado):
        escrever_json(fila_extracao.pasta_fila(self.root) / lote / 'estado.json',
                      {'esquema': 1, 'lote': lote, 'estado': estado, 'motivo': None, 'arquivos': []})

    def classificadas(self):
        return [p for m, p in self.rpc.calls if m == 'scope/classify']

    def recusada(self, dados, mensagem, codigo):
        with self.assertRaises(ValueError) as pego:
            self.manager.perguntar({'pergunta': PERGUNTA, **dados})
        self.assertEqual(str(pego.exception), mensagem)
        self.assertEqual(erros.codigo_de(str(pego.exception), pego.exception), (codigo, {}))
        return pego.exception

    def test_primeira_pergunta_com_lote_em_leitura_e_recusada_sem_chamar_o_classificador(self):
        self.rpc.escopo = 'fora_do_escopo'  # what passes the check gets the lock's answer: no conversation, only the call
        lote = self.lote('alpha', 'enfileirado')
        for estado in ('enfileirado', 'processando', 'publicando'):
            self.estado(lote, estado)
            for _ in range(4):  # 12 in all: more than the 6 of the rate's window, which a refusal without the call gives back
                with self.subTest(estado=estado):
                    self.recusada({'caso': 'alpha'}, codex_apuracao.EM_PROCESSAMENTO, 'documentos_em_processamento')
        self.assertEqual(self.classificadas(), [], 'nenhuma chamada paga para a pergunta que o lote em leitura recusa')
        self.estado(lote, 'publicado')
        resposta = self.manager.perguntar({'caso': 'alpha', 'pergunta': PERGUNTA})
        self.assertEqual((resposta['trava']['categoria'], len(self.classificadas())), ('fora_do_escopo', 1),
                         'publicado o lote, a pergunta segue para o classificador')

    def test_apuracao_em_cadastro_diz_que_esta_sendo_criada_sem_chamar_o_classificador(self):
        self.lote('nova', 'processando', novo=True)
        exc = self.recusada({'caso': 'nova'}, str(EmCadastro({})), 'apuracao_em_cadastro')
        self.assertIsInstance(exc, EmCadastro)
        self.assertEqual(self.classificadas(), [])
        self.lote('alpha', 'processando', novo=False)  # a later batch of a case that exists: not «being created»
        self.recusada({'caso': 'alpha'}, codex_apuracao.EM_PROCESSAMENTO, 'documentos_em_processamento')
        self.assertEqual(self.classificadas(), [])

    def test_complemento_segue_como_antes_e_a_conversa_sem_rodada_e_recusada_antes(self):
        identifier = self.start()
        self.finish()
        base.esperar(lambda: not self.manager.contexts[identifier]['busy'], base.PRAZO_DA_PREPARACAO_S)
        self.rpc.escopo = 'fora_do_escopo'
        antes = len(self.classificadas())
        self.lote('alpha', 'processando')
        # A complement freezes its own round after the batch, waiting for it (_freeze): it is not refused here.
        resposta = self.manager.perguntar({'caso': 'alpha', 'conversa': identifier, 'pergunta': PERGUNTA})
        self.assertEqual((resposta['trava']['categoria'], len(self.classificadas())), ('fora_do_escopo', antes + 1))
        # A conversation with no round yet freezes the corpus as it is now, like a new one: refused before the call.
        meta = self.manager.contexts[identifier]['meta']
        rodadas, meta['rodadas'] = meta['rodadas'], []
        self.addCleanup(meta.__setitem__, 'rodadas', rodadas)
        self.assertFalse(self.manager._primeira_pergunta({'caso': 'beta', 'conversa': identifier}, 'beta', None),
                         'a conversa de outra apuração: recusada sob a trava, com a frase dela')
        self.recusada({'caso': 'alpha', 'conversa': identifier}, codex_apuracao.EM_PROCESSAMENTO, 'documentos_em_processamento')
        self.assertEqual(len(self.classificadas()), antes + 1)
        # The conversation that cannot be read here is not refused by the batch: it goes on as before, to the classifier
        # and to the checks after it.
        resposta = self.manager.perguntar({'caso': 'alpha', 'conversa': 'f' * 32, 'pergunta': PERGUNTA})
        self.assertEqual((resposta['trava']['categoria'], len(self.classificadas())), ('fora_do_escopo', antes + 2))

    def test_a_regra_da_primeira_pergunta_e_a_de_sob_a_trava(self):
        primeira = self.manager._primeira_pergunta
        self.assertTrue(primeira({'caso': 'alpha'}, 'alpha', None), 'conversa nova: congela o acervo de agora')
        observacoes = {'rodada': 'R001', 'revisao': 'R001', 'geracao_achados': 'G001', 'selecoes': []}
        self.assertFalse(primeira({'caso': 'alpha', 'observacoes_humanas': observacoes}, 'alpha', None),
                         'com observações humanas, a conversa nova parte da rodada de origem (sob a trava, primeira = not feedback)')
        self.assertFalse(primeira({'caso': 'alpha', 'conversa': 'f' * 32}, 'alpha', None), 'a conversa que não se lê segue adiante')

    def test_pela_rota_a_recusa_e_400_com_o_codigo_e_sem_chamada_paga(self):
        from interface_pesquisa import Servidor
        server = Servidor(('127.0.0.1', 0), self.root)
        server.conversas = self.manager  # o servidor simulado, como test_codex_integracao.test_http_autorizacao_eventos_e_download
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))

        def perguntar(caso):
            con = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30)
            try:
                con.request('POST', '/api/codex-perguntar', json.dumps({'caso': caso, 'pergunta': PERGUNTA}), {
                    'Content-Type': 'application/json', 'Origin': server.origin, 'X-Session-Token': server.token})
                resposta = con.getresponse()
                return resposta.status, json.loads(resposta.read())
            finally:
                con.close()
        self.lote('alpha', 'processando')
        self.assertEqual(perguntar('alpha'), (400, {'estado': 'erro', 'erro': codex_apuracao.EM_PROCESSAMENTO,
                                                    'codigo': 'documentos_em_processamento'}))
        self.lote('nova', 'enfileirado', novo=True)
        self.assertEqual(perguntar('nova'), (400, {'estado': 'erro', 'erro': str(EmCadastro({})), 'codigo': 'apuracao_em_cadastro'}))
        self.assertEqual(self.classificadas(), [])

    def test_o_lote_que_chega_depois_da_conferencia_e_recusado_sob_a_trava(self):
        original = self.rpc.call

        def classificar_e_chegar_um_lote(method, params, *args, **kwargs):
            if method == 'scope/classify':
                self.lote('alpha', 'enfileirado')
            return original(method, params, *args, **kwargs)
        with patch.object(self.rpc, 'call', classificar_e_chegar_um_lote):
            self.recusada({'caso': 'alpha'}, codex_apuracao.EM_PROCESSAMENTO, 'documentos_em_processamento')
        self.assertEqual(len(self.classificadas()), 1, 'aqui o classificador foi chamado: o lote chegou depois da conferência')
        self.assertEqual(self.manager.contexts, {}, 'nenhuma conversa aberta')


if __name__ == '__main__':
    unittest.main()
