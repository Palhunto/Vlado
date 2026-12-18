"""Leitor e editor na fila de envio (GET /api/fila) com documento de fonte protegida (pedido do Maestro, 18/12).

A 469d3f16 fez a troca da fila falhar fechado em três estados: lote lido e ainda não publicado que repete o protegido, apuração
na lixeira e manifesto ilegível. A Coruja mediu com a administradora e a convidada; aqui, os papéis leitor e editor, que a troca
não olha (``_fila_sem_protegidos`` não recebe a conta). Modo piloto com contas sintéticas; extração real pela fila. Só teste.
"""
import json
from pathlib import Path
import sys
import threading
import unittest
import uuid
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
import cadastrar_documentos as cadastro  # noqa: E402
from comum import ler_json  # noqa: E402
import fila_extracao  # noqa: E402
import fonte_protegida  # noqa: E402
import origens  # noqa: E402
from test_autorizacao import Http  # noqa: E402
from test_fila_extracao import gravador  # noqa: E402

CONTEUDO = b'Documento novo sintetico.\n'


class FilaPorPapelTest(Http):
    def setUp(self):
        super().setUp()
        self.conta('Leo', 'leo', papel='leitor', casos=['alpha'])
        self.conta('Eva', 'eva', papel='editor', casos=['alpha'])
        self.papeis = {'leitor': self.entrar('leo'), 'editor': self.entrar('eva')}
        self.lote = self.server.fila.receber('alpha', gravador(('novo.txt', CONTEUDO)), natureza='sinteticos')
        self.server.fila.aguardar(self.lote, 60)
        doc = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                   if d.get('nome_recebido') == 'novo.txt')
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['id'],
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'},
                          {'id': 'conta-sintetica', 'nome': 'Conta Sintética'})
        self.assertIn(doc['id'], fonte_protegida.protegidos(self.root, 'alpha'))
        self.doc = doc

    def fila(self, sessao, consulta):
        status, _, corpo = self.get(sessao, '/api/fila?' + consulta)
        return status, json.loads(corpo or b'{}')

    def test_os_dois_papeis_leem_o_lote_publicado_so_com_o_rotulo(self):
        # controle: com tudo legível, os dois papéis alcançam o lote, e o nome protegido sai como rótulo
        for papel, sessao in self.papeis.items():
            with self.subTest(papel=papel):
                status, corpo = self.fila(sessao, 'lote=' + self.lote)
                self.assertEqual(status, 200, corpo)
                self.assertEqual([a['nome'] for a in corpo['lote']['arquivos']], [fonte_protegida.rotulo(self.doc['id'])])
                self.assertNotIn('novo.txt', json.dumps(corpo, ensure_ascii=False))

    def test_lote_nao_publicado_que_repete_o_protegido(self):
        dentro, soltar, original = threading.Event(), threading.Event(), fila_extracao.publicar_lote

        def segurar(*args, **kwargs):
            dentro.set()
            soltar.wait(60)
            return original(*args, **kwargs)
        respostas = {}
        with mock.patch.object(fila_extracao, 'publicar_lote', segurar):
            try:
                lote = self.server.fila.receber('alpha', gravador(('novo reenviado.txt', CONTEUDO), ('anexo publico.txt', b'Anexo.\n')),
                                                natureza='sinteticos')
                self.assertTrue(dentro.wait(60), 'o lote não chegou à publicação')
                for papel, sessao in self.papeis.items():
                    for consulta in ('lote=' + lote, 'caso=alpha', ''):
                        respostas[papel, consulta] = self.fila(sessao, consulta)
            finally:
                soltar.set()
            self.server.fila.aguardar(lote, 60)
        for (papel, consulta), (status, corpo) in respostas.items():
            with self.subTest(papel=papel, consulta=consulta):
                self.assertEqual(status, 200, corpo)
                texto = json.dumps(corpo, ensure_ascii=False)
                self.assertNotIn('novo reenviado', texto)
                self.assertNotIn('novo.txt', texto)
                lotes = [corpo['lote']] if 'lote' in corpo else corpo['lotes']
                segurado = next(item for item in lotes if item['lote'] == lote)
                self.assertEqual([a['nome'] for a in segurado['arquivos']],
                                 [fonte_protegida.rotulo(self.doc['id']), 'anexo publico.txt'])

    def test_lote_que_falha_ao_reler_o_protegido_nao_traz_o_outro_nome(self):
        # N1 of the Tranca on 1be23aed (P56): the batch that failed named the file in its reason, and the resend of a protected
        # document under another name is in no receipt, so the swap did not know it. The real path: the first read failed (the
        # resend is read again), the resend has another name, and its read fails in both attempts.
        conteudo = b'%PDF-1.4\n% PDF sintetico: as leituras abaixo sao simuladas.\n'

        def leitura_com_erro(tarefa, **kwargs):
            return {'resultado': cadastro.resultado_sem_extracao('pdf', '.pdf', 'Falha sintética.'), 'derivado': None}
        with mock.patch.object(cadastro, 'extrair_item', leitura_com_erro):
            primeiro = self.server.fila.receber('alpha', gravador(('relato da fonte.pdf', conteudo)), natureza='sinteticos')
            self.server.fila.aguardar(primeiro, 60)
        doc = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                   if d.get('nome_recebido') == 'relato da fonte.pdf')
        self.assertEqual(doc['extracao_pdf']['estado'], 'erro')
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['id'],
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'},
                          {'id': 'conta-sintetica', 'nome': 'Conta Sintética'})
        chamadas = []

        def leitura_que_quebra(tarefa, **kwargs):
            chamadas.append(tarefa['lote'])
            raise RuntimeError('falha sintética da leitura')
        with mock.patch.object(cadastro, 'extrair_item', leitura_que_quebra), \
                self.assertLogs('vlado.fila_extracao', 'WARNING'):
            lote = self.server.fila.receber('alpha', gravador(('anexo publico.txt', b'Anexo.\n'),
                                                              ('Zefa reenviado.pdf', conteudo)), natureza='sinteticos')
            with self.assertRaisesRegex(ValueError, r'falha inesperada ao ler o arquivo 2 de 2\. '):
                self.server.fila.aguardar(lote, 60)
        self.assertEqual(chamadas, [lote] * fila_extracao.MAX_TENTATIVAS)  # read again, as the protected document's resend
        for papel, sessao in self.papeis.items():
            for consulta in ('lote=' + lote, 'caso=alpha', ''):
                with self.subTest(papel=papel, consulta=consulta):
                    status, corpo = self.fila(sessao, consulta)
                    self.assertEqual(status, 200, corpo)
                    self.assertNotIn('zefa', json.dumps(corpo, ensure_ascii=False).lower())
                    lotes = [corpo['lote']] if 'lote' in corpo else corpo['lotes']
                    nosso = next(item for item in lotes if item['lote'] == lote)
                    self.assertEqual(nosso['estado'], 'falha')
                    self.assertEqual([a['nome'] for a in nosso['arquivos']],
                                     ['anexo publico.txt', fonte_protegida.rotulo(doc['id'])])
                    self.assertEqual(nosso['arquivos'][1]['repetido']['documento_id'], doc['id'])

    def test_apuracao_na_lixeira(self):
        status, corpo = self.post(self.admin, 'excluir', {'tipo': 'caso', 'caso': 'alpha'})
        self.assertEqual(status, 200, corpo)
        for papel, sessao in self.papeis.items():
            with self.subTest(papel=papel):
                status, corpo = self.fila(sessao, '')
                self.assertEqual(status, 200, corpo)
                self.assertNotIn('novo.txt', json.dumps(corpo, ensure_ascii=False))
                self.assertIn(self.lote, [lote['lote'] for lote in corpo['lotes']], 'o lote continua na fila (24 h)')
                for lote in corpo['lotes']:
                    self.assertEqual(({a['nome'] for a in lote['arquivos']}, lote['recibo']), ({None}, None))

    def test_manifesto_ilegivel(self):
        (self.root / 'casos/alpha/manifesto.json').write_text('{"documentos": [', encoding='utf-8')
        for papel, sessao in self.papeis.items():
            for consulta in ('caso=alpha', 'lote=' + self.lote, ''):
                with self.subTest(papel=papel, consulta=consulta):
                    status, corpo = self.fila(sessao, consulta)
                    self.assertEqual(status, 200, corpo)
                    self.assertNotIn('novo.txt', json.dumps(corpo, ensure_ascii=False))
                    lotes = [corpo['lote']] if 'lote' in corpo else corpo['lotes']
                    nosso = next(item for item in lotes if item['lote'] == self.lote)
                    self.assertEqual(([a['nome'] for a in nosso['arquivos']], nosso['recibo']), ([None], None))


if __name__ == '__main__':
    unittest.main()
