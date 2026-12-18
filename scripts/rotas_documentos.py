"""Recepção de lotes enviados pela Mesa e catálogo das apurações.

``receber_documentos`` grava o lote recebido e o cadastra; o cliente nunca envia caminhos.
Com a fila da Mesa (``fila``), os arquivos vão para ``casos/.fila`` e a extração e o OCR correm
em processos separados, fora de ``cadastro_lock`` e da trava de cadastro; só a publicação pega a
trava (``fila_extracao``). Sem fila (chamada direta), o lote vai para uma pasta temporária e
para ``cadastrar_documentos.cadastrar``, que extrai no próprio processo, também fora da trava.
Por padrão a resposta é o recibo, como sempre; com ``"assincrono": true`` volta na hora com o
estado do lote na fila (``fila_extracao.consultar``), para acompanhar por ``GET /api/fila``.
**Aviso de sigilo** (item 9, PROD-03, D4 a). A Mesa só aceita o lote de quem confirmou o aviso nesta apuração:
sem a confirmação gravada e sem ``"aviso_sigilo": <versão do aviso>`` no pedido, a recusa é 400 com o código
``aviso_sigilo_pendente`` e nada é cadastrado. A confirmação (conta, data e hora, versão) é gravada quando o primeiro
lote da pessoa é aceito, em ``casos/.aviso_sigilo/<caso>.json``: fora da pasta do caso, que ainda não existe no lote
que cria a apuração. Vale por pessoa e por apuração; se ``VERSAO_AVISO`` mudar, volta a ser pedida a todos. O cadastro
pela linha de comando (``cadastrar_documentos``) não passa por aqui e não muda.
Limites aceitos do aviso, de propósito: (N1) a trava da gravação é de thread, de uma Mesa só; duas Mesas sobre a mesma
pasta não se coordenam aqui (o compose sobe um processo só). (N3) a confirmação é gravada quando o lote é aceito na
fila, não quando é publicado: um lote que falha depois na extração deixa a confirmação, que a pessoa de fato deu. Uma
conta removida no meio do envio não volta ao registro (``_gravar_confirmacao`` confere que ela existe, sob a trava).
A captura de página web (``fontes_web``) não pede o aviso: são páginas públicas por natureza, dentro da D4 (a).
``catalogo`` lê só metadados e nomes de pastas, sem abrir documentos de casos inativos. Ela corre
dentro da trava em ``analises`` e ``gerenciar-listar``, e fora dela em ``GET /api/catalogo`` e na
gestão de contas (``contas-criar`` e ``contas-atualizar`` conferem os casos escolhidos).
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from pathlib import Path
from pathlib import PureWindowsPath
import re
import tempfile
import threading
import uuid

import acesso
from comum import dentro, ler_json
from cadastrar_documentos import _atomico, _bytes, cadastrar
import lixeira
from indice_sqlite import ID_CASO, ID_RODADA, ID_GERACAO

MAX_UPLOAD = 50 * 1024 * 1024
# Upload in a stream (CONF-03): Content-Type TIPO_LOTE on an EM_FLUXO operation. The body is one line
# with the JSON manifest (the same options as the JSON upload, with "arquivos": [{"nome", "tamanho"}]),
# up to LIMITE_MANIFESTO, then the files' bytes as they are, in the manifest's order. Names, sizes and
# the total are checked before any byte of content is read; the bytes go to disk in BLOCO pieces.
TIPO_LOTE = 'application/vnd.vlado.lote'
EM_FLUXO = ('cadastrar', 'codex-documentos-cadastrar')
LIMITE_MANIFESTO = 64 * 1024
BLOCO = 1024 * 1024
LIMITE_DRENO = 1024 * 1024  # a refused upload's rest, read before closing (else a reset on Windows)


# O texto do aviso que a tela mostra tem uma versão; ela sobe com qualquer mudança do que o texto afirma.
VERSAO_AVISO = 1
PASTA_AVISOS = 'casos/.aviso_sigilo'
CONTA_LOCAL = 'local'  # modo local, sem contas: um único operador
_CONTA = re.compile(r'[a-z0-9]{1,64}')
_APURACAO = re.compile(ID_CASO)
# Só a Mesa escreve a confirmação: uma trava de thread basta. A trava de arquivo entre processos (``trava_arquivo``)
# espera de 1 em 1 s no Windows quando há disputa, e dez primeiros lotes simultâneos a pagariam em segundos.
_TRAVA_AVISOS = threading.Lock()


class AvisoPendente(ValueError):
    """O lote veio sem a confirmação do aviso de sigilo (``aviso_sigilo_pendente``, 400)."""

    def __init__(self):
        super().__init__(f'Confirme o aviso de sigilo (versão {VERSAO_AVISO}) para enviar estes documentos. '
                         'Nada foi cadastrado.')


def _conta_do_aviso(conta) -> str:
    """O id da conta que confirma; ``None`` (modo local) é o operador."""
    if isinstance(conta, dict):
        conta = conta.get('id')
    conta = CONTA_LOCAL if conta is None else conta
    if not isinstance(conta, str) or not _CONTA.fullmatch(conta):
        raise ValueError('Conta inválida para a confirmação do aviso.')
    return conta


def _arquivo_do_aviso(root: Path, caso: str) -> Path:
    """Resolve só a pasta, nunca o arquivo: ele é trocado por ``os.replace`` a cada gravação e, no Windows, resolvê-lo
    nesse instante devolve outra forma do caminho e o ``dentro`` o toma por fora do projeto (envios simultâneos).
    O nome vem de ``ID_CASO``, sem separador nem ponto duplo."""
    if not (isinstance(caso, str) and _APURACAO.fullmatch(caso)):
        raise ValueError('Identificador de apuração inválido.')
    return dentro(root, PASTA_AVISOS) / f'{caso}.json'


def _confirmacoes(root: Path, caso: str) -> dict:
    try:
        registro = ler_json(_arquivo_do_aviso(root, caso))
    except (OSError, ValueError):
        return {}
    contas = registro.get('contas') if isinstance(registro, dict) else None
    return contas if isinstance(contas, dict) else {}


def ocr_de_imagens() -> dict:
    """Se o OCR de imagens avulsas pode rodar neste computador, para a caixa do envio vir desligada e com explicação onde ele não há: ``{disponivel,
    motivo, motivo_codigo, idiomas_ausentes, aviso}``. ``motivo_codigo`` (``tesseract_ausente``, ``idioma_ausente``, ``ocr_desligado``, ``sem_motor`` ou
    ``nao_verificado``) é o que a tela traduz; ``motivo`` é o texto em português, para quem não traduz. O aviso é o do próprio OCR (texto automático,
    sujeito a erro). Só olha o ambiente: não processa nada."""
    import ocr
    codigo, ausentes = None, []
    try:
        estado = ocr.diagnostico()
        disponivel = bool(estado.get('disponivel'))
        if not disponivel:
            tesseract = estado.get('tesseract') or {}
            ausentes = list(tesseract.get('idiomas_ausentes') or [])
            codigo = ('ocr_desligado' if estado.get('habilitado') is False else 'idioma_ausente' if ausentes
                      else 'tesseract_ausente' if not tesseract.get('disponivel') else 'sem_motor')
        motivo = None if disponivel else ('O OCR de imagens não está disponível neste computador (' + (estado.get('motivo') or 'o Tesseract não foi encontrado').rstrip('.') +
                                          '). As imagens serão guardadas, mas o texto delas não será lido.')
    except Exception:  # noqa: BLE001 - a sonda nunca derruba a tela do envio
        disponivel, codigo = False, 'nao_verificado'
        motivo = 'Não foi possível verificar o OCR neste computador. As imagens serão guardadas, mas o texto delas pode não ser lido.'
    return {'disponivel': disponivel, 'motivo': motivo, 'motivo_codigo': codigo, 'idiomas_ausentes': ausentes, 'aviso': ocr.AVISO_OCR_IMAGEM}


def estado_do_aviso(root: Path, caso, conta) -> dict:
    """O que a tela precisa saber: a versão atual do aviso e se esta conta já o confirmou nesta apuração."""
    quem = _conta_do_aviso(conta)
    feita = (_confirmacoes(root, caso).get(quem) if isinstance(caso, str) and _APURACAO.fullmatch(caso) else None)
    confirmado = isinstance(feita, dict) and feita.get('versao') == VERSAO_AVISO
    return {'versao': VERSAO_AVISO, 'confirmado': confirmado,
            'confirmado_em_utc': feita.get('confirmado_em_utc') if confirmado else None}


def _gravar_confirmacao(root: Path, caso: str, conta, *, conta_deve_existir: bool = False) -> None:
    """Idempotente: quem já confirmou esta versão mantém a data da primeira vez. Com ``conta_deve_existir`` (os modos
    com contas), não grava a de uma conta que já não existe: o lote chega depois de a conta ser removida
    (``equipe-remover`` ou ``conta-excluir``, que apagam as confirmações dela sob esta mesma trava) e a confirmação
    não pode voltar ao registro (B1 da Coruja)."""
    quem = _conta_do_aviso(conta)
    arquivo = _arquivo_do_aviso(root, caso)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with _TRAVA_AVISOS:
        if conta_deve_existir and not acesso.conta_existe(root, quem):
            return
        contas = _confirmacoes(root, caso)
        atual = contas.get(quem)
        if isinstance(atual, dict) and atual.get('versao') == VERSAO_AVISO:
            return
        contas[quem] = {'versao': VERSAO_AVISO,
                        'confirmado_em_utc': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        _atomico(arquivo, _bytes({'formato': 1, 'caso': caso, 'contas': contas}))


def apagar_confirmacoes_da_conta(root: Path, conta) -> int:
    """A conta foi excluída: tira a confirmação dela de toda apuração (``conta-excluir`` e ``equipe-remover``).
    Devolve em quantas apurações havia uma. Um arquivo que ficar sem nenhuma confirmação é apagado."""
    quem = _conta_do_aviso(conta)
    pasta = dentro(root, PASTA_AVISOS)
    if not pasta.is_dir():
        return 0
    apuracoes = 0
    with _TRAVA_AVISOS:
        for arquivo in sorted(pasta.glob('*.json')):
            try:
                registro = ler_json(arquivo)
            except (OSError, ValueError):
                continue
            contas = registro.get('contas') if isinstance(registro, dict) else None
            if not isinstance(contas, dict) or quem not in contas:
                continue
            del contas[quem]
            apuracoes += 1
            if contas:
                _atomico(arquivo, _bytes({**registro, 'contas': contas}))
            else:
                arquivo.unlink()
    return apuracoes


@lixeira.leitura_da_exportacao
def itens_da_conta(root: Path, conta, casos) -> list:
    """Para a exportação dos próprios dados (E4b-2b de Contas): as confirmações do aviso de sigilo que a conta fez,
    ``[{tipo: 'aviso_sigilo', caso, criado_em, id}]`` (id: ``versao-<n>``, a versão do aviso que ela confirmou), só em
    ``casos`` (os que quem chama diz que ela alcança). É o que ``apagar_confirmacoes_da_conta`` apaga quando a conta
    sai: o que se guarda da pessoa aqui, ela leva. Apuração na lixeira fica de fora. O registro que não se lê, ou de
    forma inesperada, levanta ValueError ou OSError (a exportação diz que está incompleta), em vez de valer por "não
    confirmou", como na tela do envio."""
    casos, _ = lixeira.casos_da_exportacao(root, conta, casos)
    itens = []
    with _TRAVA_AVISOS:  # a gravação troca o arquivo: lido sob a mesma trava, nunca no meio da troca
        for caso in casos:
            arquivo = _arquivo_do_aviso(root, caso)
            if not arquivo.is_file():
                continue
            registro = ler_json(arquivo)
            contas = registro.get('contas') if isinstance(registro, dict) else None
            if not isinstance(contas, dict):
                raise ValueError('Registro do aviso de sigilo fora do esperado.')
            feita = contas.get(conta)
            if feita is None:
                continue
            if not isinstance(feita, dict) or type(feita.get('versao')) is not int:
                raise ValueError('Confirmação do aviso de sigilo fora do esperado.')
            itens.append(lixeira.item_exportado('aviso_sigilo', caso, feita.get('confirmado_em_utc'), f"versao-{feita['versao']}"))
    return itens


def _conferir_aviso(root: Path, caso, data, conta) -> bool:
    """Se o lote exige gravar a confirmação (a pessoa ainda não a tinha); recusa o que veio sem ela."""
    if not (isinstance(caso, str) and _APURACAO.fullmatch(caso)):
        return False  # id inválido: o cadastro recusa pelo próprio motivo
    if estado_do_aviso(root, caso, conta)['confirmado']:
        return False
    confirmada = data.get('aviso_sigilo')
    if type(confirmada) is int and confirmada == VERSAO_AVISO:
        return True
    raise AvisoPendente()


def ler_manifesto(rfile, tamanho):
    """The first line of a streamed batch: its JSON manifest."""
    linha = rfile.readline(min(tamanho, LIMITE_MANIFESTO))
    if not linha.endswith(b'\n'):
        raise ValueError('Envio em fluxo inválido: a primeira linha deve ser o manifesto em JSON, com até 64 KB.')
    return linha


class Fluxo:
    """What is left of a streamed batch's body: the files' bytes, in the manifest's order."""

    def __init__(self, rfile, restante):
        self.rfile, self.restante = rfile, restante

    def copiar(self, destino, tamanho):
        with open(destino, 'xb') as saida:
            falta = tamanho
            while falta:
                bloco = self.rfile.read(min(BLOCO, falta))
                if not bloco:
                    raise ValueError('O envio foi interrompido antes do fim; nenhum arquivo cadastrado.')
                saida.write(bloco)
                falta -= len(bloco)
                self.restante -= len(bloco)


def _nome(item):
    if not isinstance(item, dict):
        raise ValueError('Arquivo enviado inválido; lote não cadastrado.')
    name = item.get('nome')
    if (not isinstance(name, str) or not name or len(name) > 255
            or PureWindowsPath(name).name != name or PureWindowsPath(name).is_reserved()
            or name.endswith(('.', ' '))
            or any(ord(c) < 32 or c in ':\\/<>"|?*' for c in name)):
        raise ValueError('Nome de arquivo inválido; lote não cadastrado.')
    return name


def _sites_do_pedido(data):
    sites, dominio = data.get('sites'), data.get('dominio_permitido')
    if sites is not None and dominio:
        raise ValueError('Informe o domínio permitido ou a lista de sites, não os dois.')
    return sites if sites is not None else dominio


def receber_documentos(root, data, fila=None, fluxo=None, conta=None):
    """An upload: the files as base64 in the JSON (``data['arquivos']``) or, with ``fluxo``, streamed
    after the manifest line (see TIPO_LOTE). ``conta`` is who confirms the notice of secrecy (see the module
    docstring); ``None`` is the operator of the local mode."""
    files = data.get('arquivos')
    if not isinstance(files, list) or not 1 <= len(files) <= 100:
        raise ValueError('Envie de 1 a 100 arquivos por lote, até 50 MB no total.')
    if type(data.get('novo', False)) is not bool:
        raise ValueError('Indicação de novo caso inválida.')
    if type(data.get('assincrono', False)) is not bool:
        raise ValueError('Indicação de envio assíncrono inválida.')
    if type(data.get('ocr_imagens', False)) is not bool:
        raise ValueError('Indicação de OCR de imagens inválida: marque ou desmarque a caixa.')
    if fluxo is not None:  # everything checked before the first byte of content is read
        for item in files:
            _nome(item)
            if type(item.get('tamanho')) is not int or item['tamanho'] < 0 or 'base64' in item:
                raise ValueError('Envio em fluxo: cada arquivo do manifesto leva nome e tamanho, sem base64; '
                                 'lote não cadastrado.')
        total = sum(item['tamanho'] for item in files)
        if total > MAX_UPLOAD:
            raise ValueError('O lote excede 50 MB; nenhum arquivo cadastrado.')
        if total != fluxo.restante:
            raise ValueError('O tamanho dos arquivos no manifesto não confere com o corpo enviado; '
                             'nenhum arquivo cadastrado.')

    def gravar(folder):
        sources, total = [], 0
        for number, item in enumerate(files):
            name = _nome(item)
            if fluxo is not None:
                source = Path(folder) / str(number) / name
                source.parent.mkdir(parents=True)
                fluxo.copiar(source, item['tamanho'])
                sources.append(source)
                continue
            encoded = item.get('base64')
            if not isinstance(encoded, str):
                raise ValueError('Conteúdo de arquivo inválido; lote não cadastrado.')
            content = base64.b64decode(encoded, validate=True)
            total += len(content)
            if total > MAX_UPLOAD:
                raise ValueError('O lote excede 50 MB; nenhum arquivo cadastrado.')
            source = Path(folder) / str(number) / name
            source.parent.mkdir(parents=True)
            source.write_bytes(content)
            sources.append(source)
        return sources

    case = data.get('caso')
    if data.get('novo') and not case:
        case = 'apuracao_' + uuid.uuid4().hex
    gravar_aviso = _conferir_aviso(root, case, data, conta)  # refused before any byte of content is read
    # Nature omitted (or null) for an existing case: the case's own, decided when the batch is published.
    opcoes = {'titulo': data.get('titulo'), 'natureza': data.get('natureza'),
              'novo': data.get('novo', False), 'modo_fontes': data.get('modo_fontes'),
              # the sites of the "documents + web" mode: one domain (old form) or the list `sites` ({dominio, apelido?}); never both
              'dominio_permitido': _sites_do_pedido(data),
              # OCR das imagens avulsas: ligado por padrão quando o OCR está disponível neste computador (a mesma sonda da caixa do envio,
              # ``ocr_de_imagens``); sem ele, a imagem só é guardada, como antes. ``false`` explícito desliga. Roda na extração, no trabalhador
              # isolado (SEG-01), como o do PDF, sem chamada de modelo.
              'ocr_imagens': data['ocr_imagens'] if 'ocr_imagens' in data else ocr_de_imagens()['disponivel'],
              # o recibo diz quem decidiu (ocr_imagens_resumo.decisao: padrao ou pedido)
              'ocr_imagens_por_padrao': 'ocr_imagens' not in data}
    if fila is None:
        with tempfile.TemporaryDirectory(prefix='envio_documental_') as folder:
            recibo = cadastrar(root, case, gravar(folder), **opcoes)
        if gravar_aviso:
            _gravar_confirmacao(root, case, conta, conta_deve_existir=conta is not None)
        return recibo
    lote = fila.receber(case, gravar, **opcoes)
    if gravar_aviso:  # the first batch of this person was accepted: the confirmation goes with it
        _gravar_confirmacao(root, case, conta, conta_deve_existir=conta is not None)
    if data.get('assincrono'):
        return {'estado': 'enfileirado', **fila.consultar(lote=lote)}
    return fila.aguardar(lote)


def catalogo(root):
    """Read catalog metadata and directory names only; do not read inactive documents."""
    path = root / 'casos/catalogo.json'
    cases = ler_json(path)['casos'] if path.is_file() else []
    result = []
    removed = lixeira.ativos(root)
    for case in cases:
        identifier = case['id']
        if not re.fullmatch(ID_CASO, identifier):
            continue
        if lixeira.excluido(root, identifier, itens=removed):
            continue
        rounds = []
        folder = dentro(root, f'execucoes/{identifier}')
        try:
            runs = sorted(folder.iterdir()) if folder.is_dir() else []
        except PermissionError:
            result.append({'id': identifier, 'titulo': case.get('titulo', identifier),
                           'rodadas': [], 'aviso': 'Sem permissão para listar rodadas deste caso.'})
            continue
        for run in runs:
            if not re.fullmatch(ID_RODADA, run.name) or not run.is_dir():
                continue
            if lixeira.excluido(root, identifier, rodada=run.name, itens=removed):
                continue
            run = dentro(root, f'execucoes/{identifier}/{run.name}')
            index = dentro(run, 'indice')
            try:
                generations = [item.name for item in sorted(index.iterdir())
                               if re.fullmatch(ID_GERACAO, item.name)
                               and dentro(index, item.name).is_dir()
                               and dentro(index, f'{item.name}/manifesto.json').is_file()
                               and dentro(index, f'{item.name}/apuracao.sqlite').is_file()] if index.is_dir() else []
                rounds.append({'id': run.name, 'geracoes': generations})
            except PermissionError:
                rounds.append({'id': run.name, 'geracoes': [],
                               'aviso': 'Sem permissão para listar índices desta rodada.'})
        result.append({'id': identifier, 'titulo': case.get('titulo', identifier), 'rodadas': rounds})
    return {'casos': result}


def marcar_exemplo(root, resposta, conta, com_contas):
    """``exemplo: true`` na entrada do catálogo que é o exemplo da conta que pede (item 8; B1 da Coruja): a tela mostra a
    pílula "Exemplo" e esconde o envio de documentos. Decide a regra única ``exemplo.do_exemplo_da_conta`` (id, marca e
    registro); a ``exemplo: true`` gravada no catalogo.json não basta, e nenhuma outra conta recebe o campo."""
    import exemplo
    em_montagem = exemplo.estado_da_conta(root, conta)['montando'] if isinstance(conta, str) else None
    casos = [e for e in resposta.get('casos', []) if e.get('id') != em_montagem]  # not listed until it is ready
    for entrada in casos:
        if exemplo.id_de_exemplo(entrada.get('id')) and exemplo.do_exemplo_da_conta(root, entrada['id'], conta, com_contas):
            entrada['exemplo'] = True
    return {**resposta, 'casos': casos}
