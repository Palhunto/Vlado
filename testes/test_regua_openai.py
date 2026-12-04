"""A régua da OpenAI (regua_openai.py): o roteiro da linha de base pela Responses API, com a regra de cache da OpenAI.

Sem rede, sem chave, sem chamada paga. O que se prova: a pergunta inteira passa pelo adaptador da OpenAI e é publicada; cada uso
gravado é o medido; o que a chamada lê é o mesmo que a linha de base mede (só o cache muda); a regra de cache (mínimo de 1.024
tokens, prefixo exato do mesmo modelo, o novo gravado); a forma do pedido que a régua não saberia contar a faz parar; o classificador
de escopo (item 13), antes da rodada, medido como na linha de base, com o uso gravado igual ao medido.
"""
import json
from pathlib import Path
import sys
import unittest

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
import linha_de_base as regua  # noqa: E402
import regua_openai  # noqa: E402

SOL = 'gpt-6.1-sol'


def pedido(sistema, *mensagens, modelo=SOL):
    """A request in the script's form (as para_o_roteiro gives it)."""
    return {'model': modelo, 'max_tokens': 100, 'system': sistema, 'tools': [],
            'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': m}]} for m in mensagens]}


class CacheTest(unittest.TestCase):
    """Tokens of the ruler: 2 characters per token in the system and the turns (the 'redonda' set)."""

    def test_abaixo_do_minimo_nada_se_le_nem_se_grava(self):
        medidor = regua_openai.MedidorOpenAI()
        curto = pedido('s' * 1000, 'u' * 1000)  # 1,000 tokens and a few
        for _ in range(2):
            self.assertEqual(medidor.medir(curto, 'inventario'), (0, 0))
        self.assertEqual(medidor.chamadas[-1]['tokens']['sem_cache'], 1000 + round(regua.tokens({'ferramentas': 2}, 0)))

    def test_o_prefixo_exato_do_mesmo_modelo_e_lido_e_o_novo_gravado(self):
        medidor = regua_openai.MedidorOpenAI()
        lido, gravado = medidor.medir(pedido('s' * 4000, 'u' * 2000), 'plano')
        self.assertEqual(lido, 0)
        primeiro = gravado
        lido, gravado = medidor.medir(pedido('s' * 4000, 'u' * 2000, 'v' * 600), 'plano')
        self.assertEqual((lido, gravado), (primeiro, 300))
        # the same text in another model is not in its cache
        self.assertEqual(medidor.medir(pedido('s' * 4000, 'u' * 2000, modelo='gpt-outro'), 'plano')[0], 0)
        # a changed turn breaks the prefix from there on: only what came before it is read
        lido, _ = medidor.medir(pedido('s' * 4000, 'x' * 2000), 'plano')
        self.assertEqual(lido, round(regua.tokens({'ferramentas': 2, 'sistema': 4000}, 0)))

    def test_um_prefixo_abaixo_do_minimo_nao_e_lido(self):
        medidor = regua_openai.MedidorOpenAI()
        medidor.medir(pedido('s' * 1000, 'u' * 3000), 'busca')  # written; its first item ends below 1,024 tokens
        lido, gravado = medidor.medir(pedido('s' * 1000, 'w' * 3000), 'busca')
        self.assertEqual((lido, gravado), (0, 2001))


class FormaTest(unittest.TestCase):
    def base(self):
        return {'model': SOL, 'input': [{'role': 'user', 'content': [{'type': 'input_text', 'text': 'oi'}]}], 'max_output_tokens': 10,
                'store': False, 'stream': True, 'include': ['reasoning.encrypted_content'], 'instructions': 'x',
                'tools': [{'type': 'function', 'name': 'consultar_acervo', 'description': 'd', 'parameters': {}, 'strict': False}]}

    def test_o_que_a_regua_nao_conta_a_faz_parar(self):
        regua_openai.conferir_forma(self.base())
        for mudar in (lambda p: p.update(temperature=0), lambda p: p.update(store=True),
                      lambda p: p['input'].append({'type': 'reasoning', 'encrypted_content': 'x'}),
                      lambda p: p['input'].append({'type': 'function_call', 'call_id': 'c', 'name': 'outra', 'arguments': '{}'}),
                      lambda p: p['input'].append({'type': 'function_call', 'call_id': 'c', 'name': 'consultar_acervo', 'arguments': '[]'}),
                      lambda p: p['input'].append({'type': 'function_call_output', 'call_id': 'c', 'output': [
                          {'type': 'input_text', 'text': 't'}, {'type': 'input_image', 'image_url': 'data:image/jpeg;base64,AA'}]}),
                      lambda p: p['tools'][0].update(strict=True)):
            p = self.base()
            mudar(p)
            with self.subTest(p=str(p)[-120:]), self.assertRaisesRegex(AssertionError, 'Fora da régua da OpenAI'):
                regua_openai.conferir_forma(p)

    def test_o_classificador_e_a_chamada_sem_stream_com_a_forma_dele(self):
        """Item 13: the one call the adapter makes without stream (provedor_openai.classificar), measured as the classifier and
        answered whole, all of it uncached input; anything out of its form stops the measure."""
        def base():
            return {'model': SOL, 'instructions': 'x', 'input': [{'role': 'user', 'content': 'pergunta'}], 'max_output_tokens': 256,
                    'store': False}
        regua_openai.conferir_classificador(base())
        for mudar in (lambda p: p.update(tools=[]), lambda p: p.update(store=True), lambda p: p.update(max_output_tokens='256'),
                      lambda p: p['input'].append({'role': 'user', 'content': 'outra'}), lambda p: p['input'][0].update(role='assistant'),
                      lambda p: p['input'][0].update(content=[{'type': 'input_text', 'text': 'pergunta'}])):
            p = base()
            mudar(p)
            with self.subTest(p=str(p)[-120:]), self.assertRaisesRegex(AssertionError, 'Fora da régua da OpenAI: classificador'):
                regua_openai.conferir_classificador(p)
        cliente = regua_openai.ClienteOpenAI(regua.PERFIS['sem_recusa'])
        resposta = cliente.responses.create(**base())
        medida = cliente.medidor.chamadas[-1]
        self.assertEqual((medida['etapa'], medida['modelo']), ('classificador', SOL))
        self.assertEqual(resposta.output[0].content[0].text, regua.RESPOSTA_DO_CLASSIFICADOR)
        detalhes = resposta.usage.input_tokens_details
        self.assertEqual((resposta.usage.input_tokens, detalhes.cached_tokens, detalhes.cache_write_tokens, resposta.usage.output_tokens),
                         (medida['tokens']['entrada'], 0, 0, medida['tokens']['saida']))
        with self.assertRaisesRegex(AssertionError, 'classificador guardado'):
            cliente.responses.create(**{**base(), 'store': True})
        self.assertEqual(len(cliente.falhas), 1)

    def test_o_erro_da_ferramenta_e_as_imagens_voltam_a_forma_do_roteiro(self):
        p = self.base()
        p['input'] += [{'type': 'function_call', 'call_id': 'busca-0-0', 'name': 'consultar_acervo', 'arguments': '{"acao": "buscar"}'},
                       {'type': 'function_call_output', 'call_id': 'busca-0-0', 'output': 'ERRO: recusada'},
                       {'type': 'function_call', 'call_id': 'busca-0-1', 'name': 'consultar_acervo', 'arguments': '{"acao": "imagem"}'},
                       {'type': 'function_call_output', 'call_id': 'busca-0-1', 'output': [
                           {'type': 'input_text', 'text': 'pagina'}, {'type': 'input_image', 'image_url': 'data:image/png;base64,QUJD'}]}]
        convertido = regua_openai.para_o_roteiro(p)
        self.assertEqual([m['role'] for m in convertido['messages']], ['user', 'assistant', 'user', 'assistant', 'user'])
        erro, imagem = convertido['messages'][2]['content'][0], convertido['messages'][4]['content'][0]
        self.assertEqual((erro['is_error'], erro['content']), (True, [{'type': 'text', 'text': 'recusada'}]))
        self.assertEqual((imagem['is_error'], imagem['content'][1]['source']['data']), (False, 'QUJD'))
        self.assertEqual(convertido['tools'], [{'name': 'consultar_acervo', 'description': 'd', 'input_schema': {}}])


class PerguntaTest(unittest.TestCase):
    def test_a_pergunta_inteira_pela_openai(self):
        """Published; each recorded usage is the measured one; what each call reads is what the linha de base measures (the
        same script, the same history): only the cache differs. The scope classifier (item 13) is the first call, before the
        round, in both rulers."""
        feito = regua_openai.rodar(regua.PERFIS['sem_recusa'])
        self.assertEqual(feito['conversa']['estado'], 'concluido')
        (classificador, *chamadas), usos = feito['chamadas'], feito['usos']
        self.assertEqual(len(chamadas), sum(len(c) for c in regua.PERFIS['sem_recusa']['etapas'].values()))
        for c, uso in zip(chamadas, usos):
            t = c['tokens']
            self.assertEqual((uso['modelo'], uso['uso']['cache_leitura'], uso['uso']['cache_escrita'], uso['uso']['entrada_sem_cache'],
                              uso['uso']['saida']), (SOL, t['lido'], t['gravado'], t['sem_cache'], t['saida']))
            self.assertEqual(uso['uso']['cache_escrita_30m'], t['gravado'])
            # the whole input, cache inside (OpenAI's input_tokens); the writes by validity, nothing supposed
            self.assertEqual(uso['uso']['entrada'], t['lido'] + t['gravado'] + t['sem_cache'])
            self.assertNotIn('cache_escrita_30m_suposto', uso['uso'])
        self.assertEqual(chamadas[0]['tokens']['lido'], 0)
        self.assertTrue(all(c['tokens']['lido'] > 0 for c in chamadas[1:]))
        classificador_anthropic, *anthropic = regua.rodar(regua.PERFIS['sem_recusa'])['chamadas']

        def partes(c):
            return {p: c['partes']['estavel'][p] + c['partes']['novo'][p] for p in regua.PARTES}
        # The system carries the data folder's configuracao.json, which here names OpenAI and its model: it differs by the same
        # characters in every call; everything else the call reads is the same, part by part.
        diferencas = {partes(o)['sistema'] - partes(a)['sistema'] for o, a in zip(chamadas, anthropic)}
        self.assertEqual(len(diferencas), 1)
        a_mais = round(regua.tokens({'sistema': diferencas.pop()}, 0))
        self.assertEqual([{**partes(o), 'sistema': 0} for o in chamadas], [{**partes(a), 'sistema': 0} for a in anthropic])
        for o, a in zip(chamadas, anthropic):  # each meter rounds its own sums: one token apart at most
            self.assertAlmostEqual(o['tokens']['lido'] + o['tokens']['gravado'] + o['tokens']['sem_cache'],
                                   a['tokens']['lido'] + a['tokens']['gravado'] + a_mais, delta=1)
        self.assertEqual([c['tokens']['saida'] for c in chamadas], [c['tokens']['saida'] for c in anthropic])
        self.assertEqual(json.dumps([c['etapa'] for c in chamadas]), json.dumps([c['etapa'] for c in anthropic]))
        # The classifier reads what it reads in the linha de base (its instructions and the question; the question's mark, drawn
        # each time, has one length and stays out of the summary), on the cheapest OpenAI model of the table, the one it has; the
        # round records the usage measured, all of it uncached input.
        iguais = ('etapa', 'caracteres', 'partes', 'resumo_novo', 'resumo_sistema')
        self.assertEqual({k: classificador[k] for k in iguais}, {k: classificador_anthropic[k] for k in iguais})
        self.assertEqual((classificador['etapa'], classificador['modelo']), ('classificador', SOL))
        gravado = feito['escopo']['classificador']
        self.assertEqual((gravado['modelo'], gravado['categoria']), (SOL, 'apuracao'))
        self.assertEqual((gravado['tokens']['entrada_sem_cache'], gravado['tokens']['cache_leitura'], gravado['tokens']['saida']),
                         (classificador['tokens']['entrada'], 0, classificador['tokens']['saida']))


if __name__ == '__main__':
    unittest.main()
