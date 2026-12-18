"""C4 do crunch de 18/12: o mesmo arquivo enviado de novo enquanto o primeiro envio ainda está na fila.

No teste do dono, três arquivos já na fila (OCR lento) foram enviados de novo: o lote novo entrou atrás,
leu tudo outra vez e terminou como "0 novos, 3 duplicados", sem aviso na hora. Agora o repetido é dito
já na resposta do envio (``repetido`` no estado do arquivo), não é lido de novo (espera o envio anterior
e entra no recibo como duplicado, com a leitura dele) e só é lido se aquele envio não o cadastrar. O já
cadastrado também é dito na hora. Dados sintéticos, modo local da fila; sem rede nem modelo.
"""
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
import cadastrar_documentos as cadastro  # noqa: E402
from comum import ler_json  # noqa: E402
import fila_extracao  # noqa: E402
from test_extracao_cadastro_pdf import HAS_PYPDF  # noqa: E402
from test_fila_extracao import Base, gravador, interno, pdf  # noqa: E402


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class RepetidoNaFilaTest(Base):
    def documento(self, ident):
        return next(d for d in ler_json(self.manifesto)['documentos'] if d['id'] == ident)

    def test_o_reenvio_durante_a_leitura_e_dito_na_hora_nao_e_lido_de_novo_e_entra_como_duplicado(self):
        conteudo = pdf(self.arquivos, 'lento.pdf', 2)
        with self.bloqueado() as bloqueio:
            primeiro = self.fila.receber('alpha', gravador(('lento.pdf', conteudo)), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))  # the first upload is being read
            segundo = self.fila.receber('alpha', gravador(('lento (1).pdf', conteudo), ('nota.txt', b'Nota sintetica nova.')),
                                        natureza='sinteticos')
            # Said at once, in the state the upload itself answers with (the route returns this same state).
            arquivos = self.publico(segundo)['arquivos']
            repetido = arquivos[0]['repetido']
            self.assertEqual((repetido['onde'], repetido['lote'], repetido['le_de_novo']), ('fila', primeiro, False))
            self.assertIn('não será lido de novo', repetido['mensagem'])
            self.assertNotIn('repetido', arquivos[1])  # a new file: the fields of always
            # Not read while the first upload is: it waits, and its batch is not published before the first one.
            time.sleep(1.5)  # several turns of the coordinator, with a free reader (2 by default)
            self.assertEqual(bloqueio.chamadas, 1)
            interno_ = interno(self.root, segundo)
            self.assertEqual((interno_['estado'], interno_['arquivos'][0]['estado']), ('enfileirado', 'enfileirado'))
            bloqueio.soltar.set()
            r1 = self.fila.aguardar(primeiro, 60)
            r2 = self.fila.aguardar(segundo, 60)
        self.assertEqual(bloqueio.chamadas, 1)  # never read a second time
        self.assertEqual((r1['novos'], r1['duplicados']), (1, 0))
        self.assertEqual((r2['novos'], r2['duplicados']), (1, 1))  # the duplicate is still registered (AGENTS.md)
        doc = r1['arquivos'][0]['documento_id']
        self.assertEqual([(a['documento_id'], a['estado'], a['nome_recebido']) for a in r2['arquivos']],
                         [(doc, 'duplicado', 'lento (1).pdf'), ('D003', 'cadastrado', 'nota.txt')])
        self.assertEqual(r2['arquivos'][0]['extracao_pdf']['estado'], 'extraido')  # the first upload's read
        self.assertEqual(self.documento(doc)['extracao_pdf']['estado'], 'extraido')
        final = self.publico(segundo)['arquivos'][0]
        self.assertEqual((final['estado'], final['extracao'], final['repetido']['onde']), ('pronto', 'nao_necessaria', 'fila'))

    def test_arquivo_ja_cadastrado_e_dito_na_hora_e_nao_e_lido(self):
        conteudo = pdf(self.arquivos, 'relatorio.pdf', 1)
        r1 = self.fila.aguardar(self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos'), 60)
        doc = r1['arquivos'][0]['documento_id']
        with mock.patch.object(cadastro, 'extrair_item', side_effect=AssertionError('lido de novo')) as extrair:
            segundo = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            arquivo = self.publico(segundo)['arquivos'][0]
            r2 = self.fila.aguardar(segundo, 60)
        extrair.assert_not_called()
        self.assertEqual({k: arquivo['repetido'][k] for k in ('onde', 'documento_id', 'le_de_novo')},
                         {'onde': 'cadastrado', 'documento_id': doc, 'le_de_novo': False})
        self.assertIn(f'como {doc}: não será lido de novo', arquivo['repetido']['mensagem'])
        self.assertEqual((arquivo['estado'], arquivo['extracao']), ('pronto', 'nao_necessaria'))
        self.assertEqual((r2['novos'], r2['duplicados'], r2['arquivos'][0]['estado']), (0, 1, 'duplicado'))

    def test_se_o_envio_anterior_nao_cadastra_o_arquivo_o_repetido_e_lido(self):
        """The first upload fails as a whole (its read errors twice): nothing of it is registered, so the copy sent
        again is read and registered; it was never lost by waiting."""
        conteudo = pdf(self.arquivos, 'relatorio.pdf', 1)
        original, liberar, chamadas = cadastro.extrair_item, threading.Event(), []

        def extrair(tarefa, **kwargs):
            chamadas.append(tarefa['lote'])
            if len(chamadas) <= 2:  # the first upload's two attempts (MAX_TENTATIVAS)
                if not liberar.wait(30):
                    raise AssertionError('leitura presa além do prazo do teste')
                raise RuntimeError('falha sintética da leitura')
            return original(tarefa, **kwargs)

        with mock.patch.object(cadastro, 'extrair_item', extrair), self.assertLogs('vlado.fila_extracao', 'WARNING'):
            primeiro = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            segundo = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertEqual(self.publico(segundo)['arquivos'][0]['repetido']['lote'], primeiro)
            liberar.set()
            with self.assertRaisesRegex(ValueError, r'falha inesperada ao ler o arquivo 1 de 1\. '):
                self.fila.aguardar(primeiro, 60)
            r2 = self.fila.aguardar(segundo, 60)
        self.assertEqual(chamadas, [primeiro, primeiro, segundo])  # read only after the first upload failed
        self.assertEqual((r2['novos'], r2['duplicados'], r2['arquivos'][0]['estado']), (1, 0, 'cadastrado'))
        self.assertEqual(self.documento(r2['arquivos'][0]['documento_id'])['extracao_pdf']['estado'], 'extraido')

    def test_mesa_que_reinicia_com_o_envio_anterior_ilegivel_nao_prende_o_repetido(self):
        """The Mesa stops while the first upload is read; at the next start its plan no longer reads (disk damage):
        the queue never adopts it, so the repeated file does not wait for it for ever: it is read and registered."""
        conteudo = pdf(self.arquivos, 'relatorio.pdf', 1)
        with self.bloqueado() as bloqueio:
            primeiro = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))
            segundo = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertEqual(self.publico(segundo)['arquivos'][0]['repetido']['lote'], primeiro)
            self.fila.encerrar(0)
            bloqueio.soltar.set()
            for linha in [t for t in threading.enumerate() if t.name in ('vlado_extracao', 'vlado_fila')]:
                linha.join(30)
        (fila_extracao.pasta_fila(self.root) / primeiro / 'pedido.json').write_bytes(b'{')  # no longer reads
        r2 = self.nova_fila().aguardar(segundo, 60)
        self.assertEqual((r2['novos'], r2['duplicados'], r2['arquivos'][0]['estado']), (1, 0, 'cadastrado'))
        self.assertEqual(self.documento(r2['arquivos'][0]['documento_id'])['extracao_pdf']['estado'], 'extraido')

    def test_busca_que_falha_nao_recusa_o_envio_e_o_arquivo_e_lido_como_antes(self):
        conteudo = pdf(self.arquivos, 'relatorio.pdf', 1)
        principal, original = threading.current_thread(), fila_extracao.lotes

        def lotes(root):  # fails only for the upload (this thread), not for the coordinator
            if threading.current_thread() is principal:
                raise PermissionError(13, 'negado')
            return original(root)

        with self.bloqueado() as bloqueio:
            primeiro = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))
            with mock.patch.object(fila_extracao, 'lotes', lotes), \
                    self.assertLogs('vlado.fila_extracao', 'WARNING') as registro:
                segundo = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertNotIn('repetido', self.publico(segundo)['arquivos'][0])
            self.assertEqual(registro.output, ['WARNING:vlado.fila_extracao:Fila de extração: a busca de arquivos repetidos '
                                               'falhou (PermissionError (EACCES)); o envio segue sem ela.'])
            bloqueio.soltar.set()
            self.fila.aguardar(primeiro, 60)
            self.assertEqual(self.fila.aguardar(segundo, 60)['duplicados'], 1)
        self.assertEqual(bloqueio.chamadas, 2)  # read again, as before C4

    def test_o_mesmo_arquivo_na_fila_de_outra_apuracao_nao_e_repetido(self):
        cadastro.cadastrar(self.root, 'beta', [self.root / 'fonte.txt'], novo=True, titulo='Outro caso sintético',
                           natureza='sinteticos')
        conteudo = pdf(self.arquivos, 'relatorio.pdf', 1)
        with self.bloqueado() as bloqueio:
            primeiro = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))
            outro = self.fila.receber('beta', gravador(('relatorio.pdf', conteudo)), natureza='sinteticos')
            self.assertNotIn('repetido', self.publico(outro)['arquivos'][0])
            bloqueio.soltar.set()
            self.fila.aguardar(primeiro, 60)
            self.assertEqual(self.fila.aguardar(outro, 60)['novos'], 1)
        self.assertEqual(bloqueio.chamadas, 2)  # each apuração reads its own


if __name__ == '__main__':
    unittest.main()
