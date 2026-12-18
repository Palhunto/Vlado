"""Prevenção das recusas vistas na rodada paga com o Haiku de 18/12/2026 (plano aprovado pelo Maestro).

As recusas novas funcionaram, e o modelo se corrigia, mas cada recusa custa uma chamada no fim da pergunta, a mais cara.
I. O MESA.md 1.7.0 diz ao modelo o que o código já conferia, para ele acertar na primeira entrega. Cada frase nova fica
presa aqui à constante do código que ela anuncia, para as duas não se separarem. Nenhuma conferência muda.
II. Recusas mais instrutivas, sem token na pergunta que não erra: a evidência no primeiro nível da revisão ouve para onde
vai (R2-F), a evidência com outro nome no item ou em correcao é recusada com frase fixa (R1 da Coruja sobre c7e43ab8) e a
referência fora da forma em ler ouve o que é uma referência. Os testes de fluxo delas estão em test_fluxo_codex.
"""
import json
import re
import unittest

from modo_mesa_fixture import PROJETO, replica_da_1_5_0  # põe scripts/ no caminho
import comum
import fluxo_codex
from instrucoes_mesa import blocos_mesa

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


if __name__ == '__main__':
    unittest.main()
