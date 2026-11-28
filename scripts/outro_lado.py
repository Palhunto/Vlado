"""O outro lado, estruturado (dossiê de verificação, R-DOS-5).

A culpa grave que o STF mede (Tema 995) inclui a divulgação "sem resposta do terceiro ofendido ou, ao menos, de busca do contraditório". Por isso
o registro do outro lado é campo obrigatório de cada afirmação do dossiê. Antes ele ficava dentro de uma diligência genérica; agora o contato é
uma diligência do tipo ``outro_lado`` (que aparece em "Pedidos e prazos", com responsável, prazo e estado) e este módulo guarda, ao lado dela, o
que o dossiê precisa e a diligência não tem: o canal, a data e a hora do contato, a resposta (literal ou resumo, marcado), o "sem resposta até
<data>", como a resposta entrou na matéria e a que afirmações o contato se liga. O contato é registrado uma vez e ligado a quantas afirmações
couber (a mesma pessoa costuma responder a várias). Registro com histórico imutável das coleções. Sem modelo e sem rede.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import re

import caderno
import conferencia_redacao as redacao
import diligencias
import evidencias as ev
import lai

CANAIS = ('email', 'telefone', 'mensagem', 'presencial', 'oficio', 'formulario', 'outro')
FORMAS_DA_RESPOSTA = ('literal', 'resumo')
PADROES = {'diligencia_id': None, 'canal': None, 'canal_outro': None, 'contatado_em': None, 'resposta': None, 'sem_resposta_ate': None,
           'uso_na_materia': None, 'afirmacoes': []}
CAMPOS_EDITAVEIS = {'canal', 'canal_outro', 'contatado_em', 'resposta', 'sem_resposta_ate', 'uso_na_materia', 'afirmacoes'}
LIMITE_AFIRMACOES = 200


def _quando(valor, campo) -> dict:
    if isinstance(valor, dict) and set(valor) == {'data', 'hora', 'fuso', 'utc'}:  # a forma guardada: o instante em UTC é recalculado
        valor = {k: valor[k] for k in ('data', 'hora', 'fuso')}
    if not isinstance(valor, dict) or set(valor) != {'data', 'hora', 'fuso'}:
        raise ValueError(f'{campo}: informe a data, a hora e o fuso.')
    instante = datetime.combine(lai._data_informada(valor['data'], campo), lai._hora(valor['hora'], campo),
                                tzinfo=lai._fuso(valor['fuso'])).astimezone(timezone.utc)
    return {'data': valor['data'], 'hora': valor['hora'], 'fuso': valor['fuso'], 'utc': instante.isoformat(timespec='seconds')}


def _resposta(valor):
    if valor is None:
        return None
    if not isinstance(valor, dict) or set(valor) != {'forma', 'texto', 'recebida_em'} or valor['forma'] not in FORMAS_DA_RESPOSTA:
        raise ValueError('Resposta: informe se o texto é literal ou um resumo, o texto e a data em que chegou.')
    return {'forma': valor['forma'], 'texto': ev.texto(valor['texto'], 'Resposta', 5000),
            'recebida_em': lai._data_informada(valor['recebida_em'], 'Data da resposta').isoformat()}


def _datas_depois_do_contato(contato: dict, resposta, sem_resposta) -> None:
    """A resposta não chega, e o prazo sem resposta não termina, antes do dia do contato (a data do contato é a que a pessoa informou, no fuso dela)."""
    dia = contato['data']
    if resposta and resposta['recebida_em'] < dia:
        raise ValueError(f'A resposta não pode ter chegado antes do contato ({dia[8:]}/{dia[5:7]}/{dia[:4]}): confira a data.')
    if sem_resposta and sem_resposta < dia:
        raise ValueError(f'"Sem resposta até" não pode ser antes do contato ({dia[8:]}/{dia[5:7]}/{dia[:4]}): confira a data.')


def _afirmacoes(root, case, valor) -> list[str]:
    if not isinstance(valor, list) or len(valor) > LIMITE_AFIRMACOES or len(set(map(str, valor))) != len(valor):
        raise ValueError(f'Afirmações: informe até {LIMITE_AFIRMACOES} identificadores (AF-…), sem repetir.')
    conhecidas = redacao.identificadores_da_apuracao(root, case)
    if not all(isinstance(a, str) and a in conhecidas for a in valor):
        raise ValueError('Afirmação desconhecida: use os identificadores (AF-…) dos textos desta apuração.')
    return sorted(valor)


def _montar(root, case, campos: dict) -> dict:
    """O estado editável validado, a partir dos campos já mesclados."""
    if campos['canal'] not in CANAIS:
        raise ValueError('Escolha o canal: e-mail, telefone, mensagem, presencial, ofício, formulário ou outro.')
    if (campos['canal'] == 'outro') != bool(campos['canal_outro']):
        raise ValueError('Só o canal "outro" leva texto, e o canal "outro" precisa dele.')
    resposta = _resposta(campos['resposta'])
    sem_resposta = lai._data_informada(campos['sem_resposta_ate'], 'Sem resposta até').isoformat() if campos['sem_resposta_ate'] else None
    _datas_depois_do_contato(_quando(campos['contatado_em'], 'Contato'), resposta, sem_resposta)
    if resposta and sem_resposta:
        raise ValueError('Com resposta registrada não há "sem resposta até": tire um dos dois.')
    uso = ev.texto(campos['uso_na_materia'], 'Uso na matéria', 1000) if campos['uso_na_materia'] else None
    if uso and not resposta:
        raise ValueError('"Como a resposta entrou na matéria" só vale com a resposta registrada.')
    return {'canal': campos['canal'], 'canal_outro': ev.texto(campos['canal_outro'], 'Outro canal', 100) if campos['canal_outro'] else None,
            'contatado_em': _quando(campos['contatado_em'], 'Contato'), 'resposta': resposta, 'sem_resposta_ate': sem_resposta,
            'uso_na_materia': uso, 'afirmacoes': _afirmacoes(root, case, campos['afirmacoes'])}


def _regras(state):
    """Regras puras, reaplicadas pelo Core na leitura de cada evento do histórico."""
    if not isinstance(state['diligencia_id'], str) or not re.fullmatch(diligencias.ID, state['diligencia_id']):
        raise ValueError('Diligência do outro lado inválida.')
    if state['canal'] not in CANAIS or (state['canal'] == 'outro') != bool(state['canal_outro']):
        raise ValueError('Canal do contato inválido.')
    if not isinstance(state['contatado_em'], dict) or _quando({k: state['contatado_em'].get(k) for k in ('data', 'hora', 'fuso')}, 'Contato') != state['contatado_em']:
        raise ValueError('Data e hora do contato inválidas.')
    if _resposta(state['resposta']) != state['resposta']:
        raise ValueError('Resposta preservada inválida.')
    if state['resposta'] and state['sem_resposta_ate'] or state['uso_na_materia'] and not state['resposta']:
        raise ValueError('Resposta e "sem resposta até" preservados não conferem.')
    _datas_depois_do_contato(state['contatado_em'], state['resposta'], state['sem_resposta_ate'])
    if not isinstance(state['afirmacoes'], list) or len(state['afirmacoes']) > LIMITE_AFIRMACOES or not all(isinstance(a, str) for a in state['afirmacoes']):
        raise ValueError('Afirmações do contato inválidas.')


def _diligencia_do_outro_lado(root, case, identificador):
    achada = diligencias.detalhe(root, case, identificador)['diligencia']
    if achada.get('tipo') != 'outro_lado':
        raise ValueError('A diligência indicada não é do tipo "Outro lado".')
    return achada


def _normalizar(root, case, data, atual, identificador):
    if atual is None:
        faltam = {'diligencia_id', 'canal', 'contatado_em'} - set(data)
        if faltam or set(data) - {'diligencia_id', *CAMPOS_EDITAVEIS}:
            raise ValueError('Campos inválidos no registro do outro lado.')
        _diligencia_do_outro_lado(root, case, data['diligencia_id'])
        if any(i['estado']['diligencia_id'] == data['diligencia_id'] for i in COLECAO.listar(root, case) if not i['divergente']):
            raise ValueError('Esta diligência já tem o registro do outro lado: corrija o registro dela em vez de criar outro.')
        campos = {**{k: None for k in CAMPOS_EDITAVEIS}, 'afirmacoes': [], **{k: v for k, v in data.items() if k in CAMPOS_EDITAVEIS}}
        state = {'diligencia_id': data['diligencia_id'], **_montar(root, case, campos)}
    else:
        if not data or set(data) - CAMPOS_EDITAVEIS:
            raise ValueError('Campos inválidos na correção do registro do outro lado.')
        campos = {**{k: atual[k] for k in CAMPOS_EDITAVEIS}, **data}
        if atual['resposta'] is not None and campos['resposta'] is None:
            raise ValueError('Uma resposta registrada não se apaga: registre a resposta corrigida, e a anterior continua no histórico do contato.')
        novo = _montar(root, case, campos)
        state = {'diligencia_id': atual['diligencia_id'], **novo}
        if all(state[k] == atual[k] for k in PADROES):
            raise ValueError('Nada mudou no registro do outro lado.')
    _regras(state)
    return state


COLECAO = ev.Colecao('contatos_outro_lado', 'Y', PADROES, _normalizar, _regras, 'contatos do outro lado')


def _visao(root, case, record):
    estado, historico = record['estado'], record['historico']
    try:
        d = diligencias.detalhe(root, case, estado['diligencia_id'])['diligencia']
        contato = {'quem': d.get('destinatario'), 'prazo': d.get('prazo'), 'responsavel': d.get('responsavel'), 'estado': d.get('estado'),
                   'acao': d.get('acao'), 'disponivel': True}
    except ValueError:
        contato = {'quem': None, 'prazo': None, 'responsavel': None, 'estado': None, 'acao': None, 'disponivel': False}
    respostas, ultima = [], None  # todas as respostas registradas, na ordem, com quem e quando: a que uma correção substitui continua visível
    for evento in historico:
        resposta = evento['estado']['resposta']
        if resposta is not None and resposta != ultima:
            respostas.append({**resposta, 'registrada_por': evento['autor'], 'registrada_em_utc': evento['em_utc'], 'vigente': False})
            ultima = resposta
    if respostas:
        respostas[-1]['vigente'] = True
    return {'id': record['id'], 'sha256': record['sha256'], 'diligencia_id': estado['diligencia_id'], 'contato': contato, 'respostas': respostas,
            'canal': estado['canal'], 'canal_outro': estado['canal_outro'], 'contatado_em': estado['contatado_em'], 'resposta': estado['resposta'],
            'sem_resposta_ate': estado['sem_resposta_ate'], 'uso_na_materia': estado['uso_na_materia'], 'afirmacoes': estado['afirmacoes'],
            'situacao': 'respondeu' if estado['resposta'] else ('sem_resposta' if estado['sem_resposta_ate'] else 'aguardando'),
            'registrada_por': historico[0]['autor'], 'registrada_em_utc': historico[0]['em_utc'], 'atualizada_por': historico[-1]['autor'],
            'atualizada_em_utc': historico[-1]['em_utc'], 'versoes': len(historico)}


def por_afirmacao(root, case) -> dict:
    """``{AF-…: [registro do contato, …]}`` das afirmações ligadas a algum contato (para o dossiê e a pílula "incompletas")."""
    saida = {}
    for item in COLECAO.listar(root, case):
        if not item['divergente']:
            visao = _visao(root, case, item)
            for af in visao['afirmacoes']:
                saida.setdefault(af, []).append(visao)
    return saida


def detalhe(root, case, identificador):
    return _visao(root, case, COLECAO.detalhe(root, case, identificador))


def listar(root, case, afirmacao=None):
    """Os contatos do outro lado da apuração (opcionalmente só os ligados à afirmação ``AF-…``) e a contagem por situação."""
    if afirmacao is not None and not isinstance(afirmacao, str):
        raise ValueError('Afirmação inválida.')
    linhas, broken = [], []
    for item in COLECAO.listar(root, case):
        if item['divergente']:
            broken.append({'id': item['id'], 'erro': item['erro']})
        else:
            visao = _visao(root, case, item)
            if afirmacao is None or afirmacao in visao['afirmacoes']:
                linhas.append(visao)
    linhas.sort(key=lambda c: c['contatado_em']['utc'], reverse=True)
    return {'caso': case, 'contatos': linhas, 'total': len(linhas), 'canais': list(CANAIS),
            'por_situacao': {s: sum(1 for c in linhas if c['situacao'] == s) for s in ('respondeu', 'sem_resposta', 'aguardando')},
            'divergentes': broken}


def registrar(root, data, conta=None):
    """Registra o contato do outro lado de uma diligência do tipo ``outro_lado``, ou, com ``id`` e ``anterior_sha256``, o corrige (só os campos
    enviados mudam). ``{caso, requisicao_id, autor?, diligencia_id, canal, canal_outro?, contatado_em: {data, hora, fuso}, afirmacoes?: [AF-…],
    resposta?: {forma: literal|resumo, texto, recebida_em}, sem_resposta_ate?: data, uso_na_materia?}``."""
    if not isinstance(data, dict) or set(data) - {'caso', 'requisicao_id', 'autor', 'observacao', 'id', 'anterior_sha256', 'diligencia_id', *CAMPOS_EDITAVEIS}:
        raise ValueError('Campos inválidos no registro do outro lado.')
    return COLECAO.salvar(root, deepcopy(data), 'atualizar' if 'id' in data else 'criar', conta)
