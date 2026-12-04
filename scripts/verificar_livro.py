"""Verifica o livro de registros de uma apuração, sem cache: a cadeia das linhas inteira e o livro contra o disco (P66).

    python scripts/verificar_livro.py <caso>            # imprime a ponta, as pendências e os problemas; sai com 1 se houver adulteração
    python scripts/verificar_livro.py <caso> --raiz D   # outra raiz de dados
    python scripts/verificar_livro.py                   # a instalação: a ativação do livro pendente (quantas apurações, desde quando, as causas)

Só lê. O livro só confere os mecanismos que já estão ligados a ele (``livro_ativacao.MECANISMOS_LIGADOS``: cada um registra o seu em
``livro_registros.registrar_mecanismo`` ao ser importado, e este script os importa antes de conferir).
"""
import argparse
import json
from pathlib import Path
import sys

from comum import ROOT
import livro_ativacao
import livro_registros


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('caso', nargs='?')
    parser.add_argument('--raiz', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    livro_ativacao.carregar_mecanismos()
    if args.caso is None:  # null quando a primeira passada se completou; senão quantas apurações, desde quando e as causas (sem id)
        print(json.dumps({'ativacao_pendente': livro_ativacao.ativacao_pendente(args.raiz)}, ensure_ascii=False, indent=2))
        return 0
    resultado = livro_registros.verificar(args.raiz, args.caso)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 1 if any(p['gravidade'] == 'adulteracao' for p in resultado['problemas']) else 0


if __name__ == '__main__':
    sys.exit(main())
