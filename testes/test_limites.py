"""Spend and size limits enforced by the server; no model calls."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from comum import escrever_json
import custo
import erros
import limites
from codex_apuracao import ACTIVE, limitar_texto, limitar_argumentos
import test_codex_integracao as integracao  # module import: its TestCase is not re-collected here
from agente_fluxo_fixture import aguardar_fim, esperar, PRAZO_DA_PREPARACAO_S


class LimitesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def configurar(self, valores):
        escrever_json(self.root / 'configuracao.json', {'limites': valores})

    def test_padroes_e_validacao(self):
        escrever_json(self.root / 'configuracao.json', {})
        padroes = {'tokens_por_consulta': 3_000_000, 'tokens_por_dia': 30_000_000, 'tokens_por_dia_por_organizacao': None,
                   'documentos_por_apuracao': 200, 'documentos_por_apuracao_por_organizacao': {},  # PROD-05: os documentos por apuração moram aqui também
                   # Item 13, camada b: o ritmo por conta e o teto de complementos por conversa.
                   'perguntas_por_janela': 6, 'janela_de_perguntas_segundos': 300, 'complementos_por_conversa': 40}
        self.assertEqual(limites.ler(self.root), padroes)
        self.configurar({'tokens_por_consulta': None, 'tokens_por_dia': 500, 'tokens_por_dia_por_organizacao': 100})
        self.assertEqual(limites.ler(self.root), {**padroes, 'tokens_por_consulta': None, 'tokens_por_dia': 500, 'tokens_por_dia_por_organizacao': 100})
        self.configurar({'documentos_por_apuracao': 50, 'documentos_por_apuracao_por_organizacao': {'redacao-a': 500, 'redacao-b': 5}})
        self.assertEqual(limites.ler(self.root), {**padroes, 'documentos_por_apuracao': 50,
                                                  'documentos_por_apuracao_por_organizacao': {'redacao-a': 500, 'redacao-b': 5}})
        for invalido in ({'tokens_por_consulta': 0}, {'tokens_por_dia': 'muito'}, {'outro': 1},
                         {'tokens_por_dia_por_organizacao': 0},
                         {'documentos_por_apuracao': 0}, {'documentos_por_apuracao': '200'}, {'documentos_por_apuracao': None},
                         {'documentos_por_apuracao_por_organizacao': [1]}, {'documentos_por_apuracao_por_organizacao': {'a': 0}},
                         {'documentos_por_apuracao_por_organizacao': {'': 5}}, {'documentos_por_apuracao_por_organizacao': {'a': '5'}},
                         {'documentos_por_apuracao_por_organizacao': None}):
            with self.subTest(invalido=invalido):
                self.configurar(invalido)
                with self.assertRaises(ValueError):
                    limites.ler(self.root)

    def test_contador_diario_soma_bloqueia_e_reinicia_no_dia_seguinte(self):
        self.configurar({'tokens_por_dia': 100})
        self.assertEqual(limites.somar_dia(self.root, 60), 60)
        limites.conferir_dia(self.root)
        self.assertEqual(limites.somar_dia(self.root, 50), 110)
        with self.assertRaises(ValueError) as recusa:
            limites.conferir_dia(self.root)
        # The installation's total adds up every newsroom (accounts contract, 4.5): no number in it.
        self.assertEqual(str(recusa.exception), limites.DIA_INSTALACAO)
        self.assertNotRegex(str(recusa.exception), r'\d')
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('limite_tokens_dia', {}))
        with patch('limites.hoje', return_value='2099-01-01'):
            limites.conferir_dia(self.root)
            self.assertEqual(limites.somar_dia(self.root, 1), 1)

    def test_contador_por_redacao_soma_bloqueia_so_a_redacao_e_reinicia(self):
        self.configurar({'tokens_por_dia': 1000, 'tokens_por_dia_por_organizacao': 50})
        self.assertEqual(limites.somar_dia(self.root, 60, 'redacao-1'), 60)
        self.assertEqual(limites.somar_dia(self.root, 30, 'redacao-2'), 90)
        self.assertEqual(limites.somar_dia(self.root, 10), 100)  # no organization: only the total
        self.assertEqual([limites.dia_da_organizacao(self.root, r) for r in ('redacao-1', 'redacao-2', 'outra')],
                         [60, 30, 0])
        with self.assertRaises(ValueError) as recusa:
            limites.conferir_dia(self.root, 'redacao-1')
        # The Coruja's B1: no number, for anyone (the newsroom's ceiling goes only to its owner, contract 4.5).
        self.assertEqual(str(recusa.exception), limites.DIA_REDACAO)
        self.assertNotRegex(str(recusa.exception), r'\d')
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('limite_tokens_dia_redacao', {}))
        limites.conferir_dia(self.root, 'redacao-2')  # the other newsroom goes on
        limites.conferir_dia(self.root)
        # Both full: the newsroom's own refusal, not the installation's (it learns nothing of the others).
        self.configurar({'tokens_por_dia': 100, 'tokens_por_dia_por_organizacao': 50})
        with self.assertRaises(ValueError) as recusa:
            limites.conferir_dia(self.root, 'redacao-1')
        self.assertEqual(str(recusa.exception), limites.DIA_REDACAO)
        with self.assertRaises(ValueError) as recusa:
            limites.conferir_dia(self.root, 'redacao-2')  # within its own limit: the installation's, no number
        self.assertEqual(str(recusa.exception), limites.DIA_INSTALACAO)
        self.configurar({'tokens_por_dia': 1000, 'tokens_por_dia_por_organizacao': None})
        limites.conferir_dia(self.root, 'redacao-1')  # null: only the total
        with patch('limites.hoje', return_value='2099-01-01'):
            self.assertEqual(limites.dia_da_organizacao(self.root, 'redacao-1'), 0)

    def test_contador_corrompido_nao_quebra_a_soma(self):
        (self.root / 'ajustes').mkdir()
        (self.root / 'ajustes/uso_diario.json').write_text(json.dumps({'dia': limites.hoje(), 'tokens': 'x'}), encoding='utf-8')
        self.assertEqual(limites.somar_dia(self.root, 5), 5)
        # What the 03/12 power loss left (84 bytes of zeros), or a file that is not an object: the day restarts from zero,
        # and says so in the server's log (Q5); after the next sum the counter is whole again and nothing is said.
        for conteudo in (bytes(84), b'[1, 2]'):
            with self.subTest(conteudo=conteudo[:8]):
                (self.root / 'ajustes/uso_diario.json').write_bytes(conteudo)
                with self.assertLogs('vlado.limites', 'WARNING') as avisos:
                    self.assertEqual(limites.somar_dia(self.root, 3), 3)
                self.assertIn('Contador de uso diário ilegível', avisos.output[0])
                with self.assertNoLogs('vlado.limites', 'WARNING'):
                    self.assertEqual(limites.somar_dia(self.root, 2), 5)
        # A counter from before the newsrooms (no "organizacoes") or with a damaged one goes on from its total.
        for organizacoes in (None, 'x', {'redacao-1': 'x', '': 3}):
            with self.subTest(organizacoes=organizacoes):
                dados = {'dia': limites.hoje(), 'tokens': 7, **({} if organizacoes is None else {'organizacoes': organizacoes})}
                (self.root / 'ajustes/uso_diario.json').write_text(json.dumps(dados), encoding='utf-8')
                self.assertEqual(limites.somar_dia(self.root, 5, 'redacao-1'), 12)
                self.assertEqual(limites.dia_da_organizacao(self.root, 'redacao-1'), 5)

    def test_quem_le_sem_a_trava_nao_avisa(self):
        """R1 of the Coruja on eef3d86: a reader without the lock may catch the file in the middle of a rename on Windows; it
        reads zero (as before) but the day does not restart, so it says nothing. Only the sum, under the lock, warns."""
        (self.root / 'ajustes').mkdir()
        (self.root / 'ajustes/uso_diario.json').write_bytes(bytes(84))
        with self.assertNoLogs('vlado.limites', 'WARNING'):
            self.assertEqual(limites.dia_da_organizacao(self.root, 'redacao-sintetica'), 0)
            self.assertEqual(limites._total(self.root), 0)
        with patch.object(Path, 'read_text', side_effect=PermissionError(13, 'negado (sintético)')), \
                self.assertNoLogs('vlado.limites', 'WARNING'):
            self.assertEqual(limites._total(self.root), 0)
        with self.assertLogs('vlado.limites', 'WARNING'):
            self.assertEqual(limites.somar_dia(self.root, 4), 4)

    def test_texto_e_argumentos_grandes_sao_truncados_com_aviso(self):
        curto = 'abc'
        self.assertEqual(limitar_texto(curto, 10), curto)
        longo = limitar_texto('x' * 100, 40)
        self.assertLessEqual(len(longo), 40 + 200)
        self.assertIn('truncado', longo)
        self.assertEqual(limitar_argumentos({'acao': 'buscar'}), {'acao': 'buscar'})
        grande = limitar_argumentos({'acao': 'guardar', 'texto': 'y' * 20000})
        self.assertTrue(grande['truncado'])
        self.assertLessEqual(len(json.dumps(grande, ensure_ascii=False)), 8500)


class FreioSemEventoTest(unittest.TestCase):
    """N1 of the Coruja on b73342c: as the limits' brake (R1, a1fe16b5), the other stops never depend on an event being
    written (disk full, a locked events file): the stage's 10 minutes, the run's unexpected failure and the interruption
    that fails stop the conversation all the same, and the event that failed becomes a warning or a line in the log."""

    def setUp(self):
        integracao.CodexIntegrationTest.setUp(self)

    start = integracao.CodexIntegrationTest.start

    def sem_evento(self, tipos=('erro', 'aviso')):
        real = self.manager._event

        def evento(identifier, kind, data):
            if kind in tipos:
                raise OSError(28, 'Sem espaço no disco (sintético)')
            return real(identifier, kind, data)
        return patch.object(self.manager, '_event', evento)

    def estado(self, identifier):
        meta = self.manager.contexts[identifier]['meta']
        return meta['estado'], (meta.get('situacao') or {}).get('causa')

    def test_o_teto_de_tempo_da_etapa_para_mesmo_sem_evento(self):
        import codex_apuracao
        with patch.object(codex_apuracao, 'PRAZO_ETAPA', 0.5), self.sem_evento(),                 self.assertLogs('vlado.conversas', 'WARNING'):
            identifier = self.start()
            esperar(lambda: self.manager.contexts[identifier]['meta']['estado'] not in ACTIVE, 15)
        self.assertEqual(self.estado(identifier), ('erro', 'tempo_etapa'))
        self.assertTrue(any(method == 'turn/interrupt' for method, _ in self.manager.rpc.calls))

    def test_a_falha_inesperada_da_execucao_para_mesmo_sem_evento(self):
        with patch.object(self.manager, '_execute_stages', side_effect=RuntimeError('Falha sintética.')), \
                self.sem_evento(), self.assertLogs('vlado.conversas', 'WARNING'):
            identifier = self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'})['conversa']
            esperar(lambda: self.manager.contexts[identifier]['meta']['estado'] not in ACTIVE, 15)
        self.assertEqual(self.estado(identifier)[0], 'erro')

    def test_a_interrupcao_que_falha_encerra_mesmo_sem_evento(self):
        from inferencia_api import ErroIA
        identifier = self.start()
        rpc = self.manager.rpc
        real_call = rpc.call

        def call(method, params=None):
            if method == 'turn/interrupt':
                raise ErroIA('Falha sintética ao interromper.')
            return real_call(method, params)
        with patch.object(rpc, 'call', call), self.sem_evento(), self.assertLogs('vlado.conversas', 'WARNING'):
            self.manager._interrupt(identifier)
        self.assertEqual(self.estado(identifier)[0], 'erro')
        self.assertNotIn(self.manager.contexts[identifier]['meta']['estado'], ACTIVE)


class LimitesConversaTest(unittest.TestCase):
    def setUp(self):
        integracao.CodexIntegrationTest.setUp(self)
        config = json.loads((self.root / 'configuracao.json').read_text(encoding='utf-8'))
        escrever_json(self.root / 'configuracao.json', {**config, 'limites': {'tokens_por_consulta': 100, 'tokens_por_dia': 1000}})
        # These tests count the turns' tokens exactly; the scope classifier (item 13) answers here with no usage.
        from unittest import mock
        sem_uso = mock.patch.object(integracao.FakeServer, 'uso_escopo', {})
        sem_uso.start()
        self.addCleanup(sem_uso.stop)

    start = integracao.CodexIntegrationTest.start

    def test_consulta_acima_do_limite_de_tokens_e_interrompida_com_erro_claro(self):
        identifier = self.start()
        rpc = self.manager.rpc
        rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': 'm', 'uso': {'entrada': 80, 'saida': 30}})
        aguardar_fim(self.manager, identifier)
        eventos = self.manager.eventos(identifier)['eventos']
        self.assertTrue(any(e['tipo'] == 'erro' and 'Limite de tokens por consulta' in e['dados']['mensagem'] for e in eventos))
        self.assertTrue(any(method == 'turn/interrupt' for method, _ in rpc.calls))

    def test_pergunta_recusada_quando_limite_diario_ja_foi_atingido(self):
        limites.somar_dia(self.root, 1000)
        with self.assertRaisesRegex(ValueError, 'Limite diário de uso da instalação'):
            self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta sintética.'})

    def configurar_dia(self, **valores):
        config = json.loads((self.root / 'configuracao.json').read_text(encoding='utf-8'))
        escrever_json(self.root / 'configuracao.json', {**config, 'limites': {'tokens_por_consulta': None, **valores}})

    def test_pergunta_recusada_quando_a_redacao_ja_atingiu_o_dia(self):
        # Until the Onda 2, every account is in the one organization (custo.ORGANIZACAO): its counter is the newsroom's.
        self.configurar_dia(tokens_por_dia=1000, tokens_por_dia_por_organizacao=50)
        limites.somar_dia(self.root, 50, custo.chaves_orcamento(None)['organizacao'])
        # The Coruja's proof (B1): a guest got "Limite diário de tokens da redação atingido (50)".
        for quem in ({}, {'dono': 'convite-sintetico', 'conta': 'convidado-sintetico'}):
            with self.subTest(quem=quem), self.assertRaises(ValueError) as recusa:
                self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta sintética.'}, **quem)
            self.assertEqual(str(recusa.exception), limites.DIA_REDACAO)

    def interrompida_por(self, esperado, dono=None):
        dados = {'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'}
        identifier = self.manager.perguntar(dados, dono=dono, conta=dono and 'convidado-sintetico')['conversa']
        meta = self.manager.contexts[identifier]['meta']
        esperar(lambda: meta.get('turn_id') or meta['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        self.manager.rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': 'm', 'uso': {'entrada': 80, 'saida': 30}})
        aguardar_fim(self.manager, identifier)
        mensagens = [e['dados']['mensagem'] for e in self.manager.eventos(identifier)['eventos'] if e['tipo'] == 'erro']
        self.assertTrue(any(m.startswith(esperado) for m in mensagens), mensagens)
        self.assertTrue(any(method == 'turn/interrupt' for method, _ in self.manager.rpc.calls))
        self.assertEqual(limites.dia_da_organizacao(self.root, custo.ORGANIZACAO), 110)
        self.assertFalse([m for m in mensagens if '110' in m], mensagens)  # the newsroom's usage: never shown
        return mensagens

    REDACAO = 'Limite diário de uso da redação atingido. Tente novamente amanhã (UTC).'

    def test_dia_da_redacao_interrompe_a_pergunta_sem_numero(self):
        self.configurar_dia(tokens_por_dia=1000, tokens_por_dia_por_organizacao=50)
        mensagens = self.interrompida_por(self.REDACAO)
        self.assertFalse([m for m in mensagens if re.search(r'\d', m)], mensagens)

    def test_dia_da_redacao_interrompe_a_do_convidado_sem_numero(self):
        self.configurar_dia(tokens_por_dia=1000, tokens_por_dia_por_organizacao=50)
        mensagens = self.interrompida_por(self.REDACAO, dono='convite-sintetico')
        self.assertFalse([m for m in mensagens if re.search(r'\d', m)], mensagens)

    def test_dia_da_redacao_vem_antes_do_da_instalacao(self):
        self.configurar_dia(tokens_por_dia=50, tokens_por_dia_por_organizacao=50)
        self.interrompida_por(self.REDACAO)

    def test_dia_da_instalacao_interrompe_sem_mostrar_numero(self):
        self.configurar_dia(tokens_por_dia=50)
        mensagens = self.interrompida_por('Limite diário de uso da instalação atingido. Tente novamente amanhã (UTC).')
        self.assertFalse([m for m in mensagens if re.search(r'\d', m)], mensagens)


if __name__ == '__main__':
    unittest.main()
