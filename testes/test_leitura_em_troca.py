"""Leitura de um JSON no instante em que outro o troca por os.replace (Windows).

No Windows, abrir um arquivo enquanto outra thread ou processo o troca por os.replace (cadastrar_documentos._atomico e
os outros escritores atômicos) falha com PermissionError por um instante. Quem lia conversa.json fora da trava da
conversa recebia esse erro de vez em quando: a lista de conversas, a autorização da conversa (que respondia "não
existe"), o apagamento, outra instância das conversas. Foi o que fez test_nome_protegido_conversa falhar 1 vez em 65.
A leitura (comum.ler_json) tenta de novo por até cerca de um quarto de segundo (10 x 25 ms; medida na troca de verdade,
nenhuma leitura pediu mais de 2 novas tentativas). Pasta não é tentada de novo: no Windows ela é negada do mesmo jeito,
e não deixa de ser pasta. No POSIX a troca não nega a leitura, e o erro sai na hora. O gasto do mês, o uso do dia e as
chaves salvas leem pelo mesmo caminho, em UTF-8 como antes (LeiturasEmUtf8Test).

Sem modelo e sem rede. O último teste reproduz a troca de verdade e só roda no Windows.
"""
from pathlib import Path
import json
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apagamento
import autorizacao
import comum
import custo
import limites
import segredos
from cadastrar_documentos import _atomico, _bytes
from codex_apuracao import Conversas
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador
import test_codex_integracao as base

NEGADA = PermissionError(13, 'Permission denied')


class Caminho:
    """A path whose first ``negadas`` reads fail with ``erro``, as during a replacement."""

    def __init__(self, negadas, erro=NEGADA, texto='{"a": 1}', pasta=None):
        self.negadas, self.erro, self.texto, self.leituras = negadas, erro, texto, 0
        self.pasta = pasta  # the real folder this path stands for, or None: a path that does not exist

    def __fspath__(self):
        return os.fspath(self.pasta) if self.pasta else os.path.join(tempfile.gettempdir(), 'nao-existe-' + 'f' * 32)

    def read_text(self, encoding=None):
        self.leituras += 1
        if self.leituras <= self.negadas:
            raise self.erro
        return self.texto


def tentativas(vezes):
    return mock.patch.multiple(comum, TENTATIVAS_DE_LEITURA=vezes, ESPERA_DE_LEITURA=0)


def primeira_negada(alvo):
    """The first read of ``alvo`` fails once, as during the os.replace of a write: by Path.read_text (comum.ler_json) or by
    Path.read_bytes (comum._ler_bytes, the reading of conversa.json by ler_conversa since the queda-fsync)."""
    negadas = []

    def negando(ler):
        def lendo(caminho, *args, **kwargs):
            if caminho == alvo and not negadas:
                negadas.append(caminho)
                raise PermissionError(13, 'Permission denied')
            return ler(caminho, *args, **kwargs)
        return lendo
    return mock.patch.multiple(Path, read_text=negando(Path.read_text), read_bytes=negando(Path.read_bytes)), negadas


class LerJsonTest(unittest.TestCase):
    def test_so_no_windows_a_leitura_negada_e_tentada_de_novo(self):
        self.assertEqual(comum.TENTATIVAS_DE_LEITURA > 1, os.name == 'nt')
        # At most about a quarter of a second (R1 of the Coruja on 496e431): a loop that swallows the error (the
        # conversations, under their lock) pays it for each file that is really denied. The deletion tests set
        # ESPERA_DE_LEITURA to 0 by this name.
        self.assertLessEqual(comum.TENTATIVAS_DE_LEITURA * comum.ESPERA_DE_LEITURA, 0.25)

    def test_a_leitura_negada_por_um_instante_e_lida_de_novo(self):
        caminho = Caminho(3)
        with tentativas(4):
            self.assertEqual(comum.ler_json(caminho), {'a': 1})
        self.assertEqual(caminho.leituras, 4)

    def test_a_negacao_que_dura_sai_depois_das_tentativas(self):
        caminho = Caminho(10)
        with tentativas(4), self.assertRaises(PermissionError):
            comum.ler_json(caminho)
        self.assertEqual(caminho.leituras, 4)

    def test_a_pasta_negada_nao_e_tentada_de_novo(self):
        """R1 of the Coruja on 496e431: on Windows a folder is denied like a file being replaced, and it does not stop
        being a folder: a loop that swallows the error paid the whole wait for it."""
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Caminho(10, pasta=pasta)
            with tentativas(10), self.assertRaises(PermissionError):
                comum.ler_json(caminho)
            self.assertEqual(caminho.leituras, 1)
            with mock.patch.object(comum, 'time') as relogio, self.assertRaises(OSError):
                comum.ler_json(Path(pasta))  # the real folder: PermissionError on Windows, IsADirectoryError elsewhere
            relogio.sleep.assert_not_called()

    def test_sem_nova_tentativa_a_negacao_sai_na_primeira_leitura(self):
        for vezes in (1, 0):
            caminho = Caminho(1)
            with self.subTest(tentativas=vezes), tentativas(vezes), self.assertRaises(PermissionError):
                comum.ler_json(caminho)
            self.assertEqual(caminho.leituras, 1)

    def test_so_a_negacao_e_tentada_de_novo(self):
        for erro in (FileNotFoundError(2, 'x'), IsADirectoryError(21, 'x'), OSError(5, 'x')):
            caminho = Caminho(1, erro)
            with self.subTest(erro=type(erro).__name__), tentativas(4), self.assertRaises(type(erro)):
                comum.ler_json(caminho)
            self.assertEqual(caminho.leituras, 1)
        with tentativas(4), self.assertRaises(ValueError):  # a JSON cut short is not read again
            comum.ler_json(Caminho(0, texto='{"a": '))


class LerBytesTest(unittest.TestCase):
    """comum._ler_bytes (ler_corrente: conversa.json, os outros arquivos CORRENTES e as cópias de fecho) tenta de novo pela
    mesma regra de ler_json: só a negação, pelo mesmo número de vezes (TENTATIVAS_DE_LEITURA, só no Windows), nunca uma
    pasta. Antes da junção com a queda-fsync, eram 40 vezes em qualquer sistema."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = Path(pasta.name)
        self.alvo = self.pasta / 'conversa.json'
        self.alvo.write_bytes(b'{"a": 1}')

    def negada(self, vezes):
        ler, lidas = Path.read_bytes, []

        def read_bytes(caminho):
            lidas.append(caminho)
            if len(lidas) <= vezes:
                raise PermissionError(13, 'Permission denied')
            return ler(caminho)
        return mock.patch.object(Path, 'read_bytes', read_bytes), lidas

    def test_a_negacao_por_um_instante_e_lida_de_novo_e_a_que_dura_sai_depois_das_tentativas(self):
        negar, lidas = self.negada(3)
        with tentativas(4), negar:
            self.assertEqual(comum._ler_bytes(self.alvo), b'{"a": 1}')
        self.assertEqual(len(lidas), 4)
        negar, lidas = self.negada(10)
        with tentativas(4), negar, self.assertRaises(PermissionError):
            comum._ler_bytes(self.alvo)
        self.assertEqual(len(lidas), 4)

    def test_sem_nova_tentativa_sai_na_primeira_e_a_pasta_nao_e_tentada_de_novo(self):
        negar, lidas = self.negada(1)
        with tentativas(1), negar, self.assertRaises(PermissionError):
            comum._ler_bytes(self.alvo)
        self.assertEqual(len(lidas), 1)
        negar, lidas = self.negada(10)
        with tentativas(4), negar, mock.patch.object(comum, 'time') as relogio, self.assertRaises(PermissionError):
            comum._ler_bytes(self.pasta)
        self.assertEqual(len(lidas), 1)
        relogio.sleep.assert_not_called()


class ConversaDuranteATrocaTest(unittest.TestCase):
    """The readers of conversa.json outside the conversation's lock, with the first read denied."""

    setUp = base.CodexIntegrationTest.setUp
    start = base.CodexIntegrationTest.start

    def conversa_encerrada(self):
        identificador = self.start()
        self.manager.cancelar(identificador)
        aguardar_fim(self.manager, identificador)
        return identificador, self.root / f'conversas/{identificador}/conversa.json'

    def leituras(self, identificador):
        restaurada = Conversas(self.root, base.FakeServer)
        self.addCleanup(encerrar_gerenciador, restaurada)
        return {'lista': lambda: [c['id'] for c in self.manager.listar('alpha')['conversas']],
                'autorizacao': lambda: autorizacao._conversa(self.root, identificador),
                'apagamento': lambda: [m['id'] for m in apagamento._conversas_do_caso(self.root, 'alpha')],
                'outra instancia': lambda: restaurada.eventos(identificador)['conversa']['id']}

    def test_quem_le_fora_da_trava_ve_a_conversa_mesmo_negada_por_um_instante(self):
        identificador, alvo = self.conversa_encerrada()
        esperado = {'lista': [identificador], 'autorizacao': {'caso': 'alpha', 'dono': None},
                    'apagamento': [identificador], 'outra instancia': identificador}
        for nome, ler in self.leituras(identificador).items():
            negar, negadas = primeira_negada(alvo)
            with self.subTest(leitor=nome), tentativas(40), negar:
                self.assertEqual(ler(), esperado[nome])
            self.assertEqual(negadas, [alvo], nome)  # the denial happened and was read again

    def test_sem_nova_tentativa_cada_um_falhava_ou_perdia_a_conversa(self):
        """The defect, with one try (POSIX's setting, and Windows before): what each reader did with the denial."""
        identificador, alvo = self.conversa_encerrada()
        leituras = self.leituras(identificador)
        for nome, ler in leituras.items():
            negar, _ = primeira_negada(alvo)
            with self.subTest(leitor=nome), tentativas(1), negar:
                if nome == 'autorizacao':
                    self.assertIsNone(ler())  # "this conversation does not exist" to whoever asked
                else:
                    with self.assertRaises((PermissionError, apagamento.ConversaIlegivel)):
                        ler()


    def test_a_autorizacao_le_pela_ler_conversa_a_zerada_pelo_fecho_e_a_sem_fecho_e_recusada(self):
        """A autorização lê a conversa pela ler_conversa (pedido do Maestro, sobre a queda-fsync 1ef9017): a conversa.json que
        uma queda de energia zerou vale pelo último fecho, sem ser regravada aqui (A8: quem a abre a regrava); sem fecho
        legível, None, e o pedido é recusado, como antes."""
        identificador, alvo = self.conversa_encerrada()
        original = alvo.read_bytes()
        comum.copia_de_fecho(alvo).write_bytes(original)
        alvo.write_bytes(b'\0' * len(original))
        with self.assertLogs('vlado.gravacao', 'WARNING'):
            self.assertEqual(autorizacao._conversa(self.root, identificador), {'caso': 'alpha', 'dono': None})
        self.assertEqual(alvo.read_bytes(), b'\0' * len(original))  # só leu
        comum.copia_de_fecho(alvo).unlink()
        self.assertIsNone(autorizacao._conversa(self.root, identificador))


class LeiturasEmUtf8Test(unittest.TestCase):
    """custo (gasto do mês e marca da cópia), limites (uso do dia) e segredos (chaves salvas) leem pela mesma nova
    tentativa, em UTF-8 como antes. Pasta temporária, sem chave nenhuma: o arquivo de chaves é sintético e vazio."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.root = Path(pasta.name)
        sem_destino = mock.patch.dict(os.environ, {'VLADO_SEGREDOS': ''})  # the key store stays in this folder
        sem_destino.start()
        self.addCleanup(sem_destino.stop)
        for arquivo in (segredos.caminho(self.root), segredos.caminho_das_redacoes(self.root)):
            self.assertTrue(arquivo.is_relative_to(self.root), arquivo)
        (self.root / 'ajustes').mkdir()

    def lido(self, ler, alvo, vezes):
        negar, negadas = primeira_negada(alvo)
        with tentativas(vezes), negar:
            resultado = ler(self.root)
        self.assertEqual(negadas, [alvo])
        return resultado

    def test_o_gasto_do_mes_negado_por_um_instante_nao_cai_na_copia_nem_esgota_a_cota(self):
        registro = {'esquema': 1, 'moeda': 'BRL', 'unidade': 'milionesimos de real', 'meses': {}, 'geracao': 2}
        alvo = custo._arquivo(self.root)
        alvo.write_text(json.dumps(registro), encoding='utf-8')
        self.assertEqual(self.lido(custo._ler_gasto, alvo, 40), registro)
        negar, _ = primeira_negada(alvo)  # before: with no copy, the quota was taken as exhausted
        with tentativas(1), negar, self.assertLogs('vlado.custo', 'WARNING'), self.assertRaises(custo.GastoSemRegistro):
            custo._ler_gasto(self.root)
        custo._reserva(self.root).write_text(json.dumps({**registro, 'geracao': 1}), encoding='utf-8')
        self.assertEqual(self.lido(custo._ler_gasto, alvo, 40), registro)
        with self.assertLogs('vlado.custo', 'WARNING'):  # before: the copy, one write behind
            self.assertEqual(self.lido(custo._ler_gasto, alvo, 1)['geracao'], 1)

    def test_a_marca_da_copia_negada_por_um_instante_e_lida(self):
        alvo = custo._marca(self.root)
        alvo.write_text(json.dumps({'esquema': 1, 'geracao_minima': 3}), encoding='utf-8')
        self.assertEqual(self.lido(custo._geracao_minima, alvo, 40), 3)
        self.assertEqual(self.lido(custo._geracao_minima, alvo, 1), math.inf)

    def test_o_uso_do_dia_negado_por_um_instante_nao_volta_a_zero(self):
        alvo = limites._arquivo(self.root)
        alvo.write_text(json.dumps({'dia': limites.hoje(), 'tokens': 500, 'organizacoes': {'org-1': 20}}), encoding='utf-8')
        self.assertEqual(self.lido(limites._hoje, alvo, 40), {'tokens': 500, 'organizacoes': {'org-1': 20}})
        self.assertEqual(self.lido(limites._hoje, alvo, 1), {'tokens': 0, 'organizacoes': {}})

    def test_as_chaves_salvas_negadas_por_um_instante_nao_saem_ilegiveis(self):
        for ler, alvo in ((segredos._ler, segredos.caminho(self.root)),
                          (segredos._ler_redacoes, segredos.caminho_das_redacoes(self.root))):
            alvo.parent.mkdir(exist_ok=True)
            alvo.write_text('{}', encoding='utf-8')
            with self.subTest(arquivo=alvo.name):
                self.assertEqual(self.lido(ler, alvo, 40), {})
                with self.assertRaises(ValueError):
                    self.lido(ler, alvo, 1)

    def test_o_que_esta_mesmo_ilegivel_continua_como_antes(self):
        """A byte order mark (these stores decode plain UTF-8, as before), a JSON cut short and a lasting denial."""
        for conteudo in (b'\xef\xbb\xbf{"meses": {}, "dia": "x"}', b'{"meses": '):
            for alvo in (custo._arquivo(self.root), limites._arquivo(self.root), segredos.caminho(self.root),
                         segredos.caminho_das_redacoes(self.root)):
                alvo.parent.mkdir(exist_ok=True)
                alvo.write_bytes(conteudo)
            with self.subTest(conteudo=conteudo[:6]), tentativas(40):
                with self.assertRaises(ValueError):
                    custo._registro(custo._arquivo(self.root))
                self.assertEqual(limites._hoje(self.root), {'tokens': 0, 'organizacoes': {}})
                with self.assertRaisesRegex(ValueError, 'ilegível'):
                    segredos._ler(self.root)
                with self.assertRaises(segredos.ChavesIlegiveis):
                    segredos._ler_redacoes(self.root)
        alvo = custo._arquivo(self.root)
        alvo.write_text('{"meses": {}}', encoding='utf-8')
        negada = mock.patch.object(Path, 'read_text', side_effect=PermissionError(13, 'Permission denied'))
        with tentativas(3), negada as ler, self.assertRaises(ValueError):
            custo._registro(alvo)
        self.assertEqual(ler.call_count, 3)


@unittest.skipUnless(os.name == 'nt', 'só o Windows nega a leitura durante a troca')
class TrocaDeVerdadeTest(unittest.TestCase):
    # The writer swaps until Windows denied NEGADAS reads (each one tried again by comum.ler_json) and it swapped TROCAS times,
    # never past PRAZO. A fixed second depended on the disk: with the fsync of the durable write (lancamento/queda-fsync) one swap
    # took 83 ms under load, and the second had only 4 swaps. Counting the denials measures the race itself (03/12, on Windows:
    # 3 to 10 in each run of 1 to 3 s with a fast disk, 14 to 36 in 20 swaps of 80 or 250 ms).
    NEGADAS, TROCAS, PRAZO = 5, 5, 10.0

    def test_quem_le_enquanto_outro_troca_o_arquivo_nunca_recebe_a_negacao(self):
        with tempfile.TemporaryDirectory() as pasta:
            conta = {'trocas': 0, 'trocas_negadas': 0, 'leituras': 0, 'leituras_negadas': 0}

            class Contada(type(Path())):  # counts the reads that Windows denies; comum.ler_json tries them again
                def read_text(self, *args, **kwargs):
                    try:
                        return super().read_text(*args, **kwargs)
                    except PermissionError:
                        conta['leituras_negadas'] += 1
                        raise

            caminho = Contada(pasta) / 'conversa.json'
            _atomico(caminho, _bytes({'n': 0}))
            inicio, parou, erros = time.monotonic(), threading.Event(), []

            def trocando():
                if time.monotonic() - inicio >= self.PRAZO:
                    return False
                return conta['leituras_negadas'] < self.NEGADAS or conta['trocas'] < self.TROCAS

            def trocar():
                try:
                    while trocando():
                        try:
                            _atomico(caminho, _bytes({'n': conta['trocas'] + 1, 'texto': 'x' * 2000}))
                        except PermissionError:
                            # Two readers in a tight loop keep the file open almost all the time, and the 40 tries of one swap
                            # (1 s) can run out. The test is about the readers: count it and swap again (before, the exception
                            # died in this thread and the swaps stopped).
                            conta['trocas_negadas'] += 1
                            continue
                        conta['trocas'] += 1
                except Exception as exc:  # noqa: BLE001 - a writer that dies is asserted, not lost in its thread
                    erros.append('troca: ' + repr(exc))
                finally:
                    parou.set()

            def ler():
                while not parou.is_set():
                    try:
                        comum.ler_json(caminho)
                        conta['leituras'] += 1
                    except Exception as exc:  # noqa: BLE001 - counted, then asserted
                        erros.append(repr(exc))

            threads = [threading.Thread(target=trocar)] + [threading.Thread(target=ler) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(erros[:3], [])
        # The race was there, whatever the speed of the disk: Windows denied reads during the swaps, and every one was tried
        # again (before the retry, one second of this denied dozens of reads).
        self.assertGreater(conta['leituras_negadas'], 0, conta)


if __name__ == '__main__':
    unittest.main()
