"""C1 (18/12/2026): o teto de saída que não corta uma etapa com pensamento, a frase do corte dita ao jornalista e, só com um
teto abaixo do padrão, a repetição automática, uma vez, da chamada cortada com o padrão. Só provedor simulado: sem rede e sem chave."""
import json
import os
from pathlib import Path
import queue
import sys
import unittest
from types import SimpleNamespace as NS
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))
import codex_apuracao as ca  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import inferencia_api  # noqa: E402
from inferencia_api import MAX_TOKENS_PADRAO, RESPOSTA_CORTADA, SAIDA_MAXIMA, ErroIA, Resposta, ServidorAPI, ler_inferencia  # noqa: E402
import provedor_anthropic  # noqa: E402
from test_inferencia_api import TOOLS, Base, ProvedorRoteirizado  # noqa: E402

HAIKU = 'claude-haiku-5-5'


def cortada(saida=MAX_TOKENS_PADRAO):
    return ErroIA(RESPOSTA_CORTADA, codigo='max_tokens', uso={'entrada': 100, 'saida': saida}, modelo=HAIKU)


class PadraoTest(unittest.TestCase):
    def test_o_padrao_e_o_arquivo_distribuido_valem_64_mil(self):
        self.assertEqual(MAX_TOKENS_PADRAO, 64000)
        self.assertEqual(ler_json(TESTES.parent / 'configuracao.json')['max_tokens_saida'], MAX_TOKENS_PADRAO)

    def test_sem_a_chave_no_arquivo_vale_o_padrao(self):
        with mock.patch.object(inferencia_api, 'ler_json', return_value={'provedor': 'anthropic', 'modelo_preferido': None}), \
                mock.patch.object(inferencia_api, '_ajustes', return_value=Path('nao-existe') / 'inferencia.json'):
            self.assertEqual(ler_inferencia(Path('.')).max_tokens, MAX_TOKENS_PADRAO)

    def test_todo_modelo_com_preco_tem_maximo_acima_do_padrao(self):
        """Os três permitidos (Sonnet 5.5, Haiku 5.5, GPT Sol 6.1) e os demais da tabela de preços escrevem até 128 mil: o
        padrão cabe em todos, e a repetição tem para onde subir."""
        precos = ler_json(TESTES.parent / 'precos_modelos.json')
        modelos = [m for tabela in precos['modelos'].values() for m in tabela]
        for modelo in {*modelos, *precos['orcamento_padrao']['modelos_permitidos'], HAIKU, 'gpt-6.1-sol'}:
            with self.subTest(modelo=modelo):
                self.assertEqual(SAIDA_MAXIMA.get(modelo), 128000)
                self.assertGreater(SAIDA_MAXIMA[modelo], MAX_TOKENS_PADRAO)


class FraseTest(unittest.TestCase):
    """A frase fala com o jornalista: o que aconteceu e que dá para tentar de novo; nada de configuracao.json."""

    def test_os_dois_provedores_dizem_a_mesma_frase_sem_o_caminho_tecnico(self):
        final = NS(stop_reason='max_tokens', content=[], stop_details=None, model=HAIKU,
                   usage=NS(input_tokens=1, output_tokens=2, cache_read_input_tokens=0, cache_creation_input_tokens=0,
                            cache_creation=None))
        erro = provedor_anthropic._erro_da_parada(final)
        self.assertEqual((str(erro), erro.codigo), (RESPOSTA_CORTADA, 'max_tokens'))
        for texto in (RESPOSTA_CORTADA, ca.CAUSAS_ERRO['max_tokens'][2]):
            with self.subTest(texto=texto[:30]):
                self.assertNotIn('configuracao', texto)
                self.assertNotIn('max_tokens', texto)
                self.assertNotIn('token', texto.lower())

    def test_a_situacao_diz_que_o_feito_ficou_e_como_retomar(self):
        situacao, causa, mensagem = ca.CAUSAS_ERRO['max_tokens']
        self.assertEqual((situacao, causa), ('erro', 'max_tokens'))
        self.assertIn('preservado', mensagem)
        self.assertIn('«Tentar novamente»', mensagem)
        self.assertNotIn('max_tokens', ca.SEM_RETOMADA)
        self.assertEqual(ca.mensagem_publica(ErroIA(RESPOSTA_CORTADA, codigo='max_tokens')), mensagem)


class RepeticaoTest(Base):
    """Só um teto abaixo do padrão (a instalação que guardou 16000) tem a chamada cortada repetida, uma vez, com o padrão; o
    uso de cada uma é registrado antes. Um corte no padrão ou acima não repete (R1 e R2 da Coruja sobre 7c71101e)."""

    def setUp(self):
        super().setUp()
        self.teto(16000)

    def teto(self, valor, modelo=HAIKU):
        escrever_json(self.root / 'configuracao.json', {'provedor': 'anthropic', 'modelo_preferido': modelo, 'max_tokens_saida': valor})

    def rodar(self, roteiro, modelo=HAIKU, servidor=None):
        servidor = servidor or self.servidor
        self.provedor.roteiro = list(roteiro)
        thread = servidor.call('thread/start', {'cwd': str(self.workspace), 'model': modelo,
                                                'developerInstructions': 'Instrução sintética.', 'dynamicTools': TOOLS})['thread']['id']
        self.turno(thread, servidor=servidor)
        recebidas = []
        while True:
            recebidas.append(self.mensagens.get(timeout=5))
            if recebidas[-1]['method'] == 'turn/completed':
                return recebidas

    @staticmethod
    def metodos(recebidas):
        return [m['method'] for m in recebidas if m['method'] != 'item/agentMessage/delta']

    def test_cortada_em_64_mil_nao_repete_e_diz_a_frase(self):
        self.teto(MAX_TOKENS_PADRAO)
        with self.assertLogs('inferencia_api', 'WARNING') as registro:
            recebidas = self.rodar([cortada(), Resposta('nunca pedida', (), {}, HAIKU)])
        self.assertEqual([c['max_tokens'] for c in self.provedor.chamadas], [MAX_TOKENS_PADRAO])
        self.assertEqual(self.metodos(recebidas), ['turn/started', 'item/usage', 'turn/completed'])
        turno = recebidas[-1]['params']['turn']
        self.assertEqual((turno['status'], turno['error']['message'], turno['error']['codexErrorInfo']),
                         ('failed', RESPOSTA_CORTADA, 'max_tokens'))
        texto = '\n'.join(registro.output)
        for trecho in ('max_tokens_saida em configuracao.json', f'max_tokens {MAX_TOKENS_PADRAO}', HAIKU, 'sem repetição'):
            self.assertIn(trecho, texto)

    def test_acima_do_padrao_tambem_nao_repete(self):
        self.teto(128000)
        with self.assertLogs('inferencia_api', 'WARNING'):
            recebidas = self.rodar([cortada(128000), Resposta('nunca pedida', (), {}, HAIKU)])
        self.assertEqual([c['max_tokens'] for c in self.provedor.chamadas], [128000])
        self.assertEqual(recebidas[-1]['params']['turn']['error']['codexErrorInfo'], 'max_tokens')

    def test_cortada_em_16_mil_sai_de_novo_uma_vez_com_o_padrao_e_conclui(self):
        """Uma instalação Windows anterior guarda 16000 no arquivo do usuário (o instalador não o reescreve)."""
        with self.assertLogs('inferencia_api', 'WARNING') as registro:
            recebidas = self.rodar([cortada(16000), Resposta('Etapa pronta.', (), {'entrada': 100, 'saida': 20000}, HAIKU)])
        self.assertEqual([c['max_tokens'] for c in self.provedor.chamadas], [16000, MAX_TOKENS_PADRAO])
        self.assertEqual(self.provedor.chamadas[0]['historico'], self.provedor.chamadas[1]['historico'], 'o mesmo pedido')
        self.assertEqual(self.metodos(recebidas), ['turn/started', 'item/usage', 'item/discarded', 'item/completed', 'item/usage',
                                                   'turn/completed'])
        usos = [m['params']['uso'] for m in recebidas if m['method'] == 'item/usage']
        self.assertEqual(usos, [{'entrada': 100, 'saida': 16000}, {'entrada': 100, 'saida': 20000}])
        descartado = next(m['params'] for m in recebidas if m['method'] == 'item/discarded')
        concluido = next(m['params']['item']['id'] for m in recebidas if m['method'] == 'item/completed')
        self.assertNotEqual(descartado['itemId'], concluido, 'a repetição tem item próprio na tela')
        self.assertEqual(descartado['turnId'], recebidas[-1]['params']['turn']['id'])
        self.assertEqual(recebidas[-1]['params']['turn']['status'], 'completed')
        salvo = json.loads((self.workspace.parent / 'api_historico.json').read_text(encoding='utf-8'))
        self.assertEqual([m['papel'] for m in salvo['mensagens']], ['usuario', 'assistente'])
        self.assertIn('a chamada sai de novo uma vez com o padrão', '\n'.join(registro.output))

    def test_cortada_de_novo_no_padrao_para_com_a_frase_e_dois_usos(self):
        with self.assertLogs('inferencia_api', 'WARNING'):
            recebidas = self.rodar([cortada(16000), cortada(), Resposta('nunca pedida', (), {}, HAIKU)])
        self.assertEqual([c['max_tokens'] for c in self.provedor.chamadas], [16000, MAX_TOKENS_PADRAO])
        self.assertEqual(sum(m['method'] == 'item/usage' for m in recebidas), 2)
        turno = recebidas[-1]['params']['turn']
        self.assertEqual((turno['status'], turno['error']['message'], turno['error']['codexErrorInfo']),
                         ('failed', RESPOSTA_CORTADA, 'max_tokens'))

    def test_modelo_fora_da_tabela_nao_repete(self):
        self.teto(16000, 'modelo-sintetico')
        with self.assertLogs('inferencia_api', 'WARNING'):
            recebidas = self.rodar([cortada(16000), Resposta('nunca pedida', (), {}, 'modelo-sintetico')], modelo='modelo-sintetico')
        self.assertEqual([c['max_tokens'] for c in self.provedor.chamadas], [16000])
        self.assertNotIn('item/discarded', self.metodos(recebidas))
        self.assertEqual(recebidas[-1]['params']['turn']['error']['codexErrorInfo'], 'max_tokens')

    def test_teto_da_mesa_atingido_no_uso_da_cortada_nao_repete(self):
        """O uso da chamada cortada passa pelos tetos antes da repetição: o teto atingido cancela o turno e nada é pedido."""
        def ao_receber(mensagem):
            self.mensagens.put(mensagem)
            if mensagem['method'] == 'item/usage':
                servidor.threads[mensagem['params']['threadId']].cancelar.set()
        servidor = ServidorAPI(self.root, ao_receber, criar_provedor=lambda inf, chave: self.provedor)
        self.addCleanup(servidor.close)
        with self.assertLogs('inferencia_api', 'WARNING'):
            recebidas = self.rodar([cortada(16000), Resposta('nunca pedida', (), {}, HAIKU)], servidor=servidor)
        self.assertEqual(len(self.provedor.chamadas), 1)
        self.assertNotIn('item/discarded', self.metodos(recebidas))
        self.assertEqual(sum(m['method'] == 'item/usage' for m in recebidas), 1)

    def test_outra_falha_nao_repete(self):
        recebidas = self.rodar([ErroIA('Falha de conexão.', codigo='conexao', uso={'entrada': 9}, uso_parcial=True, modelo=HAIKU),
                                Resposta('nunca pedida', (), {}, HAIKU)])
        self.assertEqual(len(self.provedor.chamadas), 1)
        self.assertEqual(recebidas[-1]['params']['turn']['error']['codexErrorInfo'], 'conexao')


class DescartadaNaTelaTest(unittest.TestCase):
    """O que a chamada cortada já mostrou sai da tela pelo evento que a tela já conhece (mensagem_descartada)."""

    def gerenciador(self, em_fluxo):
        conversas = ca.Conversas.__new__(ca.Conversas)
        conversas.contexts = {'c1': {'meta': {'rodada': 'r1'}, 'saida_em_fluxo': em_fluxo}}
        conversas._find_thread = lambda thread: 'c1'
        conversas.eventos = []
        conversas._evento_ou_aviso = lambda ident, tipo, dados: conversas.eventos.append((ident, tipo, dados))
        return conversas

    def avisar(self, conversas, item):
        ca.Conversas._notification(conversas, {'method': 'item/discarded', 'params': {'threadId': 't', 'turnId': 'u', 'itemId': item}})

    def test_o_que_ja_foi_mostrado_sai_e_o_resto_nao_gera_evento(self):
        conversas = self.gerenciador({'u-0': {'texto': 'Parte já mostrada ', 'enviado': 18}, 'u-1': {'texto': 'meia', 'enviado': 0},
                                      'u-2': {'texto': 'x ', 'enviado': 2, 'descartada': True}})
        for item in ('u-0', 'u-1', 'u-2', 'u-9'):
            self.avisar(conversas, item)
        self.assertEqual(conversas.eventos, [('c1', 'mensagem_descartada', {'item': 'u-0', 'rodada': 'r1'})])
        self.assertEqual(conversas.contexts['c1']['saida_em_fluxo'], {}, 'o texto da cortada não segue para a próxima')


if __name__ == '__main__':
    unittest.main()
