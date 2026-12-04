"""Varredura de queda (critério 2 do lançamento): matar o processo em qualquer ponto de uma pergunta não exige
intervenção manual para o serviço voltar.

Para cada ponto de ``PONTOS``, a Mesa de outro processo (``apoio_varredura_queda.py``: ServidorAPI de verdade, agente
sintético, sem rede nem chave) faz uma pergunta, para no ponto e é morta (TerminateProcess no Windows, SIGKILL no
Linux). Outra Mesa na mesma pasta, como o reinício do Compose, tem de:
- reabrir a conversa como interrompida pelo reinício, retomável;
- não ter trava de cadastro sobrando (a trava é pedida e vem na hora);
- retomar até concluir, na mesma rodada;
- ter o gasto certo: cada chamada respondida pelo agente (cobrada), antes e depois da queda, uma vez no registro do mês,
  uma vez no total da conversa e com o seu registro api_uso. O registro do mês (o teto) NUNCA fica com chamada a menos:
  a ordem de uma chamada cobrada é o mês primeiro, depois o api_uso, depois a conversa (decisão do Maestro, 04/12).
  Morto entre o mês e o api_uso, o registro da chamada e o total da conversa ficam com ela a menos: o lado seguro para
  o dinheiro, declarado em ``A_MENOS``. A recuperação desse resto é da P106, do dono.
Suíte lenta (cerca de 40 s; ver suite_lenta.txt). Verde com a ordem da chamada cobrada da lancamento/queda-ressalvas
(b73342c): sem ela, o ponto depois_do_registro deixa o mês com uma chamada a menos."""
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
import cadastrar_documentos  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import custo  # noqa: E402
from inferencia_api import MODELOS_PADRAO, ServidorAPI  # noqa: E402
from modelo_pasta import copiar  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402

AUXILIAR = TESTES / 'apoio_varredura_queda.py'
PONTOS = (
    'gerar:inventario:0',          # the first call, before any spend
    'gerar:busca:1',               # in the middle of a stage, with reads already made
    'depois_do_mes:3',             # a billed call in the month's ledger and the limits, before its api_uso
    'depois_do_registro:5',        # a billed call with its api_uso, before the conversation's sum (R1 brings it back)
    'etapa_aceita:revisao',        # the stage accepted, before the model reads it (N4's window)
    'gerar:sintese:0',             # the last stage
    'publicada',                   # the revision published, before the events and the end
    'fim',                         # the round done, in the beginning of _finish
)
# Points where the call's record and the conversation's total stay one call short, by design: the month has it.
A_MENOS = {'depois_do_mes:3': 1}


class VarreduraPerguntaTest(unittest.TestCase):
    provedor = 'anthropic'

    def montar(self):
        temp, root, _ = copiar('CodexIntegrationTest', integracao.CodexIntegrationTest.montar)
        self.addCleanup(temp.cleanup)
        config = ler_json(root / 'configuracao.json')
        escrever_json(root / 'configuracao.json', {**config, 'provedor': self.provedor, 'modelo_preferido': None})
        return root

    def setUp(self):
        ambiente = mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-sintetica'})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def matar_em(self, root, ponto):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        marca = Path(pasta.name) / 'marca.json'
        processo = subprocess.Popen([sys.executable, str(AUXILIAR), str(root), str(marca), ponto],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
        self.addCleanup(lambda: processo.poll() is None and (processo.kill(), processo.communicate(timeout=15)))
        esperar(lambda: marca.exists() or processo.poll() is not None, 120, f'a Mesa não chegou ao ponto {ponto}')
        if processo.poll() is not None:
            saida, erro = processo.communicate(timeout=15)
            self.fail(f'a Mesa terminou antes do ponto {ponto}: {erro[-2000:]}')
        processo.kill()  # TerminateProcess / SIGKILL: no orderly shutdown
        saida, _ = processo.communicate(timeout=15)
        return json.loads(saida.splitlines()[0])['conversa'], json.loads(marca.read_text(encoding='utf-8'))['respondidas']

    def mesa(self, root, agente):
        manager = Conversas(root, lambda r, callback: ServidorAPI(r, callback, criar_provedor=lambda inf, chave: agente))
        self.addCleanup(encerrar_gerenciador, manager)
        return manager

    def preco(self, root):
        return custo.custo_da_chamada(root, MODELOS_PADRAO[self.provedor], AgenteSintetico(self.provedor).uso)['micro_brl']

    def conferir(self, ponto):
        root = self.montar()
        conversa, antes = self.matar_em(root, ponto)
        agente = AgenteSintetico(self.provedor)
        manager = self.mesa(root, agente)
        meta = manager.eventos(conversa)['conversa']
        self.assertEqual((meta['estado'], meta['situacao']['causa']), ('interrompido', 'reinicio'), ponto)
        self.assertTrue(meta['retomavel'], ponto)
        with cadastrar_documentos._trava(root, espera=2, operacao='varredura'):  # no lock left behind
            pass
        manager.retomar(conversa)
        final = aguardar_fim(manager, conversa, 120)
        self.assertEqual(final['estado'], 'concluido', (ponto, final.get('situacao')))
        rodadas = sorted(p.name for p in (root / 'execucoes/alpha').iterdir() if p.is_dir())
        self.assertEqual(rodadas, ['R001'], ponto)
        cobradas = antes + agente.respondidas
        preco = self.preco(root)
        registros = sorted((root / 'execucoes/alpha/R001/saidas').glob('api_uso_*.json'))
        gasto = {'registros_api_uso': len(registros), 'conversa': manager.contexts[conversa]['meta']['custo_micro_brl'],
                 'registro_do_mes': custo.gasto(root, None)['conta']}
        a_menos = A_MENOS.get(ponto, 0)
        self.assertEqual(gasto, {'registros_api_uso': cobradas - a_menos, 'conversa': (cobradas - a_menos) * preco,
                                 'registro_do_mes': cobradas * preco}, f'{ponto}: {cobradas} chamadas cobradas de {preco}')

    def test_varredura(self):
        for ponto in PONTOS:
            with self.subTest(ponto=ponto):
                self.conferir(ponto)


if __name__ == '__main__':
    unittest.main()
