"""Exportar meus dados (``conta-exportar``; contrato de contas, seção 8.4 e entrega 4b-2).

Um arquivo JSON para baixar, com o que o armazenamento guarda da pessoa e só dela: perfil, redação, segundo fator
(estado), aceites dos termos, sessões abertas, aparelhos (datas), participações e os eventos da atividade em que
ela aparece. A outra conta de um evento sai sem nome nem id (ressalva B1), e nenhum segredo sai, nem em parte: um
teste de sentinela planta valores marcados em cada lugar e confere o arquivo. Sem modelo e sem rede.
"""
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import contextlib
import sys
import time
import types
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acesso
import cenario_redacoes as cenario
from cenario_redacoes import SENHA
import fator_de_teste
import registro_acesso
import rotas_contas
import segredos

CHAVE_IA = 'sk-sentinela-da-chave-de-ia-000SENTINELA'


class ExportarTest(cenario.DuasRedacoes):
    _n = 0

    def nova(self, papel='reporter'):
        ExportarTest._n += 1
        login = f'pessoa.exporta{ExportarTest._n}'
        cid = self.conta(f'Pessoa Exporta {ExportarTest._n}', login, papel, casos=['alpha'])
        acesso.limpar_limites()  # the per-address ceiling of sign-ins: this class signs in many times a minute
        return self._entrar(login), cid

    def exportar(self, sessao):
        cookie, csrf = sessao
        return self.pedir('POST', '/api/conta-exportar', '{}', {'Content-Type': 'application/json', 'Cookie': cookie,
                                                                'X-Session-Token': csrf, 'Origin': cenario.ORIGEM})

    def banco(self, sql, *args, escrever=False):
        con = sqlite3.connect(acesso.caminho_bd(self.root))
        try:
            linhas = con.execute(sql, args).fetchall()
            if escrever:
                con.commit()
            return linhas
        finally:
            con.close()

    @staticmethod
    def sem_partes():
        """The audit log's part absent, and no module answering for the items: the file says both are missing."""
        pilha = contextlib.ExitStack()
        pilha.enter_context(patch.object(registro_acesso, 'acessos_da_conta', None, create=True))
        pilha.enter_context(ExportarTest.sem_modulos())
        return pilha

    @staticmethod
    def sem_modulos():
        return patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_que_nao_existe',))

    def test_o_arquivo_e_um_anexo_json_com_a_conta_e_o_que_falta(self):
        sessao, cid = self.nova()
        with self.sem_partes():
            status, cabecalhos, corpo = self.exportar(sessao)
        self.assertEqual(status, 200, corpo[:200])
        self.assertEqual(cabecalhos['Content-Type'], 'application/json; charset=utf-8')
        self.assertRegex(cabecalhos['Content-Disposition'], r'^attachment; filename="vlado-meus-dados-\d{4}-\d{2}-\d{2}\.json"$')
        self.assertEqual(cabecalhos['Cache-Control'], 'no-store')
        dados = json.loads(corpo)
        self.assertEqual((dados['formato'], dados['versao'], dados['incompleto']),
                         ('vlado-meus-dados', 1, ['itens_criados', 'registro_de_acesso']))
        self.assertEqual(set(dados), {'formato', 'versao', 'gerado_em', 'conta', 'redacao', 'segundo_fator', 'termos',
                                      'sessoes', 'aparelhos', 'participacoes', 'eventos', 'itens_criados', 'acessos',
                                      'conversas_desde', 'nao_incluidos', 'incompleto'})
        self.assertEqual((dados['itens_criados'], dados['acessos'], dados['nao_incluidos']), (None, None, []))
        self.assertEqual((dados['conta']['id'], dados['conta']['papel'], dados['redacao']['id'], dados['participacoes']),
                         (cid, 'reporter', self.a, ['alpha']))
        self.assertTrue(dados['sessoes'] and dados['aparelhos'])
        dia = re.search(r'(\d{4}-\d{2}-\d{2})\.json', cabecalhos['Content-Disposition']).group(1)
        self.assertTrue(dados['gerado_em'].startswith(dia))  # the date of the name is the UTC day of the file
        self.sem_sentinela(corpo)  # nothing of the other newsroom

    def test_nenhum_segredo_sai_nem_em_parte(self):
        sessao, cid = self.nova('editor')  # an editor of the hosted service: with the second factor enrolled
        cookie, csrf = sessao
        sid = cookie.split('=', 1)[1]
        fator = fator_de_teste._CADASTRADOS[str(self.root), cid]
        agora = acesso._iso(acesso.agora())
        # Secrets the store keeps for this account, marked, wherever they are: links, the ticket of the second step,
        # a recovery, an accepted invitation, the AI key of the newsroom.
        marcados = {'link': 'SENTINELA-LINK-' + 'a' * 40, 'bilhete': 'SENTINELA-BILHETE-' + 'b' * 40,
                    'convite': 'SENTINELA-CONVITE-' + 'c' * 40, 'recuperacao': 'SENTINELA-RECUPERACAO-' + 'd' * 20}
        self.banco('INSERT INTO links (token_sha256, tipo, conta, criado_em, expira_em) VALUES (?, ?, ?, ?, ?)',
                   marcados['link'], 'redefinicao', cid, agora, '2999-01-01T00:00:00+00:00', escrever=True)
        self.banco('INSERT INTO entradas (id_sha256, conta, chave, criada_em, expira_em) VALUES (?, ?, ?, ?, ?)',
                   marcados['bilhete'], cid, 'x', agora, '2999-01-01T00:00:00+00:00', escrever=True)
        self.banco("INSERT INTO convites (id, organizacao, email, papel, token_sha256, estado, criado_em, criado_por, expira_em,"
                   " enviado_em, conta) VALUES (?, ?, 'x@exemplo.test', 'editor', ?, 'aceito', ?, ?, ?, ?, ?)",
                   'f' * 16, self.a, marcados['convite'], agora, self.ids['dono'], agora, agora, cid, escrever=True)
        self.banco('INSERT INTO recuperacoes (id, organizacao, conta, pedida_por, pedida_em, expira_em) VALUES (?, ?, ?, ?, ?, ?)',
                   marcados['recuperacao'], self.a, cid, self.ids['dono'], agora, agora, escrever=True)
        with patch.dict(os.environ, {'VLADO_SEGREDOS': ''}):
            segredos.salvar_chave(self.root, 'anthropic', CHAVE_IA, self.a)
        guardados = {
            'hash da senha': self.banco('SELECT senha_hash FROM contas WHERE id = ?', cid)[0][0],
            'senha': SENHA, 'cookie da sessão': sid, 'csrf': csrf,
            'id da sessão': self.banco('SELECT publico FROM sessoes WHERE conta = ?', cid)[0][0],
            'resumo da sessão': self.banco('SELECT id_sha256 FROM sessoes WHERE conta = ?', cid)[0][0],
            'semente cifrada': self.banco('SELECT semente FROM fatores WHERE conta = ?', cid)[0][0],
            'semente': fator['segredo'], 'código de reserva': fator['reserva'][0],
            'resumo de reserva': self.banco('SELECT resumo FROM codigos_reserva WHERE conta = ?', cid)[0][0],
            'marca do aparelho': self.banco('SELECT resumo FROM aparelhos WHERE conta = ?', cid)[0][0],
            'chave de IA': CHAVE_IA, **marcados}
        status, cabecalhos, corpo = self.exportar(sessao)
        self.assertEqual(status, 200, corpo[:200])
        texto = corpo.decode('utf-8')
        for onde, valor in guardados.items():
            self.assertTrue(valor and len(valor) >= 8, onde)
            for pedaco in {valor, valor[:12], valor[-12:]}:  # nor a part of it
                self.assertNotIn(pedaco, texto, f'{onde} saiu na exportação')
        self.assertIn(cookie.split('=')[0], 'vlado_sessao')  # the test used the session it thinks it used

    def test_a_outra_conta_de_um_evento_sai_sem_nome_nem_id(self):
        # Ressalva B1: the dono changes the role of the person; neither one's file names or identifies the other.
        sessao, cid = self.nova()
        status, _, bruto = self.post('dono', 'equipe-papel', {'conta': cid, 'papel': 'leitor'})
        self.assertEqual(status, 200, bruto[:200])
        dono = acesso.ver_conta(self.root, self.ids['dono'])['conta']
        pessoa = acesso.ver_conta(self.root, cid)['conta']
        da_pessoa = self.exportar(sessao)[2]
        do_dono = self.exportar(self.sessoes['dono'])[2]
        for corpo, outra in ((da_pessoa, dono), (do_dono, pessoa)):
            texto = corpo.decode('utf-8')
            for dado in (outra['id'], outra['nome'], outra['login'], outra['email']):
                if dado:
                    self.assertNotIn(dado, texto)
        eventos = json.loads(da_pessoa)['eventos']
        self.assertIn({'tipo': 'papel_alterado', 'conta': 'voce', 'por': 'outra_conta'},
                      [{k: e[k] for k in ('tipo', 'conta', 'por')} for e in eventos])
        dele = [{k: e[k] for k in ('tipo', 'conta', 'por')} for e in json.loads(do_dono)['eventos']]
        self.assertIn({'tipo': 'papel_alterado', 'conta': 'outra_conta', 'por': 'voce'}, dele)
        criada = [e for e in eventos if e['por'] not in ('voce', 'outra_conta', None)]
        self.assertTrue(all(re.fullmatch(r'[a-z_]+', e['por']) for e in criada), criada)  # only the system's fixed labels

    def test_eventos_so_dos_90_dias_da_atividade(self):
        # Between two daily sweeps an older row may still be in the table; the file follows the window, not the sweep.
        sessao, cid = self.nova()
        velho = acesso._iso(acesso.agora() - acesso.timedelta(days=acesso.ATIVIDADE_DIAS, minutes=1))
        self.banco('INSERT INTO eventos (em, tipo, conta, por, organizacao) VALUES (?, ?, ?, ?, ?)',
                   velho, 'papel_alterado', cid, 'manutencao', self.a, escrever=True)
        eventos = json.loads(self.exportar(sessao)[2])['eventos']
        self.assertTrue(eventos)
        self.assertNotIn(velho, [e['em'] for e in eventos])

    def test_com_termos_pendentes_exporta_e_com_o_fator_pendente_nao(self):
        sessao, cid = self.nova('editor')
        with patch.dict(os.environ, {'VLADO_TERMOS_VERSAO': 'v-exporta', 'VLADO_TERMOS_ENDERECO': 'https://vlado.test/termos'}):
            self.assertEqual(self.get(sessao, '/api/sessao')[1]['pendencias'], ['termos'])
            self.assertEqual(self.exportar(sessao)[0], 200)  # ressalva B2
            acesso.remover_fator(self.root, cid, SENHA)
            self.assertEqual(self.get(sessao, '/api/sessao')[1]['pendencias'], ['termos', 'segundo_fator'])
            status, _, corpo = self.exportar(sessao)  # R1 of the review of 4b-1: the terms never open what the factor closes
            self.assertEqual((status, json.loads(corpo).get('codigo')), (403, 'pendencia_de_conta'))
            self.assertEqual(self.post(sessao, 'conta-termos-aceitar', {'versao': 'v-exporta'})[0], 200)
            self.assertEqual(self.exportar(sessao)[0], 403)  # the factor alone, still pending

    def test_limite_de_exportacoes_por_conta(self):
        # X1 of the review: a file, not a feed. The sixth in the hour is refused; another account is not affected.
        sessao, _ = self.nova()
        for _ in range(acesso.EXPORTACOES_POR_JANELA):
            self.assertEqual(self.exportar(sessao)[0], 200)
        status, _, corpo = self.exportar(sessao)
        recusa = json.loads(corpo)
        self.assertEqual((status, recusa.get('codigo')), (429, 'limite_de_exportacoes'))
        self.assertIn('Tente de novo em até uma hora', recusa['erro'])  # W1: the hour, not "a few minutes"
        self.assertNotIn('minutos', recusa['erro'])
        self.assertEqual(self.exportar(self.nova()[0])[0], 200)
        with patch('acesso.agora', return_value=acesso.agora() + acesso.timedelta(seconds=acesso.EXPORTACAO_JANELA_S)):
            self.assertEqual(self.exportar(sessao)[0], 200)  # the window passed

    def test_com_os_modulos_reais_o_arquivo_traz_os_itens(self):
        # The modules' own functions, not a simulated one: every one answers, and nothing of the other newsroom.
        # Never skipped: a module of the list that has no answer fails here, it does not leave the test out.
        for nome in rotas_contas.MODULOS_DE_ITENS:
            self.assertTrue(callable(rotas_contas._leitor_de_itens(nome)), nome)
        sessao, _ = self.nova()
        with patch('sys.stderr') as log:
            status, _, corpo = self.exportar(sessao)
        self.assertEqual(status, 200, corpo[:300])
        self.assertNotIn('Exportação de dados', ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args))
        dados = json.loads(corpo)
        self.assertIsInstance(dados['itens_criados'], list)
        self.assertNotIn('itens_criados', dados['incompleto'])
        self.assertTrue(all(item['caso'] in cenario.CASOS_A for item in dados['itens_criados']))
        self.sem_sentinela(corpo)

    def test_a_apuracao_que_a_conta_criou_sai_como_item(self):
        # The store of accounts records who created each case: that case is the first thing the person created.
        sessao, cid = self.nova()
        outra = self.nova()[1]
        criada, atribuida, apagada = (f'{nome}{ExportarTest._n}' for nome in ('criada', 'atribuida', 'apagada'))
        acesso.registrar_caso(self.root, criada, cid)
        acesso.registrar_caso(self.root, apagada, cid)
        acesso.atribuir_caso(self.root, atribuida, self.a, responsavel=cid)  # the operator's act: nobody created it
        self.banco('UPDATE casos SET apagada_em = ? WHERE caso = ?', acesso._iso(acesso.agora()), apagada, escrever=True)
        (criado_em,), = self.banco('SELECT criado_em FROM casos WHERE caso = ?', criada)
        item = {'tipo': 'apuracao', 'caso': criada, 'criado_em': criado_em, 'id': criada}
        todos = [criada, atribuida, apagada, 'alpha']
        self.assertEqual(acesso.itens_da_conta(self.root, cid, todos), [item])
        self.assertEqual(acesso.itens_da_conta(self.root, cid, ['alpha']), [])  # only among the cases passed
        self.assertEqual(acesso.itens_da_conta(self.root, outra, todos), [])  # of the same newsroom: not hers
        self.assertEqual(acesso.itens_da_conta(self.root, self.ids['dono_b'], todos), [])  # nor of the other newsroom
        for conta, casos in ((None, todos), ('convite-123', todos), (cid, criada), (cid, ['../alpha']), (cid, [7])):
            with self.subTest(conta=conta, casos=casos), self.assertRaises(ValueError):
                acesso.itens_da_conta(self.root, conta, casos)
        dados = json.loads(self.exportar(sessao)[2])
        self.assertIn(item, dados['itens_criados'])
        self.assertNotIn('itens_criados', dados['incompleto'])
        self.assertEqual([i for i in dados['itens_criados'] if i['tipo'] == 'apuracao'], [item])
        self.assertNotIn(criada, self.exportar(self.sessoes['dono'])[2].decode('utf-8'))  # nobody else's file names it

    def test_modulo_sem_funcao_propria_responde_pela_colecao(self):
        # The dossier's records live in one collection of events per module, and those modules have no
        # `itens_da_conta`: the junction asks the collection. A module's own function, when there is one, answers.
        sessao, cid = self.nova()
        item = {'tipo': 'origens', 'caso': 'alpha', 'criado_em': '2026-11-27T10:00:00Z', 'id': 'O' + 'a' * 32}
        pedidos = []

        class Colecao:
            def __init__(self, erro=None):
                self.erro = erro

            def itens_da_conta(self, root, conta, casos):
                pedidos.append((conta, sorted(casos)))
                if self.erro:
                    raise self.erro
                return [item]

        def modulo(nome, **atributos):
            novo = types.ModuleType(nome)
            vars(novo).update(atributos)
            return novo

        nota = {'tipo': 'nota', 'caso': 'alpha', 'criado_em': '2026-11-20T10:00:00Z', 'id': 'E1'}
        falsos = {'modulo_de_colecao': modulo('modulo_de_colecao', COLECAO=Colecao()),
                  'modulo_com_as_duas': modulo('modulo_com_as_duas', COLECAO=Colecao(),
                                               itens_da_conta=lambda root, conta, casos: [nota])}
        with patch.dict(sys.modules, falsos), patch.object(rotas_contas, 'MODULOS_DE_ITENS', tuple(falsos)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                self.sem_criador(lambda root, casos, **mais: None):
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual((dados['itens_criados'], dados['incompleto']), ([nota, item], []))
        (conta, casos), = pedidos  # the collection was asked once: by the module with no function of its own
        self.assertEqual(conta, cid)
        self.assertNotIn(cenario.CASO_B, casos)
        # A collection with a record that cannot be read is one part left out: the other module's items stay in.
        falsos['modulo_de_colecao'] = modulo('modulo_de_colecao', COLECAO=Colecao(ValueError('SEGREDO-DO-REGISTRO')))
        with patch.dict(sys.modules, falsos), patch.object(rotas_contas, 'MODULOS_DE_ITENS', tuple(falsos)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                self.sem_criador(lambda root, casos, **mais: None), patch('sys.stderr') as log:
            corpo = self.exportar(sessao)[2]
        dados = json.loads(corpo)
        self.assertEqual((dados['itens_criados'], dados['incompleto']), ([nota], ['itens_criados']))
        escrito = ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args)
        self.assertIn('itens_criados (modulo_de_colecao)', escrito)
        self.assertNotIn('SEGREDO', escrito + corpo.decode('utf-8'))
        # Something named COLECAO that is not a collection is no answer: the part is missing, never an error.
        falsos['modulo_de_colecao'] = modulo('modulo_de_colecao', COLECAO='não é uma coleção')
        with patch.dict(sys.modules, falsos), patch.object(rotas_contas, 'MODULOS_DE_ITENS', tuple(falsos)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                self.sem_criador(lambda root, casos, **mais: None):
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual((dados['itens_criados'], dados['incompleto']), ([nota], ['itens_criados']))

    def test_o_teto_e_o_que_o_texto_em_ingles_diz(self):
        # The page translates `limite_de_exportacoes` by its code, with the number written in the text
        # (interface/i18n_en.js, Frontend): changing the ceiling means changing that line too.
        self.assertEqual(acesso.EXPORTACOES_POR_JANELA, 5)
        self.assertEqual(acesso.EXPORTACAO_JANELA_S, 3600)

    def test_eventos_lidos_pelo_indice_da_redacao(self):
        # X1: the events of the file are read from the newsroom's own window, by its index, never the whole table.
        plano = ' '.join(str(linha[-1]) for linha in self.banco(
            'EXPLAIN QUERY PLAN SELECT em, tipo, conta, por FROM eventos WHERE organizacao = ? AND (conta = ? OR por = ?)'
            ' AND em > ? ORDER BY n', self.a, 'c' * 16, 'c' * 16, '2026-01-01T00:00:00Z'))
        self.assertIn('eventos_por_organizacao', plano)

    def test_acessos_do_registro_entram_e_o_que_falha_fica_em_incompleto(self):
        # 4b-2b: the lines of the audit log the person caused, from the Platform's function, as it gives them.
        sessao, cid = self.nova()
        linhas = [{'em': '2026-11-23T10:00:00Z', 'evento': 'login_ok', 'resultado': 'ok', 'cliente': 'web', 'ip': '203.0.113.9'}]
        pedidos = []
        def acessos(root, conta):
            pedidos.append(conta)
            return linhas
        with patch.object(registro_acesso, 'acessos_da_conta', acessos, create=True), self.sem_modulos():
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual(pedidos, [cid])  # only the own account, from the session
        self.assertEqual((dados['acessos'], dados['incompleto']), (linhas, ['itens_criados']))
        for erro in (OSError('pasta ilegível'), ValueError('linha ilegível')):
            with patch.object(registro_acesso, 'acessos_da_conta', side_effect=erro, create=True), self.sem_modulos():
                status, _, corpo = self.exportar(sessao)
            dados = json.loads(corpo)
            self.assertEqual((status, dados['acessos'], dados['incompleto']), (200, None, ['itens_criados', 'registro_de_acesso']))

    def test_itens_criados_de_cada_modulo_so_da_propria_redacao(self):
        # 4b-2b: every module answers itens_da_conta(root, conta, casos); the junction asks with the cases of the own
        # newsroom and keeps only the four fields of an item of those cases, whatever a module sends.
        sessao, cid = self.nova()
        pedidos = []
        def itens(root, conta, casos):
            pedidos.append((conta, sorted(casos)))
            return [{'tipo': 'nota', 'caso': 'alpha', 'criado_em': '2026-11-20T10:00:00Z', 'id': 'E1', 'titulo': 'segredo'},
                    {'tipo': 'nota', 'caso': cenario.CASO_B, 'criado_em': '2026-11-21T10:00:00Z', 'id': 'E2'},
                    {'tipo': 'nota', 'caso': 'gama', 'criado_em': 7, 'id': 'E3'},
                    'lixo']
        falso = types.ModuleType('modulo_de_itens_falso')
        falso.itens_da_conta = itens
        with patch.dict(sys.modules, {'modulo_de_itens_falso': falso}), \
                patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_falso',)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                self.sem_criador(lambda root, casos, **mais: None), patch('sys.stderr') as log:
            dados = json.loads(self.exportar(sessao)[2])
        self.assertIn('3 item(ns) de modulo_de_itens_falso', ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args))
        limpo = types.ModuleType('modulo_de_itens_falso')
        limpo.itens_da_conta = lambda root, conta, casos: [
            {'tipo': 'nota', 'caso': 'alpha', 'criado_em': '2026-11-20T10:00:00Z', 'id': 'E1'}]
        with patch.dict(sys.modules, {'modulo_de_itens_falso': limpo}), \
                patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_falso',)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                self.sem_criador(lambda root, casos, **mais: None):
            self.assertEqual(json.loads(self.exportar(sessao)[2])['incompleto'], [])  # whole: every part in, none left out
        self.assertEqual(dados['itens_criados'], [{'tipo': 'nota', 'caso': 'alpha', 'criado_em': '2026-11-20T10:00:00Z', 'id': 'E1'}])
        # R3 of the review: three items were left out (another newsroom, no date, not a dict): never said whole
        self.assertEqual(dados['incompleto'], ['itens_criados'])
        (conta, casos), = pedidos
        self.assertEqual(conta, cid)
        self.assertNotIn(cenario.CASO_B, casos)  # never a case of the other newsroom
        self.assertTrue({'alpha', 'gama', 'delta'} <= set(casos))  # every case of the newsroom, not only the own ones
        # A module whose function does not exist yet, or that fails, leaves the code in `incompleto`.
        for modulo in (types.ModuleType('modulo_de_itens_falso'), falso):
            with patch.dict(sys.modules, {'modulo_de_itens_falso': modulo}), \
                    patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_falso',)), \
                    patch.object(falso, 'itens_da_conta', side_effect=OSError('ilegível')), \
                    patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                    self.sem_criador(lambda root, casos, **mais: None):
                dados = json.loads(self.exportar(sessao)[2])
            self.assertEqual((dados['itens_criados'], dados['incompleto']), (None, ['itens_criados']))

    def test_o_corte_no_teto_de_itens_e_dito_em_incompleto(self):
        # N2 of the Coruja on af8be03: past the ceiling the oldest items were left out and the file said it was whole.
        sessao, _ = self.nova()

        def exportar(quantos):
            falso = types.ModuleType('modulo_de_itens_falso')
            falso.itens_da_conta = lambda root, conta, casos: [
                {'tipo': 'nota', 'caso': 'alpha', 'criado_em': f'2026-11-{dia:02d}T10:00:00Z', 'id': f'E{dia}'}
                for dia in range(quantos, 0, -1)]  # the newest first: the order of the file is the junction's
            with patch.dict(sys.modules, {'modulo_de_itens_falso': falso}), \
                    patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_falso',)), \
                    patch.object(rotas_contas, 'MAX_ITENS_CRIADOS', 3), \
                    patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                    self.sem_criador(lambda root, casos, **mais: None), patch('sys.stderr') as log:
                dados = json.loads(self.exportar(sessao)[2])
            return dados, ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args)
        dados, escrito = exportar(5)
        self.assertEqual([item['id'] for item in dados['itens_criados']], ['E3', 'E4', 'E5'])  # the newest ones stay
        self.assertEqual(dados['incompleto'], ['itens_criados'])
        self.assertIn('2 item(ns) além do teto de 3', escrito)
        dados, escrito = exportar(3)  # at the ceiling nothing is left out, and nothing is said
        self.assertEqual(([item['id'] for item in dados['itens_criados']], dados['incompleto']), (['E1', 'E2', 'E3'], []))
        self.assertNotIn('além do teto', escrito)
        self.assertEqual(rotas_contas.MAX_ITENS_CRIADOS, 20000)  # the number the contract of accounts gives

    def test_parte_que_falha_de_qualquer_jeito_nao_derruba_o_arquivo(self):
        # B1 of the review: a KeyError in one module answered 400 with the exception's text and no file. Now each part
        # stands apart: the failing one is left out, said in `incompleto`, and the others still come in.
        sessao, cid = self.nova()
        quebrado, bom = types.ModuleType('modulo_quebrado'), types.ModuleType('modulo_bom')
        quebrado.itens_da_conta = lambda root, conta, casos: {}['SEGREDO-DO-ERRO']
        bom.itens_da_conta = lambda root, conta, casos: [
            {'tipo': 'nota', 'caso': 'alpha', 'criado_em': '2026-11-20T10:00:00Z', 'id': 'E1'}]
        def acessos_quebrados(root, conta):
            raise KeyError('SEGREDO-DO-REGISTRO')
        with patch.dict(sys.modules, {'modulo_quebrado': quebrado, 'modulo_bom': bom}), \
                patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_quebrado', 'modulo_bom')), \
                patch.object(registro_acesso, 'acessos_da_conta', acessos_quebrados, create=True), \
                patch('sys.stderr') as log:
            status, cabecalhos, corpo = self.exportar(sessao)
        self.assertEqual(status, 200, corpo[:300])
        self.assertTrue(cabecalhos['Content-Disposition'].startswith('attachment'))
        dados = json.loads(corpo)
        self.assertEqual(dados['itens_criados'], [{'tipo': 'nota', 'caso': 'alpha', 'criado_em': '2026-11-20T10:00:00Z', 'id': 'E1'}])
        self.assertIsNone(dados['acessos'])
        self.assertEqual(dados['incompleto'], ['itens_criados', 'registro_de_acesso'])
        self.assertNotIn(b'SEGREDO', corpo)  # never the exception's text to the person
        escrito = ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args)
        self.assertIn('KeyError', escrito)  # the server's log says which part and what kind of error
        self.assertNotIn('SEGREDO', escrito)
        # A module that does not even load, a conversations' function that fails, and a part that is not a list.
        def conversas_quebradas(root, casos, **mais):
            raise RuntimeError('SEGREDO')
        bom2 = types.ModuleType('modulo_bom')
        bom2.itens_da_conta = lambda root, conta, casos: []
        with patch.dict(sys.modules, {'modulo_bom': bom2}), \
                patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_bom',)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: 'não é lista', create=True), \
                self.sem_criador(conversas_quebradas), patch('sys.stderr'):
            status, _, corpo = self.exportar(sessao)
        self.assertEqual(status, 200)
        dados = json.loads(corpo)
        self.assertEqual((dados['acessos'], dados['incompleto']), (None, ['conversas_anteriores', 'registro_de_acesso']))
        with patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_que_nao_existe_xyz',)), \
                patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), patch('sys.stderr'):
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual((dados['itens_criados'], dados['incompleto']), (None, ['itens_criados']))

    @staticmethod
    def sem_criador(funcao):
        """`codex_apuracao.conversas_sem_criador` as the Platform's commit brings it (or None: not there yet). The export
        asks it with ``ilegiveis`` (7aa865e7), so a function in its place takes the keyword too."""
        import codex_apuracao
        return patch.object(codex_apuracao, 'conversas_sem_criador', funcao, create=True)

    def test_conversas_de_antes_do_criador_ficam_ditas_em_incompleto(self):
        # The conversations record who created them only from the version that brought it: the file says from when
        # its list of conversations is whole, and that the ones before are not in it.
        sessao, _ = self.nova()
        falso = types.ModuleType('modulo_de_itens_falso')
        falso.itens_da_conta = lambda root, conta, casos: []
        pedidos = []
        def sem_criador(root, casos, **mais):
            pedidos.append(sorted(casos))
            return '2026-11-24T09:00:00+00:00'
        casos = [(None, (False, None)), (sem_criador, (False, '2026-11-24T09:00:00+00:00')),
                 (lambda root, casos, **mais: None, (True, None)),
                 (lambda root, casos, **mais: (_ for _ in ()).throw(OSError()), (False, None))]
        for funcao, (inteiras, desde) in casos:
            with patch.dict(sys.modules, {'modulo_de_itens_falso': falso}), \
                    patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_falso',)), \
                    patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                    self.sem_criador(funcao):
                dados = json.loads(self.exportar(sessao)[2])
            self.assertEqual((dados['conversas_desde'], dados['incompleto']),
                             (desde, [] if inteiras else ['conversas_anteriores']), funcao)
        self.assertNotIn(cenario.CASO_B, pedidos[0])  # the same cases as the items: never of the other newsroom
        # Without the items, `itens_criados` already says it: the conversations are not asked.
        with patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                self.sem_criador(sem_criador), self.sem_modulos():
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual((dados['conversas_desde'], dados['incompleto']), (None, ['itens_criados']))

    def conversa_gravada(self, caso, *, criada_por, marca=True, zerada=False):
        """A conversation on disk, with or without its mark in the index by case; ``zerada``: what a power loss leaves, with
        no closing copy. It goes away with the test: the scenario is the class's."""
        import codex_apuracao
        from comum import escrever_json
        identificador = uuid.uuid4().hex
        pasta = self.root / 'conversas' / identificador
        self.addCleanup(shutil.rmtree, pasta, ignore_errors=True)
        escrever_json(pasta / 'conversa.json', {'id': identificador, 'caso': caso, 'criada_por': criada_por,
                                               'criada_em_utc': '2026-12-01T10:00:00+00:00'})
        if zerada:
            (pasta / 'conversa.json').write_bytes(b'\x00' * (pasta / 'conversa.json').stat().st_size)
        if marca:
            codex_apuracao.indexar_conversa(self.root, caso, identificador)
            self.addCleanup((self.root / 'conversas' / codex_apuracao.INDICE_POR_CASO / caso / identificador).unlink, True)
        return identificador

    def sem_o_indice_completo(self):
        """The index by case as before it was ever completed, for the old conversations to be read; put back afterwards."""
        import codex_apuracao
        completo = self.root / 'conversas' / codex_apuracao.INDICE_POR_CASO / '.completo'
        if completo.exists():
            completo.unlink()
            self.addCleanup(completo.touch)
        return completo

    def test_a_conversa_que_nao_se_le_fica_em_nao_incluidos_com_o_motivo_e_o_resto_sai(self):
        # The conversations' module gives the ones it cannot read apart (7aa865e7 of the Plataforma); before, one zeroed
        # conversation of the newsroom left every person's file without the conversations they created. The real modules.
        sessao, cid = self.nova()  # a reporter who takes part in alpha only
        completo = self.sem_o_indice_completo()
        boa = self.conversa_gravada('alpha', criada_por=cid)
        ruim = self.conversa_gravada('alpha', criada_por=cid, zerada=True)
        de_gama = self.conversa_gravada('gama', criada_por=cid, zerada=True)  # of the newsroom, in a case she is not in
        de_beta = self.conversa_gravada(cenario.CASO_B, criada_por=cid, zerada=True)  # of the other newsroom
        antiga = self.conversa_gravada('alpha', criada_por=cid, marca=False, zerada=True)  # says no case at all
        marcas = sorted(str(p) for p in completo.parent.rglob('*'))
        with patch('sys.stderr') as log:
            status, _, corpo = self.exportar(sessao)
        self.assertEqual(status, 200, corpo[:300])
        dados, texto = json.loads(corpo), corpo.decode('utf-8')
        self.assertIn({'tipo': 'conversa', 'caso': 'alpha', 'criado_em': '2026-12-01T10:00:00+00:00', 'id': boa},
                      dados['itens_criados'])  # the rest leaves
        self.assertEqual(dados['nao_incluidos'], [
            {'caso': 'alpha', 'conversa': ruim, 'motivo': 'conversa_ilegivel', 'texto': rotas_contas.CONVERSA_ILEGIVEL},
            {'motivo': 'conversa_ilegivel_fora_do_alcance', 'quantidade': 1, 'texto': rotas_contas.ILEGIVEIS_FORA_DO_ALCANCE},
            {'motivo': 'conversa_ilegivel_sem_apuracao', 'quantidade': 1, 'texto': rotas_contas.ILEGIVEIS_SEM_APURACAO}])
        # The file never says it is whole, and no part fell: every module answered, and the date the list of conversations
        # is whole from is still known (the scenario has one from before the creator was recorded).
        self.assertEqual(dados['incompleto'], ['conversas_anteriores', 'conversas_ilegiveis'])
        self.assertRegex(dados['conversas_desde'] or '', r'^2026-11-')
        for fora in (de_gama, de_beta, antiga):  # by id only where she takes part today; never the other newsroom's
            self.assertNotIn(fora, texto)
        self.assertEqual(dados['participacoes'], ['alpha'])
        self.assertNotIn('gama', json.dumps(dados['nao_incluidos']))
        self.sem_sentinela(corpo)
        escrito = ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args)
        self.assertIn('2 conversa(s) que não se lê(em) e 1 antiga(s) sem apuração ficaram de fora', escrito)
        for nomeada in (f'{ruim} (apuração alpha)', f'{de_gama} (apuração gama)'):  # for whoever operates: ids only
            self.assertIn(nomeada, escrito)
        self.assertNotIn(de_beta, escrito)
        self.assertEqual(sorted(str(p) for p in completo.parent.rglob('*')), marcas)  # only read: the index is as it was
        # The dono of the newsroom reaches every case of it: both by id. Never the other newsroom's.
        dados = json.loads(self.exportar(self.nova('dono')[0])[2])
        self.assertEqual([(f.get('caso'), f.get('conversa'), f['motivo'], f.get('quantidade')) for f in dados['nao_incluidos']],
                         [*sorted([('alpha', ruim, 'conversa_ilegivel', None), ('gama', de_gama, 'conversa_ilegivel', None)]),
                          (None, None, 'conversa_ilegivel_sem_apuracao', 1)])
        # In the trash, or deleted for good, it is no longer left out of anything.
        shutil.rmtree(self.root / 'conversas' / ruim)
        shutil.rmtree(self.root / 'conversas' / antiga)
        shutil.rmtree(self.root / 'conversas' / de_gama)
        dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual((dados['nao_incluidos'], 'conversas_ilegiveis' in dados['incompleto']), ([], False))

    def test_as_ilegiveis_das_duas_leituras_contam_uma_vez_e_so_entra_o_que_tem_forma(self):
        sessao, cid = self.nova()
        ruim, de_gama, de_beta = 'a' * 32, 'b' * 32, 'c' * 32
        pedidos = []

        def itens(root, conta, casos, *, ilegiveis=None):
            pedidos.append(('itens', ilegiveis))
            ilegiveis.update(conversas=[{'caso': 'alpha', 'id': ruim}, {'caso': 'alpha', 'id': ruim}, {'caso': 'gama', 'id': de_gama},
                                        {'caso': cenario.CASO_B, 'id': de_beta}, {'caso': 'alpha', 'id': '../fora'},
                                        {'caso': 'alpha'}, 'lixo', None], sem_apuracao=2)
            return []

        def sem_criador(root, casos, *, ilegiveis=None):
            pedidos.append(('datas', ilegiveis))
            ilegiveis.update(conversas=[{'caso': 'alpha', 'id': ruim}], sem_apuracao=3)
            return None
        falso = types.ModuleType('modulo_de_itens_falso')
        falso.itens_da_conta = itens
        outro = types.ModuleType('modulo_sem_conversas')
        outro.itens_da_conta = lambda root, conta, casos: []  # any other module is asked as always: three arguments

        @contextlib.contextmanager
        def exportando(funcao=sem_criador):
            with patch.dict(sys.modules, {'modulo_de_itens_falso': falso, 'modulo_sem_conversas': outro}), \
                    patch.object(rotas_contas, 'MODULOS_DE_ITENS', ('modulo_de_itens_falso', 'modulo_sem_conversas')), \
                    patch.object(rotas_contas, 'MODULO_DAS_CONVERSAS', 'modulo_de_itens_falso'), \
                    patch.object(registro_acesso, 'acessos_da_conta', lambda root, conta: [], create=True), \
                    self.sem_criador(funcao), patch('sys.stderr') as log:
                yield log
        with exportando():
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual(dados['nao_incluidos'], [
            {'caso': 'alpha', 'conversa': ruim, 'motivo': 'conversa_ilegivel', 'texto': rotas_contas.CONVERSA_ILEGIVEL},
            {'motivo': 'conversa_ilegivel_fora_do_alcance', 'quantidade': 1, 'texto': rotas_contas.ILEGIVEIS_FORA_DO_ALCANCE},
            {'motivo': 'conversa_ilegivel_sem_apuracao', 'quantidade': 3, 'texto': rotas_contas.ILEGIVEIS_SEM_APURACAO}])
        self.assertEqual(dados['incompleto'], ['conversas_ilegiveis'])
        self.assertNotIn(de_beta, json.dumps(dados))  # of the other newsroom: not even counted
        (_, dos_itens), (_, das_datas) = pedidos
        self.assertIsNot(dos_itens, das_datas)  # each call fills its own: the same ones are never counted twice
        # Without the reach (the store fails at that moment) nothing is named: only how many, and still never the other
        # newsroom's.
        with exportando(), patch.object(rotas_contas.acesso, 'alcance', side_effect=OSError('SEGREDO')):
            status, _, corpo = self.exportar(sessao)
        dados = json.loads(corpo)
        self.assertEqual((status, [(f['motivo'], f.get('quantidade')) for f in dados['nao_incluidos']]),
                         (200, [('conversa_ilegivel_fora_do_alcance', 2), ('conversa_ilegivel_sem_apuracao', 3)]))
        self.assertNotIn(b'SEGREDO', corpo)
        self.assertNotIn(ruim.encode(), corpo)
        # A conversations' function that fails for another reason is still the part that fails, with what was found.
        def quebrada(root, casos, *, ilegiveis=None):
            ilegiveis.update(conversas=[{'caso': 'alpha', 'id': ruim}], sem_apuracao=0)
            raise RuntimeError('SEGREDO')
        pedidos.clear()
        with exportando(quebrada):
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual(dados['incompleto'], ['conversas_anteriores', 'conversas_ilegiveis'])
        # With nothing that cannot be read, the field is there and empty, and the file is whole.
        falso.itens_da_conta = lambda root, conta, casos, *, ilegiveis=None: []
        with exportando(lambda root, casos, *, ilegiveis=None: None) as log:
            dados = json.loads(self.exportar(sessao)[2])
        self.assertEqual((dados['nao_incluidos'], dados['incompleto']), ([], []))
        self.assertNotIn('Exportação de dados', ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args))
        # The line of the log does not grow with the damage: twenty by id, the others by how many. The file has them all.
        muitas = [{'caso': 'alpha', 'id': f'{n:032x}'} for n in range(23)]
        falso.itens_da_conta = lambda root, conta, casos, *, ilegiveis=None: ilegiveis.update(conversas=muitas) or []
        with exportando(lambda root, casos, *, ilegiveis=None: None) as log:
            dados = json.loads(self.exportar(self.nova()[0])[2])
        escrito = ''.join(str(c.args[0]) for c in log.write.call_args_list if c.args)
        self.assertEqual([f['conversa'] for f in dados['nao_incluidos']], [f'{n:032x}' for n in range(23)])
        self.assertEqual((escrito.count('(apuração alpha)'), 'E outras 3.' in escrito), (20, True))

    @staticmethod
    def downloads(registrar):
        return [c for c in registrar.call_args_list if c.args[:2] == ('download', 'ok')]

    def test_o_download_fica_no_registro_de_acesso(self):
        sessao, _ = self.nova()
        with patch.object(acesso.registro_acesso, 'registrar', wraps=acesso.registro_acesso.registrar) as registrar:
            self.assertEqual(self.exportar(sessao)[0], 200)
            # The server audits after the body is written: the client may read it first. Wait, inside the patch.
            limite = time.monotonic() + 5
            while not self.downloads(registrar) and time.monotonic() < limite:
                time.sleep(0.02)
        downloads = self.downloads(registrar)
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0].kwargs.get('tipo'), 'exportacao')


if __name__ == '__main__':
    unittest.main()
