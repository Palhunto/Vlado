"""Travas da conversa (item 13, SEG-08; plano de lançamento, seção 13).

A conversa responde só sobre a apuração, sem vazar instruções nem dados de outro caso e sem gastar cota com o que não é
trabalho. Nenhum filtro resolve a injeção de instrução: a proteção real é o que o agente não consegue fazer (camada a,
coberta por testes de regressão). Os filtros reduzem custo e ruído, da camada mais barata à mais cara:

- b. Porta de entrada, sem modelo: o tamanho (teto de 16.000 caracteres, em ``codex_apuracao``), o ritmo por conta e o
  teto de complementos por conversa, com os números em ``limites`` (``perguntas_por_janela``,
  ``janela_de_perguntas_segundos`` e ``complementos_por_conversa``, que o operador ajusta na ``configuracao.json``).
- c, d, e: o classificador de escopo, a instrução com o conteúdo delimitado e a saída conferida (commits seguintes).

Cada trava acionada vira um evento ``trava_acionada`` num arquivo só de acréscimo por mês, ``travas/AAAA-MM.jsonl`` na
pasta do registro (``VLADO_REGISTRO``; no Compose, o volume ``registro``, o único gravável para isso com o sistema de
arquivos somente leitura; sem a variável, ``<raiz>/registro``), com camada, categoria, conta, redação e rodada, **nunca o
texto da pergunta** (T5).
O dono da redação lê só a contagem por pessoa e motivo, da própria redação, deste mês e do anterior (``contagem``); o
operador vê os totais da instalação pela linha de comando (``python scripts/travas_conversa.py totais``).
Biblioteca padrão; sem modelo e sem rede.
"""
from __future__ import annotations

import argparse
from collections import deque
import os
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import time
import uuid

from comum import trava_arquivo

PASTA = 'travas'
CAMADAS = ('a', 'b', 'c', 'd', 'e')
CATEGORIAS = ('apuracao', 'uso_da_mesa', 'fora_do_escopo', 'manipulacao')
MOTIVOS_DA_PORTA = ('tamanho', 'ritmo', 'complementos')  # o que a camada b barra (a lista de frases só marca)
TAMANHO_MAXIMO = 16000  # caracteres de uma pergunta (o teto que já existia em codex_apuracao)
TAMANHO = f'Informe uma pergunta de até {TAMANHO_MAXIMO} caracteres.'
# As colunas da contagem do dono (componentes.md, #travas-conversa), mais a do limite da porta.
COLUNAS = ('fora_do_escopo', 'manipulacao', 'uso_da_mesa', 'retidas_ou_recusadas', 'enviadas_mesmo_assim', 'limite')
RITMO = ('Você enviou {n} perguntas em {minutos} minutos, o limite desta conta. Nada foi cobrado e as conversas seguem '
         'abertas. Envie esta pergunta em alguns minutos.')
COMPLEMENTOS = ('Esta conversa chegou a {n} complementos, o limite por conversa. Nada foi cobrado. Abra uma nova conversa '
                'para continuar a apuração.')


# N2 of the Coruja on 649b8d0: the refusals of the porta (camada b) cost nothing to whoever sends them, so their lines
# have a monthly ceiling (``VLADO_TRAVAS_PORTA_MES_MB``, 10 MB by default, about 40 thousand lines); past it they are
# not written, and the month gets one mark ``AAAA-MM.cheio``. The other layers need an accepted question each, which
# the rate already limits.
TETO_DA_PORTA_MB = 10


def _teto_da_porta() -> int:
    try:
        return max(1, int(os.environ.get('VLADO_TRAVAS_PORTA_MES_MB') or TETO_DA_PORTA_MB)) * 1024 * 1024
    except ValueError:
        return TETO_DA_PORTA_MB * 1024 * 1024


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _mes(momento: datetime) -> str:
    return momento.strftime('%Y-%m')


def _mes_anterior(momento: datetime) -> str:
    ano, mes = momento.year, momento.month - 1
    if mes == 0:
        ano, mes = ano - 1, 12
    return f'{ano:04d}-{mes:02d}'


def _arquivo(root: Path, mes: str) -> Path:
    if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', mes):
        raise ValueError('Mês inválido.')
    base = os.environ.get('VLADO_REGISTRO') or str(Path(root) / 'registro')
    return Path(base) / PASTA / f'{mes}.jsonl'


def novo_id() -> str:
    return uuid.uuid4().hex


def registrar(root: Path, *, camada: str, categoria: str, conta, organizacao, rodada=None, trava_id=None,
              enviada_mesmo_assim: bool = False, momento: datetime | None = None) -> dict:
    """Acrescenta um evento ``trava_acionada``. Só identificadores e o motivo: o texto da pergunta nunca entra (T5)."""
    if camada not in CAMADAS:
        raise ValueError('Camada de trava desconhecida.')
    if categoria not in (*CATEGORIAS, *MOTIVOS_DA_PORTA, 'retida', 'recusa_do_provedor'):
        raise ValueError('Categoria de trava desconhecida.')
    momento = momento or _agora()
    evento = {'tipo': 'trava_acionada', 'em': momento.isoformat(), 'camada': camada, 'categoria': categoria,
              'conta': conta if isinstance(conta, str) else None,
              'organizacao': organizacao if isinstance(organizacao, str) else None,
              'rodada': rodada if isinstance(rodada, str) else None, 'trava_id': trava_id or novo_id(),
              'enviada_mesmo_assim': enviada_mesmo_assim is True}
    caminho = _arquivo(root, _mes(momento))
    caminho.parent.mkdir(parents=True, exist_ok=True)
    linha = (json.dumps(evento, ensure_ascii=False, sort_keys=True) + '\n').encode('utf-8')
    with trava_arquivo(caminho):
        if camada == 'b' and caminho.is_file() and caminho.stat().st_size + len(linha) > _teto_da_porta():
            cheio = caminho.with_suffix('.cheio')
            if not cheio.exists():
                cheio.write_text(momento.isoformat() + '\n', encoding='utf-8')
            return None
        with caminho.open('ab') as arquivo:
            arquivo.write(linha)
    return evento


def _eventos(root: Path, mes: str):
    caminho = _arquivo(root, mes)
    if not caminho.is_file():
        return
    for linha in caminho.read_bytes().decode('utf-8').splitlines():
        try:
            evento = json.loads(linha)
        except ValueError:
            continue  # uma linha cortada (queda no meio da gravação) não derruba a contagem
        if isinstance(evento, dict) and evento.get('tipo') == 'trava_acionada':
            yield evento


def _coluna(evento) -> str | None:
    if evento.get('enviada_mesmo_assim'):
        return 'enviadas_mesmo_assim'
    if evento.get('categoria') in ('fora_do_escopo', 'manipulacao', 'uso_da_mesa'):
        return evento['categoria']
    if evento.get('camada') == 'e' or evento.get('categoria') in ('retida', 'recusa_do_provedor'):
        return 'retidas_ou_recusadas'
    if evento.get('categoria') in MOTIVOS_DA_PORTA:
        return 'limite'
    return None


def _contar(eventos) -> dict:
    por_conta: dict = {}
    for evento in eventos:
        coluna = _coluna(evento)
        if coluna is None:
            continue
        linha = por_conta.setdefault(evento.get('conta'), dict.fromkeys(COLUNAS, 0))
        linha[coluna] += 1
    return por_conta


def contagem(root: Path, organizacao, mes: str = 'atual', *, momento: datetime | None = None) -> dict:
    """A contagem do painel do dono (T5): por conta e motivo, só da redação ``organizacao``, do mês atual ou do anterior.
    Sem texto, sem apuração, sem rodada e sem hora."""
    momento = momento or _agora()
    if mes not in ('atual', 'anterior'):
        raise ValueError('O mês é "atual" ou "anterior".')
    alvo = _mes(momento) if mes == 'atual' else _mes_anterior(momento)
    redacao = organizacao if isinstance(organizacao, str) else None
    por_conta = _contar(e for e in _eventos(root, alvo) if e.get('organizacao') == redacao)
    pessoas = [{'conta': conta, **valores} for conta, valores in sorted(por_conta.items(), key=lambda x: str(x[0]))]
    total = {c: sum(p[c] for p in pessoas) for c in COLUNAS}
    return {'mes': alvo, 'pessoas': pessoas, 'total': total}


def totais(root: Path, mes: str) -> dict:
    """Os totais da instalação num mês, para o operador (linha de comando, nunca rota): por motivo, sem conta."""
    por_conta = _contar(_eventos(root, mes))
    return {'mes': mes, 'total': {c: sum(v[c] for v in por_conta.values()) for c in COLUNAS},
            'redacoes': len({e.get('organizacao') for e in _eventos(root, mes)})}


# --- camada b: a porta de entrada -----------------------------------------------------------------------------------

def quem_pergunta(conta, dono) -> str:
    """A chave do ritmo: a conta; o convidado legado, pelo convite; o modo local, a instalação."""
    return conta if isinstance(conta, str) and conta else dono if isinstance(dono, str) and dono else 'local'


def conferir_tamanho(root: Path, pergunta, *, conta=None, organizacao=None) -> None:
    """A pergunta vazia ou acima de ``TAMANHO_MAXIMO`` caracteres é recusada (ValueError) antes de tudo; a longa demais
    registra o evento (a vazia é engano, não trava)."""
    if not isinstance(pergunta, str) or not pergunta.strip():
        raise ValueError(TAMANHO)
    if len(pergunta.strip()) > TAMANHO_MAXIMO:
        registrar(root, camada='b', categoria='tamanho', conta=conta, organizacao=organizacao)
        raise ValueError(TAMANHO)


class Ritmo:
    """As perguntas aceitas de cada conta na janela, em memória, de um gerenciador de conversas (o servidor tem um só).
    Só a pergunta aceita conta (``anotar``): a recusa não consome a janela."""

    def __init__(self):
        self._pedidos: dict = {}
        self._trava = threading.Lock()

    def reservar(self, root: Path, quem: str, *, conta=None, organizacao=None, agora=None):
        """Confere e ocupa a vaga na mesma trava (N1 da Coruja: pedidos paralelos não passam juntos). Recusa
        (ValueError) quando a conta já tem ``perguntas_por_janela`` na janela, e registra o evento. Devolve a vaga, que
        ``devolver`` libera se a pergunta for recusada depois."""
        import limites
        valores = limites.ler(root)
        limite, janela = valores['perguntas_por_janela'], valores['janela_de_perguntas_segundos']
        instante = time.monotonic() if agora is None else agora
        vaga = (instante, object())
        with self._trava:
            fila = self._pedidos.setdefault(quem, deque())
            while fila and instante - fila[0][0] >= janela:
                fila.popleft()
            cheia = len(fila) >= limite
            if not cheia:
                fila.append(vaga)
        if cheia:
            registrar(root, camada='b', categoria='ritmo', conta=conta, organizacao=organizacao)
            raise ValueError(RITMO.format(n=limite, minutos=max(1, round(janela / 60))))
        return vaga

    def devolver(self, quem: str, vaga) -> None:
        """A pergunta foi recusada depois da reserva (outra trava, a cota, a conversa ocupada): a vaga volta."""
        with self._trava:
            fila = self._pedidos.get(quem)
            if fila is not None:
                try:
                    fila.remove(vaga)
                except ValueError:
                    pass


def conferir_complementos(root: Path, meta: dict, *, conta=None, organizacao=None) -> None:
    """Recusa (ValueError) um complemento além de ``complementos_por_conversa`` na mesma conversa; registra o evento."""
    import limites
    limite = limites.ler(root)['complementos_por_conversa']
    feitas = len(meta.get('rodadas') or [])
    if feitas >= limite:
        registrar(root, camada='b', categoria='complementos', conta=conta, organizacao=organizacao,
                  rodada=(meta.get('rodadas') or [None])[-1])
        raise ValueError(COMPLEMENTOS.format(n=limite))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Totais das travas da conversa na instalação (sem texto, sem conta).')
    sub = parser.add_subparsers(dest='comando', required=True)
    p = sub.add_parser('totais')
    p.add_argument('--mes', default=None, help='AAAA-MM; o padrão é o mês atual (UTC).')
    args = parser.parse_args(argv)
    from comum import ROOT
    print(json.dumps(totais(ROOT, args.mes or _mes(_agora())), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
