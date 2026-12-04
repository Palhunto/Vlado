"""A régua da OpenAI: o mesmo roteiro da linha de base (linha_de_base.py), respondido pela Responses API, para o ensaio do comando
da prova (scripts/prova_modelos.py --simulado) com "provedor": "openai". Sem rede, sem chave, sem chamada paga.

- ``ClienteOpenAI`` fica no lugar de ``openai.OpenAI``: recebe o pedido do adaptador (provedor_openai.ProvedorOpenAI), confere a forma
  (``conferir_forma``), passa-o à forma que o roteiro e o medidor da linha de base leem (``para_o_roteiro``), responde a próxima
  chamada do roteiro e devolve eventos de stream da Responses API (texto, argumentos de ferramenta, ``response.completed`` com o uso).
- ``MedidorOpenAI``: as mesmas partes e os mesmos caracteres por token da linha de base, com a regra de cache da OpenAI no lugar da
  da Anthropic.
- A chamada do classificador de escopo (item 13, camada c), antes da rodada, é a única que o adaptador faz sem stream
  (provedor_openai.ProvedorOpenAI.classificar). ``conferir_classificador`` confere a forma dela; o medidor a mede como a linha de base
  mede a da Anthropic (a etapa ``classificador``: sem ferramentas e sem cache, tudo o que ela lê é entrada sem cache); a resposta vem
  inteira, como a Responses API responde sem stream, com a palavra que deixa a pergunta seguir.

A regra de cache, da página https://developers.openai.com/api/docs/guides/prompt-caching (lida em 03/12/2026, sem data na página),
para o GPT-5.6 e depois (o GPT-6.1 Sol da tabela de preços): cache ligado por padrão (modo implícito, validade padrão de 30 minutos);
"The minimum cacheable prompt length is 1,024 tokens for GPT-5.6 and later"; "Cache reuse requires the entire rendered prefix to
match"; a busca vai do ponto de corte mais longo ao mais curto; a leitura informada é o ponto exato; a gravação de 30 minutos custa
1,25 vez a entrada e a leitura 0,05 vez no GPT-6.1 Sol (os preços são os de precos_modelos.json); "cached_tokens counts billed
reads and excludes tokens charged as writes", e a entrada comum é input_tokens - cached_tokens - cache_write_tokens.
SUPOSIÇÃO, não medida: os pontos de corte implícitos ficam no fim de cada item do pedido (a página não diz onde ficam no GPT-5.6 e
depois); tudo o que a chamada traz de novo, num pedido de 1.024 tokens ou mais, é gravado; abaixo disso, nada se lê nem se grava; os
tokens são os da linha de base (o tokenizador da OpenAI não é medido); o relógio não anda (nada expira em 30 minutos); o classificador
escreve só a palavra, sem raciocínio, como na régua da Anthropic (o adaptador da OpenAI não desliga o raciocínio do modelo, e a sobra
de max_output_tokens é para ele: a régua não a mede).
"""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
from unittest import mock

import linha_de_base as regua

MINIMO = 1024  # tokens: the shortest prompt the cache takes (GPT-5.6 and later)
CHAVES_DO_PEDIDO = {'model', 'input', 'max_output_tokens', 'store', 'stream', 'include', 'tools', 'instructions'}
CHAVES_DA_FERRAMENTA = {'type', 'name', 'description', 'parameters', 'strict'}
CHAVES_DO_CLASSIFICADOR = {'model', 'instructions', 'input', 'max_output_tokens', 'store'}  # provedor_openai.classificar
ERRO = 'ERRO: '  # how the adapter marks a tool's failure in its output (provedor_openai._saida_ferramenta)


def conferir_classificador(pedido):
    """The scope classifier's request (item 13, camada c) as the OpenAI adapter sends it: anything else stops the measure."""
    def parar(motivo):
        raise AssertionError('Fora da régua da OpenAI: classificador ' + motivo + '. Ensine a régua antes, num commit próprio.')
    if not isinstance(pedido, dict) or set(pedido) != CHAVES_DO_CLASSIFICADOR:
        parar(f'com {sorted(pedido) if isinstance(pedido, dict) else type(pedido).__name__}')
    if pedido['store'] is not False:
        parar('guardado (store)')
    if type(pedido['max_output_tokens']) is not int or not isinstance(pedido['model'], str) or not isinstance(pedido['instructions'], str):
        parar('com max_output_tokens, modelo ou instruções de outro tipo')
    entrada = pedido['input']
    if (not isinstance(entrada, list) or len(entrada) != 1 or not isinstance(entrada[0], dict)
            or set(entrada[0]) != {'role', 'content'} or entrada[0]['role'] != 'user' or not isinstance(entrada[0]['content'], str)):
        parar('com outra entrada')


def conferir_forma(pedido):
    """Stops on whatever this ruler would not count or would count wrong."""
    def parar(motivo):
        raise AssertionError('Fora da régua da OpenAI: ' + motivo + '. Ensine a régua antes, num commit próprio.')
    if not isinstance(pedido, dict) or set(pedido) != CHAVES_DO_PEDIDO:
        parar(f'pedido com {sorted(pedido) if isinstance(pedido, dict) else type(pedido).__name__}')
    if (pedido['store'], pedido['stream'], pedido['include']) != (False, True, ['reasoning.encrypted_content']):
        parar('store, stream ou include de outro valor')
    if type(pedido['max_output_tokens']) is not int or not isinstance(pedido['model'], str) or not isinstance(pedido['instructions'], str):
        parar('max_output_tokens, modelo ou instruções de outro tipo')
    for ferramenta in pedido['tools']:
        if set(ferramenta) != CHAVES_DA_FERRAMENTA or ferramenta['type'] != 'function' or ferramenta['strict'] is not False:
            parar(f'ferramenta com {sorted(ferramenta)}')
    nomes = {f['name'] for f in pedido['tools']}
    for item in pedido['input']:
        if item.get('role') == 'user':
            if set(item) != {'role', 'content'} or [c.get('type') for c in item['content']] != ['input_text']:
                parar('mensagem do usuário de outra forma')
        elif item.get('role') == 'assistant':
            if set(item) != {'role', 'content'} or not isinstance(item['content'], str):
                parar('mensagem do modelo de outra forma')
        elif item.get('type') == 'function_call':
            if set(item) != {'type', 'call_id', 'name', 'arguments'} or item['name'] not in nomes:
                parar('chamada de ferramenta de outra forma ou não declarada')
            if not isinstance(json.loads(item['arguments']), dict):
                parar('argumentos que não são objeto')
        elif item.get('type') == 'function_call_output':
            if set(item) != {'type', 'call_id', 'output'}:
                parar('resultado de ferramenta de outra forma')
            if not isinstance(item['output'], str):
                tipos = [c.get('type') for c in item['output']]
                if tipos[:1] != ['input_text'] or set(tipos[1:]) - {'input_image'}:
                    parar(f'resultado com {tipos}')
                for imagem in item['output'][1:]:
                    if not imagem['image_url'].startswith('data:image/png;base64,'):
                        parar('imagem que não é PNG em base64')
        else:
            parar(f'item {item.get("type") or item.get("role")}')  # a reasoning item included: this ruler never answers one


def _resultado(item):
    """A tool output as the ruler's script reads it: the text without the adapter's error mark, then the images."""
    saida = item['output']
    texto, imagens = (saida, []) if isinstance(saida, str) else (saida[0]['text'], saida[1:])
    erro = texto.startswith(ERRO)
    conteudo = [{'type': 'text', 'text': texto[len(ERRO):] if erro else texto}]
    conteudo += [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png',
                                              'data': i['image_url'].partition('base64,')[2]}} for i in imagens]
    return {'type': 'tool_result', 'tool_use_id': item['call_id'], 'is_error': erro, 'content': conteudo}


def para_o_roteiro(pedido):
    """The request in the form the ruler's script and meter read (the one the Anthropic adapter sends), same content, same order:
    instructions as system, the tool definitions, and the items as messages (calls with the model's turn, outputs with the user's)."""
    mensagens = []

    def juntar(papel, bloco):
        if mensagens and mensagens[-1]['role'] == papel:
            mensagens[-1]['content'].append(bloco)
        else:
            mensagens.append({'role': papel, 'content': [bloco]})
    for item in pedido['input']:
        if item.get('role') == 'user':
            juntar('user', {'type': 'text', 'text': item['content'][0]['text']})
        elif item.get('role') == 'assistant':
            juntar('assistant', {'type': 'text', 'text': item['content']})
        elif item['type'] == 'function_call':
            juntar('assistant', {'type': 'tool_use', 'id': item['call_id'], 'name': item['name'], 'input': json.loads(item['arguments'])})
        else:
            juntar('user', _resultado(item))
    return {'model': pedido['model'], 'max_tokens': pedido['max_output_tokens'], 'system': pedido['instructions'],
            'tools': [{'name': f['name'], 'description': f['description'], 'input_schema': f['parameters']} for f in pedido['tools']],
            'messages': mensagens}


class MedidorOpenAI(regua.Medidor):
    """The linha de base's parts and tokens, with the OpenAI cache: the longest earlier prefix (same model, at the end of an item)
    is read; what is new is written; under ``MINIMO`` tokens, nothing is read nor written."""

    def medir(self, pedido, etapa):
        lista = self.blocos(pedido)
        acumulado, prefixos, tokens = hashlib.sha256(pedido['model'].encode('utf-8')), [], []
        for bloco in lista:
            acumulado.update(hashlib.sha256(bloco['bruto'].encode('utf-8')).digest())
            prefixos.append(acumulado.hexdigest())
            tokens.append(regua.tokens(bloco['partes'], sum(x * y for x, y in bloco['imagens'])) * regua.fator(pedido['model']))
        ate = [sum(tokens[:i + 1]) for i in range(len(tokens))]
        total = round(ate[-1])
        # the longest earlier prefix; only those of MINIMO tokens or more were ever written
        achado = next((i for i in range(len(lista) - 1, -1, -1) if prefixos[i] in self.escritos), -1)
        if total < MINIMO:
            lido = gravado = 0
        else:
            lido = round(ate[achado]) if achado >= 0 else 0
            gravado = total - lido
            self.escritos.update(p for p, n in zip(prefixos, ate) if n >= MINIMO)
        partes = {nome: regua.somar(*(b['partes'] for b in grupo)) for nome, grupo in (('estavel', lista[:achado + 1]), ('novo', lista[achado + 1:]))}
        self.chamadas.append({'numero': len(self.chamadas) + 1, 'etapa': etapa, 'modelo': pedido['model'], 'max_tokens': pedido['max_tokens'],
                              'caracteres': sum(sum(p.values()) for p in partes.values()), 'prefixo_estavel': sum(partes['estavel'].values()),
                              'partes': partes, 'tokens': {'lido': lido, 'gravado': gravado, 'sem_cache': total - lido - gravado}})
        return lido, gravado


class _Eventos:
    """The stream of one response, as the SDK gives it: iterable, with ``close``."""

    def __init__(self, eventos):
        self.eventos, self.fechado = list(eventos), False

    def __iter__(self):
        for evento in self.eventos:
            if self.fechado:
                return
            yield evento

    def close(self):
        self.fechado = True


class ClienteOpenAI:
    """In the place of ``openai.OpenAI``: answers the next call of the linha de base's script in Responses API events."""

    def __init__(self, perfil, medidor=None):
        self.roteiro = regua.Cliente(perfil, medidor or MedidorOpenAI())
        self.medidor, self.falhas = self.roteiro.medidor, self.roteiro.falhas
        self.responses = self

    def create(self, **pedido):
        if 'stream' not in pedido:  # the scope classifier (item 13, camada c): the one call the adapter makes without stream
            return self._classificar(pedido)
        try:
            conferir_forma(pedido)
            final = self.roteiro._responder(para_o_roteiro(pedido))
        except Exception as exc:
            self.falhas.append(exc)
            raise
        medido = self.medidor.chamadas[-1]['tokens']
        eventos, saida = [], []
        for bloco in final.content:
            if bloco.type == 'text':
                eventos.append(NS(type='response.output_text.delta', delta=bloco.text))
                saida.append(NS(type='message', content=[NS(type='output_text', text=bloco.text)]))
            else:
                argumentos = json.dumps(bloco.input, ensure_ascii=False)
                eventos.append(NS(type='response.function_call_arguments.delta', delta=argumentos))
                saida.append(NS(type='function_call', call_id=bloco.id, name=bloco.name, arguments=argumentos))
        entrada = medido['lido'] + medido['gravado'] + medido['sem_cache']
        uso = NS(input_tokens=entrada, output_tokens=final.usage.output_tokens,
                 input_tokens_details=NS(cached_tokens=medido['lido'], cache_write_tokens=medido['gravado'],
                                         cache_write_tokens_details=NS(ttl_30m_tokens=medido['gravado'], ttl_12h_tokens=0)),
                 output_tokens_details=NS(reasoning_tokens=round(regua.NOMINAL['raciocinio'] * regua.fator(pedido['model']))))
        incompleta = NS(reason='max_output_tokens') if final.stop_reason == 'max_tokens' else None
        resposta = NS(output=saida, usage=uso, model=pedido['model'], incomplete_details=incompleta)
        eventos.append(NS(type='response.incomplete' if incompleta else 'response.completed', response=resposta))
        return _Eventos(eventos)

    def _classificar(self, pedido):
        """The classifier's call, measured as the linha de base measures the Anthropic one (``Medidor.medir_classificador``: the
        stage ``classificador``, all it reads is uncached input, it writes only the word that lets the question go on), and
        answered whole, as the Responses API answers without stream."""
        try:
            conferir_classificador(pedido)
            entrada, saida = self.medidor.medir_classificador(
                {'model': pedido['model'], 'max_tokens': pedido['max_output_tokens'], 'system': pedido['instructions'],
                 'messages': [{'role': 'user', 'content': pedido['input'][0]['content']}]}, regua.RESPOSTA_DO_CLASSIFICADOR)
        except Exception as exc:
            self.falhas.append(exc)
            raise
        uso = NS(input_tokens=entrada, output_tokens=saida,
                 input_tokens_details=NS(cached_tokens=0, cache_write_tokens=0,
                                         cache_write_tokens_details=NS(ttl_30m_tokens=0, ttl_12h_tokens=0)),
                 output_tokens_details=NS(reasoning_tokens=0))
        mensagem = NS(type='message', content=[NS(type='output_text', text=regua.RESPOSTA_DO_CLASSIFICADOR)])
        return NS(output=[mensagem], usage=uso, model=pedido['model'], incomplete_details=None)


def montar(root, modelo='gpt-6.1-sol'):
    """The linha de base's synthetic case, in a data folder whose provider is OpenAI and whose list allows ``modelo``."""
    regua.montar(root)
    config = regua.ler_json(Path(root) / 'configuracao.json')
    regua.escrever_json(Path(root) / 'configuracao.json', {**config, 'provedor': 'openai', 'modelo_preferido': modelo,
                                                           'orcamento': {**(config.get('orcamento') or {}), 'modelos_permitidos': [modelo]}})


def rodar(perfil, modelo='gpt-6.1-sol'):
    """One question of the linha de base through the OpenAI adapter, measured: {'chamadas', 'usos', 'conversa', 'escopo'}; ``escopo``,
    what the round's record keeps of the scope classifier (item 13), whose call is the first of ``chamadas``."""
    import provedor_openai
    cliente = ClienteOpenAI(perfil)
    criar = lambda inferencia, chave: provedor_openai.ProvedorOpenAI(chave, cliente=cliente)  # noqa: E731
    fabrica = lambda root, callback: regua.ServidorSimulado(root, callback, criar_provedor=criar)  # noqa: E731
    with tempfile.TemporaryDirectory(prefix='vlado-regua-openai-') as pasta, ExitStack() as pilha:
        root = Path(pasta)
        montar(root, modelo)
        for dono, nome in regua.PORTAS_DA_REDE:
            pilha.enter_context(mock.patch.object(dono, nome, regua._sem_rede))
        pilha.enter_context(mock.patch.dict(os.environ))
        for nome in regua.inferencia_api.CHAVES.values():
            os.environ.pop(nome, None)
        manager = regua.codex_apuracao.Conversas(root, fabrica)
        try:
            identificador = manager.perguntar({'caso': regua.CASO, 'pergunta': regua.PERGUNTA})['conversa']
            conversa = regua.aguardar_fim(manager, identificador, timeout=300)
            regua.aguardar_threads(manager)
            run = manager.contexts[identificador]['run']
            usos = [regua.ler_json(p) for p in sorted((run / 'saidas').glob('api_uso_*.json'))]
            escopo = regua.ler_json(run / 'registro.json').get('escopo')
        finally:
            regua.encerrar_gerenciador(manager)
    if cliente.falhas:
        raise AssertionError(f'A régua da OpenAI parou: {cliente.falhas[0]}') from cliente.falhas[0]
    return {'chamadas': cliente.medidor.chamadas, 'usos': usos, 'conversa': conversa, 'escopo': escopo}
