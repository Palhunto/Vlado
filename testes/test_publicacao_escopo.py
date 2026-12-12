"""A publicação da Mesa (Fluxo.finalize) valida a cadeia de revisões em escopos de pedido (comum.pedido), um novo por
validação: aceita e recusa o mesmo que sem escopo (o caminho de antes), com a mesma primeira recusa e o mesmo efeito
no índice de achados. A exceção: um arquivo adulterado no meio da última validação, depois de a primeira evidência ser
conferida nela, não é mais recusado ali. A leitura seguinte, num pedido novo, recusa (P52); ver o último teste. Rodada
sintética do test_codex_integracao: sem rede, sem chave e sem modelo."""
import contextlib
import shutil
import unittest
from unittest import mock

import test_codex_integracao as fixture
from agente_fluxo_fixture import completar
import comum
from comum import ler_json
import fluxo_codex
import indice_achados
import registros_achados
from registros_achados import base, carregar


def _sem_escopo(novo=False):  # o caminho de antes da mudança: nenhum comum.pedido
    return contextlib.nullcontext()


class PublicacaoEmEscopoTest(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        self.fx = self
        identificador = self.start()
        completar(self.manager, identificador)
        ctx = self.manager.contexts[identificador]
        self.assertEqual(ctx['meta']['estado'], 'concluido', ctx['meta'].get('situacao'))
        self.pipeline, self.run = ctx['pipeline'], ctx['run']
        self.indice = self.run / 'saidas/achados/indices/g1'
        evidencia = carregar(self.root, 'alpha', self.run.name, 'r3_sintese')[0]['evidencias'][0]
        self.fonte = self.run / evidencia['original']
        self.assertTrue(self.fonte.is_file())

    @staticmethod
    def adulterar(caminho):
        """Acrescenta um byte ao arquivo e devolve como desfazer."""
        bruto = caminho.read_bytes()
        caminho.write_bytes(bruto + b' ')
        return lambda: caminho.write_bytes(bruto)

    def publicar(self, com_escopo, preparar=lambda: [], durante=None):
        """O que finalize faz a partir do índice de achados ausente: com os escopos, ou sem eles (o caminho de antes)."""
        shutil.rmtree(self.indice, ignore_errors=True)
        desfazer = []
        try:
            with contextlib.ExitStack() as pilha:
                if not com_escopo:
                    for modulo in (fluxo_codex, indice_achados):
                        pilha.enter_context(mock.patch.object(modulo, 'pedido', _sem_escopo))
                desfazer += preparar()
                if durante is not None:
                    pilha.enter_context(durante(desfazer))
                publicacao = self.pipeline.finalize()
            return ('aceita', publicacao, ler_json(self.indice / 'manifesto.json'))
        except Exception as exc:  # noqa: BLE001 (o resultado é comparado, inclusive a recusa)
            return ('recusa', type(exc).__name__, str(exc), self.indice.exists())
        finally:
            for passo in reversed(desfazer):
                passo()

    def comparar(self, esperado, **cenario):
        antes, agora = self.publicar(False, **cenario), self.publicar(True, **cenario)
        self.assertEqual(agora, antes)
        self.assertEqual(agora[0], esperado, agora)
        return agora

    def test_rodada_intacta_publica_igual_e_o_mesmo_indice(self):
        self.comparar('aceita')

    def test_fonte_adulterada_recusa_igual(self):
        self.comparar('recusa', preparar=lambda: [self.adulterar(self.fonte)])

    def test_revisao_anterior_adulterada_recusa_igual(self):
        self.comparar('recusa', preparar=lambda: [self.adulterar(base(self.run) / 'revisoes/r2_revisao/registros.json')])

    def test_indice_da_rodada_adulterado_recusa_igual(self):
        self.comparar('recusa', preparar=lambda: [self.adulterar(self.run / 'indice/v1/apuracao.sqlite')])

    def test_duas_adulteracoes_a_mesma_primeira_recusa(self):
        self.comparar('recusa', preparar=lambda: [self.adulterar(self.run / 'indice/v1/apuracao.sqlite'),
                                                   self.adulterar(base(self.run) / 'revisoes/r2_revisao/registros.json'),
                                                   self.adulterar(self.fonte)])

    def test_fonte_alterada_durante_a_construcao_recusa_na_construcao(self):
        """Entre a primeira carga e a reconferência de indice_achados.construir: recusada ali, sem índice, como antes
        (a reconferência num escopo novo não aproveita o que a primeira carga guardou)."""
        verificar_banco = indice_achados._verificar

        def durante(desfazer):
            def no_meio(con, data):
                desfazer.append(self.adulterar(self.fonte))
                return verificar_banco(con, data)
            return mock.patch.object(indice_achados, '_verificar', no_meio)
        resultado = self.comparar('recusa', durante=durante)
        self.assertFalse(resultado[3], 'a construção recusada não deixa índice')

    def test_fonte_alterada_depois_da_construcao_recusa_na_verificacao(self):
        construir = indice_achados.construir

        def durante(desfazer):
            def e_depois(*args):
                recibo = construir(*args)
                desfazer.append(self.adulterar(self.fonte))
                return recibo
            return mock.patch.object(indice_achados, 'construir', e_depois)
        resultado = self.comparar('recusa', durante=durante)
        self.assertTrue(resultado[3], 'recusada na verificação, com o índice já construído')

    def no_meio_da_ultima_validacao(self, alvo, visto):
        """Adultera ``alvo(evidencia)`` logo depois de a primeira evidência ser conferida em indice_achados.verificar, a
        última validação da publicação. Com a adulteração ainda no lugar, guarda em ``visto`` o que a leitura seguinte
        (carregar, num pedido novo) responde."""
        def durante(desfazer):
            estado = {'verificando': False, 'feito': False}
            verificar, conferir = indice_achados.verificar, registros_achados._conferir_evidencia

            def na_verificacao(*args):
                estado['verificando'] = True
                try:
                    return verificar(*args)
                finally:
                    estado['verificando'] = False

            def conferida(root, caso, rodada, run, evidencia, fontes, registrar):
                resultado = conferir(root, caso, rodada, run, evidencia, fontes, registrar)
                if estado['verificando'] and not estado['feito']:
                    estado['feito'] = True
                    desfazer.append(self.adulterar(alvo(evidencia)))
                return resultado

            @contextlib.contextmanager
            def cena():
                with mock.patch.object(indice_achados, 'verificar', na_verificacao), \
                        mock.patch.object(registros_achados, '_conferir_evidencia', conferida):
                    try:
                        yield
                    finally:
                        visto['adulterado'] = estado['feito']
                        try:
                            with comum.pedido(novo=True):
                                carregar(self.root, 'alpha', self.run.name, 'r3_sintese')
                            visto['leitura'] = 'aceita'
                        except ValueError as exc:
                            visto['leitura'] = f'recusa: {exc}'
            return cena()
        return durante

    def test_adulterado_no_meio_da_ultima_validacao_a_publicacao_aceita_e_a_leitura_seguinte_recusa(self):
        """A exceção à regra de que o que se confere não muda (Coruja, 12/12): dentro de um pedido, o arquivo já conferido
        não é conferido de novo. Sem escopo, a evidência seguinte via a adulteração e a publicação era recusada. Agora a
        publicação é aceita e a leitura seguinte, num pedido novo, recusa (P52): nada adulterado é servido."""
        for nome, alvo in (('a fonte da evidência', lambda evidencia: self.run / evidencia['original']),
                           ('o banco do índice da rodada', lambda evidencia: self.run / 'indice/v1/apuracao.sqlite')):
            with self.subTest(nome):
                visto_antes, visto = {}, {}
                antes = self.publicar(False, durante=self.no_meio_da_ultima_validacao(alvo, visto_antes))
                self.assertTrue(visto_antes['adulterado'])
                self.assertEqual(antes[0], 'recusa', antes)
                agora = self.publicar(True, durante=self.no_meio_da_ultima_validacao(alvo, visto))
                self.assertTrue(visto['adulterado'])
                self.assertEqual(agora[0], 'aceita', agora)
                self.assertTrue(visto['leitura'].startswith('recusa'), visto)
                self.assertTrue(visto_antes['leitura'].startswith('recusa'), visto_antes)


if __name__ == '__main__':
    unittest.main()
