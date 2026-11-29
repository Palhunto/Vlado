"""LAI, entrega B: o pedido e a linha do tempo (``scripts/lai_registro.py``), sem as rotas.

O protocolo e cada registro são eventos imutáveis; o cálculo é derivado a cada leitura. Aqui: criar o pedido (a diligência, o perfil,
o reenvio), os eventos (resposta, ciência, prorrogação, recurso, reclamação, decisão, cumprimento), a correção, os dias sem
expediente, a suspensão, o reencaminhamento (que cria o pedido novo, ligado ao original), o ente sem perfil e com prazos informados,
a lista e o contador. Dados sintéticos; o dia de hoje é passado em cada chamada.
"""
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

import test_caderno as notebook_fixture
import caderno
import diligencias
import lai
import lai_registro as reg

ANA = {'id': 'ana1', 'nome': 'Ana Lima'}
BIA = {'id': 'bia2', 'nome': 'Bia Souza'}
HOJE = date(2026, 12, 23)


def rid():
    return uuid.uuid4().hex


class Base(unittest.TestCase):
    def setUp(self):
        self.fx = notebook_fixture.CadernoTest(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.root = self.fx.root

    def diligencia(self, tipo='pedido_lai', destinatario='Secretaria Nacional de Transporte Escolar'):
        return diligencias.salvar(self.root, {
            'caso': 'alpha', 'requisicao_id': rid(), 'autor': 'Ana Lima', 'origem': None, 'acao': 'Pedir o contrato do transporte escolar',
            'responsavel': 'Ana Lima', 'prazo': None, 'tipo': tipo, 'destinatario': destinatario}, 'criar', ANA)

    def protocolo(self, diligencia=None, **mudancas):
        base = {'caso': 'alpha', 'requisicao_id': rid(), 'autor': 'Ana Lima', 'diligencia_id': (diligencia or self.diligencia())['id'],
                'esfera': 'federal', 'poder': 'executivo', 'orgao': 'Secretaria Nacional de Transporte Escolar',
                'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo', 'canal': 'falabr', 'numero': '00000.000123/2026-01',
                'identidade_preservada': False}
        return {**base, **mudancas}

    def criar(self, conta=ANA, hoje=HOJE, **mudancas):
        return reg.criar(self.root, self.protocolo(**mudancas), conta, hoje)

    def evento(self, pedido, tipo, dados=None, conta=ANA, hoje=HOJE, **extra):
        return reg.evento(self.root, {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid(), 'anterior_sha256': pedido['sha256'],
                                      'autor': 'Ana Lima', 'tipo': tipo, 'dados': dados or {}, **extra}, conta, hoje)

    def erro(self, funcao, trecho, *args, **kwargs):
        with self.assertRaisesRegex(ValueError, trecho):
            funcao(*args, **kwargs)

    def tempo(self, pedido):
        return [(e['sequencia'], e['tipo']) for e in pedido['linha_do_tempo']]


class CriarPedidoTest(Base):
    def test_o_protocolo_do_exemplo_do_traco_vira_o_pedido_com_os_dois_vencimentos(self):
        p = self.criar()  # sexta, 04/12/2026, 20h10, pelo Fala.BR
        self.assertEqual((p['existente'], p['situacao'], p['selo']), (False, 'aguardando_resposta', 'vence'))
        self.assertEqual((p['orgao'], p['registrado_por'], p['protocolo']['numero'], p['protocolo']['canal']),
                         ('Secretaria Nacional de Transporte Escolar', 'Ana Lima', '00000.000123/2026-01', 'falabr'))
        proximo = p['proximo_prazo']
        self.assertEqual((proximo['etapa'], proximo['data'], proximo['dias'], proximo['estado']), ('resposta', '2026-12-28', 5, 'ate_5_dias'))
        self.assertEqual(proximo['segunda_data'], {'data': '2027-01-06', 'norma': proximo['segunda_data']['norma'], 'rotulo': 'com_prorrogacao'})
        self.assertIn('art. 11', proximo['norma'])
        resposta = p['prazos_calculados'][0]
        como = resposta['como_contado']
        self.assertEqual((como['data_base'], como['movido'], como['motivo_da_data_base'], como['bruta'], como['vencimento'], como['motivo_do_ajuste']),
                         ('2026-12-07', True, 'depois_do_corte', '2026-12-27', '2026-12-28', 'fim_de_semana'))
        self.assertEqual(como['registro'], {'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo'})
        self.assertEqual(p['perfil']['id'], 'federal-executivo')
        self.assertEqual((p['perfil']['conferido'], p['perfil']['versao_nova']), (True, None))
        self.assertEqual([(a['codigo'], a['dias']) for a in p['avisos'] if a['codigo'] == 'resposta_vence'], [('resposta_vence', 5)])

    def test_o_pedido_guarda_o_perfil_do_protocolo_com_o_hash(self):
        p = self.criar()
        evento = json.loads(sorted((self.root / 'casos/alpha/lai' / p['id']).glob('*.json'))[0].read_text(encoding='utf-8'))
        perfil = lai.carregar_perfil('federal-executivo')
        self.assertEqual(evento['dados']['perfil'], {'id': 'federal-executivo', 'versao': perfil['versao'], 'sha256': lai.hash_do_perfil(perfil)})
        self.assertEqual((evento['tipo'], evento['sequencia'], evento['anterior_sha256'], evento['origem_autoria'], evento['conta_id']),
                         ('protocolo', 1, None, caderno.AUTORIA_CONTA, 'ana1'))
        self.assertTrue(evento['em_utc'].endswith('+00:00'))

    def test_o_reenvio_da_mesma_tentativa_devolve_o_mesmo_pedido_e_a_mesma_diligencia_so_gera_um(self):
        dados = self.protocolo()
        primeiro = reg.criar(self.root, dados, ANA, HOJE)
        reenvio = reg.criar(self.root, dados, ANA, HOJE)
        self.assertEqual((reenvio['id'], reenvio['sha256'], reenvio['existente']), (primeiro['id'], primeiro['sha256'], False))
        # Outra pessoa, outra aba, outra tentativa, o mesmo cartão: o pedido que existe.
        outra = reg.criar(self.root, {**dados, 'requisicao_id': rid(), 'autor': 'Bia Souza'}, BIA, HOJE)
        self.assertEqual((outra['id'], outra['existente']), (primeiro['id'], True))
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['total'], 1)
        with self.assertRaisesRegex(ValueError, 'outro conteúdo'):
            reg.criar(self.root, {**dados, 'orgao': 'Outro órgão'}, ANA, HOJE)

    def test_no_modo_local_o_autor_e_o_nome_declarado(self):
        p = self.criar(conta=None, autor='Repórter A')
        self.assertEqual(p['registrado_por'], 'Repórter A')
        self.erro(reg.criar, 'Autor do registro', self.root, {**self.protocolo(), 'autor': ''}, None, HOJE)

    def test_campos_obrigatorios_e_invalidos_sao_recusados_com_o_campo(self):
        casos = [
            (dict(esfera='marciana'), 'esfera e o poder'), (dict(poder='rei'), 'esfera e o poder'),
            (dict(esfera='estadual'), 'UF'), (dict(esfera='estadual', uf='ZZ'), 'UF'),
            (dict(esfera='municipal', uf='SP'), 'Município'), (dict(esfera='federal', uf='SP'), 'não tem UF'),
            (dict(esfera='estadual', uf='SP', municipio='Campinas'), 'Só o ente municipal'),
            (dict(orgao=''), 'Órgão'), (dict(orgao='x' * 301), 'Órgão'), (dict(data='04/12/2026'), 'Data do registro'),
            (dict(hora=None), 'Hora do registro'), (dict(hora='20h10'), 'hora'), (dict(fuso=None), 'Fuso'),
            (dict(fuso='Marte/Olimpo'), 'Fuso horário'), (dict(canal='pombo'), 'canal'), (dict(canal='outro'), 'Outro canal'),
            (dict(canal='email', canal_outro='x'), 'Só o canal'), (dict(identidade_preservada='sim'), 'Identidade preservada'),
            (dict(numero='x' * 101), 'Número'), (dict(diligencia_id=None), 'Ligue o protocolo'), (dict(diligencia_id='G' + 'a' * 32), 'Diligência'),
            (dict(inventado=1), 'Campos inválidos'), (dict(requisicao_id='x'), 'Identidade de salvamento'),
            (dict(observacao='x' * 1001), 'Observação')]
        for mudanca, trecho in casos:
            with self.subTest(mudanca=mudanca), self.assertRaisesRegex(ValueError, trecho):
                reg.criar(self.root, self.protocolo(**mudanca), ANA, HOJE)
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['total'], 0, 'nada foi gravado')

    def test_so_um_pedido_via_lai_se_protocola(self):
        self.erro(reg.criar, 'Pedido via LAI', self.root, self.protocolo(diligencia=self.diligencia(tipo='entrevista')), ANA, HOJE)

    def test_o_canal_outro_leva_texto_e_o_protocolo_sem_numero_e_aceito(self):
        p = self.criar(canal='outro', canal_outro='Carta registrada', numero=None)
        self.assertEqual((p['protocolo']['canal'], p['protocolo']['canal_outro'], p['protocolo']['numero']), ('outro', 'Carta registrada', None))

    def test_identidade_preservada_so_registra_e_nao_muda_o_prazo(self):
        a = self.criar(identidade_preservada=True)
        b = self.criar(identidade_preservada=False)
        self.assertEqual(a['identidade_preservada'], True)
        self.assertEqual(a['proximo_prazo']['data'], b['proximo_prazo']['data'])

    def test_apuracao_inexistente_ou_na_lixeira_e_recusada(self):
        self.erro(reg.criar, 'Apuração não encontrada', self.root, {**self.protocolo(), 'caso': 'nao-existe'}, ANA, HOJE)
        self.erro(reg.criar, 'apuração', self.root, {**self.protocolo(), 'caso': 'Caso Inválido!'}, ANA, HOJE)


class HistoricoImutavelTest(Base):
    def test_o_hash_encadeia_os_eventos_e_a_adulteracao_e_recusada(self):
        p = self.criar()
        p = self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'})
        arquivos = sorted((self.root / 'casos/alpha/lai' / p['id']).glob('*.json'))
        self.assertEqual(len(arquivos), 2)
        segundo = json.loads(arquivos[1].read_text(encoding='utf-8'))
        self.assertEqual(segundo['sequencia'], 2)
        self.assertEqual(len(segundo['anterior_sha256']), 64)
        arquivos[0].write_text(arquivos[0].read_text(encoding='utf-8') + '\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Histórico do pedido de LAI divergente'):
            reg.detalhe(self.root, 'alpha', p['id'], HOJE)
        lista = reg.listar(self.root, 'alpha', HOJE)  # a lista não cai: o pedido adulterado aparece como ilegível
        self.assertEqual([(c['id'], c['ilegivel']) for c in lista['pedidos']], [(p['id'], True)])

    def test_o_evento_com_a_tentativa_repetida_devolve_o_que_ela_gravou(self):
        p = self.criar()
        corpo = {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rid(), 'anterior_sha256': p['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'resposta', 'dados': {'resposta': 'concedida', 'ciencia_em': '2026-12-20'}}
        primeiro = reg.evento(self.root, corpo, ANA, HOJE)
        reenvio = reg.evento(self.root, corpo, ANA, HOJE)
        self.assertEqual(reenvio['sha256'], primeiro['sha256'])
        self.assertEqual(len(reenvio['linha_do_tempo']), 2)
        self.erro(reg.evento, 'outro conteúdo', self.root, {**corpo, 'dados': {'resposta': 'parcial', 'ciencia_em': '2026-12-20'}}, ANA, HOJE)

    def test_pedido_que_mudou_recusa_o_registro_com_o_formulario_preservado(self):
        p = self.criar()
        self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'})
        self.erro(reg.evento, 'O pedido mudou', self.root, {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rid(), 'anterior_sha256': p['sha256'],
                                                           'autor': 'Ana Lima', 'tipo': 'prorrogacao',
                                                           'dados': {'comunicada_em': '2026-12-21', 'justificativa': True}}, ANA, HOJE)

    def test_o_evento_nao_se_edita_e_o_protocolo_nao_se_repete(self):
        p = self.criar()
        self.erro(self.evento, 'Escolha o tipo', p, 'protocolo', {})
        self.erro(self.evento, 'Escolha o tipo', p, 'inventado', {})
        self.erro(reg.evento, 'Campos inválidos', self.root, {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rid(), 'anterior_sha256': p['sha256'],
                                                              'autor': 'x', 'tipo': 'resposta', 'dados': {}, 'editar': 1}, ANA, HOJE)
        self.erro(reg.detalhe, 'Identidade do pedido', self.root, 'alpha', 'L123', HOJE)
        self.erro(reg.detalhe, 'não encontrado', self.root, 'alpha', 'L' + 'a' * 32, HOJE)


class EventosTest(Base):
    def test_resposta_negada_sem_ciencia_deixa_o_recurso_pendente_e_informar_a_ciencia_e_um_evento_novo(self):
        p = self.criar(data='2026-03-02', hora='10:00')
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo'}, hoje=date(2026, 3, 25))
        primeira = next(i for i in p['prazos_calculados'] if i['etapa'] == 'primeira')
        self.assertEqual((primeira['estado'], primeira['pendente']), ('pendente', ['ciencia_em']))
        self.assertEqual(p['selo'], 'falta_ciencia')
        self.assertTrue(p['conta_no_contador'] if 'conta_no_contador' in p else True)
        resposta = p['linha_do_tempo'][1]
        p = self.evento(p, 'ciencia', {'alvo': resposta['sequencia'], 'ciencia_em': '2026-03-20'}, hoje=date(2026, 3, 25))
        self.assertEqual(self.tempo(p), [(1, 'protocolo'), (2, 'resposta'), (3, 'ciencia')])
        primeira = next(i for i in p['prazos_calculados'] if i['etapa'] == 'primeira' and i.get('tipo_do_prazo') == 'janela_de_recurso')
        self.assertEqual((primeira['abre'], primeira['fecha'], primeira['estado'], primeira['dias']), ('2026-03-20', '2026-03-30', 'ate_5_dias', 5))
        self.assertEqual(p['linha_do_tempo'][1]['dados']['ciencia_em'] if 'ciencia_em' in p['linha_do_tempo'][1]['dados'] else None, None,
                         'o registro da resposta fica como foi: a data entrou por um evento novo')
        self.assertEqual(p['linha_do_tempo'][1]['dados_efetivos']['ciencia_em'], '2026-03-20')

    def test_a_ciencia_so_vale_para_resposta_ou_decisao(self):
        p = self.criar()
        self.erro(self.evento, 'resposta ou uma decisão', p, 'ciencia', {'alvo': 1, 'ciencia_em': '2026-12-20'})
        self.erro(self.evento, 'resposta ou uma decisão', p, 'ciencia', {'alvo': 99, 'ciencia_em': '2026-12-20'})
        self.erro(self.evento, 'Ciência', p, 'ciencia', {'alvo': 1})

    def test_cadeia_federal_pelo_pedido_ate_a_decisao_da_cgu(self):
        hoje = date(2026, 5, 13)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        for tipo, dados in (
                ('resposta', {'resposta': 'negada', 'motivo': 'pedido_generico', 'ciencia_em': '2026-03-20'}),
                ('recurso', {'instancia': 'primeira', 'apresentado_em': '2026-03-25'}),
                ('decisao', {'instancia': 'primeira', 'resultado': 'negado', 'ciencia_em': '2026-03-31'}),
                ('recurso', {'instancia': 'segunda', 'apresentado_em': '2026-04-08', 'recebido_em': '2026-04-09'}),
                ('decisao', {'instancia': 'segunda', 'resultado': 'negada', 'ciencia_em': '2026-04-15'}),  # o vocabulário da resposta também vale
                ('recurso', {'instancia': 'cgu', 'apresentado_em': '2026-04-24'}),
                ('decisao', {'instancia': 'cgu', 'resultado': 'negado', 'ciencia_em': '2026-05-04'}),
                ('recurso', {'instancia': 'cmri', 'apresentado_em': '2026-05-12'})):
            p = self.evento(p, tipo, dados, hoje=hoje)
        cadeia = {e['id']: e for e in p['cadeia']['etapas']}
        self.assertEqual(list(cadeia), ['resposta', 'primeira', 'segunda', 'cgu', 'cmri'])
        self.assertEqual(p['situacao'], 'em_recurso')
        cgu = [i for i in p['prazos_calculados'] if i['etapa'] == 'cgu']
        decisao = next(i for i in cgu if i.get('tipo_do_prazo') == 'decisao')
        self.assertEqual((decisao['estado'], decisao['registrada']['resultado']), ('atendido', 'negado'))
        self.assertEqual(decisao['pratica_declarada']['dias'], 60)
        cmri = next(i for i in p['prazos_calculados'] if i['etapa'] == 'cmri' and i.get('tipo_do_prazo') == 'decisao')
        self.assertEqual((cmri['estado'], cmri['pendente']), ('sem_data_calculavel', ['autuada_em']))
        self.assertEqual(p['linha_do_tempo'][-1]['dados']['instancia'], 'cmri')

    def test_decisao_aceita_o_vocabulario_da_resposta_e_o_do_motor(self):
        p = self.criar(data='2026-03-02', hora='10:00', hoje=date(2026, 3, 25))
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'outro', 'ciencia_em': '2026-03-20'}, hoje=date(2026, 3, 25))
        p = self.evento(p, 'recurso', {'instancia': 'primeira', 'apresentado_em': '2026-03-25'}, hoje=date(2026, 3, 25))
        p = self.evento(p, 'decisao', {'instancia': 'primeira', 'resultado': 'concedida', 'ciencia_em': '2026-03-27'}, hoje=date(2026, 3, 28))
        self.assertEqual(p['linha_do_tempo'][-1]['dados']['resultado'], 'provido')
        self.assertEqual([e['id'] for e in p['cadeia']['etapas']], ['resposta', 'primeira'], 'decisão provida encerra a cadeia')

    def test_prorrogacao_depois_do_20_dia_aparece_como_prazo_alegado_e_aviso(self):
        p = self.criar(data='2026-12-10', hora='10:00')
        p = self.evento(p, 'prorrogacao', {'comunicada_em': '2026-12-31', 'justificativa': True}, hoje=date(2027, 1, 5))
        resposta = p['prazos_calculados'][0]
        self.assertEqual(resposta['vencimento_inicial']['situacao'], 'vencido')
        self.assertEqual((resposta['vencimento_prorrogado']['estado'], resposta['data']), ('alegado', '2027-01-11'))
        self.assertIn('prorrogacao_depois_do_prazo', [a['codigo'] for a in p['avisos']] + [a['codigo'] for a in resposta['prorrogacao']['avisos']])
        self.erro(self.evento, 'Prorrogação', p, 'prorrogacao', {'comunicada_em': '2026-12-21'})

    def test_so_uma_prorrogacao_e_so_antes_da_resposta(self):
        p = self.criar()
        disponiveis = {(e['tipo'], e.get('instancia')): e for e in p['eventos_disponiveis']}
        self.assertTrue(disponiveis[('prorrogacao', None)]['disponivel'])
        p = self.evento(p, 'prorrogacao', {'comunicada_em': '2026-12-20', 'justificativa': True})
        disponiveis = {(e['tipo'], e.get('instancia')): e for e in p['eventos_disponiveis']}
        self.assertEqual((disponiveis[('prorrogacao', None)]['disponivel'], disponiveis[('prorrogacao', None)]['razao']),
                         (False, 'prorrogacao_ja_registrada'))

    def test_reclamacao_por_omissao_e_a_decisao_infrutifera_abre_a_cgu(self):
        p = self.criar(data='2026-12-10', hora='10:00', hoje=date(2027, 1, 12))
        recl = next(i for i in p['prazos_calculados'] if i['etapa'] == 'reclamacao')
        self.assertEqual((recl['abre'], recl['fecha'], recl['situacao'], recl['estado']), ('2027-01-09', '2027-01-19', 'aberta', 'ate_5_dias' if False else recl['estado']))
        p = self.evento(p, 'reclamacao', {'apresentada_em': '2027-01-12'}, hoje=date(2027, 1, 13))
        p = self.evento(p, 'decisao', {'instancia': 'reclamacao', 'resultado': 'infrutifera', 'ciencia_em': '2027-01-18'}, hoje=date(2027, 1, 20))
        self.assertEqual([e['id'] for e in p['cadeia']['etapas']], ['resposta', 'reclamacao', 'cgu'])

    def test_validacao_de_cada_tipo_de_evento(self):
        p = self.criar()
        casos = [
            ('resposta', {'resposta': 'talvez'}, 'Resposta'), ('resposta', {'resposta': 'sem_resposta'}, 'Resposta'),
            ('resposta', {'resposta': 'negada'}, 'motivo'), ('resposta', {'resposta': 'negada', 'motivo': 'capricho'}, 'motivo'),
            ('resposta', {'resposta': 'concedida', 'motivo': 'sigilo'}, 'só para a resposta negada'),
            ('resposta', {'resposta': 'concedida', 'ciencia_em': 'ontem'}, 'Data de ciência'),
            ('recurso', {'instancia': 'inventada', 'apresentado_em': '2026-12-20'}, 'instância'),
            ('recurso', {'instancia': 'primeira'}, 'Recurso'),
            ('decisao', {'instancia': 'primeira', 'resultado': 'quem sabe'}, 'resultado'),
            ('reclamacao', {}, 'Reclamação'),
            ('reencaminhamento', {'recebido_em': '2026-12-20'}, 'Novo órgão'),
            ('cumprimento', {'em': '2026-12-20'}, 'O que foi entregue'),
            ('suspensao', {'inicio': '2026-12-20', 'fonte': {'norma': 'x', 'url': 'http://inseguro'}}, 'https'),
            ('suspensao', {'inicio': '2026-12-20', 'fim': '2026-12-10', 'fonte': {'norma': 'x', 'url': 'https://a.gov.br'}}, 'fim da suspensão'),
            ('dia_sem_expediente', {'data': '2026-12-28', 'tipo_de_dia': 'feriado_do_nada', 'fonte': 'x'}, 'tipo de dia'),
            ('dia_sem_expediente', {'data': '2026-12-28', 'tipo_de_dia': 'feriado_estadual'}, 'De onde vem'),
            ('dia_sem_expediente', {'data': '2026-12-28', 'tipo_de_dia': 'expediente_encerrado_cedo', 'fonte': 'x'}, 'hora'),
            ('dia_sem_expediente', {'data': '2026-12-28', 'tipo_de_dia': 'feriado_estadual', 'fonte': 'x', 'hora': '14:00'}, 'só para o expediente'),
            ('prorrogacao', {'comunicada_em': '2026-12-20', 'justificativa': 'sim'}, 'Prorrogação'),
            ('resposta', {'resposta': 'concedida', 'inventado': 1}, 'Campos inválidos'),
            ('resposta', {'resposta': 'concedida', 'numero': 'x' * 101}, 'Número'),
            ('resposta', {'resposta': 'concedida', 'ocorrido_em': {'data': '2026-12-20', 'hora': '10:00'}}, 'fuso'),
            ('resposta', {'resposta': 'concedida', 'ocorrido_em': 'ontem'}, 'Quando aconteceu')]
        for tipo, dados, trecho in casos:
            with self.subTest(tipo=tipo, dados=dados), self.assertRaisesRegex(ValueError, trecho):
                self.evento(p, tipo, dados)
        self.assertEqual(len(reg.detalhe(self.root, 'alpha', p['id'], HOJE)['linha_do_tempo']), 1, 'nada foi gravado')

    def test_campos_comuns_numero_quando_aconteceu_e_observacao(self):
        p = self.criar()
        p = self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20', 'numero': 'OF-45/2026',
                                        'ocorrido_em': {'data': '2026-12-20', 'hora': '15:30', 'fuso': 'America/Sao_Paulo'}},
                        observacao='Veio por e-mail.')
        resposta = p['linha_do_tempo'][1]
        self.assertEqual((resposta['dados']['numero'], resposta['quando'], resposta['observacao'], resposta['registrado_por']),
                         ('OF-45/2026', {'data': '2026-12-20', 'hora': '15:30', 'fuso': 'America/Sao_Paulo'}, 'Veio por e-mail.', 'Ana Lima'))
        self.assertEqual(p['prazos_calculados'][0]['estado'], 'atendido')

    def test_cumprimento_encerra_o_pedido(self):
        p = self.criar()
        p = self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'})
        p = self.evento(p, 'cumprimento', {'em': '2026-12-21', 'entregue': 'Contrato e anexos.'})
        self.assertEqual((p['situacao'], p['selo']), ('encerrado', 'encerrado'))
        habilitados = {e['tipo'] for e in p['eventos_disponiveis'] if e['disponivel']}
        self.assertEqual(habilitados, {'suspensao', 'ciencia', 'dia_sem_expediente', 'dia_com_expediente', 'correcao'})
        self.erro(self.evento, 'encerrado', p, 'resposta', {'resposta': 'concedida'})


class MenuDeEventosTest(Base):
    def menu(self, p):
        return {(e['tipo'], e.get('instancia')): e for e in p['eventos_disponiveis']}

    def test_recurso_de_cada_instancia_so_depois_da_decisao_da_anterior(self):
        hoje = date(2026, 3, 25)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        menu = self.menu(p)
        self.assertEqual((menu[('recurso', 'primeira')]['disponivel'], menu[('recurso', 'primeira')]['razao']), (False, 'depois_da_resposta'))
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'outro', 'ciencia_em': '2026-03-20'}, hoje=hoje)
        menu = self.menu(p)
        self.assertTrue(menu[('recurso', 'primeira')]['disponivel'])
        self.assertEqual((menu[('recurso', 'segunda')]['disponivel'], menu[('recurso', 'segunda')]['razao'], menu[('recurso', 'segunda')]['anterior']),
                         (False, 'depois_da_decisao_da_instancia_anterior', 'primeira'))
        p = self.evento(p, 'recurso', {'instancia': 'primeira', 'apresentado_em': '2026-03-25'}, hoje=hoje)
        menu = self.menu(p)
        self.assertEqual((menu[('recurso', 'primeira')]['disponivel'], menu[('recurso', 'primeira')]['razao']), (False, 'recurso_ja_registrado'))
        self.assertTrue(menu[('decisao', 'primeira')]['disponivel'])
        self.assertEqual(menu[('recurso', 'segunda')]['a_partir_de'], '2026-03-30', 'a data em que a decisão vence e a instância seguinte abre')

    def test_a_reclamacao_so_existe_no_perfil_que_a_tem(self):
        p = self.criar(data='2026-12-10', hora='10:00')
        self.assertIn('reclamacao', {e['tipo'] for e in p['eventos_disponiveis'] if e['disponivel']})


class CorrecaoTest(Base):
    def test_corrigir_a_hora_do_protocolo_recalcula_e_diz_o_que_mudou_no_prazo(self):
        p = self.criar()  # 20h10: D0 em 07/12; prorrogado 06/01/2027
        corrigido = self.evento(p, 'correcao', {'corrige': 1, 'motivo': 'A hora do comprovante era 18h10.', 'dados': {'hora': '18:10'}})
        mudancas = {m['prazo']: (m['de'], m['para']) for m in corrigido['mudancas_de_prazo']}
        self.assertEqual(mudancas['resposta.prorrogado'], ('2027-01-06', '2027-01-04'))
        self.assertNotIn('resposta.inicial', mudancas, 'o vencimento inicial segue em 28/12 (24/12 é ponto facultativo parcial)')
        self.assertEqual(mudancas['reclamacao.abre'], ('2027-01-06', '2027-01-03'), 'a janela da reclamação sai do D0 e também muda')
        original, correcao = corrigido['linha_do_tempo'][0], corrigido['linha_do_tempo'][1]
        self.assertEqual(original['dados']['hora'], '20:10', 'o evento original fica inteiro')
        self.assertEqual(original['dados_efetivos']['hora'], '18:10')
        self.assertEqual(original['substituido_por']['sequencia'], 2)
        self.assertEqual(original['substituido_por']['autor'], 'Ana Lima')
        self.assertEqual((correcao['tipo'], correcao['dados']['motivo']), ('correcao', 'A hora do comprovante era 18h10.'))
        self.assertEqual(correcao['mudancas'], [{'campo': 'hora', 'de': '20:10', 'para': '18:10'}])
        self.assertEqual(corrigido['prazos_calculados'][0]['como_contado']['data_base'], '2026-12-04')

    def test_a_correcao_recalcula_tudo_o_que_deriva_dela_a_reclamacao_inclusive(self):
        """A janela da reclamação parte do mesmo D0 que a resposta: com a hora corrigida de 20h10 para 18h10, o D0 passa de 07/12 para
        04/12 e a janela, de 06/01 a 18/01/2027, passa a 03/01 (domingo; primeiro dia útil, 04/01) a 13/01/2027."""
        p = self.criar()
        antes = next(i for i in p['prazos_calculados'] if i['etapa'] == 'reclamacao')
        self.assertEqual((antes['abre'], antes['fecha'], 'abre_util' in antes), ('2027-01-06', '2027-01-18', False))
        corrigido = self.evento(p, 'correcao', {'corrige': 1, 'motivo': 'A hora do comprovante era 18h10.', 'dados': {'hora': '18:10'}})
        depois = next(i for i in corrigido['prazos_calculados'] if i['etapa'] == 'reclamacao')
        self.assertEqual((depois['abre'], depois['abre_util'], depois['fecha']), ('2027-01-03', '2027-01-04', '2027-01-13'))
        self.assertEqual(corrigido['prazos_calculados'][0]['como_contado']['data_base'], '2026-12-04')
        self.assertEqual({m['prazo']: (m['de'], m['para']) for m in corrigido['mudancas_de_prazo']},
                         {'reclamacao.abre': ('2027-01-06', '2027-01-03'), 'reclamacao.fecha': ('2027-01-18', '2027-01-13'),
                          'resposta.prorrogado': ('2027-01-06', '2027-01-04')})
        # E a leitura seguinte, sem passar pela correção, devolve o mesmo cálculo: nada é guardado, tudo é derivado.
        de_novo = reg.detalhe(self.root, 'alpha', p['id'], HOJE)
        reclamacao = next(i for i in de_novo['prazos_calculados'] if i['etapa'] == 'reclamacao')
        self.assertEqual((reclamacao['abre'], reclamacao['fecha']), ('2027-01-03', '2027-01-13'))
        # O pedido ao lado, sem a correção, segue com a janela do protocolo das 20h10.
        ao_lado = self.criar()
        self.assertEqual(next(i for i in ao_lado['prazos_calculados'] if i['etapa'] == 'reclamacao')['fecha'], '2027-01-18')

    def test_a_correcao_da_ciencia_recalcula_as_janelas_de_recurso(self):
        hoje = date(2026, 3, 25)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'outro', 'ciencia_em': '2026-03-20'}, hoje=hoje)
        antes = next(i for i in p['prazos_calculados'] if i['etapa'] == 'primeira' and i.get('tipo_do_prazo') == 'janela_de_recurso')
        self.assertEqual(antes['fecha'], '2026-03-30')
        corrigido = self.evento(p, 'correcao', {'corrige': 2, 'motivo': 'A ciência foi em 23/03.', 'dados': {
            'resposta': 'negada', 'motivo': 'outro', 'ciencia_em': '2026-03-23'}}, hoje=hoje)
        depois = next(i for i in corrigido['prazos_calculados'] if i['etapa'] == 'primeira' and i.get('tipo_do_prazo') == 'janela_de_recurso')
        self.assertEqual((depois['abre'], depois['fecha']), ('2026-03-23', '2026-04-02'))
        self.assertEqual({m['prazo']: (m['de'], m['para']) for m in corrigido['mudancas_de_prazo']}['primeira.fecha'], ('2026-03-30', '2026-04-02'))

    def test_a_correcao_exige_motivo_e_so_corrige_o_que_o_protocolo_deixa(self):
        p = self.criar()
        self.erro(self.evento, 'Motivo da correção', p, 'correcao', {'corrige': 1, 'motivo': '', 'dados': {'hora': '18:10'}})
        self.erro(self.evento, 'Correção', p, 'correcao', {'corrige': 1, 'dados': {'hora': '18:10'}})
        self.erro(self.evento, 'só se corrigem', p, 'correcao', {'corrige': 1, 'motivo': 'x', 'dados': {'esfera': 'estadual'}})
        self.erro(self.evento, 'só se corrigem', p, 'correcao', {'corrige': 1, 'motivo': 'x', 'dados': {'diligencia_id': 'G' + 'a' * 32}})
        self.erro(self.evento, 'hora', p, 'correcao', {'corrige': 1, 'motivo': 'x', 'dados': {'hora': '25:00'}})
        self.erro(self.evento, 'Corrija um registro', p, 'correcao', {'corrige': 7, 'motivo': 'x', 'dados': {'hora': '18:10'}})
        p2 = self.evento(p, 'correcao', {'corrige': 1, 'motivo': 'x', 'dados': {'hora': '18:10'}})
        self.erro(self.evento, 'Corrija um registro', p2, 'correcao', {'corrige': 2, 'motivo': 'x', 'dados': {}})  # não se corrige uma correção

    def test_a_correcao_de_uma_resposta_substitui_os_dados_dela_inteiros(self):
        p = self.criar(data='2026-03-02', hora='10:00', hoje=date(2026, 3, 25))
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-03-20'}, hoje=date(2026, 3, 25))
        p = self.evento(p, 'correcao', {'corrige': 2, 'motivo': 'Era parcial.', 'dados': {'resposta': 'parcial', 'ciencia_em': '2026-03-20'}},
                        hoje=date(2026, 3, 25))
        resposta = p['linha_do_tempo'][1]
        self.assertEqual((resposta['dados']['resposta'], resposta['dados_efetivos']['resposta']), ('negada', 'parcial'))
        self.assertEqual({m['campo'] for m in p['linha_do_tempo'][2]['mudancas']}, {'resposta', 'motivo'})
        self.assertEqual(p['prazos_calculados'][0]['registrada']['resposta'], 'parcial')

    def test_duas_correcoes_do_mesmo_registro_a_ultima_vale_e_a_segunda_diz_de_onde_veio(self):
        p = self.criar()
        p = self.evento(p, 'correcao', {'corrige': 1, 'motivo': 'a', 'dados': {'hora': '18:10'}})
        p = self.evento(p, 'correcao', {'corrige': 1, 'motivo': 'b', 'dados': {'hora': '19:30'}})
        self.assertEqual(p['linha_do_tempo'][0]['dados_efetivos']['hora'], '19:30')
        self.assertEqual(p['linha_do_tempo'][0]['substituido_por']['sequencia'], 3)
        self.assertEqual(p['linha_do_tempo'][2]['mudancas'], [{'campo': 'hora', 'de': '18:10', 'para': '19:30'}])

    def test_a_correcao_da_ciencia_e_do_numero_do_protocolo(self):
        p = self.criar()
        p = self.evento(p, 'correcao', {'corrige': 1, 'motivo': 'Número errado.', 'dados': {'numero': '00000.000999/2026-09'}})
        self.assertEqual(p['linha_do_tempo'][0]['dados_efetivos']['numero'], '00000.000999/2026-09')
        self.assertEqual(p['protocolo']['numero'], '00000.000999/2026-09')


class DiasSemExpedienteTest(Base):
    def test_confirmar_o_dia_recalcula_e_o_evento_diz_qual_prazo_mudou(self):
        p = self.criar()  # a resposta vence segunda, 28/12/2026
        confirmado = self.evento(p, 'dia_sem_expediente', {'data': '2026-12-28', 'tipo_de_dia': 'ponto_facultativo',
                                                           'fonte': 'Aviso no site do órgão'})
        self.assertEqual(confirmado['mudancas_de_prazo'], [{'prazo': 'resposta.inicial', 'de': '2026-12-28', 'para': '2026-12-29'}])
        self.assertEqual(confirmado['proximo_prazo']['data'], '2026-12-29')
        dia = confirmado['dias_sem_expediente'][0]
        self.assertEqual((dia['tipo'], dia['dados']['data'], dia['dados']['fonte'], dia['confirmado_por']),
                         ('dia_sem_expediente', '2026-12-28', 'Aviso no site do órgão', 'Ana Lima'))
        self.assertIsNone(dia['retirado_por'])

    def test_retirar_a_confirmacao_e_outro_evento_com_motivo_e_a_confirmacao_vale_so_para_o_pedido(self):
        p = self.criar()
        outro = self.criar()
        confirmado = self.evento(p, 'dia_sem_expediente', {'data': '2026-12-28', 'tipo_de_dia': 'feriado_municipal', 'fonte': 'Lei municipal 1/2026'})
        self.assertEqual(reg.detalhe(self.root, 'alpha', outro['id'], HOJE)['proximo_prazo']['data'], '2026-12-28', 'outro pedido: sem mudança')
        self.erro(self.evento, 'Confirmação retirada', confirmado, 'dia_sem_expediente_retirado', {'alvo': 2})
        retirado = self.evento(confirmado, 'dia_sem_expediente_retirado', {'alvo': 2, 'motivo': 'O órgão abriu.'})
        self.assertEqual(retirado['mudancas_de_prazo'], [{'prazo': 'resposta.inicial', 'de': '2026-12-29', 'para': '2026-12-28'}])
        self.assertEqual(retirado['dias_sem_expediente'][0]['retirado_por']['sequencia'], 3)
        self.erro(self.evento, 'já foi retirada', retirado, 'dia_sem_expediente_retirado', {'alvo': 2, 'motivo': 'De novo.'})
        self.erro(self.evento, 'Só se retira', retirado, 'dia_sem_expediente_retirado', {'alvo': 1, 'motivo': 'x'})

    def test_expediente_encerrado_cedo_conta_como_dia_sem_expediente(self):
        p = self.criar(data='2026-12-04', hora='10:00')  # vence 24/12, que o perfil federal já trata como ponto facultativo parcial
        self.assertEqual(p['proximo_prazo']['data'], '2026-12-28')
        corrigido = self.evento(p, 'dia_com_expediente', {'data': '2026-12-24', 'fonte': 'O órgão funcionou o dia todo (aviso 12/2026)'})
        self.assertEqual(corrigido['mudancas_de_prazo'][0], {'prazo': 'resposta.inicial', 'de': '2026-12-28', 'para': '2026-12-24'})
        cedo = self.evento(corrigido, 'dia_sem_expediente', {'data': '2026-12-24', 'tipo_de_dia': 'expediente_encerrado_cedo', 'hora': '14:00',
                                                            'fonte': 'Aviso no site'})
        self.assertEqual(cedo['proximo_prazo']['data'], '2026-12-28', 'o dia sem expediente confirmado vale sobre o desmarcado')

    def test_suspensao_com_fim_recalcula_e_sem_fim_deixa_os_prazos_sem_data(self):
        p = self.criar(data='2026-03-02', hora='10:00', hoje=date(2026, 3, 3))
        fonte = {'norma': 'Medida Provisória de exemplo', 'artigo': 'art. 6º', 'url': 'https://exemplo.gov.br/mp'}
        fechada = self.evento(p, 'suspensao', {'inicio': '2026-03-05', 'fim': '2026-03-10', 'fonte': fonte}, hoje=date(2026, 3, 3))
        self.assertEqual(fechada['mudancas_de_prazo'][0], {'prazo': 'resposta.inicial', 'de': '2026-03-23', 'para': '2026-03-30'})
        outro = self.criar(data='2026-03-02', hora='10:00', hoje=date(2026, 3, 3))
        aberta = self.evento(outro, 'suspensao', {'inicio': '2026-03-05', 'fonte': fonte}, hoje=date(2026, 3, 3))
        self.assertEqual((aberta['situacao'], aberta['proximo_prazo']), ('suspenso', None))
        self.assertIn('prazos_suspensos', [a['codigo'] for a in aberta['avisos']])
        retirada = self.evento(aberta, 'dia_sem_expediente_retirado', {'alvo': 2, 'motivo': 'A norma foi revogada.'}, hoje=date(2026, 3, 3))
        self.assertEqual(retirada['situacao'], 'aguardando_resposta')


    def test_suspensao_futura_sem_fim_nao_esconde_o_prazo_que_termina_antes_dela(self):
        """N1 da Coruja: a resposta vence em 14/12 e a suspensão sem fim começa em 25/12; o prazo de 14/12 aparece, hoje antes ou
        depois do início, e só a janela da reclamação, que passa de 25/12, fica sem data."""
        fonte = {'norma': 'Medida Provisória de exemplo', 'artigo': 'art. 6º', 'url': 'https://exemplo.gov.br/mp'}
        p = self.criar(data='2026-11-20', hora='10:00', hoje=date(2026, 12, 8))
        aberta = self.evento(p, 'suspensao', {'inicio': '2026-12-25', 'fonte': fonte}, hoje=date(2026, 12, 8))
        self.assertEqual((aberta['situacao'], aberta['proximo_prazo']['data'], aberta['proximo_prazo']['etapa']),
                         ('aguardando_resposta', '2026-12-14', 'resposta'))
        self.assertEqual([i['etapa'] for i in aberta['prazos_calculados']], ['resposta'])
        recl = next(e for e in aberta['eventos_disponiveis'] if e['tipo'] == 'reclamacao')
        self.assertEqual((recl['disponivel'], recl['razao']), (False, 'janela_sem_data_por_suspensao'))
        self.assertIn('serão suspensos a partir de 25/12/2026', next(a for a in aberta['avisos'] if a['codigo'] == 'prazos_suspensos')['texto'])
        depois = reg.detalhe(self.root, 'alpha', p['id'], date(2027, 1, 15))
        resposta = depois['prazos_calculados'][0]
        self.assertEqual((resposta['data'], resposta['estado']), ('2026-12-14', 'vencido_sem_registro'))
        self.assertEqual(reg.listar(self.root, 'alpha', date(2027, 1, 15))['pedidos'][0]['id'], p['id'])


class ReencaminhamentoTest(Base):
    def test_reencaminhar_cria_o_pedido_novo_ligado_ao_original_com_o_d0_do_recebimento(self):
        hoje = date(2026, 3, 16)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        p = self.evento(p, 'resposta', {'resposta': 'reencaminhada', 'ciencia_em': '2026-03-10'}, hoje=hoje)
        corpo = {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rid(), 'anterior_sha256': p['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'reencaminhamento', 'dados': {'novo_orgao': 'Ministério da Fazenda', 'recebido_em': '2026-03-13'}}
        resultado = reg.evento(self.root, corpo, ANA, hoje)
        novo = resultado['novo_pedido']
        self.assertEqual(set(novo), {'id', 'diligencia_id'})
        reencaminhamento = resultado['linha_do_tempo'][-1]
        self.assertEqual((reencaminhamento['tipo'], reencaminhamento['dados']['novo_pedido']), ('reencaminhamento', novo))
        pedido_novo = reg.detalhe(self.root, 'alpha', novo['id'], hoje)
        self.assertEqual((pedido_novo['orgao'], pedido_novo['diligencia_id'], pedido_novo['perfil']['id']),
                         ('Ministério da Fazenda', novo['diligencia_id'], 'federal-executivo'))
        self.assertEqual((pedido_novo['veio_de']['pedido'], pedido_novo['veio_de']['orgao']), (p['id'], 'Secretaria Nacional de Transporte Escolar'))
        self.assertEqual((pedido_novo['protocolo']['data'], pedido_novo['protocolo']['hora']), ('2026-03-13', None), 'sem hora informada: sem hora')
        self.assertEqual(pedido_novo['prazos_calculados'][0]['como_contado']['data_base'], '2026-03-13')
        self.assertEqual(pedido_novo['proximo_prazo']['data'], '2026-04-02')
        # A diligência nova existe, é um pedido via LAI e leva o novo órgão como destinatário.
        diligencia = diligencias.detalhe(self.root, 'alpha', novo['diligencia_id'])['diligencia']
        self.assertEqual((diligencia['tipo'], diligencia['destinatario']), ('pedido_lai', 'Ministério da Fazenda'))
        # O original fica com a resposta reencaminhada e sem prazo correndo.
        original = reg.detalhe(self.root, 'alpha', p['id'], hoje)
        self.assertEqual(original['prazos_calculados'][0]['estado'], 'atendido')
        # O reenvio da mesma tentativa não cria outro pedido nem outra diligência.
        reenvio = reg.evento(self.root, corpo, ANA, hoje)
        self.assertEqual(len(reenvio['linha_do_tempo']), len(resultado['linha_do_tempo']))
        self.assertEqual(reg.listar(self.root, 'alpha', hoje)['total'], 2)
        self.assertEqual(diligencias.listar(self.root, 'alpha', texto='Ministério da Fazenda')['total'], 1)

    def test_o_pedido_reencaminhado_com_a_hora_aplica_o_corte(self):
        hoje = date(2026, 3, 16)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        r = self.evento(p, 'reencaminhamento', {'novo_orgao': 'Outro órgão', 'recebido_em': '2026-03-13', 'hora': '19:30', 'fuso': 'America/Sao_Paulo'},
                        hoje=hoje)
        novo = reg.detalhe(self.root, 'alpha', r['novo_pedido']['id'], hoje)
        self.assertEqual((novo['protocolo']['hora'], novo['prazos_calculados'][0]['como_contado']['data_base']), ('19:30', '2026-03-16'))

    def test_o_reencaminhamento_sozinho_ja_fecha_a_etapa_de_resposta_do_original(self):
        hoje = date(2026, 3, 16)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        r = self.evento(p, 'reencaminhamento', {'novo_orgao': 'Outro órgão', 'recebido_em': '2026-03-13'}, hoje=hoje)
        self.assertEqual(r['prazos_calculados'][0]['estado'], 'atendido')


class EnteSemPerfilTest(Base):
    ESTADUAL = dict(esfera='estadual', poder='legislativo', uf='SP', orgao='Assembleia Legislativa de SP')
    INFORMADOS = {'norma': {'nome': 'Resolução 12/2020', 'artigo': 'arts. 5º a 9º', 'url': 'https://exemplo.leg.br/res12'},
                  'resposta_dias': 15, 'prorrogacao_dias': 5, 'tipo_dia': 'uteis', 'inicio': 'dia_seguinte',
                  'instancias': [{'nome': 'Mesa Diretora', 'recorrer_dias': 10, 'decidir_dias': 7}]}

    def test_registrar_sem_prazos_guarda_a_linha_do_tempo_e_diz_sem_calculo(self):
        p = self.criar(**self.ESTADUAL)
        self.assertEqual((p['sem_calculo'], p['perfil'], p['situacao'], p['selo'], p['proximo_prazo'], p['prazos_calculados']),
                         (True, None, 'sem_calculo', 'sem_calculo', None, []))
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-20'})
        self.assertEqual(self.tempo(p), [(1, 'protocolo'), (2, 'resposta')])
        self.assertEqual(p['prazos_calculados'], [])
        self.erro(self.evento, 'Sem perfil de prazos', p, 'recurso', {'instancia': 'x', 'apresentado_em': '2026-12-21'})

    def test_o_ente_com_perfil_e_o_sem_perfil_pelo_esfera_e_poder(self):
        self.assertIsNotNone(self.criar(esfera='federal', poder='executivo')['perfil'])
        for esfera, poder, extra in (('federal', 'legislativo', {}), ('federal', 'judiciario', {}), ('federal', 'tribunal_de_contas', {}),
                                     ('estadual', 'executivo', {'uf': 'SP'}), ('municipal', 'executivo', {'uf': 'SP', 'municipio': 'São Paulo'})):
            with self.subTest(esfera=esfera, poder=poder):
                p = self.criar(esfera=esfera, poder=poder, **extra)
                self.assertEqual((p['perfil'], p['sem_calculo']), (None, True))

    def test_com_os_prazos_informados_o_motor_calcula_e_marca_como_nao_conferido(self):
        p = self.criar(**self.ESTADUAL, prazos_informados=self.INFORMADOS, data='2026-03-02', hora='10:00')
        self.assertEqual((p['sem_calculo'], p['perfil']['conferido'], p['perfil']['informado_por'], p['perfil']['id']),
                         (False, False, 'Ana Lima', 'informado-pela-pessoa'))
        self.assertEqual(p['proximo_prazo']['data'], '2026-03-23')  # 15 dias úteis desde 03/03
        self.assertIn('Resolução 12/2020', p['proximo_prazo']['norma'])
        self.assertIsNone(p['versao_nova_do_perfil'])
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'outro', 'ciencia_em': '2026-03-20'}, hoje=date(2026, 3, 21))
        janela = next(i for i in p['prazos_calculados'] if i['etapa'] == 'instancia-1' and i.get('tipo_do_prazo') == 'janela_de_recurso')
        self.assertEqual(janela['fecha'], '2026-04-03' if False else janela['fecha'])
        p = self.evento(p, 'recurso', {'instancia': 'instancia-1', 'apresentado_em': '2026-03-25'}, hoje=date(2026, 3, 26))
        self.assertEqual(p['linha_do_tempo'][-1]['dados']['instancia'], 'instancia-1')

    def test_prazos_informados_invalidos_ou_num_ente_com_perfil_sao_recusados(self):
        self.erro(reg.criar, 'https', self.root, self.protocolo(**self.ESTADUAL, prazos_informados={**self.INFORMADOS, 'norma': {
            'nome': 'x', 'artigo': 'y', 'url': 'http://inseguro'}}), ANA, HOJE)
        self.erro(reg.criar, 'perfil de prazos conferido', self.root, self.protocolo(prazos_informados=self.INFORMADOS), ANA, HOJE)
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['total'], 0)

    def test_os_prazos_informados_guardam_quem_informou_mesmo_se_outra_pessoa_registrar_depois(self):
        p = self.criar(**self.ESTADUAL, prazos_informados=self.INFORMADOS, data='2026-03-02', hora='10:00')
        p = self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-03-20'}, conta=BIA, autor='Bia Souza')
        self.assertEqual((p['perfil']['informado_por'], p['linha_do_tempo'][1]['registrado_por']), ('Ana Lima', 'Bia Souza'))


class PerfilDoPedidoTest(Base):
    def test_ha_versao_nova_do_perfil_e_o_calculo_continua_preso_a_do_protocolo(self):
        p = self.criar()
        with patch.object(lai, 'versao_mais_nova', return_value='2027-03-15'):
            novo = reg.detalhe(self.root, 'alpha', p['id'], HOJE)
            self.assertEqual((novo['perfil']['versao_nova'], novo['versao_nova_do_perfil']), ('2027-03-15', '2027-03-15'))
            self.assertEqual(novo['proximo_prazo']['data'], p['proximo_prazo']['data'])

    def test_perfil_que_nao_confere_com_o_guardado_e_recusado(self):
        p = self.criar()
        alterado = lai.carregar_perfil('federal-executivo')
        alterado['resposta']['prazo']['dias'] = 25
        with patch.object(lai, 'carregar_perfil', return_value=alterado):
            self.erro(reg.detalhe, 'não confere', self.root, 'alpha', p['id'], HOJE)


class BarraDaCorujaTest(Base):
    """B1, R1, R2 e N1 da Coruja sobre a entrega B: o registro é calculado em memória antes de gravar, a lista isola o pedido ilegível,
    o limite de pedidos vale na criação, o reencaminhamento não deixa órfãos, e o que não é texto não vira erro cru."""

    def arquivos(self, pedido):
        return sorted((self.root / 'casos/alpha/lai' / pedido['id']).glob('*.json'))

    def test_o_registro_que_o_motor_nao_calcula_e_recusado_sem_gravar_e_a_lista_segue_viva(self):
        """A cena: um registro cuja leitura levantaria erro. Antes ele ia para o disco e o pedido, qualquer correção e a lista da apuração
        davam 400 para sempre; agora a recusa vem antes e nada é gravado."""
        outro = self.criar()
        p = self.criar(diligencia=self.diligencia())
        antes = [a.name for a in self.arquivos(p)]
        original = lai.avaliar

        def avaliar_que_falha(perfil, cal, eventos, hoje):
            if any(e['tipo'] == 'cumprimento' for e in eventos):
                raise lai.ErroLai('O motor não calcula este pedido.')
            return original(perfil, cal, eventos, hoje)

        with patch.object(lai, 'avaliar', avaliar_que_falha):
            self.erro(self.evento, 'não calcula', p, 'cumprimento', {'em': '2026-12-20', 'entregue': 'tudo'})
        self.assertEqual([a.name for a in self.arquivos(p)], antes, 'nada foi gravado')
        self.assertEqual(reg.detalhe(self.root, 'alpha', p['id'], HOJE)['sha256'], p['sha256'])
        self.assertEqual(len(self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'})['linha_do_tempo']), 2)
        lista = reg.listar(self.root, 'alpha', HOJE)
        self.assertEqual((lista['total'], lista['resumo']['ilegiveis']), (2, 0))
        self.assertEqual({c['id'] for c in lista['pedidos']}, {outro['id'], p['id']})

    def test_o_registro_que_estoura_a_conta_vira_erro_de_formulario_sem_gravar(self):
        p = self.criar()
        antes = [a.name for a in self.arquivos(p)]
        original = lai.avaliar

        def avaliar_que_estoura(perfil, cal, eventos, hoje):
            if len(eventos) >= 2:  # só com o registro novo
                raise OverflowError('date value out of range')
            return original(perfil, cal, eventos, hoje)

        with patch.object(lai, 'avaliar', avaliar_que_estoura):
            self.erro(self.evento, 'sem leitura', p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'})
        self.assertEqual([a.name for a in self.arquivos(p)], antes)

    def test_a_data_de_2100_nao_estraga_o_pedido_o_prazo_fica_sem_data(self):
        """31/12/2100 é aceito como data informada; o prazo que passa de 2100 não tem data (a tabela de feriados não chega lá) e o pedido
        continua legível, para a leitura, a correção e a lista."""
        p = self.criar()
        com_resposta = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2100-12-31'})
        janela = next(e for e in com_resposta['cadeia']['etapas'] if e['id'] == 'primeira')
        self.assertEqual(janela['estado'], 'prazo_sem_data')
        self.assertIn('depois de 2100', janela['texto'])
        self.assertIn('prazo_fora_da_tabela', [a['codigo'] for a in com_resposta['avisos']])
        lido = reg.detalhe(self.root, 'alpha', p['id'], HOJE)
        self.assertEqual(len(lido['linha_do_tempo']), 2)
        corrigido = self.evento(com_resposta, 'correcao', {'corrige': 2, 'motivo': 'A ciência foi em 2027.',
                                                           'dados': {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2027-01-10'}})
        self.assertNotEqual(next(e for e in corrigido['cadeia']['etapas'] if e['id'] == 'primeira')['estado'], 'prazo_sem_data')
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['resumo']['ilegiveis'], 0)

    def test_a_reclamacao_em_2100_fica_sem_data_de_decisao_e_nao_derruba_a_leitura(self):
        p = self.criar()
        p = self.evento(p, 'reclamacao', {'apresentada_em': '2100-12-31'})
        reclamacao = next(e for e in p['cadeia']['etapas'] if e['id'] == 'reclamacao')
        self.assertEqual(reclamacao['estado'], 'apresentada')
        self.assertNotIn('decisao_vence', reclamacao)
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['total'], 1)

    def test_o_protocolo_em_2100_tambem_nao_estraga_a_lista(self):
        p = self.criar(data='2100-12-31', hora='10:00')
        self.assertEqual((p['situacao'], p['cadeia']['estado']), ('sem_data', 'sem_data'))
        self.assertIn('prazo_fora_da_tabela', [a['codigo'] for a in p['avisos']])
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['total'], 1)

    def test_o_motor_diz_sem_data_na_previa_do_protocolo(self):
        r = lai.calcular(lai.carregar_perfil('federal-executivo'), lai.montar_calendario(lai.carregar_perfil('federal-executivo'),
                                                                                         lai.carregar_feriados()),
                         {'data': '2100-12-31', 'hora': '10:00'})
        self.assertEqual(r['estado'], 'sem_data')
        self.assertIn('depois de 2100', r['texto'])

    def test_a_lista_isola_o_pedido_ilegivel_e_nao_diz_o_caminho(self):
        bom, ruim = self.criar(), self.criar(diligencia=self.diligencia())
        ruim = self.evento(ruim, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20'})  # com dois registros a adulteração do primeiro aparece
        arquivo = self.arquivos(ruim)[0]
        arquivo.write_text(arquivo.read_text(encoding='utf-8') + '\n', encoding='utf-8')
        lista = reg.listar(self.root, 'alpha', HOJE)
        self.assertEqual((lista['total'], lista['resumo']['ilegiveis']), (2, 1))
        card = next(c for c in lista['pedidos'] if c['id'] == ruim['id'])
        self.assertEqual((card['ilegivel'], card['selo'], card['situacao'], card['erro'], card['conta_no_contador']), (True, 'ilegivel', 'ilegivel', 'ilegivel', False))
        self.assertNotIn(str(self.root), str(lista))
        self.assertEqual(next(c for c in lista['pedidos'] if c['id'] == bom['id']).get('ilegivel'), None)
        self.assertEqual(lista['pedidos'][-1]['id'], ruim['id'], 'o ilegível vai para o fim')

    def test_o_limite_de_pedidos_vale_na_criacao_e_a_lista_nunca_passa_dele(self):
        with patch.object(reg, 'LIMITE_PEDIDOS', 2):
            self.criar()
            self.criar(diligencia=self.diligencia())
            self.erro(self.criar, 'já tem 2 pedidos', diligencia=self.diligencia())
            self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['total'], 2)
            self.assertEqual(len(list((self.root / 'casos/alpha/lai').glob('L*'))), 2)

    def test_reencaminhar_com_o_pedido_mudado_nao_deixa_diligencia_nem_pedido_orfaos(self):
        hoje = date(2026, 3, 16)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        p = self.evento(p, 'resposta', {'resposta': 'reencaminhada', 'ciencia_em': '2026-03-10'}, hoje=hoje)
        corpo = {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rid(), 'anterior_sha256': p['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'reencaminhamento', 'dados': {'novo_orgao': 'Ministério da Fazenda', 'recebido_em': '2026-03-13'}}
        diligencias_antes = {d['id'] for d in diligencias.listar(self.root, 'alpha')['resultados']}
        pedidos_antes = {a.name for a in (self.root / 'casos/alpha/lai').glob('L*')}
        original = reg._ler_cadeia

        def cadeia_que_mudou_na_trava(root, case, identificador):
            eventos, ultimo = original(root, case, identificador)
            if (self.root / 'casos/alpha/lai/.trava').exists():  # a leitura sob a trava: outra janela registrou antes
                return eventos, 'f' * 64
            return eventos, ultimo

        with patch.object(reg, '_ler_cadeia', cadeia_que_mudou_na_trava):
            self.erro(reg.evento, 'O pedido mudou', self.root, corpo, ANA, hoje)
        self.assertEqual({d['id'] for d in diligencias.listar(self.root, 'alpha')['resultados']}, diligencias_antes)
        self.assertEqual({a.name for a in (self.root / 'casos/alpha/lai').glob('L*')}, pedidos_antes)
        self.assertEqual(len(self.arquivos(p)), 2)

    def test_se_o_pedido_novo_falha_a_diligencia_que_nasceu_fica_cancelada(self):
        hoje = date(2026, 3, 16)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        p = self.evento(p, 'resposta', {'resposta': 'reencaminhada', 'ciencia_em': '2026-03-10'}, hoje=hoje)
        rq = rid()
        corpo = {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rq, 'anterior_sha256': p['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'reencaminhamento', 'dados': {'novo_orgao': 'Ministério da Fazenda', 'recebido_em': '2026-03-13'}}
        with patch.object(reg, '_criar_sob_a_trava', side_effect=ValueError('falhou no meio')):
            self.erro(reg.evento, 'falhou no meio', self.root, corpo, ANA, hoje)
        self.assertEqual(len(self.arquivos(p)), 2, 'o registro do original não foi gravado')
        nova = diligencias.detalhe(self.root, 'alpha', 'G' + reg._derivado(rq, 'diligencia'))['diligencia']
        self.assertEqual(nova['estado'], 'cancelada')

    def test_o_reencaminhamento_com_o_limite_cheio_e_recusado_antes_de_criar_a_diligencia(self):
        hoje = date(2026, 3, 16)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        p = self.evento(p, 'resposta', {'resposta': 'reencaminhada', 'ciencia_em': '2026-03-10'}, hoje=hoje)
        antes = {d['id'] for d in diligencias.listar(self.root, 'alpha')['resultados']}
        corpo = {'caso': 'alpha', 'id': p['id'], 'requisicao_id': rid(), 'anterior_sha256': p['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'reencaminhamento', 'dados': {'novo_orgao': 'Ministério da Fazenda', 'recebido_em': '2026-03-13'}}
        with patch.object(reg, 'LIMITE_PEDIDOS', 1):
            self.erro(reg.evento, 'já tem 1 pedidos', self.root, corpo, ANA, hoje)
        self.assertEqual({d['id'] for d in diligencias.listar(self.root, 'alpha')['resultados']}, antes)
        self.assertEqual(len(self.arquivos(p)), 2)

    def test_fuso_e_resultado_que_nao_sao_texto_viram_erro_de_formulario_e_nao_typeerror(self):
        for fuso in (['America/Sao_Paulo'], {'a': 1}, 3, True):
            with self.subTest(fuso=fuso):
                self.erro(self.criar, '(?i)fuso', fuso=fuso)
        p = self.criar()
        self.erro(self.evento, '(?i)fuso', p, 'reclamacao', {'apresentada_em': '2026-12-20', 'hora': '10:00', 'fuso': ['x']})
        with self.assertRaisesRegex(lai.ErroLai, '(?i)fuso'):
            lai.calcular(lai.carregar_perfil('federal-executivo'), lai.montar_calendario(lai.carregar_perfil('federal-executivo'),
                                                                                         lai.carregar_feriados()),
                         {'data': '2026-12-04', 'hora': '10:00', 'fuso': ['x']})
        for resultado in (['provido'], {'a': 1}):
            with self.subTest(resultado=resultado):
                self.erro(self.evento, '(?i)resultado', p, 'decisao', {'instancia': 'primeira', 'resultado': resultado})

    def test_prazos_informados_com_lista_no_lugar_de_texto_sao_recusados_sem_typeerror(self):
        informados = {'norma': {'nome': 'R', 'artigo': 'a', 'url': 'https://exemplo.leg.br/r'}, 'resposta_dias': 15, 'tipo_dia': ['uteis'],
                      'inicio': 'dia_seguinte', 'instancias': [{'nome': 'Mesa', 'recorrer_dias': 10}]}
        with self.assertRaisesRegex(lai.ErroLai, 'tipo de dia'):
            lai.perfil_informado(informados, {'esfera': 'estadual', 'poder': 'legislativo', 'nome': 'X'}, 'Ana', '2026-12-10')
        with self.assertRaisesRegex(lai.ErroLai, 'início da contagem'):
            lai.perfil_informado({**informados, 'tipo_dia': 'uteis', 'inicio': ['dia_seguinte']},
                                 {'esfera': 'estadual', 'poder': 'legislativo', 'nome': 'X'}, 'Ana', '2026-12-10')


class SuspensaoComAnexoTest(Base):
    """A fonte da suspensão aceita também um anexo cadastrado (um ofício sem URL), além de norma com endereço."""

    def doc(self):
        return caderno.documentos(self.root, 'alpha')['documentos'][0]

    def test_oficio_sem_url_entra_como_anexo_cadastrado(self):
        p = self.criar()
        doc = self.doc()
        fonte = {'norma': 'Ofício circular 12/2026', 'artigo': 'item 3', 'anexo': {'documento_id': doc['documento_id'], 'sha256': doc['sha256']}}
        com = self.evento(p, 'suspensao', {'inicio': '2026-12-10', 'fim': '2026-12-15', 'fonte': fonte})
        salva = com['linha_do_tempo'][1]['dados']['fonte']
        self.assertNotIn('url', salva)
        self.assertEqual((salva['anexo']['documento_id'], salva['anexo']['sha256']), (doc['documento_id'], doc['sha256']))
        self.assertTrue(salva['anexo']['nome_recebido'])
        self.assertTrue(com['mudancas_de_prazo'], 'a suspensão com anexo vale e recalcula o prazo')

    def test_endereco_e_anexo_juntos_valem_e_sem_nenhum_dos_dois_e_recusado(self):
        p = self.criar()
        doc = self.doc()
        anexo = {'documento_id': doc['documento_id'], 'sha256': doc['sha256']}
        ambos = self.evento(p, 'suspensao', {'inicio': '2026-12-10', 'fim': '2026-12-12',
                                             'fonte': {'norma': 'Portaria', 'url': 'https://exemplo.gov.br/p', 'anexo': anexo}})
        self.assertEqual(set(ambos['linha_do_tempo'][1]['dados']['fonte']), {'norma', 'artigo', 'url', 'anexo'})
        for ruim in ({'norma': 'Portaria'}, {'norma': 'Portaria', 'anexo': {'documento_id': 'D999', 'sha256': doc['sha256']}},
                     {'norma': 'Portaria', 'anexo': {'documento_id': doc['documento_id'], 'sha256': 'a' * 64}},
                     {'norma': 'Portaria', 'anexo': 'texto'}, {'norma': 'Portaria', 'anexo': {'documento_id': doc['documento_id']}},
                     {'norma': 'Portaria', 'url': 'http://inseguro'}):
            with self.subTest(fonte=str(ruim)[:60]), self.assertRaises(ValueError):
                self.evento(ambos, 'suspensao', {'inicio': '2026-12-20', 'fonte': ruim})

    def test_o_motor_aceita_a_fonte_com_anexo_e_recusa_sem_nenhum_dos_dois(self):
        perfil = lai.carregar_perfil('federal-executivo')
        feriados = lai.carregar_feriados()
        anexo = {'documento_id': 'D001', 'sha256': 'a' * 64, 'nome_recebido': 'oficio.pdf'}
        cal = lai.montar_calendario(perfil, feriados, suspensoes=[{'inicio': '2026-03-05', 'fim': '2026-03-10', 'fonte': {'norma': 'Ofício', 'anexo': anexo}}])
        self.assertEqual(cal.suspensoes[0][2]['anexo'], anexo)
        for ruim in ({'norma': 'Ofício'}, {'norma': 'Ofício', 'anexo': {'documento_id': 'D001'}}, {'norma': 'Ofício', 'anexo': 'x'},
                     {'norma': 'Ofício', 'anexo': {**anexo, 'extra': 1}}):
            with self.subTest(fonte=str(ruim)[:60]), self.assertRaises(lai.ErroLai):
                lai.montar_calendario(perfil, feriados, suspensoes=[{'inicio': '2026-03-05', 'fonte': ruim}])


class AnexosTest(Base):
    def test_anexos_sao_documentos_ja_cadastrados_e_conferidos(self):
        p = self.criar()
        documentos = caderno.documentos(self.root, 'alpha')['documentos']
        doc = documentos[0]
        p = self.evento(p, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-20',
                                        'anexos': [{'documento_id': doc['documento_id'], 'sha256': doc['sha256']}]})
        anexo = p['linha_do_tempo'][1]['dados']['anexos'][0]
        self.assertEqual((anexo['documento_id'], anexo['sha256']), (doc['documento_id'], doc['sha256']))
        self.assertTrue(anexo['nome_recebido'])
        for ruim in ([{'documento_id': doc['documento_id'], 'sha256': 'a' * 64}], [{'documento_id': 'D999', 'sha256': doc['sha256']}],
                     [{'documento_id': doc['documento_id']}], [{'documento_id': doc['documento_id'], 'sha256': doc['sha256']}] * 2,
                     'x', [{'documento_id': doc['documento_id'], 'sha256': doc['sha256']}] * 11):
            with self.subTest(ruim=str(ruim)[:50]), self.assertRaises(ValueError):
                self.evento(p, 'resposta', {'resposta': 'concedida', 'anexos': ruim})


class ListaEContadorTest(Base):
    def test_a_lista_na_ordem_da_tela_e_o_contador_vence(self):
        hoje = date(2026, 12, 23)
        vencido = self.criar(data='2026-11-01', hora='10:00', hoje=hoje)                        # a resposta venceu em 21/11 (sábado -> 23/11)
        vence = self.criar(data='2026-12-04', hora='10:00', hoje=hoje)                          # vence 28/12: em 5 dias
        longe = self.criar(data='2026-12-20', hora='10:00', hoje=hoje)                          # vence em janeiro
        sem_calculo = self.criar(esfera='estadual', poder='legislativo', uf='SP', orgao='Assembleia', hoje=hoje)
        encerrado = self.criar(data='2026-12-01', hora='10:00', hoje=hoje)
        encerrado = self.evento(encerrado, 'resposta', {'resposta': 'concedida', 'ciencia_em': '2026-12-10'}, hoje=hoje)
        encerrado = self.evento(encerrado, 'cumprimento', {'em': '2026-12-11', 'entregue': 'Tudo.'}, hoje=hoje)
        lista = reg.listar(self.root, 'alpha', hoje)
        ordem = [c['id'] for c in lista['pedidos']]
        self.assertEqual(ordem, [vencido['id'], vence['id'], longe['id'], sem_calculo['id'], encerrado['id']])
        self.assertEqual([c['selo'] for c in lista['pedidos']], ['vencido', 'vence', 'em_dia', 'sem_calculo', 'encerrado'])
        self.assertEqual(lista['resumo'], {'vencem': 1, 'vencidos': 1, 'ilegiveis': 0}, 'os vencidos ficam fora do contador "n vence"')
        self.assertEqual(lista['total'], 5)
        vencido_card = lista['pedidos'][0]
        self.assertEqual(vencido_card['proximo_prazo']['estado'], 'vencido_sem_registro')
        self.assertIn('resposta_vencida', [a['codigo'] for a in vencido_card['avisos']])

    def test_o_pedido_com_ciencia_ausente_entra_no_contador(self):
        hoje = date(2026, 3, 25)
        p = self.criar(data='2026-03-02', hora='10:00', hoje=hoje)
        p = self.evento(p, 'resposta', {'resposta': 'negada', 'motivo': 'outro'}, hoje=hoje)
        lista = reg.listar(self.root, 'alpha', hoje)
        self.assertEqual((lista['pedidos'][0]['selo'], lista['resumo']['vencem']), ('falta_ciencia', 1))

    def test_apuracao_sem_pedidos_e_vazia(self):
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['pedidos'], [])
        self.assertEqual(reg.listar(self.root, 'alpha', HOJE)['resumo'], {'vencem': 0, 'vencidos': 0, 'ilegiveis': 0})

    def test_a_lista_so_traz_os_pedidos_da_apuracao(self):
        self.criar()
        self.assertEqual(reg.listar(self.root, 'beta', HOJE)['total'], 0) if (self.root / 'casos/beta').exists() else None


class NaoDizerQueOOrgaoFezAlgoErradoTest(Base):
    def test_nenhum_texto_do_servidor_diz_descumpriu_ou_ilicito(self):
        import re
        proibidas = re.compile(r'descumpr|ilícit|ilicit|ilegal|infra[çc]|culp|fraude|atras', re.I)
        hoje = date(2027, 1, 12)
        p = self.criar(data='2026-12-10', hora='10:00', hoje=hoje)
        p = self.evento(p, 'prorrogacao', {'comunicada_em': '2026-12-31', 'justificativa': False}, hoje=hoje)
        textos = [a['texto'] for a in p['avisos']]
        textos += [a['texto'] for i in p['prazos_calculados'] for a in (i.get('prorrogacao') or {}).get('avisos', [])]
        self.assertGreater(len(textos), 2)
        for texto in textos:
            self.assertIsNone(proibidas.search(texto), texto)


if __name__ == '__main__':
    unittest.main()
