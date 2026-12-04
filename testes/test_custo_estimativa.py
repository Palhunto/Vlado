"""Item 4 da Onda 4: o custo da pergunta em reais antes, durante e depois (CONTRATO_CUSTO_ONDA4).

- Antes: ``codex-estimativa`` dá a faixa do p25 ao p75 das últimas 20 análises concluídas desta apuração, do mesmo
  tipo e modelo (com pelo menos 3), ou a dos preços do modelo (estimativa mínima a estimativa típica, esta medida
  no ensaio: docs/VERIFICACAO.md l. 20, 35 e 51), e o aviso de cota de quem pergunta, sem número.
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


def rodada(root, caso, numero, reais, *, modelo=SONNET, estado='concluido', complemento=False):
    run = Path(root) / 'execucoes' / caso / f'R{numero:03}'
    (run / 'saidas').mkdir(parents=True)
    escrever_json(run / 'registro.json', {'caso_id': caso, 'rodada': run.name,
                                          **({'complemento_de': 'R001'} if complemento else {})})
    escrever_json(run / 'saidas' / 'codex_execucao.json', {'estado': estado})
    escrever_json(run / 'saidas' / 'api_uso_0001.json',
                  {'modelo': modelo, 'custo': {'micro_brl': int(Decimal(str(reais)) * custo.MICRO)}})
    return run


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': None})
        shutil.copyfile(ROOT / custo.TABELA, self.root / custo.TABELA)

    def faixa(self, caso, tipo='pergunta', modelo=SONNET):
        estimativa = custo.estimar(self.root, caso, tipo, modelo)
        return (estimativa['base'], custo.em_reais(estimativa['minimo'] * custo.MICRO),
                custo.em_reais(estimativa['maximo'] * custo.MICRO), estimativa['analises_comparadas'])


class FaixaTest(Base):
    def test_pelos_precos_do_modelo_com_a_estimativa_tipica_medida(self):
        """Sonnet 5.5 at 5.50: 60k uncached in + 8k out = R$ 1.10; 60k uncached + 540k cache read + 8k out = R$ 1.40."""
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
        escrever_json(self.root / custo.TABELA, tabela)
        self.assertEqual(self.faixa('alpha'), ('precos', '1.10', '1.10', None))

    def test_estimativa_tipica_malformada_e_recusada(self):
        tabela = ler_json(self.root / custo.TABELA)
        tabela['orcamento_padrao']['estimativa_tipica_tokens'] = {'entrada': 1, 'fracao_cache': 2, 'saida': 1}
        escrever_json(self.root / custo.TABELA, tabela)
        with self.assertRaisesRegex(ValueError, 'fracao_cache de 0 a 1'):
            custo.ler_orcamento(self.root)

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
        self.assertIsNone(antes['aviso'])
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
