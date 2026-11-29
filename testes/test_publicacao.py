"""Dossiê de verificação, D1(b): a matéria como foi publicada (R-DOS-2) e a rota.

O texto final, a URL, o veículo, os autores e a data e hora da publicação ficam guardados com o hash do texto, e cada afirmação da versão do
texto da Mesa é ligada ao trecho publicado (idêntica, alterada ou fora da publicação). A correção publicada depois é um registro novo.
Sem modelo e sem rede.
"""
import difflib
import hashlib
from pathlib import Path
import random
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
import conferencia_redacao as redacao
import publicacao
import rotas_dossie
from test_conferencia_redacao import Fontes

AUTORA = {'id': 'conta-rita', 'nome': 'Rita Reporter'}
TEXTO_DA_MESA = 'A fonte declara valor 12. O valor foi pago em 2021. A obra parou em março.'
PUBLICADO = 'Matéria sobre a obra.\n\nA fonte declara valor 12. O valor foi pago, em 2021.\n\nA obra parou em março.'
QUANDO = {'data': '2026-11-25', 'hora': '14:30', 'fuso': 'America/Sao_Paulo'}


class Base(Fontes, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.preparar(env, second)
        self.texto = self.criar(TEXTO_DA_MESA)

    def corpo(self, **mudancas):
        campos = {'texto_id': self.texto['id'], 'titulo': 'A obra parada', 'veiculo': 'Jornal do Exemplo', 'autores': ['Rita Reporter'],
                  'url': 'https://jornal.example/obra-parada', 'publicado_em': QUANDO, 'texto': PUBLICADO, **mudancas}
        return self.base(**campos)

    def registrar(self, **mudancas):
        return publicacao.registrar(self.root, self.corpo(**mudancas), AUTORA)

    def ver(self, registro):
        return publicacao.detalhe(self.root, 'alpha', registro['id'])


class RegistroTest(Base):
    def test_guarda_o_texto_com_o_hash_a_url_o_veiculo_os_autores_e_a_hora_em_utc(self):
        v = self.ver(self.registrar())
        self.assertEqual(v['texto_sha256'], hashlib.sha256(PUBLICADO.encode('utf-8')).hexdigest())
        self.assertEqual((v['titulo'], v['veiculo'], v['autores'], v['url']),
                         ('A obra parada', 'Jornal do Exemplo', ['Rita Reporter'], 'https://jornal.example/obra-parada'))
        self.assertEqual(v['publicado_em'], {**QUANDO, 'utc': '2026-11-25T17:30:00+00:00'})
        self.assertEqual((v['texto'], v['versao_mesa'], v['registrada_por']), (PUBLICADO, 1, 'Rita Reporter'))
        self.assertEqual(v['texto_da_mesa'], {'versao_atual': 1, 'mudou_desde_o_registro': False})
        self.assertIn('não confere o texto com a página no ar', v['aviso'])

    def test_cada_afirmacao_se_liga_ao_trecho_publicado_com_o_paragrafo(self):
        v = self.ver(self.registrar())
        por_id = {x['identificador']: x for x in v['vinculos']}
        self.assertEqual(set(por_id), {'AF-alpha-01', 'AF-alpha-02', 'AF-alpha-03'})
        primeira, segunda, terceira = (por_id[f'AF-alpha-0{n}'] for n in (1, 2, 3))
        self.assertEqual((primeira['estado'], primeira['trecho'], primeira['paragrafo']), ('identica', 'A fonte declara valor 12.', 2))
        self.assertEqual((segunda['estado'], segunda['trecho'], segunda['paragrafo']), ('alterada', 'O valor foi pago, em 2021.', 2))
        self.assertGreaterEqual(segunda['semelhanca'], publicacao.SEMELHANCA_PUBLICADA)
        self.assertEqual((terceira['estado'], terceira['paragrafo'], terceira['semelhanca']), ('identica', 3, 1.0))
        for vinculo in v['vinculos']:
            self.assertEqual(PUBLICADO[vinculo['inicio']:vinculo['fim']], vinculo['trecho'])
        self.assertEqual([x['inicio'] for x in v['vinculos']], sorted(x['inicio'] for x in v['vinculos']), 'na ordem do texto')
        self.assertEqual((v['afirmacoes_ligadas'], v['alteradas'], v['afirmacoes_fora_da_publicacao']), (3, 1, 0))

    def test_a_afirmacao_que_nao_aparece_no_texto_publicado_vai_para_fora_da_publicacao(self):
        v = self.ver(self.registrar(texto='A fonte declara valor 12. A obra parou em março.'))
        self.assertEqual([f['identificador'] for f in v['fora_da_publicacao']], ['AF-alpha-02'])
        self.assertEqual(v['fora_da_publicacao'][0]['texto'], 'O valor foi pago em 2021.')
        self.assertEqual((v['afirmacoes_ligadas'], v['afirmacoes_fora_da_publicacao']), (2, 1))

    def test_a_frase_publicada_nao_liga_duas_vezes(self):
        mesa = self.criar('A obra parou em março. A obra parou em março de novo.', titulo='Duas parecidas')
        v = publicacao.registrar(self.root, {**self.corpo(), 'texto_id': mesa['id'], 'texto': 'A obra parou em março.'}, AUTORA)
        v = self.ver(v)
        self.assertEqual((len(v['vinculos']), len(v['fora_da_publicacao'])), (1, 1))

    def test_o_texto_com_crlf_vale_como_com_lf_e_o_hash_e_do_texto_guardado(self):
        v = self.ver(self.registrar(texto=PUBLICADO.replace('\n', '\r\n')))
        self.assertEqual(v['texto'], PUBLICADO)
        self.assertEqual(v['texto_sha256'], hashlib.sha256(PUBLICADO.encode('utf-8')).hexdigest())

    def test_repetir_a_mesma_tentativa_nao_duplica_e_um_segundo_registro_do_mesmo_texto_e_recusado(self):
        corpo = self.corpo()
        primeiro = publicacao.registrar(self.root, corpo, AUTORA)
        repetido = publicacao.registrar(self.root, corpo, AUTORA)
        self.assertEqual(primeiro['sha256'], repetido['sha256'])
        with self.assertRaisesRegex(ValueError, 'já tem a publicação registrada'):
            self.registrar()  # outra tentativa para o mesmo texto: registre a correção
        self.assertEqual(publicacao.listar(self.root, 'alpha')['total'], 1)

    def test_campos_invalidos_sao_recusados_sem_gravar(self):
        ruins = [({'url': 'jornal.example/x'}, 'Endereço da matéria'), ({'url': 'ftp://jornal.example/x'}, 'Endereço da matéria'),
                 ({'url': 'https://a b'}, 'Endereço da matéria'), ({'autores': []}, 'Autores'), ({'autores': ['A', 'A']}, 'Autores'),
                 ({'autores': ['A'] * 11}, 'Autores'), ({'autores': 'Rita'}, 'Autores'), ({'veiculo': ' '}, 'Veículo'),
                 ({'titulo': ''}, 'Título'), ({'texto': ''}, 'Texto publicado'), ({'texto': 'x' * 50001}, 'Texto publicado'),
                 ({'publicado_em': {'data': '2026-11-25', 'hora': '14:30'}}, 'data, a hora e o fuso'),
                 ({'publicado_em': {**QUANDO, 'fuso': ['America/Sao_Paulo']}}, '(?i)fuso'),
                 ({'publicado_em': {**QUANDO, 'hora': '25:00'}}, 'hora'), ({'publicado_em': {**QUANDO, 'data': '2100-13-01'}}, 'data'),
                 ({'publicado_em': {**QUANDO, 'data': '9999-12-31'}}, 'entre 2000 e 2100'), ({'publicado_em': 'ontem'}, 'data, a hora e o fuso'),
                 ({'texto_id': 'C' + 'e' * 32}, '(?i)não encontrado'), ({'texto_id': 'X'}, '(?i)inválid|não encontrado'), ({'extra': 1}, 'Campos inválidos')]
        for mudanca, trecho in ruins:
            with self.subTest(mudanca=str(mudanca)[:60]), self.assertRaisesRegex(ValueError, trecho):
                self.registrar(**mudanca)
        self.assertEqual(publicacao.listar(self.root, 'alpha')['total'], 0)

    def test_o_texto_de_outra_apuracao_nao_serve(self):
        self.env.caso('beta', indice=False)
        with self.assertRaisesRegex(ValueError, '(?i)não encontrado|outra apuração'):
            publicacao.registrar(self.root, {**self.corpo(), 'caso': 'beta'}, AUTORA)

    def test_o_texto_da_mesa_que_mudou_depois_do_registro_e_avisado_e_o_registro_fica_na_versao_dele(self):
        registro = self.registrar()
        redacao.nova_versao(self.root, self.base(id=self.texto['id'], anterior_sha256=self.texto['sha256'],
                                                 texto='A fonte declara valor 12. O valor foi pago em 2022. A obra parou em março.'))
        v = self.ver(registro)
        self.assertEqual(v['texto_da_mesa'], {'versao_atual': 2, 'mudou_desde_o_registro': True})
        self.assertEqual((v['versao_mesa'], len(v['vinculos'])), (1, 3), 'o registro continua ligado às afirmações da versão em que foi feito')


class LigacaoGlobalTest(Base):
    """B1 (Coruja): a ligação das frases alteradas é global, não afirmação por afirmação."""
    PUBLICADO_DA_CENA = 'Título da matéria.\n\nA obra custou R$ 12 milhões em 2020 segundo o contrato firmado.'
    MESA_DA_CENA = 'A obra custou R$ 10 milhões em 2019 segundo o contrato. A obra custou R$ 12 milhões em 2020 segundo o contrato.'

    def test_a_afirmacao_parecida_nao_toma_o_trecho_de_outra_mais_parecida(self):
        texto = self.criar(self.MESA_DA_CENA)
        primeira, segunda = texto['estado']['afirmacoes']
        trecho = 'A obra custou R$ 12 milhões em 2020 segundo o contrato firmado.'
        razao = lambda x: difflib.SequenceMatcher(None, redacao._normal(trecho), redacao._normal(x)).ratio()
        self.assertGreaterEqual(razao(primeira['texto']), publicacao.SEMELHANCA_PUBLICADA, 'a primeira também chega ao limite')
        self.assertGreater(razao(segunda['texto']), razao(primeira['texto']), 'mas a segunda é a mais parecida')
        v = self.ver(self.registrar(texto_id=texto['id'], texto=self.PUBLICADO_DA_CENA))
        self.assertEqual([(x['afirmacao_id'], x['estado'], x['trecho']) for x in v['vinculos']], [(segunda['id'], 'alterada', trecho)])
        self.assertEqual([x['afirmacao_id'] for x in v['fora_da_publicacao']], [primeira['id']])
        self.assertEqual((v['afirmacoes_ligadas'], v['afirmacoes_fora_da_publicacao']), (1, 1))

    def test_cada_trecho_serve_a_uma_afirmacao_so_e_a_primeira_na_mesa_leva_a_identica(self):
        mesa = 'A obra custou R$ 12 milhões em 2020 segundo o contrato firmado.'
        afirmacoes = [{'id': 'A1', 'texto': mesa, 'texto_sha256': redacao._digest(mesa)}, {'id': 'A2', 'texto': mesa, 'texto_sha256': redacao._digest(mesa)}]
        vinculos, fora = publicacao.ligar_afirmacoes(mesa, afirmacoes, {'A1': 'AF-1', 'A2': 'AF-2'})
        self.assertEqual([(v['afirmacao_id'], v['estado']) for v in vinculos], [('A1', 'identica')])
        self.assertEqual([f['afirmacao_id'] for f in fora], ['A2'])

    def test_o_resultado_e_o_da_atribuicao_global_sem_atalho_numa_massa_de_frases(self):
        """Os cortes baratos antes do cálculo da semelhança não mudam o resultado: compara com a mesma regra, sem corte nenhum."""
        sorteio = random.Random(11)
        palavras = 'obra contrato prefeitura valor milhões empresa licitação pagamento município órgão relatório auditoria aditivo processo'.split()
        frases = [' '.join(sorteio.choice(palavras) for _ in range(sorteio.randint(7, 12))).capitalize() + f' em {sorteio.randint(2015, 2024)}.' for _ in range(70)]
        publicado = '\n'.join(frases)
        mesa = []
        for i, f in enumerate(frases[:60]):
            texto = f if i % 3 == 0 else f.replace(' em 20', ' em 19', 1) if i % 3 == 1 else ' '.join(sorteio.choice(palavras) for _ in range(9)) + '.'
            mesa.append({'id': f'A{i:03d}', 'texto': texto, 'texto_sha256': redacao._digest(texto)})
        identificadores = {a['id']: f'AF-{a["id"]}' for a in mesa}
        vinculos, fora = publicacao.ligar_afirmacoes(publicado, mesa, identificadores)
        segmentos = redacao.dividir(publicado)
        usados, esperado = set(), {}
        for a in mesa:
            n = next((n for n, s in enumerate(segmentos) if n not in usados and redacao._digest(s['texto']) == a['texto_sha256']), None)
            if n is not None:
                usados.add(n)
                esperado[a['id']] = (n, 'identica')
        pares = sorted((-r, ordem, n) for ordem, a in enumerate(mesa) if a['id'] not in esperado for n, s in enumerate(segmentos) if n not in usados
                       for r in [difflib.SequenceMatcher(None, redacao._normal(s['texto']), redacao._normal(a['texto'])).ratio()]
                       if r >= publicacao.SEMELHANCA_PUBLICADA)
        ocupados = set()
        for _, ordem, n in pares:
            if mesa[ordem]['id'] not in esperado and n not in ocupados:
                ocupados.add(n)
                esperado[mesa[ordem]['id']] = (n, 'alterada')
        obtido = {v['afirmacao_id']: (next(n for n, s in enumerate(segmentos) if s['inicio'] == v['inicio']), v['estado']) for v in vinculos}
        self.assertEqual(obtido, esperado)
        self.assertEqual({f['afirmacao_id'] for f in fora}, {a['id'] for a in mesa} - set(esperado))
        self.assertGreater(sum(1 for e in esperado.values() if e[1] == 'alterada'), 5, 'a massa de teste tem frases alteradas')
        self.assertEqual(len({v['inicio'] for v in vinculos}), len(vinculos), 'nenhum trecho serve a duas afirmações')


class CorrecaoTest(Base):
    def corrigir(self, registro, **extra):
        return publicacao.corrigir(self.root, self.base(id=registro['id'], anterior_sha256=registro['sha256'],
                                                        em={'data': '2026-11-26', 'hora': '09:10', 'fuso': 'America/Sao_Paulo'},
                                                        o_que_mudou='Corrigimos o mês da paralisação.', **extra), AUTORA)

    def test_a_correcao_e_um_registro_novo_com_data_hora_o_que_mudou_e_quem_a_fez(self):
        registro = self.registrar()
        corrigido = self.corrigir(registro, afirmacoes=['AF-alpha-03'])
        v = self.ver(corrigido)
        self.assertEqual(len(v['correcoes']), 1)
        c = v['correcoes'][0]
        self.assertEqual((c['o_que_mudou'], c['afirmacoes'], c['registrada_por'], c['em']['utc']),
                         ('Corrigimos o mês da paralisação.', ['AF-alpha-03'], 'Rita Reporter', '2026-11-26T12:10:00+00:00'))
        self.assertIsNone(c['texto_sha256'])
        self.assertEqual(v['texto'], PUBLICADO, 'sem texto novo o publicado não muda')
        historico = publicacao.COLECAO.detalhe(self.root, 'alpha', registro['id'])['historico']
        self.assertEqual(len(historico), 2, 'o registro anterior fica no histórico')

    def test_a_correcao_com_o_texto_novo_guarda_o_novo_hash_e_religa_as_afirmacoes(self):
        registro = self.registrar()
        novo = PUBLICADO.replace('março', 'abril')
        v = self.ver(self.corrigir(registro, texto=novo))
        self.assertEqual((v['texto'], v['texto_sha256']), (novo, hashlib.sha256(novo.encode('utf-8')).hexdigest()))
        self.assertEqual(v['correcoes'][0]['texto_sha256'], v['texto_sha256'])
        terceira = next(x for x in v['vinculos'] if x['identificador'] == 'AF-alpha-03')
        self.assertEqual((terceira['estado'], terceira['trecho']), ('alterada', 'A obra parou em abril.'))
        antigo = publicacao.COLECAO.detalhe(self.root, 'alpha', registro['id'])['historico'][0]['estado']
        self.assertEqual(antigo['texto'], PUBLICADO, 'o texto publicado antes da correção continua no histórico')

    def test_a_correcao_com_texto_religa_contra_a_versao_da_mesa_que_foi_publicada_e_nao_a_de_hoje(self):
        """B2 (Coruja): a Mesa foi para a versão 2 depois da publicação; a correção não pode trocar as afirmações publicadas pelas da versão 2."""
        registro = self.registrar()
        ids_v1 = {c['id'] for c in self.texto['estado']['afirmacoes']}
        v2 = redacao.nova_versao(self.root, self.base(id=self.texto['id'], anterior_sha256=self.texto['sha256'],
                                                      texto='A fonte declara valor 12. O valor foi pago em 2022. A obra parou em março. Surgiu uma frase nova.'))
        ids_v2 = {c['id'] for c in v2['estado']['afirmacoes']}
        self.assertTrue(ids_v2 - ids_v1, 'a versão 2 tem afirmações que a 1 nunca teve')
        v = self.ver(self.corrigir(registro, texto=PUBLICADO.replace('março', 'abril')))
        self.assertEqual(v['versao_mesa'], 1)
        self.assertEqual({x['afirmacao_id'] for x in v['vinculos']} | {x['afirmacao_id'] for x in v['fora_da_publicacao']}, ids_v1)
        self.assertFalse({x['afirmacao_id'] for x in v['fora_da_publicacao']} & (ids_v2 - ids_v1), 'nada da versão 2 entra como "fora"')
        self.assertEqual(len(v['vinculos']), 3, 'as três afirmações publicadas continuam ligadas')
        self.assertEqual(v['texto_da_mesa'], {'versao_atual': 2, 'mudou_desde_o_registro': True})

    def test_a_versao_nova_da_mesa_so_vale_quando_a_pessoa_a_registra_e_existe(self):
        registro = self.registrar()
        v2 = redacao.nova_versao(self.root, self.base(id=self.texto['id'], anterior_sha256=self.texto['sha256'],
                                                      texto='A fonte declara valor 12. O valor foi pago em 2022. A obra parou em março.'))
        corrigido = self.corrigir(registro, texto=PUBLICADO.replace('2021', '2022'), versao_mesa=2)
        v = self.ver(corrigido)
        self.assertEqual(v['versao_mesa'], 2)
        self.assertEqual({x['afirmacao_id'] for x in v['vinculos']} | {x['afirmacao_id'] for x in v['fora_da_publicacao']}, {c['id'] for c in v2['estado']['afirmacoes']})
        historico = publicacao.COLECAO.detalhe(self.root, 'alpha', registro['id'])['historico']
        self.assertEqual([e['estado']['versao_mesa'] for e in historico], [1, 2], 'a troca de versão fica no histórico')
        for extra, trecho in (({'texto': PUBLICADO.replace('março', 'abril'), 'versao_mesa': 9}, 'não tem a versão 9'),
                              ({'texto': PUBLICADO.replace('março', 'abril'), 'versao_mesa': 0}, 'Versão do texto'),
                              ({'texto': PUBLICADO.replace('março', 'abril'), 'versao_mesa': '1'}, 'Versão do texto'),
                              ({'versao_mesa': 1}, 'Campos inválidos')):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, trecho):
                self.corrigir(corrigido, **extra)

    def test_correcao_mal_formada_e_recusada(self):
        registro = self.registrar()
        for extra, trecho in (({'afirmacoes': ['AF-alpha-99']}, 'afirmações atingidas'), ({'afirmacoes': 'AF-alpha-01'}, 'afirmações atingidas'),
                              ({'afirmacoes': ['AF-alpha-01', 'AF-alpha-01']}, 'afirmações atingidas'), ({'texto': PUBLICADO}, 'igual ao publicado'),
                              ({'texto': ''}, 'Texto corrigido')):
            with self.subTest(extra=str(extra)[:50]), self.assertRaisesRegex(ValueError, trecho):
                self.corrigir(registro, **extra)
        with self.assertRaisesRegex(ValueError, 'o que mudou|O que mudou'):
            publicacao.corrigir(self.root, self.base(id=registro['id'], anterior_sha256=registro['sha256'], em=QUANDO, o_que_mudou=' '), AUTORA)
        with self.assertRaisesRegex(ValueError, 'data, a hora e o fuso'):
            publicacao.corrigir(self.root, self.base(id=registro['id'], anterior_sha256=registro['sha256'], em={'data': '2026-11-26'},
                                                     o_que_mudou='x'), AUTORA)

    def test_o_registro_mudou_e_recusado_e_o_formulario_fica_com_a_pessoa(self):
        registro = self.registrar()
        self.corrigir(registro)
        with self.assertRaisesRegex(ValueError, 'mudou'):
            self.corrigir(registro)


class RotasTest(Base):
    def test_registrar_ver_e_listar_pela_rota(self):
        visto = rotas_dossie.executar(self.root, 'publicacao-registrar', self.corpo(), AUTORA)
        self.assertEqual((visto['afirmacoes_ligadas'], visto['publicado_em']['utc']), (3, '2026-11-25T17:30:00+00:00'))
        lista = rotas_dossie.executar(self.root, 'publicacao-listar', {'caso': 'alpha'}, AUTORA)
        self.assertEqual((lista['total'], lista['publicacoes'][0]['id']), (1, visto['id']))
        self.assertNotIn('texto', lista['publicacoes'][0], 'a lista é leve: sem o texto nem os vínculos')
        self.assertNotIn('vinculos', lista['publicacoes'][0])
        self.assertEqual(rotas_dossie.executar(self.root, 'publicacao-ver', {'caso': 'alpha', 'id': visto['id']}, AUTORA)['texto'], PUBLICADO)

    def test_lista_branca_de_campos_e_operacao_desconhecida(self):
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'publicacao-listar', {'caso': 'alpha', 'id': 'x'}, AUTORA)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'publicacao-ver', {'caso': 'alpha', 'id': 'U' + 'a' * 32, 'texto': 'x'}, AUTORA)
        with self.assertRaisesRegex(ValueError, 'desconhecida'):
            rotas_dossie.executar(self.root, 'publicacao-apagar', {'caso': 'alpha'}, AUTORA)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'publicacao-registrar', {**self.corpo(), 'texto_sha256': 'a' * 64}, AUTORA)

    def test_a_leitura_so_le(self):
        visto = rotas_dossie.executar(self.root, 'publicacao-registrar', self.corpo(), AUTORA)
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        rotas_dossie.executar(self.root, 'publicacao-listar', {'caso': 'alpha'}, AUTORA)
        rotas_dossie.executar(self.root, 'publicacao-ver', {'caso': 'alpha', 'id': visto['id']}, AUTORA)
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)

    def test_o_caso_fora_do_alcance_da_conta_e_recusado(self):
        with self.assertRaisesRegex(ValueError, 'não liberada'):
            rotas_dossie.executar(self.root, 'publicacao-listar', {'caso': 'alpha'}, AUTORA, ['gama'])

    def test_a_listagem_isola_um_registro_ilegivel(self):
        registro = self.registrar()
        arquivo = sorted((self.root / 'casos/alpha/quadros/publicacoes' / registro['id']).glob('*.json'))[0]
        arquivo.write_text('{"quebrado": ', encoding='utf-8')
        lista = publicacao.listar(self.root, 'alpha')
        self.assertEqual((lista['total'], [d['id'] for d in lista['divergentes']]), (0, [registro['id']]))


if __name__ == '__main__':
    unittest.main()
