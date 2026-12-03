"""Passo 4 da economia: um modelo por etapa (só Anthropic, só da lista permitida), congelado na conversa.

Provedor simulado e cliente simulado da régua; sem rede, sem chave real, sem chamada paga.
"""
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
        self.provedor.roteiro = [ErroIA('Resposta truncada.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}),
                                 ErroIA('Resposta truncada.', codigo='max_tokens', uso={'entrada': 10, 'saida': 4}, modelo='informado')]
        thread = self.iniciar_thread()
        for esperado in (HAIKU, 'informado'):
            self.servidor.call('turn/start', {'threadId': thread, 'input': [{'type': 'text', 'text': 'a'}], 'model': HAIKU})
            self.assertEqual(self.proxima('item/usage')['params']['modelo'], esperado)
            self.proxima('turn/completed')
        self.assertEqual([c['modelo'] for c in self.provedor.chamadas], [HAIKU, HAIKU])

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
            relatorios.append((relatorio, ler_json(run / 'saidas/codex_execucao.json') if (run / 'saidas/codex_execucao.json').exists() else None))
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
        self.assertEqual(modelos, {'inventario': {HAIKU}, 'plano': {HAIKU}, 'busca': {HAIKU}, 'geracao_inicial': {SONNET},
                                   'revisao': {SONNET}, 'sintese': {SONNET}})
        self.assertEqual(escopos[0]['modelos_por_etapa'], C)
        self.assertEqual(len(relatorios), 1)
        relatorio = relatorios[0][0]
        self.assertEqual({e: d['modelos'] for e, d in relatorio['etapas'].items()},
                         {e: sorted(m) for e, m in modelos.items()})
        [troca] = relatorio['trocas']
        self.assertEqual((troca['etapa'], troca['de'], troca['para']), ('geracao_inicial', HAIKU, SONNET))
        primeira = next(c for c in medida['chamadas'] if c['etapa'] == 'geracao_inicial')
        self.assertEqual(troca['tokens_regravados'], primeira['tokens']['gravado'])
        self.assertEqual(primeira['prefixo_estavel'], 0)  # the new model read nothing: everything was written again
        self.assertGreater(troca['micro_brl_regravado'], 0)
        self.assertEqual(sum(d['chamadas'] for d in relatorio['etapas'].values()), len(medida['chamadas']))

    def test_sem_modelo_por_etapa_nada_muda_nem_aparece(self):
        medida, relatorios, escopos = self.rodar(None)
        self.assertEqual({c['modelo'] for c in medida['chamadas']}, {SONNET})
        self.assertEqual(relatorios, [])
        self.assertNotIn('modelos_por_etapa', escopos[0])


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
        # One million tokens written at US$ 2.50, at 5.5 reais the dollar.
        self.assertEqual(relatorio['trocas'], [{'etapa': 'revisao', 'de': HAIKU, 'para': SONNET, 'tokens_regravados': 1000000,
                                                'micro_brl_regravado': 13750000}])


if __name__ == '__main__':
    unittest.main()
