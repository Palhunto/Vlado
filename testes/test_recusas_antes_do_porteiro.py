"""As recusas da pergunta que não dependem do classificador de escopo vêm ANTES dele (pedido do Maestro sobre 5c72a163).

O classificador de escopo (item 13, camada c) é uma chamada paga, que entra no gasto do mês. Conversas._conferir_pedido
reúne as recusas que não dependem dele:
- as observações humanas;
- a pergunta do convite em andamento e as execuções simultâneas;
- a conversa: dono, apuração, teto de complementos, lote em leitura, execução ou cadastro em curso;
- a atualização do corpus, o caderno e as diligências.
_perguntar a chama antes do classificador e de novo sob a trava, para a corrida. Cada teste confere a recusa e que o
classificador não foi chamado; a pergunta recusada sem chamada também devolve a vaga do ritmo. Dados sintéticos; servidor
simulado (test_codex_integracao.FakeServer), sem modelo e sem rede.
"""
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
from codex_apuracao import ACTIVE  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import erros  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, esperar, PRAZO_DA_PREPARACAO_S  # noqa: E402
import test_lote_antes_do_porteiro as lote  # noqa: E402 - o ambiente (setUp, classificadas); o módulo, para não repetir os testes dele

PERGUNTA = lote.PERGUNTA
CONVITE = 'convite-sintetico'


class RecusasAntesDoPorteiroTest(unittest.TestCase):
    setUp = lote.LoteAntesDoPorteiroTest.setUp
    classificadas = lote.LoteAntesDoPorteiroTest.classificadas

    def em_execucao(self, dono=None, caso='alpha'):
        """A conversation whose first turn is running (the fixture's provider runs one at a time); cancelled at the end."""
        identifier = self.manager.perguntar({'caso': caso, 'pergunta': PERGUNTA}, dono=dono)['conversa']
        meta = lambda: self.manager.contexts[identifier]['meta']  # noqa: E731
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        self.assertEqual(meta()['estado'], 'executando', meta().get('situacao'))
        manager = self.manager
        self.addCleanup(lambda: (manager.cancelar(identifier), aguardar_fim(manager, identifier)))
        return identifier

    def parada(self, dono=None):
        """A conversation of 'alpha' with its first round (R001), stopped: a question to it is a complement."""
        identifier = self.manager.perguntar({'caso': 'alpha', 'pergunta': PERGUNTA}, dono=dono)['conversa']
        meta = lambda: self.manager.contexts[identifier]['meta']  # noqa: E731
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE, PRAZO_DA_PREPARACAO_S)
        self.manager.cancelar(identifier)
        aguardar_fim(self.manager, identifier)
        self.assertEqual(meta()['rodadas'], ['R001'])
        return identifier

    def configurar(self, chave, valores):
        config = ler_json(self.root / 'configuracao.json')
        config[chave] = valores
        escrever_json(self.root / 'configuracao.json', config)

    def conversas(self):
        pasta = self.manager.folder
        return set(self.manager.contexts), sorted(p.name for p in pasta.iterdir()) if pasta.exists() else []

    def sem_chamada_paga(self, dados, excecao=ValueError, dono=None):
        """The refusal of the question, with no call to the classifier and nothing left behind."""
        antes, conversas = len(self.classificadas()), self.conversas()
        with self.assertRaises(excecao) as pego:
            self.manager.perguntar({'pergunta': PERGUNTA, **dados}, dono=dono)
        self.assertEqual(len(self.classificadas()), antes, f'nenhuma chamada paga para a pergunta recusada: {pego.exception}')
        self.assertEqual(self.conversas(), conversas, 'nenhuma conversa nova')
        return str(pego.exception)

    def test_conversa_em_execucao_e_a_vaga_do_ritmo_volta(self):
        identifier = self.em_execucao()  # one question in the rate's window of 6
        for _ in range(8):  # without the slot back, the 6th would be refused by the rate instead
            self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'conversa': identifier}),
                             'Esta conversa já tem uma execução ativa.')

    def test_convite_com_pergunta_em_andamento(self):
        self.em_execucao(dono=CONVITE)
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha'}, dono=CONVITE),
                         'Já há uma pergunta em andamento para este convite. Aguarde a resposta ou cancele.')

    def test_execucoes_simultaneas_da_conta(self):
        self.configurar('orcamento', {'execucoes_simultaneas_por_conta': 1})
        self.em_execucao()
        recusa = self.sem_chamada_paga({'caso': 'beta'})
        self.assertTrue(recusa.startswith('Já há 1 pergunta em andamento nesta conta.'), recusa)

    def test_conversa_de_outra_apuracao_de_outro_dono_e_a_que_nao_existe(self):
        identifier = self.parada()
        self.assertEqual(self.sem_chamada_paga({'caso': 'beta', 'conversa': identifier}),
                         'Conversa pertence a outro caso; abra uma nova conversa.')
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'conversa': identifier}, dono=CONVITE),
                         'Conversa indisponível para este acesso.')
        self.sem_chamada_paga({'caso': 'alpha', 'conversa': 'f' * 32}, excecao=FileNotFoundError)

    def test_observacoes_invalidas(self):
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'observacoes_humanas': {}}), 'Seleção de observações inválida.')
        selecao = {'rodada': 'R009', 'revisao': 'v1', 'geracao_achados': 'g1', 'selecoes': []}  # a round that does not exist
        self.sem_chamada_paga({'caso': 'alpha', 'observacoes_humanas': selecao}, excecao=(ValueError, OSError))

    def test_teto_de_complementos(self):
        identifier = self.parada()
        self.configurar('limites', {'complementos_por_conversa': 1})
        recusa = self.sem_chamada_paga({'caso': 'alpha', 'conversa': identifier})
        self.assertEqual(erros.codigo_de(recusa)[0], 'complementos_demais')
        bruto = ''.join(p.read_text(encoding='utf-8') for p in (self.root / 'registro_teste/travas').glob('*.jsonl'))
        self.assertEqual([(e['camada'], e['categoria']) for e in map(json.loads, bruto.splitlines())], [('b', 'complementos')],
                         'o evento da trava uma vez só')

    def test_conversa_recebendo_documentos(self):
        identifier = self.parada()
        ctx = self.manager.contexts[identifier]
        ctx['documentos_em_cadastro'] = True
        self.addCleanup(ctx.pop, 'documentos_em_cadastro', None)
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'conversa': identifier}),
                         'Esta conversa está recebendo documentos. Aguarde o fim do cadastro para perguntar.')

    def test_atualizacao_do_corpus_caderno_e_diligencias(self):
        # Without a conversation the refusal came after the new conversation was created, and that one stayed behind.
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'atualizar_corpus': {}}),
                         'Selecione uma conversa e confira a nova versão do corpus.')
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'registros_caderno': []}), 'Selecione de 1 a 20 registros humanos.')
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'diligencias': []}), 'Selecione de 1 a 20 diligências para retomar.')
        identifier = self.parada()  # continuidade.preparar refuses a round with no findings published
        self.assertEqual(self.sem_chamada_paga({'caso': 'alpha', 'conversa': identifier, 'atualizar_corpus': {}}),
                         'Conclua uma rodada com achados publicados antes de continuar com novos documentos.')

    def test_duas_perguntas_juntas_na_mesma_conversa_abrem_uma_execucao_so(self):
        """The race: both pass the check before the classifier, both call it, and the check under the lock refuses one."""
        identifier = self.parada()
        barreira = threading.Barrier(2, timeout=20)
        original = self.rpc.call

        def classificar_junto(method, params, *args, **kwargs):
            resposta = original(method, params, *args, **kwargs)
            if method == 'scope/classify':
                barreira.wait()  # both questions are past the check before the classifier
            return resposta
        resultados = []

        def perguntar():
            try:
                resultados.append(self.manager.perguntar({'caso': 'alpha', 'conversa': identifier, 'pergunta': PERGUNTA}))
            except ValueError as exc:
                resultados.append(exc)
        with patch.object(self.rpc, 'call', classificar_junto):
            fios = [threading.Thread(target=perguntar) for _ in range(2)]
            for fio in fios:
                fio.start()
            for fio in fios:
                fio.join(60)
        self.addCleanup(lambda: (self.manager.cancelar(identifier), aguardar_fim(self.manager, identifier)))
        aceitas = [r for r in resultados if isinstance(r, dict)]
        recusas = [str(r) for r in resultados if isinstance(r, Exception)]
        self.assertEqual((len(aceitas), recusas), (1, ['Esta conversa já tem uma execução ativa.']))
        self.assertEqual(len(self.classificadas()), 3,
                         'a pergunta que abriu a conversa e as duas da corrida: a chamada da recusada é o custo da corrida')


if __name__ == '__main__':
    unittest.main()
