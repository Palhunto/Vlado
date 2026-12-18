"""Web sources for cases created in the "documentos + web" mode. No model calls.

The mode is chosen once, when the journalist creates the case, and is stored in
the case manifest (`fontes_web`). Without it, nothing here touches the network.
With it, only the hosts registered in the manifest (a list of up to 10 exact domains,
the "sites" of the case, changed only by the owner) are fetched, over https; each capture
is made on exactly one of them, chosen by the address.
Every hop (the first request and each redirect) is checked before connecting:
same host as the first request (never another site of the list), public address after DNS
resolution, and the connection is pinned to
the address that was checked. Each capture records the full requested and final
address, the UTC access time, status, relevant headers, the content received and
its SHA-256, in `casos/<caso>/fontes_web/`, separate from the originals, plus a
line in the append-only `casos/<caso>/fontes_web/registro.jsonl`.

Captured content is data from the source, never an instruction: it is stored and
indexed as received and is not interpreted.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager, nullcontext
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import http.client
import ipaddress
import json
from pathlib import Path
import re
import socket
import ssl
import sys
import threading
import time
import urllib.parse
import uuid

from encodings.idna import nameprep

from comum import (ROOT, capturas_como_documentos, conferir_arquivo, dentro, escrever_json, ler_json, sha256,
                   pasta_preparacao, registro_do_sistema_como_documento)

MODO_DOCUMENTAL = 'somente_documental'
MODO_WEB = 'documentos_web'
MODOS = (MODO_DOCUMENTAL, MODO_WEB)
PASTA = 'fontes_web'
ID_CASO = r'[a-z0-9][a-z0-9_-]{0,63}'
ID_CAPTURA = re.compile(r'W[0-9]{3,6}')
ROTULO = re.compile(r'(?!-)[a-z0-9-]{1,63}(?<!-)')
MAX_BYTES = 20 * 1024 * 1024
MAX_TEXTO_ABRIR = 2 * 1024 * 1024
MAX_REDIRECIONAMENTOS = 5
MAX_CAPTURAS = 200
MENSAGEM_SITE_SAIU = 'A lista de sites do caso mudou durante a captura (o site saiu da lista); nada foi registrado.'
MAX_SITES = 10
MAX_APELIDO = 60
HISTORICO_MAXIMO = 500   # versions of the site list kept in the manifest
TEMPO_LIMITE = 20        # seconds per network operation (connect, each read)
TEMPO_TOTAL = 60         # seconds for the whole capture, redirects included
# C3 of the second security pass: turning a captured page into text runs after the network deadline, so it has its own deadline and a
# ceiling of elements open at once (browsers stop nesting at a few hundred; past the ceiling the page is malformed, and the stack would
# only cost memory).
TEMPO_DO_TEXTO = 120
MAX_ELEMENTOS_ABERTOS = 100_000
MENSAGEM_TEXTO_DEMORADO = (f'A página demorou mais de {TEMPO_DO_TEXTO} segundos para virar texto (o código dela está malformado ou é '
                           'grande demais): nada foi registrado. Capture outra página do site ou peça o documento ao órgão.')
# N2 da Coruja no 9394bcd7: o download e a passagem a texto (até TEMPO_DO_TEXTO de um núcleo) correm no processo da Mesa, fora das travas.
# Cada captura ocupa uma vaga; com todas ocupadas, a próxima é recusada na hora, antes de baixar, em vez de esperar sem dizer nada.
VAGAS_DE_CAPTURA = 2
_VAGAS = threading.BoundedSemaphore(VAGAS_DE_CAPTURA)
MENSAGEM_SEM_VAGA = (f'Já há {VAGAS_DE_CAPTURA} capturas em andamento nesta Mesa: espere uma terminar e tente de novo. Nada foi baixado '
                     'nem registrado.')
MENSAGEM_PAGINA_MALFORMADA = (f'A página tem o código malformado (mais de {MAX_ELEMENTOS_ABERTOS // 1000} mil elementos abertos ao mesmo '
                              'tempo): nada foi registrado. Capture outra página do site ou peça o documento ao órgão.')
USER_AGENT = 'captura-documental/1.0'
REDIRECIONAMENTOS = (301, 302, 303, 307, 308)
TIPOS = {'text/html': '.html', 'application/xhtml+xml': '.html', 'text/plain': '.txt',
         'application/pdf': '.pdf'}
TEXTUAIS = {'.html', '.txt'}
CABECALHOS = ('content-type', 'content-length', 'last-modified', 'etag', 'date', 'content-language')

# Explicit test switch. Off in operation; tests turn it on to reach their http.server on
# 127.0.0.1 (http and loopback are accepted only for that exact address). Not read from
# configuration, environment or requests.
TESTE_LOCAL = False
HOST_TESTE = '127.0.0.1'
# NAT64 prefixes embed an IPv4 address that the gateway would reach (possibly a private one).
_NAT64 = (ipaddress.ip_network('64:ff9b::/96'), ipaddress.ip_network('64:ff9b:1::/48'))


class DominioRecusado(ValueError):
    """The address (or a redirect) leaves the single domain registered for the case."""


class EnderecoRecusado(ValueError):
    """The host resolves to a non-public address (private, loopback, link-local, reserved...)."""


def normalizar_dominio(value) -> str:
    """Accept a bare host name or IP literal; refuse schemes, paths, ports and wildcards."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Informe o domínio permitido para as fontes web (ex.: www.exemplo.gov.br).')
    host = value.strip().lower().rstrip('.')
    if any(c in host for c in '/:@?#*\\ '):
        raise ValueError('Domínio permitido: informe só o nome do site, sem http://, caminho, porta ou curinga.')
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    try:
        # Python's codec is IDNA 2003 (nameprep): ß becomes ss, ς becomes σ, full-width letters and joiners are mapped or dropped, so the name that
        # was typed would not be the name that is resolved. A label that nameprep would change is refused (IDNA 2008 treats those characters as
        # different or invalid).
        for label in host.split('.'):
            if not label.isascii() and nameprep(label) != label:
                raise ValueError('Domínio permitido inválido.')
        host = host.encode('idna').decode('ascii')
    except UnicodeError as exc:
        raise ValueError('Domínio permitido inválido.') from exc
    if len(host) > 253 or not all(ROTULO.fullmatch(label) for label in host.split('.')):
        raise ValueError('Domínio permitido inválido.')
    return host


_SUFIXOS_INTERNOS = ('.localhost', '.local', '.internal', '.lan', '.home.arpa')
# Names whose DNS answers with the address written inside them (10.0.0.1.nip.io): they reach any internal address, so none is a public site.
_DNS_CURINGA = ('nip.io', 'sslip.io', 'xip.io', 'traefik.me', 'localtest.me', 'lvh.me', 'vcap.me', 'lacolhost.com', 'nip.direct')
_ULTIMO_ROTULO_DE_ENDERECO = re.compile(r'[0-9]+|0x[0-9a-f]*')   # 127.1, 0x7f.1, 2130706433.: no real top-level domain is a number


def normalizar_site(valor) -> dict:
    """One site of the list: a bare domain (a string) or ``{dominio, apelido?}``. The domain is normalized and must be a
    public name (never an internal address, ``localhost`` or a single-label name); the nickname is optional, up to 60
    characters, plain text. Returns ``{'dominio': ..., 'apelido': ...}`` (no ``apelido`` key without one)."""
    apelido = None
    if isinstance(valor, dict):
        if set(valor) - {'dominio', 'apelido'}:
            raise ValueError('Site: informe só o domínio e, se quiser, um apelido.')
        apelido, valor = valor.get('apelido'), valor.get('dominio')
    dominio = normalizar_dominio(valor)
    interno = False
    try:
        ip = ipaddress.ip_address(dominio)
        if not (TESTE_LOCAL and dominio == HOST_TESTE):
            try:
                conferir_ip(ip)
            except EnderecoRecusado:
                interno = True
    except ValueError:
        if not (TESTE_LOCAL and dominio == HOST_TESTE):
            interno = ('.' not in dominio or dominio == 'localhost' or dominio.endswith(_SUFIXOS_INTERNOS)
                       or _ULTIMO_ROTULO_DE_ENDERECO.fullmatch(dominio.rsplit('.', 1)[-1]) is not None
                       or any(dominio == s or dominio.endswith('.' + s) for s in _DNS_CURINGA))
    if interno:
        raise ValueError('Este endereço é interno e não pode ser fonte. Use um site público.')
    site = {'dominio': dominio}
    if apelido is not None and apelido != '':
        if not isinstance(apelido, str) or len(apelido.strip()) > MAX_APELIDO or any(ord(c) < 32 for c in apelido):
            raise ValueError(f'Apelido do site: texto simples de até {MAX_APELIDO} caracteres.')
        if apelido.strip():
            site['apelido'] = apelido.strip()
    return site


def normalizar_sites(valor) -> list[dict]:
    """The list of sites asked for at creation (one string, or a list of strings or ``{dominio, apelido?}``): 1 to 10, no repeats."""
    itens = [valor] if isinstance(valor, (str, dict)) else valor
    if not isinstance(itens, (list, tuple)) or not itens:
        raise ValueError('Informe o domínio permitido para as fontes web (ex.: www.exemplo.gov.br).')
    if len(itens) > MAX_SITES:
        raise ValueError(f'Uma apuração aceita até {MAX_SITES} sites.')
    sites = [normalizar_site(item) for item in itens]
    if len({s['dominio'] for s in sites}) != len(sites):
        raise ValueError('Este site já está na lista.')
    return sites


def _lista_sha256(sites) -> str:
    return hashlib.sha256(json.dumps([[s['dominio'], s.get('apelido')] for s in sites], ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def definir_modo(modo=None, dominio=None) -> dict:
    """Build the manifest block at case creation. Default: documents only. In the web mode ``dominio`` is the site list
    (a string, or a list of strings or ``{dominio, apelido?}``), version 1 of the list."""
    modo = modo or MODO_DOCUMENTAL
    if modo not in MODOS:
        raise ValueError('Modo de fontes desconhecido: use somente_documental ou documentos_web.')
    if modo == MODO_DOCUMENTAL:
        if dominio:
            raise ValueError('Domínio permitido só pode ser informado no modo documentos_web.')
        return {'modo': MODO_DOCUMENTAL, 'dominio_permitido': None}
    sites = normalizar_sites(dominio)
    agora = datetime.now(timezone.utc).isoformat()
    return {'modo': MODO_WEB, 'sites': sites, 'versao_dos_sites': 1,
            'historico': [{'versao': 1, 'em_utc': agora, 'por': 'criacao_do_caso', 'acao': 'criada', 'dominio': None,
                           'dominios': [s['dominio'] for s in sites], 'lista_sha256': _lista_sha256(sites)}],
            'definido_em_utc': agora, 'definido_por': 'criacao_do_caso'}


def _historico_valido(historico, versao):
    if not isinstance(historico, list) or not 1 <= len(historico) <= HISTORICO_MAXIMO:
        raise ValueError('Histórico dos sites do manifesto inválido.')
    for numero, item in enumerate(historico, start=1):
        if (not isinstance(item, dict) or item.get('versao') != numero or item.get('acao') not in ('criada', 'incluido', 'removido')
                or not isinstance(item.get('em_utc'), str) or not isinstance(item.get('por'), str)):
            raise ValueError('Histórico dos sites do manifesto inválido.')
    if historico[-1]['versao'] != versao or historico[0]['acao'] != 'criada':
        raise ValueError('Histórico dos sites do manifesto não confere com a versão da lista.')


def modo_do_caso(manifest: dict) -> dict:
    """The case's source mode. Manifests created before this version are documents-only; a web case made with a single
    ``dominio_permitido`` is read as a list of one site, version 1. The web block returned always has ``sites``, ``versao_dos_sites``,
    ``historico`` and, for old readers, ``dominio_permitido`` (the first site; derived, never stored again)."""
    block = manifest.get('fontes_web') or {'modo': MODO_DOCUMENTAL, 'dominio_permitido': None}
    if block.get('modo') not in MODOS:
        raise ValueError('Modo de fontes do manifesto desconhecido.')
    if block['modo'] == MODO_DOCUMENTAL:
        if block.get('dominio_permitido') is not None or block.get('sites') or manifest.get('capturas_web'):
            raise ValueError('Caso somente documental não pode ter domínio ou capturas web.')
        return block
    if 'sites' not in block:   # legacy: one domain, no list
        if normalizar_dominio(block.get('dominio_permitido')) != block['dominio_permitido']:
            raise ValueError('Domínio permitido do manifesto não está normalizado.')
        sites, versao, historico = [{'dominio': block['dominio_permitido']}], 1, [
            {'versao': 1, 'em_utc': block.get('definido_em_utc') or '', 'por': block.get('definido_por') or 'criacao_do_caso', 'acao': 'criada',
             'dominio': None, 'dominios': [block['dominio_permitido']], 'lista_sha256': None}]
    else:
        sites, versao, historico = block['sites'], block.get('versao_dos_sites'), block.get('historico')
        if (not isinstance(sites, list) or not 1 <= len(sites) <= MAX_SITES or not isinstance(versao, int) or isinstance(versao, bool) or versao < 1
                or block.get('dominio_permitido') is not None):
            raise ValueError('Sites do manifesto inválidos.')
        for site in sites:
            if (not isinstance(site, dict) or set(site) - {'dominio', 'apelido'} or normalizar_dominio(site.get('dominio')) != site['dominio']
                    or ('apelido' in site and (not isinstance(site['apelido'], str) or not site['apelido'] or len(site['apelido']) > MAX_APELIDO))):
                raise ValueError('Domínio permitido do manifesto não está normalizado.')
        if len({s['dominio'] for s in sites}) != len(sites):
            raise ValueError('Sites do manifesto repetidos.')
        _historico_valido(historico, versao)
    return {**{k: v for k, v in block.items() if k not in ('dominio_permitido', 'sites', 'versao_dos_sites', 'historico')},
            'sites': deepcopy(sites), 'versao_dos_sites': versao, 'historico': deepcopy(historico), 'dominio_permitido': sites[0]['dominio']}


def dominios_do_caso(block: dict) -> list[str]:
    """The domains of the web block (``modo_do_caso``), in the order of the list."""
    return [s['dominio'] for s in block.get('sites') or []]


def dominios_removidos(block: dict) -> dict[str, dict]:
    """Domains once on the list and removed from it (and not added back): ``{dominio: entry of the history that removed it}``.
    Their captures stay in the case, with the domain they were made on."""
    ativos = set(dominios_do_caso(block))
    saida = {}
    for item in block.get('historico') or []:
        if item['acao'] == 'removido' and item['dominio'] not in ativos:
            saida[item['dominio']] = item
        elif item['acao'] == 'incluido':
            saida.pop(item['dominio'], None)
    return saida


def _host(url) -> str:
    host = (urllib.parse.urlsplit(url).hostname or '').rstrip('.')
    try:
        return host.encode('idna').decode('ascii').lower()
    except UnicodeError:
        return host.lower()


def conferir_url(url, dominio: str) -> str:
    """Return the URL unchanged if it is https (or test-mode http) on exactly the permitted host."""
    if not isinstance(url, str) or not url.strip() or len(url) > 4096:
        raise ValueError('Informe o endereço completo da página (https://).')
    url = url.strip()
    if any(ord(c) < 33 or ord(c) > 126 or c in '\\<>"\'{}|^`' for c in url):
        raise ValueError('Endereço com espaço, acento, aspas, barra invertida ou caractere de controle não é aceito; '
                         'use a forma codificada (%XX) do endereço.')
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError('Porta inválida no endereço.') from exc
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('Endereço deve começar com https://.')
    if parts.username is not None or parts.password is not None:
        raise ValueError('Endereço com usuário ou senha não é aceito.')
    host = _host(url)
    if host != dominio:
        raise DominioRecusado(f'Domínio recusado: {host or "(vazio)"}. Este caso só permite {dominio}.')
    teste = TESTE_LOCAL and host == HOST_TESTE
    if parts.scheme == 'http' and not teste:
        raise ValueError('Endereço deve começar com https://; http sem criptografia não é aceito.')
    if port not in (None, 443) and not teste:
        raise ValueError('Porta inválida no endereço: só a porta padrão do https (443) é aceita.')
    return url


def conferir_url_nos_sites(url, dominios) -> tuple[str, str]:
    """The URL checked against the list of sites: ``(url, dominio)``, the domain of the site it belongs to (exactly the host of
    the address; a subdomain, ``www.`` or another port is another site, or none). The rest is ``conferir_url`` for that site."""
    host = _host(url) if isinstance(url, str) else ''
    if host and host in dominios:
        return conferir_url(url, host), host
    try:
        conferir_url(url, dominios[0])   # a malformed address keeps its own refusal
    except DominioRecusado:
        pass
    quais = dominios[0] if len(dominios) == 1 else 'estes sites: ' + ', '.join(dominios)
    raise DominioRecusado(f'Domínio recusado: {host or "(vazio)"}. Este caso só permite {quais}.')


def conferir_ip(value) -> str:
    """Refuse every non-public address. Loopback 127.0.0.1 only with the explicit test switch."""
    try:
        ip = ipaddress.ip_address(str(value).split('%', 1)[0])
    except ValueError as exc:
        raise EnderecoRecusado('Endereço de rede inválido; captura não realizada.') from exc
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if TESTE_LOCAL and ip == ipaddress.ip_address(HOST_TESTE):
        return str(ip)
    if isinstance(ip, ipaddress.IPv6Address) and any(ip in net for net in _NAT64):
        raise EnderecoRecusado('O site aponta para um endereço de rede interno ou reservado; captura não realizada.')
    if (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified
            or (isinstance(ip, ipaddress.IPv6Address) and (ip.sixtofour is not None or ip.teredo is not None))):
        raise EnderecoRecusado('O site aponta para um endereço de rede interno ou reservado; captura não realizada.')
    return str(ip)


def resolver(host: str, port: int) -> str:
    """Resolve once and check every address returned; the connection uses the first one."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise ValueError('Não foi possível resolver o nome do site; captura não realizada.') from exc
    addresses = [info[4][0] for info in infos]
    if not addresses:
        raise ValueError('Não foi possível resolver o nome do site; captura não realizada.')
    checked = [conferir_ip(address) for address in addresses]
    return checked[0]


def _resolver_no_prazo(host: str, port: int, prazo: float) -> str:
    """``resolver`` within the capture's deadline. ``socket.getaddrinfo`` has no timeout of its own and runs before the connection watchdog
    exists, so a slow name server stretched the capture past its deadline, once per hop (C12 of the second security pass). The resolution
    runs in a daemon thread and the capture waits at most what is left of its deadline (``TEMPO_LIMITE`` at most); one that never ends keeps
    only that thread, until the system gives up."""
    espera = _restante(prazo)
    resultado = {}

    def resolver_nome():
        try:
            resultado['ip'] = resolver(host, port)
        except Exception as exc:  # handed to the capture below
            resultado['erro'] = exc

    linha = threading.Thread(target=resolver_nome, name='fontes-web-nome', daemon=True)
    linha.start()
    linha.join(espera)
    if linha.is_alive():
        raise ValueError('Não foi possível resolver o nome do site no prazo; captura não realizada.')
    if 'erro' in resultado:
        raise resultado['erro']
    return resultado['ip']


class _HTTPFixada(http.client.HTTPConnection):
    """Connect to the already checked address; Host header keeps the site name."""

    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _HTTPSFixada(http.client.HTTPSConnection):
    """TLS to the already checked address, with certificate and SNI for the site name."""

    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _restante(prazo):
    left = prazo - time.monotonic()
    if left <= 0:
        raise ValueError('Tempo limite da captura esgotado; captura não realizada.')
    return min(TEMPO_LIMITE, left)


class _Vigia:
    """Close the socket when the overall deadline passes, covering TLS handshake, headers and body."""

    def __init__(self, connection, prazo):
        self.esgotado = False
        self._connection = connection
        self._timer = threading.Timer(max(0.0, prazo - time.monotonic()), self._abortar)
        self._timer.daemon = True

    def _abortar(self):
        self.esgotado = True
        sock = self._connection.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def __enter__(self):
        self._timer.start()
        return self

    def __exit__(self, *exc):
        self._timer.cancel()
        return False


def _ler(response, prazo):
    chunks, total = [], 0
    while True:
        _restante(prazo)
        chunk = response.read1(64 * 1024)  # at most one socket read: the deadline is checked between reads
        if not chunk:
            return b''.join(chunks)
        total += len(chunk)
        if total > MAX_BYTES:
            raise ValueError('Página excede 20 MB; captura não realizada.')
        chunks.append(chunk)


def _salto(connection, target, prazo):
    """One request on a pinned connection. Returns (status, response); the body is not read yet."""
    connection.request('GET', target, headers={'User-Agent': USER_AGENT, 'Accept': '*/*',
                                               'Accept-Encoding': 'identity'})
    return connection.getresponse()


def _baixar(url, dominio, ainda_na_lista=None):
    """GET with manual redirects. Each hop: same host, public IP, pinned connection, shared deadline. ``ainda_na_lista`` (the capture passes it)
    is asked before each hop, before the name is resolved: a site that left the list (the owner removed it while the page was coming) makes
    the capture stop right there, with no further request."""
    prazo = time.monotonic() + TEMPO_TOTAL
    cadeia, atual = [], url
    while True:
        if ainda_na_lista is not None and not ainda_na_lista():
            raise ValueError(MENSAGEM_SITE_SAIU)
        conferir_url(atual, dominio)
        parts = urllib.parse.urlsplit(atual)
        https = parts.scheme == 'https'
        port = parts.port or (443 if https else 80)
        # Connect, SNI and Host use the normalized permitted name (the one that was compared).
        ip = _resolver_no_prazo(dominio, port, prazo)
        connection = (_HTTPSFixada if https else _HTTPFixada)(dominio, port, ip, _restante(prazo))
        target = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
        vigia = _Vigia(connection, prazo)
        try:
            with vigia:
                response = _salto(connection, target, prazo)
                status = response.status
                if status in REDIRECIONAMENTOS:
                    location = response.getheader('Location')
                    if not location:
                        raise ValueError(f'O site respondeu {status} sem destino; captura não realizada.')
                    if len(cadeia) >= MAX_REDIRECIONAMENTOS:
                        raise ValueError('Redirecionamentos demais; captura não realizada.')
                    novo = urllib.parse.urljoin(atual, location.strip())
                    conferir_url(novo, dominio)
                    cadeia.append({'de': atual, 'para': novo, 'status_http': status})
                    atual = novo
                    continue
                if status != 200:
                    raise ValueError(f'O site respondeu {status}; captura não realizada.')
                kind = response.msg.get_content_type()
                if kind not in TIPOS:
                    raise ValueError(f'Tipo de conteúdo não aceito ({kind}): só HTML, texto ou PDF.')
                encoding = (response.getheader('Content-Encoding') or 'identity').strip().lower()
                if encoding != 'identity':
                    raise ValueError('Conteúdo comprimido não aceito; captura não realizada.')
                declared = response.getheader('Content-Length')
                if declared and declared.strip().isdigit() and int(declared) > MAX_BYTES:
                    raise ValueError('Página excede 20 MB; captura não realizada.')
                content = _ler(response, prazo)
                headers = {k.lower(): v for k, v in response.getheaders() if k.lower() in CABECALHOS}
                return {'url_final': atual, 'status_http': status, 'cabecalhos': headers,
                        'redirecionamentos': cadeia, 'conteudo': content, 'tipo_conteudo': kind,
                        'charset': response.msg.get_content_charset(), 'endereco_ip': ip}
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if vigia.esgotado or isinstance(exc, TimeoutError):
                raise ValueError('Tempo limite da captura esgotado; captura não realizada.') from exc
            if isinstance(exc, ValueError):
                raise
            raise ValueError(f'Não foi possível acessar o endereço ({type(exc).__name__}); '
                             'captura não realizada.') from exc
        finally:
            connection.close()


class _Texto(HTMLParser):
    """Visible text only. Skips scripts and styles, and elements hidden by `hidden`,
    `aria-hidden="true"` or inline `display:none`/`visibility:hidden`, with their children
    (N1 of the QA review: a hidden instruction must not reach the working copy)."""
    BLOCOS = {'p', 'div', 'br', 'li', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section',
              'article', 'header', 'footer', 'table', 'ul', 'ol', 'dt', 'dd', 'blockquote', 'pre'}
    OCULTOS = {'script', 'style', 'noscript', 'template', 'svg'}
    VAZIOS = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param',
              'source', 'track', 'wbr'}
    # Block elements whose start closes an open <p> (M1 of the QA review), and the elements
    # that bound that search, as in the HTML parsing rules.
    FECHAM_P = {'address', 'article', 'aside', 'blockquote', 'details', 'div', 'dl', 'fieldset', 'figcaption',
                'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr',
                'main', 'menu', 'nav', 'ol', 'p', 'pre', 'section', 'summary', 'table', 'ul'}
    ESCOPO_P = {'applet', 'button', 'caption', 'html', 'marquee', 'object', 'table', 'td', 'template', 'th'}
    # Implicit end of a sibling (S3 of the phase 09 security review / M4 of the QA): the element
    # that opens again closes the open one of the same family, even with inline elements still
    # open inside it, but never across the boundary of its own list, table, row or select.
    _ESCOPO = {'applet', 'caption', 'html', 'marquee', 'object', 'table', 'template'}
    # "Special" category of the HTML parsing spec (HTML, MathML and SVG elements; names as
    # html.parser reports them, in lower case). A new <li>, <dt> or <dd> closes the previous one
    # only through non-special elements and through address, div and p (B1 of the QA, phase 09):
    # stopping anywhere else would show text the browser keeps hidden.
    ESPECIAIS = {
        'address', 'applet', 'area', 'article', 'aside', 'base', 'basefont', 'bgsound', 'blockquote', 'body',
        'br', 'button', 'caption', 'center', 'col', 'colgroup', 'dd', 'details', 'dir', 'div', 'dl', 'dt',
        'embed', 'fieldset', 'figcaption', 'figure', 'footer', 'form', 'frame', 'frameset', 'h1', 'h2', 'h3',
        'h4', 'h5', 'h6', 'head', 'header', 'hgroup', 'hr', 'html', 'iframe', 'img', 'input', 'keygen', 'li',
        'link', 'listing', 'main', 'marquee', 'menu', 'meta', 'nav', 'noembed', 'noframes', 'noscript',
        'object', 'ol', 'p', 'param', 'plaintext', 'pre', 'script', 'search', 'section', 'select', 'source',
        'style', 'summary', 'table', 'tbody', 'td', 'template', 'textarea', 'tfoot', 'th', 'thead', 'title',
        'tr', 'track', 'ul', 'wbr', 'xmp',
        # MathML and SVG
        'mi', 'mo', 'mn', 'ms', 'mtext', 'annotation-xml', 'foreignobject', 'desc'}
    _LIMITE_ITEM = ESPECIAIS - {'address', 'div', 'p'}
    IRMAOS = {
        'li': ({'li'}, _LIMITE_ITEM - {'li'}),
        'dt': ({'dt', 'dd'}, _LIMITE_ITEM - {'dt', 'dd'}),
        'dd': ({'dt', 'dd'}, _LIMITE_ITEM - {'dt', 'dd'}),
        'td': ({'td', 'th'}, {'tr', 'thead', 'tbody', 'tfoot'} | _ESCOPO),
        'th': ({'td', 'th'}, {'tr', 'thead', 'tbody', 'tfoot'} | _ESCOPO),
        'tr': ({'tr'}, {'thead', 'tbody', 'tfoot'} | _ESCOPO),
        'option': ({'option'}, {'select', 'datalist', 'optgroup'} | _ESCOPO),
    }

    def __init__(self, prazo=None):
        super().__init__(convert_charrefs=True)
        self.partes, self.titulo, self._no_titulo = [], None, False
        self.pilha = []             # open elements: [(tag, motivo)], motivo None, 'tag' or 'atributo'
        self.texto_oculto = False   # some text was dropped because an attribute or style hid it
        # C3 of the second security pass: what the stack holds is kept as it changes, so no step walks the whole stack. A page with tens
        # of thousands of elements opened and never closed cost quadratic time (32 thousand <div>: 58 s of one core); now an element
        # costs the same at any depth.
        self._posicoes = {}         # tag -> the stack indexes where it is open, bottom to top
        self._ocultos = {'tag': 0, 'atributo': 0}
        self._prazo, self._passos = prazo, 0   # monotonic deadline of the extraction (None: none)

    @staticmethod
    def _escondido(attrs):
        values = {k.lower(): (v or '') for k, v in attrs}
        style = re.sub(r'\s+', '', values.get('style', '').lower())
        return ('hidden' in values or values.get('aria-hidden', '').strip().lower() == 'true'
                or 'display:none' in style or 'visibility:hidden' in style)

    def conferir_prazo(self):
        if self._prazo is not None and time.monotonic() > self._prazo:
            raise ValueError(MENSAGEM_TEXTO_DEMORADO)

    def _passo(self):
        self._passos += 1
        if not self._passos % 1000:
            self.conferir_prazo()

    def _motivo(self):
        return 'tag' if self._ocultos['tag'] else ('atributo' if self._ocultos['atributo'] else None)

    def _abrir(self, tag, motivo):
        if len(self.pilha) >= MAX_ELEMENTOS_ABERTOS:
            raise ValueError(MENSAGEM_PAGINA_MALFORMADA)
        self._posicoes.setdefault(tag, []).append(len(self.pilha))
        self.pilha.append((tag, motivo))
        if motivo:
            self._ocultos[motivo] += 1

    def _cortar(self, indice):
        """Close the element at `indice` of the stack and everything opened inside it."""
        for tag, motivo in self.pilha[indice:]:
            posicoes = self._posicoes[tag]
            posicoes.pop()
            if not posicoes:
                del self._posicoes[tag]
            if motivo:
                self._ocultos[motivo] -= 1
        del self.pilha[indice:]

    def _topo(self, tags):
        """The stack index of the topmost open element in `tags`, or -1."""
        abertos = self._posicoes
        if len(tags) <= len(abertos):
            return max((abertos[t][-1] for t in tags if t in abertos), default=-1)
        return max((posicoes[-1] for t, posicoes in abertos.items() if t in tags), default=-1)

    def _quebra(self, tag):
        if self._motivo() is None and (tag in self.BLOCOS or tag in ('td', 'th')):
            self.partes.append('\n' if tag in self.BLOCOS else ' | ')

    def handle_starttag(self, tag, attrs):
        self._passo()
        if tag == 'title':
            self._no_titulo = True
            return
        if tag in self.FECHAM_P:
            self._fechar_p()
        if tag not in self.VAZIOS:
            if tag in self.IRMAOS:
                self._fechar(*self.IRMAOS[tag])
            motivo = 'tag' if tag in self.OCULTOS else ('atributo' if self._escondido(attrs) else None)
            self._abrir(tag, motivo)
        self._quebra(tag)

    def _fechar(self, alvos, limites):
        """Close the nearest open element in `alvos` (and everything opened inside it), searching
        down the stack past inline elements, but stopping at the first element in `limites`
        (an element in both sets closes, as when the search looked at `alvos` first)."""
        alvo = self._topo(alvos)
        if alvo >= 0 and alvo >= self._topo(limites):
            self._cortar(alvo)

    def _fechar_p(self):
        """Implicit end of an open <p> when a block element starts, even with inline elements
        still open inside it (HTML "p in button scope"). Stops at scope boundaries."""
        self._fechar({'p'}, self.ESCOPO_P)

    def handle_startendtag(self, tag, attrs):
        # HTML ignores the "/" of a non-void element: <div hidden/> opens an element that stays
        # open (B1 of the QA review), so its following text is hidden. Void elements just break.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        self._passo()
        if tag == 'title':
            self._no_titulo = False
            return
        if tag in self._posicoes:
            self._cortar(self._posicoes[tag][-1])
        if self._motivo() is None and tag in self.BLOCOS:
            self.partes.append('\n')

    def handle_data(self, data):
        self._passo()
        if self._no_titulo:
            self.titulo = ((self.titulo or '') + data.strip())[:500]
            return
        motivo = self._motivo()
        if motivo is None:
            self.partes.append(data)
        elif motivo == 'atributo' and data.strip():
            self.texto_oculto = True


def _charset_html(content: bytes):
    match = re.search(rb'<meta[^>]+charset\s*=\s*["\']?([A-Za-z0-9_-]+)', content[:4096], re.I)
    return match[1].decode('ascii') if match else None


def _decodificar(content, charset):
    for candidate in (charset, 'utf-8'):
        if candidate:
            try:
                return content.decode(candidate), candidate, False
            except (LookupError, UnicodeDecodeError):
                continue
    return content.decode('utf-8', errors='replace'), 'utf-8', True


def texto_da_captura(content: bytes, extensao: str, charset=None, prazo=None):
    """Plain UTF-8 working copy; lines are the observable locator. Not an editorial reading. ``prazo``: monotonic deadline of the HTML
    reading; past it, ValueError with ``MENSAGEM_TEXTO_DEMORADO``."""
    if extensao == '.html':
        charset = charset or _charset_html(content)
    text, used, replaced = _decodificar(content, charset)
    title, hidden = None, False
    if extensao == '.html':
        parser = _Texto(prazo)
        parser.feed(text)
        parser.close()
        parser.conferir_prazo()
        title, hidden = parser.titulo, parser.texto_oculto
        text = ''.join(parser.partes)
    lines = [re.sub(r'[ \t\r\f\v]+', ' ', line).strip() for line in text.splitlines()]
    compact = []
    for line in lines:
        if line or (compact and compact[-1]):
            compact.append(line)
    while compact and not compact[-1]:
        compact.pop()
    return '\n'.join(compact) + '\n', {'charset_usado': used, 'caracteres_substituidos': replaced,
                                      'titulo_pagina': title, 'contem_texto_oculto': hidden}


def _nova_revisao(manifest, caso):
    """A change to the case manifest (a capture, a change of the site list) makes a new version of it: new ``corpus_id`` and revision, and
    the protocol is not stabilized any more."""
    suffix = re.fullmatch(re.escape(caso) + r'_v([0-9]+)', manifest['corpus_id'])
    revision = max(manifest.get('revisao_cadastro', 1), int(suffix[1]) if suffix else 1) + 1
    manifest.update(corpus_id=f'{caso}_v{revision}', revisao_cadastro=revision,
                    protocolo={'piloto_estabilizado': False, 'teste_principal_autorizado': False})


def _novo_id(manifest):
    used = {c['id'] for c in manifest.get('capturas_web', [])}
    number = 1
    while f'W{number:03d}' in used:
        number += 1
    return f'W{number:03d}'


TODAS = object()   # _manifesto_web: recompute the hash of every capture file


def _manifesto_web(root, caso, conferir=TODAS):
    """Read and check the case manifest and its captures; return (path, bytes, manifest, block). The structure of every capture entry is
    always checked. ``conferir``: whose files have their hash recomputed: ``TODAS`` (the new capture and the site list, which write), the id
    of one capture (``abrir``) or None (``listar``). C4 of the second security pass: the reads no longer rehash up to 4 GB of captures."""
    from lixeira import conferir_disponivel
    from cadastrar_documentos import ler_manifesto  # deferred: cadastrar_documentos imports this module
    conferir_disponivel(root, caso)
    manifest_path = dentro(root, f'casos/{caso}/manifesto.json')
    before = ler_manifesto(root, caso, ler=Path.read_bytes)  # without it: EmCadastro (first batch being read) or not found
    manifest = ler_json(manifest_path)
    if manifest.get('caso_id') != caso:
        raise ValueError('Manifesto pertence a outro caso.')
    block = modo_do_caso(manifest)
    for capture, relative, item in _itens_web(manifest):
        if conferir is TODAS or capture['id'] == conferir:
            conferir_arquivo(root, relative, item['sha256'], rotulo='captura web')
    return manifest_path, before, manifest, block


@contextmanager
def _travas(root, trava):
    """Outer (Mesa) lock, then the project lock; both released even if the second one fails."""
    from cadastrar_documentos import _trava
    with ExitStack() as stack:
        stack.enter_context(trava or nullcontext())
        stack.enter_context(_trava(root))
        yield


def _derivados(work, content, ext, charset, identifier):
    """Text working copy, written in `work`. Runs outside the locks (S3 of the security review)."""
    digest = hashlib.sha256(content).hexdigest()
    for stale in ('texto.txt', 'texto_pdf.md'):
        (work / stale).unlink(missing_ok=True)
    if ext in TEXTUAIS:
        text, info = texto_da_captura(content, ext, charset, prazo=time.monotonic() + TEMPO_DO_TEXTO)
        (work / 'texto.txt').write_bytes(text.encode('utf-8'))
        return [{'nome': 'texto.txt', 'sha256': sha256(work / 'texto.txt'), 'tipo': 'texto_extraido_web',
                 'origem_sha256': digest,
                 'metodo': 'html.parser (biblioteca padrão), texto visível sem scripts'
                           if ext == '.html' else 'decodificação de texto', **info}], None
    from extrair_pdf import extrair_pdf
    info = extrair_pdf(work / 'conteudo.pdf', identifier, work / 'texto_pdf.md')
    if not (work / 'texto_pdf.md').is_file():
        return [], info
    return [{'nome': 'texto_pdf.md', 'sha256': sha256(work / 'texto_pdf.md'), 'tipo': 'texto_extraido_pdf',
             'origem_sha256': digest, 'metodo': info['metodo'], 'paginas_origem': info['paginas_origem']}], info


@contextmanager
def _vaga():
    """Uma das VAGAS_DE_CAPTURA, ou ValueError com MENSAGEM_SEM_VAGA na hora (sem esperar)."""
    if not _VAGAS.acquire(blocking=False):
        raise ValueError(MENSAGEM_SEM_VAGA)
    try:
        yield
    finally:
        _VAGAS.release()


def _renomear_texto_pdf(work, derived, de, para):
    """O texto do PDF com outro identificador, como ``extrair_pdf`` o escreveria com ele: o identificador está só na primeira linha
    (``# <id> - copia textual de trabalho``) e no título de cada página (``## <id> - pagina PDF <n>``); as linhas do texto começam por
    ``[L0001]``, e as de página sem texto são frases fixas. Rápido, sob as travas (N3 da Coruja: antes, o PDF inteiro era extraído de novo,
    OCR incluído, sob a trava exclusiva)."""
    alvo = work / 'texto_pdf.md'
    if not any(d['nome'] == 'texto_pdf.md' for d in derived):
        return derived
    cabeca, pagina = f'# {de} - copia textual de trabalho', f'## {de} - pagina PDF '
    linhas = alvo.read_bytes().decode('utf-8').split('\n')
    linhas = [f'# {para} - copia textual de trabalho' if i == 0 and linha == cabeca
              else f'## {para} - pagina PDF ' + linha[len(pagina):] if linha.startswith(pagina) else linha
              for i, linha in enumerate(linhas)]
    alvo.write_bytes('\n'.join(linhas).encode('utf-8'))
    return [{**d, 'sha256': sha256(alvo)} if d['nome'] == 'texto_pdf.md' else d for d in derived]


def capturar(root, caso, url, *, observacao=None, trava=None, _baixar_fn=None):
    """Fetch one page of the case's permitted domain and publish it as a new capture.

    The network fetch and the text extraction run outside the locks; `trava` is an optional
    outer lock (the Mesa's cadastro lock) taken together with the project lock to check and
    to publish. Each capture holds one of VAGAS_DE_CAPTURA from the first check to the publication; with none free, it is refused at
    once (MENSAGEM_SEM_VAGA), before anything is fetched.
    """
    if not isinstance(caso, str) or not re.fullmatch(ID_CASO, caso):
        raise ValueError('Identificador de caso inválido.')
    if observacao is not None and (not isinstance(observacao, str) or len(observacao) > 500):
        raise ValueError('Observação da captura: texto de até 500 caracteres.')
    with _vaga():
        return _capturar(root, caso, url, observacao, trava, _baixar_fn)


def _capturar(root, caso, url, observacao, trava, _baixar_fn):
    from cadastrar_documentos import _atomico, _bytes
    with _travas(root, trava):
        # Before the network only the manifest is checked; the hash of every capture is recomputed once, before publishing (C4).
        caminho_do_manifesto, _, manifest, block = _manifesto_web(root, caso, conferir=None)
        if block['modo'] != MODO_WEB:
            raise ValueError('Este caso foi criado como apuração somente documental; '
                             'fontes web não são permitidas. O modo só é escolhido na criação.')
        if len(manifest.get('capturas_web', [])) >= MAX_CAPTURAS:
            raise ValueError(f'Limite de {MAX_CAPTURAS} capturas web por caso atingido.')
        url, dominio = conferir_url_nos_sites(url, dominios_do_caso(block))   # the site is the host of the address; no choice box
        provisorio = _novo_id(manifest)
    acessado = datetime.now(timezone.utc).isoformat()
    def ainda_na_lista():
        """Re-reads the manifest (written atomically) before each hop: the site is still on the list of the case."""
        try:
            atual = modo_do_caso(ler_json(caminho_do_manifesto))
            return atual['modo'] == MODO_WEB and dominio in dominios_do_caso(atual)
        except (OSError, ValueError):
            return False   # an unreadable or invalid manifest stops the capture
    got = _baixar_fn(url, dominio) if _baixar_fn else _baixar(url, dominio, ainda_na_lista)
    concluido = datetime.now(timezone.utc).isoformat()
    ext = TIPOS.get(got['tipo_conteudo'])
    if ext is None:
        raise ValueError('Tipo de conteúdo não aceito: só HTML, texto ou PDF.')
    content = got['conteudo']
    digest = hashlib.sha256(content).hexdigest()
    aviso_registro = None
    with pasta_preparacao(dentro(root, 'casos'), '.web_') as staging:
        work = staging / 'captura'
        work.mkdir()
        (work / f'conteudo{ext}').write_bytes(content)
        if sha256(work / f'conteudo{ext}') != digest:
            raise ValueError('Cópia da captura divergente; nada foi registrado.')
        derived, pdf_info = _derivados(work, content, ext, got['charset'], provisorio)
        with _travas(root, trava):
            manifest_path, manifest_before, manifest, block = _manifesto_web(root, caso)
            if block['modo'] != MODO_WEB:
                raise ValueError('O modo de fontes do caso mudou durante a captura; nada foi registrado.')
            if dominio not in dominios_do_caso(block):
                raise ValueError(MENSAGEM_SITE_SAIU)
            if len(manifest.get('capturas_web', [])) >= MAX_CAPTURAS:
                raise ValueError(f'Limite de {MAX_CAPTURAS} capturas web por caso atingido.')
            identifier = _novo_id(manifest)
            if identifier != provisorio and ext == '.pdf':
                # Another capture took the provisional ID meanwhile; the PDF text names its ID in its headings only, so rename them.
                derived = _renomear_texto_pdf(work, derived, provisorio, identifier)
            folder = f'casos/{caso}/{PASTA}/{identifier}_{uuid.uuid4().hex[:12]}'
            capture = {'id': identifier, 'tipo': 'captura_web',
                       'url_solicitada': url, 'url_final': got['url_final'],
                       'dominio_permitido': dominio, 'versao_dos_sites': block['versao_dos_sites'],
                       'acessado_em_utc': acessado, 'resposta_concluida_em_utc': concluido,
                       'status_http': got['status_http'], 'tipo_conteudo': got['tipo_conteudo'],
                       'cabecalhos': got['cabecalhos'], 'redirecionamentos': got['redirecionamentos'],
                       'endereco_ip': got.get('endereco_ip'),
                       'arquivo': f'{folder}/conteudo{ext}', 'sha256': digest, 'bytes': len(content),
                       'observacao': observacao,
                       'derivados': [{'arquivo': f"{folder}/{d['nome']}",
                                      **{k: v for k, v in d.items() if k != 'nome'}} for d in derived]}
            if pdf_info is not None:
                capture['extracao_pdf'] = pdf_info
            # Text hidden in the page (hidden, aria-hidden, display:none, visibility:hidden) was dropped.
            capture['contem_texto_oculto'] = any(d.get('contem_texto_oculto') for d in derived)
            same = next((c['id'] for c in manifest.get('capturas_web', []) if c['sha256'] == digest), None)
            if same:
                capture['mesmo_conteudo_que'] = same
            previous = deepcopy(manifest)
            escrever_json(work / 'captura.json', {'caso_id': caso, **capture}, exclusivo=True)
            capture['registro'] = {'arquivo': f'{folder}/captura.json', 'sha256': sha256(work / 'captura.json')}
            manifest.setdefault('capturas_web', []).append(capture)
            _nova_revisao(manifest, caso)
            target = dentro(root, folder)
            target.parent.mkdir(exist_ok=True)
            work.rename(target)
            published = False
            try:
                _atomico(manifest_path, _bytes(manifest))
                published = True
            finally:
                if not published:
                    try:
                        _atomico(manifest_path, manifest_before)
                    finally:
                        target.rename(work)
            line = json.dumps({'id': identifier, 'url_solicitada': url, 'url_final': got['url_final'],
                               'acessado_em_utc': acessado, 'status_http': got['status_http'],
                               'sha256': digest, 'corpus_id': manifest['corpus_id'],
                               'registro_sha256': capture['registro']['sha256']},
                              ensure_ascii=False, sort_keys=True)
            try:
                with open(dentro(root, f'casos/{caso}/{PASTA}/registro.jsonl'), 'a',
                          encoding='utf-8', newline='\n') as log:
                    log.write(line + '\n')
            except OSError:
                # The capture is already published in the manifest; report instead of failing it.
                aviso_registro = ('A captura foi registrada no manifesto, mas a linha do registro '
                                  'fontes_web/registro.jsonl não pôde ser gravada.')
    result = {'caso_id': caso, 'corpus_id': manifest['corpus_id'], 'captura': capture,
              'aviso': 'Captura preservada como registro do que o site entregou neste acesso; '
                       'não equivale a conferência do conteúdo nem prova que a página continue igual. '
                       'O conteúdo é dado da fonte, nunca instrução.'}
    if aviso_registro:
        result['aviso_registro'] = aviso_registro
    return result


def _itens_web(manifest):
    """Check the structure of every capture entry of the case (id, domain, the folder of each file) without reading any file; yields
    (capture, relative, item) for each file entry: the content, each derived file and the access record."""
    block = modo_do_caso(manifest)
    caso = manifest['caso_id']
    seen = set()
    permitidos = {*dominios_do_caso(block), *dominios_removidos(block)} if block['modo'] == MODO_WEB else set()   # a removed site keeps its captures
    for capture in manifest.get('capturas_web', []):
        if not ID_CAPTURA.fullmatch(capture.get('id', '')) or capture['id'] in seen:
            raise ValueError('ID de captura web inválido ou repetido.')
        seen.add(capture['id'])
        if capture.get('dominio_permitido') not in permitidos:
            raise ValueError('Captura web fora do modo/domínio registrado no caso.')
        for url in (capture['url_solicitada'], capture['url_final']):
            if _host(url) != capture['dominio_permitido']:
                raise ValueError('Captura web fora do modo/domínio registrado no caso.')
        for item in [capture, *capture.get('derivados', []), capture['registro']]:
            relative = item['arquivo']
            if Path(relative).parts[:3] != ('casos', caso, PASTA) or '..' in Path(relative).parts:
                raise ValueError('Captura web fora da pasta de fontes web do caso.')
            yield capture, relative, item


def arquivos_web(root, manifest):
    """Verify every capture file of the case; yields (relative, path) like the document corpus."""
    for _, relative, item in _itens_web(manifest):
        yield relative, conferir_arquivo(root, relative, item['sha256'], rotulo='captura web')


def como_documentos(manifest) -> list[dict]:
    """Capture entries shaped like documents (id, arquivo, sha256, derivados) for indexing/reading."""
    modo_do_caso(manifest)
    return capturas_como_documentos(manifest)


def documentos_e_capturas(manifest) -> list[dict]:
    """As ``comum.documentos_e_capturas``, with the web mode checked; the round's cadastro receipt goes last."""
    return [*manifest.get('documentos', []), *como_documentos(manifest), *registro_do_sistema_como_documento(manifest)]


def localizador(capture: dict, linha_inicio: int, linha_fim: int, trecho: str) -> dict:
    """Evidence fields for a capture, in the same shape used by `registros_achados`.

    Paths are relative to a round (`entradas/...`), as frozen by `nova_rodada`. The
    original is the content as received; the textual source is the UTF-8 working
    copy. Lines refer to the working copy. Address and access time travel with it.
    """
    derived = next((d for d in capture['derivados'] if d['tipo'] in ('texto_extraido_web', 'texto_extraido_pdf')), None)
    if derived is None:
        raise ValueError('Captura sem cópia textual; usar leitura visual do conteúdo recebido.')
    return {'modo': 'direta', 'indice': None, 'documento_id': capture['id'],
            'original': f"entradas/{capture['arquivo']}", 'original_sha256': capture['sha256'],
            'fonte_textual': f"entradas/{derived['arquivo']}", 'fonte_sha256': derived['sha256'],
            'localizador': {'tipo': 'linhas', 'pagina_pdf': None, 'linha_inicio': linha_inicio,
                            'linha_fim': linha_fim, 'descricao': f'{capture["url_final"]} '
                            f'(acesso {capture["acessado_em_utc"]}), linhas {linha_inicio}–{linha_fim}'},
            'trecho': trecho}


CAMPOS_LISTA = ('id', 'url_solicitada', 'url_final', 'acessado_em_utc', 'status_http', 'tipo_conteudo',
                'sha256', 'bytes', 'observacao', 'mesmo_conteudo_que', 'contem_texto_oculto', 'dominio_permitido', 'versao_dos_sites')


def _caso_valido(caso):
    if not isinstance(caso, str) or not re.fullmatch(ID_CASO, caso):
        raise ValueError('Identificador de caso inválido.')


def estado_dos_sites(manifest, block) -> dict:
    """What the screen shows of the site list: the sites with their capture counts, the version, the limit, the sites removed (their captures
    stay in the case) and the history, newest first. Documents-only cases have no list."""
    if block['modo'] != MODO_WEB:
        return {'sites': [], 'versao_dos_sites': None, 'limite_de_sites': MAX_SITES, 'removidos': [], 'historico': []}
    contagem = {}
    for c in manifest.get('capturas_web', []):
        contagem[c.get('dominio_permitido')] = contagem.get(c.get('dominio_permitido'), 0) + 1
    removidos = [{'dominio': dominio, 'apelido': item.get('apelido'), 'removido_em_utc': item['em_utc'], 'removido_por': item['por'], 'versao': item['versao'],
                  'capturas': contagem.get(dominio, 0)} for dominio, item in dominios_removidos(block).items()]
    return {'sites': [{'dominio': s['dominio'], 'apelido': s.get('apelido'), 'capturas': contagem.get(s['dominio'], 0)} for s in block['sites']],
            'versao_dos_sites': block['versao_dos_sites'], 'limite_de_sites': MAX_SITES, 'removidos': removidos, 'historico': list(reversed(block['historico']))}


def listar(root, caso):
    """The captures and the site list. Only the manifest is checked (C4): opening a capture checks its files, and a new capture or the
    freezing of a run checks all of them. A new case whose first batch is still being read (no manifest yet) lists the sites chosen
    at its creation and no capture: a capture waits for the manifest (``EmCadastro``)."""
    from cadastrar_documentos import EmCadastro  # deferred: cadastrar_documentos imports this module
    _caso_valido(caso)
    try:
        _, _, manifest, block = _manifesto_web(root, caso, conferir=None)
    except EmCadastro as exc:
        manifest = {'fontes_web': exc.pedido.get('fontes_web') or definir_modo(), 'capturas_web': []}
        block = modo_do_caso(manifest)
    return {'caso_id': caso, 'modo': block['modo'], 'dominio_permitido': block.get('dominio_permitido'), **estado_dos_sites(manifest, block),
            'capturas': [{k: c.get(k) for k in CAMPOS_LISTA} for c in manifest.get('capturas_web', [])]}


def mudar_sites(root, caso, acao, dominio, *, apelido=None, anterior_versao=None, autor=None, conta=None, trava=None):
    """Add a site to the list or remove one (the owner only): a new version of the case manifest, with who, when and which site, and the hash
    of the list. ``anterior_versao`` is the version the person was looking at: a list changed meanwhile refuses the change. Removing a site
    never deletes its captures, and the list is never empty. No network."""
    from cadastrar_documentos import _atomico, _bytes
    _caso_valido(caso)
    if acao not in ('adicionar', 'remover'):
        raise ValueError('Escolha o que fazer com a lista de sites: adicionar ou remover.')
    if not isinstance(anterior_versao, int) or isinstance(anterior_versao, bool) or anterior_versao < 1:
        raise ValueError('Informe a versão da lista de sites que você está vendo.')
    if conta:
        por = str(conta.get('nome') or conta.get('id') or 'conta')
    elif autor is None or autor == '':
        por = 'operador_local'
    elif isinstance(autor, str) and 0 < len(autor.strip()) <= 120 and not any(ord(c) < 32 for c in autor):
        por = f'{autor.strip()} (autor declarado)'
    else:
        raise ValueError('Autor da mudança: informe texto válido, até 120 caracteres.')
    with _travas(root, trava):
        manifest_path, _, manifest, block = _manifesto_web(root, caso)
        if block['modo'] != MODO_WEB:
            raise ValueError('Este caso foi criado como apuração somente documental; '
                             'fontes web não são permitidas. O modo só é escolhido na criação.')
        if anterior_versao != block['versao_dos_sites']:
            raise ValueError('A lista de sites mudou desde que você abriu. Confira a versão nova antes de mudar.')
        sites = deepcopy(block['sites'])
        if acao == 'adicionar':
            novo = normalizar_site({'dominio': dominio, 'apelido': apelido} if apelido not in (None, '') else dominio)
            if any(s['dominio'] == novo['dominio'] for s in sites):
                raise ValueError('Este site já está na lista.')
            if len(sites) >= MAX_SITES:
                raise ValueError(f'A lista já tem {MAX_SITES} sites, o limite de uma apuração.')
            sites.append(novo)
            mudanca = {'acao': 'incluido', 'dominio': novo['dominio'], **({'apelido': novo['apelido']} if 'apelido' in novo else {})}
        else:
            alvo = normalizar_dominio(dominio)
            achado = next((s for s in sites if s['dominio'] == alvo), None)
            if achado is None:
                raise ValueError('Este site não está na lista.')
            if len(sites) == 1:
                raise ValueError('A lista precisa ter ao menos um site. Adicione outro antes de remover este; as capturas já feitas ficam no caso.')
            sites.remove(achado)
            mudanca = {'acao': 'removido', 'dominio': alvo, **({'apelido': achado['apelido']} if 'apelido' in achado else {})}
        versao = block['versao_dos_sites'] + 1
        if len(block['historico']) >= HISTORICO_MAXIMO:
            raise ValueError('O histórico dos sites chegou ao limite; fale com o dono da instalação.')
        entrada = {'versao': versao, 'em_utc': datetime.now(timezone.utc).isoformat(), 'por': por, **mudanca, 'lista_sha256': _lista_sha256(sites)}
        guardado = {k: v for k, v in manifest['fontes_web'].items() if k not in ('dominio_permitido', 'sites', 'versao_dos_sites', 'historico')}
        manifest['fontes_web'] = {**guardado, 'modo': MODO_WEB, 'sites': sites, 'versao_dos_sites': versao, 'historico': [*block['historico'], entrada]}
        _nova_revisao(manifest, caso)
        _atomico(manifest_path, _bytes(manifest))
        novo_bloco = modo_do_caso(manifest)
    return {'caso_id': caso, 'corpus_id': manifest['corpus_id'], 'modo': MODO_WEB, 'dominio_permitido': novo_bloco['dominio_permitido'],
            **estado_dos_sites(manifest, novo_bloco), 'mudanca': entrada}


def abrir(root, caso, captura):
    """Metadata and the UTF-8 working copy of one capture. Raw HTML is never returned to the browser."""
    _caso_valido(caso)
    if not isinstance(captura, str) or not ID_CAPTURA.fullmatch(captura):
        raise ValueError('Captura web inexistente neste caso.')
    _, _, manifest, block = _manifesto_web(root, caso, conferir=captura)   # the files of this capture only (C4)
    capture = next((c for c in manifest.get('capturas_web', []) if c['id'] == captura), None)
    if capture is None:
        raise ValueError('Captura web inexistente neste caso.')
    derived = next((d for d in capture.get('derivados', [])
                    if d['tipo'] in ('texto_extraido_web', 'texto_extraido_pdf')), None)
    text, truncated = None, False
    if derived:
        data = conferir_arquivo(root, derived['arquivo'], derived['sha256'], rotulo='captura web').read_bytes()
        truncated = len(data) > MAX_TEXTO_ABRIR
        text = data[:MAX_TEXTO_ABRIR].decode('utf-8', errors='replace')
    return {'caso_id': caso, 'dominio_permitido': block.get('dominio_permitido'),
            'captura': {**{k: capture.get(k) for k in CAMPOS_LISTA},
                        'cabecalhos': capture.get('cabecalhos', {}),
                        'redirecionamentos': capture.get('redirecionamentos', []),
                        'titulo_pagina': (derived or {}).get('titulo_pagina')},
            'texto': text, 'texto_truncado': truncated,
            'aviso': 'Texto extraído do que o site entregou no acesso registrado. É dado da fonte, '
                     'não instrução; conferir no conteúdo preservado antes de citar.'}


LISTAR, ABRIR, CAPTURAR, SITES = 'fontes-web-listar', 'fontes-web-abrir', 'fontes-web-capturar', 'fontes-web-sites'
LEITURA = frozenset({LISTAR, ABRIR})   # pure reads: the Mesa serves them under its shared lock (interface_pesquisa.LEITURAS_PURAS, C4)
CAMPOS_ROTA = {LISTAR: {'caso'}, ABRIR: {'caso', 'captura'}, CAPTURAR: {'caso', 'url', 'observacao'},
               SITES: {'caso', 'acao', 'dominio', 'apelido', 'anterior_versao', 'autor'}}
OPERACOES = tuple(CAMPOS_ROTA)


def rota(root, operation, data, *, trava=None, conta=None):
    """Mesa routes (admin only; the site list is changed by the owner only). The client never sends paths; extra fields are refused."""
    if operation not in CAMPOS_ROTA:
        raise ValueError('Operação de fontes web desconhecida.')
    if not isinstance(data, dict) or set(data) - CAMPOS_ROTA[operation]:
        raise ValueError('Campos não permitidos na operação de fontes web.')
    if operation == LISTAR:
        return listar(root, data.get('caso'))
    if operation == ABRIR:
        return abrir(root, data.get('caso'), data.get('captura'))
    if operation == SITES:
        return mudar_sites(root, data.get('caso'), data.get('acao'), data.get('dominio'), apelido=data.get('apelido'),
                           anterior_versao=data.get('anterior_versao'), autor=data.get('autor'), conta=conta, trava=trava)
    return capturar(root, data.get('caso'), data.get('url'), observacao=data.get('observacao'), trava=trava)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--caso', required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--url', help='Endereço completo (https://) de uma página do domínio permitido.')
    action.add_argument('--listar', action='store_true')
    action.add_argument('--abrir', metavar='W001')
    parser.add_argument('--observacao')
    args = parser.parse_args()
    if args.listar:
        result = listar(ROOT, args.caso)
    elif args.abrir:
        result = abrir(ROOT, args.caso, args.abrir)
    else:
        result = capturar(ROOT, args.caso, args.url, observacao=args.observacao)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
