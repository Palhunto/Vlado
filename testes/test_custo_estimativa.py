"""Item 4 da Onda 4: o custo da pergunta em reais antes, durante e depois (CONTRATO_CUSTO_ONDA4).

- Antes: ``codex-estimativa`` dá a faixa do p25 ao p75 das últimas 20 análises concluídas desta apuração, do mesmo
  tipo e dos mesmos modelos por etapa (com pelo menos 3), ou a dos preços: as chamadas da pergunta típica da régua
  (``perfil_estimativa``), cada uma pelo modelo da sua etapa, até elas vezes a margem de segurança; sem o perfil, a
  estimativa mínima a estimativa típica de antes (docs/VERIFICACAO.md l. 20, 35 e 51). E o aviso de cota de quem
  pergunta, sem número. A retomada estima só as etapas que faltam.
- Isolamento (condição do Maestro): a estimativa de uma apuração nunca usa custo de outra, nem de outra redação.
- Durante e depois: o valor de cada rodada na conversa (``custo_rodada_brl``), em ``codex-listar`` (``custos``) e no
  resumo de retomada.
Provedor simulado; sem rede e sem modelo.
"""
from decimal import Decimal
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import custo  # noqa: E402
from comum import ROOT, escrever_json, ler_json  # noqa: E402
import continuidade  # noqa: E402

SONNET = 'claude-sonnet-5-5'
HAIKU = 'claude-haiku-5-5'
ETAPAS = ('inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese')


def rodada(root, caso, numero, reais, *, modelo=SONNET, estado='concluido', complemento=False):
    run = Path(root) / 'execucoes' / caso / f'R{numero:03}'
    (run / 'saidas').mkdir(parents=True)
    escrever_json(run / 'registro.json', {'caso_id': caso, 'rodada': run.name,
                                          **({'complemento_de': 'R001'} if complemento else {})})
    escrever_json(run / 'saidas' / 'codex_execucao.json', {'estado': estado})
    escrever_json(run / 'saidas' / 'api_uso_0001.json',
                  {'modelo': modelo, 'custo': {'micro_brl': int(Decimal(str(reais)) * custo.MICRO)}})
    return run


def rodada_por_etapa(root, caso, numero, modelos, reais=1):
    """A finished round with one priced call per stage, each at ``modelos[stage]``."""
    run = rodada(root, caso, numero, reais, modelo=modelos['inventario'])
    for n, etapa in enumerate(ETAPAS, 1):
        escrever_json(run / 'saidas' / f'api_uso_{n:04}.json',
                      {'modelo': modelos[etapa], 'etapa': etapa,
                       'custo': {'micro_brl': int(Decimal(str(reais)) * custo.MICRO) if n == 1 else 0}})
    return run


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None})
        shutil.copyfile(ROOT / custo.TABELA, self.root / custo.TABELA)

    def faixa(self, caso, tipo='pergunta', modelo=SONNET, **kwargs):
        estimativa = custo.estimar(self.root, caso, tipo, modelo, **kwargs)
        return (estimativa['base'], custo.em_reais(estimativa['minimo'] * custo.MICRO),
                custo.em_reais(estimativa['maximo'] * custo.MICRO), estimativa['analises_comparadas'])

    def orcamento(self, **valores):
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'orcamento': valores})

    def reais(self, faixa):
        return tuple(custo.em_reais(v * custo.MICRO) for v in faixa)


class FaixaTest(Base):
    def test_sem_o_perfil_volta_a_estimativa_tipica_medida(self):
        """With ``perfil_estimativa`` null, the older count: Sonnet 5.5 at 5.50, 60k uncached in + 8k out = R$ 1.10;
        60k uncached + 540k cache read + 8k out = R$ 1.40."""
        self.orcamento(perfil_estimativa=None)
        self.assertEqual(self.faixa('alpha'), ('precos', '1.10', '1.40', None))
        tipica = custo.ler_orcamento(self.root)['estimativa_tipica_tokens']
        self.assertEqual((tipica['entrada'], tipica['fracao_cache'], tipica['saida']), (600000, 0.9, 8000))
        self.assertIn('a recalibrar no ensaio da Onda 5', tipica['origem'])
        self.assertIn('VERIFICACAO.md l. 20', tipica['origem'])

    def test_modelo_sem_preco_vai_pelo_preco_mais_alto(self):
        base, minimo, maximo, _ = self.faixa('alpha', modelo='modelo-sem-preco')
        self.assertGreater(Decimal(minimo), Decimal('1.10'))
        self.assertGreater(Decimal(maximo), Decimal(minimo))

    def test_tabela_sem_estimativa_tipica_da_um_valor_so(self):
        tabela = ler_json(self.root / custo.TABELA)
        del tabela['orcamento_padrao']['estimativa_tipica_tokens']
        del tabela['orcamento_padrao']['perfil_estimativa']
        escrever_json(self.root / custo.TABELA, tabela)
        self.assertEqual(self.faixa('alpha'), ('precos', '1.10', '1.10', None))

    def test_estimativa_tipica_malformada_e_recusada(self):
        tabela = ler_json(self.root / custo.TABELA)
        tabela['orcamento_padrao']['estimativa_tipica_tokens'] = {'entrada': 1, 'fracao_cache': 2, 'saida': 1}
        escrever_json(self.root / custo.TABELA, tabela)
        with self.assertRaisesRegex(ValueError, 'fracao_cache de 0 a 1'):
            custo.ler_orcamento(self.root)

    def test_estimativa_retorna_o_piso_da_recusa(self):
        """The "limit reached" warning counts what the refusal before starting counts, never the profile's range."""
        estimativa = custo.estimar(self.root, 'alpha', 'pergunta', SONNET)
        self.assertEqual(estimativa['piso'], custo.estimativa_minima_brl(self.root, SONNET))
        self.assertLess(estimativa['piso'], estimativa['minimo'])

    def test_percentil_linear(self):
        self.assertEqual(custo.percentil([1, 2, 3, 4], 0.25), Decimal('1.75'))
        self.assertEqual(custo.percentil([1, 2, 3, 4], 0.75), Decimal('3.25'))
        self.assertEqual(custo.percentil([5], 0.25), Decimal(5))


class HistoricoTest(Base):
    def test_so_concluidas_do_mesmo_tipo_e_modelo(self):
        for n, reais in enumerate((1, 2, 3), 1):
            rodada(self.root, 'alpha', n, reais)
        rodada(self.root, 'alpha', 4, 50, complemento=True)
        rodada(self.root, 'alpha', 5, 50, modelo='gpt-6.1-sol')
        rodada(self.root, 'alpha', 6, 50, estado='cancelado')
        rodada(self.root, 'alpha', 7, 0)
        self.assertEqual(self.faixa('alpha'), ('historico', '1.50', '2.50', 3))
        self.assertEqual(self.faixa('alpha', 'complemento')[0], 'precos')  # one follow-up is not enough

    def test_menos_de_tres_vai_aos_precos(self):
        rodada(self.root, 'alpha', 1, 9)
        rodada(self.root, 'alpha', 2, 9)
        self.assertEqual(self.faixa('alpha')[0], 'precos')

    def test_so_as_vinte_mais_novas(self):
        for n in range(1, 26):
            rodada(self.root, 'alpha', n, 100 if n <= 5 else 1)
        self.assertEqual(self.faixa('alpha'), ('historico', '1.00', '1.00', 20))


class PerfilTest(Base):
    """The estimate by prices from the ruler's typical question, each call at its stage's model."""

    def chamadas(self):
        return custo.ler_orcamento(self.root)['perfil_estimativa']['chamadas']

    def etapas(self):
        """The calls of the round's stages (the profile may start with the scope classifier's, of a fixed model)."""
        return [c for c in self.chamadas() if len(c) == 4]

    def fixas(self):
        """Dollars of the fixed-model calls (the scope classifier): its own model, uncached input, whatever the stages."""
        return sum((custo.custo_usd({'entrada_sem_cache': c[4], 'cache_leitura': c[1], 'cache_escrita_5m': c[2],
                                     'saida': c[3]}, custo.preco(self.root, c[5])[1])
                    for c in self.chamadas() if len(c) == 6), Decimal(0))

    def usd(self, modelo, lidos, gravados, saida):
        valor = custo.preco(self.root, modelo)[1]
        return custo.custo_usd({'cache_leitura': lidos, 'cache_escrita_5m': gravados, 'saida': saida}, valor)

    def test_o_perfil_e_o_da_regua(self):
        import perfil_estimativa
        esperado = ler_json(ROOT / 'testes' / 'linha_de_base.json')
        self.assertEqual(self.chamadas(), perfil_estimativa.perfil_da_regua(esperado))
        self.assertEqual(len(self.chamadas()), len(esperado['sem_recusa']['chamadas']))
        self.assertEqual({c[0] for c in self.chamadas() if len(c) == 4}, set(ETAPAS))
        self.assertLessEqual({c[0] for c in self.chamadas() if len(c) == 6}, {'classificador'})  # fixed model only there
        margem = custo.ler_orcamento(self.root)['margem_estimativa']
        self.assertEqual(margem, 2.0)
        origem = custo.ler_orcamento(self.root)['perfil_estimativa']['origem']
        self.assertIn('margem de segurança', origem)
        self.assertNotRegex(origem, r'R\$|prova')  # P82 b: nothing measured in a paid run goes to the repository

    def test_o_comando_refaz_o_perfil_e_nao_mexe_no_resto(self):
        import perfil_estimativa
        with tempfile.TemporaryDirectory() as pasta:
            copia = Path(pasta) / custo.TABELA
            shutil.copyfile(ROOT / custo.TABELA, copia)
            self.assertFalse(perfil_estimativa.gravar_perfil(copia))  # the table in the repository already has it
            esperado = ler_json(perfil_estimativa.ESPERADO)
            esperado['sem_recusa']['chamadas'][0]['tokens']['saida'] += 7
            self.assertTrue(perfil_estimativa.gravar_perfil(copia, esperado))
            antes = (ROOT / custo.TABELA).read_text(encoding='utf-8').splitlines()
            depois = copia.read_text(encoding='utf-8').splitlines()
            linha, = [n for n, (a, d) in enumerate(zip(antes, depois)) if a != d]
            self.assertIn('"chamadas"', antes[linha])
            self.assertEqual(ler_json(copia)['orcamento_padrao']['perfil_estimativa']['chamadas'],
                             perfil_estimativa.perfil_da_regua(esperado))

    def test_sonnet_em_tudo_e_o_custo_da_regua_e_o_dobro(self):
        regua = Decimal(ler_json(ROOT / 'testes' / 'linha_de_base.json')['sem_recusa']['total']['usd'])
        minimo, maximo = custo.faixa_por_precos(self.root, SONNET)
        self.assertEqual(custo.em_reais(minimo * custo.MICRO), custo.em_reais(regua * custo.cambio(self.root) * custo.MICRO))
        self.assertEqual(maximo, minimo * 2)
        self.assertEqual(self.faixa('alpha'), ('precos', *self.reais((minimo, maximo)), None))
        self.assertEqual(self.faixa('alpha')[1], custo.em_reais(regua * custo.cambio(self.root) * custo.MICRO))

    def test_o_classificador_de_escopo_pelo_proprio_modelo_e_fora_da_retomada(self):
        # The scope classifier (the conversation's locks) runs before the round, on its own model and uncached.
        tabela = ler_json(self.root / custo.TABELA)
        etapas = self.etapas()
        classificador = ['classificador', 0, 0, 5, 715, HAIKU]
        tabela['orcamento_padrao']['perfil_estimativa']['chamadas'] = [classificador, *etapas]
        escrever_json(self.root / custo.TABELA, tabela)
        so_etapas = custo.faixa_por_precos(self.root, SONNET, etapas=list(ETAPAS))[0]
        haiku = custo.custo_usd({'entrada_sem_cache': 715, 'saida': 5}, custo.preco(self.root, HAIKU)[1])
        self.assertEqual(custo.faixa_por_precos(self.root, SONNET)[0], so_etapas + haiku * custo.cambio(self.root))
        # The stage models do not move it, and a resumption does not run it again.
        com_haiku = custo.faixa_por_precos(self.root, SONNET, por_etapa={'busca': HAIKU})[0]
        self.assertEqual(com_haiku - custo.faixa_por_precos(self.root, SONNET, por_etapa={'busca': HAIKU},
                                                            etapas=list(ETAPAS))[0], haiku * custo.cambio(self.root))
        for malformado in (['classificador', 0, 0, 5, 715], ['classificador', 0, 0, 5, 715, ''],
                           ['classificador', 0, 0, 5, -1, HAIKU], ['classificador', 0, 0, 5, 715, HAIKU, 1]):
            tabela['orcamento_padrao']['perfil_estimativa']['chamadas'] = [malformado, *etapas]
            escrever_json(self.root / custo.TABELA, tabela)
            with self.assertRaises(ValueError, msg=malformado):
                custo.ler_orcamento(self.root)

    def test_cada_chamada_do_haiku_na_faixa_do_proprio_prompt(self):
        chamadas = self.etapas()
        altas = [c for c in chamadas if c[1] + c[2] > 100000]
        self.assertTrue(0 < len(altas) < len(chamadas))  # the ruler's question has both
        esperado = self.fixas()
        for n, (_, lidos, gravados, saida) in enumerate(chamadas):
            esperado += self.usd(HAIKU, 0 if n == 0 else lidos, lidos + gravados if n == 0 else gravados, saida)
        minimo, maximo = custo.faixa_por_precos(self.root, HAIKU)
        self.assertEqual(minimo, esperado * custo.cambio(self.root))
        self.assertEqual(maximo, minimo * 2)

    def test_modelo_por_etapa_e_a_troca_que_grava_tudo(self):
        """Haiku in the conversation and Sonnet in the synthesis: the synthesis' first call reads nothing from the cache
        and writes its whole prompt at Sonnet's prices; the next ones read what it wrote."""
        chamadas = self.etapas()
        esperado, anterior = self.fixas(), None
        for etapa, lidos, gravados, saida in chamadas:
            modelo = SONNET if etapa == 'sintese' else HAIKU
            if modelo != anterior:
                lidos, gravados = 0, lidos + gravados
            anterior = modelo
            esperado += self.usd(modelo, lidos, gravados, saida)
        minimo, maximo = custo.faixa_por_precos(self.root, HAIKU, {'sintese': SONNET})
        self.assertEqual(minimo, esperado * custo.cambio(self.root))
        self.assertEqual(maximo, minimo * 2)
        so_haiku = custo.faixa_por_precos(self.root, HAIKU)[0]
        so_sonnet = custo.faixa_por_precos(self.root, SONNET)[0]
        self.assertLess(so_haiku, minimo)
        self.assertLess(minimo, so_sonnet)
        # The stage that names the conversation's own model is no change at all.
        self.assertEqual(custo.faixa_por_precos(self.root, HAIKU, {'sintese': HAIKU}), custo.faixa_por_precos(self.root, HAIKU))

    def test_a_retomada_conta_so_as_etapas_que_faltam_e_comeca_fria(self):
        chamadas = [c for c in self.chamadas() if c[0] in ('revisao', 'sintese')]
        esperado = sum((self.usd(SONNET, 0 if n == 0 else c[1], c[1] + c[2] if n == 0 else c[2], c[3])
                        for n, c in enumerate(chamadas)), Decimal(0))
        minimo, _ = custo.faixa_por_precos(self.root, SONNET, etapas=['revisao', 'sintese'])
        self.assertEqual(minimo, esperado * custo.cambio(self.root))
        self.assertEqual(self.faixa('alpha', etapas=['revisao', 'sintese'])[1:3],
                         self.reais(custo.faixa_por_precos(self.root, SONNET, etapas=['revisao', 'sintese'])))
        # A stage the profile does not know (the continuity's comparison) counts the whole question: an upper bound.
        self.assertEqual(custo.faixa_por_precos(self.root, SONNET, etapas=['comparacao']),
                         custo.faixa_por_precos(self.root, SONNET))

    def test_a_retomada_nao_usa_o_historico(self):
        for n, reais in enumerate((1, 2, 3), 1):
            rodada(self.root, 'alpha', n, reais)
        self.assertEqual(self.faixa('alpha')[0], 'historico')
        self.assertEqual(self.faixa('alpha', etapas=['sintese'])[0], 'precos')

    def test_a_openai_grava_com_a_validade_que_tem(self):
        """GPT Sol lists 30-minute and 12-hour writes; a question writes the 30-minute one (never the 12-hour price)."""
        valor = custo.preco(self.root, 'gpt-6.1-sol')[1]
        esperado = self.fixas()  # the scope classifier stays on its own model
        for n, (_, lidos, gravados, saida) in enumerate(self.etapas()):
            uso = {'cache_leitura': 0 if n == 0 else lidos, 'cache_escrita_30m': lidos + gravados if n == 0 else gravados,
                   'saida': saida}
            esperado += custo.custo_usd(uso, valor)
        self.assertEqual(custo.faixa_por_precos(self.root, 'gpt-6.1-sol')[0], esperado * custo.cambio(self.root))

    def test_margem_configuravel_e_validada(self):
        self.orcamento(margem_estimativa=1.5)
        minimo, maximo = custo.faixa_por_precos(self.root, SONNET)
        self.assertEqual(maximo, minimo * Decimal('1.5'))
        for ruim in (0.5, True, '2', 101, float('nan')):
            with self.subTest(margem=ruim):
                self.orcamento(margem_estimativa=ruim)
                with self.assertRaisesRegex(ValueError, 'margem_estimativa'):
                    custo.ler_orcamento(self.root)

    def test_perfil_malformado_e_recusado(self):
        for ruim in ({'chamadas': []}, {'chamadas': [['busca', 1, 2]]}, {'chamadas': [['busca', 1, 2, -1]]},
                     {'chamadas': [['', 1, 2, 3]]}, {'chamadas': [['busca', 1.5, 2, 3]]}, {'chamadas': [['busca', True, 2, 3]]},
                     {'chamadas': [['busca', 1, 2, 3]], 'extra': 1}, ['busca', 1, 2, 3]):
            with self.subTest(perfil=ruim):
                self.orcamento(perfil_estimativa=ruim)
                with self.assertRaisesRegex(ValueError, 'perfil_estimativa'):
                    custo.ler_orcamento(self.root)


class CombinacaoTest(Base):
    """The history compares the stage-to-model combination of each round with the question's (custo.py:545 took only
    rounds of one model, so a round with a model per stage never counted)."""

    F = {**dict.fromkeys(ETAPAS, HAIKU), 'sintese': SONNET}

    def test_so_rodadas_da_mesma_combinacao(self):
        for n, reais in enumerate((1, 2, 3), 1):
            rodada_por_etapa(self.root, 'alpha', n, self.F, reais)
        rodada_por_etapa(self.root, 'alpha', 4, dict.fromkeys(ETAPAS, HAIKU), 50)  # Haiku everywhere: another one
        rodada_por_etapa(self.root, 'alpha', 5, {**self.F, 'revisao': SONNET}, 50)  # another stage on Sonnet
        self.assertEqual(self.faixa('alpha', modelo=HAIKU, por_etapa={'sintese': SONNET}), ('historico', '1.50', '2.50', 3))
        self.assertEqual(self.faixa('alpha', modelo=HAIKU)[0], 'precos')  # only one round of Haiku everywhere

    def test_a_rodada_antiga_sem_etapa_vale_para_um_modelo_so(self):
        for n, reais in enumerate((1, 2, 3), 1):
            rodada(self.root, 'alpha', n, reais)  # records without "etapa", as before the model per stage
        self.assertEqual(self.faixa('alpha'), ('historico', '1.50', '2.50', 3))
        self.assertEqual(self.faixa('alpha', por_etapa={'sintese': HAIKU})[0], 'precos')
        for n, reais in enumerate((1, 2, 3), 10):
            rodada_por_etapa(self.root, 'alpha', n, dict.fromkeys(ETAPAS, SONNET), reais)
        self.assertEqual(self.faixa('alpha')[3], 6)  # with and without the stage, one model everywhere


class IsolamentoTest(Base):
    """Maestro's condition: the estimate of one case never uses another case's cost, nor another newsroom's."""

    def test_outra_apuracao_nao_entra(self):
        for n in range(1, 21):
            rodada(self.root, 'beta', n, 100)  # another case, of the same or of another newsroom
        self.assertEqual(self.faixa('alpha')[0], 'precos')
        for n, reais in enumerate((1, 2, 3), 1):
            rodada(self.root, 'alpha', n, reais)
        self.assertEqual(self.faixa('alpha'), ('historico', '1.50', '2.50', 3))

    def test_caso_invalido_nao_sai_da_pasta(self):
        for caso in ('../beta', 'alpha/../beta', 'Beta', ''):
            with self.subTest(caso=caso), self.assertRaises(ValueError):
                custo.historico_do_caso(self.root, caso, 'pergunta', SONNET)


class AvisoTest(Base):
    def aviso(self, reais_gastos, **kwargs):
        totais = {'conta': int(Decimal(str(reais_gastos)) * custo.MICRO), 'organizacao': 0, 'instalacao': 0}
        with patch.object(custo, 'gasto', return_value=totais):
            return custo.aviso_da_estimativa(self.root, 'local', Decimal('1.10'), Decimal('1.40'),
                                             convidado=False, ve_redacao=True, **kwargs)

    def test_cabe_pode_parar_e_limite(self):
        self.assertIsNone(self.aviso(10))
        self.assertEqual(self.aviso('48.75'), {'codigo': 'pode_parar_no_meio'})
        limite = self.aviso('49.50')
        self.assertEqual((limite['codigo'], limite['causa']), ('limite_atingido', 'limite_cota_conta'))
        self.assertTrue(limite['mensagem'])

    def test_nao_grava_o_registro_do_mes(self):
        with patch.object(custo, 'somar_gasto', side_effect=AssertionError('a estimativa não grava')):
            self.aviso(10)


class RodadaAtualTest(Base):
    """Merge with the integration (d3fccfd): both returns of continuidade._rodada_atual carry the round's value, the
    round finished outside the Mesa (the chat agent's r3_briefing) and the one still open."""

    def test_os_dois_retornos_levam_o_custo(self):
        rodada(self.root, 'alpha', 1, '1.32')
        with patch.object(continuidade, '_publicada', lambda root, caso, rodada, revisao: revisao == 'r3_briefing'):
            fora = continuidade._rodada_atual(self.root, 'alpha')
        self.assertTrue(fora['feita_fora_da_mesa'] and fora['concluida'])
        self.assertEqual((fora['custo_brl'], fora['abaixo_de_um_centavo']), ('1.32', False))
        with patch.object(continuidade, '_publicada', lambda *args: False):
            aberta = continuidade._rodada_atual(self.root, 'alpha')
        self.assertFalse(aberta['concluida'])
        self.assertEqual(aberta['custo_brl'], '1.32')


class EstimativaNaMesaTest(unittest.TestCase):
    """Conversas.estimativa, the list's values per round and the running spend in the events."""

    def setUp(self):
        import test_codex_integracao as integracao
        integracao.CodexIntegrationTest.setUp(self)
        self.start = lambda **extra: integracao.CodexIntegrationTest.start(self, **extra)
        self.finish = lambda: integracao.CodexIntegrationTest.finish(self)

    def usar(self, identifier, entrada, saida=1000):
        from agente_fluxo_fixture import esperar
        run = self.manager.contexts[identifier]['run']
        antes = len(list((run / 'saidas').glob('api_uso_*.json')))
        self.manager.rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET,
                                             'uso': {'entrada': entrada, 'saida': saida}})
        esperar(lambda: len(list((run / 'saidas').glob('api_uso_*.json'))) == antes + 1)

    def test_antes_durante_e_depois(self):
        antes = self.manager.estimativa({'caso': 'alpha'}, conta='local')
        self.assertEqual((antes['estimativa']['tipo'], antes['estimativa']['base'], antes['estimativa']['chave']),
                         ('pergunta', 'precos', 'servico'))
        self.assertEqual(antes['estimativa']['modelo'], 'modelo-informado-fixture')
        self.assertEqual(antes['estimativa']['modelos'], ['modelo-informado-fixture'])
        self.assertNotIn('retomada', antes['estimativa'])
        # The fixture's model has no price: counted at the highest of the table, the high end passes the R$ 50 quota.
        self.assertEqual(antes['aviso'], {'codigo': 'pode_parar_no_meio'})
        identifier = self.start()
        self.usar(identifier, 100000)  # 100k in + 1k out on Sonnet 5.5 = US$ 0.21 = R$ 1.155
        conversa = self.manager.eventos(identifier)['conversa']
        self.assertEqual(conversa['custo_rodada_brl'], '1.16')
        self.assertNotIn('custo_por_rodada', conversa)
        self.assertIn('usos_contados', self.manager.contexts[identifier]['meta'])  # N1 (Coruja on c1b0523): kept inside,
        self.assertNotIn('usos_contados', conversa)  # never in codex-eventos
        self.assertEqual(self.manager.listar('alpha')['conversas'][0]['custos'], {})  # in course: no value yet
        self.finish()
        custos = self.manager.listar('alpha')['conversas'][0]['custos']
        self.assertEqual(custos, {'R001': {'custo_brl': '1.16', 'abaixo_de_um_centavo': False, 'estado': 'concluido'}})
        self.manager.rpc.modelo = 'outro-modelo-configurado'  # a follow-up keeps its conversation's model
        complemento = self.manager.estimativa({'caso': 'alpha', 'conversa': identifier}, conta='local')
        self.assertEqual((complemento['estimativa']['tipo'], complemento['estimativa']['modelo']),
                         ('complemento', 'modelo-informado-fixture'))
        self.assertEqual(self.manager.estimativa({'caso': 'alpha'}, conta='local')['estimativa']['modelo'],
                         'outro-modelo-configurado')

    def test_isolamento_na_mesa(self):
        """Maestro's condition, through the route's manager: another case's rounds never enter the estimate."""
        for n in range(1, 21):
            rodada(self.root, 'beta', n, 100, modelo='modelo-informado-fixture')
        estimativa = self.manager.estimativa({'caso': 'alpha'}, conta='local')['estimativa']
        self.assertEqual((estimativa['base'], estimativa['analises_comparadas']), ('precos', None))
        for n in range(1, 4):
            rodada(self.root, 'alpha', 50 + n, n, modelo='modelo-informado-fixture')
        estimativa = self.manager.estimativa({'caso': 'alpha'}, conta='local')['estimativa']
        self.assertEqual((estimativa['base'], estimativa['minimo_brl'], estimativa['maximo_brl']),
                         ('historico', '1.50', '2.50'))

    def conversa_de(self, dono, rodadas, numero):
        """A finished conversation of ``dono`` in alpha with ``rodadas`` (only what ``listar`` reads)."""
        identificador = f'{numero:032x}'
        escrever_json(self.manager.folder / identificador / 'conversa.json',
                      {'id': identificador, 'caso': 'alpha', 'titulo': 'Sintética', 'estado': 'concluido',
                       'criada_em_utc': '2026-11-28T00:00:00+00:00', 'rodadas': rodadas, 'dono': dono})

    def test_o_convidado_nao_reconstroi_o_custo_alheio(self):
        """B1 of the Coruja on 9cbfcea: the guest's own analysis cost R$ 1.00, the reporter's R$ 2.30 and the
        editor's R$ 7.90; from a p25-p75 range over all three, the other two came out exact. Now the guest's history
        has only the rounds of the conversations the guest sees in codex-listar."""
        modelo = 'modelo-informado-fixture'
        for numero, (dono, reais) in enumerate((('convidada', 1.00), ('reporter', 2.30), ('editor', 7.90)), 1):
            rodada(self.root, 'alpha', 60 + numero, reais, modelo=modelo)
            self.conversa_de(dono, [f'R{60 + numero:03}'], numero)
        convidada = self.manager.estimativa({'caso': 'alpha'}, dono='convidada', conta='convidada', convidado=True)
        self.assertEqual((convidada['estimativa']['base'], convidada['estimativa']['analises_comparadas']),
                         ('precos', None))
        equipe = self.manager.estimativa({'caso': 'alpha'}, conta='local', ve_redacao=True)
        self.assertEqual((equipe['estimativa']['base'], equipe['estimativa']['analises_comparadas']), ('historico', 3))
        for numero, reais in ((4, 3.40), (5, 2.00)):  # with three own analyses, the guest's history is the own only
            rodada(self.root, 'alpha', 60 + numero, reais, modelo=modelo)
            self.conversa_de('convidada', [f'R{60 + numero:03}'], numero)
        convidada = self.manager.estimativa({'caso': 'alpha'}, dono='convidada', conta='convidada', convidado=True)
        self.assertEqual((convidada['estimativa']['base'], convidada['estimativa']['minimo_brl'],
                          convidada['estimativa']['maximo_brl'], convidada['estimativa']['analises_comparadas']),
                         ('historico', '1.50', '2.70', 3))

    def test_limite_abaixo_de_um_centavo_tem_o_sinal(self):
        """N1 of the Coruja: a bound under one cent comes as "0.00" with its flag, never bare."""
        for n in range(1, 4):
            rodada(self.root, 'alpha', 70 + n, '0.004', modelo='modelo-informado-fixture')
        estimativa = self.manager.estimativa({'caso': 'alpha'}, conta='local')['estimativa']
        self.assertEqual((estimativa['minimo_brl'], estimativa['maximo_brl']), ('0.00', '0.00'))
        self.assertTrue(estimativa['minimo_abaixo_de_um_centavo'] and estimativa['maximo_abaixo_de_um_centavo'])
        precos = custo.faixa_por_precos(self.root, 'claude-sonnet-5-5')
        self.assertGreater(precos[0], Decimal('0.01'))

    def test_parou_no_meio_traz_a_etapa(self):
        identifier = self.start()
        self.usar(identifier, 10, saida=10)  # R$ 0.00066: a real cost under one cent
        self.manager.cancelar(identifier)
        from agente_fluxo_fixture import aguardar_fim
        aguardar_fim(self.manager, identifier)
        custos = self.manager.listar('alpha')['conversas'][0]['custos']['R001']
        self.assertEqual((custos['estado'], custos['etapa'], custos['etapas']), ('interrompido', 1, 6))
        self.assertTrue(custos['abaixo_de_um_centavo'])
        self.assertEqual(custos['custo_brl'], '0.00')
        resumo = continuidade.resumo_caso(self.root, 'alpha', None, self.manager.listar('alpha')['conversas'])
        self.assertEqual(resumo['rodada'].get('abaixo_de_um_centavo'), True)
        interrompida, = resumo['conversas_interrompidas']
        self.assertEqual((interrompida['custo_brl'], interrompida['abaixo_de_um_centavo']), ('0.00', True))

    def test_modelo_por_etapa_da_configuracao_e_da_conversa(self):
        """A new question takes the stage models the catalog would freeze; a follow-up or a resumption, its own."""
        rpc = self.manager._start()
        original = rpc.call

        def com_etapas(method, params=None):
            resposta = original(method, params)
            if method == 'model/list':
                resposta['data'][0]['modelosPorEtapa'] = {'sintese': SONNET}
            return resposta
        with patch.object(rpc, 'call', com_etapas):
            estimativa = self.manager.estimativa({'caso': 'alpha'}, conta='local')['estimativa']
        self.assertEqual(estimativa['modelos'], ['modelo-informado-fixture', SONNET])
        sem_etapas = self.manager.estimativa({'caso': 'alpha'}, conta='local')['estimativa']
        self.assertGreater(Decimal(sem_etapas['minimo_brl']), Decimal(estimativa['minimo_brl']))  # Sonnet < the top prices
        identifier = self.start()
        self.usar(identifier, 10, saida=10)
        self.finish()
        self.manager.contexts[identifier]['meta']['modelos_por_etapa'] = {'plano': HAIKU, 'outra': SONNET, 'busca': 3}
        with patch.object(rpc, 'call', com_etapas):
            complemento = self.manager.estimativa({'caso': 'alpha', 'conversa': identifier}, conta='local')['estimativa']
        self.assertEqual(complemento['modelos'], ['modelo-informado-fixture', HAIKU])  # frozen ones; the invalid left out

    def test_retomada_estima_so_as_etapas_que_faltam(self):
        identifier = self.start()
        self.usar(identifier, 10, saida=10)
        self.manager.cancelar(identifier)
        from agente_fluxo_fixture import aguardar_fim
        aguardar_fim(self.manager, identifier)
        resposta = self.manager.estimativa({'caso': 'alpha', 'conversa': identifier, 'retomar': True}, conta='local')
        estimativa = resposta['estimativa']
        self.assertEqual((estimativa['retomada'], estimativa['base']), (True, 'precos'))
        self.assertEqual(estimativa['etapas'], list(ETAPAS))  # stopped in the first stage: all of them, the first cold
        self.assertNotEqual((resposta['aviso'] or {}).get('codigo'), 'limite_atingido')  # the refusal's own floor fits
        for ruim in ({'caso': 'alpha', 'retomar': True}, {'caso': 'alpha', 'conversa': identifier, 'retomar': 'sim'}):
            with self.subTest(dados=ruim), self.assertRaisesRegex(ValueError, 'Campos inválidos'):
                self.manager.estimativa(ruim, conta='local')

    def test_retomada_de_conversa_concluida_e_recusada(self):
        identifier = self.start()
        self.usar(identifier, 10, saida=10)
        self.finish()
        with self.assertRaisesRegex(ValueError, 'não tem uma execução interrompida'):
            self.manager.estimativa({'caso': 'alpha', 'conversa': identifier, 'retomar': True}, conta='local')

    def test_campos_e_alcance(self):
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            self.manager.estimativa({'caso': 'alpha', 'pergunta': 'x'})
        with self.assertRaisesRegex(ValueError, 'Selecione um caso'):
            self.manager.estimativa({'caso': '../beta'})
        identifier = self.start()
        with self.assertRaisesRegex(ValueError, 'indisponível'):
            self.manager.estimativa({'caso': 'beta', 'conversa': identifier})
        with self.assertRaisesRegex(ValueError, 'indisponível'):
            self.manager.estimativa({'caso': 'alpha', 'conversa': identifier}, dono='outra-conta')
        self.manager.cancelar(identifier)

    def test_sem_modelo_nao_ha_estimativa(self):
        self.manager._start().authenticated = False
        self.assertEqual(self.manager.estimativa({'caso': 'alpha'}),
                         {'estimativa': None, 'motivo': 'sem_modelo_configurado', 'aviso': None})


if __name__ == '__main__':
    unittest.main()
