"""Dossiê de verificação, D1(c): o tipo de enunciado de cada afirmação, a justificativa sem documento e o identificador estável.

R-DOS-3 da Lupa: cada afirmação publicada diz o que é (fato documentado, alegação atribuída, inferência, cálculo ou opinião);
quem não tem documento leva uma justificativa que só o editor e o dono dão. O identificador ``AF-<apuração>-<nº>`` sai do
histórico e é igual em todas as versões. Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno
import conferencia_redacao as redacao
import rotas_redacao
from test_conferencia_redacao import Fontes
from fixture_achados import Ambiente

REPORTER = {'id': 'conta-rui', 'nome': 'Rui Castro'}
EDITORA = {'id': 'conta-ana', 'nome': 'Ana Lima'}
TEXTO = 'A fonte declara valor 12. O valor foi pago em 2021. A obra parou em março.'
ATRIBUICAO = {'quem': 'Secretário de Obras', 'onde': 'Entrevista de 10/11', 'identificada_na_materia': True}
CALCULO = {'formula': 'pago / contratado', 'operandos': [{'rotulo': 'pago', 'valor': '12', 'localizador': 'D001 p. 2'},
                                                          {'rotulo': 'contratado', 'valor': '14', 'localizador': 'D001 p. 3'}],
           'unidade': '%', 'resultado': '85,7'}


class Base(Fontes, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.preparar(env, second)
        self.record = self.criar(TEXTO)

    def claim(self, record, indice):
        return record['estado']['afirmacoes'][indice]

    def classificar(self, record, indice, tipo, conta=REPORTER, **extra):
        return redacao.classificar(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                        afirmacao_id=self.claim(record, indice)['id'], tipo=tipo, **extra), conta)

    def justificar(self, record, indice, justificativa, conta=EDITORA):
        return redacao.justificar(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                       afirmacao_id=self.claim(record, indice)['id'], justificativa=justificativa), conta)

    def visao(self, record):
        return redacao.conferencia(self.root, 'alpha', record['id'])


class IdentificadorEstavelTest(Base):
    def test_cada_afirmacao_tem_o_seu_numero_e_o_primeiro_texto_nao_leva_o_numero_do_texto(self):
        self.assertEqual([a['identificador'] for a in self.visao(self.record)['afirmacoes']], ['AF-alpha-01', 'AF-alpha-02', 'AF-alpha-03'])

    def test_o_numero_sobrevive_as_versoes_e_a_afirmacao_reaberta_o_herda(self):
        novo = redacao.nova_versao(self.root, self.base(
            id=self.record['id'], anterior_sha256=self.record['sha256'],
            texto='Nova abertura do texto. A fonte declara valor 12. O valor foi pago em 2022. A obra parou em março.'))
        ids = {a['texto']: a['identificador'] for a in self.visao(novo)['afirmacoes']}
        self.assertEqual(ids['A fonte declara valor 12.'], 'AF-alpha-01', 'a idêntica mantém')
        self.assertEqual(ids['O valor foi pago em 2022.'], 'AF-alpha-02', 'a alterada herda o número da que reabre')
        self.assertEqual(ids['A obra parou em março.'], 'AF-alpha-03')
        self.assertEqual(ids['Nova abertura do texto.'], 'AF-alpha-04', 'a frase nova leva o número seguinte, não o da posição')

    def test_o_numero_nao_se_reaproveita_quando_a_frase_sai(self):
        novo = redacao.nova_versao(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                        texto='A fonte declara valor 12. A obra parou em março.'))
        novo = redacao.nova_versao(self.root, self.base(id=novo['id'], anterior_sha256=novo['sha256'],
                                                        texto='A fonte declara valor 12. A obra parou em março. Frase nova do fim.'))
        self.assertEqual([a['identificador'] for a in self.visao(novo)['afirmacoes']], ['AF-alpha-01', 'AF-alpha-03', 'AF-alpha-04'])

    def test_o_segundo_texto_da_apuracao_leva_o_numero_do_texto_e_os_identificadores_nao_se_repetem(self):
        segundo = self.criar('Outra matéria sobre o mesmo caso. Ela tem duas frases.', titulo='Segunda matéria')
        ids = [a['identificador'] for a in self.visao(segundo)['afirmacoes']]
        self.assertEqual(ids, ['AF-alpha-T2-01', 'AF-alpha-T2-02'])
        self.assertFalse(set(ids) & {a['identificador'] for a in self.visao(self.record)['afirmacoes']})

    def primeiro_arquivo(self, record):
        # o primeiro registro é o de menor número de sequência (o nome do arquivo começa por ele): a ordem do glob não é garantida (no Linux, não é)
        return sorted((self.root / 'casos/alpha/quadros/redacao' / record['id']).glob('*.json'))[0]

    def test_o_numero_nao_muda_quando_o_primeiro_texto_fica_ilegivel(self):
        """N1 da Coruja: o AF é a promessa do dossiê. Um primeiro texto ilegível não pode renumerar o segundo (antes, a ordem saía só dos
        textos legíveis e o segundo virava o primeiro)."""
        segundo = self.criar('Outra matéria sobre o mesmo caso. Ela tem duas frases.', titulo='Segunda matéria')
        antes = [a['identificador'] for a in self.visao(segundo)['afirmacoes']]
        self.assertEqual(antes, ['AF-alpha-T2-01', 'AF-alpha-T2-02'])
        self.primeiro_arquivo(self.record).write_text('{"quebrado": ', encoding='utf-8')  # nem o primeiro registro se lê
        with self.assertRaises(ValueError):
            redacao.conferencia(self.root, 'alpha', self.record['id'])
        self.assertEqual([a['identificador'] for a in self.visao(segundo)['afirmacoes']], antes)
        terceiro = self.criar('Mais uma matéria do caso. Com duas frases também.', titulo='Terceira matéria')
        self.assertEqual([a['identificador'] for a in self.visao(terceiro)['afirmacoes']], ['AF-alpha-T3-01', 'AF-alpha-T3-02'])

    def test_o_numero_nao_muda_quando_o_historico_do_primeiro_texto_nao_fecha(self):
        record = self.classificar(self.record, 0, 'opiniao')  # dois registros: a adulteração do primeiro quebra o encadeamento por hash
        segundo = self.criar('Outra matéria sobre o mesmo caso. Ela tem duas frases.', titulo='Segunda matéria')
        antes = [a['identificador'] for a in self.visao(segundo)['afirmacoes']]
        arquivo = self.primeiro_arquivo(record)
        arquivo.write_text(arquivo.read_text(encoding='utf-8') + chr(10), encoding='utf-8')
        with self.assertRaises(ValueError):
            redacao.detalhe(self.root, 'alpha', record['id'])
        self.assertEqual([a['identificador'] for a in self.visao(segundo)['afirmacoes']], antes)
        self.assertEqual(antes, ['AF-alpha-T2-01', 'AF-alpha-T2-02'])

    def test_a_ordem_vem_do_momento_gravado_e_nao_do_nome_do_texto(self):
        """O id do texto é aleatório: a ordem de criação gravada é que vale, então um texto novo nunca passa à frente de um antigo."""
        ids = []
        for n in range(4):
            texto = self.criar(f'Matéria número {n} do caso. Segunda frase da {n}.', titulo=f'Matéria {n}')
            ids.append(self.visao(texto)['afirmacoes'][0]['identificador'])
        self.assertEqual(ids, ['AF-alpha-T2-01', 'AF-alpha-T3-01', 'AF-alpha-T4-01', 'AF-alpha-T5-01'])


class TipoDeEnunciadoTest(Base):
    def test_cada_tipo_se_registra_com_quem_decidiu_e_quando(self):
        for indice, tipo in enumerate(('fato_documentado', 'inferencia', 'opiniao')):
            record = self.classificar(self.record, indice, tipo)
            visao = self.visao(record)['afirmacoes'][indice]
            self.assertEqual((visao['enunciado']['tipo'], visao['enunciado']['atribuicao'], visao['enunciado']['calculo']), (tipo, None, None))
            marca = visao['enunciado']['marca']
            self.assertEqual((marca['autor'], marca['conta_id'], marca['origem_autoria']), ('Rui Castro', 'conta-rui', caderno.AUTORIA_CONTA))
            self.assertRegex(marca['em_utc'], r'^\d{4}-\d{2}-\d{2}T')
            self.assertEqual(visao['faltam_no_enunciado'], [])
            self.record = record

    def test_alegacao_atribuida_exige_quem_disse_e_se_foi_identificado(self):
        record = self.classificar(self.record, 0, 'alegacao_atribuida', atribuicao=ATRIBUICAO)
        self.assertEqual(self.visao(record)['afirmacoes'][0]['enunciado']['atribuicao'], ATRIBUICAO)
        for ruim in (None, {}, {'quem': 'X'}, {**ATRIBUICAO, 'identificada_na_materia': 'sim'}, {**ATRIBUICAO, 'quem': ' '}, {**ATRIBUICAO, 'extra': 1}):
            with self.subTest(atribuicao=ruim), self.assertRaises(ValueError):
                self.classificar(record, 1, 'alegacao_atribuida', atribuicao=ruim)
        sem_onde = self.classificar(record, 1, 'alegacao_atribuida', atribuicao={'quem': 'Prefeito', 'identificada_na_materia': False})
        self.assertEqual(self.visao(sem_onde)['afirmacoes'][1]['enunciado']['atribuicao']['onde'], '')

    def test_calculo_exige_formula_operandos_unidade_e_resultado(self):
        record = self.classificar(self.record, 0, 'calculo', calculo=CALCULO)
        self.assertEqual(self.visao(record)['afirmacoes'][0]['enunciado']['calculo'], CALCULO)
        for ruim in (None, {}, {**CALCULO, 'operandos': []}, {**CALCULO, 'unidade': ''}, {**CALCULO, 'resultado': ' '},
                     {**CALCULO, 'operandos': [{'rotulo': 'x'}]}, {**CALCULO, 'operandos': [{'rotulo': 'x', 'valor': '1', 'peso': 2}]},
                     {**CALCULO, 'operandos': [{'rotulo': 'x', 'valor': '1'}] * 21}):
            with self.subTest(calculo=ruim), self.assertRaises(ValueError):
                self.classificar(record, 1, 'calculo', calculo=ruim)

    def test_atribuicao_e_calculo_so_valem_para_o_tipo_deles(self):
        with self.assertRaisesRegex(ValueError, 'vale só para'):
            self.classificar(self.record, 0, 'fato_documentado', atribuicao=ATRIBUICAO)
        with self.assertRaisesRegex(ValueError, 'vale só para'):
            self.classificar(self.record, 0, 'opiniao', calculo=CALCULO)
        with self.assertRaisesRegex(ValueError, 'Escolha o tipo de enunciado'):
            self.classificar(self.record, 0, 'sentimento')

    def test_reclassificar_troca_o_tipo_e_o_historico_guarda_o_anterior(self):
        record = self.classificar(self.record, 0, 'inferencia')
        record = self.classificar(record, 0, 'fato_documentado')
        self.assertEqual(self.visao(record)['afirmacoes'][0]['enunciado']['tipo'], 'fato_documentado')
        antigos = [e['estado']['afirmacoes'][0].get('dossie') for e in redacao.detalhe(self.root, 'alpha', record['id'])['historico']]
        self.assertEqual([d and d['enunciado']['tipo'] for d in antigos], [None, 'inferencia', 'fato_documentado'])
        with self.assertRaisesRegex(ValueError, 'Nada mudou'):
            self.classificar(record, 0, 'fato_documentado')

    def test_sem_conta_vale_o_autor_declarado_e_a_conta_ignora_o_nome_do_navegador(self):
        local = redacao.classificar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                         afirmacao_id=self.claim(self.record, 0)['id'], tipo='opiniao', autor='Repórter A'), None)
        marca = self.visao(local)['afirmacoes'][0]['enunciado']['marca']
        self.assertEqual((marca['autor'], marca['origem_autoria'], 'conta_id' in marca), ('Repórter A', caderno.AUTORIA_DECLARADA, False))
        com_conta = self.classificar(local, 1, 'opiniao', autor='Nome do navegador')
        self.assertEqual(self.visao(com_conta)['afirmacoes'][1]['enunciado']['marca']['autor'], 'Rui Castro')

    def test_o_que_falta_e_a_contagem_do_resumo(self):
        visao = self.visao(self.record)
        self.assertEqual([a['faltam_no_enunciado'] for a in visao['afirmacoes']], [['tipo_de_enunciado']] * 3)
        self.assertEqual(visao['resumo']['sem_tipo_de_enunciado'], 3)
        visao = self.visao(self.classificar(self.record, 0, 'opiniao'))
        self.assertEqual(visao['resumo']['sem_tipo_de_enunciado'], 2)

    def test_classificar_nao_mexe_na_revisao_humana_nem_nos_vinculos(self):
        record = self.vincular(self.record, 0, [self.link(self.ia())])
        record = self.revisar(record, 0, conta=EDITORA)
        record = self.classificar(record, 0, 'fato_documentado')
        claim = self.visao(record)['afirmacoes'][0]
        self.assertEqual((claim['estado'], claim['revisao_humana']['decisao'], len(claim['evidencias'])), ('revisada_por_humano', 'conferida_no_original', 1))
        record = self.vincular(record, 0, [self.link(self.ia(), suporte='parcial')])
        self.assertEqual(self.visao(record)['afirmacoes'][0]['enunciado']['tipo'], 'fato_documentado', 'trocar o vínculo não apaga o tipo')

    def test_frase_alterada_perde_o_tipo_e_a_justificativa_e_a_identica_os_mantem(self):
        record = self.classificar(self.record, 0, 'fato_documentado')
        record = self.classificar(record, 1, 'inferencia')
        record = self.justificar(record, 1, {'tipo': 'fato_notorio', 'motivo': 'Conhecido de todos.'})
        novo = redacao.nova_versao(self.root, self.base(id=record['id'], anterior_sha256=record['sha256'],
                                                        texto='A fonte declara valor 12. O valor foi pago em 2022. A obra parou em março.'))
        visao = self.visao(novo)['afirmacoes']
        self.assertEqual(visao[0]['enunciado']['tipo'], 'fato_documentado', 'a idêntica mantém')
        self.assertEqual((visao[1]['enunciado'], visao[1]['justificativa'], visao[1]['faltam_no_enunciado']), (None, None, ['tipo_de_enunciado']))


class JustificativaTest(Base):
    def test_a_justificativa_tem_tipo_motivo_autoria_e_hora(self):
        record = self.justificar(self.record, 2, {'tipo': 'fonte_protegida', 'motivo': 'Fonte pediu proteção; documento sob guarda do editor.'})
        justificativa = self.visao(record)['afirmacoes'][2]['justificativa']
        self.assertEqual((justificativa['tipo'], justificativa['motivo'], justificativa['marca']['autor'], justificativa['marca']['conta_id']),
                         ('fonte_protegida', 'Fonte pediu proteção; documento sob guarda do editor.', 'Ana Lima', 'conta-ana'))
        self.assertRegex(justificativa['marca']['em_utc'], r'^\d{4}-\d{2}-\d{2}T')
        self.assertIsNone(self.visao(record)['afirmacoes'][0]['justificativa'])

    def test_os_quatro_tipos_e_a_recusa_do_resto(self):
        for indice, tipo in enumerate(('fonte_protegida', 'fato_notorio', 'opiniao')):
            self.record = self.justificar(self.record, indice, {'tipo': tipo, 'motivo': 'Motivo.'})
        self.record = self.justificar(self.record, 0, {'tipo': 'entrevista_gravada_sob_guarda', 'motivo': 'Gravada e guardada.'})
        for ruim in ({'tipo': 'porque_sim', 'motivo': 'x'}, {'tipo': 'fato_notorio'}, {'tipo': 'fato_notorio', 'motivo': ' '},
                     {'tipo': 'fato_notorio', 'motivo': 'x' * 501}, {'tipo': 'fato_notorio', 'motivo': 'x', 'extra': 1}, 'texto'):
            with self.subTest(justificativa=ruim), self.assertRaises(ValueError):
                self.justificar(self.record, 1, ruim)

    def test_retirar_a_justificativa_e_nada_a_retirar_e_recusado(self):
        record = self.justificar(self.record, 0, {'tipo': 'fato_notorio', 'motivo': 'Notório.'})
        record = self.justificar(record, 0, None)
        self.assertIsNone(self.visao(record)['afirmacoes'][0]['justificativa'])
        with self.assertRaisesRegex(ValueError, 'não tem justificativa'):
            self.justificar(record, 0, None)

    def test_justificativa_nova_em_afirmacao_com_suporte_documental_e_recusada_e_a_retirada_sempre_vale(self):
        """Coruja: a justificativa do editor é para a afirmação sem documento. A que já existia pode ser retirada depois que a afirmação ganha documento."""
        record = self.justificar(self.record, 0, {'tipo': 'fato_notorio', 'motivo': 'Notório.'})  # sem documento: vale
        record = self.vincular(record, 0, [self.link(self.ia('E001'))])  # agora a afirmação tem documento
        self.assertEqual(self.visao(record)['afirmacoes'][0]['justificativa']['tipo'], 'fato_notorio', 'a antiga continua lá')
        from erros import codigo_de
        for nova in ({'tipo': 'opiniao', 'motivo': 'Outra.'}, {'tipo': 'fato_notorio', 'motivo': 'Notório.'}):
            with self.subTest(nova=nova), self.assertRaisesRegex(ValueError, 'vale só para afirmação sem suporte documental') as capturado:
                self.justificar(record, 0, nova)
            self.assertEqual(codigo_de(str(capturado.exception))[0], 'justificativa_com_suporte_documental')
        record = self.justificar(record, 0, None)  # a retirada é sempre aceita
        self.assertIsNone(self.visao(record)['afirmacoes'][0]['justificativa'])
        with self.assertRaisesRegex(ValueError, 'vale só para afirmação sem suporte documental'):
            self.justificar(record, 0, {'tipo': 'opiniao', 'motivo': 'De novo.'})
        # a afirmação sem documento continua justificável
        self.assertEqual(self.visao(self.justificar(record, 1, {'tipo': 'opiniao', 'motivo': 'Análise.'}))['afirmacoes'][1]['justificativa']['tipo'], 'opiniao')

    def test_justificar_e_classificar_nao_se_atropelam(self):
        record = self.classificar(self.record, 0, 'opiniao')
        record = self.justificar(record, 0, {'tipo': 'opiniao', 'motivo': 'É análise do repórter.'})
        record = self.classificar(record, 0, 'inferencia')
        claim = self.visao(record)['afirmacoes'][0]
        self.assertEqual((claim['enunciado']['tipo'], claim['justificativa']['tipo']), ('inferencia', 'opiniao'))


class RotasTest(Base):
    def test_as_duas_rotas_devolvem_a_conferencia_e_so_aceitam_os_campos_da_lista_branca(self):
        corpo = self.base(id=self.record['id'], anterior_sha256=self.record['sha256'], afirmacao_id=self.claim(self.record, 0)['id'], tipo='opiniao')
        visao = rotas_redacao.executar(self.root, 'redacao-classificar', corpo, REPORTER)
        self.assertEqual(visao['afirmacoes'][0]['enunciado']['tipo'], 'opiniao')
        self.assertEqual(visao['afirmacoes'][0]['identificador'], 'AF-alpha-01')
        corpo2 = self.base(id=visao['id'], anterior_sha256=visao['sha256'], afirmacao_id=self.claim(self.record, 0)['id'],
                           justificativa={'tipo': 'opiniao', 'motivo': 'Análise.'})
        self.assertEqual(rotas_redacao.executar(self.root, 'redacao-justificar', corpo2, EDITORA)['afirmacoes'][0]['justificativa']['tipo'], 'opiniao')
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_redacao.executar(self.root, 'redacao-classificar', {**corpo, 'revisao': {}}, REPORTER)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_redacao.executar(self.root, 'redacao-justificar', {**corpo2, 'tipo': 'opiniao'}, EDITORA)

    def test_repetir_a_mesma_tentativa_nao_duplica(self):
        corpo = self.base(id=self.record['id'], anterior_sha256=self.record['sha256'], afirmacao_id=self.claim(self.record, 0)['id'], tipo='opiniao')
        primeira = redacao.classificar(self.root, corpo, REPORTER)
        segunda = redacao.classificar(self.root, corpo, REPORTER)
        self.assertEqual(primeira['sha256'], segunda['sha256'])
        self.assertEqual(len(redacao.detalhe(self.root, 'alpha', self.record['id'])['historico']), len(primeira['historico']))


if __name__ == '__main__':
    unittest.main()
