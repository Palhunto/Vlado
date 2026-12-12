"""Sessão, entrada, ativação, a própria conta e a gestão de contas da Mesa (modos ``local-contas`` e ``piloto``).

Aqui ficam quem chama (a conta relida do armazenamento a cada requisição, com a redação e as
apurações ao alcance), as operações públicas antes da sessão (entrar, ativar, primeiro
administrador), as ``conta-*`` (cada pessoa sobre a própria conta: perfil, senha e sessões; o id
de outra conta nunca é aceito). A gestão das outras contas da redação fica em ``rotas_equipe``; as
antigas ``contas-*`` saíram com o convite por e-mail. O que cada papel alcança é
decidido num lugar só, ``autorizacao.conferir``; este módulo não lê o papel para autorizar.
Origem, CSRF e leitura do corpo continuam no servidor; este módulo nunca lê nem grava chaves de API.
"""
from __future__ import annotations

import html
from http.cookies import SimpleCookie
import importlib
import ipaddress
import json
import os
import re
import secrets
import sys
import time

import acesso
import autorizacao
import correio
import proxies_confiaveis
import rascunhos
import registro_acesso
import rotas_conversa
import rotas_documentos
import rotas_equipe

# What the legacy guest profile may call: the guest column of the matrix (`autorizacao.MATRIZ`) is exactly
# OPERACOES_CONVIDADO plus the own account (`CONTA_PROPRIA`).
OPERACOES_CONVIDADO = ('codex-status', 'codex-listar', 'codex-estimativa', 'codex-perguntar', 'codex-eventos', 'codex-cancelar',
                       'codex-retomar', 'codex-original', 'sessao-sair', *rascunhos.OPERACOES)
# Guest operations on an existing conversation: the conversation's case is checked on every call.
OPERACOES_CONVERSA = ('codex-eventos', 'codex-cancelar', 'codex-original', 'codex-retomar')
# Before a session exists (hosted mode only): Origin + JSON, no CSRF, small bodies.
OPERACOES_PUBLICAS = ('entrar', 'ativar', 'ativacao-consultar', 'primeiro-admin', 'convite-consultar', 'convite-aceitar',
                      'senha-esqueci', 'senha-redefinir', 'email-confirmar', 'entrar-segundo-fator')
ESQUECI_ENVIADO = 'Se houver uma conta com esse e-mail, a mensagem para redefinir a senha foi enviada.'
ESQUECI_DESLIGADO = 'Nesta instalação a senha é recuperada por quem administra a redação.'
AMBIENTES = ('homologacao', 'editorial', 'demonstracao')
SEM_SESSAO = 'Sessão expirada ou encerrada. Entre novamente.'
# Asking and retrying both spend one of the guest's daily questions (given back if refused).
OPERACOES_COM_COTA = ('codex-perguntar', 'codex-retomar')
ATIVOS_CONVERSA = frozenset({'preparando', 'executando', 'publicando'})
# The deletion of an account takes the files of its example, and a conversation of the example may be running: it is
# stopped first and waited for this long (the stop is asked, not immediate). Past it the account goes all the same, the
# example stays whole on disk and the log says so (deploy/MONITORAMENTO.md).
ESPERA_DO_EXEMPLO_S = 10
PASSO_DA_ESPERA_S = 0.05
COOKIE_PILOTO ='vlado_sessao'
# Each person on the own account (contract, 5.4): the account is always the session's, never one named in the body.
CONTA_PROPRIA = ('conta-ver', 'conta-atualizar', 'conta-senha-trocar', 'conta-sessoes', 'conta-sessao-encerrar',
                 'conta-sessoes-encerrar-outras', 'conta-email-trocar', 'conta-fator-iniciar', 'conta-fator-confirmar',
                 'conta-fator-codigos', 'conta-fator-remover', 'conta-termos-aceitar', 'conta-exportar', 'conta-excluir')
_CAMPOS_DA_CONTA = {'conta-ver': set(), 'conta-atualizar': {'nome', 'idioma'}, 'conta-senha-trocar': {'senha_atual', 'senha_nova'},
                    'conta-sessoes': set(), 'conta-sessao-encerrar': {'sessao'}, 'conta-sessoes-encerrar-outras': set(),
                    'conta-email-trocar': {'email', 'senha'}, 'conta-fator-iniciar': {'senha', 'codigo'},
                    'conta-fator-confirmar': {'codigo'}, 'conta-fator-codigos': {'senha', 'codigo'},
                    'conta-fator-remover': {'senha'}, 'conta-termos-aceitar': {'versao'}, 'conta-exportar': set(),
                    'conta-excluir': {'nome', 'senha'}}
COOKIE_APARELHO = 'vlado_aparelho'  # the mark of a device an account already used (contract, 8.2); one year
APARELHO_SEGUNDOS = 365 * 24 * 3600
COOKIE_SEGUNDO_PASSO = 'vlado_passo2'  # the ticket between the right password and the second factor (five minutes)
_NAVEGADORES = (('Edg/', 'Edge'), ('OPR/', 'Opera'), ('Firefox/', 'Firefox'), ('Chrome/', 'Chrome'), ('Safari/', 'Safari'))
_SISTEMAS = (('Android', 'Android'), ('iPhone', 'iOS'), ('iPad', 'iOS'), ('Windows', 'Windows'), ('Mac OS X', 'macOS'),
             ('Linux', 'Linux'))


class Arquivo:
    """An answer that is a file to save (operations of type B): the handler sends it as an attachment."""

    def __init__(self, nome: str, conteudo: bytes, tipo='application/json; charset=utf-8'):
        self.nome, self.conteudo, self.tipo = nome, conteudo, tipo


def aparelho(agente, cliente='web'):
    """The device label of a session, from the browser's header: two words out of closed lists, never the header
    itself (it is text the client chooses, and it would be shown back in the list of sessions)."""
    if cliente == 'android':
        return 'Aplicativo Android'
    agente = agente if isinstance(agente, str) else ''
    navegador = next((nome for marca, nome in _NAVEGADORES if marca in agente), 'Navegador')
    sistema = next((nome for marca, nome in _SISTEMAS if marca in agente), None)
    return f'{navegador} · {sistema}' if sistema else navegador


def _trocar_email(root, conta, data, ip, origem):
    """``conta-email-trocar``: asks the password; the change only happens when the link sent to the NEW address is
    used (``email-confirmar``). The answer is the same whether the address is free or already of another account,
    and the messages leave in another thread, so its time is the same too; nothing is ever sent to an address in
    use. The current address is told of the request. With the transport ``tela`` the link goes back to who asked."""
    pedido = acesso.pedir_troca_de_email(root, conta, data.get('email'), data.get('senha'), ip)
    link = f'{(origem or "").rstrip("/")}/confirmar-email/{pedido["token"]}'
    if pedido['antigo']:
        correio.enviar_depois('email_aviso', pedido['antigo'], pedido['idioma'], {}, conta=conta, raiz=root)
    if not rotas_equipe.com_envio():
        return {'estado': 'confirmacao_enviada', 'link': link}
    if pedido['enviar']:
        correio.enviar_depois('email_novo', pedido['novo'], pedido['idioma'],
                              {'link': link, 'origem': origem, 'minutos': acesso.REDEFINICAO_MINUTOS}, conta=conta, raiz=root)
    return {'estado': 'confirmacao_enviada'}


def avisar_bloqueio_do_fator(root, exc):
    """Five wrong codes in a row blocked the second factor of an account: the person is told, at the account's own
    address. In the sign-in the code is only asked after the right password, so somebody else may have it."""
    aviso = getattr(exc, 'aviso', None)
    if aviso and aviso.get('email'):
        correio.enviar_depois('fator_bloqueado', aviso['email'], aviso['idioma'], {'minutos': acesso.BLOQUEIO_MINUTOS},
                              conta=aviso['id'], raiz=root)


def _fator(root, operation, conta, data, ip, atual=None):
    """``conta-fator-*``: the own second factor. The seed and the reserve codes go out once, in the answer of the
    operation that makes them, and never again; the person is told by e-mail of every change."""
    if operation == 'conta-fator-iniciar':
        return acesso.iniciar_fator(root, conta, data.get('senha'), data.get('codigo'), ip)
    if operation == 'conta-fator-confirmar':
        resposta = {'estado': 'fator_ativado', 'codigos_de_reserva': acesso.confirmar_fator(root, conta, data.get('codigo'), ip, sessao_atual=atual)}
    elif operation == 'conta-fator-codigos':
        resposta = {'estado': 'codigos_gerados',
                    'codigos_de_reserva': acesso.novos_codigos_do_fator(root, conta, data.get('senha'), data.get('codigo'), ip)}
    else:
        acesso.remover_fator(root, conta, data.get('senha'), ip)
        resposta = {'estado': 'fator_removido'}
    perfil = acesso.ver_conta(root, conta)['conta']
    if perfil['email']:
        correio.enviar_depois('fator_alterado', perfil['email'], perfil['idioma'], {}, conta=conta, raiz=root)
    return resposta


def parar_exemplos_e_esperar(gerenciador, casos, espera=None) -> bool:
    """Stop whatever runs in ``casos`` (the examples of an account that was just deleted: nobody else reaches them) and
    wait up to ``ESPERA_DO_EXEMPLO_S`` for it to end: the conversations, and the tool calls still in course, which go on
    after their turn ended. It is what the definitive deletion looks at before it takes the files (``apagamento._ativo``
    and the tool calls): a conversation being stopped stays ``cancelando`` until its turn ends, and the deletion refuses
    the case meanwhile. True when nothing of ``casos`` runs any more."""
    from apagamento import ESTADOS_ATIVOS
    casos = frozenset(casos)
    with gerenciador.lock:
        alvos = [identificador for identificador, ctx in gerenciador.contexts.items()
                 if ctx['meta'].get('caso') in casos and ctx['meta'].get('estado') in ATIVOS_CONVERSA]
    for identificador in alvos:
        try:
            gerenciador.cancelar(identificador)
        except (ValueError, OSError, KeyError):
            pass  # already finished or removed: nothing left to stop
    limite = time.monotonic() + (ESPERA_DO_EXEMPLO_S if espera is None else espera)
    while True:
        with gerenciador.lock:
            ocupado = any(ctx['meta'].get('caso') in casos and (ctx.get('busy') or ctx['meta'].get('estado') in ESTADOS_ATIVOS)
                          for ctx in gerenciador.contexts.values())
        if not ocupado and not any(gerenciador.ferramentas_em_curso(caso) for caso in casos):
            return True
        if time.monotonic() >= limite:
            return False
        time.sleep(PASSO_DA_ESPERA_S)


def conta_propria(root, operation, data, principal, ip=None, origem=None, marca=None, termos=None, gerenciador=None,
                  parar_e_esperar=None):
    """``POST /api/conta-*``: the person on the own account. ``principal`` is the session; nothing here takes the id
    of an account, and the session that asks is told apart by its public id (never the cookie). ``termos`` are the
    terms in force where the service has them (``acesso.termos_vigentes``, only in the hosted mode). ``gerenciador`` and
    ``parar_e_esperar`` are the server's, for the files of the example of an account that deletes itself."""
    if operation not in CONTA_PROPRIA or not isinstance(data, dict):
        raise ValueError('Operação de conta desconhecida.')
    if set(data) - _CAMPOS_DA_CONTA[operation]:
        raise ValueError('Campos inválidos no pedido de conta.')
    conta, atual = principal.get('conta'), principal.get('sessao')
    if not conta:
        raise ValueError('Contas só existem nos modos com login.')
    if operation == 'conta-ver':
        return {**acesso.ver_conta(root, conta, termos), 'sessao': atual}
    if operation == 'conta-exportar':  # the own data, as a file (contract, 8.4; 4b-2 and 4b-2b)
        dados = {**acesso.exportar_conta(root, conta), **partes_de_outros_donos(root, conta)}
        return Arquivo(f'vlado-meus-dados-{dados["gerado_em"][:10]}.json',
                       json.dumps(dados, ensure_ascii=False, indent=2).encode('utf-8'))
    if operation == 'conta-excluir':  # the own account, for good (contract, 8.4; 4b-3): the handler clears the cookies
        acesso.excluir_conta(root, conta, data.get('nome'), data.get('senha'), ip, gerenciador=gerenciador,
                             parar_e_esperar=parar_e_esperar)
        _esquecer_avisos(root, conta)
        return {'estado': 'conta_excluida'}
    if operation == 'conta-termos-aceitar':
        return {'estado': 'termos_aceitos', 'termos': acesso.aceitar_termos(root, conta, data.get('versao'), termos, ip)}
    if operation == 'conta-atualizar':
        return acesso.atualizar_perfil(root, conta, nome=data.get('nome'), idioma=data.get('idioma'))
    if operation == 'conta-email-trocar':
        return _trocar_email(root, conta, data, ip, origem)
    if operation.startswith('conta-fator-'):
        return _fator(root, operation, conta, data, ip, atual)
    if operation == 'conta-senha-trocar':
        encerradas = acesso.trocar_senha(root, conta, data.get('senha_atual'), data.get('senha_nova'), atual, ip, marca=marca)
        perfil = acesso.ver_conta(root, conta)['conta']
        if perfil['email']:  # the person is told, at the account's own address (contract, 8.1)
            correio.enviar_depois('senha_trocada', perfil['email'], perfil['idioma'], {}, conta=conta, raiz=root)
        return {'estado': 'senha_trocada', 'sessoes_encerradas': encerradas}
    if operation == 'conta-sessao-encerrar':
        acesso.encerrar_sessao_da_conta(root, conta, data.get('sessao'), atual)
    elif operation == 'conta-sessoes-encerrar-outras':
        return {'encerradas': acesso.encerrar_outras_sessoes(root, conta, atual),
                'sessoes': acesso.sessoes_da_conta(root, conta, atual)}
    return {'sessoes': acesso.sessoes_da_conta(root, conta, atual)}


# The parts of the export that other owners' files give (contract, 4b-2b). Each module that records who created
# something answers `itens_da_conta(root, conta, casos)` with `[{tipo, caso, criado_em, id}]`; the audit log answers
# `registro_acesso.acessos_da_conta(root, conta)`. A part that is missing (its function does not exist yet) or cannot
# be read leaves its code in `incompleto`, and the rest of the file still leaves.
# A module that keeps its records in one collection of events (`COLECAO`, an `evidencias.Colecao`) and has no function
# of its own answers by the collection (`_leitor_de_itens`): the records of the verification dossier, which came
# after this list was first made. Each module is a part of its own, so a record of one that cannot be read never
# takes another's items out of the file. `testes/test_itens_da_conta.py` fails when a module that records the account
# is neither here nor in its list of what stays out.
MODULOS_DE_ITENS = ('apuracao', 'caderno', 'revisao_humana', 'conferencia_redacao', 'codex_apuracao', 'diligencias',
                    'evidencias', 'sugestoes_quadros',
                    'dossies', 'dossie_tarjas', 'ocr_conferido', 'origens', 'outro_lado', 'publicacao',
                    'lai_registro', 'acesso', 'rotas_documentos', 'rascunhos')
_CAMPOS_DO_ITEM = ('tipo', 'caso', 'criado_em', 'id')
MAX_ITENS_CRIADOS = 20000
# A conversation that is recorded and cannot be read (zeroed by a power loss, with no closing copy): nobody knows who
# created it, so the file cannot say whether it is the person's. It never takes the export down (decided by the Maestro,
# 04/12/2026): the conversations' module gives the ones it cannot read apart (`ilegiveis`, 7aa865e7 of the Plataforma),
# and the file lists them in `nao_incluidos`, each with `motivo` and `texto`, in the words of a case's own export
# (`exportar_caso`), with `conversas_ilegiveis` in `incompleto`. By case and id only in a case the account reaches
# today: the cases asked are all of the newsroom (what the person created in a case it left is still its own), and the
# id of a case the person does not take part in is not the person's to know; those are only counted.
MODULO_DAS_CONVERSAS = 'codex_apuracao'
ID_DA_CONVERSA = r'[a-f0-9]{32}'
CONVERSA_ILEGIVEL = 'Esta conversa não se lê: não se sabe quem a criou. Se era sua, ela não entra.'
ILEGIVEIS_FORA_DO_ALCANCE = ('Conversas que não se leem, de apurações da redação de que você não participa: se alguma era sua, '
                             'ela não entra.')
ILEGIVEIS_SEM_APURACAO = ('Conversas antigas da instalação que não se leem e, por isso, não dizem de que apuração são: se '
                          'alguma era sua, ela não entra.')


def _esquecer_avisos(root, conta) -> None:
    """The account is gone: so are its confirmations of the notice of secrecy. A failure here never undoes the
    deletion (the account no longer exists); the server's log says it, the file is left for the operator."""
    try:
        rotas_documentos.apagar_confirmacoes_da_conta(root, conta)
    except (OSError, ValueError) as exc:
        _parte_falhou('aviso_sigilo', exc)


def _parte_falhou(parte: str, exc: BaseException) -> None:
    """A part of another owner failed: the server's log says which and the kind of error, never its text (it may
    carry a path or a value of a case); the person only sees the part's code in `incompleto` (B1 of the review)."""
    print(f'Exportação de dados: a parte {parte} falhou ({type(exc).__name__}); ela sai como incompleta.',
          file=sys.stderr, flush=True)


def _funcao(modulo: str, nome: str):
    try:
        return getattr(importlib.import_module(modulo), nome, None)
    except Exception as exc:  # noqa: BLE001 - a module that does not load is a missing part, never a failed export
        _parte_falhou(modulo, exc)
        return None


def _leitor_de_itens(nome: str):
    """The module's answer to "what did this account create": its own `itens_da_conta` or, when it has none, that of
    its collection of events (`COLECAO.itens_da_conta`: the records whose first event is of the account). None when
    the module does not load or has neither."""
    ler = _funcao(nome, 'itens_da_conta')
    if ler is None and nome in sys.modules:  # it loaded and has no function of its own: the collection answers
        ler = getattr(getattr(sys.modules[nome], 'COLECAO', None), 'itens_da_conta', None)
    return ler


def _itens_criados(root, conta, ilegiveis=None) -> tuple[list | None, bool]:
    """(items, whole): what the person created in the cases of the own newsroom, from each module apart. A module
    whose function is missing, that fails in any way, or that sends an item out of shape or of another newsroom
    (counted and logged), leaves the list not whole, and the others still come in;
    the items are None only when no module answered. Each item is checked here too: the four fields only, as short
    text, and a case of the own newsroom. Past ``MAX_ITENS_CRIADOS`` the newest ones stay, how many were left out goes
    to the log, and the list is not whole either (N2 of the Coruja on af8be03: the cut was silent). ``ilegiveis`` (a
    dict) is handed to the conversations' module, which fills it with the ones it cannot read instead of failing."""
    casos = acesso.casos_da_redacao_da_conta(root, conta)
    permitidos, itens, respondeu, inteira = set(casos), [], False, True
    for nome in MODULOS_DE_ITENS:
        ler = _leitor_de_itens(nome)
        if ler is None:
            inteira = False
            continue
        try:
            a_parte = {'ilegiveis': ilegiveis} if ilegiveis is not None and nome == MODULO_DAS_CONVERSAS else {}
            lidos = ler(root, conta, list(casos), **a_parte)
            if not isinstance(lidos, list):
                raise TypeError('itens_da_conta não devolveu uma lista')
        except Exception as exc:  # noqa: BLE001 - one module's fault never takes the whole file down (B1)
            _parte_falhou(f'itens_criados ({nome})', exc)
            inteira = False
            continue
        respondeu, descartados = True, 0
        for item in lidos:
            if (isinstance(item, dict) and all(isinstance(item.get(c), str) and 0 < len(item[c]) <= 200 for c in _CAMPOS_DO_ITEM)
                    and item['caso'] in permitidos):
                itens.append({c: item[c] for c in _CAMPOS_DO_ITEM})
            else:
                descartados += 1
        if descartados:  # R3 of the review: an item left out is never silent, and the file never says it is whole
            print(f'Exportação de dados: {descartados} item(ns) de {nome} fora da forma ou da redação ficaram de fora;'
                  ' a parte sai como incompleta.', file=sys.stderr, flush=True)
            inteira = False
    itens.sort(key=lambda item: (item['criado_em'], item['tipo'], item['id']))
    if len(itens) > MAX_ITENS_CRIADOS:  # the oldest ones are left out, and the file never says it is whole
        print(f'Exportação de dados: {len(itens) - MAX_ITENS_CRIADOS} item(ns) além do teto de {MAX_ITENS_CRIADOS} ficaram '
              'de fora (os mais antigos); a parte sai como incompleta.', file=sys.stderr, flush=True)
        itens, inteira = itens[-MAX_ITENS_CRIADOS:], False
    return (itens if respondeu else None), inteira


def _acessos(root, conta) -> list | None:
    ler = getattr(registro_acesso, 'acessos_da_conta', None)
    if ler is None:
        return None
    try:
        lidos = ler(root, conta)
        if not isinstance(lidos, list):
            raise TypeError('acessos_da_conta não devolveu uma lista')
        return lidos
    except Exception as exc:  # noqa: BLE001 - see `_itens_criados`
        _parte_falhou('registro_de_acesso', exc)
        return None


def _conversas_desde(root, conta, ilegiveis=None) -> tuple[bool, str | None]:
    """(whole, since): whether every conversation of the newsroom's cases records who created it. Conversations
    record `criada_por` only from the version that brought it; `codex_apuracao.conversas_sem_criador(root, casos)`
    gives the creation time of the newest one without it (None: there is none). The list of conversations is whole
    from that moment on. Without the function, or when it fails: not whole, since unknown. With ``ilegiveis`` (a dict),
    a conversation that cannot be read goes there instead of failing the part: its date is not known."""
    ler = _funcao('codex_apuracao', 'conversas_sem_criador')
    if ler is None:
        return False, None
    try:
        desde = ler(root, acesso.casos_da_redacao_da_conta(root, conta), **({} if ilegiveis is None else {'ilegiveis': ilegiveis}))
    except Exception as exc:  # noqa: BLE001 - see `_itens_criados`
        _parte_falhou('conversas_anteriores', exc)
        return False, None
    if desde is None:
        return True, None
    return False, desde if isinstance(desde, str) and 0 < len(desde) <= 40 else None


def _nao_incluidos(root, conta, *achados) -> list:
    """What the file leaves out knowing it, each with ``motivo`` and ``texto``: the conversations of the newsroom's cases
    that cannot be read, as each call of the conversations' module gave them (``{'conversas': [{caso, id}],
    'sem_apuracao': n}``; the two calls see the same ones, counted once). By case and id only where the account reaches
    the case today; the others, and the old ones that say no case, by how many. The server's log names every one of the
    newsroom (ids only), for whoever operates the Mesa to recover it from a backup."""
    da_redacao, alcanca = None, frozenset()
    try:
        da_redacao = set(acesso.casos_da_redacao_da_conta(root, conta))
        alcanca = acesso.alcance(root, conta)[0]
    except Exception as exc:  # noqa: BLE001 - see `_itens_criados`: without the reach nothing is named, only counted
        _parte_falhou('nao_incluidos', exc)
    vistas, sem_apuracao = set(), 0
    for achado in achados:
        for conversa in (achado.get('conversas') or []) if isinstance(achado, dict) else []:
            caso, identificador = (conversa.get('caso'), conversa.get('id')) if isinstance(conversa, dict) else (None, None)
            if (isinstance(caso, str) and isinstance(identificador, str) and re.fullmatch(ID_DA_CONVERSA, identificador)
                    and (da_redacao is None or caso in da_redacao)):  # never a case of another newsroom
                vistas.add((caso, identificador))
        quantas = achado.get('sem_apuracao') if isinstance(achado, dict) else None
        if isinstance(quantas, int) and not isinstance(quantas, bool):
            sem_apuracao = max(sem_apuracao, quantas)
    fora = [{'caso': caso, 'conversa': identificador, 'motivo': 'conversa_ilegivel', 'texto': CONVERSA_ILEGIVEL}
            for caso, identificador in sorted(vistas) if caso in alcanca]
    if len(vistas) > len(fora):
        fora.append({'motivo': 'conversa_ilegivel_fora_do_alcance', 'quantidade': len(vistas) - len(fora),
                     'texto': ILEGIVEIS_FORA_DO_ALCANCE})
    if sem_apuracao:
        fora.append({'motivo': 'conversa_ilegivel_sem_apuracao', 'quantidade': sem_apuracao, 'texto': ILEGIVEIS_SEM_APURACAO})
    if fora:
        nomes = ', '.join(f'{identificador} (apuração {caso})' for caso, identificador in sorted(vistas)[:20])
        print(f'Exportação de dados: {len(vistas)} conversa(s) que não se lê(em) e {sem_apuracao} antiga(s) sem apuração '
              f'ficaram de fora; a parte sai como incompleta.{" Conversas: " + nomes + "." if nomes else ""}'
              f'{" E outras " + str(len(vistas) - 20) + "." if len(vistas) > 20 else ""}', file=sys.stderr, flush=True)
    return fora


def partes_de_outros_donos(root, conta) -> dict:
    """`itens_criados` and `acessos` of the export, each one a list or None, `conversas_desde`, `nao_incluidos` (what the
    file leaves out knowing it, with the reason: the conversations that cannot be read), and `incompleto` with the codes
    of what the file does not carry: `itens_criados` and `registro_de_acesso` (the whole part), `conversas_anteriores`
    (the items are in, but the conversations before `conversas_desde`, or of a time not known when it is None, are not)
    and `conversas_ilegiveis` (the ones in `nao_incluidos`: nobody knows who created them). Empty when the file is whole."""
    dos_itens, das_datas = {}, {}
    (itens, itens_inteiros), acessos, inteiras, desde = _itens_criados(root, conta, dos_itens), _acessos(root, conta), True, None
    if itens_inteiros:  # the conversations only matter once every module answered: otherwise `itens_criados` says it
        inteiras, desde = _conversas_desde(root, conta, das_datas)
    fora = _nao_incluidos(root, conta, dos_itens, das_datas)
    incompleto = [codigo for codigo, falta in (('itens_criados', not itens_inteiros), ('conversas_anteriores', not inteiras),
                                               ('conversas_ilegiveis', bool(fora)),
                                               ('registro_de_acesso', acessos is None)) if falta]
    return {'itens_criados': itens, 'acessos': acessos, 'conversas_desde': desde, 'nao_incluidos': fora,
            'incompleto': incompleto}


class RotasContas:
    """Mixin of the request handler: uses its ``_send``, ``_json``, ``headers`` and ``server``."""

    def _sessao_piloto(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
        except Exception:  # noqa: BLE001 - malformed cookie header means no session
            return None, None
        morsel = cookie.get(COOKIE_PILOTO)
        sid = morsel.value if morsel else None
        if not sid:
            return None, None
        try:
            # Where the service is hosted the second factor is mandatory for dono and editor (contract, 8.2), and the
            # terms in force must be accepted (8.4).
            termos = self._termos()
            return acesso.sessao(self.server.root, sid, ip=self._ip(), obrigar_fator=self.server.modo == 'piloto',
                                 termos=termos['versao'] if termos else None), sid
        except (ValueError, OSError):
            self.acesso_indisponivel = True  # answered with 503, never with a dropped connection
            return None, sid

    def _termos(self):
        """The terms in force: only in the hosted mode (the installed Mesa has no terms of service)."""
        return acesso.termos_vigentes() if self.server.modo == 'piloto' else None

    def _cookie(self, nome):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
        except Exception:  # noqa: BLE001 - a malformed cookie header means no cookie
            return None
        morsel = cookie.get(nome)
        return morsel.value if morsel else None

    def _bilhete_do_segundo_passo(self):
        return self._cookie(COOKIE_SEGUNDO_PASSO)

    def _marca_do_aparelho(self):
        """The device mark of this browser: the one it sent, or a fresh one. A fresh one only becomes the
        browser's cookie if what it is doing works (a sign-in, or a link only the person receives): a refusal
        never sets it."""
        valor = self._cookie(COOKIE_APARELHO)
        return valor if valor and acesso.SID.fullmatch(valor) else secrets.token_urlsafe(32)

    def _cookie_do_aparelho(self, marca):
        """`Lax`, not `Strict`: the links of the messages are opened from the mail program, and the mark must
        travel with the sign-in that follows them."""
        return (f'{COOKIE_APARELHO}={marca}; HttpOnly; ' + ('Secure; ' if self.server.modo == 'piloto' else '')
                + f'SameSite=Lax; Path=/; Max-Age={APARELHO_SEGUNDOS}')

    def _sem_bilhete(self, exc=None):
        """The `Set-Cookie` that takes the ticket of the second step out of the browser, when there is one to take:
        the session opened, or the ticket died (unknown, expired, or killed by its fifth wrong code). While the
        factor is only blocked the ticket still stands, and so does its cookie: a reserve code gets in with it."""
        if exc is not None and not (isinstance(exc, acesso.EntradaExpirada) or getattr(exc, 'bilhete_morto', False)):
            return []
        if not self._cookie(COOKIE_SEGUNDO_PASSO):
            return []
        return [f'{COOKIE_SEGUNDO_PASSO}=; {self.server.atributos_cookie()}; Max-Age=0']

    def _recusa_do_passo(self, status, corpo, exc):
        """A refusal that may have ended the second step."""
        cookies = self._sem_bilhete(exc)
        self._send(status, json.dumps(corpo, ensure_ascii=False).encode('utf-8'), extra={'Set-Cookie': cookies} if cookies else None)

    def _entrou(self, sid, csrf, conta, marca, cliente):
        """The answer of every sign-in that worked: the session and the device mark as cookies, and, for a device
        the account had never used, a notice to the account's own address (W08, rule 6)."""
        if conta.get('aparelho_novo') and conta.get('email'):
            correio.enviar_depois('novo_acesso', conta['email'], conta.get('idioma'),
                                  {'aparelho': aparelho(self.headers.get('User-Agent'), cliente)}, conta=conta['id'],
                                  raiz=self.server.root)
        publica = {k: conta[k] for k in ('id', 'nome', 'login', 'email', 'papel', 'casos')}
        self._send(200, json.dumps({'conta': publica, 'csrf': csrf, 'destino': autorizacao.destino_inicial(conta)},
                                   ensure_ascii=False).encode('utf-8'),
                   # The session goes last: a client that keeps one `Set-Cookie` per answer keeps the session.
                   extra={'Set-Cookie': [*self._sem_bilhete(), self._cookie_do_aparelho(marca),
                                         f'{COOKIE_PILOTO}={sid}; {self.server.atributos_cookie()}']})

    def _endereco_socket(self):
        """The TCP peer, never a forwarded header."""
        return self.client_address[0]

    def _cliente_local(self):
        """First-administrator form: loopback peer, local Host and local Origin, whatever proxy settings say."""
        try:
            loopback = ipaddress.ip_address(self._endereco_socket()).is_loopback
        except ValueError:
            loopback = False
        return (self.server.modo == 'local-contas' and loopback
                and self.headers.get('Host') == self.server.host_permitido
                and self.headers.get('Origin') == self.server.origin)

    def _primeiro_acesso(self):
        try:
            return acesso.primeiro_acesso_disponivel(self.server.root)
        except (ValueError, OSError):
            return False

    def _principal(self):
        """Who is calling: in local mode the single operator (admin); in hosted mode the account session.

        Read once per request: the account is re-read from the store on every request, so deactivation,
        role and case changes apply to the next one."""
        if self.server.modo == 'local':
            # No accounts, no newsroom, no ownership: the only caller for whom `casos` is None (every case).
            return {'papel': 'dono', 'conta': None, 'nome': None, 'login': None, 'email': None, 'organizacao': None,
                    'casos': None, 'responsavel_de': None, 'pendencias': [], 'csrf': self.server.token}
        if not hasattr(self, '_principal_requisicao'):
            self._principal_requisicao = self._sessao_piloto()[0]
        return self._principal_requisicao

    def _proibido(self, mensagem='Operação não permitida para este acesso.', codigo=None):
        self._json(403, {'estado': 'proibido', 'erro': mensagem, **({'codigo': codigo} if codigo else {})})

    def _sem_principal(self, api=False):
        if getattr(self, 'acesso_indisponivel', False):
            self._json(503, {'estado': 'indisponivel', 'erro': 'Registro de acesso indisponível. Avise a administração.'})
        elif api:
            self._json(401, {'estado': 'sem_sessao', 'codigo': 'sessao_expirada', 'erro': SEM_SESSAO})
        else:
            self._send(303, b'', 'text/plain; charset=utf-8', {'Location': '/entrar'})

    def _convite_antigo(self):
        """Old invitation links no longer sign anyone in; they point to the account sign-in page."""
        texto = ('<p lang="pt-BR">Os convites por link foram substituídos por contas individuais. '
                 'Peça à administração o link de ativação da sua conta, ou <a href="/entrar">entre com login e senha</a>.</p>'
                 '<p lang="en">Invitation links were replaced by individual accounts. Ask the administrators for your '
                 'account activation link, or <a href="/entrar">sign in with your login and password</a>.</p>')
        self._send(410, (f'<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
                         f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                         f'<title>Vlado</title><link rel="stylesheet" href="/tokens.css"><link rel="stylesheet" href="/style.css"><main class="panel">{texto}</main></html>'
                         ).encode('utf-8'), 'text/html; charset=utf-8')

    def _pagina_recusada(self, recusa):
        """The page asked by an account the gate refused (a suspended newsroom): a plain notice, no data of anybody."""
        ingles = {'redacao_suspensa': "This account's newsroom is suspended. Talk to whoever runs the service."}
        texto = (f'<p lang="pt-BR">{html.escape(str(recusa.corpo.get("erro") or "Indisponível para esta conta."))}</p>'
                 f'<p lang="en">{html.escape(ingles.get(recusa.codigo, "Not available for this account."))}</p>')
        self._send(recusa.status, (f'<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
                                   f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                                   f'<title>Vlado</title><link rel="stylesheet" href="/tokens.css"><link rel="stylesheet" href="/style.css"><main class="panel">{texto}</main></html>'
                                   ).encode('utf-8'), 'text/html; charset=utf-8')

    def _esqueci_ligado(self):
        """Whether "esqueci a senha" works here: only with real delivery, as there is nobody to show the link to
        (contract, 8.1). A wrong mail configuration reads as off."""
        try:
            return correio.transporte() != 'tela'
        except ValueError:
            return False

    def _ambiente_publico(self):
        if self.server.modo != 'piloto':
            return None
        valor = os.environ.get('VLADO_AMBIENTE', '').strip()
        return valor if valor in AMBIENTES else 'homologacao'

    def _ip(self):
        """The client address for rate limits and the audit log (SEG-02, SEG-05).

        With VLADO_PROXIES_CONFIAVEIS (IPs or networks): X-Forwarded-For counts only when the TCP peer is in the list,
        and the client is the first hop from the right that is NOT in the list (see scripts/proxies_confiaveis.py).
        Without the list: the TCP peer, or with VLADO_CONFIAR_PROXY=1 the last X-Forwarded-For hop (previous behaviour)."""
        if self.server.modo == 'piloto':
            redes = proxies_confiaveis.do_ambiente()
            if redes is not None:
                return proxies_confiaveis.ip_do_cliente(self.client_address[0],
                                                        ','.join(self.headers.get_all('X-Forwarded-For') or []), redes)
        if self.server.modo == 'piloto' and os.environ.get('VLADO_CONFIAR_PROXY', '').strip() == '1':
            saltos = [s.strip() for s in self.headers.get('X-Forwarded-For', '').split(',') if s.strip()]
            try:
                return str(ipaddress.ip_address(saltos[-1])) if saltos else self.client_address[0]
            except ValueError:
                pass  # garbage in the header: fall back to the socket address
        return self.client_address[0]

    def _sessao_atual(self):
        principal = self._principal()
        if principal is None:
            self._sem_principal(api=True)
            return
        redacao = principal.get('organizacao')
        self._json(200, {'conta': autorizacao.conta_publica(principal),
                         'organizacao': {'id': redacao['id'], 'nome': redacao['nome']} if redacao else None,
                         'pendencias': list(principal.get('pendencias') or []),
                         'capacidades': autorizacao.capacidades(self.server.root, self.server.modo, principal),
                         'csrf': principal['csrf'], 'ambiente': self._ambiente_publico(),
                         'modo': self.server.modo, 'expira_em': principal.get('expira_em'),
                         'aviso_sigilo': {'versao': rotas_documentos.VERSAO_AVISO}})

    def _sair(self):
        acesso.encerrar(self.server.root, self._sessao_piloto()[1])
        self._send(200, b'{"estado": "encerrada"}', extra={
            'Set-Cookie': f'{COOKIE_PILOTO}=; {self.server.atributos_cookie()}; Max-Age=0'})

    def _equipe(self, operation, data, principal):
        """The own account (`conta-*`), the team (`equipe-*`) and who takes part in a case (`caso-*`). A refused
        operation is audited once (`admin_recusada`, with the reason: validation, wrong password, last dono, blocked)."""
        try:
            if operation in CONTA_PROPRIA:
                resposta = conta_propria(self.server.root, operation, data, principal, ip=self._ip(),
                                         origem=self.server.origin, marca=self._cookie(COOKIE_APARELHO), termos=self._termos(),
                                         gerenciador=self.server.conversas, parar_e_esperar=self._parar_e_esperar)
                if isinstance(resposta, Arquivo):  # audited as a download by `_send` (SEG-02)
                    self._send(200, resposta.conteudo, resposta.tipo,
                               {'Content-Disposition': f'attachment; filename="{resposta.nome}"'})
                    return rotas_conversa.RESPONDIDO
                if operation == 'conta-excluir':  # every session of the account just ended: this browser forgets it
                    self._parar_execucoes(principal['conta'], ())
                    self._send(200, json.dumps(resposta).encode('utf-8'), extra={'Set-Cookie': [
                        f'{COOKIE_PILOTO}=; {self.server.atributos_cookie()}; Max-Age=0',
                        f'{COOKIE_APARELHO}=; HttpOnly; ' + ('Secure; ' if self.server.modo == 'piloto' else '')
                        + 'SameSite=Lax; Path=/; Max-Age=0']})
                    return rotas_conversa.RESPONDIDO
                return resposta
            return rotas_equipe.executar(
                self.server.root, operation, data, principal, ip=self._ip(), parar=self._parar_execucoes,
                gasto_da_redacao=autorizacao.gasto_da_redacao(self.server.root, self.server.modo, principal),
                origem=self.server.origin, modo=self.server.modo, gerenciador=self.server.conversas,
                parar_e_esperar=self._parar_e_esperar)
        except (acesso.SenhaIncorreta, acesso.Bloqueado):
            raise  # already audited where the password is checked (`acesso.confirmar_senha`)
        except (ValueError, OSError) as exc:
            registro_acesso.registrar('admin_recusada', 'falha', principal.get('conta'),
                                      motivo=getattr(exc, 'motivo', 'validacao'), codigo=getattr(exc, 'codigo', None),
                                      alvo=data.get('conta') if isinstance(data.get('conta'), str) else None)
            raise

    def _parar_e_esperar(self, conta_id, casos):
        """The account is gone and the files of its examples (``casos``) go next: what the account has running anywhere is
        stopped now, not after, and what runs in the examples is waited for (``parar_exemplos_e_esperar``)."""
        self._parar_execucoes(conta_id, ())
        return parar_exemplos_e_esperar(self.server.conversas, casos)

    def _parar_execucoes(self, conta_id, casos_mantidos):
        """A deactivated account, or a case taken away, must not keep spending the API in the background."""
        manager = self.server.conversas
        with manager.lock:
            alvos = [cid for cid, ctx in manager.contexts.items()
                     if conta_id in (ctx['meta'].get('dono'), ctx['meta'].get('conta'))
                     and ctx['meta'].get('caso') not in casos_mantidos
                     and ctx['meta'].get('estado') in ATIVOS_CONVERSA]
        for identificador in alvos:
            try:
                manager.cancelar(identificador)
            except (ValueError, OSError, KeyError):
                pass  # already finished or removed: nothing left to stop

    def _publico(self, operation):
        """Sign-in and activation, before any session: Origin + JSON, small body, generic refusals."""
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            length = -1
        if not 0 < length <= 4096:
            self.close_connection = True
            self._descartar_corpo_pequeno()  # up to 32 KB, as for any anonymous request; larger is never read
            self._json(400, {'erro': 'Requisição vazia ou muito grande.'})
            return
        body = self.rfile.read(length)
        registro_acesso.definir(operacao=operation)
        if (self.headers.get('Origin') != self.server.origin
                or self.headers.get_content_type() != 'application/json'):
            self._json(403, {'erro': 'Origem ou sessão não autorizada. Recarregue a página.'})
            return
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError('Requisição deve ser um objeto JSON.')
        except ValueError:
            self._json(400, {'erro': 'Requisição deve ser um objeto JSON.'})
            return
        root = self.server.root
        if operation == 'primeiro-admin':
            self._primeiro_admin(data)
            return
        try:
            if operation == 'entrar':
                marca = self._marca_do_aparelho()
                sid, csrf, conta = acesso.entrar(root, data.get('login'), data.get('senha'), ip=self._ip(),
                                                 cliente=data.get('cliente', 'web'),
                                                 aparelho=aparelho(self.headers.get('User-Agent'), data.get('cliente', 'web')),
                                                 marca=marca)
                self._entrou(sid, csrf, conta, marca, data.get('cliente', 'web'))
            elif operation == 'entrar-segundo-fator':
                # The second step: the ticket is in a cookie of its own, good for this operation only.
                if set(data) - {'codigo'}:
                    raise ValueError('Campos inválidos no segundo passo da entrada.')
                marca = self._marca_do_aparelho()
                sid, csrf, conta = acesso.entrar_segundo_fator(root, self._bilhete_do_segundo_passo(), data.get('codigo'),
                                                               ip=self._ip(), marca=marca)
                self._entrou(sid, csrf, conta, marca, 'web')
            elif operation == 'ativacao-consultar':
                acesso.limitar_ip(self._ip(), 'consultar')
                self._json(200, acesso.consultar_ativacao(root, data.get('token')))
            elif operation == 'convite-consultar':
                acesso.limitar_ip(self._ip(), 'aceitar')
                self._json(200, acesso.consultar_convite(root, data.get('token'), self._termos()))
            elif operation == 'convite-aceitar':
                # The account is born and its first session opens, as a sign-in does. The e-mail is the invitation's.
                acesso.limitar_ip(self._ip(), 'aceitar')
                if set(data) - {'token', 'nome', 'senha', 'termos_versao', 'cliente'}:
                    raise ValueError('Campos inválidos no aceite do convite.')
                marca = self._marca_do_aparelho()  # the browser that accepts is the account's first known device
                sid, csrf, conta = acesso.aceitar_convite(
                    root, data.get('token'), data.get('nome'), data.get('senha'), data.get('termos_versao'), ip=self._ip(),
                    cliente=data.get('cliente', 'web'),
                    aparelho=aparelho(self.headers.get('User-Agent'), data.get('cliente', 'web')), marca=marca,
                    termos=self._termos())
                self._entrou(sid, csrf, conta, marca, data.get('cliente', 'web'))
            elif operation == 'senha-esqueci':
                # One answer, in the same time, whether an account has the address or not: the message leaves in
                # another thread. Without real delivery there is nobody to show the link to (contract, 8.1).
                acesso.limitar_ip(self._ip(), 'esqueci')
                if not self._esqueci_ligado():
                    self._json(400, {'estado': 'erro', 'codigo': 'transporte_indisponivel', 'erro': ESQUECI_DESLIGADO})
                    return
                pedido = acesso.pedir_redefinicao(root, data.get('email'))
                if pedido:
                    token, quem = pedido
                    correio.enviar_depois('redefinicao', quem['email'], quem['idioma'],
                                          {'link': f'{self.server.origin}/redefinir/{token}', 'origem': self.server.origin,
                                           'minutos': acesso.REDEFINICAO_MINUTOS}, conta=quem['id'], raiz=root)
                self._json(200, {'estado': 'enviado', 'mensagem': ESQUECI_ENVIADO})
            elif operation == 'senha-redefinir':
                acesso.limitar_ip(self._ip(), 'redefinir')
                if set(data) - {'token', 'senha', 'codigo'}:
                    raise ValueError('Campos inválidos na redefinição de senha.')
                marca = self._marca_do_aparelho()
                quem = acesso.redefinir_senha(root, data.get('token'), data.get('senha'), data.get('codigo'), self._ip(),
                                              marca=marca)
                if quem['email']:
                    correio.enviar_depois('senha_trocada', quem['email'], quem['idioma'], {}, conta=quem['id'], raiz=root)
                # The link is something only the owner of the mailbox has: this browser becomes the account's known
                # device (and the only one), which is the way out for whoever was kept in protected mode.
                self._send(200, b'{"estado": "senha_redefinida"}', extra={'Set-Cookie': self._cookie_do_aparelho(marca)})
            elif operation == 'email-confirmar':
                # The link sent to the new address: the e-mail of the account changes, and the old address is told.
                acesso.limitar_ip(self._ip(), 'confirmar_email')
                if set(data) - {'token'}:
                    raise ValueError('Campos inválidos na confirmação do e-mail.')
                feito = acesso.confirmar_email(root, data.get('token'))
                if feito['antigo']:
                    correio.enviar_depois('email_trocado', feito['antigo'], feito['idioma'], {}, conta=feito['conta'], raiz=root)
                self._json(200, {'estado': 'email_confirmado'})
            else:
                acesso.limitar_ip(self._ip(), 'ativar')
                marca = self._marca_do_aparelho()
                conta = acesso.ativar(root, data.get('token'), data.get('senha'), marca=marca)
                self._send(200, json.dumps({'estado': 'senha_definida', 'login': conta['login']}).encode('utf-8'),
                           extra={'Set-Cookie': self._cookie_do_aparelho(marca)})
        except acesso.PedeSegundoFator as passo:
            # The password was right and the account has a second factor: no session, only the five-minute ticket.
            self._send(200, json.dumps({'estado': 'segundo_fator'}).encode('utf-8'), extra={
                'Set-Cookie': f'{COOKIE_SEGUNDO_PASSO}={passo.bilhete}; {self.server.atributos_cookie()}; '
                              f'Max-Age={acesso.ENTRADA_MINUTOS * 60}'})
        except acesso.RegistroIlegivel:
            self._json(503, {'estado': 'indisponivel', 'erro': 'Registro de acesso indisponível. Avise a administração.'})
        except acesso.Bloqueado as exc:
            avisar_bloqueio_do_fator(self.server.root, exc)
            self._recusa_do_passo(429, {'estado': 'bloqueado', 'codigo': 'bloqueado', 'erro': str(exc)}, exc)
        except acesso.EntradaExpirada as exc:
            self._recusa_do_passo(401, {'estado': 'credenciais', 'codigo': 'entrada_expirada', 'erro': str(exc)}, exc)
        except acesso.FatorIndisponivel as exc:  # the key of the seeds is missing: not the person's mistake
            self._json(503, {'estado': 'indisponivel', 'codigo': 'fator_indisponivel', 'erro': str(exc)})
        except acesso.CodigoNecessario as exc:  # no code came: asked for, and nothing counted
            self._json(403, {'estado': 'proibido', 'codigo': 'fator_necessario', 'erro': str(exc)})
        except acesso.CodigoInvalido as exc:  # the second factor, in the second step or in a reset by e-mail
            self._recusa_do_passo(403, {'estado': 'proibido', 'codigo': 'codigo_invalido', 'erro': str(exc)}, exc)
        except acesso.CredenciaisInvalidas as exc:
            self._json(401, {'estado': 'credenciais', 'codigo': 'credenciais', 'erro': str(exc)})
        except acesso.AtivacaoInvalida as exc:
            self._json(400, {'estado': 'erro', 'codigo': 'ativacao_invalida', 'erro': str(exc)})
        except acesso.ConviteInvalido as exc:  # one answer for every link that creates nothing
            self._json(400, {'estado': 'erro', 'codigo': 'convite_invalido', 'erro': str(exc)})
        except acesso.LinkInvalido as exc:  # and one for every reset link that changes nothing
            self._json(400, {'estado': 'erro', 'codigo': 'link_invalido', 'erro': str(exc)})
        except acesso.TermosDesatualizados as exc:  # the invitation accepted with other terms than the ones in force
            self._json(exc.status, {'estado': 'erro', 'codigo': exc.codigo, 'erro': str(exc)})
        except acesso.SenhaInvalida as exc:  # the password chosen is out of size: the page says so under the field
            if operation == 'ativar':
                registro_acesso.registrar('ativacao_falha', 'falha', motivo='validacao', acesso_operacao='ativar')
            self._json(400, {'estado': 'erro', 'codigo': 'senha_invalida', 'erro': str(exc)})
        except (ValueError, OSError) as exc:
            if operation == 'ativar':  # a refused password (too short...) is not a bad link: audited as validation
                registro_acesso.registrar('ativacao_falha', 'falha', motivo='validacao', acesso_operacao='ativar')
            self._json(400, {'estado': 'erro', 'codigo': 'senha_invalida' if operation == 'ativar' else 'requisicao_invalida',
                             'erro': str(exc) if isinstance(exc, ValueError) else 'Falha ao ler arquivos do servidor.'})

    def _primeiro_admin(self, data):
        """'Criar administrador': local mode with accounts, loopback only, while no account exists."""
        if not self._cliente_local():
            self._json(403, {'erro': 'Origem ou sessão não autorizada. Recarregue a página.'})
            return
        try:
            acesso.limitar_ip(self._endereco_socket(), 'primeiro_admin')
            senha = data.get('senha')
            if not isinstance(senha, str) or not acesso.SENHA_MIN <= len(senha) <= acesso.SENHA_MAX:
                self._json(400, {'estado': 'erro', 'codigo': 'senha_invalida',
                                 'erro': f'A senha deve ter de {acesso.SENHA_MIN} a {acesso.SENHA_MAX} caracteres.'})
                return
            if data.get('confirmacao') != senha:
                self._json(400, {'estado': 'erro', 'codigo': 'senha_diferente', 'erro': 'As duas senhas não coincidem.'})
                return
            conta = acesso.criar_primeiro_admin(self.server.root, data.get('nome'), data.get('login'), senha)
            self._json(200, {'estado': 'criada', 'login': conta['login']})
        except acesso.PrimeiroAcessoEncerrado as exc:
            self._json(410, {'estado': 'encerrado', 'codigo': 'primeiro_acesso_encerrado', 'erro': str(exc)})
        except acesso.RegistroIlegivel:
            self._json(503, {'estado': 'indisponivel', 'erro': 'Registro de acesso indisponível.'})
        except acesso.Bloqueado as exc:
            self._json(429, {'estado': 'bloqueado', 'codigo': 'bloqueado', 'erro': str(exc)})
        except (ValueError, OSError) as exc:
            self._json(400, {'estado': 'erro', 'codigo': 'dados_invalidos',
                             'erro': str(exc) if isinstance(exc, ValueError) else 'Falha ao gravar a conta.'})
