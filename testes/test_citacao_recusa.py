"""citacao-recusa (14/12): o trecho literal de uma evidência e a recusa que volta ao modelo.

Numa rodada de teste, a geração inicial foi recusada em todas as tentativas por "Trecho literal não corresponde ao
intervalo autorizado." e "Intervalo fora da passagem indexada.", sem dizer qual evidência nem o que corrigir. Aqui:
- o trecho e as linhas citadas se comparam com qualquer sequência de espaços e quebras de linha como um espaço, dos
  dois lados; o resto continua literal (hífen de OCR, letra trocada e paráfrase continuam recusados);
- a recusa diz as linhas citadas, as da passagem lida e onde o trecho está, só com números, e o fluxo nomeia cada
  evidência recusada da entrega e diz que a etapa segue aberta no mesmo turno.
citacao-trecho-original (R1 e N2 da Coruja sobre a5dfb896):
- quando o trecho só confere com os espaços normalizados, grava-se o texto do próprio documento, recortado das linhas
  citadas, com as quebras e os espaços dele; o do modelo fica só na entrega bruta;
- contam como espaço só os de ``ESPACOS_DO_TRECHO``, não os 28 que o Python chama de espaço.
Por cima (R1, R2, N1 e N2 da Coruja sobre 364a8666): o recorte só passa por cima das falhas que a checagem recusa sozinha
(a da leitura deixa linha de log); o ``achados.py registrar`` também recorta (``publicar``); a lista é a categoria Zs mais
os cinco controles de linha.
citacao-modo-chat (R1, R2 e nota da Coruja sobre 588f9baa): o recibo do ``registrar`` lista os trechos recortados; a
evidência de leitura direta também é recortada; uma falha do SQLite na publicação deixa recibo de falha.
Dados sintéticos apenas; provedor simulado (sem API).
"""
import json
import logging
from pathlib import Path
import random
import sys
import tempfile
import tracemalloc
import unicodedata
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from comum import CAMINHO_OMITIDO, PARTES, escrever_json, fluxo_esperado, manifesto_prompts  # noqa: E402
from criar_caso import criar_caso  # noqa: E402
import fidelidade  # noqa: E402
from indice_sqlite import cobertura, pesquisar  # noqa: E402
from nova_rodada import criar_rodada  # noqa: E402
import registros_achados  # noqa: E402
from registros_achados import (CitacaoRecusada, conferir_evidencia, localizar_trecho, recortar_trecho,  # noqa: E402
                               trecho_do_documento, trecho_no_intervalo)
from selecionar_caso import selecionar  # noqa: E402

import test_codex_integracao as fixture  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from agente_fluxo_fixture import entrega, esperar  # noqa: E402

PALAVRAS_DO_DOCUMENTO = ('Fatura', 'emitida', 'ramento', 'Observação', 'Preenchimento', 'Alfabeto', 'inventado')


def linhas_do_documento():
    linhas = [f'Preenchimento sintético {n}.' for n in range(1, 61)]
    linhas[0] = 'Relatório sintético de faturas (texto de OCR simulado).'
    linhas[4] = 'Fatura  n.  0001  emitida'  # espaços duplos, como o OCR deixa
    linhas[5] = 'em 03/02, no valor de R$ 1.234,56.'
    linhas[9] = 'O fatu-'
    linhas[10] = 'ramento sintético consta aqui.'
    linhas[11] = 'Total geral: R$ 9,99'  # espaço sem quebra
    linhas[49] = 'Observação sintética exclusiva da segunda passagem.'
    return linhas


class RegraDoTrechoTest(unittest.TestCase):
    def test_espacos_e_quebras_contam_como_um_espaco_dos_dois_lados(self):
        texto = 'Fatura  n.  0001  emitida\nem 03/02, no valor'
        for trecho in ('Fatura n. 0001 emitida em 03/02', 'Fatura  n.  0001  emitida\nem 03/02',
                       'emitida\tem', ' emitida em ', 'Total geral'.replace('Total geral', 'n. 0001')):
            self.assertTrue(trecho_no_intervalo(trecho, texto), trecho)
        self.assertTrue(trecho_no_intervalo('Total geral: R$', 'Total geral: R$ 9,99'))

    def test_o_resto_continua_literal(self):
        texto = 'O fatu-\nramento sintético consta aqui.'
        for trecho in ('O faturamento sintético', 'O fatu-ramento', 'ramento sintetico', 'ramentosintético', '', '   ',
                       'O fatu- ramento sintético consta aqui. E mais.', None):
            self.assertFalse(trecho_no_intervalo(trecho, texto), repr(trecho))
        self.assertTrue(trecho_no_intervalo('O fatu- ramento sintético', texto))  # copiado como está, com o hífen

    def test_so_os_espacos_da_lista_contam(self):
        # N1 sobre 364a8666: a categoria Zs do Unicode mais os cinco controles que acabam ou espaçam uma linha.
        zs = {chr(c) for c in range(0x110000) if unicodedata.category(chr(c)) == 'Zs'}
        self.assertEqual(set(registros_achados.ESPACOS_DO_TRECHO), zs | set('\t\n\v\f\r'))
        self.assertEqual(len(registros_achados.ESPACOS_DO_TRECHO), len(set(registros_achados.ESPACOS_DO_TRECHO)))
        for espaco in sorted(zs | set('\t\n\v\f\r')) + ['\r\n', ' \u00a0\n', '\u2007\u2003']:
            self.assertTrue(trecho_no_intervalo('12 345', f'12{espaco}345'), repr(espaco))
            self.assertTrue(trecho_no_intervalo(f'12{espaco}345', '12 345'), repr(espaco))
        # Separadores de informação (controle), de linha (nunca ficam numa linha) e o espaço de largura zero: não.
        for outro in ('\x1c', '\x1d', '\x1e', '\x1f', '\x85', '\u2028', '\u2029', '\u200b'):
            self.assertFalse(trecho_no_intervalo('12 345', f'12{outro}345'), repr(outro))
            self.assertFalse(trecho_no_intervalo(f'12{outro}345', '12 345'), repr(outro))
        self.assertTrue(all(c.isspace() for c in '\x1c\x1d\x1e\x1f\x85\u2028\u2029'))  # o str.split() de antes os tomava
        # Com o recorte, o gravado é o do documento: o espaço de figura fica como estava.
        self.assertEqual(recortar_trecho('12 345 unidades', 'Total: 12\u2007345 unidades.'), '12\u2007345 unidades')

    def test_recorte_devolve_o_texto_do_documento(self):
        documento = 'Lote sintético.\nQuantidade: 12\n345 unidades  entregues.\nFim.'
        # R1: «12» numa linha e «345» na seguinte não se gravam como «12 345».
        self.assertEqual(recortar_trecho('Quantidade: 12 345 unidades entregues', documento),
                         'Quantidade: 12\n345 unidades  entregues')
        self.assertEqual(recortar_trecho('Quantidade:  12\t345', documento), 'Quantidade: 12\n345')
        self.assertEqual(recortar_trecho(' sintético. Quantidade: ', documento), 'sintético.\nQuantidade:')
        self.assertEqual(recortar_trecho('Quantidade: 12', documento), 'Quantidade: 12')  # exato: o mesmo
        self.assertEqual(recortar_trecho('a  b', 'x a  b a b'), 'a  b')  # exato vence a primeira ocorrência normalizada
        self.assertEqual(recortar_trecho('a b', 'x a\n b a b'), 'a b')
        self.assertEqual(recortar_trecho('a  b', 'x a\n b y'), 'a\n b')
        for ausente in ('Quantidade: 12345', 'Quantidade: 13 345', '', '  ', None):
            self.assertIsNone(recortar_trecho(ausente, documento), repr(ausente))

    def test_localizar_devolve_so_numeros_de_linha(self):
        linhas = [(10, 'primeira  linha'), (11, ''), (12, 'segunda linha'), (13, 'terceira')]
        self.assertEqual(localizar_trecho('linha segunda', linhas), (10, 12))
        self.assertEqual(localizar_trecho('segunda linha terceira', linhas), (12, 13))
        self.assertEqual(localizar_trecho('terceira', linhas), (13, 13))
        self.assertIsNone(localizar_trecho('quarta', linhas))
        self.assertIsNone(localizar_trecho('  ', linhas))

    @staticmethod
    def recorte_por_caractere(trecho, texto):
        """O recorte como era até a 9070317a, com a posição de origem de cada caractere: a régua do de hoje."""
        if trecho.strip() and trecho in texto:
            return trecho
        alvo = registros_achados._espacos_unicos(trecho)
        if not alvo:
            return None
        junto, origem, fim = [], [], 0
        for run in registros_achados._ESPACOS.finditer(texto):
            junto.append(texto[fim:run.start()]); origem.extend(range(fim, run.start()))
            junto.append(' '); origem.append(run.start())
            fim = run.end()
        junto.append(texto[fim:]); origem.extend(range(fim, len(texto)))
        achado = ''.join(junto).find(alvo)
        return None if achado < 0 else texto[origem[achado]:origem[achado + len(alvo) - 1] + 1]

    def test_recorte_sem_um_inteiro_por_caractere_devolve_o_mesmo_de_antes(self):
        # Passada de segurança da Tranca (18/12): o recorte guardava a origem de cada caractere das linhas citadas; uma
        # linha de 10 MB custava 579 MB por trecho que não conferia exato. Agora guarda dois inteiros por sequência de
        # espaços. O resultado é o mesmo, caso a caso, em 4000 sorteios (semente fixa) e nas bordas.
        sorteio = random.Random(1812)
        espacos, outros = registros_achados.ESPACOS_DO_TRECHO, 'ab12-.\u200b\x1c\x85é'

        def sortear(tamanho, chance):
            return ''.join(sorteio.choice(espacos if sorteio.random() < chance else outros) for _ in range(tamanho))
        casos = [('a', ''), ('a', 'a'), ('a b', ' a  b '), ('a b', '\n\na\n\nb\n\n'), ('b', '   b'), ('a', 'a   '),
                 ('', 'a'), (' ', ' '), ('x y', 'x' + ' ' * 300 + 'y'), ('y z', ' ' * 50 + 'x y' + '\t' * 50 + 'z')]
        for _ in range(4000):
            documento = sortear(sorteio.randint(0, 60), sorteio.choice((0.1, 0.3, 0.6, 0.9)))
            if documento and sorteio.random() < 0.7:  # um pedaço do documento, com os espaços trocados como o modelo troca
                inicio = sorteio.randrange(len(documento))
                pedaco = documento[inicio:inicio + sorteio.randint(0, 25)]
                trecho = registros_achados._ESPACOS.sub(lambda _: sortear(sorteio.randint(1, 3), 1), pedaco)
                trecho = sortear(sorteio.randint(0, 2), 1) + trecho + sortear(sorteio.randint(0, 2), 1)
            else:
                trecho = sortear(sorteio.randint(0, 6), 0.3)
            casos.append((trecho, documento))
        achados = 0
        for trecho, documento in casos:
            esperado = self.recorte_por_caractere(trecho, documento)
            self.assertEqual(recortar_trecho(trecho, documento), esperado, (trecho, documento))
            achados += esperado is not None and esperado != trecho
        self.assertGreater(achados, 500)  # o sorteio exercita o recorte de verdade, não só o exato e o ausente
        # A memória: numa linha de 400 mil caracteres com um espaço a cada oito, o pico fica abaixo de 16 bytes por
        # caractere (medido: 9); com a origem de cada caractere, ficava perto de 50.
        linha = 'palavra ' * 50_000 + 'fim  da linha'
        tracemalloc.start()
        try:
            self.assertEqual(recortar_trecho('fim da linha', linha), 'fim  da linha')
            pico = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(pico, 16 * len(linha))
        tracemalloc.start()  # a régua de antes não passa neste teto: o teste mede o que diz medir
        try:
            self.recorte_por_caractere('fim da linha', linha)
            self.assertGreater(tracemalloc.get_traced_memory()[1], 32 * len(linha))
        finally:
            tracemalloc.stop()


class ConferenciaDaCitacaoTest(unittest.TestCase):
    """A checagem de ``registros_achados`` contra uma rodada sintética de 60 linhas: duas passagens (1-40 e 37-76)."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.temp.name)
        (root / 'prompts').mkdir()
        for name in PARTES:
            (root / 'prompts' / name).write_text('# Fixture sintética\n', encoding='utf-8')
        (root / 'prompts/FLUXO_COMPLETO.md').write_bytes(fluxo_esperado(root))
        escrever_json(root / 'prompts/manifesto_prompts.json', manifesto_prompts(root))
        (root / 'AGENTS.md').write_text('Fixture técnica.', encoding='utf-8')
        escrever_json(root / 'configuracao.json', {'caso_ativo': None, 'manifesto_ativo': None,
                      'maximo_documentos_inicial': 20, 'indice_sqlite': True, 'web_na_apuracao': False})
        texto = root / 'faturas.txt'
        texto.write_text('\n'.join(linhas_do_documento()) + '\n', encoding='utf-8')
        criar_caso(root, 'ocr', 'Caso sintético de OCR', [texto], 'sinteticos')
        selecionar(root, 'ocr')
        criar_rodada(root, 'R001', 'Teste técnico sintético, sem pergunta editorial.', indice=True)
        selecionar(root, None)
        identidade = cobertura(root, 'ocr', 'R001')
        cls.indice = {k: identidade[k] for k in ('indice_id', 'banco_sha256')}
        cls.primeira = next(h for h in pesquisar(root, 'ocr', 'R001', 'Fatura')['resultados'] if h['linha_inicio'] == 1)
        cls.segunda = next(h for h in pesquisar(root, 'ocr', 'R001', 'Observação')['resultados'])
        assert (cls.primeira['linha_fim'], cls.segunda['linha_inicio']) == (40, 37), (cls.primeira, cls.segunda)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def evidencia(self, trecho, inicio=None, fim=None, hit=None):
        hit = hit or self.primeira
        return {'id': 'E001', 'documento_id': hit['documento_id'], 'modo': 'indexada', 'original': hit['original'],
                'original_sha256': hit['original_sha256'], 'fonte_textual': hit['fonte_textual'],
                'fonte_sha256': hit['fonte_sha256'],
                'indice': {'geracao': 'v1', 'referencia': hit['referencia'], **self.indice},
                'localizador': {'tipo': 'linhas', 'pagina_pdf': hit['pagina_pdf'],
                                'linha_inicio': inicio or hit['linha_inicio'], 'linha_fim': fim or hit['linha_fim'],
                                'descricao': ''},
                'trecho': trecho, 'atribuicao': 'Fonte sintética', 'contexto': 'Teste.', 'limitacoes': 'Sintético.'}

    def conferir(self, *args, **kwargs):
        return conferir_evidencia(self.root, 'ocr', 'R001', self.evidencia(*args, **kwargs))

    def recusa(self, *args, **kwargs):
        with self.assertRaises(CitacaoRecusada) as caught:
            self.conferir(*args, **kwargs)
        mensagem = str(caught.exception)
        for palavra in PALAVRAS_DO_DOCUMENTO:  # a recusa vai também ao recibo, ao log e ao estado da etapa
            self.assertNotIn(palavra, mensagem)
        return caught.exception, mensagem

    def test_duas_linhas_com_espaco_no_lugar_da_quebra_passam(self):
        trecho = 'Fatura n. 0001 emitida em 03/02, no valor de R$ 1.234,56.'
        selecionado = '\n'.join(linhas_do_documento()[4:6])
        self.assertNotIn(trecho, selecionado)  # a comparação exata de antes recusava
        self.assertEqual(self.conferir(trecho, 5, 6)['evidencia']['trecho'], trecho)
        self.conferir(trecho)  # sem intervalo: a passagem inteira
        self.conferir('Total geral: R$ 9,99', 12, 12)

    def test_hifen_juntado_e_letra_trocada_continuam_recusados(self):
        for trecho in ('O faturamento sintético consta aqui.', 'Fatura n. 0002 emitida'):
            exc, mensagem = self.recusa(trecho)
            self.assertTrue(mensagem.startswith('Trecho literal não corresponde ao intervalo autorizado: a evidência cita '
                                                'as linhas 1 a 40, e a passagem lida vai da linha 1 à 40.'), mensagem)
            self.assertIn('não está na passagem lida nem na sua página', mensagem)
            self.assertIn('juntar palavras partidas por hífen', mensagem)
            self.assertEqual((exc.no_trecho, exc.na_unidade), (None, None))
        self.conferir('O fatu- ramento sintético consta aqui.', 10, 11)  # como está, com o hífen

    def test_intervalo_errado_por_uma_linha_diz_onde_o_trecho_esta(self):
        exc, mensagem = self.recusa('Fatura n. 0001 emitida', 6, 6)
        self.assertIn('a evidência cita as linhas 6 a 6, e a passagem lida vai da linha 1 à 40.', mensagem)
        self.assertIn('O trecho está nas linhas 5 a 5 da passagem: corrija linha_inicio e linha_fim', mensagem)
        self.assertEqual(exc.no_trecho, (5, 5))
        exc, mensagem = self.recusa('Fatura n. 0001 emitida em 03/02', 5, 5)  # atravessa a linha de baixo
        self.assertEqual(exc.no_trecho, (5, 6))

    def test_linha_da_pagina_fora_da_passagem(self):
        # O ler devolve a unidade inteira; só o bloco da passagem vale para a referência lida.
        exc, mensagem = self.recusa('Observação sintética exclusiva')
        # Desde a passagem-vizinha (18/12): a recusa nomeia a passagem que contém a linha, em vez de mandar buscá-la.
        ref = self.segunda['referencia']
        self.assertIn(f'O trecho está nas linhas 50 a 50 da página, fora desta passagem; elas estão na passagem {ref} '
                      f'(linhas 37 a 60): cite a referência {ref} com as linhas 50 a 50', mensagem)
        self.assertEqual((exc.no_trecho, exc.na_unidade), (None, (50, 50)))
        exc, mensagem = self.recusa('Observação sintética exclusiva', 50, 50)
        self.assertTrue(mensagem.startswith('Intervalo fora da passagem indexada: a evidência cita as linhas 50 a 50, e '
                                            'a passagem lida vai da linha 1 à 40.'), mensagem)
        self.assertEqual(exc.na_unidade, (50, 50))
        self.conferir('Observação sintética exclusiva', 50, 50, hit=self.segunda)  # a passagem certa

    def test_fidelidade_classifica_pelo_mesmo_comeco_e_pela_mesma_regra(self):
        ler = lambda nativa: __import__('indice_sqlite').ler_passagem(self.root, 'ocr', 'R001', nativa, registrar=False)
        ruim = self.evidencia('Fatura n. 0002 emitida')
        with self.assertRaises(CitacaoRecusada) as caught:
            conferir_evidencia(self.root, 'ocr', 'R001', ruim)
        self.assertEqual(fidelidade.motivo_da_evidencia(ruim, caught.exception, ler), 'trecho_fora_da_passagem')
        fora = self.evidencia('Fatura n. 0001 emitida', 50, 50)
        self.assertEqual(fidelidade.motivo_da_evidencia(fora, ValueError('outra'), ler), 'localizador_fora_da_passagem')
        # Uma evidência recusada por outro motivo, com o trecho que passa pela regra nova, não se classifica pelo trecho.
        boa = self.evidencia('Fatura n. 0001 emitida em 03/02', 5, 6)
        self.assertEqual(fidelidade.motivo_da_evidencia(boa, ValueError('outra'), ler), 'indice_divergente')
        self.assertEqual(fidelidade.IMPLEMENTACAO, 'fidelidade-1.5.2')

    def test_trecho_gravado_e_o_do_documento_e_continua_conferindo(self):
        modelo = self.evidencia('Fatura n. 0001 emitida em 03/02', 5, 6)
        gravado = trecho_do_documento(self.root, 'ocr', 'R001', modelo)
        self.assertEqual(gravado, 'Fatura  n.  0001  emitida\nem 03/02')
        evidencia = {**modelo, 'trecho': gravado}
        selecionado = '\n'.join(linhas_do_documento()[4:6])
        self.assertIn(gravado, selecionado)  # a comparação exata de antes também aceita o gravado
        self.assertEqual(conferir_evidencia(self.root, 'ocr', 'R001', evidencia)['evidencia']['trecho'], gravado)
        # «Ver contexto» (indice_achados.evidencia) confere o gravado assim, com registro de leitura da pessoa.
        contexto = conferir_evidencia(self.root, 'ocr', 'R001', evidencia, registrar=True)
        self.assertEqual(contexto['evidencia']['trecho'], gravado)
        ler = lambda nativa: __import__('indice_sqlite').ler_passagem(self.root, 'ocr', 'R001', nativa, registrar=False)
        self.assertEqual(fidelidade.motivo_da_evidencia(evidencia, ValueError('outra'), ler), 'indice_divergente')

    def test_falha_de_leitura_no_recorte(self):
        # R1 sobre 364a8666: a recusa do índice (ValueError) fica com o trecho como veio e deixa uma linha de log sem texto;
        # qualquer outra falha sobe e recusa, em vez de deixar passar sem recorte.
        evidencia = self.evidencia('Fatura n. 0001 emitida em 03/02', 5, 6)
        for falha in (OSError('disco sintético'), __import__('sqlite3').OperationalError('banco sintético')):
            with patch.object(registros_achados, 'ler_passagem', side_effect=falha), \
                    self.assertRaises(type(falha)):
                trecho_do_documento(self.root, 'ocr', 'R001', evidencia)
        with patch.object(registros_achados, 'ler_passagem', side_effect=ValueError('Referencia nao encontrada.')), \
                self.assertLogs('vlado.registros', 'WARNING') as logs:
            self.assertEqual(trecho_do_documento(self.root, 'ocr', 'R001', evidencia), evidencia['trecho'])
        self.assertEqual(len(logs.output), 1)
        self.assertIn('E001', logs.output[0])
        self.assertIn('(ValueError)', logs.output[0])
        for palavra in PALAVRAS_DO_DOCUMENTO + ('03/02', 'Referencia'):
            self.assertNotIn(palavra, logs.output[0])
        with self.assertNoLogs('vlado.registros'):  # fora de forma: a checagem recusa sozinha, sem linha
            self.assertEqual(trecho_do_documento(self.root, 'ocr', 'R001', {**evidencia, 'indice': None}),
                             evidencia['trecho'])
            self.assertEqual(trecho_do_documento(self.root, 'ocr', 'R001', {**evidencia, 'localizador': 'x'}),
                             evidencia['trecho'])

    def test_trecho_que_nao_confere_ou_exato_fica_como_veio(self):
        for trecho, inicio, fim in (('Fatura  n.  0001', 5, 5), ('Fatura n. 0002', 5, 5),  # exato; ausente
                                    ('Fatura n. 0001', 50, 50),  # fora da passagem: a checagem recusa
                                    ('Observação sintética', None, None)):  # na página, fora da passagem
            evidencia = self.evidencia(trecho, inicio, fim)
            self.assertEqual(trecho_do_documento(self.root, 'ocr', 'R001', evidencia), trecho)
        visual = {**self.evidencia('x'), 'modo': 'visual'}
        self.assertEqual(trecho_do_documento(self.root, 'ocr', 'R001', visual), 'x')
        quebrada = {**self.evidencia('Fatura n. 0001'), 'indice': None}
        self.assertEqual(trecho_do_documento(self.root, 'ocr', 'R001', quebrada), 'Fatura n. 0001')


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.linhas = []

    def emit(self, record):
        self.linhas.append(record.getMessage() + (self.format(record) if record.exc_info else ''))


class RecusaNoFluxoTest(unittest.TestCase):
    """O fluxo pela Mesa simulada: a chamada de ferramenta vai pelo caminho do modelo (item/tool/call)."""
    start = fixture.CodexIntegrationTest.start

    def setUp(self):
        fixture.CodexIntegrationTest.setUp(self)
        self.identifier = self.start()
        self.ctx = self.manager.contexts[self.identifier]
        self.refs = {}
        self.chamada = 900
        self.logs = _Logs()
        logging.getLogger().addHandler(self.logs)
        self.addCleanup(logging.getLogger().removeHandler, self.logs)

    def tool(self, args):
        return self.manager.ferramenta(self.identifier, args)[0]

    def wait_stage(self, stage, attempt=1):
        esperar(lambda: self.ctx['meta'].get('etapa') == stage and self.ctx['meta'].get('tentativa_etapa') == attempt
                and self.ctx['meta'].get('turn_id'))

    def end(self):
        turn = self.ctx['meta']['turn_id']
        self.manager.rpc.emit('item/completed', {'item': {'id': 'raw-' + turn, 'type': 'agentMessage',
                              'phase': 'final_answer', 'text': 'Mensagem provisória da fixture.'}})
        self.manager.rpc.emit('turn/completed', {'turn': {'id': turn, 'status': 'completed'}})

    def ate_a_geracao(self):
        for stage in ('inventario', 'plano', 'busca'):
            self.wait_stage(stage)
            self.tool({'acao': 'guardar', 'etapa': stage, 'texto': entrega(stage, self.tool, self.refs)})
            self.end()
        self.wait_stage('geracao_inicial')

    def pelo_modelo(self, args):
        """A tool call as the model makes it; the answer the provider gets."""
        self.chamada += 1
        self.manager.rpc.emit('item/tool/call', {'tool': 'consultar_acervo', 'arguments': args,
                                                 'callId': f'c{self.chamada}', 'turnId': self.ctx['meta']['turn_id']},
                              request=self.chamada)
        return self.manager.rpc.answer(self.chamada)['result']

    def entrega(self, *evidencias):
        hit = self.refs['hit']
        return json.dumps({'texto': 'Geração inicial sintética.', 'achados': [{
            'subquestao': 'O que declara a fonte sintética?', 'redacao': 'A fonte sintética declara valor 123.',
            'natureza': 'alegacao_atribuida', 'limitacoes': 'Sintética.',
            'evidencias': [{'referencia': hit['referencia'], 'papel': 'suporte', 'justificativa': 'Literal.',
                            'atribuicao': 'Fonte sintética', 'contexto': 'Fixture.', 'limitacoes': 'Sintética.', **e}
                           for e in evidencias]}]}, ensure_ascii=False)

    def guardar(self, texto):
        return self.pelo_modelo({'acao': 'guardar', 'etapa': 'geracao_inicial', 'texto': texto})

    def test_recusa_nomeia_as_evidencias_e_a_etapa_aceita_nova_entrega_no_mesmo_turno(self):
        self.ate_a_geracao()
        primeira_linha = self.refs['hit']['trecho'].splitlines()[0]
        resposta = self.guardar(self.entrega({'trecho': primeira_linha},
                                             {'trecho': 'Valor 124 inventado.'},
                                             {'trecho': primeira_linha, 'linha_inicio': 2, 'linha_fim': 2}))
        self.assertFalse(resposta['success'])
        texto = resposta['contentItems'][0]['text']
        self.assertTrue(texto.startswith('Citação recusada em 2 evidência(s) desta entrega; nada foi publicado.'), texto)
        self.assertIn('ainda neste turno: a etapa não acabou.', texto)
        self.assertNotIn('evidência 1:', texto)
        self.assertIn('- A001 (item 1 de achados), evidência 2: Trecho literal não corresponde', texto)
        self.assertIn('- A001 (item 1 de achados), evidência 3: Trecho literal não corresponde', texto)
        self.assertIn('O trecho está nas linhas 1 a 1 da passagem', texto)
        self.assertLessEqual(len(texto), registros_achados.LIMITE_DA_RECUSA)
        # Nada do documento nem do trecho inventado no recibo de operação, no log, nos eventos ou no estado da etapa.
        run = self.ctx['run']
        recibos = [p.read_text(encoding='utf-8') for p in (run / 'saidas/achados/operacoes').glob('*.json')]
        self.assertTrue(any('"falha"' in r and 'Trecho literal' in r for r in recibos))
        avisos = json.dumps([e for e in self.ctx['events'] if e['tipo'] != 'fonte'], ensure_ascii=False)
        estado = (run / 'saidas/codex_fluxo_estado.json').read_text(encoding='utf-8')
        self.assertIn('Citação recusada em 2', estado)  # o estado guarda a recusa (vai à segunda tentativa)
        self.assertTrue(any('Citação recusada em 2' in linha for linha in self.logs.linhas), self.logs.linhas)
        self.assertIn('Citação recusada em 2', avisos)
        for lugar in recibos + self.logs.linhas + [avisos, estado, texto]:
            for palavra in PALAVRAS_DO_DOCUMENTO:
                self.assertNotIn(palavra, lugar)
        self.assertEqual(self.ctx['meta']['tentativa_etapa'], 1)
        # A mesma etapa, no mesmo turno: a entrega corrigida passa e a etapa acaba sem a segunda tentativa.
        resposta = self.guardar(self.entrega({'trecho': primeira_linha}, {'trecho': primeira_linha, 'linha_inicio': 1,
                                                                           'linha_fim': 1}))
        self.assertTrue(resposta['success'], resposta)
        self.assertIn('"etapa_validada"', resposta['contentItems'][0]['text'])
        self.end()
        self.wait_stage('revisao')

    def test_a_segunda_tentativa_recebe_a_recusa_nomeada(self):
        self.ate_a_geracao()
        self.assertFalse(self.guardar(self.entrega({'trecho': 'Valor 124 inventado.'}))['success'])
        self.end()  # o modelo encerrou o turno sem corrigir
        self.wait_stage('geracao_inicial', 2)
        prompt = self.manager.rpc.calls[-1][1]['input'][0]['text']
        self.assertIn('Corrija a falha anterior: Citação recusada em 1 evidência(s)', prompt)
        self.assertIn('- A001 (item 1 de achados), evidência 1: Trecho literal não corresponde', prompt)

    def test_trecho_de_duas_linhas_com_espacos_trocados_passa_de_primeira(self):
        self.ate_a_geracao()
        um, dois = self.refs['hit']['trecho'].splitlines()[:2]
        trecho = '  '.join(um.split(' ')) + ' ' + dois  # espaços dobrados e a quebra de linha virando espaço
        resposta = self.guardar(self.entrega({'trecho': trecho, 'linha_inicio': 1, 'linha_fim': 2},
                                             {'trecho': um}))
        self.assertTrue(resposta['success'], resposta)
        # R1: grava-se o texto do documento, com a quebra de linha; o exato fica como veio.
        evidencias = self.ctx['pipeline'].data['evidencias']
        self.assertEqual([e['trecho'] for e in evidencias], [um + '\n' + dois, um])
        run = self.ctx['run']
        publicada, _ = registros_achados.carregar(self.root, 'alpha', run.name, 'r1_busca')
        self.assertEqual([e['trecho'] for e in publicada['evidencias']], [um + '\n' + dois, um])
        brutas = next(a for a in publicada['artefatos'] if a['tipo'] == 'evidencias')
        brutas = json.loads((run / brutas['arquivo']).read_text(encoding='utf-8'))
        self.assertEqual(brutas[0]['trecho'], um + '\n' + dois)
        # A versão do modelo fica só na entrega bruta da tentativa (saídas brutas não se reescrevem).
        tentativas = [json.loads(p.read_text(encoding='utf-8'))['conteudo_recebido']
                      for p in (run / 'saidas').glob('codex_tentativa_geracao_inicial_*.json')]
        self.assertTrue(any(trecho in json.loads(t)['achados'][0]['evidencias'][0]['trecho'] for t in tentativas))

    def falhar_uma_vez(self, falha):
        real, chamadas = registros_achados.ler_passagem, []

        def ler(*args, **kwargs):
            chamadas.append(1)
            if len(chamadas) == 1:
                raise falha
            return real(*args, **kwargs)
        return patch.object(registros_achados, 'ler_passagem', side_effect=ler)

    def test_leitura_que_falha_so_no_recorte_nao_passa_sem_recorte(self):
        # R1 sobre 364a8666: antes, a entrega era aceita com a versão do modelo e sem linha de log.
        self.ate_a_geracao()
        um, dois = self.refs['hit']['trecho'].splitlines()[:2]
        entrega = self.entrega({'trecho': um + ' ' + dois, 'linha_inicio': 1, 'linha_fim': 2})
        with self.falhar_uma_vez(OSError('disco sintético')):
            resposta = self.guardar(entrega)
        self.assertFalse(resposta['success'], resposta)
        self.assertEqual(registros_achados.listar(self.root, 'alpha', self.ctx['run'].name)['revisoes'], [])
        resposta = self.guardar(entrega)  # no mesmo turno, com a leitura de volta
        self.assertTrue(resposta['success'], resposta)
        self.assertEqual(self.ctx['pipeline'].data['evidencias'][0]['trecho'], um + '\n' + dois)

    def test_caminho_da_falha_nao_vai_ao_prompt_da_segunda_tentativa_nem_ao_estado(self):
        # Passada de segurança da Tranca (18/12): a resposta no turno já saía sem caminho; a segunda tentativa levava ao
        # provedor «Corrija a falha anterior: [Errno 13] Permission denied: 'C:\\...'», e o estado da etapa guardava o mesmo.
        self.ate_a_geracao()
        um, dois = self.refs['hit']['trecho'].splitlines()[:2]
        arquivo = self.root / 'execucoes' / 'alpha' / 'índice sintético.sqlite'
        with self.falhar_uma_vez(PermissionError(13, 'Permission denied', str(arquivo))):
            resposta = self.guardar(self.entrega({'trecho': um + ' ' + dois, 'linha_inicio': 1, 'linha_fim': 2}))
        self.assertFalse(resposta['success'], resposta)
        self.assertEqual(resposta['contentItems'][0]['text'], 'PermissionError (EACCES)')
        inteira = self.ctx['pipeline'].last_error  # o atributo guarda o texto inteiro, para o log do servidor
        self.assertIn('sintético.sqlite', inteira)
        sem_caminho = '[Errno 13] Permission denied: ' + CAMINHO_OMITIDO
        estado = (self.ctx['run'] / 'saidas/codex_fluxo_estado.json').read_text(encoding='utf-8')
        self.assertEqual(json.loads(estado)['ultima_falha'], sem_caminho)
        self.end()  # o modelo encerrou o turno sem entregar de novo
        self.wait_stage('geracao_inicial', 2)
        prompt = self.manager.rpc.calls[-1][1]['input'][0]['text']
        self.assertTrue(prompt.endswith('Corrija a falha anterior: ' + sem_caminho), prompt[-200:])
        for lugar in (estado, prompt):
            for pedaco in (self.root.name, 'sintético.sqlite', 'execucoes'):
                self.assertNotIn(pedaco, lugar[lugar.find('ultima_falha'):] if lugar is estado else lugar[-300:])
        self.assertNotIn(self.root.name, prompt)
        self.assertTrue(any('sintético.sqlite' in linha for linha in self.logs.linhas))  # o log segue com o texto inteiro

    def test_linhas_nulas_contam_como_omitidas(self):
        # Passada de segurança da Tranca (18/12): a recusa da citação manda omitir linha_inicio e linha_fim para citar a
        # passagem inteira; quem respondia com null era recusado de novo («Texto requer intervalo de linhas observáveis»).
        self.ate_a_geracao()
        hit = self.refs['hit']
        um, dois = hit['trecho'].splitlines()[:2]
        resposta = self.guardar(self.entrega({'trecho': um, 'linha_inicio': None, 'linha_fim': None},
                                             {'trecho': dois, 'linha_inicio': hit['linha_inicio'] + 1, 'linha_fim': None},
                                             {'trecho': um, 'linha_inicio': None, 'linha_fim': hit['linha_inicio']},
                                             {'trecho': um}))
        self.assertTrue(resposta['success'], resposta)
        inteira = (hit['linha_inicio'], hit['linha_fim'])
        self.assertLess(*inteira)
        self.assertEqual([(e['localizador']['linha_inicio'], e['localizador']['linha_fim'])
                          for e in self.ctx['pipeline'].data['evidencias']],
                         [inteira, (inteira[0] + 1, inteira[1]), (inteira[0], inteira[0]), inteira])

    def test_recusa_do_indice_so_no_recorte_deixa_linha_de_log(self):
        self.ate_a_geracao()
        um, dois = self.refs['hit']['trecho'].splitlines()[:2]
        with self.falhar_uma_vez(ValueError('Referencia nao encontrada.')):
            resposta = self.guardar(self.entrega({'trecho': um + ' ' + dois, 'linha_inicio': 1, 'linha_fim': 2}))
        self.assertTrue(resposta['success'], resposta)
        self.assertEqual(self.ctx['pipeline'].data['evidencias'][0]['trecho'], um + ' ' + dois)
        linhas = [linha for linha in self.logs.linhas if 'gravado como veio' in linha]
        self.assertEqual(len(linhas), 1, self.logs.linhas)
        self.assertIn('E001', linhas[0])
        for palavra in PALAVRAS_DO_DOCUMENTO:
            self.assertNotIn(palavra, linhas[0])


class RegistrarDoAgenteDeChatTest(unittest.TestCase):
    """R2 sobre 364a8666: ``achados.py registrar`` (``registros_achados.publicar``) grava como a Mesa."""

    def setUp(self):
        self.fx = Ambiente()
        self.addCleanup(self.fx.cleanup)
        self.data = self.fx.dados()
        # E001 cita a linha 1; o modelo junta a linha 2 com espaço e dobra um espaço.
        self.data['evidencias'][0]['trecho'] = 'A  fonte declara valor 12. Outra versão'
        self.data['evidencias'][0]['localizador'].update(linha_inicio=1, linha_fim=2)

    def trechos(self, revisao):
        return [e['trecho'] for e in registros_achados.carregar(self.fx.root, 'alpha', 'R001', revisao)[0]['evidencias']]

    def recibos(self):
        return [json.loads(p.read_text(encoding='utf-8'))
                for p in (self.fx.run() / 'saidas/achados/operacoes').glob('*.json')]

    def test_publicar_recorta_as_evidencias_novas(self):
        recibo = registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.data)
        self.assertEqual(self.trechos('r1')[:2], ['A fonte declara valor 12.\nOutra versão', 'Outra versão declara valor 14.'])
        self.assertEqual(recibo['trechos_recortados'], ['E001'])  # R1 sobre 588f9baa: o recibo avisa

    def test_revisao_seguinte_parte_da_publicada_e_nao_do_candidato(self):
        # O que o prompt 04 e o ACHADOS_IA.md dizem: o candidato antigo leva o trecho do modelo e é recusado.
        recibo = registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.data)
        with self.assertRaisesRegex(ValueError, 'Histórico alterado/removido: evidencias'):
            registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.fx.sucessora(self.data, recibo, 'r2'))
        publicada, _ = registros_achados.carregar(self.fx.root, 'alpha', 'R001', 'r1')
        segunda = registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.fx.sucessora(publicada, recibo, 'r2'))
        self.assertEqual(segunda['trechos_recortados'], [])

    def test_leitura_direta_tambem_recorta(self):
        # R2 sobre 588f9baa: a checagem compara a leitura direta com os espaços normalizados; grava-se o do documento.
        data = self.fx.dados(indexed=False)
        self.assertEqual(data['evidencias'][0]['modo'], 'direta')
        data['evidencias'][0]['trecho'] = 'valor 12.   Outra versão declara'
        data['evidencias'][0]['localizador'].update(linha_inicio=1, linha_fim=2)
        recibo = registros_achados.publicar(self.fx.root, 'alpha', 'R001', data)
        self.assertEqual(recibo['trechos_recortados'], ['E001'])
        self.assertEqual(self.trechos('r1')[0], 'valor 12.\nOutra versão declara')
        # A leitura que a rodada recusa (ValueError) fica com o trecho como veio e uma linha de log sem texto.
        evidencia = {**data['evidencias'][0], 'trecho': 'valor 12. Outra'}
        with patch.object(registros_achados, '_arquivo', side_effect=ValueError('Fonte sintética divergente')), \
                self.assertLogs('vlado.registros', 'WARNING') as logs:
            self.assertEqual(registros_achados.trecho_do_documento(self.fx.root, 'alpha', 'R001', evidencia),
                             'valor 12. Outra')
        self.assertIn('E001', logs.output[0])
        self.assertNotIn('valor', logs.output[0])
        self.assertNotIn('sintética', logs.output[0])
        # Fora de forma, ou com referência de índice numa leitura direta: a checagem recusa sozinha, sem linha.
        with self.assertNoLogs('vlado.registros'):
            for errada in ({**evidencia, 'indice': {'referencia': 'x'}}, {**evidencia, 'fonte_textual': 'entradas/outra.txt'}):
                self.assertEqual(registros_achados.trecho_do_documento(self.fx.root, 'alpha', 'R001', errada),
                                 'valor 12. Outra')
        self.assertEqual(registros_achados.trecho_do_documento(self.fx.root, 'alpha', 'R001',
                                                               {**evidencia, 'trecho': 'valor 12.'}), 'valor 12.')

    def test_falha_do_sqlite_deixa_recibo_de_falha(self):
        # Nota da Coruja sobre 588f9baa: já era assim (sem recibo); agora o recibo de falha fica, no recorte e na checagem.
        import sqlite3
        for recortar in (True, False):
            with patch.object(registros_achados, 'ler_passagem', side_effect=sqlite3.OperationalError('disk I/O error')), \
                    self.assertRaises(sqlite3.OperationalError):
                registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.data, recortar=recortar)
        self.assertEqual([(r['estado'], r['erro']) for r in self.recibos()], [('falha', 'disk I/O error')] * 2)
        self.assertEqual(registros_achados.listar(self.fx.root, 'alpha', 'R001')['revisoes'], [])

    def test_sem_recorte_e_so_nas_novas(self):
        recibo = registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.data, recortar=False)
        self.assertNotIn('trechos_recortados', recibo)  # a Mesa recorta antes e não pede o aviso
        self.assertEqual(self.trechos('r1')[0], 'A  fonte declara valor 12. Outra versão')  # como a Mesa a entrega
        # Na sucessora, E001 já está na revisão anterior: não é nova e fica como foi gravada.
        segunda = registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.fx.sucessora(self.data, recibo, 'r2'))
        self.assertEqual(self.trechos('r2')[0], 'A  fonte declara valor 12. Outra versão')
        self.assertEqual(segunda['trechos_recortados'], [])

    def test_recorte_que_falha_recusa_a_publicacao_com_recibo(self):
        with patch.object(registros_achados, 'ler_passagem', side_effect=OSError('disco sintético')), \
                self.assertRaises(OSError):
            registros_achados.publicar(self.fx.root, 'alpha', 'R001', self.data)
        self.assertEqual(registros_achados.listar(self.fx.root, 'alpha', 'R001')['revisoes'], [])
        recibos = [json.loads(p.read_text(encoding='utf-8'))
                   for p in (self.fx.run() / 'saidas/achados/operacoes').glob('*.json')]
        self.assertEqual([(r['operacao'], r['estado']) for r in recibos], [('registrar', 'falha')])


if __name__ == '__main__':
    unittest.main()
