"""Rotas do primeiro uso (item 8, PROD-10; .maestro/equipe/CONTRATO_PRIMEIRO_USO.md).

A montagem do exemplo roda em segundo plano (decisão (b) do Maestro): ``exemplo-criar`` e ``exemplo-recriar`` respondem
na hora com o estado ``montando``, e a tela consulta ``primeiro-uso-estado`` até ``pronto`` ou ``erro``. Se o servidor parar
no meio, a consulta seguinte diz ``erro`` (montagem interrompida) e descarta o que ficou pela metade.

``primeiro-uso-estado``, ``primeiro-uso-tour``, ``exemplo-criar`` e ``exemplo-recriar`` agem só sobre a própria conta
(resolvedor ``nenhum``, como as ``conta-*``); ``exemplo-remover`` resolve pelo caso e só a dona do exemplo o remove.
O portão (``autorizacao.conferir``) já passou quando ``executar`` é chamado. Sem modelo e sem rede: a pergunta feita
no exemplo é que segue o caminho de sempre e conta na cota.

No modo local (sem contas) a conta é ``local``: um exemplo da instalação.
"""
from __future__ import annotations

import logging
import re
import threading

import exemplo

OPERACOES = ('primeiro-uso-estado', 'primeiro-uso-tour', 'exemplo-criar', 'exemplo-remover', 'exemplo-recriar')
CAMPOS = {'primeiro-uso-estado': set(), 'primeiro-uso-tour': {'estado', 'requisicao_id'},
          'exemplo-criar': {'requisicao_id'}, 'exemplo-recriar': {'requisicao_id'},
          'exemplo-remover': {'caso', 'requisicao_id'}}
TOUR = ('visto', 'pulado', 'reiniciar')
CONTA_LOCAL = 'local'
_TRAVAS: dict = {}
_TRAVA = threading.Lock()
_MONTAGENS: dict = {}  # conta -> the thread setting its example up, in this process (with .root and .parar)
INTERROMPIDA = 'A montagem do exemplo foi interrompida antes de terminar (o servidor reiniciou). Tente de novo.'
DEMORADA = 'A montagem do exemplo passou do prazo e foi abandonada. Tente de novo.'
# The example whose removal did not end and waits for the next start of the Mesa (the state ``remocao_pendente``): what
# "Remover" and "Recriar" answer meanwhile. The page has its own sentence for the state (Lume).
REMOCAO_PENDENTE = ('A remoção da apuração de exemplo não terminou, e se resolve na próxima partida da Mesa: até lá não dá para '
                    'removê-la nem recriá-la. Reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.')
PRAZO_DA_MONTAGEM_S = 600  # N3 of the Coruja on af75265: a set-up that hangs never leaves the account in 'montando'
log = logging.getLogger('vlado.primeiro_uso')


def _trava_da_conta(conta):
    # Reentrant: the check of a set-up in progress takes it inside the creation (B1 of the Coruja on af75265).
    with _TRAVA:
        return _TRAVAS.setdefault(conta, threading.RLock())


def _conta(principal, com_contas) -> str:
    return principal['conta'] if com_contas else CONTA_LOCAL


def _requisicao(data):
    valor = data.get('requisicao_id')
    if not isinstance(valor, str) or not re.fullmatch(r'[0-9a-f]{32}', valor):
        raise ValueError('Identificador do pedido inválido.')
    return valor


def _capacidades(root, modo, principal, caso) -> list:
    """The operations the person has in the example's case, decided by the gate itself (B(a): responsible there)."""
    import autorizacao
    nomes = sorted({nome.split('#')[0] for nome, regra in autorizacao.MATRIZ.items()
                    if 'caso' in regra.resolvedor and not nome.startswith('GET:')})
    if modo == 'local':
        return [n for n in nomes if n not in autorizacao.RECUSADAS_NO_EXEMPLO | autorizacao.DOCUMENTOS_NO_EXEMPLO]
    permitidas = []
    for nome in nomes:
        try:
            autorizacao.conferir(root, modo, principal, nome, {'caso': caso})
        except (autorizacao.Recusa, ValueError):
            continue
        permitidas.append(nome)
    return permitidas


def _vencida(desde, agora=None) -> bool:
    from datetime import datetime, timezone
    try:
        inicio = datetime.fromisoformat(desde)
    except (TypeError, ValueError):
        return True
    return ((agora or datetime.now(timezone.utc)) - inicio).total_seconds() > PRAZO_DA_MONTAGEM_S


def _em_montagem(root, conta, com_contas, gerenciador=None) -> bool:
    """Whether the example of ``conta`` is being set up now, decided under the account's lock (B1 of the Coruja).

    A set-up recorded in the state with no live thread in this process was interrupted (the server stopped): what it
    left is discarded and the state says erro. One past ``PRAZO_DA_MONTAGEM_S`` is abandoned even with its thread alive
    (N3): the state says erro, and the thread, if it ever ends, deletes what it made (``_montar``)."""
    with _trava_da_conta(conta):
        proprio = exemplo.estado_da_conta(root, conta)
        caso = proprio['montando']  # the thread clears it before it ends
        if not caso:
            return False
        viva = _MONTAGENS.get(conta)
        if viva is not None and viva.is_alive() and not _vencida(proprio['montando_desde']):
            return True
        motivo = INTERROMPIDA if viva is None or not viva.is_alive() else DEMORADA
        try:
            if motivo == INTERROMPIDA:
                exemplo.descartar_montagem(root, caso, conta, quem='primeiro uso', gerenciador=gerenciador)
        except Exception:  # noqa: BLE001 - the state still goes to erro; the leftover is logged
            log.exception('Montagem interrompida do exemplo não descartada.')
        finally:
            if com_contas and motivo == INTERROMPIDA:
                import acesso
                acesso.marcar_caso_apagado(root, caso)
            exemplo.anotar(root, conta, montando=None, montando_desde=None, erro=motivo, removido=False)
    return False


def estado(root, modo, principal, com_contas, gerenciador=None) -> dict:
    conta = _conta(principal, com_contas)
    if _em_montagem(root, conta, com_contas, gerenciador):
        return {'tour': exemplo.estado_da_conta(root, conta)['tour'], 'exemplo': {'estado': 'montando'}}
    proprio = exemplo.estado_da_conta(root, conta)
    pendente = exemplo.remocao_pendente(root, conta, com_contas)
    if pendente is not None:
        # In the trash, where its owner neither opens it nor takes it back: a removal that did not end, and waits for the
        # next start (``acertar_exemplos``). Neither ``pronto`` (every click would answer the trash's sentence) nor
        # ``ausente`` (the page would set another one up by itself).
        return {'tour': proprio['tour'], 'exemplo': {'estado': 'remocao_pendente', **pendente}}
    caso = exemplo.caso_da_conta(root, conta, com_contas)
    marca = exemplo.marca(root, caso) if caso else None
    if marca:
        if com_contas:  # the reach is read again: the example may have been created in this very request
            import acesso
            casos, responde = acesso.alcance(root, conta)
            principal = {**principal, 'casos': sorted(casos), 'responsavel_de': sorted(responde)}
        conteudo = exemplo.pacote()['conteudo']
        info = {'estado': 'pronto', 'caso': caso, 'versao_pacote': marca['versao_pacote'],
                'titulo': conteudo['titulo'], 'titulo_en': conteudo['titulo_en'], 'conversa': marca.get('conversa'),
                'convite_a_revisar': marca.get('convite_a_revisar'),
                'capacidades': _capacidades(root, modo, principal, caso)}
    elif proprio['erro']:
        info = {'estado': 'erro', 'motivo': proprio['erro']}
    elif proprio['removido']:
        info = {'estado': 'removido'}
    elif proprio['dispensado']:  # already used the Mesa when this version came: offered in Ajuda, never by itself
        info = {'estado': 'dispensado'}
    else:
        info = {'estado': 'ausente'}
    return {'tour': proprio['tour'], 'exemplo': info}


def _montar(root, conta, com_contas, caso, gerenciador=None, parar=None):
    """Create the example ``caso`` of ``conta`` (in the background thread). On failure, what was made is deleted and the
    reason kept for the page. The state's ``montando`` is cleared last, before the thread ends.

    ``parar`` (a threading.Event) set by the server's close: the set-up stops between two steps and writes nothing more,
    not even its clean-up. The state keeps ``montando`` with no live thread, which the next reading of the state takes
    as interrupted, discarding what was left (``_em_montagem``), as after a stop of the process."""
    import acesso
    parar = parar or threading.Event()
    try:
        if parar.is_set():
            raise exemplo.Interrompida(caso)
        if com_contas:
            acesso.registrar_exemplo(root, caso, conta)
        exemplo.montar(root, conta, caso=caso, parar=parar.is_set)
        with _trava_da_conta(conta):
            if exemplo.estado_da_conta(root, conta)['montando'] != caso:
                # Abandoned past the deadline (N3): the account moved on; what this thread made goes away.
                raise _Abandonada()
            exemplo.marcar_no_catalogo(root, caso)
            exemplo.anotar(root, conta, erro=None, removido=False, montando=None, montando_desde=None)
        return caso
    except exemplo.Interrompida:
        log.warning('Montagem do exemplo %s interrompida pelo fechamento do servidor; o próximo início a descarta.', caso)
        return None
    except _Abandonada:
        try:
            exemplo.apagar_arquivos(root, caso, quem='primeiro uso', gerenciador=gerenciador)
        finally:
            if com_contas:
                acesso.marcar_caso_apagado(root, caso)
        return None
    except Exception as exc:  # noqa: BLE001 - the page says it was not set up; nothing half-made stays
        if parar.is_set():  # a failure caused by the close itself (the cadastro lock given up): no clean-up now
            log.warning('Montagem do exemplo %s parou no fechamento do servidor (%s); o próximo início a descarta.',
                        caso, type(exc).__name__)
            return None
        log.exception('Apuração de exemplo não montada.')
        try:
            if exemplo.marca(root, caso):
                exemplo.apagar_arquivos(root, caso, quem='primeiro uso', gerenciador=gerenciador)
        finally:
            if com_contas:
                acesso.marcar_caso_apagado(root, caso)
            with _trava_da_conta(conta):
                if exemplo.estado_da_conta(root, conta)['montando'] == caso:
                    exemplo.anotar(root, conta, erro=f'{type(exc).__name__}: {str(exc)[:200]}', removido=False,
                                   montando=None, montando_desde=None)
        return None


class _Abandonada(Exception):
    pass


def _iniciar_montagem(root, conta, com_contas, gerenciador=None):
    """Record the set-up and start it in the background. The caller holds the account's lock."""
    from datetime import datetime, timezone
    caso = exemplo.novo_id()
    exemplo.anotar(root, conta, montando=caso, montando_desde=datetime.now(timezone.utc).isoformat(), erro=None,
                   removido=False, dispensado=None)
    parar = threading.Event()
    linha = threading.Thread(target=_montar, args=(root, conta, com_contas, caso, gerenciador, parar), daemon=True,
                             name=f'exemplo-{conta}')
    linha.root, linha.parar = _raiz(root), parar
    _MONTAGENS[conta] = linha
    linha.start()


def _raiz(root):
    import os
    return os.path.normcase(os.path.realpath(root))


def primeira_subida(root) -> dict:
    """At the server's start: the first start of this version marks the accounts that already exist (and ``local``) as
    ``dispensado`` when the installation has a real investigation (exemplo.primeira_subida). Only reads the accounts'
    store when it exists: a local installation without accounts does not get one."""
    import acesso
    contas = [c['id'] for c in acesso.listar(root)] if acesso.caminho_bd(root).exists() else []
    return exemplo.primeira_subida(root, [*contas, CONTA_LOCAL])


def _tipo_e_lugar(exc) -> str:
    """One exception without its text: the type, the errno's name when the system raised it, and the place in the
    project's scripts that raised it or called what did, as in "PermissionError (EACCES) em apagamento.py:1203"."""
    import errno
    import traceback
    from pathlib import Path
    texto = type(exc).__name__
    if isinstance(exc, OSError) and isinstance(exc.errno, int) and exc.errno in errno.errorcode:
        texto += f' ({errno.errorcode[exc.errno]})'
    try:
        scripts = Path(__file__).resolve().parent
        for quadro, linha in reversed(list(traceback.walk_tb(exc.__traceback__))):
            arquivo = Path(quadro.f_code.co_filename)
            if arquivo.suffix == '.py' and arquivo.resolve().parent == scripts:
                return f'{texto} em {arquivo.name}:{linha}'
    except Exception:  # noqa: BLE001 - never raises inside an error handler: the place is left out
        pass
    return texto


def _falha(exc) -> str:
    """An exception for the server's log, in the lines of the example whose removal did not end (deploy/MONITORAMENTO.md):
    its type and place (``_tipo_e_lugar``), then the same of what it was raised from, the first of the chain: the deletion
    answers a sentence raised from the system's error, and the system's error is what tells why. Never the error's text
    (the system's names the file) and no traceback (it carries that text): a file name and a line, never a path."""
    texto, causa = _tipo_e_lugar(exc), exc.__cause__
    for _ in range(8):  # a chain is never that long; never a loop without end
        if causa is None or causa.__cause__ is None:
            break
        causa = causa.__cause__
    return texto if causa is None else f'{texto}, causada por {_tipo_e_lugar(causa)}'


def acertar_exemplos(root, com_contas, gerenciador=None, espera=2.0) -> dict:
    """At the server's start, after the deletions a stop left were settled (``apagamento.retomar_na_partida``): the
    example whose removal did not end is settled too, by what is on the disk (04/12/2026, decided by the Maestro).

    - Whole in the trash, with no deletion of it left to settle: back out of the trash, as before the click (``pronto``,
      and "Remover o exemplo" works). In the trash its owner neither opens it nor takes it back.
    - Deleted for good with the account not told (the deletion passed its point of no return and answered an error that
      could not be read then, or the server stopped before the removal was recorded): the register marks the case
      deleted and the state says ``removido``. The state read ``ausente`` otherwise, with which the page sets the example
      up again by itself: the person asked to remove it, and got a new one. Only with accounts: in local mode there is no
      register to say that the installation had an example (a limit: there the state reads ``ausente``).

    Only the example of an account that exists: the one the register still gives to it (the account's own deletion takes
    its examples out of the register before their files go); in local mode, the installation's. One with a deletion still
    to settle waits, and so does the account with a set-up running or interrupted. Never raises: each account apart, a
    failure is logged and the next start tries again. Never hangs the start either: each item waits ``espera`` seconds
    for the cadastro lock (2 s, as ``apagamento.retomar_na_partida``), and waits for the next start when it is busy.
    Returns how many: ``{'devolvidos', 'removidos'}``."""
    resumo = {'devolvidos': 0, 'removidos': 0}
    try:
        if com_contas:
            import acesso
            contas = [c['id'] for c in acesso.listar(root)] if acesso.caminho_bd(root).exists() else []
        else:
            contas = [CONTA_LOCAL]
    except Exception as exc:  # noqa: BLE001 - never stops the start
        log.error('Exemplos não acertados na partida: as contas não foram lidas (%s).', _falha(exc))
        return resumo
    for conta in contas:
        try:
            with _trava_da_conta(conta):
                _acertar_exemplo(root, conta, com_contas, gerenciador, resumo, espera)
        except Exception as exc:  # noqa: BLE001 - never stops the start, nor the other accounts
            log.error('Exemplo da conta %s não acertado na partida (%s); a próxima tenta de novo.', conta, _falha(exc))
    return resumo


def _acertar_exemplo(root, conta, com_contas, gerenciador, resumo, espera) -> None:
    """``acertar_exemplos`` for one account. The caller holds the account's lock."""
    if exemplo.estado_da_conta(root, conta)['montando']:
        # A set-up running (its own steps settle what it makes), or one the server's stop interrupted (the next reading of
        # the state discards what it left: ``_em_montagem``).
        return
    if exemplo.itens_na_lixeira(root, conta, com_contas):
        for caso in exemplo.devolver_da_lixeira(root, conta, com_contas, gerenciador, espera):
            resumo['devolvidos'] += 1
            log.warning('Exemplo %s devolvido da lixeira na partida: a remoção dele não tinha terminado.', caso)
        return
    if not com_contas:
        return
    import os
    import acesso
    for caso in acesso.exemplos_da_conta(root, conta):
        # Only what the deletion took away for good: never an example with its folder in its place.
        if os.path.lexists(os.path.join(root, 'casos', caso)) or not exemplo.remocao_confirmada(root, caso):
            continue
        acesso.marcar_caso_apagado(root, caso)
        # Read only when nothing newer says otherwise: an example set up since then (``pronto``) and an error come first.
        exemplo.anotar(root, conta, removido=True)
        resumo['removidos'] += 1
        log.warning('Exemplo %s apagado de vez sem registro na conta: registrado como removido na partida.', caso)


def aguardar_montagem(conta, prazo=None) -> None:
    """Wait for the background set-up of ``conta`` (tests)."""
    linha = _MONTAGENS.get(conta)
    if linha is not None:
        linha.join(prazo)


def parar_montagens(root) -> None:
    """Tell every set-up of ``root`` running in this process to stop between two steps (the server's close)."""
    raiz = _raiz(root)
    for linha in list(_MONTAGENS.values()):
        if getattr(linha, 'root', None) == raiz:
            linha.parar.set()


def encerrar_montagens(root, prazo) -> bool:
    """The server's close (Sonda, on the first login of telas-o4): the set-ups of ``root`` are told to stop and get up to
    ``prazo`` seconds to do so, so nothing writes in the data folder after the server ended. True when none is left; else
    logged (the thread is a daemon and goes with the process; the next start discards what it left)."""
    import time
    parar_montagens(root)
    raiz, limite = _raiz(root), time.monotonic() + max(0.0, prazo)
    vivas = [linha for linha in list(_MONTAGENS.values()) if getattr(linha, 'root', None) == raiz]
    for linha in vivas:
        linha.join(max(0.0, limite - time.monotonic()))
    restantes = [linha.name for linha in vivas if linha.is_alive()]
    if restantes:
        log.warning('Montagem do exemplo ainda em curso no fechamento do servidor (%s): segue até o fim do processo.',
                    ', '.join(restantes))
    return not restantes


def _anotar_removido(root, conta, com_contas, caso):
    """The removal as the person's choice: the register marks the case deleted and the state says ``removido`` (the page
    does not set the example up again by itself)."""
    if com_contas:
        import acesso
        acesso.marcar_caso_apagado(root, caso)
    exemplo.anotar(root, conta, removido=True, erro=None)


def _remover(root, conta, com_contas, caso, quem, gerenciador=None):
    """Delete the example for good and record the removal. A deletion that answers an error is settled by what is on the
    disk, never by its sentence (04/12/2026, decided by the Maestro):

    - past its point of no return (confirmed; the next start concludes it): the example will not come back, so the
      removal is recorded now, and the route answers ``removido``. The error stays in the server's log. It used to be
      raised with nothing recorded: the state then read ``ausente``, with which the page sets the example up again;
    - with the example left in the trash (part of it set aside, to go back at the next start): ``REMOCAO_PENDENTE``, the
      sentence of the state the account is in from now on (``remocao_pendente``);
    - refused before anything was moved: the deletion's own refusal, and the example as it was."""
    try:
        exemplo.apagar_arquivos(root, caso, quem=quem, gerenciador=gerenciador)
    except Exception as exc:  # noqa: BLE001 - decided below by what the deletion left; raised again when nothing says otherwise
        if exemplo.remocao_confirmada(root, caso):
            log.warning('Remoção do exemplo %s confirmada e não concluída (%s): fica registrada como removida, e a próxima '
                        'partida conclui o apagamento.', caso, _falha(exc))
        elif exemplo.itens_na_lixeira(root, conta, com_contas):
            log.warning('Remoção do exemplo %s não terminou (%s): ele espera a próxima partida, que o devolve ou conclui.',
                        caso, _falha(exc))
            raise ValueError(REMOCAO_PENDENTE) from exc
        else:
            raise
    _anotar_removido(root, conta, com_contas, caso)


def executar(root, modo, principal, operation, data, *, com_contas, gerenciador=None):
    """The first-use operation, after the gate. ValueError with the reason; autorizacao.Recusa when refused."""
    import autorizacao
    if not isinstance(data, dict) or set(data) - CAMPOS[operation]:
        raise ValueError('Campos inválidos no primeiro uso.')
    # The legacy guest has no example nor tour (decision A(a)): the gate refuses it (no cell in the MATRIZ).
    conta = _conta(principal, com_contas)
    quem = principal.get('nome') or principal.get('conta') or 'operador local'
    if operation == 'primeiro-uso-estado':
        return estado(root, modo, principal, com_contas, gerenciador)
    if operation == 'primeiro-uso-tour':
        _requisicao(data)
        valor = data.get('estado')
        if valor not in TOUR:
            raise ValueError('Estado do tour: visto, pulado ou reiniciar.')
        exemplo.anotar(root, conta, tour=None if valor == 'reiniciar' else valor)
        return estado(root, modo, principal, com_contas)
    requisicao = _requisicao(data)
    with _trava_da_conta(conta):
        # Under the lock (B1 of the Coruja on af75265): two tabs asking at once see the first set-up and open no second.
        if _em_montagem(root, conta, com_contas, gerenciador):
            if operation == 'exemplo-remover':
                raise ValueError('O exemplo ainda está sendo montado. Espere ficar pronto para removê-lo.')
            return estado(root, modo, principal, com_contas, gerenciador)  # a second click while it is being set up
        atual = exemplo.caso_da_conta(root, conta, com_contas)
        # In the trash: a removal that did not end, and waits for the next start (``remocao_pendente``). Nothing is removed
        # again nor set up meanwhile: another removal would be refused by the one still to settle, and a new example would
        # live beside the old one when the start takes it back.
        na_lixeira = bool(exemplo.itens_na_lixeira(root, conta, com_contas))
        if operation == 'exemplo-remover':
            caso = data.get('caso')
            if not isinstance(caso, str) or caso != atual or not autorizacao_da_dona(root, caso, conta, com_contas):
                raise autorizacao._proibida()
            if na_lixeira:
                raise ValueError(REMOCAO_PENDENTE)
            _remover(root, conta, com_contas, caso, quem, gerenciador)
        elif na_lixeira:
            if operation == 'exemplo-recriar':
                raise ValueError(REMOCAO_PENDENTE)
            return estado(root, modo, principal, com_contas, gerenciador)  # exemplo-criar: the state says why not
        elif operation == 'exemplo-criar':
            if atual is None and exemplo.estado_da_conta(root, conta)['requisicao'] != requisicao:
                _iniciar_montagem(root, conta, com_contas, gerenciador)
        elif operation == 'exemplo-recriar' and exemplo.estado_da_conta(root, conta)['requisicao'] != requisicao:
            if atual is not None:
                _remover(root, conta, com_contas, atual, quem, gerenciador)
            _iniciar_montagem(root, conta, com_contas, gerenciador)
        exemplo.anotar(root, conta, requisicao=requisicao)
    return estado(root, modo, principal, com_contas, gerenciador)


def autorizacao_da_dona(root, caso, conta, com_contas) -> bool:
    """Only the owner removes, and only a real example (R1 of the Coruja on 3b8abdc): id, mark and register agree."""
    return exemplo.do_exemplo_da_conta(root, caso, conta, com_contas)
