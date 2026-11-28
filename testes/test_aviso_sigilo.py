"""Aviso de sigilo no cadastro (item 9, PROD-03, D4 a): o servidor só aceita o lote de quem o confirmou.

A confirmação vale por pessoa e por apuração; é gravada com o primeiro lote aceito (conta, data e hora, versão) e o
estado volta pelo ``inventario``. Sem ela, o lote é recusado com ``aviso_sigilo_pendente`` e nada é cadastrado
(nem a apuração nova). Se a versão do aviso mudar, volta a ser pedida a todos. O cadastro pela linha de comando não
passa por aqui. Dados sintéticos; sem modelo e sem rede.
"""
import base64
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acesso
import cenario_redacoes as cenario
from interface_pesquisa import Servidor
from modelo_pasta import copiar
import rotas_documentos
import test_interface_pesquisa as base


def arquivo(nome, texto):
    return {'nome': nome, 'base64': base64.b64encode(texto.encode('utf-8')).decode('ascii')}


class AvisoDeSigiloContasTest(cenario.DuasRedacoes):
    def aviso(self, quem, caso):
        status, corpo, bruto = self.post(quem, 'inventario', {'caso': caso})
        self.assertEqual(status, 200, bruto[:200])
        return corpo['aviso_sigilo']

    def registro(self, caso):
        caminho = self.root / 'casos/.aviso_sigilo' / f'{caso}.json'
        return json.loads(caminho.read_text(encoding='utf-8')) if caminho.is_file() else None

    def pastas_de_apuracao(self):
        return sorted(p.name for p in (self.root / 'casos').glob('apuracao_*'))

    def total(self, quem, caso):
        return self.post(quem, 'inventario', {'caso': caso})[1]['total_documentos']

    def test_a_confirmacao_vale_por_pessoa_e_por_apuracao_e_os_lotes_seguintes_nao_pedem(self):
        # gama é de Rita e de Rui, duas pessoas da mesma redação.
        self.assertEqual(self.aviso('reporter', 'gama'), {'versao': 1, 'confirmado': False, 'confirmado_em_utc': None})
        antes = self.total('reporter', 'gama')
        sem = self.post('reporter', 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos',
                                                  'arquivos': [arquivo('a1.txt', 'Primeiro texto sintético A.\n')]})
        self.assertEqual((sem[0], sem[1]['codigo'], sem[1]['parametros']), (400, 'aviso_sigilo_pendente', {'versao': 1}))
        self.assertIn('Nada foi cadastrado', sem[1]['erro'])
        self.assertEqual(self.total('reporter', 'gama'), antes)
        self.assertIsNone(self.registro('gama'), 'a recusa não grava nada')
        for invalido in (0, 2, True, '1', None, [1]):  # só a versão atual, como inteiro
            recusa = self.post('reporter', 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos', 'aviso_sigilo': invalido,
                                                         'arquivos': [arquivo('a1.txt', 'Primeiro texto sintético A.\n')]})
            self.assertEqual((recusa[0], recusa[1]['codigo']), (400, 'aviso_sigilo_pendente'), invalido)
        ok = self.post('reporter', 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos', 'aviso_sigilo': 1,
                                                 'arquivos': [arquivo('a1.txt', 'Primeiro texto sintético A.\n')]})
        self.assertEqual(ok[0], 200, ok[2][:300])
        gravado = self.registro('gama')['contas'][self.ids['reporter']]
        self.assertEqual(gravado['versao'], 1)
        self.assertRegex(gravado['confirmado_em_utc'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$')
        self.assertEqual(list(self.registro('gama')['contas']), [self.ids['reporter']])
        estado = self.aviso('reporter', 'gama')
        self.assertEqual((estado['versao'], estado['confirmado']), (1, True))
        self.assertEqual(estado['confirmado_em_utc'], gravado['confirmado_em_utc'])
        # Os lotes seguintes de Rita não pedem de novo.
        seguinte = self.post('reporter', 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos',
                                                       'arquivos': [arquivo('a2.txt', 'Segundo texto sintético A.\n')]})
        self.assertEqual(seguinte[0], 200, seguinte[2][:300])
        self.assertEqual(self.registro('gama')['contas'][self.ids['reporter']], gravado, 'a data da primeira vez fica')
        # Rui, na mesma apuração, ainda não confirmou: a confirmação de Rita não vale por ele.
        self.assertFalse(self.aviso('reporter2', 'gama')['confirmado'])
        rui = self.post('reporter2', 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos',
                                                   'arquivos': [arquivo('b1.txt', 'Texto sintético do Rui.\n')]})
        self.assertEqual((rui[0], rui[1]['codigo']), (400, 'aviso_sigilo_pendente'))
        rui = self.post('reporter2', 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos', 'aviso_sigilo': 1,
                                                   'arquivos': [arquivo('b1.txt', 'Texto sintético do Rui.\n')]})
        self.assertEqual(rui[0], 200, rui[2][:300])
        self.assertEqual(sorted(self.registro('gama')['contas']), sorted([self.ids['reporter'], self.ids['reporter2']]))
        # Outra apuração da mesma pessoa pede de novo.
        self.assertFalse(self.aviso('reporter2', 'delta')['confirmado'])
        delta = self.post('reporter2', 'cadastrar', {'caso': 'delta', 'natureza': 'sinteticos',
                                                     'arquivos': [arquivo('d1.txt', 'Texto sintético de delta.\n')]})
        self.assertEqual((delta[0], delta[1]['codigo']), (400, 'aviso_sigilo_pendente'))

    def test_o_primeiro_lote_da_apuracao_nova_so_cria_com_a_confirmacao(self):
        catalogo = lambda: sorted(c['id'] for c in self.get('reporter', '/api/catalogo')[1]['casos'])  # noqa: E731
        antes, pastas = catalogo(), self.pastas_de_apuracao()
        recusa = self.post('reporter', 'cadastrar', {'novo': True, 'titulo': 'Apuração sem aviso', 'natureza': 'sinteticos',
                                                     'arquivos': [arquivo('n.txt', 'Texto sintético novo.\n')]})
        self.assertEqual((recusa[0], recusa[1]['codigo']), (400, 'aviso_sigilo_pendente'))
        self.assertEqual(catalogo(), antes, 'nenhuma apuração criada')
        self.assertEqual(self.pastas_de_apuracao(), pastas)
        ok = self.post('reporter', 'cadastrar', {'novo': True, 'titulo': 'Apuração com aviso', 'natureza': 'sinteticos',
                                                 'aviso_sigilo': 1, 'arquivos': [arquivo('n.txt', 'Texto sintético novo.\n')]})
        self.assertEqual(ok[0], 200, ok[2][:300])
        caso = ok[1]['caso_id']
        self.assertEqual(self.registro(caso)['contas'][self.ids['reporter']]['versao'], 1)
        self.assertTrue(self.aviso('reporter', caso)['confirmado'])
        # O lote seguinte da mesma pessoa, no caso devolvido pelo servidor, não pede de novo.
        seguinte = self.post('reporter', 'cadastrar', {'novo': False, 'caso': caso, 'natureza': 'sinteticos',
                                                       'arquivos': [arquivo('m.txt', 'Outro texto sintético.\n')]})
        self.assertEqual(seguinte[0], 200, seguinte[2][:300])

    def test_o_lote_em_fluxo_e_recusado_antes_de_ler_os_bytes(self):
        cookie, csrf = self.sessoes['reporter']
        conteudo = b'Texto sintetico em fluxo.\n'
        antes = self.pastas_de_apuracao()
        corpo_novo = (json.dumps({'novo': True, 'titulo': 'Em fluxo', 'natureza': 'sinteticos',
                                  'arquivos': [{'nome': 'f.txt', 'tamanho': len(conteudo)}]}) + '\n').encode('utf-8') + conteudo
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            con.request('POST', '/api/cadastrar', corpo_novo, {'Host': 'vlado.test', 'Content-Type': rotas_documentos.TIPO_LOTE,
                                                                'Cookie': cookie, 'X-Session-Token': csrf, 'Origin': cenario.ORIGEM})
            resposta = con.getresponse()
            recusa = json.loads(resposta.read() or b'{}')
        finally:
            con.close()
        self.assertEqual((resposta.status, recusa['codigo']), (400, 'aviso_sigilo_pendente'))
        self.assertEqual(self.pastas_de_apuracao(), antes, 'nenhuma apuração criada')

    def test_mudar_a_versao_do_aviso_pede_de_novo_a_todos(self):
        ok = self.post('reporter', 'cadastrar', {'novo': True, 'titulo': 'Aviso que muda', 'natureza': 'sinteticos',
                                                 'aviso_sigilo': 1, 'arquivos': [arquivo('v.txt', 'Texto sintético da versão.\n')]})
        self.assertEqual(ok[0], 200, ok[2][:300])
        caso = ok[1]['caso_id']
        with patch.object(rotas_documentos, 'VERSAO_AVISO', 2):
            estado = self.aviso('reporter', caso)
            self.assertEqual((estado['versao'], estado['confirmado'], estado['confirmado_em_utc']), (2, False, None))
            recusa = self.post('reporter', 'cadastrar', {'novo': False, 'caso': caso, 'natureza': 'sinteticos', 'aviso_sigilo': 1,
                                                         'arquivos': [arquivo('w.txt', 'Texto sintético novo.\n')]})
            self.assertEqual((recusa[0], recusa[1]['codigo'], recusa[1]['parametros']),
                             (400, 'aviso_sigilo_pendente', {'versao': 2}))
            ok2 = self.post('reporter', 'cadastrar', {'novo': False, 'caso': caso, 'natureza': 'sinteticos', 'aviso_sigilo': 2,
                                                      'arquivos': [arquivo('w.txt', 'Texto sintético novo.\n')]})
            self.assertEqual(ok2[0], 200, ok2[2][:300])
            self.assertEqual(self.registro(caso)['contas'][self.ids['reporter']]['versao'], 2)
            self.assertTrue(self.aviso('reporter', caso)['confirmado'])

    def test_a_sessao_diz_a_versao_atual_do_aviso(self):
        status, corpo, _ = self.get('reporter', '/api/sessao')
        self.assertEqual(status, 200)
        self.assertEqual(corpo['aviso_sigilo'], {'versao': rotas_documentos.VERSAO_AVISO})

    def test_quem_nao_cadastra_continua_recusado_pelo_papel_antes_do_aviso(self):
        for quem in ('leitor', 'convidado', 'editor'):
            recusa = self.post(quem, 'cadastrar', {'caso': 'alpha', 'natureza': 'sinteticos',
                                                   'arquivos': [arquivo('x.txt', 'Texto.\n')]})
            self.assertEqual((recusa[0], recusa[1].get('codigo')), (403, 'operacao_proibida'), quem)


    def pessoa_que_confirmou(self, nome, login):
        """Uma conta nova da redação Alfa que confirma o aviso em gama e em delta, ao lado da de Rita e de Rui."""
        cid = self.conta(nome, login, 'reporter', ('gama', 'delta'), self.a)
        sessao = self._entrar(login)
        for caso in ('gama', 'delta'):
            ok = self.post(sessao, 'cadastrar', {'caso': caso, 'natureza': 'sinteticos', 'aviso_sigilo': 1,
                                                 'arquivos': [arquivo(f'{login}-{caso}.txt', f'Texto sintético de {login}.\n')]})
            self.assertEqual(ok[0], 200, ok[2][:300])
        for caso in ('gama', 'delta'):
            self.assertIn(cid, self.registro(caso)['contas'])
        return cid, sessao

    def test_excluir_a_propria_conta_apaga_as_confirmacoes_dela_e_so_dela(self):
        cid, sessao = self.pessoa_que_confirmou('Tadeu Temporário', 'tadeu.temporario')
        outros = {caso: sorted(c for c in self.registro(caso)['contas'] if c != cid) for caso in ('gama', 'delta')}
        status, corpo, bruto = self.post(sessao, 'conta-excluir', {'nome': 'Tadeu Temporário', 'senha': cenario.SENHA})
        self.assertEqual((status, corpo.get('estado')), (200, 'conta_excluida'), bruto[:200])
        for caso in ('gama', 'delta'):
            registro = self.registro(caso)
            if outros[caso]:
                self.assertEqual(sorted(registro['contas']), outros[caso], 'as das outras pessoas ficam')
            else:
                self.assertIsNone(registro, 'sem nenhuma confirmação o arquivo sai')

    def test_remover_a_conta_pela_equipe_apaga_as_confirmacoes_dela(self):
        cid, _ = self.pessoa_que_confirmou('Ulisses Removido', 'ulisses.removido')
        status, corpo, bruto = self.post('dono', 'equipe-remover', {'conta': cid, 'senha': cenario.SENHA})
        self.assertEqual(status, 200, bruto[:200])
        for caso in ('gama', 'delta'):
            registro = self.registro(caso)
            self.assertTrue(registro is None or cid not in registro['contas'], caso)

    def test_a_funcao_nao_toca_nas_confirmacoes_de_outras_contas_nem_falha_sem_pasta(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            self.assertEqual(rotas_documentos.apagar_confirmacoes_da_conta(raiz, 'abc123'), 0)  # nenhuma pasta
            rotas_documentos._gravar_confirmacao(raiz, 'um', 'abc123')
            rotas_documentos._gravar_confirmacao(raiz, 'um', 'def456')
            rotas_documentos._gravar_confirmacao(raiz, 'dois', 'abc123')
            self.assertEqual(rotas_documentos.apagar_confirmacoes_da_conta(raiz, 'abc123'), 2)
            restante = json.loads((raiz / 'casos/.aviso_sigilo/um.json').read_text(encoding='utf-8'))
            self.assertEqual(list(restante['contas']), ['def456'])
            self.assertFalse((raiz / 'casos/.aviso_sigilo/dois.json').exists())
            self.assertEqual(rotas_documentos.apagar_confirmacoes_da_conta(raiz, 'abc123'), 0)

    def test_conta_removida_com_o_primeiro_lote_em_voo_nao_volta_ao_registro(self):
        """B1 da Coruja: a conta é removida depois de o lote ser aceito na fila e antes de a confirmação ser gravada
        (o servidor real, com o lote em fluxo). A remoção apaga as confirmações dela; a gravação que chega depois não
        pode trazê-la de volta."""
        cid = self.conta('Vera Voo', 'vera.voo', 'reporter', ('gama',), self.a)
        sessao = self._entrar('vera.voo')
        original = self.server.fila.receber

        def receber_e_remover(*args, **kwargs):
            lote = original(*args, **kwargs)  # o lote já foi aceito na fila...
            acesso.remover(self.root, cid, self.ids['dono'], self.a, cenario.SENHA)  # ...a conta é removida...
            rotas_documentos.apagar_confirmacoes_da_conta(self.root, cid)  # ...como a rota faz...
            return lote  # ...e só então a confirmação seria gravada
        with patch.object(self.server.fila, 'receber', receber_e_remover):
            ok = self.post(sessao, 'cadastrar', {'caso': 'gama', 'natureza': 'sinteticos', 'aviso_sigilo': 1,
                                                 'arquivos': [arquivo('voo.txt', 'Texto sintético do lote em voo.\n')]})
        self.assertEqual(ok[0], 200, ok[2][:300])  # o lote já aceito segue o seu caminho
        registro = self.registro('gama')
        self.assertTrue(registro is None or cid not in registro['contas'], 'a conta removida não volta ao registro')
        self.assertFalse(acesso.conta_existe(self.root, cid))

    def test_conta_que_existe_continua_gravando_e_a_funcao_distingue_removida_de_desconhecida(self):
        cid = self.conta('Caio Conta', 'caio.conta', 'reporter', ('gama',), self.a)
        self.assertTrue(acesso.conta_existe(self.root, cid))
        rotas_documentos._gravar_confirmacao(self.root, 'gama', cid, conta_deve_existir=True)
        self.assertIn(cid, self.registro('gama')['contas'])
        for desconhecida in ('naoexiste1234', '', None, 7, 'MAIUSCULA'):
            self.assertFalse(acesso.conta_existe(self.root, desconhecida), desconhecida)
        rotas_documentos._gravar_confirmacao(self.root, 'gama', 'naoexiste1234', conta_deve_existir=True)
        self.assertNotIn('naoexiste1234', self.registro('gama')['contas'])
        acesso.remover(self.root, cid, self.ids['dono'], self.a, cenario.SENHA)
        self.assertFalse(acesso.conta_existe(self.root, cid), 'a linha da conta removida fica, mas ela não existe mais')


class AvisoDeSigiloLocalTest(unittest.TestCase):
    """No modo local, o operador é uma pessoa só: confirma uma vez por apuração."""

    def setUp(self):
        temp, self.root, _ = copiar('AvisoLocal', base.InterfaceTest.montar)
        self.addCleanup(temp.cleanup)
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()

        def parar():
            self.server.shutdown()
            self.server.server_close()
            thread.join(timeout=3)
        self.addCleanup(parar)

    def pedir(self, caminho, dados):
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            con.request('POST', caminho, json.dumps(dados), {'Content-Type': 'application/json', 'Origin': self.server.origin,
                                                            'X-Session-Token': self.server.token})
            resposta = con.getresponse()
            return resposta.status, json.loads(resposta.read() or b'{}')
        finally:
            con.close()

    def test_o_operador_confirma_uma_vez_por_apuracao(self):
        lote = {'caso': 'alpha', 'natureza': 'sinteticos', 'arquivos': [arquivo('l1.txt', 'Texto sintético local.\n')]}
        self.assertEqual(self.pedir('/api/inventario', {'caso': 'alpha'})[1]['aviso_sigilo']['confirmado'], False)
        status, recusa = self.pedir('/api/cadastrar', lote)
        self.assertEqual((status, recusa['codigo']), (400, 'aviso_sigilo_pendente'))
        self.assertEqual(self.pedir('/api/cadastrar', {**lote, 'aviso_sigilo': 1})[0], 200)
        self.assertEqual(self.pedir('/api/inventario', {'caso': 'alpha'})[1]['aviso_sigilo']['confirmado'], True)
        outro = {**lote, 'arquivos': [arquivo('l2.txt', 'Outro texto sintético local.\n')]}
        self.assertEqual(self.pedir('/api/cadastrar', outro)[0], 200)
        # beta é outra apuração: pede de novo.
        self.assertEqual(self.pedir('/api/cadastrar', {**outro, 'caso': 'beta'})[1]['codigo'], 'aviso_sigilo_pendente')
        registro = json.loads((self.root / 'casos/.aviso_sigilo/alpha.json').read_text(encoding='utf-8'))
        self.assertEqual(list(registro['contas']), [rotas_documentos.CONTA_LOCAL])

    def test_o_cadastro_pela_linha_de_comando_nao_pede_o_aviso(self):
        from cadastrar_documentos import cadastrar
        origem = Path(tempfile.mkdtemp(prefix='aviso_cli_')) / 'cli.txt'
        origem.write_text('Texto sintético pela linha de comando.\n', encoding='utf-8')
        recibo = cadastrar(self.root, 'alpha', [origem], natureza='sinteticos')
        self.assertEqual(recibo['recebidos'], 1)
        self.assertFalse((self.root / 'casos/.aviso_sigilo/alpha.json').exists())


if __name__ == '__main__':
    unittest.main()
