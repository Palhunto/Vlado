"""OpenAI Responses API provider for the neutral conversation history (stateless, store=False)."""
from __future__ import annotations

import base64
import json
import math
import struct

from inferencia_api import (CODIGOS_COBRANCA, CODIGOS_LIMITE_PAINEL, MENSAGEM_COBRANCA, MENSAGEM_LIMITE_PAINEL, ErroIA,
                            Resposta, mapear_erro, seguro)

NOME = 'openai'
TIMEOUT = 600
CODIGOS_LIMITE = ('rate_limit_exceeded',)  # insufficient_quota is billing: CODIGOS_COBRANCA
LIMITE_ARGUMENTOS = 8000

# P94: a call cancelled (or dropped) after the stream began never says its usage. Its input was billed all the same, so
# the call is counted by an ESTIMATE, marked as such everywhere and never taken for a real usage. The estimate is the
# product's own: 3.5 characters per token (medir_instrucoes_mesa.CARACTERES_POR_TOKEN, a range of 3 to 4: more tokens at 3,
# fewer at 4). The central value, not the dense end: the estimate must not invent spend upwards. What is counted is what the model
# READS (CAMPOS_LIDOS, the instructions and the tool definitions), never the JSON around it, whose keys, quotes, escapes and
# identifiers made the request 15 to 16 % larger than its content. It is a floor in three ways: the encrypted reasoning that goes
# back in the history, the hidden reasoning of the output and the tokens the API adds around each item are not counted.
CARACTERES_POR_TOKEN = 3.5
FAIXA_CARACTERES_POR_TOKEN = (3.0, 4.0)
# The fields of an input item that carry text the model reads: message content, tool output, call name and arguments, reasoning
# summary and refusal text. Roles, types, identifiers and the encrypted reasoning are left out.
CAMPOS_LIDOS = ('content', 'output', 'text', 'name', 'arguments', 'summary', 'refusal')
# Output that never reaches the screen and is estimated by its characters too: the stage a tool call saves travels in its arguments.
SAIDA_FORA_DA_TELA = ('response.function_call_arguments.delta', 'response.refusal.delta')
# An image never goes in by its base64 (that would multiply the account by dozens): it goes in by the tokens the vision guide gives for its
# dimensions, read from the image header. Page: https://developers.openai.com/api/docs/guides/images-vision, read in full on 01/12/2026. It
# gives the rule by model: tiles ("Scale down to fit in a 2048px x 2048px square, maintaining aspect ratio."; "If the shortest side exceeds
# 768px, scale it down to 768px and round down the other dimension."; "Count the 512px squares needed to cover the image."; "Add the model's
# base tokens to the tile tokens."), with base / per tile 70 / 140 for gpt-5.1 and 85 / 170 for gpt-4o and gpt-4.1; and 32 px patches ("Multiply
# the patch count by the model's multiplier and round up"), 1.2 for the gpt-5.2 to gpt-6 families, with 2,500 patches at most in high. The model
# of this product's table (gpt-6.1-sol, precos_modelos.json) is NOT named on the page, and the product sends no ``detail`` (the page: it
# "defaults to `auto`"). So no rule is known to be the model's: the image is counted by the LOWEST count the page gives for its dimensions
# among those rules, never above what any of them says. A PDF page as the product renders it (zoom 1.5, A4: 893 x 1263 px): tiles of gpt-5.1
# 70 + 6 x 140 = 910; of gpt-4o 85 + 6 x 170 = 1105; patches 28 x 40 x 1.2 = 1344: it counts 910. An image whose header cannot be read is
# counted at one tile of the lowest rule (70 + 140), the least any image takes in a tile model.
TOKENS_DA_IMAGEM_SEM_MEDIDA = 210
TILES_DA_PAGINA = ((70, 140), (85, 170))  # (base tokens, tokens per 512 px tile): gpt-5.1; gpt-4o and gpt-4.1
MULTIPLICADOR_DE_PATCHES, PATCHES_MAXIMOS = 1.2, 2500


def tokens_da_imagem(largura, altura) -> int:
    """The lowest token count that the vision guide gives for an image of ``largura`` x ``altura`` px (rules above), at detail auto."""
    maior = max(largura, altura)
    if maior > 2048:
        largura, altura = max(1, largura * 2048 // maior), max(1, altura * 2048 // maior)
    patches = min(math.ceil(largura / 32) * math.ceil(altura / 32), PATCHES_MAXIMOS)
    candidatos = [math.ceil(round(patches * MULTIPLICADOR_DE_PATCHES, 6))]
    ladrilho_l, ladrilho_a = largura, altura
    if min(largura, altura) > 768:
        ladrilho_l, ladrilho_a = (768, altura * 768 // largura) if largura <= altura else (largura * 768 // altura, 768)
    ladrilhos = math.ceil(ladrilho_l / 512) * math.ceil(ladrilho_a / 512)
    candidatos += [base + ladrilhos * por_ladrilho for base, por_ladrilho in TILES_DA_PAGINA]
    return min(candidatos)


def _dimensoes(url):
    """(width, height) of an image sent as a ``data:`` URL, from its PNG or JPEG header; ``None`` when it cannot be read."""
    if not isinstance(url, str):
        return None
    try:
        bruto = base64.b64decode(url.partition(',')[2][:131072])  # the header is in the first bytes; 131072 is a multiple of 4
        if bruto[:8] == b'\x89PNG\r\n\x1a\n' and len(bruto) >= 24:
            largura, altura = struct.unpack('>II', bruto[16:24])
        elif bruto[:2] == b'\xff\xd8':
            posicao, largura, altura = 2, 0, 0
            while posicao + 9 <= len(bruto):
                if bruto[posicao] != 0xFF:
                    posicao += 1
                    continue
                marcador = bruto[posicao + 1]
                if 0xC0 <= marcador <= 0xCF and marcador not in (0xC4, 0xC8, 0xCC):
                    altura, largura = struct.unpack('>HH', bruto[posicao + 5:posicao + 9])
                    break
                if marcador == 0xFF or marcador == 0x01 or 0xD0 <= marcador <= 0xD8:
                    posicao += 1 if marcador == 0xFF else 2
                    continue
                posicao += 2 + struct.unpack('>H', bruto[posicao + 2:posicao + 4])[0]
        else:
            return None
    except (ValueError, TypeError, struct.error):
        return None
    return (largura, altura) if largura > 0 and altura > 0 else None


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
    if codigo in CODIGOS_LIMITE_PAINEL:  # the spend limit set in the provider's panel (inferencia_api)
        return ErroIA(f'{MENSAGEM_LIMITE_PAINEL} Detalhe: {mensagem}', codigo='limite_painel', **gasto)
    if codigo in CODIGOS_COBRANCA:
        return ErroIA(f'{MENSAGEM_COBRANCA} Detalhe: {mensagem}', codigo='cobranca', **gasto)
    return ErroIA('Falha na API: ' + mensagem, codigo='limite' if codigo in CODIGOS_LIMITE else None, **gasto)


def _caracteres_lidos(valor, imagens) -> int:
    """Characters of the text the model reads in the input of a request (``CAMPOS_LIDOS``). An image is not characters: it adds its tokens, by
    its dimensions (``tokens_da_imagem``), to ``imagens[0]``. A value of no JSON kind raises ``TypeError``: the request cannot be measured."""
    if isinstance(valor, str):
        return len(valor)
    if isinstance(valor, list):
        return sum(_caracteres_lidos(item, imagens) for item in valor)
    if isinstance(valor, dict):
        if valor.get('type') == 'input_image':
            dimensoes = _dimensoes(valor.get('image_url'))
            imagens[0] += tokens_da_imagem(*dimensoes) if dimensoes else TOKENS_DA_IMAGEM_SEM_MEDIDA
            return 0
        return sum(_caracteres_lidos(valor[campo], imagens) for campo in CAMPOS_LIDOS if campo in valor)
    if valor is None:
        return 0
    raise TypeError(f'valor que não se mede no pedido: {type(valor).__name__}')


def estimar_entrada(pedido) -> int:
    """Tokens of the request: the characters of its content (instructions, input and tool definitions, the schema in compact JSON) by the
    product's characters-per-token, plus the tokens of each image by its dimensions."""
    imagens = [0]
    caracteres = len(pedido.get('instructions') or '') + _caracteres_lidos(pedido.get('input') or [], imagens)
    for ferramenta in pedido.get('tools') or []:
        caracteres += len(ferramenta.get('name') or '') + len(ferramenta.get('description') or '')
        caracteres += len(json.dumps(ferramenta.get('parameters') or {}, ensure_ascii=False, separators=(',', ':')))
    return math.ceil(caracteres / CARACTERES_POR_TOKEN) + imagens[0]


def estimativa_da_chamada(pedido, recebido):
    """What a call cut after its first event is counted at: ``{'entrada_total', 'saida'}`` in tokens, or ``None`` when the request cannot
    be measured (then the call stays unknown, as before). ``recebido``: characters of output already received (visible text, tool-call
    arguments and refusal text)."""
    try:
        return {'entrada_total': estimar_entrada(pedido), 'saida': math.ceil(recebido / CARACTERES_POR_TOKEN)}
    except (AttributeError, TypeError, ValueError, RecursionError):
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
                    resposta, tipo = getattr(evento, 'response', None), getattr(evento, 'type', None)
                    uso = getattr(resposta, 'usage', None)
                    if tipo in ('response.completed', 'response.incomplete', 'response.failed') and uso is not None:
                        # The event in hand is the final one and carries the usage: it is billed and known, not lost to the cancel.
                        return Resposta('', (), uso_da_resposta(uso), getattr(resposta, 'model', None) or modelo)
                    # A failure the API reports is the same failure with a cancel pending: nothing is estimated for it (P94).
                    if tipo == 'response.failed':
                        raise _falha(resposta.error, resposta)
                    if tipo == 'error':
                        raise _falha(evento)
                    # The stream is cut: its usage never came. Unknown, and counted by an estimate that says so (P94).
                    return Resposta('', (), {}, modelo, uso_desconhecido=True, uso_estimado=estimativa_da_chamada(pedido, recebido))
                tipo = getattr(evento, 'type', None)
                if tipo == 'response.output_text.delta':
                    recebido += len(evento.delta or '')
                    ao_texto(evento.delta)
                elif tipo in SAIDA_FORA_DA_TELA:  # received and billed all the same: it only counts in the estimate of a cut call (P94)
                    recebido += len(getattr(evento, 'delta', None) or '')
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

    def classificar(self, *, modelo, instrucoes, texto, max_tokens):
        """The scope classifier (item 13): one short call, no tools, not stored, with the request shape of ``gerar``.
        There is no reasoning control here (N2 of the Coruja): the request carries none, as ``gerar`` does not, so a
        reasoning model uses its default; the room in max_output_tokens is for that."""
        try:
            final = self.cliente.responses.create(model=modelo, instructions=instrucoes,
                                                  input=[{'role': 'user', 'content': texto}],
                                                  max_output_tokens=max(max_tokens, 256), store=False)
        except Exception as exc:
            raise mapear_erro(exc) from exc
        # R2 of the Coruja on 69fb20a: an incomplete answer (max_output_tokens, content_filter) comes back as an empty
        # text with its usage, as the Anthropic refusal does: billed, then read as a failure, never a category.
        if getattr(getattr(final, 'incomplete_details', None), 'reason', None):
            return Resposta('', (), uso_da_resposta(final.usage), getattr(final, 'model', None) or modelo)
        textos = [c.text for item in (final.output or []) if getattr(item, 'type', None) == 'message'
                  for c in item.content if getattr(c, 'type', None) == 'output_text']
        return Resposta(''.join(textos), (), uso_da_resposta(final.usage), getattr(final, 'model', None) or modelo)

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
                raise ErroIA('A resposta foi interrompida pelo filtro de conteúdo do provedor.', codigo='filtro',
                             motivo='content_filter', **gasto)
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
