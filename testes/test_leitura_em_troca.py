"""Leitura de um JSON no instante em que outro o troca por os.replace (Windows).

No Windows, abrir um arquivo enquanto outra thread ou processo o troca por os.replace (cadastrar_documentos._atomico e
os outros escritores atômicos) falha com PermissionError por um instante. Quem lia conversa.json fora da trava da
conversa recebia esse erro de vez em quando: a lista de conversas, a autorização da conversa (que respondia "não
existe"), o apagamento, outra instância das conversas. Foi o que fez test_nome_protegido_conversa falhar 1 vez em 65.
A leitura (comum.ler_json) tenta de novo por até cerca de 1 s, como o escritor já fazia; no POSIX a troca não nega a
leitura, e o erro sai na hora.

Sem modelo e sem rede. O último teste reproduz a troca de verdade e só roda no Windows.
"""
from pathlib import Path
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
from cadastrar_documentos import _atomico, _bytes
from codex_apuracao import Conversas
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador
import test_codex_integracao as base

NEGADA = PermissionError(13, 'Permission denied')


class Caminho:
    """A path whose first ``negadas`` reads fail with ``erro``, as during a replacement."""

    def __init__(self, negadas, erro=NEGADA, texto='{"a": 1}'):
        self.negadas, self.erro, self.texto, self.leituras = negadas, erro, texto, 0

    def read_text(self, encoding=None):
        self.leituras += 1
        if self.leituras <= self.negadas:
            raise self.erro
        return self.texto


def tentativas(vezes):
    return mock.patch.multiple(comum, TENTATIVAS_DE_LEITURA=vezes, ESPERA_DE_LEITURA=0)


class LerJsonTest(unittest.TestCase):
    def test_so_no_windows_a_leitura_negada_e_tentada_de_novo(self):
        self.assertEqual(comum.TENTATIVAS_DE_LEITURA > 1, os.name == 'nt')
        self.assertLessEqual(comum.TENTATIVAS_DE_LEITURA * comum.ESPERA_DE_LEITURA, 1.0)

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


class ConversaDuranteATrocaTest(unittest.TestCase):
    """The readers of conversa.json outside the conversation's lock, with the first read denied."""

    setUp = base.CodexIntegrationTest.setUp
    start = base.CodexIntegrationTest.start

    def conversa_encerrada(self):
        identificador = self.start()
        self.manager.cancelar(identificador)
        aguardar_fim(self.manager, identificador)
        return identificador, self.root / f'conversas/{identificador}/conversa.json'

    def primeira_negada(self, alvo):
        """Path.read_text that fails once for ``alvo``, as during the os.replace of Conversas._save."""
        ler, negadas = Path.read_text, []

        def read_text(caminho, *args, **kwargs):
            if caminho == alvo and not negadas:
                negadas.append(caminho)
                raise PermissionError(13, 'Permission denied')
            return ler(caminho, *args, **kwargs)
        return mock.patch.object(Path, 'read_text', read_text), negadas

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
            negar, negadas = self.primeira_negada(alvo)
            with self.subTest(leitor=nome), tentativas(40), negar:
                self.assertEqual(ler(), esperado[nome])
            self.assertEqual(negadas, [alvo], nome)  # the denial happened and was read again

    def test_sem_nova_tentativa_cada_um_falhava_ou_perdia_a_conversa(self):
        """The defect, with one try (POSIX's setting, and Windows before): what each reader did with the denial."""
        identificador, alvo = self.conversa_encerrada()
        leituras = self.leituras(identificador)
        for nome, ler in leituras.items():
            negar, _ = self.primeira_negada(alvo)
            with self.subTest(leitor=nome), tentativas(1), negar:
                if nome == 'autorizacao':
                    self.assertIsNone(ler())  # "this conversation does not exist" to whoever asked
                else:
                    with self.assertRaises((PermissionError, apagamento.ConversaIlegivel)):
                        ler()


@unittest.skipUnless(os.name == 'nt', 'só o Windows nega a leitura durante a troca')
class TrocaDeVerdadeTest(unittest.TestCase):
    def test_quem_le_enquanto_outro_troca_o_arquivo_nunca_recebe_a_negacao(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / 'conversa.json'
            _atomico(caminho, _bytes({'n': 0}))
            fim, conta, erros = time.monotonic() + 1.0, {'trocas': 0, 'leituras': 0}, []

            def trocar():
                while time.monotonic() < fim:
                    _atomico(caminho, _bytes({'n': conta['trocas'] + 1, 'texto': 'x' * 2000}))
                    conta['trocas'] += 1

            def ler():
                while time.monotonic() < fim:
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
        self.assertGreater(conta['trocas'], 5)  # the race was there: before, a second like this denied dozens of reads
        self.assertGreater(conta['leituras'], 100)


if __name__ == '__main__':
    unittest.main()
