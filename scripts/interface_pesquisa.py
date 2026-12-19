"""Optional loopback search UI. Uses existing snapshot/index validation and raw logs."""
# The docstring above is also the --help description. Routes live in the ``rotas_*`` modules
# (accounts and sessions, conversation, management, downloads, static files, notebook,
# findings, evidence boards, tables, story review); this file keeps the server, request
# reading, origin/CSRF checks, the dispatch and ``main``. Route modules never import this
# one: it also runs as ``__main__``.
from __future__ import annotations

import argparse
import contextlib
import errno
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import selectors
import signal
import sqlite3
import queue
import socket
import sys
import traceback
import threading
import time
from urllib.parse import parse_qs, urlsplit
import webbrowser

from comum import ROOT, conhecer_raiz, dentro, ler_json, pedido, sem_caminho, sha256
from cadastrar_documentos import EmCadastro, inventario, inventario_em_cadastro, preparar_pdfs
from ambiente import diagnostico
import fidelidade
import fontes_web
import revisao_humana
import apuracao
import autorizacao
import correio
import rotas_achados
import rotas_caderno
import rotas_conversa
import fonte_protegida
import rotas_dossie
import rotas_downloads
import rotas_equipe
import rotas_evidencia
import rotas_gestao
import rotas_lai
import rotas_primeiro_uso
import rotas_travas
import rotas_redacao
import rotas_tabelas
import rascunhos
import erros
import fila_extracao
from codex_apuracao import Conversas
import acesso
import proxies_confiaveis
import apagamento
import registro_acesso
import lixeira
import livro_ativacao
import segredos
import trava_cadastro
from indice_sqlite import ID_CASO, caminho_rodada, cobertura, ler_passagem, pesquisar, registro_da_consulta
# Names also imported from here by the launcher, the tests and older callers.
from rotas_caderno import CADERNO_OPERACOES, DILIGENCIAS_OPERACOES
from rotas_contas import (RotasContas, avisar_bloqueio_do_fator, OPERACOES_CONVIDADO, OPERACOES_CONVERSA,  # noqa: F401
                          OPERACOES_PUBLICAS, AMBIENTES, SEM_SESSAO, OPERACOES_COM_COTA, ATIVOS_CONVERSA,
                          COOKIE_PILOTO, CONTA_PROPRIA)
from rotas_conversa import RotasConversa, RESPONDIDO, CAMPOS_INTERNOS_CONVERSA, _sem_internos  # noqa: F401
import rotas_documentos
from rotas_documentos import MAX_UPLOAD, catalogo, estado_do_aviso, ocr_de_imagens, receber_documentos  # noqa: F401
from rotas_downloads import RotasDownloads
import rotas_estaticas
from rotas_estaticas import ASSETS, RotasEstaticas  # noqa: F401
from rotas_gestao import IA_OPERACOES, RotasGestao

# local: single operator without sign-in; local-contas: accounts over plain HTTP on 127.0.0.1
# (installed Windows desk); piloto: accounts behind an HTTPS reverse proxy.
MODOS = ('local', 'local-contas', 'piloto')
MAXIMO_SESSOES_ORIGINAIS = 5000
# After SIGTERM (docker stop sends SIGKILL 10 s later), Ctrl+C or "Encerrar Mesa": seconds for
# executions to stop and for operations holding the cadastro lock to finish.
PRAZO_ENCERRAMENTO = 8.0
PRAZO_FECHAR_FILA = 5.0  # server_close without encerrar(): the extraction queue's coordinator stops
# Connections answered at the same time (CONF-03): one thread each; past it, 503 at once (no thread).
# Long polls of the events hold one for up to 20 s: room for some tens of open pages.
MAXIMO_CONEXOES = int(os.environ.get('VLADO_MAXIMO_CONEXOES') or 96)
RESPOSTA_503 = (b'HTTP/1.1 503 Service Unavailable' + bytes([13, 10]) + b'Retry-After: 2' + bytes([13, 10])
                + b'Content-Length: 0' + bytes([13, 10]) + b'Connection: close' + bytes([13, 10]) * 2)
# A refused connection gets its 503 at once; then it is read for at most PRAZO_RECUSA seconds and
# TETO_BYTES_RECUSA bytes before closing (closing with unread bytes is a reset on Windows, and the
# client would not see the 503). Up to MAXIMO_RECUSAS are read at once; past it, closed after the 503.
PRAZO_RECUSA = 2.0
TETO_BYTES_RECUSA = 1 << 20
MAXIMO_RECUSAS = 128
# Seconds, in all, for a request line and its headers, a kept-alive connection waiting for the next
# request included: a client sending a byte at a time, or nothing, holds its thread this long at most.
PRAZO_CABECALHOS = 10.0
# A request body must keep coming (CONF-03): PRAZO_CORPO seconds, plus one more for each
# TAXA_MINIMA_CORPO bytes received (a minimum rate); a body sent a byte at a time no longer holds
# its thread, and a large upload has the time its size needs at that rate. 8 KiB/s is about
# 64 kbit/s: a reporter on weak 3G or EDGE still sends (32 KiB/s cut below about 256 kbit/s). A
# client that keeps that rate holds its slot as long as its size needs (50 MB: under 2 hours), and
# pays the bandwidth; MAXIMO_POR_IP keeps it from holding many.
PRAZO_CORPO = 10.0
TAXA_MINIMA_CORPO = 8 * 1024
# A refused streamed upload: what already arrived is read for at most this long after the answer,
# then the connection closes (the slot is not held for the rest of the body).
PRAZO_DRENO = 0.5
# Requests in course from one client address at a time, in pilot mode (CONF-03): past it, 429 at
# once, without reading the body, so one client cannot take all MAXIMO_CONEXOES. The address is the
# one the trusted proxies of SEG-05 give (VLADO_PROXIES_CONFIAVEIS): the TCP peer whenever it is not a
# trusted proxy, with or without X-Forwarded-For (a header the client writes never chooses its
# bucket; the old VLADO_CONFIAR_PROXY trusts anyone, so it does not count here). Behind a proxy not on
# the list every request counts for the proxy: list it (deploy/MONITORAMENTO.md). Half the connections
# by default: a newsroom behind one NAT shares an address. Only VLADO_MAXIMO_POR_IP=0 turns it off.
MAXIMO_POR_IP = int(os.environ.get('VLADO_MAXIMO_POR_IP') or max(1, MAXIMO_CONEXOES // 2))
MENSAGEM_POR_IP = 'Muitas requisições ao mesmo tempo deste endereço. Aguarde alguns segundos e tente de novo.'
# Case data answered by ``executar`` (frozen analyses, intake, search index).
CONSULTA_OPERACOES = ('analises', 'buscar', 'ler', 'cobertura', 'original', 'cadastrar', 'inventario', 'preparar-pdfs')
# Answered by the extraction queue in do_POST, outside cadastro_lock (executar still serves direct calls).
# Pure reads (Maestro, 27/11): they write nothing (testes/test_leituras_puras.py runs each one and compares the
# whole data folder) and share cadastro_lock (trava_cadastro.TravaDaMesa), waiting only for a write in course; a
# slow read of a large case no longer holds the Mesa of every newsroom. Any other operation keeps the lock alone.
LEITURAS_PURAS = frozenset({
    *rotas_evidencia.LEITURA, *rotas_tabelas.LEITURA, *rotas_lai.LEITURA, *rotas_dossie.LEITURA, *fontes_web.LEITURA, 'diligencias-listar',
    'entrevistas-listar', 'entrevistas-detalhe', 'entrevistas-lacunas', 'redacao-listar', 'redacao-pendencias', 'redacao-nova-versao-previa',
    'continuidade-resumo',  # this one is served in rotas_gestao, with the same shared lock
    # Tranca, A2: it answers only the recorded measure; a missing one is measured in the background, outside the lock
    # (fidelidade.rota). "Medir de novo" (achados-fidelidade-medir) is a write and keeps the lock alone, briefly.
    'achados-fidelidade'})
CADASTRO_NA_FILA = ('cadastrar', 'preparar-pdfs')
ROTAS_GET_COM_PARAMETROS = ('/api/catalogo', '/api/fila', '/api/cota')  # each one calls the gate where it is served
# Every POST operation behind a session; anything else is 404 before the body is parsed.
OPERACOES_API = (*rotas_conversa.OPERACOES, *apuracao.OPERACOES, *apuracao.OPERACOES_NOTAS, *CADERNO_OPERACOES,
                 *DILIGENCIAS_OPERACOES, *rotas_evidencia.OPERACOES, *rotas_tabelas.OPERACOES, *rotas_redacao.OPERACOES,
                 *rotas_lai.OPERACOES, *rotas_dossie.OPERACOES, *rascunhos.OPERACOES, *fontes_web.OPERACOES, *rotas_gestao.OPERACOES, 'sessao-sair',
                 *rotas_achados.OPERACOES, *CONSULTA_OPERACOES, *rotas_equipe.OPERACOES, *CONTA_PROPRIA,
                 *rotas_primeiro_uso.OPERACOES, *rotas_travas.OPERACOES,
                 rotas_downloads.INTEIRA)  # INTEIRA: a apuração inteira num ZIP (PROD-08)
registro_acesso.permitir_operacoes((*OPERACOES_API, *OPERACOES_PUBLICAS))  # SEG-02: o registro só aceita nomes que existem


FALHA_INTERNA = 'Falha ao processar a requisição no servidor.'
# A JSON file of the installation that does not parse (empty, cut, invalid bytes): the fixed sentence for a damaged file, with the reference. Its text
# ("Expecting value…", "'utf-8' codec can't decode byte 0xff…") is internal and never reaches the screen (B2 of the Coruja on 5e3c03a0). It keeps the
# prefix of FALHA_INTERNA, so the code is still `falha_interna` with the reference (erros.py) and the English is the one of an internal failure.
ARQUIVO_DANIFICADO = 'Um arquivo gravado nesta Mesa está danificado e não pôde ser lido; avise quem administra a Mesa'


class PrazoDoEnvio(TimeoutError):
    """The whole of a download sent in pieces ran past its total deadline (``_send_pedacos(prazo=...)``): a client that reads too slowly.
    A TimeoutError, so it is what a client that stops reading is: an interrupted download, never an internal failure."""


def falha_interna(operacao, exc) -> str:
    """The answer to a failure the route did not write for the person (an OSError, a KeyError, a TypeError, a
    sqlite3.Error): a fixed sentence with a reference, for every role. Its text can carry a path of the server (the
    Tranca's (ii), 04/12: «mandar à lixeira» with lixeira/registro.json held open answered the dono with the path);
    the server's log gets, with the same reference, the operation, the type and the errno's name, the strerror (the
    system's text or the project's explanation, without the path, which lives in ``filename``) and the place that raised
    (``arquivo.py:linha``: R1 of the Coruja on 7cc2bc68), and never the rest of the text. A ValueError keeps its own
    message: that is how the routes speak to the person."""
    ref = secrets.token_hex(4)
    while ref.isdigit():  # a text of digits reaches the screen as a number, without its leading zeros (erros.codigo_de)
        ref = secrets.token_hex(4)
    numero = getattr(exc, 'errno', None)
    nome = errno.errorcode.get(numero) if isinstance(numero, int) else None
    explicacao = getattr(exc, 'strerror', None)
    explicacao = f': {sem_caminho(explicacao)[:200]}' if isinstance(explicacao, str) and explicacao else ''
    print(f'Rota {operacao}: falha interna {type(exc).__name__}{f" ({nome})" if nome else ""}{explicacao}'
          f'{_onde(exc)} (ref. {ref}).', file=sys.stderr, flush=True)
    if isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError)):
        return f'{FALHA_INTERNA} {ARQUIVO_DANIFICADO} (ref. {ref}).'
    return f'{FALHA_INTERNA} Tente de novo; se continuar, avise quem administra a Mesa (ref. {ref}).'


_SCRIPTS = Path(__file__).resolve().parent


def _onde(exc) -> str:
    """" em arquivo.py:linha": the innermost frame of the project's scripts in the traceback (the place in the code that
    raised, or that called the library that did), with the library's own frame after it when it is the one that raised. Only
    file names and line numbers: no path, no value."""
    quadros = traceback.extract_tb(exc.__traceback__) if exc.__traceback__ else []
    if not quadros:
        return ''
    nosso = next((q for q in reversed(quadros) if Path(q.filename).resolve().parent == _SCRIPTS), None)
    partes = [f'{Path(q.filename).name}:{q.lineno}' for q in (nosso, quadros[-1]) if q is not None]
    return ' em ' + ' -> '.join(dict.fromkeys(partes))


def executar(root, operation, data, conta=None, originais_abertos=None, casos=None, restrito=False):
    """A resposta da operação, sem o nome recebido nem o nome do arquivo de documento de fonte protegida (``fonte_protegida``): em nenhum papel."""
    resposta = _executar(root, operation, data, conta, originais_abertos, casos, restrito)
    return fonte_protegida.ocultar(root, _caso_da_resposta(data, resposta), resposta)


def _inventario_com_divergencias(root, caso) -> dict:
    """O inventário da apuração e, se algum registro de origem está divergente ou ilegível, a marca para alguém conferir: ``origens_divergentes`` e, em cada
    documento, ``origem_divergente``. O documento desse registro (ou todos, se não se sabe qual) é tratado como protegido na apresentação enquanto isso.
    A apuração nova cujo primeiro lote ainda está na fila de leitura (sem manifesto) responde ``estado: em_cadastro``, sem documentos: 200, não falha."""
    try:
        resposta = inventario(root, caso)
    except EmCadastro as exc:  # nenhum documento cadastrado ainda: nenhum registro de origem a conferir
        return {**inventario_em_cadastro(root, caso, exc.pedido), 'origens_divergentes': [], 'origens_divergentes_sem_documento': False}
    d = fonte_protegida.divergencias(root, caso)
    resposta['origens_divergentes'] = d['registros']
    resposta['origens_divergentes_sem_documento'] = d['todos']
    for doc in resposta.get('documentos', []):
        doc['origem_divergente'] = d['todos'] or doc.get('id') in d['documentos']
    return resposta


# A stored original as a path cites it (cadastrar_documentos.publicar: .../originais/D001_<the name received, as a file name><suffix>):
# the id alone, where the queue's swap fails closed.
_NOME_GUARDADO = re.compile(r'(?<=/originais/)(D\d+)_[^/\s]+')


def _fila_sem_protegidos(root, resposta):
    """The queue state (``{'lote': ...}`` or ``{'lotes': [...]}``) with each batch through the protected-source swap of its own
    case (R1 of the Coruja on 7fc72eb9): a batch keeps the names files arrived with for 24 h, and an account that reaches the
    case, a guest included, would read the name of a document marked as a protected source and of its resends."""
    trocas = {}

    def se_le(caso):
        """Whether the swap can know the case's protected documents: its manifest reads, or there is none yet (the batch that
        creates the case has no document yet)."""
        try:
            if not dentro(root, f'casos/{caso}/manifesto.json').exists():
                return True
            import caderno
            caderno.contexto(root, caso)
            return True
        except (ValueError, OSError, KeyError, TypeError):
            return False

    def trocar(lote):
        # Fail closed (R1 of the Coruja on a9aba4c9): without a way to know whether a document is protected (case in the
        # trash, unreadable manifest) the batch goes without any name and without its receipt; a file of a batch not yet
        # published that repeats a protected document goes with its label.
        caso = lote.get('caso') if isinstance(lote, dict) else None
        if not isinstance(caso, str) or not caso:
            return lote
        if caso not in trocas:
            trocas[caso] = (fonte_protegida.Trocador(root, caso), se_le(caso))
        troca, legivel = trocas[caso]
        arquivos = lote.get('arquivos') if isinstance(lote.get('arquivos'), list) else []
        if not legivel:
            # The reason too (Leva 2, 18/12/2026): a publication that found the corpus changed and an original gone cites the
            # stored file (comum.conferir_arquivo), and here no swap knows which document is protected: every one by its id.
            motivo = lote.get('motivo')
            return {**lote, 'arquivos': [{**a, 'nome': None} if isinstance(a, dict) else a for a in arquivos], 'recibo': None,
                    **({'motivo': _NOME_GUARDADO.sub(r'\1', motivo)} if isinstance(motivo, str) else {})}
        arquivos = [{**a, 'nome': fonte_protegida.rotulo(a['repetido']['documento_id'])}
                    if isinstance(a, dict) and isinstance(a.get('repetido'), dict)
                    and a['repetido'].get('documento_id') in troca.protegidos else a for a in arquivos]
        return troca({**lote, 'arquivos': arquivos})
    if not isinstance(resposta, dict):
        return resposta
    resposta = dict(resposta)
    if isinstance(resposta.get('lote'), dict):
        resposta['lote'] = trocar(resposta['lote'])
    if isinstance(resposta.get('lotes'), list):
        resposta['lotes'] = [trocar(lote) for lote in resposta['lotes']]
    return resposta


def _caso_da_resposta(data, resposta):
    """A apuração de uma resposta: a do pedido ou, nas operações da conversa (que mandam só a conversa), a da própria conversa."""
    caso = data.get('caso') if isinstance(data, dict) else None
    if not caso and isinstance(resposta, dict) and isinstance(resposta.get('conversa'), dict):
        caso = resposta['conversa'].get('caso')
    return caso


def _busca_para_a_tela(run_dir, result):
    """A busca como a tela a recebe: sem a cobertura do corpus inteiro, que ela não usa (o caminho dela é a ação
    cobertura) e que numa rodada grande passa de 1 MB por busca. Vai como o registro da consulta a guarda, com a
    cobertura por referência ao manifesto do índice (indice_sqlite.registro_da_consulta); no índice de versão anterior,
    em que o registro a guarda inteira, vai sem ela. banco.py buscar e a Mesa continuam recebendo o retorno inteiro."""
    return {k: v for k, v in registro_da_consulta(run_dir, result).items() if k != 'cobertura'}


def _executar(root, operation, data, conta=None, originais_abertos=None, casos=None, restrito=False):
    """`conta` is the authenticated account ({'id', 'nome'}); None in local mode.

    `casos` is the account's reach (None only in the local mode, where the single operator reaches everything):
    the gate (`autorizacao.conferir`) already checked the case, and it is checked again here, so a failure of the
    gate still does not open a case. `restrito`: reader or guest, who keep only the draft of the question.
    """
    if casos is not None and data.get('caso') not in casos:
        raise ValueError('Apuração não liberada para esta conta.')
    if operation == 'analises':
        case = data.get('caso')
        if not isinstance(case, str) or not re.fullmatch(ID_CASO, case):
            raise ValueError('Selecione uma apuração válida.')
        selected = next((c for c in catalogo(root)['casos'] if c['id'] == case), None)
        if selected is None:
            raise ValueError('Apuração indisponível.')
        result = []
        for item in selected['rodadas']:
            run = caminho_rodada(root, case, item['id'])
            try:
                record = ler_json(dentro(run, 'registro.json'))
                if record['caso_id'] != case or record['rodada'] != item['id']:
                    raise ValueError('Identidade da análise divergente.')
                question = dentro(run, '00_pergunta_original.md')
                frozen = ler_json(dentro(run, 'snapshot.json'))
                expected = next(x['sha256'] for x in frozen if x['arquivo'] == '00_pergunta_original.md')
                if sha256(question) != expected:
                    raise ValueError('Pergunta preservada divergente.')
                result.append({**item, 'pergunta': question.read_text(encoding='utf-8'),
                    'data': record.get('criada_em_utc'), 'documentos': record.get('corpus_id')})
            except (ValueError, OSError, KeyError, StopIteration, TypeError) as exc:
                # The same rule as the routes' handler: only a ValueError's own text; the rest, a fixed sentence.
                result.append({**item, 'aviso': str(exc) if isinstance(exc, ValueError) else falha_interna(operation, exc)})
        return {'caso': case, 'analises': result}
    if operation.startswith(rotas_caderno.PREFIXOS):
        # Investigation notebook, notes, follow-ups and the human notebook (rotas_caderno).
        return rotas_caderno.executar(root, operation, data, conta)
    if operation in rotas_evidencia.OPERACOES:
        # Evidence boards: field whitelist and case checks live in rotas_evidencia; no model or network.
        return rotas_evidencia.executar(root, operation, data, conta, casos)
    if operation in rotas_tabelas.OPERACOES:
        # Investigation tables: cells point to evidence; same case checks as the boards; no model or network.
        return rotas_tabelas.executar(root, operation, data, conta, casos)
    if operation in rotas_redacao.OPERACOES:
        # Claim-by-claim review of the story text: human review only with the server's account; no model or network.
        return rotas_redacao.executar(root, operation, data, conta, casos)
    if operation in rotas_dossie.OPERACOES:
        # Verification dossier (the published story, ...): same case checks as the other boards; no model or network.
        return rotas_dossie.executar(root, operation, data, conta, casos)
    if operation in rotas_lai.OPERACOES:
        # LAI requests: the deadline engine and the request record; the Mesa calculates and warns, nothing is sent; no model or network.
        return rotas_lai.executar(root, operation, data, conta, casos)
    if operation in rascunhos.OPERACOES:
        # Unconfirmed drafts per account, case and screen; guests (casos is a list) keep only the question.
        return rascunhos.executar(root, operation, data, conta, casos, convidado=restrito)
    if operation == 'cadastrar':
        return receber_documentos(root, data, conta=conta)
    if operation == 'inventario':
        # The notice of secrecy: its current version and whether this account confirmed it in this case.
        return {**_inventario_com_divergencias(root, data.get('caso')), 'aviso_sigilo': estado_do_aviso(root, data.get('caso'), conta), 'ocr_imagens': ocr_de_imagens()}
    if operation in fontes_web.OPERACOES:
        # Network access only for cases created in the "documentos + web" mode, on the sites of their list (changed only by the owner).
        return fontes_web.rota(root, operation, data, conta=conta)
    if operation == 'preparar-pdfs':
        if not diagnostico()['extracao_pdf']['disponivel']:
            raise ValueError('O extrator de PDF não está disponível nesta instância. Encerre a Mesa e abra pelo iniciador atualizado.')
        return preparar_pdfs(root, data.get('caso'))
    case, run = data.get('caso'), data.get('rodada')
    lixeira.conferir_disponivel(root, case, rodada=run)
    if operation.startswith('achados-'):
        return rotas_achados.executar(root, operation, data, conta, case, run, originais_abertos)
    generation = data.get('geracao', 'v1')
    if not all(isinstance(value, str) for value in (case, run, generation)):
        raise ValueError('Selecione caso, rodada e geração.')
    if operation == 'cobertura':
        return cobertura(root, case, run, generation)
    if operation in ('ler', 'original'):
        reference = data.get('referencia')
        if not isinstance(reference, str) or not re.fullmatch(r'[a-f0-9]{64}', reference):
            raise ValueError('Referência de passagem inválida.')
        return ler_passagem(root, case, run, reference, geracao=generation)
    if operation == 'buscar':
        documents = data.get('documentos')
        if documents is not None and (not isinstance(documents, list)
                                     or not all(isinstance(x, str) for x in documents)):
            raise ValueError('Filtro de documentos inválido.')
        for key in ('limite', 'deslocamento', 'pagina'):
            value = data.get(key)
            if value is not None and type(value) is not int:
                raise ValueError('Página, limite e deslocamento devem ser números inteiros.')
        return _busca_para_a_tela(caminho_rodada(root, case, run),
                                  pesquisar(root, case, run, data.get('consulta'), modo=data.get('modo', 'comum'),
                                            documentos=documents, pagina=data.get('pagina'),
                                            limite=data.get('limite', 10), deslocamento=data.get('deslocamento', 0),
                                            geracao=generation))
    raise ValueError('Operação desconhecida.')


class _EmCurso:
    """POST requests being answered, for the orderly shutdown to wait for."""

    def __init__(self):
        self.total = 0
        self.mudou = threading.Condition()

    def entrar(self):
        with self.mudou:
            self.total += 1

    def sair(self):
        with self.mudou:
            self.total -= 1
            self.mudou.notify_all()

    def aguardar(self, prazo):
        with self.mudou:
            return self.mudou.wait_for(lambda: self.total == 0, timeout=prazo)


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    # A page load opens many parallel requests; the default backlog (5) refuses some on Windows.
    request_queue_size = 64
    allow_reuse_address = False

    def process_request(self, request, client_address):
        """A thread per connection, up to MAXIMO_CONEXOES (CONF-03); past it, a 503 from one thread."""
        if not self._vagas.acquire(blocking=False):
            self._recusar(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._vagas.release()
            raise

    def _recusar(self, request):
        """The 503 right here, without waiting: what the client already sent is read, the answer fits
        the empty send buffer of a new connection, and the end of the answer goes with it. Then the
        refusing thread reads what still comes, for a bounded time, and closes in order."""
        try:
            request.setblocking(False)
            try:
                request.recv(65536)
            except (BlockingIOError, InterruptedError):
                pass
            if request.send(RESPOSTA_503) != len(RESPOSTA_503):
                raise OSError('resposta 503 incompleta')
            request.shutdown(socket.SHUT_WR)
        except OSError:
            self.shutdown_request(request)
            return
        if not self._recusas_vagas.acquire(blocking=False):
            self.shutdown_request(request)  # too many being read already: the 503 went, close now
            return
        with self._recusas_trava:
            if self._recusadora is None:
                self._recusadora = threading.Thread(target=self._laco_de_recusas, daemon=True, name='vlado_503')
                self._recusadora.start()
        self._recusas.put((request, time.monotonic() + PRAZO_RECUSA))

    def _laco_de_recusas(self):
        """Read the refused connections all at once, each until the client closes it, PRAZO_RECUSA has
        passed or TETO_BYTES_RECUSA was read, then close it: a slow client holds back no other (B1)."""
        seletor = selectors.DefaultSelector()
        abertas = {}  # socket -> [deadline, bytes read]

        def fechar(request):
            try:
                seletor.unregister(request)
            except (KeyError, ValueError, OSError):
                pass
            abertas.pop(request, None)
            self.shutdown_request(request)
            self._recusas_vagas.release()
        while True:
            try:  # waits here only with nothing to read
                request, prazo = self._recusas.get(block=not abertas)
            except queue.Empty:
                pass
            else:
                abertas[request] = [prazo, 0]
                try:
                    seletor.register(request, selectors.EVENT_READ)
                except (OSError, ValueError):
                    fechar(request)
            agora = time.monotonic()
            for request in [r for r, (prazo, _) in abertas.items() if prazo <= agora]:
                fechar(request)
            if not abertas:
                continue
            espera = min(0.05, max(0.0, min(prazo for prazo, _ in abertas.values()) - agora))
            for chave, _ in seletor.select(espera):
                request = chave.fileobj
                try:
                    lido = request.recv(65536)
                except (BlockingIOError, InterruptedError):
                    continue
                except OSError:
                    lido = b''
                abertas[request][1] += len(lido)
                if not lido or abertas[request][1] > TETO_BYTES_RECUSA:
                    fechar(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._vagas.release()

    def server_bind(self):
        # SO_REUSEADDR permits multiple independent Windows servers on one port.
        # Each browser request could then hit a different backend version.
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, root=ROOT, modo='local', origem=None, extracao=None):
        if modo not in MODOS:
            raise ValueError('Modo inválido: use local, local-contas ou piloto.')
        if modo == 'piloto':
            partes = urlsplit(origem or '')
            if partes.scheme != 'https' or not partes.netloc or partes.path not in ('', '/') or partes.query:
                raise ValueError('No modo piloto informe --origem com o endereço público HTTPS, ex.: https://vlado.example.org')
        self.modo = modo
        self.origem_publica = (origem or '').rstrip('/')
        self.root = Path(root).resolve()
        conhecer_raiz(self.root)  # the data folder: taken out of every text that leaves the server (comum.sem_caminho)
        try:  # W10 rule 7 is for new accounts: who already used the Mesa gets the example only by asking (Maestro, 03/12)
            rotas_primeiro_uso.primeira_subida(self.root)
        except Exception:  # noqa: BLE001 - never stops the start; the next start tries again
            rotas_primeiro_uso.log.exception('Primeira subida do primeiro uso não registrada.')
        self.token = secrets.token_urlsafe(32)
        self.ambiente = diagnostico()
        self.cadastro_lock = trava_cadastro.TravaDaMesa()
        self.conversas = Conversas(self.root)
        # Originals opened per page session and frozen revision (memory only; a restart asks to reopen).
        self._originais = OrderedDict()
        self._originais_lock = threading.Lock()
        self.requisicoes = _EmCurso()
        self._vagas = threading.BoundedSemaphore(max(1, MAXIMO_CONEXOES))
        self._recusas = queue.Queue()
        self._recusas_vagas = threading.BoundedSemaphore(max(1, MAXIMO_RECUSAS))
        self._por_ip, self._por_ip_trava = {}, threading.Lock()  # requests in course per client address
        self._recusas_trava = threading.Lock()
        self._recusadora = None
        # Extraction and OCR of uploads (CONF-02): 'processos' runs them in separate processes
        # (main); 'local' in threads of this process (tests, the frozen Windows desk).
        self.fila = fila_extracao.Fila(self.root, modo=extracao or 'local')
        self.conversas.renderizar_pagina = self.fila.renderizar_pagina  # page images too (SEG-01)
        # The newsroom's own AI key only in the piloto mode (P3c; Viga, with Tranca's consent for this line).
        self.conversas.chave_da_redacao = modo == 'piloto'
        super().__init__(address, Handler)

    def serve_forever(self, poll_interval=0.5):
        # Batches left by a stop or a crash are finished once serving starts: after servir()'s
        # start-up cleanup of the cadastro lock, which the publication would otherwise hold.
        if fila_extracao.pendentes(self.root):
            self.fila.iniciar()
        super().serve_forever(poll_interval)

    def registrar_original(self, chave, evidencia_id):
        with self._originais_lock:
            self._originais.setdefault(chave, set()).add(evidencia_id)
            self._originais.move_to_end(chave)
            while len(self._originais) > MAXIMO_SESSOES_ORIGINAIS:
                self._originais.popitem(last=False)

    def originais_abertos(self, chave):
        with self._originais_lock:
            return frozenset(self._originais.get(chave, ()))

    def server_close(self):
        # After encerrar() the threads already had their time: do not wait again. Otherwise the
        # queue's coordinator gets a few seconds, so nothing writes in casos/.fila after the close.
        encerrado = getattr(self, '_encerrado', False)
        # The example's set-ups too (Sonda): told to stop between two steps, a few seconds to do it, then the close.
        rotas_primeiro_uso.parar_montagens(self.root)
        self.fila.encerrar(0 if encerrado else PRAZO_FECHAR_FILA)
        self.conversas.close(prazo=0 if encerrado else None)
        rotas_primeiro_uso.encerrar_montagens(self.root, 0 if encerrado else PRAZO_FECHAR_FILA)
        fidelidade.encerrar(self.root, 0 if encerrado else fidelidade.PRAZO_ENCERRAR_S)  # the measures asked by the screen
        super().server_close()

    def pedir_encerramento(self):
        """Ask ``serve_forever`` to return; safe inside a signal handler (main thread)."""
        if not getattr(self, '_encerramento_pedido', False):
            self._encerramento_pedido = True
            threading.Thread(target=self.shutdown, daemon=True).start()

    def encerrar(self, prazo=PRAZO_ENCERRAMENTO):
        """Orderly stop once ``serve_forever`` returned. True when no operation was cut short.

        No new connections; waiting operations give up the cadastro lock; executions are told
        to stop (``Conversas.close``); operations already holding the cadastro lock get the rest
        of ``prazo`` to finish. Whatever is still running after that is cut when the process
        exits: the system releases the lock and the next start cleans up (``trava_cadastro``).
        """
        limite = time.monotonic() + prazo
        self._encerrado = True
        rotas_primeiro_uso.parar_montagens(self.root)  # the example's set-ups stop at their next step
        trava_cadastro.encerrar(self.root)
        try:
            self.socket.close()
        except OSError:
            pass
        # Files being read go back to the queue (no attempt counted); a publication in course ends.
        self.fila.encerrar(prazo=max(0.0, limite - time.monotonic()))
        self.conversas.close(prazo=max(0.0, limite - time.monotonic()))
        fidelidade.encerrar(self.root, max(0.0, limite - time.monotonic()))  # the measures asked by the screen stop
        livre = trava_cadastro.aguardar_livre(self.root, max(0.0, limite - time.monotonic()))
        montagens = rotas_primeiro_uso.encerrar_montagens(self.root, max(0.0, limite - time.monotonic()))
        # Then the answers of the requests that were running (a finished cadastro reaches the browser).
        return self.requisicoes.aguardar(max(0.0, limite - time.monotonic())) and livre and montagens

    @property
    def origin(self):
        return self.origem_publica if self.modo == 'piloto' else f'http://127.0.0.1:{self.server_port}'

    @property
    def host_permitido(self):
        return urlsplit(self.origem_publica).netloc if self.modo == 'piloto' else f'127.0.0.1:{self.server_port}'

    @property
    def com_contas(self):
        return self.modo != 'local'

    def atributos_cookie(self):
        """HttpOnly + SameSite=Strict always; Secure only over HTTPS (a browser drops Secure cookies on HTTP)."""
        return 'HttpOnly; ' + ('Secure; ' if self.modo == 'piloto' else '') + 'SameSite=Strict; Path=/'


# SEG-02: operations that hand a file to the caller. Those that answer with an attachment are recorded in ``_send``;
# the three below answer JSON that the browser turns into a file.
EXPORTACOES_EM_JSON = ('achados-exportar', 'caderno-exportar', 'entrevistas-exportar')
DOWNLOADS = frozenset({*rotas_downloads.OPERACOES, *rotas_downloads.ORIGINAIS_PASSAGEM, 'codex-original',
                       *EXPORTACOES_EM_JSON})


class _LeituraComPrazo(socket.SocketIO):
    """The reading side of a connection. While ``prazo`` is set (request line and headers), each read
    waits only for what is left of it, so the deadline holds in all, however slowly the bytes come;
    when it passes with nothing received (a kept-alive connection gone idle), it reads as the end."""
    prazo = None
    espera = None  # the per-operation timeout of the handler, the most a read waits
    recebido = 0
    corpo_desde = None  # while the body is read: when it began (after the headers)
    corpo_lido = 0

    def readinto(self, b):
        if self.prazo is None:
            return super().readinto(b) if self.corpo_desde is None else self._ler_corpo(b)
        resta = self.prazo - time.monotonic()
        try:
            if resta <= 0:
                raise TimeoutError('prazo da linha do pedido e dos cabeçalhos esgotado')
            self._sock.settimeout(min(resta, self.espera) if self.espera else resta)
            lido = super().readinto(b)
        except TimeoutError:
            if self.recebido:
                raise
            return 0
        self.recebido += lido or 0
        return lido

    def _ler_corpo(self, b):
        """A body read: within PRAZO_CORPO plus the time its bytes so far need at TAXA_MINIMA_CORPO."""
        resta = self.corpo_desde + PRAZO_CORPO + self.corpo_lido / TAXA_MINIMA_CORPO - time.monotonic()
        if resta <= 0:
            raise TimeoutError('corpo do pedido chegando abaixo da taxa mínima')
        self._sock.settimeout(min(resta, self.espera) if self.espera else resta)
        try:
            lido = super().readinto(b)
        finally:
            self._sock.settimeout(self.espera)  # the answer keeps the per-operation timeout
        self.corpo_lido += lido or 0
        return lido


class Handler(RotasContas, RotasConversa, RotasGestao, RotasDownloads, RotasEstaticas, BaseHTTPRequestHandler):
    timeout = 60  # seconds per socket operation; long polls answer within 20 s

    def setup(self):
        super().setup()
        original, self._leitura = self.rfile, _LeituraComPrazo(self.connection, 'rb')
        self._leitura.espera = self.timeout
        self.rfile = io.BufferedReader(self._leitura)
        original.close()

    def handle_one_request(self):
        """Request line and headers within PRAZO_CABECALHOS in all (CONF-03); the body and the answer
        keep the per-operation timeout."""
        self._leitura.prazo, self._leitura.recebido = time.monotonic() + PRAZO_CABECALHOS, 0
        self._leitura.corpo_desde = None
        try:
            super().handle_one_request()
        finally:
            self._leitura.corpo_desde = None
            self._sem_prazo()
            self._sair_do_teto_por_ip()

    def parse_request(self):
        try:
            aceito = super().parse_request()  # reads the headers
        finally:
            self._sem_prazo()
            self._leitura.corpo_desde, self._leitura.corpo_lido = time.monotonic(), 0  # the body's minimum rate
        return aceito and self._dentro_do_teto_por_ip()

    def _dentro_do_teto_por_ip(self):
        """Count this request for its client address (pilot mode), or answer 429 past MAXIMO_POR_IP."""
        self._ip_contado = None
        if self.server.modo != 'piloto' or MAXIMO_POR_IP <= 0:
            return True
        par, redes = self.client_address[0], proxies_confiaveis.do_ambiente()
        ip = (proxies_confiaveis.ip_do_cliente(par, ','.join(self.headers.get_all('X-Forwarded-For') or []), redes)
              if redes else par)
        with self.server._por_ip_trava:
            em_curso = self.server._por_ip.get(ip, 0)
            if em_curso < MAXIMO_POR_IP:
                self.server._por_ip[ip], self._ip_contado = em_curso + 1, ip
                return True
        self._auditar_pedido_recusado(ip)
        self.close_connection = True
        self._descartar_corpo_pequeno()
        self._send(429, json.dumps({'erro': MENSAGEM_POR_IP}, ensure_ascii=False).encode('utf-8'),
                   extra={'Retry-After': '2'})
        return False

    def _auditar_pedido_recusado(self, ip):
        """SEG-02: the 429 goes to the audit log as ONE line per address and minute with the count (anonymous class: an
        address that floods never costs the log its sign-in or administration events). Never raises."""
        registro_acesso.iniciar_requisicao(raiz=self.server.root)  # the audit folder follows the data root
        try:
            registro_acesso.registrar_limite_ip('pedido_recusado', ip, acesso._rede(ip))
        finally:
            registro_acesso.encerrar_requisicao()

    def _sair_do_teto_por_ip(self):
        ip = self.__dict__.pop('_ip_contado', None)
        if ip is not None:
            with self.server._por_ip_trava:
                restam = self.server._por_ip.get(ip, 1) - 1
                if restam > 0:
                    self.server._por_ip[ip] = restam
                else:
                    self.server._por_ip.pop(ip, None)

    def finish(self):
        """An upload refused before its files were read: the answer is sent, the end of it goes (SHUT_WR),
        and what already arrived is dropped for at most PRAZO_DRENO, then the connection closes: closing
        with unread bytes is a reset on Windows that could destroy the answer, but the slot is not held
        for the rest of the body."""
        fluxo = self.__dict__.get('_fluxo')
        if fluxo is not None and fluxo.restante > 0:
            fim = time.monotonic() + PRAZO_DRENO
            self._leitura.corpo_desde = None
            try:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                lidos = 0
                while lidos < rotas_documentos.LIMITE_DRENO and (resta := fim - time.monotonic()) > 0:
                    self.connection.settimeout(resta)
                    lido = self.connection.recv(65536)
                    if not lido:
                        break
                    lidos += len(lido)
            except OSError:
                pass
        super().finish()

    def _sem_prazo(self):
        if self._leitura.prazo is not None:
            self._leitura.prazo = None
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass

    def send_response(self, code, message=None):
        # SEG-06: like the base class, but without the `Server` header (it carried "BaseHTTP/0.6 Python/3.x"). Error
        # pages from send_error go through here too, so no answer names the software or its version.
        self.log_request(code)
        self.send_response_only(code, message)
        self.send_header('Date', self.date_time_string())

    def _send(self, status, content, content_type='application/json; charset=utf-8', extra=None, cache='no-store'):
        baixando = self._cabecalhos(status, len(content), content_type, extra, cache)
        try:
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Reloading/closing a tab may abandon an in-flight poll. Do not try
            # to send a second error response over the already closed socket.
            self.close_connection = True
            if baixando:
                self._auditar_download('interrompido', len(content))
            return
        if baixando:
            self._auditar_download('ok', len(content))

    def _send_pedacos(self, status, pedacos, tamanho, content_type, extra=None, cache='no-store', prazo=None):
        """A file sent in pieces (the dossier's package, up to 512 MB, read and checked by dossies.pedacos while it goes; format
        agreed with the Prumo, 04/12/2026): never the whole file in memory. Content-Length is ``tamanho``, and never more is
        written. Once the headers are out no other answer can be given: a piece that fails (the file changed or left, ValueError
        or OSError of the iterable), or a file longer or shorter than announced, closes the connection, so the browser sees an
        incomplete download, and goes to the log and to the audit as 'falha'. The iterable is closed at the end, whatever happens.

        ``prazo``: seconds for the whole body (rotas_downloads.prazo_do_envio). The socket's timeout bounds each write (60 s in
        production), never the whole: a client that reads a little every minute held the thread, and the export's slot, for hours (8 h
        and a half for 512 MB at 17 KB/s; note of the Coruja on 06dbb272). With ``prazo``, each write gets the smaller of the socket's
        timeout and the time left, and past the deadline the download ends as interrupted (PrazoDoEnvio, a TimeoutError): the
        connection closes, the audit says 'interrompido', no line of internal failure, and the caller's ``with`` lets go of what it
        held."""
        baixando = self._cabecalhos(status, tamanho, content_type, extra, cache)
        enviados = 0
        limite = None if prazo is None else time.monotonic() + prazo
        normal = self.connection.gettimeout() if limite is not None else None
        try:
            self.end_headers()
            for pedaco in pedacos:
                if enviados + len(pedaco) > tamanho:
                    raise ValueError('O arquivo passou do tamanho anunciado.')
                if limite is not None:
                    resta = limite - time.monotonic()
                    if resta <= 0:
                        raise PrazoDoEnvio(f'O envio passou do prazo total de {prazo:.0f} s.')
                    self.connection.settimeout(resta if normal is None else min(normal, resta))
                self.wfile.write(pedaco)
                enviados += len(pedaco)
            if enviados != tamanho:
                raise ValueError('O arquivo terminou antes do tamanho anunciado.')
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            # The client left, or stopped reading until the socket's timeout ran out (TimeoutError is an OSError: it went to the 'falha' below,
            # with a line of internal failure, like a tampered package; note of the Coruja on 6a22fc53), or read too slowly for the total
            # deadline (PrazoDoEnvio). The iterable reads a local file and never times out.
            self.close_connection = True
            if baixando:
                self._auditar_download('interrompido', enviados)
            return
        except (ValueError, OSError) as exc:
            self.close_connection = True
            falha_interna(registro_acesso.valor_do_contexto('operacao') or 'download', exc)  # the line in the log, with a reference
            if baixando:
                self._auditar_download('falha', enviados)
            return
        finally:
            fechar = getattr(pedacos, 'close', None)
            if fechar is not None:
                fechar()
            if limite is not None and not self.close_connection:
                with contextlib.suppress(OSError):
                    self.connection.settimeout(normal)  # the connection goes on (keep-alive): the socket's own timeout again
        if baixando:
            self._auditar_download('ok', enviados)

    def _cabecalhos(self, status, tamanho, content_type, extra, cache) -> bool:
        """The status line and the headers of every answer, short of end_headers; True when it is a download (an attachment)."""
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(tamanho))
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; worker-src 'self'; manifest-src 'self'; frame-src 'self' blob:; img-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Referrer-Policy', 'no-referrer')
        if self.server.modo == 'piloto':
            # One year, subdomains included; no `preload` (hard to undo: see deploy/MONITORAMENTO.md).
            self.send_header('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        for key, value in (extra or {}).items():
            for cada in (value if isinstance(value, (list, tuple)) else (value,)):  # more than one Set-Cookie
                self.send_header(key, cada)
        return status == 200 and str((extra or {}).get('Content-Disposition', '')).startswith('attachment')

    def _auditar_download(self, resultado, tamanho=None):
        """SEG-02: who downloaded what kind of file, when and from where; never the name, the case or the content."""
        if getattr(self, '_download_registrado', False):
            return
        self._download_registrado = True
        operacao = registro_acesso.valor_do_contexto('operacao') or ''
        registro_acesso.registrar('download', resultado, registro_acesso.valor_do_contexto('conta'),
                                  tipo='original' if operacao.endswith('original') else 'exportacao', bytes=tamanho)

    def _json(self, status, value, exc=None):
        if status >= 400 and isinstance(value, dict) and 'erro' in value and 'codigo' not in value:
            codigo, parametros = erros.codigo_de(str(value['erro']), exc)
            value = {**value, 'codigo': codigo, **({'parametros': parametros} if parametros else {})}
        self._send(status, json.dumps(value, ensure_ascii=False).encode('utf-8'))

    def _chave_originais(self, principal, data):
        """Per page session (never the raw token) and per frozen revision."""
        sessao = hashlib.sha256(principal['csrf'].encode('ascii')).hexdigest()[:24]
        return (sessao, *(v if isinstance(v, str) else None for v in (data.get('caso'), data.get('rodada'), data.get('revisao'))))

    def _allowed(self, descartar=False):
        if urlsplit(self.path).path == '/saude':
            return True  # container healthcheck reaches the server by its internal address
        if self.headers.get('Host') != self.server.host_permitido:
            if descartar:  # POST refused before its body was read: drop a small one, answer and close
                self.close_connection = True
                self._descartar_corpo_pequeno()
            self._json(403, {'erro': 'Endereço não autorizado.'})
            return False
        return True

    def _descartar_corpo_pequeno(self, limite=32768):
        """Discard (never parse) a small anonymous body before answering and closing.

        On Windows, closing a socket with unread bytes sends a TCP reset that can destroy the
        response before the client reads it. Larger or invalid lengths are still never read.
        """
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return
        if 0 < length <= limite:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def do_GET(self):
        registro_acesso.iniciar_requisicao(self._ip, raiz=self.server.root)
        try:
            self._atender_get()
        finally:
            registro_acesso.encerrar_requisicao()

    def _atender_get(self):
        self.__dict__.pop('_principal_requisicao', None)  # one account lookup per request, even with keep-alive
        if not self._allowed():
            return
        path = urlsplit(self.path).path
        if path == '/saude':
            self._json(200, {'ok': True})
            return
        if 'GET:' + path in autorizacao.MATRIZ and path not in ROTAS_GET_COM_PARAMETROS and self._principal() is not None:
            # The page, the session and the server's capabilities pass through the gate too: a suspended
            # newsroom gets none of them (the three listings below ask the gate themselves, with their parameters).
            try:
                autorizacao.conferir(self.server.root, self.server.modo, self._principal(), 'GET:' + path, {})
            except autorizacao.Recusa as recusa:
                destino = autorizacao.pagina_da_pendencia(recusa) if path == '/' else None
                if destino:  # not a denial: the account has something to finish first, and goes to where it is done
                    self._send(303, b'', 'text/plain; charset=utf-8', {'Location': destino})
                else:
                    self._recusado(recusa, self._principal(), pagina=path == '/')
                return
        if path == '/api/sessao':
            self._sessao_atual()
            return
        if self.server.modo == 'local-contas':
            if path == '/api/primeiro-acesso':
                self._json(200, {'disponivel': self._primeiro_acesso()})
                return
            primeiro = path in ('/', '/entrar', '/primeiro-acesso') and self._primeiro_acesso()
            if path == '/primeiro-acesso' and primeiro:
                self._pagina_de_entrada()
                return
            if path == '/primeiro-acesso' or (primeiro and path in ('/', '/entrar')):
                self._send(303, b'', 'text/plain; charset=utf-8',
                           {'Location': '/primeiro-acesso' if primeiro else '/entrar'})
                return
        if self.server.com_contas:
            if path.startswith('/convite/'):
                self._convite_antigo()
                return
            if path == '/api/entrada':
                # Public, before any session: what the sign-in page may offer. Nothing of any account.
                self._json(200, {'esqueci_senha': self._esqueci_ligado()})
                return
            if (path == '/entrar' or path in autorizacao.PAGINA_DA_PENDENCIA.values()
                    or re.fullmatch(r'/ativar(/[A-Za-z0-9_-]{1,100})?|/(aceitar|redefinir|confirmar-email)/[A-Za-z0-9_-]{1,100}', path)):
                # Static page without case data; the token stays in the path, read by entrar.js. Like every answer,
                # it goes with `Cache-Control: no-store` and `Referrer-Policy: no-referrer` (`_send`). The page that
                # resolves a pending item of the account is of the same family: it reads the session by itself.
                self._pagina_de_entrada()
                return
            if path in ('/', '/api/catalogo', '/api/integracao', '/api/fila', '/api/cota') and self._principal() is None:
                self._sem_principal(api=path != '/')
                return
        if path == '/api/integracao':
            self._json(200, {'codex': True, 'protocolo_interface': 1, 'gerenciamento': True,
                             'apresentacao_editorial': True, 'preparacao_pdfs': True,
                             'revisao_humana': True, 'continuar_observacoes': True, 'continuar_documentos': True, 'caderno_humano': True, 'diligencias': True, 'quadros_evidencia': True,
                             'tabelas_apuracao': True, 'continuidade_resumo': True, 'conferencia_redacao': True, 'entrevistas': True,
                             'fontes_web': True,
                             # CONF-03 and UX-05: the batch streamed as application/vnd.vlado.lote, and GET
                             # /api/fila by case for whoever sees the case; a page reads these before using them.
                             'envio_fluxo': True, 'fila_por_caso': True,
                             'extracao_pdf': self.server.ambiente['extracao_pdf'],
                             # The version of the notice of secrecy, before the first batch, in both modes (the local one has no /api/sessao): only the
                             # number, nothing of any account (who confirmed it comes with `inventario`).
                             'aviso_sigilo': {'versao': rotas_documentos.VERSAO_AVISO}})
            return
        if path == '/api/fila':
            self._estado_da_fila()
            return
        if path == '/api/cota':
            self._cota()
            return
        if path == '/api/catalogo':
            principal = self._principal()
            try:
                autorizacao.conferir(self.server.root, self.server.modo, principal, 'GET:/api/catalogo', {})
                visivel = autorizacao.filtrar(self.server.root, self.server.modo, principal, 'GET:/api/catalogo',
                                              catalogo(self.server.root))
                # Item 8 (B1 da Coruja): a pílula do exemplo, só no exemplo da própria conta (modo local: a conta 'local').
                self._json(200, rotas_documentos.marcar_exemplo(
                    self.server.root, visivel, principal.get('conta') if self.server.com_contas else 'local',
                    self.server.com_contas))
            except autorizacao.Recusa as recusa:
                self._recusado(recusa, principal)
            except (ValueError, OSError, KeyError) as exc:
                self._json(400, {'erro': str(exc) if isinstance(exc, ValueError) else falha_interna('GET:/api/catalogo', exc)},
                           exc)
            return
        self._estatico(path)

    def do_POST(self):
        # Counted for the orderly shutdown, which waits for these answers; the events long poll
        # (up to 20 s, nothing to lose) is not.
        contar = urlsplit(self.path).path != '/api/codex-eventos'
        if contar:
            self.server.requisicoes.entrar()
        registro_acesso.iniciar_requisicao(self._ip, raiz=self.server.root)
        try:
            self._atender_post()
        finally:
            registro_acesso.encerrar_requisicao()
            if contar:
                self.server.requisicoes.sair()

    def _atender_post(self):
        self.__dict__.pop('_principal_requisicao', None)
        self.__dict__.pop('_download_registrado', None)
        self.__dict__.pop('_fluxo', None)
        if self.server.com_contas:
            # Never read (up to 72 MB of) a body for anonymous or foreign-host requests.
            if not self._allowed(descartar=True):
                return
            if urlsplit(self.path).path.removeprefix('/api/') in OPERACOES_PUBLICAS:
                self._publico(urlsplit(self.path).path.removeprefix('/api/'))
                return
            if self._principal() is None:
                self.close_connection = True
                self._descartar_corpo_pequeno()
                self._sem_principal(api=True)
                return
        # Consume bounded bodies even for rejected requests, avoiding TCP resets on Windows.
        try:
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError as exc:
                raise ValueError('Requisição vazia ou muito grande.') from exc
            operation = urlsplit(self.path).path.removeprefix('/api/')
            principal = self._principal()
            # A batch streamed to disk (CONF-03): the manifest line now, the files' bytes by the route.
            em_fluxo = operation in rotas_documentos.EM_FLUXO and self.headers.get_content_type() == rotas_documentos.TIPO_LOTE
            # Guests only call small JSON operations: never read a large body before the role check.
            maximum = (32768 if principal is not None and (autorizacao.restrito(principal) or not autorizacao.corpo_grande(
                           self.server.modo, principal, operation))
                       else MAX_UPLOAD + rotas_documentos.LIMITE_MANIFESTO if em_fluxo
                       else 72 * 1024 * 1024 if operation in ('cadastrar', 'codex-documentos-cadastrar')
                       else 2 * 1024 * 1024 if operation in (*apuracao.OPERACOES, *apuracao.OPERACOES_NOTAS,
                                                             *rotas_tabelas.SALVAR, *rascunhos.SALVAR)
                       else rotas_redacao.LIMITE_CORPO_TEXTO if operation in (*rotas_redacao.TEXTO, *rotas_dossie.TEXTO)
                       else 128 * 1024 if operation in ('caderno-salvar', 'diligencias-criar', 'diligencias-atualizar', 'diligencias-responder',
                                                     *rotas_evidencia.SALVAR, *rotas_evidencia.SUGESTOES,
                                                     *rotas_redacao.SALVAR, *rotas_lai.SALVAR) else 32768)
            if not 0 < length <= maximum:
                raise ValueError('Requisição vazia ou muito grande.')
            if em_fluxo:
                self.close_connection = True  # one upload per connection: what is left is never read as a request
                self._fluxo = rotas_documentos.Fluxo(self.rfile, length)
                body = rotas_documentos.ler_manifesto(self.rfile, length)
                self._fluxo.restante -= len(body)
            else:
                body = self.rfile.read(length)
        except ValueError as exc:
            self._json(400, {'erro': str(exc)})
            return
        if not self._allowed():
            return
        principal = self._principal()
        if principal is None:
            self._sem_principal(api=True)
            return
        # The newsroom goes in every audit line of this request (its id only; none in the local mode).
        registro_acesso.definir(conta=principal.get('conta'), organizacao=(principal.get('organizacao') or {}).get('id'))
        # Pilot mode requires an explicit Origin; local mode keeps accepting same-origin requests without it.
        origem = self.headers.get('Origin', None if self.server.com_contas else self.server.origin)
        if (origem != self.server.origin
                or not secrets.compare_digest(self.headers.get('X-Session-Token', '').encode('utf-8'), principal['csrf'].encode('ascii'))
                or self.headers.get_content_type() != (rotas_documentos.TIPO_LOTE if em_fluxo else 'application/json')):
            self._json(403, {'erro': 'Origem ou sessão não autorizada. Recarregue a página.'})
            return
        operation = urlsplit(self.path).path.removeprefix('/api/')
        # Operation names keep the historical "codex-" prefix; inference now goes through the API adapter.
        if operation not in OPERACOES_API:
            self._json(404, {'erro': 'Operação não encontrada.'})
            return
        caso_novo = None  # a case whose ownership this request registered, undone if the creation is refused
        corpo_lido = False  # past the request's own JSON: a decoding error after it comes from a file of the installation
        caso_do_pedido = None  # the case the gate resolved (of the conversation, of the batch): its swap goes over the error answer
        try:
            data = json.loads(body)
            corpo_lido = True
            if not isinstance(data, dict):
                raise ValueError('Requisição deve ser um objeto JSON.')
            registro_acesso.definir(operacao=operation)
            registro_acesso.referenciar_caso(data.get('caso'))  # só uma referência com chave: o nome do caso não vai ao registro
            # The gate: role, newsroom and participation, in one place (scripts/autorizacao.py), before any route.
            try:
                concedido = autorizacao.conferir(self.server.root, self.server.modo, principal, operation, data,
                                                 conversas=self.server.conversas)  # a conversa carregada: da memória dele
            except autorizacao.Recusa as recusa:
                self._recusado(recusa, principal)
                return
            # `dono`: the account, when it only reaches its own conversations. `casos_liberados`: its reach,
            # re-read on each request (None only in the local mode).
            data, dono, casos_liberados = concedido.dados, concedido.dono, principal['casos']
            caso_do_pedido = concedido.caso or data.get('caso')  # the local mode resolves nothing: the case the request names
            if concedido.novo:
                data = autorizacao.registrar_novo(self.server.root, principal, data)
                caso_novo = data['caso']
            if operation == 'sessao-sair':
                self._sair()
                return
            consulta_contada = False
            # A retry of what a restart of the Mesa interrupted is not the guest's doing: the first two of each round do
            # not spend a question of the day; from the third on, each one does, since each pays its stage again (the
            # Maestro's decisions on the Sonda's QA and on R1 of the Tranca, 18/12/2026; RETOMADAS_SEM_COTA).
            if operation in OPERACOES_COM_COTA and dono is not None and not (
                    operation == 'codex-retomar'
                    and self.server.conversas.retomada_sem_cota(data.get('conversa'), dono, casos_liberados)):
                acesso.registrar_consulta(self.server.root, dono)
                consulta_contada = True
            if operation in rotas_downloads.OPERACOES:
                self._baixar(operation, data, principal)
                return
            elif operation == fontes_web.CAPTURAR:
                # The fetch runs outside the cadastro lock; checking and publishing take it.
                result = fontes_web.rota(self.server.root, operation, data, trava=self.server.cadastro_lock)
            elif operation in CADASTRO_NA_FILA:
                # Through the extraction queue: no lock is held while files are read (CONF-02).
                result = self._cadastro_na_fila(operation, data, principal)
            elif operation in rotas_gestao.OPERACOES:
                result = self._gestao(operation, data, principal, concedido)
            elif operation in rotas_travas.OPERACOES:  # item 13, T5 (Viga, with the Maestro's consent)
                result = rotas_travas.executar(self.server.root, principal, operation, data)
            elif operation in rotas_primeiro_uso.OPERACOES:  # item 8 (Viga, with the Maestro's consent)
                result = rotas_primeiro_uso.executar(self.server.root, self.server.modo, principal, operation, data,
                                                     com_contas=self.server.com_contas, gerenciador=self.server.conversas)
            elif operation in rotas_equipe.OPERACOES or operation in CONTA_PROPRIA:
                result = self._equipe(operation, data, principal)
                if result is rotas_conversa.RESPONDIDO:  # a file already sent (`conta-exportar`)
                    return
            elif operation in rotas_conversa.OPERACOES:
                result = self._conversa(operation, data, dono, casos_liberados, consulta_contada,
                                        conta=principal['conta'], ve_gasto_da_redacao=autorizacao.gasto_da_redacao(
                                            self.server.root, self.server.modo, principal))
                if result is RESPONDIDO:
                    return
            else:
                conta = ({'id': principal['conta'], 'nome': principal['nome']}
                         if self.server.com_contas else None)
                abertos = (self.server.originais_abertos(self._chave_originais(principal, data))
                           if operation == 'achados-revisao-salvar' else None)
                if operation in LEITURAS_PURAS:
                    # Pure reads share the lock and wait only for a write in course (TravaDaMesa); each is one
                    # request for the integrity checks (comum.pedido).
                    with self.server.cadastro_lock.leitura(), pedido():
                        result = executar(self.server.root, operation, data, conta, abertos,
                                          casos=principal['casos'], restrito=concedido.restrito)
                elif operation in rotas_dossie.GERAR:
                    # The dossier's generation takes each lock only for its own step: plan under the shared one, prepare the PDF and the
                    # package (up to 512 MB) under none, record under the exclusive one; planned again if the case changed meanwhile.
                    result = rotas_dossie.gerar(self.server.root, operation, data, conta, principal['casos'], self.server.cadastro_lock)
                else:
                    with self.server.cadastro_lock:
                        result = executar(self.server.root, operation, data, conta, abertos, casos=principal['casos'],
                                          restrito=concedido.restrito)
                        if operation in rotas_downloads.ORIGINAIS_PASSAGEM:
                            # Read where it was validated; the slow part (sending) runs after the lock.
                            conteudo = self._ler_original(operation, data, result)
            if operation in rotas_downloads.ORIGINAIS_PASSAGEM:
                self._enviar_original(operation, data, conteudo, principal)
            else:
                result = autorizacao.filtrar(self.server.root, self.server.modo, principal, operation, result)
                result = fonte_protegida.ocultar(self.server.root, _caso_da_resposta(data, result), result)
                estado = 400 if result.get('estado') == 'erro_consulta' else 200
                if operation in EXPORTACOES_EM_JSON and estado == 200:
                    self._auditar_download('ok')  # recorded before answering: the answer is the delivery
                self._json(estado, result)
        except revisao_humana.OriginalNaoConferido as exc:
            self._erro_sem_protegidos(400, {'estado': 'erro', 'codigo': 'conferencia_sem_original', 'erro': str(exc),
                                            'faltam': exc.faltam}, caso_do_pedido, operation, exc)
        except apuracao.ConflitoNota as exc:
            self._erro_sem_protegidos(409, {'estado': 'erro', 'codigo': 'conflito', 'erro': str(exc), 'atual': exc.atual},
                                      caso_do_pedido, operation, exc)
        except rascunhos.ConflitoRascunho as exc:
            self._erro_sem_protegidos(409, {'estado': 'erro', 'codigo': 'rascunho_conflito', 'erro': str(exc), 'atual': exc.atual},
                                      caso_do_pedido, operation, exc)
        except acesso.Bloqueado as exc:  # too many wrong passwords, or wrong codes, on a sensitive operation
            avisar_bloqueio_do_fator(self.server.root, exc)
            self._json(429, {'estado': 'bloqueado', 'codigo': 'bloqueado', 'erro': str(exc)})
        except acesso.Recusada as exc:  # a refusal with its own status and code (password asked again, last dono)
            self._json(exc.status, {'estado': {403: 'proibido', 503: 'indisponivel'}.get(exc.status, 'erro'), 'codigo': exc.codigo,
                                    'erro': str(exc)})
        except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
            if operation in DOWNLOADS:
                self._auditar_download('falha')
            if caso_novo:
                autorizacao.desfazer_novo(self.server.root, caso_novo)
            # A ValueError is the route's message to the person; anything else may carry a path of the server: a
            # fixed sentence with a reference, for every role (falha_interna; the Tranca's (ii)).
            # A JSONDecodeError or UnicodeDecodeError is a ValueError, but past the request's body it is a stored file that does not parse:
            # the fixed sentence of a damaged file (B2 of the Coruja on 5e3c03a0). An AttributeError is a stored JSON of the wrong shape
            # (manifesto.json or recibo.json with "[]"), which before fell out of this handler: an internal failure, like KeyError and TypeError.
            de_arquivo = corpo_lido and isinstance(exc, (json.JSONDecodeError, UnicodeDecodeError))
            mensagem = str(exc) if isinstance(exc, ValueError) and not de_arquivo else falha_interna(operation, exc)
            # The damaged conversations of the case the person is deleting from, by id, for the screen to say which to open
            # (apagamento.ConversaIlegivel; only the dono reaches those routes). Ids only: no path, nor how each was told.
            quais = exc.conversas if isinstance(exc, apagamento.ConversaIlegivel) else None
            self._erro_sem_protegidos(400, {'estado': 'erro', 'erro': mensagem, **({'conversas': quais} if quais else {})},
                                      caso_do_pedido, operation, exc)

    def _erro_sem_protegidos(self, status, corpo, caso, operation, exc):
        """An error answer through the protected-source swap of the request's case, as every reading's answer (P56). The
        Tranca's observation, proven by the Sonda (Leva 2, 18/12/2026): an error went out as the route wrote it, and with the
        original of a protected document gone from the disk, preparar-pdfs (dono and repórter) and the inventory (leitor and
        editor) answered «Arquivo ausente: casos/.../originais/D002_<stored name>.pdf». The swap puts the id where the stored
        name was, and the label where the received one was. If the swap itself fails, the fixed sentence goes, which cites
        no name; the server's log gets why, with its reference."""
        try:
            corpo = fonte_protegida.ocultar(self.server.root, caso, corpo)
        except Exception as falha:  # noqa: BLE001 - never raise inside an error handler
            corpo = {'estado': 'erro', 'erro': falha_interna(operation, falha)}
        self._json(status, corpo, exc)

    def _recusado(self, recusa, principal, pagina=False):
        """Answer a refusal of the gate. The real reason goes to the audit log only (`acesso_negado`, with
        `motivo`), never to the browser."""
        registro_acesso.registrar('acesso_negado', 'negado', (principal or {}).get('conta'), codigo=recusa.codigo,
                                  motivo=recusa.motivo,
                                  organizacao=((principal or {}).get('organizacao') or {}).get('id'))
        if pagina:
            self._pagina_recusada(recusa)
        else:
            self._json(recusa.status, recusa.corpo)

    def _cadastro_na_fila(self, operation, data, principal):
        """Upload or PDF preparation through `server.fila`: the receipt, or the queue state if asynchronous."""
        if operation == 'cadastrar':
            return receber_documentos(self.server.root, data, fila=self.server.fila, fluxo=self.__dict__.get('_fluxo'),
                                      conta=principal['conta'])
        if not diagnostico()['extracao_pdf']['disponivel']:
            raise ValueError('O extrator de PDF não está disponível nesta instância. Encerre a Mesa e abra pelo iniciador atualizado.')
        if type(data.get('assincrono', False)) is not bool:
            raise ValueError('Indicação de envio assíncrono inválida.')
        lote = self.server.fila.preparar_pdfs(data.get('caso'))
        if data.get('assincrono'):
            return {'estado': 'enfileirado', **self.server.fila.consultar(lote=lote)}
        return self.server.fila.aguardar(lote)

    def _estado_da_fila(self):
        """`GET /api/fila?lote=<id>` or `?caso=<id>`: state of the extraction queue.

        Read only, no case content; the contract of each batch is in `fila_extracao`. Whoever reaches a
        case sees its batches, for the progress of an upload (UX-05): ``?caso=`` of a case within reach,
        ``?lote=`` of a batch of one of them, or no parameter for the batches of every case within reach.
        A batch of a case out of reach reads as not found (its existence is not told), and outside the
        local mode the receipt goes without its file path (`autorizacao.filtrar`).
        """
        principal = self._principal()
        if principal is None:
            self._proibido()
            return
        consulta = parse_qs(urlsplit(self.path).query)
        lote, caso = (consulta.get(k, [None])[0] for k in ('lote', 'caso'))
        try:
            autorizacao.conferir(self.server.root, self.server.modo, principal, 'GET:/api/fila',
                                 {k: v for k, v in (('lote', lote), ('caso', caso)) if v is not None})
            resposta = autorizacao.filtrar(self.server.root, self.server.modo, principal, 'GET:/api/fila',
                                           self.server.fila.consultar(lote=lote, caso=caso))
            self._json(200, _fila_sem_protegidos(self.server.root, resposta))
        except autorizacao.Recusa as recusa:
            self._recusado(recusa, principal)
        except ValueError as exc:
            self._json(400, {'erro': str(exc)})

    def log_message(self, format, *args):
        # Do not print queries, source content or token to the terminal. The audit trail (scripts/registro_acesso.py)
        # is separate: events without content, never the request line.
        return


def servir(server, prazo=PRAZO_ENCERRAMENTO):
    """Run the Mesa: clean what a dead process left, serve, and stop in order.

    Stops on SIGTERM (``docker stop``; the Compose ``init`` forwards it), SIGBREAK
    (Ctrl+Break on Windows), Ctrl+C and "Encerrar Mesa" (``codex-desligar``).
    """
    try:
        resumo = trava_cadastro.recuperar(server.root)
    except OSError as exc:  # the Mesa still starts: an abandoned lock is also recovered on first use
        print(f'Partida: limpeza da trava de cadastro não concluída ({exc.strerror or exc}).', file=sys.stderr, flush=True)
        resumo = {}
    if resumo.get('abandonada') or resumo.get('antiga_removida') or resumo.get('preparo_removido'):
        print('Partida: trava de cadastro recuperada de uma execução interrompida.', flush=True)
    # A permanent deletion cut by a crash: back to the trash, whole, or concluded (files in the background).
    # The start never falls for it: when it cannot run now, it is retried in the background.
    apagados = apagamento.retomar_na_partida(server.root)
    if apagados is None:
        print('Partida: apagamento definitivo interrompido não retomado agora; nova tentativa em segundo plano.',
              file=sys.stderr, flush=True)
    elif apagados['desfeitos'] or apagados['concluidos'] or apagados['ilegiveis']:
        print('Partida: apagamento definitivo interrompido retomado.', flush=True)
    # The example whose removal did not end, after the deletions above were settled: back out of the trash, whole, or
    # recorded as removed (rotas_primeiro_uso.acertar_exemplos). It never stops the start either.
    acertados = rotas_primeiro_uso.acertar_exemplos(server.root, server.com_contas, server.conversas)
    if acertados['devolvidos'] or acertados['removidos']:
        print('Partida: apuração de exemplo com a remoção interrompida acertada.', flush=True)
    for aviso in apagamento.avisos_da_subida(server.root):
        print(aviso, file=sys.stderr, flush=True)
    # The livro de registros (P66): the first start of this version activates the apurações that exist, later starts settle what
    # a crash left pending. It never stops the start: a failure goes to the log, and the line printed here tells the operator.
    for aviso in livro_ativacao.subida(server.root, apagados):
        print(aviso, file=sys.stderr, flush=True)
    anteriores = {}
    if threading.current_thread() is threading.main_thread():
        for nome in ('SIGTERM', 'SIGBREAK'):
            numero = getattr(signal, nome, None)
            if numero is not None:
                anteriores[numero] = signal.signal(numero, lambda *_: server.pedir_encerramento())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for numero, anterior in anteriores.items():
            signal.signal(numero, anterior)
        completo = server.encerrar(prazo)
        print('Mesa encerrada.' if completo else
              'Mesa encerrada antes do fim de uma operação; a próxima partida limpa o que ficou.', flush=True)


def _avisar_inativas(root):
    """The warnings of inactivity of the start's sweep (contract, 4b-4), in a thread: a failure is the sweep's to
    retry the next day, never the server's to stop for."""
    registro_acesso.lembrar_raiz(root)  # the audit log of this thread (`email_enviado`, `email_falhou`)
    try:
        acesso.avisar_inativas(root)
    except (ValueError, OSError):
        pass
    finally:
        registro_acesso.encerrar_requisicao()


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--porta', type=int, default=8765)
    parser.add_argument('--sem-abrir', action='store_true')
    parser.add_argument('--modo', choices=MODOS, default='local',
                        help='local-contas: login e senha em http://127.0.0.1 (Mesa instalada no Windows); '
                             'piloto: contas atrás de um proxy HTTPS (ver docs/GUIA_TECNICO_IMPLANTACAO.md)')
    parser.add_argument('--host', default='127.0.0.1', help='Endereço de escuta; no contêiner use 0.0.0.0')
    parser.add_argument('--origem', help='Endereço público HTTPS do piloto, ex.: https://vlado.example.org')
    parser.add_argument('--dados', help='Pasta de dados (casos, conversas, contas); padrão: a pasta do projeto')
    args = parser.parse_args()
    if args.modo != 'piloto' and args.host != '127.0.0.1':
        raise SystemExit('Nos modos locais o servidor escuta somente em 127.0.0.1.')
    try:
        proxies_confiaveis.validar_ambiente()  # lista de proxies inválida: não sobe, com a mensagem
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    if args.modo != 'local':
        ambiente = os.environ.get('VLADO_AMBIENTE', '').strip()
        try:  # with real data the hosted service does not start without real e-mail delivery (decision 12)
            correio.conferir_partida(args.modo, ambiente if ambiente in AMBIENTES else 'homologacao')
            if args.modo == 'piloto':  # terms asked without a readable address: it does not start (4b-1)
                acesso.termos_vigentes()
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
    # Extraction and OCR in separate processes; VLADO_EXTRACAO=local keeps them in threads.
    with Servidor((args.host, args.porta), root=Path(args.dados) if args.dados else ROOT,
                  modo=args.modo, origem=args.origem,
                  extracao=os.environ.get('VLADO_EXTRACAO') or 'processos') as server:
        if server.com_contas:
            try:  # the daily sweep also runs at the start: invitations past their date, old activity, inactive accounts
                acesso.manutencao(server.root, avisar=False)
                # The warnings of inactivity go by e-mail, one by one: a slow mail server must not hold the start.
                threading.Thread(target=_avisar_inativas, args=(server.root,), name='vlado-inativas', daemon=True).start()
                aviso = acesso.conferir_chave_do_fator(server.root)
                if aviso:  # second factors enrolled and the key of their seeds is not here: the operator must know
                    print(aviso, file=sys.stderr, flush=True)
            except (ValueError, OSError):
                pass  # an unreadable store answers 503 to each request; it does not stop the start
        if server.modo == 'piloto':  # the newsrooms' own AI keys unreadable: none is read nor saved until restored
            try:
                aviso = segredos.conferir_chaves_das_redacoes(server.root)
                if aviso:
                    print(aviso, file=sys.stderr, flush=True)
            except OSError:
                pass
        print(f'Mesa de apuração ({args.modo}): {server.origin}', flush=True)
        print('Encerre com Ctrl+C.', flush=True)
        if args.modo != 'piloto' and not args.sem_abrir:
            webbrowser.open(server.origin)
        servir(server)


if __name__ == '__main__':
    try:
        main()
    except OSError as exc:
        if os.name == 'nt' and os.environ.get('APURACAO_OCULTO') == '1':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f'Não foi possível iniciar a Mesa de apuração.\n{exc}\nSe a porta 8765 estiver ocupada, encerre o servidor anterior.', 'Mesa de apuração', 16)
        else:
            raise
