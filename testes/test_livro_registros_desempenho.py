"""Custo do livro de registros num caso grande (P66, commit 2): 20 mil eventos em 5 mil registros, 40 mil linhas no livro. Suíte lenta.

Mede e imprime: leitura do livro a frio (cadeia inteira) e a quente (só o sha256 do arquivo), a conferência dos registros pelo caminho quente (a leitura
de cada mecanismo já tem o hash do último evento) e pela verificação completa, e o custo de uma
gravação (duas linhas e dois ``fsync``). As metas do plano (leitura sem voltar aos segundos que a Viga tirou; escrita medida, não só leitura) são os limites abaixo.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import uuid

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import livro_registros as livro  # noqa: E402

CASO = 'grande'
REGISTROS, EVENTOS = 5000, 4
LIMITE_LEITURA_A_FRIO_S = 3.0  # a primeira leitura do processo (ou depois de outro processo mudar o livro): cadeia inteira
LIMITE_LEITURA_A_QUENTE_S = 0.15
LIMITE_CONFERENCIA_S = 0.5  # os 5 mil registros pelo caminho quente, sem abrir arquivo
LIMITE_GRAVACAO_S = 0.02  # o que o livro soma, além de duas gravações com fsync da máquina (medidas no mesmo teste): o fsync varia de 1 a 130 ms no Windows com antivírus


def _linha(n, anterior, tipo, **campos):
    linha = {'n': n, 'tipo': tipo, 'em': '2026-11-29T12:00:00', 'a': anterior, **campos}
    bruto = livro._serializar(linha)
    return bruto, hashlib.sha256(bruto).hexdigest()


class DesempenhoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.base = cls.root / 'casos' / CASO / 'quadros' / 'falso'
        livro.esquecer_cache()
        livro.registrar_mecanismo('falso', lambda root, caso: {p.name: p for p in cls.base.glob('F*')})
        pasta = cls.root / 'casos' / CASO / livro.PASTA
        pasta.mkdir(parents=True)
        linhas, anterior, n = [], None, 1
        for _ in range(REGISTROS):
            registro = 'F' + uuid.uuid4().hex
            (cls.base / registro).mkdir(parents=True)
            for sequencia in range(1, EVENTOS + 1):
                dados = json.dumps({'valor': registro, 's': sequencia}).encode('utf-8')
                (cls.base / registro / f'{sequencia:08d}_{"a" * 32}.json').write_bytes(dados)
                h = hashlib.sha256(dados).hexdigest()
                for tipo, campos in (('intencao', {'c': 'falso', 'r': registro, 's': sequencia, 'h': h}), ('confirmacao', {'de': n})):
                    bruto, anterior_novo = _linha(n, anterior, tipo, **campos)
                    linhas.append(bruto)
                    anterior, n = anterior_novo, n + 1
        (pasta / livro.NOME).write_bytes(b'\n'.join(linhas) + b'\n')
        cls.linhas = n - 1

    @classmethod
    def tearDownClass(cls):
        livro.esquecer_cache()
        livro._MECANISMOS.pop('falso', None)
        cls.tmp.cleanup()

    def medir(self, funcao):
        inicio = time.perf_counter()
        resultado = funcao()
        return time.perf_counter() - inicio, resultado

    def test_leitura_a_frio_a_quente_caminho_quente_e_gravacao(self):
        livro.esquecer_cache()
        frio, ponta = self.medir(lambda: livro.ponta(self.root, CASO))
        quente, _ = self.medir(lambda: livro.ponta(self.root, CASO))
        ids = sorted(p.name for p in self.base.glob('F*'))
        pedido = livro.Conferencia(self.root, CASO)
        conjunto, achados = self.medir(lambda: pedido.conjunto('falso', ids))
        ultimos = {}
        for r in ids:  # o que a leitura de cada mecanismo já tem: o hash do último evento (aqui lido fora da medição)
            ultimos[r] = hashlib.sha256((self.base / r / f'{EVENTOS:08d}_{"a" * 32}.json').read_bytes()).hexdigest()
        por_registro, problemas = self.medir(lambda: [pedido.registro('falso', r, EVENTOS, ultimos[r]) for r in ids])
        self.assertEqual((ponta['linhas'], achados, [p for p in problemas if p]), (self.linhas, [], []))
        completa, _ = self.medir(lambda: livro.conferir(self.root, CASO))
        registro = 'F' + uuid.uuid4().hex
        tempos, anterior = [], None
        for sequencia in range(1, 51):
            dados = json.dumps({'valor': sequencia}).encode('utf-8')
            destino = self.base / registro / f'{sequencia:08d}_{"b" * 32}.json'
            inicio = time.perf_counter()
            with livro.gravacao(self.root, CASO, 'falso', registro, sequencia, hashlib.sha256(dados).hexdigest(), destino, anterior=anterior):
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_bytes(dados)
            tempos.append(time.perf_counter() - inicio)
            anterior = hashlib.sha256(dados).hexdigest()  # o evento que a próxima gravação leu: gravacao o exige (R1 da Coruja)
        gravacao = sum(tempos) / len(tempos)
        base = self.root / 'base_fsync.bin'
        base.write_bytes(b'x' * (livro_tamanho := (self.root / 'casos' / CASO / livro.PASTA / livro.NOME).stat().st_size))
        sem_livro = []
        for _ in range(50):  # duas gravações com fsync num arquivo do mesmo tamanho, sem o livro: o piso da máquina
            inicio = time.perf_counter()
            for _ in range(2):
                descritor = os.open(base, os.O_WRONLY | os.O_APPEND | getattr(os, 'O_BINARY', 0))
                os.write(descritor, b'y' * 200)
                os.fsync(descritor)
                os.close(descritor)
            sem_livro.append(time.perf_counter() - inicio)
        piso = sum(sem_livro) / len(sem_livro)
        print(f'\n[livro] {self.linhas} linhas, {REGISTROS * EVENTOS} eventos, {REGISTROS} registros: leitura do livro a frio {frio * 1000:.0f} ms, a quente '
              f'{quente * 1000:.0f} ms; conferir os {REGISTROS} registros (conjunto {conjunto * 1000:.0f} ms + {por_registro * 1000:.0f} ms um a um, '
              f'cada um {por_registro / REGISTROS * 1e6:.0f} us); verificação completa abrindo o último evento de cada registro {completa:.1f} s '
              f'(dominada pelo open() de arquivo recém-criado no Windows, ~10 ms cada); gravação (2 linhas, 2 fsync) média {gravacao * 1000:.1f} ms, '
              f'pior {max(tempos) * 1000:.1f} ms; piso da máquina (duas gravações com fsync sem o livro) {piso * 1000:.1f} ms', file=sys.stderr)
        self.assertLess(frio, LIMITE_LEITURA_A_FRIO_S)
        self.assertLess(quente, LIMITE_LEITURA_A_QUENTE_S)
        self.assertLess(conjunto + por_registro, LIMITE_CONFERENCIA_S)
        self.assertLess(gravacao - piso, max(LIMITE_GRAVACAO_S, piso))  # o livro soma pouco além do piso; com fsync lento, no máximo outro tanto


if __name__ == '__main__':
    unittest.main()
