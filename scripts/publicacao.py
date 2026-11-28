"""A matéria como foi publicada (dossiê de verificação, R-DOS-2).

O Vlado não guardava o texto publicado: sem ele o dossiê não tem o trecho publicado de cada afirmação nem a data que dispara o
prazo de 60 dias do direito de resposta (Lei 13.188, art. 3º). A pessoa informa o texto final, a URL, o veículo, os autores e a data e a
hora em que saiu; o Vlado guarda tudo com o hash do texto (SHA-256, tirado no registro) e liga cada afirmação da versão do texto da Mesa
ao trecho publicado. A afirmação que não aparece no texto publicado sai do dossiê e fica no caso (``fora_da_publicacao``). Uma correção
publicada depois é um registro novo, com data, hora, o que mudou e, se a pessoa informar, o texto corrigido: o histórico nunca se
sobrescreve. A captura da página publicada só vale a pedido do jornalista (``AGENTS.md``) e não é feita aqui. Sem modelo e sem rede.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import difflib
import hashlib
import re

import caderno
import conferencia_redacao as redacao
import evidencias as ev
import lai

PADROES = {'texto_id': None, 'titulo': None, 'veiculo': None, 'autores': [], 'url': None, 'publicado_em': None, 'texto': None,
           'texto_sha256': None, 'versao_mesa': None, 'vinculos': [], 'fora_da_publicacao': [], 'correcoes': []}
CAMPOS_REGISTRO = {'texto_id', 'titulo', 'veiculo', 'autores', 'url', 'publicado_em', 'texto'}
CAMPOS_CORRECAO = {'em', 'o_que_mudou', 'afirmacoes', 'texto', 'versao_mesa'}
SEMELHANCA_PUBLICADA = 0.85  # abaixo disso a frase publicada não é a afirmação da Mesa: o repórter confere à mão
PARES_EM_COMUM = 0.55  # corte barato antes do cálculo caro da semelhança (veja ``ligar_afirmacoes``)
LIMITE_AUTORES = 10
LIMITE_CORRECOES = 100


def _hash_do_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def _sem_cr(texto):
    """O texto colado no Windows traz CRLF: vale como LF (``caderno._texto`` recusa o CR), e o hash é do texto guardado."""
    return texto.replace('\r\n', '\n') if isinstance(texto, str) else texto


def _quando(valor, campo) -> dict:
    """Data, hora e fuso de quem informou, e o mesmo instante em UTC (a hora é obrigatória: o prazo de 60 dias parte dela)."""
    if not isinstance(valor, dict) or set(valor) != {'data', 'hora', 'fuso'}:
        raise ValueError(f'{campo}: informe a data, a hora e o fuso.')
    dia, hora, fuso = lai._data(valor['data'], campo), lai._hora(valor['hora'], campo), lai._fuso(valor['fuso'])
    utc = datetime.combine(dia, hora, tzinfo=fuso).astimezone(timezone.utc)
    return {'data': dia.isoformat(), 'hora': valor['hora'], 'fuso': valor['fuso'], 'utc': utc.isoformat(timespec='seconds')}


def _url(valor) -> str:
    url = caderno._texto(valor, 'Endereço da matéria', 500)
    if not re.fullmatch(r'https?://[^\s]+', url):
        raise ValueError('Endereço da matéria: use um endereço que comece com http:// ou https://.')
    return url


def _paragrafos(texto: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r'[^\n]+', texto)]


def _paragrafo_de(spans, posicao: int):
    return next((n for n, (a, b) in enumerate(spans, 1) if a <= posicao < b), None)


def ligar_afirmacoes(texto: str, afirmacoes: list[dict], identificadores: dict) -> tuple[list[dict], list[dict]]:
    """Cada afirmação da Mesa ligada ao trecho do texto publicado: idêntica (mesma frase, sem contar acento, caixa e espaços) ou alterada
    (parecida, a partir de ``SEMELHANCA_PUBLICADA``, que a pessoa confere); sem par, vai para ``fora_da_publicacao``.

    A ligação das alteradas é **global**: todas as afirmações sem frase idêntica são comparadas com todos os trechos que sobraram de uma vez, e
    os pares valem do mais parecido para o menos, cada afirmação e cada trecho no máximo uma vez. Uma afirmação não toma o trecho que é mais
    parecido com outra (R$ 10 mi em 2019 não leva o trecho de R$ 12 mi em 2020 que a afirmação publicada ocupa); o empate vai para a afirmação
    que vem antes na Mesa."""
    segmentos = redacao.dividir(texto)
    spans = _paragrafos(texto)
    usados, achados = set(), {}
    por_digest = {}
    for n, segmento in enumerate(segmentos):
        por_digest.setdefault(redacao._digest(segmento['texto']), []).append(n)
    for claim in afirmacoes:
        for n in por_digest.get(claim['texto_sha256'], []):
            if n not in usados:
                usados.add(n)
                achados[claim['id']] = (n, 'identica', 1.0)
                break
    restantes = [n for n in range(len(segmentos)) if n not in usados]
    normais = {n: redacao._normal(segmentos[n]['texto']) for n in restantes}  # cada texto é normalizado uma vez, não uma por par
    letras = {n: Counter(normais[n]) for n in restantes}
    pares_de_letras = {n: Counter(zip(normais[n], normais[n][1:])) for n in restantes}
    pares = []
    comparador = difflib.SequenceMatcher(None, autojunk=False)
    for ordem, claim in enumerate(afirmacoes):
        if claim['id'] in achados:
            continue
        base = redacao._normal(claim['texto'])
        comparador.set_seq2(base)  # o que se calcula da afirmação serve a todos os trechos
        letras_base, pares_base = Counter(base), Counter(zip(base, base[1:]))
        for n in restantes:
            # Os limites superiores do ``ratio`` (o tamanho e as letras em comum) descartam quase todos os pares antes do cálculo caro.
            soma = len(base) + len(normais[n])
            if not soma or 2 * min(len(base), len(normais[n])) < SEMELHANCA_PUBLICADA * soma:
                continue
            menor, maior = (letras_base, letras[n]) if len(letras_base) <= len(letras[n]) else (letras[n], letras_base)
            if 2 * sum(min(v, maior.get(k, 0)) for k, v in menor.items()) < SEMELHANCA_PUBLICADA * soma:
                continue
            # Uma razão de 0,85 deixa ao menos ~70% dos pares de letras vizinhas em comum (cada diferença quebra no máximo um par): o corte
            # em 55% só descarta o que não chega lá, com folga.
            menor, maior = (pares_base, pares_de_letras[n]) if len(pares_base) <= len(pares_de_letras[n]) else (pares_de_letras[n], pares_base)
            if 2 * sum(min(v, maior.get(k, 0)) for k, v in menor.items()) < PARES_EM_COMUM * (soma - 2):
                continue
            comparador.set_seq1(normais[n])
            razao = comparador.ratio()
            if razao >= SEMELHANCA_PUBLICADA:
                pares.append((-razao, ordem, n))
    ocupadas = set()
    for menos_razao, ordem, n in sorted(pares):
        claim = afirmacoes[ordem]
        if claim['id'] in achados or n in ocupadas:
            continue
        ocupadas.add(n)
        achados[claim['id']] = (n, 'alterada', round(-menos_razao, 3))
    vinculos, fora = [], []
    for claim in afirmacoes:
        if claim['id'] in achados:
            n, estado, razao = achados[claim['id']]
            segmento = segmentos[n]
            vinculos.append({'afirmacao_id': claim['id'], 'identificador': identificadores[claim['id']], 'estado': estado, 'semelhanca': razao,
                             'trecho': segmento['texto'], 'inicio': segmento['inicio'], 'fim': segmento['fim'],
                             'paragrafo': _paragrafo_de(spans, segmento['inicio'])})
        else:
            fora.append({'afirmacao_id': claim['id'], 'identificador': identificadores[claim['id']], 'texto': claim['texto']})
    vinculos.sort(key=lambda v: v['inicio'])
    return vinculos, fora


def _regras(state):
    """Regras puras, reaplicadas pelo Core na leitura de cada evento do histórico."""
    if not isinstance(state['texto_id'], str) or not re.fullmatch(redacao.ID_TEXTO, state['texto_id']):
        raise ValueError('Texto da matéria inválido.')
    ev.texto(state['titulo'], 'Título da matéria', 300)
    ev.texto(state['veiculo'], 'Veículo', 200)
    if not isinstance(state['autores'], list) or not 1 <= len(state['autores']) <= LIMITE_AUTORES:
        raise ValueError('Autores da matéria inválidos.')
    for autor in state['autores']:
        ev.texto(autor, 'Autor da matéria', 120)
    _url(state['url'])
    caderno._texto(state['texto'], 'Texto publicado', redacao.LIMITE_TEXTO)
    if state['texto_sha256'] != _hash_do_texto(state['texto']):
        raise ValueError('O hash do texto publicado não confere com o texto guardado.')
    publicado = state['publicado_em']
    if not isinstance(publicado, dict) or _quando({k: publicado.get(k) for k in ('data', 'hora', 'fuso')}, 'Publicação') != publicado:
        raise ValueError('Data e hora da publicação inválidas.')
    if type(state['versao_mesa']) is not int or state['versao_mesa'] < 1:
        raise ValueError('Versão do texto da Mesa inválida.')
    if not isinstance(state['vinculos'], list) or not isinstance(state['fora_da_publicacao'], list):
        raise ValueError('Vínculos da publicação inválidos.')
    if not isinstance(state['correcoes'], list) or len(state['correcoes']) > LIMITE_CORRECOES:
        raise ValueError('Correções publicadas inválidas.')
    for correcao in state['correcoes']:
        if not isinstance(correcao, dict) or set(correcao) != {'em', 'o_que_mudou', 'afirmacoes', 'texto_sha256'}:
            raise ValueError('Correção publicada inválida.')
        ev.texto(correcao['o_que_mudou'], 'O que mudou', 1000)


def _afirmacoes_da_versao(root, case, texto_id, versao=None):
    """As afirmações do texto da Mesa e os identificadores estáveis (``AF-<apuração>-<nº>``): as da última versão ou, com ``versao``, as dessa
    versão do texto (a última revisão dela). A correção publicada se liga a elas, não às da Mesa de hoje, que pode ter outro texto."""
    registro = redacao.detalhe(root, case, texto_id)
    ordem = redacao._ordem_do_texto(root, case, texto_id)
    identificadores = redacao._identificadores(case, ordem, registro['historico'])
    if versao is None or versao == registro['estado']['versao']:
        return registro['estado'], identificadores
    do_texto = [e['estado'] for e in registro['historico'] if e['estado']['versao'] == versao]
    if not do_texto:
        raise ValueError(f'O texto da Mesa não tem a versão {versao}.')
    return do_texto[-1], identificadores


def _ja_publicado(root, case, texto_id, exceto=None):
    return any(i['estado']['texto_id'] == texto_id and i['id'] != exceto for i in COLECAO.listar(root, case) if not i['divergente'])


def _normalizar(root, case, data, atual, identificador):
    if atual is None:
        if set(data) != CAMPOS_REGISTRO:
            raise ValueError('Campos inválidos no registro da publicação.')
        texto_id = data['texto_id']
        estado_texto, identificadores = _afirmacoes_da_versao(root, case, texto_id)
        if _ja_publicado(root, case, texto_id, identificador):
            raise ValueError('Este texto já tem a publicação registrada: registre a correção publicada em vez de uma publicação nova.')
        texto = caderno._texto(_sem_cr(data['texto']), 'Texto publicado', redacao.LIMITE_TEXTO)
        autores = data['autores']
        if not isinstance(autores, list) or not 1 <= len(autores) <= LIMITE_AUTORES or len(set(map(str, autores))) != len(autores):
            raise ValueError(f'Autores da matéria: informe de 1 a {LIMITE_AUTORES} nomes, sem repetir.')
        vinculos, fora = ligar_afirmacoes(texto, estado_texto['afirmacoes'], identificadores)
        state = {'texto_id': texto_id, 'titulo': ev.texto(data['titulo'], 'Título da matéria', 300),
                 'veiculo': ev.texto(data['veiculo'], 'Veículo', 200), 'autores': [ev.texto(a, 'Autor da matéria', 120) for a in autores],
                 'url': _url(data['url']), 'publicado_em': _quando(data['publicado_em'], 'Publicação'), 'texto': texto,
                 'texto_sha256': _hash_do_texto(texto), 'versao_mesa': estado_texto['versao'], 'vinculos': vinculos,
                 'fora_da_publicacao': fora, 'correcoes': []}
        _regras(state)
        return state
    from copy import deepcopy
    state = deepcopy({k: atual[k] for k in PADROES})
    if (not {'correcoes'} <= set(data) <= {'correcoes', 'texto', 'versao_mesa'} or not isinstance(data['correcoes'], list) or len(data['correcoes']) != 1
            or 'versao_mesa' in data and 'texto' not in data):
        raise ValueError('Campos inválidos na correção publicada.')
    item = data['correcoes'][0]
    if not isinstance(item, dict) or set(item) - {'em', 'o_que_mudou', 'afirmacoes'} or not {'em', 'o_que_mudou'} <= set(item):
        raise ValueError('Correção publicada: informe quando saiu e o que mudou.')
    afetadas = item.get('afirmacoes', [])
    conhecidas = {v['identificador'] for v in state['vinculos']}
    if (not isinstance(afetadas, list) or len(afetadas) > 100 or len(set(map(str, afetadas))) != len(afetadas)
            or not set(afetadas) <= conhecidas):
        raise ValueError('Correção publicada: as afirmações atingidas são as da publicação (use o identificador AF-…).')
    texto_novo = None
    if 'texto' in data:
        texto_novo = caderno._texto(_sem_cr(data['texto']), 'Texto corrigido', redacao.LIMITE_TEXTO)
        if texto_novo == state['texto']:
            raise ValueError('O texto corrigido é igual ao publicado.')
    state['correcoes'].append({'em': _quando(item['em'], 'Correção'), 'o_que_mudou': ev.texto(item['o_que_mudou'], 'O que mudou', 1000),
                               'afirmacoes': sorted(afetadas), 'texto_sha256': _hash_do_texto(texto_novo) if texto_novo else None})
    if texto_novo:
        # Religa contra a versão da Mesa que foi publicada (``versao_mesa``), não contra a de hoje; só a pessoa muda a versão, dizendo qual.
        versao = data.get('versao_mesa', state['versao_mesa'])
        if type(versao) is not int or versao < 1:
            raise ValueError('Versão do texto da Mesa inválida.')
        estado_texto, identificadores = _afirmacoes_da_versao(root, case, state['texto_id'], versao)
        state['texto'], state['texto_sha256'], state['versao_mesa'] = texto_novo, _hash_do_texto(texto_novo), versao
        state['vinculos'], state['fora_da_publicacao'] = ligar_afirmacoes(texto_novo, list(estado_texto['afirmacoes']), identificadores)
    _regras(state)
    return state


COLECAO = ev.Colecao('publicacoes', 'U', PADROES, _normalizar, _regras, 'publicações')


def _visao(root, case, record, *, completo=True):
    state, history = record['estado'], record['historico']
    correcoes, anterior = [], 0
    for event in history:
        total = len(event['estado']['correcoes'])
        if total > anterior:
            correcoes.append({**event['estado']['correcoes'][-1], 'registrada_por': event['autor'], 'registrada_em_utc': event['em_utc']})
        anterior = total
    atual = redacao.detalhe(root, case, state['texto_id'])['estado']
    primeiro = history[0]
    corpo = {'caso': case, 'id': record['id'], 'sha256': record['sha256'], 'texto_id': state['texto_id'], 'titulo': state['titulo'],
             'veiculo': state['veiculo'], 'autores': state['autores'], 'url': state['url'], 'publicado_em': state['publicado_em'],
             'texto_sha256': state['texto_sha256'], 'versao_mesa': state['versao_mesa'], 'correcoes': correcoes,
             'afirmacoes_ligadas': len(state['vinculos']), 'afirmacoes_fora_da_publicacao': len(state['fora_da_publicacao']),
             'alteradas': sum(1 for v in state['vinculos'] if v['estado'] == 'alterada'),
             'registrada_por': primeiro['autor'], 'registrada_em_utc': primeiro['em_utc'],
             'texto_da_mesa': {'versao_atual': atual['versao'], 'mudou_desde_o_registro': atual['versao'] != state['versao_mesa']},
             'aviso': 'O Vlado guarda o texto que a pessoa informou, com o hash tirado no registro: não confere o texto com a página no ar. '
                      'A captura da página publicada só se faz a pedido do jornalista.'}
    if completo:
        corpo.update(texto=state['texto'], vinculos=state['vinculos'], fora_da_publicacao=state['fora_da_publicacao'])
    return corpo


def detalhe(root, case, identificador):
    return _visao(root, case, COLECAO.detalhe(root, case, identificador))


def listar(root, case):
    rows, broken = [], []
    for item in COLECAO.listar(root, case):
        if item['divergente']:
            broken.append({'id': item['id'], 'erro': item['erro']})
        else:
            rows.append(_visao(root, case, item, completo=False))
    rows.sort(key=lambda r: r['publicado_em']['utc'], reverse=True)
    return {'caso': case, 'publicacoes': rows, 'total': len(rows), 'divergentes': broken}


def _campos(data, extra):
    if not isinstance(data, dict) or set(data) - {'caso', 'requisicao_id', 'autor', 'observacao'} - extra:
        raise ValueError('Campos inválidos no registro da publicação.')


def registrar(root, data, conta=None):
    """``{caso, requisicao_id, autor, texto_id, titulo, veiculo, autores, url, publicado_em: {data, hora, fuso}, texto}``."""
    _campos(data, CAMPOS_REGISTRO)
    return COLECAO.salvar(root, data, 'criar', conta)


def corrigir(root, data, conta=None):
    """``{…, id, anterior_sha256, em: {data, hora, fuso}, o_que_mudou, afirmacoes?, texto?, versao_mesa?}``: uma correção publicada depois. Com
    ``texto``, as afirmações se religam à versão da Mesa que foi publicada; ``versao_mesa`` (só com ``texto``) diz que o texto corrigido é de
    outra versão da Mesa, e fica registrada."""
    _campos(data, {'id', 'anterior_sha256', *CAMPOS_CORRECAO})
    corpo = {k: v for k, v in data.items() if k not in CAMPOS_CORRECAO}
    corpo['correcoes'] = [{k: data[k] for k in ('em', 'o_que_mudou', 'afirmacoes') if k in data}]
    for campo in ('texto', 'versao_mesa'):
        if campo in data:
            corpo[campo] = data[campo]
    return COLECAO.salvar(root, corpo, 'atualizar', conta)
