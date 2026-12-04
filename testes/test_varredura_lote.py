"""Varredura de queda do envio de um lote pela fila de extração (critério 2 do lançamento): matar a Mesa em qualquer
ponto do cadastro não exige intervenção manual.

Para cada ponto de ``PONTOS``, a Mesa de outro processo (``apoio_varredura_lote.py``: o mesmo caminho de ``main``,
provedor simulado, dados sintéticos) recebe um lote de três arquivos (dois PDF com texto e um .txt), para no ponto e é
morta (TerminateProcess no Windows, SIGKILL no Linux). Outra Mesa na mesma pasta, como o reinício do Compose, tem de:
- subir e deixar a trava de cadastro livre;
- publicar o lote uma vez só, sem ninguém mexer (do ponto ``enfileirado`` em diante: o lote já estava na fila), ou não
  ter nada dele (``recebido``: o envio não chegou a ser lote, e o cliente não recebeu resposta);
- não deixar nada pela metade: nem pasta de preparo do cadastro, nem pasta de cadastro sem manifesto, nem cópias na fila
  de um lote terminado; o manifesto com cada documento uma vez;
- aceitar o mesmo lote de novo como duplicata (ou como novo, no ``recebido``).
No ponto ``processo`` (extração em processos separados, como na Mesa de produção), o processo de extração órfão da
Mesa morta também termina sozinho.
O ``.novo_*`` do ponto ``recebido`` fica na fila até completar uma hora (fila_extracao._recuperar); não é lote nem
aparece para ninguém.
Suíte lenta (cerca de 140 s; ver suite_lenta.txt)."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
import cadastrar_documentos  # noqa: E402
import fila_extracao  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402
from test_extracao_cadastro_pdf import HAS_PYPDF, pdf_sintetico  # noqa: E402
from test_fila_extracao import vivo  # noqa: E402
import test_trava_queda as queda  # noqa: E402
import trava_cadastro  # noqa: E402

AUXILIAR = TESTES / 'apoio_varredura_lote.py'
PONTOS = ('recebido', 'enfileirado', 'extraindo', 'extraido', 'publicando', 'renomeado', 'manifesto', 'publicado',
          'terminado', 'processo')
NOVOS = 3


@unittest.skipUnless(HAS_PYPDF, 'Instalar requirements.txt para testar extração real')
class VarreduraLoteTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = Path(pasta.name)
        arquivos = [('a.pdf', pdf_sintetico(self.pasta / 'a.pdf', ['Marcador sintetico a, pagina 1.',
                                                                    'Marcador sintetico a, pagina 2.']).read_bytes()),
                    ('b.pdf', pdf_sintetico(self.pasta / 'b.pdf', ['Marcador sintetico b.']).read_bytes()),
                    ('c.txt', 'Documento sintético c, para a varredura de queda.'.encode('utf-8'))]
        self.lote = {'caso': 'alpha', 'aviso_sigilo': 1, 'natureza': 'sinteticos',
                     'arquivos': [{'nome': nome, 'base64': base64.b64encode(dados).decode('ascii')}
                                  for nome, dados in arquivos]}

    def mesa_parada(self, root, ponto, marca):
        extracao = ('--extracao', 'processos') if ponto == 'processo' else ()
        with mock.patch.object(queda, 'AUXILIAR', AUXILIAR):
            return queda.Mesa(self, root, '--ponto', ponto, '--marca', str(marca), *extracao)

    def conferir(self, ponto):
        temp, root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        antes = cadastrar_documentos.inventario(root, 'alpha')['total_documentos']
        marca = self.pasta / f'marca_{ponto}.json'
        mesa = self.mesa_parada(root, ponto, marca)
        envio, _ = queda.QuedaTest.enviar_em_segundo_plano(self, mesa, 'cadastrar', {**self.lote, 'assincrono': True})
        queda.esperar(lambda: marca.exists() or mesa.proc.poll() is not None, 60, f'o envio não chegou ao ponto {ponto}')
        self.assertIsNone(mesa.proc.poll(), (ponto, mesa.texto()[1][-2000:]))
        marcado = json.loads(marca.read_text(encoding='utf-8'))
        mesa.matar()  # TerminateProcess / SIGKILL: no orderly shutdown
        envio.join(10)
        if ponto == 'processo':  # the orphan extraction process ends on its own (its input closed with the Mesa)
            queda.esperar(lambda: not vivo(marcado['trabalhador']), 60,
                          f'o processo de extração {marcado["trabalhador"]} seguiu vivo depois da Mesa')

        nova = queda.Mesa(self, root, *(('--extracao', 'processos') if ponto == 'processo' else ()))
        if ponto == 'recebido':
            self.assertEqual(nova.fila(), [], ponto)
            esperado_corpus = 'alpha_v2'
            status, recibo = nova.post('cadastrar', self.lote, prazo=120)
            self.assertEqual((status, recibo.get('novos'), recibo.get('corpus_id')), (200, NOVOS, 'alpha_v2'), recibo)
        else:
            queda.esperar(lambda: [l['estado'] for l in nova.fila()] == ['publicado'], 120,
                          f'{ponto}: o lote interrompido não foi publicado pela Mesa reiniciada: {nova.fila()}')
            (interrompido,) = nova.fila()
            self.assertEqual((interrompido['recibo']['novos'], interrompido['recibo']['corpus_id']),
                             (NOVOS, 'alpha_v2'), ponto)
            esperado_corpus = 'alpha_v2'
            status, recibo = nova.post('cadastrar', self.lote, prazo=120)  # published once: the same files again
            self.assertEqual((status, recibo.get('novos'), recibo.get('duplicados'), recibo.get('corpus_id')),
                             (200, 0, NOVOS, esperado_corpus), recibo)
        status, inventario = nova.post('inventario', {'caso': 'alpha'})
        self.assertEqual((status, inventario['total_documentos']), (200, antes + NOVOS), ponto)
        manifesto = json.loads((root / 'casos/alpha/manifesto.json').read_text(encoding='utf-8'))
        ids = [d['id'] for d in manifesto['documentos']]
        self.assertEqual(len(ids), len(set(ids)), ponto)
        cadastros = sorted(p.name for p in (root / 'casos/alpha/cadastros').iterdir())
        # The fixture's, this batch's and, after a kill past the queue, the duplicate resend's: each with its receipt.
        self.assertEqual(len(cadastros), 2 if ponto == 'recebido' else 3, (ponto, cadastros))
        for cadastro in cadastros:
            self.assertTrue((root / 'casos/alpha/cadastros' / cadastro / 'recibo.json').is_file(), (ponto, cadastro))
        self.assertEqual([p.name for p in (root / 'casos').iterdir() if p.name.startswith('.lote_')], [], ponto)
        for pasta in fila_extracao.pasta_fila(root).iterdir():
            if fila_extracao.ID_LOTE.fullmatch(pasta.name):
                self.assertFalse((pasta / 'originais').exists() or (pasta / 'derivados').exists(), (ponto, pasta.name))
        nova.desligar(self)
        self.assertEqual(trava_cadastro.ler_dono(root)['estado'], 'livre', ponto)

    def test_varredura(self):
        for ponto in PONTOS:
            with self.subTest(ponto=ponto):
                self.conferir(ponto)


if __name__ == '__main__':
    unittest.main()
