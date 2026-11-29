"""Dossiê de verificação, D1(e): o outro lado, estruturado (R-DOS-5).

O contato é uma diligência do tipo ``outro_lado``; ao lado dela fica o registro com o canal, a data e a hora, a resposta (literal ou resumo),
o "sem resposta até", o uso na matéria e as afirmações a que o contato se liga (identificadores AF-…). Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conferencia_redacao as redacao
import diligencias
import entrevistas
import outro_lado
import rotas_dossie
from test_conferencia_redacao import Fontes
from fixture_achados import Ambiente

CONTA = {'id': 'conta-ana', 'nome': 'Ana Lima'}
QUANDO = {'data': '2026-11-20', 'hora': '09:30', 'fuso': 'America/Sao_Paulo'}
TEXTO = 'A fonte declara valor 12. O valor foi pago em 2021. A obra parou em março.'


class Base(Fontes, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.preparar(env, second)
        self.texto = self.criar(TEXTO)

    def diligencia(self, tipo='outro_lado', destinatario='Secretário de Obras'):
        return diligencias.salvar(self.root, {
            'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'Ana Lima', 'origem': None, 'acao': 'Ouvir o secretário sobre a paralisação',
            'responsavel': 'Ana Lima', 'prazo': '2026-11-27', 'tipo': tipo, 'destinatario': destinatario}, 'criar', CONTA)['id']

    def corpo(self, diligencia=None, **mudancas):
        return {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'diligencia_id': diligencia or self.diligencia(), 'canal': 'email',
                'contatado_em': QUANDO, 'afirmacoes': ['AF-alpha-02', 'AF-alpha-03'], **mudancas}

    def registrar(self, diligencia=None, **mudancas):
        return outro_lado.registrar(self.root, self.corpo(diligencia, **mudancas), CONTA)

    def atualizar(self, registro, **campos):
        return outro_lado.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': registro['id'],
                                                'anterior_sha256': registro['sha256'], **campos}, CONTA)


class RegistroTest(Base):
    def test_o_contato_guarda_quem_quando_canal_e_as_afirmacoes_ligadas(self):
        v = outro_lado.detalhe(self.root, 'alpha', self.registrar()['id'])
        self.assertEqual((v['contato']['quem'], v['contato']['prazo'], v['contato']['responsavel'], v['contato']['disponivel']),
                         ('Secretário de Obras', '2026-11-27', 'Ana Lima', True))
        self.assertEqual((v['canal'], v['contatado_em']['utc'], v['afirmacoes'], v['situacao']),
                         ('email', '2026-11-20T12:30:00+00:00', ['AF-alpha-02', 'AF-alpha-03'], 'aguardando'))
        self.assertEqual((v['resposta'], v['sem_resposta_ate'], v['uso_na_materia'], v['registrada_por']), (None, None, None, 'Ana Lima'))

    def test_a_resposta_literal_ou_resumo_e_como_entrou_na_materia(self):
        resposta = {'forma': 'resumo', 'texto': 'A secretaria diz que a obra parou por falta de repasse.', 'recebida_em': '2026-11-22'}
        v = outro_lado.detalhe(self.root, 'alpha', self.registrar(resposta=resposta, uso_na_materia='Citada no 4º parágrafo, como posição da secretaria.')['id'])
        self.assertEqual((v['situacao'], v['resposta'], v['uso_na_materia']), ('respondeu', resposta, 'Citada no 4º parágrafo, como posição da secretaria.'))

    def test_sem_resposta_ate_uma_data(self):
        v = outro_lado.detalhe(self.root, 'alpha', self.registrar(sem_resposta_ate='2026-11-30')['id'])
        self.assertEqual((v['situacao'], v['sem_resposta_ate'], v['resposta']), ('sem_resposta', '2026-11-30', None))

    def test_o_mesmo_contato_serve_a_varias_afirmacoes_e_o_listar_filtra_por_afirmacao(self):
        a = self.registrar(afirmacoes=['AF-alpha-01', 'AF-alpha-02'])
        b = self.registrar(afirmacoes=['AF-alpha-02'])
        self.assertEqual(sorted(c['id'] for c in outro_lado.listar(self.root, 'alpha', 'AF-alpha-02')['contatos']), sorted([a['id'], b['id']]))
        self.assertEqual([c['id'] for c in outro_lado.listar(self.root, 'alpha', 'AF-alpha-01')['contatos']], [a['id']])
        self.assertEqual(outro_lado.listar(self.root, 'alpha', 'AF-alpha-03')['contatos'], [])
        mapa = outro_lado.por_afirmacao(self.root, 'alpha')
        self.assertEqual({af: len(v) for af, v in mapa.items()}, {'AF-alpha-01': 1, 'AF-alpha-02': 2})

    def test_afirmacao_desconhecida_ou_repetida_e_recusada(self):
        for ruim in (['AF-alpha-99'], ['AF-alpha-01', 'AF-alpha-01'], 'AF-alpha-01', [1], ['F' + 'a' * 32]):
            with self.subTest(afirmacoes=str(ruim)), self.assertRaises(ValueError):
                self.registrar(afirmacoes=ruim)
        self.assertEqual(outro_lado.listar(self.root, 'alpha')['total'], 0)

    def test_a_diligencia_tem_de_ser_do_tipo_outro_lado_e_so_tem_um_registro(self):
        with self.assertRaisesRegex(ValueError, 'não é do tipo "Outro lado"'):
            self.registrar(self.diligencia('entrevista'))
        with self.assertRaisesRegex(ValueError, '(?i)não encontrada'):
            self.registrar('G' + 'a' * 32)
        d = self.diligencia()
        self.registrar(d)
        with self.assertRaisesRegex(ValueError, 'já tem o registro do outro lado'):
            self.registrar(d)

    def test_campos_invalidos_sao_recusados_sem_gravar(self):
        resposta = {'forma': 'literal', 'texto': 'Texto da resposta.', 'recebida_em': '2026-11-22'}
        ruins = [({'canal': 'pombo'}, 'Escolha o canal'), ({'canal': 'outro'}, '"outro"'), ({'canal': 'email', 'canal_outro': 'x'}, '"outro"'),
                 ({'contatado_em': {'data': '2026-11-20'}}, 'data, a hora e o fuso'), ({'contatado_em': {**QUANDO, 'fuso': ['x']}}, '(?i)fuso'),
                 ({'contatado_em': {**QUANDO, 'data': '9999-12-31'}}, 'entre 2000 e 2100'), ({'contatado_em': 'ontem'}, 'data, a hora e o fuso'),
                 ({'resposta': {**resposta, 'forma': 'paráfrase'}}, 'literal ou um resumo'), ({'resposta': {**resposta, 'texto': ' '}}, 'Resposta'),
                 ({'resposta': {'forma': 'literal', 'texto': 'x'}}, 'literal ou um resumo'), ({'resposta': 'sim'}, 'literal ou um resumo'),
                 ({'resposta': resposta, 'sem_resposta_ate': '2026-11-30'}, 'tire um dos dois'), ({'uso_na_materia': 'Usada.'}, 'só vale com a resposta'),
                 ({'sem_resposta_ate': '2100-13-01'}, 'data'), ({'extra': 1}, 'Campos inválidos')]
        for mudanca, trecho in ruins:
            with self.subTest(mudanca=str(mudanca)[:60]), self.assertRaisesRegex(ValueError, trecho):
                self.registrar(**mudanca)
        self.assertEqual(outro_lado.listar(self.root, 'alpha')['total'], 0)


class CorrecaoTest(Base):
    def test_a_resposta_chega_depois_e_o_historico_guarda_o_sem_resposta(self):
        r = self.registrar(sem_resposta_ate='2026-11-30')
        resposta = {'forma': 'literal', 'texto': '“Não comentamos processos em andamento.”', 'recebida_em': '2026-12-02'}
        r = self.atualizar(r, resposta=resposta, sem_resposta_ate=None, uso_na_materia='Incluída ao fim do texto.')
        v = outro_lado.detalhe(self.root, 'alpha', r['id'])
        self.assertEqual((v['situacao'], v['resposta'], v['sem_resposta_ate'], v['versoes']), ('respondeu', resposta, None, 2))
        antigo = outro_lado.COLECAO.detalhe(self.root, 'alpha', r['id'])['historico'][0]['estado']
        self.assertEqual((antigo['sem_resposta_ate'], antigo['resposta']), ('2026-11-30', None))

    def test_uma_resposta_registrada_nao_se_apaga_e_as_datas_nao_ficam_antes_do_contato(self):
        """Coruja (B1 do outro lado): a correção "resposta nula, sem resposta até 2001" apagava a resposta literal do listar e do dossiê."""
        negou = {'forma': 'literal', 'texto': 'Negamos qualquer irregularidade.', 'recebida_em': '2026-11-22'}
        r = self.registrar(resposta=negou)
        for campos, trecho in (({'resposta': None, 'sem_resposta_ate': '2001-01-01'}, 'não se apaga'), ({'resposta': None}, 'não se apaga'),
                               ({'resposta': {**negou, 'recebida_em': '2026-11-19'}}, 'antes do contato'),
                               ({'resposta': {**negou, 'recebida_em': '2001-01-01'}}, 'antes do contato')):
            with self.subTest(campos=campos), self.assertRaisesRegex(ValueError, trecho):
                self.atualizar(r, **campos)
        self.assertEqual(outro_lado.detalhe(self.root, 'alpha', r['id'])['resposta'], negou, 'nada foi gravado')
        with self.assertRaisesRegex(ValueError, 'antes do contato'):
            self.registrar(sem_resposta_ate='2026-11-19')
        with self.assertRaisesRegex(ValueError, 'antes do contato'):
            self.registrar(sem_resposta_ate='2001-01-01')
        self.assertEqual(outro_lado.detalhe(self.root, 'alpha', self.registrar(sem_resposta_ate='2026-11-20')['id'])['situacao'], 'sem_resposta', 'o mesmo dia vale')

    def test_a_correcao_da_resposta_acrescenta_e_a_anterior_continua_no_listar_e_no_dossie_com_a_data(self):
        negou = {'forma': 'literal', 'texto': 'Negamos qualquer irregularidade.', 'recebida_em': '2026-11-22'}
        r = self.registrar(resposta=negou)
        corrigida = {'forma': 'resumo', 'texto': 'A secretaria reconhece o atraso no repasse.', 'recebida_em': '2026-11-25'}
        r = self.atualizar(r, resposta=corrigida)
        v = outro_lado.detalhe(self.root, 'alpha', r['id'])
        self.assertEqual(v['resposta'], corrigida)
        self.assertEqual([(x['texto'], x['vigente'], x['recebida_em'], x['registrada_por']) for x in v['respostas']],
                         [('Negamos qualquer irregularidade.', False, '2026-11-22', 'Ana Lima'), ('A secretaria reconhece o atraso no repasse.', True, '2026-11-25', 'Ana Lima')])
        self.assertTrue(all(x['registrada_em_utc'] for x in v['respostas']))
        listado = outro_lado.listar(self.root, 'alpha')['contatos'][0]
        self.assertEqual(len(listado['respostas']), 2)
        no_dossie = outro_lado.por_afirmacao(self.root, 'alpha')['AF-alpha-02'][0]
        self.assertEqual([x['texto'] for x in no_dossie['respostas']], ['Negamos qualquer irregularidade.', 'A secretaria reconhece o atraso no repasse.'])
        self.assertEqual(len(outro_lado.COLECAO.detalhe(self.root, 'alpha', r['id'])['historico']), 2)

    def test_so_os_campos_enviados_mudam_e_ligar_mais_uma_afirmacao(self):
        r = self.registrar(afirmacoes=['AF-alpha-01'])
        r = self.atualizar(r, afirmacoes=['AF-alpha-01', 'AF-alpha-03'])
        v = outro_lado.detalhe(self.root, 'alpha', r['id'])
        self.assertEqual((v['afirmacoes'], v['canal'], v['contatado_em']['data']), (['AF-alpha-01', 'AF-alpha-03'], 'email', '2026-11-20'))

    def test_desligar_todas_as_afirmacoes_vale_e_nada_mudou_e_recusado(self):
        r = self.registrar()
        r = self.atualizar(r, afirmacoes=[])
        self.assertEqual(outro_lado.detalhe(self.root, 'alpha', r['id'])['afirmacoes'], [])
        with self.assertRaisesRegex(ValueError, 'Nada mudou'):
            self.atualizar(r, afirmacoes=[])
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            self.atualizar(r, diligencia_id='G' + 'b' * 32)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            outro_lado.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'id': r['id'], 'anterior_sha256': r['sha256']}, CONTA)

    def test_o_registro_mudou_e_recusado(self):
        r = self.registrar()
        self.atualizar(r, canal='telefone')
        with self.assertRaisesRegex(ValueError, 'mudou'):
            self.atualizar(r, canal='mensagem')

    def test_o_identificador_estavel_sobrevive_a_nova_versao_do_texto(self):
        r = self.registrar(afirmacoes=['AF-alpha-02'])
        redacao.nova_versao(self.root, self.base(id=self.texto['id'], anterior_sha256=self.texto['sha256'],
                                                 texto='A fonte declara valor 12. O valor foi pago em 2022. A obra parou em março.'))
        self.assertEqual(outro_lado.detalhe(self.root, 'alpha', r['id'])['afirmacoes'], ['AF-alpha-02'])
        self.atualizar(r, afirmacoes=['AF-alpha-02', 'AF-alpha-03'])  # o número da frase reescrita continua conhecido


class DiligenciaDoTipoTest(Base):
    def test_o_tipo_outro_lado_existe_nas_diligencias_e_nao_nas_perguntas_das_lacunas(self):
        self.assertIn('outro_lado', diligencias.TIPOS)
        self.assertNotIn('outro_lado', entrevistas.TIPOS)
        d = diligencias.detalhe(self.root, 'alpha', self.diligencia())['diligencia']
        self.assertEqual((d['tipo'], d['destinatario']), ('outro_lado', 'Secretário de Obras'))
        with self.assertRaisesRegex(ValueError, 'Escolha o tipo de contato'):
            self.diligencia('inexistente')


class RotasTest(Base):
    def test_registrar_e_listar_pela_rota_com_lista_branca(self):
        corpo = self.corpo()
        visto = rotas_dossie.executar(self.root, 'outro-lado-registrar', corpo, CONTA)
        self.assertEqual((visto['canal'], visto['afirmacoes']), ('email', ['AF-alpha-02', 'AF-alpha-03']))
        lista = rotas_dossie.executar(self.root, 'outro-lado-listar', {'caso': 'alpha'}, CONTA)
        self.assertEqual((lista['total'], lista['por_situacao'], lista['canais'][0]), (1, {'respondeu': 0, 'sem_resposta': 0, 'aguardando': 1}, 'email'))
        filtrada = rotas_dossie.executar(self.root, 'outro-lado-listar', {'caso': 'alpha', 'afirmacao': 'AF-alpha-01'}, CONTA)
        self.assertEqual(filtrada['total'], 0)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'outro-lado-listar', {'caso': 'alpha', 'id': 'x'}, CONTA)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_dossie.executar(self.root, 'outro-lado-registrar', {**self.corpo(), 'situacao': 'respondeu'}, CONTA)
        with self.assertRaisesRegex(ValueError, 'Afirmação inválida'):
            rotas_dossie.executar(self.root, 'outro-lado-listar', {'caso': 'alpha', 'afirmacao': ['AF-alpha-01']}, CONTA)

    def test_a_leitura_so_le(self):
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        rotas_dossie.executar(self.root, 'outro-lado-listar', {'caso': 'alpha'}, CONTA)
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)

    def test_a_listagem_isola_um_registro_ilegivel_e_a_diligencia_apagada_nao_derruba(self):
        r = self.registrar()
        arquivo = sorted((self.root / 'casos/alpha/quadros/contatos_outro_lado' / r['id']).glob('*.json'))[0]
        arquivo.write_text('{"quebrado": ', encoding='utf-8')
        lista = outro_lado.listar(self.root, 'alpha')
        self.assertEqual(([d['id'] for d in lista['divergentes']], lista['total']), ([r['id']], 0))


if __name__ == '__main__':
    unittest.main()
