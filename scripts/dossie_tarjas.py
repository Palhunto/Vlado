"""As tarjas da versão de entrega do dossiê (D5; R-DOS-7).

A versão de entrega vai a quem não é da redação (um advogado, um órgão, o outro lado). Antes de sair, o texto dela passa por tarjas: só **padrões
objetivos** saem sozinhos (CPF, telefone, e-mail e endereço com CEP); o que mais identifica alguém é o **editor** quem marca, termo por termo, e o
editor desfaz qualquer tarja automática dizendo o motivo. Nada aqui adivinha nome de gente. As tarjas valem para o **texto** do dossiê (o JSON e o
PDF saem do mesmo modelo já tarjado: a palavra não está em nenhum dos dois); não valem dentro dos arquivos originais, e por isso o pacote de entrega
sai sem eles, a menos que o editor mande incluí-los sabendo disso.

Cada decisão do editor é um registro com histórico imutável (``evidencias.Colecao``, prefixo ``W``), uma por termo e por texto da matéria. Sem modelo
e sem rede.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re
import unicodedata

import caderno
import evidencias as ev
import conferencia_redacao as redacao

TIPOS = {'cpf': 'CPF', 'telefone': 'telefone', 'email': 'e-mail', 'endereco': 'endereço', 'editor': 'marcada pelo editor'}
ACOES = ('marcar', 'reverter', 'restaurar')
SEM_TARJA = ('sha256', 'hash', 'caminho')  # chaves cujo valor nunca é varrido: hashes e caminhos de arquivo
LIMITE_TERMO = 200
MINIMO_TERMO = 3
PADROES = {'texto_id': None, 'chave': None, 'tipo': None, 'origem': None, 'termo': None, 'situacao': None, 'motivo': None}

_VIA = r'(?:Rua|R\.|Avenida|Av\.|Travessa|Tv\.|Alameda|Pra[çc]a|Rodovia|Estrada)'
_CEP = r'\d{5}-?\d{3}'
# Códigos de área (DDD) que existem: o que fica de fora (20, 23, 25, 26, 29, 30, 36, 39, 40, 50, 52 a 60, 70, 72, 76, 78, 80, 90 e 00 a 10) não é telefone.
_DDDS = {11, 12, 13, 14, 15, 16, 17, 18, 19, 21, 22, 24, 27, 28, 31, 32, 33, 34, 35, 37, 38, 41, 42, 43, 44, 45, 46, 47, 48, 49, 51, 53, 54, 55,
         61, 62, 63, 64, 65, 66, 67, 68, 69, 71, 73, 74, 75, 77, 79, 81, 82, 83, 84, 85, 86, 87, 88, 89, 91, 92, 93, 94, 95, 96, 97, 98, 99}


def _digitos(literal: str) -> str:
    return re.sub(r'\D', '', literal)


def _cpf_com_dv(literal: str) -> bool:
    return _cpf_valido(_digitos(literal))


def _celular_em_digitos(literal: str) -> bool:
    """11 dígitos com DDD que existe e o 9 do celular na frente do número (com ou sem o 55 do país)."""
    d = _digitos(literal)
    d = d[2:] if len(d) == 13 and d.startswith('55') else d
    return len(d) == 11 and int(d[:2]) in _DDDS and d[2] == '9'


def _fixo_sem_parenteses(literal: str) -> bool:
    """DDD que existe e número que não começa como ano (19xx e 20xx: «processo 12 2021-2022» não é telefone)."""
    d = _digitos(literal)
    return len(d) == 10 and int(d[:2]) in _DDDS and d[2:4] not in ('19', '20')


# (tipo, padrão, conferência extra do que o padrão achou). A ordem decide o empate (o CPF antes do telefone de 11 dígitos).
_DETECTORES = [
    ('endereco', re.compile(rf'(?<!\w){_VIA}\s[^\n]{{0,110}}?(?<!\d){_CEP}(?!\d)', re.I), None),
    ('endereco', re.compile(r'(?<![\w-])CEP:?\s*\d{5}-?\d{3}(?![\d-])', re.I), None),
    ('endereco', re.compile(r'(?<![\d-])\d{5}-\d{3}(?![\d-])'), None),
    ('email', re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+'), None),
    ('cpf', re.compile(r'(?<![\w.-])\d{3}\.\d{3}\.\d{3}-\d{2}(?![\w-])'), None),
    ('cpf', re.compile(r'(?<![\w.-])\d{3} \d{3} \d{3} \d{2}(?![\w-])'), _cpf_com_dv),
    ('cpf', re.compile(r'(?<![\w.-])\d{11}(?![\w-])'), _cpf_com_dv),
    ('telefone', re.compile(r'(?<![\w-])(?:\+55\s?)?\(\d{2}\)\s?9?\d{4}-?\d{4}(?!\d)'), None),
    ('telefone', re.compile(r'(?<![\w-])(?:\+55\s?)?\d{2}\s9\d{4}-\d{4}(?!\d)'), None),
    ('telefone', re.compile(r'(?<![\w-])9\d{4}-\d{4}(?!\d)'), None),
    ('telefone', re.compile(r'(?<![\w+-])\d{2} [2-5]\d{3}-\d{4}(?!\d)'), _fixo_sem_parenteses),
    ('telefone', re.compile(r'(?<![\w+-])(?:\+?55)?\d{11}(?![\w-])'), _celular_em_digitos),
]


def _cpf_valido(digitos: str) -> bool:
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d) * (tamanho + 1 - i) for i, d in enumerate(digitos[:tamanho]))
        if int(digitos[tamanho]) != (soma * 10 % 11) % 10:
            return False
    return True


def _normalizar_literal(tipo: str, literal: str) -> str:
    if tipo in ('cpf', 'telefone'):
        return re.sub(r'\D', '', literal)
    if tipo == 'email':
        return literal.strip().lower()
    return ' '.join(literal.split()).casefold()


def chave_de(tipo: str, literal: str) -> str:
    """A identidade de uma tarja: o tipo e o literal normalizado (o CPF e o telefone só pelos dígitos, o e-mail em minúsculas)."""
    return hashlib.sha256(f'{tipo}\x00{_normalizar_literal(tipo, literal)}'.encode('utf-8')).hexdigest()


def _varrer(valor, caminho=()):
    """Cada ``(dicionário ou lista, chave, texto)`` de texto do modelo, menos os hashes e caminhos de arquivo."""
    if isinstance(valor, dict):
        for k, v in valor.items():
            if isinstance(v, str):
                if not any(parte in k for parte in SEM_TARJA):
                    yield valor, k, v
            else:
                yield from _varrer(v, caminho + (k,))
    elif isinstance(valor, list):
        for i, v in enumerate(valor):
            if isinstance(v, str):
                yield valor, i, v
            else:
                yield from _varrer(v, caminho + (i,))


def _achados(texto: str):
    """Os trechos objetivos do texto: ``[(início, fim, tipo)]`` sem sobreposição (vence o que começa antes e, empatando, o mais longo)."""
    brutos = []
    for tipo, padrao, confere in _DETECTORES:
        for m in padrao.finditer(texto):
            if confere is not None and not confere(m.group(0)):
                continue
            brutos.append((m.start(), m.end(), tipo))
    brutos.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    saida, fim = [], -1
    for inicio, termino, tipo in brutos:
        if inicio >= fim:
            saida.append((inicio, termino, tipo))
            fim = termino
    return saida


def detectar(modelo: dict) -> list[dict]:
    """As tarjas automáticas do modelo: ``[{chave, tipo, exemplo, ocorrencias, onde}]``, em ordem estável. ``onde``: os identificadores das
    afirmações (``AF-…``) em que aparece e ``"cabeçalho"``/``"anexos"`` quando é fora delas."""
    achados = {}
    lugares = [(a['identificador'], a) for a in modelo['afirmacoes']] + [('cabeçalho', modelo['cabecalho']), ('anexos', modelo['anexos']),
                                                                          ('fora da publicação', modelo.get('fora_da_publicacao'))]
    for onde, parte in lugares:
        for _, _, texto in _varrer(parte):
            for inicio, fim, tipo in _achados(texto):
                literal = texto[inicio:fim]
                chave = chave_de(tipo, literal)
                item = achados.setdefault(chave, {'chave': chave, 'tipo': tipo, 'exemplo': literal, 'ocorrencias': 0, 'onde': []})
                item['ocorrencias'] += 1
                if onde not in item['onde']:
                    item['onde'].append(onde)
    return sorted(achados.values(), key=lambda x: (x['tipo'], x['exemplo']))


def _marcas(decisoes: list[dict]) -> tuple[dict, dict]:
    """``(termos do editor tarjados {chave: termo}, chaves automáticas revertidas {chave: decisão})``."""
    editor = {d['chave']: d['termo'] for d in decisoes if d['origem'] == 'editor' and d['situacao'] == 'tarjada'}
    revertidas = {d['chave']: d for d in decisoes if d['origem'] == 'automatica' and d['situacao'] == 'revertida'}
    return editor, revertidas


# C5 da segunda passada da Tranca: o termo do editor casa com o mesmo nome escrito de outro modo, como ele chega do texto de um PDF (acentos
# decompostos, ligadura «fi» (U+FB01), hífen invisível, espaço de largura zero, palavra partida por hífen na quebra de linha). Os dois lados são comparados
# numa forma só para achar; o que se tarja é o trecho do texto como ele está, que não muda.
_INVISIVEIS = frozenset('\u00ad\u200b\u200c\u200d\u2060\ufeff')   # hífen invisível, largura zero (espaço, não-junção, junção), junção de palavra, BOM
# Entre dois caracteres de uma palavra do termo: a palavra partida na quebra de linha, com ou sem hífen, ou só o hífen. O espaço sozinho não: com ele,
# «Ana» casava atravessando palavras («par[a na]ção», «inteir[a na]», N1 da Coruja no c0af8f62).
_DENTRO_DA_PALAVRA = r'(?:-?[^\S\n]*\n\s*|-)?'
_MARCAS = re.compile('[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]')   # acentos soltos (marcas que combinam)
ROTULO_DO_EDITOR = '[tarja: marcada pelo editor]'


def _forma_de_busca(texto: str) -> tuple[str, list[tuple[int, int]] | None]:
    """``(forma, origem)``: o texto em NFKC e sem diferença de caixa, sem os invisíveis. ``origem[k]`` é o trecho ``(início, fim)`` do texto
    de onde veio o caractere ``k`` da forma (a letra e os acentos soltos que a seguem são um trecho só); None quando é o mesmo ``k``."""
    if _INVISIVEIS.isdisjoint(texto) and not _MARCAS.search(texto) and unicodedata.is_normalized('NFKC', texto):
        forma = texto.casefold()
        if len(forma) == len(texto):
            return forma, None
    forma, origem = [], []
    i, n = 0, len(texto)
    while i < n:
        if texto[i] in _INVISIVEIS:
            i += 1
            continue
        j = i + 1
        while j < n and (unicodedata.combining(texto[j]) or texto[j] in _INVISIVEIS):
            j += 1
        for c in unicodedata.normalize('NFKC', ''.join(c for c in texto[i:j] if c not in _INVISIVEIS)).casefold():
            forma.append(c)
            origem.append((i, j))
        i = j
    return ''.join(forma), origem


def _padrao_do_termo(termo: str):
    """A expressão que acha o termo na forma de busca: as palavras com qualquer espaço entre elas (ou nenhum) e, dentro de cada palavra,
    a quebra de linha com ou sem hífen (o espaço só junto da quebra). None para termo vazio."""
    palavras = _forma_de_busca(termo)[0].split()
    return re.compile(r'\s*'.join(_DENTRO_DA_PALAVRA.join(re.escape(c) for c in p) for p in palavras)) if palavras else None


def _padroes_do_editor(editor: dict) -> list:
    """``[(chave, expressão)]`` dos termos do editor, o de forma mais longa primeiro (cobre o trecho antes de um termo contido nele)."""
    padroes = [(len(_forma_de_busca(termo)[0]), chave, _padrao_do_termo(termo)) for chave, termo in editor.items()]
    return [(chave, padrao) for _, chave, padrao in sorted(padroes, key=lambda x: (-x[0], x[1])) if padrao is not None]


def _trechos_do_editor(texto: str, padroes: list) -> list[tuple[int, int, str]]:
    """Os trechos do texto que os termos do editor cobrem, ``[(início, fim, chave)]`` em ordem e sem sobreposição: o achado que cai num trecho
    já coberto não conta de novo."""
    forma, origem = _forma_de_busca(texto)
    trechos = []
    for chave, padrao in padroes:
        for m in padrao.finditer(forma):
            inicio, fim = (m.start(), m.end()) if origem is None else (origem[m.start()][0], origem[m.end() - 1][1])
            if all(fim <= a or inicio >= b for a, b, _ in trechos):
                trechos.append((inicio, fim, chave))
    return sorted(trechos)


def _substituir(texto: str, padroes: list, revertidas: dict, contagem: dict, tipos: dict) -> str:
    """O texto com as tarjas: primeiro os termos do editor (``padroes``, de ``_padroes_do_editor``), depois os padrões objetivos que ele não
    reverteu. Os termos são achados todos no texto de entrada, e nenhum casa dentro do rótulo de outra tarja."""
    if padroes:
        partes, cursor = [], 0
        for inicio, fim, chave in _trechos_do_editor(texto, padroes):
            partes += [texto[cursor:inicio], ROTULO_DO_EDITOR]
            cursor = fim
            contagem[chave] = contagem.get(chave, 0) + 1
        texto = ''.join(partes) + texto[cursor:]
    partes, cursor = [], 0
    for inicio, fim, tipo in _achados(texto):
        chave = chave_de(tipo, texto[inicio:fim])
        if chave in revertidas:
            continue
        partes.append(texto[cursor:inicio])
        partes.append(f'[tarja: {TIPOS[tipo]}]')
        cursor = fim
        contagem[chave] = contagem.get(chave, 0) + 1
        tipos[chave] = tipo
    partes.append(texto[cursor:])
    return ''.join(partes)


def aplicar(modelo: dict, decisoes: list[dict]) -> tuple[dict, dict]:
    """O modelo com as tarjas aplicadas em todo texto (menos hashes e caminhos) e o anexo E: ``(modelo_tarjado, anexo_e)``. O modelo de entrada
    não muda. O anexo E conta as tarjas por tipo e lista as revertidas, com o motivo; nunca traz o que foi tarjado."""
    saida = deepcopy(modelo)
    editor, revertidas = _marcas(decisoes)
    padroes = _padroes_do_editor(editor)
    contagem: dict = {}
    tipos: dict = {}  # o tipo de cada tarja automática, visto onde ela foi aplicada
    for pai, chave, texto in list(_varrer(saida)):
        novo = _substituir(texto, padroes, revertidas, contagem, tipos)
        if novo != texto:
            pai[chave] = novo
    por_chave = {d['chave']: d for d in decisoes}
    tarjas = []
    for chave, n in contagem.items():
        d = por_chave.get(chave)
        tipo = d['tipo'] if d else tipos.get(chave, 'editor')
        tarjas.append({'tipo': tipo, 'rotulo': TIPOS[tipo], 'origem': d['origem'] if d else 'automatica', 'ocorrencias': n})
    for ordem, t in enumerate(sorted(tarjas, key=lambda x: (x['origem'], x['tipo'])), 1):
        t['ordem'] = ordem
    por_tipo: dict = {}
    for t in tarjas:
        por_tipo[t['rotulo']] = por_tipo.get(t['rotulo'], 0) + t['ocorrencias']
    anexo = {'tarjas': sorted(tarjas, key=lambda x: x['ordem']), 'por_tipo': por_tipo, 'total_de_ocorrencias': sum(por_tipo.values()),
             'revertidas': [{'tipo': d['tipo'], 'rotulo': TIPOS[d['tipo']], 'motivo': d['motivo'], 'revertida_por': d.get('por'), 'revertida_em_utc': d.get('em_utc')}
                            for d in decisoes if d['origem'] == 'automatica' and d['situacao'] == 'revertida'],
             'aviso': ('Saem sozinhos só CPF, telefone, e-mail e endereço com CEP. Qualquer outro dado pessoal só foi tarjado se o editor o marcou. '
                       'As tarjas valem para o texto deste dossiê, não para dentro dos arquivos originais.')}
    return saida, anexo


# ---- o registro das decisões do editor -------------------------------------------------------------------------------------------------------


def _regras(state):
    if not isinstance(state['texto_id'], str) or not re.fullmatch(redacao.ID_TEXTO, state['texto_id']) or not re.fullmatch(ev.HASH, str(state['chave'])):
        raise ValueError('Tarja inválida.')
    if state['tipo'] not in TIPOS or state['origem'] not in ('automatica', 'editor') or state['situacao'] not in ('tarjada', 'revertida'):
        raise ValueError('Tarja inválida.')
    if (state['origem'] == 'editor') != (state['tipo'] == 'editor') or (state['origem'] == 'editor') != bool(state['termo']):
        raise ValueError('Tarja inválida: o termo e o tipo valem só para o que o editor marca.')
    if state['situacao'] == 'revertida' and not state['motivo']:
        raise ValueError('Diga o motivo de desfazer a tarja.')


def _normalizar(root, case, data, atual, identificador):
    if set(data) - set(PADROES):
        raise ValueError('Campos inválidos no registro da tarja.')
    state = {k: data.get(k, atual[k] if atual else None) for k in PADROES}
    if atual is not None and any(state[k] != atual[k] for k in ('texto_id', 'chave', 'tipo', 'origem', 'termo')):
        raise ValueError('Só a situação e o motivo de uma tarja mudam.')
    for campo, rotulo in (('motivo', 'Motivo'), ('termo', 'Termo')):
        if state[campo] not in (None, ''):
            state[campo] = caderno._texto(state[campo], rotulo, LIMITE_TERMO if campo == 'termo' else 500)
        else:
            state[campo] = None
    _regras(state)
    return state


COLECAO = ev.Colecao('tarjas', 'W', PADROES, _normalizar, _regras, 'tarjas da versão de entrega')


def decisoes(root, case, texto_id) -> list[dict]:
    """As decisões do editor sobre as tarjas do texto, com quem decidiu e quando (do histórico)."""
    saida = []
    for item in COLECAO.listar(root, case):
        if item['divergente'] or item['estado']['texto_id'] != texto_id:
            continue
        ultimo = item['historico'][-1]
        saida.append({'id': item['id'], 'sha256': item['sha256'], **item['estado'], 'por': ultimo['autor'], 'em_utc': ultimo['em_utc']})
    return sorted(saida, key=lambda d: (d['origem'], d['tipo'], d['chave']))


def _existente(root, case, texto_id, chave):
    return next((d for d in decisoes(root, case, texto_id) if d['chave'] == chave), None)


def registrar(root, data, modelo, conta=None) -> dict:
    """``{caso, requisicao_id, autor?, texto_id, acao, termo?, chave?, tipo?, motivo?}``. ``marcar``: o editor tarja um termo (3 a 200 caracteres,
    sem diferenciar maiúsculas). ``reverter``: desfaz uma tarja (``chave`` da lista ``dossie-tarjas``; o motivo é obrigatório). ``restaurar``:
    volta a tarjar o que foi revertido. Repetir a mesma tentativa (``requisicao_id``) devolve o que ela fez. ``modelo``: o do texto, para
    conferir que a tarja automática existe."""
    campos = {'caso', 'requisicao_id', 'autor', 'texto_id', 'acao', 'termo', 'chave', 'motivo'}
    if not isinstance(data, dict) or set(data) - campos or data.get('acao') not in ACOES:
        raise ValueError('Escolha o que fazer com a tarja: marcar, reverter ou restaurar.')
    case, texto_id, rid, acao = data.get('caso'), data.get('texto_id'), data.get('requisicao_id'), data['acao']
    if not isinstance(texto_id, str) or not re.fullmatch(redacao.ID_TEXTO, texto_id):
        raise ValueError('Texto da matéria inválido.')
    if not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{32}', rid):
        raise ValueError('Identidade de salvamento inválida.')
    base = {'caso': case, 'requisicao_id': rid, 'autor': data.get('autor')}
    pasta_existente = next((i for i in COLECAO.listar(root, case) if not i['divergente'] and i['estado']['texto_id'] == texto_id
                            and any(e['requisicao_id'] == rid for e in i['historico'])), None)
    if pasta_existente:  # a mesma tentativa: devolve o que ela fez
        return _visao(COLECAO.detalhe(root, case, pasta_existente['id']))
    if acao == 'marcar':
        termo = ' '.join(str(data.get('termo') or '').split())
        if not MINIMO_TERMO <= len(termo) <= LIMITE_TERMO:
            raise ValueError(f'Informe o termo a tarjar, com {MINIMO_TERMO} a {LIMITE_TERMO} caracteres.')
        chave = chave_de('editor', termo)
        existente = _existente(root, case, texto_id, chave)
        if existente and existente['situacao'] == 'tarjada':
            raise ValueError('Este termo já está tarjado.')
        if existente:
            return _visao(COLECAO.salvar(root, {**base, 'id': existente['id'], 'anterior_sha256': existente['sha256'], 'situacao': 'tarjada',
                                                'motivo': data.get('motivo')}, 'atualizar', conta))
        return _visao(COLECAO.salvar(root, {**base, 'texto_id': texto_id, 'chave': chave, 'tipo': 'editor', 'origem': 'editor', 'termo': termo,
                                            'situacao': 'tarjada', 'motivo': data.get('motivo')}, 'criar', conta))
    chave = data.get('chave')
    if not isinstance(chave, str) or not re.fullmatch(ev.HASH, chave):
        raise ValueError('Escolha a tarja na lista.')
    existente = _existente(root, case, texto_id, chave)
    automatica = next((d for d in detectar(modelo() if callable(modelo) else modelo) if d['chave'] == chave), None) if existente is None else None
    if existente is None and automatica is None:
        raise ValueError('Esta tarja não está na lista deste texto.')
    if acao == 'reverter':
        if not data.get('motivo'):
            raise ValueError('Diga o motivo de desfazer a tarja.')
        if existente and existente['situacao'] == 'revertida':
            raise ValueError('Esta tarja já foi desfeita.')
        if existente:
            return _visao(COLECAO.salvar(root, {**base, 'id': existente['id'], 'anterior_sha256': existente['sha256'], 'situacao': 'revertida',
                                                'motivo': data['motivo']}, 'atualizar', conta))
        return _visao(COLECAO.salvar(root, {**base, 'texto_id': texto_id, 'chave': chave, 'tipo': automatica['tipo'], 'origem': 'automatica',
                                            'termo': None, 'situacao': 'revertida', 'motivo': data['motivo']}, 'criar', conta))
    if existente is None or existente['situacao'] != 'revertida':
        raise ValueError('Esta tarja não foi desfeita.')
    return _visao(COLECAO.salvar(root, {**base, 'id': existente['id'], 'anterior_sha256': existente['sha256'], 'situacao': 'tarjada',
                                        'motivo': data.get('motivo')}, 'atualizar', conta))


def _visao(record) -> dict:
    estado, ultimo = record['estado'], record['historico'][-1]
    return {'id': record['id'], 'sha256': record['sha256'], **estado, 'rotulo': TIPOS[estado['tipo']], 'por': ultimo['autor'], 'em_utc': ultimo['em_utc']}


def ocorrencias_do_editor(modelo: dict, decisoes_do_texto) -> dict:
    """Quantas vezes cada termo marcado pelo editor aparece no texto do modelo, cada termo por si (``{chave: n}``). Zero quer dizer que a
    tarja não cobre nada: o nome pode estar escrito de um modo que a busca não alcança (C5), e a tela avisa."""
    padroes = {d['chave']: _padrao_do_termo(d['termo']) for d in decisoes_do_texto if d['origem'] == 'editor' and d.get('termo')}
    contagem = dict.fromkeys(padroes, 0)
    vivos = [(chave, padrao) for chave, padrao in padroes.items() if padrao is not None]
    if vivos:
        for _, _, texto in _varrer(modelo):
            forma = _forma_de_busca(texto)[0]
            for chave, padrao in vivos:
                contagem[chave] += sum(1 for _ in padrao.finditer(forma))
    return contagem


def listar(root, case, texto_id, modelo) -> dict:
    """``dossie-tarjas``: o que a versão de entrega tarjaria neste texto, para o editor conferir: as automáticas (com o que foi achado e onde,
    e se o editor as desfez), as que o editor marcou e quantas ocorrências cada uma cobre."""
    registradas = {d['chave']: d for d in decisoes(root, case, texto_id)}
    automaticas = []
    for d in detectar(modelo):
        r = registradas.get(d['chave'])
        automaticas.append({**d, 'rotulo': TIPOS[d['tipo']], 'situacao': r['situacao'] if r else 'tarjada', 'motivo': r['motivo'] if r else None,
                            'decidida_por': r['por'] if r else None})
    ocorrencias = ocorrencias_do_editor(modelo, registradas.values())
    editor = [{**d, 'rotulo': TIPOS['editor'], 'ocorrencias': ocorrencias.get(d['chave'], 0)} for d in registradas.values() if d['origem'] == 'editor']
    return {'caso': case, 'texto_id': texto_id, 'automaticas': automaticas, 'do_editor': editor, 'total': len(automaticas) + len(editor),
            'tipos_automaticos': ['cpf', 'telefone', 'email', 'endereco'],
            'aviso': 'Saem sozinhos só CPF, telefone, e-mail e endereço com CEP. O que mais identifica alguém, o editor marca aqui.'}
