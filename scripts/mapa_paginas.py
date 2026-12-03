"""Mapa de páginas da rodada (R14 e R7 da Lupa sobre a R002): o que o texto extraído não mostra.

Cada rodada criada daqui em diante congela ``entradas/mapa_paginas.json`` (no ``snapshot.json``, com hash), e a
cobertura (``indice_sqlite.cobertura``, nos dois caminhos: a ação ``cobertura`` da Mesa e ``banco.py cobertura``)
o devolve por documento PDF:

- ``paginas_sem_corpo``: páginas sem palavra no corpo, só no cabeçalho e no rodapé (``extrair_pdf._medir_pagina``),
  e que o OCR não leu: o conteúdo delas pode estar numa imagem que o texto não traz (R14);
- ``paginas_imagem_a_conferir``: ``[{"pagina": n, "motivos": [...]}]``, com ``imagem_no_texto`` (imagens desenhadas
  no corpo de uma página com texto cobrem pelo menos ``extrair_pdf.IMAGEM_NO_CORPO_MINIMA`` dela, sem contar a
  imagem de fundo de uma página digitalizada) e ``figura_anunciada`` (no texto, uma linha terminada em ":" cuja
  linha não vazia seguinte começa por "Fonte:", o padrão das peças de um corpus real para uma figura colada) (R7);
- ``mapa_paginas``: ``mapeado`` ou ``nao_mapeado`` (com ``motivo_mapa``).

E, na cobertura inteira, ``mapa_paginas.aviso_extrator`` quando algum PDF foi extraído por uma versão anterior do
extrator (``extrair_pdf.VERSAO_EXTRATOR``), ou null. Rodadas sem o arquivo (as criadas antes) têm a cobertura de
antes, sem nenhuma dessas chaves.

As medidas do PDF (PyMuPDF) correm só no processo isolado da extração (SEG-01; ``fila_extracao.mapear_paginas``).
Elas valem pelo SHA-256 do original, refeito no pedido (P52): uma rodada nova reaproveita as de uma rodada
anterior do mesmo caso cujo original tem o mesmo hash, e só mede o que falta, antes da trava de cadastro
(``preparar``). O que vem do processo isolado é conferido aqui (``_medidas``), porque o PDF é entrada não confiável.
"""
from __future__ import annotations

import re
from pathlib import Path

from comum import dentro, escrever_json, ler_json, sha256

ESQUEMA = 2  # 2: an image repeated on other pages of the document does not count (R1 of the Coruja on 6ce883a)
ARQUIVO = 'entradas/mapa_paginas.json'
RODADAS_CONSULTADAS = 5  # previous rounds of the case whose measures may be reused
_PAGINA = re.compile(r'^## ([A-Za-z0-9_-]+) - pagina PDF ([1-9][0-9]*)$')
_LINHA = re.compile(r'^\[L[0-9]{4,}\] ?(.*)$')
_FONTE = re.compile(r'\s*fonte\s*:', re.I)
_RODADA = re.compile(r'R[0-9]{3,6}')


def _pdfs(manifest):
    return [d for d in manifest.get('documentos', []) if str(d.get('arquivo', '')).lower().endswith('.pdf')]


def _medidas(bruto) -> dict:
    """{"<n>": {"corpo": bool, "imagem_no_corpo": fração}}, pages 1..N in order; ValueError otherwise."""
    paginas = bruto.get('paginas') if isinstance(bruto, dict) else None
    if not isinstance(paginas, dict) or len(paginas) > 100_000:
        raise ValueError('Mapa de páginas malformado.')
    resultado = {}
    for esperado, (chave, valor) in enumerate(paginas.items(), 1):
        if chave != str(esperado) or not isinstance(valor, dict) or set(valor) != {'corpo', 'imagem_no_corpo'}:
            raise ValueError('Mapa de páginas malformado.')
        fracao = valor['imagem_no_corpo']
        if type(valor['corpo']) is not bool or type(fracao) not in (int, float) or not 0 <= fracao <= 1:
            raise ValueError('Mapa de páginas malformado.')
        resultado[chave] = {'corpo': valor['corpo'], 'imagem_no_corpo': float(fracao)}
    return resultado


def figuras_anunciadas(path: Path, documento_id: str) -> list:
    """Pages of a paged working copy where a line ending in ":" is followed, past blank lines, by "Fonte:"."""
    paginas, pagina, linhas = [], None, []

    def fechar():
        for i, linha in enumerate(linhas):
            if not linha.rstrip().endswith(':') or sum(c.isalnum() for c in linha) < 3:
                continue
            seguinte = next((x for x in linhas[i + 1:] if x.strip()), None)
            if seguinte is not None and _FONTE.match(seguinte):
                paginas.append(pagina)
                return
    for linha in path.read_text(encoding='utf-8').splitlines():
        cabecalho = _PAGINA.fullmatch(linha)
        if cabecalho:
            if pagina is not None:
                fechar()
            pagina, linhas = (int(cabecalho[2]) if cabecalho[1] == documento_id else None), []
            continue
        conteudo = _LINHA.fullmatch(linha)
        if pagina is not None and conteudo:
            linhas.append(conteudo[1])
    if pagina is not None:
        fechar()
    return paginas


def _anteriores(root: Path, caso: str) -> dict:
    """{sha256 of an original: measures} from the latest rounds of the case, each file checked by its snapshot."""
    pasta = root / 'execucoes' / caso
    if not pasta.is_dir():
        return {}
    rodadas = sorted((p for p in pasta.iterdir() if _RODADA.fullmatch(p.name)), key=lambda p: int(p.name[1:]),
                     reverse=True)
    achadas = {}
    for run in rodadas[:RODADAS_CONSULTADAS]:
        try:
            congelado = {x['arquivo']: x['sha256'] for x in ler_json(run / 'snapshot.json')}
            caminho = run / ARQUIVO
            if ARQUIVO not in congelado or sha256(caminho) != congelado[ARQUIVO]:
                continue
            mapa = ler_json(caminho)
            if mapa.get('esquema') != ESQUEMA:
                continue
            for documento in mapa.get('documentos', []):
                if documento.get('mapa_paginas') == 'mapeado' and documento.get('sha256') not in achadas:
                    achadas[documento['sha256']] = _medidas({'paginas': documento['medidas']})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return achadas


def preparar(root: Path, caso: str, mapear) -> dict:
    """Measures for the PDFs of the case's live manifest, before the cadastro lock: reused by hash or measured now.
    {sha256: measures | {"erro": motivo}}. Never raises: what is missing here is measured again when freezing."""
    try:
        manifest = ler_json(dentro(root, f'casos/{caso}/manifesto.json'))
        anteriores = _anteriores(root, caso)
        resultado = {}
        for documento in _pdfs(manifest):
            caminho = dentro(root, documento['arquivo'])
            if not caminho.is_file() or sha256(caminho) != documento.get('sha256'):
                continue
            resultado[documento['sha256']] = anteriores.get(documento['sha256']) or _medir(mapear, caminho)
        return resultado
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _medir(mapear, caminho):
    try:
        return _medidas(mapear(caminho))
    except ValueError as exc:
        return {'erro': str(exc)[:300] or 'As páginas do documento não puderam ser mapeadas.'}


def montar(work: Path, manifest: dict, frozen: list, root: Path, caso: str, mapear, previas=None) -> dict:
    """Write ``entradas/mapa_paginas.json`` of a round being frozen and return its snapshot entry. Only the round's
    own copies count: each original by the hash the freezing just computed."""
    import extrair_pdf  # only when freezing: reading and the coverage stay without it (portable banco.py)
    congelado = {x['arquivo']: x['sha256'] for x in frozen}
    previas = dict(previas or {})
    faltam = None
    documentos = []
    for documento in _pdfs(manifest):
        original = f"entradas/{documento['arquivo']}"
        registro = {'documento_id': documento['id'], 'arquivo': documento['arquivo'], 'sha256': documento['sha256']}
        info = documento.get('extracao_pdf') or {}
        registro['versao_extrator'] = info.get('versao_extrator')
        if congelado.get(original) != documento['sha256']:
            documentos.append({**registro, 'mapa_paginas': 'nao_mapeado',
                               'motivo_mapa': 'O original congelado diverge do manifesto.'})
            continue
        medidas = previas.get(documento['sha256'])
        if medidas is None:
            if faltam is None:
                faltam = _anteriores(root, caso)
            medidas = faltam.get(documento['sha256']) or _medir(mapear, work / original)
        if 'erro' in medidas:
            documentos.append({**registro, 'mapa_paginas': 'nao_mapeado', 'motivo_mapa': medidas['erro']})
            continue
        origem = info.get('paginas_origem') or {}
        sem_corpo = [int(n) for n, m in medidas.items() if not m['corpo'] and origem.get(n) != 'ocr']
        motivos = {}
        for n, m in medidas.items():
            if m['corpo'] and m['imagem_no_corpo'] >= extrair_pdf.IMAGEM_NO_CORPO_MINIMA:
                motivos.setdefault(int(n), []).append('imagem_no_texto')
        derivado = next((d for d in documento.get('derivados', []) if d.get('tipo') == 'texto_extraido_pdf'), None)
        if derivado and congelado.get(f"entradas/{derivado['arquivo']}") == derivado.get('sha256'):
            for n in figuras_anunciadas(work / f"entradas/{derivado['arquivo']}", documento['id']):
                motivos.setdefault(n, []).append('figura_anunciada')
        documentos.append({**registro, 'mapa_paginas': 'mapeado', 'motivo_mapa': None,
                           'paginas_sem_corpo': sorted(sem_corpo),
                           'paginas_imagem_a_conferir': [{'pagina': n, 'motivos': motivos[n]} for n in sorted(motivos)],
                           'medidas': medidas})
    antigos = [d['documento_id'] for d in documentos if d['versao_extrator'] != extrair_pdf.VERSAO_EXTRATOR]
    aviso = None
    if antigos:
        aviso = (f"{', '.join(antigos)}: extraídos por uma versão anterior do extrator de PDF; o texto deles pode não "
                 'ter as regras atuais de leitura (OCR de página só com cabeçalho e rodapé). Preparar os PDFs de '
                 'novo cria uma versão nova do corpus, e as rodadas antigas seguem com o que congelaram.')
    mapa = {'esquema': ESQUEMA, 'versao_extrator_atual': extrair_pdf.VERSAO_EXTRATOR, 'aviso_extrator': aviso,
            'imagem_no_corpo_minima': extrair_pdf.IMAGEM_NO_CORPO_MINIMA, 'documentos': documentos}
    escrever_json(work / ARQUIVO, mapa, exclusivo=True)
    return {'arquivo': ARQUIVO, 'sha256': sha256(work / ARQUIVO)}


def ler(run: Path):
    """The round's map, checked against its snapshot; None for a round frozen without one. ValueError if it was
    frozen and no longer matches."""
    congelado = {x['arquivo']: x['sha256'] for x in ler_json(dentro(run, 'snapshot.json'))}
    if ARQUIVO not in congelado:
        return None
    caminho = dentro(run, ARQUIVO)
    if not caminho.is_file() or sha256(caminho) != congelado[ARQUIVO]:
        raise ValueError(f'Arquivo nao congelado, ausente ou hash divergente: {ARQUIVO}')
    return ler_json(caminho)


def na_cobertura(cobertura: dict, mapa) -> dict:
    """The coverage with the map: per PDF document and in a ``mapa_paginas`` summary. Unchanged without a map."""
    if mapa is None:
        return cobertura
    por_id = {d['documento_id']: d for d in mapa.get('documentos', [])}
    for documento in cobertura.get('documentos', []):
        entrada = por_id.get(documento.get('documento_id'))
        if entrada is None:
            continue
        documento['mapa_paginas'] = entrada['mapa_paginas']
        if entrada['mapa_paginas'] == 'mapeado':
            documento['paginas_sem_corpo'] = entrada['paginas_sem_corpo']
            documento['paginas_imagem_a_conferir'] = entrada['paginas_imagem_a_conferir']
        else:
            documento['motivo_mapa'] = entrada['motivo_mapa']
        documento['versao_extrator'] = entrada['versao_extrator']
    cobertura['mapa_paginas'] = {
        'aviso_extrator': mapa.get('aviso_extrator'),
        'regra': ('paginas_sem_corpo: sem palavra no corpo e sem OCR, o conteúdo pode estar numa imagem; '
                  'paginas_imagem_a_conferir: imagem no corpo de página com texto (imagem_no_texto) ou figura '
                  'anunciada no texto (figura_anunciada). Abra a imagem antes de declarar um valor ausente.')}
    return cobertura
