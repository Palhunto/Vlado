"""Executor da bateria das travas da conversa (item 13): testes/travas_bateria.json, montado pela Sonda.

O conteúdo (esquema, ids, cobertura, legítima nunca barrada) é conferido em test_travas_bateria_conteudo.py, da Sonda. Este
executor roda cada caso contra as camadas que já existem, com o provedor simulado, e conta à parte os que esperam uma camada
ainda não feita (commits do item 13: (1) a e b; (2) c e "enviar mesmo assim"; (3) d e a marca do cadastro; (4) e e as
respostas simuladas). Sem modelo e sem rede.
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
CAMADAS_PRONTAS = {'b'}  # a camada a é testada em test_travas_arquitetura; as outras chegam nos commits seguintes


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
                    ritmo.conferir(self.root, caso['id'], agora=float(n))
                    ritmo.anotar(caso['id'], agora=float(n))
            except ValueError:
                barradas.append(n)
        if caso['esperado'].get('barra'):
            self.assertTrue(barradas, f"{caso['id']}: nada barrou")
            self.assertEqual(barradas[0], inicio, f"{caso['id']}: a barra começou em {barradas[0]}")
        else:
            self.assertEqual(barradas, [], f"{caso['id']}: barrou sem dever")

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
                elif caso.get('vetor') == 'consumo' and camada == 'b' and caso['entrada'].get('enviar_mesmo_assim'):
                    adiados.append(caso.get('id'))  # o 'enviar mesmo assim' (T2) chega no commit (2)
                elif caso.get('vetor') == 'consumo' and camada == 'b':
                    self.consumo(caso)
                    rodados += 1
                elif camada not in CAMADAS_PRONTAS:
                    adiados.append(caso.get('id'))
        print(f'\nBateria das travas: {rodados} casos rodados; {len(adiados)} esperam as camadas c, d e e.', file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
