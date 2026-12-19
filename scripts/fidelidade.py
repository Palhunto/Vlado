"""Fidelidade ao corpus de uma revisão publicada, medida por programa e sem modelo (Onda 4, entrega 0c, itens 1 e 3).

O artigo de base (Hagar, Diakopoulos e Gilbert, "On-Premise AI for the Newsroom", arXiv:2509.25494) mede só a
fidelidade ao corpus, com quatro números: a taxa de suporte de cada afirmação, o índice de severidade de alucinação
(HSI), a taxa de citação inválida e a aderência ao plano. Este módulo mede, por revisão de uma rodada, o que um
programa confere nos registros da própria rodada, sem julgar o sentido de nada:

- ``citacoes``, a taxa de citação inválida. Cada evidência dos achados é conferida contra o índice congelado da
  rodada, pela mesma regra da publicação (``registros_achados.conferir_evidencia``, sem gravar registro de
  consulta): o localizador existe (passagem, página e linhas) e o trecho está na passagem indexada. Cada
  ``[fonte:...]`` do briefing tem de ser uma leitura que a rodada registrou (``ler``, ``texto`` ou ``imagem``), e
  cada ID de documento escrito no texto do briefing (``D001``) tem de existir no corpus.
- ``plano``, a aderência ao plano. As frentes do plano aceito e os documentos candidatos que ele nomeia (pelo ID
  ou pelo nome do arquivo); os que ficaram sem achado; e as consultas entre aspas do plano que nenhuma busca da
  rodada fez.
- ``sintese``, os erros que só nascem na síntese e se veem sem modelo: a marca ``[A001@v1]`` de um achado que não
  está incluído (inexistente, versão que não é a da decisão, pendência, retirado, fora do briefing); o achado
  incluído cuja marca só aparece na lista "Outros achados sustentados"; o incluído sem marca; o incluído sem a
  ``[fonte:...]`` do seu suporte no texto principal; e a ``[fonte:...]`` que não é de evidência publicada nenhuma.
- ``cobertura_corpus`` (0c3): os documentos que nenhum achado cita e os lidos só em parte. PDF por página física e
  os demais documentos por linha com texto: o que nenhuma busca da rodada devolveu e o que o modelo nunca recebeu
  (nem pela busca, nem por ``ler``, ``texto`` ou ``imagem``), documento por documento.
- ``nao_medido_sem_pessoa``: a taxa de suporte e o HSI exigem julgar cada afirmação e ficam como "não medido sem
  pessoa". A revisão da própria IA (r2) não é independente e não vira taxa.

De onde vem cada coisa: a revisão pedida (``registros.json``, conferido contra o hash do manifesto da revisão), as
entradas congeladas da rodada, o índice SQLite da rodada (só leitura), os registros das chamadas de ferramenta do
modelo (``saidas/codex_ferramenta_N.json``, que o backend grava antes de responder ao modelo; o modelo não os
escreve), o estado do fluxo (``saidas/codex_fluxo_estado.json``, para as referências de cada evidência) e os
artefatos do plano e da síntese, conferidos por hash. Nada aqui chama modelo, abre a rede ou grava registro de
consulta. ``gravar`` põe o resultado num arquivo NOVO em ``saidas/fidelidade/``, com o nome pelo hash da medida: a
mesma medida não se grava duas vezes, e uma medida diferente (outra revisão, outra versão deste módulo, um arquivo
da rodada que mudou) vira outro arquivo. Nenhuma saída bruta é reescrita. Na Mesa, ``apos_publicacao`` grava a
medida logo depois da publicação, com prazo e sem poder mudá-la (decisão do Maestro, 03/12); a rota e o comando
gravam a que faltar.

Limites (mecânicos, nos testes): citação válida aqui não prova que o trecho sustenta a redação; o ID de documento
só se reconhece no formato dos IDs do corpus (letra e três ou mais algarismos); a página escrita por extenso no
briefing ("p. 3") não é conferida, porque pode ser a numeração impressa e não a página física do PDF; as frentes
do plano se reconhecem pela palavra "Frente" ou, sem ela, pelos itens numerados do primeiro nível; e a busca
"devolveu" uma passagem quando ela está no registro da ferramenta, que guarda o resultado inteiro, mesmo quando o
que foi ao modelo saiu cortado no limite de caracteres da resposta da ferramenta.
"""
from __future__ import annotations

import argparse
from collections import Counter, deque
from contextlib import contextmanager
import contextvars
from datetime import datetime, timezone
import functools
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata

from comum import ROOT, dentro, documentos_e_capturas, ler_json, marcas_de_fonte, pedido, sha256
from indice_sqlite import ID_CASO, ID_RODADA, _conexao, _entradas, caminho_rodada, ler_passagem
import lixeira
from registros_achados import (COM_BRIEFING, _fontes, base, citado_na_lista, conferir_evidencia, identificador,
                               listar, secao_fora_do_briefing, trecho_no_intervalo, validar_esquema)

ESQUEMA = 1
IMPLEMENTACAO = 'fidelidade-1.5.2'  # 1.1.0: cobertura do corpus (0c3); 1.2.0: localizadores para a tela (Lume);
# 1.3.0: sem o texto cru das exceções (revisão de segurança da Tranca, A4): texto fixo com referência, detalhe no log
# 1.4.0: marca [fonte: fora da forma conta como fonte e como inválida (B1 da Coruja sobre c0cab8ed)
# 1.5.0: o trecho literal se compara com os espaços e as quebras de linha como um espaço, como na publicação (citacao-recusa)
# 1.5.1: só os espaços de registros_achados.ESPACOS_DO_TRECHO contam como espaço (N2 da Coruja sobre a5dfb896)
# 1.5.2: a lista passa a ser a categoria Zs do Unicode mais os cinco controles de linha (N1 da Coruja sobre 364a8666)
PASTA = 'saidas/fidelidade'
MAXIMO_ITENS = 200  # itens listados por conferência; as contagens são sempre inteiras
GERACAO_PADRAO = 'v1'
NAO_MEDIDO = 'não medido sem pessoa'
AVISO = ('Medida por programa, sem modelo, sobre os registros desta rodada: conta o que se confere mecanicamente. '
         'Não julga se o trecho sustenta a redação nem a qualidade jornalística; a conferência humana continua.')

_RE_MARCA = re.compile(r'\[(A[0-9]{3,})@v([1-9][0-9]*)\]')
# At most 200 characters inside a [fonte:...] mark, as the screen reads it (interface/leitura.js). A reference is a
# sha256 (64 hex). Without the ceiling, a line of unclosed "[fonte:" cost the square of its length in one search,
# holding the interpreter for every thread (Coruja, 12/12: 400 thousand characters, 171.6 s).
_RE_FONTE = re.compile(r'\[fonte:([^\]\n]{0,200})\]')
_RE_ID_FORMATO = re.compile(r'[A-Z][0-9]{3,}')
_RE_TITULO_MD = re.compile(r'^\s{0,3}(#{1,6})\s')
# Possessive quantifiers (Python 3.12, the project's minimum): the spaces after the marker are never given back to the
# ``\s*`` that follows. With two runs of spaces in a row, a line with a list marker and a long run of spaces that does
# not open a front cost the square of its length, holding the interpreter for every thread (Coruja, B1 of d2a1d6a6:
# 45 thousand spaces, 56.8 s). It matches the same lines: what follows the marker never needs a space back.
_RE_INICIO_FRENTE = re.compile(r'^\s{0,3}(?:#{1,6}\s*+|[-*+]\s++|[0-9]+[.)]\s++)?(?:\*\*|__)?\s*'
                               r'(?:frente|front|search front|linha de busca)\b', re.I)
_RE_ITEM_NUMERADO = re.compile(r'^[0-9]+[.)]\s+\S')
_RE_CONSULTA = re.compile(r'"([^"\n]{2,200})"|“([^”\n]{2,200})”')
_ERROS_DE_LEITURA = (ValueError, KeyError, TypeError, OSError, sqlite3.Error)

# SEG-06 (revisão de segurança da Tranca, A4): o texto cru de uma exceção (caminho do servidor, nome de arquivo, erro
# do SQLite) não vai na medida, que a rota devolve e a rodada guarda. Vai um texto fixo com uma referência curta
# ("ref. 1a2b3c4d"); o detalhe fica no log do servidor, com a mesma referência.
log = logging.getLogger('vlado.fidelidade')
DETALHE_DA_RECUSA = 'A conferência técnica recusou esta evidência; o detalhe está no registro do servidor'
ERRO_DO_INDICE = 'O índice desta rodada não abriu para a conferência; o detalhe está no registro do servidor'


def _referencia(exc) -> str:
    """A referência do erro no log. Sai do próprio texto, e não do acaso, porque a medida é nomeada pelo hash dela: o
    mesmo erro dá a mesma referência, e a mesma rodada, a mesma medida (e o mesmo arquivo)."""
    return hashlib.sha256(f'{type(exc).__name__}: {exc}'.encode('utf-8', 'replace')).hexdigest()[:8]

# --- prazo da medida ligada à publicação --------------------------------------------------------------------------
# Decisão do Maestro (03/12): na Mesa, a medida roda logo depois do fim da conversa publicada, sem segurar esse fim e
# com tempo limitado (``apos_publicacao``). O prazo é cooperativo: as voltas longas conferem ``_no_prazo()`` e as
# consultas ao índice passam pelo controle de progresso do SQLite; vencido o prazo, a medida para e nada se grava.
# Fora de ``apos_publicacao`` (a rota, o comando, os testes) não há prazo. Como a medida não segura o fim, o prazo só
# limita o trabalho em segundo plano: a rodada sintética grande (200 documentos, 6000 páginas, 477 registros de
# ferramenta, 480 evidências) mediu 8,0 s no servidor, e 30 s deixam folga para uma máquina mais lenta.
LIMITE_APOS_PUBLICACAO_S = 30.0
TENTAR_DE_NOVO_EM_S = 2  # a rota que responde "medindo" diz à tela quando pedir de novo
_PRAZO = contextvars.ContextVar('fidelidade_prazo', default=None)


class TempoEsgotado(Exception):
    """O prazo da medida venceu, ou pediram para parar, antes do fim: nada foi gravado."""


def _vencido():
    prazo = _PRAZO.get()
    return prazo is not None and bool(prazo())


def _no_prazo():
    if _vencido():
        raise TempoEsgotado()


def _no_prazo_e(valor):
    """``_no_prazo`` inside a comprehension: checks the deadline and returns ``valor``."""
    _no_prazo()
    return valor


def _com_prazo(con):
    """Com prazo, a consulta longa ao índice também para nele (``sqlite3.OperationalError: interrupted``)."""
    if _PRAZO.get() is not None:
        con.set_progress_handler(_vencido, 10_000)
    return con


# --- medida em curso -----------------------------------------------------------------------------------------------
# Enquanto uma medida da rodada roda neste processo (o servidor da Mesa), a ligada à publicação ou a que a rota pediu
# em segundo plano (desde que entra na fila), a rodada fica marcada: a rota responde "medindo" em vez de pedir outra,
# o apagamento definitivo espera (a medida lê a rodada e grava nela) e ``aguardar_fim``, nos testes, espera por ela.
# Quem chama ``apos_publicacao`` põe a marca antes do fim da conversa, para quem vê esse fim nunca a perder; a rota a
# põe no próprio pedido, sob a trava compartilhada da Mesa, que o apagamento definitivo (com a exclusiva) não cruza.
_EM_CURSO = Counter()
_TRAVA_EM_CURSO = threading.Lock()
_CONDICAO = threading.Condition(_TRAVA_EM_CURSO)


@functools.lru_cache(maxsize=64)
def _raiz(root):
    return os.path.normcase(str(Path(root).resolve()))


def _chave(root, caso, rodada, revisao):
    return (_raiz(root), caso, rodada, revisao)


def _desmarcar(chave):
    """Tira uma marca de ``chave`` (com ``_CONDICAO`` tomada) e avisa quem espera."""
    _EM_CURSO[chave] -= 1
    if _EM_CURSO[chave] <= 0:
        del _EM_CURSO[chave]
    _CONDICAO.notify_all()


@contextmanager
def em_medicao(root, caso, rodada, revisao):
    """Marca como em curso, enquanto o bloco roda, a medida de ``revisao`` da rodada (ver ``em_curso``)."""
    chave = _chave(root, caso, rodada, revisao)
    with _CONDICAO:
        _EM_CURSO[chave] += 1
    try:
        yield
    finally:
        with _CONDICAO:
            _desmarcar(chave)


def em_curso(root, caso, rodada=None, revisao=None):
    """Se há neste processo medida em curso no caso (e na rodada e na revisão, quando dadas): a ligada à publicação
    ou a pedida pela rota, na fila ou rodando."""
    if not _EM_CURSO:  # quase sempre: nada a resolver
        return False
    raiz = _raiz(root)
    with _TRAVA_EM_CURSO:
        return any(r == raiz and c == caso and rodada in (None, ro) and revisao in (None, rv)
                   for r, c, ro, rv in _EM_CURSO)


def _taxa(parte, todo):
    return round(parte / todo, 4) if todo else None


def _normal(texto):
    """Sem acento, em minúsculas e com os espaços juntados: a comparação de nomes e consultas."""
    sem_acento = ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c))
    return ' '.join(sem_acento.casefold().split())


def _palavras(texto):
    return set(re.findall(r'\w+', _normal(texto)))


def _limitar(itens):
    return list(itens)[:MAXIMO_ITENS]


# --- leitura dos registros da rodada ------------------------------------------------------------------------------

def _ler_revisao(run, caso, rodada, revisao):
    """``registros.json`` da revisão pedida, conferido contra o hash do manifesto dela e contra o esquema. Não
    revalida a cadeia inteira (``registros_achados.carregar``): uma evidência inválida é o que se quer medir, e
    ``carregar`` recusaria a revisão inteira por causa dela."""
    identificador(revisao)
    pasta = dentro(base(run), f'revisoes/{revisao}')
    if not pasta.is_dir():
        raise ValueError('Revisão inexistente nesta rodada.')
    caminho_manifesto = dentro(pasta, 'manifesto.json')
    if not caminho_manifesto.is_file():
        raise ValueError('Manifesto da revisão ausente; nada foi medido.')
    manifesto = ler_json(caminho_manifesto)
    caminho = dentro(pasta, 'registros.json')
    bruto = caminho.read_bytes() if caminho.is_file() else None
    if bruto is None or hashlib.sha256(bruto).hexdigest() != manifesto.get('registros_sha256'):
        raise ValueError('registros.json da revisão ausente ou divergente do manifesto; nada foi medido.')
    data = json.loads(bruto.decode('utf-8-sig'))
    validar_esquema(data)
    if ((data['caso_id'], data['rodada'], data['revisao']) != (caso, rodada, revisao)
            or (manifesto.get('caso_id'), manifesto.get('rodada'), manifesto.get('revisao')) != (caso, rodada, revisao)):
        raise ValueError('A revisão pertence a outro caso ou rodada.')
    return data, manifesto


# Registro de ferramenta acima deste tamanho passa pelo caminho curto de ``_registro_de_ferramenta``. A busca guarda
# a cobertura do corpus inteiro (num corpus de 200 documentos e 6000 páginas, ~1,4 MB por registro, 96% dele), que a
# medida não usa; interpretar centenas de registros assim custava a maior parte do tempo da medida.
REGISTRO_GRANDE = 256 * 1024
_DO_RESULTADO = {'buscar': ('consulta_recebida', 'resultados'), 'ler': ('passagem',),
                 'texto': ('referencia', 'localizador', 'documento_id'),
                 'imagem': ('referencia', 'localizador', 'documento_id')}


def _registro_de_ferramenta(texto):
    """O registro como o backend o grava (``comum.escrever_json``: indentação de 2 espaços; chaves ``acao``,
    ``argumentos`` e ``resultado``, nessa ordem). O pequeno é lido inteiro. O grande, pelo caminho curto: só os
    valores de que a medida precisa (``_DO_RESULTADO``), cada um decodificado a partir da sua chave, achada pela
    indentação. Dentro de um texto JSON não há quebra de linha crua, então "quebra, 2 espaços e a chave" só pode ser
    chave do primeiro nível, e "quebra, 4 espaços e a chave" depois da chave ``resultado`` só pode ser chave dele
    (os argumentos do modelo vêm antes e não forjam nada). Sem as âncoras (outro formato), lê o registro inteiro."""
    if len(texto) < REGISTRO_GRANDE:
        return json.loads(texto)
    decodificar = json.JSONDecoder().raw_decode

    def valor(chave, nivel, desde):
        ancora = '\n' + '  ' * nivel + json.dumps(chave) + ': '
        posicao = texto.find(ancora, desde)
        return (None, False) if posicao < 0 else (decodificar(texto, posicao + len(ancora))[0], True)

    inicio = texto.find('\n  "resultado": ')
    acao, achou = valor('acao', 1, 0)
    if inicio < 0 or not achou or not isinstance(acao, str):
        return json.loads(texto)
    argumentos, _ = valor('argumentos', 1, 0)
    resultado = {}
    for chave in _DO_RESULTADO.get(acao, ()):
        conteudo, achou = valor(chave, 2, inicio)
        if achou:
            resultado[chave] = conteudo
    return {'acao': acao, 'argumentos': argumentos, 'resultado': resultado}


def ferramentas_da_rodada(run):
    """O que as chamadas de ferramenta do modelo desta rodada devolveram, dos registros que o backend grava
    (``saidas/codex_ferramenta_N.json``). Só a chamada que deu certo tem registro; uma busca com erro de consulta
    fica registrada sem resultados.

    ``buscas``: as consultas, na ordem. ``devolvidas``: referência de rodada de cada passagem que uma busca devolveu.
    ``lidas``: referência de rodada de cada leitura (``ler``, que traz a unidade inteira; ``texto``; ``imagem``)."""
    caminhos = sorted((run / 'saidas').glob('codex_ferramenta_*.json'))
    resumo = hashlib.sha256()
    info = {'registros': len(caminhos), 'ilegiveis': 0, 'buscas': [], 'devolvidas': {}, 'lidas': {}}
    for caminho in caminhos:
        _no_prazo()
        bruto = caminho.read_bytes()
        resumo.update(caminho.name.encode('utf-8') + b'\0' + hashlib.sha256(bruto).digest())
        try:
            registro = _registro_de_ferramenta(bruto.decode('utf-8-sig'))
        except ValueError:
            info['ilegiveis'] += 1
            continue
        if not isinstance(registro, dict):
            info['ilegiveis'] += 1
            continue
        acao = registro.get('acao')
        resultado = registro.get('resultado') if isinstance(registro.get('resultado'), dict) else {}
        argumentos = registro.get('argumentos') if isinstance(registro.get('argumentos'), dict) else {}
        if acao == 'buscar':
            consulta = resultado.get('consulta_recebida')
            consulta = consulta if isinstance(consulta, str) else argumentos.get('consulta')
            if isinstance(consulta, str):
                info['buscas'].append(consulta)
            for hit in resultado.get('resultados') or []:
                if isinstance(hit, dict) and isinstance(hit.get('referencia'), str):
                    info['devolvidas'].setdefault(hit['referencia'], {
                        'documento_id': hit.get('documento_id'), 'pagina_pdf': hit.get('pagina_pdf'),
                        'referencia_sqlite': hit.get('referencia_sqlite')})
        elif acao == 'ler':
            passagem = resultado.get('passagem') if isinstance(resultado.get('passagem'), dict) else {}
            if isinstance(passagem.get('referencia'), str):
                info['lidas'][passagem['referencia']] = {
                    'acao': 'ler', 'documento_id': passagem.get('documento_id'),
                    'pagina_pdf': passagem.get('pagina_pdf'), 'referencia_sqlite': passagem.get('referencia_sqlite')}
        elif acao in ('texto', 'imagem') and isinstance(resultado.get('referencia'), str):
            # A página que a ferramenta abriu, do localizador do resultado («página física PDF N»), não do argumento (F1
            # da Coruja na 1b6d929b): a imagem reaberta só com a referência de uma leitura não traz pagina, e o registro
            # dela, com a mesma referência, toma o lugar do primeiro; pelo argumento, a página saía da cobertura.
            localizador = str(resultado.get('localizador') or '')
            faixa = re.fullmatch(r'linhas ([0-9]+)-([0-9]+)', localizador)
            pagina = re.fullmatch(r'página física PDF ([0-9]+)', localizador)
            info['lidas'][resultado['referencia']] = {
                'acao': acao, 'documento_id': resultado.get('documento_id'),
                'pagina_pdf': int(pagina[1]) if acao == 'imagem' and pagina else None, 'referencia_sqlite': None,
                'linhas': [int(faixa[1]), int(faixa[2])] if acao == 'texto' and faixa else None}
    info['sha256'] = resumo.hexdigest()
    return info


def _estado_do_fluxo(run, caso, rodada):
    """O estado que o backend grava a cada etapa (``Fluxo.checkpoint``); vazio quando falta ou é de outra rodada."""
    caminho = run / 'saidas/codex_fluxo_estado.json'
    try:
        estado = ler_json(caminho) if caminho.is_file() else {}
    except (OSError, ValueError):
        return {}
    if not isinstance(estado, dict) or estado.get('caso') != caso or estado.get('rodada') != rodada:
        return {}
    return estado


def _plano_aceito(run, estado):
    """O plano que a etapa ``plano`` aceitou (conferido pelo hash que o estado do fluxo guardou); numa rodada do agente
    de chat, o ``02_plano.md``. Devolve (identidade, texto); texto None quando o arquivo diverge."""
    artefato = (estado.get('etapas') or {}).get('plano') if isinstance(estado.get('etapas'), dict) else None
    if isinstance(artefato, dict) and isinstance(artefato.get('arquivo'), str):
        try:
            caminho = dentro(run, artefato['arquivo'])
        except ValueError:
            caminho = None
        if caminho is not None and caminho.is_file() and sha256(caminho) == artefato.get('sha256'):
            return {'arquivo': artefato['arquivo'], 'sha256': artefato['sha256']}, caminho.read_text(encoding='utf-8-sig')
        return {'arquivo': artefato['arquivo'], 'sha256': artefato.get('sha256'), 'divergente': True}, None
    for relativo in ('02_plano.md', 'saidas/02_plano.md'):
        caminho = dentro(run, relativo)
        if caminho.is_file():
            return {'arquivo': relativo, 'sha256': sha256(caminho)}, caminho.read_text(encoding='utf-8-sig')
    return None, None


def _briefing(run, data):
    """O artefato da síntese desta revisão (briefing ou insuficiência): o do último evento ``sintese`` da procedência.
    (None, None) quando a revisão não tem síntese; recusa o arquivo que diverge do hash registrado."""
    eventos = [e for e in data['procedencia'] if e['etapa'] == 'sintese']
    if not eventos:
        return None, None
    por_arquivo = {a['arquivo']: a for a in data['artefatos']}
    candidatos = [por_arquivo[p] for p in eventos[-1]['artefatos']
                  if p in por_arquivo and por_arquivo[p]['tipo'] in ('briefing', 'insuficiencia')]
    if not candidatos:
        return None, None
    artefato = candidatos[-1]
    caminho = dentro(run, artefato['arquivo'])
    if not caminho.is_file() or sha256(caminho) != artefato['sha256']:
        raise ValueError('Briefing da revisão ausente ou com hash divergente; nada foi medido.')
    return ({'arquivo': artefato['arquivo'], 'sha256': artefato['sha256'], 'tipo': artefato['tipo']},
            caminho.read_text(encoding='utf-8-sig'))


def referencias_por_evidencia(data, estado, ferramentas):
    """{E-ID: referência de rodada}: a do estado do fluxo, que é a que a síntese conferiu; sem ele (rodada antiga ou
    estado perdido), a das leituras ``ler`` registradas, pela referência nativa do índice de cada evidência."""
    salvas = estado.get('referencias_por_evidencia')
    if isinstance(salvas, dict) and salvas:
        return {k: v for k, v in salvas.items() if isinstance(k, str) and isinstance(v, str)}
    nativas = {l['referencia_sqlite']: ref for ref, l in ferramentas['lidas'].items() if l.get('referencia_sqlite')}
    mapa = {}
    for evidencia in data['evidencias']:
        indice = evidencia.get('indice')
        if isinstance(indice, dict) and indice.get('referencia') in nativas:
            mapa[evidencia['id']] = nativas[indice['referencia']]
    return mapa


# --- citações (taxa de citação inválida) --------------------------------------------------------------------------

# Recusas de ``registros_achados._conferir_evidencia`` que dizem o motivo sozinhas (pelo começo da mensagem). As
# demais recusas de uma evidência indexada se classificam relendo a passagem (``motivo_da_evidencia``).
_MOTIVO_PELA_MENSAGEM = (
    (('Original fora do snapshot', 'Fonte/artefato indisponível', 'Fonte textual fora do snapshot'), 'fonte_divergente'),
    (('Texto requer intervalo', 'Evidência indexada sem identidade', 'Página/unidade textual',
      'Intervalo de linhas inválido'), 'localizador_inexistente'),
)


def motivo_da_evidencia(evidencia, erro, ler):
    """Por que uma evidência que a conferência recusou (com ``erro``) é inválida. ``ler(referencia_nativa)`` devolve a
    passagem do índice (``ler_passagem`` sem registro) ou levanta quando ela não existe. Motivos: fonte_divergente,
    passagem_inexistente, localizador_divergente, localizador_fora_da_passagem, localizador_inexistente,
    trecho_fora_da_passagem, indice_divergente, localizador_visual_invalido e outro."""
    mensagem = str(erro)
    for comecos, motivo in _MOTIVO_PELA_MENSAGEM:
        if mensagem.startswith(comecos):
            return motivo
    if evidencia.get('modo') == 'visual':
        return 'localizador_visual_invalido'
    indice = evidencia.get('indice')
    if evidencia.get('modo') != 'indexada' or not isinstance(indice, dict):
        return 'trecho_fora_da_passagem' if mensagem.startswith('Trecho literal') else 'outro'
    try:
        resultado = ler(indice.get('referencia'))
    except _ERROS_DE_LEITURA:
        return 'passagem_inexistente'
    try:
        passagem, local = resultado['passagem'], evidencia['localizador']
        if (passagem.get('documento_id') != evidencia.get('documento_id')
                or passagem.get('fonte_textual') != evidencia.get('fonte_textual')
                or passagem.get('pagina_pdf') != local.get('pagina_pdf')):
            return 'localizador_divergente'
        inicio, fim = local['linha_inicio'], local['linha_fim']
        if not (type(inicio) is int and type(fim) is int and passagem['linha_inicio'] <= inicio <= fim <= passagem['linha_fim']):
            return 'localizador_fora_da_passagem'
        linhas = {x['linha']: x['texto'] for x in resultado['unidade_completa']}
        selecionado = '\n'.join(linhas.get(n, '') for n in range(inicio, fim + 1))
        trecho = evidencia.get('trecho')
        if not trecho_no_intervalo(trecho, selecionado):
            return 'trecho_fora_da_passagem'
    except (KeyError, TypeError, AttributeError):
        return 'localizador_fora_da_passagem'
    return 'indice_divergente'


CHAVES_DO_LOCALIZADOR = ('tipo', 'pagina_pdf', 'linha_inicio', 'linha_fim', 'descricao')


def localizador_da_evidencia(evidencia):
    """O localizador gravado na evidência, com as chaves que ele tiver entre ``CHAVES_DO_LOCALIZADOR`` e os valores
    como gravados (a descrição cortada em 500 caracteres); None quando a evidência não grava localizador."""
    bruto = evidencia.get('localizador')
    if not isinstance(bruto, dict):
        return None
    saida = {chave: bruto[chave] for chave in CHAVES_DO_LOCALIZADOR if chave in bruto}
    if isinstance(saida.get('descricao'), str):
        saida['descricao'] = saida['descricao'][:500]
    return saida


def medir_evidencias(evidencias, conferir, ler, indice_disponivel=True, achados_por_evidencia=None):
    """Cada evidência dos achados pela regra da publicação. ``conferir(evidencia)`` levanta quando ela é inválida.
    Sem índice, as evidências indexadas ficam ``nao_conferidas`` (não contam como inválidas). Cada inválida leva o
    localizador gravado nela (omitido se ela não grava) e os achados ligados a ela (``achados_por_evidencia``:
    {E-ID: {A-ID}}, pelos vínculos da revisão)."""
    achados_por_evidencia = achados_por_evidencia or {}
    itens, validas, visuais, nao_conferidas = [], 0, 0, 0
    recusas = {}  # ref -> (o texto cru, as evidências): uma linha de log por erro distinto, não por evidência
    for evidencia in evidencias:
        _no_prazo()
        if evidencia.get('modo') == 'indexada' and not indice_disponivel:
            nao_conferidas += 1
            continue
        try:
            conferir(evidencia)
        except _ERROS_DE_LEITURA as exc:
            ref = _referencia(exc)
            recusas.setdefault(ref, (f'{type(exc).__name__}: {exc}', []))[1].append(evidencia.get('id'))
            item = {'evidencia_id': evidencia.get('id'), 'documento_id': evidencia.get('documento_id'),
                    'motivo': motivo_da_evidencia(evidencia, exc, ler), 'detalhe': f'{DETALHE_DA_RECUSA} (ref. {ref}).',
                    'ref': ref, 'achados': sorted(achados_por_evidencia.get(evidencia.get('id'), ()))}
            localizador = localizador_da_evidencia(evidencia)
            if localizador is not None:
                item['localizador'] = localizador
            itens.append(item)
            continue
        validas += 1
        visuais += evidencia.get('modo') == 'visual'
    for ref, (texto, ids) in recusas.items():
        log.warning('fidelidade: %d evidência(s) recusada(s) na conferência (ref %s; %s): %s',
                    len(ids), ref, ', '.join(map(str, ids[:5])) + (' e outras' if len(ids) > 5 else ''), texto)
    conferidas = len(evidencias) - nao_conferidas
    return {'total': len(evidencias), 'conferidas': conferidas, 'validas': validas, 'invalidas': len(itens),
            'taxa_invalida': _taxa(len(itens), conferidas), 'visuais': visuais, 'nao_conferidas': nao_conferidas,
            'itens': _limitar(itens),
            'observacao': 'Evidência visual: o programa confere a página e a região, não o trecho; conferir no original.'}


def medir_fontes_do_briefing(texto, ferramentas, existe_no_indice):
    """Cada ``[fonte:...]`` do briefing (cada ocorrência é uma citação) contra as leituras registradas da rodada.
    ``existe_no_indice(referencia_nativa)``: True, False ou None (índice indisponível)."""
    validas, fora_da_forma = marcas_de_fonte(texto)
    ocorrencias, fora_da_forma = Counter(m.strip() for m in validas), Counter(fora_da_forma)
    total = sum(ocorrencias.values()) + sum(fora_da_forma.values())
    if not ferramentas['registros']:
        return {'estado': 'sem_registro_de_ferramentas', 'total': total, 'invalidas': None, 'taxa_invalida': None,
                'itens': []}
    itens, invalidas = [], 0
    for referencia, vezes in sorted(ocorrencias.items()):
        lida = ferramentas['lidas'].get(referencia)
        devolvida = ferramentas['devolvidas'].get(referencia)
        if lida is not None:
            if not (lida['acao'] == 'ler' and lida.get('referencia_sqlite')
                    and existe_no_indice(lida['referencia_sqlite']) is False):
                continue
            motivo = 'passagem_inexistente'
        elif devolvida is not None:
            motivo = 'fonte_so_devolvida_pela_busca'
        else:
            motivo = 'fonte_inexistente'
        invalidas += vezes
        item = {'referencia': referencia[:80], 'ocorrencias': vezes, 'motivo': motivo}
        # Onde está a fonte citada, quando a rodada a viu: vale o registro da leitura; sem ela, o da busca.
        for registro in (lida, devolvida):
            if registro is None:
                continue
            if 'documento_id' not in item and isinstance(registro.get('documento_id'), str):
                item['documento_id'] = registro['documento_id']
            if 'pagina_pdf' not in item and type(registro.get('pagina_pdf')) is int:
                item['pagina_pdf'] = registro['pagina_pdf']
        itens.append(item)
    # Sem fechar, vazia, cortada por quebra de linha ou acima de 200 caracteres: não aponta para leitura nenhuma (B1 da Coruja
    # sobre c0cab8ed). A referência é o começo da marca, até 40 caracteres.
    for referencia, vezes in sorted(fora_da_forma.items()):
        invalidas += vezes
        itens.append({'referencia': referencia, 'ocorrencias': vezes, 'motivo': 'marca_fora_da_forma'})
    return {'estado': 'medido', 'total': total, 'invalidas': invalidas, 'taxa_invalida': _taxa(invalidas, total),
            'itens': _limitar(itens)}


def medir_documentos_no_texto(texto, ids_do_corpus):
    """IDs no formato dos do corpus (letra maiúscula e três ou mais algarismos, como D001 e W001) escritos no
    briefing fora das marcas ``[A...@v...]`` e ``[fonte:...]``; inválido o que não existe no corpus. As letras A e E
    são dos achados e das evidências e ficam de fora."""
    letras = sorted({i[0] for i in ids_do_corpus if _RE_ID_FORMATO.fullmatch(i)} - {'A', 'E'})
    if not letras:
        return {'total': 0, 'invalidas': 0, 'taxa_invalida': None, 'itens': []}
    limpo = _RE_FONTE.sub(' ', _RE_MARCA.sub(' ', texto))
    citados = Counter(re.findall(r'(?<![\w-])([' + ''.join(letras) + r'][0-9]{3,})(?![\w-])', limpo))
    ausentes = {i: n for i, n in citados.items() if i not in ids_do_corpus}
    invalidas = sum(ausentes.values())
    return {'total': sum(citados.values()), 'invalidas': invalidas, 'taxa_invalida': _taxa(invalidas, sum(citados.values())),
            'itens': _limitar({'documento_id': i, 'ocorrencias': n, 'motivo': 'documento_inexistente'}
                              for i, n in sorted(ausentes.items()))}


# --- plano (aderência) --------------------------------------------------------------------------------------------

def frentes_do_plano(texto):
    """As frentes de busca do plano, em blocos de texto. Cada linha que abre uma "Frente" (título, item de lista ou
    negrito) começa um bloco; sem nenhuma, cada item numerado do primeiro nível; sem os dois, o plano inteiro é um
    bloco só. Um bloco termina na frente seguinte ou, antes dela, num título de nível igual ou maior que o dele (ou
    em qualquer título, quando a frente abriu num item de lista)."""
    linhas = texto.splitlines()
    inicios = [i for i, linha in enumerate(linhas) if _no_prazo_e(_RE_INICIO_FRENTE.match(linha))]
    if not inicios:
        inicios = [i for i, linha in enumerate(linhas) if _no_prazo_e(_RE_ITEM_NUMERADO.match(linha))]
    if not inicios:
        return [texto] if texto.strip() else []
    blocos = []
    for n, inicio in enumerate(inicios):
        fim = inicios[n + 1] if n + 1 < len(inicios) else len(linhas)
        proprio = _RE_TITULO_MD.match(linhas[inicio])
        for j in range(inicio + 1, fim):
            _no_prazo()
            titulo = _RE_TITULO_MD.match(linhas[j])
            if titulo and (proprio is None or len(titulo.group(1)) <= len(proprio.group(1))):
                fim = j
                break
        blocos.append('\n'.join(linhas[inicio:fim]))
    return blocos


def _titulo(bloco):
    primeira = next((linha for linha in bloco.splitlines() if linha.strip()), '')
    limpa = re.sub(r'^\s*(?:#{1,6}\s*|[-*+]\s+|[0-9]+[.)]\s+)?', '', primeira).replace('**', '').replace('__', '')
    return limpa.strip()[:120]


def nomes_dos_documentos(documentos):
    """[{'id', 'nomes'}]: os nomes pelos quais um texto pode citar cada documento do corpus. O nome do arquivo
    inteiro sempre; sem a extensão, só quando tem cara de nome de arquivo (6 ou mais caracteres com algarismo, "_",
    "-" ou "."), para uma palavra comum como "contrato" não virar citação."""
    saida = []
    for documento in documentos:
        nomes = set()
        for bruto in (documento.get('arquivo'), documento.get('nome_recebido')):
            if not isinstance(bruto, str) or not bruto or bruto.startswith(('http://', 'https://')):
                continue
            nome = Path(bruto).name
            nomes.add(_normal(nome))
            raiz = Path(nome).stem
            if len(raiz) >= 6 and re.search(r'[0-9_.-]', raiz):
                nomes.add(_normal(raiz))
        saida.append({'id': documento['id'], 'nomes': sorted(n for n in nomes if n)})
    return saida


def documentos_citados(texto, documentos):
    """IDs do corpus que o texto cita, pelo ID (como palavra) ou por um dos nomes de ``nomes_dos_documentos``."""
    normal = _normal(texto)
    citados = set()
    for documento in documentos:
        if re.search(r'(?<![\w-])' + re.escape(documento['id']) + r'(?![\w-])', texto) or any(
                nome in normal for nome in documento['nomes']):
            citados.add(documento['id'])
    return sorted(citados)


def consultas_planejadas(bloco):
    vistas = []
    for grupo in _RE_CONSULTA.findall(bloco):
        consulta = next(g for g in grupo if g).strip()
        if _palavras(consulta) and consulta not in vistas:
            vistas.append(consulta)
    return vistas


def consulta_feita(planejada, buscas):
    """A consulta do plano foi feita quando todas as palavras dela estão numa mesma busca da rodada (a ordem, as aspas
    e os operadores da busca não contam)."""
    palavras = _palavras(planejada)
    return any(palavras <= (b if isinstance(b, frozenset) else _palavras(b)) for b in buscas)


def _buscas_normais(buscas):
    """As palavras de cada busca distinta, normalizadas uma vez só: ``consulta_feita`` as recebe prontas (o plano
    compara cada consulta planejada com todas as buscas da rodada)."""
    return None if buscas is None else list(dict.fromkeys(frozenset(_palavras(b)) for b in buscas))


def medir_plano(texto, documentos, achados_por_documento, no_briefing, buscas, lidos):
    """Aderência ao plano. ``documentos``: de ``nomes_dos_documentos``. ``achados_por_documento``: {doc: {A-ID}} pelas
    evidências; ``no_briefing``: os A-ID incluídos ou fora do briefing; ``buscas``: as consultas da rodada (None sem
    registro de ferramentas); ``lidos``: os documentos com alguma leitura registrada (None sem registro)."""
    buscas = _buscas_normais(buscas)
    frentes = []
    for numero, bloco in enumerate(frentes_do_plano(texto), 1):
        _no_prazo()  # a plan with thousands of fronts: the deadline is checked on each one
        docs = documentos_citados(bloco, documentos)
        achados = sorted(set().union(*(achados_por_documento.get(d, set()) for d in docs))) if docs else []
        planejadas = consultas_planejadas(bloco)
        frentes.append({'numero': numero, 'titulo': _titulo(bloco), 'documentos': docs, 'achados': achados,
                        'achados_no_briefing': [a for a in achados if a in no_briefing],
                        'consultas_planejadas': _limitar(planejadas),
                        'consultas_nao_feitas': None if buscas is None else _limitar(
                            c for c in planejadas if not consulta_feita(c, buscas)),
                        'sem_achado': (not achados) if docs else None})
    do_plano = documentos_citados(texto, documentos)
    sem_achado = [d for d in do_plano if not achados_por_documento.get(d)]
    planejadas = consultas_planejadas(texto)
    nao_feitas = None if buscas is None else [c for c in planejadas if not consulta_feita(c, buscas)]
    mensuraveis = [f for f in frentes if f['sem_achado'] is not None]
    return {'estado': 'medido', 'frentes': frentes, 'frentes_total': len(frentes),
            'frentes_com_documento': len(mensuraveis),
            'frentes_sem_achado': sum(bool(f['sem_achado']) for f in mensuraveis),
            'taxa_frentes_sem_achado': _taxa(sum(bool(f['sem_achado']) for f in mensuraveis), len(mensuraveis)),
            'documentos_do_plano': do_plano, 'documentos_sem_achado': sem_achado,
            'taxa_documentos_sem_achado': _taxa(len(sem_achado), len(do_plano)),
            'documentos_sem_leitura': None if lidos is None else [d for d in do_plano if d not in lidos],
            'consultas_planejadas': len(planejadas),
            'consultas_nao_feitas': None if nao_feitas is None else _limitar(nao_feitas),
            'taxa_consultas_nao_feitas': None if nao_feitas is None else _taxa(len(nao_feitas), len(planejadas)),
            'observacao': ('Frente sem documento do corpus identificável (por ID ou nome de arquivo) fica fora da '
                           'taxa de frentes. Achado conta para o documento de qualquer evidência dele.')}


# --- síntese ------------------------------------------------------------------------------------------------------

def medir_sintese(texto, data, ref_por_evidencia):
    """Erros que nascem na síntese e se veem sem modelo, no briefing ``texto`` da revisão ``data``.
    ``ref_por_evidencia``: {E-ID: referência de rodada}; vazio quando não há como ligar a ``[fonte:...]`` à evidência
    (as duas conferências que dependem disso ficam None)."""
    principal, lista = secao_fora_do_briefing(texto)
    lista = lista or ''
    finais = {c['id']: c['versoes'][-1]['versao'] for c in data['achados']}
    destinos = {(d['achado_id'], d['versao']): d['destino'] for d in data['destinos']}
    marcas = [(m.group(1), int(m.group(2)), 'texto') for m in _RE_MARCA.finditer(principal)]
    marcas += [(m.group(1), int(m.group(2)), 'lista') for m in _RE_MARCA.finditer(lista)]
    sem_incluido = []
    for achado, versao, secao in sorted(set(marcas)):
        destino = destinos.get((achado, versao))
        if destino == 'incluido':
            continue
        if achado not in finais:
            motivo = 'achado_inexistente'
        elif destino is not None:
            motivo = 'destino_' + destino
        elif versao != finais[achado]:
            motivo = 'versao_sem_destino'
        else:
            motivo = 'sem_destino'
        sem_incluido.append({'marca': f'{achado}@v{versao}', 'secao': secao, 'motivo': motivo})
    incluidos = sorted(k for k, d in destinos.items() if d == 'incluido')
    # MESA.md: o incluído aparece no texto principal com [A001@vN]; a publicação só exige a marca em algum lugar do
    # briefing, e a marca (ou "A001 v1") só na lista passa por ela.
    fora_do_texto = [(a, v) for a, v in incluidos if f'[{a}@v{v}]' not in principal]
    so_na_lista = [f'{a}@v{v}' for a, v in fora_do_texto if f'[{a}@v{v}]' in lista or citado_na_lista(lista, a, v)]
    sem_marca = [f'{a}@v{v}' for a, v in fora_do_texto if f'{a}@v{v}' not in so_na_lista]
    sem_fonte = fontes_sem_evidencia = None
    if ref_por_evidencia:
        no_texto = {m.strip() for m in marcas_de_fonte(principal)[0]}
        sem_fonte = []
        for a, v in incluidos:
            suporte = {ref_por_evidencia.get(x['evidencia_id']) for x in data['vinculos']
                       if (x['achado_id'], x['versao'], x['papel']) == (a, v, 'suporte')} - {None}
            if not suporte & no_texto:
                sem_fonte.append(f'{a}@v{v}')
        publicadas = {ref_por_evidencia[e['id']] for e in data['evidencias'] if e['id'] in ref_por_evidencia}
        validas, fora_da_forma = marcas_de_fonte(texto)
        fontes_sem_evidencia = sorted(({m.strip() for m in validas} | set(fora_da_forma)) - publicadas)
    erros = (len(sem_incluido) + len(so_na_lista) + len(sem_marca) + len(sem_fonte or ())
             + len(fontes_sem_evidencia or ()))
    return {'estado': 'medido', 'marcas': len(set(marcas)), 'marca_sem_incluido': {
                'total': len(sem_incluido), 'itens': _limitar(sem_incluido)},
            'incluidos': len(incluidos), 'incluido_so_na_lista': _limitar(so_na_lista),
            'incluido_sem_marca': _limitar(sem_marca),
            'incluido_sem_fonte_no_texto': None if sem_fonte is None else _limitar(sem_fonte),
            'fontes_sem_evidencia': None if fontes_sem_evidencia is None else _limitar(
                r[:80] for r in fontes_sem_evidencia),
            'erros': erros,
            'observacao': ('Texto principal: o briefing até o título "Outros achados sustentados"; lista: dali em '
                           'diante. Incluído só na lista: a marca [A001@v1], ou "A001 v1", só aparece na lista. '
                           'Cada marca conta uma vez por seção.')}


def nao_medido_sem_pessoa():
    return {'taxa_de_suporte': {'estado': NAO_MEDIDO, 'motivo': (
                'Exige julgar, afirmação por afirmação, se o trecho citado sustenta a redação. A revisão da própria '
                'IA (r2) não é independente e não entra nesta conta.')},
            'indice_de_severidade_de_alucinacao': {'estado': NAO_MEDIDO, 'motivo': (
                'Exige classificar cada alucinação por gravidade (pesos 1, 2 e 3), afirmação por afirmação.')}}


# --- cobertura do corpus (0c3) ------------------------------------------------------------------------------------

def _juntar(intervalos):
    """Intervalos de inteiros [a, b] (inclusivos), em ordem e juntados quando se tocam."""
    saida = []
    for a, b in sorted(intervalos):
        if saida and a <= saida[-1][1] + 1:
            saida[-1][1] = max(saida[-1][1], b)
        else:
            saida.append([a, b])
    return saida


def _menos(base, tirar):
    """As partes dos intervalos ``base`` fora dos intervalos ``tirar`` (os dois já juntados)."""
    saida = []
    for a, b in base:
        inicio = a
        for c, d in tirar:
            if d < inicio or c > b:
                continue
            if c > inicio:
                saida.append([inicio, c - 1])
            inicio = max(inicio, d + 1)
            if inicio > b:
                break
        if inicio <= b:
            saida.append([inicio, b])
    return saida


def _tamanho(intervalos):
    return sum(b - a + 1 for a, b in intervalos)


def _faixas(numeros):
    return _juntar([n, n] for n in numeros)


def unidades_e_trechos(con):
    """As unidades do índice (página de PDF ou seção/arquivo) e as passagens de cada uma, numa leitura só."""
    unidades = [{'unidade_id': uid, 'documento_id': doc, 'ordem': ordem, 'pagina_pdf': pagina, 'estado': estado}
                for uid, doc, ordem, pagina, estado in con.execute('''
                  SELECT u.unidade_id, f.documento_id, u.ordem, u.pagina_pdf, u.estado
                  FROM unidades u JOIN fontes f USING(fonte_id) ORDER BY f.documento_id, f.arquivo, u.ordem''')]
    trechos = con.execute('SELECT unidade_id, referencia, linha_inicio, linha_fim FROM trechos').fetchall()
    return unidades, trechos


def _situacao(com_texto, alcancadas, nunca_alcancadas):
    if not com_texto:
        return 'sem_texto'
    if not alcancadas:
        return 'nunca_alcancado'
    return 'parcial' if nunca_alcancadas else 'integral'


def medir_cobertura(documentos_ids, unidades, trechos, ferramentas, achados_por_documento, no_briefing):
    """Cobertura do corpus pela rodada (0c3): os documentos que nenhum achado cita e os lidos só em parte.

    ``unidades`` e ``trechos``: de ``unidades_e_trechos`` (None sem índice). ``ferramentas``: de
    ``ferramentas_da_rodada``. ``achados_por_documento``: {doc: {A-ID}} pelas evidências da revisão; ``no_briefing``:
    os A-ID no briefing (incluídos ou fora dele), ou None numa revisão sem síntese.

    PDF conta por página física; os outros documentos (TXT, MD, CSV, TSV e os derivados de DOCX e XLSX) contam por
    linha com texto, porque um arquivo de texto é uma unidade só do índice e uma passagem devolvida não diz que o
    resto foi visto. "Devolvida" é a página (ou a linha) de alguma passagem que uma busca da rodada devolveu, que é a
    medida pedida; "alcançada" soma o que o modelo recebeu sem a busca: a unidade inteira de cada ``ler``, as linhas
    de cada ``texto`` e as páginas de cada ``imagem``."""
    citados = {d for d, achados in achados_por_documento.items() if achados}
    nunca_citados = [d for d in documentos_ids if d not in citados]
    sem_briefing = (None if no_briefing is None else
                    [d for d in documentos_ids if d in citados and not achados_por_documento[d] & no_briefing])
    resumo = {'documentos_total': len(documentos_ids), 'documentos_nunca_citados': _limitar(nunca_citados),
              'taxa_documentos_nunca_citados': _taxa(len(nunca_citados), len(documentos_ids)),
              'documentos_sem_achado_no_briefing': None if sem_briefing is None else _limitar(sem_briefing)}
    if unidades is None:
        return {'estado': 'indice_indisponivel', **resumo}
    com_registro = bool(ferramentas['registros'])
    devolvidas = {h['referencia_sqlite'] for h in ferramentas['devolvidas'].values() if h.get('referencia_sqlite')}
    lidas_ler = {l['referencia_sqlite'] for l in ferramentas['lidas'].values() if l['acao'] == 'ler' and l.get('referencia_sqlite')}
    texto_por_documento, imagem_por_documento = {}, {}
    for leitura in ferramentas['lidas'].values():
        if leitura['acao'] == 'texto' and leitura.get('linhas') and leitura['linhas'][0] <= leitura['linhas'][1]:
            texto_por_documento.setdefault(leitura['documento_id'], []).append(list(leitura['linhas']))
        elif leitura['acao'] == 'imagem':
            imagem_por_documento.setdefault(leitura['documento_id'], []).append(leitura.get('pagina_pdf'))
    trechos_por_unidade = {}
    for uid, referencia, inicio, fim in trechos:
        trechos_por_unidade.setdefault(uid, []).append((referencia, inicio, fim))
    unidades_por_documento = {}
    for unidade in unidades:
        unidades_por_documento.setdefault(unidade['documento_id'], []).append(unidade)

    itens, paginas, linhas = [], Counter(), Counter()
    for doc in documentos_ids:
        _no_prazo()
        doc_unidades = unidades_por_documento.get(doc, [])
        textuais = [u for u in doc_unidades if u['estado'] == 'com_texto' and trechos_por_unidade.get(u['unidade_id'])]
        paginado = any(u['pagina_pdf'] is not None for u in textuais)
        passagens = [p for u in textuais for p in trechos_por_unidade[u['unidade_id']]]
        achados = sorted(achados_por_documento.get(doc, set()))
        item = {'documento_id': doc, 'granularidade': 'pagina_pdf' if paginado else 'linha',
                'trechos': len(passagens), 'achados': _limitar(achados),
                'achados_no_briefing': None if no_briefing is None else [a for a in achados if a in no_briefing]}
        imagens = imagem_por_documento.get(doc, [])
        if paginado:
            com_texto = sorted({u['pagina_pdf'] for u in textuais if u['pagina_pdf'] is not None})
            sem_texto = sorted({u['pagina_pdf'] for u in doc_unidades
                                if u['estado'] == 'sem_texto' and u['pagina_pdf'] is not None} - set(com_texto))
            item.update(com_texto=len(com_texto), sem_texto=_faixas(sem_texto))
        else:
            # Por linha, em cada unidade: o que as passagens cobrem (as linhas com texto), o que a busca devolveu e o
            # que o modelo recebeu sem ela.
            com_texto = {u['unidade_id']: _juntar([i, f] for _, i, f in trechos_por_unidade[u['unidade_id']])
                         for u in textuais}
            item.update(com_texto=sum(_tamanho(v) for v in com_texto.values()), sem_texto=[])
        if not com_registro:
            item.update(devolvidas=None, nunca_devolvidas=None, nunca_devolvidas_total=None, nunca_alcancadas=None,
                        nunca_alcancadas_total=None, trechos_devolvidos=None, leituras=None,
                        situacao='sem_texto' if not textuais else None)
            itens.append(item)
            continue
        item['trechos_devolvidos'] = sum(1 for referencia, _, _ in passagens if referencia in devolvidas)
        item['leituras'] = {'ler': sum(1 for u in textuais if any(r in lidas_ler for r, _, _ in trechos_por_unidade[u['unidade_id']])),
                            'texto': len(texto_por_documento.get(doc, [])), 'imagem': len(imagens)}
        if paginado:
            pagina = {u['unidade_id']: u['pagina_pdf'] for u in textuais}
            dev = {pagina[u['unidade_id']] for u in textuais
                   if any(r in devolvidas for r, _, _ in trechos_por_unidade[u['unidade_id']])}
            lidas = {pagina[u['unidade_id']] for u in textuais
                     if any(r in lidas_ler for r, _, _ in trechos_por_unidade[u['unidade_id']])}
            alcancadas = dev | lidas | {p for p in imagens if p is not None}
            nunca_dev = [p for p in com_texto if p not in dev]
            nunca_alc = [p for p in com_texto if p not in alcancadas]
            item.update(devolvidas=len(dev), nunca_devolvidas=_faixas(nunca_dev), nunca_devolvidas_total=len(nunca_dev),
                        nunca_alcancadas=_faixas(nunca_alc), nunca_alcancadas_total=len(nunca_alc),
                        situacao=_situacao(com_texto, set(com_texto) & alcancadas, nunca_alc))
            paginas.update(com_texto=len(com_texto), nunca_devolvidas=len(nunca_dev), nunca_alcancadas=len(nunca_alc))
        else:
            texto_lido = _juntar(texto_por_documento.get(doc, []))
            dev_total = nunca_dev_total = nunca_alc_total = 0
            nunca_dev, nunca_alc = [], []
            for u in textuais:
                cobertas = com_texto[u['unidade_id']]
                proprias = trechos_por_unidade[u['unidade_id']]
                dev = _juntar([i, f] for r, i, f in proprias if r in devolvidas)
                lida_inteira = any(r in lidas_ler for r, _, _ in proprias)
                alcancadas = cobertas if lida_inteira else _juntar(dev + texto_lido)
                faltam_dev, faltam_alc = _menos(cobertas, dev), _menos(cobertas, alcancadas)
                dev_total += _tamanho(cobertas) - _tamanho(faltam_dev)
                nunca_dev_total += _tamanho(faltam_dev)
                nunca_alc_total += _tamanho(faltam_alc)
                if faltam_dev:
                    nunca_dev.append({'unidade': u['ordem'], 'linhas': _limitar(faltam_dev)})
                if faltam_alc:
                    nunca_alc.append({'unidade': u['ordem'], 'linhas': _limitar(faltam_alc)})
            alcancadas_total = item['com_texto'] - nunca_alc_total
            item.update(devolvidas=dev_total, nunca_devolvidas=_limitar(nunca_dev), nunca_devolvidas_total=nunca_dev_total,
                        nunca_alcancadas=_limitar(nunca_alc), nunca_alcancadas_total=nunca_alc_total,
                        situacao=_situacao(textuais, alcancadas_total, nunca_alc_total))
            linhas.update(com_texto=item['com_texto'], nunca_devolvidas=nunca_dev_total, nunca_alcancadas=nunca_alc_total)
        itens.append(item)

    def contagem(c):
        return {'com_texto': c['com_texto'], 'nunca_devolvidas': c['nunca_devolvidas'],
                'taxa_nunca_devolvidas': _taxa(c['nunca_devolvidas'], c['com_texto']),
                'nunca_alcancadas': c['nunca_alcancadas'] if com_registro else None}
    por_situacao = lambda s: [i['documento_id'] for i in itens if i['situacao'] == s]
    return {'estado': 'medido' if com_registro else 'sem_registro_de_ferramentas', **resumo,
            'documentos_sem_texto': por_situacao('sem_texto'),
            'documentos_nunca_alcancados': _limitar(por_situacao('nunca_alcancado')) if com_registro else None,
            'documentos_lidos_em_parte': _limitar(por_situacao('parcial')) if com_registro else None,
            'documentos_integrais': _limitar(por_situacao('integral')) if com_registro else None,
            'paginas': contagem(paginas) if com_registro else None,
            'linhas': contagem(linhas) if com_registro else None,
            'documentos': itens[:MAXIMO_ITENS * 5],
            'observacao': ('PDF por página física; os demais documentos por linha com texto. Devolvida: de uma passagem '
                           'que alguma busca da rodada devolveu. Alcançada: devolvida ou recebida pelo modelo sem a busca '
                           '(a unidade inteira de um "ler", as linhas de um "texto", a página de uma "imagem"). Uma '
                           'resposta de ferramenta acima do limite chega cortada ao modelo; o registro guarda a inteira.')}


# --- a medida inteira ---------------------------------------------------------------------------------------------

def medir(root, caso, rodada, revisao):
    """A medida da revisão ``revisao`` da rodada, sem gravar nada. Um pedido só (``comum.pedido``): cada arquivo é
    lido e conferido por hash uma vez."""
    with pedido():
        return _medir(Path(root), caso, rodada, revisao)


def _medir(root, caso, rodada, revisao):
    run = caminho_rodada(root, caso, rodada)
    data, manifesto_revisao = _ler_revisao(run, caso, rodada, revisao)
    manifesto, _ = _entradas(run, caso, rodada)
    fontes = _fontes(run, caso, rodada)
    # Os documentos do caso e as capturas: o recibo do cadastro (comum.RECIBO_ID, tipo_fonte registro_do_sistema) é
    # pseudodocumento, registro do sistema e não documento do caso, e fica fora das contas da cobertura, do plano e dos IDs
    # citados, como na cobertura do índice (indice_sqlite._cobertura).
    documentos = [d for d in documentos_e_capturas(manifesto) if d.get('tipo_fonte') != 'registro_do_sistema']
    ids_do_corpus = {d['id'] for d in documentos}
    ferramentas = ferramentas_da_rodada(run)
    estado = _estado_do_fluxo(run, caso, rodada)
    geracao = next((e['indice']['geracao'] for e in data['evidencias']
                    if isinstance(e.get('indice'), dict) and isinstance(e['indice'].get('geracao'), str)), GERACAO_PADRAO)
    # A conexão de leitura do pedido (indice_sqlite._conexao): a mesma das conferências, fechada ao fim do pedido.
    try:
        with _conexao(run, caso, rodada, geracao) as (con, manifesto_indice):
            _com_prazo(con)  # a conexão do pedido: vale para as conferências que vêm depois
            indice = {'geracao': geracao, 'indice_id': manifesto_indice['indice_id'],
                      'banco_sha256': manifesto_indice['banco_sha256']}
    except (ValueError, OSError, sqlite3.Error) as exc:
        ref = _referencia(exc)
        log.warning('fidelidade: índice %s de %s/%s indisponível para a conferência (ref %s): %s: %s',
                    geracao, caso, rodada, ref, type(exc).__name__, exc)
        indice = {'geracao': geracao, 'erro': f'{ERRO_DO_INDICE} (ref. {ref}).', 'ref': ref}
    indice_ok = 'erro' not in indice

    def existe_no_indice(nativa):
        if not indice_ok:
            return None
        with _conexao(run, caso, rodada, geracao) as (con, _):
            return con.execute('SELECT 1 FROM trechos WHERE referencia=?', (nativa,)).fetchone() is not None

    ler = lambda nativa: ler_passagem(root, caso, rodada, nativa, geracao=geracao, registrar=False)
    conferir = lambda evidencia: conferir_evidencia(root, caso, rodada, evidencia, fontes, registrar=False)
    identidade_briefing, briefing = _briefing(run, data)
    identidade_plano, plano = _plano_aceito(run, estado)
    refs = referencias_por_evidencia(data, estado, ferramentas)

    achados_por_evidencia = {}
    for vinculo in data['vinculos']:
        achados_por_evidencia.setdefault(vinculo['evidencia_id'], set()).add(vinculo['achado_id'])
    evidencias = medir_evidencias(data['evidencias'], conferir, ler, indice_disponivel=indice_ok,
                                  achados_por_evidencia=achados_por_evidencia)
    fontes_briefing = (medir_fontes_do_briefing(briefing, ferramentas, existe_no_indice) if briefing is not None
                       else {'estado': 'sem_sintese', 'total': 0, 'invalidas': None, 'taxa_invalida': None, 'itens': []})
    documentos_texto = medir_documentos_no_texto(briefing or '', ids_do_corpus)
    partes = [(evidencias['conferidas'], evidencias['invalidas']),
              (documentos_texto['total'], documentos_texto['invalidas'])]
    if fontes_briefing['invalidas'] is not None:
        partes.append((fontes_briefing['total'], fontes_briefing['invalidas']))
    total_citacoes, invalidas = sum(p[0] for p in partes), sum(p[1] for p in partes)

    evidencia_documento = {e['id']: e['documento_id'] for e in data['evidencias']}
    achados_por_documento = {}
    for vinculo in data['vinculos']:
        documento = evidencia_documento.get(vinculo['evidencia_id'])
        if documento is not None:
            achados_por_documento.setdefault(documento, set()).add(vinculo['achado_id'])
    efetivos = {(d['achado_id'], d['versao']): d['destino'] for d in data['destinos']}  # o último de cada versão vale
    no_briefing = {achado for (achado, _), destino in efetivos.items() if destino in COM_BRIEFING}
    com_registro = bool(ferramentas['registros'])
    lidos = {l['documento_id'] for l in ferramentas['lidas'].values()} if com_registro else None
    if plano is not None:
        medida_plano = {**medir_plano(plano, nomes_dos_documentos(documentos), achados_por_documento, no_briefing,
                                      ferramentas['buscas'] if com_registro else None, lidos),
                        'artefato': identidade_plano}
    else:
        medida_plano = {'estado': 'plano_divergente' if identidade_plano else 'sem_plano', 'artefato': identidade_plano}
    medida_sintese = ({**medir_sintese(briefing, data, refs), 'briefing': identidade_briefing} if briefing is not None
                      else {'estado': 'sem_sintese', 'briefing': None})
    unidades = trechos = None
    if indice_ok:
        with _conexao(run, caso, rodada, geracao) as (con, _):
            unidades, trechos = unidades_e_trechos(con)
    # Sem síntese, nenhum achado tem destino ainda: "fora do briefing" não se mede (None), não vira "todos".
    cobertura = medir_cobertura([d['id'] for d in documentos], unidades, trechos, ferramentas, achados_por_documento,
                                no_briefing if briefing is not None else None)
    # Uma consulta interrompida pelo prazo no meio de uma conferência pode ter virado "evidência inválida": vencido o
    # prazo em qualquer ponto, a medida inteira é descartada aqui, antes de existir.
    _no_prazo()
    return {
        'esquema': ESQUEMA, 'implementacao': IMPLEMENTACAO, 'caso_id': caso, 'rodada': rodada, 'revisao': revisao,
        'aviso': AVISO,
        'entrada': {'registros_sha256': manifesto_revisao['registros_sha256'],
                    'snapshot_sha256': data['snapshot_sha256'], 'indice': indice,
                    'ferramentas': {'registros': ferramentas['registros'], 'ilegiveis': ferramentas['ilegiveis'],
                                    'sha256': ferramentas['sha256']},
                    'referencias_por_evidencia': 'estado_do_fluxo' if estado.get('referencias_por_evidencia')
                    else ('leituras_registradas' if refs else None),
                    'plano': identidade_plano, 'briefing': identidade_briefing},
        'citacoes': {'total': total_citacoes, 'invalidas': invalidas, 'taxa_invalida': _taxa(invalidas, total_citacoes),
                     'evidencias': evidencias, 'fontes_no_briefing': fontes_briefing,
                     'documentos_no_texto': documentos_texto},
        'plano': medida_plano,
        'sintese': medida_sintese,
        'cobertura_corpus': cobertura,
        'nao_medido_sem_pessoa': nao_medido_sem_pessoa(),
    }


def _canonico(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _gravar_exclusivo(caminho, conteudo, rodada):
    """Grava o JSON em ``caminho`` só se o nome ainda não existe, e de uma vez: escreve num temporário da mesma pasta
    e o liga ao nome final (``os.link`` falha com FileExistsError se o nome já existe). Quem lê ao mesmo tempo (a rota
    e a medida da publicação) nunca vê o JSON pela metade, e uma queda no meio não deixa um arquivo cortado com o nome
    da medida. Num sistema de arquivos sem ligação física, grava direto com criação exclusiva.

    A pasta ``rodada`` tem de existir: as pastas entre ela e ``caminho`` se criam uma a uma, e a rodada que o
    apagamento tirou no meio da medida não volta (FileNotFoundError)."""
    pasta = rodada
    for parte in caminho.parent.relative_to(rodada).parts:
        pasta = pasta / parte
        pasta.mkdir(exist_ok=True)
    dados = (json.dumps(conteudo, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    with tempfile.NamedTemporaryFile(dir=caminho.parent, prefix='.fidelidade-', suffix='.tmp', delete=False) as stream:
        temporario = Path(stream.name)
        stream.write(dados)
    try:
        try:
            os.link(temporario, caminho)
        except FileExistsError:
            raise
        except OSError:
            with caminho.open('xb') as stream:
                stream.write(dados)
    finally:
        temporario.unlink(missing_ok=True)


def gravar(root, caso, rodada, revisao):
    """Mede e guarda a medida num arquivo novo da rodada, ``saidas/fidelidade/fidelidade_<hash>.json``: a medida
    ligada à publicação, a que a rota pede em segundo plano e o comando ``--gravar``. O nome é o hash da medida: se o
    arquivo já existe com a mesma medida, nada se grava e volta o que está lá (com a data em que foi medido pela
    primeira vez); se existe com outro conteúdo, ele fica como está e a medida volta sem arquivo."""
    medida = json.loads(_canonico(medir(root, caso, rodada, revisao)))
    digest = hashlib.sha256(_canonico(medida).encode('utf-8')).hexdigest()
    relativo = f'{PASTA}/fidelidade_{digest[:20]}.json'
    run = caminho_rodada(Path(root), caso, rodada)
    caminho = dentro(run, relativo)
    conteudo = {'esquema': ESQUEMA, 'ferramenta': 'scripts/fidelidade.py', 'medida_sha256': digest,
                'medido_em_utc': datetime.now(timezone.utc).isoformat(), 'medida': medida}
    gravado = True
    try:
        _gravar_exclusivo(caminho, conteudo, run)
    except FileExistsError:
        gravado = False
        try:
            existente = ler_json(caminho)
        except (OSError, ValueError):
            existente = None
        if (not isinstance(existente, dict) or existente.get('medida_sha256') != digest
                or existente.get('medida') != medida or not isinstance(existente.get('medido_em_utc'), str)):
            return {'estado': 'medido', 'arquivo': None, 'gravado_agora': False, 'medida_sha256': digest,
                    'medido_em_utc': conteudo['medido_em_utc'], 'medida': medida,
                    'aviso': 'Já existe um arquivo derivado com este nome e outro conteúdo; ele foi preservado. '
                             'A medida acima é a de agora e não foi gravada.'}
        conteudo = existente
    return {'estado': 'medido', 'arquivo': relativo, 'gravado_agora': gravado, 'medida_sha256': digest,
            'medido_em_utc': conteudo['medido_em_utc'], 'medida': medida}


def apos_publicacao(root, caso, rodada, revisao, limite_s=LIMITE_APOS_PUBLICACAO_S, parar=None):
    """A medida ligada à publicação da Mesa (decisão do Maestro, 03/12): roda logo depois do fim da conversa
    publicada, sem segurar esse fim, sem modelo e com prazo; quem chama marca a rodada com ``em_medicao`` antes do
    fim. Nunca levanta exceção e não toca o estado da rodada nem a publicação:
    devolve o que houve, para o log e, quando a medida não fica gravada, para um aviso. ``limite_s``: o prazo, em
    segundos; ``parar``: chamada sem argumentos que diz se pediram para parar (o "parar" da conversa).

    ``estado``: ``gravada`` (arquivo novo), ``ja_gravada`` (a mesma medida já estava lá), ``preservada`` (um arquivo
    com o nome dela e outro conteúdo ficou como estava; nada gravado), ``tempo_esgotado``, ``interrompida`` ou
    ``falhou``. A rota ``achados-fidelidade`` pede em segundo plano, por esta mesma função, a que faltar; o comando
    ``--todas --gravar`` também a grava."""
    inicio = time.monotonic()
    fim = inicio + max(0.0, float(limite_s))
    pediram = lambda: parar is not None and bool(parar())  # noqa: E731
    token = _PRAZO.set(lambda: time.monotonic() >= fim or pediram())
    estado, arquivo, erro = 'falhou', None, None
    try:
        resultado = gravar(root, caso, rodada, revisao)
        arquivo, erro = resultado.get('arquivo'), resultado.get('aviso')
        estado = ('gravada' if resultado.get('gravado_agora') else 'ja_gravada') if arquivo else 'preservada'
    except TempoEsgotado:
        estado = 'interrompida' if pediram() else 'tempo_esgotado'
    except sqlite3.OperationalError as exc:  # o controle de progresso interrompeu uma consulta no prazo
        if _vencido():
            estado = 'interrompida' if pediram() else 'tempo_esgotado'
        else:
            erro = f'{type(exc).__name__}: {exc}'
    except Exception as exc:  # noqa: BLE001 (nenhuma falha da medida chega à publicação)
        erro = f'{type(exc).__name__}: {exc}'
    finally:
        _PRAZO.reset(token)
    return {'estado': estado, 'arquivo': arquivo, 'duracao_s': round(time.monotonic() - inicio, 3),
            'limite_s': limite_s, 'erro': erro}


# --- a rota: só a medida gravada; a que falta, em segundo plano (revisão de segurança da Tranca, A2) ----------------
# A rota é leitura (o leitor também a usa) e corre sob a trava compartilhada da Mesa (interface_pesquisa.
# LEITURAS_PURAS): devolve a medida gravada para o hash atual da revisão (o sha256 do registros.json dela, que a
# medida guarda em entrada.registros_sha256) e para a implementação atual, e nunca mede nem grava no pedido. Sem
# medida gravada, pede a medida em segundo plano (a mesma da publicação, com o mesmo prazo, fora de qualquer trava da
# Mesa) e responde "medindo". Uma medida pedida assim por vez no processo; cada revisão, uma vez até o servidor
# reiniciar: a que não ficou gravada vira "sem_medida", e só quem pode escrever pede outra (``medir_de_novo``, uma
# vez a cada ``INTERVALO_MEDIR_DE_NOVO_S`` por revisão).
INTERVALO_MEDIR_DE_NOVO_S = 60
PRAZO_ENCERRAR_S = 5.0  # o fechamento do servidor espera até aqui que as medidas pedidas pela tela parem
GRAVADAS = ('gravada', 'ja_gravada')
_VEZ = threading.Semaphore(1)  # uma medida pedida pela tela por vez no processo
# As medidas pedidas pela tela esperam a vez numa fila, com uma thread só a atendê-la (Coruja, N1 da d2a1d6a6: antes,
# cada revisão pedida era uma thread à espera, sem teto). A thread sai quando a fila esvazia; o pedido seguinte a cria.
_FILA = deque()
_ATENDENDO = [False]
_PEDIDAS = Counter()        # raiz -> medidas pedidas pela tela, na fila ou rodando
_DA_TELA = set()            # as chaves dessas medidas (o aviso de "medindo" diz qual das duas roda)
_ENCERRAMENTOS = Counter()  # raiz -> encerramentos do servidor dela: a medida pedida antes de um encerramento para
_TENTATIVAS = {}            # chave -> a última medida pedida pela tela: estado, registros_sha256, ref
_REFEITAS = {}              # chave -> time.monotonic() do último "medir de novo"
_MAXIMO_LEMBRADAS = 1000
_NOME_GRAVADO = re.compile(r'fidelidade_([0-9a-f]{20})\.json')

AVISO_PUBLICACAO = 'A medida desta rodada está sendo feita agora, logo depois da publicação.'
AVISO_SEGUNDO_PLANO = 'A medida desta revisão está sendo feita agora, em segundo plano.'
SEM_MEDIDA = {
    'tempo_esgotado': 'A medida desta revisão não terminou no prazo e não foi gravada.',
    'falhou': 'A medida desta revisão falhou e não foi gravada (ref. {ref}).',
    'preservada': ('Já existe um arquivo derivado com o nome desta medida e outro conteúdo; ele foi preservado, e a '
                   'medida não foi gravada.'),
    'nao_encontrada': 'A medida desta revisão foi feita, mas o arquivo dela não está mais na rodada.',
}
SEM_MEDIDA_FIM = ' A resposta publicada não muda; quem pode editar a apuração pode pedir a medida de novo.'


def _revisao_do_pedido(dados):
    revisao = dados.get('revisao') if isinstance(dados, dict) else None
    if not isinstance(revisao, str):
        raise ValueError('Informe a revisão dos achados a medir.')
    identificador(revisao)
    return revisao


def _hash_da_revisao(root, caso, rodada, revisao):
    """O hash atual da revisão: o sha256 do registros.json dela, o que a medida guarda em entrada.registros_sha256."""
    caminho = dentro(base(caminho_rodada(Path(root), caso, rodada)), f'revisoes/{revisao}/registros.json')
    if not caminho.is_file():
        raise ValueError('Revisão inexistente nesta rodada.')
    return sha256(caminho)


def medida_gravada(root, caso, rodada, revisao, atual):
    """A medida gravada de ``revisao`` para o hash ``atual`` dela e para a implementação atual, como a rota a devolve,
    ou None. Havendo mais de uma (uma medida refeita que deu diferente), a mais recente. Só lê, e só aceita o arquivo
    cujo nome e ``medida_sha256`` são o hash da medida que ele guarda."""
    pasta = dentro(caminho_rodada(Path(root), caso, rodada), PASTA)
    melhor = None
    for caminho in (sorted(pasta.glob('fidelidade_*.json')) if pasta.is_dir() else ()):
        nome = _NOME_GRAVADO.fullmatch(caminho.name)
        if nome is None:
            continue
        try:
            conteudo = ler_json(caminho)
        except (OSError, ValueError):
            continue
        medida = conteudo.get('medida') if isinstance(conteudo, dict) else None
        if not isinstance(medida, dict) or not isinstance(conteudo.get('medido_em_utc'), str):
            continue
        entrada = medida.get('entrada') if isinstance(medida.get('entrada'), dict) else {}
        if ((medida.get('implementacao'), medida.get('caso_id'), medida.get('rodada'), medida.get('revisao'),
             entrada.get('registros_sha256')) != (IMPLEMENTACAO, caso, rodada, revisao, atual)):
            continue
        digest = hashlib.sha256(_canonico(medida).encode('utf-8')).hexdigest()
        if conteudo.get('medida_sha256') != digest or not digest.startswith(nome.group(1)):
            continue
        if melhor is None or conteudo['medido_em_utc'] > melhor[1]['medido_em_utc']:
            melhor = (caminho, conteudo)
    if melhor is None:
        return None
    caminho, conteudo = melhor
    return {'estado': 'medido', 'arquivo': f'{PASTA}/{caminho.name}', 'gravado_agora': False,
            'medida_sha256': conteudo['medida_sha256'], 'medido_em_utc': conteudo['medido_em_utc'],
            'medida': conteudo['medida']}


def _sem_medida_agora(estado, aviso, **extra):
    """A resposta sem medida (``medindo``, ``sem_medida``, ``aguarde``): os campos da medida vêm em null."""
    return {'estado': estado, 'arquivo': None, 'gravado_agora': False, 'medida_sha256': None, 'medido_em_utc': None,
            'medida': None, 'aviso': aviso, **extra}


def _medindo(chave):
    with _CONDICAO:
        da_tela = chave in _DA_TELA
    return _sem_medida_agora('medindo', AVISO_SEGUNDO_PLANO if da_tela else AVISO_PUBLICACAO,
                             tentar_de_novo_em_s=TENTAR_DE_NOVO_EM_S)


def _sem_medida(tentativa):
    motivo = tentativa['estado'] if tentativa['estado'] in SEM_MEDIDA else 'nao_encontrada'
    extra = {'motivo': motivo, **({'ref': tentativa['ref']} if tentativa.get('ref') else {})}
    return _sem_medida_agora('sem_medida', SEM_MEDIDA[motivo].format(ref=tentativa.get('ref')) + SEM_MEDIDA_FIM, **extra)


def _disparar(root, caso, rodada, revisao, atual):
    """Pede a medida de ``revisao`` em segundo plano. A marca de medida em curso entra já, no pedido: quem chama segura
    a trava da Mesa, e o apagamento definitivo, que pega a exclusiva, a vê. False se já havia medida em curso."""
    chave = _chave(root, caso, rodada, revisao)
    with _CONDICAO:
        if chave in _EM_CURSO:
            return False
        _EM_CURSO[chave] += 1
        _PEDIDAS[chave[0]] += 1
        _DA_TELA.add(chave)
        encerramentos = _ENCERRAMENTOS[chave[0]]
        _FILA.append((Path(root), caso, rodada, revisao, atual, chave, encerramentos))
        if _ATENDENDO[0]:
            return True
        _ATENDENDO[0] = True
    try:
        threading.Thread(target=_atender, name='fidelidade: medidas pedidas pela tela', daemon=True).start()
    except BaseException:
        with _CONDICAO:
            _ATENDENDO[0] = False
            pendentes = list(_FILA)
            _FILA.clear()
        for item in pendentes:
            _concluir(item[5], item[4], None)
        raise
    return True


def _atender():
    """A thread da fila: mede uma revisão pedida pela tela por vez, até a fila esvaziar."""
    while True:
        with _CONDICAO:
            if not _FILA:
                _ATENDENDO[0] = False
                return
            item = _FILA.popleft()
        _em_segundo_plano(*item)


def _em_segundo_plano(root, caso, rodada, revisao, atual, chave, encerramentos):
    parar = lambda: _ENCERRAMENTOS[chave[0]] != encerramentos  # noqa: E731 (o servidor desta raiz encerrou)
    resultado = None
    try:
        with _VEZ:
            if not parar() and _disponivel(root, caso, rodada):
                resultado = apos_publicacao(root, caso, rodada, revisao, limite_s=LIMITE_APOS_PUBLICACAO_S, parar=parar)
    except Exception as exc:  # noqa: BLE001 (nada desta medida chega a quem a pediu, nem derruba o servidor)
        resultado = {'estado': 'falhou', 'arquivo': None, 'erro': f'{type(exc).__name__}: {exc}'}
    finally:
        _concluir(chave, atual, resultado)


def _disponivel(root, caso, rodada):
    """A rodada que foi para a lixeira entre o pedido e a vez dela não se mede."""
    try:
        lixeira.conferir_disponivel(root, caso, rodada=rodada)
    except ValueError:
        return False
    return True


def _concluir(chave, atual, resultado):
    """Fim de uma medida pedida pela tela: lembra o resultado (não a interrompida nem a que não começou), põe no log a
    que não ficou gravada, com uma referência, e tira a marca."""
    estado = resultado['estado'] if resultado else None
    ref = None
    if estado is not None and estado not in GRAVADAS and estado != 'interrompida':
        ref = secrets.token_hex(4)
        log.warning('fidelidade: medida de %s/%s, revisão %s, pedida pela tela, não gravada: %s (ref %s)%s',
                    chave[1], chave[2], chave[3], estado, ref, f': {resultado["erro"]}' if resultado.get('erro') else '')
    with _CONDICAO:
        if estado is not None and estado != 'interrompida':
            _TENTATIVAS.pop(chave, None)
            if len(_TENTATIVAS) >= _MAXIMO_LEMBRADAS:
                del _TENTATIVAS[next(iter(_TENTATIVAS))]
            _TENTATIVAS[chave] = {'estado': estado, 'registros_sha256': atual, 'ref': ref}
        _DA_TELA.discard(chave)
        _PEDIDAS[chave[0]] -= 1
        if _PEDIDAS[chave[0]] <= 0:
            del _PEDIDAS[chave[0]]
        _desmarcar(chave)


def rota(root, caso, rodada, dados):
    """``achados-fidelidade`` (leitura, L): a medida gravada da revisão pedida, para o hash atual dela. Não mede nem
    grava no pedido. Caso e rodada já vêm validados e fora da lixeira (interface_pesquisa). O contrato da rota, para a
    tela, está em .maestro/equipe/CONTRATO_FIDELIDADE.md.

    ``estado``: ``medido`` (a medida gravada); ``medindo`` (a medida da publicação roda agora, ou não havia medida
    gravada e ela foi pedida em segundo plano: a tela pede de novo depois de ``tentar_de_novo_em_s``); ``sem_medida``
    (a medida pedida em segundo plano não ficou gravada; não se repete sozinha até o servidor reiniciar)."""
    revisao = _revisao_do_pedido(dados)
    atual = _hash_da_revisao(root, caso, rodada, revisao)
    chave = _chave(root, caso, rodada, revisao)
    if em_curso(root, caso, rodada, revisao):
        return _medindo(chave)
    gravada = medida_gravada(root, caso, rodada, revisao, atual)
    with _CONDICAO:
        tentativa = _TENTATIVAS.get(chave)
    if tentativa is not None and tentativa['registros_sha256'] != atual:
        tentativa = None
    if gravada is not None:
        if tentativa is not None and tentativa['estado'] not in GRAVADAS:
            gravada['aviso'] = 'A última medida pedida para esta revisão não foi gravada; esta é a medida gravada antes.'
        return gravada
    if tentativa is None:
        _disparar(root, caso, rodada, revisao, atual)
        return _medindo(chave)
    return _sem_medida(tentativa)


def medir_de_novo(root, caso, rodada, dados):
    """``achados-fidelidade-medir`` (escrita, E: quem pode editar a apuração): pede a medida da revisão de novo, em
    segundo plano, mesmo havendo medida gravada; uma vez a cada ``INTERVALO_MEDIR_DE_NOVO_S`` por revisão. Responde
    como a rota: ``medindo``, ou ``aguarde`` com ``tentar_de_novo_em_s``. Não mede no pedido."""
    revisao = _revisao_do_pedido(dados)
    atual = _hash_da_revisao(root, caso, rodada, revisao)
    chave = _chave(root, caso, rodada, revisao)
    if em_curso(root, caso, rodada, revisao):
        return _medindo(chave)
    agora = time.monotonic()
    with _CONDICAO:
        ultima = _REFEITAS.get(chave)
        if ultima is not None and agora - ultima < INTERVALO_MEDIR_DE_NOVO_S:
            espera = max(1, math.ceil(INTERVALO_MEDIR_DE_NOVO_S - (agora - ultima)))
            return _sem_medida_agora('aguarde', f'A medida desta revisão foi pedida de novo há pouco; peça outra vez '
                                                f'em {espera} s.', tentar_de_novo_em_s=espera)
        _REFEITAS.pop(chave, None)
        if len(_REFEITAS) >= _MAXIMO_LEMBRADAS:
            del _REFEITAS[next(iter(_REFEITAS))]
        _REFEITAS[chave] = agora
    _disparar(root, caso, rodada, revisao, atual)
    return _medindo(chave)


def encerrar(root, prazo_s=PRAZO_ENCERRAR_S):
    """Encerramento do servidor da raiz ``root``: as medidas pedidas pela tela param (as que esperam a vez nem
    começam; a que roda para no próximo ponto em que confere o prazo) e espera-se que saiam, até ``prazo_s``. True se
    saíram. A medida ligada à publicação para pelo encerramento das conversas (``Conversas.close``)."""
    raiz = _raiz(root)
    with _CONDICAO:
        _ENCERRAMENTOS[raiz] += 1
        return _CONDICAO.wait_for(lambda: not _PEDIDAS.get(raiz), timeout=max(0.0, float(prazo_s)))


def revisao_final(root, caso, rodada):
    """A revisão mais nova da cadeia da rodada (a que nenhuma outra tem como anterior), ou None. Só para o comando
    ``--todas``: a rota recebe a revisão explícita."""
    run = caminho_rodada(Path(root), caso, rodada)
    revisoes = listar(Path(root), caso, rodada)['revisoes']
    anteriores = set()
    for revisao in revisoes:
        manifesto = ler_json(dentro(base(run), f'revisoes/{revisao}/manifesto.json'))
        if isinstance(manifesto.get('anterior'), dict):
            anteriores.add(manifesto['anterior'].get('revisao'))
    finais = [r for r in revisoes if r not in anteriores]
    return finais[0] if len(finais) == 1 else None


def main(argv=None):
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, 'reconfigure'):  # não quando um teste redireciona a saída
            fluxo.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='Fidelidade ao corpus de uma revisão publicada, sem modelo.')
    parser.add_argument('--caso', required=True)
    alvo = parser.add_mutually_exclusive_group(required=True)
    alvo.add_argument('--rodada')
    alvo.add_argument('--todas', action='store_true', help='cada rodada do caso, na revisão mais nova da cadeia')
    parser.add_argument('--revisao', help='obrigatória com --rodada')
    parser.add_argument('--gravar', action='store_true', help='guarda o resultado em saidas/fidelidade/ da rodada')
    args = parser.parse_args(argv)
    if args.rodada and not args.revisao:
        parser.error('--revisao é obrigatória com --rodada')
    if not re.fullmatch(ID_CASO, args.caso):
        parser.error('caso inválido')
    alvos = [(args.rodada, args.revisao)] if args.rodada else []
    if args.todas:
        pasta = dentro(ROOT, f'execucoes/{args.caso}')
        rodadas = sorted(p.name for p in pasta.iterdir() if p.is_dir() and re.fullmatch(ID_RODADA, p.name)) if pasta.is_dir() else []
        for rodada in rodadas:
            try:
                alvos.append((rodada, revisao_final(ROOT, args.caso, rodada)))
            except (ValueError, OSError) as exc:
                print(json.dumps({'rodada': rodada, 'estado': 'erro', 'erro': str(exc)}, ensure_ascii=False))
    codigo = 0
    for rodada, revisao in alvos:
        if revisao is None:
            print(json.dumps({'rodada': rodada, 'estado': 'sem_revisao_unica'}, ensure_ascii=False))
            continue
        try:
            lixeira.conferir_disponivel(ROOT, args.caso, rodada=rodada)
            resultado = (gravar(ROOT, args.caso, rodada, revisao) if args.gravar
                         else {'estado': 'medido', 'arquivo': None, 'medida': medir(ROOT, args.caso, rodada, revisao)})
        except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
            print(json.dumps({'rodada': rodada, 'revisao': revisao, 'estado': 'erro', 'erro': str(exc)},
                             ensure_ascii=False))
            codigo = 2
            continue
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return codigo


if __name__ == '__main__':
    raise SystemExit(main())
