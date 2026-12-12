"""Apagamento definitivo de itens que já estão na lixeira. Sem chamadas de modelo ou rede.

`alcance` calcula, sem apagar nada, tudo o que a Mesa controla para o item (arquivos, pastas,
bytes por categoria) e uma confirmação derivada desse alcance. `apagar` exige essa confirmação,
recusa execuções ativas e remove somente dentro da raiz do projeto, sem seguir links simbólicos
ou junções. O registro de apagamento (lixeira/apagamentos.jsonl, somente acréscimo) guarda
identificadores, contagens e bytes; nunca conteúdo de documentos nem títulos.

**Fila de extração.** Um envio fica em ``casos/.fila/<lote>/`` desde que é recebido até pelo menos 24 horas
depois de lido: o plano e o estado guardam os nomes dos arquivos, e durante a leitura a pasta guarda os
próprios arquivos. A apuração inteira leva os lotes dela que não estão em curso (publicados, recusados ou de
estado que não se lê), pela quarentena como o resto. Com um lote dela em curso, o apagamento é recusado antes
de mover qualquer coisa (``LEITURA_EM_CURSO``): a fila ainda escreve ali. Mandar a apuração à lixeira já é
recusado enquanto houver lote pendente (``Conversas.gerenciar``, ``lixeira.LEITURA_EM_ANDAMENTO``).

**Quarentena** (a Mesa segue respondendo durante um apagamento grande). Sob as travas (a de cadastro
e a das conversas) só o que é rápido: conferir o item e o alcance e renomear cada raiz para
``<casos|conversas|execucoes>/.apagando/<item>/<n>``, no mesmo volume (no Compose cada pasta é um
volume, e renomear entre volumes falharia). Depois disso o item já não aparece em lugar nenhum; a
remoção dos arquivos corre fora das travas, em segundo plano na Mesa. Um manifesto em
``lixeira/.apagando/<item>.json`` guarda a fase: em ``renomeando`` (antes do ponto sem volta), uma
queda desfaz as renomeações e o item fica inteiro na lixeira; em ``removendo``, o apagamento é
concluído (catálogo, lixeira e registro, sem repetir; depois os arquivos). ``retomar`` faz isso na
partida da Mesa. Na dúvida a partida espera uma pessoa e não apaga (P83 (b), decisão do dono): ela só
conclui um manifesto que se lê, com a fase exata ``removendo``, o id do nome do arquivo e a confirmação
de 64 hex. Todo o resto ESPERA, e nada dele é apagado: manifesto que não se lê ou não se reconhece,
quarentena sem manifesto, pasta que não se lista. O apagamento que encontra uma conversa que não se lê é
recusado antes de mover qualquer coisa (P71 (a), ``ConversaIlegivel``). A exceção é a conversa danificada por uma
queda (lida, e sem conteúdo de conversa) de que a cópia de fecho ou o índice por apuração dizem a apuração: a de
outra apuração não impede nada, e a da mesma sai junto com a apuração inteira e ainda recusa o apagamento de uma
conversa ou rodada (``_apuracao_da_danificada``). Nada fica meio apagado à vista: ou
o item está inteiro na lixeira, ou não está em lugar nenhum. As pastas ``.apagando`` não entram no backup
(é dado que a pessoa mandou apagar).
"""
from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import errno
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import threading
import time

from comum import copia_de_fecho, dentro, ler_json
import lixeira

REGISTRO_APAGAMENTOS = 'lixeira/apagamentos.jsonl'
QUARENTENA = '.apagando'  # <volume>/.apagando/<item>/<n>: roots being removed
MANIFESTOS = 'lixeira/.apagando'  # <item>.json: the phase and the roots of each deletion in course
VOLUMES = ('casos', 'conversas', 'execucoes')
# What is kept of a case OUTSIDE its folder, one file by case named by its id (``<pasta>/<caso>.json``), and goes with it:
# the confirmations of the notice of secrecy (rotas_documentos.PASTA_AVISOS: the batch that creates a case confirms it
# before its folder exists) and the activation card of the book of records (livro_ativacao.FICHAS). By the name only:
# nothing is read to list them, and the one that is not there is no root of the deletion. The card's temporary file has
# a fixed name with no id (``.ficha.tmp``): it is of no case, and no deletion takes it.
DE_APOIO = ('casos/.aviso_sigilo', 'casos/.livro')
# The extraction queue (fila_extracao.PASTA, in the volume of the cases): one folder by batch sent, of the case its plan
# names. The names are the queue's, and a test holds them equal: the queue's module is not imported here, because it
# brings the whole registration with it, and this module reads identities only.
FILA = 'casos/.fila'
ID_LOTE = r'[0-9a-f]{32}'
LOTES_TERMINADOS = ('publicado', 'falha')
log = logging.getLogger('vlado.apagamento')
_remocoes: dict = {}  # (root, item) -> thread removing its quarantine
_remocoes_trava = threading.Lock()
TENTATIVAS = 12
ESPERA_S = 0.05
ESTADOS_ATIVOS = ('preparando', 'executando', 'cancelando', 'publicando')
AVISO_BACKUP = ('Cópias que já estejam em backups feitos com scripts/backup.py não são apagadas por esta ação. '
                'Elas permanecem até expirar conforme a retenção de backups definida pelo operador.')
CONFIRMADO_SEM_CONCLUIR = ('O apagamento foi confirmado e não volta atrás, mas não deu para concluí-lo agora: ele se conclui na próxima '
                           'partida da Mesa. Até lá o item aparece pendente na lixeira e não se restaura.')
FALHA_SEM_SABER = ('Não deu para concluir o apagamento, e não se sabe se ele chegou a ser confirmado. Na próxima partida da Mesa o item '
                   'volta inteiro à lixeira ou o apagamento se conclui. Até lá ele aparece pendente e não se restaura.')
# The three sentences that tell the person to restart the Mesa (this one, the next and ``PENDENTE``) end the same way: in
# the hosted installation the restart is not hers to do, and they stopped there (sentence review of 04/12/2026).
VOLTA_NA_PARTIDA = ('Não foi possível apagar (arquivo em uso ou sem permissão), e parte do item já tinha '
                    'sido separada para apagar: ela volta à lixeira na próxima partida da Mesa. Até lá, '
                    'não restaure nem apague este item. Feche os programas que usem esses arquivos e '
                    'reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.')
# With nothing set aside: only the manifest stayed, and it holds the item until the next start takes it. Until e2690a4
# these two cases answered ``VOLTA_NA_PARTIDA``, which says that a part of the item had been set aside (N4 of the Coruja).
INTEIRO_ATE_A_PARTIDA = ('Não foi possível apagar (arquivo em uso ou sem permissão). Nada foi apagado e o item está inteiro na '
                         'lixeira, mas só poderá ser restaurado ou apagado depois que a Mesa for reiniciada. Feche os '
                         'programas que usem esses arquivos e reinicie a Mesa; se isso não cabe a você, avise quem opera o Vlado.')
LEITURA_FALHOU = ('Falha ao ler arquivos do servidor: não deu para conferir se há um apagamento pela metade. Nada foi feito. '
                  'Tente de novo; se continuar, avise quem opera o Vlado.')
# What the person reads when the system refuses a read or a write BEFORE anything of the item is moved: until 6d0a0a9 the
# raw error of the system went to the screen ("[Errno 13] ..."), with an internal path when the error brought one, and
# nothing said whether something had been done (N2 of the Coruja). The detail goes to the server's log, under the reference.
# The same before ``apagar`` is called: the reach the window asks for and the name the route checks (N1 of her on e2690a4).
NADA_APAGADO = ('Nada foi apagado: o servidor não conseguiu ler ou gravar um arquivo antes de começar, e o item continua na '
                'lixeira como estava. Tente de novo; se continuar, avise quem opera o Vlado')
FERRAMENTA_EM_CURSO = ('Nada foi apagado: uma análise desta apuração já parou, mas a última consulta dela aos documentos ainda está '
                       'terminando. Aguarde alguns instantes e tente de novo. Se continuar, avise quem opera o Vlado.')
LEITURA_EM_CURSO = ('Nada foi apagado: há arquivos enviados a esta apuração que ainda estão sendo lidos. Aguarde a leitura '
                    'terminar e tente de novo. Se continuar, avise quem opera o Vlado.')
PENDENTE = ('Um apagamento definitivo desta apuração ficou pela metade, e até ele se resolver não é possível restaurar nem '
            'apagar este item. Feche os programas que usem esses arquivos e reinicie a Mesa; se isso não cabe a você, avise '
            'quem opera o Vlado. Se depois de reiniciar continuar, quem opera o Vlado precisa conferir a quarentena')


def _eh_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(os.path, 'isjunction', lambda _p: False)(path))


def _existe(caminho: Path) -> bool:
    """Like os.path.lexists, which answers False to ANY error: here only "not found" is False, the rest is raised. An
    original that could not be seen for a moment must not count as gone."""
    try:
        os.lstat(caminho)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


def _alvo(root: Path, relativo: str) -> Path:
    """Caminho sem resolver o último componente, para nunca seguir link simbólico final."""
    rel = Path(relativo)
    pai = dentro(root, rel.parent.as_posix())  # resolve e recusa saída da raiz
    return pai / rel.name


def _categoria(partes: tuple[str, ...]) -> str:
    raiz = partes[0]
    if raiz == 'conversas':
        return 'conversas'
    if raiz == 'casos':
        resto = partes[2:]
        if partes[1:2] == (FILA.split('/')[1],):  # casos/.fila/<lote>/...: what was sent and its readings, while they are there
            return resto[1] if len(resto) > 2 and resto[1] in ('originais', 'derivados') else 'corpus'
        if resto[:1] == ('cadastros',) and len(resto) > 3 and resto[2] in ('originais', 'derivados'):
            return resto[2]
        return {'caderno': 'caderno', 'diligencias': 'diligencias', 'apuracao': 'notas',
                'quadros': 'quadros_evidencia', 'fontes_web': 'fontes_web', 'rascunhos': 'rascunhos'}.get(
            resto[0] if resto else '', 'corpus')
    resto = partes[3:]
    if resto[:1] == ('indice',):
        return 'indice_documental'
    if resto[:3] == ('saidas', 'achados', 'indices'):
        return 'indice_achados'
    if resto[:2] == ('saidas', 'revisao_humana'):
        return 'revisoes_humanas'
    if resto[:2] == ('saidas', 'achados'):
        return 'registros_achados'
    return 'rodadas'


def _varrer(root: Path, relativo: str, entradas: dict, pastas: list) -> None:
    """Acumula arquivos (rel -> (categoria, bytes)) sem seguir links. Lê o diretório com scandir: o
    tamanho vem da própria entrada (no Windows, sem outra chamada ao sistema por arquivo)."""
    base = _alvo(root, relativo)
    if not _existe(base):
        return
    if _eh_link(base) or base.is_file():
        entradas[relativo] = (_categoria(Path(relativo).parts), 0 if _eh_link(base) else base.stat().st_size)
        return
    pastas.append(relativo)
    pendentes = [(str(base), relativo)]
    while pendentes:
        atual, rel_atual = pendentes.pop()
        with os.scandir(atual) as itens:
            for entrada in itens:
                rel = f'{rel_atual}/{entrada.name}'
                if entrada.is_symlink() or getattr(entrada, 'is_junction', lambda: False)():
                    entradas[rel] = (_categoria(Path(rel).parts), 0)
                elif entrada.is_dir(follow_symlinks=False):
                    pastas.append(rel)
                    pendentes.append((entrada.path, rel))
                else:
                    entradas[rel] = (_categoria(Path(rel).parts), entrada.stat(follow_symlinks=False).st_size)


def _item(root: Path, identificador: str) -> dict:
    if not isinstance(identificador, str) or not re.fullmatch(lixeira.ID_CONVERSA, identificador):
        raise ValueError('Identificador da lixeira inválido.')
    item = next((i for i in lixeira.ativos(root) if i['id'] == identificador), None)
    if not item:
        raise ValueError('Só é possível apagar definitivamente um item que está na lixeira.')
    lixeira.validar(item['tipo'], item['caso'], item.get('conversa'), item.get('rodada'))
    return item


class ConversaIlegivel(ValueError):
    """A conversation that cannot be read may be of this case, and may use a round that would be deleted with another one:
    nothing is deleted until someone settles it (P71 (a), decided by the owner). Which one goes to the log only: it may be
    of another newsroom. ``frase``: what the screen reads instead, when the conversation is known to be of this case; then
    ``conversas`` are the ids of the ones of this case that are not read (as many as the log names), for the screen to say
    which to open. Ids of the case the person is deleting from, and nothing else: no path, and not how each was told."""

    def __init__(self, qual, motivo, frase=None, conversas=()):
        log.warning('Apagamento definitivo recusado: %s não se lê (%s).', qual, motivo)
        self.conversas = list(conversas)
        super().__init__(frase or (
            'Nada foi apagado: há uma conversa gravada que não se lê, e sem lê-la não se sabe o que outra conversa ainda '
            'usa. Feche os programas que usem esses arquivos e tente de novo. Se continuar, quem opera o Vlado precisa '
            'ver no registro do servidor qual é, recuperá-la de um backup ou movê-la para fora da pasta de dados.'))


# The index of the conversations by case that the Mesa keeps: conversas/.por_caso/<case>/<id>, an empty file made when the
# conversation is created (codex_apuracao.INDICE_POR_CASO; a test holds the two names equal).
INDICE_POR_CASO = '.por_caso'
MARCAS_POR_LINHA = 20  # ids of marks told in one line of the log
# (c) of the plan: the damaged conversation is of this case, and the item is a conversation or a round. Which rounds it
# uses is in the file that does not read (the closing copy may be one closing point behind): P71 (a) still refuses.
POR_RECUPERAR = ('Nada foi apagado: uma conversa desta apuração não se lê (é o que uma queda de energia deixa), e sem lê-la não '
                 'se sabe quais rodadas ela ainda usa. Abra as conversas desta apuração na Mesa (as que estiverem na lixeira, '
                 'depois de restaurá-las): a que foi danificada volta do último ponto salvo ao ser aberta. Depois tente de novo. '
                 'Se alguma não abrir, avise quem opera o Vlado.')


def _eh_arquivo(caminho: Path) -> bool:
    """A real file, never a link. Only "not found" is a no: any other error is raised (as ``_existe``)."""
    try:
        return stat.S_ISREG(os.lstat(caminho).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _apuracao_da_danificada(pasta: Path, nome: str) -> tuple[str, str] | None:
    """The case of the conversation ``nome`` whose conversa.json was read and is not its conversation (what a power loss
    leaves of a file written without fsync: nothing, zero bytes, half a JSON), by what the Mesa keeps apart from that
    file: its closing copy (``comum.copia_de_fecho``, written with fsync at every closing point) or, with no copy that
    says, the index by case (an empty file named by the id, made when the conversation is created).
    ``(case, 'fecho' | 'índice')``; None when neither says, or when the index says two cases. From the copy, the id and
    the case only: its list of rounds may be one closing point behind, and nothing is decided by it. Pure reading: the
    Mesa writes the conversation back from the copy when someone opens it, never the deletion (J1 of the Coruja in
    896375d: after a power loss with questions in course, every deletion of every case was refused until someone opened
    each zeroed conversation; and for good, with one that has no closing copy)."""
    if not re.fullmatch(lixeira.ID_CONVERSA, nome):
        return None
    try:
        copia = ler_json(copia_de_fecho(pasta / nome / 'conversa.json'))
        if copia['id'] == nome and re.fullmatch(lixeira.ID_CASO, copia['caso']):
            return copia['caso'], 'fecho'
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass  # no copy, or one that does not say whose: the index
    indice = pasta / INDICE_POR_CASO
    try:
        with os.scandir(indice) as itens:
            casos = sorted(item.name for item in itens if re.fullmatch(lixeira.ID_CASO, item.name))
        marcados = [caso for caso in casos if _eh_arquivo(indice / caso / nome)]
    except OSError:
        return None  # no index, or one that cannot be seen: nobody says
    return (marcados[0], 'índice') if len(marcados) == 1 else None


def _conversas_do_caso(root: Path, caso: str) -> list[dict]:
    """The conversations of ``caso``, by their conversa.json: id, case and rounds. One whose file was read and is not JSON,
    or does not say its own id, is the one the Mesa itself reads from the closing copy (``codex_apuracao.ler_conversa``):
    it comes by that copy or by the index, when they say it is of this case, with no rounds and with ``sem_rodadas`` saying
    by which of the two (the rounds it uses are not known). ``ConversaIlegivel`` for one that could not be read at all, for
    one the Mesa takes as good and is not what it should be, and for one of which nobody says the case."""
    pasta = dentro(root, 'conversas')
    try:
        with os.scandir(pasta) as itens:
            nomes = sorted(item.name for item in itens)
    except OSError as exc:  # Path.glob would call a folder that cannot be listed empty
        if isinstance(exc, FileNotFoundError) and not os.path.lexists(root / 'conversas'):  # not `pasta`, resolved: a link with no target
            return []
        raise ConversaIlegivel('a pasta conversas', type(exc).__name__) from exc
    metas = []
    for caminho in (pasta / nome / 'conversa.json' for nome in nomes):
        meta = None
        try:
            meta = ler_json(caminho)
            if (not isinstance(meta['rodadas'], list) or not all(re.fullmatch(lixeira.ID_RODADA, r) for r in meta['rodadas'])
                    or not re.fullmatch(lixeira.ID_CASO, meta['caso'])):  # what is not text is a TypeError
                raise ValueError('forma inesperada')
        except (FileNotFoundError, NotADirectoryError) as exc:
            if os.path.lexists(caminho) or _eh_link(caminho.parent):  # it, or its folder, is a link with no target
                raise ConversaIlegivel(f'conversas/{caminho.parent.name}', type(exc).__name__) from exc
            continue  # not a conversation
        except OSError as exc:  # it could not be read at all: that is not damage, and it may read in a moment
            raise ConversaIlegivel(f'conversas/{caminho.parent.name}', type(exc).__name__) from exc
        except (ValueError, KeyError, TypeError, RecursionError) as exc:  # read, and not a conversation
            # The copy is looked at only when the Mesa would read from it, and write the conversation back when someone
            # opens it. A file that says its own id is the conversation for the Mesa, whatever its rounds and its case
            # look like: that is not what a power loss leaves, and opening it recovers nothing.
            da_mesa = isinstance(meta, dict) and meta.get('id') == caminho.parent.name
            de_qual = None if da_mesa else _apuracao_da_danificada(pasta, caminho.parent.name)
            if de_qual is None:
                raise ConversaIlegivel(f'conversas/{caminho.parent.name}', type(exc).__name__) from exc
            if de_qual[0] == caso:
                metas.append({'id': caminho.parent.name, 'caso': caso, 'rodadas': [], 'sem_rodadas': de_qual[1]})
            continue  # of another case, which uses no round of this one
        if meta['caso'] != caso:
            continue
        if meta.get('id') != caminho.parent.name:
            raise ConversaIlegivel(f'conversas/{caminho.parent.name}', 'id de outra')
        metas.append(meta)
    return metas


def _lotes_da_fila(root: Path, caso: str) -> tuple[list[str], dict[str, str]]:
    """The batches of ``caso`` in the extraction queue, by id: ``(the ones that go with it, {the ones in course: state})``.

    An upload lives in ``casos/.fila/<lote>/`` from the moment it is received until at least 24 hours after it was read:
    the plan says whose it is and names its files (``pedido.json``), the state names them too (``estado.json``), and while
    it is read the folder holds the files themselves. None of it is under the case's folder, and no deletion saw it: the
    case was "apagado" with the file sent still whole in the queue (the Coruja's finding, measured, 04/12/2026).

    In course: the state is read and is not a final one. The queue is writing there, or will at its next start, and
    nothing is moved from under it: the deletion waits (``LEITURA_EM_CURSO``). Every other batch of the case goes with it:
    the one that ended (published or refused), and the one whose state does not read. A coordinator that is alive
    rewrites the state whole, by a swap of the file, so a state that does not read is of a batch nobody is working on.

    The batch whose plan does not read is of no case anyone can tell: it stays with the queue, which removes at its
    start the ones it cannot read, and the log says so. A link is never a batch. What the system does not let be listed
    or read is an OSError, never "no batch": the swap of a state, for a moment on Windows, is one of them."""
    pasta = dentro(root, FILA)
    try:
        with os.scandir(pasta) as itens:
            nomes = sorted(item.name for item in itens if re.fullmatch(ID_LOTE, item.name) and not item.is_symlink()
                           and not getattr(item, 'is_junction', lambda: False)() and item.is_dir(follow_symlinks=False))
    except FileNotFoundError:
        if os.path.lexists(root / FILA):  # not `pasta`, resolved: a link with no target is not "no queue"
            raise
        return [], {}
    terminados, em_curso = [], {}
    for nome in nomes:
        try:
            de_quem = ler_json(pasta / nome / 'pedido.json')['caso']
        except (FileNotFoundError, NotADirectoryError, ValueError, KeyError, TypeError, RecursionError) as exc:
            log.warning('Apagamento definitivo: o lote %s da fila de extração não tem plano que se leia (%s). Não se sabe de '
                        'qual apuração é: fica com a fila, que o remove ao partir.', nome, type(exc).__name__)
            continue
        if de_quem != caso:
            continue
        try:
            estado = ler_json(pasta / nome / 'estado.json')['estado']
        except (FileNotFoundError, NotADirectoryError, ValueError, KeyError, TypeError, RecursionError):
            estado = None
        if isinstance(estado, str) and estado not in LOTES_TERMINADOS:
            em_curso[nome] = estado if re.fullmatch(r'[a-z_]{1,24}', estado) else 'estado fora do esperado'
        else:
            terminados.append(nome)
    return terminados, em_curso


def _raizes_da_fila(root: Path, item: dict) -> list[str]:
    """The roots the whole case takes from the extraction queue: its batches that are not in course. With one in
    course, nothing of the case is deleted yet; the log names the batch and its state, for whoever operates the Mesa."""
    terminados, em_curso = _lotes_da_fila(root, item['caso'])
    for lote, estado in em_curso.items():
        log.warning('Apagamento definitivo %s recusado: o lote %s da apuração %s ainda está na fila de extração (%s).',
                    item['id'], lote, item['caso'], estado)
    if em_curso:
        raise ValueError(LEITURA_EM_CURSO)
    return [f'{FILA}/{lote}' for lote in terminados]


def _escopo(root: Path, item: dict) -> dict:
    """Define pastas, conversas e rodadas do item. Lê apenas identidades, nunca documentos."""
    tipo, caso = item['tipo'], item['caso']
    metas = _conversas_do_caso(root, caso)
    danificadas = {m['id']: m['sem_rodadas'] for m in metas if m.get('sem_rodadas')}
    if danificadas and tipo != 'caso':  # the whole case takes them along, as it takes every round; a part of it cannot
        quais = ', '.join(f'conversas/{c} (pelo {fonte})' for c, fonte in list(danificadas.items())[:NOMEADOS])
        raise ConversaIlegivel(quais + (f' e mais {len(danificadas) - NOMEADOS}' if len(danificadas) > NOMEADOS else ''),
                               'é desta apuração, e as rodadas que usa não se sabem', POR_RECUPERAR,
                               list(danificadas)[:NOMEADOS])
    raizes, conversas, rodadas, preservadas = [], [], [], []
    if tipo == 'caso':
        raizes += [f'casos/{caso}', *(f'{pasta}/{caso}.json' for pasta in DE_APOIO), f'execucoes/{caso}']
        conversas = [m['id'] for m in metas]
        raizes += _raizes_da_fila(root, item)  # its batches in the extraction queue; refused while one is in course
    elif tipo == 'conversa':
        conversa = item['conversa']
        meta = next((m for m in metas if m['id'] == conversa), {})
        conversas = [conversa]
        outras = {r for m in metas if m['id'] != conversa for r in m.get('rodadas', [])}
        candidatas = list(dict.fromkeys([*item.get('rodadas', []), *meta.get('rodadas', [])]))
        rodadas = [r for r in candidatas if re.fullmatch(lixeira.ID_RODADA, str(r)) and r not in outras]
        preservadas = [r for r in candidatas if r in outras]
        raizes += [f'execucoes/{caso}/{r}' for r in rodadas]
    else:
        rodadas = [item['rodada']]
        raizes.append(f'execucoes/{caso}/{item["rodada"]}')
    raizes += [f'conversas/{c}' for c in conversas]
    return {'raizes': raizes, 'conversas': conversas, 'rodadas': rodadas, 'preservadas': preservadas, 'danificadas': danificadas}


def _token(item: dict, entradas: dict, pastas: list) -> str:
    corpo = {'item': item['id'], 'tipo': item['tipo'], 'caso': item['caso'],
             'arquivos': sorted([rel, dados[1]] for rel, dados in entradas.items()),
             'pastas': sorted(pastas)}
    return hashlib.sha256(json.dumps(corpo, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def alcance(root, identificador: str) -> dict:
    """Função pura: lista o que seria apagado definitivamente para um item da lixeira."""
    root = Path(root).resolve()
    item = _item(root, identificador)
    escopo = _escopo(root, item)
    entradas: dict[str, tuple[str, int]] = {}
    pastas: list[str] = []
    for raiz in escopo['raizes']:
        _varrer(root, raiz, entradas, pastas)
    categorias: dict[str, dict] = {}
    for categoria, tamanho in entradas.values():
        atual = categorias.setdefault(categoria, {'arquivos': 0, 'bytes': 0})
        atual['arquivos'] += 1
        atual['bytes'] += tamanho
    registros = {'catalogo': 1 if item['tipo'] == 'caso' else 0,
                 'lixeira': 1 + (sum(1 for i in lixeira.ativos(root)
                                     if item['tipo'] == 'caso' and i['caso'] == item['caso'] and i['id'] != item['id']))}
    return {'item': {k: item.get(k) for k in ('id', 'tipo', 'caso', 'titulo', 'conversa', 'rodada')},
            'nome_para_confirmar': item.get('titulo') or item['caso'],
            'categorias': dict(sorted(categorias.items())),
            'totais': {'arquivos': len(entradas), 'pastas': len(pastas),
                       'bytes': sum(t for _, t in entradas.values())},
            'raizes': sorted(escopo['raizes']), 'conversas': escopo['conversas'],
            'rodadas': escopo['rodadas'], 'rodadas_preservadas': escopo['preservadas'],
            'registros': registros, 'aviso_backup': AVISO_BACKUP,
            **_marca(root, item),
            'confirmacao': _token(item, entradas, pastas),
            '_entradas': sorted(entradas), '_pastas': sorted(pastas), '_danificadas': escopo['danificadas']}


def alcance_publico(root, identificador: str) -> dict:
    """Mesmo resultado de `alcance`, sem as listas internas de caminhos (para JSON da interface). É a consulta da janela
    de apagar, que vem antes do `apagar`: a falha do sistema ao ler a lixeira ou ao varrer o item vira a recusa fixa com
    referência (`_nada_apagado`), nunca o erro cru com o caminho do servidor (N1 da Coruja na e2690a4)."""
    try:
        completo = alcance(root, identificador)
    except OSError as exc:
        raise ValueError(_nada_apagado(identificador, exc, 'ao consultar o alcance')) from exc
    return {k: v for k, v in completo.items() if not k.startswith('_')}


def _tentar(operacao, caminho: Path) -> None:
    for tentativa in range(TENTATIVAS):
        try:
            operacao(caminho)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if tentativa == TENTATIVAS - 1:
                raise
            try:
                os.chmod(caminho, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            except OSError:
                pass
            time.sleep(ESPERA_S * (tentativa + 1))


def _apagar_arquivo(caminho: Path) -> None:
    if _eh_link(caminho) and caminho.is_dir() and not caminho.is_symlink():
        _tentar(os.rmdir, caminho)  # junção do Windows: remove só a junção
    else:
        _tentar(os.unlink, caminho)


def _remover(root: Path, entradas: list[str], pastas: list[str]) -> None:
    for rel in entradas:
        _apagar_arquivo(_alvo(root, rel))
    for rel in sorted(pastas, key=lambda p: p.count('/'), reverse=True):
        _tentar(os.rmdir, _alvo(root, rel))


def _ativo(root: Path, item: dict, gerenciador, ativa) -> bool:
    if ativa is not None and ativa(item['caso'], item.get('conversa')):
        return True
    from fidelidade import em_curso  # tardio, como os da lixeira: quem só importa o apagamento não carrega a medida
    if em_curso(root, item['caso']):  # a medida ligada à publicação lê e grava a rodada depois do fim da conversa
        return True
    for ctx in (gerenciador.contexts.values() if gerenciador is not None else ()):
        meta = ctx['meta']
        relacionado = meta['caso'] == item['caso'] and (item['tipo'] != 'conversa' or meta['id'] == item['conversa'])
        if relacionado and (ctx.get('busy') or meta.get('estado') in ESTADOS_ATIVOS):
            return True
    return False


def _ferramentas_em_curso(item: dict, gerenciador) -> list:
    """The tool calls of the item's case that are still running (``Conversas.ferramentas_em_curso``). A slow search goes on
    after its turn ended, when neither ``busy`` nor the state shows it, and what it writes next would land in what is being
    deleted (A3 of the Tranca). The same reach as ``_ativo``: for a conversation, its own calls; for a case or a loose
    round, those of any conversation of the case. Without a manager (the command line) there is none to see."""
    if gerenciador is None:
        return []
    return gerenciador.ferramentas_em_curso(item['caso'], item['conversa'] if item['tipo'] == 'conversa' else None)


def _atualizar_registros(root: Path, item: dict) -> None:
    from cadastrar_documentos import _atomico, _bytes
    if item['tipo'] == 'caso':
        caminho = dentro(root, 'casos/catalogo.json')
        if caminho.exists():
            catalogo = ler_json(caminho)
            catalogo['casos'] = [c for c in catalogo['casos'] if c['id'] != item['caso']]
            _atomico(caminho, _bytes(catalogo))
        config_caminho = dentro(root, 'configuracao.json')
        if config_caminho.exists():
            config = ler_json(config_caminho)
            if config.get('caso_ativo') == item['caso']:
                config.update(caso_ativo=None, manifesto_ativo=None, estado_inicial='sem_caso_selecionado')
                _atomico(config_caminho, _bytes(config))
        restantes = [i for i in lixeira.registros(root) if i['caso'] != item['caso']]
    else:
        restantes = [i for i in lixeira.registros(root) if i['id'] != item['id']]
    lixeira.salvar(root, restantes)


def _registrar(root: Path, item: dict, quem: str, resumo: dict) -> dict:
    registro = {'em_utc': datetime.now(timezone.utc).isoformat(), 'quem': quem,
                'item_id': item['id'], 'tipo': item['tipo'], 'caso': item['caso'],
                'conversa': item.get('conversa'), 'rodada': item.get('rodada'),
                'conversas': resumo['conversas'], 'rodadas': resumo['rodadas'],
                'categorias': resumo['categorias'], 'totais': resumo['totais'],
                'confirmacao': resumo['confirmacao']}
    if resumo.get('resto_sem_apuracao_conhecida') is True:
        # Something waited then whose case no one knew: part of this case may have stayed on the disk, in the quarantine.
        registro['resto_sem_apuracao_conhecida'] = True
    caminho = dentro(root, REGISTRO_APAGAMENTOS)
    caminho.parent.mkdir(exist_ok=True)
    with caminho.open('ab+') as stream:
        linha = (json.dumps(registro, ensure_ascii=False, sort_keys=True) + '\n').encode('utf-8')
        if stream.seek(0, os.SEEK_END):
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b'\n':  # a line cut short (a full disk, a crash) would swallow this one
                linha = b'\n' + linha
        stream.write(linha)
        stream.flush()
        os.fsync(stream.fileno())
    return registro


def nome_para_confirmar(root, identificador: str) -> str:
    """O nome que a pessoa digita para confirmar, sem varrer os arquivos do item. A rota o lê duas vezes antes de chamar
    o `apagar`: a lixeira que não se lê nesse instante (um antivírus, um backup) vira a recusa fixa com referência, como
    na consulta do alcance (N1 da Coruja na e2690a4)."""
    try:
        item = _item(Path(root).resolve(), identificador)
    except OSError as exc:
        raise ValueError(_nada_apagado(identificador, exc, 'ao ler a lixeira')) from exc
    return item.get('titulo') or item['caso']


def _manifesto(root: Path, item_id: str) -> Path:
    return dentro(root, f'{MANIFESTOS}/{item_id}.json')


FASES = ('renomeando', 'conflito', 'removendo')
LEITURAS = 5  # tries at a manifest that does not read, with ESPERA_S, 2 x ESPERA_S... between them (0.5 s in all)
REPETIDAS = 4  # ...for the first ones only: the start holds the cadastro lock (2 s at most, however many do not read)


def _sem_repetida(pares) -> dict:
    """A repeated key would be settled by whichever comes last: that is a doubt, not a value."""
    lido = dict(pares)
    if len(lido) != len(pares):
        raise ValueError('chave repetida')
    return lido


def _json(conteudo: bytes):
    return json.loads(conteudo.decode('utf-8-sig'), object_pairs_hook=_sem_repetida)


def _ler_estrito(caminho: Path):
    return _json(caminho.read_bytes())


def _origens_do_item(item: dict) -> str:
    """The pattern of the places the item's roots may have come from (and go back to): what ``_escopo`` gives, by the
    item's kind. Limit: which conversations are of a whole case is in their files, so there only the form is checked."""
    caso, tipo = item['caso'], item['tipo']
    if not re.fullmatch(lixeira.ID_CASO, caso):
        raise ValueError('caso do item fora do formato')
    if tipo == 'caso':
        de_apoio = rf'casos/\.(?!{QUARENTENA[1:]}/)[a-z_]{{1,40}}/{caso}\.json'  # one file by case, as the notice of secrecy
        da_fila = rf'{re.escape(FILA)}/{ID_LOTE}'  # a batch of the queue: whose it is stands in its plan, so only the form
        return rf'(?:casos|execucoes)/{caso}|{de_apoio}|{da_fila}|conversas/{lixeira.ID_CONVERSA}'
    if tipo == 'conversa' and re.fullmatch(lixeira.ID_CONVERSA, item['conversa']):
        return rf'execucoes/{caso}/{lixeira.ID_RODADA}|conversas/{item["conversa"]}'
    if tipo == 'rodada' and re.fullmatch(lixeira.ID_RODADA, item['rodada']):
        return rf'execucoes/{caso}/{item["rodada"]}'
    raise ValueError('tipo do item fora do esperado')


def _ler_manifesto(caminho: Path, tentativas: int = 1) -> dict:
    """The manifest, checked: the one of its name, in a known phase, with every root it moved inside its own quarantine;
    in ``removendo``, with the confirmation the person gave (64 hex) and all that concluding reads. FileNotFoundError when
    it is gone (concluded meanwhile); ValueError when it cannot be read or is not that, after ``tentativas``. Nothing is
    undone, concluded or removed from a manifest that did not pass here."""
    for tentativa in range(tentativas):
        try:
            manifesto = _ler_estrito(caminho)
            item, fase, raizes = manifesto['item'], manifesto['fase'], manifesto['raizes']
            if item['id'] != caminho.stem or fase not in FASES or not isinstance(raizes, list):
                raise ValueError('manifesto fora do esperado')
            proprias, vistos = _origens_do_item(item) if raizes else None, set()
            for origem, destino in raizes:
                if not isinstance(origem, str) or not isinstance(destino, str) or not re.fullmatch(proprias, origem):
                    raise ValueError('raiz que não é do item')
                # Its own quarantine, a number, in the volume it came from: no "..", no other folder. The name is taken
                # as it is written: one that reads as a pattern would match another item's quarantine, or break the start.
                if not re.fullmatch(rf'{origem.split("/")[0]}/{re.escape(QUARENTENA)}/{re.escape(caminho.stem)}/[0-9]{{1,6}}',
                                    destino):
                    raise ValueError('raiz fora da quarentena do item')
                if origem in vistos or destino in vistos:
                    raise ValueError('raiz repetida')
                vistos |= {origem, destino}
            if fase == 'removendo':
                resumo = manifesto['resumo']
                if not re.fullmatch(r'[0-9a-f]{64}', resumo['confirmacao']) or not isinstance(manifesto['quem'], str) or not (
                        isinstance(item['caso'], str) and item['tipo'] in ('caso', 'conversa', 'rodada')) or not (
                        {'conversas', 'rodadas', 'categorias', 'totais'} <= resumo.keys()):
                    raise ValueError('fase removendo sem o que a pessoa confirmou')
            return manifesto
        except FileNotFoundError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            if tentativa == tentativas - 1:
                raise ValueError(f'manifesto não lido ou não reconhecido ({type(exc).__name__})') from exc
            time.sleep(ESPERA_S * (tentativa + 1))
    raise ValueError('manifesto não lido')


def _sem_manifesto(root: Path) -> list[str]:
    """Items with a quarantine folder and no manifest, whatever is in it. OSError when a folder cannot be listed, or
    when whether the manifest is there cannot be seen (it is not "no manifest")."""
    vistos = {nome for volume in VOLUMES for nome in _nomes(dentro(root, f'{volume}/{QUARENTENA}'))
              if re.fullmatch(lixeira.ID_CONVERSA, nome)}
    return sorted(i for i in vistos if not _existe(_alvo(root, f'{MANIFESTOS}/{i}.json')))


def _orfas(root: Path) -> list[str]:
    """Items with something in a quarantine and no manifest. Looked at twice: a deletion may begin or end between the two
    listings. OSError when a folder cannot be listed. One may hold an ORIGINAL: a version before the phase ``conflito``
    dropped the manifest without putting back a root whose place was taken. A real folder seen to be empty is no orphan
    (``_quarentena_livre``): the one whose rmdir failed holds nothing, and must not stop the item (P84 (a), R3)."""
    return [i for i in _sem_manifesto(root)
            if any(not _quarentena_livre(root, f'{volume}/{QUARENTENA}/{i}') for volume in VOLUMES)]


class NaoSei(OSError):
    """What was needed to answer could not be read: not an answer. The request is refused, and tried again."""


def _linhas_do_registro(root: Path) -> tuple[list[dict], int]:
    """The deletion record's whole lines, and how many cannot be read: a line cut short is skipped, never a refusal (it is
    there for good, and would stop every case while anything waits). OSError when the file cannot be read; no file, none."""
    try:
        conteudo = dentro(root, REGISTRO_APAGAMENTOS).read_bytes()
    except FileNotFoundError:
        return [], 0
    linhas, ilegiveis = [], 0
    for linha in conteudo.split(b'\n'):
        if not linha.strip():
            continue
        try:
            registro = json.loads(linha.decode('utf-8'))
        except (ValueError, RecursionError):
            registro = None
        if isinstance(registro, dict):
            linhas.append(registro)
        else:
            ilegiveis += 1
    return linhas, ilegiveis


def _caso_de(root: Path, item_id: str) -> str | None:
    """The case of an item that waits: from the trash's registry, or else from its line in the deletion record. None when
    both were read and neither says (an empty or malformed value is not a case): then only the item itself is held, for
    one unknown item must not stop every case (decided by the Maestro; the deletion of a whole case then says in its record
    that there was such a rest). An OSError in either, or a registry that is not what it should be, is not "no case"."""
    return _casos_de(root, [item_id])[item_id]


def _casos_de(root: Path, ids, achados: dict | None = None) -> dict[str, str | None]:
    """``_caso_de`` of several items, reading the registry once, and the deletion record once when the registry is not
    enough. Nothing is read for no item. ``achados``, when given, keeps what was found before a read that fails."""
    def valido(caso):
        return isinstance(caso, str) and re.fullmatch(lixeira.ID_CASO, caso)
    achados = {} if achados is None else achados
    achados.update(dict.fromkeys(ids))
    if not achados:
        return achados
    try:
        itens = ler_json(dentro(root, 'lixeira/registro.json'))['itens']
        casos = {item['id']: item.get('caso') for item in itens}
    except FileNotFoundError:
        casos = {}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise NaoSei(f'lixeira/registro.json não se lê ({type(exc).__name__})') from exc
    achados.update({i: casos[i] for i in achados if valido(casos.get(i))})
    faltam = {i for i, caso in achados.items() if caso is None}
    for registro in _linhas_do_registro(root)[0] if faltam else []:
        item_id = registro.get('item_id')
        if isinstance(item_id, str) and item_id in faltam and valido(registro.get('caso')):
            achados[item_id] = registro['caso']
    return achados


def _interrompidos(root: Path, fases: dict | None = None) -> dict[str, str | None]:
    """Item id -> case of each deletion still to settle. A manifest in "renomeando" or "conflito" outside `apagar` is a
    rename undone only in part: its case too (an item of the same case may hold roots in that quarantine). One that cannot
    be read or recognized, and a quarantine with no manifest, may be any of them: the case is the one the trash or the
    deletion record says (``_caso_de``), and with none, its id only, like a good manifest in "removendo". OSError when a
    folder cannot be listed (it is not an empty one, as Path.glob would say) or a case cannot be looked up.
    ``fases``, when given, gets item id -> the phase its manifest says, or None for what has no manifest that can be read
    (one that cannot be read or recognized, a quarantine with none): from the same reading, for whoever names what holds."""
    achados: dict[str, str | None] = {}
    sem_caso: set[str] = set()
    fases = {} if fases is None else fases
    for nome in _nomes(dentro(root, MANIFESTOS)):
        item_id = nome[:-len('.json')]
        if not nome.endswith('.json'):
            continue
        try:
            manifesto = _ler_manifesto(_alvo(root, f'{MANIFESTOS}/{nome}'))
        except FileNotFoundError:
            continue
        except ValueError:
            sem_caso.add(item_id)
            fases[item_id] = None
            continue
        fases[item_id] = manifesto['fase']
        caso = manifesto['item'].get('caso')
        if manifesto['fase'] == 'removendo':
            achados[item_id] = None
        elif isinstance(caso, str) and caso:
            achados[item_id] = caso
        else:
            sem_caso.add(item_id)
    orfas = _orfas(root)
    sem_caso.update(orfas)
    for item_id in orfas:
        fases.setdefault(item_id, None)
    return {**achados, **_casos_de(root, sem_caso)}  # the trash and the deletion record: read once, however many wait


def _que_esperam(root: Path) -> dict[str, str]:
    """Item id -> why, of what the start can settle by itself in no way and cannot tell whose it is: a manifest that cannot
    be read or recognized, and a quarantine with no manifest. OSError when a folder cannot be listed."""
    esperam = {}
    for nome in sorted(_nomes(dentro(root, MANIFESTOS))):
        if not nome.endswith('.json'):
            continue
        try:
            _ler_manifesto(_alvo(root, f'{MANIFESTOS}/{nome}'))
        except FileNotFoundError:
            continue
        except ValueError:
            esperam[nome[:-len('.json')]] = 'manifesto que não se lê ou não se reconhece'
    return {**esperam, **dict.fromkeys(_orfas(root), 'quarentena sem manifesto')}


def _sem_par(root: Path, raizes) -> bool:
    """A root that is neither in its place nor in the quarantine: a volume that is not there looks like this, and the
    manifest is the only map of it. Only for ``renomeando`` and ``conflito``: in ``removendo`` it is what a crash leaves,
    for the roots already removed. Limit there: with a volume that appears empty, the manifest goes, and when the volume
    comes back the quarantine waits with no manifest (nothing is lost; what was to be deleted stays)."""
    return any(not _existe(_alvo(root, origem)) and not _existe(_alvo(root, destino)) for origem, destino in raizes)


def pendente(root, item: dict, interrompidos: dict | None = None) -> bool:
    """True while a deletion of this item, or a half-undone one of its case, waits for the next start:
    restoring or deleting it then would bring back or leave behind part of what was set aside. True too when that
    cannot be seen."""
    if interrompidos is None:
        try:
            interrompidos = _interrompidos(Path(root).resolve())
        except (OSError, ValueError, KeyError, TypeError):
            return True
    return bool(_que_seguram(item, interrompidos))


def _que_seguram(item: dict, interrompidos: dict) -> list[str]:
    return sorted(i for i, caso in interrompidos.items() if i == item['id'] or (caso and caso == item.get('caso')))


NOMEADOS = 3  # how many of those that hold an item are named: in the refusal, in the trash list and in the reach


def _marca(root, item: dict, lido: tuple | None = None) -> dict:
    """What the trash list and the reach say of one item: ``apagamento_pendente`` and, on a pending one,
    ``apagamento_seguram``: what holds it, ``[{item, fase}]``, the same ones the refusal names (``conferir_sem_pendencia``).
    ``item``: the id of the deletion not settled, which is not always the item's own (a rename undone in part, a conflict
    and what waits with a known case hold every item of the case; a confirmed deletion holds itself only). ``fase``: the
    manifest's, ``renomeando``, ``conflito`` or ``removendo``; None when there is no manifest that can be read for that id
    (it waits for a person). Ids and phases, never a name or a path: the person on the screen hands the id to whoever
    operates the Mesa (R5 of the Coruja in 6d0a0a9: the note sent to a notice of the start that nobody sees).
    When the folders cannot be read the item is pending and nobody knows by what: no ``apagamento_seguram`` then.
    ``lido``: ``(interrompidos, fases)`` of a reading already made, for a whole list."""
    if lido is None:
        fases: dict = {}
        try:
            lido = _interrompidos(Path(root).resolve(), fases), fases
        except (OSError, ValueError, KeyError, TypeError):
            return {'apagamento_pendente': True}
    interrompidos, fases = lido
    seguram = _que_seguram(item, interrompidos)
    if not seguram:
        return {'apagamento_pendente': False}
    return {'apagamento_pendente': True, 'apagamento_seguram': [{'item': i, 'fase': fases.get(i)} for i in seguram[:NOMEADOS]]}


class Resposta(str):
    """A text whose truth value is refused: 'nao' would be true, and an old ``if pendente_do_caso(...)`` would close
    everything in silence. Compare it: ``== NAO``."""
    __slots__ = ()

    def __bool__(self):
        raise TypeError('pendente_do_caso tem três respostas: compare com SIM, NAO ou NAO_SEI')


SIM, NAO, NAO_SEI = Resposta('sim'), Resposta('nao'), Resposta('nao_sei')


def pendente_do_caso(root, caso) -> Resposta:
    """Whether part of ``caso`` may be set aside by a permanent deletion not settled yet, in three answers.

    SIM: something of this case waits. Also, for every case, when the folders themselves cannot be seen: a data root that is
    not a folder, a volume that is a file, a link with no target, a folder that cannot be listed; and for a case that is not
    a name. NAO: nothing waits, or all that waits is known to be of other cases. NAO_SEI: something waits and no one knows
    whose: a manifest that cannot be read, names no case or is not the one of its name, a quarantine with no manifest, when
    neither the trash's registry nor the deletion record says the case of that item (or they cannot be read); or a stray
    file in those folders.

    A safety catch, not a fact: only for the book of records and the protected source, never to refuse a cadastro or an
    edit. Read-only: it writes nothing, takes no lock and never raises. The cost follows the deletions not settled. The
    trash's registry and the deletion record are read only while something waits whose manifest does not say the case, once
    per call; otherwise the trash is not read. Whoever asks because something of the case is missing asks AFTER seeing it
    missing: the manifest is written before anything is set aside.

    An absent volume is NAO: a new installation has neither lixeira/ nor conversas/, and another answer there would stop the
    book from the start. What this does NOT detect: a volume that is not mounted and appears as an empty folder (in Docker
    the four are mount points of the image, so that is how it appears).

    Several cases: ``pendente_dos_casos``, which reads once for all of them."""
    return _resposta(_o_que_espera(root), caso) if _nome(caso) else SIM


def pendente_dos_casos(root, casos) -> dict:
    """``pendente_do_caso`` of several cases from ONE reading: ``{caso: answer}``, each the answer that function gives at
    that same instant. The folders are listed and each manifest is read once, and the trash's registry and the deletion
    record at most once, however many cases are asked. For whoever goes through all the cases, as the book of records does
    at the start: asked one by one, with something waiting that names no case, each question read the trash again (denied
    on Windows, about a quarter of a second each, under the cadastro lock).

    One instant for all of them. ``apagar`` and ``retomar`` take the cadastro lock, so while the caller holds it no deletion
    begins and none is undone; the removal in the background may still end (SIM to NAO), and a file that stops being
    readable takes a NAO to NAO_SEI. Whoever acts on an answer out of that lock, or much later, asks again.

    ``casos``: the names, each once in the answer, in the order given; one name alone is taken as that case. An entry that
    is not a name (not a text, or an empty one) answers SIM, as there. What cannot be a key has no answer, and neither has
    a case that was not asked: whoever reads the answer of a case reads its own key, and takes a missing one as SIM. With
    no name to answer, nothing is read. The limits of ``pendente_do_caso`` are the limits here; the answers refuse to be
    used as true or false in the same way. Read-only, no lock, never raises."""
    respostas: dict = {}
    try:
        for caso in [casos] if isinstance(casos, str) else casos:
            try:
                respostas[caso] = SIM  # what is not a name; and every name, until the folders are seen
            except TypeError:  # it cannot be a key: no answer
                continue
    except Exception:  # noqa: BLE001 - not a collection of cases (or one that fails halfway): what was asked so far
        pass
    nomes = [caso for caso in respostas if _nome(caso)]
    if nomes:
        visto = _o_que_espera(root)
        respostas.update((caso, _resposta(visto, caso)) for caso in nomes)
    return respostas


def _nome(caso) -> bool:
    """A case that can be answered about: a text, not empty. One that refuses to say whether it is empty (an answer of
    these functions passed back as a case) is not a name."""
    try:
        return isinstance(caso, str) and bool(caso)
    except Exception:  # noqa: BLE001 - the answers never raise
        return False


def _resposta(visto, caso: str) -> Resposta:
    """The answer for one case from what ``_o_que_espera`` saw."""
    if visto is None:
        return SIM
    dos_casos, incerto = visto
    return SIM if caso in dos_casos else NAO_SEI if incerto else NAO


def _o_que_espera(root) -> tuple[set, bool] | None:
    """What the answers of ``pendente_do_caso`` come from, read once: the cases something waits for, and whether something
    waits and no one knows whose. None when the folders themselves cannot be seen. Never raises."""
    try:
        base = Path(root)
        if not stat.S_ISDIR(os.stat(base).st_mode):
            return None
        manifestos = _nomes(base / MANIFESTOS)
        quarentenas = {nome for volume in VOLUMES for nome in _nomes(base / volume / QUARENTENA)}
    except Exception:  # noqa: BLE001 - it never raises; what it could not see counts as pending
        return None
    dos_casos, sem_caso, incerto = set(), set(), False
    for nome in manifestos:
        item_id = nome[:-len('.json')]
        if not nome.endswith('.json'):
            incerto = True  # a stray file: nothing says whose it is
            continue
        quarentenas.discard(item_id)
        try:
            item = _json((base / MANIFESTOS / nome).read_bytes())['item']
            if item['id'] != item_id or not re.fullmatch(lixeira.ID_CASO, item['caso']):
                raise ValueError
            dos_casos.add(item['caso'])
        except Exception:  # noqa: BLE001 - not read, or not recognized
            sem_caso.add(item_id)
    for nome in quarentenas:
        if re.fullmatch(lixeira.ID_CONVERSA, nome):
            sem_caso.add(nome)
        else:
            incerto = True
    casos: dict = {}
    try:
        _casos_de(base, sem_caso, casos)
    except Exception:  # noqa: BLE001 - read in part: what was found counts (SIM for its case), and no one gets NAO
        incerto = True
    return dos_casos | {caso for caso in casos.values() if caso is not None}, incerto or None in casos.values()


AVISO_POR_CONCLUIR = 100  # pendente_do_caso reads one manifest per deletion not settled


def contar_por_concluir(root) -> dict:
    """What makes ``pendente_do_caso`` answer, for the start's notice: manifests, quarantine folders, stray files, folders
    that cannot be listed, and of how many that wait no one knows the case (``sem_caso``: those, and the stray files, make
    the answer NAO_SEI for every case; a folder that cannot be listed makes it SIM). And what waits for a person, counted as
    the resumption counts it (``retomar``; N1 of the Coruja in 6d0a0a9: an item with parts in two volumes was two here and
    one there), each manifest in one number only: ``conflitos``, the ones in that phase that the resumption recognizes;
    ``ilegiveis``, the ones it leaves as they are (``por_ler``: not read, naming no case, or not recognized by
    ``_ler_manifesto``, whatever phase they say); ``orfas``, the ITEMS with something set aside and no manifest file at all
    (the quarantine of a manifest that cannot be read is that manifest's). ``vazias`` are the items whose quarantine folders
    are all real and empty: they hold nothing and wait for no one, and still count for the book until the folder goes.
    Read-only; never raises."""
    return _contar_por_concluir(root)[0]


def _contar_por_concluir(root) -> tuple[dict, list[str]]:
    """``contar_por_concluir``, and the items of ``vazias`` for the notice to name."""
    total = {'manifestos': 0, 'conflitos': 0, 'ilegiveis': 0, 'quarentenas': 0, 'orfas': 0, 'vazias': 0, 'estranhos': 0,
             'nao_listadas': 0, 'sem_caso': 0}
    base, conhecidos, com_manifesto, a_resolver = Path(root), set(), set(), set()

    def nomes(pasta):
        try:
            return _nomes(pasta)
        except OSError:
            total['nao_listadas'] += 1
            return []

    def guarda_algo(volume, nome):
        try:
            return not _quarentena_livre(base, f'{volume}/{QUARENTENA}/{nome}')
        except Exception:  # noqa: BLE001 - counted, never raised: what cannot be looked at may hold something
            return True
    for nome in nomes(base / MANIFESTOS):
        if not nome.endswith('.json'):
            total['estranhos'] += 1
            continue
        total['manifestos'] += 1
        com_manifesto.add(nome[:-len('.json')])
        try:
            item = _ler_estrito(base / MANIFESTOS / nome)['item']
            if item['id'] != nome[:-len('.json')] or not re.fullmatch(lixeira.ID_CASO, item['caso']):
                raise ValueError
            conhecidos.add(item['id'])
        except FileNotFoundError:
            # It left between the listing and this read (the removal in the background ended): it waits for no one and is
            # not one of the count. Counted as unreadable, it gave three false lines in the start's notice (N3 of the
            # Coruja on e2690a4). What it may have left in a quarantine is seen below, as of an item with no manifest.
            total['manifestos'] -= 1
            com_manifesto.discard(nome[:-len('.json')])
            continue
        except Exception:  # noqa: BLE001 - counted, never raised
            total['ilegiveis'] += 1
            a_resolver.add(nome[:-len('.json')])
            continue
        try:  # of a known case: a conflict only when the resumption takes it as one, and never in two numbers
            total['conflitos'] += _ler_manifesto(base / MANIFESTOS / nome)['fase'] == CONFLITO
        except FileNotFoundError:
            pass  # concluded meanwhile
        except Exception:  # noqa: BLE001 - the resumption undoes or concludes nothing by it: it waits too, whatever it says
            total['ilegiveis'] += 1
    sem_manifesto: dict[str, bool] = {}  # item -> whether any of its quarantine folders holds something
    for volume in VOLUMES:
        for nome in nomes(base / volume / QUARENTENA):
            if not re.fullmatch(lixeira.ID_CONVERSA, nome):
                total['estranhos'] += 1
                continue
            total['quarentenas'] += 1
            if nome in conhecidos:
                continue
            a_resolver.add(nome)  # empty or not: ``_o_que_espera`` does not look inside, and the book's answer comes from it
            if nome not in com_manifesto:
                sem_manifesto[nome] = sem_manifesto.get(nome, False) or guarda_algo(volume, nome)
    vazias = sorted(nome for nome, algo in sem_manifesto.items() if not algo)
    total['orfas'], total['vazias'] = len(sem_manifesto) - len(vazias), len(vazias)
    try:
        total['sem_caso'] = sum(caso is None for caso in _casos_de(base, a_resolver).values())
    except Exception:  # noqa: BLE001 - could not be looked up: unknown, all of them
        total['sem_caso'] = len(a_resolver)
    return total, vazias


def avisos_da_subida(root) -> list[str]:
    """The start's lines about the deletions not settled; none when there is nothing to say."""
    t, vazias = _contar_por_concluir(root)
    if not any(t.values()):
        return []
    linhas = [f"Partida: apagamentos definitivos por concluir: {t['manifestos']} manifesto(s), {t['quarentenas']} quarentena(s)."]
    if t['conflitos']:
        linhas.append(f"Partida: {t['conflitos']} apagamento(s) em CONFLITO: o original está na quarentena, fora do backup, à espera "
                      'de uma pessoa. Não volte de versão enquanto houver: uma versão anterior apaga o original. '
                      + NAO_TIRE_O_MANIFESTO)
    esperam = [f'{t[k]} {nome}' for k, nome in (('ilegiveis', 'manifesto(s) que não se lê(em) ou não se reconhece(m)'),
               ('orfas', 'item(ns) com quarentena sem manifesto'), ('estranhos', 'arquivo(s) estranho(s)'),
               ('nao_listadas', 'pasta(s) que não se listam')) if t[k]]
    linhas += _avisos_dos_que_esperam(root)
    if esperam:
        linhas.append('Partida: ' + ', '.join(esperam) + ' nas pastas .apagando.')
    if vazias:
        # Its own line, with the id: counted with the ones "sem manifesto" it sent whoever operates the Mesa after an item
        # that no line named (the lines that name are of what waits, and this waits for no one).
        quais = ', '.join(vazias[:NOMEADOS]) + (f' e mais {len(vazias) - NOMEADOS}' if len(vazias) > NOMEADOS else '')
        linhas.append(f'Partida: {len(vazias)} item(ns) com a pasta de quarentena vazia ({quais}): ela não guarda nada e não espera '
                      'ninguém. A partida a remove quando consegue (pasta em uso ou sem permissão: tenta de novo na próxima). '
                      'Enquanto existir, conta como apagamento por concluir para o livro de registros e para a fonte protegida.')
    if t['nao_listadas']:
        linhas.append('Partida: com uma pasta que não se lista, todas as apurações contam como em apagamento para o livro de registros '
                      'e para a fonte protegida.')
    elif t['sem_caso'] or t['estranhos']:
        linhas.append(f"Partida: {t['sem_caso']} de apuração desconhecida e {t['estranhos']} arquivo(s) estranho(s): enquanto houver, o "
                      'livro de registros e a fonte protegida recebem «não sei» de todas as apurações.')
    if t['manifestos'] > AVISO_POR_CONCLUIR:
        linhas.append(f"Partida: AVISO: mais de {AVISO_POR_CONCLUIR} apagamentos por concluir; cada consulta lê todos (cerca de 170 ms "
                      'com mil).')
    return linhas


def _apuracoes(root, ids) -> dict[str, str]:
    """Known or not, never which: the operator's log is read by whoever keeps the server, of any newsroom."""
    try:
        return {i: 'apuração conhecida' if caso else 'apuração desconhecida' for i, caso in _casos_de(Path(root), ids).items()}
    except (OSError, ValueError):
        return dict.fromkeys(ids, 'apuração desconhecida: não deu para ler a lixeira ou o registro de apagamentos')


ESPERAM_NO_AVISO = 20  # named one by one at the start; the rest is counted


def _avisos_dos_que_esperam(root) -> list[str]:
    """What waits for a person, named, with what the deletion record and the trash say of it. Those are signs for the
    person to decide, never a proof for the program: an id comes back when the trash does. Read-only; never raises."""
    root = Path(root)
    try:
        esperam = _que_esperam(root)
    except (OSError, ValueError):
        esperam = {}  # what cannot be listed is counted by contar_por_concluir
    try:
        for nome in sorted(_nomes(root / MANIFESTOS)):
            try:
                manifesto = _ler_manifesto(root / MANIFESTOS / nome)
                if manifesto['fase'] != 'removendo' and _sem_par(root, manifesto['raizes']):
                    esperam[nome[:-len('.json')]] = 'parte do item não está no lugar nem na quarentena'
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    if not esperam:
        return []
    try:
        linhas_do_registro, ilegiveis = _linhas_do_registro(root)
        registrados = {r['item_id'] for r in linhas_do_registro if isinstance(r.get('item_id'), str)}
    except (OSError, ValueError):
        registrados, ilegiveis = None, 0
    try:
        na_lixeira = {i['id'] for i in ler_json(root / 'lixeira/registro.json')['itens']}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        na_lixeira = None

    def consta(item_id, onde):
        return 'não deu para ler' if onde is None else 'consta' if item_id in onde else 'não consta'
    apuracoes = _apuracoes(root, list(esperam)[:ESPERAM_NO_AVISO])
    linhas = [f'Partida: {i} ESPERA uma pessoa ({motivo}; {apuracoes[i]}): nada dele é apagado nem concluído. No registro '
              'de apagamentos: '
              f'{consta(i, registrados)}. Na lixeira: {consta(i, na_lixeira)}.'
              for i, motivo in list(esperam.items())[:ESPERAM_NO_AVISO]]
    if len(esperam) > ESPERAM_NO_AVISO:
        linhas.append(f'Partida: e mais {len(esperam) - ESPERAM_NO_AVISO} que esperam uma pessoa.')
    if ilegiveis:
        linhas.append(f'Partida: {REGISTRO_APAGAMENTOS} tem {ilegiveis} linha(s) que não se lê(em): uma delas pode ser a de um item '
                      'que espera, e por isso a apuração dele pode constar como desconhecida.')
    linhas.append('Partida: "consta no registro" e "não consta na lixeira" são indício, e não prova, de que o apagamento já tinha '
                  'terminado: confira o conteúdo da quarentena antes de apagar qualquer coisa, porque pode ser o original.')
    return linhas


def _nomes(pasta: Path) -> list[str]:
    """The names in a folder that exists only while there is a deletion to settle: none when it is really absent, from a
    volume that is a folder. A link with no target, and a file where the volume should be (Windows says "not found" to
    both), cannot be listed: FileNotFoundError. A volume that is not there at all is empty, because a new installation has
    neither lixeira/ nor conversas/ until the first use."""
    try:
        with os.scandir(pasta) as itens:
            return [item.name for item in itens]
    except FileNotFoundError:
        if _existe(pasta):
            raise
        try:
            volume = stat.S_ISDIR(os.stat(pasta.parent).st_mode)
        except FileNotFoundError:
            if _existe(pasta.parent):
                raise
            return []
        if not volume:
            raise
        return []


def marcar_pendentes(root, itens: list[dict]) -> list[dict]:
    """The trash list with ``apagamento_pendente`` on each item (the interface disables its buttons) and, on the pending
    ones, ``apagamento_seguram``: what holds each, for the note of the line to say (``_marca``). One reading for all."""
    fases: dict = {}
    try:
        lido = _interrompidos(Path(root).resolve(), fases), fases
    except (OSError, ValueError, KeyError, TypeError):
        return [{**item, 'apagamento_pendente': True} for item in itens]
    return [{**item, **_marca(root, item, lido)} for item in itens]


_PEDIDO = threading.local()


@contextlib.contextmanager
def um_pedido():
    """A request that asks more than once whether a deletion was left halfway writes the line of
    ``conferir_sem_pendencia`` once for each kind of error, not once for each asking (N1 of the Coruja on 8efb1eb4). The
    example's removal is one: the deletion asks, and so does the restore of what the deletion refused. Of this thread
    only, and nothing is kept after the request."""
    anterior = getattr(_PEDIDO, 'ditas', None)
    _PEDIDO.ditas = set() if anterior is None else anterior
    try:
        yield
    finally:
        _PEDIDO.ditas = anterior


def conferir_sem_pendencia(root, item: dict) -> None:
    try:
        seguram = _que_seguram(item, _interrompidos(Path(root).resolve()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # A line for whoever operates the Mesa, whom the sentence tells the person to warn: until now the log had none.
        # The kind of the error and its errno, never its text nor its path (they carry ids). Once for each request: the
        # deletion and the trash's restore call this once; ``pendente``, which the lists call at every reading, is silent.
        numero = errno.errorcode.get(exc.errno) if isinstance(getattr(exc, 'errno', None), int) else None
        erro = f'{type(exc).__name__} ({numero})' if numero else type(exc).__name__
        ditas = getattr(_PEDIDO, 'ditas', None)  # the request that asks twice (``um_pedido``): the same line once
        if ditas is None or erro not in ditas:
            log.warning('Apagamento ou restauração recusados: não deu para conferir se há um apagamento pela metade (%s). '
                        'Nada foi feito.', erro)
        if ditas is not None:
            ditas.add(erro)
        raise ValueError(LEITURA_FALHOU) from None  # not PENDENTE: whether a deletion was left halfway is what is not known
    if seguram:
        raise ValueError(f'{PENDENTE} do item {", ".join(seguram[:NOMEADOS])}.')


def caso_confirmado(root, caso) -> bool:
    """Whether a definitive deletion of the whole case ``caso`` passed the point of no return: a manifest of it says
    ``removendo`` (the next start concludes it), or the deletion record has its line. By what is on the disk, for who must
    record the outcome when the deletion answered an error (the example's removal: ``rotas_primeiro_uso``). Only for an
    id that is never used again, as the example's: a real case's id may be (at the command line), and an old line of the
    record would then answer for the new case. A manifest that cannot be read says nothing here: its item stays pending
    and waits. OSError or ValueError when the manifests' folder or the record cannot be read: that is not an answer."""
    root = Path(root).resolve()
    for nome in _nomes(dentro(root, MANIFESTOS)):
        if not nome.endswith('.json'):
            continue
        try:
            manifesto = _ler_manifesto(_alvo(root, f'{MANIFESTOS}/{nome}'))
        except (FileNotFoundError, ValueError):
            continue  # gone meanwhile (concluded: the record below has it), or one that says nothing
        item = manifesto['item']
        if manifesto['fase'] == 'removendo' and item.get('tipo') == 'caso' and item.get('caso') == caso:
            return True
    return any(registro.get('tipo') == 'caso' and registro.get('caso') == caso for registro in _linhas_do_registro(root)[0])


PASTA_TEM_FSYNC = os.name != 'nt'
SEM_FSYNC = (errno.EINVAL, errno.ENOTSUP)  # what a network mount answers when a folder has no fsync


def _fsync_da_pasta(pasta: Path) -> None:
    """The folder to the disk. Where it has no fsync (EINVAL, ENOTSUP) the deletion goes on, and the log says that there the
    guarantee does not exist: after a power cut the manifest's new name may be missing. Any other error is raised."""
    descritor = os.open(pasta, os.O_RDONLY)
    try:
        os.fsync(descritor)
    except OSError as exc:
        if exc.errno not in SEM_FSYNC:
            raise
        log.warning('Apagamento definitivo: a pasta %s não aceita fsync (%s); ali não há garantia de que o manifesto resista a uma '
                    'queda de energia.', MANIFESTOS, errno.errorcode.get(exc.errno, exc.errno))
    finally:
        os.close(descritor)


# The manifest is written first to a temporary in the manifests' folder, ``<item>.<8 random>.tmp``. One that stays is what
# a write that did not end left (a full disk, a crash before the name changed), and it says nothing: the state is the
# manifest of that item, if there is one. Up to 6d0a0a9 the name was tempfile's own (``tmp`` and 8 random), and a failed
# write left it there for good: the start counted a stray file every time, and the book got "não sei" for every case (R3
# of the Coruja). Every writer of a manifest holds the cadastro lock: under it, a temporary is never one being written.
TEMPORARIO = re.compile(r'[0-9a-f]{32}\.[a-z0-9_]{8}\.tmp')
TEMPORARIO_ANTIGO = re.compile(r'tmp[a-z0-9_]{8}')


def _gravar_manifesto(root: Path, manifesto: dict) -> None:
    """Atomic like ``cadastrar_documentos._atomico``, and on the disk before the name changes: without the fsync a power
    cut may leave the manifest with its name and only zeros inside. The temporary goes when the write fails too."""
    from cadastrar_documentos import _bytes
    caminho = _manifesto(root, manifesto['item']['id'])
    caminho.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=caminho.parent, prefix=f'{caminho.stem}.', suffix='.tmp', delete=False)
    novo = Path(stream.name)
    try:
        with stream:
            stream.write(_bytes(manifesto))
            stream.flush()
            os.fsync(stream.fileno())
        for tentativa in range(TENTATIVAS):
            try:
                os.replace(novo, caminho)
                break
            except PermissionError:  # Windows: another reader or an antivirus holds it for a moment
                if tentativa == TENTATIVAS - 1:
                    raise
                time.sleep(ESPERA_S)
    finally:
        try:
            novo.unlink(missing_ok=True)
        except OSError:  # in use for a moment: the failure that brought us here is the one to say, and the next start
            pass         # or the next deletion removes it (``_limpar_temporarios``)
    if PASTA_TEM_FSYNC:  # the new name too
        _fsync_da_pasta(caminho.parent)


def _limpar_temporarios(root: Path) -> int:
    """Removes the temporaries of manifests that a write left behind, and says so in the log; how many. Only under the
    cadastro lock (every writer holds it, so none of them is being written), only a regular file with one of the two names
    ``_gravar_manifesto`` has given. Anything else in the folder stays, and still counts as a stray file. Never raises."""
    try:
        pasta = dentro(root, MANIFESTOS)
        nomes = [nome for nome in _nomes(pasta) if TEMPORARIO.fullmatch(nome) or TEMPORARIO_ANTIGO.fullmatch(nome)]
    except (OSError, ValueError):
        return 0
    removidos = 0
    for nome in sorted(nomes):
        try:
            if not stat.S_ISREG(os.lstat(pasta / nome).st_mode):
                continue  # a folder or a link of that name is not ours
            os.unlink(pasta / nome)
            removidos += 1
        except OSError as exc:
            log.warning('Apagamento definitivo: temporário de manifesto %s não removido (%s); a próxima partida tenta de novo.',
                        nome, type(exc).__name__)
    if removidos:
        log.warning('Apagamento definitivo: %d temporário(s) de manifesto removido(s) de %s: resto de uma gravação que não '
                    'terminou (disco cheio, ou queda antes de trocar o nome). Nenhum apagamento dependia dele(s).',
                    removidos, MANIFESTOS)
    return removidos


def _depois_da_falha(root: Path, item_id: str) -> str:
    """What to tell the person when writing the point of no return failed: the manifest on the disk says which side of it
    the item is on (the new one may be there: the failure may have come after the name was changed)."""
    try:
        fase = _ler_manifesto(_manifesto(root, item_id), LEITURAS)['fase']
    except (OSError, ValueError):
        return FALHA_SEM_SABER
    return CONFIRMADO_SEM_CONCLUIR if fase == 'removendo' else VOLTA_NA_PARTIDA


def _renomear(root: Path, origem: str, destino: str) -> None:
    alvo = _alvo(root, destino)
    alvo.parent.mkdir(parents=True, exist_ok=True)
    _tentar(lambda caminho: os.rename(caminho, alvo), _alvo(root, origem))


def _desfazer(root: Path, raizes) -> None:
    """Back from the quarantine to where they were, the last renamed first (an OSError leaves the rest)."""
    for origem, destino in reversed(list(raizes)):
        if _existe(_alvo(root, destino)):  # a part that cannot be seen is an OSError, never "nothing to put back"
            try:
                os.lstat(_alvo(root, origem))  # any other error goes up: a file that is there would be replaced (Linux)
            except FileNotFoundError:
                _renomear(root, destino, origem)


# A root put back by someone else while its deletion was half done: ``_desfazer`` never overwrites it, so the original
# stays in the quarantine. The manifest then stays too, in this phase, which never reaches the removal: nothing is
# deleted until a person takes one of the two out of the way, and the next start puts the original back. The backup does
# not wait for it (for ``renomeando`` it waits up to its MARCADOR_IDADE_MAX_S, then goes on and warns) and always warns:
# it names the item and says that the original stayed out (backup._conflitos).
CONFLITO = 'conflito'
NAO_TIRE_O_MANIFESTO = ('Não retire o manifesto de lixeira/.apagando à mão: sem ele, o programa não sabe mais de onde o original '
                        'guardado veio. Tire do caminho a pasta recriada.')
CONFLITO_NO_APAGAR = ('Não foi possível apagar, e o lugar de parte do item foi ocupado antes de ela voltar. O original está '
                      'guardado, nada foi apagado, e o item fica pendente até uma pessoa decidir. Avise a administração.')


def _sobrou(root: Path, raizes) -> bool:
    return any(_existe(_alvo(root, destino)) for _, destino in raizes)


def _guardar_conflito(root: Path, manifesto: dict) -> None:
    if manifesto['fase'] != CONFLITO:
        manifesto['fase'] = CONFLITO
        _gravar_manifesto(root, manifesto)
    log.warning('Apagamento definitivo %s: o lugar de parte do item foi ocupado antes de ela voltar; o original segue '
                'guardado na quarentena, o item fica pendente, e nada é apagado até uma pessoa decidir. %s',
                manifesto['item']['id'], NAO_TIRE_O_MANIFESTO)


def _limpar_quarentena_vazia(root: Path, item_id: str) -> None:
    for volume in VOLUMES:
        pasta = _alvo(root, f'{volume}/{QUARENTENA}/{item_id}')
        if _eh_link(pasta):  # rmdir of a junction removes the junction: what is not ours to remove stays
            continue
        for vazia in (pasta, pasta.parent):
            try:
                vazia.rmdir()
            except OSError:
                break


def _referencia() -> str:
    """Eight hex, never only digits: the interface gets it as a parameter of the error's code, where a text of digits
    arrives as a number, without its leading zeros, and no longer the one written in the log."""
    while True:
        ref = secrets.token_hex(4)
        if not ref.isdigit():
            return ref


def _nada_apagado(identificador, exc: OSError, onde: str) -> str:
    """The fixed refusal for a failure of the system before anything was moved, with a reference; the log gets the same
    reference, where it failed and the kind of error, never the path the error may carry (it has the case's id)."""
    ref = _referencia()
    item = identificador if isinstance(identificador, str) and re.fullmatch(lixeira.ID_CONVERSA, identificador) else '?'
    numero = errno.errorcode.get(exc.errno, exc.errno) if exc.errno is not None else 'sem número'
    log.warning('Apagamento definitivo %s não começou (ref %s): falha %s (%s, %s). Nada foi movido.', item, ref, onde,
                type(exc).__name__, numero)
    return f'{NADA_APAGADO} (ref. {ref}).'


def _quarentena_ocupada(root: Path, relativo: str) -> bool:
    """Something is there: a file, a link, a folder with something in it. OSError when it cannot be seen, which is not
    "something is there": a passing failure made ``apagar`` say that a deletion had been left halfway, with none (N3 of
    the Coruja in 6d0a0a9). For whoever must not act in doubt and can say so; ``_quarentena_livre`` answers False."""
    pasta = _alvo(root, relativo)
    try:
        os.lstat(pasta)
    except FileNotFoundError:
        return False
    if _eh_link(pasta):
        return True
    try:
        return bool(os.listdir(pasta))
    except NotADirectoryError:
        return True  # a file where the folder should be


def _quarentena_livre(root: Path, relativo: str) -> bool:
    """Nothing there, or a real folder seen to be empty: the renames cannot land on anything. In doubt, False."""
    pasta = _alvo(root, relativo)
    try:
        os.lstat(pasta)
    except OSError as exc:
        return isinstance(exc, FileNotFoundError)  # what cannot be seen may be there
    try:
        return not _eh_link(pasta) and not os.listdir(pasta)
    except OSError:  # a file, or a folder that cannot be listed
        return False


def _registrado(root: Path, item_id: str, confirmacao: str) -> bool:
    return any(registro.get('item_id') == item_id and registro.get('confirmacao') == confirmacao
               for registro in _linhas_do_registro(root)[0])


def _concluir_registros(root: Path, manifesto: dict) -> None:
    """Catalog, trash and the deletion record, after the point of no return; idempotent.

    The lists are redone at every start while the manifest is in ``removendo``, even when the record is already there. Do
    not leave early on ``_registrado``: the lists are written without fsync and the record with it, so after a power cut
    the record may be there and the lists not, and the item would stay in the trash with its files gone. The cost: they go
    by the case, so a new case with the same id (command line or local API only) would leave the catalog. To leave early,
    fsync the lists first."""
    item, resumo = manifesto['item'], manifesto['resumo']
    _atualizar_registros(root, item)
    if not _registrado(root, item['id'], resumo['confirmacao']):
        _registrar(root, item, manifesto['quem'], resumo)
    _tirar_do_indice(root, item, manifesto.get('raizes') or ())


def _tirar_do_indice(root: Path, item: dict, raizes=()) -> None:
    """After the point of no return of a whole case's deletion, what the index of the conversations by case kept of it
    leaves too: the marks ``conversas/.por_caso/<case>/<id>`` and their folder, which has the case's name. Before, they
    stayed for ever: the export skips the mark of a conversation that is gone, and nothing else read them.

    Only what is a mark and marks nothing: an empty regular file, named as a conversation whose folder is no longer in
    ``conversas/``. The case's own conversations are in the quarantine by now; the ones deleted before it are gone, and
    so is one that whoever operates the Mesa moved out by hand (deploy/BACKUP.md). The mark of a conversation that is
    there stays (the Mesa makes a conversation's folder before its mark, so a mark never comes before its
    conversation), and so does anything that is not a mark. The folder leaves only when empty, and a folder that is a
    link is not ours to empty.

    It never fails the deletion, which is already confirmed: what does not leave is logged, by the type of the error
    and never by its path (which has the case's id), and stays as it stayed before, read by nobody. Under the cadastro
    lock, as all of ``_concluir_registros``: no case of the same id is created meanwhile. One try at each mark, and the
    first failure ends it: the locks are held. Idempotent, and done again at every start while the manifest is there.

    The log tells the ids of the marks that left and were not of a conversation in this deletion (``raizes``, the
    manifest's): it is the last place that says a conversation moved out by hand was of this case. Put back after it,
    that folder has no case, and the Mesa refuses deletions of other cases for it (deploy/BACKUP.md, "Para devolver")."""
    caso = item.get('caso')
    if item.get('tipo') != 'caso' or not isinstance(caso, str) or not re.fullmatch(lixeira.ID_CASO, caso):
        return
    deste = {par[0][len('conversas/'):] for par in raizes
             if isinstance(par, (list, tuple)) and par and isinstance(par[0], str) and par[0].startswith('conversas/')}
    de_fora = []
    try:
        conversas = root / 'conversas'
        pasta = conversas / INDICE_POR_CASO / caso
        if any(_eh_link(parte) for parte in (conversas, pasta.parent, pasta)):
            log.warning('Apagamento definitivo %s: a pasta do índice das conversas é uma ligação; nada dela foi removido.',
                        item['id'])
            return
        with os.scandir(pasta) as itens:
            nomes = sorted(entrada.name for entrada in itens)
        for nome in nomes:
            if not re.fullmatch(lixeira.ID_CONVERSA, nome):
                continue
            dados = os.lstat(pasta / nome)
            if stat.S_ISREG(dados.st_mode) and dados.st_size == 0 and not _existe(conversas / nome):
                os.unlink(pasta / nome)
                if nome not in deste:
                    de_fora.append(nome)
        sobra = len(os.listdir(pasta))
        if sobra:
            log.warning('Apagamento definitivo %s: a pasta do índice das conversas desta apuração ficou, com %d item(ns) que '
                        'não são marca de conversa apagada.', item['id'], sobra)
            return
        os.rmdir(pasta)
    except FileNotFoundError:
        return  # no conversation of this case was ever marked, or it all left already
    except OSError as exc:
        nome = errno.errorcode.get(exc.errno) if isinstance(exc.errno, int) else None
        log.warning('Apagamento definitivo %s: marcas das conversas no índice não removidas (%s); ninguém as lê, e elas '
                    'ficam.', item['id'], f'{type(exc).__name__} ({nome})' if nome else type(exc).__name__)
    finally:  # what left is told even when a later mark failed
        for inicio in range(0, len(de_fora), MARCAS_POR_LINHA):
            log.warning('Apagamento definitivo %s: saíram do índice %d marca(s) de conversa que não estava(m) neste apagamento: '
                        '%s. É o esperado para conversa apagada antes dele; nada a fazer. Só se uma delas teve a pasta movida '
                        'à mão (deploy/BACKUP.md): apague a pasta movida, que não volta para a Mesa.', item['id'], len(de_fora),
                        ', '.join(de_fora[inicio:inicio + MARCAS_POR_LINHA]))


def _remover_quarentena(root: Path, manifesto: dict) -> bool:
    """Remove the item's quarantine and then its manifest. An OSError (a file in use) leaves both for
    the next start; nothing of it is visible meanwhile."""
    item_id = manifesto['item']['id']
    try:
        for _, destino in manifesto['raizes']:
            entradas: dict[str, tuple[str, int]] = {}
            pastas: list[str] = []
            _varrer(root, destino, entradas, pastas)
            _remover(root, sorted(entradas), pastas)
        _limpar_quarentena_vazia(root, item_id)
        # Without the manifest, what is left would wait for ever. The empty folder whose rmdir failed holds nothing: it
        # does not keep the manifest (P84 (a), R3), and the next start removes it.
        if any(not _quarentena_livre(root, f'{volume}/{QUARENTENA}/{item_id}') for volume in VOLUMES):
            raise OSError(errno.ENOTEMPTY, 'a quarentena não saiu inteira')  # with strerror: the warning below says why
        _manifesto(root, item_id).unlink(missing_ok=True)
        return True
    except (OSError, ValueError) as exc:
        log.warning('Apagamento definitivo %s: arquivos ainda não removidos (%s); a próxima partida conclui.',
                    item_id, getattr(exc, 'strerror', None) or type(exc).__name__)
        return False


def _em_segundo_plano(root: Path, manifesto: dict) -> None:
    chave = (str(root), manifesto['item']['id'])

    def remover():
        try:
            _remover_quarentena(root, manifesto)
        except Exception:  # noqa: BLE001 - the next start concludes; the Mesa goes on
            log.exception('Apagamento definitivo %s: falha ao remover a quarentena.', chave[1])
        finally:
            with _remocoes_trava:
                _remocoes.pop(chave, None)
    with _remocoes_trava:
        if chave in _remocoes:
            return
        thread = threading.Thread(target=remover, daemon=True, name='vlado_apagamento')
        _remocoes[chave] = thread
    thread.start()


def aguardar(prazo: float | None = None) -> bool:
    """Wait for the background removals of this process (tests, orderly shutdown)."""
    limite = None if prazo is None else time.monotonic() + prazo
    while True:
        with _remocoes_trava:
            threads = list(_remocoes.values())
        if not threads:
            return True
        resta = None if limite is None else limite - time.monotonic()
        if resta is not None and resta <= 0:
            return False
        threads[0].join(resta)


def retomar(root, *, segundo_plano: bool = False, espera: float | None = None) -> dict:
    """At the Mesa's start: finish what a crash left. Phase ``renomeando``: the roots go back and the
    item stays whole in the trash; with a root that is in neither place (``_sem_par``), the manifest stays and the item
    waits; a root whose place was taken stays in the quarantine, with its manifest
    (phase ``conflito``), and nothing of it is removed. Phase ``removendo``: catalog, trash and record (without repeating),
    then the removal. In doubt, it waits and deletes nothing (P83 (b), decided by the owner). A manifest that cannot be
    read, or not trusted (``_ler_manifesto``): read again and, if it
    persists, left as it is, with its quarantine: nothing of it is undone, concluded or removed, the item stays pending,
    and the start says so (``por_ler``). A quarantine with no manifest waits too (``orfas``): it may hold an original.
    ``esperam`` is all that waits for a person: those two, the conflicts and the roots in neither place.
    OSError when the manifests' folder cannot be listed. ``espera``: how long to wait for the cadastro lock (the default
    of ``trava_cadastro`` when None)."""
    from cadastrar_documentos import _trava
    root = Path(root).resolve()
    # 'ilegiveis' (concluded without reading) is always 0 now; interface_pesquisa reads the key.
    resumo, pendentes = {'desfeitos': 0, 'concluidos': 0, 'orfas': 0, 'ilegiveis': 0, 'conflitos': 0, 'por_ler': 0,
                         'sem_par': 0, 'esperam': 0}, []
    falhas: list = []
    with _trava(root, **({} if espera is None else {'espera': espera})):
        _limpar_temporarios(root)
        pasta = dentro(root, MANIFESTOS)
        nomes = sorted(n for n in _nomes(pasta) if n.endswith('.json'))  # OSError here stops it all: nothing was seen
        for nome in nomes:
            caminho = pasta / nome
            try:
                manifesto = _ler_manifesto(caminho, LEITURAS if resumo['por_ler'] < REPETIDAS else 1)
            except FileNotFoundError:
                continue  # a removal in the background has just ended
            except ValueError as exc:
                resumo['por_ler'] += 1
                log.warning('Apagamento definitivo: manifesto %s não lido ou não reconhecido (%s); nada é apagado nem concluído '
                            'por ele: o item fica pendente até uma pessoa decidir.', nome, type(exc.__cause__ or exc).__name__)
                continue
            item_id, fase = manifesto['item']['id'], manifesto['fase']
            if fase in ('renomeando', CONFLITO):
                try:
                    _desfazer(root, manifesto['raizes'])
                    if _sobrou(root, manifesto['raizes']):
                        _guardar_conflito(root, manifesto)
                        resumo['conflitos'] += 1
                        continue
                    if _sem_par(root, manifesto['raizes']):
                        resumo['sem_par'] += 1
                        log.warning('Apagamento definitivo %s: parte do item não está no lugar nem na quarentena; o manifesto fica, '
                                    'nada é apagado, e o item espera uma pessoa (um volume pode não estar montado).', item_id)
                        continue
                    _limpar_quarentena_vazia(root, item_id)
                    caminho.unlink(missing_ok=True)
                    resumo['desfeitos'] += 1
                except (OSError, ValueError) as exc:  # ValueError: a path that leaves the data folder (a quarantine that is a link)
                    log.warning('Apagamento definitivo %s: renomeação não desfeita (%s); a próxima partida tenta de novo.',
                                item_id, getattr(exc, 'strerror', None) or type(exc).__name__)
            else:
                try:
                    _concluir_registros(root, manifesto)
                except (OSError, ValueError, KeyError, TypeError) as exc:  # one item never holds the others: raised at the end
                    log.warning('Apagamento definitivo %s: catálogo, lixeira ou registro não concluídos (%s).', item_id, type(exc).__name__)
                    falhas.append(exc)
                    continue
                pendentes.append(manifesto)
                resumo['concluidos'] += 1
        try:
            for item_id in _sem_manifesto(root):
                _limpar_quarentena_vazia(root, item_id)  # rmdir only; the empty one that cannot be removed is no orphan
            for item_id in _orfas(root):
                resumo['orfas'] += 1
                log.warning('Apagamento definitivo: quarentena %s sem manifesto; nada dela é apagado: pode ser o original, e espera '
                            'uma pessoa.', item_id)
        except (OSError, ValueError) as exc:
            log.warning('Apagamento definitivo: quarentena que não se lista (%s); nada dela é apagado.',
                        getattr(exc, 'strerror', None) or type(exc).__name__)
        resumo['esperam'] = resumo['por_ler'] + resumo['orfas'] + resumo['conflitos'] + resumo['sem_par']
    for manifesto in pendentes:
        if segundo_plano:
            _em_segundo_plano(root, manifesto)
        else:
            _remover_quarentena(root, manifesto)
    if falhas:  # after everything else was done: the start tries again in the background, as before
        raise falhas[0]
    return resumo


def retomar_na_partida(root, *, espera: float = 2.0, intervalo: float = 30.0):
    """``retomar`` for the Mesa's start, which never falls for it: the summary, or None when it could not
    run now (cadastro lock busy, a file in use, anything else): then it tries again every ``intervalo``
    seconds in the background until it runs, and the next operation that takes the lock is unaffected."""
    try:
        return retomar(root, segundo_plano=True, espera=espera)
    except Exception as exc:  # noqa: BLE001 - the start goes on; this is retried below
        log.warning('Apagamento definitivo: retomada na partida não concluída (%s); tenta de novo em segundo plano.', exc)

    def tentar_depois():
        while True:
            time.sleep(intervalo)
            try:
                retomar(root, segundo_plano=True)
                log.warning('Apagamento definitivo: retomada concluída em segundo plano.')
                # The start has printed its notices already: what this found (a conflict, what waits) is announced too.
                for aviso in avisos_da_subida(root):
                    log.warning('%s', aviso)
                return
            except Exception as exc:  # noqa: BLE001 - keeps trying; the Mesa goes on
                log.warning('Apagamento definitivo: retomada ainda não concluída (%s).', exc)
    threading.Thread(target=tentar_depois, daemon=True, name='vlado_apagamento_retomada').start()
    return None


def apagar(root, identificador: str, confirmacao: str, *, quem: str, gerenciador=None, ativa=None,
           segundo_plano: bool = False) -> dict:
    """Apaga definitivamente um item da lixeira, se `confirmacao` ainda corresponder ao alcance atual.

    `gerenciador` é o objeto Conversas (usa seu lock e seus contextos); `ativa(caso, conversa)` é
    um callback opcional que devolve True quando há execução ativa para o item. Sob as travas, só a
    conferência e a quarentena; a remoção dos arquivos vem depois, fora delas (em segundo plano com
    `segundo_plano`, como na Mesa).
    """
    root = Path(root).resolve()
    if not isinstance(quem, str) or not quem.strip():
        raise ValueError('Identifique quem confirma o apagamento.')
    if not isinstance(confirmacao, str) or not confirmacao:
        raise ValueError('Confirmação ausente. Consulte o alcance antes de apagar.')
    from contextlib import ExitStack
    from cadastrar_documentos import _trava
    with ExitStack() as pilha:
        if gerenciador is not None:
            pilha.enter_context(gerenciador.lock)
        try:  # the lock that is busy answers its own sentence (a ValueError); this is the system refusing the lock's file
            pilha.enter_context(_trava(root))
        except OSError as exc:  # the last raw answers of the deletion were born here (N2 of the Coruja on e2690a4)
            raise ValueError(_nada_apagado(identificador, exc, 'ao pegar a trava de cadastro')) from exc
        try:  # nothing is moved in here: what the system refuses is told as that, never as its raw error (``NADA_APAGADO``)
            _limpar_temporarios(root)  # what a write that did not end left: with the Mesa up for weeks, not only at the start
            item = _item(root, identificador)
            # A new manifest would overwrite the one the next start needs to put the set-aside roots back.
            conferir_sem_pendencia(root, item)
            if _ativo(root, item, gerenciador, ativa):
                raise ValueError('Há uma execução em andamento. Cancele-a e aguarde o encerramento antes de apagar definitivamente.')
            em_curso = _ferramentas_em_curso(item, gerenciador)
            if em_curso:
                # Refused at once, never waited for: the call that ends writes inside the item, and the confirmation given
                # would no longer hold. The log is for whoever operates the Mesa: a call that never ends asks for a restart.
                for chamada in em_curso:
                    log.warning('Apagamento definitivo %s recusado: ferramenta em curso na conversa %s (apuração %s) há %d s.',
                                item['id'], chamada['conversa'], chamada['caso'], chamada['segundos'])
                raise ValueError(FERRAMENTA_EM_CURSO)
            atual = alcance(root, identificador)
            if not hmac.compare_digest(atual['confirmacao'], confirmacao):
                raise ValueError('O conteúdo do item mudou desde a conferência. Revise o alcance e confirme novamente.')
            raizes = [r for r in atual['raizes'] if _existe(_alvo(root, r))]
            # Identities only, like the deletion record: never the title (the manifest stays until the files go).
            manifesto = {'esquema': 1, 'item': {k: item.get(k) for k in ('id', 'tipo', 'caso', 'conversa', 'rodada')},
                         'fase': 'renomeando', 'quem': quem.strip()[:120],
                         'em_utc': datetime.now(timezone.utc).isoformat(),
                         'raizes': [[r, f'{r.split("/")[0]}/{QUARENTENA}/{item["id"]}/{n}'] for n, r in enumerate(raizes)],
                         'resumo': {k: atual[k] for k in ('conversas', 'rodadas', 'categorias', 'totais', 'confirmacao')}}
            for volume in VOLUMES:  # an orphan of this item that waits: the renames would land on it, and may replace a file
                if _quarentena_ocupada(root, f'{volume}/{QUARENTENA}/{item["id"]}'):  # not seen: OSError, told as that
                    raise ValueError(f'{PENDENTE} do item {item["id"]}.')
            _limpar_quarentena_vazia(root, item['id'])  # rmdir only; the empty one that cannot be removed is used as it is
            if item['tipo'] == 'caso' and None in _casos_de(root, _que_esperam(root)).values():
                manifesto['resumo']['resto_sem_apuracao_conhecida'] = True
        except OSError as exc:
            raise ValueError(_nada_apagado(identificador, exc, 'ao conferir o item')) from exc
        try:
            _gravar_manifesto(root, manifesto)
        except OSError as exc:
            # Nothing was moved either: the renames come after this. The manifest may have got its name (what failed was the
            # folder's fsync): it maps nothing, and goes now, so the item is not held until the next start. Only when it
            # does not go is the person told to wait for the start, which takes it (every root is in its place).
            try:
                _manifesto(root, item['id']).unlink(missing_ok=True)
            except OSError:
                log.warning('Apagamento definitivo %s: nada foi movido e o manifesto gravado não saiu (%s); a partida o retira.',
                            item['id'], type(exc).__name__)
                raise ValueError(INTEIRO_ATE_A_PARTIDA) from exc
            raise ValueError(_nada_apagado(identificador, exc, 'ao gravar o manifesto')) from exc
        try:
            for origem, destino in manifesto['raizes']:
                _renomear(root, origem, destino)
        except OSError as exc:
            try:
                # Every root of the manifest, as the next start does, never only the renames that answered: a rename may
                # move the root and still answer an error (a network mount that loses the reply). Counting the answers,
                # that root stayed in the quarantine, the manifest was removed, and the person read "continua na lixeira"
                # (R2 of the Coruja in 6d0a0a9). Now it goes back, or the manifest, the only map of it, stays.
                _desfazer(root, manifesto['raizes'])
                if _sobrou(root, manifesto['raizes']):
                    _guardar_conflito(root, manifesto)
                    raise ValueError(CONFLITO_NO_APAGAR) from exc
                if _sem_par(root, manifesto['raizes']):
                    raise OSError('parte do item não está no lugar nem na quarentena')
            except OSError:
                # The manifest stays in "renomeando": the next start puts them back. Say so.
                log.warning('Apagamento definitivo %s: renomeação desfeita só em parte; a partida termina.', item['id'])
                raise ValueError(VOLTA_NA_PARTIDA) from exc
            else:
                _limpar_quarentena_vazia(root, item['id'])
                try:
                    _manifesto(root, item['id']).unlink(missing_ok=True)
                except OSError:
                    # Every root is back and the manifest could not be removed: it holds the item until the next start
                    # takes it. Told as that, never as the raw error of the system.
                    log.warning('Apagamento definitivo %s: tudo voltou ao lugar e o manifesto não saiu; a partida o retira.',
                                item['id'])
                    raise ValueError(INTEIRO_ATE_A_PARTIDA) from exc
            raise ValueError('Não foi possível apagar tudo (arquivo em uso ou sem permissão). '
                             'O item continua na lixeira; feche programas que usem esses arquivos e tente de novo.') from exc
        manifesto['fase'] = 'removendo'
        try:
            _gravar_manifesto(root, manifesto)  # the point of no return: a crash from here on concludes
        except OSError as exc:
            raise ValueError(_depois_da_falha(root, item['id'])) from exc
        # No closing point of a deleted folder ever comes: the NOVO files written under it (by a tool call that went on
        # after its turn, for one) stop waiting for it; their paths stayed in the process until its end. Nothing here
        # may raise, past the point of no return: no path is resolved, ``root`` already is.
        from comum import esquecer_pendentes
        for origem, _ in manifesto['raizes']:
            esquecer_pendentes(root / origem)
        for conversa in atual['conversas']:
            if gerenciador is not None:
                contexto = gerenciador.contexts.pop(conversa, None)
                if isinstance(contexto, dict):
                    # What is still on its way holds this same context and reads the mark (codex_apuracao): a closing
                    # point in course has nothing left to close, and writes no failure line for the files that left.
                    contexto['apagada'] = True
                gerenciador.loaded.discard(conversa)
        for conversa, fonte in atual['_danificadas'].items():  # the trace of what went without having been read
            log.warning('Apagamento definitivo %s: a conversa %s não se lia e saiu com a apuração inteira (é dela pelo %s).',
                        item['id'], conversa, fonte)
        try:
            _concluir_registros(root, manifesto)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning('Apagamento definitivo %s: confirmado; catálogo, lixeira ou registro não concluídos (%s); a próxima partida '
                        'conclui.', item['id'], type(exc).__name__)
            raise ValueError(CONFIRMADO_SEM_CONCLUIR) from exc
    if segundo_plano:
        _em_segundo_plano(root, manifesto)
    else:
        _remover_quarentena(root, manifesto)
    return {'estado': 'apagado', 'item': atual['item'], 'categorias': atual['categorias'],
            'totais': atual['totais'], 'aviso_backup': AVISO_BACKUP}
