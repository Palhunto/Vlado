"""Pedidos de LAI da apuração: o protocolo e a linha do tempo, registro imutável, e o cálculo derivado a cada leitura.

Cada pedido é uma pasta ``casos/<caso>/lai/L<id>/`` de eventos, no padrão das diligências: um arquivo por evento, com o hash do
anterior, a identidade de salvamento (``requisicao_id``, idempotente), o autor (a conta, ou o nome declarado no modo local) e a
hora em UTC. O evento não se edita (R-LAI-10): a correção é um evento novo, com o motivo, que substitui o anterior no cálculo e deixa
o original inteiro na linha do tempo. Informar a data de ciência, confirmar um dia sem expediente, retirar a confirmação, informar
que o órgão teve expediente num ponto facultativo e suspender o prazo são eventos como os outros.

Nada do cálculo é guardado: ``detalhe`` e ``listar`` derivam tudo dos eventos com o motor (``lai.py``) e o dia de hoje, de modo que
corrigir um registro recalcula. O pedido guarda o perfil do protocolo (id, versão e hash) ou, no ente sem perfil, os prazos que a pessoa
informou (marcados como não conferidos pelo Vlado). Sem uma coisa nem outra, o pedido só guarda a linha do tempo: "Sem cálculo".
O Vlado avisa e não age: nada é protocolado nem enviado. Sem chamada de modelo e sem rede.

O pedido liga-se a uma diligência do tipo ``pedido_lai`` (o cartão de Pedidos e prazos); reencaminhar a outro órgão cria um pedido novo,
com a sua diligência, ligado ao original, e o D0 dele é a data do recebimento.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
import re
import uuid

import caderno
import diligencias
import lai
import lixeira
from comum import dentro, escrever_json, ler_json, pasta_preparacao, sha256

ID = r'L[a-f0-9]{32}'
ESFERAS = ('federal', 'estadual', 'distrital', 'municipal')
PODERES = ('executivo', 'legislativo', 'judiciario', 'ministerio_publico', 'tribunal_de_contas')
UFS = ('AC', 'AL', 'AP', 'AM', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MT', 'MS', 'MG', 'PA', 'PB', 'PR', 'PE', 'PI', 'RJ', 'RN', 'RS',
       'RO', 'RR', 'SC', 'SP', 'SE', 'TO')
CANAIS = ('falabr', 'sistema_estado_ou_municipio', 'email', 'presencial', 'outro')
MOTIVOS = ('sigilo', 'pedido_generico', 'desproporcional', 'trabalho_adicional', 'dado_pessoal', 'outro')
TIPOS_DE_DIA = ('feriado_estadual', 'feriado_municipal', 'ponto_facultativo', 'expediente_encerrado_cedo', 'outro')
RESULTADO_DA_RESPOSTA = {'concedida': 'provido', 'parcial': 'parcial', 'negada': 'negado', 'nao_possui': 'negado',
                         'reencaminhada': 'nao_conhecido'}
LIMITE_EVENTOS = 500
LIMITE_ANEXOS = 10
LIMITE_PEDIDOS = 200
DIAS_DO_AVISO = 5  # o contador "n vence" conta o que termina em até 5 dias

# Campos de cada evento (os comuns a todos: numero, ocorrido_em, anexos; a observação vai fora, no corpo do pedido).
COMUNS = {'numero', 'ocorrido_em', 'anexos'}
CAMPOS = {
    'protocolo': {'esfera', 'poder', 'uf', 'municipio', 'orgao', 'data', 'hora', 'fuso', 'canal', 'canal_outro',
                  'identidade_preservada', 'prazos_informados', 'diligencia_id'},
    'prorrogacao': {'comunicada_em', 'justificativa'},
    'resposta': {'resposta', 'motivo', 'ciencia_em', 'fonte'},
    'reclamacao': {'apresentada_em', 'hora', 'fuso'},
    'recurso': {'instancia', 'apresentado_em', 'hora', 'fuso', 'recebido_em', 'autuada_em'},
    'decisao': {'instancia', 'resultado', 'ciencia_em'},
    'reencaminhamento': {'novo_orgao', 'recebido_em', 'hora', 'fuso'},
    'cumprimento': {'em', 'entregue'},
    'suspensao': {'inicio', 'fim', 'fonte'},
    'ciencia': {'alvo', 'ciencia_em'},
    'dia_sem_expediente': {'data', 'tipo_de_dia', 'hora', 'fonte'},
    'dia_sem_expediente_retirado': {'alvo', 'motivo'},
    'dia_com_expediente': {'data', 'fonte'},
    'correcao': {'corrige', 'motivo', 'dados'},
}
TIPOS = tuple(CAMPOS)
# O que a correção do protocolo pode mudar: o resto (ente, perfil, diligência, prazos informados) é do pedido.
CORRIGE_NO_PROTOCOLO = {'orgao', 'data', 'hora', 'fuso', 'numero', 'canal', 'canal_outro', 'identidade_preservada'}
CAMPOS_DA_CRIACAO = {'caso', 'requisicao_id', 'autor', 'observacao', *COMUNS, *CAMPOS['protocolo']}
CAMPOS_DO_EVENTO = {'caso', 'id', 'requisicao_id', 'anterior_sha256', 'autor', 'observacao', 'tipo', 'dados'}
CAMPOS_DA_DUPLICACAO = {'caso', 'id', 'requisicao_id', 'autor', 'observacao'}
CAMPOS_DO_TEXTO = {'caso', 'id', 'instancia'}
# A fonte da resposta (R-LAI-12): o trecho do documento recebido que entra no caderno, com os campos de ``caderno.salvar``.
CAMPOS_DA_FONTE = {'origem_id', 'documento_id', 'documento_sha256', 'pagina_pdf', 'localizador', 'trecho', 'transcricao_manual', 'titulo', 'anotacao'}


def _hoje() -> date:
    return lai.hoje_no_sistema()


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _pasta(root, case):
    caderno._pasta(root, case)  # a apuração existe e não está na lixeira
    return dentro(root, f'casos/{case}/lai')


def _identificador(valor) -> str:
    if not isinstance(valor, str) or not re.fullmatch(ID, valor):
        raise ValueError('Identidade do pedido de LAI inválida.')
    return valor


def _derivado(rid: str, rotulo: str) -> str:
    """Um identificador de salvamento derivado do da requisição: o reenvio do mesmo reencaminhamento encontra o que já nasceu."""
    return hashlib.sha256(f'{rid}|{rotulo}'.encode('utf-8')).hexdigest()[:32]


# ------------------------------------------------------------------------------------------------------- validação

def _texto(valor, campo, maximo, *, vazio=False):
    return caderno._texto(valor, campo, maximo, vazio=vazio)


def _data_opcional(valor, campo):
    return None if valor in (None, '') else lai._data_informada(valor, campo).isoformat()


def _hora_fuso(d: dict, quem: str, *, hora_obrigatoria=False) -> dict:
    saida = {}
    if d.get('hora') not in (None, ''):
        lai._hora(d['hora'], f'{quem}: hora')
        saida['hora'] = d['hora']
    elif hora_obrigatoria:
        raise ValueError(f'{quem}: informe a hora (HH:MM).')
    if d.get('fuso') not in (None, ''):
        lai._fuso(d['fuso'])
        saida['fuso'] = d['fuso']
    elif saida.get('hora'):
        raise ValueError(f'{quem}: informe o fuso da hora.')
    return saida


def _ocorrido(valor):
    if not isinstance(valor, dict) or set(valor) - {'data', 'hora', 'fuso'}:
        raise ValueError('Quando aconteceu: informe data, hora e fuso.')
    saida = {'data': lai._data_informada(valor.get('data'), 'Quando aconteceu').isoformat()}
    saida.update(_hora_fuso(valor, 'Quando aconteceu'))
    return saida


def _anexos(root, case, lista):
    """Os anexos de um evento: documentos já cadastrados na apuração (o original e o hash conferem). O arquivo entra pelo
    cadastro de documentos de sempre; aqui só se aponta para ele (R-LAI-12)."""
    if not isinstance(lista, list) or len(lista) > LIMITE_ANEXOS:
        raise ValueError(f'Anexos: até {LIMITE_ANEXOS} documentos já cadastrados nesta apuração.')
    origem, _ = caderno.contexto(root, case)
    cache, vistos, saida = {}, set(), []
    for item in lista:
        if (not isinstance(item, dict) or set(item) != {'documento_id', 'sha256'} or not isinstance(item['documento_id'], str)
                or item['documento_id'] in vistos):
            raise ValueError('Anexo inválido ou repetido.')
        _, documento = caderno._original(root, origem, item['documento_id'], item['sha256'], cache)
        vistos.add(item['documento_id'])
        saida.append({'documento_id': item['documento_id'], 'sha256': item['sha256'],
                      'nome_recebido': documento.get('nome_recebido', item['documento_id'])})
    return saida


def _ente(d: dict) -> dict:
    esfera, poder = d.get('esfera'), d.get('poder')
    if esfera not in ESFERAS or poder not in PODERES:
        raise ValueError('Escolha a esfera e o poder do ente.')
    uf, municipio = d.get('uf'), d.get('municipio')
    if esfera == 'federal':
        if uf or municipio:
            raise ValueError('O ente federal não tem UF nem município.')
        return {'esfera': esfera, 'poder': poder}
    if uf not in UFS:
        raise ValueError('Escolha a UF do ente.')
    if esfera == 'municipal':
        return {'esfera': esfera, 'poder': poder, 'uf': uf, 'municipio': _texto(municipio, 'Município', 120)}
    if municipio:
        raise ValueError('Só o ente municipal tem município.')
    return {'esfera': esfera, 'poder': poder, 'uf': uf}


def _perfil_do_ente(ente: dict):
    """O perfil conferido que cobre o ente (esfera, poder e, se o perfil os pede, UF e município), ou ``None``."""
    for resumo in lai.listar_perfis():
        pedido = resumo['ente']
        if (pedido['esfera'], pedido['poder']) == (ente['esfera'], ente['poder']) and all(
                pedido.get(k) in (None, ente.get(k)) for k in ('uf', 'municipio')):
            return resumo
    return None


def _protocolo(root, case, d, *, autor, conta_existente=None):
    """O evento de protocolo (e o que o pedido guarda do ente): esfera, poder, órgão, data, hora e fuso, canal, identidade."""
    saida = _ente(d)
    saida['orgao'] = _texto(d.get('orgao'), 'Órgão ou entidade', 300)
    saida['data'] = lai._data_informada(d.get('data'), 'Data do registro').isoformat()
    if d.get('hora') in (None, ''):
        raise ValueError('Hora do registro: informe a hora do comprovante (HH:MM).')
    if d.get('fuso') in (None, ''):
        raise ValueError('Fuso da hora do registro: escolha o fuso.')
    saida.update(_hora_fuso(d, 'Hora do registro'))
    if d.get('canal') not in CANAIS:
        raise ValueError('Escolha o canal do pedido.')
    saida['canal'] = d['canal']
    if d['canal'] == 'outro':
        saida['canal_outro'] = _texto(d.get('canal_outro'), 'Outro canal', 100)
    elif d.get('canal_outro'):
        raise ValueError('Só o canal "outro" leva texto.')
    identidade = d.get('identidade_preservada', False)
    if type(identidade) is not bool:
        raise ValueError('Identidade preservada: indique sim ou não.')
    saida['identidade_preservada'] = identidade  # só registro: não muda o prazo
    diligencia = d.get('diligencia_id')
    if not isinstance(diligencia, str) or not re.fullmatch(diligencias.ID, diligencia):
        raise ValueError('Ligue o protocolo a um pedido via LAI (diligência) desta apuração.')
    pedido = diligencias.detalhe(root, case, diligencia)['diligencia']
    if pedido.get('tipo') != 'pedido_lai':
        raise ValueError('O protocolo registra um pedido do tipo "Pedido via LAI".')
    saida['diligencia_id'] = diligencia
    refaz = (pedido.get('vem_de') or {}).get('pedido') if (pedido.get('vem_de') or {}).get('tipo') == 'pedido_lai' else None
    if refaz:  # o pedido novo, ligado ao antigo (duplicado de um pedido perdido)
        antigo, _ = _ler_cadeia(root, case, refaz)
        saida['refaz'] = {'pedido': refaz, 'orgao': antigo[0]['dados'].get('orgao'), 'numero': antigo[0]['dados'].get('numero')}
    resumo = _perfil_do_ente(_ente(d))
    informados = d.get('prazos_informados')
    if resumo:
        if informados is not None:
            raise ValueError('Este ente tem perfil de prazos conferido: os prazos informados pela pessoa não se aplicam.')
        perfil = lai.carregar_perfil(resumo['id'])
        saida['perfil'] = {'id': perfil['id'], 'versao': perfil['versao'], 'sha256': lai.hash_do_perfil(perfil)}
    elif informados is not None:
        hoje = _hoje()
        lai.perfil_informado(informados, {**_ente(d), 'nome': saida['orgao']}, autor, hoje)  # só valida; o perfil é refeito a cada leitura
        saida.update(prazos_informados=deepcopy(informados), informado_por=autor, informado_em=hoje.isoformat())
    return saida


def _dados_de_cada_tipo(root, case, tipo, d, perfil, autor):
    """Os campos próprios de cada tipo de evento, validados."""
    if tipo == 'protocolo':
        return _protocolo(root, case, d, autor=autor)
    if tipo == 'prorrogacao':
        justificativa = d.get('justificativa')
        if type(justificativa) is not bool:
            raise ValueError('Prorrogação: informe se veio justificativa.')
        return {'comunicada_em': lai._data_informada(d.get('comunicada_em'), 'Comunicação da prorrogação').isoformat(), 'justificativa': justificativa}
    if tipo == 'resposta':
        if d.get('resposta') not in lai.RESPOSTAS or d['resposta'] == 'sem_resposta':
            raise ValueError('Resposta: escolha concedida, parcial, negada, não possui ou reencaminhada.')
        saida = {'resposta': d['resposta'], 'ciencia_em': _data_opcional(d.get('ciencia_em'), 'Data de ciência')}
        if d['resposta'] == 'negada':
            if d.get('motivo') not in MOTIVOS:
                raise ValueError('Resposta negada: escolha o motivo alegado.')
            saida['motivo'] = d['motivo']
        elif d.get('motivo'):
            raise ValueError('O motivo alegado vale só para a resposta negada.')
        return saida
    if tipo == 'reclamacao':
        return {'apresentada_em': lai._data_informada(d.get('apresentada_em'), 'Reclamação').isoformat(), **_hora_fuso(d, 'Reclamação')}
    if tipo in ('recurso', 'decisao'):
        instancias = [i['id'] for i in perfil['instancias']] if perfil else None
        quem = d.get('instancia')
        validas = (instancias or []) + (['reclamacao'] if tipo == 'decisao' and perfil and perfil.get('omissao') else [])
        if not isinstance(quem, str) or (perfil is not None and quem not in validas):
            raise ValueError('Escolha a instância entre as que o perfil traz.')
        if perfil is None:
            raise ValueError('Sem perfil de prazos não há instância para registrar: registre só a linha do tempo.')
        if tipo == 'recurso':
            return {'instancia': quem, 'apresentado_em': lai._data_informada(d.get('apresentado_em'), 'Recurso').isoformat(),
                    **_hora_fuso(d, 'Recurso'), 'recebido_em': _data_opcional(d.get('recebido_em'), 'Recebimento do recurso'),
                    'autuada_em': _data_opcional(d.get('autuada_em'), 'Autuação')}
        pedido_do_resultado = d.get('resultado') if isinstance(d.get('resultado'), str) else None
        resultado = RESULTADO_DA_RESPOSTA.get(pedido_do_resultado, pedido_do_resultado)
        if resultado not in lai.RESULTADOS:
            raise ValueError('Decisão: escolha o resultado.')
        return {'instancia': quem, 'resultado': resultado, 'ciencia_em': _data_opcional(d.get('ciencia_em'), 'Data de ciência')}
    if tipo == 'reencaminhamento':
        return {'novo_orgao': _texto(d.get('novo_orgao'), 'Novo órgão', 300),
                'recebido_em': lai._data_informada(d.get('recebido_em'), 'Recebimento pelo novo órgão').isoformat(),
                **_hora_fuso(d, 'Recebimento pelo novo órgão')}
    if tipo == 'cumprimento':
        return {'em': lai._data_informada(d.get('em'), 'Cumprimento').isoformat(), 'entregue': _texto(d.get('entregue'), 'O que foi entregue', 1000)}
    if tipo == 'suspensao':
        fonte = d.get('fonte')
        if not isinstance(fonte, dict) or set(fonte) - {'norma', 'artigo', 'url', 'anexo'}:
            raise ValueError('Suspensão: a fonte pede a norma e o endereço, ou a norma e um anexo cadastrado (um ofício, por exemplo).')
        if fonte.get('url') is None and fonte.get('anexo') is None:
            raise ValueError('Suspensão: informe o endereço da norma ou o anexo cadastrado que a traz (um ofício sem endereço entra como anexo).')
        url = None
        if fonte.get('url') is not None:
            url = _texto(fonte['url'], 'Endereço da norma', 500)
            if not url.startswith('https://'):
                raise ValueError('Endereço da norma: use um endereço que comece com https://.')
        anexo = None
        if fonte.get('anexo') is not None:
            if not isinstance(fonte['anexo'], dict):
                raise ValueError('Anexo da suspensão inválido: aponte um documento já cadastrado nesta apuração.')
            anexo = _anexos(root, case, [fonte['anexo']])[0]  # o original existe e o hash confere
        inicio = lai._data_informada(d.get('inicio'), 'Início da suspensão')
        fim = _data_opcional(d.get('fim'), 'Fim da suspensão')
        if fim and lai._data(fim) < inicio:
            raise ValueError('O fim da suspensão não pode vir antes do início.')
        return {'inicio': inicio.isoformat(), 'fim': fim, 'fonte': {
            'norma': _texto(fonte.get('norma'), 'Norma', 300), 'artigo': _texto(fonte.get('artigo', 'não informado'), 'Artigo', 200),
            **({'url': url} if url else {}), **({'anexo': anexo} if anexo else {})}}
    if tipo == 'dia_sem_expediente':
        if d.get('tipo_de_dia') not in TIPOS_DE_DIA:
            raise ValueError('Escolha o tipo de dia sem expediente.')
        saida = {'data': lai._data_informada(d.get('data'), 'Dia sem expediente').isoformat(), 'tipo_de_dia': d['tipo_de_dia'],
                 'fonte': _texto(d.get('fonte'), 'De onde vem', 500)}
        if d['tipo_de_dia'] == 'expediente_encerrado_cedo':
            lai._hora(d.get('hora'), 'Hora em que o expediente encerrou')
            saida['hora'] = d['hora']
        elif d.get('hora'):
            raise ValueError('A hora vale só para o expediente encerrado mais cedo.')
        return saida
    if tipo == 'dia_com_expediente':
        return {'data': lai._data_informada(d.get('data'), 'Dia com expediente').isoformat(), 'fonte': _texto(d.get('fonte'), 'De onde vem', 500)}
    raise ValueError('Tipo de evento de LAI desconhecido.')


def _dados(root, case, tipo, d, perfil, autor, *, com_fonte=True):
    """Os dados de um evento, na forma que se grava: só os campos do tipo, mais os comuns (número, quando aconteceu, anexos).
    ``com_fonte``: a fonte da resposta (o trecho que entra no caderno) só vem com o registro; a correção não a traz."""
    if tipo not in TIPOS or not isinstance(d, dict) or set(d) - (CAMPOS[tipo] | COMUNS):
        raise ValueError('Campos inválidos no evento de LAI.')
    saida = _dados_de_cada_tipo(root, case, tipo, d, perfil, autor)
    if tipo == 'resposta' and d.get('fonte') is not None:
        if not com_fonte:
            raise ValueError('A fonte da resposta entra com o registro da resposta; para trocá-la, registre a resposta de novo.')
        if not isinstance(d['fonte'], dict) or set(d['fonte']) - CAMPOS_DA_FONTE:
            raise ValueError('Fonte da resposta: campos inválidos.')
        saida['fonte'] = dict(d['fonte'])
    if d.get('numero') not in (None, ''):
        saida['numero'] = _texto(d['numero'], 'Número', 100)
    if d.get('ocorrido_em') is not None:
        saida['ocorrido_em'] = _ocorrido(d['ocorrido_em'])
    if d.get('anexos'):
        saida['anexos'] = _anexos(root, case, d['anexos'])
    return saida


# ---------------------------------------------------------------------------------------------------------- leitura

def _ler_cadeia(root, case, identificador):
    """Os eventos do pedido, conferidos um a um (esquema, apuração, identidade, ordem, hash do anterior), e o hash do último."""
    folder = dentro(_pasta(root, case), identificador)
    caminhos = sorted(folder.glob('*.json')) if folder.is_dir() else []
    if not caminhos:
        raise ValueError('Pedido de LAI não encontrado nesta apuração.')
    eventos, anterior = [], None
    for caminho in caminhos:
        evento = ler_json(dentro(folder, caminho.name))
        if (not isinstance(evento, dict) or evento.get('esquema') != 1 or evento.get('caso_id') != case or evento.get('id') != identificador
                or evento.get('sequencia') != len(eventos) + 1 or evento.get('anterior_sha256') != anterior
                or evento.get('tipo') not in TIPOS or not isinstance(evento.get('dados'), dict)
                or not re.fullmatch(r'[a-f0-9]{32}', str(evento.get('requisicao_id', '')))
                or not re.fullmatch(caderno.HASH, str(evento.get('solicitacao_sha256', '')))
                or (not eventos and evento['tipo'] != 'protocolo') or (eventos and evento['tipo'] == 'protocolo')):
            raise ValueError('Histórico do pedido de LAI divergente; nenhuma atualização foi aplicada.')
        caderno._texto(evento.get('autor'), 'Autor do registro', 120)
        eventos.append(evento)
        anterior = sha256(caminho)
    return eventos, anterior


def _perfil_do_pedido(protocolo: dict):
    """O perfil com que o pedido calcula: o do protocolo (conferindo o hash), o que a pessoa informou, ou ``None``."""
    if protocolo.get('perfil'):
        guardado = protocolo['perfil']
        perfil = lai.carregar_perfil(guardado['id'], guardado['versao'])
        if lai.hash_do_perfil(perfil) != guardado['sha256']:
            raise ValueError('O perfil de prazos deste pedido mudou depois do protocolo e não confere com o guardado.')
        return perfil
    if protocolo.get('prazos_informados'):
        return lai.perfil_informado(protocolo['prazos_informados'], {k: protocolo[k] for k in ('esfera', 'poder')} | {'nome': protocolo['orgao']},
                                    protocolo['informado_por'], protocolo['informado_em'])
    return None


def _efetivos(eventos: list[dict]) -> list[dict]:
    """Cada evento com os dados em vigor: a correção substitui, a ciência informada completa, a confirmação retirada marca."""
    por_sequencia = {e['sequencia']: {**e, 'efetivos': deepcopy(e['dados']), 'substituido_por': None, 'retirado_por': None}
                     for e in eventos}
    for evento in eventos:
        if evento['tipo'] == 'correcao':
            alvo = por_sequencia[evento['dados']['corrige']]
            novos = evento['dados']['dados']
            alvo['efetivos'] = {**alvo['dados'], **novos} if alvo['tipo'] == 'protocolo' else deepcopy(novos)
            if 'fonte' in alvo['dados'] and 'fonte' not in alvo['efetivos']:  # o registro no caderno continua valendo
                alvo['efetivos']['fonte'] = deepcopy(alvo['dados']['fonte'])
            alvo['substituido_por'] = {'sequencia': evento['sequencia'], 'autor': evento['autor'], 'em_utc': evento['em_utc']}
        elif evento['tipo'] == 'ciencia':
            por_sequencia[evento['dados']['alvo']]['efetivos']['ciencia_em'] = evento['dados']['ciencia_em']
        elif evento['tipo'] == 'dia_sem_expediente_retirado':
            por_sequencia[evento['dados']['alvo']]['retirado_por'] = {'sequencia': evento['sequencia'], 'autor': evento['autor'],
                                                                      'em_utc': evento['em_utc']}
    return list(por_sequencia.values())


def _calendario(perfil, efetivos):
    extras, desmarcados, suspensoes = [], [], []
    rotulos = {'feriado_estadual': 'Feriado estadual', 'feriado_municipal': 'Feriado municipal', 'ponto_facultativo': 'Ponto facultativo',
               'expediente_encerrado_cedo': 'Expediente encerrado mais cedo', 'outro': 'Dia sem expediente confirmado'}
    for e in efetivos:
        d = e['efetivos']
        if e['tipo'] == 'dia_sem_expediente' and not e['retirado_por']:
            extras.append({'data': d['data'], 'nome': rotulos[d['tipo_de_dia']]})
        elif e['tipo'] == 'dia_com_expediente' and not e['retirado_por']:
            desmarcados.append(d['data'])
        elif e['tipo'] == 'suspensao' and not e['retirado_por']:
            suspensoes.append({'inicio': d['inicio'], 'fim': d.get('fim'), 'fonte': d['fonte']})
    return lai.montar_calendario(perfil, lai.carregar_feriados(), extras=extras, desmarcados=desmarcados, suspensoes=suspensoes)


def _eventos_do_motor(efetivos, veio_de) -> list[dict]:
    """Os eventos como o motor os lê. O reencaminhamento fica de fora: o pedido novo tem o seu próprio D0."""
    saida = []
    for e in efetivos:
        d, tipo = e['efetivos'], e['tipo']
        if tipo == 'protocolo':
            saida.append({'tipo': 'protocolo', 'data': d['data'], 'hora': None if (veio_de or {}).get('sem_hora') else d.get('hora'),
                          'fuso': d.get('fuso'), **({'reencaminhado': True} if veio_de else {})})
        elif tipo == 'reencaminhamento':  # a resposta do original foi reencaminhar: o pedido novo corre o seu próprio prazo
            saida.append({'tipo': 'resposta', 'resposta': 'reencaminhada', 'ciencia_em': None})
        elif tipo in ('prorrogacao', 'resposta', 'reclamacao', 'recurso', 'decisao', 'cumprimento'):
            saida.append({'tipo': tipo, **{k: v for k, v in d.items() if k not in ('numero', 'ocorrido_em', 'anexos', 'motivo', 'entregue', 'fonte')}})
    return saida


def _dias_ate(d, hoje: date) -> int:
    return (lai._data(d) - hoje).days


def _estado_do_prazo(dias: int | None) -> str:
    if dias is None:
        return 'pendente'
    return 'vencido_sem_registro' if dias < 0 else ('ate_5_dias' if dias <= DIAS_DO_AVISO else 'futuro')


def _marca(perfil) -> dict | None:
    return None if perfil is None else {'id': perfil['id'], 'versao': perfil['versao'], 'conferido': perfil['conferido'],
                                          'informado_por': perfil.get('informado_por'), 'sha256': lai.hash_do_perfil(perfil)}


def _itens_calculados(cadeia: dict, hoje: date, protocolo: dict) -> list[dict]:
    """As datas que o motor calculou, como itens da linha do tempo (prazo calculado): estado, norma e como foi contado."""
    itens = []
    for etapa in cadeia.get('etapas', []):
        ident = etapa['id']
        if ident == 'resposta':
            inicial = etapa['vencimento_inicial']
            efetivo = etapa.get('vencimento_prorrogado') if etapa.get('prorrogacao') else None
            alvo = efetivo if efetivo else inicial
            item = {'natureza': 'calculado', 'etapa': 'resposta', 'nome': etapa['nome'], 'data': alvo['data'], 'norma': alvo['norma'],
                    'vencimento_inicial': inicial, 'vencimento_prorrogado': etapa.get('vencimento_prorrogado'),
                    'prorrogacao': etapa.get('prorrogacao'),
                    'como_contado': {'registro': {k: protocolo.get(k) for k in ('data', 'hora', 'fuso')}, 'data_base': etapa['d0'],
                                     'movido': etapa['movido'], 'motivo_da_data_base': etapa['motivo_da_data_base'], 'dias': alvo['dias'],
                                     'bruta': alvo['bruta'], 'vencimento': alvo['data'], 'ajustado': alvo['ajustado'],
                                     'motivo_do_ajuste': alvo['motivo_do_ajuste'], 'nome_do_dia': alvo.get('nome_do_dia'),
                                     **({'dias_suspensos': alvo['dias_suspensos']} if alvo.get('dias_suspensos') else {})}}
            if etapa['estado'] == 'respondida':
                item.update(estado='atendido', registrada={'resposta': etapa['resposta']['tipo'], 'ciencia_em': etapa['resposta'].get('ciencia_em')})
            else:
                item.update(estado=_estado_do_prazo(_dias_ate(alvo['data'], hoje)), dias=_dias_ate(alvo['data'], hoje))
            itens.append(item)
        elif ident == 'reclamacao':
            itens.append({'natureza': 'calculado', 'etapa': 'reclamacao', 'nome': etapa['nome'], 'abre': etapa['abre'], 'fecha': etapa['fecha'],
                          **({'abre_util': etapa['abre_util']} if etapa.get('abre_util') else {}),
                          'data': etapa['fecha'], 'norma': etapa['norma'], 'situacao': etapa['estado'],
                          'estado': {'a_abrir': 'futuro', 'perdida': 'vencido_sem_registro', 'apresentada': 'atendido',
                                     'prazo_legal_vencido': 'vencido_sem_registro'}.get(
                                         etapa['estado'], _estado_do_prazo(_dias_ate(etapa['fecha'], hoje))),
                          **({'decisao_vence': etapa['decisao_vence']} if etapa.get('decisao_vence') else {}),
                          **({'dias': _dias_ate(etapa['fecha'], hoje)} if etapa['estado'] in ('a_abrir', 'aberta') else {})})
        else:  # uma instância de recurso
            base = {'natureza': 'calculado', 'etapa': ident, 'nome': etapa['nome'], 'norma': etapa['norma'], 'prazo_legal': etapa['prazo_legal'],
                    'situacao': etapa['estado'], **({'pratica_declarada': etapa['pratica_declarada']} if etapa.get('pratica_declarada') else {})}
            if etapa['estado'] in ('pendente_de_data_de_ciencia', 'disponivel_por_vencimento'):
                itens.append({**base, 'estado': 'pendente', 'pendente': etapa.get('pendente'), 'texto': etapa.get('texto')})
                continue
            if etapa['estado'] in ('prazo_suspenso', 'prazo_sem_data'):  # a janela não tem data: suspensão sem fim, ou depois do último ano
                itens.append({**base, 'estado': 'sem_data', 'abre': etapa['abre'], 'tipo_do_prazo': 'janela_de_recurso', 'texto': etapa.get('texto')})
                continue
            janela = {**base, 'abre': etapa['abre'], 'fecha': etapa['fecha'], 'data': etapa['fecha'], 'tipo_do_prazo': 'janela_de_recurso'}
            if etapa['estado'] in ('aberta', 'a_abrir'):
                janela.update(estado='futuro' if etapa['estado'] == 'a_abrir' else _estado_do_prazo(_dias_ate(etapa['fecha'], hoje)),
                              dias=_dias_ate(etapa['fecha'], hoje))
            elif etapa['estado'] == 'perdida':
                janela['estado'] = 'vencido_sem_registro'
            else:
                janela.update(estado='atendido', apresentado_em=etapa.get('apresentado_em'))
            itens.append(janela)
            if etapa.get('decisao_vence') or etapa.get('decisao'):
                decisao = {**base, 'tipo_do_prazo': 'decisao', 'situacao': etapa['estado']}
                if etapa.get('decisao_vence'):
                    decisao.update(data=etapa['decisao_vence']['data'], vence=etapa['decisao_vence'])
                if etapa.get('decisao', {}).get('estado') == 'sem_data_calculavel':
                    decisao.update(estado='sem_data_calculavel', texto=etapa['decisao']['texto'], norma=etapa['decisao']['norma'],
                                   autuada_em=etapa['decisao'].get('autuada_em'), pendente=etapa['decisao'].get('pendente'))
                elif etapa.get('decisao', {}).get('resultado'):
                    decisao.update(estado='atendido', registrada=etapa['decisao'])
                elif etapa['estado'] == 'prazo_legal_vencido':
                    decisao.update(estado='vencido_sem_registro', dias=_dias_ate(decisao['data'], hoje))
                else:
                    decisao.update(estado=_estado_do_prazo(_dias_ate(decisao['data'], hoje)), dias=_dias_ate(decisao['data'], hoje))
                itens.append(decisao)
    return itens


def _datas_do_calculo(cadeia: dict) -> dict:
    """As datas calculadas, por rótulo, para dizer o que mudou num prazo quando um registro entra ou é corrigido."""
    saida = {}
    for etapa in cadeia.get('etapas', []):
        if etapa['id'] == 'resposta':
            saida['resposta.inicial'] = etapa['vencimento_inicial']['data']
            if etapa.get('vencimento_prorrogado'):
                saida['resposta.prorrogado'] = etapa['vencimento_prorrogado']['data']
        for campo in ('abre', 'fecha'):
            if etapa.get(campo):
                saida[f'{etapa["id"]}.{campo}'] = etapa[campo]
        if etapa.get('decisao_vence'):
            saida[f'{etapa["id"]}.decisao'] = etapa['decisao_vence']['data']
    return saida


def _situacao(cadeia: dict | None, perfil, encerrado: bool) -> str:
    if encerrado:
        return 'encerrado'
    if perfil is None:
        return 'sem_calculo'
    if cadeia is None or cadeia['estado'] in ('pendente', 'suspenso', 'sem_data'):
        return cadeia['estado'] if cadeia else 'sem_calculo'
    etapas = cadeia['etapas']
    # Em recurso: há uma instância na cadeia, ou a reclamação já foi apresentada. A janela da reclamação que ainda vai abrir (ou está
    # aberta) não muda o fato de que o pedido aguarda a resposta.
    if any(e['id'] != 'reclamacao' for e in etapas[1:]) or any(
            e['id'] == 'reclamacao' and e['estado'] in ('apresentada', 'prazo_legal_vencido') for e in etapas[1:]):
        return 'em_recurso'
    return 'respondido' if etapas[0]['estado'] == 'respondida' else 'aguardando_resposta'


def _proximo_prazo(itens: list[dict]) -> dict | None:
    """O próximo prazo: o mais próximo que ainda não terminou; se só há vencidos, o vencimento mais antigo."""
    abertos = [i for i in itens if i['natureza'] == 'calculado' and i.get('estado') in ('futuro', 'ate_5_dias') and i.get('data')]
    if abertos:
        escolhido = min(abertos, key=lambda i: (i['data'], i['etapa']))
    else:
        vencidos = [i for i in itens if i.get('estado') == 'vencido_sem_registro' and i.get('data')]
        if not vencidos:
            return None
        escolhido = max(vencidos, key=lambda i: (i['data'], i['etapa']))
    resumo = {k: escolhido.get(k) for k in ('etapa', 'nome', 'data', 'norma', 'estado', 'dias', 'tipo_do_prazo')}
    if escolhido['etapa'] == 'resposta' and escolhido.get('vencimento_prorrogado') and not escolhido.get('prorrogacao'):
        resumo['segunda_data'] = {'data': escolhido['vencimento_prorrogado']['data'], 'norma': escolhido['vencimento_prorrogado']['norma'],
                                  'rotulo': 'com_prorrogacao'}
    return resumo


def _eventos_disponiveis(perfil, cadeia, efetivos, hoje, encerrado):
    """O menu "Registrar evento": cada tipo, se está disponível e, se não, por quê e a partir de quando (R-LAI-5)."""
    tipos = {e['tipo'] for e in efetivos}
    todos = []

    def item(tipo, disponivel=True, razao=None, **extra):
        todos.append({'tipo': tipo, 'disponivel': disponivel, 'razao': razao, **extra})
    fechado = 'pedido_encerrado' if encerrado else None
    item('resposta', not encerrado, fechado)
    teve_resposta = any(e['tipo'] == 'resposta' for e in efetivos)
    teve_prorrogacao = 'prorrogacao' in tipos
    item('prorrogacao', not encerrado and not teve_resposta and not teve_prorrogacao,
         fechado or ('resposta_ja_registrada' if teve_resposta else 'prorrogacao_ja_registrada' if teve_prorrogacao else None))
    etapas = {e['id']: e for e in (cadeia or {}).get('etapas', [])}
    recl = etapas.get('reclamacao')
    suspensa = bool(perfil and perfil.get('omissao') and any(a['codigo'] == 'prazos_suspensos' for a in (cadeia or {}).get('avisos', [])))
    razao_sem_janela = 'janela_sem_data_por_suspensao' if suspensa else 'sem_omissao_no_perfil'
    item('reclamacao', bool(recl) and recl['estado'] in ('aberta', 'a_abrir', 'perdida') and not encerrado and not any(
        e['tipo'] == 'reclamacao' for e in efetivos), fechado or (None if recl else razao_sem_janela),
         **({'abre': recl['abre']} if recl else {}))
    if perfil:
        for inst in perfil['instancias']:
            etapa = etapas.get(inst['id'])
            ja = any(e['tipo'] == 'recurso' and e['efetivos'].get('instancia') == inst['id'] for e in efetivos)
            if encerrado:
                item('recurso', False, fechado, instancia=inst['id'])
            elif ja:
                item('recurso', False, 'recurso_ja_registrado', instancia=inst['id'])
            elif etapa:
                item('recurso', True, None, instancia=inst['id'])
            else:
                anterior = perfil['instancias'][perfil['instancias'].index(inst) - 1]['id'] if inst is not perfil['instancias'][0] else None
                previa = etapas.get(anterior) if anterior else None
                a_partir = previa.get('decisao_vence', {}).get('data') if previa else None
                item('recurso', False, 'depois_da_decisao_da_instancia_anterior' if anterior else 'depois_da_resposta',
                     instancia=inst['id'], anterior=anterior, a_partir_de=a_partir)
            apresentado = ja
            decidida = any(e['tipo'] == 'decisao' and e['efetivos'].get('instancia') == inst['id'] for e in efetivos)
            item('decisao', bool(apresentado and not decidida and not encerrado), 'sem_recurso_apresentado' if not apresentado
                 else 'decisao_ja_registrada' if decidida else fechado, instancia=inst['id'])
        if perfil.get('omissao'):
            apresentada = any(e['tipo'] == 'reclamacao' for e in efetivos)
            decidida = any(e['tipo'] == 'decisao' and e['efetivos'].get('instancia') == 'reclamacao' for e in efetivos)
            item('decisao', bool(apresentada and not decidida and not encerrado), 'sem_reclamacao_apresentada' if not apresentada
                 else 'decisao_ja_registrada' if decidida else fechado, instancia='reclamacao')
    item('reencaminhamento', not encerrado, fechado)
    item('cumprimento', not encerrado, fechado)
    for tipo in ('suspensao', 'ciencia', 'dia_sem_expediente', 'dia_com_expediente', 'correcao'):
        item(tipo, True)
    return todos


def _linha_do_tempo(eventos, efetivos, itens):
    registrados = []
    for e in efetivos:
        quando = e['efetivos'].get('ocorrido_em') or ({k: e['efetivos'].get(k) for k in ('data', 'hora', 'fuso') if e['efetivos'].get(k)}
                                                      if e['tipo'] == 'protocolo' else None)
        registrados.append({'natureza': 'registrado', 'sequencia': e['sequencia'], 'tipo': e['tipo'], 'dados': e['dados'],
                            'dados_efetivos': e['efetivos'], 'quando': quando, 'registrado_por': e['autor'], 'registrado_em_utc': e['em_utc'],
                            'observacao': e.get('observacao') or '', 'substituido_por': e['substituido_por'], 'retirado_por': e['retirado_por'],
                            **({'mudancas': _mudancas(e, eventos)} if e['tipo'] == 'correcao' else {})})
    return registrados, itens


def _mudancas(evento, eventos):
    """O que uma correção mudou: campo, valor de antes e valor de depois (a tela diz "Hora: 20h10 → 18h10")."""
    alvo = evento['dados']['corrige']
    protocolo = eventos[alvo - 1]['tipo'] == 'protocolo'
    antes = deepcopy(eventos[alvo - 1]['dados'])
    for anterior in eventos:
        if anterior['sequencia'] >= evento['sequencia']:
            break
        if anterior['tipo'] == 'correcao' and anterior['dados']['corrige'] == alvo:
            antes = {**antes, **anterior['dados']['dados']} if protocolo else deepcopy(anterior['dados']['dados'])
    depois = {**antes, **evento['dados']['dados']} if protocolo else evento['dados']['dados']
    return [{'campo': c, 'de': antes.get(c), 'para': depois.get(c)} for c in sorted(set(antes) | set(depois)) if antes.get(c) != depois.get(c)]


def _visao(root, case, identificador, hoje: date, *, resumida=False):
    eventos, ultimo = _ler_cadeia(root, case, identificador)
    return _visao_dos_eventos(eventos, ultimo, hoje, resumida=resumida)


def _visao_dos_eventos(eventos, ultimo, hoje: date, *, resumida=False):
    """A visão do pedido a partir dos eventos, lidos do disco ou em memória (para conferir um registro antes de gravá-lo)."""
    efetivos = _efetivos(eventos)
    protocolo = efetivos[0]['efetivos']
    original = efetivos[0]['dados']
    perfil = _perfil_do_pedido(original)
    veio_de = original.get('veio_de')
    encerrado = any(e['tipo'] == 'cumprimento' for e in efetivos)
    cadeia, avisos, itens = None, [], []
    calculo = None
    if perfil is not None:
        cal = _calendario(perfil, efetivos)
        avaliacao = lai.avaliar(perfil, cal, _eventos_do_motor(efetivos, veio_de), hoje)
        cadeia = avaliacao['cadeias'][-1]
        avisos = avaliacao['avisos']
        itens = _itens_calculados(cadeia, hoje, protocolo)
        calculo = avaliacao if not resumida else None
    versao_nova = lai.versao_mais_nova(perfil) if perfil is not None and perfil['conferido'] else None
    return {'eventos': eventos, 'ultimo': ultimo, 'efetivos': efetivos, 'protocolo': protocolo, 'original': original, 'perfil': perfil,
            'versao_nova': versao_nova, 'cadeia': cadeia, 'avisos': avisos, 'itens': itens, 'encerrado': encerrado, 'calculo': calculo}


def _cabecalho(identificador, visao):
    p, original = visao['protocolo'], visao['original']
    primeiro = visao['eventos'][0]
    return {'id': identificador, 'diligencia_id': original['diligencia_id'],
            'ente': {k: p[k] for k in ('esfera', 'poder', 'uf', 'municipio') if k in p}, 'orgao': p['orgao'],
            'protocolo': {k: (None if k == 'hora' and (original.get('veio_de') or {}).get('sem_hora') else p.get(k))
                          for k in ('data', 'hora', 'fuso', 'numero', 'canal', 'canal_outro')},
            'identidade_preservada': p.get('identidade_preservada', False),
            'registrado_por': primeiro['autor'], 'registrado_em_utc': primeiro['em_utc'],
            'veio_de': original.get('veio_de'), 'refaz': original.get('refaz')}


def _cartao(identificador, visao, hoje):
    proximo = _proximo_prazo(visao['itens'])
    itens = visao['itens']
    vencido = any(i.get('estado') == 'vencido_sem_registro' for i in itens)
    falta_ciencia = any(i.get('estado') == 'pendente' for i in itens)
    situacao = _situacao(visao['cadeia'], visao['perfil'], visao['encerrado'])
    if visao['encerrado']:
        selo = 'encerrado'
    elif visao['perfil'] is None:
        selo = 'sem_calculo'
    elif vencido:
        selo = 'vencido'
    elif proximo and proximo.get('estado') == 'ate_5_dias':
        selo = 'vence'
    elif falta_ciencia:
        selo = 'falta_ciencia'
    else:
        selo = 'em_dia' if proximo else 'sem_prazo'
    return {**_cabecalho(identificador, visao), 'situacao': situacao, 'selo': selo, 'proximo_prazo': proximo,
            'perfil': _marca(visao['perfil']), 'versao_nova_do_perfil': visao['versao_nova'],
            'avisos': [{k: a.get(k) for k in ('codigo', 'nivel', 'texto', 'data', 'dias', 'instancia')} for a in visao['avisos']],
            'conta_no_contador': bool(not visao['encerrado'] and (selo == 'vence' or selo == 'falta_ciencia')), 'vencido': vencido,
            'pode_duplicar': _pode_duplicar(visao)}


def detalhe(root, case, identificador, hoje: date | None = None) -> dict:
    """``lai-detalhe``: o pedido com a linha do tempo (registrado e calculado), o próximo prazo, os avisos e o menu de eventos."""
    hoje = hoje or _hoje()
    identificador = _identificador(identificador)
    eventos, ultimo = _ler_cadeia(root, case, identificador)
    return _detalhe_dos_eventos(root, case, identificador, eventos, ultimo, hoje)


def _detalhe_dos_eventos(root, case, identificador, eventos, ultimo, hoje: date) -> dict:
    visao = _visao_dos_eventos(eventos, ultimo, hoje)
    registrados, calculados = _linha_do_tempo(visao['eventos'], visao['efetivos'], visao['itens'])
    cartao = _cartao(identificador, visao, hoje)
    marca = _marca(visao['perfil'])
    return {'caso': case, **cartao, 'sha256': visao['ultimo'], 'hoje': hoje.isoformat(),
            'perfil': {**marca, 'versao_nova': visao['versao_nova']} if marca else None,
            'sem_calculo': visao['perfil'] is None, 'linha_do_tempo': registrados, 'prazos_calculados': calculados,
            'eventos_disponiveis': _eventos_disponiveis(visao['perfil'], visao['cadeia'], visao['efetivos'], hoje, visao['encerrado']),
            'dias_sem_expediente': _dias_sem_expediente(visao['efetivos']), 'cadeia': visao['cadeia'],
            'refeito_por': _refeito_por(root, case, identificador),
            'tabela_de_feriados': {'anos': sorted(int(a) for a in lai.carregar_feriados()['nacionais'])}}


def _dias_sem_expediente(efetivos):
    confirmados = []
    for e in efetivos:
        if e['tipo'] in ('dia_sem_expediente', 'dia_com_expediente', 'suspensao'):
            confirmados.append({'sequencia': e['sequencia'], 'tipo': e['tipo'], 'dados': e['efetivos'], 'confirmado_por': e['autor'],
                                'confirmado_em_utc': e['em_utc'], 'retirado_por': e['retirado_por']})
    return confirmados


def listar(root, case, hoje: date | None = None) -> dict:
    """``lai-listar``: os cartões, na ordem da tela (vencidos, prazo mais próximo, sem prazo, encerrados), e o contador "n vence"."""
    hoje = hoje or _hoje()
    folder = _pasta(root, case)
    nomes = [p.name for p in sorted(folder.glob('L*')) if re.fullmatch(ID, p.name) and p.is_dir()] if folder.is_dir() else []
    if len(nomes) > LIMITE_PEDIDOS:
        raise ValueError(f'Esta apuração tem mais de {LIMITE_PEDIDOS} pedidos de LAI; arquive os antigos.')
    cartoes, ilegiveis = [], []
    for nome in nomes:
        try:
            cartoes.append(_cartao(nome, _visao(root, case, nome, hoje, resumida=True), hoje))
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
            # Um registro que não se lê (disco alterado, evento que o motor não calcula) aparece como ilegível, sem o texto da exceção, e não
            # derruba a lista dos outros pedidos.
            ilegiveis.append({'id': nome, 'ilegivel': True, 'erro': 'ilegivel', 'situacao': 'ilegivel', 'selo': 'ilegivel', 'orgao': None,
                              'diligencia_id': None, 'proximo_prazo': None, 'avisos': [], 'conta_no_contador': False, 'vencido': False,
                              'pode_duplicar': False,
                              'aviso': 'Este pedido não pôde ser lido: o registro no disco não confere. Avise o dono da redação.'})

    def ordem(c):
        grupo = 0 if c['vencido'] and c['situacao'] != 'encerrado' else (3 if c['situacao'] == 'encerrado' else (
            1 if c['proximo_prazo'] and c['proximo_prazo'].get('estado') != 'vencido_sem_registro' else 2))
        return (grupo, (c['proximo_prazo'] or {}).get('data') or '9999-12-31', c['id'])
    cartoes.sort(key=ordem)
    return {'caso': case, 'hoje': hoje.isoformat(), 'pedidos': [*cartoes, *ilegiveis], 'total': len(cartoes) + len(ilegiveis),
            'resumo': {'vencem': sum(1 for c in cartoes if c['conta_no_contador']),
                       'vencidos': sum(1 for c in cartoes if c['vencido'] and c['situacao'] != 'encerrado'), 'ilegiveis': len(ilegiveis)}}


@lixeira.leitura_da_exportacao
def itens_da_conta(root, conta, casos):
    """O que a conta registrou nos pedidos de LAI, para a exportação dos próprios dados (E4b-2b de Contas), no padrão das diligências:
    ``[{tipo, caso, criado_em, id}]``, só em ``casos`` (os que quem chama diz que ela alcança): ``pedido_lai`` para o pedido que ela criou (o
    protocolo é dela; id: o do pedido) e ``evento_lai`` para cada registro que ela fez depois na linha do tempo, também no pedido criado por
    outra pessoa (id: ``<pedido>:<sequência>``). A correção é um registro como os outros. Nunca o órgão, o número, a observação nem um nome.
    Apuração na lixeira fica de fora. O pedido que não se lê levanta ValueError ou OSError (a exportação diz que está incompleta): não se
    sabe de quem são os registros dele, e por isso não é pulado, como na lista da tela."""
    casos, _ = lixeira.casos_da_exportacao(root, conta, casos)
    itens = []
    for case in casos:
        folder = _pasta(root, case)
        for nome in sorted(p.name for p in folder.glob('L*') if re.fullmatch(ID, p.name) and p.is_dir()) if folder.is_dir() else []:
            for sequencia, evento in enumerate(_ler_cadeia(root, case, nome)[0], 1):
                if evento.get('conta_id') != conta or evento.get('origem_autoria') != caderno.AUTORIA_CONTA:
                    continue
                if sequencia == 1:
                    itens.append(lixeira.item_exportado('pedido_lai', case, evento.get('em_utc'), nome))
                else:
                    itens.append(lixeira.item_exportado('evento_lai', case, evento.get('em_utc'), f'{nome}:{sequencia}'))
    return itens


# --------------------------------------------------------------------------------------------------------- gravação

def _gravar(root, case, identificador, folder, sequencia, anterior, rid, solicitacao, quem, tipo, dados, observacao, primeiro=False,
            *, eventos_antes=(), hoje: date | None = None):
    """Monta o registro, confere que o pedido continua legível com ele (``_conferir_leitura``) e só então o escreve."""
    evento = _montar_evento(case, identificador, sequencia, anterior, rid, solicitacao, quem, tipo, dados, observacao)
    _conferir_leitura(root, case, identificador, eventos_antes, evento, hoje or _hoje())
    _escrever(folder, identificador, evento, primeiro=primeiro)


def _conferir_leitura(root, case, identificador, eventos_antes, evento, hoje: date) -> None:
    """Calcula o pedido com o registro novo **em memória**, antes de gravar: se a leitura do pedido levantaria erro (um prazo que o motor
    não calcula, um dado que não fecha), o registro é recusado e nada vai para o disco. Gravar primeiro deixava o pedido, e a lista da
    apuração, sem leitura para sempre."""
    try:
        _detalhe_dos_eventos(root, case, identificador, [*eventos_antes, evento], None, hoje)
    except ValueError:
        raise
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, ZeroDivisionError) as exc:
        raise ValueError('Este registro deixaria o pedido sem leitura. Nada foi gravado; confira as datas.') from exc


def _montar_evento(case, identificador, sequencia, anterior, rid, solicitacao, quem, tipo, dados, observacao) -> dict:
    return {'esquema': 1, 'caso_id': case, 'id': identificador, 'sequencia': sequencia, 'anterior_sha256': anterior,
              'requisicao_id': rid, 'solicitacao_sha256': solicitacao, 'autor': quem['autor'], 'origem_autoria': quem['origem_autoria'],
              **({'conta_id': quem['conta_id']} if 'conta_id' in quem else {}), 'em_utc': _agora(), 'tipo': tipo, 'dados': dados,
              'observacao': observacao}


def _escrever(folder, identificador, evento: dict, *, primeiro=False) -> None:
    sequencia, rid = evento['sequencia'], evento['requisicao_id']
    registros = dentro(folder, identificador)
    with pasta_preparacao(folder, '.preparacao_') as staging:
        preparado = staging / 'evento.json'
        escrever_json(preparado, evento, exclusivo=True)
        nome = f'{sequencia:08d}_{rid}.json'
        if primeiro:
            pasta = staging / identificador
            pasta.mkdir()
            preparado.rename(pasta / nome)
            pasta.rename(registros)
        else:
            preparado.rename(dentro(registros, nome))


def _ja_registrado(eventos, rid, solicitacao):
    """O reenvio da mesma tentativa devolve o que ela criou; a mesma identidade com outro conteúdo é recusada."""
    for evento in eventos:
        if evento['requisicao_id'] == rid:
            if evento['solicitacao_sha256'] != solicitacao:
                raise ValueError('Esta tentativa já foi usada com outro conteúdo. Atualize o pedido.')
            return True
    return False


def _pedido_da_diligencia(folder, diligencia_id):
    for caminho in sorted(folder.glob('L*')) if folder.exists() else []:
        if not re.fullmatch(ID, caminho.name) or not caminho.is_dir():
            continue
        primeiros = sorted(caminho.glob('*.json'))
        if primeiros:
            try:
                if ler_json(primeiros[0])['dados'].get('diligencia_id') == diligencia_id:
                    return caminho.name
            except (OSError, ValueError, KeyError, AttributeError):
                raise ValueError('Histórico do pedido de LAI divergente; nenhuma atualização foi aplicada.') from None
    return None


def criar(root, data, conta=None, hoje: date | None = None, *, veio_de=None) -> dict:
    """``lai-criar``: grava o protocolo como primeiro evento do pedido. O mesmo cartão (diligência) devolve o pedido que já existe."""
    hoje = hoje or _hoje()
    if not isinstance(data, dict) or set(data) - CAMPOS_DA_CRIACAO:
        raise ValueError('Campos inválidos no protocolo de LAI.')
    case = data.get('caso')
    folder = _pasta(root, case)
    rid = data.get('requisicao_id')
    if not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{32}', rid):
        raise ValueError('Identidade de salvamento inválida.')
    quem = caderno.autoria(conta, data.get('autor'), 'Autor do registro')
    observacao = _texto(data.get('observacao', ''), 'Observação', 1000, vazio=True)
    campos = {k: v for k, v in data.items() if k not in ('caso', 'requisicao_id', 'autor', 'observacao')}
    dados = _dados(root, case, 'protocolo', campos, None, quem['autor'])
    if veio_de:
        dados['veio_de'] = veio_de
    solicitacao = caderno._hash(caderno.com_conta({'operacao': 'lai-criar', **data}, caderno.conta_valida(conta)))
    identificador = 'L' + rid
    with caderno._trava(folder):
        return _criar_sob_a_trava(root, case, folder, identificador, rid, solicitacao, quem, dados, observacao, hoje)


def _criar_sob_a_trava(root, case, folder, identificador, rid, solicitacao, quem, dados, observacao, hoje) -> dict:
    """O miolo de ``criar``, para quem já tem a trava da pasta (o reencaminhamento a tem): o mesmo cartão devolve o pedido que existe, o
    reenvio devolve o que já nasceu, e o 201º pedido é recusado aqui, não só na lista."""
    existente = _pedido_da_diligencia(folder, dados['diligencia_id'])
    if existente and existente != identificador:
        return {**detalhe(root, case, existente, hoje), 'existente': True}
    if dentro(folder, identificador).exists():
        eventos, _ = _ler_cadeia(root, case, identificador)
        if _ja_registrado(eventos, rid, solicitacao):
            return {**detalhe(root, case, identificador, hoje), 'existente': False}
        raise ValueError('Pedido de LAI já existe.')
    refaz = dados.get('refaz')
    if refaz:  # um pedido perdido tem um só pedido novo, mesmo que a diligência do primeiro tenha sido cancelada
        outros = [x for x in _refeito_por(root, case, refaz['pedido']) if x != identificador]
        if outros:
            raise ValueError(f'Este pedido já foi refeito pelo pedido {outros[0]}. Abra-o em vez de registrar outro.')
    _conferir_limite_de_pedidos(folder)
    _gravar(root, case, identificador, folder, 1, None, rid, solicitacao, quem, 'protocolo', dados, observacao, primeiro=True, hoje=hoje)
    return {**detalhe(root, case, identificador, hoje), 'existente': False}


def _conferir_limite_de_pedidos(folder) -> None:
    existentes = [p for p in folder.glob('L*') if re.fullmatch(ID, p.name) and p.is_dir()] if folder.is_dir() else []
    if len(existentes) >= LIMITE_PEDIDOS:
        raise ValueError(f'Esta apuração já tem {LIMITE_PEDIDOS} pedidos de LAI, o limite da lista; arquive os antigos antes de registrar outro.')


def _validar_alvo(eventos, alvo, tipos, mensagem):
    if type(alvo) is not int or not 1 <= alvo <= len(eventos) or eventos[alvo - 1]['tipo'] not in tipos:
        raise ValueError(mensagem)
    return eventos[alvo - 1]


def evento(root, data, conta=None, hoje: date | None = None) -> dict:
    """``lai-evento``: grava um registro novo no pedido (imutável). O pedido devolvido traz também o que mudou nos prazos."""
    hoje = hoje or _hoje()
    if not isinstance(data, dict) or set(data) - CAMPOS_DO_EVENTO:
        raise ValueError('Campos inválidos no evento de LAI.')
    case = data.get('caso')
    folder = _pasta(root, case)
    identificador = _identificador(data.get('id'))
    rid = data.get('requisicao_id')
    if not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{32}', rid):
        raise ValueError('Identidade de salvamento inválida.')
    tipo = data.get('tipo')
    if tipo not in TIPOS or tipo == 'protocolo':
        raise ValueError('Escolha o tipo de registro.')
    quem = caderno.autoria(conta, data.get('autor'), 'Autor do registro')
    observacao = _texto(data.get('observacao', ''), 'Observação', 1000, vazio=True)
    solicitacao = caderno._hash(caderno.com_conta({'operacao': 'lai-evento', **data}, caderno.conta_valida(conta)))
    eventos, ultimo = _ler_cadeia(root, case, identificador)
    if _ja_registrado(eventos, rid, solicitacao):
        return {**detalhe(root, case, identificador, hoje), 'mudancas_de_prazo': []}
    if data.get('anterior_sha256') != ultimo:
        raise ValueError('O pedido mudou. Atualize antes de registrar; seu formulário foi preservado.')
    if len(eventos) >= LIMITE_EVENTOS:
        raise ValueError(f'O pedido chegou ao limite de {LIMITE_EVENTOS} registros.')
    antes = _visao(root, case, identificador, hoje)
    perfil = antes['perfil']
    if antes['encerrado'] and tipo != 'correcao':
        raise ValueError('O pedido está encerrado pelo cumprimento. Para mudar algo, corrija o registro.')
    novo_pedido = None
    if tipo == 'correcao':
        dados = _dados_da_correcao(root, case, data.get('dados'), eventos, perfil, quem['autor'])
    elif tipo in ('ciencia', 'dia_sem_expediente_retirado'):
        dados = _dados_de_marca(tipo, data.get('dados'), eventos)
    else:
        dados = _dados(root, case, tipo, data.get('dados'), perfil, quem['autor'])
    with caderno._trava(folder):
        eventos_agora, ultimo_agora = _ler_cadeia(root, case, identificador)
        if ultimo_agora != ultimo:
            raise ValueError('O pedido mudou. Atualize antes de registrar; seu formulário foi preservado.')
        # Nada se cria antes de a conferência de conflito passar: sem isso, "O pedido mudou" deixava a diligência e o pedido novos órfãos.
        if tipo == 'reencaminhamento':
            dados['novo_pedido'] = {'id': 'L' + _derivado(rid, 'pedido'), 'diligencia_id': 'G' + _derivado(rid, 'diligencia')}
        pronto = _montar_evento(case, identificador, len(eventos_agora) + 1, ultimo, rid, solicitacao, quem, tipo, dados, observacao)
        _conferir_leitura(root, case, identificador, eventos_agora, pronto, hoje)  # recusa sem gravar nem criar nada
        if tipo == 'resposta' and dados.get('fonte'):
            dados['fonte'] = _registrar_fonte(root, case, antes, dados, rid, conta, quem)  # `pronto` guarda a mesma referência
        if tipo == 'reencaminhamento':
            novo_pedido = _reencaminhar(root, case, folder, identificador, antes, dados, rid, conta, quem, hoje)
            if novo_pedido != dados['novo_pedido']:
                raise ValueError('O pedido novo do reencaminhamento não nasceu como esperado. Nada foi registrado.')
        _escrever(folder, identificador, pronto)
    depois = detalhe(root, case, identificador, hoje)
    mudancas = _comparar(antes['cadeia'], depois['cadeia'])
    return {**depois, 'mudancas_de_prazo': mudancas, **({'novo_pedido': novo_pedido} if novo_pedido else {})}


def _registrar_fonte(root, case, antes, dados, rid, conta, quem) -> dict:
    """R-LAI-12: o trecho da resposta (ou da negativa) vira registro do caderno, citável pelo contrato do Core como referência
    ``humana``, e o documento entra como resposta da diligência do pedido. O registro leva o hash do caderno e a data em que a resposta
    foi recebida (a ciência, se a pessoa a informou; senão o dia em que foi quando aconteceu, ou o do registro). Repetir o registro repete
    as mesmas etapas (identidades derivadas), sem duplicar."""
    payload = dados['fonte']
    negativa = dados['resposta'] in ('negada', 'nao_possui')
    orgao = antes['protocolo'].get('orgao') or 'órgão'
    nota = caderno.salvar(root, {
        'caso': case, 'requisicao_id': _derivado(rid, 'caderno'), 'autor': quem['autor'], 'tipo': 'trecho',
        'titulo': payload.get('titulo') or f'{"Negativa" if negativa else "Resposta"} de {orgao}'[:200],
        'anotacao': payload.get('anotacao', ''),
        **{k: payload[k] for k in CAMPOS_DA_FONTE - {'titulo', 'anotacao'} if k in payload}}, conta)
    recebida = dados.get('ciencia_em') or (dados.get('ocorrido_em') or {}).get('data') or _agora()[:10]
    diligencia = diligencias.detalhe(root, case, antes['original']['diligencia_id'])
    passo = _derivado(rid, 'diligencia_resposta')
    if diligencia['diligencia']['estado'] != 'cancelada' and not any(e['requisicao_id'] == passo for e in diligencia['historico']):
        diligencias.salvar(root, {
            'caso': case, 'requisicao_id': passo, 'autor': quem['autor'], 'observacao': f'Resposta do pedido de LAI {antes["original"].get("numero") or ""}'.strip(),
            'diligencia_id': diligencia['id'], 'anterior_sha256': diligencia['sha256'], 'origem_id': payload.get('origem_id'),
            'documentos': [{'documento_id': payload.get('documento_id'), 'sha256': payload.get('documento_sha256')}]}, 'responder', conta)
    return {'tipo': 'humana', 'registro_id': nota['registro']['id'], 'sha256': nota['sha256'], 'recebida_em': recebida,
            'documento': {'documento_id': payload.get('documento_id'), 'sha256': payload.get('documento_sha256')}}


def perfil_da_diligencia(root, case, diligencia_id):
    """O perfil de prazos do pedido registrado para a diligência, ou ``None`` (sem pedido, sem perfil ou registro ilegível)."""
    try:
        folder = _pasta(root, case)
        identificador = _pedido_da_diligencia(folder, diligencia_id) if isinstance(diligencia_id, str) else None
        if identificador is None:
            return None
        eventos, _ = _ler_cadeia(root, case, identificador)
        return _perfil_do_pedido(eventos[0]['dados'])
    except ValueError:
        return None


def _pode_duplicar(visao) -> bool:
    """Só se refaz um pedido que perdeu a janela de recurso (ou de reclamação) e ainda não foi cumprido."""
    cadeia = visao['cadeia']
    return bool(cadeia and not visao['encerrado'] and any(e['estado'] == 'perdida' for e in cadeia['etapas']))


def _refeito_por(root, case, identificador) -> list[str]:
    """Os pedidos novos que refazem este (o primeiro evento de cada um guarda a ligação)."""
    folder = _pasta(root, case)
    achados = []
    for caminho in sorted(folder.glob('L*')) if folder.exists() else []:
        if caminho.name == identificador or not re.fullmatch(ID, caminho.name) or not caminho.is_dir():
            continue
        primeiros = sorted(caminho.glob('*.json'))
        try:
            if primeiros and (ler_json(primeiros[0])['dados'].get('refaz') or {}).get('pedido') == identificador:
                achados.append(caminho.name)
        except (OSError, ValueError, KeyError, AttributeError):
            continue
    return achados


def _pedido_que_refaz(root, case, identificador):
    """O pedido novo que já refaz este, com a diligência dele (``{pedido, diligencia_id}``), ou ``None``."""
    for novo in _refeito_por(root, case, identificador):
        eventos, _ = _ler_cadeia(root, case, novo)
        return {'pedido': novo, 'diligencia_id': eventos[0]['dados']['diligencia_id']}
    return None


def duplicar(root, data, conta=None, hoje: date | None = None) -> dict:
    """``lai-duplicar``: refaz um pedido perdido (o prazo de recurso passou; a CGU orienta refazer o pedido). Cria a diligência do pedido
    novo, ligada ao antigo; o protocolo do novo se registra depois, com ``lai-criar`` e o ``diligencia_id`` devolvido. O mesmo pedido
    perdido dá um só pedido novo, de quem quer que peça (o que já existe volta com ``existente``)."""
    hoje = hoje or _hoje()
    if not isinstance(data, dict) or set(data) - CAMPOS_DA_DUPLICACAO:
        raise ValueError('Campos inválidos na duplicação do pedido de LAI.')
    case = data.get('caso')
    folder = _pasta(root, case)
    identificador = _identificador(data.get('id'))
    rid = data.get('requisicao_id')
    if not isinstance(rid, str) or not re.fullmatch(r'[a-f0-9]{32}', rid):
        raise ValueError('Identidade de salvamento inválida.')
    quem = caderno.autoria(conta, data.get('autor'), 'Autor do registro')
    visao = _visao(root, case, identificador, hoje)
    if not _pode_duplicar(visao):
        raise ValueError('Só se refaz um pedido que perdeu o prazo de recurso. Este ainda tem prazo: recorra, ou faça um pedido novo '
                         'se o assunto for outro.')
    original = visao['original']
    antiga = diligencias.detalhe(root, case, original['diligencia_id'])['diligencia']
    numero = original.get('numero')
    observacao = (_texto(data.get('observacao', ''), 'Observação', 1000, vazio=True)
                  or f'Refaz o pedido {numero or identificador}, que perdeu o prazo de recurso.')
    with caderno._trava(folder):  # duas janelas pedindo juntas dão um só pedido novo
        ja = _pedido_que_refaz(root, case, identificador)
        if ja:  # o que já refaz volta, mesmo que a diligência dele tenha sido cancelada: o pedido perdido tem um só pedido novo
            detalhe_da_diligencia = diligencias.detalhe(root, case, ja['diligencia_id'])
            nova = {**detalhe_da_diligencia, 'existente': True}
        else:
            nova = diligencias.salvar(root, {
                'caso': case, 'requisicao_id': rid, 'autor': quem['autor'], 'origem': None, 'acao': antiga['acao'],
                'responsavel': antiga['responsavel'], 'prazo': None, 'tipo': 'pedido_lai', 'destinatario': antiga.get('destinatario'),
                'vem_de': {'tipo': 'pedido_lai', 'pedido': identificador}, 'observacao': observacao}, 'criar', conta, confiavel=True)
    protocolo = visao['protocolo']
    return {'caso': case, 'pedido': identificador, 'diligencia_id': nova['id'], 'existente': bool(nova.get('existente')),
            'pedido_novo': ja['pedido'] if ja else None, 'diligencia_cancelada': nova['diligencia']['estado'] == 'cancelada',
            'acao': nova['diligencia']['acao'], 'destinatario': nova['diligencia'].get('destinatario'),
            'responsavel': nova['diligencia']['responsavel'],
            'rascunho_do_protocolo': {**{k: protocolo[k] for k in ('esfera', 'poder', 'uf', 'municipio') if k in protocolo},
                                      'orgao': protocolo.get('orgao'), 'canal': protocolo.get('canal'),
                                      **({'canal_outro': protocolo['canal_outro']} if protocolo.get('canal_outro') else {}),
                                      'identidade_preservada': protocolo.get('identidade_preservada', False)},
            'proximo_passo': 'Registre o protocolo do pedido novo (lai-criar) com este diligencia_id.'}


def texto_recurso(root, data, hoje: date | None = None) -> dict:
    """``lai-texto-recurso``: o rascunho do recurso (R-LAI-11), do perfil conferido do pedido, com as perguntas do pedido original,
    a resposta registrada e os fundamentos que o motivo da negativa pede. Não grava nada; é um rascunho a revisar."""
    import entrevistas  # entrevistas importa este módulo pelo texto do pedido: a leitura entra aqui, na hora
    import lai_texto
    hoje = hoje or _hoje()
    if not isinstance(data, dict) or set(data) - CAMPOS_DO_TEXTO:
        raise ValueError('Campos inválidos no texto do recurso.')
    case = data.get('caso')
    identificador = _identificador(data.get('id'))
    visao = _visao(root, case, identificador, hoje)
    perfil = visao['perfil']
    if perfil is None or not perfil['conferido']:
        raise ValueError('Sem perfil de prazos conferido para este ente o Vlado não sugere o texto do recurso: use o modelo da WikiLAI ou '
                         'da Transparência Brasil e registre só a linha do tempo.')
    etapas = {e['id']: e for e in (visao['cadeia'] or {}).get('etapas', [])}
    instancia = data.get('instancia')
    if instancia is None:
        abertas = [e['id'] for e in etapas.values() if e['id'] != 'resposta' and e['id'] != 'reclamacao' and e['estado'] in (
            'aberta', 'a_abrir', 'perdida', 'pendente_de_data_de_ciencia', 'disponivel_por_vencimento')]
        instancia = abertas[0] if abertas else perfil['instancias'][0]['id']
    perguntas = [q['estado']['pergunta'] for q in entrevistas.COLECAO.listar(root, case) if not q['divergente']
                 and q['estado'].get('diligencia_id') == visao['original']['diligencia_id']]
    resposta = next((e for e in reversed(visao['efetivos']) if e['tipo'] == 'resposta' and e['efetivos'].get('resposta') != 'sem_resposta'), None)
    contexto = {'orgao': visao['protocolo'].get('orgao'), 'numero': visao['protocolo'].get('numero'),
                'data_protocolo': visao['protocolo'].get('data'), 'perguntas': perguntas, 'janela': etapas.get(instancia),
                'resposta': None if resposta is None else {
                    'tipo': resposta['efetivos']['resposta'], 'motivo': resposta['efetivos'].get('motivo'),
                    'ciencia_em': resposta['efetivos'].get('ciencia_em'), 'fonte': resposta['efetivos'].get('fonte')}}
    texto = lai_texto.recurso(perfil, instancia, contexto)
    return {'caso': case, 'id': identificador, **texto, 'nome_arquivo': f'recurso_{case}_{hoje.isoformat()}.md'}


def _comparar(antes, depois):
    if antes is None or depois is None:
        return []
    a, b = _datas_do_calculo(antes), _datas_do_calculo(depois)
    return [{'prazo': chave, 'de': a[chave], 'para': b[chave]} for chave in sorted(a) if chave in b and a[chave] != b[chave]]


def _dados_de_marca(tipo, d, eventos):
    if tipo == 'ciencia':
        if not isinstance(d, dict) or set(d) != {'alvo', 'ciencia_em'}:
            raise ValueError('Ciência: informe o registro e a data.')
        _validar_alvo(eventos, d['alvo'], ('resposta', 'decisao'), 'A data de ciência vale para uma resposta ou uma decisão registrada.')
        return {'alvo': d['alvo'], 'ciencia_em': lai._data_informada(d['ciencia_em'], 'Data de ciência').isoformat()}
    if not isinstance(d, dict) or set(d) != {'alvo', 'motivo'}:
        raise ValueError('Confirmação retirada: informe o registro e o motivo.')
    alvo = _validar_alvo(eventos, d['alvo'], ('dia_sem_expediente', 'dia_com_expediente', 'suspensao'),
                         'Só se retira a confirmação de um dia sem expediente (ou de uma suspensão).')
    if any(e['tipo'] == 'dia_sem_expediente_retirado' and e['dados']['alvo'] == alvo['sequencia'] for e in eventos):
        raise ValueError('Esta confirmação já foi retirada.')
    return {'alvo': d['alvo'], 'motivo': _texto(d['motivo'], 'Motivo', 500)}


def _dados_da_correcao(root, case, d, eventos, perfil, autor):
    if not isinstance(d, dict) or set(d) != {'corrige', 'motivo', 'dados'}:
        raise ValueError('Correção: informe o registro, o motivo e os dados corrigidos.')
    alvo = _validar_alvo(eventos, d['corrige'], tuple(t for t in TIPOS if t != 'correcao'), 'Corrija um registro do pedido.')
    motivo = _texto(d['motivo'], 'Motivo da correção', 500)
    if alvo['tipo'] == 'protocolo':
        if not isinstance(d['dados'], dict) or set(d['dados']) - CORRIGE_NO_PROTOCOLO:
            raise ValueError('No protocolo só se corrigem órgão, data, hora, fuso, número, canal e identidade preservada.')
        novos = {**{k: v for k, v in alvo['dados'].items() if k in CORRIGE_NO_PROTOCOLO}, **d['dados']}
        pedido = {**alvo['dados'], **novos}
        checado = _protocolo_sem_ligacao(pedido)
        return {'corrige': d['corrige'], 'motivo': motivo, 'dados': {k: checado[k] for k in CORRIGE_NO_PROTOCOLO if k in checado}}
    return {'corrige': d['corrige'], 'motivo': motivo, 'dados': _dados(root, case, alvo['tipo'], d['dados'], perfil, autor, com_fonte=False)}


def _protocolo_sem_ligacao(d):
    """A correção do protocolo revalida os campos que ela pode mudar, com as mesmas regras da criação."""
    saida = {'orgao': _texto(d.get('orgao'), 'Órgão ou entidade', 300), 'data': lai._data_informada(d.get('data'), 'Data do registro').isoformat()}
    if d.get('hora') in (None, '') or d.get('fuso') in (None, ''):
        raise ValueError('Hora do registro e fuso são obrigatórios.')
    saida.update(_hora_fuso(d, 'Hora do registro'))
    if d.get('canal') not in CANAIS:
        raise ValueError('Escolha o canal do pedido.')
    saida['canal'] = d['canal']
    if d['canal'] == 'outro':
        saida['canal_outro'] = _texto(d.get('canal_outro'), 'Outro canal', 100)
    if type(d.get('identidade_preservada', False)) is not bool:
        raise ValueError('Identidade preservada: indique sim ou não.')
    saida['identidade_preservada'] = d.get('identidade_preservada', False)
    if d.get('numero') not in (None, ''):
        saida['numero'] = _texto(d['numero'], 'Número do protocolo', 100)
    return saida


def _reencaminhar(root, case, folder, original_id, antes, dados, rid, conta, quem, hoje):
    """O reencaminhamento cria o pedido novo (com a sua diligência), ligado ao original, e devolve a identidade dele. Roda sob a trava da
    pasta e depois de o registro do original ter sido conferido. O reenvio da mesma tentativa encontra o que já nasceu: os identificadores
    saem do da requisição. Se o pedido novo falha depois de a diligência nascer, a diligência é cancelada: nada fica órfão."""
    protocolo = antes['protocolo']
    _conferir_limite_de_pedidos(folder)  # antes de criar a diligência
    diligencia_original = diligencias.detalhe(root, case, antes['original']['diligencia_id'])['diligencia']
    nova_diligencia = _derivado(rid, 'diligencia')
    nova = diligencias.salvar(root, {
        'caso': case, 'requisicao_id': nova_diligencia, 'autor': quem['autor'], 'origem': None, 'acao': diligencia_original['acao'],
        'responsavel': diligencia_original['responsavel'], 'prazo': None, 'tipo': 'pedido_lai', 'destinatario': dados['novo_orgao'],
        'observacao': f'Reencaminhado por {protocolo["orgao"]}.'}, 'criar', conta)
    try:
        pedido = {'caso': case, 'requisicao_id': _derivado(rid, 'pedido'), 'autor': quem['autor'], 'diligencia_id': nova['id'],
                  **{k: protocolo[k] for k in ('esfera', 'poder', 'uf', 'municipio') if k in protocolo},
                  'orgao': dados['novo_orgao'], 'data': dados['recebido_em'], 'hora': dados.get('hora') or '00:00',
                  'fuso': dados.get('fuso') or protocolo.get('fuso') or lai.FUSO_PADRAO, 'canal': protocolo['canal'],
                  **({'canal_outro': protocolo['canal_outro']} if protocolo.get('canal_outro') else {}),
                  'identidade_preservada': protocolo.get('identidade_preservada', False),
                  'observacao': f'Reencaminhado por {protocolo["orgao"]}.'}
        if antes['original'].get('prazos_informados') and not antes['original'].get('perfil'):
            pedido['prazos_informados'] = antes['original']['prazos_informados']
        campos = {k: v for k, v in pedido.items() if k not in ('caso', 'requisicao_id', 'autor', 'observacao')}
        dados_do_pedido = _dados(root, case, 'protocolo', campos, None, quem['autor'])
        dados_do_pedido['veio_de'] = {'pedido': original_id, 'orgao': protocolo['orgao'], 'numero': protocolo.get('numero'),
                                      'sem_hora': dados.get('hora') is None}
        solicitacao = caderno._hash(caderno.com_conta({'operacao': 'lai-criar', **pedido}, caderno.conta_valida(conta)))
        criado = _criar_sob_a_trava(root, case, folder, 'L' + pedido['requisicao_id'], pedido['requisicao_id'], solicitacao, quem,
                                    dados_do_pedido, pedido['observacao'], hoje)
    except Exception:
        _cancelar_diligencia(root, case, nova, conta, quem, rid)
        raise
    return {'id': criado['id'], 'diligencia_id': nova['id']}


def _cancelar_diligencia(root, case, diligencia, conta, quem, rid) -> None:
    """Desfaz o que o reencaminhamento criou quando ele não termina: a diligência fica cancelada, com o motivo (o melhor que se pode fazer:
    uma diligência não se apaga). Uma falha aqui não esconde a que veio antes."""
    try:
        estado = diligencia['diligencia']
        diligencias.salvar(root, {
            'caso': case, 'requisicao_id': _derivado(rid, 'cancela'), 'autor': quem['autor'], 'diligencia_id': diligencia['id'],
            'anterior_sha256': diligencia['sha256'], 'acao': estado['acao'], 'responsavel': estado['responsavel'], 'prazo': None,
            'estado': 'cancelada', 'observacao': 'Cancelada: o reencaminhamento não foi registrado.'}, 'atualizar', conta)
    except Exception:  # noqa: BLE001
        pass
