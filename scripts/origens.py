"""De onde veio cada documento (dossiê de verificação, R-DOS-1).

O manifesto congelado grava ``origem_informada: null`` e a procedência dos downloads fica fora dele
(``casos/<caso>/procedencia_downloads.tsv``). O dossiê precisa dizer, para cada documento, de onde veio: o endereço e a hora do download, o
protocolo de LAI e a data da resposta, o remetente institucional ou "fonte protegida". Esse registro fica **à parte**, por documento, com o
histórico imutável das coleções (``evidencias.Colecao``): nada do manifesto, do ``corpus_id`` nem das rodadas congeladas é reescrito.

O TSV de downloads não vira registro sozinho: quando há um, ``listar`` o oferece como sugestão (casada pelo SHA-256 do original), e a
pessoa a confirma. Para ``fonte_protegida`` o registro não leva nenhum campo além do tipo: nem endereço, nem remetente, nem observação, nada que
permita chegar à fonte. O rótulo é neutro. Sem modelo e sem rede.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import re

import caderno
from comum import dentro
import evidencias as ev
import lai
import livro_registros

TIPOS = ('download', 'resposta_lai', 'remetente_institucional', 'fonte_protegida')
ROTULOS = {'download': 'Download (URL)', 'resposta_lai': 'Resposta de LAI (protocolo)', 'remetente_institucional': 'Remetente institucional',
           'fonte_protegida': 'Fonte protegida'}
DADOS_DO_TIPO = {'download': {'url', 'baixado_em', 'observacao'}, 'resposta_lai': {'protocolo', 'respondido_em', 'pedido_lai', 'observacao'},
                 'remetente_institucional': {'remetente', 'recebido_em', 'observacao'}, 'fonte_protegida': set()}
OBRIGATORIOS = {'download': {'url', 'baixado_em'}, 'resposta_lai': {'protocolo', 'respondido_em'}, 'remetente_institucional': {'remetente'},
                'fonte_protegida': set()}
CAMPOS_DADOS = {'url', 'baixado_em', 'protocolo', 'respondido_em', 'pedido_lai', 'remetente', 'recebido_em', 'observacao'}
PADROES = {'documento_id': None, 'documento_sha256': None, 'tipo': None, **dict.fromkeys(CAMPOS_DADOS)}
LIMITE_TSV = 2 * 1024 * 1024


def nome_publico(root, case, documento_id, nome=None, *, protegidos_do_caso=None):
    """O nome a mostrar de um documento: «Documento de fonte protegida D001» se ele é protegido, senão ``nome``. A regra única está em
    ``fonte_protegida``; ela existe aqui para quem já importa ``origens``."""
    import fonte_protegida
    return fonte_protegida.nome_publico(root, case, documento_id, nome, protegidos_do_caso=protegidos_do_caso)


def _documento(root, case, documento_id, sha):
    for doc in caderno.documentos(root, case)['documentos']:
        if doc['documento_id'] == documento_id and doc['sha256'] == sha:
            return doc
    raise ValueError('Documento ou hash fora do inventário desta apuração.')


def _dados(root, case, tipo, d: dict) -> dict:
    """Os campos do tipo, validados; os que não são do tipo ficam ``None``."""
    if tipo not in TIPOS:
        raise ValueError('Escolha a origem: download (endereço), resposta de LAI (protocolo), remetente institucional ou fonte protegida.')
    d = {k: v for k, v in d.items() if v not in (None, '')}  # o formulário manda vazio o que não é do tipo: vazio é ausente
    if set(d) - DADOS_DO_TIPO[tipo]:
        raise ValueError('Estes campos não valem para a origem escolhida.' if tipo != 'fonte_protegida' else
                         'A origem "fonte protegida" não leva nenhum outro dado: nada que permita chegar à fonte.')
    faltam = OBRIGATORIOS[tipo] - {k for k, v in d.items() if v not in (None, '')}
    if faltam:
        raise ValueError('Origem incompleta: falta ' + ', '.join(sorted(faltam)) + '.')
    saida = dict.fromkeys(CAMPOS_DADOS)
    if d.get('url') is not None:
        url = caderno._texto(d['url'], 'Endereço', 500)
        if not re.fullmatch(r'https?://[^\s]+', url):
            raise ValueError('Endereço: use um endereço que comece com http:// ou https://.')
        saida['url'] = url
    if d.get('baixado_em') is not None:
        valor = d['baixado_em']
        if not isinstance(valor, dict) or set(valor) != {'data', 'hora', 'fuso'}:
            raise ValueError('Download: informe a data, a hora e o fuso.')
        instante = datetime.combine(lai._data_informada(valor['data'], 'Data do download'), lai._hora(valor['hora'], 'Hora do download'),
                                    tzinfo=lai._fuso(valor['fuso'])).astimezone(timezone.utc)
        saida['baixado_em'] = {'data': valor['data'], 'hora': valor['hora'], 'fuso': valor['fuso'], 'utc': instante.isoformat(timespec='seconds')}
    if d.get('protocolo') is not None:
        saida['protocolo'] = caderno._texto(d['protocolo'], 'Protocolo', 100)
    for campo, rotulo in (('respondido_em', 'Data da resposta'), ('recebido_em', 'Data de recebimento')):
        if d.get(campo) is not None:
            saida[campo] = lai._data_informada(d[campo], rotulo).isoformat()
    if d.get('pedido_lai') is not None:
        pedido = d['pedido_lai']
        if not isinstance(pedido, str) or not re.fullmatch(r'L[a-f0-9]{32}', pedido):
            raise ValueError('Pedido de LAI inválido.')
        import lai_registro  # o registro dos pedidos importa as coleções: a conferência entra aqui, na hora
        lai_registro._ler_cadeia(root, case, pedido)  # o pedido existe nesta apuração
        saida['pedido_lai'] = pedido
    if d.get('remetente') is not None:
        saida['remetente'] = caderno._texto(d['remetente'], 'Remetente', 200)
    if d.get('observacao') is not None:
        saida['observacao'] = caderno._texto(d['observacao'], 'Observação', 500)
    return saida


def _regras(state):
    """Regras puras, reaplicadas pelo Core na leitura de cada evento do histórico."""
    if not isinstance(state['documento_id'], str) or not state['documento_id'] or not re.fullmatch(ev.HASH, str(state['documento_sha256'])):
        raise ValueError('Documento da origem inválido.')
    tipo = state['tipo']
    if tipo not in TIPOS:
        raise ValueError('Origem inválida.')
    preenchidos = {k for k in CAMPOS_DADOS if state[k] is not None}
    if preenchidos - DADOS_DO_TIPO[tipo] or OBRIGATORIOS[tipo] - preenchidos:
        raise ValueError('Campos da origem não conferem com o tipo.')


def _normalizar(root, case, data, atual, identificador):
    if atual is None:
        if not {'documento_id', 'documento_sha256', 'tipo'} <= set(data) or set(data) - {'documento_id', 'documento_sha256', 'tipo', *CAMPOS_DADOS}:
            raise ValueError('Campos inválidos no registro da origem.')
        documento = _documento(root, case, data['documento_id'], data['documento_sha256'])
        if any(i['estado']['documento_id'] == documento['documento_id'] for i in COLECAO.listar(root, case) if not i['divergente']):
            raise ValueError('Este documento já tem a origem registrada: corrija o registro dele em vez de criar outro.')
        dados = _dados(root, case, data['tipo'], {k: v for k, v in data.items() if k in CAMPOS_DADOS})
        state = {'documento_id': documento['documento_id'], 'documento_sha256': documento['sha256'], 'tipo': data['tipo'], **dados}
    else:
        if 'tipo' not in data or set(data) - {'tipo', *CAMPOS_DADOS}:
            raise ValueError('Campos inválidos na correção da origem.')
        if atual['tipo'] == 'fonte_protegida' and data['tipo'] != 'fonte_protegida':
            # A marca nunca sai (a proteção é a união de todos os registros): aceitar a correção a mostraria como feita sem efeito nenhum.
            raise ValueError('A proteção de fonte não se retira nesta versão.')
        dados = _dados(root, case, data['tipo'], {k: v for k, v in data.items() if k in CAMPOS_DADOS})
        state = {**{k: atual[k] for k in ('documento_id', 'documento_sha256')}, 'tipo': data['tipo'], **dados}
        if {k: state[k] for k in PADROES} == {k: atual[k] for k in PADROES}:
            raise ValueError('Nada mudou na origem.')
    _regras(state)
    return state


COLECAO = ev.Colecao('origens', 'O', PADROES, _normalizar, _regras, 'origens dos documentos', livro=True)


def _pastas_do_livro(root, case) -> dict:
    """Para o livro de registros (P66): ``{id: pasta}`` dos registros de origem da apuração, só pelos nomes (quem conta os eventos é o livro). Sem a
    conferência da lixeira de ``COLECAO.pasta``: o livro confere a apuração que existir. Pasta ausente: ``{}``; a listagem que falha lança ``OSError``, e
    quem confere fecha."""
    pasta = dentro(root, f'casos/{case}/quadros/{COLECAO.nome}')
    if not pasta.is_dir():
        return {}
    return {p.name: p for p in pasta.iterdir() if re.fullmatch(COLECAO.id, p.name) and p.is_dir()}


def _leitura_do_livro(root, case, identificador):
    """A leitura do próprio mecanismo, para a ativação só atestar o histórico que ela aceita: ``ValueError`` se ele é divergente."""
    COLECAO.detalhe(root, case, identificador)


livro_registros.registrar_mecanismo(COLECAO.nome, _pastas_do_livro, _leitura_do_livro)


def _visao(record):
    estado, historico = record['estado'], record['historico']
    return {'id': record['id'], 'sha256': record['sha256'], 'tipo': estado['tipo'], 'rotulo': ROTULOS[estado['tipo']],
            **{k: estado[k] for k in CAMPOS_DADOS if estado[k] is not None}, 'registrada_por': historico[0]['autor'],
            'registrada_em_utc': historico[0]['em_utc'], 'atualizada_por': historico[-1]['autor'], 'atualizada_em_utc': historico[-1]['em_utc'],
            'versoes': len(historico)}


def por_documento(root, case) -> dict:
    """``{documento_id: registro da origem}`` das origens legíveis da apuração (para mostrar a origem de cada documento). Com mais de um registro legível para
    o mesmo documento (criados durante uma divergência e depois restaurados), vale o de **fonte protegida**, se houver; senão o mais novo. Nunca "o mais
    velho" nem "o primeiro". Quem protege usa ``fonte_protegida.protegidos`` (a união dos registros), não este dicionário."""
    return _por_documento(COLECAO.listar(root, case))


def _por_documento(itens) -> dict:
    """A escolha de ``por_documento`` sobre os itens já lidos (do mais novo para o mais velho). ``listar`` usa a mesma (C10 da segunda passada da
    Tranca): antes, a tela das origens ficava com o registro mais velho e calculava ``protegida`` por ele."""
    saida = {}
    for item in itens:
        if item['divergente']:
            continue
        doc = item['estado']['documento_id']
        if doc not in saida or (item['estado']['tipo'] == 'fonte_protegida' and saida[doc]['tipo'] != 'fonte_protegida'):
            saida[doc] = _visao(item)
    return saida


def sugestoes_de_download(root, case) -> dict:
    """``{sha256: {url, baixado_em_utc, arquivo}}`` do ``procedencia_downloads.tsv`` da apuração, se houver; vazio se não houver ou se não
    se lê. O arquivo é do projeto (``casos/<caso>/``), nunca um caminho que vem do cliente."""
    try:
        caminho = dentro(root, f'casos/{case}/procedencia_downloads.tsv')
        if not caminho.is_file() or caminho.stat().st_size > LIMITE_TSV:
            return {}
        achados = {}
        with caminho.open(encoding='utf-8-sig', newline='') as arquivo:
            for linha in csv.DictReader(arquivo, delimiter='\t'):
                sha = (linha.get('sha256') or '').strip().lower()
                if re.fullmatch(r'[a-f0-9]{64}', sha) and (linha.get('url') or '').strip():
                    achados[sha] = {'url': linha['url'].strip(), 'baixado_em_utc': (linha.get('baixado_em_utc') or '').strip() or None,
                                    'arquivo': (linha.get('arquivo') or '').strip() or None}
        return achados
    except (OSError, ValueError, csv.Error, UnicodeDecodeError):
        return {}


def listar(root, case):
    """Cada documento da apuração com a origem registrada (ou ``None``) e, quando não há registro, a sugestão do TSV de downloads."""
    itens = COLECAO.listar(root, case)
    registros = _por_documento(itens)  # o mesmo registro que por_documento mostra: o de fonte protegida, senão o mais novo (C10)
    broken = [{'id': item['id'], 'erro': item['erro']} for item in itens if item['divergente']]
    sugestoes = sugestoes_de_download(root, case)
    linhas = []
    for doc in caderno.documentos(root, case)['documentos']:
        origem = registros.get(doc['documento_id'])
        protegida = bool(origem and origem['tipo'] == 'fonte_protegida')
        sugestao = None if origem else sugestoes.get(doc['sha256'])
        linhas.append({'documento_id': doc['documento_id'], 'sha256': doc['sha256'],
                       'nome_recebido': None if protegida else doc['nome_recebido'], 'origem': origem,
                       'sugestao_do_download': sugestao and {'url': sugestao['url'], 'baixado_em_utc': sugestao['baixado_em_utc']}})
    return {'caso': case, 'documentos': linhas, 'total': len(linhas), 'sem_origem': sum(1 for i in linhas if i['origem'] is None),
            'tipos': [{'tipo': t, 'rotulo': ROTULOS[t]} for t in TIPOS], 'divergentes': broken}


def detalhe(root, case, identificador):
    return _visao(COLECAO.detalhe(root, case, identificador))


def registrar(root, data, conta=None):
    """Registra a origem de um documento: ``{caso, requisicao_id, autor?, documento_id, documento_sha256, tipo, …}`` (um só por documento) ou,
    com ``id`` e ``anterior_sha256``, corrige a que existe (``{tipo, …}``: o histórico guarda a anterior). Campos por tipo: ``download``
    (``url``, ``baixado_em`` {data, hora, fuso}), ``resposta_lai`` (``protocolo``, ``respondido_em``, ``pedido_lai?``), ``remetente_institucional``
    (``remetente``, ``recebido_em?``), ``fonte_protegida`` (nenhum); todos, menos o último, aceitam ``observacao``."""
    if not isinstance(data, dict) or set(data) - {'caso', 'requisicao_id', 'autor', 'observacao', 'id', 'anterior_sha256', 'documento_id',
                                                   'documento_sha256', 'tipo', *CAMPOS_DADOS}:
        raise ValueError('Campos inválidos no registro da origem.')
    # ``observacao`` do Core (nota do evento) e a do documento são o mesmo campo: aqui só vale a do documento.
    corpo = dict(data)
    return COLECAO.salvar(root, corpo, 'atualizar' if 'id' in data else 'criar', conta)
