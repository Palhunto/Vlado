"""O envio de um arquivo em pedaços pelo servidor (Handler._send_pedacos): o pacote do dossiê, até 512 MB, sai sem ficar inteiro
na memória (ordem do Maestro, formato combinado com o Prumo, 04/12/2026). Handler de verdade, sem socket: a saída é um buffer;
pedaços sintéticos, sem rede nem navegador."""
import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import interface_pesquisa  # noqa: E402
import registro_acesso  # noqa: E402

ANEXO = {'Content-Disposition': 'attachment; filename="dossie_sintetico.zip"'}


class Saida(io.BytesIO):
    """The socket's file: ``cai_em`` makes the n-th write of the body fail as a client that left."""

    def __init__(self, cai_em=None):
        super().__init__()
        self.escritas, self.cai_em = 0, cai_em

    def write(self, dados):
        self.escritas += 1
        if self.cai_em is not None and self.escritas >= self.cai_em:
            raise ConnectionResetError('o cliente saiu')
        return super().write(dados)


class Pedacos:
    """An iterable that says whether it was closed and how far it was read."""

    def __init__(self, pedacos, erro=None):
        self.pedacos, self.erro, self.fechado, self.lidos = list(pedacos), erro, False, 0

    def __iter__(self):
        for pedaco in self.pedacos:
            self.lidos += 1
            yield pedaco
        if self.erro is not None:
            raise self.erro

    def close(self):
        self.fechado = True


class EnvioEmPedacosTest(unittest.TestCase):
    def setUp(self):
        self.auditoria = []
        registrar = mock.patch.object(registro_acesso, 'registrar',
                                      lambda evento, resultado, conta=None, **campos: self.auditoria.append((evento, resultado, campos.get('bytes'))))
        registrar.start()
        self.addCleanup(registrar.stop)

    def handler(self, saida=None):
        h = interface_pesquisa.Handler.__new__(interface_pesquisa.Handler)
        h.server = SimpleNamespace(modo='local')
        h.request_version, h.requestline, h.command = 'HTTP/1.1', 'GET /api HTTP/1.1', 'GET'
        h.client_address = ('127.0.0.1', 0)
        h.close_connection = False
        h.wfile = saida if saida is not None else Saida()
        return h

    def enviar(self, pedacos, tamanho, saida=None):
        h = self.handler(saida)
        erro = io.StringIO()
        with contextlib.redirect_stderr(erro):
            h._send_pedacos(200, pedacos, tamanho, 'application/zip', ANEXO)
        cabecalhos, _, corpo = h.wfile.getvalue().partition(b'\r\n\r\n')
        return h, cabecalhos.decode('latin-1'), corpo, erro.getvalue()

    def test_os_pedacos_saem_em_ordem_com_o_tamanho_anunciado(self):
        pedacos = Pedacos([b'PK\x03\x04', b'x' * 7, b'fim'])
        h, cabecalhos, corpo, log = self.enviar(pedacos, 14)
        self.assertIn('Content-Length: 14', cabecalhos)
        self.assertIn('Content-Type: application/zip', cabecalhos)
        self.assertIn('X-Content-Type-Options: nosniff', cabecalhos)  # the same headers as _send
        self.assertEqual(corpo, b'PK\x03\x04' + b'x' * 7 + b'fim')
        self.assertEqual(h.wfile.escritas, 4)  # the headers, then one write per piece: never the file joined in memory
        self.assertEqual(self.auditoria, [('download', 'ok', 14)])
        self.assertTrue(pedacos.fechado)
        self.assertFalse(h.close_connection)
        self.assertEqual(log, '')

    def test_o_pedaco_que_falha_depois_dos_cabecalhos_corta_a_conexao_sem_outra_resposta(self):
        caminho = str(Path('C:/servidor/sintetico/casos/alfa/dossies/Z1/pacote.zip'))
        for erro in (ValueError('O arquivo desta geração mudou ou não está acessível: gere o dossiê de novo.'),
                     PermissionError(13, 'Permission denied', caminho)):
            with self.subTest(type(erro).__name__):
                self.auditoria.clear()
                pedacos = Pedacos([b'abc'], erro)
                h, cabecalhos, corpo, log = self.enviar(pedacos, 10)
                self.assertEqual(corpo, b'abc')  # what had gone: the browser sees an incomplete download
                self.assertNotIn(b'HTTP/1.1', corpo)  # and no second answer on the same connection
                self.assertTrue(h.close_connection)
                self.assertEqual(self.auditoria, [('download', 'falha', 3)])
                self.assertTrue(pedacos.fechado)
                self.assertIn(f'falha interna {type(erro).__name__}', log)
                self.assertIn('(ref. ', log)
                self.assertNotIn('sintetico', log)  # neither the path nor the text of the error

    def test_nunca_escreve_alem_do_tamanho_e_o_que_acaba_antes_e_falha(self):
        for pedacos, tamanho, corpo_esperado in ((Pedacos([b'abcd', b'efgh']), 6, b'abcd'), (Pedacos([b'abcd']), 6, b'abcd')):
            with self.subTest(tamanho=tamanho, pedacos=len(pedacos.pedacos)):
                self.auditoria.clear()
                h, cabecalhos, corpo, log = self.enviar(pedacos, tamanho)
                self.assertIn(f'Content-Length: {tamanho}', cabecalhos)
                self.assertEqual(corpo, corpo_esperado)
                self.assertLessEqual(len(corpo), tamanho)
                self.assertTrue(h.close_connection)
                self.assertEqual(self.auditoria, [('download', 'falha', 4)])
                self.assertIn('falha interna ValueError', log)

    def test_o_cliente_que_sai_no_meio_e_interrompido_e_o_iteravel_e_fechado(self):
        pedacos = Pedacos([b'a' * 5, b'b' * 5, b'c' * 5])
        h, cabecalhos, corpo, log = self.enviar(pedacos, 15, Saida(cai_em=3))  # headers, the first piece, then it leaves
        self.assertEqual(corpo, b'a' * 5)
        self.assertTrue(h.close_connection)
        self.assertEqual(self.auditoria, [('download', 'interrompido', 5)])
        self.assertTrue(pedacos.fechado)
        self.assertLess(pedacos.lidos, 3)  # nothing more read after the client left
        self.assertEqual(log, '')

    def test_uma_resposta_que_nao_e_anexo_nao_vai_a_auditoria_e_o_send_segue_igual(self):
        h = self.handler()
        h._send(200, b'{"ok": true}')
        cabecalhos, _, corpo = h.wfile.getvalue().partition(b'\r\n\r\n')
        self.assertIn(b'Content-Length: 12', cabecalhos)
        self.assertEqual(corpo, b'{"ok": true}')
        self.assertEqual(self.auditoria, [])
        h = self.handler()
        h._send(200, b'conteudo', 'application/zip', ANEXO)
        self.assertEqual(self.auditoria, [('download', 'ok', 8)])
        h = self.handler()
        h._send_pedacos(200, Pedacos([b'{}']), 2, 'application/json')
        self.assertEqual(self.auditoria, [('download', 'ok', 8)])  # not an attachment: no download recorded


if __name__ == '__main__':
    unittest.main()
