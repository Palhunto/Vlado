"""Freeze authorized inputs for a new round without invoking a model."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import re
import shutil
from comum import (ROOT, arquivos_do_corpus, arquivos_do_cadastro, carregar_corpus, conferir_projeto,
                   escrever_json, sha256, VERSAO_PROMPTS, pasta_preparacao)
from cadastrar_documentos import _trava
from fontes_web import arquivos_web, modo_do_caso
import mapa_paginas


@contextmanager
def preparar_pasta_rodada(destino: Path):
    if destino.exists():
        raise FileExistsError(f'Rodada ja existe e nao sera sobrescrita: {destino.name}')
    # Both initial questions and follow-ups stage on the same volume without
    # repeating the case ID. Publish only after the caller finishes the snapshot.
    with pasta_preparacao(destino.parent.parent, '.r_') as staging:
        work = staging / destino.name
        work.mkdir()
        yield work
        work.rename(destino)


def _trocar_textos(valor, pares):
    if isinstance(valor, str):
        for velho, novo in pares:
            valor = valor.replace(velho, novo)
        return valor
    if isinstance(valor, dict):
        return {k: _trocar_textos(v, pares) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_trocar_textos(v, pares) for v in valor]
    return valor


def ocultar_protegidos(root: Path, case_id: str, work: Path, frozen: list, manifesto_rel: str) -> None:
    """P56: in the round being frozen, a protected-source document keeps only its identifier.

    The original is copied as ``originais/D001.<ext>``; the round's manifest says ``nome_recebido`` = the public name
    (``fonte_protegida.rotulo``) with the new path; the derived texts (their "Original:" line), the cadastro receipts
    and the page map lose the received name and the file name, with their hashes updated in the manifest and in
    ``frozen``. The case's manifest and the rounds already frozen do not change. The names to hide come from the live
    case manifest and from the copied one (a follow-up round copies an older round). Who is protected is the single
    rule ``fonte_protegida.protegidos`` (B1 of the Coruja on e6f1c10): a divergent or unreadable origins record keeps
    protecting, never a silent "nothing protected".
    """
    import fonte_protegida
    ids = fonte_protegida.protegidos(root, case_id)
    if not ids:
        return
    from comum import ler_json
    entradas = work / 'entradas'
    por_arquivo = {Path(x['arquivo']).as_posix(): x for x in frozen}
    caminho_manifesto = entradas / manifesto_rel
    manifest = ler_json(caminho_manifesto)
    vivo_path = root / 'casos' / case_id / 'manifesto.json'
    vivo = ler_json(vivo_path) if vivo_path.is_file() else {}
    pares = set()
    for doc in [*vivo.get('documentos', []), *manifest.get('documentos', [])]:
        if doc.get('id') not in ids:
            continue
        nome = doc.get('nome_recebido')
        if isinstance(nome, str) and nome and nome != fonte_protegida.rotulo(doc['id']):
            pares.add((nome, fonte_protegida.rotulo(doc['id'])))
        arquivo = PurePosixPath(str(doc.get('arquivo') or ''))
        if arquivo.name and arquivo.name != doc['id'] + arquivo.suffix:
            pares.add((arquivo.name, doc['id'] + arquivo.suffix))
    pares = sorted(pares, key=lambda p: -len(p[0]))

    def regravar(relativo, conteudo: bytes):
        alvo = entradas / relativo
        alvo.write_bytes(conteudo)
        entrada = por_arquivo[f'entradas/{PurePosixPath(relativo).as_posix()}']
        entrada['sha256'] = sha256(alvo)
        return entrada['sha256']

    hashes = {}
    for doc in manifest.get('documentos', []):
        if doc['id'] not in ids:
            continue
        antigo = PurePosixPath(doc['arquivo'])
        novo = antigo.with_name(doc['id'] + antigo.suffix)
        if novo != antigo:
            (entradas / antigo).rename(entradas / novo)
            entrada = por_arquivo.pop(f'entradas/{antigo}')
            entrada['arquivo'] = f'entradas/{novo}'
            por_arquivo[entrada['arquivo']] = entrada
            doc['arquivo'] = str(novo)
        doc['nome_recebido'] = fonte_protegida.rotulo(doc['id'])
        for derivado in doc.get('derivados', []):
            texto = (entradas / derivado['arquivo']).read_bytes().decode('utf-8')
            derivado['sha256'] = hashes[derivado['arquivo']] = regravar(
                derivado['arquivo'], _trocar_textos(texto, pares).encode('utf-8'))

    def recibo(valor):
        if isinstance(valor, dict):
            saida = {k: recibo(v) for k, v in valor.items()}
            if (saida.get('documento_id') or saida.get('id')) in ids:
                for campo in fonte_protegida.CAMPOS_DE_NOME:
                    if saida.get(campo) is not None:
                        saida[campo] = fonte_protegida.rotulo(saida.get('documento_id') or saida.get('id'))
            if saida.get('arquivo') in hashes:
                saida['sha256'] = hashes[saida['arquivo']]
            return saida
        if isinstance(valor, list):
            return [recibo(v) for v in valor]
        return valor

    for registro in manifest.get('registros_cadastro', []):
        dados = _trocar_textos(recibo(ler_json(entradas / registro['arquivo'])), pares)
        registro['sha256'] = regravar(registro['arquivo'], _json_bytes(dados))
    if mapa_paginas.ARQUIVO in por_arquivo:  # a follow-up round copies the older round's page map
        relativo = mapa_paginas.ARQUIVO.split('/', 1)[1]
        regravar(relativo, _json_bytes(_trocar_textos(ler_json(entradas / relativo), pares)))
    regravar(manifesto_rel, _json_bytes(manifest))  # the entries of ``frozen`` were changed in place


def preparar_entradas(root: Path, case_id: str, work: Path, frozen: list, manifesto_rel: str) -> None:
    """What the inputs of every round go through once copied, a new round's and the follow-up question's (which copies an
    older round's, codex_apuracao): P56 first, then the cadastro receipt made from what P56 left (recibo_da_rodada)."""
    ocultar_protegidos(root, case_id, work, frozen, manifesto_rel)
    import recibo_da_rodada
    recibo_da_rodada.congelar(root, case_id, work, frozen, manifesto_rel)


def _json_bytes(valor) -> bytes:
    import json
    return (json.dumps(valor, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def mapear_paginas(pdf):
    """The default page measurer (R14 and R7): a new isolated extraction process (SEG-01)."""
    import fila_extracao
    return fila_extracao.mapear_paginas(pdf)


def criar_rodada(root: Path, identifier: str, question: str, *, tipo='piloto', modelo=None, indice=None, caso=None,
                 mapear=None):
    mapear = mapear or mapear_paginas
    # The page measures go before the cadastro lock; what changes meanwhile is measured when freezing.
    previas = mapa_paginas.preparar(root, caso, mapear) if caso is not None else None
    with _trava(root):
        return _criar_rodada(root, identifier, question, tipo=tipo, modelo=modelo, indice=indice, caso=caso,
                             mapear=mapear, mapas=previas)


def _criar_rodada(root: Path, identifier: str, question: str, *, tipo='piloto', modelo=None, indice=None, caso=None,
                  mapear=None, mapas=None):
    if not re.fullmatch(r'R[0-9]{3,6}', identifier):
        raise ValueError('Usar ID de R001 a R999999, com pelo menos tres digitos.')
    if not question.strip():
        raise ValueError('Pergunta vazia; nao iniciar apuracao.')
    if tipo not in ('piloto', 'principal'):
        raise ValueError('Tipo de rodada desconhecido.')
    if caso is None:
        conferir_projeto(root)
    else:
        from comum import conferir_prompts
        conferir_prompts(root)
    if caso is None:
        config, manifest_path, manifest = carregar_corpus(root)
    else:
        from comum import dentro, ler_json
        if not isinstance(caso, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', caso):
            raise ValueError('Identificador de caso invalido.')
        config = ler_json(root / 'configuracao.json')
        config = {**config, 'caso_ativo': caso, 'manifesto_ativo': f'casos/{caso}/manifesto.json'}
        manifest_path = dentro(root, config['manifesto_ativo'])
        manifest = ler_json(manifest_path)
        if manifest.get('caso_id') != caso or not manifest.get('documentos'):
            raise ValueError('Manifesto vazio ou de outro caso.')
        import limites
        if len(manifest['documentos']) > limites.documentos_por_apuracao(root, caso)['limite']:
            raise ValueError('Corpus excede o limite configurado.')
    usar_indice = config.get('indice_sqlite', False) if indice is None else indice
    protocol = manifest.get('protocolo', {})
    if tipo == 'principal' and not (protocol.get('piloto_estabilizado') and protocol.get('teste_principal_autorizado')):
        raise ValueError('Teste principal exige piloto estabilizado e autorizacao registrada na configuracao.')
    case_id = manifest['caso_id']
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', case_id):
        raise ValueError('Identificador de caso invalido.')
    parent = root / 'execucoes' / case_id
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / identifier
    with preparar_pasta_rodada(destination) as work:
        inputs = work / 'entradas'
        inputs.mkdir(parents=True)
        paths = list(arquivos_do_corpus(root, manifest))
        paths += list(arquivos_do_cadastro(root, manifest))
        # Web captures exist only in cases created in the "documentos + web" mode.
        web = list(arquivos_web(root, manifest))
        paths += web
        paths += [(str(manifest_path.relative_to(root)), manifest_path)]
        paths += [('AGENTS.md', root / 'AGENTS.md'), ('configuracao.json', root / 'configuracao.json')]
        if (root / 'README.md').is_file():
            paths += [('README.md', root / 'README.md')]
        paths += [(f'prompts/{p.name}', p) for p in sorted((root / 'prompts').glob('*.md'))]
        paths += [('prompts/manifesto_prompts.json', root / 'prompts' / 'manifesto_prompts.json')]
        frozen = []
        for relative, source in paths:
            target = inputs / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if sha256(target) != sha256(source):
                raise ValueError(f'Falha na copia do snapshot: {relative}')
            frozen.append({'arquivo': f'entradas/{relative}', 'sha256': sha256(target)})
        if caso is not None:
            # Explicit UI selection is frozen without changing the global active case.
            escrever_json(inputs / 'configuracao.json', config)
            next(x for x in frozen if x['arquivo'] == 'entradas/configuracao.json')['sha256'] = sha256(inputs / 'configuracao.json')
        manifesto_rel = manifest_path.relative_to(root).as_posix()
        preparar_entradas(root, case_id, work, frozen, manifesto_rel)  # P56 and the receipt, before the map and index
        from comum import ler_json as _ler
        manifest = _ler(inputs / manifesto_rel)
        if mapa_paginas._pdfs(manifest):
            # R14 and R7: the page map, frozen with the inputs (a follow-up round copies it with them).
            frozen.append(mapa_paginas.montar(work, manifest, frozen, root, case_id, mapear or mapear_paginas, mapas))
        (work / '00_pergunta_original.md').write_text(question, encoding='utf-8')
        frozen.append({'arquivo':'00_pergunta_original.md', 'sha256':sha256(work / '00_pergunta_original.md')})
        (work / 'saidas').mkdir()
        record = {
            'caso_id':case_id, 'rodada': identifier, 'tipo': tipo, 'estado': 'entradas_congeladas_sem_geracao',
            'criada_em_utc': datetime.now(timezone.utc).isoformat(),
            'corpus_id': manifest['corpus_id'], 'versao_prompts': VERSAO_PROMPTS,
            'modelo_informado': modelo, 'modelo_observado_pelo_agente': None,
            'ferramentas_usadas': [], 'web_usada': False,  # live navigation; frozen captures are counted below
            'modo_fontes': modo_do_caso(manifest)['modo'],
            'dominio_permitido': modo_do_caso(manifest).get('dominio_permitido'),  # the first site (old readers)
            'sites': [s['dominio'] for s in modo_do_caso(manifest).get('sites', [])], 'versao_dos_sites': modo_do_caso(manifest).get('versao_dos_sites'),
            'capturas_web_congeladas': len(manifest.get('capturas_web', [])),
            'conferencia_humana': 'nao_realizada',
            'etapas_concluidas': [], 'contaminacao_conhecida': None,
            'observacao': 'Snapshot de arquivos; nao captura automaticamente a conversa nem comprova inferencia.',
        }
        escrever_json(work / 'snapshot.json', frozen)
        escrever_json(work / 'registro.json', record)
        if usar_indice:
            from indice_sqlite import construir_snapshot
            construir_snapshot(work, case_id, identifier)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id', required=True)
    parser.add_argument('--pergunta-arquivo', required=True)
    parser.add_argument('--tipo', choices=['piloto', 'principal'], default='piloto')
    parser.add_argument('--modelo', default=None, help='Nome efetivamente exibido/informado; opcional.')
    parser.add_argument('--sem-indice', action='store_true', help='Congelar sem SQLite; registrar motivo no inventario.')
    args = parser.parse_args()
    question = Path(args.pergunta_arquivo).read_text(encoding='utf-8-sig')
    run = criar_rodada(ROOT, args.id, question, tipo=args.tipo, modelo=args.modelo,
                       indice=False if args.sem_indice else None)
    print(run)
    mapa = mapa_paginas.ler(run)
    if mapa and mapa.get('aviso_extrator'):
        print(f"Aviso: {mapa['aviso_extrator']}")
    for documento in (mapa or {}).get('documentos', []):
        if documento['mapa_paginas'] != 'mapeado':
            print(f"Aviso: {documento['documento_id']} sem mapa de páginas: {documento['motivo_mapa']}")


if __name__ == '__main__':
    main()
