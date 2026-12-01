"""P92: o ID citado em prosa ou em trecho de fonte não é ID do conjunto (registros_achados.ids_conferem).

Antes, ``validar`` exigia que os A000/E000 achados por regex em TODO o texto dos relatórios brutos fossem EXATAMENTE os IDs do conjunto:
«O anexo A100 traz o valor.» recusava a entrega inteira. Agora o que o relatório afirma como estrutura (o bloco JSON que fecha o texto,
nas chaves id/achado_id/evidencia_id) é o que se compara com o conjunto; o relatório sem esse bloco (a lista de IDs do exemplo e das
rodadas antigas) é lido como sempre. A regra é monótona: tudo o que validava continua validando (a propriedade abaixo, com semente fixa,
compara com a regra de 251a238). Sem rede nem API: textos e JSON sintéticos.
"""
import json
from pathlib import Path
import random
import re
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from comum import sha256  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from registros_achados import MAXIMO_BLOCOS_JSON, carregar, ids_conferem, publicar  # noqa: E402


def regra_de_hoje(estruturados, textos, prefixo):
    """A regra de 251a238, linha a linha: as ocorrências por regex em todo o texto são exatamente o conjunto."""
    ids = set(re.findall(r'\b' + prefixo + r'[0-9]{3,}\b', '\n'.join(textos)))
    return set(estruturados) == ids


def bloco(prefixo, ids, indent=2, ascii_=True, extras=()):
    """O que o backend escreve: o JSON dos registros (``id`` na raiz de cada um, ``achado_id``/``evidencia_id`` nos vínculos)."""
    itens = [{'id': i, 'redacao': f'Texto com {prefixo}901 e {prefixo}9020 citados em prosa.', 'trecho': f'Lote {prefixo}903.'} for i in ids]
    vinculos = [{'achado_id': i if prefixo == 'A' else 'A001', 'evidencia_id': i if prefixo == 'E' else 'E001', 'justificativa': f'Ver {prefixo}904.'} for i in ids]
    return json.dumps({'registros': itens + list(extras), 'vinculos': vinculos}, indent=indent, ensure_ascii=ascii_)


class UnidadeTest(unittest.TestCase):
    S = {'A001', 'A002'}

    def conferem(self, textos, estruturados=None, prefixo='A'):
        return ids_conferem(self.S if estruturados is None else estruturados, textos, prefixo)

    def test_os_casos_da_viga_a_prosa_e_o_trecho_nao_sao_ids(self):
        fim = '\n\n' + bloco('A', sorted(self.S))
        for prosa in ('O anexo A100 traz o valor.', 'Ver o anexo A100.', 'Lote A123.', 'A100\nA999 A12345'):
            with self.subTest(prosa=prosa):
                self.assertTrue(self.conferem([prosa + ' A001 A002' + fim]))
                self.assertFalse(regra_de_hoje(self.S, [prosa + ' A001 A002' + fim], 'A'))
        self.assertTrue(ids_conferem({'E001'}, ['Lote E123.\n\n' + bloco('E', ['E001'])], 'E'))

    def test_controles_sem_id_novo_e_ids_curtos(self):
        fim = '\n\n' + bloco('A', sorted(self.S))
        self.assertTrue(self.conferem(['O anexo A10 traz o valor.' + fim]))
        self.assertTrue(self.conferem(['Sem nenhum.' + fim]))

    def test_id_inventado_na_estrutura_continua_recusado(self):
        self.assertFalse(self.conferem(['A001 A002 A100\n\n' + bloco('A', ['A001', 'A002', 'A100'])]))
        self.assertFalse(self.conferem(['A001 A002\n\n' + bloco('A', ['A001', 'A002'], extras=[{'id': 'A100'}])]))
        self.assertFalse(self.conferem(['A001 A002\n\n{"vinculos": [{"achado_id": "A100"}, {"achado_id": "A001"}, {"achado_id": "A002"}]}']))

    def test_id_do_conjunto_que_nenhum_relatorio_cita_continua_recusado(self):
        self.assertFalse(self.conferem(['A001\n\n' + bloco('A', ['A001'])]))
        self.assertFalse(self.conferem(['Sem ids.\n\n[]']))
        self.assertFalse(self.conferem([]))
        self.assertTrue(self.conferem([], estruturados=set()))

    def test_relatorio_sem_json_e_lido_como_sempre(self):
        for textos, esperado in ((['A001 A002 · redações sintéticas.'], True), (['A001@v1 A002@v1 · redações.'], True),
                                 (['A001 A002 A100 · redações.'], False), (['O anexo A100.\nA001 A002'], False), (['A001'], False)):
            with self.subTest(textos=textos):
                self.assertEqual(self.conferem(textos), esperado)
                self.assertEqual(regra_de_hoje(self.S, textos, 'A'), esperado)

    def test_varios_relatorios_do_mesmo_tipo_somam_as_ocorrencias(self):
        self.assertTrue(self.conferem(['A001\n\n' + bloco('A', ['A001']), 'A002 · lista antiga.']))
        self.assertFalse(self.conferem(['A001\n\n' + bloco('A', ['A001']), 'A002 A100 · lista antiga.']))

    # --- condição 2: a prosa com linha que abre { ou [ ---------------------------------------------------------------------
    def test_bloco_que_o_modelo_escreve_na_prosa_nao_e_a_estrutura_quando_o_do_backend_vem_depois(self):
        prosa = 'Relatório.\n{"id": "A100", "redacao": "x"}\nMais prosa A001 A002.\n[{"achado_id": "A100"}]\n'
        self.assertTrue(self.conferem([prosa + '\n' + bloco('A', sorted(self.S))]))

    def test_bloco_valido_que_fecha_o_texto_conta_como_estrutura(self):
        """Dito, não escondido: se o último bloco do texto é o do modelo e o do backend não existe, ele é a estrutura."""
        self.assertFalse(self.conferem(['A001 A002\n{"id": "A100"}']))
        self.assertFalse(self.conferem(['A001 A002\n{"id": "A100"}\n\n  ']))

    def test_json_malformado_nao_lanca_e_o_texto_volta_a_ser_lido_como_sempre(self):
        for lixo in ('{"id": "A100"', '[', '{', '{"id": A100}', '[1, 2,', '{"a": 1}}', '}{', '[{"id": "A100"},', '{"id": "A100"} lixo'):
            for textos in ([f'A001 A002\n{lixo}'], [f'A001 A002 A100\n{lixo}'], [f'{lixo}\nA001 A002']):
                with self.subTest(lixo=lixo, textos=textos):
                    self.assertEqual(self.conferem(textos), regra_de_hoje(self.S, textos, 'A'))

    def test_candidato_que_falha_no_meio_nao_deixa_id_para_o_proximo(self):
        """Um bloco que já entregou objetos ao ler e quebrou depois não contamina o bloco do backend que vem em seguida."""
        quebrado = '[{"id": "A100"}, {"id": "A200"},\nProsa A001 A002.\n\n'
        self.assertTrue(self.conferem([quebrado + bloco('A', sorted(self.S))]))
        self.assertTrue(self.conferem([quebrado + '{"id": "A100"\n' + bloco('A', sorted(self.S))]))

    def test_chave_repetida_conta_todos_os_valores(self):
        self.assertFalse(self.conferem(['A001 A002 A100\n\n{"id": "A100", "id": "A001"}']))
        self.assertFalse(self.conferem(['A001 A002 A100\n\n[{"id": "A001", "id": "A100"}, {"id": "A002"}]']))
        self.assertTrue(self.conferem(['A001 A002 A100\n\n{"id": "A001", "id": "A002", "nota": "A100"}']))

    def test_chaves_e_valores_que_nao_sao_id_nao_contam(self):
        texto = 'A001 A002 A100\n\n' + json.dumps({'id': 'A001', 'outro': {'id': 'A002', 'documento_id': 'A100', 'rotulo': 'A100', 'lista': ['A100']}})
        self.assertTrue(self.conferem([texto]))
        self.assertTrue(self.conferem(['A001 A002 A100\n\n{"id": ["A100"]}']))  # valor que não é texto: ignorado
        self.assertTrue(self.conferem(['A001 A002 A100\n\n{"id": 100, "achado_id": "a100", "evidencia_id": "A100"}']))  # E só conta no relatório de E

    def test_unicode_escapado_no_json_so_conta_se_tambem_ocorrer_no_texto(self):
        # "A100" decodifica para A100, mas o texto não tem a ocorrência A100: nunca recusa o que a regra de hoje aceitava.
        textos = ['A001 A002\n\n{"id": "\\u0041100", "x": "A001", "y": "A002"}']
        self.assertEqual(self.conferem(textos), regra_de_hoje(self.S, textos, 'A'))

    def test_bloco_gigante_e_valido_e_lido_uma_vez(self):
        ids = {f'A{n:05}' for n in range(1, 4001)}
        texto = ' '.join(sorted(ids)) + '\n\n' + bloco('A', sorted(ids))
        self.assertGreater(len(texto), 600_000)
        inicio = time.perf_counter()
        self.assertTrue(ids_conferem(ids, [texto], 'A'))
        self.assertLess(time.perf_counter() - inicio, 5)

    def test_texto_de_200_mil_caracteres_cheio_de_chaves_nao_trava_nem_lanca(self):
        aleatorio = random.Random(92)
        casos = {
            'abre_chaves_uma_por_linha': '{\n' * 100_000,
            'abre_colchetes_uma_por_linha': '[\n' * 100_000,
            'chaves_na_mesma_linha': '{' * 200_000,
            'colchetes_na_mesma_linha': '[' * 200_000,
            'objetos_nao_fechados': '{"id": "A100"\n' * 15_000,
            'objetos_fechados_um_por_linha': '{"id": "A100"}\n' * 12_000,
            'aninhado_fundo_em_uma_linha': '{"a":' * 40_000 + '1' + '}' * 40_000,
            'array_aninhado_fundo': '[' * 90_000 + ']' * 90_000,
            'vinte_mil_linhas_de_id': ''.join(f'[A{n:03}@v1] x\n' for n in range(1, 20_000)),
            'mistura': ''.join(aleatorio.choice(['{', '[', '"', ',', ':', '\n', '1', ' ', '}', ']', 'A100 ']) for _ in range(200_000)),
            'linhas_de_abertura_misturadas': ''.join(aleatorio.choice(['{"a":[\n', '[{"id":\n', '{\n', '[\n', '\n']) for _ in range(40_000)),
        }
        mais_lento = 0
        for nome, texto in casos.items():
            for sufixo in ('', '\n\nA001 A002'):
                with self.subTest(caso=nome, sufixo=bool(sufixo)):
                    inicio = time.perf_counter()
                    resultado = ids_conferem(self.S, [texto + sufixo], 'A')
                    gasto = time.perf_counter() - inicio
                    mais_lento = max(mais_lento, gasto)
                    self.assertLess(gasto, 3, f'{nome}: {gasto:.2f}s')
                    self.assertIsInstance(resultado, bool)
        print(f'\n[P92] 200 mil caracteres de chaves: o mais lento levou {mais_lento:.3f}s', file=sys.stderr)

    def test_so_as_ultimas_candidatas_sao_tentadas(self):
        """O bloco do backend é o último a abrir uma linha: com centenas de linhas que abrem { ou [ antes dele, ele ainda é achado."""
        prosa = ''.join(f'[fonte:{n:08x}] citação\n' for n in range(MAXIMO_BLOCOS_JSON * 4))
        self.assertTrue(self.conferem([prosa + 'A100 A001 A002\n\n' + bloco('A', sorted(self.S))]))


class PropriedadeTest(unittest.TestCase):
    """Quem validava continua validando: a regra de 251a238 contra a nova, sobre textos e JSON gerados com semente fixa."""

    POOL = ['001', '002', '003', '010', '100', '123', '555', '1000', '123456']

    def gerar(self, aleatorio, prefixo):
        todos = [prefixo + n for n in self.POOL]
        estruturados = set(aleatorio.sample(todos, aleatorio.randint(0, 4)))
        consistente = aleatorio.random() < 0.6
        pool = sorted(estruturados) or todos if consistente else todos

        def prosa():
            return ' '.join(aleatorio.choice(['o', 'anexo', 'traz', 'valor', aleatorio.choice(pool), 'linha', f'{prefixo}12', f'{prefixo}x1', f'x{prefixo}100'])
                            for _ in range(aleatorio.randint(0, 8)))

        def json_ok():
            ids = sorted(aleatorio.sample(pool, aleatorio.randint(0, min(3, len(pool)))))
            return bloco(prefixo, ids, indent=aleatorio.choice([None, 2, 4]), ascii_=aleatorio.random() < 0.8,
                         extras=[{'id': aleatorio.choice(pool)}] if aleatorio.random() < 0.2 else [])

        def malformado():
            texto = json_ok()
            return texto[:aleatorio.randint(1, max(1, len(texto)))] + aleatorio.choice(['', '}', ']', ',', ' lixo'])

        textos = []
        for _ in range(aleatorio.randint(1, 3)):
            partes = []
            for _ in range(aleatorio.randint(0, 4)):
                partes.append(aleatorio.choice([prosa, prosa, lambda: ' '.join(aleatorio.sample(pool, aleatorio.randint(0, min(3, len(pool))))) + ' · lista.',
                                                lambda: f'[{aleatorio.choice(pool)}@v1] citação', lambda: '{"id": "%s"}' % aleatorio.choice(pool), malformado,
                                                json_ok])())
            final = [json_ok()] if aleatorio.random() < 0.6 else []
            textos.append(aleatorio.choice(['\n', '\n\n']).join(partes + final))
        if consistente and estruturados:
            # as ocorrências cobrem o conjunto, para a regra de hoje aceitar com frequência
            textos[aleatorio.randrange(len(textos))] += '\n' + ' '.join(sorted(estruturados)) + ' · cobertura.'
        return estruturados, textos

    def test_nenhum_caso_em_que_a_regra_de_hoje_aceita_e_a_nova_recusa(self):
        aleatorio = random.Random(20261201)
        aceitos_antes = aceitos_agora = so_agora = total = 0
        contraexemplos = []
        for prefixo in ('A', 'E'):
            for _ in range(2500):
                estruturados, textos = self.gerar(aleatorio, prefixo)
                antes, agora = regra_de_hoje(estruturados, textos, prefixo), ids_conferem(estruturados, textos, prefixo)
                total += 1
                aceitos_antes += antes
                aceitos_agora += agora
                so_agora += (agora and not antes)
                if antes and not agora:
                    contraexemplos.append((prefixo, estruturados, textos))
        self.assertEqual(contraexemplos[:2], [])
        # a propriedade não é vazia: muitos casos aceitos antes, e a regra nova aceita casos que a de hoje recusava
        self.assertGreater(aceitos_antes, 400, (aceitos_antes, total))
        self.assertGreater(so_agora, 200, (so_agora, total))
        self.assertGreaterEqual(aceitos_agora, aceitos_antes)
        print(f'\n[P92] {total} casos: a regra de hoje aceita {aceitos_antes}, a nova {aceitos_agora} (só a nova: {so_agora}); nenhum que a de hoje aceita a nova recusa',
              file=sys.stderr)

    def test_a_regra_nova_recusa_o_que_a_de_hoje_recusava_quando_a_estrutura_erra(self):
        """O outro lado: o que continua protegido. Um ID inventado numa chave de ID do bloco final, ou um ID do conjunto ausente, recusa."""
        aleatorio = random.Random(92_001)
        recusados = 0
        for prefixo in ('A', 'E'):
            for _ in range(800):
                ids = sorted(aleatorio.sample([prefixo + n for n in self.POOL], aleatorio.randint(1, 4)))
                inventado = prefixo + aleatorio.choice(['801', '802', '2000'])
                with_extra = ' '.join(ids) + ' ' + aleatorio.choice(['', 'O anexo A100.']) + '\n\n' + bloco(prefixo, ids, extras=[{'id': inventado}])
                self.assertFalse(ids_conferem(set(ids), [with_extra], prefixo), with_extra[:200])
                ausente = ids[0]
                sem = ' '.join(ids[1:]) + '\n\n' + bloco(prefixo, ids[1:])
                self.assertFalse(ids_conferem(set(ids), [sem], prefixo), (ausente, sem[:200]))
                recusados += 2
        self.assertEqual(recusados, 3200)


class ValidarTest(unittest.TestCase):
    """Pela ``validar`` de verdade (publicar valida duas vezes, carregar de novo), com os relatórios brutos do backend e os antigos."""

    def setUp(self):
        self.fx = Ambiente()
        self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root

    def com_relatorios(self, data, cruzamentos=None, evidencias=None):
        for tipo, texto in (('cruzamentos', cruzamentos), ('evidencias', evidencias)):
            if texto is None:
                continue
            artefato = next(a for a in data['artefatos'] if a['tipo'] == tipo)
            caminho = self.fx.run() / artefato['arquivo']
            caminho.write_text(texto, encoding='utf-8')
            artefato['sha256'] = sha256(caminho)
        return data

    @staticmethod
    def backend(prosa, data):
        """Como o fluxo_codex escreve: a prosa do modelo, e depois o JSON dos achados e dos vínculos."""
        return prosa + '\n\n' + json.dumps({'achados': data['achados'], 'vinculos': data['vinculos']}, ensure_ascii=False, indent=2)

    def test_prosa_e_trecho_com_id_nao_recusam_a_entrega_e_a_revisao_carrega(self):
        data = self.fx.dados()
        cruzamentos = self.backend('O anexo A100 traz o valor. A001 e A002 são os achados; ver também A999.', data)
        evidencias = json.dumps([dict(e, contexto='Lote E123 e E999.') for e in data['evidencias']], ensure_ascii=False, indent=2)
        data = self.com_relatorios(data, cruzamentos, evidencias)
        recibo = publicar(self.root, 'alpha', 'R001', data)
        self.assertEqual(recibo['estado'], 'publicado_sem_indice')
        self.assertEqual(carregar(self.root, 'alpha', 'R001', 'r1')[0]['achados'][0]['id'], 'A001')

    def test_os_casos_da_viga_no_relatorio_do_backend(self):
        for nome, mudar in {'redacao_a100': lambda d: d['achados'][0]['versoes'][0].update(redacao='O anexo A100 traz o valor.'),
                            'justificativa_a100': lambda d: d['vinculos'][0].update(justificativa='Ver o anexo A100.'),
                            'contexto_e123': lambda d: d['evidencias'][0].update(contexto='Lote E123.')}.items():
            with self.subTest(nome):
                self.setUp()
                data = self.fx.dados()
                mudar(data)
                data = self.com_relatorios(data, self.backend('Relatório.', data), json.dumps(data['evidencias'], ensure_ascii=False, indent=2))
                self.assertEqual(publicar(self.root, 'alpha', 'R001', data)['estado'], 'publicado_sem_indice')

    def test_lista_antiga_com_id_a_mais_continua_recusada_e_a_certa_continua_aceita(self):
        with self.assertRaisesRegex(ValueError, 'IDs estruturados sem correspondência nos relatórios brutos: achados'):
            publicar(self.root, 'alpha', 'R001', self.com_relatorios(self.fx.dados(), 'A001@v1 A002@v1 · e o anexo A100.'))
        self.setUp()
        with self.assertRaisesRegex(ValueError, 'relatórios brutos: evidencias'):
            publicar(self.root, 'alpha', 'R001', self.com_relatorios(self.fx.dados(), None, 'E001 E002 E003 E100 · fontes.'))
        self.setUp()
        self.assertEqual(publicar(self.root, 'alpha', 'R001', self.fx.dados())['estado'], 'publicado_sem_indice')

    def test_id_inventado_ou_faltando_na_estrutura_do_backend_continua_recusado(self):
        data = self.fx.dados()
        inventado = self.backend('A001 A002.', {**data, 'achados': data['achados'] + [{'id': 'A100', 'versoes': []}]})
        with self.assertRaisesRegex(ValueError, 'relatórios brutos: achados'):
            publicar(self.root, 'alpha', 'R001', self.com_relatorios(data, inventado))
        self.setUp()
        data = self.fx.dados()
        faltando = self.backend('Só A001.', {**data, 'achados': data['achados'][:1], 'vinculos': data['vinculos']})
        with self.assertRaisesRegex(ValueError, 'relatórios brutos: achados'):
            publicar(self.root, 'alpha', 'R001', self.com_relatorios(data, faltando))


if __name__ == '__main__':
    unittest.main()
