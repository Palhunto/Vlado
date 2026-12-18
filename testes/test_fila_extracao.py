"""Fila de extração da Mesa (CONF-02), com dados sintéticos; sem rede nem modelo.

Cobre: lote publicado com IDs finais e cópia de trabalho igual à extração direta (nenhum
identificador provisório sobra); estado por arquivo e envio assíncrono sem prender a trava de
cadastro; caso levado à lixeira durante a leitura; lotes concorrentes que recalculam IDs e
duplicatas na publicação; queda do coordenador (o arquivo volta à fila uma vez e, na segunda,
fica em falha com o original cadastrado); publicação cortada concluída sem duplicar; lote órfão
publicado de novo; lote ilegível recusado sem parar a fila; encerramento que devolve o arquivo
sem contar tentativa; primeira pergunta recusada e pergunta seguinte esperando o lote; rota
assíncrona e ``GET /api/fila``. No modo
``processos``: a extração roda em outro processo; processo morto duas vezes; prazo estourado;
Mesa morta no meio, com o processo de extração saindo pelo vigia e a partida retomando o lote.
"""
import base64
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
import cadastrar_documentos as cadastro  # noqa: E402
import erros  # noqa: E402
from comum import ler_json, sha256  # noqa: E402
from extrair_pdf import extrair_pdf  # noqa: E402
import fila_extracao  # noqa: E402
import lixeira  # noqa: E402
from selecionar_caso import selecionar  # noqa: E402
import test_registros as fixtures  # noqa: E402
from test_extracao_cadastro_pdf import HAS_PYPDF, pdf_sintetico  # noqa: E402
import trava_cadastro  # noqa: E402
from apoio_cpu_baixa import (NECESSARIO_ARQUIVO, NECESSARIO_PARA_LER, NECESSARIO_PARA_SAIR,  # noqa: E402
                             esperar_com_cpu)

AUXILIAR = TESTES / 'apoio_trava_processo.py'


def esperar(condicao, prazo=30, mensagem='condição não atingida'):
    limite = time.monotonic() + prazo
    while True:
        valor = condicao()
        if valor:
            return valor
        if time.monotonic() > limite:
            raise AssertionError(mensagem)
        time.sleep(0.02)


def gravador(*arquivos):
    """``gravar(pasta)`` for ``Fila.receber``: writes ``(nome, bytes)`` pairs, one folder each."""
    def gravar(pasta):
        caminhos = []
        for numero, (nome, conteudo) in enumerate(arquivos):
            destino = Path(pasta) / str(numero) / nome
            destino.parent.mkdir(parents=True)
            destino.write_bytes(conteudo)
            caminhos.append(destino)
        return caminhos
    return gravar


def pdf(pasta, nome, paginas=1, marca='Marcador'):
    """Synthetic PDF with native text on every page (no OCR is ever needed)."""
    return pdf_sintetico(Path(pasta) / nome, [f'{marca} sintetico, pagina {n}.' for n in range(1, paginas + 1)]).read_bytes()


def pdf_pesado(caminho, paginas=60, linhas=2000):
    """Synthetic PDF that pypdf reads slowly: ``linhas`` text operators per page, compressed.

    60 pages of 2000 operators: about 15 s of extraction on one core, 630 KB. Every page says it
    is synthetic; no OCR is needed.
    """
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    writer = PdfWriter()
    fonte = writer._add_object(DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                                 NameObject('/Subtype'): NameObject('/Type1'),
                                                 NameObject('/BaseFont'): NameObject('/Helvetica')}))
    corpo = ''.join(f'BT /F1 2 Tf 5 {i % 290 + 5} Td (Linha sintetica {i} do documento pesado.) Tj ET\n'
                    for i in range(linhas)).encode('ascii')
    for numero in range(1, paginas + 1):
        pagina = writer.add_blank_page(width=300, height=300)
        pagina[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): fonte})})
        conteudo = DecodedStreamObject()
        conteudo.set_data(corpo + f'BT /F1 12 Tf 20 200 Td (Pagina sintetica {numero}) Tj ET'.encode('ascii'))
        pagina[NameObject('/Contents')] = writer._add_object(conteudo)
        pagina.compress_content_streams()
    writer.write(caminho)
    return Path(caminho)


def interno(root, lote):
    """The queue's own state file (``processo`` and paths included, unlike the public state)."""
    return fila_extracao._ler(fila_extracao.pasta_fila(root) / lote / 'estado.json') or {}


def vivo(pid):
    if os.name == 'nt':
        import ctypes
        alca = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not alca:
            return False
        try:
            codigo = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(alca, ctypes.byref(codigo))
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(alca)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a dead child not yet reaped is not running
        with open(f'/proc/{pid}/stat', encoding='ascii') as estado:
            return estado.read().split(')')[-1].split()[0] != 'Z'
    except OSError:
        return True


def matar(pid):
    if os.name == 'nt':
        os.kill(pid, 9)  # TerminateProcess
    else:
        os.kill(pid, 9)


class Bloqueio:
    """Replaces ``cadastrar_documentos.extrair_item`` (local mode): each call reports progress,
    signals ``dentro`` and waits for ``soltar`` before extracting for real."""

    def __init__(self):
        self.dentro, self.soltar = threading.Event(), threading.Event()
        self.chamadas = 0
        self.original = cadastro.extrair_item

    def __call__(self, tarefa, **kwargs):
        self.chamadas += 1
        if kwargs.get('progresso'):
            kwargs['progresso']('texto', 1, 3)
        self.dentro.set()
        if not self.soltar.wait(30):
            raise AssertionError('extração bloqueada além do prazo do teste')
        return self.original(tarefa, **kwargs)


class Base(unittest.TestCase):
    modo = 'local'

    def setUp(self):
        self.fixture = fixtures.RegistrosTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        selecionar(self.root, None)
        cadastro.cadastrar(self.root, 'alpha', [self.root / 'fonte.txt'], novo=True, titulo='Caso sintético',
                           natureza='sinteticos')
        self.manifesto = self.root / 'casos/alpha/manifesto.json'
        self.arquivos = Path(tempfile.mkdtemp(prefix='fila_fontes_'))
        self.addCleanup(shutil.rmtree, self.arquivos, True)
        self.fila = self.nova_fila()

    def nova_fila(self, **config):
        fila = fila_extracao.Fila(self.root, self.modo, **config)
        self.addCleanup(fila.encerrar, 15)  # before the folder is removed (LIFO)
        return fila

    @contextmanager
    def bloqueado(self):
        bloqueio = Bloqueio()
        with mock.patch.object(cadastro, 'extrair_item', bloqueio):
            try:
                yield bloqueio
            finally:
                bloqueio.soltar.set()

    def publico(self, lote, fila=None):
        return (fila or self.fila).consultar(lote=lote)['lote']

    def esperar_estado(self, lote, condicao, prazo=30, mensagem='estado do lote não atingido'):
        return esperar(lambda: (lambda e: e if condicao(e) else None)(interno(self.root, lote)), prazo,
                       mensagem)

    def documentos(self):
        return ler_json(self.manifesto)['documentos']

    def sem_provisorio(self):
        """No provisional identifier left in names or bytes of the case."""
        for caminho in (self.root / 'casos').rglob('*'):
            if fila_extracao.PASTA in caminho.parts:
                continue
            self.assertNotIn('PROVISORIO', caminho.name)
            if caminho.is_file():
                self.assertNotIn(b'PROVISORIO', caminho.read_bytes(), caminho)


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class FilaLocalTest(Base):
    def test_lote_publicado_tem_ids_finais_e_copia_igual_a_extracao_direta(self):
        conteudo = pdf(self.arquivos, 'relatorio.pdf', 2)
        texto = 'Nota sintética da fila.'.encode('utf-8')
        lote = self.fila.receber('alpha', gravador(('relatorio.pdf', conteudo), ('nota.txt', texto)),
                                 natureza='sinteticos')
        resposta = self.fila.aguardar(lote, 60)
        self.assertEqual((resposta['novos'], resposta['duplicados'], resposta['corpus_id']), (2, 0, 'alpha_v2'))
        self.assertEqual(resposta['arquivo_recibo'], f'casos/alpha/cadastros/{lote}/recibo.json')
        self.assertEqual([a['documento_id'] for a in resposta['arquivos']], ['D002', 'D003'])
        doc = next(d for d in self.documentos() if d['id'] == 'D002')
        # The working copy has exactly the bytes of a direct extraction with the final identifier,
        # as before the queue (the original was read already named D002_<name>).
        direta, original = self.arquivos / 'direta.md', self.arquivos / 'D002_relatorio.pdf'
        original.write_bytes(conteudo)
        esperado = extrair_pdf(original, 'D002', direta)
        self.assertEqual(doc['extracao_pdf'], json.loads(json.dumps(esperado)))
        (derivado,) = doc['derivados']
        self.assertEqual(derivado['arquivo'], f'casos/alpha/cadastros/{lote}/derivados/D002_texto_pdf.md')
        self.assertEqual(sha256(self.root / derivado['arquivo']), sha256(direta))
        self.assertEqual(sha256(self.root / doc['arquivo']), sha256(original))
        self.sem_provisorio()
        # The batch keeps only its record in the queue; the published batch has its own files.
        pasta = fila_extracao.pasta_fila(self.root) / lote
        esperar(lambda: sorted(p.name for p in pasta.iterdir()) == ['estado.json', 'pedido.json', 'resposta.json'],
                10, 'as cópias do lote publicado ficaram na fila')
        estado = self.publico(lote)
        self.assertEqual((estado['estado'], estado['total'], estado['prontos']), ('publicado', 2, 2))
        self.assertEqual([a['extracao'] for a in estado['arquivos']], ['extraido', 'nao_necessaria'])
        self.assertEqual(estado['recibo']['corpus_id'], 'alpha_v2')
        self.assertEqual(fila_extracao.pendentes(self.root), [])
        self.assertEqual(trava_cadastro.ler_dono(self.root)['estado'], 'livre')

    def test_envio_assincrono_mostra_estado_por_arquivo_e_nao_prende_as_travas(self):
        with self.bloqueado() as bloqueio:
            lote = self.fila.receber('alpha', gravador(('longo.pdf', pdf(self.arquivos, 'longo.pdf', 3)),
                                                       ('nota.txt', b'Nota sintetica.')), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))
            self.esperar_estado(lote, lambda e: e['arquivos'][0].get('pagina') == 1)
            estado = self.publico(lote)
            self.assertEqual((estado['estado'], estado['total'], estado['prontos']), ('processando', 2, 1))
            self.assertEqual({k: estado['arquivos'][0][k] for k in ('nome', 'estado', 'etapa', 'pagina', 'paginas')},
                             {'nome': 'longo.pdf', 'estado': 'extraindo', 'etapa': 'texto', 'pagina': 1, 'paginas': 3})
            self.assertEqual((estado['arquivos'][1]['estado'], estado['arquivos'][1]['extracao']), ('pronto', 'nao_necessaria'))
            self.assertNotIn('processo', estado['arquivos'][0])  # internal only
            self.assertNotIn(str(self.root), json.dumps(estado, ensure_ascii=False))
            self.assertEqual(fila_extracao.pendentes(self.root, 'alpha'), [lote])
            self.assertEqual(fila_extracao.pendentes(self.root, 'beta'), [])
            # While the file is read nobody holds the cadastro lock: another cadastro goes through.
            self.assertEqual(trava_cadastro.ler_dono(self.root)['estado'], 'livre')
            inicio = time.monotonic()
            outro = self.arquivos / 'outro.txt'
            outro.write_text('Outro documento sintético, cadastrado durante a leitura.', encoding='utf-8')
            recibo = cadastro.cadastrar(self.root, 'alpha', [outro], natureza='sinteticos')
            self.assertLess(time.monotonic() - inicio, 5)
            self.assertEqual((recibo['novos'], recibo['corpus_id'], recibo['arquivos'][0]['documento_id']),
                             (1, 'alpha_v2', 'D002'))
            bloqueio.soltar.set()
            resposta = self.fila.aguardar(lote, 60)
        # Published against the manifest of that moment: the IDs follow the other cadastro.
        self.assertEqual([a['documento_id'] for a in resposta['arquivos']], ['D003', 'D004'])
        self.assertEqual(resposta['corpus_id'], 'alpha_v3')
        self.sem_provisorio()

    def test_caso_na_lixeira_durante_a_leitura_recusa_o_lote_sem_publicar(self):
        antes = self.manifesto.read_bytes()
        with self.bloqueado() as bloqueio:
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf'))), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))
            lixeira.adicionar(self.root, 'caso', 'alpha', 'Caso sintético')
            bloqueio.soltar.set()
            with self.assertRaisesRegex(ValueError, 'lixeira'):
                self.fila.aguardar(lote, 60)
        estado = self.publico(lote)
        self.assertEqual(estado['estado'], 'falha')
        self.assertIn('lixeira', estado['motivo'])
        self.assertIsNone(estado['recibo'])
        self.assertEqual(self.manifesto.read_bytes(), antes)
        self.assertEqual(len(list((self.root / 'casos/alpha/cadastros').iterdir())), 1)
        pasta = fila_extracao.pasta_fila(self.root) / lote
        esperar(lambda: not ((pasta / 'originais').exists() or (pasta / 'derivados').exists()), 10)
        self.assertEqual(fila_extracao.pendentes(self.root), [])

    def test_lotes_concorrentes_recalculam_ids_e_duplicatas(self):
        comum = pdf(self.arquivos, 'comum.pdf', marca='Comum')
        with self.bloqueado() as bloqueio:
            primeiro = self.fila.receber('alpha', gravador(('x.pdf', pdf(self.arquivos, 'x.pdf', marca='X')),
                                                           ('comum.pdf', comum)), natureza='sinteticos')
            segundo = self.fila.receber('alpha', gravador(('y.pdf', pdf(self.arquivos, 'y.pdf', marca='Y')),
                                                          ('comum.pdf', comum)), natureza='sinteticos')
            # Both were planned against the same manifest: each thinks it brings comum.pdf.
            for lote in (primeiro, segundo):
                pedido = ler_json(fila_extracao.pasta_fila(self.root) / lote / 'pedido.json')
                self.assertEqual([i['novo'] for i in pedido['itens']], [True, True])
            bloqueio.soltar.set()
            r1, r2 = self.fila.aguardar(primeiro, 60), self.fila.aguardar(segundo, 60)
        self.assertEqual([(a['documento_id'], a['estado']) for a in r1['arquivos']],
                         [('D002', 'cadastrado'), ('D003', 'cadastrado')])
        self.assertEqual([(a['documento_id'], a['estado']) for a in r2['arquivos']],
                         [('D004', 'cadastrado'), ('D003', 'duplicado')])
        self.assertEqual((r1['corpus_id'], r2['corpus_id'], r2['novos'], r2['duplicados']), ('alpha_v2', 'alpha_v3', 1, 1))
        documentos = {d['id']: d for d in self.documentos()}
        self.assertEqual(sorted(documentos), ['D001', 'D002', 'D003', 'D004'])
        # The duplicate kept the copy of its first batch; the second batch's copy was not used.
        self.assertEqual([Path(d['arquivo']).parent.parent.name for d in documentos['D003']['derivados']], [primeiro])
        self.assertFalse((self.root / f'casos/alpha/cadastros/{segundo}/originais/D003_comum.pdf').exists())
        self.sem_provisorio()

    def test_queda_do_coordenador_le_de_novo_e_na_segunda_vez_fica_em_falha(self):
        def deixado_por_coordenador_morto(nome, tentativas):
            with mock.patch.object(fila_extracao.Fila, 'iniciar'):  # nobody coordinates
                lote = self.fila.receber('alpha', gravador((nome, pdf(self.arquivos, nome, marca=nome))),
                                         natureza='sinteticos')
            caminho = fila_extracao.pasta_fila(self.root) / lote / 'estado.json'
            estado = ler_json(caminho)
            estado['estado'] = 'processando'
            estado['arquivos'][0].update(estado='extraindo', etapa='texto', pagina=1, paginas=1, processo=999999,
                                         tentativas=tentativas)
            caminho.write_text(json.dumps(estado), encoding='utf-8')
            return lote

        uma = deixado_por_coordenador_morto('uma.pdf', 0)
        duas = deixado_por_coordenador_morto('duas.pdf', 1)
        self.assertEqual(sorted(fila_extracao.pendentes(self.root)), sorted([uma, duas]))
        nova = self.nova_fila()
        nova.iniciar()
        r1, r2 = nova.aguardar(uma, 60), nova.aguardar(duas, 60)
        # First loss: read again, published with its copy.
        estado = self.publico(uma, nova)['arquivos'][0]
        self.assertEqual((estado['estado'], estado['tentativas'], estado['extracao']), ('pronto', 1, 'extraido'))
        # Second loss: the file fails, the original is registered with the extraction in error.
        estado = self.publico(duas, nova)['arquivos'][0]
        self.assertEqual((estado['estado'], estado['tentativas'], estado['extracao']), ('falha', 2, 'erro'))
        self.assertIn('interrompido por uma queda', estado['motivo'])
        documentos = {d['nome_recebido']: d for d in self.documentos()}
        self.assertEqual(documentos['uma.pdf']['extracao_pdf']['estado'], 'extraido')
        falha = documentos['duas.pdf']
        self.assertEqual((falha['extracao_pdf']['estado'], falha['derivados']), ('erro', []))
        self.assertIn('Tentativas: 2', falha['extracao_pdf']['mensagem'])
        self.assertTrue((self.root / falha['arquivo']).is_file())
        self.assertEqual(r2['novos'], 1)
        self.sem_provisorio()

    def test_publicacao_interrompida_e_concluida_sem_duplicar(self):
        catalogo = self.root / 'casos/catalogo.json'
        antes = catalogo.read_bytes()
        original = fila_extracao.publicar_lote

        def queda(*args, **kwargs):
            original(*args, **kwargs)
            catalogo.write_bytes(antes)  # cut between the manifest and the catalog
            raise SystemExit  # the coordinator dies here, as in a crash
        with mock.patch.object(fila_extracao, 'publicar_lote', queda):
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf'))), natureza='sinteticos')
            self.esperar_estado(lote, lambda e: e['estado'] == 'publicando' and
                                not self.fila._thread.is_alive())
        self.fila._dono.soltar()  # the system releases a dead process's lock
        registros = ler_json(self.manifesto)['registros_cadastro']
        self.assertEqual(registros[-1]['arquivo'], f'casos/alpha/cadastros/{lote}/recibo.json')
        self.assertEqual(catalogo.read_bytes(), antes)
        nova = self.nova_fila()
        nova.iniciar()
        resposta = nova.aguardar(lote, 60)
        self.assertEqual((resposta['novos'], resposta['corpus_id']), (1, 'alpha_v2'))
        self.assertEqual(ler_json(self.manifesto)['registros_cadastro'], registros)  # not published twice
        entrada = next(c for c in ler_json(catalogo)['casos'] if c['id'] == 'alpha')
        self.assertEqual(entrada['documentos'], 2)
        self.assertEqual(len(list((self.root / 'casos/alpha/cadastros').iterdir())), 2)
        self.assertEqual(self.publico(lote, nova)['estado'], 'publicado')

    def test_lote_orfao_e_publicado_de_novo(self):
        def queda(root, plano, base, resultados):
            orfao = Path(root) / f'casos/{plano["caso"]}/cadastros/{plano["lote"]}'
            orfao.mkdir(parents=True)
            (orfao / 'recibo.json').write_text('{"cortado": true}', encoding='utf-8')
            raise SystemExit  # renamed into place, then cut before the manifest named it
        antes = self.manifesto.read_bytes()
        with mock.patch.object(fila_extracao, 'publicar_lote', queda):
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf'))), natureza='sinteticos')
            self.esperar_estado(lote, lambda e: e['estado'] == 'publicando' and not self.fila._thread.is_alive())
        self.fila._dono.soltar()
        self.assertEqual(self.manifesto.read_bytes(), antes)
        nova = self.nova_fila()
        nova.iniciar()
        resposta = nova.aguardar(lote, 60)
        self.assertEqual((resposta['novos'], resposta['corpus_id']), (1, 'alpha_v2'))
        recibo = ler_json(self.root / f'casos/alpha/cadastros/{lote}/recibo.json')
        self.assertEqual(recibo['lote_id'], lote)
        self.assertNotIn('cortado', recibo)
        self.assertTrue((self.root / f'casos/alpha/cadastros/{lote}/derivados/D002_texto_pdf.md').is_file())

    def test_lote_ilegivel_e_recusado_sozinho_e_a_fila_segue(self):
        with mock.patch.object(fila_extracao.Fila, 'iniciar'):  # nobody coordinates yet
            ruim = self.fila.receber('alpha', gravador(('ruim.pdf', pdf(self.arquivos, 'ruim.pdf', marca='R'))),
                                     natureza='sinteticos')
            bom = self.fila.receber('alpha', gravador(('bom.pdf', pdf(self.arquivos, 'bom.pdf', marca='B'))),
                                    natureza='sinteticos')
        caminho = fila_extracao.pasta_fila(self.root) / ruim / 'pedido.json'
        pedido = ler_json(caminho)
        del pedido['itens'][0]['indice']  # damaged on disk
        caminho.write_text(json.dumps(pedido), encoding='utf-8')
        nova = self.nova_fila()
        with self.assertLogs('vlado.fila_extracao', 'WARNING') as registro:
            nova.iniciar()
            resposta = nova.aguardar(bom, 60)
        self.assertIn(f'lote {ruim} ilegível', '\n'.join(registro.output))
        self.assertEqual((resposta['novos'], resposta['corpus_id']), (1, 'alpha_v2'))
        with self.assertRaisesRegex(ValueError, 'ficou ilegível'):
            nova.aguardar(ruim, 5)
        self.assertFalse((fila_extracao.pasta_fila(self.root) / ruim / 'originais').exists())
        self.assertEqual(fila_extracao.pendentes(self.root), [])

    def test_encerramento_devolve_o_arquivo_em_leitura_sem_contar_tentativa(self):
        with self.bloqueado() as bloqueio:
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf'))), natureza='sinteticos')
            self.assertTrue(bloqueio.dentro.wait(10))
            esperando = {}
            espera = threading.Thread(target=lambda: esperando.update(r=self._aguardar(lote)), daemon=True)
            espera.start()
            extracoes = list(self.fila._locais)  # local threads cannot be stopped: joined below
            self.fila.encerrar(0.5)
            espera.join(10)
            self.assertIsInstance(esperando['r'], trava_cadastro.TravaInterrompida)
            arquivo = interno(self.root, lote)['arquivos'][0]
            self.assertEqual((arquivo['estado'], arquivo['tentativas']), ('enfileirado', 0))
            self.assertIn('encerramento', arquivo['motivo'])
            bloqueio.soltar.set()
            for extracao in extracoes:
                extracao.join(30)  # its late result is ignored; the next start reads the file again
        nova = self.nova_fila()
        nova.iniciar()
        resposta = nova.aguardar(lote, 60)
        self.assertEqual(resposta['novos'], 1)
        self.assertEqual(self.publico(lote, nova)['arquivos'][0]['tentativas'], 0)

    def _aguardar(self, lote):
        try:
            return self.fila.aguardar(lote, 20)
        except Exception as exc:  # noqa: BLE001 - the test looks at it
            return exc

    def lote_recusado_com_leitura_em_curso(self, *, apagar_a_pasta):
        """The Tranca's (b), measured 04/12: in the local mode a batch is refused (b.pdf fails every attempt) while the
        read of a.pdf, in a thread that cannot be stopped, is still going on, with its original already read. When it
        ends, it must write nothing: not into the batch folder the queue cleaned, not into one removed meanwhile (what
        the deletion of the case can do), and no private folder is left. Returns ``(batch folder, what the batch
        folder held right when the read ended)``: looked at from inside the read, before any later start of a
        coordinator cleans the parts of a finished batch (``_recuperar``), which in the Mesa may be hours later."""
        dentro, soltar, original = threading.Event(), threading.Event(), cadastro.extrair_item
        ao_terminar = {}

        def extrair(tarefa, **kwargs):
            if Path(tarefa['origem']).name.endswith('b.pdf'):
                raise RuntimeError('falha sintética')
            lido = self.arquivos / f'lido_{time.monotonic_ns()}.pdf'  # the read already holds the original
            shutil.copyfile(tarefa['origem'], lido)
            dentro.set()
            if not soltar.wait(30):
                raise AssertionError('leitura presa além do prazo do teste')
            try:
                return original({**tarefa, 'origem': str(lido)}, **kwargs)
            finally:
                lote = Path(tarefa['origem']).parents[2]  # .fila/<lote>/originais/<n>/<file>
                ao_terminar['pasta'] = sorted(x.relative_to(lote).as_posix() for x in lote.rglob('*')) if lote.exists() else None

        fila = self.nova_fila(processos=2)
        with mock.patch.object(cadastro, 'extrair_item', extrair), self.assertLogs('vlado.fila_extracao', 'WARNING'):
            lote = fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf', marca='Texto A')),
                                                  ('b.pdf', pdf(self.arquivos, 'b.pdf', marca='B'))), natureza='sinteticos')
            self.assertTrue(dentro.wait(20))
            with self.assertRaisesRegex(ValueError, r'falha inesperada ao ler o arquivo 2 de 2\. '):
                fila.aguardar(lote, 30)
            pasta = fila_extracao.pasta_fila(self.root) / lote
            # The queue cleans the batch's parts after its final state (_terminar): wait for both, then remove the
            # folder (on Windows a file the queue is still deleting refuses another delete for a moment).
            esperar(lambda: not ((pasta / 'derivados').exists() or (pasta / 'originais').exists()), 10)
            if apagar_a_pasta:
                esperar(lambda: shutil.rmtree(pasta, ignore_errors=True) or not pasta.exists(), 10)
            leituras = [linha for linha in threading.enumerate() if linha.name == 'vlado_extracao']  # whichever queue coordinates
            self.assertTrue(leituras)
            soltar.set()
            for linha in leituras:
                linha.join(30)
        self.assertEqual(list(fila_extracao.pasta_fila(self.root).glob(f'{fila_extracao.LEITURA_LOCAL}*')), [])
        return pasta, ao_terminar['pasta']

    def test_leitura_abandonada_do_lote_recusado_nao_grava_na_pasta_dele(self):
        pasta, ao_terminar = self.lote_recusado_com_leitura_em_curso(apagar_a_pasta=False)
        self.assertEqual(ao_terminar, ['estado.json', 'pedido.json'])  # the read wrote nothing into it
        time.sleep(0.3)  # a late message, if any, is handled by the coordinator
        self.assertFalse((pasta / 'derivados').exists())
        self.assertEqual(interno(self.root, pasta.name)['estado'], 'falha')

    def test_leitura_abandonada_nao_recria_a_pasta_do_lote_apagada(self):
        pasta, ao_terminar = self.lote_recusado_com_leitura_em_curso(apagar_a_pasta=True)
        self.assertIsNone(ao_terminar)  # not made again by the read
        time.sleep(0.3)
        self.assertFalse(pasta.exists())

    def privadas(self, *nomes):
        fila_extracao.pasta_fila(self.root).mkdir(parents=True, exist_ok=True)
        pastas = [fila_extracao.pasta_fila(self.root) / f'{fila_extracao.LEITURA_LOCAL}{nome}' for nome in nomes]
        for pasta in pastas:
            (pasta / 'derivados/0').mkdir(parents=True)
            (pasta / 'derivados/0/texto.md').write_text('Texto sintético.', encoding='utf-8')
        return pastas

    def test_a_partida_remove_a_leitura_privada_que_nenhuma_leitura_viva_tem_e_guarda_a_viva(self):
        """A1 of the Coruja on 153401b5: not by the pid any more. A read of this Mesa whose removal failed (another
        program held a file) is no longer live and goes too; only a read still going on keeps its folder."""
        de_outra, desta_largada, viva = self.privadas(f'999999999_{"a" * 32}', f'{os.getpid()}_{"b" * 32}',
                                                      f'{os.getpid()}_{"c" * 32}')
        self.fila._privadas.add(viva.name)
        self.fila._recuperar()
        self.assertFalse(de_outra.exists())  # a Mesa that fell in the middle of a read
        self.assertFalse(desta_largada.exists())  # a read of this Mesa that ended and could not remove it
        self.assertTrue(viva.exists())  # a read still going on

    def test_a_varredura_de_cada_segundo_leva_a_pasta_que_sobrou_e_poupa_a_viva(self):
        largada, viva = self.privadas(f'{os.getpid()}_{"d" * 32}', f'{os.getpid()}_{"e" * 32}')
        self.fila._privadas.add(viva.name)
        self.fila._varrer_privadas()
        self.assertFalse(largada.exists())
        self.assertTrue(viva.exists())

    def test_a_leitura_abandonada_tenta_de_novo_a_remocao_que_falhou(self):
        pasta, = self.privadas(f'{os.getpid()}_{"f" * 32}')
        self.fila._privadas.add(pasta.name)
        remover, vezes = fila_extracao._remover, []

        def preso(caminho):  # the first two removals fail, as with a file held without delete sharing
            vezes.append(caminho)
            if len(vezes) > 2:
                remover(caminho)
        with mock.patch.object(fila_extracao, '_remover', preso):
            self.assertTrue(self.fila._soltar_privado(pasta, 5))
        self.assertEqual(len(vezes), 3)
        self.assertNotIn(pasta.name, self.fila._privadas)

    def lote_e_segundo_envio(self, fila):
        """Both batches reach a final state, published; the coordinator lives on; no private folder is left."""
        primeiro = fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf', marca='Texto A'))), natureza='sinteticos')
        self.assertEqual(fila.aguardar(primeiro, 30)['novos'], 1)
        self.assertEqual(interno(self.root, primeiro)['estado'], 'publicado')
        self.assertTrue(fila.coordenando() or not fila._lotes, 'o coordenador segue vivo ou acabou ocioso')
        segundo = fila.receber('alpha', gravador(('b.pdf', pdf(self.arquivos, 'b.pdf', marca='Texto B'))), natureza='sinteticos')
        self.assertEqual(fila.aguardar(segundo, 30)['novos'], 1)
        self.assertEqual(interno(self.root, segundo)['estado'], 'publicado')
        esperar(lambda: not list(fila_extracao.pasta_fila(self.root).glob(f'{fila_extracao.LEITURA_LOCAL}*')), 10)
        return primeiro

    @unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
    def test_a_troca_recusada_pelo_windows_vira_copia_e_o_lote_publica(self):
        """B1 of the Coruja on 153401b5 (measured): Windows refuses to move the private folder while another program
        holds a file in it. The exception left the coordinator's thread, and the batch stayed "processando" until the Mesa
        opened again. Now the move is tried again and then the folder is copied."""
        original, recusas = os.replace, []

        def troca(origem, destino, *args, **kwargs):
            if fila_extracao.LEITURA_LOCAL in str(origem):
                recusas.append(origem)
                raise PermissionError(13, 'Access is denied', str(origem))
            return original(origem, destino, *args, **kwargs)
        fila = self.nova_fila()
        with mock.patch.object(fila_extracao.os, 'replace', troca), self.assertLogs('vlado.fila_extracao', 'INFO') as registro:
            lote = self.lote_e_segundo_envio(fila)
        self.assertTrue(recusas)
        self.assertIn('copiada', '\n'.join(registro.output))
        publicado = interno(self.root, lote)
        self.assertEqual(publicado['arquivos'][0]['tentativas'], 0)

    @unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
    def test_a_copia_que_tambem_falha_devolve_o_arquivo_a_fila_e_ele_e_lido_de_novo(self):
        original, copiar, falhas = os.replace, shutil.copytree, []

        def troca(origem, destino, *args, **kwargs):
            if fila_extracao.LEITURA_LOCAL in str(origem):
                raise PermissionError(13, 'Access is denied', str(origem))
            return original(origem, destino, *args, **kwargs)

        def copia(*args, **kwargs):
            if not falhas:
                falhas.append(1)
                raise OSError(28, 'No space left on device', str(args[0]))
            return copiar(*args, **kwargs)
        fila = self.nova_fila()
        with mock.patch.object(fila_extracao.os, 'replace', troca), mock.patch.object(fila_extracao.shutil, 'copytree', copia), \
                self.assertLogs('vlado.fila_extracao', 'WARNING') as registro:
            lote = self.lote_e_segundo_envio(fila)
        texto = '\n'.join(registro.output)
        self.assertIn('OSError (ENOSPC)', texto)
        self.assertNotIn(str(self.root), texto)
        self.assertEqual(interno(self.root, lote)['arquivos'][0]['tentativas'], 1)  # read once more

    def test_o_coordenador_nao_para_enquanto_sobra_pasta_privada_e_para_depois_que_ela_sai(self):
        """R1 of the Coruja on 140697c3: another program held a file of a private folder past two idle turns, and nobody
        was sending: the folder stayed, with text, and the coordinator stopped. It now sweeps until the folder is gone."""
        presa, = self.privadas(f'{os.getpid()}_{"9" * 32}')
        remover, soltar = fila_extracao._remover, threading.Event()

        def segura(caminho):
            if Path(caminho) == presa and not soltar.is_set():
                return  # as Windows refusing to delete a file another program holds
            remover(caminho)
        fila = self.nova_fila()
        with mock.patch.object(fila_extracao, 'OCIOSO', 0.3), mock.patch.object(fila_extracao, '_remover', segura):
            fila.iniciar()
            time.sleep(1.5)  # five idle turns
            self.assertTrue(presa.exists())
            self.assertTrue(fila.coordenando(), 'com a pasta ainda no disco, o coordenador segue varrendo')
            soltar.set()
            esperar(lambda: not presa.exists(), 10)
            esperar(lambda: not fila.coordenando(), 10)

    def test_a_leitura_abandonada_que_nao_apaga_a_propria_pasta_chama_o_coordenador(self):
        """R1 of the Coruja on 52d24d65: given up, its folder held longer than its wait, and the coordinator already
        stopped: it calls the coordinator back, which sweeps the folder."""
        fila = self.nova_fila()
        executor = fila_extracao._ExecutorLocal(fila)
        executor.abandonado = True
        chamadas = []
        with mock.patch.object(fila, '_soltar_privado', return_value=False), \
                mock.patch.object(fila, 'iniciar', lambda: chamadas.append(1)), \
                mock.patch.object(fila_extracao.cadastro, 'extrair_item', return_value={'resultado': {}}):
            executor._rodar(self.root, {'destino': str(self.root / 'lote' / 'derivados/0/D001_texto.md')}, False)
        self.assertEqual(chamadas, [1])
        with mock.patch.object(fila, '_soltar_privado', return_value=True), \
                mock.patch.object(fila, 'iniciar', lambda: chamadas.append(2)), \
                mock.patch.object(fila_extracao.cadastro, 'extrair_item', return_value={'resultado': {}}):
            executor._rodar(self.root, {'destino': str(self.root / 'lote' / 'derivados/0/D001_texto.md')}, False)
        self.assertEqual(chamadas, [1], 'a pasta saiu: ninguém é chamado')
        for pasta in fila_extracao.pasta_fila(self.root).glob(fila_extracao.LEITURA_LOCAL + '*'):
            fila_extracao._remover(pasta)

    def test_com_sobra_o_coordenador_nao_refaz_a_recuperacao_e_desacelera_com_um_aviso(self):
        """N1 of the Coruja on 52d24d65: a folder that never leaves kept the coordinator redoing the whole recovery twice a
        second, without end. It keeps the queue now; after SOBRA_AVISO, one warning and a sweep every SOBRA_ESPERA."""
        presa, = self.privadas(f'{os.getpid()}_{"8" * 32}')
        remover, recuperar, voltas, varridas = fila_extracao._remover, fila_extracao.Fila._recuperar, [], []
        varrer = fila_extracao.Fila._varrer_privadas

        def segura(caminho):
            if Path(caminho) != presa:
                remover(caminho)

        def contar(fila):
            voltas.append(1)
            return recuperar(fila)

        def contar_varridas(fila):
            varridas.append(time.monotonic())
            return varrer(fila)
        fila = self.nova_fila()
        with mock.patch.object(fila_extracao, 'OCIOSO', 0.2), mock.patch.object(fila_extracao, 'SOBRA_AVISO', 0.5), \
                mock.patch.object(fila_extracao, 'SOBRA_ESPERA', 30.0), mock.patch.object(fila_extracao, '_remover', segura), \
                mock.patch.object(fila_extracao.Fila, '_recuperar', contar), \
                mock.patch.object(fila_extracao.Fila, '_varrer_privadas', contar_varridas), \
                self.assertLogs('vlado.fila_extracao', 'WARNING') as registro:
            fila.iniciar()
            time.sleep(4.0)
            self.assertTrue(fila.coordenando())
            self.assertEqual(len(voltas), 1, 'uma recuperação, na partida')
            self.assertLessEqual(len(varridas), 3, 'depois do aviso, a varredura espera SOBRA_ESPERA')
            avisos = [linha for linha in registro.output if 'não sai há mais de' in linha]
            self.assertEqual(len(avisos), 1)
            fila.encerrar(5)
        fila_extracao._remover(presa)

    def test_o_resultado_da_falha_que_nao_grava_nao_deixa_o_arquivo_extraindo(self):
        """R2 of the Coruja on 140697c3: the second lost read whose resultado.json cannot be written still turns the file
        into a failure (it used to raise before the state changed: "extraindo" with no reader)."""
        fila = self.nova_fila()
        pasta = self.root / 'lote-sintetico'
        arquivo = {'indice': 0, 'estado': 'extraindo', 'tentativas': fila_extracao.MAX_TENTATIVAS - 1, 'processo': 1}
        reg = {'dir': pasta, 'pedido': {'itens': [{'tipo': 'pdf', 'sufixo': '.pdf'}]}, 'estado': {'arquivos': [arquivo]}}

        def disco_cheio(caminho, valor):
            raise OSError(28, 'No space left on device', str(caminho))
        with mock.patch.object(fila_extracao, '_gravar_json', disco_cheio), \
                self.assertLogs('vlado.fila_extracao', 'WARNING') as registro:
            fila._tentativa_perdida(reg, 0, 'A leitura terminou, mas a cópia de trabalho não pôde ser guardada.')
        self.assertEqual((arquivo['estado'], arquivo['extracao']), ('falha', 'erro'))
        texto = '\n'.join(registro.output)
        self.assertIn('OSError (ENOSPC)', texto)
        self.assertNotIn(str(pasta), texto)

    def test_o_coordenador_morto_e_refeito_e_o_evento_que_falha_nao_o_mata(self):
        morta = threading.Thread(target=lambda: None)
        morta.start()
        morta.join()
        fila = self.nova_fila()
        fila._thread = morta  # a coordinator that died: iniciar() used to see "running" and make nothing
        self.assertFalse(fila.coordenando())
        eventos, falhou = fila._processar_eventos, []

        def uma_vez(espera):
            if espera and not falhou:
                falhou.append(1)
                raise RuntimeError('falha sintética do evento')
            return eventos(espera)
        with mock.patch.object(fila, '_processar_eventos', uma_vez), self.assertLogs('vlado.fila_extracao', 'ERROR'):
            fila.iniciar()
            esperar(lambda: falhou, 10)
            time.sleep(0.2)
            self.assertTrue(fila.coordenando(), 'a thread nova segue viva depois da falha')


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class RevisaoCorujaTest(Base):
    """C1 (lote publicado sem estado final), C4 (teto da fila), C5 (motivo sem caminho), C8 (recuo)."""

    def publicado(self, nome='a.pdf'):
        lote = self.fila.receber('alpha', gravador((nome, pdf(self.arquivos, nome, marca=nome))), natureza='sinteticos')
        resposta = self.fila.aguardar(lote, 60)
        self.fila.encerrar(15)
        return lote, resposta

    def test_lote_publicado_sem_estado_final_e_concluido_na_partida(self):
        for variante in ('arquivos_prontos', 'arquivos_devolvidos_a_fila'):
            with self.subTest(variante):
                lote, resposta = self.publicado(f'{variante}.pdf')
                registros = ler_json(self.manifesto)['registros_cadastro']
                pasta = fila_extracao.pasta_fila(self.root) / lote
                # What the cut left: published, copies already removed, state still 'publicando'.
                estado = ler_json(pasta / 'estado.json')
                estado.update(estado='publicando', recibo=None)
                for arquivo in estado['arquivos']:
                    if variante == 'arquivos_devolvidos_a_fila':  # the earlier start had sent it back
                        arquivo.update(estado='enfileirado', extracao=None)
                (pasta / 'estado.json').write_text(json.dumps(estado), encoding='utf-8')
                (pasta / 'resposta.json').unlink()
                self.assertFalse((pasta / 'originais').exists())
                self.assertEqual(fila_extracao.pendentes(self.root, 'alpha'), [lote])
                self.fila = self.nova_fila()
                self.fila.iniciar()
                concluido = self.fila.aguardar(lote, 30)
                self.assertEqual((concluido['arquivo_recibo'], concluido['corpus_id']),
                                 (resposta['arquivo_recibo'], resposta['corpus_id']))
                publico = self.publico(lote)
                self.assertEqual((publico['estado'], publico['recibo']['novos']), ('publicado', 1))
                self.assertEqual([(a['estado'], a['extracao']) for a in publico['arquivos']], [('pronto', 'extraido')])
                self.assertEqual(fila_extracao.pendentes(self.root), [])  # a first question is accepted again
                self.assertEqual(ler_json(self.manifesto)['registros_cadastro'], registros)  # once only

    def test_queda_na_limpeza_depois_do_estado_final(self):
        with mock.patch.object(fila_extracao.Fila, '_limpar_partes', side_effect=SystemExit):
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf'))), natureza='sinteticos')
            resposta = self.fila.aguardar(lote, 60)  # the final state was written before the cut
            esperar(lambda: not self.fila._thread.is_alive(), 10)
        self.fila._dono.soltar()
        pasta = fila_extracao.pasta_fila(self.root) / lote
        self.assertEqual(interno(self.root, lote)['estado'], 'publicado')
        self.assertTrue((pasta / 'originais').exists())  # left by the cut
        nova = self.nova_fila()
        segundo = nova.receber('alpha', gravador(('b.txt', b'Outro documento sintetico.')), natureza='sinteticos')
        esperar(lambda: not (pasta / 'originais').exists() and not (pasta / 'derivados').exists(), 30,
                'a partida não removeu as cópias deixadas pela queda')
        self.assertEqual((resposta['novos'], nova.aguardar(segundo, 30)['novos']), (1, 1))
        self.assertEqual(fila_extracao.pendentes(self.root, 'alpha'), [])

    def segurar_a_fila(self):
        patcher = mock.patch.object(fila_extracao.Fila, 'iniciar')  # batches stay queued
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_teto_de_lotes_por_apuracao_e_na_mesa(self):
        cadastro.cadastrar(self.root, 'beta', [self.root / 'fonte.txt'], novo=True, titulo='Outro caso', natureza='sinteticos')
        with mock.patch.dict(os.environ, {'VLADO_FILA_LOTES_POR_CASO': '2', 'VLADO_FILA_LOTES': '3'}):
            fila = self.nova_fila()
        self.segurar_a_fila()

        def enviar(caso, nome):
            return fila.receber(caso, gravador((nome, f'Documento sintetico {nome}.'.encode('utf-8'))), natureza='sinteticos')
        enviar('alpha', 'a1.txt'), enviar('alpha', 'a2.txt')
        with self.assertRaises(ValueError) as recusa:
            enviar('alpha', 'a3.txt')
        mensagem = str(recusa.exception)
        self.assertTrue(mensagem.startswith('Limite de envios em processamento. Há 2 arquivos desta apuração sendo lidos.'))
        self.assertIn('Os arquivos já enviados estão guardados', mensagem)
        self.assertIn('Documentos, perguntas e caderno seguem funcionando', mensagem)
        self.assertEqual(erros.codigo_de(mensagem), ('fila_limite_envios', {'arquivos': 2, 'onde': 'desta apuração'}))
        enviar('beta', 'b1.txt')  # another case still has room
        with self.assertRaises(ValueError) as recusa:
            enviar('beta', 'b2.txt')
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('fila_limite_envios', {'arquivos': 3, 'onde': 'na Mesa'}))
        self.assertEqual([p.name for p in fila.pasta.iterdir() if p.name.startswith('.novo_')], [])
        self.assertEqual(fila._reservas, {})

    def test_teto_de_bytes_recusa_depois_de_gravar_e_nao_deixa_sobra(self):
        with mock.patch.dict(os.environ, {'VLADO_FILA_MB_POR_CASO': '1'}):
            fila = self.nova_fila()
        self.segurar_a_fila()
        metade = os.urandom(600 * 1024)
        fila.receber('alpha', gravador(('a.txt', metade)), natureza='sinteticos')
        with self.assertRaisesRegex(ValueError, '^Limite de envios em processamento. Há 1 arquivo desta apuração sendo lido.'):
            fila.receber('alpha', gravador(('b.txt', os.urandom(600 * 1024))), natureza='sinteticos')
        self.assertEqual([p.name for p in fila.pasta.iterdir() if p.name.startswith('.novo_')], [])

    def test_envio_em_curso_conta_no_teto(self):
        with mock.patch.dict(os.environ, {'VLADO_FILA_LOTES_POR_CASO': '1'}):
            fila = self.nova_fila()
        self.segurar_a_fila()
        dentro, seguir, resultado = threading.Event(), threading.Event(), {}

        def lento(pasta):
            dentro.set()
            seguir.wait(10)
            return gravador(('lento.txt', b'Documento sintetico lento.'))(pasta)
        primeiro = threading.Thread(target=lambda: resultado.update(lote=fila.receber('alpha', lento, natureza='sinteticos')))
        primeiro.start()
        self.assertTrue(dentro.wait(10))
        with self.assertRaisesRegex(ValueError, '^Limite de envios em processamento'):
            fila.receber('alpha', gravador(('rapido.txt', b'Documento sintetico rapido.')), natureza='sinteticos')
        seguir.set()
        primeiro.join(10)
        self.assertTrue(resultado['lote'])

    def test_motivo_publico_sem_caminho_do_servidor(self):
        caminho = str(self.root / 'casos' / '.fila' / 'segredo_interno.pdf')

        def quebra(tarefa, **_):
            raise OSError(f'falha sintética ao abrir {caminho}')
        with mock.patch.object(cadastro, 'extrair_item', quebra), self.assertLogs('vlado.fila_extracao', 'WARNING') as registro:
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf'))), natureza='sinteticos')
            with self.assertRaises(ValueError) as recusa:
                self.fila.aguardar(lote, 60)
        publico = json.dumps(self.publico(lote), ensure_ascii=False)
        self.assertNotIn(str(self.root), publico)
        self.assertNotIn(str(self.root), str(recusa.exception))
        self.assertIn('registro do servidor', str(recusa.exception))
        self.assertIn(caminho, '\n'.join(registro.output))  # the detail stays in the server log

    def test_coordenador_com_erro_repetido_recua(self):
        chamadas = []

        def quebra(_self):
            chamadas.append(time.monotonic())
            raise RuntimeError('falha sintética do coordenador')
        with mock.patch.object(fila_extracao.Fila, '_passo', quebra), \
                self.assertLogs('vlado.fila_extracao', 'ERROR') as registro:
            self.fila.iniciar()
            time.sleep(3.6)
            inicio = time.monotonic()
            self.fila.encerrar(5)
            self.assertLess(time.monotonic() - inicio, 1.5, 'o recuo não notou o encerramento')
        self.assertLessEqual(len(chamadas), 5)  # 0.5, 1, 2 s apart (it was every 0.5 s)
        self.assertGreaterEqual(len(chamadas), 3)
        self.assertEqual(len(registro.output), 1)  # the trace once, not every turn


class VigiaTest(unittest.TestCase):
    """C2 and C3: the extraction process ends with the Mesa and takes its children along."""

    PREPARO = ('import os, subprocess, sys, time\n'
               'sys.path.insert(0, sys.argv[1])\n'
               'import trabalhador_extracao as t\n')

    def processo(self, codigo, *argumentos, grupo=True):
        opcoes = {'start_new_session': True} if grupo and os.name != 'nt' else {}
        proc = subprocess.Popen([sys.executable, '-c', codigo, str(TESTES.parent / 'scripts'), *argumentos],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, **opcoes)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.wait(10), proc.stdin.close(), proc.stdout.close()))
        return proc

    def test_mesa_ja_morta_antes_da_partida_encerra_na_hora(self):
        morta = subprocess.Popen([sys.executable, '-c', 'pass'])
        morta.wait(10)
        inicio = time.monotonic()
        proc = self.processo(self.PREPARO + 't.vigiar_pai(int(sys.argv[2]))\ntime.sleep(60)', str(morta.pid))
        self.assertIn(proc.wait(15), (3, -9))  # POSIX: its own group ends with signal 9
        self.assertLess(time.monotonic() - inicio, 10)

    def test_vigia_leva_os_filhos_quando_a_mesa_morre(self):
        trabalhador = (self.PREPARO + 't.juntar_filhos()\n'
                       't.vigiar_pai(int(sys.argv[2]))\n'
                       'filho = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])\n'
                       'print(filho.pid, flush=True)\n'
                       'time.sleep(120)\n')
        mesa = ('import os, subprocess, sys, time\n'
                'opcoes = {} if os.name == "nt" else {"start_new_session": True}\n'
                'p = subprocess.Popen([sys.executable, "-c", sys.argv[2], sys.argv[1], str(os.getpid())], '
                'stdout=subprocess.PIPE, text=True, **opcoes)\n'
                'print(p.pid, p.stdout.readline().strip(), flush=True)\n'
                'time.sleep(120)\n')
        proc = self.processo(mesa, trabalhador, grupo=False)
        pid_trabalhador, pid_filho = map(int, proc.stdout.readline().split())
        self.assertTrue(vivo(pid_trabalhador) and vivo(pid_filho))
        proc.kill()  # the Mesa dies
        esperar(lambda: not vivo(pid_trabalhador) and not vivo(pid_filho), 15,
                'o processo de extração ou o filho dele sobreviveu à Mesa')

    def test_processo_morto_pela_fila_leva_os_filhos(self):
        trabalhador = (self.PREPARO + 't.juntar_filhos()\n'
                       'filho = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])\n'
                       'print(filho.pid, flush=True)\n'
                       'time.sleep(120)\n')
        proc = self.processo(trabalhador)
        pid_filho = int(proc.stdout.readline())
        executor = fila_extracao._ExecutorProcesso.__new__(fila_extracao._ExecutorProcesso)
        executor.proc = proc
        executor.matar()  # as the queue does on a deadline or a refused batch
        proc.wait(10)
        esperar(lambda: not vivo(pid_filho), 15, 'o filho sobreviveu ao processo de extração')


class PerguntaComLoteNaFilaTest(unittest.TestCase):
    def setUp(self):
        import test_codex_integracao as integracao
        integracao.CodexIntegrationTest.setUp(self)
        self.start = lambda: integracao.CodexIntegrationTest.start(self)
        # Three questions of the local account are in course at the end: the one in 'beta', the next one
        # of the conversation (it waits for the batch inside its execution, then runs) and the first one
        # after the batch; the simulated provider never ends them. The CUS-01 ceiling (2 by default,
        # tested in test_custo) is right to count them, so this test raises it instead.
        config = json.loads((self.root / 'configuracao.json').read_text(encoding='utf-8'))
        config['orcamento'] = {'execucoes_simultaneas_por_conta': 3}
        (self.root / 'configuracao.json').write_text(json.dumps(config), encoding='utf-8')

    def test_primeira_pergunta_recusada_e_pergunta_seguinte_espera_o_lote(self):
        from agente_fluxo_fixture import completar
        conversa = self.start()
        completar(self.manager, conversa)
        fila = fila_extracao.Fila(self.root, 'local')
        self.addCleanup(fila.encerrar, 15)
        with mock.patch.object(fila_extracao.Fila, 'iniciar'):  # stays queued until the test starts it
            lote = fila.receber('alpha', gravador(('novo.txt', b'Documento novo sintetico.')), natureza='sinteticos')
        with self.assertRaisesRegex(ValueError, 'documentos desta apuração em processamento'):
            self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Primeira pergunta sintética.'})
        outra = self.manager.perguntar({'caso': 'beta', 'pergunta': 'Pergunta sintética de outra apuração.'})
        self.assertTrue(outra['conversa'])
        # A question in a conversation with a round waits for the batch, then freezes.
        self.manager.perguntar({'caso': 'alpha', 'conversa': conversa, 'pergunta': 'Pergunta seguinte sintética.'})
        ctx = self.manager.contexts[conversa]
        esperar(lambda: any(e['tipo'] == 'aviso' and 'processamento dos documentos' in e['dados']['mensagem']
                            for e in ctx['events']), 10)
        time.sleep(0.5)
        self.assertFalse((self.root / 'execucoes/alpha/R002').exists())
        fila.iniciar()
        self.assertEqual(fila.aguardar(lote, 30)['corpus_id'], 'alpha_v2')
        esperar(lambda: (self.root / 'execucoes/alpha/R002/snapshot.json').is_file(), 15,
                'a pergunta seguinte não congelou depois do lote')
        # With the batch published, a first question goes through again.
        nova = self.manager.perguntar({'caso': 'alpha', 'pergunta': 'Primeira pergunta, depois do lote.'})
        self.assertTrue(nova['conversa'])


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class RotaDaFilaTest(Base):
    def test_cadastro_assincrono_e_estado_por_get_api_fila(self):
        from interface_pesquisa import Servidor
        server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))

        def pedir(metodo, caminho, dados=None):
            con = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=30)
            try:
                con.request(metodo, caminho, json.dumps(dados) if dados is not None else None,
                            {'Content-Type': 'application/json', 'Origin': server.origin, 'X-Session-Token': server.token})
                resposta = con.getresponse()
                return resposta.status, json.loads(resposta.read())
            finally:
                con.close()
        conteudo = base64.b64encode(pdf(self.arquivos, 'a.pdf', 2)).decode('ascii')
        lote_http = {'caso': 'alpha', 'aviso_sigilo': 1, 'natureza': 'sinteticos', 'assincrono': True,
                     'arquivos': [{'nome': 'a.pdf', 'base64': conteudo}]}
        with self.bloqueado() as bloqueio:
            inicio = time.monotonic()
            status, corpo = pedir('POST', '/api/cadastrar', lote_http)
            self.assertLess(time.monotonic() - inicio, 5)
            self.assertEqual(status, 200, corpo)
            self.assertEqual(corpo['estado'], 'enfileirado')
            lote = corpo['lote']['lote']
            self.assertEqual(corpo['lote']['arquivos'][0]['nome'], 'a.pdf')
            self.assertTrue(bloqueio.dentro.wait(10))
            status, corpo = pedir('GET', f'/api/fila?lote={lote}')
            self.assertEqual((status, corpo['lote']['estado']), (200, 'processando'))
            status, corpo = pedir('GET', '/api/fila?caso=alpha')
            self.assertEqual((status, [l['lote'] for l in corpo['lotes']]), (200, [lote]))
            self.assertEqual(pedir('GET', '/api/fila?caso=beta'), (200, {'lotes': []}))
            self.assertEqual(pedir('GET', '/api/fila?lote=invalido')[0], 400)
            self.assertEqual(pedir('GET', '/api/fila?lote=' + '0' * 32)[0], 400)
            self.assertEqual(pedir('POST', '/api/cadastrar', {**lote_http, 'assincrono': 'sim'})[0], 400)
            bloqueio.soltar.set()
            esperar(lambda: pedir('GET', f'/api/fila?lote={lote}')[1]['lote']['estado'] == 'publicado', 30)
        status, corpo = pedir('GET', f'/api/fila?lote={lote}')
        self.assertEqual((corpo['lote']['recibo']['novos'], corpo['lote']['recibo']['corpus_id']), (1, 'alpha_v2'))
        # Synchronous by default: the receipt, as always.
        status, recibo = pedir('POST', '/api/cadastrar', {**lote_http, 'assincrono': False, 'arquivos': [
            {'nome': 'b.txt', 'base64': base64.b64encode(b'Documento sintetico b.').decode('ascii')}]})
        self.assertEqual((status, recibo['novos'], recibo['corpus_id']), (200, 1, 'alpha_v3'), recibo)


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class FilaProcessosTest(Base):
    """Separate extraction processes (``trabalhador_extracao``), as the Mesa runs from the command line."""
    modo = 'processos'

    def pesado(self, nome='pesado.pdf'):
        """About 15 s of reading on one core (``pdf_pesado``): far longer than every check below."""
        caminho = self.arquivos / nome
        if not caminho.exists():
            pdf_pesado(caminho)
        return caminho.read_bytes()

    def lendo(self, lote, tentativas=0, exceto=None, pagina=True):
        """Wait until an extraction process has the file (and reads its pages); returns its pid.

        It runs below normal priority without core 0: on a busy machine it may get no CPU for long. The wait
        skips only when a probe in the same conditions got no CPU during it (apoio_cpu_baixa), else fails."""
        def condicao():
            e = interno(self.root, lote)
            arquivo = e['arquivos'][0]
            return e if (arquivo['estado'] == 'extraindo' and arquivo.get('processo')
                         and (arquivo.get('pagina') or not pagina) and arquivo['tentativas'] == tentativas
                         and arquivo['processo'] != exceto) else None
        estado = esperar_com_cpu(self, condicao, 60, NECESSARIO_PARA_LER, 'o processo de extração não começou a ler')
        return estado['arquivos'][0]['processo']

    def test_extracao_roda_em_outro_processo(self):
        aqui = mock.Mock(side_effect=AssertionError('extração no processo da Mesa'))
        with mock.patch.object(cadastro, 'extrair_item', aqui):
            lote = self.fila.receber('alpha', gravador(('a.pdf', pdf(self.arquivos, 'a.pdf', 2))), natureza='sinteticos')
            resposta = self.fila.aguardar(lote, 120)
        aqui.assert_not_called()
        self.assertEqual((resposta['novos'], resposta['corpus_id']), (1, 'alpha_v2'))
        doc = next(d for d in self.documentos() if d['id'] == 'D002')
        self.assertEqual(doc['extracao_pdf']['estado'], 'extraido')
        self.assertIn('pagina 2', (self.root / doc['derivados'][0]['arquivo']).read_text(encoding='utf-8'))
        self.sem_provisorio()

    def test_processo_morto_duas_vezes_fica_em_falha_e_o_original_e_cadastrado(self):
        conteudo = self.pesado()
        lote = self.fila.receber('alpha', gravador(('pesado.pdf', conteudo)), natureza='sinteticos')
        primeiro = self.lendo(lote)
        self.assertNotEqual(primeiro, os.getpid())
        matar(primeiro)
        segundo = self.lendo(lote, tentativas=1, exceto=primeiro)
        matar(segundo)
        resposta = self.fila.aguardar(lote, 120)
        arquivo = self.publico(lote)['arquivos'][0]
        self.assertEqual((arquivo['estado'], arquivo['extracao'], arquivo['tentativas']), ('falha', 'erro', 2))
        self.assertRegex(arquivo['motivo'], 'terminou sem resposta|morto pelo sistema')  # Linux: signal 9
        self.assertEqual((resposta['novos'], resposta['corpus_id']), (1, 'alpha_v2'))
        doc = next(d for d in self.documentos() if d['id'] == 'D002')
        self.assertEqual((doc['extracao_pdf']['estado'], doc['derivados']), ('erro', []))
        self.assertIn('Tentativas: 2', doc['extracao_pdf']['mensagem'])
        self.assertEqual(sha256(self.root / doc['arquivo']), sha256(self.arquivos / 'pesado.pdf'))
        esperar(lambda: not vivo(primeiro) and not vivo(segundo), 10)

    def test_prazo_estourado_mata_o_processo_e_o_arquivo_fica_em_falha(self):
        fila = self.nova_fila(tempo_maximo=1)
        lote = fila.receber('alpha', gravador(('pesado.pdf', self.pesado())), natureza='sinteticos')
        pid = self.lendo(lote, pagina=False)  # the deadline may come before the first page
        resposta = fila.aguardar(lote, 120)
        arquivo = fila.consultar(lote=lote)['lote']['arquivos'][0]
        self.assertEqual((arquivo['estado'], arquivo['extracao']), ('falha', 'erro'))
        self.assertIn('Tempo máximo de extração excedido (1 s)', arquivo['motivo'])
        self.assertEqual(resposta['novos'], 1)
        esperar(lambda: not vivo(pid), 10, 'o processo de extração sobreviveu ao prazo')

    def test_mesa_morta_no_meio_o_processo_de_extracao_sai_e_a_partida_retoma(self):
        from test_trava_queda import Mesa
        self.fila.encerrar(0)  # the Mesa in another process coordinates this folder
        mesa = Mesa(self, self.root, '--extracao', 'processos')
        conteudo = base64.b64encode(self.pesado()).decode('ascii')
        status, corpo = mesa.post('cadastrar', {'caso': 'alpha', 'aviso_sigilo': 1, 'natureza': 'sinteticos', 'assincrono': True,
                                                'arquivos': [{'nome': 'pesado.pdf', 'base64': conteudo}]}, prazo=60)
        self.assertEqual(status, 200, corpo)
        lote = corpo['lote']['lote']
        trabalhador = self.lendo(lote)
        self.assertNotEqual(trabalhador, mesa.pid)
        mesa.matar()
        # The extraction process ends with the Mesa (vigia) within 4 s, long before the file would be read
        # (about 15 s): not because its input closed, which it only reads between files. Waking the vigia
        # takes low-priority CPU too: the wait fails only if a probe in the same conditions had it.
        esperar_com_cpu(self, lambda: not vivo(trabalhador), 4, NECESSARIO_PARA_SAIR,
                        'o processo de extração não saiu com a Mesa (saiu só ao terminar a leitura, ou nunca)')
        self.assertEqual(interno(self.root, lote)['arquivos'][0]['estado'], 'extraindo')
        # The next start reads the file again (one attempt counted) and publishes it.
        nova = Mesa(self, self.root, '--extracao', 'processos')
        # The whole heavy file is read again at low priority (about 15 s of CPU): fail only if it had the CPU.
        esperar_com_cpu(self, lambda: interno(self.root, lote).get('estado') == 'publicado', 120, NECESSARIO_ARQUIVO,
                        'a Mesa reiniciada não concluiu o lote')
        arquivo = nova.fila()[0]['arquivos'][0]
        self.assertEqual((arquivo['estado'], arquivo['extracao'], arquivo['tentativas']), ('pronto', 'extraido', 1))
        nova.desligar(self)


if __name__ == '__main__':
    unittest.main()
