"""Frente 2 da economia: o esforço (output_config.effort) por etapa e tentativa, só Anthropic, congelado na conversa.

Provedor e cliente simulados; sem rede, sem chave real, sem chamada paga.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))

from comum import escrever_json, ler_json  # noqa: E402
import inferencia_api  # noqa: E402
from inferencia_api import ErroIA, Resposta, ler_inferencia  # noqa: E402
from provedor_anthropic import ProvedorAnthropic  # noqa: E402
import test_inferencia_api as servidor_api  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402
import test_retomada_codex as retomada  # noqa: E402
from test_provedores_api import ClienteAnthropic, StreamAnthropic, gerar, mensagem_anthropic  # noqa: E402
from agente_fluxo_fixture import encerrar_gerenciador, esperar  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402

AB = {'revisao': ['low', 'medium']}  # the configuration ready for the A/B: review at low, its second attempt at medium


class ConfiguracaoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def configurar(self, **extra):
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None, **extra})

    def test_sem_a_chave_o_esforco_de_cada_modelo(self):
        self.configurar()
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa, ())
        self.configurar(esforco_por_etapa={})
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa, ())

    def test_a_forma_aceita(self):
        self.configurar(esforco_por_etapa={'sintese': 'high', 'revisao': ['low', 'medium'], 'busca': None,
                                           'plano': [None, None], 'inventario': [None, 'max']}, janela_por_etapa=True)
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa,
                         (('inventario', (None, 'max')), ('revisao', ('low', 'medium')), ('sintese', ('high', 'high'))))

    def test_o_valor_fora_da_forma_falha_dizendo_a_chave(self):
        for valor in ({'classificador': 'low'}, {'revisao': 'baixo'}, {'revisao': ['low']}, {'revisao': ['low', 'medium', 'high']},
                      {'revisao': 3}, {'revisao': ['low', 'Low']}, ['revisao'], 'low'):
            with self.subTest(valor=valor):
                self.configurar(esforco_por_etapa=valor)
                with self.assertRaisesRegex(ErroIA, 'esforco_por_etapa'):
                    ler_inferencia(self.root)

    def test_sem_a_janela_e_recusado_com_qualquer_provedor(self):
        """R1 of the Agulha on e2df2378, decided by the Maestro (19/12/2026): without the window, each change of effort
        writes the whole conversation in the cache again."""
        self.assertEqual(inferencia_api.ESFORCO_SEM_JANELA, 'esforco_por_etapa exige janela_por_etapa true (sem a janela, '
                                                            'trocar o esforço regrava o cache inteiro).')
        for provedor in ('anthropic', 'openai'):
            for janela in ({}, {'janela_por_etapa': False}):
                with self.subTest(provedor=provedor, **janela):
                    escrever_json(self.root / 'configuracao.json', {'provedor': provedor, 'modelo_preferido': None,
                                                                    'esforco_por_etapa': AB, **janela})
                    with self.assertRaises(ErroIA) as recusa:
                        ler_inferencia(self.root)
                    self.assertEqual(str(recusa.exception), inferencia_api.ESFORCO_SEM_JANELA)
        self.configurar(esforco_por_etapa={'revisao': None, 'sintese': [None, None]})  # no level: nothing changes
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa, ())
        self.configurar(esforco_por_etapa=AB, janela_por_etapa=True)
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa, (('revisao', ('low', 'medium')),))

    def test_com_a_openai_fica_sem_efeito_e_a_mesa_nao_o_muda(self):
        self.configurar(esforco_por_etapa=AB, janela_por_etapa=True)
        escrever_json(inferencia_api._ajustes(self.root), {'provedor': 'openai', 'modelo_preferido': None})
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa, ())
        escrever_json(inferencia_api._ajustes(self.root), {'provedor': 'anthropic', 'esforco_por_etapa': {'sintese': 'max'}})
        self.assertEqual(ler_inferencia(self.root).esforco_por_etapa, (('revisao', ('low', 'medium')),))


class ProvedorTest(unittest.TestCase):
    def pedido(self, **esforco):
        cliente = ClienteAnthropic(StreamAnthropic([], mensagem_anthropic([])))
        provedor = ProvedorAnthropic('k', cliente=cliente)
        provedor.gerar(modelo='m', instrucoes='Regras.', historico=[{'papel': 'usuario', 'texto': 'Pergunta.'}],
                       ferramentas=[], max_tokens=100, ao_texto=lambda _: None, cancelado=lambda: False, **esforco)
        return cliente.kwargs

    def test_o_esforco_vai_em_output_config_e_sem_ele_nada_muda(self):
        self.assertEqual(self.pedido(esforco='low')['output_config'], {'effort': 'low'})
        self.assertNotIn('output_config', self.pedido())
        self.assertNotIn('output_config', self.pedido(esforco=None))
        cliente = ClienteAnthropic(StreamAnthropic([], mensagem_anthropic([])))
        gerar(ProvedorAnthropic('k', cliente=cliente))  # the call of the other tests, without the argument
        self.assertNotIn('output_config', cliente.kwargs)


class TurnoTest(servidor_api.Base):
    def setUp(self):
        super().setUp()
        self.esforcos = []
        original = self.sem_esforco = self.provedor.gerar  # its arguments are the OpenAI provider's: no esforco

        def gerar_com_esforco(**kwargs):
            self.esforcos.append(kwargs.pop('esforco', 'ausente'))
            return original(**kwargs)
        self.provedor.gerar = gerar_com_esforco

    def responder(self, n):
        self.provedor.roteiro = [Resposta('Feito.', (), {'entrada': 10, 'saida': 4}, None) for _ in range(n)]

    def test_o_turno_usa_o_esforco_da_tentativa_e_o_seguinte_volta_ao_padrao(self):
        self.responder(3)
        thread = self.iniciar_thread()
        for esforco in ('low', 'medium'):
            self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'esforco': esforco})
            self.proxima('turn/completed')
        self.turno(thread, 'b')
        self.proxima('turn/completed')
        self.assertEqual(self.esforcos, ['low', 'medium', 'ausente'])

    def test_o_esforco_malformado_ou_numa_conversa_da_openai_e_recusado_antes_de_chamar(self):
        thread = self.iniciar_thread()
        for esforco in ('baixo', 'LOW', 3, ''):
            with self.subTest(esforco=esforco), self.assertRaisesRegex(ErroIA, 'Esforço da etapa inválido'):
                self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'esforco': esforco})
        escrever_json(self.root / 'configuracao.json', {'provedor': 'openai', 'modelo_preferido': None})
        outra = self.iniciar_thread()
        with self.assertRaisesRegex(ErroIA, 'Esforço da etapa inválido'):
            self.servidor.call('turn/start', {'threadId': outra, 'input': [{'type': 'text', 'text': 'a'}], 'esforco': 'low'})
        self.assertEqual(self.esforcos, [])

    def test_o_catalogo_so_traz_o_esforco_quando_ha(self):
        self.assertNotIn('esforcoPorEtapa', self.servidor.call('model/list', {})['data'][0])
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None,
                                                        'esforco_por_etapa': {**AB, 'sintese': 'high'},
                                                        'janela_por_etapa': True})
        self.assertEqual(self.servidor.call('model/list', {})['data'][0]['esforcoPorEtapa'],
                         {'revisao': ['low', 'medium'], 'sintese': ['high', 'high']})

    def test_com_o_provedor_trocado_na_mesa_no_meio_da_pergunta_o_turno_segue_sem_o_esforco(self):
        """N1 of the Agulha on e2df2378: the conversation froze an effort with Anthropic, and the Mesa switched to OpenAI
        before the stage's turn. The turn used to fail with a TypeError of gerar(); the provider in use goes without it."""
        self.responder(1)
        thread = self.iniciar_thread()
        escrever_json(inferencia_api._ajustes(self.root), {'provedor': 'openai', 'modelo_preferido': None})
        self.provedor.gerar = self.sem_esforco
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-sintetica'}):
            self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'esforco': 'low'})
            turno = self.proxima('turn/completed')['params']['turn']
        self.assertEqual(turno['status'], 'completed', turno)
        self.assertEqual(len(self.provedor.chamadas), 1)


def catalogo(esforco):
    """The fake app-server of the resume tests, whose model/list gives ``esforco``."""
    class Servidor(fixture.FakeServer):
        def call(self, method, params=None):
            if method == 'model/list':
                self.calls.append((method, params))
                return {'data': [{'model': self.modelo, 'isDefault': True,
                                  **({'esforcoPorEtapa': dict(esforco)} if esforco else {})}], 'nextCursor': None}
            return super().call(method, params)
    return Servidor


def esforcos(manager):
    """The effort of every turn/start (None: the model's default), in the order sent."""
    return [params.get('esforco') for metodo, params in manager.rpc.calls if metodo == 'turn/start']


class CongeladoTest(retomada.Base):
    """Each stage's attempt its effort, frozen in the conversation: a resume in a new process does not read the catalog."""
    ESFORCO = {**AB, 'sintese': ['high', 'high']}

    def gerente(self, esforco):
        encerrar_gerenciador(self.manager)
        self.manager = Conversas(self.root, catalogo(esforco))
        self.addCleanup(encerrar_gerenciador, self.manager)
        return self.manager

    def revisao_em_duas_tentativas(self, manager, identifier):
        """The review's first attempt ends without a delivery; its second one delivers."""
        self.etapa(manager, identifier, 'revisao', entregar=False)
        ctx = manager.contexts[identifier]
        primeira = ctx['meta']['turn_id']
        manager.rpc.emit('turn/completed', {'turn': {'id': primeira, 'status': 'completed'}})
        esperar(lambda: ctx['meta'].get('tentativa_etapa') == 2 and ctx['meta'].get('turn_id') not in (None, primeira))
        self.etapa(manager, identifier, 'revisao')

    def test_cada_tentativa_leva_o_seu_e_a_retomada_nao_recongela(self):
        self.gerente(self.ESFORCO)
        identifier = self.fx.start()
        for stage in ('inventario', 'plano'):
            self.etapa(self.manager, identifier, stage)
        self.etapa(self.manager, identifier, 'busca', entregar=False)
        self.assertEqual(esforcos(self.manager), [None, None, None])
        self.travar_como_queda(self.manager, identifier)
        novo = Conversas(self.root, catalogo(None))
        self.addCleanup(encerrar_gerenciador, novo)
        novo.retomar(identifier)
        for stage in ('busca', 'geracao_inicial'):
            self.etapa(novo, identifier, stage)
        self.revisao_em_duas_tentativas(novo, identifier)
        self.etapa(novo, identifier, 'sintese')
        retomada.aguardar_fim(novo, identifier)
        self.assertEqual(esforcos(novo), [None, None, 'low', 'medium', 'high'])  # busca, geração, revisão 1 e 2, síntese
        self.assertNotIn('model/list', [m for m, _ in novo.rpc.calls])
        self.assertEqual(novo.contexts[identifier]['meta']['esforco_por_etapa'], self.ESFORCO)
        registro = ler_json(novo.contexts[identifier]['run'] / 'saidas/codex_execucao.json')
        self.assertEqual(registro['esforco_por_etapa'], self.ESFORCO)

    def test_sem_esforco_nenhum_turno_o_leva(self):
        self.gerente(None)
        identifier = self.fx.start()
        self.completar_de(self.manager, identifier, 'inventario')
        self.assertEqual(set(esforcos(self.manager)), {None})
        self.assertNotIn('esforco_por_etapa', self.manager.contexts[identifier]['meta'])


if __name__ == '__main__':
    unittest.main()
