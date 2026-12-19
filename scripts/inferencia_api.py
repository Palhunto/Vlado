"""API inference adapter with the same contract the conversation backend expects.

The backend (`Conversas`) speaks a small JSON-RPC-like protocol: `call()` for
requests, notifications through a callback, and server requests (tool calls)
answered with `send()`. This module implements that contract on top of a
provider API (Anthropic or OpenAI). Keys are read from the server environment
only and never written to configuration, events, logs or history files.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import queue
import re
import threading
import time
import uuid

import comum
from comum import CORRENTE, ler_json
from cadastrar_documentos import _atomico
import segredos

log = logging.getLogger(__name__)

MODELOS_PADRAO = {'anthropic': 'claude-sonnet-5-5', 'openai': 'gpt-6.1-sol'}
CHAVES = {'anthropic': 'ANTHROPIC_API_KEY', 'openai': 'OPENAI_API_KEY'}
# The output ceiling of one call, the thinking of the answer included (max_tokens_saida in configuracao.json is the same value).
# At 16 thousand a stage of the Claude Haiku 5.5 with adaptive thinking was cut in the owner's test (C1, 18/12/2026). The
# provider bills the tokens written, never the ceiling: a higher one costs nothing to the question that does not need it, and
# no ceiling, estimate, quota or token limit of the Mesa counts it (it only bounds what one call may write).
MAX_TOKENS_PADRAO = 64000
# The most each model writes in one answer: 128 thousand on the Claude 5.x models of precos_modelos.json (claude-api skill,
# models table, read 18/12/2026) and on gpt-6.1-sol (OpenAI's page of the model, read 18/12/2026: "128,000 max output
# tokens"). Only a model of the table, which takes the default, gets the repetition of ServidorAPI._laco.
SAIDA_MAXIMA = {modelo: 128000 for modelo in ('claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-opus-5-5', 'claude-fable-5-2',
                                               'claude-sonnet-5', 'claude-opus-5', 'gpt-6.1-sol')}
ESPERA_REPETICAO = 0.5  # seconds the repetition waits for the interruption of a ceiling reached by the cut call's usage
# The repetition is only for a ceiling below the default: an installation that kept 16000 in its configuracao.json (the
# Windows installer does not rewrite the user's file). A cut at the default or above is not repeated (R1 and R2 of the
# Coruja on 7c71101e): writing 64 thousand tokens outlasts the 5 minutes of the prompt cache, so the repetition would pay the
# whole input again, and the stage's turn has 30 minutes in all (codex_apuracao.PRAZO_ETAPA_TOTAL) for the cut call and the
# repetition together, besides 10 minutes without activity (PRAZO_ETAPA).
# What the person reads of an answer cut at the output ceiling (both providers). How to raise the ceiling goes to the log only.
RESPOSTA_CORTADA = 'A resposta da IA nesta etapa ficou mais longa do que o limite de tamanho e foi cortada antes do fim.'
MAX_PASSOS = 60
ESPERA_FERRAMENTA = 300
ESPERA_ENCERRAMENTO = 15
PRAZO_FECHAR = 5.0  # seconds close() waits, in all, for the turns still running (they write the history at their end)
MAX_IMAGENS_CONTEXTO = 3
# Front 3, (a'): with the window of context on (janela_por_etapa), the images of a turn stay where they are up to this many,
# so no earlier message is edited while the turn runs (the provider's cache and the replayed reasoning stay valid); past it,
# the oldest leave at once, down to MAX_IMAGENS_CONTEXTO: one edit for several images. The end of a turn takes them all, as
# before (_executar).
MAX_IMAGENS_JANELA = 6
# Front 3, «buscar enxuto»: the accepted range of trecho_da_busca, the characters of each search result's passage sent to
# the model (codex_apuracao.trecho_curto).
TRECHO_DA_BUSCA_MINIMO, TRECHO_DA_BUSCA_MAXIMO = 100, 2000
# Leva 2, (h): the pruning of old results inside the windows of the busca and of the review (poda_por_etapa, only with the
# window). The accepted ranges: the trigger, in tokens of the prompt about to go; the last calls whose results stay whole.
PODA_GATILHO_MINIMO, PODA_GATILHO_MAXIMO = 10_000, 1_000_000
PODA_MANTER_MAXIMO = 20
# The pruning's ceiling (the Maestro's decision of 19/12/2026): when, after the usual pruning, the prompt about to go still
# passes this many tokens (or the trigger, when higher), every result the model has already seen leaves too, so that a burst
# of results (several searches in one answer) does not take the calls that follow into the provider's higher price (the
# faixa_alta of precos_modelos.json: above 100 mil tokens of prompt for Claude Haiku 5.5). Only in the turn that asks for it
# (teto_da_poda in turn/start: the search's, codex_apuracao.ETAPAS_COM_TETO_DA_PODA), and all of them at once. The Agulha on
# 6d7840be: taking them oldest first «until it fits» cut a burst in half and the half that stayed was written to the cache
# again (B1); in the review, a protected reading taken before the guardar brought the reopen refusal and the same reading
# again (B2). The Maestro's decision: the search only, all at once (_podar_resultados).
TETO_DA_PODA = 90_000
LIMITE_TOCO = 500  # characters of the line that takes a pruned result's place (codex_apuracao.toco_do_resultado)
LIMITE_FONTE = 200  # characters of the source a result read (``fonte``) and of each one a refusal asks to keep
LIMITE_FONTES = 1000  # sources one refusal asks to keep (``manter_fontes``: codex_apuracao._pede_as_fontes)
PODA_SEM_JANELA = 'poda_por_etapa exige janela_por_etapa true (a poda só vale dentro das janelas da busca e da revisão).'
# (3) of the Tranca on bfe01d82: the notice of the calls whose results the pruning took out of the window (``callIds``), sent
# before the provider's next call. The backend stops counting a reading only they had as reopened in the stage (codex_apuracao).
EVENTO_DA_PODA = 'item/pruned'
# N1 of the Tranca on b7e67331: the turn stops when the backend fails to take that notice (fail-closed), with the code 'poda',
# which the conversation resumes from (codex_apuracao.CAUSAS_ERRO).
PODA_SEM_AVISO = ('A conta das leituras da etapa não recebeu a poda do contexto; a etapa parou para não aceitar uma fonte que '
                  'o modelo já não vê.')
# G1 (the Maestro's decision on the leva 2's paid test, 19/12/2026): what takes the place of the arguments of a refused
# guardar, all but the most recent one, when the window of the busca or of the review is pruned. Each refused delivery
# carried the stage's whole text again, and no pruning touched it: in a review refused several times the old drafts were
# the largest part of the prompt. The provider needs the call's arguments as an object; the refusal's reason stays in the
# call's result, and the most recent draft, the one the model corrects, stays whole.
ENTREGA_RETIRADA = ('entrega recusada retirada do contexto para limitar o tamanho; o motivo está no resultado desta chamada, '
                    'e a entrega seguinte vai inteira')
VERSAO = 'api-1'
HISTORICO = 'api_historico.json'


# N1 of the Coruja: the masked key and the JWT, in a form linear in a long run with no space (provider error bodies are
# not under our control). The plain forms, r'[\w\-]*(?:\*{3,}|\u2022{3,})[\w\-]*' and r'eyJ[\w-]+\.[\w-]+\.[\w-]+',
# restarted at every position of the run: 16 thousand characters took seconds. Same matches (test_inferencia_api
# compares them): a match starts only where the run starts, or, for the mask, right after the run a previous match took;
# and the JWT's first 'eyJ' of a run decides for the whole run, since every one of them reaches the same end.
MASCARA = re.compile(r'(?<![\w\-])[\w\-]*(?:\*{3,}|\u2022{3,})[\w\-]*|(?<=[\w\-])(?:\*{3,}|\u2022{3,})[\w\-]*')
TOKEN_JWT = re.compile(r'(?<![\w-])(?>([\w-]*?)eyJ)[\w-]+\.[\w-]+\.[\w-]+')


def seguro(value) -> str:
    """Remove credentials from any text that may reach events, logs or the browser."""
    text = str(value)
    # Exact configured values first, whatever their format (gateways, future key shapes).
    valores = {os.environ.get(nome, '').strip() for nome in CHAVES.values()} | segredos.conhecidas()
    for segredo in sorted(valores, key=len, reverse=True):
        if len(segredo) >= 8:
            text = text.replace(segredo, '[credencial omitida]')
    text = re.sub(r'(?i)((?:bearer|basic)\s+)[\w.\-+/=]+', r'\1[credencial omitida]', text)
    # A key the provider echoes masked (OpenAI: 'Incorrect API key provided: sk-proj-****wxyz'): its
    # visible ends are pieces of the key too, and go with the mask; a sentence's final period stays.
    text = re.sub(r'(?<![A-Za-z0-9])sk-[\w\-*\u2022\u2026]*(?:\.{2,}[\w\-*\u2022\u2026]+)*', '[credencial omitida]', text)
    text = MASCARA.sub('[credencial omitida]', text)
    text = TOKEN_JWT.sub(r'\1[token omitido]', text)
    text = re.sub(r'(?i)((?:access_token|refresh_token|id_token|api[_-]?key|x-api-key)["\s:=]+)[^\s",}\[]+',
                  r'\1[omitido]', text)
    return text[:4000]


CHAVE_REDACAO_ILEGIVEL = ('A chave de IA da redação não pôde ser lida, e a pergunta não foi feita. Documentos, '
                          'conferência e caderno seguem funcionando; o operador precisa restaurar o arquivo de '
                          'chaves das redações.')


class ErroIA(ValueError):
    """User-facing inference failure; `codigo` classifies it (autenticacao, limite, conexao...).

    A call that the provider answered and billed, but whose answer cannot be used (truncated, refused, cut off
    mid-stream), still spent tokens: ``uso`` and ``modelo`` carry what the provider reported, so the spend is
    recorded (``ServidorAPI._laco``) before the failure goes up. ``uso`` is ``None`` when the failure came before
    any answer (nothing billed to record); ``uso_desconhecido`` says the provider answered but reported no usage
    (recorded as unknown, never as zero); ``uso_parcial`` says the usage is what was known when the stream broke
    (a lower bound). ``uso_estimado`` (``{'entrada_total', 'saida'}`` in tokens) goes with ``uso_desconhecido`` when the
    provider reported nothing but the call is counted all the same, by an estimate that is marked as such and is never a
    real usage (P94). The message and the code are not touched by any of this.
    """

    def __init__(self, mensagem: str, codigo: str | None = None, *, uso: dict | None = None, modelo: str | None = None,
                 uso_parcial: bool = False, uso_desconhecido: bool = False, recusa_sem_custo: str | None = None,
                 uso_estimado: dict | None = None, motivo: str | None = None):
        super().__init__(mensagem)
        self.motivo = motivo  # what the provider gave as the reason of a refusal, cleaned (item 13, camada e: "Detalhes")
        self.codigo = codigo
        self.uso = uso
        self.modelo = modelo
        self.uso_parcial = uso_parcial
        self.uso_desconhecido = uso_desconhecido
        self.uso_estimado = uso_estimado
        self.recusa_sem_custo = recusa_sem_custo  # a refusal before any output, in a category the provider's page does not list: no cost, and said


_CODIGOS_SDK = (
    (('AuthenticationError', 'PermissionDeniedError'), 'autenticacao',
     'A API recusou a chave ou a permissão. Confira a chave configurada no servidor.'),
    (('RateLimitError', 'OverloadedError', 'ServiceUnavailableError'),
     'limite', 'Limite de uso ou capacidade da API atingido. Tente novamente mais tarde.'),
    (('APIConnectionError', 'APITimeoutError', 'GatewayTimeoutError', 'DeadlineExceededError',
      'RequestTimeoutError'), 'conexao', 'Falha de conexão ou prazo esgotado na API.'),
    (('InternalServerError',), 'servidor', 'Erro temporário no servidor do provedor. Tente novamente.'),
)


# Billing, not capacity (CONF-04): retrying does not help until the provider account is settled.
# Anthropic: 402 billing_error, 429 enforced_spend_limit_reached (the account's monthly spend cap, in
# error.details.error_code) and the 400 whose message says the credit balance is too low (the message
# is in the claude-api skill, shared/api-sign-in.md; the 400 has no class of its own in the SDK);
# OpenAI: 429 insufficient_quota and 403 billing_not_active (in error.code and error.type).
# Accepted (CONF-04): the SDK retries a 429 by itself (max_retries=2 in the adapters), so a billing 429
# is asked three times, in about 1.5 s, before the Mesa sees it; refused requests cost nothing, and the
# SDK's retry loop is not rewritten for this.
# OpenAI also: 429 credit_balance_exhausted, the prepaid credits are over (official error codes, read on 04/12).
CODIGOS_COBRANCA = ('billing_error', 'enforced_spend_limit_reached', 'insufficient_quota', 'billing_not_active',
                    'credit_balance_exhausted')
SALDO_BAIXO = 'credit balance is too low'
MENSAGEM_COBRANCA = ('A conta do provedor da IA está sem crédito ou chegou ao teto de gasto dela; tentar de novo '
                     'não resolve até a cobrança ser regularizada na conta do provedor.')
# The spend limit that whoever administers the provider account set in its panel (the third level of the ceilings, the
# Maestro's (4) on 04/12; the official documentation read on 04/12, no API call):
# - OpenAI: 429 with error.code organization_spend_limit_exceeded, project_spend_limit_exceeded or
#   api_key_spend_limit_exceeded (developers.openai.com/api/docs/guides/error-codes), when the limit is enforced;
# - Anthropic: 400 invalid_request_error whose message begins "You have reached your specified API usage limits" (the
#   organization's) or "You have reached your specified workspace API usage limits" (platform.claude.com/docs/en/api/
#   rate-limits, "Setting your own spend limit"; the 429 enforced_spend_limit_reached is the tier's cap, CODIGOS_COBRANCA).
#   Only from the Anthropic, and only at the start of error.message in the body the SDK parsed: before, any 400 of any
#   provider whose text quoted the phrase became the panel's limit (note of the Coruja on 20af1a68).
# Billing, not capacity: the Mesa never tries again (the OpenAI SDK still asks a 429 three times by itself, as CONF-04
# accepted above; refused requests cost nothing).
CODIGOS_LIMITE_PAINEL = ('organization_spend_limit_exceeded', 'project_spend_limit_exceeded',
                         'api_key_spend_limit_exceeded')
LIMITE_PAINEL = ('you have reached your specified api usage limits',
                 'you have reached your specified workspace api usage limits')
MENSAGEM_LIMITE_PAINEL = ('O limite de gasto definido no painel do provedor da IA foi atingido; tentar de novo não '
                          'resolve até o limite ser aumentado no painel do provedor ou o mês virar.')


def _cobranca(exc, nomes) -> bool:
    status = getattr(exc, 'status_code', None)
    if 'EnforcedSpendLimitReachedError' in nomes or status == 402:
        return True
    if status == 400 and SALDO_BAIXO in str(exc).lower():
        return True
    return any(getattr(exc, campo, None) in CODIGOS_COBRANCA for campo in ('type', 'code', 'error_code'))


def _mensagem_do_corpo(exc) -> str:
    """``error.message`` of the body the SDK parsed (``exc.body``, in both SDKs), or '' when there is none."""
    corpo = getattr(exc, 'body', None)
    erro = corpo.get('error') if isinstance(corpo, dict) else None
    mensagem = erro.get('message') if isinstance(erro, dict) else None
    return mensagem if isinstance(mensagem, str) else ''


def _limite_painel(exc, provedor=None) -> bool:
    if (provedor == 'anthropic' and getattr(exc, 'status_code', None) == 400
            and _mensagem_do_corpo(exc).strip().lower().startswith(LIMITE_PAINEL)):
        return True
    return any(getattr(exc, campo, None) in CODIGOS_LIMITE_PAINEL for campo in ('type', 'code', 'error_code'))


def mapear_erro(exc: Exception, provedor=None) -> ErroIA:
    """Classify SDK errors by class name (both SDKs share them) without importing the SDKs. ``provedor``: who raised it,
    for what only one provider says in words (the Anthropic panel's spend limit)."""
    if isinstance(exc, ErroIA):
        return exc
    nomes = {cls.__name__ for cls in type(exc).__mro__}
    if _limite_painel(exc, provedor):
        return ErroIA(f'{MENSAGEM_LIMITE_PAINEL} Detalhe: {seguro(exc)}', codigo='limite_painel')
    if _cobranca(exc, nomes):
        return ErroIA(f'{MENSAGEM_COBRANCA} Detalhe: {seguro(exc)}', codigo='cobranca')
    for classes, codigo, mensagem in _CODIGOS_SDK:
        if nomes.intersection(classes):
            return ErroIA(f'{mensagem} Detalhe: {seguro(exc)}', codigo=codigo)
    return ErroIA('Falha na API: ' + seguro(exc))


# The stages that may have a model of their own (fluxo_codex.ETAPAS; the comparison keeps the conversation's model).
ETAPAS_COM_MODELO = ('inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese')
# Front 2, effort per stage (esforco_por_etapa in configuracao.json): output_config.effort, Anthropic only. The levels of the
# current models (claude-api skill: Claude Haiku 5.5, Sonnet 5.5 and Opus 5.5 take low to max); a stage without one keeps
# the model's default (medium on Claude Haiku 5.5), as today.
NIVEIS_DE_ESFORCO = ('low', 'medium', 'high', 'xhigh', 'max')
# R1 of the Agulha on e2df2378, decided by the Maestro (19/12/2026): changing the effort between calls invalidates the cache of
# the messages, and without the window of the group of stages each change writes the whole conversation in the cache again.
# Refused whatever the provider: the Mesa may switch it, and the switch must not make configuracao.json wrong in the middle of
# a question.
ESFORCO_SEM_JANELA = ('esforco_por_etapa exige janela_por_etapa true (sem a janela, trocar o esforço regrava o cache '
                      'inteiro).')


@dataclass(frozen=True)
class Inferencia:
    provedor: str
    modelo: str
    max_tokens: int
    modelos_por_etapa: tuple = ()  # ((etapa, modelo), ...): only the stages that do not use ``modelo``; Anthropic only
    janela_por_etapa: bool = False  # front 3, (a'): each group of stages sends the provider only its own turns
    trecho_da_busca: int | None = None  # front 3: the characters of each search result's passage that reach the model
    esforco_por_etapa: tuple = ()  # ((etapa, (tentativa 1, tentativa 2)), ...): output_config.effort; Anthropic only
    poda_por_etapa: tuple = ()  # leva 2, (h): (gatilho, manter) for the windows of the busca and of the review; () today


def contexto_da_inferencia(inferencia) -> dict:
    """Front 3: the context choices of configuracao.json that differ from today's, as the catalog gives them to a new
    conversation, which freezes them as it freezes the model; {} when there is none."""
    poda = inferencia.poda_por_etapa
    return {k: v for k, v in (('janela_por_etapa', inferencia.janela_por_etapa),
                              ('trecho_da_busca', inferencia.trecho_da_busca),
                              ('poda_por_etapa', {'gatilho': poda[0], 'manter': poda[1]} if poda else None)) if v}


def modelos_por_etapa(valor, provedor) -> tuple:
    """``{etapa: modelo | null}`` -> ((etapa, modelo), ...) in the order of the stages; ValueError for anything else. A
    stage left out or null uses the conversation's model. Only for Anthropic: the OpenAI integration keeps one model."""
    if valor is None or valor == {}:
        return ()
    if not isinstance(valor, dict) or set(valor) - set(ETAPAS_COM_MODELO):
        raise ValueError('modelos_por_etapa: um objeto com etapas de ' + ', '.join(ETAPAS_COM_MODELO) + '.')
    if any(m is not None and (not isinstance(m, str) or not m.strip() or len(m) > 100) for m in valor.values()):
        raise ValueError('modelos_por_etapa: o modelo de cada etapa é o nome de um modelo, ou null para o da conversa.')
    escolhidos = tuple((e, valor[e].strip()) for e in ETAPAS_COM_MODELO if valor.get(e) is not None)
    if escolhidos and provedor != 'anthropic':
        raise ValueError('Modelo por etapa só com a Anthropic; com a OpenAI a conversa usa um modelo só.')
    return escolhidos


def esforco_por_etapa(valor) -> tuple:
    """Front 2: ``{etapa: nível | [nível da tentativa 1, nível da tentativa 2] | null}`` -> ((etapa, (n1, n2)), ...) in the
    order of the stages, a level None where the attempt keeps the model's default; ValueError for anything else.
    ler_inferencia keeps it out of a provider other than Anthropic."""
    if valor is None or valor == {}:
        return ()
    if not isinstance(valor, dict) or set(valor) - set(ETAPAS_COM_MODELO):
        raise ValueError('esforco_por_etapa: um objeto com etapas de ' + ', '.join(ETAPAS_COM_MODELO) + '.')
    escolhidos = []
    for etapa in ETAPAS_COM_MODELO:
        nivel = valor.get(etapa)
        if nivel is None:
            continue
        niveis = (nivel, nivel) if isinstance(nivel, str) else tuple(nivel) if isinstance(nivel, list) else ()
        if len(niveis) != 2 or any(n is not None and n not in NIVEIS_DE_ESFORCO for n in niveis):
            raise ValueError('esforco_por_etapa: o esforço de cada etapa é um de ' + ', '.join(NIVEIS_DE_ESFORCO)
                             + ', uma lista de dois (tentativa 1 e tentativa 2; null para o padrão do modelo) ou null.')
        if any(niveis):
            escolhidos.append((etapa, niveis))
    return tuple(escolhidos)


def poda_por_etapa(valor) -> tuple:
    """Leva 2, (h): ``{"gatilho": tokens, "manter": chamadas}`` -> (gatilho, manter); () for null or absent (today's
    context). ValueError for anything else."""
    if valor is None:
        return ()
    if (not isinstance(valor, dict) or set(valor) != {'gatilho', 'manter'}
            or type(valor['gatilho']) is not int or not PODA_GATILHO_MINIMO <= valor['gatilho'] <= PODA_GATILHO_MAXIMO
            or type(valor['manter']) is not int or not 1 <= valor['manter'] <= PODA_MANTER_MAXIMO):
        raise ValueError(f'poda_por_etapa deve ser null ou {{"gatilho": tokens de {PODA_GATILHO_MINIMO} a '
                         f'{PODA_GATILHO_MAXIMO}, "manter": chamadas de 1 a {PODA_MANTER_MAXIMO}}}.')
    return (valor['gatilho'], valor['manter'])


@dataclass(frozen=True)
class Resposta:
    """One provider call: text, requested tool calls, token usage and reported model.

    `opaco` holds provider-specific items to replay verbatim in later calls
    (e.g. encrypted reasoning), each tagged {'provedor': name, 'item': {...}}.
    """
    texto: str
    chamadas: tuple = ()
    uso: dict = field(default_factory=dict)
    modelo: str | None = None
    opaco: tuple = ()
    uso_parcial: bool = False  # cancelled mid-stream: ``uso`` is what was known then, a lower bound
    uso_desconhecido: bool = False  # cancelled and the provider reported nothing: unknown, not zero
    uso_estimado: dict | None = None  # with the above: ``{'entrada_total', 'saida'}``, what the call is counted at (an estimate, P94)


def uso_da_estimativa(estimativa, entrada_anterior=None) -> dict:
    """The priced kinds of an estimated call. The cache: when the conversation had a call with a real usage (``entrada_anterior``, its whole input,
    read from the last real ``api_uso`` recorded: ``codex_apuracao.entrada_de_referencia``), that input is counted as a cache read (it is what the
    next call finds cached, ten times cheaper) and only what is new as full input; without one, everything is full input. Never above the total."""
    total = max(0, int(estimativa['entrada_total']))
    lidos = min(total, int(entrada_anterior)) if entrada_anterior and entrada_anterior > 0 else 0
    return {'entrada': total, 'saida': max(0, int(estimativa['saida'])), 'cache_leitura': lidos,
            'entrada_sem_cache': total - lidos}


def entrada_total_do_uso(uso) -> int:
    """The whole input of a real usage, cache included (Anthropic's ``entrada`` leaves the cache out; OpenAI's has it inside)."""
    uso = uso or {}
    soma = sum(v for k, v in uso.items() if k in ('entrada_sem_cache', 'cache_leitura', 'cache_escrita') and type(v) is int and v > 0)
    return soma or (uso.get('entrada') if type(uso.get('entrada')) is int and uso['entrada'] > 0 else 0)


def _ajustes(root: Path) -> Path:
    """Choices made in the Mesa override configuracao.json without touching the versioned file."""
    return Path(root) / 'ajustes' / 'inferencia.json'


def ler_inferencia(root: Path) -> Inferencia:
    try:
        config = ler_json(Path(root) / 'configuracao.json')
    except (OSError, ValueError) as exc:
        raise ErroIA('configuracao.json ilegível; não foi possível ler a inferência.') from exc
    if not isinstance(config, dict):
        raise ErroIA('configuracao.json deve conter um objeto JSON.')
    if _ajustes(root).is_file():
        try:
            ajustes = ler_json(_ajustes(root))
        except (OSError, ValueError) as exc:
            raise ErroIA('ajustes/inferencia.json ilegível; salve o provedor novamente na Mesa.') from exc
        if not isinstance(ajustes, dict):
            raise ErroIA('ajustes/inferencia.json deve conter um objeto JSON; salve o provedor novamente na Mesa.')
        config = {**config, **{k: v for k, v in ajustes.items() if k in ('provedor', 'modelo_preferido', 'modelos_por_etapa')}}
    provedor = config.get('provedor')
    if provedor not in MODELOS_PADRAO:
        raise ErroIA('provedor em configuracao.json deve ser "anthropic" ou "openai".')
    modelo = config.get('modelo_preferido')
    if modelo is None:
        modelo = MODELOS_PADRAO[provedor]
    elif not isinstance(modelo, str) or not modelo.strip():
        raise ErroIA('modelo_preferido em configuracao.json deve ser o nome de um modelo ou null.')
    limite = config.get('max_tokens_saida', MAX_TOKENS_PADRAO)
    if type(limite) is not int or limite < 1:
        raise ErroIA('max_tokens_saida em configuracao.json deve ser um inteiro positivo.')
    try:
        por_etapa = modelos_por_etapa(config.get('modelos_por_etapa'), provedor)
    except ValueError as exc:
        raise ErroIA(f'{exc} Corrija configuracao.json ou salve a configuração de novo na Mesa.') from exc
    # Front 3: only in configuracao.json (the Mesa's choices do not touch them); absent, today's context.
    janela = config.get('janela_por_etapa', False)
    if type(janela) is not bool:
        raise ErroIA('janela_por_etapa em configuracao.json deve ser true ou false.')
    trecho = config.get('trecho_da_busca')
    if trecho is not None and (type(trecho) is not int or not TRECHO_DA_BUSCA_MINIMO <= trecho <= TRECHO_DA_BUSCA_MAXIMO):
        raise ErroIA(f'trecho_da_busca em configuracao.json deve ser null ou um inteiro de {TRECHO_DA_BUSCA_MINIMO} '
                     f'a {TRECHO_DA_BUSCA_MAXIMO}.')
    try:  # front 2: only in configuracao.json (the Mesa's choices do not touch it); absent, each model's default effort
        esforco = esforco_por_etapa(config.get('esforco_por_etapa'))
    except ValueError as exc:
        raise ErroIA(f'{exc} Corrija configuracao.json.') from exc
    if esforco and not janela:
        raise ErroIA(ESFORCO_SEM_JANELA)
    try:  # leva 2, (h): only in configuracao.json too, and only with the window
        poda = poda_por_etapa(config.get('poda_por_etapa'))
    except ValueError as exc:
        raise ErroIA(f'{exc} Corrija configuracao.json.') from exc
    if poda and not janela:
        raise ErroIA(PODA_SEM_JANELA)
    # With a provider other than Anthropic the choice of effort has no effect: the Mesa may switch the provider, and
    # the choice then stops no question.
    return Inferencia(provedor, modelo.strip(), limite, por_etapa, janela, trecho,
                      esforco_por_etapa=esforco if provedor == 'anthropic' else (), poda_por_etapa=poda)


def resumo_inferencia(root: Path) -> dict:
    """What the settings panel may show: never a key, only presence and its last four characters."""
    inferencia = ler_inferencia(root)
    ajustes = ler_json(_ajustes(root)) if _ajustes(root).is_file() else {}
    import custo
    try:
        permitidos = custo.modelos_permitidos(root)
    except ValueError:
        permitidos = []  # the question says why; the panel still shows the rest
    return {'provedor': inferencia.provedor, 'modelo': inferencia.modelo,
            'modelo_preferido': ajustes.get('modelo_preferido') if 'modelo_preferido' in ajustes else None,
            'max_tokens_saida': inferencia.max_tokens, 'modelos_padrao': dict(MODELOS_PADRAO),
            'modelos_por_etapa': dict(inferencia.modelos_por_etapa),
            'modelos_permitidos': permitidos, 'chaves': segredos.resumo(root)}


def salvar_inferencia(root: Path, dados: dict) -> dict:
    """Validate everything first, then save the key (if any) and the provider/model choice."""
    if not isinstance(dados, dict) or set(dados) - {'provedor', 'modelo_preferido', 'modelos_por_etapa', 'chave', 'remover_chave'}:
        raise ValueError('Campos de configuração inválidos.')
    provedor = dados.get('provedor')
    if provedor not in MODELOS_PADRAO:
        raise ValueError('Escolha o provedor: Anthropic ou OpenAI.')
    modelo = dados.get('modelo_preferido')
    if modelo is not None and (not isinstance(modelo, str) or not modelo.strip() or len(modelo) > 100):
        raise ValueError('Modelo inválido: informe o nome do modelo ou deixe em branco para o padrão.')
    chave = dados.get('chave')
    if chave not in (None, '') and (not isinstance(chave, str) or not segredos.FORMATO.fullmatch(chave.strip())):
        raise ValueError('Chave de API em formato inválido: cole somente a chave, sem espaços (20 a 300 caracteres).')
    if type(dados.get('remover_chave', False)) is not bool:
        raise ValueError('Indicação de remoção da chave inválida.')
    if 'modelos_por_etapa' in dados:
        por_etapa = modelos_por_etapa(dados['modelos_por_etapa'], provedor)
    else:  # a panel that does not send it keeps what was saved, while the provider is Anthropic
        try:
            anterior = ler_json(_ajustes(root)).get('modelos_por_etapa') if _ajustes(root).is_file() else None
        except (OSError, ValueError, AttributeError):
            anterior = None
        try:
            por_etapa = modelos_por_etapa(anterior, provedor) if provedor == 'anthropic' else ()
        except ValueError:
            por_etapa = ()
    import custo
    # Only a model of the installation's list, which always has a price (CUS-03); nothing saved otherwise.
    custo.conferir_modelo(root, provedor, modelo.strip() if modelo else MODELOS_PADRAO[provedor])
    for _, modelo_da_etapa in por_etapa:
        custo.conferir_modelo(root, provedor, modelo_da_etapa)
    if chave:
        segredos.salvar_chave(root, provedor, chave)
    elif dados.get('remover_chave'):
        segredos.remover_chave(root, provedor)
    destino = _ajustes(root)
    destino.parent.mkdir(parents=True, exist_ok=True)
    conteudo = {'provedor': provedor, 'modelo_preferido': modelo.strip() if modelo else None,
                **({'modelos_por_etapa': dict(por_etapa)} if por_etapa else {})}
    _atomico(destino, (json.dumps(conteudo, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
    return resumo_inferencia(root)


def criar_provedor_padrao(inferencia: Inferencia, chave: str):
    if inferencia.provedor == 'anthropic':
        from provedor_anthropic import ProvedorAnthropic
        return ProvedorAnthropic(chave)
    from provedor_openai import ProvedorOpenAI
    return ProvedorOpenAI(chave)


def _imagem(url: str) -> dict | None:
    match = re.fullmatch(r'data:(image/(?:png|jpeg));base64,([A-Za-z0-9+/=]+)', url or '')
    return {'mime': match.group(1), 'dados': match.group(2)} if match else None


def _janela_gravada(valor):
    """The window a history on the disk recorded (front 3); None for one without it, or out of form."""
    if (isinstance(valor, dict) and set(valor) == {'chave', 'inicio'} and isinstance(valor['chave'], str)
            and type(valor['inicio']) is int and valor['inicio'] >= 0):
        return {'chave': valor['chave'], 'inicio': valor['inicio']}
    return None


class _Thread:
    def __init__(self, identifier, arquivo, ferramentas, mensagens=None, provedor=None, janela=None):
        self.id = identifier
        self.provedor = provedor
        self.arquivo = arquivo
        self.ferramentas = ferramentas
        self.mensagens = mensagens or []
        self.instrucoes = ''
        self.modelo = None
        self.modelo_do_turno = None  # the model of the stage this turn runs, when the conversation froze one (step 4)
        self.esforco_do_turno = None  # front 2: the output_config.effort of the stage's attempt, when the conversation froze one
        self.turno = None
        self.redacao = None  # the newsroom of who asks this turn: its own key, when it has one (contract 8.5)
        self.cancelar = threading.Event()
        self.ocioso = threading.Event()  # set when no worker is running for this thread
        self.ocioso.set()
        self.trabalhador = None  # the worker of the last turn (close() never waits for itself)
        self.janela = janela  # front 3, (a'): {'chave', 'inicio'}, where the turns sent to the provider start; None: all
        self.poda_do_turno = None  # leva 2, (h): (gatilho, manter) when the turn running prunes its window
        self.teto_da_poda = False  # (A): the turn running prunes its window with the ceiling too (TETO_DA_PODA)
        self.ultimo_prompt = None  # (h): the whole input of the last call with a known usage, and the characters it sent
        self.caracteres_do_ultimo = None

    def definir_janela(self, chave):
        """Front 3, (a'): the window of the turn about to start, before its prompt joins the history. Another key (another
        group of stages, or another round) opens a new window at this turn's prompt; the same key keeps the open one, so a
        second attempt or a resumed stage sees the turns of its group before it. Without a key, the whole history, as
        before. Nothing is cut from the history: the disk keeps all of it, and the turns before the window stay as they were."""
        if chave is None:
            self.janela = None
        elif self.janela is None or self.janela['chave'] != chave:
            self.janela = {'chave': chave, 'inicio': len(self.mensagens)}
        else:  # a prompt trimmed after a failure (_aparar_turno_incompleto) may have been the window's first message
            self.janela = {'chave': chave, 'inicio': min(self.janela['inicio'], len(self.mensagens))}

    def contexto(self):
        """What the provider receives: the history from the window's start (a turn's prompt), or all of it."""
        if self.janela is None:
            return self.mensagens
        return self.mensagens[min(self.janela['inicio'], len(self.mensagens)):]

    def _conteudo(self, mensagens):
        mensagens = [dict(m, imagens=[]) if m.get('imagens') else m for m in mensagens]
        conteudo = {'versao': 1, 'thread': self.id, 'provedor': self.provedor, 'ferramentas': self.ferramentas,
                    **({'janela': dict(self.janela)} if self.janela is not None else {}),  # a resumed conversation keeps it
                    'mensagens': mensagens}
        return (json.dumps(conteudo, ensure_ascii=False, indent=2) + '\n').encode('utf-8')

    def persistir(self):
        # CORRENTE (comum): the conversation's closing points keep its durable copy (codex_apuracao._fechar).
        with comum.trava_de_fecho(self.arquivo):  # N2/N4: never between the read and the write of that copy
            _atomico(self.arquivo, self._conteudo(self.mensagens), classe=CORRENTE)

    def fechar_no_meio_do_turno(self):
        """N4 of the Coruja on 896375d: a stage was accepted in this turn (its state's durable copy already says so), and
        the history had no copy of it until the turn ended, seconds later. A power loss then resumed the next stage with
        a model that had not seen the turn before. Now the history up to the delivery's answer is written and copied to
        the disk at once; the calls of the same answer not run yet are closed as an interrupted turn closes them, so a
        resume from this copy is a valid history. The end of the turn writes the whole one, as always."""
        conteudo = self._conteudo(_com_chamadas_fechadas(self.mensagens))
        with comum.trava_de_fecho(self.arquivo):
            _atomico(self.arquivo, conteudo, classe=CORRENTE)
            comum.gravar_fecho(self.arquivo, conteudo)


def _ultima_inteira_da_fonte(contexto, posicao):
    """The result at ``posicao`` read a source (``fonte``), and no later result of the window that read it is still whole
    (still has its line)."""
    fonte = contexto[posicao].get('fonte')
    return bool(fonte) and not any(m.get('fonte') == fonte and m.get('toco') for m in contexto[posicao + 1:])


def _etapas_do_esquema(ferramentas, nome):
    """The values the schema of the tool ``nome`` allows for ``etapa`` (its enum); none when it has no such list."""
    for ferramenta in ferramentas or ():
        if isinstance(ferramenta, dict) and ferramenta.get('name') == nome:
            parametros = ferramenta.get('parameters')
            propriedades = parametros.get('properties') if isinstance(parametros, dict) else None
            etapa = propriedades.get('etapa') if isinstance(propriedades, dict) else None
            valores = etapa.get('enum') if isinstance(etapa, dict) else None
            if isinstance(valores, list):
                return frozenset(v for v in valores if isinstance(v, str))
    return frozenset()


def _retirar_entregas_recusadas(contexto, ferramentas=()):
    """G1: in a window being pruned, the arguments of every guardar whose result was a refusal, but the most recent one,
    give way to ENTREGA_RETIRADA (and the stage the call named, only as one of the values the tool's schema allows for it:
    R1 of the Agulha on d8b958f0, never the model's own text). An accepted delivery, and any other action's call, stay as
    they are. Returns how many left now."""
    recusadas = {m.get('id') for m in contexto if m.get('papel') == 'ferramenta' and m.get('erro')}
    entregas = [c for m in contexto if m.get('papel') == 'assistente' for c in m.get('chamadas') or ()
                if c.get('id') in recusadas and isinstance(c.get('argumentos'), dict) and c['argumentos'].get('acao') == 'guardar']
    retiradas = 0
    for chamada in entregas[:-1]:
        if chamada['argumentos'].get('retirado') == ENTREGA_RETIRADA:
            continue
        etapa = chamada['argumentos'].get('etapa')
        valida = isinstance(etapa, str) and etapa in _etapas_do_esquema(ferramentas, chamada.get('nome'))
        chamada['argumentos'] = {'acao': 'guardar', **({'etapa': etapa} if valida else {}), 'retirado': ENTREGA_RETIRADA}
        retiradas += 1
    return retiradas


def _caracteres(thread, contexto=None):
    """Leva 2, (h): the characters of what a call sends: instructions, tools and the window's messages. Images and
    replayed reasoning are left out; the tokens per character of the last call take them in."""
    contexto = thread.contexto() if contexto is None else contexto
    return (len(thread.instrucoes or '') + len(json.dumps(thread.ferramentas, ensure_ascii=False))
            + sum(len(m.get('texto') or '') + (len(json.dumps(m['chamadas'], ensure_ascii=False)) if m.get('chamadas') else 0)
                  for m in contexto))


def _com_chamadas_fechadas(mensagens):
    """``mensagens`` plus a result for every requested call that has none, so the next turn is a valid provider history."""
    mensagens = list(mensagens)
    respondidas = {m['id'] for m in mensagens if m.get('papel') == 'ferramenta'}
    for mensagem in list(mensagens):
        for chamada in mensagem.get('chamadas') or []:
            if chamada['id'] not in respondidas:
                mensagens.append({'papel': 'ferramenta', 'id': chamada['id'], 'erro': True,
                                  'texto': 'Chamada não executada: turno interrompido.', 'imagens': []})
                respondidas.add(chamada['id'])
    return mensagens


class ServidorAPI:
    """Drop-in for the former app-server transport, backed by a provider API."""

    def __init__(self, root, callback, *, criar_provedor=criar_provedor_padrao):
        self.root = Path(root).resolve()
        self.callback = callback
        self.criar_provedor = criar_provedor
        self.version = VERSAO
        self.closed = False
        self.lock = threading.RLock()
        self.threads = {}
        self.pendentes = {}
        ler_inferencia(self.root)

    # -- protocol -----------------------------------------------------------
    def call(self, method, params=None, timeout=None):
        params = params or {}
        if self.closed:
            raise ErroIA('Conexão com a API encerrada. Tente novamente.', codigo='conexao')
        handlers = {'account/read': self._conta, 'model/list': self._catalogo,
                    'config/read': lambda p: {'config': {}}, 'thread/start': self._iniciar,
                    'thread/resume': self._retomar, 'turn/start': self._turno,
                    'turn/interrupt': self._interromper, 'scope/classify': self._classificar}
        if method not in handlers:
            raise ErroIA(f'Método não suportado pela integração de API: {method}')
        return handlers[method](params)

    def send(self, message):
        with self.lock:
            answer = self.pendentes.get(message.get('id'))
        if answer is not None:
            try:
                answer.put_nowait(message)
            except queue.Full:
                pass

    def close(self):
        with self.lock:
            self.closed = True
            threads = list(self.threads.values())
            pendentes = list(self.pendentes.values())
        for thread in threads:
            thread.cancelar.set()
        for answer in pendentes:
            try:
                answer.put_nowait({'error': {'message': 'Servidor encerrado.'}})
            except queue.Full:
                pass
        # A cancelled turn still ends: it closes its calls and writes the history (conversas/<id>). close() used to
        # return before that, and the turn went on writing after the server, or a test, had moved on (the Sonda, in
        # test_gasto_truncado). It waits for them now, PRAZO_FECHAR seconds in all; past that, a warning in the log.
        limite, atual = time.monotonic() + PRAZO_FECHAR, threading.current_thread()
        for thread in threads:
            if thread.trabalhador is atual:
                continue  # closed from inside its own turn (through the callback): it cannot wait for itself
            if not thread.ocioso.wait(max(0.0, limite - time.monotonic())):
                log.warning('Encerramento da API: o turno da conversa %s não terminou em %s s e pode ainda gravar o '
                            'histórico.', thread.id, PRAZO_FECHAR)

    # -- the conversation locks: scope classifier (item 13, camada c) -------
    def _classificar(self, params):
        """One short call with the provider's cheapest model (custo.modelo_mais_barato), no tools, no reasoning, the
        question delimited as data (travas_conversa), and before it ``contexto``, the case's title and document names
        (travas_conversa.contexto_do_classificador), redone there within its limits. {texto, modelo, modelo_pedido, uso},
        the text as the model wrote it: the caller bills the usage and only then reads the category (B1 of the Coruja on
        2909455). ``modelo`` is the name the
        provider reported; ``modelo_pedido``, the one asked for, prices a reported name the table does not have (a dated name:
        gpt-6.1-sol-2026-11-20 for gpt-6.1-sol), as the round's calls are priced (Coruja on d8a9e47c). ErroIA when the call
        itself fails."""
        import custo
        import travas_conversa
        inferencia = ler_inferencia(self.root)
        modelo = custo.modelo_mais_barato(self.root, inferencia.provedor)
        chave, _ = self._chave_e_origem(inferencia.provedor, params.get('redacao'))
        if not chave:
            raise ErroIA('Chave de API ausente.', codigo='autenticacao')
        provedor = self.criar_provedor(Inferencia(inferencia.provedor, modelo, 64), chave)
        resposta = provedor.classificar(
            modelo=modelo, instrucoes=travas_conversa.INSTRUCOES_DO_CLASSIFICADOR,
            texto=travas_conversa.texto_do_classificador(params['pergunta'], params.get('sinal') is True,
                                                         params.get('contexto')), max_tokens=64)
        return {'texto': resposta.texto, 'modelo': resposta.modelo or modelo, 'modelo_pedido': modelo, 'uso': resposta.uso}

    # -- account and catalog ------------------------------------------------
    def _chave(self, provedor, redacao=None):
        """The newsroom's own key when ``redacao`` has one, else the service's (environment, then the key saved
        from the Mesa)."""
        return segredos.ler_chave(self.root, provedor, redacao) or ''

    def _chave_e_origem(self, provedor, redacao=None):
        """(key, own): ``own`` says whether the key is the newsroom's own, read so that key and origin agree.

        The newsrooms' keys file unreadable (segredos.ChavesIlegiveis): only this question is refused, and no
        other key stands in (contract 8.5: the service's would carry the newsroom's data and spend without it
        knowing). The operator is warned at the server's start (segredos, Tranca)."""
        try:
            for _ in range(3):
                origem = segredos.origem_da_chave(self.root, provedor, redacao)
                chave = self._chave(provedor, redacao)
                if segredos.origem_da_chave(self.root, provedor, redacao) == origem:
                    break
        except segredos.ChavesIlegiveis as exc:
            raise ErroIA(CHAVE_REDACAO_ILEGIVEL, codigo='chave_redacao_ilegivel') from exc
        return chave, origem == 'redacao' and bool(chave)

    @staticmethod
    def _redacao(params):
        valor = (params or {}).get('redacao')
        return valor if isinstance(valor, str) and valor else None

    def _conta(self, params):
        inferencia = ler_inferencia(self.root)
        chave, propria = self._chave_e_origem(inferencia.provedor, self._redacao(params))
        if not chave:
            return {'account': None}
        conta = {'type': 'api', 'provedor': inferencia.provedor, 'modelo': inferencia.modelo, 'chave_propria': propria}
        import custo
        try:  # a model outside the installation's list is refused before any question (CUS-03)
            custo.conferir_modelo(self.root, inferencia.provedor, inferencia.modelo)
            for _, modelo in inferencia.modelos_por_etapa:
                custo.conferir_modelo(self.root, inferencia.provedor, modelo)
        except ValueError as exc:
            conta['recusa_modelo'] = str(exc)
        return {'account': conta}

    def _catalogo(self, params):
        inferencia = ler_inferencia(self.root)
        contexto = contexto_da_inferencia(inferencia)
        # modelosPorEtapa, contexto and esforcoPorEtapa only when there is one: a new conversation freezes them, as it
        # freezes the model.
        return {'data': [{'model': inferencia.modelo, 'isDefault': True,
                          **({'modelosPorEtapa': dict(inferencia.modelos_por_etapa)} if inferencia.modelos_por_etapa else {}),
                          **({'contexto': contexto} if contexto else {}),
                          **({'esforcoPorEtapa': {e: list(n) for e, n in inferencia.esforco_por_etapa}}
                             if inferencia.esforco_por_etapa else {})}],
                'nextCursor': None}

    # -- threads ------------------------------------------------------------
    def _arquivo(self, cwd):
        pasta = Path(cwd or '').resolve()
        conversas = self.root / 'conversas'
        if pasta.parent.parent != conversas or pasta.name != 'workspace':
            raise ErroIA('O workspace da thread deve ficar em conversas/<id>/workspace.')
        return pasta.parent / HISTORICO

    def _preparar(self, thread, params):
        thread.instrucoes = params.get('developerInstructions') or ''
        thread.modelo = params.get('model') or ler_inferencia(self.root).modelo
        with self.lock:
            self.threads[thread.id] = thread
        return {'thread': {'id': thread.id}, 'model': thread.modelo}

    def _iniciar(self, params):
        arquivo = self._arquivo(params.get('cwd'))
        ferramentas = [{'name': t['name'], 'description': t.get('description', ''),
                        'parameters': t.get('inputSchema') or {'type': 'object', 'properties': {}}}
                       for t in params.get('dynamicTools') or []]
        thread = _Thread(uuid.uuid4().hex, arquivo, ferramentas, provedor=ler_inferencia(self.root).provedor)
        thread.persistir()
        return self._preparar(thread, params)

    def _retomar(self, params):
        arquivo = self._arquivo(params.get('cwd'))
        with self.lock:
            existente = self.threads.get(params.get('threadId'))
        if existente is not None and existente.arquivo == arquivo:
            # Same process: keep the live object so a cancelled worker cannot overwrite a newer history.
            self._mesmo_provedor(existente.provedor)
            self._aparar_turno_incompleto(existente)
            return self._preparar(existente, params)
        try:  # CORRENTE: damaged by a power loss, its last closing copy (comum.ler_corrente)
            dados, _ = comum.ler_corrente(arquivo)
        except FileNotFoundError as exc:
            raise ErroIA('Esta conversa não tem histórico da integração de API (foi criada com a integração '
                         'anterior ou o histórico se perdeu). Abra uma nova conversa.') from exc
        except (OSError, ValueError) as exc:
            raise ErroIA('Não foi possível ler o histórico desta conversa na API.') from exc
        if dados.get('thread') != params.get('threadId'):
            raise ErroIA('O histórico da conversa não corresponde à thread solicitada.')
        atual = self._mesmo_provedor(dados.get('provedor'))
        thread = _Thread(dados['thread'], arquivo, dados.get('ferramentas') or [], dados.get('mensagens') or [],
                         provedor=atual, janela=_janela_gravada(dados.get('janela')))
        self._aparar_turno_incompleto(thread)
        return self._preparar(thread, params)

    def _aparar_turno_incompleto(self, thread):
        """Resuming after a failure: drop trailing user prompts that never got a reply.

        A turn that failed before the provider answered leaves its prompt at the end of the history;
        the retry sends the prompt again, and two consecutive user messages are not a valid history."""
        with self.lock:
            if thread.turno is not None or not thread.ocioso.is_set():
                return
            while thread.mensagens and thread.mensagens[-1].get('papel') == 'usuario':
                thread.mensagens.pop()
            thread.persistir()

    def _mesmo_provedor(self, provedor_da_conversa):
        atual = ler_inferencia(self.root).provedor
        if provedor_da_conversa != atual:
            raise ErroIA(f'Esta conversa foi iniciada com o provedor {provedor_da_conversa}; a configuração '
                         f'atual usa {atual}. Abra uma nova conversa para trocar de provedor.')
        return atual

    def _thread(self, identifier):
        with self.lock:
            thread = self.threads.get(identifier)
        if thread is None:
            raise ErroIA('Thread desconhecida; inicie ou retome a conversa.')
        return thread

    # -- turns --------------------------------------------------------------
    def _turno(self, params):
        thread = self._thread(params.get('threadId'))
        texto = '\n'.join(item.get('text', '') for item in params.get('input') or [] if item.get('type') == 'text')
        modelo = params.get('model')
        if modelo is not None:  # the model of the stage, frozen in the conversation: still one of the installation's list
            import custo
            if thread.provedor != 'anthropic':
                raise ErroIA('Modelo por etapa só com a Anthropic; esta conversa usa um modelo só.', codigo='modelo')
            if not isinstance(modelo, str) or not modelo.strip():
                raise ErroIA('Modelo da etapa inválido.')
            try:
                custo.conferir_modelo(self.root, thread.provedor, modelo)
            except ValueError as exc:
                raise ErroIA(str(exc), codigo='modelo') from exc
        janela = params.get('janela')  # front 3, (a'): the key of the turn's window, when the conversation froze one
        if janela is not None and (not isinstance(janela, str) or not janela.strip() or len(janela) > 200):
            raise ErroIA('Janela de contexto do turno inválida.')
        esforco = params.get('esforco')  # front 2: the effort of the stage's attempt, frozen in the conversation (Anthropic)
        if esforco is not None and (thread.provedor != 'anthropic' or esforco not in NIVEIS_DE_ESFORCO):
            raise ErroIA('Esforço da etapa inválido para esta conversa.')
        poda = params.get('poda')  # leva 2, (h): the pruning of the turn's window, when the conversation froze one
        if poda is not None:
            try:
                poda = poda_por_etapa(poda)
            except ValueError:
                poda = ()
            if not poda or janela is None:
                raise ErroIA('Poda de contexto do turno inválida.')
        teto_da_poda = params.get('teto_da_poda', False)  # (A): the ceiling, only in the turn that asks for it (the search)
        if type(teto_da_poda) is not bool or (teto_da_poda and not poda):
            raise ErroIA('Teto da poda do turno inválido.')
        with self.lock:
            if thread.turno is not None and not thread.cancelar.is_set():
                raise ErroIA('Já há um turno em andamento nesta conversa.')
        # A cancelled worker may still be inside a provider call; never run two workers on one history.
        if not thread.ocioso.wait(ESPERA_ENCERRAMENTO):
            raise ErroIA('O turno anterior ainda está sendo encerrado pela API. Tente novamente em instantes.',
                         codigo='ocupado')
        with self.lock:
            # Checked again under the lock where the turn starts, the one close() takes to mark the server closed: a turn
            # asked before the close, waiting above for the cancelled one to end, used to start after close() returned, with
            # ``cancelar`` cleared below. Its call to the provider went on with nobody to hear its events, so its usage never
            # reached the Mesa (R1 of the Coruja on 7381d6e3). Either the turn starts before the close, and close() cancels it
            # and waits for it, or it is refused here.
            if self.closed:
                raise ErroIA('Conexão com a API encerrada. Tente novamente.', codigo='conexao')
            if thread.turno is not None or not thread.ocioso.is_set():
                raise ErroIA('Já há um turno em andamento nesta conversa.')
            turno = uuid.uuid4().hex
            thread.turno = turno
            thread.redacao = self._redacao(params)
            thread.modelo_do_turno = modelo
            thread.esforco_do_turno = esforco
            thread.poda_do_turno = poda or None
            thread.teto_da_poda = teto_da_poda
            thread.ocioso.clear()
            thread.cancelar.clear()
            thread.definir_janela(janela)
            thread.mensagens.append({'papel': 'usuario', 'texto': texto})
        trabalhador = threading.Thread(target=self._executar, args=(thread, turno), daemon=True)
        thread.trabalhador = trabalhador
        trabalhador.start()
        return {'turn': {'id': turno, 'status': 'inProgress'}}

    def _interromper(self, params):
        thread = self._thread(params.get('threadId'))
        with self.lock:
            if params.get('turnId') and params['turnId'] != thread.turno:
                return {}  # late interrupt for a finished turn must not cancel a newer one
            thread.cancelar.set()
        with self.lock:
            pendentes = [a for k, a in self.pendentes.items() if k.startswith(thread.id)]
        for answer in pendentes:
            try:
                answer.put_nowait({'error': {'message': 'Interrompido.'}})
            except queue.Full:
                pass
        return {}

    def _emitir(self, method, thread, **params):
        if self.closed:
            return
        try:
            self.callback({'method': method, 'params': {'threadId': thread.id, **params}})
        except Exception:  # noqa: BLE001 - a backend recording failure must not stall the provider turn
            pass

    def _avisar_poda(self, thread, turno, podados):
        """(3) of the Tranca on bfe01d82: the backend hears of the pruning before the call. N1 of the Tranca on b7e67331:
        unlike any other notice (_emitir), one the backend fails to take stops the turn, before the call, with an error the
        conversation resumes from. Swallowed, the readings that left went on counting as reopened, and the question ended
        with no refusal and no line in the log."""
        if self.closed:
            raise ErroIA('Conexão com a API encerrada. Tente novamente.', codigo='conexao')
        try:
            self.callback({'method': EVENTO_DA_PODA, 'params': {'threadId': thread.id, 'turnId': turno, 'callIds': podados}})
        except Exception as exc:  # noqa: BLE001 - whatever the backend raised, the call does not go
            # The type only: the text of an exception may carry a path (SEG-06).
            log.error('Aviso da poda não tratado na janela %s (%s): a etapa para, retomável.', thread.janela['chave'][:200],
                      type(exc).__name__)
            raise ErroIA(PODA_SEM_AVISO, codigo='poda') from exc

    def _executar(self, thread, turno):
        status, erro = 'completed', None
        try:
            self._emitir('turn/started', thread, turn={'id': turno})
            status = self._laco(thread, turno)
        except ErroIA as exc:
            status, erro = 'failed', {'message': seguro(exc), 'codexErrorInfo': exc.codigo}
            if exc.codigo in ('recusa', 'filtro'):  # item 13, camada e: what the screen's "Detalhes" shows of a refusal
                erro.update({k: seguro(v)[:80] for k, v in (('provedor', thread.provedor),
                             ('modelo', exc.modelo or thread.modelo_do_turno or thread.modelo), ('motivo', exc.motivo))
                             if isinstance(v, str) and v})
        except Exception as exc:  # provider SDK bugs must not leave the turn hanging
            status, erro = 'failed', {'message': 'Falha inesperada na API: ' + seguro(exc), 'codexErrorInfo': None}
        try:
            self._fechar_chamadas(thread)
            for mensagem in thread.mensagens:
                if mensagem.get('imagens'):
                    mensagem['imagens'] = []
            thread.persistir()
        except Exception as exc:  # noqa: BLE001 - reported to the backend as a failed turn
            status, erro = 'failed', {'message': 'Falha ao salvar o histórico da conversa: ' + seguro(exc),
                                      'codexErrorInfo': 'historico'}
        finally:
            with self.lock:
                thread.turno = None
            turn = {'id': turno, 'status': status}
            if erro:
                turn['error'] = erro
            self._emitir('turn/completed', thread, turn=turn)
            thread.ocioso.set()

    def _laco(self, thread, turno):
        inferencia = ler_inferencia(self.root)
        chave, propria = self._chave_e_origem(inferencia.provedor, thread.redacao)
        if not chave:
            raise ErroIA(f'Chave de API ausente para {inferencia.provedor}: cole a chave em Perguntar à IA › '
                         f'Conexão e opções, ou defina {CHAVES[inferencia.provedor]} no ambiente do servidor.',
                         codigo='autenticacao')
        provedor = self.criar_provedor(inferencia, chave)
        teto = inferencia.max_tokens
        for passo in range(MAX_PASSOS):
            if thread.cancelar.is_set():
                return 'interrupted'
            item = f'{turno}-{passo}'
            modelo = thread.modelo_do_turno or thread.modelo
            podados = self._podar_resultados(thread)
            if podados:
                log.info('Poda na janela %s: %d resultado(s) antigo(s) fora do contexto.', thread.janela['chave'][:200],
                         len(podados))
                # Before the call: what it answers (a review's guardar) is checked without the readings that left.
                self._avisar_poda(thread, turno, podados)
            caracteres = _caracteres(thread)
            # Only Anthropic takes it. N1 of the Agulha on e2df2378: the Mesa may switch the provider in the middle of a
            # question whose conversation froze an effort; the provider in use then goes without it, as ler_inferencia
            # leaves it out of any other provider, instead of failing the turn with the argument it does not know.
            esforco = ({'esforco': thread.esforco_do_turno}
                       if thread.esforco_do_turno and inferencia.provedor == 'anthropic' else {})
            try:
                resposta = provedor.gerar(
                    modelo=modelo, instrucoes=thread.instrucoes, historico=thread.contexto(),
                    ferramentas=thread.ferramentas, max_tokens=teto,
                    ao_texto=lambda delta, item=item: self._emitir('item/agentMessage/delta', thread,
                                                                    itemId=item, delta=delta),
                    cancelado=thread.cancelar.is_set, **esforco)
            except ErroIA as erro:
                # A truncated or refused answer was billed all the same: its usage is recorded once, then the same
                # error goes up (same message, same code). Nothing is appended to the history.
                self._registrar_uso_do_erro(thread, turno, erro, propria)
                if erro.codigo != 'max_tokens':
                    raise
                # C1: cut at the output ceiling. Below the default (an installation that kept 16000), the same call is
                # asked once more at the default, after its usage went through the Mesa's ceilings above (a ceiling
                # reached cancels the turn, and nothing is asked); only the cut call, with the same prompt, never the whole
                # stage. At the default or above, nothing is repeated: the journalist reads the sentence and may try again.
                repetir = teto < MAX_TOKENS_PADRAO <= SAIDA_MAXIMA.get(modelo, 0)
                log.warning('Resposta cortada no teto de saída: modelo %s, max_tokens %d. O teto é max_tokens_saida em '
                            'configuracao.json (padrão %d)%s.', seguro(modelo)[:100], teto, MAX_TOKENS_PADRAO,
                            '; a chamada sai de novo uma vez com o padrão' if repetir else '; sem repetição')
                # A ceiling reached by that usage interrupts the turn from a thread of its own (Conversas._uso): the
                # repetition waits a moment for it, and a call that still starts is cut at its first event (``cancelado``).
                if not repetir or thread.cancelar.wait(ESPERA_REPETICAO):
                    raise
                self._emitir('item/discarded', thread, turnId=turno, itemId=item)  # what of it streamed leaves the screen
                teto = MAX_TOKENS_PADRAO  # the rest of the turn keeps it: one repetition per turn at most
                continue
            prompt = 0 if resposta.uso_parcial or resposta.uso_desconhecido else entrada_total_do_uso(resposta.uso)
            if prompt:  # (h): what the next call's prompt is measured from
                thread.ultimo_prompt, thread.caracteres_do_ultimo = prompt, caracteres
            chamadas = [dict(c) for c in resposta.chamadas]
            mensagem = {'papel': 'assistente', 'texto': resposta.texto}
            if chamadas:
                mensagem['chamadas'] = chamadas
            if resposta.opaco:
                mensagem['opaco'] = [dict(item) for item in resposta.opaco]
            thread.mensagens.append(mensagem)
            if resposta.texto:
                self._emitir('item/completed', thread, item={'type': 'agentMessage', 'id': item,
                                                             'text': resposta.texto})
            self._emitir_uso(thread, turno, resposta.uso, resposta.modelo, propria,
                             parcial=resposta.uso_parcial, desconhecido=resposta.uso_desconhecido, estimado=resposta.uso_estimado)
            if thread.cancelar.is_set():
                return 'interrupted'
            if not chamadas:
                return 'completed'
            for chamada in chamadas:
                if thread.cancelar.is_set():
                    return 'interrupted'
                resposta_da_ferramenta, fecho = self._ferramenta(thread, turno, chamada)
                thread.mensagens.append(resposta_da_ferramenta)
                self._podar_imagens(thread)
                if fecho:  # the backend accepted a stage with this call: its closing point reaches the history now (N4)
                    try:
                        thread.fechar_no_meio_do_turno()
                    except OSError as exc:  # the turn goes on; the end of the turn writes the history again
                        log.warning('Cópia do histórico não gravada na etapa aceita: %s', seguro(exc))
        raise ErroIA(f'Limite de {MAX_PASSOS} passos por etapa atingido sem resposta final.', codigo='passos')

    def _emitir_uso(self, thread, turno, uso, modelo, propria, *, parcial=False, desconhecido=False, recusa_sem_custo=None,
                    estimado=None):
        """Which key paid this call: the Mesa puts its cost on the newsroom's own entry or on the service's quota.
        ``usoParcial`` / ``usoDesconhecido`` only appear when true: a call whose usage is a lower bound, or not
        reported, is recorded as such and never priced as if it were exact. Without the model the provider reports, the
        model of the turn (the stage's, step 4), else the conversation's: a call that fails is priced at the model it went to.
        ``estimado`` (P94): the provider reported nothing but the call is counted by this estimate; the event carries
        ``usoEstimado`` and never ``usoDesconhecido`` or a real usage. The event has the estimate as all full input: what the
        call finds cached is taken by ``Conversas._uso`` from the last real ``api_uso`` recorded in the conversation, which
        survives a restart of the server."""
        extras = {}
        if desconhecido and estimado:
            uso, desconhecido = uso_da_estimativa(estimado), False  # all full input: the cache split is made where the records are (Conversas._uso)
            extras['usoEstimado'] = True
        if parcial:
            extras['usoParcial'] = True
        if desconhecido:
            extras['usoDesconhecido'] = True
        if recusa_sem_custo:
            extras['recusaSemCusto'] = recusa_sem_custo
        self._emitir('item/usage', thread, turnId=turno, uso=dict(uso or {}),
                     modelo=modelo or thread.modelo_do_turno or thread.modelo,
                     chavePropria=propria, **extras)

    def _registrar_uso_do_erro(self, thread, turno, erro, propria):
        if erro.uso is None and not erro.uso_desconhecido and not erro.recusa_sem_custo:
            return  # the failure came before any answer: nothing was billed to record
        self._emitir_uso(thread, turno, erro.uso, erro.modelo, propria, parcial=erro.uso_parcial,
                         desconhecido=erro.uso_desconhecido, recusa_sem_custo=erro.recusa_sem_custo, estimado=erro.uso_estimado)

    def _ferramenta(self, thread, turno, chamada):
        chave = f'{thread.id}:{uuid.uuid4().hex}'
        answer = queue.Queue(maxsize=1)
        with self.lock:
            self.pendentes[chave] = answer
        try:
            if self.closed or thread.cancelar.is_set():
                # Checked after registration so close()/interrupt cannot slip between check and wait.
                message = {'error': {'message': 'Interrompido.'}}
            else:
                try:
                    self.callback({'id': chave, 'method': 'item/tool/call', 'params': {
                        'threadId': thread.id, 'turnId': turno, 'callId': chamada['id'],
                        'tool': chamada['nome'], 'arguments': chamada['argumentos']}})
                    message = answer.get(timeout=ESPERA_FERRAMENTA)
                except queue.Empty:
                    message = {'error': {'message': 'A ferramenta não respondeu a tempo.'}}
                except Exception as exc:  # noqa: BLE001 - the model gets the failure as a tool error
                    message = {'error': {'message': 'Falha ao executar a ferramenta: ' + seguro(exc)}}
        finally:
            with self.lock:
                self.pendentes.pop(chave, None)
        if 'error' in message:
            return {'papel': 'ferramenta', 'id': chamada['id'], 'texto': seguro(message['error'].get('message')),
                    'erro': True, 'imagens': []}, False
        result = message.get('result') or {}
        textos, imagens = [], []
        for item in result.get('contentItems') or []:
            if item.get('type') == 'inputText':
                textos.append(item.get('text', ''))
            elif item.get('type') == 'inputImage' and (imagem := _imagem(item.get('imageUrl'))):
                imagens.append(imagem)
        mensagem = {'papel': 'ferramenta', 'id': chamada['id'], 'texto': '\n'.join(textos),
                    'erro': not result.get('success', False), 'imagens': imagens}
        toco = result.get('toco')  # leva 2, (h): the line that takes its place if its window is pruned; never with an image
        if thread.poda_do_turno and isinstance(toco, str) and toco.strip() and not imagens and not mensagem['erro']:
            mensagem['toco'] = toco[:LIMITE_TOCO]
            fonte = result.get('fonte')  # the source it read, whole once a refusal of the turn names it
            if isinstance(fonte, str) and fonte.strip():
                mensagem['fonte'] = fonte[:LIMITE_FONTE]
        pedidas = result.get('manter_fontes')  # the sources a refusal asks to keep (codex_apuracao._pede_as_fontes)
        if thread.poda_do_turno and isinstance(pedidas, list):
            fontes = list(dict.fromkeys(f[:LIMITE_FONTE] for f in pedidas if isinstance(f, str) and f.strip()))
            if fontes:
                mensagem['manter_fontes'] = fontes[:LIMITE_FONTES]
        return mensagem, result.get('fecho') is True

    @staticmethod
    def _podar_imagens(thread):
        """Keep only the most recent page images in the context sent to the provider (cost and size cap). With the window
        of context (front 3), none leaves until the turn holds more than MAX_IMAGENS_JANELA; then the oldest leave at once,
        down to MAX_IMAGENS_CONTEXTO: an earlier message is edited once for several images, never at each new one. Only
        the turn running has images: its end takes them all (_executar)."""
        com_imagem = [m for m in thread.mensagens if m.get('imagens')]
        if thread.janela is not None and len(com_imagem) <= MAX_IMAGENS_JANELA:
            return
        for mensagem in com_imagem[:-MAX_IMAGENS_CONTEXTO]:
            mensagem['imagens'] = []
            mensagem['texto'] = (mensagem.get('texto') or '') + \
                '\n[imagem retirada do contexto para limitar o tamanho; releia a página se precisar dela]'

    @staticmethod
    def _podar_resultados(thread):
        """Leva 2, (h): in the window of a turn that prunes (the busca's and the review's, codex_apuracao), when the prompt
        about to go passes the trigger, every result asked more than ``manter`` calls ago that came with the line to take
        its place (``toco``: buscar, ler and texto, never a result with an image, left to _podar_imagens) gives way to that
        line, all of them at once. Nothing else is edited until the prompt passes the trigger again: the prefix stays the
        same from one call to the next (the provider's cache), as with the images. The prompt about to go is the last call's,
        grown by the characters added since, at that call's tokens per character. The results of the last ``manter``
        calls stay whole, so a result the model has not seen yet, from the last call, never leaves. The ceiling, in a turn
        that asks for it (``teto_da_poda``: the search's): if the prompt about to go still passes TETO_DA_PODA (or the
        trigger, when higher) after that, every result of those calls the model has already seen leaves too, all of them at
        once; the last call's never do. In the same firing, the
        old refused deliveries give way to their line (_retirar_entregas_recusadas, G1). Once a result of the turn running
        asks to keep sources (``manter_fontes``: every one the delivery the review's guardar refused depends on, linked
        sources and new evidences, codex_apuracao._pede_as_fontes), a result of this turn that read one of them
        (``fonte``) stays whole while it is that source's most recent whole reading, above the ceiling too; an older one
        of a source read again still leaves, and so does a reading of a source no request of the turn names. Both are
        read from the window's messages, which the disk keeps, at each firing: nothing of it lives only in memory. A
        request or a reading of a turn before (another attempt of the stage, a retry, a resumed stage, whose count of
        the readings the backend may have started anew: (b) of the Agulha on 1780a4da) changes nothing, and that reading
        leaves as any other. Returns the ids of the calls whose results left (EVENTO_DA_PODA)."""
        if not thread.poda_do_turno or thread.janela is None or not thread.ultimo_prompt or not thread.caracteres_do_ultimo:
            return []
        gatilho, manter = thread.poda_do_turno
        contexto = thread.contexto()
        if thread.ultimo_prompt * _caracteres(thread, contexto) / thread.caracteres_do_ultimo <= gatilho:
            return []
        retiradas = _retirar_entregas_recusadas(contexto, thread.ferramentas)
        if retiradas:
            log.info('Poda na janela %s: %d entrega(s) recusada(s) antiga(s) fora do contexto.', thread.janela['chave'][:200],
                     retiradas)
        respostas = [i for i, mensagem in enumerate(contexto) if mensagem.get('papel') == 'assistente']
        if not respostas:
            return []
        turno = max((i for i, mensagem in enumerate(contexto) if mensagem.get('papel') == 'usuario'), default=0)
        # The sources the turn's requests name (the turn's prompt is its only user message); another shape names none.
        guardar = {f for m in contexto[turno:] if isinstance(m.get('manter_fontes'), list)
                   for f in m['manter_fontes'] if isinstance(f, str)}

        def podavel(posicao):
            mensagem = contexto[posicao]
            return (mensagem.get('papel') == 'ferramenta' and mensagem.get('toco') and not mensagem.get('imagens')
                    and not (posicao > turno and mensagem.get('fonte') in guardar
                             and _ultima_inteira_da_fonte(contexto, posicao)))
        podados = []
        protegidas = respostas[-manter] if len(respostas) >= manter else 0
        for posicao in range(protegidas):
            if podavel(posicao):
                contexto[posicao]['texto'] = contexto[posicao].pop('toco')
                podados.append(contexto[posicao].get('id'))
        # The ceiling: every seen result of the protected calls at once, when the prompt about to go still passes it.
        teto = max(TETO_DA_PODA, gatilho)
        if thread.teto_da_poda and thread.ultimo_prompt * _caracteres(thread, contexto) / thread.caracteres_do_ultimo > teto:
            pelo_teto = [posicao for posicao in range(protegidas, respostas[-1]) if podavel(posicao)]
            for posicao in pelo_teto:
                contexto[posicao]['texto'] = contexto[posicao].pop('toco')
                podados.append(contexto[posicao].get('id'))
            if pelo_teto:
                log.info('Poda na janela %s: %d resultado(s) já visto(s) fora pelo teto de %d tokens.',
                         thread.janela['chave'][:200], len(pelo_teto), teto)
        return podados

    @staticmethod
    def _fechar_chamadas(thread):
        """Every requested call gets a result, so the next turn is a valid provider history."""
        thread.mensagens[:] = _com_chamadas_fechadas(thread.mensagens)
