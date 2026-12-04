"""O pacote verificável do dossiê (D3; R-DOS-8): ZIP com o JSON, o PDF, os originais que a versão permite, os derivados, o arquivo de hashes e
o anexo D ("como conferir"). Puro e determinístico: os mesmos arquivos dão os mesmos bytes (datas fixas, ordem fixa), então o hash do pacote é
reproduzível. Nenhum caminho vem do cliente. O documento de fonte protegida **nunca** entra no pacote (o arquivo carrega os metadados que
levariam à fonte): fica de fora, com o motivo, na lista de não incluídos. Sem modelo e sem rede.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import zipfile

import caderno
from comum import dentro

DATA_FIXA = (1980, 1, 1, 0, 0, 0)
LIMITE_DO_PACOTE = 512 * 1024 * 1024
MENSAGEM_DO_LIMITE = 'O pacote passaria de 512 MB: gere o dossiê sem os originais maiores ou divida a apuração.'


def sha256_de(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def json_do_dossie(modelo: dict) -> bytes:
    """O JSON do dossiê: os mesmos campos do PDF, chaves em ordem estável, UTF-8."""
    return (json.dumps(modelo, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def _extensao(nome: str) -> str:
    sufixo = Path(nome).suffix.lower()
    return sufixo if sufixo.isascii() and sufixo.replace('.', '').isalnum() and len(sufixo) <= 8 else ''


def _caminho_do_original(root, origem, doc) -> Path:
    """Onde ``caderno._original`` abre o original do documento, sem conferir nada (só para o tamanho; quem lê confere o hash)."""
    rodada = origem.get('rodada')
    return dentro(root, (f'execucoes/{origem["caso_id"]}/{rodada}/entradas/' if rodada else '') + doc['arquivo'])


def _tamanho(caminho) -> int:
    """O tamanho pelo ``stat`` (``caminho`` é uma função, para que o caminho fora do padrão também conte zero); o que não se acha conta zero."""
    try:
        return caminho().stat().st_size
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def _conferir_o_tamanho(root, origem, documentos: list[dict]) -> None:
    """C2 da segunda passada da Tranca: soma pelo ``stat`` o tamanho dos originais e dos derivados que entrariam no pacote **antes** de ler ou de
    calcular o hash de qualquer um deles, e recusa ali o que passaria do limite. Antes, tudo era lido na memória, sob a trava exclusiva da Mesa,
    e só então somado. O que não se acha não conta: a leitura decide depois (original que falta é erro; derivado, «não incluído»).
    ``montar_pacote`` confere de novo com os bytes lidos (um arquivo pode crescer entre um e outro)."""
    total = 0
    for doc in documentos:
        total += _tamanho(lambda: _caminho_do_original(root, origem, doc))
        for derivado in doc.get('derivados') or []:
            total += _tamanho(lambda: dentro(root, derivado['arquivo']))
        if total > LIMITE_DO_PACOTE:
            raise ValueError(MENSAGEM_DO_LIMITE)


def arquivos_dos_documentos(root, case, documentos_citados: set[str], protegidos: set[str]) -> tuple[list[dict], list[dict]]:
    """Os originais (e os derivados que existem) dos documentos citados, lidos com o hash conferido: ``(incluidos, nao_incluidos)``. Cada
    incluído é ``{caminho, conteudo, sha256, bytes, documento_id, tipo}``. O de fonte protegida e o que não se lê ficam em ``nao_incluidos``.
    O pacote que passaria do limite é recusado pelo tamanho no disco, antes de ler qualquer arquivo (``_conferir_o_tamanho``)."""
    origem, _ = caderno.contexto(root, case)
    documentos = origem['manifesto']['documentos']
    que_entram = [next((d for d in documentos if d['id'] == i), None) for i in sorted(set(documentos_citados) - set(protegidos))]
    _conferir_o_tamanho(root, origem, [d for d in que_entram if d is not None])
    cache, incluidos, fora = {}, [], []
    for identificador in sorted(documentos_citados):
        doc = next((d for d in origem['manifesto']['documentos'] if d['id'] == identificador), None)
        if doc is None:
            continue  # captura web: não é um arquivo recebido; o registro dela está no anexo B
        if identificador in protegidos:
            fora.append({'documento_id': identificador, 'motivo': 'fonte_protegida',
                         'texto': 'O arquivo de um documento de fonte protegida não entra em pacote nenhum: ele carrega os metadados que levariam à fonte.'})
            continue
        caminho = caderno._original(root, origem, identificador, doc['sha256'], cache)[0]
        conteudo = caminho.read_bytes()
        incluidos.append({'caminho': f'originais/{identificador}{_extensao(doc.get("arquivo", ""))}', 'conteudo': conteudo, 'sha256': sha256_de(conteudo),
                          'bytes': len(conteudo), 'documento_id': identificador, 'tipo': 'original'})
        for n, derivado in enumerate(doc.get('derivados') or [], 1):
            try:
                arquivo = dentro(root, derivado['arquivo'])
                bytes_ = arquivo.read_bytes()
                if derivado.get('sha256') and sha256_de(bytes_) != derivado['sha256']:
                    raise ValueError('hash')
            except (OSError, ValueError, KeyError, TypeError):
                fora.append({'documento_id': identificador, 'motivo': 'derivado_indisponivel', 'texto': f'O derivado {n} de {identificador} não está acessível ou não confere.'})
                continue
            incluidos.append({'caminho': f'derivados/{identificador}/{n:02d}{_extensao(derivado["arquivo"])}', 'conteudo': bytes_,
                              'sha256': sha256_de(bytes_), 'bytes': len(bytes_), 'documento_id': identificador, 'tipo': 'derivado'})
    return incluidos, fora


def como_conferir(arquivos: list[dict]) -> str:
    """O anexo D, em texto simples: como qualquer pessoa recalcula os hashes. O hash do pacote (.zip) vem fora dele, no registro da geração."""
    linhas = ['COMO CONFERIR ESTE DOSSIÊ', '',
              'Calcule o SHA-256 de cada arquivo e compare com o hash listado em hashes.txt.', '',
              'Windows (PowerShell ou Prompt de Comando):', '    certutil -hashfile <arquivo> SHA256', '',
              'Linux e macOS:', '    sha256sum <arquivo>', '',
              'No Linux e no macOS, dentro da pasta descompactada, `sha256sum -c hashes.txt` confere todos de uma vez.', '',
              'O hash do próprio pacote (o arquivo .zip) não pode estar dentro dele: ele vem no registro da geração do dossiê, fora do pacote.', '',
              'O que o hash prova: que o arquivo não mudou desde o recebimento no Vlado, na data indicada. Não prova que o documento é autêntico, quem o',
              'produziu nem que ele existia antes dessa data. As datas e horas são registradas pelo servidor do Vlado. Não há, nesta versão, carimbo do',
              'tempo de terceiro.', '', 'Arquivos do pacote:']
    linhas += [f'    {a["caminho"]}' for a in arquivos]
    return '\n'.join(linhas) + '\n'


def hashes_txt(arquivos: list[dict]) -> str:
    """Um hash por linha, no formato do ``sha256sum``: ``<sha256>  <caminho>``."""
    return ''.join(f'{a["sha256"]}  {a["caminho"]}\n' for a in sorted(arquivos, key=lambda a: a['caminho']))


def montar_pacote(json_bytes: bytes, pdf_bytes: bytes | None, anexos: list[dict]) -> tuple[bytes, list[dict]]:
    """Monta o ZIP determinístico e devolve ``(bytes_do_zip, lista_de_arquivos)``. ``anexos``: os originais e derivados de
    ``arquivos_dos_documentos``. Entram também ``dossie.json``, ``dossie.pdf`` (se houver), ``COMO_CONFERIR.txt`` e ``hashes.txt``."""
    arquivos = [{'caminho': 'dossie.json', 'conteudo': json_bytes}]
    if pdf_bytes is not None:
        arquivos.append({'caminho': 'dossie.pdf', 'conteudo': pdf_bytes})
    arquivos += [{'caminho': a['caminho'], 'conteudo': a['conteudo']} for a in anexos]
    for a in arquivos:
        a['sha256'], a['bytes'] = sha256_de(a['conteudo']), len(a['conteudo'])
    leia_me = como_conferir(arquivos).encode('utf-8')
    arquivos.append({'caminho': 'COMO_CONFERIR.txt', 'conteudo': leia_me, 'sha256': sha256_de(leia_me), 'bytes': len(leia_me)})
    lista = hashes_txt(arquivos).encode('utf-8')
    arquivos.append({'caminho': 'hashes.txt', 'conteudo': lista, 'sha256': sha256_de(lista), 'bytes': len(lista)})
    if sum(a['bytes'] for a in arquivos) > LIMITE_DO_PACOTE:
        raise ValueError(MENSAGEM_DO_LIMITE)
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zip_:
        for a in sorted(arquivos, key=lambda a: a['caminho']):
            info = zipfile.ZipInfo(a['caminho'], DATA_FIXA)
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            zip_.writestr(info, a['conteudo'])
    return saida.getvalue(), [{k: a[k] for k in ('caminho', 'sha256', 'bytes')} for a in sorted(arquivos, key=lambda a: a['caminho'])]


def conferir_pacote(conteudo: bytes) -> dict:
    """Recalcula todos os hashes de um pacote e compara com o ``hashes.txt`` dele: ``{conferidos, divergentes, ausentes, sobrando}``."""
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zip_:
        listados = {}
        for linha in zip_.read('hashes.txt').decode('utf-8').splitlines():
            sha, _, caminho = linha.partition('  ')
            listados[caminho] = sha
        nomes = {n for n in zip_.namelist() if n != 'hashes.txt'}
        divergentes = [c for c, sha in listados.items() if c in nomes and sha256_de(zip_.read(c)) != sha]
    return {'conferidos': len(nomes & set(listados)) - len(divergentes), 'divergentes': sorted(divergentes),
            'ausentes': sorted(set(listados) - nomes), 'sobrando': sorted(nomes - set(listados))}
