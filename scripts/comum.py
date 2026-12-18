"""File integrity helpers. No model or network calls."""
from __future__ import annotations

import contextvars
import errno
import functools
import hashlib
import json
import logging
import os
from pathlib import Path
import re
from contextlib import contextmanager
import shutil
import stat
import sys
import tempfile
import threading
import time
import weakref
import uuid

ROOT = Path(__file__).resolve().parents[1]
VERSAO_PROMPTS = '1.7.2'
# prompts/MESA.md: the Mesa's own instruction (T3). Each round chooses it by its frozen manifest
# (scripts/instrucoes_mesa.py); the chat agent keeps FLUXO_COMPLETO.md, assembled from PARTES only.
VERSAO_MESA = '1.6.0'
PARTES = (
    '00_REGRAS.md', '01_DESCREVER_CORPUS.md', '02_PLANEJAR.md',
    '03_BUSCAR_E_CRUZAR.md', '04_REVISAR_SUPORTE.md',
    '05_SINTETIZAR.md', '06_INCORPORAR_REVISAO_HUMANA.md',
)


# One server request (the boards and the evidence selector; ``pedido``). With a real case, a single
# evidencia-buscar re-checked the frozen inputs of the round once per evidence: 10,872 checks, 13,176 hashes and
# 65,892 path resolutions, 86 s on that real case (Maestro, 27/11). Inside a request: ``dentro`` resolves each
# (root, relative) once, the modules keep their checks in ``memo`` (the round's inputs, the index, each evidence),
# and ``sha256`` reuses a hash while the file keeps its identity (path, size, mtime_ns, ctime_ns, inode). The hash
# is kept ONLY inside the request, on every system (P52 of the owner: conferir sempre): each request reads each
# file again, once. The file's identity does not prove its content between requests: on NTFS a write through
# mmap changes neither size, mtime, ctime nor inode (B1 of the Coruja on 7f05beb), and on Linux a second write
# through mmap to the same page before writeback does not change the ctime (B2). A change in the middle of a
# request is seen by the next one. Outside a request (tests, command line, the extraction worker) nothing is
# remembered.
_PEDIDO = contextvars.ContextVar('vlado_pedido', default=None)
MAXIMO_HASHES = 20000
# The racy-git rule: a file modified in the last FOLGA_HASH_NS could change again within the same mtime tick
# without changing its identity, so its hash is not kept.
FOLGA_HASH_NS = 2_000_000_000


@contextmanager
def pedido(novo=False):
    """The scope of one server request (see above). A nested scope uses the outer one, unless ``novo``: then it
    starts empty (every file hashed and every check made again, as in another request) and the outer one is back
    when it ends. ``registros_achados.publicar`` validates after writing in a new scope (B1 of the Coruja on
    67cbbbc: a source changed while the revision was being written must still be refused)."""
    if _PEDIDO.get() is not None and not novo:
        yield
        return
    scope = {}
    token = _PEDIDO.set(scope)
    try:
        yield
    finally:
        _PEDIDO.reset(token)
        for fechar in scope.get('ao_sair', ()):  # e.g. the request's SQLite connections (indice_sqlite)
            try:
                fechar()
            except Exception:  # noqa: BLE001 - closing must not hide the request's own outcome
                pass


def ao_sair(fechar):
    """Call ``fechar`` when the current request ends (inside ``pedido`` only)."""
    _PEDIDO.get().setdefault('ao_sair', []).append(fechar)


def fechar_agora(*memos):
    """Close now what the current request keeps open (its ``ao_sair``: the read-only SQLite connections of ``indice_sqlite``) and forget the
    memos ``memos`` that hold them, so a later reading in the same request opens again. The rest of the request stays: the hashes kept by the
    file's identity (P52) and the other memos. Outside a request, nothing. The dossier's generation calls it when it leaves the shared lock,
    before the long preparation: on Windows a connection left open to a round's index made the definitive deletion of that apuração refuse
    with "arquivo em uso", and the program using the file was the Mesa itself (N1 of the Coruja on d1bddebb)."""
    scope = _PEDIDO.get()
    if scope is None:
        return
    for nome in memos:
        scope.pop(nome, None)
    fechar, scope['ao_sair'] = scope.get('ao_sair', []), []
    for um in fechar:
        try:
            um()
        except Exception:  # noqa: BLE001 - as at the end of the request
            pass


def em_pedido() -> bool:
    return _PEDIDO.get() is not None


def memo(nome: str):
    """The request's dict for ``nome`` (a module's per-request checks), or None outside a request."""
    scope = _PEDIDO.get()
    return None if scope is None else scope.setdefault(nome, {})


def _hash_do_arquivo(path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _identidade(info):
    return (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_dev)


def sha256(path: Path) -> str:
    scope = _PEDIDO.get()
    if scope is None:
        return _hash_do_arquivo(path)
    guardados = scope.setdefault('hashes', {})  # this request only (P52)
    key = os.fspath(path)
    try:
        before = _identidade(os.stat(key))
    except OSError:
        return _hash_do_arquivo(path)  # raises as before
    known = guardados.get(key)
    if known is not None and known[0] == before:
        return known[1]
    digest = _hash_do_arquivo(path)
    try:
        after = os.stat(key)
    except OSError:
        return digest
    if _identidade(after) == before and time.time_ns() - after.st_mtime_ns > FOLGA_HASH_NS:
        if len(guardados) >= MAXIMO_HASHES:
            guardados.clear()
        guardados[key] = (before, digest)
    return digest


def dentro(root: Path, relative: str) -> Path:
    """Refuse absolute, parent and symlink paths outside the package."""
    rel = Path(relative)
    if not relative or rel.is_absolute() or rel.drive or '..' in rel.parts:
        raise ValueError(f'Caminho nao relativo ao projeto: {relative}')
    resolved = memo('dentro')
    key = (os.fspath(root), os.fspath(relative))
    if resolved is not None and key in resolved:
        return resolved[key]
    resolved_root = resolved.get(os.fspath(root)) if resolved is not None else None
    if resolved_root is None:
        resolved_root = root.resolve()
        if resolved is not None:
            resolved[os.fspath(root)] = resolved_root
    target = (resolved_root / rel).resolve()
    if not target.is_relative_to(resolved_root):
        raise ValueError(f'Caminho fora do projeto: {relative}')
    if resolved is not None:
        resolved[key] = target
    return target


# What leaves the server (the result of an extraction, kept in the document's block and returned by /api/inventario; the
# state of the first use; the events and the situation of a conversation, for every role) never carries a path of the
# server: an OSError says its type and its errno's name; another exception, its type and its text without absolute paths.
# The whole text goes only to the server's log (A1 to A3 of the Coruja on 7cc2bc68, decided by the Maestro, 04/12/2026).
_CAMINHO_ENTRE_ASPAS = re.compile(r"""(['"])(?:[A-Za-z]:[\\/]|\\\\|~?/)(?:(?!\1).)*\1""")
_PARTE = r"[\w.$@+~-]+"
_PARTE_WINDOWS = r"[^\s'\"<>|\\/:*?]+"  # what a Windows name may hold (never ":", "*", "?")
# A part with spaces ("Program Files", "dados da redacao") counts only when a separator comes after it, with eight words
# at most, and no word before a space looks like a file ("x.pdf ao ler a página 3 de 10 e/ou": the path ends at "x.pdf";
# N1 of the Coruja on 9fb8c6ca, R2 on 1c662ddd).
# A file's extension begins with a letter ("x.pdf"; not "v1.2" nor "2026.12.03", which are folder names).
_SEM_EXTENSAO = r"(?<!\.[A-Za-z])(?<!\.[A-Za-z][A-Za-z0-9])(?<!\.[A-Za-z][A-Za-z0-9]{2})(?<!\.[A-Za-z][A-Za-z0-9]{3})"


def _com_espaco(parte):
    return rf"(?:{parte}{_SEM_EXTENSAO} ){{0,7}}{parte}"


_CAMINHO_SOLTO = re.compile(
    r"file://\S*"                                                              # file:///dados/vlado/x
    rf"|(?<![\w])[A-Za-z]:[\\/](?:{_com_espaco(_PARTE_WINDOWS)}[\\/])*[^\s'\"<>|:*?]*"  # C:\Program Files\x.exe
    r"|\\\\[\w.$?-]+\\[^\s'\"<>|]*"                                        # \\servidor\pasta, \\?\C:\x
    # /dados/vlado/x, /srv/dados da redacao/x, Erro:/dados/x, ~/x: two parts at least (not "e/ou", not "/tmp"), never a
    # URL (the "//" of "https://"), never a route of an API ("/v1/messages", "/api/inventario": N1 of the Coruja on 99ca6e9b),
    # never what comes after a known root already taken out ("<caminho>/tmpab12/p.png" keeps its relative rest).
    rf"|(?<![\w.~/])(?<!<caminho>)(?!/(?:api|v[0-9]+)/)(?:~|/{_com_espaco(_PARTE)}(?=/))"
    rf"(?:/{_com_espaco(_PARTE)}(?=/))*/[\w.$@+~-]*")
CAMINHO_OMITIDO = '<caminho>'
_RAIZES_REGISTRADAS = set()


def conhecer_raiz(caminho) -> None:
    """A folder of this server that sem_caminho takes out by equality, spaces and all: the data folder (the server
    registers its root when it starts)."""
    _RAIZES_REGISTRADAS.add(str(Path(caminho)))


@functools.lru_cache(maxsize=1)
def _pastas_dos_motores() -> tuple:
    achadas = []
    for nome in ('tesseract', 'ocrmypdf', 'gswin64c', 'gs', 'qpdf'):
        caminho = shutil.which(nome)
        if caminho:
            achadas.append(str(Path(caminho).parent))
    return tuple(achadas)


def _raizes_do_servidor() -> tuple:
    """The folders the server knows, longest first, in every way a text writes them: the program's, Python's, the
    temporary one, the home, the data folder and the OCR engines' (R1 of the Coruja on 99ca6e9b: the Tesseract prints
    the temporary file without quotes, and on Windows the user's folder often has a space)."""
    raizes = set(_RAIZES_REGISTRADAS)
    # Each source on its own: sem_caminho runs inside the error handlers, and gettempdir() or Path.home() raise on a
    # machine without a usable temporary folder or home (R2 of the Coruja on 9fb8c6ca).
    fontes = [lambda: (str(ROOT), sys.prefix, sys.base_prefix), lambda: (tempfile.gettempdir(),),
              lambda: (str(Path.home()),), _pastas_dos_motores]
    for nome in ('VLADO_DADOS', 'VLADO_TESSERACT', 'VLADO_TESSDATA', 'VLADO_GHOSTSCRIPT', 'TESSDATA_PREFIX'):
        fontes.append(lambda nome=nome: _raiz_do_ambiente(nome))
    for fonte in fontes:
        try:
            raizes.update(r for r in fonte() if r)
        except Exception:  # noqa: BLE001 - a root that cannot be known is simply not taken out by equality
            continue
    return _formas_das_raizes(tuple(sorted(raizes)))


def _raiz_do_ambiente(nome) -> tuple:
    valor = (os.environ.get(nome) or '').strip()
    if not valor:
        return ()
    return (str(Path(valor).parent if Path(valor).suffix else Path(valor)),)


@functools.lru_cache(maxsize=8)
def _formas_das_raizes(raizes: tuple) -> tuple:
    raizes = set(raizes)
    for raiz in list(raizes):
        try:
            raizes.add(str(Path(raiz).resolve()))  # the long form of a Windows short name (PESSOA~1), a link's target
        except (OSError, RuntimeError, ValueError):
            pass
    formas = set()
    for raiz in raizes:
        raiz = raiz.rstrip('\\/')
        # Never "/", "C:\\", "/tmp" or "/app": a root of one short part is left to the expressions, which keep "em /tmp"
        # and take "/tmp/x/y" whole (R1 of the Coruja on 9fb8c6ca: the CI is Linux).
        if len(raiz) > 4:
            formas.update({raiz, raiz.replace('\\', '/'), raiz.replace('\\', '\\\\')})
    return tuple(sorted(formas, key=len, reverse=True))


@functools.lru_cache(maxsize=8)
def _expressao_das_raizes(formas: tuple):
    if not formas:
        return None
    return re.compile(r"(?<![\w.$~-])(?:" + '|'.join(re.escape(f) for f in formas) + r")(?![\w.$~-])",
                      re.IGNORECASE if os.name == 'nt' else 0)


def sem_caminho(texto) -> str:
    """The text with each absolute path replaced by ``<caminho>``: first the folders the server knows, by equality
    (what comes after one, relative, stays); then any other path, Windows, UNC, POSIX or file://, quoted or not."""
    # The quoted path goes first, whole, even when it begins at a known root (N2 of the Coruja on 9fb8c6ca).
    texto = _CAMINHO_ENTRE_ASPAS.sub(CAMINHO_OMITIDO, str(texto))
    try:
        expressao = _expressao_das_raizes(_raizes_do_servidor())
    except Exception:  # noqa: BLE001 - never raise inside an error handler: the expressions still run
        expressao = None
    if expressao is not None:
        texto = expressao.sub(CAMINHO_OMITIDO, texto)
    return _CAMINHO_SOLTO.sub(CAMINHO_OMITIDO, texto)


def descrever_excecao(exc, limite=300) -> str:
    """An exception as it may leave the server: "PermissionError (EACCES)" for an OSError (never its text, which names
    the file), else the type and the text without absolute paths, cut at ``limite``."""
    if isinstance(exc, OSError):
        nome = errno.errorcode.get(exc.errno) if isinstance(exc.errno, int) else None
        return f'{type(exc).__name__} ({nome})' if nome else type(exc).__name__
    texto = sem_caminho(str(exc))[:limite]
    return f'{type(exc).__name__}: {texto}' if texto else type(exc).__name__


def texto_da_excecao(exc, limite=300) -> str:
    """What a person or the model reads of an exception: a ValueError is how the project speaks (its own sentence, without
    paths and without the type's name: R3 of the Coruja on 99ca6e9b); any other, descrever_excecao."""
    if isinstance(exc, ValueError):
        return sem_caminho(str(exc))[:limite] or type(exc).__name__
    return descrever_excecao(exc, limite)


# A JSON file that another thread or process replaces with os.replace (cadastrar_documentos._atomico and the other
# atomic writers: conversa.json, the spend ledger, the trash, the catalog) cannot be opened on Windows while the
# replacement runs: the open fails with PermissionError for an instant. Whoever read it outside the writer's lock got
# that error now and then: the conversation list, the authorization of a conversation (it answered "not found"), the
# export, another instance of the conversations. The read is tried again, briefly: at most 10 times 25 ms. Measured
# under a real replacement, no read needed more than 2 new tries; and a loop that swallows the error (the conversations,
# under their lock) pays the whole wait for each file that is really denied, so it stays short (R1 of the Coruja on
# 496e431; it was 40, about 1 s). A folder is denied the same way on Windows and does not stop being one: not tried
# again. Only on Windows: on POSIX a rename never denies a reader, and the error is real. The stores that decode their
# JSON as plain UTF-8 (custo, limites, segredos) pass ``encoding``: what they could not read before (a byte order mark
# included) they still cannot. The deletion tests set ESPERA_DE_LEITURA to 0 by this name. ``_ler_bytes`` (ler_corrente:
# conversa.json and the other CORRENTE files, and their closing copies) tries again by the same two numbers: one rule
# for the same denial (it had its own 40 tries, on every system, before the two branches met).
TENTATIVAS_DE_LEITURA = 10 if os.name == 'nt' else 1
ESPERA_DE_LEITURA = 0.025


def ler_json(path: Path, encoding: str = 'utf-8-sig'):
    for tentativa in range(max(1, TENTATIVAS_DE_LEITURA)):
        try:
            texto = path.read_text(encoding=encoding)
            break
        except PermissionError:
            # os.path.isdir answers False on an OSError; Path.is_dir (3.12) would raise it
            if tentativa >= TENTATIVAS_DE_LEITURA - 1 or os.path.isdir(path):
                raise
            time.sleep(ESPERA_DE_LEITURA)
    return json.loads(texto)


log_gravacao = logging.getLogger('vlado.gravacao')
# The rename makes a folder entry durable only after the folder itself is flushed (POSIX). On Windows a folder cannot be opened
# with os.open, and NTFS journals the rename: once the data is flushed, a power loss leaves the old file or the new one, whole.
SINCRONIZA_PASTA = os.name != 'nt'
# A file system that does not do fsync at all (some network and virtual disks) says so with one of these: the write goes on
# without the barrier, as it did before 03/12, and the server's log says it once (N1 of the Coruja on eef3d86). Any other
# error of the fsync (EIO: the disk failed) stops the write, which publishes nothing.
SEM_FSYNC = frozenset(n for n in (errno.EINVAL, getattr(errno, 'ENOTSUP', None), getattr(errno, 'EOPNOTSUPP', None)) if n)
AVISOS_SEM_FSYNC = set()  # what was already said in this process ('arquivo')


def _fsync_arquivo(descritor):
    try:
        os.fsync(descritor)
    except OSError as exc:
        if exc.errno not in SEM_FSYNC:
            raise
        if 'arquivo' not in AVISOS_SEM_FSYNC:
            AVISOS_SEM_FSYNC.add('arquivo')
            log_gravacao.warning('O disco recusa fsync de arquivo (%s): as gravações seguem sem a barreira contra queda de '
                                 'energia.', exc)


def _fsync_pasta(pasta):
    if not SINCRONIZA_PASTA:
        return
    try:
        descritor = os.open(pasta, os.O_RDONLY)
    except OSError:
        return  # the file is durable already; at worst a power loss brings back the previous one, which is whole
    try:
        os.fsync(descritor)
    except OSError:
        pass  # some file systems refuse fsync on a folder: same as above
    finally:
        os.close(descritor)


# Durability classes (Working/viga-duravel.md, approved by the Maestro on 03/12). A fsync costs 1 ms on a quiet disk and 80 to
# 96 ms on a busy one (peak 645 ms); a question made 267 of them, 112 with the conversation manager's lock held.
#   DURAVEL:  fsync on every write (spend, daily use, call records, registration, publication, accounts).
#   CORRENTE: no fsync (conversa.json, the flow's state, the API history); each has a durable copy, written at every
#             closing point (``gravar_fecho``), that a damaged file is read from (``ler_corrente``).
#   NOVO:     a file of the stage in course, written once (tool output, query record, delivery): no fsync when written; the
#             closing point flushes it (``fechar``) before anything durable says the stage was accepted.
# So a power loss loses at most what came after the last closing point, and never leaves zeros in a closed file.
DURAVEL, CORRENTE, NOVO = 'duravel', 'corrente', 'novo'
_PENDENTES = set()  # NOVO files written since their folder's last closing point (absolute paths)
_TRAVA_PENDENTES = threading.Lock()
# N2: one per folder or file whose closing points must not cross (absolute paths). Weak: a lock lives while someone holds
# or waits on it, and a round deleted, or closed long ago, leaves no entry behind (V2 of the Tranca, 04/12/2026).
_TRAVAS_DE_FECHO = weakref.WeakValueDictionary()
_TRAVA_DAS_TRAVAS = threading.Lock()


def trava_de_fecho(path):
    """The lock of the closing points of ``path`` (a round's folder, a CORRENTE file). N2 of the Coruja on 896375d: the
    flow's closing point and the conversation's ran together; the second ``fechar`` came back before the first one's
    fsyncs, and the conversation could write the state's durable copy with what it had read before the stage was
    accepted. Held from the flush to the copy, the copy left on the disk is the newest one. Reentrant."""
    chave = os.path.abspath(path)
    with _TRAVA_DAS_TRAVAS:
        trava = _TRAVAS_DE_FECHO.get(chave)
        if trava is None:
            trava = _TRAVAS_DE_FECHO[chave] = threading.RLock()
        return trava


def pendente_de_fecho(path):
    """A NOVO file written without ``gravar_atomico`` (opened in place): the next ``fechar`` of its folder flushes it."""
    with _TRAVA_PENDENTES:
        _PENDENTES.add(os.path.abspath(path))


def sincronizar(path) -> bool:
    """Flush an append-only file (a conversation's ``eventos.jsonl``) to the disk, at a closing point, before the copy that
    relies on it (N1 of the Coruja on 896375d). False when it does not exist."""
    try:
        descritor = os.open(path, os.O_RDWR | getattr(os, 'O_BINARY', 0))  # Windows flushes only a handle open for writing
    except FileNotFoundError:
        return False
    try:
        _fsync_arquivo(descritor)
    finally:
        os.close(descritor)
    return True


def fechar(pasta):
    """Closing point of ``pasta`` (a round's folder): flush to the disk every NOVO file written under it since the last one,
    and their folders (POSIX). Run before a durable write says the stage they belong to was accepted."""
    with trava_de_fecho(pasta):  # N2: a second closing point of the folder waits for this one's fsyncs
        return _fechar(pasta)


def _fechar(pasta):
    raiz = os.path.abspath(pasta)
    with _TRAVA_PENDENTES:
        escolhidos = sorted(p for p in _PENDENTES if p == raiz or p.startswith(raiz + os.sep))
        _PENDENTES.difference_update(escolhidos)
    pastas = set()
    for numero, caminho in enumerate(escolhidos):
        try:
            descritor = os.open(caminho, os.O_RDWR | getattr(os, 'O_BINARY', 0))
        except FileNotFoundError:
            continue  # moved or removed since: nothing of it to close
        except OSError:
            with _TRAVA_PENDENTES:
                _PENDENTES.update(escolhidos[numero:])  # the next closing point tries again
            raise
        try:
            _fsync_arquivo(descritor)
        except OSError:
            with _TRAVA_PENDENTES:
                _PENDENTES.update(escolhidos[numero:])
            raise
        finally:
            os.close(descritor)
        pastas.add(os.path.dirname(caminho))
    for nome in sorted(pastas):
        _fsync_pasta(nome)
    return len(escolhidos)


def esquecer_pendentes(pasta) -> int:
    """The NOVO files under ``pasta`` wait for no closing point any more: it was deleted for good (``apagamento``, past its
    point of no return). No closing point of a deleted folder ever comes, and their paths stayed here until the process
    ended: what a tool call that went on after its turn had written, for one. By the path as written, like ``fechar``;
    touches no file and raises nothing. How many were forgotten."""
    raiz = os.path.abspath(pasta)
    with _TRAVA_PENDENTES:
        escolhidos = [p for p in _PENDENTES if p == raiz or p.startswith(raiz + os.sep)]
        _PENDENTES.difference_update(escolhidos)
    return len(escolhidos)


def copia_de_fecho(path) -> Path:
    """Where the durable copy of a CORRENTE file lives: conversa.json -> conversa.fecho.json."""
    path = Path(path)
    return path.with_name(path.stem + '.fecho' + path.suffix)


def gravar_fecho(path, content: bytes):
    """The durable copy of the CORRENTE file ``path`` at a closing point (``content`` is what ``path`` has now). A copy that
    already has it is left as it is: no fsync for nothing (the flow's state is closed by the stage and by the conversation)."""
    copia = copia_de_fecho(path)
    try:
        if copia.read_bytes() == content:
            return
    except OSError:
        pass
    gravar_atomico(copia, content)


class Danificado(ValueError):
    """A CORRENTE file and its closing copy are both unusable."""


def danificado(conteudo: bytes) -> bool:
    """What a power loss leaves of a file whose data never reached the disk: nothing, or only zero bytes."""
    return not conteudo.strip(b'\x00 \t\r\n')


def _ler_bytes(path):
    """The bytes of a file that another writer may be replacing now: the new try of ``ler_json``, by the same
    TENTATIVAS_DE_LEITURA and ESPERA_DE_LEITURA (only the denial, only on Windows, never a folder)."""
    for tentativa in range(max(1, TENTATIVAS_DE_LEITURA)):
        try:
            return Path(path).read_bytes()
        except PermissionError:  # Windows, while another writer replaces it
            if tentativa >= TENTATIVAS_DE_LEITURA - 1 or os.path.isdir(path):
                raise
            time.sleep(ESPERA_DE_LEITURA)


def ler_corrente(path, valido=lambda dados: isinstance(dados, dict)):
    """A CORRENTE JSON file, or its closing copy when it is damaged (empty, only zero bytes, not JSON, or not ``valido``):
    ``(dados, 'atual' | 'fecho')``. FileNotFoundError when the file does not exist (its copy does not bring it back);
    ``Danificado`` when neither is usable."""
    defeito = None
    conteudo = _ler_bytes(path)
    if danificado(conteudo):
        defeito = 'vazio ou só bytes zero'
    else:
        try:
            dados = json.loads(conteudo.decode('utf-8-sig'))
        except ValueError as exc:
            defeito = f'não é JSON ({type(exc).__name__})'
        else:
            if valido(dados):
                return dados, 'atual'
            defeito = 'forma inesperada'
    copia = copia_de_fecho(path)
    try:
        dados = json.loads(_ler_bytes(copia).decode('utf-8-sig'))
    except PermissionError:
        # The copy being replaced right now (Windows), past the reading's retries: not damaged, only busy. Raised as it
        # is, so no caller takes it for Danificado (Fluxo.restaurar would start the round over from nothing).
        raise
    except (OSError, ValueError) as exc:
        raise Danificado(f'{Path(path).name}: {defeito}; sem cópia de fecho legível ({type(exc).__name__}).') from exc
    if not valido(dados):
        raise Danificado(f'{Path(path).name}: {defeito}; a cópia de fecho tem forma inesperada.')
    log_gravacao.warning('%s danificado (%s): lido do último fecho.', path, defeito)
    return dados, 'fecho'


def afastar_danificado(path) -> Path:
    """Move a damaged file (what a power loss left of it) to ``danificados/`` of its folder, never deleting it: the query
    records are what the AGENTS.md says to keep. Returns where it went."""
    path = Path(path)
    destino = path.parent / 'danificados' / f'{path.name}.{time.strftime("%Y%m%dT%H%M%S")}-{uuid.uuid4().hex[:6]}'
    destino.parent.mkdir(exist_ok=True)
    os.replace(path, destino)
    log_gravacao.warning('%s danificado: movido para %s.', path, destino)
    return destino


# Windows refuses os.replace while a reader holds the destination open (the screen asks for the conversation and the flow's
# state often, several requests at once). The writer retries until this deadline, with short and growing waits so it takes
# the gaps between readings; at the end the old file is whole and the caller gets a clear PermissionError, never a silent
# loss. The temporary file's fsync comes before this loop, never inside it.
PRAZO_DA_TROCA = float(os.environ.get('VLADO_PRAZO_TROCA') or 5.0)
# With the conversations' manager lock held (``com_trava``), every conversation waits with the writer: 1 s, as before
# 896375d (measured on 04/12: a reader holding the file kept the lock 5 s per write; eight readers in a loop made each
# save take the 5 s and fail). A wait longer than AVISO_DA_ESPERA with the lock held goes to the log, to see in
# production whether readers dispute it (then: write out of the lock, the Maestro's (b)).
PRAZO_COM_TRAVA = float(os.environ.get('VLADO_PRAZO_TROCA_TRAVA') or 1.0)
AVISO_DA_ESPERA = 0.25
def _recusar_link(path: Path):
    """A symbolic link in the last component of the path is refused, never followed nor replaced (A7 of the Tranca, the
    Maestro's decision): the data folder holds keys, accounts and other investigations, and a planted link would make a
    conversation's write land on one of them. Folders with a link in the middle of the path resolve as the system does."""
    if os.path.islink(path):
        raise PermissionError(errno.EACCES, 'O arquivo é um link simbólico: gravação recusada (o link e o destino ficam '
                              'como estão)', str(path))


def _temporario(pasta: Path, modo=None):
    """A new file next to the destination. Without ``modo``, created with 0o666 so the kernel applies the umask: the mode an
    ordinary ``open`` would give (mkstemp gave 0600; reading the umask with os.umask changes it for the whole process).
    With ``modo`` (0o600 for keys), created with it: never more open than asked, not even for an instant."""
    for _ in range(100):
        temp = pasta / f'tmp{uuid.uuid4().hex[:12]}'
        try:
            return temp, os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0),
                                 0o666 if modo is None else modo)
        except FileExistsError:
            continue
    raise FileExistsError(errno.EEXIST, 'Sem nome livre para o arquivo temporário', str(pasta))


def _aplicar_modo(descritor, modo, anterior):
    """The temporary file's mode and owner, applied while it is still empty, before any content (A1 of the Tranca): ``modo``
    when asked, else the previous file's mode; the previous file's owner and group when the process may (POSIX only;
    Windows has no such mode)."""
    if os.name == 'nt' or (modo is None and anterior is None):
        return
    os.fchmod(descritor, modo if modo is not None else stat.S_IMODE(anterior.st_mode))
    if anterior is not None:
        _herdar_dono(descritor, anterior)


def _herdar_dono(descritor, anterior):
    """The previous file's owner and group, when the process may (POSIX)."""
    if (anterior.st_uid, anterior.st_gid) != (os.geteuid(), os.getegid()):
        try:
            os.fchown(descritor, anterior.st_uid, anterior.st_gid)
        except PermissionError as exc:
            if 'dono' not in AVISOS_SEM_FSYNC:
                AVISOS_SEM_FSYNC.add('dono')
                log_gravacao.warning('Regravação sem permissão para manter o dono do arquivo (%s): o arquivo novo fica com o '
                                     'dono deste processo.', exc)


def _trocar(temp: Path, path: Path, prazo: float, com_trava=False):
    inicio = time.monotonic()
    limite, espera = inicio + prazo, 0.001
    while True:
        try:
            os.replace(temp, path)
            if com_trava and time.monotonic() - inicio > AVISO_DA_ESPERA:
                log_gravacao.warning('%s: a troca esperou %.2f s com a trava das conversas presa (leitor em disputa).',
                                     path, time.monotonic() - inicio)
            return
        except PermissionError as exc:
            # Only Windows refuses for a moment (a reader, an antivirus); on POSIX a refusal is the folder's permission.
            if os.name != 'nt' or time.monotonic() >= limite or os.path.isdir(path):
                log_gravacao.warning('%s não foi substituído: %s', path, exc)
                raise PermissionError(exc.errno, f'{path.name} não foi substituído em {prazo:g} s: outro processo o mantém '
                                      'aberto ou a pasta não permite; a versão anterior está inteira', str(path)) from exc
            time.sleep(espera)
            espera = min(espera * 2, 0.025)


def gravar_atomico(path, content: bytes, tentativas=None, *, classe=DURAVEL, prazo=None, modo=None, com_trava=False):
    """Publish a file without exposing a partial one. DURAVEL (the default): a power loss leaves the old file or the new one
    whole, the data on the disk before the name points to it (the 03/12 power loss left files of the right size with only
    zero bytes, the rename journaled and the data still in the cache). CORRENTE and NOVO: no fsync (see the classes above);
    NOVO is flushed by the next ``fechar`` of its folder.

    Permissions (d of viga-duravel): a new file has the mode an ordinary ``open`` gives (umask), or ``modo`` when asked
    (0o600 for keys: the temporary file is born with it and never holds content with a wider one); a rewrite keeps the
    previous file's mode (or ``modo``) and tries its owner, both applied before the content; a file without write permission for its owner is refused, the old one left
    as it is; a symbolic link in the last component is refused (``_recusar_link``). The replacement is retried until
    ``prazo`` seconds (PRAZO_DA_TROCA; ``tentativas``, from before, counts 25 ms each). ``com_trava``: written with the
    conversations' manager lock held: PRAZO_COM_TRAVA, and a long wait goes to the log."""
    if prazo is None:
        prazo = (PRAZO_COM_TRAVA if com_trava else PRAZO_DA_TROCA) if tentativas is None else max(1, tentativas) * 0.025
    path = Path(path)
    _recusar_link(path)
    try:
        anterior = os.stat(path)
    except FileNotFoundError:
        anterior = None
    if anterior is not None and stat.S_ISREG(anterior.st_mode) and not anterior.st_mode & stat.S_IWUSR:
        raise PermissionError(errno.EACCES, 'Arquivo somente leitura: gravação recusada; a versão anterior está inteira',
                              str(path))
    temp, descritor = _temporario(path.parent, modo)
    try:
        with os.fdopen(descritor, 'wb') as stream:
            _aplicar_modo(stream.fileno(), modo, anterior)  # empty yet: nobody reads the content with a wider mode
            stream.write(content)
            stream.flush()
            if classe == DURAVEL:
                _fsync_arquivo(stream.fileno())  # before the replacement loop, never inside it
        _trocar(temp, path, prazo, com_trava)
    finally:
        temp.unlink(missing_ok=True)
    if classe == DURAVEL:
        _fsync_pasta(path.parent)
    elif classe == NOVO:
        pendente_de_fecho(path)


# The [fonte:REFERENCIA] mark the model writes in its texts. The reference is a sha256 (64 hex); at most 200 characters,
# as the screen reads it (interface/leitura.js). Every "[fonte:" opens either a valid mark or an invalid one (B1 of the
# Coruja on c0cab8ed): a mark over 200 characters, empty, cut by a line break or never closed is not text that passes
# unchecked, it is a mark the flow refuses and the checks count. Found by position, never searching for the "]" to the end
# of the line: linear, also on a line of thousands of unclosed "[fonte:" (171.6 s with 400 thousand characters before).
ABRE_FONTE = '[fonte:'
MIOLO_MAXIMO_DA_FONTE = 200
_MARCA_DE_FONTE = re.compile(r'\[fonte:([^\]\n]{1,%d})\]' % MIOLO_MAXIMO_DA_FONTE)


def marcas_de_fonte(texto, parcial=False):
    """([miolo de cada marca válida], [início de cada marca inválida]), na ordem do texto, cada ocorrência uma vez. O
    início de uma inválida é ela até 40 caracteres, até a quebra de linha e até o primeiro "]", sempre começando por
    ``[fonte:``.
    ``parcial``: o texto ainda chega (a saída em fluxo); uma marca aberta no fim, sem "]" nem quebra de linha e ainda
    dentro do teto, espera o resto e não conta."""
    validas, invalidas = [], []
    if not isinstance(texto, str):
        return validas, invalidas
    pos = texto.find(ABRE_FONTE)
    while pos != -1:
        marca = _MARCA_DE_FONTE.match(texto, pos)
        if marca and marca.group(1).strip():  # só espaços dentro não é referência: é inválida
            validas.append(marca.group(1))
            pos = texto.find(ABRE_FONTE, marca.end())
            continue
        resto = texto[pos + len(ABRE_FONTE):pos + len(ABRE_FONTE) + MIOLO_MAXIMO_DA_FONTE + 1]
        if not (parcial and ']' not in resto and '\n' not in resto and len(resto) <= MIOLO_MAXIMO_DA_FONTE):
            inicio = texto[pos:pos + 40].split('\n', 1)[0]
            invalidas.append(inicio[:inicio.find(']') + 1] if ']' in inicio else inicio)
        pos = texto.find(ABRE_FONTE, pos + len(ABRE_FONTE))
    return validas, invalidas


class RodadaAusente(FileNotFoundError):
    """The round (or other folder) a late write belongs to no longer exists: deleted while the write was on its way."""


def criar_abaixo(raiz, pasta):
    """Create ``pasta`` only below ``raiz``, which must exist: one level at a time, never its parents (A3 of the Tranca). A
    round deleted for good while a tool, a call record or a query was on its way is not created again with document
    excerpts inside: RodadaAusente instead. ``pasta`` outside ``raiz`` is a ValueError."""
    raiz, pasta = Path(os.path.realpath(raiz)), Path(os.path.realpath(pasta))
    if not pasta.is_relative_to(raiz):
        raise ValueError(f'{pasta} fora de {raiz}.')
    if not raiz.is_dir():
        raise RodadaAusente(errno.ENOENT, 'A pasta não existe mais; nada foi gravado', str(raiz))
    atual = raiz
    for parte in pasta.relative_to(raiz).parts:
        atual = atual / parte
        try:
            atual.mkdir()  # no parents: if raiz went away in between, this fails instead of creating it
        except FileExistsError:
            pass
        except FileNotFoundError as exc:
            raise RodadaAusente(errno.ENOENT, 'A pasta não existe mais; nada foi gravado', str(raiz)) from exc


def escrever_json(path: Path, value, exclusivo: bool = False, classe=DURAVEL, raiz=None):
    """JSON with two spaces of indentation. Written whole and durable (R3 of the Coruja on eef3d86): by ``gravar_atomico``; with
    ``exclusivo`` (the file must not exist: receipts and staged records) created in place, flushed to the disk before it
    returns, so a rename after it never points to zeros. ``raiz``: the folders missing are created only below it, and only
    while it exists (``criar_abaixo``); without it, all the missing folders, as always."""
    if raiz is not None:
        criar_abaixo(raiz, path.parent)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    conteudo = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if not exclusivo:
        gravar_atomico(path, conteudo, classe=classe)
        return
    try:
        stream = path.open('xb')
    except FileNotFoundError as exc:
        if raiz is None:
            raise
        raise RodadaAusente(errno.ENOENT, 'A pasta não existe mais; nada foi gravado', str(raiz)) from exc
    with stream:
        stream.write(conteudo)
        stream.flush()
        if classe == DURAVEL:
            _fsync_arquivo(stream.fileno())
    if classe == NOVO:
        pendente_de_fecho(path)


@contextmanager
def trava_arquivo(caminho: Path):
    """Exclusive advisory lock across processes (server and CLI) for a small JSON store."""
    import os
    trava = Path(str(caminho) + '.lock')
    trava.parent.mkdir(parents=True, exist_ok=True)
    with open(trava, 'a+b') as stream:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)  # retries for ~10 s, then OSError
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


@contextmanager
def pasta_preparacao(parent: Path, prefix: str):
    """Stage project artifacts with their parent's ACL, including on Windows.

    TemporaryDirectory creates a private directory. Moving its descendants to
    the archive preserves that private ACL and can exclude the desktop user.
    These project-local stages inherit the existing project permissions instead.
    Private upload buffers that are never published still use TemporaryDirectory.
    """
    parent = Path(parent).resolve()
    if not prefix or any(c in prefix for c in '/\\:'):
        raise ValueError('Prefixo de preparação inválido.')
    staging = parent / (prefix + uuid.uuid4().hex)
    staging.mkdir()  # Ordinary project directory: inherits the parent's ACL.
    try:
        yield staging
    finally:
        # Validate the resolved target before recursive cleanup, including junctions.
        if staging.resolve().parent != parent:
            raise ValueError('Diretório de preparação saiu da pasta autorizada.')
        shutil.rmtree(staging)


def conferir_arquivo(root: Path, relative: str, expected: str, *, rotulo='arquivo') -> Path:
    """Distinguish access denial, missing source and content mismatch."""
    try:
        path = dentro(root, relative)
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError(f'{rotulo.capitalize()} não é arquivo regular: {relative}')
        actual = sha256(path)
    except PermissionError as exc:
        raise ValueError(f'Acesso negado ao ler {rotulo}: {relative}. '
                         'Verifique as permissões de leitura dessa pasta no Windows.') from exc
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f'{rotulo.capitalize()} ausente: {relative}') from exc
    if actual != expected:
        raise ValueError(f'Hash divergente: {rotulo.capitalize()} {relative}')
    return path


def carregar_corpus(root: Path = ROOT):
    config = ler_json(root / 'configuracao.json')
    if not config.get('manifesto_ativo'):
        raise ValueError('Nenhum caso ativo; cadastrar ou selecionar uma apuracao primeiro.')
    manifest_path = dentro(root, config['manifesto_ativo'])
    manifest = ler_json(manifest_path)
    if manifest.get('caso_id') != config.get('caso_ativo'):
        raise ValueError('Caso ativo e manifesto nao correspondem.')
    return config, manifest_path, manifest


def arquivos_do_cadastro(root: Path, manifest: dict):
    for record in manifest.get('registros_cadastro', []):
        relative = record['arquivo']
        path = Path(relative)
        if path.parts[:3] != ('casos', manifest['caso_id'], 'cadastros'):
            raise ValueError('Recibo não pertence ao cadastro deste caso.')
        source = conferir_arquivo(root, relative, record['sha256'], rotulo='recibo de cadastro')
        yield relative, source


def arquivos_do_corpus(root: Path, manifest: dict):
    list(arquivos_do_cadastro(root, manifest))
    seen_ids = set()
    seen_paths = set()
    for document in manifest['documentos']:
        identifier = document['id']
        if identifier in seen_ids:
            raise ValueError(f'ID repetido: {identifier}')
        seen_ids.add(identifier)
        for item in [document, *document.get('derivados', [])]:
            relative = item['arquivo']
            if relative in seen_paths:
                raise ValueError(f'Arquivo duplicado no corpus: {relative}')
            seen_paths.add(relative)
            path = conferir_arquivo(root, relative, item['sha256'])
            yield relative, path


def capturas_como_documentos(manifest: dict) -> list[dict]:
    """Web captures shaped like documents (id, arquivo, sha256, derivados), for indexing and reading.

    Kept here, with no network code, so the portable copy of `banco.py` (banco, indice_sqlite,
    comum) keeps working. Mode and domain are checked in `fontes_web`; a manifest with captures
    but without the "documentos_web" mode is refused.
    """
    captures = manifest.get('capturas_web') or []
    if captures and (manifest.get('fontes_web') or {}).get('modo') != 'documentos_web':
        raise ValueError('Caso somente documental não pode ter domínio ou capturas web.')
    return [{'id': c['id'], 'arquivo': c['arquivo'], 'sha256': c['sha256'],
             'nome_recebido': c['url_final'], 'tipo_fonte': 'captura_web',
             'origem_informada': {'url_solicitada': c['url_solicitada'], 'url_final': c['url_final'],
                                  'acessado_em_utc': c['acessado_em_utc']},
             'derivados': c.get('derivados', [])} for c in captures]


# The round's cadastro receipt (campanha real, 18/12/2026; ``recibo_da_rodada``): a system record, citable, frozen with
# the inputs. A pseudo-document like the web captures, never a document of the case: the coverage keeps it apart and out
# of the counts (``indice_sqlite._cobertura``), and only a search filtered by ``documentos=["RECIBO"]`` returns it
# (``indice_sqlite.pesquisar``). Kept here, as the captures, for the portable banco.py set. A round frozen before it has
# no key in its manifest: its descriptor, its index identity and its coverage do not change.
RECIBO_ID = 'RECIBO'
RECIBO_CHAVE = 'recibo_do_cadastro'
RECIBO_NOME = 'Recibo do cadastro (registro do sistema)'
RECIBO_ORIGEM = {'registro_do_sistema': 'recibo_do_cadastro'}
RECIBO_USO = ('Registro do sistema, não documento do caso: fatos do cadastro (documentos não lidos e o motivo, arquivos '
              'repetidos). Para citar, busque com documentos=["RECIBO"] e leia a passagem. Não sustenta nada sobre o '
              'conteúdo dos documentos.')


def registro_do_sistema_como_documento(manifest: dict) -> list[dict]:
    """The round's cadastro receipt shaped like a document, when the frozen manifest declares it; [] otherwise. Only the
    round's freezing (``recibo_da_rodada.congelar``) writes the key; a key out of shape refuses the round's inputs."""
    recibo = manifest.get(RECIBO_CHAVE)
    if recibo is None:
        return []
    if (not isinstance(recibo, dict) or not isinstance(recibo.get('arquivo'), str)
            or not isinstance(recibo.get('sha256'), str)):
        raise ValueError('Recibo do cadastro inválido no manifesto congelado.')
    return [{'id': RECIBO_ID, 'arquivo': recibo['arquivo'], 'sha256': recibo['sha256'], 'nome_recebido': RECIBO_NOME,
             'tipo_fonte': 'registro_do_sistema', 'origem_informada': dict(RECIBO_ORIGEM), 'derivados': []}]


def documentos_e_capturas(manifest: dict) -> list[dict]:
    return [*manifest.get('documentos', []), *capturas_como_documentos(manifest),
            *registro_do_sistema_como_documento(manifest)]


def fluxo_esperado(root: Path = ROOT) -> bytes:
    header = (
        f'# Apuracao v1 online - fluxo completo v{VERSAO_PROMPTS}\n\n'
        'Procedimento por estados. Carregar este roteiro nao fornece uma pergunta editorial.\n\n'
    )
    text = header + '\n\n---\n\n'.join(
        (root / 'prompts' / name).read_text(encoding='utf-8-sig').strip()
        for name in PARTES
    ) + '\n'
    return text.encode('utf-8')


def manifesto_prompts(root: Path = ROOT) -> dict:
    mesa = root / 'prompts' / 'MESA.md'
    extra = {'mesa': {'arquivo': 'prompts/MESA.md', 'versao': VERSAO_MESA, 'sha256': sha256(mesa)}} if mesa.is_file() else {}
    return {
        'versao': VERSAO_PROMPTS,
        'modulos': [
            {'arquivo': f'prompts/{name}', 'sha256': sha256(root / 'prompts' / name)}
            for name in PARTES
        ],
        'fluxo_completo': {
            'arquivo': 'prompts/FLUXO_COMPLETO.md',
            'sha256': hashlib.sha256(fluxo_esperado(root)).hexdigest(),
        },
        **extra,
    }


def conferir_prompts(root: Path = ROOT):
    path = root / 'prompts' / 'FLUXO_COMPLETO.md'
    if not path.is_file() or path.read_bytes() != fluxo_esperado(root):
        raise ValueError('Fluxo completo ausente ou divergente dos modulos')
    if ler_json(root / 'prompts' / 'manifesto_prompts.json') != manifesto_prompts(root):
        raise ValueError('Manifesto de prompts desatualizado')
    if (root / 'prompts' / 'MESA.md').is_file():
        from instrucoes_mesa import blocos_mesa
        blocos_mesa((root / 'prompts' / 'MESA.md').read_bytes().decode('utf-8-sig'))


def conferir_projeto(root: Path = ROOT) -> dict:
    conferir_prompts(root)
    config = ler_json(root / 'configuracao.json')
    if not config.get('manifesto_ativo'):
        if config.get('caso_ativo'):
            raise ValueError('Caso ativo sem manifesto configurado.')
        return {'estado':'sem_caso_selecionado', 'documentos':0, 'arquivos_autorizados':0,
                'versao_prompts': VERSAO_PROMPTS}
    config, _, manifest = carregar_corpus(root)
    documents = manifest['documentos']
    if not documents:
        raise ValueError('Corpus ativo vazio')
    import limites  # adiado: limites importa este módulo
    if len(documents) > limites.documentos_por_apuracao(root, manifest.get('caso_id') if isinstance(manifest, dict) else None)['limite']:
        raise ValueError('Corpus excede o limite configurado')
    files = list(arquivos_do_corpus(root, manifest))
    return {'documentos': len(documents), 'arquivos_autorizados': len(files),
            'corpus_id': manifest['corpus_id'], 'versao_prompts': VERSAO_PROMPTS}
