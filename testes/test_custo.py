"""Custo em dinheiro (CUS-01, CUS-03), só com provedor simulado: nenhuma chamada paga.

Cobre: preço de cada tipo de token com cache (escrita de 5 minutos e de 1 hora, leitura) nos dois
provedores, a partir do uso como cada API o informa; registro do custo por chamada; cota mensal em
reais por conta e da organização, com estouro no meio do mês e renovação no mês seguinte; cota do
administrador; recusa antes de começar e interrupção no meio da pergunta, com a mensagem do W11;
teto de perguntas simultâneas por conta e no total; lista de modelos permitidos na configuração e
na pergunta; tabela de preços versionada; rota de leitura do gasto e do saldo.
"""
from decimal import ROUND_HALF_UP, Decimal
import contextlib
import http.client
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from agente_fluxo_fixture import aguardar_fim, esperar  # noqa: E402
from comum import ROOT, escrever_json, ler_json  # noqa: E402
import custo  # noqa: E402
import erros  # noqa: E402
import inferencia_api  # noqa: E402
import provedor_anthropic  # noqa: E402
import provedor_openai  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402

SONNET = 'claude-sonnet-5-5'
HAIKU = 'claude-haiku-5-5'  # two tiers by the prompt of each call (pricing page read on 2026-12-03)
SOL = 'gpt-6.1-sol'  # GPT Sol 6.1, prices given by the owner on 2026-11-21 (identifier to be confirmed)
PRECO_OPENAI = {'entrada': 1.25, 'cache_leitura': 0.125, 'cache_escrita_30m': 0.0, 'cache_escrita_12h': 0.0, 'saida': 10.0}


def uso_openai(entrada=10000, saida=2000, lidos=6000, escritos=3000, doze_horas=1000, detalhe=True):
    """Usage as the OpenAI SDK gives it (input_tokens_details breaks input_tokens down)."""
    validades = SimpleNamespace(ttl_30m_tokens=escritos - doze_horas, ttl_12h_tokens=doze_horas) if detalhe else None
    return provedor_openai.uso_da_resposta(SimpleNamespace(
        input_tokens=entrada, output_tokens=saida, output_tokens_details=SimpleNamespace(reasoning_tokens=500),
        input_tokens_details=SimpleNamespace(cached_tokens=lidos, cache_write_tokens=escritos,
                                             cache_write_tokens_details=validades)))


def uso_anthropic(entrada=1000, saida=500, lidos=200000, escritos_5m=20000, escritos_1h=10000, divisao=True):
    """Usage as the Anthropic SDK gives it (input_tokens excludes the cache)."""
    criacao = SimpleNamespace(ephemeral_5m_input_tokens=escritos_5m, ephemeral_1h_input_tokens=escritos_1h) if divisao else None
    return provedor_anthropic.uso_da_resposta(SimpleNamespace(
        input_tokens=entrada, output_tokens=saida, cache_read_input_tokens=lidos,
        cache_creation_input_tokens=escritos_5m + escritos_1h, cache_creation=criacao))


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None})

    def orcamento(self, **valores):
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'orcamento': valores})

    def tabela(self, **mudancas):
        tabela = ler_json(ROOT / custo.TABELA)
        for chave, valor in mudancas.items():
            tabela[chave] = valor
        escrever_json(self.root / custo.TABELA, tabela)
        return tabela


class PrecoTest(Base):
    def test_cada_tipo_de_token_da_anthropic_tem_o_seu_preco(self):
        uso = uso_anthropic()
        self.assertEqual(custo.uso_normalizado(uso), {'entrada_sem_cache': 1000, 'cache_leitura': 200000,
                                                      'cache_escrita_5m': 20000, 'cache_escrita_1h': 10000, 'saida': 500})
        _, preco = custo.preco(self.root, SONNET)
        # 1000 x 2 + 200000 x 0.10 + 20000 x 2.50 + 10000 x 4 + 500 x 10, per million: the cache is most of it.
        self.assertEqual(custo.custo_usd(uso, preco), Decimal('0.117'))
        self.assertEqual(custo.custo_usd({'entrada': 1000, 'saida': 500}, preco), Decimal('0.007'))  # what was counted before
        self.assertEqual(custo.tokens_totais(uso), 231500)

    def test_escrita_sem_divisao_por_validade_conta_como_5_minutos(self):
        uso = uso_anthropic(escritos_5m=30000, escritos_1h=0, divisao=False)
        self.assertEqual((uso['cache_escrita_5m'], uso['cache_escrita_1h']), (30000, 0))

    def test_gpt_sol_conta_leitura_e_gravacao_de_30_minutos_e_12_horas_pelo_seu_preco(self):
        uso = uso_openai()
        self.assertEqual(custo.uso_normalizado(uso), {'entrada_sem_cache': 1000, 'cache_leitura': 6000,
                                                      'cache_escrita_30m': 2000, 'cache_escrita_12h': 1000, 'saida': 2000})
        provedor, preco = custo.preco(self.root, SOL)
        self.assertEqual(provedor, 'openai')
        # 1000 x 2 + 6000 x 0.10 + 2000 x 2.50 + 1000 x 5 + 2000 x 10 (reasoning is output), per million.
        self.assertEqual(custo.custo_usd(uso, preco), Decimal('0.0326'))
        self.assertEqual(custo.tokens_totais(uso), 12000)  # input + output: the cache is inside the input
        registro = custo.custo_da_chamada(self.root, SOL, uso)
        self.assertEqual((registro['usd'], registro['preco_de'], registro['preco_estimado']), ('0.032600', SOL, False))

    def test_gpt_sol_sem_divisao_por_validade_conta_como_30_minutos_e_registra(self):
        uso = uso_openai(detalhe=False)
        self.assertEqual((uso['cache_escrita_30m'], uso['cache_escrita_12h'], uso['cache_escrita_30m_suposto']), (3000, 0, 3000))
        self.assertEqual(custo.uso_normalizado(uso)['cache_escrita_30m'], 3000)

    def test_validade_que_o_modelo_nao_tem_conta_pela_escrita_mais_cara_dele(self):
        registro = custo.custo_da_chamada(self.root, SONNET, {'entrada': 0, 'saida': 0, 'cache_escrita_30m': 1_000_000})
        self.assertEqual((registro['usd'], registro['preco_estimado']), ('4.000000', True))  # Sonnet's 1-hour write

    def test_custo_da_chamada_em_reais_com_o_cambio_e_a_tabela(self):
        registro = custo.custo_da_chamada(self.root, SONNET, uso_anthropic())
        self.assertEqual((registro['usd'], registro['cambio_brl_por_usd'], registro['brl']), ('0.117000', '5.5', '0.643500'))
        self.assertEqual((registro['micro_brl'], registro['preco_de']), (643500, SONNET))
        self.assertEqual(registro['tabela_vigente_em'], ler_json(ROOT / custo.TABELA)['vigente_em'])
        self.orcamento(cambio_brl_por_usd=6.0)
        self.assertEqual(custo.custo_da_chamada(self.root, SONNET, uso_anthropic())['brl'], '0.702000')

    def test_modelo_sem_preco_nunca_fica_sem_conta(self):
        uso = {'entrada': 1_000_000, 'saida': 0}
        self.assertEqual(custo.custo_da_chamada(self.root, 'modelo-sem-preco', uso, SONNET)['preco_de'], SONNET)
        caro = custo.custo_da_chamada(self.root, 'modelo-sem-preco', uso)
        self.assertIn('preço mais alto da tabela', caro['preco_de'])
        self.assertEqual((caro['usd'], caro['preco_estimado']), ('8.000000', True))  # the most expensive input
        self.assertFalse(custo.custo_da_chamada(self.root, SONNET, uso)['preco_estimado'])

    def test_modelo_da_openai_permitido_sem_preco_conta_pelo_maior_preco_de_cada_tipo(self):
        self.orcamento(modelos_permitidos=[SONNET, SOL, 'gpt-outro-sem-preco'])
        custo.conferir_modelo(self.root, 'openai', 'gpt-outro-sem-preco')
        self.assertIn({'modelo': 'gpt-outro-sem-preco', 'provedor': 'openai', 'preco_estimado': True},
                      custo.modelos_permitidos(self.root))
        uso = {**uso_openai(), 'cache_escrita_5m': 1000}
        tabela = custo.tabela_precos(self.root)
        maximo = custo.preco_maximo(tabela)
        self.assertEqual({k: maximo[k] for k in ('entrada', 'cache_leitura', 'saida', 'cache_escrita_12h')},
                         {'entrada': 8.0, 'cache_leitura': 0.5, 'saida': 40.0, 'cache_escrita_12h': 16.0})
        # Every write validity at the highest write of the table (Fable 5.2, 1 hour): never below the input.
        self.assertEqual({maximo[k] for k in maximo if custo.ESCRITA.fullmatch(k)}, {16.0})
        self.assertGreaterEqual(maximo['cache_escrita_30m'], maximo['entrada'])
        with self.assertLogs('vlado.custo', 'WARNING') as aviso:
            registro = custo.custo_da_chamada(self.root, 'gpt-outro-sem-preco', uso)
        self.assertIn('gpt-outro-sem-preco', '\n'.join(aviso.output))
        self.assertTrue(registro['preco_estimado'])
        self.assertEqual(Decimal(registro['usd']), custo.custo_usd(uso, maximo).quantize(Decimal('0.000001')))
        self.assertGreater(custo.estimativa_minima_brl(self.root, 'gpt-outro-sem-preco'), custo.estimativa_minima_brl(self.root, SOL))
        self.orcamento(modelos_permitidos=[SONNET, SOL])
        with self.assertRaisesRegex(ValueError, 'gpt-outro-sem-preco não está entre os permitidos'):
            custo.conferir_modelo(self.root, 'openai', 'gpt-outro-sem-preco')

    def test_tabela_versionada_valida_cada_preco(self):
        tabela = ler_json(ROOT / custo.TABELA)
        self.assertTrue(tabela['vigente_em'] and tabela['fonte'] and tabela['cambio']['vigente_em'])
        self.assertIn(SOL, tabela['modelos']['openai'])
        self.assertIn('A CONFERIR PELO DONO', tabela['fonte'])
        for _, lista in tabela['modelos'].items():
            for modelo, preco in lista.items():
                self.assertLessEqual(set(custo.PRECO_DE.values()), set(preco), modelo)
                self.assertTrue(all(k in custo.PRECO_DE.values() or custo.ESCRITA.fullmatch(k) or k == custo.FAIXA_ALTA
                                    for k in preco), modelo)
        self.assertEqual(tabela['orcamento_padrao']['modelos_permitidos'], [SONNET, SOL])
        ruim = json.loads(json.dumps(tabela))
        del ruim['modelos']['anthropic'][SONNET]['cache_leitura']
        escrever_json(self.root / custo.TABELA, ruim)
        with self.assertRaisesRegex(ValueError, 'cache_leitura'):
            custo.tabela_precos(self.root)


class FaixasTest(Base):
    """Claude Haiku 5.5: up to 100 thousand tokens of prompt, one price; above, the whole call pays the high tier."""
    BAIXA = {'entrada': 0.1, 'cache_leitura': 0.01, 'cache_escrita_5m': 0.125, 'cache_escrita_1h': 0.2, 'saida': 0.5}
    ALTA = {'entrada': 0.5, 'cache_leitura': 0.05, 'cache_escrita_5m': 0.625, 'cache_escrita_1h': 1.0, 'saida': 2.5}

    def usd(self, precos, uso):
        tokens = custo.uso_normalizado(uso)
        return sum(Decimal(n) * Decimal(str(precos[custo.PRECO_DE.get(k, k)])) for k, n in tokens.items()) / custo.MICRO

    def test_a_tabela_traz_as_duas_faixas_da_pagina_publica(self):
        tabela = ler_json(ROOT / custo.TABELA)
        haiku = tabela['modelos']['anthropic'][HAIKU]
        self.assertEqual({k: v for k, v in haiku.items() if k != 'faixa_alta'}, self.BAIXA)
        self.assertEqual(haiku['faixa_alta'], {'acima_de_tokens_prompt': 100000, **self.ALTA})
        self.assertIn('pricing.md', tabela['fonte'])

    def test_o_prompt_conta_toda_a_entrada_e_acima_do_limite_a_chamada_inteira_paga_a_faixa_alta(self):
        _, preco = custo.preco(self.root, HAIKU)
        for entrada, lidos, escritos_5m, escritos_1h, faixa in (
                (100000, 0, 0, 0, 'baixa'), (100001, 0, 0, 0, 'alta'), (1000, 99000, 0, 0, 'baixa'), (1000, 99000, 1, 0, 'alta'),
                (1, 0, 0, 100000, 'alta'), (0, 100000, 0, 0, 'baixa'), (0, 0, 0, 0, 'baixa')):
            with self.subTest(entrada=entrada, lidos=lidos, escritos_5m=escritos_5m, escritos_1h=escritos_1h):
                uso = uso_anthropic(entrada=entrada, saida=4000, lidos=lidos, escritos_5m=escritos_5m, escritos_1h=escritos_1h)
                precos = self.ALTA if faixa == 'alta' else self.BAIXA
                self.assertEqual(custo.custo_usd(uso, preco), self.usd(precos, uso))  # the output too
                registro = custo.custo_da_chamada(self.root, HAIKU, uso)
                self.assertEqual((registro['faixa'], registro['tokens_prompt']), (faixa, entrada + lidos + escritos_5m + escritos_1h))
                self.assertEqual(Decimal(registro['usd']), self.usd(precos, uso).quantize(Decimal('0.000001'), ROUND_HALF_UP))

    def test_o_gpt_sol_tem_a_faixa_de_contexto_longo_da_pagina_publica(self):
        """developers.openai.com/api/docs/pricing, read on 2026-12-03: above 272K input tokens (the cached ones included),
        4.00 / 0.20 / 5.00 / 10.00 / 15.00. The page does not say whether the whole call pays it: the whole call does (the safe
        side), as for the Haiku."""
        tabela = ler_json(ROOT / custo.TABELA)
        sol = tabela['modelos']['openai'][SOL]
        self.assertEqual(sol['faixa_alta'], {'acima_de_tokens_prompt': 272000, 'entrada': 4.0, 'cache_leitura': 0.2,
                                             'cache_escrita_30m': 5.0, 'cache_escrita_12h': 10.0, 'saida': 15.0})
        self.assertIn('developers.openai.com/api/docs/pricing', tabela['fonte'])
        baixa = {'entrada': 2.0, 'cache_leitura': 0.1, 'cache_escrita_30m': 2.5, 'cache_escrita_12h': 5.0, 'saida': 10.0}
        alta = {k: v for k, v in sol['faixa_alta'].items() if k != 'acima_de_tokens_prompt'}
        for uso, faixa in (({'entrada_sem_cache': 2000, 'cache_leitura': 270000, 'saida': 2000}, 'baixa'),
                           ({'entrada_sem_cache': 2001, 'cache_leitura': 270000, 'saida': 2000}, 'alta'),
                           ({'cache_leitura': 290000, 'cache_escrita_30m': 10000, 'saida': 2000}, 'alta'),
                           ({'cache_escrita_12h': 272001, 'saida': 1}, 'alta')):
            with self.subTest(uso=uso):
                registro = custo.custo_da_chamada(self.root, SOL, uso)
                precos = alta if faixa == 'alta' else baixa
                self.assertEqual(registro['faixa'], faixa)
                self.assertEqual(Decimal(registro['usd']), self.usd(precos, uso).quantize(Decimal('0.000001'), ROUND_HALF_UP))
        # The Coruja's scenario: 290 thousand read, 10 thousand written, 2 thousand out: R$ 0.759 (it was R$ 0.41).
        self.assertEqual(custo.custo_da_chamada(self.root, SOL, {'cache_leitura': 290000, 'cache_escrita_30m': 10000,
                                                                  'saida': 2000})['brl'], '0.759000')

    def test_a_estimativa_do_sol_vai_pela_faixa_alta(self):
        """R1 of the Coruja on c76db94 (Maestro's decision, P101 c: the safe side): with its long-context tier in the table, the Sol
        is estimated at the high tier as the Haiku. The minimum that refuses before starting: 60k in at 4.00 and 8k out at 15.00,
        at 5.50 = R$ 1.98 (was 1.10); the range without history, R$ 1.98 to 2.57 (was 1.10 to 1.40). The estimate per stage of
        the ruler (lancamento/estimativa-etapas) replaces the range."""
        self.assertEqual(custo.em_reais(custo.estimativa_minima_brl(self.root, SOL) * custo.MICRO), '1.98')
        # By the ruler's calls (none passes 272 thousand: each at the short tier, as the Sonnet's prices); without the profile,
        # the older range at the high tier.
        reais = lambda modelo: tuple(custo.em_reais(v * custo.MICRO) for v in custo.faixa_por_precos(self.root, modelo))  # noqa: E731
        self.assertEqual(reais(SOL), reais(SONNET))  # the ruler's value, whatever the ruler measures today
        self.orcamento(perfil_estimativa=None)
        self.assertEqual(tuple(custo.em_reais(v * custo.MICRO) for v in custo.faixa_por_precos(self.root, SOL)), ('1.98', '2.57'))
        self.assertEqual(custo.em_reais(custo.estimativa_minima_brl(self.root, SONNET) * custo.MICRO), '1.10')  # one tier: unchanged

    def test_a_chamada_estimada_vai_a_faixa_alta_pela_ponta_densa(self):
        """R2 of the Coruja on c76db94 (Maestro): an estimated call (P94) pays the high tier when its prompt x 7/6 passes the limit
        (272,000 for the Sol): estimates from 233,143 tokens on. A real call of the same size stays at its own tier."""
        import provedor_openai
        self.assertEqual(custo.DENSO_DA_ESTIMATIVA[0] / custo.DENSO_DA_ESTIMATIVA[1],
                         provedor_openai.CARACTERES_POR_TOKEN / provedor_openai.FAIXA_CARACTERES_POR_TOKEN[0])
        for entrada, faixa in ((233_142, 'baixa'), (233_143, 'alta'), (272_000, 'alta'), (1000, 'baixa')):
            with self.subTest(entrada=entrada):
                uso = {'entrada_sem_cache': entrada - 1000 if entrada > 1000 else entrada, 'cache_leitura': 1000 if entrada > 1000 else 0,
                       'saida': 100}
                self.assertEqual(custo.custo_da_chamada(self.root, SOL, uso, estimada=True)['faixa'], faixa)
                self.assertEqual(custo.custo_da_chamada(self.root, SOL, uso)['faixa'], 'alta' if entrada > 272_000 else 'baixa')
        self.assertNotIn('faixa', custo.custo_da_chamada(self.root, SONNET, {'entrada_sem_cache': 500_000, 'saida': 1}, estimada=True))

    def test_a_chamada_estimada_pode_ir_a_faixa_alta(self):
        pequeno = {'cache_escrita_30m': 1000, 'saida': 100}
        self.assertEqual(custo.custo_da_chamada(self.root, SOL, pequeno)['faixa'], 'baixa')
        alta = custo.custo_da_chamada(self.root, SOL, pequeno, alta=True)
        self.assertEqual((alta['faixa'], alta['usd']), ('alta', '0.006500'))  # 1000 x 5.00 + 100 x 15.00
        self.assertNotIn('faixa', custo.custo_da_chamada(self.root, SONNET, pequeno | {'cache_escrita_5m': 1}, alta=True))

    def test_o_modelo_de_uma_faixa_nao_muda_nem_ganha_campo(self):
        registro = custo.custo_da_chamada(self.root, SONNET, uso_anthropic(lidos=500000))
        self.assertNotIn('faixa', registro)
        self.assertNotIn('tokens_prompt', registro)
        self.assertEqual(registro['usd'], '0.147000')

    def test_a_estimativa_usa_a_faixa_alta(self):
        self.orcamento(modelos_permitidos=[SONNET, SOL, HAIKU], perfil_estimativa=None)  # the older typical question
        minima = custo.ler_orcamento(self.root)['estimativa_minima_tokens']
        alta = self.usd(self.ALTA, {'entrada': minima['entrada'], 'saida': minima['saida']}) * custo.cambio(self.root)
        self.assertLessEqual(minima['entrada'], 100000)  # by the prompt it would be the low tier
        self.assertEqual(custo.estimativa_minima_brl(self.root, HAIKU), alta)
        self.assertEqual(custo.faixa_por_precos(self.root, HAIKU)[0], alta)
        tipica = custo.ler_orcamento(self.root)['estimativa_tipica_tokens']
        cache = int(Decimal(tipica['entrada']) * Decimal(str(tipica['fracao_cache'])))
        uso = {'entrada_sem_cache': tipica['entrada'] - cache, 'cache_leitura': cache, 'saida': tipica['saida']}
        self.assertEqual(custo.faixa_por_precos(self.root, HAIKU)[1], self.usd(self.ALTA, uso) * custo.cambio(self.root))
        # A typical question configured below the limit is still estimated at the high tier.
        self.orcamento(modelos_permitidos=[SONNET, SOL, HAIKU], perfil_estimativa=None,
                       estimativa_tipica_tokens={'entrada': 95000, 'fracao_cache': 0.1, 'saida': 20000})
        uso = {'entrada_sem_cache': 85500, 'cache_leitura': 9500, 'saida': 20000}
        self.assertEqual(custo.faixa_por_precos(self.root, HAIKU)[1], self.usd(self.ALTA, uso) * custo.cambio(self.root))
        self.assertEqual(custo.estimativa_minima_brl(self.root, SONNET),
                         self.usd({**self.BAIXA, 'entrada': 2.0, 'saida': 10.0}, {'entrada': minima['entrada'], 'saida': minima['saida']})
                         * custo.cambio(self.root))

    def test_o_haiku_nao_esta_na_lista_padrao_e_entra_pela_configuracao(self):
        with self.assertRaisesRegex(ValueError, f'{HAIKU} não está entre os permitidos'):
            custo.conferir_modelo(self.root, 'anthropic', HAIKU)
        self.orcamento(modelos_permitidos=[SONNET, SOL, HAIKU])
        custo.conferir_modelo(self.root, 'anthropic', HAIKU)
        self.assertIn({'modelo': HAIKU, 'provedor': 'anthropic', 'preco_estimado': False}, custo.modelos_permitidos(self.root))

    def test_o_preco_mais_alto_olha_tambem_a_faixa_alta(self):
        tabela = ler_json(ROOT / custo.TABELA)
        tabela['modelos']['anthropic'][HAIKU]['faixa_alta']['saida'] = 99.0
        self.assertEqual(custo.preco_maximo(tabela)['saida'], 99.0)
        self.assertNotIn('faixa_alta', custo.preco_maximo(tabela))
        self.assertNotIn('acima_de_tokens_prompt', custo.preco_maximo(tabela))

    def test_faixa_alta_malformada_recusa_a_tabela(self):
        for estragar in (lambda f: f.pop('acima_de_tokens_prompt'), lambda f: f.update(acima_de_tokens_prompt=0),
                         lambda f: f.update(acima_de_tokens_prompt=1.5), lambda f: f.update(acima_de_tokens_prompt=True),
                         lambda f: f.pop('saida'), lambda f: f.pop('cache_escrita_1h'), lambda f: f.update(cache_escrita_30m=1.0),
                         lambda f: f.update(saida=-1), lambda f: f.update(outra=1.0), lambda f: f.update(saida='2,5')):
            tabela = ler_json(ROOT / custo.TABELA)
            estragar(tabela['modelos']['anthropic'][HAIKU]['faixa_alta'])
            escrever_json(self.root / custo.TABELA, tabela)
            with self.subTest(faixa=str(tabela['modelos']['anthropic'][HAIKU]['faixa_alta'])[:80]), \
                    self.assertRaisesRegex(ValueError, 'faixa_alta de claude-haiku-5-5|preço de claude-haiku-5-5'):
                custo.tabela_precos(self.root)
        tabela = ler_json(ROOT / custo.TABELA)
        tabela['modelos']['anthropic'][HAIKU]['faixa_alta'] = [1]
        escrever_json(self.root / custo.TABELA, tabela)
        with self.assertRaisesRegex(ValueError, 'faixa_alta de claude-haiku-5-5'):
            custo.tabela_precos(self.root)


class CotaTest(Base):
    def gastar(self, conta, reais):
        return custo.somar_gasto(self.root, conta, int(Decimal(str(reais)) * custo.MICRO))

    def test_gasto_mensal_por_conta_e_da_organizacao_renova_no_mes_seguinte(self):
        with mock.patch.object(custo, 'mes', return_value='2026-11'):
            self.gastar('a', 30)
            self.assertEqual(self.gastar('b', 12.5), {'conta': 12_500_000, 'organizacao': 42_500_000,
                                                          'instalacao': 42_500_000})
            self.assertEqual(custo.gasto(self.root, 'a'), {'conta': 30_000_000, 'organizacao': 42_500_000,
                                                              'instalacao': 42_500_000})
        with mock.patch.object(custo, 'mes', return_value='2026-12'):
            self.assertEqual(custo.gasto(self.root, 'a'), {'conta': 0, 'organizacao': 0, 'instalacao': 0})
            custo.conferir_antes(self.root, 'a', SONNET)
        registro = ler_json(self.root / 'ajustes/gasto_mensal.json')
        self.assertEqual(sorted(registro['meses']), ['2026-11', '2026-12'])  # the check before the question writes it
        self.assertEqual(registro['meses']['2026-12']['contas'], {'a': 0})

    def test_estouro_no_meio_do_mes_recusa_com_a_mensagem_do_w11(self):
        self.orcamento(mensal_por_conta_brl=50)
        with mock.patch.object(custo, 'mes', return_value='2026-11'):
            self.gastar('a', 49.5)  # the balance does not cover a short question (about R$ 1,10)
            with self.assertRaises(custo.CotaEsgotada) as recusa:
                custo.conferir_antes(self.root, 'a', SONNET)
        mensagem = str(recusa.exception)
        self.assertEqual(mensagem, 'Sua cota do mês acabou. Você usou R$ 49,50 de R$ 50,00. Documentos, conferência e '
                                   'caderno seguem funcionando.')
        self.assertEqual(erros.codigo_de(mensagem), ('cota_mensal_conta', {'usado': '49,50', 'teto': '50,00'}))
        custo.conferir_antes(self.root, 'outra', SONNET)  # another account still has its quota

    def test_cota_da_organizacao_e_o_convidado_nao_ve_os_valores(self):
        self.orcamento(mensal_por_conta_brl=50, mensal_organizacao_brl=60)
        self.gastar('a', 40), self.gastar('b', 20)
        with self.assertRaisesRegex(custo.CotaEsgotada, r'^A cota do mês da instalação acabou\. Foram usados R\$ 60,00 de R\$ 60,00\.'):
            custo.conferir_antes(self.root, 'c', SONNET)
        with self.assertRaises(custo.CotaEsgotada) as recusa:
            custo.conferir_antes(self.root, 'c', SONNET, convidado=True)
        self.assertNotIn('R$', str(recusa.exception))
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'cota_mensal_organizacao')

    def test_situacao_para_a_barra_de_cota(self):
        self.orcamento(mensal_por_conta_brl=50, mensal_organizacao_brl=500)
        self.gastar('a', 12.345)
        administrador = custo.situacao(self.root, 'a', administrador=True)
        self.assertEqual(administrador['conta'], {'gasto_brl': '12.35', 'teto_brl': '50.00', 'saldo_brl': '37.65',
                                                  'esgotada': False})
        self.assertEqual(administrador['organizacao']['gasto_brl'], '12.35')
        self.assertEqual(administrador['moeda'], 'BRL')
        self.assertNotIn('organizacao', custo.situacao(self.root, 'a'))

    def test_registro_ilegivel_nunca_vira_zero_gasto(self):
        registro = self.root / 'ajustes/gasto_mensal.json'
        registro.parent.mkdir()
        registro.write_text('{corrompido', encoding='utf-8')  # and no previous copy
        with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro) as recusa:
            custo.conferir_antes(self.root, 'a', SONNET)
        self.assertIsInstance(recusa.exception, custo.CotaEsgotada)  # treated as an exhausted quota
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'gasto_ilegivel')
        with self.assertRaises(custo.GastoSemRegistro):
            custo.situacao(self.root, 'a')

    def test_mes_danificado_e_registro_ilegivel(self):
        for danificado in ({'contas': 'x', 'organizacoes': {}}, {'contas': {'a': '10'}, 'organizacoes': {}},
                           {'organizacoes': {}}, [], {'contas': {'a': -5}, 'organizacoes': {}}):
            with self.subTest(danificado=danificado):
                (self.root / 'ajustes').mkdir(exist_ok=True)
                (self.root / 'ajustes/gasto_mensal.anterior.json').unlink(missing_ok=True)
                (self.root / 'ajustes/gasto_mensal.json').write_text(
                    json.dumps({'esquema': 1, 'meses': {custo.mes(): danificado}}), encoding='utf-8')
                with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro):
                    custo.conferir_antes(self.root, 'a', SONNET)

    def test_chamada_nao_gravada_e_somada_na_primeira_gravacao(self):
        with mock.patch.object(custo, '_atomico', side_effect=OSError(28, 'No space left on device')), \
                self.assertLogs('vlado.custo', 'WARNING'):
            with self.assertRaises(custo.GastoSemRegistro):
                custo.somar_gasto(self.root, 'a', 643500)
        with self.assertLogs('vlado.custo', 'WARNING') as aviso:
            custo.conferir_antes(self.root, 'a', SONNET)  # the check before the next question writes it
        self.assertIn('somadas agora', '\n'.join(aviso.output))
        self.assertEqual(custo.gasto(self.root, 'a'), {'conta': 643500, 'organizacao': 643500,
                                                              'instalacao': 643500})
        self.assertEqual(custo.somar_gasto(self.root, 'a', 1)['conta'], 643501)  # added once

    def test_copia_que_nao_grava_nao_conta_de_novo(self):
        original = custo._atomico

        def sem_copia(caminho, conteudo, **opcoes):
            if Path(caminho).name == 'gasto_mensal.anterior.json':
                raise OSError(28, 'No space left on device')
            return original(caminho, conteudo, **opcoes)
        self.gastar('a', 1)  # a good copy exists before
        with mock.patch.object(custo, '_atomico', side_effect=OSError(28, 'No space left on device')), \
                self.assertLogs('vlado.custo', 'WARNING'):
            with self.assertRaises(custo.GastoSemRegistro):
                self.gastar('a', 0.64)  # kept in memory
        with mock.patch.object(custo, '_atomico', side_effect=sem_copia), self.assertLogs('vlado.custo', 'WARNING'):
            for _ in range(3):  # the ledger writes, its copy does not
                totais = self.gastar('a', 0)
        self.assertEqual(totais['conta'], 1_640_000)  # 1 + 0.64, once: never counted again
        self.assertEqual(custo.gasto(self.root, 'a')['conta'], 1_640_000)
        self.assertFalse((self.root / 'ajustes/gasto_mensal.anterior.json').exists())  # a stale copy never stands in
        self.assertEqual(self.gastar('a', 0)['conta'], 1_640_000)  # writable again: same total, copy back
        self.assertTrue((self.root / 'ajustes/gasto_mensal.anterior.json').exists())
        self.assertFalse((self.root / 'ajustes/gasto_mensal.anterior.invalida.json').exists())  # its mark gone
        (self.root / 'ajustes/gasto_mensal.json').write_text('{corrompido', encoding='utf-8')
        with self.assertLogs('vlado.custo', 'WARNING'):
            self.assertEqual(custo.gasto(self.root, 'a')['conta'], 1_640_000)  # the new copy is read

    def copia_que_nao_troca_nem_sai(self):
        """The copy can be neither replaced nor removed (a read-only file on Windows)."""
        copia = self.root / 'ajustes/gasto_mensal.anterior.json'
        if os.name == 'nt':
            os.chmod(copia, stat.S_IREAD)
            self.addCleanup(lambda: copia.exists() and os.chmod(copia, stat.S_IREAD | stat.S_IWRITE))
            return contextlib.nullcontext()
        # POSIX replaces and removes a read-only file in a writable folder: both refused here instead.
        atomico, unlink = custo._atomico, Path.unlink

        def sem_trocar(caminho, conteudo, **opcoes):
            if Path(caminho) == copia:
                raise PermissionError(13, 'Permission denied')
            return atomico(caminho, conteudo, **opcoes)

        def sem_remover(caminho, missing_ok=False):
            if Path(caminho) == copia:
                raise PermissionError(13, 'Permission denied')
            return unlink(caminho, missing_ok=missing_ok)
        pilha = contextlib.ExitStack()
        pilha.enter_context(mock.patch.object(custo, '_atomico', side_effect=sem_trocar))
        pilha.enter_context(mock.patch.object(Path, 'unlink', sem_remover))
        return pilha

    def test_copia_que_nao_troca_nem_sai_nunca_vale_no_lugar_do_registro(self):
        self.gastar('a', 1)  # ledger and copy: R$ 1,00
        with self.copia_que_nao_troca_nem_sai(), self.assertLogs('vlado.custo', 'WARNING') as aviso:
            self.assertEqual(self.gastar('a', 0.6435)['conta'], 1_643_500)
        self.assertIn('marcada como velha', '\n'.join(aviso.output))
        copia = json.loads((self.root / 'ajustes/gasto_mensal.anterior.json').read_text(encoding='utf-8'))
        self.assertEqual(copia['meses'][custo.mes()]['contas']['a'], 1_000_000)  # it stayed behind
        (self.root / 'ajustes/gasto_mensal.json').write_text('{corrompido', encoding='utf-8')
        with self.assertLogs('vlado.custo', 'WARNING') as aviso, self.assertRaises(custo.GastoSemRegistro):
            custo.gasto(self.root, 'a')  # the Coruja's proof read R$ 1,00 here, for R$ 1,6435
        self.assertIn('mais velha que o registro', '\n'.join(aviso.output))
        with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro):
            custo.conferir_antes(self.root, 'a', SONNET)  # quota exhausted, never R$ 1,00 spent

    def test_copia_velha_sem_marca_legivel_tambem_nao_vale(self):
        for marca in ('{quebrada', '{"geracao_minima": "3"}', '[]'):
            with self.subTest(marca=marca):
                self.gastar('a', 1)
                (self.root / 'ajustes/gasto_mensal.anterior.invalida.json').write_text(marca, encoding='utf-8')
                (self.root / 'ajustes/gasto_mensal.json').write_text('{corrompido', encoding='utf-8')
                with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro):
                    custo.gasto(self.root, 'a')
                for nome in ('gasto_mensal.json', 'gasto_mensal.anterior.json', 'gasto_mensal.anterior.invalida.json'):
                    (self.root / 'ajustes' / nome).unlink()

    def test_sem_registro_nem_copia_mas_com_marca_nao_e_zero(self):
        self.gastar('a', 1)
        with self.copia_que_nao_troca_nem_sai(), self.assertLogs('vlado.custo', 'WARNING'):
            self.gastar('a', 1)
        for nome in ('gasto_mensal.json', 'gasto_mensal.anterior.json'):
            caminho = self.root / 'ajustes' / nome
            os.chmod(caminho, stat.S_IREAD | stat.S_IWRITE)
            caminho.unlink()
        with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro):
            custo.gasto(self.root, 'a')  # something was spent here: never the empty ledger

    def test_geracao_sobe_a_cada_gravacao_e_danificada_e_ilegivel(self):
        self.gastar('a', 1)
        self.gastar('a', 1)
        registro = json.loads((self.root / 'ajustes/gasto_mensal.json').read_text(encoding='utf-8'))
        self.assertEqual(registro['geracao'], 2)
        for danificada in ('2', -1, 1.5):
            with self.subTest(geracao=danificada):
                (self.root / 'ajustes/gasto_mensal.json').write_text(
                    json.dumps({**registro, 'geracao': danificada}), encoding='utf-8')
                with self.assertLogs('vlado.custo', 'WARNING'):
                    self.assertEqual(custo.gasto(self.root, 'a')['conta'], 2_000_000)  # from the copy

    def test_registro_ilegivel_lido_da_copia_anterior(self):
        self.gastar('a', 40)
        (self.root / 'ajustes/gasto_mensal.json').write_text('{corrompido', encoding='utf-8')
        with self.assertLogs('vlado.custo', 'WARNING') as aviso:
            self.assertEqual(custo.gasto(self.root, 'a')['conta'], 40_000_000)
        self.assertIn('cópia anterior', '\n'.join(aviso.output))
        self.orcamento(mensal_por_conta_brl=40)
        with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaisesRegex(custo.CotaEsgotada, 'Você usou R\\$ 40,00'):
            custo.conferir_antes(self.root, 'a', SONNET)

    def test_gasto_que_nao_grava_recusa_a_pergunta(self):
        with mock.patch.object(custo, '_atomico', side_effect=OSError(28, 'No space left on device')), \
                self.assertLogs('vlado.custo', 'WARNING'):
            with self.assertRaises(custo.GastoSemRegistro) as recusa:
                custo.conferir_antes(self.root, 'a', SONNET)
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'gasto_nao_registrado')
        custo.conferir_antes(self.root, 'a', SONNET)  # writable again

    def test_configuracao_invalida_recusa_sem_gastar(self):
        for invalido in ({'mensal_por_conta_brl': 0}, {'mensal_organizacao_brl': 'muito'}, {'outro': 1},
                         {'execucoes_simultaneas': 0}, {'modelos_permitidos': []}, {'cambio_brl_por_usd': -1},
                         {'execucoes_simultaneas_por_organizacao': 0}):
            with self.subTest(invalido):
                self.orcamento(**invalido)
                with self.assertRaises(ValueError):
                    custo.conferir_antes(self.root, 'a', SONNET)


class ModelosPermitidosTest(Base):
    def test_configuracao_recusa_modelo_fora_da_lista(self):
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelo_preferido': SONNET})
        antes = (self.root / 'ajustes/inferencia.json').read_bytes()
        with self.assertRaises(ValueError) as recusa:
            inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelo_preferido': 'claude-fable-5-2'})
        self.assertIn('claude-fable-5-2 não está entre os permitidos nesta instalação (claude-sonnet-5-5)', str(recusa.exception))
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'modelo_nao_permitido')
        self.assertEqual((self.root / 'ajustes/inferencia.json').read_bytes(), antes)  # nothing saved
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'openai', 'modelo_preferido': None})  # GPT Sol 6.1
        self.orcamento(modelos_permitidos=[SONNET, 'claude-fable-5-2'])
        with self.assertRaisesRegex(ValueError, 'nenhum deste provedor'):
            inferencia_api.salvar_inferencia(self.root, {'provedor': 'openai', 'modelo_preferido': None})
        inferencia_api.salvar_inferencia(self.root, {'provedor': 'anthropic', 'modelo_preferido': 'claude-fable-5-2'})
        self.assertEqual(inferencia_api.resumo_inferencia(self.root)['modelos_permitidos'],
                         [{'modelo': SONNET, 'provedor': 'anthropic', 'preco_estimado': False},
                          {'modelo': 'claude-fable-5-2', 'provedor': 'anthropic', 'preco_estimado': False}])

    def test_modelo_da_anthropic_sem_preco_nao_entra_nos_permitidos(self):
        self.orcamento(modelos_permitidos=['claude-sonet-5-5'])  # a mistyped name: no price, so it is never Anthropic
        with self.assertRaisesRegex(ValueError, 'claude-sonet-5-5 não está entre os permitidos'):
            custo.conferir_modelo(self.root, 'anthropic', 'claude-sonet-5-5')
        self.tabela(modelos={'anthropic': {}, 'openai': {'modelo-openai-sintetico': PRECO_OPENAI}})
        self.orcamento(modelos_permitidos=['modelo-openai-sintetico'])
        custo.conferir_modelo(self.root, 'openai', 'modelo-openai-sintetico')

    def test_servidor_de_inferencia_avisa_o_modelo_recusado_na_pergunta(self):
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': 'claude-fable-5-2'})
        servidor = inferencia_api.ServidorAPI.__new__(inferencia_api.ServidorAPI)
        servidor.root = self.root
        with mock.patch.object(inferencia_api.ServidorAPI, '_chave', return_value='chave-sintetica-de-teste'):
            conta = servidor._conta({})['account']
            self.assertIn('claude-fable-5-2 não está entre os permitidos', conta['recusa_modelo'])
            self.orcamento(modelos_permitidos=['claude-fable-5-2'])
            self.assertNotIn('recusa_modelo', servidor._conta({})['account'])


class ServidorRecusando(integracao.FakeServer):
    recusa = 'O modelo claude-fable-5-2 não está entre os permitidos nesta instalação (claude-sonnet-5-5).'

    def call(self, method, params=None):
        resposta = super().call(method, params)
        if method == 'account/read':
            resposta['account']['recusa_modelo'] = self.recusa
        return resposta


class PerguntaTest(unittest.TestCase):
    """Through Conversas with the simulated provider (integracao.FakeServer)."""
    start = integracao.CodexIntegrationTest.start

    def setUp(self):
        integracao.CodexIntegrationTest.setUp(self)
        self.config = ler_json(self.root / 'configuracao.json')
        # These tests add up the cost of each call of the turns, to the micro-real: the scope classifier (item 13), billed
        # like any call and tested in test_travas_conversa, answers here with no usage.
        sem_custo = mock.patch.object(integracao.FakeServer, 'uso_escopo', {})
        sem_custo.start()
        self.addCleanup(sem_custo.stop)

    def orcamento(self, **valores):
        escrever_json(self.root / 'configuracao.json', {**self.config, 'orcamento': valores})

    def ocupada(self, conta, dono=None):
        """An execution in course for ``conta`` (as perguntar leaves it while the stages run)."""
        identificador = f'{len(self.manager.contexts):032x}'
        self.manager.contexts[identificador] = {'meta': {'conta': conta, 'dono': dono, 'estado': 'executando'},
                                                'busy': True, 'events': []}
        self.addCleanup(self.manager.contexts.pop, identificador, None)

    def pergunta(self, **extra):
        return {'caso': 'alpha', 'pergunta': 'Pergunta técnica sintética.', **extra}

    def test_gasto_com_cache_registrado_por_chamada_e_estouro_no_meio_interrompe(self):
        # The simulated model has no price: its minimum estimate is at the highest prices, kept small here.
        self.orcamento(mensal_por_conta_brl=1.0, estimativa_minima_tokens={'entrada': 1000, 'saida': 100})
        identificador = self.start()
        rpc = self.manager.rpc
        uso = uso_anthropic()  # R$ 0,6435 at Sonnet 5.5
        rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET, 'uso': uso})
        ctx = self.manager.contexts[identificador]
        esperar(lambda: ctx['meta'].get('custo_micro_brl') == 643500, 5)
        registro = ler_json(ctx['run'] / 'saidas/api_uso_0001.json')
        self.assertEqual((registro['custo']['brl'], registro['custo']['preco_de']), ('0.643500', SONNET))
        self.assertEqual(registro['custo']['tokens']['cache_leitura'], 200000)
        self.assertFalse(ctx.get('cancel'))
        rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET, 'uso': uso})  # R$ 1,287 > R$ 1,00
        aguardar_fim(self.manager, identificador)
        lido = self.manager.eventos(identificador)
        eventos = lido['eventos']
        # The conversation is read by the colleagues of the case: what the ceiling says there has no number (B1 of P1).
        self.assertTrue(any(e['tipo'] == 'erro' and e['dados']['mensagem'].startswith(
            'A cota do mês de quem fez a pergunta acabou.') for e in eventos))
        for e in eventos:
            if e['tipo'] in ('erro', 'aviso'):
                self.assertNotRegex(json.dumps(e['dados'], ensure_ascii=False), r'\d', e)
        self.assertNotRegex(lido['conversa']['situacao']['mensagem'], r'\d')
        self.assertEqual(erros.codigo_de(lido['conversa']['situacao']['mensagem'])[0], 'cota_mensal_pessoa')
        self.assertTrue(any(method == 'turn/interrupt' for method, _ in rpc.calls))
        self.assertEqual(ctx['meta']['situacao']['causa'], 'limite_cota_conta')
        self.assertEqual(custo.gasto(self.root, None)['conta'], 1_287_000)
        with self.assertRaisesRegex(custo.CotaEsgotada, r'Você usou R\$ 1,29 de R\$ 1,00'):
            self.manager.perguntar(self.pergunta())

    def test_gasto_somado_mesmo_com_limites_de_tokens_ilegiveis(self):
        identificador = self.start()
        escrever_json(self.root / 'configuracao.json', {**self.config, 'limites': {'outro': 1}})  # broken mid-question
        self.manager.rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET, 'uso': uso_anthropic()})
        esperar(lambda: custo.gasto(self.root, None)['conta'] == 643500, 5, 'o gasto não foi somado')
        eventos = self.manager.eventos(identificador)['eventos']
        self.assertTrue(any(e['tipo'] == 'aviso' and 'Limites de tokens não conferidos' in e['dados']['mensagem']
                            for e in eventos))

    def test_gasto_que_nao_grava_interrompe_e_recusa_a_proxima(self):
        identificador = self.start()
        with mock.patch.object(custo, '_atomico', side_effect=OSError(28, 'No space left on device')), \
                self.assertLogs('vlado.custo', 'WARNING'):
            self.manager.rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET, 'uso': uso_anthropic()})
            aguardar_fim(self.manager, identificador)
            eventos = self.manager.eventos(identificador)['eventos']
            self.assertTrue(any(e['tipo'] == 'erro' and e['dados']['mensagem'].startswith(
                'O gasto do mês não pode ser registrado agora') for e in eventos))
            self.assertTrue(any(method == 'turn/interrupt' for method, _ in self.manager.rpc.calls))
            self.assertEqual(self.manager.contexts[identificador]['meta']['situacao']['causa'], 'gasto_nao_registrado')
            with self.assertRaisesRegex(custo.GastoSemRegistro, 'nenhuma pergunta é feita até o registro voltar'):
                self.manager.perguntar(self.pergunta())
        with self.assertLogs('vlado.custo', 'WARNING'):  # recorded again: the call that stopped it is added
            self.assertTrue(self.manager.perguntar(self.pergunta())['conversa'])
        self.assertEqual(custo.gasto(self.root, None)['conta'], 643500)

    def test_custo_que_nao_calcula_interrompe(self):
        identificador = self.start()
        with mock.patch.object(custo, 'custo_da_chamada', side_effect=ValueError('precos_modelos.json ilegível')):
            self.manager.rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET, 'uso': uso_anthropic()})
            aguardar_fim(self.manager, identificador)
        eventos = self.manager.eventos(identificador)['eventos']
        self.assertTrue(any(e['tipo'] == 'erro' and 'o custo da última chamada não pôde ser calculado'
                            in e['dados']['mensagem'] for e in eventos))

    def test_administrador_tambem_tem_cota(self):
        self.orcamento(mensal_por_conta_brl=5.0)
        custo.somar_gasto(self.root, 'conta-admin', 5 * 1_000_000)
        with self.assertRaisesRegex(custo.CotaEsgotada, 'Sua cota do mês acabou'):
            self.manager.perguntar(self.pergunta(), dono=None, conta='conta-admin')
        self.assertTrue(self.manager.perguntar(self.pergunta(), dono=None, conta='outro-admin')['conversa'])

    def test_teto_de_perguntas_simultaneas_por_conta_e_no_total(self):
        self.orcamento(execucoes_simultaneas_por_conta=1, execucoes_simultaneas=2)
        self.ocupada('a')
        with self.assertRaises(ValueError) as recusa:
            self.manager.perguntar(self.pergunta(), conta='a')
        self.assertTrue(str(recusa.exception).startswith('Já há 1 pergunta em andamento nesta conta.'))
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('execucoes_simultaneas_conta', {'limite': 1}))
        self.ocupada('b')
        with self.assertRaises(ValueError) as recusa:
            self.manager.perguntar(self.pergunta(), conta='c')
        # The installation's count adds up every newsroom (accounts contract, 4.5): no number in it.
        self.assertTrue(str(recusa.exception).startswith('A Mesa está no limite de perguntas em andamento.'))
        self.assertNotRegex(str(recusa.exception), r'\d')
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('execucoes_simultaneas_mesa', {}))

    def test_teto_de_perguntas_simultaneas_por_redacao(self):
        # Until the Onda 2 links accounts to newsrooms, chaves_orcamento says which: here 'a' and 'b' share one.
        redacoes = {'a': 'redacao-1', 'b': 'redacao-1', 'c': 'redacao-2'}
        original = custo.chaves_orcamento
        por_redacao = lambda conta, root=None: {**original(conta, root), 'organizacao': redacoes.get(conta, custo.ORGANIZACAO)}
        self.orcamento(execucoes_simultaneas_por_conta=2, execucoes_simultaneas=4)
        self.ocupada('a')
        self.ocupada('b')  # two in redacao-1
        with mock.patch.object(custo, 'chaves_orcamento', por_redacao):
            self.manager._conferir_simultaneas('b')  # null (the default): only the total counts
        self.orcamento(execucoes_simultaneas_por_conta=2, execucoes_simultaneas_por_organizacao=2,
                       execucoes_simultaneas=4)
        with mock.patch.object(custo, 'chaves_orcamento', por_redacao):
            with self.assertRaises(ValueError) as recusa:
                self.manager.perguntar(self.pergunta(), conta='b')
            self.assertTrue(str(recusa.exception).startswith('Já há 2 perguntas em andamento nesta redação.'))
            self.assertEqual(erros.codigo_de(str(recusa.exception)), ('execucoes_simultaneas_redacao', {'limite': 2}))
            # The Coruja's proof (B1): a guest of the newsroom got that sentence, with the number. Now the
            # installation's, which says neither the count nor whether it is the newsroom's or the others'.
            redacoes['convidado-b'] = 'redacao-1'
            with self.assertRaises(ValueError) as recusa:
                self.manager.perguntar(self.pergunta(), dono='convite-b', conta='convidado-b')
            self.assertNotRegex(str(recusa.exception), r'\d')
            self.assertEqual(erros.codigo_de(str(recusa.exception)), ('execucoes_simultaneas_mesa', {}))
            self.assertTrue(self.manager.perguntar(self.pergunta(), conta='c')['conversa'])  # the other newsroom

    def test_redacao_no_teto_recebe_a_recusa_dela_e_nao_a_da_instalacao(self):
        # Both full: a newsroom at its own ceiling learns nothing of the others (checked before the total).
        redacoes = {'a': 'redacao-1', 'b': 'redacao-1', 'c': 'redacao-2'}
        original = custo.chaves_orcamento
        por_redacao = lambda conta, root=None: {**original(conta, root), 'organizacao': redacoes.get(conta, custo.ORGANIZACAO)}
        self.orcamento(execucoes_simultaneas_por_conta=2, execucoes_simultaneas_por_organizacao=1,
                       execucoes_simultaneas=1)
        self.ocupada('a')
        with mock.patch.object(custo, 'chaves_orcamento', por_redacao):
            with self.assertRaises(ValueError) as recusa:
                self.manager.perguntar(self.pergunta(), conta='b')
            self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'execucoes_simultaneas_redacao')
            with self.assertRaises(ValueError) as recusa:
                self.manager.perguntar(self.pergunta(), conta='c')  # within its own: the installation's
            self.assertEqual(erros.codigo_de(str(recusa.exception)), ('execucoes_simultaneas_mesa', {}))

    def test_modelo_fora_da_lista_recusado_antes_da_pergunta(self):
        self.manager.factory, self.manager.rpc = ServidorRecusando, None  # the next status() asks the new one
        antes = set(self.manager.contexts)
        with self.assertRaisesRegex(ValueError, 'não está entre os permitidos'):
            self.manager.perguntar(self.pergunta())
        self.assertEqual(set(self.manager.contexts), antes)  # no conversation was created

    def test_limite_de_tokens_conta_o_cache(self):
        config = {**self.config, 'limites': {'tokens_por_consulta': 100000, 'tokens_por_dia': 10_000_000}}
        escrever_json(self.root / 'configuracao.json', config)
        identificador = self.start()
        # entrada + saida = 1500 (it passed before); with the cache, 231500 tokens.
        self.manager.rpc.emit('item/usage', {'turnId': 'turn-1', 'modelo': SONNET, 'uso': uso_anthropic()})
        aguardar_fim(self.manager, identificador)
        eventos = self.manager.eventos(identificador)['eventos']
        self.assertTrue(any(e['tipo'] == 'erro' and 'Limite de tokens por consulta atingido (231500 de 100000)'
                            in e['dados']['mensagem'] for e in eventos))


class RotaDaCotaTest(Base):
    def test_get_api_cota(self):
        from interface_pesquisa import Servidor
        server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))
        custo.somar_gasto(self.root, None, 2_500_000)
        custo.somar_gasto(self.root, None, 1_000_000, chave_propria=True)  # left from a pilot: never counts here
        con = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        try:
            con.request('GET', '/api/cota', headers={'X-Session-Token': server.token})
            resposta = con.getresponse()
            corpo = json.loads(resposta.read())
        finally:
            con.close()
        self.assertEqual(resposta.status, 200)
        self.assertEqual((corpo['conta']['gasto_brl'], corpo['conta']['teto_brl'], corpo['conta']['saldo_brl']),
                         ('3.50', '50.00', '46.50'))
        self.assertEqual(corpo['organizacao']['gasto_brl'], '2.50')  # the local operator is the administrator
        self.assertNotIn('chave_propria', corpo)  # outside the piloto (local, local-contas): no own-key part


if __name__ == '__main__':
    unittest.main()
