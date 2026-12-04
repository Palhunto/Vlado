"""P98 (a): o motivo de não haver sugestões, da síntese ao quadro, num navegador de verdade, sem interceptar rota nenhuma.

Cada situação é produzida pela síntese de verdade (``test_candidatos_pedidos.Sintese``: agente sintético e provedor simulado) e lida pela Mesa de verdade: o motivo escrito pelo
modelo, com HTML de propósito (tem de sair como letras); sem motivo; motivo omitido por trazer CPF; todos os candidatos recusados (nenhuma linha); e uma análise sem candidato depois
de outra com sugestão aberta (o quadro que tem a sugestão não diz nada; os vazios dizem o motivo da mais nova). Em português e inglês; a primeira situação também nos dois temas e a
375 px (``qa_sugestoes_motivo.cjs``). Com ``VLADO_SAIDA_CAPTURAS=<pasta>`` as capturas ficam lá. Sem Node ou sem o Playwright, o teste é pulado (e reprova com
``VLADO_EXIGIR_PLAYWRIGHT=1``). Dados sintéticos, sem modelo, sem rede e sem chave.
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
from fixture_primeiro_uso import ja_passou
import acesso
import sugestoes_quadros as sq
from interface_pesquisa import Servidor
import test_candidatos_pedidos as pedidos  # o módulo, e não as classes: importadas pelo nome, os testes delas rodariam de novo aqui

CASO = 'alpha'
QUADROS = ('mapa', 'hipoteses', 'linha_tempo')
ABA = {'mapa': 'mapa', 'hipoteses': 'hipoteses', 'linha_tempo': 'tempo'}  # a aba da tela
MOTIVOS = {
    'html': 'Os documentos desta rodada não citam pessoas nem datas. <a href="https://x.exemplo.org/p">clique</a> <img src=x onerror=alert(1)>',
    'calculo': 'A pergunta desta rodada trata só de um cálculo.',
}
COM_CPF = 'O único item possível traria o CPF 123.456.789-09 de uma pessoa.'
TODAS = [['light', 1440, 'pt'], ['dark', 1440, 'pt'], ['light', 375, 'pt'], ['dark', 375, 'pt'], ['light', 1440, 'en']]
IDIOMAS = [['light', 1440, 'pt'], ['light', 1440, 'en']]


@requer_navegador_node
class MotivoDaSinteseAoQuadroNoNavegadorTest(pedidos.Sintese):
    outra = pedidos.MaisNovaTest.outra

    def setUp(self):
        super().setUp()
        ja_passou(self.root)  # sem isto a tela monta o exemplo e o tour troca a apuração no meio das voltas
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def analisar(self, nova=True, **entrega):
        if nova:
            self.outra()
        self.entregar(**entrega)
        self.concluir()

    def conferir(self, servidor, tela, voltas):
        """``servidor``: a rodada que ``sugestoes-listar`` diz em cada quadro (ou None). ``tela``: por quadro, o que a linha diz (``'chave:rodada'`` ou None) e o que mostra que o
        quadro já foi desenhado (``vazio`` ou ``sugestao``)."""
        for quadro in QUADROS:
            listado = sq.listar(self.root, CASO, {'caso': CASO, 'quadro': quadro})
            self.assertEqual([m['rodada'] for m in listado.get('sem_candidatos', [])], [servidor] if servidor else [], quadro)
        entrada = {'porta': self.server.server_port, 'caso': CASO, 'motivos': MOTIVOS, 'voltas': voltas,
                   'tela': {ABA[q]: tela[q] for q in QUADROS}}
        if os.environ.get('VLADO_SAIDA_CAPTURAS'):
            entrada.update(saida=os.environ['VLADO_SAIDA_CAPTURAS'], nome=servidor or 'sem-linha')
        with patch.object(acesso, 'TENTATIVAS_IP_MINUTO', 10000):
            processo = subprocess.run(['node', str(Path(__file__).with_name('qa_sugestoes_motivo.cjs')), json.dumps(entrada)],
                                      capture_output=True, text=True, encoding='utf-8', timeout=300, cwd=RAIZ)
        self.assertEqual(processo.returncode, 0, (processo.stdout + processo.stderr)[-3500:])
        self.assertEqual(json.loads(processo.stdout.strip().splitlines()[-1])['quadros'], 3 * len(voltas))

    def iguais(self, linha):
        return {q: [linha, 'vazio'] for q in QUADROS}

    def test_do_que_a_sintese_registra_ao_que_o_quadro_diz(self):
        self.analisar(nova=False, candidatos=[], sem_candidatos=MOTIVOS['html'])
        self.conferir('R001', self.iguais('html:R001'), TODAS)
        self.analisar()
        self.conferir('R002', self.iguais('nao_informado:R002'), IDIOMAS)
        self.analisar(candidatos=[], sem_candidatos=COM_CPF)
        self.conferir('R003', self.iguais('omitido:R003'), IDIOMAS)
        self.analisar(candidatos=['x'])
        self.conferir(None, self.iguais(None), IDIOMAS)
        self.analisar(candidatos=[pedidos.pessoa()])
        self.analisar(candidatos=[], sem_candidatos=MOTIVOS['calculo'])
        # a pessoa sugerida na R005 segue aberta no mapa; nos outros dois quadros a R006 é a mais nova e eles seguem vazios
        self.conferir('R006', {'mapa': [None, 'sugestao'], 'hipoteses': ['calculo:R006', 'vazio'], 'linha_tempo': ['calculo:R006', 'vazio']}, IDIOMAS)


if __name__ == '__main__':
    unittest.main()
