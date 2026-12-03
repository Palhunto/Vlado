"""Prova de qualidade do modelo por etapa (passo 4 da economia): a MESMA pergunta e o mesmo caso, uma rodada nova por
configuração, uma por vez, com um teto em reais para o lote inteiro.

    python scripts/prova_modelos.py --lote lote.json --teto-brl 30 --saida pasta --raiz PASTA_DE_DADOS --caso CASO --pergunta-arquivo P.txt
    python scripts/prova_modelos.py --lote lote.json --teto-brl 30 --saida pasta --simulado

lote.json: [{"nome": "base", "modelos_por_etapa": {}}, {"nome": "C", "modelos_por_etapa": {"inventario": "claude-haiku-5-5", ...}}]
Cada configuração vira uma conversa nova, que congela os seus modelos por etapa (o ajuste global da instalação não muda). Antes de
tudo, cada modelo é conferido na lista permitida da instalação e o provedor tem de ser a Anthropic: nada é gasto se algo falhar.
O teto é conferido ANTES de cada chamada: atingido, a chamada seguinte não sai, a rodada para e o lote também (a última chamada
pode passar do teto pelo próprio valor). Recusa ou erro de uma rodada ficam anotados e o lote segue.

A chave: só a que o servidor de API já usa (ambiente do servidor ou segredos de quem roda). Este comando não lê, não grava e
não imprime chave nenhuma; ela vai do servidor de API ao adaptador como numa pergunta da Mesa.

--simulado: o ensaio, sem chave e sem rede. O provedor simulado da régua (testes/linha_de_base.py), no caso sintético dela, uma
pasta temporária por configuração, com os modelos do lote acrescentados à lista permitida dessa pasta. Mesmo caminho de código,
outro provedor e outro caso.

Saída: em --saida, resultado.json e tabela.md (custo por etapa e por faixa, trocas de modelo e o que regravaram) e, por
configuração, as saídas da rodada (publicação, registros de uso e de execução).
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import codex_apuracao  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import custo  # noqa: E402
import inferencia_api  # noqa: E402
from inferencia_api import ErroIA  # noqa: E402

NOME = re.compile(r'[a-z0-9][a-z0-9_-]{0,39}')
MAXIMO_CONFIGURACOES = 20
ESPERA = 3 * 3600  # seconds a round may take


def ler_lote(caminho) -> list:
    """[(nome, ((etapa, modelo), ...))] of the batch file; ValueError for anything out of form."""
    try:
        lote = json.loads(Path(caminho).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError(f'Lote ilegível: {exc}') from exc
    if not isinstance(lote, list) or not 1 <= len(lote) <= MAXIMO_CONFIGURACOES:
        raise ValueError(f'O lote é uma lista de 1 a {MAXIMO_CONFIGURACOES} configurações.')
    configuracoes, nomes = [], set()
    for item in lote:
        if not isinstance(item, dict) or set(item) != {'nome', 'modelos_por_etapa'}:
            raise ValueError('Cada configuração tem "nome" e "modelos_por_etapa", e só isso.')
        nome = item['nome']
        if not isinstance(nome, str) or not NOME.fullmatch(nome) or nome in nomes:
            raise ValueError(f'Nome de configuração inválido ou repetido: {nome!r} (minúsculas, números, _ e -).')
        nomes.add(nome)
        configuracoes.append((nome, inferencia_api.modelos_por_etapa(item['modelos_por_etapa'], 'anthropic')))
    return configuracoes


def conferir(root, configuracoes):
    """Before anything is spent: Anthropic, and every model of every configuration in the installation's list."""
    inferencia = inferencia_api.ler_inferencia(root)
    if inferencia.provedor != 'anthropic':
        raise ValueError('A prova de modelo por etapa é só com a Anthropic; a instalação usa ' + inferencia.provedor + '.')
    custo.conferir_modelo(root, inferencia.provedor, inferencia.modelo)
    for _, por_etapa in configuracoes:
        for _, modelo in por_etapa:
            custo.conferir_modelo(root, inferencia.provedor, modelo)


class Teto:
    """What the batch spent, in micro-reais, from each call's usage at the price table; checked before each call."""

    def __init__(self, root, limite_brl):
        self.root, self.limite, self.gasto, self.atingido = root, int(Decimal(str(limite_brl)) * custo.MICRO), 0, False

    def antes(self):
        if self.gasto >= self.limite:
            self.atingido = True
            raise ErroIA('Teto do lote da prova atingido: a chamada seguinte não foi feita.', codigo='teto_lote')

    def somar(self, resposta, modelo):
        self.gasto += custo.custo_da_chamada(self.root, resposta.modelo or modelo, dict(resposta.uso))['micro_brl']


class ProvedorComTeto:
    """The provider of the round, behind the batch's ceiling. It never sees the key: the adapter got it already."""

    def __init__(self, provedor, teto):
        self.provedor, self.teto = provedor, teto

    def gerar(self, **pedido):
        self.teto.antes()
        resposta = self.provedor.gerar(**pedido)
        self.teto.somar(resposta, pedido['modelo'])
        return resposta


def servidor_da_configuracao(classe, por_etapa):
    """The API server of one configuration: its catalog gives the models per stage of the batch, not the installation's."""
    class Servidor(classe):
        def _catalogo(self, params):
            catalogo = super()._catalogo(params)
            entrada = {k: v for k, v in catalogo['data'][0].items() if k != 'modelosPorEtapa'}
            return {**catalogo, 'data': [{**entrada, **({'modelosPorEtapa': dict(por_etapa)} if por_etapa else {})}]}
    return Servidor


def _aguardar(manager, identificador, espera):
    limite = time.monotonic() + espera
    cursor = 0
    while True:
        resposta = manager.eventos(identificador, after=cursor, wait=1)
        if resposta['conversa']['estado'] not in codex_apuracao.ACTIVE:
            return resposta['conversa']
        cursor = resposta.get('cursor', cursor)
        if time.monotonic() > limite:
            raise TimeoutError('A rodada passou do tempo de espera.')


def rodar_uma(root, caso, pergunta, nome, por_etapa, criar_provedor, classe, saida, teto, espera=ESPERA) -> dict:
    """One configuration, one new conversation. Never raises for the round's own refusal or error: it is written down."""
    linha = {'nome': nome, 'modelos_por_etapa': dict(por_etapa), 'estado': 'nao_rodou'}
    if teto.gasto >= teto.limite:
        teto.atingido = True
        return {**linha, 'motivo': 'teto do lote atingido antes desta configuração'}
    fabrica = lambda r, callback: servidor_da_configuracao(classe, por_etapa)(r, callback, criar_provedor=criar_provedor)  # noqa: E731
    manager = codex_apuracao.Conversas(root, fabrica)
    try:
        try:
            identificador = manager.perguntar({'caso': caso, 'pergunta': pergunta})['conversa']
        except (ValueError, ErroIA) as exc:
            return {**linha, 'estado': 'recusada_antes', 'motivo': str(exc)[:500]}
        conversa = _aguardar(manager, identificador, espera)
        ctx = manager.contexts[identificador]
        run = ctx.get('run')
        situacao = ctx['meta'].get('situacao') or {}
        linha.update(estado=conversa['estado'], rodada=run.name if run else None,
                     situacao={k: situacao.get(k) for k in ('codigo', 'causa', 'mensagem')} if situacao else None)
        if run:
            micro, modelos = custo.custo_da_rodada(run)
            linha.update(custo_micro_brl=micro, modelos=sorted(modelos), por_etapa=custo.custo_por_etapa(root, run))
            if (run / 'saidas').is_dir():
                shutil.copytree(run / 'saidas', saida / nome / 'saidas')
    except TimeoutError as exc:
        linha.update(estado='sem_fim', motivo=str(exc))
    finally:
        manager.close()
        limite = time.monotonic() + 60
        while any(w.is_alive() for w in manager.workers) and time.monotonic() < limite:
            time.sleep(0.2)
    return linha


def tabela(resultado) -> str:
    linhas = ['# Prova de modelo por etapa', '', f'Gasto do lote: R$ {custo.em_reais(resultado["gasto_micro_brl"])} de '
              f'R$ {custo.em_reais(resultado["teto_micro_brl"])}' + (' (teto atingido)' if resultado['teto_atingido'] else ''), '']
    for item in resultado['configuracoes']:
        linhas += [f'## {item["nome"]}: {item["estado"]}', '', 'Modelos por etapa: ' + (json.dumps(item['modelos_por_etapa'],
                   ensure_ascii=False) if item['modelos_por_etapa'] else 'nenhum (o da conversa em todas)')]
        if item.get('motivo') or item.get('situacao'):
            linhas.append('Motivo: ' + (item.get('motivo') or (item['situacao'] or {}).get('mensagem') or ''))
        if 'custo_micro_brl' in item:
            linhas += [f'Total: R$ {custo.em_reais(item["custo_micro_brl"])}', '', '| etapa | modelos | chamadas | faixa alta | R$ |',
                       '|---|---|---|---|---|']
            for etapa, d in item['por_etapa']['etapas'].items():
                linhas.append(f'| {etapa} | {", ".join(d["modelos"])} | {d["chamadas"]} | {d["chamadas_faixa_alta"]} | '
                              f'{custo.em_reais(d["micro_brl"])} |')
            for troca in item['por_etapa']['trocas']:
                valor = custo.em_reais(troca['micro_brl_regravado']) if 'micro_brl_regravado' in troca else 'sem valor'
                linhas.append(f'\nTroca em {troca["etapa"]}: {troca["de"]} -> {troca["para"]}, {troca["tokens_regravados"]} tokens '
                              f'regravados, R$ {valor}')
        linhas.append('')
    return '\n'.join(linhas) + '\n'


def provar(root, caso, pergunta, configuracoes, teto_brl, saida, criar_provedor_de, classe, preparar=None) -> dict:
    """The batch, one configuration at a time. ``criar_provedor_de(nome)``: the provider factory of one configuration;
    ``preparar(nome)``: (root, case, question) of that configuration when it has its own (the rehearsal)."""
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=False)
    teto = Teto(root, teto_brl)
    resultado = {'teto_micro_brl': teto.limite, 'configuracoes': []}
    for nome, por_etapa in configuracoes:
        raiz, caso_da, pergunta_da = preparar(nome) if preparar else (root, caso, pergunta)
        teto.root = raiz
        fabrica = criar_provedor_de(nome)
        criar = lambda inferencia, chave, fabrica=fabrica: ProvedorComTeto(fabrica(inferencia, chave), teto)  # noqa: E731
        linha = rodar_uma(raiz, caso_da, pergunta_da, nome, por_etapa, criar, classe, saida, teto)
        resultado['configuracoes'].append(linha)
        print(f'{nome}: {linha["estado"]}' + (f', R$ {custo.em_reais(linha["custo_micro_brl"])}' if 'custo_micro_brl' in linha else ''),
              flush=True)
        if teto.atingido:
            break
    feitas = {c['nome'] for c in resultado['configuracoes']}
    resultado['configuracoes'] += [{'nome': n, 'modelos_por_etapa': dict(p), 'estado': 'nao_rodou', 'motivo': 'teto do lote atingido'}
                                   for n, p in configuracoes if n not in feitas]
    resultado.update(gasto_micro_brl=teto.gasto, teto_atingido=teto.atingido)
    escrever_json(saida / 'resultado.json', resultado)
    (saida / 'tabela.md').write_text(tabela(resultado), encoding='utf-8')
    return resultado


def ensaio(configuracoes, teto_brl, saida, perfil='sem_recusa'):
    """The rehearsal: the ruler's simulated provider and synthetic case, no key, no network."""
    sys.path.insert(0, str(SCRIPTS.parent / 'testes'))
    import linha_de_base as regua
    import provedor_anthropic
    with tempfile.TemporaryDirectory(prefix='vlado-prova-ensaio-') as pasta, ExitStack() as pilha:
        for dono, nome in regua.PORTAS_DA_REDE:
            pilha.enter_context(mock.patch.object(dono, nome, regua._sem_rede))
        pilha.enter_context(mock.patch.dict(os.environ))
        for nome in inferencia_api.CHAVES.values():
            os.environ.pop(nome, None)

        def preparar(nome):
            root = Path(pasta) / nome
            root.mkdir()
            regua.montar(root)
            config = ler_json(root / 'configuracao.json')
            modelos = custo.ler_orcamento(root)['modelos_permitidos'] + [m for _, p in configuracoes for _, m in p]
            escrever_json(root / 'configuracao.json', {**config, 'orcamento': {**(config.get('orcamento') or {}),
                                                                               'modelos_permitidos': list(dict.fromkeys(modelos))}})
            return root, regua.CASO, regua.PERGUNTA

        def criar_provedor_de(nome):
            cliente = regua.Cliente(regua.PERFIS[perfil], regua.Medidor())
            return lambda inferencia, chave: provedor_anthropic.ProvedorAnthropic(chave, cliente=cliente)
        raiz = preparar('_conferencia')[0]
        conferir(raiz, configuracoes)
        return provar(raiz, None, None, configuracoes, teto_brl, saida, criar_provedor_de, regua.ServidorSimulado, preparar)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--lote', required=True)
    parser.add_argument('--teto-brl', required=True, type=Decimal)
    parser.add_argument('--saida', required=True)
    parser.add_argument('--simulado', action='store_true')
    parser.add_argument('--raiz')
    parser.add_argument('--caso')
    parser.add_argument('--pergunta-arquivo')
    args = parser.parse_args(argv)
    if not args.teto_brl > 0:
        parser.error('--teto-brl deve ser positivo.')
    configuracoes = ler_lote(args.lote)
    if args.simulado:
        return ensaio(configuracoes, args.teto_brl, args.saida)
    if not (args.raiz and args.caso and args.pergunta_arquivo):
        parser.error('sem --simulado: --raiz, --caso e --pergunta-arquivo.')
    root = Path(args.raiz).resolve()
    pergunta = Path(args.pergunta_arquivo).read_text(encoding='utf-8').strip()
    conferir(root, configuracoes)
    return provar(root, args.caso, pergunta, configuracoes, args.teto_brl, args.saida,
                  lambda nome: inferencia_api.criar_provedor_padrao, inferencia_api.ServidorAPI)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
