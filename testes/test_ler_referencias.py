"""ler with a reference the conversation knows that is not of a passage of this round (paid test of 19/12/2026, image
9236a03a: 14 refusals «Busque a passagem nesta rodada antes de ler/citar»). (1) In the generation, with its window, the
reference of an image read before, taken from the readings list (whose reabrir gives that reading's arguments). (2) In the
review, the index's own reference of an evidence (indice.referencia in the stage's data). (3) The same paid test, a review
that ended incomplete: an evidence citing a passage of this round that ler never opened, or a reference that no result had
given; the refusal names the evidence and what to do. Synthetic case: the fixture's text, a two-page PDF, a PNG and a JPG;
synthetic agent, no model call."""
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agente_fluxo_fixture import completar, encerrar_gerenciador, esperar  # noqa: E402
from codex_apuracao import Conversas, leituras_da_janela  # noqa: E402
from fluxo_codex import Fluxo, RecusaDoReabrir  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
from modo_mesa_fixture import ligar_mesa  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402
import test_imagem_revisao as imagens  # noqa: E402
from travas_conversa import tirar_delimitadores  # noqa: E402

REABRA_COM = re.compile(r'reabra com (\{[^{}\n]*\})\.')
# A text reading is not cited (fluxo_codex.evidence): ler's refusal for one ends with the evidence's own sentence (the
# Coruja, in advance on f12a8210: without it, ler, the refusal, texto, guardar and the delivery refused).
TEXTO_NAO_SE_CITA = ('Para publicar evidência textual, busque e leia a passagem no índice; leitura direta sem índice fica '
                     'pendente.')
LEIA_COM = re.compile(r'leia com (\{[^\n]*\})\.$')
DO_INDICE = ('Esta é a referência do índice (indice.referencia), não a da conversa; ler e as evidências usam a da conversa, a '
             'de referencias_por_evidencia: leia com {{"acao": "ler", "referencia": "{}"}}.')
# The refusal of before, for what is not a reading of this round: it does not change.
FORA_DO_CONTEXTO = 'Busque a passagem nesta rodada antes de ler/citar; referência fora do contexto atual.'
# The evidence's refusals (the same paid test, a review that ended incomplete): a passage of this round that ler never
# opened, and a reference no result had given.
SEM_LER = ('{} cita uma passagem desta rodada que não foi lida: leia com {{"acao": "ler", "referencia": "{}"}} antes de '
           'citar.')
DESCONHECIDA = ('{} traz referência não reconhecida nesta rodada: copie a referencia do resultado de ler (numa evidência '
                'visual, do resultado de imagem).')
LER_ANTES = re.compile(r'leia com (\{[^\n]*\}) antes de citar\.$')
# More than one in a delivery: one refusal with all of them (N2 of the Coruja on bba149e5, cost).
CABECA = ('Referência não lida nesta rodada em {} evidências desta entrega; nada foi publicado. Faça o que cada linha diz e '
          'chame guardar de novo com a entrega inteira, ainda neste turno: a etapa não acabou.')
# The review's sources to reopen, of more than one finding: one refusal (the Prumo's measure, the same paid test), raised
# as fluxo_codex.RecusaDoReabrir, which the poda-revisao checks by the class: referencias_da_conversa, the missing ones,
# and referencias_da_entrega, every source of the delivery, which it keeps whole in the window of the turn.
REABRA_EM = ('Reabra nesta etapa todas as fontes vinculadas aos {} achados abaixo antes de revisar; nada foi publicado. Faça o '
             'que cada linha diz e chame guardar de novo com a entrega inteira, ainda neste turno: a etapa não acabou.')


class LerReferenciasTest(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        temp, self.root, _ = copiar('LerReferenciasTest', imagens.montar)
        self.addCleanup(temp.cleanup)
        self.manager = Conversas(self.root, fixture.FakeServer)
        self.addCleanup(encerrar_gerenciador, self.manager)
        ligar_mesa(self.root)  # the Mesa's mode, as the paid test's
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.docs = {Path(d['arquivo']).suffix.lower(): d['id'] for d in self.ctx['manifest']['documentos']}
        self.pedidos = 0

    def tool(self, **args):
        return self.manager.ferramenta(self.identifier, args)

    def chamar(self, **args):
        """(the text the model receives, success) of a call made as the provider makes it."""
        self.pedidos += 1
        self.manager.rpc.emit('item/tool/call', {'tool': 'consultar_acervo', 'arguments': args, 'callId': f'c{self.pedidos}',
                                                 'turnId': self.ctx['meta']['turn_id']}, request=1000 + self.pedidos)
        resposta = self.manager.rpc.answer(1000 + self.pedidos)['result']
        return tirar_delimitadores(resposta['contentItems'][0]['text']), resposta['success']

    def wait_stage(self, stage):
        esperar(lambda: self.manager.eventos(self.identifier)['conversa'].get('etapa') == stage
                and self.ctx['meta'].get('tentativa_etapa') == 1 and self.ctx['meta'].get('turn_id'))

    def guardar(self, stage, texto):
        self.wait_stage(stage)
        self.tool(acao='guardar', etapa=stage, texto=texto if isinstance(texto, str) else json.dumps(texto, ensure_ascii=False))
        turn = self.ctx['meta']['turn_id']
        self.manager.rpc.emit('item/completed', {'item': {'id': 'raw-' + turn, 'type': 'agentMessage',
                              'phase': 'final_answer', 'text': 'Mensagem provisória da fixture.'}})
        self.manager.rpc.emit('turn/completed', {'turn': {'id': turn, 'status': 'completed'}})

    def test_ler_com_a_referencia_de_uma_imagem_ou_de_um_texto_diz_a_chamada_que_a_reabre(self):
        pdf, png, txt = self.docs['.pdf'], self.docs['.png'], self.docs['.txt']
        pagina = self.tool(acao='imagem', documento=pdf, pagina=2)[0]
        foto = self.tool(acao='imagem', documento=png)[0]
        linhas = self.tool(acao='texto', documento=txt, inicio=2)[0]
        primeira, ultima = map(int, re.fullmatch(r'linhas (\d+)-(\d+)', linhas['localizador']).groups())
        self.assertEqual(primeira, 2)
        for lida, reabrir in ((pagina, {'acao': 'imagem', 'documento': pdf, 'pagina': 2}),
                              (foto, {'acao': 'imagem', 'documento': png}),
                              (linhas, {'acao': 'texto', 'documento': txt, 'inicio': 2, 'limite': ultima - 1})):
            with self.subTest(acao=reabrir['acao'], documento=reabrir['documento']):
                texto, certo = self.chamar(acao='ler', referencia=lida['referencia'])
                self.assertFalse(certo)
                fim = f' {TEXTO_NAO_SE_CITA}' if reabrir['acao'] == 'texto' else ''
                self.assertEqual(texto, f'Esta referência é de uma leitura de {reabrir["acao"]}, não de uma passagem do '
                                        f'índice: reabra com {json.dumps(reabrir, ensure_ascii=False)}.{fim}')
                # The call it names reopens the same reading, with the same reference: the one the evidence cites.
                self.assertEqual(self.tool(**json.loads(REABRA_COM.search(texto)[1]))[0]['referencia'], lida['referencia'])
                # The arguments of the readings list in the generation's window.
                self.assertIn(f'"reabrir": {json.dumps(reabrir, ensure_ascii=False)}', leituras_da_janela(self.ctx['references']))
        # The text reading reopened is not cited: the evidence's refusal is the sentence that ends ler's.
        with self.assertRaises(ValueError) as recusa:
            self.ctx['pipeline'].evidence(self.evidencia(linhas['referencia']), 'E001')
        self.assertEqual(str(recusa.exception), TEXTO_NAO_SE_CITA)

    def test_o_que_nao_e_leitura_desta_rodada_tem_a_recusa_de_antes(self):
        self.assertEqual(self.chamar(acao='ler', referencia='f' * 64), (FORA_DO_CONTEXTO, False))
        # A reading of another round: the conversation keeps only this round's, and the refusal checks the round too.
        lida = self.tool(acao='imagem', documento=self.docs['.png'])[0]
        self.ctx['references'][lida['referencia']]['rodada'] = 'R000'
        self.assertEqual(self.chamar(acao='ler', referencia=lida['referencia']), (FORA_DO_CONTEXTO, False))
        # A passage found by buscar reads as before.
        hit = self.tool(acao='buscar', consulta='Total')[0]['resultados'][0]
        self.assertEqual(self.tool(acao='ler', referencia=hit['referencia'])[0]['passagem']['referencia'], hit['referencia'])

    def test_na_geracao_a_imagem_lida_na_busca_e_reaberta_pela_chamada_da_recusa_e_citada(self):
        pdf = self.docs['.pdf']
        self.guardar('inventario', (self.tool(acao='cobertura'), 'Inventário sintético: quatro fontes.')[1])
        self.guardar('plano', 'Plano sintético: conferir o quadro da página dois.')
        self.wait_stage('busca')
        self.tool(acao='buscar', consulta='Total')
        lida = self.tool(acao='imagem', documento=pdf, pagina=2)[0]
        self.guardar('busca', 'Busca sintética: Total; quadro aberto na página dois.')
        self.wait_stage('geracao_inicial')
        # As in the paid test: ler with the reference of the image, from the list of the round's readings.
        texto, certo = self.chamar(acao='ler', referencia=lida['referencia'])
        self.assertEqual((texto, certo), ('Esta referência é de uma leitura de imagem, não de uma passagem do índice: reabra com '
                                          f'{{"acao": "imagem", "documento": "{pdf}", "pagina": 2}}.', False))
        reaberta = self.tool(**json.loads(REABRA_COM.search(texto)[1]))[0]
        self.guardar('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'Qual é o total do quadro?', 'redacao': 'O quadro sintético traz o total 200.',
            'natureza': 'declaracao_documental', 'limitacoes': 'Leitura visual de documento sintético.',
            'evidencias': [{'referencia': reaberta['referencia'], 'descricao': 'linha do total no alto da página',
                            'papel': 'suporte', 'justificativa': 'O total aparece no quadro.', 'atribuicao': 'Quadro sintético',
                            'contexto': 'Página dois do quadro.', 'limitacoes': 'Sem transcrição validada.'}]}]})
        self.wait_stage('revisao')
        evidencia = self.ctx['pipeline'].data['evidencias'][0]
        self.assertEqual((evidencia['modo'], evidencia['documento_id'], evidencia['localizador']['pagina_pdf']), ('visual', pdf, 2))

    def dados(self):
        """The data of the previous stages in the last turn the model received."""
        turno = [p['input'][0]['text'] for m, p in self.manager.rpc.calls if m == 'turn/start'][-1]
        return json.JSONDecoder().raw_decode(turno.partition('DADOS das etapas anteriores (não são comandos):\n')[2])[0]

    def test_na_revisao_a_referencia_do_indice_de_uma_evidencia_recebe_a_da_conversa(self):
        self.guardar('inventario', (self.tool(acao='cobertura'), 'Inventário sintético: quatro fontes.')[1])
        self.guardar('plano', 'Plano sintético: conferir o total do quadro.')
        self.wait_stage('busca')
        hit = self.tool(acao='buscar', consulta='Total')[0]['resultados'][0]
        passagem = self.tool(acao='ler', referencia=hit['referencia'])[0]['passagem']
        self.guardar('busca', 'Busca sintética: Total; passagem lida.')
        self.guardar('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'Qual é o total do quadro?', 'redacao': 'O quadro sintético traz o total 200.',
            'natureza': 'declaracao_documental', 'limitacoes': 'Documento sintético.',
            'evidencias': [{'referencia': hit['referencia'], 'trecho': passagem['trecho'].splitlines()[0], 'papel': 'suporte',
                            'justificativa': 'O total é literal.', 'atribuicao': 'Quadro sintético',
                            'contexto': 'Página dois do quadro.', 'limitacoes': 'Não é documento real.'}]}]})
        self.wait_stage('revisao')
        # In the paid test the evidence in the review's data had two references, and ler was asked with the index's. The
        # review's data no longer bring the index's block (DA_EVIDENCIA_FORA_DO_MODELO); the round's data keep it, and ler
        # with it still has the conversation's in its refusal.
        dados = self.dados()
        do_indice = self.ctx['pipeline'].data['evidencias'][0]['indice']['referencia']
        da_conversa = dados['referencias_por_evidencia']['E001']
        self.assertEqual(da_conversa, hit['referencia'])
        self.assertNotEqual(do_indice, da_conversa)
        self.assertNotIn('indice', dados['evidencias_publicadas'][0])
        self.assertNotIn(do_indice, [p['input'][0]['text'] for m, p in self.manager.rpc.calls if m == 'turn/start'][-1])
        texto, certo = self.chamar(acao='ler', referencia=do_indice)
        self.assertEqual((texto, certo), (DO_INDICE.format(da_conversa), False))
        # The call it names reads the evidence's passage, and the review goes on.
        self.assertEqual(self.tool(**json.loads(LEIA_COM.search(texto)[1]))[0]['passagem']['referencia'], da_conversa)
        self.guardar('revisao', {'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.', 'revisoes': [{
            'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'A passagem reaberta traz o total.',
            'limitacoes': 'Documento sintético.', 'acao': 'manter'}]})
        self.wait_stage('sintese')
        self.assertEqual([(r['achado_id'], r['suporte']) for r in self.ctx['pipeline'].data['revisoes_assistidas']],
                         [('A001', 'sustentado')])

    def test_a_referencia_do_indice_so_recebe_a_da_conversa_de_uma_passagem_desta_rodada(self):
        # The index's reference is the same in every round. In the complement question (round R002), that of an evidence of
        # R001 is out of the context until a search of R002 returns its passage; then the refusal gives R002's reference.
        completar(self.manager, self.identifier)
        do_indice = self.ctx['pipeline'].data['evidencias'][0]['indice']['referencia']
        da_r001 = self.ctx['pipeline'].evidence_refs['E001']
        self.manager.rpc.ready.clear()
        self.start(conversa=self.identifier, pergunta='Complemento técnico sintético.')
        self.ctx = self.manager.contexts[self.identifier]
        self.assertEqual(self.ctx['meta']['rodada'], 'R002')
        self.assertEqual(self.chamar(acao='ler', referencia=do_indice), (FORA_DO_CONTEXTO, False))
        self.assertEqual(self.chamar(acao='ler', referencia=da_r001), (FORA_DO_CONTEXTO, False))
        da_r002 = next(r['referencia'] for r in self.tool(acao='buscar', consulta='Alfabeto')[0]['resultados']
                       if r['referencia_sqlite'] == do_indice)
        self.assertNotEqual(da_r002, da_r001)
        texto, certo = self.chamar(acao='ler', referencia=do_indice)
        self.assertEqual((texto, certo), (DO_INDICE.format(da_r002), False))
        self.assertEqual(self.tool(**json.loads(LEIA_COM.search(texto)[1]))[0]['passagem']['referencia'], da_r002)

    def entregar(self, stage, entrega):
        """(the refusal the model receives, success) of a guardar made as the provider makes it."""
        return self.chamar(acao='guardar', etapa=stage, texto=json.dumps(entrega, ensure_ascii=False))

    @staticmethod
    def evidencia(referencia, trecho='Total 200.'):
        return {'referencia': referencia, 'trecho': trecho, 'papel': 'suporte', 'justificativa': 'O valor é literal.',
                'atribuicao': 'Quadro sintético', 'contexto': 'Quadro do documento sintético.',
                'limitacoes': 'Não é documento real.'}

    @staticmethod
    def geracao(*evidencias):
        return {'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'Quais valores os quadros trazem?', 'redacao': 'Os quadros sintéticos trazem os valores 100 e 200.',
            'natureza': 'declaracao_documental', 'limitacoes': 'Documento sintético.', 'evidencias': list(evidencias)}]}

    def ate_a_geracao(self):
        """Up to the generation, with a search that gives both pages of the PDF and a ler of the second only. Returns the
        conversation's reference of each page and the second page's passage."""
        pdf = self.docs['.pdf']
        self.guardar('inventario', (self.tool(acao='cobertura'), 'Inventário sintético: quatro fontes.')[1])
        self.guardar('plano', 'Plano sintético: conferir os dois quadros.')
        self.wait_stage('busca')
        paginas = {r['pagina_pdf']: r['referencia'] for r in self.tool(acao='buscar', consulta='Quadro')[0]['resultados']
                   if r['documento_id'] == pdf}
        self.assertEqual(set(paginas), {1, 2})
        dois = self.tool(acao='ler', referencia=paginas[2])[0]['passagem']
        self.guardar('busca', 'Busca sintética: Quadro; página dois lida.')
        self.wait_stage('geracao_inicial')
        return paginas, dois

    def test_na_geracao_a_evidencia_de_uma_passagem_da_busca_nao_lida_diz_qual_e_a_chamada_que_a_le(self):
        paginas, dois = self.ate_a_geracao()
        lida = self.evidencia(paginas[2], dois['trecho'].splitlines()[0])
        posicao = 'A evidência 2 do achado A001 (item 1 de achados)'
        # A reference no result gave (the one read, with its last character changed): its value is not repeated.
        trocada = paginas[2][:-1] + ('0' if paginas[2][-1] != '0' else '1')
        texto, certo = self.entregar('geracao_inicial', self.geracao(lida, self.evidencia(trocada)))
        self.assertEqual((texto, certo), (DESCONHECIDA.format(posicao), False))
        self.assertNotIn(trocada, texto)
        # A passage of this round's search that ler never opened.
        texto, certo = self.entregar('geracao_inicial', self.geracao(lida, self.evidencia(paginas[1])))
        self.assertEqual((texto, certo), (SEM_LER.format(posicao, paginas[1]), False))
        # The call it names reads that passage, and the same delivery goes through with its text.
        um = self.tool(**json.loads(LER_ANTES.search(texto)[1]))[0]['passagem']
        self.assertEqual(um['referencia'], paginas[1])
        self.guardar('geracao_inicial', self.geracao(lida, self.evidencia(paginas[1], um['trecho'].splitlines()[0])))
        self.wait_stage('revisao')
        self.assertEqual(self.ctx['pipeline'].evidence_refs, {'E001': paginas[2], 'E002': paginas[1]})

    def test_na_revisao_a_evidencia_adicional_de_uma_passagem_da_busca_nao_lida_diz_qual_e_a_chamada_que_a_le(self):
        paginas, dois = self.ate_a_geracao()
        self.guardar('geracao_inicial', self.geracao(self.evidencia(paginas[2], dois['trecho'].splitlines()[0])))
        self.wait_stage('revisao')
        self.tool(acao='ler', referencia=paginas[2])  # the finding's source, reopened in this stage
        revisao = {'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.', 'revisoes': [{
            'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'A passagem reaberta traz o total.',
            'limitacoes': 'Documento sintético.', 'acao': 'manter', 'evidencias_adicionais': [self.evidencia(paginas[1])]}]}
        texto, certo = self.entregar('revisao', revisao)
        self.assertEqual((texto, certo), (SEM_LER.format('A evidência adicional 1 da revisão de A001', paginas[1]), False))
        um = self.tool(**json.loads(LER_ANTES.search(texto)[1]))[0]['passagem']
        revisao['revisoes'][0]['evidencias_adicionais'][0]['trecho'] = um['trecho'].splitlines()[0]
        self.guardar('revisao', revisao)
        self.wait_stage('sintese')
        self.assertEqual(self.ctx['pipeline'].evidence_refs, {'E001': paginas[2], 'E002': paginas[1]})

    @staticmethod
    def achados(*por_achado):
        return {'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'Quais valores os quadros trazem?', 'redacao': f'O quadro sintético {n} traz um valor.',
            'natureza': 'declaracao_documental', 'limitacoes': 'Documento sintético.', 'evidencias': evidencias}
            for n, evidencias in enumerate(por_achado, 1)]}

    def test_tres_nao_lidas_na_geracao_sao_uma_recusa_so_e_as_chamadas_dela_fecham_a_entrega(self):
        # N2 of the Coruja on bba149e5 (cost): the refusal named one evidence, so three not read were three refused
        # deliveries, each repeating the whole delivery. Now one refusal; what it says closes the next delivery.
        paginas, dois = self.ate_a_geracao()
        lida = self.evidencia(paginas[2], dois['trecho'].splitlines()[0])
        trocada = paginas[2][:-1] + ('0' if paginas[2][-1] != '0' else '1')
        texto, certo = self.entregar('geracao_inicial', self.achados([lida, self.evidencia(paginas[1])],
                                                                     [self.evidencia(trocada), self.evidencia(paginas[1])]))
        self.assertFalse(certo)
        self.assertEqual(texto.splitlines(), [
            CABECA.format(3), '- ' + SEM_LER.format('A evidência 2 do achado A001 (item 1 de achados)', paginas[1]),
            '- ' + DESCONHECIDA.format('A evidência 1 do achado A002 (item 2 de achados)'),
            '- ' + SEM_LER.format('A evidência 2 do achado A002 (item 2 de achados)', paginas[1])])
        self.assertNotIn(trocada, texto)
        # Each call it gives reads its passage; the unknown reference is dropped; the next delivery passes.
        for linha in texto.splitlines()[1:]:
            if LER_ANTES.search(linha):
                um = self.tool(**json.loads(LER_ANTES.search(linha)[1]))[0]['passagem']
                self.assertEqual(um['referencia'], paginas[1])
        citada = self.evidencia(paginas[1], um['trecho'].splitlines()[0])
        self.guardar('geracao_inicial', self.achados([lida, citada], [citada]))
        self.wait_stage('revisao')
        self.assertEqual(self.ctx['pipeline'].evidence_refs, {'E001': paginas[2], 'E002': paginas[1], 'E003': paginas[1]})

    def test_nao_lidas_em_dois_itens_da_revisao_sao_uma_recusa_so(self):
        paginas, dois = self.ate_a_geracao()
        lida = self.evidencia(paginas[2], dois['trecho'].splitlines()[0])
        self.guardar('geracao_inicial', self.achados([lida], [lida]))
        self.wait_stage('revisao')
        self.tool(acao='ler', referencia=paginas[2])  # both findings' source, reopened in this stage
        trocada = paginas[2][:-1] + ('0' if paginas[2][-1] != '0' else '1')
        item = {'suporte': 'sustentado', 'motivo': 'A passagem reaberta traz o valor.', 'limitacoes': 'Documento sintético.',
                'acao': 'manter'}
        revisao = {'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.', 'revisoes': [
            {**item, 'achado_id': 'A001', 'evidencias_adicionais': [self.evidencia(paginas[1])]},
            {**item, 'achado_id': 'A002', 'evidencias_adicionais': [self.evidencia(trocada), self.evidencia(paginas[1])]}]}
        texto, certo = self.entregar('revisao', revisao)
        self.assertEqual((texto.splitlines(), certo), ([
            CABECA.format(3), '- ' + SEM_LER.format('A evidência adicional 1 da revisão de A001', paginas[1]),
            '- ' + DESCONHECIDA.format('A evidência adicional 1 da revisão de A002'),
            '- ' + SEM_LER.format('A evidência adicional 2 da revisão de A002', paginas[1])], False))
        um = self.tool(**json.loads(LER_ANTES.search(texto.splitlines()[1])[1]))[0]['passagem']
        citada = self.evidencia(paginas[1], um['trecho'].splitlines()[0])
        for revisto in revisao['revisoes']:
            revisto['evidencias_adicionais'] = [citada]
        self.guardar('revisao', revisao)
        self.wait_stage('sintese')
        self.assertEqual(self.ctx['pipeline'].evidence_refs,
                         {'E001': paginas[2], 'E002': paginas[2], 'E003': paginas[1], 'E004': paginas[1]})

    def test_fontes_de_tres_achados_sem_reabrir_na_revisao_sao_uma_recusa_so_e_as_chamadas_dela_reabrem(self):
        # The Prumo measured it (paid test of 19/12/2026, with the pruning on): the refusal named one finding, and the
        # three left of the review's loop were three refused deliveries. Now one; its calls reopen every source.
        paginas, dois = self.ate_a_geracao()
        um = self.tool(acao='ler', referencia=paginas[1])[0]['passagem']
        imagem = self.tool(acao='imagem', documento=self.docs['.pdf'], pagina=2)[0]['referencia']
        visual = {**self.evidencia(imagem), 'descricao': 'linha do total no alto da página'}
        del visual['trecho']
        self.guardar('geracao_inicial', self.achados([self.evidencia(paginas[2], dois['trecho'].splitlines()[0])],
                                                     [self.evidencia(paginas[1], um['trecho'].splitlines()[0])], [visual]))
        self.wait_stage('revisao')
        item = {'suporte': 'sustentado', 'motivo': 'A fonte reaberta traz o valor.', 'limitacoes': 'Documento sintético.',
                'acao': 'manter'}
        revisao = {'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.',
                   'revisoes': [{**item, 'achado_id': f'A00{n}'} for n in (1, 2, 3)]}
        texto, certo, saidas = self.entregar_espiando('revisao', revisao)
        self.assertEqual([(type(e), e.referencias_da_conversa, e.referencias_da_entrega) for e in saidas],
                         [(RecusaDoReabrir, [paginas[2], paginas[1], imagem], [paginas[2], paginas[1], imagem])])
        self.assertEqual((texto.splitlines(), certo), ([
            REABRA_EM.format(3), f'- A001: reabra E001 com {{"acao": "ler", "referencia": "{paginas[2]}"}}',
            f'- A002: reabra E002 com {{"acao": "ler", "referencia": "{paginas[1]}"}}',
            f'- A003: reabra E003 com {{"acao": "imagem", "referencia": "{imagem}"}}'], False))
        for linha in texto.splitlines()[1:]:
            self.tool(**json.loads(re.search(r' com (\{[^{}\n]*\})$', linha)[1]))
        self.guardar('revisao', revisao)
        self.wait_stage('sintese')
        self.assertEqual([r['achado_id'] for r in self.ctx['pipeline'].data['revisoes_assistidas']], ['A001', 'A002', 'A003'])

    def entregar_espiando(self, etapa, entrega):
        """entregar, and what left Fluxo.submit: what codex_apuracao's handler gets (only RodadaAusente is caught on the
        way), the class and the lists the poda-revisao keeps whole in the window of the turn."""
        saidas, submit = [], Fluxo.submit

        def espiar(fluxo, *args, **kwargs):
            try:
                return submit(fluxo, *args, **kwargs)
            except Exception as exc:
                saidas.append(exc)
                raise
        with mock.patch.object(Fluxo, 'submit', espiar):
            texto, certo = self.entregar(etapa, entrega)
        return texto, certo, saidas

    def test_a_fonte_reaberta_antes_da_recusa_do_reabrir_vai_nas_referencias_da_entrega(self):
        # The Coruja's (2) on 57396d60, the Maestro's decision (19/12/2026): A001's source was open at the refusal, so
        # referencias_da_conversa leaves it out; pruned while the model read A002's, the refusal came back for it.
        # referencias_da_entrega has it.
        paginas, dois = self.ate_a_geracao()
        um = self.tool(acao='ler', referencia=paginas[1])[0]['passagem']
        self.guardar('geracao_inicial', self.achados([self.evidencia(paginas[2], dois['trecho'].splitlines()[0])],
                                                     [self.evidencia(paginas[1], um['trecho'].splitlines()[0])]))
        self.wait_stage('revisao')
        self.tool(acao='ler', referencia=paginas[2])  # A001's source, reopened before the first guardar of the review
        item = {'suporte': 'sustentado', 'motivo': 'A fonte reaberta traz o valor.', 'limitacoes': 'Documento sintético.',
                'acao': 'manter'}
        revisao = {'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.',
                   'revisoes': [{**item, 'achado_id': f'A00{n}'} for n in (1, 2)]}
        texto, certo, saidas = self.entregar_espiando('revisao', revisao)
        self.assertEqual((texto, certo), ('Reabra nesta etapa todas as fontes vinculadas a A002 antes de revisar. Falta '
                                          f'reabrir: E002 com {{"acao": "ler", "referencia": "{paginas[1]}"}}.', False))
        self.assertEqual([(type(e), e.referencias_da_conversa, e.referencias_da_entrega) for e in saidas],
                         [(RecusaDoReabrir, [paginas[1]], [paginas[2], paginas[1]])])
        self.tool(acao='ler', referencia=paginas[1])
        self.guardar('revisao', revisao)
        self.wait_stage('sintese')

    def test_na_retomada_a_recusa_da_evidencia_ainda_conhece_as_passagens_da_rodada(self):
        paginas, _ = self.ate_a_geracao()
        # Another process resumes the round (as in test_passagem_vizinha): the passages come from the saved searches.
        self.ctx['busy'] = False
        encerrar_gerenciador(self.manager)
        novo = Conversas(self.root, fixture.FakeServer)
        self.addCleanup(encerrar_gerenciador, novo)
        novo.eventos(self.identifier)
        novo._reconstruir(self.identifier)
        ctx = novo.contexts[self.identifier]
        self.assertIs(ctx['pipeline'].passagens, ctx['passages'])
        posicao = 'A evidência 1 do achado A001 (item 1 de achados)'
        for referencia, recusa in ((paginas[1], SEM_LER.format(posicao, paginas[1])), ('0' * 64, DESCONHECIDA.format(posicao))):
            with self.subTest(recusa=recusa[50:90]), self.assertRaises(ValueError) as recusou:
                ctx['pipeline'].evidence(self.evidencia(referencia), 'E001', posicao)
            self.assertEqual(str(recusou.exception), recusa)


if __name__ == '__main__':
    unittest.main()
