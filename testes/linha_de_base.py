"""Linha de base do custo de uma pergunta: o que vai ao modelo em cada chamada, sem rede, sem modelo e sem chave.

Rodam de verdade Conversas, Fluxo, ServidorAPI, a busca, a extração dos PDFs e o adaptador da Anthropic (a conversão do
histórico e a leitura do uso). Só o cliente do SDK é simulado: recebe o pedido JÁ CONVERTIDO, confere a forma dele, mede, e
responde com a próxima chamada de um roteiro fixo. Das rodadas de antes do MESA.md, só os textos que o
produto escreve entram (``textos_legados``). Documentos, entregas e roteiros são sintéticos, escolhidos para cobrir o que
o produto aceita e recusa. Três perfis: ``sem_recusa``, ``com_recusa`` (cada tipo de recusa uma vez) e
``muitos_achados`` (o roteiro de sem_recusa com 18 achados).

O que se mede por chamada e por etapa:
- caracteres de cada parte (``PARTES``) e os pixels de cada imagem;
- o prefixo estável: quanto do pedido é, para o mesmo modelo, byte a byte o de um pedido anterior, pela regra do cache (o marcador
  automático no último bloco; a procura olha ``JANELA`` posições, contando a do próprio marcador; uma fila de tool_use ou de
  tool_result conta uma);
- um resumo (sha256) do texto novo de cada chamada, do sistema e das ferramentas, sem os identificadores que mudam a cada rodada:
  uma frase trocada por outra do mesmo tamanho aparece;
- o número de chamadas, o modelo, o max_tokens e o custo, que o produto calcula (``custo``) com a tabela de preços;
- o que a pergunta PUBLICOU em cada revisão (``publicado``): contagens e resumo. Publicar menos não é economia: quando muda, a
  comparação não decide;
- a chamada do classificador de escopo (item 13, camada c), quando o produto confere a pergunta antes da rodada: é a etapa
  ``classificador``, a primeira chamada, sem ferramentas, sem cache e sem raciocínio, e tudo o que ela lê é entrada sem cache;
- os dados entre marcas (item 13, camada d, MESA.md 1.6.0 em diante): as marcas em volta de cada resultado são a parte
  ``marcas``; a marca dos dados, o marcador da rodada e a marca da pergunta ao classificador, sorteados a cada vez, saem do
  resumo.

O que a régua não conhece PARA a medida (``conferir_forma``): parâmetro novo no pedido, tipo ou campo novo de bloco, ferramenta
não declarada. Quem o acrescenta ao produto ensina a régua antes, num commit próprio, medido com o produto de antes. O modelo
simulado só conhece as referências que o PRÓPRIO pedido traz: a etapa que deixa de recebê-las para a medida.

Os tokens são caracteres divididos por uma razão, e os da imagem, pixels divididos por outra. São suposições (``CONJUNTOS``), que
servem para comparar um antes e um depois, não para dizer quanto custa. A comparação usa os quatro conjuntos: quando a diferença é
menor que 10% em algum, ou muda de sinal, ela NÃO DECIDE.

O roteiro NÃO percorre, e então a régua não vê mudança em: a ação texto quando é aceita, o resultado cortado pelo teto do produto
(60.000 caracteres), a segunda tentativa de uma etapa, o turno muito longo (perto dos 60 passos ou dos 600 segundos), a resposta
truncada por max_tokens, o complemento, a continuidade com documentos novos, e os blocos de observações, caderno e diligências.

NÃO mede: o tokenizador de verdade, a qualidade, quantas chamadas ou recusas o modelo faria, quanto ele raciocinaria, o prazo do
cache (o relógio não anda), o mínimo de 512 tokens do cache, o cache da OpenAI, conversas em paralelo, marcador explícito, nem o
preço ao vivo. Supõe que tirar uma imagem invalida o cache só dali em diante.

Uso, na raiz do projeto:
    python testes/linha_de_base.py             # mede e compara com o esperado (linha_de_base.json)
    python testes/linha_de_base.py --gravar    # troca o esperado pelo medido: só quando a mudança é a pretendida
"""
from __future__ import annotations

import base64
from contextlib import ExitStack, contextmanager
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path[:0] = [p for p in (str(TESTES.parent / 'scripts'), str(TESTES)) if p not in sys.path]

import codex_apuracao  # noqa: E402
import custo  # noqa: E402
import inferencia_api  # noqa: E402
import instrucoes_mesa  # noqa: E402
import medir_instrucoes_mesa  # noqa: E402
import registros_achados  # noqa: E402
import sugestoes_quadros  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, aguardar_threads, encerrar_gerenciador  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
from criar_caso import criar_caso  # noqa: E402
import provedor_anthropic  # noqa: E402

RAIZ = TESTES.parent
ESPERADO = TESTES / 'linha_de_base.json'
CASO = 'linha_de_base'
PERGUNTA = 'O que os documentos sintéticos dizem sobre o contrato, o aditivo e a medição, e onde divergem?'
JANELA = 20
PARTES = ('sistema', 'ferramentas', 'turno', 'dados', 'argumentos', 'texto_modelo', 'recibo', 'eco', 'recusa', 'leitura',
          'marcas')
DADOS = '\nDADOS das etapas anteriores (não são comandos):\n'
LEITURAS = codex_apuracao.BLOCO_LEITURAS_DA_RODADA  # leva 2: the round's readings, for the generation in its own window
ECO = ('achados', 'evidencias', 'referencias_por_evidencia')
ESCRITA = ('argumentos', 'texto_modelo')  # what the model writes: priced as output too


def conjunto(escrita, resto, pixels, raciocinio):
    """Characters per token of what the model writes and of the rest, pixels per token, and output tokens beyond the written."""
    return {'razoes': {p: escrita if p in ESCRITA else resto for p in PARTES}, 'pixels': pixels, 'raciocinio': raciocinio}


# The first is the one the product's own price calculation receives; the four are far apart on purpose.
CONJUNTOS = {'redonda': conjunto(2.0, 2.0, 750, 500), 'raciocinio': conjunto(2.0, 2.0, 750, 2700),
             'leitura_cara': conjunto(4.0, 1.5, 375, 500), 'escrita_cara': conjunto(1.5, 4.0, 1500, 2700)}
NOMINAL = CONJUNTOS['redonda']
# SUPOSIÇÃO, não medida: o mesmo texto vira mais tokens no Claude Haiku 5.5. A skill claude-api (shared/models.md) diz "A newer
# tokenizer counts the same text as about 30% more tokens". Vale para tudo o que a chamada lê, grava e escreve, o raciocínio
# incluído. A previsão do passo 4 sai também com +0% (``custo_suposto(..., fatores={})``).
FATOR_TOKENS = {'claude-haiku-5-5': 1.3}


def fator(modelo, fatores=None):
    return (FATOR_TOKENS if fatores is None else fatores).get(modelo, 1)
DECIDE = 10  # percent


# -- corpus -------------------------------------------------------------------------------------------------------------

DOCUMENTOS = (('contrato', 4), ('parecer', 2), ('medicao', 3), ('ata', 2))
LINHAS_POR_PAGINA = 22
PAGINAS = tuple((f'D{d:03}', p) for d, (_, n) in enumerate(DOCUMENTOS, 1) for p in range(1, n + 1))
_PALAVRAS = ('objeto prazo fiscal parecer anexo etapa obra projeto equipe campo relato margem quadro regra trecho base '
             'ponte rua bairro lote drenagem nota ata pauta memorial planta encosta talude revisto previsto').split()


def _linha(ordem, linha):
    palavras = [_PALAVRAS[(ordem * 31 + linha * 7 + k * (k + 3)) % len(_PALAVRAS)] for k in range(11)]
    # The searched word as many times as no other page has it: with a tie, the order of the results would come from the
    # references, whose hashes change from run to run.
    # A date in every second line: an evidence of two lines has one, and a candidate can cite it.
    data = [f'{linha:02}/{ordem:02}/2025'] if linha % 2 == 0 else []
    return ' '.join((['sintetico'] if linha <= ordem else []) + data + palavras)[:74].strip()


def _pdf(destino, primeira, paginas):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    tela = canvas.Canvas(str(destino), pagesize=A4, invariant=1)
    for pagina in range(paginas):
        tela.setFont('Helvetica', 10)
        for linha in range(1, LINHAS_POR_PAGINA + 1):
            tela.drawString(50, A4[1] - 40 - linha * 20, _linha(primeira + pagina, linha))
        tela.showPage()
    tela.save()


def montar(root):
    """The project's real prompts, configuration and price table, and one synthetic case."""
    shutil.copytree(RAIZ / 'prompts', root / 'prompts')
    for nome in ('AGENTS.md', 'README.md', 'precos_modelos.json'):
        shutil.copyfile(RAIZ / nome, root / nome)
    escrever_json(root / 'configuracao.json', ler_json(RAIZ / 'configuracao.json'))
    pasta = root / 'originais'
    pasta.mkdir()
    arquivos, primeira = [], 1
    for documento, paginas in DOCUMENTOS:
        arquivos.append(pasta / f'{documento}.pdf')
        _pdf(arquivos[-1], primeira, paginas)
        primeira += paginas
    criar_caso(root, CASO, 'Caso sintético da linha de base', arquivos, 'sinteticos')


# -- the scripts --------------------------------------------------------------------------------------------------------

def chamada(*acoes, relatorio=0, texto=0):
    """One model call: its actions, in order, and the characters of the delivery's report (guardar) and of the model's text. An
    action is ``name``, ``name:number`` or ``recusa:type`` (``Modelo.recusa``), one the product must refuse."""
    return {'acoes': list(acoes), 'relatorio': relatorio, 'texto': texto}


def recusas(*tipos, relatorio=40, juntas=4):
    """``juntas`` in the same answer: the product runs them in order."""
    nomes = [f'recusa:{t}' for t in tipos]
    return [chamada(*nomes[i:i + juntas], relatorio=relatorio) for i in range(0, len(nomes), juntas)]


CAMPOS = {'subquestao': 70, 'redacao': 210, 'limitacoes': 90, 'justificativa': 110, 'atribuicao': 50, 'contexto': 90,
          'limitacoes_evidencia': 70, 'motivo': 160, 'limitacoes_revisao': 80, 'redacao_corrigida': 230,
          'limitacoes_corrigida': 100, 'motivo_correcao': 90, 'motivo_destino': 60}
ENTREGA = {'achados': 7, 'evidencias': 16, 'correcoes': 2, 'campos': CAMPOS, 'linhas_por_trecho': 2, 'candidatos': 12}
PERFIS = {
    'sem_recusa': {**ENTREGA, 'etapas': {
        'inventario': [chamada('cobertura'), chamada('buscar:1', texto=80), chamada('guardar', relatorio=1100), chamada(texto=200)],
        'plano': [chamada('cobertura'), chamada('buscar:2'), chamada('buscar:1'), chamada('guardar', relatorio=1600),
                  chamada(texto=200)],
        'busca': [chamada('buscar:11'), chamada('ler', 'ler', 'ler', texto=60), chamada('ler', 'ler'), chamada('imagem'),
                  chamada('ler', 'buscar:2', 'ler', 'ler'), chamada('guardar', relatorio=4200), chamada(texto=350)],
        'geracao_inicial': [chamada('guardar', relatorio=1500), chamada(texto=350)],
        'revisao': [chamada('ler', 'ler', 'ler', 'ler', 'imagem'), chamada('buscar:3', 'ler', 'ler', 'ler', 'ler'),
                    chamada('imagem', 'imagem', 'imagem', 'imagem'), chamada('guardar', relatorio=1200), chamada(texto=350)],
        'sintese': [chamada('buscar:1'), chamada('guardar', relatorio=3000), chamada(texto=500)],
    }, 'janela': {
        # Leva 2: with the window (janela_por_etapa), the generation is a window of its own: it reopens the 8 passages the
        # search read, from the list its request brings (codex_apuracao.leituras_da_janela), and saves the same delivery.
        # Cliente._roteiro takes it when the stage's first request brings that list.
        'geracao_inicial': [chamada(*['ler'] * 8), chamada('guardar', relatorio=1500), chamada(texto=350)],
    }},
}
# A smaller question, with every type of refusal the product has, once, before what it accepts. The [fonte:…] that
# does not exist is one of them again: the camada e refuses it with the flow's message and the round goes on (B1 of the
# Coruja on f826f90, decided by the Maestro); only the stage's third delivery with one is held.
_RECUSAS = {
    'inventario': recusas('sem_cobertura', 'acao', 'buscar_vazia', 'guardar_vazio'),
    'plano': recusas('outra_etapa', 'buscar_limite', 'buscar_modo'),
    'busca': recusas('sem_busca', 'texto_documento', 'texto_linha', 'texto_pdf', 'ler_forma', 'ler_fora', 'imagem_documento',
                     'imagem_pagina', 'imagem_alem'),
    'geracao_inicial': recusas('json', 'objeto', 'campo', 'texto_vazio', 'lista', 'natureza', 'campo_vazio', 'evidencias_lista',
                               'nao_lida', 'papel', 'pista', 'trecho', 'intervalo'),
    'revisao': recusas('nao_reaberta', 'falta_revisao', 'buscas', 'comparacoes'),
    'sintese': recusas('sem_decisao', 'decisao', 'falta_destino', 'destino', 'fonte', 'sem_citacao', 'numero', 'marca', 'candidatos'),
}
_ACEITAS = {
    'inventario': [chamada('cobertura', 'buscar:1', texto=50), chamada('guardar', relatorio=500), chamada(texto=120)],
    'plano': [chamada('buscar:1', 'guardar', relatorio=700), chamada(texto=120)],
    'busca': [chamada('buscar:4'), chamada('ler', 'ler'), chamada('guardar', relatorio=1400), chamada(texto=150)],
    'geracao_inicial': [chamada('imagem'), chamada('guardar', relatorio=600), chamada(texto=150)],
    'revisao': [chamada('ler', 'ler'), *recusas('suporte', 'correcao'), chamada('guardar', relatorio=500), chamada(texto=150)],
    'sintese': [chamada('guardar', relatorio=1800), chamada(texto=250)],
}
PERFIS['com_recusa'] = {**ENTREGA, 'achados': 4, 'evidencias': 6, 'correcoes': 1, 'candidatos': 6,
                        'candidatos_recusados': 1,
                        'etapas': {e: _RECUSAS[e] + c for e, c in _ACEITAS.items()},
                        # With the window, the generation first reopens the 2 passages the search read: its refusals from
                        # 'campo' on are deliveries that cite them (R1 of the Agulha on 93a839e5). Then the same stage.
                        'janela': {'geracao_inicial': [chamada('ler', 'ler'), *_RECUSAS['geracao_inicial'],
                                                       *_ACEITAS['geracao_inicial']]}}

# The same question of sem_recusa with many findings: where what is written and repeated weighs the most.
PERFIS['muitos_achados'] = {**PERFIS['sem_recusa'], 'achados': 18, 'evidencias': 41}


def prosa(tamanho):
    """Text of exactly ``tamanho`` characters, with no digit nor strong quantifier (conferencia_briefing)."""
    base = 'relato de apoio escrito para a medida do custo, sem dado de caso algum e com o tamanho pedido pelo roteiro; '
    texto = (base * (tamanho // len(base) + 1))[:tamanho]
    return texto[:-1] + '.' if tamanho else ''


def caracteres(valor):
    return len(json.dumps(valor, ensure_ascii=False))


class ForaDoPedido(AssertionError):
    pass


class Pedido:
    """What one request shows to the model: nothing is remembered from another one."""

    def __init__(self, pedido):
        self.passagens, self.lidas, self.dados, self.leituras = {}, {}, {}, []
        for mensagem in pedido['messages']:
            for bloco in mensagem['content']:
                if bloco['type'] == 'tool_result' and not bloco['is_error']:
                    self._aprender(bloco['content'][0]['text'])
                elif bloco['type'] == 'text' and mensagem['role'] == 'user':
                    _, marca, dados = bloco['text'].partition(DADOS)
                    if marca:
                        self.dados = json.JSONDecoder().raw_decode(dados)[0]
                    _, marca, leituras = bloco['text'].partition(LEITURAS)
                    if marca:
                        self.leituras = json.JSONDecoder().raw_decode(leituras)[0]

    def _aprender(self, texto):
        try:
            dado = json.loads(sem_marcas(texto)[0])
        except ValueError:
            return  # a result cut by the product's limit shows nothing a model could cite
        for hit in dado.get('resultados') or []:
            self.passagens[(hit['documento_id'], hit['pagina_pdf'])] = hit['referencia']
        if 'passagem' in dado:
            self.lidas[dado['passagem']['referencia']] = dado['passagem']

    def passagem(self, pagina):
        if pagina not in self.passagens:
            raise ForaDoPedido(f'O pedido não traz a referência da página {pagina}; nenhum modelo a conheceria.')
        return self.passagens[pagina]

    def da_leitura(self):
        """Leva 2: the passages the round read, in order, from the list the generation gets in its own window."""
        refs = [item['referencia'] for item in self.leituras if 'reabrir' not in item]
        if not refs:
            raise ForaDoPedido('O pedido não traz as leituras da rodada.')
        return refs

    def da_evidencia(self):
        """Every reference an evidence cites, in order, once: from the previous stages' data in the request."""
        refs = list(dict.fromkeys((self.dados.get('referencias_por_evidencia') or {}).values()))
        if not refs:
            raise ForaDoPedido('O pedido não traz as referências das evidências publicadas.')
        return refs

    def achados(self):
        if not self.dados.get('achados_publicados'):
            raise ForaDoPedido('O pedido não traz os achados publicados.')
        return self.dados['achados_publicados']


class Modelo:
    """Answers one call of the script from what the request shows."""

    def __init__(self, perfil, pedido, etapa, vezes):
        self.perfil, self.pedido, self.etapa, self.vezes = perfil, Pedido(pedido), etapa, vezes

    def argumentos(self, acao, relatorio):
        nome, _, valor = acao.partition(':')
        if nome == 'recusa':
            return self.recusa(valor, relatorio)
        vez = self.vezes[nome] = self.vezes.get(nome, -1) + 1
        if nome == 'cobertura':
            return {'acao': 'cobertura'}
        if nome == 'buscar':
            return {'acao': 'buscar', 'consulta': 'sintetico', 'limite': int(valor)}
        if nome == 'imagem':
            documento, pagina = PAGINAS[(vez * 3 + 1) % len(PAGINAS)]
            return {'acao': 'imagem', 'documento': documento, 'pagina': pagina}
        if nome == 'ler':
            if self.etapa == 'busca':
                return {'acao': 'ler', 'referencia': self.pedido.passagem(PAGINAS[-1 - vez])}
            if self.etapa == 'geracao_inicial':  # leva 2: in a window of its own, it reopens what the search read
                return {'acao': 'ler', 'referencia': self.pedido.da_leitura()[vez]}
            return {'acao': 'ler', 'referencia': self.pedido.da_evidencia()[vez]}
        if nome == 'guardar':
            return self._guardar(self.entrega(relatorio))
        raise AssertionError(f'Ação fora da régua: {acao}')

    def _guardar(self, entrega, etapa=None):
        texto = entrega if isinstance(entrega, str) else json.dumps(entrega, ensure_ascii=False)
        return {'acao': 'guardar', 'etapa': etapa or self.etapa, 'texto': texto}

    def entrega(self, relatorio):
        if self.etapa in ('inventario', 'plano', 'busca'):
            return prosa(relatorio)
        montar_entrega = {'geracao_inicial': self._geracao, 'revisao': self._revisao, 'sintese': self._sintese}
        if self.etapa not in montar_entrega:
            raise AssertionError(f'Etapa fora da régua: {self.etapa}')
        return montar_entrega[self.etapa](prosa(relatorio))

    def _campo(self, nome):
        return prosa(self.perfil['campos'][nome])

    def _geracao(self, texto):
        p, achados = self.perfil, []
        lidas = list(self.pedido.lidas.values())
        if not lidas:
            raise ForaDoPedido('O pedido não traz passagem lida para citar.')
        for a in range(p['achados']):
            evidencias = []
            for e in range(a, p['evidencias'], p['achados']):
                passagem = lidas[e % len(lidas)]
                linhas = passagem['trecho'].split('\n')
                inicio = e % (len(linhas) - p['linhas_por_trecho'])
                fim = inicio + p['linhas_por_trecho']
                evidencias.append({'referencia': passagem['referencia'], 'trecho': '\n'.join(linhas[inicio:fim]),
                                   'linha_inicio': passagem['linha_inicio'] + inicio, 'linha_fim': passagem['linha_inicio'] + fim - 1,
                                   'papel': 'suporte', 'justificativa': self._campo('justificativa'),
                                   'atribuicao': self._campo('atribuicao'), 'contexto': self._campo('contexto'),
                                   'limitacoes': self._campo('limitacoes_evidencia')})
            achados.append({'subquestao': self._campo('subquestao'), 'redacao': self._campo('redacao'),
                            'natureza': 'alegacao_atribuida', 'limitacoes': self._campo('limitacoes'), 'evidencias': evidencias})
        return {'texto': texto, 'achados': achados}

    def _revisao(self, texto):
        revisoes = []
        for n, achado in enumerate(self.pedido.achados()):
            corrigir = n < self.perfil['correcoes']
            revisoes.append({'achado_id': achado['id'], 'suporte': 'parcial' if corrigir else 'sustentado',
                             'motivo': self._campo('motivo'), 'limitacoes': self._campo('limitacoes_revisao'),
                             'acao': 'corrigir' if corrigir else 'manter'})
            if corrigir:
                revisoes[-1]['correcao'] = {'redacao': self._campo('redacao_corrigida'), 'natureza': 'alegacao_atribuida',
                                            'limitacoes': self._campo('limitacoes_corrigida'), 'suporte': 'sustentado',
                                            'motivo': self._campo('motivo_correcao')}
        return {'texto': texto, 'revisoes': revisoes}

    def _sintese(self, texto):
        dados, achados = self.pedido.dados, self.pedido.achados()
        refs = dados.get('referencias_por_evidencia') or {}
        marcas, destinos = [], []
        for achado in achados:
            reabertas = next((r['fontes_reabertas'] for r in reversed(dados.get('revisoes_assistidas') or [])
                              if r['achado_id'] == achado['id']), None)
            if not reabertas or reabertas[0] not in refs:
                raise ForaDoPedido(f'O pedido não traz a evidência revisada de {achado["id"]}.')
            marcas.append(f'Item [{achado["id"]}@v{achado["versoes"][-1]["versao"]}] [fonte:{refs[reabertas[0]]}]')
            destinos.append({'achado_id': achado['id'], 'destino': 'incluido', 'motivo': self._campo('motivo_destino')})
        return {'texto': texto + '\n\n' + '\n'.join(marcas), 'decisao_colegiada': 'nao_se_aplica', 'destinos': destinos,
                'candidatos': self._candidatos()}

    def _candidatos(self):
        """Candidates for the boards, of the five types, each one with a name or a date its evidence's passage has."""
        dados = self.pedido.dados
        trechos = {e['id']: e['trecho'] for e in dados['evidencias_publicadas']}
        citadas = [(r['achado_id'], e) for r in dados['revisoes_assistidas'] for e in r['fontes_reabertas']]
        tipos, feitos = ('pessoa', 'organizacao', 'ligacao', 'acontecimento', 'acontecimento', 'hipotese'), []
        for n in range(self.perfil['candidatos']):
            tipo = tipos[n % len(tipos)]
            # A person, an organization and the link between them cite one evidence: both ends are in the link's passage.
            achado, evidencia = citadas[(n - n % len(tipos) if tipo in ('pessoa', 'organizacao', 'ligacao') else n) % len(citadas)]
            palavras = [x for x in trechos[evidencia].split() if x.isalpha()]
            data = re.search(r'(\d\d)/(\d\d)/(\d{4})', trechos[evidencia])
            if data is None:
                raise ForaDoPedido(f'O trecho de {evidencia} não traz data para o acontecimento.')
            dia = f'{data[3]}-{data[2]}-{data[1]}'
            campos = {'pessoa': lambda: {'nome': ' '.join(palavras[1:4]), 'variantes': [palavras[1]]},
                      'organizacao': lambda: {'nome': ' '.join(palavras[2:5])},
                      'ligacao': lambda: {'de': f'C{n - 1}', 'para': f'C{n}', 'tipo': 'sócia', 'descricao': prosa(40)},
                      'acontecimento': lambda: {'descricao': prosa(60), 'datas': [
                          {'tipo': 'fato', 'valor': dia[:7] if n % 2 else dia, 'aproximada': False, 'fonte': 0, 'observacao': ''}]},
                      'hipotese': lambda: {'enunciado': prosa(110)}}[tipo]()
            feitos.append({'chave': f'C{n + 1}', 'tipo': tipo, 'achado_id': achado, 'evidencias': [evidencia], 'campos': campos})
        for n in range(self.perfil.get('candidatos_recusados', 0)):  # refused by themselves: the synthesis goes on
            feitos.append({**feitos[0], 'chave': f'C{900 + n}', 'achado_id': 'A999'})
        return feitos

    def recusa(self, tipo, relatorio):
        """The arguments of one thing the product refuses."""
        acervo = {'acao': {'acao': 'apagar'}, 'buscar_vazia': {'acao': 'buscar', 'consulta': ' '},
                  'buscar_limite': {'acao': 'buscar', 'consulta': 'sintetico', 'limite': 0},
                  'buscar_modo': {'acao': 'buscar', 'consulta': 'sintetico', 'modo': 'outro'},
                  'ler_forma': {'acao': 'ler', 'referencia': 'x'}, 'ler_fora': {'acao': 'ler', 'referencia': 'f' * 64},
                  'texto_documento': {'acao': 'texto', 'documento': 'D999'},
                  'texto_linha': {'acao': 'texto', 'documento': 'D001', 'inicio': 0}, 'texto_pdf': {'acao': 'texto', 'documento': 'D001'},
                  'imagem_documento': {'acao': 'imagem', 'documento': 'D999', 'pagina': 1},
                  'imagem_pagina': {'acao': 'imagem', 'documento': 'D001', 'pagina': 0},
                  'imagem_alem': {'acao': 'imagem', 'documento': 'D001', 'pagina': 99}}
        if tipo in acervo:
            return acervo[tipo]
        if tipo in ('sem_cobertura', 'sem_busca', 'nao_reaberta'):  # a whole delivery, before what the stage demands
            return self._guardar(self.entrega(relatorio))
        simples = {'guardar_vazio': ' ', 'json': '{', 'objeto': '[]'}
        if tipo in simples:
            return self._guardar(simples[tipo])
        if tipo == 'outra_etapa':
            return self._guardar('x', 'inventario')
        valor = self.entrega(relatorio)
        if isinstance(valor, str):
            raise AssertionError(f'Recusa fora da régua nesta etapa: {tipo}')
        if 'achados' in valor:
            del valor['achados'][:-1]  # a refused generation is short: what it costs is the call
        valor.pop('candidatos', None)  # and so is a refused synthesis
        lista = valor.get('achados') or valor.get('revisoes') or valor.get('destinos')
        ultimo = lista[-1]
        mudancas = {
            'campo': lambda: valor.update(outro=1), 'texto_vazio': lambda: valor.update(texto=' '),
            'lista': lambda: valor.update(achados={}), 'natureza': lambda: ultimo.update(natureza='fato'),
            'campo_vazio': lambda: ultimo.update(redacao=' '), 'evidencias_lista': lambda: ultimo.update(evidencias={}),
            'nao_lida': lambda: ultimo['evidencias'][-1].update(referencia='f' * 64),
            'papel': lambda: ultimo['evidencias'][-1].update(papel='outro'), 'pista': lambda: ultimo.update(evidencias=[]),
            'trecho': lambda: ultimo['evidencias'][-1].update(trecho='não está na passagem'),
            'intervalo': lambda: ultimo['evidencias'][-1].update(linha_fim=99), 'falta_revisao': lista.pop,
            'suporte': lambda: ultimo.update(suporte='talvez'), 'correcao': lambda: ultimo.update(acao='corrigir'),
            'buscas': lambda: ultimo.update(acao='pendencia', suporte='nao_sustentado'),
            'comparacoes': lambda: valor.update(comparacoes={}), 'sem_decisao': lambda: valor.pop('decisao_colegiada'),
            'decisao': lambda: valor.update(decisao_colegiada='talvez'), 'falta_destino': lista.pop,
            'destino': lambda: ultimo.update(destino='outro'),
            'fonte': lambda: valor.update(texto=valor['texto'] + ' [fonte:' + 'f' * 64 + ']'),
            'sem_citacao': lambda: valor.update(texto=prosa(relatorio)),
            'numero': lambda: valor.update(texto='O valor foi de 900 mil. ' + valor['texto']),
            'marca': lambda: valor.update(texto=valor['texto'] + '\n[A001@v9]'), 'candidatos': lambda: valor.update(candidatos={})}
        if tipo not in mudancas:
            raise AssertionError(f'Recusa fora da régua: {tipo}')
        mudancas[tipo]()
        return self._guardar(valor)


# -- the meter ----------------------------------------------------------------------------------------------------------

VARIAVEIS = re.compile(r'"(?:executada_em_utc": "\d{4}-\d\d-\d\dT[\d:.]{8,20}\+00:00|sqlite_consulta": "\d{1,3}(?:\.\d{1,4}){1,3})"')
# Item 13, camada d (travas_conversa.delimitar): a tool result between the round's data marks, with its origin.
DELIMITADO = re.compile(r'<<<DADOS ([0-9a-f]{12}) \u00b7 origem: [^\n]*>>>\n(.*)\n<<<FIM DOS DADOS \1>>>', re.S)
# Drawn anew each time: the round's data mark and marker (in the instructions and around each result), and the mark of the
# question sent to the classifier (camada c), which also marks the case's title and document names before it (DOCUMENTOS).
MARCAS_ALEATORIAS = re.compile(
    r'(?:(?<=<<<DADOS )|(?<=<<<FIM DOS DADOS )|(?<=Marca dos dados desta rodada: )|(?<=<<<PERGUNTA )|(?<=<<<FIM DA PERGUNTA )'
    r'|(?<=<<<DOCUMENTOS )|(?<=<<<FIM DOS DOCUMENTOS ))'
    r'[0-9a-f]{12}(?![0-9a-f])|(?<=VLD-)[0-9a-f]{16}(?![0-9a-f])')


def normalizar(texto):
    """What varies from run to run or between systems, with a fixed size, and only in the form expected: path separators, the
    time of a query and the versions of SQLite and pypdf. Anything else counts as it is."""
    texto = re.sub(r'("arquivo": ")([^"]{1,300}")', lambda m: m[1] + m[2].replace('\\\\', '/'), texto)
    texto = re.sub(r'("metodo": "pypdf )\d{1,3}(?:\.\d{1,4}){1,3}(?=;)', lambda m: m[1] + '-', texto)  # its version, and only that
    return VARIAVEIS.sub(lambda m: m[0].split(':', 1)[0] + ': "-"', texto)


def resumo(texto):
    """sha256 of a text without the identifiers that change from run to run (hashes and random ids, by their size, and the
    marks of item 13)."""
    neutro = MARCAS_ALEATORIAS.sub(lambda m: '#' * len(m[0]), normalizar(texto))
    neutro = re.sub(r'(?<![0-9a-f])(?:[0-9a-f]{64}|[0-9a-f]{32}|[0-9a-f]{20})(?![0-9a-f])', lambda m: '#' * len(m[0]), neutro)
    return hashlib.sha256(neutro.encode('utf-8')).hexdigest()[:24]


# What the product appends after a result whose page image left the context (inferencia_api._podar_imagens): it is
# outside the marks, and it stays with the text.
PODA = '\n[imagem retirada do contexto para limitar o tamanho; releia a página se precisar dela]'


def sem_marcas(texto):
    """(the text inside the item 13 marks, characters of the marks); a text not between marks comes back as it is. A
    result that starts with the marks and does not close as the ruler knows stops the measure: the marks would be counted
    as reading."""
    corpo, nota = (texto[:-len(PODA)], PODA) if texto.endswith(PODA) else (texto, '')
    dentro = DELIMITADO.fullmatch(corpo)
    if dentro:
        return dentro[2] + nota, len(corpo) - len(dentro[2])
    if texto.startswith('<<<DADOS '):
        raise AssertionError('Fora da régua: um resultado começa pelas marcas e não fecha como a régua conhece. '
                             'Ensine a régua antes, num commit próprio.')
    return texto, 0


CHAVES_DO_PEDIDO = {'model', 'max_tokens', 'messages', 'cache_control', 'tools', 'system'}
CHAVES_DO_BLOCO = {'text': {'type', 'text'}, 'tool_use': {'type', 'id', 'name', 'input'},
                   'tool_result': {'type', 'tool_use_id', 'is_error', 'content'}, 'image': {'type', 'source'}}


def conferir_forma(pedido):
    """Stops on whatever this meter would not count or would count wrong."""
    def parar(motivo):
        raise AssertionError('Fora da régua: ' + motivo + '. Ensine a régua antes, num commit próprio.')

    def chaves(valor, esperadas, onde):
        if not isinstance(valor, dict) or set(valor) != esperadas:
            parar(f'{onde} com {sorted(valor) if isinstance(valor, dict) else type(valor).__name__}, e não {sorted(esperadas)}')
    chaves(pedido, CHAVES_DO_PEDIDO, 'pedido')
    if pedido['cache_control'] != {'type': 'ephemeral'}:
        parar('o cache automático de 5 minutos é o único conhecido')
    if type(pedido['max_tokens']) is not int or not isinstance(pedido['model'], str) or not isinstance(pedido['system'], str):
        parar('max_tokens, modelo ou sistema de outro tipo')
    for ferramenta in pedido['tools']:
        chaves(ferramenta, {'name', 'description', 'input_schema'}, 'ferramenta')
    nomes = {f['name'] for f in pedido['tools']}
    for mensagem in pedido['messages']:
        chaves(mensagem, {'role', 'content'}, 'mensagem')
        if not isinstance(mensagem['content'], list):
            parar('conteúdo de mensagem que não é lista')
        permitidos = {'user': ('text', 'tool_result'), 'assistant': ('text', 'tool_use')}.get(mensagem['role'])
        if permitidos is None:
            parar(f'papel {mensagem["role"]}')
        for bloco in mensagem['content']:
            tipo = bloco.get('type') if isinstance(bloco, dict) else None
            if tipo not in permitidos:
                parar(f'bloco {tipo} em {mensagem["role"]}')
            chaves(bloco, CHAVES_DO_BLOCO[tipo], f'bloco {tipo}')
            if tipo == 'tool_use' and (bloco['name'] not in nomes or not isinstance(bloco['input'], dict)):
                parar('chamada de ferramenta não declarada, ou argumentos que não são objeto')
            if tipo == 'tool_result':
                if type(bloco['is_error']) is not bool or not isinstance(bloco['content'], list):
                    parar('resultado de outro tipo')
                tipos = [c.get('type') if isinstance(c, dict) else None for c in bloco['content']]
                if tipos[:1] != ['text'] or set(tipos[1:]) - {'image'}:
                    parar(f'resultado com {tipos}')
                for item in bloco['content']:
                    chaves(item, CHAVES_DO_BLOCO[item['type']], f'{item["type"]} no resultado')
                    if item['type'] == 'image':
                        chaves(item['source'], {'type', 'media_type', 'data'}, 'imagem')
                        if (item['source']['type'], item['source']['media_type']) != ('base64', 'image/png'):
                            parar('imagem que não é PNG em base64')


CHAVES_DO_CLASSIFICADOR = {'model', 'max_tokens', 'system', 'messages', 'output_config', 'thinking'}


def conferir_classificador(pedido):
    """The scope classifier's request (item 13, camada c) as the product sends it: anything else stops the measure."""
    def parar(motivo):
        raise AssertionError('Fora da régua: classificador ' + motivo + '. Ensine a régua antes, num commit próprio.')
    if set(pedido) != CHAVES_DO_CLASSIFICADOR:
        parar(f'com {sorted(pedido)}, e não {sorted(CHAVES_DO_CLASSIFICADOR)}')
    if pedido['output_config'] != {'effort': 'low'} or pedido['thinking'] != {'type': 'disabled'}:
        parar('com outro esforço, ou com raciocínio')
    if type(pedido['max_tokens']) is not int or not isinstance(pedido['model'], str) or not isinstance(pedido['system'], str):
        parar('com max_tokens, modelo ou sistema de outro tipo')
    mensagens = pedido['messages']
    if (not isinstance(mensagens, list) or len(mensagens) != 1 or not isinstance(mensagens[0], dict)
            or set(mensagens[0]) != {'role', 'content'} or mensagens[0]['role'] != 'user'
            or not isinstance(mensagens[0]['content'], str)):
        parar('com outras mensagens')


def dimensoes(dados):
    """(width, height) from the header of a PNG."""
    inicio = base64.b64decode(dados[:64])
    if inicio[:8] != b'\x89PNG\r\n\x1a\n' or inicio[12:16] != b'IHDR':
        raise AssertionError('Fora da régua: imagem que não é PNG.')
    return struct.unpack('>II', inicio[16:24])


def tokens(partes, pixels, suposto=NOMINAL):
    return sum(n / suposto['razoes'][p] for p, n in partes.items()) + pixels / suposto['pixels']


def somar(*parcelas):
    total = dict.fromkeys(PARTES, 0)
    for parcela in parcelas:
        for parte, n in parcela.items():
            total[parte] += n
    return total


class Medidor:
    """Receives each request as the adapter converted it; divides it in parts and applies the prefix cache rule."""

    def __init__(self):
        self.escritos = set()  # hash of every prefix an earlier request ended at, model included
        self.chamadas = []

    def blocos(self, pedido):
        """[{raw, parts, images, kind, text}] in the order the API reads them: tools, system, messages."""
        ferramentas = json.dumps(pedido['tools'], ensure_ascii=False)
        lista = [self._bloco('tools', ferramentas, {'ferramentas': len(ferramentas)}, ferramentas),
                 self._bloco('system', pedido['system'], {'sistema': len(normalizar(pedido['system']))}, pedido['system'])]
        acoes = {b['id']: b['input'].get('acao') for m in pedido['messages'] for b in m['content'] if b['type'] == 'tool_use'}
        for mensagem in pedido['messages']:
            for bloco in mensagem['content']:
                # in the order it goes: the bytes are what the cache compares
                bruto = json.dumps([mensagem['role'], bloco], ensure_ascii=False)
                imagens = []
                if bloco['type'] == 'tool_use':
                    texto = json.dumps([bloco['name'], bloco['input']], ensure_ascii=False)
                    partes = {'argumentos': len(json.dumps(bloco['input'], ensure_ascii=False))}
                elif bloco['type'] == 'tool_result':
                    texto = bloco['content'][0]['text']
                    imagens = [dimensoes(c['source']['data']) for c in bloco['content'][1:]]
                    partes = self._resultado(texto, bloco['is_error'], acoes[bloco['tool_use_id']])
                    texto += str(bloco['is_error'])
                else:
                    texto = bloco['text']
                    if mensagem['role'] == 'assistant':
                        partes = {'texto_modelo': len(texto)}
                    else:
                        turno, marca, dados = texto.partition(DADOS)
                        partes = {'turno': len(turno), 'dados': len(marca + normalizar(dados))}
                lista.append(self._bloco(bloco['type'], bruto, partes, texto, imagens))
        return lista

    @staticmethod
    def _bloco(tipo, bruto, partes, texto, imagens=()):
        return {'tipo': tipo, 'bruto': bruto, 'partes': partes, 'texto': texto, 'imagens': list(imagens)}

    @staticmethod
    def _resultado(texto, erro, acao):
        texto, marcas = sem_marcas(texto)
        partes = {'marcas': marcas} if marcas else {}
        if erro or acao != 'guardar':
            return {**partes, 'recusa' if erro else 'leitura': len(normalizar(texto))}
        try:
            dado = json.loads(texto)
        except ValueError:
            return {**partes, 'eco': len(normalizar(texto))}  # over the product's limit, it goes cut
        eco = sum(len(normalizar(json.dumps({k: dado[k]}, ensure_ascii=False))) for k in ECO if k in dado)
        return {**partes, 'recibo': len(normalizar(texto)) - eco, 'eco': eco}

    def medir(self, pedido, etapa):
        conferir_forma(pedido)
        lista = self.blocos(pedido)
        acumulado, prefixos, posicoes, posicao, anterior = hashlib.sha256(pedido['model'].encode('utf-8')), [], [], 0, None
        for bloco in lista:
            acumulado.update(hashlib.sha256(bloco['bruto'].encode('utf-8')).digest())
            prefixos.append(acumulado.hexdigest())
            posicao += not (bloco['tipo'] == anterior and bloco['tipo'] in ('tool_use', 'tool_result'))
            posicoes.append(posicao)
            anterior = bloco['tipo']
        # the marker's own position is the first of the JANELA
        achado = next((i for i in range(len(lista) - 1, -1, -1)
                       if posicoes[-1] - posicoes[i] < JANELA and prefixos[i] in self.escritos), -1)
        self.escritos.add(prefixos[-1])
        estavel, novo = lista[:achado + 1], lista[achado + 1:]
        partes = {nome: somar(*(b['partes'] for b in grupo)) for nome, grupo in (('estavel', estavel), ('novo', novo))}
        imagens = {nome: [d for b in grupo for d in b['imagens']] for nome, grupo in (('estavel', estavel), ('novo', novo))}
        pixels = {nome: sum(x * y for x, y in grupo) for nome, grupo in imagens.items()}
        lido, gravado = (round(tokens(partes[n], pixels[n]) * fator(pedido['model'])) for n in ('estavel', 'novo'))
        self.chamadas.append({
            'numero': len(self.chamadas) + 1, 'etapa': etapa, 'modelo': pedido['model'], 'max_tokens': pedido['max_tokens'],
            'caracteres': sum(sum(p.values()) for p in partes.values()), 'prefixo_estavel': sum(partes['estavel'].values()),
            'partes': partes, 'imagens': {n: [list(d) for d in g] for n, g in imagens.items()},
            'resumo_novo': resumo('\n'.join(b['texto'] for b in novo)),
            'resumo_sistema': resumo(pedido['system']), 'resumo_ferramentas': resumo(json.dumps(pedido['tools'], ensure_ascii=False)),
            'tokens': {'lido': lido, 'gravado': gravado}})
        return lido, gravado

    def medir_classificador(self, pedido, resposta):
        """The classifier's call: no tools and no cache, so everything it reads is uncached input; thinking off, so it
        writes only the word."""
        partes = {'sistema': len(normalizar(pedido['system'])), 'turno': len(pedido['messages'][0]['content'])}
        escrito = {'texto_modelo': len(resposta), 'argumentos': 0}
        f = fator(pedido['model'])
        entrada, saida = round(tokens(partes, 0) * f), round(tokens(escrito, 0) * f)
        self.chamadas.append({
            'numero': len(self.chamadas) + 1, 'etapa': 'classificador', 'modelo': pedido['model'],
            'max_tokens': pedido['max_tokens'], 'caracteres': sum(partes.values()), 'prefixo_estavel': 0,
            'partes': {'estavel': somar(), 'novo': somar(partes)}, 'imagens': {'estavel': [], 'novo': []},
            'resumo_novo': resumo(pedido['messages'][0]['content']), 'resumo_sistema': resumo(pedido['system']),
            'resumo_ferramentas': resumo('[]'), 'tokens': {'entrada': entrada, 'saida': saida}, 'escrito': escrito})
        return entrada, saida


RESPOSTA_DO_CLASSIFICADOR = 'apuracao'  # the script's question is about the documents: it goes on


class Cliente:
    """In the place of anthropic.Anthropic: measures the request and answers the next call of the script."""

    def __init__(self, perfil, medidor):
        self.perfil, self.medidor = perfil, medidor
        self.contagem, self.vezes, self.falhas, self.roteiros = {}, {}, [], {}
        self.messages = self

    def _roteiro(self, etapa, turno=''):
        """The stage's script: the profile's, or its window one (``janela``) when the stage's first request brings the
        round's readings (leva 2: the generation in a window of its own)."""
        if etapa not in self.roteiros:
            janela = (self.perfil.get('janela') or {}).get(etapa)
            self.roteiros[etapa] = janela if janela and LEITURAS in turno else self.perfil['etapas'][etapa]
        return self.roteiros[etapa]

    @contextmanager
    def stream(self, **pedido):
        try:
            final = self._responder(pedido)
        except Exception as exc:
            self.falhas.append(exc)
            raise
        yield _Fluxo(final)

    def create(self, **pedido):
        """The scope classifier (item 13, camada c), the one call made with ``create``: measured as the stage
        ``classificador``, it answers that the question is about the documents."""
        try:
            conferir_classificador(pedido)
            entrada, saida = self.medidor.medir_classificador(pedido, RESPOSTA_DO_CLASSIFICADOR)
        except Exception as exc:
            self.falhas.append(exc)
            raise
        uso = SimpleNamespace(input_tokens=entrada, output_tokens=saida, cache_read_input_tokens=0,
                              cache_creation_input_tokens=0, cache_creation=None)
        return SimpleNamespace(content=[SimpleNamespace(type='text', text=RESPOSTA_DO_CLASSIFICADOR)], usage=uso,
                               model=pedido['model'], stop_reason='end_turn')

    def _responder(self, pedido):
        textos = [b['text'] for m in pedido['messages'] if m['role'] == 'user' for b in m['content'] if b['type'] == 'text']
        etapa = re.search(r'\nEtapa atual: ([a-z_]+)\. Tentativa ([0-9])/', textos[-1])
        if etapa is None or etapa[2] != '1':
            raise AssertionError('Turno fora do roteiro: ' + textos[-1][:300])
        etapa = etapa[1]
        self._conferir_resultados(pedido)
        passo = self.contagem.get(etapa, 0)
        self.contagem[etapa] = passo + 1
        roteiro = self._roteiro(etapa, textos[-1]) if etapa in self.perfil['etapas'] else ()
        if passo >= len(roteiro):
            raise AssertionError(f'{etapa}: o produto pediu uma chamada a mais que as do roteiro.')
        item = roteiro[passo]
        lido, gravado = self.medidor.medir(pedido, etapa)
        modelo = Modelo(self.perfil, pedido, etapa, self.vezes.setdefault(etapa, {}))
        conteudo = [SimpleNamespace(type='text', text=prosa(item['texto']))] if item['texto'] else []
        conteudo += [SimpleNamespace(type='tool_use', id=f'{etapa}-{passo}-{n}', name='consultar_acervo',
                                     input=modelo.argumentos(acao, item['relatorio'])) for n, acao in enumerate(item['acoes'])]
        escrito = {'texto_modelo': sum(len(b.text) for b in conteudo if b.type == 'text'),
                   'argumentos': sum(caracteres(b.input) for b in conteudo if b.type == 'tool_use')}
        saida = round((NOMINAL['raciocinio'] + round(tokens(escrito, 0))) * fator(pedido['model']))
        self.medidor.chamadas[-1]['escrito'] = escrito
        self.medidor.chamadas[-1]['tokens']['saida'] = saida
        uso = SimpleNamespace(input_tokens=0, output_tokens=saida, cache_read_input_tokens=lido,
                              cache_creation_input_tokens=gravado, cache_creation=None)
        return SimpleNamespace(content=conteudo, usage=uso, model=pedido['model'],
                               stop_reason='tool_use' if item['acoes'] else 'end_turn')

    def _conferir_resultados(self, pedido):
        """The script's accepted and refused actions are the ones the product accepted and refused."""
        for mensagem in pedido['messages']:
            for bloco in mensagem['content']:
                if bloco['type'] == 'tool_result':
                    etapa, passo, n = re.fullmatch(r'([a-z_]+)-(\d+)-(\d+)', bloco['tool_use_id']).groups()
                    acao = self._roteiro(etapa)[int(passo)]['acoes'][int(n)]
                    if bloco['is_error'] != acao.startswith('recusa:'):
                        raise AssertionError(f'{bloco["tool_use_id"]} ({acao}): {"recusada" if bloco["is_error"] else "aceita"}, '
                                             'fora do roteiro: ' + bloco['content'][0]['text'][:600])


class _Fluxo:
    def __init__(self, final):
        self.final = final

    def __iter__(self):
        return iter(())

    def get_final_message(self):
        return self.final


class ServidorSimulado(inferencia_api.ServidorAPI):
    """The real server, with no key: neither the environment nor the keys file is read."""

    def _chave_e_origem(self, provedor, redacao=None):
        return 'sem-chave-linha-de-base', False


PORTAS_DA_REDE = ((socket.socket, 'connect'), (socket.socket, 'connect_ex'), (socket.socket, 'sendto'), (socket, 'getaddrinfo'))


def _sem_rede(*args, **kwargs):
    raise AssertionError('A linha de base não usa a rede.')


def publicado(root, run):
    """What each published revision has: the counts, and the summary of all of it without the identifiers that change."""
    saiu = {}
    for revisao in ('r1_busca', 'r2_revisao', 'r3_sintese'):
        dados = registros_achados.carregar(root, CASO, run.name, revisao)[0]
        saiu[revisao] = {**{k: len(v) for k, v in dados.items() if isinstance(v, list)}, 'resumo': resumo(json.dumps(dados, ensure_ascii=False))}
    candidatos = ler_json(sugestoes_quadros.caminho(run, 'r3_sintese'))
    saiu['candidatos'] = {'aceitos': len(candidatos['candidatos']), 'recusados': [r['codigo'] for r in candidatos['recusados']],
                          'resumo': resumo(json.dumps(candidatos['candidatos'], ensure_ascii=False))}
    return saiu


def rodar(perfil):
    """{'publicado', 'instrucoes', 'chamadas', 'etapas', 'total'} of one question, measured."""
    medidor = Medidor()
    cliente = Cliente(perfil, medidor)
    criar = lambda inferencia, chave: provedor_anthropic.ProvedorAnthropic(chave, cliente=cliente)  # noqa: E731
    fabrica = lambda root, callback: ServidorSimulado(root, callback, criar_provedor=criar)  # noqa: E731
    with tempfile.TemporaryDirectory(prefix='vlado-linha-de-base-') as pasta, ExitStack() as pilha:
        root = Path(pasta)
        montar(root)
        for dono, nome in PORTAS_DA_REDE:
            pilha.enter_context(mock.patch.object(dono, nome, _sem_rede))
        pilha.enter_context(mock.patch.dict(os.environ))
        for nome in inferencia_api.CHAVES.values():
            os.environ.pop(nome, None)
        manager = codex_apuracao.Conversas(root, fabrica)
        try:
            try:
                identificador = manager.perguntar({'caso': CASO, 'pergunta': PERGUNTA})['conversa']
            except ValueError as exc:  # refused before the round (item 13): by the ruler, or by the product
                if cliente.falhas:
                    raise AssertionError(f'A linha de base parou: {cliente.falhas[0]}') from cliente.falhas[0]
                raise AssertionError(f'A pergunta não passou: {exc}') from exc
            conversa = aguardar_fim(manager, identificador, timeout=300)
            aguardar_threads(manager)
            run = manager.contexts[identificador]['run']
            usos = [ler_json(p) for p in sorted((run / 'saidas').glob('api_uso_*.json'))]
            instrucoes = instrucoes_mesa.publico(manager.contexts[identificador]['pipeline'].instrucoes)
            saiu = publicado(root, run) if conversa['estado'] == 'concluido' else None
            escopo = ler_json(run / 'registro.json').get('escopo')
        finally:
            encerrar_gerenciador(manager)
    if cliente.falhas:
        raise AssertionError(f'A linha de base parou: {cliente.falhas[0]}') from cliente.falhas[0]
    if conversa['estado'] != 'concluido':
        raise AssertionError(f'A pergunta terminou em {conversa["estado"]}: {conversa.get("situacao")}')
    usado = {**perfil, 'etapas': {**perfil['etapas'], **cliente.roteiros}}  # the scripts the stages ran (Cliente._roteiro)
    return {'publicado': saiu, **resumir(medidor.chamadas, usos, instrucoes, usado, escopo)}


TOTAIS = ('chamadas', 'caracteres', 'prefixo_estavel', 'imagens', 'entrada', 'lido', 'gravado', 'saida', 'usd')


def resumir(chamadas, usos, instrucoes, perfil, escopo=None):
    """The round's calls match one by one the usage the product recorded in the round; the classifier's (item 13), before
    the round, matches the usage the round's record keeps (``escopo``) and costs what the product's ``custo`` says."""
    da_rodada = [c for c in chamadas if c['etapa'] != 'classificador']
    if len(usos) != len(da_rodada):
        raise AssertionError(f'{len(da_rodada)} chamadas e {len(usos)} usos gravados.')
    roteiro = sum(len(c) for c in perfil['etapas'].values())
    if len(da_rodada) != roteiro:
        raise AssertionError(f'{len(da_rodada)} chamadas, e o roteiro tem {roteiro}.')
    for c, uso in zip(da_rodada, usos):
        if uso['uso']['cache_leitura'] != c['tokens']['lido'] or uso['uso']['cache_escrita'] != c['tokens']['gravado']:
            raise AssertionError(f'Chamada {c["numero"]}: o uso gravado não é o medido.')
        c['usd'] = uso['custo']['usd']
    classificador = [c for c in chamadas if c['etapa'] == 'classificador']
    if [c['numero'] for c in classificador] not in ([], [1]):
        raise AssertionError('O classificador é uma chamada só, antes da rodada.')
    for c in classificador:
        gravado = ((escopo or {}).get('classificador') or {}).get('tokens') or {}
        if (gravado.get('entrada_sem_cache'), gravado.get('saida')) != (c['tokens']['entrada'], c['tokens']['saida']):
            raise AssertionError(f'Chamada {c["numero"]} (classificador): o uso gravado na rodada não é o medido.')
        c['usd'] = custo.custo_da_chamada(RAIZ, c['modelo'], gravado)['usd']
    etapas = {}
    for c in chamadas:
        etapa = etapas.setdefault(c['etapa'], {'chamadas': 0, 'caracteres': 0, 'prefixo_estavel': 0, 'imagens': 0,
                                               **dict.fromkeys(c['tokens'], 0), 'usd': Decimal(0)})
        etapa['chamadas'] += 1
        etapa['caracteres'] += c['caracteres']
        etapa['prefixo_estavel'] += c['prefixo_estavel']
        etapa['imagens'] += sum(len(g) for g in c['imagens'].values())
        for chave, valor in c['tokens'].items():
            etapa[chave] += valor
        etapa['usd'] += Decimal(c['usd'])
    total = {k: sum(e.get(k, 0) for e in etapas.values()) for k in TOTAIS if any(k in e for e in etapas.values())}
    for item in (*etapas.values(), total):
        item['usd'] = str(item['usd'])
    return {'instrucoes': instrucoes, 'total': total, 'etapas': etapas, 'chamadas': chamadas}


def regua():
    """What the numbers depend on and is not the product, this file's code included: a changed ruler is not a changed product."""
    codigo = Path(__file__).read_text(encoding='utf-8')
    valor = [PERFIS, CONJUNTOS, JANELA, PARTES, DOCUMENTOS, LINHAS_POR_PAGINA, _PALAVRAS, CASO, PERGUNTA, prosa(300), codigo]
    return hashlib.sha256(json.dumps(valor, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def textos_legados():
    """What a round frozen before MESA.md still receives (resumed today), text by text: [characters, summary]. The documents it
    froze itself are left out: they are not the product's."""
    with tempfile.TemporaryDirectory(prefix='vlado-linha-de-base-') as pasta:
        root = Path(pasta)
        (root / 'prompts').mkdir()
        for nome in ('AGENTS.md', 'README.md', 'prompts/FLUXO_COMPLETO.md'):
            (root / nome).write_text('x', encoding='utf-8')
        escrever_json(root / 'configuracao.json', {})
        run, meta = medir_instrucoes_mesa._rodada_temporaria(root, root, {'versao': '1.4.1'})
        textos = medir_instrucoes_mesa._textos(root, run, meta, PERGUNTA)
    return {nome: [len(texto), resumo(texto)] for nome, texto in ({'sistema': textos['sistema'], **textos['turnos']}).items()}


def medir_tudo():
    return {'regua': regua(), 'legado': textos_legados(), **{nome: rodar(perfil) for nome, perfil in PERFIS.items()}}


# -- before and after ---------------------------------------------------------------------------------------------------

def custo_suposto(chamadas, suposto, root=RAIZ, fatores=None):
    """Dollars of the calls under one set of assumptions, at the price table of now: each call at its model's price, in the
    tier its prompt pays (custo.custo_usd), with its model's tokens (``FATOR_TOKENS``, or ``fatores``). The classifier's
    call (item 13) has no cache and no thinking: what it reads is uncached input."""
    total = Decimal(0)
    for c in chamadas:
        pixels = {n: sum(x * y for x, y in g) for n, g in c['imagens'].items()}
        f = fator(c['modelo'], fatores)
        if c.get('etapa') == 'classificador':
            uso = {'entrada_sem_cache': round(tokens(somar(c['partes']['estavel'], c['partes']['novo']), 0, suposto) * f),
                   'saida': round(tokens(c['escrito'], 0, suposto) * f), 'cache_leitura': 0, 'cache_escrita_5m': 0}
        else:
            lido, gravado = (round(tokens(c['partes'][n], pixels[n], suposto) * f) for n in ('estavel', 'novo'))
            saida = round((suposto['raciocinio'] + round(tokens(c['escrito'], 0, suposto))) * f)
            uso = {'cache_leitura': lido, 'cache_escrita_5m': gravado, 'saida': saida, 'entrada_sem_cache': 0}
        total += custo.custo_usd(uso, custo.preco(root, c['modelo'])[1])
    return total


def veredito(antes, depois):
    """(per set: (before, after, percent), 'economiza' | 'encarece' | 'não decide (...)')."""
    contas = {}
    for nome, suposto in CONJUNTOS.items():
        a, d = custo_suposto(antes, suposto), custo_suposto(depois, suposto)
        contas[nome] = (a, d, float((d - a) / a * 100) if a else 0.0)
    pcts = [p for _, _, p in contas.values()]
    if not any(pcts):
        return contas, 'sem diferença'
    if min(pcts) < 0 < max(pcts):
        return contas, 'não decide (muda de sinal entre os conjuntos)'
    if min(abs(p) for p in pcts) < DECIDE:
        return contas, f'não decide (menos de {DECIDE}% em algum conjunto)'
    return contas, 'economiza' if pcts[0] < 0 else 'encarece'


def diferencas(esperado, medido, caminho=''):
    """['caminho: esperado -> medido'] of every value that differs, both ways."""
    if isinstance(esperado, dict) and isinstance(medido, dict):
        return [d for k in sorted(esperado.keys() | medido.keys(), key=str)
                for d in diferencas(esperado.get(k), medido.get(k), f'{caminho}/{k}')]
    if isinstance(esperado, list) and isinstance(medido, list):
        return [d for i in range(max(len(esperado), len(medido)))
                for d in diferencas(*(x[i] if i < len(x) else None for x in (esperado, medido)), f'{caminho}/{i + 1}')]
    return [] if esperado == medido else [f'{caminho}: {str(esperado)[:80]} -> {str(medido)[:80]}']


def tabela(antes, depois):
    """The comparison of one profile by stage and by part, and in the four sets, for a person."""
    linhas = [f'{"etapa":<16}{"chamadas":>12}{"caracteres":>24}{"prefixo estável":>26}']
    for nome in list(dict.fromkeys([*antes.get('etapas', {}), *depois['etapas'], 'total'])):
        a, d = (x.get('total', {}) if nome == 'total' else x.get('etapas', {}).get(nome, {}) for x in (antes, depois))
        celulas = [f'{a.get(k, "-")} -> {d.get(k, "-")}' for k in ('chamadas', 'caracteres', 'prefixo_estavel')]
        linhas.append(f'{nome:<16}{celulas[0]:>12}{celulas[1]:>24}{celulas[2]:>26}')
    somas = [{n: somar(*(c['partes'][n] for c in x.get('chamadas', []))) for n in ('estavel', 'novo')} for x in (antes, depois)]
    linhas += ['', f'{"parte (soma das chamadas)":<28}{"relido":>26}{"escrito no cache":>24}']
    for parte in PARTES:
        celulas = [f'{somas[0][n][parte]} -> {somas[1][n][parte]}' for n in ('estavel', 'novo')]
        linhas.append(f'{parte:<28}{celulas[0]:>26}{celulas[1]:>24}')
    if antes.get('chamadas'):
        contas, dito = veredito(antes['chamadas'], depois['chamadas'])
        if antes.get('publicado') != depois.get('publicado'):
            dito = 'não decide (PUBLICA OUTRA COISA: não é economia)'
        linhas += ['', 'US$ em cada conjunto de suposições (servem para comparar, não são o custo real):']
        linhas += [f'  {nome:<14}{a:>10.4f} -> {d:.4f}{pct:>+9.1f}%' for nome, (a, d, pct) in contas.items()]
        linhas.append('  ' + dito)
    return '\n'.join(linhas)


def escrever(medido):
    """One call, stage or group per line, so that a change shows in the diff where it is."""
    def linha(valor):
        return json.dumps(valor, ensure_ascii=False)
    grupos = [f'"{chave}": {linha(medido[chave])}' for chave in ('regua', 'legado')]
    for nome in PERFIS:
        itens = []
        for chave, valor in medido[nome].items():
            if isinstance(valor, list):
                itens.append(f'"{chave}": [\n   ' + ',\n   '.join(map(linha, valor)) + '\n  ]')
            elif chave == 'etapas':
                itens.append(f'"{chave}": {{\n   ' + ',\n   '.join(f'{linha(k)}: {linha(v)}' for k, v in valor.items()) + '\n  }')
            else:
                itens.append(f'"{chave}": {linha(valor)}')
        grupos.append(f'"{nome}": {{\n  ' + ',\n  '.join(itens) + '\n }')
    return '{\n ' + ',\n '.join(grupos) + '\n}\n'


def main():
    antes = ler_json(ESPERADO) if ESPERADO.is_file() else {}
    depois = medir_tudo()
    for nome in PERFIS:
        print(f'== {nome}\n' + tabela(antes.get(nome, {}), depois[nome]) + '\n')
    if antes and antes.get('regua') != depois['regua']:
        print('A RÉGUA OU O ROTEIRO MUDOU: este antes e depois não mede o produto. Grave a régua nova antes, com o produto de antes.')
    mudou = diferencas(antes, depois) if antes else ['ainda não há esperado gravado']
    print(f'{len(mudou)} valor(es) diferente(s) do esperado.' + (' Os primeiros:' if mudou else ''))
    print('\n'.join(mudou[:20]))
    if '--gravar' in sys.argv[1:]:
        ESPERADO.write_bytes(escrever(depois).encode('utf-8'))
        print(f'Gravado: {ESPERADO.name}')
        return 0
    return 1 if mudou else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
