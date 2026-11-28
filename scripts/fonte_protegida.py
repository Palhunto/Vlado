"""O nome público de um documento de fonte protegida (dossiê, P56).

O nome com que um arquivo chegou ao Vlado (``nome_recebido`` e o nome do arquivo na pasta de originais) pode levar à fonte. Quando a pessoa marca um
documento como **fonte protegida** (``origens``), esse nome não aparece para ninguém, em nenhum papel, nem para a equipe que cadastrou, e nunca vai
ao provedor de IA: onde se mostra o documento, mostra-se «Documento de fonte protegida D001». O nome fica só no manifesto congelado, que não muda.

Este módulo é a regra única: ``protegidos`` diz quais documentos de uma apuração são protegidos; ``nome_publico`` dá o nome a mostrar de um documento;
``ocultar`` varre uma resposta ou um texto montado para o modelo e troca, em todo texto, o nome recebido e o nome do arquivo pelo nome público (as
respostas do servidor passam por ela, nas leituras de todo papel); ``ocultar_campos_de_nome`` troca só os campos de nome de quem tem ``documento_id``
protegido (o que vai ao modelo, onde os caminhos que o corpus congelado confere não podem mudar). Sem modelo e sem rede.
"""
from __future__ import annotations

from pathlib import PurePosixPath

from comum import ler_json

ROTULO = 'Documento de fonte protegida {}'
CAMPOS_DE_NOME = ('nome_documento', 'nome_recebido', 'nome')


def rotulo(documento_id) -> str:
    return ROTULO.format(documento_id)


def divergencias(root, case) -> dict:
    """Os registros de origem **divergentes** (histórico que não fecha, arquivo adulterado) ou ilegíveis da apuração, e o que a proteção faz com eles:
    ``{registros: [{id, erro, documento_id}], documentos: {ids}, todos: bool}``. A proteção **falha fechada**: o documento cujo registro de origem se perdeu não
    deixa de ser protegido por isso. O documento vem do próprio registro, lido sem validar a cadeia; se nem isso se lê (ou a listagem inteira falha),
    não se sabe de qual documento era, e ``todos`` vale: todo documento da apuração é tratado como protegido até alguém conferir."""
    try:
        import origens  # adiado: origens importa o caderno, que usa este módulo
        itens = origens.COLECAO.listar(root, case)
        pasta = origens.COLECAO.pasta(root, case)
    except (ValueError, OSError, KeyError, TypeError):
        return {'registros': [], 'documentos': set(), 'todos': True}
    registros, documentos, todos = [], set(), False
    for item in itens:
        if not item.get('divergente'):
            continue
        achado = None
        try:
            for arquivo in sorted((pasta / item['id']).glob('*.json')):
                try:
                    estado = (ler_json(arquivo) or {}).get('estado') or {}
                except (OSError, ValueError, AttributeError):
                    continue
                if isinstance(estado.get('documento_id'), str) and estado['documento_id']:
                    achado = estado['documento_id']
                    break
        except OSError:
            achado = None
        registros.append({'id': item['id'], 'erro': item.get('erro'), 'documento_id': achado})
        if achado:
            documentos.add(achado)
        else:
            todos = True
    return {'registros': registros, 'documentos': documentos, 'todos': todos}


def protegidos(root, case) -> frozenset:
    """Os documentos da apuração tratados como fonte protegida: os marcados (registro de origem legível) e, **falhando fechado**, os de registro divergente
    ou ilegível (ou todos, se não se sabe de qual documento era: ``divergencias``). Vazio se a apuração não tem origem registrada."""
    try:
        import origens  # adiado: origens importa o caderno, que usa este módulo
        ids = {i for i, o in origens.por_documento(root, case).items() if o['tipo'] == 'fonte_protegida'}
    except (ValueError, OSError, KeyError, TypeError):
        ids = set()
    d = divergencias(root, case)
    ids |= d['documentos']
    if d['todos']:
        try:
            import caderno
            origem, _ = caderno.contexto(root, case)
            ids |= {doc['id'] for doc in origem['manifesto']['documentos'] if isinstance(doc.get('id'), str)}
        except (ValueError, OSError, KeyError, TypeError):
            pass
    return frozenset(ids)


def nome_publico(root, case, documento_id, nome=None, *, protegidos_do_caso=None) -> str | None:
    """O nome a mostrar do documento: «Documento de fonte protegida D001» se ele é protegido, senão ``nome`` como veio. ``protegidos_do_caso``: o
    conjunto já lido (para quem mostra muitos documentos de uma vez)."""
    conjunto = protegidos(root, case) if protegidos_do_caso is None else protegidos_do_caso
    return rotulo(documento_id) if documento_id in conjunto else nome


def _pares(root, case, ids) -> list[tuple[str, str]]:
    """Cada texto que identifica um documento protegido (o nome do arquivo na pasta de originais e o nome recebido) e o que o substitui, do maior ao
    menor, para que o nome do arquivo (que contém o nome recebido) seja trocado antes."""
    try:
        import caderno
        origem, _ = caderno.contexto(root, case)
        documentos = origem['manifesto']['documentos']
    except (ValueError, OSError, KeyError, TypeError):
        return []
    pares = []
    for doc in documentos:
        if doc.get('id') not in ids:
            continue
        arquivo = PurePosixPath(str(doc.get('arquivo') or '')).name
        if arquivo:
            pares.append((arquivo, doc['id']))
        nome = doc.get('nome_recebido')
        if isinstance(nome, str) and nome:
            pares.append((nome, rotulo(doc['id'])))
    return sorted(set(pares), key=lambda p: -len(p[0]))


def _trocar(valor, pares):
    if isinstance(valor, str):
        for velho, novo in pares:
            if velho in valor:
                valor = valor.replace(velho, novo)
        return valor
    if isinstance(valor, dict):
        return {k: _trocar(v, pares) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_trocar(v, pares) for v in valor]
    if isinstance(valor, tuple):
        return tuple(_trocar(v, pares) for v in valor)
    return valor


def ocultar(root, case, valor):
    """``valor`` (resposta, texto, estrutura) sem o nome recebido nem o nome do arquivo de nenhum documento protegido da apuração ``case``. O que não
    tem apuração, ou não tem documento protegido, volta como está (e sem custo: só lê a lista de origens)."""
    if not isinstance(case, str) or not case:
        return valor
    ids = protegidos(root, case)
    if not ids:
        return valor
    return _trocar(valor, _pares(root, case, ids))


def ocultar_campos_de_nome(root, case, valor):
    """Troca, em toda estrutura que tenha ``documento_id`` protegido, os campos de nome (``nome_documento``, ``nome_recebido``, ``nome``) pelo nome
    público. Serve ao que vai ao modelo: os caminhos de arquivo, que o corpus congelado confere, não mudam."""
    ids = protegidos(root, case) if isinstance(case, str) and case else frozenset()
    if not ids:
        return valor

    def varrer(v):
        if isinstance(v, dict):
            identificador = v.get('documento_id') or v.get('id')
            saida = {k: varrer(x) for k, x in v.items()}
            if identificador in ids:
                for campo in CAMPOS_DE_NOME:
                    if campo in saida and saida[campo] is not None:
                        saida[campo] = rotulo(identificador)
            return saida
        if isinstance(v, list):
            return [varrer(x) for x in v]
        return v
    return varrer(valor)
