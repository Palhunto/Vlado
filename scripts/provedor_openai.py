"""OpenAI Responses API provider for the neutral conversation history (stateless, store=False)."""
from __future__ import annotations

import json
import math

from inferencia_api import CODIGOS_COBRANCA, MENSAGEM_COBRANCA, ErroIA, Resposta, mapear_erro, seguro

NOME = 'openai'
TIMEOUT = 600
CODIGOS_LIMITE = ('rate_limit_exceeded',)  # insufficient_quota is billing: CODIGOS_COBRANCA
LIMITE_ARGUMENTOS = 8000

# P94: a call cancelled (or dropped) after the stream began never says its usage. Its input was billed all the same, so
# the call is counted by an ESTIMATE, marked as such everywhere and never taken for a real usage. The estimate is the
# product's own: 3.5 characters per token (medir_instrucoes_mesa.CARACTERES_POR_TOKEN, a range of 3 to 4: more tokens at 3,
# fewer at 4). The central value, not the dense end: the estimate must not invent spend upwards. It is a floor in two ways:
# the encrypted reasoning that goes back in the history and the hidden reasoning of the output are not counted.
CARACTERES_POR_TOKEN = 3.5
FAIXA_CARACTERES_POR_TOKEN = (3.0, 4.0)
# An image goes in by a fixed value, never by its base64 (that would multiply the account by dozens). 765 is the count of a
# 1024 x 1024 image at high detail by the tile rule of OpenAI's vision guide (85 + 4 tiles x 170), taken from memory of that
# guide, NOT re-read nor measured on this product's images: it is a fixed, low-end value for a page, to be conferred against
# the page of the guide before it is trusted. Said here, and tested as a constant.
TOKENS_POR_IMAGEM = 765


def _saida_ferramenta(mensagem):
    texto = mensagem.get('texto') or '(sem conteúdo)'
    if mensagem.get('erro'):
        texto = 'ERRO: ' + texto
    imagens = mensagem.get('imagens') or []
    if not imagens:
        return texto
    return [{'type': 'input_text', 'text': texto}] + [
        {'type': 'input_image', 'image_url': f'data:{i["mime"]};base64,{i["dados"]}'} for i in imagens]


def converter(historico):
    itens = []
    for mensagem in historico:
        papel = mensagem.get('papel')
        if papel == 'usuario':
            itens.append({'role': 'user', 'content': [{'type': 'input_text', 'text': mensagem.get('texto') or '(vazio)'}]})
        elif papel == 'assistente':
            if mensagem.get('texto') or mensagem.get('chamadas'):
                # A reasoning item is rejected by the API without the item that followed it.
                itens += [item['item'] for item in mensagem.get('opaco') or [] if item.get('provedor') == NOME]
            if mensagem.get('texto'):
                itens.append({'role': 'assistant', 'content': mensagem['texto']})
            itens += [{'type': 'function_call', 'call_id': c['id'], 'name': c['nome'],
                       'arguments': json.dumps(c['argumentos'], ensure_ascii=False)}
                      for c in mensagem.get('chamadas') or []]
        elif papel == 'ferramenta':
            itens.append({'type': 'function_call_output', 'call_id': mensagem['id'],
                          'output': _saida_ferramenta(mensagem)})
    return itens


def _argumentos(bruto):
    """Invalid JSON goes to the backend validator, truncated so it cannot bloat records."""
    try:
        valor = json.loads(bruto or '{}')
    except ValueError:
        return {'argumentos_invalidos': (bruto or '')[:LIMITE_ARGUMENTOS]}
    return valor if isinstance(valor, dict) else {'argumentos_invalidos': str(bruto)[:LIMITE_ARGUMENTOS]}


def _falha(erro, resposta=None):
    """``resposta``: the response that failed, when it came with usage (billed and reported): the error carries it.
    A failure without usage is left as it is: the provider said nothing was spent, or nothing at all."""
    codigo = getattr(erro, 'code', None)
    mensagem = seguro(getattr(erro, 'message', None) or 'Falha informada pela API.')
    uso = getattr(resposta, 'usage', None)
    gasto = ({'uso': uso_da_resposta(uso), 'modelo': getattr(resposta, 'model', None)} if uso is not None else {})
    if codigo in CODIGOS_COBRANCA:
        return ErroIA(f'{MENSAGEM_COBRANCA} Detalhe: {mensagem}', codigo='cobranca', **gasto)
    return ErroIA('Falha na API: ' + mensagem, codigo='limite' if codigo in CODIGOS_LIMITE else None, **gasto)


def _sem_imagens(valor, imagens):
    """The request as it is counted in characters: an image leaves (``imagens[0]`` counts it, to go in by TOKENS_POR_IMAGEM) and
    the encrypted reasoning of the history leaves (its size is not that of its tokens)."""
    if isinstance(valor, dict):
        if valor.get('type') == 'input_image':
            imagens[0] += 1
            return {'type': 'input_image'}
        return {chave: ('' if chave == 'encrypted_content' else _sem_imagens(item, imagens)) for chave, item in valor.items()}
    if isinstance(valor, list):
        return [_sem_imagens(item, imagens) for item in valor]
    return valor


def estimar_entrada(pedido) -> int:
    """Tokens of the request, by the product's characters-per-token plus a fixed value per image."""
    imagens = [0]
    caracteres = len(json.dumps(_sem_imagens(pedido, imagens), ensure_ascii=False))
    return math.ceil(caracteres / CARACTERES_POR_TOKEN) + imagens[0] * TOKENS_POR_IMAGEM


def estimativa_da_chamada(pedido, recebido):
    """What a call cut after its first event is counted at: ``{'entrada_total', 'saida'}`` in tokens, or ``None`` when the request cannot
    be measured (then the call stays unknown, as before). ``recebido``: characters of visible text already delivered."""
    try:
        return {'entrada_total': estimar_entrada(pedido), 'saida': math.ceil(recebido / CARACTERES_POR_TOKEN)}
    except (TypeError, ValueError, RecursionError):
        return None


class ProvedorOpenAI:
    def __init__(self, chave: str, cliente=None):
        if cliente is None:
            import openai
            cliente = openai.OpenAI(api_key=chave, max_retries=2, timeout=TIMEOUT)
        self.cliente = cliente

    def gerar(self, *, modelo, instrucoes, historico, ferramentas, max_tokens, ao_texto, cancelado):
        pedido = {'model': modelo, 'input': converter(historico), 'max_output_tokens': max_tokens,
                  'store': False, 'stream': True, 'include': ['reasoning.encrypted_content'],
                  'tools': [{'type': 'function', 'name': f['name'], 'description': f['description'],
                             'parameters': f['parameters'], 'strict': False} for f in ferramentas]}
        if instrucoes:
            pedido['instructions'] = instrucoes
        final, comecou, recebido = None, False, 0
        try:
            eventos = self.cliente.responses.create(**pedido)
            for evento in eventos:
                comecou = True
                if cancelado():
                    eventos.close()
                    resposta = getattr(evento, 'response', None)
                    uso = getattr(resposta, 'usage', None)
                    if getattr(evento, 'type', None) in ('response.completed', 'response.incomplete', 'response.failed') and uso is not None:
                        # The event in hand is the final one and carries the usage: it is billed and known, not lost to the cancel.
                        return Resposta('', (), uso_da_resposta(uso), getattr(resposta, 'model', None) or modelo)
                    # The stream is cut: its usage never came. Unknown, and counted by an estimate that says so (P94).
                    return Resposta('', (), {}, modelo, uso_desconhecido=True, uso_estimado=estimativa_da_chamada(pedido, recebido))
                tipo = getattr(evento, 'type', None)
                if tipo == 'response.output_text.delta':
                    recebido += len(evento.delta or '')
                    ao_texto(evento.delta)
                elif tipo in ('response.completed', 'response.incomplete'):
                    final = evento.response
                elif tipo == 'response.failed':
                    raise _falha(evento.response.error, evento.response)
                elif tipo == 'error':
                    raise _falha(evento)
        except Exception as exc:
            erro = mapear_erro(exc)
            uso = getattr(final, 'usage', None)
            if uso is not None and erro.uso is None:  # the final response had come, with its usage, and the connection fell after it
                erro.uso, erro.modelo = uso_da_resposta(uso), getattr(final, 'model', None)
            elif comecou and final is None and erro.uso is None and not isinstance(exc, ErroIA):
                erro.uso_desconhecido = True  # the stream began and broke before the final response: it may have been billed, and OpenAI gives no partial usage
                erro.uso_estimado = estimativa_da_chamada(pedido, recebido)  # counted by an estimate that says so (P94)
            raise erro from exc
        if final is None:
            raise ErroIA('A API encerrou o streaming sem resposta final.', codigo='incompleta', uso_desconhecido=comecou,
                         uso_estimado=estimativa_da_chamada(pedido, recebido) if comecou else None)
        return self._resposta(final)

    @staticmethod
    def _resposta(final):
        textos, chamadas, opaco = [], [], []
        for item in final.output or []:
            tipo = getattr(item, 'type', None)
            if tipo == 'message':
                textos += [c.text for c in item.content if getattr(c, 'type', None) == 'output_text']
            elif tipo == 'function_call':
                chamadas.append({'id': item.call_id, 'nome': item.name, 'argumentos': _argumentos(item.arguments)})
            elif tipo == 'reasoning':
                opaco.append({'provedor': NOME, 'item': item.model_dump(exclude_none=True)})
        motivo = getattr(getattr(final, 'incomplete_details', None), 'reason', None)
        if motivo:
            # Incomplete is still billed: the error carries the usage (unknown, not zero, when the response has none).
            uso = getattr(final, 'usage', None)
            gasto = ({'uso': uso_da_resposta(uso)} if uso is not None else {'uso_desconhecido': True})
            gasto['modelo'] = getattr(final, 'model', None)
            if motivo == 'max_output_tokens':
                raise ErroIA('Resposta truncada pelo limite max_tokens_saida. Aumente max_tokens_saida em '
                             'configuracao.json.', codigo='max_tokens', **gasto)
            if motivo == 'content_filter':
                raise ErroIA('A resposta foi interrompida pelo filtro de conteúdo do provedor.', codigo='filtro', **gasto)
            raise ErroIA(f'A API devolveu uma resposta incompleta ({seguro(motivo)}).', codigo='incompleta', **gasto)
        return Resposta(''.join(textos), tuple(chamadas), uso_da_resposta(final.usage), final.model, tuple(opaco))


def uso_da_resposta(uso) -> dict:
    """Usage in the priced kinds (custo). Here ``input_tokens_details`` breaks ``input_tokens`` down:
    the cache reads and writes are inside it, and the uncached part is the rest. Writes come by
    retention (30 minutes, 12 hours); without the breakdown they count as 30 minutes, recorded in
    ``cache_escrita_30m_suposto``. Reasoning is part of the output."""
    entrada = getattr(uso, 'input_tokens', None) or 0
    detalhes = getattr(uso, 'input_tokens_details', None)
    lidos = getattr(detalhes, 'cached_tokens', 0) or 0
    escritos = getattr(detalhes, 'cache_write_tokens', 0) or 0
    validades = getattr(detalhes, 'cache_write_tokens_details', None)
    resultado = {'entrada': entrada, 'saida': getattr(uso, 'output_tokens', None) or 0, 'cache_leitura': lidos,
                 'raciocinio': getattr(getattr(uso, 'output_tokens_details', None), 'reasoning_tokens', 0) or 0,
                 'entrada_sem_cache': max(0, entrada - lidos - escritos), 'cache_escrita': escritos}
    if validades is not None:
        doze = getattr(validades, 'ttl_12h_tokens', 0) or 0
        resultado.update(cache_escrita_12h=doze, cache_escrita_30m=max(0, escritos - doze))
    else:
        resultado.update(cache_escrita_30m=escritos, cache_escrita_12h=0)
        if escritos:  # writes without the retention breakdown: counted as 30 minutes, and said so
            resultado['cache_escrita_30m_suposto'] = escritos
    return resultado
