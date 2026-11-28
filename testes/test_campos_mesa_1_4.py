"""B1 da Coruja sobre cc01b7a: os campos novos do MESA.md 1.4.0 chegam inteiros ao backend.

- decisao_colegiada (R12) está no primeiro nível da síntese, que é estrito: o modo mesa 1.4.0 o aceita com os três
  valores e recusa outro valor; o legado e a Mesa anterior à 1.4.0 continuam recusando a chave.
- buscas (R1) vai dentro do item de cada revisão com acao=pendencia, que o validador lê campo a campo: a revisão é
  aceita com ele.
- R12: com decisao_colegiada "nao_ha", a conferência do briefing recusa a oração com particípio de desfecho sem
  relator, voto ou propõe (desfecho_sem_sujeito); com "ha", "nao_se_aplica" ou sem o campo, nada muda.
Agente sintético e provedor simulado; sem rede e sem modelo.
"""
import unittest

import test_codex_integracao as fixture
import test_fora_do_briefing as fora
import test_fluxo_codex as fluxo
import conferencia_briefing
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

    def test_revisao_com_buscas_na_pendencia(self):
        for etapa in ('inventario', 'plano', 'busca'):
            self.step(etapa)
        self.step('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [
            {'subquestao': 'Qual valor a fonte declara?', 'redacao': 'A fonte sintética declara valor 123.',
             'natureza': 'alegacao_atribuida', 'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_VALOR)]},
            {'subquestao': 'O que mais a fonte traz?', 'redacao': 'A fonte sintética traz uma marcação de script.',
             'natureza': 'declaracao_documental', 'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_SCRIPT)]}]})
        self.wait_stage('revisao')
        ref = self.refs['hit']['referencia']
        self.tool({'acao': 'ler', 'referencia': ref})
        self.step('revisao', {'texto': 'Revisão sintética pela mesma IA.', 'revisoes': [
            {'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'Literal.', 'limitacoes': 'Sintético.', 'acao': 'manter'},
            {'achado_id': 'A002', 'suporte': 'nao_sustentado', 'motivo': 'Sem suporte.', 'limitacoes': 'Sintético.',
             'acao': 'pendencia', 'buscas': [{'consulta': 'Alfabeto', 'resultados': [
                 {'referencia': ref, 'classe': 'ja_usado'}]}]}]})
        self.wait_stage('sintese')
        texto = f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
        self.step('sintese', {'texto': texto, 'decisao_colegiada': 'nao_se_aplica', 'destinos': [
            {'achado_id': 'A001', 'destino': 'incluido', 'motivo': 'Sustentado e central.'},
            {'achado_id': 'A002', 'destino': 'pendencia', 'motivo': 'Sem suporte.'}]})
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))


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
                               ('A irregularidade foi mantida [A001@v1].', 'mantida')):
            with self.subTest(frase=frase):
                self.assertEqual(self.tipos(frase), [('desfecho_sem_sujeito', palavra)])

    def test_com_sujeito_na_oracao_passa(self):
        for frase in ('O relator propõe que os débitos sejam afastados.', 'O voto conclui: as multas foram mantidas.',
                      'Irregularidade mantida pela relatora, segundo o voto.', 'Os relatores propuseram votos; nos votos, '
                      'os débitos são afastados.', 'O que o tribunal concluiu: não há decisão do Pleno; há votos de relator.',
                      'Os afastamentos de servidores constam do processo.'):
            with self.subTest(frase=frase):
                self.assertEqual(self.tipos(frase), [])

    def test_so_com_nao_ha(self):
        for decisao in ('ha', 'nao_se_aplica', None):
            self.assertEqual(self.tipos('Os débitos foram afastados.', decisao), [])

    def test_limite_conhecido_da_oracao_com_e(self):
        """Lexical rule: a clause joined by "e" to one with a subject passes (known limit, in the docstring)."""
        self.assertEqual(self.tipos('O relator propõe a multa e os débitos foram afastados.'), [])


class VersaoTest(unittest.TestCase):
    def test_so_no_modo_mesa_a_partir_da_1_4_0(self):
        for instrucoes, vale in (({'modo': 'mesa', 'versao': '1.4.0'}, True), ({'modo': 'mesa', 'versao': '1.10.0'}, True),
                                 ({'modo': 'mesa', 'versao': '1.3.0'}, False), ({'modo': 'legado', 'versao': None}, False),
                                 ({'modo': 'mesa', 'versao': 'x'}, False), (None, False)):
            self.assertEqual(instrucoes_mesa.desde(instrucoes, (1, 4, 0)), vale, instrucoes)


if __name__ == '__main__':
    unittest.main()
