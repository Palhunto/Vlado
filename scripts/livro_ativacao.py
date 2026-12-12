"""Ativação do livro de registros por caso (P66, commit 3): a ficha, a primeira passada, o estado de cada caso e o que o operador faz.

O livro (``livro_registros``) só vale num caso depois de **ativado**. A ativação é um ato registrado: uma linha ``atestado`` por registro, com o hash do último
evento **de hoje**, depois de rodar a leitura do próprio mecanismo, e **por último** a linha ``ativacao`` (quando, por quem, quantos registros, um hash do conjunto),
que fecha o conjunto: o livro não aceita atestado depois dela. Um registro cujo histórico já é divergente **não é atestado** (fica sem linha, e o livro o acusa).

**Ficha.** ``casos/.livro/<caso>.json``, **fora** da pasta do caso (como ``casos/.aviso_sigilo/<caso>.json``): ``{formato, ativado_em, por, ativacao: {n, hash},
ponta: {linhas, hash}}``. Sem o id do caso dentro (o id só está no nome do arquivo) e sem nenhum nome. A ficha prende a linha de ativação do livro: um livro
trocado por outro, mesmo com a cadeia consistente, não bate com ela **se a troca alcança a linha de ativação ou as anteriores** (o hash dela cobre a cadeia até ela;
as linhas depois dela e a ``ponta`` da ficha, que se grava e nunca se confere, não são prendidas). Mover ``casos/<caso>`` para fora e devolvê-lo sem ``livro/`` deixa a ficha: «livro ausente».
O apagamento definitivo da apuração inteira leva a ficha junto (``apagamento.DE_APOIO``, da Tranca), **antes** da pasta da apuração: com uma queda logo
depois, a apuração fica sem ficha e ``pendente_do_caso`` responde ``sim`` (``em_apagamento``, ver «Apagamento pendente»). Este módulo nunca apaga ficha.

**Estado do caso** (``estado_do_caso``): ``inativo`` (sem ficha, e a primeira passada ainda não se completou: tudo como antes do livro), ``ativo``, ``nao_ativado``
(sem ficha depois da primeira passada: caso que o produto não criou), ``livro_ausente``, ``livro_diferente_da_ficha``, ``ficha_ilegivel``, ``em_apagamento`` e ``apagamento_incerto`` (ver «Apagamento pendente»).
Todos menos ``inativo`` e ``ativo`` fecham a fonte protegida: protege todos os documentos (``problemas_de``, commit 4).
**O registro da primeira passada apagado** (C7 da segunda passada da Tranca). Sem ``ajustes/livro.json``, o caso sem ficha vale ``inativo``: quem apaga à mão a
ficha de uma apuração e esse registro tira o livro dela na resposta seguinte, sem reiniciar (limite (2) de ``livro_registros``). O estado não muda por isso (fechar
ali protegeria todos os documentos de quem só perdeu um arquivo), mas o log avisa, sem id, quando há fichas e nenhuma ativação pendente: no estado do caso, uma
vez por processo, e na subida, que nesse caso refaz a primeira passada (a ficha da apuração que tem livro volta a ser a da linha de ativação que ele já tinha).

**Mecanismos ligados** (commit 4: ``origens``). A gravação de um registro deles vai ao livro só num caso ``ativo`` (``ativo``): fora disso grava como antes do
livro, e quem decide pelo livro decide pelo estado. A fonte protegida pergunta ``problemas_de(root, caso, 'origens')``: ``None`` com o caso ``inativo`` (nada
muda), um problema sem registro num estado que fecha, e, ativo, o livro contra o disco só de ``origens``.

**Sem texto livre no livro nem na ficha.** Quem ativa é um código (``livro.ATIVADORES``: ``primeira_passada``, ``caso_criado``, ``operador``) e o motivo de um ato do
operador, um código de ``livro.RAZOES``. Quem operou (o usuário do sistema) e a razão em palavras não são gravados aqui: o livro e a ficha nunca guardam nome.

**Primeira passada** (``passada_da_subida``, pelo gancho ``subida`` em ``interface_pesquisa.servir``): na subida do servidor, sob a trava do cadastro e **só depois**
de o apagamento ter sido retomado, ativa os casos que existem e grava ``ajustes/livro.json`` (``{formato, ativado_em, primeira_passada_em}``, sem id de caso).
**Depois dela a partida não ativa caso nenhum:** só o produto (``cadastrar_documentos.publicar`` ativa a apuração que cria, por ``caso_criado``) ou o operador
(``scripts/ativar_livro.py``). **Se uma ativação falha, os ajustes não são gravados** (decisão 3 do Maestro, 03/12, que muda o R5): a apuração que falhou fica
``inativo``, como antes do livro, e a próxima subida tenta de novo. Quem atualiza não pode ter todos os documentos de uma apuração protegidos de repente porque um
antivírus segurou um arquivo na subida. A pendência fica em ``ajustes/livro_pendente.json`` (desde quando, tentativas, causas; sem id), e o operador a vê na
partida e em ``scripts/verificar_livro.py`` (``ativacao_pendente``). A partida também resolve as pendências do livro: intenção com o evento que bate ganha a
confirmação; intenção sem evento vira ``abandono`` **menos em ``origens``**, onde só uma nova gravação humana do mesmo registro, ou o operador, a encerra.

**Operador.** ``scripts/ativar_livro.py`` (``--caso``, ``--reativar``, ``--reconciliar``, ``--encerrar-pendencia``) é o caminho de quem tem o disco e a conta do servidor, **não**
uma proteção: quem pode reescrever o livro e os registros pode também rodá-lo. Por isso exige a razão, a confirmação de que a Mesa está parada, a trava do cadastro, e grava
o ato no livro (``por: operador``), onde ele aparece e é contado.

**Apagamento pendente** (``_pendente_do_caso``, R6). ``apagamento.pendente_do_caso`` tem três respostas, ``sim``, ``nao`` e ``nao_sei``, e lança ``TypeError`` se usada
como booleano: o adaptador a compara com cada uma e devolve o texto. Sem a função, com um valor que não é um dos três ou com exceção, responde ``sim`` (fecha) e o log diz
o nome da função. ``sim`` fecha sempre (``em_apagamento``; a ativação é recusada). ``nao_sei`` vale ``nao`` na criação, na primeira passada e para o operador; no estado do
caso, o caso com ficha e livro batendo segue ``ativo``, e o caso sem ficha depois da primeira passada fica ``apagamento_incerto`` (fecha). Quem pergunta porque algo falta
pergunta **depois** de ver que falta (o apagamento grava o manifesto antes de tirar qualquer coisa): o estado do caso lê a ficha e o livro antes de perguntar. Cada pergunta
pode ler a lixeira (quando algo espera sem apuração conhecida; com a lixeira negada no Windows, até cerca de 0,25 s): a passada pergunta **uma vez por todas** as apurações
(``apagamento.pendente_dos_casos``, uma leitura só; a apuração sem resposta vale ``sim``) e leva a resposta de cada uma à ativação, sem perguntar de novo. A resposta é de
um instante e vale para a passada porque ela segura a trava do cadastro, que apagar e retomar também pegam: nenhum apagamento começa nem é desfeito no meio.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re

import livro_registros as livro
from comum import dentro
import trava_cadastro

log = logging.getLogger('vlado.livro')
FICHAS = 'casos/.livro'
FICHA_TEMPORARIA = '.ficha.tmp'
AJUSTES = 'ajustes/livro.json'
AJUSTES_TEMPORARIO = 'ajustes/.livro.tmp'
# A primeira passada que não se completou (decisão 3 do Maestro, 03/12): desde quando, quantas subidas falharam, as causas; sem id de caso.
PENDENTE = 'ajustes/livro_pendente.json'
PENDENTE_TEMPORARIO = 'ajustes/.livro_pendente.tmp'
# C7 da segunda passada da Tranca: há fichas, ``ajustes/livro.json`` não existe e nenhuma ativação ficou pendente. O estado não muda; o log avisa, sem id.
AVISO_AJUSTES_SUMIDOS = ('Livro de registros: há fichas de ativação em casos/.livro, mas o registro da primeira passada (ajustes/livro.json) não existe e '
                         'nenhuma ativação ficou pendente: ele foi apagado ou perdido. {efeito} Se ninguém o apagou, confira o disco e rode '
                         'scripts/verificar_livro.py.')
EFEITO_NO_ESTADO = ('As apurações sem ficha valem «inativo», como antes do livro, e a fonte protegida delas não consulta o livro até a próxima subida, '
                    'que refaz a primeira passada.')
EFEITO_NA_SUBIDA = 'A primeira passada roda de novo: refaz a ficha das apurações que têm livro e atesta o que estiver no disco nas que não têm.'
_AJUSTES_SUMIDOS_AVISADOS: set = set()  # as pastas do servidor em que o aviso do estado já foi ao log neste processo (uma linha por processo)
# As respostas de ``apagamento.pendente_do_caso``, em texto simples (ver «Apagamento pendente» acima).
SIM, NAO, NAO_SEI = 'sim', 'nao', 'nao_sei'
# O que a partida NÃO encerra sozinha: a pendência destas coleções fica até uma gravação humana do mesmo registro (``evidencias.Colecao``, por
# ``pessoa``) ou o operador.
PROTEGEM_ATE_HUMANO = frozenset({'origens'})
ESTADOS_QUE_FECHAM = frozenset({'nao_ativado', 'livro_ausente', 'livro_diferente_da_ficha', 'ficha_ilegivel', 'em_apagamento',
                                'apagamento_incerto'})
HASH = re.compile(r'[a-f0-9]{64}')
# Os módulos cujos registros o livro cobre; cada um chama ``livro_registros.registrar_mecanismo`` ao ser importado.
MECANISMOS_LIGADOS: tuple = ('origens',)


def carregar_mecanismos() -> None:
    import importlib
    for nome in MECANISMOS_LIGADOS:
        importlib.import_module(nome)


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', '')


def causa(erro: BaseException) -> str:
    """A causa de uma falha, para o log e para o registro da ativação pendente: o tipo do erro e o número do sistema (no Windows, o ``winerror``: 32 é o
    arquivo preso por outro processo, como um antivírus). Nunca a mensagem, que traz o caminho, e o caminho traz o id da apuração."""
    numero = getattr(erro, 'winerror', None) or getattr(erro, 'errno', None)
    return f'{type(erro).__name__} {numero}' if isinstance(numero, int) else type(erro).__name__


_AVISADOS: set = set()  # o que já foi ao log neste processo: a falta da função não se repete a cada pergunta


def _pendente_do_caso(root: Path, caso: str) -> str:
    """``SIM``, ``NAO`` ou ``NAO_SEI``: o caso tem apagamento pendente (item da lixeira, manifesto de apagamento ou quarentena)? A resposta de
    ``apagamento.pendente_do_caso`` é comparada com cada uma das três, nunca usada como booleano (ela lança ``TypeError`` de propósito). Sem a função, com
    valor desconhecido ou com exceção: ``SIM`` (fecha), e o log diz o nome da função. Nunca lança."""
    try:
        import apagamento
        funcao = getattr(apagamento, 'pendente_do_caso', None)
    except Exception as erro:  # noqa: BLE001 - na dúvida fecha, e diz por quê
        log.error('Livro de registros: o módulo apagamento não pôde ser carregado (%s); apagamento.pendente_do_caso vale «sim» e o livro '
                  'fecha o caso.', type(erro).__name__)
        return SIM
    if funcao is None:
        if 'sem_funcao' not in _AVISADOS:
            _AVISADOS.add('sem_funcao')
            log.warning('Livro de registros: apagamento.pendente_do_caso não existe nesta versão; o livro fecha todos os casos («sim»).')
        return SIM
    try:
        resposta = funcao(root, caso)
    except Exception as erro:  # noqa: BLE001 - a função promete não lançar: se lançar, fecha e vai ao log
        log.error('Livro de registros: apagamento.pendente_do_caso lançou %s; o caso fica fechado («sim»).', type(erro).__name__)
        return SIM
    return _como_texto(resposta, 'pendente_do_caso')


def _como_texto(resposta, funcao: str) -> str:
    """A resposta de ``apagamento.<funcao>`` comparada com ``SIM``, ``NAO`` e ``NAO_SEI`` pela comparação do próprio ``str``: nenhum valor de verdade dela é
    pedido. Valor desconhecido: ``SIM`` (fecha), e o log diz o nome da função."""
    if isinstance(resposta, str):
        for valor in (SIM, NAO, NAO_SEI):
            if str.__eq__(resposta, valor) is True:
                return valor
    log.error('Livro de registros: apagamento.%s respondeu um valor desconhecido (%s); o caso fica fechado («sim»).', funcao, type(resposta).__name__)
    return SIM


def _pendentes_dos_casos(root: Path, casos: list) -> dict:
    """``_pendente_do_caso`` de várias apurações com **uma** pergunta a ``apagamento.pendente_dos_casos`` (a lixeira e o registro de apagamentos são lidos
    no máximo uma vez, para quantas forem). Cada resposta passa por ``_como_texto``; a apuração sem resposta vale ``SIM`` (o contrato da função). Sem a
    função, pergunta uma a uma; se ela lança ou não devolve um dicionário, ``SIM`` para todas (fecha), e o log diz o nome da função. A resposta é de um
    instante: vale para quem segura a trava do cadastro, como a passada. Nunca lança."""
    try:
        import apagamento
        funcao = getattr(apagamento, 'pendente_dos_casos', None)
    except Exception:  # noqa: BLE001 - _pendente_do_caso diz no log por que o módulo não carrega, e fecha
        funcao = None
    if funcao is None:
        return {caso: _pendente_do_caso(root, caso) for caso in casos}
    try:
        respostas = funcao(root, list(casos))
        obtidas = [(caso, respostas.get(caso, SIM)) for caso in casos]
    except Exception as erro:  # noqa: BLE001 - a função promete não lançar e devolver um dicionário: se não, fecha todas e vai ao log
        log.error('Livro de registros: apagamento.pendente_dos_casos lançou ou não devolveu um dicionário (%s); todas as apurações ficam fechadas («sim»).',
                  type(erro).__name__)
        return {caso: SIM for caso in casos}
    return {caso: _como_texto(resposta, 'pendente_dos_casos') for caso, resposta in obtidas}


def _bytes(valor: dict) -> bytes:
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, indent=1).encode('utf-8') + b'\n'


def _escrever(destino: Path, temporario: Path, valor: dict) -> None:
    """Escrita atômica com temporário de **nome fixo, sem id** (uma queda deixa um arquivo sem id; a próxima escrita ou a partida o apaga). Grava o
    temporário **até o fim** antes de pô-lo no lugar (R4 da Coruja): ``os.write`` pode gravar menos que o pedido (disco quase cheio), e uma ficha pela
    metade no lugar seria «ilegível» (protege todos), uns ajustes pela metade fariam de toda apuração sem ficha «não ativada». O que não avança lança
    ``OSError``, e o destino fica como estava."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    if temporario.exists():
        temporario.unlink()
    descritor = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0))
    try:
        dados, escritos = _bytes(valor), 0
        while escritos < len(dados):
            gravados = os.write(descritor, dados[escritos:])
            if not gravados or gravados < 0:
                raise OSError('o sistema não gravou o arquivo inteiro')
            escritos += gravados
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
    for relativo in (f'{FICHAS}/{FICHA_TEMPORARIA}', AJUSTES_TEMPORARIO, PENDENTE_TEMPORARIO):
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


def ler_pendente(root: Path):
    """O registro da ativação pendente (``PENDENTE``): ``('ausente', None)``, ``('ilegivel', None)`` ou ``('ok', dict)``."""
    estado, pendente = _ler(dentro(root, PENDENTE))
    if estado != 'ok':
        return estado, None
    valido = (pendente.get('formato') == 1 and isinstance(pendente.get('desde'), str) and isinstance(pendente.get('tentativas'), int)
              and isinstance(pendente.get('causas'), list))
    return ('ok', pendente) if valido else ('ilegivel', None)


def _ajustes_sumidos(root: Path) -> bool:
    """C7: com ``ajustes/livro.json`` ausente (quem chama já viu), se há alguma ficha em ``casos/.livro`` e nenhuma ativação pendente. A primeira passada que
    não se completou também deixa fichas sem os ajustes, mas grava a pendência; a instalação nova não tem ficha nenhuma. Nunca lança: é só para o aviso."""
    try:
        with os.scandir(dentro(root, FICHAS)) as itens:
            tem_ficha = any(item.name.endswith('.json') for item in itens)
        return tem_ficha and ler_pendente(root)[0] == 'ausente'
    except (OSError, ValueError):
        return False


def _avisar_ajustes_sumidos(root: Path) -> None:
    """O aviso do estado (C7), uma vez por processo e por pasta do servidor: o estado é lido a cada resposta, e o log não repete a linha a cada uma."""
    chave = str(root)
    if chave not in _AJUSTES_SUMIDOS_AVISADOS and _ajustes_sumidos(root):
        _AJUSTES_SUMIDOS_AVISADOS.add(chave)
        log.warning(AVISO_AJUSTES_SUMIDOS.format(efeito=EFEITO_NO_ESTADO))


def estado_do_caso(root: Path, caso: str) -> dict:
    """``{estado, detalhe}``: ver o docstring do módulo. Só lê. Vê a ficha e o livro **antes** de perguntar pelo apagamento: o que some porque um
    apagamento começou no meio já tem o manifesto gravado quando a pergunta chega, e não vira «livro ausente»."""
    visto = _visto(root, caso)
    pendente = _pendente_do_caso(root, caso)
    if pendente == SIM:
        return {'estado': 'em_apagamento', 'detalhe': 'o caso tem apagamento pendente (ou a resposta do apagamento não pôde ser obtida)'}
    if pendente == NAO_SEI and visto['estado'] == 'nao_ativado':
        return {'estado': 'apagamento_incerto', 'detalhe': 'há apagamento pendente de apuração desconhecida e o caso não tem ficha de ativação'}
    return visto


def _visto(root: Path, caso: str) -> dict:
    """O estado pela ficha e pelo livro, sem perguntar pelo apagamento."""
    ficha_estado, ficha = ler_ficha(root, caso)
    if ficha_estado == 'ilegivel':
        return {'estado': 'ficha_ilegivel', 'detalhe': 'a ficha de ativação do caso não pôde ser lida'}
    if ficha_estado == 'ausente':
        ajustes_estado, _ = ler_ajustes(root)
        if ajustes_estado == 'ausente':
            _avisar_ajustes_sumidos(root)
            return {'estado': 'inativo', 'detalhe': 'a primeira passada do livro ainda não se completou'}
        return {'estado': 'nao_ativado', 'detalhe': 'o caso não tem ficha de ativação'}
    arquivo = livro._pasta(root, caso) / livro.NOME
    if not os.path.exists(arquivo):  # o de os.path não lança num stat negado: o que não se vê falta
        return {'estado': 'livro_ausente', 'detalhe': 'a ficha existe e o livro do caso não'}
    registro, _ = livro._carregar(arquivo)
    with livro._MEMO:
        ativacao = dict(registro.ativacao) if registro.ativacao else None
    if ativacao is None or (ativacao['n'], ativacao['hash']) != (ficha['ativacao']['n'], ficha['ativacao']['hash']):
        return {'estado': 'livro_diferente_da_ficha', 'detalhe': 'a linha de ativação do livro não é a que a ficha guardou'}
    return {'estado': 'ativo', 'detalhe': ''}


def ativo(root: Path, caso: str) -> bool:
    """O livro vale neste caso: ficha e livro batendo (``_visto``, sem perguntar pelo apagamento). É o que a gravação de um mecanismo ligado pergunta antes
    de escrever no livro: fora disso (``inativo``, ou um estado que fecha) ela grava como antes do livro. Caso que não se lê: ``False``."""
    try:
        return _visto(root, caso)['estado'] == 'ativo'
    except (ValueError, OSError):
        return False


def problemas_de(root: Path, caso: str, nome: str):
    """O que o livro diz dos registros do mecanismo ``nome``, para quem decide por eles (commit 4: a fonte protegida, com ``origens``).

    - ``None``: o livro ainda não vale (``inativo``: a primeira passada nunca rodou); quem chama segue como antes do livro.
    - Um estado que fecha (``ESTADOS_QUE_FECHAM``): um problema sem registro (``id`` None, ``problema`` = o estado, gravidade ``fechado``).
    - ``ativo``: o livro contra o disco só desse mecanismo (registro sumido, evento retirado, trocado ou sem linha, registro sem linha, gravação pendente),
      com a segunda leitura sob a trava do livro. A gravação que este processo está fazendo agora não conta como pendente: ela termina com a confirmação
      ou o abandono (``livro_registros.gravacoes_vivas``).

    ``[]``: tudo confere. Sem perguntar pelo apagamento (pode ler a lixeira, e isto roda a cada resposta): o estado vem da ficha e do livro (``_visto``); um
    apagamento que já tirou alguma coisa aparece como o que tirou. Nunca lança: o que não se lê vira problema, e fecha."""
    try:
        visto = _visto(root, caso)
        if visto['estado'] == 'inativo':
            return None
        if visto['estado'] != 'ativo':
            return [livro._problema(nome, None, visto['estado'], 'fechado', visto['detalhe'])]
        problemas = livro.conferir(root, caso, mecanismos={nome})
        vivas = livro.gravacoes_vivas(root, caso)
        if vivas:
            em_curso = {(p['c'], p['r']) for p in livro.pendencias(root, caso) if p['n'] in vivas}
            problemas = [p for p in problemas if not (p['gravidade'] == 'pendencia' and (p['colecao'], p['id']) in em_curso)]
        return problemas
    except Exception as erro:  # noqa: BLE001 - quem protege não pode cair: o que não se lê fecha
        log.error('Livro de registros: a conferência de %s falhou (%s); a fonte protegida fecha.', nome, type(erro).__name__)
        return [livro._problema(nome, None, 'livro_ilegivel', 'adulteracao', 'o livro de registros da apuração não pôde ser conferido')]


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


def ativar_caso(root: Path, caso: str, *, por: str, razao=None, reativar: bool = False, pendente: str | None = None) -> dict:
    """Ativa o livro do caso (ou o completa, se uma queda o deixou pela metade). **Quem chama segura a trava do cadastro.** Recusa se o caso tem
    apagamento pendente, se já está ativado (só o operador, com ``reativar``) ou se a ficha está ilegível (idem). Devolve ``{registros, divergentes, linhas}``.
    Os atestados e a linha de ativação vão num write só, atestados primeiro: uma queda deixa só atestados (a ativação se completa na próxima chamada) ou tudo.
    ``reativar`` **não atesta de novo**: com a ativação já no livro, só refaz a ficha (o livro não aceita atestado depois da ativação, e é assim que uma troca de
    evento não vira verdade); sem livro, começa um novo. ``pendente``: a resposta de ``_pendente_do_caso`` que quem chama já tem (a passada pergunta uma vez
    por apuração); sem ela, pergunta aqui. Só ``SIM`` recusa: ``NAO_SEI`` vale ``NAO`` na criação, na primeira passada e para o operador (R6)."""
    livro._pasta(root, caso)
    if not dentro(root, f'casos/{caso}').is_dir():
        raise ValueError('Apuração não encontrada.')
    if (_pendente_do_caso(root, caso) if pendente is None else pendente) == SIM:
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
    ``PROTEGEM_ATE_HUMANO``, que ficam pendentes. Devolve contagens. Um registro que falha (disco, livro) não para os outros (R5): conta em ``falhas`` e
    a pendência dele continua aberta, visível."""
    resultado = {'confirmadas': 0, 'abandonadas': 0, 'pendentes': 0, 'falhas': 0}
    for p in livro.pendencias(root, caso):
        try:
            caminho = _caminho_do_evento(root, caso, p['c'], p['r'], p['s'])
            r = livro.encerrar_pendencia(root, caso, p['n'], caminho, por='partida', abandonar=p['c'] not in PROTEGEM_ATE_HUMANO)
        except ValueError:
            r = 'pendente'  # evento com outro conteúdo, ilegível ou livro ocupado: a pendência fica, visível
        except Exception:  # noqa: BLE001 - R5: a falha de um registro não para os outros; quem chama a conta
            r = 'falha'
        resultado[{'confirmada': 'confirmadas', 'abandonada': 'abandonadas', 'falha': 'falhas'}.get(r, 'pendentes')] += 1
    return resultado


def passada_da_subida(root: Path, retomado) -> dict:
    """O passo da subida do servidor, **sob a trava do cadastro** (quem chama a segura; ``subida`` a pega) e **só depois de ``apagamento.retomar_na_partida``
    devolver algo que não seja ``None``** (``retomado``): sem isso não faz nada, porque um caso com apagamento no meio não pode ganhar ficha. Só ativa casos na
    **primeira** passada (``ajustes/livro.json`` ausente); depois, só resolve pendências. Devolve contagens, nunca ids. Uma apuração que falha não para as outras
    (R5): conta em ``falhas``, vai ao log pela causa (``causa``: o tipo e o número do erro, sem o id) e fica como estava: sem ficha; com pendência, visível.

    **Se uma ativação falhou, os ajustes da primeira passada não são gravados** (decisão 3 do Maestro, 03/12, que muda o R5: eles eram gravados mesmo assim, e a
    apuração que falhou ficava ``nao_ativado``, com todos os documentos protegidos até o operador). Ela fica ``inativo``, como antes do livro, e a próxima subida
    tenta de novo: quem atualiza não pode ter todos os documentos de uma apuração protegidos de repente porque um antivírus segurou um arquivo. A pendência fica
    em ``PENDENTE`` (``_registrar_pendente``) e some quando a primeira passada se completa. A falha de uma pendência numa apuração que já tem ficha não segura os
    ajustes: o estado dela não depende deles."""
    if retomado is None:
        return {'rodou': False, 'motivo': 'o apagamento ainda não foi retomado'}
    carregar_mecanismos()
    limpar_temporarios(root)
    estado_ajustes, _ = ler_ajustes(root)
    primeira = estado_ajustes == 'ausente'
    sumidos = primeira and _ajustes_sumidos(root)  # C7: antes da passada, que grava as fichas que faltam
    if sumidos:
        log.warning(AVISO_AJUSTES_SUMIDOS.format(efeito=EFEITO_NA_SUBIDA))
    resumo = {'rodou': True, 'primeira': primeira, 'ajustes_sumidos': sumidos, 'ativados': 0, 'em_apagamento': 0, 'falhas': 0, 'falhas_de_ativacao': 0,
              'ajustes_gravados': False, 'pendencias': {'confirmadas': 0, 'abandonadas': 0, 'pendentes': 0, 'falhas': 0}}
    erros = set()
    casos = _casos_no_disco(root)
    pendentes = _pendentes_dos_casos(root, casos)  # uma pergunta por todas, que vale porque a passada segura a trava do cadastro
    for caso in casos:
        com_ficha = False
        try:
            pendente = pendentes.get(caso, SIM)
            if pendente == SIM:
                resumo['em_apagamento'] += 1
                continue
            estado, _ = ler_ficha(root, caso)
            com_ficha = estado == 'ok'
            if estado == 'ausente' and primeira:
                ativar_caso(root, caso, por='primeira_passada', pendente=pendente)
                resumo['ativados'] += 1
            elif com_ficha:
                for chave, valor in resolver_pendencias_da_subida(root, caso).items():
                    resumo['pendencias'][chave] += valor
        except Exception as erro:  # noqa: BLE001 - R5: uma apuração que falha não para as outras
            resumo['falhas'] += 1
            if not com_ficha:
                resumo['falhas_de_ativacao'] += 1
            erros.add(causa(erro))
    adiada = primeira and resumo['falhas_de_ativacao'] > 0
    if resumo['falhas'] or resumo['pendencias']['falhas']:
        log.error('Livro de registros: na passada da subida, %d apuração(ões) e %d pendência(s) falharam (%s). %s', resumo['falhas'],
                  resumo['pendencias']['falhas'], ', '.join(sorted(erros)) or 'ver as pendências',
                  'Os ajustes da primeira passada não foram gravados: as apurações que falharam ficam inativas, como antes do livro, e a próxima subida '
                  'tenta de novo.' if adiada else
                  'O que falhou fica como estava (sem ficha, fechado; com pendência, visível) até o operador conferir com scripts/verificar_livro.py.')
    if adiada:
        _registrar_pendente(root, resumo['falhas_de_ativacao'], erros)
        return resumo
    if primeira:
        agora = _agora()
        _escrever(dentro(root, AJUSTES), dentro(root, AJUSTES_TEMPORARIO), {'formato': 1, 'ativado_em': agora, 'primeira_passada_em': agora})
        resumo['ajustes_gravados'] = True
    _apagar_pendente(root)
    return resumo


def _registrar_pendente(root: Path, falhas, causas) -> None:
    """Grava a ativação pendente (``PENDENTE``): ``desde`` é a primeira subida que falhou e fica; ``tentativas`` conta as subidas que falharam; ``falhas``
    (quantas apurações; ``None`` quando a passada inteira falhou) e ``causas`` são as da última. Sem id de caso."""
    estado, anterior = ler_pendente(root)
    anterior = anterior if estado == 'ok' else {}
    agora = _agora()
    _escrever(dentro(root, PENDENTE), dentro(root, PENDENTE_TEMPORARIO),
              {'formato': 1, 'desde': anterior.get('desde') or agora, 'ultima_em': agora, 'tentativas': anterior.get('tentativas', 0) + 1,
               'falhas': falhas, 'causas': sorted(causas)})


def _apagar_pendente(root: Path) -> None:
    try:
        dentro(root, PENDENTE).unlink()
    except FileNotFoundError:
        pass


def ativacao_pendente(root: Path):
    """O diagnóstico do operador (decisão 3 do Maestro, 03/12). ``None`` quando a primeira passada se completou (``ajustes/livro.json`` gravado; ilegível também
    conta, e fecha as apurações sem ficha) ou quando não há o que ativar. Senão ``{apuracoes, desde, tentativas, causas}``: ``apuracoes`` conta **na hora** as
    apurações sem ficha que não estão em apagamento, inclusive a posta à mão depois da falha (a passada que se completar a ativa junto com as outras);
    ``desde``, ``tentativas`` e ``causas`` vêm do registro da pendência (``None``, 0 e ``[]`` quando nenhuma subida falhou: a primeira passada ainda não rodou,
    ou o apagamento não foi retomado). Com o registro ilegível, ``registro: 'ilegivel'``. Só lê; nunca um id de apuração."""
    if ler_ajustes(root)[0] != 'ausente':
        return None
    sem_ficha = [caso for caso in _casos_no_disco(root) if ler_ficha(root, caso)[0] == 'ausente']
    pendentes = _pendentes_dos_casos(root, sem_ficha) if sem_ficha else {}
    apuracoes = sum(1 for caso in sem_ficha if pendentes.get(caso, SIM) != SIM)
    estado, registro = ler_pendente(root)
    if not apuracoes and estado == 'ausente':
        return None
    registro = registro or {}
    return {'apuracoes': apuracoes, 'desde': registro.get('desde'), 'tentativas': registro.get('tentativas', 0), 'causas': registro.get('causas', []),
            **({'registro': 'ilegivel'} if estado == 'ilegivel' else {})}


def avisos_da_subida(root: Path) -> list:
    """As linhas da partida sobre o livro, para quem cuida do servidor (no terminal ou no log do contêiner): a ativação pendente, quando há. Sem id."""
    try:
        pendente = ativacao_pendente(root)
    except Exception as erro:  # noqa: BLE001 - a linha da partida nunca impede a subida
        return [f'Partida: o estado da ativação do livro de registros não pôde ser lido ({causa(erro)}).']
    if pendente is None:
        return []
    desde = f', desde {pendente["desde"]} (UTC)' if pendente['desde'] else ''
    tentativas = (f'; {pendente["tentativas"]} subida(s) com falha, causa: {", ".join(pendente["causas"]) or "ver o log"}'
                  if pendente['tentativas'] else '')
    return [f'Partida: ativação do livro de registros pendente: {pendente["apuracoes"]} apuração(ões) sem ficha{desde}{tentativas}. Elas seguem como antes '
            'do livro, sem proteção nova, e a próxima subida tenta de novo; o detalhe está no log e em scripts/verificar_livro.py.']


def subida(root: Path, retomado) -> list:
    """O gancho da subida do servidor (``interface_pesquisa.servir``, logo depois de ``apagamento.retomar_na_partida``, cuja resposta é ``retomado``): a
    passada sob a trava do cadastro (sem a retomada, não roda) e as linhas da partida (``avisos_da_subida``). **Nunca impede o servidor de subir:** o que
    falha vai ao log pela causa, sem id nem caminho, e, enquanto a primeira passada não se completa, fica no registro da pendência."""
    if retomado is not None:
        try:
            with trava_cadastro.trava(root, operacao='livro_subida'):
                passada_da_subida(root, retomado)
        except Exception as erro:  # noqa: BLE001 - a subida não para pelo livro
            motivo = causa(erro)
            log.error('Livro de registros: a passada da subida não se completou (%s); o servidor sobe assim mesmo, e a próxima subida tenta de novo.',
                      motivo)
            try:
                if ler_ajustes(root)[0] == 'ausente':
                    _registrar_pendente(root, None, {motivo})
            except Exception:  # noqa: BLE001 - sem o registro, a linha da partida ainda conta as apurações
                pass
    return avisos_da_subida(root)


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
