"""Rotas do primeiro uso (item 8, PROD-10; .maestro/equipe/CONTRATO_PRIMEIRO_USO.md).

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
log = logging.getLogger('vlado.primeiro_uso')


def _trava_da_conta(conta):
    with _TRAVA:
        return _TRAVAS.setdefault(conta, threading.Lock())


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


def estado(root, modo, principal, com_contas) -> dict:
    conta = _conta(principal, com_contas)
    proprio = exemplo.estado_da_conta(root, conta)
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
    else:
        info = {'estado': 'ausente'}
    return {'tour': proprio['tour'], 'exemplo': info}


def _montar(root, conta, com_contas, gerenciador=None):
    """Create the example of ``conta``. On failure, what was made is deleted and the reason kept for the page."""
    import acesso
    caso = exemplo.novo_id()
    if com_contas:
        acesso.registrar_exemplo(root, caso, conta)
    try:
        exemplo.montar(root, conta, caso=caso)
        exemplo.marcar_no_catalogo(root, caso)
    except Exception as exc:  # noqa: BLE001 - the page says it was not set up; nothing half-made stays
        log.exception('Apuração de exemplo não montada.')
        try:
            if exemplo.marca(root, caso):
                exemplo.apagar_arquivos(root, caso, quem='primeiro uso', gerenciador=gerenciador)
        finally:
            if com_contas:
                acesso.marcar_caso_apagado(root, caso)
        exemplo.anotar(root, conta, erro=f'{type(exc).__name__}: {str(exc)[:200]}', removido=False)
        return None
    exemplo.anotar(root, conta, erro=None, removido=False)
    return caso


def _remover(root, conta, com_contas, caso, quem, gerenciador=None):
    import acesso
    exemplo.apagar_arquivos(root, caso, quem=quem, gerenciador=gerenciador)
    if com_contas:
        acesso.marcar_caso_apagado(root, caso)
    exemplo.anotar(root, conta, removido=True, erro=None)


def executar(root, modo, principal, operation, data, *, com_contas, gerenciador=None):
    """The first-use operation, after the gate. ValueError with the reason; autorizacao.Recusa when refused."""
    import autorizacao
    if not isinstance(data, dict) or set(data) - CAMPOS[operation]:
        raise ValueError('Campos inválidos no primeiro uso.')
    # The legacy guest has no example nor tour (decision A(a)): the gate refuses it (no cell in the MATRIZ).
    conta = _conta(principal, com_contas)
    quem = principal.get('nome') or principal.get('conta') or 'operador local'
    if operation == 'primeiro-uso-estado':
        return estado(root, modo, principal, com_contas)
    if operation == 'primeiro-uso-tour':
        _requisicao(data)
        valor = data.get('estado')
        if valor not in TOUR:
            raise ValueError('Estado do tour: visto, pulado ou reiniciar.')
        exemplo.anotar(root, conta, tour=None if valor == 'reiniciar' else valor)
        return estado(root, modo, principal, com_contas)
    requisicao = _requisicao(data)
    with _trava_da_conta(conta):
        atual = exemplo.caso_da_conta(root, conta, com_contas)
        if operation == 'exemplo-remover':
            caso = data.get('caso')
            if not isinstance(caso, str) or caso != atual or not autorizacao_da_dona(root, caso, conta, com_contas):
                raise autorizacao._proibida()
            _remover(root, conta, com_contas, caso, quem, gerenciador)
        elif operation == 'exemplo-criar':
            if atual is None and exemplo.estado_da_conta(root, conta)['requisicao'] != requisicao:
                _montar(root, conta, com_contas, gerenciador)
        elif operation == 'exemplo-recriar' and exemplo.estado_da_conta(root, conta)['requisicao'] != requisicao:
            if atual is not None:
                _remover(root, conta, com_contas, atual, quem, gerenciador)
            _montar(root, conta, com_contas, gerenciador)
        exemplo.anotar(root, conta, requisicao=requisicao)
    return estado(root, modo, principal, com_contas)


def autorizacao_da_dona(root, caso, conta, com_contas) -> bool:
    """Only the owner removes, and only a real example (R1 of the Coruja on 3b8abdc): id, mark and register agree."""
    return exemplo.do_exemplo_da_conta(root, caso, conta, com_contas)
