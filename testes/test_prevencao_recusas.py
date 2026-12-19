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
IV. A pendência classifica os resultados das buscas pelo n que cada resultado de buscar traz (B1), e a recusa diz
os números; o n é a posição que a conferência lê dos registros da rodada.
V. Recusas da síntese mais instrutivas, sem token: a do número sem marca diz qual achado incluído traz o valor (A),
a do quantificador forte mostra a redação do achado (Q2); e uma frase do MESA.md diz quando ele entra (Q1).
R1 e R2 da Agulha sobre I a III: os números de cada achado e as recusas A e 4b separam os valores pelo papel do trecho; a
geração diz a saída honesta, e o mesmo trecho como contexto e como suporte do mesmo achado é recusado (os testes de fluxo
dessa recusa estão em test_fluxo_codex).
"""
import json
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest import mock

from modo_mesa_fixture import PROJETO, replica_da_1_5_0  # põe scripts/ no caminho
import codex_apuracao
import comum
import conferencia_briefing as cb
import fluxo_codex
from instrucoes_mesa import blocos_mesa
import test_campos_mesa_1_4 as campos  # o módulo, para não rodar os testes dele aqui
import test_fora_do_briefing as fora

MESA = PROJETO / 'prompts' / 'MESA.md'
# R1 da Lince: o briefing hostil, em segundos de processo (ela mediu 0,8 s com o índice e 9 a 10 s sem ele).
LIMITE_HOSTIL = 4
# R2 da Tranca: o briefing hostil COM marca, 10 mil caracteres, em segundos de processo (2,1 s com a memória da leitura).
LIMITE_HOSTIL_COM_MARCA = 6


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
        self.assertIn('anexe-o em evidencias_adicionais do item com papel suporte; se está como contexto, ele (ou quase todo '
                      'ele) não vale de novo como suporte: anexe só a frase que sustenta ou, se ela é esse mesmo trecho, um '
                      'trecho maior que a traga junto do que vem com ela; sem trecho que sustente, use suporte nao_sustentado '
                      'com acao retirar ou pendencia.', self.revisao)

    def test_revisao_so_manda_anexar_o_trecho_de_contradicao(self):
        """R1 da Tranca: a regra mandava anexar com papel suporte o trecho que estava como contexto ou contradição, e o
        código recusa o de contexto (mesmo_trecho_como_contexto). «Anexe-o» fica só para a contradição; do de contexto, a
        saída que a recusa diz (FRASE_QUE_SUSTENTA): a frase que sustenta ou um trecho maior que a traga."""
        self.assertNotIn('está como contexto ou contradicao, anexe-o', self.revisao)
        self.assertIn('Se o trecho que sustenta a redação está como contradicao, anexe-o em evidencias_adicionais', self.revisao)
        self.assertIn('um trecho maior que a traga junto do que vem com ela', fluxo_codex.FRASE_QUE_SUSTENTA)
        self.assertIn('se ela é esse mesmo trecho, um trecho maior que a traga junto do que vem com ela', self.revisao)
        self.assertGreaterEqual(fluxo_codex.QUASE_TODO_O_CONTEXTO, 50)  # «quase todo ele»

    def test_geracao_explica_os_tres_papeis(self):
        """O erro da parte E nasce na geração: a evidência que sustenta entrava como contexto. A geração mostrava os três papéis
        e só explicava contradicao."""
        papeis = re.search(r'"papel":"([^"]*)"', self.geracao).group(1).split('|')
        self.assertEqual(papeis, ['suporte', 'contradicao', 'contexto'])
        self.assertIn('- papel: suporte é o trecho que sustenta a redação; contradicao, o que a contraria; contexto, o que só '
                      'situa. Todo achado que não é pendencia leva ao menos uma evidência com papel suporte.', self.geracao)

    def test_geracao_diz_a_saida_honesta(self):
        """R2 da Agulha: a frase dos papéis não dizia o que fazer sem trecho que sustente a redação, e o modelo anexava de novo,
        como suporte, o trecho que só situa (fluxo_codex.mesmo_trecho_como_contexto passa a recusar)."""
        self.assertIn('Todo achado que não é pendencia leva ao menos uma evidência com papel suporte. Se nenhum trecho sustenta '
                      'a redação, a natureza é pendencia; não marque como suporte o trecho que só situa.', self.geracao)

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
                          'exige ao menos uma evidência do achado com papel suporte', 'nunca no primeiro nível',
                          'Se nenhum trecho sustenta a redação'):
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



def dados_com(*trechos, redacao='Achado sintético sobre o documento.', ids=('A001',), papeis=None):
    """Achados revisados na versão 1, cada um com as evidências de ``trechos`` (E001 → R1, ...), de papel suporte ou, com
    ``papeis``, do papel de cada uma, na mesma ordem."""
    papeis = papeis or ('suporte',) * len(trechos)
    evidencias = [{'id': f'E{i:03}', 'trecho': t, 'localizador': {'tipo': 'linhas', 'descricao': ''}}
                  for i, t in enumerate(trechos, 1)]
    return {'achados': [{'id': a, 'subquestao': '...', 'versoes': [{'versao': 1, 'redacao': redacao,
                                                                   'natureza': 'declaracao_documental', 'limitacoes': '...'}]}
                        for a in ids],
            'evidencias': evidencias,
            'vinculos': [{'achado_id': ids[(i - 1) % len(ids)], 'versao': 1, 'evidencia_id': f'E{i:03}', 'papel': papeis[i - 1]}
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

    def test_valor_citavel_tem_teto_de_tamanho(self):
        """N1 da Tranca na prevenção: «R$» seguido de 5 mil algarismos saía inteiro (5.006 caracteres) nos dados da síntese e
        na recusa. O valor acima de CARACTERES_POR_VALOR não é oferecido (nem cortado), e não toma a vaga dos outros."""
        longo = 'R$ ' + '9' * 5000 + ',00'
        texto = f'O contrato soma {longo}; o aditivo, R$ 8,75 milhões em 12 de setembro de 2025.'
        self.assertEqual(self.escritos([texto]), ['R$ 8,75 milhões', '12 de setembro de 2025'])
        self.assertEqual(self.escritos([texto] * 2, limite=1), ['R$ 8,75 milhões'])
        no_teto = 'R$ ' + '1' * (cb.CARACTERES_POR_VALOR - 6) + ',00'
        self.assertEqual(len(no_teto), cb.CARACTERES_POR_VALOR)
        self.assertEqual(self.escritos([f'Pagou {no_teto}.', f'Pagou {no_teto[:-3]}1,00.']), [no_teto])
        self.assertEqual(self.escritos(['Pagou US$ 1,234,567,890.50 million.'], 'en'), ['US$ 1,234,567,890.50 million'])
        # Na recusa 4b: o valor longo do achado não vai no motivo.
        data = {'achados': [{'id': 'A001', 'subquestao': '...', 'versoes': [{'versao': 1, 'natureza': 'declaracao_documental',
                 'limitacoes': '...', 'redacao': texto}]}],
                'evidencias': [], 'vinculos': [], 'destinos': [{'achado_id': 'A001', 'versao': 1, 'destino': 'incluido', 'motivo': '...'}]}
        motivo, = [r['motivo'] for r in cb.conferir('O contrato soma R$ 3,00 [A001@v1].', data, {})['recusas']
                   if r['tipo'] == 'numero_fora_do_achado']
        self.assertTrue(motivo.endswith(' A001 v1 traz: R$ 8,75 milhões.'), motivo)
        self.assertLess(len(motivo), 400)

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
        esperado = {'A001@v2': {'do_achado': ['R$ 8.750.000,00', '3 de março de 2025', '5 de maio de 2024']},
                    'A004@v1': {'do_achado': ['$12.5 million']}}
        for idioma in (None, 'en'):
            self.assertEqual(fluxo_codex.Fluxo._numeros_por_achado(SimpleNamespace(data=data, idioma=idioma)), esperado)

    def test_numeros_por_achado_separados_pelo_papel(self):
        """R1 da Agulha: a lista de cada achado juntava, sem dizer o papel, os valores da redação, do suporte, da contradição e
        do contexto, e o MESA.md mandava copiar a grafia. Os do achado (redação e suporte) vêm em do_achado; os de um trecho de
        contradição ou de contexto, marcados como tais, porque a conferência os aceita na frase que diz de quem são. O valor
        repetido fica no primeiro grupo; até CITAVEIS_POR_ACHADO no todo, os do achado primeiro."""
        revisado = [{'achado_id': 'A001', 'versao': 1, 'suporte': 'parcial'}]
        data = dados_com('Valor global: R$ 8.750.000,00.', 'A planilha registra R$ 5.000.000,00 e R$ 8.750.000,00.',
                         'O orçamento do ano foi de R$ 1.200.000,00.', redacao='O contrato vale R$ 8.750.000,00.',
                         papeis=('suporte', 'contradicao', 'contexto'))
        data['revisoes_assistidas'] = revisado
        self.assertEqual(fluxo_codex.Fluxo._numeros_por_achado(SimpleNamespace(data=data, idioma=None)),
                         {'A001@v1': {'do_achado': ['R$ 8.750.000,00'], 'em_contradicao': ['R$ 5.000.000,00'],
                                      'em_contexto': ['R$ 1.200.000,00']}})
        cheio = dados_com(' '.join(f'Parcela {n}: R$ {n}.000,00.' for n in range(1, 12)),
                          'Glosas de R$ 20.000,00, de R$ 21.000,00 e de R$ 22.000,00.', papeis=('suporte', 'contradicao'))
        cheio['revisoes_assistidas'] = revisado
        valores = fluxo_codex.Fluxo._numeros_por_achado(SimpleNamespace(data=cheio, idioma=None))['A001@v1']
        self.assertEqual((len(valores['do_achado']), valores['em_contradicao']), (11, ['R$ 20.000,00']))
        self.assertEqual(set(fluxo_codex.GRUPO_DO_PAPEL), {'suporte', 'contradicao', 'contexto'})

    def test_recusa_do_numero_separa_os_valores_pelo_papel(self):
        """R1 da Agulha: a recusa juntava os valores dos trechos de contradição e de contexto aos do achado, sob «traz», e
        mandava usar o valor como o achado o registra. Vêm à parte, como não sendo do achado; até seis no todo, os do
        achado primeiro. A conferência aceita o valor de um trecho de contradição: a frase que diz de quem é passa."""
        data = dados_com('Valor global: R$ 8.750.000,00.', 'A planilha registra R$ 5.000.000,00 e R$ 8.750.000,00.',
                         'O orçamento do ano foi de R$ 1.200.000,00.', papeis=('suporte', 'contradicao', 'contexto'))
        refs = {'E001': 'R1', 'E002': 'R2', 'E003': 'R3'}
        regra = ' Use o valor como o achado o registra; um valor recalculado vem com a conta (operandos = resultado).'
        self.assertEqual(self.motivo('[A001@v1] O contrato vale R$ 9 milhões. [fonte:R1]', data, refs),
                         '"R$ 9 milhões" não está na redação nem nos trechos de A001 v1.' + regra
                         + ' A001 v1 traz: R$ 8.750.000,00. Em trecho de contradição (não é o valor do achado): '
                           'R$ 5.000.000,00. Em trecho de contexto (não é o valor do achado): R$ 1.200.000,00.')
        resultado = cb.conferir('[A001@v1] A planilha, que contraria o contrato, registra R$ 5.000.000,00. [fonte:R2]',
                                data, refs)
        self.assertNotIn('numero_fora_do_achado', [r['tipo'] for r in resultado['recusas']])
        muitos = dados_com(' '.join(f'Parcela {n}: R$ {n}.000,00.' for n in range(1, 6)),
                           'Glosas de R$ 6.000,00 e de R$ 7.000,00.', papeis=('suporte', 'contradicao'))
        motivo = self.motivo('[A001@v1] O total foi de R$ 99 mil. [fonte:R1]', muitos)
        self.assertTrue(motivo.endswith(' A001 v1 traz: R$ 1.000,00; R$ 2.000,00; R$ 3.000,00; R$ 4.000,00; R$ 5.000,00. '
                                        'Em trecho de contradição (não é o valor do achado): R$ 6.000,00.'), motivo)
        # Of two findings, "dos achados".
        dois = dados_com('Contrato de R$ 8.750.000,00.', 'A planilha registra R$ 5.000.000,00.', ids=('A001', 'A002'),
                         papeis=('suporte', 'contradicao'))
        motivo = self.motivo('[A001@v1] [A002@v1] O total foi de R$ 9 milhões. [fonte:R1] [fonte:R2]', dois,
                             {'E001': 'R1', 'E002': 'R2'})
        self.assertTrue(motivo.endswith(' A001 v1, A002 v1 trazem: R$ 8.750.000,00. Em trecho de contradição (não é o valor '
                                        'dos achados): R$ 5.000.000,00.'), motivo)

    def test_so_na_sintese_da_1_7_0_e_a_frase_do_mesa(self):
        self.assertEqual(fluxo_codex.NUMEROS_POR_ACHADO_DESDE, (1, 7, 0))
        sintese = blocos()['formato:sintese']
        self.assertIn('numeros_por_achado, nos dados, traz os de cada achado sustentado ou parcial como estão escritos: '
                      'copie a grafia', sintese)
        # R1 da Agulha: os grupos que não são o valor do achado, pelos nomes que o código dá.
        self.assertIn('copie a grafia; os de em_contradicao e em_contexto são de trechos que contrariam o achado ou só o '
                      'situam, não o valor dele, e a frase que os usa diz de quem são)', sintese)
        self.assertEqual((fluxo_codex.GRUPO_DO_PAPEL['contradicao'], fluxo_codex.GRUPO_DO_PAPEL['contexto']),
                         ('em_contradicao', 'em_contexto'))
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
        self.assertIn('"numeros_por_achado": {"A001@v1": {"do_achado": ["R$ 123,00"', self.pedido())
        self.manager.cancelar(self.identifier)
        self.terminal()


class BuscasPorNumeroTest(unittest.TestCase):
    """IV (B1): a pendência classifica os resultados das buscas pelo n que a busca deu a cada um, de 1 a 20. Com a
    referência, a recusa listava as de 64 caracteres que faltavam e as que sobravam, e o modelo reescrevia a revisão inteira."""
    REGISTRO = {'q': [f'{n:064x}' for n in range(1, 25)]}  # mais resultados que os 20 classificados

    def conferir(self, resultados, lidas=None, usadas=frozenset(), por_numero=True):
        fluxo_codex.conferir_buscas_da_pendencia('A004', [{'consulta': 'q', 'resultados': resultados}], self.REGISTRO,
                                                 {} if lidas is None else lidas, usadas, por_numero=por_numero)

    def recusa(self, resultados, **kw):
        with self.assertRaises(ValueError) as recusa:
            self.conferir(resultados, **kw)
        return str(recusa.exception)

    def classes(self, numeros, classe='irrelevante', outras=None):
        return [{'n': n, 'classe': (outras or {}).get(n, classe)} for n in numeros]

    def test_classifica_os_20_primeiros_por_numero_ou_pela_referencia(self):
        self.assertEqual(fluxo_codex.BUSCAS_POR_NUMERO_DESDE, (1, 7, 0))
        self.conferir(self.classes(range(1, 21)))
        refs = self.REGISTRO['q']
        self.conferir([{'referencia': refs[n - 1], 'classe': 'irrelevante'} if n % 2 else {'n': n, 'classe': 'irrelevante'}
                       for n in range(20, 0, -1)])

    def test_a_recusa_diz_so_os_numeros(self):
        motivo = self.recusa(self.classes([n for n in range(1, 23) if n not in (3, 7, 12)]))
        self.assertEqual(motivo, 'A004 (acao=pendencia): a consulta "q" devolveu 24 resultados; classifique os 20 '
                                 'primeiros, um item para cada n de 1 a 20, e só eles. Faltam os números 3, 7 e 12. Retire os '
                                 'números 21 e 22, que passam dos 20 primeiros.')
        self.assertNotRegex(motivo, '[0-9a-f]{64}')
        self.assertTrue(self.recusa(self.classes([n for n in range(1, 21) if n != 5])).endswith('. Falta o número 5.'))
        self.assertTrue(self.recusa(self.classes(range(1, 22))).endswith('. Retire o número 21, que passa dos 20 primeiros.'))
        fora = self.classes((0, -1, 25)) + [{'referencia': 'f' * 64, 'classe': 'irrelevante'}]
        self.assertTrue(self.recusa(self.classes(range(1, 21)) + fora).endswith(
            '. Retire 4 item(ns) com n ou referência que ela não devolveu.'))
        # All wrong at once, the refusal stays short (with references it listed each one of 64 characters).
        self.assertLess(len(self.recusa(self.classes(range(5, 25)))), 300)
        # R2 da Lince: com 1.000 resultados classificados, a lista dizia os 980 números a mais (5.004 caracteres).
        self.assertEqual(fluxo_codex.NUMEROS_NA_RECUSA, 20)
        mil = {'q': [f'{n:064x}' for n in range(1, 1001)]}
        with self.assertRaises(ValueError) as recusa:
            fluxo_codex.conferir_buscas_da_pendencia('A004', [{'consulta': 'q', 'resultados': self.classes(range(1, 1001))}],
                                                     mil, {}, por_numero=True)
        motivo = str(recusa.exception)
        self.assertTrue(motivo.endswith('. Retire os números ' + ', '.join(map(str, range(21, 41))) + ' e mais 960, que '
                                        'passam dos 20 primeiros.'), motivo)
        self.assertLess(len(motivo), 400)
        # One result, or none.
        um, nenhum = {'q': ['a' * 64]}, {'q': []}
        for registro, resultados, motivo in (
                (um, [], 'devolveu 1 resultado; classifique-o com n 1, e só ele. Falta o número 1.'),
                (um, self.classes((1, 2)), 'devolveu 1 resultado; classifique-o com n 1, e só ele. Retire 1 item(ns) com n ou '
                                           'referência que ela não devolveu.'),
                (nenhum, self.classes([1]), 'não devolveu resultado nesta rodada: deixe resultados vazio para ela.')):
            with self.subTest(motivo=motivo), self.assertRaises(ValueError) as recusa:
                fluxo_codex.conferir_buscas_da_pendencia('A004', [{'consulta': 'q', 'resultados': resultados}], registro, {},
                                                         por_numero=True)
            self.assertEqual(str(recusa.exception), 'A004 (acao=pendencia): a consulta "q" ' + motivo)
        fluxo_codex.conferir_buscas_da_pendencia('A004', [{'consulta': 'q', 'resultados': []}], nenhum, {}, por_numero=True)

    def test_numero_repetido_e_forma_errada(self):
        refs = self.REGISTRO['q']
        self.assertTrue(self.recusa(self.classes((1, 1))).endswith('classifica o número 1 duas vezes.'))
        self.assertTrue(self.recusa(self.classes([2]) + [{'referencia': refs[1], 'classe': 'irrelevante'}]).endswith(
            'classifica o número 2 duas vezes.'))
        forma = 'A004 (acao=pendencia): cada resultado é {"n": 1, "classe": "relevante|irrelevante|ja_usado"}.'
        for item in ({'n': True, 'classe': 'irrelevante'}, {'n': 1.0, 'classe': 'irrelevante'}, {'n': '1', 'classe': 'irrelevante'},
                     {'n': 1, 'referencia': refs[0], 'classe': 'irrelevante'}, {'n': 1, 'classe': 'talvez'},
                     {'referencia': ['x'], 'classe': 'irrelevante'}, 'n=1'):
            with self.subTest(item=item):
                self.assertEqual(self.recusa([item]), forma)

    def test_leitura_e_ja_usado_dizem_os_numeros(self):
        refs = self.REGISTRO['q']
        resultados = self.classes(range(1, 21), outras={2: 'ja_usado', 5: 'ja_usado'})
        self.assertIn('que o use: os números 2 e 5. Leia (acao=ler)', self.recusa(resultados))
        self.conferir(resultados, lidas={refs[1]: {}}, usadas={refs[4]})
        resultados = self.classes(range(1, 21), outras={4: 'relevante'})
        self.assertIn('sem leitura nesta rodada (o número 4): leia (acao=ler)', self.recusa(resultados))
        self.conferir(resultados, lidas={refs[3]: {}})

    def test_rodada_de_antes_da_1_7_0_segue_com_a_referencia(self):
        refs = self.REGISTRO['q']
        self.assertEqual(self.recusa(self.classes([1]), por_numero=False),
                         'A004 (acao=pendencia): cada resultado é {"referencia": "...", "classe": "relevante|irrelevante|ja_usado"}.')
        motivo = self.recusa([{'referencia': r, 'classe': 'irrelevante'} for r in refs[1:20]], por_numero=False)
        self.assertIn('classifique os 20 primeiros, na ordem devolvida, e só eles. Faltam: ' + refs[0] + '.', motivo)

    def test_frase_do_mesa(self):
        revisao = blocos()['formato:revisao']
        self.assertIn('"resultados":[{"n":1,"classe":"relevante|irrelevante|ja_usado"}]}], com um item para cada um dos '
                      f'{fluxo_codex.RESULTADOS_POR_CONSULTA} primeiros resultados', revisao)
        self.assertIn('sem copiar a referência', revisao)
        self.assertNotIn('"referencia":"...","classe"', revisao)


class BuscasNumeradasNoFluxoTest(unittest.TestCase):
    """IV no fluxo, no modo mesa da 1.7.0: o n de cada resultado é a posição que a conferência lê dos registros
    (fluxo_codex.buscas_da_rodada), também com a consulta repetida, depois de retomar e com a busca que o registro corta."""
    start, setUp, mesa = campos.CamposDaMesa14Test.start, campos.CamposDaMesa14Test.setUp, True
    tool, wait_stage, end, step, terminal, evidencia, ate_a_revisao, revisao, guardar_revisao = (
        getattr(campos.CamposDaMesa14Test, n) for n in ('tool', 'wait_stage', 'end', 'step', 'terminal', 'evidencia',
                                                         'ate_a_revisao', 'revisao', 'guardar_revisao'))

    def buscar(self, consulta, *nativas, **extra):
        resultado = {'resultados': [{'referencia': n, 'trecho': f'Trecho sintético {n}.'} for n in nativas]}
        with mock.patch.object(codex_apuracao, 'pesquisar', lambda *a, **k: json.loads(json.dumps(resultado))):
            return self.tool({'acao': 'buscar', 'consulta': consulta, **extra})['resultados']

    def test_o_n_de_cada_resultado_e_a_posicao_que_a_conferencia_le(self):
        self.ate_a_revisao()
        chamadas = [('q', 'a', 'b', 'c'), ('q', 'c', 'd'), ('outra', 'b', 'e'), None, ('q', 'e', 'a'), ('q', 'f')]
        vistos = []
        for chamada in chamadas:
            if chamada is None:
                self.ctx.pop('ordem_das_buscas')  # a resumption reads the order from the round's records
                continue
            if chamada == ('q', 'f'):  # first the same query with arguments the record truncates: not in the order
                longa = self.buscar('q', 'f', documentos=['D' * 40] * 300)
                self.assertEqual([h.get('n') for h in longa], [None])
            vistos += [(chamada[0], h) for h in self.buscar(*chamada)]
        # A record write that fails with the file already on disk: the next search reads the order from the records again
        # (with the order kept, h would take the 7 that g has there).
        escrever = codex_apuracao.escrever_json

        def escreve_e_falha(caminho, *args, **kwargs):
            escrever(caminho, *args, **kwargs)
            if Path(caminho).name.startswith('codex_ferramenta_'):
                raise OSError('falha sintética depois de gravar')
        with mock.patch.object(codex_apuracao, 'escrever_json', escreve_e_falha), self.assertRaises(Exception):
            self.buscar('q', 'g')
        vistos += [('q', h) for h in self.buscar('q', 'h')]
        self.assertEqual([h['n'] for _, h in vistos], [1, 2, 3, 3, 4, 1, 2, 5, 1, 6, 8])
        registro = fluxo_codex.buscas_da_rodada(self.ctx['run'])
        for consulta, hit in vistos:
            self.assertEqual(registro[consulta].index(hit['referencia']) + 1, hit['n'], consulta)
        # The pendencia classifies them by n, and the refusal says the numbers.
        busca = lambda numeros: {'buscas': [{'consulta': 'q', 'resultados': [{'n': n, 'classe': 'irrelevante'} for n in numeros]}]}
        with self.assertRaisesRegex(ValueError, 'devolveu 8 resultados; classifique os 8, um item para cada n de 1 a 8, e só '
                                                'eles. Falta o número 4.$'):
            self.guardar_revisao(self.revisao(**busca((1, 2, 3, 5, 6, 7, 8))))
        self.guardar_revisao(self.revisao(**busca(range(1, 9))))
        self.manager.cancelar(self.identifier)
        self.terminal()


class BuscasSemNumeroNoLegadoTest(BuscasNumeradasNoFluxoTest):
    """Uma rodada congelada antes da 1.7.0 (aqui, a legada) vê os resultados de buscar como sempre."""
    mesa = False
    test_o_n_de_cada_resultado_e_a_posicao_que_a_conferencia_le = None

    def test_resultados_sem_n(self):
        self.assertEqual([sorted(h) for h in self.buscar('q', 'a', 'b')],
                         [['referencia', 'referencia_sqlite', 'rodada', 'trecho']] * 2)
        self.manager.cancelar(self.identifier)
        self.terminal()


class RecusasDaSinteseTest(unittest.TestCase):
    """V: a recusa do número sem marca de achado diz qual achado incluído traz o valor, ou que nenhum traz (A); a do
    quantificador forte mostra a redação do achado citado (Q2); o MESA.md diz quando o quantificador forte entra (Q1).
    Eram, depois do número fora do achado, as recusas mais comuns da síntese na rodada paga."""
    REFS = {'E001': 'R1', 'E002': 'R2', 'E003': 'R3'}
    REDACOES = {'A001': 'O contrato soma R$ 8.750.000,00.',
                'A002': 'O aditivo soma R$ 250.000,00 e foi parcialmente pago.',
                'A003': 'Três de cinco contratos tiveram aditivo.'}
    TRECHOS = {'A001': 'Valor global: R$ 8.750.000,00.', 'A002': 'Aditivo de R$ 250.000,00 sobre o contrato de R$ 8.750.000,00.',
               'A003': 'Os contratos 1, 2 e 4 tiveram aditivo; o 3 e o 5 não.'}

    def dados(self, incluidos=('A001', 'A002', 'A003'), redacoes=None):
        redacoes = {**self.REDACOES, **(redacoes or {})}
        ids = sorted(redacoes)
        return {'achados': [{'id': a, 'subquestao': '...', 'versoes': [{'versao': 1, 'redacao': redacoes[a],
                                                                         'natureza': 'declaracao_documental', 'limitacoes': '...'}]}
                            for a in ids],
                'evidencias': [{'id': f'E00{i}', 'trecho': self.TRECHOS[a], 'localizador': {'tipo': 'linhas', 'descricao': ''}}
                               for i, a in enumerate(ids, 1)],
                'vinculos': [{'achado_id': a, 'versao': 1, 'evidencia_id': f'E00{i}', 'papel': 'suporte'}
                             for i, a in enumerate(ids, 1)],
                'destinos': [{'achado_id': a, 'versao': 1, 'destino': 'incluido' if a in incluidos else 'pendencia',
                              'motivo': '...'} for a in ids]}

    def motivos(self, briefing, data, tipo):
        return [r['motivo'] for r in cb.conferir(briefing, data, self.REFS)['recusas'] if r['tipo'] == tipo]

    SE_NAO = ' na frase ou no parágrafo; senão, retire a frase (número precisa de achado mesmo numa frase negativa ou de lacuna).'

    def test_numero_sem_marca_ouve_qual_achado_incluido_traz_o_valor(self):
        """B1 da Lince: a marca vem sob a condição dela, nunca como ordem; senão, a frase sai."""
        self.assertEqual(self.motivos('O aditivo soma R$ 250.000,00.', self.dados(), 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 250.000,00" sem achado revisado; o valor está em A002 v1: se a frase diz o que '
                          'esse achado diz, ponha [A002@v1]' + self.SE_NAO])
        # In two included findings (the passage of A002 has it too), in order; of a finding not included, never.
        self.assertEqual(self.motivos('O contrato soma R$ 8.750.000,00.', self.dados(), 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 8.750.000,00" sem achado revisado; o valor está em A001 v1, A002 v1: se a frase '
                          'diz o que um desses achados diz, ponha a marca dele (como [A001@v1])' + self.SE_NAO])
        self.assertEqual(self.motivos('O contrato soma R$ 8.750.000,00.', self.dados(('A002', 'A003')), 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 8.750.000,00" sem achado revisado; o valor está em A002 v1: se a frase diz o que '
                          'esse achado diz, ponha [A002@v1]' + self.SE_NAO])

    def test_o_mesmo_valor_nao_faz_do_achado_o_suporte_da_frase(self):
        """B1 da Lince sobre a V: «O secretário foi afastado em 12 de março de 2021» ouvia «ponha [A001@v1]» e, com a
        marca, passava, mas A001 fala da assinatura do contrato. O valor igual não diz que o achado sustenta a frase."""
        data = self.dados(redacoes={'A001': 'O contrato foi assinado em 12 de março de 2021.'})
        motivo, = self.motivos('O secretário foi afastado em 12 de março de 2021.', data, 'afirmacao_sem_achado')
        self.assertEqual(motivo, 'a frase afirma "12 de março de 2021" sem achado revisado; o valor está em A001 v1: se a '
                                 'frase diz o que esse achado diz, ponha [A001@v1]' + self.SE_NAO)
        self.assertNotIn(': ponha', motivo)  # nunca a marca como ordem

    def test_achados_pelo_valor_como_coberto(self):
        """R1 da Lince: o índice por valor (_por_valor, _cobrem) acha os mesmos achados que _coberto, valor a valor."""
        conjuntos = {('A001', 1): {('data', '2025-03-03'), ('qtd', cb.Decimal('8750000'))},
                     ('A002', 1): {('data', '2021-03'), ('pct', cb.Decimal('4.5'))},
                     ('A003', 1): {('data', '2025'), ('qtd', cb.Decimal('2025'))}, ('A004', 1): set()}
        indice = cb._por_valor(conjuntos)
        for chave in (('data', '2025-03-03'), ('data', '2025-03'), ('data', '2025'), ('data', '2021-03-12'), ('data', '2021'),
                      ('data', '2'), ('qtd', cb.Decimal('2025')), ('qtd', cb.Decimal('2021')), ('qtd', cb.Decimal('2021.5')),
                      ('qtd', cb.Decimal('8750000')), ('qtd', cb.Decimal('3000')), ('pct', cb.Decimal('4.5')),
                      ('pct', cb.Decimal('2025'))):
            with self.subTest(chave=chave):
                self.assertEqual(cb._cobrem(chave, indice), {k for k, c in conjuntos.items() if cb._coberto(chave, c)})

    @staticmethod
    def dados_hostis():
        """40 achados incluídos, cada um com um trecho de 250 parcelas (o teste hostil da R1 da Lince)."""
        ids = [f'A{n:03}' for n in range(1, 41)]
        return {'achados': [{'id': a, 'subquestao': '...', 'versoes': [{'versao': 1, 'natureza': 'declaracao_documental',
                 'limitacoes': '...', 'redacao': f'O contrato {n} soma R$ {n}.000,00 desde {n % 28 + 1} de março de 2020.'}]}
                 for n, a in enumerate(ids, 1)],
                'evidencias': [{'id': f'E{n:03}', 'localizador': {'tipo': 'linhas', 'descricao': ''}, 'trecho': ' '.join(
                    f'Parcela {p} de R$ {n * 100 + p},00 paga em {p % 28 + 1} de abril de 2021.' for p in range(1, 251))}
                    for n in range(1, 41)],
                'vinculos': [{'achado_id': a, 'versao': 1, 'evidencia_id': f'E{n:03}', 'papel': 'suporte'}
                             for n, a in enumerate(ids, 1)],
                'destinos': [{'achado_id': a, 'versao': 1, 'destino': 'incluido', 'motivo': '...'} for a in ids]}

    @staticmethod
    def frases_hostis(tamanho, marca=''):
        return (marca + ' '.join(f'O pagamento {n} foi de R$ {n % 50 + 1}.000,00 em {n % 28 + 1} de maio de 2022.'
                                 for n in range(1, 4000)))[:tamanho]

    def test_briefing_hostil_em_tempo_linear(self):
        """R1 da Lince: 200 mil caracteres de frases com número e sem marca, 40 achados incluídos. Ela mediu 0,6 s antes da
        V, 9 a 10 s com ela e 0,8 s com o índice por valor. Tempo do próprio processo (a máquina ocupada não conta)."""
        import time
        data, frases = self.dados_hostis(), self.frases_hostis(200000)
        inicio = time.process_time()
        recusas = cb.conferir(frases, data, {})['recusas']
        segundos = time.process_time() - inicio
        self.assertTrue(recusas)
        self.assertLess(segundos, LIMITE_HOSTIL, f'{segundos:.1f} s')

    def test_briefing_hostil_com_marca_le_cada_texto_uma_vez(self):
        """R2 da Tranca na prevenção: a recusa 4b (número fora do achado) relia os trechos dos achados citados a cada número
        fora, uma vez por papel. Ela mediu, num briefing hostil COM marca, 20 mil caracteres: 8,2 s na base e 25,5 s com a
        4b. Com a memória da conferência, cada texto é lido (_leitura_inteira e valores) uma vez por convenção, e o tempo
        do processo fica abaixo do da base. 10 mil caracteres aqui: 2,1 s medidos com a memória."""
        import time
        data, frases = self.dados_hostis(), self.frases_hostis(10000, '[A001@v1] ')
        leituras, ler = [], cb._leitura_inteira
        with mock.patch.object(cb, '_leitura_inteira', lambda texto, idioma: leituras.append((texto, idioma)) or ler(texto, idioma)):
            inicio = time.process_time()
            recusas = cb.conferir(frases, data, {})['recusas']
            segundos = time.process_time() - inicio
        fora = [r for r in recusas if r['tipo'] == 'numero_fora_do_achado']
        self.assertGreater(len(fora), 300)
        self.assertIn('A001 v1 traz: R$ 1.000,00; R$ 101,00; R$ 102,00', fora[0]['motivo'])
        self.assertEqual(len(leituras), len(set(leituras)), 'cada texto lido uma vez por conferência')
        self.assertLess(segundos, LIMITE_HOSTIL_COM_MARCA, f'{segundos:.1f} s')

    def test_numero_sem_marca_prefere_o_achado_que_tem_o_valor_como_seu(self):
        """R1 da Agulha: o valor que está num trecho de contradição de A001 e no suporte de A002 ouve só A002; o que está só
        num trecho de contradição ou de contexto ouve isso, para a marca não o apresentar como valor do achado."""
        data = self.dados()
        data['evidencias'].append({'id': 'E004', 'trecho': 'A planilha registra R$ 250.000,00 e R$ 7.000.000,00.',
                                   'localizador': {'tipo': 'linhas', 'descricao': ''}})
        data['vinculos'].append({'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E004', 'papel': 'contradicao'})
        self.assertEqual(self.motivos('O aditivo soma R$ 250.000,00.', data, 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 250.000,00" sem achado revisado; o valor está em A002 v1: se a frase diz o que '
                          'esse achado diz, ponha [A002@v1]' + self.SE_NAO])
        self.assertEqual(self.motivos('A planilha registra R$ 7.000.000,00.', data, 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 7.000.000,00" sem achado revisado; o valor só aparece em trecho de contradição '
                          'ou de contexto de A001 v1 (não é o valor do achado): se a frase diz o que esse trecho diz, ponha '
                          '[A001@v1] na frase ou no parágrafo e diga de quem é o valor' + self.SE_NAO[len(' na frase ou no parágrafo'):]])

    def test_numero_que_nenhum_achado_incluido_traz_ouve_que_saia(self):
        nenhum = (' sem achado revisado, e nenhum achado incluído traz esse valor: retire-o (número precisa de achado mesmo numa '
                  'frase negativa ou de lacuna; cite a lei pelo nome, sem número).')
        self.assertEqual(self.motivos('O contrato soma R$ 9 milhões.', self.dados(), 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 9 milhões"' + nenhum])
        self.assertEqual(self.motivos('O contrato soma R$ 8.750.000,00.', self.dados(('A003',)), 'afirmacao_sem_achado'),
                         ['a frase afirma "R$ 8.750.000,00"' + nenhum])
        # The strong quantifier without a mark keeps its sentence.
        self.assertEqual(self.motivos('Todos os contratos tiveram aditivo.', self.dados(), 'afirmacao_sem_achado'),
                         ['a frase afirma "todos" sem achado revisado: ponha na frase ou no parágrafo a marca [A…@v…] do '
                          'achado incluído que a sustenta, ou retire a frase.'])

    def test_quantificador_mais_forte_mostra_a_redacao_do_achado(self):
        self.assertEqual(self.motivos('[A003@v1] Todos os contratos tiveram aditivo. [fonte:R3]', self.dados(),
                                      'quantificador_mais_forte'),
                         ['"todos" é mais forte que A003 v1. Escreva no alcance do achado. A003 v1 diz: "Três de cinco '
                          'contratos tiveram aditivo.".'])
        self.assertEqual(self.motivos('[A002@v1] O aditivo foi integralmente pago. [fonte:R2]', self.dados(),
                                      'quantificador_mais_forte'),
                         ['"integralmente" é mais forte que A002 v1, que registra alcance parcial (A002 v1). Escreva no alcance '
                          'do achado. A002 v1 diz: "O aditivo soma R$ 250.000,00 e foi parcialmente pago.".'])
        # Up to two findings, each up to 160 characters (_resumo).
        longa = 'Os contratos ' + ', '.join(str(n) for n in range(1, 80)) + ' tiveram aditivo.'
        [motivo] = self.motivos('[A001@v1] [A002@v1] [A003@v1] Sempre houve aditivo. [fonte:R1] [fonte:R2] [fonte:R3]',
                                self.dados(redacoes={'A001': longa}), 'quantificador_mais_forte')
        self.assertIn(f'A001 v1 diz: "{longa[:157]}...". A002 v1 diz: "{self.REDACOES["A002"]}".', motivo)
        self.assertNotIn('A003 v1 diz', motivo)

    def test_frase_do_mesa_sobre_o_quantificador(self):
        sintese = blocos()['formato:sintese']
        frase = re.search(r'Um quantificador forte \(([^)]*)\) só entra quando a redação do achado ou o trecho de suporte usa a '
                          r'mesma palavra; senão, diga o alcance como o achado diz', sintese)
        self.assertIsNotNone(frase)
        self.assertTrue(set(frase.group(1).split(', ')) <= set(cb.QUANTIFICADORES), frase.group(1))
        self.assertLess(frase.start(), sintese.index('Só o quantificador forte fica livre'))


class MesmoTrechoComoContextoTest(unittest.TestCase):
    """R2 da Agulha: o trecho já vinculado ao achado como contexto, anexado de novo como suporte, passava na conferência do
    papel suporte. A recusa compara a referência lida e o trecho, com os espaços normalizados (ou a região da imagem), dos
    vínculos da mesma versão do mesmo achado; só a evidência de suporte anexada agora (novas) conta. R1 da Agulha sobre
    e8c7f03c: quase todo o trecho de contexto (um caractere a menos passava) também é recusado; pela decisão do Maestro,
    a partir de QUASE_TODO_O_CONTEXTO (80%) dele. A frase que sustenta, dentro de uma página de contexto, passa."""
    REFS = {'E001': 'R1', 'E002': 'R1', 'E003': 'R1'}

    def dados(self, *evidencias):
        """evidencias: (papel, trecho, descricao), E001 em diante, todas de A001 v1."""
        return {'evidencias': [{'id': f'E{i:03}', 'trecho': t, 'localizador': {'descricao': d}}
                               for i, (_, t, d) in enumerate(evidencias, 1)],
                'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': f'E{i:03}', 'papel': p}
                             for i, (p, _, _) in enumerate(evidencias, 1)]}

    def test_suporte_novo_com_o_trecho_do_contexto(self):
        mesmo = fluxo_codex.mesmo_trecho_como_contexto
        data = self.dados(('contexto', 'Valor global: R$ 8.750.000,00.', ''),
                          ('suporte', '  Valor  global:\nR$ 8.750.000,00. ', ''))
        self.assertTrue(mesmo(data, 'A001', 1, self.REFS, {'E002'}))  # na revisão, os espaços à parte
        self.assertTrue(mesmo(data, 'A001', 1, self.REFS, {'E001', 'E002'}))  # na geração, as duas novas
        for caso, args in (('nada novo', ('A001', 1, self.REFS, set())),
                           ('só o contexto é novo: suporte anexado de novo como contexto', ('A001', 1, self.REFS, {'E001'})),
                           ('outra leitura', ('A001', 1, {'E001': 'R1', 'E002': 'R2'}, {'E002'})),
                           ('outra versão', ('A001', 2, self.REFS, {'E002'})),
                           ('outro achado', ('A002', 1, self.REFS, {'E002'}))):
            with self.subTest(caso):
                self.assertFalse(mesmo(data, *args))

    def test_outro_trecho_contradicao_e_imagem(self):
        mesmo = fluxo_codex.mesmo_trecho_como_contexto
        contexto = 'Valor global: R$ 8.750.000,00.'
        for pedaco in (contexto[:-1], contexto[1:], '  Valor  global: R$ 8.750.000,00. '):
            with self.subTest(pedaco=pedaco):
                pedacos = self.dados(('contexto', contexto, ''), ('suporte', pedaco, ''))
                self.assertTrue(mesmo(pedacos, 'A001', 1, self.REFS, {'E002'}))
        # O pedaço menor que quase todo, o trecho que vai além do de contexto (o contém e traz mais) e o que só cruza com
        # ele são outros trechos.
        for outro in ('Valor global:', 'R$ 8.750.000,00', contexto + ' Pago em 2024.', 'Pago em 2024. Valor global:', ''):
            with self.subTest(outro=outro):
                outros = self.dados(('contexto', contexto, ''), ('suporte', outro, ''))
                self.assertFalse(mesmo(outros, 'A001', 1, self.REFS, {'E002'}))
        contradicao = self.dados(('contradicao', 'Valor global: R$ 8.750.000,00.', ''),
                                 ('suporte', 'Valor global: R$ 8.750.000,00.', ''))
        self.assertFalse(mesmo(contradicao, 'A001', 1, self.REFS, {'E001', 'E002'}))  # não é esta recusa
        # Decisão do Maestro: a página inteira de contexto e uma linha dela como suporte passa; a página menos 1 caractere,
        # não. O limite é de 80% do tamanho com os espaços normalizados.
        self.assertEqual(fluxo_codex.QUASE_TODO_O_CONTEXTO, 80)
        linhas = [f'Linha {n} da ata: o conselho aprovou o item {n} da pauta, com o valor de R$ {n}.000,00.' for n in range(1, 11)]
        pagina = '\n'.join(linhas)
        for suporte, recusado in ((linhas[4], False), (pagina[:-1], True), (pagina, True)):
            with self.subTest(suporte=suporte[:30], tamanho=len(suporte)):
                dados = self.dados(('contexto', pagina, ''), ('suporte', suporte, ''))
                self.assertEqual(mesmo(dados, 'A001', 1, self.REFS, {'E002'}), recusado)
        cem = 'x' * 100
        for tamanho, recusado in ((80, True), (79, False)):
            with self.subTest(tamanho=tamanho):
                self.assertEqual(mesmo(self.dados(('contexto', cem, ''), ('suporte', 'x' * tamanho, '')), 'A001', 1,
                                       self.REFS, {'E002'}), recusado)
        imagem = self.dados(('contexto', None, 'Tabela da página 3'), ('suporte', None, 'Tabela da página 3'),
                            ('suporte', None, 'Assinatura da página 4'))
        self.assertTrue(mesmo(imagem, 'A001', 1, self.REFS, {'E002'}))
        self.assertFalse(mesmo(imagem, 'A001', 1, self.REFS, {'E003'}))


if __name__ == '__main__':
    unittest.main()
