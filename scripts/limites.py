"""Server-side limits: tokens per question, per day for the whole installation and per day for each
organization (the newsroom, in the modes with accounts), and draft sizes.

Token values come from configuracao.json "limites" (null disables one limit). The daily
counter lives in ajustes/uso_diario.json (gitignored, Docker volume) and only
keeps the current UTC day: the installation's total and each organization's. Draft sizes (scripts/rascunhos.py) are fixed here: a note of the
Caderno accepts 200 000 characters, so one draft holds it with room to spare.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import threading

from cadastrar_documentos import _atomico
from comum import ler_json, trava_arquivo

log = logging.getLogger('vlado.limites')

# tokens_por_dia is the installation's total; tokens_por_dia_por_organizacao, each newsroom's (null: none
# of its own, only the total). Its value for a pilot with several newsrooms is the operator's to set.
PADROES = {'tokens_por_consulta': 3_000_000, 'tokens_por_dia': 30_000_000, 'tokens_por_dia_por_organizacao': None,
           # Documentos por apuração (PROD-05): o padrão da instalação e, redação por redação, o que o operador ajusta ({"<id da redação>": n}). O dono da
           # redação não aumenta o próprio limite: o ajuste é do operador, em configuracao.json.
           'documentos_por_apuracao': 200, 'documentos_por_apuracao_por_organizacao': {},
           # Travas da conversa, camada b (item 13): o ritmo por conta (perguntas aceitas na janela) e o teto de
           # complementos por conversa. O operador ajusta em configuracao.json ("limites").
           'perguntas_por_janela': 6, 'janela_de_perguntas_segundos': 300, 'complementos_por_conversa': 40}
PADRAO_DE_DOCUMENTOS = 200
# Bytes of the canonical JSON of a draft's fields, per draft and summed over every open draft of a case.
RASCUNHOS = {'bytes_por_rascunho': 1024 * 1024, 'bytes_rascunhos_por_caso': 16 * 1024 * 1024,
             'rascunhos_por_caso': 200,
             # A guest (convidado) keeps few drafts, so one guest cannot fill the case's limit for everyone.
             'rascunhos_por_convidado': 10,
             # Files (open drafts + discard marks) per account and case; past it, the oldest marks are deleted.
             'arquivos_por_convidado': 20, 'arquivos_por_conta': 200}
_TRAVA = threading.Lock()


def hoje() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%d')


def ler(root: Path) -> dict:
    try:
        config = ler_json(Path(root) / 'configuracao.json')
    except (OSError, ValueError) as exc:
        raise ValueError('configuracao.json ilegível; não foi possível ler os limites.') from exc
    valores = config.get('limites', {}) if isinstance(config, dict) else None
    if not isinstance(valores, dict) or set(valores) - set(PADROES):
        raise ValueError('"limites" em configuracao.json aceita só ' + ', '.join(PADROES) + '.')
    resultado = {**PADROES, **valores}
    for chave, valor in resultado.items():
        if chave == 'documentos_por_apuracao_por_organizacao':
            if (not isinstance(valor, dict) or not all(isinstance(o, str) and o and type(n) is int and n >= 1 for o, n in valor.items())):
                raise ValueError('limites.documentos_por_apuracao_por_organizacao deve ser um objeto {"id da redação": inteiro positivo}.')
        elif chave == 'documentos_por_apuracao' and (type(valor) is not int or valor < 1):  # sem null: não há "sem limite" de documentos, só o padrão
            raise ValueError('limites.documentos_por_apuracao deve ser um inteiro positivo.')
        elif valor is not None and (type(valor) is not int or valor < 1):
            raise ValueError(f'limites.{chave} deve ser um inteiro positivo ou null.')
    return resultado


def documentos_por_apuracao(root: Path, caso=None) -> dict:
    """O limite de documentos de uma apuração e de onde ele vem: ``{limite, de_onde}``. É a **função única**: o cadastro, a análise e a criação do caso a
    usam, e o inventário a devolve. Vale, nesta ordem, o que o operador ajustou para a redação dona da apuração (``de_onde: "organizacao"``), o
    ``documentos_por_apuracao`` de ``limites`` em configuracao.json (``"instalacao"``), o ``maximo_documentos_inicial`` antigo, se o arquivo ainda o tem
    (``"instalacao"``), e o padrão de 200 (``"padrao"``). Sem ``caso`` (a criação de um caso novo), só vale o da instalação."""
    config = ler_json(Path(root) / 'configuracao.json')
    explicitos = config.get('limites') if isinstance(config.get('limites'), dict) else {}
    valores = ler(root)
    if caso:
        try:
            import acesso  # adiado: o módulo de contas importa este
            # Só consulta se o banco de contas existe: abrir um banco que não existe o cria, e uma leitura pura não grava nada.
            posse = acesso.posse(Path(root), caso) if acesso.caminho_bd(Path(root)).is_file() else None  # o caminho que o módulo usa (VLADO_ACESSO)
        except (ImportError, OSError, ValueError, sqlite3.Error):  # sem o banco de contas (modo local) não há redação: vale o da instalação
            posse = None
        organizacao = (posse or {}).get('organizacao')
        if organizacao and organizacao in valores['documentos_por_apuracao_por_organizacao']:
            return {'limite': valores['documentos_por_apuracao_por_organizacao'][organizacao], 'de_onde': 'organizacao'}
    if 'documentos_por_apuracao' in explicitos:
        return {'limite': valores['documentos_por_apuracao'], 'de_onde': 'instalacao'}
    antigo = config.get('maximo_documentos_inicial')
    if type(antigo) is int and antigo >= 1:
        return {'limite': antigo, 'de_onde': 'instalacao'}
    return {'limite': PADRAO_DE_DOCUMENTOS, 'de_onde': 'padrao'}


def _origem_do_limite(limite: dict) -> str:
    return {'organizacao': 'definido para a sua redação', 'instalacao': 'definido nesta instalação', 'padrao': 'o padrão da instalação'}[limite['de_onde']]


def recusa_de_documentos(limite: dict, usados: int, novos: int) -> str:
    """A mensagem de um lote que passa do limite, com a conta: quantos a apuração tem, quantos o lote traz, quantas vagas faltam e quem ajusta."""
    falta = usados + novos - limite['limite']
    origem = _origem_do_limite(limite)
    return (f'Lote não cadastrado: a apuração tem {usados} de {limite["limite"]} documentos ({origem}); este lote traz {novos} novo(s) e faltam '
            f'{falta} vaga(s). Nenhum arquivo deste lote foi confirmado. Divida o lote ou peça ao operador para ampliar o limite.')


def _arquivo(root: Path) -> Path:
    return Path(root) / 'ajustes' / 'uso_diario.json'


def _contagem(valor) -> int:
    return valor if type(valor) is int and valor >= 0 else 0


def _hoje(root: Path, avisar: bool = False) -> dict:
    """Today's counter: {'tokens': installation total, 'organizacoes': {organization: tokens}}. ``avisar``: only inside the sum,
    under the lock, where an unreadable counter really restarts from zero; a reader without the lock may catch the file in the
    middle of a rename on Windows and the next sum reads it whole (R1 of the Coruja on eef3d86: 484 false warnings under load)."""
    arquivo = _arquivo(root)
    vazio = {'tokens': 0, 'organizacoes': {}}
    if not arquivo.is_file():
        return vazio
    try:
        dados = ler_json(arquivo, 'utf-8')  # read again while another write replaces it (Windows)
    except (OSError, ValueError) as exc:
        dados, defeito = None, exc
    else:
        defeito = None if isinstance(dados, dict) else 'não é um objeto'
    if defeito is not None:  # a damaged counter must not block the installation; it restarts from zero, and says so
        if avisar:
            log.warning('Contador de uso diário ilegível (%s): o dia recomeça do zero na próxima soma.', defeito)
        return vazio
    if dados.get('dia') != hoje():
        return vazio
    organizacoes = dados.get('organizacoes')
    organizacoes = {k: _contagem(v) for k, v in organizacoes.items() if isinstance(k, str) and k} \
        if isinstance(organizacoes, dict) else {}
    return {'tokens': _contagem(dados.get('tokens', 0)), 'organizacoes': organizacoes}


def _total(root: Path) -> int:
    return _hoje(root)['tokens']


def dia_da_organizacao(root: Path, organizacao: str) -> int:
    """Tokens one organization (a newsroom, in the modes with accounts) spent today."""
    return _hoje(root)['organizacoes'].get(organizacao, 0)


def somar_dia(root: Path, tokens: int, organizacao: str | None = None, *, instalacao: bool = True) -> int:
    """Add to today's installation total and, with ``organizacao``, to that organization's; returns the total.

    ``instalacao=False``: a call paid with the newsroom's own key (P40): it counts in its newsroom's day, not in the
    installation's total, which the service pays."""
    with _TRAVA, trava_arquivo(_arquivo(root)):
        atual, somar = _hoje(root, avisar=True), max(0, int(tokens))
        if instalacao:
            atual['tokens'] += somar
        if isinstance(organizacao, str) and organizacao:
            atual['organizacoes'][organizacao] = atual['organizacoes'].get(organizacao, 0) + somar
        arquivo = _arquivo(root)
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        _atomico(arquivo, (json.dumps({'dia': hoje(), **atual}, sort_keys=True) + '\n').encode('utf-8'))
        return atual['tokens']


# No number in either (accounts contract, 4.5): the installation's adds up every newsroom, and a newsroom's
# usage and ceiling go only to its owner, which these checks cannot tell yet (P1 brings that signal).
DIA_INSTALACAO = 'Limite diário de uso da instalação atingido. Novas perguntas voltam amanhã (UTC).'
DIA_REDACAO = 'Limite diário de uso da redação atingido. Novas perguntas voltam amanhã (UTC).'


def conferir_dia(root: Path, organizacao: str | None = None, *, instalacao: bool = True) -> None:
    """Before a question: the organization's daily total (when it has a limit), then the installation's.
    The newsroom first, so one at its own limit learns nothing of the others. ``instalacao=False``: the newsroom's
    own key pays (P40): only its own day holds."""
    valores = ler(root)
    atual = _hoje(root)
    limite = valores['tokens_por_dia_por_organizacao']
    if limite is not None and organizacao and atual['organizacoes'].get(organizacao, 0) >= limite:
        raise ValueError(DIA_REDACAO)
    if instalacao and valores['tokens_por_dia'] is not None and atual['tokens'] >= valores['tokens_por_dia']:
        raise ValueError(DIA_INSTALACAO)


def conferir_tamanho(tamanho: int, limite: int, rotulo: str) -> None:
    """Refuse a stored item over its byte limit; the message carries the limit in KB."""
    if tamanho > limite:
        raise ValueError(f'{rotulo} (limite de {limite // 1024} KB). Reduza o texto ou divida-o em partes.')
