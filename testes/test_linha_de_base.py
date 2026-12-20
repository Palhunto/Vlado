"""Linha de base do custo de uma pergunta: o que vai ao modelo é exatamente o esperado, até alguém trocar o número."""
import base64
import copy
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import struct
from types import SimpleNamespace
import unittest
from unittest import mock

import linha_de_base as base
from comum import ler_json
import provedor_anthropic
import segredos

COMO_TROCAR = ('\nO que vai ao modelo mudou (ou a tabela de preços). Se a mudança é a pretendida, confira o antes e o depois com '
               '`python testes/linha_de_base.py` e troque o esperado com `python testes/linha_de_base.py --gravar`.')
FERRAMENTA = {'name': 'consultar_acervo', 'description': 'd', 'input_schema': {'type': 'object'}}


def pedido(*mensagens, **mudar):
    return {'model': 'm', 'max_tokens': 1, 'system': 'S' * 10, 'tools': [FERRAMENTA], 'cache_control': {'type': 'ephemeral'},
            'messages': [{'role': papel, 'content': list(blocos)} for papel, *blocos in mensagens], **mudar}


INICIO = len(json.dumps([FERRAMENTA])) + 10  # tools and system


def texto(valor):
    return {'type': 'text', 'text': valor}


def uso(identificador, acao='ler', **argumentos):
    return {'type': 'tool_use', 'id': identificador, 'name': 'consultar_acervo', 'input': {'acao': acao, **argumentos}}


def png(largura=30, altura=40):
    cabecalho = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + struct.pack('>II', largura, altura) + b'\x08\x02\x00\x00\x00'
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png',
                                        'data': base64.b64encode(cabecalho + b'0' * 40).decode('ascii')}}


def resultado(identificador, valor, erro=False, imagens=()):
    return {'type': 'tool_result', 'tool_use_id': identificador, 'is_error': erro, 'content': [texto(valor), *imagens]}


def sem_log():
    return mock.patch('codex_apuracao.log')  # the script's refusals go to the server's log


class LinhaDeBaseTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        proibido = mock.Mock(side_effect=AssertionError('A linha de base não lê chave.'))
        cls.recusadas = {}
        conferir = base.Cliente._conferir_resultados

        def anotar(cliente, p):
            for m in p['messages']:
                for b in m['content']:
                    if b['type'] == 'tool_result' and b['is_error']:
                        etapa, passo, n = b['tool_use_id'].split('-')
                        acao = cliente.perfil['etapas'][etapa][int(passo)]['acoes'][int(n)]
                        cls.recusadas[acao.partition(':')[2]] = b['content'][0]['text']
            return conferir(cliente, p)
        with mock.patch.multiple(segredos, ler_chave=proibido, origem_da_chave=proibido), \
                mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-sintetica-linha-de-base'}), \
                mock.patch('anthropic.Anthropic', proibido), mock.patch.object(base.Cliente, '_conferir_resultados', anotar), sem_log():
            cls.medido = base.medir_tudo()

    def test_o_que_vai_ao_modelo_e_exatamente_o_esperado(self):
        esperado = ler_json(base.ESPERADO)
        self.assertEqual(esperado['regua'], self.medido['regua'], 'A régua ou o roteiro mudou: grave-a antes, num commit próprio, '
                                                                  'medida com o produto de antes.')
        mudou = base.diferencas(esperado, self.medido)
        self.assertEqual(mudou[:20], [], f'{len(mudou)} valor(es) diferente(s).' + COMO_TROCAR)

    def test_o_que_se_publicou_e_o_que_o_roteiro_entregou(self):
        for nome, perfil in base.PERFIS.items():
            saiu = self.medido[nome]['publicado']
            self.assertEqual(list(saiu), ['r1_busca', 'r2_revisao', 'r3_sintese', 'candidatos'])
            candidatos = saiu['candidatos']
            self.assertEqual((candidatos['aceitos'], candidatos['recusados']), (perfil['candidatos'], ['achado_inexistente'] * perfil.get('candidatos_recusados', 0)))
            revisoes = list(saiu.values())[:3]
            self.assertEqual({(r['achados'], r['evidencias']) for r in revisoes}, {(perfil['achados'], perfil['evidencias'])})
            self.assertEqual([r['revisoes_assistidas'] for r in revisoes], [0] + [perfil['achados'] + perfil['correcoes']] * 2)
            self.assertEqual([r['destinos'] for r in revisoes], [0, 0, perfil['achados']])
            self.assertEqual(len({r['resumo'] for r in revisoes} | {candidatos['resumo']}), 4)
            self.assertGreaterEqual(perfil['candidatos'], 6)  # every type at least once
        self.assertTrue(any(p.get('candidatos_recusados') for p in base.PERFIS.values()))

    def test_os_textos_do_modo_legado_entram(self):
        legado = self.medido['legado']
        self.assertEqual(list(legado), ['sistema', *base.instrucoes_mesa.ETAPAS])
        self.assertGreater(legado['sistema'][0], 2000)
        self.assertEqual(len({r for _, r in legado.values()}), len(legado))

    def test_o_esperado_gravado_fecha_consigo_mesmo(self):
        for nome, perfil in base.PERFIS.items():
            esperado = ler_json(base.ESPERADO)[nome]
            # Item 13, camada c: the scope classifier, when the product has it, is one call before the round, out of the
            # roteiro, in the cheapest model, with a short answer.
            classificador = [c['numero'] for c in esperado['chamadas'] if c['etapa'] == 'classificador']
            self.assertEqual({e: v['chamadas'] for e, v in esperado['etapas'].items() if e != 'classificador'},
                             {e: len(c) for e, c in perfil['etapas'].items()})
            self.assertEqual(esperado['etapas'].get('classificador', {}).get('chamadas', 0), len(classificador))
            self.assertEqual([c['numero'] for c in esperado['chamadas']], list(range(1, esperado['total']['chamadas'] + 1)))
            for c in esperado['chamadas']:
                estavel, novo = (sum(c['partes'][n].values()) for n in ('estavel', 'novo'))
                self.assertEqual((estavel + novo, estavel), (c['caracteres'], c['prefixo_estavel']))
                self.assertEqual((c['modelo'], c['max_tokens']),
                                 ('claude-haiku-5-5', 64) if c['numero'] in classificador else ('claude-sonnet-5-5', 64000))

    def test_o_prefixo_so_quebra_onde_uma_imagem_sai_do_contexto(self):
        for nome in base.PERFIS:
            # the scope classifier (item 13, camada c) is a request of its own, before the round: no prefix to keep
            chamadas = [c for c in self.medido[nome]['chamadas'] if c['etapa'] != 'classificador']
            for a, b in zip(chamadas, chamadas[1:]):
                imagens = [sum(len(g) for g in c['imagens'].values()) for c in (a, b)]
                saiu = imagens[1] < imagens[0] + len([x for x in base.PERFIS[nome]['etapas'][a['etapa']][self.passo(chamadas, a)]['acoes']
                                                      if x == 'imagem'])
                with self.subTest(perfil=nome, chamada=b['numero']):
                    self.assertEqual(b['prefixo_estavel'] < a['caracteres'], saiu)

    @staticmethod
    def passo(chamadas, c):
        return sum(x['etapa'] == c['etapa'] and x['numero'] < c['numero'] for x in chamadas)

    def test_cada_recusa_do_roteiro_e_a_que_o_nome_diz(self):
        esperadas = {
            'sem_cobertura': 'Consulte cobertura', 'acao': 'Ação não autorizada', 'buscar_vazia': 'Consulta deve ter',
            'guardar_vazio': 'Entrega da etapa: informe texto', 'outra_etapa': 'Etapa atual: plano', 'buscar_limite': 'Limite deve ser',
            'buscar_modo': 'Modo deve ser', 'sem_busca': 'ao menos uma busca', 'texto_documento': 'Documento fora do corpus',
            'texto_linha': 'Linha inicial', 'texto_pdf': 'formato sem leitura textual', 'ler_forma': 'Referência inválida',
            'ler_fora': 'Busque a passagem', 'imagem_documento': 'Documento fora do corpus', 'imagem_pagina': 'página física positiva',
            'imagem_alem': 'fora do PDF', 'json': 'Expecting', 'objeto': 'deve ser objeto JSON', 'campo': 'Campos não autorizados',
            'texto_vazio': 'Texto da etapa: informe texto', 'lista': 'exige a lista achados',
            'natureza': r'^O achado A001 \(item 1 de achados\): em natureza, use declaracao_documental, alegacao_atribuida',
            'campo_vazio': r'^O achado A001 \(item 1 de achados\): o campo redacao está vazio\. Escreva',
            'evidencias_lista': 'evidencias deve ser uma lista',
            'nao_lida': 'não reconhecida nesta rodada',
            'papel': r'^A evidência \d+ do achado A001 \(item 1 de achados\): em papel, use suporte, contradicao ou contexto\.$',
            'pista': 'Pista sem evidência', 'trecho': 'Trecho literal', 'intervalo': 'Intervalo fora',
            'nao_reaberta': 'Reabra nesta etapa', 'falta_revisao': 'uma revisão para cada achado', 'suporte': 'em suporte, use sustentado',
            'correcao': 'exige correcao', 'buscas': 'informe buscas', 'comparacoes': 'Comparações entre processos', 'sem_decisao': 'Informe decisao_colegiada',
            'decisao': 'use ha, nao_ha', 'falta_destino': 'um destino para cada achado', 'destino': 'Destino inválido',
            'fonte': 'referência sem leitura', 'sem_citacao': 'Incluído sem citação', 'numero': 'sem achado revisado',
            'marca': 'sem destino correspondente', 'candidatos': 'candidat'}
        previstas = [a.partition(':')[2] for p in base.PERFIS.values() for c in p['etapas'].values() for x in c for a in x['acoes']
                     if a.startswith('recusa:')]
        self.assertEqual((sorted(previstas), sorted(self.recusadas)), (sorted(esperadas), sorted(esperadas)))  # each one once
        for tipo, motivo in esperadas.items():
            with self.subTest(recusa=tipo):
                self.assertRegex(self.recusadas[tipo], '(?i)' + motivo)
        self.assertFalse([a for c in base.PERFIS['sem_recusa']['etapas'].values() for x in c for a in x['acoes'] if 'recusa' in a])


class TravasTest(unittest.TestCase):
    """Item 13: what the ruler knows of the travas before the product sends them (camadas c e d)."""

    def test_as_marcas_contam_a_parte_e_saem_do_resumo(self):
        dentro = json.dumps({'resultados': [{'documento_id': 'D001', 'pagina_pdf': 1, 'referencia': 'r'}]})

        def cercado(marca, origem='documento D001, p. 1'):
            return f'<<<DADOS {marca} \u00b7 origem: {origem}>>>\n{dentro}\n<<<FIM DOS DADOS {marca}>>>'
        um, outro = cercado('0123456789ab'), cercado('ba9876543210')
        self.assertEqual(base.sem_marcas(um), (dentro, len(um) - len(dentro)))
        self.assertEqual(base.sem_marcas(dentro), (dentro, 0), 'sem marcas, o texto fica como está')
        trocado = um.replace('<<<FIM DOS DADOS 0123456789ab', '<<<FIM DOS DADOS ba9876543210')
        with self.assertRaisesRegex(AssertionError, 'Fora da régua'):  # o bloco só fecha com a mesma marca
            base.sem_marcas(trocado)
        podado = um + base.PODA  # a imagem saiu do contexto: a nota do produto vem depois das marcas, fora delas
        self.assertEqual(base.sem_marcas(podado), (dentro + base.PODA, len(um) - len(dentro)))
        self.assertEqual(base.Medidor._resultado(podado, False, 'imagem'),
                         {'marcas': len(um) - len(dentro), 'leitura': len(dentro + base.PODA)})
        with self.assertRaisesRegex(AssertionError, 'Fora da régua'):
            base.sem_marcas(um + '\n[outra nota]')
        self.assertEqual(base.resumo(um), base.resumo(outro), 'a marca é sorteada a cada rodada')
        self.assertNotEqual(base.resumo(um), base.resumo(cercado('0123456789ab', 'documento D002, p. 1')), 'a origem conta')
        self.assertEqual(base.Medidor._resultado(um, False, 'ler'), {'marcas': len(um) - len(dentro), 'leitura': len(dentro)})
        self.assertEqual(base.Pedido(pedido(('assistant', uso('a')), ('user', resultado('a', um)))).passagem(('D001', 1)), 'r')
        sistema = ('S\n\nMarca dos dados desta rodada: 0123456789ab. Marcador desta rodada, que nunca aparece em etapa, '
                   'resposta nem citação: VLD-0123456789abcdef.')
        self.assertEqual(base.resumo(sistema), base.resumo(sistema.replace('0123456789ab', 'ffffffffffff', 1)
                                                           .replace('VLD-0123456789abcdef', 'VLD-fedcba9876543210')))
        self.assertNotEqual(base.resumo(sistema), base.resumo(sistema.replace('Marcador', 'Marca')), 'o texto em volta conta')
        pergunta = '<<<PERGUNTA 0123456789ab>>>\nP\n<<<FIM DA PERGUNTA 0123456789ab>>>'
        self.assertEqual(base.resumo(pergunta), base.resumo(pergunta.replace('0123456789ab', 'aaaaaaaaaaaa')))

    def test_o_classificador_e_medido_sem_cache_e_a_forma_dele_e_conferida(self):
        pedido_classificador = {'model': 'claude-haiku-5-5', 'max_tokens': 64, 'system': 'I' * 100,
                                'output_config': {'effort': 'low'}, 'thinking': {'type': 'disabled'},
                                'messages': [{'role': 'user', 'content': 'P' * 40}]}
        base.conferir_classificador(pedido_classificador)
        sem_raciocinio = {k: v for k, v in pedido_classificador.items() if k != 'thinking'}
        for errado in (sem_raciocinio, {**pedido_classificador, 'tools': []}, {**pedido_classificador, 'thinking': {'type': 'adaptive'}},
                       {**pedido_classificador, 'output_config': {'effort': 'high'}},
                       {**pedido_classificador, 'cache_control': {'type': 'ephemeral'}},
                       {**pedido_classificador, 'messages': [{'role': 'user', 'content': [texto('P')]}]}):
            with self.subTest(chaves=sorted(errado)), self.assertRaisesRegex(AssertionError, 'Fora da régua: classificador'):
                base.conferir_classificador(errado)
        medidor = base.Medidor()
        resposta = base.Cliente({'etapas': {}}, medidor).messages.create(**pedido_classificador)
        self.assertEqual((resposta.content[0].text, resposta.stop_reason), ('apuracao', 'end_turn'))
        chamada = medidor.chamadas[0]
        self.assertEqual((chamada['numero'], chamada['etapa'], chamada['prefixo_estavel'], chamada['caracteres']),
                         (1, 'classificador', 0, 140))
        self.assertEqual(chamada['tokens'], {'entrada': 91, 'saida': 5}, '140 caracteres e a palavra, a 2 por token, x 1,3 no Haiku')
        self.assertEqual((resposta.usage.input_tokens, resposta.usage.cache_read_input_tokens,
                          resposta.usage.cache_creation_input_tokens), (91, 0, 0))
        gravado = base.custo.uso_normalizado(provedor_anthropic.uso_da_resposta(resposta.usage))
        medido = base.resumir(medidor.chamadas, [], {}, {'etapas': {}}, {'classificador': {'tokens': gravado}})
        self.assertEqual((medido['etapas']['classificador']['entrada'], medido['total']['entrada']), (91, 91))
        self.assertEqual(medido['total']['usd'], base.custo.custo_da_chamada(base.RAIZ, 'claude-haiku-5-5', gravado)['usd'])
        for registro in ({'classificador': {'tokens': {**gravado, 'saida': 4}}}, {}, None):
            with self.subTest(registro=registro), self.assertRaisesRegex(AssertionError, 'não é o medido'):
                base.resumir(medidor.chamadas, [], {}, {'etapas': {}}, registro)
        self.assertEqual(base.custo_suposto(medidor.chamadas, base.NOMINAL),
                         base.custo.custo_usd({'entrada_sem_cache': 91, 'saida': 5, 'cache_leitura': 0, 'cache_escrita_5m': 0},
                                              base.custo.preco(base.RAIZ, 'claude-haiku-5-5')[1]), 'sem cache e sem raciocínio')


class RodadaTest(unittest.TestCase):
    def parar(self, motivo, *trocas, perfil='sem_recusa'):
        with sem_log(), self.assertRaisesRegex(AssertionError, motivo):
            for troca in trocas:
                troca.start()
                self.addCleanup(troca.stop)
            base.rodar(base.PERFIS[perfil])

    def test_a_rodada_nao_usa_rede_nem_ve_a_chave_do_ambiente(self):
        ambiente = dict.fromkeys(('ANTHROPIC_API_KEY', 'OPENAI_API_KEY'), 'sk-sintetica-linha-de-base')
        portas = (lambda: socket.create_connection(('127.0.0.1', 9), timeout=1), lambda: socket.socket().connect(('127.0.0.1', 9)),
                  lambda: socket.socket().connect_ex(('127.0.0.1', 9)), lambda: socket.getaddrinfo('localhost', 9),
                  lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'x', ('127.0.0.1', 9)))
        vistas, fechadas = [], []

        def responder(cliente, p):
            vistas.append([os.environ.get(nome) for nome in ambiente])
            for porta in portas:
                try:
                    porta()
                except AssertionError as exc:
                    fechadas.append(str(exc))
            raise AssertionError('fim do teste')
        with mock.patch.object(base.Cliente, '_responder', responder), mock.patch.dict(os.environ, ambiente), sem_log(), \
                self.assertRaisesRegex(AssertionError, 'A linha de base parou: fim do teste'):
            base.rodar(base.PERFIS['com_recusa'])
        self.assertEqual((vistas, fechadas), ([[None, None]], ['A linha de base não usa a rede.'] * len(portas)))

    def test_a_pergunta_que_nao_termina_publicada_nao_vira_medida(self):
        recusa = SimpleNamespace(content=[], model='m', stop_reason='refusal', usage=SimpleNamespace())
        self.parar('terminou em erro', mock.patch.object(base.Cliente, '_responder', lambda cliente, p: recusa))

    def test_a_etapa_que_so_ve_o_proprio_turno_para_a_medida(self):
        """No model knows a reference the request does not show; a script that remembered it would show a false economy."""
        converter = provedor_anthropic.converter

        def so_o_turno(historico):
            inicio = max(i for i, m in enumerate(historico) if m.get('papel') == 'usuario')
            return converter(historico[inicio:])
        self.parar('O pedido não traz', mock.patch.object(provedor_anthropic, 'converter', so_o_turno))

    def test_os_resultados_das_etapas_anteriores_esvaziados_param_a_medida(self):
        converter = provedor_anthropic.converter

        def podado(historico):
            inicio = max(i for i, m in enumerate(historico) if m.get('papel') == 'usuario')
            return converter([{**m, 'texto': '{}'} if i < inicio and m.get('papel') == 'ferramenta' and not m.get('erro') else m
                              for i, m in enumerate(historico)])
        self.parar('O pedido não traz', mock.patch.object(provedor_anthropic, 'converter', podado))

    def test_os_dados_das_etapas_anteriores_esvaziados_param_a_medida(self):
        import fluxo_codex
        for perfil in base.PERFIS:
            self.parar('O pedido não traz', mock.patch.object(fluxo_codex.Fluxo, '_dados', lambda fluxo: base.DADOS + '{}'), perfil=perfil)

    def test_o_outro_modelo_no_meio_nao_rele_o_cache_do_primeiro(self):
        gerar = provedor_anthropic.ProvedorAnthropic.gerar

        def outro(provedor, *, modelo, historico, **resto):
            turno = next(m['texto'] for m in reversed(historico) if m.get('papel') == 'usuario')
            modelo = 'claude-opus-5-5' if 'Etapa atual: revisao' in turno else modelo
            return gerar(provedor, modelo=modelo, historico=historico, **resto)
        with mock.patch.object(provedor_anthropic.ProvedorAnthropic, 'gerar', outro), sem_log():
            medido = base.rodar(base.PERFIS['com_recusa'])
        revisao = [c for c in medido['chamadas'] if c['etapa'] == 'revisao']
        sintese = [c for c in medido['chamadas'] if c['etapa'] == 'sintese']
        geracao = [c for c in medido['chamadas'] if c['etapa'] == 'geracao_inicial']
        self.assertEqual((revisao[0]['prefixo_estavel'], revisao[0]['modelo']), (0, 'claude-opus-5-5'))
        self.assertGreater(revisao[1]['prefixo_estavel'], 0)
        self.assertLess(sintese[0]['prefixo_estavel'], geracao[-1]['caracteres'] + 1)  # back to what the first model had read


    def test_a_publicacao_que_muda_aparece_mesmo_com_os_mesmos_numeros(self):
        """A redaction changed on the way to the record, with the same size: nothing the model reads in r1 shows it but this."""
        import fluxo_codex
        publicar = fluxo_codex.publicar

        def trocada(root, caso, rodada, data, **kwargs):  # kwargs: recortar=False, that the flow passes (588f9baa)
            if data['revisao'] == 'r3_sintese':
                data = {**data, 'destinos': [{**d, 'motivo': 'R' + d['motivo'][1:]} for d in data['destinos']]}
            return publicar(root, caso, rodada, data, **kwargs)

        def finalize_sem_conferir(fluxo):
            """The real finalize would refuse the changed record (it diverges from the flow): this one skips that check and
            returns what the real one returns, the publication with caso, rodada and revisao, which the end of _run reads
            for the fidelity measure (since 2982315f)."""
            fluxo.publication = {'caso': fluxo.meta['caso'], 'rodada': fluxo.meta['rodada'], 'revisao': fluxo.data['revisao'],
                                 'geracao': 'g1', 'achados': 0, 'estado': 'verificado', 'registros_sha256': None}
            return fluxo.publication
        with mock.patch.object(fluxo_codex, 'publicar', trocada), \
                mock.patch.object(fluxo_codex.Fluxo, 'finalize', finalize_sem_conferir), sem_log():
            medido = base.rodar(base.PERFIS['com_recusa'])
        esperado = ler_json(base.ESPERADO)['com_recusa']
        self.assertEqual([d.split(':')[0] for d in base.diferencas(esperado, medido)], ['/publicado/r3_sintese/resumo'])


class RoteiroTest(unittest.TestCase):
    """What the product does and the script does not foresee stops the measure, instead of going into it."""

    def responder(self, *mensagens, tentativa=1, plano=(), **mudar):
        cliente = base.Cliente({**base.PERFIS['sem_recusa'], 'etapas': {'plano': list(plano)}}, base.Medidor())
        return cliente._responder(pedido(('user', texto(f'x\nEtapa atual: plano. Tentativa {tentativa}/2.')), *mensagens, **mudar))

    def test_a_chamada_a_mais_e_a_segunda_tentativa(self):
        self.assertEqual(self.responder(plano=[base.chamada(texto=3)]).content[0].text, 're.')
        with self.assertRaisesRegex(AssertionError, 'plano: o produto pediu uma chamada a mais'):
            self.responder()
        with self.assertRaisesRegex(AssertionError, 'Turno fora do roteiro'):
            self.responder(plano=[base.chamada(texto=3)], tentativa=2)

    def test_o_resultado_aceito_ou_recusado_fora_do_roteiro(self):
        for acao in ('cobertura', 'recusa:acao'):
            for recusada in (False, True):
                with self.subTest(acao=acao, recusada=recusada):
                    mensagens = (('assistant', uso('plano-0-0', 'cobertura')), ('user', resultado('plano-0-0', '{}', erro=recusada)))
                    if recusada == acao.startswith('recusa'):
                        self.responder(*mensagens, plano=[base.chamada(acao)])
                        continue
                    with self.assertRaisesRegex(AssertionError, 'recusada, fora' if recusada else 'aceita, fora'):
                        self.responder(*mensagens, plano=[base.chamada(acao)])

    def test_a_acao_a_etapa_e_a_recusa_desconhecidas_param(self):
        for acao in ('apagar', 'guardar_parte', 'recusa:outra'):
            with self.subTest(acao=acao), self.assertRaisesRegex(AssertionError, 'fora da régua'):
                self.responder(plano=[base.chamada(acao)])
        with self.assertRaisesRegex(AssertionError, 'Etapa fora da régua'):
            base.Modelo(base.PERFIS['sem_recusa'], pedido(('user', texto('x'))), 'comparacao', {}).entrega(1)

    def test_a_saida_que_o_produto_registra_e_a_do_modelo_do_pedido(self):
        sonnet = self.responder(plano=[base.chamada(texto=3)], model='claude-sonnet-5-5').usage.output_tokens
        haiku = self.responder(plano=[base.chamada(texto=3)], model='claude-haiku-5-5').usage.output_tokens
        self.assertEqual(haiku, round(sonnet * 1.3))

    def test_a_forma_e_conferida_antes_de_responder(self):
        with self.assertRaisesRegex(AssertionError, 'Fora da régua'):
            self.responder(plano=[base.chamada(texto=3)], thinking={'type': 'adaptive'})

    def test_o_modelo_so_conhece_o_que_o_pedido_traz(self):
        perfil = base.PERFIS['sem_recusa']
        vazio = pedido(('user', texto('x')))
        for etapa, acao in (('busca', 'ler'), ('revisao', 'ler'), ('geracao_inicial', 'guardar'), ('revisao', 'guardar'), ('sintese', 'guardar')):
            with self.subTest(etapa=etapa, acao=acao), self.assertRaisesRegex(base.ForaDoPedido, 'O pedido não traz'):
                base.Modelo(perfil, vazio, etapa, {}).argumentos(acao, 10)
        dados = {'achados_publicados': [{'id': 'A001', 'versoes': [{'versao': 1}]}], 'referencias_por_evidencia': {},
                 'revisoes_assistidas': [{'achado_id': 'A001', 'fontes_reabertas': ['E001']}]}
        with self.assertRaisesRegex(base.ForaDoPedido, 'evidência revisada de A001'):
            base.Modelo(perfil, pedido(('user', texto('x' + base.DADOS + json.dumps(dados)))), 'sintese', {}).argumentos('guardar', 10)
        # An error result, or one cut by the product's limit, teaches nothing.
        hit = json.dumps({'resultados': [{'documento_id': 'D004', 'pagina_pdf': 2, 'referencia': 'r'}]})
        for valor, erro in ((hit, True), (hit[:-3], False)):
            visto = base.Pedido(pedido(('assistant', uso('a')), ('user', resultado('a', valor, erro=erro))))
            self.assertEqual(visto.passagens, {})
        self.assertEqual(base.Pedido(pedido(('assistant', uso('a')), ('user', resultado('a', hit)))).passagem(('D004', 2)), 'r')

    def test_a_conta_so_fecha_com_um_uso_gravado_por_chamada_e_o_do_medidor(self):
        def resumir(roteiro=1, usos=1, lido=7, gravado=8):
            medidor = base.Medidor()
            medidor.medir(pedido(('user', texto('a'))), 'plano')
            medidor.chamadas[0]['tokens'] = {'lido': 7, 'gravado': 8, 'saida': 9}
            registro = {'uso': {'cache_leitura': lido, 'cache_escrita': gravado}, 'custo': {'usd': '0.100000'}}
            return base.resumir(medidor.chamadas, [registro] * usos, {}, {'etapas': {'plano': [base.chamada()] * roteiro}})
        self.assertEqual(resumir()['total']['usd'], '0.100000')
        for errado, motivo in (({'usos': 0}, '1 chamadas e 0 usos'), ({'usos': 2}, '1 chamadas e 2 usos'),
                               ({'roteiro': 2}, 'o roteiro tem 2'), ({'lido': 6}, 'não é o medido'), ({'gravado': 9}, 'não é o medido')):
            with self.subTest(**errado), self.assertRaisesRegex(AssertionError, motivo):
                resumir(**errado)


    def test_os_candidatos_saem_do_trecho_que_o_pedido_traz(self):
        dados = {'evidencias_publicadas': [{'id': 'E001', 'trecho': 'sintetico 02/01/2025 um dois tres quatro cinco'}],
                 'revisoes_assistidas': [{'achado_id': 'A001', 'fontes_reabertas': ['E001']}]}

        def candidatos(dados):
            return base.Modelo({**base.PERFIS['sem_recusa'], 'candidatos': 6}, pedido(('user', texto('x' + base.DADOS + json.dumps(dados)))),
                               'sintese', {})._candidatos()
        feitos = candidatos(dados)
        self.assertEqual([(c['chave'], c['tipo'], c['achado_id'], c['evidencias']) for c in feitos],
                         [(f'C{n}', t, 'A001', ['E001']) for n, t in enumerate(
                             ('pessoa', 'organizacao', 'ligacao', 'acontecimento', 'acontecimento', 'hipotese'), 1)])
        self.assertEqual((feitos[0]['campos']['nome'], feitos[1]['campos']['nome']), ('um dois tres', 'dois tres quatro'))
        self.assertEqual((feitos[2]['campos']['de'], feitos[2]['campos']['para']), ('C1', 'C2'))
        self.assertEqual([c['campos']['datas'][0]['valor'] for c in feitos[3:5]], ['2025-01', '2025-01-02'])
        # Three evidences: the person, the organization and the link of one triple share one, the others go on to the next.
        dados = {'evidencias_publicadas': [{'id': 'E001', 'trecho': 'sintetico 02/01/2025 um dois tres quatro cinco'},
                                           {'id': 'E002', 'trecho': 'sintetico 03/01/2025 seis sete oito nove dez'},
                                           {'id': 'E003', 'trecho': 'sintetico 04/01/2025 onze doze treze catorze quinze'}],
                 'revisoes_assistidas': [{'achado_id': 'A001', 'fontes_reabertas': ['E001', 'E002', 'E003']}]}
        self.assertEqual([c['evidencias'] for c in candidatos(dados)], [['E001'], ['E001'], ['E001'], ['E001'], ['E002'], ['E003']])
        dados['evidencias_publicadas'][0]['trecho'] = 'sem data um dois'
        with self.assertRaisesRegex(base.ForaDoPedido, 'não traz data'):
            candidatos(dados)


class FormaTest(unittest.TestCase):
    """What the meter would not count, or would count wrong, stops it."""

    def certo(self):
        return pedido(('user', texto('a')), ('assistant', texto('n'), uso('c', 'imagem')),
                      ('user', resultado('c', 'r', imagens=[png()]), texto('b')))

    def test_o_pedido_de_hoje_passa(self):
        base.conferir_forma(self.certo())

    def test_o_que_a_regua_nao_conhece_para(self):
        bloco = lambda p, m, b: p['messages'][m]['content'][b]  # noqa: E731
        mudancas = {
            'thinking': lambda p: p.update(thinking={'type': 'adaptive'}), 'esforço': lambda p: p.update(output_config={'effort': 'max'}),
            'tool_choice': lambda p: p.update(tool_choice={'type': 'any'}), 'temperatura': lambda p: p.update(temperature=1),
            'sem cache': lambda p: p.pop('cache_control'), 'cache nulo': lambda p: p.update(cache_control=None),
            'cache de 1 h': lambda p: p.update(cache_control={'type': 'ephemeral', 'ttl': '1h'}),
            'sem sistema': lambda p: p.pop('system'), 'sistema em blocos': lambda p: p.update(system=[texto('S')]),
            'max_tokens': lambda p: p.update(max_tokens='1'), 'max_tokens booleano': lambda p: p.update(max_tokens=True),
            'modelo': lambda p: p.update(model=None), 'campo na ferramenta': lambda p: p['tools'][0].update(strict=True),
            'ferramenta sem campo': lambda p: p['tools'][0].pop('description'), 'papel': lambda p: p['messages'][0].update(role='system'),
            'campo na mensagem': lambda p: p['messages'][0].update(extra=1), 'conteúdo': lambda p: p['messages'][0].update(content='a'),
            'campo no texto': lambda p: bloco(p, 0, 0).update(cache_control={}), 'campo na chamada': lambda p: bloco(p, 1, 1).update(extra=1),
            'campo no resultado': lambda p: bloco(p, 2, 0).update(nota='x'), 'nome': lambda p: bloco(p, 1, 1).update(name='outra'),
            'argumentos': lambda p: bloco(p, 1, 1).update(input='x'), 'is_error': lambda p: bloco(p, 2, 0).update(is_error=0),
            'resultado texto': lambda p: bloco(p, 2, 0).update(content='x'), 'resultado vazio': lambda p: bloco(p, 2, 0).update(content=[]),
            'resultado nulo': lambda p: bloco(p, 2, 0).update(content=None),
            'dois textos': lambda p: bloco(p, 2, 0)['content'].append(texto('x')),
            'imagem antes': lambda p: bloco(p, 2, 0)['content'].reverse(),
            'documento no resultado': lambda p: bloco(p, 2, 0)['content'].append(
                {'type': 'document', 'source': {'type': 'text', 'media_type': 'text/plain', 'data': 'x'}}),
            'campo no texto do resultado': lambda p: bloco(p, 2, 0)['content'][0].update(extra=1),
            'campo na imagem': lambda p: bloco(p, 2, 0)['content'][1].update(extra=1),
            'fonte da imagem': lambda p: bloco(p, 2, 0)['content'][1]['source'].update(extra=1),
            'jpeg': lambda p: bloco(p, 2, 0)['content'][1]['source'].update(media_type='image/jpeg'),
            'imagem por url': lambda p: bloco(p, 2, 0)['content'][1]['source'].update(type='url'),
            'imagem solta': lambda p: p['messages'][0]['content'].append(png()),
            'raciocínio no histórico': lambda p: p['messages'][1]['content'].insert(0, {'type': 'thinking', 'thinking': 'x'}),
            'resultado do lado do modelo': lambda p: p['messages'][1]['content'].append(resultado('c', 'r')),
            'chamada do lado da pessoa': lambda p: p['messages'][0]['content'].append(uso('x')),
            'bloco que não é objeto': lambda p: p['messages'][0]['content'].append('x')}
        for nome, mudar in mudancas.items():
            p = copy.deepcopy(self.certo())
            mudar(p)
            with self.subTest(mudanca=nome), self.assertRaisesRegex(AssertionError, 'Fora da régua'):
                base.conferir_forma(p)
            with self.subTest(medidor=nome), self.assertRaisesRegex(AssertionError, 'Fora da régua'):
                base.Medidor().medir(p, 'busca')

    def test_so_png_tem_o_tamanho_lido(self):
        self.assertEqual(base.dimensoes(png(893, 1263)['source']['data']), (893, 1263))
        for dados in (b'\xff\xd8\xff\xe0' + b'0' * 60, b'\x89PNG\r\n\x1a\n' + b'0' * 60):
            with self.assertRaisesRegex(AssertionError, 'não é PNG'):
                base.dimensoes(base64.b64encode(dados).decode('ascii'))


class MedidorTest(unittest.TestCase):
    def setUp(self):
        self.medidor = base.Medidor()

    def medir(self, *mensagens, **mudar):
        self.medidor.medir(pedido(*mensagens, **mudar), 'busca')
        return self.medidor.chamadas[-1]

    def prefixo(self, *mensagens, **mudar):
        return self.medir(*mensagens, **mudar)['prefixo_estavel']

    def test_o_prefixo_e_o_de_um_pedido_anterior_byte_a_byte(self):
        turno = ('user', texto('a' * 100))
        self.assertEqual(self.prefixo(turno), 0)
        self.assertEqual(self.prefixo(turno, ('assistant', texto('b'))), INICIO + 100)
        self.assertEqual(self.prefixo(('user', texto('a' * 99 + 'A')), ('assistant', texto('b'))), 0)
        self.assertEqual(self.prefixo(turno, system='S' * 9 + 's'), 0)
        self.assertEqual(self.prefixo(turno, tools=[{**FERRAMENTA, 'description': 'D'}]), 0)

    def test_o_haiku_le_e_grava_os_tokens_supostos(self):
        turno = ('user', texto('a' * 1000))
        sonnet = self.medir(turno, model='claude-sonnet-5-5')['tokens']['gravado']
        self.assertEqual(self.medir(turno, model='claude-haiku-5-5')['tokens']['gravado'], round(sonnet * 1.3))
        self.assertEqual(self.medir(turno, ('assistant', texto('b')), model='claude-haiku-5-5')['tokens']['lido'], round(sonnet * 1.3))

    def test_o_cache_e_por_modelo(self):
        turno = ('user', texto('a'))
        self.prefixo(turno)
        self.assertEqual(self.prefixo(turno, model='n'), 0)
        self.assertEqual(self.prefixo(turno, model='n'), INICIO + 1)
        self.assertEqual(self.prefixo(turno), INICIO + 1)  # the first one's is still there
        self.assertEqual([c['modelo'] for c in self.medidor.chamadas], ['m', 'n', 'n', 'm'])

    def test_a_ordem_das_chaves_dos_argumentos_muda_o_prefixo(self):
        normal, trocada = uso('c', x=1), uso('c')
        trocada['input'] = {'x': 1, 'acao': 'ler'}
        self.assertEqual(normal, trocada)
        self.prefixo(('user', texto('a')), ('assistant', normal))
        self.assertEqual(self.prefixo(('user', texto('a')), ('assistant', trocada)), 0)

    def test_o_que_so_o_bloco_leva_tambem_entra_no_prefixo(self):
        def mensagens(**mudar):
            return (('user', texto('a')), ('assistant', uso('c')), ('user', resultado('c', 'r', **mudar)))
        self.prefixo(*mensagens())
        self.assertEqual(self.prefixo(*mensagens(erro=True)), 0)

    def test_so_vale_onde_um_pedido_anterior_terminou(self):
        self.prefixo(('user', texto('a')), ('assistant', texto('b')), ('user', texto('c')))
        self.assertEqual(self.prefixo(('user', texto('a')), ('assistant', texto('b')), ('user', texto('C'))), 0)

    def longo(self, depois):
        return [('user', texto('a')), ('assistant', *(texto(f'{n:02}') for n in range(depois)))]

    def test_a_procura_olha_vinte_posicoes_contando_a_do_marcador(self):
        for distancia, esperado in ((1, INICIO + 1), (19, INICIO + 1), (20, 0), (21, 0)):
            with self.subTest(distancia=distancia):
                self.medidor = base.Medidor()
                self.prefixo(('user', texto('a')))
                self.assertEqual(self.prefixo(*self.longo(distancia)), esperado)

    def test_uma_fila_de_chamadas_ou_de_resultados_conta_uma_posicao(self):
        self.prefixo(('user', texto('a')))
        fila = [f'c{n}' for n in range(25)]  # more than the window, on each side
        self.assertEqual(self.prefixo(('user', texto('a')), ('assistant', *(uso(i) for i in fila)),
                                      ('user', *(resultado(i, 'r') for i in fila))), INICIO + 1)

    def test_a_imagem_retirada_muda_o_prefixo(self):
        antes = [('user', texto('a')), ('assistant', uso('c', 'imagem'))]
        self.prefixo(*antes)
        com = self.medir(*antes, ('user', resultado('c', 'r', imagens=[png(30, 40), png(5, 6)])))
        self.assertEqual(com['imagens'], {'estavel': [], 'novo': [[30, 40], [5, 6]]})
        relida = self.medir(*antes, ('user', resultado('c', 'r', imagens=[png(30, 40), png(5, 6)])), ('assistant', texto('b')))
        self.assertEqual(relida['imagens'], {'estavel': [[30, 40], [5, 6]], 'novo': []})
        sem = self.medir(*antes, ('user', resultado('c', 'r')), ('assistant', texto('b')))
        self.assertEqual((sem['prefixo_estavel'], sem['imagens']),
                         (INICIO + 1 + len('{"acao": "imagem"}'), {'estavel': [], 'novo': []}))

    def test_os_pixels_da_imagem_viram_tokens(self):
        antes = [('user', texto('a')), ('assistant', uso('c', 'imagem'))]
        pequena, grande = (self.medir(*antes, ('user', resultado('c', 'r', imagens=[png(*d)])))['tokens']['gravado']
                           for d in ((30, 40), (300, 400)))
        self.assertEqual(grande - pequena, round(300 * 400 / 750) - round(30 * 40 / 750))

    def test_cada_texto_vai_para_a_sua_parte(self):
        eco = '{"arquivo": "a", "achados": [1, 2], "evidencias": [], "referencias_por_evidencia": {}}'
        c = self.medir(('user', texto('turno' + base.DADOS + '{"dados": 1}')),
                       ('assistant', texto('nota'), uso('g', 'guardar'), uso('l'), uso('e'), uso('t', 'guardar')),
                       ('user', resultado('g', eco), resultado('l', 'lido'), resultado('e', 'não', erro=True), resultado('t', eco[:-9])))
        partes = c['partes']['novo']
        self.assertEqual({k: partes[k] for k in ('turno', 'dados', 'texto_modelo', 'leitura', 'recusa', 'sistema', 'ferramentas')},
                         {'turno': 5, 'dados': len(base.DADOS) + 12, 'texto_modelo': 4, 'leitura': 4, 'recusa': 3, 'sistema': 10,
                          'ferramentas': INICIO - 10})
        cortado = len(eco) - 9  # over the product's limit: no longer JSON
        self.assertEqual(partes['eco'], len('{"achados": [1, 2]}{"evidencias": []}{"referencias_por_evidencia": {}}') + cortado)
        self.assertEqual(partes['recibo'] + partes['eco'], len(eco) + cortado)
        self.assertEqual(partes['argumentos'], sum(len(json.dumps(uso('x', a)['input'])) for a in ('guardar', 'ler', 'ler', 'guardar')))

    def test_o_que_varia_entre_sistemas_tem_tamanho_fixo_e_so_isso(self):
        windows = (r'{"arquivo": "execucoes\\c\\R001\\x.md", "sqlite_consulta": "3.45.1", "metodo": "pypdf 5.1.0; por pagina.", "t": "x\\y\"z", '
                   r'"executada_em_utc": "2026-12-01T01:02:03.456789+00:00"}')
        linux = (r'{"arquivo": "execucoes/c/R001/x.md", "sqlite_consulta": "3.50.40", "metodo": "pypdf 6.10.12; por pagina.", "t": "x\\y\"z", '
                 r'"executada_em_utc": "2031-12-31T01:02:03+00:00"}')
        self.assertEqual(base.normalizar(windows), base.normalizar(linux))
        self.assertIn(r'x\\y\"z', base.normalizar(windows))

    def test_o_que_passa_da_forma_esperada_conta_como_e(self):
        for valor in ('"metodo": "' + 'x' * 30 + '"', '"metodo": "pypdf 5.1.0"', '"metodo": "pypdf x; y"', '"metodo": "pypdf 5.' + '1' * 9 + '; y"',
                      '"metodo": "pypdf 5.1.0.1.1; y"', '"sqlite_consulta": "' + 'x' * 10 + '"', '"sqlite_consulta": "3.' + '1.' * 60 + '"',
                      '"executada_em_utc": "ontem"', '"executada_em_utc": "2026-12-01T' + '1' * 60 + '+00:00"', '"metodo": ""'):
            with self.subTest(valor=valor[:40]):
                self.assertEqual(base.normalizar(valor), valor)
        longo = '"arquivo": "' + 'a\\\\' * 200 + '"'
        self.assertEqual(base.normalizar(longo), longo)
        self.assertEqual(base.normalizar('"metodo": "pypdf 5.1.0; por pagina."'), '"metodo": "pypdf -; por pagina."')

    def test_o_resumo_acusa_a_frase_do_mesmo_tamanho_e_nao_os_identificadores(self):
        self.assertNotEqual(base.resumo('Consulta SOMENTE o corpus'), base.resumo('Consulta QUALQUE o corpus'))
        for n in (64, 32, 20):
            self.assertEqual(base.resumo('id ' + 'a' * n), base.resumo('id ' + 'b' * n))
        for n in (63, 33, 19):
            self.assertNotEqual(base.resumo('id ' + 'a' * n), base.resumo('id ' + 'b' * n))
        self.assertNotEqual(base.resumo('a' * 64), base.resumo('a' * 32))

    def test_o_texto_novo_o_sistema_e_as_ferramentas_tem_resumo(self):
        certo = (('user', texto('abc')), ('assistant', uso('c', consulta='abc')), ('user', resultado('c', 'abc')))

        def resumos(*mensagens, **mudar):
            self.medidor = base.Medidor()
            c = self.medir(*mensagens, **mudar)
            return c['resumo_novo'], c['resumo_sistema'], c['resumo_ferramentas']
        antes = resumos(*certo)
        self.assertEqual(resumos(*certo), antes)
        for mensagens in ((('user', texto('abd')), *certo[1:]), (certo[0], ('assistant', uso('c', consulta='abd')), certo[2]),
                          (*certo[:2], ('user', resultado('c', 'abd'))), (*certo[:2], ('user', resultado('c', 'abc', erro=True)))):
            self.assertNotEqual(resumos(*mensagens)[0], antes[0])
        self.assertNotEqual(resumos(*certo, system='S' * 9 + 's')[1], antes[1])
        self.assertNotEqual(resumos(*certo, tools=[{**FERRAMENTA, 'description': 'e'}])[2], antes[2])


class ComparacaoTest(unittest.TestCase):
    def chamadas(self, **partes):
        escrito = {p: partes.get(p, 0) for p in base.ESCRITA}
        return [{'modelo': 'claude-sonnet-5-5', 'imagens': {'estavel': partes.pop('velhas', []), 'novo': partes.pop('novas', [])},
                 'escrito': escrito, 'partes': {'estavel': base.somar(), 'novo': base.somar(partes)}}]

    def test_os_conjuntos_trazem_os_dois_raciocinios_e_razoes_afastadas(self):
        self.assertEqual({c['raciocinio'] for c in base.CONJUNTOS.values()}, {500, 2700})
        self.assertEqual(len(base.CONJUNTOS), 4)
        for parte in base.PARTES:
            razoes = [c['razoes'][parte] for c in base.CONJUNTOS.values()]
            self.assertEqual((min(razoes), max(razoes)), (1.5, 4.0))

    def test_o_custo_suposto_e_o_da_tabela_de_precos(self):
        c = self.chamadas(leitura=2_000_000, argumentos=1000, novas=[[100, 75]])
        c[0]['partes']['estavel']['leitura'] = 4_000_000
        # redonda: 2M tokens read at 0.10, (1M + 500 + 10) written at 2.50, (500 + 500) out at 10, per million
        self.assertAlmostEqual(float(base.custo_suposto(c, base.NOMINAL)), 0.2 + 2.501275 + 0.01, places=6)
        self.assertGreater(base.custo_suposto(c, base.CONJUNTOS['raciocinio']), base.custo_suposto(c, base.NOMINAL))
        c[0]['modelo'] = 'claude-opus-5-5'
        self.assertGreater(float(base.custo_suposto(c, base.NOMINAL)), 5)

    def test_o_haiku_paga_a_faixa_do_prompt_com_os_tokens_supostos(self):
        c = self.chamadas(leitura=100_000, argumentos=1000)
        c[0]['modelo'] = 'claude-haiku-5-5'
        # redonda: (50000 + 500) written x 1.3 = 65650 of prompt, low tier: 65650 x 0.125 + (500 + 500) x 1.3 x 0.50, per million
        self.assertAlmostEqual(float(base.custo_suposto(c, base.NOMINAL)), 65650 * 0.125 / 1e6 + 1300 * 0.5 / 1e6, places=7)
        self.assertAlmostEqual(float(base.custo_suposto(c, base.NOMINAL, fatores={})), 50500 * 0.125 / 1e6 + 1000 * 0.5 / 1e6, places=7)
        # 160000 characters: 80500 tokens with the arguments, 104650 with the supposition, above the limit: all at the high tier
        c[0]['partes']['novo']['leitura'] = 160_000
        self.assertAlmostEqual(float(base.custo_suposto(c, base.NOMINAL)), 104650 * 0.625 / 1e6 + 1300 * 2.5 / 1e6, places=7)
        self.assertAlmostEqual(float(base.custo_suposto(c, base.NOMINAL, fatores={})), 80500 * 0.125 / 1e6 + 1000 * 0.5 / 1e6, places=7)
        self.assertEqual(base.fator('claude-sonnet-5-5'), 1)

    def test_a_diferenca_pequena_ou_que_muda_de_sinal_nao_decide(self):
        um = self.chamadas(leitura=1_000_000)
        casos = {'economiza': self.chamadas(leitura=800_000), 'encarece': self.chamadas(leitura=1_200_000),
                 'não decide (menos de 10% em algum conjunto)': self.chamadas(leitura=930_000),
                 'sem diferença': self.chamadas(leitura=1_000_000)}
        for dito, depois in casos.items():
            with self.subTest(dito=dito):
                self.assertEqual(base.veredito(um, depois)[1], dito)
        # less reading for more writing: each side wins in one set
        troca = base.veredito(self.chamadas(leitura=1_000_000), self.chamadas(leitura=100_000, argumentos=250_000))[1]
        self.assertEqual(troca, 'não decide (muda de sinal entre os conjuntos)')

    def test_o_limite_vale_em_qualquer_um_dos_conjuntos(self):
        contas, dito = base.veredito(self.chamadas(leitura=20_000), self.chamadas(leitura=14_000))
        pcts = [abs(p) for _, _, p in contas.values()]
        self.assertLess(min(pcts), base.DECIDE)
        self.assertGreater(max(pcts), base.DECIDE)
        self.assertEqual(dito, 'não decide (menos de 10% em algum conjunto)')

    def test_a_tabela_traz_os_quatro_conjuntos_e_o_veredito(self):
        medido = {'total': {}, 'etapas': {}, 'chamadas': self.chamadas(leitura=1_000_000)}
        impresso = base.tabela(medido, {**medido, 'chamadas': self.chamadas(leitura=500_000)})
        for nome in base.CONJUNTOS:
            self.assertIn(nome, impresso)
        self.assertIn('economiza', impresso)
        self.assertNotIn('US$', base.tabela({}, medido))  # nothing to compare with

    def test_a_regua_ou_o_roteiro_mudado_muda_o_resumo_da_regua(self):
        antes = base.regua()
        perfis = copy.deepcopy(base.PERFIS)
        perfis['sem_recusa']['campos']['redacao'] += 1
        for nome, valor in (('PERFIS', perfis), ('JANELA', 19), ('CASO', 'x'), ('PERGUNTA', 'x'), ('LINHAS_POR_PAGINA', 1),
                            ('CONJUNTOS', {}), ('DOCUMENTOS', ()), ('PARTES', ()), ('prosa', str), ('_PALAVRAS', ['x'])):
            with self.subTest(valor=nome), mock.patch.object(base, nome, valor):
                self.assertNotEqual(base.regua(), antes)
        self.assertEqual(base.regua(), antes)

    def test_o_codigo_da_regua_tambem_conta(self):
        antes, ler = base.regua(), Path.read_text
        with mock.patch.object(Path, 'read_text', lambda caminho, **k: ler(caminho, **k).replace("self._campo('redacao')", "'x'")):
            self.assertNotEqual(base.regua(), antes)

    def test_publicar_outra_coisa_nao_e_economia(self):
        antes = {'total': {}, 'etapas': {}, 'publicado': {'r1_busca': {'achados': 7}}, 'chamadas': self.chamadas(leitura=1_000_000)}
        menos = {**antes, 'chamadas': self.chamadas(leitura=500_000)}
        self.assertIn('  economiza', base.tabela(antes, menos))
        for saiu in ({'r1_busca': {'achados': 6}}, {}, None):
            impresso = base.tabela(antes, {**menos, 'publicado': saiu})
            self.assertIn('PUBLICA OUTRA COISA', impresso)
            self.assertNotIn('  economiza', impresso)

    def test_a_tela_diz_que_a_regua_mudou_e_so_grava_quando_pedido(self):
        medido = {'regua': 'b', 'legado': {}, **{n: {'instrucoes': {}, 'total': {}, 'etapas': {}, 'chamadas': self.chamadas(leitura=9)} for n in base.PERFIS}}
        with self.subTest('arquivo'):
            import tempfile
            pasta = tempfile.TemporaryDirectory()
            self.addCleanup(pasta.cleanup)
            arquivo = Path(pasta.name) / 'linha_de_base.json'
            arquivo.write_text(base.escrever({**medido, 'regua': 'a'}), encoding='utf-8')
            antes, saida = arquivo.read_bytes(), io.StringIO()
            with mock.patch.object(base, 'ESPERADO', arquivo), mock.patch.object(base, 'medir_tudo', lambda: medido), \
                    redirect_stdout(saida), mock.patch('sys.argv', ['x']):
                self.assertEqual(base.main(), 1)
                self.assertEqual(arquivo.read_bytes(), antes)
                self.assertIn('A RÉGUA OU O ROTEIRO MUDOU', saida.getvalue())
                with mock.patch('sys.argv', ['x', '--gravar']):
                    self.assertEqual(base.main(), 0)
                self.assertEqual(ler_json(arquivo), json.loads(json.dumps(medido)))
                saida.truncate(0)
                self.assertEqual(base.main(), 0)
            self.assertNotIn('A RÉGUA', saida.getvalue())

    def test_a_diferenca_aparece_para_mais_para_menos_e_na_chave_que_falta(self):
        antes = {'a': 1, 'l': [1, 2]}
        self.assertEqual(base.diferencas(antes, {'a': 1, 'l': [1, 2]}), [])
        self.assertEqual(base.diferencas(antes, {'a': 0, 'l': [3, 1]}), ['/a: 1 -> 0', '/l/1: 1 -> 3', '/l/2: 2 -> 1'])
        self.assertEqual(base.diferencas(antes, {'a': 2, 'l': [1]}), ['/a: 1 -> 2', '/l/2: 2 -> None'])
        self.assertEqual(base.diferencas(antes, {'l': [1, 2, 3], 'n': 0}), ['/a: 1 -> None', '/l/3: None -> 3', '/n: None -> 0'])


if __name__ == '__main__':
    unittest.main()
