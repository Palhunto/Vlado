"""Atomic metadata writes must survive concurrent writers on Windows (os.replace races) and a power loss (the 03/12 one left
the month's spend, its copy and the daily counter with the right size and only zero bytes: Working/viga-queda.md)."""
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import backup  # noqa: E402
import cadastrar_documentos  # noqa: E402
from cadastrar_documentos import _atomico  # noqa: E402
import comum  # noqa: E402
import custo  # noqa: E402


class GravacaoAtomicaTest(unittest.TestCase):
    def test_escritores_simultaneos_nao_falham_e_o_arquivo_fica_valido(self):
        with tempfile.TemporaryDirectory() as pasta:
            alvo = Path(pasta) / 'conversa.json'
            falhas = []

            def escrever(n):
                for i in range(40):
                    try:
                        _atomico(alvo, json.dumps({'escritor': n, 'versao': i}).encode('utf-8'))
                    except OSError as exc:
                        falhas.append(exc)

            threads = [threading.Thread(target=escrever, args=(n,)) for n in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(falhas, [])
            self.assertIn('escritor', json.loads(alvo.read_text(encoding='utf-8')))
            self.assertEqual([p.name for p in Path(pasta).iterdir()], ['conversa.json'])


FSYNC, REPLACE, ABRIR, FECHAR = os.fsync, os.replace, os.open, os.close  # the real ones, before any patch


class Ordem:
    """Records, in order, every fsync of a file (with what the temporary files under ``raiz`` hold at that moment), every
    fsync of a folder, and every replace (with what is renamed)."""

    def __init__(self, raiz):
        self.raiz, self.passos = Path(raiz), []

    def fazer_fsync(self, descritor):
        if descritor in self.pastas:
            self.passos.append(('fsync_pasta', self.pastas[descritor]))
            return None
        FSYNC(descritor)
        self.passos.append(('fsync', sorted(p.read_bytes() for p in self.raiz.rglob('tmp*') if p.is_file())))
        return None

    def fazer_replace(self, origem, destino):
        self.passos.append(('replace', Path(destino).name, Path(origem).read_bytes()))
        return REPLACE(origem, destino)

    def fazer_open(self, caminho, flags, *args):
        if Path(caminho).is_dir():
            descritor = 10_000 + len(self.pastas)
            self.pastas[descritor] = Path(caminho).name
            return descritor
        return ABRIR(caminho, flags, *args)

    def __enter__(self):
        self.pastas = {}
        self.pilha = [mock.patch.object(cadastrar_documentos.os, 'fsync', self.fazer_fsync),
                      mock.patch.object(cadastrar_documentos.os, 'replace', self.fazer_replace),
                      mock.patch.object(cadastrar_documentos.os, 'open', self.fazer_open),
                      mock.patch.object(cadastrar_documentos.os, 'close', lambda d: None if d in self.pastas else FECHAR(d)),
                      mock.patch.object(comum, 'SINCRONIZA_PASTA', True)]
        for p in self.pilha:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.pilha):
            p.stop()

    def tipos(self):
        return [p[0] if p[0] != 'replace' else ('replace', p[1]) for p in self.passos]


class QuedaDeEnergiaTest(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp(prefix='vlado-queda-'))
        self.addCleanup(lambda: __import__('shutil').rmtree(self.pasta, ignore_errors=True))

    def test_os_dados_vao_ao_disco_antes_do_nome_e_a_pasta_depois(self):
        alvo = self.pasta / 'gasto_mensal.json'
        with Ordem(self.pasta) as ordem:
            _atomico(alvo, b'{"meses": {}}\n')
        self.assertEqual(ordem.tipos(), ['fsync', ('replace', 'gasto_mensal.json'), 'fsync_pasta'])
        self.assertEqual(ordem.passos[0][1], [b'{"meses": {}}\n'])  # written whole before it was flushed
        self.assertEqual(ordem.passos[1][2], b'{"meses": {}}\n')
        self.assertEqual(ordem.passos[2][1], self.pasta.name)
        self.assertEqual(alvo.read_bytes(), b'{"meses": {}}\n')
        self.assertEqual([p.name for p in self.pasta.iterdir()], ['gasto_mensal.json'])

    def test_no_windows_a_pasta_nao_e_aberta(self):
        with Ordem(self.pasta) as ordem, mock.patch.object(comum, 'SINCRONIZA_PASTA', False):
            _atomico(self.pasta / 'a.json', b'{}')
        self.assertEqual(ordem.tipos(), ['fsync', ('replace', 'a.json')])

    def test_a_pasta_que_recusa_fsync_nao_derruba_a_gravacao(self):
        def recusar(descritor):
            if descritor >= 10_000:
                raise OSError(22, 'Invalid argument')
            return FSYNC(descritor)
        with Ordem(self.pasta) as ordem, mock.patch.object(cadastrar_documentos.os, 'fsync', recusar):
            _atomico(self.pasta / 'a.json', b'{}')
        self.assertEqual((self.pasta / 'a.json').read_bytes(), b'{}')
        self.assertEqual(ordem.pastas and len(ordem.pastas), 1)

    def test_o_fsync_que_falha_nao_publica_e_nao_deixa_temporario(self):
        alvo = self.pasta / 'a.json'
        alvo.write_bytes(b'{"velho": 1}')
        with mock.patch.object(cadastrar_documentos.os, 'fsync', side_effect=OSError(5, 'I/O error')), \
                self.assertRaises(OSError):
            _atomico(alvo, b'{"novo": 1}')
        self.assertEqual(alvo.read_bytes(), b'{"velho": 1}')
        self.assertEqual([p.name for p in self.pasta.iterdir()], ['a.json'])

    def test_o_gasto_do_mes_vai_ao_disco_antes_de_a_copia_comecar(self):
        """A2: the ledger is flushed and renamed before its copy is even written; they can no longer be lost together."""
        with Ordem(self.pasta) as ordem:
            totais = custo.somar_gasto(self.pasta, None, 1500)
        self.assertEqual(ordem.tipos(), ['fsync', ('replace', 'gasto_mensal.json'), 'fsync_pasta',
                                         'fsync', ('replace', 'gasto_mensal.anterior.json'), 'fsync_pasta'])
        self.assertEqual(ordem.passos[1][2], ordem.passos[4][2])
        self.assertEqual(ordem.passos[3][1], [ordem.passos[4][2]])  # the copy's temporary is the only one: the ledger's is gone
        self.assertEqual(totais['conta'], 1500)

    def test_o_disco_que_nao_faz_fsync_de_arquivo_nao_impede_e_avisa_uma_vez(self):
        """N1 of the Coruja on eef3d86: EINVAL or ENOTSUP is a file system without fsync, as the folder's (R5 of the Tranca)."""
        comum.AVISOS_SEM_FSYNC.clear()
        self.addCleanup(comum.AVISOS_SEM_FSYNC.clear)
        for numero in comum.SEM_FSYNC:
            with self.subTest(errno=numero):
                comum.AVISOS_SEM_FSYNC.clear()
                with mock.patch.object(comum.os, 'fsync', side_effect=OSError(numero, 'not supported')), \
                        self.assertLogs('vlado.gravacao', 'WARNING') as avisos:
                    _atomico(self.pasta / 'a.json', b'{"um": 1}')
                    comum.escrever_json(self.pasta / 'b.json', {'dois': 2})
                    comum.escrever_json(self.pasta / f'c{numero}.json', {'tres': 3}, exclusivo=True)
                self.assertEqual(len(avisos.output), 1)
                self.assertEqual((self.pasta / 'a.json').read_bytes(), b'{"um": 1}')
                self.assertEqual(comum.ler_json(self.pasta / 'b.json'), {'dois': 2})
        with mock.patch.object(comum.os, 'fsync', side_effect=OSError(errno.EIO, 'I/O error')), self.assertRaises(OSError):
            comum.escrever_json(self.pasta / 'b.json', {'dois': 'novo'})
        self.assertEqual(comum.ler_json(self.pasta / 'b.json'), {'dois': 2})

    def test_escrever_json_passa_pela_gravacao_atomica(self):
        """R3 of the Coruja on eef3d86: escrever_json wrote in place, without fsync; now as _atomico."""
        alvo = self.pasta / 'registro.json'
        alvo.write_bytes(b'{"velho": 1}\n')
        with Ordem(self.pasta) as ordem:
            comum.escrever_json(alvo, {'novo': 1})
        self.assertEqual(ordem.tipos(), ['fsync', ('replace', 'registro.json'), 'fsync_pasta'])
        self.assertEqual(ordem.passos[0][1], [b'{\n  "novo": 1\n}\n'])
        self.assertEqual(alvo.read_bytes(), b'{\n  "novo": 1\n}\n')  # the same bytes as before (two spaces, a final newline)
        self.assertEqual([p.name for p in self.pasta.iterdir()], ['registro.json'])

    def test_escrever_json_exclusivo_cria_no_lugar_e_vai_ao_disco(self):
        """Receipts and staged records: the file must not exist; it is created in place and flushed before it returns."""
        alvo = self.pasta / 'recibo.json'
        with Ordem(self.pasta) as ordem:
            comum.escrever_json(alvo, {'id': 'sintetico'}, exclusivo=True)
        self.assertEqual([p[0] for p in ordem.passos], ['fsync'])
        self.assertEqual(comum.ler_json(alvo), {'id': 'sintetico'})
        with self.assertRaises(FileExistsError):
            comum.escrever_json(alvo, {'id': 'outro'}, exclusivo=True)
        self.assertEqual(comum.ler_json(alvo), {'id': 'sintetico'})

    def test_o_estado_do_backup_vai_ao_disco_antes_do_nome(self):
        with Ordem(self.pasta) as ordem:
            backup._gravar_estado({'trabalho': self.pasta}, ultimo='sintetico')
        self.assertEqual(ordem.tipos(), ['fsync', ('replace', 'estado.json'), 'fsync_pasta'])
        self.assertEqual(json.loads((self.pasta / 'estado.json').read_text(encoding='utf-8')), {'ultimo': 'sintetico'})
        self.assertEqual([p.name for p in self.pasta.iterdir()], ['estado.json'])

    def test_registro_e_copia_zerados_pela_queda_tratam_a_cota_como_esgotada(self):
        """What the 03/12 power loss left (278 bytes of zeros in both): the quota is exhausted, never restarted from zero."""
        ajustes = self.pasta / 'ajustes'
        ajustes.mkdir()
        for nome in ('gasto_mensal.json', 'gasto_mensal.anterior.json'):
            (ajustes / nome).write_bytes(bytes(278))
        with self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro):
            custo.somar_gasto(self.pasta, None, 10)


if __name__ == '__main__':
    unittest.main()
