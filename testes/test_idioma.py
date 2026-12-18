"""O idioma da resposta: a pergunta em inglês tem a resposta em inglês.

Na rodada paga em inglês de 18/12/2026, de duas perguntas em inglês na mesma Mesa e na mesma versão, uma saiu toda em
português (com o conteúdo certo) e a outra escreveu dólar como «US$». O idioma da pergunta é detectado sem modelo
(idioma.py), gravado na rodada, dito ao modelo em cada etapa quando é inglês e conferido no briefing, com uma recusa no
máximo: a pergunta nunca termina incompleta por causa do idioma.

As perguntas abaixo têm o molde das duas da campanha, com outras palavras; nada da rodada paga. Agente sintético e
provedor simulado; sem rede e sem modelo.
"""
import json
import unittest

import linha_de_base
import test_codex_integracao as fixture
import test_conferencia_briefing as cbt
import test_fluxo_codex as fluxo
import test_fora_do_briefing as fora
import test_recusas_sintese as recusas
from agente_fluxo_fixture import decisao_da_rodada, encerrar_gerenciador
from codex_apuracao import Conversas
from comum import ler_json
import comparador
import conferencia_briefing as cb
import idioma
from modelo_pasta import copiar
from modo_mesa_fixture import ligar_mesa

# The shapes of the campaign's questions in English: an amount in a fiscal year (F1) and the first contract (G1).
PERGUNTA_F1 = 'How much did the synthetic agency spend on the bridge program in fiscal year 2019, according to the audit report?'
PERGUNTA_G1 = 'When was the first contract awarded for the synthetic bridge construction, and to which company?'
PERGUNTA_PT_COM_CITACAO = ('O que o relatório diz sobre "the first contract was awarded to the lowest bidder in the spring" e '
                           'quem assinou?')
# R1 of the Lince on 8f3c7c87: a journalist asking in Portuguese pastes the English passage of a document, often without
# double quotes. The first two are hers; the others have the same shape, with synthetic content.
PERGUNTAS_PT_COM_TRECHO_EM_INGLES = {
    'Explique o trecho: the company shall not be liable for any damages under this agreement': None,
    "O que significa 'material weakness in the internal control over the financial reporting of the company' no "
    'relatorio?': 'pt',
    'O relatório diz que the agency did not document any of the payments that were made to its vendors in the third '
    'quarter of the year. Isso aparece nos contratos?': None,
    'Traduza e resuma: in no event shall the contractor be liable to the agency for any indirect or consequential '
    'damages': None,
    'Quem assinou o memorando que diz the project is behind schedule and the costs have doubled since the contract was '
    'signed?': None,
    'O auditor escreveu: ‘the agency was not able to support the amounts that it reported to the board’. Isso foi '
    'corrigido depois?': 'pt',
}
# N1 of the Lince on a2eefeaf: the request without a function word, only its verb or its noun. Her forms.
PEDIDOS_SEM_PALAVRA_FUNCIONAL = (
    'Resumo: the company shall not be liable for any damages under this agreement',
    'Traduzir: in no event shall the contractor be liable to the agency for any indirect damages',
    'Tradução de: the agency may terminate this agreement at any time for the convenience of the government',
    'Significado de the contractor shall indemnify the agency against all claims that arise from the work',
    'Contexto do trecho the board was not informed of the payments that were made to the vendors',
    'Comente: the auditors could not verify any of the amounts that were reported to the board',
    'Trecho the board approved the contract before the bid was opened, confere?',
    'Achei no anexo: the payments were made before the contract was signed. Procede?',
)
# R1 of the Lince on a2eefeaf: what English writes with a word of the Portuguese list. Her forms, and an address.
INGLES_COM_PALAVRA_DA_LISTA = (
    'What does para. 4 of the agreement say?',
    'Who signed contracts nos. 14 to 22 of the bridge program?',
    'Is the bundling of the two contracts illegal per se under the procurement rules?',
    'Why did the court dismiss the claim of the pro se plaintiff against the agency?',
    'Did the judge raise the question of standing sua sponte?',
    'How much did the agency pay to billing.example.com in 2022?',
    'What does the em dash clause of the contract say about the penalties?',
    'Who sent the e-mail from compras@example.com about the bid?',
)
BRIEFING_PT = ('Resposta sintética.\n[A001@v1] A fonte sintética declara o valor 123, que é o valor registrado no documento '
               'da apuração, segundo o que consta nos autos e sem outra fonte que o contradiga. [fonte:{ref}]\n\n'
               '## Outros achados sustentados\n\n- A002 v1: a fonte sintética traz uma marcação de script, como já foi dito '
               'na revisão. [fonte:{ref}]\n')
BRIEFING_EN = ('Synthetic answer.\n[A001@v1] The synthetic source states the value 123, which is the value that was recorded '
               'in the document of the case, and there is no other source in the record that contradicts it. [fonte:{ref}]\n\n'
               '## Other supported findings\n\n- A002 v1: the synthetic source carries a script mark, as the review of the case '
               'said. [fonte:{ref}]\n')


def raiz_na_mesa(teste):
    """The integration fixture's two cases with the current MESA.md frozen (mode mesa): the language goes only there."""
    def construir(raiz):
        fixture.CodexIntegrationTest.montar(raiz)
        ligar_mesa(raiz)
    temp, teste.root, _ = copiar('IdiomaNaMesa', construir)
    teste.addCleanup(temp.cleanup)
    teste.manager = Conversas(teste.root, fixture.FakeServer)
    teste.addCleanup(encerrar_gerenciador, teste.manager)


class DetectorTest(unittest.TestCase):

    def test_as_duas_perguntas_no_molde_da_campanha_sao_em_ingles(self):
        for pergunta in (PERGUNTA_F1, PERGUNTA_G1):
            self.assertEqual(idioma.da_pergunta(pergunta), 'en', idioma.contagem(pergunta))

    def test_pergunta_em_portugues_com_citacao_em_ingles_entre_aspas_e_em_portugues(self):
        self.assertEqual(idioma.da_pergunta(PERGUNTA_PT_COM_CITACAO), 'pt')
        for aspas in ('“{}”', '«{}»'):
            pergunta = 'O que o relatório diz sobre ' + aspas.format('the first contract was awarded in the spring') + '?'
            self.assertEqual(idioma.da_pergunta(pergunta), 'pt', pergunta)
        # Without the quotes the English words would count: the quote is what keeps it Portuguese.
        self.assertIsNone(idioma.da_pergunta(PERGUNTA_PT_COM_CITACAO.replace('"', '')))

    def test_as_perguntas_em_portugues_da_regua_e_das_fixtures_seguem_em_portugues(self):
        for pergunta in (linha_de_base.PERGUNTA, 'Pergunta técnica sintética.', 'Quem assinou o contrato?'):
            self.assertEqual(idioma.da_pergunta(pergunta), 'pt', pergunta)

    def test_nomes_proprios_em_portugues_nao_puxam_a_pergunta_em_ingles(self):
        pergunta = 'How much did the Secretaria de Obras Públicas e Saneamento do Município de São Sintético spend in 2020?'
        self.assertEqual(idioma.da_pergunta(pergunta), 'en', idioma.contagem(pergunta))

    def test_curta_mista_ou_vazia_fica_sem_idioma_e_nada_muda(self):
        for pergunta in ('Qual o valor do contract signed by the Secretary?', '', '2019?', 'Contrato 12/2021'):
            self.assertIsNone(idioma.da_pergunta(pergunta), pergunta)

    def test_pergunta_em_portugues_com_trecho_em_ingles_sem_aspas_duplas_nunca_e_ingles(self):
        for pergunta, esperado in PERGUNTAS_PT_COM_TRECHO_EM_INGLES.items():
            self.assertEqual(idioma.da_pergunta(pergunta), esperado, (pergunta, idioma.contagem(pergunta)))
            if esperado is None:
                # The passage's words win the count, by far; the Portuguese in sight is what keeps it from English.
                self.assertEqual(idioma.vencedor(idioma.contagem(pergunta), idioma.MINIMO_PERGUNTA), 'en', pergunta)
                self.assertTrue(idioma.portugues_a_vista(pergunta), pergunta)

    def test_pergunta_em_ingles_com_termo_portugues_ou_apostrofo_segue_em_ingles(self):
        # A Portuguese term inside an English question has a name connector or an accent, never Portuguese in sight.
        for pergunta in ('What did the audit find about the licitação for the bridge?',
                         'What is the value of the contrato de gestão signed in 2020?',
                         "What does the report say about the company's 'emergency' contracts?",
                         "Who signed the agency's contract, and when was it approved by the board?",
                         "Did the agencies' auditors flag the 'material weakness' before 2021?"):
            self.assertEqual(idioma.da_pergunta(pergunta), 'en', (pergunta, idioma.contagem(pergunta)))

    def test_pedido_sem_palavra_funcional_tambem_e_portugues_a_vista(self):
        for pergunta in PEDIDOS_SEM_PALAVRA_FUNCIONAL:
            self.assertIsNone(idioma.da_pergunta(pergunta), (pergunta, idioma.contagem(pergunta)))
            self.assertEqual(idioma.vencedor(idioma.contagem(pergunta), idioma.MINIMO_PERGUNTA), 'en', pergunta)

    def test_o_ingles_que_escreve_palavra_da_lista_do_portugues_segue_em_ingles(self):
        # An address, a domain, "para. 4", "nos. 14", the Latin of the law and the "em dash" go out before looking.
        for pergunta in INGLES_COM_PALAVRA_DA_LISTA:
            self.assertEqual(idioma.da_pergunta(pergunta), 'en', (pergunta, idioma.contagem(pergunta)))
            self.assertFalse(idioma.portugues_a_vista(pergunta), pergunta)
        # Only those forms: "para" without the abbreviation's dot, and "se" alone, are still Portuguese in sight.
        for texto in ('the money went para 4 vendors', 'the board asked se the agency paid'):
            self.assertTrue(idioma.portugues_a_vista(texto), texto)

    def test_limites_conhecidos_da_regra_da_duvida(self):
        # A Portuguese function word, outside quotes and names, leaves an English question without language, as before
        # the branch.
        self.assertIsNone(idioma.da_pergunta('What does the word sobre mean in the contract?'))
        # German and Dutch can be read as English ("was", "in" and "an" are in its list).
        self.assertEqual(idioma.da_pergunta('Was steht in dem Vertrag?'), 'en')

    def test_aspas_simples_sao_citacao_e_o_apostrofo_nao(self):
        self.assertEqual(idioma.sem_citacao("Ele disse 'the contract was void' e ‘the bid was late’ ontem.").split(),
                         ['Ele', 'disse', 'e', 'ontem.'])
        for texto in ("the company's report and the agencies' reports", 'the company’s report', "rock 'n roll"):
            self.assertEqual(idioma.sem_citacao(texto), texto)

    def test_texto_so_em_maiusculas_e_lido_em_minusculas(self):
        self.assertEqual(idioma.da_pergunta('WHEN WAS THE FIRST CONTRACT AWARDED?'), 'en')
        self.assertEqual(idioma.da_pergunta('QUEM ASSINOU O CONTRATO DA OBRA?'), 'pt')

    def test_o_registro_so_vale_com_pt_ou_en(self):
        self.assertEqual(idioma.do_registro({'idioma_da_pergunta': 'en'}), 'en')
        self.assertEqual(idioma.do_registro({'idioma_da_pergunta': 'pt'}), 'pt')
        for registro in ({'idioma_da_pergunta': 'fr'}, {'idioma_da_pergunta': None}, {}, None, ['en']):
            self.assertIsNone(idioma.do_registro(registro), registro)


class ConferenciaDaRespostaTest(unittest.TestCase):
    REF = 'a' * 64

    def test_briefing_em_portugues_para_pergunta_em_ingles_e_recusado_com_frase_clara(self):
        resultado = idioma.conferir_resposta(BRIEFING_PT.format(ref=self.REF), 'en')
        self.assertEqual((resultado['encontrado'], resultado['problemas']), ('pt', ['idioma']), resultado['contagem'])
        self.assertEqual(resultado['recusas'], [
            'Idioma da resposta: inglês, o da pergunta, mas o briefing está em português. Reescreva o briefing inteiro em '
            'inglês, inclusive os títulos das seções; os trechos citados entre aspas ficam no idioma do documento.'])

    def test_briefing_no_idioma_pedido_passa(self):
        self.assertEqual(idioma.conferir_resposta(BRIEFING_EN.format(ref=self.REF), 'en')['problemas'], [])
        self.assertEqual(idioma.conferir_resposta(BRIEFING_PT.format(ref=self.REF), 'pt')['problemas'], [])

    def test_vale_nos_dois_sentidos(self):
        resultado = idioma.conferir_resposta(BRIEFING_EN.format(ref=self.REF), 'pt')
        self.assertEqual(resultado['problemas'], ['idioma'])
        self.assertIn('mas o briefing está em inglês', resultado['recusas'][0])

    def test_citacao_longa_em_portugues_entre_aspas_nao_recusa_o_briefing_em_ingles(self):
        citacao = ('"o contrato foi assinado em março, com a empresa que venceu a licitação, e não houve aditivo até o fim da '
                   'obra, segundo o que consta nos autos do processo e na ata da comissão"')
        texto = f'The report says {citacao} and the audit agrees with it. [A001@v1]'
        self.assertEqual(idioma.conferir_resposta(texto, 'en')['problemas'], [])
        citada = f'The report says:\n> {citacao[1:-1]}\nThe audit agrees with it.'
        self.assertEqual(idioma.conferir_resposta(citada, 'en')['problemas'], [])

    def test_trecho_em_ingles_entre_aspas_simples_nao_recusa_o_briefing_em_portugues(self):
        # Part of R3 of the Lince: the passage between single quotes is a quote, as the double-quoted one already was.
        trecho = ('the agency was not able to support any of the amounts that it reported to the board, and the auditors '
                  'could not verify the payments that were made to the vendors in the year')
        for aspas in ("'{}'", '‘{}’'):
            texto = f'O relatório da auditoria afirma que {aspas.format(trecho)}, e o contrato confirma. [A001@v1]'
            resultado = idioma.conferir_resposta(texto, 'pt')
            self.assertEqual(resultado['problemas'], [], resultado['contagem'])

    def test_briefing_curto_demais_nao_decide(self):
        resultado = idioma.conferir_resposta('Os documentos não trazem a data do contrato.', 'en')
        self.assertEqual((resultado['encontrado'], resultado['problemas']), (None, []))

    def test_em_ingles_dolar_e_com_cifrao_e_real_continua_real(self):
        resultado = idioma.conferir_resposta('The agency spent US$ 12.5 million on the bridge. [A001@v1]', 'en')
        self.assertEqual(resultado['problemas'], ['moeda'])
        self.assertEqual(resultado['recusas'], ['Em inglês, escreva dólar com $ (não US$), como em $12.5 million; real '
                                                'continua R$.'])
        for texto in ('The agency spent $12.5 million and R$1,250.00. [A001@v1]',
                      'The memo reads "a obra custou US$ 12,5 milhões" in the original. [A001@v1]'):
            self.assertEqual(idioma.conferir_resposta(texto, 'en')['problemas'], [], texto)
        # In Portuguese, US$ is the Brazilian way and is never refused.
        self.assertEqual(idioma.conferir_resposta('A obra custou US$ 12,5 milhões. [A001@v1]', 'pt')['problemas'], [])

    def test_aviso_ao_jornalista(self):
        resultado = idioma.conferir_resposta('The agency spent US$ 12.5 million. ' + BRIEFING_PT.format(ref=self.REF), 'en')
        self.assertEqual(idioma.aviso(resultado),
                         'A resposta saiu em português, mas a pergunta foi feita em inglês. A resposta em inglês escreve '
                         'dólar como US$. A Mesa pediu a correção uma vez e publicou a resposta assim, para a pergunta não '
                         'ficar sem resposta.')


class IdiomaNoFluxoTest(unittest.TestCase):
    """A pergunta em inglês na Mesa, com o agente sintético: o registro, a linha em cada etapa e a recusa única."""

    start = fixture.CodexIntegrationTest.start
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n) for n in
                                             ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia, ate_a_sintese = fora.ForaDoBriefingTest.evidencia, fora.ForaDoBriefingTest.ate_a_sintese
    pelo_modelo, ctx_atual = recusas.RecusaDaSinteseNoFluxoTest.pelo_modelo, recusas.RecusaDaSinteseNoFluxoTest.ctx_atual
    PERGUNTA = PERGUNTA_G1

    def setUp(self):
        raiz_na_mesa(self)
        self.fx = self
        self.identifier = self.start(pergunta=self.PERGUNTA)
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}

    def entrega(self, texto, *destinos):
        return json.dumps({'texto': texto.format(ref=self.refs['hit']['referencia']), 'destinos': [
            {'achado_id': a, 'destino': d, 'motivo': 'Sintético.'} for a, d in destinos],
            **decisao_da_rodada(self.ctx['meta'].get('instrucoes'))}, ensure_ascii=False)

    def turnos(self):
        return [p['input'][0]['text'] for m, p in self.manager.rpc.calls if m == 'turn/start']

    def avisos(self):
        return [e['dados'].get('mensagem') for e in self.ctx['events'] if e['tipo'] == 'aviso']

    def conferencias(self):
        """The language record of each briefing check of this round (artifacts are named by their content's hash)."""
        return [ler_json(p).get('idioma') for p in (self.ctx['run'] / 'saidas').glob('codex_conferencia_briefing_*.json')]

    def test_o_idioma_fica_na_rodada_e_toda_etapa_diz_ingles(self):
        self.assertEqual(ler_json(self.ctx['run'] / 'registro.json')['idioma_da_pergunta'], 'en')
        self.ate_a_sintese()
        turnos = self.turnos()
        self.assertEqual(len(turnos), 6)  # inventario, plano, busca, geracao_inicial, revisao and sintese
        for turno in turnos:
            self.assertEqual(turno.count(idioma.LINHA_INGLES), 1)
            # Right after the control header, before the stage's format and its data.
            self.assertLess(turno.index(idioma.LINHA_INGLES), turno.index('DADOS das etapas anteriores'))

    def test_briefing_em_portugues_e_recusado_uma_vez_e_o_seguinte_e_publicado_com_aviso(self):
        self.ate_a_sintese()
        destinos = (('A001', 'incluido'), ('A002', 'fora_do_briefing'))
        aceito, mensagem = self.pelo_modelo(self.entrega(BRIEFING_PT, *destinos))
        self.assertFalse(aceito)
        self.assertIn('Idioma da resposta: inglês, o da pergunta, mas o briefing está em português.', mensagem)
        self.assertEqual([c.get('recusado') for c in self.conferencias()], [True])
        self.assertFalse(any('A Mesa pediu a correção' in (a or '') for a in self.avisos()))
        # The same briefing again: published, with the record and the journalist's warning.
        aceito, resposta = self.pelo_modelo(self.entrega(BRIEFING_PT, *destinos))
        self.assertTrue(aceito, resposta)
        registro = next(c for c in self.conferencias() if not c.get('recusado'))
        self.assertEqual((registro['pedido'], registro['encontrado'], registro['problemas'], registro.get('sem_nova_recusa')),
                         ('en', 'pt', ['idioma'], True))
        self.assertEqual(sum('A resposta saiu em português, mas a pergunta foi feita em inglês' in (a or '')
                             for a in self.avisos()), 1)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_briefing_em_ingles_passa_de_primeira_sem_aviso(self):
        self.ate_a_sintese()
        aceito, resposta = self.pelo_modelo(self.entrega(BRIEFING_EN, ('A001', 'incluido'), ('A002', 'fora_do_briefing')))
        self.assertTrue(aceito, resposta)
        self.assertEqual([c['problemas'] for c in self.conferencias()], [[]])
        self.assertFalse(any('A Mesa pediu a correção' in (a or '') for a in self.avisos()))

    def test_na_segunda_tentativa_o_idioma_nao_recusa_e_a_pergunta_nao_morre_por_ele(self):
        self.ate_a_sintese()
        self.end()  # the first attempt ends without a delivery
        self.wait_stage('sintese', attempt=2)
        self.assertEqual(self.turnos()[-1].count(idioma.LINHA_INGLES), 1)
        aceito, resposta = self.pelo_modelo(self.entrega(BRIEFING_PT, ('A001', 'incluido'), ('A002', 'fora_do_briefing')))
        self.assertTrue(aceito, resposta)
        self.assertEqual([c.get('sem_nova_recusa') for c in self.conferencias()], [True])
        self.assertEqual(sum('A Mesa pediu a correção' in (a or '') for a in self.avisos()), 1)

    def test_sem_achado_incluido_a_insuficiencia_em_ingles_vale(self):
        self.ate_a_sintese()
        texto = 'The documents do not support an answer: the evidence is insufficient for the date of the first contract.'
        aceito, resposta = self.pelo_modelo(self.entrega(texto, ('A001', 'pendencia'), ('A002', 'pendencia')))
        self.assertTrue(aceito, resposta)


class NumerosEmInglesTest(unittest.TestCase):
    """O comparador lê o número pela convenção do idioma gravado na rodada: em inglês, vírgula de milhar e ponto decimal;
    em português e sem idioma, como antes."""

    def valores(self, texto, lingua=None):
        return [m['valor'] for m in comparador.marcas(texto, lingua) if m['tipo'] not in comparador.TIPOS_DATA_MARCA]

    def tipos(self, texto, lingua=None):
        return [r['tipo'] for r in cb.conferir(texto, cbt.dados(), cbt.REFS, idioma=lingua)['recusas']]

    def test_os_numeros_pedidos_em_ingles(self):
        self.assertEqual(self.valores('$1,234,567', 'en'), ['1234567'])
        self.assertEqual(self.valores('1,500 km', 'en'), ['1500'])
        self.assertEqual(self.valores('1,840.00', 'en'), ['1840'])
        self.assertEqual(self.valores('$1,050,000,000', 'en'), ['1050000000'])
        marca = comparador.marcas('The agency spent $12.5 million.', 'en')[0]
        self.assertEqual((marca['tipo'], marca['bruto'], marca['valor']), ('valor_monetario', '$12.5', '12.5'))

    def test_sem_idioma_e_em_portugues_como_antes(self):
        for lingua in (None, 'pt'):
            self.assertEqual(self.valores('$1,234,567', lingua), ['1.234'])  # the rest of it is lost
            self.assertEqual(self.valores('1,500 km', lingua), ['1.5'])
            self.assertEqual(self.valores('R$ 1.234.567,89, 1.500 e 12,5', lingua), ['1234567.89', '1500', '12.5'])

    def test_em_ingles_a_forma_que_so_o_portugues_tem_fica_com_a_leitura_dele(self):
        self.assertEqual(self.valores('R$ 1.234.567,89, 1.234.567, 1.234,56 and 12,5', 'en'),
                         ['1234567.89', '1234567', '1234.56', '12.5'])
        self.assertEqual(self.valores('1.500 and 960.25', 'en'), ['1.5', '960.25'])  # one group: the English way

    def test_briefing_em_portugues_contra_achado_em_portugues_fica_igual(self):
        for texto in ('[A002@v1] O contrato vale R$ 8.750.000,00 e o aditivo soma R$ 250.000,00. [fonte:R2]',
                      '[A002@v1] O contrato vale R$ 8,75 milhões, assinado em 3 de março de 2025. [fonte:R2]',
                      '[A002@v1] O contrato vale R$ 9.750.000,00. [fonte:R2]'):
            antes = cb.conferir(texto, cbt.dados(), cbt.REFS)
            self.assertEqual(cb.conferir(texto, cbt.dados(), cbt.REFS, idioma='pt'), antes, texto)
        self.assertEqual(self.tipos('[A002@v1] O contrato vale R$ 9.750.000,00. [fonte:R2]'), ['numero_fora_do_achado'])

    def test_briefing_em_ingles_contra_achado_e_trecho_na_convencao_brasileira(self):
        for texto in ('[A002@v1] The contract is worth R$8,750,000.00 and the amendment R$250,000.00. [fonte:R2]',
                      '[A002@v1] The contract is worth R$8.75 million. [fonte:R2]'):
            self.assertEqual(self.tipos(texto, 'en'), [], texto)
        # Without the round's language the English thousands are misread and refused: the risk this closes.
        self.assertEqual(self.tipos('[A002@v1] The contract is worth R$8,750,000.00. [fonte:R2]'), ['numero_fora_do_achado'])
        # A number the finding does not have is still refused in English.
        self.assertEqual(self.tipos('[A002@v1] The contract is worth R$9,750,000.00. [fonte:R2]', 'en'),
                         ['numero_fora_do_achado'])


class DatasEmInglesTest(unittest.TestCase):
    """As datas pela convenção do idioma gravado na rodada: em inglês, M/D/AAAA, M/D/AA e o mês por extenso, e a data
    ambígua é mês/dia; em português e sem idioma, como antes. As formas são as dos documentos da campanha em inglês: o
    período impresso «8/1/2022-8/28/2022» e cartas datadas M/D/AA."""

    def datas(self, texto, lingua=None):
        return [(m['tipo'], m['normalizado']) for m in comparador.marcas(texto, lingua)
                if m['tipo'] in comparador.TIPOS_DATA_MARCA]

    def tipos(self, texto, redacao, trecho, lingua=None):
        dados = {'achados': [{'id': 'A001', 'subquestao': '...', 'versoes': [
                     {'versao': 1, 'redacao': redacao, 'natureza': 'declaracao_documental', 'limitacoes': '...'}]}],
                 'evidencias': [{'id': 'E001', 'trecho': trecho, 'localizador': {'tipo': 'linhas', 'descricao': ''}}],
                 'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E001', 'papel': 'suporte'}],
                 'destinos': []}
        return [r['tipo'] for r in cb.conferir(texto, dados, {'E001': 'R1'}, idioma=lingua)['recusas']]

    def test_o_periodo_impresso_na_campanha(self):
        self.assertEqual(self.datas('Period: 8/1/2022-8/28/2022', 'en'), [('data', '2022-08-01'), ('data', '2022-08-28')])
        for lingua in (None, 'pt'):  # as before: day first, and the second date does not exist
            self.assertEqual(self.datas('Period: 8/1/2022-8/28/2022', lingua),
                             [('data', '2022-01-08'), ('data_invalida', '8/28/2022')])

    def test_carta_datada_com_dois_algarismos_no_ano(self):
        self.assertEqual(self.datas('Letter dated 8/15/22.', 'en'), [('data', '2022-08-15')])
        self.assertEqual(self.datas('Due 1/5/29.', 'en'), [('data', '2029-01-05')])
        self.assertEqual(self.datas('Memo of 8/2/56.', 'en'), [('data', '1956-08-02')])  # from 30 on, the 1900s
        for lingua in (None, 'pt'):
            self.assertEqual(self.datas('Letter dated 8/15/22.', lingua), [])  # as before: not a date

    def test_mes_por_extenso_e_abreviado(self):
        for texto in ('March 3, 2025', 'Mar. 3, 2025', '3 March 2025', 'March 3rd, 2025', 'the 3rd of March 2025',
                      'MARCH 3, 2025'):
            self.assertEqual(self.datas(texto, 'en'), [('data', '2025-03-03')], texto)
            self.assertEqual(self.datas(texto), [], texto)
        self.assertEqual(self.datas('Sept. 30, 2022 and Sep 30, 2022', 'en'), [('data', '2022-09-30')] * 2)
        self.assertEqual(self.datas('In March 2025 and Mar. 2025.', 'en'), [('data', '2025-03')] * 2)
        # Known limit: the rule is lexical, and a lowercase "may" before a year is read as the month.
        self.assertEqual(self.datas('may 2025', 'en'), [('data', '2025-05')])

    def test_a_ambigua_em_ingles_e_mes_dia(self):
        self.assertEqual(self.datas('03/04/2025', 'en'), [('data', '2025-03-04')])
        for lingua in (None, 'pt'):
            self.assertEqual(self.datas('03/04/2025', lingua), [('data', '2025-04-03')])

    def test_formas_iso_e_portuguesas_continuam_valendo_em_ingles(self):
        for texto, esperada in (('3 de março de 2025', '2025-03-03'), ('2025-03-03', '2025-03-03'),
                                ('3.4.2025', '2025-04-03'), ('março de 2025', '2025-03'), ('em 03/2025', '2025-03')):
            self.assertEqual(self.datas(texto, 'en'), [('data', esperada)], texto)
            self.assertEqual(self.datas(texto, 'en'), self.datas(texto), texto)
        self.assertEqual(self.datas('Ofício 12/2021', 'en'), [])  # an act's number, not a date

    def test_briefing_em_ingles_contra_as_datas_da_campanha(self):
        periodo = ('The inspection period was 8/1/2022-8/28/2022.', 'Inspection period: 8/1/2022-8/28/2022')
        texto = '[A001@v1] The inspection ran from August 1, 2022 to August 28, 2022. [fonte:R1]'
        self.assertEqual(self.tipos(texto, *periodo, 'en'), [])
        self.assertEqual(self.tipos(texto, *periodo), ['numero_fora_do_achado'])  # before: "28" read as a loose number
        carta = ('The letter is dated 8/15/22.', 'Dated 8/15/22')
        self.assertEqual(self.tipos('[A001@v1] The letter is dated August 15, 2022. [fonte:R1]', *carta, 'en'), [])
        self.assertEqual(self.tipos('[A001@v1] The letter is dated August 15, 2022. [fonte:R1]', *carta),
                         ['numero_fora_do_achado'])
        # A date the finding does not have is still refused in English.
        self.assertEqual(self.tipos('[A001@v1] The letter is dated August 16, 2022. [fonte:R1]', *carta, 'en'),
                         ['numero_fora_do_achado'])


class PerguntaEmPortuguesTest(unittest.TestCase):
    """A pergunta em português segue como antes: nenhuma linha a mais nos turnos."""

    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        raiz_na_mesa(self)
        self.identifier = self.start()

    def test_nada_muda(self):
        ctx = self.manager.contexts[self.identifier]
        self.assertEqual(ctx['meta']['instrucoes']['modo'], 'mesa')
        self.assertEqual(ler_json(ctx['run'] / 'registro.json')['idioma_da_pergunta'], 'pt')
        turnos = [p['input'][0]['text'] for m, p in self.manager.rpc.calls if m == 'turn/start']
        self.assertTrue(turnos)
        self.assertFalse(any('Idioma da resposta' in t for t in turnos))


class PerguntaEmPortuguesComTrechoEmInglesTest(unittest.TestCase):
    """R1 da Lince: a pergunta em português com um trecho em inglês sem aspas fica sem idioma, como antes do ramo do
    idioma, e nenhum turno pede a resposta em inglês."""

    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        raiz_na_mesa(self)
        self.identifier = self.start(pergunta=next(iter(PERGUNTAS_PT_COM_TRECHO_EM_INGLES)))

    def test_sem_idioma_e_sem_a_linha_do_ingles(self):
        ctx = self.manager.contexts[self.identifier]
        self.assertIsNone(ler_json(ctx['run'] / 'registro.json')['idioma_da_pergunta'])
        turnos = [p['input'][0]['text'] for m, p in self.manager.rpc.calls if m == 'turn/start']
        self.assertTrue(turnos)
        self.assertFalse(any('Idioma da resposta' in t for t in turnos))


if __name__ == '__main__':
    unittest.main()
