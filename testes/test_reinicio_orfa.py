"""Reinício com perguntas em andamento (QA da Sonda sobre 96857ca7, 18/12/2026): a Mesa morta com duas perguntas no meio de
etapas diferentes volta sem prender ninguém e sem perder etapa.

A Mesa de outro processo (``apoio_reinicio_orfa.py``: ServidorAPI de verdade, agente sintético, sem rede nem chave) faz duas
perguntas pela mesma conta, uma parada no meio da busca e outra no plano, e é morta (TerminateProcess no Windows, SIGKILL
no Linux). Outra Mesa na mesma pasta, como o reinício do Compose, tem de:
- listar as duas como interrompidas pelo reinício e retomáveis sem abrir nenhuma (o estado das rodadas ainda diz
  «executando»: quem diz é a conversa, deploy/MONITORAMENTO.md);
- não contar as órfãs no teto de perguntas simultâneas da conta: duas novas passam, a terceira é recusada pelo teto;
- ao abrir cada uma, marcar a sua rodada, e a cópia de fecho, como interrompida pelo reinício;
- retomar cada uma da etapa em que parou, na mesma rodada, até concluir, com a tentativa interrompida registrada.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
from agente_api_sintetico import AgenteSintetico  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador, esperar  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import erros  # noqa: E402
from inferencia_api import ServidorAPI  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402

AUXILIAR = TESTES / 'apoio_reinicio_orfa.py'
CONTA = 'conta-sintetica'
PONTOS = (('busca', 'busca:1'), ('plano', 'plano:0'))  # the stage each question resumes from, and where it is killed


class ReinicioComPerguntasEmAndamentoTest(unittest.TestCase):
    def setUp(self):
        temp, self.root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {
            **config, 'provedor': 'anthropic', 'modelo_preferido': None,
            'orcamento': {'execucoes_simultaneas_por_conta': 2, 'execucoes_simultaneas': 4}})
        ambiente = mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-sintetica'})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def matar_com_as_perguntas_paradas(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        marca, erro = Path(pasta.name) / 'marca.json', Path(pasta.name) / 'stderr.txt'
        with erro.open('wb') as saida_de_erro:
            processo = subprocess.Popen([sys.executable, str(AUXILIAR), str(self.root), str(marca), CONTA,
                                         *(ponto for _, ponto in PONTOS)],
                                        stdout=subprocess.DEVNULL, stderr=saida_de_erro)
        self.addCleanup(lambda: processo.poll() is None and (processo.kill(), processo.wait(15)))
        esperar(lambda: marca.exists() or processo.poll() is not None, 120, 'a Mesa não parou as perguntas')
        if processo.poll() is not None:
            self.fail('a Mesa terminou antes de parar as perguntas: '
                      + erro.read_text(encoding='utf-8', errors='replace')[-2000:])
        processo.kill()  # TerminateProcess / SIGKILL: no orderly shutdown
        processo.wait(15)
        return json.loads(marca.read_text(encoding='utf-8'))['conversas']

    def test_orfas_nao_prendem_a_conta_e_cada_uma_retoma_da_sua_etapa(self):
        conversas = self.matar_com_as_perguntas_paradas()
        agente = AgenteSintetico('anthropic')
        mesa = Conversas(self.root, lambda r, callback: ServidorAPI(r, callback,
                                                                     criar_provedor=lambda inferencia, chave: agente))
        self.addCleanup(encerrar_gerenciador, mesa)

        lista = {c['id']: c for c in mesa.listar('alpha')['conversas']}
        rodadas = {}
        for conversa in conversas:
            item = lista[conversa]
            self.assertEqual((item['estado'], item['situacao']['causa'], item['retomavel']),
                             ('interrompido', 'reinicio', True))
            rodadas[conversa] = self.root / 'execucoes/alpha' / item['rodada'] / 'saidas'
            self.assertEqual(ler_json(rodadas[conversa] / 'codex_fluxo_estado.json')['estado'], 'executando')
        self.assertEqual(len(set(rodadas.values())), 2)

        # The orphans hold no place in the account's ceiling: two new questions go in, the third meets the ceiling.
        novas = [mesa.perguntar({'caso': 'alpha', 'pergunta': f'Nova pergunta {n}.'}, conta=CONTA)['conversa']
                 for n in (1, 2)]
        with self.assertRaises(ValueError) as recusa:
            mesa.perguntar({'caso': 'alpha', 'pergunta': 'Terceira pergunta.'}, conta=CONTA)
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('execucoes_simultaneas_conta', {'limite': 2}))
        for conversa in novas:
            mesa.cancelar(conversa)
            aguardar_fim(mesa, conversa, 60)

        for conversa, (etapa, _) in zip(conversas, PONTOS):
            self.assertEqual(mesa.eventos(conversa)['conversa']['estado'], 'interrompido')
            estado = ler_json(rodadas[conversa] / 'codex_fluxo_estado.json')
            self.assertEqual((estado['estado'], estado['causa'], estado['etapa']), ('interrompido', 'reinicio', etapa))
            esperar(lambda: ler_json(rodadas[conversa] / 'codex_fluxo_estado.fecho.json') == estado,
                    mensagem='a cópia de fecho do estado não chegou a dizer interrompido')
        for conversa, (etapa, _) in zip(conversas, PONTOS):
            self.assertEqual(mesa.retomar(conversa, conta=CONTA)['retomada_da_etapa'], etapa)
        for conversa in conversas:
            final = aguardar_fim(mesa, conversa, 120)
            self.assertEqual(final['estado'], 'concluido', final.get('situacao'))
            self.assertEqual(ler_json(rodadas[conversa] / 'codex_fluxo_estado.json')['estado'], 'concluido')
            tentativa = ler_json(rodadas[conversa] / 'codex_execucao_tentativa_01.json')
            self.assertEqual((tentativa['estado'], tentativa['situacao']['causa']), ('interrompido', 'reinicio'))
            self.assertEqual(ler_json(rodadas[conversa] / 'codex_execucao.json')['situacao']['codigo'], 'concluido')
        self.assertEqual([mesa.contexts[c]['meta']['rodadas'] for c in conversas],
                         [[rodadas[c].parent.name] for c in conversas])  # each in its own round, none created again


if __name__ == '__main__':
    unittest.main()
