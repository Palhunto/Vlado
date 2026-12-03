"""O perfil da estimativa por preços (custo.faixa_por_precos): as chamadas da pergunta típica da régua (perfil sem_recusa de
testes/linha_de_base.py, gravado em testes/linha_de_base.json), como precos_modelos.json as guarda em
orcamento_padrao.perfil_estimativa: [etapa, tokens lidos do cache, gravados, saída com o raciocínio suposto].

Fica fora de linha_de_base.py: o código daquele arquivo entra no hash da régua, e o perfil não muda a régua.

Uso, na raiz do projeto, depois de gravar a régua (python testes/linha_de_base.py --gravar):
    python testes/perfil_estimativa.py    # refaz o perfil em precos_modelos.json; o resto do arquivo fica como está
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

RAIZ = Path(__file__).resolve().parents[1]
ESPERADO = RAIZ / 'testes' / 'linha_de_base.json'
TABELA = RAIZ / 'precos_modelos.json'
PERFIL = re.compile(r'("perfil_estimativa": \{.*?"chamadas": )\[\[.*?\]\](\})', re.S)


def perfil_da_regua(esperado=None):
    """The calls of the typical question (``sem_recusa``): [stage, tokens read from the cache, written, output]."""
    chamadas = (esperado or json.loads(ESPERADO.read_text(encoding='utf-8')))['sem_recusa']['chamadas']
    return [[c['etapa'], c['tokens']['lido'], c['tokens']['gravado'], c['tokens']['saida']] for c in chamadas]


def gravar_perfil(tabela=TABELA, esperado=None) -> bool:
    """Writes ``perfil_da_regua`` in the price table, in place of the calls it has; True when it changed."""
    texto = Path(tabela).read_text(encoding='utf-8')
    linha = json.dumps(perfil_da_regua(esperado), ensure_ascii=False)
    novo, trocas = PERFIL.subn(lambda m: m.group(1) + linha + m.group(2), texto)
    if trocas != 1:
        raise SystemExit(f'{Path(tabela).name}: "perfil_estimativa" com "chamadas" no fim não foi encontrado.')
    Path(tabela).write_bytes(novo.encode('utf-8'))
    return novo != texto


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    print('Perfil da estimativa ' + ('refeito.' if gravar_perfil() else 'já era o da régua.'))
