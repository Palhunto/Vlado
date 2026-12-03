"""P81 (a): os candidatos para os quadros, pedidos com exemplo preenchido (MESA.md 1.5.0 ou depois).

Nada dentro da lista recusa a síntese: cada candidato fora da forma é recusado sozinho, contado no evento e no recibo e gravado
com o motivo. Sem candidato, grava-se por quê. A P45 não muda: só o que uma pessoa confirma vira item do quadro. As rodadas de
antes ficam em test_candidatos_quadros. Agente sintético e provedor simulado; sem rede, sem modelo e sem chave.
"""
import copy
import json
import time
import unittest
from unittest import mock

import test_codex_integracao as fixture
import test_fluxo_codex as fluxo
import test_fora_do_briefing as fora
import cenario_redacoes as cenario
import comum
from comum import ler_json
import instrucoes_mesa
from modo_mesa_fixture import PROJETO, ligar_mesa
from registros_achados import carregar
import sugestoes_quadros as sq


def pessoa(n=1, **mudar):
    return {'chave': f'C{n}', 'tipo': 'pessoa', 'achado_id': 'A001', 'evidencias': ['E001'], 'campos': {'nome': 'Valor'}, **mudar}


def blocos():
    return instrucoes_mesa.blocos_mesa((PROJETO / 'prompts/MESA.md').read_text(encoding='utf-8'))


def exemplo():
    """The filled example the model is shown, read from what goes to it."""
    linhas = [x.strip() for x in blocos()['formato:sintese'].splitlines() if x.strip().startswith('[{"chave"')]
    assert len(linhas) == 1, linhas
    return json.loads(linhas[0])


class Sintese(unittest.TestCase):
    start = fixture.CodexIntegrationTest.start
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n) for n in
                                             ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia, ate_a_sintese, briefing, guardar = (getattr(fora.ForaDoBriefingTest, n) for n in
                                                   ('evidencia', 'ate_a_sintese', 'briefing', 'guardar'))
    versao = None

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        if self.versao:
            troca = mock.patch.object(comum, 'VERSAO_MESA', self.versao)
            troca.start()
            self.addCleanup(troca.stop)
        ligar_mesa(self.root)
        self.fx = self
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}
        self.ate_a_sintese()

    def arquivo(self):
        return self.ctx['run'] / 'saidas/achados/candidatos/r3_sintese.json'

    def entregar(self, **extra):
        """(the result of guardar, the record in disk, the tool event) of a synthesis with ``extra``."""
        resultado = self.guardar({**self.briefing(), **extra})
        evento = [e['dados'] for e in self.ctx['events'] if e['tipo'] == 'ferramenta'][-1]
        return resultado, ler_json(self.arquivo()) if self.arquivo().exists() else None, evento

    def concluir(self):
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))


class NadaNaListaRecusaASinteseTest(Sintese):
    def test_cada_candidato_fora_da_forma_e_recusado_sozinho_contado_e_gravado(self):
        ruins = [('texto', None, 'campos_invalidos'), (None, None, 'campos_invalidos'), ([], None, 'campos_invalidos'),
                 ({}, None, 'chave_invalida'), (pessoa(chave='X1'), None, 'chave_invalida'), (pessoa(chave=3), None, 'chave_invalida'),
                 (pessoa(chave='C0'), None, 'chave_invalida'), (pessoa(chave='C1000'), None, 'chave_invalida'),
                 (pessoa(chave='C1 '), None, 'chave_invalida'), (pessoa(chave=['C9']), None, 'chave_invalida'),
                 (pessoa(1), 'C1', 'chave_repetida'), (pessoa(2, tipo='tabela'), 'C2', 'tipo_invalido'),
                 (pessoa(3, achado_id='A999'), 'C3', 'achado_inexistente'), (pessoa(4, evidencias=['E999']), 'C4', 'evidencia_fora_do_achado'),
                 (pessoa(5, campos={'nome': ''}), 'C5', 'campo_invalido'), (pessoa(6, extra=1), 'C6', 'campos_invalidos')]
        resultado, gravado, evento = self.entregar(candidatos=[pessoa(1), *(r for r, _, _ in ruins)])
        self.assertEqual([c['chave'] for c in gravado['candidatos']], ['C1'])
        self.assertEqual(sorted((r['chave'] or '', r['codigo']) for r in gravado['recusados']), sorted((k or '', c) for _, k, c in ruins))
        self.assertTrue(all(r['motivo'] for r in gravado['recusados']))
        codigos = [c for _, _, c in ruins]
        conta = {'aceitos': 1, 'recusados': {c: codigos.count(c) for c in set(codigos)}}
        self.assertEqual((resultado['candidatos'], evento['candidatos']), (conta, conta))
        self.assertEqual(resultado['estado'], 'etapa_validada')
        _, manifesto = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        self.assertEqual((gravado['registros_sha256'], gravado['versao_mesa'], gravado['esquema']),
                         (manifesto['registros_sha256'], comum.VERSAO_MESA, 1))
        self.assertIsNone(gravado['sem_candidatos'])
        self.concluir()

    def test_o_excedente_de_quarenta_e_recusado_e_os_quarenta_entram(self):
        resultado, gravado, _ = self.entregar(candidatos=[pessoa(n) for n in range(1, 44)])
        self.assertEqual([c['chave'] for c in gravado['candidatos']], [f'C{n}' for n in range(1, 41)])
        self.assertEqual([(r['chave'], r['codigo']) for r in gravado['recusados']], [(f'C{n}', 'excede_o_teto') for n in (41, 42, 43)])
        self.assertEqual(resultado['candidatos'], {'aceitos': 40, 'recusados': {'excede_o_teto': 3}})

    def test_a_ligacao_que_perde_uma_ponta_cai_sozinha(self):
        ligacao = {**pessoa(3), 'tipo': 'ligacao', 'campos': {'de': 'C1', 'para': 'C2', 'tipo': 'sócia'}}
        _, gravado, _ = self.entregar(candidatos=[pessoa(1), pessoa(2, campos={}), ligacao])
        self.assertEqual([(r['chave'], r['codigo']) for r in gravado['recusados']], [('C2', 'campos_invalidos'), ('C3', 'ponta_invalida')])

    def test_so_o_que_nao_e_lista_recusa_a_entrega_e_a_mesma_etapa_aceita_a_correcao(self):
        for valor in ({'C1': pessoa()}, 'C1', 3, True):
            with self.subTest(valor=str(valor)[:20]), self.assertRaisesRegex(ValueError, '^Candidatos para os quadros: envie uma lista'):
                self.guardar({**self.briefing(), 'candidatos': valor})
        self.assertFalse(self.arquivo().exists())
        self.entregar(candidatos=[pessoa()])
        self.concluir()

    def test_todos_recusados_publica_e_nao_inventa_motivo(self):
        resultado, gravado, _ = self.entregar(candidatos=['x'])
        self.assertEqual((gravado['candidatos'], gravado['sem_candidatos'], resultado['candidatos']),
                         ([], None, {'aceitos': 0, 'recusados': {'campos_invalidos': 1}}))
        self.concluir()

    def test_o_que_nao_se_grava_nao_publica(self):
        with mock.patch.object(sq, 'escrever_json', side_effect=OSError('Disco cheio (sintético).')), self.assertRaisesRegex(OSError, 'Disco'):
            self.guardar({**self.briefing(), 'candidatos': []})
        self.assertFalse((self.ctx['run'] / 'saidas/achados/revisoes/r3_sintese').exists())
        self.entregar(candidatos=[])
        self.concluir()


class MotivoTest(Sintese):
    """Without a candidate, why. Until the owner chooses (P97), the reason that is missing is recorded as missing."""
    MOTIVO = 'A pergunta trata de um cálculo, e os achados não citam pessoas nem datas.'

    def test_o_motivo_da_lista_vazia_fica_gravado_no_evento_e_no_recibo(self):
        resultado, gravado, evento = self.entregar(candidatos=[], sem_candidatos='  ' + self.MOTIVO.replace(' ', '\n ', 1) + ' ')
        self.assertEqual(gravado['sem_candidatos'], self.MOTIVO)
        conta = {'aceitos': 0, 'recusados': {}, 'sem_candidatos': self.MOTIVO}
        self.assertEqual((resultado['candidatos'], evento['candidatos']), (conta, conta))
        self.concluir()
        for quadro in sq.QUADROS:  # the case's, whatever the board
            listado = sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': quadro})
            manifesto = carregar(self.root, 'alpha', 'R001', 'r3_sintese')[1]
            self.assertEqual(listado['sem_candidatos'], [{'rodada': 'R001', 'em_utc': manifesto['criado_em_utc'], 'motivo': self.MOTIVO}])
            self.assertEqual(listado['sugestoes'], [])

    def test_a_lista_ausente_tambem_e_falta_e_nao_derruba(self):
        resultado, gravado, _ = self.entregar()
        self.assertEqual((gravado['candidatos'], gravado['sem_candidatos']), ([], 'motivo não informado'))
        self.assertEqual(resultado['candidatos']['sem_candidatos'], sq.SEM_MOTIVO)
        self.concluir()

    def test_o_motivo_nao_acompanha_a_lista_com_candidato(self):
        resultado, gravado, _ = self.entregar(candidatos=[pessoa()], sem_candidatos=self.MOTIVO)
        self.assertIsNone(gravado['sem_candidatos'])
        self.assertEqual(resultado['candidatos'], {'aceitos': 1, 'recusados': {}})
        self.concluir()
        self.assertNotIn('sem_candidatos', sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': 'mapa'}))

    def test_o_motivo_e_texto_sem_caractere_de_controle(self):
        for valor in ('A pergunta\x00 trata\x07 de um\x1b[31m cálculo.', 'A pergunta trata\u202e de um \u200bcálculo.',
                      'A pergunta\r\ntrata\tde um\x0b cálculo.', 'A pergunta trata de um\x85cálculo\ud800.'):
            with self.subTest(valor=ascii(valor)):
                motivo = sq.motivo_da_falta({'sem_candidatos': valor}, [])
                self.assertTrue(motivo.startswith('A pergunta') and motivo.endswith('cálculo.'), ascii(motivo))
                self.assertTrue(motivo.isprintable())
                self.assertNotIn('  ', motivo)
        # a break of line or a tab is a space, never two words glued together
        self.assertEqual(sq.motivo_da_falta({'sem_candidatos': 'A pergunta\r\ntrata\tde um\x0b cálculo.'}, []), 'A pergunta trata de um cálculo.')
        self.assertEqual(sq.motivo_da_falta({'sem_candidatos': '\x00' * 30}, []), sq.SEM_MOTIVO)
        self.assertEqual(sq.motivo_da_falta({'sem_candidatos': '<b>x</b> & "y" ' * 2}, []), '<b>x</b> & "y" <b>x</b> & "y"')  # text, as it is

    def test_os_limites_do_motivo(self):
        for valor, esperado in (('x' * 19, sq.SEM_MOTIVO), ('x' * 20, 'x' * 20), ('x' * 500, 'x' * 500), ('x' * 501, 'x' * 500),
                                (' ' * 40, sq.SEM_MOTIVO), ('x ' * 10, sq.SEM_MOTIVO), (None, sq.SEM_MOTIVO),
                                (['x' * 30], sq.SEM_MOTIVO), (30, sq.SEM_MOTIVO),
                                ('A pessoa de CPF 111.222.333-44 não consta.', sq.MOTIVO_OMITIDO),
                                ('A empresa 11.222.333/0001-44 não consta.', sq.MOTIVO_OMITIDO)):
            with self.subTest(valor=str(valor)[:25]):
                self.assertEqual(sq.motivo_da_falta({'sem_candidatos': valor}, []), esperado)
        self.assertIsNone(sq.motivo_da_falta({'sem_candidatos': 'x' * 30}, [1]))
        self.assertEqual(sq.motivo_da_falta({}, []), sq.SEM_MOTIVO)


class MaisNovaTest(Sintese):
    """What the boards say: only of the newest published round, and only when it proposed nothing."""
    UM, DOIS = 'Primeira rodada sem item para os quadros.', 'Segunda rodada sem item para os quadros.'

    def entrega(self, motivo):
        return {'candidatos': [], 'sem_candidatos': motivo} if motivo else {'candidatos': [pessoa()]}

    def outra(self, **conversa):
        """Another round up to its synthesis: a complement (``conversa``) or a new conversation."""
        self.manager.rpc.ready.clear()
        if not conversa:  # the fake server has one thread: the ended conversation lets it go
            self.ctx['meta']['thread_id'] = 'thread-encerrada'
        self.identifier = self.start(**conversa)
        self.ctx = self.manager.contexts[self.identifier]
        self.ate_a_sintese()

    def motivos(self):
        vistos = [sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': q}).get('sem_candidatos', 'sem o campo') for q in sq.QUADROS]
        self.assertEqual(vistos[0], vistos[1])
        self.assertEqual(vistos[0], vistos[2])
        return [(m['rodada'], m['motivo']) for m in vistos[0]] if vistos[0] != 'sem o campo' else 'sem o campo'

    def duas(self, primeira, segunda, complemento):
        self.entregar(**self.entrega(primeira))
        self.concluir()
        self.outra(**({'conversa': self.identifier, 'pergunta': 'Complemento sintético.'} if complemento else {}))
        antes = self.motivos()
        self.assertEqual(antes, [('R001', primeira)] if primeira else 'sem o campo')  # the second one is not published yet
        self.entregar(**self.entrega(segunda))
        self.concluir()
        self.assertEqual(self.ctx['meta']['rodada'], 'R002')
        return self.motivos()

    def test_as_duas_sem_candidato_so_a_mais_nova(self):
        self.assertEqual(self.duas(self.UM, self.DOIS, False), [('R002', self.DOIS)])

    def test_a_primeira_sem_e_a_segunda_com(self):
        self.assertEqual(self.duas(self.UM, None, False), 'sem o campo')

    def test_a_primeira_com_e_a_segunda_sem(self):
        self.assertEqual(self.duas(None, self.DOIS, False), [('R002', self.DOIS)])
        # beside the open suggestions of the other round
        self.assertEqual(len(sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': 'mapa'})['sugestoes']), 1)

    def test_as_duas_com(self):
        self.assertEqual(self.duas(None, None, False), 'sem o campo')

    def test_o_complemento_vale_como_qualquer_rodada(self):
        self.assertEqual(self.duas(self.UM, self.DOIS, True), [('R002', self.DOIS)])

    def test_o_complemento_com_candidato_cala_a_primeira(self):
        self.assertEqual(self.duas(self.UM, None, True), 'sem o campo')

    def test_a_mais_nova_com_todos_recusados_propos(self):
        self.entregar(candidatos=['x'], sem_candidatos=self.UM)
        self.concluir()
        self.assertEqual(self.motivos(), 'sem o campo')

    def test_a_rodada_antiga_mais_nova_nao_tem_o_campo_e_cala_a_anterior(self):
        self.entregar(**self.entrega(self.UM))
        self.concluir()
        with mock.patch.object(comum, 'VERSAO_MESA', '1.4.2'):
            ligar_mesa(self.root)
            self.outra()
        self.entregar(candidatos=[])
        self.concluir()
        self.assertEqual((ler_json(self.arquivo()).get('sem_candidatos'), self.motivos()), (None, 'sem o campo'))

    def test_a_rodada_na_lixeira_nao_conta(self):
        self.duas(self.UM, self.DOIS, False)
        self.manager.gerenciar('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': self.identifier})
        self.assertEqual(self.motivos(), [('R001', self.UM)])

    def test_a_mais_nova_e_a_publicada_por_ultimo_e_nao_a_de_numero_maior(self):
        self.duas(self.UM, self.DOIS, False)
        manifestos = sq.vinculo_ia._manifestos

        def trocados(root, case, rodada, cache):
            saiu = json.loads(json.dumps(manifestos(root, case, rodada, cache)))
            saiu['r3_sintese']['criado_em_utc'] = {'R001': '2031-01-01T00:00:00+00:00', 'R002': '2030-01-01T00:00:00+00:00'}[rodada]
            return saiu
        with mock.patch.object(sq.vinculo_ia, '_manifestos', trocados):
            self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {}), [{'rodada': 'R001', 'em_utc': '2031-01-01T00:00:00+00:00', 'motivo': self.UM}])

    def test_com_uma_rodada_ilegivel_nao_se_sabe_qual_e_a_mais_nova(self):
        self.duas(self.UM, self.DOIS, False)
        manifestos = sq.vinculo_ia._manifestos
        for danificada in ('R001', 'R002'):
            for erro in (ValueError('danificado'), OSError('disco'), KeyError('x'), TypeError('x')):
                def ler(root, case, rodada, cache):
                    if rodada == danificada:
                        raise erro
                    return manifestos(root, case, rodada, cache)
                with self.subTest(rodada=danificada, erro=str(erro)), mock.patch.object(sq.vinculo_ia, '_manifestos', ler):
                    self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {}), [])

    def test_o_que_nao_se_le_ou_nao_e_da_revisao_nao_diz_nada(self):
        self.entregar(**self.entrega(self.UM))
        self.concluir()
        certo = ler_json(self.arquivo())
        for mudar in ({'registros_sha256': 'x'}, {'esquema': 2}, {'caso_id': 'beta'}, {'rodada': 'R009'}, {'revisao': 'r2_revisao'},
                      {'sem_candidatos': None}, {'sem_candidatos': 'curto'}, {'sem_candidatos': ['x' * 30]}, {'candidatos': [pessoa()]},
                      {'recusados': [{}]}):
            with self.subTest(mudar=str(mudar)[:40]):
                self.arquivo().write_text(json.dumps({**certo, **mudar}), encoding='utf-8')
                self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {}), [])
        for texto in ('{', '[]', json.dumps({k: v for k, v in certo.items() if k != 'recusados'})):
            self.arquivo().write_text(texto, encoding='utf-8')
            self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {}), [])
        self.arquivo().write_text(json.dumps({**certo, 'sem_candidatos': 'Um motivo\x00 escrito\u202e fora da Mesa.'}), encoding='utf-8')
        self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {})[0]['motivo'], 'Um motivo escrito fora da Mesa.')
        self.arquivo().unlink()
        self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {}), [])
        with mock.patch.object(sq.vinculo_ia, '_manifestos', side_effect=ValueError('danificado')):
            self.assertEqual(sq.sem_candidatos(self.root, 'alpha', {}), [])
        self.assertEqual(sq.sem_candidatos(self.root, 'inexistente', {}), [])


class QuemVeTest(cenario.DuasRedacoes):
    """By the route: who does not reach the case does not receive it, and who only reads it does."""

    def test_so_quem_alcanca_a_apuracao_recebe_o_motivo(self):
        motivo = [{'rodada': 'R001', 'em_utc': '2026-12-01T00:00:00+00:00', 'motivo': 'MOTIVO-SENTINELA da rodada sem itens.'}]
        pedido = {'caso': 'alpha', 'quadro': 'mapa'}
        with mock.patch.object(sq, 'sem_candidatos', return_value=motivo) as chamado:
            for quem in ('dono', 'editor', 'leitor'):  # the reader only reads
                with self.subTest(quem=quem):
                    status, corpo, _ = self.post(quem, 'sugestoes-listar', pedido)
                    self.assertEqual((status, corpo.get('sem_candidatos')), (200, motivo))
            chamado.reset_mock()
            for quem in ('reporter2', 'dono_b', 'reporter_b'):
                with self.subTest(quem=quem):
                    status, _, bruto = self.post(quem, 'sugestoes-listar', pedido)
                    self.assertGreaterEqual(status, 400)
                    self.assertNotIn(b'MOTIVO-SENTINELA', bruto)
            chamado.assert_not_called()
            self.assertNotIn(b'MOTIVO-SENTINELA', self.post('editor', 'sugestoes-listar', {'caso': 'beta', 'quadro': 'mapa'})[2])


class NoTrechoDaSinteseTest(Sintese):
    """Through the whole way: the passage of E001 is 'Alfabeto sintético. Valor 123.'"""

    def test_o_que_esta_no_trecho_entra_e_o_resto_e_recusado_e_contado(self):
        org = {**pessoa(2), 'tipo': 'organizacao', 'campos': {'nome': 'ALFABETO  Sintetico', 'variantes': ['Valor', 'Inventada']}}
        ligacao = {**pessoa(4), 'tipo': 'ligacao', 'campos': {'de': 'C1', 'para': 'C3', 'tipo': 'sócia'}}
        evento = {**pessoa(5), 'tipo': 'acontecimento', 'campos': {'descricao': 'x', 'datas': [{'tipo': 'fato', 'valor': '2025-03-03'}]}}
        hipotese = {**pessoa(6), 'tipo': 'hipotese', 'campos': {'enunciado': 'O aditivo foi  assinado depois do FIM da vigencia'}}
        resultado, gravado, _ = self.entregar(candidatos=[pessoa(1), org, pessoa(3, campos={'nome': 'Marta Reis'}), ligacao, evento, hipotese])
        self.assertEqual([(c['chave'], c['campos'].get('variantes')) for c in gravado['candidatos']], [('C1', []), ('C2', ['Valor'])])
        self.assertEqual([(r['chave'], r['codigo']) for r in gravado['recusados']], [
            ('C2', 'variante_fora_do_trecho'), ('C3', 'nome_fora_do_trecho'), ('C5', 'data_fora_do_trecho'), ('C6', 'copia_do_exemplo'),
            ('C4', 'ponta_invalida')])
        self.assertEqual(resultado['candidatos'], {'aceitos': 2, 'recusados': {'variante_fora_do_trecho': 1, 'nome_fora_do_trecho': 1,
                         'data_fora_do_trecho': 1, 'copia_do_exemplo': 1, 'ponta_invalida': 1}})
        self.concluir()
        # What the boards read is what was kept.
        self.assertEqual(sorted(s['campos']['nome'] for s in sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': 'mapa'})['sugestoes']),
                         ['ALFABETO  Sintetico', 'Valor'])


    def test_o_exemplo_inteiro_copiado_numa_rodada_real_nao_deixa_nenhum(self):
        """A001 and E001 exist here, so before this check C1 of the example came in with a name the case does not have."""
        resultado, gravado, _ = self.entregar(candidatos=exemplo())
        self.assertEqual((gravado['candidatos'], resultado['candidatos']['aceitos']), ([], 0))
        codigos = {r['chave']: r['codigo'] for r in gravado['recusados']}
        self.assertEqual((codigos['C1'], codigos['C2'], codigos['C3'], codigos['C4']),
                         ('nome_fora_do_trecho', 'nome_fora_do_trecho', 'ponta_invalida', 'data_fora_do_trecho'))
        self.assertEqual(sorted(codigos), [f'C{n}' for n in range(1, 8)])
        self.concluir()


class NomeNoTrechoTest(unittest.TestCase):
    def test_o_nome_vale_sem_caixa_acento_pontuacao_nem_quebra(self):
        for nome, trecho, esta in (
                ('Marta Reis', 'a sócia MARTA  REIS assinou', True), ('João Conceição', 'JOAO CONCEICAO', True),
                ('Construtora Alfa Ltda.', 'a Construtora Alfa LTDA, contratada', True), ('Marta Reis', 'Marta\nReis', True),
                ('Construtora', 'a cons-\ntrutora contratada', True), ('D\u2019Ávila & Filhos', "D'Avila e Filhos", False),
                ("D'Ávila Filhos", 'D\u2019Avila Filhos', True), ('Marta Reis', 'Marta Regina Reis', False), ('Ana', 'Anabela', False),
                ('Reis', 'os reis', True), ('Marta Reis', 'Reis Marta', False), ('M. Reis', 'M REIS', True), ('X', 'o X da questão', False),
                ('...', 'texto ... texto', False), ('Alfa', '', False), ('Ação Verde', 'ação\u00a0verde', True)):
            with self.subTest(nome=nome, trecho=trecho):
                self.assertEqual(sq._no_trecho(nome, [trecho]), esta)
        self.assertTrue(sq._no_trecho('Alfa', ['outro', 'a Alfa']))

    def um(self, tipo, campos, trechos, visuais=()):
        item = {'chave': 'C1', 'tipo': tipo, 'achado_id': 'A001', 'evidencias': list(trechos), 'campos': campos}
        data = {'achados': [{'id': 'A001', 'versoes': [{'versao': 1}]}],
                'evidencias': [{'id': e, 'trecho': x, 'modo': 'visual' if e in visuais else 'indexada'} for e, x in trechos.items()],
                'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': e, 'papel': 'suporte'} for e in trechos]}
        aceitos, recusados = sq.conferir_pedidos([item], data)
        return (aceitos[0]['campos'] if aceitos else None), [r['codigo'] for r in recusados]

    def test_basta_uma_das_evidencias_citadas(self):
        for tipo in ('pessoa', 'organizacao'):
            self.assertEqual(self.um(tipo, {'nome': 'Alfa'}, {'E001': 'nada', 'E002': 'a Alfa'})[1], [])
            self.assertEqual(self.um(tipo, {'nome': 'Alfa'}, {'E001': 'nada', 'E002': 'a Beta'}), (None, ['nome_fora_do_trecho']))

    def test_so_a_evidencia_com_trecho_de_texto_prova(self):
        """B2: the trecho the model wrote for an image proves nothing; a candidate with no text evidence is refused."""
        so_imagem = ({'E001': ''}, {'E001': '  '}, {'E001': 'a Alfa'}, {'E001': 'a Alfa', 'E002': ''})
        for trechos in so_imagem:
            for tipo, campos in (('pessoa', {'nome': 'Alfa'}), ('organizacao', {'nome': 'Alfa'}), ('hipotese', {'enunciado': 'Alfa assinou.'}),
                                 ('acontecimento', {'descricao': 'x', 'datas': [{'tipo': 'fato', 'valor': '2025', 'fonte': 0}]})):
                with self.subTest(trechos=trechos, tipo=tipo):
                    self.assertEqual(self.um(tipo, campos, trechos, visuais=('E001', 'E002')), (None, ['sem_trecho_de_texto']))
        # Text and image: the name, its variants and the date only against the text.
        self.assertEqual(self.um('pessoa', {'nome': 'Alfa'}, {'E001': 'nada', 'E002': 'a Alfa'}, visuais=('E002',)), (None, ['nome_fora_do_trecho']))
        campos, recusados = self.um('pessoa', {'nome': 'Alfa', 'variantes': ['Beta']}, {'E001': 'a Alfa', 'E002': 'a Beta'}, visuais=('E002',))
        self.assertEqual((campos, recusados), ({'nome': 'Alfa', 'variantes': []}, ['variante_fora_do_trecho']))
        data = {'tipo': 'fato', 'valor': '2025-03-03', 'fonte': 1}
        trechos = {'E001': 'em 03/03/2025', 'E002': 'em 03/03/2025'}
        self.assertEqual(self.um('acontecimento', {'descricao': 'x', 'datas': [data]}, trechos, visuais=('E002',))[1], ['data_fora_do_trecho'])
        self.assertEqual(self.um('acontecimento', {'descricao': 'x', 'datas': [{**data, 'fonte': 0}]}, trechos, visuais=('E002',))[1], [])
        # A passage that is not text (a list, a number, nothing) is no passage, and nothing raises.
        for ruim in (['a Alfa'], 7, None):
            self.assertEqual(self.um('pessoa', {'nome': 'Alfa'}, {'E001': ruim}), (None, ['sem_trecho_de_texto']))

    def test_a_data_e_a_da_evidencia_que_ela_cita_e_todas_tem_de_estar(self):
        trechos = {'E001': 'em 03/03/2025', 'E002': 'até 2026'}

        def datas(*pares):
            return self.um('acontecimento', {'descricao': 'x', 'datas': [{'tipo': 'fato', 'valor': v, 'fonte': f} for v, f in pares]}, trechos)[1]
        self.assertEqual(datas(('2025-03-03', 0), ('2026', 1)), [])
        self.assertEqual(datas(('2025-03-03', 1)), ['data_fora_do_trecho'])
        self.assertEqual(datas(('2025-03-03', 0), ('2027', 1)), ['data_fora_do_trecho'])

    def test_a_data_confere_na_precisao_do_valor_e_a_aproximada_nao_alarga(self):
        for valor, aproximada, trecho, esta in (
                ('2025', False, 'em 03/03/2025', True), ('2025-03', False, 'em 03/03/2025', True), ('2025-03-03', False, 'em 03/03/2025', True),
                ('2025-03-04', False, 'em 03/03/2025', False), ('2025-03-03', False, 'em março de 2025', False),
                ('2025-03', False, 'em março de 2025', True), ('2025-03', False, 'no ano de 2025', False), ('2025', False, 'no ano de 2025', True),
                ('2025-1', False, 'em 10/2025', False), ('2025-03-03', True, 'no ano de 2025', False), ('2025-03', True, 'no ano de 2025', False),
                ('2025-03', True, 'em 2024', False), ('2025', True, 'no ano de 2025', True), ('2025', True, 'sem data', False),
                ('2026', True, 'em 03/03/2025', False), ('2025-07-19', True, 'contrato firmado em 2025', False)):
            with self.subTest(valor=valor, aproximada=aproximada, trecho=trecho):
                self.assertEqual(sq._data_no_trecho({'valor': valor, 'aproximada': aproximada}, trecho), esta)


class LigacaoTest(unittest.TestCase):
    """R2: the two ends of a link in the text passages the link itself cites."""

    def conferir(self, trecho_da_ligacao, variantes=()):
        trechos = {'E001': 'a Alfa assinou', 'E002': 'a Beta Ltda. contratou', 'E003': trecho_da_ligacao}
        lista = [{'chave': 'C1', 'tipo': 'pessoa', 'achado_id': 'A001', 'evidencias': ['E001'], 'campos': {'nome': 'Alfa'}},
                 {'chave': 'C2', 'tipo': 'organizacao', 'achado_id': 'A001', 'evidencias': ['E002'],
                  'campos': {'nome': 'Beta Ltda.', 'variantes': list(variantes)}},
                 {'chave': 'C3', 'tipo': 'ligacao', 'achado_id': 'A001', 'evidencias': ['E003'], 'campos': {'de': 'C1', 'para': 'C2', 'tipo': 'sócia'}}]
        trechos['E002'] += ' ' + ' '.join(variantes)
        data = {'achados': [{'id': 'A001', 'versoes': [{'versao': 1}]}], 'evidencias': [{'id': e, 'trecho': x} for e, x in trechos.items()],
                'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': e, 'papel': 'suporte'} for e in trechos]}
        aceitos, recusados = sq.conferir_pedidos(lista, data)
        return [c['chave'] for c in aceitos], [(r['chave'], r['codigo']) for r in recusados]

    def test_as_duas_pontas_no_trecho_da_ligacao(self):
        self.assertEqual(self.conferir('a Alfa é sócia da Beta Ltda.'), (['C1', 'C2', 'C3'], []))
        for trecho in ('a Alfa assinou sozinha', 'a Beta Ltda. contratou', 'nenhuma das duas'):
            with self.subTest(trecho=trecho):
                self.assertEqual(self.conferir(trecho), (['C1', 'C2'], [('C3', 'ponta_fora_do_trecho')]))
        # An end may be there by one of its kept variants.
        self.assertEqual(self.conferir('a Alfa é sócia da BL', variantes=['BL']), (['C1', 'C2', 'C3'], []))


class TempoTest(unittest.TestCase):
    def test_cada_trecho_e_lido_uma_vez(self):
        """R3: 40 candidates of 10 dates citing one long passage read it once, not once per date."""
        frase = ' '.join(f'Ato de {k + 1:02d}/01/20{k + 10} e de {k + 1} de março de 20{k + 10}.' for k in range(10)) + ' '
        trecho = (frase * (60000 // len(frase) + 1))[:60000]
        data = {'achados': [{'id': 'A001', 'versoes': [{'versao': 1}]}], 'evidencias': [{'id': 'E001', 'trecho': trecho}],
                'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E001', 'papel': 'suporte'}]}
        lista = [{'chave': f'C{n}', 'tipo': 'acontecimento', 'achado_id': 'A001', 'evidencias': ['E001'],
                  'campos': {'descricao': 'x', 'datas': [{'tipo': 'fato', 'valor': f'20{k + 10}-01-{k + 1:02d}', 'fonte': 0} for k in range(10)]}}
                 for n in range(1, 41)]
        lidas = []
        original = sq.datas_do_trecho
        with mock.patch.object(sq, 'datas_do_trecho', side_effect=lambda x: lidas.append(1) or original(x)):
            inicio = time.perf_counter()
            aceitos, recusados = sq.conferir_pedidos(lista, data)
            gasto = time.perf_counter() - inicio
        self.assertEqual((len(aceitos), recusados, len(lidas)), (40, [], 1))
        self.assertLess(gasto, 30)


class DatasDoTrechoTest(unittest.TestCase):
    """The comparator is wider than the one of the briefing, deterministic, and day/month as everywhere."""

    def test_as_formas_que_le(self):
        for texto, esperadas in (
                ('03/03/2025', {'2025-03-03'}), ('03.03.2025', {'2025-03-03'}), ('03-03-2025', {'2025-03-03'}), ('3/3/2025', {'2025-03-03'}),
                ('3/3/25', {'2025-03-03'}), ('3-3-25', {'2025-03-03'}), ('3/3/99', {'1999-03-03'}), ('3/3/49', {'2049-03-03'}),
                ('3/3/50', {'1950-03-03'}), ('01/02/2025', {'2025-02-01'}), ('01/02/25', {'2025-02-01'}), ('2025-03-03', {'2025-03-03'}),
                ('2025/3/3', {'2025-03-03'}), ('2025.03.03', {'2025-03-03'}), ('03 MAR 2025', {'2025-03-03', '2025-03'}),
                ('03/mar/2025', {'2025-03-03', '2025-03'}), ('3-mar-2025', {'2025-03-03', '2025-03'}), ('3 mar. 2025', {'2025-03-03', '2025-03'}),
                ('3 de março de 2025', {'2025-03-03', '2025-03'}), ('1º de abril de 2025', {'2025-04-01', '2025-04'}),
                ('1o de abril de 2025', {'2025-04-01', '2025-04'}), ('3 DE MARCO DE 2025', {'2025-03-03', '2025-03'}),
                ('03 de\nmarço de\n2025', {'2025-03-03', '2025-03'}), ('3 de mar-\nço de 2025', {'2025-03-03', '2025-03'}),
                ('mar/2025', {'2025-03'}), ('MAR-2025', {'2025-03'}), ('março/2025', {'2025-03'}), ('março de 2025', {'2025-03'}),
                ('março, 2025', {'2025-03'}), ('em 03/2025', {'2025-03'}), ('sept 2025', {'2025-09'}),
                ('March 3, 2025', {'2025-03-03'}), ('March 3rd 2025', {'2025-03-03'}), ('3rd of March 2025', {'2025-03-03', '2025-03'}),
                ('três de março de dois mil e vinte e cinco', {'2025-03-03', '2025-03'}),
                ('primeiro de abril de dois mil e vinte e cinco', {'2025-04-01', '2025-04'}),
                ('trinta e um de dezembro de mil novecentos e noventa e nove', {'1999-12-31', '1999-12'}),
                ('vinte e um de maio de dois mil', {'2000-05-21', '2000-05'}), ('catorze de maio de dois mil e dois', {'2002-05-14', '2002-05'}),
                ('aos três dias do mês de março do ano de dois mil e vinte e cinco', {'2025-03-03', '2025-03'}),
                ('aos 3 dias do mês de março de 2025', {'2025-03-03', '2025-03'}), ('março de dois mil e vinte e cinco', {'2025-03'}),
                ('exercício de 2024', {'2024'}), ('biênio 2024/2025', {'2024', '2025'}), ('2024-2026', {'2024', '2026'})):
            with self.subTest(texto=texto):
                self.assertEqual(sq.datas_do_trecho(texto), esperadas)

    def test_as_duas_pontas_de_um_periodo(self):
        for texto, pontas in (
                ('de 03/03/2025 a 02/03/2026', {'2025-03-03', '2026-03-02'}), ('de 3 a 10 de março de 2025', {'2025-03-03', '2025-03-10'}),
                ('de 3 até 10 de março de 2025', {'2025-03-03', '2025-03-10'}), ('nos dias 3 e 10 de março de 2025', {'2025-03-03', '2025-03-10'}),
                ('entre 3 e 10 de março de 2025', {'2025-03-03', '2025-03-10'}),
                ('de 3 de março a 10 de abril de 2025', {'2025-03-03', '2025-04-10'}), ('de março a junho de 2025', {'2025-03', '2025-06'}),
                ('mar/jun 2025', {'2025-03', '2025-06'}), ('de mar/2025 a jun/2026', {'2025-03', '2026-06'}), ('de 2024 a 2026', {'2024', '2026'})):
            with self.subTest(texto=texto):
                self.assertLessEqual(pontas, sq.datas_do_trecho(texto))

    def test_o_numero_vizinho_nao_vira_dia(self):
        """R1: read as written; a number before a day is not the start of a period without "de", "entre" or "dias"."""
        for texto, dia in (('Cláusula 5, 10 de março de 2025', '2025-03-10'), ('item 7 e 12 de maio de 2024', '2024-05-12'),
                           ('art. 3 ou 15 de junho de 2023', '2023-06-15'), ('fls. 12-13 de março de 2025', '2025-03-13'),
                           ('R$ 20 - 10 de março de 2025', '2025-03-10'), ('3 e 10 de março de 2025', '2025-03-10'),
                           ('lote 3, 10 de março de 2025', '2025-03-10'), ('prazo de 5, 10 de março de 2025', '2025-03-10'),
                           ('de 3 ou 15 de junho de 2023', '2023-06-15')):
            with self.subTest(texto=texto):
                self.assertEqual(sq.datas_do_trecho(texto), {dia, dia[:7]})
        # Between a day with its month and the next, a comma is not "a": the first date is read alone.
        self.assertEqual(sq.datas_do_trecho('3 de março, 10 de abril de 2025'), {'2025-04-10', '2025-04'})

    def test_o_que_nao_e_data(self):
        for texto in ('31/02/2025', '00/03/2025', '03/13/2025', '31/04/25', 'Contrato 041/2025', 'Ofício 12/2025',
                      'Lei 8.666/1993', 'R$ 2025', 'R$ 2.025,00', '2025,50', '12025', '20255', 'A2025', '2025kg', '1.2.25', '3/3', '1-2-3-2025',
                      '10-1-2-2025-4', 'mar', 'em março', 'três de março', 'dois mil e vinte e cinco', '1899', '2100', '', 'dezembro passado'):
            with self.subTest(texto=texto):
                self.assertEqual(sq.datas_do_trecho(texto), set())

    def test_os_limites_conhecidos_sao_recusados_ou_lidos_a_mais(self):
        """Told, not hidden: what it still does not read (the candidate falls), and the year it reads where there is none."""
        for texto in ("mar/25", "'25", 'III/2025', '3 de março p.p.', 'ontem', '1ª quinzena'):
            self.assertEqual(sq.datas_do_trecho(texto), set(), texto)
        self.assertEqual(sq.datas_do_trecho('2025 unidades'), {'2025'})
        self.assertEqual(sq.datas_do_trecho('32 de março de 2025'), {'2025-03'})  # the day does not exist; the month does
        self.assertEqual(sq.datas_do_trecho('1/2/3/2025'), {'2025-03-02'})  # read by the comparator of the briefing


class RodadaDeAntesTest(Sintese):
    versao = '1.4.2'

    def test_o_motivo_nao_e_campo_e_a_lista_malformada_continua_recusando(self):
        with self.assertRaisesRegex(ValueError, 'Campos não autorizados na entrega estruturada: sem_candidatos'):
            self.guardar({**self.briefing(), 'candidatos': [], 'sem_candidatos': MotivoTest.MOTIVO})
        for lista in ([pessoa(chave='X1')], [pessoa(), pessoa()], [pessoa(n) for n in range(1, 42)]):
            with self.assertRaisesRegex(ValueError, '^Candidatos para os quadros'):
                self.guardar({**self.briefing(), 'candidatos': lista})

    def test_o_gravado_o_recibo_e_o_evento_sao_os_de_sempre(self):
        resultado, gravado, evento = self.entregar(candidatos=[pessoa(), pessoa(2, tipo='x')])
        self.assertEqual(list(gravado), ['esquema', 'caso_id', 'rodada', 'revisao', 'registros_sha256', 'versao_mesa', 'candidatos', 'recusados'])
        self.assertNotIn('candidatos', resultado)
        self.assertEqual(set(evento), {'acao', 'arquivo', 'retornados', 'etapa'})
        self.concluir()
        self.assertNotIn('sem_candidatos', sq.listar(self.root, 'alpha', {'caso': 'alpha', 'quadro': 'mapa'}))

    def test_sem_a_lista_nao_ha_arquivo(self):
        resultado, gravado, _ = self.entregar()
        self.assertEqual((gravado, 'candidatos' in resultado), (None, False))


class Mesa130Test(RodadaDeAntesTest):
    """The first one that takes candidates (its synthesis has no decisao_colegiada)."""
    versao = '1.3.0'

    def briefing(self, **extra):
        return {k: v for k, v in fora.ForaDoBriefingTest.briefing(self, **extra).items() if k != 'decisao_colegiada'}


class ExemploTest(unittest.TestCase):
    """What the model is shown is what the server takes."""

    TRECHOS = {'E001': 'Em 3 de março de 2025, Marta Reis (M. Reis) assinou pela Construtora Alfa Ltda.', 'E002': 'Edital de fev/2025.',
               'E003': 'Vigência a partir de 10/03/2025.', 'E004': 'O aditivo vale até o fim de 2026.', 'E005': 'Outro trecho.'}

    def dados(self, trechos=None):
        ligados = {'A001': ['E001'], 'A002': ['E002'], 'A003': ['E003', 'E004'], 'A004': ['E005']}
        return {'achados': [{'id': a, 'versoes': [{'versao': 1}]} for a in ligados],
                'evidencias': [{'id': e, 'trecho': x} for e, x in (trechos or self.TRECHOS).items()],
                'vinculos': [{'achado_id': a, 'versao': 1, 'evidencia_id': e, 'papel': 'suporte'} for a, es in ligados.items() for e in es]}

    def test_o_servidor_aceita_o_exemplo_inteiro(self):
        aceitos, recusados = sq.conferir_pedidos(exemplo(), self.dados())
        self.assertEqual(recusados, [])
        self.assertEqual(aceitos, exemplo_normal(exemplo()))

    def test_o_exemplo_copiado_inteiro_numa_rodada_de_verdade_nao_deixa_nenhum(self):
        """Every ID of the example exists in the round, and the passages are others."""
        outros = {e: 'A fonte sintética declara valor 123 em 5 de maio de 2024.' for e in self.TRECHOS}
        exemplos = sq.enunciados_do_exemplo({'blocos': blocos()})
        aceitos, recusados = sq.conferir_pedidos(exemplo(), self.dados(outros), exemplos)
        self.assertEqual((aceitos, [(r['chave'], r['codigo']) for r in recusados]), ([], [
            ('C1', 'nome_fora_do_trecho'), ('C2', 'nome_fora_do_trecho'), ('C4', 'data_fora_do_trecho'), ('C5', 'data_fora_do_trecho'),
            ('C6', 'data_fora_do_trecho'), ('C7', 'copia_do_exemplo'), ('C3', 'ponta_invalida')]))
        self.assertEqual(exemplos, {sq._palavras('O aditivo foi assinado depois do fim da vigência.')})

    def test_sem_exemplo_legivel_nada_se_perde(self):
        for instrucoes in (None, {}, {'blocos': None}, {'blocos': {}}, {'blocos': {'formato:sintese': 'x'}},
                           {'blocos': {'formato:sintese': '[{"chave"'}}, {'blocos': {'formato:sintese': '[{"chave":1}]'}}):
            self.assertEqual(sq.enunciados_do_exemplo(instrucoes), frozenset())

    def test_o_exemplo_traz_os_cinco_tipos_e_as_tres_formas_de_data(self):
        itens = exemplo()
        self.assertEqual({c['tipo'] for c in itens}, set(sq.TIPOS))
        por_chave = {c['chave']: c for c in itens}
        ligacao = next(c for c in itens if c['tipo'] == 'ligacao')['campos']
        self.assertEqual([por_chave[ligacao[p]]['tipo'] for p in ('de', 'para')], ['pessoa', 'organizacao'])
        datas = [d for c in itens if c['tipo'] == 'acontecimento' for d in c['campos']['datas']]
        self.assertEqual({len(d['valor']) for d in datas}, {4, 7, 10})  # year, month and day
        self.assertFalse(any(d['aproximada'] for d in datas))  # B1: the example does not lean on it
        periodo = next(c for c in itens if len(c['campos'].get('datas', [])) == 2)
        self.assertEqual([d['tipo'] for d in periodo['campos']['datas']], ['vigencia_inicio', 'vigencia_fim'])
        self.assertEqual([d['fonte'] for d in periodo['campos']['datas']], [0, 1])  # each end from its own evidence
        self.assertEqual(set(d for x in datas for d in x), sq.CAMPOS_DATA)

    def test_o_pedido_diz_para_nao_copiar_e_para_dizer_o_motivo(self):
        formato = blocos()['formato:sintese']
        for frase in ('não copie nome, data nem ID dele', '"candidatos":[] e, em sem_candidatos, o motivo', 'de 20 a 500 caracteres',
                      'Não invente candidato para preencher a lista', 'e a síntese segue', 'não está no trecho de texto que ele cita',
                      'pelo menos uma evidência com trecho de texto: a evidência de modo visual não conta, mesmo com trecho',
                      'aproximada é true só quando o trecho diz que a data é incerta', 'a que fonte aponta',
                      'de 1 a 5 por candidato', 'Até 10 datas por acontecimento e 20 variantes por nome',
                      'ou de contexto quando a data é declarada_por_fonte', 'nos trechos que a própria ligação cita',
                      'Escreva o nome como está no trecho', 'uma pessoa confirma, corrige ou descarta'):
            self.assertIn(frase, formato)
        self.assertNotIn('"candidatos":[]}', formato)
        # The note of who keeps MESA.md says the same.
        self.assertIn('Cada candidato é conferido contra o trecho de texto das evidências que cita (a de modo visual não conta, mesmo com trecho)',
                      (PROJETO / 'prompts/MESA.md').read_text(encoding='utf-8'))
        self.assertNotIn('opcional; até 40', formato)

    def test_vale_so_desde_a_1_5_0(self):
        for versao, vale in (('1.5.0', True), ('2.0.0', True), ('1.4.2', False), ('1.3.0', False), ('x', False), (None, False)):
            self.assertEqual(sq.pedidos({'modo': 'mesa', 'versao': versao}), vale, versao)
        self.assertFalse(sq.pedidos({'modo': 'legado', 'versao': '1.5.0'}))


def exemplo_normal(itens):
    """The candidates as ``conferir`` returns them, with what it fills when it is missing."""
    itens = copy.deepcopy(itens)
    for c in itens:
        if c['tipo'] in ('pessoa', 'organizacao'):
            c['campos'].setdefault('variantes', [])
    return itens


if __name__ == '__main__':
    unittest.main()
