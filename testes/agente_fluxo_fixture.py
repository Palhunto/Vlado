"""Synthetic agent deliveries; exercises real stage/publication code, no model."""
import json
import time


# The first turn of a question (or of a follow-up, or of a resumed conversation) waits for the round to be frozen and
# indexed (estado "preparando"): a few seconds alone, up to 95 s measured with the machine loaded (another suite beside
# it; test_fidelidade, 12/12). The waits for the following stages keep the 30 s of ``esperar``.
PRAZO_DA_PREPARACAO_S = 180


def esperar(predicate, timeout=30, mensagem='Estado esperado não foi atingido pela fixture.'):
    """Wait for a condition with a deadline; the condition is checked once more at the deadline."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError(mensagem)
        time.sleep(.01)


def terminou(meta):
    """True once the conversation left the active states: a wait for its turn can stop at once instead of using up its deadline."""
    from codex_apuracao import ACTIVE  # here: the fixture does not put scripts/ on the path, whoever calls it has
    return meta['estado'] not in ACTIVE


def esperar_primeiro_turno(manager, identifier, pronto=lambda ctx: ctx['meta'].get('turn_id')):
    """The first turn of a question, a follow-up or a resumption: waits up to PRAZO_DA_PREPARACAO_S for ``pronto(ctx)``.

    Stops at once if the conversation ended before it, then checks that it is executing, as test_codex_integracao.start
    does: a test whose first turn is only a waiting point cannot pass without that turn. Returns the conversation context."""
    ctx = lambda: manager.contexts.get(identifier)  # reread: the manager may replace it
    esperar(lambda: ctx() is not None and (pronto(ctx()) or terminou(ctx()['meta'])), PRAZO_DA_PREPARACAO_S,
            f'O primeiro turno da conversa {identifier} não começou no prazo.')
    meta = ctx()['meta']
    if meta['estado'] != 'executando' or not pronto(ctx()):
        raise AssertionError(f"O primeiro turno da conversa {identifier} não começou: estado {meta['estado']}, "
                             f"situação {meta.get('situacao')}")
    return ctx()


def aguardar_fim(manager, identifier, timeout=30):
    """Wait until the conversation's current execution has ended and return its final state.

    Conversas._finish sets estado and busy=False first and only then writes
    saidas/codex_execucao.json and the round checkpoint, all under manager.lock. Reading
    estado or busy without that lock can therefore see the end before the record exists.
    eventos() takes the lock, so an inactive estado read through it means _finish has
    returned. It uses the interface's long poll, which wakes on each new event.

    A published round's fidelity measure runs right after that end (fidelidade.em_medicao, set
    before it): this also waits for the measure, so the round is as it stays, and no measure is
    still reading the folder that the test cleanup removes."""
    from codex_apuracao import ACTIVE  # scripts/ is on sys.path once a test module is loaded
    import fidelidade
    deadline = time.monotonic() + timeout
    cursor = 0
    while True:
        resposta = manager.eventos(identifier, after=cursor, wait=1)
        conversa = resposta['conversa']
        if conversa['estado'] not in ACTIVE:
            break
        if time.monotonic() >= deadline:
            raise AssertionError(f'A execução não terminou em {timeout} s '
                                 f'(estado {conversa["estado"]}, etapa {conversa.get("etapa")}).')
        cursor = resposta['cursor']
    meta = manager.contexts[identifier]['meta']
    esperar(lambda: not fidelidade.em_curso(manager.root, meta['caso'], meta.get('rodada')),
            fidelidade.LIMITE_APOS_PUBLICACAO_S + 10, 'A medida de fidelidade da publicação não terminou.')
    run = manager.contexts[identifier].get('run')
    if run is not None and not (run / 'saidas/codex_execucao.json').is_file():
        raise AssertionError('Execução encerrada sem saidas/codex_execucao.json na rodada atual.')
    return conversa


def aguardar_threads(manager, timeout=30):
    """Wait until every thread the manager keeps has returned: its executions and the closing points sent to a thread of
    their own (Conversas._nova_thread)."""
    esperar(lambda: not any(worker.is_alive() for worker in manager.workers), timeout,
            'Thread de execução ainda ativa.')


def encerrar_gerenciador(manager, timeout=30):
    """Test cleanup: close the manager and wait for its threads, which could otherwise still
    be writing into the temporary folder that the next cleanup removes."""
    manager.close()
    aguardar_threads(manager, timeout)


def decisao_da_rodada(instrucoes):
    """The decisao_colegiada a synthetic synthesis declares: required in the mesa mode from MESA.md 1.4.0 on (R12),
    refused before it and in the legacy mode."""
    import instrucoes_mesa  # scripts/ is on sys.path once a test module is loaded
    return {'decisao_colegiada': 'nao_se_aplica'} if instrucoes_mesa.desde(instrucoes, (1, 4, 0)) else {}


def entrega(stage, tool, refs, answer='Resposta técnica sintética.', *, valor='123', instrucoes=None):
    if stage == 'inventario':
        tool({'acao': 'cobertura'})
        return 'Inventário sintético: uma fonte textual; sem validação humana.'
    if stage == 'plano':
        return 'Plano sintético: localizar a declaração e conferir seu contexto.'
    if stage == 'busca':
        hit = tool({'acao': 'buscar', 'consulta': 'Alfabeto'})['resultados'][0]
        tool({'acao': 'ler', 'referencia': hit['referencia']})
        refs['hit'] = hit
        return 'Busca sintética executada: Alfabeto; contexto lido e fonte atribuída.'
    hit = refs['hit']
    if stage == 'geracao_inicial':
        return json.dumps({'texto': 'Geração inicial sintética preservada.', 'achados': [{
            'subquestao': 'O que declara a fonte sintética?', 'redacao': f'A fonte sintética declara valor {valor}.',
            'natureza': 'alegacao_atribuida', 'limitacoes': 'Declaração sintética, sem verificação externa.',
            'evidencias': [{'referencia': hit['referencia'], 'trecho': hit['trecho'].splitlines()[0],
                'papel': 'suporte', 'justificativa': 'A declaração é literal.', 'atribuicao': 'Fonte sintética',
                'contexto': 'Fixture técnica de integração.', 'limitacoes': 'Não é documento real.'}]}]}, ensure_ascii=False)
    if stage == 'revisao':
        tool({'acao': 'ler', 'referencia': hit['referencia']})
        return json.dumps({'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.', 'revisoes': [{
            'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'Redação atribuída compatível com a fonte reaberta.',
            'limitacoes': 'Teste técnico sintético.', 'acao': 'manter'}]}, ensure_ascii=False)
    return json.dumps({'texto': answer + f'\n[A001@v1] A fonte sintética declara valor {valor}. [fonte:' + hit['referencia'] + ']',
        'destinos': [{'achado_id': 'A001', 'destino': 'incluido', 'motivo': 'Alegação atribuída revisada.'}],
        **decisao_da_rodada(instrucoes)}, ensure_ascii=False)


def completar(manager, identifier, answer='Resposta técnica sintética.'):
    refs = {}
    for stage in ('inventario', 'plano', 'busca', 'geracao_inicial', 'revisao', 'sintese'):
        if stage == 'inventario':
            esperar_primeiro_turno(manager, identifier, lambda ctx: ctx['meta'].get('etapa') == stage and ctx['meta'].get('turn_id'))
        else:
            esperar(lambda: manager.contexts[identifier]['meta'].get('etapa') == stage and
                    manager.contexts[identifier]['meta'].get('turn_id'))
        tool = lambda args: manager.ferramenta(identifier, args)[0]
        raw = entrega(stage, tool, refs, answer, instrucoes=manager.contexts[identifier]['meta'].get('instrucoes'))
        tool({'acao': 'guardar', 'etapa': stage, 'texto': raw})
        turn = manager.contexts[identifier]['meta']['turn_id']
        manager.rpc.emit('item/completed', {'item': {'id': 'msg-' + turn, 'type': 'agentMessage',
                         'phase': 'final_answer', 'text': 'Etapa sintética entregue.'}})
        manager.rpc.emit('turn/completed', {'turn': {'id': turn, 'status': 'completed'}})
    aguardar_fim(manager, identifier)
