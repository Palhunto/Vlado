"""Refaz o pacote da apuração de exemplo (modelos/exemplo/campo_verde): o pacote.json com a versão e os hashes.

  python scripts/gerar_pacote_exemplo.py              # só os hashes (depois de mudar conteudo.json ou um documento)
  python scripts/gerar_pacote_exemplo.py --ocr        # também a leitura por OCR do digitalizado (exige Tesseract)
  python scripts/gerar_pacote_exemplo.py --versao 2   # versão nova (os exemplos já criados guardam a deles)

Sempre refaz também o mapa de páginas dos PDFs do pacote (mapa_paginas.json), medido uma vez no processo isolado da
extração (SEG-01) e congelado com a versão do extrator: a montagem do exemplo o usa em vez de medir de novo.

O --ocr lê o PDF digitalizado com o mesmo OCR do cadastro (extrair_pdf, com o OCR ligado) e congela o texto e o
motor em ocr_medicao.json. Sem Tesseract, ele recusa: o OCR do pacote nunca é escrito à mão. Nada aqui chama modelo
nem rede.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import escrever_json, ler_json, sha256  # noqa: E402
import exemplo  # noqa: E402

LINHA = re.compile(r'^\[L[0-9]{4,}\] ?(.*)$')
PAGINA = re.compile(r'^## .+ - pagina PDF ([1-9][0-9]*)$')


def ler_ocr(pasta: Path) -> dict:
    """The OCR reading of the scanned document, by the cadastro's own extraction with OCR on."""
    import extrair_pdf
    import ocr
    diagnostico = ocr.diagnostico()
    if not diagnostico['disponivel']:
        raise SystemExit('Sem OCR neste ambiente (' + str(diagnostico.get('motivo')) + '): rode dentro da imagem Docker.')
    conteudo = ler_json(pasta / 'conteudo.json')
    documento = next(d for d in conteudo['documentos'] if d.get('leitura') == 'ocr')
    with tempfile.TemporaryDirectory() as temporaria:
        destino = Path(temporaria) / 'D000_texto_pdf.md'
        resultado = extrair_pdf.extrair_pdf(pasta / documento['arquivo'], 'D000', destino, ocr_ativo=True)
        if resultado['estado'] != 'extraido' or not resultado['paginas_ocr']:
            raise SystemExit('O OCR não leu o digitalizado: ' + str(resultado.get('estado')))
        paginas, atual = [], None
        for linha in destino.read_text(encoding='utf-8').splitlines():
            if PAGINA.match(linha):
                atual = []
                paginas.append(atual)
            elif atual is not None and LINHA.match(linha):
                atual.append(LINHA.match(linha)[1])
    motor = resultado['ocr_motor'] or {}
    nome = motor.get('motor') or 'ocr'
    return {'esquema': 1, 'motor': nome, 'versao': (motor.get('versoes') or {}).get(nome) or '',
            'idiomas': motor.get('idiomas') or 'por', 'gerado_em': datetime.now(timezone.utc).date().isoformat(),
            'metodo_do_cadastro': resultado['metodo'], 'linhas': paginas}


def medir_paginas(pasta: Path, conteudo: dict) -> dict:
    """The page map of each PDF of the package, by the same isolated measurer as a round (fila_extracao)."""
    import extrair_pdf
    import fila_extracao
    documentos = {}
    for documento in conteudo['documentos']:
        caminho = pasta / documento['arquivo']
        if caminho.suffix.lower() == '.pdf':
            documentos[documento['arquivo']] = {'sha256': sha256(caminho), 'mapa': fila_extracao.mapear_paginas(caminho)}
    return {'esquema': 1, 'versao_extrator': extrair_pdf.VERSAO_EXTRATOR, 'documentos': documentos}


def gerar(pasta: Path = exemplo.PACOTE, *, versao=None, com_ocr=False) -> dict:
    pasta = Path(pasta)
    conteudo = ler_json(pasta / 'conteudo.json')
    if com_ocr:
        documento = next(d for d in conteudo['documentos'] if d.get('leitura') == 'ocr')
        escrever_json(pasta / documento['ocr'], ler_ocr(pasta))
    escrever_json(pasta / exemplo.MAPA_DO_PACOTE, medir_paginas(pasta, conteudo))
    atual = ler_json(pasta / 'pacote.json') if (pasta / 'pacote.json').is_file() else {}
    arquivos = ['conteudo.json', exemplo.MAPA_DO_PACOTE, *(d['arquivo'] for d in conteudo['documentos'])]
    arquivos += [d['ocr'] for d in conteudo['documentos'] if d.get('ocr') and (pasta / d['ocr']).is_file()]
    descricao = {'esquema': 1, 'versao': str(versao or atual.get('versao') or '1'),
                 'descricao': 'Apuração de exemplo do primeiro uso (item 8): documentos fictícios de dados_sinteticos.py.',
                 'arquivos': {relativo: sha256(pasta / relativo) for relativo in sorted(arquivos)}}
    escrever_json(pasta / 'pacote.json', descricao)
    return descricao


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ocr', action='store_true')
    parser.add_argument('--versao')
    args = parser.parse_args()
    descricao = gerar(versao=args.versao, com_ocr=args.ocr)
    print(f"Pacote do exemplo, versão {descricao['versao']}: {len(descricao['arquivos'])} arquivos.")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
