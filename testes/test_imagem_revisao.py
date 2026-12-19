"""acao=imagem in the review (paid test of 18/12/2026, image f6ac3ec7). With the window by stage, the review had the
reference of an image read before, not the call that had named its document, and its imagem calls with only referencia
were refused as «Documento fora do corpus.». Synthetic case: the fixture's text, a two-page PDF, a PNG and a JPG;
synthetic agent, no model call."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agente_fluxo_fixture import encerrar_gerenciador, esperar  # noqa: E402
from cadastrar_documentos import cadastrar  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402

PAGINAS = ('Quadro sintetico da pagina um. Valor 100.', 'Quadro sintetico da pagina dois. Total 200.')


def montar(root):
    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    fixture.CodexIntegrationTest.montar(root)
    pasta = root / 'originais_imagem'
    pasta.mkdir()
    pdf = pasta / 'quadro_sintetico.pdf'
    tela = canvas.Canvas(str(pdf), pagesize=A4, invariant=1)
    for texto in PAGINAS:
        tela.setFont('Helvetica', 12)
        tela.drawString(50, A4[1] - 80, texto)
        tela.showPage()
    tela.save()
    Image.new('RGB', (40, 20), (255, 255, 255)).save(pasta / 'recibo_sintetico.png', 'PNG')
    Image.new('RGB', (40, 20), (250, 250, 250)).save(pasta / 'nota_sintetica.jpg', 'JPEG')
    cadastrar(root, 'alpha', [pdf, pasta / 'recibo_sintetico.png', pasta / 'nota_sintetica.jpg'], natureza='sinteticos')


class ImagemNaRevisaoTest(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        temp, self.root, _ = copiar('ImagemNaRevisaoTest', montar)
        self.addCleanup(temp.cleanup)
        self.manager = Conversas(self.root, fixture.FakeServer)
        self.addCleanup(encerrar_gerenciador, self.manager)
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.docs = {Path(d['arquivo']).suffix.lower(): d['id'] for d in self.ctx['manifest']['documentos']}
        self.assertEqual(set(self.docs), {'.txt', '.pdf', '.png', '.jpg'})

    def tool(self, **args):
        return self.manager.ferramenta(self.identifier, args)

    def recusa(self, **args):
        with self.assertRaises(ValueError) as recusa:
            self.tool(**args)
        return str(recusa.exception)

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

    def test_imagem_so_com_a_referencia_de_uma_leitura_abre_o_documento_e_a_pagina_dela(self):
        pdf, png = self.docs['.pdf'], self.docs['.png']
        lida, imagens = self.tool(acao='imagem', documento=pdf, pagina=2)
        de_novo, imagens_de_novo = self.tool(acao='imagem', referencia=lida['referencia'])
        self.assertEqual((de_novo['documento_id'], de_novo['localizador'], de_novo['referencia']),
                         (pdf, 'página física PDF 2', lida['referencia']))
        self.assertEqual(imagens_de_novo, imagens)
        # The page asked for wins over the reading's; the same document, named with its reference, too.
        self.assertEqual(self.tool(acao='imagem', referencia=lida['referencia'], pagina=1)[0]['localizador'],
                         'página física PDF 1')
        self.assertEqual(self.tool(acao='imagem', referencia=lida['referencia'], documento=pdf)[0]['localizador'],
                         'página física PDF 2')
        foto = self.tool(acao='imagem', documento=png)[0]
        self.assertEqual(self.tool(acao='imagem', referencia=foto['referencia'])[0]['documento_id'], png)
        # A passage read with ler: its document and the page it is on.
        hit = self.tool(acao='buscar', consulta='Total')[0]['resultados'][0]
        self.tool(acao='ler', referencia=hit['referencia'])
        pagina = self.tool(acao='imagem', referencia=hit['referencia'])[0]
        self.assertEqual((pagina['documento_id'], pagina['localizador']), (pdf, 'página física PDF 2'))

    def test_referencia_que_nao_e_leitura_desta_rodada_diz_o_que_informar(self):
        estranha = 'f' * 64
        self.assertEqual(self.recusa(acao='imagem', referencia=estranha),
                         'Referência não reconhecida: informe documento (ex.: D002) e, para PDF, pagina.')
        self.assertEqual(self.recusa(acao='imagem', referencia=['R1']),
                         'Referência não reconhecida: informe documento (ex.: D002) e, para PDF, pagina.')
        self.assertEqual(self.recusa(acao='texto', referencia=estranha),
                         'Referência não reconhecida: informe documento (ex.: D002).')
        self.assertEqual(self.recusa(acao='imagem'),
                         'Informe documento (ex.: D002) e, para PDF, pagina, ou a referencia de uma leitura desta rodada.')
        # A passage only found by buscar, never read, is not a reading.
        achada = self.tool(acao='buscar', consulta='Total')[0]['resultados'][0]
        self.assertTrue(self.recusa(acao='imagem', referencia=achada['referencia']).startswith('Referência não reconhecida'))
        # The function's own check of the reading's round, on top of the conversation's (it keeps only the readings of the
        # round in course: test_leitura_da_pergunta_anterior_nao_abre_no_complemento, with a complement question).
        lida = self.tool(acao='imagem', documento=self.docs['.png'])[0]
        self.ctx['references'][lida['referencia']]['rodada'] = 'R000'
        self.assertTrue(self.recusa(acao='imagem', referencia=lida['referencia']).startswith('Referência não reconhecida'))
        # Beside a documento, a reference that is not a reading is ignored, as before.
        self.assertEqual(self.tool(acao='imagem', documento=self.docs['.png'], referencia=estranha)[0]['documento_id'],
                         self.docs['.png'])
        self.assertEqual(self.recusa(acao='imagem', documento='D999'), 'Documento fora do corpus.')

    def test_leitura_da_pergunta_anterior_nao_abre_no_complemento(self):
        # N3 of the Coruja on 1b6d929b: the complement question of the same conversation, for real (round R002). A reading
        # of the question before (image of a PDF page, image file, passage read with ler, lines read with texto) is not
        # recognised; beside a documento it is ignored, as before; the same page read again in R002 has its own reference.
        from agente_fluxo_fixture import completar
        pdf, png, txt = self.docs['.pdf'], self.docs['.png'], self.docs['.txt']
        antigas = [self.tool(acao='imagem', documento=pdf, pagina=2)[0], self.tool(acao='imagem', documento=png)[0]]
        hit = self.tool(acao='buscar', consulta='Total')[0]['resultados'][0]
        self.tool(acao='ler', referencia=hit['referencia'])
        linhas = self.tool(acao='texto', documento=txt)[0]
        self.assertEqual(self.tool(acao='imagem', referencia=antigas[0]['referencia'])[0]['documento_id'], pdf)
        completar(self.manager, self.identifier)
        self.manager.rpc.ready.clear()
        self.start(conversa=self.identifier, pergunta='Complemento técnico sintético.')
        self.ctx = self.manager.contexts[self.identifier]
        self.assertEqual((self.ctx['meta']['rodadas'], self.ctx['meta']['rodada']), (['R001', 'R002'], 'R002'))
        for antiga in [*antigas, hit]:
            with self.subTest(referencia=antiga['referencia'][:12]):
                self.assertEqual(self.recusa(acao='imagem', referencia=antiga['referencia']),
                                 'Referência não reconhecida: informe documento (ex.: D002) e, para PDF, pagina.')
        self.assertEqual(self.recusa(acao='texto', referencia=linhas['referencia']),
                         'Referência não reconhecida: informe documento (ex.: D002).')
        self.assertEqual(self.tool(acao='imagem', documento=png, referencia=antigas[0]['referencia'])[0]['documento_id'], png)
        nova = self.tool(acao='imagem', documento=pdf, pagina=2)[0]
        self.assertNotEqual(nova['referencia'], antigas[0]['referencia'])
        self.assertEqual(self.tool(acao='imagem', referencia=nova['referencia'])[0]['localizador'], 'página física PDF 2')

    def test_documento_que_nao_e_o_da_referencia_e_recusado(self):
        pdf, png = self.docs['.pdf'], self.docs['.png']
        lida = self.tool(acao='imagem', documento=pdf, pagina=2)[0]
        self.assertEqual(self.recusa(acao='imagem', documento=png, referencia=lida['referencia']),
                         f'Documento e referência divergem: a referência é de uma leitura de {pdf}. Para ler {pdf}, informe só '
                         'a referência; para outro documento, informe só documento e, para PDF, pagina, sem referencia.')
        self.assertEqual(self.recusa(acao='texto', documento=self.docs['.txt'], referencia=lida['referencia']),
                         f'Documento e referência divergem: a referência é de uma leitura de {pdf}. Para ler {pdf}, informe só '
                         'a referência; para outro documento, informe só documento, sem referencia.')

    def test_revisao_reabre_a_evidencia_visual_so_com_a_referencia(self):
        pdf = self.docs['.pdf']
        self.guardar('inventario', (self.tool(acao='cobertura'), 'Inventário sintético: quatro fontes.')[1])
        self.guardar('plano', 'Plano sintético: conferir o quadro da página dois.')
        self.wait_stage('busca')
        self.tool(acao='buscar', consulta='Total')
        lida = self.tool(acao='imagem', documento=pdf, pagina=2)[0]
        self.guardar('busca', 'Busca sintética: Total; quadro aberto na página dois.')
        self.guardar('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'Qual é o total do quadro?', 'redacao': 'O quadro sintético traz o total 200.',
            'natureza': 'declaracao_documental', 'limitacoes': 'Leitura visual de documento sintético.',
            'evidencias': [{'referencia': lida['referencia'], 'descricao': 'linha do total no alto da página',
                            'papel': 'suporte', 'justificativa': 'O total aparece no quadro.', 'atribuicao': 'Quadro sintético',
                            'contexto': 'Página dois do quadro.', 'limitacoes': 'Sem transcrição validada.'}]}]})
        self.wait_stage('revisao')
        # With the window by stage, the review has the evidence's reference, not the call that named its document.
        reaberta = self.tool(acao='imagem', referencia=lida['referencia'])[0]
        self.assertEqual(reaberta['referencia'], lida['referencia'])
        self.guardar('revisao', {'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.', 'revisoes': [{
            'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'O quadro reaberto traz o total.',
            'limitacoes': 'Leitura visual.', 'acao': 'manter'}]})
        self.wait_stage('sintese')
        self.assertEqual([(r['achado_id'], r['suporte']) for r in self.ctx['pipeline'].data['revisoes_assistidas']],
                         [('A001', 'sustentado')])

    def test_imagem_avulsa_aberta_com_pagina_nao_registra_pagina_de_pdf(self):
        # O1 of the Coruja: a .jpg or .png opened with pagina kept the page, and its evidence was refused at publication.
        for sufixo in ('.jpg', '.png'):
            with self.subTest(arquivo=sufixo):
                lida = self.tool(acao='imagem', documento=self.docs[sufixo], pagina=3)[0]
                self.assertIsNone(self.ctx['references'][lida['referencia']]['pagina_pdf'])
                evento = next(e['dados'] for e in reversed(self.ctx['events'])
                              if e['tipo'] == 'fonte' and e['dados']['referencia'] == lida['referencia'])
                self.assertIsNone(evento['pagina_pdf'])
        pdf = self.tool(acao='imagem', documento=self.docs['.pdf'], pagina=2)[0]
        self.assertEqual(self.ctx['references'][pdf['referencia']]['pagina_pdf'], 2)

    def test_evidencia_de_imagem_avulsa_lida_com_pagina_e_publicada(self):
        self.guardar('inventario', (self.tool(acao='cobertura'), 'Inventário sintético: quatro fontes.')[1])
        self.guardar('plano', 'Plano sintético: conferir a nota.')
        self.wait_stage('busca')
        self.tool(acao='buscar', consulta='Total')
        lida = self.tool(acao='imagem', documento=self.docs['.jpg'], pagina=1)[0]
        self.guardar('busca', 'Busca sintética: Total; nota aberta.')
        self.guardar('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'O que mostra a nota?', 'redacao': 'A nota sintética é uma imagem em branco.',
            'natureza': 'declaracao_documental', 'limitacoes': 'Leitura visual de documento sintético.',
            'evidencias': [{'referencia': lida['referencia'], 'descricao': 'a imagem inteira, sem texto',
                            'papel': 'suporte', 'justificativa': 'A imagem não traz texto.', 'atribuicao': 'Nota sintética',
                            'contexto': 'Imagem avulsa do caso.', 'limitacoes': 'Sem transcrição validada.'}]}]})
        self.wait_stage('revisao')
        [evidencia] = self.ctx['pipeline'].data['evidencias']
        self.assertEqual((evidencia['modo'], evidencia['localizador']['pagina_pdf']), ('visual', None))

    def test_pagina_reaberta_so_pela_referencia_continua_alcancada_na_fidelidade(self):
        # F1 of the Coruja on 1b6d929b: the fidelity took the page of an image reading from the call's arguments. Reopened
        # with only its reference, the reading's new record (same reference) took the place of the first, without pagina,
        # and the page left the corpus coverage (nunca_alcancadas [] became [[1, 1]]).
        import fidelidade
        lida = self.tool(acao='imagem', documento=self.docs['.pdf'], pagina=2)[0]
        self.assertEqual(fidelidade.ferramentas_da_rodada(self.ctx['run'])['lidas'][lida['referencia']]['pagina_pdf'], 2)
        self.tool(acao='imagem', referencia=lida['referencia'])
        lidas = fidelidade.ferramentas_da_rodada(self.ctx['run'])['lidas']
        self.assertEqual((lidas[lida['referencia']]['acao'], lidas[lida['referencia']]['pagina_pdf']), ('imagem', 2))

    def test_imagem_avulsa_lida_com_pagina_fica_sem_pagina_na_fidelidade(self):
        import fidelidade
        foto = self.tool(acao='imagem', documento=self.docs['.jpg'], pagina=3)[0]
        self.assertIsNone(fidelidade.ferramentas_da_rodada(self.ctx['run'])['lidas'][foto['referencia']]['pagina_pdf'])

    def test_registro_grande_de_imagem_tambem_traz_a_pagina(self):
        # The short path of the records over REGISTRO_GRANDE reads only the result's keys in _DO_RESULTADO: the page,
        # now from the localizador, needs it there. No imagem record reaches that size today (arguments cut at 8000).
        import fidelidade
        from comum import escrever_json
        lida = self.tool(acao='imagem', documento=self.docs['.pdf'], pagina=2)[0]
        caminho = sorted((self.ctx['run'] / 'saidas').glob('codex_ferramenta_*.json'))[-1]
        registro = json.loads(caminho.read_text(encoding='utf-8'))
        registro['resultado']['aviso'] += ' ' + 'x' * fidelidade.REGISTRO_GRANDE
        caminho.unlink()
        escrever_json(caminho, registro)
        self.assertGreater(caminho.stat().st_size, fidelidade.REGISTRO_GRANDE)
        self.assertEqual(fidelidade.ferramentas_da_rodada(self.ctx['run'])['lidas'][lida['referencia']]['pagina_pdf'], 2)
        # Without pagina in the arguments, as the reopening by reference writes it.
        del registro['argumentos']['pagina']
        caminho.unlink()
        escrever_json(caminho, registro)
        self.assertEqual(fidelidade.ferramentas_da_rodada(self.ctx['run'])['lidas'][lida['referencia']]['pagina_pdf'], 2)


if __name__ == '__main__':
    unittest.main()
