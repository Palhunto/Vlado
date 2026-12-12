"""Sugestões da IA para os quadros (Onda 4, P45; contrato em ``.maestro/equipe/CONTRATO_QUADROS_ONDA4.md``, seções 1 e 2).

A síntese pode trazer ``candidatos``: pessoa, organização, ligação, acontecimento datado e hipótese, cada um preso a
evidências publicadas de um achado da rodada. ``conferir`` valida cada candidato contra a revisão publicada (sem
modelo): o que não tem referência válida é recusado sozinho e fica registrado, o resto vira sugestão. Os candidatos
de uma rodada ficam em ``saidas/achados/candidatos/<revisao>.json``, imutável e preso ao hash da revisão; a leitura
confere tudo de novo, também nos arquivos do agente de chat.

As decisões das pessoas (confirmar, corrigir, descartar, restaurar) são eventos em ``casos/<caso>/quadros/sugestoes``
(``evidencias.Colecao``), uma decisão por registro. Confirmar põe o item no quadro com o vínculo preenchido pela P47;
a sugestão nunca aparece como conferida, e a hipótese confirmada nasce "em aberto". Sem modelo e sem rede.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from functools import lru_cache
import hashlib
import json
import os
import re
import uuid
import unicodedata

from comum import RodadaAusente, criar_abaixo, dentro, escrever_json, ler_json
from indice_sqlite import caminho_rodada
from registros_achados import base as base_achados, rodada_ausente
import caderno
import comparador
import evidencias as ev
import hipoteses
import instrucoes_mesa
import linha_tempo
import lixeira
import mapa_relacoes as mapa
import vinculo_ia

ESQUEMA = 1
TIPOS = ('pessoa', 'organizacao', 'ligacao', 'acontecimento', 'hipotese')
QUADRO_DO_TIPO = {'pessoa': 'mapa', 'organizacao': 'mapa', 'ligacao': 'mapa', 'acontecimento': 'linha_tempo',
                  'hipotese': 'hipoteses'}
QUADROS = ('mapa', 'linha_tempo', 'hipoteses')
MAXIMO = 40
MAXIMO_EVIDENCIAS = 5
CHAVE = re.compile(r'C[1-9][0-9]{0,2}')
ID = r'S[a-f0-9]{32}'
CAMPOS_CANDIDATO = {'chave', 'tipo', 'achado_id', 'evidencias', 'campos'}
CAMPOS = {'pessoa': ({'nome'}, {'variantes'}), 'organizacao': ({'nome'}, {'variantes'}),
          'ligacao': ({'de', 'para', 'tipo'}, {'descricao'}), 'acontecimento': ({'descricao', 'datas'}, set()),
          'hipotese': ({'enunciado'}, set())}
CAMPOS_DATA = {'tipo', 'valor', 'aproximada', 'fonte', 'observacao'}
ACOES = ('confirmar', 'corrigir', 'descartar', 'restaurar')
PASTA = 'candidatos'
# P81 (a): from MESA.md 1.5.0 on the synthesis is asked for the candidates, or for why there is none; and no candidate out of
# form refuses the synthesis. Older rounds keep the rules they froze.
PEDIDOS_DESDE = (1, 5, 0)
MOTIVO_MINIMO, MOTIVO_MAXIMO = 20, 500
SEM_MOTIVO = 'motivo não informado'
MOTIVO_OMITIDO = 'motivo omitido: trazia CPF ou CNPJ'
# CPF (000.000.000-00) or CNPJ (00.000.000/0000-00), with or without punctuation, anywhere in the candidate's text.
_SEP = r'[\s.\-\u2010-\u2015/]{0,3}'  # spaces, dots, hyphens and dashes, slash, between the groups (R3)
DOCUMENTO_PESSOAL = re.compile(rf'(?<!\d)(\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{2}}'
                               rf'|\d{{2}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{4}}{_SEP}\d{{2}})(?![\d])')


class Recusa(ValueError):
    """One candidate refused: ``codigo`` is stored with it (never shown as a suggestion)."""

    def __init__(self, codigo, mensagem):
        self.codigo = codigo
        super().__init__(mensagem)


# --- candidates ----------------------------------------------------------------------------------------------------

def aplica(instrucoes):
    """The synthesis takes ``candidatos`` only in rounds frozen in the mesa mode with MESA.md 1.3.0 or later."""
    if (instrucoes or {}).get('modo') != 'mesa':
        return False
    try:
        versao = tuple(int(x) for x in str(instrucoes.get('versao') or '').split('.'))
    except ValueError:
        return False
    return len(versao) == 3 and versao >= (1, 3, 0)


def estrutura(lista):
    """Shape of the whole list (a malformed list refuses the synthesis, so the model fixes it)."""
    if not isinstance(lista, list) or len(lista) > MAXIMO:
        raise ValueError(f'Candidatos para os quadros: envie uma lista de até {MAXIMO} candidatos.')
    chaves = [item.get('chave') if isinstance(item, dict) else None for item in lista]
    if not all(isinstance(c, str) and CHAVE.fullmatch(c) for c in chaves) or len(set(chaves)) != len(chaves):
        raise ValueError('Candidatos para os quadros: cada candidato precisa de uma chave única, de C1 a C999.')
    return lista


def pedidos(instrucoes):
    """Whether this round asks for the candidates (P81 (a))."""
    return instrucoes_mesa.desde(instrucoes, PEDIDOS_DESDE)


def lista_pedida(payload):
    """The list of a 1.5.0 synthesis: what is not a list is not a delivery; everything inside it is judged one by one."""
    lista = payload.get('candidatos')
    if lista is None:
        return []
    if not isinstance(lista, list):
        raise ValueError(f'Candidatos para os quadros: envie uma lista de até {MAXIMO} candidatos.')
    return lista


def _motivo_limpo(valor):
    """The reason as plain text: no control or invisible formatting character, single spaces, up to the maximum."""
    if not isinstance(valor, str):
        return ''
    visivel = ''.join(' ' if c.isspace() else c for c in valor if c.isspace() or unicodedata.category(c)[0] != 'C')
    return ' '.join(visivel.split())[:MOTIVO_MAXIMO].rstrip()


def motivo_da_falta(payload, lista):
    """Why there is no candidate, as the model wrote it, when the list is empty; None when it is not."""
    if lista:
        return None
    motivo = _motivo_limpo(payload.get('sem_candidatos'))
    if len(motivo) < MOTIVO_MINIMO:
        return SEM_MOTIVO
    return MOTIVO_OMITIDO if DOCUMENTO_PESSOAL.search(motivo) else motivo


# --- what the passage says (P81 (a)) ---------------------------------------------------------------------------------

_MESES = {nome: n for n, nomes in enumerate((
    'janeiro jan january', 'fevereiro fev february feb', 'marco mar march', 'abril abr april apr', 'maio mai may',
    'junho jun june', 'julho jul july', 'agosto ago august aug', 'setembro set september sept sep', 'outubro out october oct',
    'novembro nov november', 'dezembro dez december dec'), 1) for nome in nomes.split()}
_UNIDADES = ('', 'um', 'dois', 'tres', 'quatro', 'cinco', 'seis', 'sete', 'oito', 'nove', 'dez', 'onze', 'doze', 'treze', 'quatorze',
             'quinze', 'dezesseis', 'dezessete', 'dezoito', 'dezenove')
_DEZENAS = {2: 'vinte', 3: 'trinta', 4: 'quarenta', 5: 'cinquenta', 6: 'sessenta', 7: 'setenta', 8: 'oitenta', 9: 'noventa'}


def _por_extenso(n):
    """1 to 99, as written in Portuguese without accents."""
    if n < 20:
        return _UNIDADES[n]
    return _DEZENAS[n // 10] + (f' e {_UNIDADES[n % 10]}' if n % 10 else '')


_DIAS = {**{str(n): n for n in range(1, 32)}, **{f'0{n}': n for n in range(1, 10)}, **{_por_extenso(n): n for n in range(1, 32)},
         'primeiro': 1, 'catorze': 14}
_ANOS = {'dois mil': 2000, **{f'dois mil e {_por_extenso(n)}': 2000 + n for n in range(1, 100)},
         'mil e novecentos': 1900, 'mil novecentos': 1900, **{f'mil novecentos e {_por_extenso(n)}': 1900 + n for n in range(1, 100)}}


def _alternativas(nomes):
    return '|'.join(sorted(map(re.escape, nomes), key=len, reverse=True))


_M, _A = _alternativas(_MESES), r'(?:19|20)\d\d|' + _alternativas(_ANOS)
_D = _alternativas(_DIAS)
_DE = r'(?:\s*(?:/|-|\.|,)\s*|\s+(?:de\s+|do\s+ano\s+de\s+|of\s+)?)'  # between the parts of a date with the month written
_ATE = r'\s*(?:\ba\b|\bate\b|\be\b|-)\s*'  # between the two ends of a period
# A period of days of one month only after "de", "entre" or "dias": a number before them is not a day ("Cláusula 5, 10 de março",
# "item 7 e 12 de maio" are the 10th and the 12th, and nothing else).
_PERIODO = r'\b(?:de|entre|dias)\s+'
_INTEIRO = r'(?!\s+e\s+(?:um|dois|tres|quatro|cinco|seis|sete|oito|nove)\b)'  # "trinta e um" is one day, not two
_FIM = r'(?![\w])'
_DATA_COM_MES = re.compile(rf'\b({_D})(?:o|a|st|nd|rd|th)?\b(?:\s+dias?)?(?:\s+do\s+mes)?{_DE}({_M})\b{_DE}({_A}){_FIM}')
_DATA_INGLESA = re.compile(rf'\b({_M})\.?\s+({_D})(?:st|nd|rd|th)?,?\s+({_A}){_FIM}')
_MES_E_ANO = re.compile(rf'\b({_M})\b{_DE}({_A}){_FIM}')
_NUMERICA = re.compile(r'(?<![\d/.\-])(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})(?![\d/]|[.\-]\d)')
_NUMERICA_CURTA = re.compile(r'(?<![\d/.\-])(\d{1,2})([/\-])(\d{1,2})\2(\d{2})(?![\d/]|[.\-]\d)')
_ANO_PRIMEIRO = re.compile(r'(?<![\d/.\-])((?:19|20)\d\d)([/.\-])(\d{1,2})\2(\d{1,2})(?![\d/]|[.\-]\d)')
_DIAS_DO_MES = re.compile(rf'{_PERIODO}({_D}){_INTEIRO}o?{_ATE}({_D})o?{_DE}({_M})\b{_DE}({_A}){_FIM}')
_DIA_E_MES = re.compile(rf'\b({_D})o?{_DE}({_M}){_ATE}({_D})o?{_DE}({_M})\b{_DE}({_A}){_FIM}')
_MESES_DO_ANO = re.compile(rf'\b({_M})\.?(?:{_ATE}|\s*/\s*)({_M})\b{_DE}({_A}){_FIM}')
_ANO_SOLTO = re.compile(r'(?<![\w/.,\-$])(?<!\$ )((?:19|20)\d\d)(?:\s*[/\-]\s*((?:19|20)\d\d))?(?!\w|[.,/\-]\d)')


def _sem_acento(texto):
    """Small letters, no accents, single spaces, and the word the line cut put together again."""
    plano = unicodedata.normalize('NFKD', re.sub(r'(?<=\w)-[ \t]*\r?\n[ \t]*(?=\w)', '', texto).casefold())
    return ' '.join(''.join(c for c in plano if not unicodedata.combining(c)).split())


def datas_do_trecho(trecho):
    """The dates written in a passage, as AAAA, AAAA-MM or AAAA-MM-DD: those of ``comparador.marcas`` (an ambiguous 01/02/2025 is
    day/month, as everywhere) and the forms it does not read: 3/3/25, 03 MAR 2025, mar/2025, the date in words, the ends of a
    period, and the year alone. Deterministic; a date that does not exist is not one."""
    achadas = {m['normalizado'] for m in comparador.marcas(trecho) if m['tipo'] == 'data'}
    texto = _sem_acento(trecho)

    def ano(valor):
        return _ANOS.get(valor) or int(valor)

    lidas = bytearray(len(texto))  # where a date was read: its year is not also a year alone (a map, not a list: linear time)

    def junta(achado, a, m=None, d=None):
        lidas[achado.start():achado.end()] = bytes([1]) * (achado.end() - achado.start())
        try:
            date(a, 1 if m is None else m, 1 if d is None else d)  # a day or month 0 does not exist
        except ValueError:
            return
        achadas.add(f'{a:04d}' + ('' if m is None else f'-{m:02d}') + ('' if d is None else f'-{d:02d}'))
    for m in _DATA_COM_MES.finditer(texto):
        junta(m, ano(m[3]), _MESES[m[2]], _DIAS[m[1]])
    for m in _DATA_INGLESA.finditer(texto):
        junta(m, ano(m[3]), _MESES[m[1]], _DIAS[m[2]])
    for m in _MES_E_ANO.finditer(texto):
        junta(m, ano(m[2]), _MESES[m[1]])
    for m in _NUMERICA.finditer(texto):
        junta(m, int(m[4]), int(m[3]), int(m[1]))
    for m in _NUMERICA_CURTA.finditer(texto):  # 00 to 49 is of this century
        junta(m, (2000 if int(m[4]) < 50 else 1900) + int(m[4]), int(m[3]), int(m[1]))
    for m in _ANO_PRIMEIRO.finditer(texto):
        junta(m, int(m[1]), int(m[3]), int(m[4]))
    for m in _DIAS_DO_MES.finditer(texto):  # de 3 a 10 de março de 2025
        junta(m, ano(m[4]), _MESES[m[3]], _DIAS[m[1]])
    for m in _DIA_E_MES.finditer(texto):  # de 3 de março a 10 de abril de 2025
        junta(m, ano(m[5]), _MESES[m[2]], _DIAS[m[1]])
    for m in _MESES_DO_ANO.finditer(texto):  # de março a junho de 2025
        junta(m, ano(m[3]), _MESES[m[1]])
    for m in _ANO_SOLTO.finditer(texto):  # not the one of an act's number (041/2025) nor of a sum
        if lidas.find(1, m.start(), m.end()) != -1:
            continue
        for valor in m.groups():
            if valor:
                junta(m, int(valor))
    return achadas


def _palavras(texto):
    return f" {' '.join(re.findall(r'[^\W_]+', _sem_acento(texto)))} "


def _no_trecho(nome, trechos, palavras=_palavras):
    alvo = _palavras(nome)
    return len(alvo.strip()) >= 2 and any(alvo in palavras(t) for t in trechos)


def _data_no_trecho(data, trecho, datas=datas_do_trecho):
    """The date in the passage at the precision its value has (a year alone is 'AAAA'); ``aproximada`` does not widen it (B1)."""
    return any(a == data['valor'] or a.startswith(data['valor'] + '-') for a in datas(trecho))


def _de_texto(evidencia):
    """The passage of an evidence read as text; '' for one read in the image, whose ``trecho`` the model wrote and the
    publication does not hold against the image (B2)."""
    trecho = evidencia.get('trecho') if evidencia.get('modo') != 'visual' else ''
    return trecho.strip() if isinstance(trecho, str) else ''


def _fora_do_trecho(cand, textos, exemplos, palavras=_palavras, datas=datas_do_trecho):
    """(code, reason) when what the candidate says is not in the text passages it cites, else None. What no rule can check (the
    kind of relation and the sense of a hypothesis) goes on as the model gave it."""
    citados = [textos.get(e, '') for e in cand['evidencias']]
    if not any(citados):
        return 'sem_trecho_de_texto', 'O candidato precisa de pelo menos uma evidência com trecho de texto; a leitura de imagem não conta.'
    campos = cand['campos']
    if cand['tipo'] in ('pessoa', 'organizacao'):
        if not _no_trecho(campos['nome'], [c for c in citados if c], palavras):
            return 'nome_fora_do_trecho', 'O nome não está no trecho de texto de nenhuma evidência citada.'
    elif cand['tipo'] == 'acontecimento':
        for data in campos['datas']:
            trecho = citados[data['fonte']]
            if not trecho or not _data_no_trecho(data, trecho, datas):
                return 'data_fora_do_trecho', f'A data {data["valor"]} não está no trecho de texto da evidência que fonte aponta.'
    elif cand['tipo'] == 'hipotese' and _palavras(campos['enunciado']) in exemplos:
        return 'copia_do_exemplo', 'O enunciado é o do exemplo do pedido.'
    return None


def enunciados_do_exemplo(instrucoes):
    """The hypotheses of the filled example this round's model was shown (nothing else tells a copied one)."""
    for linha in ((instrucoes or {}).get('blocos') or {}).get('formato:sintese', '').splitlines():
        if linha.strip().startswith('[{"chave"'):
            try:
                return frozenset(_palavras(c['campos']['enunciado']) for c in json.loads(linha) if c['tipo'] == 'hipotese')
            except (ValueError, KeyError, TypeError):
                return frozenset()
    return frozenset()


def _conferir_trechos(aceitos, data, exemplos):
    """What passes the passage, with the variants it has; the rest refused, and the link that lost an end with it or whose ends
    are not in the passages it cites. Each passage is read once (R3)."""
    textos = {e['id']: _de_texto(e) for e in data['evidencias']}
    palavras, datas = lru_cache(maxsize=None)(_palavras), lru_cache(maxsize=None)(datas_do_trecho)
    fica, recusados = {}, []
    for cand in aceitos:
        motivo = _fora_do_trecho(cand, textos, exemplos, palavras, datas)
        if motivo:
            recusados.append({'chave': cand['chave'], 'codigo': motivo[0], 'motivo': motivo[1]})
            continue
        citados = [textos[e] for e in cand['evidencias'] if textos.get(e)]
        if cand['tipo'] in ('pessoa', 'organizacao'):
            variantes = [v for v in cand['campos']['variantes'] if _no_trecho(v, citados, palavras)]
            if len(variantes) < len(cand['campos']['variantes']):
                recusados.append({'chave': cand['chave'], 'codigo': 'variante_fora_do_trecho',
                                  'motivo': 'O candidato ficou, sem a variante que não está no trecho.'})
            cand = {**cand, 'campos': {**cand['campos'], 'variantes': variantes}}
        fica[cand['chave']] = cand
    for cand in [c for c in fica.values() if c['tipo'] == 'ligacao']:
        if not {cand['campos']['de'], cand['campos']['para']} <= fica.keys():
            del fica[cand['chave']]
            recusados.append({'chave': cand['chave'], 'codigo': 'ponta_invalida',
                              'motivo': 'As pontas da ligação são duas pessoas ou organizações aceitas desta lista.'})
            continue
        citados = [textos[e] for e in cand['evidencias'] if textos.get(e)]
        pontas = [fica[cand['campos'][lado]]['campos'] for lado in ('de', 'para')]
        if not all(any(_no_trecho(n, citados, palavras) for n in (p['nome'], *p['variantes'])) for p in pontas):
            del fica[cand['chave']]
            recusados.append({'chave': cand['chave'], 'codigo': 'ponta_fora_do_trecho',
                              'motivo': 'As duas pontas da ligação precisam estar no trecho de texto das evidências que ela cita.'})
    return list(fica.values()), recusados


def conferir_pedidos(lista, data, exemplos=frozenset()):
    """``conferir`` for a 1.5.0 synthesis: the key out of form or repeated, and what passes the maximum, are refused alone too;
    and so is the candidate whose name or date is not in the passage it cites."""
    bons, recusados, vistas = [], [], set()
    for numero, item in enumerate(lista):
        chave = item.get('chave') if isinstance(item, dict) else None
        valida = isinstance(chave, str) and bool(CHAVE.fullmatch(chave))
        if numero >= MAXIMO:
            recusa = ('excede_o_teto', f'Passa dos {MAXIMO} primeiros candidatos.')
        elif not isinstance(item, dict):
            recusa = ('campos_invalidos', 'Candidato malformado.')
        elif not valida:
            recusa = ('chave_invalida', 'O candidato precisa de uma chave de C1 a C999.')
        elif chave in vistas:
            recusa = ('chave_repetida', 'A chave já foi usada por outro candidato da lista.')
        else:
            vistas.add(chave)
            bons.append(item)
            continue
        recusados.append({'chave': chave if valida else None, 'codigo': recusa[0], 'motivo': recusa[1]})
    aceitos, outros = conferir(bons, data)
    aceitos, fora = _conferir_trechos(aceitos, data, exemplos)
    return aceitos, recusados + outros + fora


def contagem(record):
    """What the event and the receipt say of the candidates: how many were kept, and how many refused for each reason."""
    motivos = [r['codigo'] for r in record['recusados']]
    return {'aceitos': len(record['candidatos']), 'recusados': {m: motivos.count(m) for m in dict.fromkeys(motivos)},
            **({'sem_candidatos': record['sem_candidatos']} if record.get('sem_candidatos') else {})}


def _texto(value, field, maximum, *, vazio=False):
    try:
        return ev.texto(value, field, maximum, vazio=vazio)
    except ValueError as exc:
        raise Recusa('campo_invalido', str(exc)) from exc


def _um(item, data, aceitos):
    if set(item) != CAMPOS_CANDIDATO:
        raise Recusa('campos_invalidos', 'O candidato tem campos a mais ou a menos.')
    kind = item['tipo']
    if kind not in TIPOS:
        raise Recusa('tipo_invalido', 'Tipo de candidato inválido.')
    claim = next((c for c in data['achados'] if c['id'] == item['achado_id']), None)
    if claim is None:
        raise Recusa('achado_inexistente', 'O achado do candidato não está publicado nesta rodada.')
    eids = item['evidencias']
    if (not isinstance(eids, list) or not 1 <= len(eids) <= MAXIMO_EVIDENCIAS or len(set(eids)) != len(eids)
            or not all(isinstance(e, str) for e in eids)):
        raise Recusa('evidencias_invalidas', f'Indique de 1 a {MAXIMO_EVIDENCIAS} evidências diferentes do achado.')
    roles = {}
    for eid in eids:
        links = [v for v in data['vinculos'] if v['achado_id'] == claim['id'] and v['evidencia_id'] == eid]
        if not links:
            raise Recusa('evidencia_fora_do_achado', f'{eid} não é evidência publicada de {claim["id"]}.')
        roles[eid] = max(links, key=lambda v: v['versao'])['papel']
    fields = item['campos']
    required, optional = CAMPOS[kind]
    if not isinstance(fields, dict) or not required <= set(fields) <= required | optional:
        raise Recusa('campos_invalidos', 'Campos do candidato inválidos para o tipo.')
    if kind in ('ligacao', 'acontecimento') and 'suporte' not in roles.values():
        raise Recusa('sem_suporte', 'Ligação e acontecimento precisam de uma evidência de suporte.')
    if kind in ('pessoa', 'organizacao'):
        variants = fields.get('variantes', [])
        if not isinstance(variants, list) or len(variants) > 20:
            raise Recusa('campo_invalido', 'Registre até 20 variantes de nome.')
        campos = {'nome': _texto(fields['nome'], 'Nome', 300),
                  'variantes': list(dict.fromkeys(_texto(v, 'Variante de nome', 300) for v in variants))}
    elif kind == 'ligacao':
        ends = (fields['de'], fields['para'])
        if (not all(isinstance(e, str) and aceitos.get(e) in ('pessoa', 'organizacao') for e in ends)
                or ends[0] == ends[1]):
            raise Recusa('ponta_invalida', 'As pontas da ligação são duas pessoas ou organizações aceitas desta lista.')
        campos = {'de': ends[0], 'para': ends[1], 'tipo': _texto(fields['tipo'], 'Tipo de relação', 120),
                  'descricao': _texto(fields.get('descricao', ''), 'Descrição', 2000, vazio=True)}
    elif kind == 'acontecimento':
        dates = fields['datas']
        if not isinstance(dates, list) or not 1 <= len(dates) <= 10:
            raise Recusa('datas_invalidas', 'Informe de 1 a 10 datas.')
        clean = []
        for value in dates:
            if not isinstance(value, dict) or not {'tipo', 'valor'} <= set(value) <= CAMPOS_DATA:
                raise Recusa('datas_invalidas', 'Data do acontecimento inválida.')
            source = value.get('fonte', 0)
            if (value['tipo'] not in linha_tempo.TIPOS_DATA or type(source) is not int or not 0 <= source < len(eids)
                    or type(value.get('aproximada', False)) is not bool):
                raise Recusa('datas_invalidas', 'Data do acontecimento inválida.')
            try:
                linha_tempo.data_parcial(value['valor'])
            except ValueError as exc:
                raise Recusa('datas_invalidas', str(exc)) from exc
            role = roles[eids[source]]
            if role == 'contradicao' or role == 'contexto' and value['tipo'] != 'declarada_por_fonte':
                raise Recusa('datas_invalidas', 'A fonte da data precisa ser evidência de suporte (ou de contexto, '
                                                'para data declarada por fonte).')
            clean.append({'tipo': value['tipo'], 'valor': value['valor'], 'aproximada': value.get('aproximada', False),
                          'fonte': source,
                          'observacao': _texto(value.get('observacao', ''), 'Observação da data', 500, vazio=True)})
        campos = {'descricao': _texto(fields['descricao'], 'Acontecimento', 1000), 'datas': clean}
    else:
        campos = {'enunciado': _texto(fields['enunciado'], 'Hipótese', 1000)}
    if any(DOCUMENTO_PESSOAL.search(text) for text in _textos(campos)):
        raise Recusa('dado_pessoal', 'O candidato traz CPF ou CNPJ no texto; identificadores ficam para a pessoa digitar.')
    return {'chave': item['chave'], 'tipo': kind, 'achado_id': claim['id'], 'evidencias': list(eids), 'campos': campos}


def _textos(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _textos(item)
    elif isinstance(value, list):
        for item in value:
            yield from _textos(item)


def conferir(lista, data):
    """``(aceitos, recusados)`` of a structurally valid list against the published revision ``data``."""
    accepted, refused, kinds = [], [], {}
    # Entities first: a link is accepted only with both ends accepted.
    ordered = sorted(enumerate(lista), key=lambda pair: pair[1].get('tipo') == 'ligacao')
    results = {}
    for index, item in ordered:
        try:
            ok = _um(item, data, kinds)
            kinds[ok['chave']] = ok['tipo']
            results[index] = ('ok', ok)
        except Recusa as exc:
            results[index] = ('no', {'chave': item.get('chave'), 'codigo': exc.codigo, 'motivo': str(exc)})
        except (KeyError, TypeError, AttributeError):
            results[index] = ('no', {'chave': item.get('chave'), 'codigo': 'campos_invalidos',
                                     'motivo': 'Candidato malformado.'})
    for index in range(len(lista)):
        status, value = results[index]
        (accepted if status == 'ok' else refused).append(value)
    return accepted, refused


def caminho(run, revisao):
    return dentro(base_achados(run), f'{PASTA}/{revisao}.json')


def hash_previsto(data):
    """The ``registros_sha256`` ``registros_achados.publicar`` will give ``data`` (same round trip, same writer)."""
    canonical = json.loads(json.dumps(data, ensure_ascii=False))
    return hashlib.sha256((json.dumps(canonical, ensure_ascii=False, indent=2) + '\n').encode('utf-8')).hexdigest()


def gravar(run, data, lista, versao_mesa, *, pasta=PASTA, chave='candidatos', conferir_lista=None, extra=None):
    """Writes the round's candidates BEFORE the revision is published (N2 of the Coruja), bound to the hash the
    publication will have. While the revision is not published, a file left by a failed attempt is replaced;
    once it is, the file is immutable (the same content is accepted). Readers ignore a file whose hash is not the
    published one."""
    accepted, refused = (conferir_lista or conferir)(lista, data)
    record = {'esquema': ESQUEMA, 'caso_id': data['caso_id'], 'rodada': data['rodada'], 'revisao': data['revisao'],
              'registros_sha256': hash_previsto(data), 'versao_mesa': versao_mesa, chave: accepted, 'recusados': refused,
              **(extra or {})}
    path = dentro(base_achados(run), f'{pasta}/{data["revisao"]}.json')
    published = dentro(base_achados(run), f'revisoes/{data["revisao"]}').exists()
    if path.exists() and published:
        if ler_json(path) != record:
            raise ValueError('Candidatos para os quadros já gravados com outro conteúdo; sobrescrita recusada.')
        return record
    # The folders only below a round that exists (A3 of the Tranca): this runs in the tool's thread ('guardar'), and a
    # round deleted for good meanwhile is not created again with the candidates' excerpts inside.
    criar_abaixo(run, path.parent)
    staged = path.with_name(f'.{path.stem}.{uuid.uuid4().hex}.tmp')
    try:
        escrever_json(staged, record, exclusivo=True, raiz=run)
        os.replace(staged, path)
    except FileNotFoundError as exc:
        if isinstance(exc, RodadaAusente) or os.path.isdir(run):
            raise
        raise rodada_ausente(run) from exc
    finally:
        if staged.exists():
            staged.unlink()
    return record


# --- decisions -----------------------------------------------------------------------------------------------------

CAMPOS_DECISAO = {'sugestao_id': None, 'acao': None, 'quadro': None, 'item_id': None, 'alterados': []}
ID_ITEM = re.compile(r'[HTPL][a-f0-9]{32}')


def _regras_decisao(state):
    if (not isinstance(state['sugestao_id'], str) or not re.fullmatch(ID, state['sugestao_id'])
            or state['acao'] not in ACOES or state['quadro'] not in QUADROS
            or (state['item_id'] is None) != (state['acao'] not in ('confirmar', 'corrigir'))
            or state['item_id'] is not None and not (isinstance(state['item_id'], str) and ID_ITEM.fullmatch(state['item_id']))
            or not isinstance(state['alterados'], list) or len(state['alterados']) > 20
            or not all(isinstance(a, str) and 0 < len(a) <= 40 for a in state['alterados'])
            or state['alterados'] and state['acao'] != 'corrigir'):
        raise ValueError('Decisão de sugestão inválida.')


def _normalizar_decisao(_root, _case, data, atual, _identificador):
    if atual is not None:
        raise ValueError('Decisão de sugestão inválida.')  # a decision is never edited: the next one is a new record
    state = ev.mesclar(data, None, CAMPOS_DECISAO)
    _regras_decisao(state)
    return state


DECISOES = ev.Colecao('sugestoes', 'K', CAMPOS_DECISAO, _normalizar_decisao, _regras_decisao, 'sugestões')


def _sugestao_do_registro(root, case, identifier):
    """The suggestion a diverging decision record is about, read from any of its event files (no trust beyond
    the id), or None when nothing in it can be read."""
    folder = dentro(DECISOES.pasta(root, case), identifier)
    for path in sorted(folder.glob('*.json')) if folder.is_dir() else []:
        try:
            sid = ler_json(dentro(folder, path.name)).get('estado', {}).get('sugestao_id')
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(sid, str) and re.fullmatch(ID, sid):
            return sid
    return None


def _decisoes(root, case):
    """``({sugestao_id: [decision, ...]}, {sugestao_id with a diverging decision})``, in the order they were made.

    A diverging record blocks only its own suggestion (R1 of the Coruja on ef88880); a record so damaged that no
    suggestion can be read from it still stops everything, because it could hide a confirmation."""
    grouped, broken = {}, set()
    for record in DECISOES.listar(root, case):
        if record['divergente']:
            sid = _sugestao_do_registro(root, case, record['id'])
            if sid is None:
                raise ValueError('Histórico do registro divergente nas decisões sobre sugestões (registro ilegível); '
                                 'nenhuma decisão foi aplicada.')
            broken.add(sid)
            continue
        first = record['historico'][0]
        grouped.setdefault(record['estado']['sugestao_id'], []).append(
            {**record['estado'], 'id': record['id'], 'por': first['autor'], 'conta_id': first.get('conta_id'),
             'em_utc': first['em_utc']})
    for items in grouped.values():
        items.sort(key=lambda d: (d['em_utc'], d['id']))
    return grouped, broken


@lixeira.leitura_da_exportacao
def itens_da_conta(root, conta, casos):
    """The decisions the account made on the AI's suggestions, for its own data export (E4b-2b of Contas; the
    Maestro, 27/11): ``[{tipo: 'sugestao_<acao>', caso, criado_em, id: '<quadro>/<sugestão>[/<item criado>]'}]``,
    only in ``casos`` (those it reaches, as the caller says) and only decisions of this account: never the
    suggestion's content nor anything of another person. Cases in the trash stay out. A decision record that cannot
    be read raises ValueError (whose decision it is would be unknown)."""
    casos, _ = lixeira.casos_da_exportacao(root, conta, casos)
    itens = []
    for case in casos:
        for record in DECISOES.listar(root, case):
            historico = record.get('historico')
            if record.get('divergente') or not historico:
                raise ValueError('Registro ilegível nas decisões sobre sugestões.')
            first, state = historico[0], record['estado']
            if first.get('conta_id') == conta and first.get('origem_autoria') == caderno.AUTORIA_CONTA:
                ref = '/'.join(x for x in (state['quadro'], state['sugestao_id'], state['item_id']) if x)
                itens.append(lixeira.item_exportado(f'sugestao_{state["acao"]}', case, first.get('em_utc'), ref))
    itens.sort(key=lambda item: (item['criado_em'], item['id']))
    return itens


# --- suggestions ---------------------------------------------------------------------------------------------------

def _normal(value):
    plain = unicodedata.normalize('NFD', value.casefold())
    return ' '.join(''.join(c for c in plain if not unicodedata.combining(c)).split())


def identidade(case, rodada, registros, chave):
    return 'S' + hashlib.sha256(f'{case}|{rodada}|{registros}|{chave}'.encode()).hexdigest()[:32]


def _pergunta(run):
    question = run / '00_pergunta_original.md'
    try:
        return question.read_text(encoding='utf-8').strip()[:300] if question.is_file() else ''
    except (OSError, UnicodeDecodeError):
        return ''


def _registros(root, case, cache):
    """Every round with accepted candidates: [(analise, data, accepted)], newest round first."""
    folder = dentro(root, f'execucoes/{case}')
    rounds = []
    for run in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not run.is_dir() or not re.fullmatch(lixeira.ID_RODADA, run.name) or lixeira.excluido(root, case, rodada=run.name):
            continue
        pasta = dentro(base_achados(run), PASTA)
        for path in sorted(pasta.glob('*.json')) if pasta.is_dir() else []:
            try:
                record = ler_json(dentro(pasta, path.name))
                data, manifest = vinculo_ia._dados(root, case, run.name, path.stem, cache)
                if (record.get('esquema') != ESQUEMA or record.get('caso_id') != case or record.get('rodada') != run.name
                        or record.get('revisao') != path.stem
                        or record.get('registros_sha256') != manifest['registros_sha256']):
                    continue
                accepted, _ = conferir(estrutura(record['candidatos']), data)
            except (ValueError, OSError, KeyError, TypeError):
                continue  # candidates that do not check against their revision are not shown
            analise = {'caso': case, 'rodada': run.name, 'revisao': path.stem,
                       'registros_sha256': manifest['registros_sha256'], 'em_utc': manifest.get('criado_em_utc'),
                       'pergunta': _pergunta(run)}
            rounds.append((analise, data, accepted))
    rounds.sort(key=lambda r: (r[0]['em_utc'] or '', r[0]['rodada']), reverse=True)
    return rounds


def _evidencia(root, case, ref, achado_id, cache):
    # The values of the candidate's finding, never of another finding with the same E-ID (B1 of the Coruja).
    review = vinculo_ia.revisao_ia(root, case, ref, cache, achado_id)
    out = {'referencia': ref, 'revisao_ia': review, 'conferencia_humana': None}
    try:
        resolved = ev.resolver(root, case, ref, cache)
        out.update(estado='conferida', documento={'documento_id': resolved['documento']['documento_id'],
                                                  'nome': resolved['documento']['nome']},
                   localizador=resolved['localizador'], trecho=resolved['trecho'])
    except ValueError as exc:
        out.update(estado='indisponivel', erro=str(exc), documento=None, localizador=None, trecho=None)
    if review is not None:
        out['conferencia_humana'] = vinculo_ia._marca_humana(root, case, ref['rodada'], review['achado_id'],
                                                             review['versao'], cache)
    return out


def _assinatura(data, cand):
    evidences = {e['id']: e for e in data['evidencias']}
    return sorted(json.dumps([evidences[e]['documento_id'], evidences[e]['original_sha256'], evidences[e]['localizador'],
                              evidences[e]['trecho']], ensure_ascii=False, sort_keys=True) for e in cand['evidencias'])


def _chave_item(cand, by_key):
    fields = cand['campos']
    if cand['tipo'] in ('pessoa', 'organizacao'):
        return mapa.nome_normalizado(fields['nome'], cand['tipo'])
    if cand['tipo'] == 'ligacao':
        ends = [by_key[fields[k]] for k in ('de', 'para')]
        return [_normal(fields['tipo'])] + [mapa.nome_normalizado(e['campos']['nome'], e['tipo']) for e in ends]
    if cand['tipo'] == 'acontecimento':
        return [_normal(fields['descricao'])] + sorted([d['tipo'], d['valor']] for d in fields['datas'])
    return _normal(fields['enunciado'])


ESTADO_DA_ACAO = {'confirmar': 'confirmada', 'corrigir': 'confirmada', 'descartar': 'descartada', 'restaurar': 'aberta'}


def _todas(root, case, cache=None):
    """{id: suggestion} of the case (contract, section 2.1), with the decisions applied, newest round first."""
    cache = {} if cache is None else cache
    decisions, broken = _decisoes(root, case)
    built, order = {}, []
    for analise, data, accepted in _registros(root, case, cache):
        by_key = {c['chave']: c for c in accepted}
        ids = {c['chave']: identidade(case, analise['rodada'], analise['registros_sha256'], c['chave']) for c in accepted}
        # B1 of the Coruja on ef88880: what a later revision says (withdrawn, not supported) is what counts.
        latest = vinculo_ia.ultima_revisao(root, case, analise['rodada'], cache) or analise['revisao']
        newest, newest_manifest = vinculo_ia._dados(root, case, analise['rodada'], latest, cache)
        for cand in accepted:
            sid = ids[cand['chave']]
            claim = next(c for c in data['achados'] if c['id'] == cand['achado_id'])
            version = claim['versoes'][-1]
            current_claim = next((c for c in newest['achados'] if c['id'] == claim['id']), claim)
            key = (claim['id'], current_claim['versoes'][-1]['versao'])
            reviews = [r for r in newest['revisoes_assistidas'] if (r['achado_id'], r['versao']) == key]
            fates = [d for d in newest['destinos'] if (d['achado_id'], d['versao']) == key]
            refs = [{'tipo': 'ia', 'caso_id': case, 'rodada': analise['rodada'], 'revisao': latest,
                     'registros_sha256': newest_manifest['registros_sha256'], 'evidencia_id': e} for e in cand['evidencias']]
            evidencias = [_evidencia(root, case, ref, cand['achado_id'], cache) for ref in refs]
            links = []
            for ref, resolved in zip(refs, evidencias):
                fill = vinculo_ia.preenchimento(resolved['revisao_ia'])
                links.append({'referencia': ref, 'papel': fill['papel'], 'suporte': fill['suporte'],
                              'natureza': fill['natureza'],
                              'justificativa': vinculo_ia.justificativa_ia(root, case, ref, cache, cand['achado_id']),
                              'achado_id': cand['achado_id']})
            achado = {'id': claim['id'], 'versao': version['versao'], 'redacao': version['redacao'],
                      'natureza': version['natureza'], 'suporte_ia': reviews[-1]['suporte'] if reviews else 'nao_revisado',
                      'destino': fates[-1]['destino'] if fates else None,
                      'motivo_destino': fates[-1]['motivo'] if fates else None,
                      'versao_atual': current_claim['versoes'][-1]['versao']}
            own = decisions.get(sid, [])
            last = own[-1] if own else None
            built[sid] = {'id': sid, 'tipo': cand['tipo'], 'quadro': QUADRO_DO_TIPO[cand['tipo']],
                          'evidencias': evidencias, 'achado': achado, 'analise': analise,
                          'estado': ESTADO_DA_ACAO[last['acao']] if last else 'aberta',
                          'decisao': ({k: last[k] for k in ('acao', 'por', 'conta_id', 'em_utc', 'item_id', 'quadro',
                                                            'alterados')} if last else None),
                          'descartada_antes': None,
                          '_cand': cand, '_links': links, '_ids': ids, '_com_revisao': bool(newest['revisoes_assistidas']),
                          '_divergente': sid in broken,
                          '_assinatura': json.dumps([cand['tipo'], _chave_item(cand, by_key), _assinatura(data, cand)],
                                                    ensure_ascii=False)}
            order.append(sid)
    # "Already discarded": the same item with the same evidence, discarded (by a person) in another suggestion.
    discarded = {}
    for sid in order:
        item = built[sid]
        if item['estado'] == 'descartada' and item['decisao']:
            previous = discarded.get(item['_assinatura'])
            if previous is None or item['decisao']['em_utc'] < previous['decisao']['em_utc']:
                discarded[item['_assinatura']] = item
    for sid in order:
        item = built[sid]
        earlier = discarded.get(item['_assinatura'])
        if item['decisao'] is None and earlier is not None and earlier['id'] != sid:
            item['estado'] = 'descartada'
            item['descartada_antes'] = {'sugestao_id': earlier['id'], 'rodada': earlier['analise']['rodada'],
                                        'por': earlier['decisao']['por'], 'em_utc': earlier['decisao']['em_utc']}
    for sid in order:
        _completar(built, built[sid])
    return {sid: built[sid] for sid in order}


def _completar(built, item):
    """``campos``, ``pontas``, ``avisos`` and ``bloqueio`` (needs the other suggestions of the round)."""
    cand, links = item['_cand'], deepcopy(item['_links'])
    fields = cand['campos']
    item['pontas'] = None
    if cand['tipo'] in ('pessoa', 'organizacao'):
        campos = {'tipo': cand['tipo'], 'nome': fields['nome'], 'variantes': list(fields['variantes']),
                  'identificadores': [], 'evidencias': links}
    elif cand['tipo'] == 'ligacao':
        ends = {}
        for side, key in (('origem', 'de'), ('destino', 'para')):
            other = built[item['_ids'][fields[key]]]
            ends[side] = {'sugestao_id': other['id'], 'estado': other['estado'],
                          'item_id': other['decisao']['item_id'] if other['estado'] == 'confirmada' else None,
                          'nome': other['_cand']['campos']['nome']}
        item['pontas'] = ends
        campos = {'origem': ends['origem']['item_id'], 'destino': ends['destino']['item_id'], 'tipo': fields['tipo'],
                  'descricao': fields['descricao'], 'evidencias': links}
    elif cand['tipo'] == 'acontecimento':
        campos = {'descricao': fields['descricao'], 'datas': deepcopy(fields['datas']), 'evidencias': links,
                  'retirado': False, 'motivo_retirada': ''}
    else:
        campos = {'enunciado': fields['enunciado'], 'situacao': 'em_aberto', 'lacunas': [], 'evidencias': links}
    item['campos'] = campos
    achado = item['achado']
    substituida = achado['versao_atual'] > achado['versao'] or achado['destino'] == 'substituido'
    avisos = [name for name, on in (('analise_sem_revisao', not item['_com_revisao']),
                                    ('achado_retirado', achado['destino'] == 'retirado'),
                                    ('versao_substituida', substituida),
                                    ('evidencia_indisponivel', any(e['estado'] != 'conferida' for e in item['evidencias'])),
                                    ('decisao_divergente', item['_divergente']))
              if on]
    item['avisos'] = avisos
    block = None
    if item['estado'] == 'aberta':
        if 'evidencia_indisponivel' in avisos:
            block = 'evidencia_indisponivel'
        elif achado['destino'] == 'retirado':
            block = 'achado_retirado'
        elif substituida:
            block = 'versao_substituida'
        elif achado['suporte_ia'] in ('nao_sustentado', 'ilegivel'):
            block = achado['suporte_ia']
        elif item['pontas']:
            states = [item['pontas'][s]['estado'] for s in ('origem', 'destino')]
            block = 'ponta_descartada' if 'descartada' in states else 'ponta_ainda_sugestao' if 'aberta' in states else None
    item['bloqueio'] = 'historico_divergente' if item['_divergente'] else block


FINAIS = ('r3_sintese', 'r3_briefing')  # the revision that publishes a round (r3_briefing: the older rounds)


def sem_candidatos(root, case, cache):
    """``[{rodada, em_utc, motivo}]`` of the case's newest published round, only when it proposed no candidate at all; ``[]``
    when it proposed (even with all refused), when it is a round of before 1.5.0, or when which one is the newest, or what it
    recorded, cannot be read."""
    folder, novas = dentro(root, f'execucoes/{case}'), []
    for run in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not run.is_dir() or not re.fullmatch(lixeira.ID_RODADA, run.name) or lixeira.excluido(root, case, rodada=run.name):
            continue
        try:
            manifestos = vinculo_ia._manifestos(root, case, run.name, cache)
            novas += [(manifestos[r]['criado_em_utc'], run.name, r, manifestos[r]['registros_sha256']) for r in FINAIS if r in manifestos]
        except (ValueError, OSError, KeyError, TypeError):
            return []
    if not novas:
        return []
    em_utc, rodada, revisao, registros = max(novas)
    try:
        record = ler_json(caminho(dentro(folder, rodada), revisao))
        vale = (record['esquema'], record['caso_id'], record['rodada'], record['revisao'], record['registros_sha256']) == (
            ESQUEMA, case, rodada, revisao, registros)
        motivo = _motivo_limpo(record['sem_candidatos']) if vale and record['candidatos'] == [] and record['recusados'] == [] else ''
    except (ValueError, OSError, KeyError, TypeError):
        return []
    return [{'rodada': rodada, 'em_utc': em_utc, 'motivo': motivo}] if len(motivo) >= MOTIVO_MINIMO else []


def publico(item):
    return {k: v for k, v in item.items() if not k.startswith('_')}


def listar(root, case, data):
    """``sugestoes-listar``: the suggestions of one board (contract, section 2.1)."""
    if not isinstance(data, dict) or set(data) - {'caso', 'quadro', 'incluir_decididas'}:
        raise ValueError('Campos inválidos no pedido do quadro.')
    quadro, todas = data.get('quadro'), data.get('incluir_decididas', False)
    if quadro not in QUADROS:
        raise ValueError('Quadro de sugestões inválido: use mapa, linha_tempo ou hipoteses.')
    if type(todas) is not bool:
        raise ValueError('Campos inválidos no pedido do quadro.')
    cache = {}
    items = [i for i in _todas(root, case, cache).values() if i['quadro'] == quadro]
    count = {'abertas': sum(i['estado'] == 'aberta' for i in items),
             'descartadas': sum(i['estado'] == 'descartada' for i in items)}
    shown = [publico(i) for i in items if todas or i['estado'] != 'confirmada']
    motivos = sem_candidatos(root, case, cache)
    return {'caso': case, 'quadro': quadro, 'contagem': count, 'sugestoes': shown, **({'sem_candidatos': motivos} if motivos else {})}


MENSAGENS = {
    'evidencia_indisponivel': 'A evidência da sugestão não está mais disponível. Descarte ou corrija com outra.',
    'achado_retirado': 'A revisão da IA retirou este achado. Corrija com outra evidência ou descarte.',
    'versao_substituida': 'Há uma versão mais nova deste achado. Corrija para ligar a nova versão.',
    'nao_sustentado': 'A revisão da IA não sustentou esta evidência. Corrija com outra evidência ou descarte.',
    'ilegivel': 'A revisão da IA não conseguiu ler esta evidência. Confira no original e corrija, ou descarte.'}


def _recusa_ponta(item, side):
    end = item['pontas'][side]
    if end['estado'] == 'descartada':
        return ValueError(f'A ponta {side} da ligação ({end["nome"]}) está em Descartadas. '
                          'Restaure-a ou troque a ponta em Corrigir.')
    return ValueError(f'A ponta {side} da ligação ({end["nome"]}) ainda é sugestão. Confirme-a antes.')


def _criar_item(root, item, campos, base, conta):
    payload = {**base, **campos}
    if item['quadro'] == 'hipoteses':
        return hipoteses.salvar(root, payload, 'criar', conta)
    if item['quadro'] == 'linha_tempo':
        return linha_tempo.salvar(root, payload, 'criar', conta)
    if item['tipo'] == 'ligacao':
        return mapa.salvar_relacao(root, payload, 'criar', conta)
    return mapa.salvar_entidade(root, payload, 'criar', conta)


def _detalhe_item(root, case, quadro, item_id):
    if quadro == 'hipoteses':
        return hipoteses.detalhe(root, case, item_id)
    if quadro == 'linha_tempo':
        return linha_tempo.detalhe(root, case, item_id)
    return (mapa.detalhe_relacao if item_id.startswith('L') else mapa.detalhe_entidade)(root, case, item_id)


def _referencias(links):
    if not isinstance(links, list):
        raise ValueError('Vínculo de evidência inválido.')
    return sorted(ev.chave(x['referencia']) if isinstance(x, dict) and 'referencia' in x else '' for x in links)


def decidir(root, data, acao, conta=None):
    """``sugestoes-<acao>`` (contract, section 2.2): ``{'sugestao', 'item'}``. ``data['caso']`` was checked by the route."""
    allowed = {'caso', 'id', 'requisicao_id', 'autor'} | ({'campos'} if acao == 'corrigir' else set())
    if acao not in ACOES or not isinstance(data, dict) or set(data) - allowed:
        raise ValueError('Campos inválidos no pedido do quadro.')
    case, sid, rid = data.get('caso'), data.get('id'), data.get('requisicao_id')
    if not isinstance(sid, str) or not re.fullmatch(ID, sid):
        raise ValueError('Sugestão não encontrada nesta apuração.')
    if not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{32}', rid):
        raise ValueError('Identidade de salvamento inválida.')
    base = {'caso': case, **({'autor': data['autor']} if 'autor' in data else {})}
    with ev._trava(dentro(root, f'casos/{case}/quadros/.sugestoes'), 'sugestões'):
        item = _todas(root, case).get(sid)
        if item is None:
            raise ValueError('Sugestão não encontrada nesta apuração.')
        if item['_divergente']:
            raise ValueError('Histórico do registro divergente nas decisões desta sugestão; nenhuma decisão foi aplicada.')
        done = next((d for d in _decisoes(root, case)[0].get(sid, []) if d['id'] == 'K' + rid), None)
        if done is not None and done['acao'] != acao:
            raise ValueError('Esta tentativa já foi usada com outro conteúdo. Atualize o registro.')
        if done is None:
            expected = 'descartada' if acao == 'restaurar' else 'aberta'
            if item['estado'] != expected:
                raise ValueError('Esta sugestão já foi decidida: ' + {'confirmada': 'está confirmada.',
                                 'descartada': 'está em Descartadas.', 'aberta': 'está aberta.'}[item['estado']])
            alterados, created = [], None
            if acao == 'confirmar':
                if item['bloqueio'] in MENSAGENS:
                    raise ValueError(MENSAGENS[item['bloqueio']])
                if item['bloqueio']:
                    raise _recusa_ponta(item, next(s for s in ('origem', 'destino') if item['pontas'][s]['item_id'] is None))
                campos = item['campos']
            elif acao == 'corrigir':
                campos = data.get('campos')
                if not isinstance(campos, dict) or set(campos) & {'caso', 'id', 'requisicao_id', 'anterior_sha256',
                                                                  'autor', 'observacao'}:
                    raise ValueError('Campos inválidos no registro.')
                if item['tipo'] == 'ligacao':
                    for side in ('origem', 'destino'):
                        if campos.get(side) is None and item['pontas'][side]['item_id'] is None:
                            raise _recusa_ponta(item, side)
                alterados = sorted(k for k in campos if k != 'evidencias' and campos[k] != item['campos'].get(k))
                if _referencias(campos.get('evidencias', [])) != _referencias(item['campos']['evidencias']):
                    alterados.append('evidencias')
            if acao in ('confirmar', 'corrigir'):
                item_rid = hashlib.sha256(f'{sid}|{rid}'.encode()).hexdigest()[:32]
                created = _criar_item(root, item, campos, {**base, 'requisicao_id': item_rid}, conta)
            DECISOES.salvar(root, {**base, 'requisicao_id': rid, 'sugestao_id': sid, 'acao': acao, 'quadro': item['quadro'],
                                   'item_id': created['id'] if created else None, 'alterados': alterados}, 'criar', conta)
        updated = _todas(root, case)[sid]
        item_id = (updated['decisao'] or {}).get('item_id')
        return {'sugestao': publico(updated),
                'item': _detalhe_item(root, case, updated['quadro'], item_id) if item_id else None}
