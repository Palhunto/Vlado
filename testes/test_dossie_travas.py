"""A geração do dossiê pelo servidor, cada passo com a sua trava (``rotas_dossie.gerar``; ordem do Maestro, passos do Prumo em ``dossies``):
planejar sob a trava compartilhada, preparar sem trava, gravar sob a exclusiva, e planejar de novo se a apuração mudou no meio. Trava da Mesa de
verdade (``trava_cadastro.TravaDaMesa``) e a apuração sintética das provas do dossiê; sem modelo, rede nem navegador."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import os
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import comum  # noqa: E402
import dossies  # noqa: E402
import indice_sqlite  # noqa: E402
import rotas_dossie  # noqa: E402
import trava_cadastro  # noqa: E402
from test_dossie import Base, CONTA  # noqa: E402


PASSOS = ('planejar', 'preparar', 'gravar')


class GerarComTravasTest(Base):
    def setUp(self):
        super().setUp()
        verdadeiros = {nome: getattr(dossies, nome) for nome in PASSOS}
        self.addCleanup(self.nada_fica_remendado, verdadeiros)  # the first cleanup registered: it runs after all the others
        self.trava = trava_cadastro.TravaDaMesa()
        sem_recortador = patch.object(dossies, '_recortador_padrao', return_value=None)  # no isolated process in these tests
        sem_recortador.start()
        self.addCleanup(sem_recortador.stop)
        self.passos = []  # (passo, trava, escopo do pedido)

    def nada_fica_remendado(self, verdadeiros):
        """A patch of a step of dossies left behind would follow into the next modules of the same process (it did: test_dossies, 15 tests,
        after test_o_preparo_nao_segura_aberto_o_indice_da_rodada; full suite on the candidate, 12/12)."""
        sobrando = [nome for nome in PASSOS if getattr(dossies, nome) is not verdadeiros[nome]]
        for nome in sobrando:
            setattr(dossies, nome, verdadeiros[nome])  # put back, so that only this test fails
        self.assertEqual(sobrando, [], 'remendo de dossies que sobrou depois do teste')

    def estado(self):
        return 'exclusiva' if self.trava.locked() else 'compartilhada' if self.trava._leitores else 'nenhuma'

    def observar(self, falhas_no_gravar=0, ao_preparar=None):
        """Each step of dossies records the lock held when it runs and the request scope it runs in; the first ``falhas_no_gravar`` records
        meet a case that changed meanwhile."""
        verdadeiros = {nome: getattr(dossies, nome) for nome in PASSOS}
        falhas = [falhas_no_gravar]

        def planejar(*args, **kwargs):
            self.passos.append(('planejar', self.estado(), id(comum._PEDIDO.get())))
            return verdadeiros['planejar'](*args, **kwargs)

        def preparar(*args, **kwargs):
            self.passos.append(('preparar', self.estado(), id(comum._PEDIDO.get())))
            if ao_preparar:
                ao_preparar()
            return verdadeiros['preparar'](*args, **kwargs)

        def gravar(*args, **kwargs):
            self.passos.append(('gravar', self.estado(), id(comum._PEDIDO.get())))
            if falhas[0]:
                falhas[0] -= 1
                raise dossies.GeracaoDesatualizada('sintética: o número da geração mudou')
            return verdadeiros['gravar'](*args, **kwargs)
        for nome, funcao in zip(PASSOS, (planejar, preparar, gravar)):
            remendo = patch.object(dossies, nome, funcao)
            remendo.start()
            self.addCleanup(remendo.stop)

    def pedido(self, **mudancas):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id'], **mudancas}

    def gerar(self, data, casos=None):
        return rotas_dossie.gerar(self.root, 'dossie-gerar-interno', data, CONTA, casos, self.trava)

    def preparos(self):
        return sorted(p.name for p in (self.root / 'casos/alpha/dossies').glob('.preparacao_*'))

    def test_cada_passo_com_a_sua_trava_e_os_tres_no_mesmo_pedido(self):
        self.observar()
        g = self.gerar(self.pedido())
        self.assertTrue(g['pacote_sha256'])
        self.assertEqual([(p, t) for p, t, _ in self.passos], [('planejar', 'compartilhada'), ('preparar', 'nenhuma'), ('gravar', 'exclusiva')])
        escopos = {e for _, _, e in self.passos}
        self.assertEqual(len(escopos), 1)  # one comum.pedido: the hash read in planejar is the one gravar checks by the file's identity
        self.assertNotEqual(escopos, {id(None)})
        self.assertFalse(self.trava.locked() or self.trava._leitores)
        self.assertEqual(self.preparos(), [])

    def test_uma_escrita_passa_enquanto_o_pacote_e_preparado(self):
        """The point of it: the package (up to 512 MB) no longer holds the Mesa's exclusive lock while it is written."""
        passou = []

        def outra_escrita():
            escrita = threading.Thread(target=lambda: passou.append(self.trava.acquire(timeout=5) and (self.trava.release() or True)))
            escrita.start()
            escrita.join(10)
        self.observar(ao_preparar=outra_escrita)
        self.gerar(self.pedido())
        self.assertEqual(passou, [True])

    def test_a_apuracao_que_mudou_no_meio_e_planejada_de_novo(self):
        self.observar(falhas_no_gravar=1)
        with self.assertLogs('vlado.rotas_dossie', 'WARNING') as registro:
            g = self.gerar(self.pedido())
        self.assertTrue(g['pacote_sha256'])
        self.assertEqual([p for p, _, _ in self.passos], ['planejar', 'preparar', 'gravar'] * 2)
        self.assertEqual(len({e for _, _, e in self.passos[:3]} | {e for _, _, e in self.passos[3:]}), 2)  # a new request scope per attempt
        self.assertIn('tentativa 1 de 3', registro.output[0])
        self.assertEqual(dossies.listar(self.root, 'alpha', self.record['id'], 'interno')['total'], 1)
        self.assertEqual(self.preparos(), [])  # the discarded preparation left nothing

    def test_cada_tentativa_tem_pedido_proprio_mesmo_dentro_de_outro(self):
        """With an outer request scope (a caller that opened one), each attempt still starts a scope of its own: what the first one hashed is
        not taken for granted by the second, which follows a change of the case."""
        self.observar(falhas_no_gravar=1)
        with comum.pedido(), self.assertLogs('vlado.rotas_dossie', 'WARNING'):
            de_fora = id(comum._PEDIDO.get())
            self.gerar(self.pedido())
        primeira, segunda = {e for _, _, e in self.passos[:3]}, {e for _, _, e in self.passos[3:]}
        self.assertEqual((len(primeira), len(segunda)), (1, 1))
        self.assertNotEqual(primeira, segunda)
        self.assertNotIn(de_fora, primeira | segunda)

    def test_tres_mudancas_seguidas_recusam_sem_gravar_nada(self):
        self.observar(falhas_no_gravar=rotas_dossie.TENTATIVAS_DE_GERAR)
        with self.assertLogs('vlado.rotas_dossie', 'WARNING') as registro, \
                self.assertRaisesRegex(ValueError, 'mudou durante a geração do dossiê; gere de novo'):
            self.gerar(self.pedido())
        self.assertEqual(len(registro.output), rotas_dossie.TENTATIVAS_DE_GERAR)
        self.assertEqual(dossies.listar(self.root, 'alpha', self.record['id'], 'interno')['total'], 0)
        self.assertEqual(self.preparos(), [])
        self.assertFalse(self.trava.locked() or self.trava._leitores)

    def test_a_mesma_tentativa_devolve_a_geracao_sem_preparar_outra(self):
        data = self.pedido()
        primeira = self.gerar(data)
        self.observar()
        self.assertEqual(self.gerar(data)['id'], primeira['id'])
        self.assertEqual([p for p, _, _ in self.passos], ['planejar'])

    def test_a_pasta_de_preparo_e_a_que_a_partida_varre(self):
        """N3 of the Coruja on c0af8f62: the preparation folder a crash leaves (up to 512 MB) must be the one the start removes. The real
        dossies.preparar, seen from inside gravar: one folder, with the name and in the place that trava_cadastro.recuperar sweeps."""
        vistos = []
        verdadeiro = dossies.gravar

        def gravar(root, preparado, conta=None):
            vistos.extend(sorted((self.root / 'casos/alpha/dossies').glob('.preparacao_*')))
            return verdadeiro(root, preparado, conta)
        with patch.object(dossies, 'gravar', gravar):
            self.gerar(self.pedido())
        self.assertEqual(len(vistos), 1)
        self.assertRegex(vistos[0].name, trava_cadastro.PREPARO_DO_DOSSIE)
        self.assertIn(('casos/alpha/dossies', vistos[0].parent), trava_cadastro._pastas_de_dossie(self.root))

    def test_o_teto_de_preparos_recusa_na_hora_e_a_vaga_volta(self):
        self.observar()
        tomadas = 0
        while rotas_dossie._VAGAS_DE_PREPARO.acquire(blocking=False):  # other generations preparing right now
            tomadas += 1
        try:
            self.assertEqual(tomadas, rotas_dossie.PREPAROS_SIMULTANEOS)
            with self.assertRaisesRegex(ValueError, 'Outras gerações do dossiê estão sendo preparadas'):
                self.gerar(self.pedido())
            self.assertEqual(self.passos, [])  # refused before planning (N3 of the Coruja on d1bddebb)
            self.assertEqual(self.preparos(), [])
            self.assertEqual(dossies.listar(self.root, 'alpha', self.record['id'], 'interno')['total'], 0)
        finally:
            for _ in range(tomadas):
                rotas_dossie._VAGAS_DE_PREPARO.release()
        with patch.object(dossies, 'gravar', side_effect=dossies.GeracaoDesatualizada('sintética')), self.assertLogs('vlado.rotas_dossie'), \
                self.assertRaisesRegex(ValueError, 'mudou durante a geração'):
            self.gerar(self.pedido())  # three changes: the slot comes back each time
        self.assertTrue(self.gerar(self.pedido())['pacote_sha256'])  # a slot again: it generates (before: an equal one would come back as made)
        livres = 0
        while rotas_dossie._VAGAS_DE_PREPARO.acquire(blocking=False):  # every slot came back, after a success and after three changes
            livres += 1
        for _ in range(livres):
            rotas_dossie._VAGAS_DE_PREPARO.release()
        self.assertEqual(livres, rotas_dossie.PREPAROS_SIMULTANEOS)

    def test_o_preparo_nao_segura_aberto_o_indice_da_rodada(self):
        """N1 of the Coruja on d1bddebb (measured on Windows): the request of the attempt kept the connection to the round's index open through the
        preparation, and the definitive deletion of that apuração meanwhile was refused with "arquivo em uso". Here the index file is moved away
        and back during the preparation: on Windows that fails while a connection is open."""
        abertas_no_plano, durante = [], []
        real = dossies.planejar

        def planejar(*args, **kwargs):
            plano = real(*args, **kwargs)
            abertas_no_plano.append(len(comum._PEDIDO.get().get(rotas_dossie.CONEXOES_DO_INDICE, {})))
            return plano

        indices = sorted((self.root / 'execucoes').rglob('apuracao.sqlite'))
        self.assertTrue(indices)

        def no_preparo():
            escopo = comum._PEDIDO.get()
            durante.append((escopo.get('ao_sair'), rotas_dossie.CONEXOES_DO_INDICE in escopo))
            for indice in indices:
                fora = indice.with_name('fora.sqlite')
                os.replace(indice, fora)  # PermissionError on Windows while the Mesa holds it open
                os.replace(fora, indice)

        contando = patch.object(dossies, 'planejar', planejar)
        contando.start()
        self.addCleanup(contando.stop)  # a cleanup, not a with: observar's patch on top of it stops in a cleanup too, and must stop first (it
        # put back this wrapper in dossies, for the modules after this one: test_dossies, full suite on the candidate, 12/12)
        self.observar(ao_preparar=no_preparo)
        self.assertTrue(self.gerar(self.pedido())['pacote_sha256'])  # gravar opens the index again if it needs it
        self.assertEqual(abertas_no_plano, [1])  # the plan did open it (the test is not empty)
        self.assertEqual(durante, [([], False)])

    def test_o_nome_das_conexoes_e_o_do_indice(self):
        """``rotas_dossie.CONEXOES_DO_INDICE`` names the memo where ``indice_sqlite`` keeps the request's connections, and ``indice_sqlite`` is the
        only one that leaves something open in the request (``comum.ao_sair``): ``comum.fechar_agora`` forgets only the memos it is told."""
        self.assertIn(f"memo('{rotas_dossie.CONEXOES_DO_INDICE}')", Path(indice_sqlite.__file__).read_text(encoding='utf-8'))
        scripts = Path(comum.__file__).parent
        quem = sorted(p.name for p in scripts.glob('*.py') if 'ao_sair(' in p.read_text(encoding='utf-8') and p.name != 'comum.py')
        self.assertEqual(quem, ['indice_sqlite.py'])

    def test_a_apuracao_fora_do_alcance_da_conta_nao_planeja(self):
        self.observar()
        with self.assertRaises(ValueError):
            self.gerar(self.pedido(), casos=['outra'])
        self.assertEqual(self.passos, [])
        self.assertFalse(self.trava.locked() or self.trava._leitores)


if __name__ == '__main__':
    unittest.main()
