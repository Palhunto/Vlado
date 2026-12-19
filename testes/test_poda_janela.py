"""Leva 2, (h): a poda dos resultados antigos dentro das janelas da busca e da revisão, atrás de poda_por_etapa (só com a
janela), com o padrão igual ao de hoje. Sem rede, sem modelo e sem chave: o provedor é roteirizado e o app-server é o falso
da integração."""
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from comum import escrever_json, ler_json  # noqa: E402
import codex_apuracao  # noqa: E402
from codex_apuracao import Conversas, toco_do_resultado  # noqa: E402
import inferencia_api  # noqa: E402
from inferencia_api import ErroIA, Resposta, ler_inferencia  # noqa: E402
import test_inferencia_api as servidor_api  # noqa: E402
import test_retomada_codex as retomada  # noqa: E402
import test_contexto_janelas as janelas  # noqa: E402  (the module, not its classes: they run in their own file)
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador, entrega, esperar  # noqa: E402
from modo_mesa_fixture import ligar_mesa  # noqa: E402

PODA = {'gatilho': 80000, 'manter': 3}
CONTEXTO = {'janela_por_etapa': True, 'trecho_da_busca': 350}
REF = 'a' * 64
DOC = 'b' * 32


class ConfiguracaoTest(servidor_api.Base):
    def configurar(self, **chaves):
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': 'modelo-sintetico',
                                                        'max_tokens_saida': 2048, **chaves})

    def test_sem_a_chave_o_contexto_e_o_de_hoje(self):
        self.configurar(janela_por_etapa=True)
        self.assertEqual(ler_inferencia(self.root).poda_por_etapa, ())
        self.assertEqual(self.servidor.call('model/list', {})['data'][0]['contexto'], {'janela_por_etapa': True})
        self.configurar(janela_por_etapa=True, poda_por_etapa=None)
        self.assertEqual(ler_inferencia(self.root).poda_por_etapa, ())

    def test_com_a_janela_a_chave_vai_ao_catalogo_de_uma_conversa_nova(self):
        self.configurar(janela_por_etapa=True, poda_por_etapa=PODA)
        self.assertEqual(ler_inferencia(self.root).poda_por_etapa, (80000, 3))
        self.assertEqual(self.servidor.call('model/list', {})['data'][0]['contexto'],
                         {'janela_por_etapa': True, 'poda_por_etapa': PODA})

    def test_sem_a_janela_e_recusada(self):
        for janela in ({}, {'janela_por_etapa': False}):
            with self.subTest(janela=janela):
                self.configurar(poda_por_etapa=PODA, **janela)
                with self.assertRaises(ErroIA) as erro:
                    ler_inferencia(self.root)
                self.assertEqual(str(erro.exception), 'poda_por_etapa exige janela_por_etapa true (a poda só vale dentro '
                                                      'das janelas da busca e da revisão).')

    def test_valor_fora_da_forma_falha_com_o_nome_da_chave(self):
        for valor in (80000, [80000, 3], {}, {'gatilho': 80000}, {'gatilho': 80000, 'manter': 3, 'x': 1},
                      {'gatilho': 9999, 'manter': 3}, {'gatilho': 1_000_001, 'manter': 3}, {'gatilho': '80000', 'manter': 3},
                      {'gatilho': 80000.0, 'manter': 3}, {'gatilho': True, 'manter': 3}, {'gatilho': 80000, 'manter': 0},
                      {'gatilho': 80000, 'manter': 21}, {'gatilho': 80000, 'manter': True}, {'gatilho': 80000, 'manter': 3.0}):
            with self.subTest(valor=valor):
                self.configurar(janela_por_etapa=True, poda_por_etapa=valor)
                with self.assertRaisesRegex(ErroIA, 'poda_por_etapa'):
                    ler_inferencia(self.root)

    def test_os_ajustes_da_mesa_nao_ligam_a_poda(self):
        self.configurar(janela_por_etapa=True)
        (self.root / 'ajustes').mkdir(exist_ok=True)
        escrever_json(self.root / 'ajustes' / 'inferencia.json', {'provedor': 'anthropic', 'poda_por_etapa': PODA})
        self.assertEqual(ler_inferencia(self.root).poda_por_etapa, ())


class PodaTest(servidor_api.Base):
    """The pruning in the API server: what each call receives, and what the disk keeps."""

    def turno_na(self, thread, texto, janela='R001:busca', poda=None):
        params = {'threadId': thread, 'input': [{'type': 'text', 'text': texto}], 'janela': janela}
        if poda is not None:
            params['poda'] = poda
        return self.servidor.call('turn/start', params)

    def pedir(self, *grupos, fim_uso=2000):
        """One call of the provider per group of tool calls (``(id, uso)``: ``uso`` is the call's whole input), then a
        final answer."""
        self.provedor.roteiro = [Resposta('', tuple({'id': i, 'nome': 'consultar_acervo', 'argumentos': {'acao': 'ler'}}
                                                    for i in ids), {'entrada_sem_cache': uso}, 'm') for ids, uso in grupos]
        self.provedor.roteiro.append(Resposta('Fim.', (), {'entrada_sem_cache': fim_uso}, 'm'))

    def responder_ferramentas(self, n, **por_id):
        """Answers ``n`` tool calls: each result is long and comes with its line (``toco``), unless ``por_id`` says
        otherwise."""
        for _ in range(n):
            pedido = self.proxima('item/tool/call')
            chamada = pedido['params']['callId']
            self.servidor.send({'id': pedido['id'], 'result': por_id.get(chamada, {
                'success': True, 'contentItems': [{'type': 'inputText', 'text': f'RESULTADO-{chamada} ' + 'x' * 2000}],
                'toco': f'TOCO-{chamada}'})})

    def textos(self, n):
        return [m.get('texto') for m in self.provedor.chamadas[n]['historico']]

    def gravado(self):
        return json.loads((self.workspace.parent / 'api_historico.json').read_text(encoding='utf-8'))

    def avisos_da_poda(self):
        """What the backend hears of the pruning (EVENTO_DA_PODA), and how many provider calls had been made by then."""
        avisos, callback = [], self.servidor.callback

        def ouvir(mensagem):
            if mensagem.get('method') == inferencia_api.EVENTO_DA_PODA:
                avisos.append((mensagem['params'], len(self.provedor.chamadas)))
            callback(mensagem)
        self.servidor.callback = ouvir
        return avisos

    def test_acima_do_gatilho_os_resultados_antigos_viram_o_toco_de_uma_vez_e_o_prefixo_fica(self):
        self.pedir((['c0'], 1000), (['c1'], 50000), (['c2'], 50000), (['c3'], 2000))
        thread = self.iniciar_thread()
        avisos = self.avisos_da_poda()
        turno = self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 2})['turn']['id']
        self.responder_ferramentas(4)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        inteiro = lambda c: f'RESULTADO-{c} ' + 'x' * 2000  # noqa: E731
        # Above the trigger only from the third call on, and the results of the last two calls stay whole.
        self.assertEqual(self.textos(2), ['P1', '', inteiro('c0'), '', inteiro('c1')])
        self.assertEqual(self.textos(3), ['P1', '', 'TOCO-c0', '', inteiro('c1'), '', inteiro('c2')])
        # (3) of the Tranca: the backend hears of it once, before that call, with the calls whose results left.
        self.assertEqual(avisos, [({'threadId': thread, 'turnId': turno, 'callIds': ['c0']}, 3)])
        # Below the trigger again: nothing else is edited, so the next call's history begins with this one's.
        quarta, terceira = self.provedor.chamadas[4]['historico'], self.provedor.chamadas[3]['historico']
        self.assertEqual(quarta[:len(terceira)], terceira)
        gravado = [m for m in self.gravado()['mensagens'] if m['papel'] == 'ferramenta']
        self.assertEqual([m['texto'][:13] for m in gravado], ['TOCO-c0', 'RESULTADO-c1 ', 'RESULTADO-c2 ', 'RESULTADO-c3 '])
        self.assertEqual([m.get('toco') for m in gravado], [None, 'TOCO-c1', 'TOCO-c2', 'TOCO-c3'])

    def test_a_linha_guardada_tem_no_maximo_LIMITE_TOCO_caracteres(self):
        self.pedir((['c0'], 50000), (['c1'], 50000), (['c2'], 2000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 1})
        longa = 'T' * (inferencia_api.LIMITE_TOCO + 100)
        self.responder_ferramentas(3, c0={'success': True, 'contentItems': [{'type': 'inputText', 'text': 'R ' + 'x' * 2000}],
                                          'toco': longa})
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        self.assertEqual(self.textos(2)[2], longa[:inferencia_api.LIMITE_TOCO])
        gravado = [m for m in self.gravado()['mensagens'] if m['papel'] == 'ferramenta']
        self.assertEqual(gravado[0]['texto'], longa[:inferencia_api.LIMITE_TOCO])

    def test_o_que_o_modelo_ainda_nao_viu_nunca_sai_nem_com_chamadas_em_paralelo(self):
        self.pedir((['c0a', 'c0b', 'c0c'], 50000), (['c1'], 50000), (['c2'], 50000))
        thread = self.iniciar_thread()
        avisos = self.avisos_da_poda()
        turno = self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 1})['turn']['id']
        self.responder_ferramentas(5)
        self.proxima('turn/completed')
        # N2 of the Tranca on b7e67331: the notice names every call whose result left, not only the first one.
        self.assertEqual(avisos, [({'threadId': thread, 'turnId': turno, 'callIds': ['c0a', 'c0b', 'c0c']}, 2),
                                  ({'threadId': thread, 'turnId': turno, 'callIds': ['c1']}, 3)])
        for n, chamada in enumerate(self.provedor.chamadas):
            historico = chamada['historico']
            ultima = max(i for i, m in enumerate(historico) if m['papel'] == 'assistente') if n else 0
            with self.subTest(chamada=n):  # the results of the last call reach the model whole
                self.assertTrue(all(m['texto'].startswith('RESULTADO-') for m in historico[ultima:]
                                    if m['papel'] == 'ferramenta'))
        self.assertEqual([t[:13] for t in self.textos(1)[2:5]], ['RESULTADO-c0a', 'RESULTADO-c0b', 'RESULTADO-c0c'])
        self.assertEqual(self.textos(2)[2:5], ['TOCO-c0a', 'TOCO-c0b', 'TOCO-c0c'])
        self.assertEqual(self.textos(3)[2:5], ['TOCO-c0a', 'TOCO-c0b', 'TOCO-c0c'])
        self.assertEqual(self.textos(3)[6], 'TOCO-c1')

    def test_o_aviso_da_poda_que_falha_para_o_turno_antes_da_chamada(self):
        """N1 of the Tranca on b7e67331 (fail-closed): the backend fails to take the notice, and the call that would go without
        the readings that left never goes; the turn fails with the code the conversation resumes from."""
        self.pedir((['c0'], 1000), (['c1'], 50000), (['c2'], 50000), (['c3'], 2000))
        thread = self.iniciar_thread()
        callback = self.servidor.callback

        def falhar(mensagem):
            if mensagem.get('method') == inferencia_api.EVENTO_DA_PODA:
                raise RuntimeError('falha sintética da Mesa')
            callback(mensagem)
        self.servidor.callback = falhar
        self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 2})
        with self.assertLogs('inferencia_api', 'ERROR') as log:
            self.responder_ferramentas(3)
            fim = self.proxima('turn/completed')['params']['turn']
        self.assertEqual((fim['status'], fim['error']['codexErrorInfo'], fim['error']['message']),
                         ('failed', 'poda', inferencia_api.PODA_SEM_AVISO))
        self.assertEqual(len(self.provedor.chamadas), 3)
        self.assertIn('RuntimeError', log.output[0])
        self.assertNotIn('falha sintética', log.output[0])  # the type, never the text (it may carry a path)

    def entregas(self, *usos):
        """One guardar per provider call, each with a whole draft (``RASCUNHO-n``); ``usos``: each call's whole input. The
        first call also asks for a reading, refused below like any other."""
        def guardar(n):
            return {'id': f'g{n}', 'nome': 'consultar_acervo',
                    'argumentos': {'acao': 'guardar', 'etapa': 'revisao', 'texto': f'RASCUNHO-{n} ' + 'r' * 3000}}
        self.provedor.roteiro = [Resposta('', (guardar(n),) + ((({'id': 'l0', 'nome': 'consultar_acervo', 'argumentos': {
            'acao': 'ler', 'referencia': 'f' * 64}}),) if n == 0 else ()), {'entrada_sem_cache': uso}, 'm')
                                 for n, uso in enumerate(usos)]
        self.provedor.roteiro.append(Resposta('Fim.', (), {'entrada_sem_cache': 2000}, 'm'))

    def argumentos(self, n):
        """The arguments of each call in the history the provider's call ``n`` carried, by the call's id."""
        return {c['id']: c['argumentos'] for m in self.provedor.chamadas[n]['historico'] for c in m.get('chamadas') or ()}

    def test_no_disparo_as_entregas_recusadas_antigas_viram_linha_e_a_mais_recente_fica(self):
        """G1 (the Maestro's decision on the leva 2's paid test): the refused guardar before the most recent one carry, from
        the firing on, only their line; the refusal's result stays; the accepted guardar and the refused reading stay whole."""
        self.entregas(1000, 1000, 50000, 50000)
        thread = self.iniciar_thread()
        recusa = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'Recusada: motivo sintético.'}]}
        self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 10000, 'manter': 3})
        with self.assertLogs('inferencia_api', 'INFO') as log:
            self.responder_ferramentas(5, g0=recusa, l0=recusa, g1=recusa, g2=recusa, g3={
                'success': True, 'contentItems': [{'type': 'inputText', 'text': 'Guardada.'}]})
            self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        retirada = {'acao': 'guardar', 'etapa': 'revisao', 'retirado': inferencia_api.ENTREGA_RETIRADA}
        inteira = lambda n: {'acao': 'guardar', 'etapa': 'revisao', 'texto': f'RASCUNHO-{n} ' + 'r' * 3000}  # noqa: E731
        ler = {'acao': 'ler', 'referencia': 'f' * 64}
        self.assertEqual(self.argumentos(2), {'g0': inteira(0), 'l0': ler, 'g1': inteira(1)})  # below the trigger
        self.assertEqual(self.argumentos(3), {'g0': retirada, 'l0': ler, 'g1': retirada, 'g2': inteira(2)})
        self.assertEqual(self.argumentos(4), {'g0': retirada, 'l0': ler, 'g1': retirada, 'g2': inteira(2), 'g3': inteira(3)})
        self.assertEqual(self.textos(4).count('Recusada: motivo sintético.'), 4)
        self.assertEqual({c['id']: c['argumentos'] for m in self.gravado()['mensagens'] for c in m.get('chamadas') or ()},
                         self.argumentos(4))
        self.assertEqual(sum('2 entrega(s) recusada(s) antiga(s)' in linha for linha in log.output), 1)

    def test_sem_passar_do_gatilho_as_entregas_recusadas_ficam_inteiras(self):
        self.entregas(1000, 1000, 50000, 50000)
        thread = self.iniciar_thread()
        recusa = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'Recusada: motivo sintético.'}]}
        self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 1000000, 'manter': 3})
        self.responder_ferramentas(5, g0=recusa, l0=recusa, g1=recusa, g2=recusa, g3=recusa)
        self.proxima('turn/completed')
        self.assertEqual([a.get('texto', '')[:11] for a in self.argumentos(4).values()],
                         ['RASCUNHO-0 ', '', 'RASCUNHO-1 ', 'RASCUNHO-2 ', 'RASCUNHO-3 '])

    def test_imagem_erro_e_resultado_sem_toco_ficam_como_hoje(self):
        imagem = {'success': True, 'toco': 'TOCO-c0', 'contentItems': [
            {'type': 'inputText', 'text': 'IMAGEM'}, {'type': 'inputImage', 'imageUrl': 'data:image/png;base64,QUJD'}]}
        erro = {'success': False, 'toco': 'TOCO-c1', 'contentItems': [{'type': 'inputText', 'text': 'ERRO'}]}
        sem_toco = {'success': True, 'contentItems': [{'type': 'inputText', 'text': 'SEM-TOCO'}]}
        self.pedir((['c0', 'c1', 'c2', 'c3'], 50000), (['c4'], 50000), (['c5'], 50000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 1})
        self.responder_ferramentas(6, c0=imagem, c1=erro, c2=sem_toco)
        self.proxima('turn/completed')
        historico = self.provedor.chamadas[3]['historico']
        self.assertEqual([m['texto'] for m in historico[2:6]], ['IMAGEM', 'ERRO', 'SEM-TOCO', 'TOCO-c3'])
        self.assertEqual(len(historico[2]['imagens']), 1)  # the image is still the image pruning's, as today
        self.assertEqual(historico[7]['texto'], 'TOCO-c4')
        self.assertNotIn('toco', historico[2])
        self.assertNotIn('toco', historico[3])

    def test_sem_a_poda_no_turno_nada_sai_e_o_disco_e_o_de_hoje(self):
        self.pedir((['c0'], 50000), (['c1'], 50000), (['c2'], 50000), (['c3'], 50000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1')
        self.responder_ferramentas(4)
        self.proxima('turn/completed')
        for n, chamada in enumerate(self.provedor.chamadas):
            with self.subTest(chamada=n):
                self.assertTrue(all(m['texto'].startswith('RESULTADO-') for m in chamada['historico']
                                    if m['papel'] == 'ferramenta'))
        self.assertFalse([m for m in self.gravado()['mensagens'] if 'toco' in m])

    def test_poda_sem_janela_ou_fora_da_forma_e_recusada_antes_de_qualquer_chamada(self):
        thread = self.iniciar_thread()
        for janela, poda in ((None, {'gatilho': 10000, 'manter': 2}), ('R001:busca', {'gatilho': 10000}),
                             ('R001:busca', {'gatilho': 10000, 'manter': 0}), ('R001:busca', [10000, 2]),
                             ('R001:busca', {})):
            with self.subTest(janela=janela, poda=poda), self.assertRaisesRegex(ErroIA, 'Poda'):
                params = {'threadId': thread, 'input': [{'type': 'text', 'text': 'P'}], 'poda': poda}
                if janela:
                    params['janela'] = janela
                self.servidor.call('turn/start', params)
        self.assertEqual(self.provedor.chamadas, [])


class TocoTest(unittest.TestCase):
    def test_a_linha_de_cada_resultado(self):
        self.assertEqual(toco_do_resultado('buscar', {'acao': 'buscar', 'consulta': 'x'}, {}), codex_apuracao.TOCO_DA_BUSCA)
        ler = toco_do_resultado('ler', {'acao': 'ler', 'referencia': REF}, {})
        self.assertEqual(ler, codex_apuracao.TOCO_DA_LEITURA.format(
            referencia=REF, reabrir=json.dumps({'acao': 'ler', 'referencia': REF})))
        texto = toco_do_resultado('texto', {'acao': 'texto', 'documento': DOC},
                                  {'referencia': REF, 'documento_id': DOC, 'localizador': 'linhas 3-12'})
        self.assertEqual(reaberta(texto), {'acao': 'texto', 'documento': DOC, 'inicio': 3, 'limite': 10})
        # R1 of the Lince on ler-referencias: the text's line says it is not cited, with the evidence's sentence, and
        # brings no reference (ler refuses it)
        self.assertEqual(texto, codex_apuracao.TOCO_DO_TEXTO.format(reabrir=json.dumps(reaberta(texto))))
        self.assertTrue(texto.endswith(codex_apuracao.TEXTO_DIRETO_SEM_INDICE + ']'))
        self.assertNotIn(REF, texto)
        self.assertNotIn('citá-la', texto)
        longo = toco_do_resultado('texto', {}, {'referencia': REF, 'documento_id': DOC, 'localizador': 'linhas 1-200'})
        self.assertEqual(reaberta(longo), {'acao': 'texto', 'documento': DOC, 'inicio': 1})  # past the schema: as before
        self.assertNotIn('\n', ler + texto + codex_apuracao.TOCO_DA_BUSCA)
        quebrado = toco_do_resultado('texto', {}, {'referencia': REF, 'documento_id': 'D\n1\u2028', 'localizador': 'linhas 1-5'})
        self.assertEqual(len(quebrado.splitlines()), 1)  # an id with line breaks still makes one line
        self.assertEqual(reaberta(quebrado)['documento'], 'D\n1\u2028')

    def test_sem_como_reabrir_a_mesma_leitura_o_resultado_fica_inteiro(self):
        for acao, argumentos, resultado in (
                ('ler', {'referencia': 'a' * 63}, {}), ('ler', {'referencia': None}, {}),
                ('texto', {}, {'referencia': REF, 'documento_id': DOC}),
                ('texto', {}, {'referencia': REF, 'documento_id': '', 'localizador': 'linhas 1-5'}),
                ('texto', {}, {'referencia': REF, 'documento_id': None, 'localizador': 'linhas 1-5'}),
                ('texto', {}, {'referencia': 'x', 'documento_id': DOC, 'localizador': 'linhas 1-5'}),
                ('imagem', {}, {'referencia': REF, 'documento_id': DOC, 'localizador': 'página física PDF 1'}),
                ('guardar', {}, {}), ('cobertura', {}, {})):
            with self.subTest(acao=acao, resultado=resultado):
                self.assertIsNone(toco_do_resultado(acao, argumentos, resultado))


def reaberta(toco):
    """The arguments a line gives to reopen its reading (the text's line goes on after them)."""
    marca = 'reabra com '
    return json.JSONDecoder().raw_decode(toco, toco.index(marca) + len(marca))[0]


def lida_no_resultado(resposta):
    """The reference a reading by texto read, from its result: its line no longer brings it (R1 of the Lince)."""
    return re.search(r'"referencia": "([a-f0-9]{64})"', resposta['contentItems'][0]['text'])[1]


class ConversaTest(retomada.Base):
    """The conversation freezes the pruning with the window; the busca and the review ask for it, and their answers carry
    the line that reopens each reading."""

    def gerente(self, contexto):
        ligar_mesa(self.root)
        encerrar_gerenciador(self.manager)
        self.manager = Conversas(self.root, janelas.catalogo(contexto))
        self.addCleanup(encerrar_gerenciador, self.manager)
        return self.manager

    def etapa(self, manager, identifier, stage, entregar=True, encerrar=True):
        da_rodada = lambda *a, **k: entrega(*a, instrucoes=manager.contexts[identifier]['pipeline'].instrucoes, **k)  # noqa: E731
        with mock.patch.object(retomada, 'entrega', da_rodada):
            return super().etapa(manager, identifier, stage, entregar, encerrar)

    def chamar(self, n, **argumentos):
        """A tool call through the transport, as the provider makes it: the answer the model's history gets."""
        self.manager.rpc.emit('item/tool/call', {'tool': 'consultar_acervo', 'arguments': argumentos, 'callId': f'c{n}',
                                                 'turnId': 'turn-fixture'}, request=9000 + n)
        return self.manager.rpc.answer(9000 + n)['result']

    def podas_da_pergunta(self, contexto):
        """The pruning each turn of a whole question asked for, and the context its record kept."""
        self.gerente(contexto)
        identifier = self.fx.start()
        self.completar_de(self.manager, identifier, 'inventario')
        registro = ler_json(self.manager.contexts[identifier]['run'] / 'saidas/codex_execucao.json')
        return [p.get('poda') for m, p in self.manager.rpc.calls if m == 'turn/start'], registro['contexto']

    def test_so_a_busca_e_a_revisao_pedem_a_poda_e_o_registro_guarda_a_escolha(self):
        contexto = {**CONTEXTO, 'poda_por_etapa': PODA}
        self.assertEqual(self.podas_da_pergunta(contexto), ([None, None, PODA, None, PODA, None], contexto))

    def test_sem_a_poda_na_conversa_nenhum_turno_a_pede(self):
        self.assertEqual(self.podas_da_pergunta(CONTEXTO), ([None] * 6, CONTEXTO))

    def test_as_respostas_da_busca_levam_a_linha_e_ela_reabre_a_mesma_leitura(self):
        self.gerente({**CONTEXTO, 'poda_por_etapa': PODA})
        identifier = self.fx.start()
        for stage in ('inventario', 'plano'):
            self.etapa(self.manager, identifier, stage)
        self.etapa(self.manager, identifier, 'busca', entregar=False)
        ctx = self.manager.contexts[identifier]
        tool = lambda **args: self.manager.ferramenta(identifier, args)[0]  # noqa: E731
        self.assertEqual(self.chamar(1, acao='buscar', consulta='Alfabeto')['toco'], codex_apuracao.TOCO_DA_BUSCA)
        referencia = tool(acao='buscar', consulta='Alfabeto')['resultados'][0]['referencia']
        ler = self.chamar(2, acao='ler', referencia=referencia)['toco']
        self.assertEqual(reaberta(ler), {'acao': 'ler', 'referencia': referencia})
        self.assertEqual(tool(**reaberta(ler))['passagem']['referencia'], referencia)
        documento = codex_apuracao.documentos_e_capturas(ctx['manifest'])[0]['id']
        for n, argumentos in enumerate(({'documento': documento}, {'documento': documento, 'inicio': 2, 'limite': 3}), 3):
            with self.subTest(argumentos=argumentos):
                toco = self.chamar(n, acao='texto', **argumentos)['toco']
                lida = tool(acao='texto', **argumentos)['referencia']
                self.assertNotIn(lida, toco)  # R1 of the Lince: the text's line brings no reference to cite or call ler with
                self.assertTrue(toco.endswith(codex_apuracao.TEXTO_DIRETO_SEM_INDICE + ']'))
                self.assertEqual(tool(**reaberta(toco))['referencia'], lida)
        self.assertNotIn('toco', self.chamar(5, acao='ler', referencia='f' * 64))  # a refused call: nothing to keep
        self.assertNotIn('toco', self.chamar(6, acao='cobertura'))
        self.etapa(self.manager, identifier, 'busca')
        self.etapa(self.manager, identifier, 'geracao_inicial', entregar=False)  # the generation's window is not pruned
        self.assertNotIn('toco', self.chamar(7, acao='buscar', consulta='Alfabeto'))

    def ate_a_revisao(self):
        """A question with the pruning, up to the review's first turn: its id, the reference the review must reopen and
        the review's delivery."""
        self.gerente({**CONTEXTO, 'poda_por_etapa': PODA})
        identifier = self.fx.start()
        for stage in ('inventario', 'plano', 'busca', 'geracao_inicial'):
            self.etapa(self.manager, identifier, stage)
        self.etapa(self.manager, identifier, 'revisao', entregar=False)
        instrucoes = self.manager.contexts[identifier]['pipeline'].instrucoes
        return identifier, self.refs['hit']['referencia'], entrega('revisao', lambda args: None, self.refs, instrucoes=instrucoes)

    def podar(self, *chamadas):
        """The API server took these calls' results out of the review's window, before the provider's next call."""
        self.manager.rpc.emit(inferencia_api.EVENTO_DA_PODA, {'turnId': 'turn-fixture', 'callIds': list(chamadas)})

    def guardar(self, n, texto):
        return self.chamar(n, acao='guardar', etapa='revisao', texto=texto)

    def texto_na_revisao(self, identifier):
        """The arguments of a reading by texto of the corpus's document: in the review, not linked to any finding."""
        documento = codex_apuracao.documentos_e_capturas(self.manager.contexts[identifier]['manifest'])[0]['id']
        return {'acao': 'texto', 'documento': documento, 'inicio': 2, 'limite': 3}

    def test_na_revisao_a_leitura_da_fonte_vinculada_nao_e_podada_e_o_laco_nao_volta(self):
        """The loop of the leva 2's paid test (the Maestro's decision, 19/12/2026): with the prompt always past the trigger,
        the review's reading of its linked source was pruned, stopped counting as reopened ((3) of the Tranca), and the
        guardar was refused, again and again. In the review that reading comes without the line, so the server never prunes
        it: even a notice naming its call leaves it counted, and the guardar is accepted. A search's result keeps its line."""
        identifier, referencia, texto = self.ate_a_revisao()
        pipeline = self.manager.contexts[identifier]['pipeline']
        self.assertNotIn('toco', self.chamar(1, acao='ler', referencia=referencia))
        self.assertNotIn('c1', pipeline.leituras_podaveis)
        self.assertEqual(self.chamar(2, acao='buscar', consulta='Alfabeto')['toco'], codex_apuracao.TOCO_DA_BUSCA)
        self.podar('c1', 'c2')
        self.assertIn(referencia, pipeline.reads)
        self.assertIs(self.guardar(3, texto).get('fecho'), True)
        self.assertIn('revisao', pipeline.accepted)

    def test_a_linha_do_texto_podado_diz_que_ele_so_serve_para_ver_e_segui_la_nao_leva_a_entrega_recusada(self):
        """R1 of the Lince on ler-referencias (the Maestro's decision, 19/12/2026): the line of a pruned text reading said,
        as a passage's, «antes de citá-la, reabra com {texto}», and the text reopened that way, cited, had the delivery
        refused. The line says now that the reading serves to see, with the evidence's sentence and no reference to call ler
        with. Followed: its call reopens the text; what is cited is the passage the search finds and ler reads; the delivery
        is accepted. The text reopened, cited, is refused with the very sentence the line gave."""
        identifier, referencia, texto = self.ate_a_revisao()
        toco = self.chamar(1, **self.texto_na_revisao(identifier))['toco']
        self.assertTrue(toco.endswith(codex_apuracao.TEXTO_DIRETO_SEM_INDICE + ']'))
        self.assertIsNone(re.search('[a-f0-9]{64}', toco))
        reaberto = self.chamar(2, **reaberta(toco))  # the call the line gives
        self.assertTrue(reaberto['success'])
        trecho = self.refs['hit']['trecho'].splitlines()[0]

        def com_evidencia_nova(referencia_citada):
            dado = json.loads(texto)
            dado['revisoes'][0]['evidencias_adicionais'] = [{
                'referencia': referencia_citada, 'trecho': trecho, 'papel': 'suporte',
                'justificativa': 'A declaração é literal.', 'atribuicao': 'Fonte sintética',
                'contexto': 'Fixture técnica de integração.', 'limitacoes': 'Não é documento real.'}]
            return json.dumps(dado, ensure_ascii=False)
        self.chamar(3, acao='ler', referencia=referencia)  # the linked source, reopened in the review
        recusa = self.guardar(4, com_evidencia_nova(lida_no_resultado(reaberto)))
        self.assertFalse(recusa['success'])
        self.assertIn(codex_apuracao.TEXTO_DIRETO_SEM_INDICE, recusa['contentItems'][0]['text'])
        busca = self.chamar(5, acao='buscar', consulta='Alfabeto')  # what the sentence says: search and read the passage
        self.assertIn(referencia, busca['contentItems'][0]['text'])
        self.chamar(6, acao='ler', referencia=referencia)
        self.assertIs(self.guardar(7, com_evidencia_nova(referencia)).get('fecho'), True)

    def test_na_revisao_a_leitura_podada_que_nao_e_fonte_vinculada_deixa_de_contar(self):
        """(3) of the Tranca on bfe01d82, for the readings the review may still lose (a new evidence's; here one by texto):
        pruned, it stops counting as reopened; read again, it counts; one reading still whole is enough."""
        identifier, _, _ = self.ate_a_revisao()
        pipeline, argumentos = self.manager.contexts[identifier]['pipeline'], self.texto_na_revisao(identifier)
        lida = lida_no_resultado(self.chamar(1, **argumentos))
        self.podar('c1')
        self.assertNotIn(lida, pipeline.reads)
        for n in (3, 4):  # read twice: the pruning of the first leaves the second whole
            self.chamar(n, **argumentos)
        self.podar('c3', 'c-de-outra-etapa')
        self.assertIn(lida, pipeline.reads)

    def test_depois_do_reinicio_a_leitura_podada_tambem_deixa_de_contar(self):
        identifier, _, _ = self.ate_a_revisao()
        argumentos = self.texto_na_revisao(identifier)
        self.chamar(1, **argumentos)
        self.travar_como_queda(self.manager, identifier)
        self.manager = Conversas(self.root, janelas.catalogo({**CONTEXTO, 'poda_por_etapa': PODA}))
        self.addCleanup(encerrar_gerenciador, self.manager)
        self.assertEqual(self.manager.retomar(identifier)['retomada_da_etapa'], 'revisao')
        self.etapa(self.manager, identifier, 'revisao', entregar=False)
        pipeline = self.manager.contexts[identifier]['pipeline']
        lida = lida_no_resultado(self.chamar(11, **argumentos))
        self.podar('c11', 'c1')  # c1: a call of before the restart, which this process never saw
        self.assertNotIn(lida, pipeline.reads)
        self.chamar(13, **argumentos)
        self.podar('c1')
        self.assertIn(lida, pipeline.reads)

    def test_na_segunda_tentativa_a_leitura_podada_da_primeira_tambem_sai(self):
        """The second attempt keeps what the first read; the pruning of that reading, still in the window, takes it out."""
        identifier, _, _ = self.ate_a_revisao()
        ctx = self.manager.contexts[identifier]
        argumentos = self.texto_na_revisao(identifier)
        lida = lida_no_resultado(self.chamar(1, **argumentos))
        self.manager.rpc.emit('turn/completed', {'turn': {'id': ctx['meta']['turn_id'], 'status': 'completed'}})
        esperar(lambda: ctx['meta'].get('tentativa_etapa') == 2 and ctx['meta'].get('turn_id'))
        self.assertIn(lida, ctx['pipeline'].reads)
        self.podar('c1')
        self.assertNotIn(lida, ctx['pipeline'].reads)
        self.chamar(3, **argumentos)
        self.assertIn(lida, ctx['pipeline'].reads)

    def test_a_leitura_por_texto_tambem_e_anotada_e_sai_da_conta(self):
        """N2 of the Tranca on b7e67331: a reading by texto counts as reopened until the pruning takes it out, as one by ler."""
        identifier, _, _ = self.ate_a_revisao()
        ctx = self.manager.contexts[identifier]
        documento = codex_apuracao.documentos_e_capturas(ctx['manifest'])[0]['id']
        resposta = self.chamar(1, acao='texto', documento=documento, inicio=2, limite=3)
        self.assertIn('toco', resposta)
        lida = lida_no_resultado(resposta)
        self.assertIn(lida, ctx['pipeline'].reads)
        self.podar('c1')
        self.assertNotIn(lida, ctx['pipeline'].reads)

    def test_a_falha_ao_tratar_o_aviso_chega_ao_servidor_e_a_conversa_fica_retomavel(self):
        """N1 of the Tranca on b7e67331: the backend does not swallow its failure with the notice (the API server then stops
        the turn, PodaTest), and the turn stopped that way ends the conversation as an error it resumes from, with its
        sentence."""
        identifier, referencia, _ = self.ate_a_revisao()
        ctx = self.manager.contexts[identifier]
        self.chamar(1, acao='ler', referencia=referencia)
        with mock.patch.object(type(ctx['pipeline']), 'podadas', side_effect=RuntimeError('falha sintética')):
            with self.assertRaises(RuntimeError):
                self.podar('c1')
        self.manager.rpc.emit('turn/completed', {'turn': {'id': ctx['meta']['turn_id'], 'status': 'failed', 'error': {
            'message': inferencia_api.PODA_SEM_AVISO, 'codexErrorInfo': 'poda'}}})
        aguardar_fim(self.manager, identifier)
        conversa = self.estado(self.manager, identifier)
        self.assertEqual((conversa['situacao']['codigo'], conversa['situacao']['causa']), ('erro', 'poda'))
        self.assertTrue(conversa['situacao']['mensagem'].startswith(codex_apuracao.CAUSAS_ERRO['poda'][2]))
        self.assertTrue(conversa['retomavel'])

    def test_sem_a_poda_na_conversa_a_resposta_e_a_de_hoje(self):
        self.gerente(CONTEXTO)
        identifier = self.fx.start()
        for stage in ('inventario', 'plano'):
            self.etapa(self.manager, identifier, stage)
        self.etapa(self.manager, identifier, 'busca', entregar=False)
        self.assertNotIn('toco', self.chamar(1, acao='buscar', consulta='Alfabeto'))


if __name__ == '__main__':
    unittest.main()
