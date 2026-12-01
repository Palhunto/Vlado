"""P81 (a): os candidatos para os quadros, pedidos com exemplo preenchido (MESA.md 1.5.0 ou depois).

Nada dentro da lista recusa a síntese: cada candidato fora da forma é recusado sozinho, contado no evento e no recibo e gravado
com o motivo. Sem candidato, grava-se por quê. A P45 não muda: só o que uma pessoa confirma vira item do quadro. As rodadas de
antes ficam em test_candidatos_quadros. Agente sintético e provedor simulado; sem rede, sem modelo e sem chave.
"""
import copy
import json
import unittest
from unittest import mock

import test_codex_integracao as fixture
import test_fluxo_codex as fluxo
import test_fora_do_briefing as fora
import comum
from comum import ler_json
import instrucoes_mesa
from modo_mesa_fixture import PROJETO, ligar_mesa
from registros_achados import carregar
import sugestoes_quadros as sq


def pessoa(n=1, **mudar):
    return {'chave': f'C{n}', 'tipo': 'pessoa', 'achado_id': 'A001', 'evidencias': ['E001'], 'campos': {'nome': 'Valor'}, **mudar}


def blocos():
    return instrucoes_mesa.blocos_mesa((PROJETO / 'prompts/MESA.md').read_text(encoding='utf-8'))


def exemplo():
    """The filled example the model is shown, read from what goes to it."""
    linhas = [x.strip() for x in blocos()['formato:sintese'].splitlines() if x.strip().startswith('[{"chave"')]
    assert len(linhas) == 1, linhas
    return json.loads(linhas[0])


class Sintese(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n) for n in
                                             ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia, ate_a_sintese, briefing, guardar = (getattr(fora.ForaDoBriefingTest, n) for n in
                                                   ('evidencia', 'ate_a_sintese', 'briefing', 'guardar'))
    versao = None

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        if self.versao:
            troca = mock.patch.object(comum, 'VERSAO_MESA', self.versao)
            troca.start()
            self.addCleanup(troca.stop)
        ligar_mesa(self.root)
        self.fx = self
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}
        self.ate_a_sintese()

    def arquivo(self):
        return self.ctx['run'] / 'saidas/achados/candidatos/r3_sintese.json'

    def entregar(self, **extra):
        """(the result of guardar, the record in disk, the tool event) of a synthesis with ``extra``."""
        resultado = self.guardar({**self.briefing(), **extra})
        evento = [e['dados'] for e in self.ctx['events'] if e['tipo'] == 'ferramenta'][-1]
        return resultado, ler_json(self.arquivo()) if self.arquivo().exists() else None, evento

    def concluir(self):
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))


class NadaNaListaRecusaASinteseTest(Sintese):
    def test_cada_candidato_fora_da_forma_e_recusado_sozinho_contado_e_gravado(self):
        ruins = [('texto', None, 'campos_invalidos'), (None, None, 'campos_invalidos'), ([], None, 'campos_invalidos'),
                 ({}, None, 'chave_invalida'), (pessoa(chave='X1'), None, 'chave_invalida'), (pessoa(chave=3), None, 'chave_invalida'),
                 (pessoa(chave='C0'), None, 'chave_invalida'), (pessoa(chave='C1000'), None, 'chave_invalida'),
                 (pessoa(chave='C1 '), None, 'chave_invalida'), (pessoa(chave=['C9']), None, 'chave_invalida'),
                 (pessoa(1), 'C1', 'chave_repetida'), (pessoa(2, tipo='tabela'), 'C2', 'tipo_invalido'),
                 (pessoa(3, achado_id='A999'), 'C3', 'achado_inexistente'), (pessoa(4, evidencias=['E999']), 'C4', 'evidencia_fora_do_achado'),
                 (pessoa(5, campos={'nome': ''}), 'C5', 'campo_invalido'), (pessoa(6, extra=1), 'C6', 'campos_invalidos')]
        resultado, gravado, evento = self.entregar(candidatos=[pessoa(1), *(r for r, _, _ in ruins)])
        self.assertEqual([c['chave'] for c in gravado['candidatos']], ['C1'])
        self.assertEqual(sorted((r['chave'] or '', r['codigo']) for r in gravado['recusados']), sorted((k or '', c) for _, k, c in ruins))
        self.assertTrue(all(r['motivo'] for r in gravado['recusados']))
        codigos = [c for _, _, c in ruins]
        conta = {'aceitos': 1, 'recusados': {c: codigos.count(c) for c in set(codigos)}}
        self.assertEqual((resultado['candidatos'], evento['candidatos']), (conta, conta))
        self.assertEqual(resultado['estado'], 'etapa_validada')
        _, manifesto = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        self.assertEqual((gravado['registros_sha256'], gravado['versao_mesa'], gravado['esquema']),
                         (manifesto['registros_sha256'], comum.VERSAO_MESA, 1))
        self.assertIsNone(gravado['sem_candidatos'])
        self.concluir()

    def test_o_excedente_de_quarenta_e_recusado_e_os_quarenta_entram(self):
        resultado, gravado, _ = self.entregar(candidatos=[pessoa(n) for n in range(1, 44)])
        self.assertEqual([c['chave'] for c in gravado['candidatos']], [f'C{n}' for n in range(1, 41)])
        self.assertEqual([(r['chave'], r['codigo']) for r in gravado['recusados']], [(f'C{n}', 'excede_o_teto') for n in (41, 42, 43)])
        self.assertEqual(resultado['candidatos'], {'aceitos': 40, 'recusados': {'excede_o_teto': 3}})

    def test_a_ligacao_que_perde_uma_ponta_cai_sozinha(self):
        ligacao = {**pessoa(3), 'tipo': 'ligacao', 'campos': {'de': 'C1', 'para': 'C2', 'tipo': 'sócia'}}
        _, gravado, _ = self.entregar(candidatos=[pessoa(1), pessoa(2, campos={}), ligacao])
        self.assertEqual([(r['chave'], r['codigo']) for r in gravado['recusados']], [('C2', 'campos_invalidos'), ('C3', 'ponta_invalida')])

    def test_so_o_que_nao_e_lista_recusa_a_entrega_e_a_mesma_etapa_aceita_a_correcao(self):
        for valor in ({'C1': pessoa()}, 'C1', 3, True):
            with self.subTest(valor=str(valor)[:20]), self.assertRaisesRegex(ValueError, '^Candidatos para os quadros: envie uma lista'):
                self.guardar({**self.briefing(), 'candidatos': valor})
        self.assertFalse(self.arquivo().exists())
        self.entregar(candidatos=[pessoa()])
        self.concluir()

    def test_todos_recusados_publica_e_nao_inventa_motivo(self):
        resultado, gravado, _ = self.entregar(candidatos=['x'])
        self.assertEqual((gravado['candidatos'], gravado['sem_candidatos'], resultado['candidatos']),
                         ([], None, {'aceitos': 0, 'recusados': {'campos_invalidos': 1}}))
        self.concluir()

    def test_o_que_nao_se_grava_nao_publica(self):
        with mock.patch.object(sq, 'escrever_json', side_effect=OSError('Disco cheio (sintético).')), self.assertRaisesRegex(OSError, 'Disco'):
            self.guardar({**self.briefing(), 'candidatos': []})
        self.assertFalse((self.ctx['run'] / 'saidas/achados/revisoes/r3_sintese').exists())
        self.entregar(candidatos=[])
        self.concluir()


class MotivoTest(Sintese):
    """Without a candidate, why. Until the owner chooses (P97), the reason that is missing is recorded as missing."""
    MOTIVO = 'A pergunta trata de um cálculo, e os achados não citam pessoas nem datas.'

    def test_o_motivo_da_lista_vazia_fica_gravado_no_evento_e_no_recibo(self):
        resultado, gravado, evento = self.entregar(candidatos=[], sem_candidatos='  ' + self.MOTIVO.replace(' ', '\n ', 1) + ' ')
        self.assertEqual(gravado['sem_candidatos'], self.MOTIVO)
        conta = {'aceitos': 0, 'recusados': {}, 'sem_candidatos': self.MOTIVO}
        self.assertEqual((resultado['candidatos'], evento['candidatos']), (conta, conta))
        self.concluir()
        for quadro in sq.QUADROS:
            listado = sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': quadro})
            self.assertEqual([(m['rodada'], m['motivo']) for m in listado['sem_candidatos']], [('R001', self.MOTIVO)])
            self.assertTrue(listado['sem_candidatos'][0]['em_utc'])
            self.assertEqual(listado['sugestoes'], [])

    def test_a_lista_ausente_tambem_e_falta_e_nao_derruba(self):
        resultado, gravado, _ = self.entregar()
        self.assertEqual((gravado['candidatos'], gravado['sem_candidatos']), ([], 'motivo não informado'))
        self.assertEqual(resultado['candidatos']['sem_candidatos'], sq.SEM_MOTIVO)
        self.concluir()

    def test_o_motivo_nao_acompanha_a_lista_com_candidato(self):
        resultado, gravado, _ = self.entregar(candidatos=[pessoa()], sem_candidatos=self.MOTIVO)
        self.assertIsNone(gravado['sem_candidatos'])
        self.assertEqual(resultado['candidatos'], {'aceitos': 1, 'recusados': {}})
        self.concluir()
        self.assertNotIn('sem_candidatos', sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': 'mapa'}))

    def test_os_limites_do_motivo(self):
        for valor, esperado in (('x' * 19, sq.SEM_MOTIVO), ('x' * 20, 'x' * 20), ('x' * 500, 'x' * 500), ('x' * 501, 'x' * 500),
                                (' ' * 40, sq.SEM_MOTIVO), ('x ' * 10, sq.SEM_MOTIVO), (None, sq.SEM_MOTIVO),
                                (['x' * 30], sq.SEM_MOTIVO), (30, sq.SEM_MOTIVO),
                                ('A pessoa de CPF 111.222.333-44 não consta.', sq.MOTIVO_OMITIDO),
                                ('A empresa 11.222.333/0001-44 não consta.', sq.MOTIVO_OMITIDO)):
            with self.subTest(valor=str(valor)[:25]):
                self.assertEqual(sq.motivo_da_falta({'sem_candidatos': valor}, []), esperado)
        self.assertIsNone(sq.motivo_da_falta({'sem_candidatos': 'x' * 30}, [1]))
        self.assertEqual(sq.motivo_da_falta({}, []), sq.SEM_MOTIVO)


class RodadaDeAntesTest(Sintese):
    versao = '1.4.2'

    def test_o_motivo_nao_e_campo_e_a_lista_malformada_continua_recusando(self):
        with self.assertRaisesRegex(ValueError, 'Campos não autorizados na entrega estruturada: sem_candidatos'):
            self.guardar({**self.briefing(), 'candidatos': [], 'sem_candidatos': MotivoTest.MOTIVO})
        for lista in ([pessoa(chave='X1')], [pessoa(), pessoa()], [pessoa(n) for n in range(1, 42)]):
            with self.assertRaisesRegex(ValueError, '^Candidatos para os quadros'):
                self.guardar({**self.briefing(), 'candidatos': lista})

    def test_o_gravado_o_recibo_e_o_evento_sao_os_de_sempre(self):
        resultado, gravado, evento = self.entregar(candidatos=[pessoa(), pessoa(2, tipo='x')])
        self.assertEqual(list(gravado), ['esquema', 'caso_id', 'rodada', 'revisao', 'registros_sha256', 'versao_mesa', 'candidatos', 'recusados'])
        self.assertNotIn('candidatos', resultado)
        self.assertEqual(set(evento), {'acao', 'arquivo', 'retornados', 'etapa'})
        self.concluir()
        self.assertNotIn('sem_candidatos', sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': 'mapa'}))

    def test_sem_a_lista_nao_ha_arquivo(self):
        resultado, gravado, _ = self.entregar()
        self.assertEqual((gravado, 'candidatos' in resultado), (None, False))


class Mesa130Test(RodadaDeAntesTest):
    """The first one that takes candidates (its synthesis has no decisao_colegiada)."""
    versao = '1.3.0'

    def briefing(self, **extra):
        return {k: v for k, v in fora.ForaDoBriefingTest.briefing(self, **extra).items() if k != 'decisao_colegiada'}


class ExemploTest(unittest.TestCase):
    """What the model is shown is what the server takes."""

    def dados(self):
        ligados = {'A001': ['E001'], 'A002': ['E002'], 'A003': ['E003', 'E004'], 'A004': ['E005']}
        return {'achados': [{'id': a, 'versoes': [{'versao': 1}]} for a in ligados],
                'vinculos': [{'achado_id': a, 'versao': 1, 'evidencia_id': e, 'papel': 'suporte'} for a, es in ligados.items() for e in es]}

    def test_o_servidor_aceita_o_exemplo_inteiro(self):
        aceitos, recusados = sq.conferir_pedidos(exemplo(), self.dados())
        self.assertEqual(recusados, [])
        self.assertEqual(aceitos, exemplo_normal(exemplo()))

    def test_o_exemplo_traz_os_cinco_tipos_e_as_tres_formas_de_data(self):
        itens = exemplo()
        self.assertEqual({c['tipo'] for c in itens}, set(sq.TIPOS))
        por_chave = {c['chave']: c for c in itens}
        ligacao = next(c for c in itens if c['tipo'] == 'ligacao')['campos']
        self.assertEqual([por_chave[ligacao[p]]['tipo'] for p in ('de', 'para')], ['pessoa', 'organizacao'])
        datas = [d for c in itens if c['tipo'] == 'acontecimento' for d in c['campos']['datas']]
        self.assertEqual({len(d['valor']) for d in datas}, {4, 7, 10})  # year, month and day
        self.assertTrue(any(d['aproximada'] for d in datas))
        periodo = next(c for c in itens if len(c['campos'].get('datas', [])) == 2)
        self.assertEqual([d['tipo'] for d in periodo['campos']['datas']], ['vigencia_inicio', 'vigencia_fim'])
        self.assertEqual([d['fonte'] for d in periodo['campos']['datas']], [0, 1])  # each end from its own evidence
        self.assertEqual(set(d for x in datas for d in x), sq.CAMPOS_DATA)

    def test_o_pedido_diz_para_nao_copiar_e_para_dizer_o_motivo(self):
        formato = blocos()['formato:sintese']
        for frase in ('não copie nome, data nem ID dele', '"candidatos":[] e, em sem_candidatos, o motivo', 'de 20 a 500 caracteres',
                      'Não invente candidato para preencher a lista', 'e a síntese segue', 'uma pessoa confirma, corrige ou descarta'):
            self.assertIn(frase, formato)
        self.assertNotIn('"candidatos":[]}', formato)
        self.assertNotIn('opcional; até 40', formato)

    def test_vale_so_desde_a_1_5_0(self):
        for versao, vale in (('1.5.0', True), ('2.0.0', True), ('1.4.2', False), ('1.3.0', False), ('x', False), (None, False)):
            self.assertEqual(sq.pedidos({'modo': 'mesa', 'versao': versao}), vale, versao)
        self.assertFalse(sq.pedidos({'modo': 'legado', 'versao': '1.5.0'}))


def exemplo_normal(itens):
    """The candidates as ``conferir`` returns them, with what it fills when it is missing."""
    itens = copy.deepcopy(itens)
    for c in itens:
        if c['tipo'] in ('pessoa', 'organizacao'):
            c['campos'].setdefault('variantes', [])
    return itens


if __name__ == '__main__':
    unittest.main()
