"""Anthropic Messages API provider for the neutral conversation history."""
from __future__ import annotations

import re

from inferencia_api import RESPOSTA_CORTADA, ErroIA, Resposta, mapear_erro, seguro

NOME = 'anthropic'
TIMEOUT = 600
# A truncated or paused stage must not reach the pipeline as if it were complete.
PARADAS_COM_ERRO = {
    'refusal': ('O modelo recusou a solicitação nesta etapa.', 'recusa'),
    'max_tokens': (RESPOSTA_CORTADA, 'max_tokens'),  # how to raise the ceiling: in the log (inferencia_api.ServidorAPI._laco)
    'model_context_window_exceeded': ('A conversa excedeu a janela de contexto do modelo. Abra uma nova '
                                      'conversa.', 'contexto'),
    'pause_turn': ('A API pausou a resposta antes do fim; a etapa não foi concluída.', 'incompleta'),
}


# A refusal that arrives before any output (empty content, no output tokens) is billed only in these categories of
# ``stop_details.category``. Page: https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback ("How
# refusals are billed"), read on 01/12/2026: "a refusal that arrives before any output is billed when its
# `stop_details.category` is "bio", "frontier_llm", or "reasoning_extraction". [...] A refusal before any output in any
# other category, or with a `null` category, is not billed. Either way, `content` is empty and token counts appear in
# `usage`." The page says these are the categories with low false positives "as of September 2026" and that they may
# change: when it does, this list is what to update. A mid-stream refusal bills the input and the output already streamed.
RECUSA_COBRADA_ANTES_DA_SAIDA = ('bio', 'frontier_llm', 'reasoning_extraction')
RECUSA_NAO_COBRADA_CONHECIDA = ('cyber', 'general_harms', None)  # the page lists them as not billed (null: a normal, permanent value)


def _bloco_texto(texto):
    return {'type': 'text', 'text': texto}


def _preenchido(texto):
    """The API rejects empty or whitespace-only text blocks."""
    return bool(texto and texto.strip())


def _resultado(mensagem):
    texto = mensagem.get('texto')
    conteudo = [_bloco_texto(texto if _preenchido(texto) else '(sem conteúdo)')]
    conteudo += [{'type': 'image', 'source': {'type': 'base64', 'media_type': imagem['mime'], 'data': imagem['dados']}}
                 for imagem in mensagem.get('imagens') or []]
    return {'type': 'tool_result', 'tool_use_id': mensagem['id'], 'is_error': bool(mensagem.get('erro')),
            'content': conteudo}


def converter(historico):
    """Neutral history -> Messages API turns, merging consecutive roles and dropping empty turns."""
    mensagens = []
    for mensagem in historico:
        papel = mensagem.get('papel')
        if papel == 'usuario':
            texto = mensagem.get('texto')
            role, conteudo = 'user', [_bloco_texto(texto if _preenchido(texto) else '(vazio)')]
        elif papel == 'ferramenta':
            role, conteudo = 'user', [_resultado(mensagem)]
        elif papel == 'assistente':
            role = 'assistant'
            conteudo = [item['item'] for item in mensagem.get('opaco') or [] if item.get('provedor') == NOME]
            if _preenchido(mensagem.get('texto')):
                conteudo.append(_bloco_texto(mensagem['texto']))
            conteudo += [{'type': 'tool_use', 'id': c['id'], 'name': c['nome'], 'input': c['argumentos']}
                         for c in mensagem.get('chamadas') or []]
        else:
            continue
        if not conteudo:
            continue
        if mensagens and mensagens[-1]['role'] == role:
            mensagens[-1]['content'].extend(conteudo)
        else:
            mensagens.append({'role': role, 'content': conteudo})
    return mensagens


class ProvedorAnthropic:
    def __init__(self, chave: str, cliente=None):
        if cliente is None:
            import anthropic
            cliente = anthropic.Anthropic(api_key=chave, max_retries=2, timeout=TIMEOUT)
        self.cliente = cliente

    def gerar(self, *, modelo, instrucoes, historico, ferramentas, max_tokens, ao_texto, cancelado, esforco=None):
        pedido = {'model': modelo, 'max_tokens': max_tokens, 'messages': converter(historico),
                  'cache_control': {'type': 'ephemeral'},
                  'tools': [{'name': f['name'], 'description': f['description'], 'input_schema': f['parameters']}
                            for f in ferramentas]}
        if instrucoes:
            pedido['system'] = instrucoes
        if esforco:
            # Front 2: the stage's effort (inferencia_api.NIVEIS_DE_ESFORCO). Without it, the model's default, as before. A
            # change of effort between calls invalidates the cache of the messages (claude-api skill, prompt-caching.md,
            # Invalidation hierarchy): the next call writes them again.
            pedido['output_config'] = {'effort': esforco}
        interrompido = False
        fluxo = None
        try:
            with self.cliente.messages.stream(**pedido) as stream:
                fluxo = stream
                for evento in stream:
                    if cancelado():
                        interrompido = True
                        break
                    if getattr(evento, 'type', None) == 'text':
                        ao_texto(evento.text)
                final = stream.current_message_snapshot if interrompido else stream.get_final_message()
        except Exception as exc:
            erro = mapear_erro(exc, NOME)
            if erro.uso is None and not erro.uso_desconhecido:
                _uso_parcial_do_fluxo(erro, fluxo)  # the stream broke after it began: what was already billed
            raise erro from exc
        return self._resposta(final, interrompido)

    def classificar(self, *, modelo, instrucoes, texto, max_tokens):
        """The scope classifier (item 13): one short non-streamed call, no tools. Thinking off where the model accepts it
        (Claude Haiku 5.5, at effort low; claude-api skill, shared/models.md). A refusal comes back as an empty text with
        its usage, so it is billed and then read as a failure, never a category (B1 of the Coruja on 2909455)."""
        pedido = {'model': modelo, 'max_tokens': max_tokens, 'system': instrucoes,
                  'messages': [{'role': 'user', 'content': texto}], 'output_config': {'effort': 'low'}}
        if modelo.startswith('claude-haiku-5'):
            pedido['thinking'] = {'type': 'disabled'}
        try:
            final = self.cliente.messages.create(**pedido)
        except Exception as exc:
            raise mapear_erro(exc, NOME) from exc
        texto = '' if final.stop_reason == 'refusal' else ''.join(
            b.text for b in final.content if getattr(b, 'type', None) == 'text')
        return Resposta(texto, (), uso_da_resposta(final.usage), final.model)

    @staticmethod
    def _resposta(final, interrompido):
        texto = ''.join(b.text for b in final.content if getattr(b, 'type', None) == 'text')
        if not interrompido and final.stop_reason in PARADAS_COM_ERRO:
            raise _erro_da_parada(final)  # before the tool calls are built: a truncated one has a partial input, not always an object
        try:
            chamadas = () if interrompido else tuple(
                {'id': b.id, 'nome': b.name, 'argumentos': dict(b.input or {})}
                for b in final.content if getattr(b, 'type', None) == 'tool_use')
        except Exception as exc:  # noqa: BLE001 - a tool input that is not an object: the same failure as always, now carrying the billed usage
            raise ErroIA('Falha inesperada na API: ' + seguro(exc), **_gasto_da_resposta(final)) from exc
        return Resposta(texto, chamadas, uso_da_resposta(final.usage), final.model, uso_parcial=interrompido)


def _gasto_da_resposta(final) -> dict:
    """The usage and model of a finished response, for an error that carries them (unknown when the response has no usage)."""
    uso = getattr(final, 'usage', None)
    return {'uso': uso_da_resposta(uso), 'modelo': getattr(final, 'model', None)} if uso is not None else \
        {'uso_desconhecido': True, 'modelo': getattr(final, 'model', None)}


def _categoria_da_recusa(final):
    detalhes = getattr(final, 'stop_details', None)
    return detalhes.get('category') if isinstance(detalhes, dict) else getattr(detalhes, 'category', None)


def _recusa_nao_cobrada(final) -> bool:
    return (getattr(final, 'stop_reason', None) == 'refusal' and not final.content
            and not getattr(getattr(final, 'usage', None), 'output_tokens', 0)
            and _categoria_da_recusa(final) not in RECUSA_COBRADA_ANTES_DA_SAIDA)


def _erro_da_parada(final) -> ErroIA:
    """The error of a stop that is not a complete answer. It carries the billed usage, except a refusal before any output
    that the provider does not bill (RECUSA_COBRADA_ANTES_DA_SAIDA): no usage, as before; a category the page does not list
    is also not counted, and the error says there was a refusal without cost."""
    mensagem, codigo = PARADAS_COM_ERRO[final.stop_reason]
    motivo = _motivo_da_recusa(final)
    if _recusa_nao_cobrada(final):
        categoria = _categoria_da_recusa(final)
        if categoria in RECUSA_NAO_COBRADA_CONHECIDA:
            return ErroIA(mensagem, codigo=codigo, motivo=motivo)
        limpa = re.sub(r'[^A-Za-z0-9_.-]+', '_', categoria)[:60] if isinstance(categoria, str) else 'invalida'
        return ErroIA(mensagem, codigo=codigo, recusa_sem_custo=limpa or 'vazia', motivo=motivo)
    return ErroIA(mensagem, codigo=codigo, motivo=motivo, **_gasto_da_resposta(final))


def _motivo_da_recusa(final) -> str | None:
    """The category the provider gave for a refusal (``stop_details.category``), cleaned, for the screen's "Detalhes"
    (item 13, camada e); None for any other stop or without a category."""
    if getattr(final, 'stop_reason', None) != 'refusal':
        return None
    categoria = _categoria_da_recusa(final)
    return (re.sub(r'[^A-Za-z0-9_.-]+', '_', categoria)[:60] or None) if isinstance(categoria, str) else None


def _uso_parcial_do_fluxo(erro, fluxo):
    """The failure came in the middle of a stream: whatever the SDK had already accumulated (the input is known
    from the first event; the output only up to then) goes on the error, as a lower bound. A failure before the
    first event, or a stream that cannot say, leaves the error as it is: nothing known, nothing invented."""
    try:
        parcial = fluxo.current_message_snapshot
        uso = parcial.usage
        if uso is None or _recusa_nao_cobrada(parcial):
            return
        dados = uso_da_resposta(uso)
        modelo = getattr(parcial, 'model', None)
    except Exception:  # noqa: BLE001 - no message started (the SDK asserts), or an unexpected shape
        return
    erro.uso, erro.modelo, erro.uso_parcial = dados, modelo, True


def uso_da_resposta(uso) -> dict:
    """Usage in the priced kinds (custo.TIPOS). Here ``input_tokens`` excludes the cache, which
    comes apart: reads, and writes split by validity (5 minutes, the TTL these requests use, or 1 hour)."""
    entrada = getattr(uso, 'input_tokens', None) or 0
    escrita = getattr(uso, 'cache_creation_input_tokens', None) or 0
    criacao = getattr(uso, 'cache_creation', None)
    escrita_1h = (getattr(criacao, 'ephemeral_1h_input_tokens', None) or 0) if criacao is not None else 0
    return {'entrada': entrada, 'saida': getattr(uso, 'output_tokens', None) or 0,
            'cache_leitura': getattr(uso, 'cache_read_input_tokens', None) or 0, 'cache_escrita': escrita,
            'entrada_sem_cache': entrada, 'cache_escrita_5m': max(0, escrita - escrita_1h),
            'cache_escrita_1h': min(escrita_1h, escrita) if escrita else escrita_1h}
