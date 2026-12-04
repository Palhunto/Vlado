"""Custo das perguntas em dinheiro (CUS-01, CUS-03): preço por tipo de token, cota mensal em reais.

**Preço.** ``precos_modelos.json`` (versionado, com data e fonte) dá, por provedor e modelo, o
preço em dólar por milhão de tokens de cada tipo: entrada sem cache, leitura de cache, saída (o
raciocínio é cobrado como saída) e escrita de cache por validade, cada provedor com as suas
(``cache_escrita_5m`` e ``_1h`` na Anthropic, ``cache_escrita_30m`` e ``_12h`` na OpenAI). Os
adaptadores (``provedor_*``) entregam o uso de cada chamada já separado nesses tipos. Escrita de
uma validade que o modelo não tem na tabela é contada pela escrita mais cara dele (ou da tabela),
com ``preco_estimado``. Modelo da Anthropic só é permitido com
preço na tabela. Modelo da OpenAI pode ser permitido sem preço (decisão do dono, 2026-11-21): é
contado pelo preço mais alto da tabela em cada tipo de token, com ``preco_estimado`` no registro e
aviso no log; nenhum gasto fica sem conta. O dono acrescenta o modelo da OpenAI em
``configuracao.json`` → ``"orcamento"`` → ``"modelos_permitidos"`` (a lista substitui a padrão:
repita nela os modelos da Anthropic que quiser manter).

**Cota (contrato de contas, 8.5).** Três tetos mensais em reais, mais o do painel do provedor:
da pessoa (o próprio, definido pelo dono; sem ele, o padrão de cada pessoa da redação; sem esse,
``mensal_por_conta_brl``), da redação (``cota_mensal_brl``, definido pelo operador; sem ele,
``mensal_organizacao_brl``) e da instalação (``mensal_instalacao_brl``, a soma que o serviço aceita
pagar; ``null`` deixa só os outros dois). ``chaves_orcamento`` é o ponto único que diz de quem é o
gasto: a conta e a redação dela, lida do armazenamento de contas (``acesso``); sem contas (modo
local), conta desconhecida ou a redação inicial, ``instalacao`` (a redação inicial herdou o que era
da instalação, e a chave do registro não muda). Os tetos vêm de ``acesso.tetos_de_custo``. O gasto
de cada chamada é convertido pelo câmbio do momento e somado em ``ajustes/gasto_mensal.json``, em
milionésimos de real, na conta e na redação; o da instalação é a soma das redações. O mês é o do
calendário em UTC. Uma pergunta é recusada antes de começar quando o saldo não cobre a estimativa
mínima, e interrompida quando o gasto passa de um teto. Quem vê número: a pessoa, o próprio gasto
sempre; o da redação, só quem a rota diz que vê (``ve_redacao``, o dono); o da instalação, ninguém.
A frase de um teto atingido no meio da pergunta vai para a conversa, que os colegas da apuração leem:
nunca leva número (``estouro``); os números ficam na barra e na recusa direta.

**Chave própria da redação (contrato 8.5).** Uma pergunta feita com a chave que a redação cadastrou
(``segredos``) não é paga pelo serviço: o gasto cai na pessoa (o teto dela continua valendo, como
definido, sem o limite da cota da redação) e num lançamento separado da redação
(``chaves_proprias``, e a parte de cada pessoa em ``chaves_proprias_contas``), fora da cota paga
pelo serviço e fora da soma da instalação. A barra da cota e a tela Equipe mostram esse lançamento num
campo à parte (P40): a pessoa, o próprio; o dono, também o da redação.

**Gasto sem redação própria.** O gasto sem conta (modo local, ou uma chamada sem conta) e o gasto já
gravado antes desta versão ficam na chave ``instalacao``, a da redação inicial: contam para o teto e a
barra dela e para a soma da instalação, e nunca são redistribuídos. No mês da atualização, se outra
redação já tiver gastado antes dela (só se as contas tiverem rodado sem esta versão), esse gasto fica
somado ao da redação inicial até o mês virar, e o dono da redação inicial o vê na barra dela.

**Registro.** Cada gravação do gasto também atualiza uma cópia anterior
(``gasto_mensal.anterior.json``). Registro ilegível, ou com um mês danificado (campo ausente ou de
tipo errado), é lido da cópia; sem cópia legível, a cota é tratada como esgotada, com aviso no
log, nunca como zero gasto. O custo de uma chamada que não pôde ser gravado fica em memória e é
somado na primeira gravação que funcionar. Se o gasto não puder ser gravado
(disco cheio, permissão) ou calculado, a pergunta em curso para antes da próxima chamada, e
nenhuma pergunta começa até o registro voltar a gravar (a recusa antes de começar confere a
gravação).

**Um lugar só para os valores.** ``precos_modelos.json`` também traz o câmbio (``cambio``) e os
padrões do orçamento (``orcamento_padrao``): ``mensal_por_conta_brl``, ``mensal_organizacao_brl``,
``estimativa_minima_tokens`` (entrada e saída de uma pergunta curta, ao preço do modelo),
``execucoes_simultaneas_por_conta``, ``execucoes_simultaneas_por_organizacao`` (de cada redação nos
modos com contas; ``null``, o padrão, deixa só o total), ``execucoes_simultaneas`` (o total da
instalação), ``mensal_instalacao_brl`` e ``modelos_permitidos``. Cada um
pode ser sobreposto na instalação por ``configuracao.json`` → ``"orcamento"``, que aceita também
``cambio_brl_por_usd``.
Nenhuma chamada de modelo nem de rede.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
import json
import math
import re
from pathlib import Path
import threading

import logging

from cadastrar_documentos import _atomico
from comum import ROOT, ler_json, trava_arquivo

TABELA = 'precos_modelos.json'
# Usage kinds with a fixed price key; cache writes are 'cache_escrita_<validity>' in both (5m, 1h, 30m, 12h...).
TIPOS = ('entrada_sem_cache', 'cache_leitura', 'saida')
PRECO_DE = {'entrada_sem_cache': 'entrada', 'cache_leitura': 'cache_leitura', 'saida': 'saida'}
ESCRITA = re.compile(r'cache_escrita_\d+[mh]')
# A model priced in two tiers (Claude Haiku 5.5) has, besides its prices, the prices of the high tier and where it starts: a
# call whose prompt (all its input: uncached, cache reads and cache writes) passes ``acima_de_tokens_prompt`` pays the high
# tier in everything, the output included.
FAIXA_ALTA = 'faixa_alta'
LIMITE_FAIXA = 'acima_de_tokens_prompt'
CHAVES_ORCAMENTO = ('mensal_por_conta_brl', 'mensal_organizacao_brl', 'mensal_instalacao_brl',
                    'estimativa_minima_tokens', 'execucoes_simultaneas_por_conta',
                    'execucoes_simultaneas_por_organizacao', 'execucoes_simultaneas', 'modelos_permitidos')
# The estimate by prices: the calls of the ruler's typical question and the safety margin of its high end; without the
# profile (``perfil_estimativa`` null), the older typical question (``estimativa_tipica_tokens``).
OPCIONAIS_ORCAMENTO = ('estimativa_tipica_tokens', 'perfil_estimativa', 'margem_estimativa')
# The shortest cache write each provider lists: what a question writes (Anthropic 5 minutes, OpenAI 30 minutes).
ESCRITAS_CURTAS = ('cache_escrita_5m', 'cache_escrita_30m')
# Ledger key of the local mode and of the installation's first newsroom (it inherited the installation's spend).
ORGANIZACAO = 'instalacao'
CONTA_LOCAL = 'local'  # the single operator of the local mode
MICRO = Decimal(1_000_000)
MESES_GUARDADOS = 12
# The month's entries, apart, of what is an estimate (P94): the same keys as the spend groups, only where there is one.
GRUPOS_ESTIMADOS = ('estimado_contas', 'estimado_organizacoes', 'estimado_chaves_proprias', 'estimado_chaves_proprias_contas')
# Costs whose write failed (R1): {(data folder, month, account key): micro-reais}, added at the next write.
_PENDENTES = {}
SEM_PRECO = 'openai'  # the only provider whose models may be allowed without a price (estimated)
_TRAVA = threading.Lock()
log = logging.getLogger('vlado.custo')


class CotaEsgotada(ValueError):
    """The month's quota does not cover the question (W11 'limite' block)."""


class GastoSemRegistro(CotaEsgotada):
    """The month's spend cannot be read or recorded: no question spends until it can (R1, R2)."""


MENSAGEM_ILEGIVEL = ('O registro do gasto do mês está ilegível (ajustes/gasto_mensal.json, sem cópia anterior '
                     'legível): a cota foi tratada como esgotada até o administrador da instalação recuperá-lo. '
                     'Documentos, conferência e caderno seguem funcionando.')
MENSAGEM_SEM_GRAVAR = ('O gasto do mês não pode ser registrado agora (disco cheio ou sem permissão em ajustes/): '
                       'nenhuma pergunta é feita até o registro voltar a gravar; o que já foi concluído foi '
                       'preservado. Documentos, conferência e caderno seguem funcionando; avise o administrador '
                       'da instalação.')
MENSAGEM_SEM_CALCULO = ('O gasto do mês não pode ser registrado agora: o custo da última chamada não pôde ser '
                        'calculado (tabela de preços ilegível?). A pergunta foi interrompida para nenhum gasto ficar '
                        'sem conta; o que já foi concluído foi preservado. Avise o administrador da instalação.')


# --- configuração ------------------------------------------------------------------------------

def _numero_positivo(valor, nome):
    if type(valor) not in (int, float) or isinstance(valor, bool) or not valor > 0:
        raise ValueError(f'orcamento.{nome} em configuracao.json deve ser um número positivo.')
    return valor


def _inteiro_positivo(valor, nome):
    if type(valor) is not int or valor < 1:
        raise ValueError(f'orcamento.{nome} em configuracao.json deve ser um inteiro positivo.')
    return valor


def _precos_validos(preco) -> bool:
    return (isinstance(preco, dict) and set(PRECO_DE.values()) <= set(preco)
            and all(k in PRECO_DE.values() or ESCRITA.fullmatch(k) for k in preco)
            and all(type(v) in (int, float) and not isinstance(v, bool) and v >= 0 for v in preco.values()))


def tabela_precos(root) -> dict:
    """The versioned price table (the data folder's copy wins, else the project's). Validated."""
    caminho = Path(root) / TABELA
    if not caminho.is_file():
        caminho = ROOT / TABELA
    try:
        tabela = ler_json(caminho)
    except (OSError, ValueError) as exc:
        raise ValueError(f'{TABELA} ilegível; sem a tabela de preços nenhuma pergunta é feita.') from exc
    modelos = tabela.get('modelos') if isinstance(tabela, dict) else None
    if not isinstance(modelos, dict) or not tabela.get('vigente_em'):
        raise ValueError(f'{TABELA} deve ter "vigente_em" e "modelos" por provedor.')
    for provedor, lista in modelos.items():
        if not isinstance(lista, dict):
            raise ValueError(f'{TABELA}: "modelos.{provedor}" deve ser um objeto.')
        for modelo, preco in lista.items():
            base = {k: v for k, v in preco.items() if k != FAIXA_ALTA} if isinstance(preco, dict) else None
            if not _precos_validos(base):
                raise ValueError(f'{TABELA}: preço de {modelo} precisa de entrada, cache_leitura e saida, mais '
                                 'cache_escrita_<validade> (5m, 1h, 30m, 12h...), em dólar por milhão de tokens.')
            if FAIXA_ALTA in preco:
                alta = preco[FAIXA_ALTA]
                limite = alta.get(LIMITE_FAIXA) if isinstance(alta, dict) else None
                precos_altos = {k: v for k, v in alta.items() if k != LIMITE_FAIXA} if isinstance(alta, dict) else None
                if (type(limite) is not int or limite <= 0 or not _precos_validos(precos_altos)
                        or set(precos_altos) != set(base)):
                    raise ValueError(f'{TABELA}: a faixa_alta de {modelo} precisa de {LIMITE_FAIXA} (inteiro positivo) e '
                                     'dos mesmos tipos de preço da faixa de baixo.')
    cambio = (tabela.get('cambio') or {}).get('brl_por_usd')
    if type(cambio) not in (int, float) or isinstance(cambio, bool) or not cambio > 0:
        raise ValueError(f'{TABELA}: "cambio.brl_por_usd" deve ser um número positivo.')
    return tabela


def ler_orcamento(root) -> dict:
    """``orcamento`` of configuracao.json over the table's ``orcamento_padrao``, validated."""
    padrao = tabela_precos(root).get('orcamento_padrao')
    padrao = {k: v for k, v in padrao.items() if k != 'provisorio'} if isinstance(padrao, dict) else None
    if padrao is None or set(padrao) - set(OPCIONAIS_ORCAMENTO) != set(CHAVES_ORCAMENTO):
        raise ValueError(f'{TABELA}: "orcamento_padrao" deve ter ' + ', '.join(CHAVES_ORCAMENTO) + '.')
    try:
        config = ler_json(Path(root) / 'configuracao.json')
    except (OSError, ValueError) as exc:
        raise ValueError('configuracao.json ilegível; não foi possível ler o orçamento.') from exc
    valores = (config or {}).get('orcamento', {}) if isinstance(config, dict) else None
    aceitas = (*CHAVES_ORCAMENTO, *OPCIONAIS_ORCAMENTO, 'cambio_brl_por_usd')
    if not isinstance(valores, dict) or set(valores) - set(aceitas):
        raise ValueError('"orcamento" em configuracao.json aceita só ' + ', '.join(aceitas) + '.')
    resultado = {'cambio_brl_por_usd': None, **padrao, **valores}
    for nome in ('mensal_por_conta_brl', 'mensal_organizacao_brl'):
        _numero_positivo(resultado[nome], nome)
    if resultado['mensal_instalacao_brl'] is not None:  # null: no ceiling of the installation above the newsrooms'
        _numero_positivo(resultado['mensal_instalacao_brl'], 'mensal_instalacao_brl')
    if resultado['cambio_brl_por_usd'] is not None:
        _numero_positivo(resultado['cambio_brl_por_usd'], 'cambio_brl_por_usd')
    for nome in ('execucoes_simultaneas_por_conta', 'execucoes_simultaneas'):
        _inteiro_positivo(resultado[nome], nome)
    if resultado['execucoes_simultaneas_por_organizacao'] is not None:  # null: only the installation's total
        _inteiro_positivo(resultado['execucoes_simultaneas_por_organizacao'], 'execucoes_simultaneas_por_organizacao')
    estimativa = resultado['estimativa_minima_tokens']
    if not isinstance(estimativa, dict) or set(estimativa) != {'entrada', 'saida'}:
        raise ValueError('orcamento.estimativa_minima_tokens deve ter "entrada" e "saida".')
    for chave, valor in estimativa.items():
        if type(valor) is not int or valor < 0:
            raise ValueError('orcamento.estimativa_minima_tokens: valores inteiros não negativos.')
    tipica = resultado.get('estimativa_tipica_tokens')
    if tipica is not None:
        if not isinstance(tipica, dict) or not {'entrada', 'fracao_cache', 'saida'} <= set(tipica) <= {
                'entrada', 'fracao_cache', 'saida', 'origem'}:
            raise ValueError('orcamento.estimativa_tipica_tokens deve ter "entrada", "fracao_cache" e "saida".')
        if any(type(tipica[k]) is not int or tipica[k] < 0 for k in ('entrada', 'saida')) or type(
                tipica['fracao_cache']) not in (int, float) or not 0 <= tipica['fracao_cache'] <= 1:
            raise ValueError('orcamento.estimativa_tipica_tokens: tokens inteiros não negativos e fracao_cache de 0 a 1.')
    perfil = resultado.get('perfil_estimativa')
    if perfil is not None:
        chamadas = perfil.get('chamadas') if isinstance(perfil, dict) else None
        if (not isinstance(chamadas, list) or not chamadas or set(perfil) - {'chamadas', 'origem'}
                or not all(isinstance(c, list) and len(c) in (4, 6) and isinstance(c[0], str) and c[0]
                           and all(type(n) is int and n >= 0 for n in c[1:5])
                           and (len(c) == 4 or isinstance(c[5], str) and c[5]) for c in chamadas)):
            raise ValueError('orcamento.perfil_estimativa: "chamadas" é uma lista de [etapa, lidos do cache, gravados, '
                             'saída] (ou, numa chamada de modelo fixo, [etapa, lidos, gravados, saída, entrada sem '
                             'cache, modelo]), com tokens inteiros não negativos.')
    margem = resultado.get('margem_estimativa')
    if margem is not None and (type(margem) not in (int, float) or not 1 <= margem <= 100):
        raise ValueError('orcamento.margem_estimativa deve ser um número de 1 a 100.')
    permitidos = resultado['modelos_permitidos']
    if not isinstance(permitidos, list) or not permitidos or not all(isinstance(m, str) and m for m in permitidos):
        raise ValueError('orcamento.modelos_permitidos deve ser uma lista não vazia de nomes de modelo.')
    return resultado


def preco(root, modelo, tabela=None):
    """(provider, price) of ``modelo`` in the table, or (None, None)."""
    tabela = tabela or tabela_precos(root)
    for provedor, lista in tabela['modelos'].items():
        if modelo in lista:
            return provedor, lista[modelo]
    return None, None


def preco_maximo(tabela) -> dict:
    """The highest price of the table in each kind of token: what an unpriced model is counted at.

    Cache writes of every validity at the highest write price of any validity: a write of an
    unknown model never costs less than the highest the table knows.
    """
    precos = [faixa for lista in tabela['modelos'].values() for p in lista.values()
              for faixa in (_baixa(p), *((_alta(p),) if FAIXA_ALTA in p else ()))]
    chaves = {k for p in precos for k in p}
    maximo = {k: max(p[k] for p in precos if k in p) for k in chaves}
    escritas = [v for k, v in maximo.items() if ESCRITA.fullmatch(k)]
    if escritas:
        maximo.update({k: max(escritas) for k in maximo if ESCRITA.fullmatch(k)})
    return maximo


def modelo_mais_barato(root, provedor) -> str:
    """The cheapest model of ``provedor`` in the price table (input plus output, per million tokens), for the scope
    classifier of the conversation locks (item 13, decision F of the Maestro). ValueError when the provider has none."""
    modelos = (tabela_precos(root).get('modelos') or {}).get(provedor) or {}
    if not modelos:
        raise ValueError(f'{TABELA}: sem modelo do provedor {provedor} para o classificador.')
    return min(sorted(modelos), key=lambda m: modelos[m]['entrada'] + modelos[m]['saida'])


def modelos_permitidos(root) -> list:
    """{'modelo', 'provedor', 'preco_estimado'} of each model the installation allows.

    A model of the table has its price. A model outside it can only be an OpenAI one, counted at
    the highest prices (``preco_maximo``): a mistyped Anthropic name is refused at the check.
    """
    tabela, orcamento = tabela_precos(root), ler_orcamento(root)
    permitidos = []
    for modelo in orcamento['modelos_permitidos']:
        provedor, valor = preco(root, modelo, tabela)
        permitidos.append({'modelo': modelo, 'provedor': provedor or SEM_PRECO, 'preco_estimado': valor is None})
    return permitidos


def conferir_modelo(root, provedor, modelo):
    """Refuse a model outside the installation's list (CUS-03), at configuration and at the question."""
    permitidos = modelos_permitidos(root)
    if not any(p['modelo'] == modelo and p['provedor'] == provedor for p in permitidos):
        nomes = ', '.join(p['modelo'] for p in permitidos if p['provedor'] == provedor) or 'nenhum deste provedor'
        raise ValueError(f'O modelo {modelo} não está entre os permitidos nesta instalação ({nomes}). A configuração '
                         'anterior foi mantida; escolha um dos permitidos ou peça ao dono da instalação.')


# --- uso e preço --------------------------------------------------------------------------------

def _inteiro(valor):
    return valor if type(valor) is int and valor >= 0 else 0


def uso_normalizado(uso) -> dict:
    """The priced kinds of one call (or of a sum of calls) from the adapters' usage dict.

    Older or simulated usage with only ``entrada``/``saida`` counts ``entrada`` as uncached input,
    and a total ``cache_escrita`` without validities as 5-minute writes (the Anthropic default).
    """
    uso = uso or {}
    tokens = {'entrada_sem_cache': _inteiro(uso.get('entrada_sem_cache', uso.get('entrada'))),
              'cache_leitura': _inteiro(uso.get('cache_leitura')), 'saida': _inteiro(uso.get('saida'))}
    escritas = {k: _inteiro(v) for k, v in uso.items() if ESCRITA.fullmatch(k)}
    if not escritas and _inteiro(uso.get('cache_escrita')):
        escritas = {'cache_escrita_5m': _inteiro(uso['cache_escrita'])}
    return {**tokens, **escritas}


def tokens_totais(uso) -> int:
    """Every token of the usage, cache included (the token limits count them all, CUS-01)."""
    return sum(uso_normalizado(uso).values())


def _preco_da_escrita(valor, tipo, tabela=None):
    """Price of a cache write of validity ``tipo``; (price, estimated) when the model lacks it."""
    if tipo in valor:
        return valor[tipo], False
    proprias = [v for k, v in valor.items() if ESCRITA.fullmatch(k)]
    if proprias:
        return max(proprias), True
    todas = [v for k, v in preco_maximo(tabela).items() if ESCRITA.fullmatch(k)] if tabela else []
    return (max(todas) if todas else valor['entrada'] * 2), True


def _baixa(valor):
    return {k: v for k, v in valor.items() if k != FAIXA_ALTA}


def _alta(valor):
    return {k: v for k, v in valor[FAIXA_ALTA].items() if k != LIMITE_FAIXA}


def tokens_prompt(uso) -> int:
    """What the tier counts: all the input of the call, cache reads and cache writes included."""
    return sum(n for k, n in uso_normalizado(uso).items() if k != 'saida')


def faixa(valor, uso, *, alta=False):
    """(the prices ``uso`` pays, 'baixa' | 'alta' | None): None for a model of one tier. ``alta`` forces the high tier (the
    estimates, which cannot know the prompt of each call)."""
    if FAIXA_ALTA not in valor:
        return valor, None
    if alta or tokens_prompt(uso) > valor[FAIXA_ALTA][LIMITE_FAIXA]:
        return _alta(valor), 'alta'
    return _baixa(valor), 'baixa'


def custo_usd(uso, valor, tabela=None, estimado=None, *, alta=False) -> Decimal:
    """Dollars of ``uso`` at ``valor`` (prices per million tokens of each kind; of the tier the call pays, see ``faixa``).
    ``estimado``, a list, gets True when a cache write was counted at a price the model does not list."""
    valor = faixa(valor, uso, alta=alta)[0]
    tokens, total = uso_normalizado(uso), Decimal(0)
    for tipo, quantidade in tokens.items():
        if tipo in PRECO_DE:
            preco_tipo = valor[PRECO_DE[tipo]]
        else:
            preco_tipo, suposto = _preco_da_escrita(valor, tipo, tabela)
            if suposto and quantidade and estimado is not None:
                estimado.append(True)
        total += Decimal(quantidade) * Decimal(str(preco_tipo))
    return total / MICRO


def cambio(root, tabela=None) -> Decimal:
    configurado = ler_orcamento(root)['cambio_brl_por_usd']
    return Decimal(str(configurado if configurado is not None else (tabela or tabela_precos(root))['cambio']['brl_por_usd']))


# The product's estimate of a cut call (P94) counts 3.5 characters per token; at 3, the dense end of its range, the same text is 7/6
# as many tokens (provedor_openai.CARACTERES_POR_TOKEN and FAIXA_CARACTERES_POR_TOKEN; a test keeps them equal).
DENSO_DA_ESTIMATIVA = (7, 6)


def custo_da_chamada(root, modelo, uso, modelo_cobrado=None, *, alta=False, estimada=False) -> dict:
    """The record of one call's cost: dollars, reais, rate, the price used and the table's date.

    The price is that of the model the provider reported; if it is not in the table, that of the
    model the question was started with (``modelo_cobrado``); if neither, the most expensive in the
    table: a cost is never left out. ``alta``: a model of two tiers at the high one, whatever the prompt (a call
    counted by an estimate, whose real prompt is not known). ``estimada``: a call the product counts by its estimate (P94)
    goes to the high tier when its prompt at the dense end of the estimate (``DENSO_DA_ESTIMATIVA``) passes the limit: it
    counts more, never less (R2 of the Coruja on c76db94, Maestro's decision).
    """
    tabela = tabela_precos(root)
    usado, valor = modelo, preco(root, modelo, tabela)[1] if modelo else None
    if valor is None and modelo_cobrado:
        usado, valor = modelo_cobrado, preco(root, modelo_cobrado, tabela)[1]
    estimado = valor is None
    if estimado:
        valor = preco_maximo(tabela)
        usado = f'preço mais alto da tabela em cada tipo (sem preço: {modelo or modelo_cobrado or "modelo não informado"})'
        log.warning('Custo estimado pelo preço mais alto da tabela: o modelo %s não tem preço em %s.',
                    modelo or modelo_cobrado, TABELA)
    taxa = cambio(root, tabela)
    if estimada and FAIXA_ALTA in valor:
        vezes, por = DENSO_DA_ESTIMATIVA
        alta = alta or -(-tokens_prompt(uso) * vezes // por) > valor[FAIXA_ALTA][LIMITE_FAIXA]
    suposto = []
    usd = custo_usd(uso, valor, tabela, suposto, alta=alta)
    estimado = estimado or bool(suposto)
    brl = usd * taxa
    paga = faixa(valor, uso, alta=alta)[1]
    return {'usd': str(usd.quantize(Decimal('0.000001'), ROUND_HALF_UP)),
            'brl': str(brl.quantize(Decimal('0.000001'), ROUND_HALF_UP)),
            'micro_brl': int((brl * MICRO).to_integral_value(ROUND_HALF_UP)),
            'cambio_brl_por_usd': str(taxa), 'preco_de': usado, 'preco_estimado': estimado,
            'tabela_vigente_em': tabela['vigente_em'], 'tokens': uso_normalizado(uso),
            **({'faixa': paga, 'tokens_prompt': tokens_prompt(uso)} if paga else {})}


def estimativa_minima_brl(root, modelo) -> Decimal:
    """Reais of a short question at ``modelo``'s uncached input and output prices."""
    estimativa = ler_orcamento(root)['estimativa_minima_tokens']
    tabela = tabela_precos(root)
    _, valor = preco(root, modelo, tabela)
    if valor is None:
        valor = preco_maximo(tabela)  # an unpriced model is counted at the highest prices
    uso = {'entrada': estimativa['entrada'], 'saida': estimativa['saida']}
    return custo_usd(uso, valor, alta=True) * cambio(root)  # a model of two tiers, at the high one (P101 c)


# --- estimativa do custo da pergunta (item 4; .maestro/equipe/CONTRATO_CUSTO_ONDA4.md) ---------------------------

HISTORICO_MINIMO = 3  # finished analyses of the same kind and model in this case before the history counts
HISTORICO_MAXIMO = 20  # the latest ones that enter the percentiles
UM_CENTAVO = 10_000  # micro-reais


def em_reais(micro) -> str:
    """Reais with two places and a point, as /api/cota (the screen formats with reais())."""
    return str((Decimal(micro) / MICRO).quantize(Decimal('0.01'), ROUND_HALF_UP))


def valor_publico(micro) -> dict:
    """``custo_brl`` and, for a real cost under one cent, ``abaixo_de_um_centavo`` (never "0.00" for no data)."""
    return {'custo_brl': em_reais(micro), 'abaixo_de_um_centavo': 0 < micro < UM_CENTAVO}


def faixa_por_precos(root, modelo, por_etapa=None, etapas=None):
    """(minimum, maximum) in reais from the prices. An unpriced model is counted at the highest prices of the table.

    With ``perfil_estimativa`` (the calls of the ruler's typical question, testes/linha_de_base.py): each call at the
    prices of its stage's model (``por_etapa``, else ``modelo``) and in the tier its own prompt pays. The first call after
    a change of model reads nothing from the cache and writes all it sends (the new model's cache is empty); so does the
    first call of a resumption (``etapas``: only those stages are counted; the cache of the stop has expired). The
    minimum is that sum; the maximum, that times ``margem_estimativa`` (a safety margin over the ruler, which counts
    neither the real tokenizer nor how many calls the model makes). ``etapas`` with no stage the profile knows counts the
    whole question (an upper bound). A call of a fixed model (``[etapa, lidos, gravados, saída, entrada sem cache,
    modelo]``: the scope classifier of the conversation's locks, before the round) is counted at its own model's prices,
    with its uncached input, and does not touch the stages' cache; a resumption does not run it again.

    Without the profile (``perfil_estimativa`` null): the minimum estimate (uncached, as the refusal before starting) to
    the typical one (``estimativa_tipica_tokens``, with its cached share at the cache-read price)."""
    orcamento, tabela = ler_orcamento(root), tabela_precos(root)
    perfil = orcamento.get('perfil_estimativa')
    if perfil:
        return _faixa_do_perfil(root, orcamento, tabela, perfil['chamadas'], modelo, por_etapa or {}, etapas)
    valor = preco(root, modelo, tabela)[1] or preco_maximo(tabela)
    taxa = cambio(root, tabela)
    minima = orcamento['estimativa_minima_tokens']
    minimo = custo_usd({'entrada': minima['entrada'], 'saida': minima['saida']}, valor, alta=True) * taxa
    tipica = orcamento.get('estimativa_tipica_tokens')
    if not tipica:
        return minimo, minimo
    cache = int(Decimal(tipica['entrada']) * Decimal(str(tipica['fracao_cache'])))
    maximo = custo_usd({'entrada_sem_cache': tipica['entrada'] - cache, 'cache_leitura': cache,
                        'saida': tipica['saida']}, valor, alta=True) * taxa
    return minimo, max(minimo, maximo)


def _faixa_do_perfil(root, orcamento, tabela, chamadas, modelo, por_etapa, etapas):
    """``faixa_por_precos`` by the ruler's calls (see there)."""
    if etapas is not None and not any(c[0] in etapas for c in chamadas):
        etapas = None
    total, anterior = Decimal(0), None
    for etapa, lidos, gravados, saida, *fixo in chamadas:
        if etapas is not None and etapa not in etapas:
            continue
        if fixo:  # the scope classifier: its own model, uncached input, no cache of the stages
            entrada, do_modelo = fixo
            valor = preco(root, do_modelo, tabela)[1] or preco_maximo(tabela)
            total += custo_usd({'entrada_sem_cache': entrada, 'cache_leitura': lidos, 'cache_escrita_5m': gravados,
                                'saida': saida}, valor, tabela)
            continue
        do_modelo = por_etapa.get(etapa) or modelo
        if do_modelo != anterior:  # the first call, the change of model and the resumption: nothing in this cache
            lidos, gravados = 0, lidos + gravados
        anterior = do_modelo
        valor = preco(root, do_modelo, tabela)[1] or preco_maximo(tabela)
        escrita = next((k for k in ESCRITAS_CURTAS if k in valor), ESCRITAS_CURTAS[0])
        total += custo_usd({'cache_leitura': lidos, escrita: gravados, 'saida': saida}, valor, tabela)
    minimo = total * cambio(root, tabela)
    margem = orcamento.get('margem_estimativa')
    return minimo, minimo * Decimal(str(margem if margem is not None else 1))


def custo_da_rodada(run: Path, *, sem_estimativa=False, pares=False):
    """(micro-reais, models) of a round, from its per-call records (``saidas/api_uso_N.json``); (0, set()) without
    any priced call. Reads only the cost, the model and the stage of each call. ``sem_estimativa``: leaves out the calls
    counted by an estimate (``uso_estimado``, P94). ``pares``: the models come as (stage, model) pairs, the stage None in
    a record that has none (older rounds)."""
    micro, modelos = 0, set()
    for caminho in sorted((Path(run) / 'saidas').glob('api_uso_*.json')):
        try:
            registro = ler_json(caminho)
        except (OSError, ValueError):
            continue
        if sem_estimativa and isinstance(registro, dict) and registro.get('uso_estimado'):
            continue
        gasto_da_chamada = (registro.get('custo') or {}).get('micro_brl') if isinstance(registro, dict) else None
        if type(gasto_da_chamada) is int and gasto_da_chamada >= 0:
            micro += gasto_da_chamada
            if isinstance(registro.get('modelo'), str) and registro['modelo']:
                etapa = registro.get('etapa') if isinstance(registro.get('etapa'), str) else None
                modelos.add((etapa, registro['modelo']) if pares else registro['modelo'])
    return micro, modelos


def _chamada_do_classificador(root, run: Path):
    """The scope classifier's call of the round's question (item 13, camada c), as the round's record keeps it
    (``registro.json``, ``escopo.classificador``: the model, the reais billed and the tokens), in the form of the calls of
    ``custo_por_etapa``, at the stage ``classificador``. None when the question did not call it (the "Enviar mesmo assim", a
    round from before the item 13) or the record cannot be read. Reais that cannot be read count nothing, as in the calls'
    records; the tier is the one the price table gives its tokens, as when it was billed."""
    try:
        chamada = (ler_json(Path(run) / 'registro.json').get('escopo') or {}).get('classificador')
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(chamada, dict) or not isinstance(chamada.get('modelo'), str):
        return None
    tokens = uso_normalizado(chamada.get('tokens') if isinstance(chamada.get('tokens'), dict) else {})
    gasto = {}
    try:
        reais = Decimal(str(chamada.get('custo_brl')))
        if reais.is_finite() and reais >= 0:
            gasto['micro_brl'] = int((reais * MICRO).to_integral_value(ROUND_HALF_UP))
    except ArithmeticError:  # decimal.InvalidOperation: not a number
        pass
    try:
        valor = preco(root, chamada['modelo'])[1]
        if valor is not None:
            gasto['faixa'] = faixa(valor, tokens)[1]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {'modelo': chamada['modelo'], 'gasto': gasto, 'etapa': 'classificador', 'tokens': tokens}


def custo_por_etapa(root, run: Path) -> dict:
    """The cost report of a round with a model per stage: per stage, its models, calls, reais and calls in the high tier;
    and each change of model, with what it cost MORE than staying on one model. Unreadable records are left out.

    The scope classifier's call (item 13, camada c) is out of the choice per stage (always the cheapest model), but it is
    a call of the question, billed like the others: it counts too, as the stage ``classificador``, first (it is the first
    call, before the round), from the round's record (``_chamada_do_classificador``). It is no change of model: its prompt
    is its own and has no cache, so the round's first call had nothing of it to read.

    How the change is priced. The first call of the new model reads nothing from the cache and writes what it sends
    (``tokens_gravados``). Without the change it would read part of that from the cache and write the rest. How much is not
    in the records, so it is estimated from this same round: the share of the prompt that the first call of a stage read
    from the cache where the stage before it ran on the same model (``base``: ``viradas_sem_troca``), applied to this
    call's prompt (``tokens_que_leria_sem_troca``). A round with no such turn of stage takes the whole prompt of the call
    before, at most what was written (``base``: ``teto``): an upper bound of the cost. The change costs those tokens at the
    price of writing them minus the price of reading them, at the new model's prices and in the tier the whole call paid
    (``micro_brl_a_mais``). ``micro_brl_gravado`` is what the call wrote in all. The calls after it read what the one before
    them left, from the new model's cache, as they would without the change."""
    chamadas = []
    for caminho in sorted((Path(run) / 'saidas').glob('api_uso_*.json')):
        try:
            registro = ler_json(caminho)
        except (OSError, ValueError):
            continue
        if not isinstance(registro, dict) or not isinstance(registro.get('modelo'), str):
            continue
        gasto = registro.get('custo') if isinstance(registro.get('custo'), dict) else {}
        chamadas.append({'modelo': registro['modelo'], 'gasto': gasto,
                         'etapa': registro.get('etapa') if isinstance(registro.get('etapa'), str) else None,
                         'tokens': uso_normalizado(registro.get('uso') if isinstance(registro.get('uso'), dict) else {})})
    etapas, trocas = {}, []
    classificador = _chamada_do_classificador(root, run)
    for c in ([classificador] if classificador else []) + chamadas:  # the changes below see only the round's calls
        micro = c['gasto'].get('micro_brl') if type(c['gasto'].get('micro_brl')) is int and c['gasto']['micro_brl'] >= 0 else 0
        dados = etapas.setdefault(c['etapa'] or 'sem_etapa', {'modelos': [], 'chamadas': 0, 'micro_brl': 0, 'chamadas_faixa_alta': 0})
        if c['modelo'] not in dados['modelos']:
            dados['modelos'].append(c['modelo'])
        dados['chamadas'] += 1
        dados['micro_brl'] += micro
        dados['chamadas_faixa_alta'] += c['gasto'].get('faixa') == 'alta'
    # the turns of stage on one model: how much of its prompt the first call of the new stage read from the cache
    viradas = [(c['tokens'].get('cache_leitura', 0), tokens_prompt(c['tokens'])) for a, c in zip(chamadas, chamadas[1:])
               if c['etapa'] != a['etapa'] and c['modelo'] == a['modelo']]
    lido, prompt = sum(v[0] for v in viradas), sum(v[1] for v in viradas)
    for a, c in zip(chamadas, chamadas[1:]):
        if c['modelo'] == a['modelo']:
            continue
        escritas = {k: n for k, n in c['tokens'].items() if ESCRITA.fullmatch(k)}
        gravados = sum(escritas.values())
        if prompt:
            leria, base = min(gravados, int(Decimal(tokens_prompt(c['tokens'])) * lido / prompt)), 'viradas_sem_troca'
        else:
            leria, base = min(gravados, tokens_prompt(a['tokens'])), 'teto'
        troca = {'etapa': c['etapa'], 'de': a['modelo'], 'para': c['modelo'], 'tokens_gravados': gravados,
                 'tokens_que_leria_sem_troca': leria, 'base': base}
        try:
            valor = preco(root, c['modelo'])[1]
            taxa = Decimal(str(c['gasto']['cambio_brl_por_usd']))
            if valor is not None:
                da_faixa = faixa(valor, c['tokens'])[0]  # the tier the whole call paid
                gravado = custo_usd(escritas, da_faixa)
                a_mais = (gravado * Decimal(leria) / Decimal(gravados) if gravados else Decimal(0)) - \
                    Decimal(leria) * Decimal(str(da_faixa['cache_leitura'])) / MICRO
                troca['micro_brl_gravado'] = int((gravado * taxa * MICRO).to_integral_value(ROUND_HALF_UP))
                troca['micro_brl_a_mais'] = int((a_mais * taxa * MICRO).to_integral_value(ROUND_HALF_UP))
        except (OSError, ValueError, KeyError, ArithmeticError):
            pass  # the tokens are said; the value, when the table cannot be read, is not
        trocas.append(troca)
    return {'etapas': etapas, 'trocas': trocas}


def historico_do_caso(root, caso, tipo, modelo, rodadas=None, por_etapa=None) -> list:
    """Costs (micro-reais) of the latest finished analyses of ``caso`` of the same kind (``pergunta`` or
    ``complemento``) and the same models, newest first, at most HISTORICO_MAXIMO. Same models: every priced call ran on
    the model this question would use at its stage (``por_etapa``, else ``modelo``), so an analysis on another
    combination of models is not a sample of this one. A record without a stage (before the model per stage) ran on
    one model everywhere: it matches only a question on ``modelo`` in every stage. Only this case's rounds count:
    never another case's or another newsroom's (accounts contract; Maestro's condition). ``rodadas``: when given,
    only those rounds (those of the conversations the asker sees; B1 of the Coruja on 9cbfcea). A round whose
    per-call records were not written (``api_uso_N.json``) has no cost here and is left out (N2 of the Coruja). A call
    counted by an estimate (P94) is not a sample of what an analysis costs: it stays out of the round's value here."""
    if not isinstance(caso, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', caso):
        raise ValueError('Selecione um caso.')
    pasta = Path(root) / 'execucoes' / caso
    if not pasta.is_dir():
        return []
    por_etapa = por_etapa or {}
    um_modelo = all(m == modelo for m in por_etapa.values())
    permitidas, rodadas = rodadas, sorted((p for p in pasta.iterdir() if re.fullmatch(r'R[0-9]{3,6}', p.name)),
                                          key=lambda p: int(p.name[1:]), reverse=True)
    custos = []
    for run in rodadas:
        if permitidas is not None and run.name not in permitidas:
            continue
        try:
            execucao = ler_json(run / 'saidas' / 'codex_execucao.json')
            registro = ler_json(run / 'registro.json')
        except (OSError, ValueError):
            continue
        if not isinstance(execucao, dict) or execucao.get('estado') != 'concluido' or not isinstance(registro, dict):
            continue
        if ('complemento' if registro.get('complemento_de') else 'pergunta') != tipo:
            continue
        micro, pares = custo_da_rodada(run, sem_estimativa=True, pares=True)
        if micro and pares and all(m == (por_etapa.get(e) or modelo) if e else m == modelo and um_modelo for e, m in pares):
            custos.append(micro)
            if len(custos) == HISTORICO_MAXIMO:
                break
    return custos


def percentil(valores, fracao) -> Decimal:
    """Percentile with linear interpolation between the closest ranks."""
    ordenados = sorted(Decimal(v) for v in valores)
    posicao = (len(ordenados) - 1) * Decimal(str(fracao))
    baixo = int(posicao)
    alto = min(baixo + 1, len(ordenados) - 1)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (posicao - baixo)


def estimar(root, caso, tipo, modelo, rodadas=None, por_etapa=None, etapas=None) -> dict:
    """The estimate of the contract (section 1) without ``chave``: base, minimum and maximum in reais.
    ``rodadas``: the rounds the history may use (``historico_do_caso``); None, all of this case's. ``por_etapa``: the
    model of each stage that does not use ``modelo``. ``etapas``: a resumption, only those stages, always by the prices
    (the history has whole analyses). ``piso``: what the refusal before starting counts (``conferir_antes``), for the
    "limit reached" warning; by the history, its minimum, as before."""
    if tipo not in ('pergunta', 'complemento'):
        raise ValueError('Tipo de estimativa: pergunta ou complemento.')
    custos = [] if etapas is not None else historico_do_caso(root, caso, tipo, modelo, rodadas, por_etapa)
    if len(custos) >= HISTORICO_MINIMO:
        minimo, maximo = percentil(custos, 0.25) / MICRO, percentil(custos, 0.75) / MICRO
        base, comparadas = 'historico', len(custos)
    else:
        minimo, maximo = faixa_por_precos(root, modelo, por_etapa, etapas)
        base, comparadas = 'precos', None
    piso = minimo if base == 'historico' else estimativa_minima_brl(root, modelo)
    return {'tipo': tipo, 'base': base, 'minimo': minimo, 'maximo': maximo, 'analises_comparadas': comparadas,
            'modelo': modelo, 'piso': piso}


def aviso_da_estimativa(root, conta, minimo, maximo, *, convidado, ve_redacao, chave_propria=False):
    """None, ``pode_parar_no_meio`` (the maximum passes what is left, the minimum fits) or ``limite_atingido``
    (the minimum does not fit: the same rule and sentence ``conferir_antes`` refuses with). Read only: the month's
    ledger is not written. No number but the ones the refusal itself may carry (accounts contract, 4.5)."""
    chaves = chaves_orcamento(conta, root)
    totais = gasto(root, conta, chaves)
    batido = _teto_batido(root, conta, totais, minimo, convidado=convidado, ve_redacao=ve_redacao,
                          chave_propria=chave_propria)
    if batido:
        return {'codigo': 'limite_atingido', 'causa': batido[0], 'mensagem': batido[1]}
    if _teto_batido(root, conta, totais, maximo, convidado=convidado, ve_redacao=ve_redacao,
                    chave_propria=chave_propria):
        return {'codigo': 'pode_parar_no_meio'}
    return None


# --- gasto do mês -------------------------------------------------------------------------------

def mes() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m')


def chaves_orcamento(conta, root=None) -> dict:
    """Ponto único: whose budgets a question spends, the account and its newsroom (accounts contract 8.5).

    Without ``root`` (or without accounts) the newsroom is ``instalacao``. Raises ValueError when the
    account store cannot be read: a spend is never put on a guessed newsroom."""
    return {'conta': conta if isinstance(conta, str) and conta else CONTA_LOCAL,
            'organizacao': organizacao(root, conta) if root is not None else ORGANIZACAO}


def _com_contas(root) -> bool:
    """The account store exists (modes with accounts). Never created here."""
    import acesso
    return acesso.caminho_bd(Path(root)).is_file()


def organizacao(root, conta) -> str:
    """The newsroom key of the ledger for ``conta``: its newsroom id, or ``instalacao`` (local mode, unknown
    account, the installation's first newsroom)."""
    if not isinstance(conta, str) or not conta or conta == CONTA_LOCAL or not _com_contas(root):
        return ORGANIZACAO
    import acesso
    redacao = acesso.organizacao_da_conta(Path(root), conta)
    if redacao is None or redacao == acesso.organizacao_inicial(Path(root)):
        return ORGANIZACAO
    return redacao


def redacao_do_gasto(root, conta) -> str | None:
    """The id of the newsroom whose budget ``conta`` spends (the first newsroom included, whose ledger key stays
    ``instalacao``); None without accounts or for an unknown account. The ``organizacao`` block of ``situacao`` is
    always this newsroom's, never the installation's total: ``autorizacao.gasto_da_redacao`` relies on it."""
    if not isinstance(conta, str) or not conta or conta == CONTA_LOCAL or not _com_contas(root):
        return None
    import acesso
    return acesso.organizacao_da_conta(Path(root), conta)


def tetos(root, conta, orcamento=None) -> dict:
    """This month's ceilings in reais (Decimal): ``conta`` (the person's, never above the newsroom's),
    ``pessoa`` (the person's as set, which is all a person who does not see the newsroom is shown: the lower
    of the two could be the newsroom's), ``organizacao`` (the newsroom's) and ``instalacao`` (None: none)."""
    orcamento = orcamento or ler_orcamento(root)
    proprios = {}
    if isinstance(conta, str) and conta and conta != CONTA_LOCAL and _com_contas(root):
        import acesso
        proprios = acesso.tetos_de_custo(Path(root), conta) or {}
    redacao = Decimal(proprios['redacao_brl']) if proprios.get('redacao_brl') else Decimal(str(orcamento['mensal_organizacao_brl']))
    pessoa = Decimal(proprios['pessoa_brl']) if proprios.get('pessoa_brl') else Decimal(str(orcamento['mensal_por_conta_brl']))
    instalacao = orcamento['mensal_instalacao_brl']
    return {'conta': min(pessoa, redacao), 'pessoa': pessoa, 'organizacao': redacao,
            'instalacao': Decimal(str(instalacao)) if instalacao is not None else None}


def _arquivo(root) -> Path:
    return Path(root) / 'ajustes' / 'gasto_mensal.json'


def _reserva(root) -> Path:
    return Path(root) / 'ajustes' / 'gasto_mensal.anterior.json'


def _marca(root) -> Path:
    """Written when the copy could not be updated: the generation a copy needs to be read."""
    return Path(root) / 'ajustes' / 'gasto_mensal.anterior.invalida.json'


def _geracao(dados) -> int:
    return dados.get('geracao', 0)  # a ledger from before the generations: 0


def _geracao_minima(root):
    """None without the mark; else the generation a copy needs (an unreadable mark: no copy is read)."""
    try:
        marca = ler_json(_marca(root), 'utf-8')  # read again while another write replaces it (Windows)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return math.inf
    valor = marca.get('geracao_minima') if isinstance(marca, dict) else None
    return valor if type(valor) is int and valor >= 0 else math.inf


def _vazio():
    return {'esquema': 1, 'moeda': 'BRL', 'unidade': 'milionesimos de real', 'meses': {}}


def _registro(caminho):
    """The ledger at ``caminho``; None when absent; ValueError when unreadable or malformed."""
    try:
        dados = ler_json(caminho, 'utf-8')  # read again while another write replaces it (Windows)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise ValueError(str(exc)) from exc
    if not isinstance(dados, dict) or not isinstance(dados.get('meses'), dict):
        raise ValueError('estrutura inválida')
    if 'geracao' in dados and (type(dados['geracao']) is not int or dados['geracao'] < 0):
        raise ValueError('geração inválida')
    for quando, atual in dados['meses'].items():
        if not isinstance(atual, dict) or any(
                not isinstance(atual.get(grupo), dict)
                or any(type(v) is not int or v < 0 for v in atual[grupo].values())
                for grupo in ('contas', 'organizacoes')):
            raise ValueError(f'mês {quando} danificado')
        for grupo in ('chaves_proprias', 'chaves_proprias_contas') + GRUPOS_ESTIMADOS:  # optional: older months lack them
            proprias = atual.get(grupo, {})
            if not isinstance(proprias, dict) or any(type(v) is not int or v < 0 for v in proprias.values()):
                raise ValueError(f'mês {quando} danificado')
    return dados


def _ler_gasto(root) -> dict:
    """This installation's ledger. Unreadable: the previous copy; neither readable: GastoSemRegistro."""
    try:
        dados, defeito = _registro(_arquivo(root)), None
    except ValueError as exc:
        dados, defeito = None, exc
    if dados is not None:
        return dados
    try:
        anterior = _registro(_reserva(root))
    except ValueError:
        anterior = None
    minima = _geracao_minima(root)
    if anterior is not None and minima is not None and _geracao(anterior) < minima:
        log.warning('Cópia anterior do gasto mensal mais velha que o registro (geração %s, mínima %s): '
                    'não vale no lugar dele.', _geracao(anterior), minima)
        anterior = None  # it would count less than the ledger it stands in for
    if anterior is not None:
        if defeito is not None:
            log.warning('Registro do gasto mensal ilegível (%s); lido da cópia anterior.', defeito)
        return anterior
    if defeito is None and not _reserva(root).exists() and minima is None:
        return _vazio()  # nothing was ever spent here
    log.warning('Registro do gasto mensal ilegível e sem cópia anterior legível (%s): cota tratada como esgotada.',
                defeito or 'cópia anterior ilegível')
    raise GastoSemRegistro(MENSAGEM_ILEGIVEL)


def _do_mes(dados, quando):
    atual = dados['meses'].get(quando)
    if not isinstance(atual, dict):
        atual = {'contas': {}, 'organizacoes': {}}
    for chave in ('contas', 'organizacoes', 'chaves_proprias', 'chaves_proprias_contas'):
        if not isinstance(atual.get(chave), dict):
            atual[chave] = {}
    return atual


def _grupo_da_redacao(chave_propria) -> str:
    """Where a call's newsroom spend goes: the service's quota, or the separate entry of its own key."""
    return 'chaves_proprias' if chave_propria else 'organizacoes'


def _totais(atual, chaves) -> dict:
    valor = lambda d, k: d.get(k) if type(d.get(k)) is int and d.get(k) >= 0 else 0  # noqa: E731
    return {'conta': valor(atual['contas'], chaves['conta']),
            'organizacao': valor(atual['organizacoes'], chaves['organizacao']),
            'instalacao': sum(v for v in atual['organizacoes'].values() if type(v) is int and v >= 0)}


def gasto_chave_propria(root, conta, chaves=None) -> dict:
    """{'conta', 'organizacao': micro-reais} spent this month with the newsroom's own key (not paid by the
    service): by ``conta``, and by its whole newsroom."""
    chaves = chaves or chaves_orcamento(conta, root)
    atual = _do_mes(_ler_gasto(root), mes())
    valor = lambda d, k: d.get(k) if type(d.get(k)) is int and d.get(k) >= 0 else 0  # noqa: E731
    return {'conta': valor(atual['chaves_proprias_contas'], chaves['conta']),
            'organizacao': valor(atual['chaves_proprias'], chaves['organizacao'])}


def gasto_chave_propria_brl(root, conta, *, da_redacao=False) -> str:
    """The own key's spend this month in reais as text ('3.25'): by ``conta``, or its newsroom's (``da_redacao``,
    for the dono only: the route decides, by the gate). Never added to the service's quota."""
    micro = gasto_chave_propria(root, conta)['organizacao' if da_redacao else 'conta']
    return str((Decimal(micro) / MICRO).quantize(Decimal('0.01'), ROUND_HALF_UP))


def chave_propria_com_estimativa(root, conta, *, da_redacao=False) -> bool:
    """Whether the own key's sum that ``gasto_chave_propria_brl`` gives for the same arguments holds an estimate (P94)."""
    chaves = chaves_orcamento(conta, root)
    grupo, chave = ('chaves_proprias', chaves['organizacao']) if da_redacao else ('chaves_proprias_contas', chaves['conta'])
    return bool((_do_mes(_ler_gasto(root), mes()).get('estimado_' + grupo) or {}).get(chave))


def gasto(root, conta, chaves=None) -> dict:
    """{'conta', 'organizacao', 'instalacao': micro-reais} spent this month (the installation: all newsrooms)."""
    chaves = chaves or chaves_orcamento(conta, root)
    return _totais(_do_mes(_ler_gasto(root), mes()), chaves)


def somar_gasto(root, conta, micro_brl, chaves=None, *, chave_propria=False, estimado=False) -> dict:
    """Add one call's cost to this month's account and newsroom; returns the new totals (``gasto``).

    ``chave_propria``: the call used the newsroom's own key: the newsroom's part goes to its separate entry, not to
    the service's quota nor to the installation's sum. ``estimado`` (P94): the value is an estimate; it counts in the
    quota like any other and is also kept apart (``GRUPOS_ESTIMADOS``), so that the month's sum can say it holds one."""
    chaves, quando = chaves or chaves_orcamento(conta, root), mes()
    pendente = (str(Path(root).resolve()), quando, chaves['conta'], chaves['organizacao'], bool(chave_propria), bool(estimado))
    try:
        return _somar(root, chaves, quando, micro_brl, bool(chave_propria), bool(estimado))
    except (OSError, GastoSemRegistro) as exc:  # no question goes on without its count (R1)
        with _TRAVA:  # kept, and added at the first write that works (the call was spent)
            _PENDENTES[pendente] = _PENDENTES.get(pendente, 0) + max(0, int(micro_brl))
        if isinstance(exc, GastoSemRegistro):
            raise
        log.warning('Gasto do mês não gravado: %s', exc)
        raise GastoSemRegistro(MENSAGEM_SEM_GRAVAR) from exc


def _lancar(atual, conta, organizacao, propria, valor, estimado):
    """Add ``valor`` to the month ``atual``: the account and the newsroom (or the entries of its own key)."""
    for grupo, chave in (('contas', conta), (_grupo_da_redacao(propria), organizacao)) + (
            (('chaves_proprias_contas', conta),) if propria else ()):
        atual[grupo][chave] = atual[grupo].get(chave, 0) + valor
        if estimado and valor:  # the same spend, apart: how much of it is an estimate (P94)
            marcado = atual.setdefault('estimado_' + grupo, {})
            marcado[chave] = marcado.get(chave, 0) + valor


def _somar(root, chaves, quando, micro_brl, chave_propria=False, estimado=False):
    with _TRAVA, trava_arquivo(_arquivo(root)):
        dados = _ler_gasto(root)
        raiz = str(Path(root).resolve())
        guardados = {k: v for k, v in _PENDENTES.items() if k[0] == raiz}
        for (_, mes_pendente, conta_pendente, organizacao_pendente, propria, estimativa), valor in guardados.items():
            atrasado = _do_mes(dados, mes_pendente)
            _lancar(atrasado, conta_pendente, organizacao_pendente, propria, valor, estimativa)
            dados['meses'][mes_pendente] = atrasado
        atual = _do_mes(dados, quando)
        _lancar(atual, chaves['conta'], chaves['organizacao'], chave_propria, max(0, int(micro_brl)), estimado)
        dados['meses'][quando] = atual
        for antigo in sorted(dados['meses'])[:-MESES_GUARDADOS]:
            del dados['meses'][antigo]
        dados['geracao'] = _geracao(dados) + 1
        conteudo = (json.dumps(dados, ensure_ascii=False, indent=1) + '\n').encode('utf-8')
        _arquivo(root).parent.mkdir(parents=True, exist_ok=True)
        _atomico(_arquivo(root), conteudo)
        for chave in guardados:  # recorded in the ledger now, whatever happens to its copy
            _PENDENTES.pop(chave, None)
        if guardados:
            log.warning('Gasto do mês: %s chamada(s) que não tinham sido gravadas foram somadas agora.', len(guardados))
        try:  # the copy an unreadable ledger is read from; few tries: the mark covers a failure
            _atomico(_reserva(root), conteudo, tentativas=4)
        except OSError as exc:
            _copia_velha(root, dados['geracao'], exc)
        else:
            try:
                _marca(root).unlink(missing_ok=True)
            except OSError:
                pass  # the copy is as new as the mark or newer: read all the same
        return _totais(atual, chaves)


def _copia_velha(root, geracao, exc):
    """The spend is in the ledger; only its copy is stale, and must never stand in for it (it would
    count less). Marked first, then removed: Windows neither replaces nor removes a read-only file,
    and the mark holds all the same. Without a readable copy, an unreadable ledger exhausts the quota."""
    marcada = removida = False
    try:
        _atomico(_marca(root), (json.dumps({'esquema': 1, 'geracao_minima': geracao}) + '\n').encode('utf-8'))
        marcada = True
    except OSError:
        pass
    try:
        _reserva(root).unlink(missing_ok=True)
        removida = True
    except OSError:
        pass
    if marcada or removida:
        log.warning('Cópia anterior do gasto do mês não gravada (%s); %s para não valer no lugar do registro.', exc,
                    'marcada como velha' + (' e removida' if removida else '') if marcada else 'removida')
    else:
        log.error('Cópia anterior do gasto do mês não gravada, nem marcada como velha, nem removida (%s): se o '
                  'registro ficar ilegível, ela contaria menos. Confira as permissões de ajustes/.', exc)


# --- cota ---------------------------------------------------------------------------------------

def reais(valor) -> str:
    """R$ notation of the interface (comma for decimals, dot for thousands)."""
    texto = f'{Decimal(valor).quantize(Decimal("0.01"), ROUND_HALF_UP):,.2f}'
    return texto.replace(',', '_').replace('.', ',').replace('_', '.')


def mensagem_cota_conta(usado, teto) -> str:
    return (f'Sua cota do mês acabou. Você usou R$ {reais(usado)} de R$ {reais(teto)}. '
            'Documentos, conferência e caderno seguem funcionando.')


def mensagem_cota_pessoa() -> str:
    """The person's ceiling reached in the middle of a question: it goes to the conversation's events, which the
    colleagues of the case read, so it never carries a number (the asker sees them in the quota bar)."""
    return 'A cota do mês de quem fez a pergunta acabou. Documentos, conferência e caderno seguem funcionando.'


def mensagem_cota_organizacao(usado=None, teto=None, *, redacao=False) -> str:
    valores = f' Foram usados R$ {reais(usado)} de R$ {reais(teto)}.' if usado is not None else ''
    if redacao:
        return (f'A cota do mês da redação acabou.{valores} Documentos, conferência e caderno seguem '
                'funcionando; o dono da redação pode pedir ao operador uma cota maior.')
    return (f'A cota do mês da instalação acabou.{valores} Documentos, conferência e caderno seguem '
            'funcionando; o dono da instalação pode ampliar a cota.')


def mensagem_cota_instalacao() -> str:
    """Never with a number: it adds up every newsroom (accounts contract, 4.5)."""
    return ('A cota do mês da Mesa acabou. Documentos, conferência e caderno seguem funcionando; '
            'o operador pode ampliar a cota.')


def _numeros_da_redacao(convidado, ve_redacao) -> bool:
    return bool(ve_redacao) if ve_redacao is not None else not convidado


def redacao_tem_chave_propria(root, redacao) -> bool | None:
    """Whether ``redacao`` has its own AI key saved now (any provider): presence only, never any part of the key.
    None when the keys file cannot be read (segredos.ChavesIlegiveis) or does not accept that newsroom id."""
    import segredos
    try:
        return any(v.get('origem') == 'redacao' for v in segredos.resumo(Path(root), redacao).values())
    except (ValueError, OSError):
        return None


def _redacao_tem_chave_propria(root, conta) -> bool:
    """Whether the newsroom of ``conta`` has its own AI key saved now. An unreadable keys file counts as no: the
    bar then shows the own-key part only when there was spend with it."""
    redacao = redacao_do_gasto(root, conta)
    return redacao is not None and redacao_tem_chave_propria(root, redacao) is True


def situacao(root, conta, *, administrador=False, piloto=False) -> dict:
    """This month's spend and balance in reais (the quota bar of the interface).

    Each account sees its own; whoever sees the newsroom (``administrador``: the dono) also sees it.
    The installation's total is never shown. ``piloto``: the server is in the piloto mode, the only one where a
    newsroom's own key counts (P3c); only there may ``chave_propria`` come, and only when the newsroom has its own
    key or there was spend with it this month (the bar's part vanishes without an own key). A part whose sum holds an
    estimate (P94) says ``inclui_estimativa``; the field is absent otherwise.
    """
    orcamento, chaves = ler_orcamento(root), chaves_orcamento(conta, root)
    atual = _do_mes(_ler_gasto(root), mes())
    gastos, limite = _totais(atual, chaves), tetos(root, conta, orcamento)
    # Whoever does not see the newsroom is shown the own ceiling as set, never the lower newsroom's.
    teto_conta, teto_org = limite['conta' if administrador else 'pessoa'], limite['organizacao']
    usado_conta, usado_org = Decimal(gastos['conta']) / MICRO, Decimal(gastos['organizacao']) / MICRO
    tabela = tabela_precos(root)

    def bloco(usado, teto):
        centavos = usado.quantize(Decimal('0.01'), ROUND_HALF_UP)  # spend and balance add up to the ceiling
        return {'gasto_brl': str(centavos), 'teto_brl': str(teto.quantize(Decimal('0.01'))),
                'saldo_brl': str(max(Decimal(0), teto - centavos).quantize(Decimal('0.01'))), 'esgotada': usado >= teto}
    def marcar(parte, *entradas):
        if any((atual.get('estimado_' + grupo) or {}).get(chave) for grupo, chave in entradas):
            parte['inclui_estimativa'] = True
        return parte
    resposta = {'mes': mes(), 'moeda': 'BRL', 'conta': marcar(bloco(usado_conta, teto_conta), ('contas', chaves['conta'])),
                'cambio_brl_por_usd': str(cambio(root, tabela)), 'tabela_vigente_em': tabela['vigente_em']}
    if administrador:
        resposta['organizacao'] = marcar(bloco(usado_org, teto_org), ('organizacoes', chaves['organizacao']))
    # P40: what the newsroom's own key paid, apart (never in the service's quota above): the person's own, and the
    # newsroom's for whoever sees it. The person's block above counts both keys (its ceiling holds for both).
    # Only in the piloto, and only with an own key now or spend with it this month (> 0): without it, no '0.00'
    # (the dono's newsroom spend counts for the dono only; the others go by their own spend).
    if not piloto:
        return resposta
    propria = gasto_chave_propria(root, conta, chaves)
    if not (propria['conta'] > 0 or (administrador and propria['organizacao'] > 0)
            or _redacao_tem_chave_propria(root, conta)):
        return resposta
    em_reais = lambda micro: str((Decimal(micro) / MICRO).quantize(Decimal('0.01'), ROUND_HALF_UP))  # noqa: E731
    resposta['chave_propria'] = {'conta_brl': em_reais(propria['conta'])}
    if administrador:
        resposta['chave_propria']['organizacao_brl'] = em_reais(propria['organizacao'])
    marcar(resposta['chave_propria'], ('chaves_proprias_contas', chaves['conta']),
           *((('chaves_proprias', chaves['organizacao']),) if administrador else ()))
    return resposta


def _teto_batido(root, conta, totais, estimativa, *, convidado, ve_redacao, publico=False, chave_propria=False):
    """(cause, message) of the first ceiling ``totais`` (+ ``estimativa``) reaches: person, newsroom, installation.
    ``publico``: the message goes where others read it (the conversation), so it carries no number at all.
    ``chave_propria``: the newsroom's own key pays: only the person's ceiling as set holds (contract 8.5)."""
    limite, numeros = tetos(root, conta), not publico and _numeros_da_redacao(convidado, ve_redacao)
    usado = {k: Decimal(totais[k]) / MICRO for k in ('conta', 'organizacao', 'instalacao')}
    # The person's own number never carries the newsroom's ceiling to who does not see it: past the own
    # ceiling as set, the newsroom's refusal (without number) follows. With the own key, the service's quota of
    # the newsroom does not cap the person's either.
    teto_conta = limite['conta' if numeros and not chave_propria else 'pessoa']
    if usado['conta'] >= teto_conta or usado['conta'] + estimativa > teto_conta:
        return 'limite_cota_conta', (mensagem_cota_pessoa() if publico else mensagem_cota_conta(usado['conta'], teto_conta))
    if chave_propria:
        return None
    if usado['organizacao'] >= limite['organizacao'] or usado['organizacao'] + estimativa > limite['organizacao']:
        return 'limite_cota_organizacao', mensagem_cota_organizacao(
            usado['organizacao'] if numeros else None, limite['organizacao'] if numeros else None,
            redacao=_com_contas(root))
    if limite['instalacao'] is not None and (usado['instalacao'] >= limite['instalacao']
                                             or usado['instalacao'] + estimativa > limite['instalacao']):
        return 'limite_cota_instalacao', mensagem_cota_instalacao()
    return None


def conferir_antes(root, conta, modelo, *, convidado=False, ve_redacao=None, chave_propria=False):
    """Refuse the question before it starts when a balance does not cover the minimum estimate, or
    when the month's spend cannot be read or recorded (an unrecorded spend would have no ceiling).

    ``ve_redacao``: whether the asker may see the newsroom's numbers (the route decides, by the gate);
    None keeps the older rule (all but guests)."""
    chaves = chaves_orcamento(conta, root)
    somar_gasto(root, conta, 0, chaves)  # writes the ledger again: GastoSemRegistro when it cannot
    batido = _teto_batido(root, conta, gasto(root, conta, chaves), estimativa_minima_brl(root, modelo),
                          convidado=convidado, ve_redacao=ve_redacao, chave_propria=chave_propria)
    if batido:
        raise CotaEsgotada(batido[1])


def estouro(root, totais, *, conta=None, chave_propria=False):
    """(cause, message) when this month's totals (``somar_gasto``) reached a ceiling in the middle of a question,
    else None. The message is recorded in the conversation, which the colleagues of the case read: it never carries
    a number, whoever asked (B1 of P1). Who asked sees the numbers in the quota bar and in the direct refusal."""
    return _teto_batido(root, conta, totais, Decimal(0), convidado=True, ve_redacao=False, publico=True,
                        chave_propria=chave_propria)
