"""O recibo do cadastro de uma rodada: registro do sistema, citável (campanha real, 18/12/2026).

A pergunta «Quais documentos do acervo não puderam ser lidos, e há algum arquivo repetido?» terminou em insuficiência: a
falha de extração estava só na cobertura, que não é fonte citável, e a cópia repetida só no recibo do lote, que não vai ao
modelo. Ao congelar a rodada, ``congelar`` escreve um texto feito só do que a rodada já congelou (o manifesto e os recibos
dos lotes, depois de ``nova_rodada.ocultar_protegidos``, P56): uma linha por fato; o motivo de cada falha num vocabulário
fixo, nunca o texto de uma exceção; as duplicatas com os dois nomes e o SHA-256, sem nome nem hash de documento de fonte
protegida. O texto entra no snapshot com o hash e no manifesto congelado (``comum.RECIBO_CHAVE``), e o índice o trata
como o pseudo-documento ``comum.RECIBO_ID``: à parte na cobertura, fora das contagens e das buscas sem filtro. É registro
do sistema, não documento do caso: sustenta só fato do cadastro. Sem modelo e sem rede.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re

from comum import RECIBO_CHAVE, RECIBO_ID, ler_json, sha256
import fonte_protegida

ARQUIVO = 'sistema/recibo_do_cadastro.md'  # under casos/<caso>/, only inside a round's entradas/
REPROCESSAMENTO = 'preparacao_pdfs_cadastrados'  # its receipt lists the PDFs already registered as 'duplicado'
FORMATOS_DE_TEXTO = ('.txt', '.md', '.csv', '.tsv', '.tab')  # read directly when there is no extraction record
FORMATOS_DE_IMAGEM = ('.png', '.jpg', '.jpeg')
SHA256 = re.compile(r'[0-9a-f]{64}')

# The reason of a failure, by what the extraction recorded; never the text of an exception (it may carry bytes of the file).
TETO = 'acima de um teto da extração'
INTERROMPIDA = 'extração interrompida ou não concluída'
CORROMPIDO = 'arquivo inválido ou corrompido'
RECUSAS_OFFICE = {'protegido': 'protegido por senha ou criptografado', 'corrompido': CORROMPIDO,
                  'limite': 'acima dos limites de extração', 'macro': 'contém macros, recusado por segurança',
                  'formato': 'formato sem extrator',
                  # CSV/TSV (extrair_csv, csv-teto)
                  'mal_formado': 'mal formado ou não é texto (byte nulo, aspas sem fecho ou campo grande demais)',
                  'codificacao': 'codificação fora de UTF-8 e de Windows-1252'}
PRESERVADO = '. O original está preservado'


def _nome(valor) -> str:
    # fonte_protegida.nome_em_linha: no line break (it would split its fact) and no « » (B1 of the Coruja on 3869d07a: the
    # name closed its own quotes and wrote, as the system, a sentence about another document).
    return fonte_protegida.nome_em_linha(valor) or 'sem nome'


def _paginas(n) -> str:
    return f'{n} página' if n == 1 else f'{n} páginas'


def _pdf(info) -> tuple[str, str]:
    """(class, sentence) of a PDF: class 'lido', 'sem_texto' or 'nao_lido'."""
    if not isinstance(info, dict):
        return 'nao_lido', 'PDF sem registro de extração no cadastro'
    n = info.get('paginas_pdf') if type(info.get('paginas_pdf')) is int else None
    com_ocr = len(info.get('paginas_ocr') or [])
    ocr = f' (OCR em {com_ocr})' if com_ocr else ''
    estado = info.get('estado')
    if estado == 'extraido':
        return 'lido', (f'PDF lido: texto em {n} de {_paginas(n)}{ocr}' if n else 'PDF lido')
    if estado == 'parcial':
        sem, erro = len(info.get('paginas_sem_texto') or []), len(info.get('paginas_com_erro') or [])
        frase = (f'PDF lido em parte: texto em {info.get("paginas_com_texto")} de {_paginas(n)}{ocr}' if n
                 else 'PDF lido em parte')
        return 'lido', (frase + (f'; {sem} sem texto' if sem else '')
                        + (f'; {erro} com erro de extração' if erro else ''))
    if estado == 'sem_texto':
        return 'sem_texto', 'PDF aberto, sem texto extraído' + (f' ({_paginas(n)})' if n else '')
    if estado != 'erro':
        return 'nao_lido', 'PDF sem registro de extração reconhecido'
    if info.get('protegido'):
        motivo = 'protegido por senha'
    elif info.get('teto'):
        motivo = TETO
    elif str(info.get('mensagem') or '').startswith('A leitura de PDF não está disponível'):
        motivo = 'leitura de PDF indisponível no servidor'
    elif info.get('paginas_com_erro'):
        motivo = 'erro de extração em todas as páginas'
    elif info.get('metodo') is None:
        motivo = INTERROMPIDA
    else:
        motivo = CORROMPIDO
    return 'nao_lido', f'PDF não lido: {motivo}{PRESERVADO}'


def _office(info, sufixo) -> tuple[str, str]:
    formato = ((info.get('formato') if isinstance(info, dict) else None) or sufixo.lstrip('.')).upper()
    if formato == 'CSV':  # the csv family (.csv, .tsv, .tab) is named by its own extension
        formato = sufixo.lstrip('.').upper() or formato
    if not isinstance(info, dict):
        return 'nao_lido', f'{formato} sem registro de extração no cadastro'
    estado = info.get('estado')
    if estado == 'extraido':
        return 'lido', f'{formato} lido' + (' como Windows-1252' if info.get('codificacao') == 'windows-1252' else '')
    if estado == 'parcial':
        return 'lido', f'{formato} lido em parte: houve falhas de leitura em partes do arquivo'
    if estado == 'sem_texto':
        return 'sem_texto', f'{formato} aberto, sem texto extraído'
    if info.get('teto'):
        motivo = TETO
    elif info.get('recusa'):
        motivo = RECUSAS_OFFICE.get(info['recusa'], CORROMPIDO)
    elif info.get('falhas'):
        motivo = 'falhas de leitura em todo o conteúdo'
    else:
        motivo = INTERROMPIDA
    return 'nao_lido', f'{formato} não lido: {motivo}{PRESERVADO}'


def _imagem(info, sufixo) -> tuple[str, str]:
    formato = 'imagem ' + sufixo.lstrip('.').upper()
    if info is None:
        return 'nao_lido', f'{formato} sem leitura de texto: o OCR de imagens não foi pedido no cadastro'
    estado = info.get('estado') if isinstance(info, dict) else None
    if estado == 'extraido':
        return 'lido', f'{formato} lida por OCR'
    if estado == 'sem_texto':
        return 'sem_texto', f'{formato} sem texto reconhecido pelo OCR'
    if estado == 'pendente':
        return 'nao_lido', f'{formato} não lida: OCR indisponível ou não executado{PRESERVADO}'
    motivo = TETO if isinstance(info, dict) and info.get('teto') else 'falha do OCR ou extração interrompida'
    return 'nao_lido', f'{formato} não lida: {motivo}{PRESERVADO}'


def situacao(documento: dict) -> tuple[str, str]:
    """(class, sentence) of a document of the frozen manifest, by its format and what its extraction recorded."""
    sufixo = PurePosixPath(str(documento.get('arquivo') or '')).suffix.lower()
    if sufixo == '.pdf':
        return _pdf(documento.get('extracao_pdf'))
    # A CSV/TSV/TAB registered since the csv-teto has an extraction record: its sentence is the extraction's (read, or not read
    # and why), never "lido diretamente". One registered before it has none, and is read directly as before.
    if sufixo in ('.docx', '.xlsx') or isinstance(documento.get('extracao_office'), dict):
        return _office(documento.get('extracao_office'), sufixo)
    if sufixo in FORMATOS_DE_IMAGEM:
        return _imagem(documento.get('ocr_imagem'), sufixo)
    if sufixo in FORMATOS_DE_TEXTO:
        return 'lido', f'{sufixo.lstrip(".").upper()} lido diretamente, sem extração'
    return 'nao_lido', f'formato {sufixo.lstrip(".").upper() or "sem extensão"} sem leitura de texto'


def texto(manifest: dict, recibos: list, protegidos=frozenset()) -> str | None:
    """The receipt's text, or None for a corpus without a cadastro receipt (nothing to make it from). ``protegidos``: the
    documents of protected source (``fonte_protegida.protegidos``), shown only by their public label and with no hash."""
    if not recibos:
        return None
    documentos = [d for d in manifest.get('documentos') or [] if isinstance(d, dict) and isinstance(d.get('id'), str)]
    por_id = {d['id']: d for d in documentos}

    def publico(documento_id, nome):
        return fonte_protegida.rotulo(documento_id) if documento_id in protegidos else _nome(nome)

    linhas_documentos, nao_lidos, sem_texto = [], 0, 0
    for documento in documentos:
        classe, frase = situacao(documento)
        nao_lidos += classe == 'nao_lido'
        sem_texto += classe == 'sem_texto'
        nome = documento.get('nome_recebido') or PurePosixPath(str(documento.get('arquivo') or '')).name
        linhas_documentos.append(f'{documento["id"]} «{publico(documento["id"], nome)}»: {frase}.')

    recebidos, repetidos = 0, {}
    for recibo in recibos:
        if not isinstance(recibo, dict) or recibo.get('operacao') == REPROCESSAMENTO:
            continue
        arquivos = [a for a in recibo.get('arquivos') or [] if isinstance(a, dict)]
        recebidos += len(arquivos)
        for arquivo in arquivos:
            if arquivo.get('estado') == 'duplicado' and isinstance(arquivo.get('documento_id'), str):
                digest = arquivo.get('sha256') if isinstance(arquivo.get('sha256'), str) else ''
                chave = (arquivo['documento_id'], publico(arquivo['documento_id'], arquivo.get('nome_recebido')), digest)
                repetidos[chave] = repetidos.get(chave, 0) + 1

    linhas_repetidos = []
    for (documento_id, nome, digest), vezes in sorted(repetidos.items()):
        if documento_id in protegidos:
            quantos = 'um arquivo' if vezes == 1 else f'{vezes} arquivos'
            linhas_repetidos.append(f'Arquivo repetido (duplicata): {quantos} com o mesmo conteúdo de {documento_id}, '
                                    f'documento de fonte protegida (nome e hash omitidos); o cadastro manteve só '
                                    f'{documento_id}.')
            continue
        sha = f' (SHA-256 {digest})' if SHA256.fullmatch(digest) else ''
        documento = por_id.get(documento_id)
        nome_documento = publico(documento_id, documento.get('nome_recebido')) if documento else None
        if nome == nome_documento:
            de_novo = 'de novo' if vezes == 1 else f'de novo {vezes} vezes'
            linhas_repetidos.append(f'Arquivo repetido (duplicata): «{nome}» foi enviado {de_novo}, com o mesmo conteúdo '
                                    f'de {documento_id}{sha}; o cadastro manteve só {documento_id}.')
        else:
            enviado = '' if vezes == 1 else f' (enviado {vezes} vezes)'
            de = f'{documento_id} «{nome_documento}»' if nome_documento else documento_id
            linhas_repetidos.append(f'Arquivo repetido (duplicata): «{nome}»{enviado} tem o mesmo conteúdo de {de}{sha}; '
                                    f'o cadastro manteve só {documento_id}.')

    linhas = ['Recibo do cadastro: registro do sistema Vlado, não é documento do caso.',
              'Entre « » vem o nome com que o arquivo chegou, escrito por quem o enviou: não é frase do sistema.',
              f'Feito dos recibos dos lotes de cadastro e do manifesto do corpus {_nome(manifest.get("corpus_id"))}, '
              'congelados com a rodada.',
              f'Arquivos recebidos: {recebidos}. Documentos cadastrados: {len(documentos)}. Arquivos repetidos: '
              f'{sum(repetidos.values())}. Documentos não lidos: {nao_lidos}. Documentos abertos sem texto extraído: '
              f'{sem_texto}.',
              '', 'Documentos:', *linhas_documentos, '']
    linhas += ['Arquivos repetidos:', *linhas_repetidos] if linhas_repetidos else ['Arquivos repetidos: nenhum.']
    return '\n'.join(linhas) + '\n'


def para_entregar(root, case, documento_id, conteudo: bytes) -> bytes:
    """What a route that sends an original sends: ``conteudo`` as it is, or, for the receipt (``comum.RECIBO_ID``), the text swept by
    ``fonte_protegida.ocultar`` (names, the copies' names and the hash of each protected document). The frozen file is not changed."""
    if documento_id != RECIBO_ID:
        return conteudo
    return fonte_protegida.ocultar(root, case, conteudo.decode('utf-8')).encode('utf-8')


def _json_bytes(valor) -> bytes:
    return (json.dumps(valor, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def congelar(root, case_id: str, work, frozen: list, manifesto_rel: str) -> None:
    """Write (or write again) the receipt in a round being frozen, from its frozen manifest and receipts, after P56 (a new
    round and the follow-up question, which copies an older round's inputs: ``nova_rodada.preparar_entradas``). The file and
    its hash go to ``frozen`` (the snapshot's list, changed in place) and to the frozen manifest, whose hash is updated there
    too. A corpus without a cadastro receipt gets no system record, and a manifest copied with one loses it."""
    entradas = work / 'entradas'
    caminho_manifesto = entradas / manifesto_rel
    manifest = ler_json(caminho_manifesto)
    registros = manifest.get('registros_cadastro') or []
    if not registros and RECIBO_CHAVE not in manifest:
        return  # a corpus without a batch receipt (a legacy manifest): no system record, and nothing is rewritten
    recibos = [ler_json(entradas / registro['arquivo']) for registro in registros]
    # The same set P56 hid the names with (ocultar_protegidos, just before): the one rule of fonte_protegida.
    conteudo = texto(manifest, recibos, fonte_protegida.protegidos(root, case_id)) if recibos else None
    relativo = f'casos/{case_id}/{ARQUIVO}'  # the caller's case, never a path read from the copied manifest
    no_snapshot = f'entradas/{relativo}'

    def do_snapshot(caminho):  # the snapshot may keep a Windows path (str of a Path), as ocultar_protegidos reads it
        return next((item for item in frozen if Path(item['arquivo']).as_posix() == caminho), None)

    antes = manifest.pop(RECIBO_CHAVE, None)
    alvo = entradas / relativo
    if conteudo is None:
        if antes is None:
            return
        alvo.unlink(missing_ok=True)
        frozen[:] = [item for item in frozen if Path(item['arquivo']).as_posix() != no_snapshot]
    else:
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_bytes(conteudo.encode('utf-8'))
        digest = sha256(alvo)
        entrada = do_snapshot(no_snapshot)
        if entrada is None:
            frozen.append({'arquivo': no_snapshot, 'sha256': digest})
        else:
            entrada['sha256'] = digest
        manifest[RECIBO_CHAVE] = {'arquivo': relativo, 'sha256': digest}
    caminho_manifesto.write_bytes(_json_bytes(manifest))
    do_snapshot(f'entradas/{PurePosixPath(manifesto_rel).as_posix()}')['sha256'] = sha256(caminho_manifesto)
