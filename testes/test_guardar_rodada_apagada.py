"""A publicação do "guardar" roda na thread da ferramenta, que o apagamento definitivo não espera: uma apuração apagada
de vez no meio dela não volta a existir (família do A3 da Tranca). A trava e os recibos dos achados, a revisão em
preparação e os candidatos dos quadros só criam pastas abaixo de uma rodada que existe (comum.criar_abaixo); rodada
sumida é RodadaAusente, e a ferramenta descarta a entrega com log. Só fixtures sintéticas: a rodada do
test_codex_integracao, sem rede, sem chave e sem modelo."""
import contextlib
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import test_codex_integracao as fixture
from agente_fluxo_fixture import entrega, esperar
import comum
import fluxo_codex
import indice_sqlite
import registros_achados
import sugestoes_quadros


class RodadaApagadaUnidadeTest(unittest.TestCase):
    """Trava, recibo e candidatos dos quadros diante de uma rodada apagada antes ou no meio da gravação."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caso = Path(pasta.name) / 'execucoes' / 'caso_a'
        self.run = self.caso / 'R001'
        (self.run / 'saidas').mkdir(parents=True)

    def assertNadaRecriado(self):
        self.assertFalse(self.run.exists(), 'a rodada apagada voltou a existir')

    @staticmethod
    def dados():
        return {'caso_id': 'caso_a', 'rodada': 'R001', 'revisao': 'r3_sintese', 'achados': []}

    @staticmethod
    def conferir(lista, data):
        return [], []

    def test_trava_e_recibo_de_rodada_apagada_antes(self):
        shutil.rmtree(self.caso)
        with self.assertRaises(comum.RodadaAusente):
            with registros_achados.trava(self.run):
                self.fail('a trava não pode ser tomada numa rodada apagada')
        with self.assertRaises(comum.RodadaAusente):
            registros_achados.recibo(self.run, 'registrar', estado='falha', erro='sintético')
        self.assertFalse(self.caso.exists())

    def test_rodada_apagada_com_a_trava_tomada(self):
        """O erro que sai é o da rodada, e não o da trava que sumiu com ela."""
        with self.assertRaises(comum.RodadaAusente) as erro:
            with registros_achados.trava(self.run):
                shutil.rmtree(self.run)  # o apagamento definitivo chega agora
                registros_achados.recibo(self.run, 'registrar', estado='publicado_sem_indice')
        self.assertIs(type(erro.exception), comum.RodadaAusente)
        self.assertNadaRecriado()
        # Sem erro dentro do bloco, a trava que sumiu com a rodada também não vira erro.
        (self.run / 'saidas').mkdir(parents=True)
        with registros_achados.trava(self.run):
            shutil.rmtree(self.run)
        self.assertNadaRecriado()

    def test_rodada_que_existe_ganha_so_as_pastas_de_baixo(self):
        with registros_achados.trava(self.run):
            self.assertTrue((self.run / 'saidas/achados/.trava').is_file())
            recibo = registros_achados.recibo(self.run, 'registrar', estado='sintetico')
        self.assertFalse((self.run / 'saidas/achados/.trava').exists())
        self.assertTrue((self.run / recibo['arquivo_recibo']).is_file())
        gravado = sugestoes_quadros.gravar(self.run, self.dados(), [], 'sintetica', conferir_lista=self.conferir)
        self.assertEqual(comum.ler_json(sugestoes_quadros.caminho(self.run, 'r3_sintese')), gravado)
        # A trava ainda presa (operação concorrente) e a que sumiu com a rodada de pé continuam erros, como antes.
        with self.assertRaises(FileNotFoundError) as erro:
            with registros_achados.trava(self.run):
                with self.assertRaisesRegex(ValueError, 'trava de achados existente'):
                    with registros_achados.trava(self.run):
                        pass
                (self.run / 'saidas/achados/.trava').unlink()  # alguém tirou a trava enquanto ela estava presa
        self.assertNotIsInstance(erro.exception, comum.RodadaAusente)
        self.assertTrue(self.run.is_dir())

    def test_candidatos_dos_quadros_de_rodada_apagada(self):
        def apagar_e_conferir(lista, data):
            shutil.rmtree(self.run)  # entre a conferência e as pastas
            return [], []
        with self.assertRaises(comum.RodadaAusente):
            sugestoes_quadros.gravar(self.run, self.dados(), [], 'sintetica', conferir_lista=apagar_e_conferir)
        self.assertNadaRecriado()
        # Apagada entre o arquivo preparado e a troca: o preparado some com ela, e a troca não recria nada.
        (self.run / 'saidas').mkdir(parents=True)
        trocar = sugestoes_quadros.os.replace

        def apagar_e_trocar(origem, destino):
            shutil.rmtree(self.run)
            return trocar(origem, destino)
        with mock.patch.object(sugestoes_quadros.os, 'replace', apagar_e_trocar), \
                self.assertRaises(comum.RodadaAusente):
            sugestoes_quadros.gravar(self.run, self.dados(), [], 'sintetica', conferir_lista=self.conferir)
        self.assertNadaRecriado()


class GuardarComRodadaApagadaTest(unittest.TestCase):
    """O caminho de verdade: a ferramenta "guardar" de uma conversa simulada, com o apagamento definitivo no meio da
    publicação da geração inicial (a revisão r1_busca)."""
    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        self.fechamentos, registrar = [], indice_sqlite.ao_sair

        def anotar(fechar):  # as conexões do índice que o escopo do pedido fecha ao sair (ver apagar_de_vez)
            self.fechamentos.append(fechar)
            registrar(fechar)
        remendo = mock.patch.object(indice_sqlite, 'ao_sair', anotar)
        remendo.start()
        self.addCleanup(remendo.stop)
        self.identificador = self.start()
        self.ctx = self.manager.contexts[self.identificador]
        self.run = self.ctx['run']
        self.refs = {}
        for etapa in ('inventario', 'plano', 'busca'):
            self.entregar(etapa)
        self.esperar_etapa('geracao_inicial')

    def apagar_de_vez(self):
        """O apagamento definitivo da rodada, agora. No Linux (o servidor) ele passa com o índice aberto no escopo do
        pedido; no Windows, não: fechar antes as conexões do escopo faz aqui o que lá acontece."""
        for fechar in self.fechamentos:
            fechar()
        shutil.rmtree(self.run)

    def esperar_etapa(self, etapa):
        meta = self.ctx['meta']
        esperar(lambda: meta.get('etapa') == etapa and meta.get('turn_id'))

    def tool(self, args):
        return self.manager.ferramenta(self.identificador, args)[0]

    def entregar(self, etapa):
        self.esperar_etapa(etapa)
        texto = entrega(etapa, self.tool, self.refs, instrucoes=self.ctx['meta'].get('instrucoes'))
        self.tool({'acao': 'guardar', 'etapa': etapa, 'texto': texto})
        turno = self.ctx['meta']['turn_id']
        self.manager.rpc.emit('item/completed', {'item': {'id': 'msg-' + turno, 'type': 'agentMessage',
                              'phase': 'final_answer', 'text': 'Etapa sintética entregue.'}})
        self.manager.rpc.emit('turn/completed', {'turn': {'id': turno, 'status': 'completed'}})

    def guardar_com_apagamento(self, remendo):
        texto = entrega('geracao_inicial', self.tool, self.refs, instrucoes=self.ctx['meta'].get('instrucoes'))
        with contextlib.ExitStack() as pilha:
            pilha.enter_context(remendo)
            registro = pilha.enter_context(self.assertLogs('vlado.conversas', 'WARNING'))
            with self.assertRaisesRegex(ValueError, 'A apuração não existe mais'):
                self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': texto})
        self.assertTrue(any('apagada durante o guardar' in linha and 'descartada' in linha for linha in registro.output),
                        registro.output)
        self.assertFalse(self.run.exists(), 'a rodada apagada voltou a existir')
        self.assertNotIn('geracao_inicial', self.ctx['pipeline'].accepted)

    def apagar_na_conferencia(self, vez, depois=False):
        """Apaga a rodada na ``vez``-ésima conferência da publicação (1: antes de tudo; 2: a revisão já escrita na
        pasta de preparação), antes ou ``depois`` dela."""
        validar, chamadas = registros_achados.validar, []

        def validar_e_apagar(*args, **kwargs):
            chamadas.append(1)
            if len(chamadas) == vez and not depois:
                self.apagar_de_vez()
            resultado = validar(*args, **kwargs)
            if len(chamadas) == vez and depois:
                self.apagar_de_vez()
            return resultado
        return mock.patch.object(registros_achados, 'validar', validar_e_apagar)

    def test_apagada_antes_da_primeira_conferencia(self):
        self.guardar_com_apagamento(self.apagar_na_conferencia(1))

    def test_apagada_com_a_revisao_ja_escrita_na_preparacao(self):
        """A revisão está escrita na pasta de preparação e conferida de novo: nem a pasta das revisões nem o recibo de
        falha recriam a rodada."""
        self.guardar_com_apagamento(self.apagar_na_conferencia(2, depois=True))

    def test_apagada_antes_do_recibo_da_publicacao(self):
        recibo = registros_achados.recibo

        def apagar_e_recibo(run, operacao, **valores):
            if valores.get('estado') == 'publicado_sem_indice':
                self.apagar_de_vez()
            return recibo(run, operacao, **valores)
        self.guardar_com_apagamento(mock.patch.object(registros_achados, 'recibo', apagar_e_recibo))

    def test_apagada_antes_do_artefato_da_etapa(self):
        """Um erro qualquer com a rodada já apagada (aqui, o do artefato) também vira RodadaAusente: o estado do fluxo
        não é gravado e a entrega é descartada com log."""
        artefato = fluxo_codex.Fluxo.artifact

        def apagar_e_gravar(fluxo, *args, **kwargs):
            self.apagar_de_vez()
            return artefato(fluxo, *args, **kwargs)
        self.guardar_com_apagamento(mock.patch.object(fluxo_codex.Fluxo, 'artifact', apagar_e_gravar))


if __name__ == '__main__':
    unittest.main()
