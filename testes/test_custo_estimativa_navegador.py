"""P94, a tela: quando parte do valor é a estimativa de uma chamada cortada no meio, a Mesa o diz, num navegador de verdade contra o servidor de verdade.

Três conversas sintéticas, feitas pela Mesa com um provedor falso (o SDK de verdade sobre um transporte HTTP falso, como em ``test_cancelamento_openai``): uma parada pela queda no meio
do fluxo, uma que caiu e foi retomada até o fim, e uma sem queda nenhuma. O Chromium abre cada uma em Perguntar à IA e confere ``Parou … até aqui``, ``Custo desta análise``, a lista de
conversas e a linha ``Uso da API``: com estimativa, o texto ``inclui estimativa`` e a explicação à vista; sem ela, tudo como antes. Nos dois temas, a 1440 e a 375 px, com contraste AA
medido, e uma volta em inglês (``qa_custo_estimativa.cjs``). A «Cota do mês» e o resumo de retomada
entram na mesma volta; num servidor com login, «Seu uso neste mês» e a Equipe, com o gasto lançado como a Mesa o lança (``custo.somar_gasto(..., estimado=True)``). Com ``VLADO_SAIDA_CAPTURAS=<pasta>`` as capturas ficam lá. Sem Node ou sem o Playwright, o teste é pulado (e reprova com
``VLADO_EXIGIR_PLAYWRIGHT=1``). Dados sintéticos, sem rede, sem chave e sem chamada paga.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from auxiliar_node import requer_navegador_node
import acesso
import custo
import tempfile
from agente_api_sintetico import AgenteSintetico
from agente_fluxo_fixture import aguardar_fim, encerrar_gerenciador
from codex_apuracao import Conversas
from comum import escrever_json, ler_json
from fixture_primeiro_uso import ja_passou
from inferencia_api import ServidorAPI
from interface_pesquisa import Servidor
from modelo_pasta import copiar
import test_codex_integracao as integracao
import test_gasto_truncado as gt
from test_acesso import SENHA, hasher_rapido

CASO = 'alpha'


def corpo_cortado():
    """O fluxo da OpenAI que começa, escreve um pedaço e cai: a chamada cobrada que não diz o uso."""
    import httpx2
    yield gt.sse({'type': 'response.created', 'sequence_number': 0, 'response': {'id': 'resp_1', 'object': 'response', 'created_at': 0, 'model': 'gpt-6.1-sol',
                                                                                  'status': 'in_progress', 'output': [], 'parallel_tool_calls': True,
                                                                                  'tool_choice': 'auto', 'tools': []}},
                 {'type': 'response.output_text.delta', 'sequence_number': 1, 'item_id': 'msg_1', 'output_index': 0, 'content_index': 0,
                  'delta': 'Parcial', 'logprobs': []})
    raise httpx2.ReadError('queda no meio do fluxo')


@requer_navegador_node
class CustoComEstimativaNoNavegadorTest(unittest.TestCase):
    def setUp(self):
        temp, self.root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        config = ler_json(self.root / 'configuracao.json')
        escrever_json(self.root / 'configuracao.json', {**config, 'provedor': 'openai', 'modelo_preferido': None})
        ambiente = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'VLADO_SEGREDOS': '',
                                           'OPENAI_API_KEY': 'sk-sintetica-QZ7W', 'ANTHROPIC_API_KEY': ''})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        ja_passou(self.root)
        self.server = Servidor(('127.0.0.1', 0), self.root)
        self.agente = AgenteSintetico('openai')
        self.server.conversas.close()
        self.server.conversas = Conversas(self.root, lambda root, callback: ServidorAPI(root, callback, criar_provedor=lambda inf, chave: self.agente))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))
        self.addCleanup(encerrar_gerenciador, self.server.conversas)

    def perguntar(self, pergunta, cortar=False):
        if cortar:
            self.agente.falhas[('inventario', 0)] = gt.provedor_com_corpo('openai', corpo_cortado)
        conversa = self.server.conversas.perguntar({'caso': CASO, 'pergunta': pergunta})['conversa']
        return conversa, aguardar_fim(self.server.conversas, conversa, 90)

    def test_a_marca_e_a_explicacao_nos_dois_temas(self):
        parada, final = self.perguntar('Pergunta sintética que cai no meio.', cortar=True)
        self.assertEqual((final['estado'], final['inclui_estimativa']), ('erro', True))
        retomada, final = self.perguntar('Pergunta sintética retomada depois da queda.', cortar=True)
        self.assertEqual(final['estado'], 'erro')
        self.server.conversas.retomar(retomada)
        final = aguardar_fim(self.server.conversas, retomada, 90)
        self.assertEqual((final['estado'], final['inclui_estimativa']), ('concluido', True), final.get('situacao'))
        limpa, final = self.perguntar('Pergunta sintética sem queda.')
        self.assertEqual(final['estado'], 'concluido', final.get('situacao'))
        self.assertNotIn('inclui_estimativa', final)
        entrada = {'porta': self.server.server_port, 'caso': CASO, 'parada': parada, 'concluida': retomada, 'limpa': limpa}
        rodar(self, entrada)


def rodar(caso, entrada):
    if os.environ.get('VLADO_SAIDA_CAPTURAS'):
        entrada['saida'] = os.environ['VLADO_SAIDA_CAPTURAS']
    with patch.object(acesso, 'TENTATIVAS_IP_MINUTO', 10000):
        processo = subprocess.run(['node', str(Path(__file__).with_name('qa_custo_estimativa.cjs')), json.dumps(entrada)],
                                  capture_output=True, text=True, encoding='utf-8', timeout=420, cwd=RAIZ)
    caso.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
    resultado = json.loads(processo.stdout.strip().splitlines()[-1])
    caso.assertEqual(resultado['voltas'], 5)
    caso.assertGreaterEqual(resultado['menorContraste'], 4.5)


@requer_navegador_node
class GastoComEstimativaDaRedacaoNoNavegadorTest(unittest.TestCase):
    """Minha conta e Equipe, num servidor com login: a dona com uma estimativa na cota, Rui com uma na chave própria, Eva só com uso real."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        escrever_json(self.root / 'configuracao.json', {'provedor': 'openai', 'modelo_preferido': None, 'max_tokens_saida': 4096})
        env = patch.dict(os.environ, {'VLADO_ACESSO': '', 'VLADO_AMBIENTE': '', 'VLADO_CONFIAR_PROXY': '', 'ANTHROPIC_API_KEY': '', 'OPENAI_API_KEY': '', 'VLADO_SEGREDOS': ''})
        env.start()
        self.addCleanup(env.stop)
        hasher_rapido(self)
        acesso.limpar_limites()
        self.dona = acesso.criar_primeiro_admin(self.root, 'Editora Sintética', 'editora', SENHA)['id']
        self.rui = acesso.criar_conta(self.root, 'Rui Sintético', 'rui', 'reporter', por=self.dona)[0]['id']
        self.eva = acesso.criar_conta(self.root, 'Eva Sintética', 'eva', 'leitor', por=self.dona)[0]['id']
        ja_passou(self.root, self.dona, self.rui, self.eva)
        custo.somar_gasto(self.root, self.dona, 1_230_000, estimado=True)
        custo.somar_gasto(self.root, self.rui, 2_000_000)
        custo.somar_gasto(self.root, self.rui, 500_000, chave_propria=True, estimado=True)
        custo.somar_gasto(self.root, self.eva, 750_000)
        self.server = Servidor(('127.0.0.1', 0), self.root, modo='local-contas')
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def test_minha_conta_e_equipe_dizem_que_ha_estimativa(self):
        rodar(self, {'porta': self.server.server_port, 'contas': {'login': 'editora', 'senha': SENHA, 'dona': self.dona, 'rui': self.rui, 'eva': self.eva}})


if __name__ == '__main__':
    unittest.main()
