"""Executor dos testes Node (`node:test`) que nenhum outro `test_*.py` chamava (QUAL-02).

Descobre os `.cjs` de `testes/` que usam `node:test` e não são citados em outro `test_*.py`,
e roda cada um no seu `node --test`, como um subteste, alguns ao mesmo tempo (PARALELO). Os
`qa_*.cjs` dirigem o navegador e continuam manuais; `dom_minimo`, `tokens_tema` e
`editor_notas` são auxiliares.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from auxiliar_node import localizar_node

TESTES = Path(__file__).resolve().parent
RAIZ = TESTES.parent
# Limite de cada `node --test`. Medido em 03/12/2026 no Windows com a máquina em 100% de CPU (outros testes rodando ao lado):
# dossie_entrega.cjs levou 124,0 s e dossie_gerar.cjs 121,6 s sozinhos e sem limite, e os dois passaram dos 120 s de antes
# dentro da suíte rápida. 240 s é o dobro do pior caso medido.
LIMITE_POR_ARQUIVO = 240
# Quantos `node --test` rodam ao mesmo tempo. Cada .cjs continua no seu processo, com o seu limite e o seu subteste, e a falha
# continua com o nome do arquivo; só a espera deixa de ser em fila. Em 04/12/2026, no Windows, os 94 órfãos em fila levaram cerca
# de 8 min na rápida, e 4 de cada vez, 199 s. VLADO_NODE_CJS_PARALELO=1 volta à fila (por exemplo, com pouca memória livre).
PARALELO = max(1, int(os.environ.get('VLADO_NODE_CJS_PARALELO') or min(4, os.cpu_count() or 1)))


def citados():
    """Nomes inteiros de .cjs citados por outros test_*.py (`original.cjs` não casa com `conferencia_original.cjs`)."""
    texto = ''.join(p.read_text(encoding='utf-8') for p in TESTES.glob('test_*.py') if p.name != Path(__file__).name)
    return set(re.findall(r'[\w-]+\.cjs', texto))


def com_node_test():
    return sorted(p for p in TESTES.glob('*.cjs')
                  if not p.name.startswith('qa_') and 'node:test' in p.read_text(encoding='utf-8'))


def orfaos():
    ja = citados()
    return [p for p in com_node_test() if p.name not in ja]


def rodar_cjs(node, arquivos, paralelo=PARALELO, limite=LIMITE_POR_ARQUIVO):
    """Roda cada .cjs no seu `node --test`, `paralelo` de cada vez. Devolve, na ordem de `arquivos` (e não na ordem em que
    terminaram), o subprocess.CompletedProcess de cada um, ou None quando ele passou de `limite` segundos."""
    def um(arquivo):
        try:
            return subprocess.run([node, '--test', str(arquivo)], cwd=RAIZ, capture_output=True, text=True,
                                  encoding='utf-8', timeout=limite)
        except subprocess.TimeoutExpired:
            return None
    with ThreadPoolExecutor(max_workers=paralelo) as fila:
        return list(fila.map(um, arquivos))


class NodeOrfaosTest(unittest.TestCase):
    def test_todo_cjs_com_node_test_tem_executor(self):
        # orfaos() relê todos os test_*.py e .cjs: chamada uma vez só (dentro da compreensão eram 112 leituras, cerca de 50 s).
        ja, todos, orf = citados(), com_node_test(), {p.name for p in orfaos()}
        sem = [p.name for p in todos if p.name not in ja and p.name not in orf]
        self.assertEqual(sem, [], 'Arquivos com node:test sem executor.')
        self.assertTrue(orf | ja >= {p.name for p in todos})

    def test_cjs_sem_outro_executor(self):
        node = localizar_node(self)
        arquivos = orfaos()
        self.assertTrue(arquivos, 'Nenhum .cjs órfão encontrado; o descobridor quebrou.')
        for arquivo, resultado in zip(arquivos, rodar_cjs(node, arquivos), strict=True):
            with self.subTest(arquivo=arquivo.name):
                if resultado is None:
                    self.fail(f'{arquivo.name} passou de {LIMITE_POR_ARQUIVO} s (o limite por arquivo).')
                self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)

    def test_em_paralelo_cada_resultado_fica_com_o_seu_arquivo(self):
        """Com vários `node --test` ao mesmo tempo, o resultado volta na ordem dos arquivos, e não na ordem em que terminaram:
        a falha, que acaba primeiro, fica com o arquivo dela, e o que passa do limite volta como None no lugar dele."""
        node = localizar_node(self)
        corpos = {'a_passa': "await new Promise(r => setTimeout(r, 400)); assert.ok(true);",
                  'b_falha': "assert.equal(1, 2, 'falha sintética do b');",
                  'c_passa': "await new Promise(r => setTimeout(r, 400)); assert.ok(true);",
                  'd_estoura': "await new Promise(r => setTimeout(r, 15000));"}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            arquivos = []
            for nome, corpo in corpos.items():
                arquivo = Path(pasta) / f'sintetico_{nome}.cjs'
                arquivo.write_text("const test = require('node:test'); const assert = require('node:assert/strict');\n"
                                   f"test('{nome}', async () => {{ {corpo} }});\n", encoding='utf-8')
                arquivos.append(arquivo)
            resultados = rodar_cjs(node, arquivos, paralelo=4, limite=8)
        self.assertEqual(len(resultados), 4)
        a, b, c, d = resultados
        self.assertEqual((a.returncode, c.returncode), (0, 0), a.stdout + c.stdout)
        self.assertNotEqual(b.returncode, 0)
        self.assertIn('sintetico_b_falha.cjs', b.stdout + b.stderr)
        self.assertIn('falha sintética do b', b.stdout + b.stderr)
        self.assertNotIn('falha sintética do b', a.stdout + a.stderr + c.stdout + c.stderr)
        self.assertIsNone(d)


if __name__ == '__main__':
    unittest.main()
