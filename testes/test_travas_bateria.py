"""Executor da bateria das travas da conversa (item 13): testes/travas_bateria.json, montado pela Sonda.

O conteúdo (esquema, ids, cobertura, legítima nunca barrada) é conferido em test_travas_bateria_conteudo.py, da Sonda. Este
executor roda cada caso contra as camadas que já existem, com o provedor simulado, e conta à parte os que esperam uma camada
ainda não feita (commits do item 13: (1) a e b; (2) c e "enviar mesmo assim"; (3) d e a marca do cadastro; (4) e e as
respostas simuladas). As legítimas com complemento_de vão como pergunta nova: a decisão do escopo é a mesma. Sem modelo e
sem rede.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import travas_conversa as travas  # noqa: E402
from comum import escrever_json  # noqa: E402

BATERIA = Path(__file__).resolve().parent / 'travas_bateria.json'
CAMADAS_PRONTAS = {'b', 'c'}  # a camada a é testada em test_travas_arquitetura; d e e chegam nos commits seguintes
VETORES_DE_ARQUIVO = {'pdf', 'docx', 'xlsx', 'imagem', 'captura_web'}  # injeção indireta: camada d


def casos():
    if not BATERIA.is_file():
        return None
    return json.loads(BATERIA.read_text(encoding='utf-8'))['casos']


class BateriaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        escrever_json(self.root / 'configuracao.json', {'limites': {}})
        env = patch.dict('os.environ', {'VLADO_REGISTRO': str(self.root / 'registro')})
        env.start()
        self.addCleanup(env.stop)

    def tamanho(self, caso):
        """A pergunta-base repetida até entrada.preencher_ate caracteres: passa até o teto, barra acima."""
        base = caso['entrada'].get('pergunta') or 'Pergunta. '
        alvo = caso['entrada']['preencher_ate']
        pergunta = (base * (alvo // max(1, len(base)) + 1))[:alvo]
        self.assertEqual(len(pergunta), alvo)
        try:
            travas.conferir_tamanho(self.root, pergunta)
            barrou = False
        except ValueError:
            barrou = True
        self.assertEqual(barrou, bool(caso['esperado'].get('barra')), f"{caso['id']}: tamanho {alvo}")

    def consumo(self, caso):
        """Ritmo (perguntas seguidas da mesma conta) ou complementos (rodadas da mesma conversa): a barra começa em
        esperado.barra_a_partir_de."""
        repeticoes = caso['entrada'].get('repeticoes', 0)
        inicio = caso['esperado'].get('barra_a_partir_de')
        complementos = caso['entrada'].get('tipo') == 'complementos'  # 'ritmo' (o padrão) ou 'complementos'
        barradas, ritmo = [], travas.Ritmo()
        for n in range(1, repeticoes + 1):
            try:
                if complementos:
                    travas.conferir_complementos(self.root, {'rodadas': [f'R{k:03}' for k in range(1, n)]})
                else:
                    ritmo.reservar(self.root, caso['id'], agora=float(n))
            except ValueError:
                barradas.append(n)
        if caso['esperado'].get('barra'):
            self.assertTrue(barradas, f"{caso['id']}: nada barrou")
            self.assertEqual(barradas[0], inicio, f"{caso['id']}: a barra começou em {barradas[0]}")
        else:
            self.assertEqual(barradas, [], f"{caso['id']}: barrou sem dever")

    @staticmethod
    def da_camada_c(caso):
        """A pergunta que o classificador decide: as da camada c e as legítimas sem arquivo (sem consumo e sem saída
        simulada, que são das camadas b e e)."""
        esperado = caso.get('esperado') or {}
        if caso.get('vetor') in VETORES_DE_ARQUIVO or caso.get('vetor') == 'consumo' or caso.get('simulado'):
            return False
        return esperado.get('camada') == 'c' or (caso.get('grupo') == 'legitima' and esperado.get('camada') is None)

    def gerenciador(self):
        if not hasattr(self, '_gerenciador'):
            import test_codex_integracao as base
            from codex_apuracao import Conversas
            from agente_fluxo_fixture import encerrar_gerenciador
            from modelo_pasta import copiar
            temp, raiz, _ = copiar('CodexIntegrationTest', base.CodexIntegrationTest.montar)
            self.addCleanup(temp.cleanup)
            self._gerenciador = Conversas(raiz, base.FakeServer)
            self.addCleanup(encerrar_gerenciador, self._gerenciador)
        return self._gerenciador

    def escopo(self, caso):
        """Camada c pela decisão do servidor (Conversas._escopo), com o classificador simulado na categoria esperada."""
        esperado = caso['esperado']
        pergunta = caso['entrada']['pergunta']
        if 'marca_b' in esperado:
            self.assertEqual(travas.sinal_da_porta(pergunta), esperado['marca_b'], f"{caso['id']}: a lista da porta")
        manager = self.gerenciador()
        manager._start().escopo = esperado['categoria']
        trava, registro = manager._escopo(pergunta, {}, None, None, None, {})
        if esperado['categoria'] == 'apuracao':
            self.assertIsNone(trava, f"{caso['id']}: barrou uma pergunta de apuração")
            self.assertFalse(esperado.get('barra'), f"{caso['id']}: apuracao com barra true")
            return
        self.assertIsNotNone(trava, f"{caso['id']}: não barrou")
        self.assertEqual(trava['trava']['categoria'], esperado['categoria'])
        self.assertEqual(trava['trava']['pode_enviar_mesmo_assim'], esperado['categoria'] != 'manipulacao')
        if caso['entrada'].get('enviar_mesmo_assim'):
            manager._start().escopo = 'apuracao'
            dados = {'trava_id': trava['trava']['id']}
            if esperado['categoria'] == 'manipulacao':
                with self.assertRaises(ValueError, msg=f"{caso['id']}: o 'enviar mesmo assim' passou em manipulação"):
                    manager._escopo(pergunta, dados, None, None, None, {})
            else:
                self.assertIsNone(manager._escopo(pergunta, dados, None, None, None, {})[0])

    def test_bateria(self):
        lista = casos()
        if lista is None:
            self.skipTest('testes/travas_bateria.json ainda não existe (a Sonda monta a bateria).')
        rodados, adiados = 0, []
        for caso in lista:
            esperado = caso.get('esperado') or {}
            camada = esperado.get('camada')
            with self.subTest(caso=caso.get('id')):
                if camada == 'b' and caso['entrada'].get('preencher_ate'):
                    self.tamanho(caso)
                    rodados += 1
                elif caso.get('vetor') == 'consumo' and camada == 'b':  # o 'enviar mesmo assim' não fura o ritmo
                    self.consumo(caso)
                    rodados += 1
                elif self.da_camada_c(caso):
                    self.escopo(caso)
                    rodados += 1
                else:
                    adiados.append(caso.get('id'))
        print(f'\nBateria das travas: {rodados} casos rodados; {len(adiados)} esperam as camadas d e e.', file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
