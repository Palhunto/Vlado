"""Dossiê de verificação, D2: o modelo montado do estado salvo e o resumo (R-DOS-4, R-DOS-10).

A apuração sintética tem um texto de três afirmações: a primeira ligada à evidência E001 (sustentada), a segunda a E002 (parcial), a terceira
sem evidência (sem suporte documental). Sem modelo e sem rede.
"""
import json
from pathlib import Path
import sys
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
import caderno
import conferencia_redacao as redacao
import diligencias
import dossie
import origens
import outro_lado
import publicacao
import rotas_dossie
from test_conferencia_redacao import Fontes

CONTA = {'id': 'conta-ana', 'nome': 'Ana Lima'}
TEXTO = 'A fonte declara valor 12. O valor foi pago em 2021. A obra parou em março.'
QUANDO = {'data': '2026-11-25', 'hora': '14:30', 'fuso': 'America/Sao_Paulo'}


class Base(Fontes, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.preparar(env, second)
        record = self.criar(TEXTO)
        record = self.vincular(record, 0, [self.link(self.ia('E001'))])
        record = self.vincular(record, 1, [self.link(self.ia('E002'), suporte='parcial')])
        self.record = record

    def modelo(self, **extra):
        return dossie.montar(self.root, 'alpha', self.record['id'], **extra)

    def afirmacao(self, modelo, identificador):
        return next(a for a in modelo['afirmacoes'] if a['identificador'] == identificador)

    def classificar(self, indice, tipo='fato_documentado'):
        self.record = redacao.classificar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                               afirmacao_id=self.record['estado']['afirmacoes'][indice]['id'], tipo=tipo), CONTA)

    def justificar(self, indice, tipo='fato_notorio'):
        self.record = redacao.justificar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                              afirmacao_id=self.record['estado']['afirmacoes'][indice]['id'],
                                                              justificativa={'tipo': tipo, 'motivo': 'Motivo do editor.'}), CONTA)

    def contato(self, afirmacoes=('AF-alpha-01',), **extra):
        d = diligencias.salvar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Ana Lima', 'origem': None, 'acao': 'Ouvir',
                                           'responsavel': 'Ana Lima', 'prazo': None, 'tipo': 'outro_lado', 'destinatario': 'Secretário de Obras'}, 'criar', CONTA)['id']
        return outro_lado.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'diligencia_id': d, 'canal': 'email',
                                                'contatado_em': QUANDO, 'afirmacoes': list(afirmacoes), **extra}, CONTA)

    def publicar(self, texto=TEXTO):
        return publicacao.registrar(self.root, self.base(texto_id=self.record['id'], titulo='A obra', veiculo='Jornal', autores=['Rita'],
                                                         url='https://jornal.example/obra', publicado_em=QUANDO, texto=texto), CONTA)


class ModeloTest(Base):
    def test_antes_da_publicacao_o_dossie_diz_e_traz_as_afirmacoes_da_mesa_na_ordem(self):
        m = self.modelo()
        self.assertEqual((m['versao'], m['cabecalho']['antes_da_publicacao'], m['cabecalho']['publicacao']), ('interno', True, None))
        self.assertIn('Antes da publicação: texto da versão 1 na Mesa, não o publicado.', m['cabecalho']['aviso_antes_da_publicacao'])
        self.assertEqual([a['identificador'] for a in m['afirmacoes']], ['AF-alpha-01', 'AF-alpha-02', 'AF-alpha-03'])
        self.assertTrue(all(not a['publicada'] and a['trecho_publicado'] is None for a in m['afirmacoes']))

    def test_com_a_publicacao_traz_o_trecho_publicado_com_paragrafo_e_tira_o_que_ficou_fora(self):
        self.publicar('Abertura.\n\nA fonte declara valor 12. A obra parou em março.')
        m = self.modelo()
        self.assertEqual(m['cabecalho']['publicacao']['url'], 'https://jornal.example/obra')
        self.assertEqual([a['identificador'] for a in m['afirmacoes']], ['AF-alpha-01', 'AF-alpha-03'])
        primeira = self.afirmacao(m, 'AF-alpha-01')
        self.assertEqual((primeira['publicada'], primeira['trecho_publicado']['texto'], primeira['trecho_publicado']['paragrafo']),
                         (True, 'A fonte declara valor 12.', 3 - 1))
        self.assertEqual([f['identificador'] for f in m['fora_da_publicacao']], ['AF-alpha-02'])
        self.assertEqual(m['resumo']['fora_da_publicacao'], 1)
        self.assertFalse(m['cabecalho']['antes_da_publicacao'])

    def test_estado_do_suporte_e_quem_decidiu_separando_pessoa_de_ia(self):
        m = self.modelo()
        self.assertEqual([a['estado_do_suporte'] for a in m['afirmacoes']], ['sustentada', 'parcial', 'sem_suporte_documental'])
        self.assertEqual(self.afirmacao(m, 'AF-alpha-01')['quem_decidiu'], {'quem': 'ia_somente', 'decisao': None, 'por': None, 'em_utc': None, 'observacao': None})
        self.record = self.revisar(self.record, 0, conta=CONTA)
        decidiu = self.afirmacao(self.modelo(), 'AF-alpha-01')['quem_decidiu']
        self.assertEqual((decidiu['quem'], decidiu['decisao'], decidiu['por']), ('pessoa', 'conferida_no_original', 'Ana Lima'))
        self.assertRegex(decidiu['em_utc'], r'^\d{4}-\d{2}-\d{2}T')

    def test_a_evidencia_traz_documento_localizador_trecho_hashes_e_a_origem_registrada(self):
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['documento_id'],
                                      'documento_sha256': doc['sha256'], 'tipo': 'download', 'url': 'https://tce.example/doc/1', 'baixado_em': QUANDO}, CONTA)
        e = self.afirmacao(self.modelo(), 'AF-alpha-01')['evidencias'][0]
        self.assertTrue(e['disponivel'])
        self.assertEqual((e['papel'], e['natureza'], e['forca'], e['documento']['id'], e['documento']['nome']),
                         ('suporte', 'declaracao_documental', 'Declaração documental', 'D001', 'texto.txt'))
        self.assertEqual((e['trecho'], e['localizador']['legivel'], e['hash_do_original']), ('A fonte declara valor 12.', 'D001 · linha 1', doc['sha256']))
        self.assertEqual(e['origem_do_documento']['url'], 'https://tce.example/doc/1')
        self.assertEqual(e['texto_da_pagina']['status'], 'nao_aplicavel')
        self.assertIsNone(e['hash_do_derivado'])

    def test_origem_nao_registrada_fica_nula_e_nao_inventada(self):
        e = self.afirmacao(self.modelo(), 'AF-alpha-01')['evidencias'][0]
        self.assertIsNone(e['origem_do_documento'])

    def test_documento_de_fonte_protegida_sai_sem_nome_e_a_afirmacao_vira_apoiada_em_fonte_protegida(self):
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['documento_id'],
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        a = self.afirmacao(self.modelo(), 'AF-alpha-01')
        e = a['evidencias'][0]
        self.assertEqual((e['documento']['nome'], e['documento']['rotulo']), (None, 'Documento de fonte protegida D001'))
        self.assertEqual(a['estado_do_suporte'], 'apoiada_em_fonte_protegida')
        self.assertEqual(self.modelo()['anexos']['documentos'][0]['nome'], None)

    def test_justificativa_de_fonte_protegida_tambem_marca_o_estado(self):
        self.justificar(2, 'fonte_protegida')
        self.assertEqual(self.afirmacao(self.modelo(), 'AF-alpha-03')['estado_do_suporte'], 'apoiada_em_fonte_protegida')

    def test_o_outro_lado_a_atribuicao_e_o_calculo_vem_ligados_a_afirmacao(self):
        self.contato(('AF-alpha-01', 'AF-alpha-02'))
        self.classificar(0, 'fato_documentado')
        a = self.afirmacao(self.modelo(), 'AF-alpha-01')
        self.assertEqual((a['outro_lado']['registrado'], a['outro_lado']['contatos'][0]['contato']['quem'], a['outro_lado']['aviso']),
                         (True, 'Secretário de Obras', None))
        sem = self.afirmacao(self.modelo(), 'AF-alpha-03')
        self.assertEqual((sem['outro_lado']['registrado'], sem['outro_lado']['aviso']), (False, 'Sem registro de busca do outro lado.'))
        self.assertEqual(a['tipo_de_enunciado']['rotulo'], 'Fato documentado')

    def test_o_que_o_corpus_traz_contra_ou_nada_encontrado(self):
        a = self.afirmacao(self.modelo(), 'AF-alpha-01')
        self.assertEqual((a['o_que_o_corpus_traz_contra']['nada_encontrado'], a['o_que_o_corpus_traz_contra']['ressalva']),
                         (True, 'A ausência na busca não prova ausência.'))

    def test_o_historico_da_afirmacao_e_as_correcoes_publicadas(self):
        self.publicar()
        registro = publicacao.COLECAO.listar(self.root, 'alpha')[0]
        publicacao.corrigir(self.root, self.base(id=registro['id'], anterior_sha256=registro['sha256'], em=QUANDO, o_que_mudou='Mês corrigido.',
                                                 afirmacoes=['AF-alpha-03']), CONTA)
        m = self.modelo()
        a = self.afirmacao(m, 'AF-alpha-03')
        self.assertEqual([c['o_que_mudou'] for c in a['historico']['correcoes_publicadas']], ['Mês corrigido.'])
        self.assertEqual([(v['versao_do_texto'], v['texto']) for v in a['historico']['versoes_da_afirmacao']], [(1, 'A obra parou em março.')])
        self.assertEqual(self.afirmacao(m, 'AF-alpha-01')['historico']['correcoes_publicadas'], [])

    def test_o_resumo_conta_estados_documentos_e_outro_lado(self):
        self.contato(('AF-alpha-01',), resposta={'forma': 'literal', 'texto': 'Sem comentários.', 'recebida_em': '2026-11-26'})
        r = self.modelo()['resumo']
        self.assertEqual(r['por_estado'], {'sustentada': 1, 'parcial': 1, 'sem_suporte_documental': 1, 'apoiada_em_fonte_protegida': 0, 'ajuste_pedido': 0})
        self.assertEqual((r['afirmacoes'], r['documentos_usados'], r['outro_lado']), (3, 1, {'procurados': 1, 'responderam': 1}))

    def test_o_recibo_do_cadastro_citado_nao_conta_como_documento_usado(self):
        # A evidência parcial (E002, em D001) passa a ser do recibo do cadastro (comum.RECIBO_ID), como a de um achado que
        # o cita: fica na afirmação, mas o resumo não a conta entre os documentos do caso. Um documento antigo do
        # manifesto chamado RECIBO segue contando.
        evidencia = dossie._evidencia

        def do_recibo(root, case, vinculo, contexto, claim_id=None):
            e = evidencia(root, case, vinculo, contexto, claim_id)
            return {**e, 'documento_id': 'RECIBO'} if e.get('disponivel') and e.get('suporte') == 'parcial' else e
        with patch.object(dossie, '_evidencia', do_recibo):
            m = self.modelo()
            self.assertIn('RECIBO', [e['documento_id'] for a in m['afirmacoes'] for e in a['evidencias']])
            self.assertEqual(m['resumo']['documentos_usados'], 1)
            contexto = dossie._contexto
            with patch.object(dossie, '_contexto', lambda *a, **k: (lambda c: {**c, 'documentos': {**c['documentos'], 'RECIBO': {'id': 'RECIBO'}}})(contexto(*a, **k))):
                self.assertEqual(self.modelo()['resumo']['documentos_usados'], 2)

    def test_as_declaracoes_fixas_sempre_vem(self):
        codigos = [d['codigo'] for d in self.modelo()['declaracoes_fixas']]
        self.assertEqual(codigos, ['hash', 'relogio', 'ocr', 'ia', 'ausencia', 'nao_e_parecer'])

    def test_os_anexos_documentos_e_contatos(self):
        self.contato(('AF-alpha-01',))
        anexos = self.modelo()['anexos']
        self.assertEqual([d['documento_id'] for d in anexos['documentos']], ['D001'])
        self.assertEqual(len(anexos['pedidos_de_lai_e_contatos']['contatos_do_outro_lado']), 1)
        self.assertEqual(anexos['capturas_web'], [])


class IncompletasTest(Base):
    def test_cada_campo_obrigatorio_que_falta_marca_a_afirmacao_incompleta_e_nunca_a_omite(self):
        m = self.modelo()
        self.assertEqual(len(m['afirmacoes']), 3)
        for a in m['afirmacoes']:
            self.assertFalse(a['completa'])
            self.assertIn('tipo_de_enunciado', a['faltam'])
            self.assertIn('outro_lado', a['faltam'])
        self.assertEqual(self.afirmacao(m, 'AF-alpha-03')['faltam'], ['tipo_de_enunciado', 'outro_lado', 'justificativa'])
        self.assertEqual(self.afirmacao(m, 'AF-alpha-01')['faltam_rotulos'], ['falta o tipo de enunciado', 'falta o registro do outro lado'])
        self.assertEqual(m['resumo']['incompletas'], 3)

    def test_afirmacao_com_tudo_fica_completa(self):
        self.classificar(0)
        self.contato(('AF-alpha-01',))
        a = self.afirmacao(self.modelo(), 'AF-alpha-01')
        self.assertEqual((a['completa'], a['faltam'], a['bloqueia_a_entrega']), (True, [], False))

    def test_sem_suporte_e_sem_justificativa_bloqueia_a_entrega_e_a_justificativa_libera(self):
        a = self.afirmacao(self.modelo(), 'AF-alpha-03')
        self.assertEqual((a['estado_do_suporte'], a['bloqueia_a_entrega'], 'justificativa' in a['faltam']), ('sem_suporte_documental', True, True))
        self.justificar(2, 'opiniao')
        a = self.afirmacao(self.modelo(), 'AF-alpha-03')
        self.assertEqual((a['bloqueia_a_entrega'], 'justificativa' in a['faltam'], a['justificativa_do_editor']['tipo']), (False, False, 'opiniao'))
        self.assertEqual(a['estado_do_suporte'], 'sem_suporte_documental', 'a justificativa não muda o estado: aparece com ela')

    def test_o_ocr_nao_conferido_marca_a_afirmacao_e_a_conferencia_a_libera(self):
        """A fixture não tem PDF: a página é dada como lida por OCR para o teste. Sem conferência, falta; com ela, a afirmação não falta nada."""
        from unittest.mock import patch
        motor = {'motor': 'ocrmypdf', 'versoes': {'tesseract': '5.3.0'}}
        conferencia = {'id': 'V' + 'a' * 32, 'conferido_por': 'Ana Lima', 'conferido_em_utc': '2026-11-26T10:00:00+00:00'}
        with patch.object(dossie, '_origem_da_pagina', lambda doc, pagina: ('ocr', motor)):
            a = self.afirmacao(self.modelo(), 'AF-alpha-01')
            self.assertIn('ocr_nao_conferido', a['faltam'])
            self.assertEqual((a['evidencias'][0]['texto_da_pagina']['status'], a['evidencias'][0]['texto_da_pagina']['ocr_motor']), ('nao_conferido', motor))
            self.assertIn('OCR não conferido', a['limitacoes'])
            with patch.object(dossie.ocr_conferido, 'situacao_do_trecho', lambda *args: conferencia):
                b = self.afirmacao(self.modelo(), 'AF-alpha-01')
                self.assertNotIn('ocr_nao_conferido', b['faltam'])
                self.assertEqual((b['evidencias'][0]['texto_da_pagina']['status'], b['evidencias'][0]['texto_da_pagina']['conferencia']['conferido_por']),
                                 ('conferido', 'Ana Lima'))
                self.assertEqual(self.modelo()['resumo']['paginas_conferidas_no_original'], 1)  # a mesma página (aqui sem número) conta uma vez

class ResumoTest(Base):
    def test_o_resumo_lista_as_incompletas_com_o_que_falta_e_o_motivo_da_entrega(self):
        r = dossie.resumo(self.root, 'alpha')
        self.assertEqual(r['total'], 1)
        t = r['textos'][0]
        self.assertEqual((t['texto_id'], t['publicacao_registrada'], t['entrega_liberada']), (self.record['id'], False, False))
        self.assertEqual(t['motivo_da_entrega_bloqueada'], 'Registre a publicação para gerar a versão de entrega.')
        self.assertEqual([i['identificador'] for i in t['incompletas']], ['AF-alpha-01', 'AF-alpha-02', 'AF-alpha-03'])
        self.assertEqual([i['identificador'] for i in t['bloqueios_da_entrega']], ['AF-alpha-03'])
        self.assertEqual(t['resumo']['incompletas'], 3)
        self.assertIn('outro_lado', r['faltas'])

    def test_com_a_publicacao_e_sem_bloqueio_a_entrega_e_liberada(self):
        self.publicar()
        self.assertEqual(dossie.resumo(self.root, 'alpha')['textos'][0]['motivo_da_entrega_bloqueada'], 'Há afirmação sem suporte documental e sem justificativa.')
        self.justificar(2)
        t = dossie.resumo(self.root, 'alpha')['textos'][0]
        self.assertEqual((t['entrega_liberada'], t['motivo_da_entrega_bloqueada'], t['bloqueios_da_entrega']), (True, None, []))
        self.assertEqual(t['publicado_em']['data'], '2026-11-25')

    def test_o_resumo_diz_onde_cabe_a_conferencia_do_ocr_e_quais_afirmacoes_a_entrega_diz_apoiadas_em_fonte_protegida(self):
        """Para a tela (CONTRATO_DOSSIE, D1(d) e D5): o botão «Conferi este trecho» só onde a página veio de OCR e ninguém conferiu; a lista de «Incluir o hash na entrega»."""
        t = dossie.resumo(self.root, 'alpha')['textos'][0]
        self.assertEqual((t['ocr_pendentes'], t['apoiadas_em_fonte_protegida']), ([], []))
        motor = {'motor': 'ocrmypdf', 'versoes': {'tesseract': '5.3.0'}}
        with patch.object(dossie, '_origem_da_pagina', lambda doc, pagina: ('ocr', motor)):
            pendentes = dossie.resumo(self.root, 'alpha')['textos'][0]['ocr_pendentes']
            self.assertEqual(sorted({p['identificador'] for p in pendentes}), ['AF-alpha-01', 'AF-alpha-02'])
            primeira = next(p for p in pendentes if p['identificador'] == 'AF-alpha-01')
            self.assertEqual(set(primeira), {'identificador', 'documento_id', 'documento_sha256', 'pagina_pdf', 'trecho'})
            self.assertRegex(primeira['documento_sha256'], r'^[0-9a-f]{64}$')
            conferencia = {'id': 'V1', 'conferido_por': 'Ana Lima', 'conferido_em_utc': '2026-11-26T17:40:00+00:00'}
            with patch.object(dossie.ocr_conferido, 'situacao_do_trecho', lambda *args: conferencia):
                self.assertEqual(dossie.resumo(self.root, 'alpha')['textos'][0]['ocr_pendentes'], [], 'conferido: o botão some')
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['documento_id'],
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        apoiadas = dossie.resumo(self.root, 'alpha')['textos'][0]['apoiadas_em_fonte_protegida']
        self.assertEqual([(a['identificador'], a['documentos']) for a in apoiadas], [('AF-alpha-01', [doc['documento_id']]), ('AF-alpha-02', [doc['documento_id']])], 'as duas que citam o documento de fonte protegida')
        self.assertNotIn(doc['nome_recebido'], json.dumps(apoiadas, ensure_ascii=False))

    def test_texto_sem_afirmacoes_nao_libera_a_entrega(self):
        vazio = self.criar('Oi.', titulo='Sem frases')
        t = next(x for x in dossie.resumo(self.root, 'alpha')['textos'] if x['texto_id'] == vazio['id'])
        self.assertEqual((t['resumo']['afirmacoes'], t['entrega_liberada']), (0, False))

    def test_um_texto_so_e_texto_inexistente_ou_malformado(self):
        self.assertEqual(dossie.resumo(self.root, 'alpha', self.record['id'])['total'], 1)
        with self.assertRaisesRegex(ValueError, 'não encontrado'):
            dossie.resumo(self.root, 'alpha', 'C' + 'e' * 32)
        with self.assertRaisesRegex(ValueError, 'inválido'):
            dossie.resumo(self.root, 'alpha', 'x')

    def test_a_rota_e_a_lista_branca(self):
        r = rotas_dossie.executar(self.root, 'dossie-resumo', {'caso': 'alpha'}, CONTA)
        self.assertEqual(r['total'], 1)
        self.assertEqual(rotas_dossie.executar(self.root, 'dossie-resumo', {'caso': 'alpha', 'texto_id': self.record['id']}, CONTA)['total'], 1)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'dossie-resumo', {'caso': 'alpha', 'versao': 'entrega'}, CONTA)

    def test_a_leitura_so_le(self):
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        dossie.resumo(self.root, 'alpha')
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)


class HashDosOriginaisTest(Base):
    def test_o_hash_do_original_alterado_depois_do_cadastro_bloqueia_a_geracao(self):
        """R-DOS-4: com a conferência ligada, o original que mudou impede o dossiê; o resumo, que só conta, segue."""
        self.assertTrue(self.modelo(conferir_hashes=True)['afirmacoes'])
        origem, _ = caderno.contexto(self.root, 'alpha')
        doc = next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')
        caminho = caderno._original(self.root, origem, 'D001', doc['sha256'])[0]
        caminho.write_bytes(caminho.read_bytes() + b'\nadulterado')
        with self.assertRaisesRegex(ValueError, 'O dossiê não foi gerado: o original de D001 não é mais o arquivo recebido'):
            self.modelo(conferir_hashes=True)
        with self.assertRaisesRegex(ValueError, 'O dossiê não foi gerado'):
            dossie.verificar_originais(self.root, 'alpha', {'D001'})

    def test_o_original_que_sumiu_da_a_mesma_recusa_e_nao_um_erro_interno(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        doc = next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')
        caderno._original(self.root, origem, 'D001', doc['sha256'])[0].unlink()
        with self.assertRaisesRegex(ValueError, 'O dossiê não foi gerado: o original de D001 não é mais o arquivo recebido'):
            self.modelo(conferir_hashes=True)


if __name__ == '__main__':
    unittest.main()
