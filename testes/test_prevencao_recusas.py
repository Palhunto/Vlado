"""Prevenção das recusas vistas na rodada paga com o Haiku de 18/12/2026 (plano aprovado pelo Maestro).

As recusas novas funcionaram, e o modelo se corrigia, mas cada recusa custa uma chamada no fim da pergunta, a mais cara.
I. O MESA.md 1.7.0 diz ao modelo o que o código já conferia, para ele acertar na primeira entrega. Cada frase nova fica
presa aqui à constante do código que ela anuncia, para as duas não se separarem. Nenhuma conferência muda.
II. Recusas mais instrutivas, sem token na pergunta que não erra: a evidência no primeiro nível da revisão ouve para onde
vai (R2-F), a evidência com outro nome no item ou em correcao é recusada com frase fixa (R1 da Coruja sobre c7e43ab8) e a
referência fora da forma em ler ouve o que é uma referência. Os testes de fluxo delas estão em test_fluxo_codex.
III. Os números de cada achado: os dados da síntese trazem os valores de cada achado sustentado ou parcial como estão
escritos (4a), e a recusa do número fora do achado diz os da mesma espécie que os achados citados trazem (4b). Só moeda,
percentual, data e número com unidade: o número solto pode ser pedaço de CPF, de processo ou de folha. O teste de fluxo dele
roda aqui, no modo mesa da 1.7.0 (o FluxoAutomaticoTest roda no legado).
"""
import json
import re
from types import SimpleNamespace
import unittest

from modo_mesa_fixture import PROJETO, replica_da_1_5_0  # põe scripts/ no caminho
import comum
import conferencia_briefing as cb
import fluxo_codex
from instrucoes_mesa import blocos_mesa
import test_campos_mesa_1_4 as campos  # o módulo, para não rodar os testes dele aqui
import test_fora_do_briefing as fora

MESA = PROJETO / 'prompts' / 'MESA.md'


def blocos(texto=None):
    return blocos_mesa(texto if texto is not None else MESA.read_bytes().decode('utf-8-sig'))


class MesaVersao170Test(unittest.TestCase):
    def setUp(self):
        b = blocos()
        self.revisao, self.geracao = b['formato:revisao'], b['formato:geracao_inicial']

    def test_versao_e_manifesto(self):
        self.assertEqual(comum.VERSAO_MESA, '1.7.0')
        manifesto = json.loads((PROJETO / 'prompts' / 'manifesto_prompts.json').read_text(encoding='utf-8'))
        self.assertEqual((manifesto['mesa']['versao'], manifesto['mesa']['sha256']), ('1.7.0', comum.sha256(MESA)))

    def test_correcao_mostra_os_quatro_suportes_que_o_codigo_aceita(self):
        """R3 da Coruja sobre 1c0b6b4b: o esquema da correção mostrava "suporte":"...", e o modelo punha ali a lista das
        evidências; a recusa da parte A diz os valores, mas só depois de uma chamada perdida."""
        correcao = re.search(r'"correcao":\{[^}]*\}', self.revisao).group(0)
        suporte = re.search(r'"suporte":"([^"]*)"', correcao).group(1)
        self.assertEqual(tuple(suporte.split('|')), fluxo_codex.SUPORTES)
        self.assertIn('correcao.suporte, um desses quatro valores (as evidências não vão ali)', self.revisao)

    def test_revisao_diz_a_regra_do_papel_suporte_e_a_saida(self):
        """A parte E recusa suporte sustentado ou parcial sem evidência de papel suporte (fluxo_codex.sem_papel_suporte);
        a frase diz a regra antes da entrega, com as mesmas saídas da recusa."""
        self.assertEqual(fluxo_codex.SUPORTE_EXIGE_PAPEL_SUPORTE, ('sustentado', 'parcial'))
        self.assertIn('- Suporte sustentado ou parcial exige ao menos uma evidência do achado com papel suporte (veja vinculos '
                      'nos dados).', self.revisao)
        self.assertIn('anexe-o em evidencias_adicionais do item com papel suporte; sem trecho que sustente, use suporte '
                      'nao_sustentado com acao retirar ou pendencia.', self.revisao)

    def test_geracao_explica_os_tres_papeis(self):
        """O erro da parte E nasce na geração: a evidência que sustenta entrava como contexto. A geração mostrava os três papéis
        e só explicava contradicao."""
        papeis = re.search(r'"papel":"([^"]*)"', self.geracao).group(1).split('|')
        self.assertEqual(papeis, ['suporte', 'contradicao', 'contexto'])
        self.assertIn('- papel: suporte é o trecho que sustenta a redação; contradicao, o que a contraria; contexto, o que só '
                      'situa. Todo achado que não é pendencia leva ao menos uma evidência com papel suporte.', self.geracao)

    def test_evidencias_adicionais_no_item_do_achado(self):
        """No primeiro nível da entrega, evidencias_adicionais é recusado como campo não autorizado; dentro de correcao, pela
        recusa da parte C. O esquema passa a mostrar o campo dentro do item."""
        esquema = re.search(r'^\{"texto":"relatório da revisão","revisoes":\[\{.*$', self.revisao, re.M).group(0)
        self.assertTrue(esquema.endswith('"acao":"manter|corrigir|retirar|pendencia","evidencias_adicionais":[]}]}'), esquema)
        self.assertIn('evidencias_adicionais do item do achado (nunca no primeiro nível nem em correcao)', self.revisao)
        self.assertIn('evidencias_adicionais', fluxo_codex.EVIDENCIA_NA_CORRECAO)

    def test_a_replica_da_1_5_0_desfaz_a_1_7_0(self):
        """As rodadas antigas dos testes de fluxo congelam a réplica da 1.5.0 (modo_mesa_fixture): sem as frases da 1.7.0."""
        replica = blocos(replica_da_1_5_0())
        for nome in ('formato:revisao', 'formato:geracao_inicial'):
            for frase in ('evidencias_adicionais":[]', 'um desses quatro valores', 'papel: suporte é',
                          'exige ao menos uma evidência do achado com papel suporte', 'nunca no primeiro nível'):
                self.assertNotIn(frase, replica[nome])
        self.assertIn('"suporte":"...","motivo":"..."}. A redação nova recebe revisão própria, e o suporte anterior',
                      replica['formato:revisao'])



class RecusasSemTokenTest(unittest.TestCase):
    DESTINO = (' Evidência nova vai em evidencias_adicionais, dentro do item de cada achado em revisoes, nunca no primeiro '
               'nível.')

    def test_campo_de_evidencia_e_qualquer_nome_com_evidenc(self):
        for nome in ('evidencias', 'Evidencias', 'EVIDENCIA', 'novas_evidencias', 'evidencia_adicional', 'evidências',
                     'Evidências_novas', 'additional_evidence'):
            self.assertTrue(fluxo_codex.campo_de_evidencia(nome), nome)
        for nome in ('referencia', 'trecho', 'evidente', 3, None):
            self.assertFalse(fluxo_codex.campo_de_evidencia(nome), nome)

    def test_outra_evidencia_so_com_conteudo_e_fora_do_aceito(self):
        self.assertFalse(fluxo_codex.outra_evidencia({'evidencias_adicionais': [{}]}, ('evidencias_adicionais',)))
        self.assertTrue(fluxo_codex.outra_evidencia({'evidencias': [{}]}, ('evidencias_adicionais',)))
        self.assertTrue(fluxo_codex.outra_evidencia({'evidencias_adicionais': [{}]}))  # in correcao, no name is taken
        for vazio in ([], {}, '', None, 0):
            self.assertFalse(fluxo_codex.outra_evidencia({'evidencias': vazio, 'motivo': 'texto'}), vazio)

    def test_destino_so_na_revisao_e_so_com_campo_de_evidencia(self):
        revisao, geracao = {'texto', 'revisoes'}, {'texto', 'achados'}
        recusa = fluxo_codex.campos_nao_autorizados
        self.assertEqual(recusa({'evidencias_adicionais'}, revisao, 'revisao'),
                         'Campos não autorizados na entrega estruturada: evidencias_adicionais.' + self.DESTINO)
        # Out of the review, and without a field of evidence, the sentence is the one before.
        self.assertEqual(recusa({'evidencias_adicionais'}, geracao, 'geracao_inicial'),
                         'Campos não autorizados na entrega estruturada: evidencias_adicionais')
        self.assertEqual(recusa({'outro'}, revisao, 'revisao'), 'Campos não autorizados na entrega estruturada: outro')
        self.assertEqual(recusa({'outro'}, revisao), 'Campos não autorizados na entrega estruturada: outro')
        # A name out of the shape of a field is only counted, and the destination still comes, in fixed words.
        longa = 'Evidencias do modelo ' * 20
        self.assertEqual(recusa({longa}, revisao, 'revisao'), 'Campos não autorizados na entrega estruturada: 1 campo; '
                         'nesta etapa, a entrega leva só revisoes e texto.' + self.DESTINO)
        self.assertEqual(recusa({'evidencias', 'nota'}, revisao, 'revisao'),
                         'Campos não autorizados na entrega estruturada: evidencias, nota.' + self.DESTINO)



def dados_com(*trechos, redacao='Achado sintético sobre o documento.', ids=('A001',)):
    """Achados revisados na versão 1, cada um com as evidências de suporte de ``trechos`` (E001 → R1, ...)."""
    evidencias = [{'id': f'E{i:03}', 'trecho': t, 'localizador': {'tipo': 'linhas', 'descricao': ''}}
                  for i, t in enumerate(trechos, 1)]
    return {'achados': [{'id': a, 'subquestao': '...', 'versoes': [{'versao': 1, 'redacao': redacao,
                                                                   'natureza': 'declaracao_documental', 'limitacoes': '...'}]}
                        for a in ids],
            'evidencias': evidencias,
            'vinculos': [{'achado_id': ids[(i - 1) % len(ids)], 'versao': 1, 'evidencia_id': f'E{i:03}', 'papel': 'suporte'}
                         for i in range(1, len(trechos) + 1)],
            'destinos': []}


class NumerosPorAchadoTest(unittest.TestCase):
    TEXTOS = ['O contrato soma R$ 8.750.000,00 desde 3 de março de 2025.',
              'The contract totals US$ 1,234,567.50 since March 3, 2025.', 'Paid $12.5 million (8.2%) on 8/28/2022.',
              'Foram 3 mil contratos e 45 servidores.', 'CPF 123.456.789-09, processo TC 012.345/2023-1, fls. 312, art. 24.',
              'R$ 8,75 milhões em 2024.']

    def escritos(self, *args, **kwargs):
        return [escrito for _, escrito in cb.citaveis(*args, **kwargs)]

    def test_so_moeda_percentual_data_e_numero_com_unidade_como_escritos_nas_duas_rodadas(self):
        # The value in the other convention comes whole ("US$ 1,234,567.50" in Portuguese, read by the round as
        # "US$ 1,234"; "8/28/2022", not a date there), with the scale word ("$12.5 million"); the same value once
        # ("March 3, 2025", "R$ 8,75 milhões"); never a bare number, a piece of CPF, process, page or article.
        esperado = ['R$ 8.750.000,00', '3 de março de 2025', 'US$ 1,234,567.50', '$12.5 million', '8.2%', '8/28/2022', '3 mil']
        for idioma in (None, 'pt', 'en'):
            self.assertEqual(self.escritos(self.TEXTOS, idioma), esperado, idioma)

    def test_limite_e_especie(self):
        self.assertEqual((cb.CITAVEIS_POR_ACHADO, cb.CITAVEIS_NA_RECUSA), (12, 6))
        self.assertEqual(self.escritos(self.TEXTOS, None, 2), ['R$ 8.750.000,00', '3 de março de 2025'])
        self.assertEqual(self.escritos(self.TEXTOS, None, especie='pct'), ['8.2%'])
        self.assertEqual(self.escritos(self.TEXTOS, None, especie='data'), ['3 de março de 2025', '8/28/2022'])
        self.assertEqual(len(cb.citaveis([f'Pagou R$ {n}.000,00 no lote {n}.' for n in range(1, 30)])), 12)
        self.assertEqual(cb.citaveis(['', None, 'Sem valor algum.']), [])

    def test_copiado_como_escrito_o_valor_passa_na_conferencia(self):
        for idioma in (None, 'en'):
            for texto in self.TEXTOS:
                for escrito in self.escritos([texto], idioma):
                    with self.subTest(idioma=idioma, escrito=escrito):
                        resultado = cb.conferir(f'[A001@v1] O documento registra {escrito}. [fonte:R1]', dados_com(texto),
                                                {'E001': 'R1'}, idioma=idioma)
                        self.assertNotIn('numero_fora_do_achado', [r['tipo'] for r in resultado['recusas']])

    def motivo(self, briefing, data, refs=None, idioma=None):
        recusas = [r for r in cb.conferir(briefing, data, refs or {'E001': 'R1'}, idioma=idioma)['recusas']
                   if r['tipo'] == 'numero_fora_do_achado']
        self.assertEqual(len(recusas), 1, recusas)
        return recusas[0]['motivo']

    def test_recusa_do_numero_diz_os_valores_da_mesma_especie_que_o_achado_traz(self):
        data = dados_com('Valor global: R$ 8.750.000,00. Assinatura em 3 de março de 2025. Reajuste de 4,5%. '
                         'CPF 123.456.789-09.')
        regra = ' Use o valor como o achado o registra; um valor recalculado vem com a conta (operandos = resultado).'
        self.assertEqual(self.motivo('[A001@v1] O contrato vale R$ 9 milhões. [fonte:R1]', data),
                         '"R$ 9 milhões" não está na redação nem nos trechos de A001 v1.' + regra
                         + ' A001 v1 traz: R$ 8.750.000,00.')
        self.assertTrue(self.motivo('[A001@v1] Foi assinado em 4 de março de 2025. [fonte:R1]', data)
                        .endswith(regra + ' A001 v1 traz: 3 de março de 2025.'))
        self.assertTrue(self.motivo('[A001@v1] O reajuste foi de 5%. [fonte:R1]', data).endswith(' A001 v1 traz: 4,5%.'))
        # Of a kind the finding does not have, the sentence as before.
        sem_data = dados_com('Valor global: R$ 8.750.000,00.')
        self.assertTrue(self.motivo('[A001@v1] Foi assinado em 4 de março de 2025. [fonte:R1]', sem_data).endswith(regra))

    def test_dois_achados_trazem_na_ordem_e_ate_seis_valores(self):
        data = dados_com('Contrato de R$ 8.750.000,00.', 'Aditivo de R$ 250.000,00.', ids=('A002', 'A001'))
        refs = {'E001': 'R1', 'E002': 'R2'}
        motivo = self.motivo('[A001@v1] [A002@v1] O total foi de R$ 9 milhões. [fonte:R1] [fonte:R2]', data, refs)
        self.assertTrue(motivo.endswith(' A001 v1, A002 v1 trazem: R$ 250.000,00; R$ 8.750.000,00.'), motivo)
        muitos = dados_com(' '.join(f'Parcela {n}: R$ {n}.000,00.' for n in range(1, 10)))
        motivo = self.motivo('[A001@v1] O total foi de R$ 99 mil. [fonte:R1]', muitos)
        self.assertTrue(motivo.endswith(' A001 v1 traz: R$ 1.000,00; R$ 2.000,00; R$ 3.000,00; R$ 4.000,00; R$ 5.000,00; '
                                        'R$ 6.000,00.'), motivo)

    def test_numeros_por_achado_so_da_versao_atual_sustentada_ou_parcial(self):
        data = {
            'achados': [
                {'id': 'A001', 'versoes': [{'versao': 1, 'redacao': 'O contrato vale R$ 1.000,00.'},
                                           {'versao': 2, 'redacao': 'O contrato vale R$ 8.750.000,00.'}]},
                {'id': 'A002', 'versoes': [{'versao': 1, 'redacao': 'A multa foi de 12% em 2024.'}]},
                {'id': 'A003', 'versoes': [{'versao': 1, 'redacao': 'O processo TC 012.345/2023-1 tramita.'}]},
                {'id': 'A004', 'versoes': [{'versao': 1, 'redacao': 'Pagou $12.5 million.'}]}],
            'evidencias': [{'id': 'E001', 'trecho': 'Assinado em 3 de março de 2025.',
                            'localizador': {'descricao': 'Ata de 5 de maio de 2024, fls. 312'}},
                           {'id': 'E002', 'trecho': 'Valor antigo: R$ 1.000,00.', 'localizador': {}}],
            'vinculos': [{'achado_id': 'A001', 'versao': 2, 'evidencia_id': 'E001', 'papel': 'suporte'},
                         {'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E002', 'papel': 'suporte'}],
            'revisoes_assistidas': [{'achado_id': 'A001', 'versao': 1, 'suporte': 'parcial'},
                                    {'achado_id': 'A001', 'versao': 2, 'suporte': 'sustentado'},
                                    {'achado_id': 'A002', 'versao': 1, 'suporte': 'nao_sustentado'},
                                    {'achado_id': 'A003', 'versao': 1, 'suporte': 'parcial'},
                                    {'achado_id': 'A004', 'versao': 1, 'suporte': 'parcial'}]}
        esperado = {'A001@v2': ['R$ 8.750.000,00', '3 de março de 2025', '5 de maio de 2024'], 'A004@v1': ['$12.5 million']}
        for idioma in (None, 'en'):
            self.assertEqual(fluxo_codex.Fluxo._numeros_por_achado(SimpleNamespace(data=data, idioma=idioma)), esperado)

    def test_so_na_sintese_da_1_7_0_e_a_frase_do_mesa(self):
        self.assertEqual(fluxo_codex.NUMEROS_POR_ACHADO_DESDE, (1, 7, 0))
        sintese = blocos()['formato:sintese']
        self.assertIn('numeros_por_achado, nos dados, traz os de cada achado sustentado ou parcial como estão escritos: '
                      'copie a grafia', sintese)
        self.assertEqual(fluxo_codex.SUPORTE_EXIGE_PAPEL_SUPORTE, ('sustentado', 'parcial'))  # "sustentado ou parcial"


class NumerosNoFluxoTest(unittest.TestCase):
    """4a no fluxo, no modo mesa da 1.7.0: os dados da síntese trazem os valores de cada achado revisado sustentado ou parcial
    como estão escritos; os da revisão não."""
    start, setUp, mesa = campos.CamposDaMesa14Test.start, campos.CamposDaMesa14Test.setUp, True
    tool, wait_stage, end, step, terminal, evidencia = (getattr(campos.CamposDaMesa14Test, n) for n in
                                                        ('tool', 'wait_stage', 'end', 'step', 'terminal', 'evidencia'))

    def pedido(self):
        return [p for m, p in self.manager.rpc.calls if m == 'turn/start'][-1]['input'][0]['text']

    def test_sintese_traz_os_valores_de_cada_achado_como_escritos(self):
        for etapa in ('inventario', 'plano', 'busca'):
            self.step(etapa)
        self.step('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [
            {'subquestao': 'Qual valor a fonte declara?', 'redacao': 'A fonte sintética declara o valor de R$ 123,00.',
             'natureza': 'alegacao_atribuida', 'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_VALOR)]}]})
        self.wait_stage('revisao')
        self.assertNotIn('numeros_por_achado', self.pedido())
        self.tool({'acao': 'ler', 'referencia': self.refs['hit']['referencia']})
        self.step('revisao', {'texto': 'Revisão sintética pela mesma IA.', 'revisoes': [
            {'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'Literal.', 'limitacoes': 'Sintético.', 'acao': 'manter'}]})
        self.wait_stage('sintese')
        self.assertIn('"numeros_por_achado": {"A001@v1": ["R$ 123,00"', self.pedido())
        self.manager.cancelar(self.identifier)
        self.terminal()


if __name__ == '__main__':
    unittest.main()
