"""Livro de registros do caso (P66): quem guarda o último evento de cada histórico.

O evento N de um histórico guarda o hash dos bytes do N-1, mas ninguém guarda o último (nem o único): trocá-lo por um valor válido, retirá-lo ou
apagar a pasta do registro passa sem aviso (``.maestro/equipe/LEVANTAMENTO_ANCORA_DO_HISTORICO.md``). Este módulo é o livro que fecha isso: um arquivo
``casos/<caso>/livro/livro.jsonl`` que só recebe linhas no fim. O plano é ``.maestro/equipe/PLANO_LIVRO_DE_REGISTROS_V3.md``.

**Linha.** Um JSON por linha, chaves ordenadas: ``n`` (número da linha, de 1), ``tipo``, ``em`` (UTC), ``a`` (sha256 da linha anterior, sem o ``\\n``;
``null`` na primeira) e os campos do tipo. **Nunca** há nome, conteúdo, ``documento_id`` nem marca de proteção: só coleção (``c``), id do registro
(``r``), sequência (``s``) e o hash do arquivo do evento (``h``).

- ``intencao``  (c, r, s, h): «vou gravar o evento s do registro r, cujo arquivo tem o hash h». Vem **antes** do rename do evento.
- ``confirmacao`` (de): o evento da intenção ``de`` está no lugar. Vem **depois** do rename.
- ``abandono`` (de, por): a intenção ``de`` não virou evento. ``por``: ``gravacao`` (a falha foi vista na própria chamada), ``partida``,
  ``pessoa`` (uma nova gravação humana do mesmo registro) ou ``operador``.

**Nada de texto livre (B4).** A coleção (``c``) é um dos nomes fechados de ``COLECOES`` (ou um mecanismo registrado); o id do registro (``r``) é o formato da
coleção dele (a letra de ``PREFIXOS`` e 32 hexadecimais, ou o formato que o mecanismo registrou); ``por`` é um código (``POR``; na ativação, ``ATIVADORES``);
o motivo de um ato do operador (``razao``) é um código de
``RAZOES``; ``em`` é uma data UTC completa e válida. Nome de pessoa, de fonte ou de arquivo e frase digitada **não cabem**: o livro recusa a linha. A razão
em palavras de quem opera fica fora do livro.
- ``ativacao`` (por, registros, conjunto), ``atestado`` (c, r, s, h), ``reconciliacao`` (c, r, s, h, por): o que o commit 3 usa; o núcleo já os lê.
  O ``atestado`` é o retrato da ativação: só vale **antes** da linha de ``ativacao`` (que fecha o conjunto), nunca sobre um registro com gravação pendente
  e só para uma sequência **maior** que a que o livro já viu: nunca troca nem encurta um registro. Depois da ativação, só a ``reconciliacao`` (operador)
  acrescenta o que o livro não viu, e também só para uma sequência maior; ela fica numa lista própria (``Livro.reconciliacoes``) e aparece em ``verificar``.

**Duas fases.** Evento sumido **com** confirmação é adulteração. Intenção sem confirmação e sem evento é queda antes do rename. Intenção com evento
que bate é queda depois do rename. Quem resolve a pendência decide pela política do mecanismo (``resolver_pendencias``, ``encerrar_pendencia``);
o núcleo só grava o fato, sempre visível.

**Trava e queda.** Uma trava do sistema operacional sobre ``livro/.livro.trava`` (``flock``; ``msvcrt.locking`` no Windows), que nunca é apagado: o
sistema a solta quando o processo morre. Cada linha é gravada com um ``write`` só (modo append) e ``fsync``. Uma cauda sem ``\\n`` (queda no meio da
linha) não conta: a próxima gravação a descarta, sob a trava. Cadeia quebrada: o livro não aceita mais linhas até o operador agir.

**Leitura.** O livro é lido inteiro e o sha256 do conteúdo é comparado com o que este processo guarda da última cadeia que ele próprio verificou:
igual reaproveita o mapa; o mesmo prefixo com linhas a mais lê só o fim; qualquer outra coisa (inclusive troca com o mesmo tamanho e o mesmo mtime)
é ``livro_reescrito``, e o mapa em memória segue como a referência.

**Conferência.** ``conferir`` cruza o livro com o disco, por mecanismo registrado (``registrar_mecanismo``): registro sumido, evento retirado,
evento diferente, evento sem linha, registro sem linha e pendências.

**O que o livro não impede (limites que o PDF diz com estas palavras).** (1) O fim do livro **cortado** junto com os últimos registros não se percebe: a
cadeia não guarda o que veio depois do último elo. (2) O livro **reescrito**: quem tem o disco e recalcula a cadeia inteira (o campo ``a`` de cada linha)
deixa um livro consistente, que outro processo lê sem estranhar. Num caso ativado a ficha (``livro_ativacao``) prende **só a linha de ativação** (o hash dela
cobre as linhas até ela, não as que vêm depois) e a ``ponta`` que ela guarda é gravada e **nunca conferida**: o livro reescrito a partir da linha seguinte à
ativação não é percebido, e o reescrito antes dela só se a ficha não for refeita junto. Quem reescreve também a ficha e o livro, e reinicia, faz o sistema aceitar
o que está no disco como ponto de partida; o mesmo vale se ``casos/<caso>`` sair do lugar por um instante, com uma leitura no meio: o processo esquece a cadeia
(``_carregar`` descarta o cache de um caso que não existe), o que equivale a reiniciar. Mais barato que reescrever: apagar à mão a ficha de uma apuração e o
registro da primeira passada (``ajustes/livro.json``) faz o livro deixar de valer para ela na resposta seguinte, sem reiniciar e sem calcular hash nenhum (ela volta
a ``inativo``, como antes do livro); as outras, com ficha, seguem ativas. O log avisa (C7 da segunda passada da Tranca), e a subida seguinte refaz a primeira
passada: com o livro no lugar, a ficha volta a ser a da linha de ativação que ele tinha; sem ele, o disco vira o ponto de partida, e o que denuncia é a data de
ativação daquela apuração, mais nova que a das outras. (3) Uma linha de ``reconciliacao`` acrescentada à mão, com a sequência
seguinte, é aceita como a do operador: o livro a **mostra**, não a distingue. Ela legaliza o acréscimo, não a troca: o evento que o livro tinha visto antes
de cada reconciliação continua conferido.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time

from comum import dentro

PASTA = 'livro'
NOME = 'livro.jsonl'
TRAVA = '.livro.trava'
ESPERA = 20.0
ID_CASO = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
ID_REGISTRO = re.compile(r'[A-Z][a-f0-9]{32}')  # o formato dos ids das coleções: uma letra de prefixo e 32 hexadecimais; nunca um nome
HASH = re.compile(r'[a-f0-9]{64}')
UTC = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}')
# Nada de texto livre no livro (B4): coleção, motivo e quem agiu são códigos fechados; o resto é número, hash e id no formato do mecanismo.
# As coleções do produto e a letra dos ids de cada uma (R7 da Coruja). O nome é o de ``evidencias.Colecao`` (a pasta em ``casos/<caso>/quadros/``), não o
# do módulo: ``linha_tempo`` grava ``linha_do_tempo``, ``mapa_relacoes`` grava ``entidades`` e ``relacoes``, ``tabelas_apuracao`` grava ``tabelas``;
# ``lai`` e ``diligencias`` ficam em ``casos/<caso>/lai`` e ``casos/<caso>/diligencias``. Um teste confere esta tabela contra as declarações do produto.
# ``revisao_humana`` não está aqui: o registro dela é a pasta ``saidas/revisao_humana/<revisão>/eventos`` de uma execução, não de uma apuração, e o id
# não é uma letra e 32 hexadecimais. Ela entra quando se registrar com o formato dela (``registrar_mecanismo``).
PREFIXOS = {'origens': 'O', 'conferencias_ocr': 'V', 'contatos_outro_lado': 'Y', 'publicacoes': 'U', 'dossies': 'Z', 'redacao': 'C', 'hipoteses': 'H',
            'perguntas': 'J', 'linha_do_tempo': 'T', 'entidades': 'P', 'relacoes': 'L', 'sugestoes': 'K', 'tabelas': 'Q', 'tarjas': 'W', 'lai': 'L',
            'diligencias': 'G'}
COLECOES = frozenset(PREFIXOS)  # mais as registradas por ``registrar_mecanismo``
_FORMATOS = {nome: re.compile(prefixo + r'[a-f0-9]{32}') for nome, prefixo in PREFIXOS.items()}
POR = frozenset({'gravacao', 'partida', 'pessoa', 'operador', 'sistema'})  # quem encerrou uma intenção ou reconciliou
ATIVADORES = frozenset({'primeira_passada', 'caso_criado', 'operador'})    # quem ativou o livro do caso
RAZOES = frozenset({'ficha_perdida', 'livro_perdido', 'versao_antiga', 'queda_na_gravacao', 'conferido_a_mao', 'outra'})  # o motivo de um ato do operador
LIMITE_NUMERO = 10 ** 9
CAMPOS = {
    'intencao': {'c', 'r', 's', 'h'},
    'confirmacao': {'de'},
    'abandono': {'de', 'por'},
    'ativacao': {'por', 'registros', 'conjunto'},
    'atestado': {'c', 'r', 's', 'h'},
    'reconciliacao': {'c', 'r', 's', 'h', 'por'},
}
BASE = {'n', 'tipo', 'em', 'a'}
OPCIONAIS = {'razao', 'divergentes'}
MENSAGEM_QUEBRADO = ('O livro de registros do caso não confere com ele mesmo; nenhuma gravação foi feita. '
                     'Peça ao operador para verificá-lo (scripts/verificar_livro.py).')
MENSAGEM_OCUPADO = 'O livro de registros do caso está sendo gravado em outra janela. Tente novamente.'

_MEMO = threading.RLock()  # o cache deste processo e as mutações do mapa
_CACHE: dict[str, '_Cache'] = {}
_TRAVAS: dict[str, threading.Lock] = {}
_VIVAS: set = set()  # (livro, n) das gravações deste processo entre a intenção e a confirmação: ninguém as encerra por fora
_MECANISMOS: dict[str, object] = {}
_CONFIRMADAS: dict[str, tuple] = {}  # livro -> (estado do livro, adulterações que resistiram à segunda leitura sob a trava): N2 da Coruja
_LEITORES: dict[str, object] = {}
_FORMATOS_REGISTRADOS: dict[str, object] = {}  # o formato dos ids de um mecanismo que não é coleção do produto (sem ele, ``ID_REGISTRO``): R7 da Coruja


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', '')


def _serializar(linha: dict) -> bytes:
    return json.dumps(linha, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _data_valida(valor) -> bool:
    """``AAAA-MM-DDTHH:MM:SS`` inteira (nada depois) e uma data que existe."""
    if not (isinstance(valor, str) and UTC.fullmatch(valor)):
        return False
    try:
        datetime.strptime(valor, '%Y-%m-%dT%H:%M:%S')
    except ValueError:
        return False
    return True


def _formato_de(c):
    """O formato do id de um registro da coleção ``c`` (R7 da Coruja): o do produto (``PREFIXOS``), o que o mecanismo registrou (``ID_REGISTRO``, se ele
    não registrou nenhum) ou ``None``, se ``c`` não é coleção nem mecanismo."""
    if not isinstance(c, str):
        return None
    if c in _FORMATOS:
        return _FORMATOS[c]
    return _FORMATOS_REGISTRADOS.get(c, ID_REGISTRO) if c in _MECANISMOS else None


def _inteiro(valor, minimo: int) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and minimo <= valor <= LIMITE_NUMERO


def _sha(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _sha_do_arquivo(caminho: Path) -> str:
    """O hash dos bytes do arquivo agora, sem cache por stat (comum.sha256 guarda por identidade dentro de um pedido)."""
    corrente = hashlib.sha256()
    with open(caminho, 'rb') as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b''):
            corrente.update(bloco)
    return corrente.hexdigest()


class Livro:
    """O que o livro diz, linha a linha: o mapa dos registros e as intenções abertas. Só ``_aplicar`` o muda."""

    def __init__(self):
        self.proxima = 1                  # número da próxima linha
        self.ultimo_hash = None           # sha256 da última linha (sem o \n)
        self.registros: dict[tuple, dict] = {}   # (c, r) -> {s, h, n[, ancoras]}: o último evento confirmado, atestado ou reconciliado
        self.abertas: dict[int, dict] = {}       # n da intenção -> {c, r, s, h}: intenções sem confirmação nem abandono
        self.ativacao = None              # a linha de ativação, se houver
        self.quebrado = None              # {linha, detalhe} na primeira linha que não confere; nada depois dela vale
        self.ilegivel = None              # texto, se o arquivo do livro (ou a pasta dele) não pôde ser lido: o livro vale como quebrado
        self.abandonos: list[dict] = []   # {n, c, r, s, por}: o que virou abandono (visível para a política e o PDF)
        self.reconciliacoes: list[dict] = []   # {n, c, r, s, por}: o que o operador aceitou depois da ativação (visível; contado no PDF)

    def verificar(self, linha: dict):
        """Devolve o motivo de a linha não caber agora, ou None. Não muda nada."""
        tipo = linha.get('tipo')
        if not isinstance(tipo, str) or tipo not in CAMPOS:
            return 'tipo desconhecido'
        extras = set(linha) - BASE - CAMPOS[tipo] - OPCIONAIS
        if extras or (BASE | CAMPOS[tipo]) - set(linha):
            return 'campos fora do formato'
        if linha['n'] != self.proxima or not isinstance(linha['n'], int) or isinstance(linha['n'], bool):
            return 'número fora de ordem'
        if linha['a'] != self.ultimo_hash:
            return 'cadeia quebrada'
        if not _data_valida(linha['em']):
            return 'data inválida'
        if 'razao' in linha and not (tipo in ('ativacao', 'abandono', 'reconciliacao') and isinstance(linha['razao'], str) and linha['razao'] in RAZOES):
            return 'razão inválida'
        if 'divergentes' in linha and not (tipo == 'ativacao' and _inteiro(linha['divergentes'], 0)):
            return 'campos inválidos'
        if tipo in ('intencao', 'atestado', 'reconciliacao'):
            c, r, s, h = linha['c'], linha['r'], linha['s'], linha['h']
            formato = _formato_de(c)  # R7 da Coruja: o id no formato da coleção dele (``origens`` só aceita ``O`` e 32 hexadecimais)
            if not (formato is not None and isinstance(r, str) and formato.fullmatch(r) and _inteiro(s, 1) and isinstance(h, str) and HASH.fullmatch(h)):
                return 'campos inválidos'
            atual = self.registros.get((c, r))
            aberta = any(v['c'] == c and v['r'] == r for v in self.abertas.values())
            if tipo == 'intencao':
                if aberta:
                    return 'o registro já tem gravação pendente'
                if s != (atual['s'] + 1 if atual else 1):
                    return 'sequência fora de ordem'
            elif tipo == 'atestado':
                if self.ativacao is not None:
                    return 'o atestado só vale antes da ativação'
                if aberta or s <= (atual['s'] if atual else 0):
                    return 'sequência fora de ordem'
            elif tipo == 'reconciliacao' and (aberta or s <= (atual['s'] if atual else 0)):
                return 'sequência fora de ordem'
            if tipo == 'reconciliacao' and not (isinstance(linha['por'], str) and linha['por'] in POR):
                return 'campos inválidos'
        elif tipo in ('confirmacao', 'abandono'):
            if not _inteiro(linha['de'], 1) or linha['de'] not in self.abertas:  # N3 da Coruja: ``true`` é um int em Python e valia como a intenção 1
                return 'não há intenção aberta com esse número'
            if tipo == 'abandono' and not (isinstance(linha['por'], str) and linha['por'] in POR):
                return 'campos inválidos'
        elif tipo == 'ativacao':
            if not (isinstance(linha['por'], str) and linha['por'] in ATIVADORES and _inteiro(linha['registros'], 0)
                    and isinstance(linha['conjunto'], str) and HASH.fullmatch(linha['conjunto'])):
                return 'campos inválidos'
            if self.ativacao is not None:
                return 'o livro já foi ativado'
        return None

    def _aplicar(self, linha: dict, bruto: bytes) -> None:
        tipo = linha['tipo']
        if tipo == 'intencao':
            self.abertas[linha['n']] = {k: linha[k] for k in ('c', 'r', 's', 'h')}
        elif tipo == 'confirmacao':
            aberta = self.abertas.pop(linha['de'])
            self._registrar(aberta['c'], aberta['r'], aberta['s'], aberta['h'], linha['de'])
        elif tipo == 'abandono':
            aberta = self.abertas.pop(linha['de'])
            self.abandonos.append({'n': linha['n'], 'c': aberta['c'], 'r': aberta['r'], 's': aberta['s'], 'por': linha['por']})
        elif tipo in ('atestado', 'reconciliacao'):
            self._registrar(linha['c'], linha['r'], linha['s'], linha['h'], linha['n'], reconciliado=tipo == 'reconciliacao')
            if tipo == 'reconciliacao':
                self.reconciliacoes.append({'n': linha['n'], 'c': linha['c'], 'r': linha['r'], 's': linha['s'], 'por': linha['por']})
        elif tipo == 'ativacao':
            self.ativacao = {**{k: linha[k] for k in ('n', 'em', 'por', 'registros', 'conjunto')}, 'hash': _sha(bruto)}
        self.proxima = linha['n'] + 1
        self.ultimo_hash = _sha(bruto)

    def _registrar(self, c, r, s, h, n, reconciliado=False) -> None:
        """O último evento que o livro viu do registro. A reconciliação guarda também o ``{s, h}`` de antes dela, uma **âncora** (R2 da Coruja): a linha
        de reconciliação posta à mão com a sequência seguinte legaliza o acréscimo, não a troca do que o livro tinha visto, e ``conferir`` abre também o
        evento da âncora. As âncoras ficam no registro para sempre: uma gravação depois da reconciliação não as tira."""
        anterior = self.registros.get((c, r))
        ancoras = list(anterior.get('ancoras', ())) if anterior else []
        if reconciliado and anterior is not None:
            ancoras.append({'s': anterior['s'], 'h': anterior['h']})
        self.registros[(c, r)] = {'s': s, 'h': h, 'n': n, **({'ancoras': ancoras} if ancoras else {})}

    def consumir(self, dados: bytes, inicio: int) -> int:
        """Lê as linhas completas de ``dados[inicio:]``; devolve onde parou (a cauda sem \\n não conta). Para na primeira linha que não confere."""
        posicao = inicio
        while self.quebrado is None:
            fim = dados.find(b'\n', posicao)
            if fim < 0:
                break
            bruto = dados[posicao:fim]
            try:
                linha = json.loads(bruto.decode('utf-8'))
                motivo = self.verificar(linha) if isinstance(linha, dict) else 'a linha não é um objeto'
            except (ValueError, UnicodeDecodeError, TypeError, RecursionError):  # RecursionError: JSON com centenas de milhares de colchetes
                linha, motivo = None, 'linha ilegível'
            if motivo:
                self.quebrado = {'linha': self.proxima, 'detalhe': motivo}
                break
            self._aplicar(linha, bruto)
            posicao = fim + 1
        return posicao


class _Cache:
    def __init__(self):
        self.livro = Livro()
        self.comprimento = 0               # bytes das linhas completas já aplicadas
        self.corrente = hashlib.sha256()   # o sha256 de dados[:comprimento], mantido por quem grava
        self.marca = None                  # (tamanho, mtime_ns) do arquivo logo depois da última gravação deste processo (None: não se sabe)


def _chave(caminho: Path) -> str:
    return os.fspath(caminho)


def _pasta(root: Path, caso) -> Path:
    if not isinstance(caso, str) or not ID_CASO.fullmatch(caso):
        raise ValueError('Identificador de apuração inválido.')
    return dentro(root, f'casos/{caso}/{PASTA}')


def _ler_bytes(caminho: Path) -> bytes:
    try:
        return caminho.read_bytes()
    except FileNotFoundError:
        return b''


def _livro_ilegivel(detalhe: str) -> Livro:
    livro = Livro()
    livro.ilegivel = detalhe
    livro.quebrado = {'linha': 0, 'detalhe': detalhe}
    return livro


def _carregar(caminho: Path, usar_cache: bool = True):
    """(Livro, reescrito): o mapa que vale e se o arquivo deixou de ser uma continuação do que este processo já tinha lido. Nunca lança por causa do
    disco: o arquivo que é uma pasta, a pasta do livro que é um arquivo ou um erro de leitura dão um livro ilegível (vale como quebrado) e, se este
    processo já tinha lido o livro, «reescrito» sobre o mapa que ele guarda."""
    chave = _chave(caminho)
    try:
        if not caminho.parent.parent.is_dir():  # o caso não existe (foi apagado): não há livro, e o que este processo guardava dele não vale mais
            with _MEMO:
                _CACHE.pop(chave, None)
            return Livro(), False
        if caminho.parent.exists() and not caminho.parent.is_dir():
            raise NotADirectoryError(os.fspath(caminho.parent))
        dados = _ler_bytes(caminho)
    except OSError as erro:
        with _MEMO:
            guardado = _CACHE.get(chave) if usar_cache else None
            if guardado is not None:
                guardado.marca = None
                return guardado.livro, True
        return _livro_ilegivel(f'o livro não pôde ser lido ({type(erro).__name__})'), False
    with _MEMO:
        guardado = _CACHE.get(chave) if usar_cache else None
        if guardado is not None:
            prefixo = hashlib.sha256(dados[:guardado.comprimento])
            if len(dados) < guardado.comprimento or prefixo.digest() != guardado.corrente.digest():
                # Quem grava adianta ``comprimento`` sob ``_MEMO`` depois de gravar: os bytes lidos lá fora podem ser de antes dessa gravação. Antes de acusar,
                # relê sob ``_MEMO`` (o gravador a segura enquanto escreve): só o que continua diferente é «reescrito».
                try:
                    dados = _ler_bytes(caminho)
                except OSError:
                    dados = b''
                prefixo = hashlib.sha256(dados[:guardado.comprimento])
                if len(dados) < guardado.comprimento or prefixo.digest() != guardado.corrente.digest():
                    guardado.marca = None            # quem grava deixa de confiar no stat: a próxima gravação relê e recusa
                    return guardado.livro, True      # o mapa em memória é a referência
            novo = guardado
        else:
            novo = _Cache()
        parou = novo.livro.consumir(dados, novo.comprimento)
        if parou > novo.comprimento:
            novo.corrente.update(dados[novo.comprimento:parou])
            novo.comprimento = parou
        if usar_cache:
            _CACHE[chave] = novo
        return novo.livro, False


def esquecer_cache() -> None:
    """Só para testes: esquece o que este processo guarda."""
    with _MEMO:
        _CACHE.clear()
        _CONFIRMADAS.clear()


def esquecer_caso(root: Path, caso) -> None:
    """Esquece o que este processo guarda do livro de um caso: para quem **começa** um livro (o caso foi criado, ou o operador recomeça): um caso apagado e
    recriado com o mesmo id não herda a cadeia do que existiu."""
    with _MEMO:
        _CACHE.pop(_chave(_pasta(root, caso) / NOME), None)
        _CONFIRMADAS.pop(_chave(_pasta(root, caso) / NOME), None)


@contextmanager
def _travado(pasta: Path):
    try:
        if not pasta.parent.is_dir():  # gravar num caso apagado não recria casos/<caso>
            raise ValueError('Apuração não encontrada.')
        pasta.mkdir(exist_ok=True)
    except OSError:
        raise ValueError(MENSAGEM_QUEBRADO) from None
    caminho = pasta / TRAVA
    with _MEMO:
        fio = _TRAVAS.setdefault(os.fspath(caminho), threading.Lock())
    if not fio.acquire(timeout=ESPERA):
        raise ValueError(MENSAGEM_OCUPADO)
    descritor = None
    try:
        descritor = os.open(caminho, os.O_RDWR | os.O_CREAT | getattr(os, 'O_BINARY', 0))
        limite = time.monotonic() + ESPERA
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    os.lseek(descritor, 0, os.SEEK_SET)
                    msvcrt.locking(descritor, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descritor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > limite:
                    raise ValueError(MENSAGEM_OCUPADO) from None
                time.sleep(0.02)
        try:
            yield
        finally:
            try:
                if os.name == 'nt':
                    import msvcrt
                    os.lseek(descritor, 0, os.SEEK_SET)
                    msvcrt.locking(descritor, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(descritor, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        if descritor is not None:
            os.close(descritor)
        fio.release()


def _marca(caminho: Path):
    try:
        estado = os.stat(caminho)
    except FileNotFoundError:
        return None
    return (estado.st_size, estado.st_mtime_ns)


def _continua_igual(caminho: Path, guardado: '_Cache') -> bool:
    """Para quem grava: o arquivo está como este processo o deixou na última gravação (mesmo tamanho e mesmo mtime; nada veio de outro processo
    nem sobrou cauda). Só um ``stat``: abrir o arquivo de novo custa ~7 ms por gravação com antivírus. Quem confere o conteúdo é quem lê (o sha256
    do arquivo inteiro contra a cadeia guardada): um arquivo trocado com o mesmo tamanho e mtime aparece na leitura seguinte como ``livro_reescrito``."""
    return guardado.marca is not None and guardado.livro.quebrado is None and _marca(caminho) == guardado.marca


def _cauda_sem_quebra(caminho: Path, comprimento: int) -> None:
    """Descarta o que houver depois da última linha completa (queda no meio de uma linha). Sob a trava."""
    try:
        if caminho.stat().st_size > comprimento:
            with open(caminho, 'r+b') as arquivo:
                arquivo.truncate(comprimento)
                arquivo.flush()
                os.fsync(arquivo.fileno())
    except FileNotFoundError:
        pass


def _gravar_tudo(descritor: int, dados: bytes, comprimento_antes: int) -> None:
    """Grava **até o fim**: ``os.write`` pode devolver menos do que o pedido (disco quase cheio) e quem ignora o número deixa meia linha e acha que gravou.
    Se não der (erro, ou o ``write`` não avança), tira **só a linha pela metade** e relança. As linhas completas do lote ficam, como numa queda (quem grava
    em lote é reentrante): outro processo pode já tê-las lido e guardado na cadeia dele, e tirá-las o deixaria em «livro reescrito» até reiniciar (N4 da
    Coruja)."""
    escritos = 0
    try:
        while escritos < len(dados):
            gravados = os.write(descritor, dados[escritos:])
            if not gravados or gravados < 0:
                raise OSError('o sistema não gravou a linha do livro de registros')
            escritos += gravados
        os.fsync(descritor)
    except BaseException:
        try:
            os.ftruncate(descritor, comprimento_antes + dados.rfind(b'\n', 0, escritos) + 1)  # o fim da última linha completa que foi gravada
            os.fsync(descritor)
        except OSError:
            pass  # a cauda que sobrar é descartada pela próxima gravação (sem \n)
        raise


def acrescentar_varias(root: Path, caso, linhas: list, *, viva: bool = False, condicao=None) -> list[int]:
    """Grava várias linhas ``[(tipo, campos)]`` no fim do livro, sob a trava, em **um** ``write`` e um ``fsync``. Devolve os números. Uma queda no meio
    do ``write``, ou um ``write`` que falha, deixa um prefixo de linhas completas (a cauda quebrada sai): quem usa isto precisa ser reentrante (a ativação é).
    ``viva``: as linhas são intenções de uma ``gravacao`` deste processo, que ficam em ``_VIVAS`` sob o mesmo ``_MEMO`` que as pôs no livro (N1 da Coruja:
    sem janela em que ``encerrar_pendencia`` as veja abertas e não vivas). ``condicao(livro)``: conferida sob a trava, com o mapa que vale, antes de
    qualquer linha; devolve o motivo de recusar (``ValueError``, nada gravado) ou ``None``."""
    pasta = _pasta(root, caso)
    caminho = pasta / NOME
    with _travado(pasta):
        with _MEMO:
            guardado = _CACHE.get(_chave(caminho))
            rapido = guardado is not None and _continua_igual(caminho, guardado)
        livro, reescrito = (guardado.livro, False) if rapido else _carregar(caminho)
        if livro.quebrado or reescrito:
            raise ValueError(MENSAGEM_QUEBRADO)
        with _MEMO:
            guardado = _CACHE[_chave(caminho)]
            _cauda_sem_quebra(caminho, guardado.comprimento)
            motivo = condicao(livro) if condicao is not None else None
            if motivo:
                raise ValueError(f'Linha recusada pelo livro de registros: {motivo}.')
            brutos, numeros, aplicadas = [], [], []
            try:
                for tipo, campos in linhas:
                    linha = {'n': livro.proxima, 'tipo': tipo, 'em': _agora(), 'a': livro.ultimo_hash, **campos}
                    motivo = livro.verificar(linha)
                    if motivo:
                        raise ValueError(f'Linha recusada pelo livro de registros: {motivo}.')
                    bruto = _serializar(linha)
                    livro._aplicar(linha, bruto)
                    brutos.append(bruto + b'\n')
                    numeros.append(linha['n'])
                    aplicadas.append(linha)
                novo_arquivo = not caminho.exists()
                descritor = os.open(caminho, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0))
                try:
                    _gravar_tudo(descritor, b''.join(brutos), guardado.comprimento)
                finally:
                    os.close(descritor)
            except BaseException:
                _CACHE.pop(_chave(caminho), None)  # o mapa em memória foi adiantado: relê do arquivo
                raise
            if novo_arquivo and os.name != 'nt':
                pai = os.open(pasta, os.O_RDONLY)
                try:
                    os.fsync(pai)
                finally:
                    os.close(pai)
            guardado.corrente.update(b''.join(brutos))
            guardado.comprimento += sum(len(b) for b in brutos)
            guardado.marca = _marca(caminho)
            if viva:
                _VIVAS.update((_chave(caminho), numero) for numero in numeros)
            return numeros


def acrescentar(root: Path, caso, tipo: str, **campos) -> int:
    """Grava uma linha no fim do livro, sob a trava, com ``fsync``. Devolve o número da linha. ``ValueError`` se a linha não couber
    (o motivo vem de ``Livro.verificar``) ou se o livro já estiver quebrado ou reescrito."""
    return acrescentar_varias(root, caso, [(tipo, campos)])[0]


def _estado_do_evento(caminho: Path, sha_esperado: str) -> str:
    try:
        return 'presente' if _sha_do_arquivo(caminho) == sha_esperado else 'outro'
    except FileNotFoundError:
        return 'ausente'
    except OSError:
        return 'ilegivel'  # o evento é uma pasta, ou o sistema nega a leitura: nada se decide sobre ele


@contextmanager
def gravacao(root: Path, caso, colecao: str, identificador: str, sequencia: int, sha_evento: str, caminho_do_evento: Path, *, anterior):
    """Envolve a gravação de um evento: intenção antes, confirmação depois. Se o bloco falhar, o que se viu no disco decide: evento ausente =
    ``abandono`` (por ``gravacao``); evento presente com o hash da intenção = ``confirmacao``; outro conteúdo = nada (fica pendente, visível).

    ``anterior``: o sha256 do evento anterior **como quem grava o leu** (``None`` no primeiro evento). Se não é o ``h`` que o livro viu, a intenção é
    recusada (R1 da Coruja): o livro só confere o último evento, e o evento novo, encadeado a um último trocado, faria a troca conferir para sempre."""
    def _o_anterior_e_o_que_o_livro_viu(registro):
        visto = registro.registros.get((colecao, identificador))
        return None if (visto['h'] if visto else None) == anterior else 'o evento anterior não é o que o livro viu'
    n = acrescentar_varias(root, caso, [('intencao', {'c': colecao, 'r': identificador, 's': sequencia, 'h': sha_evento})], viva=True,
                           condicao=_o_anterior_e_o_que_o_livro_viu)[0]
    viva = (_chave(_pasta(root, caso) / NOME), n)
    try:
        try:
            yield n
        except BaseException:
            try:
                estado = _estado_do_evento(caminho_do_evento, sha_evento)
                if estado == 'ausente':
                    acrescentar(root, caso, 'abandono', de=n, por='gravacao')
                elif estado == 'presente':
                    acrescentar(root, caso, 'confirmacao', de=n)
            except Exception:  # noqa: BLE001 - a falha original é a que sobe
                pass
            raise
        acrescentar(root, caso, 'confirmacao', de=n)
    finally:
        with _MEMO:
            _VIVAS.discard(viva)


def pendencias(root: Path, caso) -> list[dict]:
    """As intenções abertas: ``[{n, c, r, s, h}]``."""
    livro, _ = _carregar(_pasta(root, caso) / NOME)
    with _MEMO:
        return [{'n': n, **v} for n, v in sorted(livro.abertas.items())]


def encerrar_pendencia(root: Path, caso, n: int, caminho_do_evento: Path, *, por: str, abandonar: bool = True, razao=None) -> str:
    """Resolve a intenção ``n``: evento que bate com o hash da intenção = ``confirmacao``; evento ausente = ``abandono`` (só se ``abandonar``;
    senão devolve ``pendente``); evento com outro conteúdo = ``ValueError`` (adulteração, nada é gravado). Devolve ``confirmada``, ``abandonada`` ou ``pendente``."""
    livro, _ = _carregar(_pasta(root, caso) / NOME)
    with _MEMO:
        aberta = livro.abertas.get(n)
        aberta = dict(aberta) if aberta else None
        viva = (_chave(_pasta(root, caso) / NOME), n) in _VIVAS
    if aberta is None:
        raise ValueError('Não há gravação pendente com esse número.')
    if viva:
        raise ValueError('Essa gravação está em andamento neste processo; não se encerra por fora.')
    estado = _estado_do_evento(caminho_do_evento, aberta['h'])
    if estado == 'presente':
        acrescentar(root, caso, 'confirmacao', de=n)
        return 'confirmada'
    if estado == 'outro':
        raise ValueError('O evento no disco não é o que a gravação pendente anunciou.')
    if estado == 'ilegivel':
        raise ValueError('O evento no disco não pôde ser lido; a gravação pendente não foi encerrada.')
    if not abandonar:
        return 'pendente'
    acrescentar(root, caso, 'abandono', de=n, por=por, **({'razao': razao} if razao else {}))
    return 'abandonada'


def ponta(root: Path, caso) -> dict:
    """``{linhas, hash}``: quantas linhas tem o livro e o sha256 da última (``None`` sem livro)."""
    livro, _ = _carregar(_pasta(root, caso) / NOME)
    with _MEMO:
        return {'linhas': livro.proxima - 1, 'hash': livro.ultimo_hash}


def registrar_mecanismo(nome: str, pastas, leitor=None, formato=None) -> None:
    """Diz ao livro onde estão os registros de um mecanismo: ``pastas(root, caso) -> {id: Path da pasta do registro}``. O nome é o da coleção.
    ``leitor(root, caso, id)`` (opcional) é a leitura do próprio mecanismo: levanta ``ValueError`` se o histórico do registro for divergente; a ativação
    e a reconciliação só atestam o que ele aceita. ``formato`` (opcional, R7 da Coruja): o ``re.Pattern`` dos ids de um mecanismo que **não** é coleção
    do produto (sem ele, uma letra e 32 hexadecimais); tem de ser um código, nunca nome nem frase (B4). As coleções do produto têm o formato de
    ``PREFIXOS``: dar outro a uma delas é erro, e nada muda."""
    if formato is not None and (nome in COLECOES or not isinstance(formato, re.Pattern)):
        raise ValueError(f'O formato dos ids de {nome} não se troca: é o do produto.' if nome in COLECOES else 'O formato é um re.Pattern.')
    _MECANISMOS[nome] = pastas
    if formato is not None:
        _FORMATOS_REGISTRADOS[nome] = formato
    else:
        _FORMATOS_REGISTRADOS.pop(nome, None)
    if leitor is not None:
        _LEITORES[nome] = leitor
    else:
        _LEITORES.pop(nome, None)


def _eventos(pasta: Path) -> list[Path]:
    try:
        return sorted(pasta.glob('*.json')) if pasta.is_dir() else []
    except OSError:
        return []


def _problema(c, r, problema, gravidade, detalhe=''):
    return {'colecao': c, 'id': r, 'problema': problema, 'gravidade': gravidade, 'detalhe': detalhe}


def _avaliar(c, r, n, sha_do_ultimo, confirmado, aberta, sha_do_evento=None):
    """A parte de um registro: ``n`` eventos no disco, ``sha_do_ultimo()`` o hash do último deles (só pedido quando a conta precisa dele),
    ``confirmado`` o que o livro viu ({s, h}, e as âncoras de reconciliação) e ``aberta`` a intenção em aberto ({s, h}) ou None. ``sha_do_evento(k)``: o hash
    do evento k (de 1), para as âncoras. Devolve a lista de problemas."""
    feitos = confirmado['s'] if confirmado else 0
    if confirmado and n == 0:
        return [_problema(c, r, 'registro_ausente', 'adulteracao', 'a pasta do registro sumiu')]
    if confirmado and n < feitos:
        return [_problema(c, r, 'evento_retirado', 'adulteracao', f'o livro viu {feitos} evento(s); há {n}')]
    for ancora in (confirmado or {}).get('ancoras', ()) if sha_do_evento is not None else ():
        if sha_do_evento(ancora['s']) != ancora['h']:
            return [_problema(c, r, 'evento_diferente', 'adulteracao',
                              f'o evento {ancora["s"]}, que o livro viu antes de uma reconciliação, não é o mesmo')]
    if aberta:
        if n == aberta['s']:
            if sha_do_ultimo() == aberta['h']:
                return [_problema(c, r, 'pendente', 'pendencia', 'evento no lugar, falta a confirmação')]
            return [_problema(c, r, 'evento_diferente', 'adulteracao', f'o evento {n} não é o que a intenção anunciou')]
        if n == feitos:
            if confirmado and sha_do_ultimo() != confirmado['h']:
                return [_problema(c, r, 'evento_diferente', 'adulteracao', f'o evento {n} não é o que o livro viu')]
            return [_problema(c, r, 'pendente', 'pendencia', 'gravação anunciada que não virou evento')]
        return [_problema(c, r, 'evento_sem_linha', 'adulteracao', f'há {n} evento(s); o livro viu {feitos} e anunciou {aberta["s"]}')]
    if n > feitos:
        return [_problema(c, r, 'evento_sem_linha', 'adulteracao', f'há {n} evento(s); o livro viu {feitos}')]
    if confirmado and sha_do_ultimo() != confirmado['h']:
        return [_problema(c, r, 'evento_diferente', 'adulteracao', f'o evento {feitos} não é o que o livro viu')]
    return []


class Conferencia:
    """O livro lido **uma vez** (por pedido) para conferir muitos registros sem reler nem copiar o mapa: ``registro`` e ``conjunto``.
    ``achados``: o que o próprio livro diz (cadeia quebrada, arquivo reescrito). ``ativo``: o livro tem linhas; sem livro nada se confere aqui
    (o estado de ativação do caso é do commit seguinte)."""

    def __init__(self, root: Path, caso, usar_cache: bool = True):
        self._livro, reescrito = _carregar(_pasta(root, caso) / NOME, usar_cache)
        self.achados = []
        with _MEMO:
            if reescrito:
                self.achados.append(_problema(None, None, 'livro_reescrito', 'adulteracao', 'o arquivo do livro não é mais o que este processo leu'))
            if self._livro.ilegivel:
                self.achados.append(_problema(None, None, 'livro_ilegivel', 'adulteracao', self._livro.ilegivel))
            elif self._livro.quebrado:
                self.achados.append(_problema(None, None, 'livro_quebrado', 'adulteracao',
                                              f'linha {self._livro.quebrado["linha"]}: {self._livro.quebrado["detalhe"]}'))
            self.ativo = not (self._livro.proxima == 1 and not self._livro.registros and not self._livro.abertas)

    def _do_registro(self, colecao, identificador):
        confirmado = self._livro.registros.get((colecao, identificador))
        aberta = next((v for v in self._livro.abertas.values() if v['c'] == colecao and v['r'] == identificador), None)
        return (dict(confirmado) if confirmado else None), (dict(aberta) if aberta else None)

    def registro(self, colecao: str, identificador: str, eventos: int, sha_do_ultimo, sha_do_evento=None) -> list[dict]:
        """Um registro que **o chamador já leu**: ``eventos`` no disco e o hash do último (valor ou função sem argumentos), sem abrir arquivo.
        ``sha_do_evento(k)``: o hash do evento k (de 1), pedido só num registro reconciliado, para as âncoras (R2); sem ela, as âncoras não se conferem."""
        if not self.ativo:
            return []
        dado = sha_do_ultimo if callable(sha_do_ultimo) else (lambda: sha_do_ultimo)
        with _MEMO:
            confirmado, aberta = self._do_registro(colecao, identificador)
        try:
            return _avaliar(colecao, identificador, eventos, dado, confirmado, aberta, sha_do_evento)
        except OSError:
            return [_problema(colecao, identificador, 'evento_ilegivel', 'adulteracao', 'o último evento do registro não pôde ser lido')]

    def conjunto(self, colecao: str, ids_no_disco) -> list[dict]:
        """Os registros da coleção que o livro conhece e o disco não tem (``registro_ausente``) e os que o disco tem e o livro não conhece
        (``registro_sem_linha``), só pelos nomes das pastas. ``ids_no_disco``: os ids das pastas que têm algum evento."""
        if not self.ativo:
            return []
        no_disco = set(ids_no_disco)
        with _MEMO:
            confirmados = {r for (c, r) in self._livro.registros if c == colecao}
            abertos = {v['r'] for v in self._livro.abertas.values() if v['c'] == colecao}
        achados = [_problema(colecao, r, 'registro_ausente', 'adulteracao', 'a pasta do registro sumiu') for r in sorted(confirmados - no_disco)]
        achados += [_problema(colecao, r, 'registro_sem_linha', 'adulteracao', 'o livro não conhece este registro')
                    for r in sorted(no_disco - confirmados - abertos)]
        return achados


def conferir_registro(root: Path, caso, colecao: str, identificador: str, eventos: int, sha_do_ultimo) -> list[dict]:
    """Um registro só (relê o livro: para muitos registros use ``Conferencia``)."""
    conferencia = Conferencia(root, caso)
    return conferencia.achados + conferencia.registro(colecao, identificador, eventos, sha_do_ultimo)


def conferir_conjunto(root: Path, caso, colecao: str, ids_no_disco) -> list[dict]:
    conferencia = Conferencia(root, caso)
    return conferencia.achados + conferencia.conjunto(colecao, ids_no_disco)


def _adulteracoes(achados) -> frozenset:
    return frozenset((a['colecao'], a['id'], a['problema']) for a in achados if a['gravidade'] == 'adulteracao')


def _estado_do_livro(caminho: Path) -> tuple:
    """``(próxima linha, hash da última, reescrito)``: se isto não mudou, ninguém acrescentou linha ao livro."""
    registro, reescrito = _carregar(caminho)
    with _MEMO:
        return (registro.proxima, registro.ultimo_hash, reescrito)


def com_segunda_leitura(root: Path, caso, conferir_uma_vez, *, lembrar: bool = True) -> list[dict]:
    """Roda ``conferir_uma_vez()`` e, se ela achar **adulteração**, roda de novo **sob a trava do livro**: o livro e o disco são lidos em instantes diferentes e
    quem grava entre uma leitura e a outra (uma gravação em curso) parece adulteração. Sob a trava ninguém acrescenta linha durante a segunda passada: só o
    que continua errado sobra. Se a trava não vier (ocupada, ou o sistema nega abri-la: pasta no lugar do arquivo, volume só para leitura, sem permissão) ou o
    caso não existir mais, vale a primeira leitura: o verificador devolve problema, nunca lança. **Não** chame de dentro de uma ``gravacao``.

    ``lembrar`` (N2 da Coruja): o que resistiu à segunda leitura fica lembrado com o estado do livro. Enquanto o livro não muda e a primeira leitura não
    acha adulteração além da lembrada, ela vale sem pegar a trava: uma gravação em curso teria mudado o livro (a intenção vem antes do evento). Sem isso, a
    adulteração que persiste fazia cada leitura segurar a trava durante a varredura inteira, e as gravações do caso esperavam até 20 s. O verificador do
    operador (sem cache) não lembra: confere sob a trava toda vez."""
    achados = conferir_uma_vez()
    vistas = _adulteracoes(achados)
    if not vistas:
        return achados
    try:
        caminho = _pasta(root, caso) / NOME
    except ValueError:
        return achados
    chave = _chave(caminho)
    if lembrar:
        with _MEMO:
            lembrado = _CONFIRMADAS.get(chave)
        if lembrado is not None and vistas <= lembrado[1] and _estado_do_livro(caminho) == lembrado[0]:
            return achados
    try:
        with _travado(caminho.parent):
            achados = conferir_uma_vez()
            if lembrar:
                resistiram, estado = _adulteracoes(achados), _estado_do_livro(caminho)
                with _MEMO:
                    anterior = _CONFIRMADAS.get(chave)
                    if anterior is not None and anterior[0] == estado:
                        resistiram |= anterior[1]  # outra leitura (de outro mecanismo) confirmou o resto, com o livro no mesmo estado
                    if resistiram:
                        _CONFIRMADAS[chave] = (estado, resistiram)
                    else:
                        _CONFIRMADAS.pop(chave, None)
    except (ValueError, OSError):
        pass  # trava ocupada, caso sumido, trava que é pasta, volume só para leitura (o backup), sem permissão: vale a primeira leitura
    return achados


def conferir(root: Path, caso, *, usar_cache: bool = True, mecanismos=None) -> list[dict]:
    """O livro contra o disco inteiro, por mecanismo registrado, abrindo o último evento de cada registro: o que o verificador e os testes
    usam. Devolve ``[{colecao, id, problema, gravidade, detalhe}]``; vazio quando tudo confere. ``gravidade``: ``adulteracao`` (o disco não é
    o que o livro viu) ou ``pendencia`` (gravação em curso ou interrompida). Caso sem livro: nada a conferir. A adulteração só vale se resiste a uma
    segunda leitura sob a trava (``com_segunda_leitura``). ``mecanismos``: só os registros desses nomes (a fonte protegida confere só ``origens``); o
    que o próprio livro diz (cadeia quebrada, arquivo reescrito) vem sempre."""
    return com_segunda_leitura(root, caso, lambda: _conferir_uma_vez(root, caso, usar_cache, mecanismos), lembrar=usar_cache)


def gravacoes_vivas(root: Path, caso) -> set:
    """Os números das intenções que este processo está gravando agora no livro do caso (``gravacao`` em curso): terminam com a confirmação ou o
    abandono. Quem decide por uma pendência pode deixá-las de fora (a fonte protegida, que não deve fechar tudo a cada gravação)."""
    chave = _chave(_pasta(root, caso) / NOME)
    with _MEMO:
        return {n for (k, n) in _VIVAS if k == chave}


def _conferir_uma_vez(root: Path, caso, usar_cache: bool = True, mecanismos=None) -> list[dict]:
    conferencia = Conferencia(root, caso, usar_cache)
    achados = list(conferencia.achados)
    if not conferencia.ativo:
        return achados
    for nome, pastas in list(_MECANISMOS.items()):
        if mecanismos is not None and nome not in mecanismos:
            continue
        no_disco = pastas(root, caso)
        with _MEMO:
            conhecidos = {r for (c, r) in conferencia._livro.registros if c == nome} | {v['r'] for v in conferencia._livro.abertas.values() if v['c'] == nome}
        for r in sorted(conhecidos):
            eventos = _eventos(no_disco[r]) if r in no_disco else []
            achados += conferencia.registro(nome, r, len(eventos), (lambda e=eventos: _sha_do_arquivo(e[-1])),
                                            (lambda k, e=eventos: _sha_do_arquivo(e[k - 1])))
        for r in sorted(set(no_disco) - conhecidos):
            if _eventos(no_disco[r]):
                achados.append(_problema(nome, r, 'registro_sem_linha', 'adulteracao', 'o livro não conhece este registro'))
    return achados


def verificar(root: Path, caso) -> dict:
    """A verificação inteira, sem cache: cadeia das linhas e o livro contra o disco. Para o operador (``scripts/verificar_livro.py``)."""
    livro, reescrito = _carregar(_pasta(root, caso) / NOME, usar_cache=False)
    return {'linhas': livro.proxima - 1, 'hash': livro.ultimo_hash, 'ativacao': livro.ativacao,
            'abandonos': list(livro.abandonos), 'reconciliacoes': list(livro.reconciliacoes), 'problemas': conferir(root, caso, usar_cache=False)}
