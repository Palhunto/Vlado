"""O nome público de um documento de fonte protegida (dossiê, P56).

O nome com que um arquivo chegou ao Vlado (``nome_recebido`` e o nome do arquivo na pasta de originais) pode levar à fonte. Quando a pessoa marca um
documento como **fonte protegida** (``origens``), esse nome não aparece para ninguém, em nenhum papel, nem para a equipe que cadastrou, e nunca vai
ao provedor de IA: onde se mostra o documento, mostra-se «Documento de fonte protegida D001». O nome fica só no manifesto congelado, que não muda.

Este módulo é a regra única: ``protegidos`` diz quais documentos de uma apuração são protegidos; ``nome_publico`` dá o nome a mostrar de um documento;
``ocultar`` varre uma resposta ou um texto montado para o modelo e troca, em todo texto, o nome recebido e o nome do arquivo pelo nome público (as
respostas do servidor passam por ela, nas leituras de todo papel); ``ocultar_campos_de_nome`` troca só os campos de nome de quem tem ``documento_id``
protegido (o que vai ao modelo, onde os caminhos que o corpus congelado confere não podem mudar). ``Trocador`` é a troca de ``ocultar`` com a
leitura feita uma vez, para quem passa muitos valores seguidos (a exportação da apuração inteira, ``exportar_caso``). Sem modelo e sem rede.
"""
from __future__ import annotations

from pathlib import PurePosixPath
import re
import threading

from comum import dentro, ler_json

ROTULO = 'Documento de fonte protegida {}'
# A received name written inside a line of system text (the round's receipt, recibo_da_rodada): no line break or control
# character (it would open a line of its own), and no « » (it would close its own quotes and write outside them as if it
# were the system: B1 of the Coruja on 3869d07a). ‹ › stand for the guillemets.
_QUEBRAS = re.compile(r'[\x00-\x1f\x7f\x85\u2028\u2029]+')
_ASPAS = str.maketrans({'«': '‹', '»': '›'})
HASH_OMITIDO = 'hash omitido'
_HASH = re.compile(r'[0-9a-f]{64}')


def nome_em_linha(valor) -> str:
    """``valor`` as it is written inside a line of system text: '' when it is not a name."""
    return _QUEBRAS.sub(' ', valor).translate(_ASPAS).strip() if isinstance(valor, str) else ''
CAMPOS_DE_NOME = ('nome_documento', 'nome_recebido', 'nome')


def rotulo(documento_id) -> str:
    return ROTULO.format(documento_id)


ARQUIVOS_DO_SISTEMA = frozenset({'.DS_Store', 'desktop.ini'})  # só estes dois nomes de arquivo; qualquer outro, e qualquer pasta, não se atribui
_EVENTO = re.compile(r'\d{8}_[a-f0-9]{32}\.json')
# O que o livro de registros (P66) diz de um registro de origem, para quem confere (a tela mostra só quantos são). Sem registro: o livro da apuração.
_ERRO_DO_LIVRO = {
    'registro_ausente': 'O registro de origem sumiu; o livro de registros da apuração o tinha.',
    'evento_retirado': 'O registro de origem perdeu um evento que o livro de registros viu.',
    'evento_diferente': 'O último evento do registro de origem não é o que o livro de registros viu.',
    'evento_sem_linha': 'O registro de origem tem um evento que o livro de registros não viu.',
    'registro_sem_linha': 'O registro de origem não está no livro de registros da apuração.',
    'evento_ilegivel': 'O último evento do registro de origem não pôde ser lido.',
    'pendente': 'Uma gravação do registro de origem não terminou; salvar esse mesmo registro de novo encerra a pendência.',
}
# A pendência do PRIMEIRO evento de um registro que não chegou a existir (R1 da Coruja no 6bcf92df): não há registro para salvar de novo. Só a mesma
# tentativa da tela a encerra (o identificador do registro vem dela), e só numa Mesa com contas: sem contas, o token da página é sorteado a cada
# partida, e a mesma tela ouve 403 depois que a Mesa volta (barra da Coruja no cfc8ca73, medida com duas Mesas na mesma pasta). A página recarregada
# ou a sugestão usada de novo fazem outro registro, que não a encerra. Fora disso, só quem administra a instalação, com a Mesa parada. O ato de
# abandonar essa gravação pela tela é decisão do dono.
_PENDENTE_SEM_REGISTRO = ('Uma gravação de registro de origem não terminou, e o registro não chegou a existir. Numa Mesa com contas, repetir o '
                          'envio na mesma tela, sem recarregar a página, encerra a pendência; recarregar a página ou usar a sugestão de novo '
                          'cria outro registro, que não a encerra. Numa Mesa sem contas, e em qualquer outro caso, quem administra a '
                          'instalação encerra a pendência com a Mesa parada: '
                          'python scripts/ativar_livro.py --servidor-parado --encerrar-pendencia {caso} {registro} --razao queda_na_gravacao')


def _pasta_vazia(caminho) -> bool:
    try:
        return caminho.is_dir() and not any(caminho.iterdir())
    except OSError:
        return False


def _varrer_origens(root, case) -> dict:
    """Lê **direto do disco** tudo o que há na pasta dos registros de origem da apuração, sem validar a cadeia, e aplica a regra da **união**: um documento é
    protegido se **qualquer** registro, em qualquer versão e em qualquer evento, o marca como ``fonte_protegida``. Nunca vale "o mais velho" nem "o
    primeiro" (o dicionário ``origens.por_documento`` escolhe um registro por documento: a união não).

    O que não se atribui com certeza a um documento põe **todos** os documentos da apuração em proteção até alguém conferir: registro divergente (histórico
    que não fecha), arquivo ilegível ou sem documento, tipo desconhecido, pasta ou arquivo com nome fora do padrão (sufixo, maiúsculas, arquivo no lugar
    de pasta) e a listagem que falha. E o que o livro de registros acusa (``_conferir_no_livro``): o evento trocado por outro **válido**, que a leitura
    daqui aceita, o retirado, o registro que sumiu. Devolve ``{marcados, citados, registros, todos}``."""
    saida = {'marcados': set(), 'citados': set(), 'registros': [], 'todos': False}
    try:
        import origens  # adiado: origens importa o caderno, que usa este módulo
        pasta = origens.COLECAO.pasta(root, case)
        padrao_id, tipos = origens.COLECAO.id, set(origens.TIPOS)
        for caminho in (pasta, pasta.parent):  # quadros/origens (ou quadros) virado arquivo: o caminho existe e não é pasta, e nada se atribui
            if caminho.exists() and not caminho.is_dir():
                raise OSError('A pasta dos registros de origem virou arquivo.')
        entradas = sorted(pasta.iterdir()) if pasta.is_dir() else []
        divergentes = {i['id']: i.get('erro') for i in origens.COLECAO.listar(root, case) if i.get('divergente')}
    except (ValueError, OSError, KeyError, TypeError):
        saida['todos'] = True
        saida['registros'].append({'id': 'origens', 'erro': 'A pasta dos registros de origem não se lê (virou arquivo ou a listagem falhou): não se atribui a nenhum documento.',
                                   'documento_id': None})  # o inventário diz por que todos estão protegidos
        return saida
    por_registro = {}
    for entrada in entradas:
        if entrada.name.startswith('.preparacao_'):
            continue  # a preparação de uma gravação em curso (``pasta_preparacao``): ainda não é registro
        if entrada.name == '.trava' and _pasta_vazia(entrada):
            continue  # a trava de uma gravação em curso (``evidencias._trava``), vazia: não esconde registro (com algo dentro, é registro fora do padrão)
        if entrada.is_file() and entrada.name in ARQUIVOS_DO_SISTEMA:
            continue  # o que o sistema de arquivos deixa para trás: não é registro nem o esconde (só estes dois nomes, e só arquivo, nunca pasta)
        if not entrada.is_dir() or not re.fullmatch(padrao_id, entrada.name):
            saida['todos'] = True
            saida['registros'].append({'id': entrada.name, 'erro': 'Registro de origem fora do padrão: não se atribui a nenhum documento.', 'documento_id': None})
            continue
        citados, certo = set(), True
        try:
            arquivos = sorted(entrada.iterdir())
        except OSError:
            arquivos, certo = [], False
        for arquivo in arquivos:
            if arquivo.is_file() and arquivo.name in ARQUIVOS_DO_SISTEMA:
                continue
            if arquivo.is_dir() or not _EVENTO.fullmatch(arquivo.name):
                certo = False
                continue
            try:
                estado = (ler_json(arquivo) or {}).get('estado')
            except (OSError, ValueError, AttributeError):
                certo = False
                continue
            documento = estado.get('documento_id') if isinstance(estado, dict) else None
            if not isinstance(documento, str) or not documento:
                certo = False
                continue
            citados.add(documento)
            if estado.get('tipo') == 'fonte_protegida':
                saida['marcados'].add(documento)
            elif estado.get('tipo') not in tipos:
                certo = False  # tipo errado
        if not arquivos:
            certo = False
        saida['citados'] |= citados
        por_registro[entrada.name] = citados
        if entrada.name in divergentes or not certo:
            saida['todos'] = True
            saida['registros'].append({'id': entrada.name, 'erro': divergentes.get(entrada.name) or 'Registro de origem ilegível ou fora do padrão.',
                                       'documento_id': sorted(citados)[0] if len(citados) == 1 else None})
    _conferir_no_livro(root, case, saida, por_registro)
    return saida


def _conferir_no_livro(root, case, saida, por_registro) -> None:
    """O livro de registros (P66, commit 4) contra a pasta das origens. Antes dele, trocar o único evento de um registro de fonte protegida por outro
    **válido** (um ``remetente_institucional``, com a mesma cadeia), retirar o último evento ou apagar a pasta do registro passava pela leitura acima, e o
    documento perdia a proteção. Agora qualquer problema do livro põe **todos** os documentos em proteção, como o registro divergente: o registro que
    sumiu, o evento retirado, trocado ou que o livro não viu, a gravação que não terminou (até a pessoa salvar o mesmo registro de novo, ou repetir a mesma tentativa, ou o operador) e o
    estado do livro que fecha (apuração que o produto não ativou, livro ausente ou diferente da ficha). Com o livro ``inativo`` (a primeira passada nunca
    rodou), nada muda. Um registro já listado acima não entra duas vezes."""
    import livro_ativacao  # adiado, como origens: só quem confere precisa dele
    problemas = livro_ativacao.problemas_de(root, case, 'origens')
    if not problemas:
        return
    saida['todos'] = True
    listados = {r['id'] for r in saida['registros']}
    for p in problemas:
        if p['id'] is not None and p['id'] in listados:
            continue
        citados = por_registro.get(p['id']) or set()
        if p['problema'] == 'pendente' and p['id'] is not None and p['id'] not in por_registro:
            erro = _PENDENTE_SEM_REGISTRO.format(caso=case, registro=p['id'])
        else:
            erro = _ERRO_DO_LIVRO.get(p['problema']) or f'O livro de registros da apuração não deixa conferir as origens ({p["problema"]}).'
        saida['registros'].append({'id': p['id'], 'erro': erro, 'documento_id': sorted(citados)[0] if len(citados) == 1 else None})
        listados.add(p['id'])


def divergencias(root, case) -> dict:
    """Os registros de origem **divergentes**, ilegíveis ou fora do padrão da apuração e o que a proteção faz: ``{registros: [{id, erro, documento_id}],
    documentos: {os documentos que esses registros citam}, todos: bool}``. ``todos`` verdadeiro põe todos os documentos da apuração em proteção (a
    proteção **falha fechada**), até alguém conferir."""
    v = _varrer_origens(root, case)
    return {'registros': v['registros'], 'documentos': set(v['citados']) if v['todos'] else set(), 'todos': v['todos']}


def protegidos(root, case) -> frozenset:
    """Os documentos da apuração tratados como fonte protegida, pela regra da **união** (``_varrer_origens``): os marcados em qualquer registro, versão ou
    evento, e, se algum registro não se atribui com certeza ou o livro de registros acusa alguma coisa, **todos** os documentos da apuração. Vazio se a
    apuração não tem origem registrada e o livro não acusa nada."""
    v = _varrer_origens(root, case)
    ids = set(v['marcados'])
    if v['todos']:
        try:
            import caderno
            origem, _ = caderno.contexto(root, case)
            ids |= {doc['id'] for doc in origem['manifesto']['documentos'] if isinstance(doc.get('id'), str)}
        except (ValueError, OSError, KeyError, TypeError):
            pass
        ids |= v['citados']
    return frozenset(ids)


def nome_publico(root, case, documento_id, nome=None, *, protegidos_do_caso=None) -> str | None:
    """O nome a mostrar do documento: «Documento de fonte protegida D001» se ele é protegido, senão ``nome`` como veio. ``protegidos_do_caso``: o
    conjunto já lido (para quem mostra muitos documentos de uma vez)."""
    conjunto = protegidos(root, case) if protegidos_do_caso is None else protegidos_do_caso
    return rotulo(documento_id) if documento_id in conjunto else nome


def _nomes_dos_recibos(root, documentos, ids) -> set:
    """``(nome, documento_id)`` de cada linha dos recibos do cadastro cujo documento é protegido. O mesmo conteúdo recebido sob outro nome
    («relato (1).pdf» e «relato.pdf» no mesmo lote, ou reenviado com outro nome num lote seguinte) é uma linha do recibo com o seu nome e o
    ``documento_id`` do documento, mas não é o ``nome_recebido`` dele: sem isto a troca por par não o alcança. Um recibo que não se lê fica de
    fora: quem o exporta também não o lê."""
    nomes = set()
    for registro in documentos.get('registros_cadastro') or []:
        nomes.update(par for par in _nomes_de_um_recibo(root, registro) if par[1] in ids)
    return nomes


def recibos_conferidos(root, manifesto) -> bool:
    """Every cadastro receipt the manifest lists is there and is the one it recorded: the SHA-256 the manifest keeps for it, or, in a
    record without one, a receipt that reads with its list of files. False when one is in zeros, cut, deleted or out of shape: the names
    under which a protected document arrived again (``_nomes_dos_recibos``) are then not known, and whoever shows names fails closed
    (R1 of the Lince on 1c27e79f)."""
    registros = manifesto.get('registros_cadastro') if isinstance(manifesto, dict) else None
    if registros is None:
        return True
    if not isinstance(registros, list):
        return False
    for registro in registros:
        if not isinstance(registro, dict) or not isinstance(registro.get('arquivo'), str):
            return False
        try:
            if isinstance(registro.get('sha256'), str):
                if _sha256_do_recibo(root, registro['arquivo']) != registro['sha256']:
                    return False
            elif not isinstance((ler_json(dentro(root, registro['arquivo'])) or {}).get('arquivos'), list):
                return False
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
    return True


# N1 of the Lince on b0eae919: with a protected document every question hashed every receipt (1,002 receipts: 1.39 s a question).
# The SHA-256 of a receipt is kept between questions with the path ``dentro`` resolved and the file's whole identity (size, mtime,
# ctime, inode, device, as comum._identidade), and only when the file was last written more than comum.FOLGA_HASH_NS ago (the
# racy-git rule of comum.sha256). A receipt written in zeros, cut, deleted or swapped for another file changes its identity: it is
# resolved (``dentro``) and hashed again, and still fails closed. Most of the time went to resolving the paths (``dentro``), not to
# the hash: a hit costs one stat. P52 keeps the other hashes inside one request; this cache trusts the identity only here, where
# the names of every receipt are also kept by the SHA-256 the manifest records (_NOMES_POR_RECIBO).
_HASH_POR_RECIBO: dict = {}
_HASH_LIMITE = 20000
_HASH_TRAVA = threading.Lock()
# The window of two threads (Tranca on d1ebb99c, measured with the order forced): question 2 reads the genuine receipt for the
# hash; the receipt is written in zeros with the same identity; question 1 (names cold) forgets the hash and reads the zeros;
# question 2 keeps the genuine hash; question 1 confers on it, and the copy's name went in one question. Each forgetting adds
# one to the receipt's generation (under _HASH_TRAVA), and a hash is kept only when the generation did not change since before
# its reading. When the table of generations fills it is emptied and the epoch goes up, so a generation that starts again at
# zero never looks like the one read before.
_GERACAO_DO_RECIBO: dict = {}
_EPOCA_DAS_GERACOES = [0]


def _geracao(chave):
    """The receipt's generation, as a value to compare; call under _HASH_TRAVA."""
    return (_EPOCA_DAS_GERACOES[0], _GERACAO_DO_RECIBO.get(chave, 0))


def _esquecer_hash(chave):
    """Forget the kept hash of the receipt ``chave`` and add one to its generation: a reading already under way is not kept."""
    with _HASH_TRAVA:
        _HASH_POR_RECIBO.pop(chave, None)
        if chave not in _GERACAO_DO_RECIBO and len(_GERACAO_DO_RECIBO) >= _HASH_LIMITE:
            _GERACAO_DO_RECIBO.clear()
            _EPOCA_DAS_GERACOES[0] += 1
        _GERACAO_DO_RECIBO[chave] = _GERACAO_DO_RECIBO.get(chave, 0) + 1


def _sha256_do_recibo(root, arquivo) -> str:
    """The SHA-256 of the receipt ``arquivo`` (relative to ``root``), from _HASH_POR_RECIBO when the file the path resolved to
    still has the identity it had when it was hashed. Raises as ``dentro`` and the reading do (a deleted receipt: OSError)."""
    import os
    import time
    import comum
    chave = (os.fspath(root), arquivo)
    with _HASH_TRAVA:
        guardado = _HASH_POR_RECIBO.get(chave)
        geracao = _geracao(chave)  # before the reading: a forgetting while it runs leaves the hash unkept
    if guardado is not None:
        try:
            if comum._identidade(os.stat(guardado[0])) == guardado[1]:
                return guardado[2]
        except OSError:
            pass  # deleted or out of reach: resolved and read again below, and that raises
    caminho = os.fspath(dentro(root, arquivo))
    antes = comum._identidade(os.stat(caminho))
    digest = comum._hash_do_arquivo(caminho)
    depois = os.stat(caminho)
    if comum._identidade(depois) == antes and time.time_ns() - depois.st_mtime_ns > comum.FOLGA_HASH_NS:
        with _HASH_TRAVA:
            if _geracao(chave) == geracao:
                if len(_HASH_POR_RECIBO) >= _HASH_LIMITE:
                    _HASH_POR_RECIBO.clear()
                _HASH_POR_RECIBO[chave] = (caminho, antes, digest)
    else:
        with _HASH_TRAVA:
            _HASH_POR_RECIBO.pop(chave, None)
    return digest


# R2 of the Coruja on 7fc72eb9: every answer of a case with a protected source read every receipt (~0.8 ms each, no cap on
# batches). The names of a receipt are kept by the SHA-256 the manifest records for it: a receipt written again is another key.
_NOMES_POR_RECIBO: dict = {}
_NOMES_LIMITE = 4096
_NOMES_TRAVA = threading.Lock()


def _nomes_de_um_recibo(root, registro) -> tuple:
    """``(nome, documento_id)`` of every line of one receipt of the cadastro; () when it does not read or is out of shape (N2 of the
    Coruja on 7fc72eb9: a list that is not a list made every answer of the case fail)."""
    if not isinstance(registro, dict) or not isinstance(registro.get('arquivo'), str):
        return ()
    digest = registro.get('sha256') if isinstance(registro.get('sha256'), str) else None
    chave = (str(root), registro['arquivo'], digest)
    if digest is not None:
        with _NOMES_TRAVA:
            guardado = _NOMES_POR_RECIBO.get(chave)
        if guardado is not None:
            return guardado
    # B1 and N1 of the Lince on b73f752d (her lines): when the names come from the disk, the hash kept for this receipt is
    # forgotten and read again in the same question (a receipt in zeros with the same identity no longer passes on the kept
    # hash), and the names are kept only when the receipt read is the one the manifest recorded (a receipt swapped for another
    # readable JSON and put back no longer leaves the other's names under the right hash).
    if digest is not None:
        import os
        _esquecer_hash((os.fspath(root), registro['arquivo']))
    try:
        recibo = ler_json(dentro(root, registro['arquivo']))
    except (OSError, ValueError, KeyError, TypeError):
        return ()  # not kept: a receipt that does not read now may read later
    linhas = recibo.get('arquivos') if isinstance(recibo, dict) else None
    nomes = tuple(sorted({(linha['nome_recebido'], linha['documento_id']) for linha in (linhas if isinstance(linhas, list) else [])
                          if isinstance(linha, dict) and isinstance(linha.get('documento_id'), str)
                          and isinstance(linha.get('nome_recebido'), str) and linha['nome_recebido']}))
    try:
        confere = digest is not None and _sha256_do_recibo(root, registro['arquivo']) == digest
    except (OSError, ValueError, KeyError, TypeError):
        confere = False
    if confere:
        with _NOMES_TRAVA:
            if len(_NOMES_POR_RECIBO) >= _NOMES_LIMITE:
                _NOMES_POR_RECIBO.clear()
            _NOMES_POR_RECIBO[chave] = nomes
    return nomes


def _pares(root, case, ids) -> list[tuple[str, str]]:
    """Cada texto que identifica um documento protegido (o nome do arquivo na pasta de originais, o nome recebido e os outros nomes com que o mesmo
    conteúdo chegou, dos recibos do cadastro) e o que o substitui, do maior ao menor, para que o nome do arquivo (que contém o nome recebido) seja
    trocado antes."""
    try:
        import caderno
        origem, _ = caderno.contexto(root, case)
        manifesto = origem['manifesto']
        documentos = manifesto['documentos']
    except (ValueError, OSError, KeyError, TypeError):
        return []
    pares = [(nome, rotulo(documento_id)) for nome, documento_id in _nomes_dos_recibos(root, manifesto, ids)]
    for doc in documentos:
        if doc.get('id') not in ids:
            continue
        arquivo = PurePosixPath(str(doc.get('arquivo') or '')).name
        if arquivo:
            pares.append((arquivo, doc['id']))
        nome = doc.get('nome_recebido')
        if isinstance(nome, str) and nome:
            pares.append((nome, rotulo(doc['id'])))
    # Each name also as a line of system text writes it (nome_em_linha): the receipt of a round frozen before the document
    # became protected has the name in that form (B2 of the Coruja on 3869d07a).
    pares += [(nome_em_linha(velho), novo) for velho, novo in pares if nome_em_linha(velho) not in ('', velho)]
    return sorted(set(pares), key=lambda p: -len(p[0]))


def _hashes(root, case, ids) -> tuple:
    """The SHA-256 of each protected document of ``case``."""
    try:
        import caderno
        origem, _ = caderno.contexto(root, case)
        documentos = origem['manifesto']['documentos']
    except (ValueError, OSError, KeyError, TypeError):
        return ()
    return tuple(sorted({d['sha256'] for d in documentos if d.get('id') in ids and isinstance(d.get('sha256'), str)
                         and _HASH.fullmatch(d['sha256'])}))


def _trocar_hashes(valor, hashes):
    """A protected document's SHA-256 written inside a text (the round's receipt: «(SHA-256 …)») becomes «hash omitido». A string
    that is the hash and nothing else stays: it is a field that identifies the file to the machinery (original_sha256), as before."""
    if isinstance(valor, str):
        if valor not in hashes:
            for h in hashes:
                if h in valor:
                    valor = valor.replace(h, HASH_OMITIDO)
        return valor
    if isinstance(valor, dict):
        return {k: _trocar_hashes(v, hashes) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_trocar_hashes(v, hashes) for v in valor]
    if isinstance(valor, tuple):
        return tuple(_trocar_hashes(v, hashes) for v in valor)
    return valor


def _trocar(valor, pares):
    if isinstance(valor, str):
        for velho, novo in pares:
            if velho in valor:
                valor = valor.replace(velho, novo)
        return valor
    if isinstance(valor, dict):
        return {k: _trocar(v, pares) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_trocar(v, pares) for v in valor]
    if isinstance(valor, tuple):
        return tuple(_trocar(v, pares) for v in valor)
    return valor


class Trocador:
    """A troca de ``ocultar`` com os protegidos e os pares lidos **uma vez**, para quem passa muitos valores da mesma apuração seguidos (a exportação
    da apuração inteira, PROD-08, sob a trava de leitura do cadastro, em que as origens não mudam). Mesma regra e mesmo resultado que ``ocultar`` a
    cada valor. ``protegidos``: o conjunto lido, o mesmo que decide o que fica de fora; ``protegidos_do_caso``: o conjunto já lido por quem chama."""

    hashes = ()  # a Trocador built without __init__ (tests) swaps names only

    def __init__(self, root, case, protegidos_do_caso=None):
        self.protegidos = frozenset(protegidos(root, case) if protegidos_do_caso is None else protegidos_do_caso)
        self.pares = tuple(_pares(root, case, self.protegidos)) if self.protegidos else ()
        # The hash of a protected document written inside a text (_trocar_hashes): in ocultar (B2 of the Coruja on 3869d07a) and in
        # the whole investigation's export (Maestro, 18/12), never in a field that is the hash and nothing else.
        self.hashes = _hashes(root, case, self.protegidos) if self.protegidos else ()

    def __call__(self, valor):
        return _trocar_hashes(_trocar(valor, self.pares), self.hashes) if self.protegidos else valor

    def restou(self, texto: str) -> bool:
        """Se ``texto`` ainda traz um nome que a troca esconde: o que ela não alcança (a chave de um dicionário, por exemplo). O rótulo que já
        substituiu um nome não conta (o nome recebido pode estar dentro dele: «fonte», «D001»). Quem exporta deixa de fora o que isso pega."""
        for _, novo in self.pares:
            texto = texto.replace(novo, '\x00')  # um separador: o nome não se forma juntando o que vem antes e depois do rótulo
        return any(velho in texto for velho, _ in self.pares)


def ocultar(root, case, valor):
    """``valor`` (resposta, texto, estrutura) sem o nome recebido nem o nome do arquivo de nenhum documento protegido da apuração ``case``. O que não
    tem apuração, ou não tem documento protegido, volta como está (e sem custo: só lê a lista de origens)."""
    if not isinstance(case, str) or not case:
        return valor
    return Trocador(root, case)(valor)


def ocultar_campos_de_nome(root, case, valor):
    """Troca, em toda estrutura que tenha ``documento_id`` protegido, os campos de nome (``nome_documento``, ``nome_recebido``, ``nome``) pelo nome
    público. Serve ao que vai ao modelo: os caminhos de arquivo, que o corpus congelado confere, não mudam."""
    ids = protegidos(root, case) if isinstance(case, str) and case else frozenset()
    if not ids:
        return valor

    def varrer(v):
        if isinstance(v, dict):
            identificador = v.get('documento_id') or v.get('id')
            saida = {k: varrer(x) for k, x in v.items()}
            if identificador in ids:
                for campo in CAMPOS_DE_NOME:
                    if campo in saida and saida[campo] is not None:
                        saida[campo] = rotulo(identificador)
            return saida
        if isinstance(v, list):
            return [varrer(x) for x in v]
        return v
    return varrer(valor)
