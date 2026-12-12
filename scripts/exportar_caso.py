"""A apuração inteira num ZIP, pela Mesa (PROD-08, Onda 4 item 7; o conteúdo aprovado pelo Maestro em 04/12).

Quem baixa leva o que a apuração tem e confere cada arquivo sem o Vlado:

- Na raiz, os nomes do pacote do dossiê (``dossie_pacote``): ``COMO_CONFERIR.txt`` (o que é, como conferir, o que fica de fora e por
  quê), ``hashes.txt`` (o formato do ``sha256sum -c``) e ``manifesto_da_exportacao.json`` (apuração, título, data UTC, versão, cada
  arquivo com SHA-256 e bytes, o que ficou de fora com o motivo, o que a proteção da fonte alterou). Mais ``leitura/caderno.md``, o
  mesmo arquivo de ``apuracao-exportar``.
- O resto no desenho do servidor. ``casos/<caso>/``: os originais e os derivados de cada cadastro, o manifesto congelado, os quadros,
  LAI, diligências, caderno, notas (``apuracao/``), fontes da web capturadas, a procedência dos downloads, o livro de registros e, dos
  dossiês gerados, os arquivos que ainda se entregam (``dossies.localizar``). ``execucoes/<caso>/<rodada>/``: das rodadas concluídas,
  a pergunta, as etapas 04 a 08, os achados revisados e a revisão humana. ``conversas/<id>.json``: de cada conversa, título, perguntas
  e as rodadas geradas; nada do resto dela (conta, fio, modelo, estado). A conversa que não se lê (zerada por uma queda e sem a cópia de
  fecho, por exemplo) fica de fora com o motivo, e o resto sai.

Fonte protegida (P56): o original e os derivados de um documento protegido ficam de fora, citados só pelo identificador. Todo arquivo
de texto do Vlado (JSON, JSONL, MD, TXT, TSV, CSV), o fim de cada caminho e o que esta exportação escreve passam pela troca de
``fonte_protegida`` (a mesma das respostas do servidor); o arquivo que ela mudou fica marcado no manifesto, porque o hash dele não confere
mais com o do servidor. O que a troca não alcança (um nome numa chave, um texto que não se lê) fica de fora. Os originais recebidos e os
binários (PDF e pacote dos dossiês, por exemplo) vão como estão.

Nunca entram: nada fora da pasta da apuração, das rodadas dela e das conversas dela (segredos, contas, ajustes, gasto e cota ficam
fora sem ser lidos); dentro delas, uso e custo das chamadas, travas, os rascunhos de cada conta, o que está na lixeira, a marca do
exemplo e os arquivos de apoio (travas, temporários, cópias de fecho, quarentena). Nada de outra apuração ou redação; nenhum caminho vem
do cliente; nenhuma ligação é seguida. A rodada que não estava concluída quando a trava foi pega não entra (a pergunta dela fica na
conversa); a que recomeça durante a exportação, também não.

Vagas (B1 da Coruja no 20577e64): no máximo ``VAGAS`` exportações ao mesmo tempo nesta Mesa, da montagem ao fim do envio (cada uma tem
um temporário de até 512 MB no disco do servidor e segura a trava de leitura enquanto monta); a seguinte é recusada na hora, com
``SEM_VAGA``, antes de abrir o temporário. A vaga é da instalação (um processo), não de quem pede.

Tamanho: até ``dossie_pacote.LIMITE_DO_PACOTE`` (512 MB de conteúdo); acima disso, recusa (a cópia completa é do administrador, com
``backup.py``). O ZIP é montado no arquivo aberto que quem chama passa (temporário, em disco), um arquivo da apuração por vez; os já
comprimidos não são comprimidos de novo. Determinístico como o pacote do dossiê: datas fixas, ordem fixa (os mesmos arquivos e a mesma
hora dão os mesmos bytes). Quem chama segura a trava de leitura do cadastro e já conferiu a apuração e o papel; o envio corre fora da
trava. Só lê: nada se grava na instalação. Sem modelo e sem rede.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import threading
import zipfile

import apuracao
import caderno
import codex_apuracao
from comum import VERSAO_PROMPTS, dentro, ler_json
import dossie_pacote
import dossies
import exportar_apuracao
import fonte_protegida
import lixeira

FORMATO = 1
LIMITE = dossie_pacote.LIMITE_DO_PACOTE
BLOCO = 1024 * 1024
VAGAS = 2  # exportações ao mesmo tempo nesta Mesa (B1 da Coruja no 20577e64): no pior caso, 2 temporários de 512 MB no disco do servidor
_VAGAS = threading.BoundedSemaphore(VAGAS)
COMO_CONFERIR, HASHES, MANIFESTO, CADERNO = 'COMO_CONFERIR.txt', 'hashes.txt', 'manifesto_da_exportacao.json', 'leitura/caderno.md'
# Na pasta da apuração, o que entra (pastas e arquivos de primeiro nível). ``dossies`` entra à parte: só o que ainda se entrega.
ENTRADAS = frozenset({'apuracao', 'caderno', 'cadastros', 'diligencias', 'fontes_web', 'lai', 'livro', 'manifesto.json',
                      'procedencia_downloads.tsv', 'quadros'})
FORA = {'rascunhos': ('rascunhos_de_conta', 'Os rascunhos são de cada conta e ficam com ela.'),
        'exemplo.json': ('marca_do_exemplo', 'A marca interna da apuração de exemplo não entra.')}
TEXTO = frozenset({'.json', '.jsonl', '.md', '.txt', '.tsv', '.csv'})
JA_COMPRIMIDOS = frozenset({'.zip', '.docx', '.xlsx', '.pptx', '.odt', '.ods', '.odp', '.jpg', '.jpeg', '.png', '.gif', '.webp',
                            '.heic', '.mp3', '.mp4', '.m4a', '.ogg', '.gz', '.7z', '.rar'})
ETAPA = re.compile(r'0[4-8]_[a-z_]+\.md')  # as etapas 04 a 08 da rodada (04_evidencias_brutas.md ... 08_briefing.md)
TEMPORARIO = re.compile(r'tmp[0-9a-f]{12}')  # comum.gravar_atomico

GRANDE = ('A apuração inteira passaria de 512 MB e não sai por aqui. Peça ao administrador do Vlado uma cópia completa (ele usa a '
          'cópia de segurança, backup.py).')
MUDOU = 'A apuração mudou durante a exportação. Exporte de novo; nada foi entregue.'
NAO_MONTOU = ('A exportação não pôde ser montada (um arquivo da apuração não abriu, ou o disco do servidor está cheio). Nada foi '
              'entregue; tente de novo ou fale com o administrador.')
PROTEGIDO = ('O original e os textos extraídos de um documento de fonte protegida não entram: o arquivo carrega os metadados que '
             'levariam à fonte.')
NAO_CONCLUIDA = ('A rodada não estava concluída quando a exportação começou (em andamento, interrompida ou sem registro final): não '
                 'entra. A pergunta dela, se ela é de uma conversa, está no arquivo da conversa.')
RECOMECOU = 'A rodada recomeçou durante a exportação: não entra pela metade. Exporte de novo quando ela terminar.'
CONVERSA_ILEGIVEL = 'Esta conversa não se lê: ela não entra.'
SEM_VAGA = (f'Já há {VAGAS} exportações da apuração inteira em andamento nesta Mesa: espere uma terminar e tente de novo. Nada foi '
            'montado nem entregue.')
SEM_APURACAO = ('Conversas antigas da instalação que não se leem e, por isso, não dizem de que apuração são: se alguma era desta, '
                'ela não entra.')
SEMPRE_DE_FORA = (
    'Senhas, chaves, contas, convites e ajustes da instalação.',
    'Registros de travas, de uso, de cota e de gasto.',
    'Os rascunhos de cada conta.',
    'O que está na lixeira.',
    'O funcionamento interno das rodadas: cópias de entrada, índices, consultas, chamadas de ferramenta e estado do fluxo.',
    'A rodada que não estava concluída quando a exportação começou (a pergunta dela fica na conversa).',
    'Arquivos de apoio do servidor: travas, temporários e cópias internas.',
)


@contextmanager
def vaga():
    """Uma das ``VAGAS``, do começo da montagem ao fim do envio, ou ``ValueError`` com ``SEM_VAGA`` na hora (sem esperar). Volta ao
    sair, também por erro ou interrupção."""
    if not _VAGAS.acquire(blocking=False):
        raise ValueError(SEM_VAGA)
    try:
        yield
    finally:
        _VAGAS.release()


def pedacos(arquivo):
    """O ZIP montado em ``arquivo``, do começo, em blocos de ``BLOCO``: o envio (``_send_pedacos``) nunca o lê inteiro para a memória."""
    arquivo.seek(0)
    while bloco := arquivo.read(BLOCO):
        yield bloco


def montar(root, caso: str, destino, *, agora: datetime | None = None) -> dict:
    """Escreve em ``destino`` (arquivo binário aberto para escrita, com ``seek``) o ZIP da apuração ``caso`` e devolve ``{nome,
    arquivos, bytes, nao_incluidos}``. ``ValueError`` (nada se entrega; ``destino`` fica pela metade e quem chama o descarta) se passa
    do limite, se um arquivo some no meio ou se a apuração não se lê. Quem chama segura a trava de leitura do cadastro e já conferiu a
    apuração (``rotas_evidencia._caso``) e o papel."""
    root = Path(root)
    agora = (agora or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    try:
        return _montar(root, caso, destino, agora)
    except FileNotFoundError as exc:
        raise ValueError(MUDOU) from exc
    except OSError as exc:
        raise ValueError(NAO_MONTOU) from exc


def _montar(root: Path, caso: str, destino, agora: datetime) -> dict:
    plano = _planejar(root, caso)
    leitura = plano['caderno']
    if sum(item['bytes'] for item in plano['arquivos'].values()) + len(leitura or b'') > LIMITE:
        raise ValueError(GRANDE)
    leia_me = _como_conferir(plano, agora).encode('utf-8')
    saida ={'arquivos': [], 'alterados': [], 'divergentes': [], 'total': len(leia_me)}
    with zipfile.ZipFile(destino, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zip_:
        saida['arquivos'].append(_gravar(zip_, COMO_CONFERIR, leia_me))
        # Em ordem (COMO_CONFERIR.txt < casos/ < conversas/ < execucoes/ < hashes.txt < leitura/ < manifesto_...): os arquivos de uma
        # rodada vêm juntos, e a rodada inteira é lida antes de entrar, para conferir que ela não recomeçou no meio.
        for rodada, grupo in itertools.groupby(sorted(plano['arquivos']), key=lambda c: plano['arquivos'][c].get('rodada')):
            grupo = list(grupo)
            if rodada is None:
                for caminho in grupo:
                    _escrever(zip_, caminho, plano['arquivos'][caminho], None, plano, saida)
                continue
            lidos = {caminho: _ler(plano['arquivos'][caminho]['origem']) for caminho in grupo}
            primeiro = plano['arquivos'][grupo[0]]
            if _concluida(primeiro['pasta']) != primeiro['marca']:
                plano['fora'].append({'rodada': rodada, 'motivo': 'rodada_recomecou', 'texto': RECOMECOU})
                continue
            for caminho in grupo:
                _escrever(zip_, caminho, plano['arquivos'][caminho], lidos[caminho], plano, saida)
        do_caderno = None if leitura is None else _registro(CADERNO, leitura)
        manifesto = _json(_manifesto(plano, agora, saida, do_caderno))
        lista =saida['arquivos'] + ([do_caderno] if do_caderno else []) + [_registro(MANIFESTO, manifesto)]
        hashes = dossie_pacote.hashes_txt(lista).encode('utf-8')
        _gravar(zip_, HASHES, hashes)
        if leitura is not None:
            _gravar(zip_, CADERNO, leitura)
        _gravar(zip_, MANIFESTO, manifesto)
    return {'nome': f'apuracao_{caso}_{agora:%Y-%m-%d}.zip', 'arquivos': len(lista) + 1,
            'bytes': sum(a['bytes'] for a in lista) + len(hashes), 'nao_incluidos': len(plano['fora'])}


# --- O plano: o que entra, de onde, como; e o que fica de fora, com o motivo. Só listagens e metadados pequenos. ---

def _planejar(root: Path, caso: str) -> dict:
    origem, _ = caderno.contexto(root, caso)  # o manifesto congelado; sem ele não se sabe o que é protegido, e nada se exporta
    manifesto = origem['manifesto']
    trocar = fonte_protegida.Trocador(root, caso)  # uma leitura das origens para tudo: a mesma que decide o que fica de fora
    titulo = trocar(manifesto.get('titulo'))
    # O que esta exportação escreve (o leia-me, o manifesto, o resumo das conversas) é texto fixo mais o que vem da apuração; o que vem
    # dela passa pela troca e é conferido aqui (o título), em _caminho (os caminhos) e em _das_conversas (títulos e perguntas).
    plano = {'caso': caso, 'trocar': trocar, 'titulo': titulo if isinstance(titulo, str) and not trocar.restou(titulo) else None,
             'arquivos': {}, 'fora': [], 'caderno': None}
    itens = lixeira.ativos(root)
    _da_pasta_do_caso(root, caso, manifesto, plano)
    _dos_dossies(root, caso, plano)
    _das_rodadas(root, caso, itens, plano)
    _das_conversas(root, caso, itens, plano)
    _do_caderno(root, caso, plano)
    return plano


def _da_pasta_do_caso(root: Path, caso: str, manifesto: dict, plano: dict) -> None:
    """Os arquivos de ``casos/<caso>/`` que entram. Os originais e os derivados de cada cadastro só pelo manifesto congelado: os do
    documento protegido ficam de fora (citados pelo identificador, nunca pelo caminho, que traz o nome), e o que o manifesto não cita
    (um cadastro em curso ou interrompido) também, porque não se sabe se é protegido."""
    permitidos, bloqueados = {}, set()
    for doc in manifesto['documentos']:
        identificador = doc.get('id') if isinstance(doc, dict) else None
        if not isinstance(identificador, str):
            continue
        caminhos = [(doc.get('arquivo'), doc.get('sha256'))]
        caminhos += [(d.get('arquivo'), d.get('sha256')) for d in doc.get('derivados') or [] if isinstance(d, dict)]
        caminhos = [(c, s if isinstance(s, str) else None) for c, s in caminhos if isinstance(c, str) and c]
        if identificador in plano['trocar'].protegidos:
            bloqueados |= {c for c, _ in caminhos}
            plano['fora'].append({'documento_id': identificador, 'motivo': 'fonte_protegida', 'texto': PROTEGIDO})
        else:
            permitidos.update({c: (identificador, s) for c, s in caminhos})
    prefixo, sem_manifesto = f'casos/{caso}', 0
    for entrada in _entradas(dentro(root, prefixo)):
        nome = entrada.name
        if nome == 'dossies':
            continue  # à parte (_dos_dossies)
        if nome not in ENTRADAS:
            caminho = _caminho(plano, prefixo, nome)
            motivo, texto = FORA.get(nome, ('fora_do_que_se_exporta', 'Não está na lista do que a exportação leva.'))
            plano['fora'].append({**({'caminho': caminho} if caminho else {}), 'motivo': motivo, 'texto': texto})
            continue
        if entrada.is_dir(follow_symlinks=False):
            arquivos = _varrer(Path(entrada.path), nome)
        elif entrada.is_file(follow_symlinks=False):
            arquivos = [(Path(entrada.path), nome, entrada.stat(follow_symlinks=False).st_size)]
        else:
            continue
        for arquivo, relativo, tamanho in arquivos:
            partes = relativo.split('/')
            do_cadastro = partes[0] == 'cadastros' and len(partes) >= 4 and partes[2] in ('originais', 'derivados')
            documento = permitidos.get(f'{prefixo}/{relativo}')
            if do_cadastro and documento is None:
                sem_manifesto += f'{prefixo}/{relativo}' not in bloqueados
                continue
            original = (do_cadastro and partes[2] == 'originais') or (
                partes[0] == 'fontes_web' and len(partes) == 3 and partes[2].startswith('conteudo.'))
            _incluir(plano, prefixo, relativo, origem=arquivo, bytes=tamanho, modo='bruto' if original else _modo(arquivo),
                     documento=documento[0] if documento else None, esperado=documento[1] if documento else None,
                     politica='documento')
    if sem_manifesto:
        plano['fora'].append({'motivo': 'fora_do_manifesto', 'quantidade': sem_manifesto,
                              'texto': 'Arquivos da pasta de cadastro que o manifesto da apuração não cita (cadastro em curso ou '
                                       'interrompido): não se sabe se são de fonte protegida, então não entram.'})


def _dos_dossies(root: Path, caso: str, plano: dict) -> None:
    """Dos dossiês gerados, os arquivos que ainda se entregam, pelo mesmo caminho do download (``dossies.localizar``), com o hash do
    registro conferido: o binário antes de planejar, o texto antes de entrar. A geração retirada (cita documento que passou a ser
    protegido) e a de registro ilegível ficam de fora, com o motivo."""
    lista = dossies.listar(root, caso)
    for geracao in lista['geracoes']:
        if geracao['retirada']:
            plano['fora'].append({'dossie': geracao['id'], 'motivo': 'dossie_retirado', 'texto': dossies.MOTIVO_DA_RETIRADA})
            continue
        for nome in geracao['arquivos_para_baixar']:
            try:
                arquivo, _, _, esperado = dossies.localizar(root, caso, geracao['id'], nome)
            except ValueError as exc:
                plano['fora'].append({'dossie': geracao['id'], 'arquivo': nome, 'motivo': 'dossie_indisponivel', 'texto': str(exc)})
                continue
            if arquivo.is_symlink():
                continue
            modo = _modo(arquivo)
            if modo == 'bruto' and _sha256_do_arquivo(arquivo) != esperado:
                plano['fora'].append({'dossie': geracao['id'], 'arquivo': nome, 'motivo': 'dossie_nao_confere',
                                      'texto': 'O arquivo não confere com o registro da geração: gere o dossiê de novo.'})
                continue
            _incluir(plano, f'casos/{caso}', f'dossies/{geracao["id"]}/{arquivo.name}', origem=arquivo,
                     bytes=arquivo.stat().st_size, modo=modo, esperado=esperado, politica='dossie',
                     documento=None)
    for divergente in lista['divergentes']:
        plano['fora'].append({'dossie': divergente['id'], 'motivo': 'dossie_ilegivel',
                              'texto': 'O registro desta geração do dossiê não confere: os arquivos dela não entram.'})


def _das_rodadas(root: Path, caso: str, itens: list, plano: dict) -> None:
    """Das rodadas concluídas quando a trava foi pega (fora da lixeira): a pergunta, as etapas 04 a 08, os achados revisados e a
    revisão humana. Nunca as entradas copiadas, os índices, as consultas, as chamadas de ferramenta, o uso e o custo."""
    base = dentro(root, f'execucoes/{caso}')
    if not base.is_dir():
        return
    for entrada in _entradas(base):
        rodada = entrada.name
        if not re.fullmatch(lixeira.ID_RODADA, rodada) or not entrada.is_dir(follow_symlinks=False):
            continue
        pasta = Path(entrada.path)
        try:
            registro = ler_json(pasta / 'registro.json')
        except (OSError, ValueError):
            registro = None
        if not isinstance(registro, dict) or registro.get('caso_id') != caso or registro.get('rodada') != rodada:
            plano['fora'].append({'rodada': rodada, 'motivo': 'rodada_ilegivel',
                                  'texto': 'O registro desta rodada não se lê ou não é desta apuração: ela não entra.'})
            continue
        conversa = registro.get('conversa') if isinstance(registro.get('conversa'), str) else None
        if lixeira.excluido(root, caso, conversa=conversa, rodada=rodada, itens=itens):
            continue  # na lixeira: não entra, nem na lista (ela diria o que está lá)
        marca = _concluida(pasta)
        if marca is None:
            plano['fora'].append({'rodada': rodada, 'motivo': 'rodada_nao_concluida', 'texto': NAO_CONCLUIDA})
            continue
        arquivos = []
        pergunta = pasta / '00_pergunta_original.md'
        if pergunta.is_file() and not pergunta.is_symlink():
            arquivos.append((pergunta, pergunta.name, pergunta.stat().st_size))
        saidas = _pasta_real(pasta, 'saidas')
        if saidas is not None:
            arquivos += [(Path(e.path), f'saidas/{e.name}', e.stat(follow_symlinks=False).st_size) for e in _entradas(saidas)
                         if ETAPA.fullmatch(e.name) and e.is_file(follow_symlinks=False)]
            for sub in ('achados/revisoes', 'revisao_humana'):
                pasta_sub = _pasta_real(saidas, sub)
                if pasta_sub is not None:
                    arquivos += list(_varrer(pasta_sub, f'saidas/{sub}'))
        for arquivo, relativo, tamanho in arquivos:
            _incluir(plano, f'execucoes/{caso}/{rodada}', relativo, origem=arquivo, bytes=tamanho, modo=_modo(arquivo),
                     rodada=rodada, pasta=pasta, marca=marca, politica='rodada')


def _das_conversas(root: Path, caso: str, itens: list, plano: dict) -> None:
    """De cada conversa da apuração (fora da lixeira): título, data e as perguntas, cada uma com a rodada que ela gerou (fora as
    rodadas na lixeira). Nada do resto do conversa.json: nem conta, nem dono, nem fio, nem modelo, nem estado. Quais são: as do índice
    por apuração e, enquanto ele não está completo, as antigas (``_antigas``). A conversa que não se lê fica de fora, com o motivo, e
    nunca derruba a exportação: antes, ``codex_apuracao._indexar_antigas`` lançava com uma conversa zerada e sem cópia de fecho, de
    qualquer apuração, e nada saía (achado da Lume no 59c55adc). Só lê: o índice não se completa aqui."""
    trocar = plano['trocar']
    indice = codex_apuracao._pasta_do_indice(root)
    conversas, sem_apuracao = _nomes(indice / caso), 0
    if not (indice / '.completo').exists():
        antigas, sem_apuracao = _antigas(root, caso, indice, conversas, itens)
        conversas |= antigas
    for identificador in sorted(conversas):
        if not re.fullmatch(lixeira.ID_CONVERSA, identificador) or lixeira.excluido(root, caso, conversa=identificador, itens=itens):
            continue
        try:
            pasta = dentro(root, f'conversas/{identificador}')  # ValueError: a pasta virou ligação para fora da instalação
            if not (pasta / 'conversa.json').exists():
                continue  # apagada de vez
            meta, _ = codex_apuracao.ler_conversa(pasta)
        except (OSError, ValueError):  # comum.Danificado é ValueError: zerada, e a cópia de fecho também não serve
            meta = None
        if not isinstance(meta, dict) or meta.get('id') != identificador or meta.get('caso') != caso:
            plano['fora'].append({'conversa': identificador, 'motivo': 'conversa_ilegivel', 'texto': CONVERSA_ILEGIVEL})
            continue
        perguntas = []
        for rodada in meta.get('rodadas') if isinstance(meta.get('rodadas'), list) else []:
            if (isinstance(rodada, str) and re.fullmatch(lixeira.ID_RODADA, rodada)
                    and not lixeira.excluido(root, caso, rodada=rodada, itens=itens)):
                perguntas.append({'rodada': rodada, 'pergunta': trocar(_pergunta(root, caso, rodada))})
        titulo = trocar(meta.get('titulo'))
        textos = [t for t in (titulo, *(p['pergunta'] for p in perguntas)) if isinstance(t, str)]
        resumo = _json({'id': identificador, 'titulo': titulo, 'criada_em_utc': meta.get('criada_em_utc'), 'perguntas': perguntas})
        if any(trocar.restou(t) for t in textos):
            plano['fora'].append({'conversa': identificador, 'motivo': 'nome_protegido_nao_trocado',
                                  'texto': 'Um nome de fonte protegida resistiu à troca neste arquivo: ele não entra.'})
            continue
        _incluir(plano, 'conversas', f'{identificador}.json', conteudo=resumo, bytes=len(resumo), modo='gerado')
    if sem_apuracao:
        plano['fora'].append({'motivo': 'conversa_ilegivel_sem_apuracao', 'quantidade': sem_apuracao, 'texto': SEM_APURACAO})


def _nomes(pasta: Path) -> set:
    """Os nomes das entradas de ``pasta``; nenhum se ela não existe ou não é pasta."""
    try:
        with os.scandir(pasta) as lista:
            return {e.name for e in lista}
    except (FileNotFoundError, NotADirectoryError):
        return set()


def _antigas(root: Path, caso: str, indice: Path, marcadas: set, itens: list) -> tuple[set, int]:
    """As conversas de antes do índice por apuração, enquanto ele não está completo (sem ``.completo``: o
    ``codex_apuracao._indexar_antigas`` ainda não terminou). Cada conversa sem marca desta apuração é lida aqui, uma vez e só lida,
    sem gravar marca nenhuma: ``(as desta apuração, quantas não se leem e não têm a marca de apuração nenhuma)``. A que não se lê e
    tem a marca de outra apuração é de lá; a desta apuração com marca já está em ``marcadas`` e fica de fora em ``_das_conversas``,
    citada pelo identificador. Ligações e junções não são seguidas."""
    pasta = dentro(root, 'conversas')
    if not pasta.is_dir():
        return set(), 0
    desta, sem_apuracao, outras = set(), 0, None
    for entrada in _entradas(pasta):
        if entrada.name in marcadas or not re.fullmatch(lixeira.ID_CONVERSA, entrada.name) or not entrada.is_dir(follow_symlinks=False):
            continue
        conversa = Path(entrada.path)
        if not (conversa / 'conversa.json').is_file():
            continue  # apagada de vez, ou não é conversa
        try:
            meta, _ = codex_apuracao.ler_conversa(conversa)
        except FileNotFoundError:
            continue  # apagada de vez entre a listagem e a leitura
        except (OSError, ValueError):  # comum.Danificado: zerada, e a cópia de fecho também não serve
            meta = None
        if isinstance(meta, dict) and meta.get('id') == entrada.name and isinstance(meta.get('caso'), str):
            if meta['caso'] == caso:
                desta.add(entrada.name)
            continue
        if outras is None:
            outras = [indice / nome for nome in sorted(_nomes(indice)) if nome != caso and re.fullmatch(lixeira.ID_CASO, nome)]
        if any((outra / entrada.name).is_file() for outra in outras) or lixeira.excluido(root, caso, conversa=entrada.name, itens=itens):
            continue  # de outra apuração, pela marca dela; ou desta, e na lixeira
        sem_apuracao += 1
    return desta, sem_apuracao


def _do_caderno(root: Path, caso: str, plano: dict) -> None:
    """``leitura/caderno.md``: o mesmo arquivo de ``apuracao-exportar`` (o caderno com a troca da P56, em Markdown)."""
    try:
        conteudo, _ = exportar_apuracao.exportar(plano['trocar'](apuracao.listar(root, caso)), 'md')
    except (ValueError, OSError, KeyError, TypeError):
        conteudo = None
    if conteudo is None or plano['trocar'].restou(conteudo.decode('utf-8')):
        plano['fora'].append({'caminho': CADERNO, 'motivo': 'caderno_ilegivel',
                              'texto': 'O caderno não se lê: a versão para leitura não entra. As notas, como estão no servidor, '
                                       'entram em casos/<caso>/apuracao.'})
        return
    plano['caderno'] = conteudo


def _incluir(plano: dict, prefixo: str, relativo: str, **item) -> None:
    """Um arquivo no plano, em ``prefixo/relativo`` no ZIP; o ``relativo`` (o que vem dos nomes dos arquivos) passa pela troca da P56."""
    caminho = _caminho(plano, prefixo, relativo)
    if caminho is None:
        plano['fora'].append({'motivo': 'nome_protegido_no_caminho',
                              'texto': 'Um nome de fonte protegida resistiu à troca no caminho deste arquivo: ele não entra.'})
        return
    if caminho in plano['arquivos']:
        plano['fora'].append({'caminho': caminho, 'motivo': 'caminho_repetido',
                              'texto': 'Dois arquivos dariam o mesmo caminho no ZIP: o segundo não entra.'})
        return
    plano['arquivos'][caminho] = {**item, 'caminho_trocado': caminho != f'{prefixo}/{relativo}'}


def _caminho(plano: dict, prefixo: str, relativo: str) -> str | None:
    """``prefixo/relativo`` com a troca no ``relativo``; None se ainda sobra nele um nome protegido. O prefixo (``casos/<caso>``,
    ``execucoes/<caso>/<rodada>``, ``conversas``) não passa: o identificador da apuração não é nome de arquivo."""
    trocado = plano['trocar'](relativo)
    return None if plano['trocar'].restou(trocado) else f'{prefixo}/{trocado}'


def _concluida(pasta: Path) -> str | None:
    """O SHA-256 do registro final da rodada (``saidas/codex_execucao.json``) se ela está concluída; None se não (em andamento,
    interrompida, incompleta, sem registro). O registro é escrito uma vez, no fim, e a rodada retomada o tira do lugar até acabar de
    novo: o mesmo hash ao planejar e depois de ler a rodada diz que ela não recomeçou no meio."""
    caminho = pasta / 'saidas' / 'codex_execucao.json'
    try:
        if caminho.is_symlink():
            return None
        conteudo = caminho.read_bytes()
        estado = json.loads(conteudo).get('estado')
    except (OSError, ValueError, AttributeError):
        return None
    return hashlib.sha256(conteudo).hexdigest() if estado == 'concluido' else None


def _pergunta(root: Path, caso: str, rodada: str) -> str | None:
    try:
        caminho = dentro(root, f'execucoes/{caso}/{rodada}/00_pergunta_original.md')
        return None if caminho.is_symlink() else caminho.read_text(encoding='utf-8')
    except (OSError, ValueError):
        return None


# --- A escrita: um arquivo por vez; o binário em blocos. ---

def _escrever(zip_, caminho: str, item: dict, conteudo: bytes | None, plano: dict, saida: dict) -> None:
    """Um arquivo do plano no ZIP. ``conteudo``: os bytes já lidos (os da rodada), ou None (lê aqui; o binário, em blocos)."""
    alterado = item['caminho_trocado']
    if item['modo'] == 'gerado':
        registro = _gravar(zip_, caminho, item['conteudo'])
    elif item['modo'] == 'bruto' and conteudo is None:
        registro = _copiar(zip_, caminho, item['origem'], item['bytes'])
        if item.get('esperado') and registro['sha256'] != item['esperado']:
            if item['politica'] == 'dossie':
                raise ValueError(MUDOU)  # conferido ao planejar: mudou no meio
            saida['divergentes'].append({'caminho': caminho, 'documento_id': item['documento'], 'sha256_no_cadastro': item['esperado']})
    else:
        dados = _ler(item['origem']) if conteudo is None else conteudo
        if item.get('esperado') and hashlib.sha256(dados).hexdigest() != item['esperado']:
            if item['politica'] == 'dossie':
                plano['fora'].append({'caminho': caminho, 'motivo': 'dossie_nao_confere',
                                      'texto': 'O arquivo não confere com o registro da geração: gere o dossiê de novo.'})
                return
            saida['divergentes'].append({'caminho': caminho, 'documento_id': item['documento'], 'sha256_no_cadastro': item['esperado']})
        if item['modo'] == 'texto':
            limpo = _limpar(dados, item['origem'].name, plano['trocar'])
            if limpo is None:
                plano['fora'].append({'caminho': caminho, 'motivo': 'texto_que_nao_se_le',
                                      'texto': 'Este texto não se lê (ou um nome de fonte protegida resistiu à troca): sem lê-lo, não '
                                               'se garante a proteção da fonte, então ele não entra.'})
                return
            dados, trocado = limpo
            alterado = alterado or trocado
        registro = _gravar(zip_, caminho, dados)
    if alterado:
        saida['alterados'].append(caminho)
    saida['arquivos'].append(registro)
    saida['total'] += registro['bytes']
    if saida['total'] > LIMITE:
        raise ValueError(GRANDE)


def _limpar(conteudo: bytes, nome: str, trocar) -> tuple[bytes, bool] | None:
    """O texto com a troca da P56 e se ela mudou algo; None se não se lê, ou se um nome protegido resiste à troca (numa chave, por
    exemplo): o arquivo fica de fora. O JSON é lido e trocado valor a valor (um nome escapado também se acha); sem mudança, os bytes
    ficam como estão."""
    if not trocar.protegidos:
        return conteudo, False  # nada a esconder
    try:
        texto = conteudo.decode('utf-8')
    except UnicodeDecodeError:
        return None
    sufixo = Path(nome).suffix.lower()
    if sufixo == '.json':
        try:
            valor = json.loads(texto)
        except ValueError:
            return None
        novo = trocar(valor)
        if trocar.restou(json.dumps(novo, ensure_ascii=False)):
            return None
        return (conteudo, False) if novo == valor else (_json(novo), True)
    if sufixo == '.jsonl':
        linhas, mudou = [], False
        for linha in texto.splitlines(keepends=True):
            corpo = linha.strip()
            if corpo:
                try:
                    valor = json.loads(corpo)
                except ValueError:
                    return None
                novo = trocar(valor)
                if trocar.restou(json.dumps(novo, ensure_ascii=False)):
                    return None
                if novo != valor:
                    linha, mudou = json.dumps(novo, ensure_ascii=False) + linha[len(linha.rstrip('\r\n')):], True
            linhas.append(linha)
        return (''.join(linhas).encode('utf-8'), True) if mudou else (conteudo, False)
    novo = trocar(texto)
    if trocar.restou(novo):
        return None
    return (conteudo, False) if novo == texto else (novo.encode('utf-8'), True)


def _info(caminho: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(caminho, dossie_pacote.DATA_FIXA)
    info.create_system, info.external_attr = 3, 0o644 << 16  # o mesmo ZIP no Windows e no Linux
    info.compress_type = zipfile.ZIP_STORED if Path(caminho).suffix.lower() in JA_COMPRIMIDOS else zipfile.ZIP_DEFLATED
    return info


def _registro(caminho: str, conteudo: bytes) -> dict:
    return {'caminho': caminho, 'sha256': hashlib.sha256(conteudo).hexdigest(), 'bytes': len(conteudo)}


def _gravar(zip_, caminho: str, conteudo: bytes) -> dict:
    zip_.writestr(_info(caminho), conteudo)
    return _registro(caminho, conteudo)


def _copiar(zip_, caminho: str, origem: Path, previsto: int) -> dict:
    """O arquivo em blocos, com o hash dos bytes que entram (nunca inteiro na memória)."""
    soma, total, info = hashlib.sha256(), 0, _info(caminho)
    info.file_size = previsto  # para o zipfile decidir o formato do registro antes de escrever
    with open(origem, 'rb') as entrada, zip_.open(info, 'w') as destino:
        while bloco := entrada.read(BLOCO):
            soma.update(bloco)
            destino.write(bloco)
            total += len(bloco)
    return {'caminho': caminho, 'sha256': soma.hexdigest(), 'bytes': total}


def _ler(origem: Path) -> bytes:
    with open(origem, 'rb') as entrada:
        return entrada.read()


def _sha256_do_arquivo(caminho: Path) -> str:
    soma = hashlib.sha256()
    with open(caminho, 'rb') as entrada:
        while bloco := entrada.read(BLOCO):
            soma.update(bloco)
    return soma.hexdigest()


def _json(valor) -> bytes:
    """No formato de ``comum.escrever_json`` (duas casas de recuo, UTF-8, fim de linha)."""
    return (json.dumps(valor, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


# --- Varredura: sem ligações e sem os arquivos de apoio. ---

def _apoio(nome: str) -> bool:
    """Arquivo ou pasta de apoio, que nunca entra nem se lista: o que começa com ponto (travas, preparação, quarentena, aviso de
    sigilo), temporário (``tmp`` mais 12 hexadecimais, ``*.tmp``), cópia de fecho (``x.fecho.json``) e o ilegível guardado à parte."""
    return (nome.startswith('.') or TEMPORARIO.fullmatch(nome) is not None or nome.endswith('.tmp') or '.fecho' in nome
            or '.ilegivel-' in nome)


def _juncao(caminho) -> bool:
    teste = getattr(os.path, 'isjunction', None)  # a junção do Windows não é ligação simbólica para is_symlink
    return bool(teste and teste(caminho))


def _entradas(pasta: Path) -> list:
    """As entradas de ``pasta``, em ordem, sem as de apoio e sem ligações (nem junções)."""
    with os.scandir(pasta) as lista:
        return sorted((e for e in lista if not _apoio(e.name) and not e.is_symlink() and not _juncao(e.path)), key=lambda e: e.name)


def _varrer(pasta: Path, relativo: str):
    """``(arquivo, relativo, bytes)`` de cada arquivo abaixo de ``pasta``, em ordem, pelo mesmo filtro de ``_entradas``."""
    for entrada in _entradas(pasta):
        abaixo = f'{relativo}/{entrada.name}'
        if entrada.is_dir(follow_symlinks=False):
            yield from _varrer(Path(entrada.path), abaixo)
        elif entrada.is_file(follow_symlinks=False):
            yield Path(entrada.path), abaixo, entrada.stat(follow_symlinks=False).st_size


def _pasta_real(base: Path, relativo: str) -> Path | None:
    """``base/relativo`` se cada pasta do caminho é pasta de verdade (nenhuma ligação, nenhum apoio); None se não."""
    atual = base
    for parte in relativo.split('/'):
        atual = atual / parte
        if _apoio(parte) or atual.is_symlink() or _juncao(atual) or not atual.is_dir():
            return None
    return atual


def _modo(arquivo: Path) -> str:
    """'texto' (passa pela troca da P56) ou 'bruto' (vai como está), pela extensão."""
    return 'texto' if arquivo.suffix.lower() in TEXTO else 'bruto'


# --- O que se escreve: o leia-me e o manifesto. ---

def _manifesto(plano: dict, agora: datetime, saida: dict, do_caderno: dict | None) -> dict:
    arquivos = sorted(saida['arquivos'] + ([do_caderno] if do_caderno else []), key=lambda a: a['caminho'])
    return {
        'formato': 'vlado/exportacao-da-apuracao', 'versao_do_formato': FORMATO,
        'caso': plano['caso'], 'titulo': plano['titulo'], 'exportado_em_utc': agora.isoformat(),
        'vlado': {'commit': dossies._commit_do_vlado(), 'versao_dos_prompts': VERSAO_PROMPTS},
        'como_conferir': f'{COMO_CONFERIR}; o hash de cada arquivo, este incluído, está em {HASHES}.',
        'arquivos': arquivos,
        'alterados_pela_protecao': sorted(saida['alterados']),
        'nao_conferem_com_o_cadastro': saida['divergentes'],
        'nao_incluidos': plano['fora'],
        'sempre_de_fora': list(SEMPRE_DE_FORA),
    }


def _como_conferir(plano: dict, agora: datetime) -> str:
    titulo = plano['titulo'] if isinstance(plano['titulo'], str) and plano['titulo'].strip() else '(sem título)'
    linhas = [
        'COMO CONFERIR ESTA EXPORTAÇÃO', '',
        f'Apuração: {titulo} ({plano["caso"]})',
        f'Exportada da Mesa do Vlado em {agora:%d/%m/%Y}, às {agora:%H:%M} (UTC).', '',
        'O QUE É',
        'Uma cópia do que a apuração tem na Mesa: os documentos recebidos (originais e textos extraídos), os quadros (redação,',
        'perguntas, hipóteses, linha do tempo, entidades, relações, origens e os outros), os pedidos de LAI, as diligências, os',
        'dossiês gerados, o caderno e as notas, as fontes da web capturadas, a procedência dos downloads, o livro de registros e,',
        'de cada conversa, o título e as perguntas, com as rodadas concluídas.', '',
        'POR ONDE COMEÇAR',
        f'    {CADERNO}: o caderno da apuração, para ler.',
        f'    {MANIFESTO}: a lista de tudo, com o hash de cada arquivo, e o que ficou de fora, com o motivo.',
        'As pastas casos/, execucoes/ e conversas/ guardam os arquivos como estão no servidor. Cada quadro é uma pasta de',
        'registros em JSON, um por alteração, em ordem.', '',
        'COMO CONFERIR',
        f'Calcule o SHA-256 de cada arquivo e compare com o hash listado em {HASHES}.', '',
        'Windows (PowerShell ou Prompt de Comando):', '    certutil -hashfile <arquivo> SHA256', '',
        'Linux e macOS:', '    sha256sum <arquivo>', '',
        f'No Linux e no macOS, dentro da pasta descompactada, `sha256sum -c {HASHES}` confere todos de uma vez.',
        'O hash do próprio arquivo .zip não pode estar dentro dele: anote-o quando receber o arquivo.', '',
        'FONTE PROTEGIDA',
        'O nome com que um documento de fonte protegida chegou ao Vlado não aparece em nenhum arquivo desta exportação: no lugar',
        'dele está «Documento de fonte protegida D001» (no nome de um arquivo, só o identificador). O original e os textos',
        'extraídos de um documento de fonte protegida não entram. Os arquivos em que essa troca foi feita estão no manifesto, em',
        'alterados_pela_protecao: o hash deles é o do arquivo desta exportação e não confere com o registrado no servidor.', '',
        'O QUE FICA DE FORA, SEMPRE',
        *[f'    - {texto}' for texto in SEMPRE_DE_FORA],
        'O que ficou de fora nesta exportação, com o motivo de cada um, está no manifesto, em nao_incluidos.', '',
        'O QUE O HASH PROVA',
        'Que o arquivo não mudou depois desta exportação. Para os documentos recebidos, comparado ao hash do manifesto do cadastro',
        '(manifesto.json, na pasta da apuração), que o arquivo não mudou desde o recebimento no Vlado; o que não confere aparece no',
        'manifesto da exportação, em nao_conferem_com_o_cadastro. O hash não prova que o documento é autêntico, quem o produziu nem',
        'que ele existia antes dessa data. As datas e horas são registradas pelo servidor do Vlado.',
    ]
    return '\n'.join(linhas) + '\n'
