"""LAI, entrega B: as seis rotas (``scripts/rotas_lai.py``) e o que a matriz diz delas.

Duas partes. A primeira chama ``rotas_lai.executar`` sobre a apuração de teste do caderno: lista branca de campos, ``lai-perfis`` e
``lai-calcular`` sem tocar em ``casos/``, a prévia com prazos informados e sem perfil, o pedido criado e corrigido pela rota (a
reclamação recalculada quando a hora do protocolo é corrigida). A segunda sobe o servidor das duas redações e confere, pela
sessão de cada papel, quem lê, quem grava e quem fica de fora. Dados sintéticos; sem modelo e sem rede.
"""
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno
import cenario_redacoes as cenario
import diligencias
import lai
import lai_registro
import lixeira
import rotas_lai
from test_lai_registro import Base, ANA, HOJE, rid

CASO = 'alpha'
FEDERAL = {'esfera': 'federal', 'poder': 'executivo'}
ORGAO = 'Secretaria Nacional de Transporte Escolar'


def reclamacao(pedido):
    return next(i for i in pedido['prazos_calculados'] if i['etapa'] == 'reclamacao')


class RotasLaiTest(Base):
    def setUp(self):
        super().setUp()
        agora = patch.object(lai, 'hoje_no_sistema', return_value=HOJE)  # o "hoje" das rotas, fixo
        agora.start()
        self.addCleanup(agora.stop)

    def rota(self, operacao, dados, conta=ANA, casos=None):
        return rotas_lai.executar(self.root, operacao, dados, conta, casos)

    def corpo_do_protocolo(self, **mudancas):
        return self.protocolo(**mudancas)

    def criar_pela_rota(self, **mudancas):
        return self.rota('lai-criar', self.corpo_do_protocolo(**mudancas))

    def evento_pela_rota(self, pedido, tipo, dados=None, **extra):
        return self.rota('lai-evento', {'caso': CASO, 'id': pedido['id'], 'requisicao_id': rid(), 'anterior_sha256': pedido['sha256'],
                                        'autor': 'Ana Lima', 'tipo': tipo, 'dados': dados or {}, **extra})

    # --- lista branca e despacho ----------------------------------------------------------------

    def test_as_oito_operacoes_e_a_ordem_de_leitura_e_escrita(self):
        self.assertEqual(rotas_lai.OPERACOES, ('lai-perfis', 'lai-calcular', 'lai-listar', 'lai-detalhe', 'lai-texto-recurso',
                                               'lai-criar', 'lai-evento', 'lai-duplicar'))
        self.assertEqual(rotas_lai.LEITURA, ('lai-perfis', 'lai-calcular', 'lai-listar', 'lai-detalhe', 'lai-texto-recurso'))
        self.assertEqual(rotas_lai.SALVAR, ('lai-criar', 'lai-evento', 'lai-duplicar'))

    def test_campo_fora_da_lista_branca_e_recusado_em_cada_rota(self):
        for operacao, dados in (('lai-perfis', {'caso': CASO, 'extra': 1}),
                                ('lai-calcular', {'caso': CASO, 'data': '2026-12-04', **FEDERAL, 'conta_id': 'x'}),
                                ('lai-listar', {'caso': CASO, 'limite': 5}),
                                ('lai-detalhe', {'caso': CASO, 'id': 'L' + 'a' * 32, 'perfil': 'x'}),
                                ('lai-criar', {**self.corpo_do_protocolo(), 'sha256': 'x'}),
                                ('lai-evento', {'caso': CASO, 'id': 'L' + 'a' * 32, 'requisicao_id': rid(), 'tipo': 'resposta', 'dados': {},
                                                'perfil': 'x'})):
            with self.subTest(operacao=operacao):
                self.erro(self.rota, 'Campos inválidos', operacao, dados)

    def test_operacao_desconhecida_e_corpo_que_nao_e_objeto_sao_recusados(self):
        self.erro(self.rota, 'Operação de LAI desconhecida', 'lai-apagar', {'caso': CASO})
        self.erro(self.rota, 'Operação de LAI desconhecida', 'lai-listar', ['caso'])

    def test_sem_apuracao_valida_ou_fora_do_alcance_da_conta_as_quatro_leituras_recusam(self):
        corpos = {'lai-perfis': {}, 'lai-calcular': {**FEDERAL, 'data': '2026-12-04'}, 'lai-listar': {},
                  'lai-detalhe': {'id': 'L' + 'a' * 32}}
        for operacao, extra in corpos.items():
            for caso in (None, '', 123, '../beta'):
                with self.subTest(operacao=operacao, caso=caso):
                    self.erro(self.rota, 'Selecione uma apuração|inválid', operacao, {'caso': caso, **extra})
            with self.subTest(operacao=operacao, alcance='fora'):
                self.erro(self.rota, 'não liberada', operacao, {'caso': CASO, **extra}, casos=['gama'])

    # --- perfis e prévia: dados do projeto, nada em casos/ ---------------------------------------

    def test_lai_perfis_e_lai_calcular_nao_leem_nem_gravam_nada_em_casos(self):
        vazio = tempfile.TemporaryDirectory()
        self.addCleanup(vazio.cleanup)
        raiz = Path(vazio.name)

        def proibido(*args, **kwargs):
            raise AssertionError('tocou na apuração')

        with patch.object(caderno, '_pasta', proibido), patch.object(lixeira, 'conferir_disponivel', proibido), \
                patch.object(lai_registro, '_pasta', proibido):
            perfis = rotas_lai.executar(raiz, 'lai-perfis', {'caso': CASO}, ANA, None)
            previa = rotas_lai.executar(raiz, 'lai-calcular', {'caso': CASO, **FEDERAL, 'data': '2026-12-04', 'hora': '20:10',
                                                               'fuso': 'America/Sao_Paulo'}, ANA, [CASO])
        self.assertFalse((raiz / 'casos').exists(), 'a pasta casos/ nasceu')
        self.assertEqual(list(raiz.iterdir()), [])
        self.assertIn('federal-executivo', {p['id'] for p in perfis['perfis']})
        self.assertEqual((previa['estado'], previa['calculo']['d0']), ('calculado', '2026-12-07'))

    def test_lai_perfis_traz_as_regras_com_norma_artigo_endereco_e_data_de_conferencia(self):
        perfis = rotas_lai.executar(self.root, 'lai-perfis', {'caso': CASO}, ANA, None)
        federal = next(p for p in perfis['perfis'] if p['id'] == 'federal-executivo')
        campos = {r['campo'] for r in federal['regras']}
        self.assertLessEqual({'resposta', 'prorrogacao', 'corte_de_hora', 'vencimento_em_dia_sem_expediente', 'reclamacao_abre_apos',
                              'reclamacao_prazo', 'reclamacao_decide'}, campos)
        for regra in federal['regras']:
            self.assertTrue(regra['norma'] and regra['artigo'] and regra['conferida_em'], regra['campo'])
            self.assertTrue(regra['url'].startswith('https://'), regra['campo'])
        self.assertIn('2026-10-30', json.dumps(perfis['feriados']), 'o Dia do Servidor entra na tabela de feriados')
        self.assertEqual(perfis['poderes_sem_perfil_padrao'], ['legislativo', 'judiciario', 'ministerio_publico', 'tribunal_de_contas'])

    def test_a_previa_do_exemplo_do_traco_calcula_sem_gravar(self):
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*'))
        previa = self.rota('lai-calcular', {'caso': CASO, **FEDERAL, 'orgao': ORGAO, 'data': '2026-12-04', 'hora': '20:10',
                                            'fuso': 'America/Sao_Paulo'})
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*')), antes)
        calculo = previa['calculo']
        self.assertEqual((previa['estado'], calculo['d0'], calculo['movido'], calculo['resposta']['inicial']['data']),
                         ('calculado', '2026-12-07', True, '2026-12-28'))
        self.assertEqual((previa['perfil']['id'], previa['perfil']['conferido']), ('federal-executivo', True))
        self.assertEqual(len(previa['perfil']['sha256']), 64)

    def test_a_previa_sem_data_pede_a_data_e_nao_calcula(self):
        previa = self.rota('lai-calcular', {'caso': CASO, **FEDERAL})
        self.assertEqual((previa['estado'], previa['falta'], previa['calculo']), ('incompleto', ['data'], None))

    def test_ente_sem_perfil_conferido_diz_que_nao_ha_prazo_e_nao_inventa_um(self):
        for ente in ({'esfera': 'municipal', 'poder': 'executivo', 'uf': 'SP', 'municipio': 'Marília'},
                     {'esfera': 'federal', 'poder': 'legislativo'}):
            with self.subTest(ente=ente):
                previa = self.rota('lai-calcular', {'caso': CASO, **ente, 'data': '2026-12-04', 'hora': '10:00', 'fuso': 'America/Sao_Paulo'})
                self.assertEqual((previa['estado'], previa['perfil'], previa['calculo']), ('sem_perfil', None, None))
        self.assertTrue(self.rota('lai-calcular', {'caso': CASO, 'esfera': 'federal', 'poder': 'legislativo'})['poder_sem_perfil_padrao'])
        self.assertFalse(self.rota('lai-calcular', {'caso': CASO, 'esfera': 'municipal', 'poder': 'executivo', 'uf': 'SP',
                                                    'municipio': 'Marília'})['poder_sem_perfil_padrao'])

    def test_prazos_informados_pela_pessoa_valem_so_para_o_ente_sem_perfil(self):
        informados = {'norma': {'nome': 'Resolução 12/2020', 'artigo': 'arts. 5º a 9º', 'url': 'https://exemplo.leg.br/res12'},
                      'resposta_dias': 15, 'prorrogacao_dias': 5, 'tipo_dia': 'uteis', 'inicio': 'dia_seguinte',
                      'instancias': [{'nome': 'Mesa Diretora', 'recorrer_dias': 10, 'decidir_dias': 7}]}
        ente = {'esfera': 'estadual', 'poder': 'legislativo', 'uf': 'SP', 'orgao': 'Assembleia Legislativa de SP'}
        pedido = {'caso': CASO, **ente, 'data': '2026-03-02', 'hora': '10:00', 'fuso': 'America/Sao_Paulo'}
        previa = self.rota('lai-calcular', {**pedido, 'prazos_informados': informados})
        self.assertEqual((previa['estado'], previa['perfil']['conferido'], previa['perfil']['informado_por']), ('calculado', False, 'Ana Lima'))
        self.assertEqual(previa['calculo']['resposta']['inicial']['data'], '2026-03-23')  # 15 dias úteis desde 03/03
        # Sem os prazos informados, o ente sem perfil não ganha prazo nenhum.
        self.assertEqual(self.rota('lai-calcular', pedido)['estado'], 'sem_perfil')
        # E o ente que tem perfil conferido não aceita os prazos da pessoa.
        self.erro(self.rota, 'perfil de prazos conferido', 'lai-calcular', {'caso': CASO, **FEDERAL, 'data': '2026-12-04',
                                                                            'prazos_informados': informados})
        # Prazos mal formados voltam como erro de formulário, sem gravar nada.
        self.erro(self.rota, 'Prazos informados', 'lai-calcular', {**pedido, 'prazos_informados': {**informados, 'tipo_dia': 'x'}})

    # --- criar, registrar e recalcular pela rota -------------------------------------------------

    def test_criar_e_listar_e_detalhar_pela_rota(self):
        pedido = self.criar_pela_rota()
        self.assertEqual((pedido['existente'], pedido['situacao'], pedido['registrado_por']), (False, 'aguardando_resposta', 'Ana Lima'))
        lista = self.rota('lai-listar', {'caso': CASO})
        self.assertEqual([p['id'] for p in lista['pedidos']], [pedido['id']])
        detalhe = self.rota('lai-detalhe', {'caso': CASO, 'id': pedido['id']})
        self.assertEqual((detalhe['id'], detalhe['sha256']), (pedido['id'], pedido['sha256']))
        self.erro(self.rota, 'não encontrado', 'lai-detalhe', {'caso': CASO, 'id': 'L' + 'a' * 32})
        self.erro(self.rota, 'inválida', 'lai-detalhe', {'caso': CASO, 'id': '../x'})

    def test_o_mesmo_cartao_devolve_o_pedido_que_ja_existe(self):
        diligencia = self.diligencia()
        primeiro = self.rota('lai-criar', self.protocolo(diligencia))
        segundo = self.rota('lai-criar', self.protocolo(diligencia))
        self.assertEqual((segundo['existente'], segundo['id']), (True, primeiro['id']))
        self.assertEqual(len(self.rota('lai-listar', {'caso': CASO})['pedidos']), 1)

    def test_a_conta_da_sessao_assina_o_registro_e_o_autor_do_corpo_nao_a_substitui(self):
        pedido = self.rota('lai-criar', {**self.corpo_do_protocolo(), 'autor': 'Outra Pessoa'}, conta=ANA)
        self.assertEqual(pedido['registrado_por'], 'Ana Lima')

    def test_o_evento_de_resposta_pela_rota_mexe_na_situacao(self):
        pedido = self.criar_pela_rota()
        respondido = self.evento_pela_rota(pedido, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-10'})
        self.assertNotEqual(respondido['situacao'], pedido['situacao'])
        self.assertEqual([t for _, t in self.tempo(respondido)], ['protocolo', 'resposta'])

    def test_corrigir_a_hora_do_protocolo_recalcula_a_janela_da_reclamacao_pela_rota(self):
        """20h10 passa o corte das 19h: D0 em 07/12 e janela de 06/01 a 18/01/2027. Com 18h10 o D0 é 04/12 e a janela vai
        para 03/01 (domingo; primeiro dia útil, 04/01) a 13/01/2027. A leitura seguinte, pela outra rota, vê o mesmo."""
        pedido = self.criar_pela_rota()
        antes = reclamacao(pedido)
        self.assertEqual((antes['abre'], antes['fecha']), ('2027-01-06', '2027-01-18'))
        corrigido = self.evento_pela_rota(pedido, 'correcao', {'corrige': 1, 'motivo': 'A hora do comprovante era 18h10.',
                                                               'dados': {'hora': '18:10'}})
        depois = reclamacao(corrigido)
        self.assertEqual((depois['abre'], depois['abre_util'], depois['fecha']), ('2027-01-03', '2027-01-04', '2027-01-13'))
        self.assertEqual(corrigido['prazos_calculados'][0]['como_contado']['data_base'], '2026-12-04')
        mudancas = {m['prazo']: (m['de'], m['para']) for m in corrigido['mudancas_de_prazo']}
        self.assertEqual(mudancas['reclamacao.abre'], ('2027-01-06', '2027-01-03'))
        self.assertEqual(mudancas['reclamacao.fecha'], ('2027-01-18', '2027-01-13'))
        lido = reclamacao(self.rota('lai-detalhe', {'caso': CASO, 'id': pedido['id']}))
        self.assertEqual((lido['abre'], lido['fecha']), ('2027-01-03', '2027-01-13'))
        listado = self.rota('lai-listar', {'caso': CASO})['pedidos'][0]
        self.assertEqual(listado['id'], pedido['id'])

    def test_corrigir_a_hora_com_a_reclamacao_ja_registrada_recalcula_e_nao_perde_o_registro(self):
        """A reclamação foi apresentada em 12/01/2027, dentro da janela das 20h10 (06 a 18/01). A hora corrigida para 18h10 estreita a
        janela para 03 a 13/01: 12/01 continua dentro; o registro fica e a etapa segue apresentada."""
        pedido = self.criar_pela_rota()
        com_reclamacao = self.evento_pela_rota(pedido, 'reclamacao', {'apresentada_em': '2027-01-12'})
        self.assertEqual(reclamacao(com_reclamacao)['situacao'], 'apresentada')
        corrigido = self.evento_pela_rota(com_reclamacao, 'correcao', {'corrige': 1, 'motivo': 'A hora do comprovante era 18h10.',
                                                                      'dados': {'hora': '18:10'}})
        depois = reclamacao(corrigido)
        self.assertEqual((depois['abre'], depois['fecha'], depois['situacao']), ('2027-01-03', '2027-01-13', 'apresentada'))
        self.assertEqual([t for _, t in self.tempo(corrigido)], ['protocolo', 'reclamacao', 'correcao'])

    def test_corrigir_a_hora_para_depois_do_corte_adia_a_janela_da_reclamacao(self):
        """O caminho inverso: o comprovante dizia 18h10 e a hora certa era 20h10. O D0 vai de 04/12 para 07/12 e a janela, de
        03 a 13/01 para 06 a 18/01/2027."""
        pedido = self.criar_pela_rota(hora='18:10')
        self.assertEqual((reclamacao(pedido)['abre'], reclamacao(pedido)['fecha']), ('2027-01-03', '2027-01-13'))
        corrigido = self.evento_pela_rota(pedido, 'correcao', {'corrige': 1, 'motivo': 'A hora certa era 20h10.', 'dados': {'hora': '20:10'}})
        self.assertEqual((reclamacao(corrigido)['abre'], reclamacao(corrigido)['fecha']), ('2027-01-06', '2027-01-18'))

    def test_a_marca_de_pedido_reencaminhado_nunca_vem_da_pessoa(self):
        """N8 da Coruja: quem manda ``reencaminhado`` no corpo escaparia do corte das 19h (a hora deixaria de ser pedida). A marca só
        nasce do reencaminhamento registrado: a rota recusa o campo, e o protocolo sem hora segue pedindo a hora."""
        sem_hora = {k: v for k, v in self.corpo_do_protocolo().items() if k != 'hora'}
        self.erro(self.rota, 'informe a hora', 'lai-criar', sem_hora)
        for campo, valor in (('reencaminhado', True), ('veio_de', {'pedido': 'L' + 'a' * 32, 'orgao': 'X', 'sem_hora': True}),
                             ('sem_hora', True)):
            with self.subTest(campo=campo):
                self.erro(self.rota, 'Campos inválidos', 'lai-criar', {**sem_hora, campo: valor})
                self.erro(self.rota, 'Campos inválidos', 'lai-criar', {**self.corpo_do_protocolo(), campo: valor})
                self.erro(self.rota, 'Campos inválidos', 'lai-calcular', {'caso': CASO, **FEDERAL, 'data': '2026-12-04', campo: valor})
        self.assertEqual(self.rota('lai-listar', {'caso': CASO})['pedidos'], [], 'nenhuma tentativa gravou pedido')
        pedido = self.criar_pela_rota()
        for dados in ({'corrige': 1, 'motivo': 'x', 'dados': {'reencaminhado': True}},
                      {'corrige': 1, 'motivo': 'x', 'dados': {'veio_de': {'sem_hora': True}}},
                      {'corrige': 1, 'motivo': 'x', 'dados': {'hora': None}}):
            with self.subTest(dados=dados):
                with self.assertRaises(ValueError):
                    self.evento_pela_rota(pedido, 'correcao', dados)
        # O pedido criado pela pessoa conta o corte: 20h10 passa das 19h e o D0 é 07/12.
        self.assertEqual(pedido['prazos_calculados'][0]['como_contado']['data_base'], '2026-12-07')


class MatrizPelaSessaoTest(cenario.DuasRedacoes):
    """As seis rotas pela sessão de cada papel, no servidor das duas redações: o que cada um lê, grava ou recebe de recusa."""

    PERFIS_E_PREVIA = (('lai-perfis', {}), ('lai-calcular', {**FEDERAL, 'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo'}))

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.patch_hoje = patch.object(lai, 'hoje_no_sistema', return_value=HOJE)
        cls.patch_hoje.start()
        cls.addClassCleanup(cls.patch_hoje.stop)

    def corpo(self, caso, **mudancas):
        cartao = diligencias.salvar(self.root, {
            'caso': caso, 'requisicao_id': rid(), 'autor': 'Rita Reporter', 'origem': None, 'acao': 'Pedir o contrato do transporte escolar',
            'responsavel': 'Rita Reporter', 'prazo': None, 'tipo': 'pedido_lai', 'destinatario': ORGAO}, 'criar',
            {'id': self.ids['reporter'], 'nome': 'Rita Reporter'})
        return {'caso': caso, 'requisicao_id': rid(), 'diligencia_id': cartao['id'], **FEDERAL, 'orgao': ORGAO, 'data': '2026-12-04',
                'hora': '20:10', 'fuso': 'America/Sao_Paulo', 'canal': 'falabr', 'identidade_preservada': False, **mudancas}

    def test_quem_le_a_apuracao_le_os_perfis_a_previa_a_lista_e_o_detalhe(self):
        criado = self.post('reporter', 'lai-criar', self.corpo('alpha'))
        self.assertEqual(criado[0], 200, criado[2][:300])
        pedido = criado[1]
        for quem in ('dono', 'editor', 'reporter', 'leitor'):
            with self.subTest(quem=quem):
                for operacao, extra in self.PERFIS_E_PREVIA:
                    self.assertEqual(self.post(quem, operacao, {'caso': 'alpha', **extra})[0], 200, f'{quem} {operacao}')
                lista = self.post(quem, 'lai-listar', {'caso': 'alpha'})
                self.assertEqual(lista[0], 200, lista[2][:200])
                self.assertIn(pedido['id'], [p['id'] for p in lista[1]['pedidos']])
                detalhe = self.post(quem, 'lai-detalhe', {'caso': 'alpha', 'id': pedido['id']})
                self.assertEqual((detalhe[0], detalhe[1]['id']), (200, pedido['id']), detalhe[2][:200])
                self.sem_sentinela(detalhe[2], quem)

    def test_so_quem_trabalha_registra_e_o_leitor_e_o_convidado_ficam_de_fora(self):
        corpo = self.corpo('alpha')
        antes = self.retrato()
        for quem in ('leitor', 'convidado'):
            with self.subTest(quem=quem):
                recusa = self.post(quem, 'lai-criar', corpo)
                self.assertEqual(recusa[0], 403, recusa[2][:200])
                self.assertEqual(self.post(quem, 'lai-evento', {'caso': 'alpha', 'id': 'L' + 'a' * 32, 'requisicao_id': rid(),
                                                                'tipo': 'resposta', 'dados': {}})[0], 403)
        self.assertEqual(self.retrato(), antes, 'uma recusa mexeu nos dados')
        for quem in ('dono', 'editor', 'reporter'):
            with self.subTest(quem=quem, ok='criar'):
                criado = self.post(quem, 'lai-criar', self.corpo('alpha'))
                self.assertEqual(criado[0], 200, criado[2][:300])
                self.assertEqual(criado[1]['registrado_por'], {'dono': 'Dona Alfa', 'editor': 'Edu Editor', 'reporter': 'Rita Reporter'}[quem])

    def test_o_convidado_nao_alcanca_nenhuma_das_seis(self):
        for operacao in rotas_lai.OPERACOES:
            with self.subTest(operacao=operacao):
                recusa = self.post('convidado', operacao, {'caso': 'alpha', 'id': 'L' + 'a' * 32})
                self.assertEqual(recusa[0], 403, recusa[2][:200])

    def test_o_papel_que_alcanca_a_operacao_ainda_precisa_de_participar_da_apuracao(self):
        referencia = self.post('editor', 'lai-listar', {'caso': 'apuracao_' + 'e' * 32})
        self.assertEqual(referencia[0], 404)
        for quem, caso in (('editor', 'gama'), ('leitor', 'gama'), ('reporter', 'delta'), ('dono', 'beta')):
            for operacao, extra in (*self.PERFIS_E_PREVIA, ('lai-listar', {}), ('lai-detalhe', {'id': 'L' + 'a' * 32})):
                with self.subTest(quem=quem, caso=caso, operacao=operacao):
                    resposta = self.post(quem, operacao, {'caso': caso, **extra})
                    self.assertEqual((resposta[0], resposta[2]), (referencia[0], referencia[2]))
        # Nem o perfil nem a prévia (que não abrem a apuração) saem para quem não a alcança.

    def test_a_outra_redacao_nao_ve_o_pedido_de_alfa_nem_pelo_id(self):
        pedido = self.post('reporter', 'lai-criar', self.corpo('alpha'))[1]
        self.assertEqual(self.post('dono_b', 'lai-listar', {'caso': 'beta'})[1]['pedidos'], [])
        referencia = self.post('dono_b', 'lai-detalhe', {'caso': 'beta', 'id': 'L' + 'e' * 32})
        real = self.post('dono_b', 'lai-detalhe', {'caso': 'beta', 'id': pedido['id']})
        self.assertEqual((real[0], real[2]), (referencia[0], referencia[2]))
        self.assertGreaterEqual(real[0], 400)
        self.assertNotIn(ORGAO, real[2].decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
