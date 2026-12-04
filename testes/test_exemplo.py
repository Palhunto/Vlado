"""Item 8 (primeiro uso, PROD-10): a apuração de exemplo, montada do pacote fixo pelos caminhos reais de gravação.

Parte 1: o pacote conferido arquivo a arquivo; documentos, rodada, achados r1_busca, r2_revisao e r3_sintese com o
índice g1, a sugestão da IA aberta e a diligência; a marca do exemplo conferida no servidor; nenhum custo (nenhum
api_uso) e o OCR nunca inventado (sem a leitura congelada, o digitalizado entra como página sem texto).
Sem modelo e sem rede.
"""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import diligencias  # noqa: E402
import exemplo  # noqa: E402
import extrair_pdf  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from registros_achados import carregar  # noqa: E402
from comum import sha256  # noqa: E402
import sugestoes_quadros  # noqa: E402


class PacoteTest(unittest.TestCase):
    def test_o_pacote_confere_e_a_alteracao_e_recusada(self):
        dados = exemplo.pacote()
        self.assertEqual(dados['versao'], '2')
        self.assertEqual(dados['conteudo']['titulo'], 'Exemplo: Estrada do Campo Verde')
        with tempfile.TemporaryDirectory() as pasta:
            copia = Path(pasta) / 'pacote'
            shutil.copytree(exemplo.PACOTE, copia)
            (copia / 'documentos/aditivo_01_sintetico.pdf').write_bytes(b'%PDF-alterado')
            with self.assertRaisesRegex(ValueError, 'divergente: documentos/aditivo_01_sintetico.pdf'):
                exemplo.pacote(copia)

    def test_ocr_fora_do_pacote_json_e_recusado(self):
        """N1 of the Coruja on fd1a1b9: an OCR reading not listed in pacote.json is never read."""
        with tempfile.TemporaryDirectory() as pasta:
            copia = Path(pasta) / 'pacote'
            shutil.copytree(exemplo.PACOTE, copia)
            (copia / 'ocr_medicao.json').write_text('{"linhas": [["texto inventado"]]}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'divergente: ocr_medicao.json'):
                exemplo.pacote(copia)  # the listed reading, altered
            descricao = json.loads((copia / 'pacote.json').read_text(encoding='utf-8'))
            del descricao['arquivos']['ocr_medicao.json']
            (copia / 'pacote.json').write_text(json.dumps(descricao), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'ocr_medicao.json fora do pacote.json'):
                exemplo.pacote(copia)  # a reading that pacote.json does not list

    def test_id_novo_a_cada_exemplo(self):
        primeiro, segundo = exemplo.novo_id(), exemplo.novo_id()
        self.assertNotEqual(primeiro, segundo)
        self.assertRegex(primeiro, r'^exemplo_[0-9a-f]{32}$')


class MapaDoPacoteTest(unittest.TestCase):
    """O mapa de páginas vem pronto no pacote (Maestro: o exemplo-criar levava de 43 a 130 s pelo HTTP, medindo cada PDF num
    processo isolado). Num exemplo fixo o mapa é sempre o mesmo; o que não está no mapa é medido como em qualquer rodada."""

    def test_a_montagem_usa_o_mapa_do_pacote_sem_abrir_processo(self):
        import nova_rodada
        from unittest.mock import patch
        env = Ambiente()
        self.addCleanup(env.cleanup)

        def proibido(pdf):
            raise AssertionError(f'mediu {pdf} num processo novo')
        with patch.object(nova_rodada, 'mapear_paginas', proibido):
            info = exemplo.montar(env.root, 'conta-sintetica')
        mapa = json.loads((env.root / f"execucoes/{info['caso']}/R001/entradas/mapa_paginas.json").read_text(encoding='utf-8'))
        estados = {d['documento_id']: d['mapa_paginas'] for d in mapa['documentos']}
        self.assertTrue(estados and set(estados.values()) == {'mapeado'}, estados)

    def test_o_mapa_e_o_que_o_medidor_daria_e_entra_no_pacote_com_hash(self):
        descricao = exemplo.pacote()
        self.assertIn(exemplo.MAPA_DO_PACOTE, descricao['arquivos'])
        dados = json.loads((exemplo.PACOTE / exemplo.MAPA_DO_PACOTE).read_text(encoding='utf-8'))
        self.assertEqual(dados['versao_extrator'], extrair_pdf.VERSAO_EXTRATOR)
        for arquivo, registro in dados['documentos'].items():
            with self.subTest(arquivo=arquivo):
                self.assertEqual(registro['sha256'], sha256(exemplo.PACOTE / arquivo))
                self.assertEqual(registro['mapa'], extrair_pdf.mapa_pdf(exemplo.PACOTE / arquivo))

    def test_pdf_fora_do_mapa_ou_outra_versao_do_extrator_e_medido(self):
        from unittest.mock import patch
        medidos = []
        medir = lambda pdf: medidos.append(Path(pdf).name) or {'paginas': {'1': {'corpo': True, 'imagem_no_corpo': 0}}}
        mapear = exemplo.mapeador_do_pacote(medir=medir)
        contrato = exemplo.PACOTE / 'documentos/contrato_041_2025_sintetico.pdf'
        self.assertEqual(mapear(contrato)['paginas']['1']['corpo'], True)
        self.assertEqual(medidos, [], 'o do pacote não é medido')
        with tempfile.TemporaryDirectory() as pasta:
            outro = Path(pasta) / 'outro.pdf'
            outro.write_bytes(contrato.read_bytes() + b'%% fim')
            mapear(outro)
        self.assertEqual(medidos, ['outro.pdf'])
        with patch.object(extrair_pdf, 'VERSAO_EXTRATOR', '99'):
            exemplo.mapeador_do_pacote(medir=medir)(contrato)
        self.assertEqual(medidos, ['outro.pdf', 'contrato_041_2025_sintetico.pdf'])


class TrechoDoPacoteTest(unittest.TestCase):
    """B of the Lume's pass on the preview: what the package says the AI suggests, or the boards hold, is in the passage
    of the evidence it cites. Synthetic package, plain comparison (accents, case and punctuation aside)."""

    @classmethod
    def setUpClass(cls):
        cls.conteudo = exemplo.pacote()['conteudo']
        evidencias = [v for a in cls.conteudo['achados'] for v in a['evidencias']]  # E001... in the order montar numbers them
        cls.trechos = {f'E{n:03d}': v['trecho'] for n, v in enumerate(evidencias, 1)}

    def em(self, termo, evidencia):
        self.assertIn(evidencia, self.trechos, f'{evidencia} não existe no pacote')
        self.assertTrue(sugestoes_quadros._no_trecho(termo, [self.trechos[evidencia]]),
                        f'{termo!r} não está no trecho de {evidencia}: {self.trechos[evidencia]!r}')

    def test_toda_sugestao_esta_no_trecho_que_cita(self):
        sugestoes = [self.conteudo['sugestao']]
        for sugestao in sugestoes:
            campos, citadas = sugestao['campos'], sugestao['evidencias']
            if sugestao['tipo'] in ('pessoa', 'organizacao'):
                for nome in (campos['nome'], *campos['variantes']):
                    self.assertTrue(any(sugestoes_quadros._no_trecho(nome, [self.trechos[e]]) for e in citadas),
                                    f'{nome!r} não está em nenhum trecho citado ({citadas})')
            elif sugestao['tipo'] == 'acontecimento':
                for data in campos['datas']:
                    self.assertTrue(sugestoes_quadros._data_no_trecho(data, self.trechos[citadas[data['fonte']]]), data)

    def test_a_sugestao_antiga_para_a_montagem(self):
        """The defect itself: the suggestion citing the value's passage (E001) fails this test's comparison, and the
        set-up refuses it with the rule the model's suggestions pass (nothing reaches the map)."""
        import hashlib
        import re
        self.assertFalse(sugestoes_quadros._no_trecho('Construtora Horizonte Azul Ltda.', [self.trechos['E001']]))
        with tempfile.TemporaryDirectory() as pasta:
            copia = Path(pasta) / 'pacote'
            shutil.copytree(exemplo.PACOTE, copia)
            conteudo = (copia / 'conteudo.json').read_text(encoding='utf-8')
            antigo = conteudo.replace('"achado_id": "A005", "evidencias": ["E005"]', '"achado_id": "A001", "evidencias": ["E001"]')
            self.assertNotEqual(antigo, conteudo)
            (copia / 'conteudo.json').write_bytes(antigo.encode('utf-8'))
            descricao = (copia / 'pacote.json').read_text(encoding='utf-8')
            descricao = re.sub(r'("conteudo.json": ")[0-9a-f]{64}', lambda m: m[1] + hashlib.sha256(antigo.encode('utf-8')).hexdigest(), descricao)
            (copia / 'pacote.json').write_bytes(descricao.encode('utf-8'))
            env = Ambiente()
            self.addCleanup(env.cleanup)
            with self.assertRaisesRegex(ValueError, r'sugestão recusada \(nome_fora_do_trecho\)'):
                exemplo.montar(env.root, 'conta-sintetica', mapear=extrair_pdf.mapa_pdf, pasta=copia)

    def test_todo_item_dos_quadros_esta_no_trecho_que_cita(self):
        quadros = self.conteudo['quadros']
        self.assertEqual(set(quadros), {'hipotese', 'acontecimento', 'tabela'})
        texto_do_item = {'hipotese': quadros['hipotese']['enunciado'], 'acontecimento': quadros['acontecimento']['descricao'],
                         'tabela': ' '.join(c['item']['valor'] for c in (r['celulas'] for r in quadros['tabela']['linhas']))}
        for nome, item in quadros.items():
            self.assertTrue(item['evidencias'], nome)
            for vinculo in item['evidencias']:
                self.assertTrue(vinculo['termos'], (nome, vinculo['evidencia']))
                for termo in vinculo['termos']:
                    self.assertTrue(sugestoes_quadros._no_trecho(termo, [texto_do_item[nome]]),
                                    f'{termo!r} não está no próprio item ({nome})')
                    self.em(termo, vinculo['evidencia'])
        evento = quadros['acontecimento']
        for data in evento['datas']:
            self.assertTrue(sugestoes_quadros._data_no_trecho(data, self.trechos[evento['evidencias'][data['fonte']]['evidencia']]), data)
        tabela = quadros['tabela']
        for linha in tabela['linhas']:
            for coluna in tabela['colunas']:
                celula = linha['celulas'][coluna['id']]
                evidencia = tabela['evidencias'][celula['fonte']]['evidencia']
                if coluna['tipo'] == 'monetario':  # 8750000.00 -> 8.750.000,00, as the passage writes it
                    inteiro, centavos = celula['valor'].split('.')
                    escrito = f'{int(inteiro):,}'.replace(',', '.') + ',' + centavos
                    self.assertIn(escrito, self.trechos[evidencia], (celula, evidencia))
                else:
                    self.em(celula['valor'], evidencia)


class MontagemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Ambiente()
        cls.root = cls.env.root
        cls.info = exemplo.montar(cls.root, 'conta-sintetica', mapear=extrair_pdf.mapa_pdf)
        cls.caso = cls.info['caso']

    @classmethod
    def tearDownClass(cls):
        cls.env.cleanup()

    def test_marca_do_exemplo(self):
        marca = exemplo.marca(self.root, self.caso)
        self.assertEqual((marca['conta'], marca['versao_pacote']), ('conta-sintetica', '2'))
        self.assertEqual(marca['pacote_sha256'], exemplo.pacote()['sha256'])
        self.assertIsNone(exemplo.marca(self.root, 'alpha'))  # a real case has no mark

    def test_analise_pronta_com_achados_revisados_e_lacuna(self):
        dados, _ = carregar(self.root, self.caso, 'R001', 'r3_sintese')
        self.assertEqual([(a['id'], a['versoes'][-1]['natureza']) for a in dados['achados']],
                         [('A001', 'declaracao_documental'), ('A002', 'declaracao_documental'),
                          ('A003', 'alegacao_atribuida'), ('A004', 'pendencia'), ('A005', 'declaracao_documental')])
        self.assertEqual([(d['achado_id'], d['destino']) for d in dados['destinos']],
                         [('A001', 'incluido'), ('A002', 'incluido'), ('A003', 'incluido'), ('A004', 'pendencia'),
                          ('A005', 'incluido')])
        briefing = (self.root / f'execucoes/{self.caso}/R001/saidas/08_briefing.md').read_text(encoding='utf-8')
        self.assertIn('## Lacunas e diligências', briefing)
        self.assertNotIn('{E00', briefing)
        self.assertTrue((self.root / f'execucoes/{self.caso}/R001/saidas/achados/indices/g1').is_dir())

    def test_sugestao_aberta_e_diligencia(self):
        sugestoes = sugestoes_quadros.listar(self.root, self.caso, {'caso': self.caso, 'quadro': 'mapa'})
        self.assertEqual(sugestoes['contagem']['abertas'], 1)
        self.assertEqual(sugestoes['sugestoes'][0]['estado'], 'aberta')
        # The evidence the suggestion cites is the passage that names the company (line 4), not the value's (line 6).
        dados, _ = carregar(self.root, self.caso, 'R001', 'r3_sintese')
        trechos = {e['id']: (e['trecho'], e['localizador']['linha_inicio']) for e in dados['evidencias']}
        citada, = exemplo.pacote()['conteudo']['sugestao']['evidencias']
        self.assertIn('Construtora Horizonte Azul Ltda.', trechos[citada][0])
        self.assertEqual(trechos[citada][1], 4)

    def test_os_sete_quadros_tem_conteudo_ligado_ao_trecho(self):
        """Item 12 of the Lume's pass: hypothesis, timeline and table are not empty, each linked to the passage."""
        import evidencias
        import hipoteses
        import linha_tempo
        import tabelas_apuracao
        hipotese, = (h['estado'] for h in hipoteses.listar(self.root, self.caso))
        self.assertIn('chuvas acima da média', hipotese['enunciado'])
        evento, = (e['estado'] for e in linha_tempo.listar(self.root, self.caso))
        self.assertEqual([(d['tipo'], d['valor']) for d in evento['datas']], [('assinatura', '2025-03-03')])
        tabela, = (q['estado'] for q in tabelas_apuracao.listar(self.root, self.caso))
        self.assertEqual([r['celulas']['valor']['valor'] for r in tabela['linhas']], ['8750000.00', '2187500.00', '10937500.00'])
        self.assertEqual({r['celulas']['valor']['estado'] for r in tabela['linhas']}, {'extraido'})
        # Each link resolves against the original, on the line of the passage it cites (the contract's date is line 8).
        dados, _ = carregar(self.root, self.caso, 'R001', 'r3_sintese')
        linhas = {e['id']: e['localizador']['linha_inicio'] for e in dados['evidencias']}
        for item in (hipotese, evento, tabela):
            lidos = evidencias.conferir_vinculos(self.root, self.caso, item['evidencias'])
            self.assertEqual({v['estado'] for v in lidos}, {'conferida'}, lidos)
            for v in lidos:
                self.assertEqual(v['localizador']['linha_inicio'], linhas[v['referencia']['evidencia_id']])
        self.assertEqual(linhas[evento['evidencias'][0]['referencia']['evidencia_id']], 8)
        lista = diligencias.listar(self.root, self.caso)
        self.assertEqual(lista['total'], 1)
        self.assertIn('extrato de pagamentos', json.dumps(lista['resultados'][0], ensure_ascii=False))

    def test_achado_conferido_pela_pessoa_ficticia(self):
        import revisao_humana
        from comum import ler_json
        pasta = self.root / f'execucoes/{self.caso}/R001/saidas/revisao_humana/r3_sintese/eventos'
        evento, = [ler_json(p) for p in pasta.glob('*.json')]
        self.assertEqual((evento['achado_id'], evento['estado'], evento['origem'], evento['responsavel']),
                         ('A001', 'conferida_no_original', revisao_humana.ORIGEM_EXEMPLO, 'Revisora fictícia do exemplo'))
        self.assertNotIn('conta_id', evento)

    def test_texto_da_materia_com_tres_sinais_e_um_convite(self):
        import conferencia_redacao
        registro, = conferencia_redacao.COLECAO.listar(self.root, self.caso)
        visao = conferencia_redacao.conferencia(self.root, self.caso, registro['id'])
        estados = [a['estado'] for a in visao['afirmacoes']]
        self.assertEqual(estados, ['suportada', 'suporte_parcial', 'sem_suporte', 'suportada'])
        self.assertNotIn('revisada_por_humano', estados)  # the fourth signal is the person's to make

    def test_a_origem_do_exemplo_nunca_vale_fora_dele(self):
        """Maestro's condition 1: the pacote_de_exemplo origin is accepted only through exemplo.py, in a case with the
        example mark checked on the server; no route takes it, and a history that carries it in a real case is refused."""
        import revisao_humana
        import rotas_achados
        _, manifesto = carregar(self.root, self.caso, 'R001', 'r3_sintese')
        pedido = dict(achado_id='A002', achado_versao=1, registros_sha256=manifesto['registros_sha256'],
                      estado='conferida_no_original')
        with self.assertRaisesRegex(ValueError, 'só vale na apuração de exemplo'):
            revisao_humana.salvar_do_exemplo(self.root, 'alpha', 'R001', 'r3_sintese', **pedido)
        with self.assertRaisesRegex(ValueError, 'origem da conferência é do servidor'):
            rotas_achados.executar(self.root, 'achados-revisao-salvar',
                                   {'revisao': 'r3_sintese', 'origem': revisao_humana.ORIGEM_EXEMPLO, **pedido},
                                   {'id': 'conta-sintetica', 'nome': 'Pessoa'}, self.caso, 'R001', None)
        marca = self.root / f'casos/{self.caso}/exemplo.json'
        guardada = marca.read_bytes()
        marca.unlink()  # the same history, now in a case without the mark: the fictitious mark does not load
        try:
            run = self.root / f'execucoes/{self.caso}/R001'
            with self.assertRaisesRegex(ValueError, 'Histórico de revisão humana inválido'):
                revisao_humana._historico(run, 'r3_sintese', manifesto['registros_sha256'])
            with self.assertRaisesRegex(ValueError, 'só vale na apuração de exemplo'):
                revisao_humana.salvar_do_exemplo(self.root, self.caso, 'R001', 'r3_sintese', **pedido)
        finally:
            marca.write_bytes(guardada)

    def test_conversa_concluida_da_analise_pronta(self):
        """Lume's request: the ready analysis as a finished conversation, listed, with the question, the sources and the
        published answer, each citation opening the original; no cost."""
        import re
        from codex_apuracao import Conversas
        from test_codex_integracao import FakeServer
        manager = Conversas(self.root, FakeServer)
        self.addCleanup(manager.close)
        item, = manager.listar(self.caso)['conversas']
        self.assertEqual((item['id'], item['estado'], item['rodadas'], item['custos'], item['retomavel']),
                         (self.info['conversa'], 'concluido', ['R001'], {}, False))
        eventos = manager.eventos(item['id'])['eventos']
        self.assertEqual([e['seq'] for e in eventos], list(range(1, len(eventos) + 1)))
        tipos = [e['tipo'] for e in eventos]
        self.assertEqual((tipos[0], tipos[-2], tipos[-1]), ('pergunta', 'resposta', 'estado'))
        resposta = eventos[-2]['dados']
        self.assertTrue(resposta['publicada'] and resposta['fase'] == 'final_answer')
        fontes = {e['dados']['referencia']: e['dados'] for e in eventos if e['tipo'] == 'fonte'}
        self.assertEqual(len(fontes), tipos.count('fonte'))  # one source per passage (N1 of the Coruja)
        citadas = set(re.findall(r'\[fonte:([^\]\n]+)\]', resposta['texto']))
        self.assertTrue(citadas and citadas <= set(fontes))
        for referencia in citadas:
            caminho = manager.fonte(item['id'], referencia)
            self.assertEqual(sha256(caminho), fontes[referencia]['original_sha256'])
        self.assertNotIn('uso', tipos)
        execucao = json.loads((self.root / f'execucoes/{self.caso}/R001/saidas/codex_execucao.json').read_text(encoding='utf-8'))
        self.assertEqual((execucao['estado'], execucao['publicacao_achados']['revisao']), ('concluido', 'r3_sintese'))

    def test_marca_traz_a_conversa_e_o_convite(self):
        import conferencia_redacao
        marca = exemplo.marca(self.root, self.caso)
        self.assertEqual(marca['conversa'], self.info['conversa'])
        registro, = conferencia_redacao.COLECAO.listar(self.root, self.caso)
        convite = marca['convite_a_revisar']
        self.assertEqual(convite['redacao_id'], registro['id'])
        afirmacao = next(a for a in registro['estado']['afirmacoes'] if a['id'] == convite['afirmacao_id'])
        self.assertEqual(afirmacao['texto'].strip(), 'O novo valor global é de R$ 10.937.500,00.')

    def test_sem_custo_e_o_ocr_e_o_do_pacote(self):
        """The scanned measurement is read by the OCR frozen in the package (generated inside the Docker image, with
        Tesseract): its lines are exactly the file's, and the engine is recorded. Never written by hand."""
        run = self.root / f'execucoes/{self.caso}/R001'
        self.assertEqual(list((run / 'saidas').glob('api_uso_*.json')), [])
        manifesto = json.loads((self.root / f'casos/{self.caso}/manifesto.json').read_text(encoding='utf-8'))
        medicao = next(d for d in manifesto['documentos'] if 'medicao' in d['nome_recebido'])
        self.assertEqual(set(medicao['extracao_pdf']['paginas_origem'].values()), {'ocr'})
        self.assertEqual(medicao['extracao_pdf']['paginas_ocr'], [1])
        congelado = json.loads((exemplo.PACOTE / 'ocr_medicao.json').read_text(encoding='utf-8'))
        self.assertIn(congelado['motor'], json.dumps(medicao['extracao_pdf'], ensure_ascii=False))
        derivado = (self.root / medicao['derivados'][0]['arquivo']).read_text(encoding='utf-8')
        for linha in congelado['linhas'][0]:
            self.assertIn(linha, derivado)


if __name__ == '__main__':
    unittest.main()
