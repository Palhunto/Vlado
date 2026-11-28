"""Fase 10 (PROD-02, P47): a nova versão do texto e a reabertura com confirmação.

``redacao-nova-versao-previa`` (leitura) diz, sem gravar, o que acontece com cada afirmação; ``redacao-nova-versao`` só passa, quando apaga a revisão
humana de alguma afirmação (a reabre ou a remove), com ``confirmar_reabertura`` igual ao número de revisões afetadas (código ``reabertura_pendente``).
Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conferencia_redacao as redacao
import erros
import rotas_redacao
from test_dossie import Base, CONTA

EDITORA = {'id': 'conta-eda', 'nome': 'Eda Editora'}
TEXTO_V2 = 'A fonte declara valor 12 milhões. O valor foi pago em 2021.'  # a 1 reescrita, a 2 igual, a 3 removida


class Fixo(Base):
    def setUp(self):
        super().setUp()
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][0]['id'], decisao='conferida_no_original'), EDITORA)

    def previa(self, texto):
        return rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', {'caso': 'alpha', 'id': self.record['id'], 'texto': texto}, CONTA)

    def nova(self, texto, **extra):
        return redacao.nova_versao(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'], texto=texto, **extra), CONTA)

    def historico(self):
        return len(redacao.detalhe(self.root, 'alpha', self.record['id'])['historico'])


class PreviaTest(Fixo):
    def test_texto_igual_nao_muda_nada(self):
        p = self.previa(self.record['estado']['texto'])
        self.assertEqual((p['texto_mudou'], p['revisoes_afetadas'], p['precisa_confirmar'], p['reabertas'], p['removidas'], p['novas']),
                         (False, 0, False, [], [], []))
        self.assertEqual(len(p['ficam']), 3)
        self.assertEqual(p['versao_nova'], p['versao_atual'])

    def test_a_previa_separa_ficam_reabertas_novas_e_removidas_e_diz_quem_perde_a_revisao(self):
        p = self.previa(TEXTO_V2 + ' Surgiu um fato novo no caso.')
        self.assertEqual((p['versao_atual'], p['versao_nova'], p['texto_mudou']), (1, 2, True))
        self.assertEqual([x['identificador'] for x in p['ficam']], ['AF-alpha-02'])
        (reaberta,) = p['reabertas']
        self.assertEqual((reaberta['identificador'], reaberta['frase_anterior'], reaberta['frase_nova']),
                         ('AF-alpha-01', 'A fonte declara valor 12.', 'A fonte declara valor 12 milhões.'))
        self.assertEqual((reaberta['perde_a_revisao']['decisao'], reaberta['perde_a_revisao']['por']), ('conferida_no_original', 'Eda Editora'))
        self.assertTrue(reaberta['perde_a_revisao']['em_utc'])
        self.assertEqual((reaberta['vinculos_que_seguem'], reaberta['pedido_de_ajuste_aberto']), (1, False))
        self.assertEqual([x['frase'] for x in p['novas']], ['Surgiu um fato novo no caso.'])
        (removida,) = p['removidas']
        self.assertEqual((removida['identificador'], removida['frase'], removida['perde_a_revisao']), ('AF-alpha-03', 'A obra parou em março.', None))
        self.assertEqual((p['revisoes_afetadas'], p['precisa_confirmar'], p['confirmar_reabertura']), (1, True, 1))

    def test_a_frase_removida_com_pedido_de_ajuste_aberto_aparece_com_a_revisao_que_se_perde(self):
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][2]['id'], decisao='precisa_de_ajuste',
                                                           observacao_revisao='Falta a fonte.'), EDITORA)
        p = self.previa('A fonte declara valor 12. O valor foi pago em 2021.')
        self.assertEqual([x['identificador'] for x in p['ficam']], ['AF-alpha-01', 'AF-alpha-02'])
        (removida,) = p['removidas']
        self.assertEqual((removida['pedido_de_ajuste_aberto'], removida['perde_a_revisao']['decisao'], removida['perde_a_revisao']['observacao']),
                         (True, 'precisa_de_ajuste', 'Falta a fonte.'))
        self.assertEqual(p['revisoes_afetadas'], 1)

    def test_a_previa_so_le_e_a_rota_aceita_so_os_campos_da_lista_e_o_texto_valido(self):
        antes = self.historico()
        self.previa(TEXTO_V2)
        self.assertEqual(self.historico(), antes)
        for corpo, trecho in (({'extra': 1}, 'Campos inválidos'), ({'texto': 5}, 'Texto da reportagem')):
            with self.subTest(corpo=corpo), self.assertRaisesRegex(ValueError, trecho):
                rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', {'caso': 'alpha', 'id': self.record['id'], 'texto': TEXTO_V2, **corpo}
                                       if 'extra' in corpo else {'caso': 'alpha', 'id': self.record['id'], **corpo}, CONTA)


class ConfirmacaoTest(Fixo):
    def test_sem_confirmar_a_reabertura_e_recusada_com_codigo_proprio_e_nada_e_gravado(self):
        antes = self.historico()
        with self.assertRaisesRegex(ValueError, 'Reabertura pendente') as capturado:
            self.nova(TEXTO_V2)
        self.assertEqual(erros.codigo_de(str(capturado.exception)), ('reabertura_pendente', {'afetadas': 1}))
        self.assertIn('confirmar_reabertura = 1', str(capturado.exception))
        self.assertEqual(self.historico(), antes)

    def test_a_confirmacao_tem_de_ser_exatamente_o_numero_de_revisoes_afetadas(self):
        antes = self.historico()
        for numero in (0, 2, 5):
            with self.subTest(numero=numero), self.assertRaisesRegex(ValueError, 'Reabertura pendente'):
                self.nova(TEXTO_V2, confirmar_reabertura=numero)
        for numero in ('1', True, -1, 1.0, None):
            with self.subTest(numero=numero), self.assertRaisesRegex(ValueError, 'Confirmação da reabertura inválida'):
                self.nova(TEXTO_V2, confirmar_reabertura=numero)
        self.assertEqual(self.historico(), antes)

    def test_confirmando_a_nova_versao_grava_reabre_a_afirmacao_e_apaga_so_a_revisao_dela(self):
        nova = self.nova(TEXTO_V2, confirmar_reabertura=1)
        visao = redacao.conferencia(self.root, 'alpha', nova['id'])
        self.assertEqual(visao['versao'], 2)
        primeira = next(a for a in visao['afirmacoes'] if a['identificador'] == 'AF-alpha-01')
        self.assertEqual((primeira['reaberta'], primeira['revisao_humana'], len(primeira['evidencias'])), (True, None, 1))
        self.assertEqual(len(visao['afirmacoes']), 2)

    def test_quando_nenhuma_revisao_se_perde_nao_pede_confirmacao_e_o_titulo_sozinho_tambem_nao(self):
        livre = self.nova('A fonte declara valor 12. O valor foi pago em 2021. A obra parou em abril de 2022.')
        self.assertEqual(redacao.detalhe(self.root, 'alpha', livre['id'])['estado']['versao'], 2)
        self.record = livre
        trocado = self.nova(livre['estado']['texto'], titulo='Outro título')  # mesmo texto: só o título
        self.assertEqual(redacao.detalhe(self.root, 'alpha', trocado['id'])['estado']['titulo'], 'Outro título')

    def test_a_confirmacao_nao_e_gravada_no_registro_nem_vale_para_outro_pedido(self):
        nova = self.nova(TEXTO_V2, confirmar_reabertura=1)
        for evento in redacao.detalhe(self.root, 'alpha', nova['id'])['historico']:
            self.assertNotIn('confirmar_reabertura', evento['estado'])
        self.record = nova
        with self.assertRaisesRegex(ValueError, 'Nada mudou no texto'):
            self.nova(TEXTO_V2, confirmar_reabertura=1)


if __name__ == '__main__':
    unittest.main()
