"""Conferência do OCR por trecho citado (dossiê de verificação, R-DOS-6).

Uma página lida por OCR pode ter erro de reconhecimento. Quando uma afirmação se apoia num trecho que veio de página por OCR, o dossiê diz se
uma pessoa conferiu o trecho no original ("conferido no original por <pessoa> em <data>") ou "OCR não conferido". A conferência de hoje é por
documento (``conferencia_humana`` do manifesto); aqui ela é **por trecho**: cada registro liga um documento, uma página e um trecho (pelo hash
do texto) a quem o conferiu e quando. Registro à parte, com histórico imutável das coleções: o manifesto congelado não é reescrito.

Quem registra: com conta da Mesa, o nome e a hora saem do servidor, nunca do formulário; no modo local (sem contas, o padrão da Mesa no Windows),
vale o **autor declarado** (obrigatório, até 120 caracteres), gravado como autor declarado e não como conta (``origem_autoria``). Sem modelo e sem rede.
"""
from __future__ import annotations

import re

import caderno
import evidencias as ev

PADROES = {'documento_id': None, 'documento_sha256': None, 'pagina_pdf': None, 'trecho_sha256': None, 'trecho': None,
           'origem_da_pagina': None, 'ocr_motor': None, 'observacao': None}
ORIGENS = ('ocr', 'texto_nativo', 'desconhecida')
LIMITE_TRECHO = 2000


def chave_do_trecho(trecho: str) -> str:
    """O hash do trecho com os espaços normalizados: o mesmo que o dossiê calcula a partir do trecho da evidência."""
    return caderno._hash(['trecho_ocr', ' '.join(str(trecho).split())])


def _documento(root, case, documento_id, sha) -> dict:
    """O documento do manifesto (com o que ele diz do PDF), conferido contra o hash. Só PDF tem página."""
    origem, _ = caderno.contexto(root, case)
    doc = next((d for d in origem['manifesto']['documentos'] if d['id'] == documento_id and d['sha256'] == sha), None)
    if doc is None:
        raise ValueError('Documento ou hash fora do inventário desta apuração.')
    return doc


def _origem_da_pagina(doc: dict, pagina: int) -> tuple[str, dict | None]:
    extracao = doc.get('extracao_pdf') or {}
    origem = (extracao.get('paginas_origem') or {}).get(str(pagina))
    return (origem if origem in ('ocr', 'texto_nativo') else 'desconhecida'), (extracao.get('ocr_motor') if origem == 'ocr' else None)


def _regras(state):
    """Regras puras, reaplicadas pelo Core na leitura de cada evento do histórico."""
    if not isinstance(state['documento_id'], str) or not state['documento_id'] or not re.fullmatch(ev.HASH, str(state['documento_sha256'])):
        raise ValueError('Documento da conferência inválido.')
    if type(state['pagina_pdf']) is not int or state['pagina_pdf'] < 1:
        raise ValueError('Página da conferência inválida.')
    ev.texto(state['trecho'], 'Trecho', LIMITE_TRECHO)
    if state['trecho_sha256'] != chave_do_trecho(state['trecho']) or state['origem_da_pagina'] not in ORIGENS:
        raise ValueError('Trecho da conferência não confere com o hash guardado.')
    if state['observacao'] is not None:
        ev.texto(state['observacao'], 'Observação', 500)


def _normalizar(root, case, data, atual, identificador):
    if atual is not None:
        raise ValueError('A conferência de um trecho não se corrige: o histórico dela é a prova. Registre a conferência de outro trecho.')
    if set(data) - set(PADROES) | ({'documento_id', 'documento_sha256', 'pagina_pdf', 'trecho'} - set(data)):
        raise ValueError('Campos inválidos na conferência do OCR.')
    pagina = data['pagina_pdf']
    if type(pagina) is not int or pagina < 1:
        raise ValueError('Página: informe o número da página do PDF.')
    doc = _documento(root, case, data['documento_id'], data['documento_sha256'])
    total = doc.get('paginas_pdf')
    if not isinstance(total, int) or total < 1:
        raise ValueError('Só se confere o OCR de página de um PDF.')
    if pagina > total:
        raise ValueError(f'O documento tem {total} páginas.')
    trecho = ev.texto(data['trecho'], 'Trecho', LIMITE_TRECHO)
    chave = chave_do_trecho(trecho)
    if any(i['estado']['documento_id'] == doc['id'] and i['estado']['pagina_pdf'] == pagina and i['estado']['trecho_sha256'] == chave
           for i in COLECAO.listar(root, case) if not i['divergente']):
        raise ValueError('Este trecho já foi conferido no original.')
    origem, motor = _origem_da_pagina(doc, pagina)
    observacao = data.get('observacao')
    state = {'documento_id': doc['id'], 'documento_sha256': doc['sha256'], 'pagina_pdf': pagina, 'trecho_sha256': chave, 'trecho': trecho,
             'origem_da_pagina': origem, 'ocr_motor': motor, 'observacao': ev.texto(observacao, 'Observação', 500) if observacao else None}
    _regras(state)
    return state


COLECAO = ev.Colecao('conferencias_ocr', 'V', PADROES, _normalizar, _regras, 'conferências de OCR')


def _visao(record):
    estado, primeiro = record['estado'], record['historico'][0]
    return {'id': record['id'], 'sha256': record['sha256'], 'documento_id': estado['documento_id'], 'pagina_pdf': estado['pagina_pdf'],
            'trecho': estado['trecho'], 'trecho_sha256': estado['trecho_sha256'], 'origem_da_pagina': estado['origem_da_pagina'],
            'ocr_motor': estado['ocr_motor'], 'observacao': estado['observacao'], 'conferido_por': primeiro['autor'],
            'origem_autoria': primeiro['origem_autoria'], 'conferido_em_utc': primeiro['em_utc']}


def situacao_do_trecho(root, case, documento_id, pagina, trecho) -> dict | None:
    """A conferência do trecho (``None`` se ninguém o conferiu), para o dossiê: "conferido no original por <pessoa> em <data>"."""
    chave = chave_do_trecho(trecho)
    for item in COLECAO.listar(root, case):
        if (not item['divergente'] and item['estado']['documento_id'] == documento_id and item['estado']['pagina_pdf'] == pagina
                and item['estado']['trecho_sha256'] == chave):
            return _visao(item)
    return None


def listar(root, case):
    """Todas as conferências da apuração e, por documento em PDF, quantas páginas foram lidas por OCR e quantos trechos foram conferidos."""
    conferencias, broken = [], []
    for item in COLECAO.listar(root, case):
        if item['divergente']:
            broken.append({'id': item['id'], 'erro': item['erro']})
        else:
            conferencias.append(_visao(item))
    conferencias.sort(key=lambda c: (c['documento_id'], c['pagina_pdf'], c['conferido_em_utc']))
    origem, _ = caderno.contexto(root, case)
    documentos = []
    for doc in origem['manifesto']['documentos']:
        extracao = doc.get('extracao_pdf') or {}
        if not isinstance(doc.get('paginas_pdf'), int):
            continue
        ocr = sorted(int(n) for n, o in (extracao.get('paginas_origem') or {}).items() if o == 'ocr' and str(n).isdigit())
        documentos.append({'documento_id': doc['id'], 'sha256': doc['sha256'], 'paginas': doc['paginas_pdf'], 'paginas_ocr': ocr,
                           'trechos_conferidos': sum(1 for c in conferencias if c['documento_id'] == doc['id'])})
    return {'caso': case, 'conferencias': conferencias, 'total': len(conferencias), 'documentos': documentos, 'divergentes': broken}


def detalhe(root, case, identificador):
    return _visao(COLECAO.detalhe(root, case, identificador))


def conferir(root, data, conta=None):
    """``{caso, requisicao_id, autor?, documento_id, documento_sha256, pagina_pdf, trecho, observacao?}``: "conferi este trecho no original".
    Com conta da Mesa, o nome é o da conta; no modo local, ``autor`` é obrigatório (até 120 caracteres) e fica como autor declarado. A hora é a do
    servidor nos dois casos."""
    if not isinstance(data, dict) or set(data) - {'caso', 'requisicao_id', 'autor', 'documento_id', 'documento_sha256', 'pagina_pdf', 'trecho',
                                                   'observacao'}:
        raise ValueError('Campos inválidos na conferência do OCR.')
    caderno.autoria(conta, data.get('autor'), 'Autor da conferência')  # modo local: o autor declarado é obrigatório; com conta, vale o nome dela
    return COLECAO.salvar(root, data, 'criar', conta)
