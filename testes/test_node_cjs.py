"""Executor dos testes Node (`node:test`) que nenhum outro `test_*.py` chamava (QUAL-02).

Descobre os `.cjs` de `testes/` que usam `node:test` e não são citados em outro `test_*.py`,
e roda cada um em `node --test` como um subteste. Os `qa_*.cjs` dirigem o navegador e
continuam manuais; `dom_minimo`, `tokens_tema` e `editor_notas` são auxiliares.
"""
from pathlib import Path
import re
import subprocess
import unittest

from auxiliar_node import localizar_node

TESTES = Path(__file__).resolve().parent
RAIZ = TESTES.parent
# Limite de cada `node --test`. Medido em 03/12/2026 no Windows com a máquina em 100% de CPU (outros testes rodando ao lado):
# dossie_entrega.cjs levou 124,0 s e dossie_gerar.cjs 121,6 s sozinhos e sem limite, e os dois passaram dos 120 s de antes
# dentro da suíte rápida. 240 s é o dobro do pior caso medido.
LIMITE_POR_ARQUIVO = 240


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
        for arquivo in arquivos:
            with self.subTest(arquivo=arquivo.name):
                try:
                    resultado = subprocess.run([node, '--test', str(arquivo)], cwd=RAIZ, capture_output=True,
                                               text=True, encoding='utf-8', timeout=LIMITE_POR_ARQUIVO)
                except subprocess.TimeoutExpired:
                    self.fail(f'{arquivo.name} passou de {LIMITE_POR_ARQUIVO} s (o limite por arquivo).')
                self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)


if __name__ == '__main__':
    unittest.main()
