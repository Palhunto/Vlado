"""Ativa, completa ou ajusta o livro de registros de uma apuração (P66). **Caminho de quem tem o disco e a conta do servidor, não uma proteção.**

    python scripts/ativar_livro.py --servidor-parado --passada
    python scripts/ativar_livro.py --servidor-parado --caso <caso> --razao <codigo> [--reativar]
    python scripts/ativar_livro.py --servidor-parado --reconciliar <caso> --razao <codigo>
    python scripts/ativar_livro.py --servidor-parado --encerrar-pendencia <caso> <registro> --razao <codigo>

Quem pode reescrever o livro e os registros pode também rodar isto: o script não impede nada que o dono do disco já possa fazer. O que ele garante é que o
ato **fica no livro** (``por: operador``, com o código da razão), onde o caso o mostra e o dossiê o conta. A razão é um código fechado (``--razao`` aceita só
os de ``livro_registros.RAZOES``); nenhum nome nem frase vai para o livro. Exige a razão, a confirmação ``--servidor-parado`` (o script não tem
como saber se a Mesa está de pé: quem o roda afirma que parou) e a trava do cadastro durante todo o ato. Nunca há rota para isto.
``--reativar`` refaz a ficha de um livro que já tem a linha de ativação (ficha perdida ou ilegível): isso não aceita como verdade um evento trocado. **Se o livro
sumiu, começa outro com o que está no disco hoje, inclusive o que foi trocado:** é o recomeço do livro, e quem o roda diz que o disco é a verdade. ``--reconciliar`` aceita eventos **acrescentados**
(uma versão antiga do programa grava evento sem linha) e não evento trocado nem retirado.
"""
import argparse
import json
from pathlib import Path
import sys

from comum import ROOT
import livro_ativacao
import livro_registros
import trava_cadastro


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--raiz', type=Path, default=ROOT)
    parser.add_argument('--servidor-parado', action='store_true', help='Confirmo que a Mesa está parada (o script não consegue saber).')
    parser.add_argument('--razao', choices=sorted(livro_registros.RAZOES), help='Por que (obrigatória): um código fechado, gravado no livro.')
    ato = parser.add_mutually_exclusive_group(required=True)
    ato.add_argument('--passada', action='store_true', help='A passada da subida (ativa os casos só na primeira vez; resolve pendências).')
    ato.add_argument('--caso', help='Ativa o livro deste caso.')
    ato.add_argument('--reconciliar', metavar='CASO')
    ato.add_argument('--encerrar-pendencia', nargs=2, metavar=('CASO', 'REGISTRO'))
    parser.add_argument('--reativar', action='store_true')
    args = parser.parse_args(argv)
    if not args.servidor_parado:
        parser.error('Informe --servidor-parado: o ato muda o livro e a Mesa precisa estar parada.')
    if not (args.razao or '').strip():
        parser.error('Informe --razao: o ato fica gravado no livro com ela.')
    livro_ativacao.carregar_mecanismos()
    quem = 'operador'
    with trava_cadastro.trava(args.raiz, operacao='ativar_livro'):
        if args.passada:
            resultado = livro_ativacao.passada_da_subida(args.raiz, retomado={})
        elif args.caso:
            resultado = livro_ativacao.ativar_caso(args.raiz, args.caso, por=quem, razao=args.razao, reativar=args.reativar)
        elif args.reconciliar:
            resultado = livro_ativacao.reconciliar(args.raiz, args.reconciliar, razao=args.razao)
        else:
            resultado = livro_ativacao.encerrar_pendencia_do_operador(args.raiz, *args.encerrar_pendencia, razao=args.razao)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
