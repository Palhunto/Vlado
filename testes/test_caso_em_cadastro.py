"""Apuração nova com o primeiro lote ainda na fila de leitura: só ``casos/.fila/<lote>/``, sem pasta e sem manifesto.

Na Mesa, logo depois de criar uma apuração e enviar o primeiro lote, as leituras que a tela faz (``inventario``,
``continuidade-resumo`` e, no modo documentos + web, ``fontes-web-listar``) respondiam com a falha interna
(FileNotFoundError do manifesto, campanha de testes reais de 18/12). Agora respondem 200 com o que se sabe
(``estado: em_cadastro``); a ação que precisa do manifesto diz que a apuração ainda está sendo criada; a apuração que
não existe é «Apuração não encontrada.», como nas outras leituras da apuração; e nenhuma delas cria a pasta da apuração
antes do lote (com algo dentro dela, a publicação recusaria o lote: «Caso já existe»). Dados sintéticos; servidor local em 127.0.0.1; sem
modelo e sem rede externa (o download das fontes web é trocado por um que reprova o teste).
"""
import base64
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock
import uuid

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
import caderno  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
from comum import escrever_json  # noqa: E402
import continuidade  # noqa: E402
import fila_extracao  # noqa: E402
import fontes_web  # noqa: E402
from test_fila_extracao import HAS_PYPDF, Base, esperar, pdf  # noqa: E402

TITULO = 'Apuração sintética nova'
SITE = {'dominio': 'example.org', 'apelido': 'Exemplo'}  # domínio reservado para documentação; nada é baixado
EM_CRIACAO = 'Esta apuração ainda está sendo criada'


def sem_rede(*args, **kwargs):
    raise AssertionError('o teste não acessa a rede: a captura devia parar no manifesto ausente')


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class RotasDaApuracaoEmCadastroTest(Base):
    def setUp(self):
        super().setUp()
        from interface_pesquisa import Servidor
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(5)))

    def pedir(self, operacao, dados):
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            con.request('POST', '/api/' + operacao, json.dumps(dados), {
                'Content-Type': 'application/json', 'Origin': self.server.origin, 'X-Session-Token': self.server.token})
            resposta = con.getresponse()
            return resposta.status, json.loads(resposta.read())
        finally:
            con.close()

    def test_leituras_da_tela_respondem_em_cadastro_e_a_pasta_so_nasce_com_o_lote(self):
        conteudo = base64.b64encode(pdf(self.arquivos, 'a.pdf', 2)).decode('ascii')
        with self.bloqueado() as bloqueio, mock.patch.object(fontes_web, '_baixar', sem_rede):
            status, corpo = self.pedir('cadastrar', {
                'novo': True, 'titulo': f'  {TITULO} ', 'natureza': 'sinteticos', 'modo_fontes': fontes_web.MODO_WEB, 'sites': [SITE],
                'aviso_sigilo': 1, 'assincrono': True, 'arquivos': [{'nome': 'a.pdf', 'base64': conteudo}]})
            self.assertEqual(status, 200, corpo)
            caso, lote = corpo['lote']['caso'], corpo['lote']['lote']
            self.assertTrue(bloqueio.dentro.wait(10))
            pasta = self.root / 'casos' / caso
            self.assertFalse(pasta.exists(), 'a apuração em cadastro é só o lote na fila: sem pasta e sem manifesto')

            status, inv = self.pedir('inventario', {'caso': caso})
            self.assertEqual(status, 200, inv)
            self.assertEqual({k: inv[k] for k in ('caso_id', 'titulo', 'corpus_id', 'total_documentos', 'documentos', 'recibos',
                                                  'capturas_web', 'estado', 'lotes_pendentes')},
                             {'caso_id': caso, 'titulo': TITULO, 'corpus_id': None, 'total_documentos': 0, 'documentos': [],
                              'recibos': [], 'capturas_web': 0, 'estado': 'em_cadastro', 'lotes_pendentes': [lote]})
            self.assertEqual((inv['fontes_web']['modo'], inv['fontes_web']['sites']), (fontes_web.MODO_WEB, [SITE]),
                             'o modo de fontes escolhido na criação')
            self.assertEqual(inv['limite_de_documentos']['usados'], 0)
            self.assertEqual((inv['origens_divergentes'], inv['origens_divergentes_sem_documento']), ([], False))
            self.assertIs(inv['aviso_sigilo']['confirmado'], True, 'a confirmação vai com o primeiro lote, fora da pasta da apuração')

            status, resumo = self.pedir('continuidade-resumo', {'caso': caso})
            self.assertEqual(status, 200, resumo)
            self.assertEqual((resumo['estado'], resumo['titulo'], resumo['documentos'], resumo['rodada'], resumo['rascunhos'],
                              resumo['conversas_interrompidas']),
                             ('em_cadastro', TITULO, {'cadastrados': 0, 'pendentes': []}, None, [], []))
            self.assertEqual([(q['quadro'], q['pendentes'], q['total'], q['erro']) for q in resumo['quadros']],
                             [('hipoteses', 0, 0, None), ('diligencias', 0, 0, None), ('tabelas', 0, 0, None)],
                             'nenhum quadro «ilegível» numa apuração que ainda não tem quadros')
            self.assertEqual((resumo['lai']['total'], resumo['lai']['pendentes'], resumo['lai']['erro']), (0, 0, None))
            self.assertEqual(resumo['pendencias'], [{'tipo': 'cadastro', 'id': lote, 'motivo': 'em_leitura', 'area': 'documentos'}])

            status, web = self.pedir('fontes-web-listar', {'caso': caso})
            self.assertEqual(status, 200, web)
            self.assertEqual((web['modo'], web['sites'], web['versao_dos_sites'], web['capturas']),
                             (fontes_web.MODO_WEB, [{**SITE, 'capturas': 0}], 1, []))

            # What needs the manifest says why, instead of the internal failure; nothing is fetched.
            for operacao, dados in (('fontes-web-capturar', {'caso': caso, 'url': 'https://example.org/pagina'}),
                                    ('fontes-web-sites', {'caso': caso, 'acao': 'adicionar', 'dominio': 'example.com', 'apelido': 'Outro', 'anterior_versao': 1}),
                                    ('preparar-pdfs', {'caso': caso})):
                with self.subTest(operacao=operacao):
                    status, corpo = self.pedir(operacao, dados)
                    self.assertEqual(status, 400, corpo)
                    self.assertTrue(corpo['erro'].startswith(EM_CRIACAO), corpo)
                    self.assertEqual(corpo['codigo'], 'apuracao_em_cadastro', corpo)   # a tela traduz pelo código; sem ele cairia no texto genérico
            self.assertFalse(pasta.exists(), 'nenhuma leitura criou a pasta da apuração (com algo dentro, a publicação recusaria o lote)')
            bloqueio.soltar.set()
            esperar(lambda: not fila_extracao.pendentes(self.root, caso), 60, 'o lote não foi publicado')

        status, inv = self.pedir('inventario', {'caso': caso})
        self.assertEqual((status, inv['estado'], inv['total_documentos'], inv['corpus_id'], inv['titulo']),
                         (200, 'cadastrado_aguardando_pergunta', 1, f'{caso}_v1', TITULO), inv)
        status, resumo = self.pedir('continuidade-resumo', {'caso': caso})
        self.assertEqual((status, resumo['documentos']['cadastrados'], resumo['titulo']), (200, 1, TITULO), resumo)
        self.assertNotIn('cadastro', [p['tipo'] for p in resumo['pendencias']])

    def test_apuracao_que_nao_existe_nao_e_falha_interna(self):
        for operacao in ('inventario', 'continuidade-resumo', 'fontes-web-listar'):
            with self.subTest(operacao=operacao):
                status, corpo = self.pedir(operacao, {'caso': 'apuracao_inexistente'})
                self.assertEqual((status, corpo['codigo'], corpo['erro']), (400, 'apuracao_inexistente', 'Apuração não encontrada.'), corpo)

    def test_segundo_envio_com_o_primeiro_lote_na_leitura_diz_em_cadastro(self):
        # R1 of the Coruja on 5b84ae71: after reloading the page, the second upload to the new case got «Caso inexistente», and
        # the screen said that the first upload had failed, with the reading still under way.
        primeiro = base64.b64encode(pdf(self.arquivos, 'a.pdf', 2)).decode('ascii')
        nota = base64.b64encode('Nota sintética do segundo envio.'.encode('utf-8')).decode('ascii')
        segundo = {'natureza': 'sinteticos', 'aviso_sigilo': 1, 'assincrono': True, 'arquivos': [{'nome': 'nota.txt', 'base64': nota}]}
        with self.bloqueado() as bloqueio:
            status, corpo = self.pedir('cadastrar', {'novo': True, 'titulo': TITULO, 'natureza': 'sinteticos', 'aviso_sigilo': 1,
                                                     'assincrono': True, 'arquivos': [{'nome': 'a.pdf', 'base64': primeiro}]})
            self.assertEqual(status, 200, corpo)
            caso = corpo['lote']['caso']
            self.assertTrue(bloqueio.dentro.wait(10))
            status, corpo = self.pedir('cadastrar', {'caso': caso, **segundo})
            self.assertEqual(status, 400, corpo)
            self.assertTrue(corpo['erro'].startswith(EM_CRIACAO), corpo)
            self.assertEqual(corpo['codigo'], 'apuracao_em_cadastro', corpo)   # por este código o envio.js para as partes seguintes (e a tela traduz a frase)
            self.assertFalse((self.root / 'casos' / caso).exists(), 'o segundo envio não cria a pasta da apuração')
            self.assertEqual(len(fila_extracao.pendentes(self.root, caso)), 1, 'o segundo envio não entra na fila')
            bloqueio.soltar.set()
            esperar(lambda: not fila_extracao.pendentes(self.root, caso), 60, 'o lote não foi publicado')
        status, corpo = self.pedir('cadastrar', {'caso': caso, **segundo})
        self.assertEqual((status, corpo['lote']['caso']), (200, caso), corpo)
        esperar(lambda: not fila_extracao.pendentes(self.root, caso), 60, 'o segundo lote não foi publicado')
        status, inv = self.pedir('inventario', {'caso': caso})
        self.assertEqual((status, inv['total_documentos']), (200, 2), inv)
        status, corpo = self.pedir('cadastrar', {'caso': 'apuracao_inexistente', **segundo})
        self.assertEqual((status, corpo['codigo']), (400, 'caso_inexistente'), 'sem lote que a crie, a apuração segue inexistente')


class LoteQueCriaTest(Base):
    """``ler_manifesto`` without a manifest, with batches written by hand (this queue never starts: nothing reads them but it)."""

    def lote(self, caso, estado, *, novo=True, titulo=TITULO):
        lote = uuid.uuid4().hex
        pasta = fila_extracao.pasta_fila(self.root) / lote
        escrever_json(pasta / 'pedido.json', {'esquema': 1, 'lote': lote, 'caso': caso, 'novo': novo, 'titulo': titulo,
                                               'natureza': 'sinteticos', 'operacao': 'recepcao_documentos', 'fontes_web': None,
                                               'recebido_em_utc': datetime.now(timezone.utc).isoformat(), 'itens': []})
        escrever_json(pasta / 'estado.json', {'esquema': 1, 'lote': lote, 'estado': estado, 'motivo': None, 'arquivos': []})
        return lote

    def test_so_o_lote_que_cria_a_apuracao_e_ainda_esta_na_fila_a_faz_em_cadastro(self):
        self.lote('nova', 'falha')
        self.lote('nova', 'publicado')
        self.lote('nova', 'processando', novo=False)  # a later batch of a case whose manifest is gone: not a new case
        self.lote('outra', 'enfileirado')  # another case being created does not make this one "em cadastro"
        for caso in ('nova', 'terceira'):
            with self.subTest(caso=caso), self.assertRaises(ValueError) as pego:
                cadastro.ler_manifesto(self.root, caso)
            self.assertNotIsInstance(pego.exception, cadastro.EmCadastro)
            self.assertEqual(str(pego.exception), 'Apuração não encontrada.')
        with self.assertRaises(cadastro.EmCadastro):
            cadastro.ler_manifesto(self.root, 'outra')
        criador = self.lote('nova', 'enfileirado')
        with self.assertRaises(cadastro.EmCadastro) as pego:
            cadastro.ler_manifesto(self.root, 'nova')
        self.assertEqual((pego.exception.pedido['lote'], pego.exception.pedido['titulo']), (criador, TITULO))
        with self.assertRaises(cadastro.EmCadastro):
            cadastro.inventario(self.root, 'nova')  # who needs the corpus (a question, a continuation) gets the sentence
        resumo = continuidade.resumo_caso(self.root, 'nova')
        self.assertEqual((resumo['estado'], resumo['pendencias'][0]['id']), ('em_cadastro', criador))
        self.assertEqual(cadastro.ler_manifesto(self.root, 'alpha')['caso_id'], 'alpha', 'with a manifest the queue is not read')

    def test_caderno_na_janela_da_publicacao_diz_em_cadastro(self):
        # publicar creates casos/<id>/cadastros and moves the batch in before writing the manifest: the folder exists, the manifest not yet
        (self.root / 'casos/nova/cadastros').mkdir(parents=True)
        self.lote('nova', 'publicando')
        with self.assertRaises(cadastro.EmCadastro):
            caderno.contexto(self.root, 'nova')
        with self.assertRaises(ValueError) as pego:
            caderno.contexto(self.root, 'sem-pasta')
        self.assertEqual(str(pego.exception), 'Apuração não encontrada.')

    def test_lote_publicado_entre_as_duas_leituras_le_o_manifesto(self):
        manifesto = self.root / 'casos/alpha/manifesto.json'
        guardado = manifesto.read_bytes()
        manifesto.unlink()

        def publicado_agora(root, caso):  # the batch leaves the queue only after writing the manifest
            manifesto.write_bytes(guardado)
            return None
        with mock.patch.object(fila_extracao, 'criacao_pendente', publicado_agora):
            self.assertEqual(cadastro.ler_manifesto(self.root, 'alpha')['caso_id'], 'alpha')

    def test_lote_seguinte_da_apuracao_em_cadastro_diz_em_cadastro(self):
        # R1 of the Coruja on 5b84ae71: planejar (and publicar, under the lock) read the catalog, where a new case is only after
        # its first batch is published.
        fonte = self.arquivos / 'nota.txt'
        fonte.write_text('Nota sintética.', encoding='utf-8')
        criador = self.lote('nova', 'publicando')
        with self.assertRaises(cadastro.EmCadastro) as pego:
            cadastro.planejar(self.root, 'nova', [fonte])
        self.assertEqual(pego.exception.pedido['lote'], criador)
        self.lote('terceira', 'falha')  # the batch that would create it failed: the case does not exist
        for caso in ('terceira', 'sem-lote'):
            with self.subTest(caso=caso), self.assertRaises(ValueError) as pego:
                cadastro.planejar(self.root, caso, [fonte])
            self.assertNotIsInstance(pego.exception, cadastro.EmCadastro)
            self.assertEqual(str(pego.exception), 'Caso inexistente; não cadastrar em outro caso automaticamente.')
        self.assertEqual(cadastro.planejar(self.root, 'alpha', [fonte])['caso'], 'alpha')

    def test_lote_seguinte_publicado_entre_as_duas_leituras_entra_na_apuracao(self):
        fonte = self.arquivos / 'nota.txt'
        fonte.write_text('Nota sintética.', encoding='utf-8')
        catalogo = self.root / 'casos/catalogo.json'
        guardado = catalogo.read_bytes()
        sem_alpha = json.loads(guardado)
        sem_alpha['casos'] = [c for c in sem_alpha['casos'] if c['id'] != 'alpha']
        escrever_json(catalogo, sem_alpha)
        lidas = []

        def publicado_agora(root, caso):  # the batch leaves the queue only after writing the manifest and the catalog
            lidas.append(caso)
            catalogo.write_bytes(guardado)
            return None
        with mock.patch.object(fila_extracao, 'criacao_pendente', publicado_agora):
            self.assertEqual(cadastro.planejar(self.root, 'alpha', [fonte])['caso'], 'alpha')
        self.assertEqual(lidas, ['alpha'], 'a fila uma vez; depois, o catálogo de novo')


if __name__ == '__main__':
    unittest.main()
