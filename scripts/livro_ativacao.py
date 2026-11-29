"""Ativação do livro de registros por caso (P66, commit 3): a ficha, a primeira passada, o estado de cada caso e o que o operador faz.

O livro (``livro_registros``) só vale num caso depois de **ativado**. A ativação é um ato registrado: uma linha ``atestado`` por registro, com o hash do último
evento **de hoje**, depois de rodar a leitura do próprio mecanismo, e **por último** a linha ``ativacao`` (quando, por quem, quantos registros, um hash do conjunto),
que fecha o conjunto: o livro não aceita atestado depois dela. Um registro cujo histórico já é divergente **não é atestado** (fica sem linha, e o livro o acusa).

**Ficha.** ``casos/.livro/<caso>.json``, **fora** da pasta do caso (como ``casos/.aviso_sigilo/<caso>.json``): ``{formato, ativado_em, por, ativacao: {n, hash},
ponta: {linhas, hash}}``. Sem o id do caso dentro (o id só está no nome do arquivo) e sem nenhum nome. A ficha prende a linha de ativação do livro: um livro
trocado por outro, mesmo com a cadeia consistente, não bate com ela **se a troca alcança a linha de ativação ou as anteriores** (o hash dela cobre a cadeia até ela;
as linhas depois dela e a ``ponta`` da ficha, que se grava e nunca se confere, não são prendidas). Mover ``casos/<caso>`` para fora e devolvê-lo sem ``livro/`` deixa a ficha: «livro ausente».
O apagamento definitivo leva a ficha junto (uma linha em ``apagamento._escopo``, **da Viga**, ainda não escrita): este módulo nunca apaga ficha.

**Estado do caso** (``estado_do_caso``): ``inativo`` (a primeira passada nunca rodou: tudo como antes do livro), ``ativo``, ``nao_ativado`` (sem ficha depois da primeira
passada: caso que o produto não criou), ``livro_ausente``, ``livro_diferente_da_ficha``, ``ficha_ilegivel`` e ``em_apagamento`` (``apagamento.pendente_do_caso``).
Todos menos ``inativo`` e ``ativo`` fecham a fonte protegida (o commit 4 a liga): protege todos os documentos.

**Sem texto livre no livro nem na ficha.** Quem ativa é um código (``livro.ATIVADORES``: ``primeira_passada``, ``caso_criado``, ``operador``) e o motivo de um ato do
operador, um código de ``livro.RAZOES``. Quem operou (o usuário do sistema) e a razão em palavras não são gravados aqui: o livro e a ficha nunca guardam nome.

**Primeira passada** (``passada_da_subida``): na subida do servidor, sob a trava do cadastro e **só depois** de o apagamento ter sido retomado, ativa os casos que
existem e grava ``ajustes/livro.json`` (``{formato, ativado_em, primeira_passada_em}``, sem id de caso). **Depois dela a partida não ativa caso nenhum:** só o
produto (caso criado por ele: ``ativar_caso`` na criação) ou o operador (``scripts/ativar_livro.py``). A partida também resolve as pendências do livro: intenção com o
evento que bate ganha a confirmação; intenção sem evento vira ``abandono`` **menos em ``origens``**, onde só uma nova gravação humana do mesmo registro, ou o operador, a encerra.

**Operador.** ``scripts/ativar_livro.py`` (``--caso``, ``--reativar``, ``--reconciliar``, ``--encerrar-pendencia``) é o caminho de quem tem o disco e a conta do servidor, **não**
uma proteção: quem pode reescrever o livro e os registros pode também rodá-lo. Por isso exige a razão, a confirmação de que a Mesa está parada, a trava do cadastro, e grava
o ato no livro (``por: operador``), onde ele aparece e é contado.

``ADAPTADOR_PROVISORIO``: ``apagamento.pendente_do_caso`` ainda não existe (é da Viga). Enquanto não existir, ``_pendente_do_caso`` responde SIM (fecha). Um teste reprova a
mistura: se a função existir e este sinal continuar ligado, o teste falha até alguém trocar o adaptador pela chamada direta e desligar o sinal.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import livro_registros as livro
from comum import dentro

FICHAS = 'casos/.livro'
FICHA_TEMPORARIA = '.ficha.tmp'
AJUSTES = 'ajustes/livro.json'
AJUSTES_TEMPORARIO = 'ajustes/.livro.tmp'
ADAPTADOR_PROVISORIO = True
# O que a partida NÃO encerra sozinha: a pendência destas coleções fica até uma gravação humana (ou o operador). O commit 4 liga 'origens'.
PROTEGEM_ATE_HUMANO = frozenset({'origens'})
ESTADOS_QUE_FECHAM = frozenset({'nao_ativado', 'livro_ausente', 'livro_diferente_da_ficha', 'ficha_ilegivel', 'em_apagamento'})
HASH = re.compile(r'[a-f0-9]{64}')
# Os módulos cujos registros o livro cobre; cada um chama ``livro_registros.registrar_mecanismo`` ao ser importado. O commit 4 acrescenta 'origens'.
MECANISMOS_LIGADOS: tuple = ()


def carregar_mecanismos() -> None:
    import importlib
    for nome in MECANISMOS_LIGADOS:
        importlib.import_module(nome)


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', '')


def _pendente_do_caso(root: Path, caso: str) -> bool:
    """O caso tem apagamento pendente (item da lixeira, manifesto de apagamento ou quarentena)? Provisório: fecha (SIM) até a função da Viga existir."""
    try:
        import apagamento
        funcao = getattr(apagamento, 'pendente_do_caso', None)
    except Exception:  # noqa: BLE001
        funcao = None
    if funcao is None:
        return True
    try:
        return bool(funcao(root, caso))
    except Exception:  # noqa: BLE001 - não lança, e na dúvida fecha
        return True


def _bytes(valor: dict) -> bytes:
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, indent=1).encode('utf-8') + b'\n'


def _escrever(destino: Path, temporario: Path, valor: dict) -> None:
    """Escrita atômica com temporário de **nome fixo, sem id** (uma queda deixa um arquivo sem id; a próxima escrita ou a partida o apaga)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    if temporario.exists():
        temporario.unlink()
    descritor = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0))
    try:
        os.write(descritor, _bytes(valor))
        os.fsync(descritor)
    finally:
        os.close(descritor)
    os.replace(temporario, destino)
    if os.name != 'nt':
        pai = os.open(destino.parent, os.O_RDONLY)
        try:
            os.fsync(pai)
        finally:
            os.close(pai)


def limpar_temporarios(root: Path) -> None:
    for relativo in (f'{FICHAS}/{FICHA_TEMPORARIA}', AJUSTES_TEMPORARIO):
        caminho = dentro(root, relativo)
        try:
            caminho.unlink()
        except FileNotFoundError:
            pass


def _caminho_da_ficha(root: Path, caso: str) -> Path:
    livro._pasta(root, caso)  # valida o id
    return dentro(root, FICHAS) / f'{caso}.json'


def _ler(caminho: Path):
    """('ausente', None), ('ilegivel', None) ou ('ok', dict)."""
    try:
        bruto = caminho.read_bytes()
    except FileNotFoundError:
        return 'ausente', None
    except OSError:
        return 'ilegivel', None
    try:
        valor = json.loads(bruto.decode('utf-8'))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return 'ilegivel', None
    return ('ok', valor) if isinstance(valor, dict) else ('ilegivel', None)


def ler_ficha(root: Path, caso: str):
    estado, ficha = _ler(_caminho_da_ficha(root, caso))
    if estado != 'ok':
        return estado, None
    ativacao, ponta = ficha.get('ativacao'), ficha.get('ponta')
    valida = (ficha.get('formato') == 1 and isinstance(ficha.get('ativado_em'), str) and isinstance(ficha.get('por'), str) and ficha['por'] in livro.ATIVADORES
              and isinstance(ativacao, dict) and isinstance(ativacao.get('n'), int) and isinstance(ativacao.get('hash'), str)
              and HASH.fullmatch(ativacao['hash']) and isinstance(ponta, dict) and isinstance(ponta.get('linhas'), int))
    return ('ok', ficha) if valida else ('ilegivel', None)


def ler_ajustes(root: Path):
    estado, ajustes = _ler(dentro(root, AJUSTES))
    if estado != 'ok':
        return estado, None
    valida = ajustes.get('formato') == 1 and isinstance(ajustes.get('ativado_em'), str) and isinstance(ajustes.get('primeira_passada_em'), str)
    return ('ok', ajustes) if valida else ('ilegivel', None)


def estado_do_caso(root: Path, caso: str) -> dict:
    """``{estado, detalhe}``: ver o docstring do módulo. Só lê."""
    if _pendente_do_caso(root, caso):
        return {'estado': 'em_apagamento', 'detalhe': 'o caso tem apagamento pendente (ou o adaptador provisório fecha)'}
    ficha_estado, ficha = ler_ficha(root, caso)
    if ficha_estado == 'ilegivel':
        return {'estado': 'ficha_ilegivel', 'detalhe': 'a ficha de ativação do caso não pôde ser lida'}
    if ficha_estado == 'ausente':
        ajustes_estado, _ = ler_ajustes(root)
        if ajustes_estado == 'ausente':
            return {'estado': 'inativo', 'detalhe': 'a primeira passada do livro ainda não rodou'}
        return {'estado': 'nao_ativado', 'detalhe': 'o caso não tem ficha de ativação'}
    arquivo = livro._pasta(root, caso) / livro.NOME
    if not arquivo.exists():
        return {'estado': 'livro_ausente', 'detalhe': 'a ficha existe e o livro do caso não'}
    registro, _ = livro._carregar(arquivo)
    with livro._MEMO:
        ativacao = dict(registro.ativacao) if registro.ativacao else None
    if ativacao is None or (ativacao['n'], ativacao['hash']) != (ficha['ativacao']['n'], ficha['ativacao']['hash']):
        return {'estado': 'livro_diferente_da_ficha', 'detalhe': 'a linha de ativação do livro não é a que a ficha guardou'}
    return {'estado': 'ativo', 'detalhe': ''}


def _conjunto(atestados: list) -> str:
    texto = '\n'.join(sorted(f'{a["c"]}:{a["r"]}:{a["s"]}:{a["h"]}' for a in atestados))
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def _registros_do_disco(root: Path, caso: str):
    """Por mecanismo registrado: ``[(coleção, id, [eventos], leitor)]`` dos registros que têm algum evento."""
    achados = []
    for nome, pastas in livro._MECANISMOS.items():
        no_disco = pastas(root, caso)
        for r in sorted(no_disco):
            eventos = livro._eventos(no_disco[r])
            if eventos:
                achados.append((nome, r, eventos, livro._LEITORES.get(nome)))
    return achados


def _aceito(root: Path, caso: str, r: str, leitor) -> bool:
    if leitor is None:
        return True
    try:
        leitor(root, caso, r)
        return True
    except ValueError:
        return False


def planejar_atestados(root: Path, caso: str):
    """``(atestados, divergentes)``: o que a leitura de cada mecanismo aceita hoje; o histórico divergente não é atestado."""
    atestados, divergentes = [], 0
    for nome, r, eventos, leitor in _registros_do_disco(root, caso):
        if not _aceito(root, caso, r, leitor):
            divergentes += 1
            continue
        try:
            atestados.append({'c': nome, 'r': r, 's': len(eventos), 'h': livro._sha_do_arquivo(eventos[-1])})
        except OSError:
            divergentes += 1  # o último evento não pôde ser lido: não se atesta o que não se leu
    return atestados, divergentes


def ativar_caso(root: Path, caso: str, *, por: str, razao=None, reativar: bool = False) -> dict:
    """Ativa o livro do caso (ou o completa, se uma queda o deixou pela metade). **Quem chama segura a trava do cadastro.** Recusa se o caso tem
    apagamento pendente, se já está ativado (só o operador, com ``reativar``) ou se a ficha está ilegível (idem). Devolve ``{registros, divergentes, linhas}``.
    Os atestados e a linha de ativação vão num write só, atestados primeiro: uma queda deixa só atestados (a ativação se completa na próxima chamada) ou tudo.
    ``reativar`` **não atesta de novo**: com a ativação já no livro, só refaz a ficha (o livro não aceita atestado depois da ativação, e é assim que uma troca de
    evento não vira verdade); sem livro, começa um novo."""
    livro._pasta(root, caso)
    if not dentro(root, f'casos/{caso}').is_dir():
        raise ValueError('Apuração não encontrada.')
    if _pendente_do_caso(root, caso):
        raise ValueError('A apuração tem apagamento pendente; o livro não foi ativado.')
    estado, _ = ler_ficha(root, caso)
    if estado != 'ausente' and not reativar:
        raise ValueError('O livro desta apuração já foi ativado; só o operador o reativa.' if estado == 'ok'
                         else 'A ficha de ativação desta apuração está ilegível; só o operador a refaz.')
    if not (isinstance(por, str) and por in livro.ATIVADORES):
        raise ValueError('Informe quem ativa o livro: um dos códigos ' + ', '.join(sorted(livro.ATIVADORES)) + '.')
    if razao is not None and not (isinstance(razao, str) and razao in livro.RAZOES):
        raise ValueError('A razão tem de ser um dos códigos ' + ', '.join(sorted(livro.RAZOES)) + '.')
    limpar_temporarios(root)
    if estado == 'ausente' or reativar:
        livro.esquecer_caso(root, caso)  # começa um livro: o caso apagado e recriado com o mesmo id não herda a cadeia que este processo guardava
    arquivo = livro._pasta(root, caso) / livro.NOME
    estado_do_livro, reescrito = livro._carregar(arquivo)
    if estado_do_livro.quebrado or reescrito:
        raise ValueError(livro.MENSAGEM_QUEBRADO)
    atestados, divergentes = planejar_atestados(root, caso)
    with livro._MEMO:
        conhecidos = {k: dict(v) for k, v in estado_do_livro.registros.items()}
        abertos = {(v['c'], v['r']) for v in estado_do_livro.abertas.values()}
        ja_ativado = estado_do_livro.ativacao is not None
    atestados = [a for a in atestados if (a['c'], a['r']) not in abertos]  # gravação pendente: não se atesta, fica visível como pendência
    linhas = []
    if not ja_ativado:
        # os atestados **antes** da linha de ativação, que fecha o conjunto e vai no mesmo write; depois dela o livro recusa atestado
        for a in atestados:
            atual = conhecidos.get((a['c'], a['r']))
            if not atual or (atual['s'], atual['h']) != (a['s'], a['h']):
                linhas.append(('atestado', a))
        extras = {'razao': razao} if razao else {}
        linhas.append(('ativacao', {'por': por, 'registros': len(atestados), 'conjunto': _conjunto(atestados), 'divergentes': divergentes, **extras}))
    if linhas:
        livro.acrescentar_varias(root, caso, linhas)
    registro, _ = livro._carregar(arquivo)
    with livro._MEMO:
        ativacao = dict(registro.ativacao)
    ponta = livro.ponta(root, caso)
    _escrever(_caminho_da_ficha(root, caso), dentro(root, FICHAS) / FICHA_TEMPORARIA,
              {'formato': 1, 'ativado_em': ativacao['em'], 'por': ativacao['por'], 'ativacao': {'n': ativacao['n'], 'hash': ativacao['hash']},
               'ponta': {'linhas': ponta['linhas'], 'hash': ponta['hash']}})
    return {'registros': len(atestados), 'divergentes': divergentes, 'linhas': len(linhas)}


def _casos_no_disco(root: Path) -> list[str]:
    pasta = dentro(root, 'casos')
    if not pasta.is_dir():
        return []
    return sorted(p.name for p in pasta.iterdir() if p.is_dir() and not p.name.startswith('.') and livro.ID_CASO.fullmatch(p.name))


def _caminho_do_evento(root: Path, caso: str, colecao: str, registro: str, sequencia: int) -> Path:
    pastas = livro._MECANISMOS.get(colecao)
    pasta = pastas(root, caso).get(registro) if pastas else None
    eventos = livro._eventos(pasta) if pasta else []
    if len(eventos) >= sequencia:
        return eventos[sequencia - 1]
    return (pasta or dentro(root, f'casos/{caso}')) / f'{sequencia:08d}_ausente.json'


def resolver_pendencias_da_subida(root: Path, caso: str) -> dict:
    """Na partida: intenção com evento que bate ganha a confirmação; intenção sem evento vira ``abandono`` (por ``partida``), **menos** nas coleções de
    ``PROTEGEM_ATE_HUMANO``, que ficam pendentes. Devolve contagens."""
    resultado = {'confirmadas': 0, 'abandonadas': 0, 'pendentes': 0}
    for p in livro.pendencias(root, caso):
        caminho = _caminho_do_evento(root, caso, p['c'], p['r'], p['s'])
        try:
            r = livro.encerrar_pendencia(root, caso, p['n'], caminho, por='partida', abandonar=p['c'] not in PROTEGEM_ATE_HUMANO)
        except ValueError:
            r = 'pendente'
        resultado[{'confirmada': 'confirmadas', 'abandonada': 'abandonadas'}.get(r, 'pendentes')] += 1
    return resultado


def passada_da_subida(root: Path, retomado) -> dict:
    """O passo da subida do servidor, **sob a trava do cadastro** (quem chama a segura) e **só depois de ``apagamento.retomar_na_partida`` devolver algo que
    não seja ``None``** (``retomado``): sem isso não faz nada, porque um caso com apagamento no meio não pode ganhar ficha. Só ativa casos na **primeira** passada
    do servidor (``ajustes/livro.json`` ausente); depois, só resolve pendências. Devolve contagens, nunca ids."""
    if retomado is None:
        return {'rodou': False, 'motivo': 'o apagamento ainda não foi retomado'}
    carregar_mecanismos()
    limpar_temporarios(root)
    estado_ajustes, _ = ler_ajustes(root)
    primeira = estado_ajustes == 'ausente'
    resumo = {'rodou': True, 'primeira': primeira, 'ativados': 0, 'em_apagamento': 0, 'pendencias': {'confirmadas': 0, 'abandonadas': 0, 'pendentes': 0}}
    for caso in _casos_no_disco(root):
        if _pendente_do_caso(root, caso):
            resumo['em_apagamento'] += 1
            continue
        estado, _ = ler_ficha(root, caso)
        if estado == 'ausente' and primeira:
            ativar_caso(root, caso, por='primeira_passada')
            resumo['ativados'] += 1
        elif estado == 'ok':
            for chave, valor in resolver_pendencias_da_subida(root, caso).items():
                resumo['pendencias'][chave] += valor
    if primeira:
        agora = _agora()
        _escrever(dentro(root, AJUSTES), dentro(root, AJUSTES_TEMPORARIO), {'formato': 1, 'ativado_em': agora, 'primeira_passada_em': agora})
    return resumo


def reconciliar(root: Path, caso: str, *, razao: str) -> dict:
    """Operador: aceita no livro os eventos que existem no disco **além** do que o livro viu (uma versão antiga do programa grava evento sem linha), só se a
    leitura do mecanismo aceita o histórico. **Não** reconcilia evento trocado nem retirado (isso continua sendo acusado). Grava ``reconciliacao`` (por ``operador``)."""
    if not (isinstance(razao, str) and razao in livro.RAZOES):
        raise ValueError('Informe a razão da reconciliação: um dos códigos ' + ', '.join(sorted(livro.RAZOES)) + '.')
    estado, _ = ler_ficha(root, caso)
    if estado != 'ok':
        raise ValueError('O livro desta apuração não está ativado.')
    registro, _ = livro._carregar(livro._pasta(root, caso) / livro.NOME)
    with livro._MEMO:
        conhecidos = {k: dict(v) for k, v in registro.registros.items()}
        abertos = {(v['c'], v['r']) for v in registro.abertas.values()}
    linhas, recusados = [], 0
    for nome, r, eventos, leitor in _registros_do_disco(root, caso):
        atual = conhecidos.get((nome, r))
        feitos = atual['s'] if atual else 0
        if len(eventos) <= feitos or (nome, r) in abertos:
            continue
        try:
            trocado = bool(atual) and livro._sha_do_arquivo(eventos[feitos - 1]) != atual['h']
        except OSError:
            trocado = True
        if trocado:
            recusados += 1   # o evento que o livro viu foi trocado (ou não pôde ser lido): isso não se reconcilia
            continue
        if not _aceito(root, caso, r, leitor):
            recusados += 1
            continue
        try:
            hash_do_ultimo = livro._sha_do_arquivo(eventos[-1])
        except OSError:
            recusados += 1
            continue
        linhas.append(('reconciliacao', {'c': nome, 'r': r, 's': len(eventos), 'h': hash_do_ultimo, 'por': 'operador', 'razao': razao}))
    if linhas:
        livro.acrescentar_varias(root, caso, linhas)
    return {'reconciliados': len(linhas), 'recusados': recusados}


def encerrar_pendencia_do_operador(root: Path, caso: str, registro: str, *, razao: str) -> str:
    """Operador: encerra a pendência de um registro (``confirmada`` se o evento bate, ``abandonada`` se não há evento). Razão obrigatória, gravada no livro."""
    if not (isinstance(razao, str) and razao in livro.RAZOES):
        raise ValueError('Informe a razão: um dos códigos ' + ', '.join(sorted(livro.RAZOES)) + '.')
    achadas = [p for p in livro.pendencias(root, caso) if p['r'] == registro]
    if not achadas:
        raise ValueError('Esse registro não tem gravação pendente.')
    p = achadas[0]
    return livro.encerrar_pendencia(root, caso, p['n'], _caminho_do_evento(root, caso, p['c'], p['r'], p['s']), por='operador', razao=razao)
