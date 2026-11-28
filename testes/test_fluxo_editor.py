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



def nova_versao_confirmada(root, data, conta=None):
    """A nova versão que o repórter confirma depois de ver a prévia: manda ``confirmar_reabertura`` com o número de revisões que ela apaga (este arquivo
    testa o fluxo do pedido de ajuste, não a confirmação, que está em ``test_reabertura``)."""
    if isinstance(data.get('texto'), str):
        token = redacao.previa_nova_versao(root, data['caso'], data['id'], data['texto'], data.get('titulo'))['confirmar_reabertura']
        data = {**data, **({'confirmar_reabertura': token} if token else {})}
    return redacao.nova_versao(root, data, conta)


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

    def claim(self, record, indice):
        return record['estado']['afirmacoes'][indice]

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
        novo = nova_versao_confirmada(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                        texto='A fonte declara valor 12. O valor foi pago em 2022, diz o contrato. A obra parou em março.'))
        c = self.contagens()
        self.assertEqual((c['a_revisar'], c['pedidos_abertos']), (3, 1), 'todas sem revisão válida; o pedido segue aberto')
        reaberta = self.ver(novo)['afirmacoes'][1]
        self.assertTrue(reaberta['reaberta'])
        self.assertEqual((reaberta['pedido_aberto']['observacao'], reaberta['pedido_aberto']['versao']), ('Falta a fonte do pagamento.', 1))
        fechado = self.revisar(novo, 1, 'conferida_no_original', conta=OUTRA_EDITORA)
        self.assertEqual((self.contagens()['a_revisar'], self.contagens()['pedidos_abertos']), (2, 0))
        self.assertIsNone(self.ver(fechado)['afirmacoes'][1]['pedido_aberto'])

    def revisar_pedido(self, record, afirmacao_id, decisao='conferida_no_original', conta=EDITORA):
        return redacao.revisar(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'], afirmacao_id=afirmacao_id,
                                                    decisao=decisao), conta)

    def test_pedido_de_uma_afirmacao_retirada_segue_aberto_ate_o_editor_revisar(self):
        """B1 da Coruja, regra do Maestro: só o editor fecha um pedido. A frase retirada deixa o pedido aberto, marcado "frase retirada", com a
        frase de origem; antes, a retirada o fechava sozinha."""
        record = self.revisar(self.record, 2, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Cortar ou provar.')
        retirada = self.claim(record, 2)['id']
        record = nova_versao_confirmada(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                          texto='A fonte declara valor 12. O valor foi pago em 2021.'))
        c = self.contagens()
        self.assertEqual((c['pedidos_abertos'], c['pedidos_sem_frase'], c['a_revisar']), (1, 1, 2))
        visao = self.ver(record)
        pedido = visao['pedidos_sem_frase'][0]
        self.assertEqual((pedido['afirmacao_id'], pedido['frase_origem'], pedido['marca'], pedido['observacao'], pedido['responsavel'],
                          pedido['identificador'], pedido['versao']),
                         (retirada, 'A obra parou em março.', 'frase_retirada', 'Cortar ou provar.', 'Ana Lima', 'AF-alpha-03', 1))
        self.assertEqual((visao['resumo']['pedidos_abertos'], visao['resumo']['pedidos_sem_frase']), (1, 1))
        self.assertTrue(all(a['pedido_aberto'] is None for a in visao['afirmacoes']))
        fechado = self.revisar_pedido(record, retirada)  # só o editor o fecha, com uma revisão
        self.assertEqual((self.contagens()['pedidos_abertos'], self.contagens()['pedidos_sem_frase']), (0, 0))
        self.assertEqual(self.ver(fechado)['pedidos_sem_frase'], [])

    def test_cena_da_coruja_frase_reescrita_abaixo_da_semelhanca_nao_fecha_o_pedido(self):
        """A frase com pedido é reescrita tão diferente que ``_reconciliar`` não a liga à nova (semelhança abaixo de 0,6): a nova não herda o
        pedido, e a antiga some. O pedido tem de continuar contando, ligado à frase original, até o editor revisar."""
        record = self.revisar(self.record, 1, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Falta a fonte do pagamento.')
        origem = self.claim(record, 1)
        novo = nova_versao_confirmada(self.root, self.base(
            id=record['id'], anterior_sha256=record['sha256'],
            texto='A fonte declara valor 12. Segundo o contrato, a quitação aconteceu depois da auditoria externa. A obra parou em março.'))
        reescrita = next(a for a in self.claim_lista(novo) if 'quitação' in a['texto'])
        self.assertIsNone(reescrita['anterior_id'], 'a reconciliação não ligou a frase nova à antiga')
        c = self.contagens()
        self.assertEqual((c['pedidos_abertos'], c['pedidos_sem_frase']), (1, 1), 'antes da correção o pedido fechava sozinho')
        visao = self.ver(novo)
        self.assertEqual((visao['pedidos_sem_frase'][0]['frase_origem'], visao['pedidos_sem_frase'][0]['observacao']),
                         (origem['texto'], 'Falta a fonte do pagamento.'))
        self.assertIsNone(next(a for a in visao['afirmacoes'] if 'quitação' in a['texto'])['pedido_aberto'])
        self.assertEqual(c['a_revisar'], 3, 'a frase nova entra na fila do editor como qualquer frase sem revisão')
        # Só o editor fecha o pedido: revisar a frase nova (que tem evidência) NÃO fecha o pedido da antiga.
        indice = [x['texto'] for x in self.claim_lista(novo)].index(reescrita['texto'])
        novo = self.vincular(novo, indice, [self.link(self.ia())])
        novo = self.revisar(novo, indice, 'conferida_no_original', conta=EDITORA)
        self.assertEqual(self.contagens()['pedidos_abertos'], 1, 'revisar a frase nova não fecha o pedido da frase original')
        fechado = self.revisar_pedido(novo, origem['id'])
        self.assertEqual(self.contagens()['pedidos_abertos'], 0)
        self.assertEqual(self.ver(fechado)['pedidos_sem_frase'], [])

    def claim_lista(self, record):
        return record['estado']['afirmacoes']

    def test_a_reescrita_encadeada_e_depois_solta_guarda_a_frase_do_pedido(self):
        record = self.revisar(self.record, 2, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Diga quando parou.')
        ligada = nova_versao_confirmada(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                          texto='A fonte declara valor 12. O valor foi pago em 2021. A obra parou em abril.'))
        self.assertEqual(self.contagens()['pedidos_sem_frase'], 0, 'enquanto a frase nova é ligada à antiga, o pedido fica nela')
        solta = nova_versao_confirmada(self.root, self.base(id=ligada['id'], anterior_sha256=ligada['sha256'],
                                                         texto='A fonte declara valor 12. O valor foi pago em 2021. Houve paralisação por falta de verba federal.'))
        c = self.contagens()
        self.assertEqual((c['pedidos_abertos'], c['pedidos_sem_frase']), (1, 1))
        origem = self.ver(solta)['pedidos_sem_frase'][0]
        self.assertEqual(origem['frase_origem'], 'A obra parou em março.', 'a frase em que o editor pediu o ajuste, não a intermediária')

    def test_o_pedido_sem_frase_so_se_fecha_com_conferida_e_so_se_existir(self):
        record = self.revisar(self.record, 2, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Cortar ou provar.')
        retirada = self.claim(record, 2)['id']
        record = nova_versao_confirmada(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                          texto='A fonte declara valor 12. O valor foi pago em 2021.'))
        with self.assertRaisesRegex(ValueError, 'só se fecha com'):
            self.revisar_pedido(record, retirada, 'precisa_de_ajuste')
        with self.assertRaisesRegex(ValueError, 'Afirmação não encontrada'):
            self.revisar_pedido(record, 'F' + 'e' * 32)
        self.assertEqual(self.contagens()['pedidos_sem_frase'], 1)
        fechado = self.revisar_pedido(record, retirada)
        with self.assertRaisesRegex(ValueError, 'Afirmação não encontrada'):
            self.revisar_pedido(fechado, retirada)  # já fechado: não há mais pedido a fechar

    def test_a_rota_de_revisao_fecha_o_pedido_sem_frase_e_as_contagens_mostram_a_marca(self):
        record = self.revisar(self.record, 2, 'precisa_de_ajuste', conta=EDITORA, observacao_revisao='Cortar ou provar.')
        retirada = self.claim(record, 2)['id']
        record = nova_versao_confirmada(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                          texto='A fonte declara valor 12. O valor foi pago em 2021.'))
        r = rotas_redacao.executar(self.root, 'redacao-pendencias', {'caso': 'alpha'})
        self.assertEqual((r['pedidos_abertos'], r['pedidos_sem_frase'], r['textos'][0]['pedidos_sem_frase']), (1, 1, 1))
        corpo = self.base(id=record['id'], anterior_sha256=record['sha256'], afirmacao_id=retirada, decisao='conferida_no_original')
        fechada = rotas_redacao.executar(self.root, 'redacao-revisar', corpo, EDITORA)
        self.assertEqual(fechada['pedidos_sem_frase'], [])
        self.assertEqual(rotas_redacao.executar(self.root, 'redacao-pendencias', {'caso': 'alpha'})['pedidos_abertos'], 0)

    def pedir(self, record, indice, decisao='precisa_de_ajuste', conta=EDITORA, **extra):
        return redacao.revisar(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'], afirmacao_id=self.claim(record, indice)['id'],
                                                    decisao=decisao, observacao_revisao='Falta a fonte do pagamento.', **extra), conta)

    def test_o_editor_sugere_a_evidencia_e_ela_volta_no_pedido_sem_ligar_nada(self):
        """O editor indica a evidência que sugere (só a referência); quem liga é sempre o repórter: a afirmação segue sem o vínculo."""
        sugerida = self.ia('E002')
        record = self.pedir(self.record, 1, evidencia_sugerida=sugerida)
        visao = self.ver(record)
        pedido = visao['afirmacoes'][1]['pedido_aberto']
        self.assertEqual((pedido['decisao'], pedido['evidencia_sugerida']), ('precisa_de_ajuste', sugerida))
        self.assertEqual(visao['afirmacoes'][1]['revisao_humana']['evidencia_sugerida'], sugerida)
        antes = [a['evidencias'] for a in self.ver(self.record)['afirmacoes']]
        self.assertEqual([a['evidencias'] for a in visao['afirmacoes']], antes, 'a sugestão não liga evidência')
        self.assertEqual(self.contagens()['pedidos_abertos'], 1)

    def test_sem_suporte_suficiente_tambem_aceita_a_sugestao_e_sem_ela_o_campo_vem_nulo(self):
        record = self.pedir(self.record, 2, 'sem_suporte_suficiente', evidencia_sugerida=self.ia('E001'))
        self.assertEqual(self.ver(record)['afirmacoes'][2]['pedido_aberto']['evidencia_sugerida'], self.ia('E001'))
        record = self.pedir(record, 1)
        self.assertIsNone(self.ver(record)['afirmacoes'][1]['pedido_aberto']['evidencia_sugerida'])

    def test_a_sugestao_so_vale_no_pedido_de_ajuste(self):
        for decisao in ('conferida_no_original',):
            with self.subTest(decisao=decisao), self.assertRaisesRegex(ValueError, 'só vale quando o editor pede ajuste'):
                self.pedir(self.record, 0, decisao, evidencia_sugerida=self.ia('E001'))

    def test_a_referencia_tem_de_ser_so_a_referencia_e_da_apuracao_aberta(self):
        antes = len(redacao.detalhe(self.root, 'alpha', self.record['id'])['historico'])
        ruins = [({**self.ia('E001'), 'caso_id': 'beta'}, 'outra apuração'), ({**self.ia('E001'), 'papel': 'suporte'}, 'inválida'),
                 ({**self.ia('E001'), 'suporte': 'sustentado', 'natureza': 'declaracao_documental'}, 'inválida'), ('E001', 'inválida'),
                 ({'tipo': 'ia'}, 'inválida'), (self.ia('E999'), '(?i)evidência|não'), (None, 'inválida')]
        for ref, trecho in ruins:
            with self.subTest(ref=str(ref)[:60]), self.assertRaisesRegex(ValueError, trecho):
                self.pedir(self.record, 1, evidencia_sugerida=ref)
        self.assertEqual(len(redacao.detalhe(self.root, 'alpha', self.record['id'])['historico']), antes, 'nada foi gravado')

    def test_a_sugestao_sobrevive_a_nova_versao_e_a_frase_retirada(self):
        sugerida = self.ia('E002')
        record = self.pedir(self.record, 2, evidencia_sugerida=sugerida)
        novo = nova_versao_confirmada(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                        texto='A fonte declara valor 12. O valor foi pago em 2021.'))
        pedido = self.ver(novo)['pedidos_sem_frase'][0]
        self.assertEqual((pedido['frase_origem'], pedido['evidencia_sugerida']), ('A obra parou em março.', sugerida))
        reescrita = nova_versao_confirmada(self.root, self.base(id=novo['id'], anterior_sha256=novo['sha256'],
                                                             texto='A fonte declara valor 12. O valor foi pago em 2021. A obra parou em abril de 2022.'))
        self.assertEqual(self.contagens()['pedidos_abertos'], 1)
        self.assertEqual(self.ver(reescrita)['pedidos_sem_frase'][0]['evidencia_sugerida'], sugerida)

    def test_so_o_reporter_liga_e_o_editor_continua_sem_vincular(self):
        import autorizacao
        for operacao in ('redacao-vincular', 'redacao-criar', 'redacao-nova-versao'):
            self.assertNotIn(operacao, autorizacao.capacidades(None, 'local-contas', {'papel': 'editor'}))
        self.assertIn('redacao-vincular', autorizacao.capacidades(None, 'local-contas', {'papel': 'reporter'}))
        record = self.pedir(self.record, 1, evidencia_sugerida=self.ia('E002'))
        ligado = self.vincular(record, 1, [self.link(self.ia('E002'), suporte='parcial')])  # o repórter liga, com o papel que ele escolhe
        self.assertEqual(self.ver(ligado)['afirmacoes'][1]['evidencias'][0]['papel'], 'suporte')

    def test_a_rota_aceita_a_sugestao_e_so_ela(self):
        corpo = self.base(id=self.record['id'], anterior_sha256=self.record['sha256'], afirmacao_id=self.claim(self.record, 1)['id'],
                          decisao='precisa_de_ajuste', observacao_revisao='Falta a fonte.', evidencia_sugerida=self.ia('E002'))
        visao = rotas_redacao.executar(self.root, 'redacao-revisar', corpo, EDITORA)
        self.assertEqual(visao['afirmacoes'][1]['pedido_aberto']['evidencia_sugerida'], self.ia('E002'))
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_redacao.executar(self.root, 'redacao-revisar', {**corpo, 'requisicao_id': 'a' * 32, 'anterior_sha256': visao['sha256'],
                                                                  'papel': 'suporte'}, EDITORA)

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
        self.assertEqual(redacao.contagens(self.root, 'beta'), {'caso': 'beta', 'a_revisar': 0, 'pedidos_abertos': 0, 'pedidos_sem_frase': 0, 'textos': [], 'divergentes': []})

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
