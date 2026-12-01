"""P92: o ID citado em prosa ou em trecho de fonte não é ID do conjunto (registros_achados.ids_conferem).

Antes, ``validar`` exigia que os A000/E000 achados por regex em TODO o texto dos relatórios brutos fossem EXATAMENTE os IDs do conjunto:
«O anexo A100 traz o valor.» recusava a entrega inteira. Agora o que o relatório afirma como estrutura, NA FORMA QUE O BACKEND GRAVA
(fluxo_codex), é o que se compara com o conjunto:
- evidências brutas e adicionais: a lista JSON, do byte 0 ao fim, de objetos com ``id``;
- cruzamentos brutos: a prosa do modelo, uma linha em branco e o objeto ``{achados, vinculos}`` que fecha o arquivo;
- cruzamentos adicionais: a lista JSON de vínculos (objetos com ``achado_id``), do byte 0 ao fim.
Qualquer outro JSON que feche um texto ([], [1], {}, uma nota de rodapé) não é bloco: o texto é lido pela regra de 251a238, como a lista de IDs do
exemplo, a publicação por achados.py e as rodadas antigas. Nas chaves de ID conta TODA ocorrência de ID no valor (A100@v1, lista, texto com
caractere de controle). A regra é monótona (a propriedade abaixo compara com a de 251a238) e protege o que protegia. Sem rede nem API.
"""
import json
from pathlib import Path
import random
import re
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agente_fluxo_fixture import entrega  # noqa: E402
from comum import sha256  # noqa: E402
from fixture_achados import Ambiente  # noqa: E402
from registros_achados import MAXIMO_BLOCOS_JSON, _ids_do_bloco_final, carregar, ids_conferem, publicar  # noqa: E402
import test_fluxo_codex as fluxo  # noqa: E402


def regra_de_hoje(estruturados, textos, prefixo):
    """A regra de 251a238, linha a linha: as ocorrências por regex em todo o texto são exatamente o conjunto."""
    ids = set(re.findall(r'\b' + prefixo + r'[0-9]{3,}\b', '\n'.join(textos)))
    return set(estruturados) == ids


def bloco(prefixo, ids, indent=2, ascii_=True, extras=(), vinculos_extras=()):
    """O bloco como o backend o grava. A: o objeto ``{achados, vinculos}`` (o que fecha cruzamentos_brutos). E: a lista dos registros
    (evidências brutas e adicionais). ``extras`` entram entre os registros (``{'id': 'A100'}``); ``vinculos_extras``, entre os vínculos."""
    if prefixo == 'E':
        itens = [{'id': i, 'documento_id': 'D001', 'trecho': 'Lote E903.', 'contexto': 'Ver E904.'} for i in ids]
        return json.dumps(itens + list(extras), indent=indent, ensure_ascii=ascii_)
    achados = [{'id': i, 'subquestao': 'Valores?', 'versoes': [{'versao': 1, 'redacao': 'Texto com A901 e A9020 citados em prosa.', 'natureza': 'pendencia',
                                                                'limitacoes': 'Ver A904.'}]} for i in ids]
    vinculos = [{'achado_id': i, 'versao': 1, 'evidencia_id': 'E001', 'papel': 'suporte', 'justificativa': 'Lote A903.'} for i in ids]
    return json.dumps({'achados': achados + list(extras), 'vinculos': vinculos + list(vinculos_extras)}, indent=indent, ensure_ascii=ascii_)


def relatorio(prefixo, ids, prosa='', **opcoes):
    """O relatório inteiro: em A, a prosa, a linha em branco e o bloco; em E, só a lista (o backend não escreve prosa nas evidências)."""
    corpo = bloco(prefixo, ids, **opcoes)
    return corpo if prefixo == 'E' or not prosa else prosa + '\n\n' + corpo


def vinculos_adicionais(ids, extras=()):
    """cruzamentos_adicionais: só a lista de vínculos, do byte 0 ao fim."""
    return json.dumps([{'achado_id': i, 'versao': 2, 'evidencia_id': 'E004', 'papel': 'suporte', 'justificativa': 'Ver A905.'} for i in ids] + list(extras),
                      indent=2, ensure_ascii=False)


# O que vem depois de um bloco ou de uma lista antiga sem ser o bloco do backend: o que o Coruja usou e mais algumas formas hostis.
CAUDAS_HOSTIS = ['[1]', '[]', '{}', '[2024]', '[null]', '["fonte"]', '{"nota": "x"}', '[1, 2', '{"a": ', '[[]]', '{"achados": 1, "vinculos": []}',
                 '{"achados": [], "vinculos": [], "x": 1}', '[{"nome": "x"}]', '[{"id": "A009"}, 3]', '```json\n[1]\n```']


class UnidadeTest(unittest.TestCase):
    S = {'A001', 'A002'}

    def conferem(self, textos, estruturados=None, prefixo='A'):
        return ids_conferem(self.S if estruturados is None else estruturados, textos, prefixo)

    def test_os_casos_da_viga_a_prosa_e_o_trecho_nao_sao_ids(self):
        for prosa in ('O anexo A100 traz o valor.', 'Ver o anexo A100.', 'Lote A123.', 'A100\nA999 A12345', 'A001 A002 e o anexo A100@v1'):
            with self.subTest(prosa=prosa):
                textos = [relatorio('A', sorted(self.S), prosa + ' A001 A002')]
                self.assertTrue(self.conferem(textos))
                self.assertFalse(regra_de_hoje(self.S, textos, 'A'))
        evidencias = [relatorio('E', ['E001'])]  # o trecho da fonte (Lote E903) e o contexto (Ver E904) citam IDs que não são do conjunto
        self.assertTrue(ids_conferem({'E001'}, evidencias, 'E'))
        self.assertFalse(regra_de_hoje({'E001'}, evidencias, 'E'))

    def test_as_tres_formas_do_backend_sao_blocos(self):
        self.assertTrue(self.conferem(['Relatório A100.\n\n' + bloco('A', sorted(self.S))]))           # cruzamentos_brutos
        self.assertTrue(self.conferem([vinculos_adicionais(['A001', 'A002'])], ), 'cruzamentos_adicionais: a lista de vínculos')
        self.assertTrue(ids_conferem({'E001'}, [bloco('E', ['E001'])], 'E'))                         # evidencias_brutas e adicionais
        self.assertTrue(self.conferem(['Sem achados A100.\n\n' + bloco('A', [])], estruturados=set()))  # rodada sem achado
        self.assertTrue(ids_conferem(set(), ['[]'], 'E'))                                            # rodada sem evidência

    def test_controles_sem_id_novo_e_ids_curtos(self):
        fim = '\n\n' + bloco('A', sorted(self.S))
        self.assertTrue(self.conferem(['O anexo A10 traz o valor.' + fim]))
        self.assertTrue(self.conferem(['Sem nenhum.' + fim]))

    def test_id_inventado_na_estrutura_continua_recusado(self):
        for texto in (relatorio('A', ['A001', 'A002', 'A100'], 'A001 A002 A100'),
                      relatorio('A', ['A001', 'A002'], 'A001 A002', extras=[{'id': 'A100'}]),
                      relatorio('A', ['A001', 'A002'], 'A001 A002', vinculos_extras=[{'achado_id': 'A100'}]),
                      vinculos_adicionais(['A001', 'A002'], extras=[{'achado_id': 'A100'}])):
            with self.subTest(texto=texto[-80:]):
                self.assertFalse(self.conferem([texto]))
        self.assertFalse(ids_conferem({'E001'}, [bloco('E', ['E001'], extras=[{'id': 'E100'}])], 'E'))

    def test_evidencia_id_inventada_na_chave_de_id_continua_recusada(self):
        """R2 da Coruja (n1): ``evidencia_id`` é chave de ID das evidências (uma evidência que cita outra)."""
        self.assertFalse(ids_conferem({'E001'}, [bloco('E', ['E001'], extras=[{'id': 'E001', 'evidencia_id': 'E100'}])], 'E'))
        self.assertTrue(ids_conferem({'E001'}, [bloco('E', ['E001'], extras=[{'id': 'E001', 'evidencia_id': 'E001'}])], 'E'))

    def test_id_inventado_no_primeiro_de_varios_relatorios_continua_recusado(self):
        """R2 da Coruja (n11): cada relatório conta, não só o último."""
        invalido = relatorio('A', ['A001'], 'A001', extras=[{'id': 'A100'}])
        valido = relatorio('A', ['A002'], 'A002')
        self.assertFalse(self.conferem([invalido, valido]))
        self.assertFalse(self.conferem([valido, invalido]))
        self.assertTrue(self.conferem([relatorio('A', ['A001'], 'A001'), valido]))
        self.assertFalse(ids_conferem({'E001', 'E002'}, [bloco('E', ['E001'], extras=[{'id': 'E100'}]), bloco('E', ['E002'])], 'E'))
        self.assertFalse(self.conferem(['A001 A002 A100 · lista antiga.', relatorio('A', ['A001', 'A002'], 'A001 A002')]))

    def test_id_do_conjunto_que_nenhum_relatorio_cita_continua_recusado(self):
        self.assertFalse(self.conferem([relatorio('A', ['A001'], 'A001')]))
        self.assertFalse(self.conferem(['Sem ids.\n\n' + bloco('A', [])]))
        self.assertFalse(self.conferem([]))
        self.assertTrue(self.conferem([], estruturados=set()))

    def test_relatorio_sem_json_e_lido_como_sempre(self):
        for textos, esperado in ((['A001 A002 · redações sintéticas.'], True), (['A001@v1 A002@v1 · redações.'], True),
                                 (['A001 A002 A100 · redações.'], False), (['O anexo A100.\nA001 A002'], False), (['A001'], False)):
            with self.subTest(textos=textos):
                self.assertEqual(self.conferem(textos), esperado)
                self.assertEqual(regra_de_hoje(self.S, textos, 'A'), esperado)

    def test_varios_relatorios_do_mesmo_tipo_somam_as_ocorrencias(self):
        self.assertTrue(self.conferem([relatorio('A', ['A001'], 'A001'), 'A002 · lista antiga.']))
        self.assertFalse(self.conferem([relatorio('A', ['A001'], 'A001'), 'A002 A100 · lista antiga.']))

    # --- B1 da Coruja: só é bloco o que tem a forma do backend ---------------------------------------------------------------
    def test_qualquer_outro_json_no_fim_nao_e_bloco_e_o_texto_volta_a_regra_de_hoje(self):
        for cauda in CAUDAS_HOSTIS:
            for sep in ('\n', '\n\n'):
                casos = [(['A001@v1 A002@v1 A100@v1 · achados.' + sep + cauda], 'A'),            # lista antiga com ID a mais
                         ([relatorio('A', ['A001', 'A002'], 'A001 A002', extras=[{'id': 'A100'}]) + sep + cauda], 'A'),  # bloco certo com ID a mais, depois a cauda
                         (['O anexo A100.' + sep + 'A001 A002' + sep + cauda], 'A'),
                         ([bloco('E', ['E001'], extras=[{'id': 'E100'}]) + sep + cauda], 'E'),
                         (['E001 E100 · evidências.' + sep + cauda], 'E')]
                for textos, prefixo in casos:
                    estruturados = self.S if prefixo == 'A' else {'E001'}
                    with self.subTest(cauda=cauda, textos=textos[0][-60:]):
                        self.assertFalse(regra_de_hoje(estruturados, textos, prefixo))  # recusado em 251a238
                        self.assertFalse(ids_conferem(estruturados, textos, prefixo))   # e continua

    def test_o_mesmo_texto_com_a_cauda_hostil_e_aceito_exatamente_quando_251a238_aceita(self):
        for cauda in CAUDAS_HOSTIS:
            textos = ['A001 A002 · achados.\n' + cauda]
            with self.subTest(cauda=cauda):
                self.assertEqual(self.conferem(textos), regra_de_hoje(self.S, textos, 'A'))

    def test_forma_que_o_backend_nunca_grava_nao_e_bloco(self):
        """``{registros, vinculos}``, objeto com mais chaves, lista de objetos sem ``achado_id``, lista com prosa antes em evidências."""
        invalidos = [('A', 'A001 A002 A100\n\n' + json.dumps({'registros': [{'id': 'A001'}, {'id': 'A002'}], 'vinculos': []})),
                     ('A', 'A001 A002 A100\n\n' + json.dumps({'achados': [{'id': 'A001'}, {'id': 'A002'}], 'vinculos': [], 'extra': []})),
                     ('A', 'A001 A002 A100\n\n' + json.dumps({'achados': {'id': 'A001'}, 'vinculos': []})),
                     ('A', json.dumps([{'id': 'A001'}, {'id': 'A002'}, {'nome': 'A100'}])),
                     ('A', 'prosa A100\n' + json.dumps([{'achado_id': 'A001'}, {'achado_id': 'A002'}])),
                     ('E', 'Lote E100\n' + bloco('E', ['E001'])),
                     ('E', json.dumps([{'documento': 'E100'}]) + ' E001')]
        for prefixo, texto in invalidos:
            estruturados = self.S if prefixo == 'A' else {'E001'}
            with self.subTest(texto=texto[:60]):
                self.assertEqual(ids_conferem(estruturados, [texto], prefixo), regra_de_hoje(estruturados, [texto], prefixo))

    # --- B2 da Coruja: nas chaves de ID conta toda ocorrência de ID no valor --------------------------------------------------
    def test_valor_de_chave_de_id_que_so_contem_o_id_conta_como_o_id(self):
        valores = ['A100\u0000', 'A100@v1', ['A100'], 'A100 ', {'v': 'A100'}, 'x A100', 'A100,A001', ['A001', 'A100'], [['A100']], {'a': ['A100']}]
        for chave in ('id', 'achado_id'):
            for valor in valores:
                with self.subTest(chave=chave, valor=valor):
                    achados = [{'id': 'A001'}, {'id': 'A002'}]
                    vinculos = [{'achado_id': 'A001'}]
                    if chave == 'id':
                        achados.append({'id': valor})
                    else:
                        vinculos.append({'achado_id': valor})
                    texto = 'A001 A002 A100\n\n' + json.dumps({'achados': achados, 'vinculos': vinculos}, indent=2)
                    self.assertFalse(regra_de_hoje(self.S, [texto], 'A'))
                    self.assertFalse(self.conferem([texto]))
        for valor in ('E100\u0000', 'E100@v1', ['E100'], 'E100 ', {'v': 'E100'}):
            with self.subTest(prefixo='E', valor=valor):
                self.assertFalse(ids_conferem({'E001'}, [json.dumps([{'id': 'E001'}, {'id': 'E001', 'evidencia_id': valor}], indent=2)], 'E'))

    def test_valor_de_chave_de_id_que_nao_e_exatamente_um_id_faz_o_json_nao_ser_o_bloco(self):
        """P96 (a): o backend grava o ID e nada mais. Valor que tem o padrão de ID mas não é só ele («A100x», «xA100», «A100_») ou que é lista ou
        objeto: o JSON não é o bloco, e o texto é lido pela regra de 251a238 (o A100 solto na prosa de «Ver A100.» recusa, como lá)."""
        for valor in ('A100x', 'xA100', 'A100_', 'A100 ', 'A100@v1', ['A100'], {'v': 'A100'}):
            with self.subTest(valor=valor):
                texto = 'Ver A100.\n\n' + json.dumps({'achados': [{'id': 'A001'}, {'id': 'A002'}, {'id': valor}], 'vinculos': []}, indent=2)
                self.assertFalse(regra_de_hoje(self.S, [texto], 'A'))
                self.assertFalse(self.conferem([texto]))
        # sem o A100 solto no texto, as duas regras concordam: o JSON que não é bloco é lido como em 251a238, nem mais nem menos
        for valor, esperado in (('A100x', True), ('xA100', True), ('A100_', True), (['A100'], False)):
            with self.subTest(valor=valor, sem_a100_solto=True):
                texto = 'A001 A002.\n\n' + json.dumps({'achados': [{'id': 'A001'}, {'id': 'A002'}, {'id': valor}], 'vinculos': []}, indent=2)
                self.assertEqual(regra_de_hoje(self.S, [texto], 'A'), esperado)
                self.assertEqual(self.conferem([texto]), esperado)

    def test_valor_que_nao_contem_o_padrao_de_id_continua_sendo_bloco(self):
        """«A10» (curto) e «A_100» não têm o padrão: o JSON continua sendo o bloco, e a prosa com A100 solto não derruba a entrega."""
        for valor in ('A10', 'A_100', 'a100'):
            with self.subTest(valor=valor):
                texto = 'Ver A100.\n\n' + json.dumps({'achados': [{'id': 'A001'}, {'id': 'A002'}, {'id': valor}], 'vinculos': []}, indent=2)
                self.assertFalse(regra_de_hoje(self.S, [texto], 'A'))
                self.assertTrue(self.conferem([texto]))

    def test_bloco_que_afirma_id_ausente_do_texto_cru_volta_a_regra_de_251a238(self):
        """P96 (b): o bloco diz A009 (escrito «\\u0041009», que o texto cru não tem). Ele é lido, mas o que afirma tem de estar no texto: se não está,
        vale a regra de 251a238 sobre o texto, e o A100 solto na prosa recusa (antes, a interseção com as ocorrências o escondia)."""
        escrito = '"achados": [{"id": "A001"}, {"id": "A002"}, {"id": "\\u0041009"}], "vinculos": []'
        for prosa, esperado in (('A001 A002 A100.', False), ('A001 A002.', True)):
            with self.subTest(prosa=prosa):
                textos = [prosa + '\n\n{' + escrito + '}']
                self.assertEqual(self.conferem(textos), esperado)
                self.assertEqual(regra_de_hoje(self.S, textos, 'A'), esperado)
        # e o bloco cujo ID está no texto cru continua valendo como estrutura (A100 em prosa não derruba; o inventado na estrutura recusa)
        self.assertFalse(self.conferem(['A001 A002 A009.\n\n{' + escrito + '}']))
        self.assertTrue(self.conferem(['A001 A002 A100.\n\n' + bloco('A', sorted(self.S))]))

    def test_valor_que_nao_tem_id_ou_chave_que_nao_e_de_id_continua_sem_contar(self):
        texto = 'A001 A002 A100\n\n' + json.dumps({'achados': [{'id': 'A001', 'outro': {'id': 'A002', 'documento_id': 'A100', 'rotulo': 'A100', 'lista': ['A100']}},
                                                                {'id': 'A002'}], 'vinculos': [{'achado_id': 'A001', 'evidencia_id': 'A100'}]})
        self.assertTrue(self.conferem([texto]))
        self.assertTrue(self.conferem(['A001 A002 A100\n\n' + json.dumps({'achados': [{'id': 100}, {'id': 'A001'}, {'id': 'A002'}], 'vinculos': [{'achado_id': None}]})]))
        self.assertTrue(self.conferem(['A001 A002 A100\n\n' + json.dumps({'achados': [{'id': 'A001'}, {'id': 'A002'}, {'id': 'a100'}, {'id': 'A10'}, {'id': 'A1'}], 'vinculos': []})]))
        # uma lista no lugar do ID não é o que o backend grava: o JSON não é o bloco, e o A100 solto no texto recusa, como em 251a238
        textos = ['A001 A002 A100\n\n' + json.dumps({'achados': [{'id': 'A001'}, {'id': 'A002'}, {'id': ['a100', 'A10', 'A1']}], 'vinculos': []})]
        self.assertEqual(self.conferem(textos), regra_de_hoje(self.S, textos, 'A'))
        self.assertFalse(self.conferem(textos))

    # --- a prosa com linhas que abrem { ou [ -----------------------------------------------------------------------------------
    def test_bloco_que_o_modelo_escreve_na_prosa_nao_e_a_estrutura_quando_o_do_backend_vem_depois(self):
        prosa = 'Relatório.\n{"id": "A100", "redacao": "x"}\nMais prosa A001 A002.\n[{"achado_id": "A100"}]\n'
        self.assertTrue(self.conferem([prosa + '\n' + bloco('A', sorted(self.S))]))

    def test_bloco_com_a_forma_do_backend_no_meio_da_prosa_nao_vale_se_nao_fecha_o_texto(self):
        """Mesmo escrito na forma exata {achados, vinculos}, o bloco que o modelo põe no meio do relatório não fecha o arquivo: o do backend, que fecha, é o que vale."""
        do_modelo = json.dumps({'achados': [{'id': 'A100'}], 'vinculos': [{'achado_id': 'A100'}]}, indent=2)
        self.assertTrue(self.conferem(['Relatório.\n' + do_modelo + '\nMais prosa A001 A002.\n\n' + bloco('A', sorted(self.S))]))
        textos = ['Relatório.\n' + do_modelo + '\nMais prosa A001 A002.\n\n' + bloco('A', sorted(self.S), extras=[{'id': 'A100'}])]
        self.assertFalse(self.conferem(textos))  # e o do backend com ID a mais continua recusado

    def test_bloco_valido_que_fecha_o_texto_sem_ser_o_do_backend_nao_e_bloco(self):
        """Antes (d4582bd) um bloco válido no fim era a estrutura; agora só a forma do backend é, e o resto volta a regra de hoje."""
        for fim in ('{"id": "A100"}', '{"id": "A100"}\n\n  ', '[{"achado_id": "A100"}]'):
            with self.subTest(fim=fim):
                self.assertFalse(self.conferem(['A001 A002\n' + fim]))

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
        # P96: o valor estranho que a candidata quebrada já entregou (lista no lugar do ID) também não veta o bloco que vem depois
        estranho = '[{"id": ["A100"]}, {"id": "xA100"},\nProsa A001 A002 A100.\n\n'
        self.assertTrue(self.conferem([estranho + bloco('A', sorted(self.S))]))
        self.assertFalse(self.conferem([estranho + bloco('A', sorted(self.S), extras=[{'id': 'A100'}])]))

    def test_chave_repetida_conta_todos_os_valores(self):
        for texto in ('A001 A002 A100\n\n{"achados": [{"id": "A100", "id": "A001"}, {"id": "A002"}], "vinculos": []}',
                      'A001 A002 A100\n\n{"achados": [{"id": "A001", "id": "A100"}, {"id": "A002"}], "vinculos": []}'):
            with self.subTest(texto=texto[-70:]):
                self.assertFalse(self.conferem([texto]))
        # a chave que não é de ID não conta, mas o objeto com chave a mais não é a forma do backend: lê-se como em 251a238 (A100 ocorre, recusa)
        texto = 'A001 A002 A100\n\n{"achados": [{"id": "A001"}, {"id": "A002"}], "vinculos": [], "nota": "A100"}'
        self.assertEqual(self.conferem([texto]), regra_de_hoje(self.S, [texto], 'A'))

    def test_chave_escapada_conta_como_a_chave(self):
        texto = 'A001 A002 A100\n\n{"achados": [{"\\u0069d": "A100"}, {"id": "A001"}, {"id": "A002"}], "vinculos": []}'
        self.assertFalse(self.conferem([texto]))

    def test_unicode_escapado_no_json_so_conta_se_tambem_ocorrer_no_texto(self):
        textos = ['A001 A002\n\n{"achados": [{"id": "\\u0041100"}, {"id": "A001"}, {"id": "A002"}], "vinculos": []}']
        self.assertEqual(self.conferem(textos), regra_de_hoje(self.S, textos, 'A'))

    def test_bloco_gigante_e_valido_e_lido_uma_vez(self):
        ids = {f'A{n:05}' for n in range(1, 4001)}
        texto = ' '.join(sorted(ids)) + '\n\n' + bloco('A', sorted(ids))
        self.assertGreater(len(texto), 600_000)
        inicio = time.perf_counter()
        self.assertTrue(ids_conferem(ids, [texto], 'A'))
        self.assertLess(time.perf_counter() - inicio, 5)
        ids_e = {f'E{n:05}' for n in range(1, 4001)}
        inicio = time.perf_counter()
        self.assertTrue(ids_conferem(ids_e, [bloco('E', sorted(ids_e))], 'E'))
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
            # candidatas que NÃO falham cedo: cada uma lê o texto inteiro e só quebra no fim (o pior caso do teto de 50)
            'sessenta_candidatas_que_leem_tudo_e_falham_no_fim': ('[\n' + '1,\n' * 4000) * 60 + 'x',
            'sessenta_listas_longas_abertas_e_nao_fechadas': ('[\n' + '{"id": "A100", "v": [1, 2, 3]},\n' * 1500) * 60,
            'sessenta_objetos_longos_com_o_fim_quebrado': ('{"achados": [\n' + '{"id": "A100"},\n' * 3000) * 60 + '}',
            'inteiro_de_200_mil_digitos_dentro_de_lista': '[\n' + '1' * 199_000 + ',\n',
        }
        mais_lento = 0
        for nome, texto in casos.items():
            for sufixo in ('', '\n\nA001 A002'):
                with self.subTest(caso=nome, sufixo=bool(sufixo)):
                    inicio = time.perf_counter()
                    try:
                        resultado = ids_conferem(self.S, [texto + sufixo], 'A')
                    except ValueError as erro:  # o limite de dígitos do inteiro do Python não é nosso: nunca ele a escapar
                        self.fail(f'{nome}: exceção {erro!r}')
                    gasto = time.perf_counter() - inicio
                    mais_lento = max(mais_lento, gasto)
                    self.assertLess(gasto, 5, f'{nome}: {gasto:.2f}s')
                    self.assertIsInstance(resultado, bool)
        print(f'\n[P92] 200 mil caracteres de chaves: o mais lento levou {mais_lento:.3f}s', file=sys.stderr)

    def test_chave_id_aninhada_fundo_com_varias_candidatas_nao_trava_nem_lanca(self):
        """P96 (c): sem json.dumps a cada nível, a chave ``id`` aninhada (cada valor é o objeto de dentro) custa um passo por nível, em 1, 5, 25 e 50 candidatas
        (as linhas que abrem ``{"id":``), com o bloco do backend no fim ou não. Teto folgado (15 s por caso); o medido está abaixo de 1 s."""
        fim_certo = '\n\n' + json.dumps({'achados': [{'id': 'A001'}], 'vinculos': []})

        def aninhado(profundidade, linhas, carga):
            passo = max(1, profundidade // linhas)
            abertura = ''.join(('\n' if k % passo == 0 and k // passo < linhas else '') + '{"id":' for k in range(profundidade))
            miolo = ','.join([carga] * ((200_000 - 7 * profundidade) // (len(carga) + 1)))
            return 'x' + abertura + '[' + miolo + ']' + '}' * profundidade + '\nfim'

        mais_lento = 0
        for profundidade, linhas, carga in ((100, 1, '1'), (900, 1, '1'), (900, 1, '""'), (900, 5, '1'), (900, 25, '1'), (900, 50, '1'), (2500, 1, '1'),
                                            (2500, 50, '1'), (300, 25, '"A100"')):
            for sufixo in ('', fim_certo):
                texto = aninhado(profundidade, linhas, carga) + sufixo
                with self.subTest(profundidade=profundidade, candidatas=linhas, carga=carga, com_bloco_no_fim=bool(sufixo)):
                    inicio = time.perf_counter()
                    resultado = ids_conferem({'A001'}, [texto], 'A')
                    gasto = time.perf_counter() - inicio
                    mais_lento = max(mais_lento, gasto)
                    self.assertLess(gasto, 15, f'{gasto:.2f}s')
                    self.assertIsInstance(resultado, bool)
        # o mesmo para evidências (chave id de E)
        texto = '[\n' + '{"id":' * 900 + '[' + ','.join(['1'] * 90_000) + ']' + '}' * 900 + ']'
        inicio = time.perf_counter()
        self.assertIsInstance(ids_conferem({'E001'}, [texto], 'E'), bool)
        mais_lento = max(mais_lento, time.perf_counter() - inicio)
        self.assertLess(mais_lento, 15)
        print(f'\n[P96] chave id aninhada, até 50 candidatas: o mais lento levou {mais_lento:.3f}s', file=sys.stderr)

    def test_so_as_ultimas_candidatas_sao_tentadas(self):
        """O bloco do backend é o último a abrir uma linha: com centenas de linhas que abrem { ou [ antes dele, ele ainda é achado."""
        prosa = ''.join(f'[fonte:{n:08x}] citação\n' for n in range(MAXIMO_BLOCOS_JSON * 4))
        self.assertTrue(self.conferem([prosa + 'A100 A001 A002\n\n' + bloco('A', sorted(self.S))]))


class PropriedadeTest(unittest.TestCase):
    """Quem validava continua validando: a regra de 251a238 contra a nova, sobre textos e JSON gerados com semente fixa, com as formas hostis no fim."""

    POOL = ['001', '002', '003', '010', '100', '123', '555', '1000', '123456']

    def gerar(self, aleatorio, prefixo):
        todos = [prefixo + n for n in self.POOL]
        estruturados = set(aleatorio.sample(todos, aleatorio.randint(0, 4)))
        consistente = aleatorio.random() < 0.6
        pool = sorted(estruturados) or todos if consistente else todos

        def prosa():
            return ' '.join(aleatorio.choice(['o', 'anexo', 'traz', 'valor', aleatorio.choice(pool), 'linha', f'{prefixo}12', f'{prefixo}x1', f'x{prefixo}100',
                                              f'{aleatorio.choice(pool)}@v1']) for _ in range(aleatorio.randint(0, 8)))

        def forma_real():
            ids = sorted(aleatorio.sample(pool, aleatorio.randint(0, min(3, len(pool)))))
            extras = [{'id': aleatorio.choice(pool)}] if aleatorio.random() < 0.2 else []
            vinculos_extras = [{'achado_id': aleatorio.choice(pool)}] if prefixo == 'A' and aleatorio.random() < 0.1 else []
            texto = bloco(prefixo, ids, indent=aleatorio.choice([None, 2, 4]), ascii_=aleatorio.random() < 0.8, extras=extras, vinculos_extras=vinculos_extras)
            return texto if prefixo == 'E' or aleatorio.random() < 0.3 else vinculos_adicionais(ids) if aleatorio.random() < 0.3 else texto

        def malformado():
            texto = forma_real()
            return texto[:aleatorio.randint(1, max(1, len(texto)))] + aleatorio.choice(['', '}', ']', ',', ' lixo'])

        def valor_de_id_estranho():
            valor = aleatorio.choice([f'{aleatorio.choice(pool)}\u0000',f'{aleatorio.choice(pool)}@v1', [aleatorio.choice(pool)], f'{aleatorio.choice(pool)} ', {'v': aleatorio.choice(pool)}])
            return json.dumps({'achados': [{'id': valor}], 'vinculos': []}) if prefixo == 'A' else json.dumps([{'id': valor}])

        textos = []
        for _ in range(aleatorio.randint(1, 3)):
            partes = []
            for _ in range(aleatorio.randint(0, 4)):
                partes.append(aleatorio.choice([prosa, prosa, lambda: ' '.join(aleatorio.sample(pool, aleatorio.randint(0, min(3, len(pool))))) + ' · lista.',
                                                lambda: f'[{aleatorio.choice(pool)}@v1] citação', lambda: '{"id": "%s"}' % aleatorio.choice(pool), malformado,
                                                forma_real, valor_de_id_estranho])())
            if aleatorio.random() < 0.6:
                partes.append(forma_real())
            if aleatorio.random() < 0.4:
                partes.append(aleatorio.choice(CAUDAS_HOSTIS))  # a forma hostil no fim do texto
            textos.append(aleatorio.choice(['\n', '\n\n']).join(partes))
        if aleatorio.random() < 0.3:  # o relatório é só o bloco, do byte 0 ao fim (a forma de evidências e de cruzamentos adicionais)
            textos[aleatorio.randrange(len(textos))] = forma_real()
        if consistente and estruturados:
            # as ocorrências cobrem o conjunto, para a regra de hoje aceitar com frequência
            textos[aleatorio.randrange(len(textos))] += '\n' + ' '.join(sorted(estruturados)) + ' · cobertura.'
        return estruturados, textos

    def test_nenhum_caso_em_que_a_regra_de_hoje_aceita_e_a_nova_recusa(self):
        aleatorio = random.Random(20261201)
        aceitos_antes = aceitos_agora = so_agora = total = 0
        contraexemplos = []
        for prefixo in ('A', 'E'):
            for _ in range(5000):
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
        self.assertGreater(aceitos_antes, 800, (aceitos_antes, total))
        self.assertGreater(so_agora, 200, (so_agora, total))
        self.assertGreaterEqual(aceitos_agora, aceitos_antes)
        print(f'\n[P92] {total} casos: a regra de hoje aceita {aceitos_antes}, a nova {aceitos_agora} (só a nova: {so_agora}); nenhum que a de hoje aceita a nova recusa',
              file=sys.stderr)

    def test_tudo_que_251a238_recusa_por_id_na_estrutura_ou_em_lista_continua_recusado(self):
        """O caso inverso: ID inventado na estrutura (na forma real, em achados, vínculos ou evidências), em lista antiga, ou ID do conjunto ausente,
        com ou sem forma hostil no fim: 251a238 recusa (a premissa é checada em cada caso) e a regra nova também."""
        aleatorio = random.Random(92_001)
        casos = 0
        for prefixo in ('A', 'E'):
            for _ in range(1500):
                ids = sorted(aleatorio.sample([prefixo + n for n in self.POOL], aleatorio.randint(1, 4)))
                inventado = prefixo + aleatorio.choice(['801', '802', '2000'])
                cauda = aleatorio.choice(['', '\n' + aleatorio.choice(CAUDAS_HOSTIS), '\n\n' + aleatorio.choice(CAUDAS_HOSTIS)])
                prosa = ' '.join(ids) + ' ' + aleatorio.choice(['', f'O anexo {prefixo}100.'])
                variantes = [
                    ('inventado nos registros', relatorio(prefixo, ids, prosa, extras=[{'id': inventado}]) + cauda),
                    ('inventado numa lista antiga', ' '.join(ids + [inventado]) + ' · lista.' + cauda),
                    ('inventado como ID de ocorrência solta', ' '.join(ids) + f' {inventado}' + cauda),
                    ('ausente (o conjunto o tem, o relatório não)', relatorio(prefixo, ids[1:], ' '.join(ids[1:])) + cauda)]
                if prefixo == 'A':
                    variantes.append(('inventado nos vínculos', relatorio('A', ids, prosa, vinculos_extras=[{'achado_id': inventado}]) + cauda))
                    variantes.append(('inventado em cruzamentos adicionais', vinculos_adicionais(ids, extras=[{'achado_id': inventado}]) + cauda))
                else:
                    variantes.append(('inventado em evidencia_id', bloco('E', ids, extras=[{'id': ids[0], 'evidencia_id': inventado}]) + cauda))
                for nome, texto in variantes:
                    self.assertFalse(regra_de_hoje(set(ids), [texto], prefixo), (nome, texto[:200]))
                    self.assertFalse(ids_conferem(set(ids), [texto], prefixo), (nome, texto[:200]))
                    casos += 1
        self.assertEqual(casos, 1500 * 6 + 1500 * 5)  # A: 6 variantes, E: 5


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
        """Como o fluxo_codex escreve cruzamentos_brutos: a prosa do modelo, uma linha em branco, o JSON de achados e vínculos que fecha o arquivo."""
        return prosa + '\n\n' + json.dumps({'achados': data['achados'], 'vinculos': data['vinculos']}, ensure_ascii=False, indent=2)

    @staticmethod
    def evidencias_do_backend(data, **mudar):
        """evidencias_brutas: só a lista, do byte 0 ao fim."""
        return json.dumps([dict(e, **mudar) for e in data['evidencias']], ensure_ascii=False, indent=2)

    def recusada(self, data, campo):
        with self.assertRaisesRegex(ValueError, 'IDs estruturados sem correspondência nos relatórios brutos: ' + campo):
            publicar(self.root, 'alpha', 'R001', data)

    def test_prosa_e_trecho_com_id_nao_recusam_a_entrega_e_a_revisao_carrega(self):
        data = self.fx.dados()
        cruzamentos = self.backend('O anexo A100 traz o valor. A001 e A002 são os achados; ver também A999.', data)
        data = self.com_relatorios(data, cruzamentos, self.evidencias_do_backend(data, contexto='Lote E123 e E999.'))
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
                data = self.com_relatorios(data, self.backend('Relatório.', data), self.evidencias_do_backend(data))
                self.assertEqual(publicar(self.root, 'alpha', 'R001', data)['estado'], 'publicado_sem_indice')

    def test_lista_antiga_com_id_a_mais_continua_recusada_e_a_certa_continua_aceita(self):
        self.recusada(self.com_relatorios(self.fx.dados(), 'A001@v1 A002@v1 · e o anexo A100.'), 'achados')
        self.setUp()
        self.recusada(self.com_relatorios(self.fx.dados(), None, 'E001 E002 E003 E100 · fontes.'), 'evidencias')
        self.setUp()
        self.assertEqual(publicar(self.root, 'alpha', 'R001', self.fx.dados())['estado'], 'publicado_sem_indice')

    def test_id_inventado_ou_faltando_na_estrutura_do_backend_continua_recusado(self):
        data = self.fx.dados()
        inventado = self.backend('A001 A002.', {**data, 'achados': data['achados'] + [{'id': 'A100', 'versoes': []}]})
        self.recusada(self.com_relatorios(data, inventado), 'achados')
        self.setUp()
        data = self.fx.dados()
        faltando = self.backend('Só A001.', {**data, 'achados': data['achados'][:1], 'vinculos': data['vinculos']})
        self.recusada(self.com_relatorios(data, faltando), 'achados')

    def test_b1_da_coruja_pela_publicar_nenhum_json_no_fim_vira_o_bloco(self):
        """Lista antiga com A100@v1 / E100 mais uma nota no fim, e o bloco de verdade com A100 dentro mais [] depois: tudo recusado, como em 251a238."""
        for cauda in ('[1]', '[]', '{"nota": "x"}'):
            with self.subTest(cauda=cauda, tipo='lista antiga de achados'):
                self.setUp()
                self.recusada(self.com_relatorios(self.fx.dados(), 'A001@v1 A002@v1 A100@v1 · achados.\n' + cauda), 'achados')
            with self.subTest(cauda=cauda, tipo='lista antiga de evidencias'):
                self.setUp()
                self.recusada(self.com_relatorios(self.fx.dados(), None, 'E001 E002 E003 E100 · fontes.\n' + cauda), 'evidencias')
            with self.subTest(cauda=cauda, tipo='bloco certo com ID a mais e a nota depois'):
                self.setUp()
                data = self.fx.dados()
                com_100 = self.backend('A001 A002.', {**data, 'achados': data['achados'] + [{'id': 'A100', 'versoes': []}]})
                self.recusada(self.com_relatorios(data, com_100 + '\n' + cauda), 'achados')

    def test_b2_da_coruja_pela_publicar_o_valor_da_chave_de_id_conta_inteiro(self):
        for valor in ('A100\u0000', 'A100@v1', ['A100']):
            with self.subTest(valor=valor):
                self.setUp()
                data = self.fx.dados()
                com_100 = self.backend('A001 A002.', {**data, 'achados': data['achados'] + [{'id': valor, 'versoes': []}]})
                self.recusada(self.com_relatorios(data, com_100), 'achados')

    def test_evidencias_adicionais_e_cruzamentos_adicionais_do_backend_tem_a_forma_de_lista_e_valem(self):
        """A forma que o backend grava na revisão com evidência nova (por leitura de fluxo_codex.review): só a lista."""
        data = self.fx.dados()
        data = self.com_relatorios(data, self.backend('Relatório A100.', data), self.evidencias_do_backend(data, contexto='Lote E123.'))
        self.assertEqual(publicar(self.root, 'alpha', 'R001', data)['estado'], 'publicado_sem_indice')
        self.assertTrue(ids_conferem({'A001'}, [vinculos_adicionais(['A001'])], 'A'))
        self.assertFalse(ids_conferem({'A001'}, [vinculos_adicionais(['A001'], extras=[{'achado_id': 'A100'}])], 'A'))


class FormaDoBackendTest(fluxo.FluxoAutomaticoTest):
    """A forma lida nos bytes que o fluxo_codex GRAVA, nas etapas de busca, de revisão (com evidência nova e correção) e de síntese: cada relatório bruto
    de evidências e de cruzamentos é um bloco (``_ids_do_bloco_final``), na forma que ``ids_conferem`` aceita, e nada mais precisa da regra antiga."""

    def test_os_quatro_relatorios_brutos_do_backend_tem_a_forma_de_bloco(self):
        self.through('geracao_inicial'); self.wait_stage('revisao')
        raw = json.loads(entrega('revisao', self.tool, self.refs))
        extra = json.loads(entrega('geracao_inicial', self.tool, self.refs))['achados'][0]['evidencias'][0]
        extra.update(trecho=self.refs['hit']['trecho'].splitlines()[1], papel='contexto', justificativa='Ver o anexo A100 e o lote E123.')
        raw['revisoes'][0].update(suporte='parcial', acao='corrigir', evidencias_adicionais=[extra], correcao={
            'redacao': 'A fonte declara, no teste sintético, o valor 123 (anexo A100).', 'natureza': 'alegacao_atribuida',
            'limitacoes': 'Declaração sintética.', 'suporte': 'sustentado', 'motivo': 'A nova redação mantém a atribuição.'})
        self.step('revisao', raw)
        self.step('sintese', {'texto': '[A001@v2] A fonte declara o valor 123. [fonte:' + self.refs['hit']['referencia'] + ']',
                              'destinos': [{'achado_id': 'A001', 'destino': 'incluido', 'motivo': 'Versão corrigida revisada.'}]})
        self.terminal()
        final, _ = carregar(self.root, 'alpha', 'R001', 'r3_sintese')
        run = self.ctx['run']
        vistos = {}
        for artefato in final['artefatos']:
            if artefato['tipo'] not in ('evidencias', 'cruzamentos'):
                continue
            conteudo = (run / artefato['arquivo']).read_bytes()
            self.assertFalse(conteudo.startswith(b'\xef\xbb\xbf'))  # sem BOM
            texto = conteudo.decode('utf-8')
            nome = artefato['arquivo']
            prefixo = 'E' if artefato['tipo'] == 'evidencias' else 'A'
            bloco_lido = _ids_do_bloco_final(texto, prefixo)
            self.assertIsNotNone(bloco_lido, f'{nome}: o relatório que o backend grava tem de ser lido como bloco')
            for chave, marca in (('evidencias_brutas', 'E'), ('evidencias_adicionais', 'E'), ('cruzamentos_brutos', 'A'), ('cruzamentos_adicionais', 'A')):
                if chave in nome:
                    vistos[chave] = texto
                    if chave.startswith('evidencias'):
                        self.assertEqual(texto[0], '[')  # só a lista, do byte 0 ao fim
                        self.assertIsInstance(json.loads(texto), list)
                    elif chave == 'cruzamentos_brutos':
                        self.assertIn('\n\n{', texto)  # a prosa, a linha em branco e o objeto que fecha o arquivo
                        self.assertEqual(texto[-1], '}')
                        self.assertEqual(set(json.loads(texto[texto.rindex('\n\n{') + 2:])), {'achados', 'vinculos'})
                    else:
                        self.assertEqual(texto[0], '[')  # só a lista de vínculos, sem prosa do modelo
                        self.assertTrue(all('achado_id' in v for v in json.loads(texto)))
        self.assertEqual(sorted(vistos), ['cruzamentos_adicionais', 'cruzamentos_brutos', 'evidencias_adicionais', 'evidencias_brutas'])
        # ``ids_conferem`` sobre o que o backend gravou, com o conjunto de cada revisão publicada: as três revisões carregam
        for revisao in ('r1_busca', 'r2_revisao', 'r3_sintese'):
            self.assertTrue(carregar(self.root, 'alpha', 'R001', revisao)[0])


for _nome in list(vars(fluxo.FluxoAutomaticoTest)):  # só o teste desta classe roda: os do fluxo já rodam no seu módulo
    if _nome.startswith('test_'):
        setattr(FormaDoBackendTest, _nome, None)


if __name__ == '__main__':
    unittest.main()
