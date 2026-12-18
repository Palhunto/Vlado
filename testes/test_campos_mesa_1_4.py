"""B1 da Coruja sobre cc01b7a: os campos novos do MESA.md 1.4.0 chegam inteiros ao backend.

- decisao_colegiada (R12) está no primeiro nível da síntese, que é estrito: o modo mesa 1.4.0 o aceita com os três
  valores e recusa outro valor; o legado e a Mesa anterior à 1.4.0 continuam recusando a chave.
- buscas (R1) vai dentro do item de cada revisão com acao=pendencia, que o validador lê campo a campo. Desde o
  commit da R1, ele é exigido e conferido: cada consulta é uma busca feita nesta rodada, os 20 primeiros resultados
  que ela devolveu são classificados (só eles, cada um uma vez) e o relevante foi lido; buscas=[] fica para a
  pendência que não vem de uma busca. O legado segue sem a regra.
- R12: com decisao_colegiada "nao_ha", a conferência do briefing recusa a oração com particípio de desfecho sem
  relator, voto ou propõe (desfecho_sem_sujeito); com "ha", "nao_se_aplica" ou sem o campo, nada muda.
Agente sintético e provedor simulado; sem rede e sem modelo.
"""
import json
import unittest

import test_codex_integracao as fixture
import test_fora_do_briefing as fora
import test_fluxo_codex as fluxo
import conferencia_briefing
import fluxo_codex
import instrucoes_mesa
from modo_mesa_fixture import ligar_mesa


class CamposDaMesa14Test(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n) for n in
                                             ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia, ate_a_sintese, briefing, guardar = (getattr(fora.ForaDoBriefingTest, n) for n in
                                                   ('evidencia', 'ate_a_sintese', 'briefing', 'guardar'))
    mesa = True

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        if self.mesa:
            ligar_mesa(self.root)
        self.fx = self
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}

    def concluir(self):
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_sintese_com_decisao_colegiada(self):
        self.ate_a_sintese()
        with self.assertRaisesRegex(ValueError, '^decisao_colegiada: use ha, nao_ha ou nao_se_aplica'):
            self.guardar({**self.briefing(), 'decisao_colegiada': 'talvez'})
        self.guardar({**self.briefing(), 'decisao_colegiada': 'nao_ha'})
        self.concluir()

    def test_decisao_colegiada_e_obrigatorio(self):
        """Owner's decision (b) through the Maestro: no synthesis of a 1.4.0 round skips the R12 check."""
        self.ate_a_sintese()
        sem = {k: v for k, v in self.briefing().items() if k != 'decisao_colegiada'}
        with self.assertRaisesRegex(ValueError, '^Informe decisao_colegiada na síntese'):
            self.guardar(sem)
        self.guardar({**sem, 'decisao_colegiada': 'nao_se_aplica'})
        self.concluir()

    def test_voto_apresentado_como_decisao_recusa_a_sintese(self):
        self.ate_a_sintese()
        voto = self.briefing()
        voto['texto'] = 'Resposta direta: os débitos foram afastados.\n' + voto['texto']
        with self.assertRaisesRegex(ValueError, '"afastados" sem sujeito'):
            self.guardar({**voto, 'decisao_colegiada': 'nao_ha'})
        voto['texto'] = voto['texto'].replace('os débitos foram afastados', 'o relator propõe que os débitos sejam afastados')
        self.guardar({**voto, 'decisao_colegiada': 'nao_ha'})
        self.concluir()

    def test_com_decisao_do_colegiado_o_desfecho_fica_livre(self):
        self.ate_a_sintese()
        decisao = self.briefing()
        decisao['texto'] = 'Resposta direta: os débitos foram afastados pelo Pleno.\n' + decisao['texto']
        self.guardar({**decisao, 'decisao_colegiada': 'ha'})
        self.concluir()

    def ate_a_revisao(self):
        for etapa in ('inventario', 'plano', 'busca'):
            self.step(etapa)
        self.step('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [
            {'subquestao': 'Qual valor a fonte declara?', 'redacao': 'A fonte sintética declara valor 123.',
             'natureza': 'alegacao_atribuida', 'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_VALOR)]},
            {'subquestao': 'O que mais a fonte traz?', 'redacao': 'A fonte sintética traz uma marcação de script.',
             'natureza': 'declaracao_documental', 'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_SCRIPT)]}]})
        self.wait_stage('revisao')
        self.ref = self.refs['hit']['referencia']
        self.tool({'acao': 'ler', 'referencia': self.ref})
        self.devolvidas = fluxo_codex.buscas_da_rodada(self.ctx['run'])['Alfabeto']

    def revisao(self, **pendencia):
        return {'texto': 'Revisão sintética pela mesma IA.', 'revisoes': [
            {'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'Literal.', 'limitacoes': 'Sintético.', 'acao': 'manter'},
            {'achado_id': 'A002', 'suporte': 'nao_sustentado', 'motivo': 'Sem suporte.', 'limitacoes': 'Sintético.',
             'acao': 'pendencia', **pendencia}]}

    def guardar_revisao(self, payload):
        return self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(payload, ensure_ascii=False)})

    def classificadas(self, classe='ja_usado', quantas=None):
        return [{'referencia': r, 'classe': classe} for r in self.devolvidas[:quantas]]

    def ate_o_fim(self):
        self.end()
        self.wait_stage('sintese')
        texto = f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{self.ref}]\n'
        self.step('sintese', {'texto': texto, 'decisao_colegiada': 'nao_se_aplica', 'destinos': [
            {'achado_id': 'A001', 'destino': 'incluido', 'motivo': 'Sustentado e central.'},
            {'achado_id': 'A002', 'destino': 'pendencia', 'motivo': 'Sem suporte.'}]})
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_pendencia_classifica_os_resultados_da_busca(self):
        """R1: buscas goes inside the review item, and each result of the query is classified."""
        self.ate_a_revisao()
        self.assertIn(self.ref, self.devolvidas)
        recusas = (
            ({}, 'informe buscas'),
            ({'buscas': [{'consulta': 'Inexistente', 'resultados': []}]}, 'não foi feita nesta rodada'),
            # From MESA.md 1.7.0 on (B1 of the prevention of the refusals), the refusal says the results' numbers.
            ({'buscas': [{'consulta': 'Alfabeto', 'resultados': self.classificadas('ja_usado', len(self.devolvidas) - 1)}]},
             'classifique-o com n 1, e só ele. Falta o número 1.'),
            ({'buscas': [{'consulta': 'Alfabeto', 'resultados': self.classificadas() + [
                {'referencia': 'f' * 64, 'classe': 'irrelevante'}]}]}, 'Retire 1 item.ns. com n ou referência que ela não devolveu'),
            ({'buscas': [{'consulta': 'Alfabeto', 'resultados': self.classificadas('talvez')}]}, 'cada resultado é'),
            ({'buscas': [{'consulta': 'Alfabeto'}]}, 'cada busca é'),
        )
        for pendencia, motivo in recusas:
            with self.subTest(motivo=motivo), self.assertRaisesRegex(ValueError, motivo):
                self.guardar_revisao(self.revisao(**pendencia))
        self.guardar_revisao(self.revisao(buscas=[{'consulta': 'Alfabeto', 'resultados': self.classificadas('relevante')}]))
        self.ate_o_fim()

    def test_id_que_nao_e_de_achado_publicado_nao_chega_a_frase_das_buscas(self):
        """A neighbour the Coruja measured on c7e43ab8: with acao=pendencia, the model's achado_id went whole into the
        refusal of the searches (its sentence begins with the id), and so to the model, the warning, the log and the
        second attempt's request. Only a published finding's searches are checked; any other id gets the fixed sentence."""
        self.ate_a_revisao()
        intruso = self.revisao()
        intruso['revisoes'][1]['achado_id'] = 'A002 ' + 'VALOR-DO-MODELO\n' * 400
        with self.assertRaises(ValueError) as recusa:
            self.guardar_revisao(intruso)
        texto = str(recusa.exception)
        self.assertEqual(texto, 'Inclua exatamente uma revisão para cada achado publicado.')
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.end()
            self.wait_stage('revisao', 2)
        self.assertEqual(len([linha for linha in registro.output if 'falha da conversa' in linha and texto in linha]), 1)
        self.assertFalse([linha for linha in registro.output if 'VALOR-DO-MODELO' in linha])
        pedido = self.manager.rpc.calls[-1][1]['input'][0]['text']
        self.assertIn('Corrija a falha anterior: ' + texto, pedido)
        self.assertNotIn('VALOR-DO-MODELO', pedido)
        # A published finding's searches are still checked, with its id in the sentence.
        self.tool({'acao': 'ler', 'referencia': self.ref})
        revisao = self.revisao()
        with self.assertRaisesRegex(ValueError, r'^A002 \(acao=pendencia\): informe buscas'):
            self.guardar_revisao(revisao)
        self.guardar_revisao(self.revisao(buscas=[]))
        self.ate_o_fim()

    def test_relevante_sem_leitura_recusa(self):
        self.ate_a_revisao()
        lidas = self.ctx['references']
        guardadas = {r: lidas.pop(r) for r in list(lidas) if r in self.devolvidas}
        with self.assertRaisesRegex(ValueError, 'relevante.*sem leitura nesta rodada'):
            self.guardar_revisao(self.revisao(buscas=[{'consulta': 'Alfabeto', 'resultados': self.classificadas('relevante')}]))
        lidas.update(guardadas)
        self.guardar_revisao(self.revisao(buscas=[{'consulta': 'Alfabeto', 'resultados': self.classificadas('relevante')}]))
        self.ate_o_fim()

    def test_pendencia_que_nao_vem_de_busca(self):
        self.ate_a_revisao()
        self.guardar_revisao(self.revisao(buscas=[]))
        self.ate_o_fim()

    def test_ja_usado_sem_leitura_nem_evidencia_recusa(self):
        """B1 of the Coruja on 2af58d5: "already used" does not waive the reading."""
        registro = {'contrato 77/2019': ['a' * 64, 'b' * 64, 'c' * 64]}
        resultados = [{'referencia': r, 'classe': 'ja_usado'} for r in registro['contrato 77/2019']]
        busca = [{'consulta': 'contrato 77/2019', 'resultados': resultados}]
        with self.assertRaisesRegex(ValueError, 'ja_usado sem leitura nesta rodada nem evidência publicada que o use: '
                                    + 'a' * 64 + ', ' + 'b' * 64 + ', ' + 'c' * 64):
            fluxo_codex.conferir_buscas_da_pendencia('A002', busca, registro, {}, set())
        fluxo_codex.conferir_buscas_da_pendencia('A002', busca, registro, {'a' * 64: {}}, {'b' * 64, 'c' * 64})
        # Known limit of judgement (in the docstring): an irrelevant result needs no reading.
        fluxo_codex.conferir_buscas_da_pendencia('A002', [{'consulta': 'contrato 77/2019', 'resultados': [
            {'referencia': r, 'classe': 'irrelevante'} for r in registro['contrato 77/2019']]}], registro, {}, set())

    def test_a_recusa_nomeia_as_que_faltam_e_as_que_sobram(self):
        registro = {'q': ['a' * 64, 'b' * 64]}
        with self.assertRaisesRegex(ValueError, 'Faltam: ' + 'b' * 64):
            fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': [
                {'referencia': 'a' * 64, 'classe': 'irrelevante'}]}], registro, {})
        with self.assertRaisesRegex(ValueError, 'Não estão entre os primeiros que ela devolveu: ' + 'f' * 64):
            fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': [
                {'referencia': r, 'classe': 'irrelevante'} for r in ('a' * 64, 'b' * 64, 'f' * 64)]}], registro, {})

    def test_a_recusa_corta_a_referencia_inventada(self):
        """N1 of the Coruja on b9aa30a: an invented reference is echoed up to 120 characters."""
        inventada = 'x' * 5000
        with self.assertRaises(ValueError) as recusa:
            fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': [
                {'referencia': inventada, 'classe': 'ja_usado'}]}], {'q': [inventada]}, {}, set())
        self.assertIn('x' * 120 + '.', str(recusa.exception))
        self.assertNotIn('x' * 121, str(recusa.exception))
        with self.assertRaises(ValueError) as recusa:
            fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': [
                {'referencia': inventada, 'classe': 'irrelevante'}]}], {'q': []}, {})
        self.assertNotIn('x' * 121, str(recusa.exception))

    def test_teto_de_resultados_por_consulta(self):
        registro = {'q': [f'{n:064x}' for n in range(25)]}
        primeiros = [{'referencia': r, 'classe': 'irrelevante'} for r in registro['q'][:20]]
        fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': primeiros}], registro, {})
        with self.assertRaisesRegex(ValueError, 'Não estão entre os primeiros que ela devolveu: ' + registro['q'][20]):
            fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': primeiros + [
                {'referencia': registro['q'][20], 'classe': 'irrelevante'}]}], registro, {})
        with self.assertRaisesRegex(ValueError, 'até 10 consultas'):
            fluxo_codex.conferir_buscas_da_pendencia('A001', [{'consulta': 'q', 'resultados': primeiros}] * 11, registro, {})


class CamposNoLegadoTest(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start
    tool, wait_stage, end, step, terminal = CamposDaMesa14Test.tool, CamposDaMesa14Test.wait_stage, \
        CamposDaMesa14Test.end, CamposDaMesa14Test.step, CamposDaMesa14Test.terminal
    evidencia, ate_a_sintese, briefing, guardar = (CamposDaMesa14Test.evidencia, CamposDaMesa14Test.ate_a_sintese,
                                                   CamposDaMesa14Test.briefing, CamposDaMesa14Test.guardar)

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        self.fx = self
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}

    def test_o_legado_continua_recusando_a_chave(self):
        self.ate_a_sintese()
        with self.assertRaisesRegex(ValueError, 'Campos não autorizados na entrega estruturada: decisao_colegiada'):
            self.guardar({**self.briefing(), 'decisao_colegiada': 'nao_ha'})

    ate_a_revisao, revisao, guardar_revisao = (CamposDaMesa14Test.ate_a_revisao, CamposDaMesa14Test.revisao,
                                               CamposDaMesa14Test.guardar_revisao)

    def test_o_legado_segue_sem_a_r1(self):
        self.ate_a_revisao()
        self.guardar_revisao(self.revisao())  # a pending review without buscas, as before
        self.end()
        self.wait_stage('sintese')


DADOS = {'achados': [{'id': 'A001', 'subquestao': '...', 'versoes': [{
    'versao': 1, 'redacao': 'O relator propõe afastar os débitos.', 'natureza': 'alegacao_atribuida', 'limitacoes': '...'}]}],
    'evidencias': [{'id': 'E001', 'trecho': 'Voto pelo afastamento dos débitos.', 'localizador': {}}],
    'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E001', 'papel': 'suporte'}], 'destinos': []}


class DesfechoSemSujeitoTest(unittest.TestCase):
    def tipos(self, texto, decisao='nao_ha'):
        resultado = conferencia_briefing.conferir(texto, DADOS, {'E001': 'R1'}, '', decisao)
        return [(r['tipo'], r['motivo'].split('"')[1]) for r in resultado['recusas']]

    def test_particípios_e_flexoes_sem_sujeito(self):
        for frase, palavra in (('Os débitos foram afastados.', 'afastados'), ('A multa foi mantida.', 'mantida'),
                               ('As falhas foram sanadas no prazo.', 'sanadas'), ('Dano: a empresa foi condenada.', 'condenada'),
                               ('O relator propõe a multa; os débitos foram afastados.', 'afastados'),
                               ('A irregularidade foi mantida [A001@v1].', 'mantida'),
                               # B1 of the Coruja on b9aa30a: the synthetic R002 sentence the Lupa pointed out.
                               ('Alfredo, Zacarias e Nelson alegaram que a revisão de preços não lhes cabia ou seguiu '
                                'pareceres, e foram afastados.', 'afastados'),
                               ('A defesa alegou boa-fé e os débitos foram afastados.', 'afastados'),
                               # R1 of the Coruja on ad45ea0: a relative "que" of another clause opens no cover.
                               ('Os responsáveis alegaram boa-fé, e as multas que foram mantidas somam pouco.',
                                'mantidas'),
                               ('A defesa alegou boa-fé, mas os débitos que foram afastados voltaram.', 'afastados'),
                               ('O MPC opinou que a multa fosse reduzida, mas a sanção foi mantida.', 'mantida'),
                               # The rest of that R1: "e" without comma opening a new predicate.
                               ('Alfredo, Zacarias e Nelson alegaram que a revisão de preços não lhes cabia e foram '
                                'afastados.', 'afastados')):
            with self.subTest(frase=frase):
                self.assertEqual(self.tipos(frase), [('desfecho_sem_sujeito', palavra)])

    def test_com_sujeito_na_oracao_passa(self):
        for frase in ('O relator propõe que os débitos sejam afastados.', 'O voto conclui: as multas foram mantidas.',
                      'Irregularidade mantida pela relatora, segundo o voto.', 'Os relatores propuseram votos; nos votos, '
                      'os débitos são afastados.', 'O que o tribunal concluiu: não há decisão do Pleno; há votos de relator.',
                      'Os afastamentos de servidores constam do processo.',
                      'A defesa pede que os débitos sejam afastados.', 'O MPC opinou que a multa fosse mantida.',
                      'A empresa sustenta que a irregularidade foi sanada.', 'A Secex recomenda que sejam mantidas.',
                      'Os responsáveis alegaram que o dano foi afastado.', 'A defesa requereu que fosse afastada.',
                      'A defesa pede que os débitos sejam revistos e afastados.'):
            with self.subTest(frase=frase):
                self.assertEqual(self.tipos(frase), [])

    def test_so_com_nao_ha(self):
        for decisao in ('ha', 'nao_se_aplica', None):
            self.assertEqual(self.tipos('Os débitos foram afastados.', decisao), [])

    def test_limite_conhecido_da_oracao_com_e(self):
        """Lexical rule: a clause joined by "e" to one with a subject passes (known limit, in the docstring)."""
        self.assertEqual(self.tipos('O relator propõe a multa e os débitos foram afastados.'), [])

    def test_limites_conhecidos_da_voz_ativa_e_do_fato_de_pessoal(self):
        """N2 of the Coruja: the active voice passes. A personnel fact with the same participle is refused: telling it
        from an outcome would take a fragile rule (both in the docstring)."""
        self.assertEqual(self.tipos('O Pleno manteve a multa.'), [])
        self.assertEqual(self.tipos('O servidor foi afastado do cargo.'), [('desfecho_sem_sujeito', 'afastado')])


class VersaoTest(unittest.TestCase):
    def test_so_no_modo_mesa_a_partir_da_1_4_0(self):
        for instrucoes, vale in (({'modo': 'mesa', 'versao': '1.4.0'}, True), ({'modo': 'mesa', 'versao': '1.10.0'}, True),
                                 ({'modo': 'mesa', 'versao': '1.3.0'}, False), ({'modo': 'legado', 'versao': None}, False),
                                 ({'modo': 'mesa', 'versao': 'x'}, False), (None, False)):
            self.assertEqual(instrucoes_mesa.desde(instrucoes, (1, 4, 0)), vale, instrucoes)


if __name__ == '__main__':
    unittest.main()
