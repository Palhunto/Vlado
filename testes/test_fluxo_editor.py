"""Fluxo do editor no servidor (P54: o editor só comenta o texto da matéria; item 3 da Onda 4).

A MATRIZ tira do editor ``redacao-criar``, ``redacao-nova-versao`` e ``redacao-vincular`` e deixa ``redacao-revisar``; o servidor
dá, por apuração, a fila "A revisar" e os pedidos de ajuste abertos (``redacao-pendencias``), sem abrir nenhuma fonte. Sem modelo e
sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
import autorizacao
import conferencia_redacao as redacao
import rotas_redacao
from test_conferencia_redacao import Fontes

EDITORA = {'id': 'conta-editora', 'nome': 'Ana Lima'}
OUTRA_EDITORA = {'id': 'conta-editora-2', 'nome': 'Bia Souza'}
TEXTO = 'A fonte declara valor 12. O valor foi pago em 2021. A obra parou em março.'


class MatrizDoEditorTest(unittest.TestCase):
    def test_o_editor_so_comenta_e_o_repórter_escreve(self):
        celulas = lambda operacao: {p: autorizacao.MATRIZ[operacao].celulas[p] for p in autorizacao.PAPEIS}
        for operacao in ('redacao-criar', 'redacao-nova-versao', 'redacao-vincular'):
            with self.subTest(operacao=operacao):
                self.assertEqual({p for p, c in celulas(operacao).items() if c != autorizacao.NEGADO}, {'dono', 'reporter'})
        revisar = {p for p, c in celulas('redacao-revisar').items() if c != autorizacao.NEGADO}
        self.assertEqual(revisar, {'dono', 'editor'})

    def test_as_capacidades_do_editor_nao_trazem_escrever_nem_ligar(self):
        capacidades = lambda papel: set(autorizacao.capacidades(None, 'local-contas', {'papel': papel}))
        editor, reporter, leitor = capacidades('editor'), capacidades('reporter'), capacidades('leitor')
        for operacao in ('redacao-criar', 'redacao-nova-versao', 'redacao-vincular'):
            self.assertNotIn(operacao, editor)
            self.assertIn(operacao, reporter)
            self.assertNotIn(operacao, leitor)
        self.assertIn('redacao-revisar', editor)
        self.assertNotIn('redacao-revisar', reporter)
        for operacao in ('redacao-listar', 'redacao-pendencias', 'redacao-conferir'):  # ler a conferência segue valendo para quem lê
            self.assertTrue({operacao} <= editor and {operacao} <= reporter and {operacao} <= leitor, operacao)
        self.assertIn('caderno-salvar', editor, 'nas outras notas o editor continua escrevendo')


class FilaEPedidosTest(Fontes, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.preparar(env, second)
        record = self.criar(TEXTO)
        for indice in range(3):
            record = self.vincular(record, indice, [self.link(self.ia())])
        self.record = record

    def contagens(self):
        return redacao.contagens(self.root, 'alpha')

    def test_texto_sem_revisao_poe_todas_as_afirmacoes_na_fila(self):
        c = self.contagens()
        self.assertEqual((c['a_revisar'], c['pedidos_abertos'], c['divergentes']), (3, 0, []))
        texto = c['textos'][0]
        self.assertEqual((texto['id'], texto['versao'], texto['afirmacoes'], texto['a_revisar'], texto['pedidos_abertos']),
                         (self.record['id'], 1, 3, 3, 0))
        view = self.ver(self.record)
        self.assertEqual((view['resumo']['a_revisar'], view['resumo']['pedidos_abertos']), (3, 0))
        self.assertTrue(all(a['pedido_aberto'] is None for a in view['afirmacoes']))

    def test_marcar_como_revisada_tira_a_afirmacao_da_fila(self):
        record = self.revisar(self.record, 0, conta=EDITORA)
        self.assertEqual((self.contagens()['a_revisar'], self.contagens()['pedidos_abertos']), (2, 0))
        self.assertEqual(self.ver(record)['resumo']['a_revisar'], 2)

    def test_pedir_ajuste_abre_o_pedido_com_motivo_autora_e_hora_e_sai_da_fila_do_editor(self):
        record = self.revisar(self.record, 1, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Falta a fonte do pagamento.')
        c = self.contagens()
        self.assertEqual((c['a_revisar'], c['pedidos_abertos']), (2, 1), 'a afirmação com pedido espera o repórter, não o editor')
        pedido = self.ver(record)['afirmacoes'][1]['pedido_aberto']
        self.assertEqual((pedido['decisao'], pedido['observacao'], pedido['responsavel'], pedido['conta_id'], pedido['versao']),
                         ('precisa_de_ajuste', 'Falta a fonte do pagamento.', 'Ana Lima', 'conta-editora', 1))
        self.assertRegex(pedido['em_utc'], r'^\d{4}-\d{2}-\d{2}T')
        self.assertIsNone(self.ver(record)['afirmacoes'][0]['pedido_aberto'])

    def test_sem_suporte_suficiente_tambem_e_pedido(self):
        record = self.revisar(self.record, 2, 'sem_suporte_suficiente', conta=EDITORA, observacao_revisao='Só há uma fonte.')
        self.assertEqual(self.contagens()['pedidos_abertos'], 1)
        self.assertEqual(self.ver(record)['afirmacoes'][2]['pedido_aberto']['decisao'], 'sem_suporte_suficiente')

    def test_a_nova_versao_do_texto_nao_fecha_o_pedido_e_a_afirmacao_volta_para_a_fila(self):
        """O repórter ajusta pela "Nova versão": a frase alterada reabre (id novo, ``anterior_id``), o pedido continua aberto até o editor
        revisar de novo, e a frase volta à fila do editor."""
        record = self.revisar(self.record, 1, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Falta a fonte do pagamento.')
        novo = redacao.nova_versao(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                        texto='A fonte declara valor 12. O valor foi pago em 2022, diz o contrato. A obra parou em março.'))
        c = self.contagens()
        self.assertEqual((c['a_revisar'], c['pedidos_abertos']), (3, 1), 'todas sem revisão válida; o pedido segue aberto')
        reaberta = self.ver(novo)['afirmacoes'][1]
        self.assertTrue(reaberta['reaberta'])
        self.assertEqual((reaberta['pedido_aberto']['observacao'], reaberta['pedido_aberto']['versao']), ('Falta a fonte do pagamento.', 1))
        fechado = self.revisar(novo, 1, 'conferida_no_original', conta=OUTRA_EDITORA)
        self.assertEqual((self.contagens()['a_revisar'], self.contagens()['pedidos_abertos']), (2, 0))
        self.assertIsNone(self.ver(fechado)['afirmacoes'][1]['pedido_aberto'])

    def test_pedido_de_uma_afirmacao_que_saiu_do_texto_nao_conta(self):
        record = self.revisar(self.record, 2, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Cortar ou provar.')
        redacao.nova_versao(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                 texto='A fonte declara valor 12. O valor foi pago em 2021.'))
        self.assertEqual(self.contagens()['pedidos_abertos'], 0)

    def test_a_ultima_revisao_vale(self):
        record = self.revisar(self.record, 0, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Confira o número.')
        record = self.revisar(record, 0, 'conferida_no_original', conta=EDITORA)
        self.assertEqual(self.contagens()['pedidos_abertos'], 0)
        record = self.revisar(record, 0, 'sem_suporte_suficiente', conta=OUTRA_EDITORA, observacao_revisao='Mudei de ideia.')
        self.assertEqual(self.contagens()['pedidos_abertos'], 1)

    def test_desfazer_o_vinculo_reabre_e_o_pedido_segue_aberto(self):
        record = self.revisar(self.record, 0, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Ligue a outra evidência.')
        record = self.vincular(record, 0, [self.link(self.ia('E002'), suporte='parcial')])
        c = self.contagens()
        self.assertEqual((c['a_revisar'], c['pedidos_abertos']), (3, 1))

    def test_o_quadro_ja_traz_as_duas_contagens_por_texto(self):
        self.revisar(self.record, 1, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Falta a fonte.')
        resumo = redacao.quadro(self.root, 'alpha')['textos'][0]['resumo']
        self.assertEqual((resumo['a_revisar'], resumo['pedidos_abertos']), (2, 1))

    def test_apuracao_sem_texto_tem_contagem_zero(self):
        self.env.caso('beta', indice=False)
        self.assertEqual(redacao.contagens(self.root, 'beta'), {'caso': 'beta', 'a_revisar': 0, 'pedidos_abertos': 0, 'textos': [], 'divergentes': []})

    def test_a_rota_so_le_e_aceita_so_o_caso(self):
        self.revisar(self.record, 1, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Falta a fonte.')
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        r = rotas_redacao.executar(self.root, 'redacao-pendencias', {'caso': 'alpha'})
        self.assertEqual((r['a_revisar'], r['pedidos_abertos']), (2, 1))
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_redacao.executar(self.root, 'redacao-pendencias', {'caso': 'alpha', 'id': self.record['id']})
        self.assertIn('redacao-pendencias', rotas_redacao.LEITURA)

    def test_nao_abre_fonte_nem_confere_evidencia(self):
        from unittest.mock import patch
        import evidencias as ev

        def proibido(*args, **kwargs):
            raise AssertionError('abriu a fonte')

        with patch.object(ev, 'conferir_vinculos', proibido), patch.object(ev, 'resolver', proibido):
            self.assertEqual(self.contagens()['a_revisar'], 3)


if __name__ == '__main__':
    unittest.main()
