"""A leitura das travas da conversa para o dono da redação (item 13, T5; componentes.md, #travas-conversa).

``travas-contagem`` {mes: "atual" | "anterior"}: a contagem por pessoa e motivo, só da própria redação, sem o texto das
perguntas, sem apuração, sem rodada e sem hora. O portão (``autorizacao.conferir``) já passou: só o dono chega aqui.
"""
from __future__ import annotations

import travas_conversa

OPERACOES = ('travas-contagem',)


def executar(root, principal, operation, data) -> dict:
    if operation not in OPERACOES or not isinstance(data, dict) or set(data) - {'mes'}:
        raise ValueError('Campos inválidos na contagem das travas.')
    redacao = (principal.get('organizacao') or {}).get('id')
    return travas_conversa.contagem(root, redacao, data.get('mes', 'atual'))
