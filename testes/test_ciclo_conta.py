"""Ciclo de vida da conta (contrato de contas, seção 8.4): excluir a própria conta (``conta-excluir``, entrega 4b-3)
e as contas inativas da varredura diária (``acesso.manutencao``, entrega 4b-4).

O mesmo efeito de ``equipe-remover``: fica só o id, com a situação ``excluida``. A ordem é a combinada com o
Frontend: o nome digitado, depois o último dono, depois a senha; nome errado e exclusão impossível não gastam
tentativa. O sucesso encerra todas as sessões da conta e apaga os cookies da sessão e do aparelho. Nas saídas de
Contas, o autor excluído aparece como "Conta excluída" (``acesso.nome_publico``).

Inativas: 180 dias sem entrar geram um aviso por e-mail, que só conta quando o transporte ``smtp`` o entregou; 30 dias
depois do aviso, sem entrada nova, a conta é desativada, nunca o último dono ativo. Conta criada que nunca teve senha,
com a ativação vencida, é excluída; a que espera uma recuperação, não. Sem modelo e sem rede (o ``smtp`` é falso).
"""
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import smtplib
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acesso
import apagamento
import cadastrar_documentos as cadastro
import cenario_redacoes as cenario
from cenario_redacoes import SENHA
from comum import escrever_json, ler_json
import correio
from criar_caso import criar_caso
import exemplo
import lixeira
import rotas_contas
import test_acesso  # module import: its TestCases are not collected again here


class ExcluirTest(cenario.DuasRedacoes):
    _n = 0

    def nova(self, papel='reporter', redacao=None, nome=None):
        ExcluirTest._n += 1
        login = f'pessoa.exclui{ExcluirTest._n}'
        cid = self.conta(nome or f'Pessoa Exclui {ExcluirTest._n}', login, papel,
                         casos=[] if redacao else ['alpha'], redacao=redacao)
        acesso.limpar_limites()  # the per-address ceiling of sign-ins: this class signs in many times a minute
        return self._entrar(login), cid, login

    def excluir(self, sessao, dados):
        """(status, body, the Set-Cookie headers, every one of them)."""
        cookie, csrf = sessao
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            con.request('POST', '/api/conta-excluir', json.dumps(dados), {
                'Host': 'vlado.test', 'Content-Type': 'application/json', 'Cookie': cookie, 'X-Session-Token': csrf,
                'Origin': cenario.ORIGEM})
            resposta = con.getresponse()
            return resposta.status, json.loads(resposta.read() or b'{}'), resposta.msg.get_all('Set-Cookie') or []
        finally:
            con.close()

    def banco(self, sql, *args):
        con = sqlite3.connect(acesso.caminho_bd(self.root))
        con.row_factory = sqlite3.Row
        try:
            return [dict(linha) for linha in con.execute(sql, args)]
        finally:
            con.close()

    def tentativas(self, cid):
        return self.banco('SELECT * FROM tentativas WHERE chave = ?', acesso.CHAVE_CONFIRMACAO + cid)

    def test_exclui_encerra_tudo_e_fica_so_o_id(self):
        sessao, cid, login = self.nova(nome='Pessoa Que Sai')
        outra = self._entrar(login)  # a second browser of the same person
        self.assertEqual(self.post('dono', 'caso-participantes', {'caso': 'alpha'})[0], 200)
        status, corpo, cookies = self.excluir(sessao, {'nome': '  pessoa que SAI ', 'senha': SENHA})
        self.assertEqual((status, corpo), (200, {'estado': 'conta_excluida'}))
        self.assertEqual(sorted(c.split('=', 1)[0] for c in cookies), ['vlado_aparelho', 'vlado_sessao'])
        for cookie in cookies:
            self.assertRegex(cookie, r'^vlado_\w+=; ')
            self.assertIn('Max-Age=0', cookie)
            self.assertIn('Secure', cookie)
        for qual in (sessao, outra):  # every session of the account ended
            self.assertEqual(self.get(qual, '/api/sessao')[0], 401)
        conta = self.banco('SELECT * FROM contas WHERE id = ?', cid)[0]
        self.assertEqual((conta['nome'], conta['login'], conta['email'], conta['senha_hash'], conta['ativa']),
                         ('', None, None, None, 0))
        self.assertTrue(conta['excluida_em'])
        for tabela in ('sessoes', 'participacoes', 'aparelhos', 'fatores', 'codigos_reserva', 'links', 'entradas'):
            self.assertEqual(self.banco(f'SELECT * FROM {tabela} WHERE conta = ?', cid), [], tabela)
        status, _, _ = self.pedir('POST', '/api/entrar', json.dumps({'login': login, 'senha': SENHA}), {
            'Content-Type': 'application/json', 'Origin': cenario.ORIGEM})
        self.assertNotEqual(status, 200)
        # The newsroom's activity: the deletion, by the person, both shown as "Conta excluída" (decision 10).
        eventos = self.post('dono', 'equipe-atividade', {})[1]['eventos']
        evento = next(e for e in eventos if e['tipo'] == 'conta_excluida' and e['conta'] == cid)
        self.assertEqual((evento['por'], evento['conta_nome'], evento['por_nome']), (cid, 'Conta excluída', 'Conta excluída'))
        self.assertNotIn(cid, [p['id'] for p in self.post('dono', 'caso-participantes', {'caso': 'alpha'})[1]['participantes']])

    def test_nome_errado_vem_antes_e_nao_conta_como_senha_errada(self):
        sessao, cid, _ = self.nova(nome='Nome Certo')
        for nome in (None, '', 'Nome Errado', 'Nome  Certo', 7, 'Nome Certo' * 50):
            with self.subTest(nome=nome):
                dados = {'senha': 'senha-errada'} if nome is None else {'nome': nome, 'senha': 'senha-errada'}
                status, corpo, cookies = self.excluir(sessao, dados)
                self.assertEqual((status, corpo.get('codigo')), (400, 'nome_confirmacao_divergente'))
                self.assertEqual(cookies, [])
        self.assertEqual(self.tentativas(cid), [])
        for _ in range(4):  # four wrong passwords: one short of the block, so the names never counted
            self.assertEqual(self.excluir(sessao, {'nome': 'Nome Certo', 'senha': 'senha-errada'})[1]['codigo'],
                             'senha_atual_incorreta')
        self.assertEqual(self.excluir(sessao, {'nome': 'Nome Certo', 'senha': SENHA})[0], 200)

    def test_senha_ausente_errada_e_bloqueio(self):
        sessao, cid, _ = self.nova(nome='Pessoa Senha')
        status, corpo, _ = self.excluir(sessao, {'nome': 'Pessoa Senha'})
        self.assertEqual((status, corpo.get('codigo')), (403, 'senha_necessaria'))
        for _ in range(5):
            status, corpo, _ = self.excluir(sessao, {'nome': 'Pessoa Senha', 'senha': 'senha-errada'})
            self.assertEqual((status, corpo.get('codigo')), (403, 'senha_atual_incorreta'))
        status, corpo, _ = self.excluir(sessao, {'nome': 'Pessoa Senha', 'senha': SENHA})
        self.assertEqual((status, corpo.get('codigo')), (429, 'bloqueado'))
        self.assertIsNone(self.banco('SELECT excluida_em FROM contas WHERE id = ?', cid)[0]['excluida_em'])
        self.assertEqual(self.post(sessao, 'conta-excluir', {'nome': 'Pessoa Senha', 'senha': SENHA, 'conta': cid})[0], 400)

    def test_o_ultimo_dono_nao_se_exclui_e_nao_gasta_tentativa(self):
        redacao = acesso.criar_redacao(self.root, 'Redação Solitária')['id']
        sessao, cid, _ = self.nova('dono', redacao=redacao, nome='Dona Sozinha')
        for senha in ('senha-errada', SENHA, None):
            dados = {'nome': 'Dona Sozinha', **({'senha': senha} if senha else {})}
            status, corpo, _ = self.excluir(sessao, dados)
            self.assertEqual((status, corpo.get('codigo')), (400, 'ultimo_dono'), senha)
        self.assertEqual(self.tentativas(cid), [])
        # With a second active dono, the first one leaves.
        self.nova('dono', redacao=redacao, nome='Dona Que Fica')
        self.assertEqual(self.excluir(sessao, {'nome': 'Dona Sozinha', 'senha': SENHA})[0], 200)

    def test_com_termos_pendentes_sai_e_o_aceite_fica_sem_ip(self):
        sessao, cid, _ = self.nova('editor', nome='Editora Termos')
        with patch.dict(os.environ, {'VLADO_TERMOS_VERSAO': 'v-um', 'VLADO_TERMOS_ENDERECO': 'https://vlado.test/termos'}):
            self.assertEqual(self.post(sessao, 'conta-termos-aceitar', {'versao': 'v-um'})[0], 200)
        self.assertTrue(self.banco('SELECT ip FROM termos_aceites WHERE conta = ?', cid)[0]['ip'])
        with patch.dict(os.environ, {'VLADO_TERMOS_VERSAO': 'v-dois', 'VLADO_TERMOS_ENDERECO': 'https://vlado.test/termos'}):
            self.assertEqual(self.get(sessao, '/api/sessao')[1]['pendencias'], ['termos'])
            self.assertEqual(self.excluir(sessao, {'nome': 'Editora Termos', 'senha': SENHA})[0], 200)  # ressalva B2
        aceites = self.banco('SELECT versao, aceito_em, ip FROM termos_aceites WHERE conta = ?', cid)
        self.assertEqual([(a['versao'], a['ip']) for a in aceites], [('v-um', None)])  # P41 (b): id, version, date
        self.assertTrue(aceites[0]['aceito_em'])

    def test_com_o_fator_pendente_nao_sai(self):
        sessao, cid, _ = self.nova('editor', nome='Editor Sem Fator')
        acesso.remover_fator(self.root, cid, SENHA)
        status, corpo, cookies = self.excluir(sessao, {'nome': 'Editor Sem Fator', 'senha': SENHA})
        self.assertEqual((status, corpo.get('codigo'), cookies), (403, 'pendencia_de_conta', []))
        self.assertIsNone(self.banco('SELECT excluida_em FROM contas WHERE id = ?', cid)[0]['excluida_em'])

    # --- the account's example goes with it, through the conversations manager (lot of the accounts, 04/12/2026) ----------

    def exemplo_de(self, cid, estado='pronto'):
        """An example of ``cid`` as the deletion sees one: a small case with an example's id, the mark that names the account,
        the register (origin ``exemplo``) and one conversation, in the manager's memory. Not the package: setting it up
        takes 17 s through the route, and nothing here reads what is inside. ``estado`` is the conversation's; one being
        answered records the account, as a question does, and has its thread open."""
        caso = exemplo.novo_id()
        fonte = self.root / f'{caso}.txt'
        fonte.write_text('Exemplo sintético. Valor 789.\n', encoding='utf-8')
        self.addCleanup(fonte.unlink, True)
        criar_caso(self.root, caso, 'Exemplo sintético', [fonte], 'sinteticos')
        escrever_json(self.root / 'casos' / caso / exemplo.MARCA, {'esquema': 1, 'conta': cid, 'versao_pacote': None,
                                                                 'pacote_sha256': None})
        acesso.registrar_exemplo(self.root, caso, cid)
        conversa = self._conversa(caso, None)
        self.manager.eventos(conversa)  # read once: it is in the manager's memory from now on
        self.addCleanup(self.manager.contexts.pop, conversa, None)
        self.addCleanup(self.manager.loaded.discard, conversa)
        if estado != 'pronto':
            with self.manager.lock:
                self.manager.contexts[conversa]['meta'].update(estado=estado, conta=cid)
                self.manager.loaded.add(conversa)
        return caso, conversa

    def do_exemplo(self, caso, conversa):
        """What is on disk of the example: every file of its case and of its conversation, with the size."""
        return sorted((str(arquivo.relative_to(self.root)), arquivo.stat().st_size)
                      for pasta in (self.root / 'casos' / caso, self.root / 'conversas' / conversa)
                      for arquivo in pasta.rglob('*') if arquivo.is_file())

    def sem_o_exemplo(self, caso, conversa):
        """Nothing of the example is left: the files, the conversation on disk and in the manager's memory, the catalog and
        the trash."""
        self.assertFalse((self.root / 'casos' / caso).exists())
        self.assertFalse((self.root / 'conversas' / conversa).exists())
        self.assertNotIn(conversa, self.manager.contexts)
        self.assertNotIn(conversa, self.manager.loaded)
        self.assertNotIn(caso, [c['id'] for c in ler_json(self.root / 'casos/catalogo.json')['casos']])
        self.assertEqual([item for item in lixeira.registros(self.root) if item['caso'] == caso], [])

    def test_o_exemplo_sai_com_a_conta_pelo_gerenciador_depois_de_parar_e_esperar(self):
        """R1 of the Coruja on the Prumo's conversa-memoria: the account's deletion took the example's files without the
        conversations manager, and stopped what the account had running only afterwards: the example's conversation stayed
        alive in the manager's memory, and one being answered went on over what was deleted. Now the stop comes first, what
        runs in the example is waited for, and the deletion goes through the manager."""
        sessao, cid, _ = self.nova(nome='Pessoa Com Exemplo')
        caso, conversa = self.exemplo_de(cid, 'executando')
        outra = self._conversa('alpha', None)  # and one of a real case, being answered to her too
        self.addCleanup(shutil.rmtree, self.root / 'conversas' / outra, True)
        self.manager.eventos(outra)
        self.addCleanup(self.manager.contexts.pop, outra, None)
        with self.manager.lock:
            self.manager.contexts[outra]['meta'].update(estado='executando', conta=cid)
        exemplo.anotar(self.root, cid, tour='visto')
        parar, pedidos = self.manager.cancelar, []

        def acabar(identificador):
            with self.manager.lock:
                ctx = self.manager.contexts.get(identificador)
                if ctx:
                    ctx['meta']['estado'] = 'cancelado'

        def cancelar(identificador, *args, **kwargs):
            # As a turn that is interrupted: the stop is asked, and the conversation ends a moment later.
            resposta = parar(identificador, *args, **kwargs)
            pedidos.append((identificador, self.manager.contexts[identificador]['meta']['estado'],
                            (self.root / 'casos' / caso).is_dir()))
            depois = threading.Timer(0.4, acabar, args=(identificador,))
            self.addCleanup(depois.join)
            depois.start()
            return resposta
        with patch.object(self.manager, 'cancelar', cancelar), self.assertNoLogs('vlado.acesso', level='ERROR'):
            inicio = time.monotonic()
            status, corpo, _ = self.excluir(sessao, {'nome': 'Pessoa Com Exemplo', 'senha': SENHA})
            levou = time.monotonic() - inicio
        self.assertEqual((status, corpo), (200, {'estado': 'conta_excluida'}))
        # Stopped, once each, with the example's files still there: also what she had running in a real case, which
        # used to be stopped only after the files were gone.
        self.assertEqual(sorted(pedidos), sorted([(conversa, 'cancelando', True), (outra, 'cancelando', True)]))
        # ...and waited for, no longer than it took (the timer and the clock of the test do not tick together: a margin).
        self.assertTrue(0.3 <= levou < rotas_contas.ESPERA_DO_EXEMPLO_S, levou)
        self.sem_o_exemplo(caso, conversa)
        self.assertEqual(acesso.exemplos_da_conta(self.root, cid), [])
        self.assertIsNone(exemplo.estado_da_conta(self.root, cid)['tour'])  # the first-use state went too

    def test_remover_a_pessoa_tambem_leva_o_exemplo_dela_pelo_gerenciador(self):
        _, cid, _ = self.nova()
        caso, conversa = self.exemplo_de(cid)  # a conversation that is not running: only in the manager's memory
        with self.assertNoLogs('vlado.acesso', level='ERROR'):
            status, corpo, _ = self.post('dono', 'equipe-remover', {'conta': cid, 'senha': SENHA})
        self.assertEqual((status, corpo.get('conta', {}).get('situacao')), (200, 'excluida'), corpo)
        self.sem_o_exemplo(caso, conversa)

    def test_o_exemplo_que_nao_para_fica_inteiro_fora_da_lixeira_e_o_guia_diz_como_tirar(self):
        """The declared limit (the Maestro, 04/12/2026): the account always goes. An example whose conversation does not end
        in the time given stays whole on disk and out of the trash, the log names it and the account, and nothing removes it
        later by itself: the guide of who operates the Mesa says how to find it and gives the command, run here as written."""
        sessao, cid, _ = self.nova(nome='Pessoa Que Nao Para')
        caso, conversa = self.exemplo_de(cid, 'executando')
        exemplo.anotar(self.root, cid, tour='visto')
        inteiro = self.do_exemplo(caso, conversa)
        with patch.object(rotas_contas, 'ESPERA_DO_EXEMPLO_S', 0.3), self.assertLogs('vlado.acesso', level='ERROR') as log:
            inicio = time.monotonic()
            status, corpo, _ = self.excluir(sessao, {'nome': 'Pessoa Que Nao Para', 'senha': SENHA})
            levou = time.monotonic() - inicio
        self.assertEqual((status, corpo), (200, {'estado': 'conta_excluida'}))
        self.assertTrue(self.banco('SELECT excluida_em FROM contas WHERE id = ?', cid)[0]['excluida_em'])
        self.assertGreaterEqual(levou, 0.3)
        # One line, with the error by its type and place and no traceback under it (never the path of a refused file):
        # here the deletion's own refusal, for the conversation that still runs.
        (registro,) = log.records
        antes, depois = (acesso.EXEMPLO_FICOU % (caso, cid, '\n')).split('\n')
        self.assertRegex(registro.getMessage(), '^' + re.escape(antes) + r'ValueError em apagamento\.py:\d+' + re.escape(depois) + '$')
        self.assertIsNone(registro.exc_info)
        self.assertEqual(log.output, ['ERROR:vlado.acesso:' + registro.getMessage()])
        # The stop was asked and the conversation did not end: nothing of the example moved, and it is not in the trash.
        self.assertEqual(self.manager.contexts[conversa]['meta']['estado'], 'cancelando')
        agora = self.do_exemplo(caso, conversa)  # the stop wrote the conversation's state; nothing else changed
        self.assertEqual([par for par in agora if par[0].startswith('casos')], [par for par in inteiro if par[0].startswith('casos')])
        self.assertEqual([nome for nome, _ in agora if nome.endswith('conversa.json')],
                         [nome for nome, _ in inteiro if nome.endswith('conversa.json')])
        self.assertIsNotNone(exemplo.marca(self.root, caso))
        self.assertFalse(lixeira.excluido(self.root, caso))
        self.assertNotIn(caso, acesso.alcance(self.root, self.ids['dono'])[0])  # nobody reaches it
        self.assertIsNone(exemplo.estado_da_conta(self.root, cid)['tour'])  # the first-use state went all the same
        # The guide: the line to look for, and the command. The restart it asks for first is done here by hand.
        guia = (RAIZ / 'deploy' / 'MONITORAMENTO.md').read_text(encoding='utf-8')
        fixo = 'ficou no disco: os arquivos não foram apagados'
        self.assertIn(fixo, acesso.EXEMPLO_FICOU)
        self.assertIn(fixo, guia)
        comando, = re.findall(r'python -c "([^"\n]+)" /app exemplo_', guia)
        with self.manager.lock:
            self.manager.contexts.pop(conversa)
            self.manager.loaded.discard(conversa)
        feito = subprocess.run([sys.executable, '-X', 'utf8', '-c', comando, str(self.root), caso], cwd=RAIZ,
                               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
        self.assertEqual((feito.returncode, feito.stdout.strip()), (0, 'apagado'), feito.stderr[-800:])
        self.sem_o_exemplo(caso, conversa)

    def test_a_remocao_recusada_devolve_o_exemplo_da_lixeira(self):
        """Item (d) of the queue fix, measured (the Maestro, 04/12/2026): with a conversation of the example being answered,
        "Remover o exemplo" is refused, and the example stayed in the trash, where its own owner neither opens it nor takes
        it back, until the next click. Refused before anything moved, it is now as it was."""
        _, cid, _ = self.nova()
        caso, conversa = self.exemplo_de(cid, 'executando')
        inteiro = self.do_exemplo(caso, conversa)

        def remover():
            exemplo.apagar_arquivos(self.root, caso, quem='teste', gerenciador=self.manager)

        def como_estava():
            self.assertFalse(lixeira.excluido(self.root, caso))
            self.assertEqual(self.do_exemplo(caso, conversa), inteiro)
        with self.assertRaisesRegex(ValueError, 'Há uma execução em andamento'):
            remover()
        como_estava()
        # A tool call still in course after its turn ended: the same.
        with self.manager.lock:
            self.manager.contexts[conversa]['meta']['estado'] = 'cancelado'
        with self.manager._em_ferramenta(caso, conversa), \
                self.assertRaisesRegex(ValueError, re.escape(apagamento.FERRAMENTA_EM_CURSO[:60])):
            remover()
        como_estava()
        # The reach is asked through the consult of the deletion window (lixeira.alcance): its refusal is the one raised.
        with patch.object(lixeira, 'alcance', side_effect=ValueError('recusa da janela')), \
                self.assertRaisesRegex(ValueError, 'recusa da janela'):
            remover()
        como_estava()
        # Left halfway (a part that neither moved nor came back: the manifest waits for the next start), the trash keeps
        # the example, as the deletion left it: taking it back now would hide that a deletion is to be settled.
        with patch.object(apagamento, '_renomear', side_effect=OSError('preso')), \
                patch.object(apagamento, '_desfazer', side_effect=OSError('preso')), self.assertLogs('vlado.apagamento'), \
                self.assertRaisesRegex(ValueError, re.escape(apagamento.VOLTA_NA_PARTIDA[:40])):
            remover()
        self.assertTrue(lixeira.excluido(self.root, caso))
        self.assertEqual(self.do_exemplo(caso, conversa), inteiro)
        apagamento.retomar_na_partida(self.root)  # the next start settles it: nothing had moved
        with self.manager.lock, cadastro._trava(self.root):
            for item in lixeira.ativos(self.root):
                if item['caso'] == caso:
                    lixeira.restaurar(self.root, item['id'])
        como_estava()
        # And with nothing in the way it goes, the conversation out of the manager's memory with the files.
        remover()
        self.sem_o_exemplo(caso, conversa)


class PararExemplosTest(unittest.TestCase):
    """``rotas_contas.parar_exemplos_e_esperar``: what the deletion of an account does before it takes the files of its
    examples. With a manager made by hand: the lock, the contexts and the tool calls in course, as the real one has them."""

    class Gerenciador:
        def __init__(self, **contextos):
            self.lock = threading.RLock()
            self.contexts = {identificador: {'meta': {'caso': caso, 'estado': estado}, 'busy': ocupado}
                             for identificador, (caso, estado, ocupado) in contextos.items()}
            self.ferramentas, self.cancelados, self.recusa = {}, [], None

        def cancelar(self, identificador):
            self.cancelados.append(identificador)
            if self.recusa:
                raise self.recusa
            self.contexts[identificador]['meta']['estado'] = 'cancelando'

        def ferramentas_em_curso(self, caso=None, conversa=None):
            return [{'caso': c, 'conversa': i, 'segundos': 0} for (c, i), n in self.ferramentas.items() if n and c == caso]

        def depois(self, caso_de_teste, segundos, funcao):
            linha = threading.Timer(segundos, funcao)
            caso_de_teste.addCleanup(linha.join)
            linha.start()

    def medir(self, gerenciador, casos, espera=None):
        inicio = time.monotonic()
        resposta = rotas_contas.parar_exemplos_e_esperar(gerenciador, casos, espera)
        return resposta, time.monotonic() - inicio

    def test_nada_em_curso_nao_espera_e_so_para_o_que_e_do_exemplo(self):
        g = self.Gerenciador(parada=('ex', 'concluido', False), outra=('alpha', 'executando', True))
        resposta, levou = self.medir(g, ['ex'])
        self.assertEqual((resposta, g.cancelados), (True, []))  # a conversation of another case is not touched, nor waited for
        self.assertLess(levou, 0.3)
        self.assertEqual(self.medir(self.Gerenciador(), [])[0], True)  # no example at all

    def test_para_o_que_roda_e_espera_acabar(self):
        for estado in sorted(rotas_contas.ATIVOS_CONVERSA):
            with self.subTest(estado=estado):
                g = self.Gerenciador(c1=('ex', estado, True), c2=('ex', 'concluido', False), c3=('alpha', estado, True))

                def acabar(g=g):
                    with g.lock:
                        g.contexts['c1'].update(busy=False)
                        g.contexts['c1']['meta']['estado'] = 'cancelado'
                g.depois(self, 0.3, acabar)
                resposta, levou = self.medir(g, ('ex',))
                self.assertEqual((resposta, g.cancelados), (True, ['c1']))
                self.assertTrue(0.2 <= levou < 3, levou)  # it ends at 0.3 s, by a timer: a margin

    def test_espera_a_que_ja_estava_sendo_parada_a_ocupada_e_a_consulta_em_curso(self):
        # Being stopped already (nothing more to ask), busy with no active state, and a tool call that goes on after its turn.
        for nome, contexto, ferramenta in (('cancelando', ('ex', 'cancelando', False), None),
                                           ('ocupada', ('ex', 'concluido', True), None),
                                           ('consulta', ('ex', 'concluido', False), ('ex', 'c1'))):
            with self.subTest(nome):
                g = self.Gerenciador(c1=contexto)
                if ferramenta:
                    g.ferramentas[ferramenta] = [1.0]

                def acabar(g=g):
                    with g.lock:
                        g.contexts['c1'].update(busy=False)
                        g.contexts['c1']['meta']['estado'] = 'concluido'
                        g.ferramentas.clear()
                g.depois(self, 0.3, acabar)
                resposta, levou = self.medir(g, ['ex'])
                self.assertEqual((resposta, g.cancelados), (True, []))
                self.assertTrue(0.2 <= levou < 3, levou)

    def test_o_que_nao_acaba_e_esperado_so_ate_o_teto(self):
        g = self.Gerenciador(c1=('ex', 'executando', True))
        resposta, levou = self.medir(g, ['ex'], 0.3)
        self.assertEqual((resposta, g.cancelados, g.contexts['c1']['meta']['estado']), (False, ['c1'], 'cancelando'))
        self.assertTrue(0.3 <= levou < 3, levou)
        self.assertEqual(rotas_contas.ESPERA_DO_EXEMPLO_S, 10)  # the ceiling of the request that deletes an account
        with patch.object(rotas_contas, 'ESPERA_DO_EXEMPLO_S', 0.2):  # read at each call: the default of ``espera``
            self.assertTrue(0.2 <= self.medir(g, ['ex'])[1] < 3)

    def test_a_conversa_que_ja_acabou_ou_saiu_nao_derruba_a_exclusao(self):
        for recusa in (ValueError('já acabou'), KeyError('saiu'), OSError('disco')):
            with self.subTest(recusa=type(recusa).__name__):
                g = self.Gerenciador(c1=('ex', 'executando', False))
                g.recusa = recusa
                self.assertEqual((self.medir(g, ['ex'], 0.1)[0], g.cancelados), (False, ['c1']))


class NomePublicoTest(cenario.DuasRedacoes):
    def test_nome_conta_excluida_e_nada_de_outra_redacao(self):
        dono, dono_b = self.ids['dono'], self.ids['dono_b']
        cid = self.conta('Pessoa Removida', 'pessoa.removida', 'reporter', ['alpha'])
        acesso.remover(self.root, cid, dono, self.a, SENHA)
        self.assertEqual(acesso.nome_publico(self.root, dono, self.a), 'Dona Alfa')
        self.assertEqual(acesso.nome_publico(self.root, cid, self.a), acesso.CONTA_EXCLUIDA)
        self.assertEqual(acesso.CONTA_EXCLUIDA, 'Conta excluída')
        for sem_redacao in ((), (None,), ('',)):  # Y1 of the review: who forgets the newsroom gets an error, no names
            with self.assertRaises(TypeError if not sem_redacao else ValueError):
                acesso.nome_publico(self.root, dono, *sem_redacao)
            with self.assertRaises(TypeError if not sem_redacao else ValueError):
                acesso.nomes_publicos(self.root, [dono, dono_b], *sem_redacao)
        self.assertIsNone(acesso.nome_publico(self.root, dono_b, self.a))  # never a name of the other newsroom
        self.assertIsNone(acesso.nome_publico(self.root, cid, self.b))
        for valor in ('manutencao', 'admin', None, 7, 'f' * 16):
            self.assertIsNone(acesso.nome_publico(self.root, valor, self.a), valor)
        self.assertEqual(acesso.nomes_publicos(self.root, [dono, cid, dono_b, 'operador'], self.a),
                         {dono: 'Dona Alfa', cid: 'Conta excluída'})


class InativasTest(test_acesso.DuasRedacoes):
    def setUp(self):
        super().setUp()
        self.enviadas = []
        enviar = patch.object(correio, '_smtp', side_effect=lambda para, assunto, corpo: self.enviadas.append(
            (para, assunto, corpo)))
        enviar.start()
        self.addCleanup(enviar.stop)

    def inativa(self, cid, dias=acesso.INATIVIDADE_DIAS, email=True):
        momento = acesso._iso(acesso.agora() - acesso.timedelta(days=dias, minutes=1))
        self.gravar('UPDATE contas SET ultimo_acesso = ?, email = ? WHERE id = ?', momento,
                    f'{cid}@exemplo.test' if email else None, cid)

    def conta(self, cid):
        return self.linhas('SELECT * FROM contas WHERE id = ?', cid)[0]

    def varrer(self, transporte='smtp', **delta):
        with correio.usar(transporte):
            if not delta:
                return acesso.manutencao(self.root)
            with self.depois(**delta):
                return acesso.manutencao(self.root)

    def test_aviso_entregue_e_desativacao_trinta_dias_depois(self):
        sid = acesso.entrar(self.root, 'rep.a', test_acesso.SENHA)[0]
        self.inativa(self.rep_a)
        self.inativa(self.dono_a, dias=acesso.INATIVIDADE_DIAS - 2)  # not yet
        resultado = self.varrer()
        self.assertEqual((resultado['contas_avisadas'], resultado['para_o_operador']), (1, []))
        (para, assunto, corpo), = self.enviadas
        self.assertEqual(para, f'{self.rep_a}@exemplo.test')
        self.assertIn('há mais de 180 dias', corpo)
        self.assertIn('por mais 30 dias, poderá ser desativada', corpo)  # Z2: with two donos, one of them is not
        self.assertIn('A única conta de dono ativa de uma redação nunca é desativada', corpo)
        self.assertNotIn('http', assunto + corpo)  # no link: the message never carries where to type the password
        self.assertTrue(self.conta(self.rep_a)['aviso_inatividade_em'])
        self.assertEqual(self.varrer()['contas_avisadas'], 0)  # warned once
        self.assertEqual(len(self.enviadas), 1)
        self.assertEqual(self.varrer(days=acesso.DESATIVACAO_DIAS - 1)['contas_desativadas'], 0)
        self.assertEqual(self.varrer(days=acesso.DESATIVACAO_DIAS, minutes=1)['contas_desativadas'], 1)
        conta = self.conta(self.rep_a)
        self.assertEqual((conta['ativa'], conta['excluida_em']), (0, None))  # deactivated, not deleted
        self.assertIsNone(acesso.sessao(self.root, sid))
        evento = self.linhas("SELECT * FROM eventos WHERE tipo = 'conta_desativada_por_inatividade'")
        self.assertEqual([(e['conta'], e['por'], e['organizacao']) for e in evento], [(self.rep_a, 'manutencao', self.a)])
        self.assertIsNone(self.linhas("SELECT responsavel FROM casos WHERE caso = 'caso_a'")[0]['responsavel'])
        # The dono reactivates it, and the count starts again: the next sweep does not deactivate it at once.
        acesso.reativar(self.root, self.rep_a, por=self.dono_a, organizacao=self.a)
        self.assertEqual(self.varrer(days=acesso.DESATIVACAO_DIAS, minutes=2)['contas_desativadas'], 0)
        self.assertEqual(self.conta(self.rep_a)['ativa'], 1)

    def test_entrar_de_novo_zera_tudo(self):
        self.inativa(self.rep_a)
        self.assertEqual(self.varrer()['contas_avisadas'], 1)
        acesso.entrar(self.root, 'rep.a', test_acesso.SENHA)
        conta = self.conta(self.rep_a)
        self.assertIsNone(conta['aviso_inatividade_em'])
        self.assertGreater(conta['ultimo_acesso'], acesso._iso(acesso.agora() - acesso.timedelta(minutes=1)))
        resultado = self.varrer(days=acesso.DESATIVACAO_DIAS + 1)
        self.assertEqual((resultado['contas_desativadas'], resultado['contas_avisadas']), (0, 0))

    def test_sem_smtp_sem_email_ou_com_falha_nada_conta_e_vai_ao_operador(self):
        self.inativa(self.rep_a)
        self.inativa(self.rep_b, email=False)
        for transporte in ('tela', 'simulado'):  # observation F1: the simulated one delivers only in memory
            resultado = self.varrer(transporte)
            self.assertEqual(resultado['contas_avisadas'], 0, transporte)
            self.assertCountEqual(resultado['para_o_operador'], [
                {'conta': self.rep_a, 'redacao': self.a, 'motivo': 'sem_envio'},
                {'conta': self.rep_b, 'redacao': self.b, 'motivo': 'sem_email'}])
        with patch.object(correio, '_smtp', side_effect=smtplib.SMTPException('recusado')):
            resultado = self.varrer()
        self.assertEqual(resultado['contas_avisadas'], 0)
        self.assertIn({'conta': self.rep_a, 'redacao': self.a, 'motivo': 'envio_falhou'}, resultado['para_o_operador'])
        for cid in (self.rep_a, self.rep_b):
            self.assertIsNone(self.conta(cid)['aviso_inatividade_em'])
        # Never warned, never deactivated: not even a year later.
        resultado = self.varrer('tela', days=400)
        self.assertEqual(resultado['contas_desativadas'], 0)
        self.assertEqual(self.conta(self.rep_a)['ativa'], 1)
        self.assertNotIn('Rep A', json.dumps(resultado))  # the operator's list: ids and reasons only
        self.assertNotIn('@', json.dumps(resultado))

    def test_servidor_de_email_fora_do_ar_nao_e_tentado_sem_fim(self):
        pessoas = [self.pessoa(f'Pessoa {n}', f'pessoa.{n}', 'reporter', self.a) for n in range(5)]
        for cid in pessoas:
            self.inativa(cid)
        with patch.object(correio, '_smtp', side_effect=OSError('sem rede')) as smtp:
            resultado = self.varrer()
        self.assertEqual(smtp.call_count, acesso.FALHAS_SEGUIDAS_DE_ENVIO)
        self.assertEqual([linha['motivo'] for linha in resultado['para_o_operador']], ['envio_falhou'] * 5)

    def test_o_ultimo_dono_e_avisado_e_nunca_desativado(self):
        self.inativa(self.dono_b)
        self.assertEqual(self.varrer()['contas_avisadas'], 1)
        corpo = self.enviadas[0][2]
        self.assertIn('única conta de dono ativa', corpo)
        self.assertIn('não será desativada', corpo)
        self.assertNotIn('por mais', corpo)  # no date to deactivate it: it never is
        resultado = self.varrer(days=acesso.DESATIVACAO_DIAS + 1)
        self.assertEqual(resultado['contas_desativadas'], 0)
        self.assertEqual(resultado['para_o_operador'], [{'conta': self.dono_b, 'redacao': self.b, 'motivo': 'ultimo_dono'}])
        self.assertEqual(self.conta(self.dono_b)['ativa'], 1)

    def test_dono_a_espera_de_recuperacao_nao_conta_como_dono(self):
        # Y2 of the review of 4b-3: two donos, one waiting for a recovery (no password). The other one is the last who
        # can run the newsroom: she does not delete herself, is not removed nor deactivated, and the sweep keeps her.
        dona2 = self.pessoa('Dona Dois', 'dona.dois', 'dono', self.a)
        _, token = acesso.recuperar(self.root, dona2, por='operador', organizacao=self.a)
        with self.assertRaises(acesso.UltimoDono):
            acesso.excluir_conta(self.root, self.dono_a, 'Dona A', test_acesso.SENHA)
        self.assertEqual(self.tentativas_de_senha(self.dono_a), [])  # refused before the password: no attempt spent
        with patch.object(acesso, 'confirmar_senha'):  # past the password, the lock of the deletion itself holds
            with self.assertRaises(acesso.UltimoDono):
                acesso.remover(self.root, self.dono_a, dona2, self.a, 'qualquer')
        with self.assertRaises(acesso.UltimoDono):
            acesso.desativar(self.root, self.dono_a, por=dona2, organizacao=self.a)
        self.inativa(self.dono_a)
        self.assertEqual(self.varrer()['contas_avisadas'], 1)
        self.assertIn('única conta de dono ativa da sua redação', self.enviadas[0][2])
        resultado = self.varrer(days=acesso.DESATIVACAO_DIAS + 1)
        self.assertEqual(resultado['contas_desativadas'], 0)
        self.assertIn({'conta': self.dono_a, 'redacao': self.a, 'motivo': 'ultimo_dono'}, resultado['para_o_operador'])
        conta = self.conta(self.dono_a)
        self.assertEqual((conta['ativa'], conta['excluida_em']), (1, None))
        # Once the other dono has a password again, the first one may leave.
        acesso.ativar(self.root, token, test_acesso.SENHA)
        self.assertEqual(acesso.excluir_conta(self.root, self.dono_a, 'Dona A', test_acesso.SENHA)['situacao'], 'excluida')

    def tentativas_de_senha(self, cid):
        return self.linhas('SELECT * FROM tentativas WHERE chave = ?', acesso.CHAVE_CONFIRMACAO + cid)

    def test_duas_varreduras_juntas_nao_avisam_duas_vezes(self):
        # Z3 of the review: the server's start and the daily job at the same time. The one that finds the lock taken
        # sends nothing; the warning is sent once.
        self.inativa(self.rep_a)
        with acesso._trinco_sem_espera(Path(str(acesso.caminho_bd(self.root)) + '.avisos')) as meu:
            self.assertTrue(meu)
            with correio.usar('smtp'):
                self.assertEqual(acesso.avisar_inativas(self.root), {'contas_avisadas': 0, 'para_o_operador': []})
            self.assertEqual(self.enviadas, [])
            self.assertIsNone(self.conta(self.rep_a)['aviso_inatividade_em'])
        self.assertEqual(self.varrer()['contas_avisadas'], 1)
        self.assertEqual(self.varrer()['contas_avisadas'], 0)
        self.assertEqual(len(self.enviadas), 1)

    def test_redacao_suspensa_nao_corre_prazo(self):
        acesso.definir_situacao_redacao(self.root, self.b, 'suspensa')
        self.inativa(self.rep_b)
        resultado = self.varrer()
        self.assertEqual((resultado['contas_avisadas'], resultado['para_o_operador'], self.enviadas), (0, [], []))

    def test_aviso_antes_da_suspensao_recomeca_na_volta(self):
        # B1 of the review: warned on day 0, suspended until day 60. The 30 days of the warning ran while nobody
        # could sign in; on the return the count starts again, as for a reactivated account.
        self.inativa(self.rep_b)
        self.assertEqual(self.varrer()['contas_avisadas'], 1)
        acesso.definir_situacao_redacao(self.root, self.b, 'suspensa')
        with self.depois(days=60):
            acesso.definir_situacao_redacao(self.root, self.b, 'ativa')
        conta = self.conta(self.rep_b)
        self.assertIsNone(conta['aviso_inatividade_em'])
        resultado = self.varrer(days=61)
        self.assertEqual((resultado['contas_desativadas'], resultado['contas_avisadas']), (0, 0))
        self.assertEqual(self.varrer(days=60 + acesso.INATIVIDADE_DIAS - 1)['contas_avisadas'], 0)
        self.assertEqual(self.varrer(days=60 + acesso.INATIVIDADE_DIAS, minutes=1)['contas_avisadas'], 1)
        self.assertEqual(len(self.enviadas), 2)

    def test_suspensao_longa_nao_conta_como_inatividade(self):
        # Suspended for 175 days after the last sign-in: on the return nobody is warned for those days.
        self.inativa(self.rep_b, dias=0)
        acesso.definir_situacao_redacao(self.root, self.b, 'suspensa')
        with self.depois(days=175):
            acesso.definir_situacao_redacao(self.root, self.b, 'ativa')
        self.assertEqual(self.varrer(days=181)['contas_avisadas'], 0)
        self.assertEqual(self.enviadas, [])
        self.assertEqual(self.varrer(days=175 + acesso.INATIVIDADE_DIAS, minutes=1)['contas_avisadas'], 1)
        # Suspending again, or an active newsroom set active again, does not move anybody's dates.
        antes = self.conta(self.rep_a)['ultimo_acesso']
        acesso.definir_situacao_redacao(self.root, self.a, 'ativa')
        self.assertEqual(self.conta(self.rep_a)['ultimo_acesso'], antes)

    def test_conta_sem_senha_de_redacao_suspensa_nao_sai(self):
        # Z1 of the review: the removal of the accounts that never had a password does not run in a suspended newsroom.
        nova, _ = acesso.criar_conta(self.root, 'Sem Senha B', 'sem.senha.b', papel='reporter', organizacao=self.b,
                                     por='operador')
        acesso.definir_situacao_redacao(self.root, self.b, 'suspensa')
        resultado = self.varrer('tela', hours=acesso.ATIVACAO_HORAS, minutes=1)
        self.assertEqual((resultado['contas_excluidas'], resultado['para_o_operador']), (0, []))
        self.assertIsNone(self.conta(nova['id'])['excluida_em'])

    def test_criada_sem_senha_e_vencida_sai_e_a_da_recuperacao_fica(self):
        nova, _ = acesso.criar_conta(self.root, 'Nunca Ativou', 'nunca.ativou', papel='reporter', organizacao=self.a,
                                     por='operador')
        acesso.recuperar(self.root, self.rep_b, por='operador', organizacao=self.b)  # waiting for a recovery
        sozinha = acesso.criar_redacao(self.root, 'Redação Só Convite')['id']
        dona, _ = acesso.criar_conta(self.root, 'Dona Sem Senha', 'dona.sem.senha', papel='dono', organizacao=sozinha,
                                     por='operador')
        self.assertEqual(self.varrer('tela', hours=acesso.ATIVACAO_HORAS - 1)['contas_excluidas'], 0)
        resultado = self.varrer('tela', hours=acesso.ATIVACAO_HORAS, minutes=1)
        self.assertEqual(resultado['contas_excluidas'], 1)
        self.assertIsNotNone(self.conta(nova['id'])['excluida_em'])
        evento = self.linhas("SELECT * FROM eventos WHERE tipo = 'conta_excluida' AND conta = ?", nova['id'])
        self.assertEqual([e['por'] for e in evento], ['manutencao'])
        self.assertIsNone(self.conta(self.rep_b)['excluida_em'])  # the recovery: it had a password and may come back
        self.assertIsNone(self.conta(dona['id'])['excluida_em'])  # the only dono of a newsroom: to the operator
        self.assertIn({'conta': dona['id'], 'redacao': sozinha, 'motivo': 'ultimo_dono'}, resultado['para_o_operador'])


if __name__ == '__main__':
    unittest.main()
