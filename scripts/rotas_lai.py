"""Operações da Mesa para os pedidos de LAI: perfis de prazos, prévia do cálculo, protocolo, linha do tempo e registros.

Cada operação chega como ``POST /api/<operacao>`` depois de o servidor conferir sessão, CSRF, origem e papel. Todas resolvem pela
apuração (``caso``), como manda a matriz: leitura para quem lê (dono, editor, repórter e leitor), escrita para quem trabalha (dono,
editor e repórter). Aqui ficam só a lista branca dos campos de cada pedido e o despacho; as regras estão em ``lai.py`` (o motor de
prazos, puro) e em ``lai_registro.py`` (o pedido e a linha do tempo).

``lai-texto-recurso`` devolve o rascunho do recurso (do perfil conferido do pedido, para a pessoa revisar) e ``lai-duplicar`` refaz um
pedido que perdeu o prazo de recurso, ligado ao antigo.

``lai-perfis`` e ``lai-calcular`` recebem o ``caso`` só para a autorização e **não leem nem gravam nada em ``casos/``**: o primeiro
devolve os perfis conferidos e a tabela de feriados (dados do projeto, em ``modelos/lai/``) e o segundo calcula uma prévia com o que
o formulário já tem, sem gravar. O Vlado calcula e avisa; nada é protocolado nem enviado. Sem chamada de modelo e sem rede.
"""
import re

import comum
import lai
import lai_registro
import lixeira
from rotas_evidencia import _caso

LEITURA = ('lai-perfis', 'lai-calcular', 'lai-listar', 'lai-detalhe', 'lai-texto-recurso')
SALVAR = ('lai-criar', 'lai-evento', 'lai-duplicar')
OPERACOES = LEITURA + SALVAR
# Os poderes que não têm perfil padrão (LAI, art. 18): cada um regula os recursos no seu âmbito.
SEM_PERFIL_PADRAO = ('legislativo', 'judiciario', 'ministerio_publico', 'tribunal_de_contas')

_CAMPOS = {
    'lai-perfis': {'caso'},
    'lai-calcular': {'caso', 'esfera', 'poder', 'uf', 'municipio', 'orgao', 'data', 'hora', 'fuso', 'prazos_informados', 'autor'},
    'lai-listar': {'caso'},
    'lai-detalhe': {'caso', 'id'},
    'lai-texto-recurso': lai_registro.CAMPOS_DO_TEXTO,
}


def _autorizado(case, casos):
    """O caso do pedido, só na forma e no alcance da conta: as duas leituras que não abrem a apuração não a tocam."""
    if not isinstance(case, str) or not re.fullmatch(lixeira.ID_CASO, case):
        raise ValueError('Selecione uma apuração para os pedidos de LAI.')
    if casos is not None and case not in casos:
        raise ValueError('Apuração não liberada para esta conta.')
    return case


def _campos(operation, data):
    if set(data) - _CAMPOS[operation]:
        raise ValueError('Campos inválidos no pedido de LAI.')


def _regra(campo, dias, fonte, **extra):
    """Uma regra do perfil. Só perfil conferido chega aqui pela rota; os prazos informados pela pessoa trariam ``informada_em``."""
    datada = {'conferida_em': fonte['conferida_em']} if 'conferida_em' in fonte else {'informada_em': fonte['informada_em']}
    return {'campo': campo, 'dias': dias, 'norma': fonte['norma'], 'artigo': fonte['artigo'], 'url': fonte['url'], **datada, **extra}


def regras_do_perfil(perfil: dict) -> list[dict]:
    """"Ver as regras": cada campo do perfil com a norma, o artigo, o endereço e a data de conferência, em ordem de leitura."""
    contagem, resposta, omissao = perfil['contagem'], perfil['resposta'], perfil.get('omissao')
    regras = [_regra('resposta', resposta['prazo']['dias'], resposta['prazo']['fonte'])]
    if resposta.get('prorrogacao'):
        regras.append(_regra('prorrogacao', resposta['prorrogacao']['dias'], resposta['prorrogacao']['fonte'],
                             justificativa_exigida=resposta['prorrogacao'].get('justificativa_exigida', False)))
        if resposta['prorrogacao'].get('antes_do_fim_do_prazo'):
            regras.append(_regra('prorrogacao_antes_do_fim_do_prazo', None, resposta['prorrogacao']['antes_do_fim_do_prazo']))
    corte = contagem['data_base'].get('corte')
    if corte:
        regras.append(_regra('corte_de_hora', None, corte['fonte'], hora=corte['hora'], fuso=corte['fuso'],
                             nota='regra da CGU em material de capacitação, não em norma'
                             if 'não norma' in corte['fonte']['norma'] else None))
    regras.append(_regra('vencimento_em_dia_sem_expediente', None, contagem['vencimento_sem_expediente']['fonte']))
    parciais = contagem['calendario'].get('parciais')
    if parciais and parciais.get('fonte'):
        regras.append(_regra('dias_de_expediente_parcial', None, parciais['fonte'], abre_depois=parciais.get('abre_depois'),
                             fecha_cedo=parciais.get('fecha_cedo'), nota=parciais.get('nota')))
    if omissao:
        for campo in ('abre_apos', 'prazo', 'decide'):
            regras.append(_regra(f'reclamacao_{campo}', omissao[campo]['dias'], omissao[campo]['fonte'], autoridade=omissao['autoridade']))
    for instancia in perfil['instancias']:
        regras.append(_regra(f'{instancia["id"]}_recorrer', instancia['recorrer']['dias'], instancia['recorrer']['fonte'], instancia=instancia['nome']))
        if instancia.get('decidir'):
            regras.append(_regra(f'{instancia["id"]}_decidir', instancia['decidir']['dias'], instancia['decidir']['fonte'],
                                 instancia=instancia['nome'], decisao_conta_de=instancia.get('decisao_conta_de')))
        elif instancia.get('sem_data'):
            regras.append(_regra(f'{instancia["id"]}_decisao_sem_data', None, instancia['sem_data']['fonte'], instancia=instancia['nome'],
                                 texto=instancia['sem_data']['texto']))
        if instancia.get('pratica_declarada'):
            regras.append(_regra(f'{instancia["id"]}_pratica_declarada', instancia['pratica_declarada']['dias'],
                                 instancia['pratica_declarada']['fonte'], instancia=instancia['nome'], texto=instancia['pratica_declarada']['texto']))
    return regras


def _perfis():
    perfis = []
    for resumo in lai.listar_perfis():
        perfil = lai.carregar_perfil(resumo['id'], resumo['versao'])
        perfis.append({**resumo, 'normas': perfil['normas'], 'regras': regras_do_perfil(perfil), 'contagem': {
            'tipo_dia': perfil['contagem']['tipo_dia'], 'inicio': perfil['contagem']['inicio']},
            'conferido_em': perfil['conferido_em'], 'origem_da_conferencia': perfil['origem_da_conferencia']})
    feriados = lai.carregar_feriados()
    return {'perfis': perfis, 'feriados': {
        'nacionais': feriados['nacionais'], 'pontos_facultativos_federais': feriados.get('pontos_facultativos_federais') or {}},
        'poderes_sem_perfil_padrao': list(SEM_PERFIL_PADRAO)}


def _calcular(data, conta):
    """A prévia do protocolo: o perfil que cobre o ente (ou os prazos que a pessoa informou) e o que dá para calcular. Não grava."""
    ente = lai_registro._ente(data)
    resumo = lai_registro._perfil_do_ente(ente)
    informados = data.get('prazos_informados')
    if resumo:
        if informados is not None:
            raise ValueError('Este ente tem perfil de prazos conferido: os prazos informados pela pessoa não se aplicam.')
        perfil = lai.carregar_perfil(resumo['id'])
    elif informados is not None:
        quem = (conta or {}).get('nome') or data.get('autor')
        perfil = lai.perfil_informado(informados, {**ente, 'nome': data.get('orgao') or 'Ente informado pela pessoa'}, quem or 'a pessoa',
                                      lai_registro._hoje())
    else:
        return {'estado': 'sem_perfil', 'perfil': None, 'calculo': None, 'ente': ente,
                'poder_sem_perfil_padrao': ente['poder'] in SEM_PERFIL_PADRAO}
    marca = {'id': perfil['id'], 'versao': perfil['versao'], 'conferido': perfil['conferido'], 'informado_por': perfil.get('informado_por'),
             'sha256': lai.hash_do_perfil(perfil)}
    if not data.get('data'):
        return {'estado': 'incompleto', 'perfil': marca, 'calculo': None, 'ente': ente, 'falta': ['data']}
    protocolo = {k: data.get(k) for k in ('data', 'hora', 'fuso')}
    calculo = lai.calcular(perfil, lai.montar_calendario(perfil, lai.carregar_feriados()), protocolo)
    return {'estado': calculo['estado'], 'perfil': marca, 'calculo': calculo, 'ente': ente}


def executar(root, operation, data, conta=None, casos=None):
    """Despacha uma operação da LAI. ``casos`` é None para o operador do modo local (todas as apurações)."""
    with comum.pedido():
        return _executar(root, operation, data, conta, casos)


def _executar(root, operation, data, conta=None, casos=None):
    if operation not in OPERACOES or not isinstance(data, dict):
        raise ValueError('Operação de LAI desconhecida.')
    if operation == 'lai-perfis':
        _campos(operation, data)
        _autorizado(data.get('caso'), casos)
        return _perfis()
    if operation == 'lai-calcular':
        _campos(operation, data)
        _autorizado(data.get('caso'), casos)
        return _calcular(data, conta)
    case = _caso(root, data.get('caso'), casos)
    if operation == 'lai-listar':
        _campos(operation, data)
        return lai_registro.listar(root, case)
    if operation == 'lai-detalhe':
        _campos(operation, data)
        return lai_registro.detalhe(root, case, data.get('id'))
    if operation == 'lai-texto-recurso':
        return lai_registro.texto_recurso(root, data)
    if operation == 'lai-criar':
        return lai_registro.criar(root, data, conta)
    if operation == 'lai-duplicar':
        return lai_registro.duplicar(root, data, conta)
    return lai_registro.evento(root, data, conta)
