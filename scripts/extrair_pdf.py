"""Extract a PDF to page/line text: native text first, local OCR only for pages without usable text."""
import argparse
from pathlib import Path
from comum import descrever_excecao, sha256
import ocr
import tetos_extracao as tetos

SEM_TEXTO = '[SEM TEXTO EXTRAIVEL NESTA PAGINA]'
ERRO_TEXTO = '[ERRO DE EXTRACAO NESTA PAGINA]'
# Pages with fewer alphanumeric characters than this (e.g. only a stamped page number) are
# treated as lacking usable native text and become OCR candidates.
MINIMO_ALFANUMERICOS_NATIVO = 10
# L7: a scanned page often carries a native footer (electronic signature, verification code, page number)
# with more than the minimum above, and its body, an image, was never read. A page that draws an image,
# whose native text is short and lies ONLY in the header and footer bands (the top and bottom
# FAIXA_CABECALHO_RODAPE of the page) is also a candidate. Native text in the body keeps the page native
# (B3 of the review): a letter on a full-page letterhead image has its body as native text, and the OCR
# would replace it with a reading that can err.
# R11 (P51): how much of the page the image covers no longer counts. The 60% minimum was a stand-in for "the
# body is an image", which the body-word test above now says directly; it let through 4 of the 36 footer-only
# pages of a real corpus, whose pieces paste the image between wide margins (40% to 55% of the page, and
# 25% in a calculation table), and any fixed value would just move the cut to the next layout.
# Even then the OCR reading replaces the native one only when it brings at least GANHO_MINIMO_OCR more
# alphanumeric characters (about a sentence), so a page with a large photo and a footer caption keeps its text.
MAXIMO_ALFANUMERICOS_RODAPE = 400
FAIXA_CABECALHO_RODAPE = 0.15
GANHO_MINIMO_OCR = 50
# Version of the PDF extraction rules, kept in each extraction (extracao_pdf.versao_extrator). A PDF extracted
# without it (before this mark) or with an older one is extracted again by --preparar-pdfs, in a new corpus
# version (R14 of the Lupa). Raise it whenever a rule changes what a page reads.
VERSAO_EXTRATOR = '2'
# R14 and R7 of the Lupa: the page map of a round (mapa_paginas). An image inside a page with body text is
# "a conferir" when the images drawn in the body band cover at least this share of the page; an image over
# IMAGEM_DE_FUNDO of the page is the page itself (a scan under its text layer) and does not count.
IMAGEM_NO_CORPO_MINIMA = 0.05
IMAGEM_DE_FUNDO = 0.9


def _alfanumericos(texto: str) -> int:
    return sum(1 for c in texto if c.isalnum())


def _medir_pagina(pymupdf, pagina, com_chaves=False):
    """(fração da página coberta por imagens, há palavra no corpo, [(chave da imagem, fração da página que ela cobre
    no corpo)] sem as de fundo). As caixas onde cada imagem é desenhada são recortadas à página; o corpo é a página
    sem as faixas de cabeçalho e rodapé, e a palavra conta pelo centro. A chave (``com_chaves``) é o hash da imagem
    (o mesmo xref tem o mesmo hash, e a mesma imagem embutida de novo também) ou, sem ele, o xref."""
    area = abs(pagina.rect)
    topo = pagina.rect.y0 + pagina.rect.height * FAIXA_CABECALHO_RODAPE
    base = pagina.rect.y1 - pagina.rect.height * FAIXA_CABECALHO_RODAPE
    faixa = pymupdf.Rect(pagina.rect.x0, topo, pagina.rect.x1, base)
    coberta, no_corpo = 0.0, []
    for info in (pagina.get_image_info(hashes=True, xrefs=True) if com_chaves else pagina.get_image_info()):
        caixa = pymupdf.Rect(info['bbox']) & pagina.rect
        if caixa.is_empty:
            continue
        coberta += abs(caixa)
        if not area or abs(caixa) / area >= IMAGEM_DE_FUNDO:
            continue
        dentro_do_corpo = caixa & faixa
        if not dentro_do_corpo.is_empty:
            chave = (('hash', bytes(info['digest']).hex()) if info.get('digest') else ('xref', info.get('xref'))
                     ) if com_chaves else None
            no_corpo.append((chave, abs(dentro_do_corpo) / area))
    corpo = any(topo < (palavra[1] + palavra[3]) / 2 < base and _alfanumericos(palavra[4])
                for palavra in pagina.get_text('words'))
    return (min(1.0, coberta / area) if area else 0.0), corpo, no_corpo


def _abrir_pymupdf(source: Path):
    import pymupdf
    documento = pymupdf.open(str(source))
    if documento.needs_pass and not documento.authenticate(''):
        documento.close()
        raise ValueError('PDF protegido por senha.')
    return pymupdf, documento


def imagem_e_corpo(source: Path, paginas) -> dict:
    """{página: (fração da área coberta por imagens, há texto nativo no corpo)}, pelo PyMuPDF (``_medir_pagina``).
    Sem PyMuPDF ou com o PDF ilegível para ele, {}: vale só o mínimo de texto nativo."""
    paginas = sorted(set(paginas))
    if not paginas:
        return {}
    try:
        pymupdf, documento = _abrir_pymupdf(source)
    except Exception:  # noqa: BLE001 - optional: the extraction goes on with the native-text rule only
        return {}
    result = {}
    try:
        for numero in paginas:
            fracao, corpo, _ = _medir_pagina(pymupdf, documento[numero - 1])
            result[numero] = (fracao, corpo)  # the L7 keeps every image, repeated or not
    except Exception:  # noqa: BLE001
        return {}
    finally:
        documento.close()
    return result


def mapa_pdf(source: Path) -> dict:
    """Mapa de todas as páginas (R14 e R7): {"paginas": {"<n>": {"corpo": bool, "imagem_no_corpo": fração}}}.
    Roda só no processo isolado da extração (SEG-01; ``fila_extracao.Fila.mapear_paginas``). ValueError com o
    motivo quando o PDF não pode ser medido."""
    try:
        pymupdf, documento = _abrir_pymupdf(source)
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - reported as the reason the pages were not mapped
        raise ValueError(f'PDF ilegível para o mapa de páginas ({type(exc).__name__}).') from exc
    try:
        medidas = [_medir_pagina(pymupdf, pagina, com_chaves=True)[1:] for pagina in documento]
        # R1 of the Coruja on 6ce883a: an image drawn on more than one page of the same document (letterhead, seal,
        # logo, a repeated figure) is part of the layout, not a picture to check: it does not count. Without this,
        # one letterhead marked 126 pages of a real corpus.
        paginas_por_chave = {}
        for numero, (_, imagens) in enumerate(medidas, 1):
            for chave, _ in imagens:
                paginas_por_chave.setdefault(chave, set()).add(numero)
        paginas = {}
        for numero, (corpo, imagens) in enumerate(medidas, 1):
            unicas = sum(fracao for chave, fracao in imagens if len(paginas_por_chave[chave]) == 1)
            paginas[str(numero)] = {'corpo': corpo, 'imagem_no_corpo': round(min(1.0, unicas), 4)}
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f'PDF ilegível para o mapa de páginas ({type(exc).__name__}).') from exc
    finally:
        documento.close()
    return {'paginas': paginas}


def _tentar_ocr(source: Path, candidatas: list, result: dict) -> dict:
    """Run OCR on candidate pages; never raises. Returns {pagina: {'texto'|'erro'}}.

    Pages over the pixel caps (``tetos_extracao``: the page at 300 dpi, or an image it declares)
    are never rendered nor sent to the engine: they get an error with the reason.
    """
    recusadas = tetos.paginas_acima_do_teto(source, candidatas)
    if recusadas:
        result['paginas_acima_do_teto'] = sorted(recusadas)
    lidas = _ocr_das_paginas(source, [n for n in candidatas if n not in recusadas], result)
    return {**lidas, **{numero: {'erro': mensagem} for numero, mensagem in recusadas.items()}}


def _ocr_das_paginas(source: Path, candidatas: list, result: dict) -> dict:
    if not candidatas:
        return {}
    try:
        disponibilidade = ocr.diagnostico()
        if not disponibilidade['disponivel']:
            result['ocr_indisponivel'] = disponibilidade.get('motivo') or 'OCR indisponivel.'
            return {}
        reconhecido = ocr.reconhecer(source, candidatas)
    except ocr.OcrIndisponivel as exc:
        result['ocr_indisponivel'] = str(exc)
        return {}
    except Exception as exc:
        result['ocr_tentado'] = True
        erro = f'{type(exc).__name__}: {str(exc)[:500]}'
        return {numero: {'erro': erro} for numero in candidatas}
    result['ocr_tentado'] = True
    result['ocr_motor'] = {'motor': reconhecido['motor'], 'versoes': reconhecido['versoes'],
                           'idiomas': reconhecido['idiomas'], 'avisos': reconhecido.get('avisos', []),
                           'paginas_giradas_antes': reconhecido.get('paginas_giradas_antes', []),
                           'paginas_tesseract_direto': reconhecido.get('paginas_tesseract_direto', [])}
    return reconhecido['paginas']


def _orientacao_resumo(registro: dict) -> str:
    giro = registro.get('giro_aplicado', 0)
    lida = f'girada {giro} graus' if giro else 'como esta'
    texto_de = f'; texto de {registro["texto_de"]}' if registro.get('texto_de') else ''
    if registro.get('decisao') == 'leitura_dupla':
        original, girada = registro['original']['medida'], registro['girada']['medida']
        medidas = ('sem medida (Tesseract nao gerou o .tsv)' if original is None or girada is None
                   else f'confianca media das palavras {original} como esta e {girada} girada')
        return (f'{lida} (OSD sugeriu {registro["osd_giro"]} com confianca {registro["osd_confianca"]}; '
                f'leitura dupla, {medidas}{texto_de})')
    return f'{lida} (OSD, confianca {registro["osd_confianca"]}{texto_de})'


def _rodape(result: dict) -> str:
    paginas = result.get('paginas_imagem_com_rodape')
    if not paginas:
        return ''
    return (' e nas paginas ' + ', '.join(map(str, paginas)) + ', com imagem e texto nativo so no cabecalho e no '
            'rodape')


def _metodo(pypdf_version: str, result: dict) -> str:
    base = f'pypdf {pypdf_version}; extract_text por pagina'
    motor = result.get('ocr_motor')
    if result['paginas_ocr'] and motor:
        versoes = ', '.join(f'{k} {v}' for k, v in motor['versoes'].items() if v)
        nome = motor['motor']
        if nome == 'ocrmypdf':
            # Pages the double reading turned: PyMuPDF turned them in a temporary copy for OCRmyPDF or,
            # if that copy failed, Tesseract read the PyMuPDF render directly instead of OCRmyPDF.
            giradas = [n for n in motor.get('paginas_giradas_antes', []) if n in result['paginas_ocr']]
            diretas = [n for n in motor.get('paginas_tesseract_direto', []) if n in result['paginas_ocr']]
            if giradas:
                nome += ('; paginas ' + ', '.join(map(str, giradas)) + ' giradas pelo PyMuPDF numa copia '
                         'temporaria antes do OCRmyPDF (leitura dupla)')
            if diretas:
                nome += ('; paginas ' + ', '.join(map(str, diretas)) + ' lidas pelo Tesseract direto sobre a '
                         'renderizacao do PyMuPDF, sem o OCRmyPDF')
        return (f'{base}; OCR local ({nome}; {versoes}; idiomas {motor["idiomas"]}) somente nas '
                'paginas sem texto nativo' + _rodape(result) + '; reconhecimento automatico sujeito a erros; '
                'sem correcao editorial.')
    if result['ocr_tentado']:
        return (f'{base}; OCR local tentado nas paginas sem texto nativo{_rodape(result)}, sem texto reconhecido; '
                'sem correcao editorial.')
    return f'{base}; sem OCR ou correcao editorial.'


def extrair_pdf(source: Path, identifier: str, target: Path, *, ocr_ativo: bool = True) -> dict:
    """Return an explicit extraction outcome; storage failures still abort registration."""
    if target.exists():
        raise FileExistsError('Nao sobrescrever extracao existente; usar nova versao.')
    result = {'estado': 'erro', 'paginas_pdf': None, 'paginas_com_texto': 0,
              'paginas_texto_nativo': [], 'paginas_ocr': [],
              'paginas_sem_texto': [], 'paginas_com_erro': [], 'ocr': False, 'ocr_tentado': False,
              'ocr_motor': None, 'protegido': False, 'paginas_origem': {},
              'conferencia_humana': 'nao_realizada', 'metodo': None,
              'versao_extrator': VERSAO_EXTRATOR}
    # Catch PDF/dependency errors only. Do not disguise a failed write as a readable original.
    try:
        import pypdf
        pypdf_version = pypdf.__version__
        result['metodo'] = f'pypdf {pypdf_version}; extract_text por pagina; sem OCR ou correcao editorial.'
        reader = pypdf.PdfReader(source)
        if reader.is_encrypted and not reader.decrypt(''):
            result['protegido'] = True
            raise ValueError('PDF protegido por senha; texto nao extraido.')
        # The declared count first: a page tree with millions of entries is never walked.
        declaradas = tetos.paginas_declaradas(reader)
        teto = tetos.teto_paginas(declaradas)
        count = None if teto else len(reader.pages)
        teto = teto or tetos.teto_paginas(count)
        if teto:
            result.update(paginas_pdf=count if count is not None else declaradas, mensagem=teto, teto=teto)
            return result
        if count == 0:
            raise ValueError('PDF sem paginas; texto nao extraido.')
        result['paginas_pdf'] = count
    except ImportError:
        result['mensagem'] = 'A leitura de PDF não está disponível neste servidor. Peça a quem administra a Mesa para instalar as dependências de `requirements.txt`.'
        return result
    except Exception as exc:
        result['mensagem'] = descrever_excecao(exc, 1000)  # an OSError names the file: type and errno only
        return result

    native, native_errors = {}, {}
    for number in range(1, count + 1):
        try:
            native[number] = reader.pages[number - 1].extract_text() or ''
        except Exception as exc:
            native[number] = ''
            native_errors[number] = f'{type(exc).__name__}: {str(exc)[:1000]}'
        ocr._avisar('texto', number, count)  # progress for the extraction queue (ocr.execucao); no-op outside it
    candidates = [n for n in range(1, count + 1)
                  if _alfanumericos(native[n]) < MINIMO_ALFANUMERICOS_NATIVO]
    curtas = [n for n in range(1, count + 1) if n not in candidates and n not in native_errors
              and _alfanumericos(native[n]) <= MAXIMO_ALFANUMERICOS_RODAPE]
    analise = imagem_e_corpo(source, curtas) if ocr_ativo else {}
    rodape = sorted(n for n, (fracao, corpo) in analise.items() if fracao > 0 and not corpo)
    if rodape:
        result['paginas_imagem_com_rodape'] = rodape
        candidates = sorted(candidates + rodape)
    recognized = _tentar_ocr(source, candidates, result) if candidates and ocr_ativo else {}
    if candidates and not ocr_ativo:
        result['ocr_indisponivel'] = 'OCR nao solicitado para esta extracao.'

    body = []
    for number in range(1, count + 1):
        body.extend([f'## {identifier} - pagina PDF {number}', ''])
        outcome = recognized.get(number, {})
        ocr_text = outcome.get('texto', '')
        nativos = _alfanumericos(native[number])
        lidos = _alfanumericos(ocr_text)
        use_ocr = lidos >= nativos + GANHO_MINIMO_OCR if number in rodape else lidos > nativos
        if use_ocr:
            lines, origin = ocr_text.splitlines(), 'ocr'
            if outcome.get('orientacao'):
                # Which way the page was read and the measure that decided it (ocr._orientar_pagina).
                result.setdefault('ocr_orientacao', {})[str(number)] = outcome['orientacao']
        elif native[number].strip():
            lines, origin = native[number].splitlines(), 'texto_nativo'
        else:
            lines, origin = [], None
        if outcome.get('aviso_orientacao'):
            # The orientation check failed (e.g. timeout): the page kept the OCRmyPDF reading unchecked.
            result.setdefault('ocr_avisos_orientacao', {})[str(number)] = outcome['aviso_orientacao']
        if origin:
            result['paginas_com_texto'] += 1
            result['paginas_texto_nativo' if origin == 'texto_nativo' else 'paginas_ocr'].append(number)
            result['paginas_origem'][str(number)] = origin
            body.extend(f'[L{line:04d}] {content}' for line, content in enumerate(lines, 1))
        elif number in native_errors or 'erro' in outcome:
            stage = 'extracao' if number in native_errors else 'ocr'
            result['paginas_com_erro'].append({'pagina_pdf': number, 'etapa': stage,
                                              'erro': native_errors.get(number) or outcome['erro']})
            body.append(ERRO_TEXTO)
        else:
            result['paginas_sem_texto'].append(number)
            body.append(SEM_TEXTO)
        body.append('')
    result['ocr'] = bool(result['paginas_ocr'])
    result['metodo'] = _metodo(pypdf_version, result)
    if result['paginas_com_erro']:
        result['estado'] = 'parcial' if result['paginas_com_texto'] else 'erro'
    elif result['paginas_sem_texto']:
        result['estado'] = 'parcial' if result['paginas_com_texto'] else 'sem_texto'
    else:
        result['estado'] = 'extraido'
    origins = '; '.join(f'{n}={o}' for n, o in result['paginas_origem'].items()) or 'nenhuma pagina com texto'
    header = [f'# {identifier} - copia textual de trabalho', '',
              f'Original: {source.name}', f'SHA-256 do PDF: {sha256(source)}',
              f'Metodo: {result["metodo"]}',
              f'Origem do texto por pagina (texto_nativo ou ocr): {origins}',
              'Pagina = posicao fisica no PDF. Linhas = copia de trabalho, nao o original.']
    if result['paginas_ocr']:
        header.append('Paginas com origem ocr foram reconhecidas automaticamente e podem conter erros; conferir o original.')
    if result.get('ocr_orientacao'):
        header.append('Orientacao do OCR por pagina: ' + '; '.join(
            f'{n}={_orientacao_resumo(o)}' for n, o in result['ocr_orientacao'].items()))
    if result.get('ocr_avisos_orientacao'):
        header.append('Aviso do OCR por pagina: ' + '; '.join(
            f'{n}={aviso}' for n, aviso in result['ocr_avisos_orientacao'].items()))
    header.append('')
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write('\n'.join(header + body))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf', required=True)
    parser.add_argument('--id', required=True)
    parser.add_argument('--saida', required=True)
    parser.add_argument('--sem-ocr', action='store_true', help='Nao aplicar OCR as paginas sem texto nativo.')
    args = parser.parse_args()
    source, target = Path(args.pdf), Path(args.saida)
    import json
    result = extrair_pdf(source, args.id, target, ocr_ativo=not args.sem_ocr)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result['estado'] == 'erro' else 0


if __name__ == '__main__':
    raise SystemExit(main())
