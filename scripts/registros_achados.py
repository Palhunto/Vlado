"""Canonical, append-only findings. Technical validation is not factual verification."""
from __future__ import annotations

from contextlib import contextmanager
import copy
from array import array
import errno
import hashlib
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import bisect
import re
import sqlite3
import sys
import uuid

from comum import (RodadaAusente, criar_abaixo, dentro, em_pedido, escrever_json, ler_json, memo, pedido, sha256,
                   pasta_preparacao)
from indice_sqlite import (_entradas, _adaptar, caminho_rodada, ler_passagem, passagens_da_unidade,
                           ID_GERACAO)

log = logging.getLogger('vlado.registros')

RAIZ_MODELOS = (Path(sys._MEIPASS) / 'modelo_dados' if hasattr(sys, '_MEIPASS')
                else Path(__file__).resolve().parents[1])
SCHEMA = RAIZ_MODELOS / 'modelos/ACHADOS.schema.json'
NATUREZAS = ('declaracao_documental', 'alegacao_atribuida', 'inferencia', 'pendencia')
SUPORTES = ('nao_revisado', 'sustentado', 'parcial', 'nao_sustentado', 'ilegivel')
DESTINOS = ('incluido', 'fora_do_briefing', 'pendencia', 'retirado', 'substituido')
# Destinations that need a supported wording and the briefing artifact: 'incluido' is cited in the main text
# with [A001@v1]; 'fora_do_briefing' (P48) is a supported finding that did not fit the main text and is listed,
# without that marker, after one of TITULOS_FORA_DO_BRIEFING.
COM_BRIEFING = ('incluido', 'fora_do_briefing')
TITULOS_FORA_DO_BRIEFING = ('Outros achados sustentados', 'Other supported findings')
_TITULO_FORA = re.compile(r'^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*|__)?[ \t]*(?:'
                          + '|'.join(re.escape(t) for t in TITULOS_FORA_DO_BRIEFING)
                          + r')[ \t]*(?:\*\*|__)?[ \t]*:?[ \t]*(?:\*\*|__)?[ \t]*$', re.I | re.M)


def secao_fora_do_briefing(texto):
    """(texto principal, lista) of a briefing: the list starts at the first line that is only the title of
    'Outros achados sustentados' (or its English title), as a heading, bold or plain; None when absent."""
    found = _TITULO_FORA.search(texto)
    if not found:
        return texto, None
    return texto[:found.start()], texto[found.end():]


def citado_na_lista(lista, achado_id, versao):
    """The list names the finding by ID and version written out (A008 v1), never by the inclusion marker."""
    return bool(lista) and re.search(r'(?<![\w@\[])' + re.escape(achado_id) + r'[ \t]+v' + str(versao) + r'(?!\d)', lista) is not None


# A refusal of a briefing goes back to the model as the tool's result, and each one costs a whole call with the whole context:
# it names everything that failed, not the first item, and what would be accepted. Only IDs, versions and destination names.
LIMITE_NA_RECUSA = 20  # items named in each list of a refusal; the rest is counted
# The tool's error reaches the model through inferencia_api.seguro, which cuts it at 4000 characters, in the middle of a
# sentence and without saying so (R1 of the Coruja on 5481b2a). A refusal is written to fit below that, measured as the model
# reads it, after what seguro rewrites (``_lido``): every part whole, its lists naming fewer items when they must.
LIMITE_DA_RECUSA = 3800
PASSAGENS_NA_RECUSA = 4  # passages a "divida o trecho" refusal names (R2 of the Agulha on f886a0ed)
# What seguro keeps of any text; ``_lido`` does not call it on a longer one (B1 of the Coruja on 507c8d7).
CORTE_DO_SEGURO = 4000
# The ID and the version of a mark have at most ALGARISMOS_DA_MARCA digits each (N2 and N3 of the Coruja on 507c8d7). A
# longer number, as in a mark copied from a hostile document, is not a mark: the refusal counts it and asks for it to leave
# the text without naming it (named, it alone did not fit the refusal, which said only "E mais 1 falha(s)"), and int()
# never reads it (above 4300 digits Python refuses it, in English). conferencia_briefing reads marks with the same limit.
ALGARISMOS_DA_MARCA = 9
_MARCA = re.compile(r'\[(A[0-9]{3,%d})@v([1-9][0-9]{0,%d})\]' % (ALGARISMOS_DA_MARCA, ALGARISMOS_DA_MARCA - 1))
_FORMA_DE_MARCA = re.compile(r'\[A([0-9]{3,})@v([0-9]+)\]')
# The turns in which the lists of a refusal that does not fit name fewer items (R1 of the Coruja on 6c872e4). First the lists
# the model fixes without them, because the refusal says what counts: the marks without an included destination (it lists the
# ones that count) and the references without a reading (it says to use only the ones the tool returned). Then the others, the
# longest part first. The briefing check last: each sentence it does not name may cost another refusal.
ENCOLHE_PRIMEIRO, ENCOLHE_DEPOIS, ENCOLHE_POR_ULTIMO = 0, 1, 2


def enumerar(itens, limite=LIMITE_NA_RECUSA):
    """The distinct ``itens``, in order, up to ``limite``, with the rest counted; 'nenhum' when there is none."""
    itens = list(dict.fromkeys(itens))
    resto = len(itens) - limite
    return ', '.join(itens[:limite]) + (f' e mais {resto}' if resto > 0 else '') if itens else 'nenhum'


class Falta(str):
    """One part of a refusal: its text, and how to write it again naming fewer items. ``escrever`` takes how many items
    each of its lists names, ``mostrar`` is how many each names now, ``vezes`` the turn in which each list names fewer
    (``ENCOLHE_*``; ``ENCOLHE_DEPOIS`` when not given). ``fixa``: never left out of a refusal (the briefing check, which
    says what in the text is wrong)."""

    def __new__(cls, escrever, *mostrar, fixa=False, vezes=None):
        parte = super().__new__(cls, escrever(*mostrar))
        parte.escrever, parte.mostrar, parte.fixa = escrever, mostrar, fixa
        parte.vezes = tuple(vezes) if vezes is not None else (ENCOLHE_DEPOIS,) * len(mostrar)
        return parte

    def encurtada(self, vez=None):
        """The same part, shorter, naming fewer items of one list (the rest counted), or None when no list can. Only the
        lists of the turn ``vez`` (all of them with None). Each list names as many as it can: the first item fewer may not
        shorten it (" e mais 1" is longer than a short ID)."""
        menores = []
        for i, n in enumerate(self.mostrar):
            if vez is not None and self.vezes[i] != vez:
                continue
            for k in range(n - 1, 0, -1):
                menor = Falta(self.escrever, *(k if j == i else m for j, m in enumerate(self.mostrar)), fixa=self.fixa,
                              vezes=self.vezes)
                if len(menor) < len(self):
                    menores.append(menor)
                    break
        return min(menores, key=len, default=None)


def falta(modelo, *listas, vezes=None):
    """A refusal part whose text is ``modelo`` of its lists as ``enumerar`` writes them; ``vezes`` as in ``Falta``."""
    listas = [list(dict.fromkeys(lista)) for lista in listas]
    return Falta(lambda *n: modelo(*(enumerar(lista, k) for lista, k in zip(listas, n))),
                 *(max(1, min(len(lista), LIMITE_NA_RECUSA)) for lista in listas), vezes=vezes)


def _lido(texto):
    """How many characters of ``texto`` the model reads. A refusal reaches it through inferencia_api.seguro, which rewrites
    what looks like a credential before its cut, sometimes longer: three asterisks, as in the Markdown bold-italic of a
    sentence the briefing check quotes, become '[credencial omitida]' (N1 of the Coruja on 6c872e4; with the check quoting
    more sentences, her probe's refusal reached the model cut).

    A text longer than the cut is answered by its own length, without seguro (B1 of the Coruja on 507c8d7): seguro is
    quadratic in a run without spaces, and a mark with thousands of digits copied from a hostile document took the refusal
    from 0.3 s to 43.6 s, with the other threads of the server stopped for up to 13 s. Above the cut the refusal does not fit
    anyway (seguro would keep CORTE_DO_SEGURO characters, more than LIMITE_DA_RECUSA); what seguro would have shortened only
    makes the refusal name fewer items."""
    if len(texto) > CORTE_DO_SEGURO:
        return len(texto)
    try:
        from inferencia_api import seguro  # here, not at the top: it imports the registry of documents, and this module
    except ImportError:  # is imported where that is not needed
        return len(texto)
    return len(seguro(texto))


def juntar(faltas, limite=None):
    """The parts of a refusal in one message of at most ``limite`` characters (LIMITE_DA_RECUSA, below the cut of seguro)
    as the model reads it (``_lido``), every part whole. While it does not fit, the lists name fewer items, the rest
    counted, turn by turn (``ENCOLHE_*``): in each turn, the longest part with a list of that turn that can get shorter.
    Only when no list can name fewer, the last parts that are not ``fixa`` are left out, and counted."""
    limite = LIMITE_DA_RECUSA if limite is None else limite
    partes = list(faltas)
    for vez in (ENCOLHE_PRIMEIRO, ENCOLHE_DEPOIS, ENCOLHE_POR_ULTIMO):
        while _lido(' '.join(partes)) > limite:
            for i in sorted(range(len(partes)), key=lambda i: -len(partes[i])):
                curta = partes[i].encurtada(vez) if isinstance(partes[i], Falta) else None
                if curta is not None:
                    partes[i] = curta
                    break
            else:
                break
    deixadas = 0
    while True:
        mensagem = ' '.join(partes + ([f'E mais {deixadas} falha(s) que não couberam nesta resposta; corrija estas e envie '
                                       'de novo.'] if deixadas else []))
        soltas = [i for i, parte in enumerate(partes) if not getattr(parte, 'fixa', False)]
        if _lido(mensagem) <= limite or not soltas:
            return mensagem
        del partes[soltas[-1]]
        deixadas += 1


def par(chave):
    return f'{chave[0]} v{chave[1]}'


def marca(chave):
    return f'[{chave[0]}@v{chave[1]}]'


def pares_sustentados(achados, revisoes):
    """The current versions whose last review is 'sustentado', written 'A001 v2': the ones a briefing may include."""
    ultima = {(r['achado_id'], r['versao']): r['suporte'] for r in revisoes}
    atuais = ((c['id'], c['versoes'][-1]['versao']) for c in achados)
    return [par(k) for k in atuais if ultima.get(k) == 'sustentado']


def faltas_de_marcas(content, destinos, briefing, achados, recusados=()):
    """Where the text ``content`` of the briefing ``briefing`` and the destinations that point at it disagree about the
    inclusion marks: at most one part for the included findings without their mark and one for the marks without an
    included destination; ``[]`` when they agree. ``recusados``: (finding, version, briefing) of the destinations the
    same answer refuses. Their marks are not asked for and are not listed among the ones that count; written in the text,
    they are not refused a second time (R2 of the Coruja on 5481b2a)."""
    incluidas = list(dict.fromkeys((d['achado_id'], d['versao']) for d in destinos
                                   if d['destino'] == 'incluido' and d['briefing'] == briefing))
    recusadas = [k for k in incluidas if (*k, briefing) in set(recusados)]
    validas = [k for k in incluidas if k not in recusadas]
    citadas = list(dict.fromkeys((i, int(v)) for i, v in _MARCA.findall(content)))
    faltas = []
    sem_marca = [k for k in validas if marca(k) not in content]
    if sem_marca:
        faltas.append(falta(lambda a: 'ID/versão ausente do briefing: o texto não traz a marca de achado com destino incluido: '
                                      f'{a}. Escreva cada marca exatamente assim, uma por colchete, junto da afirmação; se a '
                                      'afirmação não está no texto principal, mude o destino do achado.', map(marca, sem_marca)))
    longas = sum(1 for a, v in _FORMA_DE_MARCA.findall(content) if max(len(a), len(v)) > ALGARISMOS_DA_MARCA)
    if longas:  # never named: one of them alone may be longer than the whole refusal (N2 of the Coruja on 507c8d7)
        faltas.append(f'Marca com número longo demais: o texto tem {longas} marca(s) com mais de {ALGARISMOS_DA_MARCA} '
                      'algarismos no ID ou na versão, que não é marca de achado (copiada de um documento?). Tire-a(s) do '
                      'texto; a marca de um achado tem a forma [A001@v1].')
    orfas = [k for k in citadas if k not in set(incluidas)]
    if not orfas:
        return faltas
    ids = {c['id'] for c in achados}
    ultimo = {(d['achado_id'], d['versao']): d['destino'] for d in destinos}

    def porque(chave):
        valem = [v for i, v in validas if i == chave[0]]
        if valem:
            return f'o destino incluido de {chave[0]} é o da v{max(valem)}: escreva {marca((chave[0], max(valem)))}'
        recusada = [v for i, v in recusadas if i == chave[0]]
        if recusada:
            return f'a inclusão de {par((chave[0], max(recusada)))} é recusada nesta resposta'
        if chave[0] not in ids:
            return f'{chave[0]} não é achado deste conjunto'
        destino = ultimo.get(chave) or next((x for (i, _), x in reversed(list(ultimo.items())) if i == chave[0]), None)
        if destino is None:
            return f'{chave[0]} não tem destino'
        return f'{chave[0]} está como {destino}' + (' em outro briefing' if destino == 'incluido' else '')

    faltas.append(falta(lambda a, b: 'Referência do briefing sem destino correspondente. Marcas do texto sem destino incluido '
                                     f'para este briefing: {a}. Marcas que valem (destino incluido neste briefing): {b}. Tire as '
                                     'outras do texto, ou dê destino incluido ao achado cuja versão atual tem a última revisão '
                                     'sustentado; para citar achado sem esse destino, use só o [fonte:...] da evidência dele.',
                        [f'{marca(k)} ({porque(k)})' for k in orfas], map(marca, validas), vezes=(ENCOLHE_PRIMEIRO, ENCOLHE_DEPOIS)))
    return faltas


def falta_das_marcas_recusadas(content, destinos, briefing, sem_conserto=()):
    """The marks, still in the text ``content`` of the briefing ``briefing``, of the inclusions that the same answer refuses
    and that no fix of the destination alone makes valid (``sem_conserto``: finding, version, briefing; the version's last
    review is not 'sustentado', or it is not a version of this set). ``faltas_de_marcas`` does not refuse them (not a wrong
    mark: no receipt either), but each must leave the text with the fix of its destination: the first refusal says so,
    instead of a second refusal once the destination changes (R2 of the Coruja on 6c872e4). Not for an inclusion that the
    destination can fix (another review or briefing pointed at, a withdrawal appended): its mark may stay. ``None`` when
    there is none."""
    sem_conserto = set(sem_conserto)
    marcas = [marca(k) for k in dict.fromkeys((d['achado_id'], d['versao']) for d in destinos
                                              if d['destino'] == 'incluido' and d['briefing'] == briefing)
              if (*k, briefing) in sem_conserto and marca(k) in content]
    if not marcas:
        return None
    return falta(lambda a: f'Tire do texto a marca de inclusão que esta resposta recusa: {a}.', marcas)


def validar_esquema(value, schema=None, at='$'):
    """The deliberately small JSON Schema subset used by the shipped contract."""
    schema = ler_json(SCHEMA) if schema is None else schema
    kind = schema.get('type')
    valid = {'object': isinstance(value, dict), 'array': isinstance(value, list),
             'string': isinstance(value, str), 'integer': type(value) is int,
             'null': value is None, 'boolean': type(value) is bool}
    if kind and not any(valid.get(k, False) for k in (kind if isinstance(kind, list) else [kind])):
        raise ValueError(f'{at}: tipo inválido.')
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError(f'{at}: estado não permitido.')
    if 'const' in schema and value != schema['const']:
        raise ValueError(f'{at}: versão/constante incompatível.')
    if value is None:
        return
    if isinstance(value, dict):
        if not set(schema.get('required', [])) <= value.keys():
            raise ValueError(f'{at}: campos obrigatórios ausentes.')
        props = schema.get('properties', {})
        if schema.get('additionalProperties') is False and value.keys() - props.keys():
            raise ValueError(f'{at}: campos desconhecidos {sorted(value.keys() - props.keys())}.')
        for key, item in value.items():
            if key in props:
                validar_esquema(item, props[key], f'{at}.{key}')
    elif isinstance(value, list):
        if len(value) < schema.get('minItems', 0):
            raise ValueError(f'{at}: lista vazia não permitida.')
        for i, item in enumerate(value):
            validar_esquema(item, schema.get('items', {}), f'{at}[{i}]')
    elif isinstance(value, str):
        if len(value.strip()) < schema.get('minLength', 0) or len(value) > schema.get('maxLength', 1000000):
            raise ValueError(f'{at}: comprimento inválido.')
        if 'pattern' in schema and not re.fullmatch(schema['pattern'], value):
            raise ValueError(f'{at}: identificador/formato inválido.')
    elif type(value) is int and value < schema.get('minimum', value):
        raise ValueError(f'{at}: número fora do intervalo.')


def identificador(value):
    if not isinstance(value, str) or not re.fullmatch(ID_GERACAO, value):
        raise ValueError('Revisão/geração inválida.')
    return value


def base(run):
    return dentro(run, 'saidas/achados')


def rodada_ausente(run):
    """The error of a write that found its round deleted for good meanwhile (A3 of the Tranca): nothing was written, and
    nothing is created again. The publication of a stage ('guardar') runs in the tool's thread, which a deletion for good
    does not wait for."""
    return RodadaAusente(errno.ENOENT, 'A pasta não existe mais; nada foi gravado', str(run))


@contextmanager
def trava(run):
    folder = base(run)
    criar_abaixo(run, folder)  # only below a round that exists: a round deleted for good is not created again
    path = dentro(folder, '.trava')
    try:
        stream = path.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise ValueError('Operação concorrente ou interrompida: trava de achados existente; investigar antes de remover.') from exc
    except FileNotFoundError as exc:
        if Path(run).is_dir():
            raise
        raise rodada_ausente(run) from exc
    try:
        with stream:
            stream.write(str(uuid.uuid4()))
        yield
    finally:
        try:
            path.unlink()
        except FileNotFoundError:
            if Path(run).is_dir():
                raise
            # deleted for good with its round while held: nothing to release, and the round's own error goes on


def recibo(run, operation, **values):
    relative = f'saidas/achados/operacoes/{uuid.uuid4().hex}.json'
    result = {'operacao': operation, 'em_utc': datetime.now(timezone.utc).isoformat(),
              'arquivo_recibo': relative, **values}
    escrever_json(dentro(run, relative), result, exclusivo=True, raiz=run)  # never creates a deleted round again
    return result


# Pages of a PDF by the SHA-256 of its content, already checked against the evidence (_arquivo) before it is used:
# the same bytes always have the same page count, so inside a server request (comum.pedido) it is kept for the
# process (pypdf reopened a 40 MB original for each visual evidence). Outside a request, pypdf reads it every time.
_PAGINAS_PDF: dict = {}


def _paginas_pdf(path, digest):
    if not em_pedido():
        from pypdf import PdfReader
        return len(PdfReader(path).pages)
    if digest not in _PAGINAS_PDF:
        from pypdf import PdfReader
        if len(_PAGINAS_PDF) >= 2000:
            _PAGINAS_PDF.clear()
        _PAGINAS_PDF[digest] = len(PdfReader(path).pages)
    return _PAGINAS_PDF[digest]


def _arquivo(run, relative, digest):
    path = dentro(run, relative)
    if not path.is_file() or sha256(path) != digest:
        raise ValueError(f'Fonte/artefato indisponível ou hash divergente: {relative}')
    return path


def _fontes(run, caso, rodada):
    _, descriptor = _entradas(run, caso, rodada)
    return {f"entradas/{s['arquivo']}": s for s in descriptor['fontes']}


# The literal excerpt of a textual evidence and the lines it cites are compared with every run of ESPACOS_DO_TRECHO as one
# space, on both sides (citacao-recusa, 14/12). Every other character must be the same and in the same order: no paraphrase,
# no OCR fix, no word joined across a hyphen. Before, the comparison was exact, and a model that quoted two lines with a space
# where the passage has a line break, or one space where the OCR left two, was refused with nothing to fix in the words.
# What is recorded is the document's own text (``recortar_trecho``), never the model's spacing.
# The list (N2 of the Coruja on a5dfb896, widened by her N1 on 364a8666): every space separator of Unicode (category Zs:
# U+0020, the no-break space U+00A0, U+1680, the en, em, figure, thin, hair and other spaces U+2000-U+200A, the narrow
# no-break space U+202F, U+205F and the ideographic space U+3000), plus the five ASCII controls that end or space a line
# (tab, line feed, vertical tab, form feed, carriage return). Not the other characters str.split() takes: the information
# separators U+001C-U+001F (controls, not spaces) and the line separators U+0085, U+2028 and U+2029, which never reach a
# line (str.splitlines breaks on them); nor the zero-width space U+200B, which is not a space (Cf). Since the recorded
# excerpt is cut from the document (``recortar_trecho``), a wider list costs no fidelity: what is recorded is the document's
# own characters. test_citacao_recusa checks the list against unicodedata.
ESPACOS_DO_TRECHO = (' \t\n\r\v\f\u00a0\u1680' + ''.join(map(chr, range(0x2000, 0x200b))) + '\u202f\u205f\u3000')
_ESPACOS = re.compile('[' + re.escape(ESPACOS_DO_TRECHO) + ']+')


def _espacos_unicos(texto):
    return _ESPACOS.sub(' ', texto).strip(' ')


def trecho_no_intervalo(trecho, texto):
    """Whether ``trecho`` (not blank) is in ``texto``, every run of whitespace on both sides as one space."""
    alvo = _espacos_unicos(trecho) if isinstance(trecho, str) else ''
    return bool(alvo) and alvo in _espacos_unicos(texto)


def recortar_trecho(trecho, texto):
    """The piece of ``texto`` that ``trecho`` stands for: ``trecho`` itself when it is in ``texto`` as it is; else, when it
    is there only with every run of whitespace as one space (``trecho_no_intervalo``), the first such piece of ``texto``,
    with ``texto``'s own line breaks and spaces (R1 of the Coruja on a5dfb896: "12" at the end of a line and "345" at the start
    of the next one, recorded as the model wrote them, read "12 345", one number); None when it is not there."""
    if not isinstance(trecho, str):
        return None
    if trecho.strip() and trecho in texto:
        return trecho
    alvo = _espacos_unicos(trecho)
    if not alvo:
        return None
    achado = _ESPACOS.sub(' ', texto).find(alvo)  # in texto with each run as one space
    if achado < 0:
        return None
    # Where each piece between two runs starts, in that text and in texto: two integers for each run, not one for each
    # character of texto (security pass of the Tranca, 18/12: a cited line of 10 MB took 579 MB for each excerpt that did not
    # match as it was; a line has no ceiling and a text file may have a single one).
    em_junto, em_texto, a_menos = array('q', [0]), array('q', [0]), 0
    for run in _ESPACOS.finditer(texto):
        a_menos += run.end() - run.start() - 1
        em_junto.append(run.end() - a_menos); em_texto.append(run.end())

    def no_texto(posicao):
        parte = bisect.bisect_right(em_junto, posicao) - 1
        return em_texto[parte] + posicao - em_junto[parte]
    # The target neither starts nor ends with a space: both ends are characters of texto itself.
    return texto[no_texto(achado):no_texto(achado + len(alvo) - 1) + 1]


def _linhas_da_leitura_direta(root, caso, rodada, evidence):
    """The lines of the unit a direct textual evidence (modo 'direta') cites, read as the check reads them
    (``_conferir_evidencia``), or None when the check refuses the evidence by itself (another source, no single unit)."""
    run = caminho_rodada(root, caso, rodada)
    source = _fontes(run, caso, rodada).get(evidence['fonte_textual'])
    if (evidence['indice'] is not None or not source or source['documento_id'] != evidence['documento_id']
            or source['sha256'] != evidence['fonte_sha256']):
        return None
    path = _arquivo(run, evidence['fonte_textual'], evidence['fonte_sha256'])
    _, _, units = _adaptar(path, evidence['documento_id'], evidence['original_sha256'], source['tipo'])
    matches = [u for u in units if u['pagina_pdf'] == evidence['localizador']['pagina_pdf'] and u['estado'] == 'com_texto']
    return matches[0]['linhas'] if len(matches) == 1 else None


def trecho_do_documento(root, caso, rodada, evidence):
    """The excerpt to record for a textual evidence about to be published, indexed or of a direct reading (R2 of the Coruja
    on 588f9baa: the check compares both with the spaces normalized, so both are cut): the model's when it is in the cited
    lines as it is (nothing changes), the document's own piece of those lines when it is there only with the spaces
    normalized (``recortar_trecho``), and the model's in any other case, which the check then refuses with its own message.
    It reads the lines as the check does: the passage of the index without a record, or the unit of the textual source.
    A visual evidence keeps its excerpt (no lines; the CSV cell is compared as it is).

    Only the failures the check refuses by themselves are passed over (R1 of the Coruja on 364a8666): an evidence out of
    form (KeyError, TypeError) and a reading the index or the round refuses (ValueError). The second leaves a WARNING line
    with the evidence's ID and the exception's type, never its text or the document's: when the reading fails only here and
    works in the check, the excerpt is recorded as the model wrote it, and the line says so. Any other failure (OSError,
    SQLite) goes up and refuses the delivery or the publication, instead of letting it through uncut."""
    trecho, modo = evidence.get('trecho'), evidence.get('modo')
    if modo not in ('indexada', 'direta'):
        return trecho
    try:
        loc = evidence['localizador']
        inicio, fim = loc['linha_inicio'], loc['linha_fim']
        if modo == 'indexada':
            referencia, geracao = evidence['indice']['referencia'], evidence['indice']['geracao']
    except (KeyError, TypeError):
        return trecho
    if type(inicio) is not int or type(fim) is not int:
        return trecho
    try:
        if modo == 'indexada':
            result = ler_passagem(root, caso, rodada, referencia, geracao=geracao, registrar=False)
        else:
            lines = _linhas_da_leitura_direta(root, caso, rodada, evidence)
    except (KeyError, TypeError):
        return trecho
    except ValueError as exc:
        identificador_da = evidence.get('id')
        log.warning('Trecho da evidência %s gravado como veio: as linhas citadas não foram lidas para o recorte (%s).',
                    identificador_da if isinstance(identificador_da, str) and re.fullmatch(r'E[0-9]{3,9}', identificador_da)
                    else 'sem ID válido', type(exc).__name__)
        return trecho
    try:
        if modo == 'indexada':
            hit = result['passagem']
            if not hit['linha_inicio'] <= inicio <= fim <= hit['linha_fim']:
                return trecho
            lines = [(x['linha'], x['texto']) for x in result['unidade_completa']]
        elif not lines or not lines[0][0] <= inicio <= fim <= lines[-1][0]:
            return trecho
        selected = '\n'.join(t for n, t in lines if inicio <= n <= fim)
    except (KeyError, TypeError, ValueError):
        return trecho
    return recortar_trecho(trecho, selected) or trecho


def localizar_trecho(trecho, linhas):
    """(first, last) of the numbers of ``linhas`` [(numero, texto)] holding the first occurrence of ``trecho``, compared as
    ``trecho_no_intervalo`` with the lines joined by a space; None when it is not there. Only numbers come out of it."""
    alvo = _espacos_unicos(trecho) if isinstance(trecho, str) else ''
    if not alvo:
        return None
    partes, inicios, numeros, posicao = [], [], [], 0
    for numero, texto in linhas:
        parte = _espacos_unicos(texto)
        if parte:
            partes.append(parte); inicios.append(posicao); numeros.append(numero)
            posicao += len(parte) + 1
    achado = ' '.join(partes).find(alvo)
    if achado < 0:
        return None
    # The target neither starts nor ends with a space, so both ends fall inside a line.
    return (numeros[bisect.bisect_right(inicios, achado) - 1],
            numeros[bisect.bisect_right(inicios, achado + len(alvo) - 1) - 1])


class CitacaoRecusada(ValueError):
    """A textual evidence whose cited lines are out of the passage read, or do not hold its literal excerpt. The message
    keeps the sentence these refusals always began with (fidelidade classifies by it) and adds what the model needs to fix
    the citation: the lines it declared, the lines of the passage it read and, when the excerpt is found elsewhere in the
    passage or in its page, those lines, and the reference of the passage that holds them (``_onde_citar``). Only numbers,
    index references and fixed sentences: the message goes to the model, and also to the operation receipt, the log and the
    stage's state, where the document's text never goes."""

    def __init__(self, inicio_da_frase, declarado, passagem, no_trecho, na_unidade, passagens=None):
        a, b = declarado
        pi, pf = passagem
        partes = [f'{inicio_da_frase}: a evidência cita as linhas {a} a {b}, e a passagem lida vai da linha {pi} à {pf}.']
        referencias = []
        if no_trecho is not None:
            partes.append(f'O trecho está nas linhas {no_trecho[0]} a {no_trecho[1]} da passagem: corrija linha_inicio e '
                          'linha_fim, ou omita os dois para citar a passagem inteira.')
        elif na_unidade is not None:
            frase, referencias = _onde_citar(na_unidade, passagem, passagens)
            partes.append(frase)
        else:
            partes.append('O trecho não está na passagem lida nem na sua página. Copie-o exatamente como o texto devolvido por '
                          'ler, sem corrigir o OCR, trocar letras, juntar palavras partidas por hífen ou resumir; só espaços '
                          'repetidos e quebras de linha podem virar um espaço.')
        super().__init__(' '.join(partes))
        self.declarado, self.passagem, self.no_trecho, self.na_unidade = declarado, passagem, no_trecho, na_unidade
        self.referencias = referencias  # index references named in the message (fluxo_codex writes the conversation's)


def _onde_citar(na_unidade, passagem, passagens):
    """Where the lines ``na_unidade`` of the page are cited. Before (paid round of 18/12), the refusal said only "busque a
    passagem que contém essas linhas": the model read the same passage again, with inicio and limite that ler ignores, and
    gave up. Now it names the passage of the same unit that holds the lines and its reference (an index ID, not document
    text), or, when no passage holds them whole, the passages to divide the excerpt by. Without the unit's passages (a
    direct reading), the sentence of before."""
    a, b = na_unidade
    inicio = f'O trecho está nas linhas {a} a {b} da página, fora desta passagem'
    # Returns (sentence, the index references it names): the conversation writes them as its own references
    # (fluxo_codex.referencia_da_conversa) before the sentence goes to the model.
    outras = [p for p in passagens or () if (p[1], p[2]) != tuple(passagem)]
    inteira = next((p for p in outras if p[1] <= a and b <= p[2]), None)
    if inteira:
        return (f'{inicio}; elas estão na passagem {inteira[0]} (linhas {inteira[1]} a {inteira[2]}): cite a referência '
                f'{inteira[0]} com as linhas {a} a {b} (o ler dela mostra a passagem).', [inteira[0]])
    cobrem = [p for p in passagens or () if p[1] <= b and a <= p[2]]
    if len(cobrem) > 1:
        # At most PASSAGENS_NA_RECUSA named (R2 of the Agulha on f886a0ed: ~85 characters each, past the cut of 4,000 near 43
        # passages, the model got the list cut in the middle); the rest is counted.
        nomeadas, resto = cobrem[:PASSAGENS_NA_RECUSA], len(cobrem) - PASSAGENS_NA_RECUSA
        mais = (f'; e mais {resto} passage{"m" if resto == 1 else "ns"} adiante: um trecho tão longo pede evidências menores, '
                'cada uma dentro de uma passagem' if resto > 0 else '')
        return (f'{inicio}, e nenhuma passagem indexada as contém inteiras: divida o trecho em evidências, uma por passagem, '
                'cada uma com as suas linhas: ' + '; '.join(f'{p[0]} (linhas {p[1]} a {p[2]})' for p in nomeadas) + mais + '.',
                [p[0] for p in nomeadas])
    return f'{inicio}: busque a passagem que contém essas linhas, leia-a e cite a referência dela.', []


def _recusa_da_citacao(inicio_da_frase, trecho, loc, passagem, lines, passagens=None):
    """``passagens``: None, or a callable giving the unit's passages (indice_sqlite.passagens_da_unidade), read only here,
    when the excerpt is on the page outside the passage."""
    dentro_da_passagem = [(n, t) for n, t in lines if passagem[0] <= n <= passagem[1]]
    no_trecho = localizar_trecho(trecho, dentro_da_passagem)
    na_unidade = None if no_trecho is not None else localizar_trecho(trecho, lines)
    return CitacaoRecusada(inicio_da_frase, (loc['linha_inicio'], loc['linha_fim']), passagem, no_trecho, na_unidade,
                           passagens() if passagens and na_unidade is not None else None)


def conferir_evidencia(root, caso, rodada, evidence, sources=None, *, registrar=False):
    """Technical check of one recorded evidence against the frozen round. ``registrar=True`` only when a person asks
    for the context (``indice_achados.evidencia``: 'Ver contexto' in Conferir): that reading goes to the raw query
    record. Loads, boards and publication re-check without writing (T1, SEG-06). Inside a server request
    (``comum.pedido``) the same evidence against the same sources is checked once: the revisions of a round repeat
    their evidences, and one evidencia-buscar re-checked each of them up to three times."""
    run = caminho_rodada(root, caso, rodada)
    sources = _fontes(run, caso, rodada) if sources is None else sources
    checked = None if registrar else memo('evidencias_conferidas')
    if checked is None:
        return _conferir_evidencia(root, caso, rodada, run, evidence, sources, registrar)
    key = (os.fspath(run), caso, rodada, json.dumps(evidence, sort_keys=True, ensure_ascii=False),
           json.dumps([sources.get(evidence.get('original')), sources.get(evidence.get('fonte_textual'))],
                      sort_keys=True, ensure_ascii=False))
    if key not in checked:
        checked[key] = _conferir_evidencia(root, caso, rodada, run, evidence, sources, registrar)
    # A shallow copy: the callers inside a request (validar, evidencias._resolver_ia) only need the check to pass and
    # drop the result; the one that reads the context (indice_achados, 'Ver contexto') uses registrar=True and never
    # comes here. A deep copy of the whole page per evidence cost 2.8 s on the corpus 5x.
    return dict(checked[key])


def _conferir_evidencia(root, caso, rodada, run, evidence, sources, registrar):
    """Validate frozen source identity and observable positions, including non-FTS sources."""
    original = sources.get(evidence['original'])
    if (not original or original['tipo'] != 'original'
            or original['documento_id'] != evidence['documento_id']
            or original['sha256'] != evidence['original_sha256']):
        raise ValueError('Original fora do snapshot/documento ou hash divergente.')
    original_path = _arquivo(run, evidence['original'], evidence['original_sha256'])
    loc = evidence['localizador']
    if evidence['modo'] == 'visual':
        if evidence['fonte_textual'] is not None or evidence['fonte_sha256'] is not None or evidence['indice'] is not None or loc['tipo'] not in ('pagina', 'regiao', 'celula'):
            raise ValueError('Evidência visual requer localizador visual e não recebe referência textual.')
        if original_path.suffix.lower() == '.pdf':
            try:
                count = _paginas_pdf(original_path, evidence['original_sha256'])
            except Exception as exc:
                raise ValueError('Página visual não validável: PDF ilegível/protegido ou pypdf indisponível.') from exc
            if type(loc['pagina_pdf']) is not int or not 1 <= loc['pagina_pdf'] <= count:
                raise ValueError('Página visual fora do PDF.')
            if loc['tipo'] == 'celula':
                raise ValueError('PDF usa página/região; célula exige planilha.')
        elif loc['pagina_pdf'] is not None or loc['tipo'] == 'pagina':
            raise ValueError('Não inventar página PDF para outro formato.')
        if loc['tipo'] == 'regiao' and (original_path.suffix.lower() not in ('.pdf', '.png', '.jpg', '.jpeg', '.webp', '.tif', '.tiff', '.bmp') or not loc['descricao'].strip()):
            raise ValueError('Região exige imagem/PDF e descrição observável.')
        if loc['tipo'] == 'celula':
            # Only supported tabular formats can publish a technical cell reference.
            if original_path.suffix.lower() not in ('.csv', '.tsv'):
                raise ValueError('Células: nesta versão usar CSV/TSV autorizado; outros formatos ficam pendentes.')
            import csv
            match = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', loc['descricao'])
            if not match:
                raise ValueError('Célula deve ser A1, B2 etc.')
            column = 0
            for c in match[1]:
                column = column * 26 + ord(c) - 64
            with original_path.open(encoding='utf-8-sig', newline='') as stream:
                rows = list(csv.reader(stream, delimiter='\t' if original_path.suffix.lower() == '.tsv' else ','))
            row = int(match[2])
            if row > len(rows) or column > len(rows[row-1]):
                raise ValueError('Célula fora da tabela.')
            if evidence['trecho'] and evidence['trecho'] not in rows[row-1][column-1]:
                raise ValueError('Trecho diverge da célula.')
        if loc['linha_inicio'] is not None or loc['linha_fim'] is not None:
            raise ValueError('Não inventar linhas em evidência visual.')
        return {'evidencia': evidence, 'contexto': None, 'aviso': 'Leitura visual: contexto textual indisponível; conferir o original.'}
    source = sources.get(evidence['fonte_textual'])
    if (not source or source['documento_id'] != evidence['documento_id']
            or source['sha256'] != evidence['fonte_sha256']):
        raise ValueError('Fonte textual fora do snapshot/documento ou hash divergente.')
    path = _arquivo(run, evidence['fonte_textual'], evidence['fonte_sha256'])
    if loc['tipo'] != 'linhas' or type(loc['linha_inicio']) is not int or type(loc['linha_fim']) is not int:
        raise ValueError('Texto requer intervalo de linhas observáveis.')
    if evidence['modo'] == 'indexada':
        index = evidence['indice']
        if not index:
            raise ValueError('Evidência indexada sem identidade do índice.')
        # On a load or a publication this re-checks an evidence already recorded, not a reading: its provenance is the
        # record itself, so it writes no raw query file and spends no ceiling (SEG-06). A person's reading does.
        result = ler_passagem(root, caso, rodada, index['referencia'], geracao=index['geracao'], registrar=registrar)
        if any(result[k] != index[k] for k in ('indice_id', 'banco_sha256')):
            raise ValueError('Identidade do índice documental divergente.')
        hit = result['passagem']
        for key in ('documento_id', 'original', 'original_sha256', 'fonte_textual', 'fonte_sha256', 'pagina_pdf'):
            if hit[key] != (loc[key] if key == 'pagina_pdf' else evidence[key]):
                raise ValueError('Passagem pertence a outra fonte/localização.')
        lines = [(x['linha'], x['texto']) for x in result['unidade_completa']]
        passagem = (hit['linha_inicio'], hit['linha_fim'])
        da_unidade = lambda: passagens_da_unidade(root, caso, rodada, index['referencia'], geracao=index['geracao'])
        if not hit['linha_inicio'] <= loc['linha_inicio'] <= loc['linha_fim'] <= hit['linha_fim']:
            raise _recusa_da_citacao('Intervalo fora da passagem indexada', evidence['trecho'], loc, passagem, lines,
                                     da_unidade)
    else:
        if evidence['indice'] is not None:
            raise ValueError('Leitura direta não declara referência de índice.')
        da_unidade = None
        _, _, units = _adaptar(path, evidence['documento_id'], evidence['original_sha256'], source['tipo'])
        matches = [u for u in units if u['pagina_pdf'] == loc['pagina_pdf'] and u['estado'] == 'com_texto']
        if len(matches) != 1:
            raise ValueError('Página/unidade textual inválida ou indisponível.')
        lines = matches[0]['linhas']
        passagem = (lines[0][0], lines[-1][0]) if lines else None
    if not lines or not lines[0][0] <= loc['linha_inicio'] <= loc['linha_fim'] <= lines[-1][0]:
        raise ValueError('Intervalo de linhas inválido.')
    selected = '\n'.join(t for n, t in lines if loc['linha_inicio'] <= n <= loc['linha_fim'])
    if not trecho_no_intervalo(evidence['trecho'], selected):
        raise _recusa_da_citacao('Trecho literal não corresponde ao intervalo autorizado', evidence['trecho'], loc,
                                 passagem, lines, da_unidade)
    return {'evidencia': evidence, 'contexto': [{'linha': n, 'texto': t} for n, t in lines],
            'aviso': 'Contexto textual; a validação técnica não avalia suporte semântico nem substitui o original.'}


# What the check of the raw reports reads as an ID (P92). The backend (fluxo_codex) writes four reports, and only these:
#  - evidencias_brutas and evidencias_adicionais (kind 'evidencias'): the JSON list of the evidences, from the first byte to the end;
#  - cruzamentos_brutos (kind 'cruzamentos'): the model's prose, a blank line, and the object {achados, vinculos} that closes the file;
#  - cruzamentos_adicionais (kind 'cruzamentos'): the JSON list of the new links, from the first byte to the end.
# The reports of the example, of the command-line publication (achados.py, whatever file the caller gives) and of older rounds
# are other things (a plain list of IDs, free text). An ID inside prose ("O anexo A100 traz o valor.") or inside a source
# excerpt is not an ID of the set: only what the report states as structure, in the form the backend writes, is compared with
# the set. Any other JSON that closes a text ([], [1], {}, a footnote) is not that block: the text is read as before.
_CHAVES_DE_ID = {'E': ('id', 'evidencia_id'), 'A': ('id', 'achado_id')}
_ABRE_BLOCO = re.compile(r'^[{\[]', re.M)
MAXIMO_BLOCOS_JSON = 50  # candidates tried per report: bounds the work on a text full of braces


def _forma_do_backend(raiz, antes, prefixo):
    """Whether ``raiz`` (the JSON that closes a report) has the form the backend writes, after the text ``antes``: for
    evidences the list of objects with ``id``, and nothing before it; for findings the object with exactly ``achados`` and
    ``vinculos`` (lists) after the model's prose, or the list of links (objects with ``achado_id``) and nothing before it."""
    if prefixo == 'E':
        return not antes.strip() and isinstance(raiz, list) and all(isinstance(x, dict) and 'id' in x for x in raiz)
    if isinstance(raiz, dict):
        return set(raiz) == {'achados', 'vinculos'} and all(isinstance(v, list) for v in raiz.values())
    return not antes.strip() and all(isinstance(x, dict) and 'achado_id' in x for x in raiz)


def _ids_do_bloco_final(texto, prefixo):
    """The IDs (of ``prefixo``) that the JSON block closing ``texto`` states in an ID key, or ``None`` when the text has
    no such block. The block is the JSON value that starts at the beginning of a line, ends exactly at the end of the
    text and has the form the backend writes (``_forma_do_backend``); of the last ``MAXIMO_BLOCOS_JSON`` lines that start
    with ``{`` or ``[`` the first that does is taken. Malformed, too deep (RecursionError), not reaching the end of the
    text or in another form ([], [1], {}, a footnote): not the block, and the next is tried; none: ``None``, and the text
    is read as before. The value of an ID key counts with EVERY occurrence of an ID in it ("A100@v1", a list, text with
    control characters), and so do repeated keys (``object_pairs_hook`` sees them all)."""
    chaves, padrao, achados = _CHAVES_DE_ID[prefixo], re.compile(prefixo + r'[0-9]{3,}'), set()
    estranho = []

    def coletar(pares):
        for chave, valor in pares:
            if chave in chaves:
                if isinstance(valor, str) and padrao.fullmatch(valor):
                    achados.add(valor)
                elif isinstance(valor, (list, dict)) or isinstance(valor, str) and padrao.search(valor):
                    estranho.append(chave)  # the backend writes the ID and nothing else: not its block
        return dict(pares)

    decodificador = json.JSONDecoder(object_pairs_hook=coletar)
    for inicio in [m.start() for m in _ABRE_BLOCO.finditer(texto)][-MAXIMO_BLOCOS_JSON:]:
        achados.clear(); estranho.clear()
        try:
            raiz, fim = decodificador.raw_decode(texto, inicio)
        except (ValueError, RecursionError):
            continue
        if not estranho and not texto[fim:].strip() and _forma_do_backend(raiz, texto[:inicio], prefixo):
            return set(achados)
    return None


def ids_conferem(estruturados, textos, prefixo):
    """Whether the IDs of the structured set (``prefixo``: 'E' evidences, 'A' findings) correspond to the raw reports
    ``textos`` of their kind. It protects against an ID the set does not have (invented) and against one it has that no
    report mentions (missing). Missing: every ID of the set occurs somewhere in the reports, as always. Invented: what a
    report states as structure, in the form the backend writes (``_ids_do_bloco_final``), is in the set; a report without
    that block (the example's, the command-line publication's and older rounds' lists of IDs, any other JSON at the end)
    is read as before, every ID that occurs. Whatever the check accepted before it still
    accepts: it asked for the occurrences to be exactly the set, and each ID read here is among the occurrences."""
    estruturados = set(estruturados)
    padrao = re.compile(r'\b' + prefixo + r'[0-9]{3,}\b')
    ocorrencias, lidos = set(), set()
    for texto in textos:
        do_texto = set(padrao.findall(texto))
        ocorrencias |= do_texto
        bloco = _ids_do_bloco_final(texto, prefixo)
        lidos |= bloco if bloco is not None and bloco <= do_texto else do_texto
    return estruturados <= ocorrencias and lidos <= estruturados


def _prefix(old, new, name):
    if new[:len(old)] != old:
        raise ValueError(f'Histórico alterado/removido: {name}. Acrescentar eventos/versões.')


# Contents of registros.json whose schema passed, by SHA-256. validar_esquema depends only on the content, and the
# hash is computed again from the file on every load (P52: conferir sempre), so the key is the content itself:
# bytes that differ have another key and are checked in full. The rest of validar (sources, index, links, history)
# runs every time. It cost 1 s per request on the corpus 5x. The key also carries the SHA-256 of the schema
# (ACHADOS.schema.json) the check used, read once per validation: a schema changed with the server open checks
# everything again (N1 of the Coruja on 7ea0851).
_ESQUEMAS_CONFERIDOS: set = set()
MAXIMO_ESQUEMAS = 2000


def validar(root, caso, rodada, data, anterior=None, *, conteudo_sha256=None):
    """``conteudo_sha256``: only from ``carregar``, the hash just computed from the file ``data`` was read from."""
    if conteudo_sha256 is None:
        validar_esquema(data)
    else:
        bruto = SCHEMA.read_bytes()  # the same bytes give the key and the schema checked against
        chave = (hashlib.sha256(bruto).hexdigest(), conteudo_sha256)
        if chave not in _ESQUEMAS_CONFERIDOS:
            validar_esquema(data, json.loads(bruto.decode('utf-8-sig')))
            if len(_ESQUEMAS_CONFERIDOS) >= MAXIMO_ESQUEMAS:
                _ESQUEMAS_CONFERIDOS.clear()
            _ESQUEMAS_CONFERIDOS.add(chave)
    run = caminho_rodada(root, caso, rodada)
    if data['caso_id'] != caso or data['rodada'] != rodada or data['snapshot_sha256'] != sha256(run / 'snapshot.json'):
        raise ValueError('Conjunto pertence a outro caso/rodada/snapshot.')
    sources = _fontes(run, caso, rodada)
    claims, versions, evidences = {}, {}, {}
    for claim in data['achados']:
        if claim['id'] in claims:
            raise ValueError('ID de achado repetido.')
        claims[claim['id']] = claim
        for number, version in enumerate(claim['versoes'], 1):
            if version['versao'] != number:
                raise ValueError('Versões de redação devem ser sequenciais desde 1.')
            versions[(claim['id'], number)] = version
    for evidence in data['evidencias']:
        if evidence['id'] in evidences:
            raise ValueError('ID de evidência repetido.')
        evidences[evidence['id']] = evidence
        conferir_evidencia(root, caso, rodada, evidence, sources)
    links = set()
    for link in data['vinculos']:
        key = (link['achado_id'], link['versao'])
        pair = (*key, link['evidencia_id'], link['papel'])
        if key not in versions or link['evidencia_id'] not in evidences or pair in links:
            raise ValueError('Vínculo órfão ou repetido.')
        links.add(pair)
    reviewed = {}
    for review in data['revisoes_assistidas']:
        key = (review['achado_id'], review['versao'])
        if key not in versions or not set(review['fontes_reabertas']) <= evidences.keys():
            raise ValueError('Revisão órfã ou fontes desconhecidas.')
        linked = {p[2] for p in links if p[:2] == key}
        if not set(review['fontes_reabertas']) <= linked:
            raise ValueError('Fonte reaberta sem vínculo com a redação avaliada.')
        if review['suporte'] in ('sustentado', 'parcial') and not any(p[:2] == key and p[3] == 'suporte' and p[2] in review['fontes_reabertas'] for p in links):
            raise ValueError('Suporte exige evidências vinculadas e fontes reabertas.')
        if versions[key]['natureza'] == 'pendencia' and review['suporte'] == 'sustentado':
            raise ValueError('Pendência não pode ser sustentada.')
        reviewed[key] = review
    for claim in claims.values():
        for v in claim['versoes']:
            key = (claim['id'], v['versao'])
            if not any(p[:2] == key for p in links) and v['natureza'] != 'pendencia':
                raise ValueError('Pista sem evidência deve permanecer pendência.')
    artifacts = {}
    for artifact in data['artefatos']:
        relative = artifact['arquivo']
        parts = Path(relative).parts
        if parts[:1] != ('saidas',) or parts[:2] == ('saidas', 'achados') or Path(relative).suffix != '.md' or relative in artifacts:
            raise ValueError('Artefato deve ser relatório/briefing Markdown único em saidas/.')
        _arquivo(run, relative, artifact['sha256'])
        artifacts[relative] = artifact
    decisions = {}
    orfaos, sem_inclusao, fora_da_lista = [], [], []
    recusados = set()  # (finding, version, briefing) of the destinations refused below: not a mark that counts (R2)
    sem_conserto = set()  # the refused ones that no fix of the destination alone makes valid: the mark leaves the text
    for decision in data['destinos']:
        key = (decision['achado_id'], decision['versao'])
        if key not in versions:
            orfaos.append(key)
            recusados.add((*key, decision['briefing']))
            sem_conserto.add((*key, decision['briefing']))
            continue
        if decision['destino'] in COM_BRIEFING:
            artifact = artifacts.get(decision['briefing'])
            ordinal = decision['revisao_suporte']
            support = data['revisoes_assistidas'][ordinal-1] if type(ordinal) is int and 1 <= ordinal <= len(data['revisoes_assistidas']) else {}
            if (not artifact or artifact['tipo'] != 'briefing' or support.get('suporte') != 'sustentado'
                    or (support.get('achado_id'), support.get('versao')) != key):
                motivo = ('o destino não aponta um briefing registrado' if not artifact or artifact['tipo'] != 'briefing'
                          else 'a última revisão dessa versão não é sustentado'
                          if reviewed.get(key, {}).get('suporte') != 'sustentado'
                          else 'revisao_suporte não aponta uma revisão sustentado dessa versão')
                sem_inclusao.append(f'{par(key)} ({motivo})')
                recusados.add((*key, decision['briefing']))
                if reviewed.get(key, {}).get('suporte') != 'sustentado':
                    sem_conserto.add((*key, decision['briefing']))
                continue
            if decision['destino'] == 'fora_do_briefing':
                content = dentro(run, decision['briefing']).read_text(encoding='utf-8-sig')
                if not citado_na_lista(secao_fora_do_briefing(content)[1], *key):
                    fora_da_lista.append(par(key))
        elif decision['briefing'] is not None or decision['revisao_suporte'] is not None:
            raise ValueError('Destino sem inclusão não recebe briefing/revisão de suporte.')
        decisions[key] = decision
    sustentados = pares_sustentados(data['achados'], data['revisoes_assistidas'])
    faltas = []
    if orfaos:
        atuais = [par((c['id'], c['versoes'][-1]['versao'])) for c in claims.values()]
        faltas.append(falta(lambda a, b: f'Destino editorial órfão: {a} não é achado e versão deste conjunto. '
                                         f'Achados e versões atuais: {b}.', map(par, orfaos), atuais))
    if sem_inclusao:
        faltas.append(falta(lambda a, b: f'Inclusão exige redação sustentada e briefing identificado: {a}. Achados cuja versão '
                                         f'atual tem a última revisão sustentado: {b}.', sem_inclusao, sustentados))
    if fora_da_lista:
        faltas.append(falta(lambda a: f'Achado fora do briefing ausente da lista "{TITULOS_FORA_DO_BRIEFING[0]}" do briefing: '
                                      f'falta escrever na lista, por extenso, {a}.', fora_da_lista))
    mudaram = [key for key, decision in decisions.items()
               if decision['destino'] in COM_BRIEFING and reviewed.get(key, {}).get('suporte') != 'sustentado']
    recusados.update((*key, decisions[key]['briefing']) for key in mudaram)
    if mudaram:
        faltas.append(falta(lambda a, b: f'Suporte mudou: acrescentar retirada/substituição do destino antes de publicar: {a} não '
                                         'tem mais a última revisão sustentado. Achados cuja versão atual tem a última revisão '
                                         f'sustentado: {b}.', map(par, mudaram), sustentados))
    for artifact in artifacts.values():
        content = dentro(run, artifact['arquivo']).read_text(encoding='utf-8-sig')
        if artifact['tipo'] == 'briefing':
            faltas += faltas_de_marcas(content, data['destinos'], artifact['arquivo'], data['achados'], recusados)
            tirar = falta_das_marcas_recusadas(content, data['destinos'], artifact['arquivo'], sem_conserto)
            if tirar is not None:
                faltas.append(tirar)
    if faltas:
        raise ValueError(juntar(faltas))
    for feedback in data['conferencias_humanas']:
        if (feedback['achado_id'], feedback['versao']) not in versions:
            raise ValueError('Conferência humana órfã.')
        # Literal feedback/scope are mandatory; no automatic approval is generated.
    if data['verificacao_externa']['estado'] == 'informada':
        config = ler_json(dentro(run, 'entradas/configuracao.json'))
        if not config.get('web_na_apuracao') or not data['verificacao_externa']['relato']:
            raise ValueError('Verificação externa não permitida neste corpus ou sem relato efetivo.')
    elif data['verificacao_externa']['relato'] is not None:
        raise ValueError('Verificação não realizada não recebe relato de verificação.')
    stages = []
    for event in data['procedencia']:
        if not set(event['artefatos']) <= artifacts.keys():
            raise ValueError('Procedência aponta artefato não registrado.')
        kinds = {artifacts[p]['tipo'] for p in event['artefatos']}
        stage = event['etapa']
        required = {'busca': ({'evidencias', 'cruzamentos'},),
                    'revisao': ({'revisao', 'achados_revisados'}, {'insuficiencia'}),
                    'sintese': ({'briefing'}, {'insuficiencia'}),
                    'retorno_humano': ({'retorno_humano'},)}[stage]
        if not any(group <= kinds for group in required):
            raise ValueError('Etapa sem seus relatórios Markdown associados: ' + stage)
        if (stage == 'revisao' and 'busca' not in stages) or (stage == 'sintese' and 'revisao' not in stages):
            raise ValueError('Publicar busca antes da revisão e revisão antes da síntese.')
        if stage == 'retorno_humano' and not data['conferencias_humanas']:
            raise ValueError('Etapa humana sem retorno efetivamente registrado.')
        stages.append(stage)
    if data['anterior'] is None and (set(stages) != {'busca'} or any(len(c['versoes']) != 1 for c in claims.values())):
        raise ValueError('Publicar a geração inicial de busca antes de acrescentar revisão/síntese.')
    # Existence and ID consistency only; prose semantics remain an assisted review task. An ID cited inside the prose
    # or an excerpt of a report is not an ID of the set (ids_conferem, P92).
    for field, artifact_kind in (('evidencias', 'evidencias'), ('achados', 'cruzamentos')):
        contents = [dentro(run, a['arquivo']).read_text(encoding='utf-8-sig')
                    for a in artifacts.values() if a['tipo'] == artifact_kind]
        if not ids_conferem({x['id'] for x in data[field]}, contents, 'E' if field == 'evidencias' else 'A'):
            raise ValueError('IDs estruturados sem correspondência nos relatórios brutos: ' + field)
    if (data['revisoes_assistidas'] and 'revisao' not in stages
            or data['destinos'] and 'sintese' not in stages
            or data['conferencias_humanas'] and 'retorno_humano' not in stages):
        raise ValueError('Eventos sem procedência da etapa correspondente.')
    if anterior is not None:
        if data['revisao'] == anterior['revisao']:
            raise ValueError('Usar nova revisão, sem sobrescrita.')
        old_claims = anterior['achados']
        if [c['id'] for c in data['achados'][:len(old_claims)]] != [c['id'] for c in old_claims]:
            raise ValueError('Achados anteriores não podem ser removidos/reordenados.')
        for old, new in zip(old_claims, data['achados']):
            if old['subquestao'] != new['subquestao']:
                raise ValueError('Subquestão histórica alterada.')
            _prefix(old['versoes'], new['versoes'], old['id'])
        for field in ('evidencias', 'vinculos', 'revisoes_assistidas', 'destinos', 'conferencias_humanas', 'procedencia', 'artefatos'):
            _prefix(anterior[field], data[field], field)
        if anterior['verificacao_externa']['estado'] == 'informada' and anterior['verificacao_externa'] != data['verificacao_externa']:
            raise ValueError('Relato externo anterior deve ser preservado.')
    return {'estado': 'valido', 'achados': len(claims), 'evidencias': len(evidences),
            'aviso': 'Validação técnica; não comprova a semântica do suporte ou conferência humana.'}


def carregar(root, caso, rodada, revisao, _seen=None):
    run = caminho_rodada(root, caso, rodada)
    identificador(revisao)
    seen = set() if _seen is None else _seen
    if revisao in seen:
        raise ValueError('Ciclo no histórico de revisões.')
    seen.add(revisao)
    folder = dentro(base(run), f'revisoes/{revisao}')
    manifest = ler_json(dentro(folder, 'manifesto.json'))
    # One read: the hash and the JSON come from the same bytes, so the content whose schema is kept by its hash
    # (validar, conteudo_sha256) is exactly the content parsed here.
    path = dentro(folder, 'registros.json')
    conteudo = path.read_bytes() if path.is_file() else None
    if conteudo is None or hashlib.sha256(conteudo).hexdigest() != manifest['registros_sha256']:
        raise ValueError('Fonte/artefato indisponível ou hash divergente: registros.json')
    data = json.loads(conteudo.decode('utf-8-sig'))
    if data.get('revisao') != revisao or manifest.get('revisao') != revisao or manifest.get('caso_id') != caso or manifest.get('rodada') != rodada:
        raise ValueError('Manifesto de revisão divergente.')
    previous = data['anterior']
    old = None
    if previous:
        old, old_manifest = carregar(root, caso, rodada, previous['revisao'], seen)
        if old_manifest['registros_sha256'] != previous['registros_sha256']:
            raise ValueError('Vínculo com revisão anterior divergente.')
    validar(root, caso, rodada, data, old, conteudo_sha256=manifest['registros_sha256'])
    if manifest.get('artefatos') != data['artefatos'] or manifest.get('snapshot_sha256') != data['snapshot_sha256'] or manifest.get('anterior') != previous or manifest.get('esquema') != 1:
        raise ValueError('Manifesto e registros divergentes.')
    return data, manifest


def listar(root, caso, rodada):
    run = caminho_rodada(root, caso, rodada)
    folder = dentro(base(run), 'revisoes')
    revisions = []
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        if path.is_dir() and re.fullmatch(ID_GERACAO, path.name):
            revisions.append(path.name)
    return {'estado': 'disponivel' if revisions else 'nao_produzidos', 'caso_id': caso,
            'rodada': rodada, 'revisoes': revisions}


def publicar(root, caso, rodada, data, *, recortar=True):
    """Publish a revision. ``recortar``: each evidence new in it (an ID the previous revision does not have) gets as its
    excerpt the document's own text when it matches only with the spaces normalized (``trecho_do_documento``; R2 of the
    Coruja on 364a8666), so the chat agent's ``achados.py registrar`` records as the Mesa does. The Mesa's flow cuts before
    it writes its artifacts and passes False: cut twice, a reading that failed the first time and worked the second would
    publish what the flow does not hold.

    It is one request (comum.pedido) for the integrity checks: loading the previous revision
    validates its whole chain, and the new one is validated twice (before and after it is written), each time against
    every evidence; outside a request each evidence re-hashed the round's inputs, and a round of 440 evidences took
    about 40 min to publish (Maestro, 27/11). Inside the request each file is still hashed (P52), once; the files this
    publication writes are new paths, and a file written less than 2 s ago never has its hash kept."""
    with pedido():
        return _publicar(root, caso, rodada, data, recortar)


def _publicar(root, caso, rodada, data, recortar=True):
    run = caminho_rodada(root, caso, rodada)
    # JSON round trip isolates caller mutations during publication.
    data = json.loads(json.dumps(data, ensure_ascii=False))
    with trava(run):
        try:
            validar_esquema(data)
            existing = listar(root, caso, rodada)['revisoes']
            previous, old = data['anterior'], None
            if previous:
                old, manifest = carregar(root, caso, rodada, previous['revisao'])
                if manifest['registros_sha256'] != previous['registros_sha256']:
                    raise ValueError('Hash da revisão anterior divergente.')
                # Linear history: stale writers cannot fork silently.
                for revision in existing:
                    m = ler_json(dentro(base(run), f'revisoes/{revision}/manifesto.json'))
                    if m.get('anterior') and m['anterior']['revisao'] == previous['revisao']:
                        raise ValueError('Revisão anterior já possui sucessora; atualizar a base explicitamente.')
            elif existing:
                raise ValueError('Revisão inicial já publicada; informar anterior.')
            recortados = []  # the IDs whose excerpt is recorded as the document has it (R1 of the Coruja on 588f9baa)
            if recortar:
                antigas = {e['id'] for e in old['evidencias']} if old else set()
                with pedido(novo=True):  # its own scope, as in the flow: nothing read here counts for the checks below
                    for evidence in data['evidencias']:
                        if evidence['id'] not in antigas:
                            gravado = trecho_do_documento(root, caso, rodada, evidence)
                            if gravado != evidence['trecho']:
                                recortados.append(evidence['id'])
                            evidence['trecho'] = gravado
            validar(root, caso, rodada, data, old)
            destination = dentro(base(run), f"revisoes/{data['revisao']}")
            if destination.exists():
                raise FileExistsError('Revisão já existe; sobrescrita recusada.')
            with pasta_preparacao(base(run), '.publicacao_') as temp:
                work = Path(temp) / 'revisao'
                work.mkdir()
                escrever_json(work / 'registros.json', data, exclusivo=True, raiz=run)
                manifest = {'esquema': 1, 'caso_id': caso, 'rodada': rodada, 'revisao': data['revisao'],
                            'snapshot_sha256': data['snapshot_sha256'], 'anterior': previous,
                            'registros_sha256': sha256(work / 'registros.json'), 'artefatos': data['artefatos'],
                            'criado_em_utc': datetime.now(timezone.utc).isoformat()}
                escrever_json(work / 'manifesto.json', manifest, exclusivo=True, raiz=run)
                # Checked again from scratch, in a new scope: what the first validation kept (hashes, the round's
                # inputs, the index, each evidence) does not count here, so a source changed while the revision
                # was being written is refused, as before 67cbbbc (B1 of the Coruja). One more hash per file.
                with pedido(novo=True):
                    validar(root, caso, rodada, data, old)
                criar_abaixo(run, destination.parent)
                work.rename(destination)
            # The receipt names the cut excerpts: the published revision, not the candidate, is the base of the next one (a
            # candidate rebuilt from the old file is refused with 'Histórico alterado/removido: evidencias').
            return recibo(run, 'registrar', estado='publicado_sem_indice', caso_id=caso, rodada=rodada,
                          revisao=data['revisao'], manifesto=manifest,
                          **({'trechos_recortados': recortados} if recortar else {}))
        # SQLite too (note of the Coruja on 588f9baa): a failure of the index in a check left no failure receipt. Its
        # message names no path.
        except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
            if isinstance(exc, RodadaAusente):
                raise
            if not run.is_dir():  # deleted for good meanwhile: no failure receipt, which would need the round
                raise rodada_ausente(run) from exc
            recibo(run, 'registrar', estado='falha', caso_id=caso, rodada=rodada, erro=str(exc))
            raise
