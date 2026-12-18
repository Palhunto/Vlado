"""Passo 4 da economia: um modelo por etapa (só Anthropic, só da lista permitida), congelado na conversa.

Provedor simulado e cliente simulado da régua; sem rede, sem chave real, sem chamada paga.
"""
from decimal import Decimal
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from comum import ROOT, escrever_json, ler_json  # noqa: E402
import custo  # noqa: E402
import fluxo_codex  # noqa: E402
import inferencia_api  # noqa: E402
from inferencia_api import ErroIA, Resposta  # noqa: E402
import linha_de_base as base  # noqa: E402
import test_inferencia_api as servidor_api  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402
import test_retomada_codex as retomada  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, aguardar_threads, encerrar_gerenciador  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402

HAIKU, SONNET, SOL = 'claude-haiku-5-5', 'claude-sonnet-5-5', 'gpt-6.1-sol'
PERMITIDOS = {'orcamento': {'modelos_permitidos': [SONNET, SOL, HAIKU]}}
C = {'inventario': HAIKU, 'plano': HAIKU, 'busca': HAIKU}


class Raiz(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.configurar()

    def configurar(self, **extra):
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None, **PERMITIDOS, **extra})


class ConfiguracaoTest(Raiz):
    def test_as_etapas_sao_as_do_fluxo(self):
        self.assertEqual(inferencia_api.ETAPAS_COM_MODELO, fluxo_codex.ETAPAS)

    def test_a_forma_aceita(self):
        f = inferencia_api.modelos_por_etapa
        self.assertEqual(f(None, 'anthropic'), ())
        self.assertEqual(f({}, 'openai'), ())
        self.assertEqual(f({'busca': ' x ', 'inventario': 'y', 'sintese': None}, 'anthropic'), (('inventario', 'y'), ('busca', 'x')))
        self.assertEqual(f({'sintese': None}, 'openai'), ())
        for ruim in ([], 'x', {'comparacao': 'x'}, {'outra': 'x'}, {'busca': ''}, {'busca': ' '}, {'busca': 3}, {'busca': 'x' * 101}):
            with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                f(ruim, 'anthropic')
        with self.assertRaisesRegex(ValueError, 'só com a Anthropic'):
            f({'busca': 'x'}, 'openai')

    def test_lida_da_configuracao_e_dos_ajustes(self):
        self.assertEqual(inferencia_api.ler_inferencia(self.root).modelos_por_etapa, ())
        self.configurar(modelos_por_etapa=C)
        self.assertEqual(inferencia_api.ler_inferencia(self.root).modelos_por_etapa, tuple(C.items()))
        escrever_json(self.root / 'ajustes/inferencia.json', {'provedor': 'anthropic', 'modelo_preferido': None,
                                                              'modelos_por_etapa': {'sintese': HAIKU}})
        self.assertEqual(inferencia_api.ler_inferencia(self.root).modelos_por_etapa, (('sintese', HAIKU),))
        for ruim in ({'busca': 3}, {'outra': HAIKU}):
            escrever_json(self.root / 'ajustes/inferencia.json', {'provedor': 'anthropic', 'modelos_por_etapa': ruim})
            with self.subTest(ruim=ruim), self.assertRaisesRegex(ErroIA, 'modelos_por_etapa'):
                inferencia_api.ler_inferencia(self.root)
        escrever_json(self.root / 'ajustes/inferencia.json', {'provedor': 'openai', 'modelos_por_etapa': C})
        with self.assertRaisesRegex(ErroIA, 'só com a Anthropic'):
            inferencia_api.ler_inferencia(self.root)

    def test_salvar_confere_a_lista_e_guarda_so_o_que_foi_escolhido(self):
        self.configurar(orcamento={'modelos_permitidos': [SONNET, SOL]})
        with self.assertRaisesRegex(ValueError, f'{HAIKU} não está entre os permitidos'):
            inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelos_por_etapa': C})
        self.assertFalse((self.root / 'ajustes/inferencia.json').exists())
        self.configurar()
        resumo = inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelos_por_etapa': {**C, 'sintese': None}})
        self.assertEqual(resumo['modelos_por_etapa'], C)
        self.assertEqual(ler_json(self.root / 'ajustes/inferencia.json')['modelos_por_etapa'], C)
        # The panel of today does not send the field: what was saved stays.
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelo_preferido': None})
        self.assertEqual(ler_json(self.root / 'ajustes/inferencia.json')['modelos_por_etapa'], C)
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelos_por_etapa': {}})
        self.assertNotIn('modelos_por_etapa', ler_json(self.root / 'ajustes/inferencia.json'))
        # OpenAI keeps one model: what was chosen for Anthropic does not go with it, and asking for it is refused.
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelos_por_etapa': C})
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'openai'})
        self.assertEqual(ler_json(self.root / 'ajustes/inferencia.json'), {'provedor': 'openai', 'modelo_preferido': None})
        with self.assertRaisesRegex(ValueError, 'só com a Anthropic'):
            inferencia_api.salvar_inferencia(self.root, {'provedor': 'openai', 'modelos_por_etapa': C})

    def test_sem_modelo_por_etapa_o_ajuste_e_o_de_sempre(self):
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelo_preferido': None})
        self.assertEqual(ler_json(self.root / 'ajustes/inferencia.json'), {'provedor': 'anthropic', 'modelo_preferido': None})


class TurnoTest(servidor_api.Base):
    def setUp(self):
        super().setUp()
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': SONNET,
                                                        'max_tokens_saida': 2048, **PERMITIDOS})

    def responder(self, *modelos):
        self.provedor.roteiro = [Resposta('Feito.', (), {'entrada': 10, 'saida': 4}, None) for _ in modelos]

    def test_o_turno_usa_o_modelo_da_etapa_e_o_seguinte_volta_ao_da_conversa(self):
        self.responder(HAIKU, SONNET)
        thread = self.iniciar_thread()
        self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'model': HAIKU})
        self.assertEqual(self.proxima('item/usage')['params']['modelo'], HAIKU)
        self.proxima('turn/completed')
        self.turno(thread, 'b')
        self.assertEqual(self.proxima('item/usage')['params']['modelo'], 'modelo-sintetico')
        self.proxima('turn/completed')
        self.assertEqual([c['modelo'] for c in self.provedor.chamadas], [HAIKU, 'modelo-sintetico'])

    def test_a_chamada_que_falha_registra_o_uso_no_modelo_do_turno(self):
        """The merge of the P90 with the step 4: a billed call that fails without its model goes to the model of the turn."""
        # At the default ceiling a cut call is not repeated (inferencia_api._laco repeats only a ceiling below it, since
        # the saida-padrao): one call per turn, as this test counts.
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': SONNET,
                                                        'max_tokens_saida': inferencia_api.MAX_TOKENS_PADRAO, **PERMITIDOS})
        self.provedor.roteiro = [ErroIA('Resposta truncada.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}),
                                 ErroIA('Resposta truncada.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}, modelo='informado')]
        thread = self.iniciar_thread()
        for esperado in (HAIKU, 'informado'):
            self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'model': HAIKU})
            self.assertEqual(self.proxima('item/usage')['params']['modelo'], esperado)
            self.proxima('turn/completed')
        self.assertEqual([c['modelo'] for c in self.provedor.chamadas], [HAIKU, HAIKU])

    def test_conversa_da_openai_nao_aceita_modelo_no_turno(self):
        escrever_json(self.root / 'configuracao.json', {'provedor': 'openai', 'modelo_preferido': SOL, **PERMITIDOS})
        thread = self.iniciar_thread()
        for modelo in (SOL, HAIKU):
            with self.subTest(modelo=modelo), self.assertRaisesRegex(ErroIA, 'só com a Anthropic'):
                self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'model': modelo})
        self.assertEqual(self.provedor.chamadas, [])

    def test_o_modelo_fora_da_lista_ou_malformado_e_recusado_antes_de_chamar(self):
        thread = self.iniciar_thread()
        for modelo, erro in (('claude-opus-5-5', 'não está entre os permitidos'), ('', 'inválido'), (3, 'inválido'), (SOL, 'não está')):
            with self.subTest(modelo=modelo), self.assertRaisesRegex(ErroIA, erro):
                self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'model': modelo})
        self.assertEqual(self.provedor.chamadas, [])

    def test_o_catalogo_so_traz_modelos_por_etapa_quando_ha(self):
        self.assertNotIn('modelosPorEtapa', self.servidor.call('model/list', {})['data'][0])
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': SONNET, **PERMITIDOS,
                                                        'modelos_por_etapa': C})
        self.assertEqual(self.servidor.call('model/list', {})['data'][0]['modelosPorEtapa'], C)
        self.assertIsNone(self.servidor.call('account/read', {})['account'].get('recusa_modelo'))
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': SONNET,
                                                        'modelos_por_etapa': C})
        self.assertIn(f'{HAIKU} não está entre os permitidos', self.servidor.call('account/read', {})['account']['recusa_modelo'])


class PerguntaTest(unittest.TestCase):
    """A whole question through the ruler's simulated client: the model each request carries, stage by stage."""

    def rodar(self, por_etapa):
        montar, relatorios, escopos = base.montar, [], []

        def montar_com(root):
            montar(root)
            config = ler_json(root / 'configuracao.json')
            escrever_json(root / 'configuracao.json', {**config, **PERMITIDOS, **({'modelos_por_etapa': por_etapa} if por_etapa else {})})
        por_etapa_original = custo.custo_por_etapa

        def guardar(root, run):
            relatorio = por_etapa_original(root, run)
            relatorios.append((relatorio, ler_json(run / 'saidas/codex_execucao.json') if (run / 'saidas/codex_execucao.json').exists() else None,
                               ler_json(run / 'registro.json').get('escopo')))
            return relatorio
        evento = base.codex_apuracao.Conversas._event

        def ver(conversas, identifier, tipo, dados):
            if tipo == 'escopo':
                escopos.append(dados)
            return evento(conversas, identifier, tipo, dados)
        with mock.patch.object(base, 'montar', montar_com), mock.patch.object(custo, 'custo_por_etapa', guardar), \
                mock.patch.object(base.codex_apuracao.Conversas, '_event', ver), mock.patch('codex_apuracao.log'):
            medida = base.rodar(base.PERFIS['sem_recusa'])
        return medida, relatorios, escopos

    def test_cada_etapa_pede_o_seu_modelo_e_o_relatorio_diz_quanto_a_troca_regravou(self):
        medida, relatorios, escopos = self.rodar(C)
        modelos = {}
        for c in medida['chamadas']:
            modelos.setdefault(c['etapa'], set()).add(c['modelo'])
        # The scope classifier (item 13, camada c) is out of the choice per stage: the cheapest model, before the round.
        self.assertEqual(modelos, {'classificador': {HAIKU}, 'inventario': {HAIKU}, 'plano': {HAIKU}, 'busca': {HAIKU},
                                   'geracao_inicial': {SONNET}, 'revisao': {SONNET}, 'sintese': {SONNET}})
        self.assertEqual(escopos[0]['modelos_por_etapa'], C)
        self.assertEqual(len(relatorios), 1)
        relatorio, _, escopo = relatorios[0]
        # Every call of the question in the report, each in its stage, the classifier's too, at the reais the round recorded.
        self.assertEqual({e: d['modelos'] for e, d in relatorio['etapas'].items()},
                         {e: sorted(m) for e, m in modelos.items()})
        self.assertEqual(relatorio['etapas']['classificador'], {'modelos': [HAIKU], 'chamadas': 1, 'chamadas_faixa_alta': 0,
                                                                'micro_brl': int(Decimal(escopo['classificador']['custo_brl']) * 1000000)})
        self.assertGreater(relatorio['etapas']['classificador']['micro_brl'], 0)
        [troca] = relatorio['trocas']
        self.assertEqual((troca['etapa'], troca['de'], troca['para']), ('geracao_inicial', HAIKU, SONNET))
        primeira = next(c for c in medida['chamadas'] if c['etapa'] == 'geracao_inicial')
        self.assertEqual(troca['tokens_gravados'], primeira['tokens']['gravado'])
        self.assertEqual(primeira['prefixo_estavel'], 0)  # the new model read nothing: everything was written again
        # Without the change it would read what the call before had in its prompt, and write only the rest.
        anterior = medida['chamadas'][medida['chamadas'].index(primeira) - 1]
        # Estimated from this round's turns of stage on one model (inventario > plano > busca, geracao > revisao > sintese); the
        # classifier's call, before the round and with no cache, is not one of them.
        rodada = [c for c in medida['chamadas'] if c['etapa'] != 'classificador']
        mesmas = [(c['tokens']['lido'], c['tokens']['lido'] + c['tokens']['gravado']) for a, c in zip(rodada, rodada[1:])
                  if c['etapa'] != a['etapa'] and c['modelo'] == a['modelo']]
        self.assertEqual(len(mesmas), 4)
        prompt = primeira['tokens']['lido'] + primeira['tokens']['gravado']
        self.assertEqual((troca['base'], troca['tokens_que_leria_sem_troca']),
                         ('viradas_sem_troca', prompt * sum(m[0] for m in mesmas) // sum(m[1] for m in mesmas)))
        self.assertLess(troca['tokens_que_leria_sem_troca'], troca['tokens_gravados'])
        del anterior
        self.assertGreater(troca['micro_brl_gravado'], troca['micro_brl_a_mais'])
        self.assertGreater(troca['micro_brl_a_mais'], 0)
        self.assertEqual(sum(d['chamadas'] for d in relatorio['etapas'].values()), len(medida['chamadas']))

    def test_sem_modelo_por_etapa_nada_muda_nem_aparece(self):
        medida, relatorios, escopos = self.rodar(None)
        modelos = {}
        for c in medida['chamadas']:
            modelos.setdefault(c['etapa'], set()).add(c['modelo'])
        # Only the six stages: the scope classifier (item 13, camada c) is out of the choice per stage.
        self.assertEqual({e: m for e, m in modelos.items() if e != 'classificador'}, dict.fromkeys(fluxo_codex.ETAPAS, {SONNET}))
        self.assertEqual(relatorios, [])
        self.assertNotIn('modelos_por_etapa', escopos[0])


def catalogo(por_etapa, falhar_no_inicio=False):
    """The fake app-server of the resume tests, whose model/list gives ``por_etapa``."""
    class Servidor(fixture.FakeServer):
        def call(self, method, params=None):
            if method == 'model/list':
                self.calls.append((method, params))
                return {'data': [{'model': self.modelo, 'isDefault': True,
                                  **({'modelosPorEtapa': dict(por_etapa)} if por_etapa else {})}], 'nextCursor': None}
            if method == 'thread/start' and falhar_no_inicio:
                self.calls.append((method, params))
                raise RuntimeError('falha sintética ao abrir a conversa')
            return super().call(method, params)
    return Servidor


def turnos(manager):
    """The model of every turn/start (None: the conversation's), in the order sent: one turn per stage, in the order of the
    stages, in these tests."""
    return [params.get('model') for metodo, params in manager.rpc.calls if metodo == 'turn/start']


class CongeladoTest(retomada.Base):
    """Each stage its own model, frozen in the conversation: a resume in a new process does not read the catalog again."""
    CADA_UM = {'inventario': HAIKU, 'plano': 'claude-opus-5-5', 'busca': 'claude-sonnet-5', 'sintese': 'claude-fable-5-2'}

    def gerente(self, por_etapa, **extra):
        encerrar_gerenciador(self.manager)
        self.manager = Conversas(self.root, catalogo(por_etapa, **extra))
        self.addCleanup(encerrar_gerenciador, self.manager)
        return self.manager

    def test_cada_etapa_leva_o_seu_e_a_retomada_nao_recongela(self):
        self.gerente(self.CADA_UM)
        identifier = self.fx.start()
        for stage in ('inventario', 'plano'):
            self.etapa(self.manager, identifier, stage)
        self.etapa(self.manager, identifier, 'busca', entregar=False)
        self.assertEqual(turnos(self.manager), [HAIKU, 'claude-opus-5-5', 'claude-sonnet-5'])  # inventario, plano, busca
        self.travar_como_queda(self.manager, identifier)
        novo = Conversas(self.root, catalogo({e: 'outro-modelo' for e in retomada.ETAPAS}))
        self.addCleanup(encerrar_gerenciador, novo)
        novo.retomar(identifier)
        self.completar_de(novo, identifier, 'busca')
        self.assertEqual(turnos(novo), ['claude-sonnet-5', None, None, 'claude-fable-5-2'])  # busca to sintese
        self.assertNotIn('model/list', [m for m, _ in novo.rpc.calls])
        self.assertEqual(novo.contexts[identifier]['meta']['modelos_por_etapa'], self.CADA_UM)

    def test_a_tentativa_que_nao_abriu_a_conversa_nao_deixa_escolha(self):
        """R2: a first attempt reads the catalog and fails before the conversation opens; the next one reads it again, whole."""
        self.gerente(self.CADA_UM, falhar_no_inicio=True)
        identifier = self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.'})['conversa']
        aguardar_fim(self.manager, identifier)
        self.assertEqual(self.manager.contexts[identifier]['meta'].get('modelos_por_etapa'), self.CADA_UM)
        aguardar_threads(self.manager)
        novo = Conversas(self.root, catalogo(None))
        self.addCleanup(encerrar_gerenciador, novo)
        novo.retomar(identifier)
        self.etapa(novo, identifier, 'inventario')
        self.etapa(novo, identifier, 'plano', entregar=False)
        self.assertEqual(turnos(novo), [None, None])
        self.assertNotIn('modelos_por_etapa', novo.contexts[identifier]['meta'])


class RelatorioTest(unittest.TestCase):
    def test_o_que_nao_se_le_fica_de_fora(self):
        with tempfile.TemporaryDirectory() as pasta:
            run = Path(pasta) / 'execucoes/c/R001'
            (run / 'saidas').mkdir(parents=True)
            escrever_json(run / 'saidas/api_uso_0001.json', {'etapa': 'busca', 'modelo': HAIKU, 'uso': {'cache_escrita_5m': 10},
                                                              'custo': {'micro_brl': 5, 'faixa': 'alta', 'cambio_brl_por_usd': '5.5'}})
            (run / 'saidas/api_uso_0002.json').write_text('{', encoding='utf-8')
            escrever_json(run / 'saidas/api_uso_0003.json', {'etapa': 'revisao', 'modelo': SONNET, 'uso': {'cache_escrita_5m': 1000000, 'cache_leitura': 500, 'entrada': 7, 'saida': 9},
                                                              'custo': {'micro_brl': 7, 'cambio_brl_por_usd': '5.5'}})
            escrever_json(run / 'saidas/api_uso_0004.json', ['x'])
            relatorio = custo.custo_por_etapa(ROOT, run)
        self.assertEqual(relatorio['etapas'], {
            'busca': {'modelos': [HAIKU], 'chamadas': 1, 'micro_brl': 5, 'chamadas_faixa_alta': 1},
            'revisao': {'modelos': [SONNET], 'chamadas': 1, 'micro_brl': 7, 'chamadas_faixa_alta': 0}})
        # One million tokens written at US$ 2.50, at 5.5 reais the dollar; without the change, the 10 of the call before would be
        # read at US$ 0.10 instead of written at 2.50: what the change costs more.
        self.assertEqual(relatorio['trocas'], [{'etapa': 'revisao', 'de': HAIKU, 'para': SONNET, 'tokens_gravados': 1000000,
                                                'tokens_que_leria_sem_troca': 10, 'base': 'teto', 'micro_brl_gravado': 13750000,
                                                'micro_brl_a_mais': 132}])

    def test_a_troca_e_cobrada_na_faixa_que_a_chamada_inteira_pagou(self):
        with tempfile.TemporaryDirectory() as pasta:
            run = Path(pasta) / 'execucoes/c/R001'
            (run / 'saidas').mkdir(parents=True)
            escrever_json(run / 'saidas/api_uso_0001.json', {'etapa': 'busca', 'modelo': SONNET, 'uso': {'cache_leitura': 90000, 'cache_escrita_5m': 10000},
                                                              'custo': {'micro_brl': 1, 'cambio_brl_por_usd': '5.5'}})
            escrever_json(run / 'saidas/api_uso_0002.json', {'etapa': 'geracao_inicial', 'modelo': HAIKU, 'uso': {'cache_escrita_5m': 120000, 'saida': 5},
                                                              'custo': {'micro_brl': 1, 'faixa': 'alta', 'cambio_brl_por_usd': '5.5'}})
            [troca] = custo.custo_por_etapa(ROOT, run)['trocas']
        # 120 thousand of prompt: the high tier, US$ 0.625 to write and 0.05 to read. Written: 0.075; the 100 thousand that would
        # be read cost 0.0625 to write against 0.005 to read: 0.0575 more, at 5.5 reais the dollar.
        self.assertEqual((troca['tokens_gravados'], troca['tokens_que_leria_sem_troca'], troca['base'], troca['micro_brl_gravado'],
                          troca['micro_brl_a_mais']), (120000, 100000, 'teto', 412500, 316250))

    def test_o_teto_nunca_le_mais_do_que_a_chamada_gravou(self):
        with tempfile.TemporaryDirectory() as pasta:
            run = Path(pasta) / 'execucoes/c/R001'
            (run / 'saidas').mkdir(parents=True)
            escrever_json(run / 'saidas/api_uso_0001.json', {'etapa': 'busca', 'modelo': SONNET, 'uso': {'cache_leitura': 500000},
                                                              'custo': {'micro_brl': 1, 'cambio_brl_por_usd': '5.5'}})
            escrever_json(run / 'saidas/api_uso_0002.json', {'etapa': 'geracao_inicial', 'modelo': HAIKU, 'uso': {'cache_escrita_5m': 1000},
                                                              'custo': {'micro_brl': 1, 'cambio_brl_por_usd': '5.5'}})
            [troca] = custo.custo_por_etapa(ROOT, run)['trocas']
        self.assertEqual((troca['tokens_que_leria_sem_troca'], troca['base']), (1000, 'teto'))

    def test_sem_a_troca_leria_o_que_as_viradas_de_um_modelo_so_leram(self):
        with tempfile.TemporaryDirectory() as pasta:
            run = Path(pasta) / 'execucoes/c/R001'
            (run / 'saidas').mkdir(parents=True)
            for n, (etapa, modelo, uso) in enumerate((
                    ('inventario', SONNET, {'cache_escrita_5m': 1000}), ('plano', SONNET, {'cache_leitura': 800, 'cache_escrita_5m': 200}),
                    ('plano', SONNET, {'cache_leitura': 1000, 'cache_escrita_5m': 500}), ('busca', HAIKU, {'cache_escrita_5m': 10000})), 1):
                escrever_json(run / f'saidas/api_uso_{n:04}.json', {'etapa': etapa, 'modelo': modelo, 'uso': uso,
                                                                    'custo': {'micro_brl': 1, 'cambio_brl_por_usd': '5.5'}})
            [troca] = custo.custo_por_etapa(ROOT, run)['trocas']
        # The one turn of stage on one model read 800 of 1000: without the change, 8000 of these 10000 would be read. At the Haiku's
        # low tier, 8000 x (0.125 - 0.01) per million, at 5.5 reais.
        self.assertEqual((troca['tokens_que_leria_sem_troca'], troca['base'], troca['micro_brl_a_mais']), (8000, 'viradas_sem_troca', 5060))

    def test_o_classificador_conta_na_etapa_dele_e_fica_fora_das_trocas(self):
        """Item 13: the scope classifier's call, before the round, counts from the round's record, first, at the reais it was
        billed. The round's first call, on another model, is no change: the classifier's prompt is its own, with no cache."""
        classificador = {'modelo': HAIKU, 'categoria': 'apuracao', 'custo_brl': '0.001234',
                         'tokens': {'entrada_sem_cache': 300, 'saida': 2}}
        with tempfile.TemporaryDirectory() as pasta:
            run = Path(pasta) / 'execucoes/c/R001'
            (run / 'saidas').mkdir(parents=True)
            escrever_json(run / 'saidas/api_uso_0001.json', {'etapa': 'inventario', 'modelo': SONNET, 'uso': {'cache_escrita_5m': 1000},
                                                              'custo': {'micro_brl': 5, 'cambio_brl_por_usd': '5.5'}})

            def relatorio(escopo):
                escrever_json(run / 'registro.json', {'rodada': 'R001', 'escopo': escopo})
                return custo.custo_por_etapa(ROOT, run)
            feito = relatorio({'sinal_da_porta': False, 'classificador': classificador})
            self.assertEqual(list(feito['etapas']), ['classificador', 'inventario'])
            self.assertEqual(feito['etapas']['classificador'], {'modelos': [HAIKU], 'chamadas': 1, 'micro_brl': 1234,
                                                                'chamadas_faixa_alta': 0})
            self.assertEqual(feito['trocas'], [])
            # The tier is the one the table gives its tokens (the Haiku's high one starts above 100 thousand). Reais that cannot be
            # read count nothing, and the call still counts.
            alta = relatorio({'classificador': {**classificador, 'tokens': {'entrada_sem_cache': 100001, 'saida': 2}}})
            self.assertEqual(alta['etapas']['classificador']['chamadas_faixa_alta'], 1)
            for ruim in ('x', '-0.000001', 'NaN', None):
                with self.subTest(custo_brl=ruim):
                    self.assertEqual(relatorio({'classificador': {**classificador, 'custo_brl': ruim}})['etapas']['classificador'],
                                     {'modelos': [HAIKU], 'chamadas': 1, 'micro_brl': 0, 'chamadas_faixa_alta': 0})
            # A question that did not call it ("Enviar mesmo assim"), a record without its model, one that cannot be read: no
            # such stage.
            for escopo in ({'sinal_da_porta': False, 'enviada_apos_trava': {'id': 'trava-sintetica', 'categoria': 'fora_do_escopo'}},
                           {'classificador': {**classificador, 'modelo': None}}, {'classificador': 'x'}, None, 'x'):
                with self.subTest(escopo=escopo):
                    self.assertEqual(list(relatorio(escopo)['etapas']), ['inventario'])
            (run / 'registro.json').write_text('{', encoding='utf-8')
            self.assertEqual(list(custo.custo_por_etapa(ROOT, run)['etapas']), ['inventario'])


if __name__ == '__main__':
    unittest.main()
