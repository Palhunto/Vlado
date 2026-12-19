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
from modelo_pasta import copiar  # noqa: E402
import test_codex_integracao as fixture  # noqa: E402
import test_imagem_revisao as imagens  # noqa: E402
import test_ler_referencias as referencias  # noqa: E402  (the module: its tests run in their own file)
from travas_conversa import tirar_delimitadores  # noqa: E402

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

    def turno_na(self, thread, texto, janela='R001:busca', poda=None, teto=None):
        params = {'threadId': thread, 'input': [{'type': 'text', 'text': texto}], 'janela': janela}
        if poda is not None:
            params['poda'] = poda
        if teto is not None:
            params['teto_da_poda'] = teto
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

    @staticmethod
    def grande(chamada):
        return f'RESULTADO-{chamada} ' + 'x' * 20000

    def resultados_grandes(self, *chamadas, **outros):
        return {**{c: {'success': True, 'contentItems': [{'type': 'inputText', 'text': self.grande(c)}], 'toco': f'TOCO-{c}'}
                   for c in chamadas}, **outros}

    def test_com_o_teto_no_turno_acima_dele_saem_de_uma_vez_todos_os_resultados_ja_vistos(self):
        """The ceiling (TETO_DA_PODA, the Maestro's decision of 19/12/2026 on the leva 3's paid test): a burst of results
        in one answer (b0, b1, b2) took three calls into the provider's higher price, because the last ``manter`` calls
        never left. In the turn that asks for it (the search's), above the ceiling every result the model has already seen
        leaves at once: taking them «until it fits» cut the burst in half, and the half that stayed was written to the cache
        again (B1 of the Agulha on 6d7840be). Below it, or in a turn without it (the review's: B2), the protected calls stay
        whole as before."""
        for teto, prompt, podados in ((True, 100000, ['b0', 'b1', 'b2']), (True, 60000, []), (False, 100000, []),
                                      (None, 100000, [])):
            with self.subTest(teto=teto, prompt=prompt):
                inicio = len(self.provedor.chamadas)
                self.pedir((['b0', 'b1', 'b2'], 1000), (['c1'], prompt))
                thread = self.iniciar_thread()
                avisos = self.avisos_da_poda()
                turno = self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 3}, teto=teto)['turn']['id']
                self.responder_ferramentas(4, **self.resultados_grandes('b0', 'b1', 'b2', 'c1'))
                self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
                lidos = [f'TOCO-{c}' if c in podados else self.grande(c) for c in ('b0', 'b1', 'b2')]
                self.assertEqual(self.textos(inicio + 2), ['P1', '', *lidos, '', self.grande('c1')])
                self.assertEqual(avisos, [({'threadId': thread, 'turnId': turno, 'callIds': podados}, inicio + 2)]
                                 if podados else [])

    def test_o_teto_de_um_turno_nao_passa_ao_seguinte_na_mesma_conversa(self):
        """The search and the review run in one conversation: the search's turn that asked for the ceiling leaves no ceiling
        to the review's turn after it, which asks for none (B2 of the Agulha on 6d7840be)."""
        self.pedir()
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 3}, teto=True)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        inicio = len(self.provedor.chamadas)
        self.pedir((['b0', 'b1', 'b2'], 1000), (['c1'], 100000))
        self.turno_na(thread, 'P2', janela='R001:revisao', poda={'gatilho': 10000, 'manter': 3})
        self.responder_ferramentas(4, **self.resultados_grandes('b0', 'b1', 'b2', 'c1'))
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        self.assertEqual(self.textos(inicio + 2), ['P2', '', *[self.grande(c) for c in ('b0', 'b1', 'b2')], '',
                                                   self.grande('c1')])

    def test_o_teto_nao_tira_a_leitura_que_a_recusa_do_turno_guarda(self):
        """In a turn that asks for the ceiling (the backend asks only in the search's), it keeps what the loop's rule keeps
        (poda-revisao): the most recent whole reading of a source the turn's refusal names stays, and the others the model
        has seen leave."""
        self.pedir((['b0', 'b1', 'b2', 'g0'], 1000), (['c1'], 100000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 10000, 'manter': 3}, teto=True)
        resultados = self.resultados_grandes('b0', 'b1', 'b2', 'c1', g0={
            'success': False, 'contentItems': [{'type': 'inputText', 'text': 'RECUSA-g0'}], 'manter_fontes': ['a' * 64]})
        resultados['b0'] = {**resultados['b0'], 'fonte': 'a' * 64}
        self.responder_ferramentas(5, **resultados)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        self.assertEqual(self.textos(2), ['P1', '', self.grande('b0'), 'TOCO-b1', 'TOCO-b2', 'RECUSA-g0', '', self.grande('c1')])

    def test_o_teto_nao_tira_imagem_erro_nem_resultado_sem_toco(self):
        """What the usual pruning keeps, the ceiling keeps too: a result with an image, an error and a result without its
        line stay, and the ceiling stops at the last call's results even with the prompt still above it."""
        imagem = {'success': True, 'toco': 'TOCO-i0', 'contentItems': [
            {'type': 'inputText', 'text': 'IMAGEM'}, {'type': 'inputImage', 'imageUrl': 'data:image/png;base64,QUJD'}]}
        erro = {'success': False, 'toco': 'TOCO-e0', 'contentItems': [{'type': 'inputText', 'text': 'ERRO'}]}
        sem_toco = {'success': True, 'contentItems': [{'type': 'inputText', 'text': 'SEM-TOCO'}]}
        self.pedir((['b0', 'i0', 'e0', 's0'], 1000), (['c1'], 200000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 3}, teto=True)
        self.responder_ferramentas(5, **self.resultados_grandes('b0', 'c1', i0=imagem, e0=erro, s0=sem_toco))
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        historico = self.provedor.chamadas[2]['historico']
        self.assertEqual([m['texto'] for m in historico], ['P1', '', 'TOCO-b0', 'IMAGEM', 'ERRO', 'SEM-TOCO', '',
                                                          self.grande('c1')])
        self.assertEqual(len(historico[3]['imagens']), 1)

    def test_com_o_gatilho_acima_do_teto_o_teto_e_o_gatilho(self):
        """A trigger configured above TETO_DA_PODA is the ceiling: when the usual pruning brings the prompt about to go
        under it (but above 90 mil), the seen results of the protected calls stay; with the trigger below, they leave."""
        for gatilho, b1 in ((200000, self.grande('b1')), (10000, 'TOCO-b1')):
            with self.subTest(gatilho=gatilho):
                inicio = len(self.provedor.chamadas)
                self.pedir((['b0'], 1000), (['b1'], 1000), (['c1'], 150000))
                thread = self.iniciar_thread()
                self.turno_na(thread, 'P1', poda={'gatilho': gatilho, 'manter': 2}, teto=True)
                self.responder_ferramentas(3, **self.resultados_grandes('b0', 'b1', 'c1'))
                self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
                self.assertEqual(self.textos(inicio + 3), ['P1', '', 'TOCO-b0', '', b1, '', self.grande('c1')])

    def test_o_teto_nunca_tira_o_que_o_modelo_ainda_nao_viu(self):
        """The last call's results reach the model whole even when, without them, the prompt still passes the ceiling."""
        chamadas = ['c1', 'c2', 'c3', 'c4', 'c5']
        self.pedir((['b0'], 1000), (chamadas, 100000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', poda={'gatilho': 10000, 'manter': 3}, teto=True)
        self.responder_ferramentas(6, **self.resultados_grandes('b0', *chamadas))
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        self.assertEqual(self.textos(2), ['P1', '', 'TOCO-b0', '', *[self.grande(c) for c in chamadas]])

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

    def iniciar_com_o_esquema(self):
        """A thread with the backend's own tool (codex_apuracao.TOOLS), whose schema lists the stages."""
        return self.servidor.call('thread/start', {'cwd': str(self.workspace), 'model': 'modelo-sintetico',
                                                   'developerInstructions': 'Instrução sintética.',
                                                   'dynamicTools': codex_apuracao.TOOLS})['thread']['id']

    def argumentos(self, n):
        """The arguments of each call in the history the provider's call ``n`` carried, by the call's id."""
        return {c['id']: c['argumentos'] for m in self.provedor.chamadas[n]['historico'] for c in m.get('chamadas') or ()}

    def test_no_disparo_as_entregas_recusadas_antigas_viram_linha_e_a_mais_recente_fica(self):
        """G1 (the Maestro's decision on the leva 2's paid test): the refused guardar before the most recent one carry, from
        the firing on, only their line; the refusal's result stays; the accepted guardar and the refused reading stay whole."""
        self.entregas(1000, 1000, 50000, 50000)
        thread = self.iniciar_com_o_esquema()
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

    def test_a_linha_da_entrega_so_leva_a_etapa_que_o_esquema_permite(self):
        """R1 of the Agulha on d8b958f0: the stage the model wrote goes to G1's line only as one of the values the tool's
        schema allows for it; another text, a value of another type, or a tool whose schema lists none leave it out."""
        recusa = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'Recusada: motivo sintético.'}]}
        for iniciar, no_esquema in ((self.iniciar_com_o_esquema, True), (self.iniciar_thread, False)):
            with self.subTest(no_esquema=no_esquema):
                self.provedor.roteiro = [Resposta('', ({'id': f'g{n}', 'nome': 'consultar_acervo', 'argumentos': {
                    'acao': 'guardar', 'etapa': etapa, 'texto': 'r' * 3000}},), {'entrada_sem_cache': uso}, 'm')
                    for n, (etapa, uso) in enumerate((('revisao', 1000), ('etapa escrita pelo modelo', 50000), (7, 50000),
                                                      ('revisao', 50000)))]
                self.provedor.roteiro.append(Resposta('Fim.', (), {'entrada_sem_cache': 2000}, 'm'))
                antes = len(self.provedor.chamadas)
                thread = iniciar()
                self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 10000, 'manter': 3})
                self.responder_ferramentas(4, g0=recusa, g1=recusa, g2=recusa, g3=recusa)
                self.proxima('turn/completed')
                linha = {'acao': 'guardar', 'retirado': inferencia_api.ENTREGA_RETIRADA}
                argumentos = self.argumentos(antes + 4)
                self.assertEqual(argumentos['g0'], {**linha, 'etapa': 'revisao'} if no_esquema else linha)
                self.assertEqual((argumentos['g1'], argumentos['g2']), (linha, linha))
                self.assertEqual(argumentos['g3']['texto'], 'r' * 3000)  # the most recent stays whole

    def test_sem_passar_do_gatilho_as_entregas_recusadas_ficam_inteiras(self):
        self.entregas(1000, 1000, 50000, 50000)
        thread = self.iniciar_thread()
        recusa = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'Recusada: motivo sintético.'}]}
        self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 1000000, 'manter': 3})
        self.responder_ferramentas(5, g0=recusa, l0=recusa, g1=recusa, g2=recusa, g3=recusa)
        self.proxima('turn/completed')
        self.assertEqual([a.get('texto', '')[:11] for a in self.argumentos(4).values()],
                         ['RASCUNHO-0 ', '', 'RASCUNHO-1 ', 'RASCUNHO-2 ', 'RASCUNHO-3 '])

    def test_com_o_pedido_de_manter_as_fontes_a_leitura_mais_recente_de_cada_fonte_fica_inteira(self):
        """The loop of the leva 2's paid test (the Maestro's decision, 19/12/2026, codex_apuracao._pede_as_fontes): until a
        result asks to keep sources, a reading of a source leaves like any other, even the only one; from the refusal that
        names them on, the most recent whole reading of each source named stays, and an older one of a source read again
        leaves, as do a reading of a source not named (y) and a result of no source (z)."""
        self.pedir((['a0', 'c0'], 1000), (['a1', 'b1'], 50000), (['g2'], 50000), (['a3', 'y3'], 50000), (['z4'], 50000))
        thread = self.iniciar_thread()
        avisos = self.avisos_da_poda()
        turno = self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 10000, 'manter': 1})['turn']['id']
        inteiro = lambda c: f'RESULTADO-{c} ' + 'x' * 2000  # noqa: E731
        resultados = {c: {'success': True, 'contentItems': [{'type': 'inputText', 'text': inteiro(c)}], 'toco': f'TOCO-{c}',
                          'fonte': fonte * 64} for c, fonte in (('a0', 'a'), ('c0', 'c'), ('a1', 'a'), ('b1', 'b'), ('a3', 'a'),
                                                                 ('y3', 'y'))}
        resultados['g2'] = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'RECUSA-g2'}],
                            'manter_fontes': ['a' * 64, 'b' * 64, 'c' * 64]}
        self.responder_ferramentas(8, **resultados)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        # History: P1, (a0, c0), (a1, b1), (g2), (a3, y3), (z4); each answer an empty text before its results.
        self.assertEqual(self.textos(2)[2:7], ['TOCO-a0', 'TOCO-c0', '', inteiro('a1'), inteiro('b1')])
        self.assertEqual(self.textos(3)[5:9], [inteiro('a1'), inteiro('b1'), '', 'RECUSA-g2'])
        self.assertEqual(self.textos(4)[5:12], ['TOCO-a1', inteiro('b1'), '', 'RECUSA-g2', '', inteiro('a3'), inteiro('y3')])
        self.assertEqual(self.textos(5)[5:12], ['TOCO-a1', inteiro('b1'), '', 'RECUSA-g2', '', inteiro('a3'), 'TOCO-y3'])
        self.assertEqual(avisos, [({'threadId': thread, 'turnId': turno, 'callIds': ['a0', 'c0']}, 2),
                                  ({'threadId': thread, 'turnId': turno, 'callIds': ['a1']}, 4),
                                  ({'threadId': thread, 'turnId': turno, 'callIds': ['y3']}, 5)])
        gravado = {m['id']: m for m in self.gravado()['mensagens'] if m['papel'] == 'ferramenta'}
        self.assertEqual({c: m.get('fonte') for c, m in gravado.items() if m.get('fonte')},
                         {'a0': 'a' * 64, 'c0': 'c' * 64, 'a1': 'a' * 64, 'b1': 'b' * 64, 'a3': 'a' * 64, 'y3': 'y' * 64})
        self.assertEqual({c: m['manter_fontes'] for c, m in gravado.items() if m.get('manter_fontes')},
                         {'g2': ['a' * 64, 'b' * 64, 'c' * 64]})  # a restart reads it again

    def test_a_evidencia_nova_relida_depois_do_pedido_fica_inteira_ate_o_fim_do_turno(self):
        """R1 of the Agulha on b0b803c6: she measured a new evidence's reading, read again after the refusal and with no
        source, turned into its line four calls after the request. Named, its source stays whole to the turn's end, while
        the turn's other readings leave."""
        inteiro = lambda c: f'RESULTADO-{c} ' + 'x' * 2000  # noqa: E731
        resultados = {c: {'success': True, 'contentItems': [{'type': 'inputText', 'text': inteiro(c)}], 'toco': f'TOCO-{c}',
                          'fonte': c[0] * 64} for c in ('n0', 'n2', 'x3', 'x4', 'x5', 'x6')}
        resultados['g1'] = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'RECUSA-g1'}],
                            'manter_fontes': ['n' * 64]}
        self.pedir((['n0'], 1000), (['g1'], 50000), *[([c], 50000) for c in ('n2', 'x3', 'x4', 'x5', 'x6')])
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', janela='R001:revisao', poda={'gatilho': 10000, 'manter': 1})
        self.responder_ferramentas(7, **resultados)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        # History: P1, (n0), (g1), (n2), (x3), (x4), (x5), (x6); the last call sees them all.
        self.assertEqual(self.textos(7)[2:15], ['TOCO-n0', '', 'RECUSA-g1', '', inteiro('n2'), '', 'TOCO-x3', '', 'TOCO-x4',
                                                '', 'TOCO-x5', '', inteiro('x6')])

    def dois_turnos(self, segundo, reiniciar=False):
        """Turn 1 reads source a, is refused with the request to keep sources a and b, and reads a again; turn 2, in the same
        window (in the same process, or after the server restarts and resumes the thread from the disk), asks ``segundo``."""
        inteiro = lambda c: f'RESULTADO-{c} ' + 'x' * 2000  # noqa: E731
        resultados = {c: {'success': True, 'contentItems': [{'type': 'inputText', 'text': inteiro(c)}], 'toco': f'TOCO-{c}',
                          'fonte': c[0] * 64} for c in ('a0', 'a2', 'b3', 'b4', 'c4', 'c5')}
        resultados.update({g: {'success': False, 'contentItems': [{'type': 'inputText', 'text': f'RECUSA-{g}'}],
                               'manter_fontes': ['a' * 64, 'b' * 64]} for g in ('g1', 'g3')})
        poda = {'gatilho': 10000, 'manter': 1}
        self.pedir((['a0'], 1000), (['g1'], 50000), (['a2'], 50000))
        thread = self.iniciar_thread()
        self.turno_na(thread, 'P1', janela='R001:revisao', poda=poda)
        self.responder_ferramentas(3, **resultados)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        # In its own turn, the most recent reading of a stays whole after the request, and the older one leaves.
        self.assertEqual(self.textos(2)[2], inteiro('a0'))
        self.assertEqual((self.textos(3)[2], self.textos(3)[6]), ('TOCO-a0', inteiro('a2')))
        if reiniciar:
            self.servidor.close()
            self.servidor = self.novo_servidor()
            self.servidor.call('thread/resume', {'threadId': thread, 'cwd': str(self.workspace), 'model': 'modelo-sintetico',
                                                 'developerInstructions': 'Instrução sintética.'})
        self.pedir(*[([c], 50000) for c in segundo])
        self.turno_na(thread, 'P2', janela='R001:revisao', poda=poda)
        self.responder_ferramentas(len(segundo), **resultados)
        self.assertEqual(self.proxima('turn/completed')['params']['turn']['status'], 'completed')
        return inteiro

    def test_num_turno_seguinte_a_leitura_e_o_pedido_do_anterior_saem_como_os_outros(self):
        """(b) of the Agulha on 1780a4da: another attempt of the stage, a retry or a resumed stage begins a turn whose count of
        the readings the backend may have started anew. Turn 1's request keeps nothing in turn 2, and turn 1's most recent
        reading of a, kept whole in its own turn, leaves as any other: no copy stays whole without counting."""
        for reiniciar in (False, True):
            with self.subTest(reiniciar=reiniciar):
                antes = len(self.provedor.chamadas)
                inteiro = self.dois_turnos(['b3', 'c4'], reiniciar)
                # History of turn 2's calls: P1, (a0), (g1), (a2), Fim., P2, (b3), (c4).
                self.assertEqual(self.textos(antes + 5)[6], 'TOCO-a2')
                self.assertEqual(self.textos(antes + 6)[6:11], ['TOCO-a2', 'Fim.', 'P2', '', 'TOCO-b3'])
                self.assertNotEqual(self.textos(antes + 4)[6], 'TOCO-a2')  # the first call of turn 2 is below the trigger
                self.assertEqual(self.textos(antes + 4)[6], inteiro('a2'))

    def test_o_pedido_do_turno_seguinte_tambem_nao_guarda_a_leitura_do_anterior(self):
        """Turn 2's own request keeps turn 2's readings, never one of turn 1."""
        inteiro = self.dois_turnos(['g3', 'b4', 'c5'])
        # History: P1, (a0), (g1), (a2), Fim., P2, (g3), (b4), (c5).
        self.assertEqual(self.textos(5)[6], 'TOCO-a2')
        self.assertEqual(self.textos(7)[12], inteiro('b4'))

    def test_a_fonte_so_fica_com_a_linha_e_o_pedido_so_com_a_poda(self):
        """The source a result read stays only with its line; the sources a refusal names stay only with the pruning, as
        a list of texts, each once, cut to LIMITE_FONTE; a request of another shape (the True of b0b803c6) names none."""
        fonte = {'success': True, 'contentItems': [{'type': 'inputText', 'text': 'R ' + 'x' * 2000}], 'fonte': 'a' * 64}
        recusa = {'success': False, 'contentItems': [{'type': 'inputText', 'text': 'RECUSA'}], 'manter_fontes': ['a' * 64]}
        for poda in ({'gatilho': 10000, 'manter': 1}, None):
            with self.subTest(poda=poda):
                self.pedir((['e0', 's0', 'f0', 'g0', 'h0'], 1000))
                thread = self.iniciar_thread()
                self.turno_na(thread, 'P1', janela='R001:revisao', poda=poda)
                self.responder_ferramentas(5, e0={**recusa, 'toco': 'TOCO-e0', 'fonte': 'a' * 64}, s0=fonte,
                                           f0={**fonte, 'toco': 'TOCO-f0'},
                                           g0={**recusa, 'manter_fontes': ['b' * 64, 7, '', '  ', 'z' * 300, 'b' * 64, None]},
                                           h0={**recusa, 'manter_fontes': True})
                self.proxima('turn/completed')
                gravado = {m['id']: m for m in self.gravado()['mensagens'] if m['papel'] == 'ferramenta'}
                self.assertEqual({c: (m.get('fonte'), m.get('manter_fontes')) for c, m in gravado.items()}, {
                    'e0': (None, ['a' * 64] if poda else None), 's0': (None, None),
                    'f0': ('a' * 64 if poda else None, None),
                    'g0': (None, ['b' * 64, 'z' * inferencia_api.LIMITE_FONTE] if poda else None), 'h0': (None, None)})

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

    def test_o_teto_do_turno_so_com_a_poda_e_so_verdadeiro_ou_falso(self):
        thread = self.iniciar_thread()
        poda = {'gatilho': 10000, 'manter': 2}
        for com_poda, teto in ((False, True), (True, 1), (True, 'sim'), (True, None), (True, {})):
            with self.subTest(com_poda=com_poda, teto=teto), self.assertRaisesRegex(ErroIA, 'Teto da poda do turno inválido'):
                params = {'threadId': thread, 'input': [{'type': 'text', 'text': 'P'}], 'janela': 'R001:busca',
                          'teto_da_poda': teto}
                if com_poda:
                    params['poda'] = poda
                self.servidor.call('turn/start', params)
        self.assertEqual(self.provedor.chamadas, [])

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


class MarcaTest(unittest.TestCase):
    def test_a_marca_e_lida_das_mensagens_a_cada_disparo(self):
        """(b) of the Agulha on 1780a4da: the request to keep the sources is never a state of the process. A thread made
        from its messages alone (as the disk keeps them) prunes the same way: it keeps a's reading only when a request names
        a, and a request of another shape (the True of b0b803c6) names none."""
        def podados(pedido):
            mensagens = [{'papel': 'usuario', 'texto': 'P1'},
                         {'papel': 'assistente', 'texto': '', 'chamadas': [{'id': 'a0', 'nome': 'consultar_acervo',
                                                                            'argumentos': {'acao': 'ler'}}]},
                         {'papel': 'ferramenta', 'id': 'a0', 'texto': 'R', 'erro': False, 'imagens': [], 'toco': 'T',
                          'fonte': 'a' * 64},
                         {'papel': 'assistente', 'texto': '', 'chamadas': [{'id': 'g1', 'nome': 'consultar_acervo',
                                                                            'argumentos': {'acao': 'guardar'}}]},
                         {'papel': 'ferramenta', 'id': 'g1', 'texto': 'RECUSA', 'erro': True, 'imagens': [],
                          **({'manter_fontes': pedido} if pedido is not None else {})},
                         {'papel': 'assistente', 'texto': '', 'chamadas': [{'id': 'x2', 'nome': 'consultar_acervo',
                                                                            'argumentos': {'acao': 'ler'}}]},
                         {'papel': 'ferramenta', 'id': 'x2', 'texto': 'R', 'erro': False, 'imagens': [], 'toco': 'T'}]
            thread = inferencia_api._Thread('t' * 32, Path('api_historico.json'), [], json.loads(json.dumps(mensagens)),
                                            janela={'chave': 'R001:revisao', 'inicio': 0})
            thread.poda_do_turno, thread.ultimo_prompt, thread.caracteres_do_ultimo = (10000, 1), 50000, 1
            return inferencia_api.ServidorAPI._podar_resultados(thread)
        self.assertEqual([podados(pedido) for pedido in (['a' * 64], ['b' * 64], None, True)], [[], ['a0'], ['a0'], ['a0']])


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

    def podas_da_pergunta(self, contexto, chave='poda'):
        """The pruning (or its ceiling) each turn of a whole question asked for, and the context its record kept."""
        self.gerente(contexto)
        identifier = self.fx.start()
        self.completar_de(self.manager, identifier, 'inventario')
        registro = ler_json(self.manager.contexts[identifier]['run'] / 'saidas/codex_execucao.json')
        return [p.get(chave) for m, p in self.manager.rpc.calls if m == 'turn/start'], registro['contexto']

    def test_so_a_busca_e_a_revisao_pedem_a_poda_e_o_registro_guarda_a_escolha(self):
        contexto = {**CONTEXTO, 'poda_por_etapa': PODA}
        self.assertEqual(self.podas_da_pergunta(contexto), ([None, None, PODA, None, PODA, None], contexto))

    def test_sem_a_poda_na_conversa_nenhum_turno_a_pede(self):
        self.assertEqual(self.podas_da_pergunta(CONTEXTO), ([None] * 6, CONTEXTO))

    def test_so_a_busca_pede_o_teto_da_poda(self):
        """(A), the Maestro's decision of 19/12/2026 after the Agulha's B2 on 6d7840be: the review prunes without it."""
        self.assertEqual(self.podas_da_pergunta({**CONTEXTO, 'poda_por_etapa': PODA}, 'teto_da_poda')[0],
                         [None, None, True, None, None, None])

    def test_sem_a_poda_na_conversa_nenhum_turno_pede_o_teto(self):
        self.assertEqual(self.podas_da_pergunta(CONTEXTO, 'teto_da_poda')[0], [None] * 6)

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

    def ate_a_revisao(self, contexto=None):
        """A question with the pruning (or with ``contexto``), up to the review's first turn: its id, the reference the
        review must reopen and the review's delivery."""
        self.gerente(contexto or {**CONTEXTO, 'poda_por_etapa': PODA})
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

    def test_na_revisao_a_fonte_vinculada_leva_a_referencia_e_so_a_recusa_do_reabrir_pede_as_fontes(self):
        """The loop of the leva 2's paid test (the Maestro's decision, 19/12/2026; the refusal known by its class,
        fluxo_codex.RecusaDoReabrir): the review's reading of a linked source comes with its line, as any other, and with
        the source it read, as does every reading of the review (R1 of the Agulha on b0b803c6); pruned, it stops counting
        ((3) of the Tranca), and the guardar refused for it asks the server to keep exactly the sources the refusal lists
        (PodaTest): every source the delivery depends on. Another refusal and a search ask nothing; read again, the source
        counts and the guardar is accepted."""
        identifier, referencia, texto = self.ate_a_revisao()
        pipeline = self.manager.contexts[identifier]['pipeline']
        ler = self.chamar(1, acao='ler', referencia=referencia)
        self.assertEqual((ler['fonte'], reaberta(ler['toco'])), (referencia, {'acao': 'ler', 'referencia': referencia}))
        self.assertEqual(pipeline.leituras_podaveis.get('c1'), referencia)
        self.assertNotIn('fonte', self.chamar(2, acao='buscar', consulta='Alfabeto'))
        lida = self.chamar(3, **self.texto_na_revisao(identifier))  # a reading of no linked source has its source too
        self.assertEqual(lida['fonte'], lida_no_resultado(lida))
        self.podar('c1')
        self.assertNotIn(referencia, pipeline.reads)
        formato = self.guardar(4, 'sem JSON')
        self.assertFalse(formato['success'])
        self.assertNotIn('manter_fontes', formato)
        recusa = self.guardar(5, texto)
        self.assertIn('Reabra nesta etapa todas as fontes vinculadas a A001 antes de revisar.',
                      recusa['contentItems'][0]['text'])
        self.assertEqual(recusa['manter_fontes'], [referencia])  # the refusal's referencias_da_entrega, exactly
        self.assertEqual(self.chamar(6, acao='ler', referencia=referencia)['fonte'], referencia)
        self.assertIs(self.guardar(7, texto).get('fecho'), True)
        self.assertIn('revisao', pipeline.accepted)

    def test_sem_a_poda_a_recusa_do_reabrir_nao_pede_as_fontes(self):
        identifier, referencia, texto = self.ate_a_revisao(CONTEXTO)
        recusa = self.guardar(1, texto)
        self.assertIn('Reabra nesta etapa todas as fontes vinculadas a A001 antes de revisar.',
                      recusa['contentItems'][0]['text'])
        self.assertNotIn('manter_fontes', recusa)
        self.assertNotIn('fonte', self.chamar(2, acao='ler', referencia=referencia))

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



class EvidenciaNovaTest(unittest.TestCase):
    """R1 of the Agulha on b0b803c6: the reading of a NEW evidence (evidencias_adicionais) carries its source too, and the
    refusal to reopen it (fluxo_codex.RecusaDoReabrir) puts it in the list the server keeps, with the linked source still
    open then (referencias_da_entrega, the Coruja's note). On the corpus of test_ler_referencias (both pages of a PDF in
    the search, the second read), with the window and the pruning."""
    start = fixture.CodexIntegrationTest.start
    tool, wait_stage = referencias.LerReferenciasTest.tool, referencias.LerReferenciasTest.wait_stage
    guardar, ate_a_geracao = referencias.LerReferenciasTest.guardar, referencias.LerReferenciasTest.ate_a_geracao
    evidencia = staticmethod(referencias.LerReferenciasTest.evidencia)  # static there: no self to bind
    geracao = staticmethod(referencias.LerReferenciasTest.geracao)

    def setUp(self):
        temp, self.root, _ = copiar('EvidenciaNovaTest', imagens.montar)
        self.addCleanup(temp.cleanup)
        self.manager = Conversas(self.root, janelas.catalogo({**CONTEXTO, 'poda_por_etapa': PODA}))
        self.addCleanup(encerrar_gerenciador, self.manager)
        ligar_mesa(self.root)
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.docs = {Path(d['arquivo']).suffix.lower(): d['id'] for d in self.ctx['manifest']['documentos']}
        self.pedidos = 0

    def como_o_provedor(self, **argumentos):
        """A call made as the provider makes it: the whole answer, with its line, its source and its request."""
        self.pedidos += 1
        self.manager.rpc.emit('item/tool/call', {'tool': 'consultar_acervo', 'arguments': argumentos,
                                                 'callId': f'c{self.pedidos}', 'turnId': self.ctx['meta']['turn_id']},
                              request=1000 + self.pedidos)
        return self.manager.rpc.answer(1000 + self.pedidos)['result']

    def test_a_evidencia_nova_relida_depois_da_recusa_leva_a_fonte_e_esta_no_pedido(self):
        paginas, dois = self.ate_a_geracao()
        self.guardar('geracao_inicial', self.geracao(self.evidencia(paginas[2], dois['trecho'].splitlines()[0])))
        self.wait_stage('revisao')
        ligada = self.como_o_provedor(acao='ler', referencia=paginas[2])  # c1: the finding's source, reopened
        nova = self.como_o_provedor(acao='ler', referencia=paginas[1])  # c2: the new evidence's
        self.assertEqual((ligada['fonte'], nova['fonte']), (paginas[2], paginas[1]))
        trecho = json.loads(tirar_delimitadores(nova['contentItems'][0]['text']))['passagem']['trecho'].splitlines()[0]
        self.manager.rpc.emit(inferencia_api.EVENTO_DA_PODA, {'turnId': self.ctx['meta']['turn_id'], 'callIds': ['c2']})
        revisao = json.dumps({'texto': 'Revisão sintética pela mesma IA; sem aprovação humana.', 'revisoes': [{
            'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'A passagem reaberta traz o total.',
            'limitacoes': 'Documento sintético.', 'acao': 'manter',
            'evidencias_adicionais': [self.evidencia(paginas[1], trecho)]}]}, ensure_ascii=False)
        recusa = self.como_o_provedor(acao='guardar', etapa='revisao', texto=revisao)
        self.assertFalse(recusa['success'])
        self.assertIn('a evidência adicional 1', recusa['contentItems'][0]['text'])
        # The linked source, open then (out of referencias_da_conversa, the ones missing), and the new evidence.
        self.assertEqual(recusa['manter_fontes'], [paginas[2], paginas[1]])
        self.assertEqual(self.como_o_provedor(acao='ler', referencia=paginas[1])['fonte'], paginas[1])
        self.assertIs(self.como_o_provedor(acao='guardar', etapa='revisao', texto=revisao).get('fecho'), True)


if __name__ == '__main__':
    unittest.main()
