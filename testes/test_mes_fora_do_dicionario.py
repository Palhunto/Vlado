"""Mês escrito com "ı" (i sem ponto) ou "İ" não quebra a leitura de datas e valores (comparador.marcas).

Sem diferenciar maiúsculas, o padrão do mês casa "abrıl" e "ABRİL" com "abril", e o dicionário de meses não tem essas
grafias: comparador.marcas lançava KeyError. Na síntese, a conferência do briefing quebrava em toda tentativa (o modelo
recebia "Corrija a falha anterior: abrıl" até gastar as tentativas pagas); quebravam também a pergunta, a comparação de
documentos e de evidências, a conferência do texto da redação e as sugestões de quadro. Mês fora do dicionário não é
data: o ano fica como número. Aqui, o que cada ponto que chama responde. Dados sintéticos; sem modelo e sem rede.
"""
from decimal import Decimal
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
from criar_caso import criar_caso
from nova_rodada import criar_rodada
from selecionar_caso import selecionar
import caderno
import comparador
import conferencia_briefing
import conferencia_redacao
import rotas_evidencia
import rotas_redacao
import sugestoes_quadros
import test_conferencia_briefing as briefing  # module import: its TestCases are not re-collected here

ESTRANHOS = ('abrıl de 2024', 'maıo de 2024', '1º de abrıl de 2024', 'ABRİL DE 2024', '3 de ABRİL de 2024')


def lidas(texto):
    return [(m['tipo'], m['normalizado']) for m in comparador.marcas(texto)]


class LeituraTest(unittest.TestCase):
    def test_mes_fora_do_dicionario_nao_e_data_e_o_ano_fica_como_numero(self):
        for texto in ESTRANHOS:
            with self.subTest(texto=texto):
                marcas = lidas(texto)
                self.assertNotIn('data', [tipo for tipo, _ in marcas])
                self.assertIn(('numero', '2024'), marcas)
        self.assertEqual(lidas('3 de ABRİL de 2024'), [('numero', '3'), ('numero', '2024')])
        self.assertEqual(lidas('3 de abril de 2024 e maio de 2024'), [('data', '2024-04-03'), ('data', '2024-05')])

    def test_a_conferencia_do_briefing_le_os_valores_da_pergunta_e_do_texto(self):
        self.assertEqual(conferencia_briefing.valores('Em abrıl de 2024 o repasse foi de 900 mil.'),
                         [(('qtd', Decimal('2024')), '2024', 12), (('qtd', Decimal('900000')), '900 mil', 34)])

    def test_a_conferencia_do_texto_aponta_o_ano_que_o_suporte_nao_traz(self):
        self.assertEqual(conferencia_redacao.sinais('Em abrıl de 2024 a fonte declara valor 12.', ['A fonte declara valor 12.']),
                         [{'tipo': 'numero_divergente', 'trecho': '2024', 'posicao': 12,
                           'detalhe': '“2024” não aparece nas evidências de suporte.'}])

    def test_as_sugestoes_de_quadro_leem_so_o_ano(self):
        self.assertEqual(sugestoes_quadros.datas_do_trecho('Pago em abrıl de 2024.'), {'2024'})


class PerguntaTest(unittest.TestCase):
    """A conferência do briefing lê os valores da pergunta (os que já estão nela ficam livres) e os do texto."""

    def recusas(self, texto, pergunta=''):
        return [r['tipo'] for r in conferencia_briefing.conferir(texto, briefing.dados(), briefing.REFS, pergunta)['recusas']]

    def test_o_mes_estranho_na_pergunta_e_no_texto(self):
        dentro = '[A002@v1] O contrato 041/2025 vale R$ 8,75 milhões e foi assinado em 3 de março de 2025. [fonte:R2]'
        self.assertEqual(self.recusas(dentro, 'O que o contrato 041/2025 somou até abrıl de 2024?'), [])
        com_o_ano = '[A002@v1] Até abrıl de 2024, o contrato 041/2025 valia R$ 8,75 milhões. [fonte:R2]'
        self.assertEqual(self.recusas(com_o_ano), ['numero_fora_do_achado'])  # the year is in neither the finding nor its passages
        self.assertEqual(self.recusas(com_o_ano, 'O que o contrato somou até ABRİL DE 2024?'), [])  # it is in the question


class RotasTest(unittest.TestCase):
    """O que as rotas que chegam a comparador.marcas respondem com o mês estranho (antes, erro interno)."""

    @classmethod
    def setUpClass(cls):
        cls.env, (_, _, _, second) = Ambiente.copia_completa()
        cls.root, cls.registros = cls.env.root, second['manifesto']['registros_sha256']

    @classmethod
    def tearDownClass(cls):
        cls.env.cleanup()

    def ia(self, eid='E001'):
        return {'tipo': 'ia', 'caso_id': 'alpha', 'rodada': 'R001', 'revisao': 'r2', 'registros_sha256': self.registros,
                'evidencia_id': eid}

    def test_comparar_documentos(self):
        a, b = self.root / 'mes_v1.txt', self.root / 'mes_v2.txt'
        a.write_text('Contrato sintético.\nAssinado em abrıl de 2024.\n', encoding='utf-8')
        b.write_text('Contrato sintético.\nAssinado em abril de 2024.\n', encoding='utf-8')
        criar_caso(self.root, 'gamma', 'Mês sintético', [a, b], 'sinteticos')
        selecionar(self.root, 'gamma')
        criar_rodada(self.root, 'R001', 'Teste técnico sintético.', indice=False)
        selecionar(self.root, None)
        resposta = rotas_evidencia.executar(self.root, 'comparar-documentos', {
            'caso': 'gamma', 'rodada': 'R001', 'documento_a': 'D001', 'documento_b': 'D002'})
        # side A keeps the year as a number, side B has the date: the line changed in a value and in a date
        self.assertEqual([(c['operacao'], c['classe']) for c in resposta['alteracoes']], [('substituido', 'valor_e_data')])
        self.assertEqual(resposta['marcas']['somente_a'], [{'tipo': 'numero', 'normalizado': '2024', 'ocorrencias': 1}])
        self.assertEqual(resposta['marcas']['somente_b'], [{'tipo': 'data', 'normalizado': '2024-04', 'ocorrencias': 1}])

    def test_comparar_evidencias(self):
        docs = caderno.documentos(self.root, 'alpha')
        doc = docs['documentos'][0]
        nota = caderno.salvar(self.root, {
            'caso': 'alpha', 'origem_id': docs['origem_id'], 'documento_id': doc['documento_id'],
            'documento_sha256': doc['sha256'], 'pagina_pdf': None, 'localizador': 'Linha 2',
            'trecho': 'Em abrıl de 2024 a fonte declara valor 14.', 'titulo': 'Trecho sintético', 'anotacao': '',
            'autor': 'Repórter A', 'tipo': 'trecho', 'transcricao_manual': True, 'requisicao_id': uuid.uuid4().hex})
        humana = {'tipo': 'humana', 'caso_id': 'alpha', 'registro_id': nota['registro']['id'], 'sha256': nota['sha256'],
                  'fonte': 0}
        resposta = rotas_evidencia.executar(self.root, 'comparar-evidencias', {'caso': 'alpha', 'a': self.ia(), 'b': humana})
        self.assertFalse(resposta['identicos'])
        self.assertIn({'tipo': 'numero', 'normalizado': '2024', 'ocorrencias': 1}, resposta['marcas']['somente_b'])
        self.assertNotIn('data', {m['tipo'] for lado in resposta['marcas'].values() for m in lado})

    def test_conferir_o_texto_da_redacao(self):
        base = {'caso': 'alpha', 'autor': 'Repórter A'}
        texto = conferencia_redacao.criar(self.root, {**base, 'requisicao_id': uuid.uuid4().hex, 'titulo': 'Reportagem sintética',
                                                      'texto': 'Em abrıl de 2024 a fonte declara valor 12.'})
        afirmacao = texto['estado']['afirmacoes'][0]
        conferencia_redacao.vincular(self.root, {**base, 'requisicao_id': uuid.uuid4().hex, 'id': texto['id'],
                                                 'anterior_sha256': texto['sha256'], 'afirmacao_id': afirmacao['id'],
                                                 'evidencias': [{'referencia': self.ia(), 'papel': 'suporte',
                                                                 'suporte': 'sustentado', 'natureza': 'declaracao_documental',
                                                                 'justificativa': 'Vínculo sintético.'}]})
        resposta = rotas_redacao.executar(self.root, 'redacao-conferir', {'caso': 'alpha', 'id': texto['id']})
        sinais = [s for a in resposta['afirmacoes'] for s in a.get('sinais', [])]
        self.assertIn('numero_divergente', [s['tipo'] for s in sinais])
        self.assertIn('2024', [s['trecho'] for s in sinais])


if __name__ == '__main__':
    unittest.main()
