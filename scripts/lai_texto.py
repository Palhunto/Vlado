"""Texto do pedido e do recurso de LAI, gerado do perfil de prazos (R-LAI-11).

O texto do pedido diz o prazo de resposta que o perfil do ente traz, com a norma e o artigo de cada prazo; sem perfil conferido
o texto não afirma número de dias (o Vlado não supõe o regulamento de um ente). O rascunho do recurso segue a estrutura que a
pesquisa sugere: o pedido original, a resposta recebida, o que falta, os fundamentos e a norma citada. É um **rascunho para a
pessoa revisar**: o Vlado não protocola, não decide se a negativa se sustenta e não afirma que o órgão descumpriu a lei; cada
fundamento é um pedido ao órgão, com a fonte (``modelos/lai/argumentos.json``). Puro: não lê apuração, não grava, sem rede.
"""
from __future__ import annotations

import json
import re

import lai

ARQUIVO = lai.BASE / 'argumentos.json'
NOTA_DO_MODELO = ('Rascunho para você revisar e adaptar. Confira no modelo da WikiLAI ou da Transparência Brasil antes de protocolar. '
                  'O Vlado não protocola o recurso e não decide se a negativa se sustenta.')
ASSUNTO_NOVO = ('O recurso não deve abordar um novo assunto: se o que você quer saber agora é outra coisa, faça um pedido novo '
                '(a CGU orienta assim).')
ROTULO_DA_RESPOSTA = {'concedida': 'Concedida', 'parcial': 'Concedida em parte', 'negada': 'Negada', 'nao_possui': 'O órgão diz não possuir a informação',
                      'reencaminhada': 'Reencaminhada a outro órgão', 'sem_resposta': 'Sem resposta'}
LIMITE_PERGUNTAS = 50
# O que a norma citada faz no fundamento: sustenta o pedido (o órgão tem o dever que o texto pede) ou é a regra que a negativa invoca (a
# norma prevê o motivo da recusa, e o texto é o argumento da pessoa, não algo que a norma garanta).
PAPEIS_DA_NORMA = ('sustenta_o_pedido', 'regra_citada_pela_negativa')


def _fonte_do_argumento(fonte, onde):
    lai._fonte(fonte, onde)
    return fonte


def carregar_argumentos(base=None) -> dict:
    """Os fundamentos por perfil e motivo, conferidos campo a campo (cada um com norma, artigo, endereço e data)."""
    dados = lai._ler((lai._base(base) / 'argumentos.json') if base is not None else ARQUIVO)
    if not isinstance(dados, dict) or dados.get('formato') != 1 or not isinstance(dados.get('perfis'), dict):
        raise lai.ErroLai('Fundamentos do recurso inválidos.')
    for perfil, bloco in dados['perfis'].items():
        motivos = bloco.get('motivos') if isinstance(bloco, dict) else None
        if not isinstance(motivos, dict):
            raise lai.ErroLai(f'Fundamentos do recurso inválidos: {perfil}.')
        for motivo, item in motivos.items():
            if not isinstance(item, dict) or not isinstance(item.get('rotulo'), str) or not isinstance(item.get('fundamentos'), list):
                raise lai.ErroLai(f'Fundamentos do recurso inválidos: {perfil}/{motivo}.')
            for fundamento in item['fundamentos']:
                if not isinstance(fundamento, dict) or not isinstance(fundamento.get('pedido'), str) or not fundamento['pedido'].strip():
                    raise lai.ErroLai(f'Fundamento sem texto: {perfil}/{motivo}.')
                if fundamento.get('papel_da_norma', 'sustenta_o_pedido') not in PAPEIS_DA_NORMA:
                    raise lai.ErroLai(f'Fundamento com papel da norma inválido: {perfil}/{motivo}.')
                _fonte_do_argumento(fundamento.get('fonte'), f'fundamento de {perfil}/{motivo}')
    return dados


def _tipo_de_dia(perfil) -> str:
    return 'dias úteis' if perfil['contagem']['tipo_dia'] == 'util' else 'dias corridos'


def prazos_do_pedido(perfil) -> list[str]:
    """As frases do pedido sobre o prazo de resposta, do perfil conferido; sem perfil, sem número de dias."""
    if not perfil or not perfil.get('conferido'):
        return ['O prazo de resposta é o previsto na norma que regula o acesso à informação neste órgão.']
    resposta = perfil['resposta']
    tipo = _tipo_de_dia(perfil)
    frase = f'O prazo de resposta previsto é de {resposta["prazo"]["dias"]} {tipo} ({lai._norma(resposta["prazo"]["fonte"])})'
    prorrogacao = resposta.get('prorrogacao')
    if prorrogacao:
        frase += (f', prorrogável por mais {prorrogacao["dias"]} {tipo}'
                  f'{" mediante justificativa expressa" if prorrogacao.get("justificativa_exigida") else ""} ({lai._norma(prorrogacao["fonte"])})')
    return [frase + '.']


def _lista(itens: list[str]) -> list[str]:
    return [f'{n}. {texto}' for n, texto in enumerate(itens, 1)]


def _md(texto) -> str:
    """Texto da pessoa numa linha de Markdown, sem virar marcação."""
    return re.sub(r'([\\`*_\[\]<>#|])', r'\\\1', ' '.join(str(texto).split()))


def _instancia(perfil, instancia_id):
    achada = next((i for i in perfil['instancias'] if i['id'] == instancia_id), None)
    if achada is None:
        raise lai.ErroLai('Escolha a instância entre as que o perfil traz.')
    return achada


def recurso(perfil, instancia_id, contexto: dict, argumentos: dict | None = None) -> dict:
    """O rascunho do recurso à instância ``instancia_id``. ``contexto``: ``orgao``, ``numero``, ``data_protocolo``, ``perguntas``
    (os textos do pedido original), ``resposta`` (``tipo``, ``motivo``, ``ciencia_em``, ``fonte`` ou ``None``) e ``janela``
    (``abre``, ``fecha``, ``estado`` da instância, se houver). Devolve o Markdown, as seções e os alertas."""
    if not perfil or not perfil.get('conferido'):
        raise lai.SemPerfil(perfil)
    instancia = _instancia(perfil, instancia_id)
    argumentos = (argumentos if argumentos is not None else carregar_argumentos()).get('perfis', {}).get(perfil['id'], {}).get('motivos', {})
    perguntas = [_md(p) for p in (contexto.get('perguntas') or [])][:LIMITE_PERGUNTAS]
    resposta = contexto.get('resposta')
    alertas = [{'codigo': 'assunto_novo', 'nivel': 'info', 'texto': ASSUNTO_NOVO}]
    janela = contexto.get('janela') or {}
    if janela.get('estado') == 'perdida':
        alertas.append({'codigo': 'prazo_de_recurso_perdido', 'nivel': 'atencao', 'pode_duplicar': True,
                        'texto': (perfil.get('recurso_perdido') or {}).get('texto') or 'Prazo de recurso perdido; consulte o regulamento do ente.'})
    if resposta is None:
        alertas.append({'codigo': 'sem_resposta_registrada', 'nivel': 'atencao',
                        'texto': 'Não há resposta registrada neste pedido: o recurso por falta de resposta descreve o silêncio do órgão.'})
    elif resposta['tipo'] == 'concedida':
        alertas.append({'codigo': 'resposta_concedida', 'nivel': 'info',
                        'texto': 'A resposta registrada foi concedida: confira se falta alguma informação antes de recorrer.'})
    nome = _md(instancia['nome'])
    cabeca = [f'# Recurso: {nome}', '']
    if janela.get('abre') and janela.get('fecha'):
        cabeca += [f'**Prazo para recorrer:** de {lai._br(janela["abre"])} a {lai._br(janela["fecha"])} '
                   f'({lai._norma(instancia["recorrer"]["fonte"])}).', '']
    else:
        cabeca += [f'**Prazo para recorrer:** {instancia["recorrer"]["dias"]} dias da ciência da resposta ({lai._norma(instancia["recorrer"]["fonte"])}).', '']
    pedido = [f'## 1. O pedido original', '',
              f'Pedido {"nº " + _md(contexto["numero"]) + " " if contexto.get("numero") else ""}registrado em '
              f'{lai._br(contexto["data_protocolo"]) if contexto.get("data_protocolo") else "[data]"} no órgão {_md(contexto.get("orgao") or "[órgão]")}.', '']
    pedido += _lista(perguntas) if perguntas else ['[Cole aqui as perguntas do pedido original.]']
    recebida = ['', '## 2. A resposta recebida', '']
    if resposta is None:
        recebida += ['Até a data deste recurso o órgão não respondeu ao pedido. [Confirme a data e o canal.]']
        motivo_alegado = None
    else:
        recebida += [f'- **Resposta:** {ROTULO_DA_RESPOSTA.get(resposta["tipo"], resposta["tipo"])}.']
        if resposta.get('ciencia_em'):
            recebida += [f'- **Ciência em:** {lai._br(resposta["ciencia_em"])}.']
        motivo_alegado = resposta.get('motivo')
        if motivo_alegado:
            rotulo = (argumentos.get(motivo_alegado) or {}).get('rotulo') or motivo_alegado
            recebida += [f'- **Motivo alegado:** {_md(rotulo)}.']
        if resposta.get('fonte'):
            recebida += [f'- **Registro no caderno:** {resposta["fonte"]["registro_id"]} (recebida em {lai._br(resposta["fonte"]["recebida_em"])}).']
    falta = ['', '## 3. O que falta', '']
    falta += (['Marque as informações pedidas que não foram entregues, ou foram entregues de forma incompleta:', ''] + [f'- [ ] {p}' for p in perguntas]
              if perguntas else ['[Liste as informações pedidas que não foram entregues.]'])
    fundamentos = ['', '## 4. Fundamentos do recurso (rascunho: revise)', '']
    citadas = [(f'Prazo para recorrer à instância', instancia['recorrer']['fonte'])]
    item = argumentos.get(motivo_alegado) if motivo_alegado else None
    if resposta is None:
        fundamentos += ['O órgão não respondeu no prazo previsto. Pede-se a resposta ao pedido original.']
        citadas.append(('Prazo de resposta', perfil['resposta']['prazo']['fonte']))
    elif item and item['fundamentos']:
        for fundamento in item['fundamentos']:
            invocada = fundamento.get('papel_da_norma') == 'regra_citada_pela_negativa'
            fundamentos += [f'- {fundamento["pedido"]} ({"regra citada pela negativa: " if invocada else ""}{lai._norma(fundamento["fonte"])})']
            citadas.append(('Fundamento', fundamento['fonte']))
    else:
        fundamentos += ['[Explique por que a informação pode ser entregue e cite a norma que sustenta o seu pedido. '
                        'O Vlado não traz um fundamento conferido para este caso.]']
    fim = ['', '## 5. Norma citada', '']
    vistos = set()
    for rotulo, fonte in citadas:
        chave = (fonte['norma'], fonte['artigo'])
        if chave not in vistos:
            vistos.add(chave)
            fim += [f'- {rotulo}: {lai._norma(fonte)} ({fonte["url"]})']
    fim += ['', 'Atenciosamente,', '', '[nome, veículo e contato de quem recorre]', '']
    return {'instancia': {'id': instancia['id'], 'nome': instancia['nome'], 'recorrer_dias': instancia['recorrer']['dias']},
            'markdown': '\n'.join(cabeca + pedido + recebida + falta + fundamentos + fim), 'alertas': alertas, 'nota': NOTA_DO_MODELO,
            'fundamentos_conferidos': bool(item and item['fundamentos']),
            'secoes': ['O pedido original', 'A resposta recebida', 'O que falta', 'Fundamentos do recurso', 'Norma citada']}
