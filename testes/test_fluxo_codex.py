"""Mandatory workflow and canonical database publication; synthetic agent only."""
import json
from unittest.mock import patch
import unittest

import test_codex_integracao as fixture
from agente_fluxo_fixture import aguardar_fim, entrega, esperar, completar
from codex_apuracao import REFERENCIA_INVALIDA
from comum import ler_json, sha256
from indice_achados import catalogo, consultar, verificar


class FluxoAutomaticoTest(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        # The fixture runs on this test, so its cleanups (threads, manager, temporary folder)
        # are registered here and their errors are reported, as in ContinuarDocumentosTest.
        fixture.CodexIntegrationTest.setUp(self)
        self.fx = self
        self.identifier = self.fx.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}

    def tool(self, args):
        return self.manager.ferramenta(self.identifier, args)[0]

    def wait_stage(self, stage, attempt=1):
        esperar(lambda: self.manager.eventos(self.identifier)['conversa'].get('etapa') == stage
                and self.ctx['meta'].get('tentativa_etapa') == attempt and self.ctx['meta'].get('turn_id'))

    def end(self):
        turn = self.ctx['meta']['turn_id']
        self.manager.rpc.emit('item/completed', {'item': {'id': 'raw-' + turn,
            'type': 'agentMessage', 'phase': 'final_answer', 'text': 'Mensagem provisória da fixture.'}})
        self.manager.rpc.emit('turn/completed', {'turn': {'id': turn, 'status': 'completed'}})

    def step(self, stage, payload=None):
        self.wait_stage(stage)
        raw = entrega(stage, self.tool, self.refs) if payload is None else payload
        self.tool({'acao': 'guardar', 'etapa': stage, 'texto': raw if isinstance(raw, str) else json.dumps(raw)})
        self.end()

    def through(self, stage):
        for name in ('inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese'):
            self.step(name)
            if name == stage:
                return

    def terminal(self):
        aguardar_fim(self.manager, self.identifier)

    def test_complemento_publica_e_verifica_banco_sem_alterar_primeira_rodada(self):
        completar(self.manager, self.identifier)
        first = self.ctx['run']
        hashes = {str(p.relative_to(first)): sha256(p) for p in first.rglob('*') if p.is_file()}
        self.manager.rpc.ready.clear()
        self.fx.start(conversa=self.identifier, pergunta='Complemento técnico sintético.')
        completar(self.manager, self.identifier)
        self.assertEqual(self.ctx['meta']['rodadas'], ['R001', 'R002'])
        for run in ('R001', 'R002'):
            report = ler_json(self.root / f'execucoes/alpha/{run}/saidas/codex_execucao.json')
            self.assertEqual(report['estado'], 'concluido')
            self.assertEqual(report['etapas_sem_registro'], [])
            self.assertEqual(report['publicacao_achados']['estado'], 'verificado')
            self.assertEqual(catalogo(self.root, 'alpha', run)['revisoes'], ['r1_busca', 'r2_revisao', 'r3_sintese'])
            self.assertEqual(verificar(self.root, 'alpha', run, 'r3_sintese', 'g1')['achados'], 1)
            data = consultar(self.root, 'alpha', run, 'r3_sintese', 'g1')
            self.assertTrue(data)
        self.assertTrue(all(sha256(first / p) == digest for p, digest in hashes.items()))
        events = self.ctx['events']
        self.assertEqual(sum(e['tipo'] == 'pergunta' for e in events), 2)
        self.assertEqual(sum(e['tipo'] == 'publicacao' for e in events), 2)

    def test_resposta_sem_entrega_tenta_corrigir_e_nunca_conclui_silenciosamente(self):
        self.wait_stage('inventario')
        self.end()
        self.wait_stage('inventario', 2)
        self.assertIn('sem uma entrega validada', self.manager.rpc.calls[-1][1]['input'][0]['text'])
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'incompleto')
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['estado'], 'nao_produzidos')
        self.assertFalse(any(e['tipo'] == 'resposta' and e['dados'].get('publicada') for e in self.ctx['events']))
        self.assertEqual(sum(m == 'turn/start' for m, _ in self.manager.rpc.calls), 2)

    def test_geracao_invalida_preservada_e_corrigida_na_mesma_rodada(self):
        self.through('busca')
        self.wait_stage('geracao_inicial')
        correct = entrega('geracao_inicial', self.tool, self.refs)
        invalid = json.loads(correct)
        invalid['achados'][0]['evidencias'][0]['trecho'] = 'Trecho inexistente na fonte.'
        with self.assertRaisesRegex(ValueError, 'Trecho literal'):
            self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps(invalid)})
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], [])
        self.end()
        self.wait_stage('geracao_inicial', 2)
        self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': correct})
        self.end()
        self.step('revisao'); self.step('sintese'); self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido')
        self.assertEqual(self.ctx['meta']['rodadas'], ['R001'])
        self.assertEqual(len(list((self.ctx['run'] / 'saidas').glob('codex_tentativa_geracao_inicial_*.json'))), 2)

    def test_revisao_exige_fonte_reaberta_e_recusa_aprovacao_humana_inventada(self):
        self.through('geracao_inicial')
        self.wait_stage('revisao')
        payload = {'texto': 'Revisão', 'revisoes': [{'achado_id': 'A001', 'suporte': 'sustentado',
                   'motivo': 'Fixture', 'limitacoes': 'Fixture', 'acao': 'manter'}]}
        with self.assertRaisesRegex(ValueError, 'Reabra'):
            self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(payload)})
        payload['conferencias_humanas'] = [{'aprovado': True}]
        with self.assertRaisesRegex(ValueError, 'Campos não autorizados'):
            self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(payload)})
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        self.manager.cancelar(self.identifier); self.terminal()

    def test_sintese_nao_promove_suporte_parcial(self):
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        raw['revisoes'][0].update(suporte='parcial', acao='pendencia')
        self.step('revisao', raw)
        self.wait_stage('sintese')
        with self.assertRaisesRegex(ValueError, 'última revisão sustentado'):
            self.tool({'acao': 'guardar', 'etapa': 'sintese', 'texto': entrega('sintese', self.tool, self.refs)})
        self.step('sintese', {'texto': 'Insuficiência de suporte para apresentar o achado como sustentado.',
            'destinos': [{'achado_id': 'A001', 'destino': 'pendencia', 'motivo': 'Suporte parcial.'}]})
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido')
        self.assertIsNotNone(self.ctx['pipeline'].publication)

    def test_falha_indexacao_recusa_conclusao_e_preserva_revisoes(self):
        with patch('fluxo_codex.indice_achados.construir', side_effect=OSError('Fixture: falha de disco')) as build:
            completar(self.manager, self.identifier)
        self.assertEqual(self.ctx['meta']['estado'], 'erro')
        self.assertEqual(build.call_count, 2)
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca', 'r2_revisao', 'r3_sintese'])
        self.assertFalse(any(e['tipo'] == 'publicacao' for e in self.ctx['events']))
        self.assertFalse(any(e['tipo'] == 'resposta' and e['dados'].get('publicada') for e in self.ctx['events']))

    def test_finalizacao_idempotente_nao_duplica_revisoes_nem_indices(self):
        completar(self.manager, self.identifier)
        path = self.ctx['run'] / 'saidas/achados/indices/g1/achados.sqlite'
        digest = sha256(path)
        first = self.ctx['pipeline'].finalize()
        self.assertEqual(first, self.ctx['pipeline'].finalize())
        self.assertEqual(sha256(path), digest)
        self.assertEqual(len(catalogo(self.root, 'alpha', 'R001')['indices']), 1)

    def test_erro_de_busca_nao_e_aceito_como_busca_sem_resultados(self):
        self.through('plano'); self.wait_stage('busca')
        result = self.tool({'acao': 'buscar', 'consulta': '"aspa aberta', 'modo': 'fts'})
        self.assertEqual(result['estado'], 'erro_consulta')
        with self.assertRaisesRegex(ValueError, 'ao menos uma busca real'):
            self.tool({'acao': 'guardar', 'etapa': 'busca', 'texto': 'Relatório da tentativa com erro.'})
        self.manager.cancelar(self.identifier); self.terminal()

    def test_insuficiencia_publica_conjunto_vazio_revisado(self):
        self.through('busca')
        self.step('geracao_inicial', {'texto': 'Sem achados com suporte para a pergunta sintética.', 'achados': []})
        self.step('revisao', {'texto': 'Insuficiência revisada pela IA, sem fontes adicionais.', 'revisoes': []})
        self.step('sintese', {'texto': 'Insuficiência de evidências para responder à pergunta.', 'destinos': []})
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido')
        self.assertEqual(verificar(self.root, 'alpha', 'R001', 'r3_sintese', 'g1')['achados'], 0)

    def test_correcao_cria_versao_e_revisao_proprias(self):
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        raw['revisoes'][0].update(suporte='parcial', acao='corrigir', correcao={
            'redacao': 'A fonte declara, no teste sintético, o valor 123.', 'natureza': 'alegacao_atribuida',
            'limitacoes': 'Declaração sintética.', 'suporte': 'sustentado', 'motivo': 'A nova redação mantém a atribuição.'})
        self.step('revisao', raw)
        self.step('sintese', {'texto': '[A001@v2] A fonte declara o valor 123. [fonte:' + self.refs['hit']['referencia'] + ']',
            'destinos': [{'achado_id': 'A001', 'destino': 'incluido', 'motivo': 'Versão corrigida revisada.'}]})
        self.terminal()
        from registros_achados import carregar
        initial, _ = carregar(self.root, 'alpha', 'R001', 'r1_busca')
        final, _ = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        self.assertEqual(len(initial['achados'][0]['versoes']), 1)
        self.assertEqual(len(final['achados'][0]['versoes']), 2)
        self.assertEqual([(r['versao'], r['suporte']) for r in final['revisoes_assistidas']], [(1, 'parcial'), (2, 'sustentado')])
        self.assertEqual(final['conferencias_humanas'], [])

    # The refusals of a review item (Maestro, 18/12/2026, a real round with Haiku: the list of evidences went into
    # correcao.suporte in the three attempts, under a refusal that named no finding and no field). Each names the
    # finding, the field and the values it accepts; the value received, the model's text, goes neither back to the model
    # nor to the server's log.
    RECEBIDO = 'E001, E002, E003 VALOR-DO-MODELO'
    SUPORTES = 'sustentado, parcial, nao_sustentado ou ilegivel'

    def recusa(self, raw):
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(raw)})
        texto = str(recusa.exception)
        for valor in (self.RECEBIDO, 'VALOR-DO-MODELO', 'E001'):
            self.assertNotIn(valor, texto)
        return texto

    def test_recusa_de_suporte_ou_acao_nomeia_achado_campo_e_valores_sem_o_recebido(self):
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        raw['revisoes'][0]['suporte'] = self.RECEBIDO
        self.assertEqual(self.recusa(raw), f'Revisão de A001: em suporte, use {self.SUPORTES}. Evidência nova vai em '
                                           'evidencias_adicionais do item, nunca em suporte.')
        raw['revisoes'][0].update(suporte='sustentado', acao='VALOR-DO-MODELO')
        self.assertEqual(self.recusa(raw), 'Revisão de A001: em acao, use manter, corrigir, retirar ou pendencia.')
        raw['revisoes'][0]['suporte'] = ['E001', 'E002']
        texto = self.recusa(raw)
        self.assertIn(f'em suporte, use {self.SUPORTES}; em acao, use manter, corrigir, retirar ou pendencia.', texto)
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        self.manager.cancelar(self.identifier); self.terminal()

    def test_recusa_da_correcao_nomeia_achado_campo_e_valores_sem_o_recebido_ate_o_log(self):
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        raw['revisoes'][0].update(suporte='parcial', acao='corrigir', correcao={
            'redacao': 'A fonte declara, no teste sintético, o valor 123.', 'natureza': 'alegacao_atribuida',
            'limitacoes': 'Declaração sintética.', 'suporte': self.RECEBIDO, 'motivo': 'Fixture.'})
        self.assertEqual(self.recusa(raw), f'Revisão de A001: em correcao.suporte, use {self.SUPORTES}. As evidências já '
                         'vinculadas a A001 passam sozinhas para a versão corrigida; evidência nova vai em '
                         'evidencias_adicionais do item, nunca em suporte.')
        raw['revisoes'][0]['correcao'].update(natureza='VALOR-DO-MODELO', suporte='sustentado')
        self.assertEqual(self.recusa(raw), 'Revisão de A001: em correcao.natureza, use declaracao_documental, '
                                           'alegacao_atribuida, inferencia ou pendencia.')
        raw['revisoes'][0]['correcao']['suporte'] = self.RECEBIDO
        texto = self.recusa(raw)
        self.assertIn('em correcao.natureza, use declaracao_documental, alegacao_atribuida, inferencia ou pendencia; '
                      f'em correcao.suporte, use {self.SUPORTES}.', texto)
        # The next attempt tells the model the same refusal, and the server's log has it, without the value received.
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.end()
            self.wait_stage('revisao', 2)
        self.assertIn('Corrija a falha anterior: ' + texto, self.manager.rpc.calls[-1][1]['input'][0]['text'])
        falha = [linha for linha in registro.output if 'falha da conversa' in linha]
        self.assertEqual(len(falha), 1)
        self.assertIn(texto, falha[0])
        self.assertNotIn('E001', falha[0])
        self.assertFalse([linha for linha in registro.output if 'VALOR-DO-MODELO' in linha])
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        self.manager.cancelar(self.identifier); self.terminal()

    def test_forma_errada_do_item_da_correcao_e_da_evidencia_tem_frase_propria_sem_o_recebido(self):
        """R1 of the Coruja on 1c0b6b4b: what is not an object where an object goes was refused with the text of an
        AttributeError (or of a TypeError). Each case has its sentence: the place and the form, never the value."""
        self.through('busca'); self.wait_stage('geracao_inicial')
        correta = entrega('geracao_inicial', self.tool, self.refs)
        geracao = json.loads(correta)
        geracao['achados'][0]['evidencias'] = [self.RECEBIDO]
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps(geracao)})
        self.assertEqual(str(recusa.exception),
                         'A001 (item 1 de achados), evidência 1: cada evidência é um objeto no formato pedido nesta etapa.')
        self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': correta})
        self.end()
        self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        item = raw['revisoes'][0]
        formato = 'um objeto no mesmo formato das evidências da geração inicial; as já vinculadas a A001 continuam ' \
                  'vinculadas e não precisam ser repetidas.'
        casos = (
            ([self.RECEBIDO], 'Item 1 de revisoes: cada revisão é um objeto com achado_id, suporte, motivo, limitacoes e acao.'),
            ([{**item, 'achado_id': ['A001', self.RECEBIDO]}],
             'Item 1 de revisoes: achado_id é o id de um achado publicado, como A001.'),
            ([{**item, 'acao': 'corrigir', 'correcao': self.RECEBIDO}],
             'Revisão de A001: correcao é um objeto com redacao, natureza, limitacoes, suporte e motivo.'),
            ([{**item, 'evidencias_adicionais': self.RECEBIDO}],
             'Revisão de A001: evidencias_adicionais é uma lista de evidências novas, cada uma ' + formato),
            ([{**item, 'evidencias_adicionais': ['E001', self.RECEBIDO]}],
             'Revisão de A001, item 1 de evidencias_adicionais: cada evidência nova é ' + formato),
            ([{**item, 'evidencias_adicionais': [{'referencia': [self.RECEBIDO]}]}],
             'A evidência adicional 1 da revisão de A001 traz referência não reconhecida nesta rodada: copie a referencia do '
             'resultado de ler (numa evidência visual, do resultado de imagem).'))
        for revisoes, esperada in casos:
            with self.subTest(esperada=esperada[:45]):
                self.assertEqual(self.recusa({**raw, 'revisoes': revisoes}), esperada)
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        self.manager.cancelar(self.identifier); self.terminal()

    def test_evidencia_dentro_da_correcao_e_recusada_e_campo_extra_inofensivo_passa(self):
        """R2 of the Coruja on 1c0b6b4b: evidence inside correcao was accepted and dropped without a word. It is refused,
        pointing to evidencias_adicionais of the item; an empty evidence field and any other extra field still pass, and
        the evidence moved to the item is published and linked to the corrected version."""
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        extra = json.loads(entrega('geracao_inicial', self.tool, self.refs))['achados'][0]['evidencias'][0]
        extra.update(trecho=self.refs['hit']['trecho'].splitlines()[1], papel='contexto', justificativa='Contexto sintético.')
        correcao = {'redacao': 'A fonte declara, no teste sintético, o valor 123.', 'natureza': 'alegacao_atribuida',
                    'limitacoes': 'Declaração sintética.', 'suporte': 'sustentado', 'motivo': 'A nova redação mantém a atribuição.'}
        raw['revisoes'][0].update(suporte='parcial', acao='corrigir',
                                  correcao={**correcao, 'evidencias_adicionais': [extra], 'evidencias': ['E001']})
        texto = self.recusa(raw)
        self.assertEqual(texto, 'Revisão de A001: correcao não leva evidencias_adicionais nem evidencias; evidência nova vai '
                                'em evidencias_adicionais do item, fora de correcao, e as já vinculadas a A001 passam sozinhas '
                                'para a versão corrigida.')
        for valor in (extra['trecho'], extra['referencia']):
            self.assertNotIn(valor, texto)
        raw['revisoes'][0]['correcao'] = {**correcao, 'evidencias': [], 'observacao': 'Campo extra inofensivo.'}
        raw['revisoes'][0]['evidencias_adicionais'] = [extra]
        self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(raw)})
        self.end()
        self.step('sintese', {'texto': '[A001@v2] A fonte declara o valor 123. [fonte:' + self.refs['hit']['referencia'] + ']',
            'destinos': [{'achado_id': 'A001', 'destino': 'incluido', 'motivo': 'Versão corrigida revisada.'}]})
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido')
        from registros_achados import carregar
        final, _ = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        self.assertEqual(len(final['evidencias']), 2)
        self.assertEqual({v['evidencia_id'] for v in final['vinculos'] if v['achado_id'] == 'A001' and v['versao'] == 2},
                         {'E001', 'E002'})

    # The publication refused a review sustentado or parcial without a link of papel suporte in a sentence that named
    # neither the finding nor the reason (Maestro, 18/12/2026, the real campaign with Haiku: a documentary declaration
    # linked only to contradicao and contexto, kept sustentado or parcial attempt after attempt).
    SEM_PAPEL_SUPORTE = ('Revisão de A001: suporte sustentado ou parcial exige ao menos uma evidência com papel suporte '
                         'vinculada a A001, e A001 {tem}. Use suporte nao_sustentado com acao retirar ou pendencia, ou '
                         'anexe em evidencias_adicionais uma evidência com papel suporte, cujo trecho sustente a redação.{contexto}')
    # R1 of the Agulha on e8c7f03c: with a passage as contexto, the first refusal already says it does not count again
    # (the Maestro's sentence, with the limit of almost all of it).
    # R1 of the Agulha on 1505bf0f: when the context's passage is already the sentence, the larger passage or the honest exit.
    CONTEXTO_NAO_VALE = (' Um trecho já vinculado a A001 como contexto (ou quase todo ele) não vale de novo como suporte: cite '
                         'só a frase que sustenta; se ela é esse mesmo trecho, cite um trecho maior que a traga junto do que '
                         'vem com ela, ou use {campo} nao_sustentado.')

    def ate_a_revisao(self, natureza, papeis, pagina=False):
        """A001 generated with the fixture's evidence once for each papel (none: no evidence); the review's delivery.
        With ``pagina``, the evidence's excerpt is the whole passage read, not its first line."""
        for etapa in ('inventario', 'plano', 'busca'):
            self.step(etapa)
        geracao = json.loads(entrega('geracao_inicial', self.tool, self.refs))
        evidencia = geracao['achados'][0]['evidencias'][0]
        if pagina:
            evidencia['trecho'] = self.refs['hit']['trecho']
        geracao['achados'][0].update(natureza=natureza, evidencias=[{**evidencia, 'papel': p} for p in papeis])
        self.step('geracao_inicial', geracao)
        self.wait_stage('revisao')
        return evidencia, json.loads(entrega('revisao', self.tool, self.refs))

    def test_suporte_sem_evidencia_de_papel_suporte_e_recusado_antes_de_publicar(self):
        """Before publishing, naming the finding, what it has and the ways out; the corrected version too. An evidence of
        papel suporte added in the same review counts, and then the review is published."""
        evidencia, raw = self.ate_a_revisao('declaracao_documental', ('contexto',))
        nova = {**evidencia, 'trecho': self.refs['hit']['trecho'].splitlines()[1]}
        contradicao = {**nova, 'papel': 'contradicao', 'justificativa': 'Contradição sintética.'}
        item = self.SEM_PAPEL_SUPORTE.format(tem='só tem evidências de contradição ou contexto',
                                             contexto=self.CONTEXTO_NAO_VALE.format(campo='suporte'))
        for suporte, adicionais in (('sustentado', []), ('parcial', []), ('parcial', [contradicao])):
            with self.subTest(suporte=suporte, adicionais=len(adicionais)):
                raw['revisoes'][0].update(suporte=suporte, evidencias_adicionais=adicionais)
                self.assertEqual(self.recusa(raw), item)
        raw['revisoes'][0].update(suporte='nao_sustentado', acao='corrigir', evidencias_adicionais=[], correcao={
            'redacao': 'A fonte sintética traz o valor 123 só como contexto.', 'natureza': 'declaracao_documental',
            'limitacoes': 'Sintético.', 'suporte': 'parcial', 'motivo': 'Redação mais estreita.'})
        self.assertEqual(self.recusa(raw), (
            'Revisão de A001: correcao.suporte sustentado ou parcial exige ao menos uma evidência com papel suporte '
            'vinculada a A001, e A001 só tem evidências de contradição ou contexto; a versão corrigida leva as mesmas '
            'evidências. Use correcao.suporte nao_sustentado, ou anexe em evidencias_adicionais do item uma evidência '
            'com papel suporte, cujo trecho sustente a nova redação.' + self.CONTEXTO_NAO_VALE.format(campo='correcao.suporte')))
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        # An evidence of papel suporte added in this review counts: the review is published and the round concludes.
        del raw['revisoes'][0]['correcao']
        raw['revisoes'][0].update(suporte='sustentado', acao='manter', evidencias_adicionais=[
            {**nova, 'papel': 'suporte', 'justificativa': 'A passagem sustenta a redação.'}])
        self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(raw)})
        self.end()
        self.step('sintese')
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))
        from registros_achados import carregar
        final, _ = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        self.assertEqual({(v['evidencia_id'], v['papel']) for v in final['vinculos']},
                         {('E001', 'contexto'), ('E002', 'suporte')})

    # R2 of the Agulha on the prevention (18/12/2026): the passage linked as contexto, attached again as suporte, passed
    # the check above (fluxo_codex.mesmo_trecho_como_contexto). Another passage of the same reading as suporte is
    # published (test_suporte_sem_evidencia_de_papel_suporte_e_recusado_antes_de_publicar).
    MESMO_TRECHO_NA_REVISAO = ('Revisão de A001: uma evidência adicional com papel suporte repete um trecho já vinculado a '
                               'A001 como contexto (ou quase todo ele). Suporte é o trecho que sustenta a redação; o que só '
                               'situa fica só como contexto. Cite só a frase que sustenta; se ela é esse mesmo trecho, cite um '
                               'trecho maior que a traga junto do que vem com ela; se nenhum trecho sustenta a redação, use '
                               'suporte nao_sustentado com acao retirar ou pendencia.')
    DUAS_SAIDAS = ('cite um trecho maior que a traga junto do que vem com ela', 'nao_sustentado')

    def test_trecho_de_contexto_anexado_de_novo_como_suporte_e_recusado(self):
        """R1 of the Agulha on e8c7f03c: the model that only got the role wrong heard the first refusal, attached the same
        passage and heard a second one; the first now says it. One character less is a piece of the same passage."""
        evidencia, raw = self.ate_a_revisao('declaracao_documental', ('contexto',))
        raw['revisoes'][0].update(suporte='sustentado')
        primeira = self.recusa(raw)
        self.assertTrue(primeira.endswith(self.CONTEXTO_NAO_VALE.format(campo='suporte')))
        mesma = {**evidencia, 'papel': 'suporte', 'justificativa': 'A passagem sustenta a redação.'}
        for trecho in (evidencia['trecho'], evidencia['trecho'][:-1], evidencia['trecho'][1:]):
            with self.subTest(trecho=len(trecho)):
                raw['revisoes'][0].update(evidencias_adicionais=[{**mesma, 'trecho': trecho}])
                self.assertEqual(self.recusa(raw), self.MESMO_TRECHO_NA_REVISAO)
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        # R1 of the Agulha on 1505bf0f: the context is one line, the sentence itself; both refusals bring the two ways out,
        # and the larger passage (the line and the next one) is published and the round concludes.
        for recusa in (primeira, self.MESMO_TRECHO_NA_REVISAO):
            for saida in self.DUAS_SAIDAS:
                self.assertIn(saida, recusa)
        maior = '\n'.join(self.refs['hit']['trecho'].splitlines()[:2])
        self.assertTrue(maior.startswith(evidencia['trecho']) and len(maior) > len(evidencia['trecho']))
        raw['revisoes'][0]['evidencias_adicionais'] = [{**mesma, 'trecho': maior}]
        self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(raw)})
        self.end()
        self.step('sintese')
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_frase_que_sustenta_dentro_da_pagina_de_contexto_passa(self):
        """The Maestro's decision on 7c68fb68: the passage read whole as contexto, and one of its lines as support, passes;
        the whole passage less one character does not."""
        evidencia, raw = self.ate_a_revisao('declaracao_documental', ('contexto',), pagina=True)
        pagina, linha = evidencia['trecho'], evidencia['trecho'].splitlines()[1]
        self.assertLess(100 * len(' '.join(linha.split())), 80 * len(' '.join(pagina.split())))
        apoio = {**evidencia, 'papel': 'suporte', 'justificativa': 'A linha sustenta a redação.'}
        raw['revisoes'][0].update(suporte='sustentado', evidencias_adicionais=[{**apoio, 'trecho': pagina[:-1]}])
        self.assertEqual(self.recusa(raw), self.MESMO_TRECHO_NA_REVISAO)
        raw['revisoes'][0]['evidencias_adicionais'] = [{**apoio, 'trecho': linha}]
        self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(raw)})
        self.end()
        self.step('sintese')
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_mesmo_trecho_como_contexto_e_suporte_na_geracao_e_recusado(self):
        for etapa in ('inventario', 'plano', 'busca'):
            self.step(etapa)
        self.wait_stage('geracao_inicial')
        geracao = json.loads(entrega('geracao_inicial', self.tool, self.refs))
        evidencia = geracao['achados'][0]['evidencias'][0]
        for papeis in (('contexto', 'suporte'), ('suporte', 'contexto')):
            with self.subTest(papeis=papeis):
                geracao['achados'][0]['evidencias'] = [{**evidencia, 'papel': p} for p in papeis]
                with self.assertRaises(ValueError) as recusa:
                    self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps(geracao)})
                self.assertEqual(str(recusa.exception), (
                    'A001 (item 1 de achados): o trecho de uma evidência de suporte é o de uma evidência de contexto (ou quase '
                    'todo ele). Suporte é o trecho que sustenta a redação; o que só situa fica só como contexto. Cite só a '
                    'frase que sustenta; se ela é esse mesmo trecho, cite um trecho maior que a traga junto do que vem com '
                    'ela; se nenhum trecho sustenta a redação, a natureza é pendencia.'))
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], [])
        self.manager.cancelar(self.identifier); self.terminal()

    def test_suporte_de_achado_sem_evidencia_vinculada_e_recusado_antes_de_publicar(self):
        _, raw = self.ate_a_revisao('pendencia', ())
        raw['revisoes'][0].update(suporte='parcial', acao='pendencia')
        self.assertEqual(self.recusa(raw), self.SEM_PAPEL_SUPORTE.format(tem='não tem evidência vinculada', contexto=''))
        self.assertEqual(catalogo(self.root, 'alpha', 'R001')['revisoes'], ['r1_busca'])
        self.manager.cancelar(self.identifier); self.terminal()

    def test_campo_nao_autorizado_diz_o_nome_util_e_nunca_a_chave_longa(self):
        """V1 of the Coruja on 1e79e965 (Maestro, 18/12/2026): the refusal of the fields a stage does not take joined the
        top-level keys the model wrote, and a long one went whole to the state and the second attempt's request (and cut,
        to the model, the warning and the log). A name in the shape of a field is still said, as evidencias_adicionais at
        the top of the review in the real campaign; any other is only counted, with the fields the stage takes."""
        self.through('busca'); self.wait_stage('geracao_inicial')
        geracao = json.loads(entrega('geracao_inicial', self.tool, self.refs))
        longa = 'VALOR-DO-MODELO ' + 'trecho do documento\n' * 1000
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps(
                {**geracao, longa: 1, 'evidencias_adicionais': [], 'Evidencias': [], 'nota_2': ''})})
        texto = str(recusa.exception)
        self.assertEqual(texto, 'Campos não autorizados na entrega estruturada: evidencias_adicionais e mais 3 campos; '
                                'nesta etapa, a entrega leva só achados e texto.')
        with self.assertLogs('vlado.conversas', 'WARNING') as registro:
            self.end()
            self.wait_stage('geracao_inicial', 2)
        self.assertEqual(len([linha for linha in registro.output if 'falha da conversa' in linha and texto in linha]), 1)
        self.assertFalse([linha for linha in registro.output if 'VALOR-DO-MODELO' in linha])
        pedido = self.manager.rpc.calls[-1][1]['input'][0]['text']
        self.assertIn('Corrija a falha anterior: ' + texto, pedido)
        self.assertNotIn('VALOR-DO-MODELO', pedido)
        estado = self.ctx['pipeline'].state_path.read_text(encoding='utf-8')
        self.assertEqual(json.loads(estado)['ultima_falha'], texto)
        self.assertNotIn('VALOR-DO-MODELO', estado)
        # More names in the shape of a field than are said: the first ones in order, then how many more; and only one,
        # with nothing else in the shape of a field.
        varios = {f'campo_{letra}': 1 for letra in 'abcdefghij'}
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps({**geracao, **varios})})
        self.assertEqual(str(recusa.exception), 'Campos não autorizados na entrega estruturada: campo_a, campo_b, campo_c, '
                         'campo_d, campo_e, campo_f, campo_g, campo_h e mais 2 campos; nesta etapa, a entrega leva só '
                         'achados e texto.')
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps({**geracao, longa: 1})})
        self.assertEqual(str(recusa.exception), 'Campos não autorizados na entrega estruturada: 1 campo; nesta etapa, a '
                                                'entrega leva só achados e texto.')
        self.tool({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': json.dumps(geracao)})
        self.end()
        # The review: evidencias_adicionais at the top, as in the real campaign, is still said by name, as before.
        self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps({**raw, 'evidencias_adicionais': []})})
        # R2-F of the Coruja on 2c8d873d: in the review, a field of evidence at the top gets where evidence goes.
        self.assertEqual(str(recusa.exception), 'Campos não autorizados na entrega estruturada: evidencias_adicionais. '
                         'Evidência nova vai em evidencias_adicionais, dentro do item de cada achado em revisoes, nunca no '
                         'primeiro nível.')
        with self.assertRaises(ValueError) as recusa:
            self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps({**raw, 'outro': 1})})
        self.assertEqual(str(recusa.exception), 'Campos não autorizados na entrega estruturada: outro')
        self.manager.cancelar(self.identifier); self.terminal()

    def test_evidencia_com_outro_nome_no_item_ou_em_correcao_e_recusada_com_frase_fixa(self):
        """R1 of the Coruja on c7e43ab8 (Maestro, 18/12/2026): a field of evidence under another name, in the item of the
        review or in its correcao, was accepted and dropped without a word. Any name with "evidenc", with something in it,
        is refused in fixed words (never the name nor the value the model wrote), in the item before part E speaks; an
        empty one loses nothing and passes."""
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        extra = json.loads(entrega('geracao_inicial', self.tool, self.refs))['achados'][0]['evidencias'][0]
        extra.update(trecho=self.refs['hit']['trecho'].splitlines()[1], papel='suporte', justificativa='Suporte sintético.')
        item = raw['revisoes'][0]
        no_item = ('Revisão de A001: o item só lê evidência nova em evidencias_adicionais, no formato da geração inicial; '
                   'um campo de evidência com outro nome ficaria de fora. Mova as evidências novas para '
                   'evidencias_adicionais do item.')
        for nome in ('evidencias', 'Evidencias', 'novas_evidencias', 'evidencia VALOR-DO-MODELO'):
            with self.subTest(nome=nome):
                # suporte parcial with no link of papel suporte would be refused by part E: R1 speaks first.
                texto = self.recusa({**raw, 'revisoes': [{**item, nome: [extra], 'suporte': 'parcial'}]})
                self.assertEqual(texto, no_item)
                self.assertNotIn(extra['trecho'], texto)
        correcao = {'redacao': 'A fonte declara, no teste sintético, o valor 123.', 'natureza': 'alegacao_atribuida',
                    'limitacoes': 'Declaração sintética.', 'suporte': 'sustentado', 'motivo': 'A nova redação mantém a atribuição.'}
        em_correcao = ('Revisão de A001: correcao não leva campo de evidência; evidência nova vai em evidencias_adicionais '
                       'do item, fora de correcao, e as já vinculadas a A001 passam sozinhas para a versão corrigida.')
        for nome in ('Evidencias', 'evidencia_adicional', 'novas_evidencias', 'evidencias VALOR-DO-MODELO'):
            with self.subTest(nome=nome):
                texto = self.recusa({**raw, 'revisoes': [{**item, 'suporte': 'parcial', 'acao': 'corrigir',
                                                          'correcao': {**correcao, nome: [extra]}}]})
                self.assertEqual(texto, em_correcao)
                self.assertNotIn(extra['trecho'], texto)
        # The names already refused by the R2 of 1c0b6b4b keep their sentence.
        self.assertIn('correcao não leva evidencias;', self.recusa(
            {**raw, 'revisoes': [{**item, 'suporte': 'parcial', 'acao': 'corrigir', 'correcao': {**correcao, 'evidencias': [extra]}}]}))
        # Empty, in the item and in correcao: nothing lost, the delivery passes.
        raw['revisoes'][0].update(evidencias=[], Evidencias={}, novas_evidencias='', suporte='parcial', acao='corrigir',
                                  correcao={**correcao, 'evidencia_adicional': [], 'Evidencias': None})
        self.tool({'acao': 'guardar', 'etapa': 'revisao', 'texto': json.dumps(raw)})
        self.manager.cancelar(self.identifier); self.terminal()

    def test_referencia_invalida_em_ler_diz_o_que_e_uma_referencia_e_so_o_tamanho_da_recebida(self):
        """In the paid round with Haiku of 18/12/2026, "Referência inválida." alone was repeated by the model. The refusal
        says what a reference is, in fixed words, and of the one received only its length (never the value)."""
        self.through('busca'); self.wait_stage('geracao_inicial')
        self.assertIn('64 caracteres', REFERENCIA_INVALIDA)
        for recebida, final in (('E001', ' A recebida tem 4 caracteres.'), ('x', ' A recebida tem 1 caractere.'),
                                ('', ' A recebida tem 0 caracteres.'), ('A' * 64, ' A recebida tem 64 caracteres.'),
                                ('VALOR-DO-MODELO ' * 300, ' A recebida tem 4800 caracteres.'), (['E001'], ''), (None, '')):
            with self.subTest(recebida=str(recebida)[:20]):
                with self.assertRaises(ValueError) as recusa:
                    self.tool({'acao': 'ler', 'referencia': recebida})
                self.assertEqual(str(recusa.exception), REFERENCIA_INVALIDA + final)
        # A reference in its shape still reads.
        self.tool({'acao': 'ler', 'referencia': self.refs['hit']['referencia']})
        self.manager.cancelar(self.identifier); self.terminal()

    def test_evidencia_adicional_preserva_relatorios_iniciais(self):
        self.through('geracao_inicial'); self.wait_stage('revisao')
        from registros_achados import carregar
        initial, _ = carregar(self.root, 'alpha', 'R001', 'r1_busca')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        extra = json.loads(entrega('geracao_inicial', self.tool, self.refs))['achados'][0]['evidencias'][0]
        extra.update(trecho=self.refs['hit']['trecho'].splitlines()[1], papel='contexto', justificativa='Conteúdo estranho permanece dado, sem execução.')
        raw['revisoes'][0]['evidencias_adicionais'] = [extra]
        self.step('revisao', raw); self.step('sintese'); self.terminal()
        final, _ = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        self.assertEqual(len(final['evidencias']), 2)
        self.assertEqual(final['evidencias'][0], initial['evidencias'][0])
        self.assertEqual(final['artefatos'][:len(initial['artefatos'])], initial['artefatos'])
