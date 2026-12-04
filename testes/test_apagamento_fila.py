"""A lixeira e o apagamento definitivo veem a fila de extração (achado da Coruja, medido em 04/12/2026).

Um envio fica em ``casos/.fila/<lote>/`` desde que é recebido até pelo menos 24 horas depois de lido: o plano e o estado
guardam os nomes dos arquivos e, durante a leitura, a pasta guarda os próprios arquivos. Nada disso está na pasta da
apuração, e nem a lixeira nem o apagamento olhavam para lá:

- cena 2 dela: a apuração ia à lixeira com um envio sendo lido, o lote era recusado no fim da leitura (a apuração estava na
  lixeira) e a restauração devolvia a apuração SEM o documento. Agora mandar a apuração à lixeira é recusado enquanto ela tem
  lote pendente, e o documento entra;
- cena 1 dela: a apuração era apagada para valer e o arquivo enviado seguia inteiro na fila, com o nome no estado do lote por
  24 horas, sem o alcance contar. Agora os lotes da apuração que não estão em curso entram no alcance e saem com ela, pela
  quarentena; com um lote em curso, o apagamento é recusado antes de mover qualquer coisa.

Pela Mesa de verdade (rotas ``cadastrar``, ``excluir``, ``restaurar``, ``lixeira-alcance`` e ``lixeira-apagar``), modo
local, com PDF sintético e a leitura segura por um sinal, como um OCR demorado. Sem modelo, rede ou chave.
"""
import base64
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock
import uuid

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
import test_apagamento_quarentena as q  # noqa: E402 - the fixture and the real Mesa; its tests are not collected from here
from agente_fluxo_fixture import esperar  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
from test_apagamento_conversa_ilegivel import ligacao  # noqa: E402
from test_extracao_cadastro_pdf import HAS_PYPDF, pdf_sintetico  # noqa: E402
import apagamento  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
import erros  # noqa: E402
import fila_extracao  # noqa: E402
import lixeira  # noqa: E402

NOME = 'fonte_sintetica_da_fila.pdf'
MARCADOR = 'Marcador sintetico do documento que a pessoa mandou apagar.'


class ComFila:
    """What the two classes share: the queue's folder, a batch made by hand and what is in the data."""

    def fila(self):
        return self.root.resolve() / apagamento.FILA

    def lote(self, caso='alpha', estado='publicado', *, sobras=False):
        """A batch as the queue leaves it on disk: the plan and the state (both name the file sent) and, when finished,
        the answer. ``sobras``: the copies the queue removes at the end and a crash may leave. Returns the batch's id."""
        nome = uuid.uuid4().hex
        pasta = self.fila() / nome
        escrever_json(pasta / 'pedido.json', {'lote': nome, 'caso': caso, 'operacao': 'cadastro',
                                              'itens': [{'indice': 0, 'nome': NOME, 'extrair': True}]})
        if estado is not None:
            escrever_json(pasta / 'estado.json', {'esquema': 1, 'lote': nome, 'estado': estado, 'motivo': None, 'recibo': None,
                                                  'arquivos': [{'indice': 0, 'nome': NOME, 'estado': 'pronto'}]})
        if estado == 'publicado':
            escrever_json(pasta / 'resposta.json', {'arquivos': [{'nome': NOME}]})
        if sobras:
            (pasta / 'originais/0').mkdir(parents=True)
            (pasta / 'originais/0' / NOME).write_bytes(b'%PDF-1.4 sintetico')
            escrever_json(pasta / 'derivados/0/resultado.json', {'resultado': {'texto': MARCADOR}})
        return nome

    def arquivos_do(self, lote):
        pasta = self.fila() / lote
        return sorted(p.relative_to(self.root.resolve()).as_posix() for p in pasta.rglob('*') if p.is_file())

    def onde_fica(self, *marcas):
        """Every file of the data that holds one of ``marcas`` (bytes): the name of the file sent, or its content."""
        achados = []
        for caminho in sorted(p for p in self.root.resolve().rglob('*') if p.is_file()):
            try:
                dados = caminho.read_bytes()
            except PermissionError:  # the lock of the coordinator, held by the Mesa on Windows: no data in it
                continue
            if any(marca in dados for marca in marcas):
                achados.append(caminho.relative_to(self.root.resolve()).as_posix())
        return achados


class LotesDaFilaTest(ComFila, q.Base):
    """The batches of a case, made by hand as the queue leaves them: which go with the case, which make the deletion wait,
    which are of nobody. The fixture is born with the case ``alpha`` in the trash."""

    def test_os_nomes_e_os_estados_sao_os_da_fila_e_as_duas_recusas_tem_codigo_e_ingles(self):
        self.assertEqual(self.fila(), fila_extracao.pasta_fila(self.root))
        self.assertEqual(apagamento.FILA, f'casos/{fila_extracao.PASTA}')
        self.assertEqual(apagamento.ID_LOTE, fila_extracao.ID_LOTE.pattern)
        self.assertEqual(apagamento.LOTES_TERMINADOS, fila_extracao.TERMINAIS)
        self.assertFalse(set(fila_extracao.PENDENTES) & set(apagamento.LOTES_TERMINADOS))
        ingles = (TESTES.parent / 'interface/i18n_en.js').read_text(encoding='utf-8')
        for frase, codigo in ((lixeira.LEITURA_EM_ANDAMENTO, 'leitura_em_andamento'), (apagamento.LEITURA_EM_CURSO, 'leitura_em_curso')):
            with self.subTest(codigo=codigo):
                self.assertEqual(erros.codigo_de(frase), (codigo, {}))
                self.assertIn(f'    {codigo}: "', ingles)
        # the queue's own states: each one is either in course (the deletion waits) or final (the batch goes)
        for estado in fila_extracao.PENDENTES + fila_extracao.TERMINAIS:
            lote = self.lote(estado=estado)
            terminados, em_curso = apagamento._lotes_da_fila(self.root.resolve(), 'alpha')
            self.assertEqual((lote in terminados, em_curso.get(lote)),
                             (estado in fila_extracao.TERMINAIS, None if estado in fila_extracao.TERMINAIS else estado))
            shutil.rmtree(self.fila() / lote)

    def test_o_lote_terminado_entra_no_alcance_e_sai_com_a_apuracao_pela_quarentena(self):
        sem_fila = apagamento.alcance(self.root, self.item['id'])
        publicado, recusado = self.lote(), self.lote(estado='falha', sobras=True)
        de_outra = self.lote(caso='beta', sobras=True)
        (self.fila() / '.novo_sintetico/recebidos').mkdir(parents=True)  # an upload being written: of no case yet
        (self.fila() / '.novo_sintetico/recebidos' / NOME).write_bytes(b'%PDF-1.4 chegando')
        (self.fila() / '.coordenador').write_bytes(b'')
        fica = self.arquivos_do(de_outra) + [f'{apagamento.FILA}/.novo_sintetico/recebidos/{NOME}', f'{apagamento.FILA}/.coordenador']
        alcance = apagamento.alcance(self.root, self.item['id'])
        dos_lotes = self.arquivos_do(publicado) + self.arquivos_do(recusado)
        self.assertEqual(len(dos_lotes), 3 + 4)
        self.assertEqual(sorted(set(alcance['raizes']) - set(sem_fila['raizes'])),
                         sorted(f'{apagamento.FILA}/{lote}' for lote in (publicado, recusado)))
        self.assertEqual(sorted(set(alcance['_entradas']) - set(sem_fila['_entradas'])), sorted(dos_lotes))
        self.assertEqual(alcance['totais']['arquivos'], sem_fila['totais']['arquivos'] + len(dos_lotes))
        self.assertEqual(alcance['totais']['bytes'] - sem_fila['totais']['bytes'],
                         sum((self.root / rel).stat().st_size for rel in dos_lotes))

        def a_mais(categoria):
            return alcance['categorias'].get(categoria, {}).get('arquivos', 0) - sem_fila['categorias'].get(categoria, {}).get('arquivos', 0)
        # the copy of the file sent and its reading count as what they are; the plan, the state and the answer, as cadastro
        self.assertEqual({c: a_mais(c) for c in ('originais', 'derivados', 'corpus')}, {'originais': 1, 'derivados': 1, 'corpus': 5})
        self.assertNotEqual(alcance['confirmacao'], sem_fila['confirmacao'], 'a confirmação é do alcance com os lotes')
        movidas, remover = [], apagamento._remover_quarentena

        def anotar(root, manifesto):
            movidas.extend(manifesto['raizes'])
            return remover(root, manifesto)
        with mock.patch.object(apagamento, '_remover_quarentena', anotar):
            apagamento.apagar(self.root, self.item['id'], alcance['confirmacao'], quem='admin')
        destinos = {origem: destino for origem, destino in movidas}
        for lote in (publicado, recusado):
            self.assertRegex(destinos[f'{apagamento.FILA}/{lote}'], rf'^casos/{apagamento.QUARENTENA}/{self.item["id"]}/[0-9]+$')
            self.assertFalse((self.fila() / lote).exists())
        self.assert_apagado_sem_sobra()
        self.assertEqual(sorted(p.relative_to(self.root.resolve()).as_posix() for p in self.fila().rglob('*') if p.is_file()),
                         sorted(fica), 'o lote de outra apuração, o envio que chega e a trava do coordenador ficam')
        self.assertEqual(self.registros()[0]['totais'], alcance['totais'])
        guia = ' '.join((TESTES.parent / 'deploy/BACKUP.md').read_text(encoding='utf-8').split())
        self.assertIn('**Lixeira e apagamento definitivo:** a apuração só vai para a lixeira depois que a leitura dos envios dela '
                      'termina, e o apagamento definitivo da apuração leva junto os lotes dela que ficaram na fila', guia)
        # ...and the two limits the Maestro declared (04/12): the upload still arriving, and the cleaning of the 24 hours
        for trecho in ('**Dois limites declarados**', f'`{apagamento.FILA}/.novo_<id>`', 'não segura a lixeira',
                       'a limpeza só roda quando a fila volta a trabalhar', 'ficam além das 24 h',
                       'O apagamento definitivo da apuração não depende dessa limpeza: ele leva os lotes dela.'):
            self.assertIn(trecho, guia)

    def test_com_um_lote_em_curso_o_apagamento_e_recusado_e_nada_e_movido(self):
        confirmacao = self.token()
        for estado, no_registro in [(e, e) for e in fila_extracao.PENDENTES] + [('pausado', 'pausado'), ('X' * 40, 'estado fora do esperado'),
                                                                                  ('falha\n', 'estado fora do esperado')]:
            lote = self.lote(estado=estado, sobras=True)
            antes = self.arquivos_do(lote)
            with self.subTest(estado=estado):
                for chamada in (lambda: apagamento.alcance(self.root, self.item['id']),
                                lambda: apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')):
                    with self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(ValueError) as recusa:
                        chamada()
                    self.assertEqual(str(recusa.exception), apagamento.LEITURA_EM_CURSO)
                    linha, = aviso.output
                    self.assertIn(f'Apagamento definitivo {self.item["id"]} recusado: o lote {lote} da apuração alpha ainda está na '
                                  f'fila de extração ({no_registro}).', linha)
                    self.assertNotIn(NOME, linha)
                self.assert_inteiro_na_lixeira()
                self.assertEqual(self.arquivos_do(lote), antes)
            shutil.rmtree(self.fila() / lote)
        # ...and the monitoring guide says the sentence and the line of the log as they are, and what to do
        monitoramento = ' '.join((TESTES.parent / 'deploy/MONITORAMENTO.md').read_text(encoding='utf-8').split())
        no_guia = linha.split(':', 2)[2].replace(self.item['id'], '<item>').replace(lote, '<lote>').replace(
            'apuração alpha', 'apuração <caso>').replace('(estado fora do esperado).', '(<estado>)')
        for trecho in ('**Apagamento definitivo à espera da leitura:**', f'`{no_guia}`', f'`{apagamento.log.name}`',
                       '"' + apagamento.LEITURA_EM_CURSO.split('. ')[0] + '..."', 'reinicie a Mesa',
                       f'`{apagamento.FILA}/<lote>/estado.json`'):
            self.assertIn(trecho, monitoramento)
        # the batch in course of ANOTHER case holds nothing of this one
        self.lote(caso='beta', estado='processando')
        with self.assertNoLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.alcance(self.root, self.item['id'])['confirmacao'], confirmacao)

    def test_o_lote_de_estado_que_nao_se_le_sai_com_a_apuracao(self):
        """A coordinator that is alive rewrites the state whole, by a swap: a state that does not read is of a batch nobody
        is working on (a power loss, a hand). It names the case in its plan, and goes with it."""
        lotes = []
        for conteudo in (None, b'', b'\0' * 40, b'{', b'[]', b'null', b'{}', b'{"estado": 3}', b'{"estado": null}', b'{"estado": ["falha"]}'):
            lote = self.lote(estado=None, sobras=True)
            if conteudo is not None:
                (self.fila() / lote / 'estado.json').write_bytes(conteudo)
            lotes.append(lote)
        with self.assertNoLogs('vlado.apagamento', 'WARNING'):
            alcance = apagamento.alcance(self.root, self.item['id'])
        self.assertLessEqual({f'{apagamento.FILA}/{lote}' for lote in lotes}, set(alcance['raizes']))
        apagamento.apagar(self.root, self.item['id'], alcance['confirmacao'], quem='admin')
        self.assert_apagado_sem_sobra()
        self.assertEqual(self.onde_fica(NOME.encode(), MARCADOR.encode()), [])

    def test_o_lote_sem_plano_que_se_leia_nao_e_de_apuracao_nenhuma_fica_com_a_fila_e_o_registro_diz(self):
        confirmacao = self.token()
        monitoramento = ' '.join((TESTES.parent / 'deploy/MONITORAMENTO.md').read_text(encoding='utf-8').split())
        for conteudo in (None, b'', b'\0' * 40, b'{', b'[]', b'null', b'"alpha"', b'{}', b'{"lote": "x"}'):
            lote = self.lote(estado='falha', sobras=True)
            plano = self.fila() / lote / 'pedido.json'
            plano.unlink() if conteudo is None else plano.write_bytes(conteudo)
            with self.subTest(plano=conteudo):
                with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                    alcance = apagamento.alcance(self.root, self.item['id'])
                linha, = aviso.output
                self.assertIn(f'o lote {lote} da fila de extração não tem plano que se leia', linha)
                self.assertNotIn(f'{apagamento.FILA}/{lote}', alcance['raizes'])
                self.assertNotIn(NOME, linha)
                self.assertIn('`' + linha.split(':', 3)[3].strip().split(' (')[0].replace(lote, '<lote>') + '`', monitoramento)
                self.assertEqual(alcance['confirmacao'], confirmacao, 'nada dele conta')
            shutil.rmtree(self.fila() / lote)
        # the plan that reads and names another case, or none: not this one's, and nothing to say
        for conteudo in (b'{"caso": "beta"}', b'{"caso": null}', b'{"caso": 3}', b'{"caso": ["alpha"]}', b'{"caso": "ALPHA"}'):
            lote = self.lote(estado='falha')
            (self.fila() / lote / 'pedido.json').write_bytes(conteudo)
        with self.assertNoLogs('vlado.apagamento', 'WARNING'):
            self.assertEqual(apagamento.alcance(self.root, self.item['id'])['confirmacao'], confirmacao)

    def test_o_que_nao_e_pasta_de_lote_nao_e_lote(self):
        confirmacao = self.token()
        self.fila().mkdir(parents=True)
        (self.fila() / ('a' * 32)).write_bytes(b'{"caso": "alpha"}')  # a file with the name of a batch
        self.lote(estado='processando')  # ...and a batch in course, under a name that is not a batch's
        em_curso, = [p for p in self.fila().iterdir() if p.is_dir()]
        em_curso.rename(self.fila() / 'lote_de_outro_formato')
        fora = Path(tempfile.mkdtemp(prefix='vlado-fora-'))
        self.addCleanup(shutil.rmtree, fora, True)
        escrever_json(fora / 'pedido.json', {'caso': 'alpha'})
        escrever_json(fora / 'estado.json', {'estado': 'processando'})
        with ligacao(self.fila() / ('b' * 32), fora):  # a link is never followed: what it points to is not the queue's
            with self.assertNoLogs('vlado.apagamento', 'WARNING'):
                self.assertEqual(apagamento.alcance(self.root, self.item['id'])['confirmacao'], confirmacao)

    def test_sem_fila_ou_com_a_fila_vazia_o_alcance_e_o_de_antes(self):
        confirmacao = self.token()
        self.assertFalse(self.fila().exists())
        self.fila().mkdir(parents=True)
        self.assertEqual(self.token(), confirmacao)
        self.assertEqual(apagamento._lotes_da_fila(self.root.resolve(), 'alpha'), ([], {}))

    def test_so_a_apuracao_inteira_leva_os_lotes_e_so_ela_espera_a_leitura(self):
        """A batch is of the case, never of a conversation or of a round of it: their deletion neither takes it nor waits."""
        lixeira.restaurar(self.root, self.item['id'])
        with cadastro._trava(self.root):
            conversa = lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa', conversa=q.CHAT, rodadas=['R001'])
        em_curso, terminado = self.lote(estado='processando'), self.lote()
        with self.assertNoLogs('vlado.apagamento', 'WARNING'):
            alcance = apagamento.alcance(self.root, conversa['id'])
        self.assertEqual([r for r in alcance['raizes'] if r.startswith(apagamento.FILA)], [])
        apagamento.apagar(self.root, conversa['id'], alcance['confirmacao'], quem='admin')
        self.assertTrue(all(self.arquivos_do(lote) for lote in (em_curso, terminado)))

    def test_o_que_o_sistema_nao_deixa_ler_na_fila_e_dito_como_a_recusa_fixa_e_nunca_como_fila_vazia(self):
        confirmacao = self.token()
        lote = self.lote(sobras=True)
        ler, listar = apagamento.ler_json, os.scandir

        def sem_ler(arquivo):
            def falha(caminho):
                if Path(caminho) == self.fila() / lote / arquivo:
                    raise PermissionError(13, 'Permission denied', str(caminho))
                return ler(caminho)
            return mock.patch.object(apagamento, 'ler_json', falha)

        def sem_listar(caminho='.'):
            if Path(caminho) == self.fila():
                raise PermissionError(13, 'Permission denied', str(caminho))
            return listar(caminho)
        sem_alvo = self.root.resolve() / 'casos/pasta_que_nao_existe'

        @contextlib.contextmanager
        def fila_sem_alvo():  # the queue's folder is a link to nothing: not "no queue"
            guardada = self.fila().with_name('.fila_guardada')
            self.fila().rename(guardada)
            try:
                with ligacao(self.fila(), sem_alvo):
                    yield
            finally:
                guardada.rename(self.fila())
        casos = (('o plano', lambda: sem_ler('pedido.json')), ('o estado', lambda: sem_ler('estado.json')),
                 ('a pasta da fila', lambda: mock.patch.object(apagamento.os, 'scandir', sem_listar)),
                 ('a pasta da fila, que é uma ligação sem alvo', fila_sem_alvo))
        # ...in the deletion and, before it, in the reach the window asks for (N1 of the Coruja on e2690a4): the same refusal
        chamadas = (('ao conferir o item', lambda: apagamento.apagar(self.root, self.item['id'], confirmacao, quem='admin')),
                    ('ao consultar o alcance', lambda: lixeira.alcance(self.root, self.item['id'])))
        for nome, remendo in casos:
            for etapa, chamar in chamadas:
                with self.subTest(nao_se_le=nome, etapa=etapa):
                    with remendo(), self.assertLogs('vlado.apagamento', 'WARNING') as aviso, self.assertRaises(ValueError) as recusa:
                        chamar()
                    self.assertTrue(str(recusa.exception).startswith(apagamento.NADA_APAGADO), recusa.exception)
                    self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'apagamento_nao_comecou')
                    self.assertIn(f': falha {etapa} (', '\n'.join(aviso.output))
                    for proibido in (str(self.root.resolve()), 'pedido.json', 'estado.json', lote, 'Permission denied'):
                        self.assertNotIn(proibido, str(recusa.exception) + '\n'.join(aviso.output))
                    self.assert_inteiro_na_lixeira()
                    self.assertTrue(self.arquivos_do(lote))

    def test_a_queda_depois_de_separar_devolve_o_lote_ao_lugar_na_partida(self):
        """The batch is a root of the manifest like the others: the start reads it as one of the item's own places, and a
        crash before the point of no return puts it back, whole."""
        lote = self.lote(estado='falha', sobras=True)
        antes = {rel: (self.root / rel).read_bytes() for rel in self.arquivos_do(lote)}
        alcance = apagamento.alcance(self.root, self.item['id'])
        gravar, vezes = apagamento._gravar_manifesto, [0]

        def cai_no_ponto_sem_volta(root, manifesto):
            vezes[0] += 1
            if vezes[0] == 2:
                raise q.Queda()
            return gravar(root, manifesto)
        with mock.patch.object(apagamento, '_gravar_manifesto', cai_no_ponto_sem_volta), self.assertRaises(q.Queda):
            apagamento.apagar(self.root, self.item['id'], alcance['confirmacao'], quem='admin')
        manifesto, = self.manifestos()
        self.assertEqual(manifesto['fase'], 'renomeando')
        self.assertIn(f'{apagamento.FILA}/{lote}', [origem for origem, _ in manifesto['raizes']])
        self.assertFalse((self.fila() / lote).exists(), 'o lote estava na quarentena')
        self.assertEqual(apagamento.retomar(self.root)['desfeitos'], 1)
        self.assertEqual({rel: (self.root / rel).read_bytes() for rel in self.arquivos_do(lote)}, antes)
        self.assert_inteiro_na_lixeira()
        # ...and the batch that is not of the item's form is no place of the item: the start does not take it for one
        proprias = apagamento._origens_do_item(self.item)
        self.assertTrue(re.fullmatch(proprias, f'{apagamento.FILA}/{lote}'))
        for de_fora in (f'{apagamento.FILA}/.novo_sintetico', f'{apagamento.FILA}/{lote}/originais', apagamento.FILA,
                        f'{apagamento.FILA}/{lote.upper()}', f'{apagamento.FILA}/{lote}x'):
            self.assertIsNone(re.fullmatch(proprias, de_fora), de_fora)
        conversa = {'id': 'f' * 32, 'tipo': 'conversa', 'caso': 'alpha', 'conversa': q.CHAT}
        self.assertIsNone(re.fullmatch(apagamento._origens_do_item(conversa), f'{apagamento.FILA}/{lote}'))


class ComAMesaEAApuracaoDeVolta(ComFila, q.ComMesa):
    def setUp(self):
        super().setUp()
        lixeira.restaurar(self.root, self.item['id'])  # the fixture is born with the case in the trash: back, as in use
        self.subir_mesa()
        # The Mesa starts the queue's coordinator when it finds a pending batch as it begins to serve. An answer says it is
        # past that: a batch a test makes by hand afterwards stays as the test left it, with nobody reading it.
        self.assertEqual(self.post('gerenciar-listar', {})[0], 200)

    def recusada(self):
        status, recusa = self.post('excluir', {'tipo': 'caso', 'caso': 'alpha'})
        self.assertEqual((status, recusa.get('erro'), recusa.get('codigo')),
                         (400, lixeira.LEITURA_EM_ANDAMENTO, 'leitura_em_andamento'))
        self.assertEqual(lixeira.ativos(self.root), [], 'a apuração não foi à lixeira')
        self.assertTrue(self.no_catalogo())


class LixeiraTest(ComAMesaEAApuracaoDeVolta):
    """Mandar a apuração à lixeira, pela rota, com lotes feitos à mão em cada estado que a fila conhece."""

    def test_so_o_lote_pendente_desta_apuracao_segura_a_lixeira(self):
        de_outra = self.lote(caso='beta', estado='processando')
        terminados = [self.lote(estado=estado) for estado in fila_extracao.TERMINAIS]
        for estado in fila_extracao.PENDENTES:
            lote = self.lote(estado=estado)
            with self.subTest(estado=estado):
                self.recusada()
            shutil.rmtree(self.fila() / lote)
        # with nothing of it pending, it goes: the finished batches and the pending one of another case hold nothing
        status, resposta = self.post('excluir', {'tipo': 'caso', 'caso': 'alpha'})
        self.assertEqual((status, resposta.get('estado')), (200, 'excluido'), resposta)
        self.assertTrue(all(self.arquivos_do(lote) for lote in [de_outra, *terminados]), 'a lixeira não mexe na fila')

    def test_a_conversa_da_apuracao_nao_espera_a_leitura(self):
        self.lote(estado='processando')
        status, resposta = self.post('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': q.CHAT})
        self.assertEqual((status, resposta.get('estado')), (200, 'excluido'), resposta)
        self.assertEqual(self.post('restaurar', {'item': resposta['item']['id']})[0], 200)
        self.recusada()  # ...and the whole case still waits


@unittest.skipUnless(HAS_PYPDF, 'sem pypdf: o envio precisa de um PDF que passe pela extração')
class LixeiraELeituraTest(ComAMesaEAApuracaoDeVolta):
    """The two scenes the Coruja measured, through the real Mesa, with an upload whose reading is held by a signal."""

    def setUp(self):
        super().setUp()
        pasta = Path(tempfile.mkdtemp(prefix='vlado-envio-'))
        self.addCleanup(shutil.rmtree, pasta, True)
        self.pdf = pdf_sintetico(pasta / NOME, [MARCADOR, MARCADOR + ' Pagina 2.']).read_bytes()

    @contextlib.contextmanager
    def leitura_segura(self):
        """The reading of the file sent stays here (as a long OCR) until ``solta`` is set: ``(entrou, solta)``."""
        entrou, solta, real = threading.Event(), threading.Event(), cadastro.extrair_item

        def lendo(*args, **kwargs):
            entrou.set()
            solta.wait(90)
            return real(*args, **kwargs)
        with mock.patch.object(cadastro, 'extrair_item', lendo):
            try:
                yield entrou, solta
            finally:
                solta.set()

    def enviar(self):
        status, resposta = self.post('cadastrar', {'caso': 'alpha', 'aviso_sigilo': 1, 'natureza': 'sinteticos', 'assincrono': True,
                                                   'arquivos': [{'nome': NOME, 'base64': base64.b64encode(self.pdf).decode('ascii')}]})
        self.assertEqual((status, resposta.get('estado')), (200, 'enfileirado'), resposta)
        return resposta['lote']['lote']

    def estado_do(self, lote):
        return fila_extracao.consultar(self.root, lote=lote)['lote']

    def fim_do(self, lote):
        esperar(lambda: self.estado_do(lote)['estado'] in fila_extracao.TERMINAIS, 60, 'A leitura do lote não terminou.')
        # the copies of the batch go right after its final state: wait for them, to look at what stays for the 24 hours
        esperar(lambda: not any((self.fila() / lote / parte).exists() for parte in ('originais', 'derivados')), 30,
                'As cópias do lote não saíram depois do estado final.')
        return self.estado_do(lote)

    def documentos(self):
        return len(ler_json(self.root / 'casos/alpha/manifesto.json')['documentos'])

    def test_cena_2_com_envio_sendo_lido_a_apuracao_nao_vai_a_lixeira_e_o_documento_nao_se_perde(self):
        antes = self.documentos()
        with self.leitura_segura() as (entrou, solta):
            lote = self.enviar()
            self.assertTrue(entrou.wait(30), 'a leitura começou')
            self.assertEqual(fila_extracao.pendentes(self.root, 'alpha'), [lote])
            self.recusada()
            # only the whole case waits for the reading: a conversation of it goes to the trash, and comes back
            status, resposta = self.post('excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': q.CHAT})
            self.assertEqual((status, resposta.get('estado')), (200, 'excluido'), resposta)
            self.assertEqual(self.post('restaurar', {'item': resposta['item']['id']})[0], 200)
            solta.set()
            self.assertEqual(self.fim_do(lote)['estado'], 'publicado')
        self.assertEqual(self.documentos(), antes + 1, 'o documento enviado está na apuração')
        status, resposta = self.post('excluir', {'tipo': 'caso', 'caso': 'alpha'})  # the reading ended: now it goes
        self.assertEqual((status, resposta.get('estado')), (200, 'excluido'), resposta)
        self.assertEqual(self.post('restaurar', {'item': resposta['item']['id']})[0], 200)
        self.assertEqual(self.documentos(), antes + 1, 'e volta da lixeira com o documento')

    def test_cena_1_o_lote_lido_sai_com_a_apuracao_e_nem_o_nome_do_arquivo_fica_na_fila(self):
        lote = self.enviar()
        self.assertEqual(self.fim_do(lote)['estado'], 'publicado')
        do_lote = self.arquivos_do(lote)
        self.assertIn(f'{apagamento.FILA}/{lote}/estado.json', self.onde_fica(NOME.encode()), 'o nome fica no estado do lote')
        status, resposta = self.post('excluir', {'tipo': 'caso', 'caso': 'alpha'})
        self.assertEqual((status, resposta.get('estado')), (200, 'excluido'), resposta)
        item = resposta['item']['id']
        status, alcance = self.post('lixeira-alcance', {'item': item})
        self.assertEqual(status, 200, alcance)
        self.assertIn(f'{apagamento.FILA}/{lote}', alcance['raizes'])
        self.assertLessEqual(set(do_lote), set(apagamento.alcance(self.root, item)['_entradas']), 'o alcance conta o lote')
        status, resposta = self.post('lixeira-apagar', {'item': item, 'confirmacao': alcance['confirmacao'],
                                                        'nome': alcance['nome_para_confirmar']})
        self.assertEqual((status, resposta.get('estado')), (200, 'apagado'), resposta)
        self.assertTrue(apagamento.aguardar(60))
        self.assertFalse((self.fila() / lote).exists())
        self.assertEqual(self.onde_fica(NOME.encode(), self.pdf, MARCADOR.encode()), [], 'nem o nome, nem o arquivo, nem o texto lido')
        self.assertEqual((self.quarentena(), self.manifestos(), lixeira.ativos(self.root)), ([], [], []))

    def test_cena_1_com_a_apuracao_ja_na_lixeira_o_apagamento_espera_a_leitura_e_depois_leva_o_lote(self):
        """The case that is in the trash with a batch in course: the trash did not see a batch received in the very instant
        of the move, or the data came from a backup. Put there by hand, as the trash's own record."""
        with self.leitura_segura() as (entrou, solta):
            lote = self.enviar()
            self.assertTrue(entrou.wait(30), 'a leitura começou')
            inteiro = [rel for rel in self.arquivos_do(lote) if (self.root / rel).read_bytes() == self.pdf]
            self.assertTrue(inteiro and all('/originais/' in rel for rel in inteiro), 'o arquivo enviado está inteiro na fila enquanto é lido')
            with cadastro._trava(self.root):
                item = lixeira.adicionar(self.root, 'caso', 'alpha', 'Título alpha')['id']
            em_curso = self.estado_do(lote)['estado']
            self.assertIn(em_curso, fila_extracao.PENDENTES)
            for operacao, dados in (('lixeira-alcance', {'item': item}),
                                    ('lixeira-apagar', {'item': item, 'confirmacao': 'f' * 64, 'nome': 'Título alpha'})):
                with self.subTest(operacao=operacao):
                    with self.assertLogs('vlado.apagamento', 'WARNING') as aviso:
                        status, recusa = self.post(operacao, dados)
                    self.assertEqual((status, recusa.get('erro'), recusa.get('codigo')),
                                     (400, apagamento.LEITURA_EM_CURSO, 'leitura_em_curso'))
                    self.assertIn(f'o lote {lote} da apuração alpha ainda está na fila de extração ({em_curso}).',
                                  '\n'.join(aviso.output))
                    self.assertEqual((self.quarentena(), self.manifestos()), ([], []), 'nada foi movido')
                    self.assertTrue((self.root / inteiro[0]).is_file() and (self.root / 'casos/alpha').is_dir())
            solta.set()
            fim = self.fim_do(lote)
        self.assertEqual(fim['estado'], 'falha', 'a apuração está na lixeira: o lote é recusado no fim da leitura')
        self.assertIn(f'{apagamento.FILA}/{lote}/estado.json', self.onde_fica(NOME.encode()))
        status, alcance = self.post('lixeira-alcance', {'item': item})
        self.assertEqual(status, 200, alcance)
        self.assertIn(f'{apagamento.FILA}/{lote}', alcance['raizes'])
        status, resposta = self.post('lixeira-apagar', {'item': item, 'confirmacao': alcance['confirmacao'],
                                                        'nome': alcance['nome_para_confirmar']})
        self.assertEqual((status, resposta.get('estado')), (200, 'apagado'), resposta)
        self.assertTrue(apagamento.aguardar(60))
        self.assertFalse((self.fila() / lote).exists())
        self.assertEqual(self.onde_fica(NOME.encode(), self.pdf, MARCADOR.encode()), [], 'nem o nome, nem o arquivo, nem o texto lido')
        self.assertFalse((self.root / 'casos/alpha').exists())


if __name__ == '__main__':
    unittest.main()
