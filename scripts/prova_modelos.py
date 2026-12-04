"""Prova de qualidade do modelo por etapa (passo 4 da economia): a MESMA pergunta e o mesmo caso, uma rodada nova por
configuração, uma por vez, na ordem do lote, com um teto em reais para o lote inteiro.

    python scripts/prova_modelos.py --lote lote.json --teto-brl 110 --saida pasta --raiz PASTA_DE_DADOS --caso CASO \\
        --pergunta-arquivo P.txt [--intervalo 360]
    python scripts/prova_modelos.py --lote lote.json --teto-brl 110 --saida pasta --simulado [--intervalo 0]

lote.json: [{"nome": "a1", "modelos_por_etapa": {}, "codigo": "C:/arvore-publicada/scripts", "raiz": "C:/dados-copia-a"},
            {"nome": "c1", "modelos_por_etapa": {"inventario": "claude-haiku-5-5", ...}}, ...]
"nome" e "modelos_por_etapa" sempre; "codigo", "raiz", "caso" e "pergunta_arquivo" só quando diferem dos da linha de comando.
"provedor": "anthropic" (o padrão) ou "openai"; a pasta de dados da configuração tem de usar esse provedor (cada provedor com a sua
pasta de dados). "modelo": o modelo da conversa, quando não é o padrão da instalação. Com a OpenAI a conversa usa um modelo só
(modelos_por_etapa = {}, regra do produto). Todo modelo da configuração é do provedor dela, está na lista permitida da pasta de dados
e tem preço próprio em precos_modelos.json: um modelo sem preço próprio (o produto o contaria pelo preço mais alto) é recusado.
GPT Luna: o identificador e o preço vêm do dono, como os do GPT Sol em 21/11; até lá a prova o recusa por esta regra.

Outra árvore ("codigo": a pasta scripts dela): a configuração roda num processo à parte, que tira do caminho de import a pasta
deste comando, põe a pasta dada e confere que os módulos do produto vieram dela. O produto daquela árvore não muda: só este
arquivo vem da árvore nova. O que a árvore não tem (modelo por etapa, relatório por etapa) o comando não pede: modelos_por_etapa
tem de ser {} lá, e o custo por etapa sai dos registros de uso.

Antes de tudo, em cada árvore: o provedor da pasta de dados, cada modelo na lista permitida dela com preço próprio, e a chave do
provedor presente (só se ela existe, como o servidor a acharia; o valor não é lido aqui). Nada é gasto se algo falhar.
Cada configuração vira uma conversa nova, que congela os seus modelos por etapa (o ajuste global da instalação não muda). O teto
é conferido ANTES de cada chamada: atingido, a chamada seguinte não sai, a rodada para e o lote também (a última chamada pode
passar do teto pelo próprio valor). A chamada do classificador de escopo (item 13), antes da rodada, passa pelo teto como as
outras; o custo da configuração soma o que a rodada gravou dela, e os modelos da linha são os da rodada. Recusa ou erro de uma rodada
ficam anotados e o lote segue, e também a pergunta que o classificador barra (recusada antes). A chamada da OpenAI cortada depois
do primeiro evento não tem uso (P94): entra no teto pela estimativa do produto contada pelo lado caro (a entrada a 3 caracteres
por token, toda como gravação de cache, na faixa alta do modelo, e a saída pelo teto da chamada), e a linha e a tabela dizem "inclui
estimativa, pelo lado caro"; o registro do produto fica como a P94 decidiu. Uma resposta sem uso, ou com tudo zero, para o lote (uma chamada de verdade sempre tem entrada). O nome datado
de um modelo (gpt-6.1-sol-2026-11-20) usa o preço do modelo pedido. As tentativas do SDK ficam desligadas no comando: cada chamada
é um pedido só ao provedor, e o teto a vê. Por isso um 429 ou um 5xx para o lote na primeira vez: antes de uma rodada paga, confira
no painel do provedor o limite de tokens por minuto da conta (numa conta nova pode ser menor que um pedido da Mesa; o maior do
ensaio tem 142 mil tokens) e a faixa de serviço que vale para ela. --intervalo: segundos entre o fim
de uma rodada e o começo da seguinte (o cache do provedor dura 5 minutos; padrão 0).

A chave: só a que o servidor de API já usa (ambiente do servidor ou segredos de quem roda). Este comando não lê, não grava e
não imprime chave nenhuma; ela vai do servidor de API ao adaptador como numa pergunta da Mesa.

--simulado: o ensaio, sem chave e sem rede. O provedor simulado da régua da árvore de cada configuração (testes/linha_de_base.py),
no caso sintético dela, uma pasta temporária por configuração, com os modelos do lote acrescentados à lista permitida dessa pasta.
Com a OpenAI, o mesmo roteiro pela Responses API (testes/regua_openai.py: eventos de stream e a regra de cache da OpenAI), numa
pasta de dados cujo provedor é a OpenAI. Uma árvore sem regua_openai.py recusa o ensaio da OpenAI antes de tudo.

Saída: em --saida, resultado.json e tabela.md (custo por etapa e por faixa, trocas de modelo e o que regravaram) e, por
configuração, as saídas da rodada (publicação, registros de uso e de execução).
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
NOME = re.compile(r'[A-Za-z0-9_-]{1,40}')
# Names Windows keeps for devices: a folder with one of them cannot be made (con, nul, com1...), in any case.
RESERVADOS = re.compile(r'(con|prn|aux|nul|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3])', re.I)
MAXIMO_CONFIGURACOES = 20
ESPERA = 3 * 3600  # seconds a round may take
OPCIONAIS = ('codigo', 'raiz', 'caso', 'pergunta_arquivo', 'provedor', 'modelo')
PROVEDORES = {'anthropic': 'Anthropic', 'openai': 'OpenAI'}
ESTIMATIVA_NO_TETO = ('estimado pelo lado caro (a entrada a 3 caracteres por token, toda como gravação de cache, na faixa alta '
                      'do modelo; a saída pelo teto da chamada)')
REGUA_OPENAI = 'regua_openai.py'  # in the tree's testes: the linha de base's script by the Responses API (the rehearsal)
MODULOS = ('codex_apuracao', 'comum', 'custo', 'inferencia_api', 'segredos')
codex_apuracao = comum = custo = inferencia_api = segredos = ErroIA = None  # the product, from the tree that runs (``carregar``)


def carregar(codigo):
    """Import the product from ``codigo`` (a scripts folder) and nothing else: this command's own folder leaves the import
    path when it is another tree. Refuses when a module was already imported from elsewhere."""
    global codex_apuracao, comum, custo, inferencia_api, segredos, ErroIA
    codigo = Path(codigo).resolve()
    if codigo != SCRIPTS:
        sys.path[:] = [p for p in sys.path if Path(p or '.').resolve() != SCRIPTS]
    if str(codigo) not in sys.path:
        sys.path.insert(0, str(codigo))
    import codex_apuracao as a, comum as b, custo as c, inferencia_api as d, segredos as e  # noqa: E401
    for modulo in (a, b, c, d, e):
        if Path(modulo.__file__).resolve().parent != codigo:
            raise RuntimeError(f'{modulo.__name__} veio de {Path(modulo.__file__).parent}, e não de {codigo}.')
    codex_apuracao, comum, custo, inferencia_api, segredos, ErroIA = a, b, c, d, e, d.ErroIA


def ler_lote(caminho) -> list:
    """[{'nome', 'modelos_por_etapa': ((etapa, modelo), ...), opcionais}] of the batch file; ValueError for anything out of form.
    The models per stage of another tree are checked by that tree."""
    try:
        lote = json.loads(Path(caminho).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError(f'Lote ilegível: {exc}') from exc
    if not isinstance(lote, list) or not 1 <= len(lote) <= MAXIMO_CONFIGURACOES:
        raise ValueError(f'O lote é uma lista de 1 a {MAXIMO_CONFIGURACOES} configurações.')
    configuracoes, nomes = [], set()
    for item in lote:
        if not isinstance(item, dict) or not {'nome', 'modelos_por_etapa'} <= set(item) <= {'nome', 'modelos_por_etapa', *OPCIONAIS}:
            raise ValueError('Cada configuração tem "nome" e "modelos_por_etapa", e só pode ter também ' + ', '.join(OPCIONAIS) + '.')
        nome = item['nome']
        if not isinstance(nome, str) or not NOME.fullmatch(nome) or RESERVADOS.fullmatch(nome) or nome.casefold() in nomes:
            raise ValueError(f'Nome de configuração inválido, reservado ou repetido: {nome!r} (letras sem acento, números, _ e -, '
                             'até 40, sem con, nul, aux, prn, com1 a com9 nem lpt1 a lpt9; maiúscula e minúscula são o mesmo nome).')
        if any(not isinstance(item[k], str) or not item[k].strip() for k in OPCIONAIS if k in item):
            raise ValueError(f'{nome}: codigo, raiz, caso e pergunta_arquivo são textos.')
        nomes.add(nome.casefold())
        provedor = item.get('provedor', 'anthropic')
        if provedor not in PROVEDORES:
            raise ValueError(f'{nome}: provedor é "anthropic" ou "openai".')
        outra = 'codigo' in item and Path(item['codigo']).resolve() != SCRIPTS
        if outra and not isinstance(item['modelos_por_etapa'], dict):
            raise ValueError(f'{nome}: modelos_por_etapa é um objeto.')
        try:
            por_etapa = item['modelos_por_etapa'] if outra else _por_etapa(item['modelos_por_etapa'], provedor)
        except ValueError as exc:
            raise ValueError(f'{nome}: {exc}') from exc
        configuracoes.append({**{k: item[k] for k in OPCIONAIS if k in item}, 'nome': nome, 'provedor': provedor,
                              'modelos_por_etapa': tuple(por_etapa.items()) if outra else por_etapa})
    return configuracoes


def _por_etapa(valor, provedor='anthropic'):
    """The models per stage in the tree that runs, by the product's rule for the provider (OpenAI: none); a tree without
    them takes only {}."""
    if not hasattr(inferencia_api, 'modelos_por_etapa'):
        if valor:
            raise ValueError('Esta árvore não tem modelo por etapa: modelos_por_etapa tem de ser {}.')
        return ()
    return inferencia_api.modelos_por_etapa(valor, provedor)


def conferir(root, provedor, modelo, por_etapa, *, chave=True):
    """Before anything is spent: the data folder uses the configuration's provider; every model of the configuration (the
    conversation's, ``modelo`` or the installation's, and each stage's) is of that provider, in the folder's list and priced
    on its own; and, with ``chave``, the provider's key is there, as the server would find it (only whether it is: its value
    is not kept, shown or written)."""
    inferencia = inferencia_api.ler_inferencia(root)
    if inferencia.provedor != provedor:
        raise ValueError(f'A configuração é da {PROVEDORES[provedor]}, e a pasta de dados {root} usa {inferencia.provedor}: cada '
                         'provedor com a sua pasta de dados.')
    precos = {p['modelo']: p for p in custo.modelos_permitidos(root)}
    for nome in dict.fromkeys([modelo or inferencia.modelo, *(m for _, m in por_etapa)]):
        custo.conferir_modelo(root, provedor, nome)
        if precos[nome].get('preco_estimado'):
            raise ValueError(f'O modelo {nome} não tem preço próprio em precos_modelos.json: a prova não o conta pelo preço mais alto. '
                             'O identificador e o preço vêm do dono (é o caso do GPT Luna).')
    if chave and not segredos.origem_da_chave(root, provedor):
        raise ValueError(f'Sem chave da {PROVEDORES[provedor]} para a pasta de dados {root} (nem no ambiente do servidor, nem salva): '
                         'nada foi gasto.')


class Teto:
    """What the batch spent, in micro-reais, from each call's usage at the price table; checked before each call. ``parar``:
    why the batch stops though the ceiling was not reached (what was spent is not known). ``arquivo``: where the spend is
    written after each call, for the batch to read when the process of another tree dies."""

    def __init__(self, root, limite_micro, gasto=0, arquivo=None):
        self.root, self.limite, self.gasto, self.atingido, self.parar, self.arquivo = root, int(limite_micro), int(gasto), False, None, arquivo
        self.estimado = False  # a call was counted by the product's estimate (P94), not by a usage the provider reported
        self.tentativas_do_sdk = None  # 'desligadas' when the SDK's own retries were turned off for this batch (R3)
        self._gravar()

    def antes(self):
        if self.parar:
            raise ErroIA('O lote da prova parou: ' + self.parar, codigo='teto_lote')
        if self.gasto >= self.limite:
            self.atingido = True
            raise ErroIA('Teto do lote da prova atingido: a chamada seguinte não foi feita.', codigo='teto_lote')

    def somar(self, uso, modelo, pedido=None, *, alta=False):
        """``pedido``: the model the call asked for; its price stands in for a dated name of it that has none (R1). ``alta``: a
        model of two tiers at the high one (an estimated call)."""
        self.gasto += custo.custo_da_chamada(self.root, modelo, dict(uso), _do_mesmo_modelo(modelo, pedido), alta=alta)['micro_brl']
        self._gravar()

    def acertar(self, gasto):
        """At the end of a round: what the product recorded, when it is more than what the calls added."""
        self.gasto = max(self.gasto, int(gasto))
        self._gravar()

    def _gravar(self):
        if self.arquivo:
            provisorio = Path(f'{self.arquivo}.tmp')
            provisorio.write_text(json.dumps({'gasto_micro_brl': self.gasto}), encoding='utf-8')
            os.replace(provisorio, self.arquivo)


def _do_mesmo_modelo(modelo, pedido):
    """The requested model when the reported one is a dated name of it (gpt-6.1-sol-2026-11-20 of gpt-6.1-sol): its price is the
    fallback. Any other name keeps the table's rule (its own price, or the highest)."""
    if isinstance(modelo, str) and isinstance(pedido, str) and pedido and modelo.startswith(pedido + '-'):
        return pedido
    return None


def _sem_uso(uso) -> bool:
    """No usage, or one with every token zero: the adapters give zeros, not None, for a response without usage (B1); a real
    call always has input."""
    return uso is None or not custo.tokens_totais(uso)


# The product's estimate counts 3.5 characters per token; the dense end of its range is 3 (provedor_openai.CARACTERES_POR_TOKEN
# and FAIXA_CARACTERES_POR_TOKEN; a test keeps them equal, and the module is not imported here because another tree may run this
# command). In the ceiling the input goes at that end (R1 of the Coruja on 47ff5d7).
DENSO = Fraction(7, 2) / Fraction(3)


def _lado_caro(estimado, pedido) -> dict:
    """B2 (Maestro): the estimated call in the ceiling at its dearest: its input at the dense end of the estimate's range
    (``DENSO``), all of it as a cache write of 30 minutes (dearer than full input; the adapter asks no longer retention), and its
    output at the call's ceiling when it has one. The caller counts it at the model's high tier."""
    entrada, saida = int(estimado['entrada_total']), int(estimado['saida'])
    teto = pedido.get('max_tokens')
    if entrada < 0 or saida < 0:
        raise ValueError('estimativa negativa')
    entrada = math.ceil(entrada * DENSO)
    return {'entrada_sem_cache': 0, 'cache_leitura': 0, 'cache_escrita_30m': entrada,
            'saida': max(saida, teto if type(teto) is int and teto > 0 else 0)}


class ProvedorComTeto:
    """The provider of the round, behind the batch's ceiling. It never sees the key: the adapter got it already.

    A call the provider billed and that fails (cut at max_tokens, refused after writing, cut mid-stream) comes back as an
    error with its usage (P95): it is added before the error goes up. An OpenAI call cut after its first event reports no
    usage but carries the product's estimate (P94): it is added by the estimate at its dearest (``_lado_caro``, never less than
    the product records), and the round says so. Any other failure or answer whose usage is not known, or only in part, stops the
    batch: the ceiling cannot be held without knowing what was spent. The scope classifier's call (item 13, camada c), before the
    round, is paid like the others and goes through the ceiling the same way (``classificar``)."""

    def __init__(self, provedor, teto):
        self.provedor, self.teto = provedor, teto
        cliente = getattr(provedor, 'cliente', None)
        if hasattr(cliente, 'with_options'):  # the SDK's client: its retries before the stream opens would be calls the ceiling never sees (R3)
            provedor.cliente = cliente.with_options(max_retries=0)
            teto.tentativas_do_sdk = 'desligadas'

    def gerar(self, **pedido):
        return self._pelo_teto(self.provedor.gerar, pedido)

    def classificar(self, **pedido):
        return self._pelo_teto(self.provedor.classificar, pedido)

    def _pelo_teto(self, chamar, pedido):
        """One call of the provider: the ceiling checked before it, and what it cost added after it (or the batch stopped)."""
        self.teto.antes()
        try:
            resposta = chamar(**pedido)
        except ErroIA as erro:
            if not self._estimada(erro, pedido):
                if not _sem_uso(getattr(erro, 'uso', None)):
                    self.teto.somar(erro.uso, getattr(erro, 'modelo', None) or pedido['modelo'], pedido['modelo'])
                if _sem_uso(getattr(erro, 'uso', None)) or getattr(erro, 'uso_parcial', False) or getattr(erro, 'uso_desconhecido', False):
                    self.teto.parar = (f'uma chamada falhou ({getattr(erro, "codigo", None) or "erro"}) sem uso conhecido por inteiro: '
                                       'não se sabe quanto o provedor cobrou.')
            raise
        except Exception:
            self.teto.parar = 'uma chamada falhou com um erro inesperado: não se sabe quanto o provedor cobrou.'
            raise
        if not self._estimada(resposta, pedido):
            if getattr(resposta, 'uso_desconhecido', False) or _sem_uso(resposta.uso):
                self.teto.parar = 'uma resposta veio sem uso (ou com tudo zero): não se sabe quanto o provedor cobrou.'
            else:
                self.teto.somar(resposta.uso, resposta.modelo or pedido['modelo'], pedido['modelo'])
                if getattr(resposta, 'uso_parcial', False):
                    self.teto.parar = 'uma resposta veio com uso parcial: não se sabe quanto o provedor cobrou.'
        return resposta

    def _estimada(self, saida, pedido) -> bool:
        """The call is counted by the product's estimate (P94), at its dearest (B2): added, marked, and the batch goes on. An
        estimate that cannot be counted stops the batch (R2)."""
        estimado = getattr(saida, 'uso_estimado', None)
        if not (estimado and getattr(saida, 'uso_desconhecido', False)):
            return False
        try:
            self.teto.somar(_lado_caro(estimado, pedido), getattr(saida, 'modelo', None) or pedido['modelo'], pedido['modelo'],
                            alta=True)
        except Exception:  # noqa: BLE001 - a malformed estimate: what was spent is not known
            self.teto.parar = 'uma chamada cortada trouxe uma estimativa que não se conta: não se sabe quanto o provedor cobrou.'
            return True
        self.teto.estimado = True
        return True


def servidor_da_configuracao(classe, por_etapa, modelo=None):
    """The API server of one configuration: its catalog gives the conversation's model (``modelo``, else the installation's)
    and the models per stage of the batch, not the installation's. The conversation freezes both."""
    class Servidor(classe):
        def _catalogo(self, params):
            catalogo = super()._catalogo(params)
            entrada = {k: v for k, v in catalogo['data'][0].items() if k != 'modelosPorEtapa'}
            return {**catalogo, 'data': [{**entrada, **({'model': modelo} if modelo else {}),
                                          **({'modelosPorEtapa': dict(por_etapa)} if por_etapa else {})}]}
    return Servidor


def custo_por_etapa(root, run):
    """The product's report when the tree has it; else, per stage, the models, calls and reais of the usage records."""
    if hasattr(custo, 'custo_por_etapa'):
        return custo.custo_por_etapa(root, run)
    etapas = {}
    for caminho in sorted((Path(run) / 'saidas').glob('api_uso_*.json')):
        try:
            registro = comum.ler_json(caminho)
        except (OSError, ValueError):
            continue
        if not isinstance(registro, dict):
            continue
        dados = etapas.setdefault(registro.get('etapa') or 'sem_etapa', {'modelos': [], 'chamadas': 0, 'micro_brl': 0, 'chamadas_faixa_alta': 0})
        if registro.get('modelo') and registro['modelo'] not in dados['modelos']:
            dados['modelos'].append(registro['modelo'])
        dados['chamadas'] += 1
        dados['micro_brl'] += ((registro.get('custo') or {}).get('micro_brl') or 0)
    return {'etapas': etapas, 'trocas': []}


def _classificador_gravado(run) -> int:
    """Micro-reais of the scope classifier's call (item 13, camada c), before the round, as the round's record keeps it
    (``registro.json``, ``escopo.classificador.custo_brl``, the reais it was billed); 0 without it (a tree from before the item
    13, the "Enviar mesmo assim") or when it cannot be read. Read from the record, and not from the tree's report, because the
    report of another tree may not count it."""
    try:
        escopo = comum.ler_json(Path(run) / 'registro.json').get('escopo') or {}
        reais = Decimal(str((escopo.get('classificador') or {}).get('custo_brl')))
    except (OSError, ValueError, AttributeError, ArithmeticError):
        return 0
    return int((reais * 1_000_000).to_integral_value(ROUND_HALF_UP)) if reais.is_finite() and reais >= 0 else 0


def _aguardar(manager, identificador, espera):
    limite = time.monotonic() + espera
    cursor = 0
    while True:
        resposta = manager.eventos(identificador, after=cursor, wait=1)
        if resposta['conversa']['estado'] not in codex_apuracao.ACTIVE:
            return resposta['conversa']
        cursor = resposta.get('cursor', cursor)
        if time.monotonic() > limite:
            raise TimeoutError('A rodada passou do tempo de espera.')


def rodar_uma(root, caso, pergunta, nome, por_etapa, criar_provedor, classe, saida, teto, espera=ESPERA, modelo=None) -> dict:
    """One configuration, one new conversation. Never raises for the round's own refusal or error: it is written down."""
    linha = {'nome': nome, 'modelos_por_etapa': dict(por_etapa), 'estado': 'nao_rodou'}
    if teto.gasto >= teto.limite:
        teto.atingido = True
        return {**linha, 'motivo': 'teto do lote atingido antes desta configuração'}
    fabrica = lambda r, callback: servidor_da_configuracao(classe, por_etapa, modelo)(r, callback, criar_provedor=criar_provedor)  # noqa: E731
    manager = codex_apuracao.Conversas(root, fabrica)
    try:
        try:
            resposta = manager.perguntar({'caso': caso, 'pergunta': pergunta})
        except (ValueError, ErroIA) as exc:
            return {**linha, 'estado': 'recusada_antes', 'motivo': str(exc)[:500]}
        if 'conversa' not in resposta:  # the scope classifier kept the question out (item 13, camada c): no round to wait for
            categoria = (resposta.get('trava') or {}).get('categoria')
            return {**linha, 'estado': 'recusada_antes',
                    'motivo': f'o classificador de escopo não deixou a pergunta seguir ({categoria}); a chamada dele está no gasto do lote'}
        identificador = resposta['conversa']
        conversa = _aguardar(manager, identificador, espera)
        ctx = manager.contexts[identificador]
        run = ctx.get('run')
        situacao = ctx['meta'].get('situacao') or {}
        linha.update(estado=conversa['estado'], rodada=run.name if run else None,
                     situacao={k: situacao.get(k) for k in ('codigo', 'causa', 'mensagem')} if situacao else None,
                     mesa=ctx['meta'].get('instrucoes'))  # what the round froze from the prompts of its data folder
        if run:
            micro, modelos = custo.custo_da_rodada(run)
            # The scope classifier's call (item 13), before the round, is paid and in the ceiling: the configuration's cost has it
            # too, as the round recorded it. The models stay the round's: the classifier is out of the choice per stage.
            linha.update(custo_micro_brl=micro + _classificador_gravado(run), modelos=sorted(modelos),
                         por_etapa=custo_por_etapa(root, run))
            if (run / 'saidas').is_dir():
                try:
                    shutil.copytree(run / 'saidas', saida / nome / 'saidas')
                except OSError as exc:  # the round is paid: its line goes out all the same
                    linha['aviso'] = f'Saídas da rodada não copiadas: {type(exc).__name__}.'
    except TimeoutError as exc:
        linha.update(estado='sem_fim', motivo=str(exc), gasto_ao_menos=True)
        teto.parar = ('a rodada passou do tempo de espera com uma chamada que pode estar no ar e ser cobrada depois: o gasto é ao '
                      'menos o registrado.')
    finally:
        manager.close()
        limite = time.monotonic() + 60
        while any(w.is_alive() for w in manager.workers) and time.monotonic() < limite:
            time.sleep(0.2)
    return linha


def _em_reais(micro):
    return str((Decimal(micro) / 1_000_000).quantize(Decimal('0.01'), ROUND_HALF_UP))


BASES = {'viradas_sem_troca': 'pelas viradas de etapa sem troca desta rodada', 'teto': 'pelo prompt da chamada anterior (teto)'}


def linha_da_troca(troca) -> str:
    """What a change of model cost MORE (custo.custo_por_etapa says how), and what the first call of the new model wrote in all."""
    a_mais = f'R$ {_em_reais(troca["micro_brl_a_mais"])}' if 'micro_brl_a_mais' in troca else 'sem valor'
    gravado = f', R$ {_em_reais(troca["micro_brl_gravado"])}' if 'micro_brl_gravado' in troca else ''
    if 'tokens_que_leria_sem_troca' not in troca:  # the report of a tree without it
        return f'Troca em {troca["etapa"]}: {troca["de"]} -> {troca["para"]}'
    return (f'Troca em {troca["etapa"]}: {troca["de"]} -> {troca["para"]}; custo a mais {a_mais}. A primeira chamada do modelo novo '
            f'gravou {troca["tokens_gravados"]} tokens{gravado}; sem a troca, leria {troca["tokens_que_leria_sem_troca"]} deles do '
            f'cache, estimado {BASES.get(troca.get("base"), troca.get("base"))}.')


def tabela(resultado) -> str:
    linhas = ['# Prova de modelo por etapa', '', f'Gasto do lote: R$ {_em_reais(resultado["gasto_micro_brl"])} de '
              f'R$ {_em_reais(resultado["teto_micro_brl"])}' + (' (teto atingido)' if resultado['teto_atingido'] else ''),
              *([f'O lote parou: {resultado["parou"]}'] if resultado.get('parou') else []),
              *([f'O gasto inclui estimativa de chamada cortada da OpenAI (P94), {ESTIMATIVA_NO_TETO}.']
                if resultado.get('inclui_estimativa') else []),
              *(['Tentativas do SDK: desligadas no comando (cada chamada é um pedido só ao provedor, e o teto a vê).']
                if resultado.get('tentativas_do_sdk') == 'desligadas' else []), '']
    for item in resultado['configuracoes']:
        linhas += [f'## {item["nome"]}: {item["estado"]}', '', 'Modelos por etapa: ' + (json.dumps(item['modelos_por_etapa'],
                   ensure_ascii=False) if item['modelos_por_etapa'] else 'nenhum (o da conversa em todas)')]
        if item.get('provedor', 'anthropic') != 'anthropic' or item.get('modelo'):
            linhas.append(f'Provedor: {PROVEDORES.get(item.get("provedor"), item.get("provedor"))}'
                          + (f'; modelo da conversa: {item["modelo"]}' if item.get('modelo') else ''))
        if item.get('codigo'):
            linhas.append(f'Árvore: {item["codigo"]}')
        if item.get('arvore') and item['arvore'].get('commit'):
            linhas.append(f'Commit: {item["arvore"]["commit"]}' + (' (com mudanças fora do commit)' if item['arvore']['alterada'] else ''))
        elif item.get('arvore'):
            linhas.append(f'Commit: nenhum ({item["arvore"]["motivo"]})')
        if item.get('mesa'):
            linhas.append(f'Instruções congeladas: modo {item["mesa"].get("modo")}, MESA.md {item["mesa"].get("versao")} '
                          f'(sha256 {item["mesa"].get("sha256")}), prompts {item["mesa"].get("versao_prompts")}')
        if item.get('gasto_inclui_estimativa'):
            linhas.append('Gasto: inclui estimativa (uma chamada da OpenAI cortada sem uso informado entrou pela estimativa do '
                          f'produto, {ESTIMATIVA_NO_TETO}, não por uso real).')
        if item.get('gasto_ao_menos'):
            linhas.append('Gasto: ao menos o registrado (a rodada parou com uma chamada que pode estar no ar).')
        if item.get('motivo') or item.get('situacao'):
            linhas.append('Motivo: ' + (item.get('motivo') or (item['situacao'] or {}).get('mensagem') or ''))
        if 'custo_micro_brl' in item:
            linhas += [f'Total: R$ {_em_reais(item["custo_micro_brl"])}', '', '| etapa | modelos | chamadas | faixa alta | R$ |',
                       '|---|---|---|---|---|']
            for etapa, d in item['por_etapa']['etapas'].items():
                linhas.append(f'| {etapa} | {", ".join(d["modelos"])} | {d["chamadas"]} | {d["chamadas_faixa_alta"]} | '
                              f'{_em_reais(d["micro_brl"])} |')
            for troca in item['por_etapa']['trocas']:
                linhas.append('\n' + linha_da_troca(troca))
        linhas.append('')
    return '\n'.join(linhas) + '\n'


# --- one configuration, in this process (this tree) -----------------------------------------------------------------------

def _ensaio_raiz(pasta, nome, modelos, provedor='anthropic'):
    """(root, case, question, ruler) of the rehearsal: the synthetic case of the ruler of the tree that runs, in a folder of its
    own, with the batch's models in its allowed list. With OpenAI, the ruler is the tree's regua_openai (the same script, by the
    Responses API, in a data folder whose provider is OpenAI); a tree without it refuses."""
    testes = Path(custo.__file__).resolve().parent.parent / 'testes'
    if str(testes) not in sys.path:
        sys.path.insert(1, str(testes))
    import linha_de_base as regua
    if provedor != 'anthropic':
        if not (testes / REGUA_OPENAI).is_file():
            raise ValueError('O ensaio da OpenAI precisa da régua da OpenAI (testes/regua_openai.py), que esta árvore não tem: o ensaio '
                             'desta configuração não roda.')
        import regua_openai as regua
    root = Path(pasta) / nome
    root.mkdir()
    regua.montar(root)
    config = comum.ler_json(root / 'configuracao.json')
    permitidos = list(dict.fromkeys(custo.ler_orcamento(root)['modelos_permitidos'] + list(modelos)))
    comum.escrever_json(root / 'configuracao.json', {**config, 'orcamento': {**(config.get('orcamento') or {}), 'modelos_permitidos': permitidos}})
    base = regua.regua if provedor != 'anthropic' else regua  # the linha de base itself
    return root, base.CASO, base.PERGUNTA, regua


def _commit(pasta) -> dict:
    """The commit of the tree whose ``scripts`` is ``pasta``: {'commit', 'alterada'} when that tree is itself the root of a
    git repository (a worktree or a clone), else {'commit': None, 'motivo'}. A copy inside another repository is not that
    repository's commit. ``alterada``: a tracked file of the tree changed after the commit, or a file git does not track in
    scripts/ or prompts/ (it would be imported or frozen); __pycache__ and what .gitignore leaves out do not count."""
    arvore = Path(pasta).resolve().parent
    git = ['git', '-C', str(arvore)]
    try:
        topo = subprocess.run([*git, 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=60)
        if topo.returncode:
            return {'commit': None, 'motivo': 'a árvore não está num repositório git'}
        if Path(topo.stdout.strip()).resolve() != arvore:
            return {'commit': None, 'motivo': f'a árvore não é a raiz de um repositório git (worktree ou clone): está dentro de {topo.stdout.strip()}'}
        cabeca = subprocess.run([*git, 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=60)
        mudados = subprocess.run([*git, 'status', '--porcelain', '--untracked-files=no'], capture_output=True, text=True, timeout=60)
        soltos = subprocess.run([*git, 'status', '--porcelain', '--untracked-files=all', '--', 'scripts', 'prompts'],
                                capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return {'commit': None, 'motivo': 'git não respondeu'}
    if cabeca.returncode:
        return {'commit': None, 'motivo': 'o repositório não tem commit'}
    novos = [linha for linha in soltos.stdout.splitlines() if linha.startswith('??') and '__pycache__/' not in linha]
    return {'commit': cabeca.stdout.strip(),
            'alterada': bool(mudados.stdout.strip()) or bool(novos) or bool(mudados.returncode or soltos.returncode)}


def uma(cfg, padrao, saida, limite_micro, gasto_micro, simulado, so_conferir=False, arquivo_gasto=None) -> dict:
    """One configuration in this process. ``padrao``: raiz, caso, pergunta_arquivo of the command line."""
    provedor, modelo = cfg.get('provedor', 'anthropic'), cfg.get('modelo')
    por_etapa = (cfg['modelos_por_etapa'] if isinstance(cfg['modelos_por_etapa'], tuple)
                 else _por_etapa(cfg['modelos_por_etapa'], provedor))
    with ExitStack() as pilha:
        if simulado:
            pasta = pilha.enter_context(tempfile.TemporaryDirectory(prefix='vlado-prova-ensaio-'))
            root, caso, pergunta, regua = _ensaio_raiz(pasta, cfg['nome'], [m for _, m in por_etapa] + ([modelo] if modelo else []),
                                                       provedor)
            base = regua.regua if provedor != 'anthropic' else regua  # the linha de base itself
            for dono, nome in base.PORTAS_DA_REDE:
                pilha.enter_context(mock.patch.object(dono, nome, base._sem_rede))
            pilha.enter_context(mock.patch.dict(os.environ))
            for nome in inferencia_api.CHAVES.values():
                os.environ.pop(nome, None)
            classe = base.ServidorSimulado
        else:
            root = Path(cfg.get('raiz') or padrao['raiz']).resolve()
            caso = cfg.get('caso') or padrao['caso']
            pergunta = Path(cfg.get('pergunta_arquivo') or padrao['pergunta_arquivo']).read_text(encoding='utf-8').strip()
            fabrica, classe = inferencia_api.criar_provedor_padrao, inferencia_api.ServidorAPI
        conferir(root, provedor, modelo, por_etapa, chave=not simulado)
        if so_conferir:
            return {'nome': cfg['nome'], 'conferida': True}
        if simulado:  # the simulated client of this round only, after the checks
            if provedor != 'anthropic':
                import provedor_openai
                cliente = regua.ClienteOpenAI(base.PERFIS['sem_recusa'])
                fabrica = lambda inferencia, chave: provedor_openai.ProvedorOpenAI(chave, cliente=cliente)  # noqa: E731
            else:
                import provedor_anthropic
                cliente = regua.Cliente(regua.PERFIS['sem_recusa'], regua.Medidor())
                fabrica = lambda inferencia, chave: provedor_anthropic.ProvedorAnthropic(chave, cliente=cliente)  # noqa: E731
        teto = Teto(root, limite_micro, gasto_micro, arquivo_gasto)
        criar = lambda inferencia, chave: ProvedorComTeto(fabrica(inferencia, chave), teto)  # noqa: E731
        linha = rodar_uma(root, caso, pergunta, cfg['nome'], por_etapa, criar, classe, saida, teto, modelo=modelo)
        if 'custo_micro_brl' in linha:  # the round's cost as the product recorded it, when it is more
            teto.acertar(gasto_micro + linha['custo_micro_brl'])
    produto = Path(codex_apuracao.__file__).resolve().parent
    return {**linha, 'provedor': provedor, **({'modelo': modelo} if modelo else {}), **({'codigo': cfg['codigo']} if cfg.get('codigo') else {}),
            **({'gasto_inclui_estimativa': True} if teto.estimado else {}),
            **({'tentativas_do_sdk': teto.tentativas_do_sdk} if teto.tentativas_do_sdk else {}), 'produto': str(produto), 'arvore': _commit(produto),
            'gasto_micro_brl': teto.gasto, 'teto_atingido': teto.atingido, **({'parou': teto.parar} if teto.parar else {})}


# --- one configuration of another tree, in a process of its own ----------------------------------------------------------

def _ler_gasto(arquivo) -> int:
    gasto = json.loads(Path(arquivo).read_text(encoding='utf-8'))['gasto_micro_brl']
    if type(gasto) is not int or gasto < 0:
        raise ValueError('gasto ilegível')
    return gasto


def _ultima_linha(texto):
    """The last line of the child's error, without anything shaped like a key."""
    linha = (texto.strip().splitlines() or ['sem mensagem'])[-1][:500]
    return re.sub(r'(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]+', r'\1...', linha)


def _filho(cfg, padrao, saida, limite_micro, gasto_micro, simulado, so_conferir=False) -> dict:
    with tempfile.TemporaryDirectory(prefix='vlado-prova-filho-') as pasta:
        entrada, resposta, gasto = Path(pasta) / 'pedido.json', Path(pasta) / 'resposta.json', Path(pasta) / 'gasto.json'
        pedido = {'cfg': {**cfg, 'modelos_por_etapa': dict(cfg['modelos_por_etapa'])}, 'padrao': padrao, 'saida': str(saida),
                  'limite': limite_micro, 'gasto': gasto_micro, 'simulado': simulado, 'so_conferir': so_conferir, 'arquivo_gasto': str(gasto)}
        entrada.write_text(json.dumps(pedido, ensure_ascii=False), encoding='utf-8')
        try:
            processo = subprocess.run([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--filho', str(entrada), str(resposta)],
                                      capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=ESPERA + 600)
            codigo, saiu = processo.returncode, processo.stderr
        except subprocess.TimeoutExpired as exc:  # killed by the time limit: the same as a process that died
            codigo, saiu = 'tempo esgotado', exc.stderr if isinstance(exc.stderr, str) else ''
        if resposta.is_file():
            try:
                return json.loads(resposta.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
        erro = _ultima_linha(saiu or '')
        if so_conferir:
            raise ValueError(f'{cfg["nome"]} ({cfg["codigo"]}): {erro}')
        # The process died: what it spent is what it wrote after its last call; without it, nothing can be known. Either way
        # the batch stops.
        try:
            gastou, parou = _ler_gasto(gasto), (f'o processo da outra árvore terminou sem resposta (código {codigo}); o gasto é ao menos o '
                                                'que ele gravou: a chamada que estava no ar não está nele.')
        except (OSError, ValueError, KeyError, TypeError):
            gastou, parou = gasto_micro, (f'o processo da outra árvore terminou sem resposta (código {codigo}) e o gasto '
                                          'dele não pôde ser lido: não se sabe quanto o provedor cobrou.')
        return {'nome': cfg['nome'], 'modelos_por_etapa': dict(cfg['modelos_por_etapa']), 'codigo': cfg['codigo'], 'estado': 'erro_do_processo',
                'motivo': erro, 'gasto_micro_brl': max(gastou, gasto_micro), 'teto_atingido': False, 'parou': parou}


def _rodar_filho(entrada, resposta):
    pedido = json.loads(Path(entrada).read_text(encoding='utf-8'))
    carregar(pedido['cfg']['codigo'])
    linha = uma(pedido['cfg'], pedido['padrao'], Path(pedido['saida']), pedido['limite'], pedido['gasto'], pedido['simulado'],
                pedido['so_conferir'], pedido.get('arquivo_gasto'))
    Path(resposta).write_text(json.dumps(linha, ensure_ascii=False, default=str), encoding='utf-8')


# --- the batch ---------------------------------------------------------------------------------------------------------------

def provar(configuracoes, padrao, teto_brl, saida, simulado, intervalo=0) -> dict:
    """The batch, in its order, one configuration at a time; each of another tree in a process of its own."""
    saida = Path(saida)
    outra = lambda cfg: 'codigo' in cfg and Path(cfg['codigo']).resolve() != SCRIPTS  # noqa: E731
    limite = int(Decimal(str(teto_brl)) * 1_000_000)
    for cfg in configuracoes:  # every check of every tree before anything is spent
        try:
            (_filho if outra(cfg) else uma)(cfg, padrao, saida, limite, 0, simulado, so_conferir=True)
        except ValueError as exc:
            raise ValueError(f'{cfg["nome"]}: {exc}') from exc
    saida.mkdir(parents=True, exist_ok=False)
    resultado = {'teto_micro_brl': limite, 'configuracoes': [], 'gasto_micro_brl': 0, 'teto_atingido': False}
    for n, cfg in enumerate(configuracoes):
        if n and intervalo:
            time.sleep(intervalo)
        linha = (_filho if outra(cfg) else uma)(cfg, padrao, saida, limite, resultado['gasto_micro_brl'], simulado)
        resultado['gasto_micro_brl'], resultado['teto_atingido'] = linha.pop('gasto_micro_brl'), linha.pop('teto_atingido')
        parou = linha.pop('parou', None)
        resultado['configuracoes'].append(linha)
        if linha.get('gasto_inclui_estimativa'):
            resultado['inclui_estimativa'] = True
            resultado['estimativa_no_teto'] = ESTIMATIVA_NO_TETO
        if linha.get('tentativas_do_sdk'):
            resultado['tentativas_do_sdk'] = linha['tentativas_do_sdk']
        if parou:
            resultado['parou'] = parou
        _gravar_resultado(saida, resultado, configuracoes)  # after each one: a failure later leaves what was spent written
        print(f'{cfg["nome"]}: {linha["estado"]}' + (f', R$ {_em_reais(linha["custo_micro_brl"])}' if 'custo_micro_brl' in linha else ''),
              flush=True)
        if resultado['teto_atingido'] or parou:
            break
    return _gravar_resultado(saida, resultado, configuracoes)


def _gravar_resultado(saida, resultado, configuracoes) -> dict:
    feitas = {c['nome'] for c in resultado['configuracoes']}
    parado = resultado['teto_atingido'] or resultado.get('parou')
    completo = {**resultado, 'configuracoes': resultado['configuracoes'] + [
        {'nome': c['nome'], 'modelos_por_etapa': dict(c['modelos_por_etapa']), 'estado': 'nao_rodou',
         'motivo': ('teto do lote atingido' if resultado['teto_atingido'] else 'o lote parou') if parado else 'ainda não rodou'}
        for c in configuracoes if c['nome'] not in feitas]}
    comum.escrever_json(saida / 'resultado.json', completo)
    (saida / 'tabela.md').write_text(tabela(completo), encoding='utf-8')
    return completo


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--lote', required=True)
    parser.add_argument('--teto-brl', required=True, type=Decimal)
    parser.add_argument('--saida', required=True)
    parser.add_argument('--simulado', action='store_true')
    parser.add_argument('--intervalo', type=int, default=0)
    parser.add_argument('--raiz')
    parser.add_argument('--caso')
    parser.add_argument('--pergunta-arquivo')
    args = parser.parse_args(argv)
    if not args.teto_brl > 0:
        parser.error('--teto-brl deve ser positivo.')
    if args.intervalo < 0:
        parser.error('--intervalo não pode ser negativo.')
    configuracoes = ler_lote(args.lote)
    if not args.simulado and not all(c.get(k) or getattr(args, k) for c in configuracoes for k in ('raiz', 'caso', 'pergunta_arquivo')):
        parser.error('sem --simulado: --raiz, --caso e --pergunta-arquivo (na linha de comando ou em cada configuração).')
    padrao = {'raiz': args.raiz, 'caso': args.caso, 'pergunta_arquivo': args.pergunta_arquivo}
    return provar(configuracoes, padrao, args.teto_brl, args.saida, args.simulado, args.intervalo)


if __name__ == '__main__' and sys.argv[1:2] == ['--filho']:
    sys.stdout.reconfigure(encoding='utf-8')
    _rodar_filho(sys.argv[2], sys.argv[3])
elif __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    carregar(SCRIPTS)
    main()
else:
    carregar(SCRIPTS)
